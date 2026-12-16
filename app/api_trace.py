"""Prints every outgoing HTTP request as it happens: service, method, path, status and time.
Query strings and headers are never logged, because they carry access tokens and API keys."""
import logging
import time
from urllib.parse import urlsplit

import requests

log = logging.getLogger("mm.api")
SERVICES = {
    "graph.facebook.com": "WhatsApp",
    "generativelanguage.googleapis.com": "Gemini",
    "api.brightdata.com": "BrightData",
}
_original_send = requests.Session.send
_installed = False


def _where(url):
    parts = urlsplit(url)
    host = parts.hostname or "?"
    if parts.port:
        host += f":{parts.port}"
    service = SERVICES.get(parts.hostname)
    if not service and (parts.port == 8080 or "evolution" in (parts.hostname or "").lower()):
        service = "Evolution"
    return f"{service or host} {parts.path or '/'}"


def _traced_send(self, request, **kwargs):
    where, started = _where(request.url), time.monotonic()
    log.info("-> %-6s %s", request.method, where)
    try:
        response = _original_send(self, request, **kwargs)
    except Exception as exc:
        log.warning("xx %-6s %s failed after %.0f ms: %s", request.method, where,
                    (time.monotonic() - started) * 1000, exc.__class__.__name__)
        raise
    ms = (time.monotonic() - started) * 1000
    log.log(logging.INFO if response.status_code < 400 else logging.WARNING,
            "<- %s %-6s %s  %.0f ms", response.status_code, request.method, where, ms)
    return response


def install():
    """Start printing requests. Safe to call more than once."""
    global _installed
    if not _installed:
        requests.Session.send = _traced_send
        _installed = True


def uninstall():
    """Restore the original requests.Session.send implementation."""
    global _installed
    if _installed:
        requests.Session.send = _original_send
        _installed = False
