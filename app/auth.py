import hmac
import secrets
from functools import wraps

from flask import g, request, session

from .errors import ApiError
from .extensions import db
from .models import UserAccount
from .permissions import can

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
ALLOWED_DURING_PASSWORD_CHANGE = {"auth.me", "auth.logout", "auth.owner_password"}
CSRF_EXEMPT = {
    "whatsapp.shared_webhook_receive",
    "whatsapp.line_webhook_receive",
    "whatsapp.evolution_webhook_receive",
    "surveys.public_survey_rating",
    "surveys.public_survey_submit",
}  # authenticated by webhook HMAC/secret or single-use signed survey token instead of a session


def csrf_token():
    if "csrf" not in session:
        session["csrf"] = secrets.token_urlsafe(32)
    return session["csrf"]


def current_user():
    """Loads the user fresh from the database on every request, so disabling an account,
    resetting a password or changing permissions takes effect on the very next call."""
    if "user" in g:
        return g.user
    g.user = None
    uid = session.get("uid")
    if uid:
        u = db.session.get(UserAccount, uid)
        if u and u.status == "active" and session.get("sv") == u.session_version:
            g.user = u
        else:
            session.clear()
    return g.user


def login_user(u):
    session.clear()  # new session on login prevents fixation
    session.permanent = True
    session.update(uid=u.id, sv=u.session_version, csrf=secrets.token_urlsafe(32))
    g.user = u


def refresh_session(u):
    session["sv"] = u.session_version


def login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        u = current_user()
        if not u:
            raise ApiError(401, "auth_required", "Sign in to continue.")
        if u.must_change_password and request.endpoint not in ALLOWED_DURING_PASSWORD_CHANGE:
            raise ApiError(403, "password_change_required", "Replace the default password before continuing.")
        return fn(*args, **kwargs)
    return wrapper


def owner_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if current_user().role != "owner":
            raise ApiError(403, "forbidden", "Only the owner can do this.")
        return fn(*args, **kwargs)
    return login_required(wrapper)


def role_required(*roles):
    def deco(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            if current_user().role not in roles:
                raise ApiError(403, "forbidden", "You do not have access to this.")
            return fn(*args, **kwargs)
        return login_required(wrapper)
    return deco


developer_required = role_required("developer")
staff_required = role_required("owner", "developer")  # accounts the developer may also manage


def permission_required(*needed):
    def deco(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            u = current_user()
            if not all(can(u, p) for p in needed):
                raise ApiError(403, "forbidden", "You do not have permission to do this.")
            return fn(*args, **kwargs)
        return login_required(wrapper)
    return deco


def init_auth(app):
    @app.before_request
    def csrf_protect():
        if request.method in SAFE_METHODS or not request.path.startswith("/api/") or request.endpoint in CSRF_EXEMPT:
            return
        sent = request.headers.get("X-CSRF-Token", "").encode()
        if not sent or not hmac.compare_digest(sent, session.get("csrf", "").encode()):
            raise ApiError(403, "csrf_failed", "Security token missing or expired. Reload the page.")

    @app.after_request
    def security_headers(resp):
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "DENY")
        resp.headers.setdefault("Referrer-Policy", "same-origin")
        resp.headers.setdefault("Content-Security-Policy",
                                "default-src 'self'; img-src 'self' data: blob:; media-src 'self' blob:; "
                                "style-src 'self'; "
                                "font-src 'self'; "
                                "connect-src 'self'; "
                                "script-src 'self' 'sha256-eoYT0bDJ3jmFtsxVXSkki02ZrP4rznb2yyPjKDUz/o4='; "
                                "frame-ancestors 'none'")
        if request.path.startswith("/api/"):
            resp.headers.setdefault("Cache-Control", "no-store")
        return resp
