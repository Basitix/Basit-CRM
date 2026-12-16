"""Offline read-only snapshot API (role-aware, built strictly from CACHE_POLICY) & owner device revocation."""
import gzip
import json

from flask import Blueprint, Response, jsonify, request

from .. import offline_policy, services
from ..auth import current_user, login_required, owner_required
from ..errors import ApiError
from ..extensions import db
from ..models import OfflineDevice, utcnow

bp = Blueprint("offline", __name__, url_prefix="/api/offline")


def _extract_device_id() -> str:
    raw = (request.headers.get("X-Device-Id") or "").strip()
    return raw[:64] if raw else ""


def _extract_device_label() -> str:
    explicit = (request.headers.get("X-Device-Label") or "").strip()
    if explicit:
        return explicit[:120]
    ua = (request.headers.get("User-Agent") or "").strip()
    return ua[:120] if ua else "Browser device"


def _touch_and_check_device(user) -> OfflineDevice | None:
    dev_id = _extract_device_id()
    if not dev_id:
        return None
    row = OfflineDevice.query.filter_by(user_id=user.id, device_id=dev_id).first()
    if row is not None:
        if row.revoked_at is not None:
            raise ApiError(
                403,
                "device_revoked",
                "This device has been revoked. Local offline data must be cleared.",
                extra={"wipe": True, "device_id": dev_id},
            )
        row.last_seen_at = utcnow()
        lbl = _extract_device_label()
        if lbl and lbl != "Browser device":
            row.label = lbl
        db.session.commit()
        return row

    row = OfflineDevice(
        user_id=user.id,
        device_id=dev_id,
        label=_extract_device_label(),
        created_at=utcnow(),
        last_seen_at=utcnow(),
    )
    db.session.add(row)
    db.session.commit()
    return row


def _serialize_device(d: OfflineDevice, current_dev_id: str = "") -> dict:
    return {
        "device_id": d.device_id,
        "label": d.label or "Browser device",
        "created_at": services.iso(d.created_at),
        "last_seen_at": services.iso(d.last_seen_at),
        "revoked_at": services.iso(d.revoked_at),
        "revoked": d.revoked_at is not None,
        "is_current": bool(current_dev_id and d.device_id == current_dev_id),
    }


@bp.get("/snapshot")
@login_required
def snapshot():
    u = current_user()
    _touch_and_check_device(u)

    after_id = None
    raw_after = request.args.get("after_id", "").strip()
    if raw_after:
        if not raw_after.isdigit() or int(raw_after) < 1:
            raise ApiError(400, "invalid_request", "after_id must be a positive integer.")
        after_id = int(raw_after)

    delta_only = request.args.get("delta", "").strip().lower() in ("1", "true", "yes")
    if delta_only and after_id is not None and u.role == "owner":
        # Lightweight append-only chat sync for owner tier (Section 10)
        msg_rule = offline_policy.policy_for("message", u.role)
        msgs = offline_policy._build_messages_section(u, msg_rule, after_id=after_id)
        max_id = max((m["id"] for m in msgs), default=after_id)
        payload = {
            "generated_at": services.iso(utcnow()),
            "delta": True,
            "after_id": after_id,
            "max_message_id": max_id,
            "messages": msgs,
        }
    else:
        payload = offline_policy.build_snapshot(u, after_id=after_id)

    raw_json = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")

    accept_encoding = (request.headers.get("Accept-Encoding") or "").lower()
    if "gzip" in accept_encoding:
        body = gzip.compress(raw_json, compresslevel=6)
        resp = Response(body, status=200, mimetype="application/json")
        resp.headers["Content-Encoding"] = "gzip"
        resp.headers["Vary"] = "Accept-Encoding"
    else:
        resp = Response(raw_json, status=200, mimetype="application/json")

    resp.headers["Cache-Control"] = "no-store"
    return resp


@bp.get("/devices")
@owner_required
def list_devices():
    u = current_user()
    cur_dev_id = _extract_device_id()
    rows = (
        OfflineDevice.query.filter_by(user_id=u.id)
        .order_by(OfflineDevice.last_seen_at.desc(), OfflineDevice.id.desc())
        .all()
    )
    return jsonify({"devices": [_serialize_device(d, cur_dev_id) for d in rows]})


@bp.post("/devices/<device_id>/revoke")
@owner_required
def revoke_device(device_id: str):
    u = current_user()
    dev = OfflineDevice.query.filter_by(user_id=u.id, device_id=device_id).first()
    if not dev:
        raise ApiError(404, "not_found", "Device not found.")
    if dev.revoked_at is None:
        dev.revoked_at = utcnow()
        services.audit("offline.device_revoke", u, "offline_device", dev.device_id, {"label": dev.label})
        db.session.commit()
    return jsonify({"device": _serialize_device(dev, _extract_device_id())})


@bp.delete("/devices/<device_id>")
@owner_required
def delete_device(device_id: str):
    u = current_user()
    dev = OfflineDevice.query.filter_by(user_id=u.id, device_id=device_id).first()
    if not dev:
        raise ApiError(404, "not_found", "Device not found.")
    services.audit("offline.device_delete", u, "offline_device", dev.device_id, {"label": dev.label})
    db.session.delete(dev)
    db.session.commit()
    return jsonify({"ok": True})
