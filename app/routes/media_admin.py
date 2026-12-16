"""WhatsApp media: developer maintenance/analytics endpoints, plus thumbnails and the protect switch for chat users."""
from flask import Blueprint, jsonify, request, send_file

from .. import log_buffer, media_lifecycle as lc, media_maintenance as mm, media_store as store, messaging as ms, services
from ..auth import current_user, developer_required, login_required, owner_required
from ..errors import ApiError
from ..extensions import db
from ..models import MaintenanceRun, MediaJob, MediaPendingDeletion, Message, MessageMedia, utcnow

bp = Blueprint("media_admin", __name__, url_prefix="/api")

LIMITS = {"min_savings_pct": (1, 90), "min_savings_kb": (0, 10240), "monthly_days": (7, 365), "yearly_days": (30, 3650),
          "pfp_retention_days": (7, 3650), "max_job_attempts": (1, 10), "pressure_cpu": (50, 100), "pressure_ram": (50, 100), "job_batch": (1, 8)}


def _body():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ApiError(400, "invalid_json", "Send a JSON object.")
    return data


def serialize_run(r):
    return {"id": r.id, "kind": r.kind, "dry_run": r.dry_run, "trigger": r.trigger, "status": r.status, "step": r.step,
            "counters": r.counters, "report": r.report, "error": r.error, "requested_by": r.requested_by,
            "created_at": services.iso(r.created_at), "started_at": services.iso(r.started_at),
            "finished_at": services.iso(r.finished_at), "heartbeat_at": services.iso(r.heartbeat_at)}


# ---------------- developer ----------------
@bp.get("/dev/media/overview")
@developer_required
def overview():
    runs = MaintenanceRun.query.order_by(MaintenanceRun.id.desc()).limit(10).all()
    pending = (MediaPendingDeletion.query.filter_by(status="pending").order_by(MediaPendingDeletion.id).limit(50).all())
    failed = MediaJob.query.filter_by(status="failed").order_by(MediaJob.id.desc()).limit(50).all()
    queue = {s: n for s, n in db.session.query(MediaJob.status, db.func.count(MediaJob.id)).group_by(MediaJob.status)}
    return jsonify(
        stats=lc.storage_stats(), settings=lc.settings(), queue=queue,
        formats={"avif": store.avif_available(), "webp": True},
        schedule={"last_monthly_at": services.get_setting("media_last_monthly_at"),
                  "last_yearly_at": services.get_setting("media_last_yearly_at")},
        runs=[serialize_run(r) for r in runs],
        pending_deletions=[{"id": p.id, "path": p.path, "reason": p.reason, "bytes": p.bytes, "attempts": p.attempts,
                            "error": p.last_error, "created_at": services.iso(p.created_at),
                            "last_attempt_at": services.iso(p.last_attempt_at)} for p in pending],
        failed_jobs=[{"id": j.id, "media_id": j.media_id, "kind": j.kind, "attempts": j.attempts, "error": j.error,
                      "finished_at": services.iso(j.finished_at)} for j in failed])


@bp.post("/dev/media/maintenance")
@developer_required
def maintenance_start():
    d = _body()
    kind, dry = d.get("kind"), d.get("dry_run")
    if not isinstance(dry, bool):
        raise ApiError(400, "invalid_mode", "Choose Dry Run or Execute.")
    user = current_user()
    run = mm.request(kind, dry, user.account_code)
    services.audit("media.maintenance_requested", user, "maintenance_run", str(run.id), {"kind": kind, "dry_run": dry})
    db.session.commit()
    return jsonify(run=serialize_run(run)), 202


@bp.get("/dev/media/maintenance/<int:run_id>")
@developer_required
def maintenance_get(run_id):
    run = db.session.get(MaintenanceRun, run_id)
    if run is None:
        raise ApiError(404, "not_found", "Maintenance run not found.")
    return jsonify(run=serialize_run(run))


@bp.post("/dev/media/jobs/<int:job_id>/retry")
@developer_required
def job_retry(job_id):
    job = db.session.get(MediaJob, job_id)
    if job is None or job.status != "failed":
        raise ApiError(404, "not_found", "No failed job with that id.")
    if MediaJob.query.filter(MediaJob.media_id == job.media_id, MediaJob.kind == job.kind,
                             MediaJob.status.in_(("queued", "running"))).first():
        raise ApiError(409, "already_queued", "This image already has a job waiting.")
    job.status, job.attempts, job.run_after, job.error = "queued", 0, utcnow(), ""
    media = db.session.get(MessageMedia, job.media_id)
    if media is not None:
        media.opt_status = "queued"
    db.session.commit()
    return jsonify(ok=True)


@bp.put("/dev/media/settings")
@developer_required
def settings_put():
    d, errors, clean = _body(), {}, {}
    for key, value in d.items():
        if key == "image_format":
            if value in ("auto", "avif", "webp"):
                clean[key] = value
            else:
                errors[key] = "Choose Automatic, AVIF or WebP."
        elif key in LIMITS:
            lo, hi = LIMITS[key]
            if isinstance(value, int) and not isinstance(value, bool) and lo <= value <= hi:
                clean[key] = value
            else:
                errors[key] = f"Enter a whole number from {lo} to {hi}."
        else:
            errors[key] = "Unknown setting."
    merged = {**lc.settings(), **clean}
    if "yearly_days" not in errors and merged["yearly_days"] <= merged["monthly_days"]:
        errors["yearly_days"] = "The one-year stage must come after the first-month stage."
    if errors:
        raise ApiError(400, "validation", "Check the highlighted settings.", errors)
    for key, value in clean.items():
        services.set_setting("media_" + key, value)
    services.audit("media.settings", current_user(), "media", "settings", clean)
    db.session.commit()
    return jsonify(settings=lc.settings())


@bp.get("/dev/logs")
@developer_required
def logs_get():
    """Recent application log lines. Poll with after=<last> to receive only what is new."""
    def number(name, default, lo, hi):
        try:
            return min(max(int(request.args.get(name, default)), lo), hi)
        except ValueError:
            raise ApiError(400, "invalid_value", f"{name} must be a whole number.") from None
    source = request.args.get("source") or None
    if source not in (None, "api", "media", "maintenance"):
        raise ApiError(400, "invalid_value", "Unknown log source.")
    level = {"warning": 30}.get(request.args.get("level", ""), 0)
    rows, last, gap = log_buffer.handler().read(number("after", 0, 0, 10**12), number("limit", 300, 1, 500), source, level)
    return jsonify(entries=rows, last=last, gap=gap)


@bp.post("/dev/logs/clear")
@developer_required
def logs_clear():
    log_buffer.handler().clear()
    return jsonify(ok=True)


# ---------------- chat users ----------------
def _visible_media(media_id):
    """The same visibility rule as the conversation the attachment belongs to (owner scope, assignment, line)."""
    m = db.session.get(MessageMedia, media_id)
    msg = db.session.get(Message, m.message_id) if m else None
    if msg is None:
        raise ApiError(404, "not_found", "Attachment not found.")
    owner_agent = ms.owner_agent_scope(request.args.get("agent"))
    ms.get_visible_conversation(current_user(), msg.conversation_id, owner_agent)
    return m


@bp.get("/whatsapp/media/<int:media_id>/thumb")
@login_required
def thumbnail(media_id):
    m = _visible_media(media_id)
    if m.status != "stored" or not store.exists(m.thumb_name):
        raise ApiError(404, "not_found", "No thumbnail.")
    resp = send_file(store.path_of(m.thumb_name), mimetype="image/webp", conditional=True)
    resp.headers["Cache-Control"] = "private, max-age=3600"
    return resp


@bp.put("/whatsapp/media/<int:media_id>/protect")
@owner_required
def protect(media_id):
    value = _body().get("protected")
    if not isinstance(value, bool):
        raise ApiError(400, "invalid_value", "Send protected: true or false.")
    m = _visible_media(media_id)
    m.protected = value
    services.audit("media.protected" if value else "media.unprotected", current_user(), "media", str(m.id))
    db.session.commit()
    return jsonify(media=ms.serialize_media(m))
