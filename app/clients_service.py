"""Clients, conflict detection, analytics exclusion, ownership transfers, viewings (معاينات), and post-viewing outcomes."""
from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

from sqlalchemy import and_, case, exists, func, or_, text
from sqlalchemy.dialects.postgresql import insert as pg_insert

from . import permissions as perms, properties as pr, services, versioning
from .errors import ApiError
from .extensions import db
from .models import (
    ActivityEvent,
    AIProcessingRun,
    AIResponseDecision,
    AuditLog,
    CentralProperty,
    ClientConflict,
    ClientContact,
    Conversation,
    ConversationAssignment,
    CustomerRequirement,
    Lead,
    MediaJob,
    MediaPendingDeletion,
    Message,
    MessageMedia,
    OutboundJob,
    PropertyInquiry,
    RequirementChange,
    UserAccount,
    Viewing,
    WhatsAppPhoneNumber,
    utcnow,
)
from .workflow import emit, owner_account

CAIRO = ZoneInfo("Africa/Cairo")
USERNAME_ID_RE = re.compile(r"^[A-Za-z][A-Za-z0-9._\-]{2,59}$")
VIEWING_OVERLAP_MINUTES = 60


def _as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def is_manager(user: UserAccount | None) -> bool:
    return bool(user and (user.role == "owner" or perms.can(user, "clients.manage_all")))


def normalize_client_phone(
    raw: str | None,
    *,
    is_lid_only: bool = False,
    agent_code: str = "",
    line_id: int | None = None,
) -> str:
    """Normalize client identifier or phone number.

    - Unresolved `@lid` identifiers are NEVER guessed across agents; they are scoped to the receiving agent/line session.
    - Meta username IDs (e.g. `EG.2821889284872309`) are preserved verbatim.
    - Egyptian phone formats (`010...`, `+2010...`, `2010...`, `002010...`, `+20 010...`, etc.) normalize to `201XXXXXXXXX`.
    """
    text_val = str(raw or "").strip()
    if not text_val:
        return ""
    if text_val.startswith("lid:"):
        return text_val[:64]

    lower = text_val.lower()
    if is_lid_only or lower.endswith("@lid"):
        local = text_val.split("@", 1)[0].split(":", 1)[0]
        lid_digits = re.sub(r"\D+", "", local)
        if not lid_digits:
            return ""
        scope = str(agent_code or (f"L{line_id}" if line_id else "session")).strip()[:16]
        return f"lid:{scope}:{lid_digits}"[:64]

    if "@" in text_val:
        text_val = text_val.split("@", 1)[0].strip()

    if USERNAME_ID_RE.fullmatch(text_val) and not text_val.isdigit():
        return text_val[:64]

    d = re.sub(r"\D+", "", text_val)
    if not d:
        return ""

    if d.startswith("0020") and len(d) >= 13:
        d = d[2:]
    if len(d) == 11 and d.startswith(("010", "011", "012", "015")):
        d = "2" + d
    elif len(d) == 13 and d.startswith(("20010", "20011", "20012", "20015")):
        d = "20" + d[3:]
    elif d.startswith("00") and len(d) > 6:
        d = d[2:]
    return d[:64]


def is_known_phone(phone: str | None) -> bool:
    """True when `phone` is a real phone number rather than a WhatsApp LID or username ID."""
    s = str(phone or "").strip()
    if not s or not s.isdigit():
        return False
    # WhatsApp @lid identifiers are 14–15+ digit internal IDs; real phone numbers are 7–13 digits.
    return 7 <= len(s) <= 13


def extract_client_raw_id(phone: str | None) -> str:
    """Return the raw non-phone identifier (e.g. LID digits or Meta username ID) when phone is unknown."""
    s = str(phone or "").strip()
    if not s or is_known_phone(s):
        return ""
    if s.startswith("lid:"):
        parts = s.split(":", 2)
        return parts[-1] if len(parts) >= 3 else s
    if s.startswith("WA-ID (") and s.endswith(")"):
        return s[7:-1].strip()
    return s


def format_client_phone(phone: str | None) -> str:
    """Return formatted `+digits` ONLY when a real phone number is known; empty string otherwise."""
    s = str(phone or "").strip()
    if not is_known_phone(s):
        return ""
    return f"+{s}"


def atomic_register_or_get_contact(
    phone: str,
    name: str = "",
    *,
    agent_id: int | None = None,
    source: str = "whatsapp",
    connected_at: datetime | None = None,
) -> ClientContact:
    """Atomically insert or retrieve a ClientContact via PostgreSQL ON CONFLICT (phone).

    If another worker/thread concurrently registers the same phone, the first writer owns the client;
    later callers never flip `primary_agent_id`.
    """
    clean_phone = normalize_client_phone(phone) or str(phone or "").strip()[:64]
    if not clean_phone:
        raise ValueError("Cannot register contact without a phone/identifier.")
    clean_name = str(name or "").strip()[:120]
    now_dt = _as_utc(connected_at) or utcnow()
    eff_source = str(source or "whatsapp")[:32] if agent_id is not None else ""
    eff_connected_at = now_dt if agent_id is not None else None

    stmt = (
        pg_insert(ClientContact)
        .values(
            phone=clean_phone,
            name=clean_name,
            primary_agent_id=agent_id,
            agent_connected_at=eff_connected_at,
            connection_source=eff_source,
            notes="",
            created_at=utcnow(),
        )
        .on_conflict_do_update(
            index_elements=[ClientContact.phone],
            set_={
                "name": case(
                    (ClientContact.name == "", text("EXCLUDED.name")),
                    else_=ClientContact.name,
                ),
                "primary_agent_id": func.coalesce(
                    ClientContact.primary_agent_id,
                    text("EXCLUDED.primary_agent_id"),
                ),
                "agent_connected_at": case(
                    (
                        ClientContact.primary_agent_id.is_(None) & text("EXCLUDED.primary_agent_id IS NOT NULL"),
                        text("EXCLUDED.agent_connected_at"),
                    ),
                    else_=ClientContact.agent_connected_at,
                ),
                "connection_source": case(
                    (
                        ClientContact.primary_agent_id.is_(None) & text("EXCLUDED.primary_agent_id IS NOT NULL"),
                        text("EXCLUDED.connection_source"),
                    ),
                    else_=ClientContact.connection_source,
                ),
            },
        )
        .returning(ClientContact.id)
    )
    cid = db.session.execute(stmt).scalar_one()
    contact = db.session.get(ClientContact, cid)
    db.session.refresh(contact)
    return contact


def _active_holders_and_owner() -> tuple[UserAccount | None, list[UserAccount]]:
    owner = owner_account()
    holders = [
        u
        for u in UserAccount.query.filter(
            UserAccount.status == "active",
            UserAccount.role != "developer",
        ).order_by(UserAccount.id.asc()).all()
        if perms.can(u, "clients.manage_all")
    ]
    return owner, holders


def _find_agent_conv_id(contact_id: int, agent_id: int) -> int | None:
    line_ids = [r[0] for r in db.session.query(WhatsAppPhoneNumber.id).filter_by(agent_id=agent_id).all()]
    cond = Conversation.assigned_account_id == agent_id
    if line_ids:
        cond = or_(cond, Conversation.number_id.in_(line_ids))
    row = (
        Conversation.query.filter(Conversation.contact_id == contact_id, cond)
        .order_by(Conversation.id.desc())
        .first()
    )
    return row.id if row else None


def record_conflict_and_maybe_alert(
    contact: ClientContact,
    conv: Conversation,
    receiving_agent: UserAccount,
    owner_agent: UserAccount,
    *,
    msg: Message | None = None,
    source: str = "client_owner",
    is_history_sync: bool = False,
) -> ClientConflict:
    """Create/update ClientConflict, exclude conv/msg from B's analytics, and emit deduplicated 24h alerts."""
    msg_ts = _as_utc(getattr(msg, "timestamp", None)) or utcnow()

    # Analytics exclusion: persist at ingestion and never clear once false during normal ingestion
    if conv is not None and conv.counts_for_analytics is not False:
        conv.counts_for_analytics = False
    if msg is not None and msg.counts_for_analytics is not False:
        msg.counts_for_analytics = False

    stmt = (
        pg_insert(ClientConflict)
        .values(
            client_id=contact.id,
            contacting_agent_id=receiving_agent.id,
            first_seen=msg_ts,
            last_seen=msg_ts,
            last_alerted_at=None,
            count=1,
            status="open",
            resolved_at=None,
            resolved_by_code=None,
        )
        .on_conflict_do_update(
            index_elements=[ClientConflict.client_id, ClientConflict.contacting_agent_id],
            set_={
                "first_seen": func.least(ClientConflict.first_seen, text("EXCLUDED.first_seen")),
                "last_seen": func.greatest(ClientConflict.last_seen, text("EXCLUDED.last_seen")),
                "count": ClientConflict.count + 1,
                "status": "open",
                "resolved_at": None,
                "resolved_by_code": None,
            },
        )
        .returning(ClientConflict.id)
    )
    conflict_id = db.session.execute(stmt).scalar_one()
    conflict = db.session.get(ClientConflict, conflict_id)
    db.session.refresh(conflict)

    warning = {
        "conflict_id": conflict.id,
        "owner_agent_id": owner_agent.id,
        "owner_agent_code": owner_agent.account_code,
        "owner_agent_name": owner_agent.display_name,
        "receiving_agent_id": receiving_agent.id,
        "receiving_agent_code": receiving_agent.account_code,
        "receiving_agent_name": receiving_agent.display_name,
        "reason": (
            f"Client {contact.label} is connected to {owner_agent.display_name} ({owner_agent.account_code}), "
            f"not {receiving_agent.display_name} ({receiving_agent.account_code})."
        ),
        "source": source,
        "detected_at": services.iso(utcnow()),
    }
    if msg is not None:
        msg.meta = {**(msg.meta or {}), "cross_agent_warning": warning}

    if is_history_sync:
        return conflict

    last_alerted = _as_utc(conflict.last_alerted_at)
    should_alert = last_alerted is None or (msg_ts - last_alerted) > timedelta(hours=24)
    if not should_alert:
        return conflict

    conflict.last_alerted_at = msg_ts

    owner_conv_id = _find_agent_conv_id(contact.id, owner_agent.id)
    owner_agent_link = f"#whatsapp/{owner_conv_id}" if owner_conv_id else f"#clients/{contact.id}"
    receiving_link = f"#whatsapp/{conv.id}"

    notified_ids: set[int] = set()

    def _emit_once(target_user: UserAccount | None, desc: str, link: str) -> None:
        if (
            target_user is None
            or target_user.status != "active"
            or target_user.role == "developer"
            or target_user.id in notified_ids
        ):
            return
        notified_ids.add(target_user.id)
        emit([target_user], "whatsapp.cross_agent_warning", desc, link)

    # 1. Owning agent (A)
    _emit_once(
        owner_agent,
        f"⚠️ Your client {contact.label} sent a message to another agent ({receiving_agent.display_name}).",
        owner_agent_link,
    )
    # 2. Receiving agent (B)
    _emit_once(
        receiving_agent,
        f"⚠️ Client {contact.label} belongs to {owner_agent.display_name} ({owner_agent.account_code}). Check the chat warning.",
        receiving_link,
    )
    # 3. Application Owner
    app_owner, holders = _active_holders_and_owner()
    scope = f"?agent={receiving_agent.account_code}" if receiving_agent.role == "agent" else ""
    _emit_once(
        app_owner,
        f"⚠️ Cross-agent alert: {contact.label} belongs to {owner_agent.display_name} ({owner_agent.account_code}) but messaged {receiving_agent.display_name} ({receiving_agent.account_code}).",
        f"#whatsapp/{conv.id}{scope}",
    )
    # 4. Delegated managers holding `clients.manage_all`
    for holder in holders:
        _emit_once(
            holder,
            f"⚠️ Client conflict: {contact.label} (owned by {owner_agent.display_name}) messaged {receiving_agent.display_name} ({receiving_agent.account_code}).",
            f"#clients/{contact.id}",
        )

    services.audit("whatsapp.cross_agent_warning", None, "conversation", str(conv.id), warning)
    return conflict


def record_management_action(
    actor: UserAccount | None,
    action: str,
    target_type: str,
    target_id: str,
    summary: dict,
    *,
    owner_notification_desc: str | None = None,
    link: str = "#clients",
    property_code: str | None = None,
    notify_owner: bool = False,
) -> None:
    """Always audit management actions; notify the Owner if executed by a non-Owner holder."""
    services.audit(action, actor, target_type, target_id, summary)
    if (
        notify_owner
        and actor is not None
        and actor.role != "owner"
        and owner_notification_desc
    ):
        app_owner = owner_account()
        if app_owner and app_owner.status == "active" and app_owner.id != actor.id:
            emit(
                [app_owner],
                f"management.{action}",
                owner_notification_desc,
                link=link,
                property_code=property_code,
                actor=actor,
            )


_MSG_STATUS_RANK = {
    "failed": 0,
    "pending": 1,
    "accepted": 2,
    "received": 2,
    "sent": 3,
    "delivered": 4,
    "read": 5,
}


def _is_placeholder_contact_name(name: str, phone: str) -> bool:
    clean = str(name or "").strip()
    if not clean:
        return True
    if clean == phone:
        return True
    raw_id = extract_client_raw_id(phone)
    if raw_id and clean == raw_id:
        return True
    return clean.isdigit() and len(clean) >= 7


def _merge_duplicate_message(
    wmsg: Message,
    lmsg: Message,
    winner: ClientContact,
    wconv: Conversation,
) -> None:
    """Fold duplicate message `lmsg` into `wmsg` (same provider_message_id) and re-point child FKs."""
    if _MSG_STATUS_RANK.get(lmsg.status, 0) > _MSG_STATUS_RANK.get(wmsg.status, 0):
        wmsg.status = lmsg.status
    if not wmsg.body and lmsg.body:
        wmsg.body = lmsg.body
    if not wmsg.context_provider_id and lmsg.context_provider_id:
        wmsg.context_provider_id = lmsg.context_provider_id

    w_meta = dict(wmsg.meta) if isinstance(wmsg.meta, dict) else {}
    l_meta = dict(lmsg.meta) if isinstance(lmsg.meta, dict) else {}
    if l_meta:
        merged_meta = dict(w_meta)
        for k, v in l_meta.items():
            if k not in merged_meta or merged_meta[k] in (None, "", [], {}):
                merged_meta[k] = v
        if merged_meta != w_meta:
            wmsg.meta = merged_meta

    w_media = MessageMedia.query.filter_by(message_id=wmsg.id).first()
    for lm in MessageMedia.query.filter_by(message_id=lmsg.id).all():
        if w_media is None:
            lm.message_id = wmsg.id
            w_media = lm
        elif not w_media.stored_name and lm.stored_name:
            MediaJob.query.filter_by(media_id=w_media.id).delete(synchronize_session=False)
            MediaPendingDeletion.query.filter_by(media_id=w_media.id).delete(synchronize_session=False)
            db.session.delete(w_media)
            db.session.flush()
            lm.message_id = wmsg.id
            w_media = lm
        else:
            MediaJob.query.filter_by(media_id=lm.id).delete(synchronize_session=False)
            MediaPendingDeletion.query.filter_by(media_id=lm.id).delete(synchronize_session=False)
            db.session.delete(lm)

    w_run = AIProcessingRun.query.filter_by(message_id=wmsg.id).first()
    l_run = AIProcessingRun.query.filter_by(message_id=lmsg.id).first()
    if l_run is not None:
        if w_run is None:
            l_run.message_id = wmsg.id
        else:
            AIResponseDecision.query.filter_by(run_id=l_run.id).delete(synchronize_session=False)
            db.session.flush()
            db.session.delete(l_run)

    AIResponseDecision.query.filter_by(sent_message_id=lmsg.id).update(
        {"sent_message_id": wmsg.id}, synchronize_session=False
    )
    OutboundJob.query.filter_by(message_id=lmsg.id).update(
        {"message_id": wmsg.id}, synchronize_session=False
    )
    PropertyInquiry.query.filter_by(replied_message_id=lmsg.id).update(
        {"replied_message_id": wmsg.id}, synchronize_session=False
    )
    for inq in PropertyInquiry.query.filter_by(trigger_message_id=lmsg.id).all():
        dup_inq = PropertyInquiry.query.filter_by(
            trigger_message_id=wmsg.id, property_code=inq.property_code
        ).first()
        if dup_inq is not None:
            db.session.delete(inq)
        else:
            inq.trigger_message_id = wmsg.id
            inq.conversation_id = wconv.id
            inq.contact_id = winner.id

    db.session.flush()
    db.session.delete(lmsg)


def _merge_contacts(winner: ClientContact, loser: ClientContact) -> dict:
    """Merge duplicate ClientContact row `loser` into `winner`, preserving messages, order, and all FKs."""
    from . import messaging as ms

    stats = {
        "winner_contact_id": winner.id,
        "loser_contact_id": loser.id,
        "winner_phone": winner.phone,
        "loser_phone": loser.phone,
        "conversations_merged": 0,
        "conversations_reassigned": 0,
        "messages_moved": 0,
        "duplicates_dropped": 0,
        "conv_pairs": [],
    }

    if _is_placeholder_contact_name(winner.name, winner.phone) and not _is_placeholder_contact_name(
        loser.name, loser.phone
    ):
        winner.name = loser.name
    elif not winner.name and loser.name:
        winner.name = loser.name

    if winner.primary_agent_id is None and loser.primary_agent_id is not None:
        winner.primary_agent_id = loser.primary_agent_id
        winner.agent_connected_at = loser.agent_connected_at
        winner.connection_source = loser.connection_source
    elif (
        winner.primary_agent_id == loser.primary_agent_id
        and loser.agent_connected_at is not None
        and (
            winner.agent_connected_at is None
            or _as_utc(loser.agent_connected_at) < _as_utc(winner.agent_connected_at)
        )
    ):
        winner.agent_connected_at = loser.agent_connected_at

    if not winner.notes and loser.notes:
        winner.notes = loser.notes
    elif winner.notes and loser.notes and loser.notes not in winner.notes:
        winner.notes = f"{winner.notes}\n{loser.notes}"
    if not winner.avatar_stored_name and loser.avatar_stored_name:
        winner.avatar_stored_name = loser.avatar_stored_name
        winner.avatar_mime = loser.avatar_mime
        winner.avatar_source_url = loser.avatar_source_url
        winner.avatar_updated_at = loser.avatar_updated_at
        winner.avatar_checked_at = loser.avatar_checked_at

    old_phone = str(loser.phone or "")
    new_phone = str(winner.phone or "")

    # Move or merge Conversations
    loser_convs = Conversation.query.filter_by(contact_id=loser.id).order_by(Conversation.id.asc()).all()
    for lconv in loser_convs:
        existing_wconv = Conversation.query.filter_by(contact_id=winner.id, number_id=lconv.number_id).first()
        if existing_wconv is None:
            lconv.contact_id = winner.id
            if old_phone and new_phone and old_phone != new_phone:
                Message.query.filter_by(
                    conversation_id=lconv.id, direction="in", sender_phone=old_phone
                ).update({"sender_phone": new_phone[:64]}, synchronize_session=False)
                Message.query.filter_by(
                    conversation_id=lconv.id, direction="out", recipient_phone=old_phone
                ).update({"recipient_phone": new_phone[:64]}, synchronize_session=False)
            stats["conversations_reassigned"] += 1
            stats["conv_pairs"].append((lconv.id, lconv.id))
            continue

        # 1. Resolve duplicate provider_message_id collisions before bulk moving messages
        w_pids = {
            pid: mid
            for mid, pid in db.session.query(Message.id, Message.provider_message_id)
            .filter(
                Message.conversation_id == existing_wconv.id,
                Message.provider_message_id.isnot(None),
                Message.provider_message_id != "",
            )
            .all()
        }
        dup_dropped = 0
        if w_pids:
            colliding = (
                Message.query.filter(
                    Message.conversation_id == lconv.id,
                    Message.provider_message_id.in_(list(w_pids.keys())),
                )
                .all()
            )
            for lmsg in colliding:
                wmsg = db.session.get(Message, w_pids[lmsg.provider_message_id])
                if wmsg is not None:
                    _merge_duplicate_message(wmsg, lmsg, winner, existing_wconv)
                    dup_dropped += 1
            if dup_dropped:
                db.session.flush()

        # 2. Move remaining non-colliding messages, preserving original timestamps and order
        moved = Message.query.filter_by(conversation_id=lconv.id).update(
            {"conversation_id": existing_wconv.id}, synchronize_session=False
        )
        if old_phone and new_phone and old_phone != new_phone:
            Message.query.filter_by(
                conversation_id=existing_wconv.id, direction="in", sender_phone=old_phone
            ).update({"sender_phone": new_phone[:64]}, synchronize_session=False)
            Message.query.filter_by(
                conversation_id=existing_wconv.id, direction="out", recipient_phone=old_phone
            ).update({"recipient_phone": new_phone[:64]}, synchronize_session=False)

        # 3. Re-point all conversation-scoped child tables
        AIResponseDecision.query.filter_by(conversation_id=lconv.id).update(
            {"conversation_id": existing_wconv.id}, synchronize_session=False
        )
        PropertyInquiry.query.filter_by(conversation_id=lconv.id).update(
            {"conversation_id": existing_wconv.id, "contact_id": winner.id}, synchronize_session=False
        )
        ConversationAssignment.query.filter_by(conversation_id=lconv.id).update(
            {"conversation_id": existing_wconv.id}, synchronize_session=False
        )
        OutboundJob.query.filter_by(conversation_id=lconv.id).update(
            {"conversation_id": existing_wconv.id, "contact_id": winner.id}, synchronize_session=False
        )

        # Avoid duplicating blank auto-created WhatsApp Lead rows
        has_w_lead = (
            Lead.query.filter_by(conversation_id=existing_wconv.id, source="whatsapp", property_id=None)
            .filter(Lead.source_url == "")
            .first()
            is not None
        )
        for lead_row in Lead.query.filter_by(conversation_id=lconv.id).all():
            if has_w_lead and lead_row.source == "whatsapp" and lead_row.property_id is None and not lead_row.source_url:
                db.session.delete(lead_row)
            else:
                lead_row.conversation_id = existing_wconv.id
                lead_row.contact_id = winner.id

        # Migrate anomaly flag if present on loser conversation
        l_anom = services.get_setting(f"wa_conv_anomaly_{lconv.id}", None)
        if l_anom is not None and services.get_setting(f"wa_conv_anomaly_{existing_wconv.id}", None) is None:
            services.set_setting(f"wa_conv_anomaly_{existing_wconv.id}", l_anom)

        if existing_wconv.assigned_account_id is None and lconv.assigned_account_id is not None:
            existing_wconv.assigned_account_id = lconv.assigned_account_id
        if lconv.created_at and (
            existing_wconv.created_at is None
            or _as_utc(lconv.created_at) < _as_utc(existing_wconv.created_at)
        ):
            existing_wconv.created_at = lconv.created_at

        db.session.flush()
        max_msg_ts, max_in_ts = (
            db.session.query(
                func.max(Message.timestamp),
                func.max(case((Message.direction == "in", Message.timestamp))),
            )
            .filter(Message.conversation_id == existing_wconv.id)
            .one()
        )
        if max_msg_ts is not None:
            existing_wconv.last_message_at = max_msg_ts
        elif lconv.last_message_at and (
            existing_wconv.last_message_at is None
            or _as_utc(lconv.last_message_at) > _as_utc(existing_wconv.last_message_at)
        ):
            existing_wconv.last_message_at = lconv.last_message_at

        if max_in_ts is not None:
            existing_wconv.last_inbound_at = max_in_ts
        elif lconv.last_inbound_at and (
            existing_wconv.last_inbound_at is None
            or _as_utc(lconv.last_inbound_at) > _as_utc(existing_wconv.last_inbound_at)
        ):
            existing_wconv.last_inbound_at = lconv.last_inbound_at

        ms.clear_whatsapp_message_events(lconv.id)
        db.session.delete(lconv)
        db.session.flush()
        ms.reconcile_conversation_read_state(existing_wconv)

        stats["conversations_merged"] += 1
        stats["messages_moved"] += int(moved or 0)
        stats["duplicates_dropped"] += dup_dropped
        stats["conv_pairs"].append((lconv.id, existing_wconv.id))

    Lead.query.filter_by(contact_id=loser.id).update({"contact_id": winner.id}, synchronize_session=False)
    CustomerRequirement.query.filter_by(contact_id=loser.id).update({"contact_id": winner.id}, synchronize_session=False)
    PropertyInquiry.query.filter_by(contact_id=loser.id).update({"contact_id": winner.id}, synchronize_session=False)
    Viewing.query.filter_by(client_id=loser.id).update({"client_id": winner.id}, synchronize_session=False)
    OutboundJob.query.filter_by(contact_id=loser.id).update({"contact_id": winner.id}, synchronize_session=False)

    # Merge any existing conflicts
    for lc in ClientConflict.query.filter_by(client_id=loser.id).all():
        wc = ClientConflict.query.filter_by(client_id=winner.id, contacting_agent_id=lc.contacting_agent_id).first()
        if wc is None:
            lc.client_id = winner.id
        else:
            wc.first_seen = min(wc.first_seen, lc.first_seen)
            wc.last_seen = max(wc.last_seen, lc.last_seen)
            wc.count = int(wc.count or 0) + int(lc.count or 0)
            if lc.status == "open":
                wc.status = "open"
            db.session.delete(lc)

    db.session.flush()
    db.session.delete(loser)
    db.session.flush()
    return stats


def find_lid_contacts_for_line(line: WhatsAppPhoneNumber | None, lid_digits: str) -> list[ClientContact]:
    """Return all session-scoped `lid:*:<lid_digits>` ClientContact rows belonging to `line`."""
    clean_lid = re.sub(r"\D+", "", str(lid_digits or "").split("@", 1)[0].split(":", 1)[0])
    if not clean_lid:
        return []
    candidates: set[str] = set()
    if line is not None:
        aid = line.agent_id or line.default_agent_id
        ag = db.session.get(UserAccount, aid) if aid else None
        if ag and ag.account_code:
            candidates.add(f"lid:{ag.account_code[:16]}:{clean_lid}"[:64])
        if line.id:
            candidates.add(f"lid:L{line.id}:{clean_lid}"[:64])
    candidates.add(f"lid:session:{clean_lid}"[:64])

    found: dict[int, ClientContact] = {}
    if candidates:
        for row in ClientContact.query.filter(ClientContact.phone.in_(list(candidates))).all():
            found[row.id] = row
    if line is not None and line.id:
        suffix_rows = (
            ClientContact.query.join(Conversation, Conversation.contact_id == ClientContact.id)
            .filter(
                Conversation.number_id == line.id,
                ClientContact.phone.like(f"lid:%:{clean_lid}"),
            )
            .all()
        )
        for row in suffix_rows:
            found[row.id] = row
    return sorted(found.values(), key=lambda c: c.id)


def merge_lid_contact_into_phone(
    line: WhatsAppPhoneNumber | None,
    lid_digits: str,
    phone: str,
    *,
    dry_run: bool = False,
) -> dict:
    """Merge (or rename in-place) any `lid:*:<lid_digits>` contact on `line` into canonical `phone`."""
    clean_lid = re.sub(r"\D+", "", str(lid_digits or "").split("@", 1)[0].split(":", 1)[0])
    norm_phone = normalize_client_phone(phone)
    if not clean_lid or not is_known_phone(norm_phone):
        return {"action": "noop", "reason": "invalid_inputs"}

    losers = find_lid_contacts_for_line(line, clean_lid)
    if not losers:
        return {"action": "noop", "reason": "no_lid_contact"}

    if not dry_run:
        lock_key = f"wa_lid_merge:{line.id if line and line.id else 0}:{clean_lid}"
        db.session.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": lock_key})
        losers = find_lid_contacts_for_line(line, clean_lid)
        if not losers:
            return {"action": "noop", "reason": "no_lid_contact"}

    winner = ClientContact.query.filter_by(phone=norm_phone).first()
    if winner is None:
        primary_loser = losers[0]
        extra_losers = losers[1:]
        if dry_run:
            lconvs = Conversation.query.filter_by(contact_id=primary_loser.id).all()
            msg_cnt = (
                Message.query.filter(Message.conversation_id.in_([c.id for c in lconvs])).count()
                if lconvs
                else 0
            )
            return {
                "action": "rename",
                "contact_id": primary_loser.id,
                "from_phone": primary_loser.phone,
                "to_phone": norm_phone,
                "conversation_ids": [c.id for c in lconvs],
                "messages_count": msg_cnt,
                "extra_merged": len(extra_losers),
            }
        old_phone = primary_loser.phone
        with db.session.begin_nested():
            primary_loser.phone = norm_phone
            lconv_ids = [
                cid for (cid,) in db.session.query(Conversation.id).filter_by(contact_id=primary_loser.id).all()
            ]
            if lconv_ids:
                Message.query.filter(
                    Message.conversation_id.in_(lconv_ids),
                    Message.direction == "in",
                    Message.sender_phone == old_phone,
                ).update({"sender_phone": norm_phone[:64]}, synchronize_session=False)
                Message.query.filter(
                    Message.conversation_id.in_(lconv_ids),
                    Message.direction == "out",
                    Message.recipient_phone == old_phone,
                ).update({"recipient_phone": norm_phone[:64]}, synchronize_session=False)
            db.session.flush()
            for extra in extra_losers:
                _merge_contacts(primary_loser, extra)
        return {
            "action": "renamed",
            "contact_id": primary_loser.id,
            "from_phone": old_phone,
            "to_phone": norm_phone,
            "extra_merged": len(extra_losers),
        }

    if dry_run:
        plan = []
        for loser in losers:
            if loser.id == winner.id:
                continue
            lconvs = Conversation.query.filter_by(contact_id=loser.id).all()
            for lconv in lconvs:
                wconv = Conversation.query.filter_by(contact_id=winner.id, number_id=lconv.number_id).first()
                l_total = Message.query.filter_by(conversation_id=lconv.id).count()
                dup_cnt = 0
                if wconv is not None:
                    w_pids = {
                        pid
                        for (pid,) in db.session.query(Message.provider_message_id)
                        .filter(
                            Message.conversation_id == wconv.id,
                            Message.provider_message_id.isnot(None),
                            Message.provider_message_id != "",
                        )
                        .all()
                    }
                    if w_pids:
                        dup_cnt = Message.query.filter(
                            Message.conversation_id == lconv.id,
                            Message.provider_message_id.in_(list(w_pids)),
                        ).count()
                plan.append(
                    {
                        "loser_contact_id": loser.id,
                        "loser_phone": loser.phone,
                        "loser_name": loser.name,
                        "loser_conv_id": lconv.id,
                        "winner_contact_id": winner.id,
                        "winner_phone": winner.phone,
                        "winner_name": winner.name,
                        "winner_conv_id": wconv.id if wconv else None,
                        "messages_to_move": l_total - dup_cnt,
                        "duplicates_to_drop": dup_cnt,
                    }
                )
        return {"action": "merge", "winner_contact_id": winner.id, "winner_phone": winner.phone, "plan": plan}

    merged_results = []
    for loser in losers:
        if loser.id == winner.id:
            continue
        with db.session.begin_nested():
            merged_results.append(_merge_contacts(winner, loser))
    return {
        "action": "merged",
        "winner_contact_id": winner.id,
        "winner_phone": winner.phone,
        "results": merged_results,
    }


def backfill_existing_contacts() -> dict:
    """Normalize existing phones, merge duplicates (oldest conversation wins), and create conflict records."""
    stats = {"merged": 0, "owners_assigned": 0, "conflicts_created": 0, "convs_excluded": 0}

    contacts = ClientContact.query.order_by(ClientContact.id.asc()).all()
    by_norm: dict[str, ClientContact] = {}

    for c in list(contacts):
        convs = Conversation.query.filter_by(contact_id=c.id).order_by(Conversation.id.asc()).all()
        first_conv = convs[0] if convs else None
        first_line = db.session.get(WhatsAppPhoneNumber, first_conv.number_id) if first_conv and first_conv.number_id else None
        eff_agent_id = (
            c.primary_agent_id
            or (first_conv.assigned_account_id if first_conv else None)
            or (first_line.agent_id if first_line else None)
            or (first_line.default_agent_id if first_line else None)
        )
        eff_agent = db.session.get(UserAccount, eff_agent_id) if eff_agent_id else None
        norm = normalize_client_phone(
            c.phone,
            is_lid_only=c.is_lid_scoped,
            agent_code=eff_agent.account_code if eff_agent else "",
            line_id=first_line.id if first_line else None,
        )
        if not norm:
            continue
        existing = by_norm.get(norm)
        if existing is None:
            other_db = ClientContact.query.filter(ClientContact.phone == norm, ClientContact.id != c.id).first()
            if other_db is not None:
                existing = other_db
                by_norm[norm] = other_db
        if existing is not None and existing.id != c.id:
            _merge_contacts(existing, c)
            stats["merged"] += 1
        else:
            if c.phone != norm:
                c.phone = norm
                db.session.flush()
            by_norm[norm] = c

    # Assign owner by oldest conversation (if unassigned or multiple agents exist) and create conflicts
    all_contacts = ClientContact.query.order_by(ClientContact.id.asc()).all()
    for c in all_contacts:
        convs = Conversation.query.filter_by(contact_id=c.id).all()
        if not convs:
            continue
        conv_info = []
        for conv in convs:
            line = db.session.get(WhatsAppPhoneNumber, conv.number_id) if conv.number_id else None
            aid = conv.assigned_account_id or (line.agent_id if line else None) or (line.default_agent_id if line else None)
            if not aid:
                continue
            min_ts, max_ts, in_cnt = (
                db.session.query(
                    func.min(Message.timestamp),
                    func.max(Message.timestamp),
                    func.count(case((Message.direction == "in", Message.id))),
                )
                .filter(Message.conversation_id == conv.id)
                .one()
            )
            first_ts = _as_utc(min_ts) or _as_utc(conv.created_at) or utcnow()
            last_ts = _as_utc(max_ts) or _as_utc(conv.created_at) or first_ts
            conv_info.append((first_ts, conv.id, conv, aid, last_ts, max(1, int(in_cnt or 0))))

        if not conv_info:
            continue

        conv_info.sort(key=lambda x: (x[0], x[1]))
        oldest_first_ts, _, _, oldest_aid, _, _ = conv_info[0]
        if c.primary_agent_id is None:
            c.primary_agent_id = oldest_aid
            c.agent_connected_at = c.agent_connected_at or oldest_first_ts
            if not c.connection_source:
                c.connection_source = "whatsapp"
            stats["owners_assigned"] += 1

        owner_aid = c.primary_agent_id
        for first_ts, _, conv, aid, last_ts, msg_cnt in conv_info:
            if aid == owner_aid:
                continue
            if conv.counts_for_analytics:
                conv.counts_for_analytics = False
                Message.query.filter_by(conversation_id=conv.id).update(
                    {"counts_for_analytics": False}, synchronize_session=False
                )
                PropertyInquiry.query.filter_by(conversation_id=conv.id).update(
                    {"counts_for_analytics": False}, synchronize_session=False
                )
                stats["convs_excluded"] += 1

            conflict = ClientConflict.query.filter_by(client_id=c.id, contacting_agent_id=aid).first()
            if conflict is None:
                conflict = ClientConflict(
                    client_id=c.id,
                    contacting_agent_id=aid,
                    first_seen=first_ts,
                    last_seen=last_ts,
                    count=msg_cnt,
                    status="open",
                )
                db.session.add(conflict)
                stats["conflicts_created"] += 1
            else:
                conflict.first_seen = min(_as_utc(conflict.first_seen) or first_ts, first_ts)
                conflict.last_seen = max(_as_utc(conflict.last_seen) or last_ts, last_ts)
                conflict.count = max(int(conflict.count or 0), msg_cnt)

    db.session.flush()
    return stats


def resolve_conflict(actor: UserAccount, conflict_id: int) -> ClientConflict:
    if not is_manager(actor):
        raise ApiError(403, "forbidden", "Only the owner or an authorized manager can resolve conflicts.")
    conflict = db.session.get(ClientConflict, conflict_id)
    if not conflict:
        raise ApiError(404, "not_found", "Conflict not found.")
    client = db.session.get(ClientContact, conflict.client_id)
    contacting = db.session.get(UserAccount, conflict.contacting_agent_id)
    owner_agent = db.session.get(UserAccount, client.primary_agent_id) if client and client.primary_agent_id else None

    conflict.status = "resolved"
    conflict.resolved_at = utcnow()
    conflict.resolved_by_code = actor.account_code

    when_str = utcnow().astimezone(CAIRO).strftime("%Y-%m-%d %H:%M")
    client_label = client.label if client else f"#{conflict.client_id}"
    agent_a = owner_agent.display_name if owner_agent else "—"
    agent_b = contacting.display_name if contacting else "—"
    record_management_action(
        actor,
        "client.conflict_resolve",
        "client_conflict",
        str(conflict.id),
        {
            "client_id": conflict.client_id,
            "client_name": client_label,
            "owner_agent": owner_agent.account_code if owner_agent else None,
            "contacting_agent": contacting.account_code if contacting else None,
            "time": when_str,
        },
        owner_notification_desc=(
            f"{actor.display_name} ({actor.account_code}) resolved conflict for client {client_label} "
            f"(owner: {agent_a}, contacting: {agent_b}) at {when_str}."
        ),
        link=f"#clients/{conflict.client_id}",
        notify_owner=True,
    )
    db.session.commit()
    return conflict


def transfer_client_ownership(actor: UserAccount, client_id: int, target_agent_code: str) -> ClientContact:
    if not is_manager(actor):
        raise ApiError(403, "forbidden", "Only the owner or an authorized manager can transfer clients.")
    client = db.session.get(ClientContact, client_id)
    if not client:
        raise ApiError(404, "not_found", "Client not found.")
    new_agent = UserAccount.query.filter(
        UserAccount.account_code == str(target_agent_code or "").strip(),
        UserAccount.role.in_(("agent", "owner")),
        UserAccount.status == "active",
    ).first()
    if not new_agent:
        raise ApiError(400, "invalid_agent", "Choose an active agent account.", {"agent": "Choose an active agent account."})

    old_agent = db.session.get(UserAccount, client.primary_agent_id) if client.primary_agent_id else None
    if old_agent and old_agent.id == new_agent.id:
        return client

    now_dt = utcnow()
    client.primary_agent_id = new_agent.id
    client.agent_connected_at = now_dt
    client.connection_source = "transfer"

    # Resolve any open conflicts involving the new owning agent
    ClientConflict.query.filter_by(client_id=client.id, contacting_agent_id=new_agent.id, status="open").update(
        {"status": "resolved", "resolved_at": now_dt, "resolved_by_code": actor.account_code},
        synchronize_session=False,
    )

    # IMPORTANT: Ownership transfer applies forward-only for future analytics on Conversation;
    # existing historical Message / PropertyInquiry rows are intentionally left untouched.
    _update_future_conversation_analytics_flags(client.id, old_agent.id if old_agent else None, new_agent.id)

    when_str = now_dt.astimezone(CAIRO).strftime("%Y-%m-%d %H:%M")
    old_label = f"{old_agent.display_name} ({old_agent.account_code})" if old_agent else "Unassigned"
    new_label = f"{new_agent.display_name} ({new_agent.account_code})"
    record_management_action(
        actor,
        "client.transfer",
        "client",
        str(client.id),
        {
            "client_id": client.id,
            "client_name": client.label,
            "from_agent": old_agent.account_code if old_agent else None,
            "to_agent": new_agent.account_code,
            "time": when_str,
        },
        owner_notification_desc=(
            f"{actor.display_name} ({actor.account_code}) transferred client {client.label} "
            f"from {old_label} to {new_label} at {when_str}."
        ),
        link=f"#clients/{client.id}",
        notify_owner=True,
    )
    db.session.commit()
    return client


def _update_future_conversation_analytics_flags(client_id: int, old_agent_id: int | None, new_agent_id: int) -> None:
    """Enable analytics on conversations belonging to the new owner without rewriting the previous owner's history."""
    convs = Conversation.query.filter_by(contact_id=client_id).all()
    for conv in convs:
        line = db.session.get(WhatsAppPhoneNumber, conv.number_id) if conv.number_id else None
        conv_aid = conv.assigned_account_id or (line.agent_id if line else None) or (line.default_agent_id if line else None)
        if conv_aid == new_agent_id:
            conv.counts_for_analytics = True


def bulk_transfer_agent_clients(actor: UserAccount, from_agent_code: str, to_agent_code: str) -> int:
    if not is_manager(actor):
        raise ApiError(403, "forbidden", "Only the owner or an authorized manager can transfer clients.")
    src_agent = UserAccount.query.filter_by(account_code=str(from_agent_code or "").strip()).first()
    if not src_agent or src_agent.role not in ("agent", "owner"):
        raise ApiError(400, "invalid_agent", "Choose a valid source agent.", {"from_agent": "Choose a valid source agent."})
    dst_agent = UserAccount.query.filter(
        UserAccount.account_code == str(to_agent_code or "").strip(),
        UserAccount.role.in_(("agent", "owner")),
        UserAccount.status == "active",
    ).first()
    if not dst_agent:
        raise ApiError(400, "invalid_agent", "Choose an active destination agent.", {"to_agent": "Choose an active agent."})
    if src_agent.id == dst_agent.id:
        raise ApiError(400, "invalid_transfer", "Source and destination agents must differ.", {"to_agent": "Choose a different agent."})

    clients = ClientContact.query.filter_by(primary_agent_id=src_agent.id).all()
    now_dt = utcnow()
    client_ids = [c.id for c in clients]
    for c in clients:
        c.primary_agent_id = dst_agent.id
        c.agent_connected_at = now_dt
        c.connection_source = "bulk_transfer"
        _update_future_conversation_analytics_flags(c.id, src_agent.id, dst_agent.id)

    if client_ids:
        ClientConflict.query.filter(
            ClientConflict.client_id.in_(client_ids),
            ClientConflict.contacting_agent_id == dst_agent.id,
            ClientConflict.status == "open",
        ).update(
            {"status": "resolved", "resolved_at": now_dt, "resolved_by_code": actor.account_code},
            synchronize_session=False,
        )

    count = len(clients)
    when_str = now_dt.astimezone(CAIRO).strftime("%Y-%m-%d %H:%M")
    record_management_action(
        actor,
        "client.bulk_transfer",
        "account",
        dst_agent.account_code,
        {
            "from_agent": src_agent.account_code,
            "to_agent": dst_agent.account_code,
            "count": count,
            "time": when_str,
        },
        owner_notification_desc=(
            f"{actor.display_name} ({actor.account_code}) transferred {count} client(s) "
            f"from {src_agent.display_name} ({src_agent.account_code}) to {dst_agent.display_name} ({dst_agent.account_code}) at {when_str}."
        ),
        link="#clients",
        notify_owner=True,
    )
    db.session.commit()
    return count


def _chat_target_for_viewer(viewer: UserAccount, client: ClientContact) -> dict:
    """Resolve best WhatsApp chat target for `viewer` messaging `client` (prefers sendable & owning-agent chat)."""
    from . import messaging as ms

    convs = (
        Conversation.query.filter_by(contact_id=client.id)
        .order_by(Conversation.last_message_at.desc().nullslast(), Conversation.id.desc())
        .all()
    )
    if not convs:
        return {"chat_link": None, "conversation_id": None, "agent_code": "", "can_send": False}

    ordered = sorted(
        convs,
        key=lambda c: (
            0 if ms.can_send(viewer, c) else 1,
            0 if (client.primary_agent_id and c.assigned_account_id == client.primary_agent_id) else 1,
            -(c.last_message_at.timestamp() if c.last_message_at else 0),
            -c.id,
        ),
    )
    for conv in ordered:
        if viewer.role == "owner":
            line = db.session.get(WhatsAppPhoneNumber, conv.number_id) if conv.number_id else None
            aid = (line.agent_id if line and line.agent_id else conv.assigned_account_id)
            ag = db.session.get(UserAccount, aid) if aid else None
            ag_code = ag.account_code if ag and ag.role in ("agent", "owner") else ""
            scope = f"?agent={ag_code}" if ag_code else ""
            return {
                "chat_link": f"#whatsapp/{conv.id}{scope}",
                "conversation_id": conv.id,
                "agent_code": ag_code,
                "can_send": True,
            }
        if ms.conv_visible(viewer, conv):
            return {
                "chat_link": f"#whatsapp/{conv.id}",
                "conversation_id": conv.id,
                "agent_code": "",
                "can_send": bool(ms.can_send(viewer, conv)),
            }
    return {"chat_link": None, "conversation_id": None, "agent_code": "", "can_send": False}


def _chat_link_for_viewer(viewer: UserAccount, client: ClientContact) -> tuple[str | None, int | None]:
    """Return (hash_link, conversation_id) only if viewer is allowed to open that WhatsApp chat."""
    target = _chat_target_for_viewer(viewer, client)
    return target["chat_link"], target["conversation_id"]


# ---------------- waitlist matching & fulfillment ----------------
def _requirement_has_criteria(req: CustomerRequirement | None) -> bool:
    if req is None:
        return False
    if req.budget_min is not None or req.budget_max is not None:
        return True
    if str(req.governorate or "").strip() or str(req.city or "").strip() or str(req.address or "").strip():
        return True
    if isinstance(req.districts, list) and any(str(d or "").strip() for d in req.districts):
        return True
    if str(req.property_type or "").strip() or str(req.notes or "").strip():
        return True
    if req.area_min is not None or req.area_max is not None or req.bedrooms is not None or req.bathrooms is not None:
        return True
    return False


def _property_matches_requirement(prop: CentralProperty, req: CustomerRequirement) -> bool:
    """Return True if a published, available CentralProperty satisfies all populated criteria on `req`."""
    if not prop or not req or not _requirement_has_criteria(req):
        return False
    if prop.status != "published" or str(prop.availability or "").strip().lower() != "available":
        return False

    # Location: Governorate / City
    req_gov = str(req.governorate or req.city or "").strip()
    if req_gov:
        prop_city = str(prop.city or "").strip()
        if not prop_city or prop_city.casefold() != req_gov.casefold():
            return False

    # Location: Districts
    req_districts = [str(d).strip() for d in (req.districts or []) if str(d or "").strip()]
    if req_districts:
        prop_addr = str(prop.address or "").strip()
        addr_segments = [seg.strip().casefold() for seg in prop_addr.split(",") if seg.strip()]
        addr_cf = prop_addr.casefold()
        matched_dist = any(
            (d.casefold() in addr_segments) or (d.casefold() in addr_cf)
            for d in req_districts
        )
        if not matched_dist:
            return False

    # Budget
    if req.budget_min is not None or req.budget_max is not None:
        if prop.price is None:
            return False
        prop_price = Decimal(str(prop.price))
        if req.budget_min is not None and prop_price < Decimal(str(req.budget_min)):
            return False
        if req.budget_max is not None and prop_price > Decimal(str(req.budget_max)):
            return False

    # Property type
    req_ptype = str(req.property_type or "").strip()
    if req_ptype:
        from .search_feasibility import get_ptype_synonyms
        variants = get_ptype_synonyms(req_ptype) or [req_ptype]
        prop_pt = str(prop.property_type or "").strip().casefold()
        if not prop_pt or not any(str(v).strip().casefold() in prop_pt for v in variants):
            return False

    # Intent (only enforce when explicitly set to 'rent', because Quick Waitlist leaves default 'buy')
    if str(req.intent or "").strip().lower() == "rent":
        if str(prop.transaction or "").strip().lower() != "rent":
            return False

    # Area / bedrooms / bathrooms
    if req.area_min is not None or req.area_max is not None:
        if prop.area is None:
            return False
        prop_area = Decimal(str(prop.area))
        if req.area_min is not None and prop_area < Decimal(str(req.area_min)):
            return False
        if req.area_max is not None and prop_area > Decimal(str(req.area_max)):
            return False
    if req.bedrooms is not None:
        if prop.bedrooms is None or int(prop.bedrooms) < int(req.bedrooms):
            return False
    if req.bathrooms is not None:
        if prop.bathrooms is None or int(prop.bathrooms) < int(req.bathrooms):
            return False

    return True


def _serialize_matched_property(prop: CentralProperty) -> dict:
    return {
        "code": prop.code,
        "title": prop.title,
        "city": prop.city or "",
        "address": prop.address or "",
        "property_type": prop.property_type or "",
        "transaction": prop.transaction or "sale",
        "price": float(prop.price) if prop.price is not None else None,
        "currency": prop.currency or "EGP",
        "availability": prop.availability or "available",
        "ad": prop.ad or "",
        "formatted_ad": pr.format_property_ad(prop),
        "href": f"#workspace/{prop.code}",
    }


def _matching_properties_for_requirement(
    req: CustomerRequirement,
    scope_user: UserAccount | None,
    *,
    candidates: list[CentralProperty] | None = None,
) -> list[CentralProperty]:
    if not _requirement_has_criteria(req):
        return []
    if candidates is None:
        candidates = (
            CentralProperty.query.filter(
                CentralProperty.status == "published",
                CentralProperty.availability == "available",
            )
            .order_by(CentralProperty.updated_at.desc(), CentralProperty.id.desc())
            .all()
        )
    out = []
    for prop in candidates:
        if not _property_matches_requirement(prop, req):
            continue
        if scope_user is not None and not pr.visible_to(scope_user, prop):
            continue
        out.append(prop)
        if len(out) >= 10:
            break
    return out


def _format_waitlist_summary_text(req: CustomerRequirement) -> str:
    parts = []
    loc = str(req.address or "").strip()
    if not loc:
        gov = str(req.governorate or req.city or "").strip()
        dist = (req.districts[0] if isinstance(req.districts, list) and req.districts else "")
        loc = f"{gov} — {dist}" if (gov and dist) else (gov or dist)
    if loc:
        parts.append(loc)
    if req.budget_min is not None or req.budget_max is not None:
        lo = f"{int(req.budget_min):,}" if req.budget_min is not None else "Any"
        hi = f"{int(req.budget_max):,}" if req.budget_max is not None else "Any"
        parts.append(f"{lo} – {hi} {req.currency or 'EGP'}")
    if str(req.property_type or "").strip():
        parts.append(str(req.property_type).replace("_", " ").title())
    return " · ".join(parts)


def serialize_waitlist_for_client(
    viewer: UserAccount,
    client: ClientContact,
    *,
    candidates: list[CentralProperty] | None = None,
) -> list[dict]:
    reqs = (
        CustomerRequirement.query.filter(
            CustomerRequirement.contact_id == client.id,
            CustomerRequirement.status != "closed",
        )
        .order_by(CustomerRequirement.updated_at.desc(), CustomerRequirement.id.desc())
        .all()
    )
    active_reqs = [r for r in reqs if _requirement_has_criteria(r)]
    if not active_reqs:
        return []
    if candidates is None:
        candidates = (
            CentralProperty.query.filter(
                CentralProperty.status == "published",
                CentralProperty.availability == "available",
            )
            .order_by(CentralProperty.updated_at.desc(), CentralProperty.id.desc())
            .all()
        )
    out = []
    for req in active_reqs:
        matches = _matching_properties_for_requirement(req, viewer, candidates=candidates)
        dists = list(req.districts) if isinstance(req.districts, list) else []
        out.append({
            "id": req.id,
            "property_type": req.property_type or "",
            "governorate": req.governorate or req.city or "",
            "district": dists[0] if dists else "",
            "districts": dists,
            "address": req.address or "",
            "budget_min": float(req.budget_min) if req.budget_min is not None else None,
            "budget_max": float(req.budget_max) if req.budget_max is not None else None,
            "currency": req.currency or "EGP",
            "intent": req.intent or "buy",
            "notes": req.notes or "",
            "status": "fulfilled" if matches else (req.status if req.status != "fulfilled" else "unverified"),
            "fulfilled": bool(matches),
            "match_count": len(matches),
            "summary_text": _format_waitlist_summary_text(req),
            "matching_properties": [_serialize_matched_property(m) for m in matches],
            "updated_at": services.iso(req.updated_at),
        })
    return out


def upsert_client_waitlist(actor: UserAccount, client_id: int, data: dict) -> list[dict]:
    """Create or update a client's active waitlist entry directly from the Clients page."""
    client = db.session.get(ClientContact, client_id)
    if not client or not _can_view_client(actor, client):
        raise ApiError(404, "not_found", "Client not found.")
    if not isinstance(data, dict):
        raise ApiError(400, "invalid_request", "Body must be a JSON object.")

    from .routes.whatsapp import _validate_waitlist_location

    def _parse_budget(val, field_name):
        if val is None or val == "":
            return None
        try:
            d = Decimal(str(val).replace(",", "").strip())
        except (InvalidOperation, ValueError):
            raise ApiError(400, "invalid_budget", f"{field_name} must be a valid number.")
        if d < 0 or d > Decimal("999999999999"):
            raise ApiError(400, "invalid_budget", f"{field_name} must be between 0 and 999,999,999,999.")
        return d

    b_min = _parse_budget(data.get("budget_min"), "budget_min")
    b_max = _parse_budget(data.get("budget_max"), "budget_max")
    if b_min is not None and b_max is not None and b_min > b_max:
        raise ApiError(400, "invalid_budget", "Minimum budget cannot exceed maximum budget.")

    gov_en, dist_en, canonical_address = _validate_waitlist_location(data)
    prop_type = str(data.get("property_type") or "").strip()[:40]
    notes = str(data.get("notes") or "").strip()[:1000]
    raw_intent = str(data.get("intent") or "buy").strip().lower()
    intent = raw_intent if raw_intent in ("buy", "rent") else "buy"

    req = (
        CustomerRequirement.query.filter(
            CustomerRequirement.contact_id == client.id,
            CustomerRequirement.status != "closed",
        )
        .order_by(CustomerRequirement.id.desc())
        .first()
    )
    now = utcnow()
    if not req:
        req = CustomerRequirement(
            contact_id=client.id,
            created_by_code=actor.account_code,
            status="confirmed",
            created_at=now,
            updated_at=now,
        )
        db.session.add(req)
        db.session.flush()

    changes = {}
    new_dists = [dist_en] if dist_en else []
    for field, new_val in (
        ("budget_min", b_min),
        ("budget_max", b_max),
        ("governorate", gov_en),
        ("city", gov_en),
        ("districts", new_dists),
        ("address", canonical_address),
        ("property_type", prop_type),
        ("intent", intent),
        ("notes", notes),
    ):
        old_val = getattr(req, field)
        if old_val != new_val:
            changes[field] = {
                "from": float(old_val) if isinstance(old_val, Decimal) else old_val,
                "to": float(new_val) if isinstance(new_val, Decimal) else new_val,
            }
            setattr(req, field, new_val)

    matches = _matching_properties_for_requirement(req, actor)
    req.status = "fulfilled" if matches else ("confirmed" if _requirement_has_criteria(req) else "unverified")
    req.updated_at = now
    if changes:
        db.session.add(
            RequirementChange(
                requirement_id=req.id,
                actor_code=actor.account_code,
                changes=changes,
                notes="Updated via Clients Waitlist",
                created_at=now,
            )
        )
    db.session.commit()
    return serialize_waitlist_for_client(actor, client)


def evaluate_waitlist_for_property(prop: CentralProperty) -> int:
    """Match a newly created/updated/published available property against active client waitlists and emit notifications."""
    if not prop or prop.status != "published" or str(prop.availability or "").strip().lower() != "available":
        return 0

    rows = (
        db.session.query(CustomerRequirement, ClientContact)
        .join(ClientContact, ClientContact.id == CustomerRequirement.contact_id)
        .filter(CustomerRequirement.status != "closed")
        .all()
    )
    if not rows:
        return 0

    owner_acc = owner_account()
    ad_text = pr.format_property_ad(prop)
    notified = 0

    for req, client in rows:
        if not _property_matches_requirement(prop, req):
            continue
        recipient = None
        if client.primary_agent_id:
            cand = db.session.get(UserAccount, client.primary_agent_id)
            if cand and cand.status == "active":
                recipient = cand
        if recipient is None:
            recipient = owner_acc
        if recipient is None:
            continue
        if not pr.visible_to(recipient, prop):
            continue

        if req.status != "fulfilled":
            req.status = "fulfilled"
            req.updated_at = utcnow()

        # Deduplicate: do not re-emit waitlist.fulfilled for the same (recipient, property, client)
        already_sent = (
            ActivityEvent.query.filter(
                ActivityEvent.account_id == recipient.id,
                ActivityEvent.type == "waitlist.fulfilled",
                ActivityEvent.property_code == prop.code,
                ActivityEvent.meta["client_id"].astext == str(client.id),
            ).first()
            is not None
        )
        if already_sent:
            continue

        target = _chat_target_for_viewer(recipient, client)
        desc = f"Waitlist match for {client.label}: {prop.title}"
        meta = {
            "client_id": client.id,
            "client_name": client.label,
            "client_phone": client.phone,
            "conversation_id": target["conversation_id"],
            "agent_code": target["agent_code"],
            "chat_link": target["chat_link"] or f"#clients/{client.id}",
            "can_send": target["can_send"],
            "property_code": prop.code,
            "property_title": prop.title,
            "requirement_id": req.id,
            "ad_text": ad_text,
        }
        emit(
            [recipient],
            "waitlist.fulfilled",
            desc,
            target["chat_link"] or f"#clients/{client.id}",
            prop.code,
            meta=meta,
            allow_self=True,
        )
        notified += 1
    return notified


def serialize_client_list_item(
    client: ClientContact,
    viewer: UserAccount,
    *,
    owner_agent: UserAccount | None = None,
    first_contact_at: datetime | None = None,
    last_message_at: datetime | None = None,
    last_message_preview: str | None = None,
    open_conflicts: int = 0,
    viewings_count: int = 0,
    inquiries_count: int = 0,
    waitlist_summary: dict | None = None,
) -> dict:
    from .integrations import evolution

    has_phone = is_known_phone(client.phone)
    target = _chat_target_for_viewer(viewer, client)
    chat_link = target["chat_link"]
    primary_conv_id = target["conversation_id"]
    avatar_url = None
    if getattr(client, "avatar_stored_name", ""):
        ver = int(client.avatar_updated_at.timestamp()) if getattr(client, "avatar_updated_at", None) else 1
        avatar_url = f"/api/clients/{client.id}/avatar?v={ver}"
    return {
        "id": client.id,
        "name": client.name or "",
        "phone": client.phone,
        "has_phone": has_phone,
        "display_phone": format_client_phone(client.phone),
        "raw_id": extract_client_raw_id(client.phone),
        "label": client.label,
        "is_lid_scoped": client.is_lid_scoped or (not has_phone and str(client.phone or "").isdigit()),
        "avatar_url": avatar_url,
        "owner_agent": (
            {"id": owner_agent.id, "code": owner_agent.account_code, "name": owner_agent.display_name}
            if owner_agent
            else None
        ),
        "first_contact_at": services.iso(first_contact_at or client.agent_connected_at or client.created_at),
        "last_message_at": services.iso(last_message_at),
        "has_history": last_message_at is not None,
        "last_message_preview": last_message_preview,
        "chat_link": chat_link,
        "primary_conversation_id": primary_conv_id,
        "chat_agent_code": target["agent_code"],
        "can_send_chat": target["can_send"],
        "notes": client.notes or "",
        "version": int(getattr(client, "version", 1) or 1),
        "updated_by": getattr(client, "updated_by", None),
        "open_conflicts": int(open_conflicts or 0),
        "viewings_count": int(viewings_count or 0),
        "inquiries_count": int(inquiries_count or 0),
        "waitlist_summary": waitlist_summary,
    }


def _can_view_client(viewer: UserAccount, client: ClientContact) -> bool:
    return is_manager(viewer) or (client.primary_agent_id == viewer.id)


def get_client_avatar_file(viewer: UserAccount, client_id: int) -> tuple[str, str]:
    """Return (file_path, mime_type) for a client's cached WhatsApp profile picture."""
    from . import media_store as store

    client = db.session.get(ClientContact, client_id)
    if not client or not _can_view_client(viewer, client):
        raise ApiError(404, "not_found", "Profile picture not found.")
    rel = str(getattr(client, "avatar_stored_name", "") or "").strip()
    if not rel or not store.exists(rel):
        raise ApiError(404, "not_found", "Profile picture not found.")
    try:
        fpath = store.path_of(rel)
    except store.MediaError:
        raise ApiError(404, "not_found", "Profile picture not found.") from None
    return fpath, (client.avatar_mime or "image/jpeg")


def _waitlist_contact_ids_subquery():
    """Subquery of contact IDs that have at least one non-closed CustomerRequirement with criteria."""
    return (
        db.session.query(CustomerRequirement.contact_id)
        .filter(
            CustomerRequirement.status != "closed",
            or_(
                CustomerRequirement.budget_min.isnot(None),
                CustomerRequirement.budget_max.isnot(None),
                CustomerRequirement.governorate != "",
                CustomerRequirement.city != "",
                CustomerRequirement.address != "",
                CustomerRequirement.property_type != "",
                CustomerRequirement.notes != "",
                CustomerRequirement.area_min.isnot(None),
                CustomerRequirement.area_max.isnot(None),
                CustomerRequirement.bedrooms.isnot(None),
                CustomerRequirement.bathrooms.isnot(None),
                func.jsonb_array_length(CustomerRequirement.districts) > 0,
            ),
        )
        .distinct()
    )


def list_clients_for_user(viewer: UserAccount, args: dict) -> dict:
    q_str = str(args.get("q") or "").strip()
    agent_filter = str(args.get("agent") or "").strip()
    tab = str(args.get("tab") or "all").strip().lower()
    if tab not in ("all", "assigned", "waitlist"):
        tab = "all"
    has_conflict = str(args.get("has_conflict") or "").strip() in ("1", "true", "yes")
    page = max(1, int(args["page"])) if str(args.get("page") or "").isdigit() else 1
    per_page = min(100, max(1, int(args["per_page"]))) if str(args.get("per_page") or "").isdigit() else 25

    q = ClientContact.query
    if not is_manager(viewer):
        if agent_filter and agent_filter not in (viewer.account_code, "all"):
            raise ApiError(403, "forbidden", "You can only view your own clients.")
        q = q.filter(ClientContact.primary_agent_id == viewer.id)
    elif agent_filter and agent_filter.lower() != "all":
        if agent_filter.lower() == "unassigned":
            q = q.filter(ClientContact.primary_agent_id.is_(None))
        else:
            ag = UserAccount.query.filter_by(account_code=agent_filter).first()
            if not ag:
                return {"items": [], "total": 0, "page": 1, "per_page": per_page, "tab": tab}
            q = q.filter(ClientContact.primary_agent_id == ag.id)

    if tab == "assigned":
        active_viewing_exists = exists().where(
            and_(
                Viewing.client_id == ClientContact.id,
                Viewing.status == "scheduled",
            )
        )
        q = q.filter(active_viewing_exists)
    elif tab == "waitlist":
        q = q.filter(ClientContact.id.in_(_waitlist_contact_ids_subquery()))

    if q_str:
        like = f"%{q_str}%"
        norm_digits = normalize_client_phone(q_str)
        conds = [ClientContact.name.ilike(like), ClientContact.phone.ilike(like)]
        if norm_digits:
            conds.append(ClientContact.phone.ilike(f"%{norm_digits}%"))
        q = q.filter(or_(*conds))

    if has_conflict:
        if not is_manager(viewer):
            raise ApiError(403, "forbidden", "You cannot filter by cross-agent conflicts.")
        conflict_ids = db.session.query(ClientConflict.client_id).filter(ClientConflict.status == "open")
        q = q.filter(ClientContact.id.in_(conflict_ids))

    total = q.count()
    total_pages = max(1, (total + per_page - 1) // per_page)
    page = min(page, total_pages)
    has_scheduled_viewing = exists().where(
        and_(
            Viewing.client_id == ClientContact.id,
            Viewing.status == "scheduled",
        )
    )
    clients = (
        q.order_by(
            case((has_scheduled_viewing, 0), else_=1),
            ClientContact.created_at.desc(),
            ClientContact.id.desc(),
        )
        .offset((page - 1) * per_page)
        .limit(per_page)
        .all()
    )
    if not clients:
        return {"items": [], "total": total, "page": page, "per_page": per_page, "tab": tab}

    cids = [c.id for c in clients]
    owner_ids = {c.primary_agent_id for c in clients if c.primary_agent_id}
    owners = {u.id: u for u in UserAccount.query.filter(UserAccount.id.in_(owner_ids or {-1})).all()}

    conv_stats = {}
    for cid, first_ts, last_ts in (
        db.session.query(
            Conversation.contact_id,
            func.min(Conversation.created_at),
            func.max(Conversation.last_message_at),
        )
        .filter(Conversation.contact_id.in_(cids))
        .group_by(Conversation.contact_id)
        .all()
    ):
        conv_stats[cid] = (first_ts, last_ts)

    conflict_counts = dict(
        db.session.query(ClientConflict.client_id, func.count(ClientConflict.id))
        .filter(ClientConflict.client_id.in_(cids), ClientConflict.status == "open")
        .group_by(ClientConflict.client_id)
        .all()
    ) if is_manager(viewer) else {}

    viewing_counts = dict(
        db.session.query(Viewing.client_id, func.count(Viewing.id))
        .filter(Viewing.client_id.in_(cids))
        .group_by(Viewing.client_id)
        .all()
    )
    inquiry_counts = dict(
        db.session.query(PropertyInquiry.contact_id, func.count(PropertyInquiry.id))
        .filter(PropertyInquiry.contact_id.in_(cids), PropertyInquiry.counts_for_analytics.is_(True))
        .group_by(PropertyInquiry.contact_id)
        .all()
    )

    # Batch waitlist summary for clients in this page
    reqs_by_client: dict[int, list[CustomerRequirement]] = {}
    for req in (
        CustomerRequirement.query.filter(
            CustomerRequirement.contact_id.in_(cids),
            CustomerRequirement.status != "closed",
        )
        .order_by(CustomerRequirement.updated_at.desc(), CustomerRequirement.id.desc())
        .all()
    ):
        if _requirement_has_criteria(req):
            reqs_by_client.setdefault(req.contact_id, []).append(req)

    candidate_props = None
    if reqs_by_client:
        candidate_props = (
            CentralProperty.query.filter(
                CentralProperty.status == "published",
                CentralProperty.availability == "available",
            )
            .order_by(CentralProperty.updated_at.desc(), CentralProperty.id.desc())
            .all()
        )

    items = []
    for c in clients:
        first_c, last_m = conv_stats.get(c.id, (None, None))
        c_reqs = reqs_by_client.get(c.id, [])
        wl_summary = None
        if c_reqs:
            first_req = c_reqs[0]
            all_matches = []
            seen_codes = set()
            for r in c_reqs:
                for mp in _matching_properties_for_requirement(r, viewer, candidates=candidate_props):
                    if mp.code not in seen_codes:
                        seen_codes.add(mp.code)
                        all_matches.append(_serialize_matched_property(mp))
            wl_summary = {
                "has_waitlist": True,
                "count": len(c_reqs),
                "fulfilled": bool(all_matches),
                "match_count": len(all_matches),
                "summary_text": _format_waitlist_summary_text(first_req),
                "top_match": all_matches[0] if all_matches else None,
            }
        items.append(
            serialize_client_list_item(
                c,
                viewer,
                owner_agent=owners.get(c.primary_agent_id),
                first_contact_at=first_c,
                last_message_at=last_m,
                open_conflicts=conflict_counts.get(c.id, 0),
                viewings_count=viewing_counts.get(c.id, 0),
                inquiries_count=inquiry_counts.get(c.id, 0),
                waitlist_summary=wl_summary,
            )
        )
    return {"items": items, "total": total, "page": page, "per_page": per_page, "tab": tab}


def list_forward_targets(viewer: UserAccount, q_str: str = "", limit: int = 30) -> list[dict]:
    """Search clients visible to `viewer` for forwarding a property AD to WhatsApp."""
    q = ClientContact.query
    if not is_manager(viewer):
        q = q.filter(ClientContact.primary_agent_id == viewer.id)
    q_clean = str(q_str or "").strip()
    if q_clean:
        like = f"%{q_clean}%"
        norm_digits = normalize_client_phone(q_clean)
        conds = [ClientContact.name.ilike(like), ClientContact.phone.ilike(like)]
        if norm_digits:
            conds.append(ClientContact.phone.ilike(f"%{norm_digits}%"))
        q = q.filter(or_(*conds))

    # Order by latest conversation activity first so active WhatsApp contacts appear at the top
    last_msg_sq = (
        db.session.query(
            Conversation.contact_id.label("cid"),
            func.max(Conversation.last_message_at).label("last_at"),
        )
        .group_by(Conversation.contact_id)
        .subquery()
    )
    rows = (
        q.outerjoin(last_msg_sq, last_msg_sq.c.cid == ClientContact.id)
        .order_by(last_msg_sq.c.last_at.desc().nullslast(), ClientContact.id.desc())
        .limit(min(max(1, int(limit or 30)), 100))
        .all()
    )
    if not rows:
        return []
    owner_ids = {c.primary_agent_id for c in rows if c.primary_agent_id}
    owners = {u.id: u for u in UserAccount.query.filter(UserAccount.id.in_(owner_ids or {-1})).all()}
    out = []
    for c in rows:
        target = _chat_target_for_viewer(viewer, c)
        ag = owners.get(c.primary_agent_id)
        avatar_url = None
        if getattr(c, "avatar_stored_name", ""):
            ver = int(c.avatar_updated_at.timestamp()) if getattr(c, "avatar_updated_at", None) else 1
            avatar_url = f"/api/clients/{c.id}/avatar?v={ver}"
        out.append({
            "id": c.id,
            "name": c.name or "",
            "label": c.label,
            "phone": c.phone,
            "display_phone": format_client_phone(c.phone),
            "avatar_url": avatar_url,
            "owner_agent": {"code": ag.account_code, "name": ag.display_name} if ag else None,
            "conversation_id": target["conversation_id"],
            "agent_code": target["agent_code"],
            "chat_link": target["chat_link"],
            "can_send": target["can_send"],
        })
    return out


def can_view_client_chat(viewer: UserAccount | None, client: ClientContact | None) -> bool:
    """Chat read permission:
    - Owner: always allowed.
    - Current owning agent: always allowed.
    - Non-owner `clients.manage_all` holder: allowed ONLY if the existing app's WhatsApp visibility
      setting (`whatsapp_visibility == 'all_agents'`) + `whatsapp.view_assigned` already allow reading other agents' chats.
    - Assigned non-owning agent or any other agent: never allowed.
    """
    if not viewer or not client:
        return False
    if viewer.role == "owner":
        return True
    if client.primary_agent_id and client.primary_agent_id == viewer.id:
        return True
    if perms.can(viewer, "clients.manage_all"):
        return bool(
            perms.can(viewer, "whatsapp.view_assigned")
            and services.get_setting("whatsapp_visibility", "assigned") == "all_agents"
        )
    return False


def _notes_last_edited_info(client_id: int) -> dict | None:
    log = (
        AuditLog.query.filter_by(action="client.notes_update", target_type="client", target_id=str(client_id))
        .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
        .first()
    )
    if not log:
        return None
    actor = UserAccount.query.filter_by(account_code=log.actor_code).first() if log.actor_code else None
    return {
        "by_code": log.actor_code or "",
        "by_name": actor.display_name if actor else (log.actor_code or ""),
        "at": services.iso(log.created_at),
    }


def get_client_detail(viewer: UserAccount, client_id: int) -> dict:
    from . import messaging as ms

    client = db.session.get(ClientContact, client_id)
    if not client:
        raise ApiError(404, "not_found", "Client not found.")

    if not _can_view_client(viewer, client):
        # Restricted view: agent assigned to a viewing on another agent's client
        assigned_viewings = (
            Viewing.query.filter_by(client_id=client.id, agent_id=viewer.id)
            .order_by(Viewing.scheduled_at.desc(), Viewing.id.desc())
            .all()
        )
        if not assigned_viewings:
            raise ApiError(403, "forbidden", "You do not have access to this client.")
        has_phone = is_known_phone(client.phone)
        return {
            "id": client.id,
            "restricted": True,
            "name": client.name or "",
            "phone": client.phone,
            "has_phone": has_phone,
            "display_phone": format_client_phone(client.phone),
            "raw_id": extract_client_raw_id(client.phone),
            "label": client.label,
            "is_lid_scoped": client.is_lid_scoped or (not has_phone and str(client.phone or "").isdigit()),
            "viewings": [serialize_viewing(v, viewer) for v in assigned_viewings],
            "can_edit_notes": False,
            "can_transfer": False,
            "can_schedule_viewing": False,
            "can_view_chat": False,
        }

    owner_agent = db.session.get(UserAccount, client.primary_agent_id) if client.primary_agent_id else None
    convs = Conversation.query.filter_by(contact_id=client.id).order_by(Conversation.id.asc()).all()
    conv_ids = [c.id for c in convs]

    first_msg = None
    last_msg = None
    in_count = 0
    out_count = 0
    if conv_ids:
        first_msg = (
            Message.query.filter(Message.conversation_id.in_(conv_ids), Message.msg_type != "reaction")
            .order_by(Message.timestamp.asc(), Message.id.asc())
            .first()
        )
        last_msg = (
            Message.query.filter(Message.conversation_id.in_(conv_ids), Message.msg_type != "reaction")
            .order_by(Message.timestamp.desc(), Message.id.desc())
            .first()
        )
        cnt_row = (
            db.session.query(
                func.count(case((Message.direction == "in", Message.id))),
                func.count(case((Message.direction == "out", Message.id))),
            )
            .filter(Message.conversation_id.in_(conv_ids), Message.msg_type != "reaction")
            .one()
        )
        in_count = int(cnt_row[0] or 0)
        out_count = int(cnt_row[1] or 0)

    first_contact_dt = (first_msg.timestamp if first_msg else None) or client.agent_connected_at or client.created_at
    last_message_obj = (
        {
            "body": ms.preview_text(last_msg),
            "direction": last_msg.direction,
            "timestamp": services.iso(last_msg.timestamp),
        }
        if last_msg
        else None
    )

    # Viewings on this client visible to `viewer`
    now_dt = utcnow()
    v_rows = Viewing.query.filter_by(client_id=client.id).order_by(Viewing.scheduled_at.desc(), Viewing.id.desc()).all()
    viewings = [serialize_viewing(v, viewer, now_utc=now_dt) for v in v_rows]
    upcoming = [
        v for v in viewings
        if v.get("status") == "scheduled" and not v.get("awaiting_feedback") and v.get("scheduled_at")
    ]
    upcoming.sort(key=lambda v: v["scheduled_at"])
    next_viewing = upcoming[0] if upcoming else None

    # Inquiries on this client (reuse property_inquiries)
    inq_rows = (
        PropertyInquiry.query.filter_by(contact_id=client.id)
        .filter(PropertyInquiry.counts_for_analytics.is_(True))
        .order_by(PropertyInquiry.inquired_at.desc(), PropertyInquiry.id.desc())
        .all()
    )
    prop_codes = {r.property_code for r in inq_rows if r.property_code}
    props_by_code = {
        p.code: p
        for p in CentralProperty.query.filter(CentralProperty.code.in_(prop_codes or {"__none__"})).all()
    }
    inquiries = []
    for r in inq_rows:
        cp = props_by_code.get(r.property_code)
        can_view_prop = bool(cp and cp.status != "deleted" and pr.visible_to(viewer, cp))
        inquiries.append({
            "id": r.id,
            "property_code": r.property_code,
            "property_title": cp.title if can_view_prop else None,
            "source": r.source,
            "inquired_at": services.iso(r.inquired_at),
            "is_replied": bool(r.is_replied),
            "replied_at": services.iso(r.replied_at),
            "href": f"#workspace/{r.property_code}" if can_view_prop else None,
        })

    conflicts = []
    if is_manager(viewer):
        conflicts = [
            serialize_conflict(cf)
            for cf in ClientConflict.query.filter_by(client_id=client.id)
            .order_by(ClientConflict.last_seen.desc(), ClientConflict.id.desc())
            .all()
        ]

    waitlist = serialize_waitlist_for_client(viewer, client)
    base = serialize_client_list_item(
        client,
        viewer,
        owner_agent=owner_agent,
        first_contact_at=first_contact_dt,
        last_message_at=last_msg.timestamp if last_msg else None,
        last_message_preview=last_message_obj["body"] if last_message_obj else None,
        open_conflicts=sum(1 for cf in conflicts if cf["status"] == "open"),
        viewings_count=len(viewings),
        inquiries_count=len(inquiries),
    )
    return {
        **base,
        "restricted": False,
        "last_message": last_message_obj,
        "messages_counts": {"in": in_count, "out": out_count, "total": in_count + out_count},
        "next_viewing": next_viewing,
        "notes_last_edited": _notes_last_edited_info(client.id),
        "viewings": viewings,
        "property_inquiries": inquiries,
        "conflicts": conflicts,
        "waitlist": waitlist,
        "can_edit_notes": _can_view_client(viewer, client),
        "can_transfer": is_manager(viewer),
        "can_schedule_viewing": is_manager(viewer) or (client.primary_agent_id == viewer.id),
        "can_view_chat": can_view_client_chat(viewer, client),
    }


def _parse_chat_cursor(raw: str | None) -> tuple[datetime | None, int | None]:
    s = str(raw or "").strip()
    if not s:
        return None, None
    sep = ":" if ":" in s and "|" not in s else "|"
    if sep not in s:
        raise ApiError(400, "invalid_cursor", "Invalid chat pagination cursor.")
    ts_part, id_part = s.rsplit(sep, 1)
    if not id_part.isdigit():
        raise ApiError(400, "invalid_cursor", "Invalid chat pagination cursor.")
    if ts_part.isdigit():
        return datetime.fromtimestamp(int(ts_part) / 1_000_000, tz=timezone.utc), int(id_part)
    try:
        dt = datetime.fromisoformat(ts_part.replace("Z", "+00:00").replace(" ", "+"))
    except ValueError as exc:
        raise ApiError(400, "invalid_cursor", "Invalid chat pagination cursor.") from exc
    return _as_utc(dt), int(id_part)


def _format_chat_cursor(ts: datetime, msg_id: int) -> str:
    return f"{int(round(_as_utc(ts).timestamp() * 1_000_000))}:{msg_id}"


def _classify_media_chip(msg_type: str, mime: str = "", filename: str = "") -> tuple[str, str]:
    mt = str(msg_type or "").strip().lower()
    mm = str(mime or "").strip().lower()
    if mt == "image" or mm.startswith("image/"):
        return "image", "Image"
    if mt in ("audio", "ptt", "voice") or mm.startswith("audio/"):
        return "voice", "Voice"
    if mt == "video" or mm.startswith("video/"):
        return "video", "Video"
    return "document", "Document"


def get_client_chat(viewer: UserAccount, client_id: int, *, before: str | None = None, limit: int = 50) -> dict:
    """Read-only unified chat history for a client across all agent conversations + inline event markers.

    Strictly read-only: never mutates unread_count, never marks messages read, never sends read receipts.
    """
    client = db.session.get(ClientContact, client_id)
    if not client:
        raise ApiError(404, "not_found", "Client not found.")
    if not can_view_client_chat(viewer, client):
        raise ApiError(403, "chat_forbidden", "Chat not available.")

    page_limit = max(1, min(100, int(limit or 50)))
    before_ts, before_id = _parse_chat_cursor(before)

    convs = Conversation.query.filter_by(contact_id=client.id).order_by(Conversation.id.asc()).all()
    conv_ids = [c.id for c in convs]

    # Map each conversation to its owning/handling agent and WhatsApp deep link
    line_ids = {c.number_id for c in convs if c.number_id}
    lines_by_id = {
        l.id: l for l in WhatsAppPhoneNumber.query.filter(WhatsAppPhoneNumber.id.in_(line_ids or {-1})).all()
    }
    agent_ids = set()
    for c in convs:
        line = lines_by_id.get(c.number_id)
        for aid in (line.agent_id if line else None, c.assigned_account_id, line.default_agent_id if line else None):
            if aid:
                agent_ids.add(aid)
    agents_by_id = {
        u.id: u for u in UserAccount.query.filter(UserAccount.id.in_(agent_ids or {-1})).all()
    }

    conv_meta: dict[int, dict] = {}
    for c in convs:
        line = lines_by_id.get(c.number_id)
        aid = (line.agent_id if line and line.agent_id else None) or c.assigned_account_id or (line.default_agent_id if line else None)
        ag = agents_by_id.get(aid) if aid else None
        scope = f"?agent={ag.account_code}" if (viewer.role == "owner" and ag and ag.role in ("agent", "owner")) else ""
        conv_meta[c.id] = {
            "agent": {"id": ag.id, "code": ag.account_code, "name": ag.display_name} if ag else None,
            "link": f"#whatsapp/{c.id}{scope}",
            "is_conflict_conv": bool(not c.counts_for_analytics),
        }

    # Fetch paginated messages across all conversations (strictly SELECT, no mutations)
    rows: list[Message] = []
    has_more = False
    next_before = None
    if conv_ids:
        q = Message.query.filter(
            Message.conversation_id.in_(conv_ids),
            Message.msg_type != "reaction",
        )
        if before_ts is not None and before_id is not None:
            q = q.filter(
                or_(
                    Message.timestamp < before_ts,
                    (Message.timestamp == before_ts) & (Message.id < before_id),
                )
            )
        fetched = q.order_by(Message.timestamp.desc(), Message.id.desc()).limit(page_limit + 1).all()
        has_more = len(fetched) > page_limit
        page_desc = fetched[:page_limit]
        rows = list(reversed(page_desc))
        if has_more and rows:
            oldest = rows[0]
            next_before = _format_chat_cursor(oldest.timestamp, oldest.id)

    # Batch-load media rows for messages on this page
    msg_ids = [m.id for m in rows]
    media_by_msg: dict[int, list[MessageMedia]] = {}
    if msg_ids:
        for mm in MessageMedia.query.filter(MessageMedia.message_id.in_(msg_ids)).order_by(MessageMedia.id.asc()).all():
            media_by_msg.setdefault(mm.message_id, []).append(mm)

    serialized_msgs = []
    for m in rows:
        cm = conv_meta.get(m.conversation_id, {})
        chips = []
        m_rows = media_by_msg.get(m.id, [])
        if m_rows:
            for mr in m_rows:
                kind, label = _classify_media_chip(m.msg_type, mr.mime, mr.filename)
                chips.append({
                    "id": mr.id,
                    "kind": kind,
                    "label": label,
                    "filename": mr.filename or "",
                    "mime": mr.mime or "",
                })
        elif m.msg_type in ("image", "audio", "ptt", "voice", "video", "document"):
            kind, label = _classify_media_chip(m.msg_type)
            chips.append({"id": None, "kind": kind, "label": label, "filename": "", "mime": ""})

        serialized_msgs.append({
            "id": m.id,
            "conversation_id": m.conversation_id,
            "conv_link": cm.get("link") or "",
            "direction": m.direction,
            "msg_type": m.msg_type,
            "body": m.body or "",
            "timestamp": services.iso(m.timestamp),
            "status": m.status,
            "agent": cm.get("agent"),
            "is_conflict_conv": bool(cm.get("is_conflict_conv")),
            "media": chips,
        })

    # Collect recorded inline event markers (ownership transfers + viewing created/edited/cancelled)
    v_rows = Viewing.query.filter_by(client_id=client.id).order_by(Viewing.created_at.asc(), Viewing.id.asc()).all()
    v_id_strs = [str(v.id) for v in v_rows]

    audit_conds = [
        (AuditLog.action == "client.transfer") & (AuditLog.target_type == "client") & (AuditLog.target_id == str(client.id)),
    ]
    if v_id_strs:
        audit_conds.append(
            AuditLog.action.in_(("viewing.create", "viewing.update", "viewing.cancel"))
            & (AuditLog.target_type == "viewing")
            & (AuditLog.target_id.in_(v_id_strs))
        )
    audit_rows = AuditLog.query.filter(or_(*audit_conds)).order_by(AuditLog.created_at.asc(), AuditLog.id.asc()).all()

    code_set = set()
    for al in audit_rows:
        if al.actor_code:
            code_set.add(al.actor_code)
        sm = al.summary or {}
        for k in ("from_agent", "to_agent", "assigned_agent"):
            if sm.get(k):
                code_set.add(str(sm[k]))
    for v in v_rows:
        if v.agent_id:
            agent_ids.add(v.agent_id)
    if agent_ids:
        for u in UserAccount.query.filter(UserAccount.id.in_(agent_ids)).all():
            agents_by_id[u.id] = u
    agents_by_code = {
        u.account_code: u for u in UserAccount.query.filter(UserAccount.account_code.in_(code_set or {"__none__"})).all()
    }

    def _fmt_agent_code(code: str | None) -> str:
        if not code:
            return "Unassigned"
        u = agents_by_code.get(code)
        return f"{u.display_name} ({u.account_code})" if u else str(code)

    all_markers = []
    audited_viewing_creates = set()
    for al in audit_rows:
        sm = al.summary or {}
        ts_dt = _as_utc(al.created_at)
        if not ts_dt:
            continue
        if al.action == "client.transfer":
            all_markers.append({
                "id": f"audit-{al.id}",
                "kind": "transfer",
                "timestamp": services.iso(ts_dt),
                "_ts": ts_dt,
                "from_agent": _fmt_agent_code(sm.get("from_agent")),
                "to_agent": _fmt_agent_code(sm.get("to_agent")),
                "actor": _fmt_agent_code(al.actor_code) if al.actor_code else "",
            })
        elif al.action in ("viewing.create", "viewing.update", "viewing.cancel"):
            vid = sm.get("viewing_id") or (int(al.target_id) if (al.target_id or "").isdigit() else None)
            if al.action == "viewing.create" and vid is not None:
                audited_viewing_creates.add(int(vid))
            all_markers.append({
                "id": f"audit-{al.id}",
                "kind": al.action.replace(".", "_"),
                "timestamp": services.iso(ts_dt),
                "_ts": ts_dt,
                "viewing_id": vid,
                "assigned_agent": _fmt_agent_code(sm.get("assigned_agent")) if sm.get("assigned_agent") else "",
                "scheduled_at": sm.get("scheduled_at") or "",
                "actor": _fmt_agent_code(al.actor_code) if al.actor_code else "",
            })

    # Include viewing creation markers from Viewing rows if no audit row existed (e.g. seeded/migrated)
    for v in v_rows:
        if v.id in audited_viewing_creates or not v.created_at:
            continue
        ts_dt = _as_utc(v.created_at)
        ag = agents_by_id.get(v.agent_id)
        all_markers.append({
            "id": f"viewing-create-{v.id}",
            "kind": "viewing_create",
            "timestamp": services.iso(ts_dt),
            "_ts": ts_dt,
            "viewing_id": v.id,
            "assigned_agent": f"{ag.display_name} ({ag.account_code})" if ag else "",
            "scheduled_at": services.iso(v.scheduled_at),
            "actor": "",
        })

    # Window markers to match this cursor page cleanly without duplicates across pages
    oldest_msg_ts = _as_utc(rows[0].timestamp) if rows else None
    page_markers = []
    for mk in all_markers:
        mts = mk["_ts"]
        if before_ts is not None and mts >= before_ts:
            continue
        if has_more and oldest_msg_ts is not None and mts < oldest_msg_ts:
            continue
        page_markers.append({k: val for k, val in mk.items() if k != "_ts"})

    page_markers.sort(key=lambda m: (m["timestamp"], m["id"]))
    chat_link, _ = _chat_link_for_viewer(viewer, client)
    has_phone = is_known_phone(client.phone)
    return {
        "client_id": client.id,
        "is_lid_scoped": bool(client.is_lid_scoped),
        "single_session_only": bool(client.is_lid_scoped or not has_phone),
        "chat_link": chat_link,
        "messages": serialized_msgs,
        "markers": page_markers,
        "has_more": has_more,
        "next_before": next_before,
    }


def update_client_notes(actor: UserAccount, client_id: int, notes: str, *, base_version=None) -> ClientContact:
    client = db.session.get(ClientContact, client_id)
    if not client:
        raise ApiError(404, "not_found", "Client not found.")
    if not _can_view_client(actor, client):
        raise ApiError(403, "forbidden", "You do not have permission to edit this client's notes.")
    if not isinstance(notes, str) or len(notes) > 5000:
        raise ApiError(400, "validation_failed", "Notes must be up to 5000 characters.", {"notes": "Use at most 5000 characters."})
    versioning.check_base_version(
        client,
        {"base_version": base_version} if base_version is not None else None,
        current_serializer=lambda: {
            "id": client.id,
            "notes": client.notes or "",
            "version": int(getattr(client, "version", 1) or 1),
            "updated_by": getattr(client, "updated_by", None),
        },
    )
    old_notes = client.notes or ""
    new_notes = notes.strip()
    client.notes = new_notes
    if new_notes != old_notes:
        versioning.bump_and_log("client", client, actor, {"notes": {"from": old_notes, "to": new_notes}}, entity_id=client.id)
    services.audit("client.notes_update", actor, "client", str(client.id), {"len": len(client.notes)})
    db.session.commit()
    return client


def serialize_conflict(cf: ClientConflict) -> dict:
    client = db.session.get(ClientContact, cf.client_id)
    owner_agent = db.session.get(UserAccount, client.primary_agent_id) if client and client.primary_agent_id else None
    contacting = db.session.get(UserAccount, cf.contacting_agent_id)
    return {
        "id": cf.id,
        "client_id": cf.client_id,
        "client_name": client.name if client else "",
        "client_phone": client.phone if client else "",
        "client_has_phone": is_known_phone(client.phone) if client else False,
        "client_display_phone": format_client_phone(client.phone) if client else "",
        "client_raw_id": extract_client_raw_id(client.phone) if client else "",
        "client_label": client.label if client else f"#{cf.client_id}",
        "owner_agent": (
            {"code": owner_agent.account_code, "name": owner_agent.display_name}
            if owner_agent
            else None
        ),
        "contacting_agent": (
            {"code": contacting.account_code, "name": contacting.display_name}
            if contacting
            else None
        ),
        "first_seen": services.iso(cf.first_seen),
        "last_seen": services.iso(cf.last_seen),
        "last_alerted_at": services.iso(cf.last_alerted_at),
        "count": int(cf.count or 0),
        "status": cf.status,
        "resolved_at": services.iso(cf.resolved_at),
        "resolved_by": cf.resolved_by_code,
    }


def list_conflicts(actor: UserAccount, args: dict) -> list[dict]:
    if not is_manager(actor):
        raise ApiError(403, "forbidden", "Only the owner or an authorized manager can view conflicts.")
    status = str(args.get("status") or "open").strip().lower()
    agent_code = str(args.get("agent") or "").strip()
    q = ClientConflict.query
    if status in ("open", "resolved"):
        q = q.filter(ClientConflict.status == status)
    if agent_code:
        ag = UserAccount.query.filter_by(account_code=agent_code).first()
        if not ag:
            return []
        owned_ids = db.session.query(ClientContact.id).filter(ClientContact.primary_agent_id == ag.id)
        q = q.filter(or_(ClientConflict.contacting_agent_id == ag.id, ClientConflict.client_id.in_(owned_ids)))
    rows = q.order_by(ClientConflict.last_seen.desc(), ClientConflict.id.desc()).limit(200).all()
    return [serialize_conflict(cf) for cf in rows]


# ================================ VIEWINGS (معاينات) ================================
def _parse_scheduled_at(raw_value: str | None) -> datetime:
    if not raw_value or not isinstance(raw_value, str):
        raise ApiError(400, "validation_failed", "Choose a viewing date and time.", {"scheduled_at": "This field is required."})
    s = raw_value.strip()
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ApiError(400, "validation_failed", "Use a valid date and time.", {"scheduled_at": "Invalid date/time format."}) from exc
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=CAIRO)
    return dt.astimezone(timezone.utc)


def _resolve_viewing_property(actor: UserAccount, target_agent: UserAccount, prop_code: str | None) -> CentralProperty | None:
    if not prop_code:
        return None
    code = str(prop_code).strip()
    if not code:
        return None
    p = CentralProperty.query.filter_by(code=code).first()
    if not p or p.status == "deleted" or not (pr.visible_to(actor, p) or is_manager(actor)):
        raise ApiError(
            400,
            "validation_failed",
            "Choose an existing property you can access.",
            {"property_code": "Choose a valid HQ property."},
        )
    return p


def _find_overlap_warning(agent_id: int, scheduled_at: datetime, *, exclude_viewing_id: int | None = None) -> dict | None:
    lo = scheduled_at - timedelta(minutes=VIEWING_OVERLAP_MINUTES)
    hi = scheduled_at + timedelta(minutes=VIEWING_OVERLAP_MINUTES)
    q = Viewing.query.filter(
        Viewing.agent_id == agent_id,
        Viewing.status == "scheduled",
        Viewing.scheduled_at >= lo,
        Viewing.scheduled_at <= hi,
    )
    if exclude_viewing_id is not None:
        q = q.filter(Viewing.id != exclude_viewing_id)
    conflict_v = q.order_by(Viewing.scheduled_at.asc()).first()
    if not conflict_v:
        return None
    other_client = db.session.get(ClientContact, conflict_v.client_id)
    cairo_time = _as_utc(conflict_v.scheduled_at).astimezone(CAIRO).strftime("%Y-%m-%d %H:%M")
    return {
        "viewing_id": conflict_v.id,
        "client_name": other_client.label if other_client else "",
        "scheduled_at": services.iso(conflict_v.scheduled_at),
        "message": f"Agent already has a viewing at {cairo_time} within 60 minutes.",
    }


def _viewing_awaiting_feedback(v: Viewing, now_utc: datetime | None = None) -> bool:
    now_dt = _as_utc(now_utc or utcnow())
    sched = _as_utc(v.scheduled_at)
    if v.status == "cancelled":
        return False
    if (v.feedback_text or "").strip():
        return False
    return bool(sched and sched <= now_dt)


def serialize_viewing(v: Viewing, viewer: UserAccount, *, now_utc: datetime | None = None) -> dict:
    now_dt = _as_utc(now_utc or utcnow())
    client = db.session.get(ClientContact, v.client_id)
    assigned_agent = db.session.get(UserAccount, v.agent_id)
    creator = db.session.get(UserAccount, v.created_by) if v.created_by else None
    owner_agent = db.session.get(UserAccount, client.primary_agent_id) if client and client.primary_agent_id else None
    prop = db.session.get(CentralProperty, v.property_id) if v.property_id else None

    is_mgr = is_manager(viewer)
    is_client_owner = bool(client and client.primary_agent_id == viewer.id)
    is_assigned = v.agent_id == viewer.id
    restricted = bool(not is_mgr and not is_client_owner and is_assigned)

    awaiting_fb = _viewing_awaiting_feedback(v, now_dt)
    cairo_dt = _as_utc(v.scheduled_at).astimezone(CAIRO) if v.scheduled_at else None

    can_edit_or_cancel = bool(
        v.status == "scheduled"
        and (is_mgr or (v.created_by == viewer.id and v.agent_id == viewer.id))
    )
    can_submit_feedback = bool(
        v.status == "scheduled" and (v.agent_id == viewer.id)
    )

    prop_obj = None
    if prop and prop.status != "deleted":
        prop_obj = {
            "id": prop.id,
            "code": prop.code,
            "title": prop.title,
            "city": prop.city or "",
            "href": f"#workspace/{prop.code}" if (is_mgr or pr.visible_to(viewer, prop)) else None,
        }

    if restricted:
        return {
            "id": v.id,
            "version": int(getattr(v, "version", 1) or 1),
            "restricted": True,
            "client_href": f"#clients/{v.client_id}",
            "client": {
                "name": (client.name or client.label) if client else "",
                "has_phone": is_known_phone(client.phone) if client else False,
                "display_phone": format_client_phone(client.phone) if client else "",
                "raw_id": extract_client_raw_id(client.phone) if client else "",
                "phone": client.phone if client else "",
            },
            "agent": (
                {"id": assigned_agent.id, "code": assigned_agent.account_code, "name": assigned_agent.display_name}
                if assigned_agent
                else None
            ),
            "property": prop_obj,
            "scheduled_at": services.iso(v.scheduled_at),
            "cairo_date": cairo_dt.date().isoformat() if cairo_dt else None,
            "cairo_time": cairo_dt.strftime("%H:%M") if cairo_dt else None,
            "status": v.status,
            "awaiting_feedback": awaiting_fb,
            "feedback_text": v.feedback_text or "",
            "feedback_at": services.iso(v.feedback_at),
            "outcome": v.outcome or {},
            "can_edit": False,
            "can_cancel": False,
            "can_submit_feedback": can_submit_feedback,
        }

    return {
        "id": v.id,
        "version": int(getattr(v, "version", 1) or 1),
        "updated_by": getattr(v, "updated_by", None),
        "restricted": False,
        "client_id": v.client_id,
        "client": {
            "id": client.id,
            "name": client.name or "",
            "label": client.label,
            "phone": client.phone,
            "has_phone": is_known_phone(client.phone),
            "display_phone": format_client_phone(client.phone),
            "raw_id": extract_client_raw_id(client.phone),
            "href": f"#clients/{client.id}",
        } if client else None,
        "client_owner_agent": (
            {"code": owner_agent.account_code, "name": owner_agent.display_name}
            if owner_agent
            else None
        ),
        "agent": (
            {"id": assigned_agent.id, "code": assigned_agent.account_code, "name": assigned_agent.display_name}
            if assigned_agent
            else None
        ),
        "created_by_code": creator.account_code if creator else None,
        "created_by_name": creator.display_name if creator else None,
        "property": prop_obj,
        "scheduled_at": services.iso(v.scheduled_at),
        "cairo_date": cairo_dt.date().isoformat() if cairo_dt else None,
        "cairo_time": cairo_dt.strftime("%H:%M") if cairo_dt else None,
        "status": v.status,
        "awaiting_feedback": awaiting_fb,
        "feedback_text": v.feedback_text or "",
        "feedback_at": services.iso(v.feedback_at),
        "notified_at": services.iso(v.notified_at),
        "outcome": v.outcome or {},
        "created_at": services.iso(v.created_at),
        "can_edit": can_edit_or_cancel,
        "can_cancel": can_edit_or_cancel,
        "can_submit_feedback": can_submit_feedback,
    }


def list_viewings_for_user(viewer: UserAccount, args: dict) -> list[dict]:
    agent_code = str(args.get("agent") or "").strip()
    client_id_raw = str(args.get("client_id") or "").strip()
    status = str(args.get("status") or "").strip().lower()
    date_from = str(args.get("date_from") or "").strip()
    date_to = str(args.get("date_to") or "").strip()

    q = Viewing.query
    if not is_manager(viewer):
        if agent_code and agent_code != viewer.account_code:
            raise ApiError(403, "forbidden", "You can only view your own viewings.")
        owned_cids = db.session.query(ClientContact.id).filter(ClientContact.primary_agent_id == viewer.id)
        q = q.filter(or_(Viewing.agent_id == viewer.id, Viewing.client_id.in_(owned_cids)))
    elif agent_code:
        ag = UserAccount.query.filter_by(account_code=agent_code).first()
        if not ag:
            return []
        q = q.filter(Viewing.agent_id == ag.id)

    if client_id_raw:
        if not client_id_raw.isdigit():
            raise ApiError(400, "validation_failed", "Invalid client_id.")
        cid = int(client_id_raw)
        client = db.session.get(ClientContact, cid)
        if not client:
            return []
        if not is_manager(viewer) and client.primary_agent_id != viewer.id:
            raise ApiError(403, "forbidden", "You do not have access to this client's viewings.")
        q = q.filter(Viewing.client_id == cid)

    if status in ("scheduled", "cancelled", "done"):
        q = q.filter(Viewing.status == status)
    elif status == "awaiting_feedback":
        q = q.filter(Viewing.status != "cancelled", Viewing.scheduled_at <= utcnow(), Viewing.feedback_text == "")

    if date_from:
        try:
            df = date.fromisoformat(date_from)
            q = q.filter(Viewing.scheduled_at >= datetime.combine(df, time.min, tzinfo=CAIRO).astimezone(timezone.utc))
        except ValueError:
            pass
    if date_to:
        try:
            dt = date.fromisoformat(date_to)
            q = q.filter(Viewing.scheduled_at < datetime.combine(dt + timedelta(days=1), time.min, tzinfo=CAIRO).astimezone(timezone.utc))
        except ValueError:
            pass

    now_dt = utcnow()
    rows = q.order_by(Viewing.scheduled_at.desc(), Viewing.id.desc()).limit(200).all()
    return [serialize_viewing(v, viewer, now_utc=now_dt) for v in rows]


def _notify_viewing_lifecycle(
    event_kind: str,
    actor: UserAccount,
    viewing: Viewing,
    client: ClientContact,
    assigned_agent: UserAccount,
) -> None:
    cairo_str = _as_utc(viewing.scheduled_at).astimezone(CAIRO).strftime("%Y-%m-%d %H:%M")
    owner_agent = db.session.get(UserAccount, client.primary_agent_id) if client.primary_agent_id else None
    verb = {"create": "scheduled", "update": "updated", "cancel": "cancelled"}[event_kind]
    is_cross_or_other = (
        (client.primary_agent_id != actor.id)
        or (assigned_agent.id != actor.id)
    )

    # 1. Immediately notify assigned agent when manager creates/edits/cancels for them
    if is_manager(actor) and assigned_agent.id != actor.id and assigned_agent.status == "active":
        emit(
            [assigned_agent],
            f"viewing.{event_kind}",
            f"{actor.display_name} {verb} a viewing for you with {client.label} on {cairo_str}.",
            link=f"#clients/{client.id}" if owner_agent and owner_agent.id == assigned_agent.id else "#clients",
            actor=actor,
        )

    # 2. When assigned agent differs from owning agent, also notify owning agent
    if (
        owner_agent
        and owner_agent.status == "active"
        and owner_agent.id != assigned_agent.id
        and owner_agent.id != actor.id
    ):
        emit(
            [owner_agent],
            f"viewing.client_{event_kind}",
            f"Viewing for your client {client.label} with {assigned_agent.display_name} ({cairo_str}) was {verb} by {actor.display_name}.",
            link=f"#clients/{client.id}",
            actor=actor,
        )

    # 3. Record audit + Owner notification if holder (not Owner) performed a management action
    owner_desc = (
        f"{actor.display_name} ({actor.account_code}) {verb} a viewing for client {client.label} "
        f"(assigned to {assigned_agent.display_name} {assigned_agent.account_code}) on {cairo_str}."
    )
    record_management_action(
        actor,
        f"viewing.{event_kind}",
        "viewing",
        str(viewing.id),
        {
            "viewing_id": viewing.id,
            "client_id": client.id,
            "client_name": client.label,
            "client_owner": owner_agent.account_code if owner_agent else None,
            "assigned_agent": assigned_agent.account_code,
            "scheduled_at": services.iso(viewing.scheduled_at),
            "status": viewing.status,
        },
        owner_notification_desc=owner_desc,
        link=f"#clients/{client.id}",
        notify_owner=is_cross_or_other,
    )


def create_viewing(actor: UserAccount, data: dict) -> dict:
    data = services._body(data)
    cid = data.get("client_id")
    if not isinstance(cid, int) and not (isinstance(cid, str) and str(cid).isdigit()):
        raise ApiError(400, "validation_failed", "Select a client.", {"client_id": "Choose a client."})
    client = db.session.get(ClientContact, int(cid))
    if not client:
        raise ApiError(404, "not_found", "Client not found.")

    mgr = is_manager(actor)
    requested_agent_code = str(data.get("agent") or "").strip()

    if not mgr:
        if client.primary_agent_id != actor.id:
            raise ApiError(403, "forbidden", "You can only schedule viewings for your own clients.")
        if requested_agent_code and requested_agent_code != actor.account_code:
            raise ApiError(403, "forbidden", "You can only assign viewings to yourself.")
        target_agent = actor
    else:
        if requested_agent_code:
            target_agent = UserAccount.query.filter(
                UserAccount.account_code == requested_agent_code,
                UserAccount.role.in_(("agent", "owner")),
                UserAccount.status == "active",
            ).first()
            if not target_agent:
                raise ApiError(400, "validation_failed", "Choose an active agent.", {"agent": "Choose an active agent."})
        elif client.primary_agent_id:
            target_agent = db.session.get(UserAccount, client.primary_agent_id) or actor
        else:
            target_agent = actor

    scheduled_at = _parse_scheduled_at(data.get("scheduled_at"))
    now_dt = utcnow()
    if scheduled_at <= now_dt:
        raise ApiError(400, "past_time", "Viewing time cannot be in the past.", {"scheduled_at": "Choose a future time."})

    prop = _resolve_viewing_property(actor, target_agent, data.get("property_code"))
    overlap = _find_overlap_warning(target_agent.id, scheduled_at)

    v = Viewing(
        client_id=client.id,
        agent_id=target_agent.id,
        created_by=actor.id,
        property_id=prop.id if prop else None,
        scheduled_at=scheduled_at,
        status="scheduled",
        outcome={},
    )
    db.session.add(v)
    db.session.flush()
    _notify_viewing_lifecycle("create", actor, v, client, target_agent)
    db.session.commit()
    return {"viewing": serialize_viewing(v, actor, now_utc=now_dt), "overlap_warning": overlap}


def update_viewing(actor: UserAccount, viewing_id: int, data: dict) -> dict:
    data = services._body(data)
    v = db.session.get(Viewing, viewing_id)
    if not v:
        raise ApiError(404, "not_found", "Viewing not found.")
    client = db.session.get(ClientContact, v.client_id)
    mgr = is_manager(actor)
    if not mgr:
        if v.created_by != actor.id or v.agent_id != actor.id or (client and client.primary_agent_id != actor.id):
            raise ApiError(403, "forbidden", "You can only edit viewings you created.")
    if v.status == "cancelled":
        raise ApiError(409, "viewing_cancelled", "Cancelled viewings cannot be edited.")
    versioning.check_base_version(v, data, current_serializer=lambda: serialize_viewing(v, actor))

    now_dt = utcnow()
    before_v = {"agent_id": v.agent_id, "scheduled_at": services.iso(v.scheduled_at), "property_id": v.property_id}
    target_agent = db.session.get(UserAccount, v.agent_id)
    if "agent" in data and data.get("agent"):
        new_code = str(data.get("agent")).strip()
        if not mgr and new_code != actor.account_code:
            raise ApiError(403, "forbidden", "You cannot reassign a viewing to another agent.")
        new_ag = UserAccount.query.filter(
            UserAccount.account_code == new_code,
            UserAccount.role.in_(("agent", "owner")),
            UserAccount.status == "active",
        ).first()
        if not new_ag:
            raise ApiError(400, "validation_failed", "Choose an active agent.", {"agent": "Choose an active agent."})
        target_agent = new_ag
        v.agent_id = new_ag.id

    if "scheduled_at" in data:
        new_sched = _parse_scheduled_at(data.get("scheduled_at"))
        if new_sched <= now_dt:
            raise ApiError(400, "past_time", "Viewing time cannot be in the past.", {"scheduled_at": "Choose a future time."})
        if new_sched != v.scheduled_at:
            v.notified_at = None
        v.scheduled_at = new_sched

    if "property_code" in data:
        prop = _resolve_viewing_property(actor, target_agent, data.get("property_code"))
        v.property_id = prop.id if prop else None

    overlap = _find_overlap_warning(v.agent_id, v.scheduled_at, exclude_viewing_id=v.id)
    after_v = {"agent_id": v.agent_id, "scheduled_at": services.iso(v.scheduled_at), "property_id": v.property_id}
    v_diff = {k: {"from": before_v[k], "to": after_v[k]} for k in before_v if before_v[k] != after_v[k]}
    if v_diff:
        versioning.bump_and_log("viewing", v, actor, v_diff, entity_id=v.id)
    db.session.flush()
    _notify_viewing_lifecycle("update", actor, v, client, target_agent)
    db.session.commit()
    return {"viewing": serialize_viewing(v, actor, now_utc=now_dt), "overlap_warning": overlap}


def cancel_viewing(actor: UserAccount, viewing_id: int) -> dict:
    v = db.session.get(Viewing, viewing_id)
    if not v:
        raise ApiError(404, "not_found", "Viewing not found.")
    client = db.session.get(ClientContact, v.client_id)
    mgr = is_manager(actor)
    if not mgr:
        if v.created_by != actor.id or v.agent_id != actor.id or (client and client.primary_agent_id != actor.id):
            raise ApiError(403, "forbidden", "You can only cancel viewings you created.")
    if v.status == "cancelled":
        return serialize_viewing(v, actor)
    v.status = "cancelled"
    target_agent = db.session.get(UserAccount, v.agent_id)
    db.session.flush()
    _notify_viewing_lifecycle("cancel", actor, v, client, target_agent)
    db.session.commit()
    return serialize_viewing(v, actor)


def save_viewing_outcome(actor: UserAccount, viewing_id: int, data: dict) -> dict:
    data = services._body(data)
    v = db.session.get(Viewing, viewing_id)
    if not v:
        raise ApiError(404, "not_found", "Viewing not found.")
    if v.agent_id != actor.id:
        raise ApiError(403, "forbidden", "Only the assigned agent can record feedback for this viewing.")
    if v.status == "cancelled":
        raise ApiError(409, "viewing_cancelled", "Cannot record outcome on a cancelled viewing.")

    action_key = str(data.get("action") or "feedback").strip()[:60]
    now_dt = utcnow()

    if action_key == "feedback" or ("feedback_text" in data and not data.get("action")):
        fb = data.get("feedback_text")
        if fb is None and isinstance(data.get("data"), dict):
            fb = data["data"].get("feedback_text")
        fb_str = str(fb or "").strip()
        if not fb_str or len(fb_str) > 5000:
            raise ApiError(
                400,
                "validation_failed",
                "Write post-viewing feedback (1-5000 characters).",
                {"feedback_text": "Feedback is required."},
            )
        v.feedback_text = fb_str
        v.feedback_at = now_dt
        if v.status == "scheduled":
            v.status = "done"
        outcome_map = dict(v.outcome or {})
        outcome_map["feedback"] = {"text": fb_str, "at": services.iso(now_dt)}
        v.outcome = outcome_map
    else:
        payload_data = data.get("data") if isinstance(data.get("data"), dict) else {
            k: val for k, val in data.items() if k != "action"
        }
        outcome_map = dict(v.outcome or {})
        outcome_map[action_key] = {**(payload_data if isinstance(payload_data, dict) else {"value": payload_data}), "at": services.iso(now_dt)}
        v.outcome = outcome_map

    services.audit(
        "viewing.outcome",
        actor,
        "viewing",
        str(v.id),
        {"action": action_key, "client_id": v.client_id},
    )
    if action_key == "feedback" or ("feedback_text" in data and not data.get("action")):
        client = db.session.get(ClientContact, v.client_id)
        client_label = client.label if client else f"Client #{v.client_id}"
        snippet = (v.feedback_text or "").strip()[:140]
        recipients = []
        seen_ids = set()
        owner = owner_account()
        if owner and owner.id != actor.id:
            recipients.append(owner)
            seen_ids.add(owner.id)
        for u in UserAccount.query.filter(UserAccount.status == "active").all():
            if u.id in seen_ids or u.id == actor.id:
                continue
            if perms.can(u, "viewings.notes_notify"):
                recipients.append(u)
                seen_ids.add(u.id)
        if recipients:
            emit(
                recipients,
                "viewing.notes_added",
                f"New viewing notes for {client_label} by {actor.display_name}: {snippet}",
                f"#clients/{v.client_id}",
            )
    db.session.commit()
    return serialize_viewing(v, actor, now_utc=now_dt)


def get_bubble_payload(user: UserAccount, now_utc: datetime | None = None) -> dict:
    """Lightweight payload for the persistent Viewing Bubble (single indexed query on viewings)."""
    now_dt = _as_utc(now_utc or utcnow())
    today_cairo = now_dt.astimezone(CAIRO).date()
    day_start_utc = datetime.combine(today_cairo, time.min, tzinfo=CAIRO).astimezone(timezone.utc)
    day_end_utc = datetime.combine(today_cairo + timedelta(days=1), time.min, tzinfo=CAIRO).astimezone(timezone.utc)

    rows = (
        Viewing.query.filter(
            Viewing.agent_id == user.id,
            Viewing.status == "scheduled",
            or_(
                (Viewing.scheduled_at >= day_start_utc) & (Viewing.scheduled_at < day_end_utc),
                (Viewing.scheduled_at <= now_dt) & (Viewing.feedback_text == ""),
            ),
        )
        .order_by(Viewing.scheduled_at.asc(), Viewing.id.asc())
        .limit(50)
        .all()
    )

    active_rows = []
    for v in rows:
        has_fb = bool((v.feedback_text or "").strip())
        sched = _as_utc(v.scheduled_at)
        awaiting = bool(sched <= now_dt and not has_fb)
        upcoming_today = bool(sched > now_dt and day_start_utc <= sched < day_end_utc)
        if awaiting or upcoming_today:
            active_rows.append(v)

    serialized = [serialize_viewing(v, user, now_utc=now_dt) for v in active_rows]
    awaiting_items = [s for s in serialized if s["awaiting_feedback"]]
    upcoming_items = [s for s in serialized if not s["awaiting_feedback"]]
    nearest = awaiting_items[0] if awaiting_items else (upcoming_items[0] if upcoming_items else None)
    return {
        "server_now": services.iso(now_dt),
        "cairo_today": today_cairo.isoformat(),
        "items": serialized,
        "nearest": nearest,
        "awaiting_feedback_count": len(awaiting_items),
        "upcoming_today_count": len(upcoming_items),
        "total_count": len(serialized),
    }


def process_morning_viewing_notifications(now_utc: datetime | None = None) -> int:
    """Send 08:00 Africa/Cairo daily reminder once per viewing for viewings created at or before 08:00 Cairo."""
    now_dt = _as_utc(now_utc or utcnow())
    local_now = now_dt.astimezone(CAIRO)
    today_cairo = local_now.date()
    eight_am_utc = datetime.combine(today_cairo, time(8, 0), tzinfo=CAIRO).astimezone(timezone.utc)
    if now_dt < eight_am_utc:
        return 0

    day_start_utc = datetime.combine(today_cairo, time.min, tzinfo=CAIRO).astimezone(timezone.utc)
    day_end_utc = datetime.combine(today_cairo + timedelta(days=1), time.min, tzinfo=CAIRO).astimezone(timezone.utc)

    due_rows = (
        Viewing.query.filter(
            Viewing.status == "scheduled",
            Viewing.notified_at.is_(None),
            Viewing.scheduled_at >= day_start_utc,
            Viewing.scheduled_at < day_end_utc,
            Viewing.created_at <= eight_am_utc,
        )
        .order_by(Viewing.scheduled_at.asc(), Viewing.id.asc())
        .with_for_update(skip_locked=True)
        .all()
    )

    sent_count = 0
    for v in due_rows:
        v.notified_at = now_dt
        ag = db.session.get(UserAccount, v.agent_id)
        client = db.session.get(ClientContact, v.client_id)
        if ag and ag.status == "active" and client:
            time_str = _as_utc(v.scheduled_at).astimezone(CAIRO).strftime("%H:%M")
            is_owner_view = (client.primary_agent_id == ag.id)
            emit(
                [ag],
                "viewing.morning_reminder",
                f"Viewing today at {time_str} with {client.label}.",
                link=f"#clients/{client.id}" if is_owner_view else "#clients",
            )
            sent_count += 1
    if due_rows:
        db.session.flush()
    return sent_count
