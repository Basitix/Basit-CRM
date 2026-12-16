"""Lead sources and Facebook post links. Links are normalized and matched only against
owner-registered URLs; nothing here fetches or scrapes Facebook."""
import re
from urllib.parse import parse_qsl, urlencode, urlsplit

URL_RE = re.compile(r"https?://[^\s<>\"']+", re.I)
FB_HOSTS = {"facebook.com", "www.facebook.com", "m.facebook.com", "web.facebook.com", "fb.com", "www.fb.com", "fb.watch"}
KEEP_QUERY = {"story_fbid", "id", "fbid", "v"}


def extract_urls(text):
    return [u.rstrip(".,);]") for u in URL_RE.findall(text or "")][:10]


def normalize_facebook_url(url):
    """Return a canonical https URL for a Facebook post link, or None if it is not one."""
    if not isinstance(url, str) or len(url) > 500:
        return None
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return None
    host = (parts.hostname or "").lower()
    if parts.scheme not in ("http", "https") or host not in FB_HOSTS or parts.username or parts.password or parts.port:
        return None
    if host in ("fb.com", "www.fb.com"):
        host = "www.facebook.com"
    elif host.endswith("facebook.com"):
        host = "www.facebook.com"
    path = re.sub(r"/+", "/", parts.path).rstrip("/") or "/"
    if path == "/":
        return None
    query = urlencode(sorted((k, v) for k, v in parse_qsl(parts.query) if k in KEEP_QUERY))
    return f"https://{host}{path}" + (f"?{query}" if query else "")


def facebook_urls_in(text):
    return [n for n in (normalize_facebook_url(u) for u in extract_urls(text)) if n]
