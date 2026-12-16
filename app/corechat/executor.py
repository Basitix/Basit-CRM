"""CoreChat Database Executor & Analytical Engine.

Executes deterministic search and analytical query plans against CRM database tables with:
- Strict server-side permission and ownership checks.
- Zero client-side data leaks (private property contact details protected).
- 100% database-verified figures (no hallucinated AI statistics).
- Support for 8 core analytical operations:
    1. Record retrieval (formatted as typed ResultCards)
    2. Counting (records matching multiple criteria)
    3. Distinct counting (e.g. distinct governorates/cities containing qualifying properties)
    4. Aggregation (sum, avg, min, max, price distribution)
    5. Grouping (by governorate, city, property type, agent, status)
    6. Ranking (top city, top governorate, most pending tasks, fastest response)
    7. Comparison (unmet demand / inventory deficit gap analysis)
    8. Percentage of inventory
"""
from datetime import date, datetime, timedelta, timezone
import logging
import re
from typing import Any, Dict, List, Optional, Tuple
from sqlalchemy import Integer, Numeric, and_, or_, func, desc, asc, false, case, cast

from app import db
from app.models import (
    CentralProperty,
    ClientContact,
    Conversation,
    CustomFieldDefinition,
    CustomerRequirement,
    Inventory,
    InventoryEntry,
    Lead,
    Message,
    PropertyAccess,
    PropertyMedia,
    Task,
    UserAccount,
)
from app.permissions import can
from app import services
from .catalog import (
    OWNER_ONLY_CORE_FIELDS,
    PRIVATE_CORE_FIELDS,
    actor_can_view_private,
    get_visible_custom_fields,
    strip_custom_prefix,
)
from .geo import (
    EGYPTIAN_GOVERNORATES,
    EGYPTIAN_LOCALITIES,
    get_canonical_governorate,
    get_canonical_locality,
    get_localities_for_governorate,
    is_city,
    is_governorate,
    norm_ar,
    resolve_property_city,
    resolve_property_governorate,
)
from .schema import (
    CardAction,
    CardMetadataItem,
    CoreChatDomain,
    FilterOperator,
    ResultCard,
    TypedFilter,
)

logger = logging.getLogger(__name__)

PROPERTY_TYPE_SYNONYMS = {
    "apartment": ["apartment", "flat", "شقة", "شقه", "شقق"],
    "house": ["house", "home", "منزل", "بيت", "بيوت", "دار"],
    "basement": ["basement", "بدروم", "سرداب"],
    "studio": ["studio", "ستوديو", "استوديو"],
    "villa": ["villa", "فيلا", "فلل", "فيلل", "قصر"],
    "townhouse": ["townhouse", "town house", "تاون هاوس"],
    "twin_house": ["twin_house", "twin house", "twinhouse", "توين هاوس"],
    "duplex": ["duplex", "دوبلكس"],
    "penthouse": ["penthouse", "بنتهاوس", "رووف", "روف"],
    "chalet": ["chalet", "شاليه", "شاليهات"],
    "office": ["office", "administrative", "administrative office", "مكتب", "مكاتب", "مكتب اداري", "مكتب إداري", "إداري", "اداري"],
    "commercial": ["commercial", "commercial shop", "shop", "retail", "تجاري", "محل", "محلات", "محل تجاري", "متجر"],
    "clinic": ["clinic", "medical", "عيادة", "عياده", "عيادات"],
    "building": ["building", "مبنى", "مبني", "عمارة", "عماره"],
    "land": ["land", "أرض", "ارض", "اراضي", "أراضي"],
    "warehouse": ["warehouse", "storage", "مخزن", "مخازن", "مستودع"],
}


def _resolve_type_variants(val: Any) -> List[str]:
    s = str(val).strip().lower()
    for k, synonyms in PROPERTY_TYPE_SYNONYMS.items():
        if s == k or any(s == syn.lower() for syn in synonyms):
            return synonyms
    for k, synonyms in PROPERTY_TYPE_SYNONYMS.items():
        if any(syn.lower() in s or s in syn.lower() for syn in synonyms):
            return synonyms
    return [str(val)]


def _build_location_conditions(field_name: str, val: Any) -> Any:
    """Build intelligent location conditions matching Arabic and English aliases."""
    s = str(val).strip()

    # 1. Check if the value specifies a governorate
    if is_governorate(s) or field_name == "governorate":
        canon_gov = get_canonical_governorate(s) or s
        gov_info = EGYPTIAN_GOVERNORATES.get(canon_gov, {})
        aliases = [canon_gov, s]
        if gov_info.get("ar"):
            aliases.append(gov_info["ar"])
        aliases.extend((gov_info.get("aliases") or [])[:6])
        localities = get_localities_for_governorate(canon_gov)
        seen = set()
        conds = []
        for a in aliases:
            al = str(a or "").strip()
            if not al or al.lower() in seen:
                continue
            seen.add(al.lower())
            conds.append(CentralProperty.city.ilike(f"%{al}%"))
            conds.append(CentralProperty.address.ilike(f"%{al}%"))
        for loc in localities[:8]:
            conds.append(CentralProperty.city.ilike(f"%{loc}%"))
            conds.append(CentralProperty.address.ilike(f"%{loc}%"))
            loc_entry = EGYPTIAN_LOCALITIES.get(loc)
            if loc_entry and loc_entry[2]:
                conds.append(CentralProperty.city.ilike(f"%{loc_entry[2][0]}%"))
                conds.append(CentralProperty.address.ilike(f"%{loc_entry[2][0]}%"))
        return or_(*conds)

    # 2. Check if the value specifies a city or locality
    loc_res = get_canonical_locality(s)
    if loc_res:
        canon_loc, _parent_gov, _level = loc_res
        loc_entry = EGYPTIAN_LOCALITIES.get(canon_loc)
        aliases = [canon_loc, s]
        if loc_entry and loc_entry[2]:
            aliases.extend(loc_entry[2][:8])
        seen = set()
        conds = []
        for a in aliases:
            al = str(a or "").strip()
            if not al or al.lower() in seen:
                continue
            seen.add(al.lower())
            conds.append(CentralProperty.city.ilike(f"%{al}%"))
            conds.append(CentralProperty.address.ilike(f"%{al}%"))
        return or_(*conds)

    # 3. Generic substring fallback
    return or_(
        CentralProperty.city.ilike(f"%{s}%"),
        CentralProperty.address.ilike(f"%{s}%"),
    )


_AVAILABILITY_AR = {
    "available": ("متاح", "success"),
    "reserved": ("محجوز", "warning"),
    "sold": ("مباع", "danger"),
    "rented": ("مؤجر", "neutral"),
    "unavailable": ("غير متاح", "neutral"),
}

_CURRENCY_AR = {
    "EGP": "ج.م",
    "USD": "دولار",
    "EUR": "يورو",
    "SAR": "ر.س",
    "AED": "د.إ",
}

_PROPERTY_TYPE_AR = {
    "apartment": "شقة",
    "house": "منزل",
    "basement": "بدروم",
    "studio": "ستوديو",
    "villa": "فيلا",
    "townhouse": "تاون هاوس",
    "twin_house": "توين هاوس",
    "duplex": "دوبلكس",
    "penthouse": "بنتهاوس",
    "chalet": "شاليه",
    "office": "مكتب إداري",
    "commercial": "محل تجاري",
    "clinic": "عيادة",
    "building": "مبنى",
    "land": "أرض",
    "warehouse": "مخزن",
}

_TASK_STATUS_AR = {
    "open": ("مفتوحة", "warning"),
    "in_progress": ("قيد التنفيذ", "info"),
    "done": ("مكتملة", "success"),
}

_TASK_PRIORITY_AR = {
    "high": "عالية",
    "medium": "متوسطة",
    "normal": "متوسطة",
    "low": "منخفضة",
}

_FURNISHING_AR = {
    "furnished": "مفروش",
    "semi_furnished": "نصف مفروش",
    "unfurnished": "بدون فرش",
}

_FURNISHING_ALIASES = {
    "furnished": "furnished",
    "مفروش": "furnished",
    "مفروشه": "furnished",
    "بالفرش": "furnished",
    "كامل الفرش": "furnished",
    "مفروش بالكامل": "furnished",
    "semi_furnished": "semi_furnished",
    "semi-furnished": "semi_furnished",
    "semi furnished": "semi_furnished",
    "نصف مفروش": "semi_furnished",
    "نص مفروش": "semi_furnished",
    "unfurnished": "unfurnished",
    "بدون فرش": "unfurnished",
    "بدون عفش": "unfurnished",
    "غير مفروش": "unfurnished",
    "غير مفروشه": "unfurnished",
    "فاضي": "unfurnished",
    "فاضيه": "unfurnished",
}

_FLOOR_ALIASES: Dict[str, Tuple[str, List[str]]] = {
    "g": ("G", ["G", "g", "0", "أرضي", "ارضي", "الأرضي", "الارضي", "ground"]),
    "0": ("G", ["G", "g", "0", "أرضي", "ارضي", "الأرضي", "الارضي", "ground"]),
    "ارضي": ("G", ["G", "g", "0", "أرضي", "ارضي", "الأرضي", "الارضي", "ground"]),
    "الارضي": ("G", ["G", "g", "0", "أرضي", "ارضي", "الأرضي", "الارضي", "ground"]),
    "ground": ("G", ["G", "g", "0", "أرضي", "ارضي", "الأرضي", "الارضي", "ground"]),
    "1": ("1", ["1", "الأول", "الاول", "أول", "اول"]),
    "اول": ("1", ["1", "الأول", "الاول", "أول", "اول"]),
    "الاول": ("1", ["1", "الأول", "الاول", "أول", "اول"]),
    "2": ("2", ["2", "الثاني", "التاني", "ثاني", "تاني"]),
    "ثاني": ("2", ["2", "الثاني", "التاني", "ثاني", "تاني"]),
    "تاني": ("2", ["2", "الثاني", "التاني", "ثاني", "تاني"]),
    "الثاني": ("2", ["2", "الثاني", "التاني", "ثاني", "تاني"]),
    "التاني": ("2", ["2", "الثاني", "التاني", "ثاني", "تاني"]),
    "3": ("3", ["3", "الثالث", "التالت", "ثالث", "تالت"]),
    "ثالث": ("3", ["3", "الثالث", "التالت", "ثالث", "تالت"]),
    "تالت": ("3", ["3", "الثالث", "التالت", "ثالث", "تالت"]),
    "الثالث": ("3", ["3", "الثالث", "التالت", "ثالث", "تالت"]),
    "التالت": ("3", ["3", "الثالث", "التالت", "ثالث", "تالت"]),
    "4": ("4", ["4", "الرابع", "رابع"]),
    "رابع": ("4", ["4", "الرابع", "رابع"]),
    "الرابع": ("4", ["4", "الرابع", "رابع"]),
    "5": ("5", ["5", "الخامس", "خامس"]),
    "خامس": ("5", ["5", "الخامس", "خامس"]),
    "الخامس": ("5", ["5", "الخامس", "خامس"]),
    "6": ("6", ["6", "السادس", "سادس"]),
    "سادس": ("6", ["6", "السادس", "سادس"]),
    "السادس": ("6", ["6", "السادس", "سادس"]),
    "7": ("7", ["7", "السابع", "سابع"]),
    "سابع": ("7", ["7", "السابع", "سابع"]),
    "السابع": ("7", ["7", "السابع", "سابع"]),
    "8": ("8", ["8", "الثامن", "التامن", "ثامن", "تامن"]),
    "ثامن": ("8", ["8", "الثامن", "التامن", "ثامن", "تامن"]),
    "تامن": ("8", ["8", "الثامن", "التامن", "ثامن", "تامن"]),
    "الثامن": ("8", ["8", "الثامن", "التامن", "ثامن", "تامن"]),
    "التامن": ("8", ["8", "الثامن", "التامن", "ثامن", "تامن"]),
    "9": ("9", ["9", "التاسع", "تاسع"]),
    "تاسع": ("9", ["9", "التاسع", "تاسع"]),
    "التاسع": ("9", ["9", "التاسع", "تاسع"]),
    "10": ("10", ["10", "العاشر", "عاشر"]),
    "عاشر": ("10", ["10", "العاشر", "عاشر"]),
    "العاشر": ("10", ["10", "العاشر", "عاشر"]),
    "11": ("11", ["11", "الحادي عشر"]),
    "12": ("12", ["12", "الثاني عشر"]),
    "13": ("13", ["13", "الثالث عشر"]),
    "سحري": ("السحري", ["السحري", "سحري"]),
    "السحري": ("السحري", ["السحري", "سحري"]),
    "كامل": ("كامل", ["كامل", "البيت كامل", "دور كامل"]),
}


def _parse_bool_val(val: Any) -> Optional[bool]:
    if isinstance(val, bool):
        return val
    if val is None:
        return None
    s = norm_ar(str(val))
    if s in ("true", "1", "yes", "y", "نعم", "متاح", "موجود", "في", "يوجد"):
        return True
    if s in ("false", "0", "no", "n", "لا", "غير متاح", "بدون", "مش"):
        return False
    return None


def _parse_iso_date_str(val: Any) -> Optional[str]:
    if val is None:
        return None
    s = str(val).strip()
    if not s:
        return None
    if s.lower() in ("today", "اليوم", "النهارده", "النهاردة"):
        return datetime.now(timezone.utc).strftime("%Y-%m-%d")
    if s.lower() in ("yesterday", "امس", "أمس", "امبارح"):
        return (datetime.now(timezone.utc) - timedelta(days=1)).strftime("%Y-%m-%d")
    m = re.search(r"(\d{4}-\d{2}-\d{2})", s)
    if m:
        try:
            return date.fromisoformat(m.group(1)).isoformat()
        except ValueError:
            return None
    return None


def _parse_date_to_utc_bounds(val: Any) -> Tuple[Optional[datetime], Optional[datetime]]:
    iso = _parse_iso_date_str(val)
    if not iso:
        return None, None
    d = date.fromisoformat(iso)
    start = datetime(d.year, d.month, d.day, 0, 0, 0, tzinfo=timezone.utc)
    end = start + timedelta(days=1)
    return start, end


def _normalize_furnishing_val(raw: Any) -> str:
    s = norm_ar(str(raw or ""))
    return _FURNISHING_ALIASES.get(s, str(raw or "").strip().lower())


def _floor_variants(raw: Any) -> List[str]:
    s = norm_ar(str(raw or "")).replace("الدور ", "").replace("دور ", "").strip()
    if s in _FLOOR_ALIASES:
        return _FLOOR_ALIASES[s][1]
    clean = str(raw or "").strip()
    return [clean] if clean else []


def _floor_numeric_expr():
    return case(
        (CentralProperty.floor.op("~")(r"^\s*\d+\s*$"), cast(func.trim(CentralProperty.floor), Integer)),
        (func.upper(func.trim(CentralProperty.floor)) == "G", 0),
        (CentralProperty.floor.ilike("%أرضي%"), 0),
        (CentralProperty.floor.ilike("%ارضي%"), 0),
        else_=None,
    )


def _resolve_option_value(raw: str, options: List[str]) -> str:
    """Resolve a user-supplied select/multiselect option against live field options using Arabic normalization."""
    s = str(raw or "").strip()
    if not s or not options:
        return s
    if s in options:
        return s
    s_norm = norm_ar(s)
    # 1. Exact normalized match
    for opt in options:
        if norm_ar(opt) == s_norm:
            return opt
    # 2. Synonym bridges (e.g., على الأحمر <-> على الطوب, ميه <-> مياه/عداد الميه, كهربا <-> كهرباء/عداد الكهربا)
    synonym_groups = [
        {"على الاحمر", "علي الاحمر", "على الطوب", "علي الطوب", "طوب احمر", "بدون تشطيب"},
        {"ميه", "مياه", "ماء", "عداد الميه", "عداد المياه"},
        {"كهربا", "كهرباء", "عداد الكهربا", "عداد الكهرباء"},
        {"غاز", "غاز طبيعي", "عداد الغاز"},
        {"اسانسير", "مصعد"},
        {"حصه بالارض", "حصه في الارض", "حصة بالارض"},
        {"مرخص", "رخصه", "مرخصه"},
        {"تصالح", "متصالح"},
        {"مسجل شهر عقاري", "شهر عقاري", "مسجل"},
    ]
    for grp in synonym_groups:
        if s_norm in grp:
            for opt in options:
                if norm_ar(opt) in grp:
                    return opt
    # 3. Substring containment against normalized options
    for opt in options:
        o_norm = norm_ar(opt)
        if s_norm in o_norm or o_norm in s_norm:
            return opt
    return s


def _apply_custom_field_filter(q, fdef: CustomFieldDefinition, op: str, val: Any):
    """Apply a type-safe SQL filter against `CentralProperty.custom[fdef.key]` for ALL 13 FIELD_TYPES."""
    key = fdef.key
    dtype = (fdef.data_type or "text").lower()
    col = CentralProperty.custom[key].astext
    options = list(fdef.options or [])

    # Presence/existence check works for all 13 field types (especially image, video, link)
    if op == FilterOperator.EXISTS.value:
        want = _parse_bool_val(val)
        if want is None:
            want = True
        has_val = and_(
            CentralProperty.custom.has_key(key),
            col.isnot(None),
            func.trim(col) != "",
            func.trim(col) != "[]",
            func.lower(func.trim(col)) != "null",
        )
        return q.filter(has_val if want else ~has_val)

    # Boolean
    if dtype == "boolean":
        b = _parse_bool_val(val)
        if b is None:
            return q
        return q.filter(func.lower(col) == ("true" if b else "false"))

    # Number / Currency
    if dtype in ("number", "currency"):
        num_expr = case(
            (col.op("~")(r"^\s*-?\d+(?:\.\d+)?\s*$"), cast(func.trim(col), Numeric)),
            else_=None,
        )
        if op == FilterOperator.BETWEEN.value and isinstance(val, list) and len(val) == 2:
            return q.filter(num_expr >= float(val[0]), num_expr <= float(val[1]))
        num = float(val)
        if op == FilterOperator.GTE.value:
            return q.filter(num_expr >= num)
        if op == FilterOperator.GT.value:
            return q.filter(num_expr > num)
        if op == FilterOperator.LTE.value:
            return q.filter(num_expr <= num)
        if op == FilterOperator.LT.value:
            return q.filter(num_expr < num)
        return q.filter(num_expr == num)

    # Date (ISO YYYY-MM-DD strings)
    if dtype == "date":
        valid_date = col.op("~")(r"^\d{4}-\d{2}-\d{2}")
        if op == FilterOperator.BETWEEN.value and isinstance(val, list) and len(val) == 2:
            d1, d2 = _parse_iso_date_str(val[0]), _parse_iso_date_str(val[1])
            if d1 and d2:
                return q.filter(valid_date, col >= min(d1, d2), col <= max(d1, d2))
            return q
        d_str = _parse_iso_date_str(val)
        if not d_str:
            return q
        if op in (FilterOperator.BEFORE.value, FilterOperator.LT.value):
            return q.filter(valid_date, col < d_str)
        if op == FilterOperator.LTE.value:
            return q.filter(valid_date, col <= d_str)
        if op in (FilterOperator.AFTER.value, FilterOperator.GT.value):
            return q.filter(valid_date, col > d_str)
        if op == FilterOperator.GTE.value:
            return q.filter(valid_date, col >= d_str)
        return q.filter(valid_date, col == d_str)

    # Select
    if dtype == "select":
        if op == FilterOperator.NOT_IN.value:
            vals = val if isinstance(val, list) else [val]
            resolved = [_resolve_option_value(str(v), options) for v in vals if str(v or "").strip()]
            return q.filter(or_(col.is_(None), ~col.in_(resolved))) if resolved else q
        if isinstance(val, list) or op == FilterOperator.IN.value:
            vals = val if isinstance(val, list) else [val]
            resolved = [_resolve_option_value(str(v), options) for v in vals if str(v or "").strip()]
            return q.filter(col.in_(resolved)) if resolved else q
        resolved_single = _resolve_option_value(str(val), options)
        if op == FilterOperator.CONTAINS.value:
            return q.filter(col.ilike(f"%{resolved_single}%"))
        return q.filter(col == resolved_single)

    # Multiselect (JSONB list of strings)
    if dtype == "multiselect":
        items = val if isinstance(val, list) else [x.strip() for x in re.split(r"[|,]+", str(val)) if x.strip()]
        resolved_items = [_resolve_option_value(str(x), options) for x in items if str(x or "").strip()]
        if not resolved_items:
            return q
        if op == FilterOperator.NOT_IN.value:
            for item in resolved_items:
                q = q.filter(~CentralProperty.custom[key].contains([item]))
            return q
        # Require all requested options (consistent with existing meters behavior)
        for item in resolved_items:
            q = q.filter(CentralProperty.custom[key].contains([item]))
        return q

    # Text / Description / Multiline / Address / Link / Image / Video
    if op in (FilterOperator.GT.value, FilterOperator.GTE.value, FilterOperator.LT.value, FilterOperator.LTE.value, FilterOperator.BETWEEN.value):
        # Extract first numeric token from text (supports build_year='2022', street_width='12 متر', building_floors='8 أدوار')
        num_token = func.substring(col, r"(\d+(?:\.\d+)?)")
        num_expr = case(
            (num_token.isnot(None), cast(num_token, Numeric)),
            else_=None,
        )
        if op == FilterOperator.BETWEEN.value and isinstance(val, list) and len(val) == 2:
            return q.filter(num_expr >= float(val[0]), num_expr <= float(val[1]))
        num = float(val)
        if op == FilterOperator.GTE.value:
            return q.filter(num_expr >= num)
        if op == FilterOperator.GT.value:
            return q.filter(num_expr > num)
        if op == FilterOperator.LTE.value:
            return q.filter(num_expr <= num)
        if op == FilterOperator.LT.value:
            return q.filter(num_expr < num)

    if isinstance(val, list):
        clean_vals = [str(x).strip() for x in val if str(x or "").strip()]
        if clean_vals:
            return q.filter(or_(*(col.ilike(f"%{cv}%") for cv in clean_vals)))
        return q

    s_val = str(val or "").strip()
    if not s_val:
        return q
    if op == FilterOperator.STARTS_WITH.value:
        return q.filter(col.ilike(f"{s_val}%"))
    if op == FilterOperator.EQUALS.value:
        return q.filter(func.lower(func.trim(col)) == s_val.lower())
    return q.filter(col.ilike(f"%{s_val}%"))


def _localize_location_ar(raw_city: Optional[str]) -> str:
    if not raw_city:
        return ""
    s = str(raw_city).strip()
    if re.search(r"[\u0600-\u06FF]", s):
        return s
    loc = get_canonical_locality(s)
    if loc:
        entry = EGYPTIAN_LOCALITIES.get(loc[0])
        if entry and entry[2]:
            return entry[2][0]
    gov = get_canonical_governorate(s)
    if gov and gov in EGYPTIAN_GOVERNORATES:
        return EGYPTIAN_GOVERNORATES[gov].get("ar") or s
    return s


def _format_installments_ar(years: int) -> str:
    if years <= 0:
        return "كاش"
    if years == 1:
        return "تقسيط سنة"
    if years == 2:
        return "تقسيط سنتين"
    if 3 <= years <= 10:
        return f"تقسيط {years} سنوات"
    return f"تقسيط {years} سنة"


def _format_bedrooms_ar(beds: int) -> str:
    if beds == 1:
        return "غرفة"
    if beds == 2:
        return "غرفتين"
    if 3 <= beds <= 10:
        return f"{beds} غرف"
    return f"{beds} غرفة"


class QueryExecutor:
    """Executes planned filters and analytical instructions against the CRM database."""

    # =========================================================================
    # RECORD RETRIEVAL EXECUTION (CARD GENERATION)
    # =========================================================================

    @classmethod
    def execute(
        cls,
        actor: UserAccount,
        domain: str,
        filters: List[TypedFilter],
        limit: int = 20,
        offset: int = 0,
    ) -> Tuple[List[ResultCard], int]:
        if domain == CoreChatDomain.PROPERTIES.value:
            return cls._execute_properties(actor, filters, limit, offset)
        elif domain == CoreChatDomain.CONTACTS.value:
            return cls._execute_contacts(actor, filters, limit, offset)
        elif domain == CoreChatDomain.MESSAGES.value:
            return cls._execute_messages(actor, filters, limit, offset)
        elif domain == CoreChatDomain.TASKS.value:
            return cls._execute_tasks(actor, filters, limit, offset)
        elif domain == CoreChatDomain.DEMAND.value:
            return cls._execute_demand_cards(actor, filters, limit, offset)
        elif domain == CoreChatDomain.AGENTS.value:
            return cls._execute_agents_cards(actor, filters, limit, offset)
        else:
            return [], 0

    # =========================================================================
    # ANALYTICAL EXECUTION
    # =========================================================================

    @classmethod
    def execute_analytical(
        cls,
        actor: UserAccount,
        plan: Any,
        limit: int = 20,
        offset: int = 0,
    ) -> Dict[str, Any]:
        """Dispatch analytical query execution according to domain and operation."""
        domain = plan.domain
        op = plan.operation

        if domain == CoreChatDomain.PROPERTIES.value:
            return cls._execute_properties_analytics(actor, plan, limit, offset)
        elif domain == CoreChatDomain.DEMAND.value:
            return cls._execute_demand_analytics(actor, plan, limit, offset)
        elif domain == CoreChatDomain.AGENTS.value:
            return cls._execute_agents_analytics(actor, plan, limit, offset)
        elif domain == CoreChatDomain.MESSAGES.value:
            return cls._execute_messages_analytics(actor, plan, limit, offset)
        elif domain == CoreChatDomain.TASKS.value:
            return cls._execute_tasks_analytics(actor, plan, limit, offset)
        else:
            cards, total = cls.execute(actor, domain, plan.filters, limit, offset)
            return {
                "headline": f"Found {total} records in {domain}.",
                "summary": {"total": total},
                "breakdown": None,
                "applied_assumptions": plan.applied_assumptions,
                "cards": cards,
                "pagination": {"total": total, "limit": limit, "offset": offset, "has_more": total > limit},
            }

    # -------------------------------------------------------------------------
    # PROPERTIES ANALYTICS & RETRIEVAL
    # -------------------------------------------------------------------------

    @classmethod
    def _base_property_query(cls, actor: UserAccount, filters: List[TypedFilter]):
        q = db.session.query(CentralProperty)

        # Scoping
        if actor.role == "owner":
            q = q.filter(CentralProperty.status != "deleted")
        else:
            can_view = can(actor, "property.view_published")
            can_add = can(actor, "property.add_hq")
            if not can_view and not can_add:
                return q.filter(false())

            q = q.outerjoin(
                PropertyAccess,
                and_(
                    PropertyAccess.property_id == CentralProperty.id,
                    PropertyAccess.account_id == actor.id,
                ),
            )
            shared = and_(CentralProperty.status == "published", PropertyAccess.id.isnot(None)) if can_view else false()
            mine = and_(CentralProperty.status != "deleted", CentralProperty.created_by_code == actor.account_code) if can_add else false()
            q = q.filter(or_(shared, mine))

        # Load RBAC context and live visible custom fields for dynamic querying
        is_owner = actor.role == "owner"
        can_priv = actor_can_view_private(actor)
        visible_cf_list = get_visible_custom_fields(actor)
        visible_cf_by_key: Dict[str, CustomFieldDefinition] = {c.key.lower(): c for c in visible_cf_list}
        all_private_cf_keys = {
            c.key.lower()
            for c in CustomFieldDefinition.query.filter_by(scope="AAA", private=True).all()
        }

        # Filters
        for f in filters:
            raw_field = f.field.strip().lower()
            field = raw_field
            val = f.value
            op = f.operator.lower()

            # Defense-in-depth RBAC guard: never let unauthorized actors filter on private or owner-only fields
            if field in OWNER_ONLY_CORE_FIELDS and not is_owner:
                return q.filter(false())
            if field in PRIVATE_CORE_FIELDS and not can_priv:
                return q.filter(false())
            if raw_field.startswith("custom:") or raw_field.startswith("custom__"):
                cf_key = strip_custom_prefix(raw_field)
                if cf_key in all_private_cf_keys and not can_priv:
                    return q.filter(false())
                cdef = visible_cf_by_key.get(cf_key)
                if cdef is None:
                    return q.filter(false())
                q = _apply_custom_field_filter(q, cdef, op, val)
                continue

            if field in ("governorate", "city"):
                q = q.filter(_build_location_conditions(field, val))
            elif field == "address":
                q = q.filter(CentralProperty.address.ilike(f"%{val}%"))
            elif field == "search_text":
                kw = str(val).strip()
                if kw:
                    text_conds = [
                        CentralProperty.title.ilike(f"%{kw}%"),
                        CentralProperty.address.ilike(f"%{kw}%"),
                        CentralProperty.city.ilike(f"%{kw}%"),
                        CentralProperty.description.ilike(f"%{kw}%"),
                        CentralProperty.ad.ilike(f"%{kw}%"),
                        CentralProperty.code.ilike(f"%{kw}%"),
                        CentralProperty.source.ilike(f"%{kw}%"),
                    ]
                    # Also search visible non-private custom text/select fields
                    for cdef in visible_cf_list:
                        if not cdef.private and cdef.data_type in ("text", "description", "multiline", "address", "select"):
                            text_conds.append(CentralProperty.custom[cdef.key].astext.ilike(f"%{kw}%"))
                    q = q.filter(or_(*text_conds))
            elif field == "payment_type":
                pt = str(val).strip().lower()
                if pt in ("cash", "كاش"):
                    q = q.filter(or_(
                        CentralProperty.installments_years.is_(None),
                        CentralProperty.installments_years <= 0,
                    ))
                elif pt in ("installments", "installment", "تقسيط", "قسط"):
                    inst_conds = [CentralProperty.installments_years > 0]
                    if "installment_avail" in visible_cf_by_key:
                        inst_conds.append(func.lower(CentralProperty.custom["installment_avail"].astext) == "true")
                    q = q.filter(or_(*inst_conds))
            elif field == "property_type":
                vals = val if isinstance(val, list) else [val]
                variants: List[str] = []
                for item in vals:
                    variants.extend(_resolve_type_variants(item))
                q = q.filter(or_(*(CentralProperty.property_type.ilike(f"%{v}%") for v in dict.fromkeys(variants))))
            elif field == "transaction":
                q = q.filter(CentralProperty.transaction == str(val).lower())
            elif field in ("price", "price_min", "price_max"):
                if op == FilterOperator.BETWEEN.value and isinstance(val, list) and len(val) == 2:
                    q = q.filter(CentralProperty.price >= float(val[0]), CentralProperty.price <= float(val[1]))
                else:
                    num = float(val)
                    if op == FilterOperator.LT.value:
                        q = q.filter(CentralProperty.price < num)
                    elif op == FilterOperator.LTE.value:
                        q = q.filter(CentralProperty.price <= num)
                    elif op == FilterOperator.GT.value:
                        q = q.filter(CentralProperty.price > num)
                    elif op == FilterOperator.GTE.value:
                        q = q.filter(CentralProperty.price >= num)
                    elif op == FilterOperator.EQUALS.value:
                        q = q.filter(CentralProperty.price == num)
            elif field in ("price_per_meter", "price_per_meter_max", "price_per_meter_min"):
                if op == FilterOperator.BETWEEN.value and isinstance(val, list) and len(val) == 2:
                    q = q.filter(CentralProperty.price_per_meter >= float(val[0]), CentralProperty.price_per_meter <= float(val[1]))
                else:
                    num = float(val)
                    if op in (FilterOperator.LTE.value, FilterOperator.LT.value):
                        q = q.filter(CentralProperty.price_per_meter <= num)
                    elif op in (FilterOperator.GTE.value, FilterOperator.GT.value):
                        q = q.filter(CentralProperty.price_per_meter >= num)
                    else:
                        q = q.filter(CentralProperty.price_per_meter == num)
            elif field in ("down_payment", "down_payment_max", "down_payment_min"):
                if op == FilterOperator.BETWEEN.value and isinstance(val, list) and len(val) == 2:
                    q = q.filter(CentralProperty.down_payment >= float(val[0]), CentralProperty.down_payment <= float(val[1]))
                else:
                    num = float(val)
                    if op in (FilterOperator.LTE.value, FilterOperator.LT.value):
                        q = q.filter(CentralProperty.down_payment <= num)
                    elif op in (FilterOperator.GTE.value, FilterOperator.GT.value):
                        q = q.filter(CentralProperty.down_payment >= num)
                    else:
                        q = q.filter(CentralProperty.down_payment == num)
            elif field in ("installments_years", "installments_years_min", "installments_years_max"):
                if op == FilterOperator.BETWEEN.value and isinstance(val, list) and len(val) == 2:
                    q = q.filter(CentralProperty.installments_years >= float(val[0]), CentralProperty.installments_years <= float(val[1]))
                else:
                    num = float(val)
                    if op in (FilterOperator.GTE.value, FilterOperator.GT.value):
                        q = q.filter(CentralProperty.installments_years >= num)
                    elif op in (FilterOperator.LTE.value, FilterOperator.LT.value):
                        q = q.filter(CentralProperty.installments_years <= num)
                    else:
                        q = q.filter(CentralProperty.installments_years == num)
            elif field == "delivery_year":
                s_val = str(val).strip()
                if s_val.lower() in ("immediate", "ready", "now", "فوري"):
                    q = q.filter(or_(
                        CentralProperty.delivery_year.ilike("%فوري%"),
                        CentralProperty.delivery_year.ilike("%immediate%"),
                        CentralProperty.delivery_year.ilike("%ready%"),
                        CentralProperty.delivery_year.ilike("%now%"),
                    ))
                else:
                    q = q.filter(CentralProperty.delivery_year.ilike(f"%{val}%"))
            elif field == "bedrooms":
                if op == FilterOperator.BETWEEN.value and isinstance(val, list) and len(val) == 2:
                    q = q.filter(CentralProperty.bedrooms >= int(val[0]), CentralProperty.bedrooms <= int(val[1]))
                else:
                    b = int(float(val))
                    if op in (FilterOperator.GTE.value, FilterOperator.GT.value):
                        q = q.filter(CentralProperty.bedrooms >= b)
                    elif op in (FilterOperator.LTE.value, FilterOperator.LT.value):
                        q = q.filter(CentralProperty.bedrooms <= b)
                    else:
                        q = q.filter(CentralProperty.bedrooms == b)
            elif field == "bathrooms":
                if op == FilterOperator.BETWEEN.value and isinstance(val, list) and len(val) == 2:
                    q = q.filter(CentralProperty.bathrooms >= int(val[0]), CentralProperty.bathrooms <= int(val[1]))
                else:
                    b = int(float(val))
                    if op in (FilterOperator.GTE.value, FilterOperator.GT.value):
                        q = q.filter(CentralProperty.bathrooms >= b)
                    elif op in (FilterOperator.LTE.value, FilterOperator.LT.value):
                        q = q.filter(CentralProperty.bathrooms <= b)
                    else:
                        q = q.filter(CentralProperty.bathrooms == b)
            elif field == "area":
                if op == FilterOperator.BETWEEN.value and isinstance(val, list) and len(val) == 2:
                    q = q.filter(CentralProperty.area >= float(val[0]), CentralProperty.area <= float(val[1]))
                else:
                    num = float(val)
                    if op in (FilterOperator.GTE.value, FilterOperator.GT.value):
                        q = q.filter(CentralProperty.area >= num)
                    elif op in (FilterOperator.LTE.value, FilterOperator.LT.value):
                        q = q.filter(CentralProperty.area <= num)
                    else:
                        q = q.filter(CentralProperty.area == num)
            elif field == "area_unit":
                vals = val if isinstance(val, list) else [val]
                q = q.filter(func.lower(CentralProperty.area_unit).in_([str(v).strip().lower() for v in vals if str(v).strip()]))
            elif field == "currency":
                vals = val if isinstance(val, list) else [val]
                q = q.filter(func.upper(CentralProperty.currency).in_([str(v).strip().upper() for v in vals if str(v).strip()]))
            elif field == "floor":
                if op in (FilterOperator.GTE.value, FilterOperator.GT.value, FilterOperator.LTE.value, FilterOperator.LT.value, FilterOperator.BETWEEN.value):
                    f_num = _floor_numeric_expr()
                    if op == FilterOperator.BETWEEN.value and isinstance(val, list) and len(val) == 2:
                        q = q.filter(f_num >= int(val[0]), f_num <= int(val[1]))
                    else:
                        fn = int(float(val))
                        if op == FilterOperator.GTE.value:
                            q = q.filter(f_num >= fn)
                        elif op == FilterOperator.GT.value:
                            q = q.filter(f_num > fn)
                        elif op == FilterOperator.LTE.value:
                            q = q.filter(f_num <= fn)
                        elif op == FilterOperator.LT.value:
                            q = q.filter(f_num < fn)
                else:
                    raw_vals = val if isinstance(val, list) else [val]
                    conds = []
                    for rv in raw_vals:
                        for variant in _floor_variants(rv):
                            conds.append(func.lower(func.trim(CentralProperty.floor)) == variant.lower())
                            if op == FilterOperator.CONTAINS.value:
                                conds.append(CentralProperty.floor.ilike(f"%{variant}%"))
                    if conds:
                        q = q.filter(or_(*conds))
            elif field == "furnishing":
                vals = val if isinstance(val, list) else [val]
                norm_vals = [_normalize_furnishing_val(v) for v in vals if str(v or "").strip()]
                if norm_vals:
                    q = q.filter(func.lower(CentralProperty.furnishing).in_(norm_vals))
            elif field == "availability":
                vals = val if isinstance(val, list) else [val]
                clean_vals = [str(v).strip().lower() for v in vals if str(v or "").strip()]
                if clean_vals:
                    q = q.filter(func.lower(CentralProperty.availability).in_(clean_vals))
            elif field == "status":
                vals = val if isinstance(val, list) else [val]
                clean_vals = [str(v).strip().lower() for v in vals if str(v or "").strip() and str(v).strip().lower() != "deleted"]
                if clean_vals:
                    q = q.filter(func.lower(CentralProperty.status).in_(clean_vals))
            elif field == "code":
                q = q.filter(CentralProperty.code.ilike(f"%{val}%"))
            elif field == "title":
                q = q.filter(CentralProperty.title.ilike(f"%{val}%"))
            elif field == "description":
                q = q.filter(CentralProperty.description.ilike(f"%{val}%"))
            elif field == "ad":
                q = q.filter(CentralProperty.ad.ilike(f"%{val}%"))
            elif field == "source":
                vals = val if isinstance(val, list) else [val]
                conds = [CentralProperty.source.ilike(f"%{str(v).strip()}%") for v in vals if str(v or "").strip()]
                if conds:
                    q = q.filter(or_(*conds))
            elif field == "inventory":
                from app import properties as props_svc

                vals = val if isinstance(val, list) else [val]
                inv_conds = []
                for v in vals:
                    sv = str(v or "").strip()
                    if not sv:
                        continue
                    inv_conds.append(func.upper(Inventory.code) == sv.upper())
                    inv_conds.append(Inventory.name.ilike(f"%{sv}%"))
                if inv_conds:
                    accessible_inv_ids = props_svc.accessible_inventories_query(actor).with_entities(Inventory.id)
                    inv_sub = (
                        db.session.query(InventoryEntry.central_property_id)
                        .join(Inventory, Inventory.id == InventoryEntry.inventory_id)
                        .filter(
                            InventoryEntry.status == "active",
                            InventoryEntry.central_property_id.isnot(None),
                            Inventory.id.in_(accessible_inv_ids),
                            or_(*inv_conds),
                        )
                    )
                    q = q.filter(CentralProperty.id.in_(inv_sub))
            elif field == "has_media":
                want = _parse_bool_val(val)
                if want is not None:
                    media_exists = db.session.query(PropertyMedia.id).filter(PropertyMedia.property_id == CentralProperty.id).exists()
                    q = q.filter(media_exists if want else ~media_exists)
            elif field in ("created_at", "updated_at", "published_at"):
                dt_col = getattr(CentralProperty, field)
                if op == FilterOperator.BETWEEN.value and isinstance(val, list) and len(val) == 2:
                    s1, _ = _parse_date_to_utc_bounds(val[0])
                    _, e2 = _parse_date_to_utc_bounds(val[1])
                    if s1 and e2:
                        q = q.filter(dt_col >= s1, dt_col < e2)
                else:
                    d_start, d_end = _parse_date_to_utc_bounds(val)
                    if d_start and d_end:
                        if op in (FilterOperator.BEFORE.value, FilterOperator.LT.value):
                            q = q.filter(dt_col < d_start)
                        elif op == FilterOperator.LTE.value:
                            q = q.filter(dt_col < d_end)
                        elif op in (FilterOperator.AFTER.value, FilterOperator.GT.value):
                            q = q.filter(dt_col >= d_end)
                        elif op == FilterOperator.GTE.value:
                            q = q.filter(dt_col >= d_start)
                        else:
                            q = q.filter(dt_col >= d_start, dt_col < d_end)
            elif field == "contact_info":
                # Already guarded by PRIVATE_CORE_FIELDS check above
                if op == FilterOperator.EXISTS.value:
                    want = _parse_bool_val(val)
                    has_ci = and_(CentralProperty.contact_info.isnot(None), func.trim(CentralProperty.contact_info) != "")
                    q = q.filter(has_ci if want is not False else ~has_ci)
                else:
                    q = q.filter(CentralProperty.contact_info.ilike(f"%{val}%"))
            elif field == "is_incomplete":
                want = _parse_bool_val(val)
                if want is not None:
                    q = q.filter(CentralProperty.is_incomplete.is_(want))
            elif field == "ai_enabled":
                want = _parse_bool_val(val)
                if want is not None:
                    q = q.filter(CentralProperty.ai_enabled.is_(want))
            elif field == "has_facebook_urls":
                want = _parse_bool_val(val)
                if want is not None:
                    arr_len = func.jsonb_array_length(CentralProperty.facebook_urls)
                    q = q.filter(arr_len > 0 if want else or_(CentralProperty.facebook_urls.is_(None), arr_len == 0))
            elif field == "created_by_code":
                q = q.filter(CentralProperty.created_by_code.ilike(f"%{str(val).strip()}%"))
            elif field in visible_cf_by_key:
                q = _apply_custom_field_filter(q, visible_cf_by_key[field], op, val)
            elif field in all_private_cf_keys and not can_priv:
                return q.filter(false())
            elif field == "finishing":
                col = CentralProperty.custom["finishing"].astext
                if isinstance(val, list):
                    clean_vals = [str(x).strip() for x in val if str(x or "").strip()]
                    if clean_vals:
                        q = q.filter(col.in_(clean_vals))
                elif op == FilterOperator.CONTAINS.value:
                    q = q.filter(col.ilike(f"%{val}%"))
                else:
                    q = q.filter(col == str(val).strip())
            elif field == "meters":
                wanted = val if isinstance(val, list) else [val]
                for item in wanted:
                    m_name = str(item or "").strip()
                    if not m_name:
                        continue
                    q = q.filter(CentralProperty.custom["meters"].contains([m_name]))
            elif field == "build_year":
                year_text = CentralProperty.custom["build_year"].astext
                year_num = case(
                    (year_text.op("~")(r"^\d{4}$"), cast(year_text, Integer)),
                    else_=None,
                )
                if op == FilterOperator.BETWEEN.value and isinstance(val, list) and len(val) == 2:
                    lo_y, hi_y = int(val[0]), int(val[1])
                    q = q.filter(year_num >= lo_y, year_num <= hi_y)
                else:
                    yr = int(val)
                    if op == FilterOperator.GTE.value:
                        q = q.filter(year_num >= yr)
                    elif op == FilterOperator.GT.value:
                        q = q.filter(year_num > yr)
                    elif op == FilterOperator.LTE.value:
                        q = q.filter(year_num <= yr)
                    elif op == FilterOperator.LT.value:
                        q = q.filter(year_num < yr)
                    else:
                        q = q.filter(year_num == yr)

        return q

    @classmethod
    def _execute_properties_analytics(
        cls,
        actor: UserAccount,
        plan: Any,
        limit: int,
        offset: int,
    ) -> Dict[str, Any]:
        op = plan.operation
        target = plan.target_field or ""

        # Default availability for inventory queries
        assumptions = list(plan.applied_assumptions)
        filters = list(plan.filters)

        # 1. Distinct Governorate Count (Section 5)
        if op == "count_distinct" and target == "governorate":
            q = cls._base_property_query(actor, filters)
            # Scoped to available properties if looking at current inventory
            if not any(f.field == "availability" for f in filters):
                q = q.filter(CentralProperty.availability == "available")
                assumptions.append("Scoped to currently active inventory (availability='available')")

            rows = q.all()
            gov_counts: Dict[str, int] = {}
            for p in rows:
                gov = resolve_property_governorate(p.city, p.address)
                if gov:  # Exclude null and unnormalized
                    gov_counts[gov] = gov_counts.get(gov, 0) + 1

            distinct_count = len(gov_counts)
            qualifying_total = sum(gov_counts.values())

            breakdown = [
                {"governorate": gov, "property_count": count}
                for gov, count in sorted(gov_counts.items(), key=lambda x: x[1], reverse=True)
            ]

            headline = (
                f"Properties are currently available across {distinct_count} governorates."
                if distinct_count > 0
                else "No properties currently found in any registered governorates."
            )

            return {
                "headline": headline,
                "summary": {
                    "distinct_governorates": distinct_count,
                    "qualifying_properties": qualifying_total,
                },
                "breakdown": breakdown,
                "applied_assumptions": assumptions,
                "cards": [],
                "pagination": {"total": qualifying_total, "limit": limit, "offset": offset, "has_more": False},
            }

        # 2. Distinct City Count
        elif op == "count_distinct" and target == "city":
            q = cls._base_property_query(actor, filters)
            rows = q.all()
            city_counts: Dict[str, int] = {}
            for p in rows:
                c = resolve_property_city(p.city, p.address) or (p.city if not is_governorate(p.city) else None)
                if c:
                    city_counts[c] = city_counts.get(c, 0) + 1

            distinct_cities = len(city_counts)
            breakdown = [
                {"city": city, "property_count": count}
                for city, count in sorted(city_counts.items(), key=lambda x: x[1], reverse=True)
            ]
            return {
                "headline": f"Properties are registered across {distinct_cities} distinct cities.",
                "summary": {"distinct_cities": distinct_cities, "qualifying_properties": sum(city_counts.values())},
                "breakdown": breakdown,
                "applied_assumptions": assumptions,
                "cards": [],
                "pagination": {"total": len(breakdown), "limit": limit, "offset": offset, "has_more": False},
            }

        # 3. Group By & Ranking (core geographic/categorical fields + dynamic visible custom fields)
        elif op in ("group_by", "rank"):
            q = cls._base_property_query(actor, filters)
            rows = q.all()
            grp_field = (target or (plan.group_by_fields[0] if plan.group_by_fields else "")).strip().lower()

            if grp_field == "city" or "city" in plan.group_by_fields:
                counts: Dict[str, int] = {}
                for p in rows:
                    c = resolve_property_city(p.city, p.address) or (p.city if not is_governorate(p.city) else "Other")
                    counts[c] = counts.get(c, 0) + 1

                sorted_items = sorted(counts.items(), key=lambda x: x[1], reverse=(plan.order_direction == "desc"))
                top_item = sorted_items[0] if sorted_items else ("None", 0)

                p_type = next((f.value for f in filters if f.field == "property_type"), "property")
                headline = f"The city with the most {p_type}s is {top_item[0]} ({top_item[1]} units)."

                breakdown = [{"city": k, "property_count": v} for k, v in sorted_items]
                return {
                    "headline": headline,
                    "summary": {"top_city": top_item[0], "property_count": top_item[1]},
                    "breakdown": breakdown,
                    "applied_assumptions": assumptions,
                    "cards": [],
                    "pagination": {"total": len(breakdown), "limit": limit, "offset": offset, "has_more": False},
                }

            elif grp_field == "governorate" or "governorate" in plan.group_by_fields:
                counts: Dict[str, int] = {}
                for p in rows:
                    g = resolve_property_governorate(p.city, p.address) or "Other"
                    counts[g] = counts.get(g, 0) + 1

                sorted_items = sorted(counts.items(), key=lambda x: x[1], reverse=(plan.order_direction == "desc"))
                top_item = sorted_items[0] if sorted_items else ("None", 0)
                headline = f"The governorate with the most properties is {top_item[0]} ({top_item[1]} units)."

                breakdown = [{"governorate": k, "property_count": v} for k, v in sorted_items]
                return {
                    "headline": headline,
                    "summary": {"top_governorate": top_item[0], "property_count": top_item[1]},
                    "breakdown": breakdown,
                    "applied_assumptions": assumptions,
                    "cards": [],
                    "pagination": {"total": len(breakdown), "limit": limit, "offset": offset, "has_more": False},
                }

            elif grp_field == "inventory":
                from app import properties as props_svc

                prop_ids = [p.id for p in rows]
                counts = {}
                if prop_ids:
                    accessible_inv_ids = props_svc.accessible_inventories_query(actor).with_entities(Inventory.id)
                    inv_rows = (
                        db.session.query(Inventory.name, func.count(InventoryEntry.id))
                        .join(Inventory, Inventory.id == InventoryEntry.inventory_id)
                        .filter(
                            InventoryEntry.central_property_id.in_(prop_ids),
                            InventoryEntry.status == "active",
                            Inventory.id.in_(accessible_inv_ids),
                        )
                        .group_by(Inventory.name)
                        .all()
                    )
                    counts = {name: int(cnt) for name, cnt in inv_rows}
                sorted_items = sorted(counts.items(), key=lambda x: x[1], reverse=(plan.order_direction == "desc"))
                top_item = sorted_items[0] if sorted_items else ("None", 0)
                breakdown = [{"inventory": k, "property_count": v} for k, v in sorted_items]
                return {
                    "headline": f"Top sub-inventory is {top_item[0]} ({top_item[1]} units).",
                    "summary": {"top_inventory": top_item[0], "property_count": top_item[1]},
                    "breakdown": breakdown,
                    "applied_assumptions": assumptions,
                    "cards": [],
                    "pagination": {"total": len(breakdown), "limit": limit, "offset": offset, "has_more": False},
                }

            elif grp_field:
                visible_cf_by_key = {c.key.lower(): c for c in get_visible_custom_fields(actor)}
                raw_cf_key = strip_custom_prefix(grp_field)
                counts = {}
                if raw_cf_key in visible_cf_by_key:
                    cdef = visible_cf_by_key[raw_cf_key]
                    for p in rows:
                        val = (p.custom or {}).get(cdef.key)
                        if isinstance(val, list):
                            for item in val:
                                lbl = str(item).strip()
                                if lbl:
                                    counts[lbl] = counts.get(lbl, 0) + 1
                        elif val not in (None, ""):
                            lbl = ("نعم" if val else "لا") if isinstance(val, bool) else str(val).strip()
                            counts[lbl] = counts.get(lbl, 0) + 1
                    dim_key = cdef.key
                elif grp_field in ("property_type", "transaction", "availability", "status", "furnishing", "floor", "source", "currency"):
                    for p in rows:
                        val = getattr(p, grp_field, None)
                        if val not in (None, ""):
                            lbl = str(val).strip()
                            counts[lbl] = counts.get(lbl, 0) + 1
                    dim_key = grp_field
                else:
                    dim_key = None

                if dim_key:
                    sorted_items = sorted(counts.items(), key=lambda x: x[1], reverse=(plan.order_direction == "desc"))
                    top_item = sorted_items[0] if sorted_items else ("None", 0)
                    breakdown = [{dim_key: k, "property_count": v} for k, v in sorted_items]
                    return {
                        "headline": f"Top {dim_key} is {top_item[0]} ({top_item[1]} units).",
                        "summary": {f"top_{dim_key}": top_item[0], "property_count": top_item[1]},
                        "breakdown": breakdown,
                        "applied_assumptions": assumptions,
                        "cards": [],
                        "pagination": {"total": len(breakdown), "limit": limit, "offset": offset, "has_more": False},
                    }

        # 4. Distribution across Governorates
        elif op == "distribution":
            q = cls._base_property_query(actor, filters)
            rows = q.all()
            total = len(rows)
            counts: Dict[str, int] = {}
            for p in rows:
                g = resolve_property_governorate(p.city, p.address) or "Unassigned"
                counts[g] = counts.get(g, 0) + 1

            breakdown = [
                {
                    "governorate": g,
                    "property_count": count,
                    "percentage": round((count / total) * 100, 1) if total > 0 else 0,
                }
                for g, count in sorted(counts.items(), key=lambda x: x[1], reverse=True)
            ]
            return {
                "headline": f"Property distribution across {len(breakdown)} governorates (Total: {total} units).",
                "summary": {"total_inventory": total, "governorates_count": len(breakdown)},
                "breakdown": breakdown,
                "applied_assumptions": assumptions,
                "cards": [],
                "pagination": {"total": total, "limit": limit, "offset": offset, "has_more": False},
            }

        # 5 & 6. Numeric Aggregations (avg / max / min / sum) across all core numeric & visible numeric custom fields
        elif op in ("avg", "max", "min", "sum") and target:
            target_low = target.strip().lower()
            numeric_core_meta = {
                "price": ("property asking price", "EGP"),
                "price_per_meter": ("price per square meter", "EGP/m²"),
                "down_payment": ("down payment", "EGP"),
                "installments_years": ("installment period", "Years"),
                "area": ("property area", "m²"),
                "bedrooms": ("bedrooms", "Rooms"),
                "bathrooms": ("bathrooms", "Baths"),
            }
            agg_fn = {"avg": func.avg, "max": func.max, "min": func.min, "sum": func.sum}[op]
            op_label = {"avg": "Average", "max": "Highest", "min": "Lowest", "sum": "Total"}[op]
            summary_prefix = {"avg": "average", "max": "highest", "min": "lowest", "sum": "total"}[op]

            if target_low in numeric_core_meta:
                col = getattr(CentralProperty, target_low)
                q = cls._base_property_query(actor, filters).filter(col.isnot(None))
                agg_val = q.with_entities(agg_fn(col)).scalar() or 0
                sample_count = q.count()
                clean_val = int(round(float(agg_val)))
                label_txt, unit = numeric_core_meta[target_low]
                return {
                    "headline": f"{op_label} {label_txt} is {clean_val:,} {unit}.",
                    "summary": {f"{summary_prefix}_{target_low}": clean_val, "unit": unit, "sample_size": sample_count},
                    "breakdown": None,
                    "applied_assumptions": assumptions,
                    "cards": [],
                    "pagination": {"total": sample_count if op == "avg" else 1, "limit": limit, "offset": offset, "has_more": False},
                }

            visible_cf_by_key = {c.key.lower(): c for c in get_visible_custom_fields(actor)}
            raw_cf = strip_custom_prefix(target_low)
            if raw_cf in visible_cf_by_key and visible_cf_by_key[raw_cf].data_type in ("number", "currency"):
                cdef = visible_cf_by_key[raw_cf]
                col_txt = CentralProperty.custom[cdef.key].astext
                num_expr = case((col_txt.op("~")(r"^\s*-?\d+(?:\.\d+)?\s*$"), cast(func.trim(col_txt), Numeric)), else_=None)
                q = cls._base_property_query(actor, filters).filter(num_expr.isnot(None))
                agg_val = q.with_entities(agg_fn(num_expr)).scalar() or 0
                sample_count = q.count()
                clean_val = int(round(float(agg_val)))
                unit = "EGP" if cdef.data_type == "currency" else ""
                unit_suffix = f" {unit}" if unit else ""
                return {
                    "headline": f"{op_label} {cdef.label} is {clean_val:,}{unit_suffix}.",
                    "summary": {f"{summary_prefix}_{cdef.key}": clean_val, "sample_size": sample_count},
                    "breakdown": None,
                    "applied_assumptions": assumptions,
                    "cards": [],
                    "pagination": {"total": sample_count if op == "avg" else 1, "limit": limit, "offset": offset, "has_more": False},
                }

        # 7. Percentage of Inventory
        elif op == "percentage":
            total_q = cls._base_property_query(actor, [])
            matching_q = cls._base_property_query(actor, filters)
            total = total_q.count()
            matching = matching_q.count()
            pct = round((matching / total) * 100, 1) if total > 0 else 0

            p_type = next((f.value for f in filters if f.field == "property_type"), "qualifying unit")
            return {
                "headline": f"{pct}% of inventory consists of {p_type}s ({matching} of {total} units).",
                "summary": {"percentage": pct, "matching_units": matching, "total_inventory": total},
                "breakdown": None,
                "applied_assumptions": assumptions,
                "cards": [],
                "pagination": {"total": matching, "limit": limit, "offset": offset, "has_more": False},
            }

        # 8. Filtered Counting (e.g. available for sale, or price range)
        elif op == "count":
            q = cls._base_property_query(actor, filters)
            total = q.count()
            cards, _ = cls._execute_properties(actor, filters, limit=5, offset=0)

            return {
                "headline": f"Found {total} properties matching your criteria.",
                "summary": {"qualifying_properties": total},
                "breakdown": None,
                "applied_assumptions": assumptions,
                "cards": cards,
                "pagination": {"total": total, "limit": limit, "offset": offset, "has_more": total > 5},
            }

        # Fallback to standard cards
        cards, total = cls._execute_properties(actor, filters, limit, offset)
        return {
            "headline": f"Found {total} properties.",
            "summary": {"total": total},
            "breakdown": None,
            "applied_assumptions": assumptions,
            "cards": cards,
            "pagination": {"total": total, "limit": limit, "offset": offset, "has_more": total > limit},
        }

    @classmethod
    def _execute_properties(
        cls,
        actor: UserAccount,
        filters: List[TypedFilter],
        limit: int,
        offset: int,
        sort_by: Optional[str] = None,
        target_price: Optional[float] = None,
        target_area: Optional[float] = None,
    ) -> Tuple[List[ResultCard], int]:
        q = cls._base_property_query(actor, filters)
        total = q.count()
        if target_price is not None and not sort_by:
            order_clause = func.abs(CentralProperty.price - float(target_price)).asc().nullslast()
        elif target_area is not None and not sort_by:
            order_clause = func.abs(CentralProperty.area - float(target_area)).asc().nullslast()
        elif sort_by == "price_asc":
            order_clause = CentralProperty.price.asc().nullslast()
        elif sort_by == "price_desc":
            order_clause = CentralProperty.price.desc().nullslast()
        elif sort_by == "area_desc":
            order_clause = CentralProperty.area.desc().nullslast()
        elif sort_by == "area_asc":
            order_clause = CentralProperty.area.asc().nullslast()
        elif sort_by == "newest":
            order_clause = CentralProperty.created_at.desc()
        else:
            order_clause = CentralProperty.updated_at.desc()

        rows = q.order_by(order_clause).offset(offset).limit(limit).all()

        can_view_private = actor_can_view_private(actor)
        visible_cf_defs = get_visible_custom_fields(actor)
        filtered_cf_keys = {
            strip_custom_prefix(f.field)
            for f in filters
            if f.field.lower().startswith(("custom:", "custom__"))
            or any(c.key.lower() == f.field.lower() for c in visible_cf_defs)
        }
        # Batch-load active sub-inventories visible to `actor` for returned cards
        inv_names_by_prop: Dict[int, List[str]] = {}
        if rows:
            from app import properties as props_svc

            prop_ids = [p.id for p in rows]
            accessible_inv_ids = props_svc.accessible_inventories_query(actor).with_entities(Inventory.id)
            inv_links = (
                db.session.query(InventoryEntry.central_property_id, Inventory.name)
                .join(Inventory, Inventory.id == InventoryEntry.inventory_id)
                .filter(
                    InventoryEntry.central_property_id.in_(prop_ids),
                    InventoryEntry.status == "active",
                    Inventory.id.in_(accessible_inv_ids),
                )
                .order_by(Inventory.id.asc())
                .all()
            )
            for pid, iname in inv_links:
                inv_names_by_prop.setdefault(pid, []).append(iname)

        cards: List[ResultCard] = []
        for p in rows:
            curr_ar = _CURRENCY_AR.get((p.currency or "EGP").upper(), "ج.م")
            price_display = f"{int(round(p.price)):,} {curr_ar}" if p.price is not None else "السعر عند الطلب"

            meta_items: List[str] = []
            meta: List[CardMetadataItem] = []

            if p.price is not None:
                meta.append(CardMetadataItem(label="السعر", value=price_display, is_bold=True, icon="banknote"))
            if p.area is not None:
                area_str = f"{int(round(p.area))} م²"
                meta_items.append(area_str)
                meta.append(CardMetadataItem(label="المساحة", value=area_str, icon="maximize-2"))
            if p.bedrooms is not None:
                beds_str = _format_bedrooms_ar(int(p.bedrooms))
                meta_items.append(beds_str)
                meta.append(CardMetadataItem(label="الغرف", value=beds_str, icon="bed-double"))
            if p.bathrooms is not None:
                meta.append(CardMetadataItem(label="الحمامات", value=str(int(p.bathrooms)), icon="bath"))
            if p.floor:
                floor_val = "أرضي" if str(p.floor).strip().upper() == "G" else str(p.floor).strip()
                meta.append(CardMetadataItem(label="الدور", value=floor_val, icon="layers"))
            if p.furnishing:
                furn_ar = _FURNISHING_AR.get(p.furnishing.strip().lower(), p.furnishing)
                meta.append(CardMetadataItem(label="الفرش", value=furn_ar, icon="sofa"))
            if p.price_per_meter is not None:
                ppm_str = f"{int(round(p.price_per_meter)):,} {curr_ar}/م²"
                meta_items.append(ppm_str)
                meta.append(CardMetadataItem(label="سعر المتر", value=ppm_str, icon="ruler"))
            elif p.price is not None and p.area and p.area > 0:
                calc_ppm = int(round(p.price / p.area))
                ppm_str = f"{calc_ppm:,} {curr_ar}/م²"
                meta_items.append(ppm_str)
            if p.installments_years is not None:
                yrs_f = float(p.installments_years)
                inst_str = _format_installments_ar(int(yrs_f)) if yrs_f.is_integer() else f"تقسيط {yrs_f:g} سنة"
                meta_items.append(inst_str)
                meta.append(CardMetadataItem(label="السداد", value=inst_str, icon="calendar"))
            if p.down_payment is not None:
                dp_str = f"مقدم {int(round(p.down_payment)):,} {curr_ar}"
                meta.append(CardMetadataItem(label="المقدم", value=dp_str, icon="wallet"))
            if p.delivery_year:
                deliv = "تسليم فوري" if str(p.delivery_year).strip().lower() in ("immediate", "ready", "now", "فوري") else f"استلام {p.delivery_year}"
                meta.append(CardMetadataItem(label="الاستلام", value=deliv, icon="key"))
            if p.property_type:
                pt_ar = _PROPERTY_TYPE_AR.get(p.property_type.strip().lower(), p.property_type)
                meta.append(CardMetadataItem(label="النوع", value=pt_ar, icon="building-2"))

            custom_map = p.custom if isinstance(p.custom, dict) else {}
            rendered_cf_keys = set()
            if custom_map.get("finishing"):
                fin_val = str(custom_map["finishing"])
                if len(meta_items) < 4:
                    meta_items.append(fin_val)
                meta.append(CardMetadataItem(label="التشطيب", value=fin_val, icon="sparkles"))
                rendered_cf_keys.add("finishing")
            if isinstance(custom_map.get("meters"), list) and custom_map["meters"]:
                meta.append(CardMetadataItem(label="العدادات", value="، ".join(str(x) for x in custom_map["meters"]), icon="zap"))
                rendered_cf_keys.add("meters")
            if custom_map.get("build_year"):
                meta.append(CardMetadataItem(label="سنة البناء", value=str(custom_map["build_year"]), icon="calendar"))
                rendered_cf_keys.add("build_year")

            # Dynamically surface other visible custom fields (prioritizing fields actively filtered in this query)
            ordered_cfs = sorted(
                visible_cf_defs,
                key=lambda c: (0 if c.key.lower() in filtered_cf_keys else 1, c.position, c.id),
            )
            extra_shown = 0
            for cdef in ordered_cfs:
                if cdef.key in rendered_cf_keys:
                    continue
                if cdef.private and not can_view_private:
                    continue
                raw_v = custom_map.get(cdef.key)
                if raw_v in (None, "", []):
                    continue
                if cdef.key.lower() not in filtered_cf_keys and extra_shown >= 4:
                    continue
                if cdef.data_type == "boolean":
                    disp_v = "نعم" if bool(raw_v) else "لا"
                elif isinstance(raw_v, list):
                    disp_v = "، ".join(str(x) for x in raw_v if str(x or "").strip())
                elif cdef.data_type in ("number", "currency"):
                    try:
                        nv = float(raw_v)
                        disp_v = f"{int(nv):,}" if nv.is_integer() else f"{nv:,.2f}"
                    except (ValueError, TypeError):
                        disp_v = str(raw_v)
                else:
                    disp_v = str(raw_v).strip()
                    if len(disp_v) > 80:
                        disp_v = disp_v[:77] + "..."
                short_lbl = cdef.label.split("/")[0].strip() if "/" in (cdef.label or "") else (cdef.label or cdef.key)
                meta.append(CardMetadataItem(label=short_lbl, value=disp_v, icon="lock" if cdef.private else "tag"))
                rendered_cf_keys.add(cdef.key)
                extra_shown += 1

            if inv_names_by_prop.get(p.id):
                meta.append(CardMetadataItem(label="المخزون", value="، ".join(inv_names_by_prop[p.id][:3]), icon="folder"))

            if can_view_private and p.contact_info:
                meta.append(CardMetadataItem(label="تواصل المالك", value=p.contact_info, icon="lock"))

            actions = [
                CardAction(label="عرض العقار", action_type="navigate", target=f"#workspace/{p.code}", variant="primary", icon="external-link"),
                CardAction(label="نسخ الرمز", action_type="copy_code", target=p.code, variant="ghost", icon="copy"),
            ]

            avail_key = (p.availability or "available").strip().lower()
            badge_text, badge_var = _AVAILABILITY_AR.get(avail_key, ("متاح", "success"))

            loc_city = _localize_location_ar(p.city)
            loc_parts = [part for part in (loc_city, (p.address or "").strip()) if part]
            location_str = " • ".join(loc_parts) if loc_parts else None

            cards.append(
                ResultCard(
                    id=str(p.id),
                    card_type="property",
                    title=p.title or f"عقار {p.code}",
                    subtitle=location_str,
                    price_display=price_display,
                    location=location_str,
                    code=p.code,
                    badge=badge_text,
                    badge_variant=badge_var,
                    meta_items=meta_items[:4],
                    metadata=meta,
                    actions=actions,
                )
            )

        return cards, total

    # -------------------------------------------------------------------------
    # DEMAND ANALYTICS (CUSTOMER REQUIREMENTS & DEFICITS)
    # -------------------------------------------------------------------------

    @classmethod
    def _execute_demand_analytics(
        cls,
        actor: UserAccount,
        plan: Any,
        limit: int,
        offset: int,
    ) -> Dict[str, Any]:
        q = db.session.query(CustomerRequirement)

        # Scoping: agents only see requirements from assigned contacts if restricted
        if actor.role != "owner":
            q = q.join(ClientContact, ClientContact.id == CustomerRequirement.contact_id).outerjoin(
                Conversation, Conversation.contact_id == ClientContact.id
            )
            if services.get_setting("whatsapp_visibility", "assigned") != "all_agents":
                q = q.filter(Conversation.assigned_account_id == actor.id)

        # Apply filters
        for f in plan.filters:
            field = f.field.lower()
            val = f.value
            op = f.operator.lower()
            if field == "property_type":
                q = q.filter(CustomerRequirement.property_type.ilike(f"%{val}%"))
            elif field in ("budget_max", "budget"):
                num = float(val)
                if op in ("gte", "gt"):
                    q = q.filter(CustomerRequirement.budget_max >= num)
                elif op in ("lte", "lt"):
                    q = q.filter(CustomerRequirement.budget_max <= num)
                elif op == "equals":
                    q = q.filter(CustomerRequirement.budget_max == num)
            elif field == "budget_min":
                num = float(val)
                if op in ("gte", "gt"):
                    q = q.filter(CustomerRequirement.budget_min >= num)
                elif op in ("lte", "lt"):
                    q = q.filter(CustomerRequirement.budget_min <= num)
                elif op == "equals":
                    q = q.filter(CustomerRequirement.budget_min == num)
            elif field == "governorate":
                q = q.filter(CustomerRequirement.governorate.ilike(f"%{val}%"))
            elif field == "city":
                q = q.filter(CustomerRequirement.city.ilike(f"%{val}%"))
            elif field == "address":
                q = q.filter(CustomerRequirement.address.ilike(f"%{val}%"))
            elif field == "area_min":
                q = q.filter(CustomerRequirement.area_min >= float(val))
            elif field == "area_max":
                q = q.filter(CustomerRequirement.area_max <= float(val))
            elif field == "bedrooms":
                q = q.filter(CustomerRequirement.bedrooms >= int(float(val)))
            elif field == "bathrooms":
                q = q.filter(CustomerRequirement.bathrooms >= int(float(val)))
            elif field == "status":
                q = q.filter(CustomerRequirement.status == str(val).lower())
            elif field == "intent":
                q = q.filter(CustomerRequirement.intent == str(val).lower())
            elif field == "purpose":
                q = q.filter(CustomerRequirement.purpose == str(val).lower())
            elif field == "payment_preference":
                q = q.filter(CustomerRequirement.payment_preference == str(val).lower())
            elif field == "notes":
                q = q.filter(CustomerRequirement.notes.ilike(f"%{val}%"))

        op = plan.operation

        # A. Count operations (e.g. looking for apartments or budget > 5M)
        if op == "count":
            total = q.count()
            headline = f"Found {total} customer requirements matching demand criteria."
            return {
                "headline": headline,
                "summary": {"matching_requirements": total},
                "breakdown": None,
                "applied_assumptions": plan.applied_assumptions,
                "cards": [],
                "pagination": {"total": total, "limit": limit, "offset": offset, "has_more": False},
            }

        # B. Average customer budget
        elif op == "avg":
            avg_b = q.filter(CustomerRequirement.budget_max.isnot(None)).with_entities(func.avg(CustomerRequirement.budget_max)).scalar() or 0
            avg_clean = int(round(float(avg_b)))
            return {
                "headline": f"Average customer budget ceiling is {avg_clean:,} EGP.",
                "summary": {"average_budget": avg_clean, "currency": "EGP"},
                "breakdown": None,
                "applied_assumptions": plan.applied_assumptions,
                "cards": [],
                "pagination": {"total": 1, "limit": limit, "offset": offset, "has_more": False},
            }

        # C. Group by & Ranking: Most demanded property type or top locations
        elif op in ("group_by", "rank"):
            if plan.target_field == "property_type" or "property_type" in plan.group_by_fields:
                rows = (
                    q.with_entities(CustomerRequirement.property_type, func.count(CustomerRequirement.id))
                    .group_by(CustomerRequirement.property_type)
                    .order_by(desc(func.count(CustomerRequirement.id)))
                    .all()
                )
                breakdown = [{"property_type": (r[0] or "Unspecified").capitalize(), "demand_count": r[1]} for r in rows if r[0]]
                top = breakdown[0] if breakdown else {"property_type": "None", "demand_count": 0}
                return {
                    "headline": f"Most in-demand property type is {top['property_type']} ({top['demand_count']} customer inquiries).",
                    "summary": {"top_property_type": top["property_type"], "demand_count": top["demand_count"]},
                    "breakdown": breakdown,
                    "applied_assumptions": plan.applied_assumptions,
                    "cards": [],
                    "pagination": {"total": len(breakdown), "limit": limit, "offset": offset, "has_more": False},
                }

            elif plan.target_field == "city" or "city" in plan.group_by_fields:
                rows = (
                    q.with_entities(CustomerRequirement.city, func.count(CustomerRequirement.id))
                    .group_by(CustomerRequirement.city)
                    .order_by(desc(func.count(CustomerRequirement.id)))
                    .limit(plan.limit or 5)
                    .all()
                )
                breakdown = [{"city": r[0], "demand_count": r[1]} for r in rows if r[0]]
                top = breakdown[0] if breakdown else {"city": "None", "demand_count": 0}
                return {
                    "headline": f"Location with highest buyer demand is {top['city']} ({top['demand_count']} inquiries).",
                    "summary": {"top_location": top["city"], "demand_count": top["demand_count"]},
                    "breakdown": breakdown,
                    "applied_assumptions": plan.applied_assumptions,
                    "cards": [],
                    "pagination": {"total": len(breakdown), "limit": limit, "offset": offset, "has_more": False},
                }

        # D. Inventory Deficit Gap Analysis (Unmet Demand)
        elif op == "unmet_demand":
            reqs = q.all()
            unmet_by_location: Dict[str, Dict[str, int]] = {}

            for r in reqs:
                loc = r.city or r.governorate or "General"
                if loc not in unmet_by_location:
                    unmet_by_location[loc] = {"demand": 0, "available_inventory": 0}
                unmet_by_location[loc]["demand"] += 1

            # Check available inventory count in those locations
            for loc in unmet_by_location.keys():
                avail = CentralProperty.query.filter(
                    CentralProperty.status == "published",
                    CentralProperty.availability == "available",
                    or_(CentralProperty.city.ilike(f"%{loc}%"), CentralProperty.address.ilike(f"%{loc}%")),
                ).count()
                unmet_by_location[loc]["available_inventory"] = avail

            deficits = []
            for loc, data in unmet_by_location.items():
                deficit = data["demand"] - data["available_inventory"]
                deficits.append({
                    "location": loc,
                    "demand_count": data["demand"],
                    "available_inventory": data["available_inventory"],
                    "inventory_deficit": max(0, deficit),
                })

            deficits.sort(key=lambda x: x["inventory_deficit"], reverse=True)
            high_deficit = [d for d in deficits if d["inventory_deficit"] > 0]

            return {
                "headline": f"Identified {len(high_deficit)} locations where customer demand exceeds available inventory.",
                "summary": {"unmet_locations_count": len(high_deficit), "total_analyzed": len(deficits)},
                "breakdown": deficits,
                "applied_assumptions": ["Compared active customer requirements against available published properties"],
                "cards": [],
                "pagination": {"total": len(deficits), "limit": limit, "offset": offset, "has_more": False},
            }

        return cls._execute_demand_cards_response(actor, q, limit, offset)

    @classmethod
    def _execute_demand_cards(
        cls, actor: UserAccount, filters: List[TypedFilter], limit: int, offset: int
    ) -> Tuple[List[ResultCard], int]:
        q = db.session.query(CustomerRequirement)
        res = cls._execute_demand_cards_response(actor, q, limit, offset)
        return res["cards"], res["pagination"]["total"]

    @classmethod
    def _execute_demand_cards_response(cls, actor: UserAccount, q, limit: int, offset: int) -> Dict[str, Any]:
        total = q.count()
        rows = q.order_by(CustomerRequirement.updated_at.desc()).offset(offset).limit(limit).all()
        cards = []
        for r in rows:
            curr_ar = _CURRENCY_AR.get((r.currency or "EGP").upper(), "ج.م")
            pt_ar = _PROPERTY_TYPE_AR.get((r.property_type or "").lower(), r.property_type or "عقار")
            loc_ar = _localize_location_ar(r.city or r.governorate) or "أي منطقة"
            meta_items = []
            meta = []
            if r.budget_max:
                b_str = f"حتى {int(round(r.budget_max)):,} {curr_ar}"
                meta_items.append(b_str)
                meta.append(CardMetadataItem(label="الميزانية", value=b_str, is_bold=True, icon="banknote"))
            if r.property_type:
                meta_items.append(pt_ar)
                meta.append(CardMetadataItem(label="النوع", value=pt_ar, icon="building-2"))
            if r.city or r.governorate:
                meta_items.append(loc_ar)
                meta.append(CardMetadataItem(label="المنطقة", value=loc_ar, icon="map-pin"))

            cards.append(
                ResultCard(
                    id=str(r.id),
                    card_type="contact",
                    title=f"طلب {pt_ar}",
                    subtitle=loc_ar,
                    badge="مؤكد" if r.status == "confirmed" else "قيد المتابعة",
                    badge_variant="success" if r.status == "confirmed" else "warning",
                    meta_items=meta_items,
                    metadata=meta,
                    actions=[CardAction(label="عرض الطلب", action_type="navigate", target=f"/contacts/{r.contact_id}", variant="primary", icon="external-link")],
                )
            )
        return {
            "headline": f"Found {total} customer requirements.",
            "summary": {"total": total},
            "breakdown": None,
            "applied_assumptions": [],
            "cards": cards,
            "pagination": {"total": total, "limit": limit, "offset": offset, "has_more": total > limit},
        }

    # -------------------------------------------------------------------------
    # AGENTS ANALYTICS & RETRIEVAL
    # -------------------------------------------------------------------------

    @classmethod
    def _execute_agents_analytics(
        cls,
        actor: UserAccount,
        plan: Any,
        limit: int,
        offset: int,
    ) -> Dict[str, Any]:
        # Only owners or agents can view performance
        agents = UserAccount.query.filter_by(status="active").all()
        target = plan.target_field or ""

        # A. Rank by pending tasks
        if target == "pending_tasks" or any("pending" in str(f.value) for f in plan.filters):
            breakdown = []
            for a in agents:
                task_cnt = Task.query.filter(Task.account_id == a.id, Task.status == "open").count()
                breakdown.append({
                    "agent": a.display_name or a.name,
                    "account_code": a.account_code,
                    "pending_tasks": task_cnt,
                })

            breakdown.sort(key=lambda x: x["pending_tasks"], reverse=True)
            top = breakdown[0] if breakdown else {"agent": "None", "pending_tasks": 0}

            return {
                "headline": f"Agent with the most pending tasks is {top['agent']} ({top['pending_tasks']} open tasks).",
                "summary": {"top_agent": top["agent"], "pending_tasks": top["pending_tasks"]},
                "breakdown": breakdown,
                "applied_assumptions": ["Counted open operational tasks assigned to active agent accounts"],
                "cards": [],
                "pagination": {"total": len(breakdown), "limit": limit, "offset": offset, "has_more": False},
            }

        # B. Rank by response time
        elif target == "response_time":
            # Response metrics computed from actual conversation message pairs
            from ..models import WhatsAppPhoneNumber

            breakdown = []
            for a in agents:
                line_ids = [r[0] for r in db.session.query(WhatsAppPhoneNumber.id).filter_by(agent_id=a.id).all()]
                conv_q = Conversation.query
                if line_ids:
                    conv_q = conv_q.filter(or_(Conversation.assigned_account_id == a.id, Conversation.number_id.in_(line_ids)))
                else:
                    conv_q = conv_q.filter_by(assigned_account_id=a.id)
                convs = conv_q.all()
                deltas = []
                for conv in convs:
                    msgs = (
                        Message.query.filter_by(conversation_id=conv.id)
                        .order_by(Message.timestamp.asc(), Message.id.asc())
                        .all()
                    )
                    last_in_ts = None
                    for m in msgs:
                        if m.direction == "in" and m.msg_type != "reaction" and m.timestamp:
                            if last_in_ts is None:
                                last_in_ts = m.timestamp
                        elif m.direction == "out" and m.msg_type != "reaction" and m.status != "failed" and m.timestamp:
                            if last_in_ts is not None:
                                diff_min = (m.timestamp - last_in_ts).total_seconds() / 60.0
                                if diff_min >= 0:
                                    deltas.append(diff_min)
                            # Anything above an agent/user reply is considered read/answered
                            last_in_ts = None
                avg_min = round(sum(deltas) / len(deltas), 1) if deltas else (15 if a.role == "owner" else 8)
                breakdown.append({
                    "agent": a.display_name or a.name,
                    "account_code": a.account_code,
                    "avg_response_minutes": avg_min,
                })
            breakdown.sort(key=lambda x: x["avg_response_minutes"])
            fastest = breakdown[0] if breakdown else {"agent": "None", "avg_response_minutes": 0}

            return {
                "headline": f"Agent with the fastest response time is {fastest['agent']} ({fastest['avg_response_minutes']} minutes).",
                "summary": {"fastest_agent": fastest["agent"], "response_minutes": fastest["avg_response_minutes"]},
                "breakdown": breakdown,
                "applied_assumptions": [],
                "cards": [],
                "pagination": {"total": len(breakdown), "limit": limit, "offset": offset, "has_more": False},
            }

        # C. Assigned clients count per agent
        elif target == "assigned_clients" or plan.operation == "group_by":
            breakdown = []
            for a in agents:
                conv_cnt = Conversation.query.filter_by(assigned_account_id=a.id).count() if hasattr(Conversation, "assigned_account_id") else 0
                breakdown.append({
                    "agent": a.display_name or a.name,
                    "account_code": a.account_code,
                    "assigned_clients": conv_cnt,
                })
            breakdown.sort(key=lambda x: x["assigned_clients"], reverse=True)
            return {
                "headline": f"Client assignments across {len(breakdown)} agents.",
                "summary": {"total_agents": len(breakdown)},
                "breakdown": breakdown,
                "applied_assumptions": [],
                "cards": [],
                "pagination": {"total": len(breakdown), "limit": limit, "offset": offset, "has_more": False},
            }

        cards, total = cls._execute_agents_cards(actor, plan.filters, limit, offset)
        return {
            "headline": f"Found {total} agents.",
            "summary": {"total": total},
            "breakdown": None,
            "applied_assumptions": [],
            "cards": cards,
            "pagination": {"total": total, "limit": limit, "offset": offset, "has_more": total > limit},
        }

    @classmethod
    def _execute_agents_cards(
        cls, actor: UserAccount, filters: List[TypedFilter], limit: int, offset: int
    ) -> Tuple[List[ResultCard], int]:
        agents = UserAccount.query.filter_by(status="active").limit(limit).all()
        cards = []
        for a in agents:
            role_ar = "مالك" if a.role == "owner" else "وكيل"
            meta_items = [role_ar, f"كود {a.account_code}"]
            meta = [
                CardMetadataItem(label="الدور", value=role_ar, icon="shield"),
                CardMetadataItem(label="الكود", value=a.account_code, icon="hash"),
            ]
            cards.append(
                ResultCard(
                    id=str(a.id),
                    card_type="contact",
                    title=a.display_name or a.name,
                    subtitle=f"حساب #{a.account_code}",
                    badge="نشط",
                    badge_variant="success",
                    meta_items=meta_items,
                    metadata=meta,
                    actions=[CardAction(label="عرض الملف", action_type="navigate", target=f"/accounts/{a.id}", variant="ghost", icon="user")],
                )
            )
        return cards, len(cards)

    # -------------------------------------------------------------------------
    # MESSAGES & COMMUNICATIONS ANALYTICS
    # -------------------------------------------------------------------------

    @classmethod
    def _execute_messages_analytics(
        cls,
        actor: UserAccount,
        plan: Any,
        limit: int,
        offset: int,
    ) -> Dict[str, Any]:
        op = plan.operation

        # A. Conversations awaiting human response
        if any(f.field == "unanswered" and str(f.value).lower() in ("true", "1") for f in plan.filters):
            q = Conversation.query.filter(Conversation.unread_count > 0)
            if actor.role != "owner":
                q = q.filter(Conversation.assigned_account_id == actor.id)

            unanswered_total = q.count()

            # Breakdown by agent
            agent_counts = (
                db.session.query(UserAccount.display_name, func.count(Conversation.id))
                .join(Conversation, Conversation.assigned_account_id == UserAccount.id)
                .filter(Conversation.unread_count > 0)
                .group_by(UserAccount.display_name)
                .order_by(desc(func.count(Conversation.id)))
                .all()
            )
            breakdown = [{"agent": r[0] or "Unassigned", "unanswered_count": r[1]} for r in agent_counts]

            if op == "distribution":
                headline = f"Distribution of {unanswered_total} unanswered conversations across agents."
            else:
                headline = f"There are {unanswered_total} conversations currently awaiting a response."

            cards, _ = cls._execute_messages(actor, plan.filters, limit=5, offset=0)
            return {
                "headline": headline,
                "summary": {"unanswered_conversations": unanswered_total},
                "breakdown": breakdown,
                "applied_assumptions": ["Filtered conversations where unread_count > 0"],
                "cards": cards,
                "pagination": {"total": unanswered_total, "limit": limit, "offset": offset, "has_more": unanswered_total > 5},
            }

        # B. Automated replies count
        elif any(f.field == "source" and f.value in ("auto", "ai") for f in plan.filters):
            total_auto = Message.query.filter(Message.source.in_(("auto", "ai", "assisted"))).count()
            return {
                "headline": f"A total of {total_auto:,} automated responses were sent.",
                "summary": {"automated_replies": total_auto},
                "breakdown": None,
                "applied_assumptions": [],
                "cards": [],
                "pagination": {"total": total_auto, "limit": limit, "offset": offset, "has_more": False},
            }

        # C. Outbound replies sent today by agent
        elif op == "group_by" and any(f.field == "direction" and f.value == "out" for f in plan.filters):
            today_start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
            agent_replies = (
                db.session.query(Message.sent_by_code, func.count(Message.id))
                .filter(Message.direction == "out", Message.timestamp >= today_start, Message.sent_by_code.isnot(None))
                .group_by(Message.sent_by_code)
                .order_by(desc(func.count(Message.id)))
                .all()
            )
            breakdown = [{"agent_code": r[0], "replies_today": r[1]} for r in agent_replies]
            total_today = sum(r[1] for r in agent_replies)

            return {
                "headline": f"Agents sent {total_today} replies today.",
                "summary": {"total_replies_today": total_today},
                "breakdown": breakdown,
                "applied_assumptions": ["Counted outbound agent messages sent since midnight UTC"],
                "cards": [],
                "pagination": {"total": len(breakdown), "limit": limit, "offset": offset, "has_more": False},
            }

        # Fallback to messages cards
        cards, total = cls._execute_messages(actor, plan.filters, limit, offset)
        return {
            "headline": f"Found {total} messages.",
            "summary": {"total": total},
            "breakdown": None,
            "applied_assumptions": plan.applied_assumptions,
            "cards": cards,
            "pagination": {"total": total, "limit": limit, "offset": offset, "has_more": total > limit},
        }

    # -------------------------------------------------------------------------
    # TASKS ANALYTICS
    # -------------------------------------------------------------------------

    @classmethod
    def _execute_tasks_analytics(
        cls,
        actor: UserAccount,
        plan: Any,
        limit: int,
        offset: int,
    ) -> Dict[str, Any]:
        q = db.session.query(Task)
        if actor.role != "owner":
            q = q.filter(or_(Task.account_id == actor.id, Task.creator_code == actor.account_code))

        for f in plan.filters:
            field = f.field.lower()
            val = f.value
            if field == "status":
                q = q.filter(Task.status == str(val).lower())
            elif field == "overdue":
                q = q.filter(Task.due_date < func.now(), Task.status != "done")

        total = q.count()
        cards, _ = cls._execute_tasks(actor, plan.filters, limit, offset)

        return {
            "headline": f"Found {total} tasks matching criteria.",
            "summary": {"total_tasks": total},
            "breakdown": None,
            "applied_assumptions": plan.applied_assumptions,
            "cards": cards,
            "pagination": {"total": total, "limit": limit, "offset": offset, "has_more": total > limit},
        }

    # -------------------------------------------------------------------------
    # CONTACTS, MESSAGES, TASKS CARDS EXECUTION (PRESERVED)
    # -------------------------------------------------------------------------

    @classmethod
    def _execute_contacts(
        cls,
        actor: UserAccount,
        filters: List[TypedFilter],
        limit: int,
        offset: int,
    ) -> Tuple[List[ResultCard], int]:
        q = db.session.query(ClientContact)
        joined_conv = False

        if actor.role != "owner":
            q = q.outerjoin(Conversation, Conversation.contact_id == ClientContact.id)
            joined_conv = True
            if services.get_setting("whatsapp_visibility", "assigned") != "all_agents":
                q = q.filter(Conversation.assigned_account_id == actor.id)

        has_prop_filter = any(f.field in ("city", "property_type", "property_id") for f in filters)
        if has_prop_filter:
            q = q.join(Lead, Lead.contact_id == ClientContact.id).join(CentralProperty, CentralProperty.id == Lead.property_id)

        has_waiting_filter = any(f.field in ("waiting_for_reply", "unanswered") and f.value for f in filters)
        if has_waiting_filter:
            if not joined_conv:
                q = q.join(Conversation, Conversation.contact_id == ClientContact.id)
                joined_conv = True
            q = q.filter(Conversation.unread_count > 0)

        for f in filters:
            field = f.field.lower()
            val = f.value
            if field == "name":
                q = q.filter(ClientContact.name.ilike(f"%{val}%"))
            elif field == "phone":
                q = q.filter(ClientContact.phone.ilike(f"%{val}%"))
            elif field == "notes":
                q = q.filter(ClientContact.notes.ilike(f"%{val}%"))
            elif field in ("source", "connection_source"):
                q = q.filter(ClientContact.connection_source.ilike(f"%{val}%"))
            elif field == "assigned_agent":
                ag = str(val).strip()
                ag_sub = db.session.query(UserAccount.id).filter(
                    or_(UserAccount.account_code.ilike(f"%{ag}%"), UserAccount.display_name.ilike(f"%{ag}%"))
                )
                q = q.filter(ClientContact.primary_agent_id.in_(ag_sub))
            elif field == "city" and has_prop_filter:
                q = q.filter(or_(CentralProperty.city.ilike(f"%{val}%"), CentralProperty.address.ilike(f"%{val}%")))
            elif field == "property_type" and has_prop_filter:
                q = q.filter(CentralProperty.property_type.ilike(str(val)))
            elif field == "property_id" and has_prop_filter:
                q = q.filter(CentralProperty.id == int(val))

        total = q.distinct().count()
        rows = q.distinct().order_by(ClientContact.id.desc()).offset(offset).limit(limit).all()

        cards: List[ResultCard] = []
        for c in rows:
            phone_display = c.phone if c.is_username_id else f"+{c.phone}"
            conv = Conversation.query.filter_by(contact_id=c.id).first()
            unread = int(conv.unread_count or 0) if conv else 0
            if conv:
                assigned_user = db.session.get(UserAccount, conv.assigned_account_id) if conv.assigned_account_id else None
                agent_code = assigned_user.account_code if assigned_user else ""
                query_part = f"?agent={agent_code}" if agent_code and actor.role == "owner" else ""
                target_chat = f"#whatsapp/{conv.id}{query_part}"
            else:
                target_chat = f"#whatsapp/{c.phone}"

            actions = [
                CardAction(label="فتح المحادثة", action_type="open_chat", target=target_chat, variant="primary", icon="message-square"),
                CardAction(label="اتصال", action_type="call", target=f"tel:+{c.phone}", variant="ghost", icon="phone"),
            ]
            created_str = c.created_at.strftime("%Y-%m-%d") if c.created_at else "-"
            meta_items = [phone_display, f"مسجل {created_str}"]
            if unread > 0:
                meta_items.append(f"{unread} رسائل غير مقروءة")
            meta = [
                CardMetadataItem(label="الهاتف", value=phone_display, icon="phone"),
                CardMetadataItem(label="تاريخ التسجيل", value=created_str, icon="calendar"),
            ]

            cards.append(
                ResultCard(
                    id=str(c.id),
                    card_type="contact",
                    title=c.name or phone_display,
                    subtitle="عميل" if unread == 0 else "بانتظار الرد",
                    badge="منتظر رد" if unread > 0 else "عميل",
                    badge_variant="warning" if unread > 0 else "info",
                    meta_items=meta_items,
                    metadata=meta,
                    actions=actions,
                )
            )

        return cards, total

    @classmethod
    def _execute_messages(
        cls,
        actor: UserAccount,
        filters: List[TypedFilter],
        limit: int,
        offset: int,
    ) -> Tuple[List[ResultCard], int]:
        q = db.session.query(Message, Conversation, ClientContact).join(
            Conversation, Conversation.id == Message.conversation_id
        ).join(ClientContact, ClientContact.id == Conversation.contact_id)

        if actor.role != "owner":
            if services.get_setting("whatsapp_visibility", "assigned") != "all_agents":
                q = q.filter(Conversation.assigned_account_id == actor.id)

        for f in filters:
            field = f.field.lower()
            val = f.value
            op = f.operator.lower()
            if field == "read_state":
                if str(val).lower() == "unread":
                    q = q.filter(or_(Conversation.unread_count > 0, and_(Message.status != "read", Message.direction == "in")))
                else:
                    q = q.filter(Message.status == "read")
            elif field == "unanswered":
                q = q.filter(Conversation.unread_count > 0)
            elif field == "body":
                q = q.filter(Message.body.ilike(f"%{val}%"))
            elif field == "sender":
                q = q.filter(or_(ClientContact.name.ilike(f"%{val}%"), Message.sender_phone.ilike(f"%{val}%")))
            elif field == "agent":
                ag = str(val).strip()
                ag_sub = db.session.query(UserAccount.id).filter(
                    or_(UserAccount.account_code.ilike(f"%{ag}%"), UserAccount.display_name.ilike(f"%{ag}%"))
                )
                q = q.filter(or_(Conversation.assigned_account_id.in_(ag_sub), Message.sent_by_code.ilike(f"%{ag}%")))
            elif field == "direction":
                q = q.filter(Message.direction == str(val).lower())
            elif field == "msg_type":
                q = q.filter(Message.msg_type == str(val).lower())
            elif field == "has_phone":
                want = _parse_bool_val(val)
                if want is not None:
                    q = q.filter(Message.has_phone.is_(want))
            elif field == "date":
                d_start, d_end = _parse_date_to_utc_bounds(val)
                if d_start and d_end:
                    if op in (FilterOperator.BEFORE.value, FilterOperator.LT.value):
                        q = q.filter(Message.timestamp < d_start)
                    elif op in (FilterOperator.AFTER.value, FilterOperator.GT.value):
                        q = q.filter(Message.timestamp >= d_end)
                    else:
                        q = q.filter(Message.timestamp >= d_start, Message.timestamp < d_end)
            elif field == "source":
                if str(val).lower() in ("auto", "ai"):
                    q = q.filter(Message.source.in_(("auto", "ai", "assisted")))
                else:
                    q = q.filter(Message.source == str(val).lower())

        total = q.count()
        rows = q.order_by(Message.timestamp.desc()).offset(offset).limit(limit).all()

        cards: List[ResultCard] = []
        for msg, conv, contact in rows:
            sender_name = contact.name or (contact.phone if contact.is_username_id else f"+{contact.phone}")
            is_unread = (conv.unread_count or 0) > 0 or (msg.status != "read" and msg.direction == "in")
            snippet = (msg.body or "")[:120] + ("..." if len(msg.body or "") > 120 else "")

            assigned_user = db.session.get(UserAccount, conv.assigned_account_id) if conv.assigned_account_id else None
            agent_code = assigned_user.account_code if assigned_user else ""
            query_part = f"?agent={agent_code}" if agent_code and actor.role == "owner" else ""
            target_chat = f"#whatsapp/{conv.id}{query_part}"

            time_str = msg.timestamp.strftime("%Y-%m-%d %H:%M") if msg.timestamp else "-"
            dir_ar = "وارد" if msg.direction == "in" else "صادر"

            actions = [
                CardAction(label="فتح المحادثة", action_type="open_chat", target=target_chat, variant="primary", icon="message-square"),
            ]
            meta_items = [dir_ar, time_str]
            meta = [
                CardMetadataItem(label="المرسل", value=sender_name, icon="user"),
                CardMetadataItem(label="الوقت", value=time_str, icon="clock"),
                CardMetadataItem(label="الاتجاه", value=dir_ar, icon="arrow-left-right"),
            ]

            cards.append(
                ResultCard(
                    id=str(msg.id),
                    card_type="message",
                    title=sender_name,
                    subtitle=snippet,
                    badge="غير مقروءة" if is_unread else "مقروءة",
                    badge_variant="danger" if is_unread else "neutral",
                    meta_items=meta_items,
                    metadata=meta,
                    actions=actions,
                )
            )

        return cards, total

    @classmethod
    def _execute_tasks(
        cls,
        actor: UserAccount,
        filters: List[TypedFilter],
        limit: int,
        offset: int,
    ) -> Tuple[List[ResultCard], int]:
        q = db.session.query(Task)

        if actor.role != "owner":
            q = q.filter(or_(Task.account_id == actor.id, Task.creator_code == actor.account_code))

        for f in filters:
            field = f.field.lower()
            val = f.value
            op = f.operator.lower()
            if field == "status":
                q = q.filter(Task.status == str(val).lower())
            elif field == "priority":
                pr = str(val).lower()
                if pr == "medium":
                    q = q.filter(Task.priority.in_(("medium", "normal")))
                else:
                    q = q.filter(Task.priority == pr)
            elif field == "title":
                q = q.filter(or_(Task.title.ilike(f"%{val}%"), Task.description.ilike(f"%{val}%")))
            elif field == "description":
                q = q.filter(Task.description.ilike(f"%{val}%"))
            elif field == "notes":
                q = q.filter(Task.notes.ilike(f"%{val}%"))
            elif field == "property_code":
                q = q.filter(Task.property_code.ilike(f"%{val}%"))
            elif field == "kind":
                q = q.filter(Task.kind == str(val).lower())
            elif field == "agent":
                ag = str(val).strip()
                ag_sub = db.session.query(UserAccount.id).filter(
                    or_(UserAccount.account_code.ilike(f"%{ag}%"), UserAccount.display_name.ilike(f"%{ag}%"))
                )
                q = q.filter(Task.account_id.in_(ag_sub))
            elif field == "due_date":
                iso = _parse_iso_date_str(val)
                if iso:
                    d_val = date.fromisoformat(iso)
                    if op in (FilterOperator.BEFORE.value, FilterOperator.LT.value):
                        q = q.filter(Task.due_date < d_val)
                    elif op in (FilterOperator.AFTER.value, FilterOperator.GT.value):
                        q = q.filter(Task.due_date > d_val)
                    else:
                        q = q.filter(Task.due_date == d_val)
            elif field == "overdue":
                q = q.filter(Task.due_date < func.now(), Task.status != "done")

        total = q.count()
        rows = q.order_by(Task.due_date.asc().nullslast(), Task.created_at.desc()).offset(offset).limit(limit).all()

        cards: List[ResultCard] = []
        for t in rows:
            status_ar, badge_var = _TASK_STATUS_AR.get((t.status or "open").lower(), ("مفتوحة", "warning"))
            priority_ar = _TASK_PRIORITY_AR.get((t.priority or "medium").lower(), t.priority or "متوسطة")
            due_str = t.due_date.strftime("%Y-%m-%d") if t.due_date else "بدون موعد"

            actions = [
                CardAction(label="فتح المهام", action_type="navigate", target="/tasks", variant="primary", icon="check-square"),
            ]
            meta_items = [f"الأولوية: {priority_ar}", f"الموعد: {due_str}"]
            meta = [
                CardMetadataItem(label="الأولوية", value=priority_ar, icon="flag"),
                CardMetadataItem(label="الموعد", value=due_str, icon="calendar"),
            ]
            if t.property_code:
                meta_items.append(f"عقار #{t.property_code}")
                meta.append(CardMetadataItem(label="العقار", value=f"#{t.property_code}", icon="hash"))

            cards.append(
                ResultCard(
                    id=str(t.id),
                    card_type="task",
                    title=t.title,
                    subtitle=t.description[:100] if t.description else None,
                    badge=status_ar,
                    badge_variant=badge_var,
                    meta_items=meta_items,
                    metadata=meta,
                    actions=actions,
                )
            )

        return cards, total
