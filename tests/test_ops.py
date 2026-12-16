import json
import shutil
import threading

import pytest
from sqlalchemy import create_engine, text

from app import messaging, ops
from app.extensions import db
from app.models import UserAccount
from app.worker import Worker
from tests.conftest import TEST_URL

RESTORE_URL = TEST_URL.rsplit("/", 1)[0] + "/mm_properties_restore"


def test_config_report_flags_problems_without_leaking_secrets(app, owner, monkeypatch):
    monkeypatch.setenv("META_APP_SECRET", "super-secret-value")
    monkeypatch.delenv("WHATSAPP_ACCESS_TOKEN", raising=False)
    with app.app_context():
        report = ops.config_report(app)
    levels = {item: lvl for lvl, item, _ in report}
    assert levels["Database"] == "ok" and levels["Migrations"] == "ok" and levels["Owner"] == "ok" and levels["Media folder"] == "ok"
    assert levels["WhatsApp"] == "warn" and "WHATSAPP_ACCESS_TOKEN" in " ".join(m for _, i, m in report if i == "WhatsApp")
    assert "super-secret-value" not in json.dumps(report)


def test_config_report_warns_about_default_owner_password(app):
    from app import services
    with app.app_context():
        services.bootstrap_owner()
        assert ("warn", "Owner") in [(l, i) for l, i, _ in ops.config_report(app)]


def test_config_report_checks_evolution_without_leaking_secrets(app, owner, monkeypatch):
    from app import secrets_store, services
    from app.integrations import evolution

    with app.app_context():
        services.set_setting("whatsapp_provider", "evolution")
        services.set_setting("evolution_base_url", "http://127.0.0.1:8080")
        secrets_store.set_secret("evolution_api_key", "super-secret-evo-key")
        db.session.commit()

        monkeypatch.setattr(
            evolution,
            "test_server_connection",
            lambda cfg=None, timeout=(4, 10): {"ok": True, "base_url": cfg["base_url"], "count": 2},
        )
        ok_report = ops.config_report(app)
        ok_levels = {item: lvl for lvl, item, _ in ok_report}
        assert ok_levels["WhatsApp"] == "ok"
        assert ok_levels["Evolution API"] == "ok"
        assert "super-secret-evo-key" not in json.dumps(ok_report)

        monkeypatch.setattr(
            evolution,
            "test_server_connection",
            lambda cfg=None, timeout=(4, 10): {"ok": False, "base_url": cfg["base_url"], "error": "ConnectionError"},
        )
        warn_report = ops.config_report(app)
        warn_levels = {item: lvl for lvl, item, _ in warn_report}
        assert warn_levels["WhatsApp"] == "ok"
        assert warn_levels["Evolution API"] == "warn"
        evo_msg = " ".join(m for _, i, m in warn_report if i == "Evolution API")
        assert "docker compose up -d" in evo_msg
        assert "super-secret-evo-key" not in json.dumps(warn_report)


def test_only_postgresql_urls_are_accepted():
    from app import _database_url
    for bad in ("sqlite:///x.db", "mysql://u:p@h/db"):
        with pytest.raises(RuntimeError, match="PostgreSQL"):
            _database_url(bad)
    with pytest.raises(RuntimeError, match="DATABASE_URL"):
        _database_url("")
    assert _database_url("postgres://u:p@h/db").startswith("postgresql+psycopg://")


def test_restore_media_uses_configured_directory(tmp_path):
    source = tmp_path / "source-media"
    (source / "properties").mkdir(parents=True)
    (source / "properties" / "a.jpg").write_bytes(b"image")
    archive_path = tmp_path / "backup.tar.gz"
    with __import__("tarfile").open(archive_path, "w:gz") as archive:
        archive.add(source, arcname="media")

    destination = tmp_path / "custom-media"
    ops._restore_media(archive_path, destination)

    assert (destination / "properties" / "a.jpg").read_bytes() == b"image"


@pytest.mark.skipif(not shutil.which("pg_dump"), reason="PostgreSQL client tools not installed")
def test_backup_and_restore_round_trip(app, owner, make_agent, tmp_path, monkeypatch):
    make_agent("sara", "sara-pass-1")
    media = tmp_path / "m"
    (media / "properties").mkdir(parents=True)
    (media / "properties" / "a.jpg").write_bytes(b"\xff\xd8\xff data")
    monkeypatch.setitem(app.config, "MEDIA_DIR", str(media))
    if True:
        with app.app_context():
            manifest, dump = ops.backup(tmp_path / "bk")
        assert dump.exists() and manifest["dump_sha256"] and manifest["media"]
        session_key = tmp_path / "bk" / manifest["secret_key"]
        assert session_key.exists() and manifest["secret_key_sha256"] == ops._sha(session_key)
        assert session_key.stat().st_mode & 0o777 == 0o600
        eng = create_engine(TEST_URL, isolation_level="AUTOCOMMIT")
        target_url = RESTORE_URL
        with eng.connect() as c:
            try:
                c.execute(text("DROP DATABASE IF EXISTS mm_properties_restore"))
                c.execute(text("CREATE DATABASE mm_properties_restore"))
            except Exception:
                target_url = TEST_URL
                with app.app_context():
                    db.session.remove()
                    db.engine.dispose()
                c.execute(text("DROP SCHEMA public CASCADE"))
                c.execute(text("CREATE SCHEMA public"))
        restored_media = tmp_path / "restored-files"
        try:
            # A mismatched active SECRET_KEY must be rejected before pg_restore mutates the database
            monkeypatch.setitem(app.config, "SECRET_KEY", "wrong-secret-key")
            with app.app_context():
                with pytest.raises(RuntimeError, match="SECRET_KEY"):
                    ops.restore(dump, target_url=target_url, media_dir=restored_media)
            monkeypatch.setitem(app.config, "SECRET_KEY", "test-secret")
            with app.app_context():
                ops.restore(dump, target_url=target_url, media_dir=restored_media)
            assert (restored_media / "properties" / "a.jpg").read_bytes() == b"\xff\xd8\xff data"
            check = create_engine(target_url)
            with check.connect() as c:
                assert c.execute(text("select count(*) from user_accounts")).scalar() == 2
                assert c.execute(text("select username from user_accounts where role='agent'")).scalar() == "sara"
                assert c.execute(text("select count(*) from audit_log")).scalar() > 0
                with pytest.raises(Exception):  # the append-only trigger came back with the data
                    c.execute(text("update audit_log set action='x'"))
            check.dispose()
            # a damaged dump is detected before anything is touched
            dump.write_bytes(dump.read_bytes()[:-20] + b"corruption-corruption")
            with app.app_context():
                with pytest.raises(RuntimeError, match="checksum"):
                    ops.restore(dump, target_url=target_url)
        finally:
            if target_url == RESTORE_URL:
                with eng.connect() as c:
                    c.execute(text("DROP DATABASE IF EXISTS mm_properties_restore"))
            else:
                # Guarantee TEST_URL always has a valid migrated schema even if restore failed mid-test
                with app.app_context():
                    has_users = db.session.execute(
                        text("SELECT to_regclass('public.user_accounts') IS NOT NULL")
                    ).scalar()
                    if not has_users:
                        from pathlib import Path
                        from flask_migrate import upgrade
                        upgrade(directory=str(Path(app.root_path).parent / "migrations"))
            eng.dispose()


def test_background_worker_runs_and_stops_cleanly(app, monkeypatch):
    ran = threading.Event()
    monkeypatch.setattr(messaging, "process_pending", lambda *a, **k: ran.set())
    w = Worker(app, interval=0.05)
    w.start()
    assert ran.wait(3)
    w.stop()
    assert not w.is_alive()


def test_worker_survives_errors(app, monkeypatch):
    calls = []

    def flaky(*a, **k):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("boom")
    monkeypatch.setattr(messaging, "process_pending", flaky)
    w = Worker(app, interval=0.05)
    w.start()
    deadline = threading.Event()
    deadline.wait(0.6)
    w.stop()
    assert len(calls) >= 2  # kept going after the exception
