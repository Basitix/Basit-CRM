"""Fast webhook ingestion endpoint + race-safe PostgreSQL atomic upsert engine."""
import base64
import hashlib
import hmac
import logging
import mimetypes
import os
import time
from datetime import datetime
from typing import Any, Optional

from flask import Blueprint, current_app, jsonify, request
from sqlalchemy import and_, case, func, or_, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from config import get_redis, settings
from evolution_client import EvolutionAPIError, EvolutionClient
from instance_manager import publish_monitor_event
from message_parser import (
    extract_edited_text,
    normalize_ack,
    parse_baileys_message,
    parse_timestamp,
)
from models import AgentInstance, MirroredChat, MirroredMessage, SyncDiagnosticLog, db, utcnow
from recovery_manager import ConnectionRecoveryManager
from routing_store import (
    ROUTING_TTL_SECONDS,
    bind_customer_to_device,
    bind_stanza_to_device,
    fast_dumps,
    fast_loads,
)

logger = logging.getLogger(__name__)

webhook_bp = Blueprint("webhook_ingestor", __name__)


def _verify_webhook_secret() -> bool:
    expected = settings.webhook_shared_secret
    if not expected:
        return True
    provided = request.headers.get("x-webhook-secret") or request.headers.get("apikey") or ""
    return hmac.compare_digest(expected, provided)


def _normalize_event_name(raw_event: Optional[str], slug: Optional[str] = None) -> str:
    candidate = raw_event or slug or ""
    return candidate.strip().upper().replace(".", "_").replace("-", "_")


def _upsert_chat_atomic(
    instance_id: int,
    remote_jid: str,
    contact_name: Optional[str] = None,
    preview: Optional[str] = None,
    from_me: Optional[bool] = None,
    msg_ts: Optional[datetime] = None,
    unread_count: Optional[int] = None,
    allow_group_name_update: bool = False,
) -> int:
    """
    Atomically INSERT or UPDATE a MirroredChat row on uq_mirrored_chat_instance_jid.
    Eliminates SELECT-then-INSERT IntegrityError under concurrent webhook & gap-scanner workers.
    Returns chat.id.
    """
    now = utcnow()
    table = MirroredChat.__table__
    dialect = db.engine.dialect.name
    insert_fn = pg_insert if dialect == "postgresql" else sqlite_insert

    is_group = remote_jid.endswith("@g.us")
    effective_name = (
        contact_name
        if (contact_name and not from_me and (not is_group or allow_group_name_update))
        else None
    )
    safe_preview = preview[:300] if preview is not None else None
    values = {
        "instance_id": instance_id,
        "remote_jid": remote_jid,
        "contact_name": effective_name,
        "is_group": is_group,
        "unread_count": unread_count if unread_count is not None else 0,
        "last_message_at": msg_ts,
        "last_message_preview": safe_preview,
        "last_message_from_me": from_me,
        "created_at": now,
        "updated_at": now,
    }

    stmt = insert_fn(table).values(values)
    excl = stmt.excluded

    newer_ts_cond = and_(
        excl.last_message_at.isnot(None),
        or_(
            table.c.last_message_at.is_(None),
            excl.last_message_at >= table.c.last_message_at,
        ),
    )

    update_cols: dict[str, Any] = {
        "contact_name": case(
            (
                and_(
                    excl.contact_name.isnot(None),
                    excl.contact_name != "",
                    ~func.coalesce(excl.last_message_from_me, False),
                ),
                excl.contact_name,
            ),
            else_=table.c.contact_name,
        ),
        "last_message_at": case(
            (newer_ts_cond, excl.last_message_at),
            else_=table.c.last_message_at,
        ),
        "last_message_preview": case(
            (and_(newer_ts_cond, excl.last_message_preview.isnot(None)), excl.last_message_preview),
            else_=table.c.last_message_preview,
        ),
        "last_message_from_me": case(
            (and_(newer_ts_cond, excl.last_message_from_me.isnot(None)), excl.last_message_from_me),
            else_=table.c.last_message_from_me,
        ),
        "updated_at": now,
    }
    if unread_count is not None:
        update_cols["unread_count"] = excl.unread_count

    upsert_stmt = (
        stmt.on_conflict_do_update(
            index_elements=["instance_id", "remote_jid"],
            set_=update_cols,
        )
        .returning(table.c.id)
    )
    return int(db.session.execute(upsert_stmt).scalar_one())


def _refresh_chat_preview_for_messages(msg_ids: list[int]) -> None:
    """Keep MirroredChat.last_message_preview synchronized when the latest message is edited or revoked."""
    if not msg_ids:
        return
    affected_chat_ids = {
        r[0]
        for r in db.session.query(MirroredMessage.chat_id)
        .filter(MirroredMessage.id.in_(msg_ids))
        .all()
        if r[0] is not None
    }
    for chat_id in affected_chat_ids:
        latest = (
            MirroredMessage.query.filter(
                MirroredMessage.chat_id == chat_id,
                MirroredMessage.message_type != "reaction",
            )
            .order_by(MirroredMessage.message_timestamp.desc(), MirroredMessage.id.desc())
            .first()
        )
        if latest is not None:
            if latest.is_deleted_on_phone:
                new_preview = f"[Deleted on phone] {latest.body or ''}".strip()[:300]
            else:
                new_preview = (latest.body or "")[:300]
            db.session.execute(
                update(MirroredChat)
                .where(MirroredChat.id == chat_id)
                .values(last_message_preview=new_preview, updated_at=utcnow())
            )


def _advance_instance_last_message_at(instance_id: int, max_ts: Optional[datetime]) -> None:
    if max_ts is None:
        return
    table = AgentInstance.__table__
    db.session.execute(
        update(table)
        .where(
            table.c.id == instance_id,
            or_(table.c.last_message_at.is_(None), table.c.last_message_at < max_ts),
        )
        .values(last_message_at=max_ts, updated_at=utcnow())
    )


def _bulk_insert_messages_atomic(rows: list[dict[str, Any]]) -> set[str]:
    """
    Atomically insert MirroredMessage rows using ON CONFLICT DO NOTHING
    on uq_mirrored_msg_instance_wa_id (instance_id, wa_message_id).
    Returns the set of newly inserted wa_message_ids.
    """
    if not rows:
        return set()

    dialect = db.engine.dialect.name
    table = MirroredMessage.__table__

    if dialect == "postgresql":
        stmt = (
            pg_insert(table)
            .values(rows)
            .on_conflict_do_nothing(index_elements=["instance_id", "wa_message_id"])
            .returning(table.c.wa_message_id)
        )
        res = db.session.execute(stmt)
        return {r[0] for r in res.fetchall()}

    if dialect == "sqlite":
        inst_id = rows[0]["instance_id"]
        candidate_ids = [r["wa_message_id"] for r in rows]
        existing = {
            r[0]
            for r in db.session.query(MirroredMessage.wa_message_id)
            .filter(
                MirroredMessage.instance_id == inst_id,
                MirroredMessage.wa_message_id.in_(candidate_ids),
            )
            .all()
        }
        stmt = sqlite_insert(table).values(rows).on_conflict_do_nothing(index_elements=["instance_id", "wa_message_id"])
        db.session.execute(stmt)
        return set(candidate_ids) - existing

    raise RuntimeError(f"Unsupported SQL dialect for atomic upsert: {dialect}")


def _atomic_upgrade_ack(instance_id: int, wa_message_id: str, new_status: str, new_code: int) -> Optional[int]:
    """
    Race-safe monotonic ACK progression: only upgrades when ack_code < new_code
    (or allows ERROR=0 when still PENDING=1) and never modifies deleted rows.
    """
    table = MirroredMessage.__table__
    cond = (
        or_(table.c.ack_code.is_(None), table.c.ack_code <= 1)
        if new_code == 0
        else or_(table.c.ack_code.is_(None), table.c.ack_code < new_code)
    )
    stmt = (
        update(table)
        .where(
            table.c.instance_id == instance_id,
            table.c.wa_message_id == wa_message_id,
            cond,
        )
        .values(ack_status=new_status, ack_code=new_code)
        .returning(table.c.id)
    )
    return db.session.execute(stmt).scalar_one_or_none()


def _atomic_mark_deleted_on_phone(instance_id: int, wa_message_id: str, deleted_at: datetime) -> Optional[int]:
    """
    Race-safe audit soft-delete: marks is_deleted_on_phone = True without deleting the row.
    """
    table = MirroredMessage.__table__
    stmt = (
        update(table)
        .where(
            table.c.instance_id == instance_id,
            table.c.wa_message_id == wa_message_id,
            table.c.is_deleted_on_phone.is_(False),
        )
        .values(is_deleted_on_phone=True, deleted_at=deleted_at)
        .returning(table.c.id)
    )
    return db.session.execute(stmt).scalar_one_or_none()


def _atomic_apply_edit(instance_id: int, wa_message_id: str, new_body: str, edited_at: datetime) -> Optional[int]:
    """
    Race-safe edit audit trail update:
    - Never overwrites messages already marked is_deleted_on_phone = True.
    - In PostgreSQL, atomically appends {previous_body, new_body, edited_at} via jsonb || operator.
    - Keeps SQLite fallback strictly for unit testing.
    """
    dialect = db.engine.dialect.name
    if dialect == "postgresql":
        row_id = db.session.execute(
            text(
                """
                UPDATE mirrored_messages
                SET edit_history = COALESCE(edit_history, '[]'::jsonb) || jsonb_build_array(
                        jsonb_build_object(
                            'previous_body', body,
                            'new_body', :new_body,
                            'edited_at', :edited_at
                        )
                    ),
                    body = :new_body
                WHERE instance_id = :instance_id
                  AND wa_message_id = :wa_message_id
                  AND is_deleted_on_phone = FALSE
                  AND body IS DISTINCT FROM :new_body
                RETURNING id
                """
            ),
            {
                "instance_id": instance_id,
                "wa_message_id": wa_message_id,
                "new_body": new_body,
                "edited_at": edited_at.isoformat(),
            },
        ).scalar_one_or_none()
        return row_id

    if dialect == "sqlite":
        msg = MirroredMessage.query.filter_by(instance_id=instance_id, wa_message_id=wa_message_id).first()
        if msg and not msg.is_deleted_on_phone and msg.body != new_body:
            hist = list(msg.edit_history or [])
            hist.append(
                {
                    "previous_body": msg.body,
                    "new_body": new_body,
                    "edited_at": edited_at.isoformat(),
                }
            )
            msg.edit_history = hist
            msg.body = new_body
            db.session.flush()
            return msg.id
        return None

    raise RuntimeError(f"Unsupported SQL dialect for atomic edit: {dialect}")


def ingest_message_records(
    instance: AgentInstance,
    records: list[dict[str, Any]],
    sync_source: str = "LIVE_WEBHOOK",
    celery_sender: Any = None,
) -> dict[str, Any]:
    """
    Idempotently parse and persist a batch of Baileys message records using atomic PostgreSQL upserts.
    Handles protocol revokes/edits, bidirectional (fromMe True/False), and media queuing.
    """
    now = utcnow()
    rows_to_insert: list[dict[str, Any]] = []
    media_jobs: list[tuple[str, dict[str, Any]]] = []
    chat_aggregates: dict[str, dict[str, Any]] = {}
    revokes_applied = 0
    edits_applied = 0
    updated_msg_ids: list[int] = []
    max_msg_ts: Optional[datetime] = None

    parsed_items: list[tuple[dict[str, Any], dict[str, Any]]] = []
    for record in records:
        parsed = parse_baileys_message(record)
        remote_jid = parsed["remote_jid"]
        wa_id = parsed["wa_message_id"]
        if not remote_jid or not wa_id or remote_jid == "status@broadcast":
            continue

        proto = parsed.get("protocol_action")
        if proto and proto.get("action") == "IGNORE":
            continue

        if proto and proto.get("action") == "REVOKE":
            target_id = proto.get("target_wa_message_id")
            if target_id:
                updated_id = _atomic_mark_deleted_on_phone(instance.id, target_id, now)
                if updated_id:
                    revokes_applied += 1
                    updated_msg_ids.append(updated_id)
            continue

        if proto and proto.get("action") == "EDIT":
            target_id = proto.get("target_wa_message_id")
            new_body = proto.get("new_body")
            if target_id and new_body is not None:
                updated_id = _atomic_apply_edit(instance.id, target_id, new_body, now)
                if updated_id:
                    edits_applied += 1
                    updated_msg_ids.append(updated_id)
            continue

        # Skip empty non-content protocol/key-distribution packets so they never pollute chats
        if parsed["message_type"] == "unknown" and not parsed.get("body") and not parsed.get("has_media"):
            continue

        parsed_items.append((parsed, record))
        ts = parsed["message_timestamp"]
        is_reaction = parsed["message_type"] == "reaction"
        if not is_reaction and (max_msg_ts is None or ts > max_msg_ts):
            max_msg_ts = ts

        is_group = remote_jid.endswith("@g.us")
        candidate_name = parsed.get("push_name") if (not parsed["from_me"] and not is_group) else None

        agg = chat_aggregates.get(remote_jid)
        if agg is None:
            chat_aggregates[remote_jid] = {
                "contact_name": candidate_name,
                "preview": None if is_reaction else parsed.get("body"),
                "from_me": None if is_reaction else parsed["from_me"],
                "msg_ts": None if is_reaction else ts,
            }
        elif not is_reaction and (agg["msg_ts"] is None or ts >= agg["msg_ts"]):
            chat_aggregates[remote_jid] = {
                "contact_name": candidate_name or agg.get("contact_name"),
                "preview": parsed.get("body"),
                "from_me": parsed["from_me"],
                "msg_ts": ts,
            }
        elif candidate_name and not agg.get("contact_name"):
            agg["contact_name"] = candidate_name

    # Atomically upsert all affected chats first
    chat_id_map: dict[str, int] = {}
    for remote_jid, agg in chat_aggregates.items():
        chat_id_map[remote_jid] = _upsert_chat_atomic(
            instance_id=instance.id,
            remote_jid=remote_jid,
            contact_name=agg["contact_name"],
            preview=agg["preview"],
            from_me=agg["from_me"],
            msg_ts=agg["msg_ts"],
        )

    for parsed, record in parsed_items:
        remote_jid = parsed["remote_jid"]
        wa_id = parsed["wa_message_id"]
        # Stateless Redis routing with 24h TTL (SETEX 86400) — zero Python global routing dicts
        bind_stanza_to_device(wa_id, instance.instance_name, ttl_seconds=ROUTING_TTL_SECONDS)
        if not remote_jid.endswith("@g.us"):
            bind_customer_to_device(remote_jid, instance.instance_name, ttl_seconds=ROUTING_TTL_SECONDS)

        compact_payload = {
            "key": parsed["key"],
            "messageTimestamp": record.get("messageTimestamp"),
            "pushName": record.get("pushName"),
        }
        rows_to_insert.append({
            "instance_id": instance.id,
            "chat_id": chat_id_map[remote_jid],
            "remote_jid": remote_jid,
            "wa_message_id": wa_id,
            "from_me": parsed["from_me"],
            "sender_role": parsed["sender_role"],
            "participant_jid": parsed.get("participant_jid"),
            "message_type": parsed["message_type"],
            "body": parsed.get("body"),
            "caption": parsed.get("caption"),
            "media_url": parsed.get("media_url"),
            "media_mime_type": parsed.get("media_mime_type"),
            "media_status": "PENDING" if parsed.get("has_media") else "NONE",
            "quoted_wa_message_id": parsed.get("quoted_wa_message_id"),
            "quoted_preview": parsed.get("quoted_preview"),
            "ack_status": parsed["ack_status"],
            "ack_code": parsed["ack_code"],
            "sync_source": sync_source,
            "is_deleted_on_phone": False,
            "edit_history": [],
            "raw_payload": compact_payload,
            "message_timestamp": parsed["message_timestamp"],
            "captured_at": now,
        })
        if parsed.get("has_media"):
            media_jobs.append((wa_id, parsed["key"]))

    # Deduplicate rows within the same batch by wa_message_id
    deduped_map: dict[str, dict[str, Any]] = {}
    for row in rows_to_insert:
        deduped_map[row["wa_message_id"]] = row
    deduped_rows = list(deduped_map.values())

    inserted_ids: set[str] = set()
    for i in range(0, len(deduped_rows), 500):
        chunk = deduped_rows[i : i + 500]
        inserted_ids.update(_bulk_insert_messages_atomic(chunk))

    # Maintain unread_count on live webhook events without touching phone read state
    if sync_source == "LIVE_WEBHOOK" and inserted_ids:
        inbound_counts: dict[int, int] = {}
        outbound_chats: set[int] = set()
        for row in deduped_rows:
            if row["wa_message_id"] not in inserted_ids or row["message_type"] == "reaction":
                continue
            cid = row["chat_id"]
            if row["from_me"]:
                outbound_chats.add(cid)
                inbound_counts.pop(cid, None)
            elif cid not in outbound_chats:
                inbound_counts[cid] = inbound_counts.get(cid, 0) + 1

        for cid in outbound_chats:
            db.session.execute(
                update(MirroredChat).where(MirroredChat.id == cid).values(unread_count=0, updated_at=now)
            )
        for cid, inc in inbound_counts.items():
            db.session.execute(
                update(MirroredChat)
                .where(MirroredChat.id == cid)
                .values(unread_count=func.coalesce(MirroredChat.unread_count, 0) + inc, updated_at=now)
            )

    if updated_msg_ids:
        _refresh_chat_preview_for_messages(updated_msg_ids)

    _advance_instance_last_message_at(instance.id, max_msg_ts)
    db.session.commit()

    # Publish message updates (edits/revokes) and new real-time/recovered messages
    if updated_msg_ids:
        for m in MirroredMessage.query.filter(MirroredMessage.id.in_(updated_msg_ids)).all():
            publish_monitor_event("message_updated", m.to_dict())

    if inserted_ids and sync_source in ("LIVE_WEBHOOK", "ACTIVE_SCANNER_BACKFILL"):
        new_msgs = MirroredMessage.query.filter(
            MirroredMessage.instance_id == instance.id,
            MirroredMessage.wa_message_id.in_(list(inserted_ids)),
        ).all()
        for msg in new_msgs:
            publish_monitor_event("new_message", msg.to_dict())

    # On-Demand Media Proxy: never download or buffer media bytes into RAM during webhook ingestion
    # when on_demand_media_only is enabled; media is fetched only when requested by the device.
    if celery_sender is not None and not settings.on_demand_media_only:
        for wa_id, msg_key in media_jobs:
            if wa_id in inserted_ids:
                celery_sender.send_task(
                    "tasks.persist_media_task",
                    args=[instance.id, wa_id, msg_key],
                    queue="media_queue",
                )

    return {
        "inserted_count": len(inserted_ids),
        "inserted_ids": list(inserted_ids),
        "revokes_applied": revokes_applied,
        "edits_applied": edits_applied,
    }


def process_webhook_payload(payload: dict[str, Any], event_slug: Optional[str] = None, celery_sender: Any = None) -> dict[str, Any]:
    """Process any Evolution API v2 webhook event inside Celery or synchronously in tests."""
    started = time.perf_counter()
    event_name = _normalize_event_name(payload.get("event"), event_slug)
    instance_name = payload.get("instance") or (payload.get("data") or {}).get("instance")
    data = payload.get("data")

    if not instance_name:
        return {"ignored": "missing_instance"}

    instance = AgentInstance.query.filter_by(instance_name=instance_name).first()
    if instance is None:
        return {"ignored": f"unknown_instance:{instance_name}"}

    result: dict[str, Any] = {"event": event_name, "instance": instance_name}

    if event_name == "QRCODE_UPDATED":
        qr_obj = (data or {}).get("qrcode") if isinstance(data, dict) else {}
        if not isinstance(qr_obj, dict) or not qr_obj:
            qr_obj = data if isinstance(data, dict) else {}
        base64_qr = qr_obj.get("base64") or qr_obj.get("code")
        pairing_code = qr_obj.get("pairingCode")
        if base64_qr or pairing_code:
            instance.qr_code_base64 = base64_qr
            instance.pairing_code = pairing_code
            instance.qr_updated_at = utcnow()
            instance.socket_status = "QR_REQUIRED"
            db.session.commit()
            publish_monitor_event("qr_updated", instance.to_dict(include_qr=True))
        result["qr_updated"] = True

    elif event_name == "CONNECTION_UPDATE":
        recovery = ConnectionRecoveryManager()
        result["recovery"] = recovery.handle_connection_update(
            instance=instance,
            data=data if isinstance(data, dict) else {},
            celery_sender=celery_sender,
        )
        if result["recovery"].get("status") == "OPEN":
            from config import touch_instance_activity
            touch_instance_activity(instance.id)

    elif event_name in ("MESSAGES_UPSERT", "SEND_MESSAGE"):
        from config import touch_instance_activity
        touch_instance_activity(instance.id)
        records = data if isinstance(data, list) else [data] if isinstance(data, dict) else []
        result["upsert"] = ingest_message_records(
            instance=instance,
            records=records,
            sync_source="LIVE_WEBHOOK",
            celery_sender=celery_sender,
        )

    elif event_name == "MESSAGES_SET":
        from config import touch_instance_activity
        touch_instance_activity(instance.id)
        records = data if isinstance(data, list) else (data or {}).get("messages", []) if isinstance(data, dict) else []
        result["history_sync"] = ingest_message_records(
            instance=instance,
            records=records,
            sync_source="HISTORY_SYNC",
            celery_sender=celery_sender,
        )

    elif event_name == "MESSAGES_UPDATE":
        updates = data if isinstance(data, list) else [data] if isinstance(data, dict) else []
        updated_ids: list[int] = []
        now = utcnow()
        for upd in updates:
            key = upd.get("key") or {}
            wa_id = key.get("id") or upd.get("keyId") or upd.get("id")
            if not wa_id:
                continue

            upd_body = upd.get("update") or upd
            if isinstance(upd_body, dict) and upd_body.get("status") is not None:
                new_status, new_code = normalize_ack(upd_body.get("status"))
                row_id = _atomic_upgrade_ack(instance.id, wa_id, new_status, new_code)
                if row_id:
                    updated_ids.append(row_id)

            edited_msg = (upd_body or {}).get("message") if isinstance(upd_body, dict) else None
            if isinstance(edited_msg, dict):
                new_text = extract_edited_text(edited_msg)
                if new_text:
                    row_id = _atomic_apply_edit(instance.id, wa_id, new_text, now)
                    if row_id:
                        updated_ids.append(row_id)

        if updated_ids:
            _refresh_chat_preview_for_messages(updated_ids)
        db.session.commit()
        if updated_ids:
            for msg in MirroredMessage.query.filter(MirroredMessage.id.in_(set(updated_ids))).all():
                publish_monitor_event("message_updated", msg.to_dict())
        result["ack_updates"] = len(updated_ids)

    elif event_name == "MESSAGES_DELETE":
        # Audit preservation: atomically mark deleted on phone, NEVER drop the row from PostgreSQL.
        deletes = data if isinstance(data, list) else [data] if isinstance(data, dict) else []
        deleted_ids: list[int] = []
        now = utcnow()
        for item in deletes:
            key = item.get("key") if isinstance(item, dict) else {}
            wa_id = (key or {}).get("id") or (item.get("id") if isinstance(item, dict) else None)
            if not wa_id:
                continue
            row_id = _atomic_mark_deleted_on_phone(instance.id, wa_id, now)
            if row_id:
                deleted_ids.append(row_id)

        if deleted_ids:
            _refresh_chat_preview_for_messages(deleted_ids)
        db.session.commit()
        if deleted_ids:
            for msg in MirroredMessage.query.filter(MirroredMessage.id.in_(deleted_ids)).all():
                publish_monitor_event("message_updated", msg.to_dict())
        result["soft_deleted"] = len(deleted_ids)

    elif event_name in ("CHATS_SET", "CHATS_UPSERT", "CHATS_UPDATE"):
        chats = data if isinstance(data, list) else [data] if isinstance(data, dict) else []
        synced = 0
        for ch in chats:
            jid = ch.get("remoteJid") or ch.get("id")
            if not jid or jid == "status@broadcast":
                continue
            _upsert_chat_atomic(
                instance_id=instance.id,
                remote_jid=jid,
                contact_name=ch.get("name") or ch.get("subject") or ch.get("pushName"),
                msg_ts=parse_timestamp(ch.get("conversationTimestamp")) if ch.get("conversationTimestamp") else None,
                unread_count=int(ch["unreadCount"]) if ch.get("unreadCount") is not None else None,
                allow_group_name_update=True,
            )
            synced += 1
        db.session.commit()
        result["chats_synced"] = synced

    elif event_name in ("CONTACTS_SET", "CONTACTS_UPSERT"):
        contacts = data if isinstance(data, list) else [data] if isinstance(data, dict) else []
        synced = 0
        now = utcnow()
        for contact in contacts:
            jid = contact.get("remoteJid") or contact.get("id")
            name = contact.get("pushName") or contact.get("verifiedName") or contact.get("name")
            if jid and name:
                res = db.session.execute(
                    update(MirroredChat)
                    .where(MirroredChat.instance_id == instance.id, MirroredChat.remote_jid == jid)
                    .values(contact_name=name, updated_at=now)
                )
                synced += res.rowcount or 0
        db.session.commit()
        result["contacts_synced"] = synced

    latency_ms = int((time.perf_counter() - started) * 1000)
    result["latency_ms"] = latency_ms
    return result


def persist_media_for_message(instance_id: int, wa_message_id: str, msg_key: dict[str, Any]) -> dict[str, Any]:
    """Download media via Evolution /chat/getBase64FromMediaMessage before WhatsApp CDN link expires."""
    instance = db.session.get(AgentInstance, instance_id)
    msg = MirroredMessage.query.filter_by(instance_id=instance_id, wa_message_id=wa_message_id).first()
    if not instance or not msg:
        return {"skipped": "not_found"}

    client = EvolutionClient()
    try:
        resp = client.get_base64_from_media_message(instance.instance_name, msg_key)
        b64_data = resp.get("base64")
        mime_type = resp.get("mimetype") or msg.media_mime_type or "application/octet-stream"
        if not b64_data:
            msg.media_status = "FAILED"
            db.session.commit()
            return {"status": "empty_base64"}

        if "," in b64_data and b64_data.startswith("data:"):
            b64_data = b64_data.split(",", 1)[1]

        raw_bytes = base64.b64decode(b64_data)
        ext = mimetypes.guess_extension(mime_type.split(";")[0].strip()) or ".bin"
        storage_root = (
            current_app.config.get("MEDIA_STORAGE_DIR") if current_app else None
        ) or settings.media_storage_dir
        inst_dir = os.path.join(storage_root, instance.instance_name)
        os.makedirs(inst_dir, exist_ok=True)
        safe_id = hashlib.sha256(wa_message_id.encode()).hexdigest()[:24]
        file_path = os.path.join(inst_dir, f"{safe_id}{ext}")
        with open(file_path, "wb") as fh:
            fh.write(raw_bytes)

        db.session.execute(
            update(MirroredMessage)
            .where(MirroredMessage.id == msg.id)
            .values(media_local_path=file_path, media_mime_type=mime_type, media_status="PERSISTED")
        )
        db.session.commit()
        db.session.refresh(msg)
        publish_monitor_event("message_updated", msg.to_dict())
        return {"status": "persisted", "path": file_path, "bytes": len(raw_bytes)}
    except (EvolutionAPIError, Exception) as exc:
        db.session.execute(
            update(MirroredMessage)
            .where(MirroredMessage.id == msg.id)
            .values(media_status="FAILED")
        )
        db.session.add(
            SyncDiagnosticLog(
                instance_id=instance_id,
                event_type="MEDIA_PERSIST_FAILED",
                source="WEBHOOK",
                severity="WARN",
                message=f"Failed to persist media for {wa_message_id}: {exc}",
            )
        )
        db.session.commit()
        return {"status": "failed", "error": str(exc)}


@webhook_bp.route("/api/webhooks/evolution", methods=["POST"])
@webhook_bp.route("/api/webhooks/evolution/<event_slug>", methods=["POST"])
def receive_evolution_webhook(event_slug: Optional[str] = None):
    """
    Zero-bloat webhook receiver using orjson: parses raw bytes without string allocation churn,
    persists metadata directly in single-process Waitress mode (or enqueues to Celery if configured),
    and never downloads media during webhook ingestion.
    """
    t0 = time.perf_counter()
    if not _verify_webhook_secret():
        return jsonify({"error": "invalid_webhook_secret"}), 401

    raw_bytes = request.get_data(cache=False)
    try:
        payload = fast_loads(raw_bytes) if raw_bytes else {}
    except Exception:
        payload = {}
    if not isinstance(payload, dict):
        payload = {}

    event_name = _normalize_event_name(payload.get("event"), event_slug)
    instance_name = payload.get("instance") or ""

    enqueue_ms = int((time.perf_counter() - t0) * 1000)
    publish_monitor_event(
        "raw_webhook",
        {
            "event": event_name,
            "instance": instance_name,
            "enqueue_latency_ms": enqueue_ms,
        },
    )

    if settings.inline_webhook_processing:
        try:
            process_webhook_payload(payload, event_slug=event_slug, celery_sender=None)
            return jsonify({"received": True, "event": event_name, "enqueue_ms": enqueue_ms, "mode": "inline"}), 200
        except Exception as exc:
            db.session.rollback()
            logger.error("Inline webhook processing failed, buffering in Redis fallback: %s", exc)

    try:
        from celery_app import celery

        target_queue = (
            "history_sync_queue"
            if event_name in ("MESSAGES_SET", "CHATS_SET", "CONTACTS_SET")
            else "webhooks_queue"
        )
        celery.send_task(
            "tasks.process_webhook_task",
            args=[payload, event_slug],
            queue=target_queue,
        )
    except Exception as exc:
        logger.error("Celery enqueue failed, buffering webhook in Redis fallback list: %s", exc)
        try:
            get_redis().rpush("wa_mirror:webhook_fallback", fast_dumps({"payload": payload, "slug": event_slug}))
        except Exception:
            return jsonify({"error": "queue_unavailable"}), 503

    return jsonify({"received": True, "event": event_name, "enqueue_ms": enqueue_ms}), 200
