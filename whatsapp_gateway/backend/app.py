"""Flask application factory for the Multi-Agent WhatsApp Mirroring Gateway."""
import logging
import os
import threading

from flask import Flask, jsonify
from sqlalchemy import text

try:
    from flask_cors import CORS
except ImportError:  # pragma: no cover - installed in container via requirements.txt
    CORS = None

from config import settings
from dev_console_api import dev_bp
from models import db
from webhook_ingestor import webhook_bp

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)


def create_app(test_config: dict | None = None, create_tables: bool = True) -> Flask:
    app = Flask(__name__)
    app.config["SECRET_KEY"] = settings.flask_secret_key
    app.config["SQLALCHEMY_DATABASE_URI"] = settings.crm_database_url
    app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
    app.config["MEDIA_STORAGE_DIR"] = settings.media_storage_dir

    if test_config:
        app.config.update(test_config)

    os.makedirs(app.config["MEDIA_STORAGE_DIR"], exist_ok=True)

    if CORS is not None:
        origins = [o.strip() for o in settings.cors_origins.split(",")] if settings.cors_origins != "*" else "*"
        CORS(app, resources={r"/api/*": {"origins": origins}})

    db.init_app(app)
    app.register_blueprint(webhook_bp)
    app.register_blueprint(dev_bp)

    @app.route("/health", methods=["GET"])
    def health():
        return jsonify({"status": "ok", "service": "whatsapp_mirror_gateway"}), 200

    if create_tables:
        with app.app_context():
            if db.engine.dialect.name == "postgresql":
                # Serialize DDL across Gunicorn/Celery workers to avoid pg_type_typname_nsp_index race
                with db.engine.connect() as conn:
                    conn.execute(text("SELECT pg_advisory_lock(84729103)"))
                    try:
                        db.create_all()
                    finally:
                        conn.execute(text("SELECT pg_advisory_unlock(84729103)"))
                        conn.commit()
            else:
                db.create_all()

    if not app.config.get("TESTING") and os.getenv("DISABLE_CLEANUP_SCHEDULER", "0") != "1":
        _start_daily_cleanup_scheduler(app)

    return app


_cleanup_scheduler_started = False


def _start_daily_cleanup_scheduler(app: Flask) -> None:
    """Lightweight in-process daemon thread running 14-day rolling DB cleanup every 24 hours."""
    global _cleanup_scheduler_started
    if _cleanup_scheduler_started:
        return
    _cleanup_scheduler_started = True
    stop_event = threading.Event()

    def _loop():
        from gap_scanner import nightly_evolution_db_cleanup

        while not stop_event.wait(86400.0):  # 24 hours
            try:
                with app.app_context():
                    nightly_evolution_db_cleanup(retention_days=settings.evolution_retention_days)
            except Exception:
                logging.getLogger(__name__).exception("Daily 14-day DB cleanup failed")

    t = threading.Thread(target=_loop, name="wa-14d-db-cleanup", daemon=True)
    t.start()


if __name__ == "__main__":
    application = create_app()
    from waitress import serve

    serve(application, host="0.0.0.0", port=5000, threads=6, connection_limit=100, channel_timeout=30)
