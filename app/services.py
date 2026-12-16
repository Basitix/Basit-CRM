"""Business logic. Routes stay thin; everything that must be atomic lives here."""
import json
import re
from datetime import timedelta
from pathlib import Path

from flask import has_request_context, request
from sqlalchemy import func, or_, text
from sqlalchemy.exc import IntegrityError
from werkzeug.security import check_password_hash, generate_password_hash

from . import permissions as perms
from .errors import ApiError
from .extensions import db
from .models import (
    AccountChangeRequest,
    ApplicationSetting,
    AuditLog,
    OutboundJob,
    OutboundSessionLease,
    Message,
    UserAccount,
    WhatsAppPhoneNumber,
    utcnow,
)

DEFAULT_APP_NAME = "بسيط CRM"
LEGACY_APP_NAMES = ("MM Properties", "Estra")
USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")
LANGUAGE_CODES = ("en", "ar")
_DUMMY_HASH = generate_password_hash("dummy-password-for-timing")
_SENSITIVE = ("password", "token", "secret", "hash", "key")


def normalize_language(value):
    lang = str(value or "").strip().lower()
    return lang if lang in LANGUAGE_CODES else "en"


# ---------- settings ----------
def get_setting(key, default=None):
    row = db.session.get(ApplicationSetting, key)
    if not row:
        return default
    if key == "display_name" and row.value in LEGACY_APP_NAMES:
        return DEFAULT_APP_NAME
    return row.value


def set_setting(key, value):
    row = db.session.get(ApplicationSetting, key)
    if row:
        row.value = value
    else:
        db.session.add(ApplicationSetting(key=key, value=value))


def update_setting(key, default, fn):
    """Atomically read-modify-write a setting under a transaction-scoped advisory lock."""
    db.session.execute(text("SELECT pg_advisory_xact_lock(hashtext(:key))"), {"key": key})
    row = ApplicationSetting.query.filter_by(key=key).with_for_update().first()
    current = row.value if row is not None else default
    updated = fn(current)
    if updated is not current:
        if row is not None:
            row.value = updated
        else:
            db.session.add(ApplicationSetting(key=key, value=updated))
    return updated


def patch_account_settings(account, values=None, remove=()):
    if values:
        db.session.execute(text(
            "UPDATE user_accounts SET settings = COALESCE(settings, '{}'::jsonb) || CAST(:patch AS jsonb) WHERE id = :id"
        ), {"patch": json.dumps(values), "id": account.id})
    for key in remove:
        db.session.execute(text(
            "UPDATE user_accounts SET settings = COALESCE(settings, '{}'::jsonb) - :key WHERE id = :id"
        ), {"key": key, "id": account.id})
    db.session.expire(account, ["settings"])


# ---------- auth lockout limits (developer settings) ----------
AUTH_LIMITS = {"max_failed_attempts": (5, 0, 1000), "lockout_minutes": (15, 0, 10080)}


def auth_limits():
    return {k: int(get_setting("auth_" + k, d)) for k, (d, _, _) in AUTH_LIMITS.items()}


def has_active_developer():
    return UserAccount.query.filter_by(role="developer", status="active").first() is not None


def owner_change_approval_policy_setting():
    return get_setting("owner_change_approval_required", True) is True


def owner_change_approval_enabled():
    """Require developer approval for owner credential edits only when enabled AND an active developer exists."""
    return owner_change_approval_policy_setting() and has_active_developer()


def set_owner_change_approval(actor, enabled):
    if not isinstance(enabled, bool):
        _fail({"owner_change_approval_required": "Choose true or false."})
    old = owner_change_approval_policy_setting()
    set_setting("owner_change_approval_required", enabled)
    if old != enabled:
        audit("dev.owner_change_approval", actor, "setting", "owner_change_approval_required",
              {"from": old, "to": enabled})
    db.session.commit()
    return enabled


def set_auth_limits(actor, data):
    data = _body(data)
    errors, new = {}, {}
    for k, (_, lo, hi) in AUTH_LIMITS.items():
        if k in data:
            v = data[k]
            if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
                errors[k] = f"Enter a whole number from {lo} to {hi}."
            else:
                new[k] = v
    if errors:
        _fail(errors)
    old = auth_limits()
    changed = {k: {"from": old[k], "to": v} for k, v in new.items() if old[k] != v}
    for k, v in new.items():
        set_setting("auth_" + k, v)
    if changed and new.get("max_failed_attempts", old["max_failed_attempts"]) == 0:
        UserAccount.query.filter(UserAccount.locked_until.isnot(None)).update({"locked_until": None, "failed_attempts": 0})
    if changed:
        audit("dev.auth_limits", actor, "setting", "auth_limits", changed)
    db.session.commit()
    return auth_limits()


# ---------- AI traffic and retry limits (developer settings) ----------
AI_LIMITS = {"traffic_max_clients": (6, 1, 1000), "traffic_window_seconds": (60, 1, 3600),
             "retry_delay_seconds": (5, 1, 3600), "max_attempts": (5, 0, 100000)}  # 0 attempts = keep trying


def ai_limits():
    return {k: int(get_setting("ai_" + k, d)) for k, (d, _, _) in AI_LIMITS.items()}


def set_ai_limits(actor, data):
    data = _body(data)
    errors, new = {}, {}
    for k, (_, lo, hi) in AI_LIMITS.items():
        if k in data:
            v = data[k]
            if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
                errors[k] = f"Enter a whole number from {lo} to {hi}."
            else:
                new[k] = v
    if errors:
        _fail(errors)
    old = ai_limits()
    changed = {k: {"from": old[k], "to": v} for k, v in new.items() if old[k] != v}
    for k, v in new.items():
        set_setting("ai_" + k, v)
    if changed:
        audit("dev.ai_limits", actor, "setting", "ai_limits", changed)
    db.session.commit()
    return ai_limits()


# ---------- ids ----------
DEFAULT_AI_HOW_IT_WORKS = (
    "The AI processes a customer's first WhatsApp message, identifies the request, and searches only published, "
    "available properties the assigned agent is permitted to see. It drafts a reply using verified property details. "
    "Sensitive or unclear requests are sent to a person. Later messages from the same customer are handled by the agent. "
    "Depending on the configured response mode, a reply either waits for approval or is sent only after all safety checks pass."
)


def automation_settings():
    """Application-wide AI and WhatsApp behaviour. Configured by the developer, not on the owner's Settings page."""
    import os
    from . import properties as pr
    g = get_setting
    provider = str(g("whatsapp_provider", "official") or "official").strip().lower()
    if provider not in ("official", "evolution"):
        provider = "official"
    return {"ai_enabled": g("ai_enabled", False), "ai_mode": g("ai_mode", "approval"),
            "ai_model": g("ai_model", "") or os.environ.get("GEMINI_MODEL", ""), "ai_confidence": g("ai_confidence", 0.85),
            "whatsapp_visibility": g("whatsapp_visibility", "assigned"),
            "whatsapp_provider": provider,
            "evolution_base_url": g("evolution_base_url", "") or os.environ.get("EVOLUTION_API_BASE_URL", "http://127.0.0.1:8080"),
            "ai_how_it_works": g("ai_how_it_works", DEFAULT_AI_HOW_IT_WORKS),
            "ai_property_parse_prompt": pr.get_ai_property_parse_prompt(),
            "owner_change_approval_required": owner_change_approval_policy_setting(),
            "owner_change_approval_effective": owner_change_approval_enabled(),
            "default_ai_property_parse_prompt": pr.DEFAULT_AI_PROPERTY_PARSE_PROMPT}


def allocate_id(scope):
    """Atomic, never-decreasing counter. The row lock is held until the caller commits,
    so concurrent callers are serialized and no value is ever handed out twice."""
    return db.session.execute(
        text("INSERT INTO id_counters (scope, last_value) VALUES (:s, 1) "
             "ON CONFLICT (scope) DO UPDATE SET last_value = id_counters.last_value + 1 "
             "RETURNING last_value"), {"s": scope}).scalar_one()


def next_account_code():
    return f"A{allocate_id('account'):03d}"


# ---------- audit ----------
def _scrub(value):
    if isinstance(value, dict):
        return {k: ("[redacted]" if any(s in k.lower() for s in _SENSITIVE) else _scrub(v))
                for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_scrub(v) for v in value]
    return value


def audit(action, actor=None, target_type=None, target_id=None, summary=None):
    """Adds an audit row to the current transaction (commits with the operation)."""
    ip = request.remote_addr if has_request_context() else None
    db.session.add(AuditLog(actor_code=actor.account_code if actor else None, action=action,
                            target_type=target_type, target_id=target_id,
                            summary=_scrub(summary or {}), ip=ip))


# ---------- validation ----------
def _body(data):
    if not isinstance(data, dict):
        raise ApiError(400, "invalid_json", "Request body must be a JSON object.")
    return data


def _fail(errors):
    raise ApiError(400, "validation_failed", "Check the highlighted fields.", errors)


def check_password(value, errors, field="password"):
    if not isinstance(value, str) or len(value) < 8:
        errors[field] = "Use at least 8 characters."
    elif len(value) > 128:
        errors[field] = "Use at most 128 characters."


def check_username(value, errors):
    if not isinstance(value, str) or not USERNAME_RE.match(value):
        errors["username"] = "3-32 characters: letters, numbers, dot, dash, underscore."


def check_text(data, field, max_len, errors, required=False):
    v = data.get(field)
    if v is None or (isinstance(v, str) and not v.strip()):
        if required:
            errors[field] = "This field is required."
        return ""
    if not isinstance(v, str) or len(v.strip()) > max_len:
        errors[field] = f"Use at most {max_len} characters."
        return ""
    return v.strip()


# ---------- serialization ----------
def iso(dt):
    return dt.isoformat() if dt else None


DEFAULT_NOTIFICATION_SETTINGS = {
    "in_app": True,
    "system": True,
    "sound": False,
    "show_preview": True,
    "dnd": False,
    "muted_chats": {},
}


def normalize_notification_settings(raw):
    src = raw if isinstance(raw, dict) else {}
    out = dict(DEFAULT_NOTIFICATION_SETTINGS)
    for k in ("in_app", "system", "sound", "show_preview", "dnd"):
        if k in src and isinstance(src[k], bool):
            out[k] = src[k]
    muted_raw = src.get("muted_chats")
    muted = {}
    if isinstance(muted_raw, dict):
        for cid, val in list(muted_raw.items())[:200]:
            key = str(cid).strip()
            if not key:
                continue
            if val == "always" or val is True:
                muted[key] = "always"
            elif isinstance(val, str) and len(val) <= 40:
                muted[key] = val
    out["muted_chats"] = muted
    return out


def serialize(u, viewer=None):
    settings = dict(u.settings or {}) if isinstance(u.settings, dict) else {}
    out = {"code": u.account_code, "username": u.username, "display_name": u.display_name,
           "contact_info": u.contact_info, "role": u.role, "status": u.status,
           "permissions": perms.effective(u), "perm_version": int(getattr(u, "perm_version", 1) or 1),
           "must_change_password": u.must_change_password,
           "language": normalize_language(settings.get("language")),
           "notification_settings": normalize_notification_settings(settings.get("notifications")),
           "last_login_at": iso(u.last_login_at), "created_at": iso(u.created_at),
           "locked": bool(u.locked_until and u.locked_until > utcnow())}
    if viewer is not None and getattr(viewer, "role", None) == "owner" and u.role == "agent" and u.status != "deleted":
        from . import secrets_store
        out["agent_password"] = secrets_store.get_secret(f"agent_pw:{u.account_code}")
    return out


# ---------- accounts ----------
def find_live_by_username(username):
    return (UserAccount.query.filter(func.lower(UserAccount.username) == username.strip().lower(),
                                     UserAccount.status != "deleted").first())


def _commit_unique(errors_field="username"):
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        raise ApiError(409, "conflict", "That username is already in use.", {errors_field: "Already in use."})


def create_account(actor, data):
    data = _body(data)
    errors = {}
    username = data.get("username")
    check_username(username, errors)
    check_password(data.get("password"), errors)
    display = check_text(data, "display_name", 80, errors, required=True)
    contact = check_text(data, "contact_info", 120, errors)
    requested = _perm_list(data.get("permissions", []), errors)
    if errors:
        _fail(errors)
    wanted = set(perms.default_keys()) | set(requested)  # everyday permissions are automatic; the owner adds optional ones
    granted = [k for k in perms.KEYS if k in wanted]
    if find_live_by_username(username):
        raise ApiError(409, "conflict", "That username is already in use.", {"username": "Already in use."})
    u = UserAccount(account_code=next_account_code(), username=username, display_name=display,
                    contact_info=contact, role="agent", status="active", permissions=granted,
                    password_hash=generate_password_hash(data["password"]), settings={"language": "en"})
    db.session.add(u)
    db.session.flush()
    from . import secrets_store
    secrets_store.set_secret(f"agent_pw:{u.account_code}", data["password"])
    from .integrations import evolution
    if evolution.is_evolution_active() and u.role in ("owner", "agent"):
        evolution.ensure_line_for_account(u)
    audit("account.create", actor, "account", u.account_code,
          {"username": u.username, "permissions": granted})
    _commit_unique()
    return u


def _perm_list(value, errors):
    if not isinstance(value, list) or any(not isinstance(p, str) for p in value):
        errors["permissions"] = "Permissions must be a list."
        return []
    unknown = sorted(set(value) - set(perms.KEYS))
    if unknown:
        errors["permissions"] = f"Unknown permission: {unknown[0]}"
    return [k for k in perms.KEYS if k in value]  # canonical order, de-duplicated


def get_account(code, actor=None):
    u = UserAccount.query.filter_by(account_code=code).first()
    # the developer account is invisible to everyone but the developer
    if not u or (u.role == "developer" and (actor is None or actor.role != "developer")):
        raise ApiError(404, "not_found", "Account not found.")
    return u


def list_accounts(actor, status="", term=""):
    q = UserAccount.query.filter(UserAccount.role != "developer")
    q = q.filter(UserAccount.status == status) if status in ("active", "disabled", "deleted") else q.filter(UserAccount.status != "deleted")
    if term:
        like = f"%{term}%"
        q = q.filter(UserAccount.username.ilike(like) | UserAccount.display_name.ilike(like) | UserAccount.account_code.ilike(like))
    return q.order_by(UserAccount.id).all()


def _require_editable(u):
    if u.status == "deleted":
        raise ApiError(409, "account_deleted", "This account was deleted and can no longer change.")


def update_account(actor, u, data):
    data = _body(data)
    _require_editable(u)
    if u.role == "developer":
        raise ApiError(403, "forbidden", "The developer account is not managed here.")
    if actor.role == "developer" and "permissions" in data:
        raise ApiError(403, "forbidden", "Permissions are managed by the owner.")
    errors, changes = {}, {}
    change_requested = False
    if "display_name" in data:
        v = check_text(data, "display_name", 80, errors, required=True)
        if v and v != u.display_name:
            changes["display_name"] = [u.display_name, v]
            u.display_name = v
    if "contact_info" in data:
        v = check_text(data, "contact_info", 120, errors)
        if v != u.contact_info:
            changes["contact_info"] = True
            u.contact_info = v
    if "username" in data and data["username"] != u.username:
        check_username(data["username"], errors)
        other = find_live_by_username(str(data["username"]))
        if not errors.get("username") and other and other.id != u.id:
            errors["username"] = "Already in use."
        if not errors.get("username"):
            if actor.role == "owner" and u.role == "owner" and owner_change_approval_enabled():
                existing = AccountChangeRequest.query.filter_by(account_id=u.id, change_type="username", status="pending").first()
                if existing:
                    existing.old_value = u.username
                    existing.new_value = str(data["username"])
                    existing.requested_by_code = actor.account_code
                    existing.requested_at = utcnow()
                else:
                    db.session.add(AccountChangeRequest(
                        account_id=u.id,
                        change_type="username",
                        old_value=u.username,
                        new_value=str(data["username"]),
                        status="pending",
                        requested_by_code=actor.account_code,
                    ))
                change_requested = True
                audit("account.change_requested", actor, "account", u.account_code,
                      {"change_type": "username", "from": u.username, "to": str(data["username"])})
            else:
                changes["username"] = [u.username, data["username"]]
                u.username = data["username"]
    if "permissions" in data:
        if u.role == "owner":
            errors["permissions"] = "The owner always holds every permission."
        else:
            asked = _perm_list(data["permissions"], errors)
            if not errors.get("permissions"):
                old = list(u.permissions or [])
                opt = set(perms.optional_keys())
                # the owner's list covers the optional permissions only; everything else the account holds is kept
                kept = {k for k in old if k not in opt}
                new = [k for k in perms.KEYS if k in kept or (k in opt and k in asked)]
                if new != old:
                    changes["permissions"] = {"added": sorted(set(new) - set(old)),
                                              "removed": sorted(set(old) - set(new))}
                    u.permissions = new
                    u.perm_version = int(u.perm_version or 1) + 1
    if "language" in data:
        lang = str(data.get("language", "")).strip().lower()
        if lang not in LANGUAGE_CODES:
            errors["language"] = "Choose English or Arabic."
        else:
            old_lang = normalize_language((u.settings or {}).get("language"))
            if lang != old_lang:
                patch_account_settings(u, {"language": lang})
                changes["language"] = [old_lang, lang]
    if errors:
        _fail(errors)
    u._last_change_requested = change_requested
    if changes:
        audit("account.update", actor, "account", u.account_code, changes)
        _commit_unique()
    elif change_requested:
        _commit_unique()
    return u


def _block_jobs_query(jobs_query, reason_code: str, reason_detail: str):
    jobs = (
        jobs_query.filter(OutboundJob.state.in_(("queued", "uncertain", "processing")))
        .order_by(OutboundJob.id.asc())
        .with_for_update()
        .all()
    )
    cancelled_job_ids = set()
    code = reason_code[:64]
    detail = reason_detail[:1000]
    for job in jobs:
        job.state = "blocked"
        job.error_code = code
        job.error_detail = detail
        job.claimed_by = None
        job.lease_expires_at = None
        cancelled_job_ids.add(job.id)
        if job.message_id:
            msg = db.session.get(Message, job.message_id)
            if msg:
                msg.status = "failed"
                msg.error = detail[:500]
                meta = dict(msg.meta or {})
                meta["outbound_job_state"] = "blocked"
                meta["blocked_reason"] = code
                msg.meta = meta
    if cancelled_job_ids:
        leases = (
            OutboundSessionLease.query.filter(OutboundSessionLease.job_id.in_(cancelled_job_ids))
            .order_by(OutboundSessionLease.session.asc())
            .with_for_update()
            .all()
        )
        for lease in leases:
            lease.job_id = None
            lease.claimed_by = None
            lease.lease_expires_at = None
            lease.updated_at = utcnow()
    return cancelled_job_ids


def block_line_outbound_jobs(line: WhatsAppPhoneNumber | None, reason: str = "line_deauthorized"):
    """Block pending/claimed outbound jobs tied to a cleared or deactivated WhatsApp line."""
    if not line:
        return set()
    from .integrations import evolution

    conds = []
    if line.agent_id:
        conds.extend([OutboundJob.account_id == line.agent_id, OutboundJob.agent_id == line.agent_id])
    inst_name = evolution.get_instance_name(line)
    if inst_name:
        conds.append(OutboundJob.session == inst_name)
    if line.phone_number_id:
        conds.append(OutboundJob.session == f"official:{line.phone_number_id}")
    if not conds:
        return set()
    return _block_jobs_query(
        OutboundJob.query.filter(or_(*conds)),
        reason,
        f"WhatsApp line deauthorized: {reason}",
    )


def deauthorize_account(u, reason):
    """Deactivate an account's WhatsApp line and block its pending/claimed outbound work.

    Locks rows in canonical order: UserAccount -> WhatsAppPhoneNumber -> OutboundJob -> OutboundSessionLease.
    """
    db.session.query(UserAccount).filter_by(id=u.id).with_for_update().one()
    line = db.session.query(WhatsAppPhoneNumber).filter_by(agent_id=u.id).with_for_update().first()
    if line:
        line.active = False
        from .integrations import evolution
        inst_name = evolution.get_instance_name(line)
        if inst_name:
            set_setting(f"evo_inst_owner_{inst_name}", None)
            redis_del = getattr(evolution, "_redis_del_route", None)
            if callable(redis_del):
                try:
                    redis_del(f"evo_route:instance:{inst_name}")
                except Exception:
                    pass
        if evolution.is_evolution_active() and inst_name:
            try:
                evolution.logout_line(line, delete_instance=True)
            except Exception:
                set_setting(f"wa_line_{line.id}_evolution_instance", "")

    _block_jobs_query(
        OutboundJob.query.filter(or_(OutboundJob.account_id == u.id, OutboundJob.agent_id == u.id)),
        f"account_{reason}",
        f"Account deauthorized: {reason}",
    )


def reactivate_account(u):
    """Restore a re-enabled account's line and requeue jobs blocked only by account deauthorization."""
    line = db.session.query(WhatsAppPhoneNumber).filter_by(agent_id=u.id).with_for_update().first()
    if line:
        line.active = True
    jobs = (
        OutboundJob.query.filter(
            or_(OutboundJob.account_id == u.id, OutboundJob.agent_id == u.id),
            OutboundJob.state == "blocked",
            OutboundJob.error_code.like("account_%"),
        )
        .order_by(OutboundJob.id.asc())
        .with_for_update()
        .all()
    )
    for job in jobs:
        job.state = "queued"
        job.error_code = None
        job.error_detail = None
        job.next_attempt_at = utcnow()
        job.claimed_by = None
        job.lease_expires_at = None
        if job.message_id:
            msg = db.session.get(Message, job.message_id)
            if msg:
                if msg.status == "failed":
                    msg.status = "pending"
                    msg.error = ""
                meta = dict(msg.meta or {})
                meta["outbound_job_state"] = "queued"
                meta.pop("blocked_reason", None)
                msg.meta = meta


def request_password_change(actor, u, new_password, *, error_field="password"):
    errors = {}
    check_password(new_password, errors, error_field)
    if errors:
        _fail(errors)
    existing = AccountChangeRequest.query.filter_by(account_id=u.id, change_type="password", status="pending").first()
    from . import secrets_store
    if existing:
        existing.proposed_password_hash = generate_password_hash(new_password)
        existing.requested_by_code = actor.account_code
        existing.requested_at = utcnow()
        # Clean up any legacy reversible secret if one existed from an older build; owner passwords are hash-only.
        secrets_store.delete_secret(f"account_change_password:{existing.id}")
    else:
        existing = AccountChangeRequest(
            account_id=u.id,
            change_type="password",
            proposed_password_hash=generate_password_hash(new_password),
            status="pending",
            requested_by_code=actor.account_code,
        )
        db.session.add(existing)
        db.session.flush()
    audit("account.change_requested", actor, "account", u.account_code,
          {"change_type": "password"})
    db.session.commit()
    return {"status": "pending", "change_type": "password"}


def reset_password(actor, u, new_password, current_password=None):
    _require_editable(u)
    errors = {}
    check_password(new_password, errors, "password")
    if u.role == "developer":
        raise ApiError(403, "forbidden", "You cannot reset this account's password.")
    if errors:
        _fail(errors)
    if u.role == "owner" and actor.role == "owner":
        if not isinstance(current_password, str) or not check_password_hash(u.password_hash, current_password):
            _fail({"current_password": "Current password is incorrect."})
        owner_errors = {}
        if isinstance(new_password, str) and new_password.strip().lower() == "admin":
            owner_errors["password"] = "Choose a password other than the default."
        if isinstance(new_password, str) and new_password == current_password:
            owner_errors["password"] = "Choose a different password."
        if owner_errors:
            _fail(owner_errors)
        if not u.must_change_password and owner_change_approval_enabled():
            return request_password_change(actor, u, new_password, error_field="password")
        change_owner_password(u, current_password, new_password, bypass_approval=True)
        return {"ok": True, "status": "applied"}
    u.password_hash = generate_password_hash(new_password)
    u.must_change_password = False
    u.session_version += 1  # signs the account out everywhere
    u.failed_attempts, u.locked_until = 0, None
    if u.role == "agent":
        deauthorize_account(u, "password_reset")
        from . import secrets_store
        secrets_store.set_secret(f"agent_pw:{u.account_code}", new_password)
    audit("account.password_reset", actor, "account", u.account_code)
    db.session.commit()
    return {"ok": True, "status": "applied"}


def set_status(actor, u, status):
    _require_editable(u)
    if u.role == "developer" or (u.role == "owner" and actor.role != "developer"):
        raise ApiError(403, "forbidden", "You cannot disable this account.")
    if u.status == status:
        return u
    u.status = status
    u.session_version += 1
    u.disabled_at = utcnow() if status == "disabled" else None
    if status == "disabled":
        deauthorize_account(u, "disabled")
    if status == "active":
        u.failed_attempts, u.locked_until = 0, None
        reactivate_account(u)
    audit("account.disable" if status == "disabled" else "account.enable", actor, "account", u.account_code)
    db.session.commit()
    return u


def delete_account(actor, u):
    """Soft delete: the row, its permanent account code and every audit reference remain,
    so IDs are never reused and historical records stay resolvable."""
    _require_editable(u)
    if u.role != "agent" or actor.role != "owner":
        raise ApiError(403, "forbidden", "Only the owner can delete agent accounts.")
    u.status, u.deleted_at = "deleted", utcnow()
    u.session_version += 1
    deauthorize_account(u, "deleted")
    if u.role == "agent":
        from . import secrets_store
        secrets_store.delete_secret(f"agent_pw:{u.account_code}")
    audit("account.delete", actor, "account", u.account_code, {"username": u.username})
    db.session.commit()


# ---------- authentication ----------
def authenticate(username, password):
    u = find_live_by_username(username) if isinstance(username, str) else None
    ok = check_password_hash(u.password_hash if u else _DUMMY_HASH, password if isinstance(password, str) else "")
    now = utcnow()
    limits = auth_limits()
    max_failed = int(limits["max_failed_attempts"])
    lock_minutes = int(limits["lockout_minutes"])
    if u and u.role != "owner" and u.locked_until and u.locked_until > now:
        audit("auth.login_blocked", None, "account", u.account_code)
        db.session.commit()
        raise ApiError(429, "locked", "Too many failed attempts. Try again in a few minutes.")
    if not (u and ok):
        if u and u.role != "owner":
            if max_failed > 0:
                u.failed_attempts += 1
                if u.failed_attempts >= max_failed:
                    u.locked_until, u.failed_attempts = now + timedelta(minutes=lock_minutes), 0
            else:
                u.failed_attempts = 0
                u.locked_until = None
        audit("auth.login_failed", None, "account" if u else None, u.account_code if u else None)
        db.session.commit()
        raise ApiError(401, "invalid_credentials", "Invalid username or password.")
    if u.status != "active":
        audit("auth.login_disabled", None, "account", u.account_code)
        db.session.commit()
        raise ApiError(403, "account_disabled", "This account is disabled. Contact the owner.")
    u.failed_attempts, u.locked_until, u.last_login_at = 0, None, now
    audit("auth.login", u, "account", u.account_code)
    db.session.commit()
    return u


def list_account_change_requests(actor):
    if actor.role != "developer":
        raise ApiError(403, "forbidden", "Only the developer can review account changes.")
    rows = AccountChangeRequest.query.filter_by(status="pending").order_by(AccountChangeRequest.requested_at.desc()).all()
    accounts = {u.id: u for u in UserAccount.query.filter(UserAccount.id.in_([r.account_id for r in rows])).all()} if rows else {}
    return [{
        "id": r.id,
        "account_code": accounts[r.account_id].account_code if r.account_id in accounts else None,
        "account_name": accounts[r.account_id].display_name if r.account_id in accounts else None,
        "change_type": r.change_type,
        "old_value": r.old_value,
        "new_value": r.new_value,
        "requested_by_code": r.requested_by_code,
        "requested_at": iso(r.requested_at),
    } for r in rows]


def list_pending_requests_for_account(u):
    if not u:
        return []
    rows = (
        AccountChangeRequest.query.filter_by(account_id=u.id, status="pending")
        .order_by(AccountChangeRequest.requested_at.desc())
        .all()
    )
    return [{
        "id": r.id,
        "change_type": r.change_type,
        "old_value": r.old_value,
        "new_value": r.new_value,
        "status": r.status,
        "requested_at": iso(r.requested_at),
    } for r in rows]


def approve_account_change(actor, request_id):
    if actor.role != "developer":
        raise ApiError(403, "forbidden", "Only the developer can approve account changes.")
    r = db.session.get(AccountChangeRequest, request_id)
    if not r or r.status != "pending":
        raise ApiError(404, "not_found", "Pending account change not found.")
    u = db.session.get(UserAccount, r.account_id)
    if not u or u.status == "deleted":
        raise ApiError(409, "account_deleted", "This account is no longer editable.")
    if r.change_type == "username":
        if not r.new_value:
            raise ApiError(400, "validation_failed", "Missing requested username.")
        username_errors = {}
        check_username(r.new_value, username_errors)
        if username_errors:
            raise ApiError(400, "validation_failed", "The requested username is invalid.", username_errors)
        other = find_live_by_username(r.new_value)
        if other and other.id != u.id:
            raise ApiError(409, "conflict", "The requested username is already in use.")
        u.username = r.new_value
        changes = {"username": [r.old_value, r.new_value]}
    elif r.change_type == "password":
        if not r.proposed_password_hash:
            raise ApiError(400, "validation_failed", "Missing requested password.")
        from . import secrets_store
        u.password_hash = r.proposed_password_hash
        u.must_change_password = False
        u.session_version += 1
        u.failed_attempts, u.locked_until = 0, None
        # Owner/developer password changes intentionally preserve persistent WhatsApp pairing & outbound jobs
        # and never write owner credentials into reversible agent_pw:* secrets.
        if u.role == "agent":
            deauthorize_account(u, "password_reset_approved")
        else:
            secrets_store.delete_secret(f"agent_pw:{u.account_code}")
        secrets_store.delete_secret(f"account_change_password:{r.id}")
        changes = {"password": "changed"}
    else:
        raise ApiError(400, "invalid_request", "Unknown change type.")
    r.status = "approved"
    r.reviewed_by_code = actor.account_code
    r.reviewed_at = utcnow()
    audit("account.change_approved", actor, "account", u.account_code, {**changes, "request_id": r.id})
    db.session.commit()
    return r


def reject_account_change(actor, request_id):
    if actor.role != "developer":
        raise ApiError(403, "forbidden", "Only the developer can reject account changes.")
    r = db.session.get(AccountChangeRequest, request_id)
    if not r or r.status != "pending":
        raise ApiError(404, "not_found", "Pending account change not found.")
    if r.change_type == "password":
        from . import secrets_store
        secrets_store.delete_secret(f"account_change_password:{r.id}")
    r.status = "rejected"
    r.reviewed_by_code = actor.account_code
    r.reviewed_at = utcnow()
    u = db.session.get(UserAccount, r.account_id)
    audit("account.change_rejected", actor, "account", u.account_code if u else str(r.account_id),
          {"request_id": r.id, "change_type": r.change_type})
    db.session.commit()
    return r


def change_owner_password(u, current, new, *, bypass_approval=False):
    """Owner and developer change their own password here; agents never can."""
    if u.role not in ("owner", "developer"):
        raise ApiError(403, "forbidden", "Only the owner can change a password.")
    errors = {}
    if not (isinstance(current, str) and check_password_hash(u.password_hash, current)):
        errors["current_password"] = "Current password is incorrect."
    check_password(new, errors, "new_password")
    if isinstance(new, str) and new.strip().lower() == "admin":
        errors["new_password"] = "Choose a password other than the default."
    if not errors and new == current:
        errors["new_password"] = "Choose a different password."
    if errors:
        _fail(errors)
    if u.role == "owner" and not bypass_approval and not u.must_change_password and owner_change_approval_enabled():
        return request_password_change(u, u, new, error_field="new_password")
    u.password_hash = generate_password_hash(new)
    u.must_change_password = False
    u.session_version += 1
    audit("auth.owner_password_changed", u, "account", u.account_code)
    db.session.commit()
    return {"ok": True, "status": "applied"}


# ---------- installation ----------
def bootstrap_owner():
    """Create the default owner exactly once. Safe to call on every start and from many
    processes at once: an advisory lock serializes it and a setting records completion."""
    db.session.execute(text("SELECT pg_advisory_xact_lock(727001)"))
    if get_setting("initial_setup_done") or UserAccount.query.filter_by(role="owner").first():
        set_setting("initial_setup_done", True)
        db.session.commit()
        return False
    owner = UserAccount(account_code=next_account_code(), username="Admin", display_name="Owner",
                        role="owner", status="active", must_change_password=True,
                        password_hash=generate_password_hash("Admin"))
    db.session.add(owner)
    set_setting("initial_setup_done", True)
    set_setting("display_name", DEFAULT_APP_NAME)
    db.session.flush()
    audit("system.owner_created", None, "account", owner.account_code)
    db.session.commit()
    return True


def create_developer(username, password):
    """Create the single developer account (CLI only)."""
    errors = {}
    check_username(username, errors)
    check_password(password, errors)
    if errors:
        raise ValueError(" ".join(errors.values()))
    if UserAccount.query.filter_by(role="developer").first():
        raise ValueError("A developer account already exists.")
    if find_live_by_username(username):
        raise ValueError("That username is already in use.")
    dev = UserAccount(account_code=next_account_code(), username=username, display_name="Developer", role="developer",
                      status="active", password_hash=generate_password_hash(password))
    db.session.add(dev)
    db.session.flush()
    audit("system.developer_created", None, "account", dev.account_code)
    db.session.commit()
    return dev


def startup(app):
    """Apply migrations (unless MM_AUTO_MIGRATE=0) and run first-time setup."""
    if app.config["AUTO_MIGRATE"]:
        from flask_migrate import upgrade
        upgrade(directory=str(Path(app.root_path).parent / "migrations"))
    try:
        from . import outbound_queue
        outbound_queue.recover_expired_processing_jobs(expire_all=not app.config.get("TESTING"))
    except Exception:
        db.session.rollback()
    return bootstrap_owner()
