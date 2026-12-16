"""Baileys / Evolution API v2 message payload parser and ACK state normalizer."""
from datetime import datetime, timezone
from typing import Any, Optional

ACK_CODE_MAP: dict[int, str] = {
    0: "ERROR",
    1: "PENDING",
    2: "SERVER_ACK",
    3: "DELIVERY_ACK",
    4: "READ",
    5: "READ",  # PLAYED for voice notes
}

ACK_STR_MAP: dict[str, tuple[str, int]] = {
    "ERROR": ("ERROR", 0),
    "PENDING": ("PENDING", 1),
    "SERVER_ACK": ("SERVER_ACK", 2),
    "DELIVERY_ACK": ("DELIVERY_ACK", 3),
    "READ": ("READ", 4),
    "PLAYED": ("READ", 5),
}

ACK_RANK: dict[str, int] = {
    "ERROR": 0,
    "PENDING": 1,
    "SERVER_ACK": 2,
    "DELIVERY_ACK": 3,
    "READ": 4,
}


def normalize_ack(raw_status: Any) -> tuple[str, int]:
    if isinstance(raw_status, int):
        label = ACK_CODE_MAP.get(raw_status, "PENDING")
        return label, raw_status
    if isinstance(raw_status, str):
        upper = raw_status.strip().upper()
        if upper.isdigit():
            code = int(upper)
            return ACK_CODE_MAP.get(code, "PENDING"), code
        if upper in ACK_STR_MAP:
            return ACK_STR_MAP[upper]
    return "PENDING", 1


def parse_timestamp(ts_val: Any) -> datetime:
    if isinstance(ts_val, datetime):
        return ts_val if ts_val.tzinfo else ts_val.replace(tzinfo=timezone.utc)
    if isinstance(ts_val, dict) and "low" in ts_val:
        ts_val = ts_val["low"]
    if isinstance(ts_val, (int, float)):
        if ts_val > 1e12:
            ts_val = ts_val / 1000.0
        return datetime.fromtimestamp(ts_val, tz=timezone.utc)
    if isinstance(ts_val, str):
        try:
            if ts_val.isdigit():
                return parse_timestamp(int(ts_val))
            dt = datetime.fromisoformat(ts_val.replace("Z", "+00:00"))
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except ValueError:
            pass
    return datetime.now(timezone.utc)


def _unwrap_message_container(msg: dict[str, Any]) -> dict[str, Any]:
    """Unwrap ephemeral / viewOnce / documentWithCaption / editedMessage wrappers."""
    current = msg or {}
    for _ in range(4):
        if "ephemeralMessage" in current and isinstance(current["ephemeralMessage"], dict):
            current = current["ephemeralMessage"].get("message", {}) or {}
        elif "viewOnceMessage" in current and isinstance(current["viewOnceMessage"], dict):
            current = current["viewOnceMessage"].get("message", {}) or {}
        elif "viewOnceMessageV2" in current and isinstance(current["viewOnceMessageV2"], dict):
            current = current["viewOnceMessageV2"].get("message", {}) or {}
        elif "documentWithCaptionMessage" in current and isinstance(current["documentWithCaptionMessage"], dict):
            current = current["documentWithCaptionMessage"].get("message", {}) or {}
        elif "editedMessage" in current and isinstance(current["editedMessage"], dict):
            inner = current["editedMessage"].get("message", {}) or {}
            if inner:
                current = inner
            else:
                break
        else:
            break
    return current


def extract_edited_text(raw_msg: dict[str, Any]) -> Optional[str]:
    """Extract updated text/caption from any Baileys editedMessage / protocolMessage wrapper."""
    unwrapped = _unwrap_message_container(raw_msg or {})
    if "protocolMessage" in unwrapped and isinstance(unwrapped["protocolMessage"], dict):
        proto = unwrapped["protocolMessage"]
        if isinstance(proto.get("editedMessage"), dict):
            unwrapped = _unwrap_message_container(proto["editedMessage"])
    return (
        unwrapped.get("conversation")
        or (unwrapped.get("extendedTextMessage") or {}).get("text")
        or (unwrapped.get("imageMessage") or {}).get("caption")
        or (unwrapped.get("videoMessage") or {}).get("caption")
        or (unwrapped.get("documentMessage") or {}).get("caption")
    )


def _extract_quoted_info(inner_msg: dict[str, Any]) -> tuple[Optional[str], Optional[str]]:
    for key in (
        "extendedTextMessage",
        "imageMessage",
        "videoMessage",
        "audioMessage",
        "documentMessage",
    ):
        block = inner_msg.get(key)
        if isinstance(block, dict):
            ctx = block.get("contextInfo") or {}
            quoted_id = ctx.get("stanzaId")
            quoted_msg = ctx.get("quotedMessage") or {}
            if quoted_id or quoted_msg:
                q_text = (
                    quoted_msg.get("conversation")
                    or (quoted_msg.get("extendedTextMessage") or {}).get("text")
                    or (quoted_msg.get("imageMessage") or {}).get("caption")
                    or (quoted_msg.get("videoMessage") or {}).get("caption")
                    or ("[Media]" if quoted_msg else None)
                )
                return quoted_id, q_text
    return None, None


def parse_baileys_message(record: dict[str, Any]) -> dict[str, Any]:
    """
    Parse an Evolution API v2 / Baileys message record (from webhook or /chat/findMessages)
    into normalized fields for PostgreSQL MirroredMessage upsert.
    """
    key = record.get("key") or {}
    remote_jid = key.get("remoteJid") or record.get("remoteJid") or ""
    wa_message_id = key.get("id") or record.get("id") or ""
    from_me = bool(key.get("fromMe", False))
    participant_jid = key.get("participant") or record.get("participant")

    raw_msg = record.get("message") or {}
    msg = _unwrap_message_container(raw_msg)

    msg_type = "unknown"
    body: Optional[str] = None
    caption: Optional[str] = None
    media_url: Optional[str] = None
    media_mime: Optional[str] = None
    has_media = False
    protocol_action: Optional[dict[str, Any]] = None

    if "protocolMessage" in msg and isinstance(msg["protocolMessage"], dict):
        proto = msg["protocolMessage"]
        proto_type = proto.get("type")
        target_key = proto.get("key") or {}
        target_id = target_key.get("id")
        if proto_type in (0, "REVOKE"):
            msg_type = "protocol"
            protocol_action = {"action": "REVOKE", "target_wa_message_id": target_id}
        elif proto_type in (14, "MESSAGE_EDIT"):
            new_text = extract_edited_text(proto.get("editedMessage") or {})
            msg_type = "protocol"
            protocol_action = {
                "action": "EDIT",
                "target_wa_message_id": target_id,
                "new_body": new_text,
            }
        else:
            msg_type = "protocol"
            protocol_action = {"action": "IGNORE", "proto_type": proto_type}
    elif "conversation" in msg:
        msg_type = "text"
        body = msg.get("conversation")
    elif "extendedTextMessage" in msg and isinstance(msg["extendedTextMessage"], dict):
        msg_type = "text"
        body = msg["extendedTextMessage"].get("text")
    elif "imageMessage" in msg and isinstance(msg["imageMessage"], dict):
        msg_type = "image"
        im = msg["imageMessage"]
        caption = im.get("caption")
        body = caption or "[Image]"
        media_url = im.get("url")
        media_mime = im.get("mimetype") or "image/jpeg"
        has_media = True
    elif "videoMessage" in msg and isinstance(msg["videoMessage"], dict):
        msg_type = "video"
        vm = msg["videoMessage"]
        caption = vm.get("caption")
        body = caption or "[Video]"
        media_url = vm.get("url")
        media_mime = vm.get("mimetype") or "video/mp4"
        has_media = True
    elif "audioMessage" in msg and isinstance(msg["audioMessage"], dict):
        msg_type = "audio"
        am = msg["audioMessage"]
        body = "[Voice Note]" if am.get("ptt") else "[Audio]"
        media_url = am.get("url")
        media_mime = am.get("mimetype") or "audio/ogg; codecs=opus"
        has_media = True
    elif "documentMessage" in msg and isinstance(msg["documentMessage"], dict):
        msg_type = "document"
        dm = msg["documentMessage"]
        file_name = dm.get("fileName") or "Document"
        caption = dm.get("caption")
        body = f"[Document: {file_name}]" + (f" {caption}" if caption else "")
        media_url = dm.get("url")
        media_mime = dm.get("mimetype") or "application/octet-stream"
        has_media = True
    elif "stickerMessage" in msg and isinstance(msg["stickerMessage"], dict):
        msg_type = "sticker"
        sm = msg["stickerMessage"]
        body = "[Sticker]"
        media_url = sm.get("url")
        media_mime = sm.get("mimetype") or "image/webp"
        has_media = True
    elif "locationMessage" in msg and isinstance(msg["locationMessage"], dict):
        msg_type = "location"
        loc = msg["locationMessage"]
        loc_label = loc.get("name") or loc.get("address") or ""
        lat = loc.get("degreesLatitude")
        lng = loc.get("degreesLongitude")
        coords = f" ({lat}, {lng})" if lat is not None and lng is not None else ""
        body = f"[Location{': ' + loc_label if loc_label else ''}]{coords}"
    elif "liveLocationMessage" in msg and isinstance(msg["liveLocationMessage"], dict):
        msg_type = "location"
        loc = msg["liveLocationMessage"]
        caption = loc.get("caption")
        body = f"[Live Location]{' ' + caption if caption else ''}"
    elif "contactMessage" in msg and isinstance(msg["contactMessage"], dict):
        msg_type = "contact"
        cm = msg["contactMessage"]
        body = f"[Contact: {cm.get('displayName') or 'Card'}]"
    elif "contactsArrayMessage" in msg and isinstance(msg["contactsArrayMessage"], dict):
        msg_type = "contact"
        cam = msg["contactsArrayMessage"]
        body = f"[Contacts: {cam.get('displayName') or len(cam.get('contacts') or [])}]"
    elif any(k in msg for k in ("pollCreationMessage", "pollCreationMessageV2", "pollCreationMessageV3")):
        msg_type = "poll"
        pm = (
            msg.get("pollCreationMessage")
            or msg.get("pollCreationMessageV2")
            or msg.get("pollCreationMessageV3")
            or {}
        )
        body = f"[Poll: {pm.get('name') or 'Poll'}]"
    elif "reactionMessage" in msg and isinstance(msg["reactionMessage"], dict):
        msg_type = "reaction"
        rm = msg["reactionMessage"]
        emoji = rm.get("text") or ""
        target_id = (rm.get("key") or {}).get("id")
        body = f"Reacted {emoji}" if emoji else "Removed reaction"
        protocol_action = {"action": "REACTION", "target_wa_message_id": target_id, "emoji": emoji}
    elif record.get("messageType") == "conversation" and isinstance(raw_msg, dict):
        msg_type = "text"
        body = raw_msg.get("conversation")

    quoted_id, quoted_preview = _extract_quoted_info(msg)
    ack_status, ack_code = normalize_ack(record.get("status") or ("SERVER_ACK" if from_me else "DELIVERY_ACK"))

    # Distinguish whether an outbound message came from the agent's physical phone vs CRM API
    source_hint = (record.get("source") or "").lower()
    if from_me:
        sender_role = "CRM_API" if source_hint == "crm_api" else "AGENT_PHONE"
    else:
        sender_role = "CUSTOMER"

    ts = parse_timestamp(record.get("messageTimestamp") or record.get("createdAt"))
    push_name = record.get("pushName")

    return {
        "remote_jid": remote_jid,
        "wa_message_id": wa_message_id,
        "from_me": from_me,
        "sender_role": sender_role,
        "participant_jid": participant_jid,
        "message_type": msg_type,
        "body": body,
        "caption": caption,
        "media_url": media_url,
        "media_mime_type": media_mime,
        "has_media": has_media,
        "quoted_wa_message_id": quoted_id,
        "quoted_preview": quoted_preview,
        "ack_status": ack_status,
        "ack_code": ack_code,
        "message_timestamp": ts,
        "push_name": push_name,
        "protocol_action": protocol_action,
        "key": key,
    }
