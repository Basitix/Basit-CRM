"""Layer 2 & 3 Active Gap Scanner, On-Demand Deep History Pull, and Verified 14-Day DB Cleanup."""
import logging
import time
from datetime import timedelta
from typing import Any, Optional

from sqlalchemy import bindparam, create_engine, text, update

from config import settings
from evolution_client import EvolutionAPIError, EvolutionClient
from instance_manager import publish_monitor_event
from message_parser import parse_timestamp
from models import AgentInstance, MirroredChat, MirroredMessage, SyncDiagnosticLog, db, ensure_utc, utcnow
from webhook_ingestor import _upsert_chat_atomic, ingest_message_records

logger = logging.getLogger(__name__)


def _extract_chat_jid(chat_obj: dict[str, Any]) -> str:
    return (
        chat_obj.get("remoteJid")
        or chat_obj.get("id")
        or (chat_obj.get("lastMessage") or {}).get("key", {}).get("remoteJid")
        or ""
    )


def _extract_chat_activity_ts(chat_obj: dict[str, Any]):
    raw_ts = (
        chat_obj.get("conversationTimestamp")
        or (chat_obj.get("lastMessage") or {}).get("messageTimestamp")
        or chat_obj.get("updatedAt")
    )
    return parse_timestamp(raw_ts) if raw_ts else None


def scan_instance_gaps(
    instance_id: int,
    trigger: str = "SCHEDULED_POLL",
    top_chats_limit: Optional[int] = None,
    messages_per_chat: Optional[int] = None,
    client: Optional[EvolutionClient] = None,
    celery_sender: Any = None,
) -> dict[str, Any]:
    """
    Active 60-second reconciler for one connected agent line:
    1) Fetch /chat/findChats/{instance}
    2) Identify chats with newer activity than PostgreSQL + top 25 active chats
    3) Fetch /chat/findMessages/{instance} preserving full @s.whatsapp.net / @g.us remoteJid
    4) Upsert any missing messages with sync_source='ACTIVE_SCANNER_BACKFILL'
    """
    started = time.perf_counter()
    instance = db.session.get(AgentInstance, instance_id)
    if not instance:
        return {"error": "instance_not_found"}

    evo = client or EvolutionClient()
    top_n = top_chats_limit or settings.gap_scan_top_chats
    page_size = messages_per_chat or settings.gap_scan_messages_per_chat

    try:
        remote_chats = evo.find_chats(instance.instance_name)
    except EvolutionAPIError as exc:
        db.session.add(
            SyncDiagnosticLog(
                instance_id=instance.id,
                event_type="GAP_SCAN_CHATS_FAILED",
                source="GAP_SCANNER",
                severity="ERROR",
                status_code=exc.status_code,
                message=f"[{trigger}] /chat/findChats failed: {exc.message}",
            )
        )
        db.session.commit()
        return {"instance": instance.instance_name, "error": exc.message}

    # Build lookup of known chat timestamps in PostgreSQL
    known_chats: dict[str, MirroredChat] = {
        c.remote_jid: c for c in MirroredChat.query.filter_by(instance_id=instance.id).all()
    }

    enriched: list[tuple[str, Any, dict[str, Any]]] = []
    for ch in remote_chats:
        jid = _extract_chat_jid(ch)
        if not jid or jid == "status@broadcast" or "@" not in jid:
            continue
        activity_ts = _extract_chat_activity_ts(ch)
        enriched.append((jid, activity_ts, ch))

    # Sort newest activity first
    enriched.sort(key=lambda item: item[1].timestamp() if item[1] else 0.0, reverse=True)

    # Select any chat with newer activity than DB + top N active chats
    target_jids: list[str] = []
    seen_jids: set[str] = set()

    for idx, (jid, activity_ts, ch) in enumerate(enriched):
        local_chat = known_chats.get(jid)
        has_newer_activity = (
            local_chat is None
            or local_chat.last_message_at is None
            or (activity_ts is not None and ensure_utc(activity_ts) > ensure_utc(local_chat.last_message_at))
        )
        if has_newer_activity or idx < top_n:
            if jid not in seen_jids:
                seen_jids.add(jid)
                target_jids.append(jid)

            # Atomically ensure MirroredChat exists and keep basic chat metadata fresh
            chat_name = ch.get("name") or ch.get("subject") or ch.get("pushName")
            unread_val = int(ch["unreadCount"]) if ch.get("unreadCount") is not None else None
            _upsert_chat_atomic(
                instance_id=instance.id,
                remote_jid=jid,
                contact_name=chat_name,
                msg_ts=activity_ts if local_chat is None else None,
                unread_count=unread_val,
                allow_group_name_update=True,
            )

    recovered_total = 0
    chats_scanned = 0
    errors = 0

    for jid in target_jids:
        try:
            records = evo.find_messages(
                instance_name=instance.instance_name,
                remote_jid=jid,  # Preserves full @s.whatsapp.net or @g.us suffix
                page=1,
                offset=page_size,
            )
            chats_scanned += 1
            if records:
                res = ingest_message_records(
                    instance=instance,
                    records=records,
                    sync_source="ACTIVE_SCANNER_BACKFILL",
                    celery_sender=celery_sender,
                )
                recovered_total += res["inserted_count"]

            db.session.execute(
                update(MirroredChat)
                .where(MirroredChat.instance_id == instance.id, MirroredChat.remote_jid == jid)
                .values(last_scanned_at=utcnow())
            )
        except EvolutionAPIError as exc:
            errors += 1
            logger.warning("Gap scan /findMessages failed for %s (%s): %s", instance.instance_name, jid, exc)

    latency_ms = int((time.perf_counter() - started) * 1000)

    if recovered_total > 0:
        db.session.add(
            SyncDiagnosticLog(
                instance_id=instance.id,
                event_type="SCANNER_RECOVERED",
                source="GAP_SCANNER",
                severity="WARN",
                latency_ms=latency_ms,
                message=f"[{trigger}] Recovered {recovered_total} missed message(s) across {chats_scanned} chats.",
                payload={"trigger": trigger, "recovered": recovered_total, "chats_scanned": chats_scanned},
            )
        )
    elif trigger != "SCHEDULED_POLL":
        db.session.add(
            SyncDiagnosticLog(
                instance_id=instance.id,
                event_type="GAP_SCAN_COMPLETED",
                source="GAP_SCANNER",
                severity="INFO",
                latency_ms=latency_ms,
                message=f"[{trigger}] Scanned {chats_scanned} chats; 0 missing messages (100% parity).",
            )
        )

    db.session.commit()
    summary = {
        "instance_id": instance.id,
        "instance_name": instance.instance_name,
        "trigger": trigger,
        "chats_scanned": chats_scanned,
        "recovered_messages": recovered_total,
        "errors": errors,
        "latency_ms": latency_ms,
    }
    publish_monitor_event("gap_scan_completed", summary)
    return summary


def fetch_deep_history_for_chat(
    chat_id: int,
    start_page: int = 2,
    pages: int = 2,
    offset: int = 50,
    client: Optional[EvolutionClient] = None,
    celery_sender: Any = None,
) -> dict[str, Any]:
    """On-demand deep history pagination when scrolling up in a mirrored conversation."""
    chat = db.session.get(MirroredChat, chat_id)
    if not chat:
        return {"error": "chat_not_found"}
    instance = db.session.get(AgentInstance, chat.instance_id)
    if not instance:
        return {"error": "instance_not_found"}

    evo = client or EvolutionClient()
    total_inserted = 0
    for page in range(start_page, start_page + pages):
        records = evo.find_messages(
            instance_name=instance.instance_name,
            remote_jid=chat.remote_jid,
            page=page,
            offset=offset,
        )
        if not records:
            break
        res = ingest_message_records(
            instance=instance,
            records=records,
            sync_source="DEEP_HISTORY_PULL",
            celery_sender=celery_sender,
        )
        total_inserted += res["inserted_count"]
        if len(records) < offset:
            break

    return {
        "chat_id": chat.id,
        "remote_jid": chat.remote_jid,
        "inserted_count": total_inserted,
    }


def nightly_evolution_db_cleanup(
    retention_days: Optional[int] = None,
    batch_size: int = 1000,
    evolution_database_url: Optional[str] = None,
) -> dict[str, Any]:
    """
    Cross-database safe pruning of Evolution API's internal PostgreSQL "Message" table:
    - Connects to evolution_db via a separate SQLAlchemy engine (no cross-DB SQL JOIN).
    - Fetches candidate "Message" rows older than retention_days in batches of 1,000 via keyset cursor.
    - Verifies in Python against crm_mirror's mirrored_messages table which wa_message_ids exist.
    - Issues a batched DELETE FROM "Message" WHERE id IN (...) on evolution_db.
    """
    evo_url = evolution_database_url or settings.evolution_database_url
    if not evo_url:
        return {"skipped": "EVOLUTION_DATABASE_URL_not_configured"}

    days = retention_days or settings.evolution_retention_days
    cutoff_epoch = int((utcnow() - timedelta(days=days)).timestamp())
    evo_engine = create_engine(evo_url, pool_pre_ping=True)

    verified_deleted = 0
    skipped_unverified = 0
    batches = 0
    last_ts = -1
    last_id = ""

    fetch_stmt = text(
        """
        SELECT m.id AS evo_row_id,
               m.key->>'id' AS wa_message_id,
               i.name AS instance_name,
               m."messageTimestamp" AS msg_ts
        FROM "Message" m
        JOIN "Instance" i ON i.id = m."instanceId"
        WHERE m."messageTimestamp" < :cutoff
          AND (
              m."messageTimestamp" > :last_ts
              OR (m."messageTimestamp" = :last_ts AND m.id > :last_id)
          )
        ORDER BY m."messageTimestamp" ASC, m.id ASC
        LIMIT :batch_size
        """
    )
    delete_stmt = text('DELETE FROM "Message" WHERE id IN :ids').bindparams(
        bindparam("ids", expanding=True)
    )

    try:
        instance_id_map: dict[str, int] = {
            r[0]: r[1]
            for r in db.session.query(AgentInstance.instance_name, AgentInstance.id).all()
        }

        while True:
            with evo_engine.connect() as conn:
                rows = conn.execute(
                    fetch_stmt,
                    {
                        "cutoff": cutoff_epoch,
                        "last_ts": last_ts,
                        "last_id": last_id,
                        "batch_size": batch_size,
                    },
                ).fetchall()

            if not rows:
                break

            # Advance keyset cursor to last row in batch so unarchived rows never stall pagination
            last_ts = int(rows[-1][3])
            last_id = str(rows[-1][0])

            by_inst: dict[int, list[tuple[str, str]]] = {}
            for evo_row_id, wa_id, inst_name, _ in rows:
                crm_inst_id = instance_id_map.get(inst_name)
                if crm_inst_id and wa_id:
                    by_inst.setdefault(crm_inst_id, []).append((str(evo_row_id), str(wa_id)))
                else:
                    skipped_unverified += 1

            verified_evo_ids: list[str] = []
            for crm_inst_id, pairs in by_inst.items():
                wa_ids = [p[1] for p in pairs]
                existing = {
                    r[0]
                    for r in db.session.query(MirroredMessage.wa_message_id)
                    .filter(
                        MirroredMessage.instance_id == crm_inst_id,
                        MirroredMessage.wa_message_id.in_(wa_ids),
                    )
                    .all()
                }
                for evo_row_id, wa_id in pairs:
                    if wa_id in existing:
                        verified_evo_ids.append(evo_row_id)
                    else:
                        skipped_unverified += 1

            if verified_evo_ids:
                with evo_engine.begin() as del_conn:
                    del_conn.execute(delete_stmt, {"ids": verified_evo_ids})
                verified_deleted += len(verified_evo_ids)

            batches += 1
    finally:
        evo_engine.dispose()

    cutoff_dt = utcnow() - timedelta(days=days)
    pruned_diag_logs = (
        db.session.query(SyncDiagnosticLog)
        .filter(SyncDiagnosticLog.created_at < cutoff_dt)
        .delete(synchronize_session=False)
    )
    compacted_payloads = (
        db.session.query(MirroredMessage)
        .filter(MirroredMessage.captured_at < cutoff_dt, MirroredMessage.raw_payload.isnot(None))
        .update({"raw_payload": None}, synchronize_session=False)
    )

    db.session.add(
        SyncDiagnosticLog(
            event_type="EVOLUTION_DB_CLEANUP",
            source="MEMORY_WATCHDOG",
            severity="INFO",
            message=(
                f"Verified & pruned {verified_deleted} Evolution DB messages, {pruned_diag_logs} old diagnostic logs, "
                f"and compacted {compacted_payloads} raw message payloads older than {days} days."
            ),
            payload={
                "verified_deleted": verified_deleted,
                "skipped_unverified": skipped_unverified,
                "pruned_diag_logs": pruned_diag_logs,
                "compacted_payloads": compacted_payloads,
                "retention_days": days,
                "batches": batches,
            },
        )
    )
    db.session.commit()
    return {
        "verified_deleted": verified_deleted,
        "skipped_unverified": skipped_unverified,
        "pruned_diag_logs": pruned_diag_logs,
        "compacted_payloads": compacted_payloads,
        "batches": batches,
        "retention_days": days,
    }
