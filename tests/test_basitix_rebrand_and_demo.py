"""Tests for Basitix CRM rebrand assets, self-hosted fonts/CSP, and isolated DEMO mode."""
import base64
import hashlib
import json
import pathlib
import re

from app import create_app


def test_basitix_html_manifest_csp_and_self_hosted_fonts(app):
    client = app.test_client()
    resp = client.get("/")
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)

    # Rebranded title & self-hosted fonts (zero third-party font CDN)
    assert "<title>بسيط CRM</title>" in html
    assert "fonts.googleapis.com" not in html
    assert "fonts.gstatic.com" not in html
    assert "/static/css/fonts.css" in html
    # Preload only 400 and 600 Lexend & Readex Pro files (not 500 or Mono)
    assert 'href="/static/fonts/lexend-latin-400.woff2"' in html
    assert 'href="/static/fonts/lexend-latin-600.woff2"' in html
    assert 'href="/static/fonts/readex-pro-arabic-400.woff2"' in html
    assert 'href="/static/fonts/readex-pro-arabic-600.woff2"' in html
    assert 'lexend-latin-500.woff2' not in html
    assert 'readex-pro-arabic-500.woff2' not in html
    assert 'ibm-plex-mono-latin-400.woff2' not in html

    # CSP matches exact inline pre-paint script hash and disallows external font CDNs
    csp = resp.headers.get("Content-Security-Policy", "")
    assert "fonts.googleapis.com" not in csp
    assert "fonts.gstatic.com" not in csp
    m = re.search(r"<script>(.*?)</script>", html)
    assert m is not None
    expected_hash = "sha256-" + base64.b64encode(hashlib.sha256(m.group(1).encode("utf-8")).digest()).decode("ascii")
    assert expected_hash in csp

    # Manifest rebrand & theme colors
    man_resp = client.get("/manifest.webmanifest")
    assert man_resp.status_code == 200
    man = json.loads(man_resp.get_data(as_text=True))
    assert man["name"] == "بسيط CRM"
    assert man["short_name"] == "بسيط CRM"
    assert man["theme_color"] == "#0a0a0a"
    assert man["background_color"] == "#0a0a0a"

    # Self-hosted WOFF2 font files (Lexend 400/500/600, Readex Pro 400/500/600, IBM Plex Mono 400)
    fonts_dir = pathlib.Path("app/static/fonts")
    woff2s = sorted(p.name for p in fonts_dir.glob("*.woff2"))
    assert len(woff2s) == 10
    fonts_css = pathlib.Path("app/static/css/fonts.css").read_text()
    assert "font-display: swap" in fonts_css
    assert "size-adjust:" in fonts_css
    assert "Lexend" in fonts_css
    assert "Readex Pro" in fonts_css
    assert "IBM Plex Mono" in fonts_css
    assert "fonts.gstatic.com" not in fonts_css


def test_demo_mode_is_isolated_seeded_and_resettable():
    demo_app = create_app({
        "TESTING": True,
        "DEMO_MODE": True,
        "SQLALCHEMY_DATABASE_URI": "postgresql+psycopg://invalid:invalid@127.0.0.1:1/never_used",
        "AUTO_MIGRATE": False,
    })
    c = demo_app.test_client()

    # Auto-authenticated demo manager with demo_mode flag
    me = c.get("/api/auth/me").get_json()
    assert me["demo_mode"] is True
    assert me["app_name"] == "بسيط CRM"
    assert me["user"]["role"] == "owner"

    # Seeded dummy data works without any real PostgreSQL connection
    props = c.get("/api/properties").get_json()
    assert props["demo_mode"] is True
    assert len(props["items"]) == 4

    clients = c.get("/api/clients").get_json()
    assert len(clients["items"]) == 3
    assert all(item["phone"].startswith("+2010000001") for item in clients["items"])

    # Outgoing WhatsApp & Gemini are simulated (no real external calls)
    sent = c.post("/api/whatsapp/conversations/501/messages", json={"text": "Hello demo"}).get_json()
    assert sent["demo_simulated"] is True
    assert sent["message"]["body"] == "Hello demo"

    ai_resp = c.post("/api/corechat/query", json={"query": "3BR apartment"}).get_json()
    assert ai_resp["demo_simulated"] is True

    # In-memory write does not persist past reset
    created = c.post("/api/properties", json={"title": "Temporary Demo Villa"})
    assert created.status_code == 201
    assert len(c.get("/api/properties").get_json()["items"]) == 5

    reset = c.post("/api/demo/reset").get_json()
    assert reset["reset"] is True
    assert len(c.get("/api/properties").get_json()["items"]) == 4
