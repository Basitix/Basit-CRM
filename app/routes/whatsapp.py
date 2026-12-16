import hmac
import hashlib
import io
import json
import os
import re
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

from flask import Blueprint, current_app, jsonify, request, send_file
from sqlalchemy import func, or_

from .. import link_analysis, media_store as store, messaging as ms, outbound_queue, services
from ..auth import current_user, login_required, owner_required, role_required
from ..errors import ApiError
from ..extensions import db
from ..integrations import evolution, whatsapp as wa
from ..models import ClientContact, Conversation, CustomerRequirement, FacebookPost, Lead, LinkPreviewCache, Message, MessageMedia, RequirementChange, UserAccount, WhatsAppPhoneNumber, utcnow

bp = Blueprint("whatsapp", __name__, url_prefix="/api/whatsapp")
WEBHOOK_MAX_BYTES = 2 * 1024 * 1024


def _json():
    return request.get_json(silent=True)


def _shared_issues():
    return [i for i in services.get_setting(ms.ISSUES_KEY, []) if i.get("where") == "shared"]


def _read_webhook_body():
    if request.content_length is not None and request.content_length > WEBHOOK_MAX_BYTES:
        return None
    body = bytearray()
    while len(body) <= WEBHOOK_MAX_BYTES:
        chunk = request.stream.read(min(65536, WEBHOOK_MAX_BYTES + 1 - len(body)))
        if not chunk:
            break
        body.extend(chunk)
    return None if len(body) > WEBHOOK_MAX_BYTES else bytes(body)


def _owner_agent_scope(user):
    return ms.owner_agent_scope(request.args.get("agent")) if user.role == "owner" else None


# ---------- Meta webhook (no session; authenticity comes from the verify token and the HMAC signature) ----------
def _verify(cfg, line=None):
    token = request.args.get("hub.verify_token", "")
    if (request.args.get("hub.mode") == "subscribe" and cfg["verify_token"]
            and hmac.compare_digest(token.encode(), cfg["verify_token"].encode())):
        return request.args.get("hub.challenge", ""), 200, {"Content-Type": "text/plain"}
    return jsonify(error={"code": "verification_failed", "message": "Verification failed."}), 403


def _shared_configs():
    configs = [wa.config()]
    for line in WhatsAppPhoneNumber.query.filter(WhatsAppPhoneNumber.agent_id.isnot(None), WhatsAppPhoneNumber.active.is_(True)).all():
        configs.append(wa.config_for(line))
    return configs


def _shared_sources(payload):
    sources = {}
    for entry in payload.get("entry") or []:
        entry_id = str(entry.get("id") or "")
        for change in entry.get("changes") or []:
            metadata = (change.get("value") or {}).get("metadata") or {}
            phone_id = str(metadata.get("phone_number_id") or "")
            if not phone_id:
                continue
            line = WhatsAppPhoneNumber.query.filter_by(phone_number_id=phone_id, active=True).first()
            if line:
                waba_id = services.get_setting(f"wa_line_{line.id}_waba_id", "")
                if waba_id and entry_id and waba_id != entry_id:
                    return None
                sources[phone_id] = (line, wa.config_for(line))
            elif phone_id == wa.config()["phone_number_id"]:
                sources[phone_id] = (None, wa.config())
            else:
                continue
    return sources


def _shared_webhook_verify():
    token = request.args.get("hub.verify_token", "")
    valid = False
    for cfg in _shared_configs():
        if cfg["verify_token"]:
            valid = hmac.compare_digest(token.encode(), cfg["verify_token"].encode()) or valid
    if request.args.get("hub.mode") == "subscribe" and valid:
        return request.args.get("hub.challenge", ""), 200, {"Content-Type": "text/plain"}
    return jsonify(error={"code": "verification_failed", "message": "Verification failed."}), 403


def _receive_shared():
    request.max_content_length = WEBHOOK_MAX_BYTES
    raw = _read_webhook_body()
    if raw is None:
        return jsonify(error={"code": "too_large", "message": "Payload too large."}), 413
    try:
        payload = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        return jsonify(error={"code": "invalid_json", "message": "Body must be a JSON object."}), 400
    if not isinstance(payload, dict):
        return jsonify(error={"code": "invalid_json", "message": "Body must be a JSON object."}), 400
    sources = _shared_sources(payload)
    invalid_source = sources is None
    configs = [cfg for _, cfg in sources.values()] if sources else _shared_configs()
    if not configs or any(not cfg["app_secret"] for cfg in configs):
        return jsonify(error={"code": "not_configured", "message": "The app secret is not set, so requests cannot be verified."}), 503
    signature = request.headers.get("X-Hub-Signature-256", "")
    valid = [wa.verify_signature(raw, signature, cfg["app_secret"]) for cfg in configs]
    if (sources and not all(valid)) or (not sources and not any(valid)):
        current_app.logger.warning("Rejected shared WhatsApp webhook with an invalid signature from %s", request.remote_addr)
        return jsonify(error={"code": "invalid_signature", "message": "Invalid signature."}), 403
    if invalid_source:
        return jsonify(ok=True, messages=0, duplicates=0, statuses=0, ignored=1)

    # Fast-path for empty heartbeat / echo pings
    has_activity = any(
        bool((change.get("value") or {}).get("messages") or (change.get("value") or {}).get("statuses") or (change.get("value") or {}).get("errors"))
        for entry in (payload.get("entry") or [])
        for change in (entry.get("changes") or [])
    )
    if not has_activity:
        return jsonify(ok=True, messages=0, duplicates=0, statuses=0, ignored=0)

    try:
        stats = ms.ingest(payload, None)
        services.set_setting("wa_last_webhook_at", services.iso(utcnow()))
        db.session.commit()
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Shared webhook processing failed")
        return jsonify(error={"code": "processing_failed", "message": "Could not process the event."}), 500
    return jsonify({"ok": True, **stats})


def _receive(cfg, line=None):
    request.max_content_length = WEBHOOK_MAX_BYTES
    if not cfg["app_secret"]:
        return jsonify(error={"code": "not_configured", "message": "The app secret is not set, so requests cannot be verified."}), 503
    raw = _read_webhook_body()
    if raw is None:
        return jsonify(error={"code": "too_large", "message": "Payload too large."}), 413
    if not wa.verify_signature(raw, request.headers.get("X-Hub-Signature-256", ""), cfg["app_secret"]):
        current_app.logger.warning("Rejected webhook with invalid signature from %s", request.remote_addr)
        return jsonify(error={"code": "invalid_signature", "message": "Invalid signature."}), 403
    try:
        payload = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        payload = None
    if not isinstance(payload, dict):
        return jsonify(error={"code": "invalid_json", "message": "Body must be a JSON object."}), 400

    # Fast-path for empty heartbeat / echo pings
    has_activity = any(
        bool((change.get("value") or {}).get("messages") or (change.get("value") or {}).get("statuses") or (change.get("value") or {}).get("errors"))
        for entry in (payload.get("entry") or [])
        for change in (entry.get("changes") or [])
    )
    if not has_activity:
        return jsonify(ok=True, messages=0, duplicates=0, statuses=0, ignored=0)

    try:
        stats = ms.ingest(payload, line)  # persists only; media download and AI run in the background worker
        if line is None:
            services.set_setting("wa_last_webhook_at", services.iso(utcnow()))
        db.session.commit()
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Webhook processing failed")
        return jsonify(error={"code": "processing_failed", "message": "Could not process the event."}), 500  # Meta will retry
    return jsonify({"ok": True, **stats})


def _line(line_id):
    row = db.session.get(WhatsAppPhoneNumber, line_id)
    if not row or not row.agent_id:
        raise ApiError(404, "not_found", "Unknown WhatsApp line.")
    return row


# Meta webhooks (no session; authenticity comes from the verify token and the HMAC signature).
# Each agent's own line has its own address, verify token and app secret.
@bp.get("/webhook")
def shared_webhook_verify():
    return _shared_webhook_verify()


@bp.post("/webhook")
def shared_webhook_receive():
    return _receive_shared()


@bp.get("/webhook/<int:line_id>")
def line_webhook_verify(line_id):
    line = _line(line_id)
    return _verify(wa.config_for(line), line)


@bp.post("/webhook/<int:line_id>")
def line_webhook_receive(line_id):
    line = _line(line_id)
    return _receive(wa.config_for(line), line)


@bp.post("/evolution/webhook")
@bp.post("/evolution/webhook/<path:event_slug>")
def evolution_webhook_receive(event_slug=""):
    request.max_content_length = WEBHOOK_MAX_BYTES
    if not evolution.verify_webhook_secret(request.headers):
        return jsonify(error={"code": "unauthorized_webhook", "message": "Invalid Evolution webhook secret."}), 401
    raw = _read_webhook_body()
    if raw is None:
        return jsonify(error={"code": "too_large", "message": "Payload too large."}), 413
    try:
        payload = evolution.fast_loads(raw)
    except Exception:
        payload = None
    if not isinstance(payload, dict):
        return jsonify(error={"code": "invalid_json", "message": "Body must be a JSON object."}), 400
    try:
        stats = evolution.handle_webhook_payload(payload, event_slug=event_slug)
        if db.session.new or db.session.dirty or db.session.deleted:
            db.session.commit()
        import logging
        api_log = logging.getLogger("mm.api")
        if stats.get("skipped") or str(stats.get("ignored") or "").startswith("unknown_instance:"):
            api_log.debug("Evolution webhook %s -> %s", event_slug or payload.get("event") or "event", stats)
        else:
            api_log.info("Evolution webhook %s -> %s", event_slug or payload.get("event") or "event", stats)
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Evolution webhook processing failed")
        return jsonify(error={"code": "processing_failed", "message": "Could not process the event."}), 500
    if stats.get("queued_retry"):
        return jsonify(stats), 202
    return jsonify({"ok": True, **stats})


def _should_reconcile_live_evolution():
    if not evolution.is_evolution_active():
        return False
    if request.args.get("live") == "1":
        return True
    if current_app.config.get("EVOLUTION_LIVE_STATUS_CHECK"):
        return True
    return not bool(current_app.config.get("TESTING"))


# ---------- conversations ----------
@bp.get("/status")
@login_required
def status():
    u = current_user()
    shared_ready = bool(wa.config()["token"] and wa.config()["phone_number_id"] and wa.config()["verify_token"] and wa.config()["app_secret"] and services.get_setting("whatsapp_verified_at"))
    own_line = ms.own_line(u)
    if own_line and _should_reconcile_live_evolution():
        evolution.reconcile_line_connection_state(own_line, commit=True)
    if u.role == "agent":
        return jsonify(setup_complete=bool(own_line or shared_ready), own_line=bool(own_line))
    return jsonify(setup_complete=bool(own_line or shared_ready or ms.any_line_ready()), own_line=bool(own_line))


@bp.get("/last-chat")
@login_required
def last_chat_get():
    """The conversation this account last had open, or null if it is gone or no longer visible to it."""
    u = current_user()
    owner_agent = _owner_agent_scope(u)
    key = f"wa_last_chat:{owner_agent.account_code}" if owner_agent else "wa_last_chat"
    cid = (u.settings or {}).get(key)
    conv = db.session.get(Conversation, cid) if isinstance(cid, int) else None
    return jsonify(conversation_id=conv.id if conv and ms.conv_visible(u, conv, owner_agent) else None)


@bp.put("/last-chat")
@login_required
def last_chat_put():
    u, d = current_user(), _json()
    owner_agent = _owner_agent_scope(current_user())
    key = f"wa_last_chat:{owner_agent.account_code}" if owner_agent else "wa_last_chat"
    cid = d.get("conversation_id") if isinstance(d, dict) else None
    if cid is None:
        services.patch_account_settings(u, remove=(key,))
    elif isinstance(cid, int) and not isinstance(cid, bool):
        ms.get_visible_conversation(u, cid, owner_agent)  # 404 unless this account may open it
        services.patch_account_settings(u, {key: cid})
    else:
        raise ApiError(400, "invalid_request", "conversation_id must be a number or null.")
    db.session.commit()
    return jsonify(ok=True)


@bp.get("/conversations")
@login_required
def conversations():
    u = current_user()
    def positive_int(key, default, maximum):
        value = request.args.get(key, str(default))
        if not value.isdigit() or int(value) < 1:
            raise ApiError(400, "invalid_request", f"{key} must be a positive integer.")
        return min(int(value), maximum)
    page = positive_int("page", 1, 1000000)
    per_page = positive_int("per_page", 100, 100)
    filters = {
        k: request.args.get(k)
        for k in ("read_state", "ai_responded", "date_from", "date_to", "sort")
        if request.args.get(k)
    }
    owner_agent = _owner_agent_scope(u)
    rows, total, page = ms.list_conversations(u, owner_agent, page, per_page, filters=filters or None)
    if owner_agent:
        scope = f"agent={owner_agent.account_code}"
        for row in rows:
            av_url = (row.get("contact") or {}).get("avatar_url")
            if av_url:
                row["contact"]["avatar_url"] = av_url + ("&" if "?" in av_url else "?") + scope
    return jsonify(conversations=rows, page=page, per_page=per_page, total=total,
                   has_more=page * per_page < total)


@bp.get("/agents")
@owner_required
def whatsapp_agents():
    owner = current_user()
    agents = UserAccount.query.filter(UserAccount.role == "agent") \
        .order_by(UserAccount.display_name, UserAccount.account_code).all()
    effective_owner = func.coalesce(WhatsAppPhoneNumber.agent_id, Conversation.assigned_account_id)
    unread_by_account = dict(
        db.session.query(effective_owner, func.coalesce(func.sum(Conversation.unread_count), 0))
        .join(WhatsAppPhoneNumber, WhatsAppPhoneNumber.id == Conversation.number_id)
        .group_by(effective_owner)
        .all()
    )
    out = [
        {"code": agent.account_code, "name": agent.display_name, "status": agent.status,
         "unread": int(unread_by_account.get(agent.id, 0) or 0)}
        for agent in agents
    ]
    unassigned_unread = int(unread_by_account.get(None, 0) or 0)
    owner_line = ms.own_line(owner)
    owner_unread = 0
    if owner_line:
        owner_unread = (db.session.query(func.coalesce(func.sum(Conversation.unread_count), 0))
                        .filter(Conversation.number_id == owner_line.id).scalar())
    return jsonify(agents=out, unassigned_unread=int(unassigned_unread or 0),
                   owner_inbox={"code": owner.account_code, "name": owner.display_name,
                                "has_line": bool(owner_line and owner_line.phone_number_id),
                                "unread": int(owner_unread or 0)},
                   selected_inbox=(owner.settings or {}).get("wa_owner_inbox"))


@bp.put("/active-inbox")
@owner_required
def whatsapp_active_inbox_put():
    owner = current_user()
    d = _json()
    if not isinstance(d, dict):
        raise ApiError(400, "invalid_request", "Body must be a JSON object.")
    raw = d.get("account")
    if raw in (None, "", "shared"):
        value = "shared"
    elif isinstance(raw, str):
        target = ms.owner_agent_scope(raw.strip())
        value = target.account_code
    else:
        raise ApiError(400, "invalid_request", "account must be a string or null.")
    services.patch_account_settings(owner, {"wa_owner_inbox": value})
    db.session.commit()
    return jsonify(selected_inbox=value)


@lru_cache(maxsize=1)
def _egypt_locations_index():
    path = Path(__file__).resolve().parent.parent / "static" / "data" / "egypt-locations.json"
    raw = json.loads(path.read_text(encoding="utf-8"))
    gov_map = {}
    for g in raw.get("governorates") or []:
        gov_en = str(g.get("en") or "").strip()
        gov_local = str(g.get("local") or "").strip()
        if not gov_en:
            continue
        dist_map = {}
        for d in g.get("districts") or []:
            d_en = str(d.get("en") or "").strip()
            d_local = str(d.get("local") or "").strip()
            if not d_en:
                continue
            for cand in (d_en, d_local, f"{d_en} — {d_local}", f"{d_local} — {d_en}"):
                c = cand.strip().casefold()
                if c:
                    dist_map[c] = d_en
        entry = {"en": gov_en, "districts": dist_map}
        for cand in (gov_en, gov_local, f"{gov_en} — {gov_local}", f"{gov_local} — {gov_en}"):
            c = cand.strip().casefold()
            if c:
                gov_map[c] = entry
    return gov_map


def _validate_waitlist_location(data):
    raw_gov = data.get("governorate")
    raw_dist = data.get("district")
    raw_addr = data.get("address")

    gov_text = str(raw_gov).strip() if raw_gov is not None else ""
    dist_text = str(raw_dist).strip() if raw_dist is not None else ""
    addr_text = str(raw_addr).strip() if raw_addr is not None else ""

    if raw_gov is not None and not isinstance(raw_gov, str):
        raise ApiError(400, "invalid_location", "Choose a valid governorate.")
    if raw_dist is not None and not isinstance(raw_dist, str):
        raise ApiError(400, "invalid_location", "Choose a valid district.")

    idx = _egypt_locations_index()
    gov_en = ""
    dist_en = ""

    if gov_text:
        gov_entry = idx.get(gov_text.casefold())
        if not gov_entry:
            raise ApiError(400, "invalid_location", "Choose a valid governorate.")
        gov_en = gov_entry["en"]
        if dist_text:
            dist_en = gov_entry["districts"].get(dist_text.casefold(), "")
            if not dist_en:
                raise ApiError(400, "invalid_location", "Choose a valid district for the selected governorate.")
    elif dist_text:
        raise ApiError(400, "invalid_location", "Choose a governorate first.")

    canonical_addr = f"{gov_en} — {dist_en}" if (gov_en and dist_en) else gov_en
    if addr_text and addr_text != canonical_addr and addr_text != gov_en:
        raise ApiError(400, "invalid_location", "Custom addresses are not allowed. Choose a governorate and district.")

    return gov_en, dist_en, canonical_addr


def _serialize_waitlist(req):
    if not req:
        return None
    gov = (req.governorate or req.city or "").strip()
    dist = ""
    if isinstance(req.districts, list) and req.districts:
        dist = str(req.districts[0] or "").strip()
    addr = req.address or (f"{gov} — {dist}" if (gov and dist) else gov)
    return {
        "id": req.id,
        "contact_id": req.contact_id,
        "budget_min": float(req.budget_min) if req.budget_min is not None else None,
        "budget_max": float(req.budget_max) if req.budget_max is not None else None,
        "governorate": gov,
        "district": dist,
        "address": addr,
        "status": req.status,
        "updated_at": services.iso(req.updated_at) if req.updated_at else None,
    }


@bp.get("/conversations/<int:cid>")
@login_required
def conversation(cid):
    u = current_user()
    owner_agent = _owner_agent_scope(u)
    conv = ms.get_visible_conversation(u, cid, owner_agent)
    before = request.args.get("before", "")
    q = Message.query.filter_by(conversation_id=cid)
    if before.isdigit():
        q = q.filter(Message.id < int(before))
    newest = q.order_by(Message.id.desc()).limit(101).all()
    has_older = len(newest) > 100
    rows = list(reversed(newest[:100]))
    lead = Lead.query.filter_by(conversation_id=cid).order_by(Lead.id.desc()).first()
    messages = ms.serialize_messages(rows, u)
    if owner_agent:
        scope = f"agent={owner_agent.account_code}"
        for item in messages:
            for preview in item["link_previews"]:
                if preview["image_url"]:
                    preview["image_url"] += ("&" if "?" in preview["image_url"] else "?") + scope
    req = CustomerRequirement.query.filter_by(contact_id=conv.contact_id).filter(
        CustomerRequirement.status.notin_(("closed", "fulfilled"))
    ).order_by(CustomerRequirement.id.desc()).first()
    seen_prop_codes = set()
    client_properties = []
    for item in messages:
        for ref in item.get("property_references") or []:
            c = ref.get("code")
            if c and c not in seen_prop_codes:
                seen_prop_codes.add(c)
                client_properties.append(ref)
    conv_data = ms.serialize_conversation(conv)
    if owner_agent and (conv_data.get("contact") or {}).get("avatar_url"):
        av_url = conv_data["contact"]["avatar_url"]
        conv_data["contact"]["avatar_url"] = av_url + ("&" if "?" in av_url else "?") + f"agent={owner_agent.account_code}"
    return jsonify(conversation=conv_data, can_send=ms.can_send(u, conv),
                   lead={"source": lead.source, "source_url": lead.source_url, "property_id": lead.property_id} if lead else None,
                   waitlist=_serialize_waitlist(req),
                   client_properties=client_properties,
                   messages=messages, has_older=has_older)


@bp.get("/conversations/<int:cid>/waitlist")
@login_required
def get_waitlist(cid):
    u = current_user()
    conv = ms.get_visible_conversation(u, cid, _owner_agent_scope(u))
    req = CustomerRequirement.query.filter_by(contact_id=conv.contact_id).filter(
        CustomerRequirement.status.notin_(("closed", "fulfilled"))
    ).order_by(CustomerRequirement.id.desc()).first()
    return jsonify(waitlist=_serialize_waitlist(req))


@bp.put("/conversations/<int:cid>/waitlist")
@login_required
def save_waitlist(cid):
    u = current_user()
    conv = ms.get_visible_conversation(u, cid, _owner_agent_scope(u))
    data = _json()
    if not isinstance(data, dict):
        raise ApiError(400, "invalid_json", "Body must be a JSON object.")

    def parse_budget(val):
        if val in (None, "", "null"):
            return None
        try:
            v = float(val)
            if v < 0:
                raise ValueError()
            return v
        except (ValueError, TypeError):
            raise ApiError(400, "invalid_budget", "Budget must be a non-negative number.")

    budget_min = parse_budget(data.get("budget_min"))
    budget_max = parse_budget(data.get("budget_max"))
    if budget_min is not None and budget_max is not None and budget_min > budget_max:
        budget_min, budget_max = budget_max, budget_min

    gov_en, dist_en, address = _validate_waitlist_location(data)
    new_districts = [dist_en] if dist_en else []

    req = CustomerRequirement.query.filter_by(contact_id=conv.contact_id).filter(
        CustomerRequirement.status.notin_(("closed", "fulfilled"))
    ).order_by(CustomerRequirement.id.desc()).first()

    now = utcnow()
    changes = {}

    if req:
        old_min = float(req.budget_min) if req.budget_min is not None else None
        old_max = float(req.budget_max) if req.budget_max is not None else None
        old_gov = (req.governorate or req.city or "").strip()
        old_dist = (req.districts[0] if isinstance(req.districts, list) and req.districts else "")
        old_addr = req.address or ""

        if old_min != budget_min:
            changes["budget_min"] = [old_min, budget_min]
            req.budget_min = budget_min
        if old_max != budget_max:
            changes["budget_max"] = [old_max, budget_max]
            req.budget_max = budget_max
        if old_gov != gov_en:
            changes["governorate"] = [old_gov, gov_en]
            req.governorate = gov_en
            req.city = gov_en
        if old_dist != dist_en:
            changes["district"] = [old_dist, dist_en]
            req.districts = new_districts
        if old_addr != address:
            changes["address"] = [old_addr, address]
            req.address = address

        req.updated_at = now
    else:
        req = CustomerRequirement(
            contact_id=conv.contact_id,
            budget_min=budget_min,
            budget_max=budget_max,
            governorate=gov_en,
            city=gov_en,
            districts=new_districts,
            address=address,
            status="unverified",
            created_by_code=u.account_code,
            created_at=now,
            updated_at=now,
        )
        db.session.add(req)
        db.session.flush()
        changes = {
            "budget_min": [None, budget_min],
            "budget_max": [None, budget_max],
            "governorate": ["", gov_en],
            "district": ["", dist_en],
            "address": ["", address],
        }

    if changes:
        hist = RequirementChange(
            requirement_id=req.id,
            actor_code=u.account_code,
            changes=changes,
            notes="Updated via WhatsApp Quick Waitlist",
            created_at=now,
        )
        db.session.add(hist)

    db.session.commit()
    return jsonify(waitlist=_serialize_waitlist(req))


@bp.post("/conversations/<int:cid>/read")
@login_required
def mark_read(cid):
    u = current_user()
    owner_scope = _owner_agent_scope(u)
    if u.role == "owner" and owner_scope is None:
        conv = db.session.get(Conversation, cid)
        if not conv or not (ms.conv_visible(u, conv, None) or ms.conv_visible(u, conv, u)):
            raise ApiError(404, "not_found", "Conversation not found.")
    else:
        conv = ms.get_visible_conversation(u, cid, owner_scope)
    data = _json()
    if not isinstance(data, dict):
        data = {}

    raw_mids = data.get("message_ids") if isinstance(data.get("message_ids"), list) else []
    raw_pids = data.get("provider_ids") if isinstance(data.get("provider_ids"), list) else []
    vis_mids = {int(x) for x in raw_mids if str(x).isdigit()}
    vis_pids = {str(x).strip() for x in raw_pids if x and str(x).strip()}
    scoped_mark = bool(vis_mids or vis_pids)

    unread_rows = (
        Message.query.filter(
            Message.conversation_id == conv.id,
            Message.direction == "in",
            Message.status != "read",
        )
        .order_by(Message.id.asc())
        .all()
    )
    if scoped_mark:
        matched_ids = [
            m.id
            for m in unread_rows
            if (m.id in vis_mids) or (m.provider_message_id and m.provider_message_id in vis_pids)
        ]
        if matched_ids:
            max_id = max(matched_ids)
            target_rows = [m for m in unread_rows if m.id <= max_id]
        else:
            target_rows = []
    else:
        target_rows = unread_rows

    if target_rows:
        target_ids = [m.id for m in target_rows]
        Message.query.filter(Message.id.in_(target_ids)).update({"status": "read"}, synchronize_session=False)
        for m in target_rows:
            m.status = "read"

    remaining_unread = (
        Message.query.filter(
            Message.conversation_id == conv.id,
            Message.direction == "in",
            Message.status != "read",
            Message.msg_type != "reaction",
        ).count()
        if scoped_mark
        else 0
    )
    conv.unread_count = remaining_unread
    ms.sync_whatsapp_message_events_for_conversation(conv)
    db.session.commit()

    marked_provider_ids = []
    line = db.session.get(WhatsAppPhoneNumber, conv.number_id) if conv.number_id else None
    if target_rows and line and (evolution.is_evolution_active() or str(line.phone_number_id or "").startswith("evo:")):
        inst = evolution.get_instance_name(line)
        contact = db.session.get(ClientContact, conv.contact_id) if conv.contact_id else None
        latest_with_pid = next((m for m in reversed(target_rows) if m.provider_message_id), None)
        if inst and latest_with_pid and latest_with_pid.provider_message_id:
            meta = latest_with_pid.meta or {}
            remote_jid = str(meta.get("remote_jid") or "").strip()
            if not remote_jid and contact and contact.phone:
                digits = evolution.normalize_egypt_phone(contact.phone) or evolution.sanitize_phone(contact.phone)
                if digits:
                    remote_jid = f"{digits}@s.whatsapp.net"
            if remote_jid:
                try:
                    evolution.mark_chat_read(
                        inst,
                        remote_jid,
                        str(latest_with_pid.provider_message_id),
                        from_me=False,
                    )
                    marked_provider_ids.append(str(latest_with_pid.provider_message_id))
                except wa.WhatsAppError:
                    pass

    return jsonify(ok=True, unread=conv.unread_count, marked_provider_ids=marked_provider_ids)


@bp.post("/conversations/<int:cid>/messages")
@login_required
def send(cid):
    u = current_user()
    conv = ms.get_visible_conversation(u, cid, _owner_agent_scope(u))
    if not ms.can_send(u, conv):
        raise ApiError(403, "forbidden", "You cannot send messages in this conversation.")
    d = _json() if isinstance(_json(), dict) else {}
    msg = ms.send_message(u, conv, text=d.get("text"), template=d.get("template"), idempotency_key=d.get("idempotency_key"))
    body = {"message": ms.serialize_message(msg)}
    if msg.status == "failed":
        job_state = (msg.meta or {}).get("outbound_job_state")
        if job_state == "blocked":
            body["error"] = {"code": "send_blocked", "message": msg.error}
            body["anomaly"] = outbound_queue.get_chat_anomaly(conv.id)
            return jsonify(body), 409
        body["error"] = {"code": "send_failed", "message": "WhatsApp did not accept the message: " + msg.error}
        return jsonify(body), 502
    return jsonify(body), 201


@bp.post("/conversations/<int:cid>/media")
@login_required
def send_media(cid):
    u = current_user()
    conv = ms.get_visible_conversation(u, cid, _owner_agent_scope(u))
    if not ms.can_send(u, conv):
        raise ApiError(403, "forbidden", "You cannot send messages in this conversation.")
    files = [f for f in request.files.getlist("files") if f and f.filename]
    single = request.files.get("file")
    if single and single.filename and single not in files:
        files.insert(0, single)
    if not files:
        raise ApiError(400, "no_file", "Choose an image or video file to send.")
    if len(files) > 20:
        raise ApiError(400, "too_many_files", "You can send up to 20 images or videos at once.")
    caption = (request.form.get("caption") or "").strip()
    idem = (request.form.get("idempotency_key") or "").strip() or None
    sent = []
    for idx, f in enumerate(files):
        mkey = f"{idem}:{idx}" if (idem and len(files) > 1) else idem
        msg = ms.send_media_message(
            u,
            conv,
            f,
            caption=caption if idx == 0 else "",
            idempotency_key=mkey,
        )
        sent.append(msg)
    serialized = [ms.serialize_message(m) for m in sent]
    body = {"message": serialized[0], "messages": serialized}
    if all(m.status == "failed" for m in sent):
        first = sent[0]
        job_state = (first.meta or {}).get("outbound_job_state")
        if job_state == "blocked":
            body["error"] = {"code": "send_blocked", "message": first.error}
            body["anomaly"] = outbound_queue.get_chat_anomaly(conv.id)
            return jsonify(body), 409
        body["error"] = {"code": "send_failed", "message": "WhatsApp did not accept the media message: " + first.error}
        return jsonify(body), 502
    return jsonify(body), 201


@bp.post("/conversations/<int:cid>/forward-property")
@login_required
def forward_property(cid):
    u = current_user()
    conv = ms.get_visible_conversation(u, cid, _owner_agent_scope(u))
    if not ms.can_send(u, conv):
        raise ApiError(403, "forbidden", "You cannot send messages in this conversation.")
    d = _json() if isinstance(_json(), dict) else {}
    code = str(d.get("property_code") or "").strip()
    if not code:
        raise ApiError(400, "validation_failed", "Choose a property to forward.", {"property_code": "Required."})
    from .. import properties as props_svc
    prop = props_svc.get_visible_property(u, code)
    text_override = d.get("text") if "text" in d else None
    media_ids = d.get("media_ids") if isinstance(d.get("media_ids"), list) else None
    sent = ms.forward_property_to_conversation(
        u,
        conv,
        prop,
        text=text_override,
        media_ids=media_ids,
        idempotency_key=d.get("idempotency_key"),
    )
    serialized = [ms.serialize_message(m) for m in sent]
    body = {
        "message": serialized[0] if serialized else None,
        "messages": serialized,
        "property_code": prop.code,
        "media_count": sum(1 for m in sent if m.msg_type in ("image", "video")),
    }
    if sent and all(m.status == "failed" for m in sent):
        first = sent[0]
        job_state = (first.meta or {}).get("outbound_job_state")
        if job_state == "blocked":
            body["error"] = {"code": "send_blocked", "message": first.error}
            body["anomaly"] = outbound_queue.get_chat_anomaly(conv.id)
            return jsonify(body), 409
        body["error"] = {"code": "send_failed", "message": "WhatsApp did not accept the forwarded property: " + first.error}
        return jsonify(body), 502
    return jsonify(body), 201


@bp.post("/conversations/<int:cid>/messages/<int:message_id>/forward")
@login_required
def forward(cid, message_id):
    u = current_user()
    owner_agent = _owner_agent_scope(u)
    destination = ms.get_visible_conversation(u, cid, owner_agent)
    if not ms.can_send(u, destination):
        raise ApiError(403, "forbidden", "You cannot send messages in this conversation.")
    source = db.session.get(Message, message_id)
    if not source:
        raise ApiError(404, "not_found", "Message not found.")
    ms.get_visible_conversation(u, source.conversation_id, owner_agent)
    if source.conversation_id == destination.id:
        raise ApiError(400, "invalid_destination", "Choose a different conversation.")
    d = _json() if isinstance(_json(), dict) else {}
    if source.msg_type in ("image", "video"):
        src_media = MessageMedia.query.filter_by(message_id=source.id).first()
        if not src_media or src_media.status != "stored" or not src_media.stored_name:
            raise ApiError(409, "media_unavailable", "This media file is not available to forward.")
        fpath = ms.media_dir() / src_media.stored_name
        if not fpath.is_file():
            raise ApiError(409, "media_unavailable", "This media file is not available to forward.")
        msg = ms.send_media_bytes(
            u,
            destination,
            data=fpath.read_bytes(),
            mime=src_media.mime,
            filename=src_media.filename or src_media.stored_name,
            kind=source.msg_type,
            caption=source.body or "",
            forwarded=True,
            idempotency_key=d.get("idempotency_key"),
        )
    elif source.msg_type in ("text", "button", "interactive") and source.body.strip():
        msg = ms.send_message(u, destination, text=source.body, forwarded=True, idempotency_key=d.get("idempotency_key"))
    else:
        raise ApiError(409, "unsupported_forward", "Only text, image, and video messages can be forwarded.")
    body = {"message": ms.serialize_message(msg)}
    if msg.status == "failed":
        job_state = (msg.meta or {}).get("outbound_job_state")
        if job_state == "blocked":
            body["error"] = {"code": "send_blocked", "message": msg.error}
            body["anomaly"] = outbound_queue.get_chat_anomaly(destination.id)
            return jsonify(body), 409
        body["error"] = {"code": "send_failed", "message": "WhatsApp did not accept the forwarded message: " + msg.error}
        return jsonify(body), 502
    return jsonify(body), 201


@bp.get("/conversations/<int:cid>/avatar")
@login_required
def conversation_avatar(cid):
    """Serve cached client profile picture for a visible conversation."""
    u = current_user()
    conv = ms.get_visible_conversation(u, cid, _owner_agent_scope(u))
    contact = db.session.get(ClientContact, conv.contact_id) if conv.contact_id else None
    rel = str(getattr(contact, "avatar_stored_name", "") or "").strip() if contact else ""
    if not rel or not store.exists(rel):
        raise ApiError(404, "not_found", "Profile picture not found.")
    try:
        fpath = store.path_of(rel)
    except store.MediaError:
        raise ApiError(404, "not_found", "Profile picture not found.") from None
    mime = contact.avatar_mime or "image/jpeg"
    resp = send_file(fpath, mimetype=mime, max_age=3600)
    resp.headers["Cache-Control"] = "private, max-age=3600"
    resp.headers["X-Frame-Options"] = "SAMEORIGIN"
    resp.headers["Content-Security-Policy"] = "default-src 'none'; img-src 'self'; frame-ancestors 'self'"
    return resp


@bp.delete("/conversations/<int:cid>")
@login_required
def delete_conversation(cid):
    u = current_user()
    conv = ms.get_visible_conversation(u, cid, _owner_agent_scope(u))
    if u.role != "owner" and not ms.can_send(u, conv):
        raise ApiError(403, "forbidden", "You cannot delete this conversation.")
    ms.delete_conversation(u, conv)
    return jsonify(ok=True, deleted_conversation_id=cid)


@bp.delete("/conversations/<int:cid>/messages/<int:message_id>")
@login_required
def delete_message(cid, message_id):
    u = current_user()
    conv = ms.get_visible_conversation(u, cid, _owner_agent_scope(u))
    ms.delete_message(u, conv, message_id)
    return jsonify(ok=True)


@bp.get("/conversations/<int:cid>/messages/<int:message_id>/link-preview/<int:index>/image")
@login_required
def link_preview_image(cid, message_id, index):
    u = current_user()
    ms.get_visible_conversation(u, cid, _owner_agent_scope(u))
    msg = db.session.get(Message, message_id)
    if not msg or msg.conversation_id != cid or msg.direction != "in":
        raise ApiError(404, "not_found", "Preview image not found.")
    urls = link_analysis.message_urls(msg)
    if index < 0 or index >= len(urls):
        raise ApiError(404, "not_found", "Preview image not found.")
    digest = hashlib.sha256(urls[index].encode("utf-8")).hexdigest()
    preview = db.session.get(LinkPreviewCache, digest)
    if not preview or not preview.image_data or preview.image_mime not in ("image/jpeg", "image/png", "image/webp"):
        raise ApiError(404, "not_found", "Preview image not found.")
    response = send_file(io.BytesIO(preview.image_data), mimetype=preview.image_mime, max_age=3600)
    response.headers["Cache-Control"] = "private, max-age=3600"
    return response


@bp.post("/conversations/<int:cid>/assign")
@owner_required
def assign(cid):
    conv = db.session.get(Conversation, cid)
    if not conv:
        raise ApiError(404, "not_found", "Conversation not found.")
    ms.get_visible_conversation(current_user(), cid, _owner_agent_scope(current_user()))
    d = _json() if isinstance(_json(), dict) else {}
    ms.assign(current_user(), conv, d.get("account"))
    return jsonify(conversation=ms.serialize_conversation(conv))


def _media_for(u, media_id):
    m = db.session.get(MessageMedia, media_id)
    msg = db.session.get(Message, m.message_id) if m else None
    if not m or not msg:
        raise ApiError(404, "not_found", "File not available.")
    ms.get_visible_conversation(u, msg.conversation_id, _owner_agent_scope(u))  # same visibility as the conversation itself
    return m, msg


@bp.get("/media/<int:media_id>")
@login_required
def media(media_id):
    m, msg = _media_for(current_user(), media_id)
    if m.status != "stored":
        raise ApiError(404, "not_found", "File not available.")
    if not m.stored_name or not (ms.media_dir() / m.stored_name).is_file():
        meta = msg.meta or {}
        is_evo_media = (
            meta.get("provider") == "evolution"
            or bool(meta.get("evolution_key"))
            or bool(meta.get("evolution_message"))
        )
        if is_evo_media:
            try:
                evolution.ensure_media_downloaded_on_demand(m, msg)
            except wa.WhatsAppError:
                raise ApiError(404, "not_found", "File not available from Evolution API.")
        else:
            raise ApiError(404, "not_found", "File not available.")
    inline = m.mime.startswith(ms.INLINE_MEDIA) and request.args.get("download") != "1"
    resp = send_file(ms.media_dir() / m.stored_name, mimetype=m.mime, as_attachment=not inline,
                     download_name=m.filename or m.stored_name, conditional=True)  # conditional = Range requests, so video/audio can seek
    resp.headers["Cache-Control"] = "private, max-age=3600"
    # the viewer shows PDFs in a frame of this same app; the global headers would forbid even that
    resp.headers["X-Frame-Options"] = "SAMEORIGIN"
    if m.mime == "application/pdf":
        resp.headers["Content-Security-Policy"] = "default-src 'self'; img-src 'self' data:; media-src 'self'; style-src 'self'; frame-ancestors 'self'"
    else:
        resp.headers["Content-Security-Policy"] = "default-src 'none'; img-src 'self'; media-src 'self'; style-src 'unsafe-inline'; frame-ancestors 'self'"
    return resp


@bp.get("/media/<int:media_id>/status")
@login_required
def media_status(media_id):
    """Polled by the chat while a file is still being downloaded from WhatsApp."""
    m, _ = _media_for(current_user(), media_id)
    return jsonify(media=ms.serialize_media(m))


@bp.post("/media/<int:media_id>/retry")
@login_required
def media_retry(media_id):
    m, _ = _media_for(current_user(), media_id)
    if m.status != "failed":
        raise ApiError(409, "not_retryable", "Only downloads that failed can be retried.")
    m.status, m.attempts, m.error = "pending", 0, ""
    db.session.commit()
    return jsonify(media=ms.serialize_media(m))


# ---------- business numbers and diagnostics (owner) ----------
@bp.put("/numbers/<int:number_id>")
@owner_required
def number_put(number_id):
    d = _json() if isinstance(_json(), dict) else {}
    row = WhatsAppPhoneNumber.query.filter_by(phone_number_id=str(number_id)).first()
    if row and row.agent_id is not None:
        raise ApiError(409, "dedicated_line", "This is an agent's dedicated line and must be managed through its line setup.")
    if row is None:
        row = WhatsAppPhoneNumber(phone_number_id=str(number_id), display_number="", active=True)
        db.session.add(row)
    if "default_agent" in d:
        code = d.get("default_agent")
        if code in (None, ""):
            row.default_agent_id = None
        else:
            agent = UserAccount.query.filter_by(account_code=code, role="agent", status="active").first()
            if not agent:
                raise ApiError(400, "invalid_agent", "Choose an active agent code.")
            row.default_agent_id = agent.id
    if "active" in d:
        row.active = bool(d.get("active"))
    db.session.commit()
    return jsonify(number={"id": row.id, "phone_number_id": row.phone_number_id or str(row.id),
                           "display_number": row.display_number, "default_agent": db.session.get(UserAccount, row.default_agent_id).account_code if row.default_agent_id else None,
                           "active": row.active})


@bp.get("/numbers")
@owner_required
def numbers():
    rows = WhatsAppPhoneNumber.query.filter(WhatsAppPhoneNumber.agent_id.isnot(None)).order_by(WhatsAppPhoneNumber.id).all()
    return jsonify(numbers=[{"phone_number_id": n.phone_number_id or "", "display_number": n.display_number, "active": n.active,
                             "agent": db.session.get(UserAccount, n.agent_id).account_code} for n in rows if n.phone_number_id])


def _rates():
    """Estimated price of one message in USD. WHATSAPP_COST_PER_MESSAGE_USD sets the default for sent messages;
    WHATSAPP_COST_TEXT_USD, WHATSAPP_COST_TEMPLATE_USD and WHATSAPP_COST_RECEIVED_USD override one kind each."""
    if evolution.is_evolution_active():
        return {"text": 0.0, "template": 0.0, "received": 0.0}
    def get(name, default):
        try:
            return float(os.environ[name])
        except (KeyError, ValueError):
            return default
    base = get("WHATSAPP_COST_PER_MESSAGE_USD", 0.0036)
    return {"text": get("WHATSAPP_COST_TEXT_USD", base), "template": get("WHATSAPP_COST_TEMPLATE_USD", base),
            "received": get("WHATSAPP_COST_RECEIVED_USD", 0.0)}


def _usage(start, end, rates):
    win = [Message.timestamp >= start, Message.timestamp < end]
    sent = [Message.direction == "out", Message.status.notin_(("failed", "pending")), *win]
    count = lambda *f: db.session.query(func.count(Message.id)).filter(*f).scalar() or 0
    tpl = count(*sent, Message.msg_type == "template")
    ai = count(*sent, Message.msg_type != "template", Message.source == "ai")
    agents = count(*sent, Message.msg_type != "template", Message.source != "ai")
    received = count(Message.direction == "in", *win)
    total = tpl + ai + agents + received
    rows = [("agent", "Sent by agents", agents, rates["text"]), ("ai", "Replied by AI", ai, rates["text"]),
            ("template", "Templates sent", tpl, rates["template"]), ("received", "Received", received, rates["received"])]
    categories = [{"key": k, "label": label, "count": n, "rate": r, "cost_usd": round(n * r, 4),
                   "pct": round(n * 100 / total, 1) if total else 0} for k, label, n, r in rows]
    # conversations where the client wrote this month and nobody answered in the same month
    wrote = {r[0] for r in db.session.query(Message.conversation_id).filter(Message.direction == "in", *win).distinct()}
    answered = {r[0] for r in db.session.query(Message.conversation_id).filter(Message.direction == "out", Message.status != "failed", *win).distinct()}
    unread = db.session.query(func.coalesce(func.sum(Conversation.unread_count), 0)) \
        .filter(Conversation.last_message_at >= start, Conversation.last_message_at < end).scalar()
    by_line = {}
    for number_id, kind, n in db.session.query(Conversation.number_id, Message.msg_type, func.count(Message.id)).select_from(Message) \
            .join(Conversation, Conversation.id == Message.conversation_id).filter(*sent).group_by(Conversation.number_id, Message.msg_type).all():
        row = by_line.setdefault(number_id, {"sent": 0, "cost_usd": 0.0})
        row["sent"] += n
        row["cost_usd"] += n * (rates["template"] if kind == "template" else rates["text"])
    numbers = {n.id: n for n in WhatsAppPhoneNumber.query.all()}
    lines = []
    for number_id, row in by_line.items():
        num = numbers.get(number_id)
        agent = db.session.get(UserAccount, num.agent_id) if num and num.agent_id else None
        lines.append({"label": agent.display_name if agent else "Earlier conversations", "number": num.display_number if num else "",
                      "sent": row["sent"], "cost_usd": round(row["cost_usd"], 4)})
    media = db.session.query(func.count(MessageMedia.id)).select_from(MessageMedia) \
        .join(Message, Message.id == MessageMedia.message_id).filter(MessageMedia.status == "stored", *win).scalar() or 0
    return {"categories": categories, "total_messages": total, "cost_usd": round(sum(c["cost_usd"] for c in categories), 4),
            "unread": int(unread or 0), "left": len(wrote - answered), "media": media,
            "failed": count(Message.direction == "out", Message.status == "failed", *win),
            "lines": sorted(lines, key=lambda x: -x["sent"])}


@bp.get("/usage")
@owner_required
def usage():
    """Message counts and estimated cost for one calendar month (UTC). ?month=2026-10, default: the current month."""
    now = datetime.now(timezone.utc)
    raw = request.args.get("month", "")
    if raw:
        parsed = re.fullmatch(r"(\d{4})-(0[1-9]|1[0-2])", raw)
        if not parsed:
            raise ApiError(400, "invalid_month", "Use a month like 2026-10.")
        y, m = int(parsed[1]), int(parsed[2])
    else:
        y, m = now.year, now.month
    start = datetime(y, m, 1, tzinfo=timezone.utc)
    end = datetime(y + (m == 12), m % 12 + 1, 1, tzinfo=timezone.utc)
    first = db.session.query(func.min(Message.timestamp)).scalar()
    cy, cm = (first.year, first.month) if first else (now.year, now.month)
    months = []
    while (cy, cm) <= (now.year, now.month):
        months.append({"value": f"{cy}-{cm:02d}", "label": datetime(cy, cm, 1).strftime("%B %Y")})
        cy, cm = cy + (cm == 12), cm % 12 + 1
    if not any(x["value"] == f"{y}-{m:02d}" for x in months):
        months.append({"value": f"{y}-{m:02d}", "label": start.strftime("%B %Y")})
    rates = _rates()
    provider = evolution.active_provider()
    return jsonify(month=f"{y}-{m:02d}", label=start.strftime("%B %Y"), months=months[-36:][::-1],
                   rates=rates, whatsapp_provider=provider, cost_enabled=(provider != "evolution"),
                   **_usage(start, end, rates))


@bp.get("/diagnostics")
@owner_required
def diagnostics():
    lines = WhatsAppPhoneNumber.query.filter(WhatsAppPhoneNumber.agent_id.isnot(None)).all()
    shared = services.get_setting(ms.ISSUES_KEY, [])
    configured = bool(wa.config()["token"] and wa.config()["phone_number_id"] and wa.config()["app_secret"] and wa.config()["verify_token"])
    return jsonify(configured=configured,
                   last_webhook_at=services.get_setting("wa_last_webhook_at"),
                   lines=[{"agent": db.session.get(UserAccount, l.agent_id).account_code, "complete": ms.setup_state(l)["complete"],
                           "last_webhook_at": services.get_setting(f"wa_last_webhook_at_{l.id}"), "issues": ms.issues_for(l)} for l in lines],
                   issues=shared,
                   last_error=services.get_setting("wa_last_error"),
                   failed_messages=Message.query.filter_by(status="failed").count(),
                   pending_media=MessageMedia.query.filter_by(status="pending").count(),
                   visibility=services.get_setting("whatsapp_visibility", "assigned"))


# ---------- self-service Evolution instance & QR per account (owner & every agent) ----------
def _my_line_view(me, line):
    provider = evolution.active_provider()
    st = ms.setup_state(line) if line else {"provider": provider, "instance_name": "", "evolution_connected": False,
                                            "provisioned": False, "sleep_state": "sleeping", "sleep_reason": "unopened",
                                            "verified_at": None, "last_webhook_at": None, "complete": False}
    inst = evolution.instance_name_for_line(line) if line else ""
    sess_status = outbound_queue.get_session_status(inst) if inst else {}
    return {
        "provider": provider,
        "whatsapp_provider": provider,
        "instance_name": inst,
        "evolution_connected": bool(st.get("evolution_connected")),
        "provisioned": bool(st.get("provisioned")),
        "sleep_state": st.get("sleep_state", "sleeping"),
        "sleep_reason": st.get("sleep_reason", ""),
        "complete": bool(st.get("complete")),
        "display_number": (line.display_number or "") if line else "",
        "verified_at": st.get("verified_at"),
        "last_webhook_at": st.get("last_webhook_at"),
        "line_id": line.id if line else None,
        "agent": {"code": me.account_code, "name": me.display_name},
        "reconnect_required": bool(sess_status.get("reconnect_required")) or (bool(inst) and not bool(st.get("evolution_connected"))),
        "session_status": sess_status,
    }


@bp.get("/my-line")
@role_required("owner", "agent")
def my_line_get():
    me = current_user()
    if evolution.is_evolution_active():
        existing = ms.own_line(me)
        had = bool(existing and evolution.get_instance_name(existing))
        line = evolution.ensure_line_for_account(me)
        changed = not had
        if _should_reconcile_live_evolution():
            changed = evolution.reconcile_line_connection_state(line, force=request.args.get("live") == "1") or changed
        if changed:
            db.session.commit()
    else:
        line = ms.own_line(me)
    return jsonify(_my_line_view(me, line))


@bp.post("/my-line/evolution/provision")
@role_required("owner", "agent")
def my_line_evolution_provision():
    me = current_user()
    line = evolution.ensure_line_for_account(me)
    d = request.get_json(silent=True) or {}
    webhook_url = evolution.resolve_webhook_url(request.host_url)
    res = evolution.provision_for_route(me, line, me, d, webhook_url)
    return jsonify(**res, line=_my_line_view(me, line))


@bp.get("/my-line/evolution/qr")
@role_required("owner", "agent")
def my_line_evolution_qr():
    me = current_user()
    line = evolution.ensure_line_for_account(me)
    res = evolution.qr_for_route(me, line, force_connect=request.args.get("refresh") == "1")
    return jsonify(**res, line=_my_line_view(me, line))


@bp.post("/my-line/evolution/sync")
@role_required("owner", "agent")
def my_line_evolution_sync():
    me = current_user()
    line = evolution.ensure_line_for_account(me)
    res = evolution.sync_for_route(me, line, webhook_url=evolution.resolve_webhook_url(request.host_url))
    return jsonify(**res, line=_my_line_view(me, line))


@bp.post("/my-line/evolution/logout")
@role_required("owner", "agent")
def my_line_evolution_logout():
    me = current_user()
    line = evolution.ensure_line_for_account(me)
    d = request.get_json(silent=True) or {}
    res = evolution.logout_for_route(me, line, me, d)
    return jsonify(**res, line=_my_line_view(me, line))


@bp.get("/facebook-posts")
@role_required("owner", "agent")
def list_facebook_posts():
    q = FacebookPost.query.order_by(FacebookPost.last_scraped_at.desc())
    ref = (request.args.get("property_ref_id") or "").strip()
    if ref:
        q = q.filter(FacebookPost.property_ref_id == ref)
    posts = q.limit(100).all()
    agent_ids = {p.attributed_agent_id for p in posts if p.attributed_agent_id}
    agents = {a.id: a for a in UserAccount.query.filter(UserAccount.id.in_(agent_ids)).all()} if agent_ids else {}
    return jsonify(posts=[
        {
            "post_id": p.post_id,
            "property_ref_id": p.property_ref_id,
            "attributed_agent_id": p.attributed_agent_id,
            "attributed_agent": {
                "id": agents[p.attributed_agent_id].id,
                "code": agents[p.attributed_agent_id].account_code,
                "name": agents[p.attributed_agent_id].display_name,
            } if p.attributed_agent_id and p.attributed_agent_id in agents else None,
            "raw_post_text": p.raw_post_text,
            "thumbnail_url": p.thumbnail_url,
            "gallery_urls": p.gallery_urls or ([p.thumbnail_url] if p.thumbnail_url else []),
            "preview_gallery_urls": [
                f"/api/whatsapp/facebook-posts/{p.post_id}/image/{idx}"
                for idx in range(min(4, len(p.gallery_urls or ([p.thumbnail_url] if p.thumbnail_url else []))))
            ],
            "engagement_score": p.engagement_score,
            "posted_at": services.iso(p.posted_at) if p.posted_at else None,
            "last_scraped_at": services.iso(p.last_scraped_at),
            "post_url": p.post_url,
        }
        for p in posts
    ])


@bp.get("/facebook-posts/<string:post_id>/image/<int:img_idx>")
@role_required("owner", "agent")
def facebook_post_image(post_id, img_idx):
    fb = db.session.get(FacebookPost, post_id)
    if not fb:
        raise ApiError(404, "not_found", "Facebook post preview not found.")
    gallery = fb.gallery_urls or ([fb.thumbnail_url] if fb.thumbnail_url else [])
    if img_idx < 0 or img_idx >= len(gallery):
        raise ApiError(404, "not_found", "Preview image not found.")
    target_url = str(gallery[img_idx] or "").strip()
    if not target_url:
        raise ApiError(404, "not_found", "Preview image not found.")

    # Reuse DB cache for index 0 when available
    cached_row = db.session.get(LinkPreviewCache, fb.url_hash) if (img_idx == 0 and fb.url_hash) else None
    if cached_row and cached_row.image_data and cached_row.image_mime in ("image/jpeg", "image/png", "image/webp"):
        resp = send_file(io.BytesIO(cached_row.image_data), mimetype=cached_row.image_mime, max_age=3600)
        resp.headers["Cache-Control"] = "private, max-age=3600"
        return resp

    from pathlib import Path
    import uuid

    ext_map = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}
    cache_dir = Path(current_app.config["MEDIA_DIR"]) / "fb_previews"
    cache_dir.mkdir(parents=True, exist_ok=True)
    url_digest = hashlib.sha256(target_url.encode("utf-8")).hexdigest()
    for mime, ext in ext_map.items():
        cached_file = cache_dir / f"{url_digest}{ext}"
        if cached_file.is_file():
            resp = send_file(cached_file, mimetype=mime, max_age=3600)
            resp.headers["Cache-Control"] = "private, max-age=3600"
            return resp

    img_data, img_mime = link_analysis.fetch_public_image_bytes(target_url)
    if not img_data or img_mime not in ext_map:
        raise ApiError(404, "not_found", "Preview image unavailable.")

    tmp_path = cache_dir / f"{url_digest}.{uuid.uuid4().hex[:8]}.part"
    final_path = cache_dir / f"{url_digest}{ext_map[img_mime]}"
    tmp_path.write_bytes(img_data)
    tmp_path.rename(final_path)
    if cached_row and not cached_row.image_data:
        cached_row.image_data, cached_row.image_mime = img_data, img_mime
        db.session.commit()

    resp = send_file(io.BytesIO(img_data), mimetype=img_mime, max_age=3600)
    resp.headers["Cache-Control"] = "private, max-age=3600"
    return resp


@bp.post("/conversations/<int:cid>/resume-sending")
@role_required("owner", "agent")
def resume_conversation_sending(cid):
    u = current_user()
    conv = ms.get_visible_conversation(u, cid, _owner_agent_scope(u))
    if not ms.can_send(u, conv):
        raise ApiError(403, "forbidden", "You cannot manage sending for this conversation.")
    d = _json() if isinstance(_json(), dict) else {}
    res = outbound_queue.resume_chat_anomaly(conv, u, requeue_blocked=bool(d.get("requeue_blocked", False)))
    return jsonify(ok=True, anomaly=res)


@bp.post("/sessions/<string:session_name>/resume")
@login_required
def resume_outbound_session(session_name):
    u = current_user()
    if u.role not in ("owner", "developer"):
        own = ms.own_line(u)
        own_inst = evolution.instance_name_for_line(own) if own else ""
        if not own or own_inst != session_name:
            raise ApiError(403, "forbidden", "You can only resume your own WhatsApp session.")
    res = outbound_queue.resume_session_with_check(session_name)
    return jsonify(**res), (200 if res.get("ok") else 409)

