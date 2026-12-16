"""Desktop launcher: runs the same Flask app in-process and shows it in a PyWebView window.

    python desktop/main.py          open the desktop window
    python desktop/main.py --check  start, probe the server, shut down (no window; for diagnostics)
"""
import json
import os
import sys
import threading
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from waitress.server import create_server  # noqa: E402

from app import create_app, services  # noqa: E402
from app.worker import start_worker  # noqa: E402

TITLE = "MM Properties - by Siefmohamed"


def start_server(app):
    server = create_server(app, host="127.0.0.1", port=int(os.environ.get("MM_PORT", "0")))
    threading.Thread(target=server.run, name="waitress", daemon=True).start()
    return server, f"http://127.0.0.1:{server.effective_port}"


def main():
    try:
        app = create_app()
        with app.app_context():
            services.startup(app)
    except Exception as exc:  # database down, bad credentials, failed migration
        message = f"MM Properties could not start.\n\n{exc}\n\nCheck DATABASE_URL in .env and that PostgreSQL is running."
        print(message, file=sys.stderr)
        try:
            import tkinter
            from tkinter import messagebox
            root = tkinter.Tk(); root.withdraw(); messagebox.showerror(TITLE, message)
        except Exception:  # no display available
            pass
        sys.exit(1)

    server, url = start_server(app)
    worker = start_worker(app)
    try:
        if "--check" in sys.argv:
            with urllib.request.urlopen(url + "/api/auth/me", timeout=10) as r:
                print("desktop check OK:", url, json.loads(r.read())["authenticated"] is False)
            return
        try:
            import webview
        except ImportError:
            import webbrowser
            print(f"pywebview is not installed; opening {url} in your browser. Press Ctrl+C to stop.")
            webbrowser.open(url)
            threading.Event().wait()
            return
        webview.create_window(TITLE, url, width=1360, height=860, min_size=(1000, 640))
        webview.start()  # returns when the window closes
    finally:
        worker.stop()
        server.close()  # releases the port so the next launch starts cleanly


if __name__ == "__main__":
    main()
