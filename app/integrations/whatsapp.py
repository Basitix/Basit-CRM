"""Official Meta WhatsApp Business Cloud API client. All network access goes through _request()."""
import hashlib
import hmac
import os

import requests


class WhatsAppError(Exception):
    """kind: token_expired | rate_limited | window_closed | temporary | rejected | not_configured | session_disconnected | instance_not_found | invalid_response"""

    def __init__(self, kind, message, status=0, code=None, payload=None):
        super().__init__(message)
        self.kind, self.message, self.status, self.code, self.payload = kind, message, status, code, payload

    @property
    def retryable(self):
        return self.kind in ("rate_limited", "temporary")


def config():
    from ..secrets_store import resolve  # values saved in the app win over environment variables
    return {"token": resolve("whatsapp_access_token", "WHATSAPP_ACCESS_TOKEN"),
            "phone_number_id": resolve("whatsapp_phone_number_id", "WHATSAPP_PHONE_NUMBER_ID"),
            "verify_token": resolve("whatsapp_verify_token", "WHATSAPP_VERIFY_TOKEN"),
            "app_secret": resolve("meta_app_secret", "META_APP_SECRET"),
            "version": os.environ.get("WHATSAPP_API_VERSION", "v26.0")}


def line_secret_name(line, key):
    return f"wa_line_{line.id}_{key}"


def config_for(line=None):
    """Credentials for one WhatsApp number. An agent's own line uses its own token and phone number ID;
    the app secret and verify token fall back to the shared ones only if the line has none of its own
    (for lines hosted under the same Meta app)."""
    cfg = config()
    if line is None or line.agent_id is None:
        return cfg
    from ..secrets_store import get_secret
    return {**cfg, "token": get_secret(line_secret_name(line, "token")) or "", "phone_number_id": line.phone_number_id or "",
            "verify_token": get_secret(line_secret_name(line, "verify_token")) or cfg["verify_token"],
            "app_secret": get_secret(line_secret_name(line, "app_secret")) or cfg["app_secret"]}


def configured(cfg):
    return bool(cfg["token"] and cfg["phone_number_id"])


def _request(method, url, **kw):  # patched in tests
    kw.setdefault("timeout", (5, 20))
    return requests.request(method, url, **kw)


def verify_signature(raw, header, secret):
    """Meta signs the raw body: X-Hub-Signature-256 = 'sha256=' + HMAC_SHA256(app_secret, body)."""
    if not secret or not header or not header.startswith("sha256="):
        return False
    expected = hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header[7:])


def _classify(resp):
    try:
        err = (resp.json() or {}).get("error", {})
    except ValueError:
        err = {}
    code, msg = err.get("code"), err.get("message") or f"HTTP {resp.status_code}"
    if resp.status_code == 401 or code == 190:
        kind = "token_expired"
    elif resp.status_code == 429 or code in (4, 80007, 130429, 131056):
        kind = "rate_limited"
    elif code == 131047:
        kind = "window_closed"
    elif resp.status_code >= 500:
        kind = "temporary"
    else:
        kind = "rejected"
    return WhatsAppError(kind, msg, resp.status_code, code)


def _call(method, url, cfg, **kw):
    try:
        resp = _request(method, url, headers={"Authorization": f"Bearer {cfg['token']}"}, **kw)
    except requests.RequestException as e:
        raise WhatsAppError("temporary", f"Network error: {e.__class__.__name__}")
    if resp.status_code >= 400:
        raise _classify(resp)
    return resp


def _base(cfg):
    return f"https://graph.facebook.com/{cfg['version']}"


def send(cfg, phone_number_id, payload):
    """POST a message; returns the provider message id. Success means *accepted*, not delivered."""
    resp = _call("POST", f"{_base(cfg)}/{phone_number_id}/messages", cfg, json={"messaging_product": "whatsapp", **payload})
    try:
        return resp.json()["messages"][0]["id"]
    except (ValueError, KeyError, IndexError):
        raise WhatsAppError("rejected", "Unexpected response from WhatsApp.", resp.status_code)


def upload_media(cfg, phone_number_id, file_bytes, mime, filename):
    """Upload an image or video to Meta Cloud API; returns the provider media id."""
    resp = _call(
        "POST",
        f"{_base(cfg)}/{phone_number_id}/media",
        cfg,
        data={"messaging_product": "whatsapp", "type": mime},
        files={"file": (filename or "media", file_bytes, mime)},
        timeout=(10, 120),
    )
    try:
        media_id = resp.json()["id"]
        if not media_id:
            raise KeyError("id")
        return str(media_id)
    except (ValueError, KeyError, TypeError):
        raise WhatsAppError("rejected", "Unexpected media upload response from WhatsApp.", resp.status_code)


def send_typing(cfg, phone_number_id, message_id):
    """Mark an inbound message read and display a native 'Typing...' indicator on Meta Cloud API."""
    if not message_id:
        return {}
    resp = _call(
        "POST",
        f"{_base(cfg)}/{phone_number_id}/messages",
        cfg,
        json={
            "messaging_product": "whatsapp",
            "status": "read",
            "message_id": str(message_id),
            "typing_indicator": {"type": "text"},
        },
    )
    try:
        return resp.json()
    except ValueError:
        return {}


def media_meta(cfg, media_id):
    return _call("GET", f"{_base(cfg)}/{media_id}", cfg).json()


def download(cfg, url, max_bytes):
    resp = _call("GET", url, cfg, stream=True)
    chunks, total = [], 0
    for chunk in resp.iter_content(65536):
        total += len(chunk)
        if total > max_bytes:
            raise WhatsAppError("rejected", "File is larger than the allowed size.")
        chunks.append(chunk)
    return b"".join(chunks)


def phone_number_info(cfg):
    """Verifies the credentials by reading the business number from Meta."""
    return _call("GET", f"{_base(cfg)}/{cfg['phone_number_id']}?fields=verified_name,display_phone_number", cfg).json()


def app_subscriptions(cfg, app_id):
    """What Meta has registered as this app's webhook (needs the App ID and App secret)."""
    try:
        resp = _request("GET", f"{_base(cfg)}/{app_id}/subscriptions", params={"access_token": f"{app_id}|{cfg['app_secret']}"})
    except requests.RequestException as e:
        raise WhatsAppError("temporary", f"Network error: {e.__class__.__name__}")
    if resp.status_code >= 400:
        raise _classify(resp)
    return resp.json().get("data", [])


def waba_apps(cfg, waba_id):
    """Apps currently subscribed to a WhatsApp Business Account's events."""
    return _call("GET", f"{_base(cfg)}/{waba_id}/subscribed_apps", cfg).json().get("data", [])


def subscribe_waba(cfg, waba_id):
    return _call("POST", f"{_base(cfg)}/{waba_id}/subscribed_apps", cfg).json()
