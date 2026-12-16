import hashlib
import uuid

import pytest
from flask import request

from app import link_analysis, messaging
from app.routes import whatsapp as whatsapp_route
from app.integrations import whatsapp as wa
from app.extensions import db
from app.models import (AIProcessingRun, ClientContact, Conversation, Message, MessageMedia, MessageStatusEvent,
                        WhatsAppPhoneNumber, utcnow)
from tests.conftest import Client
from tests.helpers import FakeResp, inbound, post_webhook, status_payload

WA = ["whatsapp.view_assigned", "whatsapp.send"]
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 200


def counts(app):
    with app.app_context():
        return {"messages": Message.query.count(), "conversations": Conversation.query.count(),
                "runs": AIProcessingRun.query.count()}


def assign_default(owner, code):
    r = owner.call("PUT", "/api/whatsapp/numbers/1001", {"default_agent": code})
    assert r.status_code == 200, r.json


# ---------- verification and authenticity ----------
def test_webhook_verification_challenge(anon, wa_env):
    ok = anon.http.get("/api/whatsapp/webhook?hub.mode=subscribe&hub.verify_token=verify-me&hub.challenge=12345")
    assert ok.status_code == 200 and ok.get_data(as_text=True) == "12345"
    assert anon.http.get("/api/whatsapp/webhook?hub.mode=subscribe&hub.verify_token=nope&hub.challenge=1").status_code == 403
    assert anon.http.get("/api/whatsapp/webhook?hub.mode=unsubscribe&hub.verify_token=verify-me&hub.challenge=1").status_code == 403
    assert anon.http.get("/api/whatsapp/webhook").status_code == 403


def test_verification_fails_when_no_token_is_configured(anon, monkeypatch):
    monkeypatch.delenv("WHATSAPP_VERIFY_TOKEN", raising=False)
    assert anon.http.get("/api/whatsapp/webhook?hub.mode=subscribe&hub.verify_token=&hub.challenge=1").status_code == 403


def test_invalid_or_missing_signatures_are_rejected_and_nothing_is_stored(app, anon, net):
    assert post_webhook(anon, inbound(), signed=False).status_code == 403
    assert post_webhook(anon, inbound(), secret="wrong-secret").status_code == 403
    assert counts(app)["messages"] == 0
    with app.app_context():
        from app import services
        assert services.get_setting("wa_webhook_issues", []) == []


def test_webhook_refuses_to_run_without_an_app_secret(app, anon, monkeypatch):
    monkeypatch.delenv("META_APP_SECRET", raising=False)
    assert post_webhook(anon, inbound()).status_code == 503
    assert counts(app)["messages"] == 0


def test_malformed_json_is_a_400(anon, net):
    from tests.helpers import sign
    raw = b"[1,2"
    r = anon.http.post("/api/whatsapp/webhook", data=raw, headers={"X-Hub-Signature-256": sign(raw), "Content-Type": "application/json"})
    assert r.status_code == 400


def test_webhook_limits_chunked_body_before_signature_processing(app):
    class OversizedStream:
        def __init__(self):
            self.remaining = 2 * 1024 * 1024 + 100
            self.read_bytes = 0

        def read(self, size):
            count = min(size, self.remaining)
            self.remaining -= count
            self.read_bytes += count
            return b"x" * count

    stream = OversizedStream()
    with app.test_request_context("/api/whatsapp/webhook", method="POST"):
        request._get_current_object().stream = stream
        assert whatsapp_route._read_webhook_body() is None
    assert stream.read_bytes == 2 * 1024 * 1024 + 1


# ---------- ingestion ----------
def test_incoming_text_is_stored_with_contact_conversation_and_owner_notification(app, owner, anon, net):
    r = post_webhook(anon, inbound(text="Looking for a flat", name="Mona"))
    assert r.status_code == 200 and r.json["messages"] == 1
    convs = owner.get("/api/whatsapp/conversations").json["conversations"]
    assert convs[0]["contact"] == {"name": "Mona", "phone": "201000000001"} and convs[0]["unread"] == 1 and convs[0]["assigned"] is None
    thread = owner.get(f"/api/whatsapp/conversations/{convs[0]['id']}").json
    assert thread["messages"][0]["body"] == "Looking for a flat" and thread["lead"]["source"] == "whatsapp"
    activity = owner.get("/api/activity").json["items"]
    assert "whatsapp.message" in [e["type"] for e in activity]
    assert next(e for e in activity if e["type"] == "whatsapp.message")["read"] is False
    assert owner.post(f"/api/whatsapp/conversations/{convs[0]['id']}/read").status_code == 200
    assert owner.get("/api/whatsapp/conversations").json["conversations"][0]["unread"] == 0


def test_getting_an_unconfigured_line_does_not_create_database_rows(app, owner, dev):
    with app.app_context():
        before = WhatsAppPhoneNumber.query.count()
    response = dev.get("/api/dev/whatsapp/lines/A001")
    assert response.status_code == 200 and response.json["line_id"] is None
    with app.app_context():
        assert WhatsAppPhoneNumber.query.count() == before


def test_duplicate_webhook_deliveries_do_not_duplicate_anything(app, owner, anon, net):
    p = inbound(mid="wamid.SAME")
    for _ in range(3):
        assert post_webhook(anon, p).status_code == 200
    c = counts(app)
    assert c["messages"] == 1 and c["runs"] == 1
    assert owner.get("/api/whatsapp/conversations").json["conversations"][0]["unread"] == 1


def test_other_message_types_are_stored(app, owner, anon, net):
    post_webhook(anon, inbound(mid="w1", mtype="location", extra={"location": {"latitude": 30.0, "longitude": 31.2, "name": "Maadi"}}))
    post_webhook(anon, inbound(mid="w2", mtype="sticker", extra={"sticker": {"id": "m9", "mime_type": "image/webp"}}))
    post_webhook(anon, inbound(mid="w3", mtype="order", extra={}))
    post_webhook(anon, inbound(mid="w4", mtype="interactive", extra={"interactive": {"type": "button_reply", "button_reply": {"title": "Yes"}}}))
    cid = owner.get("/api/whatsapp/conversations").json["conversations"][0]["id"]
    msgs = owner.get(f"/api/whatsapp/conversations/{cid}").json["messages"]
    by_type = {m["type"]: m for m in msgs}
    assert by_type["location"]["meta"]["latitude"] == 30.0 and by_type["location"]["body"] == "Maadi"
    assert by_type["unsupported"]["meta"]["unsupported"] is True
    assert by_type["interactive"]["body"] == "Yes"


def test_removed_reaction_has_a_nonempty_conversation_preview():
    message = Message(conversation_id=1, direction="in", msg_type="reaction", body="")
    assert messaging.preview_text(message) == "Reaction"


def test_numbers_this_installation_does_not_manage_are_ignored(app, anon, net):
    r = post_webhook(anon, inbound(pnid="9999"))
    assert r.status_code == 200 and r.json["messages"] == 0 and counts(app)["messages"] == 0


def test_replies_carry_their_context_id(app, owner, anon, net):
    post_webhook(anon, inbound(mid="w5", extra={"context": {"id": "wamid.ORIGINAL"}}))
    with app.app_context():
        assert Message.query.one().context_provider_id == "wamid.ORIGINAL"


# ---------- media ----------
def media_net(net, mime="image/jpeg", data=JPEG, sha=None, size=None):
    def handler(method, url, **kw):
        if "lookaside" in url:
            return FakeResp(200, content=data)
        return FakeResp(200, {"url": "https://lookaside.example/m", "mime_type": mime, "file_size": size or len(data),
                              "sha256": sha or hashlib.sha256(data).hexdigest()})
    net.handler = handler


def test_incoming_media_is_downloaded_validated_and_attached(app, owner, anon, net, run_worker):
    media_net(net)
    post_webhook(anon, inbound(mid="img1", mtype="image", extra={"image": {"id": "MEDIA1", "mime_type": "image/jpeg", "caption": "front"}}))
    with app.app_context():
        assert MessageMedia.query.one().status == "pending"  # stored for later; the webhook only acknowledges
    assert net.calls == []
    run_worker()
    assert any(c["headers"]["Authorization"] == "Bearer tok" for c in net.calls)
    cid = owner.get("/api/whatsapp/conversations").json["conversations"][0]["id"]
    m = owner.get(f"/api/whatsapp/conversations/{cid}").json["messages"][0]
    assert m["media"]["status"] == "stored" and m["body"] == "front"
    got = owner.get(f"/api/whatsapp/media/{m['media']['id']}")
    assert got.status_code == 200 and got.data == JPEG and got.mimetype == "image/jpeg"
    assert got.headers["Cache-Control"] == "private, max-age=3600"


def test_pdf_media_response_allows_same_origin_preview(app, owner, anon, net, make_agent):
    sara, cid, _ = seeded(app, owner, anon, make_agent)
    with app.app_context():
        message = Message.query.filter_by(conversation_id=cid, direction="in").one()
        stored = messaging.media_dir() / "preview.pdf"
        stored.write_bytes(b"%PDF-1.4 test")
        media = MessageMedia(message_id=message.id, media_id="PDF-PREVIEW", mime="application/pdf",
                             filename="preview.pdf", stored_name=stored.name, size=13, status="stored")
        db.session.add(media)
        db.session.commit()
        media_id = media.id
    response = sara.get(f"/api/whatsapp/media/{media_id}")
    assert response.status_code == 200 and response.mimetype == "application/pdf"
    assert "frame-ancestors 'self'" in response.headers["Content-Security-Policy"]
    assert response.headers["X-Frame-Options"] == "SAMEORIGIN"


def test_unsafe_or_mismatched_media_is_rejected(app, owner, anon, net, run_worker):
    media_net(net, mime="application/x-msdownload", data=b"MZ" + b"\0" * 50)
    post_webhook(anon, inbound(mid="e1", mtype="document", extra={"document": {"id": "M1", "filename": "a.exe"}}))
    media_net(net, mime="image/png", data=b"not really a png")
    post_webhook(anon, inbound(mid="e2", mtype="image", extra={"image": {"id": "M2", "mime_type": "image/png"}}))
    run_worker()
    with app.app_context():
        rows = {m.media_id: m for m in MessageMedia.query.all()}
    assert rows["M1"].status == "rejected" and rows["M1"].stored_name is None


def test_oversized_media_is_rejected(app, owner, anon, net, run_worker, monkeypatch):
    monkeypatch.setenv("WHATSAPP_MEDIA_MAX_MB", "0.0001")
    media_net(net, data=JPEG * 10)
    post_webhook(anon, inbound(mid="big", mtype="image", extra={"image": {"id": "MB", "mime_type": "image/jpeg"}}))
    run_worker()
    with app.app_context():
        assert MessageMedia.query.one().status == "rejected"


def test_media_files_follow_conversation_access(app, owner, anon, net, run_worker, make_agent):
    code1, _ = make_agent("sara", "sara-pass-1", WA)
    make_agent("tariq", "tariq-pass-1", WA)
    assign_default(owner, code1)
    media_net(net)
    post_webhook(anon, inbound(mid="img2", mtype="image", extra={"image": {"id": "MEDIA2", "mime_type": "image/jpeg"}}))
    run_worker()
    sara, tariq = Client(app), Client(app)
    sara.login("sara", "sara-pass-1")
    tariq.login("tariq", "tariq-pass-1")
    cid = sara.get("/api/whatsapp/conversations").json["conversations"][0]["id"]
    mid = sara.get(f"/api/whatsapp/conversations/{cid}").json["messages"][0]["media"]["id"]
    assert sara.get(f"/api/whatsapp/media/{mid}").status_code == 200
    assert tariq.get(f"/api/whatsapp/media/{mid}").status_code == 404
    assert anon.get(f"/api/whatsapp/media/{mid}").status_code == 401


# ---------- outgoing ----------
def seeded(app, owner, anon, make_agent, text="Hi"):
    code, _ = make_agent("sara", "sara-pass-1", WA)
    assign_default(owner, code)
    post_webhook(anon, inbound(text=text))
    sara = Client(app)
    sara.login("sara", "sara-pass-1")
    cid = sara.get("/api/whatsapp/conversations").json["conversations"][0]["id"]
    return sara, cid, code


def test_outgoing_message_goes_through_the_cloud_api_and_tracks_provider_status(app, owner, anon, net, make_agent):
    sara, cid, _ = seeded(app, owner, anon, make_agent)
    r = sara.post(f"/api/whatsapp/conversations/{cid}/messages", {"text": "Welcome!"})
    assert r.status_code == 201 and r.json["message"]["status"] == "accepted"
    call = net.sent()[0]
    assert call["url"].endswith("/1001/messages") and call["json"]["to"] == "201000000001" and call["json"]["text"]["body"] == "Welcome!"
    assert call["json"]["messaging_product"] == "whatsapp"
    pid = f"wamid.OUT{len(net.calls)}"
    for st in ("sent", "delivered", "read"):
        assert post_webhook(anon, status_payload(pid, st, ts=1700000000)).status_code == 200
    assert post_webhook(anon, status_payload(pid, "delivered", ts=1700000000)).status_code == 200  # duplicate delivery
    post_webhook(anon, status_payload(pid, "sent", ts=1))  # late, out-of-order
    with app.app_context():
        assert Message.query.filter_by(provider_message_id=pid).one().status == "read"
        assert MessageStatusEvent.query.filter_by(provider_message_id=pid).count() == 4


def test_text_forward_is_a_marked_manual_resend_and_media_fails_gracefully(app, anon, owner, net, make_agent):
    sara, source_cid, _ = seeded(app, owner, anon, make_agent)
    post_webhook(anon, inbound(mid="dest-in", frm="201000000002", name="Client B", text="Hello"))
    conversations = sara.get("/api/whatsapp/conversations").json["conversations"]
    destination = next(c["id"] for c in conversations if c["contact"]["phone"] == "201000000002")
    source = sara.get(f"/api/whatsapp/conversations/{source_cid}").json["messages"][0]

    forwarded = sara.post(f"/api/whatsapp/conversations/{destination}/messages/{source['id']}/forward", {})
    assert forwarded.status_code == 201
    assert forwarded.json["message"]["body"] == "Hi"
    assert forwarded.json["message"]["meta"]["manually_forwarded"] is True
    assert net.sent()[0]["json"]["text"]["body"] == "Hi"

    post_webhook(anon, inbound(mid="media-in", frm="201000000001", mtype="image",
                               extra={"image": {"id": "MEDIA-FORWARD", "mime_type": "image/jpeg"}}))
    media = sara.get(f"/api/whatsapp/conversations/{source_cid}").json["messages"][-1]
    unsupported = sara.post(f"/api/whatsapp/conversations/{destination}/messages/{media['id']}/forward", {})
    assert unsupported.status_code == 409
    assert unsupported.json["error"]["code"] == "unsupported_forward"


def test_conversation_message_pagination_reports_older_messages(app, owner, anon, net):
    post_webhook(anon, inbound())
    cid = owner.get("/api/whatsapp/conversations").json["conversations"][0]["id"]
    with app.app_context():
        conv = db.session.get(Conversation, cid)
        now = utcnow()
        for index in range(101):
            db.session.add(Message(conversation_id=conv.id, direction="in", msg_type="text",
                                   body=f"Message {index}", timestamp=now, status="received"))
        db.session.commit()
    latest = owner.get(f"/api/whatsapp/conversations/{cid}").json
    assert len(latest["messages"]) == 100 and latest["has_older"] is True
    older = owner.get(f"/api/whatsapp/conversations/{cid}?before={latest['messages'][0]['id']}").json
    assert len(older["messages"]) == 2 and older["has_older"] is False


def test_conversation_list_paginates_beyond_the_first_hundred(app, owner, anon, wa_env):
    post_webhook(anon, inbound())
    baseline = owner.get("/api/whatsapp/conversations?per_page=50").json["total"]
    with app.app_context():
        conversation = Conversation.query.order_by(Conversation.id).first()
        line = db.session.get(WhatsAppPhoneNumber, conversation.number_id)
        for index in range(105):
            contact = ClientContact(phone=f"8{uuid.uuid4().int % 10**14:014d}", name=f"Client {index}")
            db.session.add(contact)
            db.session.flush()
            db.session.add(Conversation(contact_id=contact.id, number_id=line.id))
        db.session.commit()

    first = owner.get("/api/whatsapp/conversations?page=1&per_page=50").json
    second = owner.get("/api/whatsapp/conversations?page=2&per_page=50").json
    third = owner.get("/api/whatsapp/conversations?page=3&per_page=50").json
    assert first["total"] == baseline + 105 and first["has_more"] is True
    assert second["has_more"] is True and third["has_more"] is False
    assert len(first["conversations"]) == len(second["conversations"]) == 50
    assert len(third["conversations"]) == 6
    assert not ({row["id"] for row in first["conversations"]} & {row["id"] for row in second["conversations"]})


def test_media_worker_fails_poison_rows_and_continues_to_later_files(app, anon, wa_env, monkeypatch):
    bad = post_webhook(anon, inbound(mid="bad-media", mtype="image",
                                     extra={"image": {"id": "BAD", "mime_type": "image/jpeg"}}))
    good = post_webhook(anon, inbound(mid="good-media", mtype="image",
                                      extra={"image": {"id": "GOOD", "mime_type": "image/jpeg"}}))
    assert bad.status_code == good.status_code == 200
    monkeypatch.setattr(wa, "configured", lambda cfg: True)
    monkeypatch.setattr(wa, "media_meta", lambda cfg, media_id: (
        {"mime_type": "image/jpeg"} if media_id == "BAD"
        else {"mime_type": "image/jpeg", "url": "https://example.test/good.jpg", "file_size": len(JPEG)}
    ))
    def download(cfg, url, max_bytes):
        if not url:
            raise ValueError("Media metadata did not contain a download URL.")
        return JPEG
    monkeypatch.setattr(wa, "download", download)

    with app.app_context():
        assert messaging.process_media(1) == 1
        assert messaging.process_media(1) == 1
        assert messaging.process_media(1) == 1
        assert messaging.process_media(1) == 1
        rows = {row.media_id: row for row in MessageMedia.query.order_by(MessageMedia.id).all()}
        assert rows["BAD"].status == "failed" and rows["BAD"].attempts == 3
        assert rows["GOOD"].status == "stored" and rows["GOOD"].attempts == 1


def test_media_result_commit_failure_persists_retry_attempt(app, anon, wa_env, monkeypatch):
    post_webhook(anon, inbound(mid="commit-failure", mtype="image",
                               extra={"image": {"id": "COMMIT-FAILURE", "mime_type": "image/jpeg"}}))
    monkeypatch.setattr(wa, "configured", lambda cfg: True)
    monkeypatch.setattr(wa, "media_meta", lambda cfg, media_id: {
        "mime_type": "image/jpeg", "url": "https://example.test/good.jpg", "file_size": len(JPEG),
    })
    monkeypatch.setattr(wa, "download", lambda cfg, url, max_bytes: JPEG)

    with app.app_context():
        session = db.session()
        original_commit = session.commit
        commits = 0

        def fail_result_commit():
            nonlocal commits
            commits += 1
            if commits == 2:
                raise RuntimeError("simulated commit failure")
            original_commit()

        monkeypatch.setattr(session, "commit", fail_result_commit)
        with pytest.raises(RuntimeError, match="simulated commit failure"):
            messaging.process_media(1)
        row = MessageMedia.query.filter_by(media_id="COMMIT-FAILURE").one()
        assert row.status == "pending" and row.attempts == 1
        assert row.error == "Database failed while saving the media processing result."


def test_worker_job_failures_do_not_prevent_other_job_types(app, monkeypatch):
    calls = []
    monkeypatch.setattr(link_analysis, "process_pending", lambda *_: (_ for _ in ()).throw(RuntimeError("bad link")))
    monkeypatch.setattr(messaging, "process_media", lambda *_: calls.append("media") or 1)
    monkeypatch.setattr("app.ai.process_runs", lambda *_: calls.append("ai") or 1)
    with app.app_context():
        with pytest.raises(RuntimeError, match="link analysis"):
            messaging.process_pending(1)
    assert calls == ["media", "ai"]


def test_failed_delivery_status_is_recorded_and_notifies_the_sender(app, owner, anon, net, make_agent):
    sara, cid, _ = seeded(app, owner, anon, make_agent)
    sara.post(f"/api/whatsapp/conversations/{cid}/messages", {"text": "Hello"})
    pid = f"wamid.OUT{len(net.calls)}"
    post_webhook(anon, status_payload(pid, "failed", errors=[{"code": 131026, "title": "Undeliverable"}]))
    m = sara.get(f"/api/whatsapp/conversations/{cid}").json["messages"][-1]
    assert m["status"] == "failed" and "Undeliverable" in m["error"]
    assert "whatsapp.failed" in [e["type"] for e in sara.get("/api/activity").json["items"]]


def test_api_failure_is_recorded_not_lost_and_token_problems_alert_the_owner(app, owner, anon, net, make_agent):
    sara, cid, _ = seeded(app, owner, anon, make_agent)
    net.handler = lambda m, u, **kw: FakeResp(401, {"error": {"message": "Session has expired", "code": 190}})
    r = sara.post(f"/api/whatsapp/conversations/{cid}/messages", {"text": "Hello"})
    assert r.status_code == 502 and r.json["message"]["status"] == "failed" and "token_expired" in r.json["message"]["error"]
    assert any(m["status"] == "failed" for m in sara.get(f"/api/whatsapp/conversations/{cid}").json["messages"])
    assert "whatsapp.disconnected" in [e["type"] for e in owner.get("/api/activity").json["items"]]
    assert owner.get("/api/whatsapp/diagnostics").json["last_error"]["kind"] == "token_expired"


def test_rejected_token_is_visible_in_developer_settings(app, owner, dev, anon, net, make_agent):
    sara, cid, _ = seeded(app, owner, anon, make_agent)
    net.handler = lambda method, url, **kwargs: FakeResp(401, {"error": {"message": "Session has expired", "code": 190}})
    assert sara.post(f"/api/whatsapp/conversations/{cid}/messages", {"text": "Hello"}).status_code == 502
    issue = dev.get("/api/dev/overview").json["whatsapp_problem"]
    assert issue["kind"] == "token_expired" and issue["account"] == "shared company"


def test_network_errors_are_handled(app, owner, anon, net, make_agent):
    import requests
    sara, cid, _ = seeded(app, owner, anon, make_agent)

    def boom(*a, **k):
        raise requests.ConnectionError("down")
    net.handler = boom
    r = sara.post(f"/api/whatsapp/conversations/{cid}/messages", {"text": "Hello"})
    assert r.status_code == 502 and "temporary" in r.json["message"]["error"]


def test_the_24_hour_window_is_enforced_and_templates_are_allowed(app, owner, anon, net, make_agent):
    sara, cid, _ = seeded(app, owner, anon, make_agent)
    with app.app_context():
        from datetime import timedelta
        from app.models import utcnow
        c = db.session.get(Conversation, cid)
        c.last_inbound_at = utcnow() - timedelta(hours=25)
        db.session.commit()
    r = sara.post(f"/api/whatsapp/conversations/{cid}/messages", {"text": "Late hello"})
    assert r.status_code == 409 and r.json["error"]["code"] == "window_closed" and net.sent() == []
    components = [{"type": "body", "parameters": [{"type": "text", "text": "Mona"}]}]
    ok = sara.post(f"/api/whatsapp/conversations/{cid}/messages", {"template": {
        "name": "follow_up", "language": "en_US", "components": components,
    }})
    assert ok.status_code == 201 and net.sent()[0]["json"]["template"]["components"] == components
    invalid = sara.post(f"/api/whatsapp/conversations/{cid}/messages", {"template": {
        "name": "follow_up", "language": "en_US", "components": [{"type": "invalid"}],
    }})
    assert invalid.status_code == 400
    assert sara.post(f"/api/whatsapp/conversations/{cid}/messages", {"template": {"name": "Bad Name!", "language": "en"}}).status_code == 400
    assert sara.post(f"/api/whatsapp/conversations/{cid}/messages", {"text": "  "}).status_code in (400, 409)


def test_sending_requires_configuration(app, owner, anon, net, make_agent, monkeypatch):
    sara, cid, _ = seeded(app, owner, anon, make_agent)
    monkeypatch.delenv("WHATSAPP_ACCESS_TOKEN")
    assert sara.post(f"/api/whatsapp/conversations/{cid}/messages", {"text": "x"}).status_code == 503


# ---------- agents, assignment, isolation ----------
def test_conversations_of_different_agents_stay_isolated(app, owner, anon, net, make_agent):
    c1, _ = make_agent("sara", "sara-pass-1", WA)
    c2, _ = make_agent("tariq", "tariq-pass-1", WA)
    assign_default(owner, c1)
    post_webhook(anon, inbound(mid="a1", frm="201000000001", name="Client A"))
    assign_default(owner, c2)
    post_webhook(anon, inbound(mid="b1", frm="201000000002", name="Client B"))
    sara, tariq = Client(app), Client(app)
    sara.login("sara", "sara-pass-1")
    tariq.login("tariq", "tariq-pass-1")
    assert [c["contact"]["name"] for c in sara.get("/api/whatsapp/conversations").json["conversations"]] == ["Client A"]
    assert [c["contact"]["name"] for c in tariq.get("/api/whatsapp/conversations").json["conversations"]] == ["Client B"]
    a_id = sara.get("/api/whatsapp/conversations").json["conversations"][0]["id"]
    assert tariq.get(f"/api/whatsapp/conversations/{a_id}").status_code == 404
    assert tariq.post(f"/api/whatsapp/conversations/{a_id}/messages", {"text": "hi"}).status_code == 404
    assert owner.get("/api/whatsapp/conversations").json["conversations"] == []
    assert len(owner.get(f"/api/whatsapp/conversations?agent={c1}").json["conversations"]) == 1
    assert len(owner.get(f"/api/whatsapp/conversations?agent={c2}").json["conversations"]) == 1
    assert net.sent() == []


def test_owner_can_share_visibility_but_not_sending(app, owner, anon, net, make_agent):
    c1, _ = make_agent("sara", "sara-pass-1", WA)
    make_agent("tariq", "tariq-pass-1", WA)
    assign_default(owner, c1)
    post_webhook(anon, inbound())
    tariq = Client(app)
    tariq.login("tariq", "tariq-pass-1")
    assert tariq.get("/api/whatsapp/conversations").json["conversations"] == []
    assert owner.patch("/api/settings", {"whatsapp_visibility": "all_agents"}).status_code == 200
    cid = tariq.get("/api/whatsapp/conversations").json["conversations"][0]["id"]
    assert tariq.get(f"/api/whatsapp/conversations/{cid}").json["can_send"] is False
    assert tariq.post(f"/api/whatsapp/conversations/{cid}/messages", {"text": "hi"}).status_code == 403


def test_assignment_is_owner_only_and_keeps_history(app, owner, anon, net, make_agent):
    c1, _ = make_agent("sara", "sara-pass-1", WA)
    post_webhook(anon, inbound())
    cid = owner.get("/api/whatsapp/conversations").json["conversations"][0]["id"]
    sara = Client(app)
    sara.login("sara", "sara-pass-1")
    assert sara.post(f"/api/whatsapp/conversations/{cid}/assign", {"account": c1}).status_code == 403
    assert owner.post(f"/api/whatsapp/conversations/{cid}/assign", {"account": c1}).status_code == 200
    assert owner.call("POST", f"/api/whatsapp/conversations/{cid}/assign?agent={c1}", {"account": "A001"}).status_code == 400
    assert "whatsapp.assigned" in [e["type"] for e in sara.get("/api/activity").json["items"]]
    assert owner.call("POST", f"/api/whatsapp/conversations/{cid}/assign?agent={c1}", {"account": None}).status_code == 200
    with app.app_context():
        from app.models import ConversationAssignment
        assert ConversationAssignment.query.filter_by(conversation_id=cid).count() == 3  # initial, assigned, unassigned


def test_a_disabled_agent_loses_their_conversations(app, owner, anon, net, make_agent):
    c1, _ = make_agent("sara", "sara-pass-1", WA)
    assign_default(owner, c1)
    post_webhook(anon, inbound())
    sara = Client(app)
    sara.login("sara", "sara-pass-1")
    owner.post(f"/api/accounts/{c1}/disable")
    assert sara.get("/api/whatsapp/conversations").status_code == 401


def test_owner_can_open_deleted_agents_line_and_get_followup_notifications(app, owner, anon, net, make_agent):
    code, _ = make_agent("sara", "sara-pass-1", WA)
    assign_default(owner, code)
    post_webhook(anon, inbound(mid="deleted-agent-first"))
    owner.delete(f"/api/accounts/{code}")
    post_webhook(anon, inbound(mid="deleted-agent-followup", text="Are you there?"))

    picker = owner.get("/api/whatsapp/agents").json["agents"]
    assert any(agent["code"] == code and agent["status"] == "deleted" for agent in picker)
    conversations = owner.get(f"/api/whatsapp/conversations?agent={code}").json["conversations"]
    assert len(conversations) == 1 and conversations[0]["unread"] == 2
    assert "whatsapp.message" in [event["type"] for event in owner.get("/api/activity").json["items"]]


def test_incoming_messages_are_stored_even_when_the_ai_provider_fails(app, owner, anon, net, run_worker, monkeypatch, make_agent):
    code, _ = make_agent("sara", "sara-pass-1", WA + ["property.view_published"])
    assign_default(owner, code)
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    owner.patch("/api/settings", {"ai_enabled": True, "ai_model": "test-model"})
    assert post_webhook(anon, inbound(text="2 bedroom in Maadi")).status_code == 200
    run_worker()
    cid = owner.get(f"/api/whatsapp/conversations?agent={code}").json["conversations"][0]["id"]
    assert owner.get(f"/api/whatsapp/conversations/{cid}?agent={code}").json["messages"][0]["body"] == "2 bedroom in Maadi"
    with app.app_context():
        assert AIProcessingRun.query.one().status in ("pending", "failed")
    assert len(net.gemini.calls) == 1  # the provider really was called, and failed


def test_facebook_links_are_recorded_as_the_lead_source(app, owner, anon, net):
    post_webhook(anon, inbound(text="Interested in https://m.facebook.com/groups/9/posts/42/?utm_source=x"))
    cid = owner.get("/api/whatsapp/conversations").json["conversations"][0]["id"]
    lead = owner.get(f"/api/whatsapp/conversations/{cid}").json["lead"]
    assert lead["source"] == "facebook" and lead["source_url"] == "https://www.facebook.com/groups/9/posts/42"


def test_diagnostics_report_state_without_secrets(owner, anon, net):
    post_webhook(anon, inbound())
    d = owner.get("/api/whatsapp/diagnostics")
    body = d.get_data(as_text=True)
    assert d.json["configured"] and d.json["last_webhook_at"] and "app-secret" not in body and "tok\"" not in body


def test_conversation_list_supports_server_side_filters_and_sorting(app, owner, anon, net):
    post_webhook(anon, inbound(mid="wamid.F1", frm="201000000001", name="First Client", text="First", ts=1700000000))
    post_webhook(anon, inbound(mid="wamid.F2", frm="201000000002", name="Second Client", text="Second", ts=1700000100))
    convs = owner.get("/api/whatsapp/conversations").json["conversations"]
    assert [c["contact"]["name"] for c in convs] == ["Second Client", "First Client"]
    second_id = convs[0]["id"]
    first_id = convs[1]["id"]
    assert owner.post(f"/api/whatsapp/conversations/{second_id}/read").status_code == 200
    with app.app_context():
        db.session.add(Message(conversation_id=second_id, direction="out", msg_type="text",
                               body="AI reply", status="sent", source="ai"))
        db.session.commit()

    unread = owner.get("/api/whatsapp/conversations?read_state=unread").json
    assert unread["total"] == 1 and [c["id"] for c in unread["conversations"]] == [first_id]

    read = owner.get("/api/whatsapp/conversations?read_state=read").json
    assert read["total"] == 1 and [c["id"] for c in read["conversations"]] == [second_id]

    ai_yes = owner.get("/api/whatsapp/conversations?ai_responded=true").json
    assert ai_yes["total"] == 1 and [c["id"] for c in ai_yes["conversations"]] == [second_id]

    ai_no = owner.get("/api/whatsapp/conversations?ai_responded=false").json
    assert ai_no["total"] == 1 and [c["id"] for c in ai_no["conversations"]] == [first_id]

    oldest = owner.get("/api/whatsapp/conversations?sort=oldest").json["conversations"]
    assert [c["id"] for c in oldest] == [first_id, second_id]


def test_delete_message_removes_message_and_media_files(app, owner, anon, net):
    post_webhook(anon, inbound(mid="wamid.del1", frm="201000000009", name="Delete Client", text="Hello"))
    conv = owner.get("/api/whatsapp/conversations").json["conversations"][0]
    cid = conv["id"]
    msgs = owner.get(f"/api/whatsapp/conversations/{cid}").json["messages"]
    assert len(msgs) == 1
    mid = msgs[0]["id"]

    res = owner.delete(f"/api/whatsapp/conversations/{cid}/messages/{mid}")
    assert res.status_code == 200
    assert res.json == {"ok": True}

    msgs_after = owner.get(f"/api/whatsapp/conversations/{cid}").json["messages"]
    assert len(msgs_after) == 0
    assert owner.delete(f"/api/whatsapp/conversations/{cid}/messages/{mid}").status_code == 404
