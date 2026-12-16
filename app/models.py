import uuid
from datetime import datetime, timezone

from sqlalchemy import CheckConstraint, Index, UniqueConstraint, event, func, inspect as sa_inspect, literal_column, text
from sqlalchemy.dialects.postgresql import JSONB, UUID

from .extensions import db


def utcnow():
    return datetime.now(timezone.utc)


class UserAccount(db.Model):
    __tablename__ = "user_accounts"

    id = db.Column(db.BigInteger, primary_key=True)
    account_code = db.Column(db.String(12), nullable=False, unique=True)  # permanent, never reused
    username = db.Column(db.String(64), nullable=False)
    display_name = db.Column(db.String(80), nullable=False)
    contact_info = db.Column(db.String(120), nullable=False, default="")
    role = db.Column(db.String(10), nullable=False, default="agent")
    status = db.Column(db.String(10), nullable=False, default="active")
    password_hash = db.Column(db.String(255), nullable=False)
    must_change_password = db.Column(db.Boolean, nullable=False, default=False)
    permissions = db.Column(JSONB, nullable=False, default=list)
    settings = db.Column(JSONB, nullable=False, default=dict)
    session_version = db.Column(db.Integer, nullable=False, default=1)
    perm_version = db.Column(db.Integer, nullable=False, default=1, server_default="1")
    failed_attempts = db.Column(db.Integer, nullable=False, default=0)
    locked_until = db.Column(db.DateTime(timezone=True))
    last_login_at = db.Column(db.DateTime(timezone=True))
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)
    disabled_at = db.Column(db.DateTime(timezone=True))
    deleted_at = db.Column(db.DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint("role IN ('owner','agent','developer')", name="ck_user_role"),
        CheckConstraint("status IN ('active','disabled','deleted')", name="ck_user_status"),
        # usernames are unique (case-insensitive) among accounts that still exist
        Index("uq_user_username_live", func.lower(username), unique=True,
              postgresql_where=text("status <> 'deleted'")),
        Index("uq_single_owner", role, unique=True, postgresql_where=text("role = 'owner'")),
        Index("uq_single_developer", role, unique=True, postgresql_where=text("role = 'developer'")),
    )


class AccountChangeRequest(db.Model):
    __tablename__ = "account_change_requests"

    id = db.Column(db.BigInteger, primary_key=True)
    account_id = db.Column(db.BigInteger, db.ForeignKey("user_accounts.id", ondelete="CASCADE"), nullable=False, index=True)
    change_type = db.Column(db.String(16), nullable=False)
    old_value = db.Column(db.String(64), nullable=True)
    new_value = db.Column(db.String(64), nullable=True)
    proposed_password_hash = db.Column(db.String(255), nullable=True)
    status = db.Column(db.String(12), nullable=False, default="pending", server_default="pending", index=True)
    requested_by_code = db.Column(db.String(12), nullable=False)
    reviewed_by_code = db.Column(db.String(12), nullable=True)
    requested_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    reviewed_at = db.Column(db.DateTime(timezone=True), nullable=True)

    __table_args__ = (
        CheckConstraint("change_type IN ('username','password')", name="ck_account_change_type"),
        CheckConstraint("status IN ('pending','approved','rejected')", name="ck_account_change_status"),
        Index("uq_pending_account_change", account_id, change_type, unique=True,
              postgresql_where=text("status = 'pending'")),
    )


class IdCounter(db.Model):
    """Persistent allocator: one row per scope ('account'; later one per inventory code)."""
    __tablename__ = "id_counters"
    scope = db.Column(db.String(40), primary_key=True)
    last_value = db.Column(db.BigInteger, nullable=False, default=0)


class ApplicationSetting(db.Model):
    __tablename__ = "application_settings"
    key = db.Column(db.String(64), primary_key=True)
    value = db.Column(JSONB, nullable=False)
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)


class AuditLog(db.Model):
    """Append-only (enforced by a database trigger created in the initial migration)."""
    __tablename__ = "audit_log"
    id = db.Column(db.BigInteger, primary_key=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow, index=True)
    actor_code = db.Column(db.String(12), index=True)  # permanent account code, survives deletion
    action = db.Column(db.String(64), nullable=False, index=True)
    target_type = db.Column(db.String(32))
    target_id = db.Column(db.String(64))
    summary = db.Column(JSONB, nullable=False, default=dict)
    ip = db.Column(db.String(45))


# ======================= Phase 2: properties and inventories =======================
from sqlalchemy import UniqueConstraint  # noqa: E402


class Inventory(db.Model):
    __tablename__ = "inventories"
    id = db.Column(db.BigInteger, primary_key=True)
    code = db.Column(db.String(3), nullable=False, unique=True)  # AAA is reserved for the HQ Inventory
    name = db.Column(db.String(80), nullable=False)
    account_id = db.Column(db.BigInteger, db.ForeignKey("user_accounts.id"), nullable=False, index=True)
    status = db.Column(db.String(10), nullable=False, default="active")
    color = db.Column(db.String(7), nullable=False, default="#2c5aa0", server_default="#2c5aa0")  # #rrggbb identity colour
    version = db.Column(db.Integer, nullable=False, default=1, server_default="1")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)
    updated_by = db.Column(db.String(12))
    deleted_at = db.Column(db.DateTime(timezone=True), index=True)
    __table_args__ = (
        CheckConstraint("code ~ '^[A-Z]{3}$' AND code <> 'AAA'", name="ck_inventory_code"),
        CheckConstraint("status IN ('active','archived')", name="ck_inventory_status"),
    )


class PropertyIdReservation(db.Model):
    """Every property/entry code ever issued. Rows are never deleted, so a code is never reused."""
    __tablename__ = "property_id_reservations"
    id = db.Column(db.BigInteger, primary_key=True)
    code = db.Column(db.String(40), nullable=False, unique=True)
    kind = db.Column(db.String(10), nullable=False)
    status = db.Column(db.String(10), nullable=False, default="active")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    deleted_at = db.Column(db.DateTime(timezone=True))
    __table_args__ = (CheckConstraint("kind IN ('central','entry')", name="ck_reservation_kind"),)


class CentralProperty(db.Model):
    __tablename__ = "central_properties"
    id = db.Column(db.BigInteger, primary_key=True)
    code = db.Column(db.String(40), nullable=False, unique=True)  # canonical, e.g. A001-AAA-000001
    status = db.Column(db.String(12), nullable=False, default="draft", index=True)
    is_incomplete = db.Column(db.Boolean, nullable=False, default=False, server_default="false")  # a draft still missing what publishing needs
    source = db.Column(db.String(80), nullable=False, default="", server_default="")  # where the property came from (Facebook, referral, ...)
    title = db.Column(db.String(160), nullable=False)
    address = db.Column(db.String(200), nullable=False, default="")
    city = db.Column(db.String(80), nullable=False, default="")
    property_type = db.Column(db.String(40), nullable=False, default="")
    transaction = db.Column(db.String(8), nullable=False, default="sale", server_default="sale")
    price = db.Column(db.Numeric(14, 2))
    price_per_meter = db.Column(db.Numeric(12, 2))
    down_payment = db.Column(db.Numeric(14, 2))
    installments_years = db.Column(db.Numeric(4, 1))
    delivery_year = db.Column(db.String(40), nullable=False, default="", server_default="")
    currency = db.Column(db.String(3), nullable=False, default="EGP")
    bedrooms = db.Column(db.Integer)
    bathrooms = db.Column(db.Integer)
    area = db.Column(db.Numeric(10, 2))
    area_unit = db.Column(db.String(10), nullable=False, default="m2")
    floor = db.Column(db.String(20), nullable=False, default="")
    furnishing = db.Column(db.String(20), nullable=False, default="")
    availability = db.Column(db.String(20), nullable=False, default="available")
    description = db.Column(db.Text, nullable=False, default="")
    ad = db.Column(db.Text, nullable=False, default="", server_default="")
    contact_info = db.Column(db.String(120), nullable=False, default="")
    commission_details = db.Column(db.Text, nullable=False, default="")
    internal_notes = db.Column(db.Text, nullable=False, default="")
    ai_instructions = db.Column(db.Text, nullable=False, default="")
    ai_enabled = db.Column(db.Boolean, nullable=False, default=True)
    facebook_urls = db.Column(JSONB, nullable=False, default=list)
    custom = db.Column(JSONB, nullable=False, default=dict)
    created_by_code = db.Column(db.String(12), nullable=False)
    version = db.Column(db.Integer, nullable=False, default=1, server_default="1")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)
    updated_by = db.Column(db.String(12))
    published_at = db.Column(db.DateTime(timezone=True))
    deleted_at = db.Column(db.DateTime(timezone=True))
    __table_args__ = (CheckConstraint("status IN ('draft','published','unpublished','deleted')", name="ck_property_status"),)


class PropertyAccess(db.Model):
    __tablename__ = "property_access"
    id = db.Column(db.BigInteger, primary_key=True)
    property_id = db.Column(db.BigInteger, db.ForeignKey("central_properties.id"), nullable=False, index=True)
    account_id = db.Column(db.BigInteger, db.ForeignKey("user_accounts.id"), nullable=False, index=True)
    editable_fields = db.Column(JSONB, nullable=False, default=list)
    granted_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    __table_args__ = (UniqueConstraint("property_id", "account_id", name="uq_property_account"),)


class PropertyMedia(db.Model):
    __tablename__ = "property_media"
    id = db.Column(db.BigInteger, primary_key=True)
    property_id = db.Column(db.BigInteger, db.ForeignKey("central_properties.id"), nullable=False, index=True)
    kind = db.Column(db.String(8), nullable=False)
    filename = db.Column(db.String(120), nullable=False)
    stored_name = db.Column(db.String(80), nullable=False, unique=True)
    mime = db.Column(db.String(60), nullable=False)
    size = db.Column(db.Integer, nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)


class CustomFieldDefinition(db.Model):
    __tablename__ = "custom_field_definitions"
    id = db.Column(db.BigInteger, primary_key=True)
    key = db.Column(db.String(20), nullable=False, unique=True)  # stable field id
    label = db.Column(db.String(60), nullable=False)
    data_type = db.Column(db.String(12), nullable=False)
    required = db.Column(db.Boolean, nullable=False, default=False)
    scope = db.Column(db.String(3), nullable=False, default="AAA")  # inventory code the field applies to
    position = db.Column(db.Integer, nullable=False, default=0)
    options = db.Column(JSONB, nullable=False, default=list)
    validation = db.Column(JSONB, nullable=False, default=dict)
    active = db.Column(db.Boolean, nullable=False, default=True)
    private = db.Column(db.Boolean, nullable=False, default=False, server_default="false")  # visible to the owner and 'view private fields' only
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)


class PropertyChange(db.Model):
    """One saved edit of a central property: who, when, and each changed field's previous and new value.
    Written at the moment of the edit, never rebuilt from current data."""
    __tablename__ = "property_changes"
    id = db.Column(db.BigInteger, primary_key=True)
    property_code = db.Column(db.String(40), nullable=False, index=True)
    actor_code = db.Column(db.String(12), nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow, index=True)
    changes = db.Column(JSONB, nullable=False, default=dict)  # {field key: {"from": old, "to": new}}


class InventoryEntry(db.Model):
    __tablename__ = "inventory_entries"
    id = db.Column(db.BigInteger, primary_key=True)
    code = db.Column(db.String(40), nullable=False, unique=True)  # e.g. A002-AAB-000001
    inventory_id = db.Column(db.BigInteger, db.ForeignKey("inventories.id"), nullable=False, index=True)
    account_id = db.Column(db.BigInteger, db.ForeignKey("user_accounts.id"), nullable=False, index=True)
    central_property_id = db.Column(db.BigInteger, db.ForeignKey("central_properties.id"), index=True)
    title = db.Column(db.String(160), nullable=False, default="")  # standalone entries only
    private_fields = db.Column(JSONB, nullable=False, default=dict)  # account-specific, never shared
    custom = db.Column(JSONB, nullable=False, default=dict)  # typed values for the inventory's own custom fields
    overrides = db.Column(JSONB, nullable=False, default=dict)  # account-specific values; never touch the central record
    notes = db.Column(db.Text, nullable=False, default="")
    status = db.Column(db.String(10), nullable=False, default="active")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)
    __table_args__ = (
        CheckConstraint("status IN ('active','removed')", name="ck_entry_status"),
        Index("uq_entry_link_active", inventory_id, central_property_id, unique=True,
              postgresql_where=text("status = 'active' AND central_property_id IS NOT NULL")),
    )


# ======================= Phase 3: tasks, activity, announcements =======================
class Task(db.Model):
    __tablename__ = "tasks"
    id = db.Column(db.BigInteger, primary_key=True)
    account_id = db.Column(db.BigInteger, db.ForeignKey("user_accounts.id"), nullable=False, index=True)
    creator_code = db.Column(db.String(12), nullable=False)
    title = db.Column(db.String(160), nullable=False)
    description = db.Column(db.Text, nullable=False, default="")
    property_code = db.Column(db.String(40))
    due_date = db.Column(db.Date)
    status = db.Column(db.String(12), nullable=False, default="open")
    priority = db.Column(db.String(8), nullable=False, default="normal")
    completed_at = db.Column(db.DateTime(timezone=True))
    checklist = db.Column(JSONB, nullable=False, default=list)
    notes = db.Column(db.Text, nullable=False, default="")
    shared_with = db.Column(JSONB, nullable=False, default=list)  # account codes
    is_draft = db.Column(db.Boolean, nullable=False, default=False, server_default="false")  # visible only to its creator until submitted
    draft_target = db.Column(db.String(12))  # account the creator intends to assign it to
    kind = db.Column(db.String(8), nullable=False, default="task", server_default="task")  # 'note' = a personal note of one account
    forward_history = db.Column(JSONB, nullable=False, default=list, server_default="[]")  # [{by, to, at}]; creator_code is never overwritten
    version = db.Column(db.Integer, nullable=False, default=1, server_default="1")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)
    updated_by = db.Column(db.String(12))
    deleted_at = db.Column(db.DateTime(timezone=True), index=True)
    __table_args__ = (
        CheckConstraint("status IN ('open','in_progress','done')", name="ck_task_status"),
        CheckConstraint("priority IN ('low','normal','high')", name="ck_task_priority"),
    )


class ActivityEvent(db.Model):
    __tablename__ = "activity_events"
    id = db.Column(db.BigInteger, primary_key=True)
    account_id = db.Column(db.BigInteger, db.ForeignKey("user_accounts.id"), nullable=False, index=True)
    type = db.Column(db.String(40), nullable=False)
    description = db.Column(db.String(300), nullable=False)
    link = db.Column(db.String(120))
    property_code = db.Column(db.String(40))
    related_account_code = db.Column(db.String(12))
    meta = db.Column(JSONB, nullable=False, default=dict, server_default=db.text("'{}'::jsonb"))
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow, index=True)
    read_at = db.Column(db.DateTime(timezone=True))


class Announcement(db.Model):
    __tablename__ = "announcements"
    id = db.Column(db.BigInteger, primary_key=True)
    author_code = db.Column(db.String(12), nullable=False)
    title = db.Column(db.String(120), nullable=False)
    body = db.Column(db.Text, nullable=False)
    audience = db.Column(db.String(10), nullable=False)
    status = db.Column(db.String(8), nullable=False, default="sent", server_default="sent")  # 'draft' until the owner sends it
    draft_accounts = db.Column(JSONB, nullable=False, default=list, server_default="[]")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    __table_args__ = (CheckConstraint("audience IN ('all','selected','developer')", name="ck_announcement_audience"),)


class AnnouncementRecipient(db.Model):
    __tablename__ = "announcement_recipients"
    id = db.Column(db.BigInteger, primary_key=True)
    announcement_id = db.Column(db.BigInteger, db.ForeignKey("announcements.id"), nullable=False, index=True)
    account_id = db.Column(db.BigInteger, db.ForeignKey("user_accounts.id"), nullable=False, index=True)
    read_at = db.Column(db.DateTime(timezone=True))
    cleared_at = db.Column(db.DateTime(timezone=True))
    __table_args__ = (UniqueConstraint("announcement_id", "account_id", name="uq_announcement_recipient"),)


# ======================= Phase 4: WhatsApp, leads, commissions =======================
class WhatsAppPhoneNumber(db.Model):
    __tablename__ = "whatsapp_phone_numbers"
    id = db.Column(db.BigInteger, primary_key=True)
    phone_number_id = db.Column(db.String(40), unique=True)  # Meta's id, not the phone number (null until a line is set up)
    display_number = db.Column(db.String(30), nullable=False, default="")
    default_agent_id = db.Column(db.BigInteger, db.ForeignKey("user_accounts.id"))  # routing for the shared company line
    agent_id = db.Column(db.BigInteger, db.ForeignKey("user_accounts.id"), unique=True)  # set => this is that agent's own line
    verified_at = db.Column(db.DateTime(timezone=True))  # last successful connection test (own lines)
    active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)


class ClientContact(db.Model):
    __tablename__ = "client_contacts"
    id = db.Column(db.BigInteger, primary_key=True)
    phone = db.Column(db.String(64), nullable=False, unique=True)
    name = db.Column(db.String(120), nullable=False, default="")
    primary_agent_id = db.Column(db.BigInteger, db.ForeignKey("user_accounts.id", ondelete="SET NULL"), index=True)
    agent_connected_at = db.Column(db.DateTime(timezone=True))
    connection_source = db.Column(db.String(32), nullable=False, default="", server_default="")
    notes = db.Column(db.Text, nullable=False, default="", server_default="")
    avatar_stored_name = db.Column(db.String(120), nullable=False, default="", server_default="")
    avatar_mime = db.Column(db.String(60), nullable=False, default="", server_default="")
    avatar_source_url = db.Column(db.String(2048), nullable=False, default="", server_default="")
    avatar_updated_at = db.Column(db.DateTime(timezone=True))
    avatar_checked_at = db.Column(db.DateTime(timezone=True))
    version = db.Column(db.Integer, nullable=False, default=1, server_default="1")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)
    updated_by = db.Column(db.String(12))
    deleted_at = db.Column(db.DateTime(timezone=True), index=True)

    @property
    def is_username_id(self):
        """True when `phone` holds a WhatsApp user ID (e.g. 'EG.2821889284872309' or 'lid:...') instead of a phone number.
        Meta sends only that ID for people who have enabled WhatsApp usernames."""
        return not self.phone.isdigit()

    @property
    def is_lid_scoped(self):
        return str(self.phone or "").startswith("lid:")

    @property
    def label(self):
        if self.name:
            return self.name
        p = str(self.phone or "")
        if p.isdigit() and 7 <= len(p) <= 13:
            return f"+{p}"
        return f"Client #{self.id}" if self.id else "Unnamed client"


class Conversation(db.Model):
    __tablename__ = "conversations"
    id = db.Column(db.BigInteger, primary_key=True)
    contact_id = db.Column(db.BigInteger, db.ForeignKey("client_contacts.id"), nullable=False)
    number_id = db.Column(db.BigInteger, db.ForeignKey("whatsapp_phone_numbers.id"), nullable=False)
    assigned_account_id = db.Column(db.BigInteger, db.ForeignKey("user_accounts.id"), index=True)
    counts_for_analytics = db.Column(db.Boolean, nullable=False, default=True, server_default="true", index=True)
    last_message_at = db.Column(db.DateTime(timezone=True), index=True)
    last_inbound_at = db.Column(db.DateTime(timezone=True))
    unread_count = db.Column(db.Integer, nullable=False, default=0)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    __table_args__ = (UniqueConstraint("contact_id", "number_id", name="uq_conversation_contact_number"),)


class ConversationAssignment(db.Model):
    __tablename__ = "conversation_assignments"
    id = db.Column(db.BigInteger, primary_key=True)
    conversation_id = db.Column(db.BigInteger, db.ForeignKey("conversations.id"), nullable=False, index=True)
    account_id = db.Column(db.BigInteger, db.ForeignKey("user_accounts.id"))
    assigned_by_code = db.Column(db.String(12))
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)


class Message(db.Model):
    __tablename__ = "messages"
    id = db.Column(db.BigInteger, primary_key=True)
    conversation_id = db.Column(db.BigInteger, db.ForeignKey("conversations.id"), nullable=False, index=True)
    direction = db.Column(db.String(3), nullable=False)
    provider_message_id = db.Column(db.String(120), index=True)  # idempotency key per conversation
    msg_type = db.Column(db.String(20), nullable=False, default="text")
    body = db.Column(db.Text, nullable=False, default="")
    sender_phone = db.Column(db.String(64), nullable=False, default="")
    recipient_phone = db.Column(db.String(64), nullable=False, default="")
    timestamp = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow, index=True)
    status = db.Column(db.String(10), nullable=False, default="received")
    error = db.Column(db.Text, nullable=False, default="")
    context_provider_id = db.Column(db.String(120))
    meta = db.Column(JSONB, nullable=False, default=dict)
    sent_by_code = db.Column(db.String(12))  # null = automated or inbound
    source = db.Column(db.String(10), nullable=False, default="manual")
    counts_for_analytics = db.Column(db.Boolean, nullable=False, default=True, server_default="true", index=True)
    has_phone = db.Column(db.Boolean, nullable=False, default=False, server_default="false", index=True)
    scanner_version = db.Column(db.Integer, nullable=False, default=0, server_default="0", index=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    __table_args__ = (
        UniqueConstraint("conversation_id", "provider_message_id", name="uq_msg_conv_provider_id"),
        CheckConstraint("direction IN ('in','out')", name="ck_message_direction"),
        CheckConstraint("status IN ('received','pending','accepted','sent','delivered','read','failed')", name="ck_message_status"),
    )


@event.listens_for(Message, "before_insert")
@event.listens_for(Message, "before_update")
def _scan_message_phone_hook(_mapper, _connection, target):
    from .phone_scanner import scan_message_row

    scan_message_row(target)


@event.listens_for(UserAccount, "before_update")
def _bump_user_perm_version_hook(_mapper, _connection, target):
    state = sa_inspect(target)
    role_changed = state.attrs.role.history.has_changes()
    perms_changed = state.attrs.permissions.history.has_changes()
    if role_changed or perms_changed:
        # Avoid double-bumping if caller already incremented perm_version in the same unit of work
        if not state.attrs.perm_version.history.has_changes():
            target.perm_version = int(target.perm_version or 1) + 1


class MessageMedia(db.Model):
    __tablename__ = "message_media"
    id = db.Column(db.BigInteger, primary_key=True)
    message_id = db.Column(db.BigInteger, db.ForeignKey("messages.id"), nullable=False, index=True)
    media_id = db.Column(db.String(120), nullable=False)
    mime = db.Column(db.String(100), nullable=False, default="")
    filename = db.Column(db.String(120), nullable=False, default="")
    sha256 = db.Column(db.String(64), nullable=False, default="")
    stored_name = db.Column(db.String(80))
    size = db.Column(db.Integer)
    status = db.Column(db.String(10), nullable=False, default="pending")
    attempts = db.Column(db.Integer, nullable=False, default=0)
    error = db.Column(db.String(200), nullable=False, default="")
    received_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow, index=True)
    original_name = db.Column(db.String(80))
    thumb_name = db.Column(db.String(80))
    preview_name = db.Column(db.String(80))
    format = db.Column(db.String(10), nullable=False, default="")
    width = db.Column(db.Integer)
    height = db.Column(db.Integer)
    original_size = db.Column(db.Integer)
    original_width = db.Column(db.Integer)
    original_height = db.Column(db.Integer)
    checksum = db.Column(db.String(64), nullable=False, default="")
    opt_stage = db.Column(db.SmallInteger, nullable=False, default=0)
    opt_status = db.Column(db.String(10), nullable=False, default="none")
    opt_note = db.Column(db.String(200), nullable=False, default="")
    protected = db.Column(db.Boolean, nullable=False, default=False)
    last_processed_at = db.Column(db.DateTime(timezone=True))
    last_optimized_at = db.Column(db.DateTime(timezone=True))
    original_deleted_at = db.Column(db.DateTime(timezone=True))
    __table_args__ = (
        CheckConstraint("status IN ('pending','stored','failed','rejected')", name="ck_media_status"),
        CheckConstraint("opt_status IN ('none','queued','processing','done','failed','skipped')", name="ck_media_opt_status"),
    )


class MediaJob(db.Model):
    __tablename__ = "media_jobs"
    id = db.Column(db.BigInteger, primary_key=True)
    media_id = db.Column(db.BigInteger, db.ForeignKey("message_media.id"), nullable=False, index=True)
    kind = db.Column(db.String(10), nullable=False)
    status = db.Column(db.String(10), nullable=False, default="queued")
    priority = db.Column(db.Integer, nullable=False, default=50)
    attempts = db.Column(db.Integer, nullable=False, default=0)
    run_after = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    error = db.Column(db.String(300), nullable=False, default="")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    started_at = db.Column(db.DateTime(timezone=True))
    finished_at = db.Column(db.DateTime(timezone=True))
    duration_ms = db.Column(db.Integer)
    __table_args__ = (
        CheckConstraint("kind IN ('initial','monthly','yearly')", name="ck_media_job_kind"),
        CheckConstraint("status IN ('queued','running','done','failed','skipped')", name="ck_media_job_status"),
        Index("ix_media_jobs_queue", "status", "priority", "run_after"),
        Index("uq_media_job_active", "media_id", "kind", unique=True,
              postgresql_where=text("status IN ('queued','running')")),
    )


class MediaPendingDeletion(db.Model):
    __tablename__ = "media_pending_deletions"
    id = db.Column(db.BigInteger, primary_key=True)
    media_id = db.Column(db.BigInteger, db.ForeignKey("message_media.id"))
    path = db.Column(db.String(120), nullable=False)
    reason = db.Column(db.String(30), nullable=False)
    bytes = db.Column(db.BigInteger, nullable=False, default=0)
    status = db.Column(db.String(10), nullable=False, default="pending")
    attempts = db.Column(db.Integer, nullable=False, default=0)
    last_error = db.Column(db.String(300), nullable=False, default="")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    last_attempt_at = db.Column(db.DateTime(timezone=True))
    deleted_at = db.Column(db.DateTime(timezone=True))
    __table_args__ = (
        CheckConstraint("status IN ('pending','done','cancelled')", name="ck_pending_deletion_status"),
        Index("uq_pending_deletion_path", "path", unique=True,
              postgresql_where=text("status = 'pending'")),
    )


class MaintenanceRun(db.Model):
    __tablename__ = "maintenance_runs"
    id = db.Column(db.BigInteger, primary_key=True)
    kind = db.Column(db.String(16), nullable=False)
    dry_run = db.Column(db.Boolean, nullable=False, default=False)
    trigger = db.Column(db.String(10), nullable=False, default="manual")
    status = db.Column(db.String(10), nullable=False, default="queued")
    step = db.Column(db.String(60), nullable=False, default="")
    counters = db.Column(JSONB, nullable=False, default=dict)
    report = db.Column(JSONB, nullable=False, default=dict)
    error = db.Column(db.String(400), nullable=False, default="")
    requested_by = db.Column(db.String(12))
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    started_at = db.Column(db.DateTime(timezone=True))
    finished_at = db.Column(db.DateTime(timezone=True))
    heartbeat_at = db.Column(db.DateTime(timezone=True))
    __table_args__ = (
        CheckConstraint("status IN ('queued','running','done','failed')", name="ck_maintenance_status"),
        Index("uq_maintenance_active", literal_column("(1)"), unique=True,
              postgresql_where=text("status IN ('queued','running')")),
    )


class LinkPreviewCache(db.Model):
    __tablename__ = "link_preview_cache"
    url_hash = db.Column(db.String(64), primary_key=True)
    url = db.Column(db.String(2048), nullable=False)
    state = db.Column(db.String(12), nullable=False, default="pending")
    domain = db.Column(db.String(255), nullable=False, default="")
    title = db.Column(db.String(300), nullable=False, default="")
    description = db.Column(db.String(600), nullable=False, default="")
    image_data = db.Column(db.LargeBinary)
    image_mime = db.Column(db.String(40), nullable=False, default="")
    property_codes = db.Column(JSONB, nullable=False, default=list)
    attempts = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    next_attempt_at = db.Column(db.DateTime(timezone=True), index=True)
    last_error = db.Column(db.String(300), nullable=False, default="", server_default="")
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow, index=True)
    __table_args__ = (CheckConstraint("state IN ('pending','processing','ready','unavailable','failed')",
                                      name="ck_link_preview_state"),)


class FacebookPost(db.Model):
    """Scraped Facebook post record populated from Bright Data dataset results."""
    __tablename__ = "facebook_posts"
    post_id = db.Column(db.String(80), primary_key=True)
    property_ref_id = db.Column(db.String(64), index=True)
    attributed_agent_id = db.Column(db.BigInteger, db.ForeignKey("user_accounts.id", ondelete="SET NULL"), index=True)
    raw_post_text = db.Column(db.Text, nullable=False, default="", server_default="")
    thumbnail_url = db.Column(db.Text, nullable=False, default="", server_default="")
    engagement_score = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    posted_at = db.Column(db.DateTime(timezone=True))
    last_scraped_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow, index=True)
    post_url = db.Column(db.String(2048), nullable=False, default="", server_default="", index=True)
    url_hash = db.Column(db.String(64), nullable=False, default="", server_default="", index=True)
    gallery_urls = db.Column(JSONB, nullable=False, default=list, server_default="[]")


class MessageStatusEvent(db.Model):
    __tablename__ = "message_status_events"
    id = db.Column(db.BigInteger, primary_key=True)
    provider_message_id = db.Column(db.String(120), nullable=False, index=True)
    status = db.Column(db.String(10), nullable=False)
    timestamp = db.Column(db.DateTime(timezone=True), nullable=False)
    error = db.Column(JSONB, nullable=False, default=dict)
    __table_args__ = (UniqueConstraint("provider_message_id", "status", "timestamp", name="uq_status_event"),)


class Lead(db.Model):
    __tablename__ = "leads"
    id = db.Column(db.BigInteger, primary_key=True)
    contact_id = db.Column(db.BigInteger, db.ForeignKey("client_contacts.id"), nullable=False, index=True)
    conversation_id = db.Column(db.BigInteger, db.ForeignKey("conversations.id"))
    source = db.Column(db.String(20), nullable=False, default="whatsapp")
    source_url = db.Column(db.String(500), nullable=False, default="")
    property_id = db.Column(db.BigInteger, db.ForeignKey("central_properties.id"))
    status = db.Column(db.String(12), nullable=False, default="new")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)


class CommissionAgreement(db.Model):
    """Data model only: calculation and approval workflows are future work."""
    __tablename__ = "commission_agreements"
    id = db.Column(db.BigInteger, primary_key=True)
    property_id = db.Column(db.BigInteger, db.ForeignKey("central_properties.id"))
    account_id = db.Column(db.BigInteger, db.ForeignKey("user_accounts.id"))
    payer = db.Column(db.String(10), nullable=False)
    rate_percent = db.Column(db.Numeric(6, 3))
    fixed_amount = db.Column(db.Numeric(14, 2))
    currency = db.Column(db.String(3), nullable=False, default="EGP")
    requires_owner_approval = db.Column(db.Boolean, nullable=False, default=True)
    status = db.Column(db.String(10), nullable=False, default="draft")
    notes = db.Column(db.Text, nullable=False, default="")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    __table_args__ = (CheckConstraint("payer IN ('developer','client','both')", name="ck_commission_payer"),)


# ======================= Phase 5: AI =======================
class AIProcessingRun(db.Model):
    __tablename__ = "ai_processing_runs"
    id = db.Column(db.BigInteger, primary_key=True)
    message_id = db.Column(db.BigInteger, db.ForeignKey("messages.id"), nullable=False, unique=True)
    status = db.Column(db.String(10), nullable=False, default="pending", index=True)
    attempts = db.Column(db.Integer, nullable=False, default=0)
    error_kind = db.Column(db.String(30), nullable=False, default="")
    error = db.Column(db.String(300), nullable=False, default="")
    model = db.Column(db.String(60), nullable=False, default="")
    current_stage = db.Column(db.String(30), nullable=False, default="pending", server_default="pending")
    estimated_remaining_seconds = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    stage_metadata = db.Column(JSONB, nullable=False, default=dict, server_default="{}")
    next_attempt_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    first_started_at = db.Column(db.DateTime(timezone=True), index=True)  # when this client's processing first began
    started_at = db.Column(db.DateTime(timezone=True))
    finished_at = db.Column(db.DateTime(timezone=True))
    __table_args__ = (CheckConstraint("status IN ('pending','running','done','failed','skipped')", name="ck_run_status"),)


class AIResponseDecision(db.Model):
    __tablename__ = "ai_response_decisions"
    id = db.Column(db.BigInteger, primary_key=True)
    run_id = db.Column(db.BigInteger, db.ForeignKey("ai_processing_runs.id"), nullable=False, unique=True)
    conversation_id = db.Column(db.BigInteger, db.ForeignKey("conversations.id"), nullable=False, index=True)
    decision = db.Column(db.String(10), nullable=False)
    reason = db.Column(db.String(300), nullable=False, default="")
    explanation = db.Column(db.String(400), nullable=False, default="")
    classification = db.Column(db.String(20), nullable=False, default="")
    language = db.Column(db.String(5), nullable=False, default="")
    mode = db.Column(db.String(10), nullable=False, default="approval")
    suggested_reply = db.Column(db.Text, nullable=False, default="")
    property_codes = db.Column(JSONB, nullable=False, default=list)
    requirements = db.Column(JSONB, nullable=False, default=dict)
    status = db.Column(db.String(10), nullable=False, default="pending")
    sent_message_id = db.Column(db.BigInteger, db.ForeignKey("messages.id"))
    handled_by_code = db.Column(db.String(12))
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    __table_args__ = (
        CheckConstraint("decision IN ('auto_send','approval','escalate','no_action')", name="ck_decision_kind"),
        CheckConstraint("status IN ('pending','processing','sent','dismissed')", name="ck_decision_status"),
    )


class AppSecret(db.Model):
    """Credentials entered in the app (Gemini key, WhatsApp token...), encrypted at rest."""
    __tablename__ = "app_secrets"
    name = db.Column(db.String(60), primary_key=True)
    ciphertext = db.Column(db.Text, nullable=False)
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)


# ======================= Customer Requirements & Change History =======================
class CustomerRequirement(db.Model):
    __tablename__ = "customer_requirements"
    id = db.Column(db.BigInteger, primary_key=True)
    contact_id = db.Column(db.BigInteger, db.ForeignKey("client_contacts.id"), nullable=False, index=True)
    property_type = db.Column(db.String(40), nullable=False, default="", server_default="")
    governorate = db.Column(db.String(80), nullable=False, default="", server_default="")
    city = db.Column(db.String(80), nullable=False, default="", server_default="")
    address = db.Column(db.String(200), nullable=False, default="", server_default="")
    districts = db.Column(JSONB, nullable=False, default=list, server_default="[]")
    budget_min = db.Column(db.Numeric(14, 2))
    budget_max = db.Column(db.Numeric(14, 2))
    budget_target = db.Column(db.Numeric(14, 2))
    currency = db.Column(db.String(3), nullable=False, default="EGP", server_default="EGP")
    area_min = db.Column(db.Numeric(10, 2))
    area_max = db.Column(db.Numeric(10, 2))
    area_target = db.Column(db.Numeric(10, 2))
    bedrooms = db.Column(db.Integer)
    bathrooms = db.Column(db.Integer)
    payment_preference = db.Column(db.String(20), nullable=False, default="any", server_default="any")
    intent = db.Column(db.String(10), nullable=False, default="buy", server_default="buy")
    purpose = db.Column(db.String(20), nullable=False, default="residential", server_default="residential")
    status = db.Column(db.String(20), nullable=False, default="unverified", server_default="unverified")
    notes = db.Column(db.Text, nullable=False, default="", server_default="")
    created_by_code = db.Column(db.String(12))
    version = db.Column(db.Integer, nullable=False, default=1, server_default="1")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)
    updated_by = db.Column(db.String(12))
    deleted_at = db.Column(db.DateTime(timezone=True), index=True)

    __table_args__ = (
        CheckConstraint("status IN ('confirmed','unverified','closed','fulfilled')", name="ck_requirement_status"),
        CheckConstraint("intent IN ('buy','rent')", name="ck_requirement_intent"),
        CheckConstraint("purpose IN ('residential','investment','commercial')", name="ck_requirement_purpose"),
    )


class RequirementChange(db.Model):
    """Change history for a customer requirement to prevent silent overwrites."""
    __tablename__ = "requirement_changes"
    id = db.Column(db.BigInteger, primary_key=True)
    requirement_id = db.Column(db.BigInteger, db.ForeignKey("customer_requirements.id"), nullable=False, index=True)
    actor_code = db.Column(db.String(12), nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow, index=True)
    changes = db.Column(JSONB, nullable=False, default=dict, server_default="{}")
    notes = db.Column(db.String(300), nullable=False, default="", server_default="")


class EvolutionWebhookEvent(db.Model):
    """Durable webhook ledger capturing raw Evolution API events before/during CRM ingestion."""
    __tablename__ = "evolution_webhook_events"
    id = db.Column(db.BigInteger, primary_key=True)
    instance_name = db.Column(db.String(120), nullable=False, default="", server_default="", index=True)
    line_id = db.Column(db.BigInteger, db.ForeignKey("whatsapp_phone_numbers.id", ondelete="SET NULL"), index=True)
    event_type = db.Column(db.String(64), nullable=False, default="", server_default="", index=True)
    status = db.Column(db.String(20), nullable=False, default="pending", server_default="pending", index=True)
    attempts = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    payload = db.Column(JSONB, nullable=False, default=dict, server_default="{}")
    stats = db.Column(JSONB, nullable=False, default=dict, server_default="{}")
    error = db.Column(db.Text, nullable=False, default="", server_default="")
    received_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow, index=True)
    processed_at = db.Column(db.DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint("status IN ('pending','done','failed','ignored')", name="ck_evo_webhook_status"),
        Index("ix_evo_webhook_status_received", "status", "received_at"),
    )


class OutboundSessionLease(db.Model):
    """Per-session lease, heartbeat, cooldown, warm-up, and circuit breaker state in PostgreSQL."""
    __tablename__ = "outbound_session_leases"
    session = db.Column(db.String(120), primary_key=True)
    claimed_by = db.Column(db.String(120))
    job_id = db.Column(UUID(as_uuid=False))
    lease_expires_at = db.Column(db.DateTime(timezone=True), index=True)
    heartbeat_at = db.Column(db.DateTime(timezone=True))
    cooldown_until = db.Column(db.DateTime(timezone=True), index=True)
    paused = db.Column(db.Boolean, nullable=False, default=False, server_default="false")
    circuit_open = db.Column(db.Boolean, nullable=False, default=False, server_default="false")
    reconnect_required = db.Column(db.Boolean, nullable=False, default=False, server_default="false")
    consecutive_errors = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    last_error_code = db.Column(db.String(64), nullable=False, default="", server_default="")
    last_error_detail = db.Column(db.Text, nullable=False, default="", server_default="")
    last_sent_at = db.Column(db.DateTime(timezone=True))
    warmup_started_at = db.Column(db.DateTime(timezone=True))
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)


class OutboundJob(db.Model):
    """Persistent, idempotent, serialized outbound WhatsApp message queue."""
    __tablename__ = "outbound_jobs"
    id = db.Column(UUID(as_uuid=False), primary_key=True, default=lambda: str(uuid.uuid4()))
    session = db.Column(db.String(120), nullable=False, index=True)
    account_id = db.Column(db.BigInteger, db.ForeignKey("user_accounts.id", ondelete="SET NULL"), index=True)
    agent_id = db.Column(db.BigInteger, db.ForeignKey("user_accounts.id", ondelete="SET NULL"), index=True)
    contact_id = db.Column(db.BigInteger, db.ForeignKey("client_contacts.id", ondelete="CASCADE"), nullable=False, index=True)
    conversation_id = db.Column(db.BigInteger, db.ForeignKey("conversations.id", ondelete="CASCADE"), index=True)
    message_id = db.Column(db.BigInteger, db.ForeignKey("messages.id", ondelete="SET NULL"), index=True)
    chat_jid = db.Column(db.String(120), nullable=False, index=True)
    payload = db.Column(JSONB, nullable=False, default=dict, server_default="{}")
    state = db.Column(db.String(20), nullable=False, default="queued", server_default="queued", index=True)
    attempts = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    next_attempt_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow, index=True)
    claimed_by = db.Column(db.String(120))
    lease_expires_at = db.Column(db.DateTime(timezone=True), index=True)
    provider_message_id = db.Column(db.String(120), unique=True, index=True)
    provider_response = db.Column(JSONB)
    error_code = db.Column(db.String(64))
    error_detail = db.Column(db.Text)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow, index=True)
    sent_at = db.Column(db.DateTime(timezone=True), index=True)

    @property
    def instance(self):
        return self.session

    __table_args__ = (
        CheckConstraint(
            "state IN ('queued','processing','sent','failed','uncertain','blocked')",
            name="ck_outbound_job_state",
        ),
        Index("ix_outbound_jobs_session_state_next", "session", "state", "next_attempt_at"),
        UniqueConstraint("provider_message_id", name="uq_outbound_jobs_provider_message_id"),
    )


class SystemEvent(db.Model):
    """Actual infrastructure availability intervals (whatsapp_down / scrape_failed), never inferred from silence."""
    __tablename__ = "system_events"
    id = db.Column(db.BigInteger, primary_key=True)
    kind = db.Column(db.String(24), nullable=False, index=True)
    line_id = db.Column(db.BigInteger, db.ForeignKey("whatsapp_phone_numbers.id", ondelete="SET NULL"), index=True)
    agent_id = db.Column(db.BigInteger, db.ForeignKey("user_accounts.id", ondelete="SET NULL"), index=True)
    session_name = db.Column(db.String(120), nullable=False, default="", server_default="")
    source_key = db.Column(db.String(128), nullable=False, default="", server_default="", index=True)
    start_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow, index=True)
    end_at = db.Column(db.DateTime(timezone=True), index=True)
    reason = db.Column(db.String(300), nullable=False, default="", server_default="")
    meta = db.Column(JSONB, nullable=False, default=dict, server_default="{}")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)

    __table_args__ = (
        CheckConstraint("kind IN ('whatsapp_down','scrape_failed')", name="ck_system_event_kind"),
        Index("ix_system_events_kind_line_start", "kind", "line_id", "start_at"),
        Index("ix_system_events_kind_agent_start", "kind", "agent_id", "start_at"),
        Index(
            "uq_system_events_open_wa_down",
            "line_id",
            unique=True,
            postgresql_where=text("kind = 'whatsapp_down' AND end_at IS NULL AND line_id IS NOT NULL"),
        ),
    )


class SyncCheckpoint(db.Model):
    """Per-session persistent sync & analytical processing checkpoint separating retrieved vs. processed."""
    __tablename__ = "sync_checkpoints"
    id = db.Column(db.BigInteger, primary_key=True)
    line_id = db.Column(db.BigInteger, db.ForeignKey("whatsapp_phone_numbers.id", ondelete="CASCADE"), nullable=False, unique=True)
    agent_id = db.Column(db.BigInteger, db.ForeignKey("user_accounts.id", ondelete="SET NULL"), index=True)
    session_name = db.Column(db.String(120), nullable=False, default="", server_default="")
    tracking_started_at = db.Column(db.DateTime(timezone=True))
    last_retrieved_at = db.Column(db.DateTime(timezone=True))
    last_retrieved_message_id = db.Column(db.String(120), nullable=False, default="", server_default="")
    last_processed_at = db.Column(db.DateTime(timezone=True))
    last_processed_message_id = db.Column(db.String(120), nullable=False, default="", server_default="")
    last_processed_db_id = db.Column(db.BigInteger)
    processing_state = db.Column(db.String(20), nullable=False, default="idle", server_default="idle")
    processing_started_at = db.Column(db.DateTime(timezone=True))
    last_disconnect_at = db.Column(db.DateTime(timezone=True))
    last_reconnect_at = db.Column(db.DateTime(timezone=True))
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)

    __table_args__ = (
        CheckConstraint("processing_state IN ('idle','processing','interrupted','failed')", name="ck_sync_checkpoint_state"),
    )


class PropertyInquiry(db.Model):
    """Derived, rebuildable per-client-property inquiry with fixed 24h dedupe and 24h reply attribution."""
    __tablename__ = "property_inquiries"
    id = db.Column(db.BigInteger, primary_key=True)
    contact_id = db.Column(db.BigInteger, db.ForeignKey("client_contacts.id", ondelete="CASCADE"), nullable=False, index=True)
    conversation_id = db.Column(db.BigInteger, db.ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False, index=True)
    line_id = db.Column(db.BigInteger, db.ForeignKey("whatsapp_phone_numbers.id", ondelete="SET NULL"), index=True)
    agent_id = db.Column(db.BigInteger, db.ForeignKey("user_accounts.id", ondelete="SET NULL"), index=True)
    property_code = db.Column(db.String(64), nullable=False, index=True)
    source = db.Column(db.String(24), nullable=False, default="post_text", server_default="post_text")
    source_url = db.Column(db.String(2048), nullable=False, default="", server_default="")
    trigger_message_id = db.Column(db.BigInteger, db.ForeignKey("messages.id", ondelete="CASCADE"), nullable=False, index=True)
    inquired_at = db.Column(db.DateTime(timezone=True), nullable=False, index=True)
    window_end_at = db.Column(db.DateTime(timezone=True), nullable=False, index=True)
    replied_message_id = db.Column(db.BigInteger, db.ForeignKey("messages.id", ondelete="SET NULL"), index=True)
    replied_at = db.Column(db.DateTime(timezone=True))
    is_replied = db.Column(db.Boolean, nullable=False, default=False, server_default="false", index=True)
    counts_for_analytics = db.Column(db.Boolean, nullable=False, default=True, server_default="true", index=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)

    __table_args__ = (
        UniqueConstraint("trigger_message_id", "property_code", name="uq_inquiry_msg_property"),
        CheckConstraint("source IN ('facebook_button','post_text','facebook_link')", name="ck_property_inquiry_source"),
        Index("ix_inquiries_contact_prop_window", "contact_id", "property_code", "inquired_at", "window_end_at"),
        Index("ix_inquiries_agent_inquired", "agent_id", "inquired_at"),
        Index("ix_inquiries_conv_pending", "conversation_id", "is_replied", "window_end_at"),
    )


class ClientConflict(db.Model):
    """Conflict log when an already-owned client messages a second agent's WhatsApp session."""
    __tablename__ = "client_conflicts"
    id = db.Column(db.BigInteger, primary_key=True)
    client_id = db.Column(db.BigInteger, db.ForeignKey("client_contacts.id", ondelete="CASCADE"), nullable=False, index=True)
    contacting_agent_id = db.Column(db.BigInteger, db.ForeignKey("user_accounts.id", ondelete="CASCADE"), nullable=False, index=True)
    first_seen = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    last_seen = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    last_alerted_at = db.Column(db.DateTime(timezone=True))
    count = db.Column(db.Integer, nullable=False, default=1, server_default="1")
    status = db.Column(db.String(12), nullable=False, default="open", server_default="open", index=True)
    resolved_at = db.Column(db.DateTime(timezone=True))
    resolved_by_code = db.Column(db.String(12))

    __table_args__ = (
        UniqueConstraint("client_id", "contacting_agent_id", name="uq_client_conflict_pair"),
        CheckConstraint("status IN ('open','resolved')", name="ck_client_conflict_status"),
    )


class Viewing(db.Model):
    """Scheduled client property viewing (معاينة), extensible post-viewing outcomes stored in JSONB."""
    __tablename__ = "viewings"
    id = db.Column(db.BigInteger, primary_key=True)
    client_id = db.Column(db.BigInteger, db.ForeignKey("client_contacts.id", ondelete="CASCADE"), nullable=False, index=True)
    agent_id = db.Column(db.BigInteger, db.ForeignKey("user_accounts.id", ondelete="CASCADE"), nullable=False, index=True)
    created_by = db.Column(db.BigInteger, db.ForeignKey("user_accounts.id", ondelete="SET NULL"), index=True)
    property_id = db.Column(db.BigInteger, db.ForeignKey("central_properties.id", ondelete="SET NULL"), index=True)
    scheduled_at = db.Column(db.DateTime(timezone=True), nullable=False, index=True)
    status = db.Column(db.String(16), nullable=False, default="scheduled", server_default="scheduled", index=True)
    feedback_text = db.Column(db.Text, nullable=False, default="", server_default="")
    feedback_at = db.Column(db.DateTime(timezone=True))
    notified_at = db.Column(db.DateTime(timezone=True))
    outcome = db.Column(JSONB, nullable=False, default=dict, server_default="{}")
    version = db.Column(db.Integer, nullable=False, default=1, server_default="1")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)
    updated_by = db.Column(db.String(12))
    deleted_at = db.Column(db.DateTime(timezone=True), index=True)

    __table_args__ = (
        CheckConstraint("status IN ('scheduled','cancelled','done')", name="ck_viewing_status"),
        Index("ix_viewings_agent_scheduled", "agent_id", "scheduled_at"),
        Index("ix_viewings_client_scheduled", "client_id", "scheduled_at"),
    )


class WhatsAppLidMapping(db.Model):
    """Persistent per-line/per-agent mapping from WhatsApp @lid digits to canonical client phone."""
    __tablename__ = "whatsapp_lid_mappings"
    id = db.Column(db.BigInteger, primary_key=True)
    line_id = db.Column(db.BigInteger, db.ForeignKey("whatsapp_phone_numbers.id", ondelete="CASCADE"), nullable=False, index=True)
    agent_id = db.Column(db.BigInteger, db.ForeignKey("user_accounts.id", ondelete="SET NULL"), index=True)
    lid = db.Column(db.String(64), nullable=False)
    phone = db.Column(db.String(64), nullable=False)
    source = db.Column(db.String(32), nullable=False, default="", server_default="")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)

    __table_args__ = (
        UniqueConstraint("line_id", "lid", name="uq_whatsapp_lid_mapping_line_lid"),
        Index("ix_whatsapp_lid_mappings_line_phone", "line_id", "phone"),
    )


class AssignmentPreset(db.Model):
    """Duration presets for agent property assignment batches (Day, Week, Month, Until next assignment, custom)."""
    __tablename__ = "assignment_presets"
    id = db.Column(db.BigInteger, primary_key=True)
    label = db.Column(db.String(80), nullable=False)
    kind = db.Column(db.String(20), nullable=False)  # 'fixed' | 'until_next'
    duration = db.Column(db.Integer)  # seconds for 'fixed'; NULL for 'until_next'
    is_system = db.Column(db.Boolean, nullable=False, default=False, server_default="false")
    created_by = db.Column(db.BigInteger, db.ForeignKey("user_accounts.id", ondelete="SET NULL"))
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)

    __table_args__ = (
        CheckConstraint("kind IN ('fixed','until_next')", name="ck_assignment_preset_kind"),
    )


class AssignmentBatch(db.Model):
    """A single assignment batch assigning one or more properties to one or more agents."""
    __tablename__ = "assignment_batches"
    id = db.Column(db.BigInteger, primary_key=True)
    name = db.Column(db.String(120), nullable=False, default="", server_default="")
    preset_id = db.Column(db.BigInteger, db.ForeignKey("assignment_presets.id", ondelete="SET NULL"))
    starts_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    ends_at = db.Column(db.DateTime(timezone=True))  # NULL for until_next
    status = db.Column(db.String(20), nullable=False, default="active", server_default="active", index=True)
    created_by = db.Column(db.BigInteger, db.ForeignKey("user_accounts.id", ondelete="SET NULL"), index=True)
    idempotency_key = db.Column(db.String(120), unique=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)

    __table_args__ = (
        CheckConstraint("status IN ('active','expired','ended')", name="ck_assignment_batch_status"),
    )


class BatchAgent(db.Model):
    """Agents included in an assignment batch."""
    __tablename__ = "batch_agents"
    batch_id = db.Column(db.BigInteger, db.ForeignKey("assignment_batches.id", ondelete="CASCADE"), primary_key=True)
    agent_id = db.Column(db.BigInteger, db.ForeignKey("user_accounts.id", ondelete="CASCADE"), primary_key=True)


class PropertyAssignment(db.Model):
    """Per-agent, per-property assignment record within a batch."""
    __tablename__ = "property_assignments"
    id = db.Column(db.BigInteger, primary_key=True)
    batch_id = db.Column(db.BigInteger, db.ForeignKey("assignment_batches.id", ondelete="CASCADE"), nullable=False, index=True)
    agent_id = db.Column(db.BigInteger, db.ForeignKey("user_accounts.id", ondelete="CASCADE"), nullable=False)
    property_id = db.Column(db.BigInteger, db.ForeignKey("central_properties.id", ondelete="CASCADE"), nullable=False)
    starts_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    ends_at = db.Column(db.DateTime(timezone=True))  # NULL for until_next
    status = db.Column(db.String(20), nullable=False, default="active", server_default="active")
    notified_expired_at = db.Column(db.DateTime(timezone=True))
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)

    __table_args__ = (
        UniqueConstraint("batch_id", "agent_id", "property_id", name="uq_property_assignment_batch_agent_prop"),
        Index("ix_property_assignments_agent_prop_status_ends", "agent_id", "property_id", "status", "ends_at"),
        CheckConstraint("status IN ('active','expired','ended')", name="ck_property_assignment_status"),
    )


class ClientPropertyRecord(db.Model):
    """Append-only record of a client expressing interest in a property via an agent, with assignment attribution snapshots."""
    __tablename__ = "client_property_records"
    id = db.Column(db.BigInteger, primary_key=True)
    client_id = db.Column(db.BigInteger, nullable=False)
    property_id = db.Column(db.BigInteger, nullable=False)
    agent_id = db.Column(db.BigInteger, nullable=False)
    message_id = db.Column(db.BigInteger)
    channel = db.Column(db.String(32), nullable=False, default="whatsapp", server_default="whatsapp")
    occurred_at = db.Column(db.DateTime(timezone=True), nullable=False)
    batch_id = db.Column(db.BigInteger)
    was_assigned = db.Column(db.Boolean, nullable=False, default=False, server_default="false")
    client_name_snapshot = db.Column(db.String(160), nullable=False, default="", server_default="")
    property_code_snapshot = db.Column(db.String(64), nullable=False, default="", server_default="")
    property_title_snapshot = db.Column(db.String(200), nullable=False, default="", server_default="")
    batch_name_snapshot = db.Column(db.String(120), nullable=False, default="", server_default="")
    backfilled = db.Column(db.Boolean, nullable=False, default=False, server_default="false")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)

    __table_args__ = (
        UniqueConstraint("client_id", "property_id", "agent_id", "message_id", name="uq_cpr_client_prop_agent_msg"),
        Index("ix_cpr_batch_occurred", "batch_id", "occurred_at"),
        Index("ix_cpr_agent_occurred", "agent_id", "occurred_at"),
        Index("ix_cpr_property_occurred", "property_id", "occurred_at"),
    )


class ChangeLog(db.Model):
    """Append-only entity mutation log (immutability enforced by DB trigger change_log_no_change)."""
    __tablename__ = "change_log"
    id = db.Column(db.BigInteger, primary_key=True)
    entity = db.Column(db.String(32), nullable=False, index=True)
    entity_id = db.Column(db.String(64), nullable=False, index=True)
    version = db.Column(db.Integer, nullable=False)
    author_code = db.Column(db.String(12))
    author_role = db.Column(db.String(12))
    changes = db.Column(JSONB, nullable=False, default=dict, server_default=db.text("'{}'::jsonb"))
    device_id = db.Column(db.String(64))
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow, index=True)

    __table_args__ = (
        Index("ix_change_log_entity_id_ver", "entity", "entity_id", "version"),
    )


class OfflineDevice(db.Model):
    """Registered client devices holding an offline snapshot (supports owner remote revoke -> wipe)."""
    __tablename__ = "offline_devices"
    id = db.Column(db.BigInteger, primary_key=True)
    user_id = db.Column(db.BigInteger, db.ForeignKey("user_accounts.id", ondelete="CASCADE"), nullable=False, index=True)
    device_id = db.Column(db.String(64), nullable=False)
    label = db.Column(db.String(120), nullable=False, default="", server_default="")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    last_seen_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    revoked_at = db.Column(db.DateTime(timezone=True), index=True)

    __table_args__ = (
        UniqueConstraint("user_id", "device_id", name="uq_offline_device_user_dev"),
    )


class SurveyTenant(db.Model):
    """Per-agency branding, working hours, holidays, and rate limits for the buyer survey add-on."""
    __tablename__ = "survey_tenants"
    id = db.Column(db.BigInteger, primary_key=True)
    slug = db.Column(db.String(64), unique=True, nullable=False)
    name = db.Column(db.String(120), nullable=False)
    logo_url = db.Column(db.String(300), nullable=False, default="/static/img/logo-mark.svg", server_default="/static/img/logo-mark.svg")
    brand_color = db.Column(db.String(7), nullable=False, default="#0F5C5C", server_default="#0F5C5C")
    working_hours_start = db.Column(db.String(5), nullable=False, default="10:00", server_default="10:00")
    working_hours_end = db.Column(db.String(5), nullable=False, default="19:00", server_default="19:00")
    holidays = db.Column(JSONB, nullable=False, default=list, server_default=db.text("'[]'::jsonb"))
    hourly_send_limit = db.Column(db.Integer, nullable=False, default=20, server_default="20")
    privacy_policy_url = db.Column(db.String(300), nullable=False, default="/s/privacy", server_default="/s/privacy")
    surveys_enabled = db.Column(db.Boolean, nullable=False, default=True, server_default="true")
    s2_live_suggestions_enabled = db.Column(db.Boolean, nullable=False, default=True, server_default="true")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)


class Area(db.Model):
    """Canonical Egyptian areas/districts for structured market-intelligence demand capture."""
    __tablename__ = "areas"
    id = db.Column(db.BigInteger, primary_key=True)
    governorate_en = db.Column(db.String(80), nullable=False, index=True)
    governorate_ar = db.Column(db.String(80), nullable=False)
    district_en = db.Column(db.String(120), nullable=False, index=True)
    district_ar = db.Column(db.String(120), nullable=False)
    name_en = db.Column(db.String(140), nullable=False)
    name_ar = db.Column(db.String(140), nullable=False)
    active = db.Column(db.Boolean, nullable=False, default=True, server_default="true")

    __table_args__ = (
        UniqueConstraint("governorate_en", "district_en", "name_en", name="uq_areas_gov_dist_name"),
    )


class SurveyFieldCode(db.Model):
    """Permanent, versioned registry of buyer survey chip codes (never renamed or deleted)."""
    __tablename__ = "survey_field_codes"
    code = db.Column(db.String(64), primary_key=True)
    category = db.Column(db.String(40), nullable=False, index=True)
    version = db.Column(db.Integer, nullable=False, default=1, server_default="1")
    label_ar = db.Column(db.String(160), nullable=False)
    sort_order = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    active = db.Column(db.Boolean, nullable=False, default=True, server_default="true")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)


class SurveyOptOut(db.Model):
    """Permanent per-tenant buyer opt-out ledger keyed strictly by one-way buyer_hash (no phone stored)."""
    __tablename__ = "survey_opt_outs"
    id = db.Column(db.BigInteger, primary_key=True)
    tenant_id = db.Column(db.BigInteger, db.ForeignKey("survey_tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    buyer_hash = db.Column(db.String(64), nullable=False, index=True)
    opted_out_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)

    __table_args__ = (
        UniqueConstraint("tenant_id", "buyer_hash", name="uq_survey_opt_out_tenant_buyer"),
    )


class SurveySend(db.Model):
    """Scheduled/dispatched buyer survey instance with single-use opaque signed token."""
    __tablename__ = "survey_sends"
    id = db.Column(db.String(36), primary_key=True)
    tenant_id = db.Column(db.BigInteger, db.ForeignKey("survey_tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    type = db.Column(db.String(4), nullable=False, index=True)
    lead_id = db.Column(db.BigInteger, db.ForeignKey("leads.id", ondelete="SET NULL"), index=True)
    conversation_id = db.Column(db.BigInteger, db.ForeignKey("conversations.id", ondelete="SET NULL"), index=True)
    viewing_id = db.Column(db.BigInteger, db.ForeignKey("viewings.id", ondelete="SET NULL"), index=True)
    agent_id = db.Column(db.BigInteger, db.ForeignKey("user_accounts.id", ondelete="SET NULL"), index=True)
    property_id = db.Column(db.BigInteger, db.ForeignKey("central_properties.id", ondelete="SET NULL"), index=True)
    parent_send_id = db.Column(db.String(36), db.ForeignKey("survey_sends.id", ondelete="SET NULL"), index=True)
    buyer_hash = db.Column(db.String(64), nullable=False, index=True)
    token_hash = db.Column(db.String(64), unique=True, index=True)
    trigger_at = db.Column(db.DateTime(timezone=True), nullable=False)
    scheduled_at = db.Column(db.DateTime(timezone=True), nullable=False, index=True)
    sent_at = db.Column(db.DateTime(timezone=True), index=True)
    expires_at = db.Column(db.DateTime(timezone=True))
    status = db.Column(db.String(16), nullable=False, default="scheduled", server_default="scheduled", index=True)
    opted_out = db.Column(db.Boolean, nullable=False, default=False, server_default="false")
    error = db.Column(db.String(300), nullable=False, default="", server_default="")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)

    __table_args__ = (
        CheckConstraint("type IN ('S1','S2','S3')", name="ck_survey_send_type"),
        CheckConstraint(
            "status IN ('scheduled','sending','sent','in_progress','completed','cancelled','skipped','expired','failed')",
            name="ck_survey_send_status",
        ),
        Index("ix_survey_sends_tenant_status_sched", "tenant_id", "status", "scheduled_at"),
        Index("ix_survey_sends_tenant_buyer_type", "tenant_id", "buyer_hash", "type"),
    )


class SurveyResponse(db.Model):
    """Structured buyer survey answer (links only to agent_id, property_id, area_id, and one-way buyer_hash; zero phone/text)."""
    __tablename__ = "survey_responses"
    id = db.Column(db.BigInteger, primary_key=True)
    tenant_id = db.Column(db.BigInteger, db.ForeignKey("survey_tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    send_id = db.Column(db.String(36), db.ForeignKey("survey_sends.id", ondelete="CASCADE"), unique=True, nullable=False)
    agent_id = db.Column(db.BigInteger, db.ForeignKey("user_accounts.id", ondelete="SET NULL"), index=True)
    property_id = db.Column(db.BigInteger, db.ForeignKey("central_properties.id", ondelete="SET NULL"), index=True)
    area_id = db.Column(db.BigInteger, db.ForeignKey("areas.id", ondelete="SET NULL"), index=True)
    buyer_hash = db.Column(db.String(64), nullable=False, index=True)
    rating = db.Column(db.SmallInteger)
    reason_codes = db.Column(JSONB, nullable=False, default=list, server_default=db.text("'[]'::jsonb"))
    note = db.Column(db.String(140), nullable=False, default="", server_default="")
    source_channel = db.Column(db.String(64))
    found_status = db.Column(db.String(64))
    property_type = db.Column(db.String(64))
    budget_band = db.Column(db.String(64))
    match_with_description = db.Column(db.String(64))
    price_opinion = db.Column(db.String(64))
    next_step = db.Column(db.String(64))
    answered_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow, index=True)
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)

    __table_args__ = (
        CheckConstraint("rating IS NULL OR (rating >= 1 AND rating <= 5)", name="ck_survey_response_rating"),
        Index("ix_survey_responses_tenant_agent_answered", "tenant_id", "agent_id", "answered_at"),
    )
