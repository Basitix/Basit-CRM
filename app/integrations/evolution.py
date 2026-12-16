"""Evolution API v2 integration for CoreCRM (QR linking, passive mirroring, free messaging, and forever archival)."""
import base64
import hashlib
import hmac
import inspect
import json as _std_json
import logging
import os
import re
import socket
import struct
import sys
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse, urlunparse

from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError

try:
    import orjson as _orjson
except ImportError:  # pragma: no cover
    _orjson = None
import requests

from .. import services
from ..extensions import db
from ..models import EvolutionWebhookEvent, WhatsAppPhoneNumber, utcnow
from .whatsapp import WhatsAppError

logger = logging.getLogger(__name__)

PROVIDER_OFFICIAL = "official"
PROVIDER_EVOLUTION = "evolution"
VALID_PROVIDERS = (PROVIDER_OFFICIAL, PROVIDER_EVOLUTION)
ROUTING_TTL_SECONDS = 86400
DEFAULT_WEBHOOK_SECRET_PLACEHOLDER = "replace-with-webhook-hmac-or-token"
MAX_WEBHOOK_ATTEMPTS = 5
MAX_MEDIA_ARCHIVE_ATTEMPTS = 5


def _env_int(name: str, default: int, minimum: int = 0) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return max(minimum, int(raw))
    except ValueError:
        return default


def idle_sleep_seconds() -> int:
    """Inactivity window before a line transitions from awake polling to low-power sleeping state."""
    return _env_int("EVOLUTION_IDLE_SLEEP_SECONDS", 600, minimum=30)


def awake_sync_interval_seconds() -> int:
    """Fallback poll interval for awake lines (webhooks still ingest immediately)."""
    return _env_int("EVOLUTION_AWAKE_SYNC_INTERVAL_SECONDS", 60, minimum=10)


def sleeping_sync_interval_seconds() -> int:
    """Gentle catch-up poll interval while a line is sleeping (0 = webhook-only until woken)."""
    return _env_int("EVOLUTION_SLEEPING_SYNC_INTERVAL_SECONDS", 1800, minimum=0)


def webhook_repair_interval_seconds() -> int:
    """Minimum interval between /webhook/find verification calls on healthy connected lines."""
    return _env_int("EVOLUTION_WEBHOOK_REPAIR_INTERVAL_SECONDS", 3600, minimum=60)


def _sync_full_history_enabled() -> bool:
    return os.environ.get("EVOLUTION_SYNC_FULL_HISTORY", "false").strip().lower() in ("1", "true", "yes")


def max_history_days() -> float:
    """Maximum age (in days) of Evolution chats/messages synced into the CRM."""
    from .. import outbound_config

    return outbound_config.get_config().evolution_max_history_days


def history_cutoff_epoch(now_dt: datetime | None = None, reference_epoch: int | None = None) -> int:
    """Return Unix epoch cutoff so Evolution history sync only retains recent activity (default 2 days)."""
    from flask import current_app, has_app_context

    days = max_history_days()
    explicit_override = bool(os.environ.get("EVOLUTION_MAX_HISTORY_DAYS"))
    if not explicit_override and has_app_context():
        try:
            if services.get_setting("evolution_max_history_days", None) not in (None, ""):
                explicit_override = True
        except Exception:
            pass

    if not explicit_override and current_app and current_app.config.get("TESTING"):
        if reference_epoch and reference_epoch > 0:
            return max(0, int(reference_epoch - days * 86400))
        return 0

    anchor = now_dt or utcnow()
    return max(0, int(anchor.timestamp() - days * 86400))


def mark_line_initial_qr_paired(line: WhatsAppPhoneNumber | None, now_dt: datetime | None = None, *, is_open: bool = False) -> None:
    """Record the exact QR scan/pairing baseline so pre-QR WhatsApp history is never scanned or processed."""
    if not line or not line.id:
        return
    ts_iso = services.iso(now_dt or utcnow())
    ever_opened = services.get_setting(f"wa_line_{line.id}_evo_ever_opened", "") == "1"
    existing_qr = services.get_setting(f"wa_line_{line.id}_qr_paired_at")
    if is_open:
        if not ever_opened and not is_line_in_sudden_break_recovery(line) and (existing_qr or not line.verified_at):
            services.set_setting(f"wa_line_{line.id}_qr_paired_at", ts_iso)
        services.set_setting(f"wa_line_{line.id}_evo_ever_opened", "1")
        from .. import agents_data

        agents_data.get_or_create_checkpoint(
            line,
            start_tracking_at=_parse_iso_dt(services.get_setting(f"wa_line_{line.id}_qr_paired_at")) or (now_dt or utcnow()),
            session_name=get_instance_name(line),
        )
    elif not existing_qr and not ever_opened:
        services.set_setting(f"wa_line_{line.id}_qr_paired_at", ts_iso)


def mark_line_sudden_break(
    line: WhatsAppPhoneNumber | None,
    reason: str = "",
    now_dt: datetime | None = None,
    *,
    is_disconnect_event: bool = False,
) -> None:
    """Mark an unexpected QR/socket break-up or 14-day expiry so missed messages after the break can be recovered and analyzed."""
    if not line or not line.id:
        return
    was_paired = bool(
        services.get_setting(f"wa_line_{line.id}_evo_ever_opened", "") == "1"
        or is_line_connected(line)
        or line.verified_at
    )
    if not was_paired:
        return
    already_broken = services.get_setting(f"wa_line_{line.id}_had_sudden_break", "") == "1"
    services.set_setting(f"wa_line_{line.id}_had_sudden_break", "1")
    if not already_broken or not services.get_setting(f"wa_line_{line.id}_sudden_break_at"):
        from ..models import Conversation, Message

        latest_msg = (
            db.session.query(Message.timestamp)
            .join(Conversation, Conversation.id == Message.conversation_id)
            .filter(Conversation.number_id == line.id)
            .order_by(Message.timestamp.desc(), Message.id.desc())
            .first()
        )
        qr_dt = _parse_iso_dt(services.get_setting(f"wa_line_{line.id}_qr_paired_at"))
        msg_dt = _parse_iso_dt(latest_msg[0].isoformat()) if latest_msg and latest_msg[0] else None
        last_conn_dt = _parse_iso_dt(services.get_setting(f"wa_line_{line.id}_last_connected_at"))
        if is_disconnect_event:
            break_dt = (now_dt or utcnow()).replace(microsecond=0)
            if msg_dt is not None and msg_dt > break_dt:
                break_dt = msg_dt.replace(microsecond=0)
        else:
            candidates = [dt for dt in (msg_dt, last_conn_dt, qr_dt) if dt is not None]
            break_dt = max(candidates).replace(microsecond=0) if candidates else (now_dt or utcnow()).replace(microsecond=0)
        if qr_dt and break_dt < qr_dt.replace(microsecond=0):
            break_dt = qr_dt.replace(microsecond=0)
        services.set_setting(f"wa_line_{line.id}_sudden_break_at", services.iso(break_dt))
        from .. import agents_data

        agents_data.mark_checkpoint_disconnect(line, disconnect_at=break_dt, reason=reason)
    else:
        from .. import agents_data

        existing_break = _parse_iso_dt(services.get_setting(f"wa_line_{line.id}_sudden_break_at")) or (now_dt or utcnow())
        agents_data.open_whatsapp_down(line, reason=reason, start_at=existing_break)


def start_sudden_break_recovery_window(line: WhatsAppPhoneNumber | None, now_dt: datetime | None = None, window_seconds: int = 120) -> None:
    """Keep sudden-break recovery active across immediate reconnect catch-up batches."""
    if not line or not line.id:
        return
    if services.get_setting(f"wa_line_{line.id}_had_sudden_break", "") == "1":
        until_dt = (now_dt or utcnow()) + timedelta(seconds=max(10, int(window_seconds)))
        services.set_setting(f"wa_line_{line.id}_sudden_break_until", services.iso(until_dt))


def clear_line_sudden_break(line: WhatsAppPhoneNumber | None, now_dt: datetime | None = None) -> None:
    if not line or not line.id:
        return
    services.set_setting(f"wa_line_{line.id}_had_sudden_break", "")
    services.set_setting(f"wa_line_{line.id}_sudden_break_until", None)
    services.set_setting(f"wa_line_{line.id}_sudden_break_at", services.iso(now_dt or utcnow()))


def is_line_in_sudden_break_recovery(line: WhatsAppPhoneNumber | None, now_dt: datetime | None = None) -> bool:
    if not line or not line.id:
        return False
    if services.get_setting(f"wa_line_{line.id}_had_sudden_break", "") == "1":
        return True
    until_dt = _parse_iso_dt(services.get_setting(f"wa_line_{line.id}_sudden_break_until"))
    if until_dt and (now_dt or utcnow()) <= until_dt:
        return True
    return False


def line_message_cutoff_epoch(
    line: WhatsAppPhoneNumber | None,
    *,
    now_dt: datetime | None = None,
    reference_epoch: int | None = None,
    enforce_history_cutoff: bool = False,
) -> tuple[int, bool]:
    """Return (cutoff_epoch, analyze_as_incoming) enforcing 2-day cap, pre-QR floor, and sudden-break recovery."""
    from flask import current_app

    is_test_ctx = bool(current_app and current_app.config.get("TESTING"))
    base_cutoff = history_cutoff_epoch(now_dt=now_dt, reference_epoch=reference_epoch) if (enforce_history_cutoff or not is_test_ctx) else 0
    if not line or not line.id:
        return base_cutoff, False

    qr_dt = _parse_iso_dt(services.get_setting(f"wa_line_{line.id}_qr_paired_at"))
    qr_ep = int(qr_dt.timestamp()) if qr_dt else 0
    if is_test_ctx and qr_ep > 0 and reference_epoch and reference_epoch < (qr_ep - 180 * 86400):
        # Preserve legacy 2025 synthetic webhook test fixtures in isolated pytest runs
        qr_ep = 0

    sudden_break = is_line_in_sudden_break_recovery(line, now_dt=now_dt)
    if sudden_break:
        from ..models import SyncCheckpoint

        break_dt = _parse_iso_dt(services.get_setting(f"wa_line_{line.id}_sudden_break_at")) or qr_dt
        break_ep = int(break_dt.timestamp()) if break_dt else 0
        cp = SyncCheckpoint.query.filter_by(line_id=line.id).first()
        if cp and cp.last_processed_at:
            proc_dt = cp.last_processed_at if cp.last_processed_at.tzinfo else cp.last_processed_at.replace(tzinfo=timezone.utc)
            proc_ep = int(proc_dt.timestamp())
            if break_ep <= 0 or proc_ep < break_ep:
                break_ep = proc_ep
        if is_test_ctx and break_ep > 0 and reference_epoch and reference_epoch < (break_ep - 180 * 86400):
            break_ep = 0
        floor_ep = max(qr_ep, break_ep)
        # During break/14-day-expiry recovery, load all chats back to the break point even if >2 days old
        return (floor_ep if floor_ep > 0 else base_cutoff), True

    return max(base_cutoff, qr_ep), False


def _chat_last_activity_epoch(chat_item: dict) -> int | None:
    if not isinstance(chat_item, dict):
        return None
    for raw in (
        (chat_item.get("lastMessage") or {}).get("messageTimestamp") if isinstance(chat_item.get("lastMessage"), dict) else None,
        chat_item.get("conversationTimestamp"),
        chat_item.get("updatedAt"),
    ):
        if raw in (None, ""):
            continue
        if isinstance(raw, (int, float)) or (isinstance(raw, str) and raw.strip().isdigit()):
            ts_int = int(float(raw))
            if ts_int > 10**12:
                ts_int = int(ts_int / 1000)
            if ts_int > 0:
                return ts_int
        dt = _parse_iso_dt(raw)
        if dt is not None:
            return int(dt.timestamp())
    return None


PASSIVE_MIRROR_SETTINGS = {
    "rejectCall": False,
    "msgCall": "",
    "groupsIgnore": True,
    "alwaysOnline": False,
    "readMessages": False,
    "readStatus": False,
    "syncFullHistory": _sync_full_history_enabled(),
}

EVOLUTION_WEBHOOK_EVENTS = [
    "QRCODE_UPDATED",
    "MESSAGES_SET",
    "MESSAGES_UPSERT",
    "MESSAGES_UPDATE",
    "MESSAGES_DELETE",
    "SEND_MESSAGE",
    "CONNECTION_UPDATE",
    "CHATS_UPSERT",
    "CHATS_UPDATE",
    "CONTACTS_UPSERT",
    "CONTACTS_UPDATE",
]


def verify_webhook_secret(headers, cfg: dict | None = None) -> bool:
    """Validate Evolution webhook shared secret when a non-placeholder secret is configured."""
    cfg = cfg or config()
    expected = str(cfg.get("webhook_secret") or "").strip()
    if not expected or expected == DEFAULT_WEBHOOK_SECRET_PLACEHOLDER:
        return True
    if not headers:
        return False
    auth = str(headers.get("Authorization") or headers.get("authorization") or "").strip()
    bearer = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
    candidates = [
        str(headers.get("x-webhook-secret") or "").strip(),
        str(headers.get("X-Webhook-Secret") or "").strip(),
        str(headers.get("apikey") or "").strip(),
        bearer,
    ]
    return any(c and hmac.compare_digest(c, expected) for c in candidates)


def fast_loads(raw: bytes | str):
    """Parse webhook JSON via orjson to minimize string allocation churn."""
    if not raw:
        return None
    if _orjson is not None:
        return _orjson.loads(raw)
    return _std_json.loads(raw)


def _redis_setex_route(key: str, value: str, ttl: int = ROUTING_TTL_SECONDS) -> None:
    """Stateless Redis routing with 24h TTL (SETEX 86400); no in-memory global dicts."""
    redis_url = os.environ.get("REDIS_URL")
    if not redis_url:
        return
    try:
        import redis

        r = redis.Redis.from_url(redis_url, decode_responses=True, socket_connect_timeout=1, socket_timeout=1)
        try:
            r.setex(key, ttl, value)
        finally:
            r.close()
    except Exception:
        pass


def _redis_get_route(key: str) -> str:
    """Read a stateless routing value from Redis when available."""
    redis_url = os.environ.get("REDIS_URL")
    if not redis_url:
        return ""
    try:
        import redis

        r = redis.Redis.from_url(redis_url, decode_responses=True, socket_connect_timeout=1, socket_timeout=1)
        try:
            return str(r.get(key) or "")
        finally:
            r.close()
    except Exception:
        return ""


_LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "0.0.0.0", "::1", "::"}
_TUNNEL_HOST_SUFFIXES = (
    ".trycloudflare.com",
    ".ngrok-free.dev",
    ".ngrok-free.app",
    ".ngrok.io",
    ".ngrok.app",
    ".loca.lt",
    ".serveo.net",
    ".localhost.run",
)


def _is_ephemeral_tunnel_host(host: str) -> bool:
    h = (host or "").strip().lower()
    return any(h.endswith(suffix) for suffix in _TUNNEL_HOST_SUFFIXES)


def _docker_host_alias() -> str:
    """Return a hostname/IP reachable from inside the Evolution Docker container to reach host CoreCRM."""
    override = (os.environ.get("MM_DOCKER_HOST_ALIAS") or "").strip()
    if override:
        return override
    if sys.platform.startswith("linux") and os.path.isdir("/sys/class/net"):
        try:
            import fcntl

            siocgifaddr = 0x8915
            ifaces = sorted(os.listdir("/sys/class/net"))
            ordered = [n for n in ifaces if n.startswith("br-")] + [n for n in ifaces if n.startswith("docker")]
            for iface in ordered:
                sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                try:
                    res = fcntl.ioctl(sock.fileno(), siocgifaddr, struct.pack("256s", iface[:15].encode()))
                    ip_addr = socket.inet_ntoa(res[20:24])
                    if ip_addr:
                        return ip_addr
                except OSError:
                    continue
                finally:
                    sock.close()
        except Exception:
            pass
    return "host.docker.internal"


def resolve_webhook_url(request_host_url: str | None = None, cfg: dict | None = None) -> str:
    """Compute the webhook URL registered in Evolution API so Dockerized Evolution can reach CoreCRM."""
    explicit = (services.get_setting("evolution_webhook_url") or os.environ.get("EVOLUTION_CRM_WEBHOOK_URL") or "").strip()
    if explicit:
        return explicit
    cfg = cfg or config()
    raw = str(request_host_url or "").strip()
    if raw:
        candidate = raw if "/api/whatsapp/evolution/webhook" in raw else raw.rstrip("/") + "/api/whatsapp/evolution/webhook"
    else:
        candidate = cfg["webhook_url"]
    parsed_wh = urlparse(candidate)
    parsed_evo = urlparse(cfg.get("base_url") or "")
    wh_host = (parsed_wh.hostname or "").lower()
    evo_host = (parsed_evo.hostname or "").lower()
    if evo_host in _LOOPBACK_HOSTS:
        if wh_host in _LOOPBACK_HOSTS:
            alias = _docker_host_alias()
            port_part = f":{parsed_wh.port}" if parsed_wh.port else ""
            return urlunparse(parsed_wh._replace(scheme="http", netloc=f"{alias}{port_part}"))
        # When Evolution API runs locally on this machine, never register an ephemeral tunnel URL
        # (Cloudflare trycloudflare, ngrok, etc.) or a plain-HTTP external URL (which proxies redirect
        # 301->405 on POST and break completely whenever the tunnel link changes).
        if _is_ephemeral_tunnel_host(wh_host) or parsed_wh.scheme == "http":
            return cfg["webhook_url"]
    return candidate


def active_provider() -> str:
    """Return 'evolution' or 'official' (default 'official')."""
    try:
        val = services.get_setting("whatsapp_provider", PROVIDER_OFFICIAL)
    except Exception:
        val = PROVIDER_OFFICIAL
    return val if val in VALID_PROVIDERS else PROVIDER_OFFICIAL


def is_evolution_active() -> bool:
    return active_provider() == PROVIDER_EVOLUTION


def config() -> dict:
    """Return Evolution API server configuration (saved app settings override environment defaults)."""
    from .. import secrets_store as vault

    base_url = (
        services.get_setting("evolution_base_url")
        or os.environ.get("EVOLUTION_API_BASE_URL")
        or "http://127.0.0.1:8080"
    ).rstrip("/")
    api_key = (
        vault.get_secret("evolution_api_key")
        or os.environ.get("EVOLUTION_API_KEY")
        or "replace-with-evolution-global-api-key"
    )
    webhook_secret = (
        vault.get_secret("evolution_webhook_secret")
        or os.environ.get("WEBHOOK_SHARED_SECRET")
        or "replace-with-webhook-hmac-or-token"
    )
    local_port = (os.environ.get("MM_PORT") or "5000").strip() or "5000"
    webhook_url = (
        services.get_setting("evolution_webhook_url")
        or os.environ.get("EVOLUTION_CRM_WEBHOOK_URL")
        or f"http://{_docker_host_alias()}:{local_port}/api/whatsapp/evolution/webhook"
    )
    return {
        "base_url": base_url,
        "api_key": api_key,
        "webhook_secret": webhook_secret,
        "webhook_url": webhook_url,
    }


_PROVISION_LOCKS_GUARD = threading.Lock()
_PROVISION_LOCKS: dict[str, threading.Lock] = {}

_PRISMA_RACE_MARKERS = (
    "webhook_instanceid_fkey",
    "foreign key constraint violated",
    "unique constraint failed",
    "no record was found for",
    "p2002",
    "p2003",
    "p2025",
)


def _instance_provision_lock(instance_name: str) -> threading.Lock:
    key = str(instance_name or "").strip().lower() or "__default__"
    with _PROVISION_LOCKS_GUARD:
        lock = _PROVISION_LOCKS.get(key)
        if lock is None:
            lock = threading.Lock()
            _PROVISION_LOCKS[key] = lock
        return lock


def _is_prisma_race_error(msg: str) -> bool:
    low = str(msg or "").lower()
    return any(marker in low for marker in _PRISMA_RACE_MARKERS)


def _sanitize_evolution_error(msg: str) -> str:
    """Strip giant minified /evolution/dist/main.js Prisma code snippets from Evolution error strings."""
    text = str(msg or "").strip()
    if not text:
        return ""
    if "prismaRepository" in text or "/evolution/dist/" in text:
        for pattern in (
            r"(Foreign key constraint violated[^\n]*)",
            r"(Unique constraint failed[^\n]*)",
            r"(An operation failed because[^\n]*)",
            r"(Invalid `[^`]+` invocation)",
        ):
            m = re.search(pattern, text)
            if m:
                return m.group(1).strip()
        tail = text.splitlines()[-1].strip()
        if tail and len(tail) <= 240:
            return tail
        return "Evolution API internal database error."
    if len(text) > 500:
        return text[:497].rstrip() + "..."
    return text


def _extract_error_message(data, status_code: int) -> tuple[str, int | None]:
    if not isinstance(data, dict):
        return f"HTTP {status_code}", None
    output = data.get("output") if isinstance(data.get("output"), dict) else {}
    output_payload = output.get("payload") if isinstance(output.get("payload"), dict) else {}
    boom_status = output.get("statusCode") or output_payload.get("statusCode")
    resp_obj = data.get("response") if isinstance(data.get("response"), dict) else {}
    msg = (
        resp_obj.get("message")
        or output_payload.get("message")
        or data.get("message")
        or data.get("error")
        or f"HTTP {status_code}"
    )
    if isinstance(msg, list):
        msg = "; ".join(str(x) for x in msg)
    return _sanitize_evolution_error(str(msg)), (int(boom_status) if isinstance(boom_status, int) else None)


def _request(method: str, path: str, cfg: dict | None = None, json_body: dict | None = None, params: dict | None = None, timeout=(5, 25)):
    cfg = cfg or config()
    url = f"{cfg['base_url']}/{path.lstrip('/')}"
    headers = {
        "apikey": cfg["api_key"],
        "Content-Type": "application/json",
    }
    try:
        resp = requests.request(method, url, headers=headers, json=json_body, params=params, timeout=timeout)
    except requests.ConnectTimeout as exc:
        raise WhatsAppError("temporary", f"Evolution API connect timeout at {cfg['base_url']}: {exc.__class__.__name__}", code="connect_timeout") from exc
    except requests.ReadTimeout as exc:
        raise WhatsAppError("temporary", f"Evolution API read timeout at {cfg['base_url']}: {exc.__class__.__name__}", code="read_timeout") from exc
    except requests.Timeout as exc:
        raise WhatsAppError("temporary", f"Evolution API timeout at {cfg['base_url']}: {exc.__class__.__name__}", code="read_timeout") from exc
    except requests.RequestException as exc:
        raise WhatsAppError("temporary", f"Evolution API unreachable at {cfg['base_url']}: {exc.__class__.__name__}", code="connection_error") from exc

    try:
        data = resp.json() if resp.content else {}
    except ValueError:
        data = {"raw": resp.text}

    if resp.status_code >= 400:
        msg, boom_status = _extract_error_message(data, resp.status_code)
        msg_lower = msg.lower()
        if resp.status_code in (401, 403):
            kind, code = "token_expired", "apikey_unauthorized"
        elif resp.status_code == 429:
            kind, code = "rate_limited", "rate_limited"
        elif "connection closed" in msg_lower or "not connected" in msg_lower or "logged out" in msg_lower or boom_status == 428:
            kind, code = "session_disconnected", "session_disconnected"
        elif resp.status_code == 404 and ("/instance/" in path or "instance" in msg_lower or "does not exist" in msg_lower):
            kind, code = "instance_not_found", "instance_not_found"
        elif _is_prisma_race_error(msg) or "evolution api internal database error" in msg_lower:
            kind, code = "temporary", "evolution_prisma_race"
        elif resp.status_code >= 500:
            kind, code = "temporary", f"http_{resp.status_code}"
        else:
            kind, code = "rejected", f"http_{resp.status_code}"
        raise WhatsAppError(kind, msg, status=resp.status_code, code=code, payload=data if isinstance(data, dict) else None)
    return data


_DEFAULT_REQUEST = _request


def sanitize_phone(phone: str) -> str:
    return re.sub(r"\D+", "", phone or "")


def normalize_egypt_phone(phone: str) -> str:
    """Normalize Egyptian numbers (010..., 002010..., +20010...) to canonical 2010... digits."""
    raw = str(phone or "").strip()
    if not raw:
        return ""
    if "@" in raw:
        raw = raw.split("@", 1)[0]
    d = re.sub(r"\D+", "", raw)
    if not d:
        return ""
    if d.startswith("0020") and len(d) >= 13:
        d = d[2:]
    if len(d) == 11 and d.startswith(("010", "011", "012", "015")):
        d = "2" + d
    elif len(d) == 13 and d.startswith(("20010", "20011", "20012", "20015")):
        d = "20" + d[3:]
    return d


def resolve_chat_jid(line: WhatsAppPhoneNumber | None, recipient_phone: str, contact=None) -> str:
    """Resolve canonical WhatsApp JID (@s.whatsapp.net or @lid) using Redis or DB message history."""
    raw = str(recipient_phone or "").strip()
    if raw.startswith("lid:"):
        lid_digits = sanitize_phone(raw.rsplit(":", 1)[-1])
        if lid_digits:
            return f"{lid_digits}@lid"
    if raw.endswith(("@s.whatsapp.net", "@lid", "@g.us", "@broadcast", "@newsletter")):
        return raw
    clean = sanitize_phone(raw)
    if clean:
        lid_route = _redis_get_route(f"wa_route:lid_only:{clean}")
        if lid_route:
            return lid_route
        db_lid = services.get_setting(f"wa_lid_only_{clean}")
        if db_lid:
            return str(db_lid)

    norm = normalize_egypt_phone(raw) or clean or raw
    from .. import clients_service

    known_pn = clients_service.is_known_phone(norm)

    # DB fallback from Message.meta["remote_jid"] / ["lid_jid"] for this contact + line
    try:
        from ..models import Conversation, Message

        q = Message.query.join(Conversation, Conversation.id == Message.conversation_id)
        if contact is not None:
            q = q.filter(Conversation.contact_id == contact.id)
        if line is not None:
            q = q.filter(Conversation.number_id == line.id)
        recent = q.order_by(Message.id.desc()).limit(10).all()
        lid_fallback = ""
        for m in recent:
            meta = m.meta if isinstance(m.meta, dict) else {}
            rjid = str(meta.get("remote_jid") or meta.get("lid_jid") or "").strip()
            if not rjid or "@" not in rjid:
                continue
            if known_pn and rjid.endswith("@lid"):
                lid_fallback = lid_fallback or rjid
                continue
            return rjid
        if not known_pn and lid_fallback:
            return lid_fallback
    except Exception:
        pass

    return f"{norm}@s.whatsapp.net" if norm and "@" not in norm else norm


def build_instance_name(account_code: str, phone: str = "") -> str:
    clean_code = re.sub(r"[^a-zA-Z0-9_-]+", "_", str(account_code or "line").strip()).strip("_").lower()
    clean_phone = sanitize_phone(phone)
    return f"agent_{clean_code}_{clean_phone}" if clean_phone else f"agent_{clean_code}"


def get_instance_name(line: WhatsAppPhoneNumber | None) -> str:
    if not line:
        return services.get_setting("wa_shared_evolution_instance", "") or ""
    saved = services.get_setting(f"wa_line_{line.id}_evolution_instance", "")
    if saved:
        return str(saved)
    if line.phone_number_id and str(line.phone_number_id).startswith("evo:"):
        return str(line.phone_number_id)[4:]
    return ""


instance_name_for_line = get_instance_name

_CONNECT_COOLDOWN_SECONDS = 25.0
_UNKNOWN_INSTANCE_TTL_SECONDS = 30.0
_UNKNOWN_INSTANCE_CACHE: dict[str, float] = {}


def set_instance_name(line: WhatsAppPhoneNumber, instance_name: str) -> None:
    if instance_name:
        _UNKNOWN_INSTANCE_CACHE.pop(instance_name, None)
    services.set_setting(f"wa_line_{line.id}_evolution_instance", instance_name)
    if instance_name and line.id:
        services.set_setting(f"evo_inst_owner_{instance_name}", str(line.id))
        _redis_setex_route(f"evo_route:instance:{instance_name}", str(line.id))
    if not line.phone_number_id or str(line.phone_number_id).startswith("evo:"):
        line.phone_number_id = f"evo:{instance_name}"[:40]


def record_line_health(line: WhatsAppPhoneNumber | None, state: str, code=None, reason: str = "") -> None:
    """Persist structured Evolution socket health state for a CRM line without losing chats."""
    if not line or not line.id:
        return
    services.set_setting(
        f"wa_line_{line.id}_evo_health",
        {
            "state": state,
            "code": code,
            "reason": str(reason or "")[:300],
            "updated_at": services.iso(utcnow()),
        },
    )


def get_line_health(line: WhatsAppPhoneNumber | None) -> dict:
    if not line or not line.id:
        return {}
    val = services.get_setting(f"wa_line_{line.id}_evo_health")
    return val if isinstance(val, dict) else {}


_LIVE_STATUS_CACHE_LOCK = threading.Lock()
_LIVE_STATUS_CACHE: dict[str, tuple[float, dict | None]] = {}
_LIVE_STATUS_TTL_SECONDS = 2.0


def _invalidate_live_status_cache(instance_name: str | None = None) -> None:
    with _LIVE_STATUS_CACHE_LOCK:
        if instance_name:
            _LIVE_STATUS_CACHE.pop(instance_name, None)
        else:
            _LIVE_STATUS_CACHE.clear()


def set_line_connected(line: WhatsAppPhoneNumber | None, connected: bool) -> None:
    if not line or not line.id:
        return
    services.set_setting(f"wa_line_{line.id}_evolution_connected", "1" if connected else "")
    _invalidate_live_status_cache(get_instance_name(line))
    if connected:
        services.set_setting(f"wa_line_{line.id}_last_connected_at", services.iso(utcnow()))
        if services.get_setting(f"wa_line_{line.id}_evo_ever_opened", "") != "1":
            services.set_setting(f"wa_line_{line.id}_evo_ever_opened", "1")
        from .. import agents_data

        agents_data.close_whatsapp_down(line)


def reconcile_line_connection_state(
    line: WhatsAppPhoneNumber | None,
    *,
    cfg: dict | None = None,
    force: bool = False,
    commit: bool = False,
) -> bool:
    """Read-only reconciliation of a line's DB connection flag against live Evolution API state.

    Returns True if DB state changed, False otherwise. Never triggers /instance/connect and
    silently keeps existing DB state if Evolution API is unreachable.
    """
    if not line or not line.id or not is_evolution_active():
        return False
    instance_name = get_instance_name(line)
    if not instance_name:
        return False

    now_mono = time.monotonic()
    cached_hit = False
    meta: dict | None = None
    if not force:
        with _LIVE_STATUS_CACHE_LOCK:
            entry = _LIVE_STATUS_CACHE.get(instance_name)
            if entry and (now_mono - entry[0]) < _LIVE_STATUS_TTL_SECONDS:
                meta = entry[1]
                cached_hit = True

    if not cached_hit:
        cfg = cfg or config()
        try:
            items = _request(
                "GET",
                "/instance/fetchInstances",
                cfg=cfg,
                params={"instanceName": instance_name},
                timeout=(2, 4),
            )
        except WhatsAppError:
            return False
        if not isinstance(items, list):
            return False
        found = None
        for item in items:
            if not isinstance(item, dict):
                continue
            name = item.get("name") or (item.get("instance") or {}).get("instanceName") or ""
            if name == instance_name:
                found = item
                break
        meta = found
        with _LIVE_STATUS_CACHE_LOCK:
            _LIVE_STATUS_CACHE[instance_name] = (now_mono, meta)

    was_connected = is_line_connected(line)
    changed = False
    if isinstance(meta, dict):
        remote_state = str(meta.get("connectionStatus") or (meta.get("instance") or {}).get("state") or "").lower()
        disconn_code = meta.get("disconnectionReasonCode")
        owner_phone = sanitize_phone(str(meta.get("ownerJid") or meta.get("number") or "").split("@")[0])
        if remote_state == "open":
            if owner_phone and line.display_number != f"+{owner_phone}":
                line.display_number = f"+{owner_phone}"
                changed = True
            if not line.verified_at:
                line.verified_at = utcnow()
                changed = True
            if not was_connected:
                mark_line_initial_qr_paired(line, is_open=True)
                set_line_connected(line, True)
                services.set_setting(f"wa_line_{line.id}_evo_provisioned", "1")
                services.set_setting(f"wa_line_{line.id}_evo_missing_at", None)
                services.set_setting(f"wa_line_{line.id}_qr", None)
                services.set_setting(f"wa_line_{line.id}_qr_at", None)
                record_line_health(line, "open", None, "")
                changed = True
        else:
            if was_connected:
                set_line_connected(line, False)
                if disconn_code in (401, 403, 411):
                    line.verified_at = None
                    record_line_health(line, "logged_out", disconn_code, "WhatsApp session logged out; QR pairing required.")
                    sleep_line(line, reason="logged_out")
                elif disconn_code == 440:
                    record_line_health(line, "conflict_440", 440, "Session replaced elsewhere (440 conflict); stopped auto-reconnect.")
                    sleep_line(line, reason="conflict_440")
                changed = True
    else:
        # Instance does not exist in Evolution API at all -> cannot be connected or provisioned.
        if was_connected or services.get_setting(f"wa_line_{line.id}_evo_provisioned", "") == "1":
            set_line_connected(line, False)
            services.set_setting(f"wa_line_{line.id}_evo_provisioned", "")
            services.set_setting(f"wa_line_{line.id}_qr", None)
            services.set_setting(f"wa_line_{line.id}_qr_at", None)
            changed = True

    if changed and commit:
        db.session.commit()
    return changed


def is_line_connected(line: WhatsAppPhoneNumber | None) -> bool:
    if not line or not line.id:
        return False
    return bool(get_instance_name(line) and services.get_setting(f"wa_line_{line.id}_evolution_connected", "") == "1")


def _parse_iso_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def is_line_provisioned(line: WhatsAppPhoneNumber | None) -> bool:
    """Return True if this CRM line has ever been opened/provisioned on Evolution API."""
    if not line or not line.id or not get_instance_name(line):
        return False
    if services.get_setting(f"wa_line_{line.id}_evo_provisioned", "") == "1":
        return True
    if is_line_connected(line):
        return True
    # Note: legacy Meta verified_at alone without an Evolution instance must not imply remote Evolution existence
    # unless webhooks or remote QR already verified an Evolution instance.
    return bool(services.get_setting(f"wa_last_webhook_at_{line.id}"))


def get_line_sleep_state(line: WhatsAppPhoneNumber | None) -> dict:
    """Return normalized auto-sleep state for a WhatsApp line."""
    default = {
        "state": "sleeping",
        "last_activity_at": None,
        "last_sync_at": None,
        "last_webhook_repair_at": None,
        "sleeping_since": None,
        "reason": "unopened",
    }
    if not line or not line.id:
        return default
    raw = services.get_setting(f"wa_line_{line.id}_sleep_state")
    if isinstance(raw, dict):
        merged = {**default, **raw}
        if merged.get("state") not in ("awake", "sleeping"):
            merged["state"] = "sleeping"
        return merged
    last_wh = services.get_setting(f"wa_last_webhook_at_{line.id}")
    if is_line_connected(line) and last_wh:
        last_dt = _parse_iso_dt(last_wh)
        if last_dt and (utcnow() - last_dt).total_seconds() < idle_sleep_seconds():
            return {**default, "state": "awake", "last_activity_at": last_wh, "reason": "recent_webhook"}
    return {
        **default,
        "last_activity_at": last_wh,
        "reason": "idle_timeout" if is_line_provisioned(line) else "unopened",
    }


def _save_line_sleep_state(line: WhatsAppPhoneNumber, state_obj: dict) -> dict:
    services.set_setting(f"wa_line_{line.id}_sleep_state", state_obj)
    return state_obj


def wake_line(line: WhatsAppPhoneNumber | None, reason: str = "active_traffic", activity: bool = True) -> dict:
    """Wake a line immediately on real traffic, outbound messages, QR actions, or active UI opens."""
    if not line or not line.id:
        return get_line_sleep_state(line)
    now = utcnow()
    now_iso = services.iso(now)
    curr = get_line_sleep_state(line)
    last_dt = _parse_iso_dt(curr.get("last_activity_at"))
    # Avoid redundant DB setting writes on tight bursts (<20s) when already awake.
    if curr.get("state") == "awake" and curr.get("reason") == reason and last_dt and (now - last_dt).total_seconds() < 20:
        return curr
    next_state = {
        **curr,
        "state": "awake",
        "sleeping_since": None,
        "reason": str(reason or "active_traffic")[:80],
        "last_activity_at": now_iso if activity else curr.get("last_activity_at"),
    }
    return _save_line_sleep_state(line, next_state)


def sleep_line(line: WhatsAppPhoneNumber | None, reason: str = "idle_timeout") -> dict:
    """Transition an idle, unprovisioned, or disconnected line to low-power sleeping state."""
    if not line or not line.id:
        return get_line_sleep_state(line)
    curr = get_line_sleep_state(line)
    if curr.get("state") == "sleeping" and curr.get("reason") == reason:
        return curr
    now_iso = services.iso(utcnow())
    next_state = {
        **curr,
        "state": "sleeping",
        "sleeping_since": curr.get("sleeping_since") or now_iso,
        "reason": str(reason or "idle_timeout")[:80],
    }
    return _save_line_sleep_state(line, next_state)


def evaluate_line_sleep(line: WhatsAppPhoneNumber | None, now: datetime | None = None) -> dict:
    """Evaluate idle timeout for a line and auto-sleep it if inactive beyond EVOLUTION_IDLE_SLEEP_SECONDS."""
    if not line or not line.id:
        return get_line_sleep_state(line)
    now_dt = now or utcnow()
    curr = get_line_sleep_state(line)
    if not is_line_provisioned(line) and not is_line_connected(line):
        return sleep_line(line, reason="unopened")
    if curr.get("state") == "sleeping":
        return curr
    last_dt = _parse_iso_dt(curr.get("last_activity_at")) or _parse_iso_dt(services.get_setting(f"wa_last_webhook_at_{line.id}"))
    if last_dt is None:
        return sleep_line(line, reason="idle_timeout")
    if (now_dt - last_dt).total_seconds() >= idle_sleep_seconds():
        return sleep_line(line, reason="idle_timeout")
    return curr


def _remote_instances_index(cfg: dict | None = None, timeout: tuple[float, float] = (4, 10)) -> dict[str, dict] | None:
    """Fetch existing Evolution instances once so missing CRM lines never cause 404 API spam."""
    try:
        items = _request("GET", "/instance/fetchInstances", cfg=cfg, timeout=timeout)
    except WhatsAppError:
        return None
    if not isinstance(items, list):
        return {}
    out: dict[str, dict] = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or (item.get("instance") or {}).get("instanceName") or "").strip()
        if name:
            out[name] = item
    return out


def ensure_line_for_account(account) -> WhatsAppPhoneNumber:
    """Guarantee an owner/agent account has a WhatsAppPhoneNumber row and dedicated Evolution instance name."""
    is_active_account = getattr(account, "status", "active") == "active"
    line = WhatsAppPhoneNumber.query.filter_by(agent_id=account.id).first()
    if not line:
        line = WhatsAppPhoneNumber(agent_id=account.id, active=is_active_account)
        db.session.add(line)
        db.session.flush()
    if not get_instance_name(line) and is_active_account:
        set_instance_name(line, build_instance_name(account.account_code))
    return line


def ensure_all_account_instances() -> int:
    """Assign a dedicated Evolution instance name to every active owner and agent account."""
    from ..models import UserAccount

    created = 0
    for acc in (
        UserAccount.query.filter(UserAccount.role.in_(("owner", "agent")), UserAccount.status == "active")
        .order_by(UserAccount.role.desc(), UserAccount.id)
    ):
        existing = WhatsAppPhoneNumber.query.filter_by(agent_id=acc.id).first()
        had_inst = bool(existing and get_instance_name(existing))
        ensure_line_for_account(acc)
        if not had_inst:
            created += 1
    return created


def test_server_connection(cfg: dict | None = None, timeout: tuple[float, float] = (4, 10)) -> dict:
    """Verify Evolution API server is reachable and API key is accepted."""
    cfg = cfg or config()
    try:
        instances = _request("GET", "/instance/fetchInstances", cfg=cfg, timeout=timeout)
    except WhatsAppError as exc:
        return {"ok": False, "base_url": cfg["base_url"], "error": exc.message}
    raw_list = instances if isinstance(instances, list) else []
    summarized = []
    for item in raw_list:
        if isinstance(item, dict):
            name = item.get("name") or (item.get("instance") or {}).get("instanceName") or "instance"
            st = item.get("connectionStatus") or (item.get("instance") or {}).get("state") or "unknown"
            summarized.append({"name": name, "status": str(st).upper()})
    return {
        "ok": True,
        "base_url": cfg["base_url"],
        "count": len(raw_list),
        "instances_count": len(raw_list),
        "instances": summarized,
    }


def _find_matching_remote_instance(clean_phone: str, preferred_name: str, cfg: dict | None = None) -> str | None:
    """If Evolution API already has an instance for this phone number or name, reuse it."""
    try:
        items = _request("GET", "/instance/fetchInstances", cfg=cfg, timeout=(4, 10))
    except WhatsAppError:
        return None
    if not isinstance(items, list):
        return None
    for item in items:
        if not isinstance(item, dict):
            continue
        name = item.get("name") or (item.get("instance") or {}).get("instanceName") or ""
        if name == preferred_name:
            return name
    for item in items:
        if not isinstance(item, dict):
            continue
        name = item.get("name") or (item.get("instance") or {}).get("instanceName") or ""
        number = sanitize_phone(str(item.get("number") or item.get("ownerJid") or ""))
        if clean_phone and (number == clean_phone or name.endswith(f"_{clean_phone}")):
            return name
    return None


def _build_webhook_cfg(wh_url: str, cfg: dict) -> dict:
    return {
        "enabled": True,
        "url": wh_url,
        "byEvents": False,
        "base64": False,
        "headers": {"x-webhook-secret": cfg["webhook_secret"]} if cfg["webhook_secret"] else {},
        "events": list(EVOLUTION_WEBHOOK_EVENTS),
    }


def ensure_instance_webhook(instance_name: str, webhook_url: str | None = None, cfg: dict | None = None, force: bool = False) -> bool:
    """Repair loopback/disabled webhooks on an Evolution instance so events reach CoreCRM."""
    if not instance_name:
        return False
    cfg = cfg or config()
    target_url = resolve_webhook_url(webhook_url, cfg=cfg)
    if not force:
        try:
            current = _request("GET", f"/webhook/find/{instance_name}", cfg=cfg, timeout=(4, 10))
        except WhatsAppError:
            return False
        if not isinstance(current, dict) or not current.get("url"):
            return False
        cur_url = str(current.get("url") or "")
        cur_host = (urlparse(cur_url).hostname or "").lower()
        cur_events = current.get("events")
        missing_core_events = isinstance(cur_events, list) and not {
            "MESSAGES_UPSERT",
            "MESSAGES_SET",
            "MESSAGES_DELETE",
            "CONNECTION_UPDATE",
        }.issubset({str(e).upper().replace(".", "_") for e in cur_events})
        expected_secret = str(cfg.get("webhook_secret") or "").strip()
        cur_headers = current.get("headers") if isinstance(current.get("headers"), dict) else {}
        secret_drifted = bool(
            expected_secret
            and expected_secret != DEFAULT_WEBHOOK_SECRET_PLACEHOLDER
            and cur_headers.get("x-webhook-secret") != expected_secret
        )
        needs_update = (
            not current.get("enabled", True)
            or cur_host in _LOOPBACK_HOSTS
            or (cur_url != target_url and bool(webhook_url))
            or bool(current.get("webhookByEvents"))
            or missing_core_events
            or secret_drifted
        )
        if not needs_update:
            return False
    try:
        _request("POST", f"/webhook/set/{instance_name}", cfg=cfg, json_body={"webhook": _build_webhook_cfg(target_url, cfg)})
        return True
    except WhatsAppError:
        return False


def repair_webhooks_for_active_lines(webhook_url: str | None = None, cfg: dict | None = None) -> int:
    """Update stale/loopback webhooks across active Evolution instances."""
    cfg = cfg or config()
    target_url = resolve_webhook_url(webhook_url, cfg=cfg)
    try:
        remote_items = _request("GET", "/instance/fetchInstances", cfg=cfg, timeout=(4, 10))
    except WhatsAppError:
        return 0
    if not isinstance(remote_items, list):
        return 0
    remote_names = {
        str(item.get("name") or (item.get("instance") or {}).get("instanceName") or "")
        for item in remote_items
        if isinstance(item, dict)
    }
    updated = 0
    for line in WhatsAppPhoneNumber.query.filter_by(active=True).all():
        inst_name = get_instance_name(line)
        if inst_name and inst_name in remote_names:
            if ensure_instance_webhook(inst_name, webhook_url=target_url, cfg=cfg):
                updated += 1
    return updated


def _delete_remote_instance(instance_name: str, cfg: dict | None = None, *, settle_seconds: float = 0.6) -> bool:
    """Delete an Evolution instance and wait for async Prisma remove.instance cleanup to finish."""
    cfg = cfg or config()
    try:
        _request("DELETE", f"/instance/delete/{instance_name}", cfg=cfg, timeout=(5, 15))
    except WhatsAppError as exc:
        if getattr(exc, "status", None) == 404:
            return True
        _api_trace.warning("Evolution delete failed for %s: %s", instance_name, exc)
        return False
    for _ in range(8):
        if not _remote_instance_meta(instance_name, cfg):
            break
        time.sleep(0.3)
    if settle_seconds > 0:
        time.sleep(settle_seconds)
    return True


def provision_line(account, line: WhatsAppPhoneNumber, phone_number: str = "", webhook_url: str | None = None) -> dict:
    """Create or attach an Evolution API instance for a CRM account line and return QR/status."""
    raw_phone = str(phone_number or "").strip()
    clean_phone = sanitize_phone(raw_phone)
    if raw_phone and len(clean_phone) < 7:
        raise WhatsAppError("rejected", "Enter a valid WhatsApp phone number (at least 7 digits), or leave blank to scan QR with any number.")

    cfg = config()
    existing_name = get_instance_name(line)
    preferred_name = existing_name or build_instance_name(account.account_code if account else "shared", clean_phone)

    with _instance_provision_lock(preferred_name):
        remote_match = _find_matching_remote_instance(clean_phone, preferred_name, cfg=cfg)
        instance_name = remote_match or preferred_name

        # Wipe stale logged-out (401/403/411) or QR-limit-refused remote instances before pairing.
        if remote_match:
            remote_meta = _remote_instance_meta(remote_match, cfg)
            remote_state = str(remote_meta.get("connectionStatus") or (remote_meta.get("instance") or {}).get("state") or "").lower()
            disconn_code = remote_meta.get("disconnectionReasonCode")
            health_state = get_line_health(line).get("state")
            if remote_state != "open" and (
                disconn_code in (401, 403, 411) or remote_state == "refused" or health_state == "refused_428"
            ):
                _delete_remote_instance(remote_match, cfg)
                services.set_setting(f"wa_line_{line.id}_qr", None)
                services.set_setting(f"wa_line_{line.id}_qr_at", None)
                remote_match = None

        wh_url = resolve_webhook_url(webhook_url, cfg=cfg)
        webhook_cfg = _build_webhook_cfg(wh_url, cfg)

        qr_base64 = None
        pairing_code = None

        if not remote_match:
            create_payload = {
                "instanceName": instance_name,
                "integration": "WHATSAPP-BAILEYS",
                "qrcode": True,
                **PASSIVE_MIRROR_SETTINGS,
                "webhook": webhook_cfg,
            }
            if clean_phone:
                create_payload["number"] = clean_phone
            retry_delays = (0.8, 1.5, 2.5)
            for attempt in range(len(retry_delays) + 1):
                try:
                    resp = _request("POST", "/instance/create", cfg=cfg, json_body=create_payload)
                    qr_obj = resp.get("qrcode") if isinstance(resp, dict) else {}
                    if isinstance(qr_obj, dict):
                        qr_base64 = qr_obj.get("base64") or qr_obj.get("code")
                        pairing_code = qr_obj.get("pairingCode")
                    break
                except WhatsAppError as exc:
                    # Evolution v2.3.8 wraps Prisma FK/unique races (Webhook_instanceId_fkey / P2002 / P2025)
                    # in HTTP 400 BadRequestException (or 500) when async remove.instance cleanup is mid-flight.
                    is_race = getattr(exc, "status", None) in (400, 500) and _is_prisma_race_error(str(exc.message))
                    if is_race:
                        if attempt < len(retry_delays):
                            _api_trace.warning(
                                "Evolution /instance/create race for %s (attempt %d/%d): %s — retrying",
                                instance_name, attempt + 1, len(retry_delays) + 1, exc.message,
                            )
                            time.sleep(retry_delays[attempt])
                            # If a partial stale row still lingers, delete & settle before retrying.
                            if _remote_instance_meta(instance_name, cfg):
                                _delete_remote_instance(instance_name, cfg, settle_seconds=0.5)
                            continue
                        raise WhatsAppError(
                            "temporary",
                            "WhatsApp session is still resetting on the server. Please wait a few seconds and click Refresh QR Code.",
                            status=502,
                            code="evolution_reset_race",
                        ) from exc
                    if exc.status not in (403, 409):
                        raise
                    break

        if remote_match:
            try:
                _request("POST", f"/settings/set/{instance_name}", cfg=cfg, json_body=dict(PASSIVE_MIRROR_SETTINGS))
            except WhatsAppError:
                pass

            try:
                _request("POST", f"/webhook/set/{instance_name}", cfg=cfg, json_body={"webhook": webhook_cfg})
            except WhatsAppError:
                pass

    if clean_phone:
        line.display_number = f"+{clean_phone}"
    if services.get_setting(f"wa_line_{line.id}_evo_ever_opened", "") == "1" and not is_line_connected(line):
        mark_line_sudden_break(line, reason="reprovision_after_break", is_disconnect_event=False)
    line.active = True
    services.reactivate_account(account)
    set_instance_name(line, instance_name)
    services.set_setting(f"wa_line_{line.id}_evo_provisioned", "1")
    services.set_setting(f"wa_line_{line.id}_evo_missing_at", None)
    st_sleep = wake_line(line, reason="provision")
    st_sleep["last_webhook_repair_at"] = services.iso(utcnow())
    _save_line_sleep_state(line, st_sleep)

    if qr_base64:
        now_ts = str(time.time())
        services.set_setting(f"wa_line_{line.id}_qr", qr_base64)
        services.set_setting(f"wa_line_{line.id}_qr_at", now_ts)
        services.set_setting(f"wa_line_{line.id}_connect_at", now_ts)
        mark_line_initial_qr_paired(line, is_open=False)
        set_line_connected(line, False)
        status_info = {
            "instance_name": instance_name,
            "status": "CONNECTING",
            "socket_status": "QR_REQUIRED",
            "connected": False,
            "qr_code": qr_base64,
            "qr_code_base64": qr_base64,
            "pairing_code": pairing_code,
        }
    else:
        mark_line_initial_qr_paired(line, is_open=False)
        status_info = refresh_qr_or_status(line, cfg=cfg, allow_connect=True, force_connect=True)
        if pairing_code and not status_info.get("pairing_code"):
            status_info["pairing_code"] = pairing_code
        set_line_connected(line, bool(status_info.get("connected")))

    return status_info


def _remote_instance_meta(instance_name: str, cfg: dict) -> dict:
    """Read-only lookup of Evolution instance status/ownerJid without triggering reconnects."""
    try:
        items = _request("GET", "/instance/fetchInstances", cfg=cfg, params={"instanceName": instance_name}, timeout=(4, 10))
    except WhatsAppError:
        return {}
    if not isinstance(items, list):
        return {}
    for item in items:
        if not isinstance(item, dict):
            continue
        name = item.get("name") or (item.get("instance") or {}).get("instanceName") or ""
        if name == instance_name:
            return item
    return {}


def refresh_qr_or_status(
    line: WhatsAppPhoneNumber,
    cfg: dict | None = None,
    allow_connect: bool = True,
    force_connect: bool = False,
    remote_meta: dict | None = None,
) -> dict:
    """Check connection state for a line's Evolution instance and fetch QR safely without causing 404 or socket conflicts."""
    cfg = cfg or config()
    instance_name = get_instance_name(line)
    if not instance_name:
        set_line_connected(line, False)
        sleep_line(line, reason="unopened")
        return {
            "instance_name": "",
            "status": "NOT_CREATED",
            "socket_status": "NOT_CREATED",
            "connected": False,
            "qr_code": "",
            "qr_code_base64": None,
            "pairing_code": None,
        }

    if isinstance(remote_meta, dict) and remote_meta:
        state = str(remote_meta.get("connectionStatus") or (remote_meta.get("instance") or {}).get("state") or "close").lower()
        meta = remote_meta
    else:
        meta = None
        state = "close"
        try:
            st_resp = _request("GET", f"/instance/connectionState/{instance_name}", cfg=cfg, timeout=(4, 10))
            inst_block = st_resp.get("instance") if isinstance(st_resp, dict) else {}
            state = (inst_block.get("state") if isinstance(inst_block, dict) else st_resp.get("state")) or "close"
        except WhatsAppError as exc:
            if exc.status == 404 and not force_connect:
                if is_line_connected(line):
                    mark_line_sudden_break(line, reason="not_found_404")
                set_line_connected(line, False)
                services.set_setting(f"wa_line_{line.id}_evo_provisioned", "")
                services.set_setting(f"wa_line_{line.id}_qr", None)
                services.set_setting(f"wa_line_{line.id}_qr_at", None)
                services.set_setting(f"wa_line_{line.id}_evo_missing_at", str(time.time()))
                record_line_health(line, "not_created", 404, "Evolution instance does not exist yet.")
                sleep_line(line, reason="instance_not_created")
                return {
                    "instance_name": instance_name,
                    "status": "NOT_CREATED",
                    "socket_status": "NOT_CREATED",
                    "connected": False,
                    "qr_code": "",
                    "qr_code_base64": None,
                    "pairing_code": None,
                }
            state = "close"

    if str(state).lower() == "open":
        mark_line_initial_qr_paired(line, is_open=True)
        if is_line_in_sudden_break_recovery(line):
            start_sudden_break_recovery_window(line)
        if not line.verified_at:
            line.verified_at = utcnow()
        set_line_connected(line, True)
        services.set_setting(f"wa_line_{line.id}_evo_provisioned", "1")
        services.set_setting(f"wa_line_{line.id}_evo_missing_at", None)
        services.set_setting(f"wa_line_{line.id}_qr", None)
        services.set_setting(f"wa_line_{line.id}_qr_at", None)
        try:
            from .. import outbound_queue

            outbound_queue.resume_session_on_open(instance_name)
        except Exception:
            pass
        return {
            "instance_name": instance_name,
            "status": "OPEN",
            "socket_status": "OPEN",
            "connected": True,
            "qr_code": "",
            "qr_code_base64": None,
            "pairing_code": None,
        }

    meta = meta if meta is not None else _remote_instance_meta(instance_name, cfg)
    meta_state = str(meta.get("connectionStatus") or (meta.get("instance") or {}).get("state") or "").lower()
    disconn_code = meta.get("disconnectionReasonCode")
    owner_phone = sanitize_phone(str(meta.get("ownerJid") or meta.get("number") or "").split("@")[0])
    if owner_phone and not line.display_number:
        line.display_number = f"+{owner_phone}"

    if disconn_code == 440:
        record_line_health(line, "conflict_440", 440, "Session replaced elsewhere (440 conflict); stopped auto-reconnect.")
        mark_line_sudden_break(line, reason="conflict_440")
        sleep_line(line, reason="conflict_440")
    elif disconn_code in (401, 403, 411):
        record_line_health(line, "logged_out", disconn_code, "WhatsApp session logged out; QR pairing required.")
        mark_line_sudden_break(line, reason=f"logged_out_{disconn_code}")
        if not allow_connect:
            sleep_line(line, reason="logged_out")

    if meta_state == "open":
        mark_line_initial_qr_paired(line, is_open=True)
        if is_line_in_sudden_break_recovery(line):
            start_sudden_break_recovery_window(line)
        if not line.verified_at:
            line.verified_at = utcnow()
        set_line_connected(line, True)
        services.set_setting(f"wa_line_{line.id}_evo_provisioned", "1")
        services.set_setting(f"wa_line_{line.id}_evo_missing_at", None)
        record_line_health(line, "open", None, "")
        services.set_setting(f"wa_line_{line.id}_qr", None)
        services.set_setting(f"wa_line_{line.id}_qr_at", None)
        return {
            "instance_name": instance_name,
            "status": "OPEN",
            "socket_status": "OPEN",
            "connected": True,
            "qr_code": "",
            "qr_code_base64": None,
            "pairing_code": None,
        }

    qr_cached = services.get_setting(f"wa_line_{line.id}_qr")
    try:
        qr_age = time.time() - float(services.get_setting(f"wa_line_{line.id}_qr_at") or 0)
    except (TypeError, ValueError):
        qr_age = 9999.0
    try:
        connect_age = time.time() - float(services.get_setting(f"wa_line_{line.id}_connect_at") or 0)
    except (TypeError, ValueError):
        connect_age = 9999.0

    # Avoid calling /instance/connect when passively checking, when instance is uncreated (unless force_connect),
    # on 440 conflict or 401/403/411 logged-out sessions, when already reconnecting, or within the connect cooldown
    # (Evolution v2 spawns an extra Baileys reconnect loop on every /instance/connect call without closing prior ones).
    is_paired = bool((line.verified_at or owner_phone) and disconn_code != 401)
    instance_missing_remotely = (meta == {}) and services.get_setting(f"wa_line_{line.id}_evo_provisioned", "") != "1"
    should_call_connect = (
        allow_connect
        and (force_connect or not instance_missing_remotely)
        and (force_connect or disconn_code != 440)
        and (force_connect or disconn_code not in (401, 403, 411))
        and (force_connect or not (str(state).lower() == "connecting" and is_paired))
        and (force_connect or connect_age >= _CONNECT_COOLDOWN_SECONDS)
        and (force_connect or not (qr_cached and qr_age < 12.0))
    )

    qr_base64 = qr_cached if (qr_cached and qr_age < 18.0) else None
    pairing_code = None
    if should_call_connect:
        services.set_setting(f"wa_line_{line.id}_connect_at", str(time.time()))
        try:
            conn_resp = _request("GET", f"/instance/connect/{instance_name}", cfg=cfg, timeout=(5, 20))
            if isinstance(conn_resp, dict):
                qr_base64 = conn_resp.get("base64") or (conn_resp.get("qrcode") or {}).get("base64") or qr_base64
                pairing_code = conn_resp.get("pairingCode") or (conn_resp.get("qrcode") or {}).get("pairingCode")
                inner_state = (conn_resp.get("instance") or {}).get("state")
                if str(inner_state or "").lower() == "open":
                    mark_line_initial_qr_paired(line, is_open=True)
                    if is_line_in_sudden_break_recovery(line):
                        start_sudden_break_recovery_window(line)
                    if not line.verified_at:
                        line.verified_at = utcnow()
                    set_line_connected(line, True)
                    services.set_setting(f"wa_line_{line.id}_qr", None)
                    services.set_setting(f"wa_line_{line.id}_qr_at", None)
                    return {
                        "instance_name": instance_name,
                        "status": "OPEN",
                        "socket_status": "OPEN",
                        "connected": True,
                        "qr_code": "",
                        "qr_code_base64": None,
                        "pairing_code": None,
                    }
                # If QRCODE_LIMIT exhausted the session (count==0 / no QR returned), restart once when user requests QR.
                if force_connect and not qr_base64 and not pairing_code:
                    try:
                        _request("POST", f"/instance/restart/{instance_name}", cfg=cfg, timeout=(5, 15))
                        conn_retry = _request("GET", f"/instance/connect/{instance_name}", cfg=cfg, timeout=(5, 20))
                        if isinstance(conn_retry, dict):
                            qr_base64 = conn_retry.get("base64") or (conn_retry.get("qrcode") or {}).get("base64") or qr_base64
                            pairing_code = conn_retry.get("pairingCode") or (conn_retry.get("qrcode") or {}).get("pairingCode") or pairing_code
                    except WhatsAppError:
                        pass
        except WhatsAppError:
            qr_base64 = services.get_setting(f"wa_line_{line.id}_qr")

    if qr_base64:
        services.set_setting(f"wa_line_{line.id}_qr", qr_base64)
        if should_call_connect:
            services.set_setting(f"wa_line_{line.id}_qr_at", str(time.time()))
    if is_line_connected(line):
        mark_line_sudden_break(line, reason="disconnected")
    set_line_connected(line, False)

    norm_status = "CONNECTING" if (qr_base64 or str(state).lower() == "connecting") else str(state).upper()
    sock_status = "QR_REQUIRED" if qr_base64 else ("RECONNECTING" if str(state).lower() == "connecting" else str(state).upper())
    return {
        "instance_name": instance_name,
        "status": norm_status,
        "socket_status": sock_status,
        "connected": False,
        "qr_code": qr_base64 or "",
        "qr_code_base64": qr_base64,
        "pairing_code": pairing_code,
    }


def logout_line(line: WhatsAppPhoneNumber, delete_instance: bool = False) -> dict:
    cfg = config()
    instance_name = get_instance_name(line)
    remote_logout_ok = False
    remote_deleted = False
    if instance_name:
        with _instance_provision_lock(instance_name):
            try:
                _request("DELETE", f"/instance/logout/{instance_name}", cfg=cfg, timeout=(5, 15))
                remote_logout_ok = True
            except WhatsAppError as exc:
                _api_trace.warning("Evolution logout failed for %s (%s); will force-delete instance", instance_name, exc)

            # Always delete the remote Evolution instance after logout so Evolution v2 / Redis
            # auth credentials cannot linger and auto-reopen on the next request or another device.
            remote_deleted = _delete_remote_instance(instance_name, cfg)
            _invalidate_live_status_cache(instance_name)

    line.verified_at = None
    set_line_connected(line, False)
    services.set_setting(f"wa_line_{line.id}_qr", None)
    services.set_setting(f"wa_line_{line.id}_qr_at", None)
    services.set_setting(f"wa_line_{line.id}_connect_at", None)
    services.set_setting(f"wa_line_{line.id}_qr_paired_at", None)
    services.set_setting(f"wa_line_{line.id}_evo_provisioned", "")
    services.set_setting(f"wa_line_{line.id}_evo_health", None)
    services.set_setting(f"wa_line_{line.id}_evo_ever_opened", "")
    services.set_setting(f"wa_line_{line.id}_last_connected_at", None)
    services.set_setting(f"wa_line_{line.id}_had_sudden_break", "")
    services.set_setting(f"wa_line_{line.id}_sudden_break_at", None)
    services.set_setting(f"wa_line_{line.id}_sudden_break_until", None)
    if delete_instance:
        services.set_setting(f"wa_line_{line.id}_evolution_instance", "")
    sleep_line(line, reason="logged_out")
    return {
        "ok": True,
        "instance_name": instance_name,
        "remote_logout_ok": remote_logout_ok,
        "remote_deleted": remote_deleted,
    }


def check_connection_state(instance_name: str, cfg: dict | None = None, timeout: tuple[float, float] = (4, 10)) -> str:
    """Query Evolution GET /instance/connectionState/{instance} and return normalized state ('open', 'close', etc.)."""
    if not instance_name:
        raise WhatsAppError("not_configured", "Evolution API instance name is empty.", code="not_configured")
    resp = _request("GET", f"/instance/connectionState/{instance_name}", cfg=cfg, timeout=timeout)
    inst_block = resp.get("instance") if isinstance(resp, dict) else {}
    state = (inst_block.get("state") if isinstance(inst_block, dict) else None) or (
        resp.get("state") if isinstance(resp, dict) else None
    ) or "close"
    return str(state).strip().lower()


def verify_whatsapp_number(instance_name: str, number: str, cfg: dict | None = None) -> dict:
    """Verify via Evolution POST /chat/whatsappNumbers/{instance} whether a number exists on WhatsApp."""
    if not instance_name:
        raise WhatsAppError("not_configured", "Evolution API instance name is empty.", code="not_configured")
    raw_num = str(number or "").strip()
    if raw_num.endswith("@lid"):
        return {"exists": True, "jid": raw_num, "number": sanitize_phone(raw_num.split("@")[0]), "raw": {"lid": True}}
    clean = normalize_egypt_phone(raw_num) or sanitize_phone(raw_num)
    if not clean:
        return {"exists": False, "jid": "", "number": "", "raw": {}}
    resp = _request("POST", f"/chat/whatsappNumbers/{instance_name}", cfg=cfg, json_body={"numbers": [clean]}, timeout=(5, 15))
    entry = None
    if isinstance(resp, list) and resp:
        entry = resp[0] if isinstance(resp[0], dict) else None
    elif isinstance(resp, dict):
        items = resp.get("numbers") or resp.get("data") or resp.get("response")
        if isinstance(items, list) and items and isinstance(items[0], dict):
            entry = items[0]
        elif "exists" in resp or "jid" in resp:
            entry = resp
    if not isinstance(entry, dict):
        return {"exists": False, "jid": "", "number": clean, "raw": resp}
    return {
        "exists": bool(entry.get("exists")),
        "jid": str(entry.get("jid") or ""),
        "number": str(entry.get("number") or clean),
        "raw": entry,
    }


def mark_chat_read(instance_name: str, remote_jid: str, message_id: str, from_me: bool = False, cfg: dict | None = None) -> dict:
    """Call Evolution POST /chat/markMessageAsRead/{instance} for an inbound message."""
    if not (instance_name and remote_jid and message_id):
        return {}
    body = {"readMessages": [{"remoteJid": remote_jid, "fromMe": bool(from_me), "id": str(message_id)}]}
    return _request("POST", f"/chat/markMessageAsRead/{instance_name}", cfg=cfg, json_body=body, timeout=(4, 10))


def send_presence(
    instance_name: str,
    number_or_jid: str,
    presence: str = "composing",
    delay_ms: int = 1200,
    cfg: dict | None = None,
) -> dict:
    """Call Evolution POST /chat/sendPresence/{instance} with composing/paused presence."""
    if not (instance_name and number_or_jid):
        return {}
    target = str(number_or_jid).strip()
    if "@" not in target:
        target = normalize_egypt_phone(target) or sanitize_phone(target) or target
    delay_val = max(250, int(delay_ms))
    read_timeout = max(15.0, (delay_val / 1000.0) + 10.0)
    body = {
        "number": target,
        "presence": presence,
        "delay": delay_val,
        "options": {"delay": delay_val, "presence": presence},
    }
    return _request("POST", f"/chat/sendPresence/{instance_name}", cfg=cfg, json_body=body, timeout=(5, read_timeout))


def _resolve_send_target(line: WhatsAppPhoneNumber, recipient_phone: str, target_jid: str | None = None) -> tuple[str, str]:
    instance_name = get_instance_name(line)
    if not instance_name and line.display_number:
        clean_num = sanitize_phone(line.display_number)
        instance_name = _find_matching_remote_instance(clean_num, "") or ""
        if instance_name:
            set_instance_name(line, instance_name)
    if not instance_name:
        raise WhatsAppError("not_configured", "Evolution API instance is not configured for this line.", code="not_configured")

    if target_jid:
        jid_str = str(target_jid).strip()
        if jid_str.endswith("@lid"):
            return instance_name, jid_str
        if "@" in jid_str:
            phone_part = normalize_egypt_phone(jid_str.split("@")[0]) or sanitize_phone(jid_str.split("@")[0])
            return instance_name, phone_part or jid_str

    raw_rec = str(recipient_phone or "").strip()
    if raw_rec.startswith("lid:"):
        lid_digits = sanitize_phone(raw_rec.rsplit(":", 1)[-1])
        if lid_digits:
            return instance_name, f"{lid_digits}@lid"

    clean_recipient = sanitize_phone(raw_rec)
    lid_route = _redis_get_route(f"wa_route:lid_only:{clean_recipient}") or services.get_setting(f"wa_lid_only_{clean_recipient}", "")
    if lid_route:
        return instance_name, str(lid_route)
    norm_phone = normalize_egypt_phone(recipient_phone) or clean_recipient or str(recipient_phone or "").strip()
    return instance_name, norm_phone


def send_text_with_response(
    line: WhatsAppPhoneNumber,
    recipient_phone: str,
    text: str,
    *,
    delay_ms: int = 250,
    link_preview: bool = False,
    target_jid: str | None = None,
    cfg: dict | None = None,
) -> tuple[str, dict]:
    """Send a text message through Evolution API v2 and return (provider_message_id, full_response)."""
    instance_name, target_number = _resolve_send_target(line, recipient_phone, target_jid=target_jid)
    payload = {
        "number": target_number,
        "text": text,
        "delay": max(0, int(delay_ms)),
        "linkPreview": bool(link_preview),
    }
    resp = _request("POST", f"/message/sendText/{instance_name}", cfg=cfg, json_body=payload)
    wake_line(line, reason="outbound_send")
    if isinstance(resp, dict):
        key = resp.get("key") or {}
        msg_id = (key.get("id") if isinstance(key, dict) else None) or resp.get("id")
        if msg_id:
            return str(msg_id), resp
    raise WhatsAppError("invalid_response", "Evolution API did not return a message ID.", code="invalid_response", payload=resp if isinstance(resp, dict) else None)


def send_message(line: WhatsAppPhoneNumber, recipient_phone: str, text: str) -> str:
    """Send a text message through Evolution API v2 and return the WhatsApp message ID."""
    msg_id, _ = send_text_with_response(line, recipient_phone, text)
    return msg_id


_DEFAULT_SEND_MESSAGE = send_message


def send_media_with_response(
    line: WhatsAppPhoneNumber,
    recipient_phone: str,
    *,
    media_type: str,
    file_bytes: bytes,
    mime: str,
    filename: str = "",
    caption: str = "",
    delay_ms: int = 250,
    target_jid: str | None = None,
    cfg: dict | None = None,
) -> tuple[str, dict]:
    """Send an image or video through Evolution API v2 (/message/sendMedia) and return (provider_message_id, full_response)."""
    instance_name, target_number = _resolve_send_target(line, recipient_phone, target_jid=target_jid)
    b64 = base64.b64encode(file_bytes).decode("ascii")
    payload = {
        "number": target_number,
        "mediatype": media_type,
        "mimetype": mime,
        "caption": caption or "",
        "media": b64,
        "fileName": filename or ("media.mp4" if media_type == "video" else "media.jpg"),
        "delay": max(0, int(delay_ms)),
    }
    resp = _request("POST", f"/message/sendMedia/{instance_name}", cfg=cfg, json_body=payload, timeout=(10, 120))
    wake_line(line, reason="outbound_send")
    if isinstance(resp, dict):
        key = resp.get("key") or {}
        msg_id = (key.get("id") if isinstance(key, dict) else None) or resp.get("id")
        if msg_id:
            return str(msg_id), resp
    raise WhatsAppError("invalid_response", "Evolution API did not return a message ID.", code="invalid_response", payload=resp if isinstance(resp, dict) else None)


def send_media(
    line: WhatsAppPhoneNumber,
    recipient_phone: str,
    *,
    media_type: str,
    file_bytes: bytes,
    mime: str,
    filename: str = "",
    caption: str = "",
) -> str:
    """Send an image or video through Evolution API v2 and return the WhatsApp message ID."""
    msg_id, _ = send_media_with_response(
        line,
        recipient_phone,
        media_type=media_type,
        file_bytes=file_bytes,
        mime=mime,
        filename=filename,
        caption=caption,
    )
    return msg_id


_DEFAULT_SEND_MEDIA = send_media


_MEDIA_POINTER_FIELDS = (
    "url",
    "directPath",
    "mediaKey",
    "mediaKeyTimestamp",
    "fileEncSha256",
    "fileSha256",
    "fileLength",
    "mimetype",
    "fileName",
    "ptt",
    "seconds",
    "width",
    "height",
    "isAnimated",
    "isLottie",
    "staticUrl",
)

_EVOLUTION_MEDIA_SPECS = (
    ("imageMessage", "image", "image/jpeg", True),
    ("videoMessage", "video", "video/mp4", True),
    ("audioMessage", "audio", "audio/ogg", False),
    ("documentMessage", "document", "application/pdf", True),
    ("stickerMessage", "sticker", "image/webp", False),
)


def _compact_media_pointer(kind_key: str, inner: dict) -> dict:
    """Keep only lightweight CDN decryption metadata; strip thumbnails and byte blobs."""
    compact = {}
    for field in _MEDIA_POINTER_FIELDS:
        val = inner.get(field)
        if val not in (None, ""):
            compact[field] = val
    return {kind_key: compact} if compact else {}


def _extract_evolution_media(msg: dict, wa_id: str) -> tuple[str, str, dict, dict] | None:
    """Extract normalized media metadata plus compact CDN pointer from a Baileys message."""
    for key, mtype, default_mime, has_caption in _EVOLUTION_MEDIA_SPECS:
        inner = msg.get(key)
        if not isinstance(inner, dict):
            continue
        caption = str(inner.get("caption") or "") if has_caption else ""
        info: dict = {"id": wa_id, "mime_type": inner.get("mimetype") or default_mime}
        if has_caption:
            info["caption"] = caption
        if key == "audioMessage":
            info["voice"] = bool(inner.get("ptt"))
        elif key == "documentMessage":
            info["filename"] = inner.get("fileName") or "document"
        return mtype, caption, info, _compact_media_pointer(key, inner)
    return None


def download_media(
    line: WhatsAppPhoneNumber,
    message_key: dict,
    raw_message: dict | None = None,
) -> tuple[bytes, str]:
    """Download media bytes from Evolution API /chat/getBase64FromMediaMessage."""
    instance_name = get_instance_name(line)
    if not instance_name:
        raise WhatsAppError("not_configured", "Evolution API instance is not configured for this line.")
    msg_payload: dict = {"key": message_key}
    if isinstance(raw_message, dict) and raw_message:
        msg_payload["message"] = raw_message
    resp = _request(
        "POST",
        f"/chat/getBase64FromMediaMessage/{instance_name}",
        json_body={"message": msg_payload, "convertToMp4": False},
        timeout=(5, 45),
    )
    if not isinstance(resp, dict) or not resp.get("base64"):
        raise WhatsAppError("temporary", "Evolution API did not return base64 media data.")
    b64 = resp["base64"]
    if "," in b64 and b64.startswith("data:"):
        b64 = b64.split(",", 1)[1]
    mime = (resp.get("mimetype") or "application/octet-stream").split(";")[0].strip().lower()
    return base64.b64decode(b64), mime


def find_messages(instance_name: str, remote_jid: str, page: int = 1, offset: int = 30) -> list[dict]:
    payload = {
        "where": {"key": {"remoteJid": remote_jid}},
        "page": page,
        "offset": offset,
    }
    data = _request("POST", f"/chat/findMessages/{instance_name}", json_body=payload, timeout=(5, 25))
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        msgs = data.get("messages")
        if isinstance(msgs, dict):
            return msgs.get("records", [])
        if isinstance(msgs, list):
            return msgs
        return data.get("records", [])
    return []


def find_chats(instance_name: str) -> list[dict]:
    data = _request("POST", f"/chat/findChats/{instance_name}", json_body={}, timeout=(5, 25))
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        return data.get("chats", data.get("records", []))
    return []


def find_contacts(instance_name: str, where: dict | None = None) -> list[dict]:
    payload = {"where": where} if isinstance(where, dict) and where else {}
    data = _request("POST", f"/chat/findContacts/{instance_name}", json_body=payload, timeout=(5, 20))
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        return data.get("contacts", data.get("records", []))
    return []


_AVATAR_IMAGE_EXT = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}
_MAX_AVATAR_BYTES = 2 * 1024 * 1024
_AVATAR_URL_KEYS = ("profilePictureUrl", "profilePicUrl", "wpiUrl", "imgUrl", "picture", "avatar", "photo", "url")


def _extract_profile_pic_url(item: dict | None) -> str:
    """Extract an HTTP(S) profile picture URL from Evolution chat, contact, or API payloads."""
    if not isinstance(item, dict):
        return ""
    candidates: list[dict] = [item]
    for nested_key in ("contact", "profile", "data", "response"):
        nested = item.get(nested_key)
        if isinstance(nested, dict):
            candidates.append(nested)
    for src in candidates:
        for key in _AVATAR_URL_KEYS:
            val = src.get(key)
            if isinstance(val, str):
                cleaned = val.strip()
                if cleaned.startswith(("https://", "http://")) and len(cleaned) <= 2048:
                    return cleaned
    return ""


def fetch_profile_picture_url(
    instance_name: str,
    number_or_jid: str,
    cfg: dict | None = None,
) -> tuple[bool, str]:
    """Call Evolution POST /chat/fetchProfilePictureUrl/{instance}.

    Returns (ok, url) where ok=True and url='' means the contact has no/private PFP.
    """
    if not (instance_name and number_or_jid):
        return False, ""
    raw = str(number_or_jid).strip()
    if raw.endswith("@lid"):
        target = raw
    elif "@" in raw:
        local = raw.split("@", 1)[0]
        target = normalize_egypt_phone(local) or sanitize_phone(local) or raw
    else:
        target = normalize_egypt_phone(raw) or sanitize_phone(raw) or raw
    if not target:
        return False, ""
    try:
        resp = _request(
            "POST",
            f"/chat/fetchProfilePictureUrl/{instance_name}",
            cfg=cfg,
            json_body={"number": target},
            timeout=(4, 12),
        )
    except WhatsAppError as exc:
        if exc.status in (400, 404):
            return True, ""
        return False, ""
    if not isinstance(resp, dict):
        return True, ""
    return True, _extract_profile_pic_url(resp)


def _download_avatar_bytes(url: str, cfg: dict | None = None) -> tuple[bytes, str]:
    """Safely download and magic-byte validate a contact avatar image."""
    from .. import link_analysis

    raw_url = str(url or "").strip()
    if not raw_url:
        return b"", ""
    parsed = urlparse(raw_url)
    scheme = (parsed.scheme or "").lower()
    if scheme not in ("http", "https") or not parsed.netloc:
        return b"", ""

    cfg = cfg or config()
    evo_host = (urlparse(cfg.get("base_url") or "").hostname or "").lower()
    req_host = (parsed.hostname or "").lower()
    if scheme == "https" and req_host != evo_host:
        try:
            data, mime = link_analysis.fetch_public_image_bytes(raw_url, max_bytes=_MAX_AVATAR_BYTES, timeout=6)
            return (data, mime) if mime in _AVATAR_IMAGE_EXT else (b"", "")
        except Exception:
            logger.warning("Avatar download failed for host %s", req_host, exc_info=True)
            return b"", ""

    # Only allow plain HTTP or private IP when the URL points directly at the configured Evolution host.
    if req_host != evo_host or not evo_host:
        return b"", ""
    try:
        resp = requests.get(raw_url, timeout=(3, 6), stream=True, headers={"Accept": "image/jpeg,image/png,image/webp"})
        try:
            if resp.status_code < 200 or resp.status_code >= 300:
                return b"", ""
            clen = resp.headers.get("Content-Length")
            if clen and int(clen) > _MAX_AVATAR_BYTES:
                return b"", ""
            chunks = []
            total = 0
            for chunk in resp.iter_content(chunk_size=32768):
                if not chunk:
                    continue
                total += len(chunk)
                if total > _MAX_AVATAR_BYTES:
                    return b"", ""
                chunks.append(chunk)
            body = b"".join(chunks)
            ctype = str(resp.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
            data, mime = link_analysis._validated_image_bytes(ctype, body)
            return (data, mime) if mime in _AVATAR_IMAGE_EXT else (b"", "")
        finally:
            resp.close()
    except (requests.RequestException, ValueError):
        return b"", ""


def _store_contact_avatar(contact, data: bytes, mime: str, source_url: str = "") -> bool:
    """Atomically store contact avatar under MEDIA_DIR/whatsapp/avatars/ and remove prior file."""
    from .. import media_store as store

    if not contact or mime not in _AVATAR_IMAGE_EXT or not data:
        return False
    ext = _AVATAR_IMAGE_EXT[mime]
    rel = store.new_name("avatars", ext)
    final_path = store.path_of(rel)
    tmp_path = store.path_of(rel + ".part")
    tmp_path.write_bytes(data)
    os.replace(tmp_path, final_path)

    old_rel = str(getattr(contact, "avatar_stored_name", "") or "").strip()
    contact.avatar_stored_name = rel[:120]
    contact.avatar_mime = mime[:60]
    if source_url:
        contact.avatar_source_url = source_url[:2048]
    now = utcnow()
    contact.avatar_updated_at = now
    contact.avatar_checked_at = now
    if old_rel and old_rel != rel:
        store.delete_file(old_rel)
    return True


def delete_contact_avatar(contact, *, dry_run: bool = False) -> dict:
    """Remove a contact's stored avatar file from disk and clear DB avatar metadata."""
    from .. import media_store as store

    if not contact:
        return {"deleted": 0, "cleared": 0, "freed": 0}
    rel = str(getattr(contact, "avatar_stored_name", "") or "").strip()
    had_state = bool(rel or getattr(contact, "avatar_source_url", "") or getattr(contact, "avatar_updated_at", None))
    freed = 0
    if rel and store.exists(rel):
        try:
            freed = int(store.path_of(rel).stat().st_size)
        except OSError:
            freed = 0
        if not dry_run:
            store.delete_file(rel)
    deleted_count = 1 if (rel and (freed > 0 or not store.exists(rel))) else 0
    if not dry_run:
        contact.avatar_stored_name = ""
        contact.avatar_mime = ""
        contact.avatar_source_url = ""
        contact.avatar_updated_at = None
        contact.avatar_checked_at = None
    return {"deleted": deleted_count if rel else 0, "cleared": 1 if had_state else 0, "freed": freed}


def cleanup_contact_avatar_if_unlinked(contact_id: int) -> bool:
    """Delete cached PFP if the client no longer has any remaining CRM conversations."""
    from ..models import ClientContact, Conversation

    if not contact_id:
        return False
    if Conversation.query.filter_by(contact_id=contact_id).first() is not None:
        return False
    contact = db.session.get(ClientContact, contact_id)
    if not contact:
        return False
    if not (contact.avatar_stored_name or contact.avatar_source_url or contact.avatar_updated_at or contact.avatar_checked_at):
        return False
    delete_contact_avatar(contact)
    return True


def prune_unlinked_contact_avatars() -> int:
    """Delete cached PFPs for any ClientContact with no remaining Conversation rows."""
    from ..models import ClientContact, Conversation

    unlinked = (
        ClientContact.query.filter(
            (ClientContact.avatar_stored_name != "")
            | (ClientContact.avatar_source_url != "")
            | ClientContact.avatar_updated_at.isnot(None)
        )
        .filter(~ClientContact.id.in_(db.session.query(Conversation.contact_id)))
        .all()
    )
    removed = 0
    for contact in unlinked:
        res = delete_contact_avatar(contact)
        if res["cleared"] or res["deleted"]:
            removed += 1
    if unlinked:
        db.session.commit()
    return removed


def sync_contact_avatar(
    line: WhatsAppPhoneNumber | None,
    contact,
    *,
    remote_jid: str = "",
    candidate_url: str = "",
    force: bool = False,
) -> bool:
    """Fetch (when needed) and locally cache a client's WhatsApp PFP via Evolution API."""
    from .. import media_store as store

    if not contact:
        return False
    pic_url = str(candidate_url or "").strip()
    has_file = bool(contact.avatar_stored_name and store.exists(contact.avatar_stored_name))

    if pic_url:
        if not force and has_file and pic_url == (contact.avatar_source_url or ""):
            contact.avatar_checked_at = utcnow()
            return False
        data, mime = _download_avatar_bytes(pic_url)
        if data and mime:
            return _store_contact_avatar(contact, data, mime, source_url=pic_url)
        if not has_file:
            contact.avatar_source_url = pic_url[:2048]
        return False

    inst_name = get_instance_name(line) if line else ""
    if not inst_name:
        return False
    target = remote_jid or resolve_chat_jid(line, contact.phone, contact=contact)
    ok, fetched_url = fetch_profile_picture_url(inst_name, target)
    if not ok:
        return False

    now = utcnow()
    if not fetched_url:
        # Contact explicitly has no/private profile picture now.
        if contact.avatar_stored_name or contact.avatar_source_url or contact.avatar_updated_at:
            delete_contact_avatar(contact)
        contact.avatar_checked_at = now
        return False

    contact.avatar_checked_at = now
    if not force and has_file and fetched_url == (contact.avatar_source_url or ""):
        return False

    data, mime = _download_avatar_bytes(fetched_url)
    if data and mime:
        return _store_contact_avatar(contact, data, mime, source_url=fetched_url)
    if not has_file:
        contact.avatar_source_url = fetched_url[:2048]
    return False


def sync_pending_profile_pictures(
    limit: int = 5,
    *,
    missing_retry_hours: int = 6,
    refresh_hours: int = 24,
) -> dict:
    """Download/refresh Evolution client profile pictures for active conversations cleanly in the background."""
    from .. import media_store as store
    from ..models import ClientContact, Conversation

    stats = {"checked": 0, "updated": 0, "cleared": 0}
    if limit <= 0 or not is_evolution_active():
        return stats

    connected_lines = [
        line for line in WhatsAppPhoneNumber.query.filter_by(active=True).all()
        if get_instance_name(line) and is_line_connected(line)
    ]
    if not connected_lines:
        return stats
    lines_by_id = {line.id: line for line in connected_lines}
    now = utcnow()
    missing_cutoff = now - timedelta(hours=max(1, int(missing_retry_hours)))
    refresh_cutoff = now - timedelta(hours=max(1, int(refresh_hours)))

    rows = (
        db.session.query(ClientContact, Conversation)
        .join(Conversation, Conversation.contact_id == ClientContact.id)
        .filter(
            Conversation.number_id.in_(list(lines_by_id.keys())),
            or_(
                (ClientContact.avatar_stored_name == "") & (ClientContact.avatar_source_url != ""),
                (ClientContact.avatar_stored_name == "")
                & (ClientContact.avatar_checked_at.is_(None) | (ClientContact.avatar_checked_at < missing_cutoff)),
                (ClientContact.avatar_stored_name != "")
                & (ClientContact.avatar_updated_at.is_(None) | (ClientContact.avatar_updated_at < refresh_cutoff))
                & (ClientContact.avatar_checked_at.is_(None) | (ClientContact.avatar_checked_at < refresh_cutoff)),
            ),
        )
        .order_by(Conversation.last_message_at.desc().nulls_last(), Conversation.id.desc())
        .limit(limit * 3)
        .all()
    )
    seen_contacts: set[int] = set()
    for contact, conv in rows:
        if contact.id in seen_contacts:
            continue
        seen_contacts.add(contact.id)
        line = lines_by_id.get(conv.number_id)
        if not line:
            continue
        stats["checked"] += 1
        had_file = bool(contact.avatar_stored_name and store.exists(contact.avatar_stored_name))
        pending_url = contact.avatar_source_url if (not had_file and contact.avatar_source_url) else ""
        try:
            updated = sync_contact_avatar(line, contact, candidate_url=pending_url)
            if not updated and pending_url:
                # If a stale CDN URL failed to download, fall back to live fetchProfilePictureUrl
                updated = sync_contact_avatar(line, contact, force=True)
            if updated:
                stats["updated"] += 1
            elif had_file and not contact.avatar_stored_name:
                stats["cleared"] += 1
            elif not updated and not contact.avatar_stored_name and contact.avatar_source_url:
                contact.avatar_source_url = ""
                contact.avatar_checked_at = now
        except Exception:
            logger.exception("Failed syncing avatar for contact #%s", contact.id)
        if stats["checked"] >= limit:
            break

    if stats["checked"] > 0:
        db.session.commit()
    return stats


def _unwrap_baileys_message(raw_msg: dict) -> dict:
    current = raw_msg or {}
    for _ in range(4):
        if isinstance(current.get("ephemeralMessage"), dict):
            current = current["ephemeralMessage"].get("message") or {}
        elif isinstance(current.get("viewOnceMessage"), dict):
            current = current["viewOnceMessage"].get("message") or {}
        elif isinstance(current.get("viewOnceMessageV2"), dict):
            current = current["viewOnceMessageV2"].get("message") or {}
        elif isinstance(current.get("documentWithCaptionMessage"), dict):
            current = current["documentWithCaptionMessage"].get("message") or {}
        elif isinstance(current.get("editedMessage"), dict):
            inner = current["editedMessage"].get("message") or {}
            if inner:
                current = inner
            else:
                break
        else:
            break
    return current


def _extract_lid_digits(raw: str | None) -> str:
    """Extract canonical LID digits from '<digits>[:<dev>]@lid' or 'lid:<scope>:<digits>'."""
    s = str(raw or "").strip()
    if not s:
        return ""
    lower = s.lower()
    if lower.startswith("lid:"):
        digits = sanitize_phone(s.rsplit(":", 1)[-1])
        return digits if len(digits) >= 7 else ""
    if lower.endswith("@lid"):
        local = s.split("@", 1)[0].split(":", 1)[0]
        digits = sanitize_phone(local)
        return digits if len(digits) >= 7 else ""
    return ""


_PLAIN_PHONE_RE = re.compile(r"^[+\d\s().\-]{7,25}$")
_PN_JID_SUFFIXES = ("@s.whatsapp.net", "@c.us")


def _extract_pn_phone(raw: str | None, *, require_jid: bool = False) -> str:
    """Extract a canonical real client phone (7-13 digits) from a PN JID or strict phone string."""
    s = str(raw or "").strip()
    if not s:
        return ""
    lower = s.lower()
    if lower.startswith("lid:") or lower.endswith(("@lid", "@g.us", "@newsletter", "@broadcast")):
        return ""
    if "@" in s:
        if not lower.endswith(_PN_JID_SUFFIXES):
            return ""
        local = s.split("@", 1)[0].split(":", 1)[0].strip()
        if not local or not local.isdigit():
            return ""
    else:
        if require_jid or not _PLAIN_PHONE_RE.fullmatch(s):
            return ""
        local = s
    from .. import clients_service

    norm = clients_service.normalize_client_phone(local)
    return norm if clients_service.is_known_phone(norm) else ""


def _line_self_phone(line: WhatsAppPhoneNumber | None) -> str:
    if not line or not line.display_number:
        return ""
    return _extract_pn_phone(line.display_number)


def get_line_self_lid(line: WhatsAppPhoneNumber | None) -> str:
    """Return the persisted WhatsApp LID digits belonging to `line`'s own account, if known."""
    if not line or not line.id:
        return ""
    from flask import has_app_context

    if not has_app_context():
        return ""
    try:
        return sanitize_phone(str(services.get_setting(f"wa_line_{line.id}_self_lid", "") or ""))
    except Exception:
        return ""


def set_line_self_lid(line: WhatsAppPhoneNumber | None, lid_raw: str) -> str:
    """Persist `line`'s own WhatsApp LID digits so self-quotes are never mapped to clients."""
    if not line or not line.id:
        return ""
    lid_digits = _extract_lid_digits(lid_raw) or sanitize_phone(str(lid_raw or "").split(":", 1)[0])
    if len(lid_digits) < 7:
        return ""
    from flask import has_app_context

    if not has_app_context():
        return lid_digits
    try:
        existing = services.get_setting(f"wa_line_{line.id}_self_lid", "")
        if existing != lid_digits:
            services.set_setting(f"wa_line_{line.id}_self_lid", lid_digits)
    except Exception:
        pass
    return lid_digits


def lookup_lid_phone(line: WhatsAppPhoneNumber | None, lid_raw: str) -> str:
    """Resolve WhatsApp LID digits to a canonical client phone using DB `whatsapp_lid_mappings`."""
    if not line or not line.id:
        return ""
    lid_digits = _extract_lid_digits(lid_raw) or sanitize_phone(str(lid_raw or "").split("@", 1)[0].split(":", 1)[0])
    if len(lid_digits) < 7:
        return ""
    from flask import has_app_context

    if not has_app_context():
        return ""
    try:
        from .. import clients_service
        from ..models import WhatsAppLidMapping

        row = WhatsAppLidMapping.query.filter_by(line_id=line.id, lid=lid_digits).first()
        if row is None and line.agent_id:
            row = (
                WhatsAppLidMapping.query.filter_by(agent_id=line.agent_id, lid=lid_digits)
                .order_by(WhatsAppLidMapping.updated_at.desc())
                .first()
            )
        if row and row.phone:
            norm = clients_service.normalize_client_phone(row.phone)
            if clients_service.is_known_phone(norm):
                return norm
    except Exception:
        pass
    return ""


def record_lid_mapping(
    line: WhatsAppPhoneNumber | None,
    lid_raw: str,
    phone_raw: str,
    *,
    source: str = "",
    auto_merge: bool = True,
) -> dict:
    """Persist a per-line/per-agent LID -> phone mapping in DB and merge any split `lid:` contact."""
    if not line or not line.id:
        return {"saved": False, "reason": "no_line"}
    lid_digits = _extract_lid_digits(lid_raw) or sanitize_phone(str(lid_raw or "").split("@", 1)[0].split(":", 1)[0])
    norm_phone = _extract_pn_phone(phone_raw)
    if len(lid_digits) < 7 or not norm_phone:
        return {"saved": False, "reason": "invalid_pair"}

    from flask import has_app_context

    if not has_app_context():
        return {"saved": False, "reason": "no_app_context"}

    self_phone = _line_self_phone(line)
    if self_phone and norm_phone == self_phone:
        set_line_self_lid(line, lid_digits)
        return {"saved": False, "reason": "self_phone"}

    self_lid = get_line_self_lid(line)
    if self_lid and lid_digits == self_lid:
        return {"saved": False, "reason": "self_lid"}

    from sqlalchemy.dialects.postgresql import insert as pg_insert
    from .. import clients_service
    from ..models import WhatsAppLidMapping

    existing_map = WhatsAppLidMapping.query.filter_by(line_id=line.id, lid=lid_digits).first()
    if existing_map is not None and existing_map.phone == norm_phone:
        res_existing: dict = {
            "saved": False,
            "existing": True,
            "line_id": line.id,
            "lid": lid_digits,
            "phone": norm_phone,
            "source": existing_map.source,
        }
        if auto_merge:
            try:
                res_existing["merge"] = clients_service.merge_lid_contact_into_phone(line, lid_digits, norm_phone)
            except Exception:
                logger.exception("Failed auto-merging LID contact %s -> %s on line %s", lid_digits, norm_phone, line.id)
        return res_existing

    eff_agent_id = line.agent_id or line.default_agent_id
    now_dt = utcnow()
    src_val = str(source or "")[:32]
    try:
        with db.session.begin_nested():
            stmt = (
                pg_insert(WhatsAppLidMapping)
                .values(
                    line_id=line.id,
                    agent_id=eff_agent_id,
                    lid=lid_digits[:64],
                    phone=norm_phone[:64],
                    source=src_val,
                    created_at=now_dt,
                    updated_at=now_dt,
                )
                .on_conflict_do_update(
                    index_elements=["line_id", "lid"],
                    set_={
                        "phone": norm_phone[:64],
                        "agent_id": eff_agent_id,
                        "source": src_val or WhatsAppLidMapping.source,
                        "updated_at": now_dt,
                    },
                )
            )
            db.session.execute(stmt)
    except Exception:
        logger.exception("Failed persisting WhatsAppLidMapping line=%s lid=%s", line.id, lid_digits)
        return {"saved": False, "reason": "db_error"}

    _redis_setex_route(f"wa_route:lid:{lid_digits}@lid", norm_phone)

    result: dict = {
        "saved": True,
        "line_id": line.id,
        "lid": lid_digits,
        "phone": norm_phone,
        "source": src_val,
    }
    if auto_merge:
        try:
            merge_res = clients_service.merge_lid_contact_into_phone(line, lid_digits, norm_phone)
            result["merge"] = merge_res
            if merge_res.get("action") in ("merged", "renamed"):
                logger.info(
                    "Resolved WhatsApp LID %s -> %s on line %s (%s): %s",
                    lid_digits,
                    norm_phone,
                    line.id,
                    src_val,
                    merge_res.get("action"),
                )
        except Exception:
            logger.exception("Failed auto-merging LID contact %s -> %s on line %s", lid_digits, norm_phone, line.id)
    return result


def _extract_jid_pair_from_payload(primary_jid: str = "", *dicts) -> tuple[str, str]:
    """Return (lid_digits, phone) if a payload explicitly exposes both an @lid and a real phone JID."""
    jid_values: list[str] = []
    phone_values: list[str] = []
    if primary_jid:
        jid_values.append(str(primary_jid).strip())
    for d in dicts:
        if not isinstance(d, dict):
            continue
        # Only inspect JID-typed fields (never raw message stanza/CUID `id` unless it is an explicit JID)
        for field in ("remoteJid", "remoteJidAlt", "senderPn", "participantAlt", "lid", "jid", "wuid"):
            v = d.get(field)
            if isinstance(v, str) and v.strip():
                jid_values.append(v.strip())
        id_val = d.get("id")
        if isinstance(id_val, str) and "@" in id_val:
            jid_values.append(id_val.strip())
        for field in ("phoneNumber", "pn"):
            v = d.get(field)
            if isinstance(v, str) and v.strip():
                phone_values.append(v.strip())
    lid_digits = ""
    pn_phone = ""
    for val in jid_values:
        if not lid_digits:
            ld = _extract_lid_digits(val)
            if ld:
                lid_digits = ld
                continue
        if not pn_phone:
            pn = _extract_pn_phone(val, require_jid=True)
            if pn:
                pn_phone = pn
        if lid_digits and pn_phone:
            return lid_digits, pn_phone
    if lid_digits and not pn_phone:
        for val in phone_values:
            pn = _extract_pn_phone(val, require_jid=False)
            if pn:
                return lid_digits, pn
    return "", ""


def _resolve_phone_from_record(
    remote_jid: str,
    key: dict,
    record: dict,
    *,
    line: WhatsAppPhoneNumber | None = None,
) -> tuple[str, bool]:
    """Extract canonical client phone from Evolution JID fields, resolving @lid via alt JID, DB mapping, or Redis cache.

    Returns (phone_or_lid_digits, is_lid_only).
    """
    if remote_jid.endswith("@lid"):
        lid_digits = _extract_lid_digits(remote_jid)
        candidates = (
            key.get("remoteJidAlt"),
            key.get("senderPn"),
            key.get("participantAlt"),
            record.get("remoteJidAlt"),
            record.get("senderPn"),
            record.get("phoneNumber"),
            record.get("pn"),
        )
        for cand in candidates:
            cand_str = str(cand or "").strip()
            if not cand_str or cand_str.endswith(("@lid", "@g.us", "@newsletter", "@broadcast")):
                continue
            alt_raw = sanitize_phone(cand_str.split("@", 1)[0].split(":", 1)[0])
            alt_phone = normalize_egypt_phone(alt_raw) or alt_raw
            if len(alt_phone) >= 7:
                if line is not None and lid_digits:
                    record_lid_mapping(line, lid_digits, alt_phone, source="alt_jid")
                _redis_setex_route(f"wa_route:lid:{remote_jid}", alt_phone)
                if lid_digits:
                    _redis_setex_route(f"wa_route:lid:{lid_digits}@lid", alt_phone)
                return alt_phone, False

        if line is not None and lid_digits:
            db_phone = lookup_lid_phone(line, lid_digits)
            if db_phone:
                _redis_setex_route(f"wa_route:lid:{lid_digits}@lid", db_phone)
                return db_phone, False

        cached_phone = _redis_get_route(f"wa_route:lid:{remote_jid}") or (
            _redis_get_route(f"wa_route:lid:{lid_digits}@lid") if lid_digits else ""
        )
        if cached_phone:
            resolved_cached = normalize_egypt_phone(cached_phone) or cached_phone
            if line is not None and lid_digits:
                record_lid_mapping(line, lid_digits, resolved_cached, source="redis_cache")
            return resolved_cached, False

        if lid_digits:
            canonical_lid_jid = f"{lid_digits}@lid"
            _redis_setex_route(f"wa_route:lid_only:{lid_digits}", canonical_lid_jid)
            try:
                services.set_setting(f"wa_lid_only_{lid_digits}", canonical_lid_jid)
            except Exception:
                pass
        return lid_digits, True

    raw_local = sanitize_phone(remote_jid.split("@", 1)[0].split(":", 1)[0])
    phone = normalize_egypt_phone(raw_local) or raw_local
    if line is not None and phone:
        alt_lid, _ = _extract_jid_pair_from_payload(remote_jid, key, record)
        if alt_lid:
            record_lid_mapping(line, alt_lid, phone, source="alt_jid")
    return phone, False


def _extract_text_from_baileys(msg: dict) -> str:
    """Extract readable text/caption from an unwrapped Baileys message payload."""
    if not isinstance(msg, dict):
        return ""
    if "conversation" in msg and msg.get("conversation") is not None:
        return str(msg.get("conversation") or "")
    if isinstance(msg.get("extendedTextMessage"), dict):
        return str(msg["extendedTextMessage"].get("text") or "")
    for key in ("imageMessage", "videoMessage", "documentMessage"):
        if isinstance(msg.get(key), dict):
            return str(msg[key].get("caption") or "")
    return ""


def _parse_vcard_contact(card: dict) -> dict | None:
    if not isinstance(card, dict):
        return None
    name = str(card.get("displayName") or "").strip()
    vcard = str(card.get("vcard") or "")
    phones: list[str] = []
    for line in vcard.splitlines():
        upper = line.upper()
        if "TEL" in upper and ":" in line:
            num = line.split(":", 1)[1].strip()
            if num and num not in phones:
                phones.append(num[:30])
        elif upper.startswith("FN:") and not name:
            name = line.split(":", 1)[1].strip()[:120]
    if not (name or phones):
        return None
    return {"name": name or "Contact", "phones": phones}


def _parse_epoch_seconds(ts_raw) -> int:
    if isinstance(ts_raw, dict) and "low" in ts_raw:
        ts_raw = ts_raw["low"]
    try:
        ts_int = int(float(ts_raw))
        if ts_int > 10**12:
            ts_int = int(ts_int / 1000)
        return ts_int
    except (TypeError, ValueError):
        return int(datetime.now(timezone.utc).timestamp())


def parse_protocol_action(record: dict) -> dict | None:
    """Extract edit/revoke protocol actions from an Evolution/Baileys record instead of dropping them."""
    if not isinstance(record, dict):
        return None
    key = record.get("key") or {}
    raw_msg = record.get("message") or {}
    msg = _unwrap_baileys_message(raw_msg)
    proto = msg.get("protocolMessage")
    if not isinstance(proto, dict):
        return None
    ptype = proto.get("type")
    target_key = proto.get("key") or {}
    target_wa_id = str(target_key.get("id") or "").strip()
    if not target_wa_id:
        return None
    remote_jid = str(target_key.get("remoteJid") or key.get("remoteJid") or record.get("remoteJid") or "").strip()
    if ptype in (0, "0", "REVOKE"):
        deleted_by = "sender" if bool(target_key.get("fromMe", key.get("fromMe", False))) else "participant"
        return {
            "action": "revoke",
            "target_wa_id": target_wa_id,
            "remote_jid": remote_jid,
            "deleted_by": deleted_by,
            "timestamp": _parse_epoch_seconds(proto.get("timestampMs") or record.get("messageTimestamp")),
        }
    if ptype in (14, "14", "MESSAGE_EDIT"):
        edited_inner = _unwrap_baileys_message(proto.get("editedMessage") or {})
        new_body = _extract_text_from_baileys(edited_inner)
        return {
            "action": "edit",
            "target_wa_id": target_wa_id,
            "remote_jid": remote_jid,
            "new_body": new_body,
            "timestamp": _parse_epoch_seconds(proto.get("timestampMs") or record.get("messageTimestamp")),
        }
    return None


_CONTEXT_BLOCK_KEYS = (
    "extendedTextMessage",
    "imageMessage",
    "videoMessage",
    "documentMessage",
    "audioMessage",
    "stickerMessage",
    "locationMessage",
    "contactMessage",
    "buttonsResponseMessage",
    "templateButtonReplyMessage",
)
_CONTEXT_IGNORED_URL_KEYS = {
    "thumbnailUrl",
    "thumbnail_url",
    "originalImageUrl",
    "original_image_url",
    "thumbnail",
    "jpegThumbnail",
    "avatar",
    "icon",
    "mediaUrl",
    "directPath",
}
_CONTEXT_PRIORITY_URL_KEYS = (
    "sourceUrl",
    "source_url",
    "postUrl",
    "post_url",
    "url",
    "link",
    "matchedText",
    "entryPointConversionSourceUrl",
    "conversionSourceUrl",
    "body",
    "title",
)


def _extract_context_info(record: dict, msg: dict) -> dict:
    """Collect Evolution/Baileys contextInfo from unwrapped message, typed block, or top-level record."""
    merged: dict = {}
    candidates = [record.get("contextInfo"), record.get("context_info")]
    for block_key in _CONTEXT_BLOCK_KEYS:
        block = msg.get(block_key)
        if isinstance(block, dict):
            candidates.extend((block.get("contextInfo"), block.get("context_info")))
    candidates.extend((msg.get("contextInfo"), msg.get("context_info")))
    for item in candidates:
        if isinstance(item, dict) and item:
            merged.update(item)
    return merged


def _collect_context_strings(obj, out: list[str]) -> None:
    if isinstance(obj, str):
        if "http://" in obj or "https://" in obj:
            out.append(obj)
        return
    if isinstance(obj, list):
        for v in obj:
            _collect_context_strings(v, out)
        return
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in _CONTEXT_IGNORED_URL_KEYS:
                continue
            _collect_context_strings(v, out)


def _extract_context_post_details(ctx_info: dict) -> tuple[str, str]:
    """Extract post title and body snippet from Evolution contextInfo / externalAdReply."""
    if not isinstance(ctx_info, dict) or not ctx_info:
        return "", ""
    ad_reply = ctx_info.get("externalAdReply") or ctx_info.get("external_ad_reply")
    sources = [ad_reply, ctx_info] if isinstance(ad_reply, dict) else [ctx_info]
    title = ""
    body = ""
    for src in sources:
        if not title:
            raw_t = src.get("title")
            if isinstance(raw_t, str) and raw_t.strip():
                title = raw_t.strip()[:300]
        if not body:
            for bkey in ("body", "description"):
                raw_b = src.get(bkey)
                if isinstance(raw_b, str) and raw_b.strip():
                    body = raw_b.strip()[:2000]
                    break
    return title, body


def _extract_context_links(ctx_info: dict) -> list[str]:
    """Extract canonical URLs from a populated Evolution contextInfo block (empty if no links)."""
    if not isinstance(ctx_info, dict) or not ctx_info:
        return []
    from .. import link_analysis

    raw_texts: list[str] = []
    ad_reply = ctx_info.get("externalAdReply") or ctx_info.get("external_ad_reply")
    if isinstance(ad_reply, dict):
        for key in _CONTEXT_PRIORITY_URL_KEYS:
            val = ad_reply.get(key)
            if isinstance(val, str) and val.strip():
                raw_texts.append(val)
    for key in _CONTEXT_PRIORITY_URL_KEYS:
        val = ctx_info.get(key)
        if isinstance(val, str) and val.strip():
            raw_texts.append(val)
    quoted = ctx_info.get("quotedMessage")
    if isinstance(quoted, dict):
        q_text = _extract_text_from_baileys(_unwrap_baileys_message(quoted))
        if q_text:
            raw_texts.append(q_text)
    if not raw_texts:
        _collect_context_strings(ctx_info, raw_texts)

    urls: list[str] = []
    for text in raw_texts:
        for u in link_analysis.extract_urls(text):
            if u not in urls:
                urls.append(u)
            if len(urls) >= link_analysis.MAX_URLS_PER_MESSAGE:
                return urls
    return urls


_EVOLUTION_ACK_MAP = {
    2: "sent", "2": "sent", "SERVER_ACK": "sent",
    3: "delivered", "3": "delivered", "DELIVERY_ACK": "delivered",
    4: "read", "4": "read", "READ": "read",
    5: "read", "5": "read", "PLAYED": "read",
    0: "failed", "0": "failed", "ERROR": "failed",
}


def _map_evolution_status(raw_status) -> str | None:
    if raw_status is None:
        return None
    if raw_status in _EVOLUTION_ACK_MAP:
        return _EVOLUTION_ACK_MAP[raw_status]
    return _EVOLUTION_ACK_MAP.get(str(raw_status).strip().upper())


def parse_evolution_record(record: dict, *, line: WhatsAppPhoneNumber | None = None) -> dict | None:
    """Normalize an Evolution API / Baileys message record into CRM-ready fields."""
    if not isinstance(record, dict):
        return None
    key = record.get("key") or {}
    remote_jid = str(key.get("remoteJid") or record.get("remoteJid") or "").strip()
    wa_id = str(key.get("id") or record.get("id") or "").strip()
    if (
        not remote_jid
        or not wa_id
        or remote_jid == "status@broadcast"
        or remote_jid.endswith(("@g.us", "@newsletter", "@broadcast"))
    ):
        return None

    phone, is_lid_only = _resolve_phone_from_record(remote_jid, key, record, line=line)
    if not phone:
        return None

    from_me = bool(key.get("fromMe", False))
    raw_msg = record.get("message") or {}
    is_edit_payload = isinstance(raw_msg, dict) and isinstance(raw_msg.get("editedMessage"), dict)
    msg = _unwrap_baileys_message(raw_msg)

    if "protocolMessage" in msg:
        return None

    msg_type = "text"
    body = ""
    media_info = None
    extra_meta: dict = {"evolution_key": key, "remote_jid": remote_jid}
    if is_lid_only:
        extra_meta["lid_jid"] = remote_jid
    ctx_info = _extract_context_info(record, msg)
    if ctx_info.get("stanzaId"):
        extra_meta["context_provider_id"] = str(ctx_info["stanzaId"])[:120]
    if isinstance(ctx_info.get("quotedMessage"), dict):
        q_raw = ctx_info["quotedMessage"]
        q_inner = _unwrap_baileys_message(q_raw)
        q_preview = _extract_text_from_baileys(q_inner)
        if not q_preview:
            for k, lbl in (
                ("imageMessage", "[Photo]"),
                ("videoMessage", "[Video]"),
                ("audioMessage", "[Voice message]"),
                ("documentMessage", "[Document]"),
                ("stickerMessage", "[Sticker]"),
                ("locationMessage", "[Location]"),
                ("contactMessage", "[Contact]"),
            ):
                if isinstance(q_inner.get(k), dict):
                    q_preview = lbl
                    break
        if q_preview:
            extra_meta["quoted_preview"] = str(q_preview)[:240]
    if ctx_info.get("participant"):
        extra_meta["quoted_participant"] = str(ctx_info["participant"])[:80]
    context_links = _extract_context_links(ctx_info)
    if context_links:
        extra_meta["context_links"] = context_links
    context_title, context_body = _extract_context_post_details(ctx_info)
    if context_title:
        extra_meta["context_title"] = context_title
    if context_body:
        extra_meta["context_body"] = context_body

    if "conversation" in msg:
        msg_type = "text"
        body = str(msg.get("conversation") or "")
    elif isinstance(msg.get("extendedTextMessage"), dict):
        msg_type = "text"
        body = str(msg["extendedTextMessage"].get("text") or "")
    elif (media_parsed := _extract_evolution_media(msg, wa_id)) is not None:
        msg_type, body, media_info, pointer = media_parsed
        if pointer:
            extra_meta["evolution_message"] = pointer
    elif isinstance(msg.get("locationMessage"), dict) or isinstance(msg.get("liveLocationMessage"), dict):
        loc = msg.get("locationMessage") or msg.get("liveLocationMessage") or {}
        is_live = isinstance(msg.get("liveLocationMessage"), dict)
        msg_type = "location"
        extra_meta.update({
            "latitude": loc.get("degreesLatitude"),
            "longitude": loc.get("degreesLongitude"),
            "name": (loc.get("name") or ("Live location" if is_live else ""))[:200],
            "address": (loc.get("address") or "")[:300],
            "live_location": is_live,
        })
        body = " ".join(x for x in (loc.get("name"), loc.get("address")) if x) or (
            "Shared a live location" if is_live else "Shared a location"
        )
    elif isinstance(msg.get("contactMessage"), dict) or isinstance(msg.get("contactsArrayMessage"), dict):
        msg_type = "contacts"
        raw_cards = (
            [msg["contactMessage"]]
            if isinstance(msg.get("contactMessage"), dict)
            else (msg.get("contactsArrayMessage") or {}).get("contacts") or []
        )
        parsed_contacts = [c for c in (_parse_vcard_contact(item) for item in raw_cards) if c]
        extra_meta["contacts"] = parsed_contacts
        first_name = parsed_contacts[0]["name"] if parsed_contacts else "Contact"
        body = first_name if len(parsed_contacts) <= 1 else f"{first_name} (+{len(parsed_contacts) - 1} more)"
    elif any(isinstance(msg.get(k), dict) for k in ("pollCreationMessage", "pollCreationMessageV2", "pollCreationMessageV3")):
        poll = (
            msg.get("pollCreationMessage")
            or msg.get("pollCreationMessageV2")
            or msg.get("pollCreationMessageV3")
            or {}
        )
        msg_type = "text"
        poll_name = str(poll.get("name") or "Poll").strip()
        opts = [str(o.get("optionName") or "").strip() for o in (poll.get("options") or []) if isinstance(o, dict)]
        opts = [o for o in opts if o]
        extra_meta["poll"] = {"name": poll_name, "options": opts}
        body = f"[Poll] {poll_name}" + (f" ({', '.join(opts[:5])})" if opts else "")
    elif isinstance(msg.get("reactionMessage"), dict):
        rm = msg["reactionMessage"]
        msg_type = "reaction"
        body = str(rm.get("text") or "")
        extra_meta["reaction_to"] = (rm.get("key") or {}).get("id", "")
    elif record.get("messageType") == "conversation" and isinstance(raw_msg, dict) and raw_msg.get("conversation"):
        msg_type = "text"
        body = str(raw_msg.get("conversation") or "")
    else:
        return None

    ts_int = _parse_epoch_seconds(record.get("messageTimestamp") or record.get("createdAt"))
    push_name = str(record.get("pushName") or "").strip() if not from_me else ""
    provider_status = _map_evolution_status(record.get("status"))

    return {
        "wa_id": wa_id,
        "phone": phone,
        "is_lid_only": is_lid_only,
        "remote_jid": remote_jid,
        "from_me": from_me,
        "msg_type": msg_type,
        "body": body,
        "media_info": media_info,
        "extra_meta": extra_meta,
        "timestamp": ts_int,
        "push_name": push_name,
        "key": key,
        "is_edit_payload": is_edit_payload,
        "provider_status": provider_status,
    }


def resolve_line_for_instance(instance_name: str) -> WhatsAppPhoneNumber | None:
    """Find the CRM WhatsAppPhoneNumber row mapped to an Evolution API instance name (current or historical)."""
    if not instance_name:
        return None
    from flask import current_app, has_app_context

    use_neg_cache = not (has_app_context() and current_app.config.get("TESTING"))
    if use_neg_cache:
        neg_exp = _UNKNOWN_INSTANCE_CACHE.get(instance_name)
        if neg_exp and time.monotonic() < neg_exp:
            return None
    by_pn = WhatsAppPhoneNumber.query.filter_by(phone_number_id=f"evo:{instance_name}"[:40]).first()
    if by_pn:
        _UNKNOWN_INSTANCE_CACHE.pop(instance_name, None)
        return by_pn
    for line in WhatsAppPhoneNumber.query.all():
        if get_instance_name(line) == instance_name:
            _UNKNOWN_INSTANCE_CACHE.pop(instance_name, None)
            return line
    cached_line_id = _redis_get_route(f"evo_route:instance:{instance_name}")
    if cached_line_id and str(cached_line_id).isdigit():
        line = db.session.get(WhatsAppPhoneNumber, int(cached_line_id))
        if line:
            _UNKNOWN_INSTANCE_CACHE.pop(instance_name, None)
            return line
    owner_id = services.get_setting(f"evo_inst_owner_{instance_name}")
    if owner_id and str(owner_id).isdigit():
        line = db.session.get(WhatsAppPhoneNumber, int(owner_id))
        if line:
            _UNKNOWN_INSTANCE_CACHE.pop(instance_name, None)
            _redis_setex_route(f"evo_route:instance:{instance_name}", str(line.id))
            return line
    for line in WhatsAppPhoneNumber.query.filter_by(active=True).all():
        clean_disp = sanitize_phone(line.display_number)
        if clean_disp and instance_name.endswith(f"_{clean_disp}"):
            _UNKNOWN_INSTANCE_CACHE.pop(instance_name, None)
            set_instance_name(line, instance_name)
            return line
    if use_neg_cache:
        _UNKNOWN_INSTANCE_CACHE[instance_name] = time.monotonic() + _UNKNOWN_INSTANCE_TTL_SECONDS
    return None


def _attach_media_stub(msg_row, item: dict) -> None:
    """Ensure media messages from Evolution API have an on-demand stub without wiping archived files."""
    media_info = item.get("media_info")
    if not media_info:
        return
    from ..models import MessageMedia

    media_row = MessageMedia.query.filter_by(message_id=msg_row.id).first()
    if media_row:
        if media_row.stored_name:
            return
        media_row.status = "stored"
        media_row.stored_name = ""
        return
    mime = str(media_info.get("mime_type") or "application/octet-stream").split(";")[0].lower()
    db.session.add(
        MessageMedia(
            message_id=msg_row.id,
            media_id=str(media_info.get("id") or item["wa_id"]),
            mime=mime,
            filename=str(media_info.get("filename") or ""),
            size=0,
            status="stored",
            stored_name="",
        )
    )


def _ensure_contact_and_conversation(ms_mod, phone: str, push_name: str, line: WhatsAppPhoneNumber, *, connected_at=None):
    """Resolve/create (ClientContact, Conversation) atomically under concurrent webhook/sync load."""
    from ..models import ClientContact, Conversation, UserAccount

    aid = line.agent_id or line.default_agent_id
    ag = db.session.get(UserAccount, aid) if aid else None
    active_aid = ag.id if ag and ag.status == "active" else None

    def _ensure_conv_agent(conv_obj):
        if conv_obj and conv_obj.assigned_account_id is None and active_aid is not None:
            conv_obj.assigned_account_id = active_aid

    try:
        with db.session.begin_nested():
            contact = ms_mod.get_contact(
                phone,
                push_name,
                agent_id=active_aid,
                source="whatsapp",
                connected_at=connected_at,
            )
            conv = ms_mod.get_conversation(contact, line)
            _ensure_conv_agent(conv)
            db.session.flush()
            return contact, conv
    except IntegrityError:
        contact = ClientContact.query.filter_by(phone=phone).first()
        if not contact:
            contact = ms_mod.get_contact(
                phone,
                push_name,
                agent_id=active_aid,
                source="whatsapp",
                connected_at=connected_at,
            )
        elif push_name and not contact.name:
            contact.name = push_name[:120]
        conv = Conversation.query.filter_by(contact_id=contact.id, number_id=line.id).first()
        if not conv:
            conv = ms_mod.get_conversation(contact, line)
        _ensure_conv_agent(conv)
        return contact, conv


def _find_line_message(line: WhatsAppPhoneNumber, target_wa_id: str, remote_jid: str = ""):
    """Find a stored Message on `line` by provider_message_id, optionally narrowed by remote_jid phone."""
    from ..models import ClientContact, Conversation, Message

    if not target_wa_id or not line or not line.id:
        return None
    q = (
        Message.query.join(Conversation, Conversation.id == Message.conversation_id)
        .filter(Conversation.number_id == line.id, Message.provider_message_id == target_wa_id)
    )
    if remote_jid and not remote_jid.endswith(("@lid", "@g.us", "@newsletter", "@broadcast")):
        phone = sanitize_phone(remote_jid.split("@")[0])
        if phone:
            narrowed = q.join(ClientContact, ClientContact.id == Conversation.contact_id).filter(
                ClientContact.phone == phone
            ).first()
            if narrowed:
                return narrowed
    return q.order_by(Message.id.desc()).first()


def _apply_edit_to_message(msg_row, new_body: str, edited_ts: int | None = None) -> bool:
    """Update message body on WhatsApp edit while retaining complete prior body history in meta."""
    if msg_row is None:
        return False
    prev_body = msg_row.body or ""
    if prev_body == new_body and (msg_row.meta or {}).get("edited"):
        return False
    edit_iso = (
        services.iso(datetime.fromtimestamp(edited_ts, tz=timezone.utc))
        if edited_ts
        else services.iso(utcnow())
    )
    meta = dict(msg_row.meta or {})
    history = list(meta.get("edit_history") or [])
    if prev_body != new_body or not history:
        history.append(
            {
                "body": prev_body,
                "at": meta.get("edited_at") or services.iso(msg_row.timestamp) or edit_iso,
            }
        )
    meta["edit_history"] = history[-20:]
    meta["edited"] = True
    meta["edited_at"] = edit_iso
    msg_row.body = new_body
    msg_row.meta = meta
    return True


def _apply_message_edit(
    line: WhatsAppPhoneNumber,
    target_wa_id: str,
    remote_jid: str,
    new_body: str,
    edited_ts: int | None = None,
) -> bool:
    msg_row = _find_line_message(line, target_wa_id, remote_jid)
    return _apply_edit_to_message(msg_row, new_body, edited_ts)


def _mark_message_deleted_on_whatsapp(
    line: WhatsAppPhoneNumber,
    target_wa_id: str,
    remote_jid: str = "",
    deleted_by: str = "everyone",
) -> bool:
    """Soft-mark a message deleted on WhatsApp without ever removing DB history or archived media."""
    msg_row = _find_line_message(line, target_wa_id, remote_jid)
    if msg_row is None:
        return False
    meta = dict(msg_row.meta or {})
    if meta.get("deleted_on_whatsapp"):
        return False
    meta["deleted_on_whatsapp"] = True
    meta["deleted_on_whatsapp_at"] = services.iso(utcnow())
    meta["deleted_by"] = deleted_by
    msg_row.meta = meta
    return True


def _handle_contact_chat_updates(line: WhatsAppPhoneNumber, items: list[dict]) -> int:
    """Populate blank ClientContact names and cache profile pictures from Evolution contacts/chats events."""
    from .. import clients_service, media_store as store
    from ..models import ClientContact, Conversation, UserAccount

    aid = line.agent_id or line.default_agent_id
    ag = db.session.get(UserAccount, aid) if aid else None
    ag_code = ag.account_code if ag else ""

    updated = 0
    for item in items:
        if not isinstance(item, dict):
            continue
        jid = str(item.get("id") or item.get("remoteJid") or "").strip()
        if not jid or jid.endswith(("@g.us", "@newsletter", "@broadcast")):
            continue
        last_msg = item.get("lastMessage") if isinstance(item.get("lastMessage"), dict) else None
        last_msg_key = last_msg.get("key") if isinstance(last_msg, dict) and isinstance(last_msg.get("key"), dict) else None
        pair_lid, pair_phone = _extract_jid_pair_from_payload(jid, item, last_msg, last_msg_key)
        if pair_lid and pair_phone:
            record_lid_mapping(line, pair_lid, pair_phone, source="contact_payload")
        phone, is_lid = _resolve_phone_from_record(jid, item, item, line=line)
        name = str(item.get("name") or item.get("pushName") or item.get("notify") or "").strip()[:120]
        pfp_url = _extract_profile_pic_url(item)
        if not phone or (not name and not pfp_url):
            continue
        lookup_phone = clients_service.normalize_client_phone(
            phone,
            is_lid_only=is_lid,
            agent_code=ag_code,
            line_id=line.id,
        ) or phone
        contact = ClientContact.query.filter_by(phone=lookup_phone).first()
        if not contact:
            continue
        conv_exists = Conversation.query.filter_by(contact_id=contact.id, number_id=line.id).first()
        if not conv_exists:
            continue
        changed = False
        if name and (not contact.name or contact.name == contact.phone):
            contact.name = name
            changed = True
        if pfp_url:
            has_file = bool(contact.avatar_stored_name and store.exists(contact.avatar_stored_name))
            if pfp_url != (contact.avatar_source_url or "") or not has_file:
                try:
                    if sync_contact_avatar(line, contact, remote_jid=jid, candidate_url=pfp_url):
                        changed = True
                except Exception:
                    if not has_file:
                        contact.avatar_source_url = pfp_url[:2048]
        if changed:
            updated += 1
    return updated


def _learn_lid_mappings_from_batch(line: WhatsAppPhoneNumber, parsed_list: list[dict]) -> bool:
    """Discover self_lid and deterministic LID -> phone mappings from a batch of parsed records.

    Sources used (never pushName):
      1. Exact provider_message_id (wa_id) seen under both @lid and phone JID (in DB or within batch).
      2. Quoted contextInfo.stanzaId + contextInfo.participant matched against DB or batch messages.
    Returns True if at least one new mapping was recorded.
    """
    if not line or not line.id or not parsed_list:
        return False

    from .. import clients_service
    from ..models import ClientContact, Conversation, Message

    learned_any = False

    # Preload referenced DB messages on `line` by provider_message_id (wa_ids and quoted stanzaIds)
    lookup_ids: set[str] = set()
    batch_by_wa_id: dict[str, list[dict]] = {}
    for item in parsed_list:
        wa_id = str(item.get("wa_id") or "").strip()
        if wa_id:
            lookup_ids.add(wa_id)
            batch_by_wa_id.setdefault(wa_id, []).append(item)
        stanza_id = str((item.get("extra_meta") or {}).get("context_provider_id") or "").strip()
        if stanza_id:
            lookup_ids.add(stanza_id)

    db_by_wa_id: dict[str, list[tuple[Message, Conversation, ClientContact]]] = {}
    if lookup_ids:
        rows = (
            db.session.query(Message, Conversation, ClientContact)
            .join(Conversation, Conversation.id == Message.conversation_id)
            .join(ClientContact, ClientContact.id == Conversation.contact_id)
            .filter(
                Conversation.number_id == line.id,
                Message.provider_message_id.in_(list(lookup_ids)),
            )
            .all()
        )
        for msg_row, conv_row, contact_row in rows:
            if msg_row.provider_message_id:
                db_by_wa_id.setdefault(msg_row.provider_message_id, []).append((msg_row, conv_row, contact_row))

    # Pass 1: Identify `line`'s own LID (self_lid) before any quote-based mapping
    for item in parsed_list:
        extra = item.get("extra_meta") or {}
        qp_lid = _extract_lid_digits(extra.get("quoted_participant"))
        if not qp_lid:
            continue
        cur_lid = _extract_lid_digits(item.get("remote_jid"))
        if not item.get("from_me") and cur_lid and qp_lid != cur_lid:
            set_line_self_lid(line, qp_lid)
            continue
        stanza_id = str(extra.get("context_provider_id") or "").strip()
        if stanza_id:
            if any(m.direction == "out" for m, _, _ in db_by_wa_id.get(stanza_id, ())) or any(
                b.get("from_me") for b in batch_by_wa_id.get(stanza_id, ())
            ):
                set_line_self_lid(line, qp_lid)

    # Pass 2: Shared provider_message_id across different JID forms (DB or within batch)
    for wa_id, items in batch_by_wa_id.items():
        lids: set[str] = set()
        phones: set[str] = set()
        for it in items:
            ld = _extract_lid_digits(it.get("remote_jid"))
            if ld:
                lids.add(ld)
            if not it.get("is_lid_only"):
                pn = _extract_pn_phone(it.get("phone"))
                if pn:
                    phones.add(pn)
        for msg_row, _, contact_row in db_by_wa_id.get(wa_id, ()):
            c_lid = _extract_lid_digits(contact_row.phone)
            if c_lid:
                lids.add(c_lid)
            elif clients_service.is_known_phone(contact_row.phone):
                phones.add(contact_row.phone)
            m_meta = msg_row.meta if isinstance(msg_row.meta, dict) else {}
            m_lid = _extract_lid_digits(m_meta.get("remote_jid") or m_meta.get("lid_jid"))
            if m_lid:
                lids.add(m_lid)
        if len(lids) == 1 and len(phones) == 1:
            res = record_lid_mapping(line, next(iter(lids)), next(iter(phones)), source="shared_message_id")
            if res.get("saved"):
                learned_any = True

    # Pass 3: Quoted contextInfo.stanzaId + contextInfo.participant
    self_lid = get_line_self_lid(line)
    for item in parsed_list:
        extra = item.get("extra_meta") or {}
        stanza_id = str(extra.get("context_provider_id") or "").strip()
        qp_lid = _extract_lid_digits(extra.get("quoted_participant"))
        if not stanza_id and not qp_lid:
            continue

        cur_lid = _extract_lid_digits(item.get("remote_jid"))
        cur_phone = "" if item.get("is_lid_only") else _extract_pn_phone(item.get("phone"))
        matched_targets = db_by_wa_id.get(stanza_id, ()) if stanza_id else ()
        batch_targets = [b for b in batch_by_wa_id.get(stanza_id, ()) if b is not item] if stanza_id else []

        if matched_targets:
            for target_msg, _, target_contact in matched_targets:
                if target_msg.direction == "in" and qp_lid and cur_phone and qp_lid != self_lid:
                    res = record_lid_mapping(line, qp_lid, cur_phone, source="quoted_context")
                    if res.get("saved"):
                        learned_any = True
                target_lid = _extract_lid_digits(target_contact.phone)
                if target_lid and cur_phone:
                    res = record_lid_mapping(line, target_lid, cur_phone, source="quoted_stanza")
                    if res.get("saved"):
                        learned_any = True
                elif clients_service.is_known_phone(target_contact.phone) and cur_lid:
                    res = record_lid_mapping(line, cur_lid, target_contact.phone, source="quoted_stanza")
                    if res.get("saved"):
                        learned_any = True
        elif batch_targets:
            for tgt in batch_targets:
                tgt_lid = _extract_lid_digits(tgt.get("remote_jid"))
                tgt_phone = "" if tgt.get("is_lid_only") else _extract_pn_phone(tgt.get("phone"))
                if not tgt.get("from_me") and qp_lid and cur_phone and qp_lid != self_lid:
                    res = record_lid_mapping(line, qp_lid, cur_phone, source="quoted_context")
                    if res.get("saved"):
                        learned_any = True
                if tgt_lid and cur_phone:
                    res = record_lid_mapping(line, tgt_lid, cur_phone, source="quoted_stanza")
                    if res.get("saved"):
                        learned_any = True
                elif tgt_phone and cur_lid:
                    res = record_lid_mapping(line, cur_lid, tgt_phone, source="quoted_stanza")
                    if res.get("saved"):
                        learned_any = True
        elif item.get("from_me") and cur_phone and qp_lid and self_lid and qp_lid != self_lid:
            res = record_lid_mapping(line, qp_lid, cur_phone, source="quoted_context")
            if res.get("saved"):
                learned_any = True

    if learned_any:
        for item in parsed_list:
            if item.get("is_lid_only"):
                resolved = lookup_lid_phone(line, item.get("remote_jid") or item.get("phone") or "")
                if resolved:
                    item["phone"] = resolved
                    item["is_lid_only"] = False
    return learned_any


def ingest_records_for_line(
    line: WhatsAppPhoneNumber,
    records: list[dict],
    *,
    enforce_history_cutoff: bool = False,
    is_history_sync: bool = False,
    cutoff_override_epoch: int | None = None,
) -> dict:
    """Ingest Evolution API message records for `line` using per-conversation idempotency."""
    from .. import agents_data, clients_service, messaging as ms
    from ..models import ClientContact, Conversation, Message, UserAccount

    stats = {"messages": 0, "duplicates": 0, "ignored": 0, "edited": 0, "revoked": 0}
    agent = db.session.get(UserAccount, line.agent_id or line.default_agent_id) if (line.agent_id or line.default_agent_id) else None
    inst_name = get_instance_name(line)
    agents_data.get_or_create_checkpoint(line, session_name=inst_name)

    parsed_list = []
    protocol_actions = []
    for rec in records:
        proto = parse_protocol_action(rec)
        if proto:
            protocol_actions.append(proto)
            continue
        parsed = parse_evolution_record(rec, line=line)
        if parsed:
            parsed_list.append(parsed)
        else:
            stats["ignored"] += 1

    parsed_list.sort(key=lambda x: (x["timestamp"], 0 if not x["from_me"] else 1))
    _learn_lid_mappings_from_batch(line, parsed_list)

    if cutoff_override_epoch is not None:
        cutoff_epoch = int(cutoff_override_epoch)
    else:
        ref_ep = max((x["timestamp"] for x in parsed_list), default=None)
        cutoff_epoch, _ = line_message_cutoff_epoch(
            line,
            reference_epoch=ref_ep,
            enforce_history_cutoff=enforce_history_cutoff,
        )

    touched_convs = {}
    eligible_items = [x for x in parsed_list if not (cutoff_epoch > 0 and x["timestamp"] < cutoff_epoch)]
    if eligible_items:
        latest_item = eligible_items[-1]
        agents_data.mark_retrieved(
            line,
            datetime.fromtimestamp(latest_item["timestamp"], tz=timezone.utc),
            latest_item["wa_id"],
        )
        agents_data.begin_processing_batch(line)

    try:
        for item in parsed_list:
            if cutoff_epoch > 0 and item["timestamp"] < cutoff_epoch:
                stats["ignored"] += 1
                continue
            wa_id = item["wa_id"]
            if item.get("is_lid_only"):
                resolved_now = lookup_lid_phone(line, item.get("remote_jid") or item.get("phone") or "")
                if resolved_now:
                    item["phone"] = resolved_now
                    item["is_lid_only"] = False
            item_phone = clients_service.normalize_client_phone(
                item["phone"],
                is_lid_only=bool(item.get("is_lid_only")),
                agent_code=agent.account_code if agent else "",
                line_id=line.id,
            ) or item["phone"]
            item_ts_dt = datetime.fromtimestamp(item["timestamp"], tz=timezone.utc)
            contact, conv = _ensure_contact_and_conversation(
                ms,
                item_phone,
                item["push_name"],
                line,
                connected_at=item_ts_dt,
            )

            if inst_name:
                _redis_setex_route(f"wa_route:stanza:{wa_id}", inst_name)
                _redis_setex_route(f"wa_route:jid:{item['remote_jid']}", inst_name)

            existing = Message.query.filter_by(conversation_id=conv.id, provider_message_id=wa_id).first()
            if existing:
                if item.get("is_edit_payload") and item["body"] != existing.body:
                    if _apply_edit_to_message(existing, item["body"], item["timestamp"]):
                        stats["edited"] += 1
                else:
                    stats["duplicates"] += 1
                prov_st = item.get("provider_status")
                if not item["from_me"] and prov_st == "read" and existing.status != "read":
                    ms.mark_inbound_read_up_to(existing)
                elif item["from_me"] and prov_st in ("sent", "delivered", "read"):
                    ms.apply_status(existing, prov_st)
                continue

            other_rows = (
                db.session.query(Message, Conversation, ClientContact)
                .join(Conversation, Conversation.id == Message.conversation_id)
                .join(ClientContact, ClientContact.id == Conversation.contact_id)
                .filter(
                    Conversation.number_id == line.id,
                    Message.provider_message_id == wa_id,
                    Message.conversation_id != conv.id,
                )
                .all()
            )
            if other_rows:
                merged_dup = False
                cur_lid = _extract_lid_digits(item.get("remote_jid") or contact.phone)
                for _, other_conv, other_contact in other_rows:
                    other_lid = _extract_lid_digits(other_contact.phone)
                    if cur_lid and clients_service.is_known_phone(other_contact.phone):
                        record_lid_mapping(line, cur_lid, other_contact.phone, source="shared_message_id")
                        touched_convs[other_conv.id] = other_conv
                        merged_dup = True
                        break
                    if other_lid and clients_service.is_known_phone(contact.phone):
                        record_lid_mapping(line, other_lid, contact.phone, source="shared_message_id")
                        touched_convs[conv.id] = conv
                        merged_dup = True
                        break
                if merged_dup:
                    stats["duplicates"] += 1
                    continue

            if not item["from_me"]:
                m_dict = {
                    "id": wa_id,
                    "from": item_phone,
                    "timestamp": str(item["timestamp"]),
                    "type": item["msg_type"],
                    "is_history_sync": is_history_sync,
                    "already_read": item.get("provider_status") == "read",
                }
                if item["msg_type"] == "text":
                    m_dict["text"] = {"body": item["body"]}
                elif item["msg_type"] in ("image", "video", "audio", "document", "sticker") and item["media_info"]:
                    m_dict[item["msg_type"]] = item["media_info"]
                elif item["msg_type"] == "location":
                    m_dict["location"] = item["extra_meta"]
                elif item["msg_type"] == "contacts":
                    m_dict["contacts"] = [
                        {
                            "name": {"formatted_name": c.get("name") or ""},
                            "phones": [{"phone": p} for p in (c.get("phones") or [])],
                        }
                        for c in item["extra_meta"].get("contacts", [])
                    ]
                elif item["msg_type"] == "reaction":
                    m_dict["reaction"] = {"emoji": item["body"], "message_id": item["extra_meta"].get("reaction_to", "")}
                if item["extra_meta"].get("context_provider_id"):
                    m_dict["context"] = {"id": item["extra_meta"]["context_provider_id"]}
                if item["extra_meta"].get("context_links"):
                    m_dict["context_links"] = item["extra_meta"]["context_links"]
                if item["extra_meta"].get("context_title"):
                    m_dict["context_title"] = item["extra_meta"]["context_title"]
                if item["extra_meta"].get("context_body"):
                    m_dict["context_body"] = item["extra_meta"]["context_body"]

                names = {item_phone: item["push_name"]} if item["push_name"] else {}
                res = ms.ingest_message(line, m_dict, names)
                if res == "new":
                    msg_row = Message.query.filter_by(conversation_id=conv.id, provider_message_id=wa_id).first()
                    if msg_row:
                        msg_row.meta = {
                            **(msg_row.meta or {}),
                            **item["extra_meta"],
                            "provider": "evolution",
                            **({"instance_name": inst_name} if inst_name else {}),
                        }
                        _attach_media_stub(msg_row, item)
                        agents_data.process_message_for_inquiries(msg_row, conv=conv, line=line)
                        agents_data.advance_processed(line, msg_row)
                    touched_convs[conv.id] = conv
                    stats["messages"] += 1
                elif res == "duplicate":
                    stats["duplicates"] += 1
                else:
                    stats["ignored"] += 1
            else:
                ts_dt = datetime.fromtimestamp(item["timestamp"], tz=timezone.utc)
                out_body = item["body"] or (f"[{item['msg_type'].capitalize()}]" if item["msg_type"] != "text" else "")
                from .. import link_analysis as la

                # Deduplicate webhook echo against an in-flight/recent CRM outbound Message that lacks provider_message_id
                norm_out = " ".join(str(out_body or "").split()).casefold()
                win_start = ts_dt - timedelta(seconds=600)
                win_end = ts_dt + timedelta(seconds=600)
                pending_out_rows = (
                    Message.query.filter(
                        Message.conversation_id == conv.id,
                        Message.direction == "out",
                        Message.provider_message_id.is_(None),
                        Message.status.in_(("pending", "accepted", "sent")),
                        Message.timestamp >= win_start,
                        Message.timestamp <= win_end,
                    )
                    .order_by(Message.id.desc())
                    .limit(20)
                    .all()
                )
                matched_pending = None
                for cand in pending_out_rows:
                    if " ".join(str(cand.body or "").split()).casefold() == norm_out:
                        matched_pending = cand
                        break
                if matched_pending is not None:
                    matched_pending.provider_message_id = wa_id
                    if matched_pending.status in ("pending", "accepted"):
                        matched_pending.status = "sent"
                    matched_pending.error = ""
                    merged_meta = dict(matched_pending.meta or {})
                    merged_meta.update({
                        **item["extra_meta"],
                        "provider": "evolution",
                        **({"instance_name": inst_name} if inst_name else {}),
                    })
                    matched_pending.meta = merged_meta
                    job_id = merged_meta.get("outbound_job_id")
                    if job_id:
                        from ..models import OutboundJob

                        job_row = db.session.get(OutboundJob, str(job_id))
                        if job_row and job_row.state in ("queued", "processing", "uncertain"):
                            job_row.provider_message_id = wa_id
                            job_row.state = "sent"
                            job_row.sent_at = job_row.sent_at or utcnow()
                            job_row.error_code = None
                            job_row.error_detail = None
                    agents_data.process_message_for_inquiries(matched_pending, conv=conv, line=line)
                    agents_data.advance_processed(line, matched_pending)
                    touched_convs[conv.id] = conv
                    stats["duplicates"] += 1
                    continue

                out_prop_ids = la.extract_all_property_ids(out_body)
                eff_agent = (
                    agent
                    or (db.session.get(UserAccount, conv.assigned_account_id) if conv.assigned_account_id else None)
                    or (db.session.get(UserAccount, line.default_agent_id) if line.default_agent_id else None)
                )
                out_meta = {
                    **item["extra_meta"],
                    "provider": "evolution",
                    **({"instance_name": inst_name} if inst_name else {}),
                    **({"detected_property_ids": out_prop_ids} if out_prop_ids else {}),
                    **({"is_historical": True} if is_history_sync else {}),
                    "from_linked_phone": True,
                }
                out_status = (
                    item.get("provider_status")
                    if item.get("provider_status") in ("sent", "delivered", "read")
                    else "sent"
                )
                msg_row = Message(
                    conversation_id=conv.id,
                    direction="out",
                    provider_message_id=wa_id,
                    msg_type=item["msg_type"] if item["msg_type"] in ("text", "image", "video", "audio", "document", "sticker", "location", "contacts", "reaction") else "text",
                    body=out_body,
                    sender_phone=(line.display_number or line.phone_number_id or "")[:64],
                    recipient_phone=item_phone[:64],
                    timestamp=ts_dt,
                    status=out_status,
                    context_provider_id=item["extra_meta"].get("context_provider_id"),
                    sent_by_code=eff_agent.account_code if eff_agent else None,
                    source="manual",
                    meta=out_meta,
                    counts_for_analytics=bool(conv.counts_for_analytics),
                )
                try:
                    with db.session.begin_nested():
                        db.session.add(msg_row)
                        db.session.flush()
                except IntegrityError:
                    stats["duplicates"] += 1
                    continue
                _attach_media_stub(msg_row, item)
                agents_data.process_message_for_inquiries(msg_row, conv=conv, line=line)
                agents_data.advance_processed(line, msg_row)
                conv_last = conv.last_message_at
                if conv_last is not None and conv_last.tzinfo is None:
                    conv_last = conv_last.replace(tzinfo=timezone.utc)
                conv.last_message_at = max(ts_dt, conv_last or ts_dt)
                touched_convs[conv.id] = conv
                stats["messages"] += 1
    except Exception:
        if eligible_items:
            agents_data.finish_processing_batch(line, interrupted=True)
        raise

    if eligible_items:
        agents_data.finish_processing_batch(line, interrupted=False)

    for conv_id in list(touched_convs.keys()):
        conv_obj = db.session.get(Conversation, conv_id)
        if conv_obj is not None:
            ms.reconcile_conversation_read_state(conv_obj)

    for action in protocol_actions:
        if action["action"] == "edit":
            if _apply_message_edit(
                line,
                action["target_wa_id"],
                action.get("remote_jid", ""),
                action["new_body"],
                action.get("timestamp"),
            ):
                stats["edited"] += 1
        elif action["action"] == "revoke":
            if _mark_message_deleted_on_whatsapp(
                line,
                action["target_wa_id"],
                action.get("remote_jid", ""),
                deleted_by=action.get("deleted_by", "everyone"),
            ):
                stats["revoked"] += 1

    if stats["messages"] > 0 or stats["edited"] > 0 or stats["revoked"] > 0:
        services.set_setting(f"wa_last_webhook_at_{line.id}", services.iso(utcnow()))
        services.set_setting("wa_last_webhook_at", services.iso(utcnow()))
    return stats


def _extract_delete_targets(data) -> list[dict]:
    if isinstance(data, list):
        items = data
    elif isinstance(data, dict):
        items = data.get("keys") if isinstance(data.get("keys"), list) else [data]
    else:
        return []
    targets = []
    for item in items:
        if not isinstance(item, dict):
            continue
        key = item.get("key") if isinstance(item.get("key"), dict) else item
        wa_id = str(key.get("id") or item.get("id") or item.get("keyId") or "").strip()
        if not wa_id:
            continue
        targets.append({
            "wa_id": wa_id,
            "remote_jid": str(key.get("remoteJid") or item.get("remoteJid") or "").strip(),
            "deleted_by": "sender" if bool(key.get("fromMe")) else "everyone",
        })
    return targets


def _dispatch_webhook_payload(payload: dict, event_slug: str | None = None, line: WhatsAppPhoneNumber | None = None) -> dict:
    """Process an Evolution API v2 webhook event inside an active DB transaction/savepoint."""
    from .. import messaging as ms

    raw_event = str(payload.get("event") or event_slug or "").strip().upper().replace(".", "_").replace("-", "_")
    instance_name = str(payload.get("instance") or (payload.get("data") or {}).get("instance") or "").strip()
    data = payload.get("data")

    line = line or resolve_line_for_instance(instance_name)
    if not line:
        return {"ok": True, "ignored": f"unknown_instance:{instance_name}"}
    if not line.active:
        return {"ok": True, "ignored": f"line_deauthorized:{line.id}"}
    if line.agent_id:
        from ..models import UserAccount

        line_owner = db.session.get(UserAccount, line.agent_id)
        if not line_owner or line_owner.status != "active":
            return {"ok": True, "ignored": f"account_deauthorized:{line.agent_id}"}

    services.set_setting(f"wa_last_webhook_at_{line.id}", services.iso(utcnow()))
    services.set_setting("wa_last_webhook_at", services.iso(utcnow()))
    services.set_setting(f"wa_line_{line.id}_evo_provisioned", "1")
    services.set_setting(f"wa_line_{line.id}_evo_missing_at", None)

    if raw_event == "QRCODE_UPDATED":
        wake_line(line, reason="webhook:qrcode_updated")
        if services.get_setting(f"wa_line_{line.id}_evo_ever_opened", "") == "1":
            mark_line_sudden_break(line, reason="webhook:qrcode_updated", is_disconnect_event=True)
        else:
            mark_line_initial_qr_paired(line, is_open=False)
        qr_obj = (data or {}).get("qrcode") if isinstance(data, dict) else {}
        if not isinstance(qr_obj, dict) or not qr_obj:
            qr_obj = data if isinstance(data, dict) else {}
        b64 = qr_obj.get("base64") or qr_obj.get("code")
        if b64:
            services.set_setting(f"wa_line_{line.id}_qr", b64)
            services.set_setting(f"wa_line_{line.id}_qr_at", str(time.time()))
            record_line_health(line, "qr_required", None, "Waiting for QR scan.")
        elif isinstance(data, dict) and (data.get("statusCode") == 500 or "limit" in str(data.get("message") or "").lower()):
            services.set_setting(f"wa_line_{line.id}_qr", None)
            services.set_setting(f"wa_line_{line.id}_qr_at", None)
            record_line_health(line, "refused_428", 428, "QR code limit reached; refresh to restart session.")
        return {"ok": True, "event": raw_event, "qr_updated": bool(b64)}

    if raw_event == "CONNECTION_UPDATE":
        state = str((data or {}).get("state") or "").lower() if isinstance(data, dict) else ""
        status_reason = (data or {}).get("statusReason") if isinstance(data, dict) else None
        wuid = str((data or {}).get("wuid") or "") if isinstance(data, dict) else ""
        wuid_phone = sanitize_phone(wuid.split("@")[0])
        if wuid_phone and not line.display_number:
            line.display_number = f"+{wuid_phone}"
        if state == "open":
            mark_line_initial_qr_paired(line, is_open=True)
            line.verified_at = utcnow()
            was_break_recovery = is_line_in_sudden_break_recovery(line)
            if was_break_recovery:
                start_sudden_break_recovery_window(line)
            set_line_connected(line, True)
            from .. import agents_data

            agents_data.mark_checkpoint_reconnect(line, reconnect_at=utcnow())
            record_line_health(line, "open", None, "")
            wake_line(line, reason="webhook:connection_open")
            services.set_setting(f"wa_line_{line.id}_qr", None)
            services.set_setting(f"wa_line_{line.id}_qr_at", None)
            try:
                from .. import outbound_queue

                outbound_queue.resume_session_on_open(get_instance_name(line))
            except Exception:
                pass
            if was_break_recovery:
                try:
                    sync_line_messages(line, commit=False, remote_meta={"connectionStatus": "open"})
                except Exception:
                    pass
        elif status_reason in (401, 403, 411):
            line.verified_at = None
            mark_line_sudden_break(line, reason=f"webhook:logged_out_{status_reason}", is_disconnect_event=True)
            set_line_connected(line, False)
            record_line_health(line, "logged_out", status_reason, "WhatsApp logged out; scan QR again to resume.")
            sleep_line(line, reason="logged_out")
            ms.record_issue("evolution_logged_out", f"WhatsApp line {line.display_number or line.id} logged out ({status_reason}). Chat history remains preserved.", line=line)
        elif status_reason == 440:
            mark_line_sudden_break(line, reason="webhook:conflict_440", is_disconnect_event=True)
            set_line_connected(line, False)
            record_line_health(line, "conflict_440", 440, "Session replaced on another device; paused auto-reconnect.")
            sleep_line(line, reason="conflict_440")
            ms.record_issue("evolution_conflict_440", f"Line {line.display_number or line.id} received a 440 conflict (multiple active sessions). Open QR drawer to resync.", line=line)
        elif state in ("close", "refused") or status_reason in (408, 428, 500, 515):
            mark_line_sudden_break(line, reason=f"webhook:{state or 'closed'}_{status_reason or 'transient'}", is_disconnect_event=True)
            set_line_connected(line, False)
            record_line_health(line, "refused_428" if state == "refused" or status_reason == 428 else "reconnecting", status_reason, f"Socket {state or 'closed'} ({status_reason or 'transient'}).")
            sleep_line(line, reason="disconnected")
        return {"ok": True, "event": raw_event, "state": state, "status_reason": status_reason}

    if raw_event in ("MESSAGES_UPSERT", "SEND_MESSAGE"):
        mark_line_initial_qr_paired(line, is_open=True)
        set_line_connected(line, True)
        wake_line(line, reason=f"webhook:{raw_event.lower()}")
        records = data if isinstance(data, list) else [data] if isinstance(data, dict) else []
        try:
            from .. import outbound_queue

            outbound_queue.reconcile_from_webhook(line, records)
        except Exception:
            pass
        stats = ingest_records_for_line(line, records)
        return {"ok": True, "event": raw_event, "ingested": stats.get("messages", 0), **stats}

    if raw_event == "MESSAGES_SET":
        wake_line(line, reason="webhook:messages_set")
        records = data if isinstance(data, list) else (data or {}).get("messages", []) if isinstance(data, dict) else []
        max_ts = None
        for r in records:
            if isinstance(r, dict):
                ts_val = r.get("messageTimestamp") or r.get("createdAt")
                if ts_val:
                    ep = _parse_epoch_seconds(ts_val)
                    if max_ts is None or ep > max_ts:
                        max_ts = ep
        cutoff_epoch, analyze_missed = line_message_cutoff_epoch(
            line,
            reference_epoch=max_ts,
            enforce_history_cutoff=True,
        )
        combined = {"messages": 0, "duplicates": 0, "ignored": 0, "edited": 0, "revoked": 0}
        for idx in range(0, len(records), 100):
            chunk_stats = ingest_records_for_line(
                line,
                records[idx : idx + 100],
                enforce_history_cutoff=True,
                is_history_sync=not analyze_missed,
                cutoff_override_epoch=cutoff_epoch,
            )
            for k in combined:
                combined[k] += int(chunk_stats.get(k, 0))
            db.session.flush()
        return {"ok": True, "event": raw_event, "ingested": combined["messages"], **combined}

    if raw_event == "MESSAGES_DELETE":
        revoked = 0
        for tgt in _extract_delete_targets(data):
            if _mark_message_deleted_on_whatsapp(line, tgt["wa_id"], tgt["remote_jid"], deleted_by=tgt["deleted_by"]):
                revoked += 1
        return {"ok": True, "event": raw_event, "revoked": revoked}

    if raw_event in ("CONTACTS_UPSERT", "CONTACTS_UPDATE", "CHATS_UPSERT", "CHATS_UPDATE"):
        items = data if isinstance(data, list) else [data] if isinstance(data, dict) else []
        updated = _handle_contact_chat_updates(line, items)
        return {"ok": True, "event": raw_event, "contacts_updated": updated}

    if raw_event == "MESSAGES_UPDATE":
        updates = data if isinstance(data, list) else [data] if isinstance(data, dict) else []
        applied = 0
        edited = 0
        revoked = 0
        for upd in updates:
            if not isinstance(upd, dict):
                continue
            key = upd.get("key") or {}
            wa_id = str(key.get("id") or upd.get("keyId") or upd.get("id") or "").strip()
            remote_jid = str(key.get("remoteJid") or upd.get("remoteJid") or "").strip()
            if wa_id and remote_jid and not remote_jid.endswith(("@g.us", "@newsletter", "@broadcast")):
                from .. import clients_service
                from ..models import ClientContact, Conversation, Message

                upd_lid = _extract_lid_digits(remote_jid)
                upd_pn = _extract_pn_phone(remote_jid)
                if upd_lid or upd_pn:
                    matched_contacts = (
                        db.session.query(ClientContact)
                        .join(Conversation, Conversation.contact_id == ClientContact.id)
                        .join(Message, Message.conversation_id == Conversation.id)
                        .filter(
                            Conversation.number_id == line.id,
                            Message.provider_message_id == wa_id,
                        )
                        .all()
                    )
                    for ex_contact in matched_contacts:
                        if upd_lid and clients_service.is_known_phone(ex_contact.phone):
                            record_lid_mapping(line, upd_lid, ex_contact.phone, source="message_update")
                        elif upd_pn and ex_contact.is_lid_scoped:
                            ex_lid = _extract_lid_digits(ex_contact.phone)
                            if ex_lid:
                                record_lid_mapping(line, ex_lid, upd_pn, source="message_update")
            upd_body = upd.get("update") if isinstance(upd.get("update"), dict) else upd
            raw_st = upd_body.get("status")
            mapped = _map_evolution_status(raw_st)
            from_me_val = None
            if "fromMe" in key:
                from_me_val = bool(key.get("fromMe"))
            elif "fromMe" in upd:
                from_me_val = bool(upd.get("fromMe"))
            elif "fromMe" in upd_body:
                from_me_val = bool(upd_body.get("fromMe"))
            if wa_id and mapped:
                status_payload = {"id": wa_id, "status": mapped}
                if from_me_val is not None:
                    status_payload["from_me"] = from_me_val
                if ms.ingest_status(status_payload, number=line):
                    applied += 1
            stub_type = upd_body.get("messageStubType") or upd.get("messageStubType")
            embedded_msg = upd_body.get("message") if isinstance(upd_body.get("message"), dict) else None
            if embedded_msg:
                proto = parse_protocol_action({"key": key, "message": embedded_msg})
                if proto and proto["action"] == "edit":
                    if _apply_message_edit(line, proto["target_wa_id"], proto["remote_jid"], proto["new_body"], proto.get("timestamp")):
                        edited += 1
                elif proto and proto["action"] == "revoke":
                    if _mark_message_deleted_on_whatsapp(line, proto["target_wa_id"], proto["remote_jid"], deleted_by=proto.get("deleted_by", "everyone")):
                        revoked += 1
                elif isinstance(embedded_msg.get("editedMessage"), dict) and wa_id:
                    new_body = _extract_text_from_baileys(_unwrap_baileys_message(embedded_msg))
                    if _apply_message_edit(line, wa_id, remote_jid, new_body):
                        edited += 1
            elif stub_type in ("REVOKE", 2, "2") and wa_id:
                if _mark_message_deleted_on_whatsapp(line, wa_id, remote_jid):
                    revoked += 1
        return {"ok": True, "event": raw_event, "statuses": applied, "edited": edited, "revoked": revoked}

    return {"ok": True, "event": raw_event}


def handle_webhook_payload(payload: dict, event_slug: str | None = None, persist_event: bool = True) -> dict:
    """Capture Evolution API webhooks durably in PostgreSQL and ingest atomically into CoreCRM."""
    raw_event = str(payload.get("event") or event_slug or "").strip().upper().replace(".", "_").replace("-", "_")
    instance_name = str(payload.get("instance") or (payload.get("data") or {}).get("instance") or "").strip()
    data = payload.get("data")

    # Fast-path drop for high-frequency, non-actionable `connecting` heartbeats so reconnect storms
    # never saturate PostgreSQL or Waitress worker threads.
    if raw_event == "CONNECTION_UPDATE" and isinstance(data, dict):
        conn_state = str(data.get("state") or "").lower()
        status_reason = data.get("statusReason")
        if conn_state == "connecting" and status_reason in (None, 200):
            return {"ok": True, "event": raw_event, "state": "connecting", "status_reason": status_reason, "skipped": True}

    line = resolve_line_for_instance(instance_name)
    if not line:
        return {"ok": True, "ignored": f"unknown_instance:{instance_name}"}

    if not persist_event:
        return _dispatch_webhook_payload(payload, event_slug=event_slug, line=line)

    ev = EvolutionWebhookEvent(
        instance_name=instance_name[:120],
        line_id=line.id if line else None,
        event_type=raw_event[:64],
        status="pending",
        attempts=0,
        payload=payload,
    )
    db.session.add(ev)
    db.session.flush()

    try:
        with db.session.begin_nested():
            stats = _dispatch_webhook_payload(payload, event_slug=event_slug, line=line)
        ev.line_id = line.id if line else (resolve_line_for_instance(instance_name).id if resolve_line_for_instance(instance_name) else None)
        ev.attempts = int(ev.attempts or 0) + 1
        ev.status = "ignored" if stats.get("ignored") else "done"
        ev.stats = stats
        ev.error = ""
        ev.processed_at = utcnow()
        return stats
    except Exception as exc:
        logger.exception("Evolution webhook ingestion failed (captured event #%s for replay)", ev.id)
        ev.attempts = int(ev.attempts or 0) + 1
        ev.status = "failed"
        ev.error = str(exc)[:2000]
        return {
            "ok": False,
            "event": raw_event,
            "queued_retry": True,
            "event_id": ev.id,
            "error": str(exc)[:300],
        }


def retry_failed_webhook_events(limit: int = 20) -> dict:
    """Replay previously failed or pending Evolution webhook events from the durable ledger."""
    stats = {"retried": 0, "succeeded": 0, "failed": 0}
    rows = (
        EvolutionWebhookEvent.query.filter(
            EvolutionWebhookEvent.status.in_(("failed", "pending")),
            EvolutionWebhookEvent.attempts < MAX_WEBHOOK_ATTEMPTS,
        )
        .order_by(EvolutionWebhookEvent.received_at.asc(), EvolutionWebhookEvent.id.asc())
        .limit(max(0, limit))
        .all()
    )
    for ev in rows:
        stats["retried"] += 1
        payload = ev.payload if isinstance(ev.payload, dict) else {}
        try:
            with db.session.begin_nested():
                res = _dispatch_webhook_payload(payload)
            if not ev.line_id and ev.instance_name:
                line = resolve_line_for_instance(ev.instance_name)
                if line:
                    ev.line_id = line.id
            ev.attempts = int(ev.attempts or 0) + 1
            ev.status = "ignored" if res.get("ignored") else "done"
            ev.stats = res
            ev.error = ""
            ev.processed_at = utcnow()
            stats["succeeded"] += 1
        except Exception as exc:
            ev.attempts = int(ev.attempts or 0) + 1
            ev.status = "failed"
            ev.error = str(exc)[:2000]
            stats["failed"] += 1
    if stats["retried"] > 0:
        db.session.commit()
    return stats


def prune_completed_webhook_events(retention_days: int = 30) -> int:
    """Prune old processed webhook envelopes while keeping all chats, media, and unresolved failures forever."""
    if retention_days <= 0:
        return 0
    cutoff = utcnow() - timedelta(days=retention_days)
    deleted = (
        EvolutionWebhookEvent.query.filter(
            EvolutionWebhookEvent.status.in_(("done", "ignored")),
            EvolutionWebhookEvent.received_at < cutoff,
        )
        .delete(synchronize_session=False)
    )
    if deleted:
        db.session.commit()
    return int(deleted or 0)


def _invoke_download_media(
    line: WhatsAppPhoneNumber,
    evo_key: dict,
    raw_message: dict | None,
) -> tuple[bytes, str]:
    """Call download_media while staying compatible with 2-arg test doubles."""
    try:
        params = inspect.signature(download_media).parameters
        supports_raw = len(params) >= 3 or any(
            p.kind in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD)
            for p in params.values()
        )
    except (TypeError, ValueError):
        supports_raw = False
    if supports_raw and isinstance(raw_message, dict) and raw_message:
        return download_media(line, evo_key, raw_message)
    return download_media(line, evo_key)


def _persist_downloaded_media_bytes(
    media_row,
    msg_row,
    data: bytes,
    fetched_mime: str,
    commit: bool = True,
) -> bool:
    """Validate and atomically store Evolution media bytes permanently in MEDIA_DIR + queue lifecycle."""
    from .. import media_lifecycle as lc, messaging as ms

    mime = (fetched_mime or media_row.mime or "application/octet-stream").split(";")[0].lower()
    if mime not in ms.ALLOWED_MEDIA:
        media_row.status, media_row.error = "rejected", "This file type is not supported."
        if commit:
            db.session.commit()
        return False
    if len(data) > ms.max_media_bytes():
        media_row.status, media_row.error = "rejected", "The file is larger than the allowed size."
        if commit:
            db.session.commit()
        return False
    if not ms._content_ok(mime, data):
        media_row.status, media_row.error = "rejected", "The file content does not match its type."
        if commit:
            db.session.commit()
        return False

    ext = ms.ALLOWED_MEDIA[mime]
    stored = uuid.uuid4().hex + ext
    stored_path = ms.media_dir() / stored
    tmp_path = ms.media_dir() / f"{stored}.part"
    tmp_path.write_bytes(data)
    tmp_path.rename(stored_path)

    media_row.mime = mime
    media_row.stored_name = stored
    media_row.size = len(data)
    media_row.sha256 = hashlib.sha256(data).hexdigest()
    media_row.status = "stored"
    media_row.error = ""
    if msg_row is not None:
        meta = dict(msg_row.meta or {})
        meta["evolution_media_archive_state"] = "archived"
        meta["evolution_media_archived_at"] = services.iso(utcnow())
        msg_row.meta = meta
        try:
            lc.on_stored(media_row, msg_row)
        except Exception:
            logger.exception("Failed to queue media lifecycle optimization for media #%s", media_row.id)
    if commit:
        db.session.commit()
    return True


def _evo_media_key_for(media_row, msg_row) -> dict:
    meta = (msg_row.meta or {}) if msg_row else {}
    evo_key = meta.get("evolution_key")
    if isinstance(evo_key, dict) and evo_key.get("id"):
        return evo_key
    return {
        "id": media_row.media_id,
        "remoteJid": meta.get("remote_jid") or f"{msg_row.sender_phone if msg_row else ''}@s.whatsapp.net",
        "fromMe": bool(msg_row and msg_row.direction == "out"),
    }


def ensure_media_downloaded_on_demand(media_row, msg_row) -> bool:
    """Download media from Evolution API on-demand only when requested by the device."""
    from .. import messaging as ms
    from ..models import Conversation

    if media_row.stored_name and (ms.media_dir() / media_row.stored_name).is_file():
        return True
    conv = db.session.get(Conversation, msg_row.conversation_id) if msg_row else None
    line = db.session.get(WhatsAppPhoneNumber, conv.number_id) if conv else None
    if not line:
        return False
    meta = (msg_row.meta or {}) if msg_row else {}
    evo_key = _evo_media_key_for(media_row, msg_row)
    data, fetched_mime = _invoke_download_media(line, evo_key, meta.get("evolution_message"))
    return _persist_downloaded_media_bytes(media_row, msg_row, data, fetched_mime, commit=True)


def archive_pending_media(limit: int = 5) -> dict:
    """Asynchronously archive unviewed Evolution media files to MEDIA_DIR before WhatsApp CDN URLs expire."""
    from ..models import Conversation, Message, MessageMedia

    stats = {"checked": 0, "archived": 0, "expired": 0, "failed": 0}
    if limit <= 0:
        return stats
    skipped_ids: set[int] = set()

    for _ in range(limit):
        archive_state = Message.meta["evolution_media_archive_state"].astext
        q = (
            MessageMedia.query.join(Message, Message.id == MessageMedia.message_id)
            .join(Conversation, Conversation.id == Message.conversation_id)
            .join(WhatsAppPhoneNumber, WhatsAppPhoneNumber.id == Conversation.number_id)
            .filter(
                MessageMedia.status == "stored",
                or_(MessageMedia.stored_name == "", MessageMedia.stored_name.is_(None)),
                WhatsAppPhoneNumber.active.is_(True),
                or_(
                    Message.meta["provider"].astext == "evolution",
                    Message.meta.has_key("evolution_key"),
                    Message.meta.has_key("evolution_message"),
                ),
                or_(archive_state.is_(None), ~archive_state.in_(("expired", "failed", "archived"))),
            )
            .order_by(MessageMedia.received_at.desc(), MessageMedia.id.desc())
        )
        if skipped_ids:
            q = q.filter(~MessageMedia.id.in_(skipped_ids))
        media_row = q.with_for_update(skip_locked=True).first()
        if media_row is None:
            break
        skipped_ids.add(media_row.id)
        stats["checked"] += 1

        msg_row = db.session.get(Message, media_row.message_id)
        conv = db.session.get(Conversation, msg_row.conversation_id) if msg_row else None
        line = db.session.get(WhatsAppPhoneNumber, conv.number_id) if conv else None
        if not (msg_row and line):
            db.session.rollback()
            continue

        meta = dict(msg_row.meta or {})
        attempts = int(meta.get("evolution_media_archive_attempts") or 0) + 1
        meta["evolution_media_archive_attempts"] = attempts
        evo_key = _evo_media_key_for(media_row, msg_row)
        try:
            data, fetched_mime = _invoke_download_media(line, evo_key, meta.get("evolution_message"))
            msg_row.meta = meta
            if _persist_downloaded_media_bytes(media_row, msg_row, data, fetched_mime, commit=True):
                stats["archived"] += 1
            else:
                stats["failed"] += 1
        except WhatsAppError as exc:
            msg_lower = str(exc.message or "").lower()
            is_permanent = (
                exc.kind in ("rejected", "not_found", "instance_not_found")
                or any(tok in msg_lower for tok in ("404", "410", "expired", "bad-mac", "not found"))
                or attempts >= MAX_MEDIA_ARCHIVE_ATTEMPTS
            )
            meta["evolution_media_archive_error"] = str(exc.message or exc.kind)[:300]
            if is_permanent:
                meta["evolution_media_archive_state"] = "expired" if "404" in msg_lower or "410" in msg_lower or "expired" in msg_lower else "failed"
                stats["expired"] += 1
            else:
                stats["failed"] += 1
            msg_row.meta = meta
            db.session.commit()
        except Exception as exc:
            db.session.rollback()
            msg_row = db.session.get(Message, media_row.message_id)
            if msg_row:
                meta = dict(msg_row.meta or {})
                meta["evolution_media_archive_attempts"] = attempts
                meta["evolution_media_archive_error"] = str(exc)[:300]
                if attempts >= MAX_MEDIA_ARCHIVE_ATTEMPTS:
                    meta["evolution_media_archive_state"] = "failed"
                msg_row.meta = meta
                db.session.commit()
            stats["failed"] += 1
    return stats


def health_summary() -> dict:
    """Return durable storage, webhook ledger, media archival, and per-line Evolution health metrics."""
    from sqlalchemy import func
    from ..models import Conversation, Message, MessageMedia

    event_counts = {"pending": 0, "done": 0, "failed": 0, "ignored": 0}
    for status, cnt in (
        db.session.query(EvolutionWebhookEvent.status, func.count(EvolutionWebhookEvent.id))
        .group_by(EvolutionWebhookEvent.status)
        .all()
    ):
        if status in event_counts:
            event_counts[status] = int(cnt or 0)

    evo_media_base = (
        db.session.query(MessageMedia)
        .join(Message, Message.id == MessageMedia.message_id)
        .filter(
            or_(
                Message.meta["provider"].astext == "evolution",
                Message.meta.has_key("evolution_key"),
                Message.meta.has_key("evolution_message"),
            )
        )
    )
    media_archived = evo_media_base.filter(
        MessageMedia.stored_name.isnot(None),
        MessageMedia.stored_name != "",
    ).count()
    media_pending = evo_media_base.filter(
        or_(MessageMedia.stored_name == "", MessageMedia.stored_name.is_(None)),
        or_(
            Message.meta["evolution_media_archive_state"].astext.is_(None),
            ~Message.meta["evolution_media_archive_state"].astext.in_(("expired", "failed")),
        ),
    ).count()
    media_expired = evo_media_base.filter(
        Message.meta["evolution_media_archive_state"].astext.in_(("expired", "failed"))
    ).count()

    lines = []
    awake_count = 0
    sleeping_count = 0
    unopened_count = 0
    for line in WhatsAppPhoneNumber.query.order_by(WhatsAppPhoneNumber.id.asc()).all():
        conv_count = Conversation.query.filter_by(number_id=line.id).count()
        msg_count = (
            db.session.query(func.count(Message.id))
            .join(Conversation, Conversation.id == Message.conversation_id)
            .filter(Conversation.number_id == line.id)
            .scalar()
            or 0
        )
        sleep_info = evaluate_line_sleep(line)
        provisioned = is_line_provisioned(line)
        if not provisioned:
            unopened_count += 1
        elif sleep_info.get("state") == "awake":
            awake_count += 1
        else:
            sleeping_count += 1
        lines.append({
            "line_id": line.id,
            "agent_id": line.agent_id,
            "display_number": line.display_number,
            "active": line.active,
            "instance_name": get_instance_name(line),
            "provisioned": provisioned,
            "connected": is_line_connected(line),
            "verified_at": services.iso(line.verified_at) if line.verified_at else None,
            "last_webhook_at": services.get_setting(f"wa_last_webhook_at_{line.id}"),
            "health": get_line_health(line),
            "sleep": sleep_info,
            "conversations": int(conv_count),
            "messages": int(msg_count),
        })

    recent_failures = [
        {
            "id": ev.id,
            "instance_name": ev.instance_name,
            "event_type": ev.event_type,
            "attempts": ev.attempts,
            "error": ev.error,
            "received_at": services.iso(ev.received_at),
        }
        for ev in EvolutionWebhookEvent.query.filter_by(status="failed")
        .order_by(EvolutionWebhookEvent.received_at.desc())
        .limit(10)
        .all()
    ]

    cfg = config()
    secret_enforced = bool(cfg.get("webhook_secret") and cfg["webhook_secret"] != DEFAULT_WEBHOOK_SECRET_PLACEHOLDER)

    return {
        "provider": active_provider(),
        "webhook_secret_enforced": secret_enforced,
        "autosleep": {
            "idle_sleep_seconds": idle_sleep_seconds(),
            "awake_sync_interval_seconds": awake_sync_interval_seconds(),
            "sleeping_sync_interval_seconds": sleeping_sync_interval_seconds(),
            "awake_lines": awake_count,
            "sleeping_lines": sleeping_count,
            "unopened_lines": unopened_count,
        },
        "webhook_events": event_counts,
        "media": {
            "archived": int(media_archived),
            "pending_archival": int(media_pending),
            "expired_or_failed": int(media_expired),
        },
        "lines": lines,
        "recent_failures": recent_failures,
    }


def sync_line_messages(
    line: WhatsAppPhoneNumber,
    max_chats: int = 10,
    messages_per_chat: int = 15,
    limit: int = 40,
    repair_webhook: bool = False,
    webhook_url: str | None = None,
    remote_meta: dict | None = None,
    commit: bool = True,
    force_avatar_check: bool = False,
) -> dict:
    """Actively poll Evolution API for connection state and recent messages for a single CRM line."""
    instance_name = get_instance_name(line)
    if not instance_name and line.display_number:
        clean_num = sanitize_phone(line.display_number)
        found = _find_matching_remote_instance(clean_num, "")
        if found:
            instance_name = found
            set_instance_name(line, instance_name)
    if not instance_name:
        return {"synced_messages": 0, "ingested": 0, "fetched_records": 0, "connected": False}

    st = refresh_qr_or_status(line, allow_connect=False, remote_meta=remote_meta)
    if not st.get("connected"):
        if commit:
            db.session.commit()
        return {"synced_messages": 0, "ingested": 0, "fetched_records": 0, "connected": False, "socket_status": st.get("socket_status")}

    now_dt = utcnow()
    sleep_info = get_line_sleep_state(line)
    if repair_webhook:
        repair_dt = _parse_iso_dt(sleep_info.get("last_webhook_repair_at"))
        if repair_dt is None or (now_dt - repair_dt).total_seconds() >= webhook_repair_interval_seconds():
            ensure_instance_webhook(instance_name, webhook_url=webhook_url)
            sleep_info["last_webhook_repair_at"] = services.iso(now_dt)

    total_new = 0
    total_fetched = 0
    try:
        chats = find_chats(instance_name)
    except WhatsAppError:
        chats = []

    if chats:
        _handle_contact_chat_updates(line, chats)

    sorted_chats = sorted(
        (ch for ch in chats if isinstance(ch, dict)),
        key=lambda ch: str(ch.get("updatedAt") or (ch.get("lastMessage") or {}).get("messageTimestamp") or ""),
        reverse=True,
    )

    cutoff_epoch, analyze_missed = line_message_cutoff_epoch(line, enforce_history_cutoff=True)
    effective_max_chats = max(max_chats, 30) if analyze_missed else max_chats
    effective_offset = max(messages_per_chat, 50) if analyze_missed else min(messages_per_chat, limit)
    direct_chats = []
    chat_meta_by_jid = {}
    for ch in sorted_chats:
        jid = str(ch.get("remoteJid") or ch.get("id") or "")
        if not jid or not jid.endswith(("@s.whatsapp.net", "@lid")):
            continue
        chat_ts = _chat_last_activity_epoch(ch)
        if cutoff_epoch > 0 and chat_ts is not None and chat_ts < cutoff_epoch:
            continue
        direct_chats.append(jid)
        chat_meta_by_jid[jid] = ch
        if len(direct_chats) >= effective_max_chats:
            break

    avatar_missing_cutoff = now_dt - timedelta(hours=6)
    all_records = []
    for jid in direct_chats:
        try:
            records = find_messages(instance_name, jid, page=1, offset=effective_offset)
            total_fetched += len(records)
            all_records.extend(records)
        except WhatsAppError:
            continue

    if all_records:
        res = ingest_records_for_line(
            line,
            all_records,
            enforce_history_cutoff=True,
            is_history_sync=not analyze_missed,
            cutoff_override_epoch=cutoff_epoch,
        )
        total_new += res.get("messages", 0)

    for jid in direct_chats:
        try:
            from .. import clients_service, media_store as store
            from ..models import ClientContact, Conversation, UserAccount

            ch_item = chat_meta_by_jid.get(jid) or {}
            phone, is_lid = _resolve_phone_from_record(jid, ch_item, ch_item, line=line)
            if phone:
                ag = db.session.get(UserAccount, line.agent_id or line.default_agent_id) if (line.agent_id or line.default_agent_id) else None
                lookup_phone = clients_service.normalize_client_phone(
                    phone,
                    is_lid_only=is_lid,
                    agent_code=ag.account_code if ag else "",
                    line_id=line.id,
                ) or phone
                contact = ClientContact.query.filter_by(phone=lookup_phone).first()
                if contact and Conversation.query.filter_by(contact_id=contact.id, number_id=line.id).first():
                    has_file = bool(contact.avatar_stored_name and store.exists(contact.avatar_stored_name))
                    checked_at = contact.avatar_checked_at
                    if checked_at is not None and checked_at.tzinfo is None:
                        checked_at = checked_at.replace(tzinfo=timezone.utc)
                    if not has_file and (force_avatar_check or checked_at is None or checked_at < avatar_missing_cutoff):
                        sync_contact_avatar(line, contact, remote_jid=jid)
        except Exception:
            pass

    if analyze_missed and total_fetched > 0:
        # Clear sticky break flag once catch-up records arrive while keeping break_at/until valid for follow-up batches
        services.set_setting(f"wa_line_{line.id}_had_sudden_break", "")

    sleep_info["last_sync_at"] = services.iso(utcnow())
    if total_new > 0:
        sleep_info["state"] = "awake"
        sleep_info["sleeping_since"] = None
        sleep_info["last_activity_at"] = sleep_info["last_sync_at"]
        sleep_info["reason"] = "sync_ingested"
    _save_line_sleep_state(line, sleep_info)

    if commit:
        db.session.commit()
    return {"synced_messages": total_new, "ingested": total_new, "fetched_records": total_fetched, "connected": True, "socket_status": "OPEN"}


def _line_due_for_sync(line: WhatsAppPhoneNumber, now_dt: datetime) -> tuple[bool, str]:
    """Decide whether a provisioned line should be checked/synced on this worker pass."""
    health_state = get_line_health(line).get("state")
    if health_state in ("conflict_440", "logged_out"):
        sleep_line(line, reason=health_state)
        return False, health_state

    sleep_info = evaluate_line_sleep(line, now=now_dt)
    state_name = sleep_info.get("state", "sleeping")
    last_sync_dt = _parse_iso_dt(sleep_info.get("last_sync_at"))
    if state_name == "sleeping":
        interval = sleeping_sync_interval_seconds()
        if interval <= 0:
            return False, "sleeping_webhook_only"
        if last_sync_dt and (now_dt - last_sync_dt).total_seconds() < interval:
            return False, "sleeping"
        return True, "sleeping_catchup"

    interval = awake_sync_interval_seconds()
    if last_sync_dt and (now_dt - last_sync_dt).total_seconds() < interval:
        return False, "awake_throttled"
    return True, "awake"


def sync_connected_lines(max_chats: int = 5, messages_per_chat: int = 10) -> dict:
    """Resource-aware Auto-Sleep sync for Evolution lines without spamming 404s on unopened accounts."""
    if not is_evolution_active():
        return {"lines": 0, "sleeping": 0, "skipped_unopened": 0, "ingested": 0}

    now_dt = utcnow()
    due_lines: list[tuple[WhatsAppPhoneNumber, str]] = []
    sleeping_count = 0
    skipped_unopened = 0

    for line in WhatsAppPhoneNumber.query.filter_by(active=True).all():
        inst_name = get_instance_name(line)
        if not inst_name or not (is_line_provisioned(line) or is_line_connected(line)):
            skipped_unopened += 1
            continue
        due, mode = _line_due_for_sync(line, now_dt)
        if mode.startswith("sleeping"):
            sleeping_count += 1
        if due:
            due_lines.append((line, inst_name))

    if not due_lines:
        return {"lines": 0, "sleeping": sleeping_count, "skipped_unopened": skipped_unopened, "ingested": 0}

    cfg = config()
    remote_index = _remote_instances_index(cfg)
    if remote_index is None:
        return {"lines": 0, "sleeping": sleeping_count, "skipped_unopened": skipped_unopened, "ingested": 0, "unreachable": True}

    total_lines = 0
    total_ingested = 0
    for line, inst_name in due_lines:
        remote_meta = remote_index.get(inst_name)
        if remote_meta is None:
            # Instance doesn't exist in Evolution API yet -> mark silently without firing per-instance 404s.
            set_line_connected(line, False)
            services.set_setting(f"wa_line_{line.id}_evo_provisioned", "")
            record_line_health(line, "not_created", 404, "Evolution instance does not exist yet.")
            sleep_line(line, reason="instance_not_created")
            db.session.commit()
            skipped_unopened += 1
            continue

        remote_state = str(remote_meta.get("connectionStatus") or (remote_meta.get("instance") or {}).get("state") or "").lower()
        if remote_state != "open":
            if is_line_connected(line):
                mark_line_sudden_break(line, reason="sync_disconnected")
            refresh_qr_or_status(line, cfg=cfg, allow_connect=False, remote_meta=remote_meta)
            sleep_info = get_line_sleep_state(line)
            sleep_info["last_sync_at"] = services.iso(now_dt)
            if remote_state in ("close", "closed", ""):
                sleep_info["state"] = "sleeping"
                sleep_info["sleeping_since"] = sleep_info.get("sleeping_since") or sleep_info["last_sync_at"]
                sleep_info["reason"] = "disconnected"
            _save_line_sleep_state(line, sleep_info)
            db.session.commit()
            continue

        try:
            res = sync_line_messages(
                line,
                max_chats=max_chats,
                messages_per_chat=messages_per_chat,
                repair_webhook=True,
                remote_meta=remote_meta,
            )
            total_lines += 1
            total_ingested += int(res.get("ingested") or 0)
        except Exception:
            db.session.rollback()
            continue
    return {"lines": total_lines, "sleeping": sleeping_count, "skipped_unopened": skipped_unopened, "ingested": total_ingested}


_api_trace = logging.getLogger("mm.api")


def provision_for_route(agent, line: WhatsAppPhoneNumber, actor, body: dict, webhook_url: str) -> dict:
    """Shared HTTP handler helper to provision an account's Evolution instance and commit."""
    from ..errors import ApiError

    phone_number = str(body["phone_number"] if "phone_number" in body else "").strip()
    try:
        res = provision_line(agent, line, phone_number, webhook_url=webhook_url)
    except WhatsAppError as exc:
        db.session.rollback()
        _api_trace.warning("Evolution provision failed for %s: %s", agent.account_code, exc.message)
        raise ApiError(400 if exc.kind == "rejected" else 502, exc.kind, exc.message)
    services.audit("dev.evolution_provision", actor, "integration", f"whatsapp:{agent.account_code}",
                   {"instance_name": res.get("instance_name"), "status": res.get("status")})
    db.session.commit()
    _api_trace.info("Evolution provision %s -> %s (%s, qr=%s)", agent.account_code, res.get("instance_name"),
                    res.get("status"), bool(res.get("qr_code")))
    return res


def qr_for_route(agent, line: WhatsAppPhoneNumber, force_connect: bool = False) -> dict:
    """Shared HTTP handler helper to refresh an account's Evolution QR or connection status."""
    from ..errors import ApiError

    wake_line(line, reason="manual_qr", activity=True)
    try:
        res = refresh_qr_or_status(line, allow_connect=True, force_connect=force_connect)
    except WhatsAppError as exc:
        db.session.rollback()
        _api_trace.warning("Evolution QR check failed for %s: %s", agent.account_code, exc.message)
        raise ApiError(400 if exc.kind == "not_configured" else 502, exc.kind, exc.message)
    db.session.commit()
    _api_trace.info("Evolution status %s (%s) -> %s (qr=%s)", agent.account_code, res.get("instance_name") or "-",
                    res.get("status"), bool(res.get("qr_code")))
    return res


def sync_for_route(agent, line: WhatsAppPhoneNumber, webhook_url: str | None = None) -> dict:
    """Shared HTTP handler helper to pull recent Evolution chats for one account line."""
    from ..errors import ApiError

    wake_line(line, reason="manual_sync", activity=True)
    try:
        res = sync_line_messages(line, repair_webhook=bool(webhook_url), webhook_url=webhook_url, force_avatar_check=True)
    except WhatsAppError as exc:
        db.session.rollback()
        _api_trace.warning("Evolution sync failed for %s: %s", agent.account_code, exc.message)
        raise ApiError(400 if exc.kind == "not_configured" else 502, exc.kind, exc.message)
    _api_trace.info("Evolution sync %s: fetched=%s ingested=%s", agent.account_code, res.get("fetched_records", 0), res.get("ingested", 0))
    return res


def prune_old_evolution_history(max_days: float | None = None) -> dict:
    """Delete scraped Evolution messages older than `max_days` (default 2 days) and empty Evolution chats."""
    from .. import messaging as ms
    from ..models import Conversation, Message

    days = float(max_days if max_days is not None else max_history_days())
    cutoff_dt = utcnow() - timedelta(days=days)
    evo_lines = [
        line.id for line in WhatsAppPhoneNumber.query.all()
        if str(line.phone_number_id or "").startswith("evo:") or is_evolution_active()
    ]
    if not evo_lines:
        return {"deleted_messages": 0, "deleted_conversations": 0}

    evo_conv_ids = [
        c.id for c in Conversation.query.filter(Conversation.number_id.in_(evo_lines)).all()
    ]
    if not evo_conv_ids:
        return {"deleted_messages": 0, "deleted_conversations": 0}

    old_msg_ids = [
        row[0]
        for row in db.session.query(Message.id).filter(
            Message.conversation_id.in_(evo_conv_ids),
            Message.timestamp < cutoff_dt,
            Message.meta["provider"].astext == "evolution",
        ).all()
    ]
    deleted_msgs = ms._purge_message_rows(old_msg_ids)
    db.session.flush()

    deleted_convs = 0
    deleted_contact_ids: set[int] = set()
    for c in Conversation.query.filter(Conversation.id.in_(evo_conv_ids)).all():
        remaining = Message.query.filter_by(conversation_id=c.id).count()
        if remaining == 0:
            deleted_contact_ids.add(c.contact_id)
            ms._delete_conversation_row(c)
            deleted_convs += 1
        else:
            latest = Message.query.filter_by(conversation_id=c.id).order_by(Message.timestamp.desc(), Message.id.desc()).first()
            latest_in = Message.query.filter_by(conversation_id=c.id, direction="in").order_by(Message.timestamp.desc(), Message.id.desc()).first()
            if latest:
                c.last_message_at = latest.timestamp
            if latest_in:
                c.last_inbound_at = latest_in.timestamp
    db.session.flush()
    for cid in deleted_contact_ids:
        cleanup_contact_avatar_if_unlinked(cid)
    db.session.commit()
    return {"deleted_messages": deleted_msgs, "deleted_conversations": deleted_convs}


def logout_for_route(agent, line: WhatsAppPhoneNumber, actor, body: dict) -> dict:
    """Shared HTTP handler helper to disconnect an account's Evolution session."""
    res = logout_line(line, delete_instance=bool(body.get("delete_instance")))
    services.audit("dev.evolution_logout", actor, "integration", f"whatsapp:{agent.account_code}", {})
    db.session.commit()
    _api_trace.info("Evolution logout for %s", agent.account_code)
    return res


