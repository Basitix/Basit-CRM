"""Centralized configuration and Redis/DB helpers for the WhatsApp Mirroring Gateway."""
import os
from dataclasses import dataclass
from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class Settings:
    flask_secret_key: str = os.getenv("FLASK_SECRET_KEY", "dev-secret-change-me")
    crm_database_url: str = os.getenv(
        "CRM_DATABASE_URL",
        "sqlite:///crm_mirror_dev.db",
    )
    evolution_database_url: str = os.getenv(
        "EVOLUTION_DATABASE_URL",
        "",
    )
    redis_url: str = os.getenv("REDIS_URL", "redis://localhost:6379/0")
    celery_broker_url: str = os.getenv("CELERY_BROKER_URL", "redis://localhost:6379/2")
    celery_result_backend: str = os.getenv("CELERY_RESULT_BACKEND", "redis://localhost:6379/3")

    evolution_api_base_url: str = os.getenv("EVOLUTION_API_BASE_URL", "http://evolution-api:8080").rstrip("/")
    evolution_api_key: str = os.getenv("EVOLUTION_API_KEY", "")
    internal_webhook_base_url: str = os.getenv(
        "INTERNAL_WEBHOOK_BASE_URL",
        "http://backend-router:5000/api/webhooks/evolution",
    ).rstrip("/")

    webhook_shared_secret: str = os.getenv("WEBHOOK_SHARED_SECRET", "")
    dev_console_api_key: str = os.getenv("DEV_CONSOLE_API_KEY", "")
    media_storage_dir: str = os.getenv("MEDIA_STORAGE_DIR", "/data/whatsapp_media")
    cors_origins: str = os.getenv("CORS_ORIGINS", "*")

    gap_scan_top_chats: int = int(os.getenv("GAP_SCAN_TOP_CHATS", "25"))
    gap_scan_messages_per_chat: int = int(os.getenv("GAP_SCAN_MESSAGES_PER_CHAT", "50"))
    evolution_retention_days: int = int(os.getenv("EVOLUTION_RETENTION_DAYS", "14"))
    evolution_mem_cap_mb: int = int(os.getenv("EVOLUTION_MEM_CAP_MB", "2048"))
    evolution_mem_threshold_pct: int = int(os.getenv("EVOLUTION_MEM_THRESHOLD_PCT", "80"))
    evolution_container_name: str = os.getenv("EVOLUTION_CONTAINER_NAME", "wa_mirror_evolution")
    on_demand_media_only: bool = os.getenv("ON_DEMAND_MEDIA_ONLY", "true").lower() in ("1", "true", "yes")
    inline_webhook_processing: bool = os.getenv("INLINE_WEBHOOK_PROCESSING", "true").lower() in ("1", "true", "yes")
    routing_ttl_seconds: int = int(os.getenv("ROUTING_TTL_SECONDS", "86400"))
    idle_sleep_seconds: int = int(os.getenv("GATEWAY_IDLE_SLEEP_SECONDS", "600"))
    sleeping_scan_interval_seconds: int = int(os.getenv("GATEWAY_SLEEPING_SCAN_INTERVAL_SECONDS", "900"))


settings = Settings()

_redis_client = None


def create_redis_client():
    """Create a dedicated Redis client (e.g., for per-connection SSE Pub/Sub)."""
    import redis

    return redis.Redis.from_url(
        settings.redis_url,
        decode_responses=True,
        socket_keepalive=True,
    )


def get_redis():
    """Return a singleton Redis client for pub/sub publishing, locks, and webhook buffering."""
    global _redis_client
    if _redis_client is None:
        _redis_client = create_redis_client()
    return _redis_client


def touch_instance_activity(instance_id: int) -> None:
    """Record live activity for an instance so Auto-Sleep wakes immediately (Redis-backed, fault-tolerant)."""
    import time
    try:
        r = get_redis()
        r.setex(f"gw:inst:{instance_id}:last_activity", max(86400, settings.idle_sleep_seconds * 4), str(int(time.time())))
        r.delete(f"gw:inst:{instance_id}:sleeping")
    except Exception:
        pass


def get_instance_sleep_state(instance_id: int, last_message_at=None, socket_status: str = "CREATED") -> str:
    """Return 'awake', 'sleeping', or 'unopened' for Dev Console visibility and scanner throttling."""
    import time
    from datetime import timezone
    if socket_status != "OPEN":
        return "unopened" if socket_status in ("CREATED", "QR_REQUIRED") else "sleeping"
    now = time.time()
    try:
        raw = get_redis().get(f"gw:inst:{instance_id}:last_activity")
        if raw and (now - float(raw)) < settings.idle_sleep_seconds:
            return "awake"
    except Exception:
        pass
    if last_message_at is not None:
        dt = last_message_at if last_message_at.tzinfo else last_message_at.replace(tzinfo=timezone.utc)
        if (now - dt.timestamp()) < settings.idle_sleep_seconds:
            return "awake"
    return "sleeping"
