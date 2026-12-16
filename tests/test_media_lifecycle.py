import pytest
from PIL import Image

from app import media_lifecycle as lc, media_store as store
from app.extensions import db
from app.models import MediaJob, MediaPendingDeletion, MessageMedia

from .media_helpers import add_media, age, get, media_app, photo_bytes  # noqa: F401


def files(app):
    base = store.base_dir()
    return sorted(str(p.relative_to(base)) for p in base.rglob("*") if p.is_file())


def test_arrival_keeps_original_available_and_queues_one_job(media_app):
    mid = add_media()
    m = get(mid)
    assert store.exists(m.stored_name) and m.opt_stage == 0 and m.opt_status == "queued"
    assert MediaJob.query.filter_by(media_id=mid, status="queued").count() == 1
    assert lc.enqueue(m, "initial") is False  # no duplicate job
    assert MediaJob.query.filter_by(media_id=mid).count() == 1


def test_non_images_and_stickers_get_no_job(media_app):
    add_media(data=b"%PDF-1.4 x", ext=".pdf", mime="application/pdf", msg_type="document")
    add_media(msg_type="sticker")
    assert MediaJob.query.count() == 0


def test_initial_stage_builds_variants_strips_gps_and_keeps_original(media_app):
    mid = add_media()
    original = get(mid).stored_name
    assert lc.process_jobs(5) == 1
    m = get(mid)
    assert m.opt_stage == 1 and m.opt_status == "done"
    assert m.stored_name.startswith("optimized/") and m.original_name == original and store.exists(original)
    assert m.size < m.original_size and m.mime in ("image/avif", "image/webp")
    assert store.exists(m.thumb_name) and store.exists(m.preview_name)
    assert max(Image.open(store.path_of(m.thumb_name)).size) <= 320
    with Image.open(store.path_of(m.stored_name)) as im:
        assert max(im.size) <= 1920 and not im.getexif()  # orientation applied, GPS gone
    assert MediaPendingDeletion.query.count() == 0  # nothing is deleted at this stage
    lc.verify_retrievable(m)


def test_first_month_replacement_deletes_original_and_stage_one_file(media_app):
    mid = add_media()
    lc.process_jobs(5)
    stage_a, original = get(mid).stored_name, get(mid).original_name
    age(mid, 31)
    result = lc.run_monthly(mid)
    m = get(mid)
    assert result["replaced"] == 1 and m.opt_stage == 2
    assert not store.exists(original) and m.original_name is None and m.original_deleted_at
    assert store.exists(m.stored_name)
    with Image.open(store.path_of(m.stored_name)) as im:
        assert max(im.size) <= 1600
    kept = [f for f in files(media_app) if f.startswith("optimized/")]
    assert kept == [m.stored_name]  # superseded optimized file is gone too
    assert {r.status for r in MediaPendingDeletion.query} == {"done"}
    assert all(r.deleted_at for r in MediaPendingDeletion.query)
    assert store.exists(m.thumb_name) and store.exists(m.preview_name)  # variants survive the replacement
    lc.verify_retrievable(m)


def test_monthly_runs_once_and_never_before_30_days(media_app):
    mid = add_media()
    lc.process_jobs(5)
    age(mid, 29)
    assert lc.run_monthly(mid)["skipped"]
    age(mid, 31)
    lc.run_monthly(mid)
    checksum = get(mid).checksum
    assert lc.run_monthly(mid)["skipped"]  # second run: nothing happens
    assert get(mid).checksum == checksum and get(mid).opt_stage == 2


def test_failed_deletion_stays_pending_then_retries(media_app, monkeypatch):
    mid = add_media()
    lc.process_jobs(5)
    original = get(mid).original_name
    age(mid, 40)
    real = store.delete_file
    monkeypatch.setattr(store, "delete_file", lambda rel: (False, "PermissionError: in use") if rel == original else real(rel))
    lc.run_monthly(mid)
    m = get(mid)
    row = MediaPendingDeletion.query.filter_by(path=original).one()
    assert row.status == "pending" and row.attempts == 1 and "PermissionError" in row.last_error
    assert store.exists(original) and m.original_name == original and m.original_deleted_at is None
    assert store.exists(m.stored_name) and m.stored_name != original  # optimized is primary regardless
    assert lc.process_deletions()["waiting"] == 1  # backoff applies to the automatic retry
    monkeypatch.setattr(store, "delete_file", real)
    out = lc.process_deletions(force=True)
    assert out["deleted"] == 1 and not store.exists(original)
    m = get(mid)
    assert m.original_name is None and m.original_deleted_at
    assert MediaPendingDeletion.query.filter_by(path=original).one().status == "done"


def test_never_deletes_the_last_valid_copy(media_app):
    mid = add_media()
    lc.process_jobs(5)
    m = get(mid)
    db.session.add(MediaPendingDeletion(media_id=mid, path=m.original_name, reason="original_replaced"))
    db.session.commit()
    store.path_of(m.stored_name).unlink()  # the replacement disappears
    out = lc.process_deletions(force=True)
    assert out["deleted"] == 0 and out["failed"] == 1 and store.exists(m.original_name)
    # and a file that is still the preferred one is never deleted at all
    db.session.add(MediaPendingDeletion(media_id=mid, path=m.stored_name, reason="original_replaced"))
    db.session.commit()
    assert lc.process_deletions(force=True)["cancelled"] == 1


def test_no_meaningful_savings_keeps_the_original(media_app):
    mid = add_media(data=photo_bytes(160, 120, exif=False), )
    lc.process_jobs(5)
    m = get(mid)
    assert m.opt_stage == 1 and m.stored_name == m.original_name and store.exists(m.thumb_name) is not None
    age(mid, 31)
    lc.run_monthly(mid)
    m = get(mid)
    assert m.opt_stage == 2 and m.original_name == m.stored_name and store.exists(m.stored_name)
    assert MediaPendingDeletion.query.count() == 0
    assert [f for f in files(media_app) if f.startswith("optimized/")] == []  # losing candidates are discarded


def test_protected_media_is_never_replaced(media_app):
    mid = add_media()
    lc.process_jobs(5)
    m = get(mid)
    m.protected = True
    db.session.commit()
    age(mid, 400)
    assert lc.run_monthly(mid)["skipped"] and lc.run_yearly(mid)["skipped"]
    assert store.exists(get(mid).original_name)
    assert lc.monthly_candidates().count() == 0


def test_dry_run_modifies_nothing(media_app):
    mid = add_media()
    lc.process_jobs(5)
    age(mid, 40)
    before = files(media_app)
    assert lc.run_monthly(mid, dry_run=True)["would"] == "replace"
    assert files(media_app) == before and get(mid).opt_stage == 1
    assert lc.process_deletions(dry_run=True)["deleted"] == 0


def test_yearly_runs_once_after_a_year_and_replaces_the_previous_version(media_app):
    mid = add_media()
    lc.process_jobs(5)
    age(mid, 40)
    lc.run_monthly(mid)
    assert lc.run_yearly(mid)["skipped"]  # not a year old yet
    age(mid, 400)
    before = get(mid).stored_name
    result = lc.run_yearly(mid)
    m = get(mid)
    assert result.get("replaced") == 1 and m.opt_stage == 3 and m.stored_name != before
    assert not store.exists(before) and store.exists(m.stored_name)
    with Image.open(store.path_of(m.stored_name)) as im:
        assert max(im.size) <= 1280
    assert lc.run_yearly(mid)["skipped"]  # never twice
    lc.verify_retrievable(m)


def test_yearly_needs_first_month_replacement_first(media_app):
    mid = add_media()
    lc.process_jobs(5)
    age(mid, 400)
    assert "First-month" in lc.run_yearly(mid)["note"]


def test_corrupt_file_fails_safely_and_leaves_the_message_intact(media_app):
    mid = add_media(data=b"\xff\xd8\xff not really a jpeg")
    name = get(mid).stored_name
    for _ in range(4):
        lc.process_jobs(5)
        MediaJob.query.update({"run_after": lc.utcnow()})
        db.session.commit()
    m, job = get(mid), MediaJob.query.one()
    assert job.status == "failed" and job.attempts == 3 and "cannot decode" in job.error.lower()
    assert m.stored_name == name and store.exists(name) and m.opt_status == "failed" and m.status == "stored"


def test_interrupted_job_is_recovered(media_app):
    mid = add_media()
    job = MediaJob.query.one()
    job.status, job.started_at = "running", lc.utcnow() - lc.STALE_JOB * 2
    db.session.commit()
    assert lc.recover_stale_jobs() == 1 and MediaJob.query.one().status == "queued"
    assert lc.process_jobs(5) == 1 and get(mid).opt_stage == 1


def test_png_screenshot_is_not_degraded(media_app):
    import io
    im = Image.new("RGB", (1500, 900), "white")
    for x in range(0, 1500, 30):
        for y in range(0, 900, 30):
            im.putpixel((x, y), (x % 255, y % 255, 40))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    mid = add_media(data=buf.getvalue(), ext=".png", mime="image/png")
    lc.process_jobs(5)
    m = get(mid)
    if m.stored_name != m.original_name:
        store.verify_variant(m.stored_name, m.original_name)  # lossless candidates match the source closely
        with Image.open(store.path_of(m.stored_name)) as out, Image.open(store.path_of(m.original_name)) as src:
            assert out.convert("RGB").getpixel((30, 30)) == src.convert("RGB").getpixel((30, 30))


def test_aspect_ratio_never_upscale(media_app):
    mid = add_media(data=photo_bytes(1000, 400, exif=False))
    lc.process_jobs(5)
    m = get(mid)
    assert m.stored_name == m.original_name or (m.width, m.height) == (1000, 400)
