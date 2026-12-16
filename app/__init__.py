import os
import secrets
from datetime import timedelta
from pathlib import Path

from dotenv import load_dotenv
from flask import Flask, render_template, request, send_from_directory

from .auth import init_auth
from .errors import register_error_handlers
from .extensions import db, migrate


def _database_url(raw):
    if not raw:
        raise RuntimeError("DATABASE_URL is not set. Copy .env.example to .env and point it at your "
                           "PostgreSQL database.")
    for prefix in ("postgres://", "postgresql://"):
        if raw.startswith(prefix):
            return "postgresql+psycopg://" + raw[len(prefix):]
    if not raw.startswith("postgresql+psycopg://"):
        raise RuntimeError("DATABASE_URL must be a PostgreSQL URL (postgresql+psycopg://...). "
                           "SQLite is not supported.")
    return raw


def _secret_key(instance_path):
    if os.environ.get("SECRET_KEY"):
        return os.environ["SECRET_KEY"]
    path = Path(instance_path) / ".secret_key"
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.write_text(secrets.token_hex(32))
        try:
            path.chmod(0o600)
        except OSError:
            pass
    return path.read_text().strip()


def create_app(test_config=None):
    if not test_config:
        load_dotenv()
    app = Flask(__name__, instance_relative_config=True)
    cfg = {
        "SESSION_COOKIE_HTTPONLY": True,
        "SESSION_COOKIE_SAMESITE": "Lax",
        "SESSION_COOKIE_SECURE": os.environ.get("MM_COOKIE_SECURE") == "1",
        "PERMANENT_SESSION_LIFETIME": timedelta(hours=12),
        "SESSION_REFRESH_EACH_REQUEST": True,
        "SQLALCHEMY_ENGINE_OPTIONS": {"pool_pre_ping": True},
        "MAX_CONTENT_LENGTH": 8 * 1024 * 1024,
        "AUTO_MIGRATE": os.environ.get("MM_AUTO_MIGRATE", "1") == "1",
    }
    cfg.update(test_config or {})
    if "SQLALCHEMY_DATABASE_URI" not in cfg:
        cfg["SQLALCHEMY_DATABASE_URI"] = _database_url(os.environ.get("DATABASE_URL"))
    if "SECRET_KEY" not in cfg:
        cfg["SECRET_KEY"] = _secret_key(app.instance_path)
    cfg.setdefault("MEDIA_DIR", os.environ.get("MM_MEDIA_DIR") or str(Path(app.instance_path) / "media"))
    app.config.update(cfg)

    db.init_app(app)
    migrate.init_app(app, db)
    from . import demo_mode, log_buffer, models  # noqa: F401  (registers tables for migrations)
    log_buffer.install()
    demo_mode.init_demo_mode(app)
    init_auth(app)
    register_error_handlers(app)

    @app.before_request
    def set_upload_size_limit():
        if request.endpoint in ("properties.upload_media", "properties.upload_field_media", "whatsapp.send_media"):
            request.max_content_length = 110 * 1024 * 1024

    from .routes import accounts, admin, agents, ai, assignments, auth, clients, corechat, dashboard, developer, media_admin, offline, properties, surveys, updates, whatsapp, work
    auth.reset_rate_limits()
    for module in (auth, dashboard, agents, accounts, admin, assignments, clients, properties, work, whatsapp, ai, developer, updates, media_admin, corechat, offline, surveys):
        app.register_blueprint(module.bp)

    from .cli import register_cli
    register_cli(app)

    @app.after_request
    def revalidate_static(resp):
        # The interface is plain files; without this a browser may keep showing an old copy after an upgrade.
        if request.path.startswith("/static/") or request.path.startswith("/core/") or request.path in ("/", "/offline.html", "/sw.js", "/manifest.webmanifest"):
            resp.headers["Cache-Control"] = "no-cache"
        return resp

    @app.get("/core/corebrain/<path:filename>")
    def corebrain_asset(filename):
        core_dir = Path(app.root_path).parent / "core" / "corebrain"
        return send_from_directory(core_dir, filename)

    @app.get("/")
    def index():
        return render_template("index.html")

    @app.get("/offline.html")
    def offline_page():
        return send_from_directory(app.static_folder, "offline.html", mimetype="text/html")

    @app.get("/manifest.webmanifest")
    def manifest():
        return send_from_directory(app.static_folder, "manifest.webmanifest", mimetype="application/manifest+json")

    @app.get("/sw.js")
    def service_worker():
        resp = send_from_directory(app.static_folder, "sw.js", mimetype="application/javascript")
        resp.headers["Service-Worker-Allowed"] = "/"
        return resp

    return app
