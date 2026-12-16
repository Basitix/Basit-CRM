"""Asynchronous, public-web-only link previews and property-reference detection."""
import hashlib
import http.client
import ipaddress
import logging
import re
import socket
import ssl
import threading
import time
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from urllib.parse import parse_qsl, urljoin, urlsplit, urlunsplit

from flask import current_app, has_app_context
from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError

from .extensions import db
from .models import (
    CentralProperty,
    FacebookPost,
    Inventory,
    InventoryEntry,
    LinkPreviewCache,
    UserAccount,
    WhatsAppPhoneNumber,
    utcnow,
)

URL_RE = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)
PROPERTY_CODE_RE = re.compile(r"(?<![A-Z0-9])A\d{3,}-[A-Z]{3}-\d{6}(?![A-Z0-9])", re.IGNORECASE)
REF_CODE_RE = re.compile(r"(?<![A-Z0-9])REF[-\s:#]?(\d{1,12})(?![A-Z0-9])", re.IGNORECASE)
TRAILING_URL_PUNCTUATION = ".,;:!?)]}\u060c\u061b\u061f"
MAX_URLS_PER_MESSAGE = 3
MAX_PAGE_BYTES = 1024 * 1024
MAX_IMAGE_BYTES = 300 * 1024
MAX_SCRAPED_IMAGE_BYTES = 2 * 1024 * 1024
MAX_REDIRECTS = 3
PREVIEW_TTL = timedelta(days=1)
FAILURE_TTL = timedelta(hours=1)
PROCESSING_TTL = timedelta(minutes=10)
SCRAPE_MAX_ATTEMPTS = 5
SCRAPE_BACKOFF_SECONDS = (60, 180, 600, 1800)  # 1m, 3m, 10m, 30m after attempts 1..4; terminal fail on attempt 5
_FETCH_LIMIT = threading.BoundedSemaphore(2)
_LOG = logging.getLogger(__name__)


def _canonical_url(raw):
    try:
        parts = urlsplit(raw)
        if parts.scheme.lower() not in ("http", "https") or not parts.netloc:
            return None
        if parts.username is not None or parts.password is not None:
            return None
        return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path or "/", parts.query, ""))
    except ValueError:
        return None


def extract_urls(text):
    found = []
    for match in URL_RE.finditer(text or ""):
        raw = match.group(0).rstrip(TRAILING_URL_PUNCTUATION)
        canonical = _canonical_url(raw)
        if canonical and len(canonical) <= 2048 and canonical not in found:
            found.append(canonical)
        if len(found) == MAX_URLS_PER_MESSAGE:
            break
    return found


def message_urls(message):
    """Return deduplicated URLs from message body plus any URLs extracted from Evolution contextInfo."""
    if message is None:
        return []
    found = list(extract_urls(getattr(message, "body", "") or ""))
    meta = getattr(message, "meta", None)
    if isinstance(meta, dict):
        for raw_url in meta.get("context_links") or []:
            if len(found) >= MAX_URLS_PER_MESSAGE:
                break
            canonical = _canonical_url(str(raw_url or "").strip().rstrip(TRAILING_URL_PUNCTUATION))
            if canonical and len(canonical) <= 2048 and canonical not in found:
                found.append(canonical)
    return found


def extract_property_codes(text):
    """Extract sorted unique canonical CRM property codes (e.g. A001-AAA-000001) from text."""
    normalized = (text or "").translate(_DIGIT_MAP)
    codes = set(PROPERTY_CODE_RE.findall(normalized.upper()))
    if has_app_context():
        ref_candidates = [f"REF-{m.group(1)}" for m in REF_CODE_RE.finditer(normalized)]
        if ref_candidates:
            known_central = {
                row[0]
                for row in db.session.query(CentralProperty.code)
                .filter(CentralProperty.code.in_(ref_candidates), CentralProperty.status != "deleted")
                .all()
            }
            known_entry = {
                row[0]
                for row in db.session.query(InventoryEntry.code)
                .filter(InventoryEntry.code.in_(ref_candidates), InventoryEntry.status == "active")
                .all()
            }
            codes.update(known_central | known_entry)
    return sorted(codes)[:10]


def extract_all_property_ids(text):
    """Extract all property IDs found in text (both canonical CRM codes and REF-### markers)."""
    normalized = (text or "").translate(_DIGIT_MAP)
    found = set(PROPERTY_CODE_RE.findall(normalized.upper()))
    for m in REF_CODE_RE.finditer(normalized):
        found.add(f"REF-{m.group(1)}")
    return sorted(found)[:10]


def extract_property_ref_id(text):
    """Extract the primary property reference ID (e.g. A001-AAA-000001 or REF-135) from post text."""
    raw = (text or "").translate(_DIGIT_MAP)
    canonical = PROPERTY_CODE_RE.search(raw.upper())
    if canonical:
        return canonical.group(0)[:64]
    ref_match = REF_CODE_RE.search(raw)
    if ref_match:
        return f"REF-{ref_match.group(1)}"[:64]
    return None


_DIGIT_MAP = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
_AR_NORM_MAP = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ى": "ي", "ة": "ه"})
_AR_DIACRITICS_RE = re.compile(r"[\u064b-\u065f\u0670\u0640]")
_PREFIX_CLEAN_RE = re.compile(r"(?:^|\s)[أامده]/\s*")


def _normalize_match_text(text):
    cleaned = _AR_DIACRITICS_RE.sub("", (text or "").translate(_DIGIT_MAP))
    cleaned = cleaned.translate(_AR_NORM_MAP).casefold()
    cleaned = _PREFIX_CLEAN_RE.sub(" ", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def _phone_tail(raw):
    d = re.sub(r"\D", "", (raw or "").translate(_DIGIT_MAP))
    if len(d) < 8:
        return ""
    if d.startswith("20") and len(d) >= 12:
        d = "0" + d[2:]
    return d[-10:]


def _contains_token_phrase(haystack, needle):
    if not needle or len(needle) < 2:
        return False
    return bool(re.search(rf"(?<!\w){re.escape(needle)}(?!\w)", haystack))


def match_agent_for_post_text(text):
    """Attribute a scraped Facebook post to an active CRM agent via phone number or name in the post text."""
    raw = text or ""
    if not raw.strip() or not has_app_context():
        return None
    agents = UserAccount.query.filter_by(role="agent", status="active").all()
    if not agents:
        return None

    # 1. Phone number match against agent WhatsApp line or contact_info
    phone_to_agents = {}
    lines = WhatsAppPhoneNumber.query.filter(WhatsAppPhoneNumber.agent_id.isnot(None)).all()
    agent_by_id = {a.id: a for a in agents}
    for ln in lines:
        if ln.agent_id in agent_by_id:
            tail = _phone_tail(ln.display_number)
            if tail:
                phone_to_agents.setdefault(tail, set()).add(ln.agent_id)
    for ag in agents:
        tail = _phone_tail(ag.contact_info)
        if tail:
            phone_to_agents.setdefault(tail, set()).add(ag.id)

    text_digits = raw.translate(_DIGIT_MAP)
    matched_phone_ids = set()
    for m in re.finditer(r"\d{8,15}", text_digits):
        tail = _phone_tail(m.group(0))
        if tail and tail in phone_to_agents:
            matched_phone_ids.update(phone_to_agents[tail])
    if len(matched_phone_ids) == 1:
        return agent_by_id[next(iter(matched_phone_ids))]

    # 2. Full display_name, account_code, or username match (longest display_name first)
    norm_text = _normalize_match_text(raw)
    if matched_phone_ids:
        candidate_agents = [agent_by_id[aid] for aid in matched_phone_ids if aid in agent_by_id]
    else:
        candidate_agents = agents

    for ag in sorted(candidate_agents, key=lambda a: len(a.display_name or ""), reverse=True):
        disp = _normalize_match_text(ag.display_name)
        if disp and _contains_token_phrase(norm_text, disp):
            return ag
    for ag in candidate_agents:
        code = (ag.account_code or "").strip().casefold()
        if code and _contains_token_phrase(norm_text, code):
            return ag
    for ag in candidate_agents:
        uname = _normalize_match_text(ag.username)
        if len(uname) >= 3 and _contains_token_phrase(norm_text, uname):
            return ag

    # 3. Unambiguous single first-name / distinctive token match
    first_token_hits = []
    for ag in candidate_agents:
        tokens = [t for t in _normalize_match_text(ag.display_name).split() if len(t) >= 3]
        if any(_contains_token_phrase(norm_text, tok) for tok in tokens[:2]):
            first_token_hits.append(ag)
    if len(first_token_hits) == 1:
        return first_token_hits[0]
    return agent_by_id[next(iter(matched_phone_ids))] if len(matched_phone_ids) == 1 else None


def _parse_posted_at(raw_value):
    if not raw_value:
        return None
    if isinstance(raw_value, datetime):
        return raw_value if raw_value.tzinfo else raw_value.replace(tzinfo=timezone.utc)
    if isinstance(raw_value, (int, float)) and not isinstance(raw_value, bool):
        try:
            return datetime.fromtimestamp(float(raw_value), tz=timezone.utc)
        except (OSError, OverflowError, ValueError):
            return None
    text = str(raw_value).strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _resolve_facebook_post_id(url, scraped):
    raw_id = str((scraped or {}).get("post_id") or "").strip()
    if raw_id:
        return raw_id[:80]
    try:
        q = dict(parse_qsl(urlsplit(url or "").query))
        for k in ("story_fbid", "fbid", "v"):
            if q.get(k):
                return str(q[k])[:80]
    except ValueError:
        pass
    digest = hashlib.sha256((url or "").encode("utf-8")).hexdigest()[:24]
    return f"url_{digest}"


def upsert_facebook_post(url, scraped):
    """Insert or update a FacebookPost row from a Bright Data scrape result."""
    post_id = _resolve_facebook_post_id(url, scraped)
    raw_post_text = str((scraped or {}).get("content") or "")
    gallery_urls = [str(u).strip() for u in ((scraped or {}).get("attachment_urls") or []) if str(u or "").strip()]
    thumbnail_url = str((scraped or {}).get("thumbnail_url") or (gallery_urls[0] if gallery_urls else "")).strip()
    property_ref_id = extract_property_ref_id(raw_post_text)
    agent = match_agent_for_post_text(raw_post_text)
    try:
        engagement_score = max(0, int((scraped or {}).get("engagement_score") or 0))
    except (TypeError, ValueError):
        engagement_score = 0
    posted_at = _parse_posted_at((scraped or {}).get("date_posted"))
    canonical_url = (url or str((scraped or {}).get("url") or "")).strip()[:2048]
    url_digest = hashlib.sha256(canonical_url.encode("utf-8")).hexdigest() if canonical_url else ""
    now = utcnow()

    row = db.session.get(FacebookPost, post_id)
    if row is None:
        row = FacebookPost(
            post_id=post_id,
            property_ref_id=property_ref_id,
            attributed_agent_id=agent.id if agent else None,
            raw_post_text=raw_post_text,
            thumbnail_url=thumbnail_url,
            engagement_score=engagement_score,
            posted_at=posted_at,
            last_scraped_at=now,
            post_url=canonical_url,
            url_hash=url_digest,
            gallery_urls=gallery_urls,
        )
        db.session.add(row)
    else:
        row.property_ref_id = property_ref_id
        if agent is not None:
            row.attributed_agent_id = agent.id
        row.raw_post_text = raw_post_text
        if thumbnail_url:
            row.thumbnail_url = thumbnail_url
        row.engagement_score = engagement_score
        if posted_at is not None:
            row.posted_at = posted_at
        row.last_scraped_at = now
        if canonical_url:
            row.post_url = canonical_url
            row.url_hash = url_digest
        if gallery_urls:
            row.gallery_urls = gallery_urls
    db.session.flush()
    return row


def queue_message(message):
    now = utcnow()
    meta = getattr(message, "meta", None) if isinstance(getattr(message, "meta", None), dict) else {}
    context_set = {str(u).strip() for u in (meta.get("context_links") or []) if str(u or "").strip()}
    context_body = str(meta.get("context_body") or "").strip()
    context_title = str(meta.get("context_title") or "").strip()
    ctx_ids = []
    if context_body:
        ctx_ids = extract_all_property_ids(context_body) or extract_all_property_ids(context_title)

    for url in message_urls(message):
        digest = hashlib.sha256(url.encode("utf-8")).hexdigest()
        row = db.session.get(LinkPreviewCache, digest)
        if url in context_set and _is_facebook_post_url(url) and context_body and ctx_ids:
            if row is not None and row.state == "ready" and row.property_codes:
                continue
            combined_ctx = "\n".join(x for x in (context_title, context_body) if x)
            parsed = parse_link_content(url, context_body, meta={"title": context_title} if context_title else None)
            codes = extract_property_codes(combined_ctx) or ctx_ids
            parsed["property_codes"] = codes[:10]
            if context_title and not parsed.get("title"):
                parsed["title"] = context_title[:300]
            if row is None:
                try:
                    with db.session.begin_nested():
                        db.session.add(
                            LinkPreviewCache(
                                url_hash=digest,
                                url=url,
                                state="ready",
                                domain=(parsed.get("domain") or "")[:255],
                                title=(parsed.get("title") or "")[:300],
                                description=(parsed.get("description") or "")[:600],
                                property_codes=parsed["property_codes"],
                                updated_at=now,
                                attempts=0,
                                next_attempt_at=None,
                                last_error="",
                            )
                        )
                        db.session.flush()
                except IntegrityError:
                    continue
            else:
                _apply_preview_result(digest, url, parsed)
            continue

        if row is None:
            try:
                with db.session.begin_nested():
                    db.session.add(LinkPreviewCache(url_hash=digest, url=url, state="pending", updated_at=now))
                    db.session.flush()
            except IntegrityError:
                continue
        elif row.state == "processing":
            continue
        elif now - row.updated_at >= (FAILURE_TTL if row.state == "failed" else PREVIEW_TTL):
            row.state, row.updated_at = "pending", now
            row.attempts, row.next_attempt_at, row.last_error = 0, None, ""


class _MetadataParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.meta = {}
        self.title_parts = []
        self.in_title = False
        self.text_parts = []
        self.text_size = 0

    def handle_starttag(self, tag, attrs):
        values = {k.lower(): v or "" for k, v in attrs if k}
        if tag.lower() == "title":
            self.in_title = True
        if tag.lower() == "meta":
            key = (values.get("property") or values.get("name") or "").lower()
            content = values.get("content", "").strip()
            if key and content and key in {
                "og:title", "og:description", "og:image", "twitter:title", "twitter:description", "twitter:image",
                "description",
            }:
                self.meta.setdefault(key, content)

    def handle_endtag(self, tag):
        if tag.lower() == "title":
            self.in_title = False

    def handle_data(self, data):
        if self.in_title:
            self.title_parts.append(data)
        if self.text_size < 100_000:
            part = data[:100_000 - self.text_size]
            self.text_parts.append(part)
            self.text_size += len(part)


def _public_destination(url):
    parts = urlsplit(url)
    if parts.scheme.lower() != "https" or not parts.hostname or parts.username is not None or parts.password is not None:
        raise ValueError("Only public HTTPS URLs are supported.")
    if parts.port not in (None, 443):
        raise ValueError("Non-standard ports are not supported.")
    try:
        hostname = parts.hostname.encode("idna").decode("ascii").lower()
    except UnicodeError as exc:
        raise ValueError("Invalid host name.") from exc
    if hostname in ("localhost",) or hostname.endswith((".localhost", ".local", ".internal")):
        raise ValueError("Local hosts are not supported.")
    try:
        literal = ipaddress.ip_address(hostname)
        addresses = [literal]
    except ValueError:
        try:
            addresses = [ipaddress.ip_address(record[4][0]) for record in
                         socket.getaddrinfo(hostname, 443, type=socket.SOCK_STREAM)]
        except (OSError, socket.gaierror) as exc:
            raise ValueError("Host could not be resolved.") from exc
    if not addresses or any(not address.is_global for address in addresses):
        raise ValueError("Host does not resolve exclusively to public addresses.")
    target = urlunsplit(("", "", parts.path or "/", parts.query, ""))
    return hostname, addresses, target


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, host, ip, timeout):
        super().__init__(host, 443, timeout=timeout, context=ssl.create_default_context())
        self.pinned_ip = str(ip)

    def connect(self):
        raw = socket.create_connection((self.pinned_ip, self.port), self.timeout)
        self.sock = self._context.wrap_socket(raw, server_hostname=self.host)


def _fetch_pinned_https(url, *, accept, max_bytes, timeout=4):
    current = url
    deadline = time.monotonic() + timeout
    for redirect in range(MAX_REDIRECTS + 1):
        host, addresses, target = _public_destination(current)
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("The preview request exceeded its time limit.")
        conn = _PinnedHTTPSConnection(host, addresses[0], remaining)
        try:
            conn.request("GET", target, headers={
                "Host": f"[{host}]" if ":" in host else host,
                "User-Agent": "MMCRM-LinkPreview/1.0",
                "Accept": accept,
                "Accept-Encoding": "identity",
                "Connection": "close",
            })
            response = conn.getresponse()
            if response.status in (301, 302, 303, 307, 308):
                location = response.getheader("Location")
                if not location or redirect == MAX_REDIRECTS:
                    raise ValueError("Too many or invalid redirects.")
                current = urljoin(current, location)
                continue
            if response.status < 200 or response.status >= 300:
                raise ValueError("The page did not return a successful response.")
            if response.getheader("Content-Encoding", "identity").lower() not in ("", "identity"):
                raise ValueError("Compressed responses are not supported.")
            size = response.getheader("Content-Length")
            if size and int(size) > max_bytes:
                raise ValueError("The response exceeds the preview size limit.")
            content_type = response.getheader("Content-Type", "").split(";", 1)[0].strip().lower()
            chunks, total = [], 0
            while True:
                is_closed = getattr(response, "isclosed", None)
                if callable(is_closed) and is_closed():
                    break
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("The preview request exceeded its time limit.")
                sock = getattr(conn, "sock", None)
                if sock is not None:
                    sock.settimeout(remaining)
                chunk = response.read1(min(65536, max_bytes + 1 - total))
                if not chunk:
                    break
                chunks.append(chunk)
                total += len(chunk)
                if total > max_bytes:
                    raise ValueError("The response exceeds the preview size limit.")
            body = b"".join(chunks)
            if total > max_bytes:
                raise ValueError("The response exceeds the preview size limit.")
            return current, content_type, body
        finally:
            conn.close()
    raise ValueError("Too many redirects.")


def _fetch(url, *, accept, max_bytes, timeout=4):
    return _fetch_pinned_https(url, accept=accept, max_bytes=max_bytes, timeout=timeout)


def _validated_image_bytes(mime, body):
    allowed = {
        "image/jpeg": body.startswith(b"\xff\xd8\xff"),
        "image/png": body.startswith(b"\x89PNG\r\n\x1a\n"),
        "image/webp": body[:4] == b"RIFF" and body[8:12] == b"WEBP",
    }
    if allowed.get(mime, False):
        return body, mime
    if body.startswith(b"\xff\xd8\xff"):
        return body, "image/jpeg"
    if body.startswith(b"\x89PNG\r\n\x1a\n"):
        return body, "image/png"
    if body[:4] == b"RIFF" and body[8:12] == b"WEBP":
        return body, "image/webp"
    return b"", ""


def _image(url):
    if not url:
        return b"", ""
    try:
        _, mime, body = _fetch(url, accept="image/jpeg,image/png,image/webp", max_bytes=MAX_IMAGE_BYTES)
    except (OSError, ValueError, ssl.SSLError, http.client.HTTPException):
        return b"", ""
    allowed = {
        "image/jpeg": body.startswith(b"\xff\xd8\xff"),
        "image/png": body.startswith(b"\x89PNG\r\n\x1a\n"),
        "image/webp": body[:4] == b"RIFF" and body[8:12] == b"WEBP",
    }
    return (body, mime) if allowed.get(mime, False) else (b"", "")


def fetch_public_image_bytes(url, *, max_bytes=MAX_SCRAPED_IMAGE_BYTES, timeout=6):
    """Safely fetch a public HTTPS scraped post image without invoking HTML _fetch."""
    if not url:
        return b"", ""
    try:
        _, mime, body = _fetch_pinned_https(
            url,
            accept="image/jpeg,image/png,image/webp",
            max_bytes=max_bytes,
            timeout=timeout,
        )
    except (OSError, ValueError, ssl.SSLError, http.client.HTTPException):
        return b"", ""
    return _validated_image_bytes(mime, body)


def parse_link_content(url, content, *, meta=None):
    """Parse already-scraped text content (e.g. from Bright Data) without making outbound HTTP requests."""
    raw_content = content if isinstance(content, str) else ("" if content is None else str(content))
    clean_content = raw_content.strip()
    meta_dict = meta if isinstance(meta, dict) else {}
    author = str(meta_dict.get("user_username_raw") or "").strip()
    first_line = next((ln.strip() for ln in clean_content.splitlines() if ln.strip()), "")
    if author and first_line and author.lower() not in first_line.lower():
        title = f"{author} — {first_line}"[:300]
    else:
        title = (first_line or author)[:300]
    description = clean_content[:600]
    codes = extract_property_codes(clean_content)
    domain = (urlsplit(url).hostname or "")[:255]
    has_media = bool(meta_dict.get("thumbnail_url") or meta_dict.get("attachment_urls"))
    state = "ready" if (title or description or codes or has_media) else "unavailable"
    result = {
        "state": state,
        "title": title,
        "description": description,
        "domain": domain,
        "image_data": None,
        "image_mime": "",
        "property_codes": codes,
    }
    if meta_dict:
        result["scraped_meta"] = {
            "url": meta_dict.get("url") or url,
            "post_id": meta_dict.get("post_id"),
            "date_posted": meta_dict.get("date_posted"),
            "user_username_raw": meta_dict.get("user_username_raw"),
            "attachment_urls": list(meta_dict.get("attachment_urls") or []),
        }
    return result


def analyze_url(url, *, content=None, meta=None):
    """Analyze a URL by scraping it (default) or directly parsing supplied scraped `content`."""
    if content is not None:
        return parse_link_content(url, content, meta=meta)
    final_url, mime, body = _fetch(url, accept="text/html,application/xhtml+xml", max_bytes=MAX_PAGE_BYTES)
    if mime not in ("text/html", "application/xhtml+xml"):
        raise ValueError("The destination is not an HTML page.")
    text = body.decode("utf-8", errors="replace")
    parser = _MetadataParser()
    parser.feed(text)
    meta_tags = parser.meta
    title = (meta_tags.get("og:title") or meta_tags.get("twitter:title") or " ".join(parser.title_parts)).strip()[:300]
    description = (meta_tags.get("og:description") or meta_tags.get("twitter:description") or meta_tags.get("description") or "").strip()[:600]
    image_url = meta_tags.get("og:image") or meta_tags.get("twitter:image") or ""
    image_url = urljoin(final_url, image_url) if image_url else ""
    image_data, image_mime = _image(image_url)
    codes = extract_property_codes(text)
    domain = (urlsplit(final_url).hostname or "")[:255]
    state = "ready" if title or description or image_data else "unavailable"
    return {"state": state, "title": title, "description": description, "domain": domain,
            "image_data": image_data or None, "image_mime": image_mime, "property_codes": codes}


def resolve_property_reference(actor, code):
    """Return only property and inventory information the current account may see."""
    from . import properties as pr

    unavailable = {"code": code, "available": False, "details_available": False}
    property_row = CentralProperty.query.filter_by(code=code).first()
    if property_row and property_row.status != "deleted":
        if not pr.visible_to(actor, property_row):
            return unavailable
        account = UserAccount.query.filter_by(account_code=property_row.created_by_code).first()
        hq = Inventory.query.filter_by(code=pr.CENTRAL).first()
        owner_name = account.display_name if account else "Unknown account"
        details_allowed = actor.role == "owner" or property_row.created_by_code == actor.account_code or bool(
            account and account.role == "owner")
        result = {
            "code": code,
            "available": True,
            "details_available": details_allowed,
            "user": owner_name,
            "user_is_current": bool(account and account.id == actor.id),
            "inventory": hq.name if hq else "HQ Inventory",
            "href": f"#workspace/{code}" if details_allowed else None,
            "image_url": None,
        }
        if details_allowed:
            serialized = pr.serialize_property(property_row, actor, detail=True)
            result["details"] = {key: serialized[key] for key in (
                "title", "address", "city", "property_type", "price", "currency", "bedrooms", "bathrooms",
                "area", "area_unit", "availability", "description",
            ) if serialized.get(key) not in (None, "")}
            image = next((media for media in serialized.get("media", []) if media["kind"] == "image"), None)
            result["image_url"] = f"/api/media/{image['id']}" if image else None
        return result

    entry = InventoryEntry.query.filter_by(code=code, status="active").first()
    if not entry or (actor.role != "owner" and entry.account_id != actor.id):
        return unavailable
    inventory = db.session.get(Inventory, entry.inventory_id)
    account = db.session.get(UserAccount, entry.account_id)
    if inventory is None or account is None:
        return unavailable

    linked = db.session.get(CentralProperty, entry.central_property_id) if entry.central_property_id else None
    if linked and (linked.status == "deleted" or not pr.visible_to(actor, linked)):
        return unavailable
    linked_owner = UserAccount.query.filter_by(account_code=linked.created_by_code).first() if linked else None
    details_allowed = (actor.role == "owner" or entry.account_id == actor.id)
    if linked:
        details_allowed = details_allowed and (
            actor.role == "owner" or linked.created_by_code == actor.account_code or bool(linked_owner and linked_owner.role == "owner")
        )
    result = {
        "code": code,
        "available": True,
        "details_available": details_allowed,
        "user": account.display_name,
        "user_is_current": account.id == actor.id,
        "inventory": inventory.name,
        "href": f"#inventories/{inventory.code}/{code}" if details_allowed else None,
        "image_url": None,
    }
    if details_allowed:
        if linked:
            serialized = pr.serialize_property(linked, actor, detail=True)
            result["details"] = {key: serialized[key] for key in (
                "title", "address", "city", "property_type", "price", "currency", "bedrooms", "bathrooms",
                "area", "area_unit", "availability", "description",
            ) if serialized.get(key) not in (None, "")}
            image = next((media for media in serialized.get("media", []) if media["kind"] == "image"), None)
            result["image_url"] = f"/api/media/{image['id']}" if image else None
            result["details"].update({key: value for key, value in (entry.overrides or {}).items() if value not in (None, "")})
        else:
            priv = entry.private_fields or {}
            details = {"title": entry.title or code, **priv, **(entry.overrides or {})}
            for src, dst in (("City", "city"), ("Address", "address"), ("Price", "price")):
                if dst not in details and priv.get(src) not in (None, ""):
                    details[dst] = priv[src]
            result["details"] = details
            result["image_url"] = None
    return result


def _resolve_facebook_short_url(url):
    """Resolve fb.me / l.facebook.com redirect shortlinks to canonical facebook.com URLs for Bright Data."""
    host = (urlsplit(url).hostname or "").lower()
    if host not in ("fb.me", "l.facebook.com", "lm.facebook.com"):
        return url
    try:
        import requests
        resp = requests.head(
            url,
            allow_redirects=True,
            timeout=(4, 10),
            headers={"User-Agent": "Mozilla/5.0 (compatible; CoreCRM/1.0)"},
        )
        final_url = str(resp.url or "").strip()
        if final_url and final_url.startswith(("http://", "https://")):
            return final_url
    except Exception:
        pass
    return url


def _is_facebook_post_url(url):
    from .leads import normalize_facebook_url

    if normalize_facebook_url(url) is not None:
        return True
    try:
        host = (urlsplit(url).hostname or "").lower()
    except ValueError:
        return False
    return host in ("fb.me", "l.facebook.com", "lm.facebook.com")


def _apply_preview_result(digest, url, result):
    row = db.session.get(LinkPreviewCache, digest)
    if row is None:
        return
    row.state = result["state"]
    row.domain = (result.get("domain") or "")[:255]
    row.title = (result.get("title") or "")[:300]
    row.description = (result.get("description") or "")[:600]
    row.image_data, row.image_mime = result.get("image_data"), result.get("image_mime") or ""
    row.property_codes, row.updated_at = result.get("property_codes") or [], utcnow()
    row.attempts, row.next_attempt_at, row.last_error = 0, None, ""


def _mark_preview_failed(digest, *, reason="", now_dt=None):
    row = db.session.get(LinkPreviewCache, digest)
    if row is not None:
        row.state, row.updated_at = "failed", (now_dt or utcnow())
        if reason:
            row.last_error = str(reason)[:300]


def _mark_scrape_retry_or_failed(digest, url, reason, now_dt):
    from . import agents_data

    row = db.session.get(LinkPreviewCache, digest)
    if row is None:
        return
    attempts = int(row.attempts or 0) + 1
    row.attempts = attempts
    row.state = "failed"
    row.last_error = str(reason or "Facebook post scrape failed")[:300]
    row.updated_at = now_dt
    exhausted = attempts >= SCRAPE_MAX_ATTEMPTS
    if not exhausted:
        delay = SCRAPE_BACKOFF_SECONDS[min(attempts - 1, len(SCRAPE_BACKOFF_SECONDS) - 1)]
        row.next_attempt_at = now_dt + timedelta(seconds=delay)
    else:
        row.next_attempt_at = None
    agents_data.record_scrape_failure(url, digest, reason=row.last_error, exhausted=exhausted, now_dt=now_dt)


def process_pending(limit=10):
    from . import agents_data
    from .integrations import brightdata

    now = utcnow()
    LinkPreviewCache.query.filter(
        LinkPreviewCache.state == "processing",
        LinkPreviewCache.updated_at < now - PROCESSING_TTL,
    ).update({"state": "pending", "updated_at": now}, synchronize_session=False)
    db.session.commit()
    rows = (
        LinkPreviewCache.query.filter(
            or_(
                (LinkPreviewCache.state == "pending")
                & ((LinkPreviewCache.next_attempt_at.is_(None)) | (LinkPreviewCache.next_attempt_at <= now)),
                (LinkPreviewCache.state == "failed")
                & (LinkPreviewCache.attempts < SCRAPE_MAX_ATTEMPTS)
                & (LinkPreviewCache.next_attempt_at.isnot(None))
                & (LinkPreviewCache.next_attempt_at <= now),
            )
        )
        .order_by(LinkPreviewCache.updated_at)
        .with_for_update(skip_locked=True)
        .limit(max(1, limit))
        .all()
    )
    if not rows:
        return 0
    queued = [(row.url_hash, row.url) for row in rows]
    for row in rows:
        row.state, row.updated_at = "processing", now
    db.session.commit()

    bd_enabled = brightdata.is_configured()
    bd_url_map = {}
    if bd_enabled:
        for _, url in queued:
            if _is_facebook_post_url(url):
                bd_url_map[url] = _resolve_facebook_short_url(url)
    bd_scrape_targets = list(dict.fromkeys(bd_url_map.values()))
    bd_results = brightdata.scrape_urls(bd_scrape_targets) if bd_scrape_targets else {}

    completed = 0
    for digest, url in queued:
        try:
            if url in bd_url_map:
                resolved_url = bd_url_map[url]
                scraped = bd_results.get(resolved_url) or bd_results.get(url)
                if scraped and scraped.get("ok"):
                    result = analyze_url(url, content=scraped.get("content", ""), meta=scraped)
                    has_any_content = bool(
                        str(scraped.get("content") or "").strip()
                        or scraped.get("thumbnail_url")
                        or scraped.get("attachment_urls")
                        or result.get("property_codes")
                    )
                    if not has_any_content and result.get("state") == "unavailable":
                        _apply_preview_result(digest, url, result)
                        agents_data.resolve_scrape_failure(digest, backfilled_count=0, now_dt=utcnow())
                    else:
                        fb_post = upsert_facebook_post(url, scraped)
                        from . import messaging as ms

                        ms.reconcile_post_agent_attribution(url, fb_post)
                        if not result.get("image_data") and fb_post.thumbnail_url:
                            img_data, img_mime = fetch_public_image_bytes(fb_post.thumbnail_url)
                            if img_data:
                                result["image_data"], result["image_mime"] = img_data, img_mime
                                if result["state"] == "unavailable":
                                    result["state"] = "ready"
                        _apply_preview_result(digest, url, result)
                        backfilled = agents_data.backfill_inquiries_for_url(url, url_hash=digest)
                        agents_data.resolve_scrape_failure(digest, backfilled_count=backfilled, now_dt=utcnow())
                elif scraped is not None:
                    scrape_err = str(scraped.get("error") or "brightdata_no_result")[:300]
                    _LOG.info(
                        "Bright Data scrape found nothing for %s (%s); cancelling.",
                        urlsplit(url).hostname or "unknown host",
                        scrape_err,
                    )
                    row = db.session.get(LinkPreviewCache, digest)
                    if row is not None:
                        row.state = "failed"
                        row.property_codes = []
                        row.attempts = 0
                        row.next_attempt_at = None
                        row.last_error = scrape_err
                        row.updated_at = utcnow()
                    agents_data.resolve_scrape_failure(digest, backfilled_count=0, now_dt=utcnow())
                else:
                    scrape_err = "brightdata_no_result"
                    _LOG.info(
                        "Bright Data scrape unavailable for %s (%s); queuing bounded retry.",
                        urlsplit(url).hostname or "unknown host",
                        scrape_err,
                    )
                    _mark_scrape_retry_or_failed(digest, url, scrape_err, utcnow())
            else:
                with _FETCH_LIMIT:
                    result = analyze_url(url)
                _apply_preview_result(digest, url, result)
        except (OSError, ValueError, ssl.SSLError, http.client.HTTPException) as exc:
            _mark_preview_failed(digest, reason=exc.__class__.__name__)
            _LOG.info("WhatsApp link preview unavailable for %s (%s)", urlsplit(url).hostname or "unknown host",
                      exc.__class__.__name__)
        except Exception:
            _mark_preview_failed(digest, reason="unexpected_error")
            current_app.logger.exception("Unexpected WhatsApp link analysis failure.")
        db.session.commit()
        completed += 1
    return completed
