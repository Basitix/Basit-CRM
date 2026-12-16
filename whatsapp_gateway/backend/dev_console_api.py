"""Owner & Developer Diagnostic Console API + Real-Time SSE Stream."""
import hmac
import json
import os
from datetime import timedelta
from typing import Any

from flask import Blueprint, Response, current_app, jsonify, request, send_file, stream_with_context
from sqlalchemy import func, or_

from config import create_redis_client, settings
from evolution_client import EvolutionAPIError
from gap_scanner import fetch_deep_history_for_chat, scan_instance_gaps
from instance_manager import DEV_MONITOR_CHANNEL, InstanceManager
from models import AgentInstance, MirroredChat, MirroredMessage, SyncDiagnosticLog, db, utcnow

dev_bp = Blueprint("dev_console", __name__)


@dev_bp.before_request
def _verify_dev_console_api_key():
    expected_key = (
        current_app.config.get("DEV_CONSOLE_API_KEY")
        if current_app and "DEV_CONSOLE_API_KEY" in current_app.config
        else settings.dev_console_api_key
    )
    if not expected_key:
        return None
    auth_header = request.headers.get("Authorization") or ""
    bearer = auth_header[7:].strip() if auth_header.lower().startswith("bearer ") else ""
    provided = (
        request.headers.get("X-Api-Key")
        or request.headers.get("X-Dev-Api-Key")
        or bearer
        or request.args.get("api_key")
        or ""
    )
    if not hmac.compare_digest(expected_key, provided):
        return jsonify({"error": "invalid_api_key"}), 401
    return None


def _request_context() -> tuple[str, str]:
    role = (request.headers.get("X-Role") or request.args.get("role") or "DEV").strip().upper()
    agent_id = (request.headers.get("X-Agent-Id") or request.args.get("agent_id") or "").strip()
    return role, agent_id


def _assert_instance_access(instance: AgentInstance) -> bool:
    role, agent_id = _request_context()
    if role in ("DEV", "OWNER"):
        return True
    return bool(agent_id and instance.agent_id == agent_id)


def _compute_24h_parity(instance_ids: list[int]) -> dict[int, dict[str, Any]]:
    if not instance_ids:
        return {}
    since = utcnow() - timedelta(hours=24)
    rows = (
        db.session.query(
            MirroredMessage.instance_id,
            MirroredMessage.sync_source,
            func.count(MirroredMessage.id),
        )
        .filter(
            MirroredMessage.instance_id.in_(instance_ids),
            MirroredMessage.captured_at >= since,
        )
        .group_by(MirroredMessage.instance_id, MirroredMessage.sync_source)
        .all()
    )
    stats: dict[int, dict[str, Any]] = {
        iid: {
            "webhook_24h": 0,
            "scanner_recovered_24h": 0,
            "history_sync_24h": 0,
            "webhook_capture_pct": 100.0,
        }
        for iid in instance_ids
    }
    for iid, source, cnt in rows:
        bucket = stats[iid]
        if source == "LIVE_WEBHOOK":
            bucket["webhook_24h"] += cnt
        elif source == "ACTIVE_SCANNER_BACKFILL":
            bucket["scanner_recovered_24h"] += cnt
        else:
            bucket["history_sync_24h"] += cnt

    for bucket in stats.values():
        live_total = bucket["webhook_24h"] + bucket["scanner_recovered_24h"]
        if live_total > 0:
            bucket["webhook_capture_pct"] = round((bucket["webhook_24h"] / live_total) * 100.0, 2)
    return stats


@dev_bp.route("/api/dev/instances", methods=["GET"])
def list_instances():
    role, agent_id = _request_context()
    if role not in ("DEV", "OWNER"):
        if not agent_id:
            return jsonify({"instances": [], "role": role})
        query = AgentInstance.query.filter_by(agent_id=agent_id).order_by(AgentInstance.id.asc())
    else:
        query = AgentInstance.query.order_by(AgentInstance.id.asc())
    instances = query.all()
    parity = _compute_24h_parity([i.id for i in instances])

    from config import get_instance_sleep_state
    items = []
    for inst in instances:
        d = inst.to_dict(include_qr=(inst.socket_status == "QR_REQUIRED"))
        d["parity_24h"] = parity.get(inst.id, {})
        d["sleep_state"] = get_instance_sleep_state(inst.id, inst.last_message_at, inst.socket_status)
        items.append(d)
    return jsonify({"instances": items, "role": role})


@dev_bp.route("/api/dev/instances", methods=["POST"])
def provision_instance():
    role, _ = _request_context()
    if role not in ("DEV", "OWNER"):
        return jsonify({"error": "forbidden"}), 403

    body = request.get_json(silent=True) or {}
    agent_id = body.get("agent_id")
    agent_name = body.get("agent_name")
    phone_number = body.get("phone_number")
    proxy_config = body.get("proxy_config")
    if not (agent_id and agent_name and phone_number):
        return jsonify({"error": "agent_id, agent_name, and phone_number are required"}), 400

    mgr = InstanceManager()
    try:
        instance = mgr.provision_agent_instance(
            agent_id=str(agent_id),
            agent_name=str(agent_name),
            phone_number=str(phone_number),
            proxy_config=proxy_config,
            fetch_qr=True,
        )
        return jsonify({"instance": instance.to_dict(include_qr=True)}), 201
    except EvolutionAPIError as exc:
        return jsonify({"error": exc.message, "status_code": exc.status_code}), 502
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@dev_bp.route("/api/dev/instances/<int:instance_id>/qr", methods=["GET"])
def get_instance_qr(instance_id: int):
    instance = db.session.get(AgentInstance, instance_id)
    if not instance:
        return jsonify({"error": "instance_not_found"}), 404
    if not _assert_instance_access(instance):
        return jsonify({"error": "forbidden"}), 403

    use_pairing = request.args.get("pairing", "false").lower() == "true"
    try:
        from config import touch_instance_activity
        touch_instance_activity(instance.id)
        data = InstanceManager().refresh_qr_code(instance, use_pairing_code=use_pairing)
        return jsonify({"instance": data})
    except EvolutionAPIError as exc:
        return jsonify({"error": exc.message, "status_code": exc.status_code}), 502


@dev_bp.route("/api/dev/instances/<int:instance_id>/gap-sync", methods=["POST"])
def force_gap_sync(instance_id: int):
    instance = db.session.get(AgentInstance, instance_id)
    if not instance:
        return jsonify({"error": "instance_not_found"}), 404
    if not _assert_instance_access(instance):
        return jsonify({"error": "forbidden"}), 403

    inline = request.args.get("inline", "false").lower() == "true"
    from config import touch_instance_activity
    touch_instance_activity(instance.id)
    if inline:
        res = scan_instance_gaps(instance_id=instance.id, trigger="MANUAL_DEV_CONSOLE")
        return jsonify(res)

    try:
        from celery_app import celery

        task = celery.send_task(
            "tasks.scan_instance_gaps",
            args=[instance.id, "MANUAL_DEV_CONSOLE"],
            queue="gap_scan_queue",
        )
        return jsonify({"queued": True, "task_id": task.id, "instance_id": instance.id}), 202
    except Exception:
        res = scan_instance_gaps(instance_id=instance.id, trigger="MANUAL_DEV_CONSOLE")
        return jsonify(res)


@dev_bp.route("/api/dev/instances/<int:instance_id>/restart", methods=["POST"])
def restart_instance(instance_id: int):
    instance = db.session.get(AgentInstance, instance_id)
    if not instance:
        return jsonify({"error": "instance_not_found"}), 404
    if not _assert_instance_access(instance):
        return jsonify({"error": "forbidden"}), 403
    try:
        return jsonify(InstanceManager().soft_restart_instance(instance))
    except EvolutionAPIError as exc:
        return jsonify({"error": exc.message, "status_code": exc.status_code}), 502


@dev_bp.route("/api/dev/instances/<int:instance_id>/logout", methods=["POST"])
def logout_instance(instance_id: int):
    instance = db.session.get(AgentInstance, instance_id)
    if not instance:
        return jsonify({"error": "instance_not_found"}), 404
    if not _assert_instance_access(instance):
        return jsonify({"error": "forbidden"}), 403

    data = InstanceManager().logout_and_wipe_instance(instance)
    return jsonify({"instance": data})


@dev_bp.route("/api/dev/chats", methods=["GET"])
def list_chats():
    role, agent_id = _request_context()
    if role not in ("DEV", "OWNER") and not agent_id:
        return jsonify({"chats": []})
    instance_id = request.args.get("instance_id", type=int)
    unread_only = request.args.get("unread_only", "false").lower() == "true"
    lead_tag = request.args.get("lead_tag")
    search = (request.args.get("q") or "").strip()
    limit = min(request.args.get("limit", default=100, type=int), 300)

    query = MirroredChat.query.join(AgentInstance)
    if role not in ("DEV", "OWNER"):
        query = query.filter(AgentInstance.agent_id == agent_id)
    if instance_id:
        query = query.filter(MirroredChat.instance_id == instance_id)
    if unread_only:
        query = query.filter(MirroredChat.unread_count > 0)
    if lead_tag:
        query = query.filter(MirroredChat.lead_tag == lead_tag)
    if search:
        like_pat = f"%{search}%"
        query = query.filter(
            or_(
                MirroredChat.contact_name.ilike(like_pat),
                MirroredChat.remote_jid.ilike(like_pat),
                MirroredChat.last_message_preview.ilike(like_pat),
            )
        )

    chats = query.order_by(MirroredChat.last_message_at.desc().nullslast()).limit(limit).all()
    return jsonify({"chats": [c.to_dict() for c in chats]})


@dev_bp.route("/api/dev/chats/<int:chat_id>/messages", methods=["GET"])
def get_chat_messages(chat_id: int):
    chat = db.session.get(MirroredChat, chat_id)
    if not chat:
        return jsonify({"error": "chat_not_found"}), 404
    if not _assert_instance_access(chat.instance):
        return jsonify({"error": "forbidden"}), 403

    include_raw = request.args.get("include_raw", "false").lower() == "true"
    limit = min(request.args.get("limit", default=200, type=int), 500)
    messages = (
        MirroredMessage.query.filter_by(chat_id=chat.id)
        .order_by(MirroredMessage.message_timestamp.asc(), MirroredMessage.id.asc())
        .limit(limit)
        .all()
    )
    return jsonify({
        "chat": chat.to_dict(),
        "messages": [m.to_dict(include_raw=include_raw) for m in messages],
    })


@dev_bp.route("/api/dev/chats/<int:chat_id>/deep-history", methods=["POST"])
def trigger_deep_history(chat_id: int):
    chat = db.session.get(MirroredChat, chat_id)
    if not chat:
        return jsonify({"error": "chat_not_found"}), 404
    if not _assert_instance_access(chat.instance):
        return jsonify({"error": "forbidden"}), 403

    body = request.get_json(silent=True) or {}
    start_page = int(body.get("start_page", 2))
    pages = min(int(body.get("pages", 2)), 5)
    try:
        res = fetch_deep_history_for_chat(chat_id=chat.id, start_page=start_page, pages=pages)
        return jsonify(res)
    except EvolutionAPIError as exc:
        return jsonify({"error": exc.message, "status_code": exc.status_code}), 502


@dev_bp.route("/api/dev/media/<int:message_id>", methods=["GET"])
def serve_mirrored_media(message_id: int):
    """On-Demand Media Proxy: downloads media from Evolution API only when requested by the device."""
    msg = db.session.get(MirroredMessage, message_id)
    if not msg:
        return jsonify({"error": "message_not_found"}), 404
    if not _assert_instance_access(msg.instance):
        return jsonify({"error": "forbidden"}), 403
    if not msg.media_local_path or not os.path.isfile(msg.media_local_path):
        from webhook_ingestor import persist_media_for_message

        raw_key = ((msg.raw_payload or {}).get("key") if isinstance(msg.raw_payload, dict) else None) or {
            "id": msg.wa_message_id,
            "remoteJid": msg.remote_jid,
            "fromMe": bool(msg.from_me),
        }
        persist_media_for_message(msg.instance_id, msg.wa_message_id, raw_key)
        db.session.refresh(msg)
    if not msg.media_local_path or not os.path.isfile(msg.media_local_path):
        return jsonify({"error": "media_not_available", "media_status": msg.media_status}), 404
    return send_file(msg.media_local_path, mimetype=msg.media_mime_type)


@dev_bp.route("/api/dev/diagnostics", methods=["GET"])
def get_diagnostics():
    role, _ = _request_context()
    if role not in ("DEV", "OWNER"):
        return jsonify({"error": "forbidden"}), 403

    logs = SyncDiagnosticLog.query.order_by(SyncDiagnosticLog.created_at.desc()).limit(100).all()

    queue_depths: dict[str, int] = {}
    broker_redis = None
    try:
        import redis

        broker_redis = redis.Redis.from_url(settings.celery_broker_url)
        for q in ("webhooks_queue", "history_sync_queue", "media_queue", "gap_scan_queue", "recovery_queue"):
            queue_depths[q] = broker_redis.llen(q)
    except Exception:
        queue_depths = {}
    finally:
        if broker_redis is not None:
            try:
                broker_redis.close()
            except Exception:
                pass

    return jsonify({
        "logs": [l.to_dict() for l in logs],
        "queue_depths": queue_depths,
    })


@dev_bp.route("/api/dev/stream", methods=["GET"])
def stream_dev_events():
    """Non-blocking Server-Sent Events (SSE) firehose for Dev Console & Owner Dashboard."""
    role, agent_id = _request_context()
    allowed_ids: set[int] = set()
    allowed_names: set[str] = set()
    if role not in ("DEV", "OWNER") and agent_id:
        for iid, iname in (
            db.session.query(AgentInstance.id, AgentInstance.instance_name)
            .filter_by(agent_id=agent_id)
            .all()
        ):
            allowed_ids.add(iid)
            allowed_names.add(iname)

    def _is_event_allowed(raw_json: str) -> bool:
        if role in ("DEV", "OWNER"):
            return True
        if not agent_id:
            return False
        try:
            parsed = json.loads(raw_json)
            ev_type = parsed.get("type")
            if ev_type == "raw_webhook":
                return False
            ev_data = parsed.get("data") or {}
            if ev_data.get("agent_id") == agent_id:
                return True
            if ev_data.get("instance_id") in allowed_ids:
                return True
            if ev_data.get("instance_name") in allowed_names or ev_data.get("instance") in allowed_names:
                return True
        except Exception:
            return False
        return False

    def event_stream():
        redis_client = create_redis_client()
        pubsub = redis_client.pubsub(ignore_subscribe_messages=True)
        pubsub.subscribe(DEV_MONITOR_CHANNEL)
        yield f"event: connected\ndata: {json.dumps({'role': role, 'agent_id': agent_id})}\n\n"
        try:
            while True:
                msg = pubsub.get_message(timeout=15.0)
                if msg and msg.get("type") == "message":
                    raw_data = msg["data"]
                    if _is_event_allowed(raw_data):
                        yield f"event: monitor\ndata: {raw_data}\n\n"
                else:
                    yield ": heartbeat\n\n"
        except GeneratorExit:
            return
        finally:
            for cleanup in (
                lambda: pubsub.unsubscribe(DEV_MONITOR_CHANNEL),
                pubsub.close,
                redis_client.close,
            ):
                try:
                    cleanup()
                except Exception:
                    pass

    return Response(
        stream_with_context(event_stream()),
        mimetype="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
