"""Tests for Bright Data Facebook post scraping on Evolution API incoming messages."""
import json
import logging

import pytest
import requests

from app import ai as ai_mod
from app import link_analysis, messaging
from app.extensions import db
from app.integrations import brightdata, evolution, gemini
from app.models import (
    AIProcessingRun,
    AIResponseDecision,
    Conversation,
    LinkPreviewCache,
    Message,
    UserAccount,
)
from tests.helpers import FakeResp, gemini_ok

WA_PERMS = [
    "property.view_published",
    "whatsapp.view_assigned",
    "whatsapp.send",
    "ai.review_suggestions",
]


class BdResp(FakeResp):
    """Fake HTTP response exposing `.text` alongside `.json()` for Bright Data tests."""

    def __init__(self, status=200, data=None, content=b"", headers=None):
        super().__init__(status=status, data=data, content=content)
        self.headers = headers or {}
        if data is not None:
            self.text = json.dumps(data)
        elif content:
            self.text = content.decode("utf-8", "replace")
        else:
            self.text = ""


def _provision_evolution_line(dev, agent_client, monkeypatch, *, username="sara", phone="01020889951"):
    agent_client_obj, agent_code = agent_client(username, f"{username}-pass-1", WA_PERMS)
    assert dev.call("PUT", "/api/dev/whatsapp-provider", {"provider": "evolution"}).status_code == 200

    def fake_evo(method, path, cfg=None, json_body=None, params=None, timeout=(5, 25)):
        if path == "/instance/fetchInstances":
            return []
        if path == "/instance/create":
            return {"instance": {"instanceName": json_body["instanceName"]}, "qrcode": {"base64": "data:image/png;base64,QR=="}}
        if path.startswith("/settings/set/") or path.startswith("/webhook/set/"):
            return {"ok": True}
        if path.startswith("/instance/connectionState/"):
            return {"instance": {"state": "open"}}
        return {}

    monkeypatch.setattr(evolution, "_request", fake_evo)
    prov = dev.call("POST", f"/api/dev/whatsapp/lines/{agent_code}/evolution/provision", {"phone_number": phone})
    assert prov.status_code == 200, prov.json
    return agent_client_obj, agent_code, prov.json["instance_name"]


def _enable_ai(owner, monkeypatch, reply_code=None):
    monkeypatch.setenv("GEMINI_API_KEY", "gem-test-key")
    assert owner.patch("/api/settings", {"ai_enabled": True, "ai_model": "test-model"}).status_code == 200

    def fake_gemini(method, url, **kw):
        sys_txt = kw["json"]["systemInstruction"]["parts"][0]["text"]
        if "FIRST WhatsApp message" in sys_txt:
            return gemini_ok({
                "classification": "property_request",
                "manageable": True,
                "manageable_reason": "",
                "language": "ar",
                "confidence": 0.92,
                "explanation": "Customer asks about a property ad.",
                "needs_human": False,
                "escalation_reason": None,
                "fields": {
                    "transaction": "buy",
                    "address": "Cairo",
                    "property_type": "apartment",
                    "price_min": None,
                    "price_max": None,
                    "size_min": None,
                    "size_max": None,
                    "bedrooms_min": None,
                    "bathrooms_min": None,
                    "name": None,
                    "property_id": None,
                    "features": [],
                    "other": {},
                },
            })
        return gemini_ok({
            "reply": f"تفاصيل العقار ({reply_code})" if reply_code else "أهلاً بحضرتك، ازاي نقدر نساعدك؟",
            "explanation": "Matched linked property details.",
            "recommended_codes": [reply_code] if reply_code else [],
            "auto_send_appropriate": bool(reply_code),
        })

    monkeypatch.setattr(gemini, "_request", fake_gemini)


def _evo_upsert_record(mid, text="", *, frm="201555666777@s.whatsapp.net", message_obj=None, record_extra=None, push_name="Client"):
    rec = {
        "key": {"remoteJid": frm, "fromMe": False, "id": mid},
        "pushName": push_name,
        "messageTimestamp": 1760000000,
        "message": message_obj if message_obj is not None else {"conversation": text},
    }
    if record_extra:
        rec.update(record_extra)
    return rec


def _post_evo_webhook(anon, instance_name, data):
    return anon.http.post(
        "/api/whatsapp/evolution/webhook/messages-upsert",
        json={"event": "messages.upsert", "instance": instance_name, "data": data},
    )


def test_empty_or_missing_context_info_skips_brightdata_and_keeps_normal_flow(
    app, dev, owner, anon, agent_client, monkeypatch
):
    brightdata.reset_token_cooldowns()
    monkeypatch.setenv("BRIGHTDATA_TOKENS", "bd-tok-unused")
    sara, _, instance_name = _provision_evolution_line(dev, agent_client, monkeypatch)
    _enable_ai(owner, monkeypatch)

    bd_calls = []
    monkeypatch.setattr(brightdata, "_request", lambda method, url, **kw: bd_calls.append((method, url, kw)) or BdResp(200, []))

    # 1) Completely missing contextInfo
    wh1 = _post_evo_webhook(anon, instance_name, _evo_upsert_record("EVO_NO_CTX", text="عايز شقة في المعادي"))
    assert wh1.status_code == 200, wh1.get_json()

    # 2) Present but empty contextInfo (only quote stanza/participant, no URLs)
    wh2 = _post_evo_webhook(
        anon,
        instance_name,
        _evo_upsert_record(
            "EVO_EMPTY_CTX",
            frm="201555666888@s.whatsapp.net",
            message_obj={
                "extendedTextMessage": {
                    "text": "أهلاً بكم",
                    "contextInfo": {"stanzaId": "ABC123", "participant": "201000000001@s.whatsapp.net"},
                }
            },
        ),
    )
    assert wh2.status_code == 200, wh2.get_json()

    with app.app_context():
        messaging.process_pending()
        assert len(bd_calls) == 0
        assert LinkPreviewCache.query.count() == 0
        msgs = Message.query.order_by(Message.id).all()
        assert len(msgs) == 2
        assert all("context_links" not in (m.meta or {}) for m in msgs)

    convs = sara.call("GET", "/api/whatsapp/conversations").json["conversations"]
    assert len(convs) == 2


def test_filled_context_info_scrapes_facebook_post_and_detects_property_id_end_to_end(
    app, dev, owner, anon, agent_client, make_property, monkeypatch
):
    brightdata.reset_token_cooldowns()
    monkeypatch.setenv("BRIGHTDATA_TOKENS", "bd-primary-token")
    sara, code, instance_name = _provision_evolution_line(dev, agent_client, monkeypatch)
    prop_code = make_property(
        "MM Cairo Residence",
        publish_to=[code],
        city="Cairo",
        price=4500000,
        bedrooms=3,
        area=155,
    )
    _enable_ai(owner, monkeypatch, reply_code=prop_code)

    fb_url = (
        "https://www.facebook.com/permalink.php?"
        "story_fbid=pfbid0xzgtpzVLF8zGFuEcY1FfgFKj484RMSCKe8SECfiivhHnhBHF2erwcAxoVvoqpFLol&id=61588939694445"
    )
    thumb_url = "https://lookaside.fbsbx.com/platform/ad_thumb.jpg"

    # Link parser must NOT perform its own HTTP fetch when Bright Data returns post content.
    monkeypatch.setattr(
        link_analysis,
        "_fetch",
        lambda url: (_ for _ in ()).throw(AssertionError(f"_fetch should not be called for {url}")),
    )

    bd_calls = []
    scraped_content = (
        "شقق للبيع في القاهرة الجديدة بمقدم 10%\n"
        f"المرجع: {prop_code}\n"
        "مساحة 155 متر - 3 غرف نوم"
    )

    def fake_bd(method, url, **kw):
        bd_calls.append({"method": method, "url": url, **kw})
        return BdResp(
            200,
            {
                "url": fb_url,
                "post_id": "122121328059297989",
                "user_url": "https://www.facebook.com/people/MM-Properties/61588939694445/",
                "user_username_raw": "MM Properties",
                "content": scraped_content,
                "date_posted": "2026-04-04T15:11:30.000Z",
                "attachments": [
                    {"id": "122121328035297989", "type": "Photo", "url": "https://scontent.example.com/photo1.jpg"}
                ],
                "input": {"url": fb_url},
            },
        )

    monkeypatch.setattr(brightdata, "_request", fake_bd)

    wh = _post_evo_webhook(
        anon,
        instance_name,
        _evo_upsert_record(
            "EVO_FB_CTX_1",
            message_obj={
                "extendedTextMessage": {
                    "text": "ممكن تفاصيل الشقة دي؟",
                    "contextInfo": {
                        "externalAdReply": {
                            "title": "MM Properties",
                            "sourceUrl": fb_url,
                            "thumbnailUrl": thumb_url,
                        }
                    },
                }
            },
        ),
    )
    assert wh.status_code == 200, wh.get_json()
    # Webhook ingestion itself must remain non-blocking (Bright Data runs in background worker).
    assert bd_calls == []

    with app.app_context():
        messaging.process_pending()
        assert len(bd_calls) == 1
        call = bd_calls[0]
        assert call["method"] == "POST"
        assert call["url"] == "https://api.brightdata.com/datasets/v3/scrape"
        assert call["params"] == {
            "dataset_id": "gd_lyclm1571iy3mv57zw",
            "notify": "false",
            "include_errors": "true",
        }
        assert call["headers"]["Authorization"] == "Bearer bd-primary-token"
        assert call["headers"]["Content-Type"] == "application/json"
        assert call["json"] == {"input": [{"url": fb_url}], "limit_per_input": None}
        assert call["timeout"] is not None

        cache = LinkPreviewCache.query.filter_by(url=fb_url).one()
        assert cache.state == "ready"
        assert cache.property_codes == [prop_code]
        assert prop_code in (cache.description or "") or prop_code in (cache.title or "")

        msg = Message.query.filter_by(provider_message_id="EVO_FB_CTX_1").one()
        assert msg.meta.get("context_links") == [fb_url]

        run = AIProcessingRun.query.order_by(AIProcessingRun.id.desc()).first()
        assert run is not None and run.status == "done"

        decision = AIResponseDecision.query.order_by(AIResponseDecision.id.desc()).first()
        assert decision is not None
        assert prop_code in (decision.property_codes or [])
        conv_id = msg.conversation_id

    detail = sara.call("GET", f"/api/whatsapp/conversations/{conv_id}").json
    inbound_msg = [m for m in detail["messages"] if m["direction"] == "in"][0]
    assert inbound_msg["link_previews"]
    assert inbound_msg["link_previews"][0]["url"] == fb_url
    assert [p["code"] for p in inbound_msg["link_previews"][0]["properties"]] == [prop_code]


def test_scraped_post_empty_content_or_no_property_id_falls_back_cleanly(
    app, dev, owner, anon, agent_client, monkeypatch
):
    brightdata.reset_token_cooldowns()
    monkeypatch.setenv("BRIGHTDATA_TOKENS", "bd-tok-1")
    _, _, instance_name = _provision_evolution_line(dev, agent_client, monkeypatch)
    _enable_ai(owner, monkeypatch)

    url_empty = "https://www.facebook.com/share/p/emptyPost1/"
    url_no_code = "https://www.facebook.com/share/p/noCodePost2/"

    def fake_bd(method, url, **kw):
        items = {it["url"] for it in kw["json"]["input"]}
        results = []
        if url_empty in items:
            results.append({"input": {"url": url_empty}, "url": url_empty, "content": ""})
        if url_no_code in items:
            results.append({
                "input": {"url": url_no_code},
                "url": url_no_code,
                "user_username_raw": "MM Properties",
                "content": "شقة دوبلكس بالتجمع الخامس بدون رقم كود",
            })
        return BdResp(200, results)

    monkeypatch.setattr(brightdata, "_request", fake_bd)

    assert _post_evo_webhook(
        anon,
        instance_name,
        _evo_upsert_record(
            "EVO_EMPTY_CONTENT",
            frm="201555100001@s.whatsapp.net",
            message_obj={
                "extendedTextMessage": {
                    "text": "تفاصيل البوست",
                    "contextInfo": {"externalAdReply": {"sourceUrl": url_empty}},
                }
            },
        ),
    ).status_code == 200

    assert _post_evo_webhook(
        anon,
        instance_name,
        _evo_upsert_record(
            "EVO_NO_CODE",
            frm="201555100002@s.whatsapp.net",
            message_obj={
                "extendedTextMessage": {
                    "text": "ممكن معلومات",
                    "contextInfo": {"externalAdReply": {"sourceUrl": url_no_code}},
                }
            },
        ),
    ).status_code == 200

    with app.app_context():
        messaging.process_pending()
        c_empty = LinkPreviewCache.query.filter_by(url=url_empty).one()
        assert c_empty.property_codes == []
        assert c_empty.state == "unavailable"

        c_no_code = LinkPreviewCache.query.filter_by(url=url_no_code).one()
        assert c_no_code.state == "ready"
        assert c_no_code.property_codes == []
        assert "شقة دوبلكس" in (c_no_code.description or "") or "MM Properties" in (c_no_code.title or "")

        runs = AIProcessingRun.query.order_by(AIProcessingRun.id).all()
        assert len(runs) == 2
        assert all(r.status == "done" for r in runs)


def test_token_failover_cooldown_and_never_logs_secrets(monkeypatch, caplog):
    brightdata.reset_token_cooldowns()
    tok1 = "bd-secret-alpha-111"
    tok2 = "bd-secret-beta-222"
    tok3 = "bd-secret-gamma-333"
    monkeypatch.setenv("BRIGHTDATA_TOKENS", f"{tok1},{tok2},{tok3}")
    monkeypatch.setenv("BRIGHTDATA_TOKEN_COOLDOWN_SECONDS", "300")

    attempted_tokens = []
    fb_a = "https://www.facebook.com/share/p/failoverA/"
    fb_b = "https://www.facebook.com/share/p/failoverB/"

    def fake_bd(method, url, **kw):
        auth = kw["headers"]["Authorization"]
        tok = auth.removeprefix("Bearer ")
        attempted_tokens.append(tok)
        req_url = kw["json"]["input"][0]["url"]
        if tok == tok1:
            return BdResp(429, {"error": "quota exceeded"})
        if tok == tok2:
            raise requests.exceptions.Timeout("read timed out")
        return BdResp(200, [{"input": {"url": req_url}, "url": req_url, "content": "Scraped ok A001-AAA-000001"}])

    monkeypatch.setattr(brightdata, "_request", fake_bd)

    with caplog.at_level(logging.WARNING):
        res1 = brightdata.scrape_urls([fb_a])
        assert res1[fb_a]["ok"] is True
        assert "A001-AAA-000001" in res1[fb_a]["content"]
        assert attempted_tokens == [tok1, tok2, tok3]

        # Cooldown must prioritize healthy tok3 first on the very next request.
        attempted_tokens.clear()
        res2 = brightdata.scrape_urls([fb_b])
        assert res2[fb_b]["ok"] is True
        assert attempted_tokens == [tok3]

    combined_logs = "\n".join(r.getMessage() for r in caplog.records)
    assert tok1 not in combined_logs
    assert tok2 not in combined_logs
    assert tok3 not in combined_logs
    assert "index=0" in combined_logs or "token 0" in combined_logs.lower() or "0" in combined_logs


def test_all_tokens_fail_logs_and_continues_flow_without_crashing(
    app, dev, owner, anon, agent_client, monkeypatch, caplog
):
    brightdata.reset_token_cooldowns()
    bad1 = "bd-invalid-secret-1"
    bad2 = "bd-down-secret-2"
    monkeypatch.setenv("BRIGHTDATA_TOKENS", f"{bad1},{bad2}")
    _, _, instance_name = _provision_evolution_line(dev, agent_client, monkeypatch)
    _enable_ai(owner, monkeypatch)

    seen_tokens = []

    def fake_bd(method, url, **kw):
        tok = kw["headers"]["Authorization"].removeprefix("Bearer ")
        seen_tokens.append(tok)
        if tok == bad1:
            return BdResp(401, {"error": "unauthorized"})
        return BdResp(503, {"error": "upstream unavailable"})

    monkeypatch.setattr(brightdata, "_request", fake_bd)

    fb_url = "https://www.facebook.com/share/p/allFail1/"
    wh = _post_evo_webhook(
        anon,
        instance_name,
        _evo_upsert_record(
            "EVO_ALL_FAIL",
            message_obj={
                "extendedTextMessage": {
                    "text": "عندكم تفاصيل؟",
                    "contextInfo": {"externalAdReply": {"sourceUrl": fb_url}},
                }
            },
        ),
    )
    assert wh.status_code == 200

    with caplog.at_level(logging.WARNING):
        with app.app_context():
            messaging.process_pending()
            cache = LinkPreviewCache.query.filter_by(url=fb_url).one()
            assert cache.state == "failed"
            assert cache.property_codes == []

            msg = Message.query.filter_by(provider_message_id="EVO_ALL_FAIL").one()
            assert msg.body == "عندكم تفاصيل؟"

            run = AIProcessingRun.query.order_by(AIProcessingRun.id.desc()).first()
            assert run is not None and run.status == "done"

    assert seen_tokens == [bad1, bad2]
    logs = "\n".join(r.getMessage() for r in caplog.records)
    assert bad1 not in logs
    assert bad2 not in logs


def test_batching_dedup_multiple_messages_and_per_item_error_isolation(
    app, dev, owner, anon, agent_client, make_property, monkeypatch
):
    brightdata.reset_token_cooldowns()
    monkeypatch.setenv("BRIGHTDATA_TOKENS", "bd-batch-tok")
    sara, code, instance_name = _provision_evolution_line(dev, agent_client, monkeypatch)
    code1 = make_property("Batch Flat 1", publish_to=[code], city="Cairo", price=3100000)
    code2 = make_property("Batch Flat 2", publish_to=[code], city="Giza", price=4200000)
    _enable_ai(owner, monkeypatch, reply_code=code1)

    fb_1 = "https://www.facebook.com/share/p/batchUrlOne/"
    fb_2 = "https://www.facebook.com/share/p/batchUrlTwo/"
    fb_err = "https://www.facebook.com/share/p/batchUrlBroken/"

    bd_requests = []

    def fake_bd(method, url, **kw):
        bd_requests.append(kw["json"]["input"])
        return BdResp(
            200,
            [
                {"input": {"url": fb_1}, "url": fb_1, "content": f"عرض أول {code1}", "post_id": "p1"},
                {"input": {"url": fb_2}, "url": fb_2, "content": f"عرض ثاني {code2}", "post_id": "p2"},
                {"input": {"url": fb_err}, "url": fb_err, "error": "Post not accessible", "error_code": "dead_page"},
            ],
        )

    monkeypatch.setattr(brightdata, "_request", fake_bd)

    # Batch array of messages arriving together + third message duplicating fb_1 and adding fb_err.
    assert _post_evo_webhook(
        anon,
        instance_name,
        [
            _evo_upsert_record(
                "EVO_BATCH_1",
                frm="201555000011@s.whatsapp.net",
                message_obj={
                    "extendedTextMessage": {
                        "text": "رسالة 1",
                        "contextInfo": {"externalAdReply": {"sourceUrl": fb_1}},
                    }
                },
            ),
            _evo_upsert_record(
                "EVO_BATCH_2",
                frm="201555000022@s.whatsapp.net",
                message_obj={
                    "extendedTextMessage": {
                        "text": "رسالة 2",
                        "contextInfo": {"externalAdReply": {"sourceUrl": fb_2}},
                    }
                },
            ),
            _evo_upsert_record(
                "EVO_BATCH_3",
                frm="201555000033@s.whatsapp.net",
                message_obj={
                    "extendedTextMessage": {
                        "text": f"شوف اللينك ده كمان {fb_err}",
                        "contextInfo": {"externalAdReply": {"sourceUrl": fb_1}},
                    }
                },
            ),
        ],
    ).status_code == 200

    with app.app_context():
        messaging.process_pending()
        assert len(bd_requests) == 1
        sent_urls = [item["url"] for item in bd_requests[0]]
        assert sent_urls == [fb_1, fb_2, fb_err]

        c1 = LinkPreviewCache.query.filter_by(url=fb_1).one()
        c2 = LinkPreviewCache.query.filter_by(url=fb_2).one()
        c_err = LinkPreviewCache.query.filter_by(url=fb_err).one()
        assert c1.state == "ready" and c1.property_codes == [code1]
        assert c2.state == "ready" and c2.property_codes == [code2]
        assert c_err.state == "failed" and c_err.property_codes == []

        actor = UserAccount.query.filter_by(account_code=code).one()
        msgs = {m.provider_message_id: m for m in Message.query.all()}
        serialized = {
            m["provider_id"]: m
            for m in messaging.serialize_messages([msgs["EVO_BATCH_1"], msgs["EVO_BATCH_2"], msgs["EVO_BATCH_3"]], actor)
        }
        assert [[p["code"] for p in lp["properties"]] for lp in serialized["EVO_BATCH_1"]["link_previews"]] == [[code1]]
        assert [[p["code"] for p in lp["properties"]] for lp in serialized["EVO_BATCH_2"]["link_previews"]] == [[code2]]
        batch3_links = {lp["url"]: lp for lp in serialized["EVO_BATCH_3"]["link_previews"]}
        assert [p["code"] for p in batch3_links[fb_1]["properties"]] == [code1]
        assert batch3_links[fb_err]["state"] == "failed"


def test_brightdata_202_async_snapshot_polling_and_timeout_failover(
    app, dev, owner, anon, agent_client, make_property, monkeypatch
):
    brightdata.reset_token_cooldowns()
    monkeypatch.setenv("BRIGHTDATA_TOKENS", "async-tok-1,async-tok-2")
    monkeypatch.setenv("BRIGHTDATA_POLL_INTERVAL_SECONDS", "0.01")
    monkeypatch.setenv("BRIGHTDATA_MAX_POLL_ATTEMPTS", "3")
    monkeypatch.setenv("BRIGHTDATA_POLL_TIMEOUT_SECONDS", "10")

    _, code, instance_name = _provision_evolution_line(dev, agent_client, monkeypatch)
    prop_code = make_property("Async Flat", publish_to=[code], city="Cairo", price=3900000)
    _enable_ai(owner, monkeypatch, reply_code=prop_code)

    fb_url = "https://www.facebook.com/share/p/asyncPost1/"
    trace = []
    progress_calls = {"snap_ready": 0}

    def fake_bd(method, url, **kw):
        tok = kw["headers"]["Authorization"].removeprefix("Bearer ")
        trace.append((tok, method, url, kw.get("params")))
        if url.endswith("/datasets/v3/scrape"):
            return BdResp(202, {"snapshot_id": "snap_ready"})
        if url.endswith("/datasets/v3/progress/snap_ready"):
            progress_calls["snap_ready"] += 1
            status = "running" if progress_calls["snap_ready"] == 1 else "ready"
            return BdResp(200, {"snapshot_id": "snap_ready", "status": status})
        if url.endswith("/datasets/v3/snapshot/snap_ready"):
            return BdResp(
                200,
                [{"input": {"url": fb_url}, "url": fb_url, "content": f"اعلان كود {prop_code}", "post_id": "async1"}],
            )
        raise AssertionError(f"Unexpected Bright Data URL: {url}")

    monkeypatch.setattr(brightdata, "_request", fake_bd)

    assert _post_evo_webhook(
        anon,
        instance_name,
        _evo_upsert_record(
            "EVO_ASYNC_1",
            message_obj={
                "extendedTextMessage": {
                    "text": "شوف البوست",
                    "contextInfo": {"externalAdReply": {"sourceUrl": fb_url}},
                }
            },
        ),
    ).status_code == 200

    with app.app_context():
        messaging.process_pending()
        cache = LinkPreviewCache.query.filter_by(url=fb_url).one()
        assert cache.state == "ready"
        assert cache.property_codes == [prop_code]

    assert [t[2] for t in trace] == [
        "https://api.brightdata.com/datasets/v3/scrape",
        "https://api.brightdata.com/datasets/v3/progress/snap_ready",
        "https://api.brightdata.com/datasets/v3/progress/snap_ready",
        "https://api.brightdata.com/datasets/v3/snapshot/snap_ready",
    ]
    assert trace[3][3] == {"format": "json"}

    # Poll retry exhaustion on tok-1 should fail over cleanly to tok-2 without hanging.
    brightdata.reset_token_cooldowns()
    monkeypatch.setenv("BRIGHTDATA_MAX_POLL_ATTEMPTS", "2")
    failover_trace = []

    def fake_bd_timeout_then_ok(method, url, **kw):
        tok = kw["headers"]["Authorization"].removeprefix("Bearer ")
        failover_trace.append((tok, method, url))
        if tok == "async-tok-1" and url.endswith("/datasets/v3/scrape"):
            return BdResp(202, {"snapshot_id": "snap_stuck"})
        if url.endswith("/datasets/v3/progress/snap_stuck"):
            return BdResp(200, {"snapshot_id": "snap_stuck", "status": "running"})
        if tok == "async-tok-2" and url.endswith("/datasets/v3/scrape"):
            return BdResp(200, [{"input": {"url": fb_url}, "url": fb_url, "content": f"Recovered {prop_code}"}])
        raise AssertionError(f"Unexpected call {(tok, method, url)}")

    monkeypatch.setattr(brightdata, "_request", fake_bd_timeout_then_ok)
    out = brightdata.scrape_urls([fb_url])
    assert out[fb_url]["ok"] is True
    assert prop_code in out[fb_url]["content"]
    assert [t[0] for t in failover_trace] == [
        "async-tok-1",
        "async-tok-1",
        "async-tok-1",
        "async-tok-2",
    ]


def test_analyze_url_accepts_content_directly_without_http_fetch(app, make_property, monkeypatch):
    prop_code = make_property("Direct Parse Villa", city="Cairo", price=7500000)
    monkeypatch.setattr(
        link_analysis,
        "_fetch",
        lambda url: (_ for _ in ()).throw(AssertionError("_fetch must not run when content is passed")),
    )
    res = link_analysis.analyze_url(
        "https://www.facebook.com/permalink.php?story_fbid=pfbid0test&id=1",
        content=f"فيلا للبيع بالشيخ زايد\nكود الوحدة: {prop_code.lower()}\nمساحة 300 متر",
        meta={"title": "MM Properties", "post_id": "122121328059297989", "date_posted": "2026-04-04T15:11:30.000Z"},
    )
    assert res["state"] == "ready"
    assert res["property_codes"] == [prop_code]
    assert len(res["title"]) <= 300
    assert len(res["description"]) <= 600


def test_dev_settings_brightdata_multiple_tokens_crud_encryption_and_auth(
    app, dev, owner, anon, agent_client, monkeypatch
):
    from app.models import AppSecret, AuditLog

    brightdata.reset_token_cooldowns()
    monkeypatch.delenv("BRIGHTDATA_TOKENS", raising=False)
    monkeypatch.delenv("BRIGHTDATA_API_TOKEN", raising=False)
    monkeypatch.delenv("BRIGHTDATA_TOKEN", raising=False)

    agent, _ = agent_client("sara", "sara-pass-1", WA_PERMS)
    for client in (owner, agent, anon):
        assert client.get("/api/dev/brightdata").status_code in (401, 403)
        assert client.put("/api/dev/brightdata", {"tokens": "tok_one_1234"}).status_code in (401, 403)
        assert client.delete("/api/dev/brightdata/tokens/0").status_code in (401, 403)
        assert client.delete("/api/dev/brightdata/tokens").status_code in (401, 403)
        assert client.post("/api/dev/brightdata/reset-cooldowns", {}).status_code in (401, 403)

    ov0 = dev.get("/api/dev/overview")
    assert ov0.status_code == 200
    assert ov0.json["brightdata"] == {
        "configured": False,
        "source": "none",
        "token_count": 0,
        "tokens": [],
        "dataset_id": "gd_lyclm1571iy3mv57zw",
    }

    tok1 = "bd_secret_one_1111"
    tok2 = "bd_secret_two_2222"
    tok3 = "bd_secret_three_3333"
    tok4 = "bd_secret_four_4444"

    # Add 3 tokens separated by newline + comma in one save
    r_add = dev.put("/api/dev/brightdata", {
        "tokens": f"{tok1}\n{tok2}, {tok3}",
        "dataset_id": "gd_custom_dataset_1",
        "mode": "append",
    })
    assert r_add.status_code == 200, r_add.json
    bd = r_add.json["brightdata"]
    assert bd["configured"] is True
    assert bd["source"] == "database"
    assert bd["token_count"] == 3
    assert bd["dataset_id"] == "gd_custom_dataset_1"
    assert [t["masked"] for t in bd["tokens"]] == ["bd_s...1111", "bd_s...2222", "bd_s...3333"]

    # Verify secrets are encrypted at rest and never exposed in GET responses or audit log
    with app.app_context():
        secret_row = db.session.get(AppSecret, brightdata.SECRET_NAME_TOKENS)
        assert secret_row is not None
        for secret_val in (tok1, tok2, tok3):
            assert secret_val not in secret_row.ciphertext
            assert secret_val not in json.dumps(bd)
        ov_after = dev.get("/api/dev/overview").json
        for secret_val in (tok1, tok2, tok3):
            assert secret_val not in json.dumps(ov_after)
        audit_dump = json.dumps([a.summary for a in AuditLog.query.all()])
        for secret_val in (tok1, tok2, tok3):
            assert secret_val not in audit_dump

    # Append another token + duplicate tok1 (dedup preserved in order)
    r_append = dev.put("/api/dev/brightdata", {"tokens": f"{tok1}\n{tok4}", "mode": "append"})
    assert r_append.status_code == 200
    assert r_append.json["brightdata"]["token_count"] == 4
    assert [t["masked"] for t in r_append.json["brightdata"]["tokens"]] == [
        "bd_s...1111", "bd_s...2222", "bd_s...3333", "bd_s...4444"
    ]

    # Validation checks
    assert dev.put("/api/dev/brightdata", {"tokens": "bad", "mode": "append"}).status_code == 400
    assert dev.put("/api/dev/brightdata", {"tokens": "", "mode": "replace"}).status_code == 400

    # Remove token index 1 (tok2)
    r_del_one = dev.delete("/api/dev/brightdata/tokens/1")
    assert r_del_one.status_code == 200
    assert [t["masked"] for t in r_del_one.json["brightdata"]["tokens"]] == [
        "bd_s...1111", "bd_s...3333", "bd_s...4444"
    ]
    assert dev.delete("/api/dev/brightdata/tokens/99").status_code == 404

    # Replace mode replaces saved list cleanly and reset dataset_id to default
    r_replace = dev.put("/api/dev/brightdata", {
        "tokens": f"{tok4}, {tok1}",
        "dataset_id": "",
        "mode": "replace",
    })
    assert r_replace.status_code == 200
    assert [t["masked"] for t in r_replace.json["brightdata"]["tokens"]] == ["bd_s...4444", "bd_s...1111"]
    assert r_replace.json["brightdata"]["dataset_id"] == "gd_lyclm1571iy3mv57zw"

    # Cooldown summary & reset button endpoint
    brightdata._mark_token_failed(tok4, 120.0)
    assert dev.get("/api/dev/brightdata").json["brightdata"]["tokens"][0]["in_cooldown"] is True
    assert dev.post("/api/dev/brightdata/reset-cooldowns", {}).json["brightdata"]["tokens"][0]["in_cooldown"] is False

    # Clear saved tokens -> falls back to env if configured, else none
    monkeypatch.setenv("BRIGHTDATA_TOKENS", "env_fallback_9999")
    r_clear = dev.delete("/api/dev/brightdata/tokens")
    assert r_clear.status_code == 200
    assert r_clear.json["brightdata"]["source"] == "env"
    assert [t["masked"] for t in r_clear.json["brightdata"]["tokens"]] == ["env_...9999"]


def test_dev_settings_brightdata_tokens_used_by_evolution_scraper_and_failover(
    app, dev, owner, anon, agent_client, make_property, monkeypatch
):
    brightdata.reset_token_cooldowns()
    monkeypatch.delenv("BRIGHTDATA_TOKENS", raising=False)
    monkeypatch.delenv("BRIGHTDATA_API_TOKEN", raising=False)
    monkeypatch.delenv("BRIGHTDATA_TOKEN", raising=False)

    sara, code, instance_name = _provision_evolution_line(dev, agent_client, monkeypatch)
    prop_code = make_property("Dev Settings FB Flat", publish_to=[code], city="Cairo", price=4100000)
    _enable_ai(owner, monkeypatch, reply_code=prop_code)

    tok_bad = "bd_dev_saved_primary_aaaa"
    tok_ok = "bd_dev_saved_backup_bbbb"
    assert dev.put("/api/dev/brightdata", {"tokens": f"{tok_bad}\n{tok_ok}", "mode": "replace"}).status_code == 200

    fb_url = "https://www.facebook.com/share/p/devSavedTokenPost/"
    attempted = []

    def fake_bd(method, url, **kw):
        tok = kw["headers"]["Authorization"].removeprefix("Bearer ")
        attempted.append(tok)
        if tok == tok_bad:
            return BdResp(429, {"error": "rate limit"})
        return BdResp(200, [{"input": {"url": fb_url}, "url": fb_url, "content": f"شقة للبيع كود {prop_code}"}])

    monkeypatch.setattr(brightdata, "_request", fake_bd)

    assert _post_evo_webhook(
        anon,
        instance_name,
        _evo_upsert_record(
            "EVO_DEV_TOK_1",
            message_obj={
                "extendedTextMessage": {
                    "text": "ممكن تفاصيل البوست؟",
                    "contextInfo": {"externalAdReply": {"sourceUrl": fb_url}},
                }
            },
        ),
    ).status_code == 200

    with app.app_context():
        messaging.process_pending()
        cache = LinkPreviewCache.query.filter_by(url=fb_url).one()
        assert cache.state == "ready"
        assert cache.property_codes == [prop_code]

    assert attempted == [tok_bad, tok_ok]
    status_view = dev.get("/api/dev/brightdata").json["brightdata"]
    assert status_view["tokens"][0]["in_cooldown"] is True
    assert status_view["tokens"][1]["in_cooldown"] is False


def test_facebook_post_model_persistence_attribution_engagement_and_rescrape(
    app, dev, owner, anon, agent_client, monkeypatch
):
    from datetime import datetime, timezone
    from app.models import ClientContact, FacebookPost

    brightdata.reset_token_cooldowns()
    monkeypatch.setenv("BRIGHTDATA_TOKENS", "bd-tok-post-model")
    maryam, m_code, m_instance = _provision_evolution_line(
        dev, agent_client, monkeypatch, username="maryam", phone="01041887361"
    )
    assert dev.patch(f"/api/accounts/{m_code}", {"display_name": "مريم السقعان"}).status_code == 200
    _enable_ai(owner, monkeypatch)

    fb_url = (
        "https://www.facebook.com/permalink.php?"
        "story_fbid=pfbid0xzgtpzVLF8zGFuEcY1FfgFKj484RMSCKe8SECfiivhHnhBHF2erwcAxoVvoqpFLol&id=61588939694445"
    )
    img1 = "https://scontent.example.com/photo1.jpg"
    img2 = "https://scontent.example.com/photo2.jpg"
    img3 = "https://scontent.example.com/photo3.jpg"
    full_arabic_post = (
        "شقق للبيع في برج سكني – على الاحمر ومرافق كاملة\n"
        "REF-135\n"
        "📍 الموقع: شارع سكه سندوب امام مدرسه طه حسين\n"
        "للاستفسار والمعاينة :  أ/ مريم السقعان : 01041887361 https://wa.me/201041887361"
    )

    scrape_round = {"likes": 1, "comments": 2, "shares": 1}

    def fake_bd(method, url, **kw):
        return BdResp(
            200,
            {
                "url": fb_url,
                "post_id": "122121328059297989",
                "user_url": "https://www.facebook.com/people/MM-Properties/61588939694445/",
                "user_username_raw": "MM Properties",
                "content": full_arabic_post,
                "date_posted": "2026-11-16T14:08:11.000Z",
                "num_comments": scrape_round["comments"],
                "num_shares": scrape_round["shares"],
                "likes": scrape_round["likes"],
                "attachments": [
                    {"id": "a1", "type": "photo", "url": img1},
                    {"id": "a2", "type": "photo", "url": img2},
                    {"id": "a3", "type": "photo", "url": img3},
                ],
                "post_image": img1,
                "input": {"url": fb_url},
            },
        )

    monkeypatch.setattr(brightdata, "_request", fake_bd)

    assert _post_evo_webhook(
        anon,
        m_instance,
        _evo_upsert_record(
            "EVO_FB_MODEL_1",
            frm="201555333444@s.whatsapp.net",
            message_obj={
                "extendedTextMessage": {
                    "text": "لو سمحت تفاصيل الاعلان",
                    "contextInfo": {"externalAdReply": {"sourceUrl": fb_url}},
                }
            },
        ),
    ).status_code == 200

    with app.app_context():
        messaging.process_pending()
        maryam_row = UserAccount.query.filter_by(account_code=m_code).one()
        fb_row = db.session.get(FacebookPost, "122121328059297989")
        assert fb_row is not None
        assert fb_row.post_id == "122121328059297989"
        assert fb_row.property_ref_id == "REF-135"
        assert fb_row.attributed_agent_id == maryam_row.id
        assert fb_row.raw_post_text == full_arabic_post
        assert fb_row.thumbnail_url == img1
        assert fb_row.gallery_urls == [img1, img2, img3]
        assert fb_row.engagement_score == 4  # 1 + 2 + 1
        assert fb_row.posted_at == datetime(2026, 11, 16, 14, 8, 11, tzinfo=timezone.utc)
        first_scraped_at = fb_row.last_scraped_at
        assert first_scraped_at is not None

        msg = Message.query.filter_by(provider_message_id="EVO_FB_MODEL_1").one()
        conv_id = msg.conversation_id
        contact = ClientContact.query.filter_by(phone="201555333444").one()
        assert contact.primary_agent_id == maryam_row.id

    # Verify UI/API payload includes facebook_post gallery, engagement, agent & REF
    conv_detail = maryam.get(f"/api/whatsapp/conversations/{conv_id}").json
    in_msg = [m for m in conv_detail["messages"] if m["direction"] == "in"][0]
    fb_preview = in_msg["link_previews"][0]["facebook_post"]
    assert fb_preview["post_id"] == "122121328059297989"
    assert fb_preview["property_ref_id"] == "REF-135"
    assert fb_preview["attributed_agent_code"] == m_code
    assert fb_preview["attributed_agent_name"] == "مريم السقعان"
    assert fb_preview["thumbnail_url"] == img1
    assert fb_preview["gallery_urls"] == [img1, img2, img3]
    assert fb_preview["engagement_score"] == 4
    assert fb_preview["raw_post_text"] == full_arabic_post

    fb_list = maryam.get("/api/whatsapp/facebook-posts?property_ref_id=REF-135").json
    assert len(fb_list["posts"]) == 1
    assert fb_list["posts"][0]["post_id"] == "122121328059297989"

    # Re-scrape same post_id updates engagement & last_scraped_at in place cleanly
    scrape_round.update({"likes": 5, "comments": 3, "shares": 2})
    with app.app_context():
        cache = LinkPreviewCache.query.filter_by(url=fb_url).one()
        cache.state = "pending"
        db.session.commit()
        messaging.process_pending()
        fb_updated = db.session.get(FacebookPost, "122121328059297989")
        assert fb_updated.engagement_score == 10
        assert fb_updated.last_scraped_at >= first_scraped_at
        # English name attribution check when phone isn't present
        assert dev.patch(f"/api/accounts/{m_code}", {"display_name": "Maryam"}).status_code == 200
        matched = link_analysis.match_agent_for_post_text("Luxury duplex REF-200 contact Maryam for viewing")
        assert matched is not None and matched.account_code == m_code


def test_client_agent_binding_and_three_way_cross_agent_warning_on_direct_message(
    app, dev, owner, anon, agent_client, monkeypatch
):
    from app.models import ClientContact

    owner_client = owner  # main application owner (A001)
    maryam, m_code, m_instance = _provision_evolution_line(
        dev, agent_client, monkeypatch, username="maryam", phone="01011111111"
    )
    tariq, t_code, t_instance = _provision_evolution_line(
        dev, agent_client, monkeypatch, username="tariq", phone="01022222222"
    )

    client_phone = "201555777888@s.whatsapp.net"

    # 1. Client messages Maryam first -> permanently connects ClientContact to Maryam
    assert _post_evo_webhook(
        anon,
        m_instance,
        _evo_upsert_record("EVO_M_1", text="مرحبا مريم", frm=client_phone, push_name="Hossam Buyer"),
    ).status_code == 200

    with app.app_context():
        maryam_acc = UserAccount.query.filter_by(account_code=m_code).one()
        tariq_acc = UserAccount.query.filter_by(account_code=t_code).one()
        contact = ClientContact.query.filter_by(phone="201555777888").one()
        assert contact.primary_agent_id == maryam_acc.id
        assert contact.connection_source == "whatsapp"
        conv_maryam = Conversation.query.filter_by(contact_id=contact.id, assigned_account_id=maryam_acc.id).one()

    # Zero cross-agent warnings so far
    assert all(e["type"] != "whatsapp.cross_agent_warning" for e in maryam.get("/api/activity").json["items"])
    assert all(e["type"] != "whatsapp.cross_agent_warning" for e in tariq.get("/api/activity").json["items"])
    assert all(e["type"] != "whatsapp.cross_agent_warning" for e in owner_client.get("/api/activity").json["items"])

    # 2. Same client now sends a message to Tariq (another agent)
    assert _post_evo_webhook(
        anon,
        t_instance,
        _evo_upsert_record("EVO_T_1", text="السلام عليكم يا طارق", frm=client_phone, push_name="Hossam Buyer"),
    ).status_code == 200

    with app.app_context():
        contact = ClientContact.query.filter_by(phone="201555777888").one()
        # Client stays connected to Maryam!
        assert contact.primary_agent_id == maryam_acc.id
        conv_tariq = Conversation.query.filter_by(contact_id=contact.id, assigned_account_id=tariq_acc.id).one()
        msg_tariq = Message.query.filter_by(provider_message_id="EVO_T_1").one()
        assert msg_tariq.meta.get("cross_agent_warning") is not None
        assert msg_tariq.meta["cross_agent_warning"]["owner_agent_code"] == m_code
        assert msg_tariq.meta["cross_agent_warning"]["receiving_agent_code"] == t_code
        conv_maryam_id = conv_maryam.id
        conv_tariq_id = conv_tariq.id

    # Verify ALL THREE parties received notification events with exact targeted links
    maryam_warns = [e for e in maryam.get("/api/activity").json["items"] if e["type"] == "whatsapp.cross_agent_warning"]
    tariq_warns = [e for e in tariq.get("/api/activity").json["items"] if e["type"] == "whatsapp.cross_agent_warning"]
    owner_warns = [e for e in owner_client.get("/api/activity").json["items"] if e["type"] == "whatsapp.cross_agent_warning"]

    assert len(maryam_warns) == 1
    assert maryam_warns[0]["link"] == f"#whatsapp/{conv_maryam_id}"
    assert "Tariq" in maryam_warns[0]["description"]

    assert len(tariq_warns) == 1
    assert tariq_warns[0]["link"] == f"#whatsapp/{conv_tariq_id}"
    assert m_code in tariq_warns[0]["description"]

    assert len(owner_warns) == 1
    assert owner_warns[0]["link"] == f"#whatsapp/{conv_tariq_id}?agent={t_code}"
    assert m_code in owner_warns[0]["description"] and t_code in owner_warns[0]["description"]

    # Verify IN-CHAT warning visible both on Tariq's conversation detail & message meta & Owner view
    tariq_chat = tariq.get(f"/api/whatsapp/conversations/{conv_tariq_id}").json
    assert tariq_chat["conversation"]["client_owner"]["code"] == m_code
    assert tariq_chat["conversation"]["cross_agent_warning"]["active"] is True
    assert tariq_chat["conversation"]["cross_agent_warning"]["owner_agent"]["code"] == m_code
    assert tariq_chat["messages"][0]["meta"]["cross_agent_warning"]["owner_agent_code"] == m_code

    tariq_list = tariq.get("/api/whatsapp/conversations").json["conversations"]
    assert tariq_list[0]["cross_agent_warning"]["active"] is True


def test_facebook_post_attribution_connects_client_and_warns_three_if_messaged_wrong_agent(
    app, dev, owner, anon, agent_client, monkeypatch
):
    from app.models import ClientContact, FacebookPost

    brightdata.reset_token_cooldowns()
    monkeypatch.setenv("BRIGHTDATA_TOKENS", "bd-tok-cross-post")

    maryam, m_code, _ = _provision_evolution_line(
        dev, agent_client, monkeypatch, username="maryam", phone="01033333333"
    )
    tariq, t_code, t_instance = _provision_evolution_line(
        dev, agent_client, monkeypatch, username="tariq", phone="01044444444"
    )
    assert dev.patch(f"/api/accounts/{m_code}", {"display_name": "Maryam Elsakaan"}).status_code == 200
    _enable_ai(owner, monkeypatch)

    fb_url = "https://www.facebook.com/share/p/MaryamAd9988/"
    post_text = "شقة 135 متر\nREF-135\nللتواصل أ/ Maryam Elsakaan"

    monkeypatch.setattr(
        brightdata,
        "_request",
        lambda method, url, **kw: BdResp(
            200,
            {
                "input": {"url": fb_url},
                "url": fb_url,
                "post_id": "99887766",
                "content": post_text,
                "likes": 3,
                "num_comments": 1,
                "num_shares": 0,
                "date_posted": "2026-11-16T12:00:00.000Z",
                "attachments": [{"type": "photo", "url": "https://img.example.com/p99.jpg"}],
            },
        ),
    )

    # Fresh client sends Maryam's Facebook post link to Tariq!
    assert _post_evo_webhook(
        anon,
        t_instance,
        _evo_upsert_record(
            "EVO_POST_WRONG_AGENT",
            frm="201555999000@s.whatsapp.net",
            push_name="Nadia Client",
            message_obj={
                "extendedTextMessage": {
                    "text": "ممكن تفاصيل الشقة دي؟",
                    "contextInfo": {"externalAdReply": {"sourceUrl": fb_url}},
                }
            },
        ),
    ).status_code == 200

    with app.app_context():
        messaging.process_pending()
        maryam_acc = UserAccount.query.filter_by(account_code=m_code).one()
        fb_row = db.session.get(FacebookPost, "99887766")
        assert fb_row is not None
        assert fb_row.attributed_agent_id == maryam_acc.id
        assert fb_row.property_ref_id == "REF-135"
        assert fb_row.engagement_score == 4

        contact = ClientContact.query.filter_by(phone="201555999000").one()
        assert contact.primary_agent_id == maryam_acc.id
        assert contact.connection_source == "facebook_post"

        msg = Message.query.filter_by(provider_message_id="EVO_POST_WRONG_AGENT").one()
        assert msg.meta.get("cross_agent_warning") is not None
        assert msg.meta["cross_agent_warning"]["owner_agent_code"] == m_code
        assert msg.meta["cross_agent_warning"]["source"] == "facebook_post"
        conv_tariq_id = msg.conversation_id

    # All 3 receive warnings: Maryam, Tariq (chat + notification), and Main Owner
    assert any(e["type"] == "whatsapp.cross_agent_warning" for e in maryam.get("/api/activity").json["items"])
    assert any(e["type"] == "whatsapp.cross_agent_warning" for e in tariq.get("/api/activity").json["items"])
    assert any(e["type"] == "whatsapp.cross_agent_warning" for e in owner.get("/api/activity").json["items"])

    t_chat = tariq.get(f"/api/whatsapp/conversations/{conv_tariq_id}").json
    assert t_chat["conversation"]["cross_agent_warning"]["active"] is True
    assert t_chat["conversation"]["cross_agent_warning"]["owner_agent"]["code"] == m_code


def test_facebook_post_preview_renders_text_and_cached_image_without_property_id(
    app, dev, owner, anon, agent_client, monkeypatch
):
    from app.models import FacebookPost

    brightdata.reset_token_cooldowns()
    monkeypatch.setenv("BRIGHTDATA_TOKENS", "bd-tok-preview-no-id")
    sara, _, instance_name = _provision_evolution_line(dev, agent_client, monkeypatch, username="sara")
    _enable_ai(owner, monkeypatch)

    fake_jpg_1 = b"\xff\xd8\xff\xe0" + b"JPEG_PRIMARY_POST_IMAGE"
    fake_jpg_2 = b"\xff\xd8\xff\xe0" + b"JPEG_GALLERY_SECOND_IMAGE"
    img_url_1 = "https://scontent.example.com/no_id_photo_1.jpg"
    img_url_2 = "https://scontent.example.com/no_id_photo_2.jpg"
    fb_text_img_url = "https://www.facebook.com/share/p/TextAndImageNoPropId/"
    fb_img_only_url = "https://www.facebook.com/share/p/ImageOnlyNoTextNoPropId/"
    arabic_listing_no_id = (
        "شقة للبيع في المعادي تشطيب سوبر لوكس\n"
        "٣ غرف نوم وريسبشن كبير بدون كود عقار"
    )

    monkeypatch.setattr(
        link_analysis,
        "fetch_public_image_bytes",
        lambda url, **kw: (fake_jpg_1, "image/jpeg") if url == img_url_1 else (fake_jpg_2, "image/jpeg"),
    )

    def fake_bd(method, url, **kw):
        items = {it["url"] for it in kw["json"]["input"]}
        out = []
        if fb_text_img_url in items:
            out.append({
                "input": {"url": fb_text_img_url},
                "url": fb_text_img_url,
                "post_id": "5544332211",
                "user_username_raw": "MM Properties",
                "content": arabic_listing_no_id,
                "attachments": [
                    {"type": "photo", "url": img_url_1},
                    {"type": "photo", "url": img_url_2},
                ],
                "likes": 2,
                "num_comments": 0,
                "num_shares": 1,
            })
        if fb_img_only_url in items:
            out.append({
                "input": {"url": fb_img_only_url},
                "url": fb_img_only_url,
                "post_id": "6655443322",
                "content": "",
                "attachments": [{"type": "photo", "url": img_url_1}],
            })
        return BdResp(200, out)

    monkeypatch.setattr(brightdata, "_request", fake_bd)

    assert _post_evo_webhook(
        anon,
        instance_name,
        [
            _evo_upsert_record(
                "EVO_NO_ID_TEXT_IMG",
                frm="201555111222@s.whatsapp.net",
                message_obj={
                    "extendedTextMessage": {
                        "text": "عندكم تفاصيل الإعلان ده؟",
                        "contextInfo": {"externalAdReply": {"sourceUrl": fb_text_img_url}},
                    }
                },
            ),
            _evo_upsert_record(
                "EVO_NO_ID_IMG_ONLY",
                frm="201555111333@s.whatsapp.net",
                message_obj={
                    "extendedTextMessage": {
                        "text": "شوف الصورة دي",
                        "contextInfo": {"externalAdReply": {"sourceUrl": fb_img_only_url}},
                    }
                },
            ),
        ],
    ).status_code == 200

    with app.app_context():
        messaging.process_pending()

        c_text_img = LinkPreviewCache.query.filter_by(url=fb_text_img_url).one()
        assert c_text_img.state == "ready"
        assert c_text_img.property_codes == []
        assert "شقة للبيع في المعادي" in c_text_img.description
        assert c_text_img.image_data == fake_jpg_1
        assert c_text_img.image_mime == "image/jpeg"

        fb1 = db.session.get(FacebookPost, "5544332211")
        assert fb1 is not None
        assert fb1.property_ref_id is None
        assert fb1.raw_post_text == arabic_listing_no_id
        assert fb1.thumbnail_url == img_url_1

        c_img_only = LinkPreviewCache.query.filter_by(url=fb_img_only_url).one()
        assert c_img_only.state == "ready"
        assert c_img_only.property_codes == []
        assert c_img_only.image_data == fake_jpg_1

        conv_1 = Message.query.filter_by(provider_message_id="EVO_NO_ID_TEXT_IMG").one().conversation_id
        conv_2 = Message.query.filter_by(provider_message_id="EVO_NO_ID_IMG_ONLY").one().conversation_id

    # Conversation API exposes preview text + CSP-safe same-origin image URLs even with no property ID
    chat1 = sara.get(f"/api/whatsapp/conversations/{conv_1}").json
    in_msg_1 = [m for m in chat1["messages"] if m["direction"] == "in"][0]
    p1 = in_msg_1["link_previews"][0]
    assert p1["state"] == "ready"
    assert "MM Properties" in p1["title"]
    assert "شقة للبيع في المعادي" in p1["description"]
    assert p1["properties"] == []
    assert p1["image_url"].startswith("/api/whatsapp/conversations/")
    assert p1["facebook_post"]["preview_gallery_urls"] == [
        "/api/whatsapp/facebook-posts/5544332211/image/0",
        "/api/whatsapp/facebook-posts/5544332211/image/1",
    ]

    r_img1 = sara.get(p1["image_url"])
    assert r_img1.status_code == 200
    assert r_img1.data == fake_jpg_1

    r_gal2 = sara.get(p1["facebook_post"]["preview_gallery_urls"][1])
    assert r_gal2.status_code == 200
    assert r_gal2.data == fake_jpg_2

    chat2 = sara.get(f"/api/whatsapp/conversations/{conv_2}").json
    in_msg_2 = [m for m in chat2["messages"] if m["direction"] == "in"][0]
    p2 = in_msg_2["link_previews"][0]
    assert p2["state"] == "ready"
    assert sara.get(p2["image_url"]).data == fake_jpg_1


def test_every_message_scans_property_ids_across_multi_turn_and_plain_text(
    app, dev, owner, anon, agent_client, make_property, monkeypatch
):
    from app.models import CentralProperty, Lead

    sara, s_code, s_instance = _provision_evolution_line(dev, agent_client, monkeypatch, username="sara", phone="01055551111")
    tariq, _, t_instance = _provision_evolution_line(dev, agent_client, monkeypatch, username="tariq", phone="01055552222")
    prop1 = make_property("Scan Flat 1", publish_to=[s_code], city="Cairo", price=2900000)
    prop2 = make_property("Scan Flat 2", publish_to=[s_code], city="Giza", price=3700000)
    _enable_ai(owner, monkeypatch, reply_code=prop1)

    client_jid = "201555444333@s.whatsapp.net"

    # Message 1: plain greeting (no IDs)
    assert _post_evo_webhook(
        anon, s_instance, _evo_upsert_record("EVO_SCAN_1", text="أهلاً بكم", frm=client_jid)
    ).status_code == 200

    # Message 2 (later message, NO URL): CRM property ID + Arabic-digit REF-١٣٥
    assert _post_evo_webhook(
        anon,
        s_instance,
        _evo_upsert_record("EVO_SCAN_2", text=f"عايز تفاصيل {prop1.lower()} و REF-١٣٥", frm=client_jid),
    ).status_code == 200

    # Message 3 (later message, image caption with another CRM property ID)
    assert _post_evo_webhook(
        anon,
        s_instance,
        _evo_upsert_record(
            "EVO_SCAN_3",
            frm=client_jid,
            message_obj={
                "imageMessage": {
                    "mimetype": "image/jpeg",
                    "caption": f"سعر الشقة {prop2} كام؟",
                }
            },
        ),
    ).status_code == 200

    with app.app_context():
        m1 = Message.query.filter_by(provider_message_id="EVO_SCAN_1").one()
        m2 = Message.query.filter_by(provider_message_id="EVO_SCAN_2").one()
        m3 = Message.query.filter_by(provider_message_id="EVO_SCAN_3").one()
        assert "detected_property_ids" not in (m1.meta or {})
        assert set(m2.meta["detected_property_ids"]) == {prop1, "REF-135"}
        assert m3.meta["detected_property_ids"] == [prop2]

        lead = Lead.query.filter_by(conversation_id=m1.conversation_id).one()
        p1_row = CentralProperty.query.filter_by(code=prop1).one()
        assert lead.property_id == p1_row.id
        conv_id = m1.conversation_id

    # Message 4: outbound manual agent message mentioning prop1 via CRM send API
    monkeypatch.setattr(evolution, "send_message", lambda line, phone, text: "EVO_OUT_SCAN_4")
    send_res = sara.post(f"/api/whatsapp/conversations/{conv_id}/messages", {"text": f"تم التحقق من الوحدة {prop1}"})
    assert send_res.status_code == 201
    assert send_res.json["message"]["meta"]["detected_property_ids"] == [prop1]

    # Conversation API exposes per-message property_references & conversation-wide client_properties
    detail = sara.get(f"/api/whatsapp/conversations/{conv_id}").json
    by_pid = {m["provider_id"]: m for m in detail["messages"]}
    assert by_pid["EVO_SCAN_1"]["property_references"] == []
    assert [r["code"] for r in by_pid["EVO_SCAN_2"]["property_references"]] == [prop1]
    assert set(by_pid["EVO_SCAN_2"]["detected_property_ids"]) == {prop1, "REF-135"}
    assert [r["code"] for r in by_pid["EVO_SCAN_3"]["property_references"]] == [prop2]
    assert [r["code"] for r in by_pid["EVO_OUT_SCAN_4"]["property_references"]] == [prop1]
    assert [r["code"] for r in detail["client_properties"]] == [prop1, prop2]

    # Permission boundary check: Tariq (not published to prop1) never sees private details on text-scanned property
    assert _post_evo_webhook(
        anon,
        t_instance,
        _evo_upsert_record("EVO_SCAN_UNAUTH", text=f"Check {prop1}", frm="201555444999@s.whatsapp.net"),
    ).status_code == 200
    with app.app_context():
        t_conv_id = Message.query.filter_by(provider_message_id="EVO_SCAN_UNAUTH").one().conversation_id
        # Also verify AI _linked_property_references scans plain text directly (without needing a URL)
        sara_acc = UserAccount.query.filter_by(account_code=s_code).one()
        m2 = Message.query.filter_by(provider_message_id="EVO_SCAN_2").one()
        ai_refs = ai_mod._linked_property_references(m2, sara_acc)
        assert [r["code"] for r in ai_refs] == [prop1]
    t_detail = tariq.get(f"/api/whatsapp/conversations/{t_conv_id}").json
    assert t_detail["messages"][0]["property_references"] == [
        {"code": prop1, "available": False, "details_available": False}
    ]


def test_context_info_body_with_code_skips_brightdata_and_creates_button_inquiry(
    app, dev, owner, anon, agent_client, make_property, monkeypatch
):
    from app.models import PropertyInquiry

    brightdata.reset_token_cooldowns()
    monkeypatch.setenv("BRIGHTDATA_TOKENS", "bd-tok-should-not-run")
    sara, code, instance_name = _provision_evolution_line(dev, agent_client, monkeypatch, username="sara_ctx")
    prop1 = make_property("Ctx Body Flat", publish_to=[code], city="Cairo", price=3200000)
    prop2 = make_property("Ctx Missing Body Flat", publish_to=[code], city="Giza", price=4100000)
    _enable_ai(owner, monkeypatch, reply_code=prop1)

    fb_has_code = "https://www.facebook.com/share/p/hasCodeInCtx/"
    fb_missing_code = "https://www.facebook.com/share/p/missingCodeInCtx/"

    bd_calls = []

    def fake_bd(method, url, **kw):
        bd_calls.append(kw["json"]["input"])
        return BdResp(
            200,
            [{"input": {"url": fb_missing_code}, "url": fb_missing_code, "content": f"تفاصيل {prop2}", "post_id": "p_miss"}],
        )

    monkeypatch.setattr(brightdata, "_request", fake_bd)

    # 1) contextInfo has body with property code -> MUST skip BrightData completely
    assert _post_evo_webhook(
        anon,
        instance_name,
        _evo_upsert_record(
            "EVO_CTX_BODY_OK",
            frm="201555777001@s.whatsapp.net",
            message_obj={
                "extendedTextMessage": {
                    "text": "ممكن تفاصيل؟",
                    "contextInfo": {
                        "externalAdReply": {
                            "title": "MM Properties",
                            "body": f"شقة للبيع في التجمع {prop1}",
                            "sourceUrl": fb_has_code,
                        }
                    },
                }
            },
        ),
    ).status_code == 200

    # 2) contextInfo has body WITHOUT property code -> MUST call BrightData
    assert _post_evo_webhook(
        anon,
        instance_name,
        _evo_upsert_record(
            "EVO_CTX_BODY_MISSING_CODE",
            frm="201555777002@s.whatsapp.net",
            message_obj={
                "extendedTextMessage": {
                    "text": "ممكن تفاصيل؟",
                    "contextInfo": {
                        "externalAdReply": {
                            "title": "MM Properties",
                            "body": "شقة للبيع في الشيخ زايد بدون كود",
                            "sourceUrl": fb_missing_code,
                        }
                    },
                }
            },
        ),
    ).status_code == 200

    with app.app_context():
        messaging.process_pending()
        assert len(bd_calls) == 1
        assert [it["url"] for it in bd_calls[0]] == [fb_missing_code]

        c1 = LinkPreviewCache.query.filter_by(url=fb_has_code).one()
        assert c1.state == "ready"
        assert c1.property_codes == [prop1]

        inq1 = PropertyInquiry.query.filter_by(property_code=prop1).one()
        assert inq1.source == "facebook_button"

        inq2 = PropertyInquiry.query.filter_by(property_code=prop2).one()
        assert inq2.source == "facebook_button"


def test_brightdata_scrapes_nothing_cancels_overall_without_retry_or_outage(
    app, dev, owner, anon, agent_client, monkeypatch
):
    from app.models import FacebookPost, SystemEvent

    brightdata.reset_token_cooldowns()
    monkeypatch.setenv("BRIGHTDATA_TOKENS", "bd-tok-empty")
    _, _, instance_name = _provision_evolution_line(dev, agent_client, monkeypatch, username="sara_cancel")
    _enable_ai(owner, monkeypatch)

    fb_empty_list = "https://www.facebook.com/share/p/emptyListCancel/"
    fb_empty_content = "https://www.facebook.com/share/p/emptyContentCancel/"

    bd_calls = []

    def fake_bd(method, url, **kw):
        bd_calls.append([it["url"] for it in kw["json"]["input"]])
        return BdResp(200, [{"input": {"url": fb_empty_content}, "url": fb_empty_content, "content": ""}])

    monkeypatch.setattr(brightdata, "_request", fake_bd)

    assert _post_evo_webhook(
        anon,
        instance_name,
        [
            _evo_upsert_record(
                "EVO_CANCEL_1",
                frm="201555888001@s.whatsapp.net",
                message_obj={"extendedTextMessage": {"text": "?", "contextInfo": {"externalAdReply": {"sourceUrl": fb_empty_list}}}},
            ),
            _evo_upsert_record(
                "EVO_CANCEL_2",
                frm="201555888002@s.whatsapp.net",
                message_obj={"extendedTextMessage": {"text": "?", "contextInfo": {"externalAdReply": {"sourceUrl": fb_empty_content}}}},
            ),
        ],
    ).status_code == 200

    with app.app_context():
        messaging.process_pending()
        assert len(bd_calls) == 1

        c1 = LinkPreviewCache.query.filter_by(url=fb_empty_list).one()
        assert c1.state == "failed"
        assert c1.next_attempt_at is None

        c2 = LinkPreviewCache.query.filter_by(url=fb_empty_content).one()
        assert c2.state == "unavailable"
        assert c2.next_attempt_at is None

        assert FacebookPost.query.count() == 0
        assert SystemEvent.query.filter_by(kind="scrape_failed").count() == 0

        # Subsequent process_pending must NOT retry either URL
        link_analysis.process_pending()
        assert len(bd_calls) == 1


def test_outgoing_message_scans_code_and_creates_button_inquiry(
    app, dev, owner, anon, agent_client, make_property, monkeypatch
):
    from app.models import PropertyInquiry

    sara, code, instance_name = _provision_evolution_line(dev, agent_client, monkeypatch, username="sara_out_inq")
    prop1 = make_property("Outbound Apt 1", publish_to=[code], city="Cairo", price=2500000)
    prop2 = make_property("Outbound Apt 2", publish_to=[code], city="Giza", price=3100000)

    client_jid = "201555999111@s.whatsapp.net"
    assert _post_evo_webhook(
        anon, instance_name, _evo_upsert_record("EVO_OUT_INQ_IN", text="أهلاً بكم", frm=client_jid)
    ).status_code == 200

    with app.app_context():
        conv_id = Message.query.filter_by(provider_message_id="EVO_OUT_INQ_IN").one().conversation_id

    # Outgoing message from CRM containing prop1
    monkeypatch.setattr(evolution, "send_message", lambda line, phone, text: "EVO_OUT_INQ_1")
    res = sara.post(f"/api/whatsapp/conversations/{conv_id}/messages", {"text": f"رشحت لحضرتك {prop1}"})
    assert res.status_code == 201

    # Outgoing message from linked phone webhook containing prop2
    assert _post_evo_webhook(
        anon,
        instance_name,
        {
            "key": {"remoteJid": client_jid, "fromMe": True, "id": "EVO_OUT_INQ_2"},
            "messageTimestamp": 1760000100,
            "message": {"conversation": f"وكمان شوف {prop2}"},
        },
    ).status_code == 200

    with app.app_context():
        inq1 = PropertyInquiry.query.filter_by(property_code=prop1).one()
        assert inq1.source == "facebook_button"
        assert inq1.is_replied is True

        inq2 = PropertyInquiry.query.filter_by(property_code=prop2).one()
        assert inq2.source == "facebook_button"
        assert inq2.is_replied is True
