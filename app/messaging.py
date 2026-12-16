"""WhatsApp conversations: webhook ingestion, sending, media, routing, access control."""
import hashlib
import os
import re
import uuid
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from flask import current_app
from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import defer

from . import agents_data, clients_service, link_analysis, media_store as store, outbound_config, outbound_queue, services
from .errors import ApiError
from .extensions import db
from .integrations import evolution, whatsapp as wa
from .leads import facebook_urls_in
from .models import (AIProcessingRun, AIResponseDecision, CentralProperty, ClientContact, Conversation,
                     ConversationAssignment, FacebookPost, Lead, LinkPreviewCache, MediaJob, MediaPendingDeletion,
                     Message, MessageMedia, MessageStatusEvent, OutboundJob, PropertyInquiry, UserAccount,
                     WhatsAppPhoneNumber, utcnow)
from .permissions import can
from .workflow import emit, owner_account

WINDOW = timedelta(hours=24)  # WhatsApp customer-service window
RANK = {"pending": 0, "accepted": 1, "sent": 2, "delivered": 3, "read": 4}
MEDIA_KINDS = {"image", "video", "audio", "document", "sticker"}
ALLOWED_MEDIA = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp", "video/mp4": ".mp4", "video/3gpp": ".3gp",
                 "video/webm": ".webm", "video/quicktime": ".mov",
                 "audio/ogg": ".ogg", "audio/mpeg": ".mp3", "audio/mp4": ".m4a", "audio/aac": ".aac", "audio/amr": ".amr",
                 "application/pdf": ".pdf", "text/plain": ".txt", "application/msword": ".doc",
                 "application/vnd.ms-excel": ".xls", "application/vnd.ms-powerpoint": ".ppt",
                 "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
                 "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": ".xlsx",
                 "application/vnd.openxmlformats-officedocument.presentationml.presentation": ".pptx",
                 "text/csv": ".csv", "application/zip": ".zip"}
INLINE_MEDIA = ("image/", "audio/", "video/", "application/pdf")
MAGIC = {"image/jpeg": b"\xff\xd8\xff", "image/png": b"\x89PNG", "application/pdf": b"%PDF"}
OUTBOUND_MEDIA_EXT = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "video/mp4": ".mp4",
    "video/webm": ".webm",
    "video/3gpp": ".3gp",
    "video/quicktime": ".mov",
}
OUTBOUND_MEDIA_LIMITS = {
    "image": 15 * 1024 * 1024,
    "video": 64 * 1024 * 1024,
}


def _sniff_outbound_media(head: bytes, mime: str) -> str | None:
    """Verify magic bytes for outbound WhatsApp images and videos; returns 'image' | 'video' | None."""
    if mime == "image/jpeg" and head.startswith(b"\xff\xd8\xff"):
        return "image"
    if mime == "image/png" and head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image"
    if mime == "image/webp" and head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image"
    if mime in ("video/mp4", "video/3gpp") and len(head) >= 8 and head[4:8] == b"ftyp":
        return "video"
    if mime == "video/quicktime" and len(head) >= 8 and head[4:8] in (b"ftyp", b"moov", b"mdat", b"wide", b"free"):
        return "video"
    if mime == "video/webm" and head.startswith(b"\x1a\x45\xdf\xa3"):
        return "video"
    return None


def max_media_bytes():
    return int(float(os.environ.get("WHATSAPP_MEDIA_MAX_MB", "16")) * 1048576)


def media_dir():
    p = Path(current_app.config["MEDIA_DIR"]) / "whatsapp"
    p.mkdir(parents=True, exist_ok=True)
    return p


def digits(s):
    return re.sub(r"\D", "", s or "")


def sender_id(m, *, agent_code="", line_id=None):
    """Who sent an inbound message. Normalizes Egyptian formats and keeps unresolved `@lid` session-scoped."""
    raw = str(m.get("from") or m.get("from_user_id") or "").strip()
    if m.get("from"):
        if str(raw).startswith("lid:"):
            return str(raw)[:64], raw
        norm = clients_service.normalize_client_phone(raw, agent_code=agent_code, line_id=line_id)
        return norm or digits(raw), raw
    return (raw[:64] if re.fullmatch(r"[A-Za-z0-9._:\-]{3,64}", raw) else ""), raw


def contact_key(c):
    return c.get("wa_id") or c.get("user_id")


def _ts(value):
    try:
        return datetime.fromtimestamp(int(value), tz=timezone.utc)
    except (TypeError, ValueError, OverflowError, OSError):
        return utcnow()


ISSUES_KEY = "wa_webhook_issues"
CAIRO = ZoneInfo("Africa/Cairo")
_UNSET = object()


def record_issue(reason, detail, line=None):
    """Remember why a webhook request was rejected or ignored, so the developer can see it instead of guessing.
    Keeps the last 10 and never stores payloads or secrets."""
    where = f"line {line.id}" if line is not None else "shared"
    now = utcnow()
    entry = {"at": services.iso(now), "reason": reason, "detail": detail[:300], "where": where, "count": 1}

    def _mutate(items):
        items = list(items or [])
        if items and all(items[0][k] == entry[k] for k in ("reason", "detail", "where")):
            if (now - datetime.fromisoformat(items[0]["at"])).total_seconds() < 5:
                return items  # a burst of the same problem: do not write on every request
            entry["count"] = items[0]["count"] + 1
            items = items[1:]
        return [entry, *items][:10]

    services.update_setting(ISSUES_KEY, [], _mutate)


def issues_for(line):
    where = f"line {line.id}"
    return [i for i in services.get_setting(ISSUES_KEY, []) if i["where"] == where]


def record_problem(kind, message, line=None):
    account = db.session.get(UserAccount, line.agent_id) if line and line.agent_id else None
    line_label = account.display_name if account else "shared company" if line else None
    services.set_setting("wa_last_error", {"at": services.iso(utcnow()), "kind": kind, "message": str(message)[:300],
                                           "account": line_label})


# ---------------- numbers, contacts, conversations ----------------
def known_number(phone_number_id, line):
    """Accept events for the specific line being called, or the shared company line that the app is configured for."""
    if line is not None:
        return line if line.active and phone_number_id and line.phone_number_id == phone_number_id else None
    if not phone_number_id:
        return None
    row = WhatsAppPhoneNumber.query.filter_by(phone_number_id=phone_number_id, active=True).first()
    if row:
        return row
    shared = wa.config().get("phone_number_id")
    if phone_number_id == shared:
        row = WhatsAppPhoneNumber.query.filter_by(phone_number_id=phone_number_id).first()
        if not row:
            row = WhatsAppPhoneNumber(phone_number_id=phone_number_id, display_number="", active=True)
            db.session.add(row)
            db.session.flush()
        return row
    return None


def get_contact(phone, name, *, agent_id=None, source="whatsapp", connected_at=None):
    return clients_service.atomic_register_or_get_contact(
        phone,
        name or "",
        agent_id=agent_id,
        source=source,
        connected_at=connected_at,
    )


def get_conversation(contact, number):
    conv = Conversation.query.filter_by(contact_id=contact.id, number_id=number.id).first()
    if conv:
        return conv
    aid = number.agent_id or number.default_agent_id  # an agent's own line always belongs to that agent; shared company lines follow their default routing
    agent = db.session.get(UserAccount, aid) if aid else None
    active_aid = agent.id if agent and agent.status == "active" else None
    counts_analytics = not (
        contact.primary_agent_id is not None
        and active_aid is not None
        and contact.primary_agent_id != active_aid
    )
    try:
        with db.session.begin_nested():
            conv = Conversation(
                contact_id=contact.id,
                number_id=number.id,
                assigned_account_id=active_aid,
                counts_for_analytics=counts_analytics,
            )
            db.session.add(conv)
            db.session.flush()
            db.session.add(ConversationAssignment(conversation_id=conv.id, account_id=conv.assigned_account_id, assigned_by_code=None))
            db.session.add(Lead(contact_id=contact.id, conversation_id=conv.id, source="whatsapp"))
    except IntegrityError:
        conv = Conversation.query.filter_by(contact_id=contact.id, number_id=number.id).first()
    return conv


# ---------------- webhook ingestion ----------------
def ingest(payload, line):
    """Persist everything in the payload. Safe to call repeatedly with the same payload."""
    stats = {"messages": 0, "duplicates": 0, "statuses": 0, "ignored": 0}
    for entry in payload.get("entry") or []:
        for change in entry.get("changes") or []:
            value = change.get("value") or {}
            seen = str((value.get("metadata") or {}).get("phone_number_id") or "")[:40]
            number = known_number(seen, line)
            if not number:
                stats["ignored"] += 1
                expected = (line.phone_number_id if line is not None else wa.config().get("phone_number_id")) or "not set"
                record_issue("unknown_number", f"Meta sent an event for phone number ID {seen or '(none)'}, but this app is set up for {expected}. "
                             "Use the Phone number ID of the number people are messaging (WhatsApp > API Setup).", line)
                continue
            services.set_setting(f"wa_last_webhook_at_{number.id}", services.iso(utcnow()))
            statuses = value.get("statuses") or []
            messages = value.get("messages") or []

            # Fast-path for webhook status echo storms: update status directly without contact parsing overhead
            if statuses and not messages:
                for s in statuses:
                    stats["statuses"] += 1 if ingest_status(s) else 0
                continue

            names = {contact_key(c): (c.get("profile") or {}).get("name") for c in value.get("contacts") or []}
            for m in messages:
                r = ingest_message(number, m, names)
                stats["messages" if r == "new" else "duplicates" if r == "duplicate" else "ignored"] += 1
            for s in statuses:
                stats["statuses"] += 1 if ingest_status(s) else 0
            for err in value.get("errors") or []:
                record_problem("webhook_error", f"{err.get('code')}: {err.get('title') or err.get('message')}")
                emit([owner_account()], "whatsapp.error", f"WhatsApp reported a problem: {err.get('title') or err.get('code')}", "#settings")
    if line is not None:
        services.set_setting(f"wa_last_webhook_at_{line.id}", services.iso(utcnow()))
    return stats


def _extract(m):
    t = m.get("type", "unknown")
    meta, media, body = {}, None, ""
    if t == "text":
        body = (m.get("text") or {}).get("body", "")
    elif t in MEDIA_KINDS and isinstance(m.get(t), dict) and m[t].get("id"):
        o = m[t]
        body = o.get("caption", "")
        media = {"media_id": str(o["id"]), "mime": (o.get("mime_type") or "").split(";")[0].lower(),
                 "filename": (o.get("filename") or "")[:120], "sha256": o.get("sha256", "")}
        if t == "audio":
            meta["voice"] = bool(o.get("voice"))  # a recorded voice note, as opposed to an audio file
        if t == "sticker":
            meta["animated"] = bool(o.get("animated"))
    elif t == "location" and isinstance(m.get("location"), dict):
        loc = m["location"]
        meta = {"latitude": loc.get("latitude"), "longitude": loc.get("longitude"),
                "name": (loc.get("name") or "")[:200], "address": (loc.get("address") or "")[:300]}
        body = " ".join(x for x in (loc.get("name"), loc.get("address")) if x) or "Shared a location"
    elif t == "button":
        body = (m.get("button") or {}).get("text", "")
    elif t == "interactive":
        i = m.get("interactive") or {}
        body = (i.get(i.get("type")) or {}).get("title", "")
    elif t == "reaction":
        body = (m.get("reaction") or {}).get("emoji", "")  # empty emoji = the reaction was removed
        meta = {"reaction_to": (m.get("reaction") or {}).get("message_id", "")}
    elif t == "contacts" and isinstance(m.get("contacts"), list):
        cards = []
        for c in m["contacts"][:10]:
            if isinstance(c, dict):
                name = ((c.get("name") or {}).get("formatted_name") or "")[:120]
                phones = [str(p.get("phone") or p.get("wa_id") or "")[:30] for p in (c.get("phones") or []) if isinstance(p, dict)][:5]
                cards.append({"name": name, "phones": [p for p in phones if p]})
        meta = {"contacts": cards}
        body = ", ".join(c["name"] for c in cards if c["name"]) or "Shared a contact"
    else:
        meta = {"unsupported": True, "original_type": t}
        t = "unsupported"
    if m.get("errors"):
        meta["errors"] = m["errors"]
    return t, body, meta, media


def clear_whatsapp_message_events(conv_id: int, *, up_to_ts=None) -> int:
    """Mark unread whatsapp.message ActivityEvent notifications for `conv_id` as read."""
    if not conv_id:
        return 0
    from .models import ActivityEvent

    q = ActivityEvent.query.filter(
        ActivityEvent.type == "whatsapp.message",
        ActivityEvent.read_at.is_(None),
        or_(
            ActivityEvent.link == f"#whatsapp/{conv_id}",
            ActivityEvent.link.like(f"#whatsapp/{conv_id}?%"),
        ),
    )
    if up_to_ts is not None:
        q = q.filter(ActivityEvent.created_at <= up_to_ts)
    return int(q.update({"read_at": utcnow()}, synchronize_session=False) or 0)


def sync_whatsapp_message_events_for_conversation(conv) -> int:
    """Keep whatsapp.message ActivityEvent read state aligned with a conversation's unread messages."""
    if conv is None or not getattr(conv, "id", None):
        return 0
    if int(getattr(conv, "unread_count", 0) or 0) <= 0:
        return clear_whatsapp_message_events(conv.id)
    first_unread = (
        Message.query.filter(
            Message.conversation_id == conv.id,
            Message.direction == "in",
            Message.msg_type != "reaction",
            Message.status != "read",
        )
        .order_by(Message.created_at.asc(), Message.id.asc())
        .first()
    )
    if first_unread is None:
        return clear_whatsapp_message_events(conv.id)
    if first_unread.created_at is not None:
        return clear_whatsapp_message_events(conv.id, up_to_ts=first_unread.created_at)
    return 0


def mark_inbound_read_up_to(msg) -> int:
    """Mark an inbound message and all earlier unread inbound messages in its conversation as read."""
    from sqlalchemy import and_

    if msg is None or msg.direction != "in" or not msg.conversation_id:
        return 0
    conv = db.session.get(Conversation, msg.conversation_id)
    if conv is None:
        return 0
    if msg.timestamp is not None:
        covered = or_(
            Message.timestamp < msg.timestamp,
            and_(Message.timestamp == msg.timestamp, Message.id <= msg.id),
        )
    else:
        covered = Message.id <= msg.id
    updated = int(
        Message.query.filter(
            Message.conversation_id == conv.id,
            Message.direction == "in",
            Message.status != "read",
            covered,
        ).update({"status": "read"}, synchronize_session=False)
        or 0
    )
    msg.status = "read"
    remaining = int(
        Message.query.filter(
            Message.conversation_id == conv.id,
            Message.direction == "in",
            Message.msg_type != "reaction",
            Message.status != "read",
        ).count()
        or 0
    )
    db.session.query(Conversation).filter_by(id=conv.id).update(
        {Conversation.unread_count: remaining}, synchronize_session=False
    )
    conv.unread_count = remaining
    sync_whatsapp_message_events_for_conversation(conv)
    return updated


def reconcile_conversation_read_state(conv) -> int:
    """Apply smart read rule: everything at or above the latest user/agent outbound message is read."""
    from sqlalchemy import and_

    if conv is None or not getattr(conv, "id", None):
        return 0
    latest_out = (
        Message.query.filter(
            Message.conversation_id == conv.id,
            Message.direction == "out",
            Message.msg_type != "reaction",
            Message.source != "ai",
            Message.status != "failed",
        )
        .order_by(Message.timestamp.desc(), Message.id.desc())
        .first()
    )
    if latest_out is not None and latest_out.timestamp is not None:
        cutoff_ts = latest_out.timestamp
        cutoff_sec = cutoff_ts.replace(microsecond=0)
        out_is_linked_phone = bool(isinstance(latest_out.meta, dict) and latest_out.meta.get("from_linked_phone"))
        if out_is_linked_phone:
            # Native WhatsApp timestamps are whole-second epochs; any inbound message at or before
            # the agent's native WhatsApp reply second is covered (even on out-of-order delivery).
            covered_cond = Message.timestamp <= cutoff_ts
        else:
            covered_cond = or_(
                Message.timestamp < cutoff_sec,
                and_(Message.timestamp <= cutoff_ts, Message.id < latest_out.id),
            )
        Message.query.filter(
            Message.conversation_id == conv.id,
            Message.direction == "in",
            covered_cond,
            Message.status != "read",
        ).update({"status": "read"}, synchronize_session=False)
        covered_in_ids = db.session.query(Message.id).filter(
            Message.conversation_id == conv.id,
            Message.direction == "in",
            covered_cond,
        )
        AIProcessingRun.query.filter(
            AIProcessingRun.status == "pending",
            AIProcessingRun.started_at.is_(None),
            AIProcessingRun.message_id.in_(covered_in_ids),
        ).update({"status": "skipped", "error_kind": "already_answered", "finished_at": utcnow()}, synchronize_session=False)
        unread_cnt = (
            Message.query.filter(
                Message.conversation_id == conv.id,
                Message.direction == "in",
                Message.msg_type != "reaction",
                Message.status != "read",
                ~covered_cond,
            ).count()
        )
    else:
        unread_cnt = (
            Message.query.filter(
                Message.conversation_id == conv.id,
                Message.direction == "in",
                Message.msg_type != "reaction",
                Message.status != "read",
            ).count()
        )
    unread_val = int(unread_cnt or 0)
    db.session.query(Conversation).filter_by(id=conv.id).update(
        {Conversation.unread_count: unread_val}, synchronize_session=False
    )
    conv.unread_count = unread_val
    sync_whatsapp_message_events_for_conversation(conv)
    return unread_val


def ingest_message(number, m, names):
    pid = m.get("id")
    line_agent = _active_agent(number.agent_id or number.default_agent_id)
    phone, raw_from = sender_id(
        m,
        agent_code=line_agent.account_code if line_agent else "",
        line_id=number.id if number else None,
    )
    if not pid or not phone:
        record_issue("unknown_sender", "A message arrived with neither `from` nor a usable `from_user_id`, so it was ignored.")
        return "ignored"
    msg_ts = _ts(m.get("timestamp"))
    is_history_sync = bool(m.get("is_history_sync"))
    contact = get_contact(
        phone,
        names.get(raw_from),
        agent_id=line_agent.id if line_agent else None,
        source="whatsapp",
        connected_at=msg_ts,
    )
    conv = get_conversation(contact, number)
    if Message.query.filter_by(conversation_id=conv.id, provider_message_id=pid).first():
        return "duplicate"  # webhook retry
    # the AI only ever answers a client's first message (any later one is left to the agent)
    mtype, body, meta, media = _extract(m)
    context_links = [str(u).strip() for u in (m.get("context_links") or []) if isinstance(u, str) and str(u).strip()]
    if context_links:
        meta = {**meta, "context_links": context_links}
    context_title = str(m.get("context_title") or "").strip()[:300]
    if context_title:
        meta = {**meta, "context_title": context_title}
    context_body = str(m.get("context_body") or "").strip()[:2000]
    if context_body:
        meta = {**meta, "context_body": context_body}
    detected_ids = list(link_analysis.extract_all_property_ids(body))
    if context_body:
        for cid in link_analysis.extract_all_property_ids(context_body):
            if cid not in detected_ids:
                detected_ids.append(cid)
    if context_title:
        for cid in link_analysis.extract_all_property_ids(context_title):
            if cid not in detected_ids:
                detected_ids.append(cid)
    if detected_ids:
        meta = {**meta, "detected_property_ids": detected_ids[:10]}
    first_from_client = not (Message.query.join(Conversation, Conversation.id == Message.conversation_id)
                             .filter(Conversation.contact_id == contact.id, Message.direction == "in", Message.body != "",
                                     Message.msg_type != "reaction").first())
    session_active = False
    if not first_from_client:
        human_msg = Message.query.filter(Message.conversation_id == conv.id, Message.direction == "out", Message.source == "manual").first()
        escalated = AIResponseDecision.query.filter(AIResponseDecision.conversation_id == conv.id, AIResponseDecision.decision == "escalate").first()
        last_ai = Message.query.filter(Message.conversation_id == conv.id, Message.direction == "out", Message.source == "ai").order_by(Message.id.desc()).first()
        session_active = bool(last_ai and not human_msg and not escalated)

    if is_history_sync:
        meta = {**meta, "is_historical": True}
    latest_human_out = (
        Message.query.filter(
            Message.conversation_id == conv.id,
            Message.direction == "out",
            Message.msg_type != "reaction",
            Message.source != "ai",
            Message.status != "failed",
        )
        .order_by(Message.timestamp.desc(), Message.id.desc())
        .first()
    )
    out_is_linked_phone = bool(
        latest_human_out is not None
        and isinstance(latest_human_out.meta, dict)
        and latest_human_out.meta.get("from_linked_phone")
    )
    already_read_above_reply = bool(
        latest_human_out is not None
        and latest_human_out.timestamp is not None
        and (
            msg_ts <= latest_human_out.timestamp
            if out_is_linked_phone
            else msg_ts < latest_human_out.timestamp.replace(microsecond=0)
        )
    )
    already_read_from_provider = bool(m.get("already_read"))
    already_read = already_read_above_reply or already_read_from_provider

    receiving_agent = _effective_conv_agent(conv, number)
    owner_agent = _active_agent(contact.primary_agent_id)
    is_conflict = bool(owner_agent is not None and receiving_agent is not None and owner_agent.id != receiving_agent.id)
    counts_for_analytics = bool(not is_conflict and conv.counts_for_analytics)

    msg = Message(conversation_id=conv.id, direction="in", provider_message_id=pid, msg_type=mtype, body=body, sender_phone=phone[:64],
                  recipient_phone=(number.display_number or number.phone_number_id or "")[:64], timestamp=msg_ts,
                  status="read" if already_read else "received",
                  meta=meta, context_provider_id=(m.get("context") or {}).get("id"),
                  counts_for_analytics=counts_for_analytics)
    try:
        with db.session.begin_nested():
            db.session.add(msg)
            db.session.flush()
    except IntegrityError:
        return "duplicate"  # two deliveries raced; the other one won
    if media:
        db.session.add(MessageMedia(message_id=msg.id, **media))
    if not is_history_sync:
        link_analysis.queue_message(msg)
    agents_data.process_message_for_inquiries(msg, conv=conv, line=number)

    # Burst debounce handling: aggregate rapid bursts into a single pending run
    pending_burst_run = (AIProcessingRun.query.join(Message, Message.id == AIProcessingRun.message_id)
                         .filter(Message.conversation_id == conv.id, AIProcessingRun.status == "pending",
                                 AIProcessingRun.started_at.is_(None)).order_by(AIProcessingRun.id.desc()).first())

    debounce_seconds = 0 if (current_app and current_app.config.get("TESTING")) else 3
    if not is_history_sync and not already_read and (first_from_client or session_active) and body.strip() and mtype != "reaction":
        if pending_burst_run and debounce_seconds > 0:
            pending_burst_run.message_id = msg.id
            pending_burst_run.next_attempt_at = utcnow() + timedelta(seconds=debounce_seconds + 1)
        else:
            run_kwargs = {"message_id": msg.id}
            if debounce_seconds > 0:
                run_kwargs["next_attempt_at"] = utcnow() + timedelta(seconds=debounce_seconds)
            db.session.add(AIProcessingRun(**run_kwargs))
    conv.last_message_at = max(msg.timestamp, conv.last_message_at or msg.timestamp)
    if mtype != "reaction":
        if not is_history_sync and not already_read:
            db.session.query(Conversation).filter_by(id=conv.id).update(
                {Conversation.unread_count: Conversation.unread_count + 1}, synchronize_session=False)
        conv.last_inbound_at = max(msg.timestamp, conv.last_inbound_at or msg.timestamp)
        reconcile_client_agent_on_inbound(contact, conv, number, msg, is_history_sync=is_history_sync)
        if not is_history_sync and (body or "").strip() and outbound_config.get_config().guard_and_anomaly_enabled:
            _, is_anomaly, matched_kw = outbound_queue.detect_inbound_opt_out_or_anomaly(body)
            if is_anomaly:
                outbound_queue.flag_chat_anomaly(conv, "customer_spam_report", f"Customer sent alert phrase: {matched_kw}")
        if not is_history_sync:
            from . import surveys
            surveys.on_conversation_message(conv, contact, body, direction="in", is_history_sync=is_history_sync)
    if not is_history_sync:
        _note_facebook(conv, body, extra_urls=context_links)
    if already_read:
        reconcile_conversation_read_state(conv)
    agent = db.session.get(UserAccount, conv.assigned_account_id) if conv.assigned_account_id else None
    if mtype != "reaction" and not is_history_sync and not already_read:
        active_agent = agent if agent and agent.status == "active" else None
        link = f"#whatsapp/{conv.id}" + (f"?agent={agent.account_code}" if not active_agent and agent and agent.role == "agent" else "")
        emit([active_agent or owner_account()], "whatsapp.message", f"New message from {contact.label}", link)
    return "new"


def _active_agent(account_id):
    if not account_id:
        return None
    acc = db.session.get(UserAccount, account_id)
    return acc if acc and acc.status == "active" else None


def _effective_conv_agent(conv, line=None):
    line = line or (db.session.get(WhatsAppPhoneNumber, conv.number_id) if conv and conv.number_id else None)
    for aid in (
        conv.assigned_account_id if conv else None,
        line.agent_id if line else None,
        line.default_agent_id if line else None,
    ):
        ag = _active_agent(aid)
        if ag:
            return ag
    return None


def _find_agent_conversation_id(contact_id, agent_id):
    line_ids = [r[0] for r in db.session.query(WhatsAppPhoneNumber.id).filter_by(agent_id=agent_id).all()]
    cond = Conversation.assigned_account_id == agent_id
    if line_ids:
        cond = or_(cond, Conversation.number_id.in_(line_ids))
    existing = (
        Conversation.query.filter(Conversation.contact_id == contact_id, cond)
        .order_by(Conversation.id.desc())
        .first()
    )
    return existing.id if existing else None


def _emit_cross_agent_warning(contact, conv, receiving_agent, owner_agent, *, msg=None, source="client_owner", is_history_sync=False):
    return clients_service.record_conflict_and_maybe_alert(
        contact,
        conv,
        receiving_agent,
        owner_agent,
        msg=msg,
        source=source,
        is_history_sync=is_history_sync,
    )


def reconcile_client_agent_on_inbound(contact, conv, number, msg, *, is_history_sync=False):
    """Connect each client to their primary agent, and record/alert conflicts if they message a different agent."""
    receiving_agent = _effective_conv_agent(conv, number)
    owner_agent = _active_agent(contact.primary_agent_id)

    if owner_agent is None:
        if receiving_agent is not None:
            contact.primary_agent_id = receiving_agent.id
            contact.agent_connected_at = utcnow()
            contact.connection_source = "whatsapp"
        return

    if receiving_agent is not None and owner_agent.id != receiving_agent.id:
        _emit_cross_agent_warning(
            contact,
            conv,
            receiving_agent,
            owner_agent,
            msg=msg,
            source="client_owner",
            is_history_sync=is_history_sync,
        )


def reconcile_post_agent_attribution(url, fb_post):
    """Attribute client ownership from a scraped Facebook post when unestablished and alert if sent to another agent."""
    if not fb_post or not fb_post.attributed_agent_id:
        return
    post_agent = _active_agent(fb_post.attributed_agent_id)
    if post_agent is None:
        return

    candidates = (
        Message.query.filter(
            Message.direction == "in",
            or_(
                Message.meta.contains({"context_links": [url]}),
                Message.body.contains(url),
                Message.body.contains(url.rstrip("/")),
            ),
        )
        .order_by(Message.id.desc())
        .limit(50)
        .all()
    )
    for msg in candidates:
        if url not in link_analysis.message_urls(msg):
            continue
        conv = db.session.get(Conversation, msg.conversation_id)
        if not conv:
            continue
        contact = db.session.get(ClientContact, conv.contact_id)
        if not contact:
            continue
        line = db.session.get(WhatsAppPhoneNumber, conv.number_id) if conv.number_id else None
        receiving_agent = _effective_conv_agent(conv, line)
        existing_owner = _active_agent(contact.primary_agent_id)

        other_conv_exists = (
            Conversation.query.filter(Conversation.contact_id == contact.id, Conversation.id != conv.id).first()
            is not None
        )
        earlier_in_conv = (
            Message.query.filter(
                Message.conversation_id == conv.id,
                Message.direction == "in",
                Message.id < msg.id,
            ).first()
            is not None
        )
        just_created_via_this_msg = (
            existing_owner is None
            or (
                contact.connection_source == "whatsapp"
                and not other_conv_exists
                and not earlier_in_conv
                and receiving_agent is not None
                and existing_owner.id == receiving_agent.id
            )
        )
        if just_created_via_this_msg:
            contact.primary_agent_id = post_agent.id
            contact.agent_connected_at = utcnow()
            contact.connection_source = "facebook_post"
            if receiving_agent is not None and receiving_agent.id != post_agent.id:
                conv.counts_for_analytics = False
                msg.counts_for_analytics = False
                PropertyInquiry.query.filter_by(trigger_message_id=msg.id).update(
                    {"counts_for_analytics": False}, synchronize_session=False
                )
                if not (isinstance(msg.meta, dict) and msg.meta.get("cross_agent_warning")):
                    _emit_cross_agent_warning(contact, conv, receiving_agent, post_agent, msg=msg, source="facebook_post")
        elif (
            existing_owner is not None
            and receiving_agent is not None
            and existing_owner.id != receiving_agent.id
            and not (isinstance(msg.meta, dict) and msg.meta.get("cross_agent_warning"))
        ):
            PropertyInquiry.query.filter_by(trigger_message_id=msg.id).update(
                {"counts_for_analytics": False}, synchronize_session=False
            )
            _emit_cross_agent_warning(contact, conv, receiving_agent, existing_owner, msg=msg, source="client_owner")


def _note_facebook(conv, body, extra_urls=None):
    from .leads import normalize_facebook_url

    urls = list(facebook_urls_in(body))
    for raw in extra_urls or ():
        norm = normalize_facebook_url(raw)
        if norm and norm not in urls:
            urls.append(norm)
    direct_codes = link_analysis.extract_property_codes(body)
    if not urls and not direct_codes:
        return
    lead = Lead.query.filter_by(conversation_id=conv.id).order_by(Lead.id.desc()).first()
    if not lead:
        return
    if urls:
        lead.source, lead.source_url = "facebook", urls[0]
        p = CentralProperty.query.filter(CentralProperty.facebook_urls.contains([urls[0]]), CentralProperty.status != "deleted").first()
        if p:
            lead.property_id = p.id
            return
    if direct_codes and not lead.property_id:
        p = CentralProperty.query.filter(CentralProperty.code == direct_codes[0], CentralProperty.status != "deleted").first()
        if p:
            lead.property_id = p.id


def ingest_status(s, number=None):
    pid, status = s.get("id"), s.get("status")
    if not pid or status not in ("sent", "delivered", "read", "failed"):
        return False
    err = (s.get("errors") or [{}])[0] if status == "failed" else {}
    ev = MessageStatusEvent(provider_message_id=pid, status=status, timestamp=_ts(s.get("timestamp")), error=err)
    try:
        with db.session.begin_nested():
            db.session.add(ev)
    except IntegrityError:
        return False  # duplicate delivery

    from_me = s.get("from_me")
    if from_me is False:
        if status == "read":
            q_in = Message.query.filter_by(provider_message_id=pid, direction="in")
            if number is not None:
                q_in = q_in.join(Conversation, Conversation.id == Message.conversation_id).filter(Conversation.number_id == number.id)
            in_msg = q_in.first()
            if in_msg:
                mark_inbound_read_up_to(in_msg)
        return True

    q = Message.query.filter_by(provider_message_id=pid, direction="out")
    if number is not None:
        q = q.join(Conversation, Conversation.id == Message.conversation_id).filter(Conversation.number_id == number.id)
    msg = q.first()
    if msg:
        apply_status(msg, status, err)
        return True

    if from_me is None and status == "read":
        q_in = Message.query.filter_by(provider_message_id=pid, direction="in")
        if number is not None:
            q_in = q_in.join(Conversation, Conversation.id == Message.conversation_id).filter(Conversation.number_id == number.id)
        in_msg = q_in.first()
        if in_msg:
            mark_inbound_read_up_to(in_msg)
    return True


def apply_status(msg, status, err=None):
    if status == "failed":
        if msg.status in ("delivered", "read"):
            return
        msg.status = "failed"
        msg.error = f"{(err or {}).get('code', '')}: {(err or {}).get('title') or (err or {}).get('message') or 'Delivery failed'}".strip(": ")
        sender = UserAccount.query.filter_by(account_code=msg.sent_by_code).first() if msg.sent_by_code else None
        conv = db.session.get(Conversation, msg.conversation_id)
        emit([sender or (db.session.get(UserAccount, conv.assigned_account_id) if conv.assigned_account_id else owner_account())],
             "whatsapp.failed", "A WhatsApp message could not be delivered", f"#whatsapp/{conv.id}")
        if conv:
            outbound_queue.record_delivery_failure_for_anomaly(conv)
    elif RANK[status] > RANK.get(msg.status, -1):
        msg.status = status


# ---------------- access ----------------
def owner_agent_scope(code):
    if not code:
        return None
    account = UserAccount.query.filter(
        UserAccount.account_code == code, UserAccount.role.in_(("agent", "owner"))
    ).first()
    if not account:
        raise ApiError(400, "invalid_agent", "Choose an existing agent or owner account.")
    return account


def _owner_scope_matches(conv, agent):
    line = db.session.get(WhatsAppPhoneNumber, conv.number_id)
    if agent is None:
        return conv.assigned_account_id is None and (line is None or line.agent_id is None)
    if line and line.agent_id is not None:
        return line.agent_id == agent.id
    return conv.assigned_account_id == agent.id


def conv_visible(actor, conv, owner_agent=None):
    if actor.role == "owner":
        return _owner_scope_matches(conv, owner_agent)
    if not can(actor, "whatsapp.view_assigned"):
        return False
    return conv.assigned_account_id == actor.id or services.get_setting("whatsapp_visibility", "assigned") == "all_agents"


def get_visible_conversation(actor, cid, owner_agent=None):
    conv = db.session.get(Conversation, cid)
    if not conv or not conv_visible(actor, conv, owner_agent):
        raise ApiError(404, "not_found", "Conversation not found.")
    return conv


def can_send(actor, conv):
    return actor.role == "owner" or (can(actor, "whatsapp.send") and conv.assigned_account_id == actor.id)


def visible_conversations_query(actor, owner_agent=None):
    q = Conversation.query
    if actor.role == "owner":
        line_ids = db.session.query(WhatsAppPhoneNumber.id)
        if owner_agent is None:
            line_ids = line_ids.filter(WhatsAppPhoneNumber.agent_id.is_(None))
            return q.filter(Conversation.assigned_account_id.is_(None), Conversation.number_id.in_(line_ids))
        dedicated_lines = line_ids.filter(WhatsAppPhoneNumber.agent_id == owner_agent.id)
        shared_lines = db.session.query(WhatsAppPhoneNumber.id).filter(WhatsAppPhoneNumber.agent_id.is_(None))
        return q.filter(or_(
            Conversation.number_id.in_(dedicated_lines),
            (Conversation.assigned_account_id == owner_agent.id) & Conversation.number_id.in_(shared_lines),
        ))
    if not can(actor, "whatsapp.view_assigned"):
        return q.filter(Conversation.id == -1)
    if services.get_setting("whatsapp_visibility", "assigned") == "all_agents":
        return q
    return q.filter(Conversation.assigned_account_id == actor.id)


# ---------------- sending ----------------
def send_message(actor, conv, text=None, template=None, source="manual", forwarded=False,
                 *, idempotency_key=None, extra_payload=None):
    conv = Conversation.query.filter_by(id=conv.id).with_for_update().one()
    if source == "manual" and AIResponseDecision.query.filter_by(conversation_id=conv.id, status="processing").first():
        raise ApiError(409, "approval_in_progress", "An AI suggestion is being sent. Try again in a moment.")
    number = db.session.get(WhatsAppPhoneNumber, conv.number_id)
    if number is None:
        raise ApiError(404, "not_found", "Conversation does not have a valid WhatsApp number.")
    use_evolution = evolution.is_evolution_active() or str(number.phone_number_id or "").startswith("evo:")
    cfg = None
    if use_evolution:
        if not (evolution.instance_name_for_line(number) or number.display_number):
            raise ApiError(503, "not_configured", "WhatsApp Evolution line is not configured yet. Connect it via QR code in Developer Settings.")
    else:
        if number.agent_id is not None:
            cfg = wa.config_for(number)  # dedicated agent line
        elif number.default_agent_id is not None:
            cfg = wa.config()  # shared company line routed to the assigned agent's default account
        else:
            raise ApiError(409, "no_own_line", "This older conversation is not on any account's own WhatsApp line, so it can be read but not replied to.")
        if not wa.configured(cfg):
            raise ApiError(503, "not_configured", "WhatsApp is not configured for this line. Ask your developer to finish its setup.")
    errors = {}
    if template is not None:
        if not (isinstance(template, dict) and re.fullmatch(r"[a-z0-9_]{1,512}", str(template.get("name", "")))
                and re.fullmatch(r"[A-Za-z_]{2,10}", str(template.get("language", "")))):
            errors["template"] = "Provide an approved template name and language code."
        else:
            components = template.get("components", [])
            if not isinstance(components, list) or len(components) > 10 or any(
                not isinstance(component, dict) or component.get("type") not in ("header", "body", "button")
                or not isinstance(component.get("parameters", []), list) or len(component.get("parameters", [])) > 20
                for component in components
            ):
                errors["template"] = "Provide up to 10 valid template components with at most 20 parameters each."
            else:
                for component in components:
                    for parameter in component.get("parameters", []):
                        if not isinstance(parameter, dict) or parameter.get("type") not in ("text", "currency", "date_time", "payload"):
                            errors["template"] = "Each template parameter needs a supported type."
                            break
                        if parameter["type"] == "text" and (not isinstance(parameter.get("text"), str) or len(parameter["text"]) > 1024):
                            errors["template"] = "Text template parameters must be strings of up to 1024 characters."
                            break
                        if parameter["type"] == "payload" and (not isinstance(parameter.get("payload"), str) or len(parameter["payload"]) > 128):
                            errors["template"] = "Payload template parameters must be strings of up to 128 characters."
                            break
    else:
        if not isinstance(text, str) or not text.strip() or len(text) > 4096:
            errors["text"] = "Write a message of up to 4096 characters."
        elif not use_evolution and (not conv.last_inbound_at or utcnow() - conv.last_inbound_at > WINDOW):
            raise ApiError(409, "window_closed", "The 24-hour reply window has closed. Send an approved template instead.")
    if errors:
        services._fail(errors)
    contact = db.session.get(ClientContact, conv.contact_id)
    # a phone number goes in `to`; a WhatsApp username ID (no phone number known) goes in `recipient`
    addr = {"recipient": contact.phone} if contact.is_username_id else {"to": contact.phone}
    if template is not None:
        template_payload = {"name": template["name"], "language": {"code": template["language"]}}
        if template.get("components"):
            template_payload["components"] = template["components"]
        payload = {**addr, "type": "template", "template": template_payload}
        body = f"[template: {template['name']}]"
    else:
        outgoing_text = text if forwarded else text.strip()
        payload, body = {**addr, "type": "text", "text": {"body": outgoing_text, "preview_url": False}}, outgoing_text
    msg_meta = {"manually_forwarded": True} if forwarded else {}
    if use_evolution:
        msg_meta["provider"] = "evolution"
    out_detected_ids = link_analysis.extract_all_property_ids(body)
    if out_detected_ids:
        msg_meta["detected_property_ids"] = out_detected_ids
    msg = Message(conversation_id=conv.id, direction="out", msg_type="template" if template is not None else "text", body=body,
                  sender_phone=(number.display_number or number.phone_number_id or "")[:64], recipient_phone=contact.phone[:64], status="pending",
                  sent_by_code=actor.account_code if actor else None, source=source, timestamp=utcnow(),
                  meta=msg_meta, counts_for_analytics=bool(conv.counts_for_analytics))
    db.session.add(msg)
    db.session.flush()
    agents_data.process_message_for_inquiries(msg, conv=conv, line=number)
    if source != "survey":
        from . import surveys
        surveys.on_conversation_message(conv, contact, msg.body, direction="out", source=source)
    if source == "manual":
        AIResponseDecision.query.filter_by(conversation_id=conv.id, status="pending", decision="approval").update(
            {"status": "dismissed", "handled_by_code": actor.account_code if actor else None}, synchronize_session=False)
    job_payload = {
        "source": source,
        "text": body,
        "msg_type": "template" if template is not None else "text",
        "template": template,
        "forwarded": bool(forwarded),
        "link_preview": False,
        "allow_regeneration": source in ("ai", "assisted"),
        "use_gemini_variation": source in ("ai", "assisted"),
    }
    if not use_evolution:
        job_payload["wa_payload"] = payload
        job_payload["official_cfg_meta"] = {"phone_number_id": (cfg or {}).get("phone_number_id")}
        if current_app and current_app.config.get("TESTING") and not current_app.config.get("OUTBOUND_QUEUE_ASYNC_ONLY"):
            job_payload["sync_max_attempts"] = 1
    if isinstance(extra_payload, dict):
        job_payload.update(extra_payload)
    job = outbound_queue.enqueue_outbound_job(
        line=number,
        contact=contact,
        conv=conv,
        msg=msg,
        actor=actor,
        use_evolution=use_evolution,
        payload=job_payload,
        idempotency_key=idempotency_key,
    )
    conv.last_message_at = msg.timestamp
    if source != "ai":
        reconcile_conversation_read_state(conv)
    db.session.commit()  # enqueue is a DB write only; nothing calls WhatsApp/Evolution outside the worker
    if (
        job.state == "queued"
        and current_app
        and current_app.config.get("TESTING")
        and not current_app.config.get("OUTBOUND_QUEUE_ASYNC_ONLY", False)
    ):
        outbound_queue.process_outbound_jobs(limit=1, session_filter=job.session, ignore_cooldown=True)
        msg = db.session.get(Message, msg.id)
    elif job.state == "queued" and current_app and not current_app.config.get("TESTING"):
        outbound_queue.trigger_async_drain(current_app._get_current_object(), job.session)
    return msg


def _resolve_send_line(conv, source="manual"):
    """Lock conversation, check AI approval lock, and resolve line + provider config."""
    conv = Conversation.query.filter_by(id=conv.id).with_for_update().one()
    if source == "manual" and AIResponseDecision.query.filter_by(conversation_id=conv.id, status="processing").first():
        raise ApiError(409, "approval_in_progress", "An AI suggestion is being sent. Try again in a moment.")
    number = db.session.get(WhatsAppPhoneNumber, conv.number_id)
    if number is None:
        raise ApiError(404, "not_found", "Conversation does not have a valid WhatsApp number.")
    use_evolution = evolution.is_evolution_active() or str(number.phone_number_id or "").startswith("evo:")
    cfg = None
    if use_evolution:
        if not (evolution.instance_name_for_line(number) or number.display_number):
            raise ApiError(503, "not_configured", "WhatsApp Evolution line is not configured yet. Connect it via QR code in Developer Settings.")
    else:
        if number.agent_id is not None:
            cfg = wa.config_for(number)
        elif number.default_agent_id is not None:
            cfg = wa.config()
        else:
            raise ApiError(409, "no_own_line", "This older conversation is not on any account's own WhatsApp line, so it can be read but not replied to.")
        if not wa.configured(cfg):
            raise ApiError(503, "not_configured", "WhatsApp is not configured for this line. Ask your developer to finish its setup.")
    return conv, number, use_evolution, cfg


def send_media_bytes(
    actor,
    conv,
    *,
    data: bytes,
    mime: str,
    filename: str,
    kind: str | None = None,
    caption: str = "",
    source: str = "manual",
    forwarded: bool = False,
    idempotency_key: str | None = None,
    extra_meta: dict | None = None,
    extra_payload: dict | None = None,
):
    """Validate, store, and enqueue an outbound WhatsApp image or video message."""
    conv, number, use_evolution, cfg = _resolve_send_line(conv, source=source)
    if not use_evolution and (not conv.last_inbound_at or utcnow() - conv.last_inbound_at > WINDOW):
        raise ApiError(409, "window_closed", "The 24-hour reply window has closed. Send an approved template instead.")

    clean_mime = str(mime or "").split(";", 1)[0].strip().lower()
    if clean_mime not in OUTBOUND_MEDIA_EXT:
        raise ApiError(415, "unsupported_type", "Send a JPEG, PNG, WebP image or an MP4, WebM, 3GP, MOV video.")
    if not data:
        raise ApiError(400, "no_file", "Choose a file to send.")
    sniffed = _sniff_outbound_media(data[:16], clean_mime)
    if not sniffed or (kind and sniffed != kind):
        raise ApiError(415, "content_mismatch", "The file content does not match its type.")
    if len(data) > OUTBOUND_MEDIA_LIMITS[sniffed]:
        raise ApiError(413, "too_large", f"{sniffed.title()} files can be at most {OUTBOUND_MEDIA_LIMITS[sniffed] // 1048576} MB.")

    clean_caption = str(caption or "").strip()
    if len(clean_caption) > 1024:
        services._fail({"caption": "Captions can be at most 1024 characters."})

    clean_filename = re.sub(r"[^\w.\- ]", "_", str(filename or f"{sniffed}{OUTBOUND_MEDIA_EXT[clean_mime]}"))[:120]
    stored = uuid.uuid4().hex + OUTBOUND_MEDIA_EXT[clean_mime]
    mdir = media_dir()
    final_path = mdir / stored
    tmp_path = mdir / (stored + ".part")
    tmp_path.write_bytes(data)
    os.replace(tmp_path, final_path)

    digest = hashlib.sha256(data).hexdigest()
    width = height = None
    fmt = None
    if sniffed == "image":
        try:
            width, height, fmt = store.inspect(final_path)
        except store.MediaError:
            width = height = None
            fmt = None

    contact = db.session.get(ClientContact, conv.contact_id)
    msg_meta = {"manually_forwarded": True} if forwarded else {}
    if use_evolution:
        msg_meta["provider"] = "evolution"
    msg_meta["media_id"] = digest
    if isinstance(extra_meta, dict):
        msg_meta.update(extra_meta)
    out_detected_ids = link_analysis.extract_all_property_ids(clean_caption) if clean_caption else []
    if out_detected_ids:
        msg_meta["detected_property_ids"] = out_detected_ids

    msg = Message(
        conversation_id=conv.id,
        direction="out",
        msg_type=sniffed,
        body=clean_caption,
        sender_phone=(number.display_number or number.phone_number_id or "")[:64],
        recipient_phone=contact.phone[:64],
        status="pending",
        sent_by_code=actor.account_code if actor else None,
        source=source,
        timestamp=utcnow(),
        meta=msg_meta,
        counts_for_analytics=bool(conv.counts_for_analytics),
    )
    db.session.add(msg)
    db.session.flush()

    media_row = MessageMedia(
        message_id=msg.id,
        media_id=f"out:{uuid.uuid4().hex[:24]}",
        mime=clean_mime,
        filename=clean_filename,
        sha256=digest,
        stored_name=stored,
        size=len(data),
        status="stored",
        received_at=msg.timestamp,
        original_name=stored,
        original_size=len(data),
        width=width,
        height=height,
        original_width=width,
        original_height=height,
        format=fmt,
        checksum=digest,
        opt_status="none",
    )
    db.session.add(media_row)
    db.session.flush()

    agents_data.process_message_for_inquiries(msg, conv=conv, line=number)
    if source != "survey":
        from . import surveys
        surveys.on_conversation_message(conv, contact, msg.body, direction="out", source=source)
    if source == "manual":
        AIResponseDecision.query.filter_by(conversation_id=conv.id, status="pending", decision="approval").update(
            {"status": "dismissed", "handled_by_code": actor.account_code if actor else None}, synchronize_session=False
        )

    job_payload = {
        "source": source,
        "text": clean_caption,
        "msg_type": sniffed,
        "media_db_id": media_row.id,
        "media_id": digest,
        "stored_name": stored,
        "mime": clean_mime,
        "filename": clean_filename,
        "forwarded": bool(forwarded),
        "link_preview": False,
        "allow_regeneration": False,
        "use_gemini_variation": False,
    }
    if not use_evolution:
        job_payload["official_cfg_meta"] = {"phone_number_id": (cfg or {}).get("phone_number_id")}
        if current_app and current_app.config.get("TESTING") and not current_app.config.get("OUTBOUND_QUEUE_ASYNC_ONLY"):
            job_payload["sync_max_attempts"] = 1
    if isinstance(extra_payload, dict):
        job_payload.update(extra_payload)

    job = outbound_queue.enqueue_outbound_job(
        line=number,
        contact=contact,
        conv=conv,
        msg=msg,
        actor=actor,
        use_evolution=use_evolution,
        payload=job_payload,
        idempotency_key=idempotency_key,
    )
    conv.last_message_at = msg.timestamp
    if source != "ai":
        reconcile_conversation_read_state(conv)
    db.session.commit()

    if (
        job.state == "queued"
        and current_app
        and current_app.config.get("TESTING")
        and not current_app.config.get("OUTBOUND_QUEUE_ASYNC_ONLY", False)
    ):
        outbound_queue.process_outbound_jobs(limit=1, session_filter=job.session, ignore_cooldown=True)
        msg = db.session.get(Message, msg.id)
    elif job.state == "queued" and current_app and not current_app.config.get("TESTING"):
        outbound_queue.trigger_async_drain(current_app._get_current_object(), job.session)
    return msg


def send_media_message(actor, conv, file, caption="", *, source="manual", forwarded=False, idempotency_key=None, extra_payload=None):
    """Send an uploaded Werkzeug FileStorage image or video in a WhatsApp conversation."""
    if file is None or not getattr(file, "filename", ""):
        raise ApiError(400, "no_file", "Choose an image or video file to send.")
    mime = (getattr(file, "mimetype", "") or "").split(";", 1)[0].strip().lower()
    if mime not in OUTBOUND_MEDIA_EXT:
        raise ApiError(415, "unsupported_type", "Send a JPEG, PNG, WebP image or an MP4, WebM, 3GP, MOV video.")
    max_read = OUTBOUND_MEDIA_LIMITS["video"] + 1
    data = file.read(max_read)
    return send_media_bytes(
        actor,
        conv,
        data=data,
        mime=mime,
        filename=file.filename,
        caption=caption,
        source=source,
        forwarded=forwarded,
        idempotency_key=idempotency_key,
        extra_payload=extra_payload,
    )


def forward_property_to_conversation(actor, conv, prop, *, text=None, media_ids=None, idempotency_key=None):
    """Forward a CentralProperty's ad text and all its images and videos to a WhatsApp conversation."""
    from . import properties as props_svc
    from .models import PropertyMedia

    ad_text = (
        str(text).strip()
        if text is not None
        else ((prop.ad or "").strip() or props_svc.format_property_ad(prop))
    )

    q = PropertyMedia.query.filter(
        PropertyMedia.property_id == prop.id,
        PropertyMedia.kind.in_(("image", "video")),
    ).order_by(PropertyMedia.id.asc())
    all_media = q.all()
    if media_ids is not None:
        wanted = {int(mid) for mid in media_ids if str(mid).isdigit()}
        selected_media = [m for m in all_media if m.id in wanted]
    else:
        selected_media = all_media

    pdir = props_svc.media_dir()
    media_payloads = []
    for pm in selected_media:
        fpath = pdir / pm.stored_name
        if not fpath.is_file():
            current_app.logger.warning("Property %s media %s missing on disk (%s); skipping forward", prop.code, pm.id, pm.stored_name)
            continue
        try:
            data = fpath.read_bytes()
        except OSError:
            continue
        if data:
            media_payloads.append((pm, data))

    if not ad_text and not media_payloads:
        raise ApiError(400, "nothing_to_forward", "This property has no ad text or media to forward.")

    batch_id = uuid.uuid4().hex
    sent_messages = []

    if ad_text:
        text_key = f"{idempotency_key}:text" if idempotency_key else None
        msg = send_message(
            actor,
            conv,
            text=ad_text,
            source="manual",
            forwarded=True,
            idempotency_key=text_key,
            extra_payload={"property_forward_batch_id": batch_id, "property_code": prop.code},
        )
        sent_messages.append(msg)

    for idx, (pm, data) in enumerate(media_payloads):
        mkey = f"{idempotency_key}:media:{pm.id}:{idx}" if idempotency_key else None
        msg = send_media_bytes(
            actor,
            conv,
            data=data,
            mime=pm.mime,
            filename=pm.filename,
            kind=pm.kind,
            caption="",
            source="manual",
            forwarded=True,
            idempotency_key=mkey,
            extra_meta={
                "property_code": prop.code,
                "property_media_id": pm.id,
                "forwarded_property": True,
            },
            extra_payload={
                "property_forward_batch_id": batch_id,
                "property_code": prop.code,
            },
        )
        sent_messages.append(msg)

    return sent_messages


def _purge_message_rows(msg_ids):
    """Delete messages, dependent AI/media DB rows, and stored media files on disk."""
    ids = [int(mid) for mid in (msg_ids or []) if mid is not None]
    if not ids:
        return 0
    AIProcessingRun.query.filter(AIProcessingRun.message_id.in_(ids)).delete(synchronize_session=False)
    AIResponseDecision.query.filter(AIResponseDecision.sent_message_id.in_(ids)).update(
        {"sent_message_id": None}, synchronize_session=False
    )
    OutboundJob.query.filter(OutboundJob.message_id.in_(ids)).update(
        {"message_id": None}, synchronize_session=False
    )
    PropertyInquiry.query.filter(PropertyInquiry.trigger_message_id.in_(ids)).delete(synchronize_session=False)
    PropertyInquiry.query.filter(PropertyInquiry.replied_message_id.in_(ids)).update(
        {"replied_message_id": None}, synchronize_session=False
    )
    media_rows = MessageMedia.query.filter(MessageMedia.message_id.in_(ids)).all()
    media_ids = [m.id for m in media_rows]
    mdir = media_dir()
    for m in media_rows:
        for name in (m.stored_name, m.original_name, m.thumb_name, m.preview_name):
            if not name:
                continue
            ok, _ = store.delete_file(name)
            if not ok:
                fpath = mdir / name
                if fpath.is_file():
                    try:
                        fpath.unlink()
                    except OSError:
                        pass
    if media_ids:
        MediaJob.query.filter(MediaJob.media_id.in_(media_ids)).delete(synchronize_session=False)
        MediaPendingDeletion.query.filter(MediaPendingDeletion.media_id.in_(media_ids)).delete(synchronize_session=False)
        MessageMedia.query.filter(MessageMedia.id.in_(media_ids)).delete(synchronize_session=False)
    deleted = Message.query.filter(Message.id.in_(ids)).delete(synchronize_session=False)
    return int(deleted or 0)


def _delete_conversation_row(conv):
    """Remove an empty or fully-purged Conversation and its dependent metadata."""
    cid = conv.id
    ConversationAssignment.query.filter_by(conversation_id=cid).delete(synchronize_session=False)
    AIResponseDecision.query.filter_by(conversation_id=cid).delete(synchronize_session=False)
    OutboundJob.query.filter_by(conversation_id=cid).delete(synchronize_session=False)
    Lead.query.filter_by(conversation_id=cid).update({"conversation_id": None}, synchronize_session=False)
    db.session.delete(conv)


def delete_message(actor, conv, message_id):
    msg = Message.query.filter_by(id=message_id, conversation_id=conv.id).first()
    if not msg:
        raise ApiError(404, "not_found", "Message not found.")
    _purge_message_rows([msg.id])
    db.session.flush()
    latest = Message.query.filter_by(conversation_id=conv.id).order_by(Message.id.desc()).first()
    conv.last_message_at = (latest.timestamp or latest.created_at) if latest else None
    latest_in = Message.query.filter_by(conversation_id=conv.id, direction="in").order_by(Message.id.desc()).first()
    conv.last_inbound_at = (latest_in.timestamp or latest_in.created_at) if latest_in else None
    services.audit("whatsapp.message_delete", actor, "message", str(message_id), {"conversation_id": conv.id})
    db.session.commit()
    return True


def delete_conversation(actor, conv):
    """Delete a conversation, all its messages and stored media, plus the client's PFP if no chats remain."""
    contact_id = conv.contact_id
    conv_id = conv.id
    msg_ids = [mid for (mid,) in db.session.query(Message.id).filter_by(conversation_id=conv_id).all()]
    _purge_message_rows(msg_ids)
    _delete_conversation_row(conv)
    db.session.flush()
    evolution.cleanup_contact_avatar_if_unlinked(contact_id)
    services.audit("whatsapp.conversation_delete", actor, "conversation", str(conv_id), {"contact_id": contact_id})
    db.session.commit()
    return True


# ---------------- serialization ----------------
def serialize_media(media):
    return {"id": media.id, "mime": media.mime, "filename": media.filename, "size": media.size, "status": media.status,
            "error": media.error, "protected": bool(media.protected), "thumb": bool(media.thumb_name),
            "width": media.width, "height": media.height, "opt_stage": media.opt_stage, "opt_status": media.opt_status}


PREVIEW = {"image": "\U0001F4F7 Photo", "video": "\U0001F3A5 Video", "audio": "\U0001F3B5 Audio", "sticker": "Sticker",
           "location": "\U0001F4CD Location", "contacts": "\U0001F464 Contact", "document": "\U0001F4C4 Document"}


def preview_text(m):
    """One line for the conversation list: the text if there is any, otherwise what kind of thing was sent."""
    if m.msg_type == "reaction":
        return "Reaction"
    if m.body:
        return m.body[:120]
    if m.msg_type == "audio" and (m.meta or {}).get("voice"):
        return "\U0001F3A4 Voice message"
    return PREVIEW.get(m.msg_type, "")


def serialize_message(
    m,
    link_previews=None,
    media=_UNSET,
    property_references=None,
    detected_property_ids=None,
    reply_to=None,
):
    if media is _UNSET:
        media = MessageMedia.query.filter_by(message_id=m.id).first()
    ctx_pid = m.context_provider_id or ((m.meta or {}).get("context_provider_id") if isinstance(m.meta, dict) else None)
    return {"id": m.id, "provider_id": m.provider_message_id, "direction": m.direction, "type": m.msg_type, "body": m.body,
            "status": m.status, "error": m.error, "timestamp": services.iso(m.timestamp), "source": m.source,
            "sent_by": m.sent_by_code, "meta": m.meta, "media": serialize_media(media) if media else None,
            "context_provider_id": ctx_pid,
            "reply_to": reply_to,
            "link_previews": link_previews or [],
            "property_references": property_references or [],
            "detected_property_ids": detected_property_ids or []}


def serialize_messages(messages, actor):
    rows = list(messages)
    if not rows:
        return []
    msg_ids = [msg.id for msg in rows]
    media_by_msg = {
        row.message_id: row
        for row in MessageMedia.query.filter(MessageMedia.message_id.in_(msg_ids)).all()
    }
    conv_ids = {msg.conversation_id for msg in rows if msg.conversation_id}
    ctx_pids = {
        (msg.context_provider_id or (msg.meta or {}).get("context_provider_id"))
        for msg in rows
    } - {None, ""}
    quoted_by_pid = {}
    if ctx_pids and conv_ids:
        for q in (
            Message.query.filter(
                Message.conversation_id.in_(conv_ids),
                Message.provider_message_id.in_(ctx_pids),
            ).all()
        ):
            quoted_by_pid[(q.conversation_id, q.provider_message_id)] = q
            quoted_by_pid.setdefault((None, q.provider_message_id), q)
    urls_by_message, all_urls = {}, set()
    direct_codes_by_msg = {}
    direct_ids_by_msg = {}
    for msg in rows:
        urls = link_analysis.message_urls(msg) if msg.direction == "in" else []
        urls_by_message[msg.id] = urls
        all_urls.update(urls)
        direct_codes_by_msg[msg.id] = link_analysis.extract_property_codes(msg.body)
        direct_ids_by_msg[msg.id] = link_analysis.extract_all_property_ids(msg.body)
    hashes = {url: hashlib.sha256(url.encode("utf-8")).hexdigest() for url in all_urls}
    hash_values = list(hashes.values())
    if hash_values:
        cache_pairs = (
            db.session.query(
                LinkPreviewCache,
                (LinkPreviewCache.image_data.isnot(None) & (func.octet_length(LinkPreviewCache.image_data) > 0)),
            )
            .options(defer(LinkPreviewCache.image_data))
            .filter(LinkPreviewCache.url_hash.in_(hash_values))
            .all()
        )
    else:
        cache_pairs = []
    cache_by_hash = {row.url_hash: (row, bool(has_img)) for row, has_img in cache_pairs}
    fb_posts = (
        FacebookPost.query.filter(FacebookPost.url_hash.in_(hash_values)).all()
        if hash_values
        else []
    )
    fb_by_hash = {row.url_hash: row for row in fb_posts}
    fb_agent_ids = {row.attributed_agent_id for row in fb_posts if row.attributed_agent_id}
    fb_agents = (
        {a.id: a for a in UserAccount.query.filter(UserAccount.id.in_(fb_agent_ids)).all()}
        if fb_agent_ids
        else {}
    )
    code = {value for row, _ in cache_pairs for value in (row.property_codes or [])}
    for msg_codes in direct_codes_by_msg.values():
        code.update(msg_codes)
    references = {value: link_analysis.resolve_property_reference(actor, value) for value in code}
    serialized = []
    for msg in rows:
        previews = []
        msg_code_order = list(direct_codes_by_msg[msg.id])
        msg_detected_ids = list(direct_ids_by_msg[msg.id])
        for index, url in enumerate(urls_by_message[msg.id]):
            digest = hashes[url]
            cached = cache_by_hash.get(digest)
            row, has_img = cached if cached else (None, False)
            fb_row = fb_by_hash.get(digest)
            fb_agent = fb_agents.get(fb_row.attributed_agent_id) if fb_row and fb_row.attributed_agent_id else None
            gallery = (
                (fb_row.gallery_urls or ([fb_row.thumbnail_url] if fb_row.thumbnail_url else []))
                if fb_row
                else []
            )
            preview_gallery = (
                [f"/api/whatsapp/facebook-posts/{fb_row.post_id}/image/{idx}" for idx in range(min(4, len(gallery)))]
                if fb_row and gallery
                else []
            )
            preview_image_url = (
                f"/api/whatsapp/conversations/{msg.conversation_id}/messages/{msg.id}/link-preview/{index}/image"
                if row and has_img
                else (preview_gallery[0] if preview_gallery else None)
            )
            row_codes = list(row.property_codes or []) if row else []
            for rc in row_codes:
                if rc not in msg_code_order:
                    msg_code_order.append(rc)
                if rc not in msg_detected_ids:
                    msg_detected_ids.append(rc)
            if fb_row and fb_row.property_ref_id and fb_row.property_ref_id not in msg_detected_ids:
                msg_detected_ids.append(fb_row.property_ref_id)
            preview = {
                "url": url,
                "state": row.state if row else "pending",
                "domain": row.domain if row else "",
                "title": row.title if row else "",
                "description": row.description if row else "",
                "image_url": preview_image_url,
                "properties": [references[value] for value in row_codes],
                "facebook_post": {
                    "post_id": fb_row.post_id,
                    "property_ref_id": fb_row.property_ref_id,
                    "attributed_agent_id": fb_row.attributed_agent_id,
                    "attributed_agent_code": fb_agent.account_code if fb_agent else None,
                    "attributed_agent_name": fb_agent.display_name if fb_agent else None,
                    "raw_post_text": fb_row.raw_post_text,
                    "thumbnail_url": fb_row.thumbnail_url,
                    "gallery_urls": gallery,
                    "preview_gallery_urls": preview_gallery,
                    "engagement_score": fb_row.engagement_score,
                    "posted_at": services.iso(fb_row.posted_at) if fb_row.posted_at else None,
                    "last_scraped_at": services.iso(fb_row.last_scraped_at),
                    "post_url": fb_row.post_url,
                } if fb_row else None,
            }
            previews.append(preview)
        msg_prop_refs = [references[c] for c in msg_code_order if c in references]
        ctx_pid = msg.context_provider_id or ((msg.meta or {}).get("context_provider_id") if isinstance(msg.meta, dict) else None)
        reply_to = None
        if ctx_pid:
            q_msg = quoted_by_pid.get((msg.conversation_id, ctx_pid)) or quoted_by_pid.get((None, ctx_pid))
            m_meta = msg.meta if isinstance(msg.meta, dict) else {}
            q_preview = preview_text(q_msg) if q_msg else str(m_meta.get("quoted_preview") or "")
            if q_msg or q_preview:
                reply_to = {
                    "id": q_msg.id if q_msg else None,
                    "provider_id": ctx_pid,
                    "direction": q_msg.direction if q_msg else ("out" if m_meta.get("quoted_from_me") else "in"),
                    "sender_phone": q_msg.sender_phone if q_msg else str(m_meta.get("quoted_participant") or ""),
                    "body": q_preview[:240],
                    "type": q_msg.msg_type if q_msg else "text",
                }
        serialized.append(
            serialize_message(
                msg,
                previews,
                media=media_by_msg.get(msg.id),
                property_references=msg_prop_refs,
                detected_property_ids=msg_detected_ids,
                reply_to=reply_to,
            )
        )
    return serialized


def serialize_conversation(conv, last=None, pending_ai=0, ai_replied=None, *, contact=None, agent=None, line=None,
                           line_agent=None, client_owner_agent=_UNSET, pending_run=None):
    contact = contact or db.session.get(ClientContact, conv.contact_id)
    agent = agent or (db.session.get(UserAccount, conv.assigned_account_id) if conv.assigned_account_id else None)
    line = line or db.session.get(WhatsAppPhoneNumber, conv.number_id)
    line_agent = line_agent or (db.session.get(UserAccount, line.agent_id) if line and line.agent_id else None)
    if client_owner_agent is _UNSET:
        client_owner_agent = (
            db.session.get(UserAccount, contact.primary_agent_id)
            if contact and contact.primary_agent_id
            else None
        )
    conv_agent = line_agent or agent
    cross_agent_warning = None
    if (
        client_owner_agent
        and client_owner_agent.status == "active"
        and conv_agent
        and client_owner_agent.id != conv_agent.id
    ):
        cross_agent_warning = {
            "active": True,
            "owner_agent": {
                "id": client_owner_agent.id,
                "code": client_owner_agent.account_code,
                "name": client_owner_agent.display_name,
            },
            "current_agent": {
                "id": conv_agent.id,
                "code": conv_agent.account_code,
                "name": conv_agent.display_name,
            },
            "message": (
                f"Warning: {contact.label} is connected to {client_owner_agent.display_name} "
                f"({client_owner_agent.account_code}), not {conv_agent.display_name} ({conv_agent.account_code})."
            ),
        }

    pending_state = None
    if pending_run is None and getattr(conv, "id", None):
        pending_run = (AIProcessingRun.query.join(Message, Message.id == AIProcessingRun.message_id)
                       .filter(Message.conversation_id == conv.id)
                       .order_by(AIProcessingRun.id.desc()).first())

    if pending_run:
        is_active = pending_run.status in ("pending", "running")
        rem = pending_run.estimated_remaining_seconds if is_active else 0
        stage = pending_run.current_stage if is_active else pending_run.status
        display_text = f"Pending... Please wait (Estimated time: {rem} seconds)" if is_active else (
            f"AI processing failed: {pending_run.error}" if pending_run.status == "failed" else ""
        )
        pending_state = {
            "active": is_active,
            "run_id": pending_run.id,
            "stage": stage,
            "status": pending_run.status,
            "estimated_remaining_seconds": rem,
            "display_text": display_text,
            "error": pending_run.error if pending_run.status == "failed" else "",
            "error_kind": pending_run.error_kind if pending_run.status == "failed" else "",
        }

    evo_active = evolution.is_evolution_active() or bool(line and str(line.phone_number_id or "").startswith("evo:"))
    last_in_at = conv.last_inbound_at
    if last_in_at is None and getattr(conv, "id", None):
        latest_in_msg = (
            Message.query.filter_by(conversation_id=conv.id, direction="in")
            .order_by(Message.timestamp.desc(), Message.id.desc())
            .first()
        )
        if latest_in_msg is not None:
            last_in_at = latest_in_msg.timestamp
    ob_cfg = outbound_config.get_config()
    if evo_active:
        recency_h = ob_cfg.recency_window_hours
        window_open = True if not ob_cfg.guard_and_anomaly_enabled else bool(last_in_at and (utcnow() - last_in_at).total_seconds() <= recency_h * 3600)
    else:
        window_open = bool(last_in_at and utcnow() - last_in_at <= WINDOW)
    sess_name = outbound_queue.session_key_for_line(line, evo_active) if line else ""
    sess_status = outbound_queue.get_session_status(sess_name) if sess_name else {}
    anomaly_warning = outbound_queue.get_chat_anomaly(conv.id)
    reconnect_required = bool(sess_status.get("reconnect_required"))

    send_blocked_reason = ""
    if reconnect_required:
        send_blocked_reason = "WhatsApp session is disconnected. Reconnect to send messages."
    elif ob_cfg.guard_and_anomaly_enabled:
        if anomaly_warning and anomaly_warning.get("active"):
            send_blocked_reason = str(anomaly_warning.get("popup_message") or "Sending is paused for this conversation.")
        elif last_in_at is None:
            send_blocked_reason = "Cannot send messages until this contact messages you first."
        elif evo_active and not window_open:
            recency_h = ob_cfg.recency_window_hours
            send_blocked_reason = f"Reply window closed (last message was more than {recency_h:g}h ago). Continue directly in WhatsApp."

    contact_data = {"id": contact.id if contact else None, "name": contact.name, "phone": contact.phone}
    if contact and getattr(contact, "avatar_stored_name", ""):
        ver = int(contact.avatar_updated_at.timestamp()) if getattr(contact, "avatar_updated_at", None) else 1
        contact_data["avatar_url"] = f"/api/whatsapp/conversations/{conv.id}/avatar?v={ver}"

    return {"id": conv.id, "provider": "evolution" if evo_active else "official",
            "line": {"number": line.display_number if line else "", "agent": line_agent.display_name if line_agent else None},
            "contact": contact_data,
            "client_id": contact.id if contact else None,
            "counts_for_analytics": bool(conv.counts_for_analytics),
            "assigned": {"code": agent.account_code, "name": agent.display_name} if agent else None,
            "unread": conv.unread_count, "last_message_at": services.iso(conv.last_message_at),
            "last_message": {"id": last.id, "body": preview_text(last), "direction": last.direction, "status": last.status, "type": last.msg_type, "timestamp": services.iso(last.timestamp)} if last else None,
            "window_open": window_open,
            "pending_ai": pending_ai,
            "ai_replied": ai_replied,
            "ai_pending_state": pending_state,
            "anomaly_warning": anomaly_warning,
            "reconnect_required": reconnect_required,
            "session_status": sess_status,
            "opted_out": False,
            "send_blocked": bool(send_blocked_reason),
            "send_blocked_reason": send_blocked_reason,
            "client_owner": {
                "id": client_owner_agent.id,
                "code": client_owner_agent.account_code,
                "name": client_owner_agent.display_name,
                "source": contact.connection_source if contact else "",
            } if client_owner_agent else None,
            "cross_agent_warning": cross_agent_warning}


def _apply_conversation_filters(query, filters):
    if not filters:
        return query, False
    read_state = filters.get("read_state")
    if read_state == "unread":
        query = query.filter(Conversation.unread_count > 0)
    elif read_state == "read":
        query = query.filter(Conversation.unread_count == 0)
    ai_responded = filters.get("ai_responded")
    if ai_responded in ("true", "false"):
        ai_convs = (db.session.query(Message.conversation_id)
                    .filter(Message.direction == "out", Message.source.in_(("ai", "assisted"))))
        if ai_responded == "true":
            query = query.filter(Conversation.id.in_(ai_convs))
        else:
            query = query.filter(~Conversation.id.in_(ai_convs))
    date_from = filters.get("date_from")
    date_to = filters.get("date_to")
    if date_from or date_to:
        query = query.filter(Conversation.last_message_at.isnot(None))
        if date_from:
            try:
                d_from = date.fromisoformat(str(date_from))
                start_utc = datetime.combine(d_from, time.min, tzinfo=CAIRO).astimezone(timezone.utc)
                query = query.filter(Conversation.last_message_at >= start_utc)
            except ValueError:
                pass
        if date_to:
            try:
                d_to = date.fromisoformat(str(date_to))
                end_utc = datetime.combine(d_to + timedelta(days=1), time.min, tzinfo=CAIRO).astimezone(timezone.utc)
                query = query.filter(Conversation.last_message_at < end_utc)
            except ValueError:
                pass
    oldest_first = filters.get("sort") == "oldest"
    return query, oldest_first


def list_conversations(actor, owner_agent=None, page=1, per_page=100, filters=None):
    from .models import AIResponseDecision
    query = visible_conversations_query(actor, owner_agent)
    query, oldest_first = _apply_conversation_filters(query, filters)
    total = query.count()
    page = min(page, max(1, (total + per_page - 1) // per_page))
    order = (
        (Conversation.last_message_at.asc().nulls_first(), Conversation.id.asc())
        if oldest_first
        else (Conversation.last_message_at.desc().nulls_last(), Conversation.id.desc())
    )
    convs = query.order_by(*order).offset((page - 1) * per_page).limit(per_page).all()
    ids = [c.id for c in convs]
    if not ids:
        return [], total, page
    last_ranked = (db.session.query(
        Message.id.label("message_id"),
        func.row_number().over(
            partition_by=Message.conversation_id,
            order_by=(Message.timestamp.desc(), Message.id.desc()),
        ).label("position"),
    ).filter(Message.conversation_id.in_(ids)).subquery())
    last_by_conv = {
        message.conversation_id: message
        for message in db.session.query(Message).join(last_ranked, last_ranked.c.message_id == Message.id)
        .filter(last_ranked.c.position == 1).all()
    }
    ai_rows = (db.session.query(Message.conversation_id, Message.source).filter(
        Message.conversation_id.in_(ids or [-1]), Message.direction == "out", Message.source.in_(("ai", "assisted"))).distinct().all())
    ai_by_conv = {}
    for cid, src in ai_rows:
        ai_by_conv[cid] = "ai" if src == "ai" or ai_by_conv.get(cid) == "ai" else "assisted"
    pending_by_conv = dict(db.session.query(AIResponseDecision.conversation_id, func.count())
                           .filter(AIResponseDecision.conversation_id.in_(ids), AIResponseDecision.status == "pending",
                                   AIResponseDecision.decision == "escalate")
                           .group_by(AIResponseDecision.conversation_id).all())
    run_pairs = (db.session.query(Message.conversation_id, AIProcessingRun)
                 .join(AIProcessingRun, AIProcessingRun.message_id == Message.id)
                 .filter(Message.conversation_id.in_(ids))
                 .order_by(AIProcessingRun.id.desc()).all())
    pending_runs_by_conv = {}
    for cid, r in run_pairs:
        if cid not in pending_runs_by_conv:
            pending_runs_by_conv[cid] = r
    contacts = {row.id: row for row in ClientContact.query.filter(ClientContact.id.in_({c.contact_id for c in convs})).all()}
    lines = {row.id: row for row in WhatsAppPhoneNumber.query.filter(WhatsAppPhoneNumber.id.in_({c.number_id for c in convs})).all()}
    account_ids = {c.assigned_account_id for c in convs if c.assigned_account_id}
    account_ids.update(line.agent_id for line in lines.values() if line.agent_id)
    account_ids.update(contact.primary_agent_id for contact in contacts.values() if contact.primary_agent_id)
    accounts = {row.id: row for row in UserAccount.query.filter(UserAccount.id.in_(account_ids or {-1})).all()}
    out = []
    for c in convs:
        line = lines.get(c.number_id)
        contact = contacts.get(c.contact_id)
        item = serialize_conversation(c, last_by_conv.get(c.id), pending_by_conv.get(c.id, 0), ai_by_conv.get(c.id),
                                      contact=contact, agent=accounts.get(c.assigned_account_id),
                                      line=line, line_agent=accounts.get(line.agent_id) if line and line.agent_id else None,
                                      client_owner_agent=accounts.get(contact.primary_agent_id) if contact and contact.primary_agent_id else None,
                                      pending_run=pending_runs_by_conv.get(c.id))
        item["can_send"] = can_send(actor, c)
        out.append(item)
    return out, total, page


def assign(actor, conv, code):
    line = db.session.get(WhatsAppPhoneNumber, conv.number_id)
    if line.agent_id and (code is None or db.session.get(UserAccount, line.agent_id).account_code != code):
        raise ApiError(409, "dedicated_line", "This conversation is on an agent's own WhatsApp line and stays with that agent.")
    if code is None:
        agent = None
    else:
        agent = UserAccount.query.filter_by(account_code=code, role="agent", status="active").first()
        if not agent:
            services._fail({"account": "Choose an active agent account."})
    conv.assigned_account_id = agent.id if agent else None
    contact = db.session.get(ClientContact, conv.contact_id)
    if agent and contact and not contact.primary_agent_id:
        contact.primary_agent_id = agent.id
        contact.agent_connected_at = utcnow()
        contact.connection_source = "manual_assign"
    db.session.add(ConversationAssignment(conversation_id=conv.id, account_id=conv.assigned_account_id, assigned_by_code=actor.account_code))
    services.audit("whatsapp.assign", actor, "conversation", str(conv.id), {"to": code})
    emit([agent], "whatsapp.assigned", f"Conversation with {contact.label} was assigned to you", f"#whatsapp/{conv.id}", None, actor)
    db.session.commit()


# ---------------- background jobs ----------------
def _content_ok(mime, data):
    magic = MAGIC.get(mime)
    return magic is None or data.startswith(magic)


def process_media(limit=10):
    done = 0
    skipped = set()
    MessageMedia.query.filter(MessageMedia.status == "pending", MessageMedia.attempts >= 3).update(
        {"status": "failed", "error": "Maximum download attempts reached."}, synchronize_session=False)
    db.session.commit()
    for _ in range(max(0, limit)):
        query = MessageMedia.query.filter_by(status="pending").filter(MessageMedia.attempts < 3)
        if skipped:
            query = query.filter(~MessageMedia.id.in_(skipped))
        m = query.order_by(MessageMedia.id).with_for_update(skip_locked=True).first()
        if m is None:
            break
        media_id = m.id
        tmp = None
        stored_path = None
        m.attempts += 1
        attempt_number = m.attempts
        try:
            message = db.session.get(Message, m.message_id)
            conv = db.session.get(Conversation, message.conversation_id) if message else None
            line = db.session.get(WhatsAppPhoneNumber, conv.number_id) if conv else None
            if line is None:
                raise ValueError("The WhatsApp line for this media file no longer exists.")
            use_evolution = (
                bool(message and (message.meta or {}).get("provider") == "evolution")
                or evolution.is_evolution_active()
                or str(line.phone_number_id or "").startswith("evo:")
            )
            if use_evolution:
                evo_key = (message.meta or {}).get("evolution_key") if message else None
                if not evo_key:
                    evo_key = {
                        "id": m.media_id,
                        "remoteJid": f"{message.sender_phone if message else ''}@s.whatsapp.net",
                        "fromMe": bool(message and message.direction == "out"),
                    }
                data, fetched_mime = evolution._invoke_download_media(
                    line, evo_key, (message.meta or {}).get("evolution_message") if message else None
                )
                mime = (fetched_mime or m.mime or "").split(";")[0].lower()
                if mime not in ALLOWED_MEDIA:
                    m.status, m.error = "rejected", "This file type is not supported."
                elif len(data) > max_media_bytes():
                    m.status, m.error = "rejected", "The file is larger than the allowed size."
                elif not _content_ok(mime, data):
                    m.status, m.error = "rejected", "The file content does not match its type."
                else:
                    stored = uuid.uuid4().hex + ALLOWED_MEDIA[mime]
                    stored_path = media_dir() / stored
                    tmp = media_dir() / (stored + ".part")
                    tmp.write_bytes(data)
                    tmp.rename(stored_path)
                    m.mime, m.stored_name, m.size, m.status, m.error = mime, stored, len(data), "stored", ""
                    from . import media_lifecycle as lc
                    lc.on_stored(m, message)
            else:
                cfg = wa.config_for(line)
                if not wa.configured(cfg):
                    m.status, m.error = "failed", "WhatsApp line is not configured. Set it up, then retry the download."
                    db.session.commit()
                    done += 1
                    continue
                meta = wa.media_meta(cfg, m.media_id)
                mime = (meta.get("mime_type") or m.mime or "").split(";")[0].lower()
                if mime not in ALLOWED_MEDIA:
                    m.status, m.error = "rejected", "This file type is not supported."
                elif meta.get("file_size") and int(meta["file_size"]) > max_media_bytes():
                    m.status, m.error = "rejected", "The file is larger than the allowed size."
                else:
                    data = wa.download(cfg, meta["url"], max_media_bytes())
                    if meta.get("sha256") and hashlib.sha256(data).hexdigest() != meta["sha256"]:
                        m.status, m.error = "failed", "Checksum mismatch."
                    elif not _content_ok(mime, data):
                        m.status, m.error = "rejected", "The file content does not match its type."
                    else:
                        stored = uuid.uuid4().hex + ALLOWED_MEDIA[mime]
                        stored_path = media_dir() / stored
                        tmp = media_dir() / (stored + ".part")
                        tmp.write_bytes(data)
                        tmp.rename(stored_path)
                        m.mime, m.stored_name, m.size, m.status, m.error = mime, stored, len(data), "stored", ""
                        from . import media_lifecycle as lc
                        lc.on_stored(m, message)
        except wa.WhatsAppError as e:
            m.error = e.message[:200]
            record_problem(e.kind, e.message, line)
            if not e.retryable or m.attempts >= 3:
                m.status = "failed"
            if e.kind == "token_expired":
                m.status = "failed"
                emit([owner_account(), db.session.get(UserAccount, line.agent_id) if line.agent_id else None], "whatsapp.disconnected",
                     "WhatsApp access token was rejected. Ask your developer to replace it.", "#settings")
        except Exception as exc:
            current_app.logger.exception("Unexpected WhatsApp media download error for media row %s", media_id)
            if tmp is not None:
                try:
                    tmp.unlink(missing_ok=True)
                except OSError:
                    current_app.logger.exception("Could not remove temporary WhatsApp media file for row %s", media_id)
            m = db.session.get(MessageMedia, media_id)
            if m is not None:
                m.error = f"Unexpected download error: {exc.__class__.__name__}"[:200]
                if m.attempts >= 3:
                    m.status = "failed"
        try:
            db.session.commit()
        except Exception:
            db.session.rollback()
            current_app.logger.exception("Could not commit WhatsApp media result for row %s", media_id)
            try:
                retry = MessageMedia.query.filter_by(id=media_id).with_for_update().first()
                if retry is not None and retry.status == "pending":
                    if stored_path is not None:
                        try:
                            stored_path.unlink(missing_ok=True)
                        except OSError:
                            current_app.logger.exception("Could not remove uncommitted WhatsApp media file for row %s",
                                                         media_id)
                    retry.attempts = max(retry.attempts, attempt_number)
                    retry.error = "Database failed while saving the media processing result."
                    if retry.attempts >= 3:
                        retry.status = "failed"
                    db.session.commit()
                else:
                    db.session.rollback()
            except Exception:
                db.session.rollback()
                current_app.logger.exception("Could not persist WhatsApp media retry for row %s", media_id)
            raise
        done += 1
    return done


def sync_evolution_pending(limit=3):
    if not evolution.is_evolution_active() or current_app.config.get("TESTING"):
        return 0
    # Resource-aware Auto-Sleep sync skips unopened / missing instances and throttles sleeping lines.
    res = evolution.sync_connected_lines(max_chats=5, messages_per_chat=10)
    return int(res.get("ingested") or 0)


def process_pending(limit=10):
    from . import ai
    completed = 0
    failures = []
    batches = [
        ("link analysis", link_analysis.process_pending, max(1, limit)),
        ("WhatsApp media", process_media, limit),
        ("AI", ai.process_runs, limit),
        ("outbound queue", outbound_queue.process_outbound_jobs, limit),
        ("morning viewing reminders", lambda _n: clients_service.process_morning_viewing_notifications(), 1),
    ]
    for name, process, count in batches:
        try:
            completed += process(count)
        except Exception as exc:
            db.session.rollback()
            current_app.logger.exception("%s worker batch failed", name)
            failures.append((name, exc))
    if failures:
        names = ", ".join(name for name, _ in failures)
        raise RuntimeError(f"Background job batches failed: {names}.") from failures[0][1]
    return completed


def setup_state(line):
    """Where one agent's own WhatsApp line stands. Never includes secrets."""
    verified_at, last = services.iso(line.verified_at), services.get_setting(f"wa_last_webhook_at_{line.id}")
    if evolution.is_evolution_active():
        inst_name = evolution.instance_name_for_line(line)
        connected = evolution.is_line_connected(line)
        provisioned = evolution.is_line_provisioned(line)
        sleep_info = evolution.evaluate_line_sleep(line) if line and line.id else {"state": "sleeping", "reason": "unopened"}
        has_id = bool(inst_name)
        present = {"access_token": True, "phone_number_id": has_id,
                   "verify_token": True, "app_secret": True}
        return {"provider": "evolution", "instance_name": inst_name,
                "evolution_connected": connected, "provisioned": provisioned,
                "sleep_state": sleep_info.get("state", "sleeping"), "sleep_reason": sleep_info.get("reason", ""),
                "credentials": present, "verified_at": verified_at if connected else None, "last_webhook_at": last,
                "complete": connected}
    cfg = wa.config_for(line)
    present = {"access_token": bool(cfg["token"]), "phone_number_id": bool(cfg["phone_number_id"]),
               "verify_token": bool(cfg["verify_token"]), "app_secret": bool(cfg["app_secret"])}
    return {"provider": "official", "credentials": present, "verified_at": verified_at, "last_webhook_at": last,
            "complete": all(present.values()) and bool(verified_at)}


def own_line(agent):
    return WhatsAppPhoneNumber.query.filter_by(agent_id=agent.id).first()


def any_line_ready():
    return any(setup_state(l)["complete"] for l in WhatsAppPhoneNumber.query.filter(WhatsAppPhoneNumber.agent_id.isnot(None)))
