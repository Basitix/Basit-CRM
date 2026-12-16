"""Rebuildable analytical data layer: checkpoints, infrastructure events, and 24h property inquiries."""
from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone

from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError

from . import leads, link_analysis, services
from .extensions import db
from .models import (
    CentralProperty,
    Conversation,
    FacebookPost,
    LinkPreviewCache,
    Message,
    PropertyInquiry,
    SyncCheckpoint,
    SystemEvent,
    WhatsAppPhoneNumber,
    utcnow,
)

INQUIRY_WINDOW = timedelta(hours=24)


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _parse_iso_utc(raw: str | None) -> datetime | None:
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        return _as_utc(dt)
    except ValueError:
        return None


def _line_session_name(line: WhatsAppPhoneNumber | None) -> str:
    if not line or not getattr(line, "id", None):
        return ""
    val = services.get_setting(f"wa_line_{line.id}_evolution_instance") or ""
    return str(val).strip()[:120]


def get_or_create_checkpoint(
    line: WhatsAppPhoneNumber | None,
    *,
    start_tracking_at: datetime | None = None,
    session_name: str | None = None,
) -> SyncCheckpoint | None:
    if not line or not getattr(line, "id", None):
        return None
    cp = SyncCheckpoint.query.filter_by(line_id=line.id).first()
    sname = (session_name if session_name is not None else _line_session_name(line))[:120]
    if cp is None:
        try:
            with db.session.begin_nested():
                cp = SyncCheckpoint(
                    line_id=line.id,
                    agent_id=line.agent_id,
                    session_name=sname,
                    tracking_started_at=_as_utc(start_tracking_at),
                )
                db.session.add(cp)
                db.session.flush()
        except IntegrityError:
            cp = SyncCheckpoint.query.filter_by(line_id=line.id).first()
    if cp is None:
        return None
    if line.agent_id is not None and cp.agent_id != line.agent_id:
        cp.agent_id = line.agent_id
    if sname and cp.session_name != sname:
        cp.session_name = sname
    if start_tracking_at is not None and cp.tracking_started_at is None:
        cp.tracking_started_at = _as_utc(start_tracking_at)
    return cp


def mark_retrieved(line: WhatsAppPhoneNumber | None, msg_ts: datetime | None, provider_msg_id: str = "") -> None:
    cp = get_or_create_checkpoint(line)
    if cp is None or msg_ts is None:
        return
    ts_utc = _as_utc(msg_ts)
    last_ret = _as_utc(cp.last_retrieved_at)
    if last_ret is None or ts_utc >= last_ret:
        cp.last_retrieved_at = ts_utc
        if provider_msg_id:
            cp.last_retrieved_message_id = str(provider_msg_id)[:120]


def begin_processing_batch(line: WhatsAppPhoneNumber | None) -> SyncCheckpoint | None:
    cp = get_or_create_checkpoint(line)
    if cp is None:
        return None
    cp.processing_state = "processing"
    cp.processing_started_at = utcnow()
    return cp


def advance_processed(line: WhatsAppPhoneNumber | None, msg: Message | None) -> None:
    cp = get_or_create_checkpoint(line)
    if cp is None or msg is None:
        return
    ts_utc = _as_utc(msg.timestamp)
    last_proc = _as_utc(cp.last_processed_at)
    if ts_utc is not None and (last_proc is None or ts_utc >= last_proc):
        cp.last_processed_at = ts_utc
        if msg.provider_message_id:
            cp.last_processed_message_id = str(msg.provider_message_id)[:120]
    if msg.id is not None and (cp.last_processed_db_id is None or msg.id > cp.last_processed_db_id):
        cp.last_processed_db_id = msg.id
        if msg.provider_message_id and not cp.last_processed_message_id:
            cp.last_processed_message_id = str(msg.provider_message_id)[:120]


def finish_processing_batch(line: WhatsAppPhoneNumber | None, *, interrupted: bool = False) -> None:
    cp = get_or_create_checkpoint(line)
    if cp is None:
        return
    if interrupted:
        cp.processing_state = "interrupted"
    else:
        cp.processing_state = "idle"
        cp.processing_started_at = None


def open_whatsapp_down(
    line: WhatsAppPhoneNumber | None,
    reason: str = "",
    start_at: datetime | None = None,
) -> SystemEvent | None:
    if not line or not getattr(line, "id", None):
        return None
    cp = SyncCheckpoint.query.filter_by(line_id=line.id).first()
    ever_opened = services.get_setting(f"wa_line_{line.id}_evo_ever_opened", "") == "1"
    if not ((cp and cp.tracking_started_at is not None) or line.verified_at is not None or ever_opened):
        return None

    start_utc = _as_utc(start_at or utcnow())
    if cp is None or cp.tracking_started_at is None:
        cp = get_or_create_checkpoint(
            line,
            start_tracking_at=_as_utc(line.verified_at) or start_utc,
        )

    existing = SystemEvent.query.filter_by(kind="whatsapp_down", line_id=line.id, end_at=None).first()
    if existing is not None:
        return existing

    sname = (cp.session_name if cp and cp.session_name else _line_session_name(line))[:120]
    ev = SystemEvent(
        kind="whatsapp_down",
        line_id=line.id,
        agent_id=line.agent_id,
        session_name=sname,
        start_at=start_utc,
        end_at=None,
        reason=str(reason or "WhatsApp disconnected")[:300],
    )
    try:
        with db.session.begin_nested():
            db.session.add(ev)
            db.session.flush()
        return ev
    except IntegrityError:
        return SystemEvent.query.filter_by(kind="whatsapp_down", line_id=line.id, end_at=None).first()


def close_whatsapp_down(line: WhatsAppPhoneNumber | None, end_at: datetime | None = None) -> int:
    if not line or not getattr(line, "id", None):
        return 0
    end_utc = _as_utc(end_at or utcnow())
    open_events = SystemEvent.query.filter_by(kind="whatsapp_down", line_id=line.id, end_at=None).all()
    closed = 0
    for ev in open_events:
        start_utc = _as_utc(ev.start_at) or end_utc
        ev.end_at = max(start_utc, end_utc)
        closed += 1
    return closed


def mark_checkpoint_disconnect(
    line: WhatsAppPhoneNumber | None,
    disconnect_at: datetime | None = None,
    reason: str = "",
) -> SystemEvent | None:
    if not line or not getattr(line, "id", None):
        return None
    dt_utc = _as_utc(disconnect_at or utcnow())
    cp = get_or_create_checkpoint(line)
    if cp is not None:
        cp.last_disconnect_at = dt_utc
    return open_whatsapp_down(line, reason=reason, start_at=dt_utc)


def mark_checkpoint_reconnect(
    line: WhatsAppPhoneNumber | None,
    reconnect_at: datetime | None = None,
) -> datetime | None:
    if not line or not getattr(line, "id", None):
        return None
    dt_utc = _as_utc(reconnect_at or utcnow())
    cp = get_or_create_checkpoint(line, start_tracking_at=dt_utc)
    if cp is not None:
        cp.last_reconnect_at = dt_utc
    close_whatsapp_down(line, end_at=dt_utc)
    if cp is None:
        return None
    return _as_utc(cp.last_processed_at or cp.last_disconnect_at or cp.tracking_started_at)


def _messages_referencing_url(url: str) -> list[Message]:
    clean_url = str(url or "").strip()
    if not clean_url:
        return []
    candidates = (
        Message.query.filter(
            Message.direction == "in",
            or_(
                Message.meta.contains({"context_links": [clean_url]}),
                Message.body.contains(clean_url),
                Message.body.contains(clean_url.rstrip("/")),
            ),
        )
        .order_by(Message.timestamp.asc(), Message.id.asc())
        .all()
    )
    return [m for m in candidates if not (m.meta or {}).get("is_historical") and clean_url in link_analysis.message_urls(m)]


def record_scrape_failure(
    url: str,
    url_hash: str,
    reason: str = "",
    *,
    exhausted: bool = False,
    now_dt: datetime | None = None,
) -> list[SystemEvent]:
    now_utc = _as_utc(now_dt or utcnow())
    msgs = _messages_referencing_url(url)
    line_earliest: dict[int | None, tuple[datetime, int | None]] = {}
    conv_cache: dict[int, Conversation | None] = {}
    line_cache: dict[int, WhatsAppPhoneNumber | None] = {}

    for m in msgs:
        conv = conv_cache.get(m.conversation_id)
        if m.conversation_id not in conv_cache:
            conv = db.session.get(Conversation, m.conversation_id)
            conv_cache[m.conversation_id] = conv
        if not conv:
            continue
        lid = conv.number_id
        line = None
        if lid:
            line = line_cache.get(lid)
            if lid not in line_cache:
                line = db.session.get(WhatsAppPhoneNumber, lid)
                line_cache[lid] = line
        aid = _effective_agent_id(conv, line)
        ts = _as_utc(m.timestamp) or now_utc
        prev = line_earliest.get(lid)
        if prev is None or ts < prev[0]:
            line_earliest[lid] = (ts, aid)

    if not line_earliest:
        line_earliest[None] = (now_utc, None)

    out: list[SystemEvent] = []
    for lid, (earliest_ts, aid) in line_earliest.items():
        q = SystemEvent.query.filter_by(kind="scrape_failed", line_id=lid, source_key=url_hash)
        ev = next((row for row in q.all() if not (row.meta or {}).get("resolved")), None)
        if ev is None:
            meta = {"url": str(url)[:2048], "resolved": False, "exhausted": bool(exhausted)}
            ev = SystemEvent(
                kind="scrape_failed",
                line_id=lid,
                agent_id=aid,
                session_name=_line_session_name(line_cache.get(lid)) if lid else "",
                source_key=url_hash,
                start_at=earliest_ts,
                end_at=now_utc if exhausted else None,
                reason=str(reason or "Facebook post scrape failed")[:300],
                meta=meta,
            )
            db.session.add(ev)
            db.session.flush()
        else:
            cur_start = _as_utc(ev.start_at) or earliest_ts
            if earliest_ts < cur_start:
                ev.start_at = earliest_ts
            ev.reason = str(reason or ev.reason or "Facebook post scrape failed")[:300]
            meta = dict(ev.meta or {})
            meta["url"] = str(url)[:2048]
            meta["resolved"] = False
            meta["exhausted"] = bool(exhausted)
            ev.meta = meta
            if exhausted:
                ev.end_at = max(_as_utc(ev.start_at) or now_utc, now_utc)
        out.append(ev)
    return out


def resolve_scrape_failure(url_hash: str, backfilled_count: int = 0, now_dt: datetime | None = None) -> int:
    now_utc = _as_utc(now_dt or utcnow())
    rows = SystemEvent.query.filter_by(kind="scrape_failed", source_key=url_hash).all()
    resolved = 0
    for ev in rows:
        meta = dict(ev.meta or {})
        if meta.get("resolved"):
            continue
        meta["resolved"] = True
        meta["exhausted"] = False
        meta["backfilled_inquiries"] = int(backfilled_count)
        ev.meta = meta
        start_utc = _as_utc(ev.start_at) or now_utc
        ev.end_at = max(start_utc, now_utc)
        resolved += 1
    return resolved


def _effective_agent_id(conv: Conversation | None, line: WhatsAppPhoneNumber | None = None) -> int | None:
    if conv and conv.assigned_account_id:
        return conv.assigned_account_id
    if line and line.agent_id:
        return line.agent_id
    if line and line.default_agent_id:
        return line.default_agent_id
    return None


def resolve_message_property_ids(msg: Message) -> list[tuple[str, str, str]]:
    """Resolve property IDs from a message using ONLY existing algorithms (zero speculative matching)."""
    if msg is None:
        return []
    resolved: dict[str, tuple[str, str, str]] = {}
    meta = msg.meta if isinstance(msg.meta, dict) else {}
    context_set = {str(u).strip() for u in (meta.get("context_links") or []) if str(u or "").strip()}

    # 1. URLs (Facebook post -> WhatsApp button in context_links, or links in message body)
    for url in link_analysis.message_urls(msg):
        url_source = "facebook_button" if url in context_set else "facebook_link"
        digest = hashlib.sha256(url.encode("utf-8")).hexdigest()

        fb_post = FacebookPost.query.filter(
            or_(FacebookPost.url_hash == digest, FacebookPost.post_url == url)
        ).first()
        if fb_post and fb_post.property_ref_id:
            code = str(fb_post.property_ref_id).strip()[:64]
            if code and code not in resolved:
                resolved[code] = (code, url_source, url)

        lp = db.session.get(LinkPreviewCache, digest)
        if lp and isinstance(lp.property_codes, list):
            for raw_code in lp.property_codes:
                code = str(raw_code or "").strip()[:64]
                if code and code not in resolved:
                    resolved[code] = (code, url_source, url)

        norm_fb = leads.normalize_facebook_url(url)
        if norm_fb:
            cp = CentralProperty.query.filter(
                CentralProperty.facebook_urls.contains([norm_fb]),
                CentralProperty.status != "deleted",
            ).first()
            if cp and cp.code and cp.code not in resolved:
                resolved[cp.code] = (cp.code, url_source, url)

    # 2. Direct property IDs in Evolution contextInfo (action-to-whatsapp button post details)
    ctx_text = "\n".join(
        str(meta.get(k) or "").strip()
        for k in ("context_body", "context_title")
        if str(meta.get(k) or "").strip()
    )
    if ctx_text:
        first_ctx_url = next((str(u).strip() for u in (meta.get("context_links") or []) if str(u or "").strip()), "")
        for code in link_analysis.extract_all_property_ids(ctx_text):
            clean = str(code or "").strip()[:64]
            if clean and clean not in resolved:
                resolved[clean] = (clean, "facebook_button", first_ctx_url[:2048])

    # 3. Direct property IDs in message body text (treated as action-to-whatsapp button request)
    for code in link_analysis.extract_all_property_ids(getattr(msg, "body", "") or ""):
        clean = str(code or "").strip()[:64]
        if clean and clean not in resolved:
            resolved[clean] = (clean, "facebook_button", "")

    return list(resolved.values())


def _create_inquiry_if_needed(
    *,
    conv: Conversation,
    msg: Message,
    msg_ts: datetime,
    prop_code: str,
    source: str,
    source_url: str,
    agent_id: int | None,
    is_outbound: bool = False,
) -> tuple[bool, bool]:
    if PropertyInquiry.query.filter_by(trigger_message_id=msg.id, property_code=prop_code).first():
        return False, False
    active_win = PropertyInquiry.query.filter(
        PropertyInquiry.contact_id == conv.contact_id,
        PropertyInquiry.property_code == prop_code,
        PropertyInquiry.inquired_at <= msg_ts,
        PropertyInquiry.window_end_at > msg_ts,
    ).first()
    if active_win is not None:
        return False, False

    win_end = msg_ts + INQUIRY_WINDOW
    if is_outbound:
        reply_id = msg.id
        reply_ts = msg_ts
        is_replied = True
    else:
        reply = (
            Message.query.filter(
                Message.conversation_id == conv.id,
                Message.direction == "out",
                Message.msg_type != "reaction",
                Message.status != "failed",
                Message.timestamp >= msg_ts,
                Message.timestamp <= win_end,
            )
            .order_by(Message.timestamp.asc(), Message.id.asc())
            .first()
        )
        reply_id = reply.id if reply else None
        reply_ts = _as_utc(reply.timestamp) if reply else None
        is_replied = bool(reply is not None)

    inq = PropertyInquiry(
        contact_id=conv.contact_id,
        conversation_id=conv.id,
        line_id=conv.number_id,
        agent_id=agent_id,
        property_code=prop_code,
        source=source,
        source_url=str(source_url or "")[:2048],
        trigger_message_id=msg.id,
        inquired_at=msg_ts,
        window_end_at=win_end,
        replied_message_id=reply_id,
        replied_at=reply_ts,
        is_replied=is_replied,
        counts_for_analytics=bool(getattr(msg, "counts_for_analytics", True) and getattr(conv, "counts_for_analytics", True)),
    )
    try:
        with db.session.begin_nested():
            db.session.add(inq)
            db.session.flush()
        from . import assigned_reach
        assigned_reach.record_client_property_reach(
            client_id=conv.contact_id,
            property_code=prop_code,
            agent_id=agent_id,
            message_id=msg.id,
            channel="whatsapp",
            occurred_at=msg_ts,
        )
        return True, is_replied
    except IntegrityError:
        return False, False


def process_message_for_inquiries(
    msg: Message | None,
    conv: Conversation | None = None,
    line: WhatsAppPhoneNumber | None = None,
) -> dict:
    """Idempotently derive PropertyInquiry creation (24h dedupe) and 24h reply attribution."""
    out = {"inquiries_created": 0, "inquiries_replied": 0}
    if msg is None or not getattr(msg, "id", None):
        return out
    if msg.msg_type == "reaction" or msg.status == "failed":
        return out

    conv = conv or db.session.get(Conversation, msg.conversation_id)
    if conv is None:
        return out
    if line is None and conv.number_id:
        line = db.session.get(WhatsAppPhoneNumber, conv.number_id)

    msg_ts = _as_utc(msg.timestamp) or utcnow()
    is_historical = isinstance(msg.meta, dict) and bool(msg.meta.get("is_historical"))

    if msg.direction == "in":
        if is_historical:
            return out
        items = resolve_message_property_ids(msg)
        if not items:
            return out

        agent_id = _effective_agent_id(conv, line)
        for prop_code, source, source_url in items:
            created, replied = _create_inquiry_if_needed(
                conv=conv,
                msg=msg,
                msg_ts=msg_ts,
                prop_code=prop_code,
                source=source,
                source_url=source_url,
                agent_id=agent_id,
                is_outbound=False,
            )
            if created:
                out["inquiries_created"] += 1
                if replied:
                    out["inquiries_replied"] += 1
    elif msg.direction == "out":
        pending = (
            PropertyInquiry.query.filter(
                PropertyInquiry.conversation_id == conv.id,
                PropertyInquiry.is_replied.is_(False),
                PropertyInquiry.inquired_at <= msg_ts,
                PropertyInquiry.window_end_at >= msg_ts,
            )
            .order_by(PropertyInquiry.inquired_at.asc(), PropertyInquiry.id.asc())
            .all()
        )
        for inq in pending:
            inq.is_replied = True
            inq.replied_message_id = msg.id
            inq.replied_at = msg_ts
            out["inquiries_replied"] += 1
        if out["inquiries_replied"] > 0:
            db.session.flush()

        if not is_historical:
            items = resolve_message_property_ids(msg)
            if items:
                agent_id = _effective_agent_id(conv, line)
                for prop_code, source, source_url in items:
                    created, replied = _create_inquiry_if_needed(
                        conv=conv,
                        msg=msg,
                        msg_ts=msg_ts,
                        prop_code=prop_code,
                        source=source,
                        source_url=source_url,
                        agent_id=agent_id,
                        is_outbound=True,
                    )
                    if created:
                        out["inquiries_created"] += 1
                        if replied:
                            out["inquiries_replied"] += 1

    return out


def backfill_inquiries_for_url(url: str, url_hash: str | None = None) -> int:
    """Create missing inquiries chronologically for previously stored messages matching `url`."""
    created = 0
    for msg in _messages_referencing_url(url):
        res = process_message_for_inquiries(msg)
        created += res["inquiries_created"]
    return created


def recover_interrupted_checkpoints(stale_seconds: int = 300, line_id: int | None = None) -> dict:
    """Resume any interrupted/crashed batch processing chronologically from last_processed_db_id."""
    now_utc = utcnow()
    stale_before = now_utc - timedelta(seconds=max(0, stale_seconds))
    q = SyncCheckpoint.query
    if line_id is not None:
        q = q.filter(
            SyncCheckpoint.line_id == line_id,
            SyncCheckpoint.processing_state.in_(("processing", "interrupted")),
        )
    else:
        q = q.filter(
            or_(
                SyncCheckpoint.processing_state == "interrupted",
                (SyncCheckpoint.processing_state == "processing")
                & ((SyncCheckpoint.processing_started_at.is_(None)) | (SyncCheckpoint.processing_started_at <= stale_before)),
            )
        )
    checkpoints = q.all()
    stats = {"checkpoints": 0, "messages_processed": 0, "inquiries_created": 0, "inquiries_replied": 0}
    for cp in checkpoints:
        line = db.session.get(WhatsAppPhoneNumber, cp.line_id)
        if line is None:
            cp.processing_state = "idle"
            cp.processing_started_at = None
            continue
        stats["checkpoints"] += 1
        msg_q = (
            db.session.query(Message, Conversation)
            .join(Conversation, Conversation.id == Message.conversation_id)
            .filter(Conversation.number_id == cp.line_id)
        )
        if cp.last_processed_db_id is not None:
            msg_q = msg_q.filter(Message.id > cp.last_processed_db_id)
        rows = msg_q.order_by(Message.timestamp.asc(), Message.id.asc()).all()
        for msg, conv in rows:
            res = process_message_for_inquiries(msg, conv=conv, line=line)
            stats["messages_processed"] += 1
            stats["inquiries_created"] += res["inquiries_created"]
            stats["inquiries_replied"] += res["inquiries_replied"]
            advance_processed(line, msg)
        cp.processing_state = "idle"
        cp.processing_started_at = None
    if checkpoints:
        db.session.commit()
    return stats


def rebuild_analytics_from_messages(line_id: int | None = None, reset: bool = False) -> dict:
    """Rebuild property_inquiries and checkpoints from stored messages without reconstructing legacy outages."""
    if reset:
        del_q = PropertyInquiry.query
        if line_id is not None:
            del_q = del_q.filter(PropertyInquiry.line_id == line_id)
        del_q.delete(synchronize_session=False)
        db.session.flush()

    line_q = WhatsAppPhoneNumber.query
    if line_id is not None:
        line_q = line_q.filter(WhatsAppPhoneNumber.id == line_id)
    lines = {ln.id: ln for ln in line_q.all()}

    for lid, line in lines.items():
        qr_dt = _parse_iso_utc(services.get_setting(f"wa_line_{lid}_qr_paired_at"))
        first_non_hist = (
            db.session.query(Message.timestamp)
            .join(Conversation, Conversation.id == Message.conversation_id)
            .filter(Conversation.number_id == lid)
            .order_by(Message.timestamp.asc(), Message.id.asc())
            .first()
        )
        start_dt = qr_dt or (_as_utc(first_non_hist[0]) if first_non_hist and first_non_hist[0] else None) or _as_utc(line.verified_at)
        get_or_create_checkpoint(line, start_tracking_at=start_dt)

    msg_q = (
        db.session.query(Message, Conversation)
        .join(Conversation, Conversation.id == Message.conversation_id)
    )
    if line_id is not None:
        msg_q = msg_q.filter(Conversation.number_id == line_id)
    rows = msg_q.order_by(Message.timestamp.asc(), Message.id.asc()).all()

    stats = {"messages_scanned": len(rows), "inquiries_created": 0, "inquiries_replied": 0}
    for msg, conv in rows:
        line = lines.get(conv.number_id)
        res = process_message_for_inquiries(msg, conv=conv, line=line)
        stats["inquiries_created"] += res["inquiries_created"]
        stats["inquiries_replied"] += res["inquiries_replied"]
        if line is not None:
            mark_retrieved(line, msg.timestamp, msg.provider_message_id or "")
            advance_processed(line, msg)
            finish_processing_batch(line, interrupted=False)

    db.session.commit()
    return stats
