"""When 'Test connection' passes but no messages arrive, the developer must be told WHY."""
import hashlib
import hmac
import json

import pytest

from app import messaging
from app.extensions import db
from app.models import AuditLog, Message
from tests.conftest import Client
from tests.helpers import FakeResp, inbound

GOOD = {"phone_number_id": "109876543210", "access_token": "EAAG" + "x" * 60, "app_secret": "a1b2c3d4e5f60718293a4b5c6d7e8f90", "verify_token": "stored-verify-token",
        "app_id": "123456789012", "waba_id": "998877665544"}


@pytest.fixture
def setup(app, owner, dev, net, monkeypatch):
    for k in ("WHATSAPP_ACCESS_TOKEN", "WHATSAPP_PHONE_NUMBER_ID", "WHATSAPP_VERIFY_TOKEN", "META_APP_SECRET"):
        monkeypatch.delenv(k, raising=False)
    assert dev.call("PUT", "/api/dev/whatsapp", GOOD).status_code == 200
    net.handler = lambda m, u, **kw: FakeResp(200, {"verified_name": "MM", "display_phone_number": "+20 1"})
    assert dev.post("/api/dev/whatsapp/test").status_code == 200
    return net


def post(app, payload, secret=GOOD["app_secret"], path="/api/whatsapp/webhook", signed=True):
    raw = json.dumps(payload).encode()
    h = {"Content-Type": "application/json"}
    if signed:
        h["X-Hub-Signature-256"] = "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    return Client(app).http.post(path, data=raw, headers=h)


def issues(dev):
    return dev.get("/api/dev/whatsapp").json["issues"]


# ---------- rejected and ignored requests are explained ----------
def test_a_wrong_app_secret_is_rejected_without_writing_an_issue(app, dev, setup):
    assert post(app, inbound(pnid=GOOD["phone_number_id"]), secret="not-the-right-secret-at-all-1234").status_code == 403
    assert issues(dev) == []
    with app.app_context():
        assert Message.query.count() == 0


def test_wrong_verify_tokens_and_plain_probes_do_not_write_issues(app, dev, setup):
    c = Client(app)
    c.http.get("/api/whatsapp/webhook")  # a browser or scanner poking the address
    c.http.get("/api/whatsapp/webhook?hub.mode=unsubscribe&hub.verify_token=x&hub.challenge=1")
    assert issues(dev) == []
    assert c.http.get("/api/whatsapp/webhook?hub.mode=subscribe&hub.verify_token=wrong&hub.challenge=1").status_code == 403
    assert issues(dev) == []


def test_events_for_a_different_phone_number_id_are_explained_not_silently_dropped(app, dev, setup):
    r = post(app, inbound(pnid="555000111222"))
    assert r.status_code == 200 and r.json["ignored"] == 1 and r.json["messages"] == 0
    i = issues(dev)[0]
    assert i["reason"] == "unknown_number" and "555000111222" in i["detail"] and GOOD["phone_number_id"] in i["detail"]


def test_a_missing_app_secret_is_rejected_without_writing_an_issue(app, dev, setup):
    dev.call("DELETE", "/api/dev/whatsapp")
    assert post(app, inbound(), signed=False).status_code == 503
    assert issues(dev) == []


def test_identical_problems_in_a_burst_are_counted_not_flooded(app, dev, setup):
    for _ in range(4):
        post(app, inbound(pnid="555000111222"))
    assert len(issues(dev)) == 1 and issues(dev)[0]["count"] == 1  # the burst wrote once
    with app.app_context():
        items = [dict(i, at="2000-01-01T00:00:00+00:00") for i in __import__("app.services", fromlist=["x"]).get_setting(messaging.ISSUES_KEY)]
        __import__("app.services", fromlist=["x"]).set_setting(messaging.ISSUES_KEY, items)
        db.session.commit()
    post(app, inbound(pnid="555000111222"))
    assert issues(dev)[0]["count"] == 2


def test_the_log_is_capped_and_holds_no_payloads_or_secrets(app, dev, setup):
    for n in range(14):
        post(app, inbound(pnid=f"7000000{n:04d}"))
    i = issues(dev)
    assert len(i) == 10 and all(len(x["detail"]) <= 300 for x in i)
    blob = json.dumps(i)
    assert GOOD["app_secret"] not in blob and GOOD["access_token"] not in blob and "Hello" not in blob


def test_the_owner_sees_the_same_problems_in_diagnostics_without_secrets(app, owner, dev, setup):
    post(app, inbound(pnid="555000111222"))
    d = owner.get("/api/whatsapp/diagnostics")
    assert d.json["issues"][0]["reason"] == "unknown_number" and GOOD["app_secret"] not in d.get_data(as_text=True)


def test_a_good_event_still_works_and_clears_nothing_it_should_not(app, dev, setup):
    assert post(app, inbound(pnid=GOOD["phone_number_id"])).json["messages"] == 1
    assert dev.get("/api/dev/whatsapp").json["last_webhook_at"] and issues(dev) == []


# ---------- ask Meta what it has on file ----------
def subs(net, data=None, status=200):
    net.handler = lambda m, u, **kw: FakeResp(status, {"data": data if data is not None else []} if status == 200 else {"error": {"message": "bad", "code": 190}})


def test_checking_meta_needs_the_app_id_and_secret_first(dev, setup):
    dev.call("PUT", "/api/dev/whatsapp", {"app_id": ""})
    assert dev.post("/api/dev/whatsapp/check-webhook").status_code == 400
    assert dev.call("PUT", "/api/dev/whatsapp", {"app_id": "abc"}).status_code == 400 and dev.call("PUT", "/api/dev/whatsapp", {"waba_id": "1 2"}).status_code == 400


def test_the_check_uses_the_app_token_and_says_what_is_wrong(app, dev, setup):
    expected = "/api/whatsapp/webhook"
    subs(setup, [])
    r = dev.post("/api/dev/whatsapp/check-webhook").json
    call = [c for c in setup.calls if "/subscriptions" in c["url"]][-1]
    assert call["params"] == {"access_token": f"{GOOD['app_id']}|{GOOD['app_secret']}"} and GOOD["app_secret"] not in call["url"]
    assert r["ok"] is False and "no WhatsApp webhook registered" in r["verdict"][0]
    subs(setup, [{"object": "whatsapp_business_account", "callback_url": "https://old.trycloudflare.com/somewhere/else", "active": True, "fields": [{"name": "messages"}]}])
    r = dev.post("/api/dev/whatsapp/check-webhook").json
    assert r["ok"] is False and "listens at an address ending in " + expected in r["verdict"][0] and r["registered"][0]["callback_url"].startswith("https://old")
    subs(setup, [{"object": "whatsapp_business_account", "callback_url": "https://x.example" + expected, "active": True, "fields": [{"name": "message_template_status_update"}]}])
    assert "'messages' webhook field is not subscribed" in dev.post("/api/dev/whatsapp/check-webhook").json["verdict"][0]
    subs(setup, [{"object": "whatsapp_business_account", "callback_url": "https://x.example" + expected, "active": False, "fields": [{"name": "messages"}]}])
    assert "inactive" in dev.post("/api/dev/whatsapp/check-webhook").json["verdict"][0]
    subs(setup, [{"object": "whatsapp_business_account", "callback_url": "https://x.example" + expected + "/", "active": True, "fields": [{"name": "messages"}]}])
    r = dev.post("/api/dev/whatsapp/check-webhook").json
    assert r["ok"] is True and "look right" in r["verdict"][0]


def test_meta_rejecting_the_app_credentials_is_reported(dev, setup):
    subs(setup, status=400)
    r = dev.post("/api/dev/whatsapp/check-webhook")
    assert r.status_code == 502 and "App ID or App secret" in r.json["error"]["message"]


def test_subscription_status_and_subscribing_the_app_to_the_account(dev, setup):
    calls = []

    def handler(method, url, **kw):
        calls.append((method, url))
        if method == "POST":
            return FakeResp(200, {"success": True})
        listed = bool([c for c in calls if c[0] == "POST"])
        return FakeResp(200, {"data": [{"whatsapp_business_api_data": {"id": GOOD["app_id"], "name": "MM App"}}] if listed else []})
    setup.handler = handler
    before = dev.get("/api/dev/whatsapp/subscription").json
    assert before["subscribed"] is False and "not subscribed" in before["verdict"]
    after = dev.post("/api/dev/whatsapp/subscription").json
    assert after["subscribed"] is True and after["apps"] == [{"id": GOOD["app_id"], "name": "MM App"}]
    assert ("POST", f"https://graph.facebook.com/v26.0/{GOOD['waba_id']}/subscribed_apps") in calls
    assert dev.call("PUT", "/api/dev/whatsapp", {"waba_id": ""}).status_code == 200
    assert dev.get("/api/dev/whatsapp/subscription").status_code == 400


def test_subscription_failures_name_the_missing_permission(dev, setup):
    setup.handler = lambda m, u, **kw: FakeResp(400, {"error": {"message": "(#100) nope", "code": 100}})
    r = dev.post("/api/dev/whatsapp/subscription")
    assert r.status_code == 502 and "whatsapp_business_management" in r.json["error"]["message"]


def test_diagnostics_are_developer_only_and_audited(app, owner, dev, setup, agent_client):
    agent, _ = agent_client()
    for c in (owner, agent, Client(app)):
        for method, url in [("POST", "/api/dev/whatsapp/check-webhook"), ("GET", "/api/dev/whatsapp/subscription"), ("POST", "/api/dev/whatsapp/subscription")]:
            assert c.call(method, url, {}).status_code in (401, 403)
    setup.handler = lambda m, u, **kw: FakeResp(200, {"data": []})
    dev.post("/api/dev/whatsapp/subscription")
    with app.app_context():
        assert AuditLog.query.filter_by(action="dev.whatsapp_subscribe").count() == 1


# ---------- the same for an agent's own line ----------
def test_agent_lines_have_their_own_checks_and_their_own_problem_log(app, dev, setup, make_agent):
    code, _ = make_agent("sara", "sara-pass-1")
    line = {"phone_number_id": "111111111111", "access_token": "EAAG" + "a" * 60, "app_secret": "a" * 32, "verify_token": "verify-token-sara", "app_id": "444455556666", "waba_id": "777788889999"}
    assert dev.call("PUT", f"/api/dev/whatsapp/lines/{code}", line).status_code == 200
    view = dev.get(f"/api/dev/whatsapp/lines/{code}").json
    path = view["callback_path"]
    subs(setup, [{"object": "whatsapp_business_account", "callback_url": "https://h.example" + path, "active": True, "fields": [{"name": "messages"}]}])
    r = dev.post(f"/api/dev/whatsapp/lines/{code}/check-webhook").json
    assert r["ok"] is True and r["expected_path"] == path, r
    call = [c for c in setup.calls if "/subscriptions" in c["url"]][-1]
    assert call["params"]["access_token"] == "444455556666|" + "a" * 32  # the line's own app, not the company's
    line_path = f"/api/whatsapp/webhook/{view['line_id']}"
    post(app, inbound(pnid="999999999999"), secret="a" * 32, path=line_path)
    assert dev.get(f"/api/dev/whatsapp/lines/{code}").json["issues"][0]["where"] == f"line {view['line_id']}"
    assert issues(dev) == []  # the company line's log is separate
    setup.handler = lambda m, u, **kw: FakeResp(200, {"data": [{"id": "444455556666", "name": "Sara app"}]})
    assert dev.post(f"/api/dev/whatsapp/lines/{code}/subscription").json["subscribed"] is True
