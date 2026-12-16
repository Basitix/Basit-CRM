"""Bright Data Datasets v3 scraper client for Facebook posts (sync/async 202 + token failover)."""
import hashlib
import json
import logging
import os
import re
import threading
import time
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from flask import has_app_context
import requests

logger = logging.getLogger(__name__)

SECRET_NAME_TOKENS = "brightdata_tokens"
SETTING_NAME_DATASET_ID = "brightdata_dataset_id"

DEFAULT_DATASET_ID = "gd_lyclm1571iy3mv57zw"
DEFAULT_BASE_URL = "https://api.brightdata.com"
FAILOVER_STATUSES = {401, 402, 403, 429}
QUOTA_ERROR_KEYWORDS = ("quota", "limit", "credit", "unauthorized", "forbidden", "insufficient", "token", "expired")

_COOLDOWN_LOCK = threading.Lock()
_TOKEN_COOLDOWNS: dict[str, float] = {}


def _env_float(name: str, default: float, minimum: float = 0.0) -> float:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return max(minimum, float(raw))
    except ValueError:
        return default


def _env_int(name: str, default: int, minimum: int = 1) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return max(minimum, int(raw))
    except ValueError:
        return default


def parse_token_input(raw: Any) -> list[str]:
    """Parse newline-, comma-, semicolon-, or space-separated tokens while preserving order and uniqueness."""
    if raw is None:
        return []
    parts = raw if isinstance(raw, (list, tuple)) else re.split(r"[\s,;]+", str(raw))
    tokens: list[str] = []
    for part in parts:
        tok = str(part or "").strip()
        if tok and tok not in tokens:
            tokens.append(tok)
    return tokens


def _load_tokens() -> tuple[list[str], str]:
    """Resolve tokens from encrypted CRM storage first, then environment variables."""
    if has_app_context():
        from .. import secrets_store as vault

        saved = vault.get_secret(SECRET_NAME_TOKENS)
        saved_tokens = parse_token_input(saved)
        if saved_tokens:
            return saved_tokens, "database"

    env_raw = (
        os.environ.get("BRIGHTDATA_TOKENS")
        or os.environ.get("BRIGHTDATA_API_TOKEN")
        or os.environ.get("BRIGHTDATA_TOKEN")
        or ""
    )
    env_tokens = parse_token_input(env_raw)
    if env_tokens:
        return env_tokens, "env"
    return [], "none"


def _parse_tokens() -> list[str]:
    tokens, _ = _load_tokens()
    return tokens


def config() -> dict[str, Any]:
    """Read Bright Data configuration and ordered token list from CRM secrets or environment."""
    tokens, token_source = _load_tokens()
    saved_dataset = ""
    if has_app_context():
        from .. import services

        saved_dataset = str(services.get_setting(SETTING_NAME_DATASET_ID, "") or "").strip()
    dataset_id = (
        saved_dataset
        or (os.environ.get("BRIGHTDATA_DATASET_ID") or DEFAULT_DATASET_ID).strip()
        or DEFAULT_DATASET_ID
    )
    return {
        "tokens": tokens,
        "token_source": token_source,
        "dataset_id": dataset_id,
        "base_url": (os.environ.get("BRIGHTDATA_API_BASE_URL") or DEFAULT_BASE_URL).strip().rstrip("/") or DEFAULT_BASE_URL,
        "timeout_seconds": _env_float("BRIGHTDATA_TIMEOUT_SECONDS", 75.0, minimum=1.0),
        "poll_timeout_seconds": _env_float("BRIGHTDATA_POLL_TIMEOUT_SECONDS", 120.0, minimum=1.0),
        "poll_interval_seconds": _env_float("BRIGHTDATA_POLL_INTERVAL_SECONDS", 3.0, minimum=0.0),
        "max_poll_attempts": _env_int("BRIGHTDATA_MAX_POLL_ATTEMPTS", 30, minimum=1),
        "token_cooldown_seconds": _env_float("BRIGHTDATA_TOKEN_COOLDOWN_SECONDS", 300.0, minimum=0.0),
    }


def is_configured(cfg: dict[str, Any] | None = None) -> bool:
    return bool((cfg or config()).get("tokens"))


def _mask_token(token: str) -> str:
    n = len(token)
    if n <= 4:
        return "****"
    if n <= 10:
        return f"{token[:2]}{'*' * (n - 4)}{token[-2:]}"
    return f"{token[:4]}...{token[-4:]}"


def public_summary(cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    """Return non-secret status and masked token previews for Developer Settings."""
    cfg = cfg or config()
    tokens = cfg.get("tokens") or []
    now = time.monotonic()
    token_views = []
    with _COOLDOWN_LOCK:
        for idx, tok in enumerate(tokens):
            fp = _token_fingerprint(tok)
            until = _TOKEN_COOLDOWNS.get(fp, 0.0)
            rem = max(0, int(round(until - now))) if until > now else 0
            token_views.append({
                "index": idx,
                "masked": _mask_token(tok),
                "in_cooldown": rem > 0,
                "cooldown_remaining_seconds": rem,
            })
    return {
        "configured": bool(tokens),
        "source": cfg.get("token_source") or "none",
        "token_count": len(tokens),
        "tokens": token_views,
        "dataset_id": cfg.get("dataset_id") or DEFAULT_DATASET_ID,
    }


def save_tokens(tokens: list[str]) -> dict[str, Any]:
    """Encrypt and store ordered Bright Data API tokens in CRM settings, clearing stale cooldowns."""
    from .. import secrets_store as vault
    from ..extensions import db

    cleaned = parse_token_input(tokens)
    if cleaned:
        vault.set_secret(SECRET_NAME_TOKENS, "\n".join(cleaned))
    else:
        vault.delete_secret(SECRET_NAME_TOKENS)
    db.session.flush()
    reset_token_cooldowns()
    return public_summary()


def remove_saved_token(index: int) -> dict[str, Any]:
    """Remove a single token by 0-based index from encrypted CRM storage."""
    from .. import secrets_store as vault

    saved = parse_token_input(vault.get_secret(SECRET_NAME_TOKENS))
    if index < 0 or index >= len(saved):
        raise IndexError("Token index out of range.")
    del saved[index]
    return save_tokens(saved)


def reset_token_cooldowns() -> None:
    """Clear remembered token cooldown timestamps (primarily for tests)."""
    with _COOLDOWN_LOCK:
        _TOKEN_COOLDOWNS.clear()


def _token_fingerprint(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()[:16]


def _ordered_token_candidates(tokens: list[str]) -> list[tuple[int, str]]:
    """Return healthy tokens in configured order first, then any cooled-down tokens."""
    now = time.monotonic()
    healthy: list[tuple[int, str]] = []
    cooled: list[tuple[int, str]] = []
    with _COOLDOWN_LOCK:
        for idx, token in enumerate(tokens):
            fp = _token_fingerprint(token)
            until = _TOKEN_COOLDOWNS.get(fp, 0.0)
            if until > now:
                cooled.append((idx, token))
            else:
                _TOKEN_COOLDOWNS.pop(fp, None)
                healthy.append((idx, token))
    return healthy + cooled


def _mark_token_failed(token: str, cooldown_seconds: float) -> None:
    if cooldown_seconds <= 0:
        return
    fp = _token_fingerprint(token)
    with _COOLDOWN_LOCK:
        _TOKEN_COOLDOWNS[fp] = time.monotonic() + cooldown_seconds


def _request(method: str, url: str, **kwargs):  # isolated wrapper for test monkeypatching
    return requests.request(method, url, **kwargs)


class _TokenFailure(Exception):
    """Raised when an API attempt indicates the active token or upstream failed and failover should run."""


def _is_token_failover_error(status_code: int, body: Any) -> bool:
    if status_code in FAILOVER_STATUSES or status_code >= 500:
        return True
    if status_code >= 400 and body is not None:
        text = (
            body.get("error") or body.get("message") or body.get("detail") or ""
            if isinstance(body, dict)
            else str(body)
        ).lower()
        return any(kw in text for kw in QUOTA_ERROR_KEYWORDS)
    return False


def _parse_response_json(resp) -> Any:
    try:
        return resp.json()
    except ValueError:
        raw_text = (getattr(resp, "text", None) or "").strip()
        if not raw_text:
            return []
        # Fallback for NDJSON responses returned cleanly by snapshot downloads
        rows = []
        for line in raw_text.splitlines():
            line = line.strip()
            if not line:
                continue
            rows.append(json.loads(line))
        return rows


def _normalize_result_list(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, dict):
        if isinstance(payload.get("data"), list):
            return [x for x in payload["data"] if isinstance(x, dict)]
        if isinstance(payload.get("results"), list):
            return [x for x in payload["results"] if isinstance(x, dict)]
        return [payload]
    if isinstance(payload, list):
        return [x for x in payload if isinstance(x, dict)]
    return []


def _canonical_match_key(url: str) -> str:
    try:
        parts = urlsplit((url or "").strip())
        path = parts.path.rstrip("/") or "/"
        query = urlencode(sorted(parse_qsl(parts.query)))
        return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), path, query, ""))
    except ValueError:
        return (url or "").strip()


def _poll_and_download_snapshot(snapshot_id: str, token: str, token_index: int, cfg: dict[str, Any]) -> list[dict[str, Any]]:
    base_url = cfg["base_url"]
    headers = {"Authorization": f"Bearer {token}"}
    timeout = (min(5.0, cfg["timeout_seconds"]), cfg["timeout_seconds"])
    deadline = time.monotonic() + cfg["poll_timeout_seconds"]
    progress_url = f"{base_url}/datasets/v3/progress/{snapshot_id}"
    snapshot_url = f"{base_url}/datasets/v3/snapshot/{snapshot_id}"

    for attempt in range(cfg["max_poll_attempts"]):
        if time.monotonic() >= deadline:
            raise _TokenFailure(f"Snapshot {snapshot_id} polling timed out.")

        try:
            prog_resp = _request("GET", progress_url, headers=headers, timeout=timeout)
        except requests.RequestException as exc:
            raise _TokenFailure(f"Progress network error on token_index={token_index}: {exc.__class__.__name__}") from exc

        try:
            prog_data = _parse_response_json(prog_resp) if getattr(prog_resp, "content", b"") or getattr(prog_resp, "text", "") else {}
        except ValueError as exc:
            raise _TokenFailure(f"Invalid JSON from progress endpoint on token_index={token_index}") from exc

        if prog_resp.status_code >= 400:
            if _is_token_failover_error(prog_resp.status_code, prog_data):
                raise _TokenFailure(f"Progress HTTP {prog_resp.status_code} on token_index={token_index}")
            raise RuntimeError(f"Bright Data progress HTTP {prog_resp.status_code}")

        status = str(prog_data.get("status") or "").strip().lower() if isinstance(prog_data, dict) else ""
        if status == "ready":
            try:
                snap_resp = _request(
                    "GET",
                    snapshot_url,
                    params={"format": "json"},
                    headers=headers,
                    timeout=timeout,
                )
            except requests.RequestException as exc:
                raise _TokenFailure(f"Snapshot download error on token_index={token_index}: {exc.__class__.__name__}") from exc

            if snap_resp.status_code == 202:
                # Snapshot finalizing -> keep polling while budget remains
                pass
            elif snap_resp.status_code >= 400:
                try:
                    snap_err = _parse_response_json(snap_resp)
                except ValueError:
                    snap_err = None
                if _is_token_failover_error(snap_resp.status_code, snap_err):
                    raise _TokenFailure(f"Snapshot HTTP {snap_resp.status_code} on token_index={token_index}")
                raise RuntimeError(f"Bright Data snapshot HTTP {snap_resp.status_code}")
            else:
                try:
                    snap_data = _parse_response_json(snap_resp)
                except ValueError as exc:
                    raise _TokenFailure(f"Invalid snapshot JSON on token_index={token_index}") from exc
                return _normalize_result_list(snap_data)
        elif status in ("failed", "canceled", "cancelled"):
            raise RuntimeError(f"Bright Data snapshot {snapshot_id} ended with status={status}")

        remaining = deadline - time.monotonic()
        if remaining <= 0 or attempt == cfg["max_poll_attempts"] - 1:
            break
        sleep_for = min(cfg["poll_interval_seconds"], remaining)
        if sleep_for > 0:
            time.sleep(sleep_for)

    raise _TokenFailure(f"Snapshot {snapshot_id} did not become ready before timeout.")


def _scrape_once_with_token(unique_urls: list[str], token: str, token_index: int, cfg: dict[str, Any]) -> list[dict[str, Any]]:
    url = f"{cfg['base_url']}/datasets/v3/scrape"
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }
    params = {
        "dataset_id": cfg["dataset_id"],
        "notify": "false",
        "include_errors": "true",
    }
    payload = {
        "input": [{"url": u} for u in unique_urls],
        "limit_per_input": None,
    }
    timeout = (min(5.0, cfg["timeout_seconds"]), cfg["timeout_seconds"])

    try:
        resp = _request("POST", url, params=params, headers=headers, json=payload, timeout=timeout)
    except requests.RequestException as exc:
        raise _TokenFailure(f"Scrape network error ({exc.__class__.__name__})") from exc

    try:
        data = _parse_response_json(resp)
    except ValueError as exc:
        raise _TokenFailure("Invalid JSON from Bright Data /scrape") from exc

    if resp.status_code == 202:
        snapshot_id = str(data.get("snapshot_id") or "").strip() if isinstance(data, dict) else ""
        if not snapshot_id:
            raise _TokenFailure("Bright Data 202 response missing snapshot_id")
        return _poll_and_download_snapshot(snapshot_id, token, token_index, cfg)

    if resp.status_code >= 400:
        if _is_token_failover_error(resp.status_code, data):
            raise _TokenFailure(f"HTTP {resp.status_code}")
        raise RuntimeError(f"Bright Data /scrape failed with HTTP {resp.status_code}")

    return _normalize_result_list(data)


def _to_nonneg_int(val: Any) -> int:
    if val is None or isinstance(val, bool):
        return 0
    try:
        return max(0, int(float(val)))
    except (TypeError, ValueError):
        return 0


def _compute_engagement_score(item: dict[str, Any]) -> int:
    """Compute likes + comments + shares from Bright Data Facebook post fields."""
    if item.get("likes") is not None:
        likes = _to_nonneg_int(item.get("likes"))
    elif isinstance(item.get("num_likes_type"), list):
        likes = sum(_to_nonneg_int(x.get("num")) for x in item["num_likes_type"] if isinstance(x, dict))
    else:
        likes = 0

    if item.get("num_comments") is not None:
        comments = _to_nonneg_int(item.get("num_comments"))
    elif item.get("comments_count") is not None:
        comments = _to_nonneg_int(item.get("comments_count"))
    elif isinstance(item.get("comments"), list):
        comments = len(item["comments"])
    else:
        comments = _to_nonneg_int(item.get("comments"))

    shares = _to_nonneg_int(
        item.get("num_shares") if item.get("num_shares") is not None else item.get("shares")
    )
    return likes + comments + shares


def _extract_attachment_urls(item: dict[str, Any]) -> list[str]:
    urls: list[str] = []
    for att in item.get("attachments") or []:
        if not isinstance(att, dict):
            continue
        candidate = str(att.get("url") or att.get("thumbnail_url") or "").strip()
        if candidate and candidate.startswith(("http://", "https://")) and candidate not in urls:
            urls.append(candidate)
    post_image = str(item.get("post_image") or "").strip()
    if post_image and post_image.startswith(("http://", "https://")) and post_image not in urls:
        urls.append(post_image)
    return urls


def _normalize_scraped_entry(item: dict[str, Any], matched_url: str) -> dict[str, Any]:
    err = item.get("error") or item.get("error_code")
    post_id = str(item.get("post_id") or item.get("shortcode") or "").strip() or None
    if err and not item.get("content"):
        return {
            "ok": False,
            "error": str(err)[:300],
            "url": str(item.get("url") or matched_url),
            "input_url": matched_url,
            "post_id": post_id,
            "date_posted": item.get("date_posted"),
            "user_username_raw": item.get("user_username_raw"),
            "content": "",
            "attachment_urls": [],
            "thumbnail_url": "",
            "engagement_score": 0,
        }
    raw_content = item.get("content")
    if raw_content is None:
        content = ""
    elif isinstance(raw_content, str):
        content = raw_content
    else:
        content = str(raw_content)

    attachment_urls = _extract_attachment_urls(item)
    return {
        "ok": True,
        "error": "",
        "url": str(item.get("url") or matched_url),
        "input_url": matched_url,
        "post_id": post_id,
        "date_posted": item.get("date_posted"),
        "user_username_raw": item.get("user_username_raw"),
        "content": content,
        "attachment_urls": attachment_urls,
        "thumbnail_url": attachment_urls[0] if attachment_urls else "",
        "engagement_score": _compute_engagement_score(item),
    }


def _map_results_by_url(unique_urls: list[str], raw_items: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    by_exact = {u: u for u in unique_urls}
    by_norm = {_canonical_match_key(u): u for u in unique_urls}
    mapped: dict[str, dict[str, Any]] = {}

    for idx, item in enumerate(raw_items):
        if not isinstance(item, dict):
            continue
        input_obj = item.get("input") if isinstance(item.get("input"), dict) else {}
        candidates = [
            str(input_obj.get("url") or "").strip(),
            str(item.get("url") or "").strip(),
        ]
        matched = None
        for cand in candidates:
            if not cand:
                continue
            if cand in by_exact:
                matched = by_exact[cand]
                break
            norm_cand = _canonical_match_key(cand)
            if norm_cand in by_norm:
                matched = by_norm[norm_cand]
                break
        if matched is None and len(raw_items) == len(unique_urls):
            matched = unique_urls[idx]
        if matched:
            mapped[matched] = _normalize_scraped_entry(item, matched)
    for u in unique_urls:
        if u not in mapped:
            mapped[u] = {
                "ok": False,
                "error": "brightdata_no_result",
                "url": u,
                "input_url": u,
                "post_id": None,
                "date_posted": None,
                "user_username_raw": None,
                "content": "",
                "attachment_urls": [],
                "thumbnail_url": "",
                "engagement_score": 0,
            }
    return mapped


def scrape_urls(urls: list[str], *, cfg: dict[str, Any] | None = None) -> dict[str, dict[str, Any]]:
    """
    Batch-scrape Facebook post URLs using Bright Data Datasets v3 with token failover and 202 polling.

    Returns a dict mapping each requested URL to its normalized scrape entry (never raises on external failure).
    """
    unique_urls = list(dict.fromkeys(str(u).strip() for u in (urls or []) if str(u or "").strip()))
    if not unique_urls:
        return {}

    cfg = cfg or config()
    tokens = cfg.get("tokens") or []
    if not tokens:
        logger.warning("Bright Data scrape skipped for %d URL(s): no tokens configured.", len(unique_urls))
        return {}

    candidates = _ordered_token_candidates(tokens)
    for token_index, token in candidates:
        try:
            raw_items = _scrape_once_with_token(unique_urls, token, token_index, cfg)
            return _map_results_by_url(unique_urls, raw_items)
        except _TokenFailure as exc:
            _mark_token_failed(token, cfg.get("token_cooldown_seconds", 300.0))
            logger.warning("Bright Data token index %d failed (%s); failing over.", token_index, exc)
            continue
        except Exception as exc:
            logger.warning("Bright Data scrape failed on token index %d (%s).", token_index, exc)
            return {}

    logger.error("Bright Data scrape failed across all %d configured token(s).", len(tokens))
    return {}
