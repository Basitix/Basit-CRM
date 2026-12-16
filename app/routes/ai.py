import re

from flask import Blueprint, jsonify, request

from .. import ai, messaging as ms, permissions, secrets_store as vault, services
from ..auth import current_user, login_required, owner_required, permission_required, role_required
from ..errors import ApiError
from ..extensions import db
from ..integrations import gemini
from ..models import AIProcessingRun, AIResponseDecision, Conversation, Message, UserAccount
from ..permissions import can

bp = Blueprint("ai", __name__, url_prefix="/api/ai")


def _json():
    d = request.get_json(silent=True)
    return d if isinstance(d, dict) else {}


def _decision(u, did):
    d = db.session.get(AIResponseDecision, did)
    if not d:
        raise ApiError(404, "not_found", "Suggestion not found.")
    owner_agent = ms.owner_agent_scope(request.args.get("agent")) if u.role == "owner" else None
    conv = ms.get_visible_conversation(u, d.conversation_id, owner_agent)  # same visibility as the conversation itself
    return d, conv


# ---------- the AI tab: key prompt, mode, status ----------
@bp.get("/status")
@login_required
def status():
    u = current_user()
    if not (u.role in ("owner", "developer") or can(u, "whatsapp.view_assigned")):
        raise ApiError(403, "forbidden", "You do not have access to this.")
    cfg = gemini.config(services.get_setting("ai_model", "") or None)
    out = {"key_set": bool(cfg["key"]), "key_in_app": vault.has_secret("gemini_api_key"), "model": cfg["model"],
           "enabled": bool(services.get_setting("ai_enabled", False)), "global_mode": ai.mode_for(None),
           "my_mode": ai.mode_for(u if u.role == "agent" else None), "how_it_works": services.automation_settings()["ai_how_it_works"],
           "can_set_key": u.role in ("owner", "developer"),
           "can_set_mode": u.role == "owner" or can(u, "ai.set_mode"), "can_review": can(u, "ai.review_suggestions")}
    if u.role == "owner":
        out["agents"] = [{"code": a.account_code, "name": a.display_name, "mode": (a.settings or {}).get("ai_mode")}
                         for a in UserAccount.query.filter_by(role="agent", status="active").order_by(UserAccount.id)]
        out["inbox_accounts"] = [{"code": a.account_code, "name": a.display_name, "status": a.status}
                                  for a in UserAccount.query.filter(UserAccount.role.in_(("owner", "agent")))
                                  .order_by(UserAccount.id)]
        out["traffic"] = ai.traffic_snapshot()
    return jsonify(out)


@bp.put("/key")
@role_required("owner", "developer")
def key_save():
    d = _json()
    key = d.get("api_key", "")
    errors = {}
    if not isinstance(key, str) or not 20 <= len(key.strip()) <= 300 or any(c.isspace() for c in key.strip()):
        errors["api_key"] = "Paste the full Gemini API key (no spaces)."
    model = d.get("model")
    if model is not None and (not isinstance(model, str) or len(model) > 60 or not re.fullmatch(r"[A-Za-z0-9._\-]*", model)):
        errors["model"] = "Use letters, numbers, dots and dashes only."
    if errors:
        services._fail(errors)
    vault.set_secret("gemini_api_key", key.strip())
    if model is not None:
        services.set_setting("ai_model", model)
    services.audit("ai.key_saved", current_user(), "integration", "gemini", {"model_changed": model is not None})  # never the key
    db.session.commit()
    return status()


@bp.delete("/key")
@role_required("owner", "developer")
def key_remove():
    vault.delete_secret("gemini_api_key")
    services.audit("ai.key_removed", current_user(), "integration", "gemini", {})
    db.session.commit()
    return status()


@bp.post("/key/check")
@role_required("owner", "developer")
def key_check():
    try:
        gemini.check_key(gemini.config(services.get_setting("ai_model", "") or None))
    except gemini.GeminiError as e:
        msg = {"auth": "Google did not accept this key.", "not_configured": "Save an API key first.",
               "quota": "The key is valid but over its limit right now."}.get(e.kind, "Could not reach Google. Try again shortly.")
        raise ApiError(502 if e.kind != "not_configured" else 400, "key_check_failed", msg)
    return jsonify(ok=True)


@bp.put("/mode")
@login_required
def set_mode():
    u, d = current_user(), _json()
    mode = d.get("mode")
    if mode not in (*ai.MODES, None):
        services._fail({"mode": "Choose Automatic or Approval only."})
    target_code = d.get("account")
    if u.role == "owner" and target_code:
        target = UserAccount.query.filter_by(account_code=target_code, role="agent", status="active").first()
        if not target:
            services._fail({"account": "Choose an active agent."})
        before = (target.settings or {}).get("ai_mode")
        services.patch_account_settings(target, {"ai_mode": mode} if mode else None,
                        remove=("ai_mode",) if mode is None else ())
        services.audit("ai.mode", u, "account", target.account_code, {"from": before, "to": mode})
    elif u.role == "owner":
        if mode is None:
            services._fail({"mode": "Choose Automatic or Approval only."})
        services.audit("ai.mode", u, "setting", "ai_mode", {"from": services.get_setting("ai_mode", "approval"), "to": mode})
        services.set_setting("ai_mode", mode)
    else:
        if not can(u, "ai.set_mode") or (target_code and target_code != u.account_code):
            raise ApiError(403, "forbidden", "You cannot change the AI mode.")
        services.patch_account_settings(u, {"ai_mode": mode} if mode else None,
                        remove=("ai_mode",) if mode is None else ())
        services.audit("ai.mode", u, "account", u.account_code, {"to": mode})
    db.session.commit()
    return status()


# ---------- reviewing suggestions ----------
@bp.get("/decisions")
@login_required
def decisions():
    u = current_user()
    owner_agent = ms.owner_agent_scope(request.args.get("agent")) if u.role == "owner" else None
    ids = [c.id for c in ms.visible_conversations_query(u, owner_agent).with_entities(Conversation.id)]
    q = AIResponseDecision.query.filter(AIResponseDecision.conversation_id.in_(ids or [-1]))
    if request.args.get("status") in ("pending", "processing", "sent", "dismissed"):
        q = q.filter_by(status=request.args["status"])
    return jsonify(decisions=ai.serialize_decisions(q.order_by(AIResponseDecision.id.desc()).limit(100)))


@bp.post("/decisions/<int:did>/approve")
@permission_required("ai.review_suggestions")
def approve(did):
    u = current_user()
    d, conv = _decision(u, did)
    if d.status != "pending":
        raise ApiError(409, "already_handled", "This suggestion was already handled.")
    if not ms.can_send(u, conv):
        raise ApiError(403, "forbidden", "You cannot send messages in this conversation.")
    conv = Conversation.query.filter_by(id=conv.id).with_for_update().one()
    if Message.query.filter_by(conversation_id=conv.id, direction="out").filter(
        Message.created_at >= d.created_at, Message.status != "failed"
    ).first():
        d.status, d.handled_by_code = "dismissed", u.account_code
        db.session.commit()
        raise ApiError(409, "already_answered", "A person has already replied to this conversation.")
    claimed = AIResponseDecision.query.filter_by(id=d.id, status="pending").update(
        {"status": "processing", "handled_by_code": u.account_code}, synchronize_session=False)
    db.session.commit()
    if not claimed:
        raise ApiError(409, "already_handled", "This suggestion is already being handled.")
    d = db.session.get(AIResponseDecision, did)
    text = _json().get("text", d.suggested_reply)
    try:
        msg = ms.send_message(u, conv, text=text, source="assisted")
    except ApiError:
        AIResponseDecision.query.filter_by(id=did, status="processing").update(
            {"status": "pending", "handled_by_code": None}, synchronize_session=False)
        db.session.commit()
        raise
    if msg.status == "failed":
        AIResponseDecision.query.filter_by(id=did, status="processing").update(
            {"status": "pending", "handled_by_code": None}, synchronize_session=False)
        db.session.commit()
        return jsonify(error={"code": "send_failed", "message": "WhatsApp did not accept the message: " + msg.error}), 502
    d.status, d.sent_message_id, d.handled_by_code = "sent", msg.id, u.account_code
    services.audit("ai.suggestion_approved", u, "conversation", str(conv.id), {"decision": d.id, "edited": text != d.suggested_reply})
    db.session.commit()
    return jsonify(ok=True, message=ms.serialize_message(msg))


@bp.post("/decisions/<int:did>/dismiss")
@permission_required("ai.review_suggestions")
def dismiss(did):
    u = current_user()
    d, _ = _decision(u, did)
    if d.status == "pending":
        d.status, d.handled_by_code = "dismissed", u.account_code
        services.audit("ai.suggestion_dismissed", u, "conversation", str(d.conversation_id), {"decision": d.id})
        db.session.commit()
    return jsonify(ok=True)


@bp.get("/runs")
@owner_required
def runs():
    rows = AIProcessingRun.query.order_by(AIProcessingRun.id.desc()).limit(50).all()
    return jsonify(runs=[{"id": r.id, "message_id": r.message_id, "status": r.status, "attempts": r.attempts, "error_kind": r.error_kind,
                          "error": r.error, "model": r.model, "created_at": services.iso(r.created_at)} for r in rows],
                   last_error=services.get_setting("ai_last_error"), traffic=ai.traffic_snapshot())
