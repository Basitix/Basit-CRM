"""Stateless multi-tenant routing via Redis SETEX (24h TTL) + zero-bloat orjson helpers.

Guarantees zero Python in-memory routing dicts/lists (stanzaId -> device_id or customer_jid -> device_id)
so worker memory stays completely flat over weeks of uptime on an 8 GB RAM host.
"""
from __future__ import annotations

import logging
from typing import Any, Optional

try:
    import orjson as _orjson
except ImportError:  # pragma: no cover - fallback when orjson is not installed
    _orjson = None  # type: ignore[assignment]
import json as _std_json

from config import get_redis

logger = logging.getLogger(__name__)

ROUTING_TTL_SECONDS = 86400  # 24 hours
STANZA_KEY_PREFIX = "wa_route:stanza:"
CUSTOMER_JID_KEY_PREFIX = "wa_route:jid:"


def fast_loads(raw: bytes | str) -> Any:
    """Parse JSON bytes/str using orjson when available to minimize string allocation churn."""
    if not raw:
        return {}
    if _orjson is not None:
        return _orjson.loads(raw)
    return _std_json.loads(raw)


def fast_dumps(obj: Any) -> str:
    """Serialize object to JSON string using orjson when available."""
    if _orjson is not None:
        return _orjson.dumps(obj, default=str).decode("utf-8")
    return _std_json.dumps(obj, default=str)


def bind_stanza_to_device(
    stanza_id: str,
    device_id: str,
    ttl_seconds: int = ROUTING_TTL_SECONDS,
    redis_client: Any = None,
) -> bool:
    """Store stanzaId -> device_id routing key in Redis using SETEX (86400s TTL)."""
    if not stanza_id or not device_id:
        return False
    try:
        r = redis_client or get_redis()
        r.setex(f"{STANZA_KEY_PREFIX}{stanza_id}", int(ttl_seconds), str(device_id))
        return True
    except Exception as exc:
        logger.debug("Redis SETEX stanza route skipped (%s): %s", stanza_id, exc)
        return False


def resolve_device_by_stanza(stanza_id: str, redis_client: Any = None) -> Optional[str]:
    """Lookup device_id for a stanzaId from Redis."""
    if not stanza_id:
        return None
    try:
        r = redis_client or get_redis()
        val = r.get(f"{STANZA_KEY_PREFIX}{stanza_id}")
        if isinstance(val, bytes):
            return val.decode("utf-8")
        return str(val) if val else None
    except Exception:
        return None


def bind_customer_to_device(
    customer_jid: str,
    device_id: str,
    ttl_seconds: int = ROUTING_TTL_SECONDS,
    redis_client: Any = None,
) -> bool:
    """Store customer_jid -> device_id sticky routing key in Redis using SETEX (86400s TTL)."""
    if not customer_jid or not device_id:
        return False
    try:
        r = redis_client or get_redis()
        r.setex(f"{CUSTOMER_JID_KEY_PREFIX}{customer_jid}", int(ttl_seconds), str(device_id))
        return True
    except Exception as exc:
        logger.debug("Redis SETEX customer_jid route skipped (%s): %s", customer_jid, exc)
        return False


def resolve_device_by_customer(customer_jid: str, redis_client: Any = None) -> Optional[str]:
    """Lookup sticky device_id for a customer_jid from Redis."""
    if not customer_jid:
        return None
    try:
        r = redis_client or get_redis()
        val = r.get(f"{CUSTOMER_JID_KEY_PREFIX}{customer_jid}")
        if isinstance(val, bytes):
            return val.decode("utf-8")
        return str(val) if val else None
    except Exception:
        return None
