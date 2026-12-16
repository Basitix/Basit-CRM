"""Entity optimistic concurrency (base_version -> 409 Conflict), append-only change_log, and v1 merge-rules seam."""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Callable

from flask import has_request_context, request

from .errors import ApiError
from .extensions import db
from .models import ChangeLog, utcnow


def _json_safe(val: Any) -> Any:
    if isinstance(val, Decimal):
        return float(val)
    if isinstance(val, dict):
        return {str(k): _json_safe(v) for k, v in val.items()}
    if isinstance(val, (list, tuple, set)):
        return [_json_safe(v) for v in val]
    if hasattr(val, "isoformat"):
        return val.isoformat()
    return val


def extract_base_version(data: dict | None) -> int | None:
    """Read optional optimistic-lock base_version from request JSON body or If-Match header."""
    raw = None
    if isinstance(data, dict) and "base_version" in data:
        raw = data.get("base_version")
    elif has_request_context():
        hdr = (request.headers.get("If-Match") or "").strip().strip('"')
        if hdr.startswith("W/"):
            hdr = hdr[2:].strip('"')
        if hdr:
            raw = hdr
    if raw is None or raw == "":
        return None
    if isinstance(raw, bool):
        raise ApiError(400, "invalid_base_version", "base_version must be a positive integer.")
    try:
        parsed = int(raw)
    except (TypeError, ValueError):
        raise ApiError(400, "invalid_base_version", "base_version must be a positive integer.") from None
    if parsed < 1:
        raise ApiError(400, "invalid_base_version", "base_version must be a positive integer.")
    return parsed


def check_base_version(
    record: Any,
    data: dict | None,
    *,
    current_serializer: Callable[[], dict[str, Any]],
) -> int | None:
    """Verify optimistic concurrency token when supplied; raise 409 Conflict with current record on mismatch."""
    base_version = extract_base_version(data)
    if base_version is None:
        return None
    current_version = int(getattr(record, "version", 1) or 1)
    if base_version != current_version:
        raise ApiError(
            409,
            "version_conflict",
            "This record changed since you opened it.",
            extra={
                "current": current_serializer(),
                "current_version": current_version,
                "base_version": base_version,
            },
        )
    return base_version


def _current_device_id(explicit: str | None = None) -> str | None:
    if explicit:
        return str(explicit)[:64]
    if has_request_context():
        hdr = (request.headers.get("X-Device-Id") or "").strip()
        if hdr:
            return hdr[:64]
    return None


def bump_and_log(
    entity: str,
    record: Any,
    actor: Any,
    changes: dict[str, Any],
    *,
    entity_id: str | int | None = None,
    bump: bool = True,
    device_id: str | None = None,
) -> ChangeLog:
    """Bump entity version + server updated_at/updated_by and append an immutable change_log row."""
    now = utcnow()
    if bump:
        record.version = int(getattr(record, "version", 1) or 1) + 1
    else:
        record.version = int(getattr(record, "version", 1) or 1)
    if hasattr(record, "updated_at"):
        record.updated_at = now
    if hasattr(record, "updated_by"):
        record.updated_by = actor.account_code if actor is not None else None

    entry = ChangeLog(
        entity=str(entity)[:32],
        entity_id=str(entity_id if entity_id is not None else getattr(record, "id", ""))[:64],
        version=int(record.version),
        author_code=actor.account_code if actor is not None else None,
        author_role=actor.role if actor is not None else None,
        changes=_json_safe(changes or {}),
        device_id=_current_device_id(device_id),
        created_at=now,
    )
    db.session.add(entry)
    return entry


# ---------------- Section 12: Merge-rules framework seam (disabled in v1) ----------------
OFFLINE_WRITES_ENABLED = False

# Configurable per-entity / per-field resolver chains for future offline write sync.
MERGE_POLICY: dict[str, list[str]] = {
    "default": ["permission_gate", "field_merge", "needs_human"],
    "property.price": ["permission_gate", "role_rank", "needs_human"],
    "property.notes": ["permission_gate", "field_merge", "latest_server_time"],
    "client": ["permission_gate", "needs_human"],
}

EFFECTIVE_V1_POLICY: tuple[str, ...] = ("reject_offline_writes",)


@dataclass(frozen=True)
class ChangeEnvelope:
    entity: str
    id: str | int
    base_version: int
    changes: dict[str, Any]
    author: dict[str, Any]
    device_id: str = ""
    client_time: str = ""


@dataclass(frozen=True)
class MergeDecision:
    action: str  # "reject" | "accept" | "needs_human"
    resolver: str
    reason: str
    merged_changes: dict[str, Any] = field(default_factory=dict)


def _reject_offline_writes(_change: ChangeEnvelope, _current: Any, _history: list[Any]) -> MergeDecision:
    return MergeDecision(
        action="reject",
        resolver="reject_offline_writes",
        reason="Offline writes are disabled in v1; reconnect to save changes.",
    )


RESOLVERS: dict[str, Callable[[ChangeEnvelope, Any, list[Any]], MergeDecision | None]] = {
    "reject_offline_writes": _reject_offline_writes,
}


def effective_merge_policy(entity: str, field_name: str | None = None) -> list[str]:
    """Return the active resolver chain. In v1 every entity resolves to ['reject_offline_writes']."""
    if not OFFLINE_WRITES_ENABLED:
        return list(EFFECTIVE_V1_POLICY)
    if field_name and f"{entity}.{field_name}" in MERGE_POLICY:
        return list(MERGE_POLICY[f"{entity}.{field_name}"])
    return list(MERGE_POLICY.get(entity, MERGE_POLICY["default"]))


def resolve_change(change: ChangeEnvelope, current: Any = None, history: list[Any] | None = None) -> MergeDecision:
    """Run the configured resolver chain; the first decisive resolver wins."""
    hist = list(history or [])
    for name in effective_merge_policy(change.entity):
        fn = RESOLVERS.get(name)
        if fn is None:
            continue
        decision = fn(change, current, hist)
        if decision is not None:
            return decision
    return MergeDecision(action="needs_human", resolver="fallback", reason="No automatic resolver decided.")
