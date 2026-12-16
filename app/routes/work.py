from flask import Blueprint, jsonify, request

from .. import services, workflow as wf
from ..auth import current_user, login_required, owner_required
from ..extensions import db
from ..models import Announcement

bp = Blueprint("work", __name__, url_prefix="/api")


def _json():
    return request.get_json(silent=True)


@bp.get("/activity")
@login_required
def activity():
    return jsonify(wf.list_events(current_user(), request.args))


@bp.post("/activity/read")
@login_required
def activity_read():
    wf.mark_read(current_user(), _json())
    return jsonify(ok=True)


@bp.get("/tasks")
@login_required
def tasks():
    return jsonify(tasks=wf.list_tasks(current_user(), request.args))


@bp.get("/tasks/assignees")
@login_required
def task_assignees():
    return jsonify(accounts=wf.assignees(current_user()))


@bp.get("/tasks/properties")
@login_required
def task_properties():
    """Properties the sender and the chosen account may both see: the only ones the task form offers."""
    from ..models import UserAccount
    u = current_user()
    code = request.args.get("for")
    target = UserAccount.query.filter_by(account_code=code, status="active").first() if code and code != u.account_code else u
    return jsonify(properties=wf.referenceable_properties(u, target or u, request.args.get("q", "").strip()))


@bp.post("/tasks")
@login_required
def task_create():
    return jsonify(task=wf.serialize_task(wf.create_task(current_user(), _json()))), 201


@bp.patch("/tasks/<int:task_id>")
@login_required
def task_update(task_id):
    u = current_user()
    return jsonify(task=wf.serialize_task(wf.update_task(u, wf.get_task(u, task_id), _json())))


@bp.delete("/tasks/<int:task_id>")
@login_required
def task_delete(task_id):
    u = current_user()
    wf.delete_task(u, wf.get_task(u, task_id))
    return jsonify(ok=True)


@bp.get("/announcements")
@login_required
def announcements():
    u = current_user()
    extra = {"developer_announcements": wf.list_dev_announcements(u), "drafts": wf.list_announcement_drafts(u)} if u.role == "owner" else {}
    return jsonify(announcements=wf.list_announcements(u), **extra)


@bp.post("/announcements")
@owner_required
def announcement_create():
    a = wf.create_announcement(current_user(), _json())
    return jsonify(id=a.id), 201


@bp.patch("/announcements/<int:announcement_id>")
@owner_required
def announcement_update(announcement_id):
    a = wf.update_announcement_draft(current_user(), announcement_id, _json())
    return jsonify(id=a.id)


@bp.post("/announcements/<int:announcement_id>/send")
@owner_required
def announcement_send(announcement_id):
    wf.send_announcement(current_user(), announcement_id)
    return jsonify(ok=True)


@bp.delete("/announcements/<int:announcement_id>")
@owner_required
def announcement_delete(announcement_id):
    actor = current_user()
    announcement = db.session.get(Announcement, announcement_id)
    if announcement and announcement.status == "draft":
        wf.delete_announcement_draft(actor, announcement_id)
    else:
        wf.delete_announcement(actor, announcement_id)
    return jsonify(ok=True)


@bp.post("/announcements/<int:announcement_id>/read")
@login_required
def announcement_read(announcement_id):
    wf.mark_announcement_read(current_user(), announcement_id)
    return jsonify(ok=True)


@bp.post("/announcements/<int:announcement_id>/clear")
@login_required
def announcement_clear(announcement_id):
    wf.clear_announcement(current_user(), announcement_id)
    return jsonify(ok=True)
