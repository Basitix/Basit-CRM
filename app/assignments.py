"""Agent property assignment service (presets, batches, active state lookup, and scheduled expiry)."""
from datetime import datetime, timedelta, timezone

from sqlalchemy import and_, or_

from . import services, workflow
from .errors import ApiError
from .extensions import db
from .models import (
    AssignmentBatch,
    AssignmentPreset,
    BatchAgent,
    CentralProperty,
    PropertyAssignment,
    UserAccount,
    utcnow,
)
from .permissions import can

DEFAULT_PRESETS = (
    ("Day", "fixed", 86400),
    ("Week", "fixed", 604800),
    ("Month", "fixed", 2592000),
    ("Until next assignment", "until_next", None),
)

UNIT_SECONDS = {
    "minute": 60,
    "minutes": 60,
    "hour": 3600,
    "hours": 3600,
    "day": 86400,
    "days": 86400,
    "week": 604800,
    "weeks": 604800,
    "month": 2592000,
    "months": 2592000,
}


def _require_assign_perm(actor):
    if not can(actor, "properties.assign"):
        raise ApiError(403, "forbidden", "You do not have permission to assign properties.")


def _as_utc(dt):
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _is_row_active(row, now):
    if row is None or row.status != "active":
        return False
    if row.ends_at is not None and _as_utc(row.ends_at) <= now:
        return False
    return True


def active_assignment_clause(now=None):
    """SQLAlchemy filter clause for PropertyAssignment rows that are currently active and not past ends_at."""
    ref = _as_utc(now or utcnow())
    return and_(
        PropertyAssignment.status == "active",
        or_(PropertyAssignment.ends_at.is_(None), PropertyAssignment.ends_at > ref),
    )


def ensure_default_presets():
    """Idempotently ensure the 4 built-in presets exist."""
    existing = {(p.label, p.kind): p for p in AssignmentPreset.query.all()}
    added = False
    for label, kind, dur in DEFAULT_PRESETS:
        if (label, kind) not in existing:
            db.session.add(AssignmentPreset(label=label, kind=kind, duration=dur, is_system=True))
            added = True
    if added:
        db.session.commit()


def serialize_preset(p):
    return {
        "id": p.id,
        "label": p.label,
        "kind": p.kind,
        "duration": p.duration,
        "is_system": bool(p.is_system),
        "created_at": services.iso(p.created_at),
    }


def list_presets():
    ensure_default_presets()
    rows = AssignmentPreset.query.order_by(AssignmentPreset.is_system.desc(), AssignmentPreset.id.asc()).all()
    return [serialize_preset(p) for p in rows]


def _parse_duration_seconds(raw):
    """Parse integer seconds or {value, unit} dict into positive integer seconds."""
    if raw is None or raw == "":
        return None
    if isinstance(raw, dict):
        try:
            val = int(raw.get("value"))
        except (TypeError, ValueError):
            raise ApiError(400, "invalid_duration", "Duration value must be a positive whole number.")
        unit = str(raw.get("unit") or "days").strip().lower()
        mult = UNIT_SECONDS.get(unit)
        if not mult:
            raise ApiError(400, "invalid_duration", "Unsupported duration unit.")
        sec = val * mult
    else:
        try:
            sec = int(raw)
        except (TypeError, ValueError):
            raise ApiError(400, "invalid_duration", "Duration must be a positive number of seconds.")
    if sec < 60 or sec > 365 * 86400 * 3:
        raise ApiError(400, "invalid_duration", "Duration must be between 1 minute and 3 years.")
    return sec


def create_preset(actor, data):
    if actor.role != "owner":
        raise ApiError(403, "forbidden", "Only the owner can create custom assignment presets.")
    data = services._body(data)
    label = str(data.get("label") or "").strip()
    if not label or len(label) > 80:
        raise ApiError(400, "validation_failed", "Provide a preset label (1–80 characters).", {"label": "Required (max 80 chars)."})
    kind = str(data.get("kind") or "fixed").strip().lower()
    if kind not in ("fixed", "until_next"):
        raise ApiError(400, "validation_failed", "Kind must be 'fixed' or 'until_next'.", {"kind": "Invalid kind."})
    duration = None if kind == "until_next" else _parse_duration_seconds(data.get("duration") or data.get("duration_seconds"))
    if kind == "fixed" and not duration:
        raise ApiError(400, "validation_failed", "Provide a duration for a fixed preset.", {"duration": "Required."})
    preset = AssignmentPreset(label=label, kind=kind, duration=duration, is_system=False, created_by=actor.id)
    db.session.add(preset)
    db.session.flush()
    services.audit("assignment.preset_created", actor, "assignment_preset", str(preset.id), {
        "label": label, "kind": kind, "duration": duration,
    })
    db.session.commit()
    return serialize_preset(preset)


def _resolve_agents(raw_agent_ids):
    if not isinstance(raw_agent_ids, (list, tuple)) or not raw_agent_ids:
        raise ApiError(400, "validation_failed", "Choose at least one agent.", {"agent_ids": "Choose at least one agent."})
    int_ids, codes = [], []
    for item in raw_agent_ids:
        if isinstance(item, bool):
            continue
        if isinstance(item, int) or (isinstance(item, str) and item.strip().isdigit()):
            int_ids.append(int(item))
        elif isinstance(item, str) and item.strip():
            codes.append(item.strip().upper())
    conds = []
    if int_ids:
        conds.append(UserAccount.id.in_(int_ids))
    if codes:
        conds.append(UserAccount.account_code.in_(codes))
    if not conds:
        raise ApiError(400, "validation_failed", "Choose at least one valid agent.", {"agent_ids": "Invalid agent list."})
    agents = (
        UserAccount.query.filter(
            or_(*conds),
            UserAccount.status == "active",
            UserAccount.role.in_(("agent", "owner")),
        )
        .order_by(UserAccount.display_name.asc(), UserAccount.id.asc())
        .all()
    )
    if not agents:
        raise ApiError(400, "invalid_agents", "No active matching agents found.", {"agent_ids": "No active agents found."})
    return agents


def _resolve_properties(raw_property_ids):
    if not isinstance(raw_property_ids, (list, tuple)) or not raw_property_ids:
        raise ApiError(400, "validation_failed", "Choose at least one property.", {"property_ids": "Choose at least one property."})
    int_ids, codes = [], []
    for item in raw_property_ids:
        if isinstance(item, bool):
            continue
        if isinstance(item, int) or (isinstance(item, str) and item.strip().isdigit()):
            int_ids.append(int(item))
        elif isinstance(item, str) and item.strip():
            codes.append(item.strip().upper())
    conds = []
    if int_ids:
        conds.append(CentralProperty.id.in_(int_ids))
    if codes:
        conds.append(CentralProperty.code.in_(codes))
    if not conds:
        raise ApiError(400, "validation_failed", "Choose at least one valid property.", {"property_ids": "Invalid property list."})
    props = (
        CentralProperty.query.filter(
            or_(*conds),
            CentralProperty.deleted_at.is_(None),
        )
        .order_by(CentralProperty.id.asc())
        .all()
    )
    if not props:
        raise ApiError(400, "invalid_properties", "No matching properties found.", {"property_ids": "No matching properties found."})
    return props


def _compute_overlap_warnings(props, target_agent_ids, now):
    """Find properties already actively assigned to another active agent (warning only, never blocks)."""
    prop_ids = [p.id for p in props]
    if not prop_ids:
        return []
    existing_rows = (
        PropertyAssignment.query.filter(
            PropertyAssignment.property_id.in_(prop_ids),
            active_assignment_clause(now),
        ).all()
    )
    if not existing_rows:
        return []
    other_agent_ids = {r.agent_id for r in existing_rows}
    agents_by_id = {
        u.id: u for u in UserAccount.query.filter(
            UserAccount.id.in_(other_agent_ids),
            UserAccount.status == "active",
        ).all()
    }
    by_prop = {}
    for r in existing_rows:
        u = agents_by_id.get(r.agent_id)
        if not u:
            continue
        by_prop.setdefault(r.property_id, {})[u.id] = {
            "id": u.id, "code": u.account_code, "name": u.display_name,
        }
    target_set = set(target_agent_ids)
    warnings = []
    for p in props:
        assigned_map = by_prop.get(p.id)
        if not assigned_map:
            continue
        # Warn if assigned to at least one agent other than a single identical target agent
        others = [info for aid, info in assigned_map.items() if len(target_set) > 1 or aid not in target_set]
        if others:
            warnings.append({
                "property_id": p.id,
                "property_code": p.code,
                "property_title": p.title,
                "other_agents": sorted(others, key=lambda x: x["name"]),
            })
    return warnings


def serialize_batch(batch, *, now=None):
    ref = _as_utc(now or utcnow())
    ba_rows = BatchAgent.query.filter_by(batch_id=batch.id).all()
    agent_ids = [r.agent_id for r in ba_rows]
    agents = {
        u.id: u for u in UserAccount.query.filter(UserAccount.id.in_(agent_ids)).all()
    } if agent_ids else {}
    pa_rows = PropertyAssignment.query.filter_by(batch_id=batch.id).all()
    prop_ids = list({r.property_id for r in pa_rows})
    props = {
        p.id: p for p in CentralProperty.query.filter(CentralProperty.id.in_(prop_ids)).all()
    } if prop_ids else {}
    preset = db.session.get(AssignmentPreset, batch.preset_id) if batch.preset_id else None

    effective_status = batch.status
    if effective_status == "active" and batch.ends_at is not None and _as_utc(batch.ends_at) <= ref:
        effective_status = "expired"

    return {
        "id": batch.id,
        "name": batch.name,
        "preset_id": batch.preset_id,
        "preset_label": preset.label if preset else None,
        "kind": preset.kind if preset else ("until_next" if batch.ends_at is None else "fixed"),
        "starts_at": services.iso(batch.starts_at),
        "ends_at": services.iso(batch.ends_at),
        "status": effective_status,
        "created_by": batch.created_by,
        "created_at": services.iso(batch.created_at),
        "agents": [
            {"id": agents[aid].id, "code": agents[aid].account_code, "name": agents[aid].display_name}
            for aid in agent_ids if aid in agents
        ],
        "properties": [
            {"id": props[pid].id, "code": props[pid].code, "title": props[pid].title}
            for pid in prop_ids if pid in props
        ],
        "active_property_count": len({r.property_id for r in pa_rows if _is_row_active(r, ref)}),
        "property_count": len(prop_ids),
    }


def _close_open_until_next_in_tx(agent_ids, now):
    """End every open until_next assignment row for the given agents inside the current transaction."""
    if not agent_ids:
        return 0
    open_rows = (
        PropertyAssignment.query.filter(
            PropertyAssignment.agent_id.in_(agent_ids),
            PropertyAssignment.status == "active",
            PropertyAssignment.ends_at.is_(None),
        ).all()
    )
    if not open_rows:
        return 0
    touched_batch_ids = set()
    for row in open_rows:
        row.status = "ended"
        row.ends_at = now
        touched_batch_ids.add(row.batch_id)
    db.session.flush()
    # Close any open until_next parent batch that now has zero active rows remaining
    for bid in touched_batch_ids:
        still_active = PropertyAssignment.query.filter(
            PropertyAssignment.batch_id == bid,
            PropertyAssignment.status == "active",
        ).count()
        if still_active == 0:
            old_batch = db.session.get(AssignmentBatch, bid)
            if old_batch and old_batch.status == "active" and old_batch.ends_at is None:
                old_batch.status = "ended"
                old_batch.ends_at = now
    return len(open_rows)


def create_batch(
    actor,
    *,
    preset_id=None,
    custom_duration=None,
    agent_ids=None,
    property_ids=None,
    name="",
    idempotency_key=None,
):
    """Create a property assignment batch in a single idempotent transaction."""
    _require_assign_perm(actor)
    ensure_default_presets()

    idem = str(idempotency_key or "").strip()[:120] or None
    if idem:
        existing_batch = AssignmentBatch.query.filter_by(idempotency_key=idem).first()
        if existing_batch:
            return {"batch": serialize_batch(existing_batch), "warnings": [], "idempotent_replay": True}

    agents = _resolve_agents(agent_ids)
    props = _resolve_properties(property_ids)

    preset = None
    ends_at = None
    now = utcnow()

    if preset_id is not None and preset_id != "":
        try:
            pid = int(preset_id)
        except (TypeError, ValueError):
            raise ApiError(400, "invalid_preset", "Invalid preset ID.")
        preset = db.session.get(AssignmentPreset, pid)
        if not preset:
            raise ApiError(404, "not_found", "Assignment preset not found.")
        if preset.kind == "fixed":
            ends_at = now + timedelta(seconds=int(preset.duration or 86400))
        else:
            ends_at = None
    elif custom_duration is not None and custom_duration != "":
        sec = _parse_duration_seconds(custom_duration)
        ends_at = now + timedelta(seconds=sec)
    else:
        raise ApiError(
            400,
            "validation_failed",
            "Choose a duration preset or provide a custom duration.",
            {"preset_id": "Choose a preset or custom duration."},
        )

    batch_name = str(name or "").strip()[:120]
    if not batch_name:
        batch_name = preset.label if preset else "Custom assignment"

    agent_id_list = [a.id for a in agents]
    # Warn if any property is already actively assigned to another agent (before closing until_next)
    warnings = _compute_overlap_warnings(props, agent_id_list, now)

    try:
        # Close each target agent's open until_next rows first
        closed_until_next = _close_open_until_next_in_tx(agent_id_list, now)

        batch = AssignmentBatch(
            name=batch_name,
            preset_id=preset.id if preset else None,
            starts_at=now,
            ends_at=ends_at,
            status="active",
            created_by=actor.id,
            idempotency_key=idem,
        )
        db.session.add(batch)
        db.session.flush()

        for a in agents:
            db.session.add(BatchAgent(batch_id=batch.id, agent_id=a.id))

        seen_pairs = set()
        for a in agents:
            for p in props:
                pair = (a.id, p.id)
                if pair in seen_pairs:
                    continue
                seen_pairs.add(pair)
                db.session.add(PropertyAssignment(
                    batch_id=batch.id,
                    agent_id=a.id,
                    property_id=p.id,
                    starts_at=now,
                    ends_at=ends_at,
                    status="active",
                ))
        db.session.flush()

        # Notify each assigned agent
        prop_codes = [p.code for p in props]
        count = len(props)
        desc = (
            f"Assigned {count} propert{'y' if count == 1 else 'ies'} to you ({batch_name})"
        )
        workflow.emit(
            agents,
            "assignment_created",
            desc,
            link="#workspace?assigned=assigned",
            property_code=prop_codes[0] if len(prop_codes) == 1 else None,
            actor=actor,
            meta={
                "batch_id": batch.id,
                "batch_name": batch_name,
                "property_count": count,
                "property_codes": prop_codes[:20],
                "ends_at": services.iso(ends_at),
            },
            allow_self=True,
        )

        services.audit("assignment.batch_created", actor, "assignment_batch", str(batch.id), {
            "name": batch_name,
            "preset_id": batch.preset_id,
            "ends_at": services.iso(ends_at),
            "agents": [a.account_code for a in agents],
            "properties": prop_codes,
            "closed_until_next": closed_until_next,
            "warnings_count": len(warnings),
        })
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise

    return {"batch": serialize_batch(batch, now=now), "warnings": warnings, "idempotent_replay": False}


def add_properties_to_batch(actor, batch_id, property_ids):
    """Add properties to an active running batch for every agent in the batch (idempotent, transactional)."""
    _require_assign_perm(actor)
    now = utcnow()
    batch = db.session.get(AssignmentBatch, batch_id)
    if not batch:
        raise ApiError(404, "not_found", "Assignment batch not found.")
    if batch.status != "active" or (batch.ends_at is not None and _as_utc(batch.ends_at) <= now):
        raise ApiError(409, "batch_not_active", "Cannot add properties to an ended or expired assignment batch.")

    props = _resolve_properties(property_ids)
    ba_rows = BatchAgent.query.filter_by(batch_id=batch.id).all()
    agent_ids = [r.agent_id for r in ba_rows]
    agents = UserAccount.query.filter(
        UserAccount.id.in_(agent_ids),
        UserAccount.status == "active",
    ).all() if agent_ids else []
    if not agents:
        raise ApiError(400, "no_agents", "This batch has no active agents.")

    warnings = _compute_overlap_warnings(props, [a.id for a in agents], now)

    existing_rows = PropertyAssignment.query.filter_by(batch_id=batch.id).all()
    existing_map = {(r.agent_id, r.property_id): r for r in existing_rows}

    added_prop_ids = set()
    try:
        for a in agents:
            for p in props:
                existing = existing_map.get((a.id, p.id))
                if existing:
                    if existing.status != "active":
                        existing.status = "active"
                        existing.ends_at = batch.ends_at
                        existing.notified_expired_at = None
                        added_prop_ids.add(p.id)
                    continue
                db.session.add(PropertyAssignment(
                    batch_id=batch.id,
                    agent_id=a.id,
                    property_id=p.id,
                    starts_at=now,
                    ends_at=batch.ends_at,
                    status="active",
                ))
                added_prop_ids.add(p.id)
        db.session.flush()

        if added_prop_ids:
            added_props = [p for p in props if p.id in added_prop_ids]
            prop_codes = [p.code for p in added_props]
            cnt = len(added_props)
            desc = (
                f"Added {cnt} propert{'y' if cnt == 1 else 'ies'} to your assignment ({batch.name})"
            )
            workflow.emit(
                agents,
                "assignment_properties_added",
                desc,
                link="#workspace?assigned=assigned",
                property_code=prop_codes[0] if len(prop_codes) == 1 else None,
                actor=actor,
                meta={
                    "batch_id": batch.id,
                    "batch_name": batch.name,
                    "property_count": cnt,
                    "property_codes": prop_codes[:20],
                    "ends_at": services.iso(batch.ends_at),
                },
                allow_self=True,
            )
            services.audit("assignment.properties_added", actor, "assignment_batch", str(batch.id), {
                "name": batch.name,
                "added_properties": prop_codes,
                "agents": [a.account_code for a in agents],
            })
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise

    return {
        "batch": serialize_batch(batch, now=now),
        "added_count": len(added_prop_ids),
        "warnings": warnings,
    }


def end_batch(actor, batch_id):
    """End an assignment batch and all its active rows (idempotent, transactional)."""
    _require_assign_perm(actor)
    now = utcnow()
    batch = db.session.get(AssignmentBatch, batch_id)
    if not batch:
        raise ApiError(404, "not_found", "Assignment batch not found.")

    if batch.status == "ended":
        return {"batch": serialize_batch(batch, now=now), "ended_rows": 0}

    try:
        rows = PropertyAssignment.query.filter_by(batch_id=batch.id, status="active").all()
        for r in rows:
            r.status = "ended"
        batch.status = "ended"
        db.session.flush()
        services.audit("assignment.batch_ended", actor, "assignment_batch", str(batch.id), {
            "name": batch.name,
            "ended_rows": len(rows),
        })
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise

    return {"batch": serialize_batch(batch, now=now), "ended_rows": len(rows)}


def remove_property(actor, batch_id, property_ref):
    """Remove a single property from an assignment batch for all agents in the batch (idempotent)."""
    _require_assign_perm(actor)
    now = utcnow()
    batch = db.session.get(AssignmentBatch, batch_id)
    if not batch:
        raise ApiError(404, "not_found", "Assignment batch not found.")

    if isinstance(property_ref, int) or (isinstance(property_ref, str) and property_ref.strip().isdigit()):
        prop = db.session.get(CentralProperty, int(property_ref))
    else:
        prop = CentralProperty.query.filter_by(code=str(property_ref or "").strip().upper()).first()
    if not prop:
        raise ApiError(404, "not_found", "Property not found.")

    rows = PropertyAssignment.query.filter_by(batch_id=batch.id, property_id=prop.id, status="active").all()
    if not rows:
        return {"batch": serialize_batch(batch, now=now), "removed_rows": 0}

    try:
        for r in rows:
            r.status = "ended"
        db.session.flush()
        services.audit("assignment.property_removed", actor, "assignment_batch", str(batch.id), {
            "name": batch.name,
            "property_code": prop.code,
            "removed_rows": len(rows),
        })
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise

    return {"batch": serialize_batch(batch, now=now), "removed_rows": len(rows)}


def list_batches(actor, *, status=None, agent_code=None):
    _require_assign_perm(actor)
    now = utcnow()
    q = AssignmentBatch.query
    if status == "active":
        q = q.filter(
            AssignmentBatch.status == "active",
            or_(AssignmentBatch.ends_at.is_(None), AssignmentBatch.ends_at > now),
        )
    elif status in ("expired", "ended"):
        q = q.filter(AssignmentBatch.status == status)
    if agent_code:
        agent = UserAccount.query.filter_by(account_code=str(agent_code).strip().upper()).first()
        if not agent:
            return []
        q = q.join(BatchAgent, BatchAgent.batch_id == AssignmentBatch.id).filter(BatchAgent.agent_id == agent.id)
    rows = q.order_by(AssignmentBatch.created_at.desc(), AssignmentBatch.id.desc()).limit(100).all()
    return [serialize_batch(b, now=now) for b in rows]


def get_assigned_state(property_ids, agent_id=None, *, now=None):
    """Return active assignment state per property_id (treating rows with ends_at <= now as inactive)."""
    ids = [int(pid) for pid in (property_ids or []) if pid is not None]
    if not ids:
        return {}
    ref = _as_utc(now or utcnow())
    rows = (
        PropertyAssignment.query.filter(
            PropertyAssignment.property_id.in_(ids),
            active_assignment_clause(ref),
        )
        .order_by(PropertyAssignment.created_at.asc(), PropertyAssignment.id.asc())
        .all()
    )
    agent_ids = {r.agent_id for r in rows}
    agents = {
        u.id: u for u in UserAccount.query.filter(
            UserAccount.id.in_(agent_ids),
            UserAccount.status == "active",
        ).all()
    } if agent_ids else {}

    out = {
        pid: {"assigned": False, "assigned_to_me": False, "agents": []}
        for pid in ids
    }
    seen_per_prop = {pid: set() for pid in ids}
    for r in rows:
        u = agents.get(r.agent_id)
        if not u:
            continue
        entry = out[r.property_id]
        entry["assigned"] = True
        if agent_id is not None and r.agent_id == agent_id:
            entry["assigned_to_me"] = True
        if u.id not in seen_per_prop[r.property_id]:
            seen_per_prop[r.property_id].add(u.id)
            entry["agents"].append({
                "id": u.id,
                "code": u.account_code,
                "name": u.display_name,
                "batch_id": r.batch_id,
                "ends_at": services.iso(r.ends_at),
            })
    return out


def expire_due_assignments(now=None):
    """Mark overdue active assignments as expired and send ONE notification per (batch, agent) idempotently."""
    ref = _as_utc(now or utcnow())
    overdue_rows = (
        PropertyAssignment.query.filter(
            PropertyAssignment.status == "active",
            PropertyAssignment.ends_at.isnot(None),
            PropertyAssignment.ends_at <= ref,
        ).all()
    )
    # Also find already-expired rows that still need notification (crash recovery)
    unnotified_expired = (
        PropertyAssignment.query.filter(
            PropertyAssignment.status == "expired",
            PropertyAssignment.notified_expired_at.is_(None),
        ).all()
    )
    if not overdue_rows and not unnotified_expired:
        return {"expired_rows": 0, "notifications_sent": 0}

    try:
        for r in overdue_rows:
            r.status = "expired"
        db.session.flush()

        all_to_notify = [r for r in overdue_rows if r.notified_expired_at is None] + list(unnotified_expired)
        grouped = {}
        for r in all_to_notify:
            grouped.setdefault((r.batch_id, r.agent_id), []).append(r)

        batch_ids = {bid for bid, _ in grouped} | {r.batch_id for r in overdue_rows}
        batches = {
            b.id: b for b in AssignmentBatch.query.filter(AssignmentBatch.id.in_(batch_ids)).all()
        } if batch_ids else {}

        user_ids = {aid for _, aid in grouped} | {b.created_by for b in batches.values() if b.created_by}
        users = {
            u.id: u for u in UserAccount.query.filter(UserAccount.id.in_(user_ids)).all()
        } if user_ids else {}

        notifications_sent = 0
        for (bid, aid), rows in grouped.items():
            batch = batches.get(bid)
            agent = users.get(aid)
            assigner = users.get(batch.created_by) if batch and batch.created_by else None
            batch_name = batch.name if batch else f"Batch #{bid}"
            cnt = len(rows)

            # One notification to the agent
            if agent and agent.status == "active":
                workflow.emit(
                    [agent],
                    "assignment_expired",
                    f"Property assignment expired ({batch_name}, {cnt} propert{'y' if cnt == 1 else 'ies'})",
                    link="#workspace",
                    meta={
                        "batch_id": bid,
                        "batch_name": batch_name,
                        "agent_id": agent.id,
                        "agent_code": agent.account_code,
                        "agent_name": agent.display_name,
                        "property_count": cnt,
                    },
                    allow_self=True,
                )
                notifications_sent += 1

            # One notification to the assigner (if distinct from the agent)
            if assigner and assigner.status == "active" and (not agent or assigner.id != agent.id):
                agent_label = agent.display_name if agent else f"#{aid}"
                workflow.emit(
                    [assigner],
                    "assignment_expired",
                    f"Property assignment for {agent_label} expired ({batch_name}, {cnt} propert{'y' if cnt == 1 else 'ies'})",
                    link=f"#agents/{agent.account_code}" if agent else "#agents",
                    meta={
                        "batch_id": bid,
                        "batch_name": batch_name,
                        "agent_id": aid,
                        "agent_code": agent.account_code if agent else "",
                        "agent_name": agent_label,
                        "property_count": cnt,
                    },
                    allow_self=True,
                )
                notifications_sent += 1

            for r in rows:
                r.notified_expired_at = ref

        # Mark parent batches as expired when past ends_at and no active rows remain
        for bid, batch in batches.items():
            if batch.status == "active" and batch.ends_at is not None and _as_utc(batch.ends_at) <= ref:
                rem = PropertyAssignment.query.filter_by(batch_id=bid, status="active").count()
                if rem == 0:
                    batch.status = "expired"

        if overdue_rows:
            services.audit("assignment.expired", None, "assignment_batch", ",".join(str(b) for b in sorted(batch_ids))[:60], {
                "expired_rows": len(overdue_rows),
                "batches": sorted(batch_ids),
            })

        db.session.commit()
    except Exception:
        db.session.rollback()
        raise

    return {"expired_rows": len(overdue_rows), "notifications_sent": notifications_sent}


# CamelCase aliases matching the service contract names
createBatch = create_batch
addPropertiesToBatch = add_properties_to_batch
endBatch = end_batch
removeProperty = remove_property
getAssignedState = get_assigned_state
