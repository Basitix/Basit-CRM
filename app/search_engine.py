"""High-Performance Property Search Engine & Search Planner.

Features:
- Single source of truth: Reuses existing HQ Inventory filtering logic from app.properties.
- Pre-search feasibility elimination (SearchFeasibilityEngine).
- Progressive Three-Phase Search (Tight Search -> Progressive Relaxation -> Candidate Selection).
- Tier-ranked single-pass SQL optimization.
- Two-step lightweight retrieval (IDs first, then client-visible details).
- Strict private-field protection & dedicated client-visible serializer.
- Arabic normalization and Egyptian dialect matching.
- Reference property / Link analysis baseline extraction ("similar to", "around this apartment").
"""
from dataclasses import dataclass, field
from decimal import Decimal
import re
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import and_, case, func, or_, text

from .arabic_utils import extract_keywords, matches_arabic_text, normalize_arabic
from .errors import ApiError
from .extensions import db
from .models import CentralProperty, PropertyAccess, PropertyMedia, UserAccount
from .properties import CENTRAL, visible_fields, private_keys
from .search_feasibility import FeasibilityReport, FeasibilityState, SearchFeasibilityEngine

# Configuration constants
DEFAULT_LIGHTWEIGHT_LIMIT = 30
DEFAULT_FULL_DETAILS_LIMIT = 15
DEFAULT_PRESENT_LIMIT = 3


@dataclass
class CandidateMatch:
    id: int
    code: str
    price: Optional[float]
    currency: str
    property_type: str
    city: str
    address: str
    bedrooms: Optional[int]
    bathrooms: Optional[int]
    area: Optional[float]
    area_unit: str
    match_tier: int = 1  # 1 = tight/exact, 2 = relaxed 1, 3 = relaxed 2
    relaxation_applied: Optional[str] = None
    down_payment: Optional[float] = None
    installments_years: Optional[float] = None
    delivery_year: str = ""
    price_per_meter: Optional[float] = None
    score: float = 0.0

    @property
    def property_id(self) -> int:
        return self.id

    def __getitem__(self, item):
        return getattr(self, item)

    def get(self, item, default=None):
        return getattr(self, item, default)


def serialize_client_visible_property(
    prop: CentralProperty,
    media_list: Optional[List[PropertyMedia]] = None,
    viewer: Optional[UserAccount] = None,
    match_tier: int = 1,
    relaxation_applied: Optional[str] = None,
) -> Dict[str, Any]:
    """Dedicated client-safe serializer that NEVER leaks private agent fields.

    Excludes:
    - internal_notes
    - commission_details
    - ai_instructions / owner_guidance
    - contact_info
    - created_by_code
    - private custom fields
    """
    priv = private_keys()
    custom_safe = {}
    if prop.custom and isinstance(prop.custom, dict):
        for k, v in prop.custom.items():
            if k not in priv and v not in (None, ""):
                custom_safe[k] = v

    media_refs = []
    if media_list:
        for m in media_list:
            media_refs.append({
                "id": m.id,
                "kind": m.kind,
                "filename": m.filename,
                "mime": m.mime,
            })

    fb_urls = list(prop.facebook_urls or [])

    return {
        "code": prop.code,
        "title": prop.title,
        "property_type": prop.property_type,
        "transaction": prop.transaction,
        "price": float(prop.price) if prop.price is not None else None,
        "currency": prop.currency or "EGP",
        "price_per_meter": float(prop.price_per_meter) if getattr(prop, "price_per_meter", None) is not None else None,
        "down_payment": float(prop.down_payment) if getattr(prop, "down_payment", None) is not None else None,
        "installments_years": float(prop.installments_years) if getattr(prop, "installments_years", None) is not None else None,
        "delivery_year": getattr(prop, "delivery_year", "") or "",
        "area": float(prop.area) if prop.area is not None else None,
        "area_unit": prop.area_unit or "m2",
        "bedrooms": prop.bedrooms,
        "bathrooms": prop.bathrooms,
        "city": prop.city,
        "address": prop.address,
        "floor": prop.floor,
        "furnishing": prop.furnishing,
        "description": prop.description[:1000] if prop.description else "",
        "facebook_urls": fb_urls,
        "primary_facebook_url": fb_urls[0] if fb_urls else None,
        "media": media_refs,
        "image_count": len([m for m in media_refs if m["kind"] == "image"]),
        "custom": custom_safe,
        "match_tier": match_tier,
        "relaxation_applied": relaxation_applied,
    }


class SearchPlanner:
    """Plans search phases, progressive relaxation sequences, and reference property baselines."""

    def __init__(self, account: Optional[UserAccount] = None):
        self.account = account

    @classmethod
    def resolve_reference_baseline(
        cls, account: Optional[UserAccount], reference_code: str, user_criteria: Any
    ) -> Dict[str, Any]:
        """When client requests properties 'around' or 'similar to' a specific listing or link."""
        user_criteria = PropertySearchEngine._normalize_criteria(user_criteria)
        is_owner = not account or getattr(account, "role", None) == "owner"
        q = CentralProperty.query.filter(
            CentralProperty.code.ilike(reference_code.strip()),
            CentralProperty.status == "published",
        )
        if not is_owner:
            q = q.join(
                PropertyAccess,
                (PropertyAccess.property_id == CentralProperty.id) & (PropertyAccess.account_id == account.id),
            )
        ref_prop = q.first()
        if not ref_prop:
            return user_criteria

        baseline = dict(user_criteria)
        # Use reference property location and property type if not explicitly overridden
        if not baseline.get("city") and ref_prop.city:
            baseline["city"] = ref_prop.city
        if not baseline.get("property_type") and ref_prop.property_type:
            baseline["property_type"] = ref_prop.property_type
        if not baseline.get("transaction") and ref_prop.transaction:
            baseline["transaction"] = ref_prop.transaction

        # If client said "cheaper" / "أرخص":
        ref_price = float(ref_prop.price) if ref_prop.price is not None else None
        if ref_price is not None and baseline.get("price_intent") == "cheaper":
            baseline["price_max"] = ref_price * 0.95
        elif ref_price is not None and baseline.get("target_price") is None and baseline.get("price_max") is None:
            baseline["target_price"] = ref_price

        # Bedrooms baseline
        if baseline.get("bedrooms_min") is None and ref_prop.bedrooms is not None:
            baseline["bedrooms_min"] = ref_prop.bedrooms

        baseline["reference_property_code"] = ref_prop.code
        return baseline

    def execute_progressive_search(
        self, criteria: Any, limit: int = DEFAULT_PRESENT_LIMIT
    ) -> Tuple[List[Dict[str, Any]], str, List[str]]:
        """Progressively expands flexible criteria (Phase 1 -> Phase 2) until candidates are found."""
        crit = PropertySearchEngine._normalize_criteria(criteria)
        candidates, feasibility = PropertySearchEngine._execute_progressive_search(
            self.account, crit, limit=limit
        )
        stage = feasibility.details.get("relaxation_stage", "phase_1_tight") if feasibility else "phase_1_tight"
        notes = []
        if feasibility and feasibility.relaxed_filter:
            notes.append(f"Relaxed {feasibility.relaxed_filter}")
        elif stage != "phase_1_tight":
            notes.append(f"Expanded search criteria to {stage}")

        if not candidates:
            return [], stage, notes

        candidate_ids = [c.property_id for c in candidates]
        full_properties = PropertySearchEngine._retrieve_full_client_properties(
            self.account, candidate_ids, candidates
        )
        return full_properties, stage, notes

    def search_similar(
        self, reference_code: str, criteria: Any, limit: int = DEFAULT_PRESENT_LIMIT
    ) -> List[Dict[str, Any]]:
        """Search for properties similar to a reference listing."""
        crit = PropertySearchEngine._normalize_criteria(criteria)
        crit["intent"] = "similar_search"
        baseline = self.resolve_reference_baseline(self.account, reference_code, crit)
        baseline.pop("property_id", None)
        props, _ = PropertySearchEngine._search_full(self.account, baseline, limit=limit + 1)
        return [p for p in props if p.get("code") != reference_code][:limit]


class PropertySearchEngine:
    """Executes high-performance three-phase search over published, ai-enabled properties."""

    def __init__(self, account: Optional[UserAccount] = None):
        self.account = account

    @classmethod
    def _normalize_criteria(cls, criteria: Any) -> Dict[str, Any]:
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
                    "intent": getattr(criteria, "intent", "general_search"),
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
                return crit_dict
            return criteria.model_dump()
        elif isinstance(criteria, dict):
            return dict(criteria)
        return dict(criteria)

    def fetch_candidate_matches(self, criteria: Any, limit: int = DEFAULT_LIGHTWEIGHT_LIMIT) -> List[CandidateMatch]:
        crit = self._normalize_criteria(criteria)
        return self._execute_tier_ranked_search(self.account, crit, limit=limit)

    def hydrate_candidates(self, matches: List[CandidateMatch]) -> List[Dict[str, Any]]:
        candidate_ids = [m.property_id for m in matches]
        return self._retrieve_full_client_properties(self.account, candidate_ids, matches)

    def search(*args, limit: int = DEFAULT_PRESENT_LIMIT, full_limit: int = DEFAULT_FULL_DETAILS_LIMIT, **kwargs):
        caller = args[0]
        if isinstance(caller, PropertySearchEngine):
            # Called as engine.search(criteria, limit=...)
            account = caller.account
            criteria = args[1] if len(args) > 1 else kwargs.get("criteria")
            crit = PropertySearchEngine._normalize_criteria(criteria)
            matches = PropertySearchEngine._execute_tier_ranked_search(account, crit, limit=limit)
            return matches
        else:
            # Called as PropertySearchEngine.search(account, criteria, limit=...)
            account = args[1] if len(args) > 1 else kwargs.get("account")
            criteria = args[2] if len(args) > 2 else kwargs.get("criteria")
            return PropertySearchEngine._search_full(account, criteria, limit=limit, full_limit=full_limit)

    @classmethod
    def _search_full(
        cls,
        account: Optional[UserAccount],
        criteria: Any,
        limit: int = DEFAULT_PRESENT_LIMIT,
        full_limit: int = DEFAULT_FULL_DETAILS_LIMIT,
    ) -> Tuple[List[Dict[str, Any]], FeasibilityReport]:
        criteria = cls._normalize_criteria(criteria)
        # 1. Resolve reference listing baseline if applicable
        ref_code = criteria.get("property_id") or criteria.get("reference_code")
        if ref_code and criteria.get("intent") == "similar_search":
            criteria = SearchPlanner.resolve_reference_baseline(account, ref_code, criteria)

        # 2. Check Feasibility before executing search
        feasibility = SearchFeasibilityEngine.check_feasibility(account, criteria)
        if feasibility.is_impossible or feasibility.state == FeasibilityState.ERROR:
            mandatory_impossible = criteria.get("mandatory_keys") or []
            if feasibility.impossible_filter in mandatory_impossible or feasibility.impossible_filter == "inventory_empty":
                return [], feasibility

        # 3. Progressive Search
        candidates, used_feasibility = cls._execute_progressive_search(account, criteria, limit=full_limit)
        if not candidates:
            return [], used_feasibility or feasibility

        # 4. Two-step Retrieval
        candidate_ids = [c.property_id for c in candidates[:full_limit]]
        full_properties = cls._retrieve_full_client_properties(account, candidate_ids, candidates)

        # 5. Text & feature re-ranking
        ranked = cls._rank_candidates(full_properties, criteria)
        return ranked[:limit], feasibility

    @classmethod
    def _execute_progressive_search(
        cls, account: Optional[UserAccount], criteria: Dict[str, Any], limit: int = 30
    ) -> Tuple[List[CandidateMatch], Optional[FeasibilityReport]]:
        """Executes Tier-Ranked search or progressive relaxation sequence."""
        target_price = criteria.get("target_price") or criteria.get("budget")
        min_p = criteria.get("price_min")
        max_p = criteria.get("price_max")

        # When a target price is provided and price is flexible, use Tier-Ranked SQL
        is_flexible_price = "price" in (criteria.get("flexible_keys") or ["price"])
        if target_price is not None and min_p is None and max_p is None and is_flexible_price:
            matches = cls._execute_tier_ranked_search(account, criteria, float(target_price), limit=limit)
            return matches, FeasibilityReport(state=FeasibilityState.POSSIBLE, details={"total_matches": len(matches), "relaxation_stage": "tier_ranked"})

        # Otherwise, Phase 1 tight search followed by progressive relaxation
        candidates = cls._execute_single_phase_search(account, criteria, match_tier=1, limit=limit)
        if len(candidates) >= limit or len(candidates) >= 3:
            return candidates, FeasibilityReport(state=FeasibilityState.POSSIBLE, reason="Phase 1 match")

        # Phase 2: Progressive Relaxation
        relaxed_criteria = dict(criteria)
        flexible_keys = set(criteria.get("flexible_keys") or ["price", "price_max", "price_min", "budget", "area", "district"])

        # Stage 1: Expand Price / Area
        price_flex = any(k in flexible_keys for k in ("price", "price_max", "price_min", "budget"))
        if price_flex:
            if max_p is not None:
                relaxed_criteria["price_max"] = float(max_p) * 1.20
            if min_p is not None:
                relaxed_criteria["price_min"] = float(min_p) * 0.80

        if "area" in flexible_keys:
            if criteria.get("size_max") is not None:
                relaxed_criteria["size_max"] = float(criteria["size_max"]) * 1.20
            if criteria.get("size_min") is not None:
                relaxed_criteria["size_min"] = float(criteria["size_min"]) * 0.80

        report = SearchFeasibilityEngine.check_feasibility(account, relaxed_criteria)
        report.details["relaxation_stage"] = "phase_2_expanded_1"
        if report.is_feasible:
            more = cls._execute_single_phase_search(
                account, relaxed_criteria, match_tier=2, relaxation_applied="Expanded budget/area by 20%", limit=limit
            )
            # Combine without duplicates
            seen_ids = {c.id for c in candidates}
            for c in more:
                if c.id not in seen_ids:
                    candidates.append(c)
                    seen_ids.add(c.id)

        if len(candidates) >= 1:
            return candidates, report

        # Stage 2: Relax District to City and expand price by 30%
        if any(k in flexible_keys for k in ("district", "address")) and "district" in relaxed_criteria:
            relaxed_criteria.pop("district", None)

        if price_flex:
            if max_p is not None:
                relaxed_criteria["price_max"] = float(max_p) * 1.30
            if min_p is not None:
                relaxed_criteria["price_min"] = float(min_p) * 0.70

        report2 = SearchFeasibilityEngine.check_feasibility(account, relaxed_criteria)
        report2.details["relaxation_stage"] = "phase_2_expanded_2"
        if report2.is_feasible:
            more2 = cls._execute_single_phase_search(
                account, relaxed_criteria, match_tier=3, relaxation_applied="Expanded budget by 30% and relaxed district", limit=limit
            )
            seen_ids = {c.id for c in candidates}
            for c in more2:
                if c.id not in seen_ids:
                    candidates.append(c)
                    seen_ids.add(c.id)

        return candidates, report2

    @classmethod
    def _execute_tier_ranked_search(
        cls, account: Optional[UserAccount], criteria: Dict[str, Any], target_price: Optional[float] = None, limit: int = 30
    ) -> List[CandidateMatch]:
        """Tier-ranked SQL executing Phase 1 (±10%), Phase 2A (±20%), Phase 2B (±30%) in one query."""
        if target_price is None:
            target_price = criteria.get("target_price") or criteria.get("budget")
        if target_price is None:
            return cls._execute_single_phase_search(account, criteria, match_tier=1, limit=limit)

        target_price = float(target_price)
        t1_lo, t1_hi = target_price * 0.90, target_price * 1.10
        t2_lo, t2_hi = target_price * 0.80, target_price * 1.20
        t3_lo, t3_hi = target_price * 0.70, target_price * 1.30

        is_owner = not account or getattr(account, "role", None) == "owner"
        tier_expr = case(
            (CentralProperty.price.between(t1_lo, t1_hi), 1),
            (CentralProperty.price.between(t2_lo, t2_hi), 2),
            else_=3,
        ).label("match_tier")

        q = db.session.query(
            CentralProperty.id,
            CentralProperty.code,
            CentralProperty.price,
            CentralProperty.currency,
            CentralProperty.property_type,
            CentralProperty.city,
            CentralProperty.address,
            CentralProperty.bedrooms,
            CentralProperty.bathrooms,
            CentralProperty.area,
            CentralProperty.area_unit,
            CentralProperty.down_payment,
            CentralProperty.installments_years,
            CentralProperty.delivery_year,
            CentralProperty.price_per_meter,
            tier_expr,
        ).filter(
            CentralProperty.status == "published",
            CentralProperty.ai_enabled.is_(True),
            CentralProperty.availability == "available",
            CentralProperty.price.between(t3_lo, t3_hi),
        )

        if not is_owner:
            q = q.join(
                PropertyAccess,
                (PropertyAccess.property_id == CentralProperty.id) & (PropertyAccess.account_id == account.id),
            )

        from .search_feasibility import canonical_ptype, expand_location_tokens

        # Apply other criteria
        if criteria.get("property_type"):
            pt = criteria["property_type"].strip()
            canon = canonical_ptype(pt)
            q = q.filter(or_(
                CentralProperty.property_type.ilike(f"%{pt}%"),
                CentralProperty.property_type.ilike(f"%{canon}%"),
            ))

        trans = criteria.get("transaction")
        if trans in ("sale", "rent", "buy"):
            t_val = "sale" if trans in ("sale", "buy") else "rent"
            q = q.filter(CentralProperty.transaction == t_val)

        loc = criteria.get("city") or criteria.get("address")
        if loc:
            tokens = expand_location_tokens(loc)
            if tokens:
                q = q.filter(or_(*[
                    col.ilike(f"%{t}%")
                    for t in tokens
                    for col in (CentralProperty.city, CentralProperty.address, CentralProperty.title)
                ]))

        if criteria.get("bedrooms_min") is not None:
            q = q.filter(CentralProperty.bedrooms >= int(criteria["bedrooms_min"]))

        if criteria.get("size_min") is not None:
            q = q.filter(CentralProperty.area >= Decimal(str(criteria["size_min"])))

        if criteria.get("down_payment_max") is not None:
            q = q.filter(CentralProperty.down_payment <= Decimal(str(criteria["down_payment_max"])))

        if criteria.get("installments_years_min") is not None:
            q = q.filter(CentralProperty.installments_years >= Decimal(str(criteria["installments_years_min"])))

        if criteria.get("delivery_year"):
            dy = criteria["delivery_year"].strip()
            if dy.lower() in ("immediate", "ready", "now", "فوري"):
                q = q.filter(or_(
                    CentralProperty.delivery_year.ilike("%فوري%"),
                    CentralProperty.delivery_year.ilike("%immediate%"),
                    CentralProperty.delivery_year.ilike("%ready%"),
                    CentralProperty.delivery_year.ilike("%now%"),
                ))
            else:
                q = q.filter(CentralProperty.delivery_year.ilike(f"%{dy}%"))

        if criteria.get("price_per_meter_max") is not None:
            q = q.filter(CentralProperty.price_per_meter <= Decimal(str(criteria["price_per_meter_max"])))

        # Order by tier, then distance from target price
        diff_expr = func.abs(CentralProperty.price - Decimal(str(target_price)))
        rows = q.order_by(tier_expr.asc(), diff_expr.asc()).limit(limit).all()

        matches = []
        for r in rows:
            tier = r.match_tier
            rel = None
            if tier == 2:
                rel = "Budget relaxed within ±20%"
            elif tier == 3:
                rel = "Budget relaxed within ±30%"
            matches.append(CandidateMatch(
                id=r.id,
                code=r.code,
                price=float(r.price) if r.price is not None else None,
                currency=r.currency or "EGP",
                property_type=r.property_type or "",
                city=r.city or "",
                address=r.address or "",
                bedrooms=r.bedrooms,
                bathrooms=r.bathrooms,
                area=float(r.area) if r.area is not None else None,
                area_unit=r.area_unit or "m2",
                down_payment=float(r.down_payment) if getattr(r, "down_payment", None) is not None else None,
                installments_years=float(r.installments_years) if getattr(r, "installments_years", None) is not None else None,
                delivery_year=getattr(r, "delivery_year", "") or "",
                price_per_meter=float(r.price_per_meter) if getattr(r, "price_per_meter", None) is not None else None,
                match_tier=tier,
                relaxation_applied=rel,
            ))

        return matches

    @classmethod
    def _execute_single_phase_search(
        cls, account: Optional[UserAccount], criteria: Dict[str, Any], match_tier: int = 1,
        relaxation_applied: Optional[str] = None, limit: int = 30
    ) -> List[CandidateMatch]:
        """Lightweight SQL search using base properties filters."""
        is_owner = not account or getattr(account, "role", None) == "owner"
        q = db.session.query(
            CentralProperty.id,
            CentralProperty.code,
            CentralProperty.price,
            CentralProperty.currency,
            CentralProperty.property_type,
            CentralProperty.city,
            CentralProperty.address,
            CentralProperty.bedrooms,
            CentralProperty.bathrooms,
            CentralProperty.area,
            CentralProperty.area_unit,
            CentralProperty.down_payment,
            CentralProperty.installments_years,
            CentralProperty.delivery_year,
            CentralProperty.price_per_meter,
        ).filter(
            CentralProperty.status == "published",
            CentralProperty.ai_enabled.is_(True),
            CentralProperty.availability == "available",
        )

        if not is_owner:
            q = q.join(
                PropertyAccess,
                (PropertyAccess.property_id == CentralProperty.id) & (PropertyAccess.account_id == account.id),
            )

        if criteria.get("property_id"):
            q = q.filter(CentralProperty.code.ilike(criteria["property_id"].strip()))

        from .search_feasibility import canonical_ptype, expand_location_tokens

        if criteria.get("property_type"):
            pt = criteria["property_type"].strip()
            canon = canonical_ptype(pt)
            q = q.filter(or_(
                CentralProperty.property_type.ilike(f"%{pt}%"),
                CentralProperty.property_type.ilike(f"%{canon}%"),
            ))

        trans = criteria.get("transaction")
        if trans in ("sale", "rent", "buy"):
            t_val = "sale" if trans in ("sale", "buy") else "rent"
            q = q.filter(CentralProperty.transaction == t_val)

        loc = criteria.get("city") or criteria.get("address")
        if loc:
            tokens = expand_location_tokens(loc)
            if tokens:
                q = q.filter(or_(*[
                    col.ilike(f"%{t}%")
                    for t in tokens
                    for col in (CentralProperty.city, CentralProperty.address, CentralProperty.title)
                ]))

        if criteria.get("district") and not loc:
            tokens = expand_location_tokens(criteria["district"])
            if tokens:
                q = q.filter(or_(*[
                    col.ilike(f"%{t}%")
                    for t in tokens
                    for col in (CentralProperty.city, CentralProperty.address, CentralProperty.title)
                ]))

        if criteria.get("price_min") is not None:
            q = q.filter(CentralProperty.price >= Decimal(str(criteria["price_min"])))

        if criteria.get("price_max") is not None:
            q = q.filter(CentralProperty.price <= Decimal(str(criteria["price_max"])))

        if criteria.get("bedrooms_min") is not None:
            q = q.filter(CentralProperty.bedrooms >= int(criteria["bedrooms_min"]))

        if criteria.get("bathrooms_min") is not None:
            q = q.filter(CentralProperty.bathrooms >= int(criteria["bathrooms_min"]))

        if criteria.get("size_min") is not None:
            q = q.filter(CentralProperty.area >= Decimal(str(criteria["size_min"])))

        if criteria.get("size_max") is not None:
            q = q.filter(CentralProperty.area <= Decimal(str(criteria["size_max"])))

        if criteria.get("down_payment_max") is not None:
            q = q.filter(CentralProperty.down_payment <= Decimal(str(criteria["down_payment_max"])))

        if criteria.get("installments_years_min") is not None:
            q = q.filter(CentralProperty.installments_years >= Decimal(str(criteria["installments_years_min"])))

        if criteria.get("delivery_year"):
            dy = criteria["delivery_year"].strip()
            if dy.lower() in ("immediate", "ready", "now", "فوري"):
                q = q.filter(or_(
                    CentralProperty.delivery_year.ilike("%فوري%"),
                    CentralProperty.delivery_year.ilike("%immediate%"),
                    CentralProperty.delivery_year.ilike("%ready%"),
                    CentralProperty.delivery_year.ilike("%now%"),
                ))
            else:
                q = q.filter(CentralProperty.delivery_year.ilike(f"%{dy}%"))

        if criteria.get("price_per_meter_max") is not None:
            q = q.filter(CentralProperty.price_per_meter <= Decimal(str(criteria["price_per_meter_max"])))

        rows = q.order_by(CentralProperty.price.asc().nulls_last()).limit(limit).all()
        return [
            CandidateMatch(
                id=r.id,
                code=r.code,
                price=float(r.price) if r.price is not None else None,
                currency=r.currency or "EGP",
                property_type=r.property_type or "",
                city=r.city or "",
                address=r.address or "",
                bedrooms=r.bedrooms,
                bathrooms=r.bathrooms,
                area=float(r.area) if r.area is not None else None,
                area_unit=r.area_unit or "m2",
                down_payment=float(r.down_payment) if getattr(r, "down_payment", None) is not None else None,
                installments_years=float(r.installments_years) if getattr(r, "installments_years", None) is not None else None,
                delivery_year=getattr(r, "delivery_year", "") or "",
                price_per_meter=float(r.price_per_meter) if getattr(r, "price_per_meter", None) is not None else None,
                match_tier=match_tier,
                relaxation_applied=relaxation_applied,
            )
            for r in rows
        ]

    @classmethod
    def _retrieve_full_client_properties(
        cls, account: Optional[UserAccount], ids: List[int], candidates: List[CandidateMatch]
    ) -> List[Dict[str, Any]]:
        """Two-step retrieval: Fetch full client-safe properties and media for given IDs only."""
        if not ids:
            return []

        props = CentralProperty.query.filter(CentralProperty.id.in_(ids)).all()
        prop_map = {p.id: p for p in props}

        # Retrieve media references for candidates
        media_map: Dict[int, List[PropertyMedia]] = {}
        media_rows = (
            PropertyMedia.query.filter(PropertyMedia.property_id.in_(ids))
            .order_by(PropertyMedia.id.asc())
            .all()
        )
        for m in media_rows:
            media_map.setdefault(m.property_id, []).append(m)

        serialized = []
        cand_map = {c.id: c for c in candidates}
        for pid in ids:
            p = prop_map.get(pid)
            if not p:
                continue
            cand = cand_map.get(pid)
            tier = cand.match_tier if cand else 1
            rel = cand.relaxation_applied if cand else None
            safe_dict = serialize_client_visible_property(
                p, media_list=media_map.get(p.id, []), viewer=account, match_tier=tier, relaxation_applied=rel
            )
            serialized.append(safe_dict)

        return serialized

    @classmethod
    def _rank_candidates(cls, properties: List[Dict[str, Any]], criteria: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Rank full candidates considering tier, Arabic keywords, features, and price proximity."""
        raw_text = criteria.get("text_query") or criteria.get("customer_message") or ""
        features = set(criteria.get("features") or [])
        keywords = extract_keywords(raw_text)

        def score(prop: Dict[str, Any]) -> Tuple[int, int, int, float]:
            tier = prop.get("match_tier", 1)
            # Count feature matches in description/title
            haystack = f"{prop.get('title', '')} {prop.get('description', '')} {prop.get('address', '')}"
            norm_haystack = normalize_arabic(haystack)

            feat_matches = 0
            for f in features:
                if normalize_arabic(f) in norm_haystack:
                    feat_matches += 1

            kw_matches = 0
            for kw in keywords:
                if normalize_arabic(kw) in norm_haystack:
                    kw_matches += 1

            # Proximity to target price if known
            price = prop.get("price") or 0.0
            target_p = criteria.get("target_price") or criteria.get("budget")
            price_diff = abs(price - float(target_p)) if target_p else price

            # Lower tier is better (1 > 2 > 3), higher matches is better, lower price difference is better
            return (tier, -feat_matches, -kw_matches, price_diff)

        return sorted(properties, key=score)
