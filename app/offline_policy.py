"""Central declarative offline cache policy, field privacy registry, and snapshot builder.

All offline snapshot filtering is driven by `CACHE_POLICY` (entity x role -> allowlist/rule).
Adding a role requires only adding a column in `CACHE_POLICY`.
Any field or entity not explicitly allowlisted fails closed (excluded / `private: True`).
"""
from __future__ import annotations

import os
from datetime import timedelta
from decimal import Decimal
from typing import Any

from . import phone_scanner, properties as props_svc, services
from .models import (
    ClientContact,
    Conversation,
    CustomFieldDefinition,
    Inventory,
    InventoryEntry,
    Message,
    PropertyMedia,
    UserAccount,
    WhatsAppPhoneNumber,
    utcnow,
)
from .permissions import can

ALL = "*"
NONE = None
FILTER_NO_PHONE = "filter:no_phone"

DEFAULT_LEASE_HOURS = 48
DEFAULT_OWNER_CHAT_DAYS = 90

# Single declarative entity x role offline cache policy.
# Always online-only entities (assignments, notifications, analytics) are NONE for every role.
CACHE_POLICY: dict[str, dict[str, Any]] = {
    "property": {
        "owner": ALL,
        "agent": [
            "id", "code", "title", "property_type", "transaction",
            "city", "address", "area", "area_unit", "price", "currency",
            "price_per_meter", "down_payment", "installments_years", "delivery_year",
            "bedrooms", "bathrooms", "floor", "furnishing",
            "availability", "status", "is_incomplete", "description", "ad",
            "thumb", "inventories", "version", "updated_at",
        ],
        "developer": NONE,
    },
    "client": {
        "owner": ALL,
        "agent": NONE,  # whole Clients page is private for agents, including their own clients
        "developer": NONE,
    },
    "message": {
        "owner": ALL,
        "agent": FILTER_NO_PHONE,  # phone-containing & media messages replaced with {id, locked: true} tombstones
        "developer": NONE,
    },
    "agent": {
        "owner": ALL,
        "agent": ["id", "account_code", "name"],
        "developer": ["id", "account_code", "name"],
    },
    "assignment": {"owner": NONE, "agent": NONE, "developer": NONE},
    "notification": {"owner": NONE, "agent": NONE, "developer": NONE},
    "analytics": {"owner": NONE, "agent": NONE, "developer": NONE},
}

# Static entity field registry: every field explicitly declares `private: bool` and online capability.
# Any field absent from this registry defaults to `private: True` (fail closed).
STATIC_FIELD_REGISTRY: dict[str, dict[str, dict[str, Any]]] = {
    "property": {
        "id": {"private": False, "capability": "properties.view"},
        "code": {"private": False, "capability": "properties.view"},
        "title": {"private": False, "capability": "properties.view"},
        "property_type": {"private": False, "capability": "properties.view"},
        "transaction": {"private": False, "capability": "properties.view"},
        "city": {"private": False, "capability": "properties.view"},
        "address": {"private": False, "capability": "properties.view"},
        "area": {"private": False, "capability": "properties.view"},
        "area_unit": {"private": False, "capability": "properties.view"},
        "price": {"private": False, "capability": "properties.view"},
        "currency": {"private": False, "capability": "properties.view"},
        "price_per_meter": {"private": False, "capability": "properties.view"},
        "down_payment": {"private": False, "capability": "properties.view"},
        "installments_years": {"private": False, "capability": "properties.view"},
        "delivery_year": {"private": False, "capability": "properties.view"},
        "bedrooms": {"private": False, "capability": "properties.view"},
        "bathrooms": {"private": False, "capability": "properties.view"},
        "floor": {"private": False, "capability": "properties.view"},
        "furnishing": {"private": False, "capability": "properties.view"},
        "availability": {"private": False, "capability": "properties.view"},
        "status": {"private": False, "capability": "properties.view"},
        "is_incomplete": {"private": False, "capability": "properties.view"},
        "description": {"private": False, "capability": "properties.view"},
        "ad": {"private": False, "capability": "properties.view"},
        "thumb": {"private": False, "capability": "properties.view"},
        "inventories": {"private": False, "capability": "properties.view"},
        "version": {"private": False, "capability": "properties.view"},
        "updated_at": {"private": False, "capability": "properties.view"},
        # Private property fields (never included in agent offline snapshots)
        "contact_info": {"private": True, "capability": "properties.private_fields"},
        "commission_details": {"private": True, "capability": "properties.private_fields"},
        "internal_notes": {"private": True, "capability": "owner_only"},
        "ai_instructions": {"private": True, "capability": "owner_only"},
        "source": {"private": True, "capability": "owner_only"},
        "facebook_urls": {"private": True, "capability": "owner_only"},
        "ai_enabled": {"private": True, "capability": "owner_only"},
        "access": {"private": True, "capability": "owner_only"},
        "created_by_code": {"private": True, "capability": "owner_only"},
    },
    "client": {
        "id": {"private": True, "capability": "clients.view"},
        "name": {"private": True, "capability": "clients.view"},
        "phone": {"private": True, "capability": "clients.view"},
        "notes": {"private": True, "capability": "clients.view"},
        "primary_agent_id": {"private": True, "capability": "clients.view"},
    },
    "agent": {
        "id": {"private": False, "capability": "agents.view"},
        "account_code": {"private": False, "capability": "agents.view"},
        "name": {"private": False, "capability": "agents.view"},
        "contact_info": {"private": True, "capability": "owner_only"},
        "username": {"private": True, "capability": "owner_only"},
    },
}


def policy_for(entity: str, role: str) -> Any:
    """Look up the cache policy for (entity, role); unknown entities or roles fail closed (NONE)."""
    entity_rules = CACHE_POLICY.get(entity)
    if not isinstance(entity_rules, dict):
        return NONE
    return entity_rules.get(role, NONE)


def is_field_private(entity: str, field: str, custom_defs_by_key: dict[str, CustomFieldDefinition] | None = None) -> bool:
    """Return True unless the field is explicitly allowlisted with private=False (fail closed)."""
    if entity == "property" and field.startswith("custom."):
        ckey = field.split(".", 1)[1]
        if custom_defs_by_key is not None:
            cdef = custom_defs_by_key.get(ckey)
            return True if cdef is None or not cdef.active else bool(cdef.private)
        cdef = CustomFieldDefinition.query.filter_by(key=ckey, scope=props_svc.CENTRAL).first()
        return True if cdef is None or not cdef.active else bool(cdef.private)
    spec = (STATIC_FIELD_REGISTRY.get(entity) or {}).get(field)
    if spec is None:
        return True
    return bool(spec.get("private", True))


def build_capabilities(actor: UserAccount) -> dict[str, Any]:
    """Build client-side capability hints + server permission version."""
    is_owner = actor.role == "owner"
    return {
        "version": int(getattr(actor, "perm_version", 1) or 1),
        "can": {
            "properties.view": is_owner or can(actor, "property.view_published"),
            "properties.private_fields": is_owner or can(actor, "property.view_private"),
            "properties.add": is_owner or can(actor, "property.add_hq"),
            "properties.edit": is_owner or can(actor, "property.edit_permitted"),
            "properties.delete": is_owner or can(actor, "property.delete_hq"),
            "properties.assign": is_owner or can(actor, "properties.assign"),
            "clients.view": is_owner or can(actor, "clients.manage_all"),
            "clients.manage_all": is_owner or can(actor, "clients.manage_all"),
            "chats.view": is_owner or can(actor, "whatsapp.view_assigned"),
            "chats.view_all": is_owner,
            "chats.send": is_owner or can(actor, "whatsapp.send"),
            "agents.view": is_owner or can(actor, "agents.view"),
            "inventories.manage": is_owner or can(actor, "inventory.manage_entries"),
            "owner_only": is_owner,
        },
    }


def build_field_policy(custom_defs: list[CustomFieldDefinition] | None = None) -> dict[str, str]:
    """Map every private field path (`<entity>.<field>`) to the capability required to view it online."""
    policy: dict[str, str] = {}
    for entity, fields in STATIC_FIELD_REGISTRY.items():
        for fname, spec in fields.items():
            if spec.get("private", True):
                policy[f"{entity}.{fname}"] = str(spec.get("capability") or "owner_only")
    defs = custom_defs if custom_defs is not None else CustomFieldDefinition.query.filter_by(scope=props_svc.CENTRAL).all()
    for cdef in defs:
        if cdef.private or not cdef.active:
            policy[f"property.custom.{cdef.key}"] = "properties.private_fields"
    return policy


def _num(val: Any) -> float | None:
    if val is None:
        return None
    if isinstance(val, Decimal):
        return float(val)
    return float(val)


def _snapshot_lease_hours(override: int | None = None) -> int:
    if override is not None:
        return max(1, int(override))
    raw = services.get_setting("offline_snapshot_lease_hours", None)
    if raw in (None, ""):
        raw = os.environ.get("OFFLINE_SNAPSHOT_LEASE_HOURS", DEFAULT_LEASE_HOURS)
    try:
        return max(1, int(raw))
    except (TypeError, ValueError):
        return DEFAULT_LEASE_HOURS


def _owner_chat_window_days() -> int:
    raw = services.get_setting("offline_owner_chat_days", None)
    if raw in (None, ""):
        raw = os.environ.get("OFFLINE_OWNER_CHAT_DAYS", DEFAULT_OWNER_CHAT_DAYS)
    try:
        return max(1, int(raw))
    except (TypeError, ValueError):
        return DEFAULT_OWNER_CHAT_DAYS


def _build_properties_section(
    actor: UserAccount,
    rule: Any,
    custom_defs: list[CustomFieldDefinition],
) -> tuple[list[dict[str, Any]], set[str]]:
    if rule is NONE:
        return [], set()

    props = props_svc._visible_base(actor).order_by(
        props_svc.CentralProperty.id.desc()
    ).all()
    if not props:
        return [], set()

    prop_ids = [p.id for p in props]

    # First image media per property -> single thumbnail URL
    thumb_by_prop: dict[int, str] = {}
    for m in (
        PropertyMedia.query.filter(
            PropertyMedia.property_id.in_(prop_ids),
            PropertyMedia.kind == "image",
        )
        .order_by(PropertyMedia.property_id.asc(), PropertyMedia.id.asc())
        .all()
    ):
        if m.property_id not in thumb_by_prop:
            thumb_by_prop[m.property_id] = f"/api/properties/media/{m.id}"

    # Active sub-inventory links per property (code, name, color only — scoped to actor's accessible inventories)
    accessible_inv_ids = props_svc.accessible_inventories_query(actor, active_only=True).with_entities(Inventory.id)
    invs_by_prop: dict[int, list[dict[str, str]]] = {pid: [] for pid in prop_ids}
    for pid, inv_code, inv_name, inv_color in (
        InventoryEntry.query.join(Inventory, Inventory.id == InventoryEntry.inventory_id)
        .with_entities(InventoryEntry.central_property_id, Inventory.code, Inventory.name, Inventory.color)
        .filter(
            InventoryEntry.central_property_id.in_(prop_ids),
            InventoryEntry.status == "active",
            Inventory.id.in_(accessible_inv_ids),
        )
        .order_by(Inventory.code.asc())
        .all()
    ):
        invs_by_prop.setdefault(pid, []).append({"code": inv_code, "name": inv_name, "color": inv_color})

    public_custom_keys = {c.key for c in custom_defs if c.active and not c.private}
    active_custom_keys = {c.key for c in custom_defs if c.active}
    allow_all = rule == ALL
    allowed_fields = None if allow_all else set(rule)

    rows: list[dict[str, Any]] = []
    areas: set[str] = set()

    for p in props:
        if p.city:
            areas.add(p.city)

        full_row: dict[str, Any] = {
            "id": p.id,
            "code": p.code,
            "title": p.title,
            "property_type": p.property_type,
            "transaction": p.transaction,
            "city": p.city,
            "address": p.address,
            "area": _num(p.area),
            "area_unit": p.area_unit,
            "price": _num(p.price),
            "currency": p.currency,
            "price_per_meter": _num(p.price_per_meter),
            "down_payment": _num(p.down_payment),
            "installments_years": _num(p.installments_years),
            "delivery_year": p.delivery_year,
            "bedrooms": p.bedrooms,
            "bathrooms": p.bathrooms,
            "floor": p.floor,
            "furnishing": p.furnishing,
            "availability": p.availability,
            "status": p.status,
            "is_incomplete": bool(p.is_incomplete),
            "description": p.description,
            "ad": p.ad or "",
            "thumb": thumb_by_prop.get(p.id),
            "inventories": invs_by_prop.get(p.id, []),
            "version": int(getattr(p, "version", 1) or 1),
            "updated_at": services.iso(p.updated_at),
        }

        if allow_all:
            full_row.update({
                "contact_info": p.contact_info,
                "commission_details": p.commission_details,
                "internal_notes": p.internal_notes,
                "ai_instructions": p.ai_instructions,
                "source": p.source,
                "facebook_urls": list(p.facebook_urls or []),
                "ai_enabled": bool(p.ai_enabled),
                "created_by_code": p.created_by_code,
                "custom": {k: v for k, v in (p.custom or {}).items() if k in active_custom_keys},
            })
            rows.append(full_row)
        else:
            # Strict allowlist: ONLY fields listed in CACHE_POLICY and explicitly non-private
            filtered = {
                k: v for k, v in full_row.items()
                if k in allowed_fields and not is_field_private("property", k)
            }
            safe_custom = {
                k: v for k, v in (p.custom or {}).items()
                if k in public_custom_keys
            }
            filtered["custom"] = safe_custom
            rows.append(filtered)

    return rows, areas


def _build_agents_section(actor: UserAccount, rule: Any) -> list[dict[str, Any]]:
    if rule is NONE:
        return []
    users = (
        UserAccount.query.filter(
            UserAccount.status != "deleted",
            UserAccount.role != "developer",
        )
        .order_by(UserAccount.display_name.asc(), UserAccount.account_code.asc())
        .all()
    )
    if rule == ALL:
        clients_by_agent: dict[int, list[int]] = {}
        for cid, agent_id in ClientContact.query.with_entities(ClientContact.id, ClientContact.primary_agent_id).all():
            if agent_id is not None:
                clients_by_agent.setdefault(agent_id, []).append(cid)
        convs_by_agent: dict[int, list[int]] = {}
        for conv_id, assigned_id, line_agent_id in (
            Conversation.query.join(WhatsAppPhoneNumber, WhatsAppPhoneNumber.id == Conversation.number_id)
            .with_entities(Conversation.id, Conversation.assigned_account_id, WhatsAppPhoneNumber.agent_id)
            .all()
        ):
            eff = line_agent_id if line_agent_id is not None else assigned_id
            if eff is not None:
                convs_by_agent.setdefault(eff, []).append(conv_id)
        return [
            {
                "id": u.id,
                "account_code": u.account_code,
                "name": u.display_name,
                "role": u.role,
                "status": u.status,
                "contact_info": u.contact_info,
                "client_ids": clients_by_agent.get(u.id, []),
                "conversation_ids": convs_by_agent.get(u.id, []),
            }
            for u in users
        ]

    allowed = set(rule)
    out = []
    for u in users:
        row = {"id": u.id, "account_code": u.account_code, "name": u.display_name}
        out.append({k: v for k, v in row.items() if k in allowed and not is_field_private("agent", k)})
    return out


def _build_clients_and_conversations_section(rule: Any) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    if rule != ALL:
        return [], []
    clients = ClientContact.query.order_by(ClientContact.id.desc()).all()
    client_rows = [
        {
            "id": c.id,
            "name": c.name,
            "phone": c.phone,
            "primary_agent_id": c.primary_agent_id,
            "notes": c.notes or "",
            "version": int(getattr(c, "version", 1) or 1),
            "created_at": services.iso(c.created_at),
        }
        for c in clients
    ]
    convs = (
        Conversation.query.join(WhatsAppPhoneNumber, WhatsAppPhoneNumber.id == Conversation.number_id)
        .add_columns(WhatsAppPhoneNumber.agent_id)
        .order_by(Conversation.last_message_at.desc().nullslast(), Conversation.id.desc())
        .all()
    )
    conv_rows = [
        {
            "id": conv.id,
            "contact_id": conv.contact_id,
            "assigned_account_id": conv.assigned_account_id,
            "line_agent_id": line_agent_id,
            "last_message_at": services.iso(conv.last_message_at),
            "unread_count": int(conv.unread_count or 0),
        }
        for conv, line_agent_id in convs
    ]
    return client_rows, conv_rows


def _build_messages_section(
    actor: UserAccount,
    rule: Any,
    *,
    after_id: int | None = None,
) -> list[dict[str, Any]]:
    if rule is NONE:
        return []

    if rule == ALL:
        # Owner tier: all messages within the configured window (default 90 days), optional incremental after_id
        cutoff = utcnow() - timedelta(days=_owner_chat_window_days())
        q = Message.query.filter(Message.timestamp >= cutoff)
        if after_id is not None and after_id > 0:
            q = q.filter(Message.id > after_id)
        rows = q.order_by(Message.id.asc()).all()
        return [
            {
                "id": m.id,
                "conversation_id": m.conversation_id,
                "direction": m.direction,
                "msg_type": m.msg_type,
                "body": m.body,
                "timestamp": services.iso(m.timestamp),
                "status": m.status,
                "sent_by_code": m.sent_by_code,
                "locked": False,
            }
            for m in rows
        ]

    if rule == FILTER_NO_PHONE:
        if not can(actor, "whatsapp.view_assigned"):
            return []
        from . import messaging as ms

        visible_conv_ids = [
            row[0] for row in ms.visible_conversations_query(actor).with_entities(Conversation.id).all()
        ]
        if not visible_conv_ids:
            return []
        q = Message.query.filter(Message.conversation_id.in_(visible_conv_ids))
        if after_id is not None and after_id > 0:
            q = q.filter(Message.id > after_id)
        rows = q.order_by(Message.id.asc()).all()
        out: list[dict[str, Any]] = []
        for m in rows:
            # Structural privacy: non-text attachments (images, voice notes, files) are always locked for agents.
            # Phone scanner safety net: fail closed if flagged or not yet scanned by current scanner version.
            is_attachment = (m.msg_type or "text") != "text"
            flagged = bool(m.has_phone)
            if not flagged and int(m.scanner_version or 0) != phone_scanner.SCANNER_VERSION:
                flagged = phone_scanner.has_phone(m.body)
            if is_attachment or flagged:
                out.append({
                    "id": m.id,
                    "conversation_id": m.conversation_id,
                    "direction": m.direction,
                    "timestamp": services.iso(m.timestamp),
                    "locked": True,
                })
            else:
                # Never include sender_phone, recipient_phone, or client contact metadata
                out.append({
                    "id": m.id,
                    "conversation_id": m.conversation_id,
                    "direction": m.direction,
                    "msg_type": "text",
                    "body": m.body,
                    "timestamp": services.iso(m.timestamp),
                    "status": m.status,
                    "locked": False,
                })
        return out

    return []


def build_snapshot(
    actor: UserAccount,
    *,
    after_id: int | None = None,
    lease_hours: int | None = None,
) -> dict[str, Any]:
    """Build the complete role-aware offline snapshot strictly from CACHE_POLICY."""
    now = utcnow()
    hours = _snapshot_lease_hours(lease_hours)
    expires = now + timedelta(hours=hours)
    role = actor.role

    custom_defs = CustomFieldDefinition.query.filter_by(scope=props_svc.CENTRAL).order_by(
        CustomFieldDefinition.position.asc(), CustomFieldDefinition.id.asc()
    ).all()

    prop_rule = policy_for("property", role)
    client_rule = policy_for("client", role)
    msg_rule = policy_for("message", role)
    agent_rule = policy_for("agent", role)

    prop_rows, areas = _build_properties_section(actor, prop_rule, custom_defs)
    agent_rows = _build_agents_section(actor, agent_rule)
    msg_rows = _build_messages_section(actor, msg_rule, after_id=after_id)

    core_defs = props_svc.list_core_field_defs(actor)
    type_def = next((d for d in core_defs if d["key"] == "property_type"), None)
    types = list(type_def["options"]) if type_def else []

    active_invs = (
        props_svc.accessible_inventories_query(actor, active_only=True)
        .order_by(Inventory.code.asc())
        .all()
    )
    inv_lookups = [{"code": inv.code, "name": inv.name, "color": inv.color} for inv in active_invs]

    snapshot: dict[str, Any] = {
        "generated_at": services.iso(now),
        "expires_at": services.iso(expires),
        "user": {
            "id": actor.id,
            "code": actor.account_code,
            "role": role,
            "name": actor.display_name,
        },
        "permissions": build_capabilities(actor),
        "field_policy": build_field_policy(custom_defs),
        "policy_hints": {
            "clients_cached": client_rule is not NONE,
            "properties_cached": prop_rule is not NONE,
            "messages_cached": msg_rule is not NONE,
            "agents_cached": agent_rule is not NONE,
            "online_only": ["assignments", "notifications", "analytics"],
        },
        "properties": prop_rows,
        "lookups": {
            "areas": sorted(areas),
            "types": types,
            "inventories": inv_lookups,
        },
        "messages": msg_rows,
        "agents": agent_rows,
    }

    if client_rule is not NONE:
        client_rows, conv_rows = _build_clients_and_conversations_section(client_rule)
        snapshot["clients"] = client_rows
        snapshot["conversations"] = conv_rows

    return snapshot
