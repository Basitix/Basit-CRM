"""Celery application, worker tasks, and Celery Beat periodic schedules."""
import json
import logging
import os
import sys
from typing import Any, Optional

_APP_DIR = os.path.dirname(os.path.abspath(__file__))
# Celery's cwd_in_path() temporarily adds cwd during app import and removes one occurrence on exit;
# inserting _APP_DIR unconditionally (and checking inside _get_flask_app) guarantees it stays on sys.path.
sys.path.insert(0, _APP_DIR)

from celery import Celery
from celery.schedules import crontab

from config import get_redis, settings

logger = logging.getLogger(__name__)

celery = Celery(
    "whatsapp_mirror",
    broker=settings.celery_broker_url,
    backend=settings.celery_result_backend,
)

celery.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    task_routes={
        "tasks.process_webhook_task": {"queue": "webhooks_queue"},
        "tasks.drain_webhook_fallback": {"queue": "webhooks_queue"},
        "tasks.persist_media_task": {"queue": "media_queue"},
        "tasks.scan_instance_gaps": {"queue": "gap_scan_queue"},
        "tasks.continuous_chat_scanner": {"queue": "gap_scan_queue"},
        "tasks.reconnect_instance_task": {"queue": "recovery_queue"},
        "tasks.zombie_socket_watchdog": {"queue": "recovery_queue"},
        "tasks.memory_leak_container_watchdog": {"queue": "recovery_queue"},
        "tasks.nightly_evolution_db_cleanup": {"queue": "history_sync_queue"},
    },
    beat_schedule={
        "continuous-60s-gap-scanner": {
            "task": "tasks.continuous_chat_scanner",
            "schedule": 60.0,
        },
        "zombie-socket-watchdog-120s": {
            "task": "tasks.zombie_socket_watchdog",
            "schedule": 120.0,
        },
        "drain-redis-webhook-fallback-30s": {
            "task": "tasks.drain_webhook_fallback",
            "schedule": 30.0,
        },
        "nightly-evolution-db-cleanup-0330": {
            "task": "tasks.nightly_evolution_db_cleanup",
            "schedule": crontab(hour=3, minute=30),
        },
        "offpeak-memory-watchdog-0400": {
            "task": "tasks.memory_leak_container_watchdog",
            "schedule": crontab(hour=4, minute=0),
            "kwargs": {"force_rotate": False},
        },
    },
)

_flask_app = None


def _get_flask_app():
    global _flask_app
    if _APP_DIR not in sys.path:
        sys.path.insert(0, _APP_DIR)
    if _flask_app is None:
        from app import create_app

        _flask_app = create_app(create_tables=False)
    return _flask_app


@celery.task(name="tasks.process_webhook_task", bind=True, max_retries=3)
def process_webhook_task(self, payload: dict[str, Any], event_slug: Optional[str] = None):
    from webhook_ingestor import process_webhook_payload

    app = _get_flask_app()
    with app.app_context():
        try:
            return process_webhook_payload(payload, event_slug=event_slug, celery_sender=celery)
        except Exception as exc:
            logger.exception("Webhook processing failed; retrying: %s", exc)
            raise self.retry(exc=exc, countdown=5 * (self.request.retries + 1))


@celery.task(name="tasks.persist_media_task", bind=True, max_retries=3)
def persist_media_task(self, instance_id: int, wa_message_id: str, msg_key: dict[str, Any]):
    from webhook_ingestor import persist_media_for_message

    app = _get_flask_app()
    with app.app_context():
        return persist_media_for_message(instance_id, wa_message_id, msg_key)


@celery.task(name="tasks.scan_instance_gaps")
def scan_instance_gaps_task(instance_id: int, trigger: str = "SCHEDULED_POLL"):
    from gap_scanner import scan_instance_gaps

    app = _get_flask_app()
    with app.app_context():
        return scan_instance_gaps(instance_id=instance_id, trigger=trigger, celery_sender=celery)


@celery.task(name="tasks.continuous_chat_scanner")
def continuous_chat_scanner():
    """Every 60s for awake lines, and throttled to sleeping cadence for idle lines."""
    import time
    from config import get_instance_sleep_state
    from models import AgentInstance

    app = _get_flask_app()
    with app.app_context():
        open_rows = (
            AgentInstance.query.with_entities(AgentInstance.id, AgentInstance.last_message_at, AgentInstance.socket_status)
            .filter_by(socket_status="OPEN")
            .all()
        )
        scheduled = 0
        sleeping_skipped = 0
        now_ts = time.time()
        redis_client = get_redis()
        for inst_id, last_msg_at, sock_status in open_rows:
            sleep_st = get_instance_sleep_state(inst_id, last_msg_at, sock_status)
            if sleep_st == "sleeping":
                try:
                    last_scan = float(redis_client.get(f"gw:inst:{inst_id}:last_scan") or 0)
                    if (now_ts - last_scan) < settings.sleeping_scan_interval_seconds:
                        sleeping_skipped += 1
                        continue
                except Exception:
                    pass
            try:
                redis_client.setex(f"gw:inst:{inst_id}:last_scan", max(3600, settings.sleeping_scan_interval_seconds * 2), str(int(now_ts)))
            except Exception:
                pass
            celery.send_task(
                "tasks.scan_instance_gaps",
                args=[inst_id, "SCHEDULED_POLL" if sleep_st == "awake" else "SLEEP_CATCHUP"],
                queue="gap_scan_queue",
            )
            scheduled += 1
        return {"scheduled_instances": scheduled, "sleeping_skipped": sleeping_skipped}


@celery.task(name="tasks.reconnect_instance_task")
def reconnect_instance_task(instance_id: int, mode: str = "connect"):
    from recovery_manager import ConnectionRecoveryManager

    app = _get_flask_app()
    with app.app_context():
        return ConnectionRecoveryManager().execute_scheduled_reconnect(instance_id, mode=mode)


@celery.task(name="tasks.zombie_socket_watchdog")
def zombie_socket_watchdog():
    from recovery_manager import ConnectionRecoveryManager

    app = _get_flask_app()
    with app.app_context():
        return ConnectionRecoveryManager().check_zombie_sockets(celery_sender=celery)


@celery.task(name="tasks.memory_leak_container_watchdog")
def memory_leak_container_watchdog(force_rotate: bool = False):
    from recovery_manager import ConnectionRecoveryManager

    app = _get_flask_app()
    with app.app_context():
        return ConnectionRecoveryManager().check_evolution_memory_and_rotate(force_rotate=force_rotate)


@celery.task(name="tasks.nightly_evolution_db_cleanup")
def nightly_evolution_db_cleanup_task():
    from gap_scanner import nightly_evolution_db_cleanup

    app = _get_flask_app()
    with app.app_context():
        return nightly_evolution_db_cleanup()


@celery.task(name="tasks.drain_webhook_fallback")
def drain_webhook_fallback():
    redis_client = get_redis()
    drained = 0
    while drained < 200:
        raw = redis_client.lpop("wa_mirror:webhook_fallback")
        if not raw:
            break
        item = json.loads(raw)
        celery.send_task(
            "tasks.process_webhook_task",
            args=[item["payload"], item.get("slug")],
            queue="webhooks_queue",
        )
        drained += 1
    return {"drained": drained}
