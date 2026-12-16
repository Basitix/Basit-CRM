"""CoreChat Data Models & Validation Schemas.

Strict contracts for:
- Typed filters and operators.
- AI interpretation proposals.
- Deterministic query planning contracts.
- Structured response payloads and interactive result cards.
"""
from dataclasses import dataclass, field, asdict
from enum import Enum
from typing import Any, Dict, List, Literal, Optional, Union
from pydantic import BaseModel, ConfigDict, Field, field_validator


class CoreChatDomain(str, Enum):
    PROPERTIES = "properties"
    CONTACTS = "contacts"
    DEMAND = "demand"
    AGENTS = "agents"
    MESSAGES = "messages"
    TASKS = "tasks"
    VIEWINGS = "viewings"
    GENERAL = "general"


class FilterOperator(str, Enum):
    # Text
    EQUALS = "equals"
    CONTAINS = "contains"
    STARTS_WITH = "starts_with"
    # Numbers
    GT = "gt"
    GTE = "gte"
    LT = "lt"
    LTE = "lte"
    BETWEEN = "between"
    # Dates
    BEFORE = "before"
    AFTER = "after"
    # Enumeration / Boolean / Presence
    IN = "in"
    NOT_IN = "not_in"
    EXISTS = "exists"


class FilterDataType(str, Enum):
    TEXT = "text"
    NUMBER = "number"
    DATE = "date"
    BOOLEAN = "boolean"
    ENUM = "enum"
    MULTISELECT = "multiselect"


class FilterOperationType(str, Enum):
    ADD = "add"
    MODIFY = "modify"
    REMOVE = "remove"
    CLEAR = "clear"


class TypedFilter(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str
    domain: str
    field: str
    operator: str
    value: Any
    data_type: str = "text"
    label: str
    display_value: str
    icon: str = "filter"
    removable: bool = True

    @field_validator("operator")
    @classmethod
    def validate_op(cls, v: str) -> str:
        clean = v.strip().lower()
        valid = {op.value for op in FilterOperator}
        if clean not in valid:
            return "equals"
        return clean


class FilterChange(BaseModel):
    model_config = ConfigDict(extra="ignore")

    operation: str = "add"
    domain: str
    field: str
    operator: str = "equals"
    value: Any = None
    data_type: str = "text"
    label: Optional[str] = None
    display_value: Optional[str] = None
    icon: Optional[str] = None


class CardAction(BaseModel):
    model_config = ConfigDict(extra="ignore")

    label: str
    action_type: str  # "navigate" | "open_chat" | "call" | "copy_code"
    target: str
    variant: str = "primary"  # "primary" | "secondary" | "ghost"
    icon: Optional[str] = None


class CardMetadataItem(BaseModel):
    label: str
    value: str
    is_bold: bool = False
    icon: Optional[str] = None


class ResultCard(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str
    card_type: str  # "property" | "contact" | "message" | "task" | "demand" | "agent"
    title: str
    subtitle: Optional[str] = None
    price_display: Optional[str] = None
    location: Optional[str] = None
    code: Optional[str] = None
    badge: Optional[str] = None
    badge_variant: str = "neutral"  # "neutral" | "success" | "warning" | "danger" | "info"
    meta_items: List[str] = Field(default_factory=list)
    metadata: List[CardMetadataItem] = Field(default_factory=list)
    actions: List[CardAction] = Field(default_factory=list)


class AppliedFilter(BaseModel):
    model_config = ConfigDict(extra="ignore")

    key: str
    label: str
    relaxed: bool = False


class CoreChatAIProposal(BaseModel):
    model_config = ConfigDict(extra="ignore")

    schema_version: str = "2.0"
    intent: str = "search"  # "search" | "aggregate" | "count" | "count_distinct" | "group_by" | "rank" | "compare" | "filter_update" | "restart" | "greeting" | "unsupported" | "clarification"
    domain: str = "properties"
    target_domains: List[str] = Field(default_factory=list)
    operation: Optional[str] = None  # "search" | "count" | "count_distinct" | "sum" | "avg" | "min" | "max" | "distribution" | "group_by" | "rank" | "compare" | "percentage"
    target_field: Optional[str] = None  # e.g. "governorate", "city", "price", "property_type"
    group_by_fields: List[str] = Field(default_factory=list)  # e.g. ["governorate"]
    order_by: Optional[str] = None
    order_direction: str = "desc"  # "asc" | "desc"
    limit: Optional[int] = None
    include_breakdown: bool = True
    comparison_targets: List[str] = Field(default_factory=list)
    filter_changes: List[FilterChange] = Field(default_factory=list)
    sort: List[Dict[str, Any]] = Field(default_factory=list)
    requires_clarification: bool = False
    clarification_prompt: Optional[str] = None


class QuickActionPill(BaseModel):
    id: str
    label: str
    icon: str
    query: str
    domain: str


class HardStopError(BaseModel):
    from_domain: str
    to_domain: str
    message: str


class CoreChatResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")

    schema_version: str = "3.0"
    request_id: str
    status: str  # "success" | "empty" | "chat" | "clarification" | "invalid_query" | "unauthorized" | "error"
    domain: str
    reply_text: str = ""
    headline: str = ""
    applied_filters: List[AppliedFilter] = Field(default_factory=list)
    suggested_queries: List[str] = Field(default_factory=list)
    summary: Optional[Dict[str, Any]] = None
    breakdown: Optional[List[Dict[str, Any]]] = None
    applied_assumptions: List[str] = Field(default_factory=list)
    query_plan: Optional[Dict[str, Any]] = None
    filters: List[TypedFilter] = Field(default_factory=list)
    filter_pills: List[Dict[str, Any]] = Field(default_factory=list)
    hard_stop_error: Optional[HardStopError] = None
    pagination: Dict[str, Any] = Field(default_factory=lambda: {"total": 0, "limit": 20, "offset": 0, "has_more": False})
    cards: List[ResultCard] = Field(default_factory=list)
    quick_action_pills: List[QuickActionPill] = Field(default_factory=list)
    execution_time_ms: Optional[float] = None
