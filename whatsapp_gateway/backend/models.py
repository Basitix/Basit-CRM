"""SQLAlchemy PostgreSQL schema for Multi-Agent WhatsApp Passive Mirroring & Diagnostics."""
from datetime import datetime, timezone
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import relationship

db = SQLAlchemy()

JSONType = JSON().with_variant(JSONB(), "postgresql")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def ensure_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


class AgentInstance(db.Model):
    __tablename__ = "agent_instances"

    id = Column(Integer, primary_key=True)
    agent_id = Column(String(64), nullable=False, index=True)
    agent_name = Column(String(128), nullable=False)
    phone_number = Column(String(32), nullable=False)
    instance_name = Column(String(128), nullable=False, unique=True, index=True)
    evolution_instance_id = Column(String(128), nullable=True)
    avatar_url = Column(Text, nullable=True)

    socket_status = Column(String(32), nullable=False, default="CREATED", index=True)
    last_disconnect_code = Column(Integer, nullable=True)
    last_disconnect_reason = Column(Text, nullable=True)
    last_bad_session_at = Column(DateTime(timezone=True), nullable=True)

    qr_code_base64 = Column(Text, nullable=True)
    pairing_code = Column(String(32), nullable=True)
    qr_updated_at = Column(DateTime(timezone=True), nullable=True)

    phone_battery = Column(Integer, nullable=True)
    phone_plugged = Column(Boolean, nullable=True)
    phone_online = Column(Boolean, nullable=False, default=False)

    last_heartbeat_at = Column(DateTime(timezone=True), nullable=True)
    last_message_at = Column(DateTime(timezone=True), nullable=True)
    reconnect_attempts = Column(Integer, nullable=False, default=0)
    next_retry_at = Column(DateTime(timezone=True), nullable=True)

    proxy_config = Column(JSONType, nullable=True)
    mirror_settings = Column(JSONType, nullable=False, default=dict)
    settings_synced_at = Column(DateTime(timezone=True), nullable=True)

    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)

    chats = relationship("MirroredChat", back_populates="instance", cascade="all, delete-orphan")
    messages = relationship("MirroredMessage", back_populates="instance", cascade="all, delete-orphan")
    diagnostic_logs = relationship("SyncDiagnosticLog", back_populates="instance", cascade="all, delete-orphan")

    def to_dict(self, include_qr: bool = False) -> dict:
        data = {
            "id": self.id,
            "agent_id": self.agent_id,
            "agent_name": self.agent_name,
            "phone_number": self.phone_number,
            "instance_name": self.instance_name,
            "evolution_instance_id": self.evolution_instance_id,
            "avatar_url": self.avatar_url,
            "socket_status": self.socket_status,
            "last_disconnect_code": self.last_disconnect_code,
            "last_disconnect_reason": self.last_disconnect_reason,
            "pairing_code": self.pairing_code,
            "qr_updated_at": self.qr_updated_at.isoformat() if self.qr_updated_at else None,
            "phone_battery": self.phone_battery,
            "phone_plugged": self.phone_plugged,
            "phone_online": self.phone_online,
            "last_heartbeat_at": self.last_heartbeat_at.isoformat() if self.last_heartbeat_at else None,
            "last_message_at": self.last_message_at.isoformat() if self.last_message_at else None,
            "reconnect_attempts": self.reconnect_attempts,
            "mirror_settings": self.mirror_settings,
            "settings_synced_at": self.settings_synced_at.isoformat() if self.settings_synced_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }
        if include_qr:
            data["qr_code_base64"] = self.qr_code_base64
        return data


class MirroredChat(db.Model):
    __tablename__ = "mirrored_chats"
    __table_args__ = (
        UniqueConstraint("instance_id", "remote_jid", name="uq_mirrored_chat_instance_jid"),
        Index("ix_mirrored_chats_last_msg", "instance_id", "last_message_at"),
    )

    id = Column(Integer, primary_key=True)
    instance_id = Column(Integer, ForeignKey("agent_instances.id", ondelete="CASCADE"), nullable=False, index=True)
    remote_jid = Column(String(128), nullable=False, index=True)
    contact_name = Column(String(256), nullable=True)
    profile_pic_url = Column(Text, nullable=True)
    is_group = Column(Boolean, nullable=False, default=False)
    unread_count = Column(Integer, nullable=False, default=0)

    last_message_at = Column(DateTime(timezone=True), nullable=True, index=True)
    last_scanned_at = Column(DateTime(timezone=True), nullable=True)
    last_message_preview = Column(Text, nullable=True)
    last_message_from_me = Column(Boolean, nullable=True)
    lead_tag = Column(String(64), nullable=True, index=True)

    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)

    instance = relationship("AgentInstance", back_populates="chats")
    messages = relationship("MirroredMessage", back_populates="chat", cascade="all, delete-orphan")

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "instance_id": self.instance_id,
            "instance_name": self.instance.instance_name if self.instance else None,
            "agent_id": self.instance.agent_id if self.instance else None,
            "agent_name": self.instance.agent_name if self.instance else None,
            "remote_jid": self.remote_jid,
            "contact_name": self.contact_name or self.remote_jid.split("@")[0],
            "profile_pic_url": self.profile_pic_url,
            "is_group": self.is_group,
            "unread_count": self.unread_count,
            "last_message_at": self.last_message_at.isoformat() if self.last_message_at else None,
            "last_scanned_at": self.last_scanned_at.isoformat() if self.last_scanned_at else None,
            "last_message_preview": self.last_message_preview,
            "last_message_from_me": self.last_message_from_me,
            "lead_tag": self.lead_tag,
        }


class MirroredMessage(db.Model):
    __tablename__ = "mirrored_messages"
    __table_args__ = (
        UniqueConstraint("instance_id", "wa_message_id", name="uq_mirrored_msg_instance_wa_id"),
        Index("ix_mirrored_msg_chat_ts", "chat_id", "message_timestamp"),
        Index("ix_mirrored_msg_sync_source", "instance_id", "sync_source", "captured_at"),
    )

    id = Column(Integer, primary_key=True)
    instance_id = Column(Integer, ForeignKey("agent_instances.id", ondelete="CASCADE"), nullable=False, index=True)
    chat_id = Column(Integer, ForeignKey("mirrored_chats.id", ondelete="CASCADE"), nullable=False, index=True)
    remote_jid = Column(String(128), nullable=False, index=True)
    wa_message_id = Column(String(128), nullable=False, index=True)

    from_me = Column(Boolean, nullable=False, default=False)
    sender_role = Column(String(24), nullable=False, default="CUSTOMER")  # CUSTOMER | AGENT_PHONE | CRM_API
    participant_jid = Column(String(128), nullable=True)

    message_type = Column(String(32), nullable=False, default="text")
    body = Column(Text, nullable=True)
    caption = Column(Text, nullable=True)

    media_url = Column(Text, nullable=True)
    media_mime_type = Column(String(128), nullable=True)
    media_local_path = Column(Text, nullable=True)
    media_status = Column(String(24), nullable=False, default="NONE")  # NONE | PENDING | PERSISTED | FAILED

    quoted_wa_message_id = Column(String(128), nullable=True)
    quoted_preview = Column(Text, nullable=True)

    ack_status = Column(String(24), nullable=False, default="PENDING")  # PENDING | SERVER_ACK | DELIVERY_ACK | READ | ERROR
    ack_code = Column(Integer, nullable=False, default=1)

    sync_source = Column(
        String(32),
        nullable=False,
        default="LIVE_WEBHOOK",
    )  # LIVE_WEBHOOK | ACTIVE_SCANNER_BACKFILL | HISTORY_SYNC | DEEP_HISTORY_PULL

    is_deleted_on_phone = Column(Boolean, nullable=False, default=False)
    deleted_at = Column(DateTime(timezone=True), nullable=True)
    edit_history = Column(JSONType, nullable=False, default=list)
    raw_payload = Column(JSONType, nullable=True)

    message_timestamp = Column(DateTime(timezone=True), nullable=False, default=utcnow, index=True)
    captured_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)

    instance = relationship("AgentInstance", back_populates="messages")
    chat = relationship("MirroredChat", back_populates="messages")

    def to_dict(self, include_raw: bool = False) -> dict:
        data = {
            "id": self.id,
            "instance_id": self.instance_id,
            "chat_id": self.chat_id,
            "remote_jid": self.remote_jid,
            "wa_message_id": self.wa_message_id,
            "from_me": self.from_me,
            "sender_role": self.sender_role,
            "participant_jid": self.participant_jid,
            "message_type": self.message_type,
            "body": self.body,
            "caption": self.caption,
            "media_mime_type": self.media_mime_type,
            "media_local_path": self.media_local_path,
            "media_status": self.media_status,
            "quoted_wa_message_id": self.quoted_wa_message_id,
            "quoted_preview": self.quoted_preview,
            "ack_status": self.ack_status,
            "ack_code": self.ack_code,
            "sync_source": self.sync_source,
            "is_deleted_on_phone": self.is_deleted_on_phone,
            "deleted_at": self.deleted_at.isoformat() if self.deleted_at else None,
            "edit_history": self.edit_history or [],
            "message_timestamp": self.message_timestamp.isoformat() if self.message_timestamp else None,
            "captured_at": self.captured_at.isoformat() if self.captured_at else None,
        }
        if include_raw:
            data["raw_payload"] = self.raw_payload
        return data


class SyncDiagnosticLog(db.Model):
    __tablename__ = "sync_diagnostic_logs"
    __table_args__ = (
        Index("ix_diag_logs_instance_created", "instance_id", "created_at"),
    )

    id = Column(Integer, primary_key=True)
    instance_id = Column(Integer, ForeignKey("agent_instances.id", ondelete="CASCADE"), nullable=True, index=True)
    event_type = Column(String(64), nullable=False, index=True)
    source = Column(String(32), nullable=False, default="WEBHOOK")  # WEBHOOK | GAP_SCANNER | RECOVERY | MEMORY_WATCHDOG | HISTORY_SYNC
    severity = Column(String(16), nullable=False, default="INFO")  # INFO | WARN | ERROR | CRITICAL
    status_code = Column(Integer, nullable=True)
    latency_ms = Column(Integer, nullable=True)
    message = Column(Text, nullable=False)
    payload = Column(JSONType, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, index=True)

    instance = relationship("AgentInstance", back_populates="diagnostic_logs")

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "instance_id": self.instance_id,
            "event_type": self.event_type,
            "source": self.source,
            "severity": self.severity,
            "status_code": self.status_code,
            "latency_ms": self.latency_ms,
            "message": self.message,
            "payload": self.payload,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }
