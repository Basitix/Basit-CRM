"""Clients, conflict review/resolution, ownership transfer, viewings (معاينات), and viewing bubble API."""
from flask import Blueprint, jsonify, request, send_file
from sqlalchemy import func

from .. import clients_service as cs, services
from ..auth import current_user, login_required
from ..errors import ApiError
from ..extensions import db
from ..models import ClientConflict, ClientContact, UserAccount

bp = Blueprint("clients", __name__, url_prefix="/api")


def _json():
    return request.get_json(silent=True) or {}


@bp.get("/clients")
@login_required
def list_clients():
    me = current_user()
    return jsonify(cs.list_clients_for_user(me, request.args))


@bp.get("/clients/agents")
@login_required
def list_client_agents():
    """Active agents/owner list + client inbox counts for management switcher (mirrors /api/whatsapp/agents)."""
    me = current_user()
    if not cs.is_manager(me):
        own_cnt = ClientContact.query.filter_by(primary_agent_id=me.id).count()
        return jsonify(
            agents=[{"code": me.account_code, "name": me.display_name, "role": me.role, "count": own_cnt}],
            owner_inbox={"code": me.account_code, "name": me.display_name, "count": own_cnt},
            all_count=own_cnt,
            unassigned_count=0,
            open_conflicts_count=0,
            selected_inbox=me.account_code,
        )
    rows = (
        UserAccount.query.filter(
            UserAccount.status == "active",
            UserAccount.role.in_(("agent", "owner")),
        )
        .order_by(UserAccount.display_name.asc(), UserAccount.id.asc())
        .all()
    )
    counts_by_owner = dict(
        db.session.query(ClientContact.primary_agent_id, func.count(ClientContact.id))
        .group_by(ClientContact.primary_agent_id)
        .all()
    )
    all_count = sum(int(v or 0) for v in counts_by_owner.values())
    unassigned_count = int(counts_by_owner.get(None, 0) or 0)
    open_conflicts_count = ClientConflict.query.filter_by(status="open").count()
    owner_inbox = {
        "code": me.account_code,
        "name": me.display_name,
        "count": int(counts_by_owner.get(me.id, 0) or 0),
    }
    return jsonify(
        agents=[
            {"code": u.account_code, "name": u.display_name, "role": u.role, "count": int(counts_by_owner.get(u.id, 0) or 0)}
            for u in rows
        ],
        owner_inbox=owner_inbox,
        all_count=all_count,
        unassigned_count=unassigned_count,
        open_conflicts_count=open_conflicts_count,
        selected_inbox=(me.settings or {}).get("clients_owner_inbox"),
    )


@bp.put("/clients/active-inbox")
@login_required
def clients_active_inbox_put():
    me = current_user()
    if not cs.is_manager(me):
        raise ApiError(403, "forbidden", "Only managers can switch client inboxes.")
    d = _json()
    if not isinstance(d, dict):
        raise ApiError(400, "invalid_request", "Body must be a JSON object.")
    raw = d.get("account")
    if raw in (None, "", "all"):
        value = "all"
    elif raw == "unassigned":
        value = "unassigned"
    elif isinstance(raw, str):
        code = raw.strip()
        target = UserAccount.query.filter(
            UserAccount.account_code == code,
            UserAccount.role.in_(("agent", "owner")),
        ).first()
        if not target:
            raise ApiError(400, "invalid_agent", "Choose an existing agent or owner account.")
        value = target.account_code
    else:
        raise ApiError(400, "invalid_request", "account must be a string or null.")
    services.patch_account_settings(me, {"clients_owner_inbox": value})
    db.session.commit()
    return jsonify(selected_inbox=value)


@bp.get("/clients/forward-targets")
@login_required
def client_forward_targets():
    me = current_user()
    q_str = request.args.get("q", "")
    raw_lim = request.args.get("limit", "30")
    lim = int(raw_lim) if str(raw_lim).isdigit() else 30
    return jsonify(clients=cs.list_forward_targets(me, q_str=q_str, limit=lim))


@bp.get("/clients/<int:client_id>")
@login_required
def client_detail(client_id):
    return jsonify(client=cs.get_client_detail(current_user(), client_id))


@bp.put("/clients/<int:client_id>/waitlist")
@login_required
def client_waitlist_put(client_id):
    return jsonify(waitlist=cs.upsert_client_waitlist(current_user(), client_id, _json()))


@bp.get("/clients/<int:client_id>/avatar")
@login_required
def client_avatar(client_id):
    """Serve cached WhatsApp profile picture for a visible client."""
    fpath, mime = cs.get_client_avatar_file(current_user(), client_id)
    resp = send_file(fpath, mimetype=mime, max_age=3600)
    resp.headers["Cache-Control"] = "private, max-age=3600"
    resp.headers["X-Frame-Options"] = "SAMEORIGIN"
    resp.headers["Content-Security-Policy"] = "default-src 'none'; img-src 'self'; frame-ancestors 'self'"
    return resp


@bp.get("/clients/<int:client_id>/chat")
@login_required
def client_chat(client_id):
    before = request.args.get("before")
    raw_limit = request.args.get("limit", "50")
    limit = int(raw_limit) if str(raw_limit).isdigit() else 50
    return jsonify(cs.get_client_chat(current_user(), client_id, before=before, limit=limit))


@bp.patch("/clients/<int:client_id>/notes")
@login_required
def client_notes(client_id):
    data = _json()
    if not isinstance(data, dict) or "notes" not in data:
        raise ApiError(400, "invalid_json", "Provide notes.")
    c = cs.update_client_notes(current_user(), client_id, data.get("notes", ""), base_version=data.get("base_version"))
    return jsonify(
        ok=True,
        notes=c.notes,
        version=int(getattr(c, "version", 1) or 1),
        updated_by=getattr(c, "updated_by", None),
        notes_last_edited=cs._notes_last_edited_info(c.id),
    )


@bp.post("/clients/<int:client_id>/transfer")
@login_required
def transfer_one(client_id):
    data = _json()
    c = cs.transfer_client_ownership(current_user(), client_id, data.get("agent"))
    return jsonify(ok=True, client=cs.get_client_detail(current_user(), c.id))


@bp.post("/clients/bulk-transfer")
@login_required
def transfer_bulk():
    data = _json()
    count = cs.bulk_transfer_agent_clients(current_user(), data.get("from_agent"), data.get("to_agent"))
    return jsonify(ok=True, count=count)


@bp.get("/conflicts")
@login_required
def conflicts_list():
    return jsonify(items=cs.list_conflicts(current_user(), request.args))


@bp.post("/conflicts/<int:conflict_id>/resolve")
@login_required
def conflict_resolve(conflict_id):
    cf = cs.resolve_conflict(current_user(), conflict_id)
    return jsonify(ok=True, conflict=cs.serialize_conflict(cf))


@bp.get("/viewings")
@login_required
def viewings_list():
    return jsonify(items=cs.list_viewings_for_user(current_user(), request.args))


@bp.post("/viewings")
@login_required
def viewings_create():
    return jsonify(cs.create_viewing(current_user(), request.get_json(silent=True))), 201


@bp.patch("/viewings/<int:viewing_id>")
@login_required
def viewings_update(viewing_id):
    return jsonify(cs.update_viewing(current_user(), viewing_id, request.get_json(silent=True)))


@bp.post("/viewings/<int:viewing_id>/cancel")
@login_required
def viewings_cancel(viewing_id):
    return jsonify(viewing=cs.cancel_viewing(current_user(), viewing_id))


@bp.post("/viewings/<int:viewing_id>/outcome")
@bp.post("/viewings/<int:viewing_id>/feedback")
@login_required
def viewings_outcome(viewing_id):
    return jsonify(viewing=cs.save_viewing_outcome(current_user(), viewing_id, request.get_json(silent=True)))


@bp.get("/viewings/bubble")
@login_required
def viewings_bubble():
    return jsonify(cs.get_bubble_payload(current_user()))
