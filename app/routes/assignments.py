"""Agent property assignment API routes (/api/assignments/*)."""
from flask import Blueprint, Response, jsonify, request

from .. import assigned_reach, assignments as svc
from ..auth import current_user, login_required, owner_required, permission_required
from ..errors import ApiError
from ..models import UserAccount

bp = Blueprint("assignments", __name__, url_prefix="/api/assignments")


def _json():
    data = request.get_json(silent=True)
    if data is None and request.data:
        raise ApiError(400, "invalid_json", "Request body must be valid JSON.")
    return data if data is not None else {}


@bp.get("/presets")
@login_required
def list_presets():
    return jsonify(presets=svc.list_presets())


@bp.post("/presets")
@owner_required
def create_preset():
    preset = svc.create_preset(current_user(), _json())
    return jsonify(preset=preset), 201


@bp.get("/agents")
@permission_required("properties.assign")
def list_assignable_agents():
    rows = (
        UserAccount.query.filter(
            UserAccount.status == "active",
            UserAccount.role.in_(("agent", "owner")),
        )
        .order_by(UserAccount.display_name.asc(), UserAccount.id.asc())
        .all()
    )
    return jsonify(agents=[
        {"id": u.id, "code": u.account_code, "name": u.display_name, "role": u.role}
        for u in rows
    ])


@bp.get("/batches")
@permission_required("properties.assign")
def list_batches():
    status = (request.args.get("status") or "").strip().lower() or None
    agent_code = (request.args.get("agent") or "").strip() or None
    return jsonify(batches=svc.list_batches(current_user(), status=status, agent_code=agent_code))


@bp.post("/batches")
@permission_required("properties.assign")
def create_batch():
    d = _json()
    if not isinstance(d, dict):
        raise ApiError(400, "invalid_request", "Body must be a JSON object.")
    res = svc.create_batch(
        current_user(),
        preset_id=d.get("preset_id") if "preset_id" in d else d.get("presetId"),
        custom_duration=d.get("custom_duration") if "custom_duration" in d else d.get("customDuration"),
        agent_ids=d.get("agent_ids") if "agent_ids" in d else d.get("agentIds"),
        property_ids=d.get("property_ids") if "property_ids" in d else d.get("propertyIds"),
        name=d.get("name", ""),
        idempotency_key=d.get("idempotency_key") or request.headers.get("Idempotency-Key"),
    )
    return jsonify(res), 201


@bp.post("/batches/<int:batch_id>/properties")
@permission_required("properties.assign")
def add_properties(batch_id):
    d = _json()
    if not isinstance(d, dict):
        raise ApiError(400, "invalid_request", "Body must be a JSON object.")
    prop_ids = d.get("property_ids") if "property_ids" in d else d.get("propertyIds")
    res = svc.add_properties_to_batch(current_user(), batch_id, prop_ids)
    return jsonify(res)


@bp.post("/batches/<int:batch_id>/end")
@permission_required("properties.assign")
def end_batch(batch_id):
    res = svc.end_batch(current_user(), batch_id)
    return jsonify(res)


@bp.delete("/batches/<int:batch_id>/properties/<prop_ref>")
@permission_required("properties.assign")
def remove_property(batch_id, prop_ref):
    res = svc.remove_property(current_user(), batch_id, prop_ref)
    return jsonify(res)


@bp.get("/reach")
@login_required
def get_reach():
    """Read-only assigned reach analytics (series per batch, total, property breakdown, paginated records, optional CSV)."""
    agent_id = request.args.get("agent_id") or request.args.get("agent")
    batch_ids = request.args.getlist("batch_ids[]") or request.args.getlist("batch_ids")
    property_ids = request.args.getlist("property_ids[]") or request.args.getlist("property_ids")
    date_from = request.args.get("from") or request.args.get("start") or request.args.get("date_from")
    date_to = request.args.get("to") or request.args.get("end") or request.args.get("date_to")
    range_key = request.args.get("range")
    scope = request.args.get("scope") or request.args.get("mode") or "time"
    bucket = request.args.get("bucket") or "day"
    fmt = (request.args.get("format") or "json").strip().lower()

    if fmt == "csv":
        csv_bytes = assigned_reach.export_assigned_reach_csv(
            current_user(),
            agent_id=agent_id,
            batch_ids=batch_ids or "all",
            property_ids=property_ids,
            date_from=date_from,
            date_to=date_to,
            range_key=range_key,
            scope=scope,
        )
        return Response(
            csv_bytes,
            status=200,
            mimetype="text/csv",
            headers={
                "Content-Type": "text/csv; charset=utf-8",
                "Content-Disposition": 'attachment; filename="assigned-reach.csv"',
                "Cache-Control": "no-store",
            },
        )

    data = assigned_reach.get_assigned_reach(
        current_user(),
        agent_id=agent_id,
        batch_ids=batch_ids or "all",
        property_ids=property_ids,
        date_from=date_from,
        date_to=date_to,
        range_key=range_key,
        scope=scope,
        bucket=bucket,
        page=request.args.get("page", 1),
        per_page=request.args.get("per_page", 25),
    )
    return jsonify(data)
