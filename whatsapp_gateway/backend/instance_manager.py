"""Multi-agent Evolution API v2 instance lifecycle & Passive Mirroring controller."""
import json
import logging
import re
from typing import Any, Optional

from config import get_redis, settings
from evolution_client import EvolutionAPIError, EvolutionClient
from models import AgentInstance, MirroredMessage, SyncDiagnosticLog, db, utcnow

logger = logging.getLogger(__name__)

# Mandatory Passive Mirroring flags so linked phones never lose notifications or unread badges
# and Evolution API stays zero-bloat (no group flood, no full history dump).
PASSIVE_MIRROR_SETTINGS: dict[str, Any] = {
    "rejectCall": False,
    "msgCall": "",
    "groupsIgnore": True,
    "alwaysOnline": False,
    "readMessages": False,
    "readStatus": False,
    "syncFullHistory": False,
}

MIRROR_WEBHOOK_EVENTS: list[str] = [
    "QRCODE_UPDATED",
    "MESSAGES_UPSERT",
    "MESSAGES_UPDATE",
    "MESSAGES_DELETE",
    "SEND_MESSAGE",
    "CHATS_UPDATE",
    "CONTACTS_UPSERT",
    "CONNECTION_UPDATE",
    "ERRORS",
]

DEV_MONITOR_CHANNEL = "dev_monitor:events"


def sanitize_phone(phone: str) -> str:
    return re.sub(r"\D+", "", phone or "")


def build_instance_name(agent_id: str, phone_number: str) -> str:
    clean_agent = re.sub(r"[^a-zA-Z0-9_-]+", "_", str(agent_id).strip()).strip("_").lower()
    clean_phone = sanitize_phone(phone_number)
    return f"agent_{clean_agent}_{clean_phone}"


def publish_monitor_event(event_type: str, payload: dict[str, Any]) -> None:
    """Publish real-time updates to Redis Pub/Sub for the Dev & Owner SSE console."""
    try:
        envelope = {
            "type": event_type,
            "ts": utcnow().isoformat(),
            "data": payload,
        }
        get_redis().publish(DEV_MONITOR_CHANNEL, json.dumps(envelope, default=str))
    except Exception as exc:  # pragma: no cover - defensive fallback
        logger.warning("Failed to publish monitor event %s: %s", event_type, exc)


def _log_diag(
    instance_id: Optional[int],
    event_type: str,
    message: str,
    severity: str = "INFO",
    source: str = "INSTANCE_MANAGER",
    status_code: Optional[int] = None,
    payload: Optional[dict] = None,
) -> None:
    log = SyncDiagnosticLog(
        instance_id=instance_id,
        event_type=event_type,
        source=source,
        severity=severity,
        status_code=status_code,
        message=message,
        payload=payload,
    )
    db.session.add(log)


def build_webhook_config() -> dict[str, Any]:
    return {
        "enabled": True,
        "url": settings.internal_webhook_base_url,
        "byEvents": True,
        "base64": False,
        "headers": (
            {"x-webhook-secret": settings.webhook_shared_secret}
            if settings.webhook_shared_secret
            else {}
        ),
        "events": list(MIRROR_WEBHOOK_EVENTS),
    }


class InstanceManager:
    """Manages multi-agent QR provisioning, passive mirror settings, and socket controls."""

    def __init__(self, client: Optional[EvolutionClient] = None):
        self.client = client or EvolutionClient()

    def provision_agent_instance(
        self,
        agent_id: str,
        agent_name: str,
        phone_number: str,
        proxy_config: Optional[dict[str, Any]] = None,
        fetch_qr: bool = True,
    ) -> AgentInstance:
        clean_phone = sanitize_phone(phone_number)
        if not clean_phone:
            raise ValueError("Valid phone_number with digits is required.")

        instance_name = build_instance_name(agent_id, clean_phone)
        instance = AgentInstance.query.filter_by(instance_name=instance_name).first()
        if instance is None:
            instance = AgentInstance(
                agent_id=str(agent_id),
                agent_name=agent_name,
                phone_number=clean_phone,
                instance_name=instance_name,
                socket_status="CREATED",
                proxy_config=proxy_config,
                mirror_settings=dict(PASSIVE_MIRROR_SETTINGS),
            )
            db.session.add(instance)
            db.session.flush()
        else:
            instance.agent_name = agent_name
            if proxy_config is not None:
                instance.proxy_config = proxy_config

        webhook_cfg = build_webhook_config()
        create_payload: dict[str, Any] = {
            "instanceName": instance_name,
            "integration": "WHATSAPP-BAILEYS",
            "qrcode": fetch_qr,
            "number": clean_phone,
            **PASSIVE_MIRROR_SETTINGS,
            "webhook": webhook_cfg,
        }
        if proxy_config:
            create_payload["proxyHost"] = proxy_config.get("host")
            create_payload["proxyPort"] = str(proxy_config.get("port", ""))
            create_payload["proxyProtocol"] = proxy_config.get("protocol", "http")
            create_payload["proxyUsername"] = proxy_config.get("username", "")
            create_payload["proxyPassword"] = proxy_config.get("password", "")

        try:
            resp = self.client.create_instance(create_payload)
            inst_meta = resp.get("instance", {}) if isinstance(resp, dict) else {}
            instance.evolution_instance_id = inst_meta.get("instanceId") or instance.evolution_instance_id
            qr_data = resp.get("qrcode", {}) if isinstance(resp, dict) else {}
            if isinstance(qr_data, dict) and (qr_data.get("base64") or qr_data.get("pairingCode")):
                instance.qr_code_base64 = qr_data.get("base64")
                instance.pairing_code = qr_data.get("pairingCode")
                instance.qr_updated_at = utcnow()
                instance.socket_status = "QR_REQUIRED"
        except EvolutionAPIError as exc:
            # 403/409 when instance already exists in Evolution API -> enforce settings & webhook idempotently
            if exc.status_code not in (403, 409):
                _log_diag(instance.id, "PROVISION_FAILED", exc.message, severity="ERROR", status_code=exc.status_code)
                db.session.commit()
                raise
            logger.info("Instance %s already exists in Evolution API; enforcing passive mirror settings and webhook.", instance_name)
            try:
                self.client.set_webhook(instance.instance_name, webhook_cfg)
            except EvolutionAPIError as wh_exc:
                logger.warning("Could not update webhook on existing instance %s: %s", instance_name, wh_exc)

        self.enforce_mirror_settings(instance)

        if fetch_qr and not instance.qr_code_base64:
            try:
                self.refresh_qr_code(instance)
            except EvolutionAPIError as exc:
                logger.warning("Initial QR fetch failed for %s: %s", instance_name, exc)

        _log_diag(
            instance.id,
            "INSTANCE_PROVISIONED",
            f"Provisioned passive mirror instance {instance_name} with readMessages=False, alwaysOnline=False.",
            payload={"mirror_settings": PASSIVE_MIRROR_SETTINGS},
        )
        db.session.commit()
        publish_monitor_event("instance_updated", instance.to_dict(include_qr=True))
        return instance

    def enforce_mirror_settings(self, instance: AgentInstance) -> dict:
        """Guarantee readMessages=False, alwaysOnline=False, groupsIgnore=True, syncFullHistory=False."""
        resp = self.client.set_settings(instance.instance_name, dict(PASSIVE_MIRROR_SETTINGS))
        instance.mirror_settings = dict(PASSIVE_MIRROR_SETTINGS)
        instance.settings_synced_at = utcnow()
        return resp

    def refresh_qr_code(self, instance: AgentInstance, use_pairing_code: bool = False) -> dict[str, Any]:
        phone = instance.phone_number if use_pairing_code else None
        resp = self.client.connect_instance(instance.instance_name, phone_number=phone)
        base64_qr = resp.get("base64") or resp.get("code")
        pairing_code = resp.get("pairingCode")

        if base64_qr or pairing_code:
            instance.qr_code_base64 = base64_qr
            instance.pairing_code = pairing_code
            instance.qr_updated_at = utcnow()
            instance.socket_status = "QR_REQUIRED"
        elif isinstance(resp.get("instance"), dict) and resp["instance"].get("state") == "open":
            instance.socket_status = "OPEN"
            instance.qr_code_base64 = None
            instance.pairing_code = None

        db.session.commit()
        publish_monitor_event("qr_updated", instance.to_dict(include_qr=True))
        return instance.to_dict(include_qr=True)

    def soft_restart_instance(self, instance: AgentInstance) -> dict[str, Any]:
        resp = self.client.restart_instance(instance.instance_name)
        instance.socket_status = "CONNECTING"
        _log_diag(
            instance.id,
            "SOFT_RESTART",
            f"Manual/automated soft restart triggered for {instance.instance_name}.",
            severity="WARN",
        )
        db.session.commit()
        publish_monitor_event("instance_updated", instance.to_dict())
        return {"status": "restarting", "evolution_response": resp, "instance": instance.to_dict()}

    def logout_and_wipe_instance(self, instance: AgentInstance, delete_in_evolution: bool = False) -> dict[str, Any]:
        try:
            self.client.logout_instance(instance.instance_name)
        except EvolutionAPIError as exc:
            logger.warning("Logout warning for %s (continuing wipe): %s", instance.instance_name, exc)

        if delete_in_evolution:
            try:
                self.client.delete_instance(instance.instance_name)
            except EvolutionAPIError as exc:
                logger.warning("Delete warning for %s: %s", instance.instance_name, exc)

        instance.socket_status = "QR_REQUIRED"
        instance.qr_code_base64 = None
        instance.pairing_code = None
        instance.phone_online = False
        instance.reconnect_attempts = 0
        _log_diag(
            instance.id,
            "SESSION_WIPED",
            f"Logged out and wiped stale Baileys auth state for {instance.instance_name}.",
            severity="WARN",
        )
        db.session.commit()
        publish_monitor_event("instance_updated", instance.to_dict())
        return instance.to_dict()

    @staticmethod
    def validate_chat_modify_target(instance_id: int, remote_jid: str, wa_message_id: str, from_me: bool) -> bool:
        """
        Case D guard: Never issue chatModify / markMessageAsRead unless the exact
        (id, fromMe, remoteJid) tuple is verified in PostgreSQL. Missing lastMessages
        metadata triggers mass linked-device logouts on WhatsApp.
        """
        if not (instance_id and remote_jid and wa_message_id):
            return False
        exists = (
            db.session.query(MirroredMessage.id)
            .filter_by(
                instance_id=instance_id,
                remote_jid=remote_jid,
                wa_message_id=wa_message_id,
                from_me=from_me,
            )
            .first()
        )
        return exists is not None
