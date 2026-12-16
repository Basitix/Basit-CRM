"""Market-intelligence buyer survey engine (S1, S2, S3): scheduling, signed single-use tokens,
permanent chip registry, STOP opt-out, privacy-preserving buyer hashing, and 90-day agent ratings.

Note on WhatsApp delivery:
- Configured for normal WhatsApp text messages via Evolution API per product owner approval.
- Note that automated outbound messaging outside the 24h window on unofficial WhatsApp connections
  carries platform policy risk; if switched to Official Cloud API in production, approved Meta
  templates should be used.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import random
import re
import secrets
import uuid
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from flask import current_app, has_app_context, has_request_context, request
from sqlalchemy import func, or_, text

from . import services
from .errors import ApiError
from .extensions import db
from .models import (
    Area,
    CentralProperty,
    ClientContact,
    Conversation,
    Lead,
    SurveyFieldCode,
    SurveyOptOut,
    SurveyResponse,
    SurveySend,
    SurveyTenant,
    UserAccount,
    Viewing,
    WhatsAppPhoneNumber,
    utcnow,
)

logger = logging.getLogger("mm.surveys")

CAIRO = ZoneInfo("Africa/Cairo")
HEX_COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")
HHMM_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")

SURVEY_EXPIRY_DAYS = {"S1": 7, "S2": 14, "S3": 3}
S1_INACTIVITY_HOURS = 24
S1_COOLDOWN_DAYS = 30
S2_DELAY_DAYS = 10
S3_DELAY_HOURS = 2
S3_LOOKBACK_DAYS = 30
AGENT_RATING_MIN_RESPONSES = 5
AGENT_RATING_WINDOW_DAYS = 90
MAX_NOTE_LENGTH = 140

OPT_OUT_EXACT_WORDS = {"إيقاف", "ايقاف", "إيقاف.", "ايقاف.", "stop", "unsubscribe"}

# Permanent, versioned chip code registry — codes are never renamed or deleted.
PERMANENT_FIELD_CODES: list[tuple[str, str, int, str, int]] = [
    ("GOOD_RESPONSE_SPEED", "s1_pos", 1, "سرعة الرد", 1),
    ("GOOD_STAFF_KNOWLEDGE", "s1_pos", 1, "معرفة الموظف بالعقارات", 2),
    ("GOOD_PROPERTY_MATCH", "s1_pos", 1, "العقارات مناسبة لطلبي", 3),
    ("GOOD_PRICE_CLARITY", "s1_pos", 1, "وضوح الأسعار", 4),
    ("GOOD_STAFF_ATTITUDE", "s1_pos", 1, "أسلوب التعامل", 5),
    ("GOOD_VIEWING_ORG", "s1_pos", 1, "تنظيم المعاينة", 6),
    ("BAD_RESPONSE_DELAY", "s1_neg", 1, "تأخر في الرد", 1),
    ("BAD_STAFF_ATTITUDE", "s1_neg", 1, "أسلوب الموظف", 2),
    ("BAD_INACCURATE_INFO", "s1_neg", 1, "معلومات العقار غير دقيقة", 3),
    ("BAD_PRICE_MISMATCH", "s1_neg", 1, "السعر مختلف عن المعلن", 4),
    ("BAD_NO_PROPERTY_MATCH", "s1_neg", 1, "العقارات مش مطابقة لطلبي", 5),
    ("BAD_NO_AREA_OPTIONS", "s1_neg", 1, "مفيش خيارات في منطقتي", 6),
    ("BAD_OTHER", "s1_neg", 1, "أخرى", 7),
    ("SRC_FACEBOOK", "source_channel", 1, "فيسبوك", 1),
    ("SRC_WHATSAPP", "source_channel", 1, "واتساب", 2),
    ("SRC_FRIEND", "source_channel", 1, "صديق أو معرفة", 3),
    ("SRC_SIGNBOARD", "source_channel", 1, "لافتة", 4),
    ("SRC_OTHER", "source_channel", 1, "أخرى", 5),
    ("FOUND_WITH_US", "s2_found", 1, "لقيته عند الوكالة", 1),
    ("FOUND_ELSEWHERE", "s2_found", 1, "لقيته عند وكالة أخرى", 2),
    ("STILL_SEARCHING", "s2_found", 1, "لسه بدوّر", 3),
    ("NOT_NEEDED", "s2_found", 1, "مش محتاج دلوقتي", 4),
    ("ELSEWHERE_BETTER_PRICE", "s2_elsewhere_reason", 1, "سعر أنسب", 1),
    ("ELSEWHERE_BETTER_LOCATION", "s2_elsewhere_reason", 1, "موقع أنسب", 2),
    ("ELSEWHERE_FASTER", "s2_elsewhere_reason", 1, "سرعة", 3),
    ("ELSEWHERE_PERSONAL_CONTACT", "s2_elsewhere_reason", 1, "معرفة شخصية", 4),
    ("ELSEWHERE_OTHER", "s2_elsewhere_reason", 1, "أخرى", 5),
    ("PROP_APARTMENT", "s2_property_type", 1, "شقة", 1),
    ("PROP_VILLA", "s2_property_type", 1, "فيلا", 2),
    ("PROP_LAND", "s2_property_type", 1, "أرض", 3),
    ("PROP_SHOP", "s2_property_type", 1, "محل", 4),
    ("BUDGET_UNDER_1M", "s2_budget_band", 1, "أقل من ١ مليون", 1),
    ("BUDGET_1M_2M", "s2_budget_band", 1, "١–٢ مليون", 2),
    ("BUDGET_2M_3M", "s2_budget_band", 1, "٢–٣ مليون", 3),
    ("BUDGET_OVER_3M", "s2_budget_band", 1, "أكتر من ٣ مليون", 4),
    ("MATCH_EXACT", "s3_match", 1, "مطابق", 1),
    ("MATCH_SLIGHT_DIFF", "s3_match", 1, "مختلف شوية", 2),
    ("MATCH_BIG_DIFF", "s3_match", 1, "مختلف كتير", 3),
    ("PRICE_BELOW_EXPECTED", "s3_price", 1, "أقل من المتوقع", 1),
    ("PRICE_FAIR", "s3_price", 1, "مناسب", 2),
    ("PRICE_ABOVE_EXPECTED", "s3_price", 1, "أعلى من المتوقع", 3),
    ("NEXT_MAKE_OFFER", "s3_next_step", 1, "ناوي أقدم عرض", 1),
    ("NEXT_NEED_TIME", "s3_next_step", 1, "محتاج وقت أفكر", 2),
    ("NEXT_NOT_SUITABLE", "s3_next_step", 1, "العقار مش مناسب لي", 3),
    ("NOT_FIT_PRICE", "s3_not_fit_reason", 1, "السعر", 1),
    ("NOT_FIT_LOCATION", "s3_not_fit_reason", 1, "الموقع", 2),
    ("NOT_FIT_CONDITION", "s3_not_fit_reason", 1, "الحالة", 3),
    ("NOT_FIT_AREA", "s3_not_fit_reason", 1, "المساحة", 4),
    ("NOT_FIT_MISSING_DETAILS", "s3_not_fit_reason", 1, "تفاصيل ناقصة", 5),
]


def _as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _survey_secret_bytes() -> bytes:
    raw = (
        os.environ.get("MM_SURVEY_SECRET")
        or (current_app.config.get("SECRET_KEY") if has_app_context() else None)
        or os.environ.get("SECRET_KEY")
        or "basitix-survey-fallback"
    )
    return str(raw).encode("utf-8")


def compute_buyer_hash(tenant_id: int, phone_or_key: str) -> str:
    """One-way HMAC-SHA256 buyer identifier scoped to tenant_id (never stores phone number)."""
    normalized = str(phone_or_key or "").strip().lower()
    msg = f"survey-buyer:v1:{int(tenant_id)}:{normalized}".encode("utf-8")
    return hmac.new(_survey_secret_bytes(), msg, hashlib.sha256).hexdigest()


def _sign_token_body(body: str) -> str:
    sig = hmac.new(_survey_secret_bytes(), f"survey-token:v1:{body}".encode("utf-8"), hashlib.sha256).hexdigest()[:24]
    return f"{body}.{sig}"


def _hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def verify_signed_token_format(raw_token: str) -> bool:
    if not isinstance(raw_token, str) or "." not in raw_token or len(raw_token) > 128:
        return False
    body, sig = raw_token.rsplit(".", 1)
    if not body or len(sig) != 24:
        return False
    expected = hmac.new(_survey_secret_bytes(), f"survey-token:v1:{body}".encode("utf-8"), hashlib.sha256).hexdigest()[:24]
    return hmac.compare_digest(sig, expected)


def issue_token_for_send(send: SurveySend, *, now: datetime | None = None) -> str:
    """Generate a single-use, opaque signed token containing zero personal data."""
    now_dt = _as_utc(now or utcnow())
    opaque = secrets.token_urlsafe(24)
    raw_token = _sign_token_body(opaque)
    send.token_hash = _hash_token(raw_token)
    ttl_days = SURVEY_EXPIRY_DAYS.get(send.type, 7)
    send.expires_at = now_dt + timedelta(days=ttl_days)
    return raw_token


def public_base_url() -> str:
    configured = str(services.get_setting("survey_public_base_url", "") or "").strip()
    if not configured:
        configured = str(os.environ.get("SURVEY_PUBLIC_BASE_URL", "") or "").strip()
    if configured:
        return configured.rstrip("/")
    if has_request_context() and request.host_url:
        return request.host_url.rstrip("/")
    return "http://127.0.0.1:5000"


def build_survey_url(raw_token: str) -> str:
    return f"{public_base_url()}/s/{raw_token}"


def build_whatsapp_message(survey_type: str, agency_name: str, survey_url: str) -> str:
    """Exact Arabic WhatsApp messages for S1, S2, S3 (all carrying the opt-out line)."""
    agency = (agency_name or services.DEFAULT_APP_NAME).strip()
    opt_out = "لإيقاف هذه الرسائل ردّ بكلمة: إيقاف"
    if survey_type == "S1":
        return (
            f"أهلاً 👋 شكراً لتواصلك مع {agency}. رأيك يهمنا، قيّم تجربتك في أقل من 30 ثانية: "
            f"{survey_url}. {opt_out}"
        )
    if survey_type == "S2":
        return (
            f"صباح الخير ☀️ مر 10 أيام على تواصلك مع {agency}، حبّينا نطمّن عليك. "
            f"لقيت اللي بتدوّر عليه؟ ردّك من هنا: {survey_url}. {opt_out}"
        )
    if survey_type == "S3":
        return (
            f"نتمنى المعاينة كانت مريحة 🏠 قيّم معاينتك مع {agency} في 30 ثانية: "
            f"{survey_url}. {opt_out}"
        )
    raise ValueError(f"Unsupported survey_type: {survey_type}")


# ---------- Registry & Tenant Bootstrap ----------
def ensure_registry_seeded() -> None:
    """Idempotently ensure permanent chip codes and Egyptian areas exist (safe after test TRUNCATE)."""
    if SurveyFieldCode.query.count() == 0:
        now = utcnow()
        db.session.execute(
            text(
                "INSERT INTO survey_field_codes (code, category, version, label_ar, sort_order, active, created_at) "
                "VALUES (:code, :category, :version, :label_ar, :sort_order, true, :created_at) "
                "ON CONFLICT (code) DO NOTHING"
            ),
            [
                {"code": c, "category": cat, "version": ver, "label_ar": lbl, "sort_order": order, "created_at": now}
                for c, cat, ver, lbl, order in PERMANENT_FIELD_CODES
            ],
        )
    if Area.query.count() == 0:
        loc_path = Path(__file__).resolve().parent / "static" / "data" / "egypt-locations.json"
        if loc_path.is_file():
            try:
                data = json.loads(loc_path.read_text(encoding="utf-8"))
                rows = []
                seen = set()
                for gov in data.get("governorates", []):
                    g_en = str(gov.get("en") or "").strip()[:80]
                    g_ar = str(gov.get("local") or g_en).strip()[:80]
                    if not g_en:
                        continue
                    for dist in gov.get("districts", []):
                        d_en = str(dist.get("en") or "").strip()[:120]
                        d_ar = str(dist.get("local") or d_en).strip()[:120]
                        if not d_en:
                            continue
                        sub_areas = dist.get("areas") or []
                        if not sub_areas:
                            key = (g_en, d_en, d_en[:140])
                            if key not in seen:
                                seen.add(key)
                                rows.append({
                                    "governorate_en": g_en,
                                    "governorate_ar": g_ar,
                                    "district_en": d_en,
                                    "district_ar": d_ar,
                                    "name_en": d_en[:140],
                                    "name_ar": d_ar[:140],
                                    "active": True,
                                })
                            continue
                        for area_item in sub_areas:
                            n_en = str(area_item.get("en") or "").strip()[:140]
                            n_ar = str(area_item.get("local") or n_en).strip()[:140]
                            if not n_en:
                                continue
                            key = (g_en, d_en, n_en)
                            if key not in seen:
                                seen.add(key)
                                rows.append({
                                    "governorate_en": g_en,
                                    "governorate_ar": g_ar,
                                    "district_en": d_en,
                                    "district_ar": d_ar,
                                    "name_en": n_en,
                                    "name_ar": n_ar,
                                    "active": True,
                                })
                if rows:
                    stmt = text(
                        "INSERT INTO areas (governorate_en, governorate_ar, district_en, district_ar, name_en, name_ar, active) "
                        "VALUES (:governorate_en, :governorate_ar, :district_en, :district_ar, :name_en, :name_ar, :active) "
                        "ON CONFLICT (governorate_en, district_en, name_en) DO NOTHING"
                    )
                    for i in range(0, len(rows), 500):
                        db.session.execute(stmt, rows[i : i + 500])
            except Exception:
                logger.exception("Failed seeding areas table from egypt-locations.json")


def is_survey_auto_send_enabled() -> bool:
    """Automated S1/S2/S3 scheduling & WhatsApp sending is disabled by default while in development.
    Set SURVEYS_AUTO_SEND_ENABLED=1 to enable automatic background sending in non-test environments.
    """
    if has_app_context() and current_app.config.get("TESTING"):
        return True
    return os.environ.get("SURVEYS_AUTO_SEND_ENABLED", "").strip().lower() in ("1", "true", "yes", "on")


def get_or_create_default_tenant() -> SurveyTenant:
    """Return the active agency tenant record (creating a default synced with display_name if absent)."""
    tenant = SurveyTenant.query.filter_by(slug="default").first()
    if tenant is None:
        tenant = SurveyTenant(
            slug="default",
            name=str(services.get_setting("display_name", services.DEFAULT_APP_NAME) or services.DEFAULT_APP_NAME)[:120],
            logo_url="/static/img/logo-mark.svg",
            brand_color="#0F5C5C",
            working_hours_start="10:00",
            working_hours_end="19:00",
            holidays=[],
            hourly_send_limit=20,
            privacy_policy_url="/s/privacy",
            surveys_enabled=False,
        )
        db.session.add(tenant)
        db.session.flush()
    return tenant


def serialize_tenant(tenant: SurveyTenant) -> dict[str, Any]:
    return {
        "id": tenant.id,
        "slug": tenant.slug,
        "name": tenant.name,
        "logo_url": tenant.logo_url,
        "brand_color": tenant.brand_color,
        "working_hours_start": tenant.working_hours_start,
        "working_hours_end": tenant.working_hours_end,
        "holidays": list(tenant.holidays or []),
        "hourly_send_limit": int(tenant.hourly_send_limit or 20),
        "privacy_policy_url": tenant.privacy_policy_url or "/s/privacy",
        "surveys_enabled": bool(tenant.surveys_enabled),
        "s2_live_suggestions_enabled": bool(tenant.s2_live_suggestions_enabled),
        "public_base_url": public_base_url(),
    }


def update_tenant_config(actor: UserAccount, data: dict[str, Any], tenant_id: int | None = None) -> dict[str, Any]:
    data = services._body(data)
    tenant = db.session.get(SurveyTenant, tenant_id) if tenant_id else get_or_create_default_tenant()
    if not tenant:
        raise ApiError(404, "not_found", "Survey tenant not found.")
    errors: dict[str, str] = {}
    if "name" in data:
        v = services.check_text(data, "name", 120, errors, required=True)
        if v:
            tenant.name = v
    if "logo_url" in data:
        v = str(data.get("logo_url") or "").strip()
        if v and not (v.startswith("/") or v.startswith("https://")):
            errors["logo_url"] = "Logo URL must be a relative path or HTTPS URL."
        elif len(v) > 300:
            errors["logo_url"] = "Use at most 300 characters."
        else:
            tenant.logo_url = v or "/static/img/logo-mark.svg"
    if "brand_color" in data:
        c = str(data.get("brand_color") or "").strip()
        if not HEX_COLOR_RE.fullmatch(c):
            errors["brand_color"] = "Use a 6-digit hex color like #0F5C5C."
        else:
            tenant.brand_color = c
    for field in ("working_hours_start", "working_hours_end"):
        if field in data:
            v = str(data.get(field) or "").strip()
            if not HHMM_RE.fullmatch(v):
                errors[field] = "Use HH:MM 24-hour format."
            else:
                setattr(tenant, field, v)
    if "holidays" in data:
        raw_h = data.get("holidays")
        if not isinstance(raw_h, list) or len(raw_h) > 100:
            errors["holidays"] = "Provide a list of up to 100 YYYY-MM-DD dates."
        else:
            cleaned_h = []
            for item in raw_h:
                s = str(item or "").strip()
                try:
                    date.fromisoformat(s)
                    cleaned_h.append(s)
                except ValueError:
                    errors["holidays"] = f"Invalid holiday date: {s}"
                    break
            if not errors.get("holidays"):
                tenant.holidays = sorted(set(cleaned_h))
    if "hourly_send_limit" in data:
        v = data.get("hourly_send_limit")
        if isinstance(v, bool) or not isinstance(v, int) or not 1 <= v <= 500:
            errors["hourly_send_limit"] = "Enter a whole number from 1 to 500."
        else:
            tenant.hourly_send_limit = v
    if "privacy_policy_url" in data:
        v = str(data.get("privacy_policy_url") or "").strip()
        if v and not (v.startswith("/") or v.startswith("https://")):
            errors["privacy_policy_url"] = "Privacy URL must be a relative path or HTTPS URL."
        elif len(v) > 300:
            errors["privacy_policy_url"] = "Use at most 300 characters."
        else:
            tenant.privacy_policy_url = v or "/s/privacy"
    if "surveys_enabled" in data:
        if not isinstance(data["surveys_enabled"], bool):
            errors["surveys_enabled"] = "Choose true or false."
        else:
            tenant.surveys_enabled = data["surveys_enabled"]
    if "s2_live_suggestions_enabled" in data:
        if not isinstance(data["s2_live_suggestions_enabled"], bool):
            errors["s2_live_suggestions_enabled"] = "Choose true or false."
        else:
            tenant.s2_live_suggestions_enabled = data["s2_live_suggestions_enabled"]
    if "public_base_url" in data:
        v = str(data.get("public_base_url") or "").strip().rstrip("/")
        if v and not (v.startswith("https://") or v.startswith("http://")):
            errors["public_base_url"] = "Must start with https:// or http://."
        else:
            services.set_setting("survey_public_base_url", v)
    if errors:
        services._fail(errors)
    services.audit("surveys.config_update", actor, "survey_tenant", str(tenant.id), {"name": tenant.name})
    db.session.commit()
    return serialize_tenant(tenant)


# ---------- Opt-Out & Conversation Activity Hooks ----------
def is_opt_out_message(text_body: str | None) -> bool:
    if not isinstance(text_body, str):
        return False
    cleaned = re.sub(r"\s+", " ", text_body.strip()).lower()
    return cleaned in OPT_OUT_EXACT_WORDS


def is_buyer_opted_out(tenant_id: int, buyer_hash: str) -> bool:
    return (
        SurveyOptOut.query.filter_by(tenant_id=tenant_id, buyer_hash=buyer_hash).first()
        is not None
    )


def record_buyer_opt_out(tenant_id: int, buyer_hash: str, *, now: datetime | None = None) -> bool:
    """Permanently opt out (tenant_id, buyer_hash) and cancel all pending survey sends."""
    now_dt = _as_utc(now or utcnow())
    db.session.execute(
        text(
            "INSERT INTO survey_opt_outs (tenant_id, buyer_hash, opted_out_at) "
            "VALUES (:tid, :bh, :at) ON CONFLICT (tenant_id, buyer_hash) DO NOTHING"
        ),
        {"tid": tenant_id, "bh": buyer_hash, "at": now_dt},
    )
    pending = SurveySend.query.filter(
        SurveySend.tenant_id == tenant_id,
        SurveySend.buyer_hash == buyer_hash,
        SurveySend.status.in_(("scheduled", "sending")),
    ).all()
    for send in pending:
        send.status = "cancelled"
        send.opted_out = True
    return True


def cancel_pending_s1_for_conversation(conversation_id: int, tenant_id: int | None = None) -> int:
    """Cancel any unsent S1 for `conversation_id` when a new message arrives on either side."""
    q = SurveySend.query.filter(
        SurveySend.conversation_id == conversation_id,
        SurveySend.type == "S1",
        SurveySend.status == "scheduled",
    )
    if tenant_id is not None:
        q = q.filter(SurveySend.tenant_id == tenant_id)
    rows = q.all()
    for row in rows:
        row.status = "cancelled"
    return len(rows)


def on_conversation_message(
    conv: Conversation,
    contact: ClientContact | None,
    body: str | None,
    *,
    direction: str = "in",
    source: str = "manual",
    is_history_sync: bool = False,
) -> None:
    """Lightweight hook called on inbound/outbound CRM messages (never raises to break messaging)."""
    if is_history_sync or source == "survey":
        return
    try:
        tenant = get_or_create_default_tenant()
        cancel_pending_s1_for_conversation(conv.id, tenant_id=tenant.id)
        if direction == "in" and contact and contact.phone and is_opt_out_message(body):
            b_hash = compute_buyer_hash(tenant.id, contact.phone)
            record_buyer_opt_out(tenant.id, b_hash)
    except Exception:
        logger.exception("Survey conversation hook error for conv=%s", getattr(conv, "id", None))


# ---------- Working Hours & Randomized Window Computation ----------
def _parse_hhmm(raw: str, default_h: int, default_m: int) -> time:
    m = HHMM_RE.fullmatch(str(raw or "").strip())
    if not m:
        return time(default_h, default_m)
    return time(int(m.group(1)), int(m.group(2)))


def _is_non_working_day(d: date, holidays: set[str]) -> bool:
    # Friday is weekday() == 4 in Python
    return d.weekday() == 4 or d.isoformat() in holidays


def pick_random_working_time_utc(
    earliest_utc: datetime,
    tenant: SurveyTenant,
    *,
    morning_only: bool = False,
    rng: random.Random | None = None,
) -> datetime:
    """Choose a uniform random timestamp inside the agency's next valid Cairo working window.

    Skips Fridays and configured public holidays. Used strictly to spread survey messages
    naturally across business hours.
    """
    gen = rng or random
    start_t = time(9, 0) if morning_only else _parse_hhmm(tenant.working_hours_start, 10, 0)
    end_t = time(12, 0) if morning_only else _parse_hhmm(tenant.working_hours_end, 19, 0)
    if end_t <= start_t:
        end_t = time(19, 0)
    holidays = {str(h).strip() for h in (tenant.holidays or []) if str(h).strip()}

    local_earliest = _as_utc(earliest_utc).astimezone(CAIRO)
    cand_day = local_earliest.date()

    for _ in range(45):
        if not _is_non_working_day(cand_day, holidays):
            win_start = datetime.combine(cand_day, start_t, tzinfo=CAIRO)
            win_end = datetime.combine(cand_day, end_t, tzinfo=CAIRO)
            eff_start = max(win_start, local_earliest) if cand_day == local_earliest.date() else win_start
            if eff_start < win_end:
                span_s = max(1, int((win_end - eff_start).total_seconds()))
                offset_s = gen.randint(0, span_s)
                return (eff_start + timedelta(seconds=offset_s)).astimezone(timezone.utc)
        cand_day = cand_day + timedelta(days=1)

    return _as_utc(earliest_utc)


# ---------- Scheduler: Discover, Schedule, and Dispatch S1 / S2 / S3 ----------
def _latest_lead_id_for_conversation(conv_id: int) -> int | None:
    row = (
        Lead.query.filter_by(conversation_id=conv_id)
        .order_by(Lead.id.desc())
        .first()
    )
    return row.id if row else None


def _discover_s1_candidates(tenant: SurveyTenant, now_dt: datetime, limit: int = 25) -> int:
    """Schedule S1 for conversations with >= 24h silence on both ends."""
    cutoff = now_dt - timedelta(hours=S1_INACTIVITY_HOURS)
    cooldown_cutoff = now_dt - timedelta(days=S1_COOLDOWN_DAYS)
    convs = (
        Conversation.query.filter(
            Conversation.last_message_at.isnot(None),
            Conversation.last_message_at <= cutoff,
            Conversation.last_message_at >= now_dt - timedelta(days=14),
        )
        .order_by(Conversation.last_message_at.asc())
        .limit(limit * 3)
        .all()
    )
    scheduled = 0
    for conv in convs:
        if scheduled >= limit:
            break
        contact = db.session.get(ClientContact, conv.contact_id)
        if not contact or not contact.phone:
            continue
        b_hash = compute_buyer_hash(tenant.id, contact.phone)
        if is_buyer_opted_out(tenant.id, b_hash):
            continue
        # Already has an active or completed S1 for this exact trigger_at?
        existing_conv = SurveySend.query.filter(
            SurveySend.tenant_id == tenant.id,
            SurveySend.conversation_id == conv.id,
            SurveySend.type == "S1",
            SurveySend.status.in_(("scheduled", "sending", "sent", "in_progress", "completed")),
        ).first()
        if existing_conv:
            continue
        # 30-day per-buyer per-agency cooldown
        recent_s1 = SurveySend.query.filter(
            SurveySend.tenant_id == tenant.id,
            SurveySend.buyer_hash == b_hash,
            SurveySend.type == "S1",
            SurveySend.status.in_(("scheduled", "sending", "sent", "in_progress", "completed")),
            SurveySend.created_at >= cooldown_cutoff,
        ).first()
        if recent_s1:
            continue
        trigger_at = _as_utc(conv.last_message_at)
        earliest = max(now_dt, trigger_at + timedelta(hours=S1_INACTIVITY_HOURS))
        sched_at = pick_random_working_time_utc(earliest, tenant)
        line = db.session.get(WhatsAppPhoneNumber, conv.number_id) if conv.number_id else None
        agent_id = conv.assigned_account_id or (line.agent_id if line else None)
        db.session.add(
            SurveySend(
                id=str(uuid.uuid4()),
                tenant_id=tenant.id,
                type="S1",
                lead_id=_latest_lead_id_for_conversation(conv.id),
                conversation_id=conv.id,
                agent_id=agent_id,
                buyer_hash=b_hash,
                trigger_at=trigger_at,
                scheduled_at=sched_at,
                status="scheduled",
            )
        )
        scheduled += 1
    return scheduled


def _discover_s2_candidates(tenant: SurveyTenant, now_dt: datetime, limit: int = 25) -> int:
    """Schedule S2 10 days after S1's trigger (skipping opt-outs, staff complaints, or found buyers)."""
    due_cutoff = now_dt - timedelta(days=S2_DELAY_DAYS)
    s1_rows = (
        SurveySend.query.filter(
            SurveySend.tenant_id == tenant.id,
            SurveySend.type == "S1",
            SurveySend.status.in_(("sent", "in_progress", "completed", "expired")),
            SurveySend.trigger_at <= due_cutoff,
        )
        .order_by(SurveySend.trigger_at.asc())
        .limit(limit * 3)
        .all()
    )
    scheduled = 0
    for s1 in s1_rows:
        if scheduled >= limit:
            break
        if SurveySend.query.filter_by(tenant_id=tenant.id, parent_send_id=s1.id, type="S2").first():
            continue
        skip_reason = ""
        if is_buyer_opted_out(tenant.id, s1.buyer_hash):
            skip_reason = "opted_out"
        else:
            s1_resp = SurveyResponse.query.filter_by(tenant_id=tenant.id, send_id=s1.id).first()
            if s1_resp and "BAD_STAFF_ATTITUDE" in (s1_resp.reason_codes or []):
                skip_reason = "staff_complaint_in_s1"
            else:
                prior_found = SurveyResponse.query.filter(
                    SurveyResponse.tenant_id == tenant.id,
                    SurveyResponse.buyer_hash == s1.buyer_hash,
                    SurveyResponse.found_status.in_(("FOUND_WITH_US", "FOUND_ELSEWHERE")),
                ).first()
                if prior_found:
                    skip_reason = "already_found_property"

        target_earliest = max(now_dt, _as_utc(s1.trigger_at) + timedelta(days=S2_DELAY_DAYS))
        if skip_reason:
            db.session.add(
                SurveySend(
                    id=str(uuid.uuid4()),
                    tenant_id=tenant.id,
                    type="S2",
                    lead_id=s1.lead_id,
                    conversation_id=s1.conversation_id,
                    agent_id=s1.agent_id,
                    property_id=s1.property_id,
                    parent_send_id=s1.id,
                    buyer_hash=s1.buyer_hash,
                    trigger_at=_as_utc(s1.trigger_at) + timedelta(days=S2_DELAY_DAYS),
                    scheduled_at=target_earliest,
                    status="skipped",
                    opted_out=(skip_reason == "opted_out"),
                    error=skip_reason,
                )
            )
            continue

        sched_at = pick_random_working_time_utc(target_earliest, tenant, morning_only=True)
        db.session.add(
            SurveySend(
                id=str(uuid.uuid4()),
                tenant_id=tenant.id,
                type="S2",
                lead_id=s1.lead_id,
                conversation_id=s1.conversation_id,
                agent_id=s1.agent_id,
                property_id=s1.property_id,
                parent_send_id=s1.id,
                buyer_hash=s1.buyer_hash,
                trigger_at=_as_utc(s1.trigger_at) + timedelta(days=S2_DELAY_DAYS),
                scheduled_at=sched_at,
                status="scheduled",
            )
        )
        scheduled += 1
    return scheduled


def _find_conversation_for_viewing(viewing: Viewing) -> Conversation | None:
    conv = (
        Conversation.query.filter_by(contact_id=viewing.client_id, assigned_account_id=viewing.agent_id)
        .order_by(Conversation.last_message_at.desc().nullslast(), Conversation.id.desc())
        .first()
    )
    if conv:
        return conv
    return (
        Conversation.query.filter_by(contact_id=viewing.client_id)
        .order_by(Conversation.last_message_at.desc().nullslast(), Conversation.id.desc())
        .first()
    )


def _discover_s3_candidates(tenant: SurveyTenant, now_dt: datetime, limit: int = 25) -> int:
    """Schedule S3 2 hours after ANY non-cancelled appointment (fires even outside working hours)."""
    due_cutoff = now_dt - timedelta(hours=S3_DELAY_HOURS)
    lookback = now_dt - timedelta(days=S3_LOOKBACK_DAYS)
    viewings = (
        Viewing.query.filter(
            Viewing.status != "cancelled",
            Viewing.scheduled_at <= due_cutoff,
            Viewing.scheduled_at >= lookback,
        )
        .order_by(Viewing.scheduled_at.asc())
        .limit(limit * 3)
        .all()
    )
    scheduled = 0
    for v in viewings:
        if scheduled >= limit:
            break
        if SurveySend.query.filter_by(tenant_id=tenant.id, viewing_id=v.id, type="S3").first():
            continue
        contact = db.session.get(ClientContact, v.client_id)
        if not contact or not contact.phone:
            continue
        b_hash = compute_buyer_hash(tenant.id, contact.phone)
        if is_buyer_opted_out(tenant.id, b_hash):
            continue
        conv = _find_conversation_for_viewing(v)
        if not conv:
            continue
        fire_at = _as_utc(v.scheduled_at) + timedelta(hours=S3_DELAY_HOURS)
        db.session.add(
            SurveySend(
                id=str(uuid.uuid4()),
                tenant_id=tenant.id,
                type="S3",
                lead_id=_latest_lead_id_for_conversation(conv.id),
                conversation_id=conv.id,
                viewing_id=v.id,
                agent_id=v.agent_id,
                property_id=v.property_id,
                buyer_hash=b_hash,
                trigger_at=_as_utc(v.scheduled_at),
                scheduled_at=fire_at,
                status="scheduled",
            )
        )
        scheduled += 1
    return scheduled


def _dispatch_due_sends(tenant: SurveyTenant, now_dt: datetime, limit: int = 20) -> int:
    from . import messaging

    sent_last_hour = (
        SurveySend.query.filter(
            SurveySend.tenant_id == tenant.id,
            SurveySend.sent_at.isnot(None),
            SurveySend.sent_at >= now_dt - timedelta(hours=1),
        ).count()
    )
    hourly_cap = max(1, int(tenant.hourly_send_limit or 20))

    due_rows = (
        SurveySend.query.filter(
            SurveySend.tenant_id == tenant.id,
            SurveySend.status == "scheduled",
            SurveySend.scheduled_at <= now_dt,
        )
        .order_by(SurveySend.scheduled_at.asc())
        .with_for_update(skip_locked=True)
        .limit(limit)
        .all()
    )
    dispatched = 0
    for send in due_rows:
        # S1 & S2 obey hourly per-agency limit; S3 fires even outside working hours
        if send.type != "S3" and sent_last_hour >= hourly_cap:
            break
        if is_buyer_opted_out(tenant.id, send.buyer_hash):
            send.status = "cancelled"
            send.opted_out = True
            continue
        # Re-verify S3 viewing was not cancelled before dispatch
        if send.type == "S3" and send.viewing_id:
            v = db.session.get(Viewing, send.viewing_id)
            if not v or v.status == "cancelled":
                send.status = "cancelled"
                continue
        conv = db.session.get(Conversation, send.conversation_id) if send.conversation_id else None
        if not conv:
            send.status = "failed"
            send.error = "conversation_not_found"
            continue
        # Re-verify S1 conversation had no newer message on either side
        if send.type == "S1" and conv.last_message_at and _as_utc(conv.last_message_at) > _as_utc(send.trigger_at):
            send.status = "cancelled"
            send.error = "conversation_active_restarted"
            continue

        raw_token = issue_token_for_send(send, now=now_dt)
        survey_url = build_survey_url(raw_token)
        msg_text = build_whatsapp_message(send.type, tenant.name, survey_url)
        extra = {"bypass_quiet_hours": True} if send.type == "S3" else None
        try:
            with db.session.begin_nested():
                messaging.send_message(
                    None,
                    conv,
                    text=msg_text,
                    source="survey",
                    idempotency_key=f"survey-{send.id}",
                    extra_payload=extra,
                )
            send.status = "sent"
            send.sent_at = now_dt
            send.error = ""
            sent_last_hour += 1
            dispatched += 1
        except Exception as exc:
            send.status = "failed"
            send.error = str(exc)[:300]
            logger.warning("Survey send %s (%s) failed: %s", send.id, send.type, exc)
    return dispatched


def process_survey_schedules(now: datetime | None = None, limit: int = 20) -> dict[str, int]:
    """Periodic worker entry point: discover S1/S2/S3, expire stale tokens, and dispatch due sends."""
    if not is_survey_auto_send_enabled():
        return {"s1_scheduled": 0, "s2_scheduled": 0, "s3_scheduled": 0, "dispatched": 0, "expired": 0}
    now_dt = _as_utc(now or utcnow())
    locked = db.session.execute(text("SELECT pg_try_advisory_xact_lock(727091)")).scalar()
    if not locked:
        db.session.rollback()
        return {"s1_scheduled": 0, "s2_scheduled": 0, "s3_scheduled": 0, "dispatched": 0, "expired": 0}

    ensure_registry_seeded()
    tenant = get_or_create_default_tenant()

    # Expire past-due uncompleted sends
    expired_count = (
        SurveySend.query.filter(
            SurveySend.tenant_id == tenant.id,
            SurveySend.status.in_(("sent", "in_progress")),
            SurveySend.expires_at.isnot(None),
            SurveySend.expires_at < now_dt,
        ).update({"status": "expired"}, synchronize_session=False)
    )

    if not tenant.surveys_enabled:
        db.session.commit()
        return {"s1_scheduled": 0, "s2_scheduled": 0, "s3_scheduled": 0, "dispatched": 0, "expired": int(expired_count or 0)}

    s1_n = _discover_s1_candidates(tenant, now_dt, limit=limit)
    s2_n = _discover_s2_candidates(tenant, now_dt, limit=limit)
    s3_n = _discover_s3_candidates(tenant, now_dt, limit=limit)
    db.session.flush()
    sent_n = _dispatch_due_sends(tenant, now_dt, limit=limit)
    db.session.commit()
    return {
        "s1_scheduled": s1_n,
        "s2_scheduled": s2_n,
        "s3_scheduled": s3_n,
        "dispatched": sent_n,
        "expired": int(expired_count or 0),
    }


# ---------- Public Survey Page & Response Persistence ----------
def _resolve_send_by_token(raw_token: str, *, lock: bool = False) -> tuple[SurveySend, SurveyTenant]:
    if not verify_signed_token_format(raw_token):
        raise ApiError(404, "invalid_link", "رابط التقييم غير صالح.")
    t_hash = _hash_token(raw_token)
    q = SurveySend.query.filter_by(token_hash=t_hash)
    if lock:
        q = q.with_for_update()
    send = q.first()
    if not send:
        raise ApiError(404, "invalid_link", "رابط التقييم غير صالح.")
    tenant = db.session.get(SurveyTenant, send.tenant_id)
    if not tenant:
        raise ApiError(404, "invalid_link", "رابط التقييم غير صالح.")
    return send, tenant


def _check_token_writable(send: SurveySend, *, now: datetime | None = None) -> None:
    now_dt = _as_utc(now or utcnow())
    if send.status == "completed":
        raise ApiError(409, "already_completed", "تم استلام تقييمك بالفعل، شكراً لك.")
    if send.status in ("cancelled", "skipped", "expired") or (send.expires_at and _as_utc(send.expires_at) < now_dt):
        if send.status in ("sent", "in_progress"):
            send.status = "expired"
            db.session.commit()
        raise ApiError(410, "link_expired", "انتهت صلاحية رابط التقييم.")


def _codes_by_category(agency_name: str = "") -> dict[str, list[dict[str, Any]]]:
    ensure_registry_seeded()
    rows = (
        SurveyFieldCode.query.filter_by(active=True)
        .order_by(SurveyFieldCode.category.asc(), SurveyFieldCode.sort_order.asc(), SurveyFieldCode.code.asc())
        .all()
    )
    out: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        label = r.label_ar
        if r.code == "FOUND_WITH_US" and agency_name:
            label = f"لقيته عند {agency_name}"
        out.setdefault(r.category, []).append({
            "code": r.code,
            "label": label,
            "version": r.version,
        })
    return out


def get_public_survey_payload(raw_token: str) -> dict[str, Any]:
    send, tenant = _resolve_send_by_token(raw_token)
    now_dt = _as_utc(utcnow())
    state = "open"
    if send.status == "completed":
        state = "completed"
    elif send.status in ("cancelled", "skipped", "expired") or (send.expires_at and _as_utc(send.expires_at) < now_dt):
        state = "expired"

    existing = SurveyResponse.query.filter_by(tenant_id=tenant.id, send_id=send.id).first()
    governorates_payload = []
    if send.type == "S2" and state == "open":
        ensure_registry_seeded()
        gov_rows = (
            db.session.query(Area.governorate_en, Area.governorate_ar)
            .filter(Area.active.is_(True))
            .distinct()
            .order_by(Area.governorate_ar.asc())
            .all()
        )
        governorates_payload = [{"en": r[0], "ar": r[1]} for r in gov_rows]
    return {
        "state": state,
        "survey_type": send.type,
        "tenant": {
            "name": tenant.name,
            "logo_url": tenant.logo_url,
            "brand_color": tenant.brand_color,
            "privacy_policy_url": tenant.privacy_policy_url or "/s/privacy",
        },
        "s2_live_suggestions_enabled": bool(tenant.s2_live_suggestions_enabled),
        "saved_rating": existing.rating if existing else None,
        "codes": _codes_by_category(tenant.name) if state == "open" else {},
        "governorates": governorates_payload,
        "max_note_length": MAX_NOTE_LENGTH,
    }


# ---------- Live S2 Cascading Locations & Property Suggestions ----------
_PROP_TYPE_SYNONYMS: dict[str, tuple[str, ...]] = {
    "PROP_APARTMENT": ("apartment", "شقة", "شقه", "duplex", "دوبلكس", "penthouse", "studio", "استوديو"),
    "PROP_VILLA": ("villa", "فيلا", "townhouse", "تاون هاوس", "twinhouse", "twin house", "standalone"),
    "PROP_LAND": ("land", "أرض", "ارض", "plot"),
    "PROP_SHOP": ("shop", "commercial", "محل", "تجاري", "تجارى", "office", "مكتب", "store"),
}

_BUDGET_BAND_RANGES: dict[str, tuple[float | None, float | None]] = {
    "BUDGET_UNDER_1M": (None, 1_000_000.0),
    "BUDGET_1M_2M": (1_000_000.0, 2_000_000.0),
    "BUDGET_2M_3M": (2_000_000.0, 3_000_000.0),
    "BUDGET_OVER_3M": (3_000_000.0, None),
}


def get_public_survey_locations(
    raw_token: str,
    *,
    governorate: str | None = None,
    district: str | None = None,
) -> dict[str, Any]:
    """Live server cascading location lookup for S2: Governorate -> District -> Neighborhood."""
    send, _tenant = _resolve_send_by_token(raw_token)
    _check_token_writable(send)
    ensure_registry_seeded()

    gov = str(governorate or "").strip()
    dist = str(district or "").strip()

    if not gov:
        rows = (
            db.session.query(Area.governorate_en, Area.governorate_ar)
            .filter(Area.active.is_(True))
            .distinct()
            .order_by(Area.governorate_ar.asc())
            .all()
        )
        return {"level": "governorates", "items": [{"en": r[0], "ar": r[1]} for r in rows]}

    if not dist:
        rows = (
            db.session.query(Area.district_en, Area.district_ar)
            .filter(Area.active.is_(True), Area.governorate_en == gov)
            .distinct()
            .order_by(Area.district_ar.asc())
            .all()
        )
        return {"level": "districts", "governorate": gov, "items": [{"en": r[0], "ar": r[1]} for r in rows]}

    rows = (
        Area.query.filter(
            Area.active.is_(True),
            Area.governorate_en == gov,
            Area.district_en == dist,
        )
        .order_by(Area.name_ar.asc())
        .all()
    )
    return {
        "level": "neighborhoods",
        "governorate": gov,
        "district": dist,
        "items": [{"id": a.id, "en": a.name_en, "ar": a.name_ar} for a in rows],
    }


def _apply_location_terms(query, terms: list[str]):
    cleaned = [t.strip() for t in terms if t and len(t.strip()) >= 2]
    if not cleaned:
        return query
    clauses = []
    for term in cleaned:
        like = f"%{term}%"
        clauses.append(CentralProperty.city.ilike(like))
        clauses.append(CentralProperty.address.ilike(like))
        clauses.append(CentralProperty.title.ilike(like))
    return query.filter(or_(*clauses))


def _apply_property_type(query, prop_code: str | None):
    if not prop_code or prop_code not in _PROP_TYPE_SYNONYMS:
        return query
    clauses = [CentralProperty.property_type.ilike(f"%{kw}%") for kw in _PROP_TYPE_SYNONYMS[prop_code]]
    return query.filter(or_(*clauses))


def _apply_budget_band(query, budget_code: str | None):
    if not budget_code or budget_code not in _BUDGET_BAND_RANGES:
        return query
    lo, hi = _BUDGET_BAND_RANGES[budget_code]
    query = query.filter(CentralProperty.price.isnot(None))
    if lo is not None:
        query = query.filter(CentralProperty.price >= lo)
    if hi is not None:
        query = query.filter(CentralProperty.price <= hi)
    return query


def _serialize_public_property_suggestion(prop: CentralProperty, match_tier: str) -> dict[str, Any]:
    """Return ONLY safe public listing fields — zero private/internal/contact data."""
    return {
        "code": prop.code,
        "title": prop.title,
        "property_type": prop.property_type or "",
        "transaction": prop.transaction or "sale",
        "city": prop.city or "",
        "address": prop.address or "",
        "price": float(prop.price) if prop.price is not None else None,
        "currency": prop.currency or "EGP",
        "bedrooms": prop.bedrooms,
        "bathrooms": prop.bathrooms,
        "area": float(prop.area) if prop.area is not None else None,
        "area_unit": prop.area_unit or "m2",
        "match_tier": match_tier,
    }


def get_public_survey_suggestions(
    raw_token: str,
    *,
    governorate: str | None = None,
    district: str | None = None,
    area_id: int | None = None,
    property_type: str | None = None,
    budget_band: str | None = None,
    min_results: int = 3,
    max_results: int = 6,
) -> dict[str, Any]:
    """Live server property suggestions for S2 STILL_SEARCHING.

    Suggests at least `min_results` (3) published available properties using progressive
    filter relaxation (exact -> district -> governorate -> relaxed -> featured),
    unless disabled by a permitted user via Settings (`s2_live_suggestions_enabled=False`).
    """
    send, tenant = _resolve_send_by_token(raw_token)
    _check_token_writable(send)
    if not tenant.s2_live_suggestions_enabled:
        return {"enabled": False, "items": []}

    gov_terms: list[str] = []
    dist_terms: list[str] = []
    neigh_terms: list[str] = []

    area_row = db.session.get(Area, area_id) if area_id else None
    if area_row:
        gov_terms = [area_row.governorate_ar, area_row.governorate_en]
        dist_terms = [area_row.district_ar, area_row.district_en]
        neigh_terms = [area_row.name_ar, area_row.name_en]
    else:
        gov = str(governorate or "").strip()
        dist = str(district or "").strip()
        if gov:
            sample = Area.query.filter(Area.active.is_(True), Area.governorate_en == gov).first()
            gov_terms = [sample.governorate_ar, sample.governorate_en] if sample else [gov]
        if gov and dist:
            sample_d = Area.query.filter(
                Area.active.is_(True), Area.governorate_en == gov, Area.district_en == dist
            ).first()
            dist_terms = [sample_d.district_ar, sample_d.district_en] if sample_d else [dist]

    base_q = CentralProperty.query.filter(
        CentralProperty.status == "published",
        CentralProperty.deleted_at.is_(None),
        CentralProperty.availability == "available",
    )

    tiers: list[tuple[str, list[str], str | None, str | None]] = []
    if neigh_terms:
        tiers.append(("exact", neigh_terms, property_type, budget_band))
    if dist_terms:
        tiers.append(("district", dist_terms, property_type, budget_band))
    if gov_terms:
        tiers.append(("governorate", gov_terms, property_type, budget_band))
    if property_type or budget_band:
        tiers.append(("exact" if not (neigh_terms or dist_terms or gov_terms) else "relaxed", [], property_type, budget_band))
    if neigh_terms or dist_terms or gov_terms:
        tiers.append(("nearby", neigh_terms or dist_terms or gov_terms, None, None))
        if gov_terms:
            tiers.append(("nearby", gov_terms, None, None))
    if property_type:
        tiers.append(("similar", [], property_type, None))
    tiers.append(("featured", [], None, None))

    collected: list[dict[str, Any]] = []
    seen_ids: set[int] = set()

    for tier_name, loc_terms, pt, bb in tiers:
        if len(collected) >= min_results:
            break
        q = base_q
        if seen_ids:
            q = q.filter(~CentralProperty.id.in_(seen_ids))
        if loc_terms:
            q = _apply_location_terms(q, loc_terms)
        if pt:
            q = _apply_property_type(q, pt)
        if bb:
            q = _apply_budget_band(q, bb)
        limit_now = max_results if not collected else max(0, min_results - len(collected))
        if limit_now <= 0:
            break
        rows = q.order_by(CentralProperty.published_at.desc().nullslast(), CentralProperty.id.desc()).limit(limit_now).all()
        for prop in rows:
            if prop.id not in seen_ids:
                seen_ids.add(prop.id)
                collected.append(_serialize_public_property_suggestion(prop, tier_name))

    return {"enabled": True, "items": collected}


def save_first_tap_rating(raw_token: str, data: dict[str, Any]) -> dict[str, Any]:
    """Persist star rating immediately on first tap (S1/S3) even if the buyer leaves."""
    data = services._body(data)
    send, tenant = _resolve_send_by_token(raw_token, lock=True)
    _check_token_writable(send)
    if send.type not in ("S1", "S3"):
        raise ApiError(400, "invalid_request", "Rating is only applicable to S1 and S3 surveys.")
    rating = data.get("rating")
    if isinstance(rating, bool) or not isinstance(rating, int) or not 1 <= rating <= 5:
        services._fail({"rating": "Choose a rating from 1 to 5."})

    now_dt = utcnow()
    resp = SurveyResponse.query.filter_by(tenant_id=tenant.id, send_id=send.id).first()
    if resp is None:
        resp = SurveyResponse(
            tenant_id=tenant.id,
            send_id=send.id,
            agent_id=send.agent_id,
            property_id=send.property_id,
            buyer_hash=send.buyer_hash,
            rating=rating,
            answered_at=now_dt,
        )
        db.session.add(resp)
    else:
        resp.rating = rating
        resp.updated_at = now_dt

    send.status = "in_progress"
    db.session.commit()
    return {"ok": True, "rating": rating, "status": send.status}


def _valid_codes_for(categories: tuple[str, ...]) -> set[str]:
    ensure_registry_seeded()
    rows = SurveyFieldCode.query.filter(
        SurveyFieldCode.category.in_(categories),
        SurveyFieldCode.active.is_(True),
    ).all()
    return {r.code for r in rows}


def submit_survey_response(raw_token: str, data: dict[str, Any]) -> dict[str, Any]:
    """Validate chip codes against permanent registry, store response, and finalize single-use token."""
    data = services._body(data)
    send, tenant = _resolve_send_by_token(raw_token, lock=True)
    _check_token_writable(send)

    errors: dict[str, str] = {}
    now_dt = utcnow()
    resp = SurveyResponse.query.filter_by(tenant_id=tenant.id, send_id=send.id).first()

    # Validate rating (S1/S3)
    rating = data.get("rating", resp.rating if resp else None)
    if send.type in ("S1", "S3"):
        if isinstance(rating, bool) or not isinstance(rating, int) or not 1 <= rating <= 5:
            errors["rating"] = "Choose a rating from 1 to 5."

    # Validate note (max 140 chars)
    raw_note = data.get("note", "")
    if raw_note is None:
        raw_note = ""
    if not isinstance(raw_note, str):
        errors["note"] = "Note must be text."
        note = ""
    else:
        note = raw_note.strip()
        if len(note) > MAX_NOTE_LENGTH:
            errors["note"] = f"Use at most {MAX_NOTE_LENGTH} characters."

    # Validate reason_codes[]
    raw_reasons = data.get("reason_codes", [])
    if raw_reasons is None:
        raw_reasons = []
    if not isinstance(raw_reasons, list) or any(not isinstance(c, str) for c in raw_reasons):
        errors["reason_codes"] = "reason_codes must be a list of registered codes."
        reason_codes: list[str] = []
    else:
        reason_codes = list(dict.fromkeys(c.strip() for c in raw_reasons if c.strip()))

    source_channel = None
    found_status = None
    area_id = None
    property_type = None
    budget_band = None
    match_with_description = None
    price_opinion = None
    next_step = None

    if send.type == "S1":
        allowed_reasons = _valid_codes_for(("s1_pos",) if (isinstance(rating, int) and rating >= 4) else ("s1_neg",))
        bad = [c for c in reason_codes if c not in allowed_reasons]
        if bad:
            errors["reason_codes"] = f"Unknown chip code: {bad[0]}"
        if data.get("source_channel"):
            sc = str(data["source_channel"]).strip()
            if sc not in _valid_codes_for(("source_channel",)):
                errors["source_channel"] = "Unknown source channel code."
            else:
                source_channel = sc

    elif send.type == "S2":
        fs = str(data.get("found_status") or "").strip()
        if fs not in _valid_codes_for(("s2_found",)):
            errors["found_status"] = "Choose a valid status."
        else:
            found_status = fs
        if found_status == "FOUND_ELSEWHERE":
            allowed = _valid_codes_for(("s2_elsewhere_reason",))
            bad = [c for c in reason_codes if c not in allowed]
            if bad:
                errors["reason_codes"] = f"Unknown chip code: {bad[0]}"
        else:
            reason_codes = []
        if found_status == "STILL_SEARCHING":
            if data.get("area_id") not in (None, ""):
                try:
                    aid = int(data["area_id"])
                except (TypeError, ValueError):
                    errors["area_id"] = "Invalid area."
                else:
                    area_row = db.session.get(Area, aid)
                    if not area_row or not area_row.active:
                        errors["area_id"] = "Unknown area."
                    else:
                        area_id = area_row.id
            if data.get("property_type"):
                pt = str(data["property_type"]).strip()
                if pt not in _valid_codes_for(("s2_property_type",)):
                    errors["property_type"] = "Unknown property type code."
                else:
                    property_type = pt
            if data.get("budget_band"):
                bb = str(data["budget_band"]).strip()
                if bb not in _valid_codes_for(("s2_budget_band",)):
                    errors["budget_band"] = "Unknown budget band code."
                else:
                    budget_band = bb

    elif send.type == "S3":
        if data.get("match_with_description"):
            mw = str(data["match_with_description"]).strip()
            if mw not in _valid_codes_for(("s3_match",)):
                errors["match_with_description"] = "Unknown match code."
            else:
                match_with_description = mw
        if data.get("price_opinion"):
            po = str(data["price_opinion"]).strip()
            if po not in _valid_codes_for(("s3_price",)):
                errors["price_opinion"] = "Unknown price opinion code."
            else:
                price_opinion = po
        if data.get("next_step"):
            ns = str(data["next_step"]).strip()
            if ns not in _valid_codes_for(("s3_next_step",)):
                errors["next_step"] = "Unknown next step code."
            else:
                next_step = ns
        allowed_cats = ["s1_pos" if (isinstance(rating, int) and rating >= 4) else "s1_neg"]
        if next_step == "NEXT_NOT_SUITABLE":
            allowed_cats.append("s3_not_fit_reason")
            extra_nf = data.get("not_fit_reasons")
            if isinstance(extra_nf, list):
                for item in extra_nf:
                    s_item = str(item or "").strip()
                    if s_item and s_item not in reason_codes:
                        reason_codes.append(s_item)
        allowed = _valid_codes_for(tuple(allowed_cats))
        bad = [c for c in reason_codes if c not in allowed]
        if bad:
            errors["reason_codes"] = f"Unknown chip code: {bad[0]}"

    if errors:
        services._fail(errors)

    if resp is None:
        resp = SurveyResponse(
            tenant_id=tenant.id,
            send_id=send.id,
            agent_id=send.agent_id,
            property_id=send.property_id,
            buyer_hash=send.buyer_hash,
            answered_at=now_dt,
        )
        db.session.add(resp)

    resp.rating = rating if send.type in ("S1", "S3") else None
    resp.reason_codes = reason_codes
    resp.note = note
    resp.source_channel = source_channel
    resp.found_status = found_status
    resp.area_id = area_id
    resp.property_type = property_type
    resp.budget_band = budget_band
    resp.match_with_description = match_with_description
    resp.price_opinion = price_opinion
    resp.next_step = next_step
    resp.updated_at = now_dt

    send.status = "completed"
    db.session.commit()
    return {"ok": True, "status": "completed"}


# ---------- Agent 90-Day Rating Cards (Aggregated Only; Hide Scores < 5) ----------
def get_agent_rating_summaries(
    tenant_id: int | None = None,
    *,
    days: int = AGENT_RATING_WINDOW_DAYS,
    now: datetime | None = None,
) -> dict[int, dict[str, Any]]:
    """Return per-agent aggregated rating cards over the last `days` days.

    Scores with fewer than 5 responses are strictly hidden (`avg_rating: None`).
    Individual buyer responses are never returned.
    """
    tenant = db.session.get(SurveyTenant, tenant_id) if tenant_id else get_or_create_default_tenant()
    if not tenant:
        return {}
    since = _as_utc(now or utcnow()) - timedelta(days=days)
    rows = (
        db.session.query(
            SurveyResponse.agent_id,
            func.count(SurveyResponse.id),
            func.avg(SurveyResponse.rating),
        )
        .filter(
            SurveyResponse.tenant_id == tenant.id,
            SurveyResponse.agent_id.isnot(None),
            SurveyResponse.rating.isnot(None),
            SurveyResponse.answered_at >= since,
        )
        .group_by(SurveyResponse.agent_id)
        .all()
    )
    out: dict[int, dict[str, Any]] = {}
    for agent_id, cnt, avg_val in rows:
        n = int(cnt or 0)
        hidden = n < AGENT_RATING_MIN_RESPONSES
        out[int(agent_id)] = {
            "avg_rating": None if hidden else round(float(avg_val), 2),
            "response_count": n,
            "hidden_below_threshold": hidden,
            "min_threshold": AGENT_RATING_MIN_RESPONSES,
            "window_days": days,
        }
    return out


def get_agent_rating_summary(
    agent_id: int,
    tenant_id: int | None = None,
    *,
    days: int = AGENT_RATING_WINDOW_DAYS,
    now: datetime | None = None,
) -> dict[str, Any]:
    summary = get_agent_rating_summaries(tenant_id=tenant_id, days=days, now=now).get(int(agent_id))
    if summary:
        return summary
    return {
        "avg_rating": None,
        "response_count": 0,
        "hidden_below_threshold": True,
        "min_threshold": AGENT_RATING_MIN_RESPONSES,
        "window_days": days,
    }
