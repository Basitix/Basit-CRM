import json
import threading
from datetime import timedelta

import pytest

from app import ai as ai_mod, services
from app.errors import ApiError
from app.extensions import db
from app.models import AIProcessingRun, AIResponseDecision, Message, utcnow
from tests.conftest import Client
from tests.helpers import FakeResp, gemini_ok, inbound, post_webhook

PERMS = ["property.view_published", "whatsapp.view_assigned", "whatsapp.send", "ai.review_suggestions"]
ASK = "I want a 3 bedroom apartment in Cairo under 4,000,000 EGP"


def parsed(**over):
    base = {"classification": "property_request", "manageable": True, "manageable_reason": "", "language": "en", "confidence": 0.95,
            "explanation": "Customer wants a 3-bedroom apartment in Cairo within budget.", "needs_human": False, "escalation_reason": None,
            "fields": {"transaction": "buy", "address": "Cairo", "property_type": "apartment", "price_min": None, "price_max": 4000000,
                       "size_min": None, "size_max": None, "bedrooms_min": 3, "bathrooms_min": None, "name": None, "property_id": None,
                       "features": [], "other": {"floor": "high"}}}
    fields = {**base["fields"], **over.pop("fields", {})}
    return {**base, **over, "fields": fields}


@pytest.fixture
def ai(app, owner, anon, net, make_agent, make_property, monkeypatch):
    class Env:
        pass

    e = Env()
    monkeypatch.setenv("GEMINI_API_KEY", "gem-key")
    e.agent_code, _ = make_agent("sara", "sara-pass-1", PERMS)
    e.other_code, _ = make_agent("tariq", "tariq-pass-1", PERMS)
    both = [e.agent_code, e.other_code]
    e.cairo = [make_property(f"Cairo Flat {i}", publish_to=both, city="Cairo", price=p, bedrooms=3, area=140,
                             ai_instructions="Mention the parking space." if i == 1 else "")
               for i, p in ((1, 3000000), (2, 3200000), (3, 3500000), (4, 3800000))]
    e.pricey = make_property("Cairo Penthouse", publish_to=both, city="Cairo", price=9000000, bedrooms=4)
    e.giza = make_property("Giza Villa", publish_to=[e.agent_code], city="Giza", property_type="villa", price=9000000, bedrooms=5)
    e.hidden = make_property("Secret Flat", publish_to=[e.other_code], city="Cairo", price=2000000, bedrooms=3)
    e.draft = make_property("Unpublished Flat", city="Cairo", price=1000000, bedrooms=3)
    e.no_ai = make_property("No AI Flat", publish_to=[e.agent_code], city="Cairo", price=1500000, bedrooms=3, ai_enabled=False)
    e.rent_usd = make_property("Alexandria Rental", publish_to=[e.agent_code], city="Alexandria", price=3500,
                               currency="USD", transaction="rent", bedrooms=2)
    owner.call("PUT", "/api/whatsapp/numbers/1001", {"default_agent": e.agent_code})
    owner.patch("/api/settings", {"ai_enabled": True, "ai_model": "test-model"})
    e.owner, e.anon, e.net, e.app = owner, anon, net, app
    e.sara = Client(app)
    e.sara.login("sara", "sara-pass-1")
    e.script = {"parse": parsed(), "reply": None}

    def reply_obj(**over):
        return {**{"reply": f"Here are options. Cairo Flat 1 ({e.cairo[0]}): 3 bedrooms, 3,000,000 EGP.", "explanation": "Cheapest matches within budget.",
                   "recommended_codes": [e.cairo[0]], "auto_send_appropriate": True}, **over}
    e.reply_obj = reply_obj
    e.script["reply"] = reply_obj()

    def handler(method, url, **kw):
        stage = "parse" if "FIRST WhatsApp message" in kw["json"]["systemInstruction"]["parts"][0]["text"] else "reply"
        out = e.script[stage]
        return out if isinstance(out, FakeResp) else gemini_ok(out)
    net.gemini.handler = handler
    e.calls = lambda stage: [c for c in net.gemini.calls if ("FIRST WhatsApp message" in c["json"]["systemInstruction"]["parts"][0]["text"]) == (stage == "parse")]
    return e


def receive(e, text=ASK, mid="wamid.A1", frm="201000000001"):
    assert post_webhook(e.anon, inbound(mid=mid, text=text, frm=frm)).status_code == 200


def process(app):
    from app import messaging
    with app.app_context():
        messaging.process_pending()
        db.session.remove()


def decision(app):
    with app.app_context():
        d = AIResponseDecision.query.order_by(AIResponseDecision.id.desc()).first()
        return d and {"decision": d.decision, "reason": d.reason, "status": d.status, "codes": d.property_codes, "reply": d.suggested_reply,
                      "explanation": d.explanation, "classification": d.classification, "language": d.language, "mode": d.mode, "req": d.requirements}


def run_state(app, nth=-1):
    with app.app_context():
        r = AIProcessingRun.query.order_by(AIProcessingRun.id).all()[nth]
        return {"status": r.status, "kind": r.error_kind, "attempts": r.attempts}


def set_mode(e, mode, account=None):
    r = e.owner.call("PUT", "/api/ai/mode", {"mode": mode, **({"account": account} if account else {})})
    assert r.status_code == 200, r.json


# ---------- the two response modes ----------
def test_approval_only_is_the_default_and_nothing_is_sent_until_approved(ai, app):
    receive(ai)
    process(app)
    d = decision(app)
    assert d["decision"] == "approval" and d["mode"] == "approval" and d["status"] == "pending" and ai.net.sent() == []
    ev = [e for e in ai.sara.get("/api/activity").json["items"] if e["type"] == "ai.review"][0]
    assert ev["link"].startswith("#whatsapp/")
    did = ai.sara.get("/api/ai/decisions?status=pending").json["decisions"][0]["id"]
    r = ai.sara.post(f"/api/ai/decisions/{did}/approve", {"text": "Edited by the agent"})
    assert r.status_code == 200 and ai.net.sent()[0]["json"]["text"]["body"] == "Edited by the agent"
    assert ai.sara.post(f"/api/ai/decisions/{did}/approve", {}).status_code == 409
    assert ai.sara.get("/api/ai/decisions?status=pending").json["decisions"] == []


def test_approval_preview_shows_parsed_fields_explanation_and_suggested_reply(ai, app):
    receive(ai)
    process(app)
    p = ai.sara.get("/api/ai/decisions").json["decisions"][0]
    f = p["requirements"]["fields"]
    assert (f["address"], f["price_max"], f["bedrooms_min"], f["property_type"], f["transaction"]) == ("Cairo", 4000000, 3, "apartment", "buy")
    assert f["other"] == {"floor": "high"} and p["classification"] == "property_request" and p["language"] == "en"
    assert "3-bedroom" in p["explanation"] and "Cheapest" in p["explanation"]
    assert p["suggested_reply"].startswith("Here are options") and p["incoming"] == ASK
    assert len(p["properties"]) == 3


def test_automatic_mode_sends_once_when_every_check_passes(ai, app):
    set_mode(ai, "auto")
    receive(ai)
    process(app)
    assert decision(app)["decision"] == "auto_send" and decision(app)["status"] == "sent" and len(ai.net.sent()) == 1
    with app.app_context():
        out = Message.query.filter_by(direction="out").one()
        assert out.source == "ai" and out.sent_by_code is None
    assert "ai.auto_sent" in [e["type"] for e in ai.sara.get("/api/activity").json["items"]]


def test_automatic_mode_falls_back_to_a_person_when_a_check_fails(ai, app):
    set_mode(ai, "auto")
    ai.script["reply"] = ai.reply_obj(reply=f"{ai.cairo[0]} is only 2,000,000 EGP with 3 bedrooms")
    receive(ai)
    process(app)
    d = decision(app)
    assert d["decision"] == "escalate" and "figures" in d["reason"] and d["reply"] and ai.net.sent() == []


def test_each_agent_can_have_their_own_mode(ai, app):
    set_mode(ai, "auto")
    assert ai.sara.get("/api/ai/status").json["my_mode"] == "auto"
    assert ai.sara.call("PUT", "/api/ai/mode", {"mode": "approval"}).status_code == 403  # needs ai.set_mode
    ai.owner.patch(f"/api/accounts/{ai.agent_code}", {"permissions": PERMS + ["ai.set_mode"]})
    assert ai.sara.call("PUT", "/api/ai/mode", {"mode": "approval"}).status_code == 200
    receive(ai)
    process(app)
    assert decision(app)["mode"] == "approval" and ai.net.sent() == []  # the agent's choice beats the owner's default
    assert ai.sara.call("PUT", "/api/ai/mode", {"mode": "auto", "account": "A003"}).status_code == 403
    assert ai.sara.call("PUT", "/api/ai/mode", {"mode": "nonsense"}).status_code == 400
    set_mode(ai, None, ai.agent_code)  # owner clears the override
    assert ai.sara.get("/api/ai/status").json["my_mode"] == "auto"


# ---------- parsing, database search, reply ----------
def test_the_message_goes_to_gemini_first_then_the_backend_searches_then_gemini_replies(ai, app):
    receive(ai)
    process(app)
    assert len(ai.calls("parse")) == 1 and len(ai.calls("reply")) == 1
    order = [("parse" if "FIRST WhatsApp message" in c["json"]["systemInstruction"]["parts"][0]["text"] else "reply") for c in ai.net.gemini.calls]
    assert order == ["parse", "reply"]
    first = json.dumps(ai.calls("parse")[0]["json"], ensure_ascii=False)
    assert ASK in first and "properties" not in json.loads(ai.calls("parse")[0]["json"]["contents"][0]["parts"][0]["text"])  # no property data goes to the parser
    assert ai.calls("parse")[0]["headers"]["x-goog-api-key"] == "gem-key" and "test-model" in ai.calls("parse")[0]["url"]


def test_top_three_options_come_from_the_database_search(ai, app):
    receive(ai)
    process(app)
    sent = json.loads(ai.calls("reply")[0]["json"]["contents"][0]["parts"][0]["text"])
    assert [p["code"] for p in sent["properties"]] == ai.cairo[:3]  # four match; the three cheapest, in order
    assert sent["language"] == "en" and sent["parsed_fields"]["price_max"] == 4000000
    assert decision(app)["codes"] == ai.cairo[:3]


def test_only_authorized_available_ai_enabled_properties_reach_the_model(ai, app):
    receive(ai)
    process(app)
    prompt = json.dumps([c["json"] for c in ai.net.gemini.calls], ensure_ascii=False)
    for forbidden in (ai.hidden, ai.draft, ai.no_ai, ai.giza, "Secret Flat", "Unpublished Flat", "No AI Flat", "owner only"):
        assert forbidden not in prompt
    assert "Mention the parking space." in prompt  # the owner's AI instructions travel with the property


def test_verified_linked_property_is_passed_to_ai_and_used_for_recommendation(ai, app, monkeypatch):
    from app import link_analysis

    code = ai.cairo[0]
    url = "https://example.test/listing"
    monkeypatch.setattr(link_analysis, "analyze_url", lambda requested_url: {
        "state": "unavailable", "domain": "example.test", "title": "", "description": "",
        "image_data": None, "image_mime": "", "property_codes": [code],
    })
    process_links = link_analysis.process_pending
    monkeypatch.setattr(link_analysis, "process_pending", lambda limit=3: 0)
    receive(ai, text=f"Can you tell me about this property? {url}")
    process(app)
    assert not ai.calls("parse") and run_state(app) == {"status": "pending", "kind": "", "attempts": 0}

    monkeypatch.setattr(link_analysis, "process_pending", process_links)
    with app.app_context():
        run = AIProcessingRun.query.one()
        run.next_attempt_at = utcnow()
        db.session.commit()
    process(app)

    parsed_input = json.loads(ai.calls("parse")[0]["json"]["contents"][0]["parts"][0]["text"])
    reply_input = json.loads(ai.calls("reply")[0]["json"]["contents"][0]["parts"][0]["text"])
    reference = {"url": url, "code": code, "title": "Cairo Flat 1"}
    assert parsed_input["linked_property_references"] == [reference]
    assert reply_input["linked_property_references"] == [reference]
    assert reply_input["properties"][0]["code"] == code
    assert decision(app)["codes"] == [code]


def test_search_filters_on_price_size_bedrooms_name_and_id(ai, app):
    with app.app_context():
        agent = db.session.get(__import__("app.models", fromlist=["UserAccount"]).UserAccount, 2)
        F = ai_mod.Fields
        assert [c["code"] for c in ai_mod.search(agent, F(address="Cairo", price_max=3250000))] == ai.cairo[:2]
        assert [c["code"] for c in ai_mod.search(agent, F(address="Cairo", price_min=3400000, price_max=4000000))] == ai.cairo[2:4]
        assert ai_mod.search(agent, F(address="Cairo", size_min=200)) == []                       # none is that large
        assert len(ai_mod.search(agent, F(address="Cairo", size_min=100, size_max=150))) == 3     # 140 m2 fits
        assert [c["code"] for c in ai_mod.search(agent, F(name="Cairo Flat 3"))] == [ai.cairo[2]]
        assert [c["code"] for c in ai_mod.search(agent, F(property_id=ai.cairo[1]))] == [ai.cairo[1]]
        assert ai_mod.search(agent, F(property_id=ai.hidden)) == [] and ai_mod.search(agent, F(property_id=ai.draft)) == []
        assert [c["code"] for c in ai_mod.search(agent, F(property_type="villa"))] == [ai.giza]
        assert [c["code"] for c in ai_mod.search(agent, F(address="Cairo", features=["parking"]))][0] == ai.cairo[0]  # AI instructions rank results
        assert [c["code"] for c in ai_mod.search(agent, F(transaction="rent", price_max=4000, currency="USD"))] == [ai.rent_usd]
        assert ai_mod.search(agent, F(transaction="rent", price_max=4000, currency="EGP")) == []
        assert ai_mod.search(agent, F(transaction="buy", price_max=4000, currency="USD")) == []
        assert ai_mod.search(agent, F(property_id=ai.rent_usd, transaction="buy")) == []


def test_arabic_customers_get_the_reply_in_arabic(ai, app):
    ai.script["parse"] = parsed(language="ar")
    ai.script["reply"] = ai.reply_obj(reply=f"مرحباً، لدينا {ai.cairo[0]}: 3 غرف نوم بسعر 3,000,000 جنيه.")
    receive(ai, text="عايز شقة ٣ غرف في القاهرة")
    process(app)
    assert json.loads(ai.calls("reply")[0]["json"]["contents"][0]["parts"][0]["text"])["language"] == "ar"
    assert decision(app)["language"] == "ar" and "مرحباً" in decision(app)["reply"]


@pytest.mark.parametrize("lang,needle", [("en", "couldn't find"), ("ar", "لم نجد")])
def test_no_match_uses_a_fixed_safe_reply_in_the_customers_language(ai, app, lang, needle):
    ai.script["parse"] = parsed(language=lang, fields={"address": "Alexandria"})
    receive(ai, text="flat in Alexandria")
    process(app)
    d = decision(app)
    assert needle in d["reply"] and d["codes"] == [] and len(ai.calls("reply")) == 0 and "No available property" in d["explanation"]


def test_no_match_reply_is_sent_in_automatic_mode(ai, app):
    set_mode(ai, "auto")
    ai.script["parse"] = parsed(fields={"address": "Alexandria"})
    receive(ai)
    process(app)
    assert decision(app)["decision"] == "auto_send" and "couldn't find" in ai.net.sent()[0]["json"]["text"]["body"]


# ---------- classification ----------
def test_out_of_context_messages_get_no_ai_reply_but_notify_the_agent(ai, app):
    ai.script["parse"] = parsed(classification="out_of_context", explanation="A greeting with no request.")
    receive(ai, text="Good morning!")
    process(app)
    d = decision(app)
    assert d["decision"] == "no_action" and d["classification"] == "out_of_context" and ai.net.sent() == [] and len(ai.net.gemini.calls) == 1
    assert "ai.out_of_context" in [e["type"] for e in ai.sara.get("/api/activity").json["items"]]
    assert ai.sara.get("/api/ai/decisions?status=pending").json["decisions"] == []


def test_requests_the_ai_cannot_manage_go_to_a_person_without_a_reply(ai, app):
    set_mode(ai, "auto")
    ai.script["parse"] = parsed(manageable=False, manageable_reason="Customer wants to arrange a viewing.")
    receive(ai, text="Can I see the Cairo flat tomorrow at 5?")
    process(app)
    d = decision(app)
    assert d["decision"] == "escalate" and "viewing" in d["reason"] and d["reply"] == "" and ai.net.sent() == [] and len(ai.calls("reply")) == 0


@pytest.mark.parametrize("text", ["Can you give me a discount?", "What is your commission?", "ممكن خصم على الشقة؟", "Send the contract"])
def test_sensitive_topics_always_go_to_a_person_in_both_modes(ai, app, text):
    set_mode(ai, "auto")
    receive(ai, text=text)
    process(app)
    assert decision(app)["decision"] == "escalate" and "Sensitive" in decision(app)["reason"] and ai.net.sent() == [] and len(ai.calls("reply")) == 0


def test_low_confidence_blocks_automatic_sending(ai, app):
    set_mode(ai, "auto")
    ai.script["parse"] = parsed(confidence=0.4)
    receive(ai)
    process(app)
    assert decision(app)["decision"] == "escalate" and "confidence" in decision(app)["reason"].lower() and ai.net.sent() == []


def test_the_model_cannot_recommend_a_property_outside_the_database_results(ai, app):
    set_mode(ai, "auto")
    for fake in ("A001-AAA-999999", ai.hidden, ai.draft, ai.giza):
        ai.script["reply"] = ai.reply_obj(recommended_codes=[fake], reply=f"Take {fake}")
        receive(ai, mid=f"wamid.{fake}", frm=f"2010000{abs(hash(fake)) % 100000:05d}")
    process(app)
    process(app)
    with app.app_context():
        ds = AIResponseDecision.query.all()
        assert ds and all(d.decision == "escalate" and "verified" in d.reason for d in ds)
    assert ai.net.sent() == []


# ---------- single-message rule ----------
def test_only_a_clients_first_message_is_answered(ai, app):
    receive(ai, mid="wamid.1")
    receive(ai, text="Hello?? are you there", mid="wamid.2")
    receive(ai, text="Also 2 bedrooms in Giza", mid="wamid.3")
    with app.app_context():
        assert AIProcessingRun.query.count() == 1 and Message.query.filter_by(direction="in").count() == 3
    process(app)
    receive(ai, text="One more thing", mid="wamid.4")  # even after the first was handled
    process(app)
    with app.app_context():
        assert AIProcessingRun.query.count() == 1 and AIResponseDecision.query.count() == 1
    assert len(ai.calls("parse")) == 1


def test_a_second_client_is_a_new_first_message(ai, app):
    receive(ai, mid="wamid.1", frm="201000000001")
    receive(ai, mid="wamid.2", frm="201000000002")
    with app.app_context():
        assert AIProcessingRun.query.count() == 2


def test_the_worker_also_refuses_a_later_message_if_a_run_somehow_exists(ai, app):
    receive(ai, mid="wamid.1")
    receive(ai, mid="wamid.2")
    with app.app_context():
        later = Message.query.filter_by(provider_message_id="wamid.2").one()
        db.session.add(AIProcessingRun(message_id=later.id))
        AIProcessingRun.query.filter(AIProcessingRun.message_id != later.id).delete()
        db.session.commit()
    process(app)
    assert run_state(app) == {"status": "skipped", "kind": "not_first_message", "attempts": 1} and ai.net.gemini.calls == []


def test_a_human_reply_suppresses_the_ai(ai, app):
    receive(ai)
    cid = ai.sara.get("/api/whatsapp/conversations").json["conversations"][0]["id"]
    ai.sara.post(f"/api/whatsapp/conversations/{cid}/messages", {"text": "I'll handle this one"})
    process(app)
    assert run_state(app)["kind"] == "already_answered" and ai.net.gemini.calls == []


# ---------- errors, retries, traffic ----------
def force_due(app):
    with app.app_context():
        AIProcessingRun.query.filter_by(status="pending").update({"next_attempt_at": utcnow() - timedelta(seconds=1)})
        db.session.commit()


def test_after_an_error_the_ai_waits_five_seconds_and_never_retries_immediately(ai, app):
    ai.script["parse"] = FakeResp(503, {"error": {"message": "overloaded"}})
    receive(ai)
    process(app)
    with app.app_context():
        r = AIProcessingRun.query.one()
        wait = (r.next_attempt_at - utcnow()).total_seconds()
        assert r.status == "pending" and r.attempts == 1 and 3.5 < wait <= 5.01
    for _ in range(5):  # repeated passes inside the delay do nothing
        process(app)
    assert len(ai.calls("parse")) == 1
    force_due(app)
    process(app)
    assert len(ai.calls("parse")) == 2 and run_state(app)["attempts"] == 2


def test_default_retry_budget_escalates_persistent_provider_outages(ai, app):
    ai.script["parse"] = FakeResp(429, {"error": {"message": "Resource exhausted"}})  # excessive traffic
    receive(ai)
    for _ in range(5):
        process(app)
        force_due(app)
    assert run_state(app) == {"status": "failed", "kind": "quota", "attempts": 5}
    events = [e for e in ai.sara.get("/api/activity").json["items"] if e["type"] == "ai.delayed"]
    assert len(events) == 1  # told once, not on every retry
    assert "ai.failed" in [event["type"] for event in ai.sara.get("/api/activity").json["items"]]
    calls = len(ai.calls("parse"))
    process(app)
    assert len(ai.calls("parse")) == calls


def test_developer_can_change_the_retry_delay_and_cap_attempts(ai, app, dev):
    assert dev.call("PUT", "/api/dev/ai-limits", {"retry_delay_seconds": 30, "max_attempts": 3}).status_code == 200
    ai.script["parse"] = FakeResp(503, {"error": {"message": "overloaded"}})
    receive(ai)
    process(app)
    with app.app_context():
        assert 28 < (AIProcessingRun.query.one().next_attempt_at - utcnow()).total_seconds() <= 30.01
    for _ in range(3):
        force_due(app)
        process(app)
    assert run_state(app) == {"status": "failed", "kind": "temporary", "attempts": 3}
    assert "ai.failed" in [e["type"] for e in ai.sara.get("/api/activity").json["items"]]


def test_provider_errors_that_cannot_be_fixed_by_retrying_stop(ai, app):
    ai.script["parse"] = FakeResp(403, {"error": {"message": "API key not valid"}})
    receive(ai)
    process(app)
    assert run_state(app) == {"status": "failed", "kind": "auth", "attempts": 1} and len(ai.calls("parse")) == 1
    assert "ai.failed" in [e["type"] for e in ai.owner.get("/api/activity").json["items"]]


def test_malformed_output_is_retried_then_handed_to_a_person(ai, app):
    ai.script["parse"] = FakeResp(200, {"candidates": [{"content": {"parts": [{"text": "not json at all"}]}}]})
    receive(ai)
    for _ in range(3):
        process(app)
        force_due(app)
    assert run_state(app)["status"] == "failed" and run_state(app)["kind"] == "invalid_response"
    with app.app_context():
        assert Message.query.filter_by(direction="in").count() == 1  # the message itself is safe


@pytest.mark.parametrize("bad", [{"confidence": 7}, {"classification": "maybe"}, {"language": "fr"}, {"fields": {"bedrooms_min": -2}}])
def test_schema_violations_never_produce_a_reply(ai, app, bad):
    set_mode(ai, "auto")
    ai.script["parse"] = parsed(**bad)
    receive(ai)
    for _ in range(3):
        process(app)
        force_due(app)
    assert ai.net.sent() == [] and decision(app)["decision"] == "escalate" and "validated" in decision(app)["reason"]


def test_traffic_control_starts_at_most_six_new_clients_per_minute(ai, app):
    for i in range(9):
        receive(ai, mid=f"wamid.T{i}", frm=f"2010000010{i:02d}")
    process(app)
    process(app)
    assert len(ai.calls("parse")) == 6
    with app.app_context():
        assert AIProcessingRun.query.filter_by(attempts=0).count() == 3 and AIProcessingRun.query.filter_by(status="done").count() == 6
    snap = ai.owner.get("/api/ai/runs").json["traffic"]
    assert snap["high_traffic"] is True and snap["clients_in_window"] == 9 and snap["waiting"] == 3 and snap["max_clients"] == 6
    with app.app_context():  # a minute later the waiting clients get their turn; none was dropped
        AIProcessingRun.query.update({"first_started_at": utcnow() - timedelta(seconds=120)}, synchronize_session=False)
        db.session.commit()
    process(app)
    assert len(ai.calls("parse")) == 9


def test_traffic_thresholds_are_configurable_by_the_developer(ai, app, dev):
    assert dev.call("PUT", "/api/dev/ai-limits", {"traffic_max_clients": 2}).status_code == 200
    for i in range(4):
        receive(ai, mid=f"wamid.C{i}", frm=f"2010000020{i:02d}")
    process(app)
    assert len(ai.calls("parse")) == 2


# ---------- the Gemini key entered in the app ----------
def test_key_entered_in_the_app_is_stored_encrypted_used_and_never_shown(ai, app, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY")
    assert ai.owner.get("/api/ai/status").json["key_set"] is False
    r = ai.owner.call("PUT", "/api/ai/key", {"api_key": "AIza-test-key-1234567890", "model": "my-model"})
    assert r.status_code == 200 and r.json["key_set"] is True and r.json["key_in_app"] is True and r.json["model"] == "my-model"
    assert "AIza-test-key" not in r.get_data(as_text=True) and "AIza-test-key" not in ai.owner.get("/api/ai/status").get_data(as_text=True)
    with app.app_context():
        from app.models import AppSecret, AuditLog
        assert "AIza-test-key" not in AppSecret.query.one().ciphertext
        assert "AIza-test-key" not in json.dumps([a.summary for a in AuditLog.query.all()])
    receive(ai)
    process(app)
    assert ai.calls("parse")[0]["headers"]["x-goog-api-key"] == "AIza-test-key-1234567890"
    assert ai.owner.call("DELETE", "/api/ai/key").json["key_set"] is False


def test_key_validation_and_who_may_set_it(ai):
    assert ai.owner.call("PUT", "/api/ai/key", {"api_key": "short"}).status_code == 400
    assert ai.owner.call("PUT", "/api/ai/key", {"api_key": "has a space in the middle of it 12345"}).status_code == 400
    assert ai.sara.call("PUT", "/api/ai/key", {"api_key": "AIza-test-key-1234567890"}).status_code == 403
    assert ai.sara.call("DELETE", "/api/ai/key").status_code == 403
    st = ai.sara.get("/api/ai/status").json
    assert st["can_set_key"] is False and "agents" not in st


def test_key_check_reports_what_google_says(ai):
    from tests.helpers import FakeResp as R
    ai.net.gemini.handler = lambda m, u, **kw: R(200, {"models": []})
    assert ai.owner.post("/api/ai/key/check").status_code == 200
    ai.net.gemini.handler = lambda m, u, **kw: R(400, {"error": {"message": "API key not valid"}})
    r = ai.owner.post("/api/ai/key/check")
    assert r.status_code == 502 and "did not accept" in r.json["error"]["message"]


def test_ai_stays_off_until_enabled_and_never_breaks_message_handling(ai, app):
    ai.owner.patch("/api/settings", {"ai_enabled": False})
    receive(ai)
    process(app)
    assert run_state(app) == {"status": "skipped", "kind": "disabled", "attempts": 1} and ai.net.gemini.calls == []
    assert len(ai.sara.get("/api/whatsapp/conversations").json["conversations"]) == 1
    assert "ai.disabled" in [event["type"] for event in ai.sara.get("/api/activity").json["items"]]


def test_unassigned_conversations_get_no_ai_call_and_notify_the_owner(ai, app):
    ai.owner.call("PUT", "/api/whatsapp/numbers/1001", {"default_agent": None})
    receive(ai)
    process(app)
    assert ai.net.gemini.calls == [] and "assigned" in decision(app)["reason"]
    assert "ai.review" in [e["type"] for e in ai.owner.get("/api/activity").json["items"]]


def test_agents_only_see_and_act_on_their_own_suggestions(ai, app):
    receive(ai)
    process(app)
    tariq = Client(app)
    tariq.login("tariq", "tariq-pass-1")
    assert tariq.get("/api/ai/decisions").json["decisions"] == []
    did = ai.sara.get("/api/ai/decisions").json["decisions"][0]["id"]
    assert tariq.post(f"/api/ai/decisions/{did}/approve", {}).status_code == 404
    ai.owner.patch(f"/api/accounts/{ai.agent_code}", {"permissions": ["property.view_published", "whatsapp.view_assigned", "whatsapp.send"]})
    assert ai.sara.post(f"/api/ai/decisions/{did}/approve", {}).status_code == 403
    assert ai.sara.get("/api/ai/runs").status_code == 403


def test_owner_can_filter_ai_suggestions_by_disabled_agent_inbox(ai, app):
    receive(ai)
    process(app)
    assert ai.owner.get("/api/ai/decisions?status=pending").json["decisions"] == []
    scoped = ai.owner.get(f"/api/ai/decisions?status=pending&agent={ai.agent_code}")
    assert len(scoped.json["decisions"]) == 1
    assert ai.owner.post(f"/api/accounts/{ai.agent_code}/disable").status_code == 200
    accounts = ai.owner.get("/api/ai/status").json["inbox_accounts"]
    assert any(account["code"] == ai.agent_code and account["status"] == "disabled" for account in accounts)
    assert len(ai.owner.get(f"/api/ai/decisions?status=pending&agent={ai.agent_code}").json["decisions"]) == 1
    assert ai.owner.delete(f"/api/accounts/{ai.agent_code}").status_code == 200
    deleted_accounts = ai.owner.get("/api/ai/status").json["inbox_accounts"]
    assert any(account["code"] == ai.agent_code and account["status"] == "deleted" for account in deleted_accounts)
    assert len(ai.owner.get(f"/api/ai/decisions?status=pending&agent={ai.agent_code}").json["decisions"]) == 1


def test_facebook_post_links_resolve_only_through_owner_registered_urls(ai, app):
    ai.owner.patch(f"/api/properties/{ai.cairo[0]}", {"facebook_urls": ["https://www.facebook.com/groups/9/posts/42/?utm=1"]})
    receive(ai, text="Is this still available? https://m.facebook.com/groups/9/posts/42", mid="wamid.F1")
    process(app)
    assert [p["code"] for p in json.loads(ai.calls("reply")[0]["json"]["contents"][0]["parts"][0]["text"])["properties"]] == [ai.cairo[0]]
    receive(ai, text="And this one https://www.facebook.com/groups/9/posts/777", mid="wamid.F2", frm="201000000009")
    process(app)
    assert "Facebook" in decision(app)["reason"] and ai.net.sent() == []


def test_normal_ai_variations_do_not_fail_schema_validation():
    fields = ai_mod.Fields.model_validate({"address": "A" * 220, "features": [f"feature-{i}" for i in range(25)],
                                          "other": {"rooms": 4, "furnished": True}})
    parsed_result = ai_mod.Parsed.model_validate({"classification": "property_request", "manageable": True,
                                                   "language": "ar-EG", "fields": fields.model_dump(),
                                                   "explanation": "E" * 400})
    reply = ai_mod.Reply.model_validate({"reply": "R" * 1600, "explanation": "E" * 400,
                                         "recommended_codes": [], "auto_send_appropriate": False})
    assert parsed_result.language == "ar" and parsed_result.confidence == 0
    assert len(reply.reply) == 1600


def test_number_safety_accepts_arabic_and_compact_verified_prices():
    matched = [{"title": "Cairo Flat", "price": 3500000, "bedrooms": None, "bathrooms": None, "area": None}]
    assert ai_mod.unverified_numbers("٣٬٥٠٠٬٠٠٠", matched, "") == []
    assert ai_mod.unverified_numbers("3.5 million", matched, "") == []
    assert ai_mod.unverified_numbers("5th floor, built in 2019", [], "") == []


def test_media_and_reaction_openers_do_not_consume_first_text_ai_eligibility(ai, app):
    from app.models import Conversation

    post_webhook(ai.anon, inbound(mid="wamid.media-first", mtype="image",
                                  extra={"image": {"id": "MEDIA-FIRST", "mime_type": "image/jpeg"}}))
    post_webhook(ai.anon, inbound(mid="wamid.reaction-first", mtype="reaction",
                                  extra={"reaction": {"message_id": "wamid.out", "emoji": "👍"}}))
    receive(ai, text="I am looking for an apartment in Cairo", mid="wamid.text-after-media")
    with app.app_context():
        run = AIProcessingRun.query.one()
        assert Message.query.get(run.message_id).provider_message_id == "wamid.text-after-media"
        conversation = db.session.get(Conversation, Message.query.get(run.message_id).conversation_id)
        assert conversation.unread_count == 2
    process(app)
    assert len(ai.calls("parse")) == 1


def test_auto_send_api_errors_create_a_human_escalation(ai, app, monkeypatch):
    set_mode(ai, "auto")
    receive(ai)

    def unavailable(*args, **kwargs):
        raise ApiError(503, "not_configured", "WhatsApp line is not configured.")

    monkeypatch.setattr(ai_mod.ms, "send_message", unavailable)
    process(app)
    assert decision(app)["decision"] == "escalate"
    assert "could not be sent" in decision(app)["reason"]
    assert "ai.review" in [event["type"] for event in ai.sara.get("/api/activity").json["items"]]


def test_manual_reply_dismisses_a_stale_ai_suggestion(ai, app):
    receive(ai)
    process(app)
    did = ai.sara.get("/api/ai/decisions?status=pending").json["decisions"][0]["id"]
    conversation_id = decision(app) and ai.sara.get("/api/whatsapp/conversations").json["conversations"][0]["id"]

    sent = ai.sara.post(f"/api/whatsapp/conversations/{conversation_id}/messages", {"text": "I will help you."})
    approved = ai.sara.post(f"/api/ai/decisions/{did}/approve", {})

    assert sent.status_code == 201 and approved.status_code == 409
    assert ai.sara.get("/api/ai/decisions?status=pending").json["decisions"] == []
    assert len(ai.net.sent()) == 1


def test_two_approvers_cannot_send_the_same_suggestion(ai, app, monkeypatch):
    receive(ai)
    process(app)
    did = ai.sara.get("/api/ai/decisions?status=pending").json["decisions"][0]["id"]
    path = f"/api/ai/decisions/{did}/approve"
    second_client = Client(app)
    assert second_client.login("sara", "sara-pass-1").status_code == 200
    original_send = ai_mod.ms.send_message
    send_started, continue_send = threading.Event(), threading.Event()
    send_calls = []

    def blocked_send(*args, **kwargs):
        send_calls.append(1)
        send_started.set()
        assert continue_send.wait(5)
        return original_send(*args, **kwargs)

    monkeypatch.setattr(ai_mod.ms, "send_message", blocked_send)
    first_result = []
    first_thread = threading.Thread(target=lambda: first_result.append(ai.sara.post(path, {})))
    first_thread.start()
    assert send_started.wait(5)
    second_result = second_client.post(path, {})
    continue_send.set()
    first_thread.join(5)

    assert not first_thread.is_alive()
    assert first_result[0].status_code == 200 and second_result.status_code == 409
    assert len(send_calls) == len(ai.net.sent()) == 1


def test_non_text_media_immediately_escalates_without_ai_calls(ai, app):
    post_webhook(ai.anon, inbound(
        mid="wamid.doc-contract",
        mtype="document",
        text="Check this document",
        extra={"document": {"id": "DOC-1", "mime_type": "application/pdf", "filename": "contract.pdf", "caption": "Check this document"}}
    ))
    with app.app_context():
        run = AIProcessingRun.query.one()
        assert run.status == "pending"
    process(app)
    d = decision(app)
    assert d["decision"] == "escalate"
    assert "human review required" in d["reason"].lower()
    assert len(ai.calls("parse")) == 0
    assert len(ai.calls("reply")) == 0
    assert ai.net.sent() == []


def test_mid_flight_human_intervention_downgrades_auto_send_to_approval(ai, app, monkeypatch):
    from app.models import Conversation
    set_mode(ai, "auto")
    receive(ai, mid="wamid.client-inquiry")

    original_search = ai_mod.search

    def search_with_human_midflight_intervention(*args, **kwargs):
        # Simulate human agent replying manually while AI search is running
        with app.app_context():
            conv = Conversation.query.first()
            human_reply = Message(
                conversation_id=conv.id,
                direction="out",
                provider_message_id="wamid.manual-agent-reply",
                msg_type="text",
                body="I will handle this personally, one moment.",
                source="manual",
                sent_by_code="sara",
                timestamp=utcnow(),
                created_at=utcnow(),
                status="sent",
            )
            db.session.add(human_reply)
            db.session.commit()
        return original_search(*args, **kwargs)

    monkeypatch.setattr(ai_mod, "search", search_with_human_midflight_intervention)
    process(app)

    d = decision(app)
    assert d["decision"] == "approval"
    assert d["mode"] == "approval"
    assert "intervened manually" in d["reason"].lower()
    # Confirm no automatic AI message was sent out
    assert ai.net.sent() == []

