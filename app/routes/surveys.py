"""Public buyer survey routes (no login) and staff survey configuration endpoints."""
from __future__ import annotations

from collections import defaultdict, deque
import threading
import time

from flask import Blueprint, Response, jsonify, render_template, request

from .. import surveys
from ..auth import current_user, permission_required, staff_required
from ..errors import ApiError

bp = Blueprint("surveys", __name__)

_RATE_WINDOW_S = 60.0
_RATE_MAX_HITS = 60
_ip_hits: dict[str, deque[float]] = defaultdict(deque)
_rate_lock = threading.Lock()


def _check_public_rate_limit():
    ip = request.remote_addr or "local"
    now = time.monotonic()
    with _rate_lock:
        q = _ip_hits[ip]
        while q and now - q[0] > _RATE_WINDOW_S:
            q.popleft()
        if len(q) >= _RATE_MAX_HITS:
            raise ApiError(429, "rate_limited", "طلبات كثيرة جداً، حاول مرة أخرى بعد دقيقة.")
        q.append(now)


def _json():
    return request.get_json(silent=True)


# ---------- Public survey pages (no login) ----------
@bp.get("/s/<token>")
def public_survey_page(token):
    _check_public_rate_limit()
    return render_template("survey.html", token=token)


@bp.get("/s/<token>/theme.css")
def public_survey_theme_css(token):
    """Serve per-agency brand color as an external CSS file so strict `style-src 'self'` CSP holds."""
    brand = "#0F5C5C"
    try:
        payload = surveys.get_public_survey_payload(token)
        cand = str((payload.get("tenant") or {}).get("brand_color") or "").strip()
        if surveys.HEX_COLOR_RE.fullmatch(cand):
            brand = cand
    except ApiError:
        pass
    css = f":root {{ --survey-brand: {brand}; }}\n"
    resp = Response(css, mimetype="text/css")
    resp.headers["Cache-Control"] = "no-store"
    return resp


@bp.get("/s/privacy")
def public_privacy_placeholder():
    """Legal placeholder privacy notice (requires legal review before production launch)."""
    html = (
        "<!doctype html><html lang='ar' dir='rtl'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        "<title>سياسة الخصوصية — بسيطكس</title>"
        "<link rel='stylesheet' href='/static/css/survey.css'></head>"
        "<body class='sv-body'><main class='sv-shell'><section class='sv-card'>"
        "<h1 class='sv-title'>سياسة الخصوصية (مسودة للمراجعة القانونية)</h1>"
        "<p class='sv-sub'>[PLACEHOLDER — REQUIRES LEGAL REVIEW BEFORE LAUNCH] "
        "تُستخدم إجابات هذا الاستبيان لتحسين جودة الخدمة العقارية وتحليلات السوق دون حفظ رقم هاتفك "
        "أو نص محادثاتك في سجل التقييم. يمكنك إيقاف هذه الرسائل في أي وقت بالرد بكلمة «إيقاف» على واتساب.</p>"
        "</section></main></body></html>"
    )
    resp = Response(html, mimetype="text/html")
    resp.headers["Cache-Control"] = "no-cache"
    return resp


# ---------- Public survey JSON API (token-authenticated, no login) ----------
@bp.get("/api/public/surveys/<token>")
def public_survey_get(token):
    _check_public_rate_limit()
    return jsonify(surveys.get_public_survey_payload(token))


@bp.post("/api/public/surveys/<token>/rating")
def public_survey_rating(token):
    _check_public_rate_limit()
    return jsonify(surveys.save_first_tap_rating(token, _json()))


@bp.post("/api/public/surveys/<token>/submit")
def public_survey_submit(token):
    _check_public_rate_limit()
    return jsonify(surveys.submit_survey_response(token, _json()))


@bp.get("/api/public/surveys/<token>/locations")
def public_survey_locations(token):
    _check_public_rate_limit()
    return jsonify(
        surveys.get_public_survey_locations(
            token,
            governorate=request.args.get("governorate"),
            district=request.args.get("district"),
        )
    )


@bp.get("/api/public/surveys/<token>/suggestions")
def public_survey_suggestions(token):
    _check_public_rate_limit()
    raw_aid = request.args.get("area_id")
    area_id = None
    if raw_aid:
        try:
            area_id = int(raw_aid)
        except (TypeError, ValueError):
            area_id = None
    return jsonify(
        surveys.get_public_survey_suggestions(
            token,
            governorate=request.args.get("governorate"),
            district=request.args.get("district"),
            area_id=area_id,
            property_type=request.args.get("property_type"),
            budget_band=request.args.get("budget_band"),
        )
    )


# ---------- Permission-gated Settings endpoints (surveys.manage) ----------
@bp.get("/api/surveys/settings")
@permission_required("surveys.manage")
def get_survey_settings():
    tenant = surveys.get_or_create_default_tenant()
    return jsonify(
        s2_live_suggestions_enabled=bool(tenant.s2_live_suggestions_enabled),
        surveys_enabled=bool(tenant.surveys_enabled),
    )


@bp.put("/api/surveys/settings")
@permission_required("surveys.manage")
def put_survey_settings():
    body = _json() or {}
    allowed = {}
    if "s2_live_suggestions_enabled" in body:
        allowed["s2_live_suggestions_enabled"] = body["s2_live_suggestions_enabled"]
    if "surveys_enabled" in body:
        allowed["surveys_enabled"] = body["surveys_enabled"]
    updated = surveys.update_tenant_config(current_user(), allowed)
    return jsonify(
        s2_live_suggestions_enabled=bool(updated["s2_live_suggestions_enabled"]),
        surveys_enabled=bool(updated["surveys_enabled"]),
    )


# ---------- Staff configuration (owner / developer) ----------
@bp.get("/api/dev/surveys/config")
@staff_required
def get_survey_config():
    tenant = surveys.get_or_create_default_tenant()
    return jsonify(tenant=surveys.serialize_tenant(tenant))


@bp.put("/api/dev/surveys/config")
@staff_required
def put_survey_config():
    return jsonify(tenant=surveys.update_tenant_config(current_user(), _json()))
