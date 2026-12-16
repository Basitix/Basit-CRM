"""Maintenance cycles for WhatsApp media: persistent runs the developer can start any time (or let the schedule start),
with dry-run, progress, per-step error reporting and restart recovery. All real work is done by media_lifecycle, so manual
and scheduled runs follow exactly the same validation and safety rules.

Only one run may be queued or running at a time (unique index). Every step is idempotent, so a run interrupted by a
restart or power loss is simply started again from its first step."""
import logging
import threading
import time
from datetime import timedelta, timezone

from sqlalchemy import func
from sqlalchemy.exc import IntegrityError

from . import media_lifecycle as lc, media_store as store, services
from .errors import ApiError
from .extensions import db
from .integrations import evolution
from .models import ClientContact, Conversation, MaintenanceRun, MediaJob, MediaPendingDeletion, MessageMedia, utcnow

STEPS = {
    "monthly": ["backfill", "deletions", "optimize", "monthly", "retry_jobs", "clean_pfps", "clean_temp", "integrity", "report"],
    "yearly": ["deletions", "yearly", "clean_pfps", "clean_temp", "integrity", "report"],
    "full": ["backfill", "deletions", "optimize", "monthly", "yearly", "retry_jobs", "clean_pfps", "clean_temp", "integrity", "report"],
    "optimize": ["backfill", "optimize", "report"],
    "retry_deletions": ["deletions", "report"],
    "clean_pfps": ["clean_pfps", "report"],
    "clean_temp": ["clean_pfps", "clean_temp", "report"],
    "integrity": ["integrity", "report"],
}
COUNTERS = ("checked", "processed", "replaced", "deleted", "skipped", "failed", "postponed", "saved_bytes")
STALE_RUN = timedelta(minutes=3)
TEMP_MAX_AGE, ORPHAN_MIN_AGE = timedelta(hours=1), timedelta(hours=24)
SCHEDULE = (("monthly", 30, "media_last_monthly_at"), ("yearly", 365, "media_last_yearly_at"))
stop_event = threading.Event()
log = logging.getLogger("mm.maintenance")


class Interrupted(Exception):
    pass


# ---------------- requesting and recovering runs ----------------
def request(kind, dry_run=False, actor_code=None, trigger="manual"):
    if kind not in STEPS:
        raise ApiError(400, "invalid_kind", "Unknown maintenance type.")
    run = MaintenanceRun(kind=kind, dry_run=bool(dry_run), trigger=trigger, requested_by=actor_code,
                         counters={k: 0 for k in COUNTERS})
    try:
        with db.session.begin_nested():
            db.session.add(run)
            db.session.flush()
    except IntegrityError:
        active = MaintenanceRun.query.filter(MaintenanceRun.status.in_(("queued", "running"))).first()
        raise ApiError(409, "maintenance_running", "A maintenance cycle is already " +
                       (f"{active.status} (#{active.id}, {active.kind})." if active else "in progress.")) from None
    log.info("maintenance #%s queued: %s%s (trigger %s)", run.id, kind, ", dry run" if run.dry_run else "", trigger)
    db.session.commit()
    return run


def recover_runs(force=False):
    """A run left 'running' by a restart goes back to the queue and starts over (its steps are idempotent)."""
    cutoff = utcnow() - (timedelta(0) if force else STALE_RUN)
    n = 0
    for run in MaintenanceRun.query.filter(MaintenanceRun.status == "running").all():
        if force or (run.heartbeat_at or run.started_at or run.created_at) <= cutoff:
            run.status = "queued"
            run.report = {**(run.report or {}), "restarts": (run.report or {}).get("restarts", 0) + 1}
            n += 1
    if n:
        log.warning("%s interrupted maintenance run(s) queued again", n)
        db.session.commit()
    return n


def process_next():
    """Run the oldest queued cycle to completion. Called by the maintenance thread; returns 1 if a run was executed."""
    recover_runs()
    run = (MaintenanceRun.query.filter_by(status="queued").order_by(MaintenanceRun.id)
           .with_for_update(skip_locked=True).first())
    if run is None:
        db.session.rollback()
        return 0
    run.status, run.started_at, run.heartbeat_at = "running", utcnow(), utcnow()
    run.counters = {k: 0 for k in COUNTERS}
    db.session.commit()
    log.info("starting maintenance #%s (%s%s)", run.id, run.kind, ", dry run" if run.dry_run else "")
    execute(run.id)
    return 1


# ---------------- executing ----------------
class Ctx:
    def __init__(self, run_id):
        run = db.session.get(MaintenanceRun, run_id)
        self.id, self.dry, self.kind = run.id, run.dry_run, run.kind
        self.c = {k: 0 for k in COUNTERS}
        self.errors, self.notes, self.data = [], [], {}
        self._beat = 0.0

    def bump(self, key, n=1):
        self.c[key] = self.c.get(key, 0) + n

    def error(self, where, text):
        self.bump("failed")
        if len(self.errors) < 50:
            self.errors.append({"where": where, "error": str(text)[:300]})

    def beat(self, force=False):
        """Persist progress and prove the run is alive. Also the place where a stop request is honoured."""
        if stop_event.is_set():
            raise Interrupted()
        if force or time.monotonic() - self._beat > 1.0:
            run = db.session.get(MaintenanceRun, self.id)
            run.counters, run.heartbeat_at = dict(self.c), utcnow()
            db.session.commit()
            self._beat = time.monotonic()


def execute(run_id):
    ctx = Ctx(run_id)
    try:
        for step in STEPS[ctx.kind]:
            run = db.session.get(MaintenanceRun, run_id)
            run.step = step
            db.session.commit()
            log.info("maintenance #%s: %s", run_id, step)
            try:
                STEP_FUNCS[step](ctx)
            except Interrupted:
                raise
            except Exception as exc:  # noqa: BLE001 - one failing step must not stop the safe ones after it
                db.session.rollback()
                log.exception("maintenance #%s: step %s failed", run_id, step)
                ctx.error(step, f"{exc.__class__.__name__}: {exc}".replace(str(store.base_dir()), "<media>"))
            ctx.beat(force=True)
        status, error = "done", ""
    except Interrupted:
        db.session.rollback()
        run = db.session.get(MaintenanceRun, run_id)
        run.status, run.counters = "queued", dict(ctx.c)  # resumes (from the start) when the application is back
        log.info("maintenance #%s paused by shutdown; it will restart", run_id)
        db.session.commit()
        return
    except Exception as exc:  # noqa: BLE001
        db.session.rollback()
        status, error = "failed", f"{exc.__class__.__name__}: {exc}"[:400]
    run = db.session.get(MaintenanceRun, run_id)
    run.status, run.error, run.finished_at, run.step = status, error, utcnow(), ""
    run.counters = dict(ctx.c)
    run.report = {**(run.report or {}), **ctx.data, "errors": ctx.errors, "notes": ctx.notes}
    totals = ", ".join(f"{k}={v}" for k, v in ctx.c.items() if v)
    log.info("maintenance #%s %s%s", run_id, status, f" ({totals})" if totals else "")
    if error:
        log.error("maintenance #%s failed: %s", run_id, error)
    if status == "done" and not ctx.dry:
        stamp = services.iso(utcnow())
        if ctx.kind in ("monthly", "full"):
            services.set_setting("media_last_monthly_at", stamp)
        if ctx.kind in ("yearly", "full"):
            services.set_setting("media_last_yearly_at", stamp)
    db.session.commit()


# ---------------- steps ----------------
def _ids(query):
    return [i for (i,) in query.with_entities(MessageMedia.id).order_by(MessageMedia.received_at, MessageMedia.id).all()]


def step_backfill(ctx):
    """Queue first-stage processing for images stored before this feature existed."""
    for media_id in _ids(lc.backfill_candidates()):
        ctx.bump("checked")
        if not ctx.dry:
            m = db.session.get(MessageMedia, media_id)
            m.opt_status = "queued"
            lc.enqueue(m, "initial")
            db.session.commit()
        ctx.bump("processed")
        ctx.beat()


def step_deletions(ctx):
    out = lc.process_deletions(force=True, dry_run=ctx.dry)
    ctx.bump("checked", sum(out[k] for k in ("deleted", "failed", "cancelled", "waiting")))
    ctx.bump("deleted", out["deleted"])
    ctx.bump("failed", out["failed"])
    ctx.bump("saved_bytes", out["freed"])
    still = MediaPendingDeletion.query.filter(MediaPendingDeletion.status == "pending", MediaPendingDeletion.attempts > 0).limit(20).all()
    ctx.data["failed_deletions"] = [{"path": r.path, "attempts": r.attempts, "error": r.last_error} for r in still]


def step_optimize(ctx):
    """Work through queued first-stage jobs (receiving and serving messages is not affected: this is its own thread)."""
    if ctx.dry:
        n = MediaJob.query.filter_by(status="queued").count()
        ctx.bump("checked", n)
        ctx.bump("processed", n)
        return
    while True:
        pressure = lc.under_pressure()
        if pressure[0]:
            ctx.bump("postponed", MediaJob.query.filter_by(status="queued").count())
            log.info("optimization paused: %s", pressure[1])
            ctx.notes.append(f"Optimization queue paused: {pressure[1]}. Run it again when the machine is quieter.")
            return
        job_id = lc._claim()
        if job_id is None:
            return
        ctx.bump("checked")
        lc._run_job(job_id)
        job = db.session.get(MediaJob, job_id)
        ctx.bump("failed" if job.status == "failed" or job.status == "queued" else ("skipped" if job.status == "skipped" else "processed"))
        ctx.beat()


def _stage(ctx, query, runner, label):
    for media_id in _ids(query):
        ctx.bump("checked")
        try:
            result = runner(media_id, dry_run=ctx.dry)
        except Exception as exc:  # noqa: BLE001
            db.session.rollback()
            text = f"{exc.__class__.__name__}: {exc}".replace(str(store.base_dir()), "<media>")
            ctx.error(f"{label} media #{media_id}", text)
            m = db.session.get(MessageMedia, media_id)
            if m is not None:
                m.opt_note = text[:200]
                db.session.commit()
        else:
            if result.get("skipped"):
                ctx.bump("skipped")
            else:
                ctx.bump("processed")
                ctx.bump("replaced", int(result.get("replaced", 1 if ctx.dry else 0)))
                ctx.bump("deleted", result.get("deleted", 0))
                if ctx.dry:  # the real saving is unknown until an image is encoded; report only the bytes in scope
                    ctx.data["bytes_in_scope"] = ctx.data.get("bytes_in_scope", 0) + result.get("bytes", 0)
                else:
                    ctx.bump("saved_bytes", result.get("freed", 0))
        ctx.beat()


def step_monthly(ctx):
    _stage(ctx, lc.monthly_candidates(), lc.run_monthly, "first-month")


def step_yearly(ctx):
    pressure = lc.under_pressure()
    if pressure[0] and not ctx.dry:  # deep compression is nonessential: never at the CRM's expense
        n = lc.yearly_candidates().count()
        ctx.bump("postponed", n)
        log.info("one-year optimization postponed (%d images): %s", n, pressure[1])
        ctx.notes.append(f"One-year optimization postponed ({n} images): {pressure[1]}. Run it again when the machine is quieter.")
        return
    _stage(ctx, lc.yearly_candidates(), lc.run_yearly, "one-year")


def step_retry_jobs(ctx):
    for job in MediaJob.query.filter_by(status="failed").all():
        ctx.bump("checked")
        if MediaJob.query.filter(MediaJob.media_id == job.media_id, MediaJob.kind == job.kind,
                                 MediaJob.status.in_(("queued", "running"))).first():
            continue
        if not ctx.dry:
            job.status, job.attempts, job.run_after, job.error = "queued", 0, utcnow(), ""
            media = db.session.get(MessageMedia, job.media_id)
            if media is not None:
                media.opt_status = "queued"
            db.session.commit()
        ctx.bump("processed")


def _referenced():
    S = MessageMedia
    names = set()
    for col in (S.stored_name, S.original_name, S.thumb_name, S.preview_name):
        names.update(n for (n,) in db.session.query(col).filter(col.isnot(None)).all())
    names.update(
        n for (n,) in db.session.query(ClientContact.avatar_stored_name)
        .filter(ClientContact.avatar_stored_name.isnot(None), ClientContact.avatar_stored_name != "").all()
    )
    names.update(p for (p,) in db.session.query(MediaPendingDeletion.path).filter(MediaPendingDeletion.status == "pending").all())
    return names


def step_clean_pfps(ctx):
    """Remove client PFPs for deleted chats or conversations inactive past the seasonal retention window."""
    cutoff = utcnow() - timedelta(days=lc.setting("pfp_retention_days"))
    contacts = (
        ClientContact.query.filter(
            (ClientContact.avatar_stored_name != "")
            | (ClientContact.avatar_source_url != "")
            | ClientContact.avatar_updated_at.isnot(None)
        )
        .order_by(ClientContact.id.asc())
        .all()
    )
    if not contacts:
        return

    conv_stats = {
        cid: latest_at
        for cid, latest_at in (
            db.session.query(
                Conversation.contact_id,
                func.max(func.coalesce(Conversation.last_message_at, Conversation.created_at)),
            )
            .filter(Conversation.contact_id.in_([c.id for c in contacts]))
            .group_by(Conversation.contact_id)
            .all()
        )
    }

    for contact in contacts:
        ctx.bump("checked")
        has_conv = contact.id in conv_stats
        latest_chat_at = conv_stats.get(contact.id)
        if latest_chat_at is not None and latest_chat_at.tzinfo is None:
            latest_chat_at = latest_chat_at.replace(tzinfo=timezone.utc)
        avatar_ts = contact.avatar_updated_at or contact.avatar_checked_at or contact.created_at
        if avatar_ts is not None and avatar_ts.tzinfo is None:
            avatar_ts = avatar_ts.replace(tzinfo=timezone.utc)
        is_seasonally_expired = (
            has_conv
            and latest_chat_at is not None
            and latest_chat_at < cutoff
            and (avatar_ts is None or avatar_ts < cutoff)
        )
        if has_conv and not is_seasonally_expired:
            continue
        res = evolution.delete_contact_avatar(contact, dry_run=ctx.dry)
        if res["deleted"]:
            ctx.bump("deleted", res["deleted"])
            ctx.bump("saved_bytes", res["freed"])
        if not ctx.dry:
            db.session.commit()
        ctx.beat()


def step_clean_temp(ctx):
    """Abandoned `.part` files, and by-products of interrupted jobs in our own sub-folders that no database row refers to.
    The folder of received files is never cleaned automatically (only reported by the integrity check), and nothing is
    removed on the strength of its name alone: it must be unreferenced AND old enough that no job could still own it."""
    base, now = store.base_dir(), time.time()
    refs = _referenced()
    for path in list(base.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(base).as_posix()
        age = now - path.stat().st_mtime
        temp = path.name.endswith(".part") and age > TEMP_MAX_AGE.total_seconds()
        derived = "/" in rel and rel.split("/")[0] in store.SUBDIRS and rel not in refs and age > ORPHAN_MIN_AGE.total_seconds()
        if not (temp or derived):
            continue
        ctx.bump("checked")
        if ctx.dry:
            ctx.bump("deleted")
            ctx.bump("saved_bytes", path.stat().st_size)
            continue
        size = path.stat().st_size
        ok, err = store.delete_file(rel)
        if ok:
            ctx.bump("deleted")
            ctx.bump("saved_bytes", size)
        else:
            ctx.error("clean temporary files", f"{rel}: {err}")
        ctx.beat()


def _check_media(ctx, m, problems):
    ctx.bump("checked")
    issue = None
    if not m.stored_name or not store.exists(m.stored_name):
        issue = "preferred file missing"
    else:
        path = store.path_of(m.stored_name)
        expected = m.checksum or (m.sha256 if m.stored_name == m.original_name else "")
        if m.size is not None and path.stat().st_size != m.size:
            issue = "size differs from the record"
        elif expected and store.sha256_file(path) != expected:
            issue = "content differs from its checksum"
    for field, label in (("original_name", "original"), ("thumb_name", "thumbnail"), ("preview_name", "preview")):
        name = getattr(m, field)
        if not issue and name and not store.exists(name):
            issue = f"{label} file missing"
    if issue:
        ctx.bump("failed")
        if len(problems) < 100:
            problems.append({"media_id": m.id, "problem": issue})
    ctx.beat()


def step_integrity(ctx):
    """Read-only. Missing or altered files, orphans in the received-files folder, duplicate content."""
    problems, S = [], MessageMedia
    refs = _referenced()
    last_id = 0
    while True:  # keyset paging: ctx.beat() commits, which would close a streaming cursor
        batch = S.query.filter(S.status == "stored", S.id > last_id).order_by(S.id).limit(200).all()
        if not batch:
            break
        last_id = batch[-1].id
        for m in batch:
            _check_media(ctx, m, problems)
    base = store.base_dir()
    orphans = [p.name for p in base.iterdir() if p.is_file() and p.name not in refs and not p.name.endswith(".part")]
    dupes = (db.session.query(S.checksum, db.func.count(S.id), db.func.max(S.size))
             .filter(S.status == "stored", S.checksum != "").group_by(S.checksum).having(db.func.count(S.id) > 1).all())
    ctx.data["integrity"] = {"problems": problems, "orphans_in_received_folder": orphans[:50], "orphan_count": len(orphans),
                             "duplicate_groups": len(dupes), "duplicate_bytes": int(sum((n - 1) * (size or 0) for _, n, size in dupes))}


def step_report(ctx):
    now = utcnow()
    overdue_m = lc._images().filter(MessageMedia.opt_stage.in_((0, 1)), MessageMedia.protected.is_(False),
                                    MessageMedia.received_at <= now - timedelta(days=lc.setting("monthly_days"))).count()
    overdue_y = lc._images().filter(MessageMedia.opt_stage < 3, MessageMedia.protected.is_(False),
                                    MessageMedia.received_at <= now - timedelta(days=lc.setting("yearly_days"))).count()
    ctx.data["storage"] = lc.storage_stats()
    ctx.data["retention"] = {"images_still_due_first_month": overdue_m, "images_still_due_one_year": overdue_y}
    ctx.beat(force=True)


STEP_FUNCS = {"backfill": step_backfill, "deletions": step_deletions, "optimize": step_optimize, "monthly": step_monthly,
              "yearly": step_yearly, "retry_jobs": step_retry_jobs, "clean_pfps": step_clean_pfps,
              "clean_temp": step_clean_temp, "integrity": step_integrity, "report": step_report}


# ---------------- schedule ----------------
_last_check = None


def schedule_due(now=None):
    """Start the automatic monthly / yearly run when due. The first time this is seen, the clock starts; nothing runs
    immediately, so enabling the feature never deletes anything by surprise (the developer can run a cycle manually)."""
    global _last_check
    if _last_check is not None and time.monotonic() - _last_check < 600:
        return 0
    _last_check = time.monotonic()
    from datetime import datetime
    now = now or utcnow()
    started = 0
    for kind, days, key in SCHEDULE:
        last = services.get_setting(key)
        if not last:
            services.set_setting(key, services.iso(now))
            db.session.commit()
            continue
        if now - datetime.fromisoformat(last) >= timedelta(days=days):
            try:
                request(kind, False, None, "schedule")
                started += 1
            except ApiError:
                pass  # a cycle is already active; try again on the next check
    return started
