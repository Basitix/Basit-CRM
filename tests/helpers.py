import hashlib
import hmac
import json
import time


class FakeResp:
    def __init__(self, status=200, data=None, content=b""):
        self.status_code, self._data, self._content = status, data, content

    def json(self):
        if self._data is None:
            raise ValueError("no json")
        return self._data

    def iter_content(self, n):
        for i in range(0, len(self._content), n):
            yield self._content[i:i + n]


def sign(raw, secret="app-secret"):
    return "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()


def inbound(mid="wamid.IN1", text="Hello", frm="201000000001", name="Client", pnid="1001", mtype="text", extra=None, ts=None):
    msg = {"id": mid, "from": frm, "timestamp": str(ts or int(time.time())), "type": mtype}
    if mtype == "text":
        msg["text"] = {"body": text}
    msg.update(extra or {})
    return {"object": "whatsapp_business_account", "entry": [{"id": "1", "changes": [{"field": "messages", "value": {
        "messaging_product": "whatsapp", "metadata": {"phone_number_id": pnid, "display_phone_number": "15550001111"},
        "contacts": [{"wa_id": frm, "profile": {"name": name}}], "messages": [msg]}}]}]}


def status_payload(pid, status, ts=None, pnid="1001", errors=None):
    s = {"id": pid, "status": status, "timestamp": str(ts or int(time.time())), "recipient_id": "201000000001"}
    if errors:
        s["errors"] = errors
    return {"object": "whatsapp_business_account", "entry": [{"id": "1", "changes": [{"field": "messages", "value": {
        "messaging_product": "whatsapp", "metadata": {"phone_number_id": pnid}, "statuses": [s]}}]}]}


def post_webhook(client, payload, secret="app-secret", signed=True):
    raw = json.dumps(payload).encode()
    headers = {"Content-Type": "application/json"}
    if signed:
        headers["X-Hub-Signature-256"] = sign(raw, secret)
    return client.http.post("/api/whatsapp/webhook", data=raw, headers=headers)


def gemini_ok(obj):
    return FakeResp(200, {"candidates": [{"content": {"parts": [{"text": json.dumps(obj)}]}}]})
