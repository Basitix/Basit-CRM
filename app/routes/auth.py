from collections import defaultdict, deque
import threading
import time

from flask import Blueprint, current_app, jsonify, request, session

from .. import services
from ..auth import csrf_token, current_user, login_required, login_user, refresh_session
from ..errors import ApiError
from ..extensions import db

bp = Blueprint("auth", __name__, url_prefix="/api/auth")

_LOGIN_WINDOW_SECONDS = 60.0
_LOGIN_DEFAULT_MAX_FAILURES = 20
_ip_failures = defaultdict(deque)
_ip_lock = threading.Lock()


def _check_ip_rate_limit(ip: str):
    now = time.monotonic()
    limit = int(current_app.config.get("LOGIN_RATE_LIMIT_MAX", _LOGIN_DEFAULT_MAX_FAILURES))
    window = float(current_app.config.get("LOGIN_RATE_LIMIT_WINDOW", _LOGIN_WINDOW_SECONDS))
    with _ip_lock:
        q = _ip_failures[ip]
        while q and now - q[0] > window:
            q.popleft()
        if len(q) >= limit:
            raise ApiError(429, "rate_limited", "Too many failed sign-in attempts. Wait a minute and try again.")


def _record_ip_result(ip: str, success: bool):
    now = time.monotonic()
    with _ip_lock:
        if success:
            _ip_failures.pop(ip, None)
        else:
            _ip_failures[ip].append(now)


def reset_rate_limits():
    with _ip_lock:
        _ip_failures.clear()


@bp.get("/me")
def me():
    u = current_user()
    return jsonify(authenticated=bool(u), csrf=csrf_token(),
                   app_name=services.get_setting("display_name", services.DEFAULT_APP_NAME),
                   user=services.serialize(u) if u else None)


@bp.post("/login")
def login():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ApiError(400, "invalid_json", "Request body must be a JSON object.")
    ip = request.remote_addr or "local"
    _check_ip_rate_limit(ip)
    try:
        u = services.authenticate(data.get("username"), data.get("password"))
    except ApiError as exc:
        if exc.code == "invalid_credentials":
            _record_ip_result(ip, False)
        raise
    _record_ip_result(ip, True)
    login_user(u)
    return jsonify(csrf=csrf_token(), user=services.serialize(u))


@bp.patch("/language")
@login_required
def set_language():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ApiError(400, "invalid_json", "Request body must be a JSON object.")
    language = str(data.get("language", "en")).strip().lower()
    if language not in {"en", "ar"}:
        raise ApiError(400, "validation_failed", "Language must be English or Arabic.", {"language": "Choose English or Arabic."})
    old = services.normalize_language((current_user().settings or {}).get("language"))
    services.patch_account_settings(current_user(), {"language": language})
    if old != language:
        services.audit("user.language_change", current_user(), "account", current_user().account_code,
                       {"language": {"from": old, "to": language}})
        db.session.commit()
    return jsonify(user=services.serialize(current_user()))


@bp.patch("/notifications")
@login_required
def set_notifications():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ApiError(400, "invalid_json", "Request body must be a JSON object.")
    u = current_user()
    current = services.normalize_notification_settings((u.settings or {}).get("notifications"))
    merged = dict(current)
    for k in ("in_app", "system", "sound", "show_preview", "dnd"):
        if k in data:
            if not isinstance(data[k], bool):
                raise ApiError(400, "validation_failed", f"{k} must be a boolean.", {k: "Must be true or false."})
            merged[k] = data[k]
    if "muted_chats" in data:
        if not isinstance(data["muted_chats"], dict):
            raise ApiError(400, "validation_failed", "muted_chats must be an object.", {"muted_chats": "Must be an object."})
        merged["muted_chats"] = data["muted_chats"]
    normalized = services.normalize_notification_settings(merged)
    services.patch_account_settings(u, {"notifications": normalized})
    db.session.commit()
    return jsonify(notification_settings=normalized, user=services.serialize(u))


@bp.post("/logout")
def logout():
    u = current_user()
    if u:
        services.audit("auth.logout", u, "account", u.account_code)
        u.session_version += 1
        db.session.commit()
    session.clear()
    return jsonify(ok=True)


@bp.post("/owner-password")
@login_required
def owner_password():
    u = current_user()
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ApiError(400, "invalid_json", "Request body must be a JSON object.")
    result = services.change_owner_password(u, data.get("current_password"), data.get("new_password")) or {"ok": True}
    if result.get("status") != "pending":
        refresh_session(u)
    return jsonify(**result, user=services.serialize(u))
