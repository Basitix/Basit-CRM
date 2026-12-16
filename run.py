"""Start MM Properties in a browser-accessible server.  python run.py   (add --debug for Flask's reloader)"""
import logging
import os
import sys

from app import api_trace, create_app, log_buffer, ops, services
from app.worker import start_worker

def _configure_logging():
    """Progress and problems are printed to this terminal. MM_LOG_LEVEL=DEBUG adds per-image encoding detail."""
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s", "%H:%M:%S"))
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(os.environ.get("MM_LOG_LEVEL", "INFO").upper())
    logging.getLogger("werkzeug").setLevel(logging.WARNING)
    log_buffer.install()  # the same lines also appear in Developer Settings
    if os.environ.get("MM_TRACE_API", "1") == "1":
        api_trace.install()  # every outgoing request is printed live; MM_TRACE_API=0 turns this off


def _print_integrations():
    """Shows whether each API key is set. Values are never printed."""
    from app.integrations import evolution, gemini, whatsapp as wa
    if evolution.is_evolution_active():
        evo_cfg = evolution.config()
        checks = [("WhatsApp provider", "evolution", True),
                  ("Evolution API base URL", evo_cfg["base_url"], True),
                  ("Evolution API key", evo_cfg["api_key"], False),
                  ("Gemini API key", gemini.config()["key"], False)]
    else:
        checks = [("WhatsApp access token", wa.config()["token"], False),
                  ("WhatsApp phone number ID", wa.config()["phone_number_id"], False),
                  ("WhatsApp verify token", wa.config()["verify_token"], False),
                  ("Meta app secret", wa.config()["app_secret"], False),
                  ("Gemini API key", gemini.config()["key"], False)]
    print("Integrations (values are never shown):")
    for label, value, raw in checks:
        status = value if raw else ("set" if value else "MISSING")
        print(f"  {label:<26} {status}")


_configure_logging()
app = create_app()  # `flask --app run ...` uses this object


def main():
    with app.app_context():
        try:
            created = services.startup(app)
        except Exception as exc:  # database down, bad credentials, failed migration
            sys.exit(f"Cannot start: could not prepare the database.\n  {exc}")
        if created:
            print("First run: owner account created (username Admin, password Admin). "
                  "You will be asked to replace the password at first sign-in.")
        _print_integrations()
        report = ops.config_report(app)
    for level, item, msg in report:
        if level != "ok":
            print(f"[{level.upper()}] {item}: {msg}")
    if any(level == "error" for level, _, _ in report):
        sys.exit("Fix the errors above and start again.")
    host, port = os.environ.get("MM_HOST", "0.0.0.0"), int(os.environ.get("MM_PORT", "5000"))
    debug_parent = ("--debug" in sys.argv) and (os.environ.get("WERKZEUG_RUN_MAIN") != "true")
    worker = None if os.environ.get("MM_DISABLE_WORKER") == "1" or debug_parent else start_worker(app)
    try:
        if "--debug" in sys.argv:
            app.run(host=host, port=port, debug=True)  # no background worker under the reloader
        else:
            from waitress import serve
            browser_host = "127.0.0.1" if host in ("0.0.0.0", "::") else host
            print(f"MM Properties running at http://{browser_host}:{port} (listening on {host}:{port}, waitress threads=12)")
            serve(app, host=host, port=port, threads=12, connection_limit=100, channel_timeout=30)
    finally:
        if worker:
            worker.stop()


if __name__ == "__main__":
    main()
