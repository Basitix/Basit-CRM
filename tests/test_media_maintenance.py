import os
import time
from datetime import timedelta

import pytest

from app import media_lifecycle as lc, media_maintenance as mm, media_store as store, services
from app.errors import ApiError
from app.extensions import db
from app.models import Conversation, MaintenanceRun, MediaPendingDeletion, MessageMedia, Message, utcnow

from .media_helpers import add_media, age, get, login, make_user, media_app, photo_bytes  # noqa: F401


@pytest.fixture(autouse=True)
def _reset():
    mm.stop_event.clear()
    mm._last_check = None


def run(kind, dry=False):
    r = mm.request(kind, dry)
    assert mm.process_next() == 1
    db.session.expire_all()
    return db.session.get(MaintenanceRun, r.id)


def snapshot(app):
    base = store.base_dir()
    files = sorted(str(p.relative_to(base)) for p in base.rglob("*") if p.is_file())
    rows = [(m.id, m.stored_name, m.opt_stage, m.original_name) for m in MessageMedia.query.order_by(MessageMedia.id)]
    return files, rows


def test_full_manual_run_handles_new_legacy_and_overdue_images(media_app):
    young = add_media(days_old=5)  # arrives, job queued
    legacy = add_media(days_old=40, arrive=False)  # stored before the feature existed: no job, no original recorded
    stage_one = add_media(days_old=1)
    lc.process_jobs(5)  # young + stage_one get their first stage (legacy has no job)
    age(stage_one, 45)
    run_ = run("full")
    assert run_.status == "done" and not run_.report["errors"], run_.report
    assert get(legacy).opt_stage == 2 and get(stage_one).opt_stage == 2 and get(young).opt_stage == 1
    for mid in (legacy, stage_one):
        m = get(mid)
        assert m.original_name is None and m.original_deleted_at and store.exists(m.stored_name)
        lc.verify_retrievable(m)
    assert run_.counters["replaced"] == 2 and run_.counters["saved_bytes"] > 0 and run_.counters["failed"] == 0
    assert run_.report["storage"]["saved_bytes"] > 0 and run_.report["retention"]["images_still_due_first_month"] == 0
    assert services.get_setting("media_last_monthly_at") and services.get_setting("media_last_yearly_at")
    assert MediaPendingDeletion.query.filter_by(status="pending").count() == 0


def test_dry_run_reports_without_touching_anything(media_app):
    add_media(days_old=40, arrive=False)
    mid2 = add_media(days_old=2)
    lc.process_jobs(5)
    age(mid2, 50)
    before = snapshot(media_app)
    run_ = run("full", dry=True)
    assert run_.status == "done" and run_.dry_run and run_.counters["replaced"] == 2
    assert snapshot(media_app) == before
    assert services.get_setting("media_last_monthly_at") is None


def test_only_one_cycle_at_a_time_and_reruns_do_no_new_work(media_app):
    mid = add_media(days_old=40, arrive=False)
    mm.request("monthly")
    with pytest.raises(ApiError) as e:
        mm.request("yearly")
    assert e.value.status == 409
    mm.process_next()
    checksum = get(mid).checksum
    again = run("monthly")
    assert again.counters["replaced"] == 0 and get(mid).checksum == checksum and get(mid).opt_stage == 2


def test_interrupted_run_restarts_and_finishes(media_app):
    mid = add_media(days_old=40, arrive=False)
    r = mm.request("monthly")
    r = db.session.get(MaintenanceRun, r.id)
    r.status, r.started_at, r.heartbeat_at = "running", utcnow() - timedelta(minutes=10), utcnow() - timedelta(minutes=10)
    db.session.commit()
    with pytest.raises(ApiError):
        mm.request("yearly")  # a "running" cycle blocks a second one
    assert mm.recover_runs() == 1
    assert mm.process_next() == 1
    db.session.expire_all()
    done = db.session.get(MaintenanceRun, r.id)
    assert done.status == "done" and done.report["restarts"] == 1 and get(mid).opt_stage == 2


def test_stop_request_leaves_the_run_resumable(media_app):
    add_media(days_old=40, arrive=False)
    r = mm.request("monthly")
    mm.stop_event.set()
    mm.process_next()
    db.session.expire_all()
    assert db.session.get(MaintenanceRun, r.id).status == "queued"
    mm.stop_event.clear()
    assert mm.process_next() == 1 and db.session.get(MaintenanceRun, r.id).status == "done"


def test_clean_temp_removes_only_unreferenced_old_by_products(media_app):
    mid = add_media(days_old=1)
    lc.process_jobs(5)
    m = get(mid)
    base, old = store.base_dir(), time.time() - 48 * 3600
    stale_part = base / "optimized" / "dead.webp.part"
    orphan_old = base / "previews" / ("o" * 32 + ".webp")
    orphan_new = base / "previews" / ("n" * 32 + ".webp")
    root_orphan = base / ("r" * 32 + ".jpg")
    for p in (stale_part, orphan_old, orphan_new, root_orphan):
        p.write_bytes(b"x" * 100)
    for p in (stale_part, orphan_old, root_orphan):
        os.utime(p, (old, old))
    r = run("clean_temp")
    assert r.status == "done"
    assert not stale_part.exists() and not orphan_old.exists()
    assert orphan_new.exists() and root_orphan.exists()  # too new / never auto-deleted from the received folder
    assert store.exists(m.stored_name) and store.exists(m.thumb_name) and store.exists(m.original_name)


def test_integrity_check_reports_but_never_repairs_or_deletes(media_app):
    ok = add_media(days_old=1)
    bad = add_media(days_old=1)
    store.path_of(get(bad).stored_name).unlink()
    orphan = store.base_dir() / ("z" * 32 + ".jpg")
    orphan.write_bytes(b"x")
    r = run("integrity")
    rep = r.report["integrity"]
    assert any(p["media_id"] == bad and "missing" in p["problem"] for p in rep["problems"])
    assert not any(p["media_id"] == ok for p in rep["problems"])
    assert rep["orphan_count"] == 1 and orphan.exists() and r.counters["failed"] == 1


def test_retry_pending_deletions_run(media_app, monkeypatch):
    mid = add_media(days_old=1)
    lc.process_jobs(5)
    age(mid, 40)
    original = get(mid).original_name
    real = store.delete_file
    monkeypatch.setattr(store, "delete_file", lambda rel: (False, "PermissionError: locked") if rel == original else real(rel))
    lc.run_monthly(mid)
    assert MediaPendingDeletion.query.filter_by(status="pending").count() == 1
    r = run("retry_deletions")
    assert r.counters["failed"] == 1 and r.report["failed_deletions"][0]["error"].startswith("PermissionError")
    monkeypatch.setattr(store, "delete_file", real)
    r = run("retry_deletions")
    assert r.counters["deleted"] == 1 and not store.exists(original) and get(mid).original_deleted_at


def test_pressure_postpones_deep_compression_but_not_first_month(media_app, monkeypatch):
    first = add_media(days_old=40, arrive=False)
    deep = add_media(days_old=1)
    lc.process_jobs(5)
    age(deep, 40)
    lc.run_monthly(deep)
    age(deep, 400)
    monkeypatch.setattr(lc, "under_pressure", lambda: (True, "CPU at 97%"))
    r = run("full")
    assert get(first).opt_stage == 2 and get(deep).opt_stage == 2
    assert r.counters["postponed"] == 1 and any("postponed" in n for n in r.report["notes"])
    monkeypatch.setattr(lc, "under_pressure", lambda: (False, ""))
    run("yearly")
    assert get(deep).opt_stage == 3


def test_one_bad_image_does_not_stop_the_rest(media_app):
    good = add_media(days_old=40, arrive=False)
    bad = add_media(data=b"\xff\xd8\xff broken", days_old=40, arrive=False)
    r = run("monthly")
    assert r.status == "done" and r.counters["failed"] == 1 and r.counters["replaced"] == 1
    assert get(good).opt_stage == 2 and get(bad).opt_stage == 0 and store.exists(get(bad).stored_name)
    assert r.report["errors"][0]["where"].startswith("first-month media #")


def test_schedule_starts_the_clock_first_then_runs_when_due(media_app):
    now = utcnow()
    assert mm.schedule_due(now) == 0 and services.get_setting("media_last_monthly_at")
    assert MaintenanceRun.query.count() == 0  # nothing runs the first time it is seen
    mm._last_check = None
    assert mm.schedule_due(now + timedelta(days=31)) == 1
    assert MaintenanceRun.query.one().kind == "monthly" and MaintenanceRun.query.one().trigger == "schedule"
    mm._last_check = None
    assert mm.schedule_due(now + timedelta(days=31)) == 0  # already queued: no duplicate


# ---------------- HTTP: access control and API ----------------
def test_developer_endpoints_and_access(media_app):
    dev, owner = make_user("developer"), make_user("owner")
    d, o = login(media_app, dev), login(media_app, owner)
    assert media_app.test_client().get("/api/dev/media/overview").status_code == 401
    assert o.get("/api/dev/media/overview").status_code == 403
    ov = d.get("/api/dev/media/overview").get_json()
    assert ov["stats"]["pending_deletions"] == 0 and ov["settings"]["monthly_days"] == 30
    assert d.post("/api/dev/media/maintenance", json={"kind": "monthly"}).status_code == 400  # must pick dry run / execute
    assert d.post("/api/dev/media/maintenance", json={"kind": "nope", "dry_run": True}).status_code == 400
    first = d.post("/api/dev/media/maintenance", json={"kind": "monthly", "dry_run": True})
    assert first.status_code == 202
    assert d.post("/api/dev/media/maintenance", json={"kind": "full", "dry_run": False}).get_json()["error"]["code"] == "maintenance_running"
    mm.process_next()
    got = d.get(f"/api/dev/media/maintenance/{first.get_json()['run']['id']}").get_json()["run"]
    assert got["status"] == "done" and got["dry_run"]


def test_settings_validation(media_app):
    d = login(media_app, make_user("developer"))
    bad = d.put("/api/dev/media/settings", json={"monthly_days": 400, "image_format": "gif", "x": 1, "yearly_days": 10})
    assert bad.status_code == 400 and set(bad.get_json()["error"]["fields"]) == {"monthly_days", "image_format", "x", "yearly_days"}
    ok = d.put("/api/dev/media/settings", json={"min_savings_pct": 15, "image_format": "webp"})
    assert ok.status_code == 200 and lc.setting("min_savings_pct") == 15 and lc.setting("image_format") == "webp"
    assert d.put("/api/dev/media/settings", json={"monthly_days": 400}).status_code == 400
    assert d.put("/api/dev/media/settings", json={"monthly_days": 60, "yearly_days": 60}).status_code == 400


def test_thumbnails_follow_conversation_visibility_and_protect_is_owner_only(media_app):
    mid = add_media()
    lc.process_jobs(5)
    m = get(mid)
    conv = db.session.get(Conversation, db.session.get(Message, m.message_id).conversation_id)
    owner = make_user("owner")
    assigned = make_user("agent", ["whatsapp.view_assigned"])
    other = make_user("agent", ["whatsapp.view_assigned"])
    conv.assigned_account_id = assigned.id
    db.session.commit()
    url = f"/api/whatsapp/media/{mid}/thumb"
    assert media_app.test_client().get(url).status_code == 401
    r = login(media_app, assigned).get(url)
    assert r.status_code == 200 and r.mimetype == "image/webp" and "private" in r.headers["Cache-Control"]
    assert login(media_app, other).get(url).status_code == 404  # another agent's conversation
    assert login(media_app, make_user("developer")).get(url).status_code == 404  # the developer sees no chat content
    assert login(media_app, owner).get(url + "?agent=" + assigned.account_code).status_code == 200
    # protect
    assert login(media_app, assigned).put(f"/api/whatsapp/media/{mid}/protect", json={"protected": True}).status_code == 403
    po = login(media_app, owner).put(f"/api/whatsapp/media/{mid}/protect?agent={assigned.account_code}", json={"protected": True})
    assert po.status_code == 200 and po.get_json()["media"]["protected"] is True and get(mid).protected
