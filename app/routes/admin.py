import os
import re
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from flask import Blueprint, jsonify, request

from .. import services
from ..auth import current_user, owner_required, staff_required
from ..errors import ApiError
from ..extensions import db
from ..models import AuditLog

bp = Blueprint("admin", __name__, url_prefix="/api")
CAIRO = ZoneInfo("Africa/Cairo")


def _parse_audit_day(raw: str | None, key: str) -> date | None:
    if not raw:
        return None
    try:
        return date.fromisoformat(str(raw).strip())
    except ValueError:
        raise ApiError(400, "invalid_filter", f"{key} must be a date (YYYY-MM-DD).")


@bp.get("/audit")
@owner_required
def audit_list():
    q = AuditLog.query
    if request.args.get("action"):
        q = q.filter(AuditLog.action.like(request.args["action"].replace("%", "") + "%"))
    if request.args.get("actor"):
        q = q.filter(AuditLog.actor_code == request.args["actor"].strip())
    d_from = _parse_audit_day(request.args.get("date_from"), "date_from")
    d_to = _parse_audit_day(request.args.get("date_to"), "date_to")
    if d_from is not None:
        start_utc = datetime.combine(d_from, time.min, tzinfo=CAIRO).astimezone(timezone.utc)
        q = q.filter(AuditLog.created_at >= start_utc)
    if d_to is not None:
        end_excl_utc = datetime.combine(d_to + timedelta(days=1), time.min, tzinfo=CAIRO).astimezone(timezone.utc)
        q = q.filter(AuditLog.created_at < end_excl_utc)
    if request.args.get("before", "").isdigit():
        q = q.filter(AuditLog.id < int(request.args["before"]))
    limit = min(max(int(request.args.get("limit", 50)) if request.args.get("limit", "50").isdigit() else 50, 1), 100)
    rows = q.order_by(AuditLog.id.desc()).limit(limit + 1).all()
    more = len(rows) > limit
    rows = rows[:limit]
    return jsonify(items=[{"id": a.id, "created_at": services.iso(a.created_at), "actor_code": a.actor_code,
                           "action": a.action, "target_type": a.target_type, "target_id": a.target_id,
                           "summary": a.summary, "ip": a.ip} for a in rows],
                   next_before=rows[-1].id if more and rows else None)


@bp.get("/settings")
@owner_required
def settings_get():
    """The owner's Settings holds only the application's own name and password. WhatsApp and AI configuration
    belong to the developer."""
    return jsonify(display_name=services.get_setting("display_name", services.DEFAULT_APP_NAME))


@bp.patch("/settings")
@staff_required
def settings_update():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ApiError(400, "invalid_json", "Request body must be a JSON object.")
    # The owner can manage the app name and the lightweight AI/WhatsApp visibility flags. The developer keeps a subset of those permissions in the app-specific admin area.
    owner_allowed = {"display_name", "ai_enabled", "ai_model", "ai_confidence", "whatsapp_visibility", "whatsapp_provider"}
    if current_user().role == "owner" and set(data) - owner_allowed:
        raise ApiError(403, "forbidden", "This setting is managed by your developer.")
    if current_user().role == "developer" and set(data) - owner_allowed:
        raise ApiError(403, "forbidden", "This setting is managed by your developer.")
    errors, changes = {}, {}
    if "display_name" in data:
        changes["display_name"] = services.check_text(data, "display_name", 60, errors, required=True)
    for key in ("ai_enabled",):
        if key in data:
            if isinstance(data[key], bool):
                changes[key] = data[key]
            else:
                errors[key] = "Must be true or false."
    if "ai_model" in data:
        if isinstance(data["ai_model"], str) and len(data["ai_model"]) <= 60 and re.fullmatch(r"[A-Za-z0-9._\-]*", data["ai_model"]):
            changes["ai_model"] = data["ai_model"]
        else:
            errors["ai_model"] = "Use letters, numbers, dots and dashes only."
    if "ai_confidence" in data:
        c = data["ai_confidence"]
        if isinstance(c, (int, float)) and not isinstance(c, bool) and 0.5 <= c <= 1:
            changes["ai_confidence"] = float(c)
        else:
            errors["ai_confidence"] = "Choose a value from 0.5 to 1."
    if "whatsapp_visibility" in data:
        if data["whatsapp_visibility"] in ("assigned", "all_agents"):
            changes["whatsapp_visibility"] = data["whatsapp_visibility"]
        else:
            errors["whatsapp_visibility"] = "Choose assigned or all_agents."
    if "whatsapp_provider" in data:
        if data["whatsapp_provider"] in ("official", "evolution"):
            changes["whatsapp_provider"] = data["whatsapp_provider"]
        else:
            errors["whatsapp_provider"] = "Choose official or evolution."
    if errors:
        services._fail(errors)
    applied = {}
    for k, v in changes.items():
        old = services.get_setting(k, services.DEFAULT_APP_NAME if k == "display_name" else None)
        if old != v:
            services.set_setting(k, v)
            applied[k] = {"from": old, "to": v}
    if applied:
        services.audit("settings.update", current_user(), "setting", ",".join(applied), applied)
        db.session.commit()
    return jsonify(display_name=services.get_setting("display_name", services.DEFAULT_APP_NAME), automation=services.automation_settings())
