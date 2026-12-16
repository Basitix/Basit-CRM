"""CoreChat Assistant Package."""
from .schema import (
    AppliedFilter,
    CoreChatDomain,
    CoreChatResponse,
    TypedFilter,
    FilterChange,
    ResultCard,
    QuickActionPill,
    HardStopError,
)
from .copilot import DEFAULT_STARTER_QUERIES, handle_stateless_query
from .planner import QueryPlanner
from .interpreter import interpret_query
from .executor import QueryExecutor
from .catalog import get_catalog, get_domain_metadata
from .geo import is_governorate, is_city, resolve_property_governorate, resolve_property_city

__all__ = [
    "AppliedFilter",
    "CoreChatDomain",
    "CoreChatResponse",
    "DEFAULT_STARTER_QUERIES",
    "TypedFilter",
    "FilterChange",
    "ResultCard",
    "QuickActionPill",
    "HardStopError",
    "QueryPlanner",
    "handle_stateless_query",
    "interpret_query",
    "QueryExecutor",
    "get_catalog",
    "get_domain_metadata",
    "is_governorate",
    "is_city",
    "resolve_property_governorate",
    "resolve_property_city",
]
