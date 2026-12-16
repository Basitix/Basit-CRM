"""Agents analytics & monitoring API gated by the `agents.view` permission."""
from datetime import date

from flask import Blueprint, jsonify, request

from .. import agents_metrics
from ..auth import permission_required
from ..errors import ApiError
from ..models import UserAccount, utcnow

bp = Blueprint("agents", __name__, url_prefix="/api/agents")


def _parse_range_params():
    raw_start = (request.args.get("start") or request.args.get("date_from") or "").strip()
    raw_end = (request.args.get("end") or request.args.get("date_to") or "").strip()
    range_key = (request.args.get("range") or ("custom" if raw_start else "month")).strip().lower()
    if range_key not in agents_metrics.VALID_RANGES:
        raise ApiError(
            400,
            "invalid_range",
            "Choose today, week, month, 6months, year, or custom.",
        )
    local_today = agents_metrics._as_utc(utcnow()).astimezone(agents_metrics.CAIRO).date()
    anchor_date = None
    start_date = None
    if raw_end:
        try:
            anchor_date = date.fromisoformat(raw_end)
        except ValueError as exc:
            raise ApiError(400, "invalid_date", "Choose a valid date in YYYY-MM-DD format.") from exc
        if anchor_date > local_today:
            raise ApiError(400, "invalid_date", "The end date cannot be in the future.")
    if raw_start:
        try:
            start_date = date.fromisoformat(raw_start)
        except ValueError as exc:
            raise ApiError(400, "invalid_date", "Choose a valid start date in YYYY-MM-DD format.") from exc
        if start_date > local_today:
            raise ApiError(400, "invalid_date", "The start date cannot be in the future.")
        eff_end = anchor_date or local_today
        if start_date > eff_end:
            raise ApiError(400, "invalid_date", "Start date must be on or before end date.")
        if (eff_end - start_date).days > 730:
            raise ApiError(400, "invalid_date", "Custom range cannot exceed 2 years.")
        range_key = "custom"
    elif range_key == "custom":
        eff_end = anchor_date or local_today
        start_date = eff_end
    return range_key, anchor_date, start_date


@bp.get("/overview")
@permission_required("agents.view")
def overview():
    range_key, anchor_date, start_date = _parse_range_params()
    return jsonify(agents_metrics.get_agents_overview(range_key, anchor_date=anchor_date, start_date=start_date))


@bp.get("/<agent_code>")
@permission_required("agents.view")
def detail(agent_code):
    range_key, anchor_date, start_date = _parse_range_params()
    batch_id = (request.args.get("batch_id") or request.args.get("campaign_id") or "").strip() or None
    agent = UserAccount.query.filter(
        UserAccount.account_code == agent_code,
        UserAccount.role == "agent",
        UserAccount.status != "deleted",
    ).first()
    if not agent:
        raise ApiError(404, "not_found", "Agent not found.")
    return jsonify(
        agents_metrics.get_agent_detail(
            agent,
            range_key,
            anchor_date=anchor_date,
            start_date=start_date,
            batch_id=batch_id,
        )
    )
