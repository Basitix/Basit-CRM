"""Tests for cross-page WhatsApp notifications and smart read-state sync (native WhatsApp & CoreCRM)."""
from datetime import datetime, timedelta, timezone

from app import services
from app.extensions import db
from app.integrations import evolution
from app.models import (
    ActivityEvent,
    Conversation,
    Message,
    UserAccount,
    WhatsAppPhoneNumber,
    utcnow,
)


def _owner_code(owner_client) -> str:
    return owner_client.get("/api/auth/me").json["user"]["code"]


def _provision_line(app, account_code: str, display_number: str):
    now_dt = utcnow().replace(microsecond=0)
    with app.app_context():
        acc = UserAccount.query.filter_by(account_code=account_code).one()
        inst = f"agent_{account_code.lower()}"
        line = WhatsAppPhoneNumber.query.filter_by(agent_id=acc.id).first()
        if line is None:
            line = WhatsAppPhoneNumber(
                agent_id=acc.id,
                phone_number_id=f"evo:{inst}",
                display_number=display_number,
                verified_at=now_dt - timedelta(days=1),
                active=True,
            )
            db.session.add(line)
            db.session.flush()
        else:
            line.phone_number_id = f"evo:{inst}"
            line.display_number = display_number
            line.verified_at = now_dt - timedelta(days=1)
            line.active = True
        evolution.set_instance_name(line, inst)
        services.set_setting(f"wa_line_{line.id}_qr_paired_at", services.iso(now_dt - timedelta(days=1)))
        services.set_setting(f"wa_line_{line.id}_evo_ever_opened", "1")
        evolution.set_line_connected(line, True)
        db.session.commit()
        return line.id, inst


def test_owner_activity_includes_own_line_notifications_outside_whatsapp_page(app, dev, owner, anon, agent_client):
    """Owner polling /api/activity on any page gets unread notifications for their own line without opening #whatsapp."""
    assert dev.call("PUT", "/api/dev/whatsapp-provider", {"provider": "evolution"}).status_code == 200
    owner_code = _owner_code(owner)
    sara, sara_code = agent_client("sara_notif", "sara-pass-1", ["whatsapp.view_assigned", "whatsapp.send"])
    _, owner_inst = _provision_line(app, owner_code, "201020889951")
    _, sara_inst = _provision_line(app, sara_code, "201091234500")

    base_ts = int(utcnow().timestamp())
    # Inbound message to owner's own dedicated line
    r1 = anon.http.post("/api/whatsapp/evolution/webhook/messages-upsert", json={
        "event": "messages.upsert",
        "instance": owner_inst,
        "data": {
            "key": {"remoteJid": "201011112222@s.whatsapp.net", "fromMe": False, "id": "OWN_IN_1"},
            "pushName": "Karim",
            "messageTimestamp": base_ts,
            "message": {"conversation": "Hello owner"},
        },
    })
    assert r1.status_code == 200

    # Inbound message to another active agent's dedicated line (must NOT spam owner)
    r2 = anon.http.post("/api/whatsapp/evolution/webhook/messages-upsert", json={
        "event": "messages.upsert",
        "instance": sara_inst,
        "data": {
            "key": {"remoteJid": "201033334444@s.whatsapp.net", "fromMe": False, "id": "SARA_IN_1"},
            "pushName": "Tarek",
            "messageTimestamp": base_ts + 1,
            "message": {"conversation": "Hello Sara"},
        },
    })
    assert r2.status_code == 200

    # Owner polls /api/activity directly (never opened #whatsapp)
    act = owner.get("/api/activity").json
    assert act["whatsapp_unread"] == 1
    assert len(act["incoming_messages"]) == 1
    msg_item = act["incoming_messages"][0]
    assert msg_item["contact_name"] == "Karim"
    assert msg_item["body"] == "Hello owner"
    assert msg_item["agent_code"] == owner_code
    assert act["unread_conversation_ids"] == [msg_item["conversation_id"]]

    # Agent Sara gets her own notification via /api/activity
    sara_act = sara.get("/api/activity").json
    assert sara_act["whatsapp_unread"] == 1
    assert len(sara_act["incoming_messages"]) == 1
    assert sara_act["incoming_messages"][0]["contact_name"] == "Tarek"


def test_native_whatsapp_agent_reply_marks_contact_messages_and_notifications_read(app, dev, owner, anon):
    """If a contact sends messages and the agent replies via native WhatsApp, they become read and clear notifications."""
    assert dev.call("PUT", "/api/dev/whatsapp-provider", {"provider": "evolution"}).status_code == 200
    _, owner_inst = _provision_line(app, _owner_code(owner), "201020889951")
    base_ts = int(utcnow().timestamp())

    # Contact sends two messages
    for idx in (1, 2):
        assert anon.http.post("/api/whatsapp/evolution/webhook/messages-upsert", json={
            "event": "messages.upsert",
            "instance": owner_inst,
            "data": {
                "key": {"remoteJid": "201055556666@s.whatsapp.net", "fromMe": False, "id": f"NAT_IN_{idx}"},
                "pushName": "Hana",
                "messageTimestamp": base_ts + idx,
                "message": {"conversation": f"Question {idx}"},
            },
        }).status_code == 200

    act_before = owner.get("/api/activity").json
    assert act_before["whatsapp_unread"] == 2
    assert len(act_before["unread_conversation_ids"]) == 1
    wa_events_before = [e for e in act_before["items"] if e["type"] == "whatsapp.message" and not e["read"]]
    assert len(wa_events_before) == 2

    # Agent replies via native WhatsApp (fromMe: true)
    assert anon.http.post("/api/whatsapp/evolution/webhook/messages-upsert", json={
        "event": "messages.upsert",
        "instance": owner_inst,
        "data": {
            "key": {"remoteJid": "201055556666@s.whatsapp.net", "fromMe": True, "id": "NAT_OUT_1"},
            "messageTimestamp": base_ts + 5,
            "message": {"conversation": "Sure, sending details now"},
        },
    }).status_code == 200

    # Same-second out-of-order inbound message arriving after native WhatsApp reply at ts == base_ts + 5
    assert anon.http.post("/api/whatsapp/evolution/webhook/messages-upsert", json={
        "event": "messages.upsert",
        "instance": owner_inst,
        "data": {
            "key": {"remoteJid": "201055556666@s.whatsapp.net", "fromMe": False, "id": "NAT_IN_SAME_SEC"},
            "pushName": "Hana",
            "messageTimestamp": base_ts + 5,
            "message": {"conversation": "Delayed same-second msg"},
        },
    }).status_code == 200

    act_after = owner.get("/api/activity").json
    assert act_after["whatsapp_unread"] == 0
    assert act_after["incoming_messages"] == []
    assert act_after["unread_conversation_ids"] == []
    wa_events_after = [e for e in act_after["items"] if e["type"] == "whatsapp.message" and not e["read"]]
    assert wa_events_after == []

    with app.app_context():
        in_statuses = [m.status for m in Message.query.filter_by(direction="in").all()]
        assert all(st == "read" for st in in_statuses)
        conv = Conversation.query.first()
        assert conv.unread_count == 0


def test_native_whatsapp_passive_read_receipts_mark_messages_and_notifications_read(app, dev, owner, anon):
    """Reading messages normally on native WhatsApp (MESSAGES_UPDATE READ/PLAYED) marks them read without replying."""
    assert dev.call("PUT", "/api/dev/whatsapp-provider", {"provider": "evolution"}).status_code == 200
    _, owner_inst = _provision_line(app, _owner_code(owner), "201020889951")
    base_ts = int(utcnow().timestamp())

    for idx in (1, 2, 3):
        assert anon.http.post("/api/whatsapp/evolution/webhook/messages-upsert", json={
            "event": "messages.upsert",
            "instance": owner_inst,
            "data": {
                "key": {"remoteJid": "201077778888@s.whatsapp.net", "fromMe": False, "id": f"PASSIVE_IN_{idx}"},
                "pushName": "Youssef",
                "messageTimestamp": base_ts + idx,
                "message": {"conversation": f"Msg {idx}"},
            },
        }).status_code == 200

    # SERVER_ACK / DELIVERY_ACK with fromMe: false must NOT mark inbound messages read
    assert anon.http.post("/api/whatsapp/evolution/webhook/messages-update", json={
        "event": "messages.update",
        "instance": owner_inst,
        "data": {
            "keyId": "PASSIVE_IN_2",
            "remoteJid": "201077778888@s.whatsapp.net",
            "fromMe": False,
            "status": "SERVER_ACK",
        },
    }).status_code == 200
    assert owner.get("/api/activity").json["whatsapp_unread"] == 3

    # Native WhatsApp marks up to PASSIVE_IN_2 as READ -> messages 1 & 2 become read, message 3 stays unread
    assert anon.http.post("/api/whatsapp/evolution/webhook/messages-update", json={
        "event": "messages.update",
        "instance": owner_inst,
        "data": {
            "keyId": "PASSIVE_IN_2",
            "remoteJid": "201077778888@s.whatsapp.net",
            "fromMe": False,
            "status": "READ",
        },
    }).status_code == 200
    act_mid = owner.get("/api/activity").json
    assert act_mid["whatsapp_unread"] == 1
    assert [m["body"] for m in act_mid["incoming_messages"]] == ["Msg 3"]

    # Native WhatsApp marks PASSIVE_IN_3 as PLAYED (e.g. voice note / read) -> all read and notifications cleared
    assert anon.http.post("/api/whatsapp/evolution/webhook/messages-update", json={
        "event": "messages.update",
        "instance": owner_inst,
        "data": {
            "keyId": "PASSIVE_IN_3",
            "remoteJid": "201077778888@s.whatsapp.net",
            "fromMe": False,
            "status": "PLAYED",
        },
    }).status_code == 200

    act_done = owner.get("/api/activity").json
    assert act_done["whatsapp_unread"] == 0
    assert act_done["incoming_messages"] == []
    assert act_done["unread_conversation_ids"] == []
    assert [e for e in act_done["items"] if e["type"] == "whatsapp.message" and not e["read"]] == []


def test_evolution_sync_provider_read_status_reconciles_existing_and_new_inbound(app, dev, owner):
    """findMessages / MESSAGES_SET records with status=READ reconcile both existing unread and newly ingested messages."""
    assert dev.call("PUT", "/api/dev/whatsapp-provider", {"provider": "evolution"}).status_code == 200
    line_id, _ = _provision_line(app, _owner_code(owner), "201020889951")
    base_ts = int(utcnow().timestamp())

    with app.app_context():
        line = db.session.get(WhatsAppPhoneNumber, line_id)
        # First ingest an unread message
        evolution.ingest_records_for_line(line, [{
            "key": {"remoteJid": "201099990000@s.whatsapp.net", "fromMe": False, "id": "SYNC_IN_1"},
            "pushName": "Maged",
            "messageTimestamp": base_ts,
            "message": {"conversation": "Already seen on phone later"},
            "status": "DELIVERY_ACK",
        }])
        db.session.commit()

    assert owner.get("/api/activity").json["whatsapp_unread"] == 1

    with app.app_context():
        line = db.session.get(WhatsAppPhoneNumber, line_id)
        # Subsequent catch-up sync brings SYNC_IN_1 now marked READ + a brand-new SYNC_IN_2 already marked READ
        evolution.ingest_records_for_line(line, [
            {
                "key": {"remoteJid": "201099990000@s.whatsapp.net", "fromMe": False, "id": "SYNC_IN_1"},
                "pushName": "Maged",
                "messageTimestamp": base_ts,
                "message": {"conversation": "Already seen on phone later"},
                "status": "READ",
            },
            {
                "key": {"remoteJid": "201099990000@s.whatsapp.net", "fromMe": False, "id": "SYNC_IN_2"},
                "pushName": "Maged",
                "messageTimestamp": base_ts + 10,
                "message": {"conversation": "Read before CRM saw it"},
                "status": "READ",
            },
        ])
        db.session.commit()

    act = owner.get("/api/activity").json
    assert act["whatsapp_unread"] == 0
    assert act["incoming_messages"] == []
    assert [e for e in act["items"] if e["type"] == "whatsapp.message" and not e["read"]] == []


def test_corecrm_normal_read_clears_bell_notifications_and_works_for_owner_without_agent_param(
    app, dev, owner, anon, monkeypatch
):
    """Reading normally inside CoreCRM (full or partial viewport read) marks messages and matching bell events read."""
    assert dev.call("PUT", "/api/dev/whatsapp-provider", {"provider": "evolution"}).status_code == 200
    _, owner_inst = _provision_line(app, _owner_code(owner), "201020889951")
    monkeypatch.setattr(evolution, "_request", lambda *a, **kw: {"read": "success"})
    base_ts = int(utcnow().timestamp())

    for idx in (1, 2):
        assert anon.http.post("/api/whatsapp/evolution/webhook/messages-upsert", json={
            "event": "messages.upsert",
            "instance": owner_inst,
            "data": {
                "key": {"remoteJid": "201012121212@s.whatsapp.net", "fromMe": False, "id": f"CRM_READ_{idx}"},
                "pushName": "Salma",
                "messageTimestamp": base_ts + idx,
                "message": {"conversation": f"Hello {idx}"},
            },
        }).status_code == 200

    act = owner.get("/api/activity").json
    assert act["whatsapp_unread"] == 2
    cid = act["incoming_messages"][0]["conversation_id"]
    unread_events = [e for e in act["items"] if e["type"] == "whatsapp.message" and not e["read"]]
    assert len(unread_events) == 2

    # Owner marks conversation read without ?agent= (e.g. from toast outside #whatsapp)
    r = owner.post(f"/api/whatsapp/conversations/{cid}/read", {})
    assert r.status_code == 200
    assert r.json["unread"] == 0

    act_after = owner.get("/api/activity").json
    assert act_after["whatsapp_unread"] == 0
    assert act_after["incoming_messages"] == []
    assert act_after["unread_conversation_ids"] == []
    assert [e for e in act_after["items"] if e["type"] == "whatsapp.message" and not e["read"]] == []
    with app.app_context():
        assert ActivityEvent.query.filter_by(type="whatsapp.message", read_at=None).count() == 0
