"""CoreChat Deterministic Query Planner.

Sits between AI Interpretation and Database Execution.
Responsibilities:
1. Strict domain & field allowlisting.
2. Contradiction & impossible range detection (e.g. min_price > max_price).
3. "Hard Stop" domain switch enforcement vs legitimate cross-domain planning.
4. Filter normalization, reconciliation, and unique deterministic filter IDs.
"""
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set, Tuple

from .catalog import (
    CUSTOM_FIELD_TYPE_SPECS,
    OWNER_ONLY_CORE_FIELDS,
    PRIVATE_CORE_FIELDS,
    actor_can_view_private,
    get_visible_custom_fields,
    is_field_allowed,
    is_operation_allowed,
    strip_custom_prefix,
)
from .schema import (
    CoreChatDomain,
    CoreChatAIProposal,
    FilterDataType,
    FilterOperator,
    HardStopError,
    TypedFilter,
    FilterChange,
)

# Domain field metadata allowlist: (field_name -> (data_type, allowed_operators, default_label, icon))
ALLOWED_FIELDS = {
    CoreChatDomain.PROPERTIES.value: {
        "governorate": (FilterDataType.TEXT.value, {FilterOperator.EQUALS.value, FilterOperator.IN.value, FilterOperator.CONTAINS.value}, "Governorate", "🏛️"),
        "address": (FilterDataType.TEXT.value, {FilterOperator.CONTAINS.value, FilterOperator.EQUALS.value}, "Address", "📍"),
        "property_type": (FilterDataType.ENUM.value, {FilterOperator.EQUALS.value, FilterOperator.IN.value}, "Type", "🏢"),
        "transaction": (FilterDataType.ENUM.value, {FilterOperator.EQUALS.value}, "Purpose", "🏷️"),
        "price": (FilterDataType.NUMBER.value, {FilterOperator.LTE.value, FilterOperator.GTE.value, FilterOperator.EQUALS.value, FilterOperator.BETWEEN.value}, "Price", "💰"),
        "price_min": (FilterDataType.NUMBER.value, {FilterOperator.GTE.value, FilterOperator.EQUALS.value}, "Min Price", "💰"),
        "price_max": (FilterDataType.NUMBER.value, {FilterOperator.LTE.value, FilterOperator.EQUALS.value}, "Max Price", "💰"),
        "price_per_meter": (FilterDataType.NUMBER.value, {FilterOperator.LTE.value, FilterOperator.GTE.value, FilterOperator.EQUALS.value, FilterOperator.BETWEEN.value}, "Price / m²", "📏"),
        "down_payment": (FilterDataType.NUMBER.value, {FilterOperator.LTE.value, FilterOperator.GTE.value, FilterOperator.EQUALS.value, FilterOperator.BETWEEN.value}, "Down Payment", "💵"),
        "installments_years": (FilterDataType.NUMBER.value, {FilterOperator.GTE.value, FilterOperator.LTE.value, FilterOperator.EQUALS.value}, "Installment (years)", "📅"),
        "delivery_year": (FilterDataType.TEXT.value, {FilterOperator.EQUALS.value, FilterOperator.CONTAINS.value}, "Delivery", "🔑"),
        "finishing": (FilterDataType.TEXT.value, {FilterOperator.EQUALS.value, FilterOperator.IN.value, FilterOperator.CONTAINS.value}, "Finishing", "🎨"),
        "meters": (FilterDataType.TEXT.value, {FilterOperator.CONTAINS.value, FilterOperator.EQUALS.value, FilterOperator.IN.value}, "Meters", "⚡"),
        "build_year": (FilterDataType.NUMBER.value, {FilterOperator.EQUALS.value, FilterOperator.GTE.value, FilterOperator.LTE.value, FilterOperator.GT.value, FilterOperator.LT.value, FilterOperator.BETWEEN.value}, "Build Year", "🏗️"),
        "currency": (FilterDataType.ENUM.value, {FilterOperator.EQUALS.value, FilterOperator.IN.value}, "Currency", "💱"),
        "bedrooms": (FilterDataType.NUMBER.value, {FilterOperator.GTE.value, FilterOperator.LTE.value, FilterOperator.EQUALS.value, FilterOperator.BETWEEN.value}, "Bedrooms", "🛏️"),
        "bathrooms": (FilterDataType.NUMBER.value, {FilterOperator.GTE.value, FilterOperator.LTE.value, FilterOperator.EQUALS.value, FilterOperator.BETWEEN.value}, "Bathrooms", "🚿"),
        "area": (FilterDataType.NUMBER.value, {FilterOperator.GTE.value, FilterOperator.LTE.value, FilterOperator.EQUALS.value, FilterOperator.BETWEEN.value}, "Area", "📐"),
        "area_unit": (FilterDataType.ENUM.value, {FilterOperator.EQUALS.value, FilterOperator.IN.value}, "Area Unit", "📐"),
        "floor": (FilterDataType.TEXT.value, {FilterOperator.EQUALS.value, FilterOperator.IN.value, FilterOperator.CONTAINS.value, FilterOperator.GTE.value, FilterOperator.LTE.value, FilterOperator.BETWEEN.value}, "Floor", "🏢"),
        "furnishing": (FilterDataType.ENUM.value, {FilterOperator.EQUALS.value, FilterOperator.IN.value}, "Furnishing", "🛋️"),
        "availability": (FilterDataType.ENUM.value, {FilterOperator.EQUALS.value, FilterOperator.IN.value}, "Availability", "🟢"),
        "status": (FilterDataType.ENUM.value, {FilterOperator.EQUALS.value, FilterOperator.IN.value}, "Status", "⚡"),
        "code": (FilterDataType.TEXT.value, {FilterOperator.EQUALS.value, FilterOperator.CONTAINS.value}, "Code", "#️⃣"),
        "title": (FilterDataType.TEXT.value, {FilterOperator.CONTAINS.value, FilterOperator.EQUALS.value}, "Title", "🏷️"),
        "description": (FilterDataType.TEXT.value, {FilterOperator.CONTAINS.value}, "Description", "📄"),
        "ad": (FilterDataType.TEXT.value, {FilterOperator.CONTAINS.value}, "Ad", "📢"),
        "source": (FilterDataType.TEXT.value, {FilterOperator.EQUALS.value, FilterOperator.CONTAINS.value, FilterOperator.IN.value}, "Source", "🔗"),
        "inventory": (FilterDataType.TEXT.value, {FilterOperator.EQUALS.value, FilterOperator.IN.value, FilterOperator.CONTAINS.value}, "Inventory", "📦"),
        "search_text": (FilterDataType.TEXT.value, {FilterOperator.CONTAINS.value}, "Search", "🔍"),
        "payment_type": (FilterDataType.ENUM.value, {FilterOperator.EQUALS.value}, "Payment", "💳"),
        "has_media": (FilterDataType.BOOLEAN.value, {FilterOperator.EQUALS.value}, "Has Media", "🖼️"),
        "created_at": (FilterDataType.DATE.value, {FilterOperator.EQUALS.value, FilterOperator.BEFORE.value, FilterOperator.AFTER.value, FilterOperator.GTE.value, FilterOperator.LTE.value, FilterOperator.BETWEEN.value}, "Created Date", "📅"),
        "updated_at": (FilterDataType.DATE.value, {FilterOperator.EQUALS.value, FilterOperator.BEFORE.value, FilterOperator.AFTER.value, FilterOperator.GTE.value, FilterOperator.LTE.value, FilterOperator.BETWEEN.value}, "Updated Date", "📅"),
        "published_at": (FilterDataType.DATE.value, {FilterOperator.EQUALS.value, FilterOperator.BEFORE.value, FilterOperator.AFTER.value, FilterOperator.GTE.value, FilterOperator.LTE.value, FilterOperator.BETWEEN.value}, "Published Date", "📅"),
        "contact_info": (FilterDataType.TEXT.value, {FilterOperator.CONTAINS.value, FilterOperator.EQUALS.value, FilterOperator.EXISTS.value}, "Contact Info", "🔒"),
        "is_incomplete": (FilterDataType.BOOLEAN.value, {FilterOperator.EQUALS.value}, "Incomplete", "⚠️"),
        "ai_enabled": (FilterDataType.BOOLEAN.value, {FilterOperator.EQUALS.value}, "AI Enabled", "🤖"),
        "has_facebook_urls": (FilterDataType.BOOLEAN.value, {FilterOperator.EQUALS.value}, "Facebook Linked", "🔗"),
        "created_by_code": (FilterDataType.TEXT.value, {FilterOperator.EQUALS.value, FilterOperator.CONTAINS.value}, "Created By", "👤"),
    },
    CoreChatDomain.CONTACTS.value: {
        "name": (FilterDataType.TEXT.value, {FilterOperator.CONTAINS.value, FilterOperator.EQUALS.value}, "Name", "👤"),
        "phone": (FilterDataType.TEXT.value, {FilterOperator.CONTAINS.value, FilterOperator.EQUALS.value}, "Phone", "📞"),
        "label": (FilterDataType.TEXT.value, {FilterOperator.CONTAINS.value}, "Label", "🏷️"),
        "notes": (FilterDataType.TEXT.value, {FilterOperator.CONTAINS.value}, "Notes", "📝"),
        "status": (FilterDataType.ENUM.value, {FilterOperator.EQUALS.value}, "Status", "🏷️"),
        "assigned_agent": (FilterDataType.TEXT.value, {FilterOperator.EQUALS.value, FilterOperator.CONTAINS.value}, "Assigned Agent", "👤"),
        "source": (FilterDataType.TEXT.value, {FilterOperator.EQUALS.value, FilterOperator.CONTAINS.value}, "Source", "🔗"),
        "property_id": (FilterDataType.NUMBER.value, {FilterOperator.EQUALS.value}, "Property Interest", "🏢"),
        "property_type": (FilterDataType.ENUM.value, {FilterOperator.EQUALS.value}, "Interested Type", "🏢"),
        "city": (FilterDataType.TEXT.value, {FilterOperator.EQUALS.value, FilterOperator.CONTAINS.value}, "Client City", "📍"),
        "budget_min": (FilterDataType.NUMBER.value, {FilterOperator.GTE.value, FilterOperator.EQUALS.value}, "Min Budget", "💰"),
        "budget_max": (FilterDataType.NUMBER.value, {FilterOperator.LTE.value, FilterOperator.EQUALS.value}, "Max Budget", "💰"),
        "requirement_status": (FilterDataType.ENUM.value, {FilterOperator.EQUALS.value}, "Requirement Status", "✅"),
    },
    CoreChatDomain.DEMAND.value: {
        "metric": (FilterDataType.ENUM.value, {FilterOperator.EQUALS.value}, "Demand Metric", "📊"),
        "governorate": (FilterDataType.TEXT.value, {FilterOperator.EQUALS.value, FilterOperator.CONTAINS.value}, "Target Governorate", "🏛️"),
        "city": (FilterDataType.TEXT.value, {FilterOperator.EQUALS.value, FilterOperator.CONTAINS.value}, "Target City", "📍"),
        "address": (FilterDataType.TEXT.value, {FilterOperator.CONTAINS.value, FilterOperator.EQUALS.value}, "Target Address", "📍"),
        "property_type": (FilterDataType.ENUM.value, {FilterOperator.EQUALS.value, FilterOperator.IN.value}, "Property Type", "🏢"),
        "budget_min": (FilterDataType.NUMBER.value, {FilterOperator.GTE.value, FilterOperator.LTE.value, FilterOperator.EQUALS.value}, "Min Budget", "💰"),
        "budget_max": (FilterDataType.NUMBER.value, {FilterOperator.LTE.value, FilterOperator.GTE.value, FilterOperator.EQUALS.value}, "Max Budget", "💰"),
        "budget": (FilterDataType.NUMBER.value, {FilterOperator.LTE.value, FilterOperator.GTE.value, FilterOperator.EQUALS.value, FilterOperator.BETWEEN.value}, "Budget", "💰"),
        "area_min": (FilterDataType.NUMBER.value, {FilterOperator.GTE.value, FilterOperator.LTE.value, FilterOperator.EQUALS.value}, "Min Area", "📐"),
        "area_max": (FilterDataType.NUMBER.value, {FilterOperator.LTE.value, FilterOperator.GTE.value, FilterOperator.EQUALS.value}, "Max Area", "📐"),
        "bedrooms": (FilterDataType.NUMBER.value, {FilterOperator.GTE.value, FilterOperator.LTE.value, FilterOperator.EQUALS.value}, "Bedrooms", "🛏️"),
        "bathrooms": (FilterDataType.NUMBER.value, {FilterOperator.GTE.value, FilterOperator.LTE.value, FilterOperator.EQUALS.value}, "Bathrooms", "🚿"),
        "intent": (FilterDataType.ENUM.value, {FilterOperator.EQUALS.value}, "Intent", "🏷️"),
        "purpose": (FilterDataType.ENUM.value, {FilterOperator.EQUALS.value}, "Purpose", "🎯"),
        "payment_preference": (FilterDataType.ENUM.value, {FilterOperator.EQUALS.value}, "Payment Preference", "💳"),
        "status": (FilterDataType.ENUM.value, {FilterOperator.EQUALS.value, FilterOperator.IN.value}, "Status", "✅"),
        "notes": (FilterDataType.TEXT.value, {FilterOperator.CONTAINS.value}, "Notes", "📝"),
        "time_range": (FilterDataType.ENUM.value, {FilterOperator.EQUALS.value}, "Time Window", "📅"),
    },
    CoreChatDomain.AGENTS.value: {
        "agent": (FilterDataType.TEXT.value, {FilterOperator.EQUALS.value, FilterOperator.CONTAINS.value}, "Agent", "👤"),
        "metric": (FilterDataType.ENUM.value, {FilterOperator.EQUALS.value}, "Metric", "📈"),
        "status": (FilterDataType.ENUM.value, {FilterOperator.EQUALS.value}, "Account Status", "🟢"),
        "time_range": (FilterDataType.ENUM.value, {FilterOperator.EQUALS.value}, "Time Window", "📅"),
        "pending_tasks": (FilterDataType.NUMBER.value, {FilterOperator.GTE.value, FilterOperator.LTE.value}, "Pending Tasks", "📋"),
        "unanswered_conversations": (FilterDataType.NUMBER.value, {FilterOperator.GTE.value, FilterOperator.LTE.value}, "Unanswered Chats", "⏳"),
    },
    CoreChatDomain.MESSAGES.value: {
        "body": (FilterDataType.TEXT.value, {FilterOperator.CONTAINS.value}, "Message Text", "💬"),
        "read_state": (FilterDataType.ENUM.value, {FilterOperator.EQUALS.value}, "Status", "📩"),
        "direction": (FilterDataType.ENUM.value, {FilterOperator.EQUALS.value}, "Direction", "🔄"),
        "source": (FilterDataType.ENUM.value, {FilterOperator.EQUALS.value}, "Source", "🤖"),
        "sender": (FilterDataType.TEXT.value, {FilterOperator.CONTAINS.value}, "Sender", "👤"),
        "agent": (FilterDataType.TEXT.value, {FilterOperator.EQUALS.value, FilterOperator.CONTAINS.value}, "Agent", "👤"),
        "unanswered": (FilterDataType.ENUM.value, {FilterOperator.EQUALS.value}, "Unanswered", "⏳"),
        "waiting_time": (FilterDataType.ENUM.value, {FilterOperator.EQUALS.value}, "Waiting Time", "⏰"),
        "human_responded": (FilterDataType.ENUM.value, {FilterOperator.EQUALS.value}, "Human Response", "🧑‍💼"),
        "msg_type": (FilterDataType.ENUM.value, {FilterOperator.EQUALS.value, FilterOperator.IN.value}, "Message Type", "📎"),
        "has_phone": (FilterDataType.BOOLEAN.value, {FilterOperator.EQUALS.value}, "Has Phone", "📞"),
        "date": (FilterDataType.DATE.value, {FilterOperator.EQUALS.value, FilterOperator.BEFORE.value, FilterOperator.AFTER.value, FilterOperator.BETWEEN.value}, "Date", "📅"),
    },
    CoreChatDomain.TASKS.value: {
        "title": (FilterDataType.TEXT.value, {FilterOperator.CONTAINS.value}, "Task", "📋"),
        "description": (FilterDataType.TEXT.value, {FilterOperator.CONTAINS.value}, "Description", "📄"),
        "notes": (FilterDataType.TEXT.value, {FilterOperator.CONTAINS.value}, "Notes", "📝"),
        "property_code": (FilterDataType.TEXT.value, {FilterOperator.EQUALS.value, FilterOperator.CONTAINS.value}, "Property Code", "#️⃣"),
        "kind": (FilterDataType.ENUM.value, {FilterOperator.EQUALS.value}, "Kind", "📌"),
        "status": (FilterDataType.ENUM.value, {FilterOperator.EQUALS.value, FilterOperator.IN.value}, "Status", "⚡"),
        "priority": (FilterDataType.ENUM.value, {FilterOperator.EQUALS.value}, "Priority", "🔥"),
        "agent": (FilterDataType.TEXT.value, {FilterOperator.EQUALS.value, FilterOperator.CONTAINS.value}, "Agent", "👤"),
        "overdue": (FilterDataType.ENUM.value, {FilterOperator.EQUALS.value}, "Overdue", "⚠️"),
        "due": (FilterDataType.ENUM.value, {FilterOperator.EQUALS.value}, "Due Window", "⏰"),
        "owner_attention": (FilterDataType.ENUM.value, {FilterOperator.EQUALS.value}, "Owner Attention", "🚨"),
        "metric": (FilterDataType.ENUM.value, {FilterOperator.EQUALS.value}, "Metric", "📊"),
        "due_date": (FilterDataType.DATE.value, {FilterOperator.EQUALS.value, FilterOperator.BEFORE.value, FilterOperator.AFTER.value, FilterOperator.BETWEEN.value}, "Due Date", "⏰"),
    },
}

# Cross-domain relationship paths that are legally permitted without a hard-stop
LEGITIMATE_CROSS_DOMAINS = {
    (CoreChatDomain.CONTACTS.value, CoreChatDomain.PROPERTIES.value),
    (CoreChatDomain.PROPERTIES.value, CoreChatDomain.CONTACTS.value),
    (CoreChatDomain.MESSAGES.value, CoreChatDomain.CONTACTS.value),
    (CoreChatDomain.CONTACTS.value, CoreChatDomain.MESSAGES.value),
    (CoreChatDomain.TASKS.value, CoreChatDomain.PROPERTIES.value),
    (CoreChatDomain.DEMAND.value, CoreChatDomain.PROPERTIES.value),
    (CoreChatDomain.PROPERTIES.value, CoreChatDomain.DEMAND.value),
    (CoreChatDomain.DEMAND.value, CoreChatDomain.CONTACTS.value),
    (CoreChatDomain.CONTACTS.value, CoreChatDomain.DEMAND.value),
    (CoreChatDomain.AGENTS.value, CoreChatDomain.TASKS.value),
    (CoreChatDomain.TASKS.value, CoreChatDomain.AGENTS.value),
    (CoreChatDomain.AGENTS.value, CoreChatDomain.MESSAGES.value),
    (CoreChatDomain.MESSAGES.value, CoreChatDomain.AGENTS.value),
    (CoreChatDomain.AGENTS.value, CoreChatDomain.CONTACTS.value),
    (CoreChatDomain.CONTACTS.value, CoreChatDomain.AGENTS.value),
}


@dataclass
class PlanResult:
    is_valid: bool
    status: str  # "success" | "hard_stop" | "invalid_query" | "empty"
    domain: str
    headline: str
    filters: List[TypedFilter]
    operation: str = "search"  # "search" | "count" | "count_distinct" | "sum" | "avg" | "min" | "max" | "distribution" | "group_by" | "rank" | "compare" | "percentage"
    target_field: Optional[str] = None
    group_by_fields: List[str] = field(default_factory=list)
    order_by: Optional[str] = None
    order_direction: str = "desc"
    limit: Optional[int] = None
    include_breakdown: bool = True
    applied_assumptions: List[str] = field(default_factory=list)
    hard_stop_error: Optional[HardStopError] = None
    contradiction_message: Optional[str] = None


class QueryPlanner:
    """Validates filters, detects contradictions, and manages domain routing."""

    @classmethod
    def plan(
        cls,
        target_domain: str,
        active_domain: Optional[str],
        active_filters: List[TypedFilter],
        filter_changes: List[FilterChange],
        proposal: Optional[CoreChatAIProposal] = None,
        actor: Any = None,
    ) -> PlanResult:
        domain = target_domain or active_domain or CoreChatDomain.PROPERTIES.value

        # 1. Check Hard-Stop Domain Collision
        if active_domain and active_filters and target_domain and target_domain != active_domain:
            pair = (active_domain, target_domain)
            if pair not in LEGITIMATE_CROSS_DOMAINS:
                from_label = active_domain.capitalize()
                to_label = target_domain.capitalize()
                return PlanResult(
                    is_valid=False,
                    status="hard_stop",
                    domain=active_domain,
                    headline="Domain conflict detected.",
                    filters=active_filters,
                    hard_stop_error=HardStopError(
                        from_domain=from_label,
                        to_domain=to_label,
                        message=f"You are currently filtering {from_label}. To search for {to_label}, please click Restart.",
                    ),
                )

        # 2. Reconcile Filters (Additions, Modifications, Removals)
        reconciled_filters = cls._reconcile_filters(domain, active_filters, filter_changes, actor=actor)

        # 3. Detect Contradictions and Impossible Ranges
        contradiction = cls._detect_contradictions(domain, reconciled_filters)
        if contradiction:
            return PlanResult(
                is_valid=False,
                status="invalid_query",
                domain=domain,
                headline=contradiction,
                filters=reconciled_filters,
                contradiction_message=contradiction,
            )

        # 4. Extract Analytical Intent and Operation Parameters
        operation = "search"
        target_field = None
        group_by_fields = []
        order_by = None
        order_direction = "desc"
        limit = None
        include_breakdown = True
        applied_assumptions: List[str] = []

        if proposal:
            if proposal.operation:
                operation = proposal.operation.lower()
            elif proposal.intent in ("aggregate", "count", "count_distinct", "group_by", "rank", "compare", "percentage"):
                operation = proposal.intent.lower()

            target_field = proposal.target_field
            group_by_fields = list(proposal.group_by_fields or [])
            order_by = proposal.order_by
            order_direction = proposal.order_direction or "desc"
            limit = proposal.limit
            include_breakdown = proposal.include_breakdown

            # Validate analytical operation against schema catalog
            if operation != "search":
                if not is_operation_allowed(domain, operation, target_field, actor=actor):
                    # Gracefully fallback to search if domain doesn't support the raw operation
                    operation = "search"

        # Apply transparent scope assumptions for inventory queries
        if domain == CoreChatDomain.PROPERTIES.value:
            has_avail = any(f.field == "availability" for f in reconciled_filters)
            if not has_avail and operation != "search":
                applied_assumptions.append("Scoped to currently available properties (availability='available')")

        headline = f"Searching {domain}..."
        if operation == "count_distinct":
            headline = f"Counting distinct {target_field or 'values'} in {domain}..."
        elif operation == "avg":
            headline = f"Calculating average {target_field or 'amount'} in {domain}..."
        elif operation in ("count", "aggregate"):
            headline = f"Calculating statistics for {domain}..."

        return PlanResult(
            is_valid=True,
            status="success",
            domain=domain,
            headline=headline,
            filters=reconciled_filters,
            operation=operation,
            target_field=target_field,
            group_by_fields=group_by_fields,
            order_by=order_by,
            order_direction=order_direction,
            limit=limit,
            include_breakdown=include_breakdown,
            applied_assumptions=applied_assumptions,
        )

    @classmethod
    def _reconcile_filters(
        cls,
        domain: str,
        active_filters: List[TypedFilter],
        filter_changes: List[FilterChange],
        actor: Any = None,
    ) -> List[TypedFilter]:
        # Key: (domain, field, operator) -> TypedFilter
        filter_map: Dict[Tuple[str, str, str], TypedFilter] = {}
        for f in active_filters:
            key = (f.domain, f.field, f.operator)
            filter_map[key] = f

        allowed_domain_fields = dict(ALLOWED_FIELDS.get(domain, {}))
        is_owner = getattr(actor, "role", None) == "owner"
        can_priv = actor_can_view_private(actor)

        # Enforce RBAC on sensitive core property fields
        if domain == CoreChatDomain.PROPERTIES.value:
            if not is_owner:
                for restricted in OWNER_ONLY_CORE_FIELDS:
                    allowed_domain_fields.pop(restricted, None)
            if not can_priv:
                for priv_field in PRIVATE_CORE_FIELDS:
                    allowed_domain_fields.pop(priv_field, None)

        # Dynamically register visible CustomFieldDefinitions for properties when actor is known
        dynamic_custom_meta: Dict[str, Tuple[str, Set[str], str, str]] = {}
        if domain == CoreChatDomain.PROPERTIES.value and actor is not None:
            for cdef in get_visible_custom_fields(actor):
                spec = CUSTOM_FIELD_TYPE_SPECS.get(cdef.data_type, CUSTOM_FIELD_TYPE_SPECS["text"])
                meta_tuple = (
                    spec["planner_type"],
                    set(spec["operators"]),
                    cdef.label or cdef.key,
                    spec["icon"],
                )
                dynamic_custom_meta[f"custom:{cdef.key.lower()}"] = meta_tuple
                # Also allow bare key when not colliding with an existing core field
                if cdef.key.lower() not in allowed_domain_fields:
                    dynamic_custom_meta[cdef.key.lower()] = meta_tuple

        for ch in filter_changes:
            op = ch.operation.lower()
            raw_field = ch.field.strip().lower()
            field_name = raw_field

            field_meta = allowed_domain_fields.get(field_name)
            if field_meta is None and domain == CoreChatDomain.PROPERTIES.value:
                # Try dynamic custom field lookup ('custom:key', 'custom__key', or bare 'key')
                if field_name in dynamic_custom_meta:
                    field_meta = dynamic_custom_meta[field_name]
                else:
                    stripped = strip_custom_prefix(field_name)
                    prefixed = f"custom:{stripped}"
                    if prefixed in dynamic_custom_meta:
                        field_name = prefixed
                        field_meta = dynamic_custom_meta[prefixed]

            # Ignore fields not in allowlist
            if field_meta is None:
                continue

            data_type = field_meta[0]
            allowed_ops = field_meta[1]
            filter_op = ch.operator if ch.operator in allowed_ops else next(iter(allowed_ops))

            key = (domain, field_name, filter_op)

            if op == "remove":
                filter_map.pop(key, None)
                # Also remove opposite operators if field is single-valued
                if field_name in ("governorate", "city", "property_type", "transaction", "read_state", "metric", "agent", "status", "unanswered", "waiting_time", "time_range", "furnishing", "floor", "inventory"):
                    to_del = [k for k in filter_map if k[0] == domain and k[1] == field_name]
                    for k in to_del:
                        filter_map.pop(k, None)
            elif op == "clear":
                filter_map = {k: v for k, v in filter_map.items() if k[0] != domain}
            else:  # "add" or "modify"
                norm_type = FilterDataType.BOOLEAN.value if filter_op == FilterOperator.EXISTS.value else data_type
                val = cls._normalize_value(norm_type, ch.value)
                if val is None:
                    continue

                display_val = ch.display_value or cls._format_display_value(field_name, val, norm_type)
                label = ch.label or field_meta[2]
                icon = ch.icon or field_meta[3]
                filter_id = f"{domain}_{field_name}_{filter_op}_{str(val).replace(' ', '_').lower()}"

                # Replace existing single-valued field filters (e.g. updating city from Cairo to Mansoura)
                if field_name in ("governorate", "city", "property_type", "transaction", "finishing", "read_state", "metric", "agent", "status", "unanswered", "waiting_time", "time_range", "furnishing"):
                    to_del = [k for k in filter_map if k[0] == domain and k[1] == field_name]
                    for k in to_del:
                        filter_map.pop(k, None)

                filter_map[key] = TypedFilter(
                    id=filter_id,
                    domain=domain,
                    field=field_name,
                    operator=filter_op,
                    value=val,
                    data_type=norm_type,
                    label=label,
                    display_value=display_val,
                    icon=icon,
                    removable=True,
                )

        return list(filter_map.values())

    @classmethod
    def _normalize_value(cls, data_type: str, val: Any) -> Any:
        if val is None:
            return None
        if data_type == FilterDataType.BOOLEAN.value:
            if isinstance(val, bool):
                return val
            s = str(val).strip().lower()
            if s in ("true", "1", "yes", "y", "نعم"):
                return True
            if s in ("false", "0", "no", "n", "لا"):
                return False
            return None
        if isinstance(val, dict) and ("min" in val or "max" in val or "from" in val or "to" in val):
            lo = val.get("min", val.get("from"))
            hi = val.get("max", val.get("to"))
            pair = [cls._normalize_value(data_type, lo), cls._normalize_value(data_type, hi)]
            return pair if all(x is not None for x in pair) else None
        if isinstance(val, list):
            items = [cls._normalize_value(data_type, x) for x in val]
            items = [x for x in items if x is not None]
            return items if items else None
        if data_type == FilterDataType.NUMBER.value:
            if isinstance(val, str) and re.search(r"\d\s*(?:-|–|to|الى|ل)\s*\d", val):
                parts = re.split(r"\s*(?:-|–|to|الى|ل)\s*", val.strip(), maxsplit=1)
                if len(parts) == 2:
                    p1 = cls._normalize_value(data_type, parts[0])
                    p2 = cls._normalize_value(data_type, parts[1])
                    if p1 is not None and p2 is not None:
                        return [min(p1, p2), max(p1, p2)]
            try:
                # Remove currency or commas
                if isinstance(val, str):
                    clean = val.replace(",", "").replace("EGP", "").replace("ج.م", "").strip()
                    val = float(clean)
                num = float(val)
                return int(num) if num.is_integer() else num
            except (ValueError, TypeError):
                return None
        elif data_type == FilterDataType.DATE.value:
            s = str(val).strip()
            return s if s else None
        elif data_type in (FilterDataType.TEXT.value, FilterDataType.MULTISELECT.value):
            s = str(val).strip()
            return s if s else None
        elif data_type == FilterDataType.ENUM.value:
            return str(val).strip().lower()
        return val

    @classmethod
    def _format_display_value(cls, field_name: str, val: Any, data_type: str) -> str:
        if field_name == "price_per_meter":
            try:
                num = float(val)
                return f"{int(round(num)):,} EGP/m²"
            except (ValueError, TypeError):
                return f"{val} EGP/m²"
        if field_name == "down_payment":
            try:
                num = float(val)
                return f"{int(round(num)):,} EGP"
            except (ValueError, TypeError):
                return f"{val} EGP"
        if field_name == "installments_years":
            return f"{val} Years"
        if field_name == "delivery_year":
            return str(val)
        if field_name == "finishing":
            return ", ".join(str(x) for x in val) if isinstance(val, list) else str(val)
        if field_name == "meters":
            return ", ".join(str(x) for x in val) if isinstance(val, list) else str(val)
        if field_name == "build_year":
            if isinstance(val, list) and len(val) == 2:
                return f"{val[0]}–{val[1]}"
            return str(val)
        if "price" in field_name or field_name == "price":
            if isinstance(val, list) and len(val) == 2:
                try:
                    return f"{int(round(float(val[0]))):,}–{int(round(float(val[1]))):,} EGP"
                except (ValueError, TypeError):
                    return f"{val[0]}–{val[1]} EGP"
            try:
                num = float(val)
                return f"{int(round(num)):,} EGP"
            except (ValueError, TypeError):
                return f"{val} EGP"
        if field_name == "bedrooms":
            return f"{val} Beds"
        if field_name == "bathrooms":
            return f"{val} Baths"
        if field_name == "area":
            if isinstance(val, list) and len(val) == 2:
                return f"{val[0]}–{val[1]} m²"
            return f"{val} m²"
        if field_name == "read_state":
            return "Unread" if str(val).lower() == "unread" else "Read"
        if field_name == "transaction":
            return "For Sale" if str(val).lower() in ("sale", "buy") else "For Rent"
        return str(val).title()

    @classmethod
    def _detect_contradictions(cls, domain: str, filters: List[TypedFilter]) -> Optional[str]:
        """Detect contradictory conditions before executing database queries."""
        prices_min = [f.value for f in filters if f.field in ("price", "price_min") and f.operator in (FilterOperator.GTE.value, FilterOperator.GT.value)]
        prices_max = [f.value for f in filters if f.field in ("price", "price_max") and f.operator in (FilterOperator.LTE.value, FilterOperator.LT.value)]

        if prices_min and prices_max:
            min_val = max(prices_min)
            max_val = min(prices_max)
            if min_val > max_val:
                return f"Contradiction: Minimum price ({min_val:,.0f} EGP) cannot exceed Maximum price ({max_val:,.0f} EGP)."

        beds_min = [f.value for f in filters if f.field == "bedrooms" and f.operator in (FilterOperator.GTE.value, FilterOperator.GT.value)]
        beds_max = [f.value for f in filters if f.field == "bedrooms" and f.operator in (FilterOperator.LTE.value, FilterOperator.LT.value)]
        if beds_min and beds_max:
            if max(beds_min) > min(beds_max):
                return f"Contradiction: Minimum bedrooms ({max(beds_min)}) exceeds maximum bedrooms ({min(beds_max)})."

        area_min = [f.value for f in filters if f.field == "area" and f.operator in (FilterOperator.GTE.value, FilterOperator.GT.value)]
        area_max = [f.value for f in filters if f.field == "area" and f.operator in (FilterOperator.LTE.value, FilterOperator.LT.value)]
        if area_min and area_max:
            if max(area_min) > min(area_max):
                return f"Contradiction: Minimum area ({max(area_min)} m²) exceeds maximum area ({min(area_max)} m²)."

        year_min = [f.value for f in filters if f.field == "build_year" and f.operator in (FilterOperator.GTE.value, FilterOperator.GT.value)]
        year_max = [f.value for f in filters if f.field == "build_year" and f.operator in (FilterOperator.LTE.value, FilterOperator.LT.value)]
        if year_min and year_max:
            if max(year_min) > min(year_max):
                return f"Contradiction: Minimum build year ({max(year_min)}) exceeds maximum build year ({min(year_max)})."

        # Generic numeric contradiction check across all remaining numeric/custom fields
        checked_fields = {"price", "price_min", "price_max", "bedrooms", "area", "build_year"}
        by_field: Dict[str, List[TypedFilter]] = {}
        for f in filters:
            if f.field not in checked_fields and f.data_type == FilterDataType.NUMBER.value:
                by_field.setdefault(f.field, []).append(f)
        for fname, flist in by_field.items():
            mins = [float(f.value) for f in flist if f.operator in (FilterOperator.GTE.value, FilterOperator.GT.value) and isinstance(f.value, (int, float))]
            maxs = [float(f.value) for f in flist if f.operator in (FilterOperator.LTE.value, FilterOperator.LT.value) and isinstance(f.value, (int, float))]
            if mins and maxs and max(mins) > min(maxs):
                return f"Contradiction: Minimum {fname} ({max(mins)}) exceeds maximum {fname} ({min(maxs)})."

        return None
