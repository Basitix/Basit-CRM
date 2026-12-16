"""Product updates ("what's new"). The newest one is pinned at the top of every signed-in user's activity panel until the
developer posts the next. Only the developer account can post or remove them; they are kept in application_settings,
so they live in the database and survive restarts and upgrades."""
import secrets

from flask import Blueprint, jsonify, request

from .. import services
from ..auth import current_user, developer_required, login_required, staff_required
from ..models import utcnow
from ..errors import ApiError
from ..extensions import db

bp = Blueprint("updates", __name__, url_prefix="/api/updates")
KEY, KEEP = "app_updates", 50


def _all():
    value = services.get_setting(KEY, [])
    return value if isinstance(value, list) else []


@bp.get("/latest")
@login_required
def latest():
    items = _all()
    return jsonify(update=items[0] if items else None)


@bp.get("")
@staff_required
def history():
    return jsonify(updates=_all())


@bp.post("")
@developer_required
def post():
    d = services._body(request.get_json(silent=True))
    title = d.get("title").strip() if isinstance(d.get("title"), str) else ""
    raw = d.get("items")
    items = [i.strip() for i in raw if isinstance(i, str) and i.strip()] if isinstance(raw, list) else []
    errors = {}
    if not 1 <= len(title) <= 80:
        errors["title"] = "Write a title of up to 80 characters."
    if not 1 <= len(items) <= 12 or any(len(i) > 200 for i in items):
        errors["items"] = "List 1 to 12 changes, each up to 200 characters."
    if errors:
        services._fail(errors)
    update = {"id": secrets.token_hex(4), "created_at": services.iso(utcnow()), "title": title, "items": items,
              "by": current_user().account_code}
    services.update_setting(KEY, [], lambda cur: [update, *(cur if isinstance(cur, list) else [])][:KEEP])
    services.audit("update.post", current_user(), "update", update["id"], {"title": title})
    db.session.commit()
    return jsonify(update=update), 201


@bp.delete("/<uid>")
@developer_required
def remove(uid):
    found = False

    def _drop(cur):
        nonlocal found
        items = cur if isinstance(cur, list) else []
        keep = [u for u in items if u.get("id") != uid]
        found = len(keep) != len(items)
        return keep if found else items

    services.update_setting(KEY, [], _drop)
    if not found:
        raise ApiError(404, "not_found", "Update not found.")
    services.audit("update.delete", current_user(), "update", uid)
    db.session.commit()
    return jsonify(ok=True)
