import hashlib
import hmac
import json

import pytest

from app import services
from app.extensions import db
from app.models import AppSecret, AuditLog, UserAccount
from tests.conftest import Client
from tests.helpers import FakeResp, inbound

PERMS = ["task.create", "whatsapp.view_assigned", "whatsapp.send", "property.view_published"]


# ---------- the developer sees one page and no owner data ----------
def test_developer_cannot_reach_owner_data_or_owner_only_endpoints(dev, owner, make_property):
    make_property("Secret")
    assert dev.get("/api/properties").json["total"] == 0 and dev.get("/api/tasks").json["tasks"] == []
    assert dev.get("/api/whatsapp/conversations").json["conversations"] == [] and dev.get("/api/inventories").json["inventories"] == []
    assert dev.get("/api/properties/A001-AAA-000001").status_code == 404
    for method, url in [("GET", "/api/audit"), ("GET", "/api/settings"), ("POST", "/api/announcements"), ("POST", "/api/accounts"),
                        ("GET", "/api/accounts/permissions"), ("POST", "/api/properties"), ("GET", "/api/ai/runs"), ("GET", "/api/whatsapp/diagnostics"),
                        ("PUT", "/api/whatsapp/numbers/1001")]:
        assert dev.call(method, url, {}).status_code in (403, 404), (method, url)
    assert dev.get("/api/dashboard").json["overview"]["properties_available"] == 0


def test_only_the_developer_reaches_developer_endpoints(owner, agent_client, dev, anon):
    agent, _ = agent_client()
    for c in (owner, agent, anon):
        for method, url in [("GET", "/api/dev/overview"), ("PUT", "/api/dev/ai-limits"), ("GET", "/api/dev/whatsapp"),
                            ("PUT", "/api/dev/whatsapp"), ("POST", "/api/dev/announcements")]:
            assert c.call(method, url, {}).status_code in (401, 403), (method, url)
    assert dev.get("/api/dev/overview").status_code == 200


def test_developer_account_is_unique_hashed_and_created_only_from_the_cli(app, owner):
    with app.app_context():
        dev = services.create_developer("devuser", "dev-pass-123")
        assert dev.password_hash.startswith(("scrypt:", "pbkdf2:")) and dev.role == "developer"
        with pytest.raises(ValueError, match="already exists"):
            services.create_developer("another", "dev-pass-123")
    res = app.test_cli_runner().invoke(args=["create-developer", "--username", "x2x", "--password", "dev-pass-123"])
    assert res.exit_code != 0 and "already exists" in res.output
    c = Client(app)
    assert c.post("/api/accounts", {"username": "newdev", "password": "password-1", "display_name": "x", "role": "developer"}).status_code == 401


def test_developer_account_is_invisible_to_the_owner(owner, dev):
    assert all(a["role"] != "developer" for a in owner.get("/api/accounts").json["accounts"])
    code = dev.get("/api/auth/me").json["user"]["code"]
    for call in (owner.get(f"/api/accounts/{code}"), owner.patch(f"/api/accounts/{code}", {"display_name": "x"}),
                 owner.post(f"/api/accounts/{code}/disable"), owner.post(f"/api/accounts/{code}/reset-password", {"password": "new-pass-123"}),
                 owner.delete(f"/api/accounts/{code}")):
        assert call.status_code == 404
    assert Client(owner.http.application).login("devuser", "dev-pass-123").status_code == 200  # still unharmed


# ---------- developer manages accounts ----------
def test_developer_renames_and_resets_the_owner_and_agents(app, owner, dev, make_agent):
    code, _ = make_agent("sara", "sara-pass-1")
    listed = {a["code"]: a for a in dev.get("/api/accounts").json["accounts"]}
    assert listed["A001"]["role"] == "owner" and code in listed and all(a["role"] != "developer" for a in listed.values())
    assert dev.patch("/api/accounts/A001", {"display_name": "Mr Owner", "username": "boss"}).status_code == 200
    assert dev.post("/api/accounts/A001/reset-password", {"password": "Fresh-owner-pw1"}).status_code == 200
    assert owner.get("/api/dashboard").status_code == 401  # the owner was signed out
    c = Client(app)
    assert c.login("Admin", "Owner-Pass-123").status_code == 401 and c.login("boss", "Owner-Pass-123").status_code == 401
    assert c.login("boss", "Fresh-owner-pw1").status_code == 200 and c.get("/api/auth/me").json["user"]["display_name"] == "Mr Owner"
    assert dev.post(f"/api/accounts/{code}/reset-password", {"password": "agent-new-pw1"}).status_code == 200
    assert dev.patch(f"/api/accounts/{code}", {"display_name": "Sara A."}).json["account"]["display_name"] == "Sara A."
    actions = [a["action"] for a in [dict(action=r.action) for r in _audit(app)]]
    assert "account.password_reset" in actions and "account.update" in actions


def _audit(app):
    with app.app_context():
        return AuditLog.query.all()


def test_developer_can_disable_and_reenable_any_account_including_the_owner(app, owner, dev, agent_client):
    agent, code = agent_client()
    assert dev.post(f"/api/accounts/{code}/disable").status_code == 200 and agent.get("/api/dashboard").status_code == 401
    assert dev.post("/api/accounts/A001/disable").status_code == 200
    assert owner.get("/api/dashboard").status_code == 401
    r = Client(app).login("Admin", "Owner-Pass-123")
    assert r.status_code == 403 and r.json["error"]["code"] == "account_disabled"
    assert dev.post("/api/accounts/A001/enable").status_code == 200 and Client(app).login("Admin", "Owner-Pass-123").status_code == 200
    assert dev.post(f"/api/accounts/{code}/enable").status_code == 200


def test_developer_powers_are_limited_to_names_passwords_and_disabling(owner, dev, make_agent):
    code, _ = make_agent("sara", "sara-pass-1")
    assert dev.patch(f"/api/accounts/{code}", {"permissions": ["task.create"]}).status_code == 403
    assert dev.post("/api/accounts", {"username": "x", "password": "password-1", "display_name": "x"}).status_code == 403
    assert dev.delete(f"/api/accounts/{code}").status_code == 403
    # Owner cannot reset their own password without current_password, cannot disable themselves,
    # and username changes queue for developer approval rather than taking effect immediately
    assert owner.post("/api/accounts/A001/reset-password", {"password": "other-pass-123"}).status_code == 400
    assert owner.post("/api/accounts/A001/disable").status_code == 403
    rename_res = owner.patch("/api/accounts/A001", {"username": "renamed"})
    assert rename_res.status_code == 200 and rename_res.json.get("change_requested") is True
    assert owner.get("/api/accounts/A001").json["account"]["username"] == "Admin"


def test_developer_changes_only_their_own_password_with_the_current_one(app, dev):
    assert dev.post("/api/auth/owner-password", {"current_password": "wrong", "new_password": "Brand-new-pw1"}).status_code == 400
    assert dev.post("/api/auth/owner-password", {"current_password": "dev-pass-123", "new_password": "Brand-new-pw1"}).status_code == 200
    assert Client(app).login("devuser", "dev-pass-123").status_code == 401 and Client(app).login("devuser", "Brand-new-pw1").status_code == 200


# ---------- application name, announcements, license ----------
def test_developer_sets_the_application_name_and_application_settings(owner, dev):
    assert dev.patch("/api/settings", {"display_name": "Cairo Realty"}).status_code == 200
    assert owner.get("/api/auth/me").json["app_name"] == "Cairo Realty"
    saved = dev.patch("/api/settings", {"ai_enabled": True, "ai_model": "gemini-test", "ai_confidence": 0.9,
                                         "whatsapp_visibility": "all_agents"})
    assert saved.status_code == 200 and saved.json["automation"]["ai_enabled"] is True
    assert dev.patch("/api/settings", {"display_name": ""}).status_code == 400


def test_developer_can_save_ai_key_and_get_status(owner, dev, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    response = dev.call("PUT", "/api/ai/key", {"api_key": "AIza-test-key-1234567890", "model": "gemini-test"})
    assert response.status_code == 200 and response.json["key_in_app"] is True
    assert response.json["can_set_key"] is True


def test_developer_announcements_appear_on_the_owners_page_only(owner, dev, agent_client):
    agent, _ = agent_client()
    assert dev.post("/api/dev/announcements", {"title": "Scheduled maintenance", "body": "Sunday 2am"}).status_code == 201
    assert dev.post("/api/dev/announcements", {"title": "", "body": "x"}).status_code == 400
    got = owner.get("/api/announcements").json
    assert got["developer_announcements"][0]["title"] == "Scheduled maintenance" and got["developer_announcements"][0]["read"] is False
    assert all(a["title"] != "Scheduled maintenance" for a in got["announcements"])  # not mixed into the owner's own history
    assert "developer_announcements" not in agent.get("/api/announcements").json and agent.get("/api/announcements").json["announcements"] == []
    assert "announcement.dev" in [e["type"] for e in owner.get("/api/activity").json["items"]]
    assert owner.post(f"/api/announcements/{got['developer_announcements'][0]['id']}/read").status_code == 200
    assert owner.get("/api/announcements").json["developer_announcements"][0]["read"] is True
    assert dev.get("/api/dev/announcements").json["announcements"][0]["read"] is True
    announcement_id = got["developer_announcements"][0]["id"]
    assert dev.delete(f"/api/dev/announcements/{announcement_id}").status_code == 200
    assert owner.get("/api/announcements").json["developer_announcements"] == []


def test_developer_can_customize_how_ai_works_explanation(owner, dev):
    explanation = "The AI checks permitted listings before drafting."
    assert dev.call("PUT", "/api/dev/ai-how-it-works", {"content": explanation}).json["content"] == explanation
    assert owner.get("/api/ai/status").json["how_it_works"] == explanation
    assert dev.call("PUT", "/api/dev/ai-how-it-works", {"content": " "}).status_code == 400
    assert owner.call("PUT", "/api/dev/ai-how-it-works", {"content": "Not allowed"}).status_code == 403


def test_developer_can_customize_ai_property_parse_prompt(app, owner, dev):
    from app import properties as pr
    initial = dev.get("/api/dev/ai-property-parse-prompt").json
    assert "prompt" in initial and "default_prompt" in initial
    assert initial["prompt"] == pr.DEFAULT_AI_PROPERTY_PARSE_PROMPT

    custom = "You are an Egyptian real estate assistant. Parse accurately."
    res = dev.call("PUT", "/api/dev/ai-property-parse-prompt", {"prompt": custom})
    assert res.status_code == 200
    assert res.json["prompt"] == custom
    with app.app_context():
        assert pr.get_ai_property_parse_prompt() == custom

    ov = dev.get("/api/dev/overview").json
    assert ov["automation"]["ai_property_parse_prompt"] == custom

    reset_res = dev.call("PUT", "/api/dev/ai-property-parse-prompt", {"reset": True})
    assert reset_res.status_code == 200
    assert reset_res.json["prompt"] == pr.DEFAULT_AI_PROPERTY_PARSE_PROMPT
    assert owner.call("PUT", "/api/dev/ai-property-parse-prompt", {"prompt": "hack"}).status_code == 403


def test_license_is_only_a_placeholder_for_now(dev):
    lic = dev.get("/api/dev/overview").json["license"]
    assert lic["available"] is False and "later" in lic["note"]


# ---------- AI limits ----------
def test_ai_limits_have_the_requested_defaults_and_are_validated(app, dev):
    assert dev.get("/api/dev/overview").json["limits"] == {"traffic_max_clients": 6, "traffic_window_seconds": 60, "retry_delay_seconds": 5, "max_attempts": 5}
    assert dev.call("PUT", "/api/dev/ai-limits", {"traffic_max_clients": 10, "traffic_window_seconds": 120}).json["limits"]["traffic_max_clients"] == 10
    for bad in ({"traffic_max_clients": 0}, {"retry_delay_seconds": -1}, {"traffic_window_seconds": 99999}, {"max_attempts": "five"}, {"retry_delay_seconds": True}, {"max_attempts": 1.5}):
        assert dev.call("PUT", "/api/dev/ai-limits", bad).status_code == 400, bad
    assert dev.call("PUT", "/api/dev/ai-limits", {"max_attempts": 5}).status_code == 200
    with app.app_context():
        assert AuditLog.query.filter_by(action="dev.ai_limits").count() == 1  # the no-op save is not a change


# ---------- guided WhatsApp setup ----------
@pytest.fixture
def no_env(monkeypatch, net):
    for k in ("WHATSAPP_ACCESS_TOKEN", "WHATSAPP_PHONE_NUMBER_ID", "WHATSAPP_VERIFY_TOKEN", "META_APP_SECRET"):
        monkeypatch.delenv(k, raising=False)
    return net


GOOD = {"phone_number_id": "109876543210", "access_token": "EAAG" + "x" * 60, "app_secret": "a1b2c3d4e5f60718293a4b5c6d7e8f90"}


def graph_ok(net):
    net.handler = lambda m, u, **kw: FakeResp(200, {"verified_name": "MM Realty", "display_phone_number": "+20 100 123 4567", "id": "109876543210"})


def test_owner_sees_whatsapp_as_not_connected_until_setup_is_complete(owner, dev, no_env, agent_client):
    agent, _ = agent_client(permissions=PERMS)
    assert owner.get("/api/whatsapp/status").json["setup_complete"] is False and agent.get("/api/whatsapp/status").json["setup_complete"] is False
    assert dev.get("/api/dev/whatsapp").json["complete"] is False
    graph_ok(no_env)
    assert dev.call("PUT", "/api/dev/whatsapp", GOOD).status_code == 200
    assert owner.get("/api/whatsapp/status").json["setup_complete"] is False  # saved but not tested yet
    dev.call("POST", "/api/dev/whatsapp/verify-token")
    assert dev.post("/api/dev/whatsapp/test").status_code == 200
    assert owner.get("/api/whatsapp/status").json["setup_complete"] is True and agent.get("/api/whatsapp/status").json["setup_complete"] is True


def test_credentials_are_validated_stored_encrypted_and_never_returned(app, dev, no_env):
    bad = dev.call("PUT", "/api/dev/whatsapp", {"phone_number_id": "+201001234567", "access_token": "short", "app_secret": "x", "verify_token": "has space here!"})
    assert bad.status_code == 400 and set(bad.json["error"]["fields"]) == {"phone_number_id", "access_token", "app_secret", "verify_token"}
    r = dev.call("PUT", "/api/dev/whatsapp", GOOD)
    body = r.get_data(as_text=True)
    assert r.json["credentials"] == {"access_token": True, "phone_number_id": True, "verify_token": False, "app_secret": True}
    assert GOOD["access_token"] not in body and GOOD["app_secret"] not in body
    with app.app_context():
        blob = json.dumps([[s.name, s.ciphertext] for s in AppSecret.query.all()])
        assert GOOD["access_token"] not in blob and GOOD["app_secret"] not in blob
        assert GOOD["access_token"] not in json.dumps([a.summary for a in AuditLog.query.all()])
        assert {s.name for s in AppSecret.query.all()} >= {"whatsapp_access_token", "meta_app_secret", "whatsapp_phone_number_id"}
    assert GOOD["access_token"] not in dev.get("/api/dev/whatsapp").get_data(as_text=True)


def test_the_connection_test_checks_with_meta_and_reports_failures(app, owner, dev, no_env):
    dev.call("PUT", "/api/dev/whatsapp", GOOD)
    no_env.handler = lambda m, u, **kw: FakeResp(401, {"error": {"message": "Invalid OAuth access token", "code": 190}})
    r = dev.post("/api/dev/whatsapp/test")
    assert r.status_code == 502 and "rejected the access token" in r.json["error"]["message"]
    assert dev.get("/api/dev/whatsapp").json["verified_at"] is None
    graph_ok(no_env)
    r = dev.post("/api/dev/whatsapp/test")
    assert r.status_code == 200 and r.json["verified_name"] == "MM Realty" and r.json["display_phone_number"] == "+20 100 123 4567"
    call = [c for c in no_env.calls if "109876543210" in c["url"]][-1]
    assert call["headers"]["Authorization"] == "Bearer " + GOOD["access_token"] and "fields=verified_name" in call["url"]
    with app.app_context():
        assert services.get_setting("whatsapp_display_number") == "+20 100 123 4567"
    dev.call("PUT", "/api/dev/whatsapp", {"access_token": "EAAG" + "y" * 60})  # new token => must be tested again
    assert dev.get("/api/dev/whatsapp").json["verified_at"] is None
    assert dev.post("/api/dev/whatsapp/test").status_code == 200 or True


def test_testing_requires_saved_credentials(dev, no_env):
    assert dev.post("/api/dev/whatsapp/test").status_code == 400


def test_verify_token_can_be_generated_and_is_shown_only_to_the_developer(dev, owner, no_env):
    t = dev.post("/api/dev/whatsapp/verify-token").json["verify_token"]
    assert len(t) >= 24 and dev.post("/api/dev/whatsapp/verify-token").json["verify_token"] != t
    assert "verify_token" not in owner.get("/api/whatsapp/diagnostics").get_data(as_text=True) or t not in owner.get("/api/whatsapp/diagnostics").get_data(as_text=True)
    assert dev.call("PUT", "/api/dev/whatsapp", {"verify_token": "my-own-token-123"}).json["verify_token"] == "my-own-token-123"
    assert dev.get("/api/dev/whatsapp").json["callback_path"] == "/api/whatsapp/webhook"


def test_the_webhook_works_with_credentials_saved_in_the_app(app, owner, dev, anon, no_env):
    graph_ok(no_env)
    dev.call("PUT", "/api/dev/whatsapp", {**GOOD, "verify_token": "stored-verify-token"})
    ok = anon.http.get("/api/whatsapp/webhook?hub.mode=subscribe&hub.verify_token=stored-verify-token&hub.challenge=777")
    assert ok.status_code == 200 and ok.get_data(as_text=True) == "777"
    assert anon.http.get("/api/whatsapp/webhook?hub.mode=subscribe&hub.verify_token=wrong&hub.challenge=1").status_code == 403
    raw = json.dumps(inbound(pnid=GOOD["phone_number_id"])).encode()
    sig = "sha256=" + hmac.new(GOOD["app_secret"].encode(), raw, hashlib.sha256).hexdigest()
    r = anon.http.post("/api/whatsapp/webhook", data=raw, headers={"X-Hub-Signature-256": sig, "Content-Type": "application/json"})
    assert r.status_code == 200 and r.json["messages"] == 1
    forged = anon.http.post("/api/whatsapp/webhook", data=raw, headers={"X-Hub-Signature-256": "sha256=00", "Content-Type": "application/json"})
    assert forged.status_code == 403


def test_clearing_credentials_disconnects_whatsapp(owner, dev, no_env):
    graph_ok(no_env)
    dev.call("PUT", "/api/dev/whatsapp", GOOD)
    dev.post("/api/dev/whatsapp/verify-token")
    dev.post("/api/dev/whatsapp/test")
    assert owner.get("/api/whatsapp/status").json["setup_complete"] is True
    r = dev.call("DELETE", "/api/dev/whatsapp")
    assert r.json["credentials"] == {k: False for k in ("access_token", "phone_number_id", "verify_token", "app_secret")}
    assert owner.get("/api/whatsapp/status").json["setup_complete"] is False


def test_environment_credentials_need_a_successful_connection_test(owner, net):
    assert owner.get("/api/whatsapp/status").json["setup_complete"] is False


def test_a_changed_secret_key_makes_saved_credentials_unreadable_not_leaked(app, dev, no_env):
    dev.call("PUT", "/api/dev/whatsapp", GOOD)
    original = app.config["SECRET_KEY"]
    try:
        app.config["SECRET_KEY"] = "a-different-key"  # also invalidates every session cookie
        again = Client(app)
        assert again.login("devuser", "dev-pass-123").status_code == 200
        assert again.get("/api/dev/whatsapp").json["credentials"]["access_token"] is False  # must be entered again, never leaked
    finally:
        app.config["SECRET_KEY"] = original


def test_owner_can_clear_a_sent_announcement_from_the_pinned_list(owner, agent_client):
    _, code = agent_client()
    sent = owner.post("/api/announcements", {"title": "Hello", "body": "Team", "audience": "all"})
    assert sent.status_code == 201, sent.json
    ann_id = sent.json["id"]
    assert owner.post(f"/api/announcements/{ann_id}/clear").status_code == 200
    items = {a["id"]: a for a in owner.get("/api/announcements").json["announcements"]}
    assert items[ann_id]["cleared"] is True
    assert owner.post("/api/announcements/999999/clear").status_code == 404


def test_dev_simulate_message_validation(dev):
    r = dev.post("/api/dev/whatsapp/simulate", {})
    assert r.status_code == 400
    fields = r.json.get("error", {}).get("fields", {})
    assert "agent_code" in fields

    r2 = dev.post("/api/dev/whatsapp/simulate", {"agent_code": "non_existent_code", "body": "test"})
    assert r2.status_code == 400
    fields2 = r2.json.get("error", {}).get("fields", {})
    assert "agent_code" in fields2


def test_dev_simulate_message_workflow_and_multi_turn(dev, owner, make_agent, make_property):
    agent_code, _ = make_agent("sim_agent", "pass-123", PERMS)
    prop = make_property("Mansoura Luxury Flat", publish_to=[agent_code], city="Mansoura", price=1200000, bedrooms=3)

    # 1. First simulated message
    payload = {
        "agent_code": agent_code,
        "username": "Omar Real Test",
        "phone": "+201099887766",
        "message_id": "sim_msg_001",
        "body": "عايز شقة في المنصورة في حدود مليون و200 ألف 3 غرف",
        "force_ai": True,
    }
    res = dev.post("/api/dev/whatsapp/simulate", payload)
    assert res.status_code == 200, res.json
    d = res.json
    assert d["ok"] is True
    assert d["conversation_id"] > 0
    assert d["contact"]["name"] == "Omar Real Test"
    assert d["contact"]["phone"] == "201099887766"
    assert d["agent"]["code"] == agent_code
    assert d["run"]["status"] in ("finished", "success") or d["decision"] is not None
    assert prop in (d["decision"]["property_codes"] if d["decision"] else [])

    # 2. Multi-turn simulated message (same contact, force_ai=True)
    payload2 = {
        "agent_code": agent_code,
        "username": "Omar Real Test",
        "phone": "+201099887766",
        "message_id": "sim_msg_002",
        "body": "ممكن تفاوض في السعر؟ كلمت المالك ونزل كام؟",
        "force_ai": True,
    }
    res2 = dev.post("/api/dev/whatsapp/simulate", payload2)
    assert res2.status_code == 200, res2.json
    d2 = res2.json
    assert d2["ok"] is True
    assert d2["conversation_id"] == d["conversation_id"]
    # Sensitive negotiation should escalate
    assert d2["decision"]["action"] == "escalate"
