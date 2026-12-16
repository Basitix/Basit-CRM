"""Each agent can have their own WhatsApp line: own number, own credentials, shared callback routing."""
import hashlib
import hmac
import json

import pytest

from app.extensions import db
from app.models import AppSecret, ClientContact, Conversation, Message, MessageMedia, UserAccount, WhatsAppPhoneNumber
from tests.conftest import Client
from tests.helpers import FakeResp, inbound

WA = ["whatsapp.view_assigned", "whatsapp.send", "property.view_published"]
A = {"phone_number_id": "111111111111", "access_token": "EAAG" + "a" * 60, "app_secret": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", "verify_token": "verify-token-agent-a"}
B = {"phone_number_id": "222222222222", "access_token": "EAAG" + "b" * 60, "app_secret": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb", "verify_token": "verify-token-agent-b"}


@pytest.fixture
def lines(app, owner, dev, net, make_agent):
    """Two agents, each with a fully set-up line of their own. The shared company line stays separate."""
    class L:
        pass

    l = L()
    l.a_code, _ = make_agent("sara", "sara-pass-1", WA)
    l.b_code, _ = make_agent("tariq", "tariq-pass-1", WA)
    net.handler = lambda m, u, **kw: FakeResp(200, {"verified_name": "Line", "display_phone_number": "+20 100 000 0000"}) if "fields=verified_name" in u \
        else FakeResp(200, {"messages": [{"id": f"wamid.OUT{len(net.calls)}"}]})
    for code, creds in ((l.a_code, A), (l.b_code, B)):
        assert dev.call("PUT", f"/api/dev/whatsapp/lines/{code}", creds).status_code == 200
        assert dev.post(f"/api/dev/whatsapp/lines/{code}/test").status_code == 200
    l.ids = {c["agent"]["code"]: dev.get(f"/api/dev/whatsapp/lines/{c['agent']['code']}").json["line_id"] for c in dev.get("/api/dev/whatsapp/lines").json["lines"]}
    l.sara, l.tariq = Client(app), Client(app)
    l.sara.login("sara", "sara-pass-1")
    l.tariq.login("tariq", "tariq-pass-1")
    l.net, l.dev, l.owner, l.app = net, dev, owner, app
    return l


def post_line(l, line_code, creds, payload):
    raw = json.dumps(payload).encode()
    sig = "sha256=" + hmac.new(creds["app_secret"].encode(), raw, hashlib.sha256).hexdigest()
    anon = Client(l.app)
    return anon.http.post(f"/api/whatsapp/webhook/{l.ids[line_code]}", data=raw, headers={"X-Hub-Signature-256": sig, "Content-Type": "application/json"})


def test_developer_sees_every_agent_and_whether_they_have_a_line(app, dev, make_agent):
    make_agent("sara", "sara-pass-1", WA)
    make_agent("tariq", "tariq-pass-1", WA)
    rows = dev.get("/api/dev/whatsapp/lines").json["lines"]
    assert [(r["agent"]["name"], r["has_line"], r["complete"]) for r in rows] == [
        ("Owner", False, False), ("Sara", False, False), ("Tariq", False, False)]
    view = dev.get(f"/api/dev/whatsapp/lines/{rows[1]['agent']['code']}").json
    assert view["callback_path"] == "/api/whatsapp/webhook" and view["complete"] is False
    assert dev.get("/api/dev/whatsapp/lines").json["lines"][1]["has_line"] is False


def test_owner_can_manage_agent_line_wizard(app, owner, make_agent, net):
    code, _ = make_agent("sara", "sara-pass-1", WA)
    assert owner.get(f"/api/dev/whatsapp/lines/{code}").status_code == 200
    r = owner.call("PUT", f"/api/dev/whatsapp/lines/{code}", A)
    assert r.status_code == 200 and r.json["agent"]["code"] == code
    assert owner.post(f"/api/dev/whatsapp/lines/{code}/test").status_code == 200


def test_line_credentials_are_validated_unique_and_stored_encrypted(app, dev, lines):
    bad = dev.call("PUT", f"/api/dev/whatsapp/lines/{lines.a_code}", {"phone_number_id": "+201001234567", "access_token": "short", "verify_token": "bad token!"})
    assert bad.status_code == 400 and set(bad.json["error"]["fields"]) == {"phone_number_id", "access_token", "verify_token"}
    clash = dev.call("PUT", f"/api/dev/whatsapp/lines/{lines.b_code}", {"phone_number_id": A["phone_number_id"]})
    assert clash.status_code == 400 and "already uses" in clash.json["error"]["fields"]["phone_number_id"]
    body = dev.get(f"/api/dev/whatsapp/lines/{lines.a_code}").get_data(as_text=True)
    assert A["access_token"] not in body and A["app_secret"] not in body
    with app.app_context():
        blob = json.dumps([s.ciphertext for s in AppSecret.query.all()])
        assert A["access_token"] not in blob and B["access_token"] not in blob


def test_a_line_cannot_use_the_shared_company_number(dev, lines, monkeypatch):
    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "999888777666")  # the shared company line
    r = dev.call("PUT", f"/api/dev/whatsapp/lines/{lines.a_code}", {"phone_number_id": "999888777666"})
    assert r.status_code == 400 and "shared company line" in r.json["error"]["fields"]["phone_number_id"]


def test_connection_test_uses_that_lines_own_token_and_number(lines):
    calls = [c for c in lines.net.calls if "fields=verified_name" in c["url"]]
    assert [(c["headers"]["Authorization"], "/" + n + "?" in c["url"]) for c, n in zip(calls, (A["phone_number_id"], B["phone_number_id"]))] == \
        [("Bearer " + A["access_token"], True), ("Bearer " + B["access_token"], True)]
    st = lines.dev.get(f"/api/dev/whatsapp/lines/{lines.a_code}").json
    assert st["complete"] is True and st["display_number"] == "+20 100 000 0000"


def test_each_agent_sees_only_whether_their_own_line_is_connected(app, lines, make_agent, monkeypatch):
    for k in ("WHATSAPP_ACCESS_TOKEN", "WHATSAPP_PHONE_NUMBER_ID", "WHATSAPP_VERIFY_TOKEN", "META_APP_SECRET"):
        monkeypatch.delenv(k)  # no shared company line in this scenario
    assert lines.sara.get("/api/whatsapp/status").json == {"setup_complete": True, "own_line": True}
    make_agent("mona", "mona-pass-1", WA)
    mona = Client(app)
    mona.login("mona", "mona-pass-1")
    assert mona.get("/api/whatsapp/status").json["setup_complete"] is False  # no line of her own yet, and no shared line
    assert lines.owner.get("/api/whatsapp/status").json["setup_complete"] is True  # the owner sees WhatsApp once any line is ready


def test_messages_on_an_agents_line_belong_to_that_agent_automatically(lines):
    r = post_line(lines, lines.a_code, A, inbound(pnid=A["phone_number_id"], text="Hi Sara", frm="201000000001", name="Client A"))
    assert r.status_code == 200 and r.json["messages"] == 1
    post_line(lines, lines.b_code, B, inbound(pnid=B["phone_number_id"], text="Hi Tariq", frm="201000000002", mid="wamid.B1", name="Client B"))
    assert [c["contact"]["name"] for c in lines.sara.get("/api/whatsapp/conversations").json["conversations"]] == ["Client A"]
    assert [c["contact"]["name"] for c in lines.tariq.get("/api/whatsapp/conversations").json["conversations"]] == ["Client B"]
    assert lines.owner.get("/api/whatsapp/conversations").json["conversations"] == []
    assert [a["unread"] for a in lines.owner.get("/api/whatsapp/agents").json["agents"]] == [1, 1]
    assert [c["contact"]["name"] for c in lines.owner.get(f"/api/whatsapp/conversations?agent={lines.a_code}").json["conversations"]] == ["Client A"]
    cid = lines.sara.get("/api/whatsapp/conversations").json["conversations"][0]["id"]
    assert lines.tariq.get(f"/api/whatsapp/conversations/{cid}").status_code == 404
    assert lines.sara.get(f"/api/whatsapp/conversations/{cid}").json["conversation"]["assigned"]["name"] == "Sara"
    assert lines.owner.get(f"/api/whatsapp/conversations/{cid}").status_code == 404
    assert lines.owner.get(f"/api/whatsapp/conversations/{cid}?agent={lines.b_code}").status_code == 404
    assert lines.owner.get(f"/api/whatsapp/conversations/{cid}?agent={lines.a_code}").status_code == 200
    assert lines.owner.get("/api/whatsapp/conversations?agent=not-an-agent").status_code == 400
    assert lines.owner.post(f"/api/whatsapp/conversations/{cid}/read").status_code == 404
    assert lines.owner.post(f"/api/whatsapp/conversations/{cid}/read?agent={lines.a_code}").status_code == 200


def test_owner_inbox_defaults_to_and_is_scoped_to_owners_own_line(app, owner):
    with app.app_context():
        account = UserAccount.query.filter_by(role="owner").one()
        line = WhatsAppPhoneNumber(agent_id=account.id, phone_number_id="999999999991", display_number="+20 100 000 0001")
        contact = ClientContact(phone="201000000099", name="Owner line client")
        db.session.add_all([line, contact])
        db.session.flush()
        conversation = Conversation(contact_id=contact.id, number_id=line.id,
                                    assigned_account_id=account.id, unread_count=3)
        db.session.add(conversation)
        db.session.commit()
        conversation_id = conversation.id

    inboxes = owner.get("/api/whatsapp/agents").json
    assert inboxes["owner_inbox"] == {
        "code": "A001", "name": "Owner", "has_line": True, "unread": 3,
    }
    assert owner.get("/api/whatsapp/conversations").json["conversations"] == []
    own = owner.get("/api/whatsapp/conversations?agent=A001").json["conversations"]
    assert [item["id"] for item in own] == [conversation_id]
    assert owner.get(f"/api/whatsapp/conversations/{conversation_id}").status_code == 404
    assert owner.get(f"/api/whatsapp/conversations/{conversation_id}?agent=A001").status_code == 200


def test_each_line_webhook_checks_its_own_secret_and_verify_token(app, lines):
    wrong = post_line(lines, lines.a_code, B, inbound(pnid=A["phone_number_id"]))  # signed with the other agent's secret
    assert wrong.status_code == 403
    anon = Client(app)
    base = f"/api/whatsapp/webhook/{lines.ids[lines.a_code]}"
    assert anon.http.get(f"{base}?hub.mode=subscribe&hub.verify_token={A['verify_token']}&hub.challenge=55").get_data(as_text=True) == "55"
    assert anon.http.get(f"{base}?hub.mode=subscribe&hub.verify_token={B['verify_token']}&hub.challenge=55").status_code == 403
    assert anon.http.get("/api/whatsapp/webhook/99999?hub.mode=subscribe&hub.verify_token=x&hub.challenge=1").status_code == 404


def test_a_line_only_accepts_events_for_its_own_number(app, lines):
    r = post_line(lines, lines.a_code, A, inbound(pnid=B["phone_number_id"], frm="201000000009"))  # B's number sent to A's address
    assert r.status_code == 200 and r.json["messages"] == 0 and r.json["ignored"] == 1
    with app.app_context():
        assert Message.query.count() == 0


def test_shared_webhook_verifies_and_routes_each_agent_by_phone_number_id(app, lines):
    raw = json.dumps(inbound(pnid=A["phone_number_id"])).encode()
    anon = Client(app)
    sig = "sha256=" + hmac.new(A["app_secret"].encode(), raw, hashlib.sha256).hexdigest()
    r = anon.http.post("/api/whatsapp/webhook", data=raw, headers={"X-Hub-Signature-256": sig, "Content-Type": "application/json"})
    assert r.status_code == 200 and r.json["messages"] == 1
    other_sig = "sha256=" + hmac.new(B["app_secret"].encode(), raw, hashlib.sha256).hexdigest()
    rejected = anon.http.post("/api/whatsapp/webhook", data=raw, headers={"X-Hub-Signature-256": other_sig, "Content-Type": "application/json"})
    assert rejected.status_code == 403
    verified = anon.http.get(f"/api/whatsapp/webhook?hub.mode=subscribe&hub.verify_token={A['verify_token']}&hub.challenge=shared")
    assert verified.status_code == 200 and verified.get_data(as_text=True) == "shared"
    payload_b = inbound(pnid=B["phone_number_id"], frm="201000000002", mid="wamid.B-SHARED")
    raw_b = json.dumps(payload_b).encode()
    sig_b = "sha256=" + hmac.new(B["app_secret"].encode(), raw_b, hashlib.sha256).hexdigest()
    routed_b = anon.http.post("/api/whatsapp/webhook", data=raw_b, headers={"X-Hub-Signature-256": sig_b, "Content-Type": "application/json"})
    assert routed_b.status_code == 200 and routed_b.json["messages"] == 1
    with app.app_context():
        assert Conversation.query.count() == 2
    assert [c["contact"]["phone"] for c in lines.sara.get("/api/whatsapp/conversations").json["conversations"]] == ["201000000001"]
    assert [c["contact"]["phone"] for c in lines.tariq.get("/api/whatsapp/conversations").json["conversations"]] == ["201000000002"]


def test_replies_leave_from_the_agents_own_number_with_their_own_token(lines):
    post_line(lines, lines.a_code, A, inbound(pnid=A["phone_number_id"], frm="201000000001"))
    post_line(lines, lines.b_code, B, inbound(pnid=B["phone_number_id"], frm="201000000002", mid="wamid.B1"))
    ca = lines.sara.get("/api/whatsapp/conversations").json["conversations"][0]["id"]
    cb = lines.tariq.get("/api/whatsapp/conversations").json["conversations"][0]["id"]
    assert lines.sara.post(f"/api/whatsapp/conversations/{ca}/messages", {"text": "From Sara"}).status_code == 201
    assert lines.tariq.post(f"/api/whatsapp/conversations/{cb}/messages", {"text": "From Tariq"}).status_code == 201
    sent = lines.net.sent("/messages")
    assert [(c["url"].split("/")[-2], c["headers"]["Authorization"], c["json"]["to"]) for c in sent] == [
        (A["phone_number_id"], "Bearer " + A["access_token"], "201000000001"), (B["phone_number_id"], "Bearer " + B["access_token"], "201000000002")]


def test_attachments_are_downloaded_with_the_credentials_of_their_line(app, lines, run_worker):
    jpeg = b"\xff\xd8\xff\xe0" + b"\x00" * 100
    seen = []

    def handler(method, url, **kw):
        seen.append((url, kw["headers"]["Authorization"]))
        if "lookaside" in url:
            return FakeResp(200, content=jpeg)
        return FakeResp(200, {"url": "https://lookaside.example/m", "mime_type": "image/jpeg", "file_size": len(jpeg), "sha256": hashlib.sha256(jpeg).hexdigest()})
    lines.net.handler = handler
    post_line(lines, lines.b_code, B, inbound(pnid=B["phone_number_id"], mtype="image", extra={"image": {"id": "MED1", "mime_type": "image/jpeg"}}, frm="201000000002"))
    run_worker()
    assert seen and all(auth == "Bearer " + B["access_token"] for _, auth in seen)
    with app.app_context():
        assert MessageMedia.query.one().status == "stored"


def test_a_line_that_is_not_connected_fails_media_with_a_retryable_state(app, dev, lines, run_worker):
    post_line(lines, lines.a_code, A, inbound(pnid=A["phone_number_id"], mtype="image", extra={"image": {"id": "MED2", "mime_type": "image/jpeg"}}))
    assert dev.call("DELETE", f"/api/dev/whatsapp/lines/{lines.a_code}").status_code == 200
    run_worker()
    with app.app_context():
        media = MessageMedia.query.one()
        assert media.status == "failed" and "not configured" in media.error


def test_conversations_on_an_agents_line_stay_with_that_agent(app, lines, make_agent):
    post_line(lines, lines.a_code, A, inbound(pnid=A["phone_number_id"], frm="201000000001"))
    cid = lines.owner.get(f"/api/whatsapp/conversations?agent={lines.a_code}").json["conversations"][0]["id"]
    assert lines.owner.call("POST", f"/api/whatsapp/conversations/{cid}/assign?agent={lines.a_code}", {"account": lines.b_code}).status_code == 409
    assert lines.owner.call("POST", f"/api/whatsapp/conversations/{cid}/assign?agent={lines.a_code}", {"account": None}).status_code == 409
    assert lines.owner.call("POST", f"/api/whatsapp/conversations/{cid}/assign?agent={lines.a_code}", {"account": lines.a_code}).status_code == 200
    assert lines.owner.call("PUT", f"/api/whatsapp/numbers/{A['phone_number_id']}", {"default_agent": lines.b_code}).status_code == 409
    assert lines.owner.call("PUT", f"/api/whatsapp/numbers/{A['phone_number_id']}", {"active": False}).status_code == 409


def test_sending_needs_the_line_to_be_connected(app, dev, lines):
    post_line(lines, lines.a_code, A, inbound(pnid=A["phone_number_id"]))
    cid = lines.sara.get("/api/whatsapp/conversations").json["conversations"][0]["id"]
    dev.call("PUT", f"/api/dev/whatsapp/lines/{lines.a_code}", {"access_token": "EAAG" + "z" * 60})  # new token: must be re-tested, but can still send
    dev.call("DELETE", f"/api/dev/whatsapp/lines/{lines.a_code}")
    assert lines.sara.post(f"/api/whatsapp/conversations/{cid}/messages", {"text": "hello"}).status_code == 503


def test_changing_a_lines_token_or_number_requires_a_new_connection_test(dev, lines):
    assert dev.get(f"/api/dev/whatsapp/lines/{lines.a_code}").json["complete"] is True
    dev.call("PUT", f"/api/dev/whatsapp/lines/{lines.a_code}", {"access_token": "EAAG" + "n" * 60})
    assert dev.get(f"/api/dev/whatsapp/lines/{lines.a_code}").json["complete"] is False
    assert dev.post(f"/api/dev/whatsapp/lines/{lines.a_code}/test").status_code == 200
    assert dev.get(f"/api/dev/whatsapp/lines/{lines.a_code}").json["complete"] is True


def test_line_connection_failures_are_reported_and_do_not_mark_it_connected(dev, lines):
    lines.net.handler = lambda m, u, **kw: FakeResp(401, {"error": {"message": "Invalid OAuth access token", "code": 190}})
    dev.call("PUT", f"/api/dev/whatsapp/lines/{lines.a_code}", {"access_token": "EAAG" + "q" * 60})
    r = dev.post(f"/api/dev/whatsapp/lines/{lines.a_code}/test")
    assert r.status_code == 502 and "rejected the access token" in r.json["error"]["message"]
    assert dev.get(f"/api/dev/whatsapp/lines/{lines.a_code}").json["complete"] is False


def test_only_staff_can_manage_lines(lines, owner, anon):
    for c in (lines.sara, anon):
        for method, url in [("GET", "/api/dev/whatsapp/lines"), ("GET", f"/api/dev/whatsapp/lines/{lines.a_code}"), ("PUT", f"/api/dev/whatsapp/lines/{lines.a_code}"),
                            ("POST", f"/api/dev/whatsapp/lines/{lines.a_code}/test"), ("DELETE", f"/api/dev/whatsapp/lines/{lines.a_code}")]:
            assert c.call(method, url, {}).status_code in (401, 403), (method, url)
    assert owner.get(f"/api/dev/whatsapp/lines/{lines.a_code}").status_code == 200
    assert lines.dev.get("/api/dev/whatsapp/lines/A001").status_code == 200  # owner line setup is supported


def test_the_owner_sees_lines_in_the_numbers_list_without_credentials(lines):
    nums = lines.owner.get("/api/whatsapp/numbers").json["numbers"]
    assert {n["agent"] for n in nums} == {lines.a_code, lines.b_code}
    body = lines.owner.get("/api/whatsapp/numbers").get_data(as_text=True)
    assert A["access_token"] not in body and A["app_secret"] not in body


def test_owner_active_inbox_persists_across_clients(lines):
    initial = lines.owner.get("/api/whatsapp/agents")
    assert initial.status_code == 200
    assert initial.json["selected_inbox"] is None

    r = lines.owner.call("PUT", "/api/whatsapp/active-inbox", {"account": lines.a_code})
    assert r.status_code == 200
    assert r.json["selected_inbox"] == lines.a_code
    assert lines.owner.get("/api/whatsapp/agents").json["selected_inbox"] == lines.a_code

    r2 = lines.owner.call("PUT", "/api/whatsapp/active-inbox", {"account": "shared"})
    assert r2.status_code == 200
    assert r2.json["selected_inbox"] == "shared"
    assert lines.owner.get("/api/whatsapp/agents").json["selected_inbox"] == "shared"

    assert lines.owner.call("PUT", "/api/whatsapp/active-inbox", {"account": "NOPE"}).status_code == 400
    assert lines.sara.call("PUT", "/api/whatsapp/active-inbox", {"account": lines.a_code}).status_code == 403
