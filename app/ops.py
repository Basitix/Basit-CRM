"""Operations: configuration validation, backup and restore."""
import hashlib
import json
import os
import shutil
import subprocess
import tarfile
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from flask import current_app, has_app_context
from sqlalchemy import text
from sqlalchemy.engine import make_url

from . import services
from .extensions import db
from .integrations import evolution, gemini, whatsapp as wa
from .models import UserAccount


def config_report(app):
    """Returns [(level, item, message)] with level ok | warn | error. Never includes secret values."""
    out = []
    add = lambda lvl, item, msg: out.append((lvl, item, msg))
    try:
        db.session.execute(text("SELECT 1"))
        add("ok", "Database", "PostgreSQL reachable.")
        from alembic.runtime.migration import MigrationContext
        from alembic.script import ScriptDirectory
        from alembic.config import Config
        cfg = Config()
        cfg.set_main_option("script_location", str(Path(app.root_path).parent / "migrations"))
        head = ScriptDirectory.from_config(cfg).get_current_head()
        current = MigrationContext.configure(db.session.connection()).get_current_revision()
        add("ok" if head == current else "error", "Migrations", "Up to date." if head == current else "Pending migrations: run `flask --app run db upgrade`.")
        owner = UserAccount.query.filter_by(role="owner").first()
        if not owner:
            add("error", "Owner", "No owner account. Run `flask --app run init-owner`.")
        elif owner.must_change_password:
            add("warn", "Owner", "The owner still has the default password; sign in and replace it.")
        else:
            add("ok", "Owner", "Owner account is set up.")
    except Exception as exc:  # noqa: BLE001
        db.session.rollback()
        add("error", "Database", f"Cannot use the database: {exc.__class__.__name__}. Check DATABASE_URL and that PostgreSQL is running.")
    media = Path(app.config["MEDIA_DIR"])
    try:
        media.mkdir(parents=True, exist_ok=True)
        probe = media / ".write-test"
        probe.write_text("x")
        probe.unlink()
        add("ok", "Media folder", "Writable.")
    except OSError:
        add("error", "Media folder", f"Cannot write to {media}.")
    add("ok" if os.environ.get("SECRET_KEY") else "warn", "Session secret",
        "Set from the environment." if os.environ.get("SECRET_KEY") else "Using the generated key in instance/.secret_key (fine for one machine; set SECRET_KEY for servers).")
    if not app.config.get("SESSION_COOKIE_SECURE"):
        add("warn", "HTTPS cookies", "MM_COOKIE_SECURE is off. Turn it on when the app is served over HTTPS.")
    if evolution.is_evolution_active():
        add("ok", "WhatsApp", "Using Evolution API provider.")
        evo_cfg = evolution.config()
        evo_status = evolution.test_server_connection(evo_cfg, timeout=(1.5, 3))
        if evo_status.get("ok"):
            add("ok", "Evolution API", f"Reachable at {evo_cfg['base_url']} ({evo_status.get('count', 0)} instance(s)).")
        else:
            add("warn", "Evolution API",
                f"Unreachable at {evo_cfg['base_url']} ({evo_status.get('error', 'connection failed')}). "
                "Start the gateway from the repository root with: docker compose up -d")
    else:
        cfg = wa.config()
        missing = [k for k, v in (("WHATSAPP_ACCESS_TOKEN", cfg["token"]), ("WHATSAPP_PHONE_NUMBER_ID", cfg["phone_number_id"]),
                                  ("WHATSAPP_VERIFY_TOKEN", cfg["verify_token"]), ("META_APP_SECRET", cfg["app_secret"])) if not v]
        add("ok" if not missing else "warn", "WhatsApp", "Configured." if not missing else "Not fully configured. Missing: " + ", ".join(missing))
    g = gemini.config()
    add("ok" if g["key"] else "warn", "Gemini", "API key present." if g["key"] else "GEMINI_API_KEY is not set; AI processing will be skipped.")
    add("ok" if shutil.which("pg_dump") else "warn", "Backups", "pg_dump found." if shutil.which("pg_dump") else "pg_dump is not on PATH; install the PostgreSQL client tools to use `flask backup`.")
    return out


def _pg_args(url):
    u = make_url(url)
    host = u.host or u.query.get("host") or os.environ.get("PGHOST") or "localhost"
    port = u.port or u.query.get("port") or os.environ.get("PGPORT") or 5432
    args = ["-h", str(host), "-p", str(port), "-U", u.username or "postgres"]
    return args, u.database, {**os.environ, "PGPASSWORD": u.password or ""}


def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _restore_media(media_archive, media_dir):
    destination = Path(media_dir)
    with tempfile.TemporaryDirectory() as temp_dir:
        with tarfile.open(media_archive) as archive:
            archive.extractall(temp_dir, filter="data")
        shutil.copytree(Path(temp_dir) / "media", destination, dirs_exist_ok=True)


def backup(out_dir):
    """pg_dump, uploaded media, the session-encryption key, and a manifest with checksums."""
    if not shutil.which("pg_dump"):
        raise RuntimeError("pg_dump was not found. Install the PostgreSQL client tools.")
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f")
    args, dbname, env = _pg_args(current_app.config["SQLALCHEMY_DATABASE_URI"])
    dump = out / f"mm-{stamp}.dump"
    res = subprocess.run(["pg_dump", "-Fc", *args, "-f", str(dump), dbname], env=env, capture_output=True, text=True)
    if res.returncode:
        dump.unlink(missing_ok=True)
        raise RuntimeError("pg_dump failed: " + res.stderr.strip()[:300])
    manifest = {"created_at": stamp, "dump": dump.name, "dump_sha256": _sha(dump), "media": None}
    secret = out / f"mm-{stamp}-secret.key"
    secret.write_text(current_app.config["SECRET_KEY"])
    secret.chmod(0o600)
    manifest.update(secret_key=secret.name, secret_key_sha256=_sha(secret))
    media = Path(current_app.config["MEDIA_DIR"])
    if media.exists() and any(media.rglob("*")):
        tar = out / f"mm-{stamp}-media.tar.gz"
        with tarfile.open(tar, "w:gz") as t:
            t.add(media, arcname="media")
        manifest.update(media=tar.name, media_sha256=_sha(tar))
    (out / f"mm-{stamp}.manifest.json").write_text(json.dumps(manifest, indent=2))
    return manifest, dump


def restore(dump_path, target_url=None, media_dir=None):
    """Restore a dump into target_url (default: DATABASE_URL). Existing objects are replaced."""
    dump = Path(dump_path)
    if not dump.is_file():
        raise RuntimeError(f"{dump} does not exist.")
    manifest = dump.with_name(dump.name.replace(".dump", ".manifest.json"))
    if manifest.exists():
        m = json.loads(manifest.read_text())
        if m.get("dump_sha256") != _sha(dump):
            raise RuntimeError("The dump does not match its manifest checksum; it may be damaged. Nothing was restored.")
        if m.get("secret_key"):
            secret = dump.with_name(m["secret_key"])
            if not secret.is_file() or _sha(secret) != m.get("secret_key_sha256"):
                raise RuntimeError("The session key does not match its manifest checksum; nothing was restored.")
            secret_value = secret.read_text()
            active_secret = (
                current_app.config.get("SECRET_KEY")
                if has_app_context() and current_app.config.get("SECRET_KEY")
                else os.environ.get("SECRET_KEY")
            )
            if active_secret and active_secret != secret_value:
                raise RuntimeError("The backup session key differs from SECRET_KEY. Set SECRET_KEY to the backup value before restoring.")
        else:
            secret_value = None
        media_archive = dump.with_name(m["media"]) if m.get("media") else None
        if media_archive and (not media_archive.is_file() or _sha(media_archive) != m.get("media_sha256")):
            raise RuntimeError("The media archive does not match its checksum; nothing was restored.")
    else:
        m, secret_value, media_archive = {}, None, None
    if not shutil.which("pg_restore"):
        raise RuntimeError("pg_restore was not found. Install the PostgreSQL client tools.")
    args, dbname, env = _pg_args(target_url or current_app.config["SQLALCHEMY_DATABASE_URI"])
    res = subprocess.run(["pg_restore", "--clean", "--if-exists", "--no-owner", *args, "-d", dbname, str(dump)], env=env, capture_output=True, text=True)
    if res.returncode and "error" in res.stderr.lower():
        raise RuntimeError("pg_restore reported errors: " + res.stderr.strip()[:400])
    if media_archive and media_dir:
        _restore_media(media_archive, media_dir)
    if secret_value is not None and not os.environ.get("SECRET_KEY") and has_app_context():
        configured_url = make_url(current_app.config["SQLALCHEMY_DATABASE_URI"])
        restored_url = make_url(target_url or current_app.config["SQLALCHEMY_DATABASE_URI"])
        if restored_url == configured_url:
            secret_path = Path(current_app.instance_path) / ".secret_key"
            secret_path.parent.mkdir(parents=True, exist_ok=True)
            temporary = secret_path.with_suffix(".secret_key.tmp")
            temporary.write_text(secret_value)
            temporary.chmod(0o600)
            os.replace(temporary, secret_path)
            current_app.config["SECRET_KEY"] = secret_value
    return True
