import json
import re
from pathlib import Path

from PIL import Image


def test_index_has_pwa_head_tags(app):
    client = app.test_client()
    res = client.get("/")
    assert res.status_code == 200
    html = res.get_data(as_text=True)
    assert 'viewport-fit=cover' in html
    assert '<meta name="theme-color" content="#0a0a0a">' in html
    assert '<link rel="manifest" href="/manifest.webmanifest">' in html
    assert '<link rel="apple-touch-icon" sizes="192x192" href="/static/img/icon-192.png">' in html
    assert '<meta name="apple-mobile-web-app-capable" content="yes">' in html

    csp = res.headers.get("Content-Security-Policy", "")
    assert "style-src 'self'" in csp
    assert "font-src 'self'" in csp
    assert "fonts.googleapis.com" not in csp and "fonts.gstatic.com" not in csp


def test_manifest_webmanifest_fields_and_icons(app):
    client = app.test_client()
    res = client.get("/manifest.webmanifest")
    assert res.status_code == 200
    assert res.headers.get("Content-Type", "").startswith("application/manifest+json")
    assert "no-cache" in res.headers.get("Cache-Control", "")

    manifest = json.loads(res.get_data(as_text=True))
    assert manifest["name"] == "بسيط CRM"
    assert manifest["short_name"] == "بسيط CRM"
    assert manifest["start_url"] == "/"
    assert manifest["scope"] == "/"
    assert manifest["display"] == "standalone"
    assert manifest["lang"] == "ar"
    assert manifest["dir"] == "rtl"
    assert manifest["theme_color"] == "#0a0a0a"
    assert manifest["background_color"] == "#0a0a0a"

    icons = manifest["icons"]
    specs = {(icon["src"], icon["sizes"], icon.get("purpose", "any")) for icon in icons}
    assert ("/static/img/icon-192.png", "192x192", "any") in specs
    assert ("/static/img/icon-512.png", "512x512", "any") in specs
    assert ("/static/img/icon-maskable-512.png", "512x512", "maskable") in specs

    static_dir = Path(app.static_folder)
    for icon in icons:
        icon_res = client.get(icon["src"])
        assert icon_res.status_code == 200
        rel_path = icon["src"].removeprefix("/static/")
        with Image.open(static_dir / rel_path) as img:
            w, h = [int(v) for v in icon["sizes"].split("x")]
            assert img.size == (w, h)
            assert img.mode == "RGB"


def test_service_worker_route_headers_and_shell_assets(app):
    client = app.test_client()
    res = client.get("/sw.js")
    assert res.status_code == 200
    assert res.headers.get("Service-Worker-Allowed") == "/"
    assert "no-cache" in res.headers.get("Cache-Control", "")
    sw_csp = res.headers.get("Content-Security-Policy", "")
    assert "connect-src 'self'" in sw_csp
    assert "fonts.googleapis.com" not in sw_csp

    sw_text = res.get_data(as_text=True)
    assert "isAuthEndpoint(url)" in sw_text
    assert 'type === "SKIP_WAITING"' in sw_text
    assert 'type === "CLEAR_DATA_CACHES"' in sw_text

    match = re.search(r"const SHELL_ASSETS = \[(.*?)\];", sw_text, re.S)
    assert match is not None
    assets = re.findall(r'"([^"]+)"', match.group(1))
    assert len(assets) >= 50
    assert "/offline.html" in assets
    for asset_url in assets:
        asset_res = client.get(asset_url)
        assert asset_res.status_code == 200, f"Pre-cached asset failed: {asset_url}"
        asset_res.close()

    # Phase 1 invariants: SW caches static app shell only (zero /api/ caching) and never auto-skips waiting on install
    assert "API_CACHE" not in sw_text
    assert "networkFirstApi" not in sw_text
    assert "isApiRequest(url)" in sw_text
    install_block = re.search(r'addEventListener\("install".*?\}\);', sw_text, re.S)
    assert install_block is not None and "skipWaiting" not in install_block.group(0)

    # Every static JS and CSS file must be present in SHELL_ASSETS so offline shell boot never misses a module
    cached_paths = {u.split("?", 1)[0] for u in assets}
    static_dir = Path(app.static_folder)
    for sub in ("js", "css"):
        for fpath in (static_dir / sub).rglob("*"):
            if fpath.is_file() and fpath.suffix in (".js", ".css"):
                rel = "/static/" + fpath.relative_to(static_dir).as_posix()
                assert rel in cached_paths, f"Static asset missing from SW SHELL_ASSETS: {rel}"


def test_offline_fallback_page_is_rtl_and_csp_safe(app):
    client = app.test_client()
    res = client.get("/offline.html")
    assert res.status_code == 200
    assert "no-cache" in res.headers.get("Cache-Control", "")
    html = res.get_data(as_text=True)
    assert 'lang="ar"' in html and 'dir="rtl"' in html
    assert "<script" not in html.lower()
    assert "<style" not in html.lower()
    assert 'href="/"' in html
