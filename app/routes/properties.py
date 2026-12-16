from datetime import datetime, timezone
import io

from flask import Blueprint, jsonify, request, send_file

from .. import properties as pr, services
from ..auth import current_user, login_required, owner_required
from ..errors import ApiError
from ..permissions import can
from ..models import CentralProperty, CustomFieldDefinition, PropertyMedia, UserAccount
from ..extensions import db

bp = Blueprint("properties", __name__, url_prefix="/api")


def _json():
    return request.get_json(silent=True)


def _dict(v):
    return v if isinstance(v, dict) else {}


# ---------- HQ Inventory ----------
@bp.get("/properties")
@login_required
def list_properties():
    return jsonify(pr.list_properties(current_user(), request.args))


@bp.get("/properties/export")
@login_required
def export_properties():
    xlsx_bytes = pr.export_properties_xlsx(current_user(), request.args)
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    return send_file(
        io.BytesIO(xlsx_bytes),
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        as_attachment=True,
        download_name=f"hq-inventory-{stamp}.xlsx",
    )


@bp.get("/properties/filter-options")
@login_required
def filter_options():
    return jsonify(pr.filter_options(current_user()))


@bp.get("/properties/access-candidates")
@owner_required  # only the owner restricts visibility / assigns agents
def access_candidates():
    return jsonify(accounts=pr.access_candidates(current_user()))


@bp.post("/properties")
@login_required  # the owner, or an account holding 'add to HQ inventory' (checked in pr.create_property)
def create_property():
    p = pr.create_property(current_user(), _json())
    return jsonify(property=pr.serialize_property(p, current_user(), True)), 201


@bp.get("/properties/ai-parse/status")
@login_required
def ai_parse_status():
    return jsonify(pr.get_ai_parse_status(current_user()))


@bp.post("/properties/ai-parse")
@login_required
def ai_parse_property():
    return jsonify(pr.parse_property_post_with_ai(current_user(), _json()))


@bp.get("/properties/<code>")
@login_required
def get_property(code):
    u = current_user()
    p = pr.get_visible_property(u, code)
    return jsonify(property=pr.serialize_property(p, u, True))


@bp.get("/properties/<code>/changes")
@login_required
def changes(code):
    u = current_user()
    p = pr.get_visible_property(u, code)  # same 404 as the property itself
    return jsonify(items=pr.property_changes(u, p))


@bp.put("/properties/<code>/inventories")
@login_required
def set_property_inventories(code):
    u = current_user()
    p = pr.get_property(code) if u.role == "owner" else pr.get_visible_property(u, code)
    d = _json()
    if not isinstance(d, dict) or "inventory_codes" not in d:
        raise ApiError(400, "invalid_request", "Provide inventory_codes as a list.")
    inventories = pr.set_property_inventories(u, p, d["inventory_codes"])
    return jsonify(inventories=inventories, property=pr.serialize_property(p, u, True))


@bp.patch("/properties/<code>")
@login_required
def update_property(code):
    u = current_user()
    if u.role == "owner":
        p = pr.update_property(u, pr.get_property(code), _json())
    else:
        p = pr.get_visible_property(u, code)
        p = pr.update_property(u, p, _json()) if pr.is_creator(u, p) else pr.agent_edit_central(u, p, _json())
    return jsonify(property=pr.serialize_property(p, u, True))


@bp.delete("/properties/<code>")
@login_required
def delete_property(code):
    u = current_user()
    if u.role != "owner" and not can(u, "property.delete_hq"):
        raise ApiError(403, "forbidden", "You do not have permission to delete properties from the HQ Inventory.")
    if request.args.get("from_inventory") == "1" and u.role != "owner" and not can(u, "inventory.manage_entries"):
        raise ApiError(403, "forbidden", "You do not have permission to remove properties from inventories.")
    target = pr.get_property(code) if u.role == "owner" else pr.get_visible_property(u, code)
    pr.delete_property(u, target)
    return jsonify(ok=True)


@bp.post("/properties/<code>/publish")
@owner_required
def publish(code):
    d = _dict(_json())
    if d.get("visible_to_all") is True or "accounts" not in d or d.get("accounts") is None:
        accounts = pr._active_agent_codes()
    else:
        accounts = d.get("accounts", [])
    p = pr.set_access(current_user(), pr.get_property(code), accounts, d.get("editable"), publish=True)
    return jsonify(property=pr.serialize_property(p, current_user(), True))


@bp.put("/properties/<code>/access")
@owner_required
def access(code):
    d = _dict(_json())
    accounts = pr._active_agent_codes() if d.get("visible_to_all") is True else d.get("accounts", [])
    p = pr.set_access(current_user(), pr.get_property(code), accounts, d.get("editable"))
    return jsonify(property=pr.serialize_property(p, current_user(), True))


@bp.post("/properties/<code>/unpublish")
@owner_required
def unpublish(code):
    p = pr.get_property(code)
    pr.unpublish(current_user(), p)
    return jsonify(property=pr.serialize_property(p, current_user(), True))


@bp.get("/properties/<code>/history")
@owner_required
def history(code):
    return jsonify(items=pr.history(pr.get_property(code)))


# ---------- media ----------
@bp.post("/properties/<code>/media")
@login_required
def upload_media(code):
    u = current_user()
    m = pr.add_media(u, pr.get_visible_property(u, code), request.files.get("file"))
    return jsonify(media={"id": m.id, "kind": m.kind, "filename": m.filename, "mime": m.mime, "size": m.size}), 201


@bp.get("/media/<int:media_id>")
@login_required
def serve_media(media_id):
    m = db.session.get(PropertyMedia, media_id)
    p = db.session.get(CentralProperty, m.property_id) if m else None
    if not m or not p or not pr.visible_to(current_user(), p):
        raise ApiError(404, "not_found", "File not found.")
    download = request.args.get("download") == "1"
    resp = send_file(pr.media_dir() / m.stored_name, mimetype=m.mime, conditional=True,
                     as_attachment=download, download_name=m.filename if download else None)
    resp.headers["Cache-Control"] = "private, max-age=300"
    return resp


@bp.delete("/media/<int:media_id>")
@login_required
def delete_media(media_id):
    m = db.session.get(PropertyMedia, media_id)
    if not m:
        raise ApiError(404, "not_found", "File not found.")
    pr.remove_media(current_user(), m, db.session.get(CentralProperty, m.property_id))
    return jsonify(ok=True)


# ---------- custom fields (HQ Inventory scope AAA, or one inventory's own scope) ----------
@bp.get("/fields")
@login_required
def list_fields():
    u, scope = current_user(), request.args.get("scope", pr.CENTRAL)
    defs = pr.list_field_defs(u, scope, request.args.get("archived") == "1")
    core_defs = pr.list_core_field_defs(u)
    return jsonify(fields=[pr.serialize_field(f) for f in defs], types=pr.FIELD_TYPES, scope=scope,
                   core=[f["key"] for f in core_defs if f.get("active", True)],
                   core_fields=core_defs)


@bp.patch("/fields/core/<key>")
@login_required
def update_core_field(key):
    u = current_user()
    return jsonify(field=pr.update_core_field_def(u, key, _json()))


@bp.delete("/fields/core/<key>")
@login_required
def delete_core_field(key):
    pr.delete_core_field_def(current_user(), key)
    return jsonify(ok=True)


@bp.post("/fields")
@login_required
def create_field():
    return jsonify(field=pr.serialize_field(pr.create_field(current_user(), _json()))), 201


@bp.patch("/fields/<key>")
@login_required
def update_field(key):
    u = current_user()
    return jsonify(field=pr.serialize_field(pr.update_field(u, pr.manageable_field(u, key), _json())))


@bp.delete("/fields/<key>")
@login_required
def archive_field(key):
    u = current_user()
    body = _dict(_json())
    permanent = request.args.get("permanent") in ("1", "true", "yes") or body.get("permanent") is True
    f = pr.manageable_field(u, key)
    if permanent:
        pr.delete_field(u, f)
    else:
        pr.update_field(u, f, {"active": False})  # archived/hidden: values are kept
    return jsonify(ok=True)


@bp.post("/fields/media")
@login_required
def upload_field_media():
    m = pr.add_field_media(current_user(), request.files.get("file"))
    return jsonify(media=m), 201


@bp.get("/fields/media/<stored_name>")
@login_required
def serve_field_media(stored_name):
    import re
    if not re.fullmatch(r"[0-9a-f]{32}\.(jpg|png|webp|mp4|webm)", stored_name):
        raise ApiError(404, "not_found", "File not found.")
    path = pr.field_media_dir() / stored_name
    if not path.is_file():
        raise ApiError(404, "not_found", "File not found.")
    ext_mime = {v: k for k, v in pr.EXT.items()}
    download = request.args.get("download") == "1"
    resp = send_file(path, mimetype=ext_mime.get(path.suffix, "application/octet-stream"), conditional=True,
                     as_attachment=download, download_name=stored_name if download else None)
    resp.headers["Cache-Control"] = "private, max-age=300"
    return resp


@bp.delete("/fields/media/<stored_name>")
@login_required
def delete_field_media(stored_name):
    pr.remove_field_media(current_user(), stored_name)
    return jsonify(ok=True)


# ---------- inventories ----------
@bp.get("/inventories")
@login_required
def list_inventories():
    from ..models import Inventory
    u = current_user()
    q = pr.accessible_inventories_query(u).order_by(Inventory.id)
    return jsonify(inventories=pr.serialize_inventories(q.all()))


@bp.post("/inventories")
@login_required
def create_inventory():
    return jsonify(inventory=pr.serialize_inventory(pr.create_inventory(current_user(), _json()))), 201


@bp.patch("/inventories/<code>")
@login_required
def update_inventory(code):
    u = current_user()
    return jsonify(inventory=pr.serialize_inventory(pr.update_inventory(u, pr.get_inventory(u, code), _json())))


@bp.delete("/inventories/<code>")
@login_required
def delete_inventory(code):
    u = current_user()
    pr.delete_inventory(u, pr.get_inventory(u, code))
    return jsonify(ok=True)


@bp.get("/inventories/<code>/entries")
@login_required
def list_entries(code):
    u = current_user()
    return jsonify(pr.list_entries(u, pr.get_inventory(u, code), request.args))


@bp.post("/inventories/<code>/entries")
@login_required
def add_entry(code):
    u = current_user()
    inv, d = pr.get_inventory(u, code), _dict(_json())
    central_code = d.get("central_code")
    has_central = isinstance(central_code, str) and bool(central_code.strip())
    e = pr.link_entry(u, inv, central_code.strip()) if has_central else pr.create_standalone(u, inv, d)
    from ..models import CentralProperty as CP
    cp = db.session.get(CP, e.central_property_id) if e.central_property_id else None
    return jsonify(entry=pr.serialize_entry(e, cp, bool(cp), u)), 201


@bp.patch("/entries/<code>")
@login_required
def update_entry(code):
    u = current_user()
    e = pr.update_entry(u, pr.get_entry(u, code), _json())
    cp = db.session.get(CentralProperty, e.central_property_id) if e.central_property_id else None
    return jsonify(entry=pr.serialize_entry(e, cp, bool(cp and pr.visible_to(u, cp)), u))


@bp.delete("/entries/<code>")
@login_required
def remove_entry(code):
    u = current_user()
    pr.remove_entry(u, pr.get_entry(u, code))
    return jsonify(ok=True)
