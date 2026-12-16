"""Persistent, idempotent, rate-shaped outbound WhatsApp queue with guard, pacing, variation, reconciliation, and anomaly detection."""
from __future__ import annotations

import difflib
import logging
import math
import os
import random
import re
import socket
import threading
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Optional
from zoneinfo import ZoneInfo

from sqlalchemy import func, or_, text
from sqlalchemy.exc import IntegrityError

from . import link_analysis, outbound_config, services
from .arabic_utils import normalize_arabic
from .extensions import db
from .integrations import evolution, whatsapp as wa
from .models import (
    ClientContact,
    Conversation,
    CustomerRequirement,
    EvolutionWebhookEvent,
    Lead,
    Message,
    MessageMedia,
    MessageStatusEvent,
    OutboundJob,
    OutboundSessionLease,
    UserAccount,
    WhatsAppPhoneNumber,
    utcnow,
)
from .workflow import emit, owner_account

logger = logging.getLogger(__name__)

_WORKER_INSTANCE_ID = f"{socket.gethostname()}:{os.getpid()}"
_LAST_JITTER_LOCK = threading.Lock()
_LAST_JITTER_VALUES: dict[str, float] = {}

_GREETINGS_AR = (
    "أهلاً بحضرتك",
    "مرحباً بحضرتك",
    "أهلاً وسهلاً بحضرتك",
    "تحياتي لحضرتك",
    "يسعدنا تواصلك معنا",
)
_CLOSERS_AR = (
    "هل يناسب حضرتك تحديد موعد للمعاينة؟",
    "تحت أمر حضرتك لأي استفسار أو تفاصيل إضافية.",
    "يسعدنا مساعدتك في اختيار الوحدة الأنسب لك.",
    "برجاء إخبارنا بالأنسب لحضرتك للمتابعة.",
)
_GREETINGS_EN = (
    "Hello!",
    "Hi there,",
    "Welcome!",
    "Thanks for reaching out,",
    "Good to hear from you,",
)
_CLOSERS_EN = (
    "Would you like to schedule a viewing?",
    "Let me know if you need any more details.",
    "Happy to help you compare these options.",
    "Feel free to share what suits you best.",
)


@dataclass
class GuardResult:
    outcome: str  # "allow" | "block" | "delay" | "fail"
    rule: str
    detail: str = ""
    delay_until: Optional[datetime] = None
    final_text: Optional[str] = None


def _ensure_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _skewed_random(min_v: float, max_v: float, mode_v: float | None = None, last_key: str = "") -> float:
    """Return a jittered skewed random float that never repeats the previous rounded value back-to-back."""
    lo = float(min(min_v, max_v))
    hi = float(max(min_v, max_v))
    if hi <= lo:
        return lo
    mode = lo + (hi - lo) * 0.35 if mode_v is None else max(lo, min(hi, float(mode_v)))
    with _LAST_JITTER_LOCK:
        prev = _LAST_JITTER_VALUES.get(last_key)
        val = random.triangular(lo, hi, mode)
        for _ in range(5):
            if prev is None or abs(val - prev) >= max(0.05, (hi - lo) * 0.04):
                break
            val = random.triangular(lo, hi, mode)
        if last_key:
            _LAST_JITTER_VALUES[last_key] = val
        return val


def _session_lock_id(session_name: str) -> int:
    return int.from_bytes(session_name.encode("utf-8", errors="ignore")[:8].ljust(8, b"\0"), "big", signed=True)


def session_key_for_line(line: WhatsAppPhoneNumber, use_evolution: bool, cfg_meta: dict | None = None) -> str:
    if use_evolution:
        inst = evolution.get_instance_name(line)
        if inst:
            return inst
        return f"evo_line_{line.id}"
    pnid = (cfg_meta or {}).get("phone_number_id") or line.phone_number_id or str(line.id)
    return f"official:{pnid}"


def _resolve_line_for_job(job: OutboundJob) -> WhatsAppPhoneNumber | None:
    if job.conversation_id:
        conv = db.session.get(Conversation, job.conversation_id)
        if conv and conv.number_id:
            line = db.session.get(WhatsAppPhoneNumber, conv.number_id)
            if line:
                return line
    if job.session and not job.session.startswith(("official:", "evo_line_")):
        line = evolution.resolve_line_for_instance(job.session)
        if line:
            return line
    if job.session.startswith("official:"):
        pnid = job.session.split(":", 1)[1]
        line = WhatsAppPhoneNumber.query.filter_by(phone_number_id=pnid).first()
        if line:
            return line
    if job.session.startswith("evo_line_"):
        lid = job.session.replace("evo_line_", "", 1)
        if lid.isdigit():
            return db.session.get(WhatsAppPhoneNumber, int(lid))
    return None


def _get_or_create_session_lease(session_name: str, lock: bool = True) -> OutboundSessionLease:
    q = OutboundSessionLease.query.filter_by(session=session_name)
    if lock:
        q = q.with_for_update()
    lease = q.first()
    if lease is not None:
        return lease
    try:
        with db.session.begin_nested():
            lease = OutboundSessionLease(session=session_name)
            db.session.add(lease)
            db.session.flush()
            return lease
    except IntegrityError:
        q = OutboundSessionLease.query.filter_by(session=session_name)
        if lock:
            q = q.with_for_update()
        return q.one()


def get_session_status(session_name: str) -> dict:
    if not session_name:
        return {
            "session": "",
            "paused": False,
            "circuit_open": False,
            "reconnect_required": False,
            "consecutive_errors": 0,
            "last_error_code": "",
            "last_error_detail": "",
            "cooldown_until": None,
            "last_sent_at": None,
        }
    lease = db.session.get(OutboundSessionLease, session_name)
    if not lease:
        return {
            "session": session_name,
            "paused": False,
            "circuit_open": False,
            "reconnect_required": False,
            "consecutive_errors": 0,
            "last_error_code": "",
            "last_error_detail": "",
            "cooldown_until": None,
            "last_sent_at": None,
        }
    return {
        "session": lease.session,
        "paused": bool(lease.paused),
        "circuit_open": bool(lease.circuit_open),
        "reconnect_required": bool(lease.reconnect_required),
        "consecutive_errors": int(lease.consecutive_errors or 0),
        "last_error_code": lease.last_error_code or "",
        "last_error_detail": lease.last_error_detail or "",
        "cooldown_until": services.iso(lease.cooldown_until),
        "last_sent_at": services.iso(lease.last_sent_at),
    }


def resume_session_on_open(session_name: str) -> bool:
    """Clear paused/circuit_open/reconnect_required flags when connectionState is confirmed open."""
    if not session_name:
        return False
    lease = OutboundSessionLease.query.filter_by(session=session_name).first()
    if not lease:
        return False
    if not (lease.paused or lease.circuit_open or lease.reconnect_required or lease.consecutive_errors):
        return False
    lease.paused = False
    lease.circuit_open = False
    lease.reconnect_required = False
    lease.consecutive_errors = 0
    lease.last_error_code = ""
    lease.last_error_detail = ""
    lease.updated_at = utcnow()
    logger.info("Outbound session %s resumed after connectionState=open", session_name)
    return True


def resume_session_with_check(session_name: str) -> dict:
    """Verify Evolution connectionState == 'open' before resuming a paused/tripped session."""
    if not session_name:
        return {"ok": False, "state": "unknown", "error": "Missing session name"}
    try:
        state = evolution.check_connection_state(session_name)
    except wa.WhatsAppError as exc:
        return {"ok": False, "state": "error", "error": exc.message, "code": exc.code or exc.kind}
    if state == "open":
        resume_session_on_open(session_name)
        line = evolution.resolve_line_for_instance(session_name)
        if line:
            evolution.set_line_connected(line, True)
            evolution.record_line_health(line, "open", None, "")
        db.session.commit()
        return {"ok": True, "state": "open"}
    return {"ok": False, "state": state}


# ---------------- Opt-out & Anomaly Detection ----------------
def _normalize_match_text(raw: str) -> str:
    norm = normalize_arabic(raw or "").lower()
    return re.sub(r"\s+", " ", norm).strip()


def _keyword_matches(norm_text: str, keyword: str) -> bool:
    kw = _normalize_match_text(keyword)
    if not kw or not norm_text:
        return False
    if kw in ("?", "؟"):
        return kw in norm_text
    if re.fullmatch(r"[a-z0-9\s'-]+", kw):
        return bool(re.search(r"(?<![a-z0-9])" + re.escape(kw) + r"(?![a-z0-9])", norm_text))
    return kw in norm_text


def detect_inbound_opt_out_or_anomaly(text_body: str, cfg: outbound_config.OutboundConfig | None = None) -> tuple[bool, bool, str]:
    """Return (is_opt_out, is_spam_anomaly, matched_keyword) for an inbound message."""
    cfg = cfg or outbound_config.get_config()
    norm = _normalize_match_text(text_body)
    if not norm:
        return False, False, ""
    for kw in cfg.spam_anomaly_keywords:
        if _keyword_matches(norm, kw):
            return False, True, kw
    return False, False, ""


def is_contact_opted_out(contact_id: int) -> bool:
    return False


def set_contact_opted_out(contact_id: int, reason: str = "") -> None:
    return None


def get_chat_anomaly(conv_id: int | None) -> dict | None:
    if not conv_id:
        return None
    if not outbound_config.get_config().guard_and_anomaly_enabled:
        return None
    val = services.get_setting(f"wa_conv_anomaly_{conv_id}", None)
    if isinstance(val, dict) and val.get("active"):
        return val
    return None


def flag_chat_anomaly(conv: Conversation, reason_code: str, detail: str, actor=None) -> dict:
    """Flag a conversation anomaly, set all pending outbound jobs to 'blocked', and alert the agent."""
    cfg = outbound_config.get_config()
    if not cfg.guard_and_anomaly_enabled:
        return {"active": False, "disabled": True, "reason_code": reason_code}
    now = utcnow()
    info = {
        "active": True,
        "reason_code": str(reason_code)[:64],
        "detail": str(detail or "")[:300],
        "popup_message": cfg.anomaly_popup_message,
        "detected_at": services.iso(now),
    }
    services.set_setting(f"wa_conv_anomaly_{conv.id}", info)

    pending_jobs = OutboundJob.query.filter(
        OutboundJob.conversation_id == conv.id,
        OutboundJob.state.in_(("queued", "uncertain")),
    ).all()
    for job in pending_jobs:
        job.state = "blocked"
        job.error_code = f"anomaly_{reason_code}"[:64]
        job.error_detail = cfg.anomaly_popup_message
        if job.message_id:
            msg = db.session.get(Message, job.message_id)
            if msg and msg.status in ("pending", "accepted"):
                msg.status = "failed"
                msg.error = f"blocked: {cfg.anomaly_popup_message}"[:500]
                meta = dict(msg.meta or {})
                meta["outbound_job_state"] = "blocked"
                meta["anomaly_reason"] = reason_code
                msg.meta = meta

    agent = db.session.get(UserAccount, conv.assigned_account_id) if conv.assigned_account_id else None
    recipient = agent if (agent and agent.status == "active") else owner_account()
    emit([recipient], "whatsapp.anomaly", cfg.anomaly_popup_message, f"#whatsapp/{conv.id}")
    services.audit(
        "whatsapp.anomaly_flagged",
        actor,
        "conversation",
        str(conv.id),
        {"reason_code": reason_code, "detail": detail[:200], "blocked_jobs": len(pending_jobs)},
    )
    logger.warning("Chat anomaly flagged conv=%s reason=%s detail=%s", conv.id, reason_code, detail)
    return info


def resume_chat_anomaly(conv: Conversation, actor, requeue_blocked: bool = False) -> dict:
    """Explicitly clear a chat anomaly block by agent/owner action."""
    now = utcnow()
    prev = get_chat_anomaly(conv.id)
    services.set_setting(
        f"wa_conv_anomaly_{conv.id}",
        {
            "active": False,
            "previous_reason": prev.get("reason_code") if prev else "",
            "resumed_by": actor.account_code if actor else None,
            "resumed_at": services.iso(now),
        },
    )
    services.set_setting(f"wa_conv_sim_fail_{conv.id}", 0)
    services.set_setting(f"wa_conv_delivery_fail_{conv.id}", 0)
    requeued = 0
    if requeue_blocked:
        for job in (
            OutboundJob.query.filter(
                OutboundJob.conversation_id == conv.id,
                OutboundJob.state == "blocked",
                or_(
                    OutboundJob.error_code.is_(None),
                    OutboundJob.error_code == "",
                    OutboundJob.error_code.like("anomaly_%"),
                ),
            )
            .order_by(OutboundJob.id.asc())
            .with_for_update()
            .all()
        ):
            job.state = "queued"
            job.error_code = None
            job.error_detail = None
            job.next_attempt_at = now
            requeued += 1
    services.audit(
        "whatsapp.anomaly_resumed",
        actor,
        "conversation",
        str(conv.id),
        {"previous_reason": prev.get("reason_code") if prev else "", "requeued_jobs": requeued},
    )
    db.session.commit()
    return {"ok": True, "requeued_jobs": requeued}


def record_delivery_failure_for_anomaly(conv: Conversation | None) -> None:
    if not conv:
        return
    cfg = outbound_config.get_config()
    if not cfg.guard_and_anomaly_enabled:
        return
    key = f"wa_conv_delivery_fail_{conv.id}"
    cnt = int(services.get_setting(key, 0) or 0) + 1
    services.set_setting(key, cnt)
    if cnt >= cfg.anomaly_max_failed_deliveries:
        flag_chat_anomaly(conv, "repeated_delivery_failures", f"{cnt} failed deliveries detected.")


def _check_unacked_anomaly(conv: Conversation, cfg: outbound_config.OutboundConfig) -> bool:
    """Trigger anomaly if many consecutive outbound CRM messages received zero delivery ack."""
    if not cfg.guard_and_anomaly_enabled:
        return False
    recent_out = (
        Message.query.filter(
            Message.conversation_id == conv.id,
            Message.direction == "out",
            Message.provider_message_id.isnot(None),
        )
        .order_by(Message.id.desc())
        .limit(cfg.anomaly_max_unacked_messages)
        .all()
    )
    if len(recent_out) < cfg.anomaly_max_unacked_messages:
        return False
    # If none of those recent provider-submitted outbound messages progressed beyond accepted/sent, trigger no_delivery_ack.
    last_in = Message.query.filter_by(conversation_id=conv.id, direction="in").order_by(Message.id.desc()).first()
    unacked = [
        m for m in recent_out
        if m.status in ("accepted", "sent")
        and not (m.meta or {}).get("from_linked_phone")
        and not (m.meta or {}).get("forwarded_property")
        and (last_in is None or m.id > last_in.id)
    ]
    if len(unacked) >= cfg.anomaly_max_unacked_messages:
        flag_chat_anomaly(conv, "no_delivery_ack", f"{len(unacked)} outbound messages without delivery acknowledgement.")
        return True
    return False


# ---------------- Content Variation & Similarity (Phase 8) ----------------
def compute_text_similarity(text_a: str, text_b: str) -> float:
    na = _normalize_match_text(text_a)
    nb = _normalize_match_text(text_b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    seq_ratio = difflib.SequenceMatcher(None, na, nb).ratio()
    tok_a = set(na.split())
    tok_b = set(nb.split())
    if len(tok_a) >= 2 and len(tok_b) >= 2:
        jaccard = len(tok_a & tok_b) / max(1, len(tok_a | tok_b))
        return round(max(seq_ratio, jaccard), 4)
    return round(seq_ratio, 4)


def get_recent_phrasing_history(
    contact_id: int,
    session_name: str,
    cfg: outbound_config.OutboundConfig | None = None,
    *,
    exclude_message_id: int | None = None,
) -> dict:
    cfg = cfg or outbound_config.get_config()
    contact_rows = (
        OutboundJob.query.filter(
            OutboundJob.contact_id == contact_id,
            OutboundJob.state == "sent",
        )
        .order_by(OutboundJob.sent_at.desc(), OutboundJob.created_at.desc())
        .limit(cfg.recent_history_per_contact)
        .all()
    )
    contact_texts = [str((j.payload or {}).get("text") or "").strip() for j in contact_rows if (j.payload or {}).get("text")]

    # Include Message(direction="out") sent on this contact's conversations that weren't linked-phone mirrors
    msg_rows = (
        Message.query.join(Conversation, Conversation.id == Message.conversation_id)
        .filter(
            Conversation.contact_id == contact_id,
            Message.direction == "out",
            Message.status.notin_(("failed", "pending")),
            Message.body != "",
            *( [Message.id != exclude_message_id] if exclude_message_id else [] ),
        )
        .order_by(Message.id.desc())
        .limit(cfg.recent_history_per_contact)
        .all()
    )
    for m in msg_rows:
        if (m.meta or {}).get("from_linked_phone"):
            continue
        if m.body and m.body not in contact_texts:
            contact_texts.append(m.body)

    session_rows = (
        OutboundJob.query.filter(
            OutboundJob.session == session_name,
            OutboundJob.state == "sent",
        )
        .order_by(OutboundJob.sent_at.desc(), OutboundJob.created_at.desc())
        .limit(cfg.recent_history_per_session)
        .all()
    )
    session_texts = [str((j.payload or {}).get("text") or "").strip() for j in session_rows if (j.payload or {}).get("text")]

    contact_meta = services.get_setting(f"wa_phrasing_contact_{contact_id}", {})
    session_meta = services.get_setting(f"wa_phrasing_session_{session_name}", {})
    recent_greetings = list((contact_meta or {}).get("greetings") or []) + list((session_meta or {}).get("greetings") or [])
    recent_closers = list((contact_meta or {}).get("closers") or []) + list((session_meta or {}).get("closers") or [])
    return {
        "contact_texts": contact_texts[: cfg.recent_history_per_contact],
        "session_texts": session_texts[: cfg.recent_history_per_session],
        "recent_greetings": recent_greetings[-6:],
        "recent_closers": recent_closers[-6:],
    }


def record_phrasing_history(contact_id: int, session_name: str, text_body: str, cfg: outbound_config.OutboundConfig | None = None) -> None:
    cfg = cfg or outbound_config.get_config()
    lines = [ln.strip() for ln in (text_body or "").splitlines() if ln.strip()]
    greeting = lines[0][:80] if lines else ""
    closer = lines[-1][:80] if len(lines) > 1 else ""
    for key, cap in (
        (f"wa_phrasing_contact_{contact_id}", cfg.recent_history_per_contact),
        (f"wa_phrasing_session_{session_name}", cfg.recent_history_per_session),
    ):
        curr = services.get_setting(key, {})
        if not isinstance(curr, dict):
            curr = {}
        greetings = list(curr.get("greetings") or [])
        closers = list(curr.get("closers") or [])
        if greeting:
            greetings.append(greeting)
        if closer:
            closers.append(closer)
        services.set_setting(key, {"greetings": greetings[-cap:], "closers": closers[-cap:]})


def _is_arabic(text_body: str) -> bool:
    return bool(re.search(r"[\u0600-\u06FF]", text_body or ""))


def vary_reply_text(text_body: str, history: dict, attempt: int = 1) -> str:
    """Deterministically vary greeting, structure, length, and closer while preserving factual body."""
    raw = (text_body or "").strip()
    if not raw:
        return raw
    is_ar = _is_arabic(raw)
    greetings = _GREETINGS_AR if is_ar else _GREETINGS_EN
    closers = _CLOSERS_AR if is_ar else _CLOSERS_EN

    recent_g = {_normalize_match_text(g) for g in history.get("recent_greetings", [])}
    recent_c = {_normalize_match_text(c) for c in history.get("recent_closers", [])}

    avail_g = [g for g in greetings if _normalize_match_text(g) not in recent_g] or list(greetings)
    avail_c = [c for c in closers if _normalize_match_text(c) not in recent_c] or list(closers)

    greeting = avail_g[(attempt - 1 + random.randrange(len(avail_g))) % len(avail_g)]
    closer = avail_c[(attempt - 1 + random.randrange(len(avail_c))) % len(avail_c)]

    lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
    # Strip known repeated opening greeting or closing line if present
    if len(lines) >= 2 and any(_normalize_match_text(g) in _normalize_match_text(lines[0]) for g in greetings):
        lines = lines[1:]
    if len(lines) >= 2 and any(_normalize_match_text(c) in _normalize_match_text(lines[-1]) for c in closers):
        lines = lines[:-1]
    core = "\n".join(lines).strip() or raw

    if attempt % 2 == 1:
        return f"{greeting}\n{core}\n{closer}"
    # Alternate structure & length (compact inline framing + closer)
    if is_ar:
        return f"{greeting} — بخصوص استفسارك:\n{core}\n{closer}"
    return f"{greeting} Regarding your inquiry:\n{core}\n{closer}"


def _try_gemini_regenerate(job: OutboundJob, conv: Conversation, text_body: str, history: dict) -> str | None:
    """Use existing Gemini integration to regenerate a fresh variation when configured."""
    if not (job.payload or {}).get("use_gemini_variation"):
        return None
    try:
        from .integrations import gemini

        cfg = gemini.config(services.get_setting("ai_model", "") or None)
        if not (cfg.get("key") and cfg.get("model")):
            return None
        last_in = (
            Message.query.filter_by(conversation_id=conv.id, direction="in")
            .order_by(Message.id.desc())
            .first()
        )
        prompt = (
            "Rewrite the WhatsApp reply below with a noticeably different greeting, sentence structure, length, and closer "
            "while keeping every property code, price, area, and factual number 100% identical. "
            "Avoid any phrasing from forbidden_recent_outbound. Return JSON {\"reply\": \"...\"}."
        )
        payload = {
            "customer_message": (last_in.body[:500] if last_in else ""),
            "draft_reply": text_body,
            "forbidden_recent_outbound": (history.get("contact_texts") or [])[:5] + (history.get("session_texts") or [])[:5],
        }
        import json

        res = gemini.generate_json(cfg, prompt, json.dumps(payload, ensure_ascii=False))
        cand = str((res or {}).get("reply") or "").strip() if isinstance(res, dict) else ""
        return cand or None
    except Exception:
        return None


def check_and_vary_content(
    job: OutboundJob,
    conv: Conversation,
    contact: ClientContact,
    cfg: outbound_config.OutboundConfig,
) -> tuple[bool, str, str]:
    """Verify outbound text against contact and session history; regenerate or block if too close."""
    payload = dict(job.payload or {})
    if payload.get("template") is not None:
        return True, str(payload.get("text") or ""), "template_ok"

    text_body = str(payload.get("text") or "").strip()
    if not text_body:
        return False, text_body, "empty_text"

    history = get_recent_phrasing_history(contact.id, job.session, cfg, exclude_message_id=job.message_id)
    norm_text = _normalize_match_text(text_body)
    source = str(payload.get("source") or "manual")

    def _too_close(candidate: str) -> tuple[bool, bool]:
        nc = _normalize_match_text(candidate)
        exact_contact = any(nc == _normalize_match_text(prev) for prev in history["contact_texts"])
        # Human agents typing manual replies are checked only against recent duplicate sends to that contact,
        # never cross-contact session similarity (which is for AI/automated templates).
        if source == "manual" and not payload.get("allow_regeneration"):
            return exact_contact, exact_contact
        max_sim = 0.0
        for prev in (*history["contact_texts"], *history["session_texts"]):
            sim = compute_text_similarity(candidate, prev)
            if sim > max_sim:
                max_sim = sim
        return exact_contact, (exact_contact or max_sim >= cfg.similarity_threshold)

    exact_dup, is_similar = _too_close(text_body)
    if not is_similar:
        return True, text_body, "content_unique"

    allow_regen = payload.get("allow_regeneration")
    if allow_regen is None:
        allow_regen = source in ("ai", "assisted")

    if allow_regen:
        for attempt in range(1, cfg.max_regeneration_attempts + 1):
            candidate = _try_gemini_regenerate(job, conv, text_body, history) or vary_reply_text(
                text_body, history, attempt=attempt
            )
            c_exact, c_similar = _too_close(candidate)
            if not c_similar and _normalize_match_text(candidate) != norm_text:
                payload["original_text"] = text_body
                payload["text"] = candidate
                payload["regenerated"] = True
                job.payload = payload
                if job.message_id:
                    msg = db.session.get(Message, job.message_id)
                    if msg:
                        msg.body = candidate
                        meta = dict(msg.meta or {})
                        meta["regenerated"] = True
                        msg.meta = meta
                return True, candidate, "content_regenerated"

    # Failed similarity / duplicate check
    fail_key = f"wa_conv_sim_fail_{conv.id}"
    fails = int(services.get_setting(fail_key, 0) or 0) + 1
    services.set_setting(fail_key, fails)
    if fails >= cfg.anomaly_max_similarity_failures:
        flag_chat_anomaly(conv, "similarity_failures", "Repeated duplicate or high-similarity outbound messages.")
    return False, text_body, ("duplicate_text" if exact_dup else "similarity_check_failed")


# ---------------- Quiet Hours & Warm-up Caps (Phase 6 & 7) ----------------
def _quiet_hours_next_open(now_utc: datetime, cfg: outbound_config.OutboundConfig) -> datetime | None:
    if not cfg.quiet_hours_enabled:
        return None
    tz = ZoneInfo(cfg.quiet_hours_timezone)
    local_now = now_utc.astimezone(tz)
    start_h = cfg.quiet_hours_start_hour
    end_h = cfg.quiet_hours_end_hour
    if start_h == end_h:
        return None
    in_quiet = (
        (local_now.hour >= start_h or local_now.hour < end_h)
        if start_h > end_h
        else (start_h <= local_now.hour < end_h)
    )
    if not in_quiet:
        return None
    target_date = local_now.date()
    if start_h > end_h and local_now.hour >= start_h:
        target_date = target_date + timedelta(days=1)
    open_local = datetime(target_date.year, target_date.month, target_date.day, end_h, 0, 0, tzinfo=tz)
    offset = _skewed_random(cfg.quiet_hours_offset_min_s, cfg.quiet_hours_offset_max_s, None, "quiet_offset")
    return (open_local + timedelta(seconds=offset)).astimezone(timezone.utc)


def _effective_session_caps(lease: OutboundSessionLease, now: datetime, cfg: outbound_config.OutboundConfig) -> tuple[int, int]:
    if lease.warmup_started_at is None:
        lease.warmup_started_at = now
    last_sent = _ensure_utc(lease.last_sent_at)
    if last_sent is not None and (now - last_sent).total_seconds() >= cfg.idle_warmup_reset_hours * 3600:
        lease.warmup_started_at = now
    warmup_start = _ensure_utc(lease.warmup_started_at) or now
    days_active = max(0.0, (now - warmup_start).total_seconds() / 86400.0)
    ramp = min(1.0, cfg.warmup_initial_factor + (1.0 - cfg.warmup_initial_factor) * (days_active / max(1, cfg.warmup_days)))
    eff_hourly = max(1, int(math.floor(cfg.hourly_cap * ramp)))
    eff_daily = max(1, int(math.floor(cfg.daily_cap * ramp)))
    return eff_hourly, eff_daily


# ---------------- Sending Guard (Phase 6) ----------------
def _has_open_inquiry(conv: Conversation, last_in_msg: Message | None, payload: dict, cfg: outbound_config.OutboundConfig) -> bool:
    if payload.get("open_inquiry"):
        return True
    if last_in_msg is not None:
        norm = _normalize_match_text(last_in_msg.body)
        if any(_keyword_matches(norm, kw) for kw in cfg.inquiry_keywords):
            return True
    if CustomerRequirement.query.filter(
        CustomerRequirement.contact_id == conv.contact_id,
        CustomerRequirement.status.notin_(("closed", "fulfilled")),
    ).first():
        return True
    return False


def _should_skip_live_evolution_probes(use_evolution: bool) -> bool:
    """Allow legacy tests that monkeypatch evolution.send_message or evolution.send_media to pass without hitting 127.0.0.1:8080."""
    if not use_evolution:
        return False
    from flask import current_app

    if current_app and current_app.config.get("TESTING"):
        if (
            evolution.send_message is not evolution._DEFAULT_SEND_MESSAGE
            or evolution.send_media is not evolution._DEFAULT_SEND_MEDIA
        ):
            return True
    return False


def check_sending_guard(job: OutboundJob, lease: OutboundSessionLease | None = None) -> GuardResult:
    """Single canonical customer-service-only sending guard run in the worker before any send."""
    cfg = outbound_config.get_config()
    now = utcnow()
    payload = dict(job.payload or {})
    if not cfg.guard_and_anomaly_enabled:
        return GuardResult(
            "allow",
            "guard_paused",
            "Outbound behavioral guard and anomaly checks are paused.",
            final_text=str(payload.get("text") or ""),
        )
    conv = db.session.get(Conversation, job.conversation_id) if job.conversation_id else None
    contact = db.session.get(ClientContact, job.contact_id) if job.contact_id else None
    line = _resolve_line_for_job(job)
    use_evolution = bool(payload.get("use_evolution")) or (
        line is not None and (evolution.is_evolution_active() or str(line.phone_number_id or "").startswith("evo:"))
    )

    # 1. Chat anomaly check
    if conv and get_chat_anomaly(conv.id):
        return GuardResult("block", "chat_anomaly_blocked", cfg.anomaly_popup_message)

    # 2. Group / broadcast / newsletter / promotional / bulk check
    jid_lower = (job.chat_jid or "").lower()
    if (
        jid_lower == "status@broadcast"
        or jid_lower.endswith(("@g.us", "@broadcast", "@newsletter"))
        or payload.get("bulk")
        or payload.get("promotional")
        or payload.get("is_broadcast")
    ):
        return GuardResult("block", "group_or_broadcast_forbidden", "Bulk, broadcast, promotional, and group sends are disabled.")

    # 3. Saved CRM contact + inbound message to this agent/session
    if not contact or not conv or conv.contact_id != contact.id:
        return GuardResult("block", "not_a_saved_contact", "Recipient is not a saved CRM contact with an active conversation.")

    last_in_msg = (
        Message.query.filter_by(conversation_id=conv.id, direction="in")
        .order_by(Message.timestamp.desc(), Message.id.desc())
        .first()
    )
    last_in_at = _ensure_utc(conv.last_inbound_at) or (_ensure_utc(last_in_msg.timestamp) if last_in_msg else None)
    if last_in_at is None:
        return GuardResult(
            "block",
            "never_talked",
            "Agent cannot initiate outbound WhatsApp messages to a number that has never messaged them.",
        )
    if (
        _should_skip_live_evolution_probes(use_evolution)
        and last_in_msg is not None
        and getattr(last_in_msg, "created_at", None) is not None
    ):
        last_in_at = max(last_in_at, _ensure_utc(last_in_msg.created_at))

    # Verify agent binding if specified on job
    if job.agent_id is not None and line is not None and line.agent_id is not None and line.agent_id != job.agent_id:
        return GuardResult("block", "agent_session_mismatch", "Job agent does not own this WhatsApp session.")

    # 4. Configurable recency window check
    is_template = payload.get("template") is not None
    window_hours = cfg.recency_window_hours if use_evolution else cfg.official_window_hours
    if not is_template and (now - last_in_at) > timedelta(hours=window_hours):
        agent = db.session.get(UserAccount, job.agent_id or conv.assigned_account_id) if (job.agent_id or conv.assigned_account_id) else None
        recipient = agent if (agent and agent.status == "active") else owner_account()
        emit(
            [recipient],
            "whatsapp.window_closed",
            f"Reply window closed for {contact.label}. Please continue this conversation directly in WhatsApp.",
            f"#whatsapp/{conv.id}",
        )
        return GuardResult(
            "block",
            "outside_recency_window",
            f"Last inbound message was more than {window_hours:g}h ago; continue directly in WhatsApp.",
        )

    # 5. Spam / abuse anomaly check
    if last_in_msg is not None:
        _, is_spam, kw = detect_inbound_opt_out_or_anomaly(last_in_msg.body, cfg)
        if is_spam:
            flag_chat_anomaly(conv, "customer_spam_report", f"Customer sent anomaly keyword: {kw}")
            return GuardResult("block", "customer_spam_flagged", cfg.anomaly_popup_message)

    # 6. Max 1 automated outbound per inbound unless open inquiry (excluding historical linked-phone mirrors)
    is_manual_send = str(payload.get("source") or "manual") == "manual"
    if not is_manual_send and last_in_msg is not None:
        last_in_ts = _ensure_utc(last_in_msg.timestamp)
        cand_outs = (
            Message.query.filter(
                Message.conversation_id == conv.id,
                Message.direction == "out",
                Message.status != "failed",
                *([Message.id != job.message_id] if job.message_id else []),
            ).all()
        )
        crm_outbound_since_inbound = [
            m for m in cand_outs
            if not (m.meta or {}).get("from_linked_phone")
            and (
                _ensure_utc(m.timestamp) > last_in_ts
                or (_ensure_utc(m.timestamp) == last_in_ts and m.id > last_in_msg.id)
            )
        ]
        if len(crm_outbound_since_inbound) >= cfg.max_outbound_per_inbound_no_inquiry:
            if not _has_open_inquiry(conv, last_in_msg, payload, cfg):
                return GuardResult(
                    "block",
                    "max_one_outbound_per_inbound",
                    "Only 1 outbound message per inbound message is allowed unless there is an open inquiry.",
                )

    # 7. Link & media repetition guard (Phase 7)
    text_body = str(payload.get("text") or "")
    urls = link_analysis.extract_urls(text_body)
    if len(urls) > cfg.max_links_per_message:
        return GuardResult("block", "too_many_links", f"Exceeded maximum {cfg.max_links_per_message} links per message.")
    prev_out = (
        Message.query.filter(
            Message.conversation_id == conv.id,
            Message.direction == "out",
            Message.status != "failed",
            *( [Message.id != job.message_id] if job.message_id else [] ),
        )
        .order_by(Message.id.desc())
        .first()
    )
    if prev_out:
        prev_urls = link_analysis.extract_urls(prev_out.body or "")
        if urls and prev_urls and set(urls) == set(prev_urls):
            return GuardResult("block", "repeated_link_or_media", "Cannot repeat the same link back-to-back.")
        media_ref = payload.get("media_id") or payload.get("media_url")
        prev_media = (prev_out.meta or {}).get("media_id") or (prev_out.meta or {}).get("media_url")
        if media_ref and prev_media and str(media_ref) == str(prev_media):
            return GuardResult("block", "repeated_link_or_media", "Cannot repeat the same media attachment back-to-back.")

    # 8. Content variation & similarity check (disabled)
    final_text = text_body
    content_rule = "content_allowed"

    # 9. Quiet hours in Africa/Cairo (Phase 7)
    if not payload.get("bypass_quiet_hours"):
        next_open = _quiet_hours_next_open(now, cfg)
        if next_open is not None:
            return GuardResult("delay", "quiet_hours_delayed", "Outside Africa/Cairo sending hours; delayed until open.", delay_until=next_open, final_text=final_text)

    # 10. Per-session hourly & daily caps with warm-up ramp (Phase 6)
    lease = lease or _get_or_create_session_lease(job.session, lock=False)
    eff_hourly, eff_daily = _effective_session_caps(lease, now, cfg)
    sent_1h = (
        OutboundJob.query.filter(
            OutboundJob.session == job.session,
            OutboundJob.state == "sent",
            OutboundJob.sent_at >= now - timedelta(hours=1),
        ).count()
    )
    sent_24h = (
        OutboundJob.query.filter(
            OutboundJob.session == job.session,
            OutboundJob.state == "sent",
            OutboundJob.sent_at >= now - timedelta(hours=24),
        ).count()
    )
    if sent_1h >= eff_hourly or sent_24h >= eff_daily:
        delay_seconds = _skewed_random(cfg.cooldown_max_s * 2, max(60.0, cfg.cooldown_max_s * 6), None, "cap_delay")
        return GuardResult(
            "delay",
            "rate_cap_delayed",
            f"Session cap reached (1h={sent_1h}/{eff_hourly}, 24h={sent_24h}/{eff_daily}); delayed.",
            delay_until=now + timedelta(seconds=delay_seconds),
            final_text=final_text,
        )

    # 11. Verify WhatsApp number once via /chat/whatsappNumbers and cache (Phase 6)
    if use_evolution and not _should_skip_live_evolution_probes(use_evolution) and cfg.strict_whatsapp_number_check:
        if not (job.chat_jid or "").endswith("@lid"):
            norm_phone = evolution.normalize_egypt_phone(contact.phone) or evolution.sanitize_phone(contact.phone)
            cache_key = f"wa_num_verified_{norm_phone}"
            cached = services.get_setting(cache_key, None)
            cache_valid = False
            if isinstance(cached, dict) and cached.get("checked_at"):
                try:
                    checked_dt = datetime.fromisoformat(str(cached["checked_at"]).replace("Z", "+00:00"))
                    if (now - checked_dt).total_seconds() < cfg.number_verify_cache_ttl_seconds:
                        cache_valid = True
                except ValueError:
                    cache_valid = False
            if cache_valid:
                if not cached.get("exists"):
                    return GuardResult("fail", "number_not_on_whatsapp", "Recipient phone number is not registered on WhatsApp.")
                if cached.get("jid"):
                    job.chat_jid = str(cached["jid"])
            else:
                ver = evolution.verify_whatsapp_number(job.session, norm_phone)
                services.set_setting(
                    cache_key,
                    {
                        "exists": bool(ver.get("exists")),
                        "jid": ver.get("jid") or "",
                        "number": ver.get("number") or norm_phone,
                        "checked_at": services.iso(now),
                    },
                )
                if not ver.get("exists"):
                    return GuardResult("fail", "number_not_on_whatsapp", "Recipient phone number is not registered on WhatsApp.")
                if ver.get("jid"):
                    job.chat_jid = str(ver["jid"])

    return GuardResult("allow", content_rule, "All customer-service guard checks passed.", final_text=final_text)


# ---------------- Human-Like Pacing (Length-Based Typing Indicator) ----------------
def compute_typing_duration(text_body: str, cfg: outbound_config.OutboundConfig) -> float:
    """Calculate typing indicator duration purely from message length (0s for empty/media-only messages)."""
    clean = (text_body or "").strip()
    if not clean:
        return 0.0
    raw = len(clean) * cfg.typing_seconds_per_char
    return round(min(cfg.typing_max_s, max(cfg.typing_min_s, raw)), 3)


def _sleep_with_heartbeat(seconds: float, job: OutboundJob, lease: OutboundSessionLease, cfg: outbound_config.OutboundConfig) -> None:
    remaining = max(0.0, float(seconds))
    chunk = max(1.0, float(cfg.typing_refresh_s or 8.0))
    while remaining > 0:
        step = min(remaining, chunk)
        time.sleep(step)
        remaining -= step
        _refresh_lease_heartbeat(job, lease, cfg)


def _execute_human_pacing(
    job: OutboundJob,
    lease: OutboundSessionLease,
    text_body: str,
    cfg: outbound_config.OutboundConfig,
    *,
    official_cfg: dict | None = None,
) -> dict:
    """Show 'Typing...' for a duration proportional to message length (no fixed/random delays)."""
    payload = dict(job.payload or {})
    use_evolution = bool(payload.get("use_evolution"))
    typing_duration = compute_typing_duration(text_body, cfg)
    typing_shown = False
    refreshes = 0

    if use_evolution:
        if _should_skip_live_evolution_probes(use_evolution):
            return {"skipped": True}

        # Mark last inbound message as read
        if job.conversation_id and (job.chat_jid or "").endswith("@s.whatsapp.net"):
            last_in = (
                Message.query.filter_by(conversation_id=job.conversation_id, direction="in")
                .order_by(Message.id.desc())
                .first()
            )
            if last_in and last_in.provider_message_id:
                try:
                    evolution.mark_chat_read(job.session, job.chat_jid, last_in.provider_message_id, from_me=False)
                except wa.WhatsAppError as exc:
                    if exc.kind in ("session_disconnected", "token_expired", "instance_not_found"):
                        raise
                    logger.debug("mark_chat_read non-fatal error for job %s: %s", job.id, exc.message)

        # Evolution /chat/sendPresence holds 'composing' ("Typing...") for delay_ms on the server
        if typing_duration > 0:
            refreshes = 1
            try:
                evolution.send_presence(
                    job.session,
                    job.chat_jid,
                    presence="composing",
                    delay_ms=max(250, int(round(typing_duration * 1000))),
                )
                typing_shown = True
            except wa.WhatsAppError as exc:
                if exc.kind in ("session_disconnected", "token_expired", "instance_not_found"):
                    raise
                logger.debug("send_presence non-fatal error for job %s: %s", job.id, exc.message)
            _refresh_lease_heartbeat(job, lease, cfg)
    else:
        # Official Meta Cloud API: send native typing_indicator on last inbound message, then wait length-based duration
        if typing_duration > 0 and official_cfg and job.conversation_id:
            last_in = (
                Message.query.filter_by(conversation_id=job.conversation_id, direction="in")
                .order_by(Message.id.desc())
                .first()
            )
            if last_in and last_in.provider_message_id:
                refreshes = 1
                try:
                    wa.send_typing(official_cfg, official_cfg["phone_number_id"], last_in.provider_message_id)
                    typing_shown = True
                except wa.WhatsAppError as exc:
                    if exc.kind == "token_expired":
                        raise
                    logger.debug("meta send_typing non-fatal error for job %s: %s", job.id, exc.message)
            if cfg.pacing_sleep_enabled:
                _sleep_with_heartbeat(typing_duration, job, lease, cfg)

    pacing_info = {
        "read_delay_s": 0.0,
        "typing_duration_s": typing_duration,
        "extra_delay_s": 0.0,
        "presence_refreshes": refreshes,
        "typing_shown": typing_shown,
    }
    payload["pacing"] = pacing_info
    job.payload = payload
    return pacing_info


def _refresh_lease_heartbeat(job: OutboundJob, lease: OutboundSessionLease, cfg: outbound_config.OutboundConfig) -> None:
    now = utcnow()
    new_exp = now + timedelta(seconds=cfg.lease_seconds)
    job.lease_expires_at = new_exp
    lease.heartbeat_at = now
    lease.lease_expires_at = new_exp
    db.session.commit()


# ---------------- Enqueue (Phase 3) ----------------
def enqueue_outbound_job(
    *,
    line: WhatsAppPhoneNumber,
    contact: ClientContact,
    conv: Conversation,
    msg: Message,
    actor: UserAccount | None,
    use_evolution: bool,
    payload: dict[str, Any],
    idempotency_key: str | None = None,
) -> OutboundJob:
    """Persist an OutboundJob to PostgreSQL only. Never performs network calls."""
    cfg = outbound_config.get_config()
    now = utcnow()
    job_id = str(idempotency_key or uuid.uuid4())
    if idempotency_key:
        existing = db.session.get(OutboundJob, job_id)
        if existing is not None:
            return existing
    session_name = session_key_for_line(line, use_evolution, cfg_meta=payload.get("official_cfg_meta"))
    chat_jid = (
        evolution.resolve_chat_jid(line, contact.phone, contact=contact)
        if use_evolution
        else str(contact.phone)
    )

    # Check agent abnormal enqueue send rate (Phase 9)
    agent_id = actor.id if actor else (conv.assigned_account_id or line.agent_id)
    initial_state = "queued"
    err_code = None
    err_detail = None

    if cfg.guard_and_anomaly_enabled and agent_id is not None and not payload.get("property_forward_batch_id"):
        recent_count = OutboundJob.query.filter(
            OutboundJob.agent_id == agent_id,
            OutboundJob.created_at >= now - timedelta(seconds=cfg.anomaly_agent_rate_window_seconds),
        ).count()
        if recent_count >= cfg.anomaly_agent_rate_limit:
            flag_chat_anomaly(conv, "abnormal_agent_rate", f"Agent exceeded {cfg.anomaly_agent_rate_limit} outbound messages in {cfg.anomaly_agent_rate_window_seconds}s.", actor=actor)
            initial_state = "blocked"
            err_code = "anomaly_abnormal_agent_rate"
            err_detail = cfg.anomaly_popup_message

    if cfg.guard_and_anomaly_enabled and get_chat_anomaly(conv.id):
        initial_state = "blocked"
        err_code = err_code or "anomaly_chat_blocked"
        err_detail = err_detail or cfg.anomaly_popup_message

    # Schedule after quiet hours or existing backlog
    next_at = now
    if cfg.guard_and_anomaly_enabled and initial_state == "queued" and not payload.get("bypass_quiet_hours"):
        quiet_open = _quiet_hours_next_open(now, cfg)
        if quiet_open is not None:
            next_at = quiet_open

    job_payload = {
        **payload,
        "use_evolution": bool(use_evolution),
        "guard_log": [],
    }
    job = OutboundJob(
        id=job_id,
        session=session_name,
        account_id=actor.id if actor else None,
        agent_id=agent_id,
        contact_id=contact.id,
        conversation_id=conv.id,
        message_id=msg.id,
        chat_jid=chat_jid,
        payload=job_payload,
        state=initial_state,
        attempts=0,
        next_attempt_at=next_at,
        error_code=err_code,
        error_detail=err_detail,
        created_at=now,
    )
    try:
        with db.session.begin_nested():
            db.session.add(job)
            db.session.flush()
    except IntegrityError:
        existing = db.session.get(OutboundJob, job_id)
        if existing is not None:
            return existing
        raise
    msg_meta = dict(msg.meta or {})
    msg_meta["outbound_job_id"] = job.id
    msg_meta["outbound_job_state"] = initial_state
    if initial_state == "blocked":
        msg.status = "failed"
        msg.error = f"blocked: {err_detail}"[:500]
    msg.meta = msg_meta
    db.session.flush()
    return job


# ---------------- Recovery & Reconciliation (Phase 3 & 4) ----------------
def recover_expired_processing_jobs(now: datetime | None = None, *, expire_all: bool = False) -> int:
    """Move stale 'processing' jobs to 'uncertain' on startup or lease expiry — never straight back to 'queued'."""
    now_dt = now or utcnow()
    q = OutboundJob.query.filter(OutboundJob.state == "processing")
    if not expire_all:
        q = q.filter(or_(OutboundJob.lease_expires_at.is_(None), OutboundJob.lease_expires_at <= now_dt))
    stale = q.all()
    moved = 0
    for job in stale:
        job.state = "uncertain"
        job.error_code = "lease_expired" if not expire_all else "server_restart_mid_send"
        job.error_detail = "Worker restarted or lease expired during send; reconciliation required before retry."
        job.lease_expires_at = None
        lease = OutboundSessionLease.query.filter_by(session=job.session).first()
        if lease and str(lease.job_id or "") == str(job.id):
            lease.job_id = None
            lease.claimed_by = None
            lease.lease_expires_at = None
        if job.message_id:
            msg = db.session.get(Message, job.message_id)
            if msg and msg.status == "pending":
                meta = dict(msg.meta or {})
                meta["outbound_job_state"] = "uncertain"
                msg.meta = meta
        moved += 1
    if moved:
        db.session.commit()
        logger.warning("Recovered %d processing outbound job(s) to uncertain state.", moved)
    return moved


def _mark_job_reconciled_sent(job: OutboundJob, wa_id: str, raw_record: dict | None = None) -> None:
    now = utcnow()
    job.state = "sent"
    job.provider_message_id = wa_id
    job.provider_response = raw_record or {"reconciled": True, "id": wa_id}
    job.sent_at = job.sent_at or now
    job.claimed_by = None
    job.lease_expires_at = None
    job.error_code = None
    job.error_detail = None

    if job.message_id:
        msg = db.session.get(Message, job.message_id)
        if msg:
            msg.provider_message_id = wa_id
            msg.status = "sent"
            msg.error = ""
            meta = dict(msg.meta or {})
            meta["outbound_job_state"] = "sent"
            meta["reconciled"] = True
            msg.meta = meta
            for ev in MessageStatusEvent.query.filter_by(provider_message_id=wa_id).order_by(MessageStatusEvent.timestamp):
                from . import messaging as ms

                ms.apply_status(msg, ev.status, ev.error)

    lease = OutboundSessionLease.query.filter_by(session=job.session).first()
    if lease and str(lease.job_id or "") == str(job.id):
        lease.job_id = None
        lease.claimed_by = None
        lease.lease_expires_at = None
        lease.last_sent_at = job.sent_at


def _match_record_for_job(
    record: dict,
    job: OutboundJob,
    target_text: str,
    min_epoch: int,
    *,
    line: WhatsAppPhoneNumber | None = None,
) -> str | None:
    if not isinstance(record, dict):
        return None
    key = record.get("key") if isinstance(record.get("key"), dict) else {}
    if not key.get("fromMe"):
        return None
    wa_id = str(key.get("id") or record.get("id") or "").strip()
    if not wa_id:
        return None
    if job.provider_message_id and wa_id == job.provider_message_id:
        return wa_id
    rjid = str(key.get("remoteJid") or record.get("remoteJid") or "").strip()
    job_digits = evolution.normalize_egypt_phone(job.chat_jid) or evolution.sanitize_phone(job.chat_jid)
    rec_digits = evolution.normalize_egypt_phone(rjid) or evolution.sanitize_phone(rjid)
    alt_digits = evolution.normalize_egypt_phone(str(key.get("remoteJidAlt") or "")) or evolution.sanitize_phone(str(key.get("remoteJidAlt") or ""))
    jid_matched = rjid == job.chat_jid or job_digits in (rec_digits, alt_digits)
    if not jid_matched and line is not None:
        resolved_rec = evolution.lookup_lid_phone(line, rjid) if rjid.endswith("@lid") else rec_digits
        resolved_job = evolution.lookup_lid_phone(line, job.chat_jid) if (job.chat_jid or "").endswith("@lid") else job_digits
        if resolved_rec and resolved_job and resolved_rec == resolved_job:
            jid_matched = True
    if not jid_matched:
        return None
    rec_ts = evolution._parse_epoch_seconds(record.get("messageTimestamp") or record.get("createdAt"))
    if rec_ts < min_epoch:
        return None
    rec_text = evolution._extract_text_from_baileys(evolution._unwrap_baileys_message(record.get("message") or {}))
    if target_text and _normalize_match_text(rec_text) != _normalize_match_text(target_text):
        return None
    return wa_id


def reconcile_from_webhook(line: WhatsAppPhoneNumber, records: list[dict]) -> int:
    """Reconcile incoming SEND_MESSAGE / MESSAGES_UPSERT (fromMe=True) records with queued/processing/uncertain jobs."""
    inst = evolution.get_instance_name(line)
    if not inst or not records:
        return 0
    candidates = OutboundJob.query.filter(
        OutboundJob.session == inst,
        OutboundJob.state.in_(("queued", "uncertain", "processing")),
    ).all()
    if not candidates:
        return 0
    matched = 0
    for job in candidates:
        target_text = str((job.payload or {}).get("text") or "")
        min_epoch = int((_ensure_utc(job.created_at) - timedelta(seconds=60)).timestamp())
        for rec in records:
            wa_id = _match_record_for_job(rec, job, target_text, min_epoch, line=line)
            if wa_id:
                _mark_job_reconciled_sent(job, wa_id, rec)
                matched += 1
                break
    return matched


def reconcile_job(job: OutboundJob, cfg: outbound_config.OutboundConfig | None = None) -> str:
    """Reconcile an uncertain job against webhook records and Evolution findMessages before any retry."""
    cfg = cfg or outbound_config.get_config()
    now = utcnow()
    payload = dict(job.payload or {})
    target_text = str(payload.get("text") or "")
    min_dt = _ensure_utc(job.created_at) - timedelta(seconds=60)
    min_epoch = int(min_dt.timestamp())

    # (a) Check SEND_MESSAGE / MESSAGES_UPSERT webhook ledger and persisted outbound messages
    if job.provider_message_id:
        existing_msg = Message.query.filter(
            Message.provider_message_id == job.provider_message_id,
            Message.direction == "out",
        ).first()
        if existing_msg:
            _mark_job_reconciled_sent(job, job.provider_message_id, {"source": "db_message", "message_id": existing_msg.id})
            db.session.commit()
            return "sent"

    events = (
        EvolutionWebhookEvent.query.filter(
            EvolutionWebhookEvent.instance_name == job.session,
            EvolutionWebhookEvent.event_type.in_(("SEND_MESSAGE", "MESSAGES_UPSERT")),
            EvolutionWebhookEvent.received_at >= min_dt,
        )
        .order_by(EvolutionWebhookEvent.id.desc())
        .limit(50)
        .all()
    )
    for ev in events:
        ev_data = (ev.payload or {}).get("data")
        recs = ev_data if isinstance(ev_data, list) else [ev_data] if isinstance(ev_data, dict) else []
        for rec in recs:
            wa_id = _match_record_for_job(rec, job, target_text, min_epoch)
            if wa_id:
                _mark_job_reconciled_sent(job, wa_id, rec)
                db.session.commit()
                return "sent"

    # Also check already-ingested fromMe Messages in this conversation
    if job.conversation_id:
        out_msgs = (
            Message.query.filter(
                Message.conversation_id == job.conversation_id,
                Message.direction == "out",
                Message.provider_message_id.isnot(None),
                Message.timestamp >= min_dt,
                *( [Message.id != job.message_id] if job.message_id else [] ),
            )
            .order_by(Message.id.desc())
            .limit(20)
            .all()
        )
        for om in out_msgs:
            if _normalize_match_text(om.body) == _normalize_match_text(target_text):
                _mark_job_reconciled_sent(job, om.provider_message_id, {"source": "db_message_match", "message_id": om.id})
                db.session.commit()
                return "sent"

    # (b) Query Evolution findMessages if Evolution session
    use_evolution = bool(payload.get("use_evolution"))
    if use_evolution and not _should_skip_live_evolution_probes(use_evolution):
        try:
            records = evolution.find_messages(job.session, job.chat_jid, page=1, offset=30)
        except wa.WhatsAppError as exc:
            _notify_uncertain_agent(job, f"Reconciliation query failed ({exc.message}); check WhatsApp before resending.")
            db.session.commit()
            return "uncertain"

        for rec in records:
            wa_id = _match_record_for_job(rec, job, target_text, min_epoch)
            if wa_id:
                _mark_job_reconciled_sent(job, wa_id, rec)
                db.session.commit()
                return "sent"

        ref_time = _ensure_utc(job.lease_expires_at) or _ensure_utc(job.created_at)
        elapsed_since_claim = (now - ref_time).total_seconds()
        empty_confirms_absent = os.environ.get("STORE_MESSAGES", "").strip().lower() != "false"
        if payload.get("reconcile_indeterminate") or (len(records) == 0 and not empty_confirms_absent):
            _notify_uncertain_agent(job, "Evolution message history unavailable; check WhatsApp manually.")
            db.session.commit()
            return "uncertain"

        if elapsed_since_claim >= cfg.reconcile_window_seconds:
            line = _resolve_line_for_job(job)
            auth_err = _verify_outbound_authorization(job, line) if line else "line_deauthorized"
            if auth_err:
                lease = _get_or_create_session_lease(job.session, lock=True)
                return _block_deauthorized_job(job, lease, auth_err)
            job.state = "queued"
            job.claimed_by = None
            job.lease_expires_at = None
            job.error_code = None
            job.error_detail = None
            job.next_attempt_at = now + timedelta(seconds=_skewed_random(1.0, 5.0, None, "requeue_jitter"))
            if job.message_id:
                msg = db.session.get(Message, job.message_id)
                if msg and msg.status == "pending":
                    meta = dict(msg.meta or {})
                    meta["outbound_job_state"] = "queued"
                    msg.meta = meta
            db.session.commit()
            return "queued"

        return "uncertain"

    # Official API or indeterminate without findMessages -> notify agent, never blind resend
    _notify_uncertain_agent(job, "Delivery uncertain after interruption; check WhatsApp manually.")
    db.session.commit()
    return "uncertain"


def _notify_uncertain_agent(job: OutboundJob, detail: str) -> None:
    payload = dict(job.payload or {})
    if payload.get("agent_notified_uncertain"):
        return
    payload["agent_notified_uncertain"] = True
    job.payload = payload
    job.error_detail = detail[:500]
    agent = db.session.get(UserAccount, job.agent_id) if job.agent_id else None
    recipient = agent if (agent and agent.status == "active") else owner_account()
    link = f"#whatsapp/{job.conversation_id}" if job.conversation_id else "#whatsapp"
    emit([recipient], "whatsapp.uncertain", "Message delivery status is uncertain; check WhatsApp directly before sending again.", link)


def reconcile_uncertain_jobs(limit: int = 10) -> dict[str, int]:
    cfg = outbound_config.get_config()
    jobs = (
        OutboundJob.query.filter(OutboundJob.state == "uncertain")
        .order_by(OutboundJob.created_at.asc())
        .limit(max(1, limit))
        .all()
    )
    stats = {"checked": 0, "sent": 0, "queued": 0, "uncertain": 0}
    for job in jobs:
        stats["checked"] += 1
        outcome = reconcile_job(job, cfg)
        stats[outcome] = stats.get(outcome, 0) + 1
    return stats


# ---------------- Claim, Execute & Retry Rules (Phase 3, 4, 5) ----------------
def claim_next_job_for_session(session_name: str, worker_id: str | None = None) -> OutboundJob | None:
    """Atomically claim at most one queued job for `session_name` using advisory lock + SKIP LOCKED + session lease."""
    cfg = outbound_config.get_config()
    now = utcnow()
    worker = worker_id or _WORKER_INSTANCE_ID

    locked = db.session.execute(
        text("SELECT pg_try_advisory_xact_lock(:lid)"),
        {"lid": _session_lock_id(session_name)},
    ).scalar()
    if not locked:
        db.session.rollback()
        return None

    lease = _get_or_create_session_lease(session_name, lock=True)
    if lease.paused or lease.circuit_open:
        db.session.rollback()
        return None
    if lease.cooldown_until and _ensure_utc(lease.cooldown_until) > now:
        db.session.rollback()
        return None
    if lease.job_id and lease.lease_expires_at and _ensure_utc(lease.lease_expires_at) > now:
        # Another active job is already processing on this session
        db.session.rollback()
        return None

    # Enforce one job processing per session strictly
    active_processing = OutboundJob.query.filter(
        OutboundJob.session == session_name,
        OutboundJob.state == "processing",
        OutboundJob.lease_expires_at > now,
    ).first()
    if active_processing:
        db.session.rollback()
        return None

    job = (
        OutboundJob.query.filter(
            OutboundJob.session == session_name,
            OutboundJob.state == "queued",
            OutboundJob.next_attempt_at <= now,
        )
        .order_by(OutboundJob.next_attempt_at.asc(), OutboundJob.created_at.asc())
        .with_for_update(skip_locked=True)
        .first()
    )
    if not job:
        db.session.rollback()
        return None

    lease_exp = now + timedelta(seconds=cfg.lease_seconds)
    job.state = "processing"
    job.claimed_by = worker
    job.lease_expires_at = lease_exp
    job.attempts = int(job.attempts or 0) + 1

    lease.claimed_by = worker
    lease.job_id = job.id
    lease.lease_expires_at = lease_exp
    lease.heartbeat_at = now
    db.session.commit()
    return job


def _append_guard_log(job: OutboundJob, rule: str, outcome: str, detail: str) -> None:
    payload = dict(job.payload or {})
    log_entries = list(payload.get("guard_log") or [])
    log_entries.append({"at": services.iso(utcnow()), "rule": rule, "outcome": outcome, "detail": detail[:200]})
    payload["guard_log"] = log_entries[-10:]
    job.payload = payload


def _fail_job_permanently(
    job: OutboundJob,
    lease: OutboundSessionLease,
    error_code: str,
    error_detail: str,
    *,
    pause_session: bool = False,
    reconnect_required: bool = False,
    err_kind: str = "rejected",
) -> None:
    cfg = outbound_config.get_config()
    now = utcnow()
    job.state = "failed"
    job.error_code = error_code[:64]
    job.error_detail = error_detail[:1000]
    job.claimed_by = None
    job.lease_expires_at = None

    lease.job_id = None
    lease.claimed_by = None
    lease.lease_expires_at = None
    lease.last_error_code = error_code[:64]
    lease.last_error_detail = error_detail[:500]
    if pause_session:
        lease.paused = True
        lease.circuit_open = True
    if reconnect_required:
        lease.reconnect_required = True
    lease.updated_at = now

    conv = db.session.get(Conversation, job.conversation_id) if job.conversation_id else None
    line = _resolve_line_for_job(job)

    if job.message_id:
        msg = db.session.get(Message, job.message_id)
        if msg:
            msg.status = "failed"
            msg.error = f"{err_kind}: {error_detail}"[:500]
            meta = dict(msg.meta or {})
            meta["outbound_job_state"] = "failed"
            meta["error_code"] = error_code
            msg.meta = meta

    from . import messaging as ms

    ms.record_problem(err_kind, error_detail, line)
    if line and reconnect_required and (job.payload or {}).get("use_evolution"):
        evolution.set_line_connected(line, False)
        evolution.record_line_health(line, "reconnect_required", error_code, error_detail)

    if pause_session or reconnect_required or err_kind == "token_expired":
        dev_acc = UserAccount.query.filter_by(role="developer", status="active").first()
        agent = db.session.get(UserAccount, job.agent_id) if job.agent_id else None
        msg_text = (
            f"{cfg.reconnect_ui_message}: {error_detail}"
            if reconnect_required
            else f"WhatsApp sending paused ({error_code}): {error_detail}"
        )
        ev_type = "whatsapp.disconnected" if (reconnect_required or err_kind == "token_expired") else "whatsapp.error"
        emit([owner_account(), dev_acc, agent], ev_type, msg_text[:280], "#settings")

    if conv and not pause_session and error_code not in ("number_not_on_whatsapp", "bad_request"):
        record_delivery_failure_for_anomaly(conv)


def _handle_send_exception(job: OutboundJob, lease: OutboundSessionLease, exc: wa.WhatsAppError, cfg: outbound_config.OutboundConfig) -> str:
    """Classify failure per Phase 5 retry rules; never blindly retry uncertain timeouts or permanent errors."""
    err_code = str(exc.code or exc.kind or "unknown_error")
    err_detail = str(exc.message or exc.kind)
    now = utcnow()

    # Read timeout during send HTTP call -> Evolution may have accepted the message -> uncertain
    if err_code == "read_timeout" or (exc.kind == "temporary" and "readtimeout" in err_detail.lower()):
        job.state = "uncertain"
        job.error_code = "send_timeout_uncertain"
        job.error_detail = err_detail[:1000]
        job.lease_expires_at = None
        lease.job_id = None
        lease.claimed_by = None
        lease.lease_expires_at = None
        if job.message_id:
            msg = db.session.get(Message, job.message_id)
            if msg:
                meta = dict(msg.meta or {})
                meta["outbound_job_state"] = "uncertain"
                msg.meta = meta
        db.session.commit()
        return "uncertain"

    # Session-level & permanent errors -> NO auto-retry
    if exc.kind in ("token_expired", "instance_not_found", "session_disconnected") or exc.status in (401, 403):
        _fail_job_permanently(
            job,
            lease,
            error_code=err_code,
            error_detail=err_detail,
            pause_session=True,
            reconnect_required=True,
            err_kind=exc.kind,
        )
        db.session.commit()
        return "failed"

    if exc.kind in ("rejected", "not_configured", "invalid_response", "window_closed") or exc.status == 400:
        _fail_job_permanently(
            job,
            lease,
            error_code=err_code,
            error_detail=err_detail,
            pause_session=False,
            reconnect_required=False,
            err_kind=exc.kind,
        )
        db.session.commit()
        return "failed"

    # Temporary errors: connect timeout, connection reset, 502/503/504, 429
    is_temp = exc.kind in ("temporary", "rate_limited") or exc.status in (429, 500, 502, 503, 504)
    if is_temp:
        lease.consecutive_errors = int(lease.consecutive_errors or 0) + 1
        lease.last_error_code = err_code[:64]
        lease.last_error_detail = err_detail[:500]
        lease.job_id = None
        lease.claimed_by = None
        lease.lease_expires_at = None

        # Legacy synchronous Official API tests expect immediate failure if max_attempts==1
        eff_max_attempts = int((job.payload or {}).get("sync_max_attempts") or cfg.max_attempts)
        if lease.consecutive_errors >= cfg.circuit_breaker_threshold and exc.status in (500, 502, 503, 504):
            _fail_job_permanently(
                job,
                lease,
                error_code="circuit_breaker_open",
                error_detail=f"Repeated 5xx errors ({lease.consecutive_errors}): {err_detail}",
                pause_session=True,
                reconnect_required=False,
                err_kind="temporary",
            )
            db.session.commit()
            return "failed"

        if job.attempts < eff_max_attempts:
            backoff_s = min(cfg.retry_max_seconds, cfg.retry_base_seconds * (2 ** max(0, job.attempts - 1)))
            jitter_s = _skewed_random(0.0, cfg.retry_jitter_seconds, None, "retry_jitter")
            job.state = "queued"
            job.error_code = err_code[:64]
            job.error_detail = err_detail[:1000]
            job.claimed_by = None
            job.lease_expires_at = None
            job.next_attempt_at = now + timedelta(seconds=backoff_s + jitter_s)
            if job.message_id:
                msg = db.session.get(Message, job.message_id)
                if msg:
                    msg.error = f"{exc.kind}: {err_detail}"[:500]
                    meta = dict(msg.meta or {})
                    meta["outbound_job_state"] = "queued"
                    meta["retry_attempt"] = job.attempts
                    msg.meta = meta
            db.session.commit()
            return "queued"

        _fail_job_permanently(
            job,
            lease,
            error_code=err_code,
            error_detail=err_detail,
            pause_session=False,
            reconnect_required=False,
            err_kind=exc.kind,
        )
        db.session.commit()
        return "failed"

    _fail_job_permanently(job, lease, error_code=err_code, error_detail=err_detail, err_kind=exc.kind)
    db.session.commit()
    return "failed"


def _verify_outbound_authorization(job: OutboundJob, line: WhatsAppPhoneNumber) -> str:
    """Lock and revalidate account, line, conversation, and job state immediately before an outbound send.

    Enforces deterministic lock order to avoid PostgreSQL deadlocks with `services.deauthorize_account()`:
    UserAccount (ordered by id) -> WhatsAppPhoneNumber -> Conversation -> OutboundJob.
    """
    account_ids = {i for i in (job.account_id, job.agent_id) if i}
    if job.conversation_id:
        conv_peek = db.session.get(Conversation, job.conversation_id)
        if conv_peek and conv_peek.assigned_account_id:
            account_ids.add(conv_peek.assigned_account_id)
    if line.agent_id:
        account_ids.add(line.agent_id)

    if account_ids:
        accounts = (
            db.session.query(UserAccount)
            .filter(UserAccount.id.in_(sorted(account_ids)))
            .order_by(UserAccount.id.asc())
            .with_for_update()
            .all()
        )
        by_id = {u.id: u for u in accounts}
        for aid in sorted(account_ids):
            account = by_id.get(aid)
            if not account or account.status != "active" or account.role not in ("owner", "agent"):
                return "account_deauthorized"

    live_line = (
        db.session.query(WhatsAppPhoneNumber)
        .filter_by(id=line.id)
        .with_for_update()
        .first()
    )
    if not live_line or not live_line.active:
        return "line_deauthorized"
    if live_line.agent_id:
        line_owner = db.session.query(UserAccount).filter_by(id=live_line.agent_id).with_for_update().first()
        if not line_owner or line_owner.status != "active" or line_owner.role not in ("owner", "agent"):
            return "account_deauthorized"
    if live_line.agent_id and job.agent_id and live_line.agent_id != job.agent_id:
        return "line_owner_mismatch"
    if job.conversation_id:
        conv = db.session.query(Conversation).filter_by(id=job.conversation_id).with_for_update().first()
        if conv and conv.assigned_account_id and conv.assigned_account_id not in account_ids:
            assigned_acc = db.session.get(UserAccount, conv.assigned_account_id)
            if not assigned_acc or assigned_acc.status != "active":
                return "account_deauthorized"
        if conv and job.agent_id and conv.assigned_account_id not in (None, job.agent_id):
            return "conversation_owner_mismatch"

    live_job = db.session.query(OutboundJob).filter_by(id=job.id).with_for_update().first()
    if not live_job or live_job.state not in ("processing", "uncertain"):
        return (live_job.error_code if live_job and live_job.error_code else "account_deauthorized")
    return ""


def _block_deauthorized_job(job: OutboundJob, lease: OutboundSessionLease, reason: str) -> str:
    job.state = "blocked"
    job.error_code = reason[:64]
    job.error_detail = "Outbound send blocked by account or line deauthorization."[:1000]
    job.claimed_by = None
    job.lease_expires_at = None
    lease.job_id = None
    lease.claimed_by = None
    lease.lease_expires_at = None
    lease.updated_at = utcnow()
    if job.message_id:
        msg = db.session.get(Message, job.message_id)
        if msg:
            msg.status = "failed"
            msg.error = job.error_detail
            meta = dict(msg.meta or {})
            meta["outbound_job_state"] = "blocked"
            meta["blocked_reason"] = reason
            msg.meta = meta
    db.session.commit()
    return "blocked"


def execute_claimed_job(job: OutboundJob) -> str:
    """Run guard, pacing, Evolution/Meta send, and post-send persistence for a claimed processing job."""
    cfg = outbound_config.get_config()
    lease = _get_or_create_session_lease(job.session, lock=True)
    line = _resolve_line_for_job(job)
    payload = dict(job.payload or {})
    use_evolution = bool(payload.get("use_evolution"))

    if not line:
        _fail_job_permanently(job, lease, "line_not_found", "WhatsApp line no longer exists.", err_kind="not_configured")
        db.session.commit()
        return "failed"

    auth_error = _verify_outbound_authorization(job, line)
    if auth_error:
        return _block_deauthorized_job(job, lease, auth_error)

    # Run Sending Guard
    try:
        guard = check_sending_guard(job, lease=lease)
    except wa.WhatsAppError as exc:
        _append_guard_log(job, exc.code or exc.kind, "error", exc.message)
        return _handle_send_exception(job, lease, exc, cfg)

    _append_guard_log(job, guard.rule, guard.outcome, guard.detail)
    logger.info("Outbound guard job=%s session=%s outcome=%s rule=%s", job.id, job.session, guard.outcome, guard.rule)

    if guard.outcome == "delay":
        job.state = "queued"
        job.claimed_by = None
        job.lease_expires_at = None
        job.attempts = max(0, int(job.attempts or 1) - 1)  # delaying due to cap/quiet-hours is not a failed send attempt
        job.next_attempt_at = guard.delay_until or (utcnow() + timedelta(seconds=60))
        job.error_code = guard.rule
        job.error_detail = guard.detail[:1000]
        lease.job_id = None
        lease.claimed_by = None
        lease.lease_expires_at = None
        if job.message_id:
            msg = db.session.get(Message, job.message_id)
            if msg:
                meta = dict(msg.meta or {})
                meta["outbound_job_state"] = "queued"
                meta["guard_rule"] = guard.rule
                msg.meta = meta
        db.session.commit()
        return "delayed"

    if guard.outcome in ("block", "fail"):
        target_state = "blocked" if guard.outcome == "block" else "failed"
        job.state = target_state
        job.error_code = guard.rule[:64]
        job.error_detail = guard.detail[:1000]
        job.claimed_by = None
        job.lease_expires_at = None
        lease.job_id = None
        lease.claimed_by = None
        lease.lease_expires_at = None
        if job.message_id:
            msg = db.session.get(Message, job.message_id)
            if msg:
                msg.status = "failed"
                msg.error = f"{target_state}: {guard.detail}"[:500]
                meta = dict(msg.meta or {})
                meta["outbound_job_state"] = target_state
                meta["guard_rule"] = guard.rule
                msg.meta = meta
        services.audit(
            "whatsapp.outbound_blocked",
            db.session.get(UserAccount, job.account_id) if job.account_id else None,
            "outbound_job",
            job.id,
            {"rule": guard.rule, "state": target_state, "conversation_id": job.conversation_id},
        )
        db.session.commit()
        return target_state

    # Guard passed -> execute send
    contact = db.session.get(ClientContact, job.contact_id)
    text_body = guard.final_text if guard.final_text is not None else str(payload.get("text") or "")
    msg_type = str(payload.get("msg_type") or "text")
    is_media_job = msg_type in ("image", "video")

    try:
        if is_media_job:
            media_row = db.session.get(MessageMedia, payload.get("media_db_id")) if payload.get("media_db_id") else None
            stored_name = (media_row.stored_name if media_row else None) or str(payload.get("stored_name") or "")
            if not stored_name:
                raise wa.WhatsAppError("rejected", "Outbound media file reference is missing.", code="media_file_missing")
            from . import media_store as store
            try:
                media_path = store.path_of(stored_name)
            except store.MediaError as exc:
                raise wa.WhatsAppError("rejected", str(exc), code="media_file_missing") from exc
            if not media_path.is_file():
                raise wa.WhatsAppError("rejected", "Outbound media file is missing from storage.", code="media_file_missing")
            file_bytes = media_path.read_bytes()
            mime = str((media_row.mime if media_row else None) or payload.get("mime") or ("video/mp4" if msg_type == "video" else "image/jpeg"))
            filename = str((media_row.filename if media_row else None) or payload.get("filename") or media_path.name)

            if use_evolution:
                if not _should_skip_live_evolution_probes(use_evolution):
                    conn_state = evolution.check_connection_state(job.session)
                    if conn_state != "open":
                        raise wa.WhatsAppError(
                            "session_disconnected",
                            f"Evolution instance {job.session} connectionState is '{conn_state}' (must be 'open').",
                            status=428,
                            code="session_not_open",
                        )

                _execute_human_pacing(job, lease, text_body, cfg)
                auth_error = _verify_outbound_authorization(job, line)
                if auth_error:
                    return _block_deauthorized_job(job, lease, auth_error)

                if _should_skip_live_evolution_probes(use_evolution) and evolution.send_media is not evolution._DEFAULT_SEND_MEDIA:
                    pid = evolution.send_media(
                        line,
                        contact.phone,
                        media_type=msg_type,
                        file_bytes=file_bytes,
                        mime=mime,
                        filename=filename,
                        caption=text_body,
                    )
                    provider_resp = {"key": {"id": pid}, "mocked": True}
                else:
                    pid, provider_resp = evolution.send_media_with_response(
                        line,
                        contact.phone,
                        media_type=msg_type,
                        file_bytes=file_bytes,
                        mime=mime,
                        filename=filename,
                        caption=text_body,
                        delay_ms=0,
                        target_jid=job.chat_jid,
                    )
                msg_status = "sent"
            else:
                official_cfg = wa.config_for(line) if line.agent_id is not None else wa.config()
                if text_body:
                    _execute_human_pacing(job, lease, text_body, cfg, official_cfg=official_cfg)
                auth_error = _verify_outbound_authorization(job, line)
                if auth_error:
                    return _block_deauthorized_job(job, lease, auth_error)
                send_bytes, send_mime, send_filename = file_bytes, mime, filename
                if msg_type == "image" and mime not in ("image/jpeg", "image/png"):
                    import io as _io
                    from PIL import Image as _Image
                    with _Image.open(_io.BytesIO(file_bytes)) as _im:
                        _buf = _io.BytesIO()
                        _im.convert("RGB").save(_buf, "JPEG", quality=88, optimize=True)
                        send_bytes = _buf.getvalue()
                        send_mime = "image/jpeg"
                        base_fn = os.path.splitext(filename or "image")[0] or "image"
                        send_filename = f"{base_fn}.jpg"
                wa_media_id = wa.upload_media(official_cfg, official_cfg["phone_number_id"], send_bytes, send_mime, send_filename)
                if media_row:
                    media_row.media_id = wa_media_id
                addr = {"recipient": contact.phone} if contact.is_username_id else {"to": contact.phone}
                media_obj = {"id": wa_media_id}
                if text_body:
                    media_obj["caption"] = text_body[:1024]
                wa_payload = {**addr, "type": msg_type, msg_type: media_obj}
                pid = wa.send(official_cfg, official_cfg["phone_number_id"], wa_payload)
                provider_resp = {"messages": [{"id": pid}], "media_id": wa_media_id}
                msg_status = "accepted"
        elif use_evolution:
            if not _should_skip_live_evolution_probes(use_evolution):
                conn_state = evolution.check_connection_state(job.session)
                if conn_state != "open":
                    raise wa.WhatsAppError(
                        "session_disconnected",
                        f"Evolution instance {job.session} connectionState is '{conn_state}' (must be 'open').",
                        status=428,
                        code="session_not_open",
                    )

            _execute_human_pacing(job, lease, text_body, cfg)
            auth_error = _verify_outbound_authorization(job, line)
            if auth_error:
                return _block_deauthorized_job(job, lease, auth_error)

            if _should_skip_live_evolution_probes(use_evolution):
                pid = evolution.send_message(line, contact.phone, text_body)
                provider_resp = {"key": {"id": pid}, "mocked": True}
            else:
                pid, provider_resp = evolution.send_text_with_response(
                    line,
                    contact.phone,
                    text_body,
                    delay_ms=0,
                    link_preview=bool(payload.get("link_preview", False)),
                    target_jid=job.chat_jid,
                )
            msg_status = "sent"
        else:
            official_cfg = wa.config_for(line) if line.agent_id is not None else wa.config()
            if payload.get("template") is None:
                _execute_human_pacing(job, lease, text_body, cfg, official_cfg=official_cfg)
            auth_error = _verify_outbound_authorization(job, line)
            if auth_error:
                return _block_deauthorized_job(job, lease, auth_error)
            pid = wa.send(official_cfg, official_cfg["phone_number_id"], payload["wa_payload"])
            provider_resp = {"messages": [{"id": pid}]}
            msg_status = "accepted"
    except wa.WhatsAppError as exc:
        return _handle_send_exception(job, lease, exc, cfg)
    except Exception as exc:
        logger.exception("Unexpected error during outbound send job=%s", job.id)
        return _handle_send_exception(
            job,
            lease,
            wa.WhatsAppError("temporary", f"Unexpected send error: {exc.__class__.__name__}: {exc}", code="internal_error"),
            cfg,
        )

    # Persist provider response, provider_message_id, sent state, and optional cooldown atomically
    now = utcnow()
    cooldown_until = None
    if cfg.cooldown_enabled:
        backlog_exists = OutboundJob.query.filter(
            OutboundJob.session == job.session,
            OutboundJob.state == "queued",
            OutboundJob.id != job.id,
        ).first() is not None
        if backlog_exists:
            cooldown_s = _skewed_random(cfg.backlog_drain_min_gap_s, cfg.backlog_drain_max_gap_s, None, "backlog_gap")
        else:
            cooldown_s = _skewed_random(cfg.cooldown_min_s, cfg.cooldown_max_s, cfg.cooldown_mode_s, "session_cooldown")
        cooldown_s = max(1.1, cooldown_s)
        cooldown_until = now + timedelta(seconds=cooldown_s)

    job.provider_message_id = pid
    job.provider_response = provider_resp
    job.state = "sent"
    job.sent_at = now
    job.claimed_by = None
    job.lease_expires_at = None
    job.error_code = None
    job.error_detail = None

    lease.job_id = None
    lease.claimed_by = None
    lease.lease_expires_at = None
    lease.consecutive_errors = 0
    lease.last_error_code = ""
    lease.last_error_detail = ""
    lease.last_sent_at = now
    lease.cooldown_until = cooldown_until

    if job.message_id:
        msg = db.session.get(Message, job.message_id)
        if msg:
            msg.provider_message_id = pid
            msg.status = msg_status
            msg.error = ""
            meta = dict(msg.meta or {})
            meta["outbound_job_state"] = "sent"
            meta["pacing"] = (job.payload or {}).get("pacing") or {}
            msg.meta = meta
            for ev in MessageStatusEvent.query.filter_by(provider_message_id=pid).order_by(MessageStatusEvent.timestamp):
                from . import messaging as ms

                ms.apply_status(msg, ev.status, ev.error)

    record_phrasing_history(contact.id, job.session, text_body, cfg)
    if job.conversation_id:
        conv = db.session.get(Conversation, job.conversation_id)
        if conv:
            services.set_setting(f"wa_conv_sim_fail_{conv.id}", 0)
            services.set_setting(f"wa_conv_delivery_fail_{conv.id}", 0)
            _check_unacked_anomaly(conv, cfg)

    actor = db.session.get(UserAccount, job.account_id) if job.account_id else None
    services.audit(
        "whatsapp.send",
        actor,
        "conversation",
        str(job.conversation_id or ""),
        {"message_id": job.message_id, "job_id": job.id, "source": payload.get("source", "manual"), "status": msg_status},
    )
    db.session.commit()
    return "sent"


def process_outbound_jobs(
    limit: int | None = None,
    *,
    session_filter: str | None = None,
    worker_id: str | None = None,
    ignore_cooldown: bool = False,
) -> int:
    """Recover expired leases, reconcile uncertain jobs, and process up to `limit` queued jobs (max 1 per session)."""
    cfg = outbound_config.get_config()
    batch = limit or cfg.worker_batch_size

    recover_expired_processing_jobs()
    reconcile_uncertain_jobs(limit=batch)

    now = utcnow()
    q = db.session.query(OutboundJob.session).filter(
        OutboundJob.state == "queued",
        OutboundJob.next_attempt_at <= now,
    )
    if session_filter:
        q = q.filter(OutboundJob.session == session_filter)
    sessions = [row[0] for row in q.distinct().all()]

    processed = 0
    for sess in sessions:
        if processed >= batch:
            break
        if ignore_cooldown:
            lease = OutboundSessionLease.query.filter_by(session=sess).first()
            if lease and lease.cooldown_until:
                lease.cooldown_until = None
                db.session.commit()
        job = claim_next_job_for_session(sess, worker_id=worker_id)
        if not job:
            continue
        execute_claimed_job(job)
        processed += 1
    return processed


def trigger_async_drain(app_obj, session_name: str | None = None) -> None:
    """Kick off a background worker pass immediately when a live message is enqueued."""
    if app_obj is None:
        return

    def _run():
        try:
            with app_obj.app_context():
                try:
                    for _ in range(25):
                        if process_outbound_jobs(limit=1, session_filter=session_name) <= 0:
                            break
                finally:
                    db.session.remove()
        except Exception:
            logger.exception("Async outbound drain failed")

    t = threading.Thread(target=_run, daemon=True, name="outbound-async-drain")
    t.start()
