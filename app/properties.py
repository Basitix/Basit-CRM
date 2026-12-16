"""HQ Inventory (central properties), custom fields, inventories and inventory entries."""
import re
import uuid
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

from flask import current_app
from sqlalchemy import Numeric, and_, case, cast, false, func, or_, true
from sqlalchemy.exc import IntegrityError

from . import services, versioning
from .errors import ApiError
from .extensions import db
from .models import (CentralProperty, CustomFieldDefinition, Inventory, InventoryEntry, PropertyAccess, PropertyChange,
                     PropertyIdReservation, PropertyMedia, UserAccount, utcnow)
from .permissions import can
from .workflow import emit
from .search_feasibility import InventoryStatsService, get_ptype_synonyms

CENTRAL = "AAA"
DEFAULT_INV_COLOR = "#2c5aa0"
HEX_COLOR = re.compile(r"#[0-9a-fA-F]{6}")
CORE = {
    "title": ("str", 160), "address": ("str", 200), "city": ("str", 80), "property_type": ("str", 40),
    "transaction": ("choice", ["sale", "rent"]),
    "price": ("num", Decimal("999999999999.99")), "currency": ("cur", None), "bedrooms": ("int", 50), "bathrooms": ("int", 50),
    "price_per_meter": ("num", Decimal("9999999999.99")),
    "down_payment": ("num", Decimal("999999999999.99")),
    "installments_years": ("num", Decimal("99.9")),
    "delivery_year": ("str", 40),
    "area": ("num", Decimal("99999999.99")), "area_unit": ("choice", ["m2", "ft2"]), "floor": ("str", 20),
    "furnishing": ("choice", ["", "furnished", "semi_furnished", "unfurnished"]),
    "availability": ("choice", ["available", "reserved", "sold", "rented", "unavailable"]),
    "description": ("str", 5000), "ad": ("str", 5000), "contact_info": ("str", 120), "commission_details": ("str", 1000),
    "internal_notes": ("str", 5000), "ai_instructions": ("str", 3000), "source": ("str", 80),
}
OWNER_ONLY = {"internal_notes", "ai_instructions"}  # never shown to or editable by agents
FIELD_TYPES = [
    "date", "text", "description", "link", "image", "video", "address",
    "multiline", "number", "currency", "boolean", "select", "multiselect",
]
IMAGE_MAGIC = {"image/jpeg": (b"\xff\xd8\xff",), "image/png": (b"\x89PNG\r\n\x1a\n",)}
MEDIA_LIMITS = {"image": 15 * 1024 * 1024, "video": 100 * 1024 * 1024}


# ---------------- value cleaning ----------------
def _clean(kind, arg, v):
    if kind == "str":
        v = "" if v is None else v
        if not isinstance(v, str) or len(v.strip()) > arg:
            raise ValueError(f"Use at most {arg} characters.")
        return v.strip()
    if kind == "choice" and v == "" and "" in arg:
        return ""
    if v is None or v == "":
        return None
    if kind in ("num", "int"):
        try:
            n = Decimal(str(v))
        except InvalidOperation:
            raise ValueError("Enter a number.")
        if isinstance(v, bool) or not n.is_finite() or n < 0:
            raise ValueError("Enter a number that is zero or more.")
        if kind == "int":
            if n != n.to_integral_value() or n > arg:
                raise ValueError(f"Enter a whole number up to {arg}.")
            return int(n)
        if arg is not None and n > arg:
            raise ValueError(f"Enter a number no greater than {arg}.")
        return n
    if kind == "cur":
        if not isinstance(v, str) or not re.fullmatch(r"[A-Za-z]{3}", v):
            raise ValueError("Use a 3-letter currency code.")
        return v.upper()
    if kind == "choice":
        if v not in arg:
            raise ValueError("Choose one of: " + ", ".join(x for x in arg if x))
        return v
    raise ValueError("Unsupported field.")


def clean_core(data, keys=None, errors=None):
    errors = errors if errors is not None else {}
    out = {}
    core_cfg = get_core_fields_config()
    for k in (keys or CORE):
        if k not in data:
            continue
        kind, arg = CORE[k]
        custom_opts = (core_cfg.get(k) or {}).get("options")
        if kind == "choice" and isinstance(custom_opts, list) and custom_opts:
            merged_arg = list(dict.fromkeys([*(arg or []), *[str(x).strip() for x in custom_opts if str(x or "").strip()]]))
            if "" in (arg or []) and "" not in merged_arg:
                merged_arg.insert(0, "")
            arg = merged_arg
        try:
            val = _clean(kind, arg, data[k])
            if k in ("currency", "area_unit", "availability", "transaction") and val in (None, ""):
                raise ValueError("This field is required.")
            out[k] = val
        except ValueError as e:
            errors[k] = str(e)
    return out


REMOVED_CORE_FIELDS = {"source", "commission_details", "internal_notes"}

# Explicit allowlist of non-private generic core property fields (every other field defaults to private=True).
PUBLIC_CORE_FIELD_KEYS = frozenset({
    "title", "property_type", "transaction", "price", "currency",
    "price_per_meter", "down_payment", "installments_years", "delivery_year",
    "bedrooms", "bathrooms", "area", "area_unit", "floor", "furnishing",
    "availability", "city", "address", "description", "ad",
})

DEFAULT_CORE_FIELD_DEFS = [
    {"key": "title", "label": "Title", "data_type": "text", "active": True, "locked": True, "private": False, "options": []},
    {"key": "property_type", "label": "Type", "data_type": "select", "active": True, "locked": False, "private": False, "options": [
        "apartment", "house", "basement", "studio", "office", "villa", "duplex",
        "penthouse", "chalet", "townhouse", "twin_house", "commercial", "clinic",
        "building", "land", "warehouse",
    ]},
    {"key": "transaction", "label": "Transaction", "data_type": "select", "active": True, "locked": False, "private": False, "options": ["sale", "rent"]},
    {"key": "price", "label": "Price", "data_type": "currency", "active": True, "locked": False, "private": False, "options": []},
    {"key": "currency", "label": "Currency", "data_type": "text", "active": True, "locked": False, "private": False, "options": ["EGP", "USD", "EUR", "SAR", "AED"]},
    {"key": "area", "label": "Area", "data_type": "number", "active": True, "locked": False, "private": False, "options": []},
    {"key": "area_unit", "label": "Area unit", "data_type": "select", "active": True, "locked": False, "private": False, "options": ["m2", "ft2"]},
    {"key": "floor", "label": "Floor", "data_type": "text", "active": True, "locked": False, "private": False, "options": []},
    {"key": "furnishing", "label": "Furnishing", "data_type": "select", "active": True, "locked": False, "private": False, "options": ["furnished", "semi_furnished", "unfurnished"]},
    {"key": "availability", "label": "Availability", "data_type": "select", "active": True, "locked": False, "private": False, "options": ["available", "reserved", "sold", "rented", "unavailable"]},
    {"key": "city", "label": "City / area", "data_type": "address", "active": True, "locked": False, "private": False, "options": []},
    {"key": "address", "label": "Address", "data_type": "address", "active": True, "locked": False, "private": False, "options": []},
    {"key": "description", "label": "Description", "data_type": "description", "active": True, "locked": False, "private": False, "options": []},
    {"key": "ad", "label": "Property Ad", "data_type": "description", "active": True, "locked": False, "private": False, "options": []},
    {"key": "contact_info", "label": "Contact", "data_type": "text", "active": True, "locked": False, "private": True, "options": []},
    {"key": "ai_instructions", "label": "AI instructions", "data_type": "multiline", "active": True, "locked": False, "private": True, "options": [], "owner_only": True},
]


def get_core_fields_config():
    raw = services.get_setting("core_fields_config", {})
    return raw if isinstance(raw, dict) else {}


def _ensure_core_field_manager(actor):
    if getattr(actor, "role", None) not in ("owner", "developer"):
        raise ApiError(403, "forbidden", "Only the owner or developer can customize core fields.")


def _find_core_field_base(key):
    if key in REMOVED_CORE_FIELDS:
        return None
    return next((x for x in DEFAULT_CORE_FIELD_DEFS if x["key"] == key), None)


def list_core_field_defs(actor=None):
    cfg = get_core_fields_config()
    is_owner = actor is None or getattr(actor, "role", None) in ("owner", "developer")
    out = []
    for base in DEFAULT_CORE_FIELD_DEFS:
        if base.get("owner_only") and not is_owner:
            continue
        k = base["key"]
        if k in REMOVED_CORE_FIELDS:
            continue
        ov = cfg.get(k) if isinstance(cfg.get(k), dict) else {}
        if ov.get("deleted") is True:
            continue
        label = str(ov.get("label") or base["label"]).strip() or base["label"]
        active = True if base.get("locked") else bool(ov.get("active", base["active"]))
        opts = ov.get("options") if isinstance(ov.get("options"), list) else list(base.get("options") or [])
        out.append({
            "key": k,
            "label": label,
            "data_type": base["data_type"],
            "active": active,
            "locked": bool(base.get("locked")),
            "private": bool(base.get("private", k not in PUBLIC_CORE_FIELD_KEYS)),
            "options": [str(x).strip() for x in opts if str(x or "").strip()],
            "owner_only": bool(base.get("owner_only")),
        })
    return out


def update_core_field_def(actor, key, data):
    _ensure_core_field_manager(actor)
    base = _find_core_field_base(key)
    cfg = dict(get_core_fields_config())
    cur = dict(cfg.get(key) if isinstance(cfg.get(key), dict) else {})
    if not base or cur.get("deleted") is True:
        raise ApiError(404, "not_found", "Core field not found.")
    data = services._body(data)
    errors = {}
    if "label" in data:
        lbl = services.check_text(data, "label", 60, errors, required=True)
        if lbl:
            cur["label"] = lbl
    if "active" in data:
        if base.get("locked") and data["active"] is False:
            errors["active"] = "This field is essential and cannot be hidden."
        elif not base.get("locked"):
            cur["active"] = bool(data["active"])
    if "options" in data and isinstance(data["options"], list):
        cur["options"] = [str(x).strip()[:40] for x in data["options"] if str(x or "").strip()][:40]
    if errors:
        services._fail(errors)
    cfg[key] = cur
    services.set_setting("core_fields_config", cfg)
    services.audit("field.core_update", actor, "core_field", key, cur)
    db.session.commit()
    return next(x for x in list_core_field_defs(actor) if x["key"] == key)


def delete_core_field_def(actor, key):
    """Permanently hide/remove a non-essential core field from the CRM field configuration."""
    _ensure_core_field_manager(actor)
    base = _find_core_field_base(key)
    cfg = dict(get_core_fields_config())
    cur = dict(cfg.get(key) if isinstance(cfg.get(key), dict) else {})
    if not base or cur.get("deleted") is True:
        raise ApiError(404, "not_found", "Core field not found.")
    if base.get("locked"):
        raise ApiError(400, "essential_field", "This field is essential and cannot be hidden or deleted.")
    cur["active"] = False
    cur["deleted"] = True
    cfg[key] = cur
    services.set_setting("core_fields_config", cfg)
    services.audit("field.core_delete", actor, "core_field", key, {"label": cur.get("label") or base["label"]})
    db.session.commit()


def active_fields(scope=CENTRAL):
    return CustomFieldDefinition.query.filter_by(active=True, scope=scope).order_by(
        CustomFieldDefinition.position, CustomFieldDefinition.id).all()


def can_view_private(actor):
    return actor.role == "owner" or can(actor, "property.view_private")


def visible_fields(actor, scope=CENTRAL):
    """Active fields this actor may know exist. Private HQ fields are invisible to everyone else, by name and by value."""
    defs = active_fields(scope)
    return defs if can_view_private(actor) else [f for f in defs if not f.private]


def private_keys():
    """Every private field key, archived ones included: their old values stay hidden too."""
    return {f.key for f in CustomFieldDefinition.query.filter_by(private=True)}


def clean_custom(values, defs, errors, only=None):
    """Validate custom values against their definitions. Unknown or archived keys are rejected."""
    by_key = {d.key: d for d in defs}
    out = {}
    for key, raw in (values or {}).items():
        if only is not None and key not in only:
            continue
        d = by_key.get(key)
        if not d:
            errors[key] = "Unknown field."
            continue
        try:
            out[key] = _custom_value(d, raw)
        except ValueError as e:
            errors[key] = str(e)
    return out


def _custom_value(d, v):
    if v is None or v == "" or v == []:
        return None
    t, rules = d.data_type, d.validation or {}
    if t in ("text", "multiline", "description", "address"):
        default_limit = 5000 if t in ("multiline", "description") else 500
        limit = int(rules.get("max_length", default_limit))
        if not isinstance(v, str) or len(v) > limit:
            raise ValueError(f"Use at most {limit} characters.")
        return v.strip()
    if t == "link":
        if not isinstance(v, str) or len(v.strip()) > 2000:
            raise ValueError("Enter a valid URL starting with http:// or https://.")
        url = v.strip()
        if not re.match(r"^https?://\S+$", url, re.IGNORECASE):
            raise ValueError("Enter a valid URL starting with http:// or https://.")
        return url
    if t == "image":
        if not isinstance(v, str) or len(v.strip()) > 2000:
            raise ValueError("Provide a valid image upload or URL.")
        url = v.strip()
        if not (re.match(r"^https?://\S+$", url, re.IGNORECASE)
                or re.match(r"^/api/(fields/)?media/\S+$", url)
                or url.startswith("data:image/")):
            raise ValueError("Provide a valid image upload or URL.")
        return url
    if t == "video":
        if not isinstance(v, str) or len(v.strip()) > 2000:
            raise ValueError("Provide a valid video upload or embed link.")
        url = v.strip()
        if not (re.match(r"^https?://\S+$", url, re.IGNORECASE)
                or re.match(r"^/api/(fields/)?media/\S+$", url)
                or url.startswith("data:video/")):
            raise ValueError("Provide a valid video upload or embed link.")
        return url
    if t in ("number", "currency"):
        try:
            n = Decimal(str(v))
        except InvalidOperation:
            raise ValueError("Enter a number.")
        if isinstance(v, bool) or not n.is_finite():
            raise ValueError("Enter a number.")
        if "min" in rules and n < Decimal(str(rules["min"])):
            raise ValueError(f"Must be at least {rules['min']}.")
        if "max" in rules and n > Decimal(str(rules["max"])):
            raise ValueError(f"Must be at most {rules['max']}.")
        return float(n)
    if t == "date":
        try:
            return date.fromisoformat(v).isoformat()
        except (TypeError, ValueError):
            raise ValueError("Use the date format YYYY-MM-DD.")
    if t == "boolean":
        if not isinstance(v, bool):
            raise ValueError("Must be true or false.")
        return v
    if t == "select":
        if v not in (d.options or []):
            raise ValueError("Choose one of the listed options.")
        return v
    if t == "multiselect":
        allowed = list(d.options or [])
        vals = [v] if isinstance(v, str) else v
        if not isinstance(vals, list):
            raise ValueError("Choose from the listed options.")
        cleaned, seen = [], set()
        for item in vals:
            if not isinstance(item, str):
                raise ValueError("Choose from the listed options.")
            s = item.strip()
            if not s:
                continue
            if s not in allowed:
                raise ValueError("Choose one of the listed options.")
            if s not in seen:
                seen.add(s)
                cleaned.append(s)
        return cleaned or None
    raise ValueError("Unsupported field type.")


# ---------------- IDs ----------------
def _reserve(code, kind):
    if not PropertyIdReservation.query.filter_by(code=code).first():
        db.session.add(PropertyIdReservation(code=code, kind=kind))


def new_central_code(owner):
    while True:
        n = services.allocate_id(f"prop:{CENTRAL}")
        code = f"{owner.account_code}-{CENTRAL}-{n:06d}"
        if not PropertyIdReservation.query.filter_by(code=code).first() and not CentralProperty.query.filter_by(code=code).first():
            _reserve(code, "central")
            return code


def new_inventory_code():
    while True:
        code = inventory_letters(services.allocate_id("inventory"))
        if not Inventory.query.filter_by(code=code).first():
            return code


def inventory_letters(n):
    """1 -> AAB. AAA (index 0) is reserved for the HQ Inventory and can never be produced."""
    if n < 1 or n >= 26 ** 3:
        raise ApiError(409, "inventory_ids_exhausted", "No inventory IDs are left.")
    return "".join(chr(65 + (n // 26 ** i) % 26) for i in (2, 1, 0))


def _inv_account_code(inv, fallback_account=None):
    owner = db.session.get(UserAccount, inv.account_id) if getattr(inv, "account_id", None) else None
    if owner and owner.account_code:
        return owner.account_code
    return fallback_account.account_code if fallback_account else ""


def new_entry_code(account, inv, central_property=None):
    owner_code = _inv_account_code(inv, account)
    if central_property is not None and getattr(central_property, "code", None) and "-" in central_property.code:
        prop_seq = central_property.code.rsplit("-", 1)[-1]
        code = f"{owner_code}-{inv.code}-{prop_seq}"
        if not InventoryEntry.query.filter_by(code=code).first():
            _reserve(code, "entry")
            return code
    while True:
        n = services.allocate_id(f"prop:{CENTRAL}")
        code = f"{owner_code}-{inv.code}-{n:06d}"
        if not PropertyIdReservation.query.filter_by(code=code).first() and not InventoryEntry.query.filter_by(code=code).first():
            _reserve(code, "entry")
            return code


# ---------------- central property access ----------------
def get_property(code):
    p = CentralProperty.query.filter_by(code=code).first()
    if not p or p.status == "deleted":
        raise ApiError(404, "not_found", "Property not found.")
    return p


def access_row(actor, p):
    return PropertyAccess.query.filter_by(property_id=p.id, account_id=actor.id).first()


def is_creator(actor, p):
    """An account holding 'add to HQ inventory' always sees and may edit the properties it added itself."""
    return (actor.role != "owner" and p.status != "deleted" and p.created_by_code == actor.account_code
            and can(actor, "property.add_hq"))


def can_manage_access(actor, p):
    """Who decides which agents may see a property: the owner, and an account holding 'add to HQ inventory'
    for the properties it added itself."""
    return actor.role == "owner" or is_creator(actor, p)


def get_manageable_property(actor, code):
    p = get_visible_property(actor, code)  # 404 when the property is not visible to this account
    if not can_manage_access(actor, p):
        raise ApiError(403, "forbidden", "You do not have permission to change who can see this property.")
    return p


def _active_agent_codes():
    rows = UserAccount.query.filter_by(role="agent", status="active").order_by(UserAccount.account_code)
    return [u.account_code for u in rows]


def access_candidates(actor):
    """The agent accounts a property can be shared with (what the Publish & access screen lists)."""
    if actor.role != "owner" and not can(actor, "property.add_hq"):
        raise ApiError(403, "forbidden", "You do not have permission to share HQ properties.")
    rows = UserAccount.query.filter_by(role="agent", status="active").order_by(UserAccount.account_code)
    return [{"code": u.account_code, "display_name": u.display_name, "role": u.role} for u in rows]


def visible_to(actor, p):
    if actor.role == "owner":
        return p.status != "deleted"
    if is_creator(actor, p):
        return True
    return p.status == "published" and can(actor, "property.view_published") and access_row(actor, p) is not None


def get_visible_property(actor, code):
    p = CentralProperty.query.filter_by(code=code).first()
    if not p or not visible_to(actor, p):
        raise ApiError(404, "not_found", "Property not found.")  # same answer whether it exists or not
    return p


def format_property_ad(p) -> str:
    """Return the property's Ad text, or a clean formatted summary fallback if Ad is empty."""
    ad_text = str(getattr(p, "ad", "") or "").strip()
    if ad_text:
        return ad_text
    lines = []
    title = str(getattr(p, "title", "") or "").strip()
    if title:
        lines.append(title)
    loc_parts = [str(x).strip() for x in (getattr(p, "city", ""), getattr(p, "address", "")) if str(x or "").strip()]
    if loc_parts:
        lines.append(" - ".join(loc_parts))
    spec_parts = []
    if getattr(p, "property_type", ""):
        spec_parts.append(str(p.property_type).replace("_", " ").title())
    if getattr(p, "transaction", ""):
        spec_parts.append("For Rent" if p.transaction == "rent" else "For Sale")
    if getattr(p, "area", None) is not None:
        unit = "m²" if getattr(p, "area_unit", "m2") == "m2" else str(p.area_unit)
        area_val = float(p.area)
        spec_parts.append(f"{int(area_val) if area_val.is_integer() else area_val} {unit}")
    if getattr(p, "bedrooms", None) is not None:
        spec_parts.append(f"{p.bedrooms} Beds")
    if getattr(p, "bathrooms", None) is not None:
        spec_parts.append(f"{p.bathrooms} Baths")
    if spec_parts:
        lines.append(" | ".join(spec_parts))
    if getattr(p, "price", None) is not None:
        price_val = float(p.price)
        price_str = f"{int(price_val):,}" if price_val.is_integer() else f"{price_val:,.2f}"
        lines.append(f"Price: {price_str} {getattr(p, 'currency', 'EGP') or 'EGP'}")
    desc = str(getattr(p, "description", "") or "").strip()
    if desc:
        lines.append(desc[:1200])
    if getattr(p, "code", ""):
        lines.append(f"Ref: {p.code}")
    return "\n".join(lines).strip()


def _load_property_inventories(prop_ids, actor=None):
    if not prop_ids:
        return {}
    q = (
        db.session.query(InventoryEntry, Inventory)
        .join(Inventory, Inventory.id == InventoryEntry.inventory_id)
        .filter(
            InventoryEntry.central_property_id.in_(prop_ids),
            InventoryEntry.status == "active",
            Inventory.deleted_at.is_(None),
        )
    )
    if actor is not None and actor.role != "owner":
        accessible_ids = accessible_inventories_query(actor).with_entities(Inventory.id)
        q = q.filter(Inventory.id.in_(accessible_ids))
    rows = q.order_by(Inventory.id.asc()).all()
    out = {}
    for entry, inv in rows:
        out.setdefault(entry.central_property_id, []).append({
            "code": inv.code,
            "name": inv.name,
            "color": inv.color or DEFAULT_INV_COLOR,
            "entry_code": entry.code,
        })
    return out


def serialize_property(p, viewer, detail=False, *, visible_keys=None, priv_keys=None, media_rows=None,
                       access_rows=None, account_codes=None, active_agent_count=None, inventory_rows=None,
                       assigned_state=None):
    owner = viewer.role == "owner"
    if visible_keys is None:
        visible_keys = {f.key for f in visible_fields(viewer)}
    d = {"code": p.code, "status": p.status, "is_incomplete": p.is_incomplete, "inventory": CENTRAL,
         "version": int(getattr(p, "version", 1) or 1), "updated_by": getattr(p, "updated_by", None),
         "created_at": services.iso(p.created_at),
         "updated_at": services.iso(p.updated_at), "published_at": services.iso(p.published_at),
         "custom": {k: v for k, v in (p.custom or {}).items() if k in visible_keys}}
    for k, (kind, _) in CORE.items():
        if k in OWNER_ONLY and not owner:
            continue
        v = getattr(p, k)
        d[k] = float(v) if isinstance(v, Decimal) else v
    d["formatted_ad"] = format_property_ad(p)
    if assigned_state is None and detail:
        from . import assignments as _asvc
        assigned_state = _asvc.get_assigned_state([p.id], agent_id=viewer.id).get(p.id)
    if assigned_state is not None:
        can_see_all = owner or can(viewer, "properties.assign")
        if can_see_all:
            d["assigned_state"] = assigned_state
        else:
            mine = bool(assigned_state.get("assigned_to_me"))
            d["assigned_state"] = {"assigned": mine, "assigned_to_me": mine, "agents": []}
    if inventory_rows is not None:
        d["inventories"] = inventory_rows
    elif detail:
        d["inventories"] = _load_property_inventories([p.id], actor=viewer).get(p.id, [])
    a_list = None
    if owner:
        d["ai_enabled"] = p.ai_enabled
        d["facebook_urls"] = p.facebook_urls or []
        d["created_by_code"] = p.created_by_code
        a_list = (access_rows if access_rows is not None
                  else list(PropertyAccess.query.filter_by(property_id=p.id)))
        if active_agent_count is None:
            active_agent_count = UserAccount.query.filter_by(role="agent", status="active").count()
        d["access_count"] = len(a_list)
        d["visible_to_all"] = bool(p.status == "published" and (active_agent_count == 0 or len(a_list) >= active_agent_count))
    if detail or media_rows is not None:
        m_list = (media_rows if media_rows is not None
                  else PropertyMedia.query.filter_by(property_id=p.id).order_by(PropertyMedia.id))
        d["media"] = [{"id": m.id, "kind": m.kind, "filename": m.filename, "mime": m.mime, "size": m.size}
                      for m in m_list]
    if detail:
        if a_list is None:
            a_list = (access_rows if access_rows is not None
                      else list(PropertyAccess.query.filter_by(property_id=p.id)))
        if can_manage_access(viewer, p):
            d["access"] = [
                {"account": (account_codes[a.account_id] if account_codes and a.account_id in account_codes
                             else _code(a.account_id)),
                 "editable_fields": a.editable_fields}
                for a in a_list
            ]
        if not owner:
            row = (next((a for a in a_list if a.account_id == viewer.id), None)
                   if access_rows is not None else access_row(viewer, p))
            d["editable_fields"] = (row.editable_fields if row and can(viewer, "property.edit_permitted") else [])
            if is_creator(viewer, p):
                d["editable_fields"] = sorted((set(CORE) - OWNER_ONLY) | visible_keys)
            pk = priv_keys if priv_keys is not None else private_keys()
            d["editable_fields"] = [k for k in d["editable_fields"] if k not in pk or can_view_private(viewer)]
    return d


def _code(account_id):
    return db.session.get(UserAccount, account_id).account_code


# ---------------- central property CRUD (owner) ----------------
def _apply(p, data, errors, partial, actor):
    vals = clean_core(data, None, errors)
    if not partial and not vals.get("title"):
        errors["title"] = "This field is required."
    if "title" in vals and not vals["title"]:
        errors["title"] = "This field is required."
    for k, v in vals.items():
        setattr(p, k, v)
    if getattr(p, "price_per_meter", None) is None and p.price is not None and p.area is not None:
        try:
            if Decimal(str(p.area)) > 0:
                p.price_per_meter = round(Decimal(str(p.price)) / Decimal(str(p.area)), 2)
        except Exception:
            pass
    if "ai_enabled" in data:
        if isinstance(data["ai_enabled"], bool):
            p.ai_enabled = data["ai_enabled"]
        else:
            errors["ai_enabled"] = "Must be true or false."
    if "facebook_urls" in data:
        from .leads import normalize_facebook_url
        urls = data["facebook_urls"]
        norm = [normalize_facebook_url(u) for u in urls] if isinstance(urls, list) and len(urls) <= 20 else None
        if norm is None or any(n is None for n in norm):
            errors["facebook_urls"] = "Provide up to 20 valid Facebook post links."
        else:
            p.facebook_urls = sorted(set(norm))
    if "custom" in data:
        if not isinstance(data["custom"], dict):
            errors["custom"] = "Custom fields must be an object."
        else:
            merged = dict(p.custom or {})
            for k, v in clean_custom(data["custom"], visible_fields(actor), errors).items():
                old_v = merged.get(k)
                if old_v and old_v != v:
                    _unlink_field_media_url(old_v)
                if v is None:
                    merged.pop(k, None)
                else:
                    merged[k] = v
            p.custom = merged
    return vals


PLACEHOLDER_TITLE = "Untitled draft"


def missing_for_publish(p):
    """What a property still lacks before it can be published."""
    out = []
    if not p.title or p.title == PLACEHOLDER_TITLE:
        out.append("title")
    if not p.city:
        out.append("city")
    if p.price is None:
        out.append("price")
    return out


def publish_gaps(p):
    """Everything still missing before a property can be published: the essentials and any required custom field."""
    return missing_for_publish(p) + [d.label for d in active_fields() if d.required and (p.custom or {}).get(d.key) in (None, "")]


AGENT_BLOCKED = OWNER_ONLY | {"ai_enabled", "facebook_urls"}


def _reject_owner_only(actor, data):
    if actor.role != "owner":
        bad = sorted(k for k in data if k in AGENT_BLOCKED)
        if bad:
            raise ApiError(403, "field_not_editable", f"You may not set: {', '.join(bad)}.")


def _maybe_evaluate_waitlist(p):
    """Trigger waitlist fulfillment matching when a property is published and available."""
    if p is None or p.status != "published" or (p.availability or "").lower() != "available":
        return
    from . import clients_service

    clients_service.evaluate_waitlist_for_property(p)


def _sync_property_inventories_in_tx(actor, p, inventory_codes, *, sync_removals=False):
    if not isinstance(inventory_codes, list):
        raise ApiError(400, "invalid_request", "inventory_codes must be a list of inventory codes.")
    desired_codes = []
    seen = set()
    for raw in inventory_codes:
        code = str(raw or "").strip().upper()
        if code and code not in seen:
            seen.add(code)
            desired_codes.append(code)

    accessible_invs = accessible_inventories_query(actor).all()
    invs_by_code = {inv.code: inv for inv in accessible_invs}
    accessible_inv_ids = {inv.id for inv in accessible_invs}
    unknown = [c for c in desired_codes if c not in invs_by_code]
    if unknown:
        raise ApiError(400, "invalid_inventory", f"Unknown inventory code(s): {', '.join(unknown)}.")

    existing_rows = InventoryEntry.query.filter_by(central_property_id=p.id).all()
    by_inv_id = {e.inventory_id: e for e in existing_rows}
    desired_ids = {invs_by_code[c].id for c in desired_codes}

    added_codes = []
    removed_codes = []
    for code in desired_codes:
        inv = invs_by_code[code]
        ex = by_inv_id.get(inv.id)
        if ex:
            if ex.status != "active":
                ex.status = "active"
                ex.updated_at = utcnow()
                added_codes.append(code)
        else:
            e = InventoryEntry(
                code=new_entry_code(actor, inv, p),
                inventory_id=inv.id,
                account_id=inv.account_id,
                central_property_id=p.id,
            )
            db.session.add(e)
            added_codes.append(code)

    if sync_removals:
        invs_by_id = {inv.id: inv for inv in invs_by_code.values()}
        for ex in existing_rows:
            # Never touch links belonging to another account's private/inaccessible inventory.
            if ex.status == "active" and ex.inventory_id in accessible_inv_ids and ex.inventory_id not in desired_ids:
                ex.status = "removed"
                ex.updated_at = utcnow()
                inv = invs_by_id.get(ex.inventory_id)
                if inv:
                    removed_codes.append(inv.code)

    db.session.flush()
    return added_codes, removed_codes


def set_property_inventories(actor, p, inventory_codes):
    """Synchronize which inventories contain `p` (add and/or remove) for accounts with inventory.manage_entries."""
    if not can(actor, "inventory.manage_entries"):
        raise ApiError(403, "forbidden", "You do not have permission to manage properties in inventories.")
    added, removed = _sync_property_inventories_in_tx(actor, p, inventory_codes, sync_removals=True)
    if added or removed:
        services.audit(
            "property.inventories_sync",
            actor,
            "property",
            p.code,
            {"added": added, "removed": removed},
        )
    db.session.commit()
    return _load_property_inventories([p.id], actor=actor).get(p.id, [])


def create_property(actor, data):
    data = services._body(data)
    if actor.role != "owner" and not can(actor, "property.add_hq"):
        raise ApiError(403, "forbidden", "You do not have permission to add properties to the HQ Inventory.")
    _reject_owner_only(actor, data)
    p = CentralProperty(code="pending", created_by_code=actor.account_code, status="draft", title="")
    errors = {}
    draft = data.get("draft") is True  # a draft may be saved incomplete; it stays private until it is published
    if draft and not str(data.get("title") or "").strip():
        data = {**data, "title": PLACEHOLDER_TITLE}
    _apply(p, data, errors, partial=False, actor=actor)
    if errors:
        services._fail(errors)
    p.is_incomplete = bool(missing_for_publish(p))
    p.code = new_central_code(actor)
    p.version = 1
    p.updated_by = actor.account_code
    db.session.add(p)
    db.session.flush()
    versioning.bump_and_log("property", p, actor, {"_action": "create", "title": p.title}, entity_id=p.code, bump=False)
    services.audit("property.create", actor, "property", p.code, {"title": p.title})
    if not draft and not publish_gaps(p):
        if actor.role == "owner":
            target_codes = data.get("accounts") if isinstance(data.get("accounts"), list) else _active_agent_codes()
            set_access(actor, p, target_codes, data.get("editable"), publish=True, commit=False)
        else:
            p.status, p.published_at = "published", utcnow()
            services.audit("property.publish", actor, "property", p.code, {"accounts": [], "editable": {}})
    if "inventory_codes" in data and data.get("inventory_codes"):
        if can(actor, "inventory.manage_entries"):
            added_invs, _ = _sync_property_inventories_in_tx(actor, p, data.get("inventory_codes"), sync_removals=False)
            if added_invs:
                services.audit("property.inventories_sync", actor, "property", p.code, {"added": added_invs, "removed": []})
    if actor.role != "owner":  # the owner is told about every property an agent adds
        emit([UserAccount.query.filter_by(role="owner").first()], "property.created", f"{actor.display_name} added {p.title} to the HQ Inventory",
             f"#workspace/{p.code}", p.code, actor)
    _maybe_evaluate_waitlist(p)
    InventoryStatsService.invalidate()
    db.session.commit()
    return p


def _recipients(p, exclude=None):
    ids = [a.account_id for a in PropertyAccess.query.filter_by(property_id=p.id)]
    q = UserAccount.query.filter(UserAccount.id.in_(ids), UserAccount.status == "active") if ids else None
    return [u for u in (q.all() if q is not None else []) if not exclude or u.id != exclude.id]


def _plain(v):
    return float(v) if isinstance(v, Decimal) else v


def _snapshot(p):
    return {**{k: _plain(getattr(p, k)) for k in CORE}, **{"ai_enabled": p.ai_enabled, "facebook_urls": list(p.facebook_urls or [])},
            **{k: v for k, v in (p.custom or {}).items()}}


def _sync_linked_entries(p, changed_keys=None):
    """Keep linked agent inventory entries in sync whenever the HQ property changes."""
    now = utcnow()
    p.updated_at = now
    changed = set(changed_keys or ())
    for entry in InventoryEntry.query.filter_by(central_property_id=p.id, status="active").all():
        entry.updated_at = now
        if changed and entry.overrides:
            updated_ov = {k: v for k, v in entry.overrides.items() if k not in changed}
            if updated_ov != entry.overrides:
                entry.overrides = updated_ov


def record_change(actor, p, before):
    """Store what this edit actually changed (previous and new value per field). Unchanged fields are not recorded."""
    after = _snapshot(p)
    diff = {k: {"from": before.get(k), "to": after.get(k)} for k in sorted(set(before) | set(after)) if before.get(k) != after.get(k)}
    if diff:
        db.session.add(PropertyChange(property_code=p.code, actor_code=actor.account_code, changes=diff))
        _sync_linked_entries(p, diff.keys())
    return diff


def update_property(actor, p, data):
    data = services._body(data)
    _reject_owner_only(actor, data)
    versioning.check_base_version(p, data, current_serializer=lambda: serialize_property(p, actor, detail=True))
    if data.get("draft") is True and p.status == "draft" and "title" in data and not str(data["title"] or "").strip():
        data = {**data, "title": PLACEHOLDER_TITLE}  # saving an unfinished draft
    before_all = _snapshot(p)
    before = {k: getattr(p, k) for k in CORE}
    errors = {}
    vals = _apply(p, data, errors, partial=True, actor=actor)
    if errors:
        services._fail(errors)
    diff = record_change(actor, p, before_all)
    changed = sorted(k for k in vals if before.get(k) != getattr(p, k)) + (["custom"] if "custom" in data and any(k not in CORE for k in diff) else [])
    p.is_incomplete = bool(missing_for_publish(p))
    if changed or diff:
        versioning.bump_and_log("property", p, actor, diff or {k: getattr(p, k) for k in changed}, entity_id=p.code)
        services.audit("property.update", actor, "property", p.code, {"fields": changed or sorted(diff)})
        if p.status == "published":
            shown = [c for c in (changed or sorted(diff)) if c not in OWNER_ONLY]
            if shown:
                emit(_recipients(p), "property.updated", f"Central details changed for {p.title}: {', '.join(shown)}",
                     f"#workspace/{p.code}", p.code, actor)
    _maybe_evaluate_waitlist(p)
    InventoryStatsService.invalidate()
    db.session.commit()
    return p


def delete_property(actor, p):
    """Tombstone: identity, reservation and history remain; the property disappears everywhere."""
    if actor.role != "owner" and not can(actor, "property.delete_hq"):
        raise ApiError(403, "forbidden", "You do not have permission to delete properties from the HQ Inventory.")
    recipients = _recipients(p) if p.status == "published" else []
    p.status, p.deleted_at = "deleted", utcnow()
    versioning.bump_and_log("property", p, actor, {"_action": "soft_delete", "status": "deleted"}, entity_id=p.code)
    PropertyIdReservation.query.filter_by(code=p.code).update({"status": "deleted", "deleted_at": utcnow()})
    InventoryEntry.query.filter_by(central_property_id=p.id, status="active").update(
        {"status": "removed"}, synchronize_session=False
    )
    services.audit("property.delete", actor, "property", p.code, {"title": p.title})
    emit(recipients, "property.unpublished", f"{p.title} is no longer available to you", None, p.code, actor)
    InventoryStatsService.invalidate()
    db.session.commit()


def _accounts_by_code(codes, errors, key="accounts"):
    if not isinstance(codes, list) or any(not isinstance(c, str) for c in codes):
        errors[key] = "Provide a list of account codes."
        return []
    rows = UserAccount.query.filter(UserAccount.account_code.in_(codes), UserAccount.role == "agent",
                                    UserAccount.status == "active").all()
    missing = set(codes) - {u.account_code for u in rows}
    if missing:
        errors[key] = f"Not an active agent account: {sorted(missing)[0]}"
    return rows


def _editable_map(editable, accounts, errors):
    editable = editable if isinstance(editable, dict) else {}
    cfg = get_core_fields_config()
    hidden_core = {cf["key"] for cf in list_core_field_defs() if not cf.get("active", True)}
    deleted_core = {k for k, v in cfg.items() if isinstance(v, dict) and v.get("deleted") is True}
    allowed = (set(CORE) - OWNER_ONLY - REMOVED_CORE_FIELDS - hidden_core - deleted_core - {"title"}) | {d.key for d in active_fields()}
    out = {}
    for code, fields in editable.items():
        if code not in {a.account_code for a in accounts}:
            errors["editable"] = f"{code} is not in the authorized accounts."
        elif not isinstance(fields, list) or set(fields) - allowed:
            errors["editable"] = f"Fields for {code} include something that agents may not edit."
        else:
            out[code] = sorted(set(fields))
    return out


def set_access(actor, p, account_codes, editable=None, publish=False, *, commit=True):
    errors = {}
    accounts = _accounts_by_code(account_codes, errors)
    emap = _editable_map(editable, accounts, errors)
    if publish:
        missing = [d.label for d in active_fields() if d.required and (p.custom or {}).get(d.key) in (None, "")]
        if missing:
            errors["custom"] = "Required before publishing: " + ", ".join(missing)
        gaps = missing_for_publish(p)
        if gaps:
            errors["status"] = "This draft is not complete yet. Add: " + ", ".join(gaps) + "."
    if errors:
        services._fail(errors)
    current = {a.account_id: a for a in PropertyAccess.query.filter_by(property_id=p.id)}
    keep = {u.id for u in accounts}
    was_published = p.status == "published"
    for aid, row in current.items():
        if aid not in keep:
            db.session.delete(row)
    for u in accounts:
        row = current.get(u.id)
        if row:
            row.editable_fields = emap.get(u.account_code, row.editable_fields if editable is None else [])
        else:
            db.session.add(PropertyAccess(property_id=p.id, account_id=u.id, editable_fields=emap.get(u.account_code, [])))
    added = [u for u in accounts if u.id not in current]
    removed = [db.session.get(UserAccount, i) for i in current if i not in keep]
    if publish:
        p.status, p.published_at = "published", utcnow()
    if p.status == "published":
        emit(added, "property.published" if not was_published or publish else "property.access_granted",
             f"{p.title} was published to you", f"#workspace/{p.code}", p.code, actor)
        emit(removed, "property.access_removed", f"You no longer have access to {p.title}", None, p.code, actor)
        if was_published:
            emit([u for u in accounts if u.id in current], "property.access_changed",
                 f"Your access to {p.title} was updated", f"#workspace/{p.code}", p.code, actor)
    services.audit("property.publish" if publish and not was_published else "property.access", actor, "property", p.code,
                   {"accounts": sorted(account_codes), "editable": emap})
    db.session.flush()
    if commit:
        _maybe_evaluate_waitlist(p)
        InventoryStatsService.invalidate()
        db.session.commit()
    return p


def unpublish(actor, p):
    if p.status != "published":
        raise ApiError(409, "not_published", "This property is not published.")
    recipients = _recipients(p)
    p.status = "unpublished"
    emit(recipients, "property.unpublished", f"{p.title} was unpublished", None, p.code, actor)
    services.audit("property.unpublish", actor, "property", p.code, {})
    InventoryStatsService.invalidate()
    db.session.commit()


def history(p):
    from .models import AuditLog
    rows = AuditLog.query.filter(AuditLog.target_id == p.code, AuditLog.action.like("property.%")).order_by(AuditLog.id.desc()).limit(100)
    return [{"id": a.id, "created_at": services.iso(a.created_at), "actor_code": a.actor_code, "action": a.action,
             "summary": a.summary} for a in rows]


def agent_edit_central(actor, p, data):
    """An agent may change only the fields the owner explicitly allowed for this property."""
    data = services._body(data)
    if not can(actor, "property.edit_permitted"):
        raise ApiError(403, "forbidden", "You do not have permission to do this.")
    row = access_row(actor, p)
    if row is None:
        raise ApiError(403, "forbidden", "You do not have permission to edit this property.")
    versioning.check_base_version(p, data, current_serializer=lambda: serialize_property(p, actor, detail=True))
    field_data = {k: v for k, v in data.items() if k != "base_version"}
    allowed = set(row.editable_fields or [])
    if not can_view_private(actor):
        allowed -= private_keys()  # a private field is never editable by someone who cannot see it
    bad = [k for k in field_data if k not in allowed]
    if bad:
        raise ApiError(403, "field_not_editable", f"You may not edit: {', '.join(sorted(bad))}.")
    errors = {}
    before_all = _snapshot(p)
    core = clean_core(field_data, [k for k in field_data if k in CORE], errors)
    for k, v in core.items():
        setattr(p, k, v)
    custom_in = {k: v for k, v in field_data.items() if k not in CORE}
    merged = dict(p.custom or {})
    for k, v in clean_custom(custom_in, visible_fields(actor), errors).items():
        old_v = merged.get(k)
        if old_v and old_v != v:
            _unlink_field_media_url(old_v)
        if v is None:
            merged.pop(k, None)
        else:
            merged[k] = v
    if errors:
        services._fail(errors)
    p.custom = merged
    diff = record_change(actor, p, before_all)
    if diff:
        versioning.bump_and_log("property", p, actor, diff, entity_id=p.code)
    services.audit("property.agent_edit", actor, "property", p.code, {"fields": sorted(field_data)})
    others = [u for u in _recipients(p, exclude=actor)] + [UserAccount.query.filter_by(role="owner").first()]
    emit(others, "property.updated", f"{actor.display_name} updated {p.title}: {', '.join(sorted(field_data))}",
         f"#workspace/{p.code}", p.code, actor)
    _maybe_evaluate_waitlist(p)
    InventoryStatsService.invalidate()
    db.session.commit()
    return p


# ---------------- listing ----------------
def page_args(args, default=25):
    page = max(int(args.get("page", 1)) if str(args.get("page", "1")).isdigit() else 1, 1)
    per = min(max(int(args.get("per_page", default)) if str(args.get("per_page", default)).isdigit() else default, 1), 100)
    return page, per


SORTS = {
    "created_at": CentralProperty.created_at,
    "updated_at": CentralProperty.updated_at,
    "title": CentralProperty.title,
    "price": CentralProperty.price,
    "city": CentralProperty.city,
    "code": CentralProperty.code,
    "bedrooms": CentralProperty.bedrooms,
    "bathrooms": CentralProperty.bathrooms,
    "area": CentralProperty.area,
}


def _order_clauses(args, allowed_map, fallback_col, id_col):
    raw_sort = (args.get("sort") or "").strip()
    default_dir = "asc" if args.get("dir") == "asc" else "desc"
    clauses = []
    seen = set()
    if raw_sort:
        for part in raw_sort.split(","):
            part = part.strip()
            if not part:
                continue
            if ":" in part:
                col_key, direction = part.split(":", 1)
                direction = "asc" if direction.strip().lower() == "asc" else "desc"
            else:
                col_key, direction = part, default_dir
            col_key = col_key.strip()
            if col_key in seen:
                continue
            col = allowed_map.get(col_key)
            if col is not None:
                seen.add(col_key)
                clauses.append((col.asc() if direction == "asc" else col.desc()).nulls_last())
    if not clauses:
        clauses.append(fallback_col.desc().nulls_last())
    clauses.append(id_col.desc())
    return clauses


def _multi_arg(args, key, *, split_commas=True):
    """Extract one or more non-empty values for `key` from a MultiDict or plain dict."""
    if not args:
        return []
    raw_list = args.getlist(key) if hasattr(args, "getlist") else ([args.get(key)] if key in args else [])
    out = []
    seen = set()
    for raw in raw_list:
        if raw is None:
            continue
        if isinstance(raw, (list, tuple, set)):
            parts = [str(x) for x in raw]
        else:
            s = str(raw)
            parts = s.split(",") if split_commas else [s]
        for p in parts:
            v = p.strip()
            if v and v not in seen:
                seen.add(v)
                out.append(v)
    return out


def _visible_base(actor, args=None):
    args = args or {}
    q = CentralProperty.query.filter(CentralProperty.status != "deleted")
    if actor.role != "owner":
        q = q.outerjoin(PropertyAccess, and_(PropertyAccess.property_id == CentralProperty.id, PropertyAccess.account_id == actor.id))
        shared = and_(CentralProperty.status == "published", PropertyAccess.id.isnot(None)) if can(actor, "property.view_published") else false()
        mine = CentralProperty.created_by_code == actor.account_code if can(actor, "property.add_hq") else false()
        q = q.filter(or_(shared, mine))
    statuses = [s for s in _multi_arg(args, "status") if s in ("draft", "published", "unpublished")]
    if statuses and (actor.role == "owner" or can(actor, "property.add_hq")):
        q = q.filter(CentralProperty.status.in_(statuses))
    return q


def _num(args, key):
    try:
        return Decimal(args[key]) if args.get(key) not in (None, "") else None
    except InvalidOperation:
        raise ApiError(400, "invalid_filter", f"{key} must be a number.")


def _date(args, key):
    from datetime import date, datetime, time, timezone
    if not args.get(key):
        return None
    try:
        return datetime.combine(date.fromisoformat(args[key]), time.min, tzinfo=timezone.utc)
    except ValueError:
        raise ApiError(400, "invalid_filter", f"{key} must be a date (YYYY-MM-DD).")


def _address_segment(column, value):
    normalized = func.replace(column, ", ", ",")
    segment = value.strip()
    return or_(
        normalized.ilike(segment),
        normalized.ilike(f"{segment},%"),
        normalized.ilike(f"%,{segment},%"),
        normalized.ilike(f"%,{segment}"),
    )


def _apply_assigned_filters(q, actor, args, prop_id_col):
    from . import assignments as _asvc
    from .models import PropertyAssignment

    raw_assigned = (args.get("assigned") or "").strip().lower()
    raw_agents = _multi_arg(args, "assigned_agent")
    if not raw_assigned and not raw_agents:
        return q

    active_clause = _asvc.active_assignment_clause()
    can_see_all = actor.role == "owner" or can(actor, "properties.assign")

    if raw_agents and can_see_all:
        codes = [x.strip().upper() for x in raw_agents if x.strip() and not x.strip().isdigit()]
        ids = [int(x.strip()) for x in raw_agents if x.strip().isdigit()]
        u_conds = []
        if codes:
            u_conds.append(UserAccount.account_code.in_(codes))
        if ids:
            u_conds.append(UserAccount.id.in_(ids))
        matched_ids = [
            uid for (uid,) in db.session.query(UserAccount.id).filter(or_(*u_conds)).all()
        ] if u_conds else []
        if not matched_ids:
            return q.filter(false())
        sub = (
            db.session.query(PropertyAssignment.property_id)
            .filter(active_clause, PropertyAssignment.agent_id.in_(matched_ids))
        )
        q = q.filter(prop_id_col.in_(sub))

    if raw_assigned in ("assigned", "yes", "true", "1", "mine"):
        sub = db.session.query(PropertyAssignment.property_id).filter(active_clause)
        if raw_assigned == "mine" or not can_see_all:
            sub = sub.filter(PropertyAssignment.agent_id == actor.id)
        q = q.filter(prop_id_col.in_(sub))
    elif raw_assigned in ("unassigned", "not_assigned", "no", "false", "0"):
        sub = db.session.query(PropertyAssignment.property_id).filter(active_clause)
        if not can_see_all:
            sub = sub.filter(PropertyAssignment.agent_id == actor.id)
        q = q.filter(or_(prop_id_col.is_(None), ~prop_id_col.in_(sub)))
    return q


def apply_filters(q, actor, args):
    """The fixed property filters plus one filter per live custom field. Custom filters are looked up against the
    account's visible field definitions, so deleted, archived or private fields can never be filtered on."""
    from datetime import timedelta
    q = _apply_assigned_filters(q, actor, args, CentralProperty.id)
    if args.get("title", "").strip():
        q = q.filter(CentralProperty.title.ilike(f"%{args['title'].strip()}%"))
    cities = _multi_arg(args, "city")
    if cities:
        q = q.filter(or_(*(CentralProperty.city.ilike(c) for c in cities)))
    districts = _multi_arg(args, "district")
    if districts:
        dist_clauses = []
        for selection in districts:
            if "::" in selection:
                governorate, district = selection.split("::", 1)
                dist_clauses.append(and_(CentralProperty.city.ilike(governorate),
                                         _address_segment(CentralProperty.address, district)))
            else:
                dist_clauses.append(_address_segment(CentralProperty.address, selection))
        if dist_clauses:
            q = q.filter(or_(*dist_clauses))
    sources = _multi_arg(args, "source")
    if sources:
        q = q.filter(or_(*(CentralProperty.source.ilike(s) for s in sources)))
    transactions = _multi_arg(args, "transaction")
    if transactions:
        tx_clauses = []
        for raw_tx in transactions:
            trans_val = raw_tx.lower()
            if trans_val in ("sale", "buy"):
                tx_clauses.append(CentralProperty.transaction == "sale")
            elif trans_val in ("rent",):
                tx_clauses.append(CentralProperty.transaction == "rent")
            else:
                tx_clauses.append(CentralProperty.transaction.ilike(trans_val))
        if tx_clauses:
            q = q.filter(or_(*tx_clauses))
    ptypes = _multi_arg(args, "property_type")
    if ptypes:
        pt_clauses = []
        for pt in ptypes:
            variants = get_ptype_synonyms(pt) or [pt]
            pt_clauses.extend(CentralProperty.property_type.ilike(f"%{v}%") for v in variants)
        if pt_clauses:
            q = q.filter(or_(*pt_clauses))
    availabilities = _multi_arg(args, "availability")
    if availabilities:
        q = q.filter(or_(*(CentralProperty.availability.ilike(a) for a in availabilities)))
    lo, hi = _num(args, "min_price"), _num(args, "max_price")
    if lo is not None:
        q = q.filter(CentralProperty.price >= lo)
    if hi is not None:
        q = q.filter(CentralProperty.price <= hi)
    min_bed = _num(args, "min_bedrooms") or _num(args, "bedrooms_min")
    max_bed = _num(args, "max_bedrooms") or _num(args, "bedrooms_max")
    if min_bed is not None:
        q = q.filter(CentralProperty.bedrooms >= int(min_bed))
    if max_bed is not None:
        q = q.filter(CentralProperty.bedrooms <= int(max_bed))
    min_bath = _num(args, "min_bathrooms") or _num(args, "bathrooms_min")
    max_bath = _num(args, "max_bathrooms") or _num(args, "bathrooms_max")
    if min_bath is not None:
        q = q.filter(CentralProperty.bathrooms >= int(min_bath))
    if max_bath is not None:
        q = q.filter(CentralProperty.bathrooms <= int(max_bath))
    min_a = _num(args, "min_area") or _num(args, "size_min")
    max_a = _num(args, "max_area") or _num(args, "size_max")
    if min_a is not None:
        q = q.filter(CentralProperty.area >= min_a)
    if max_a is not None:
        q = q.filter(CentralProperty.area <= max_a)
    max_dp = _num(args, "max_down_payment") or _num(args, "down_payment_max")
    if max_dp is not None:
        q = q.filter(CentralProperty.down_payment <= max_dp)
    min_inst = _num(args, "min_installments") or _num(args, "installments_min") or _num(args, "installments_years_min")
    if min_inst is not None:
        q = q.filter(CentralProperty.installments_years >= min_inst)
    max_ppm = _num(args, "max_price_per_meter") or _num(args, "price_per_meter_max")
    if max_ppm is not None:
        q = q.filter(CentralProperty.price_per_meter <= max_ppm)
    if args.get("delivery_year", "").strip():
        dy = args["delivery_year"].strip()
        if dy.lower() in ("immediate", "ready", "now", "فوري"):
            q = q.filter(or_(
                CentralProperty.delivery_year.ilike("%فوري%"),
                CentralProperty.delivery_year.ilike("%immediate%"),
                CentralProperty.delivery_year.ilike("%ready%"),
                CentralProperty.delivery_year.ilike("%now%"),
            ))
        else:
            q = q.filter(CentralProperty.delivery_year.ilike(f"%{dy}%"))
    d1, d2 = _date(args, "date_from"), _date(args, "date_to")
    if d1:
        q = q.filter(CentralProperty.created_at >= d1)
    if d2:
        q = q.filter(CentralProperty.created_at < d2 + timedelta(days=1))
    for f in visible_fields(actor):
        col = CentralProperty.custom[f.key].astext
        if f.data_type in ("number", "currency"):
            a, b = _num(args, f.key + "_min"), _num(args, f.key + "_max")
            if a is not None:
                q = q.filter(cast(col, Numeric) >= a)
            if b is not None:
                q = q.filter(cast(col, Numeric) <= b)
        elif f.data_type == "date":
            if args.get(f.key + "_min"):
                q = q.filter(col >= args[f.key + "_min"])
            if args.get(f.key + "_max"):
                q = q.filter(col <= args[f.key + "_max"])
        elif f.data_type == "boolean":
            if args.get(f.key) in ("true", "false"):
                q = q.filter(col == args[f.key])
        elif f.data_type == "select":
            vals = _multi_arg(args, f.key)
            if vals:
                q = q.filter(col.in_(vals))
        elif f.data_type == "multiselect":
            vals = _multi_arg(args, f.key)
            if vals:
                q = q.filter(or_(*(CentralProperty.custom[f.key].contains([v]) for v in vals)))
        elif args.get(f.key, "").strip():
            q = q.filter(col.ilike(f"%{args[f.key].strip()}%"))
    return q


def list_properties(actor, args):
    q = _visible_base(actor, args)
    term = args.get("q", "").strip()
    if term:
        like = f"%{term}%"
        q = q.filter(or_(CentralProperty.title.ilike(like), CentralProperty.city.ilike(like),
                         CentralProperty.address.ilike(like), CentralProperty.code.ilike(like)))
    q = apply_filters(q, actor, args)
    q = q.order_by(*_order_clauses(args, SORTS, CentralProperty.created_at, CentralProperty.id))
    page, per = page_args(args)
    total = q.count()
    rows = q.offset((page - 1) * per).limit(per).all()
    vis_keys = {f.key for f in visible_fields(actor)}
    media_by_prop = {}
    access_by_prop = {}
    inventories_by_prop = {}
    assigned_by_prop = {}
    active_agent_count = None
    if rows:
        from . import assignments as _asvc
        prop_ids = [p.id for p in rows]
        inventories_by_prop = _load_property_inventories(prop_ids, actor=actor)
        assigned_by_prop = _asvc.get_assigned_state(prop_ids, agent_id=actor.id)
        for m in PropertyMedia.query.filter(PropertyMedia.property_id.in_(prop_ids)).order_by(PropertyMedia.id).all():
            media_by_prop.setdefault(m.property_id, []).append(m)
        if actor.role == "owner":
            active_agent_count = UserAccount.query.filter_by(role="agent", status="active").count()
            for a in PropertyAccess.query.filter(PropertyAccess.property_id.in_(prop_ids)).all():
                access_by_prop.setdefault(a.property_id, []).append(a)
    return {"items": [serialize_property(p, actor, visible_keys=vis_keys,
                                         media_rows=media_by_prop.get(p.id, []),
                                         access_rows=access_by_prop.get(p.id, []) if actor.role == "owner" else None,
                                         active_agent_count=active_agent_count,
                                         inventory_rows=inventories_by_prop.get(p.id, []),
                                         assigned_state=assigned_by_prop.get(p.id)) for p in rows],
            "page": page, "per_page": per, "total": total}


_EXPORT_MAX_ROWS = 10000

_EXPORT_CORE_SPECS = [
    ("code", "ID", "كود العقار", "text"),
    ("title", "Title", "العنوان", "text"),
    ("property_type", "Type", "نوع العقار", "text"),
    ("transaction", "Transaction", "نوع العملية", "center"),
    ("price", "Price", "السعر", "num"),
    ("currency", "Currency", "العملة", "center"),
    ("price_per_meter", "Price / m²", "سعر المتر", "num"),
    ("down_payment", "Down payment", "المقدم", "num"),
    ("installments_years", "Installment (yrs)", "سنوات التقسيط", "num"),
    ("delivery_year", "Delivery", "الاستلام", "text"),
    ("area", "Area", "المساحة", "num"),
    ("area_unit", "Area unit", "وحدة المساحة", "center"),
    ("bedrooms", "Bedrooms", "الغرف", "num"),
    ("bathrooms", "Bathrooms", "الحمامات", "num"),
    ("floor", "Floor", "الدور", "text"),
    ("furnishing", "Furnishing", "الفرش", "center"),
    ("availability", "Availability", "الحالة", "center"),
    ("city", "City / area", "المحافظة / المدينة", "text"),
    ("address", "Address", "العنوان بالتفصيل", "text"),
    ("description", "Description", "الوصف", "text"),
    ("ad", "Property Ad", "الإعلان", "text"),
    ("contact_info", "Contact", "بيانات التواصل", "text"),
]

_EXPORT_TRANSLATIONS = {
    "transaction": {
        "sale": ("For sale", "بيع"),
        "rent": ("For rent", "إيجار"),
    },
    "area_unit": {
        "m2": ("m²", "م²"),
        "ft2": ("ft²", "قدم²"),
    },
    "furnishing": {
        "furnished": ("Furnished", "مفروش"),
        "semi_furnished": ("Semi-furnished", "نصف مفروش"),
        "unfurnished": ("Unfurnished", "بدون فرش"),
    },
    "availability": {
        "available": ("Available", "متاح"),
        "reserved": ("Reserved", "محجوز"),
        "sold": ("Sold", "مباع"),
        "rented": ("Rented", "مؤجر"),
        "unavailable": ("Unavailable", "غير متاح"),
    },
    "status": {
        "published": ("Published", "منشور"),
        "draft": ("Draft", "مسودة"),
        "unpublished": ("Unpublished", "غير منشور"),
    },
}


def _export_core_visible(key, actor, core_cfg):
    """Return True if core field `key` may be exported for `actor` (respects removed, owner-only, private, hidden, deleted)."""
    if key in REMOVED_CORE_FIELDS:
        return False
    if key in OWNER_ONLY and actor.role != "owner":
        return False
    if key == "contact_info" and not can_view_private(actor):
        return False
    ov = core_cfg.get(key) if isinstance(core_cfg.get(key), dict) else {}
    if ov.get("deleted") is True:
        return False
    base = _find_core_field_base(key)
    if base and base.get("locked"):
        return True
    if ov.get("active") is False:
        return False
    return True


def _export_choice_value(field_key, raw, is_ar):
    if raw in (None, ""):
        return ""
    mapping = _EXPORT_TRANSLATIONS.get(field_key, {})
    pair = mapping.get(str(raw))
    if pair:
        return pair[1] if is_ar else pair[0]
    return raw


def _export_custom_value(field_def, raw, is_ar):
    if raw is None or raw == "" or raw == []:
        return ""
    if field_def.data_type == "boolean":
        truthy = raw is True or str(raw).strip().lower() in ("true", "1", "yes", "نعم")
        if is_ar:
            return "نعم" if truthy else "لا"
        return "Yes" if truthy else "No"
    if isinstance(raw, list):
        sep = "، " if is_ar else ", "
        return sep.join(str(x).strip() for x in raw if str(x or "").strip())
    if field_def.data_type in ("image", "video"):
        s = str(raw).strip()
        if s.startswith("/api/"):
            return "مرفق" if is_ar else "Attached"
        return s
    if field_def.data_type in ("number", "currency"):
        try:
            return Decimal(str(raw))
        except InvalidOperation:
            return str(raw)
    return raw


def export_properties_xlsx(actor, args):
    """Export filtered visible HQ Inventory properties as a permission-enforced .xlsx workbook.

    Strictly omits:
    - rows outside `_visible_base(actor, args)` (drafts / unshared rows for agents),
    - REMOVED_CORE_FIELDS and hidden/deleted core fields in `core_fields_config`,
    - OWNER_ONLY core fields and owner management metadata for non-owners,
    - `private=True` custom fields (e.g., owner phone) unless `can_view_private(actor)`,
    - archived/inactive custom fields.
    """
    from .excel import build_xlsx_bytes

    is_owner = actor.role == "owner"
    if not is_owner and not can(actor, "property.view_published") and not can(actor, "property.add_hq"):
        raise ApiError(403, "forbidden", "You do not have permission to export the HQ Inventory.")

    lang = str(args.get("lang") or (actor.settings or {}).get("language") or "en").strip().lower()
    is_ar = lang.startswith("ar")
    include_private = can_view_private(actor)
    core_cfg = get_core_fields_config()

    q = _visible_base(actor, args)
    term = args.get("q", "").strip()
    if term:
        like = f"%{term}%"
        q = q.filter(or_(CentralProperty.title.ilike(like), CentralProperty.city.ilike(like),
                         CentralProperty.address.ilike(like), CentralProperty.code.ilike(like)))
    q = apply_filters(q, actor, args)
    q = q.order_by(*_order_clauses(args, SORTS, CentralProperty.created_at, CentralProperty.id))
    rows = q.limit(_EXPORT_MAX_ROWS).all()

    # Defense-in-depth: double-check private flag even though visible_fields already filters by can_view_private.
    custom_defs = [f for f in visible_fields(actor, CENTRAL) if include_private or not f.private]
    core_cols = [spec for spec in _EXPORT_CORE_SPECS if _export_core_visible(spec[0], actor, core_cfg)]

    headers = []
    text_cols = set()
    centered_cols = set()

    def _add_col(label, kind="text"):
        idx = len(headers)
        headers.append(label)
        if kind == "text":
            text_cols.add(idx)
        elif kind == "center":
            text_cols.add(idx)
            centered_cols.add(idx)

    for key, en_lbl, ar_lbl, kind in core_cols:
        ov = core_cfg.get(key) if isinstance(core_cfg.get(key), dict) else {}
        custom_lbl = str(ov.get("label") or "").strip()
        lbl = custom_lbl or (ar_lbl if is_ar else en_lbl)
        _add_col(lbl, kind)

    for f in custom_defs:
        kind = "num" if f.data_type in ("number", "currency") else ("center" if f.data_type in ("boolean", "date") else "text")
        _add_col(f.label or f.key, kind)

    show_ai_instructions = is_owner and _export_core_visible("ai_instructions", actor, core_cfg)
    if is_owner:
        if show_ai_instructions:
            ov = core_cfg.get("ai_instructions") if isinstance(core_cfg.get("ai_instructions"), dict) else {}
            lbl = str(ov.get("label") or "").strip() or ("تعليمات الذكاء الاصطناعي" if is_ar else "AI instructions")
            _add_col(lbl, "text")
        _add_col("حالة النشر" if is_ar else "Status", "center")
        _add_col("الظهور للوكلاء" if is_ar else "Visibility", "center")
        _add_col("رد الذكاء الاصطناعي" if is_ar else "AI enabled", "center")
        _add_col("روابط فيسبوك" if is_ar else "Facebook links", "text")
        _add_col("أضيف بواسطة" if is_ar else "Created by", "center")

    _add_col("آخر تحديث" if is_ar else "Updated", "center")

    access_counts = {}
    active_agent_count = 0
    if is_owner and rows:
        prop_ids = [p.id for p in rows]
        active_agent_count = UserAccount.query.filter_by(role="agent", status="active").count()
        for pid, cnt in (
            db.session.query(PropertyAccess.property_id, func.count(PropertyAccess.id))
            .filter(PropertyAccess.property_id.in_(prop_ids))
            .group_by(PropertyAccess.property_id)
            .all()
        ):
            access_counts[pid] = int(cnt or 0)

    sheet_rows = []
    for p in rows:
        row_vals = []
        for key, _, _, kind in core_cols:
            raw = getattr(p, key)
            if key in _EXPORT_TRANSLATIONS:
                row_vals.append(_export_choice_value(key, raw, is_ar))
            elif kind == "num":
                row_vals.append(raw if raw is not None else "")
            else:
                row_vals.append("" if raw is None else str(raw))

        custom_map = p.custom if isinstance(p.custom, dict) else {}
        for f in custom_defs:
            row_vals.append(_export_custom_value(f, custom_map.get(f.key), is_ar))

        if is_owner:
            if show_ai_instructions:
                row_vals.append(p.ai_instructions or "")
            row_vals.append(_export_choice_value("status", p.status, is_ar))
            if p.status == "published":
                ac = access_counts.get(p.id, 0)
                if active_agent_count == 0 or ac >= active_agent_count:
                    vis_str = "كل الوكلاء" if is_ar else "All agents"
                else:
                    vis_str = f"مقيد ({ac})" if is_ar else f"Restricted ({ac})"
            else:
                vis_str = "المالك فقط" if is_ar else "Owner only"
            row_vals.append(vis_str)
            row_vals.append(("نعم" if p.ai_enabled else "لا") if is_ar else ("Yes" if p.ai_enabled else "No"))
            urls = p.facebook_urls if isinstance(p.facebook_urls, list) else []
            row_vals.append("\n".join(str(u) for u in urls if u))
            row_vals.append(p.created_by_code or "")

        row_vals.append(p.updated_at.strftime("%Y-%m-%d %H:%M") if p.updated_at else "")
        sheet_rows.append(row_vals)

    services.audit("property.export", actor, "hq", CENTRAL, {
        "count": len(rows),
        "included_private": bool(include_private),
        "lang": "ar" if is_ar else "en",
    })
    db.session.commit()

    sheet_title = "مخزون المقر" if is_ar else "HQ Inventory"
    return build_xlsx_bytes(
        sheet_title,
        headers,
        sheet_rows,
        rtl=is_ar,
        text_cols=text_cols,
        centered_cols=centered_cols,
    )


def filter_options(actor):
    """Values that really exist in the data this account can see, so filter drop-downs are never stale. The city list
    also feeds the City suggestions when adding a property, in HQ and in every inventory."""
    base = _visible_base(actor)
    cities = {c for (c,) in base.with_entities(CentralProperty.city).distinct() if c}
    city_counts = {city: count for city, count in base.with_entities(
        CentralProperty.city, func.count(CentralProperty.id)
    ).filter(CentralProperty.city.isnot(None), CentralProperty.city != "")
     .group_by(CentralProperty.city).all()}
    district_counts = {}
    for city, address, count in base.with_entities(
        CentralProperty.city, CentralProperty.address, func.count(CentralProperty.id)
    ).filter(
        CentralProperty.city.isnot(None), CentralProperty.city != "",
        CentralProperty.address.isnot(None), CentralProperty.address != "",
    ).group_by(CentralProperty.city, CentralProperty.address).all():
        for district in {part.strip() for part in address.split(",") if part.strip()}:
            key = f"{city}::{district}"
            district_counts[key] = district_counts.get(key, 0) + count
    sources = {s for (s,) in base.with_entities(CentralProperty.source).distinct() if s}
    for (c,) in db.session.query(InventoryEntry.private_fields["City"].astext).filter(
            InventoryEntry.account_id == actor.id, InventoryEntry.status == "active"):
        if c:
            cities.add(c)
    assigned_agents = []
    if actor.role == "owner" or can(actor, "properties.assign"):
        assigned_agents = [
            {"code": u.account_code, "name": u.display_name}
            for u in UserAccount.query.filter(
                UserAccount.status == "active",
                UserAccount.role.in_(("agent", "owner")),
            ).order_by(UserAccount.display_name.asc(), UserAccount.id.asc()).all()
        ]
    return {"cities": sorted(cities, key=str.lower), "city_counts": city_counts,
            "district_counts": district_counts, "sources": sorted(sources, key=str.lower),
            "assigned_agents": assigned_agents,
            "availability": CORE["availability"][1], "property_types": sorted({t for (t,) in base.with_entities(CentralProperty.property_type).distinct() if t})}


# ---------------- custom fields (owner) ----------------
def _field_scope(actor, scope):
    """HQ Inventory fields belong to the owner; an inventory's fields belong to that inventory's account."""
    if scope == CENTRAL:
        if actor.role != "owner":
            raise ApiError(403, "forbidden", "Only the owner manages HQ Inventory fields.")
        return None
    inv = get_inventory(actor, scope)
    if actor.role != "owner":
        raise ApiError(403, "forbidden", "Only the owner manages inventory fields.")
    return inv


def manageable_field(actor, key):
    f = CustomFieldDefinition.query.filter_by(key=key).first()
    if not f:
        raise ApiError(404, "not_found", "Field not found.")
    _field_scope(actor, f.scope)
    return f


def list_field_defs(actor, scope, archived=False):
    if scope != CENTRAL:
        get_inventory(actor, scope)  # 404 for someone else's inventory
    q = CustomFieldDefinition.query.filter_by(scope=scope).order_by(CustomFieldDefinition.position, CustomFieldDefinition.id)
    if not (archived and (actor.role == "owner" or scope != CENTRAL)):
        q = q.filter_by(active=True)
    if scope == CENTRAL and not can_view_private(actor):
        q = q.filter(CustomFieldDefinition.private.is_(False))
    return q.all()


def create_field(actor, data):
    data = services._body(data)
    scope = data.get("scope", CENTRAL)
    if not isinstance(scope, str):
        services._fail({"scope": "Invalid scope."})
    _field_scope(actor, scope)
    errors = {}
    label = services.check_text(data, "label", 60, errors, required=True)
    dtype = data.get("data_type")
    if dtype not in FIELD_TYPES:
        errors["data_type"] = "Choose one of: " + ", ".join(FIELD_TYPES)
    options = data.get("options", [])
    is_choice_type = dtype in ("select", "multiselect")
    if is_choice_type and (not isinstance(options, list) or not options or any(not isinstance(o, str) or not o.strip() for o in options)):
        errors["options"] = "Provide at least one option."
    rules = _rules(data.get("validation", {}), errors)
    if label and CustomFieldDefinition.query.filter(func.lower(CustomFieldDefinition.label) == label.lower(),
                                                    CustomFieldDefinition.active.is_(True), CustomFieldDefinition.scope == scope).first():
        errors["label"] = "A field with this name already exists."
    if errors:
        services._fail(errors)
    last = db.session.query(func.max(CustomFieldDefinition.position)).filter(CustomFieldDefinition.scope == scope).scalar()
    f = CustomFieldDefinition(key=f"cf_{services.allocate_id('field'):04d}", label=label, data_type=dtype, scope=scope,
                              required=bool(data.get("required")), private=bool(data.get("private")) and scope == CENTRAL, position=int(data.get("position", (last or 0) + 1)),
                              options=[o.strip() for o in options] if is_choice_type else [], validation=rules)
    db.session.add(f)
    db.session.flush()
    services.audit("field.create", actor, "field", f.key, {"label": label, "type": dtype})
    db.session.commit()
    return f


def _rules(v, errors):
    if not isinstance(v, dict) or set(v) - {"min", "max", "max_length"}:
        errors["validation"] = "Allowed rules: min, max, max_length."
        return {}
    for k, val in v.items():
        if isinstance(val, bool) or not isinstance(val, (int, float)):
            errors["validation"] = f"{k} must be a number."
    return v


def update_field(actor, f, data):
    data = services._body(data)
    errors = {}
    will_be_active = data.get("active", f.active)
    if "active" in data and not isinstance(will_be_active, bool):
        errors["active"] = "Must be true or false."
        will_be_active = f.active
    if "label" in data:
        label = services.check_text(data, "label", 60, errors, required=True)
        if label:
            f.label = label
    if "data_type" in data and data["data_type"] != f.data_type:
        errors["data_type"] = "The type cannot change after creation; archive the field and add a new one."
    for k in ("required", "active"):
        if k in data:
            if not isinstance(data[k], bool):
                errors[k] = "Must be true or false."
            else:
                setattr(f, k, data[k])
    if "private" in data and f.scope == CENTRAL:
        f.private = bool(data["private"])  # only HQ fields can be private; managing them is already owner-only
    if "position" in data:
        f.position = int(data["position"]) if isinstance(data["position"], int) else f.position
    if "options" in data and f.data_type in ("select", "multiselect"):
        options = data["options"]
        if (not isinstance(options, list) or not options
                or any(not isinstance(option, str) or not option.strip() for option in options)):
            errors["options"] = "Provide at least one non-empty text option."
        else:
            f.options = [option.strip() for option in options]
    if "validation" in data:
        f.validation = _rules(data["validation"], errors)
    if will_be_active:
        clash = CustomFieldDefinition.query.filter(
            func.lower(CustomFieldDefinition.label) == f.label.lower(),
            CustomFieldDefinition.active.is_(True),
            CustomFieldDefinition.id != f.id,
            CustomFieldDefinition.scope == f.scope,
        ).first()
        if clash:
            errors["label"] = "A field with this name already exists."
    if errors:
        services._fail(errors)
    services.audit("field.update", actor, "field", f.key, {k: data[k] for k in data if k != "options"})
    db.session.commit()
    return f


def delete_field(actor, f):
    """Permanently delete a custom field definition and strip its stored values from properties or entries."""
    key, label, scope = f.key, f.label, f.scope
    if scope == CENTRAL:
        for p in CentralProperty.query.filter(CentralProperty.custom.has_key(key)).all():
            _unlink_field_media_url((p.custom or {}).get(key))
            updated = dict(p.custom or {})
            updated.pop(key, None)
            p.custom = updated
    else:
        inv = Inventory.query.filter_by(code=scope).first()
        if inv:
            for e in InventoryEntry.query.filter(
                InventoryEntry.inventory_id == inv.id, InventoryEntry.custom.has_key(key)
            ).all():
                _unlink_field_media_url((e.custom or {}).get(key))
                updated = dict(e.custom or {})
                updated.pop(key, None)
                e.custom = updated
    db.session.delete(f)
    services.audit("field.delete", actor, "field", key, {"label": label, "scope": scope})
    InventoryStatsService.invalidate()
    db.session.commit()


def serialize_field(f):
    return {"key": f.key, "label": f.label, "data_type": f.data_type, "required": f.required, "scope": f.scope,
            "position": f.position, "options": f.options, "validation": f.validation, "active": f.active, "private": f.private}


# ---------------- media ----------------
def media_dir():
    p = Path(current_app.config["MEDIA_DIR"]) / "properties"
    p.mkdir(parents=True, exist_ok=True)
    return p


def field_media_dir():
    p = Path(current_app.config["MEDIA_DIR"]) / "fields"
    p.mkdir(parents=True, exist_ok=True)
    return p


def sniff(head, claimed):
    if claimed in IMAGE_MAGIC and head.startswith(IMAGE_MAGIC[claimed][0]):
        return "image"
    if claimed == "image/webp" and head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image"
    if claimed == "video/mp4" and head[4:8] == b"ftyp":
        return "video"
    if claimed == "video/webm" and head.startswith(b"\x1a\x45\xdf\xa3"):
        return "video"
    return None


EXT = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp", "video/mp4": ".mp4", "video/webm": ".webm"}


FIELD_MEDIA_RE = re.compile(r"^/api/fields/media/([0-9a-f]{32}\.(?:jpg|png|webp|mp4|webm))(?:\?.*)?$")


def _unlink_field_media_url(url):
    if not isinstance(url, str):
        return
    m = FIELD_MEDIA_RE.match(url.strip())
    if not m:
        return
    try:
        (field_media_dir() / m.group(1)).unlink(missing_ok=True)
    except OSError:
        current_app.logger.warning("Could not remove field media file %s", m.group(1))


def remove_field_media(actor, stored_name):
    if not re.fullmatch(r"[0-9a-f]{32}\.(jpg|png|webp|mp4|webm)", str(stored_name or "")):
        raise ApiError(404, "not_found", "File not found.")
    path = field_media_dir() / stored_name
    try:
        path.unlink(missing_ok=True)
    except OSError:
        current_app.logger.warning("Could not remove field media file %s", stored_name)
    services.audit("field.media_remove", actor, "field_media", stored_name, {})
    db.session.commit()


def add_field_media(actor, file):
    if file is None or not file.filename:
        raise ApiError(400, "no_file", "Choose a file to upload.")
    mime = (file.mimetype or "").lower()
    if mime not in EXT:
        raise ApiError(415, "unsupported_type", "Upload a JPEG, PNG, WebP image or an MP4/WebM video.")
    data = file.read(MEDIA_LIMITS["video"] + 1)
    kind = sniff(data[:16], mime)
    if not kind:
        raise ApiError(415, "content_mismatch", "The file content does not match its type.")
    if len(data) > MEDIA_LIMITS[kind]:
        raise ApiError(413, "too_large", f"{kind.title()} files can be at most {MEDIA_LIMITS[kind] // 1048576} MB.")
    stored = uuid.uuid4().hex + EXT[mime]
    (field_media_dir() / stored).write_bytes(data)
    filename = re.sub(r"[^\w.\- ]", "_", file.filename)[:120]
    services.audit("field.media_add", actor, "field_media", stored, {"kind": kind, "filename": filename})
    db.session.commit()
    return {
        "kind": kind,
        "filename": filename,
        "stored_name": stored,
        "url": f"/api/fields/media/{stored}",
        "mime": mime,
        "size": len(data),
    }


def add_media(actor, p, file):
    if actor.role != "owner" and (p.created_by_code != actor.account_code or not can(actor, "property.add_hq")):
        raise ApiError(403, "forbidden", "You can add media only to a property you created.")
    if file is None or not file.filename:
        raise ApiError(400, "no_file", "Choose a file to upload.")
    mime = (file.mimetype or "").lower()
    if mime not in EXT:
        raise ApiError(415, "unsupported_type", "Upload a JPEG, PNG, WebP image or an MP4/WebM video.")
    data = file.read(MEDIA_LIMITS["video"] + 1)
    kind = sniff(data[:16], mime)
    if not kind:
        raise ApiError(415, "content_mismatch", "The file content does not match its type.")
    if len(data) > MEDIA_LIMITS[kind]:
        raise ApiError(413, "too_large", f"{kind.title()} files can be at most {MEDIA_LIMITS[kind] // 1048576} MB.")
    stored = uuid.uuid4().hex + EXT[mime]  # random name: never guessable, never user controlled
    (media_dir() / stored).write_bytes(data)
    m = PropertyMedia(property_id=p.id, kind=kind, filename=re.sub(r"[^\w.\- ]", "_", file.filename)[:120],
                      stored_name=stored, mime=mime, size=len(data))
    db.session.add(m)
    db.session.flush()
    _sync_linked_entries(p)
    services.audit("property.media_add", actor, "property", p.code, {"media_id": m.id, "kind": kind})
    if p.status == "published":
        emit(_recipients(p, exclude=actor), "property.updated", f"New {kind} added to {p.title}", f"#workspace/{p.code}", p.code, actor)
    db.session.commit()
    return m


def remove_media(actor, m, p):
    if actor.role != "owner" and (p.created_by_code != actor.account_code or not can(actor, "property.add_hq")):
        raise ApiError(403, "forbidden", "You can remove media only from a property you created.")
    try:
        (media_dir() / m.stored_name).unlink(missing_ok=True)
    except OSError:
        current_app.logger.warning("Could not remove media file %s", m.stored_name)
    _sync_linked_entries(p)
    services.audit("property.media_remove", actor, "property", p.code, {"media_id": m.id})
    db.session.delete(m)
    db.session.commit()


# ---------------- inventories ----------------
def accessible_inventories_query(actor, *, active_only: bool = False):
    """Canonical RBAC query for sub-inventories visible to `actor`."""
    q = Inventory.query.filter(Inventory.deleted_at.is_(None))
    if active_only:
        q = q.filter(Inventory.status == "active")
    if actor is None:
        return q.filter(false())
    if actor.role == "owner":
        return q
    allowed_account_ids = [actor.id]
    if can(actor, "inventory.manage_entries"):
        owner = UserAccount.query.filter_by(role="owner").first()
        if owner:
            allowed_account_ids.append(owner.id)
    return q.filter(Inventory.account_id.in_(allowed_account_ids))


def can_access_inventory(actor, inv: Inventory | None) -> bool:
    if actor is None or inv is None or inv.deleted_at is not None:
        return False
    if actor.role == "owner" or inv.account_id == actor.id:
        return True
    if can(actor, "inventory.manage_entries"):
        owner = UserAccount.query.filter_by(role="owner").first()
        return bool(owner and inv.account_id == owner.id)
    return False


def get_inventory(actor, code):
    inv = Inventory.query.filter(Inventory.code == code, Inventory.deleted_at.is_(None)).first()
    if not can_access_inventory(actor, inv):
        raise ApiError(404, "not_found", "Inventory not found.")
    return inv


def serialize_inventory(inv, *, entry_count=None, account_code=None):
    count = (entry_count if entry_count is not None
             else InventoryEntry.query.filter_by(inventory_id=inv.id, status="active").count())
    code = account_code if account_code is not None else _code(inv.account_id)
    return {"code": inv.code, "name": inv.name, "status": inv.status, "account": code,
            "version": int(getattr(inv, "version", 1) or 1), "updated_by": getattr(inv, "updated_by", None),
            "entries": count, "color": inv.color or DEFAULT_INV_COLOR, "created_at": services.iso(inv.created_at)}


def serialize_inventories(inventories):
    rows = list(inventories)
    if not rows:
        return []
    inv_ids = [inv.id for inv in rows]
    counts = dict(
        db.session.query(InventoryEntry.inventory_id, func.count(InventoryEntry.id))
        .filter(InventoryEntry.inventory_id.in_(inv_ids), InventoryEntry.status == "active")
        .group_by(InventoryEntry.inventory_id)
        .all()
    )
    acc_ids = {inv.account_id for inv in rows}
    codes = {u.id: u.account_code for u in UserAccount.query.filter(UserAccount.id.in_(acc_ids)).all()}
    return [serialize_inventory(inv, entry_count=counts.get(inv.id, 0), account_code=codes.get(inv.account_id))
            for inv in rows]


def _inventory_color(data, errors):
    c = data.get("color")
    if c is None or (isinstance(c, str) and not c.strip()):
        return None
    if not isinstance(c, str) or not HEX_COLOR.fullmatch(c.strip()):
        errors["color"] = "Choose a colour."
        return None
    return c.strip().lower()


def create_inventory(actor, data):
    data = services._body(data)
    if actor.role != "owner":
        raise ApiError(403, "forbidden", "Only the owner can create inventories.")
    errors = {}
    name = services.check_text(data, "name", 80, errors, required=True)
    color = _inventory_color(data, errors)
    if errors:
        services._fail(errors)
    inv = Inventory(code=new_inventory_code(), name=name, account_id=actor.id,
                    color=color or DEFAULT_INV_COLOR)
    db.session.add(inv)
    db.session.flush()
    services.audit("inventory.create", actor, "inventory", inv.code, {"name": name})
    db.session.commit()
    return inv


def update_inventory(actor, inv, data):
    data = services._body(data)
    if actor.role != "owner":
        raise ApiError(403, "forbidden", "Only the owner can change inventories.")
    errors = {}
    if "name" in data:
        inv.name = services.check_text(data, "name", 80, errors, required=True) or inv.name
    inv.status = "active"
    color = _inventory_color(data, errors)
    if color:
        inv.color = color
    if errors:
        services._fail(errors)
    services.audit("inventory.update", actor, "inventory", inv.code, {k: data[k] for k in ("name", "color") if k in data})
    db.session.commit()
    return inv


def delete_inventory(actor, inv):
    """Delete an inventory and its own entry wrappers without disturbing central HQ properties."""
    if actor.role != "owner":
        raise ApiError(403, "forbidden", "Only the owner can delete inventories.")
    entries = InventoryEntry.query.filter_by(inventory_id=inv.id).all()
    entry_codes = [e.code for e in entries]
    for e in entries:
        for mapping in (e.custom or {}, e.private_fields or {}):
            if isinstance(mapping, dict):
                for val in mapping.values():
                    _unlink_field_media_url(val)
    if entry_codes:
        PropertyIdReservation.query.filter(PropertyIdReservation.code.in_(entry_codes)).update(
            {"status": "deleted", "deleted_at": utcnow()}, synchronize_session=False
        )
        InventoryEntry.query.filter_by(inventory_id=inv.id).delete(synchronize_session=False)
    CustomFieldDefinition.query.filter_by(scope=inv.code).delete(synchronize_session=False)
    inv_code, inv_name = inv.code, inv.name
    inv.status = "archived"
    inv.deleted_at = utcnow()
    versioning.bump_and_log("inventory", inv, actor, {"_action": "soft_delete", "name": inv_name}, entity_id=inv_code)
    services.audit("inventory.delete", actor, "inventory", inv_code, {"name": inv_name, "entries_removed": len(entry_codes)})
    InventoryStatsService.invalidate()
    db.session.commit()


def link_entry(actor, inv, central_code):
    inv = get_inventory(actor, inv.code)
    if not can(actor, "inventory.manage_entries"):
        raise ApiError(403, "forbidden", "You do not have permission to add properties to inventories.")
    p = get_visible_property(actor, central_code)
    if InventoryEntry.query.filter_by(inventory_id=inv.id, central_property_id=p.id, status="active").first():
        raise ApiError(409, "already_linked", "This property is already in the inventory.")
    removed = InventoryEntry.query.filter_by(inventory_id=inv.id, central_property_id=p.id, status="removed").first()
    if removed:
        removed.status = "active"
        removed.updated_at = utcnow()
        e = removed
    else:
        e = InventoryEntry(code=new_entry_code(actor, inv, p), inventory_id=inv.id, account_id=inv.account_id, central_property_id=p.id)
        db.session.add(e)
    try:
        db.session.flush()
        services.audit("inventory.link", actor, "entry", e.code, {"central": p.code, "inventory": inv.code})
        db.session.commit()
    except IntegrityError as exc:
        db.session.rollback()
        if getattr(getattr(exc.orig, "diag", None), "constraint_name", None) == "uq_entry_link_active":
            raise ApiError(409, "already_linked", "This property is already in the inventory.") from exc
        raise
    return e


def create_standalone(actor, inv, data):
    raise ApiError(403, "forbidden", "Properties can only be added to inventories from the HQ Inventory.")


def _private(v, errors):
    if not isinstance(v, dict) or len(v) > 50:
        errors["private_fields"] = "Provide up to 50 fields."
        return {}
    out = {}
    for k, val in v.items():
        if not isinstance(k, str) or not 1 <= len(k.strip()) <= 60 or isinstance(val, (dict, list)) or (isinstance(val, str) and len(val) > 500):
            errors["private_fields"] = "Names up to 60 characters and plain values up to 500 characters."
            return {}
        out[k.strip()] = val
    return out


def _entry_custom(inv, values, errors, current=None):
    """Typed values for the inventory's own fields: same types and validation as HQ Inventory fields."""
    if not isinstance(values, dict):
        errors["custom"] = "Custom fields must be an object."
        return current or {}
    merged = dict(current or {})
    for k, v in clean_custom(values, active_fields(inv.code), errors).items():
        old_v = merged.get(k)
        if old_v and old_v != v:
            _unlink_field_media_url(old_v)
        if v is None:
            merged.pop(k, None)
        else:
            merged[k] = v
    return merged


def get_entry(actor, code):
    e = InventoryEntry.query.filter_by(code=code).first()
    if not e or e.status == "removed":
        raise ApiError(404, "not_found", "Entry not found.")
    inv = db.session.get(Inventory, e.inventory_id)
    if not inv:
        raise ApiError(404, "not_found", "Entry not found.")
    get_inventory(actor, inv.code)
    return e


def update_entry(actor, e, data):
    raise ApiError(403, "forbidden", "Inventory entries cannot be edited.")


def remove_entry(actor, e):
    if actor.role != "owner" and not can(actor, "inventory.manage_entries"):
        raise ApiError(403, "forbidden", "You do not have permission to delete properties from inventories.")
    e.status = "removed"  # the entry code stays reserved
    services.audit("inventory.entry_remove", actor, "entry", e.code, {})
    db.session.commit()


def serialize_entry(e, cp, visible, viewer, *, inv_code=None, inv_field_keys=None, hq_vis_keys=None,
                    priv_keys=None, media_rows=None, access_rows=None, account_codes=None, assigned_state=None):
    linked = e.central_property_id is not None
    if inv_code is None:
        inv_code = db.session.get(Inventory, e.inventory_id).code
    if inv_field_keys is None:
        inv_field_keys = {f.key for f in active_fields(inv_code)}
    if priv_keys is None:
        priv_keys = private_keys()
    central_ser = (
        serialize_property(cp, viewer, detail=True, visible_keys=hq_vis_keys, priv_keys=priv_keys,
                           media_rows=media_rows, access_rows=access_rows, account_codes=account_codes,
                           assigned_state=assigned_state)
        if linked and cp and visible else None
    )
    can_see_entry_private = (
        viewer.role == "owner"
        or e.account_id == viewer.id
        or can_view_private(viewer)
    )
    return {"code": e.code, "kind": "linked" if linked else "own", "inventory": inv_code,
            "central_code": cp.code if linked and cp else None,
            "central": central_ser,
            "assigned_state": (central_ser.get("assigned_state") if central_ser else {"assigned": False, "assigned_to_me": False, "agents": []}),
            "access_lost": bool(linked and not visible),
            "title": e.title if (can_see_entry_private or not linked) else None,
            "private_fields": (e.private_fields or {}) if can_see_entry_private else {},
            "notes": (e.notes or "") if can_see_entry_private else "",
            "overrides": e.overrides if can_view_private(viewer) else {k: v for k, v in (e.overrides or {}).items() if k not in priv_keys},
            "custom": {k: v for k, v in (e.custom or {}).items() if k in inv_field_keys},
            "created_at": services.iso(e.created_at), "updated_at": services.iso(e.updated_at)}


def entry_visibility(actor):
    """SQL expression for 'the linked central property may be shown to this actor'."""
    if actor.role == "owner":
        return CentralProperty.status != "deleted", None
    shared = and_(CentralProperty.status == "published", PropertyAccess.id.isnot(None)) if can(actor, "property.view_published") else false()
    mine = and_(CentralProperty.status != "deleted", CentralProperty.created_by_code == actor.account_code) if can(actor, "property.add_hq") else false()
    return or_(shared, mine), PropertyAccess


def _reconcile_inventory_entry_codes(inv):
    owner_code = _inv_account_code(inv)
    if not owner_code:
        return
    entries = (db.session.query(InventoryEntry, CentralProperty)
               .outerjoin(CentralProperty, CentralProperty.id == InventoryEntry.central_property_id)
               .filter(InventoryEntry.inventory_id == inv.id)
               .all())
    dirty = False
    for e, cp in entries:
        if cp is not None and cp.code and "-" in cp.code:
            prop_seq = cp.code.rsplit("-", 1)[-1]
        elif e.code and "-" in e.code:
            prop_seq = e.code.rsplit("-", 1)[-1]
        else:
            continue
        desired = f"{owner_code}-{inv.code}-{prop_seq}"
        if e.code != desired and not InventoryEntry.query.filter_by(code=desired).first():
            e.code = desired
            _reserve(desired, "entry")
            dirty = True
    if dirty:
        db.session.commit()


def list_entries(actor, inv, args):
    _reconcile_inventory_entry_codes(inv)
    visible, _ = entry_visibility(actor)
    can_see_inv_private = actor.role == "owner" or inv.account_id == actor.id or can_view_private(actor)
    q = (db.session.query(InventoryEntry, CentralProperty, visible.label("vis"))
         .outerjoin(CentralProperty, CentralProperty.id == InventoryEntry.central_property_id)
         .outerjoin(PropertyAccess, and_(PropertyAccess.property_id == CentralProperty.id, PropertyAccess.account_id == actor.id))
         .filter(InventoryEntry.inventory_id == inv.id, InventoryEntry.status == "active"))
    title = case((visible, CentralProperty.title), else_=InventoryEntry.title)
    term = args.get("q", "").strip()
    if term:
        like = f"%{term}%"
        q = q.filter(or_(title.ilike(like), InventoryEntry.code.ilike(like),
                         and_(visible, or_(CentralProperty.city.ilike(like), CentralProperty.code.ilike(like)))))
    if args.get("title", "").strip():
        q = q.filter(title.ilike(f"%{args['title'].strip()}%"))
    cities = _multi_arg(args, "city")
    if cities:
        q = q.filter(or_(*(
            (
                or_(and_(visible, CentralProperty.city.ilike(c)), InventoryEntry.private_fields["City"].astext.ilike(c))
                if can_see_inv_private
                else and_(visible, CentralProperty.city.ilike(c))
            )
            for c in cities
        )))
    districts = _multi_arg(args, "district")
    if districts:
        dist_clauses = []
        for selection in districts:
            if "::" in selection:
                governorate, district = selection.split("::", 1)
                central_location = and_(visible, CentralProperty.city.ilike(governorate),
                                        _address_segment(CentralProperty.address, district))
                private_location = (
                    and_(InventoryEntry.private_fields["City"].astext.ilike(governorate),
                         _address_segment(InventoryEntry.private_fields["Address"].astext, district))
                    if can_see_inv_private else false()
                )
            else:
                central_location = and_(visible, _address_segment(CentralProperty.address, selection))
                private_location = (
                    _address_segment(InventoryEntry.private_fields["Address"].astext, selection)
                    if can_see_inv_private else false()
                )
            dist_clauses.append(or_(central_location, private_location))
        if dist_clauses:
            q = q.filter(or_(*dist_clauses))
    override_price = cast(func.nullif(InventoryEntry.overrides["price"].astext, ""), Numeric(14, 2))
    own_price_text = InventoryEntry.private_fields["Price"].astext
    own_price = (
        case(
            (own_price_text.op("~")(r"^\s*[0-9]+(\.[0-9]+)?\s*$"),
             cast(func.nullif(own_price_text, ""), Numeric(14, 2))),
            else_=None,
        )
        if can_see_inv_private else None
    )
    price = (
        func.coalesce(override_price, own_price, case((visible, CentralProperty.price), else_=None))
        if own_price is not None
        else func.coalesce(override_price, case((visible, CentralProperty.price), else_=None))
    )
    override_availability = InventoryEntry.overrides["availability"].astext
    availability = func.coalesce(override_availability, case((visible, CentralProperty.availability), else_=None))
    availabilities = _multi_arg(args, "availability")
    if availabilities:
        q = q.filter(or_(*(availability.ilike(a) for a in availabilities)))
    ptypes = _multi_arg(args, "property_type")
    if ptypes:
        pt_clauses = []
        for pt in ptypes:
            pt_variants = get_ptype_synonyms(pt) or [pt]
            pt_clauses.extend(CentralProperty.property_type.ilike(f"%{v}%") for v in pt_variants)
        if pt_clauses:
            q = q.filter(and_(visible, or_(*pt_clauses)))
    sources = _multi_arg(args, "source")
    if sources:
        q = q.filter(and_(visible, or_(*(CentralProperty.source.ilike(s) for s in sources))))
    lo, hi = _num(args, "min_price"), _num(args, "max_price")
    if lo is not None:
        q = q.filter(price >= lo)
    if hi is not None:
        q = q.filter(price <= hi)
    from datetime import timedelta
    d1, d2 = _date(args, "date_from"), _date(args, "date_to")
    if d1:
        q = q.filter(InventoryEntry.created_at >= d1)
    if d2:
        q = q.filter(InventoryEntry.created_at < d2 + timedelta(days=1))
    q = _apply_assigned_filters(q, actor, args, case((visible, CentralProperty.id), else_=None))
    city_col = (
        func.coalesce(case((visible, CentralProperty.city), else_=None), InventoryEntry.private_fields["City"].astext)
        if can_see_inv_private
        else case((visible, CentralProperty.city), else_=None)
    )
    sorts = {"created_at": InventoryEntry.created_at, "updated_at": InventoryEntry.updated_at, "code": InventoryEntry.code,
             "title": title, "city": city_col, "price": price}
    q = q.order_by(*_order_clauses(args, sorts, InventoryEntry.created_at, InventoryEntry.id))
    page, per = page_args(args)
    total = q.count()
    rows = q.offset((page - 1) * per).limit(per).all()
    if not rows:
        return {"items": [], "page": page, "per_page": per, "total": total}
    inv_field_keys = {f.key for f in active_fields(inv.code)}
    hq_vis_keys = {f.key for f in visible_fields(actor)}
    priv_keys = private_keys()
    cp_ids = list({cp.id for _, cp, v in rows if cp and v})
    media_by_prop = {}
    access_by_prop = {}
    account_codes = {}
    assigned_by_prop = {}
    if cp_ids:
        from . import assignments as _asvc
        assigned_by_prop = _asvc.get_assigned_state(cp_ids, agent_id=actor.id)
        for m in PropertyMedia.query.filter(PropertyMedia.property_id.in_(cp_ids)).order_by(PropertyMedia.id).all():
            media_by_prop.setdefault(m.property_id, []).append(m)
        for a in PropertyAccess.query.filter(PropertyAccess.property_id.in_(cp_ids)).all():
            access_by_prop.setdefault(a.property_id, []).append(a)
        acc_ids = {a.account_id for acc_list in access_by_prop.values() for a in acc_list}
        if acc_ids:
            account_codes = {u.id: u.account_code for u in UserAccount.query.filter(UserAccount.id.in_(acc_ids)).all()}
    return {
        "items": [
            serialize_entry(
                e, cp, bool(v), actor,
                inv_code=inv.code,
                inv_field_keys=inv_field_keys,
                hq_vis_keys=hq_vis_keys,
                priv_keys=priv_keys,
                media_rows=media_by_prop.get(cp.id, []) if cp else None,
                access_rows=access_by_prop.get(cp.id, []) if cp else None,
                account_codes=account_codes,
                assigned_state=assigned_by_prop.get(cp.id) if cp else None,
            )
            for e, cp, v in rows
        ],
        "page": page, "per_page": per, "total": total,
    }


# ---------------- change history (what was edited, by whom, previous and new value) ----------------
def _labels():
    return {f.key: f.label for f in CustomFieldDefinition.query.filter_by(scope=CENTRAL)}


def _hidden_from(actor):
    hidden = set() if actor.role == "owner" else set(AGENT_BLOCKED)
    if not can_view_private(actor):
        hidden |= private_keys()
    return hidden


def _view_change(c, actor, labels, hidden, names):
    rows = [{"field": k, "label": labels.get(k) or k.replace("_", " ").capitalize(), "from": v.get("from"), "to": v.get("to")}
            for k, v in (c.changes or {}).items() if k not in hidden]
    if not rows:
        return None
    if c.actor_code not in names:
        u = UserAccount.query.filter_by(account_code=c.actor_code).first()
        names[c.actor_code] = u.display_name if u else c.actor_code
    return {"id": c.id, "created_at": services.iso(c.created_at), "actor_code": c.actor_code, "actor_name": names[c.actor_code], "changes": rows}


def property_changes(actor, p, limit=50):
    labels, hidden, names = _labels(), _hidden_from(actor), {}
    rows = PropertyChange.query.filter_by(property_code=p.code).order_by(PropertyChange.id.desc()).limit(200)
    out = [v for v in (_view_change(c, actor, labels, hidden, names) for c in rows) if v]
    return out[:limit]


def last_change(actor, p):
    """The newest edit of this property that this actor may see, or None."""
    items = property_changes(actor, p, limit=1)
    return {k: items[0][k] for k in ("actor_code", "actor_name", "created_at")} if items else None


def last_changes_by_code(actor, codes):
    """Batch version of last_change for a list of property codes."""
    codes = list(codes or [])
    if not codes:
        return {}
    labels, hidden, names = _labels(), _hidden_from(actor), {}
    changes = (PropertyChange.query.filter(PropertyChange.property_code.in_(codes))
               .order_by(PropertyChange.id.desc()).all())
    result = {}
    for c in changes:
        if c.property_code in result:
            continue
        viewed = _view_change(c, actor, labels, hidden, names)
        if viewed:
            result[c.property_code] = {k: viewed[k] for k in ("actor_code", "actor_name", "created_at")}
            if len(result) == len(codes):
                break
    return result


# ---------------- AI Property Post Parser (Gemini) ----------------
DEFAULT_AI_PARSE_MODEL = "gemini-3.5-flash-lite"
FALLBACK_AI_PARSE_MODELS = [
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-flash-lite-latest",
    "gemini-2.5-flash-lite",
    "gemini-3.5-flash",
    "gemini-3.8-flash",
    "gemini-flash-latest",
    "gemini-2.0-flash",
    "gemini-2.5-flash",
    "gemini-1.5-flash",
    "gemini-pro-latest",
]

CORE_FIELD_LABELS = {
    "title": "Title",
    "property_type": "Property Type",
    "transaction": "Transaction (sale / rent)",
    "price": "Price",
    "currency": "Currency",
    "area": "Area",
    "area_unit": "Area Unit",
    "floor": "Floor",
    "furnishing": "Furnishing",
    "availability": "Availability",
    "city": "Governorate (City)",
    "address": "District / Detailed Address",
    "contact_info": "Contact Details",
    "description": "Description",
    "ad": "Property Ad",
}

SYSTEM_PARSE_PROPERTY_POST = """You are an expert Egyptian real-estate property post parser for CoreCRM.
Your task is to read a raw property post or listing text (in Arabic, English, or mixed) and convert it into structured JSON for the application.

Rules:
1. Make smart, practical real-estate assumptions when context implies a value, and list every assumption you make in "assumptions":
   - Location / Governorate ("city"): Always infer the official English Egyptian Governorate name from any city, district, neighborhood, or landmark mentioned in the post!
     Allowed Governorate ("city") values:
     "Alexandria", "Assiut", "Aswan", "Behera", "Beni Suef", "Cairo", "Dakahlia", "Damietta", "Fayoum", "Gharbia", "Giza", "Ismailia", "Kafr El-Shikh", "Kalyoubia", "Luxor", "Matrouh", "Menia", "Menoufia", "New Valley", "North Sinai", "Port Said", "Qena", "Red Sea", "Sharkia", "South Sinai", "Suez", "Suhag".
     Examples of smart location assumptions:
     * المنصورة / المنصوره / طلخا / ميت غمر / جمصة / بلقاس / السنبلاوين / دكرنس / شربين -> city = "Dakahlia", address = "المنصورة" (plus any street/neighborhood details).
     * التجمع / التجمع الخامس / القاهرة الجديدة / مدينة نصر / مصر الجديدة / المعادي / الشروق / مدينتي / الرحاب / العاصمة الإدارية / المقطم / حلوان / شبرا -> city = "Cairo".
     * الشيخ زايد / 6 أكتوبر / أكتوبر / حدائق الأهرام / حدائق أكتوبر / المهندسين / الدقي / الهرم / فيصل / العجوزة -> city = "Giza".
     * سموحة / ميامي / سيدي بشر / المنتزه / العجمي / برج العرب / رشدي / جليم / ستانلي -> city = "Alexandria".
     * طنطا / المحلة الكبرى / كفر الزيات / زفتى -> city = "Gharbia".
     * الزقازيق / العاشر من رمضان / بلبيس / منيا القمح -> city = "Sharkia".
     * بنها / العبور / شبرا الخيمة / قليوب -> city = "Kalyoubia".
     * شبين الكوم / السادات / منوف -> city = "Menoufia".
     * دمنهور / كفر الدوار -> city = "Behera".
     * دمياط / دمياط الجديدة / رأس البر -> city = "Damietta".
     * الساحل الشمالي / العلمين / مرسى مطروح / سيدي عبد الرحمن / رأس الحكمة -> city = "Matrouh".
     * الغردقة / الجونة / سهل حشيش / مرسى علم -> city = "Red Sea".
     * شرم الشيخ / دهب / رأس سدر -> city = "South Sinai".
     * العين السخنة / السخنة -> city = "Suez".
   - Price: Convert shorthand or formatted prices into full numbers (e.g., "5,460,000" -> 5460000, "3.5M" or "3.5 مليون" -> 3500000). If both cash price ("كاش") and installment price ("تقسيط") are listed, use the cash price as the primary "price" and include all cash, installment, and price-per-meter ("سعر المتر") details in "extracted_details.payment_plans" and in "description".
   - Floor: Convert Arabic ordinal floors if stated (e.g., "الدور السابع" -> "7", "الدور الأول" -> "1", "الأرضي" -> "Ground").
   - Transaction: Infer "sale" when cash/installment/ownership prices are given, or "rent" when monthly/annual rent is given.
2. NEVER drop or omit any bullet points, building specs, finishing details, amenities, or payment plans from the post!
   - Put all building/property features (such as "واجهة متشطبة", "مدخل متشطب", "سلم رخام", "2 أسانسير", finishing specs, views, utilities, delivery status) into "extracted_details.features" AND include them in full inside "property.description".
   - Put all payment plans, cash/installment options, down payments, and price-per-meter details into "extracted_details.payment_plans" AND include them in full inside "property.description".
   - If multiple units/apartments are mentioned, list each unit in "extracted_details.units" and use the first unit's specs for the main fields while keeping all units in "property.description".
3. Allowed enum values:
   - transaction: "sale" or "rent" (default "sale")
   - currency: 3-letter ISO code such as "EGP", "USD", "EUR", "SAR", "AED" (default "EGP")
   - area_unit: "m2" or "ft2" (default "m2")
   - furnishing: "furnished", "semi_furnished", "unfurnished", or "" if not stated
   - availability: "available", "reserved", "sold", "rented", "unavailable" (default "available")
4. Populate "custom" using the exact custom field "key" values provided in "custom_fields_schema" whenever a post detail matches a custom field (for "multiselect" custom fields, return an array of matching strings from "options").
5. In "missing_fields", list every field (from core fields or custom_fields_schema) that was NOT available in the post text, with {"field": key, "label": label, "reason": short explanation}.
6. In "unparsed_notes", list any extra notes that could not map to a single scalar column and explain where they were placed (e.g. in description / payment_plans / features).
7. In "summary", write a clear, comprehensive end summarization (in the same language as the post) reviewing the parsed property, the extracted features and payment plans, the assumptions made, and the unavailable fields before the user creates the property.

Return ONE JSON object with keys:
- "property": {
    "title": string,
    "property_type": string,
    "transaction": "sale" | "rent",
    "price": number | null,
    "currency": string,
    "area": number | null,
    "area_unit": "m2" | "ft2",
    "floor": string,
    "furnishing": "" | "furnished" | "semi_furnished" | "unfurnished",
    "availability": "available" | "reserved" | "sold" | "rented" | "unavailable",
    "city": string,
    "address": string,
    "contact_info": string,
    "description": string,
    "custom": object
  }
- "extracted_details": {
    "features": array of strings,
    "payment_plans": array of strings,
    "units": array of strings
  }
- "assumptions": array of strings
- "missing_fields": array of {"field": string, "label": string, "reason": string}
- "unparsed_notes": array of strings
- "summary": string
"""
DEFAULT_AI_PROPERTY_PARSE_PROMPT = SYSTEM_PARSE_PROPERTY_POST.strip()


def get_ai_property_parse_prompt():
    custom = services.get_setting("ai_property_parse_prompt", "")
    return str(custom).strip() if custom and str(custom).strip() else DEFAULT_AI_PROPERTY_PARSE_PROMPT


def set_ai_property_parse_prompt(actor, content):
    text_val = str(content or "").strip()
    if not text_val:
        text_val = DEFAULT_AI_PROPERTY_PARSE_PROMPT
    services.set_setting("ai_property_parse_prompt", text_val)
    services.audit("dev.ai_property_parse_prompt", actor, "setting", "ai_property_parse_prompt", {"custom": text_val != DEFAULT_AI_PROPERTY_PARSE_PROMPT})
    db.session.commit()
    return text_val


def _norm_ar(s):
    s = str(s or "").strip().lower()
    s = re.sub(r"[\u064b-\u065f\u0640]", "", s)
    s = s.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا").replace("ة", "ه").replace("ى", "ي")
    return s


EGYPT_CITY_TO_GOVERNORATE = [
    # Dakahlia
    (["المنصورة", "المنصوره", "mansoura", "el mansoura", "طلخا", "talkha", "ميت غمر", "mit ghamr", "جمصة", "جمصه", "gamasa", "بلقاس", "السنبلاوين", "شربين", "دكرنس", "أجا", "منية النصر", "الدقهلية", "الدقهليه"], "Dakahlia", "المنصورة"),
    # Cairo
    (["التجمع الخامس", "التجمع الاول", "التجمع الثالث", "التجمع", "fifth settlement", "new cairo", "القاهرة الجديدة", "القاهره الجديده", "مدينة نصر", "مدينه نصر", "nasr city", "مصر الجديدة", "مصر الجديده", "heliopolis", "المعادي", "المعادى", "maadi", "الشروق", "el shorouk", "مدينتي", "مدينتى", "madinaty", "الرحاب", "rehab", "العاصمة الادارية", "العاصمه الاداريه", "new capital", "المقطم", "mokattam", "حلوان", "helwan", "عين شمس", "الزمالك", "zamalek", "جاردن سيتي", "وسط البلد", "شبرا", "المرج", "بدر", "مدينة بدر", "القاهرة", "القاهره"], "Cairo", ""),
    # Giza
    (["الشيخ زايد", "زايد", "sheikh zayed", "6 اكتوبر", "6 أكتوبر", "السادس من اكتوبر", "october", "حدائق الاهرام", "حدائق الأهرام", "حدائق اكتوبر", "حدائق أكتوبر", "المهندسين", "mohandessin", "الدقي", "الدقى", "dokki", "العجوزة", "العجوزه", "agouza", "الهرم", "haram", "فيصل", "faisal", "امبابة", "إمبابة", "الجيزة", "الجيزه"], "Giza", ""),
    # Alexandria
    (["سموحة", "سموحه", "smouha", "ميامي", "ميامى", "miami", "سيدي بشر", "سيدى بشر", "المنتزه", "المنتزة", "العجمي", "العجمى", "agami", "برج العرب", "borg el arab", "ستانلي", "جليم", "سان ستيفانو", "لوران", "رشدي", "كفر عبده", "الاسكندرية", "الإسكندرية", "الاسكندريه", "alexandria"], "Alexandria", ""),
    # Gharbia
    (["طنطا", "tanta", "المحلة الكبرى", "المحله الكبري", "المحلة", "mahalla", "كفر الزيات", "زفتى", "سمنود", "بسيون", "الغربية", "الغربيه"], "Gharbia", ""),
    # Sharkia
    (["الزقازيق", "zagazig", "العاشر من رمضان", "10th of ramadan", "بلبيس", "منيا القمح", "فاقوس", "أبو حماد", "الشرقية", "الشرقيه"], "Sharkia", ""),
    # Kalyoubia
    (["بنها", "banha", "العبور", "obour", "شبرا الخيمة", "شبرا الخيمه", "قليوب", "القناطر الخيرية", "الخانكة", "القليوبية", "القليوبيه"], "Kalyoubia", ""),
    # Menoufia
    (["شبين الكوم", "shebin el kom", "مدينة السادات", "السادات", "sadat city", "منوف", "أشمون", "قويسنا", "الباجور", "المنوفية", "المنوفيه"], "Menoufia", ""),
    # Behera
    (["دمنهور", "damanhour", "كفر الدوار", "رشيد", "إدكو", "أبو حمص", "البحيرة", "البحيره"], "Behera", ""),
    # Damietta
    (["دمياط الجديدة", "دمياط الجديده", "new damietta", "رأس البر", "راس البر", "ras el bar", "فارسكور", "دمياط"], "Damietta", ""),
    # Kafr El-Shikh
    (["كفر الشيخ", "kafr el sheikh", "دسوق", "بلطيم", "سيدي سالم", "بيلا", "الحامول"], "Kafr El-Shikh", ""),
    # Ismailia
    (["الاسماعيلية", "الإسماعيلية", "الاسماعيليه", "ismailia", "فايد", "القنطرة"], "Ismailia", ""),
    # Port Said
    (["بورسعيد", "بور سعيد", "port said", "بورفؤاد", "بور فؤاد"], "Port Said", ""),
    # Suez
    (["العين السخنة", "العين السخنه", "السخنة", "السخنه", "ain sokhna", "sokhna", "السويس", "suez"], "Suez", ""),
    # Matrouh
    (["الساحل الشمالي", "الساحل الشمالى", "north coast", "sahel", "العلمين الجديدة", "العلمين", "alamein", "مرسى مطروح", "مطروح", "سيدي عبد الرحمن", "رأس الحكمة", "راس الحكمه"], "Matrouh", ""),
    # Red Sea
    (["الغردقة", "الغردقه", "hurghada", "الجونة", "الجونه", "el gouna", "سهل حشيش", "مكادي", "مرسى علم", "marsa alam", "سفاجا", "البحر الاحمر", "البحر الأحمر"], "Red Sea", ""),
    # South Sinai
    (["شرم الشيخ", "sharm el sheikh", "دهب", "dahab", "رأس سدر", "راس سدر", "ras sudr", "نويبع", "طور سيناء", "جنوب سيناء"], "South Sinai", ""),
    # North Sinai
    (["العريش", "arish", "شمال سيناء", "بئر العبد"], "North Sinai", ""),
    # Fayoum
    (["الفيوم", "fayoum", "ابشواي", "طامية"], "Fayoum", ""),
    # Beni Suef
    (["بني سويف", "بنى سويف", "beni suef", "الواسطى", "الفشن"], "Beni Suef", ""),
    # Menia
    (["المنيا", "minya", "ملوي", "ملوى", "مغاغة", "بني مزار", "سمالوط"], "Menia", ""),
    # Assiut
    (["أسيوط", "اسيوط", "assiut", "ديروط", "منفلوط", "أبنوب", "أبو تيج"], "Assiut", ""),
    # Suhag
    (["سوهاج", "sohag", "suhag", "أخميم", "جرجا", "طما", "طهطا"], "Suhag", ""),
    # Qena
    (["قنا", "qena", "نجع حمادي", "قوص", "دشنا"], "Qena", ""),
    # Luxor
    (["الأقصر", "الاقصر", "luxor", "إسنا", "اسنا", "القرنة"], "Luxor", ""),
    # Aswan
    (["أسوان", "اسوان", "aswan", "إدفو", "ادفو", "كوم أمبو", "أبو سمبل"], "Aswan", ""),
    # New Valley
    (["الوادي الجديد", "الوادى الجديد", "new valley", "الخارجة", "الداخلة", "الفرافرة"], "New Valley", ""),
]

ARABIC_FLOOR_WORDS = [
    ("الأرضي", "Ground"), ("الارضي", "Ground"), ("أرضي", "Ground"), ("ارضي", "Ground"),
    ("الأول", "1"), ("الاول", "1"),
    ("الثاني", "2"), ("الثانى", "2"),
    ("الثالث", "3"),
    ("الرابع", "4"),
    ("الخامس", "5"),
    ("السادس", "6"),
    ("السابع", "7"),
    ("الثامن", "8"),
    ("التاسع", "9"),
    ("العاشر", "10"),
    ("الحادي عشر", "11"), ("الحادى عشر", "11"),
    ("الثاني عشر", "12"), ("الثانى عشر", "12"),
]


def _infer_egypt_location(raw_text, current_city, current_address, assumptions):
    """Infer official Governorate ('city') and locality/district ('address') from Egyptian city/district names."""
    import json
    loc_file = Path(__file__).resolve().parent / "static" / "data" / "egypt-locations.json"
    gov_list = []
    try:
        gov_list = json.loads(loc_file.read_text(encoding="utf-8")).get("governorates") or []
    except Exception:
        gov_list = []

    valid_gov_en = {g["en"]: g for g in gov_list if g.get("en")}
    city_str = str(current_city or "").strip()
    addr_str = str(current_address or "").strip()

    # Check if current_city is already a valid official English governorate
    matched_gov = None
    for en_name, g in valid_gov_en.items():
        if city_str.lower() == en_name.lower() or _norm_ar(city_str) == _norm_ar(g.get("local", "")):
            matched_gov = en_name
            break

    combined_search = f"{city_str} {addr_str} {raw_text}"
    norm_combined = _norm_ar(combined_search)

    if not matched_gov:
        for keywords, gov_en, default_locality in EGYPT_CITY_TO_GOVERNORATE:
            for kw in keywords:
                n_kw = _norm_ar(kw)
                if n_kw and n_kw in norm_combined:
                    matched_gov = gov_en
                    if city_str and _norm_ar(city_str) != _norm_ar(gov_en) and _norm_ar(city_str) not in _norm_ar(addr_str):
                        addr_str = f"{city_str} — {addr_str}".strip(" —") if addr_str else city_str
                    elif not addr_str:
                        addr_str = default_locality or kw
                    assumptions.append(f"Location assumption: Mapped '{kw}' to Governorate '{gov_en}' (Address: '{addr_str}').")
                    break
            if matched_gov:
                break

    if not matched_gov and gov_list:
        for g in gov_list:
            for d in g.get("districts") or []:
                d_local = _norm_ar(d.get("local", ""))
                d_en = str(d.get("en") or "").strip().lower()
                if (d_local and len(d_local) >= 4 and d_local in norm_combined) or (d_en and len(d_en) >= 4 and d_en in combined_search.lower()):
                    matched_gov = g["en"]
                    if not addr_str:
                        addr_str = d.get("local") or d.get("en") or ""
                    assumptions.append(f"Location assumption: Mapped district '{d.get('local') or d.get('en')}' to Governorate '{matched_gov}'.")
                    break
            if matched_gov:
                break

    return (matched_gov or city_str)[:80], addr_str[:200]


def _user_gemini_secret_name(actor):
    return f"gemini_api_key:{actor.account_code}"


def get_ai_parse_status(actor):
    import os
    from . import secrets_store as vault
    user_key = vault.get_secret(_user_gemini_secret_name(actor)) or ""
    masked = (user_key[:4] + "..." + user_key[-4:]) if len(user_key) >= 12 else ""
    model = (services.get_setting("ai_parse_working_model", "")
             or services.get_setting("ai_model", "")
             or os.environ.get("GEMINI_MODEL", "")
             or DEFAULT_AI_PARSE_MODEL)
    return {
        "key_saved": bool(user_key),
        "masked_key": masked,
        "model": model,
    }


def parse_property_post_with_ai(actor, data):
    import json
    import os
    from . import secrets_store as vault
    from .integrations import gemini

    data = services._body(data)
    scope = str(data.get("scope") or CENTRAL).strip() or CENTRAL
    if scope == CENTRAL:
        if actor.role != "owner" and not can(actor, "property.add_hq"):
            raise ApiError(403, "forbidden", "You do not have permission to add properties to the HQ Inventory.")
        defs = visible_fields(actor, CENTRAL)
    else:
        raise ApiError(403, "forbidden", "Properties can only be added to inventories from the HQ Inventory.")

    errors = {}
    raw_text = services.check_text(data, "text", 12000, errors, required=True)
    raw_key = str(data.get("api_key") or "").strip()
    secret_name = _user_gemini_secret_name(actor)
    saved_key = vault.get_secret(secret_name) or ""

    if raw_key:
        if not (20 <= len(raw_key) <= 300) or any(c.isspace() for c in raw_key):
            errors["api_key"] = "Paste a valid Gemini API key (no spaces)."
        else:
            vault.set_secret(secret_name, raw_key)
            db.session.commit()
            api_key = raw_key
    elif saved_key:
        api_key = saved_key
    else:
        errors["api_key"] = "Please enter your Gemini API key."
        api_key = ""

    if errors:
        services._fail(errors)

    initial_model = (str(data.get("model") or "").strip()
                     or services.get_setting("ai_parse_working_model", "")
                     or services.get_setting("ai_model", "")
                     or os.environ.get("GEMINI_MODEL", "")
                     or DEFAULT_AI_PARSE_MODEL)
    custom_schema = [
        {
            "key": d.key,
            "label": d.label,
            "data_type": d.data_type,
            "options": list(d.options or []),
            "required": bool(d.required),
        }
        for d in defs
    ]
    prompt_payload = json.dumps({
        "post_text": raw_text,
        "scope": scope,
        "custom_fields_schema": custom_schema,
    }, ensure_ascii=False)

    candidates = []
    for m in [initial_model, *FALLBACK_AI_PARSE_MODELS]:
        if m and m not in candidates:
            candidates.append(m)

    parsed = None
    used_model = initial_model
    last_err = None
    discovered_added = False
    idx = 0
    system_prompt = get_ai_property_parse_prompt()
    while idx < len(candidates):
        cand = candidates[idx]
        idx += 1
        try:
            parsed = gemini.generate_json({"key": api_key, "model": cand}, system_prompt, prompt_payload)
            used_model = cand
            if services.get_setting("ai_parse_working_model", "") != cand:
                services.set_setting("ai_parse_working_model", cand)
            break
        except gemini.GeminiError as e:
            last_err = e
            if not discovered_added and hasattr(gemini, "discover_models"):
                discovered_added = True
                for dm in gemini.discover_models(api_key):
                    if dm and dm not in candidates:
                        candidates.append(dm)
            if e.kind in ("model_unavailable", "temporary", "bad_json", "bad_response"):
                continue
            break

    if parsed is None and last_err is not None:
        e = last_err
        msg = {
            "auth": "Google rejected this Gemini API key. Check your key and try again.",
            "quota": "Your Gemini API key has reached its quota limit right now.",
            "model_unavailable": "No compatible Gemini text generation model was available for this API key.",
            "blocked": "Gemini blocked the request due to safety filters.",
        }.get(e.kind, f"Gemini could not parse the post ({e.message}).")
        raise ApiError(400 if e.kind == "auth" else 502, f"gemini_{e.kind}", msg)
    model = used_model

    if not isinstance(parsed, dict):
        raise ApiError(502, "gemini_invalid_response", "Gemini did not return a JSON object.")

    raw_prop = parsed.get("property") if isinstance(parsed.get("property"), dict) else parsed
    unparsed_notes = [str(x).strip() for x in (parsed.get("unparsed_notes") or []) if str(x or "").strip()]
    assumptions = [str(x).strip() for x in (parsed.get("assumptions") or []) if str(x or "").strip()]
    raw_ext = parsed.get("extracted_details") if isinstance(parsed.get("extracted_details"), dict) else {}
    ext_features = [str(x).strip() for x in (raw_ext.get("features") or parsed.get("features") or []) if str(x or "").strip()]
    ext_payment_plans = [str(x).strip() for x in (raw_ext.get("payment_plans") or parsed.get("payment_plans") or []) if str(x or "").strip()]
    ext_units = [str(x).strip() for x in (raw_ext.get("units") or parsed.get("units") or []) if str(x or "").strip()]

    # Also ensure any bullet points from the raw post are captured in ext_features or ext_payment_plans if not already present
    for raw_line in raw_text.splitlines():
        line_clean = re.sub(r"^[\s\*\-•🔹🔸✅✔▪▸]+", "", raw_line).strip().rstrip(".")
        if not line_clean or len(line_clean) < 3:
            continue
        if raw_line.lstrip().startswith(("*", "-", "•", "🔹", "🔸", "✅", "✔")):
            low_line = line_clean.lower()
            is_payment = any(w in low_line for w in ("كاش", "تقسيط", "مقدم", "سداد", "دفعة", "قسط", "سعر المتر", "installment", "cash", "down payment"))
            target_list = ext_payment_plans if is_payment else ext_features
            if not any(line_clean in existing or existing in line_clean for existing in target_list):
                target_list.append(line_clean)

    def _str(key, limit=500):
        v = raw_prop.get(key)
        return str(v).strip()[:limit] if v not in (None, "") else ""

    def _float_or_none(key):
        v = raw_prop.get(key)
        if v in (None, ""):
            return None
        try:
            n = float(str(v).replace(",", "").strip())
            return n if n >= 0 else None
        except (ValueError, TypeError):
            unparsed_notes.append(f"Could not parse numeric value for {CORE_FIELD_LABELS.get(key, key)}: {v!r}")
            return None

    def _int_or_none(key):
        v = raw_prop.get(key)
        if v in (None, ""):
            return None
        try:
            n = int(float(str(v).replace(",", "").strip()))
            return n if 0 <= n <= 50 else None
        except (ValueError, TypeError):
            unparsed_notes.append(f"Could not parse whole number for {CORE_FIELD_LABELS.get(key, key)}: {v!r}")
            return None

    tx = _str("transaction", 16).lower()
    if tx in ("buy", "for sale", "بيع", "للبيع"):
        tx = "sale"
    elif tx in ("for rent", "إيجار", "للايجار", "للإيجار"):
        tx = "rent"
    if tx not in ("sale", "rent"):
        tx = "sale"

    currency = _str("currency", 8).upper()
    if not re.fullmatch(r"[A-Z]{3}", currency):
        currency = "EGP"

    area_unit = _str("area_unit", 8).lower()
    if area_unit not in ("m2", "ft2"):
        area_unit = "m2"

    furnishing = _str("furnishing", 32).lower().replace("-", "_")
    if "semi" in furnishing or "نصف" in furnishing:
        furnishing = "semi_furnished"
    elif furnishing in ("furnished", "fully_furnished", "fully furnished", "مفروش", "مفروشة"):
        furnishing = "furnished"
    elif furnishing in ("unfurnished", "not furnished", "غير مفروش", "بدون فرش"):
        furnishing = "unfurnished"
    elif furnishing not in ("", "furnished", "semi_furnished", "unfurnished"):
        unparsed_notes.append(f"Furnishing / finish note '{raw_prop.get('furnishing')}' could not map to furnished/semi_furnished/unfurnished.")
        furnishing = ""

    availability = _str("availability", 24).lower()
    if availability == "off_market":
        availability = "unavailable"
    if availability not in ("available", "reserved", "sold", "rented", "unavailable"):
        availability = "available"

    raw_custom = raw_prop.get("custom") if isinstance(raw_prop.get("custom"), dict) else {}
    cleaned_custom = {}
    for d in defs:
        if d.key not in raw_custom or raw_custom[d.key] in (None, ""):
            continue
        c_err = {}
        c_out = clean_custom({d.key: raw_custom[d.key]}, [d], c_err)
        if c_err:
            unparsed_notes.append(f"Custom field '{d.label}' value {raw_custom[d.key]!r} could not be validated ({c_err[d.key]}).")
        elif d.key in c_out and c_out[d.key] is not None:
            cleaned_custom[d.key] = c_out[d.key]

    inferred_city, inferred_address = _infer_egypt_location(raw_text, _str("city", 80), _str("address", 200), assumptions)

    floor_val = _str("floor", 20)
    if not floor_val:
        for ar_word, fl_num in ARABIC_FLOOR_WORDS:
            if f"الدور {ar_word}" in raw_text or f"دور {ar_word}" in raw_text:
                floor_val = fl_num
                assumptions.append(f"Floor assumption: Inferred floor '{fl_num}' from 'الدور {ar_word}'.")
                break

    prop_type_val = _str("property_type", 40)
    if not prop_type_val:
        for kw, ptype in (
            ("ستوديو", "studio"), ("استوديو", "studio"),
            ("بدروم", "basement"), ("سرداب", "basement"),
            ("تاون هاوس", "townhouse"), ("توين هاوس", "twin_house"),
            ("مكتب إداري", "office"), ("مكتب اداري", "office"), ("مكتب", "office"),
            ("منزل", "house"), ("بيت", "house"),
            ("شقة", "apartment"), ("الشقة", "apartment"),
            ("فيلا", "villa"), ("شاليه", "chalet"), ("دوبلكس", "duplex"),
            ("بنتهاوس", "penthouse"), ("محل", "commercial"), ("تجاري", "commercial"),
            ("عيادة", "clinic"), ("عياده", "clinic"),
            ("مبنى", "building"), ("عمارة", "building"), ("عماره", "building"),
            ("مخزن", "warehouse"), ("مستودع", "warehouse"),
            ("أرض", "land"), ("ارض", "land"),
        ):
            if kw in raw_text:
                prop_type_val = ptype
                assumptions.append(f"Property type assumption: Inferred '{ptype}' from '{kw}' in post.")
                break

    title = _str("title", 160)
    if not title:
        first_line = next((ln.strip() for ln in raw_text.splitlines() if ln.strip()), "Property from AI post")
        title = first_line[:120]

    base_desc = _str("description", 3500)
    desc_sections = [base_desc] if base_desc else []
    missing_feat_in_desc = [f for f in ext_features if f not in base_desc]
    if missing_feat_in_desc:
        desc_sections.append("مميزات وتفاصيل العقار:\n" + "\n".join(f"• {f}" for f in missing_feat_in_desc))
    missing_pay_in_desc = [p for p in ext_payment_plans if p not in base_desc]
    if missing_pay_in_desc:
        desc_sections.append("الأسعار وأنظمة السداد:\n" + "\n".join(f"• {p}" for p in missing_pay_in_desc))
    missing_units_in_desc = [u for u in ext_units if u not in base_desc]
    if missing_units_in_desc:
        desc_sections.append("الوحدات المتاحة:\n" + "\n".join(f"• {u}" for u in missing_units_in_desc))
    description = "\n\n".join(s for s in desc_sections if s).strip()[:5000] or raw_text[:5000]

    extracted_details = {
        "features": ext_features,
        "payment_plans": ext_payment_plans,
        "units": ext_units,
    }

    core_labels = {x["key"]: x["label"] for x in list_core_field_defs(actor)}
    clean_prop = {
        "title": title,
        "property_type": prop_type_val,
        "transaction": tx,
        "price": _float_or_none("price"),
        "currency": currency,
        "area": _float_or_none("area"),
        "area_unit": area_unit,
        "floor": floor_val,
        "furnishing": furnishing,
        "availability": availability,
        "city": inferred_city,
        "address": inferred_address,
        "contact_info": _str("contact_info", 120),
        "description": description,
        "custom": cleaned_custom,
    }

    ai_missing_by_field = {}
    for item in (parsed.get("missing_fields") or []):
        if isinstance(item, dict) and item.get("field"):
            ai_missing_by_field[str(item["field"]).strip()] = str(item.get("reason") or item.get("note") or "Not mentioned in the post text.").strip()

    active_core_keys = {x["key"] for x in list_core_field_defs(actor) if x.get("active", True)}
    check_core_keys = [k for k in ("property_type", "price", "city", "address", "area", "floor", "furnishing", "contact_info") if k in active_core_keys]
    missing_fields = []
    for k in check_core_keys:
        val = clean_prop.get(k)
        if val in (None, ""):
            missing_fields.append({
                "field": k,
                "label": core_labels.get(k) or CORE_FIELD_LABELS.get(k, k),
                "reason": ai_missing_by_field.get(k) or "Not available in the post text.",
            })
    for d in defs:
        if d.key not in cleaned_custom or cleaned_custom[d.key] in (None, ""):
            missing_fields.append({
                "field": d.key,
                "label": d.label,
                "reason": ai_missing_by_field.get(d.key) or ("Required custom field not found in post text." if d.required else "Not available in the post text."),
            })

    summary = str(parsed.get("summary") or "").strip()
    if not summary:
        parts = [f"Title: {clean_prop['title']}"]
        if clean_prop["property_type"]:
            parts.append(f"Type: {clean_prop['property_type']} ({clean_prop['transaction']})")
        if clean_prop["city"] or clean_prop["address"]:
            parts.append(f"Location: {', '.join(x for x in (clean_prop['city'], clean_prop['address']) if x)}")
        if clean_prop["price"] is not None:
            parts.append(f"Price: {clean_prop['price']:,.0f} {clean_prop['currency']}")
        if ext_features:
            parts.append(f"Features: {', '.join(ext_features[:5])}")
        if missing_fields:
            parts.append(f"Unavailable fields noted: {', '.join(m['label'] for m in missing_fields[:6])}")
        summary = " | ".join(parts)

    services.audit("property.ai_parse", actor, "property_ai_parse", scope, {"model": model, "missing_count": len(missing_fields)})
    db.session.commit()
    return {
        "property": clean_prop,
        "extracted_details": extracted_details,
        "assumptions": assumptions,
        "missing_fields": missing_fields,
        "unparsed_notes": unparsed_notes,
        "summary": summary,
        "model": model,
    }
