"""Developer-only endpoints. The developer account has no access to owner data (properties, conversations, tasks)."""
import logging
import re
import secrets

from flask import Blueprint, current_app, jsonify, request

from .. import messaging as ms, secrets_store as vault, services, workflow as wf
from ..auth import current_user, developer_required, staff_required
from ..errors import ApiError
from ..extensions import db
from ..integrations import brightdata, evolution, whatsapp as wa
from ..models import Message, UserAccount, WhatsAppPhoneNumber, utcnow

_trace = logging.getLogger("mm.api")

bp = Blueprint("developer", __name__, url_prefix="/api/dev")
SECRET_FIELDS = {"access_token": ("whatsapp_access_token", 20, 1000), "app_secret": ("meta_app_secret", 16, 128),
                 "verify_token": ("whatsapp_verify_token", 12, 100)}


def _secret_error(field, v):
    """Validation for an agent line's credentials."""
    name, lo, hi = SECRET_FIELDS[field]
    ok = isinstance(v, str) and lo <= len(v.strip()) <= hi and not re.search(r"\s", v.strip())
    if field == "verify_token" and ok:
        ok = bool(re.fullmatch(r"[A-Za-z0-9_.\-]+", v.strip()))
    if ok:
        return None
    return f"Enter {lo}-{hi} characters without spaces." + (" Letters, numbers, dot, dash and underscore only." if field == "verify_token" else "")


def _save_ids(d, prefix, errors):
    """App ID and WhatsApp Business Account ID are identifiers, not secrets; they enable the diagnostics below."""
    changed = []
    for field in ("app_id", "waba_id"):
        if field in d:
            v = d[field]
            if v in ("", None):
                services.set_setting(prefix + field, "")
            elif isinstance(v, str) and re.fullmatch(r"\d{5,30}", v.strip()):
                services.set_setting(prefix + field, v.strip())
                changed.append(field)
            else:
                errors[field] = "Digits only (5-30), copied from the Meta dashboard."
    return changed


def _json():
    d = request.get_json(silent=True)
    if not isinstance(d, dict):
        raise ApiError(400, "invalid_json", "Request body must be a JSON object.")
    return d


@bp.get("/overview")
@developer_required
def overview():
    from .. import ai
    evo_cfg = evolution.config()
    return jsonify(app_name=services.get_setting("display_name", services.DEFAULT_APP_NAME),
                   limits=services.ai_limits(), auth_limits=services.auth_limits(),
                   traffic=ai.traffic_snapshot(), automation=services.automation_settings(),
                   whatsapp_provider=evolution.active_provider(),
                   evolution={"base_url": evo_cfg["base_url"], "has_api_key": bool(evo_cfg["api_key"]),
                              "webhook_url": evolution.resolve_webhook_url(request.host_url, cfg=evo_cfg)},
                   brightdata=brightdata.public_summary(),
                   whatsapp_problem=services.get_setting("wa_last_error"),
                   lines_ready=sum(1 for a in UserAccount.query.filter_by(role="agent", status="active")
                                   if ms.own_line(a) and ms.setup_state(ms.own_line(a))["complete"]),
                   license={"available": False, "note": "License management will be added later."})


@bp.put("/whatsapp-provider")
@staff_required
def whatsapp_provider_put():
    d = _json()
    errors = {}
    changed = {}
    if "provider" in d or "whatsapp_provider" in d:
        raw_p = str(d.get("provider") if "provider" in d else d.get("whatsapp_provider") or "").strip().lower()
        if raw_p not in ("official", "evolution"):
            errors["provider"] = "Choose official or evolution."
        else:
            old_p = evolution.active_provider()
            services.set_setting("whatsapp_provider", raw_p)
            if old_p != raw_p:
                changed["whatsapp_provider"] = {"from": old_p, "to": raw_p}
    if "evolution_base_url" in d:
        url = str(d.get("evolution_base_url") or "").strip().rstrip("/")
        if url and not re.match(r"^https?://[^\s]+$", url):
            errors["evolution_base_url"] = "Enter a valid http:// or https:// URL."
        else:
            services.set_setting("evolution_base_url", url)
            changed["evolution_base_url"] = url or "(default)"
    if "evolution_api_key" in d:
        key = str(d.get("evolution_api_key") or "").strip()
        if key:
            vault.set_secret("evolution_api_key", key)
            changed["evolution_api_key"] = "updated"
    if errors:
        db.session.rollback()
        services._fail(errors)
    active = evolution.active_provider()
    if active == "evolution":
        evolution.ensure_all_account_instances()
    if changed:
        services.audit("dev.whatsapp_provider", current_user(), "integration", "whatsapp_provider", changed)
    db.session.commit()
    _trace.info("WhatsApp provider -> %s (changed=%s)", active, ",".join(changed.keys()) or "none")
    evo_cfg = evolution.config()
    resolved_wh = evolution.resolve_webhook_url(request.host_url, cfg=evo_cfg)
    evo_status = None
    if active == "evolution" and not current_app.config.get("TESTING"):
        evo_status = evolution.test_server_connection(evo_cfg, timeout=(1.5, 3))
        if evo_status.get("ok"):
            evolution.repair_webhooks_for_active_lines(webhook_url=resolved_wh, cfg=evo_cfg)
            _trace.info("Evolution server ready at %s (%s instance(s))", evo_status.get("base_url"), evo_status.get("count", 0))
        else:
            _trace.warning("Evolution server check failed at %s: %s", evo_status.get("base_url"), evo_status.get("error"))
    return jsonify(whatsapp_provider=active,
                   evolution={"base_url": evo_cfg["base_url"], "has_api_key": bool(evo_cfg["api_key"]),
                              "webhook_url": resolved_wh},
                   evolution_status=evo_status,
                   automation=services.automation_settings())


@bp.put("/account-change-policy")
@developer_required
def account_change_policy():
    d = _json()
    enabled = d.get("owner_change_approval_required")
    if not isinstance(enabled, bool):
        raise ApiError(400, "validation_failed", "owner_change_approval_required must be true or false.",
                        {"owner_change_approval_required": "Choose true or false."})
    value = services.set_owner_change_approval(current_user(), enabled)
    return jsonify(owner_change_approval_required=value)


@bp.get("/account-change-requests")
@developer_required
def account_change_requests():
    return jsonify(requests=services.list_account_change_requests(current_user()))


@bp.post("/account-change-requests/<int:request_id>/approve")
@developer_required
def approve_account_change(request_id):
    r = services.approve_account_change(current_user(), request_id)
    return jsonify(ok=True, request={"id": r.id, "status": r.status, "change_type": r.change_type})


@bp.post("/account-change-requests/<int:request_id>/reject")
@developer_required
def reject_account_change(request_id):
    r = services.reject_account_change(current_user(), request_id)
    return jsonify(ok=True, request={"id": r.id, "status": r.status, "change_type": r.change_type})


@bp.post("/evolution/test")
@staff_required
def evolution_test():
    _trace.info("Testing Evolution API connection...")
    res = evolution.test_server_connection()
    if not res.get("ok"):
        _trace.warning("Evolution API test failed: %s", res.get("error"))
        raise ApiError(502, "evolution_unreachable", res.get("error") or "Could not reach Evolution API server.")
    _trace.info("Evolution API test OK: %s (%s instance(s))", res.get("base_url"), res.get("count", 0))
    return jsonify(res)


@bp.get("/evolution/health")
@developer_required
def evolution_health():
    return jsonify(evolution.health_summary())


@bp.post("/evolution/retry-failed")
@developer_required
def evolution_retry_failed():
    data = _json()
    retry_res = evolution.retry_failed_webhook_events(limit=min(int(data.get("webhook_limit", 50) or 50), 200))
    archive_res = evolution.archive_pending_media(limit=min(int(data.get("media_limit", 10) or 10), 50))
    services.audit("dev.evolution_recover", current_user(), "integration", "evolution", {**retry_res, **archive_res})
    db.session.commit()
    return jsonify({"ok": True, "webhooks": retry_res, "media_archive": archive_res})


@bp.put("/auth-limits")
@developer_required
def auth_limits():
    return jsonify(auth_limits=services.set_auth_limits(current_user(), _json()))


@bp.put("/ai-limits")
@developer_required
def ai_limits():
    return jsonify(limits=services.set_ai_limits(current_user(), _json()))


@bp.put("/ai-how-it-works")
@developer_required
def ai_how_it_works():
    data, errors = _json(), {}
    content = services.check_text(data, "content", 5000, errors, required=True)
    if errors:
        services._fail(errors)
    previous = services.get_setting("ai_how_it_works", services.DEFAULT_AI_HOW_IT_WORKS)
    if previous != content:
        services.set_setting("ai_how_it_works", content)
        services.audit("dev.ai_how_it_works", current_user(), "setting", "ai_how_it_works", {"changed": True})
        db.session.commit()
    return jsonify(content=content)


@bp.get("/ai-property-parse-prompt")
@developer_required
def ai_property_parse_prompt_get():
    from .. import properties as pr
    return jsonify(prompt=pr.get_ai_property_parse_prompt(),
                   default_prompt=pr.DEFAULT_AI_PROPERTY_PARSE_PROMPT)


@bp.put("/ai-property-parse-prompt")
@developer_required
def ai_property_parse_prompt_put():
    from .. import properties as pr
    data = _json()
    if data.get("reset"):
        prompt = pr.set_ai_property_parse_prompt(current_user(), pr.DEFAULT_AI_PROPERTY_PARSE_PROMPT)
    else:
        errors = {}
        content = services.check_text(data, "prompt", 30000, errors, required=True)
        if errors:
            services._fail(errors)
        prompt = pr.set_ai_property_parse_prompt(current_user(), content)
    return jsonify(prompt=prompt, default_prompt=pr.DEFAULT_AI_PROPERTY_PARSE_PROMPT)


# ---------- announcements to the owner ----------
@bp.get("/announcements")
@developer_required
def announcements():
    return jsonify(announcements=wf.list_dev_announcements(current_user()))


@bp.post("/announcements")
@developer_required
def announcement_create():
    return jsonify(id=wf.create_dev_announcement(current_user(), _json()).id), 201


@bp.delete("/announcements/<int:announcement_id>")
@developer_required
def announcement_delete(announcement_id):
    wf.delete_announcement(current_user(), announcement_id)
    return jsonify(ok=True)


def _shared_view():
    cfg = wa.config()
    issues = [i for i in services.get_setting("wa_webhook_issues", []) if i.get("where") == "shared"]
    verified_at = services.get_setting("whatsapp_verified_at")
    view = {"credentials": {"access_token": bool(cfg["token"]), "phone_number_id": bool(cfg["phone_number_id"]),
                             "verify_token": bool(cfg["verify_token"]), "app_secret": bool(cfg["app_secret"])},
            "callback_path": "/api/whatsapp/webhook",
            "callback_url": request.host_url.rstrip("/") + "/api/whatsapp/webhook",
            "app_id": services.get_setting("app_id", ""),
            "waba_id": services.get_setting("waba_id", ""),
            "phone_number_id": cfg["phone_number_id"],
            "verify_token": cfg["verify_token"],
            "verified_at": verified_at,
            "last_webhook_at": services.get_setting("wa_last_webhook_at"),
            "issues": issues,
            "complete": all([cfg["token"], cfg["phone_number_id"], cfg["verify_token"], cfg["app_secret"]]) and bool(verified_at),
            "api_version": wa.config()["version"]}
    return view


@bp.get("/whatsapp")
@developer_required
def whatsapp_get():
    return jsonify(_shared_view())


@bp.put("/whatsapp")
@developer_required
def whatsapp_put():
    d, errors, changed = _json(), {}, []
    for field in SECRET_FIELDS:
        if field in d:
            err = _secret_error(field, d[field])
            if err:
                errors[field] = err
            else:
                if field == "access_token":
                    vault.set_secret("whatsapp_access_token", d[field].strip())
                elif field == "app_secret":
                    vault.set_secret("meta_app_secret", d[field].strip())
                elif field == "verify_token":
                    vault.set_secret("whatsapp_verify_token", d[field].strip())
                changed.append(field)
    if "phone_number_id" in d:
        v = d["phone_number_id"]
        if not (isinstance(v, str) and re.fullmatch(r"\d{5,30}", v.strip())):
            errors["phone_number_id"] = "The phone number ID is 5-30 digits (not the phone number itself)."
        else:
            vault.set_secret("whatsapp_phone_number_id", v.strip())
            changed.append("phone_number_id")
    for field in ("app_id", "waba_id"):
        if field in d:
            v = d[field]
            if v in ("", None):
                services.set_setting(field, "")
            elif isinstance(v, str) and re.fullmatch(r"\d{5,30}", v.strip()):
                services.set_setting(field, v.strip())
                changed.append(field)
            else:
                errors[field] = "Digits only (5-30), copied from the Meta dashboard."
    if errors:
        services._fail(errors)
    if {"access_token", "phone_number_id"} & set(changed):
        services.set_setting("whatsapp_verified_at", None)
    services.audit("dev.whatsapp_update", current_user(), "integration", "whatsapp", {"fields": changed})
    db.session.commit()
    return jsonify(_shared_view())


@bp.post("/whatsapp/verify-token")
@developer_required
def whatsapp_generate_token():
    vault.set_secret("whatsapp_verify_token", secrets.token_urlsafe(24))
    services.audit("dev.whatsapp_update", current_user(), "integration", "whatsapp", {"fields": ["verify_token"]})
    db.session.commit()
    return jsonify(_shared_view())


@bp.post("/whatsapp/test")
@developer_required
def whatsapp_test():
    cfg = wa.config()
    if not (cfg["token"] and cfg["phone_number_id"]):
        raise ApiError(400, "not_configured", "Save this app's access token and phone number ID first.")
    try:
        info = wa.phone_number_info(cfg)
    except wa.WhatsAppError as e:
        ms.record_problem(e.kind, e.message)
        db.session.commit()
        hint = {"token_expired": "Meta rejected the access token. Generate a new one and save it.",
                "rejected": "Meta did not accept the phone number ID or the token's permissions."}.get(e.kind, e.message)
        raise ApiError(502, "connection_failed", hint)
    services.set_setting("whatsapp_verified_at", services.iso(utcnow()))
    display_number = str(info.get("display_phone_number", ""))[:30]
    services.set_setting("whatsapp_display_number", display_number)
    number = WhatsAppPhoneNumber.query.filter_by(phone_number_id=cfg["phone_number_id"]).first()
    if number is None:
        number = WhatsAppPhoneNumber(phone_number_id=cfg["phone_number_id"], active=True)
        db.session.add(number)
    number.display_number = display_number
    services.audit("dev.whatsapp_test", current_user(), "integration", "whatsapp", {"ok": True})
    db.session.commit()
    return jsonify(ok=True, display_phone_number=services.get_setting("whatsapp_display_number", ""), verified_name=info.get("verified_name", ""), **_shared_view())


@bp.delete("/whatsapp")
@developer_required
def whatsapp_clear():
    prev_pn_id = wa.config().get("phone_number_id")
    if prev_pn_id:
        shared_line = WhatsAppPhoneNumber.query.filter_by(phone_number_id=prev_pn_id, agent_id=None).first()
        if shared_line:
            services.block_line_outbound_jobs(shared_line, "line_cleared")
            shared_line.active = False
    for key in ("whatsapp_access_token", "whatsapp_phone_number_id", "whatsapp_verify_token", "meta_app_secret"):
        vault.delete_secret(key)
    services.set_setting("app_id", "")
    services.set_setting("waba_id", "")
    services.set_setting("whatsapp_display_number", "")
    services.set_setting("whatsapp_verified_at", None)
    services.set_setting("wa_last_webhook_at", None)
    services.audit("dev.whatsapp_clear", current_user(), "integration", "whatsapp", {})
    db.session.commit()
    return jsonify(_shared_view())


@bp.post("/whatsapp/check-webhook")
@developer_required
def whatsapp_check_webhook():
    cfg = wa.config()
    return jsonify(_check_webhook(cfg, "", "/api/whatsapp/webhook"))


@bp.get("/whatsapp/subscription")
@developer_required
def whatsapp_subscription_get():
    return jsonify(_subscription(wa.config(), "", False))


@bp.post("/whatsapp/subscription")
@developer_required
def whatsapp_subscription_post():
    services.audit("dev.whatsapp_subscribe", current_user(), "integration", "whatsapp", {})
    db.session.commit()
    return jsonify(_subscription(wa.config(), "", True))


# ---------- each account's own WhatsApp line (agents and the owner) ----------
def _agent(code):
    """The account a line belongs to: an agent, or the owner (who can have their own line too)."""
    a = UserAccount.query.filter(UserAccount.account_code == code, UserAccount.role.in_(("agent", "owner"))).first()
    if not a or a.status == "deleted":
        raise ApiError(404, "not_found", "Account not found.")
    return a


def _ensure_line(agent):
    line = ms.own_line(agent)
    if not line:
        line = WhatsAppPhoneNumber(agent_id=agent.id, phone_number_id=None)
        db.session.add(line)
        db.session.flush()
    return line


def _line_view(agent, line):
    from ..integrations.whatsapp import line_secret_name
    st = ms.setup_state(line)
    provider = evolution.active_provider()
    inst_name = evolution.instance_name_for_line(line) if line else ""
    return {**st, "provider": provider, "whatsapp_provider": provider, "instance_name": inst_name,
            "agent": {"code": agent.account_code, "name": agent.display_name}, "line_id": line.id,
            "app_id": services.get_setting(f"wa_line_{line.id}_app_id", ""), "waba_id": services.get_setting(f"wa_line_{line.id}_waba_id", ""),
            "issues": ms.issues_for(line),
            "phone_number_id": line.phone_number_id or "", "display_number": line.display_number,
            "verify_token": vault.get_secret(line_secret_name(line, "verify_token")) or "",
            "callback_url": request.host_url.rstrip("/") + "/api/whatsapp/webhook",
            "callback_path": "/api/whatsapp/webhook",
            "evolution_webhook_url": evolution.resolve_webhook_url(request.host_url),
            "api_version": wa.config()["version"]}


@bp.get("/whatsapp/lines")
@staff_required
def lines_list():
    out = []
    provider = evolution.active_provider()
    if provider == "evolution" and evolution.ensure_all_account_instances():
        db.session.commit()
    for a in (UserAccount.query.filter(UserAccount.role.in_(("owner", "agent"))).filter(UserAccount.status != "deleted")
              .order_by(UserAccount.role.desc(), UserAccount.id)):  # owner first
        line = ms.own_line(a)
        st = ms.setup_state(line) if line else None
        out.append({"agent": {"code": a.account_code, "name": a.display_name, "status": a.status}, "has_line": bool(line),
                    "complete": bool(st and st["complete"]), "display_number": line.display_number if line else "",
                    "instance_name": evolution.instance_name_for_line(line) if line else "",
                    "sleep_state": st.get("sleep_state") if st else None,
                    "sleep_reason": st.get("sleep_reason") if st else None,
                    "provisioned": bool(st.get("provisioned")) if st else False,
                    "last_webhook_at": st["last_webhook_at"] if st else None})
    return jsonify(lines=out, whatsapp_provider=provider)


@bp.get("/whatsapp/lines/<code>")
@staff_required
def line_get(code):
    agent = _agent(code)
    line = ms.own_line(agent)
    provider = evolution.active_provider()
    if provider == "evolution":
        had = bool(line and evolution.get_instance_name(line))
        line = evolution.ensure_line_for_account(agent)
        if not had:
            db.session.commit()
        return jsonify(_line_view(agent, line))
    if line:
        return jsonify(_line_view(agent, line))
    return jsonify(provider=provider, whatsapp_provider=provider, instance_name="", evolution_connected=False,
                   credentials={"access_token": False, "phone_number_id": False, "verify_token": False, "app_secret": False},
                   verified_at=None, last_webhook_at=None, complete=False, agent={"code": agent.account_code, "name": agent.display_name},
                   line_id=None, app_id="", waba_id="", issues=[], phone_number_id="", display_number="", verify_token="",
                   callback_url=request.host_url.rstrip("/") + "/api/whatsapp/webhook", callback_path="/api/whatsapp/webhook",
                   evolution_webhook_url=evolution.resolve_webhook_url(request.host_url),
                   api_version=wa.config()["version"])


@bp.put("/whatsapp/lines/<code>")
@staff_required
def line_put(code):
    from ..integrations.whatsapp import line_secret_name
    from sqlalchemy.exc import IntegrityError
    agent = _agent(code)
    line = _ensure_line(agent)
    d, errors, changed = _json(), {}, []
    for field in SECRET_FIELDS:
        if field in d:
            err = _secret_error(field, d[field])
            if err:
                errors[field] = err
            else:
                vault.set_secret(line_secret_name(line, {"access_token": "token"}.get(field, field)), d[field].strip())
                changed.append(field)
    if "phone_number_id" in d:
        v = d["phone_number_id"]
        if not (isinstance(v, str) and re.fullmatch(r"\d{5,30}", v.strip())):
            errors["phone_number_id"] = "The phone number ID is 5-30 digits (not the phone number itself)."
        elif v.strip() == wa.config()["phone_number_id"]:
            errors["phone_number_id"] = "This is the shared company line. Each account needs its own phone number ID."
        else:
            line.phone_number_id = v.strip()
            changed.append("phone_number_id")
    changed += _save_ids(d, f"wa_line_{line.id}_", errors)
    if errors:
        db.session.rollback()
        services._fail(errors)
    if {"access_token", "phone_number_id"} & set(changed):
        line.verified_at = None  # new credentials must be tested again
    services.audit("dev.whatsapp_line_update", current_user(), "integration", f"whatsapp:{agent.account_code}", {"fields": changed})
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        services._fail({"phone_number_id": "Another line already uses this phone number ID."})
    return jsonify(_line_view(agent, line))


@bp.post("/whatsapp/lines/<code>/verify-token")
@staff_required
def line_generate_token(code):
    from ..integrations.whatsapp import line_secret_name
    agent = _agent(code)
    line = _ensure_line(agent)
    vault.set_secret(line_secret_name(line, "verify_token"), secrets.token_urlsafe(24))
    services.audit("dev.whatsapp_line_update", current_user(), "integration", f"whatsapp:{agent.account_code}", {"fields": ["verify_token"]})
    db.session.commit()
    return jsonify(_line_view(agent, line))


@bp.post("/whatsapp/lines/<code>/test")
@staff_required
def line_test(code):
    agent = _agent(code)
    line = _ensure_line(agent)
    cfg = wa.config_for(line)
    if not (cfg["token"] and cfg["phone_number_id"]):
        raise ApiError(400, "not_configured", "Save this line's access token and phone number ID first.")
    try:
        info = wa.phone_number_info(cfg)
    except wa.WhatsAppError as e:
        ms.record_problem(e.kind, e.message)
        db.session.commit()
        hint = {"token_expired": "Meta rejected the access token. Generate a new one and save it.",
                "rejected": "Meta did not accept the phone number ID or the token's permissions."}.get(e.kind, e.message)
        raise ApiError(502, "connection_failed", hint)
    line.display_number = str(info.get("display_phone_number", ""))[:30]
    line.verified_at = utcnow()
    line.active = True
    services.reactivate_account(agent)
    services.audit("dev.whatsapp_line_test", current_user(), "integration", f"whatsapp:{agent.account_code}", {"ok": True})
    db.session.commit()
    return jsonify(ok=True, display_phone_number=line.display_number, verified_name=info.get("verified_name", ""), **_line_view(agent, line))


@bp.delete("/whatsapp/lines/<code>")
@staff_required
def line_clear(code):
    from ..integrations.whatsapp import line_secret_name
    agent = _agent(code)
    line = _ensure_line(agent)
    services.block_line_outbound_jobs(line, "line_cleared")
    if evolution.is_evolution_active() and evolution.get_instance_name(line):
        try:
            evolution.logout_line(line, delete_instance=True)
        except Exception:
            pass
    for key in ("token", "app_secret", "verify_token"):
        vault.delete_secret(line_secret_name(line, key))
    services.set_setting(f"wa_line_{line.id}_evolution_instance", "")
    line.phone_number_id, line.verified_at = None, None  # conversations stay; the line just stops receiving until set up again
    line.active = False
    services.audit("dev.whatsapp_line_clear", current_user(), "integration", f"whatsapp:{agent.account_code}", {})
    db.session.commit()
    return jsonify(_line_view(agent, line))


# ---------- Evolution API QR & Instance Management per Line ----------
@bp.post("/whatsapp/lines/<code>/evolution/provision")
@staff_required
def line_evolution_provision(code):
    agent = _agent(code)
    line = evolution.ensure_line_for_account(agent)
    d = request.get_json(silent=True) or {}
    webhook_url = evolution.resolve_webhook_url(request.host_url)
    res = evolution.provision_for_route(agent, line, current_user(), d, webhook_url)
    return jsonify(**res, line=_line_view(agent, line))


@bp.get("/whatsapp/lines/<code>/evolution/qr")
@staff_required
def line_evolution_qr(code):
    agent = _agent(code)
    line = evolution.ensure_line_for_account(agent)
    res = evolution.qr_for_route(agent, line, force_connect=request.args.get("refresh") == "1")
    return jsonify(**res, line=_line_view(agent, line))


@bp.post("/whatsapp/lines/<code>/evolution/sync")
@staff_required
def line_evolution_sync(code):
    agent = _agent(code)
    line = evolution.ensure_line_for_account(agent)
    res = evolution.sync_for_route(agent, line, webhook_url=evolution.resolve_webhook_url(request.host_url))
    return jsonify(**res, line=_line_view(agent, line))


@bp.post("/whatsapp/lines/<code>/evolution/logout")
@staff_required
def line_evolution_logout(code):
    agent = _agent(code)
    line = evolution.ensure_line_for_account(agent)
    d = request.get_json(silent=True) or {}
    res = evolution.logout_for_route(agent, line, current_user(), d)
    return jsonify(**res, line=_line_view(agent, line))


@bp.post("/whatsapp/lines/<code>/evolution/wake")
@staff_required
def line_evolution_wake(code):
    agent = _agent(code)
    line = evolution.ensure_line_for_account(agent)
    st = evolution.wake_line(line, reason="manual_wake", activity=True)
    db.session.commit()
    return jsonify(ok=True, sleep=st, line=_line_view(agent, line))


@bp.post("/whatsapp/lines/<code>/evolution/sleep")
@staff_required
def line_evolution_sleep(code):
    agent = _agent(code)
    line = evolution.ensure_line_for_account(agent)
    st = evolution.sleep_line(line, reason="manual_sleep")
    db.session.commit()
    return jsonify(ok=True, sleep=st, line=_line_view(agent, line))


# ---------- diagnostics: what does Meta actually have on file? ----------
def _check_webhook(cfg, prefix, expected_path):
    app_id = services.get_setting(prefix + "app_id", "")
    if not app_id:
        raise ApiError(400, "missing_app_id", "Save the App ID first (App settings > Basic in the Meta dashboard).")
    if not cfg["app_secret"]:
        raise ApiError(400, "missing_secret", "Save the App secret first.")
    try:
        subs = wa.app_subscriptions(cfg, app_id)
    except wa.WhatsAppError as e:
        raise ApiError(502, "check_failed", "Meta rejected the App ID or App secret. Check both on App settings > Basic."
                       if e.kind in ("token_expired", "rejected") else e.message)
    registered = [{"callback_url": x.get("callback_url", ""), "active": bool(x.get("active", True)), "fields": [f.get("name") for f in x.get("fields", [])]}
                  for x in subs if x.get("object") == "whatsapp_business_account"]
    problems = []
    if not registered:
        problems.append("Meta has no WhatsApp webhook registered for this app. In WhatsApp > Configuration click Edit, enter the callback URL and verify token, then Verify and save.")
    else:
        r = registered[0]
        if not r["callback_url"].rstrip("/").endswith(expected_path):
            problems.append(f"Meta sends events to {r['callback_url'] or '(nothing)'}, but this app listens at an address ending in {expected_path}. Update the callback URL in Meta.")
        if not r["active"]:
            problems.append("Meta shows the subscription as inactive.")
        if "messages" not in r["fields"]:
            problems.append("The 'messages' webhook field is not subscribed. Subscribe to it under Webhook fields in Meta.")
    ok = not problems
    return {"ok": ok, "registered": registered, "expected_path": expected_path,
            "verdict": problems or ["Meta's webhook settings look right. If messages still do not arrive, subscribe your WhatsApp account (next step) "
                                    "and make sure the callback URL is reachable from the internet (a quick tunnel's address changes on every restart)."]}


def _subscription(cfg, prefix, subscribe):
    waba = services.get_setting(prefix + "waba_id", "")
    if not waba:
        raise ApiError(400, "missing_waba", "Save the WhatsApp Business Account ID first (WhatsApp > API Setup in the Meta dashboard).")
    if not cfg["token"]:
        raise ApiError(400, "not_configured", "Save the access token first.")
    try:
        if subscribe:
            wa.subscribe_waba(cfg, waba)
        apps = wa.waba_apps(cfg, waba)
    except wa.WhatsAppError as e:
        raise ApiError(502, "subscription_failed", "Meta rejected the access token for this account. The token needs the whatsapp_business_management permission."
                       if e.kind in ("token_expired", "rejected") else e.message)
    listed = []
    for a in apps:
        d = a.get("whatsapp_business_api_data") or a
        listed.append({"id": str(d.get("id", "")), "name": d.get("name", "")})
    app_id = services.get_setting(prefix + "app_id", "")
    subscribed = (app_id in {x["id"] for x in listed}) if app_id else bool(listed)
    return {"subscribed": subscribed, "apps": listed, "subscribed_now": bool(subscribe),
            "verdict": "This app is subscribed to your WhatsApp account's messages." if subscribed else
            "This app is not subscribed to your WhatsApp account, so Meta will not deliver real messages to it. Use Subscribe."}


@bp.post("/whatsapp/lines/<code>/check-webhook")
@staff_required
def line_check_webhook(code):
    line = _ensure_line(_agent(code))
    return jsonify(_check_webhook(wa.config_for(line), f"wa_line_{line.id}_", "/api/whatsapp/webhook"))


@bp.get("/whatsapp/lines/<code>/subscription")
@staff_required
def line_subscription_get(code):
    line = ms.own_line(_agent(code))
    if not line:
        raise ApiError(400, "not_configured", "Set up this account's WhatsApp line first.")
    return jsonify(_subscription(wa.config_for(line), f"wa_line_{line.id}_", False))


@bp.post("/whatsapp/lines/<code>/subscription")
@staff_required
def line_subscription_post(code):
    agent = _agent(code)
    line = _ensure_line(agent)
    services.audit("dev.whatsapp_subscribe", current_user(), "integration", f"whatsapp:{agent.account_code}", {})
    db.session.commit()
    return jsonify(_subscription(wa.config_for(line), f"wa_line_{line.id}_", True))


# ---------- which permissions new accounts get automatically ----------
@bp.get("/permissions")
@developer_required
def permissions_get():
    from .. import permissions as perms
    on = set(perms.default_keys())
    return jsonify(permissions=[{**p, "default": p["key"] in on} for p in perms.CATALOG])


@bp.put("/permissions")
@developer_required
def permissions_put():
    from .. import permissions as perms
    d = request.get_json(silent=True)
    keys = d.get("defaults") if isinstance(d, dict) else None
    if not isinstance(keys, list) or any(not isinstance(k, str) for k in keys) or set(keys) - set(perms.KEYS):
        raise ApiError(400, "invalid_request", "Provide defaults as a list of known permission keys.")
    old = perms.default_keys()
    new = [k for k in perms.KEYS if k in keys]
    services.set_setting("perm_defaults", new)  # applies to accounts created from now on; existing accounts are not touched
    services.audit("dev.permission_defaults", current_user(), "setting", "perm_defaults",
                   {"added": sorted(set(new) - set(old)), "removed": sorted(set(old) - set(new))})
    db.session.commit()
    return permissions_get()


# ---------- WhatsApp AI Simulator (test real scenarios) ----------
@bp.post("/whatsapp/simulate")
@staff_required
def whatsapp_simulate():
    from .. import ai, messaging as ms
    from ..models import (AIProcessingRun, AIResponseDecision, ClientContact,
                         Conversation, Message, UserAccount, WhatsAppPhoneNumber, utcnow)
    import time

    start_time = time.time()
    data = _json()
    errors = {}

    agent_code = str(data.get("agent_code") or "").strip()
    if not agent_code:
        errors["agent_code"] = "Select a target agent."

    agent = UserAccount.query.filter(UserAccount.account_code == agent_code, UserAccount.status != "deleted").first() if agent_code else None
    if agent_code and not agent:
        errors["agent_code"] = "Target agent not found."

    username = str(data.get("username") or "").strip()[:120] or "Test Client"
    phone_raw = str(data.get("phone") or "").strip()[:40] or "+201000000000"
    phone_clean = re.sub(r"[^\d+]", "", phone_raw)
    if not phone_clean:
        phone_clean = "+201000000000"

    msg_id = str(data.get("message_id") or "").strip()
    if not msg_id:
        msg_id = f"sim_{secrets.token_hex(8)}"

    body = str(data.get("body") or "").strip()
    if not body:
        errors["body"] = "Message body cannot be empty."
    elif len(body) > 4096:
        errors["body"] = "Message is too long (maximum 4096 characters)."

    force_ai = bool(data.get("force_ai", True))

    if errors:
        services._fail(errors)

    # 1. Ensure the agent has an active WhatsApp line
    line = ms.own_line(agent)
    if not line:
        line = WhatsAppPhoneNumber(agent_id=agent.id, phone_number_id=f"sim_pn_{agent.id}",
                                   display_number=f"+20100{agent.id:06d}", active=True)
        db.session.add(line)
        db.session.flush()
    else:
        if not line.phone_number_id:
            line.phone_number_id = f"sim_pn_{agent.id}"
        if not line.display_number:
            line.display_number = f"+20100{agent.id:06d}"
        line.active = True
        db.session.flush()

    # 2. Get or create ClientContact
    contact = ms.get_contact(phone_clean, username)
    if username and contact.name != username:
        contact.name = username
        db.session.flush()

    # 3. Get or create Conversation
    conv = ms.get_conversation(contact, line)
    conv.assigned_account_id = agent.id

    # 4. Ingest inbound Message
    now = utcnow()
    msg = Message(
        conversation_id=conv.id,
        direction="in",
        provider_message_id=msg_id,
        msg_type="text",
        body=body,
        sender_phone=phone_clean,
        recipient_phone=line.display_number or line.phone_number_id,
        timestamp=now,
        status="received",
        meta={"simulated": True, "force_ai": force_ai, "test_client": True},
    )
    db.session.add(msg)
    db.session.flush()

    conv.last_message_at = max(msg.timestamp, conv.last_message_at or msg.timestamp)
    conv.last_inbound_at = max(msg.timestamp, conv.last_inbound_at or msg.timestamp)
    conv.unread_count = (conv.unread_count or 0) + 1

    # 5. Create AIProcessingRun
    run = AIProcessingRun(
        message_id=msg.id,
        status="running",
        started_at=now,
        first_started_at=now,
        attempts=1,
    )
    db.session.add(run)
    db.session.commit()

    # 6. Execute AI workflow synchronously
    try:
        ai.handle(run)
    except Exception as e:
        db.session.rollback()
        current_app.logger.exception("AI simulation execution failed")
        run = db.session.get(AIProcessingRun, run.id)
        if run:
            run.status = "failed"
            run.error_kind = "internal_error"
            run.error = str(e)[:300]
            db.session.commit()

    elapsed = round(time.time() - start_time, 2)

    # 7. Collect results
    run = db.session.get(AIProcessingRun, run.id)
    decision = AIResponseDecision.query.filter_by(run_id=run.id).order_by(AIResponseDecision.id.desc()).first()
    outbound = Message.query.filter(Message.conversation_id == conv.id, Message.direction == "out").order_by(Message.id.desc()).first()

    return jsonify({
        "ok": True,
        "elapsed_seconds": elapsed,
        "conversation_id": conv.id,
        "message_id": msg.id,
        "provider_message_id": msg.provider_message_id,
        "contact": {
            "id": contact.id,
            "name": contact.name,
            "phone": contact.phone,
        },
        "agent": {
            "code": agent.account_code,
            "name": agent.display_name,
        },
        "run": {
            "id": run.id,
            "status": run.status,
            "stage": getattr(run, "current_stage", None),
            "estimated_remaining_seconds": getattr(run, "estimated_remaining_seconds", 0),
            "stage_metadata": getattr(run, "stage_metadata", None),
            "error_kind": getattr(run, "error_kind", ""),
            "error": getattr(run, "error", ""),
            "model": run.model,
        },
        "decision": {
            "action": decision.decision if decision else None,
            "status": decision.status if decision else None,
            "reason": decision.reason if decision else None,
            "explanation": decision.explanation if decision else None,
            "suggested_reply": decision.suggested_reply if decision else "",
            "property_codes": decision.property_codes if decision else [],
            "requirements": decision.requirements if decision else {},
            "mode": decision.mode if decision else None,
        } if decision else None,
        "outbound_message": {
            "id": outbound.id,
            "body": outbound.body,
            "status": outbound.status,
            "timestamp": outbound.timestamp.isoformat() if outbound.timestamp else None,
        } if outbound and (outbound.timestamp >= now) else None,
    })


# ---------- Bright Data Facebook scraper tokens ----------
@bp.get("/brightdata")
@developer_required
def brightdata_get():
    return jsonify(brightdata=brightdata.public_summary())


@bp.put("/brightdata")
@developer_required
def brightdata_put():
    d = _json()
    errors = {}
    changed = {}
    summary = None

    if "dataset_id" in d:
        ds = str(d.get("dataset_id") or "").strip()
        if ds and not re.fullmatch(r"[A-Za-z0-9_-]{3,80}", ds):
            errors["dataset_id"] = "Dataset ID must be 3-80 letters, numbers, dashes, or underscores."
        else:
            services.set_setting(brightdata.SETTING_NAME_DATASET_ID, ds)
            changed["dataset_id"] = ds or brightdata.DEFAULT_DATASET_ID

    mode = str(d.get("mode") or "append").strip().lower()
    if mode not in ("append", "replace"):
        errors["mode"] = "Mode must be append or replace."

    if "tokens" in d and not errors.get("mode"):
        raw_tokens = d.get("tokens")
        if raw_tokens is not None and not isinstance(raw_tokens, (str, list, tuple)):
            errors["tokens"] = "Provide tokens separated by new lines or commas."
        else:
            incoming = brightdata.parse_token_input(raw_tokens)
            for tok in incoming:
                if len(tok) < 4 or len(tok) > 512 or re.search(r"[\s\"'<>]", tok):
                    errors["tokens"] = "Each API token must be 4-512 characters without spaces or quotes."
                    break
            if not errors.get("tokens"):
                if mode == "replace" and not incoming:
                    errors["tokens"] = "Enter at least one token to replace the list, or click Clear saved tokens."
                elif incoming:
                    existing_saved = (
                        brightdata.parse_token_input(vault.get_secret(brightdata.SECRET_NAME_TOKENS))
                        if mode == "append"
                        else []
                    )
                    merged = brightdata.parse_token_input([*existing_saved, *incoming])
                    if len(merged) > 50:
                        errors["tokens"] = "Up to 50 Bright Data tokens can be saved."
                    else:
                        summary = brightdata.save_tokens(merged)
                        changed["tokens_count"] = summary["token_count"]
                        changed["mode"] = mode

    if errors:
        db.session.rollback()
        services._fail(errors)

    if changed:
        services.audit("dev.brightdata_update", current_user(), "integration", "brightdata", changed)
    db.session.commit()
    _trace.info("Bright Data settings updated (%s)", ",".join(changed.keys()) or "none")
    return jsonify(brightdata=summary or brightdata.public_summary())


@bp.delete("/brightdata/tokens/<int:index>")
@developer_required
def brightdata_token_delete(index):
    try:
        summary = brightdata.remove_saved_token(index)
    except IndexError:
        raise ApiError(404, "not_found", "Saved Bright Data token was not found.")
    services.audit("dev.brightdata_token_removed", current_user(), "integration", "brightdata",
                   {"index": index, "remaining": summary["token_count"]})
    db.session.commit()
    _trace.info("Bright Data token index %d removed (remaining=%d)", index, summary["token_count"])
    return jsonify(brightdata=summary)


@bp.delete("/brightdata/tokens")
@developer_required
def brightdata_tokens_clear():
    summary = brightdata.save_tokens([])
    services.audit("dev.brightdata_tokens_cleared", current_user(), "integration", "brightdata", {"cleared": True})
    db.session.commit()
    _trace.info("Bright Data saved tokens cleared (active_source=%s)", summary["source"])
    return jsonify(brightdata=summary)


@bp.post("/brightdata/reset-cooldowns")
@developer_required
def brightdata_reset_cooldowns():
    brightdata.reset_token_cooldowns()
    services.audit("dev.brightdata_reset_cooldowns", current_user(), "integration", "brightdata", {})
    db.session.commit()
    return jsonify(brightdata=brightdata.public_summary())
