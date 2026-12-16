"""Tests for forever line-connected WhatsApp chat storage with Evolution API as stateless transport."""
from datetime import timedelta

from app import messaging as ms
from app.extensions import db
from app.integrations import evolution
from app.integrations.whatsapp import WhatsAppError
from app.models import (
    ClientContact,
    Conversation,
    EvolutionWebhookEvent,
    MaintenanceRun,
    Message,
    MessageMedia,
    UserAccount,
    WhatsAppPhoneNumber,
    utcnow,
)

WA = ["whatsapp.view_assigned", "whatsapp.send"]


def _setup_evolution_line(dev, app, code):
    dev.call("PUT", "/api/dev/whatsapp-provider", {"provider": "evolution"})
    with app.app_context():
        agent = UserAccount.query.filter_by(account_code=code).one()
        line = WhatsAppPhoneNumber.query.filter_by(agent_id=agent.id).one()
        inst = evolution.get_instance_name(line)
        return line.id, inst


def test_scoped_provider_message_id_preserves_cross_line_copies(app, dev, anon, agent_client):
    """Two CRM account lines messaging each other both keep their own permanent copy despite shared wa_id."""
    sara, sara_code = agent_client("sara", "sara-pass-1", WA)
    tariq, tariq_code = agent_client("tariq", "tariq-pass-1", WA)
    sara_line_id, sara_inst = _setup_evolution_line(dev, app, sara_code)
    tariq_line_id, tariq_inst = _setup_evolution_line(dev, app, tariq_code)

    shared_id = "SHARED_STANZA_ID_999"
    r1 = anon.http.post(
        "/api/whatsapp/evolution/webhook",
        json={
            "event": "send.message",
            "instance": sara_inst,
            "data": {
                "key": {"remoteJid": "201022223333@s.whatsapp.net", "fromMe": True, "id": shared_id},
                "messageTimestamp": 1760000100,
                "message": {"conversation": "Internal line-to-line ping"},
            },
        },
    )
    assert r1.status_code == 200 and r1.json["messages"] == 1

    r2 = anon.http.post(
        "/api/whatsapp/evolution/webhook",
        json={
            "event": "messages.upsert",
            "instance": tariq_inst,
            "data": {
                "key": {"remoteJid": "201011112222@s.whatsapp.net", "fromMe": False, "id": shared_id},
                "pushName": "Sara Line",
                "messageTimestamp": 1760000101,
                "message": {"conversation": "Internal line-to-line ping"},
            },
        },
    )
    assert r2.status_code == 200 and r2.json["messages"] == 1

    # Duplicate delivery to the SAME line's conversation is still deduplicated cleanly
    r2_dup = anon.http.post(
        "/api/whatsapp/evolution/webhook",
        json={
            "event": "messages.upsert",
            "instance": tariq_inst,
            "data": {
                "key": {"remoteJid": "201011112222@s.whatsapp.net", "fromMe": False, "id": shared_id},
                "pushName": "Sara Line",
                "messageTimestamp": 1760000101,
                "message": {"conversation": "Internal line-to-line ping"},
            },
        },
    )
    assert r2_dup.status_code == 200 and r2_dup.json["duplicates"] == 1

    with app.app_context():
        rows = (
            db.session.query(Message, Conversation)
            .join(Conversation, Conversation.id == Message.conversation_id)
            .filter(Message.provider_message_id == shared_id)
            .all()
        )
        by_line = {conv.number_id: msg for msg, conv in rows}
        assert len(by_line) == 2
        assert by_line[sara_line_id].direction == "out"
        assert by_line[tariq_line_id].direction == "in"


def test_evolution_webhook_secret_enforcement(app, dev, anon, agent_client):
    """Configured non-placeholder webhook secrets reject forged requests with 401 and accept valid headers."""
    from app import secrets_store as vault

    _, sara_code = agent_client("sara", "sara-pass-1", WA)
    _, inst = _setup_evolution_line(dev, app, sara_code)

    with app.app_context():
        vault.set_secret("evolution_webhook_secret", "super-secret-hmac-token-42")
        db.session.commit()

    payload = {
        "event": "messages.upsert",
        "instance": inst,
        "data": {
            "key": {"remoteJid": "201044445555@s.whatsapp.net", "fromMe": False, "id": "AUTH_MSG_1"},
            "messageTimestamp": 1760000200,
            "message": {"conversation": "Authorized message"},
        },
    }

    bad_no_hdr = anon.http.post("/api/whatsapp/evolution/webhook", json=payload)
    assert bad_no_hdr.status_code == 401

    bad_wrong = anon.http.post(
        "/api/whatsapp/evolution/webhook",
        json=payload,
        headers={"x-webhook-secret": "wrong-secret"},
    )
    assert bad_wrong.status_code == 401

    good = anon.http.post(
        "/api/whatsapp/evolution/webhook",
        json=payload,
        headers={"x-webhook-secret": "super-secret-hmac-token-42"},
    )
    assert good.status_code == 200
    assert good.json["messages"] == 1


def test_messages_set_ingests_full_history_without_100_cap(app, dev, anon, agent_client):
    """Initial MESSAGES_SET history sync must ingest >100 messages without dropping older history."""
    _, sara_code = agent_client("sara", "sara-pass-1", WA)
    line_id, inst = _setup_evolution_line(dev, app, sara_code)

    records = [
        {
            "key": {
                "remoteJid": f"20109900{idx:04d}@s.whatsapp.net",
                "fromMe": idx % 2 == 0,
                "id": f"HIST_MSG_{idx}",
            },
            "pushName": f"Client {idx}",
            "messageTimestamp": 1760000000 + idx,
            "message": {"conversation": f"Archived history #{idx}"},
        }
        for idx in range(145)
    ]

    r = anon.http.post(
        "/api/whatsapp/evolution/webhook/messages-set",
        json={"event": "messages.set", "instance": inst, "data": {"messages": records}},
    )
    assert r.status_code == 200
    assert r.json["ingested"] == 145

    with app.app_context():
        total = (
            Message.query.join(Conversation, Conversation.id == Message.conversation_id)
            .filter(Conversation.number_id == line_id)
            .count()
        )
        assert total == 145


def test_edits_and_whatsapp_deletes_preserve_forever_audit_trail(app, dev, anon, agent_client):
    """WhatsApp edits preserve edit_history and WhatsApp deletes mark soft-audit metadata without removing rows."""
    sara, sara_code = agent_client("sara", "sara-pass-1", WA)
    _, inst = _setup_evolution_line(dev, app, sara_code)

    r_init = anon.http.post(
        "/api/whatsapp/evolution/webhook",
        json={
            "event": "messages.upsert",
            "instance": inst,
            "data": [
                {
                    "key": {"remoteJid": "201055556666@s.whatsapp.net", "fromMe": False, "id": "EDIT_ME_1"},
                    "pushName": "Buyer One",
                    "messageTimestamp": 1760001000,
                    "message": {"conversation": "Offer 2.5M EGP"},
                },
                {
                    "key": {"remoteJid": "201055556666@s.whatsapp.net", "fromMe": False, "id": "REVOKE_ME_1"},
                    "pushName": "Buyer One",
                    "messageTimestamp": 1760001005,
                    "message": {"conversation": "Secret retracted message"},
                },
            ],
        },
    )
    assert r_init.status_code == 200 and r_init.json["messages"] == 2

    # 1. Protocol message edit (type=14 MESSAGE_EDIT)
    r_edit1 = anon.http.post(
        "/api/whatsapp/evolution/webhook",
        json={
            "event": "messages.upsert",
            "instance": inst,
            "data": {
                "key": {"remoteJid": "201055556666@s.whatsapp.net", "fromMe": False, "id": "PROTO_EDIT_WRAP"},
                "message": {
                    "protocolMessage": {
                        "type": 14,
                        "key": {"remoteJid": "201055556666@s.whatsapp.net", "fromMe": False, "id": "EDIT_ME_1"},
                        "editedMessage": {"conversation": "Offer 2.8M EGP"},
                        "timestampMs": 1760001020000,
                    }
                },
            },
        },
    )
    assert r_edit1.status_code == 200 and r_edit1.json["edited"] == 1

    # 2. Second edit delivered via direct editedMessage wrapper
    r_edit2 = anon.http.post(
        "/api/whatsapp/evolution/webhook",
        json={
            "event": "messages.upsert",
            "instance": inst,
            "data": {
                "key": {"remoteJid": "201055556666@s.whatsapp.net", "fromMe": False, "id": "EDIT_ME_1"},
                "messageTimestamp": 1760001030,
                "message": {"editedMessage": {"message": {"conversation": "Offer 3.0M EGP"}}},
            },
        },
    )
    assert r_edit2.status_code == 200 and r_edit2.json["edited"] == 1

    # 3. WhatsApp delete event (MESSAGES_DELETE) preserves original message forever
    r_del = anon.http.post(
        "/api/whatsapp/evolution/webhook",
        json={
            "event": "messages.delete",
            "instance": inst,
            "data": {"id": "REVOKE_ME_1", "remoteJid": "201055556666@s.whatsapp.net", "fromMe": False},
        },
    )
    assert r_del.status_code == 200 and r_del.json["revoked"] == 1

    convs = sara.get("/api/whatsapp/conversations").json["conversations"]
    cid = convs[0]["id"]
    msgs = {m["provider_id"]: m for m in sara.get(f"/api/whatsapp/conversations/{cid}").json["messages"]}

    edited = msgs["EDIT_ME_1"]
    assert edited["body"] == "Offer 3.0M EGP"
    assert edited["meta"]["edited"] is True
    assert [h["body"] for h in edited["meta"]["edit_history"]] == ["Offer 2.5M EGP", "Offer 2.8M EGP"]

    revoked = msgs["REVOKE_ME_1"]
    assert revoked["body"] == "Secret retracted message"
    assert revoked["meta"]["deleted_on_whatsapp"] is True
    assert revoked["meta"]["deleted_on_whatsapp_at"]


def test_durable_webhook_ledger_captures_failures_and_worker_replays(app, dev, anon, agent_client, monkeypatch):
    """Failed webhook processing persists to evolution_webhook_events and replays cleanly via worker/dev endpoint."""
    _, sara_code = agent_client("sara", "sara-pass-1", WA)
    _, inst = _setup_evolution_line(dev, app, sara_code)

    orig_dispatch = evolution._dispatch_webhook_payload

    def boom_once(*args, **kwargs):
        raise RuntimeError("Transient DB deadlock simulation")

    monkeypatch.setattr(evolution, "_dispatch_webhook_payload", boom_once)

    res = anon.http.post(
        "/api/whatsapp/evolution/webhook",
        json={
            "event": "messages.upsert",
            "instance": inst,
            "data": {
                "key": {"remoteJid": "201077778888@s.whatsapp.net", "fromMe": False, "id": "RETRY_MSG_1"},
                "messageTimestamp": 1760002000,
                "message": {"conversation": "Do not lose me"},
            },
        },
    )
    assert res.status_code == 202
    assert res.json["queued_retry"] is True
    ev_id = res.json["event_id"]

    with app.app_context():
        ev = db.session.get(EvolutionWebhookEvent, ev_id)
        assert ev is not None
        assert ev.status == "failed"
        assert ev.attempts == 1
        assert "Transient DB deadlock" in ev.error
        assert Message.query.filter_by(provider_message_id="RETRY_MSG_1").first() is None

    monkeypatch.setattr(evolution, "_dispatch_webhook_payload", orig_dispatch)
    rec = dev.post("/api/dev/evolution/retry-failed", {"webhook_limit": 10, "media_limit": 0})
    assert rec.status_code == 200
    assert rec.json["webhooks"]["succeeded"] == 1

    with app.app_context():
        ev = db.session.get(EvolutionWebhookEvent, ev_id)
        assert ev.status == "done"
        msg = Message.query.filter_by(provider_message_id="RETRY_MSG_1").one()
        assert msg.body == "Do not lose me"


def test_background_media_archiver_saves_forever_and_skips_expired(app, dev, anon, agent_client, monkeypatch):
    """archive_pending_media stores Evolution attachments locally before WhatsApp CDN URLs expire and skips legacy Meta."""
    _, sara_code = agent_client("sara", "sara-pass-1", WA)
    line_id, inst = _setup_evolution_line(dev, app, sara_code)

    # Disable automatic lifecycle jobs if not active, ensure archive works cleanly
    calls = []

    def fake_download_media(line, key, raw_message=None):
        calls.append(key["id"])
        if key["id"] == "EVO_EXPIRED_BG":
            raise WhatsAppError("not_found", "HTTP 410 Gone: media expired")
        return b"\x89PNG\r\n\x1a\n" + b"\x00" * 64, "image/png"

    monkeypatch.setattr(evolution, "download_media", fake_download_media)

    anon.http.post(
        "/api/whatsapp/evolution/webhook",
        json={
            "event": "messages.upsert",
            "instance": inst,
            "data": [
                {
                    "key": {"remoteJid": "201033334444@s.whatsapp.net", "fromMe": False, "id": "EVO_ARCH_OK"},
                    "messageTimestamp": 1760003000,
                    "message": {"imageMessage": {"caption": "Floor plan", "mimetype": "image/png"}},
                },
                {
                    "key": {"remoteJid": "201033334444@s.whatsapp.net", "fromMe": False, "id": "EVO_EXPIRED_BG"},
                    "messageTimestamp": 1760003001,
                    "message": {"imageMessage": {"caption": "Old CDN link", "mimetype": "image/png"}},
                },
            ],
        },
    )
    assert calls == []

    with app.app_context():
        line = db.session.get(WhatsAppPhoneNumber, line_id)
        contact = ClientContact.query.first()
        conv = Conversation.query.filter_by(contact_id=contact.id, number_id=line.id).one()
        meta_msg = Message(
            conversation_id=conv.id,
            direction="in",
            provider_message_id="META_LEGACY_BG_1",
            msg_type="image",
            body="Legacy Meta image",
            sender_phone=contact.phone,
            recipient_phone="",
            meta={},
        )
        db.session.add(meta_msg)
        db.session.flush()
        db.session.add(
            MessageMedia(
                message_id=meta_msg.id,
                media_id="META_LEGACY_BG_1",
                mime="image/png",
                stored_name="",
                status="stored",
            )
        )
        db.session.commit()

        arch = evolution.archive_pending_media(limit=10)
        assert arch["archived"] == 1
        assert arch["expired"] == 1
        assert set(calls) == {"EVO_ARCH_OK", "EVO_EXPIRED_BG"}

        ok_row = MessageMedia.query.filter_by(media_id="EVO_ARCH_OK").one()
        assert ok_row.stored_name
        assert (ms.media_dir() / ok_row.stored_name).is_file()
        assert ok_row.sha256

        exp_msg = Message.query.filter_by(provider_message_id="EVO_EXPIRED_BG").one()
        assert exp_msg.meta["evolution_media_archive_state"] == "expired"

        # Second pass does ZERO downloads (archived + expired are skipped, legacy Meta untouched)
        calls.clear()
        arch2 = evolution.archive_pending_media(limit=10)
        assert arch2["checked"] == 0
        assert calls == []


def test_relink_and_disconnect_matrix_preserves_line_chats_forever(app, dev, anon, agent_client, monkeypatch):
    """440 conflict pauses reconnects, 401/instance relink preserves all conversations and routes old instance webhooks."""
    _, sara_code = agent_client("sara", "sara-pass-1", WA)
    line_id, old_inst = _setup_evolution_line(dev, app, sara_code)

    anon.http.post(
        "/api/whatsapp/evolution/webhook",
        json={
            "event": "messages.upsert",
            "instance": old_inst,
            "data": {
                "key": {"remoteJid": "201088889999@s.whatsapp.net", "fromMe": False, "id": "BEFORE_RELINK_1"},
                "pushName": "Longterm Client",
                "messageTimestamp": 1760004000,
                "message": {"conversation": "Original message on line"},
            },
        },
    )

    # Simulate 440 conflict disconnect
    c440 = anon.http.post(
        "/api/whatsapp/evolution/webhook",
        json={"event": "connection.update", "instance": old_inst, "data": {"state": "close", "statusReason": 440}},
    )
    assert c440.status_code == 200

    connect_calls = []

    def fake_req(method, path, cfg=None, json_body=None, params=None, timeout=(5, 25)):
        if path.startswith("/instance/connect/"):
            connect_calls.append(path)
        if path.startswith("/instance/connectionState/"):
            return {"instance": {"state": "close"}}
        if path == f"/instance/fetchInstances":
            return [{"name": old_inst, "connectionStatus": "close", "disconnectionReasonCode": 440}]
        return {}

    monkeypatch.setattr(evolution, "_request", fake_req)

    with app.app_context():
        line = db.session.get(WhatsAppPhoneNumber, line_id)
        evolution.refresh_qr_or_status(line, allow_connect=True, force_connect=False)
        assert connect_calls == []  # 440 circuit-breaker blocked reconnect loop
        assert evolution.get_line_health(line)["state"] == "conflict_440"

        # Relink line to a new SIM/instance name
        evolution.set_instance_name(line, f"{old_inst}_v2")
        db.session.commit()

    # Delayed webhook for OLD instance name STILL resolves back to the SAME account line and conversation
    delayed = anon.http.post(
        "/api/whatsapp/evolution/webhook",
        json={
            "event": "messages.upsert",
            "instance": old_inst,
            "data": {
                "key": {"remoteJid": "201088889999@s.whatsapp.net", "fromMe": False, "id": "DELAYED_OLD_INST_2"},
                "messageTimestamp": 1760004100,
                "message": {"conversation": "Delayed webhook on old instance"},
            },
        },
    )
    assert delayed.status_code == 200 and delayed.json["messages"] == 1

    # New instance delivers new message into the SAME permanent conversation
    new_inst_msg = anon.http.post(
        "/api/whatsapp/evolution/webhook",
        json={
            "event": "messages.upsert",
            "instance": f"{old_inst}_v2",
            "data": {
                "key": {"remoteJid": "201088889999@s.whatsapp.net", "fromMe": False, "id": "AFTER_RELINK_3"},
                "messageTimestamp": 1760004200,
                "message": {"conversation": "Message after SIM relink"},
            },
        },
    )
    assert new_inst_msg.status_code == 200 and new_inst_msg.json["messages"] == 1

    health = dev.get("/api/dev/evolution/health").json
    line_row = [l for l in health["lines"] if l["line_id"] == line_id][0]
    assert line_row["conversations"] == 1
    assert line_row["messages"] == 3


def test_rich_evolution_message_types_and_contact_enrichment(app, dev, anon, agent_client):
    """Polls, live locations, multi-contact vCards, and CONTACTS_UPSERT enrich CRM chats cleanly."""
    _, sara_code = agent_client("sara", "sara-pass-1", WA)
    line_id, inst = _setup_evolution_line(dev, app, sara_code)

    res = anon.http.post(
        "/api/whatsapp/evolution/webhook",
        json={
            "event": "messages.upsert",
            "instance": inst,
            "data": [
                {
                    "key": {"remoteJid": "201012121212@s.whatsapp.net", "fromMe": False, "id": "POLL_1"},
                    "messageTimestamp": 1760005000,
                    "message": {
                        "pollCreationMessageV3": {
                            "name": "Preferred viewing time?",
                            "options": [{"optionName": "Tomorrow 5pm"}, {"optionName": "Friday 2pm"}],
                        }
                    },
                },
                {
                    "key": {"remoteJid": "201012121212@s.whatsapp.net", "fromMe": False, "id": "LOC_1"},
                    "messageTimestamp": 1760005010,
                    "message": {
                        "liveLocationMessage": {"degreesLatitude": 30.0444, "degreesLongitude": 31.2357},
                    },
                },
                {
                    "key": {"remoteJid": "201012121212@s.whatsapp.net", "fromMe": False, "id": "VCARD_1"},
                    "messageTimestamp": 1760005020,
                    "message": {
                        "contactsArrayMessage": {
                            "contacts": [
                                {"displayName": "Broker A", "vcard": "BEGIN:VCARD\nTEL:+201001112233\nEND:VCARD"},
                                {"displayName": "Broker B", "vcard": "BEGIN:VCARD\nTEL:+201009998877\nEND:VCARD"},
                            ]
                        }
                    },
                },
            ],
        },
    )
    assert res.status_code == 200 and res.json["messages"] == 3

    # Contact initially had blank name -> CONTACTS_UPSERT populates it without needing another message
    cu = anon.http.post(
        "/api/whatsapp/evolution/webhook",
        json={
            "event": "contacts.upsert",
            "instance": inst,
            "data": [{"id": "201012121212@s.whatsapp.net", "pushName": "Hossam Client"}],
        },
    )
    assert cu.status_code == 200 and cu.json["contacts_updated"] == 1

    with app.app_context():
        contact = ClientContact.query.filter_by(phone="201012121212").one()
        assert contact.name == "Hossam Client"
        msgs = {m.provider_message_id: m for m in Message.query.join(Conversation).filter(Conversation.number_id == line_id).all()}
        assert "Preferred viewing time?" in msgs["POLL_1"].body
        assert "Tomorrow 5pm" in msgs["POLL_1"].body
        assert msgs["LOC_1"].msg_type == "location"
        assert msgs["LOC_1"].meta["live_location"] is True
        assert msgs["VCARD_1"].msg_type == "contacts"
        assert len(msgs["VCARD_1"].meta["contacts"]) == 2


def test_autosleep_and_zero_404_spam_on_unopened_accounts(app, dev, anon, agent_client, monkeypatch):
    """Unopened accounts make zero Evolution HTTP calls; missing 404 instances halt retries; idle lines autosleep and wake on webhooks."""
    from app import services

    _, sara_code = agent_client("sara", "sara-pass-1", WA)
    _, tariq_code = agent_client("tariq", "tariq-pass-1", WA)
    sara_line_id, sara_inst = _setup_evolution_line(dev, app, sara_code)
    tariq_line_id, tariq_inst = _setup_evolution_line(dev, app, tariq_code)

    evo_calls = []

    def tracking_request(method, path, cfg=None, json_body=None, params=None, timeout=(5, 25)):
        evo_calls.append((method, path))
        if path == f"/instance/connectionState/{tariq_inst}":
            raise WhatsAppError("rejected", f'The "{tariq_inst}" instance does not exist', status=404)
        if path == "/instance/create":
            return {"instance": {"instanceName": json_body["instanceName"]}, "qrcode": {"base64": "data:image/png;base64,SQR=="}}
        if path.startswith("/settings/set/") or path.startswith("/webhook/set/"):
            return {"ok": True}
        if path == "/instance/fetchInstances":
            # Only Sara exists on Evolution; Tariq was never opened or provisioned remotely.
            return [{"name": sara_inst, "connectionStatus": "open"}]
        if path == f"/chat/findChats/{sara_inst}":
            return [{"remoteJid": "201055512345@s.whatsapp.net", "updatedAt": "2026-11-16T09:00:00Z"}]
        if path == f"/chat/findMessages/{sara_inst}":
            return []
        return {}

    monkeypatch.setattr(evolution, "_request", tracking_request)
    monkeypatch.setenv("EVOLUTION_IDLE_SLEEP_SECONDS", "60")
    monkeypatch.setenv("EVOLUTION_AWAKE_SYNC_INTERVAL_SECONDS", "30")
    monkeypatch.setenv("EVOLUTION_SLEEPING_SYNC_INTERVAL_SECONDS", "1800")

    with app.app_context():
        # 1. Neither Sara nor Tariq opened WhatsApp -> zero Evolution HTTP requests at all
        res0 = evolution.sync_connected_lines()
        assert evo_calls == []
        assert res0["skipped_unopened"] >= 2

        # 2. Direct passive check returning 404 for uncreated Tariq stops BEFORE calling /instance/connect
        tariq_line = db.session.get(WhatsAppPhoneNumber, tariq_line_id)
        st_404 = evolution.refresh_qr_or_status(tariq_line, allow_connect=True, force_connect=False)
        assert st_404["status"] == "NOT_CREATED"
        assert st_404["connected"] is False
        assert not any("/instance/connect/" in p for _, p in evo_calls)
        assert evolution.get_line_sleep_state(tariq_line)["state"] == "sleeping"
        evo_calls.clear()

        # 3. Provision & connect Sara -> syncs Sara ONLY, zero per-instance calls or 404s for unopened Tariq
        sara_line = db.session.get(WhatsAppPhoneNumber, sara_line_id)
        evolution.provision_line(None, sara_line, "201000001111")
        evolution.set_line_connected(sara_line, True)
        db.session.commit()
        evo_calls.clear()

        res1 = evolution.sync_connected_lines(max_chats=2, messages_per_chat=5)
        assert res1["lines"] == 1
        assert all(tariq_inst not in p for _, p in evo_calls)
        assert evolution.get_line_sleep_state(sara_line)["state"] == "awake"

        # 4. Simulate Sara idle past threshold with recent sync -> transitions to sleeping and skips Evolution API calls
        old_iso = services.iso(utcnow() - timedelta(minutes=15))
        recent_iso = services.iso(utcnow() - timedelta(seconds=10))
        evolution._save_line_sleep_state(
            sara_line,
            {
                "state": "awake",
                "last_activity_at": old_iso,
                "last_sync_at": recent_iso,
                "last_webhook_repair_at": recent_iso,
                "sleeping_since": None,
                "reason": "active_traffic",
            },
        )
        db.session.commit()
        evo_calls.clear()

        res2 = evolution.sync_connected_lines()
        assert res2["lines"] == 0
        assert res2["sleeping"] >= 1
        assert evo_calls == []  # Zero HTTP requests while lines are sleeping
        assert evolution.get_line_sleep_state(sara_line)["state"] == "sleeping"

    # 5. Live webhook immediately wakes Sara back up without waiting for a poll tick
    wh = anon.http.post(
        "/api/whatsapp/evolution/webhook",
        json={
            "event": "messages.upsert",
            "instance": sara_inst,
            "data": {
                "key": {"remoteJid": "201055512345@s.whatsapp.net", "fromMe": False, "id": "WAKE_MSG_1"},
                "messageTimestamp": 1760006000,
                "message": {"conversation": "Hello, wake up!"},
            },
        },
    )
    assert wh.status_code == 200 and wh.json["messages"] == 1

    with app.app_context():
        sara_line = db.session.get(WhatsAppPhoneNumber, sara_line_id)
        assert evolution.get_line_sleep_state(sara_line)["state"] == "awake"

    health = dev.get("/api/dev/evolution/health").json
    assert health["autosleep"]["awake_lines"] >= 1
    assert health["autosleep"]["unopened_lines"] >= 1


def _sample_jpeg_bytes():
    import io
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (24, 24), color=(16, 185, 129)).save(buf, format="JPEG")
    return buf.getvalue()


def test_evolution_fetches_serves_and_cleans_client_pfp_on_chat_delete_and_seasonal_cleanup(
    app, dev, owner, anon, agent_client, monkeypatch
):
    """Evolution API caches client PFPs locally, enforces visibility, and deletes PFPs on chat deletion and seasonal cleanup."""
    from app import media_maintenance as mm, media_store as store

    sara, sara_code = agent_client("sara", "sara-pass-1", WA)
    tariq, tariq_code = agent_client("tariq", "tariq-pass-1", WA)
    sara_line_id, sara_inst = _setup_evolution_line(dev, app, sara_code)
    tariq_line_id, tariq_inst = _setup_evolution_line(dev, app, tariq_code)

    jpeg_one = _sample_jpeg_bytes()

    def fake_download(url, cfg=None):
        if "avatar-1" in url or "avatar-2" in url:
            return jpeg_one, "image/jpeg"
        return b"", ""

    monkeypatch.setattr(evolution, "_download_avatar_bytes", fake_download)

    # 1. Webhook from Evolution creates chat + CONTACTS_UPSERT with profilePictureUrl caches PFP locally
    r_msg = anon.http.post(
        "/api/whatsapp/evolution/webhook",
        json={
            "event": "messages.upsert",
            "instance": sara_inst,
            "data": {
                "key": {"remoteJid": "201077778888@s.whatsapp.net", "fromMe": False, "id": "PFP_MSG_1"},
                "pushName": "Nadia Client",
                "messageTimestamp": 1760010000,
                "message": {"conversation": "Hello"},
            },
        },
    )
    assert r_msg.status_code == 200 and r_msg.json["messages"] == 1

    r_cu = anon.http.post(
        "/api/whatsapp/evolution/webhook",
        json={
            "event": "contacts.upsert",
            "instance": sara_inst,
            "data": [
                {
                    "id": "201077778888@s.whatsapp.net",
                    "profilePictureUrl": "https://pps.whatsapp.net/avatar-1.jpg",
                }
            ],
        },
    )
    assert r_cu.status_code == 200 and r_cu.json["contacts_updated"] == 1

    convs_sara = sara.get("/api/whatsapp/conversations").json["conversations"]
    c_nadia = next(c for c in convs_sara if c["contact"]["phone"] == "201077778888")
    av_url = c_nadia["contact"].get("avatar_url") or ""
    assert av_url.startswith(f"/api/whatsapp/conversations/{c_nadia['id']}/avatar")

    # Sara & Owner (?agent=...) can view PFP; another agent gets 404
    av_resp = sara.http.get(av_url)
    assert av_resp.status_code == 200 and av_resp.data == jpeg_one
    owner_list = owner.get(f"/api/whatsapp/conversations?agent={sara_code}").json["conversations"]
    owner_av_url = owner_list[0]["contact"]["avatar_url"]
    assert f"agent={sara_code}" in owner_av_url
    assert owner.http.get(owner_av_url).status_code == 200
    assert tariq.http.get(av_url).status_code == 404

    with app.app_context():
        nadia_contact = ClientContact.query.filter_by(phone="201077778888").one()
        nadia_avatar_rel = nadia_contact.avatar_stored_name
        assert nadia_avatar_rel.startswith("avatars/")
        assert store.exists(nadia_avatar_rel)

    # 2. If another chat exists for a second contact AND gets deleted, deleting the ONLY chat deletes the PFP file
    # First create a second chat on Tariq for the SAME Nadia contact -> deleting Sara's chat keeps the shared contact PFP
    r_tariq_msg = anon.http.post(
        "/api/whatsapp/evolution/webhook",
        json={
            "event": "messages.upsert",
            "instance": tariq_inst,
            "data": {
                "key": {"remoteJid": "201077778888@s.whatsapp.net", "fromMe": False, "id": "PFP_MSG_2"},
                "messageTimestamp": 1760010010,
                "message": {"conversation": "Second agent chat"},
            },
        },
    )
    assert r_tariq_msg.status_code == 200
    assert tariq.call("DELETE", f"/api/whatsapp/conversations/{c_nadia['id']}").status_code == 404
    assert sara.call("DELETE", f"/api/whatsapp/conversations/{c_nadia['id']}").status_code == 200

    with app.app_context():
        assert db.session.get(Conversation, c_nadia["id"]) is None
        nadia_contact = ClientContact.query.filter_by(phone="201077778888").one()
        assert nadia_contact.avatar_stored_name == nadia_avatar_rel
        assert store.exists(nadia_avatar_rel)  # still linked to Tariq's conversation

    convs_tariq = tariq.get("/api/whatsapp/conversations").json["conversations"]
    tariq_cid = next(c["id"] for c in convs_tariq if c["contact"]["phone"] == "201077778888")
    assert tariq.call("DELETE", f"/api/whatsapp/conversations/{tariq_cid}").status_code == 200

    with app.app_context():
        nadia_contact = ClientContact.query.filter_by(phone="201077778888").one()
        assert nadia_contact.avatar_stored_name == ""
        assert nadia_contact.avatar_source_url == ""
        assert not store.exists(nadia_avatar_rel)

    # 3. Worker sync_pending_profile_pictures calls /chat/fetchProfilePictureUrl for active chats without PFP
    def fake_request(method, path, cfg=None, json_body=None, params=None, timeout=(5, 25)):
        if path == f"/chat/fetchProfilePictureUrl/{sara_inst}":
            return {"profilePictureUrl": "https://pps.whatsapp.net/avatar-2.jpg"}
        return {}

    monkeypatch.setattr(evolution, "_request", fake_request)

    r_karim = anon.http.post(
        "/api/whatsapp/evolution/webhook",
        json={
            "event": "messages.upsert",
            "instance": sara_inst,
            "data": {
                "key": {"remoteJid": "201099990000@s.whatsapp.net", "fromMe": False, "id": "PFP_MSG_3"},
                "pushName": "Karim Lead",
                "messageTimestamp": 1760010100,
                "message": {"conversation": "Send info"},
            },
        },
    )
    assert r_karim.status_code == 200

    with app.app_context():
        sara_line = db.session.get(WhatsAppPhoneNumber, sara_line_id)
        evolution.set_line_connected(sara_line, True)
        db.session.commit()
        sync_res = evolution.sync_pending_profile_pictures(limit=5)
        assert sync_res["updated"] == 1
        karim = ClientContact.query.filter_by(phone="201099990000").one()
        karim_rel = karim.avatar_stored_name
        assert karim_rel and store.exists(karim_rel)

        # 4. Seasonal cleanup dry-run keeps active recent PFP intact, then removes expired seasonal PFP
        mm.stop_event.clear()
        dry_active = mm.request("clean_pfps", dry_run=True)
        assert mm.process_next() == 1
        dry_run_row = db.session.get(MaintenanceRun, dry_active.id)
        assert dry_run_row.counters["deleted"] == 0
        assert store.exists(karim_rel)

        # Age Karim's conversation + avatar beyond seasonal retention (default 90 days)
        old_dt = utcnow() - timedelta(days=120)
        conv_k = Conversation.query.filter_by(contact_id=karim.id).one()
        conv_k.last_message_at = old_dt
        karim.avatar_updated_at = old_dt
        karim.avatar_checked_at = old_dt
        db.session.commit()

        dry_due = mm.request("clean_pfps", dry_run=True)
        assert mm.process_next() == 1
        assert db.session.get(MaintenanceRun, dry_due.id).counters["deleted"] == 1
        assert store.exists(karim_rel)

        exec_due = mm.request("clean_pfps", dry_run=False)
        assert mm.process_next() == 1
        exec_row = db.session.get(MaintenanceRun, exec_due.id)
        assert exec_row.status == "done" and exec_row.counters["deleted"] == 1
        db.session.expire_all()
        karim = ClientContact.query.filter_by(phone="201099990000").one()
        assert karim.avatar_stored_name == ""
        assert not store.exists(karim_rel)

        # 5. Re-syncing active contact after seasonal purge or pruning old chats works cleanly
        assert evolution.sync_pending_profile_pictures(limit=5)["updated"] == 1
        db.session.expire_all()
        karim = ClientContact.query.filter_by(phone="201099990000").one()
        karim_rel2 = karim.avatar_stored_name
        assert karim_rel2 and store.exists(karim_rel2)
        for msg in Message.query.filter_by(conversation_id=conv_k.id).all():
            msg.timestamp = old_dt
        db.session.commit()
        prune_out = evolution.prune_old_evolution_history(max_days=2)
        assert prune_out["deleted_conversations"] == 1
        db.session.expire_all()
        karim = ClientContact.query.filter_by(phone="201099990000").one()
        assert karim.avatar_stored_name == ""
        assert not store.exists(karim_rel2)


def test_fetch_pinned_https_handles_sock_closing_on_final_read1(monkeypatch):
    """_fetch_pinned_https must finish cleanly when HTTPResponse.read1 closes conn.sock on EOF."""
    from app import link_analysis

    sample = _sample_jpeg_bytes()

    class FakeResponse:
        status = 200

        def __init__(self, conn_obj):
            self._conn = conn_obj
            self._pos = 0
            self._closed = False

        def isclosed(self):
            return self._closed

        def getheader(self, name, default=None):
            return {
                "Content-Type": "image/jpeg",
                "Content-Length": str(len(sample)),
                "Content-Encoding": "identity",
            }.get(name, default)

        def read1(self, n):
            if self._pos >= len(sample):
                self._closed = True
                self._conn.sock = None
                return b""
            chunk = sample[self._pos : self._pos + n]
            self._pos += len(chunk)
            # Simulate CPython http.client closing conn.sock as soon as Content-Length reaches 0
            if self._pos >= len(sample):
                self._closed = True
                self._conn.sock = None
            return chunk

    class FakeSock:
        def settimeout(self, t):
            pass

    class FakeConn:
        def __init__(self, host, ip, timeout):
            self.sock = FakeSock()

        def request(self, *a, **kw):
            pass

        def getresponse(self):
            return FakeResponse(self)

        def close(self):
            self.sock = None

    monkeypatch.setattr(link_analysis, "_public_destination", lambda u: ("pps.whatsapp.net", ["157.240.1.60"], "/v/avatar.jpg"))
    monkeypatch.setattr(link_analysis, "_PinnedHTTPSConnection", FakeConn)

    data, mime = link_analysis.fetch_public_image_bytes("https://pps.whatsapp.net/v/avatar.jpg")
    assert mime == "image/jpeg"
    assert data == sample

