"""Tests for Evolution API integration in the CRM, provider switching, and WhatsApp cost removal."""
from datetime import timedelta

from app.extensions import db
from app.integrations import evolution
from app.models import ClientContact, Conversation, Message, UserAccount, WhatsAppPhoneNumber, utcnow

WA = ["whatsapp.view_assigned", "whatsapp.send"]


def test_switch_between_official_and_evolution_and_remove_cost(app, dev, owner, agent_client, monkeypatch):
    monkeypatch.setenv("WHATSAPP_COST_PER_MESSAGE_USD", "0.05")
    sara, code = agent_client("sara", "sara-pass-1", WA)

    # 1. Default provider is "official"
    ov = dev.call("GET", "/api/dev/overview").json
    assert ov["whatsapp_provider"] == "official"
    assert ov["automation"]["whatsapp_provider"] == "official"

    # Seed a sent message so Official mode has non-zero cost
    with app.app_context():
        agent = UserAccount.query.filter_by(account_code=code).one()
        line = WhatsAppPhoneNumber(agent_id=agent.id, phone_number_id="1234567890", display_number="201020889951", verified_at=utcnow())
        db.session.add(line)
        contact = ClientContact(phone="201112223334", name="Client One")
        db.session.add(contact)
        db.session.flush()
        conv = Conversation(
            number_id=line.id,
            contact_id=contact.id,
            assigned_account_id=agent.id,
            last_message_at=utcnow(),
            last_inbound_at=utcnow() - timedelta(days=3),  # >24h ago
        )
        db.session.add(conv)
        db.session.flush()
        db.session.add(Message(
            conversation_id=conv.id,
            direction="out",
            msg_type="text",
            body="Hello from CRM",
            status="sent",
            source="manual",
            timestamp=utcnow(),
        ))
        db.session.commit()
        conv_id = conv.id

    # Check Owner dashboard & usage in "official" mode -> cost is enabled and > 0
    dash_official = owner.call("GET", "/api/dashboard").json
    assert dash_official["owner"]["whatsapp_provider"] == "official"
    usage_official = owner.call("GET", "/api/whatsapp/usage").json
    assert usage_official["whatsapp_provider"] == "official"
    assert usage_official["cost_enabled"] is True
    assert usage_official["cost_usd"] > 0

    # 2. Switch to Evolution API from Developer settings
    sw = dev.call("PUT", "/api/dev/whatsapp-provider", {
        "provider": "evolution",
        "evolution_base_url": "http://127.0.0.1:8080",
    })
    assert sw.status_code == 200, sw.json
    assert sw.json["whatsapp_provider"] == "evolution"
    assert sw.json["automation"]["whatsapp_provider"] == "evolution"

    # Switching provider emits a trace in Live Log (/api/dev/logs?source=api)
    logs_res = dev.call("GET", "/api/dev/logs?source=api")
    assert logs_res.status_code == 200
    assert any("WhatsApp provider -> evolution" in (e.get("msg") or "") for e in logs_res.json["entries"])

    # 3. Verify WhatsApp cost is removed when Evolution API is active
    dash_evo = owner.call("GET", "/api/dashboard").json
    assert dash_evo["owner"]["whatsapp_provider"] == "evolution"
    assert dash_evo["overview"]["whatsapp_provider"] == "evolution"

    usage_evo = owner.call("GET", "/api/whatsapp/usage").json
    assert usage_evo["whatsapp_provider"] == "evolution"
    assert usage_evo["cost_enabled"] is False
    assert usage_evo["cost_usd"] == 0.0
    assert usage_evo["rates"] == {"text": 0.0, "template": 0.0, "received": 0.0}

    # 4. Verify Evolution API allows free-text replies even when last inbound message was >24h ago
    sent_calls = []
    monkeypatch.setattr(evolution, "send_message", lambda line, phone, text: sent_calls.append((line.display_number, phone, text)) or "evo-msg-999")

    detail = sara.call("GET", f"/api/whatsapp/conversations/{conv_id}").json
    assert detail["conversation"]["window_open"] is True

    send_res = sara.call("POST", f"/api/whatsapp/conversations/{conv_id}/messages", {"text": "Reply via Evolution without 24h restriction"})
    assert send_res.status_code == 201, send_res.json
    assert send_res.json["message"]["status"] == "sent"
    assert sent_calls == [("201020889951", "201112223334", "Reply via Evolution without 24h restriction")]

    # 5. Switch back to Official API
    sw_back = dev.call("PUT", "/api/dev/whatsapp-provider", {"provider": "official"})
    assert sw_back.status_code == 200
    assert sw_back.json["whatsapp_provider"] == "official"


def test_evolution_qr_provision_and_webhook_ingest(app, dev, anon, agent_client, monkeypatch):
    sara, code = agent_client("sara", "sara-pass-1", WA)
    dev.call("PUT", "/api/dev/whatsapp-provider", {"provider": "evolution"})

    # Mock Evolution API HTTP calls
    def fake_request(method, path, cfg=None, json_body=None, params=None, timeout=(5, 25)):
        if path == "/instance/fetchInstances":
            return []
        if path == "/instance/create":
            return {"instance": {"instanceName": json_body["instanceName"]}, "qrcode": {"base64": "data:image/png;base64,FAKEQR=="}}
        if path.startswith("/settings/set/") or path.startswith("/webhook/set/"):
            return {"ok": True}
        if path.startswith("/instance/connectionState/"):
            return {"instance": {"state": "connecting"}}
        if path.startswith("/instance/connect/"):
            return {"base64": "data:image/png;base64,FAKEQR=="}
        return {}

    monkeypatch.setattr(evolution, "_request", fake_request)

    prov = dev.call("POST", f"/api/dev/whatsapp/lines/{code}/evolution/provision", {"phone_number": "01020889951"})
    assert prov.status_code == 200, prov.json
    prov_data = prov.json
    assert prov_data["status"] == "CONNECTING"
    assert prov_data["qr_code"].startswith("data:image/png;base64,")
    instance_name = prov_data["instance_name"]
    assert instance_name

    # Simulate inbound Evolution webhook
    webhook_payload = {
        "event": "messages.upsert",
        "instance": instance_name,
        "data": {
            "key": {
                "remoteJid": "201555666777@s.whatsapp.net",
                "fromMe": False,
                "id": "EVO_INBOUND_1",
            },
            "pushName": "Mostafa Buyer",
            "messageTimestamp": 1760000000,
            "message": {
                "conversation": "عايز شقة في التجمع الخامس",
            },
        },
    }
    wh = anon.http.post("/api/whatsapp/evolution/webhook/messages-upsert", json=webhook_payload)
    assert wh.status_code == 200, wh.get_json()
    wh_data = wh.get_json()
    assert wh_data["ok"] is True
    assert wh_data["ingested"] == 1

    # Verify the conversation and message were created in the CRM for the agent
    convs = sara.call("GET", "/api/whatsapp/conversations").json["conversations"]
    assert any(c["contact"]["phone"] == "201555666777" for c in convs)


def test_evolution_on_demand_media_proxy_downloads_only_when_requested(app, dev, anon, agent_client, monkeypatch):
    sara, code = agent_client("sara", "sara-pass-1", WA)
    dev.call("PUT", "/api/dev/whatsapp-provider", {"provider": "evolution"})

    def fake_request(method, path, cfg=None, json_body=None, params=None, timeout=(5, 25)):
        if path == "/instance/fetchInstances":
            return []
        if path == "/instance/create":
            return {"instance": {"instanceName": json_body["instanceName"]}, "qrcode": {"base64": "data:image/png;base64,FAKEQR=="}}
        if path.startswith("/settings/set/") or path.startswith("/webhook/set/"):
            return {"ok": True}
        if path.startswith("/instance/connectionState/"):
            return {"instance": {"state": "open"}}
        return {}

    monkeypatch.setattr(evolution, "_request", fake_request)
    prov = dev.call("POST", f"/api/dev/whatsapp/lines/{code}/evolution/provision", {"phone_number": "01020889951"}).json
    instance_name = prov["instance_name"]

    download_calls = []

    def fake_download_media(line, key):
        download_calls.append(key)
        return b"\x89PNG\r\n\x1a\n" + b"\x00" * 64, "image/png"

    monkeypatch.setattr(evolution, "download_media", fake_download_media)

    # 1. Receive image webhook -> media must NOT be downloaded during webhook ingestion
    wh = anon.http.post("/api/whatsapp/evolution/webhook/messages-upsert", json={
        "event": "messages.upsert",
        "instance": instance_name,
        "data": {
            "key": {"remoteJid": "201999888777@s.whatsapp.net", "fromMe": False, "id": "EVO_IMG_1"},
            "pushName": "Image Sender",
            "messageTimestamp": 1760000100,
            "message": {
                "imageMessage": {"caption": "Unit layout", "mimetype": "image/png"},
            },
        },
    })
    assert wh.status_code == 200
    assert download_calls == []  # Zero media bytes downloaded during webhook ingestion!

    from app.models import MessageMedia
    with app.app_context():
        m_row = MessageMedia.query.filter_by(media_id="EVO_IMG_1").one()
        assert m_row.status == "stored"
        assert m_row.stored_name == ""
        media_id = m_row.id

    # 2. Device explicitly requests the media -> downloaded on-demand now
    resp = sara.http.get(f"/api/whatsapp/media/{media_id}")
    assert resp.status_code == 200
    assert len(download_calls) == 1
    assert resp.data.startswith(b"\x89PNG")

    # 3. Linked-phone outbound media (fromMe=True) also stays on-demand until requested
    wh_out = anon.http.post("/api/whatsapp/evolution/webhook/messages-upsert", json={
        "event": "messages.upsert",
        "instance": instance_name,
        "data": {
            "key": {"remoteJid": "201999888777@s.whatsapp.net", "fromMe": True, "id": "EVO_OUT_IMG_1"},
            "messageTimestamp": 1760000200,
            "message": {
                "imageMessage": {"caption": "From phone", "mimetype": "image/png"},
            },
        },
    })
    assert wh_out.status_code == 200
    assert len(download_calls) == 1  # still 1 — outbound phone media not eagerly downloaded either

    with app.app_context():
        m_out = MessageMedia.query.filter_by(media_id="EVO_OUT_IMG_1").one()
        assert m_out.status == "stored"
        assert m_out.stored_name == ""
        out_media_id = m_out.id

    resp_out = sara.http.get(f"/api/whatsapp/media/{out_media_id}")
    assert resp_out.status_code == 200
    assert len(download_calls) == 2
    assert resp_out.data.startswith(b"\x89PNG")


def test_evolution_line_setup_state_and_optional_phone_qr(app, dev, owner, anon, agent_client, monkeypatch):
    sara, code = agent_client("sara", "sara-pass-1", WA)

    # Seed an existing Meta-verified line (old verified_at + display_number, no Evolution instance)
    with app.app_context():
        agent = UserAccount.query.filter_by(account_code=code).one()
        line = WhatsAppPhoneNumber(
            agent_id=agent.id,
            phone_number_id="9876543210",
            display_number="+20 100 111 2222",
            verified_at=utcnow(),
        )
        db.session.add(line)
        db.session.commit()

    # In Official mode this line is verified/complete only if secrets exist; switch to Evolution now
    dev.call("PUT", "/api/dev/whatsapp-provider", {"provider": "evolution"})
    line_before = dev.call("GET", f"/api/dev/whatsapp/lines/{code}").json
    assert line_before["provider"] == "evolution"
    assert line_before["evolution_connected"] is False
    assert line_before["complete"] is False  # Must NOT appear connected before scanning Evolution QR!

    def fake_request(method, path, cfg=None, json_body=None, params=None, timeout=(5, 25)):
        if path == "/instance/fetchInstances":
            return []
        if path == "/instance/create":
            return {"instance": {"instanceName": json_body["instanceName"]}, "qrcode": {"base64": "data:image/png;base64,OPTQR=="}}
        if path.startswith("/settings/set/") or path.startswith("/webhook/set/"):
            return {"ok": True}
        if path.startswith("/instance/connectionState/"):
            return {"instance": {"state": "connecting"}}
        if path.startswith("/instance/connect/"):
            return {"base64": "data:image/png;base64,OPTQR=="}
        return {}

    monkeypatch.setattr(evolution, "_request", fake_request)

    # Provisioning works even when Phone Number is left blank ("optional for QR")
    prov = dev.call("POST", f"/api/dev/whatsapp/lines/{code}/evolution/provision", {"phone_number": ""})
    assert prov.status_code == 200, prov.json
    assert prov.json["qr_code"].startswith("data:image/png;base64,")
    assert prov.json["line"]["complete"] is False
    assert prov.json["line"]["evolution_connected"] is False
    instance_name = prov.json["instance_name"]

    # Once Evolution reports CONNECTION_UPDATE state=open, the line becomes complete
    wh = anon.http.post("/api/whatsapp/evolution/webhook/connection-update", json={
        "event": "connection.update",
        "instance": instance_name,
        "data": {"state": "open"},
    })
    assert wh.status_code == 200
    line_after = dev.call("GET", f"/api/dev/whatsapp/lines/{code}").json
    assert line_after["evolution_connected"] is True
    assert line_after["complete"] is True


def test_every_account_gets_instance_and_agent_can_scan_own_qr(app, dev, owner, agent_client, monkeypatch):
    sara, sara_code = agent_client("sara", "sara-pass-1", WA)
    tariq, tariq_code = agent_client("tariq", "tariq-pass-1", WA)

    # Switch to Evolution -> every existing owner & agent immediately gets an Evolution instance
    sw = dev.call("PUT", "/api/dev/whatsapp-provider", {"provider": "evolution"})
    assert sw.status_code == 200

    # Newly created agent while Evolution is active also gets an instance automatically
    mona, mona_code = agent_client("mona", "mona-pass-1", WA)

    lines_resp = dev.call("GET", "/api/dev/whatsapp/lines").json["lines"]
    by_code = {row["agent"]["code"]: row for row in lines_resp}
    for acc_code in (sara_code, tariq_code, mona_code):
        assert acc_code in by_code
        assert by_code[acc_code]["has_line"] is True
        assert by_code[acc_code]["instance_name"] == f"agent_{acc_code.lower()}"
        assert by_code[acc_code]["complete"] is False

    # Agent cannot access developer line list, but CAN view & provision their own QR instance
    assert sara.get("/api/dev/whatsapp/lines").status_code == 403
    my_sara = sara.get("/api/whatsapp/my-line").json
    assert my_sara["instance_name"] == f"agent_{sara_code.lower()}"
    assert my_sara["whatsapp_provider"] == "evolution"
    assert my_sara["evolution_connected"] is False

    my_owner = owner.get("/api/whatsapp/my-line").json
    assert my_owner["instance_name"].startswith("agent_")
    assert dev.get("/api/whatsapp/my-line").status_code == 403

    created_instances = []

    def fake_request(method, path, cfg=None, json_body=None, params=None, timeout=(5, 25)):
        if path == "/instance/fetchInstances":
            return []
        if path == "/instance/create":
            created_instances.append(json_body["instanceName"])
            return {"instance": {"instanceName": json_body["instanceName"]}, "qrcode": {"base64": "data:image/png;base64,AGENTQR=="}}
        if path.startswith("/settings/set/") or path.startswith("/webhook/set/"):
            return {"ok": True}
        if path.startswith("/instance/connectionState/"):
            return {"instance": {"state": "connecting"}}
        if path.startswith("/instance/connect/"):
            return {"base64": "data:image/png;base64,AGENTQR=="}
        if path.startswith("/instance/logout/"):
            return {"ok": True}
        return {}

    monkeypatch.setattr(evolution, "_request", fake_request)

    qr_prov = sara.call("POST", "/api/whatsapp/my-line/evolution/provision", {}).json
    assert qr_prov["qr_code"] == "data:image/png;base64,AGENTQR=="
    assert qr_prov["instance_name"] == f"agent_{sara_code.lower()}"
    assert created_instances == [f"agent_{sara_code.lower()}"]

    qr_poll = sara.get("/api/whatsapp/my-line/evolution/qr").json
    assert qr_poll["qr_code"] == "data:image/png;base64,AGENTQR=="
    assert qr_poll["line"]["agent"]["code"] == sara_code

    out = mona.call("POST", "/api/whatsapp/my-line/evolution/provision", {}).json
    assert out["instance_name"] == f"agent_{mona_code.lower()}"
    assert created_instances[-1] == f"agent_{mona_code.lower()}"


def test_evolution_lid_newsletter_from_me_sync_and_no_connect_storm(app, dev, anon, agent_client, monkeypatch):
    sara, sara_code = agent_client("sara", "sara-pass-1", WA)
    dev.call("PUT", "/api/dev/whatsapp-provider", {"provider": "evolution"})

    connect_calls = []

    def fake_request(method, path, cfg=None, json_body=None, params=None, timeout=(5, 25)):
        if path == "/instance/fetchInstances":
            return [{"name": f"agent_{sara_code.lower()}", "connectionStatus": "connecting", "ownerJid": "201020889951@s.whatsapp.net"}]
        if path.startswith("/instance/connectionState/"):
            return {"instance": {"state": "connecting"}}
        if path.startswith("/instance/connect/"):
            connect_calls.append(path)
            return {"base64": "data:image/png;base64,SHOULD_NOT_BE_CALLED=="}
        return {}

    monkeypatch.setattr(evolution, "_request", fake_request)

    with app.app_context():
        agent = UserAccount.query.filter_by(account_code=sara_code).one()
        line = WhatsAppPhoneNumber.query.filter_by(agent_id=agent.id).one()
        line.verified_at = utcnow()
        db.session.commit()
        instance_name = evolution.get_instance_name(line)

        # Paired instance transiently in 'connecting' must NOT call /instance/connect (prevents 440 conflict:replaced)
        st = evolution.refresh_qr_or_status(line, allow_connect=True)
        assert st["connected"] is False
        assert st["socket_status"] == "RECONNECTING"
        assert connect_calls == []

        # resolve_webhook_url translates loopback URLs to a Docker-reachable alias
        resolved = evolution.resolve_webhook_url("http://127.0.0.1:5000/")
        assert not resolved.startswith("http://127.0.0.1")
        assert resolved.endswith(":5000/api/whatsapp/evolution/webhook")
        assert evolution.resolve_webhook_url("https://crm.example.com/") == "https://crm.example.com/api/whatsapp/evolution/webhook"

    # 1. Newsletter JIDs are ignored
    nl_res = anon.http.post("/api/whatsapp/evolution/webhook", json={
        "event": "messages.upsert",
        "instance": instance_name,
        "data": {
            "key": {"remoteJid": "120363165122526949@newsletter", "fromMe": False, "id": "NL_1"},
            "message": {"conversation": "Channel broadcast"},
        },
    })
    assert nl_res.status_code == 200
    assert nl_res.get_json()["ingested"] == 0
    assert nl_res.get_json()["ignored"] == 1

    # 2. @lid with remoteJidAlt maps cleanly to real phone number, and phone-sent fromMe + duplicate SEND_MESSAGE works cleanly
    lid_in = anon.http.post("/api/whatsapp/evolution/webhook", json={
        "event": "messages.upsert",
        "instance": instance_name,
        "data": {
            "key": {
                "remoteJid": "276403056554133@lid",
                "remoteJidAlt": "201099887766@s.whatsapp.net",
                "fromMe": False,
                "id": "LID_IN_1",
            },
            "pushName": "Nadia Client",
            "messageTimestamp": 1760000100,
            "message": {"conversation": "مساء الخير"},
        },
    })
    assert lid_in.status_code == 200
    assert lid_in.get_json()["ingested"] == 1

    # Phone-sent message + immediate SEND_MESSAGE duplicate webhook must not duplicate or crash
    for ev_name in ("messages.upsert", "send.message"):
        out_wh = anon.http.post("/api/whatsapp/evolution/webhook", json={
            "event": ev_name,
            "instance": instance_name,
            "data": {
                "key": {
                    "remoteJid": "276403056554133@lid",
                    "remoteJidAlt": "201099887766@s.whatsapp.net",
                    "fromMe": True,
                    "id": "PHONE_OUT_1",
                },
                "messageTimestamp": 1760000200,
                "message": {"conversation": "اهلا بحضرتك"},
            },
        })
        assert out_wh.status_code == 200, out_wh.get_json()

    convs = sara.call("GET", "/api/whatsapp/conversations").json["conversations"]
    matched = [c for c in convs if c["contact"]["phone"] == "201099887766"]
    assert len(matched) == 1
    msgs = sara.call("GET", f"/api/whatsapp/conversations/{matched[0]['id']}").json["messages"]
    assert [m["body"] for m in msgs] == ["مساء الخير", "اهلا بحضرتك"]

    # 3. sync_line_messages sorts newest chats first and includes @lid chats when open
    fetched_jids = []

    def fake_sync_request(method, path, cfg=None, json_body=None, params=None, timeout=(5, 25)):
        if path.startswith("/instance/connectionState/"):
            return {"instance": {"state": "open"}}
        if path == f"/chat/findChats/{instance_name}":
            return [
                {"remoteJid": "201000000001@s.whatsapp.net", "updatedAt": "2026-11-10T10:00:00Z"},
                {"remoteJid": "120363000000000001@newsletter", "updatedAt": "2026-11-14T20:00:00Z"},
                {"remoteJid": "99887766554433@lid", "updatedAt": "2026-11-14T19:59:00Z"},
            ]
        if path == f"/chat/findMessages/{instance_name}":
            jid = json_body["where"]["key"]["remoteJid"]
            fetched_jids.append(jid)
            if jid == "99887766554433@lid":
                return [{
                    "key": {"remoteJid": jid, "fromMe": False, "id": "SYNC_LID_1"},
                    "pushName": "Pure LID Lead",
                    "messageTimestamp": 1760000300,
                    "message": {"conversation": "Hello from synced LID"},
                }]
            return []
        return {}

    monkeypatch.setattr(evolution, "_request", fake_sync_request)
    with app.app_context():
        agent = UserAccount.query.filter_by(account_code=sara_code).one()
        line = WhatsAppPhoneNumber.query.filter_by(agent_id=agent.id).one()
        sync_res = evolution.sync_line_messages(line, max_chats=1)
        assert sync_res["connected"] is True
        assert sync_res["ingested"] == 1
        assert fetched_jids == ["99887766554433@lid"]


def test_evolution_media_uses_compact_cdn_pointer_and_skips_legacy_meta(app, dev, anon, agent_client, monkeypatch):
    """On-demand download passes compact CDN pointer even when Evolution DB doesn't store messages."""
    import base64
    from app.integrations.whatsapp import WhatsAppError
    from app.models import MessageMedia

    sara, sara_code = agent_client("sara", "sara-pass-1", WA)
    dev.call("PUT", "/api/dev/whatsapp-provider", {"provider": "evolution"})

    def fake_prov_request(method, path, cfg=None, json_body=None, params=None, timeout=(5, 25)):
        if path == "/instance/fetchInstances":
            return []
        if path == "/instance/create":
            return {"instance": {"instanceName": json_body["instanceName"]}, "qrcode": {"base64": "data:image/png;base64,FAKEQR=="}}
        if path.startswith("/settings/set/") or path.startswith("/webhook/set/"):
            return {"ok": True}
        if path.startswith("/instance/connectionState/"):
            return {"instance": {"state": "open"}}
        return {}

    monkeypatch.setattr(evolution, "_request", fake_prov_request)
    prov = dev.call("POST", f"/api/dev/whatsapp/lines/{sara_code}/evolution/provision", {"phone_number": "01020889951"}).json
    instance_name = prov["instance_name"]

    # 1. Ingest a document + sticker webhook carrying full WhatsApp thumbnails/sidecars/bloat
    wh = anon.http.post("/api/whatsapp/evolution/webhook/messages-upsert", json={
        "event": "messages.upsert",
        "instance": instance_name,
        "data": {
            "key": {"remoteJid": "201112223344@s.whatsapp.net", "fromMe": False, "id": "EVO_PDF_PTR_1"},
            "pushName": "PDF Buyer",
            "messageTimestamp": 1760000400,
            "message": {
                "documentMessage": {
                    "url": "https://mmg.whatsapp.net/v/t62.7119-24/abc123",
                    "directPath": "/v/t62.7119-24/abc123",
                    "mediaKey": "bWVkaWFLZXkxMjM=",
                    "mediaKeyTimestamp": "1760000400",
                    "fileEncSha256": "ZW5jU2hhMjU2",
                    "fileSha256": "ZmlsZVNoYTI1Ng==",
                    "fileLength": "1024",
                    "mimetype": "application/pdf",
                    "fileName": "brochure.pdf",
                    "caption": "Unit brochure",
                    "jpegThumbnail": "A" * 5000,
                    "scansSidecar": "B" * 2000,
                    "contextInfo": {"stanzaId": "CTX_BLOAT"},
                },
            },
        },
    })
    assert wh.status_code == 200, wh.get_json()

    with app.app_context():
        msg = Message.query.filter_by(provider_message_id="EVO_PDF_PTR_1").one()
        ptr = (msg.meta or {}).get("evolution_message") or {}
        doc_ptr = ptr.get("documentMessage") or {}
        assert doc_ptr.get("url") == "https://mmg.whatsapp.net/v/t62.7119-24/abc123"
        assert doc_ptr.get("mediaKey") == "bWVkaWFLZXkxMjM="
        assert doc_ptr.get("fileName") == "brochure.pdf"
        # Thumbnails, sidecars, and contextInfo are stripped to save DB space
        assert "jpegThumbnail" not in doc_ptr
        assert "scansSidecar" not in doc_ptr
        assert "contextInfo" not in doc_ptr
        media_id = MessageMedia.query.filter_by(media_id="EVO_PDF_PTR_1").one().id

    # 2. Simulate Evolution running with DATABASE_SAVE_DATA_NEW_MESSAGE=false & STORE_MESSAGES=false:
    # Evolution rejects key-only lookups with "Message not found", but succeeds when the pointer is present.
    evo_calls = []

    def fake_request(method, path, cfg=None, json_body=None, params=None, timeout=(5, 25)):
        evo_calls.append((method, path, json_body))
        assert path == f"/chat/getBase64FromMediaMessage/{instance_name}"
        payload_msg = (json_body or {}).get("message") or {}
        if not payload_msg.get("message"):
            raise WhatsAppError("not_found", "Message not found")
        doc_inner = payload_msg["message"].get("documentMessage") or {}
        assert doc_inner.get("mediaKey") == "bWVkaWFLZXkxMjM="
        return {
            "base64": base64.b64encode(b"%PDF-1.4\n%compact-pointer-ok\n").decode("ascii"),
            "mimetype": "application/pdf",
        }

    monkeypatch.setattr(evolution, "_request", fake_request)

    r1 = sara.http.get(f"/api/whatsapp/media/{media_id}")
    assert r1.status_code == 200
    assert r1.data.startswith(b"%PDF-1.4")
    assert len(evo_calls) == 1

    # Second fetch hits local disk cache, zero Evolution calls
    r2 = sara.http.get(f"/api/whatsapp/media/{media_id}")
    assert r2.status_code == 200
    assert len(evo_calls) == 1

    # 3. Pre-Evolution legacy Meta message missing local file never queries Evolution API
    with app.app_context():
        agent = UserAccount.query.filter_by(account_code=sara_code).one()
        line = WhatsAppPhoneNumber.query.filter_by(agent_id=agent.id).one()
        contact = ClientContact(phone="201555666777", name="Legacy Lead")
        db.session.add(contact)
        db.session.flush()
        conv = Conversation(contact_id=contact.id, number_id=line.id, assigned_account_id=agent.id)
        db.session.add(conv)
        db.session.flush()
        legacy_msg = Message(
            conversation_id=conv.id,
            direction="in",
            provider_message_id="META_WAMID_LEGACY_1",
            msg_type="document",
            body="Old file",
            sender_phone="201555666777",
            recipient_phone=line.display_number or "",
            meta={},
        )
        db.session.add(legacy_msg)
        db.session.flush()
        legacy_media = MessageMedia(
            message_id=legacy_msg.id,
            media_id="META_MEDIA_ID_999",
            mime="application/pdf",
            filename="old.pdf",
            stored_name="",
            status="stored",
        )
        db.session.add(legacy_media)
        db.session.flush()

        # Also verify Evolution 404 returns clean JSON 404 instead of 500
        missing_msg = Message(
            conversation_id=conv.id,
            direction="in",
            provider_message_id="EVO_EXPIRED_1",
            msg_type="document",
            body="Expired file",
            sender_phone="201555666777",
            recipient_phone=line.display_number or "",
            meta={"provider": "evolution", "evolution_key": {"id": "EVO_EXPIRED_1", "remoteJid": "201555666777@s.whatsapp.net", "fromMe": False}},
        )
        db.session.add(missing_msg)
        db.session.flush()
        missing_media = MessageMedia(
            message_id=missing_msg.id,
            media_id="EVO_EXPIRED_1",
            mime="application/pdf",
            filename="expired.pdf",
            stored_name="",
            status="stored",
        )
        db.session.add(missing_media)
        db.session.commit()
        legacy_id = legacy_media.id
        missing_id = missing_media.id

    r_legacy = sara.http.get(f"/api/whatsapp/media/{legacy_id}")
    assert r_legacy.status_code == 404
    assert r_legacy.get_json()["error"]["message"] == "File not available."
    assert len(evo_calls) == 1  # Evolution was NOT queried for legacy Meta media

    r_missing = sara.http.get(f"/api/whatsapp/media/{missing_id}")
    assert r_missing.status_code == 404
    assert r_missing.get_json()["error"]["message"] == "File not available from Evolution API."
    assert len(evo_calls) == 2


def test_evolution_logout_force_deletes_stuck_or_failed_session(app, dev, agent_client, monkeypatch):
    """Logging out a broken/401 Evolution session must force-delete the remote instance and clear local state."""
    from app import services
    from app.integrations.whatsapp import WhatsAppError
    sara, sara_code = agent_client("sara_lo", "sara-pass-1", WA)
    dev.call("PUT", "/api/dev/whatsapp-provider", {"provider": "evolution"})

    calls = []

    def fake_request(method, path, cfg=None, json_body=None, params=None, timeout=(5, 25)):
        calls.append((method, path))
        if method == "DELETE" and path.startswith("/instance/logout/"):
            raise WhatsAppError("rejected", "Baileys socket broken (401)", status=400)
        if method == "DELETE" and path.startswith("/instance/delete/"):
            return {"status": "SUCCESS"}
        return {}

    monkeypatch.setattr(evolution, "_request", fake_request)

    with app.app_context():
        agent = UserAccount.query.filter_by(account_code=sara_code).one()
        line = WhatsAppPhoneNumber.query.filter_by(agent_id=agent.id).one()
        line.verified_at = utcnow()
        evolution.set_line_connected(line, True)
        services.set_setting(f"wa_line_{line.id}_evo_provisioned", "1")
        db.session.commit()
        inst = evolution.get_instance_name(line)

    res = sara.call("POST", "/api/whatsapp/my-line/evolution/logout", {}).json
    assert res["ok"] is True
    assert res["remote_logout_ok"] is False
    assert res["remote_deleted"] is True
    assert res["line"]["evolution_connected"] is False
    assert res["line"]["provisioned"] is False
    assert ("DELETE", f"/instance/logout/{inst}") in calls
    assert ("DELETE", f"/instance/delete/{inst}") in calls

    # Also verify that if /instance/logout succeeds but Evolution still reports state='open', we still force-delete
    calls.clear()

    def fake_request_still_open(method, path, cfg=None, json_body=None, params=None, timeout=(5, 25)):
        calls.append((method, path))
        if method == "DELETE" and path.startswith("/instance/logout/"):
            return {"status": "SUCCESS"}
        if method == "GET" and path.startswith("/instance/connectionState/"):
            return {"instance": {"state": "open"}}
        if method == "DELETE" and path.startswith("/instance/delete/"):
            return {"status": "SUCCESS"}
        return {}

    monkeypatch.setattr(evolution, "_request", fake_request_still_open)
    res2 = sara.call("POST", "/api/whatsapp/my-line/evolution/logout", {}).json
    assert res2["ok"] is True
    assert res2["remote_logout_ok"] is True
    assert res2["remote_deleted"] is True
    assert ("DELETE", f"/instance/delete/{inst}") in calls


def test_developer_overview_uses_docker_reachable_evolution_webhook_url(app, dev):
    ov = dev.call("GET", "/api/dev/overview").json
    wh = ov["evolution"]["webhook_url"]
    assert wh.endswith("/api/whatsapp/evolution/webhook")
    assert not wh.startswith("http://localhost/")
    assert not wh.startswith("http://127.0.0.1/")
    with app.app_context():
        assert wh == evolution.resolve_webhook_url("http://localhost/")


def test_provision_wipes_stale_401_remote_instance_and_recreates(app, dev, agent_client, monkeypatch):
    sara, sara_code = agent_client("sara_401", "sara-pass-1", WA)
    dev.call("PUT", "/api/dev/whatsapp-provider", {"provider": "evolution"})

    calls = []
    deleted = False

    def fake_request(method, path, cfg=None, json_body=None, params=None, timeout=(5, 25)):
        nonlocal deleted
        calls.append((method, path))
        if method == "GET" and path == "/instance/fetchInstances":
            if deleted:
                return []
            return [{
                "name": f"agent_{sara_code.lower()}",
                "connectionStatus": "connecting",
                "disconnectionReasonCode": 401,
            }]
        if method == "DELETE" and path == f"/instance/delete/agent_{sara_code.lower()}":
            deleted = True
            return {"status": "SUCCESS"}
        if method == "POST" and path == "/instance/create":
            return {
                "instance": {"instanceName": json_body["instanceName"]},
                "qrcode": {"base64": "data:image/png;base64,FRESHQR=="},
            }
        return {}

    monkeypatch.setattr(evolution, "_request", fake_request)
    res = sara.call("POST", "/api/whatsapp/my-line/evolution/provision", {})
    assert res.status_code == 200, res.json
    assert res.json["qr_code"] == "data:image/png;base64,FRESHQR=="
    assert ("DELETE", f"/instance/delete/agent_{sara_code.lower()}") in calls
    assert ("POST", "/instance/create") in calls


def test_qr_limit_webhook_and_force_refresh_restarts_exhausted_session(app, dev, anon, agent_client, monkeypatch):
    sara, sara_code = agent_client("sara_qlim", "sara-pass-1", WA)
    dev.call("PUT", "/api/dev/whatsapp-provider", {"provider": "evolution"})
    inst_name = f"agent_{sara_code.lower()}"

    with app.app_context():
        agent = UserAccount.query.filter_by(account_code=sara_code).one()
        line = evolution.ensure_line_for_account(agent)
        evolution.services.set_setting(f"wa_line_{line.id}_qr", "data:image/png;base64,OLDQR==")
        evolution.services.set_setting(f"wa_line_{line.id}_qr_at", "100")
        db.session.commit()
        line_id = line.id

    # 1. QRCODE_UPDATED limit-reached payload clears stale QR and marks refused_428
    wh = anon.http.post("/api/whatsapp/evolution/webhook", json={
        "event": "qrcode.updated",
        "instance": inst_name,
        "data": {"message": "QR code limit reached, please login again", "statusCode": 500},
    })
    assert wh.status_code == 200
    with app.app_context():
        assert evolution.services.get_setting(f"wa_line_{line_id}_qr") is None
        assert evolution.get_line_health(db.session.get(WhatsAppPhoneNumber, line_id))["state"] == "refused_428"

    # 2. Manual refresh (?refresh=1) when /instance/connect returns empty QR restarts once and retrieves fresh QR
    calls = []
    restarted = False

    def fake_request(method, path, cfg=None, json_body=None, params=None, timeout=(5, 25)):
        nonlocal restarted
        calls.append((method, path))
        if method == "GET" and path == f"/instance/connectionState/{inst_name}":
            return {"instance": {"state": "close"}}
        if method == "GET" and path == "/instance/fetchInstances":
            return [{"name": inst_name, "connectionStatus": "close"}]
        if method == "POST" and path == f"/instance/restart/{inst_name}":
            restarted = True
            return {"instance": {"state": "connecting"}}
        if method == "GET" and path == f"/instance/connect/{inst_name}":
            return {"base64": "data:image/png;base64,RESTARTQR=="} if restarted else {"count": 0}
        return {}

    monkeypatch.setattr(evolution, "_request", fake_request)
    res = sara.get("/api/whatsapp/my-line/evolution/qr?refresh=1")
    assert res.status_code == 200
    assert res.json["qr_code"] == "data:image/png;base64,RESTARTQR=="
    assert ("POST", f"/instance/restart/{inst_name}") in calls


def test_delete_agent_deactivates_and_cleans_evolution_instance(app, owner, dev, agent_client, monkeypatch):
    _, sara_code = agent_client("sara_del", "sara-pass-1", WA)
    dev.call("PUT", "/api/dev/whatsapp-provider", {"provider": "evolution"})
    inst_name = f"agent_{sara_code.lower()}"

    calls = []

    def fake_request(method, path, cfg=None, json_body=None, params=None, timeout=(5, 25)):
        calls.append((method, path))
        if method == "GET" and path == "/instance/fetchInstances":
            return []
        if method == "DELETE":
            return {"status": "SUCCESS"}
        return {}

    monkeypatch.setattr(evolution, "_request", fake_request)
    res = owner.call("DELETE", f"/api/accounts/{sara_code}")
    assert res.status_code == 200
    assert ("DELETE", f"/instance/delete/{inst_name}") in calls
    with app.app_context():
        agent = UserAccount.query.filter_by(account_code=sara_code).one()
        line = WhatsAppPhoneNumber.query.filter_by(agent_id=agent.id).one()
        assert line.active is False


def test_evolution_extract_error_sanitizes_minified_prisma_dump():
    raw_prisma_dump = (
        "Invalid `this.prismaRepository.integrationSession.findFirst()` invocation in "
        "/evolution/dist/main.js:316:62880\n"
        + ("async baileysOnWhatsapp(e){return await this.client.onWhatsApp(e)}" * 40)
        + "\nForeign key constraint violated on the constraint: `Webhook_instanceId_fkey`"
    )
    msg, boom = evolution._extract_error_message({"response": {"message": [raw_prisma_dump]}}, 400)
    assert boom is None
    assert "Webhook_instanceId_fkey" in msg
    assert "/evolution/dist/main.js" not in msg
    assert "baileysOnWhatsapp" not in msg


def test_evolution_provision_retries_http_400_webhook_fk_race_and_sanitizes_exhaustion(app, dev, agent_client, monkeypatch):
    sara, sara_code = agent_client("sara_fk_race", "sara-pass-1", WA)
    dev.call("PUT", "/api/dev/whatsapp-provider", {"provider": "evolution"})
    monkeypatch.setattr(evolution.time, "sleep", lambda _s: None)

    # 1. HTTP 400 with Webhook_instanceId_fkey on first 2 attempts succeeds on 3rd attempt
    attempts = {"create": 0}

    def fake_request_recovers(method, path, cfg=None, json_body=None, params=None, timeout=(5, 25)):
        if method == "GET" and path == "/instance/fetchInstances":
            return []
        if method == "POST" and path == "/instance/create":
            attempts["create"] += 1
            if attempts["create"] <= 2:
                raise evolution.WhatsAppError(
                    "temporary",
                    "Foreign key constraint violated on the constraint: `Webhook_instanceId_fkey`",
                    status=400,
                    code="evolution_prisma_race",
                )
            return {"qrcode": {"base64": "data:image/png;base64,RECOVEREDQR=="}}
        return {}

    monkeypatch.setattr(evolution, "_request", fake_request_recovers)
    res = sara.call("POST", "/api/whatsapp/my-line/evolution/provision", {})
    assert res.status_code == 200
    assert attempts["create"] == 3
    assert res.json["qr_code"] == "data:image/png;base64,RECOVEREDQR=="

    # 2. If all retries still hit the Prisma FK race, return clean 502 temporary error (no Prisma/JS leak)
    attempts["create"] = 0

    def fake_request_always_fails(method, path, cfg=None, json_body=None, params=None, timeout=(5, 25)):
        if method == "GET" and path == "/instance/fetchInstances":
            return []
        if method == "POST" and path == "/instance/create":
            attempts["create"] += 1
            raise evolution.WhatsAppError(
                "temporary",
                "Foreign key constraint violated on the constraint: `Webhook_instanceId_fkey`",
                status=400,
                code="evolution_prisma_race",
            )
        return {}

    monkeypatch.setattr(evolution, "_request", fake_request_always_fails)
    res2 = sara.call("POST", "/api/whatsapp/my-line/evolution/provision", {})
    assert res2.status_code == 502
    assert attempts["create"] == 4
    err_msg = res2.json.get("error", {}).get("message", "")
    assert "resetting" in err_msg.lower()
    assert "Webhook_instanceId_fkey" not in err_msg
    assert "prismaRepository" not in err_msg


def test_resolve_webhook_url_ignores_cloudflare_tunnel_when_evolution_is_local(app):
    """Local Docker Evolution must receive the local Docker-bridge webhook URL even when accessed via Cloudflare tunnel."""
    with app.app_context():
        local_cfg = {
            "base_url": "http://127.0.0.1:8080",
            "api_key": "k",
            "webhook_secret": "s",
            "webhook_url": "http://172.18.0.1:5000/api/whatsapp/evolution/webhook",
        }
        resolved = evolution.resolve_webhook_url("http://garbage-hood-coming-cgi.trycloudflare.com/", cfg=local_cfg)
        assert resolved == "http://172.18.0.1:5000/api/whatsapp/evolution/webhook"
        assert "trycloudflare.com" not in resolved
        resolved_https = evolution.resolve_webhook_url("https://garbage-hood-coming-cgi.trycloudflare.com/", cfg=local_cfg)
        assert resolved_https == "http://172.18.0.1:5000/api/whatsapp/evolution/webhook"

        # Remote Evolution API server still uses the external request host URL.
        remote_cfg = dict(local_cfg, base_url="https://evo.example.com")
        resolved_remote = evolution.resolve_webhook_url("https://crm.example.com/", cfg=remote_cfg)
        assert resolved_remote == "https://crm.example.com/api/whatsapp/evolution/webhook"


def test_evolution_logout_always_deletes_remote_instance_even_when_logout_succeeds(app, dev, agent_client, monkeypatch):
    """Logout must always delete the remote Evolution instance so credentials cannot revive as OPEN."""
    sara, sara_code = agent_client("sara_clean_lo", "sara-pass-1", WA)
    dev.call("PUT", "/api/dev/whatsapp-provider", {"provider": "evolution"})

    calls = []
    deleted = False

    def fake_request(method, path, cfg=None, json_body=None, params=None, timeout=(5, 25)):
        nonlocal deleted
        calls.append((method, path))
        if method == "DELETE" and path.startswith("/instance/logout/"):
            return {"status": "SUCCESS"}
        if method == "DELETE" and path.startswith("/instance/delete/"):
            deleted = True
            return {"status": "SUCCESS"}
        if method == "GET" and path == "/instance/fetchInstances":
            return [] if deleted else [{"name": f"agent_{sara_code.lower()}", "connectionStatus": "close"}]
        return {}

    monkeypatch.setattr(evolution, "_request", fake_request)
    res = sara.call("POST", "/api/whatsapp/my-line/evolution/logout", {}).json
    inst = f"agent_{sara_code.lower()}"
    assert res["ok"] is True
    assert res["remote_logout_ok"] is True
    assert res["remote_deleted"] is True
    assert ("DELETE", f"/instance/logout/{inst}") in calls
    assert ("DELETE", f"/instance/delete/{inst}") in calls


def test_evolution_my_line_live_reconciles_connection_state_across_devices(app, dev, agent_client, monkeypatch):
    """GET /api/whatsapp/my-line?live=1 reconciles stale DB flags with live Evolution state in both directions."""
    sara, sara_code = agent_client("sara_live_sync", "sara-pass-1", WA)
    dev.call("PUT", "/api/dev/whatsapp-provider", {"provider": "evolution"})
    inst = f"agent_{sara_code.lower()}"
    remote_state = {"items": [{"name": inst, "connectionStatus": "open", "ownerJid": "201042678765@s.whatsapp.net"}]}

    def fake_request(method, path, cfg=None, json_body=None, params=None, timeout=(5, 25)):
        if method == "GET" and path == "/instance/fetchInstances":
            return list(remote_state["items"])
        return {}

    monkeypatch.setattr(evolution, "_request", fake_request)

    # DB starts False, Evolution is OPEN -> live check reconciles DB to True + updates display number
    r1 = sara.get("/api/whatsapp/my-line?live=1").json
    assert r1["evolution_connected"] is True
    assert r1["display_number"] == "+201042678765"

    # Remote session disconnects / is removed -> live check reconciles DB back to False
    remote_state["items"] = []
    r2 = sara.get("/api/whatsapp/my-line?live=1").json
    assert r2["evolution_connected"] is False
    assert r2["provisioned"] is False








