"""WhatsApp image lifecycle: variants on arrival (stage 1), first-month replacement (stage 2), one-year optimization
(stage 3), and verified deletion of every superseded file.

Invariants
- `MessageMedia.stored_name` always names the preferred file, so the existing serving route never sees a missing file.
- A file is deleted only after its replacement is committed, decodes, matches its checksum and is the primary reference.
- Every superseded file gets a MediaPendingDeletion row in the same transaction as the swap; the row stays 'pending'
  until the file is verified gone, and is retried with backoff.
- Age comes from `received_at`; opening a message never changes it, and `opt_stage` makes every stage run once."""
import logging
import time
from datetime import timedelta
from pathlib import Path

from flask import current_app
from sqlalchemy import func, literal_column
from sqlalchemy.exc import IntegrityError

from . import media_store as store, services
from .extensions import db
from .models import (Conversation, MediaJob, MediaPendingDeletion, Message, MessageMedia, utcnow)

DEFAULTS = {"image_format": "auto", "min_savings_pct": 10, "min_savings_kb": 10, "monthly_days": 30,
            "yearly_days": 365, "pfp_retention_days": 90, "max_job_attempts": 3, "pressure_cpu": 85, "pressure_ram": 90, "job_batch": 2}
PRIORITY = {"initial": 10, "monthly": 50, "yearly": 80}  # lower runs first; >= 50 is postponed under pressure
STALE_JOB = timedelta(minutes=15)
log = logging.getLogger("mm.media")


def setting(key):
    return services.get_setting("media_" + key, DEFAULTS[key])


def settings():
    return {k: setting(k) for k in DEFAULTS}


def age_days(m, now=None):
    return ((now or utcnow()) - m.received_at).days


def meaningful(old_size, new_size):
    """Replacing must save at least the configured percentage AND a minimum number of bytes."""
    saved = (old_size or 0) - new_size
    return saved >= (old_size or 0) * setting("min_savings_pct") / 100 and saved >= setting("min_savings_kb") * 1024


def under_pressure():
    """(bool, reason). Measured, never estimated; without psutil nothing is postponed."""
    try:
        import psutil
    except ImportError:
        return False, ""
    cpu, ram = psutil.cpu_percent(interval=None), psutil.virtual_memory().percent
    if cpu >= setting("pressure_cpu"):
        return True, f"CPU at {cpu:.0f}%"
    if ram >= setting("pressure_ram"):
        return True, f"memory at {ram:.0f}%"
    return False, ""


# ---------------- queue ----------------
def enqueue(media, kind, run_after=None):
    """Add a job unless one for this media and kind is already queued or running. Returns True when added."""
    try:
        with db.session.begin_nested():
            db.session.add(MediaJob(media_id=media.id, kind=kind, priority=PRIORITY[kind], run_after=run_after or utcnow()))
            db.session.flush()
    except IntegrityError:
        return False
    return True


def is_image(m):
    return (m.mime or "") in store.IMAGE_MIMES or (m.mime or "") == "image/avif"


def on_stored(m, message):
    """Called by messaging.process_media in the same transaction that marks the file stored. The original is already
    available to the chat; this only queues the background work."""
    if message is None or message.msg_type != "image" or m.mime not in store.IMAGE_MIMES:
        return
    m.original_name, m.original_size, m.format = m.stored_name, m.size, m.mime.split("/")[1]
    m.opt_status = "queued"
    if enqueue(m, "initial"):
        log.info("media %s queued for optimization", m.media_id)


def recover_stale_jobs(max_age=STALE_JOB):
    """Jobs left 'running' by a crash or restart go back to the queue. Safe because every step is idempotent."""
    cutoff = utcnow() - max_age
    stale = MediaJob.query.filter(MediaJob.status == "running", MediaJob.started_at <= cutoff).all()
    for job in stale:
        job.status, job.error = "queued", "Recovered after an interrupted run."
        media = db.session.get(MessageMedia, job.media_id)
        if media is not None and media.opt_status == "processing":
            media.opt_status = "queued"
    if stale:
        log.warning("%s interrupted optimization job(s) queued again", len(stale))
        db.session.commit()
    return len(stale)


def _claim():
    q = MediaJob.query.filter(MediaJob.status == "queued", MediaJob.run_after <= utcnow())
    if under_pressure()[0]:
        q = q.filter(MediaJob.priority < 50)
    job = q.order_by(MediaJob.priority, MediaJob.id).with_for_update(skip_locked=True).first()
    if job is None:
        db.session.rollback()
        return None
    job.status, job.started_at, job.attempts = "running", utcnow(), job.attempts + 1
    media = db.session.get(MessageMedia, job.media_id)
    if media is not None:
        media.opt_status = "processing"
    db.session.commit()
    return job.id


def process_jobs(limit=None):
    """One batch of queued optimization jobs. Called from the media worker thread, never from a request."""
    recover_stale_jobs()
    done = 0
    for _ in range(limit or setting("job_batch")):
        job_id = _claim()
        if job_id is None:
            break
        _run_job(job_id)
        done += 1
    return done


def _run_job(job_id):
    started = time.monotonic()
    job = db.session.get(MediaJob, job_id)
    runner = {"initial": run_initial, "monthly": run_monthly, "yearly": run_yearly}[job.kind]
    try:
        result = runner(job.media_id)
        status, error = ("skipped" if result.get("skipped") else "done"), result.get("note", "")
    except Exception as exc:  # noqa: BLE001 - recorded, retried with backoff, never raised into the worker
        db.session.rollback()
        current_app.logger.warning("Media job %s (%s) failed: %s", job_id, job.kind, exc)
        status, error = "failed", f"{exc.__class__.__name__}: {exc}".replace(str(store.base_dir()), "<media>")[:300]
    job = db.session.get(MediaJob, job_id)
    media = db.session.get(MessageMedia, job.media_id)
    job.duration_ms, job.finished_at, job.error = int((time.monotonic() - started) * 1000), utcnow(), error
    if status == "failed" and job.attempts < setting("max_job_attempts"):
        job.status, job.run_after = "queued", utcnow() + timedelta(seconds=60 * 2 ** job.attempts)
        job.finished_at = None
        if media is not None:
            media.opt_status, media.opt_note = "queued", error[:200]
    else:
        job.status = status
        if media is not None:
            media.opt_status = {"done": "done", "skipped": "skipped", "failed": "failed"}[status]
            media.opt_note = error[:200]
            media.last_processed_at = utcnow()
    seconds = (job.duration_ms or 0) / 1000
    if job.status == "queued":
        log.warning("%s job for media %s failed, retrying at %s: %s", job.kind, job.media_id,
                    job.run_after.strftime("%H:%M:%S"), error)
    elif job.status == "failed":
        log.warning("%s job for media %s failed for good: %s", job.kind, job.media_id, error)
    else:
        log.info("%s job for media %s %s in %.1fs%s", job.kind, job.media_id, job.status, seconds,
                 f" ({error})" if error else "")
    db.session.commit()


# ---------------- eligibility (shared with maintenance) ----------------
def _images():
    return (MessageMedia.query.join(Message, Message.id == MessageMedia.message_id)
            .filter(MessageMedia.status == "stored", Message.msg_type == "image",
                    MessageMedia.mime.in_(list(store.IMAGE_MIMES) + ["image/avif"])))


def monthly_candidates(now=None):
    cutoff = (now or utcnow()) - timedelta(days=setting("monthly_days"))
    return _images().filter(MessageMedia.opt_stage.in_((0, 1)), MessageMedia.received_at <= cutoff,
                            MessageMedia.protected.is_(False))


def yearly_candidates(now=None):
    cutoff = (now or utcnow()) - timedelta(days=setting("yearly_days"))
    return _images().filter(MessageMedia.opt_stage == 2, MessageMedia.received_at <= cutoff, MessageMedia.protected.is_(False))


def backfill_candidates(now=None):
    """Images stored before this feature existed (or whose job was lost) that are still within their first month."""
    cutoff = (now or utcnow()) - timedelta(days=setting("monthly_days"))
    return _images().filter(MessageMedia.opt_stage == 0, MessageMedia.received_at > cutoff, MessageMedia.opt_status == "none")


# ---------------- helpers for the stages ----------------
def _owned(m):
    """The media must still belong to an existing message in an existing conversation."""
    msg = db.session.get(Message, m.message_id) if m else None
    return bool(msg and db.session.get(Conversation, msg.conversation_id))


def verify_retrievable(m):
    """What the serving route needs: the preferred file exists, has the recorded size and checksum, and decodes."""
    path = store.path_of(m.stored_name)
    if not path.is_file() or path.stat().st_size != m.size:
        raise store.MediaError("The preferred file is missing or has the wrong size.")
    if m.checksum and store.sha256_file(path) != m.checksum:
        raise store.MediaError("The preferred file does not match its checksum.")
    store.inspect(path)


def _discard(*rels):
    for rel in rels:
        if rel:
            store.delete_file(rel)


def _point_at(m, v):
    """Make candidate `v` the preferred file."""
    old_ext = Path(m.filename).suffix if m.filename else ""
    m.stored_name, m.mime, m.size, m.format = v["rel"], v["mime"], v["size"], v["format"]
    m.width, m.height, m.checksum = v["width"], v["height"], v["sha256"]
    if m.filename and old_ext:
        m.filename = (Path(m.filename).stem + store.FORMATS[v["format"]][1])[:120]


def _current_variant(m):
    return {"rel": m.stored_name, "mime": m.mime, "size": m.size, "format": m.format, "width": m.width,
            "height": m.height, "sha256": m.checksum}


def _queue_deletion(m, rel, reason):
    """Record a superseded file in the current transaction. Idempotent per path."""
    if not rel or MediaPendingDeletion.query.filter_by(path=rel, status="pending").first():
        return
    try:
        size = store.path_of(rel).stat().st_size
    except OSError:
        size = 0
    db.session.add(MediaPendingDeletion(media_id=m.id, path=rel, reason=reason, bytes=size))


def _locked(media_id):
    return MessageMedia.query.filter_by(id=media_id).with_for_update().populate_existing().first()


def _basics(m, src):
    """Fill the size/format facts of a file that has not been inspected yet."""
    path = store.path_of(src)
    w, h, fmt = store.inspect(path)
    if m.original_width is None:
        m.original_width, m.original_height = w, h
    if not m.width:
        m.width, m.height = w, h
    m.format = m.format or fmt
    if not m.checksum:
        m.checksum = store.sha256_file(path)
    if not m.original_size:
        m.original_size = path.stat().st_size


def _variants(m, src):
    """Thumbnail and preview from `src`, only when missing or unreadable."""
    made = []
    for field, purpose, sub in (("thumb_name", "thumb", "thumbnails"), ("preview_name", "preview", "previews")):
        current = getattr(m, field)
        if current and store.exists(current):
            continue
        v = store.encode_variant(src, purpose, sub)
        if v is None:
            continue
        try:
            store.verify_variant(v["rel"], src, max_side=store.PROFILES[purpose][0])
        except store.MediaError:
            _discard(v["rel"])
            continue
        setattr(m, field, v["rel"])
        made.append(v["rel"])
    return made


# ---------------- stage 1: initial processing ----------------
def run_initial(media_id):
    m = db.session.get(MessageMedia, media_id)
    if m is None or m.status != "stored" or not _owned(m) or not is_image(m):
        return {"skipped": True, "note": "Not an image that can be processed."}
    if m.opt_stage >= 1:
        return {"skipped": True, "note": "Already processed."}
    original = m.original_name or m.stored_name
    if not store.exists(original):
        raise store.MediaError("The received file is missing.")
    if store.is_animated(store.path_of(original)):
        m.opt_stage, m.opt_note = 1, "Animated image kept as received."
        db.session.commit()
        return {"skipped": True, "note": m.opt_note}
    m.original_name = original
    _basics(m, original)
    created = []
    try:
        created += _variants(m, original)
        cand = store.encode_variant(original, "initial", "optimized", setting("image_format"))
        if cand:
            created.append(cand["rel"])
        note = ""
        if cand and meaningful(m.original_size, cand["size"]):
            store.verify_variant(cand["rel"], original, max_side=store.PROFILES["initial"][0])
            m = _locked(media_id)
            if m.opt_stage != 0 or m.stored_name != original:
                _discard(*created)
                db.session.rollback()
                return {"skipped": True, "note": "Changed while processing."}
            before = _current_variant(m)
            _point_at(m, cand)
            m.opt_stage, m.last_optimized_at = 1, utcnow()
            db.session.commit()
            try:
                verify_retrievable(m)
            except Exception:
                _point_at(m, before)  # the received file is still there: put it back
                m.opt_stage = 0
                db.session.commit()
                raise
            created.remove(cand["rel"])
        else:
            note = "Received file is already efficient; kept as is."
            m = _locked(media_id)
            m.opt_stage = 1
            db.session.commit()
            _discard(*[r for r in created if not _is_referenced(r)])  # the unused candidate
        m.opt_note = note
        db.session.commit()
        return {"note": note}
    except Exception:
        db.session.rollback()
        _discard(*[r for r in created if not _is_referenced(r)])
        raise


def _is_referenced(rel):
    return db.session.query(MessageMedia.id).filter(
        (MessageMedia.stored_name == rel) | (MessageMedia.original_name == rel) |
        (MessageMedia.thumb_name == rel) | (MessageMedia.preview_name == rel)).first() is not None


# ---------------- stage 2: first-month replacement ----------------
def run_monthly(media_id, dry_run=False):
    m = db.session.get(MessageMedia, media_id)
    if m is None or m.status != "stored" or not _owned(m) or not is_image(m):
        return {"skipped": True, "note": "Not an image that can be processed."}
    if m.protected:
        return {"skipped": True, "note": "Protected by an administrator."}
    if m.opt_stage >= 2:
        return {"skipped": True, "note": "First-month replacement already done."}
    if age_days(m) < setting("monthly_days"):
        return {"skipped": True, "note": "Not yet 30 days old."}
    original, current = m.original_name or m.stored_name, m.stored_name
    stage_a = current if current != original else None
    original_ok = store.exists(original)
    source = original if original_ok else stage_a
    if not source or not store.exists(source):
        raise store.MediaError("No valid copy of this image exists; nothing was changed.")
    if dry_run:
        return {"would": "replace", "bytes": store.path_of(original).stat().st_size if original_ok else 0}
    if store.is_animated(store.path_of(source)):
        m.opt_stage, m.opt_note = 2, "Animated image kept as received."
        db.session.commit()
        return {"skipped": True, "note": m.opt_note}
    m.original_name = original
    _basics(m, source)
    orig_size = m.original_size
    created = []
    try:
        created += _variants(m, source)
        cand = store.encode_variant(source, "monthly", "optimized", setting("image_format"))
        options = []
        if cand:
            created.append(cand["rel"])
            store.verify_variant(cand["rel"], source, max_side=store.PROFILES["monthly"][0])
            options.append(cand)
        if stage_a:
            try:
                verify_retrievable(m)
                options.append(_current_variant(m))
            except Exception:  # noqa: BLE001 - an unreadable stage-1 file is simply not a candidate
                pass
        best = min(options, key=lambda v: v["size"]) if options else None
        m = _locked(media_id)
        if m.opt_stage >= 2 or m.stored_name != current:
            _discard(*created)
            db.session.rollback()
            return {"skipped": True, "note": "Changed while processing."}
        if best is None or not meaningful(orig_size, best["size"]):
            if not original_ok:  # the received file is gone, so the existing preferred file is the last copy
                m.opt_stage = 2
                db.session.commit()
                _discard(*[r for r in created if not _is_referenced(r)])
                return {"note": "Kept the only remaining copy."}
            m.opt_stage, m.opt_note = 2, "No meaningful savings; the received file was kept."
            db.session.commit()
            _discard(*[r for r in created if not _is_referenced(r)])
            return {"note": m.opt_note}
        before = _current_variant(m)
        if best["rel"] != m.stored_name:
            _point_at(m, best)
        m.opt_stage, m.last_optimized_at, m.opt_note = 2, utcnow(), ""
        if original_ok and original != best["rel"]:
            _queue_deletion(m, original, "original_replaced")
        if stage_a and stage_a != best["rel"]:
            _queue_deletion(m, stage_a, "previous_optimized_replaced")
        db.session.commit()
        try:
            verify_retrievable(m)
        except Exception:
            _point_at(m, before)  # nothing has been deleted yet, so the earlier file is still valid
            m.opt_stage = 1 if stage_a else 0
            MediaPendingDeletion.query.filter_by(media_id=m.id, status="pending").update({"status": "cancelled"})
            db.session.commit()
            raise
        if cand and cand["rel"] != best["rel"]:
            _discard(cand["rel"])  # the losing candidate; never referenced (thumbnails and previews are kept)
        log.info("first-month: media %s replaced, %d -> %d bytes", media_id, orig_size, m.size)
        freed = process_deletions(media_id=media_id)
        return {"replaced": 1, **freed}
    except Exception:
        db.session.rollback()
        _discard(*[r for r in created if not _is_referenced(r)])
        raise


# ---------------- stage 3: one-year optimization ----------------
def run_yearly(media_id, dry_run=False):
    m = db.session.get(MessageMedia, media_id)
    if m is None or m.status != "stored" or not _owned(m) or not is_image(m):
        return {"skipped": True, "note": "Not an image that can be processed."}
    if m.protected:
        return {"skipped": True, "note": "Protected by an administrator."}
    if m.opt_stage >= 3:
        return {"skipped": True, "note": "One-year optimization already done."}
    if m.opt_stage < 2:
        return {"skipped": True, "note": "First-month replacement has not run yet."}
    if age_days(m) < setting("yearly_days"):
        return {"skipped": True, "note": "Not yet one year old."}
    current = m.stored_name
    if not store.exists(current):
        raise store.MediaError("The preferred file is missing; nothing was changed.")
    if dry_run:
        return {"would": "optimize", "bytes": m.size or 0}
    created = []
    try:
        cand = store.encode_variant(current, "yearly", "optimized", setting("image_format"))
        if cand:
            created.append(cand["rel"])
            store.verify_variant(cand["rel"], current, max_side=store.PROFILES["yearly"][0])
        m = _locked(media_id)
        if m.opt_stage != 2 or m.stored_name != current:
            _discard(*created)
            db.session.rollback()
            return {"skipped": True, "note": "Changed while processing."}
        if cand is None or not meaningful(m.size, cand["size"]):
            m.opt_stage, m.opt_note = 3, "No meaningful savings; kept the current version."
            db.session.commit()
            _discard(*created)
            return {"note": m.opt_note}
        before = _current_variant(m)
        reason = "original_replaced" if current == m.original_name else "previous_optimized_replaced"
        _point_at(m, cand)
        m.opt_stage, m.last_optimized_at, m.opt_note = 3, utcnow(), ""
        _queue_deletion(m, current, reason)
        db.session.commit()
        try:
            verify_retrievable(m)
        except Exception:
            _point_at(m, before)
            m.opt_stage = 2
            MediaPendingDeletion.query.filter_by(media_id=m.id, status="pending").update({"status": "cancelled"})
            db.session.commit()
            raise
        _variants(m, cand["rel"])
        db.session.commit()
        log.info("one-year: media %s replaced, %d -> %d bytes", media_id, before["size"], m.size)
        freed = process_deletions(media_id=media_id)
        return {"replaced": 1, **freed}
    except Exception:
        db.session.rollback()
        _discard(*[r for r in created if not _is_referenced(r)])
        raise


# ---------------- verified deletion ----------------
def _backoff(attempts):
    return timedelta(seconds=min(60 * 2 ** max(attempts - 1, 0), 3600))


def process_deletions(media_id=None, limit=100, force=False, dry_run=False):
    """Delete every due pending file, verify each is gone, and record the outcome. Failures stay visible and are retried
    with growing delays (or immediately with force=True). Returns counts and the bytes recovered."""
    out = {"deleted": 0, "failed": 0, "cancelled": 0, "waiting": 0, "freed": 0}
    q = MediaPendingDeletion.query.filter_by(status="pending")
    if media_id is not None:
        q = q.filter_by(media_id=media_id)
    now = utcnow()
    for row in q.order_by(MediaPendingDeletion.id).limit(limit).all():
        if not force and row.attempts and row.last_attempt_at and row.last_attempt_at + _backoff(row.attempts) > now:
            out["waiting"] += 1
            continue
        media = db.session.get(MessageMedia, row.media_id) if row.media_id else None
        if db.session.query(MessageMedia.id).filter(MessageMedia.stored_name == row.path).first():
            if not dry_run:
                row.status, row.last_error = "cancelled", "Still the preferred file; not deleted."
                db.session.commit()
            out["cancelled"] += 1
            continue
        if media is None or not store.exists(media.stored_name):  # never remove the last valid copy
            if not dry_run:
                row.attempts, row.last_attempt_at = row.attempts + 1, now
                row.last_error = "The replacement file is missing, so this file was kept."
                db.session.commit()
            out["failed"] += 1
            continue
        if dry_run:
            out["deleted"] += 1
            out["freed"] += row.bytes
            continue
        ok, err = store.delete_file(row.path)
        row.last_attempt_at = now
        if ok:
            log.info("deleted %s (%s)", row.path, row.reason)
            row.status, row.deleted_at, row.last_error = "done", now, ""
            if media.original_name == row.path:
                media.original_name, media.original_deleted_at = None, now
            out["deleted"] += 1
            out["freed"] += row.bytes
        else:
            row.attempts, row.last_error = row.attempts + 1, err
            log.warning("could not delete %s (attempt %d): %s", row.path, row.attempts, err)
            out["failed"] += 1
        db.session.commit()
    return out


# ---------------- analytics ----------------
def storage_stats():
    base = store.base_dir()

    def folder(sub=None):
        """Bytes in one sub-folder; with no argument, the received files kept in the folder root."""
        if not base.is_dir():
            return 0
        files = (base / sub).rglob("*") if sub else base.iterdir()
        return sum(e.stat().st_size for e in files if e.is_file() and not e.name.endswith(".part"))

    S = MessageMedia
    kind = literal_column("split_part(message_media.mime, '/', 1)")
    by_kind = dict(db.session.query(kind, func.coalesce(func.sum(S.size), 0)).filter(S.status == "stored").group_by(kind).all())
    docs = sum(v for k, v in by_kind.items() if k not in ("image", "video", "audio"))
    q = lambda *f: db.session.query(func.count(S.id)).filter(*f).scalar() or 0
    saved = db.session.query(func.coalesce(func.sum(S.original_size - S.size), 0)).filter(
        S.opt_stage >= 1, S.stored_name != S.original_name, S.original_size > S.size).scalar()
    retained_originals = db.session.query(func.coalesce(func.sum(S.original_size), 0)).filter(
        S.original_name.isnot(None), S.stored_name != S.original_name).scalar()
    pending = MediaPendingDeletion
    now = utcnow()
    return {
        "originals_bytes": folder(), "total_bytes": folder() + folder("optimized") + folder("thumbnails") + folder("previews"),
        "optimized_bytes": folder("optimized"), "thumbnail_bytes": folder("thumbnails"), "preview_bytes": folder("previews"),
        "avatars_bytes": folder("avatars"),
        "temp_bytes": sum(p.stat().st_size for p in base.rglob("*.part")) if base.is_dir() else 0,
        "image_bytes": int(by_kind.get("image", 0)), "video_bytes": int(by_kind.get("video", 0)),
        "audio_bytes": int(by_kind.get("audio", 0)), "document_bytes": int(docs),
        "saved_bytes": int(saved or 0), "retained_originals_bytes": int(retained_originals or 0),
        "optimized_files": q(S.opt_stage >= 1, S.stored_name != S.original_name),
        "awaiting": db.session.query(func.count(MediaJob.id)).filter(MediaJob.status.in_(("queued", "running"))).scalar(),
        "failed_jobs": db.session.query(func.count(MediaJob.id)).filter(MediaJob.status == "failed").scalar(),
        "eligible_monthly": monthly_candidates(now).count(), "eligible_yearly": yearly_candidates(now).count(),
        "pending_deletions": db.session.query(func.count(pending.id)).filter(pending.status == "pending").scalar(),
        "deleted_originals": q(S.original_deleted_at.isnot(None)),
        "failed_deletions": db.session.query(func.count(pending.id)).filter(pending.status == "pending", pending.attempts > 0).scalar(),
        "protected": q(S.protected.is_(True)),
    }
