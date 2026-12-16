from flask import Blueprint, jsonify, request

from .. import permissions, services
from ..auth import current_user, owner_required, staff_required
from ..models import AccountChangeRequest, UserAccount

bp = Blueprint("accounts", __name__, url_prefix="/api/accounts")


def _json():
    return request.get_json(silent=True)


@bp.get("/permissions")
@owner_required
def catalog():
    return jsonify(permissions=permissions.optional_catalog())  # only what the owner actually chooses


@bp.get("")
@staff_required
def list_accounts():
    me = current_user()
    rows = services.list_accounts(me, request.args.get("status", ""), request.args.get("q", "").strip())
    return jsonify(accounts=[services.serialize(u, viewer=me) for u in rows])


@bp.post("")
@owner_required
def create():
    me = current_user()
    u = services.create_account(me, _json())
    return jsonify(account=services.serialize(u, viewer=me)), 201


@bp.get("/<code>")
@staff_required
def detail(code):
    me = current_user()
    return jsonify(account=services.serialize(services.get_account(code, me), viewer=me))


@bp.patch("/<code>")
@staff_required
def update(code):
    me = current_user()
    u = services.update_account(me, services.get_account(code, me), _json())
    return jsonify(
        account=services.serialize(u, viewer=me),
        change_requested=bool(getattr(u, "_last_change_requested", False)),
        pending_requests=services.list_pending_requests_for_account(u) if u.role == "owner" else [],
    )


@bp.post("/<code>/reset-password")
@staff_required
def reset_password(code):
    me = current_user()
    data = _json() if isinstance(_json(), dict) else {}
    result = services.reset_password(me, services.get_account(code, me), data.get("password"), data.get("current_password"))
    return jsonify(result or {"ok": True})


@bp.get("/change-requests")
@staff_required
def account_change_requests():
    me = current_user()
    if me.role == "developer":
        return jsonify(requests=services.list_account_change_requests(me))
    return jsonify(
        requests=services.list_pending_requests_for_account(me),
        approval_required=services.owner_change_approval_enabled(),
    )


@bp.post("/<code>/disable")
@staff_required
def disable(code):
    me = current_user()
    return jsonify(account=services.serialize(services.set_status(me, services.get_account(code, me), "disabled"), viewer=me))


@bp.post("/<code>/enable")
@staff_required
def enable(code):
    me = current_user()
    return jsonify(account=services.serialize(services.set_status(me, services.get_account(code, me), "active"), viewer=me))


@bp.delete("/<code>")
@owner_required
def delete(code):
    me = current_user()
    services.delete_account(me, services.get_account(code, me))
    return jsonify(ok=True)
