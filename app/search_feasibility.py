"""Search Feasibility Engine & Inventory Statistics Service.

Identifies impossible search conditions and dead ends before executing expensive retrieval operations.
Maintains workspace and agent-scoped cached statistics with reliable invalidation.
"""
from dataclasses import dataclass, field
from decimal import Decimal
from enum import Enum
import re
import threading
import time
from typing import Any, Dict, List, Optional, Set

from sqlalchemy import and_, case, func, or_, select, text
from sqlalchemy.exc import SQLAlchemyError

from .arabic_utils import normalize_arabic
from .extensions import db
from .models import CentralProperty, PropertyAccess, UserAccount


class FeasibilityState(str, Enum):
    POSSIBLE = "POSSIBLE"
    IMPOSSIBLE = "IMPOSSIBLE"
    UNKNOWN = "UNKNOWN"
    ERROR = "ERROR"


@dataclass
class FeasibilityReport:
    state: FeasibilityState
    reason: str = ""
    impossible_filter: Optional[str] = None
    relaxed_filter: Optional[str] = None
    details: Dict[str, Any] = field(default_factory=dict)

    @property
    def is_feasible(self) -> bool:
        return self.state == FeasibilityState.POSSIBLE

    @property
    def is_impossible(self) -> bool:
        return self.state == FeasibilityState.IMPOSSIBLE


class InventoryStatsService:
    """Maintains agent-scoped cached inventory statistics with thread-safe invalidation."""
    _cache: Dict[str, Dict[str, Any]] = {}
    _cache_time: Dict[str, float] = {}
    _lock = threading.Lock()
    TTL_SECONDS = 300.0  # 5 minutes, invalidated immediately when properties change

    @classmethod
    def _cache_key(cls, account: Optional[UserAccount]) -> str:
        if not account or getattr(account, "role", None) == "owner":
            return "scope:owner"
        return f"scope:agent:{account.id}"

    @classmethod
    def clear(cls):
        with cls._lock:
            cls._cache.clear()
            cls._cache_time.clear()

    @classmethod
    def invalidate(cls, account_id: Optional[int] = None):
        """Invalidate cached statistics when properties or permissions change."""
        with cls._lock:
            if account_id is not None:
                cls._cache.pop(f"scope:agent:{account_id}", None)
                cls._cache_time.pop(f"scope:agent:{account_id}", None)
            else:
                cls._cache.clear()
                cls._cache_time.clear()

    @classmethod
    def get_stats(cls, account: Optional[UserAccount]) -> Dict[str, Any]:
        key = cls._cache_key(account)
        now = time.time()
        with cls._lock:
            cached = cls._cache.get(key)
            ts = cls._cache_time.get(key, 0)
            if cached is not None and (now - ts) < cls.TTL_SECONDS:
                return cached

        stats = cls._compute_stats(account)
        with cls._lock:
            cls._cache[key] = stats
            cls._cache_time[key] = time.time()

        return stats

    @classmethod
    def _compute_stats(cls, account: Optional[UserAccount]) -> Dict[str, Any]:
        now = time.time()
        # Build query for accessible, published, available, ai-enabled properties
        is_owner = not account or getattr(account, "role", None) == "owner"
        base = CentralProperty.query.filter(
            CentralProperty.status == "published",
            CentralProperty.ai_enabled.is_(True),
            CentralProperty.availability == "available",
        )
        if not is_owner:
            base = base.join(
                PropertyAccess,
                (PropertyAccess.property_id == CentralProperty.id) & (PropertyAccess.account_id == account.id),
            )

        # Execute aggregated statistics in one efficient query without cartesian warning
        sub = base.subquery()
        agg = db.session.query(
            func.count().label("total"),
            func.min(sub.c.price).label("min_price"),
            func.max(sub.c.price).label("max_price"),
            func.min(case((sub.c.transaction == "sale", sub.c.price))).label("min_sale_price"),
            func.max(case((sub.c.transaction == "sale", sub.c.price))).label("max_sale_price"),
            func.min(case((sub.c.transaction == "rent", sub.c.price))).label("min_rent_price"),
            func.max(case((sub.c.transaction == "rent", sub.c.price))).label("max_rent_price"),
            func.min(sub.c.area).label("min_area"),
            func.max(sub.c.area).label("max_area"),
            func.max(sub.c.bedrooms).label("max_bedrooms"),
            func.min(sub.c.bedrooms).label("min_bedrooms"),
            func.max(sub.c.bathrooms).label("max_bathrooms"),
        ).select_from(sub).one_or_none()

        total = agg.total if agg else 0
        min_p = float(agg.min_price) if agg and agg.min_price is not None else None
        max_p = float(agg.max_price) if agg and agg.max_price is not None else None
        min_sale_p = float(agg.min_sale_price) if agg and agg.min_sale_price is not None else None
        max_sale_p = float(agg.max_sale_price) if agg and agg.max_sale_price is not None else None
        min_rent_p = float(agg.min_rent_price) if agg and agg.min_rent_price is not None else None
        max_rent_p = float(agg.max_rent_price) if agg and agg.max_rent_price is not None else None
        min_a = float(agg.min_area) if agg and agg.min_area is not None else None
        max_a = float(agg.max_area) if agg and agg.max_area is not None else None
        max_bed = int(agg.max_bedrooms) if agg and agg.max_bedrooms is not None else None
        min_bed = int(agg.min_bedrooms) if agg and agg.min_bedrooms is not None else None
        max_bath = int(agg.max_bathrooms) if agg and agg.max_bathrooms is not None else None

        # Distinct property types, cities, transactions
        types_res = base.with_entities(CentralProperty.property_type).distinct().all()
        prop_types = {normalize_arabic(t[0]) for t in types_res if t[0]}

        cities_res = base.with_entities(CentralProperty.city).distinct().all()
        cities = {normalize_arabic(c[0]) for c in cities_res if c[0]}

        trans_res = base.with_entities(CentralProperty.transaction).distinct().all()
        transactions = {str(tr[0]).lower().strip() for tr in trans_res if tr[0]}

        districts = set()
        addr_res = base.with_entities(CentralProperty.address).filter(CentralProperty.address.isnot(None)).all()
        for (addr,) in addr_res:
            if addr:
                for part in addr.split(","):
                    p = normalize_arabic(part.strip())
                    if p:
                        districts.add(p)

        stats = {
            "total_count": total,
            "count": total,
            "min_price": min_p,
            "max_price": max_p,
            "min_sale_price": min_sale_p,
            "max_sale_price": max_sale_p,
            "min_rent_price": min_rent_p,
            "max_rent_price": max_rent_p,
            "min_area": min_a,
            "max_area": max_a,
            "max_bedrooms": max_bed,
            "min_bedrooms": min_bed,
            "max_bathrooms": max_bath,
            "property_types": prop_types,
            "cities": cities,
            "transactions": transactions,
            "districts": districts,
            "timestamp": now,
        }
        return stats


PTYPE_SYNONYMS = {
    "apartment": ["apartment", "flat", "شقة", "شقه", "شقق", "وحدة"],
    "house": ["house", "home", "منزل", "بيت", "بيوت", "دار"],
    "basement": ["basement", "بدروم", "سرداب", "دور ارضي منخفض"],
    "studio": ["studio", "ستوديو", "استوديو"],
    "office": ["office", "administrative", "administrative office", "مكتب", "مكاتب", "مكتب اداري", "مكتب إداري", "اداري", "إداري"],
    "villa": ["villa", "فيلا", "فيلل", "فلل", "قصر"],
    "duplex": ["duplex", "دوبلكس"],
    "penthouse": ["penthouse", "بنتهاوس", "رووف", "روف"],
    "chalet": ["chalet", "شاليه", "شاليهات"],
    "townhouse": ["townhouse", "town house", "تاون هاوس"],
    "twin_house": ["twin_house", "twin house", "twinhouse", "توين هاوس"],
    "commercial": ["commercial", "retail", "shop", "store", "commercial shop", "تجاري", "محل", "محلات", "محل تجاري", "متجر"],
    "clinic": ["clinic", "medical", "عيادة", "عياده", "عيادات", "مركز طبي"],
    "building": ["building", "مبنى", "مبني", "عمارة", "عماره", "برج"],
    "land": ["land", "ارض", "أرض", "أراضي", "اراضي", "قطعة ارض"],
    "warehouse": ["warehouse", "storage", "مخزن", "مخازن", "مستودع"],
}


def canonical_ptype(pt: Optional[str]) -> str:
    if not pt:
        return ""
    p = str(pt).strip().lower()
    norm = normalize_arabic(p)
    for canon, syns in PTYPE_SYNONYMS.items():
        if p == canon or p in syns or norm in syns:
            return canon
    for canon, syns in PTYPE_SYNONYMS.items():
        if any(s in p for s in syns) or any(s in norm for s in syns):
            return canon
    return norm


def get_ptype_synonyms(pt: Optional[str]) -> List[str]:
    if not pt:
        return []
    canon = canonical_ptype(pt)
    if canon in PTYPE_SYNONYMS:
        return PTYPE_SYNONYMS[canon]
    p = str(pt).strip()
    return [p, canonical_ptype(p)]


LOC_CLUSTERS = [
    {
        "keys": ["التجمع", "تجمع", "new cairo", "fifth settlement", "القاهرة الجديدة", "ميفيدا", "هايد بارك", "زد ايست", "ماونتن فيو", "سوديك فيليت"],
        "tokens": ["التجمع", "التجمع الخامس", "القاهرة الجديدة", "New Cairo", "Fifth Settlement", "تجمع", "القاهرة", "Cairo"],
    },
    {
        "keys": ["المنصورة", "منصورة", "mansoura", "الدقهلية", "dakahlia", "توريل", "طلخا", "نبروه"],
        "tokens": ["المنصورة", "منصورة", "Mansoura", "الدقهلية", "Dakahlia"],
    },
    {
        "keys": ["الشيخ زايد", "زايد", "sheikh zayed", "zayed", "بيفرلي هيلز", "اليجريا", "أليجريا", "اركان", "أركان"],
        "tokens": ["الشيخ زايد", "زايد", "Sheikh Zayed", "Zayed", "6 أكتوبر", "اكتوبر", "6th of October", "October", "الجيزة", "Giza"],
    },
    {
        "keys": ["6 أكتوبر", "اكتوبر", "أكتوبر", "6th of october", "october", "بادية", "بالم هيلز", "دهشور"],
        "tokens": ["6 أكتوبر", "اكتوبر", "أكتوبر", "6th of October", "October", "الشيخ زايد", "زايد", "Sheikh Zayed", "الجيزة", "Giza"],
    },
    {
        "keys": ["المعادي", "معادي", "maadi"],
        "tokens": ["المعادي", "معادي", "Maadi", "القاهرة", "Cairo"],
    },
    {
        "keys": ["مدينة نصر", "nasr city"],
        "tokens": ["مدينة نصر", "Nasr City", "القاهرة", "Cairo"],
    },
    {
        "keys": ["مصر الجديدة", "هليوبوليس", "heliopolis"],
        "tokens": ["مصر الجديدة", "Heliopolis", "القاهرة", "Cairo"],
    },
    {
        "keys": ["الزمالك", "زمالك", "zamalek"],
        "tokens": ["الزمالك", "زمالك", "Zamalek", "القاهرة", "Cairo"],
    },
    {
        "keys": ["المهندسين", "mohandessin", "الدقي", "dokki"],
        "tokens": ["المهندسين", "Mohandessin", "الدقي", "Dokki", "الجيزة", "Giza"],
    },
    {
        "keys": ["الساحل الشمالي", "الساحل", "ساحل", "north coast", "sahel", "سيدي عبد الرحمن", "هاسيندا", "مراسي", "راس الحكمة", "رأس الحكمة", "سيلفر ساندس"],
        "tokens": ["الساحل الشمالي", "ساحل", "North Coast", "Sahel", "سيدي عبد الرحمن", "رأس الحكمة", "مراسي", "هاسيندا"],
    },
    {
        "keys": ["الجونة", "جونة", "gouna", "el gouna", "فنادير باي"],
        "tokens": ["الجونة", "جونة", "Gouna", "El Gouna", "البحر الأحمر"],
    },
    {
        "keys": ["العاصمة الإدارية", "عاصمة إدارية", "العاصمة الادارية", "new capital", "administrative capital", "cbd", "البرج الايقوني", "البرج الأيقوني"],
        "tokens": ["العاصمة الإدارية", "عاصمة إدارية", "New Capital", "Administrative Capital", "CBD"],
    },
    {
        "keys": ["الاسكندرية", "الإسكندرية", "اسكندرية", "alexandria", "alex"],
        "tokens": ["الاسكندرية", "الإسكندرية", "اسكندرية", "Alexandria"],
    },
    {
        "keys": ["القاهرة", "cairo"],
        "tokens": ["القاهرة", "Cairo"],
    },
    {
        "keys": ["الجيزة", "giza"],
        "tokens": ["الجيزة", "Giza"],
    },
]


def expand_location_tokens(loc: Optional[str]) -> List[str]:
    if not loc:
        return []
    txt = loc.strip().lower()
    norm = normalize_arabic(txt)
    tokens = [t for t in re.split(r"[\s,،/]+", loc.strip()) if len(t) >= 2]
    for c in LOC_CLUSTERS:
        for k in c["keys"]:
            if k in txt or normalize_arabic(k) in norm or k in loc:
                tokens.extend(c["tokens"])
                break
    return list(dict.fromkeys(tokens))


class SearchFeasibilityEngine:
    """Verifies feasibility and identifies impossible conditions prior to candidate retrieval."""

    @classmethod
    def check_feasibility(cls, account: Optional[UserAccount], criteria: Any) -> FeasibilityReport:
        """Run inventory boundary detection followed by combined condition verification."""
        # Normalize criteria from dict, ExtractedCriteria, or Fields
        if hasattr(criteria, "model_dump"):
            if hasattr(criteria, "price_max") and hasattr(criteria.price_max, "value"):
                crit_dict = {
                    "price_min": criteria.price_min.value,
                    "price_max": criteria.price_max.value,
                    "size_min": criteria.size_min.value,
                    "size_max": criteria.size_max.value,
                    "bedrooms_min": criteria.bedrooms_min.value,
                    "bathrooms_min": criteria.bathrooms_min.value,
                    "property_type": criteria.property_type.value,
                    "transaction": criteria.transaction.value,
                    "city": criteria.city.value,
                    "district": criteria.district.value,
                    "address": criteria.district.value or criteria.city.value,
                    "budget": criteria.budget.value if hasattr(criteria, "budget") else None,
                }
                mandatory, flexible = [], []
                for k, field_req in criteria.__dict__.items():
                    if hasattr(field_req, "status"):
                        val = getattr(field_req.status, "value", field_req.status)
                        if val == "mandatory":
                            mandatory.append(k)
                        elif val == "flexible":
                            flexible.append(k)
                crit_dict["mandatory_keys"] = mandatory
                crit_dict["flexible_keys"] = flexible
                criteria = crit_dict
            else:
                criteria = criteria.model_dump()
        elif not isinstance(criteria, dict):
            criteria = dict(criteria)

        try:
            stats = InventoryStatsService.get_stats(account)
        except SQLAlchemyError as e:
            return FeasibilityReport(
                state=FeasibilityState.ERROR,
                reason=f"Database error loading inventory statistics: {str(e)}",
            )

        # 1. Total inventory check
        if stats["total_count"] == 0:
            return FeasibilityReport(
                state=FeasibilityState.IMPOSSIBLE,
                reason="The available property inventory is currently empty. No available properties.",
                impossible_filter="inventory_empty",
                details={"total_count": 0},
            )

        # Determine relevant price boundaries based on transaction type if specified
        trans = criteria.get("transaction")
        if trans in ("sale", "buy"):
            effective_min_p = stats.get("min_sale_price") or stats.get("min_price")
            effective_max_p = stats.get("max_sale_price") or stats.get("max_price")
        elif trans == "rent":
            effective_min_p = stats.get("min_rent_price") or stats.get("min_price")
            effective_max_p = stats.get("max_rent_price") or stats.get("max_price")
        else:
            effective_min_p = stats.get("min_price")
            effective_max_p = stats.get("max_price")

        # 2. Lower price dead end
        max_p = criteria.get("price_max")
        if max_p is not None and effective_min_p is not None:
            if float(max_p) < effective_min_p:
                return FeasibilityReport(
                    state=FeasibilityState.IMPOSSIBLE,
                    reason=f"Requested maximum budget ({max_p:,.0f} EGP) is lower than the cheapest available property ({effective_min_p:,.0f} EGP).",
                    impossible_filter="price_max",
                    details={"requested_max": max_p, "cheapest_available": effective_min_p},
                )

        # 3. Upper price dead end (only applies to explicit minimum price floors)
        min_p = criteria.get("price_min")
        is_mandatory_min = "price_min" in criteria.get("mandatory_keys", [])
        if min_p is not None and effective_max_p is not None:
            # If price_min is mandatory, must not exceed effective_max_p
            # If flexible, account for up to 30% progressive relaxation (min_p * 0.70)
            threshold = float(min_p) if is_mandatory_min else (float(min_p) * 0.70)
            if threshold > effective_max_p:
                return FeasibilityReport(
                    state=FeasibilityState.IMPOSSIBLE,
                    reason=f"Requested minimum budget ({min_p:,.0f} EGP) is higher than the most expensive property ({effective_max_p:,.0f} EGP) even after potential relaxation.",
                    impossible_filter="price_min",
                    details={"requested_min": min_p, "max_available": effective_max_p},
                )

        # 4. Area boundaries
        min_a = criteria.get("size_min")
        if min_a is not None and stats["max_area"] is not None:
            if float(min_a) > stats["max_area"]:
                return FeasibilityReport(
                    state=FeasibilityState.IMPOSSIBLE,
                    reason=f"Requested minimum area ({min_a} m²) exceeds maximum available property area ({stats['max_area']} m²).",
                    impossible_filter="size_min",
                    details={"requested_min_area": min_a, "max_available_area": stats["max_area"]},
                )

        max_a = criteria.get("size_max")
        if max_a is not None and stats["min_area"] is not None:
            if float(max_a) < stats["min_area"]:
                return FeasibilityReport(
                    state=FeasibilityState.IMPOSSIBLE,
                    reason=f"Requested maximum area ({max_a} m²) is smaller than minimum available property area ({stats['min_area']} m²).",
                    impossible_filter="size_max",
                    details={"requested_max_area": max_a, "min_available_area": stats["min_area"]},
                )

        # 5. Bedrooms & Bathrooms
        bed_min = criteria.get("bedrooms_min")
        if bed_min is not None and stats["max_bedrooms"] is not None:
            if int(bed_min) > stats["max_bedrooms"]:
                return FeasibilityReport(
                    state=FeasibilityState.IMPOSSIBLE,
                    reason=f"Requested bedrooms ({bed_min}) exceeds maximum available bedrooms ({stats['max_bedrooms']}).",
                    impossible_filter="bedrooms_min",
                    details={"requested_bedrooms": bed_min, "max_available_bedrooms": stats["max_bedrooms"]},
                )

        bath_min = criteria.get("bathrooms_min")
        if bath_min is not None and stats["max_bathrooms"] is not None:
            if int(bath_min) > stats["max_bathrooms"]:
                return FeasibilityReport(
                    state=FeasibilityState.IMPOSSIBLE,
                    reason=f"Requested bathrooms ({bath_min}) exceeds maximum available bathrooms ({stats['max_bathrooms']}).",
                    impossible_filter="bathrooms_min",
                    details={"requested_bathrooms": bath_min, "max_available_bathrooms": stats["max_bathrooms"]},
                )

        # 6. Property type boundary
        ptype = criteria.get("property_type")
        if ptype and stats["property_types"]:
            norm_type = canonical_ptype(ptype)
            avail_canons = [canonical_ptype(t) for t in stats["property_types"]]
            if norm_type not in avail_canons and not any(norm_type in t or t in norm_type for t in stats["property_types"]):
                return FeasibilityReport(
                    state=FeasibilityState.IMPOSSIBLE,
                    reason=f"Requested property type '{ptype}' is not available in inventory.",
                    impossible_filter="property_type",
                    details={"requested_type": ptype, "available_types": list(stats["property_types"])},
                )

        # 7. Transaction type boundary
        trans = criteria.get("transaction")
        if trans in ("sale", "rent", "buy") and stats["transactions"]:
            target_trans = "sale" if trans in ("sale", "buy") else "rent"
            if target_trans not in stats["transactions"]:
                return FeasibilityReport(
                    state=FeasibilityState.IMPOSSIBLE,
                    reason=f"No properties available for '{target_trans}'.",
                    impossible_filter="transaction",
                    details={"requested_transaction": target_trans, "available_transactions": list(stats["transactions"])},
                )

        # 8. City / Governorate / Location boundary
        loc = criteria.get("city") or criteria.get("address")
        if loc and (stats["cities"] or stats["districts"]):
            tokens = expand_location_tokens(loc)
            norm_tokens = [normalize_arabic(t) for t in tokens if len(t) >= 2]
            if norm_tokens:
                matched_loc = any(
                    any(t in normalize_arabic(c) or normalize_arabic(c) in t for c in stats["cities"]) or
                    any(t in normalize_arabic(d) or normalize_arabic(d) in t for d in stats["districts"])
                    for t in norm_tokens
                )
                if not matched_loc:
                    return FeasibilityReport(
                        state=FeasibilityState.IMPOSSIBLE,
                        reason=f"No properties available in location '{loc}'.",
                        impossible_filter="city",
                        details={"requested_location": loc, "available_cities": list(stats["cities"])},
                    )

        # 9. Combined condition detection via targeted indexed EXISTS query
        return cls._check_combined_exists(account, criteria)

    @classmethod
    def _check_combined_exists(cls, account: Optional[UserAccount], criteria: Dict[str, Any]) -> FeasibilityReport:
        """Targeted indexed EXISTS query verifying intersection of requested conditions."""
        try:
            is_owner = not account or getattr(account, "role", None) == "owner"
            query = select(1).select_from(CentralProperty)
            if not is_owner:
                query = query.join(
                    PropertyAccess,
                    (PropertyAccess.property_id == CentralProperty.id) & (PropertyAccess.account_id == account.id),
                )

            clauses = [
                CentralProperty.status == "published",
                CentralProperty.ai_enabled.is_(True),
                CentralProperty.availability == "available",
            ]

            if criteria.get("property_id"):
                clauses.append(CentralProperty.code.ilike(criteria["property_id"].strip()))

            loc = criteria.get("address") or criteria.get("city")
            if loc:
                tokens = expand_location_tokens(loc)
                if tokens:
                    clauses.append(or_(*[
                        col.ilike(f"%{t}%")
                        for t in tokens
                        for col in (CentralProperty.city, CentralProperty.address, CentralProperty.title)
                    ]))

            if criteria.get("property_type"):
                pt = criteria["property_type"].strip()
                syns = get_ptype_synonyms(pt)
                clauses.append(or_(*[
                    CentralProperty.property_type.ilike(f"%{s}%")
                    for s in syns
                ]))

            trans = criteria.get("transaction")
            if trans in ("sale", "rent", "buy"):
                t_val = "sale" if trans in ("sale", "buy") else "rent"
                clauses.append(CentralProperty.transaction == t_val)

            if criteria.get("price_min") is not None:
                clauses.append(CentralProperty.price >= Decimal(str(criteria["price_min"])))

            if criteria.get("price_max") is not None:
                clauses.append(CentralProperty.price <= Decimal(str(criteria["price_max"])))

            if criteria.get("size_min") is not None:
                clauses.append(CentralProperty.area >= Decimal(str(criteria["size_min"])))

            if criteria.get("size_max") is not None:
                clauses.append(CentralProperty.area <= Decimal(str(criteria["size_max"])))

            if criteria.get("bedrooms_min") is not None:
                clauses.append(CentralProperty.bedrooms >= int(criteria["bedrooms_min"]))

            if criteria.get("bathrooms_min") is not None:
                clauses.append(CentralProperty.bathrooms >= int(criteria["bathrooms_min"]))

            query = query.where(and_(*clauses))
            exists_stmt = select(query.exists())

            exists = db.session.execute(exists_stmt).scalar()
            if not exists:
                relaxed = None
                flex = criteria.get("flexible_keys") or []
                if "price_max" in flex or criteria.get("price_max") is not None:
                    relaxed = "price_max"
                elif "district" in flex:
                    relaxed = "district"
                elif "bedrooms_min" in flex:
                    relaxed = "bedrooms_min"
                return FeasibilityReport(
                    state=FeasibilityState.IMPOSSIBLE,
                    reason="No properties match the specific combination of criteria requested.",
                    impossible_filter="combined",
                    relaxed_filter=relaxed,
                    details=criteria,
                )

            return FeasibilityReport(
                state=FeasibilityState.POSSIBLE,
                reason="Matching properties are available.",
                details={"verified_exists": True},
            )
        except SQLAlchemyError as e:
            return FeasibilityReport(
                state=FeasibilityState.ERROR,
                reason=f"Database error during combined feasibility check: {str(e)}",
            )
        except Exception as e:
            return FeasibilityReport(
                state=FeasibilityState.ERROR,
                reason=f"Unexpected error checking feasibility: {str(e)}",
            )
