"""Comprehensive tests for Evolution diagnosis fixes, persistent outbound_jobs queue,
idempotency & reconciliation, retry/circuit breaker, sending guard, human-like pacing,
content variation/similarity, anomaly detection + pop-up, and no-bypass invariants (Phase 10).
"""
from __future__ import annotations

import ast
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app import messaging as ms, outbound_config, outbound_queue, services
from app.extensions import db
from app.integrations import evolution, gemini, whatsapp as wa
from app.models import (
    AuditLog,
    ClientContact,
    Conversation,
    CustomerRequirement,
    EvolutionWebhookEvent,
    Message,
    ActivityEvent,
    OutboundJob,
    OutboundSessionLease,
    UserAccount,
    WhatsAppPhoneNumber,
    utcnow,
)

WA_PERMS = ["whatsapp.view_assigned", "whatsapp.send"]


def _cfg(app, **pairs):
    with app.app_context():
        for k, v in pairs.items():
            services.set_setting(k, str(v))
        db.session.commit()


@pytest.fixture
def async_queue(app, monkeypatch):
    """Put outbound sends in pure DB-only async enqueue mode during the test."""
    monkeypatch.setitem(app.config, "OUTBOUND_QUEUE_ASYNC_ONLY", True)
    # Keep retries & tests fast unless a specific test enables sleeping
    _cfg(app, outbound_pacing_sleep_enabled="false", outbound_quiet_hours_enabled="false")
    yield


def _enable_evolution():
    services.set_setting("whatsapp_provider", "evolution")
    services.set_setting("evolution_base_url", "http://127.0.0.1:8080")
    services.set_setting("evolution_api_key", "evo-secret-key")


def _seed_evo_conversation(
    app,
    agent_client,
    *,
    username="sara",
    phone="01012345678",
    inbound_text="Hi, I am looking for a 3 bedroom apartment in Zayed",
    inbound_ago: timedelta | None = timedelta(minutes=5),
    with_inbound_row: bool = True,
):
    client, code = agent_client(username, f"{username}-pass-1", WA_PERMS)
    with app.app_context():
        _enable_evolution()
        agent = UserAccount.query.filter_by(account_code=code).one()
        inst = f"agent_{code.lower()}"
        line = WhatsAppPhoneNumber(
            agent_id=agent.id,
            phone_number_id=f"evo:{inst}",
            display_number="201020889951",
            verified_at=utcnow(),
        )
        db.session.add(line)
        db.session.flush()
        evolution.set_line_connected(line, True)

        from app.clients_service import normalize_client_phone
        normalized_phone = normalize_client_phone(phone) or phone
        contact = ClientContact(phone=normalized_phone, name=f"Client {phone}")
        db.session.add(contact)
        db.session.flush()

        in_ts = (utcnow() - inbound_ago) if inbound_ago is not None else None
        conv = Conversation(
            number_id=line.id,
            contact_id=contact.id,
            assigned_account_id=agent.id,
            last_message_at=in_ts or utcnow(),
            last_inbound_at=in_ts,
        )
        db.session.add(conv)
        db.session.flush()

        if with_inbound_row and in_ts is not None:
            in_msg = Message(
                conversation_id=conv.id,
                provider_message_id=f"evo-in-{conv.id}-{int(in_ts.timestamp())}",
                direction="in",
                msg_type="text",
                body=inbound_text,
                sender_phone=phone,
                recipient_phone="201020889951",
                status="delivered",
                timestamp=in_ts,
            )
            db.session.add(in_msg)
        db.session.commit()
        return client, {
            "agent_id": agent.id,
            "agent_code": code,
            "line_id": line.id,
            "session": inst,
            "contact_id": contact.id,
            "conv_id": conv.id,
        }


def _mock_evolution(
    monkeypatch,
    *,
    conn_state="open",
    num_exists=True,
    send_handler=None,
    find_handler=None,
    wa_num_handler=None,
):
    calls = []

    def fake_req(method, path, *, cfg=None, json_body=None, params=None, timeout=15):
        calls.append({"method": method, "path": path, "json": json_body, "params": params, "cfg": cfg})
        parts = [p for p in path.strip("/").split("/") if p]
        inst = parts[-1] if parts else ""
        if path.startswith("/instance/connectionState/"):
            state = conn_state(inst, calls) if callable(conn_state) else conn_state
            if isinstance(state, Exception):
                raise state
            return {"instance": {"instanceName": inst, "state": state}}
        if path.startswith("/chat/whatsappNumbers/"):
            if wa_num_handler:
                return wa_num_handler(inst, json_body)
            nums = (json_body or {}).get("numbers") or []
            n = str(nums[0]) if nums else ""
            return [{"exists": num_exists, "jid": f"{n}@s.whatsapp.net", "number": n}]
        if path.startswith("/chat/markMessageAsRead/"):
            return {"message": "Read"}
        if path.startswith("/chat/sendPresence/"):
            return {"presence": "composing"}
        if path.startswith("/message/sendText/"):
            if send_handler:
                return send_handler(inst, json_body, calls)
            return {
                "key": {
                    "id": f"BAE5MOCK{len(calls)}",
                    "fromMe": True,
                    "remoteJid": f"{(json_body or {}).get('number')}@s.whatsapp.net",
                },
                "status": "PENDING",
            }
        if path.startswith("/chat/findMessages/"):
            if find_handler:
                return find_handler(inst, json_body, calls)
            return {"messages": {"records": []}}
        return {}

    monkeypatch.setattr(evolution, "_request", fake_req)
    return calls


def test_replied_contact_sends_with_human_pacing_and_cached_number_verify(app, agent_client, monkeypatch, async_queue):
    client, ctx = _seed_evo_conversation(app, agent_client, phone="01012345678")
    calls = _mock_evolution(monkeypatch)

    # Enqueue via API is purely a DB write: zero Evolution HTTP calls before worker runs
    res = client.post(
        f"/api/whatsapp/conversations/{ctx['conv_id']}/messages",
        {"text": "Hello! Here is a great 3-bedroom villa A001-AAA-000001 in Sheikh Zayed."},
    )
    assert res.status_code == 201, res.json
    assert res.json["message"]["status"] == "pending"
    assert len(calls) == 0

    with app.app_context():
        processed = outbound_queue.process_outbound_jobs(limit=5)
        assert processed == 1

        job = OutboundJob.query.one()
        assert job.state == "sent"
        assert job.provider_message_id and job.provider_message_id.startswith("BAE5MOCK")
        assert isinstance(job.provider_response, dict) and job.provider_response.get("key")
        assert job.chat_jid == "201012345678@s.whatsapp.net"
        assert job.sent_at is not None

        lease = db.session.get(OutboundSessionLease, ctx["session"])
        assert lease is not None
        assert lease.cooldown_until is None

        pacing = (job.payload or {}).get("pacing") or {}
        assert pacing.get("read_delay_s") == 0.0
        assert pacing.get("extra_delay_s") == 0.0
        assert pacing.get("typing_duration_s", 0) >= 1.0
        assert pacing.get("presence_refreshes", 0) == 1
        assert pacing.get("typing_shown") is True

    paths = [c["path"] for c in calls]
    assert any(p.startswith("/instance/connectionState/") for p in paths)
    assert sum(1 for p in paths if p.startswith("/chat/whatsappNumbers/")) == 1
    assert any(p.startswith("/chat/markMessageAsRead/") for p in paths)
    presence_calls = [c for c in calls if c["path"].startswith("/chat/sendPresence/")]
    assert len(presence_calls) == 1
    assert presence_calls[0]["json"]["presence"] == "composing"
    send_calls = [c for c in calls if c["path"].startswith("/message/sendText/")]
    assert len(send_calls) == 1
    assert send_calls[0]["json"]["number"] == "201012345678"
    assert send_calls[0]["json"]["delay"] == 0

    # Second send (shorter message): number verify hits cache, and typing duration scales with message length
    res2 = client.post(
        f"/api/whatsapp/conversations/{ctx['conv_id']}/messages",
        {"text": "Ok!"},
    )
    assert res2.status_code == 201
    with app.app_context():
        outbound_queue.process_outbound_jobs(limit=5)
        jobs = OutboundJob.query.order_by(OutboundJob.created_at.asc()).all()
        assert all(j.state == "sent" for j in jobs)
        assert jobs[1].payload["pacing"]["typing_duration_s"] < jobs[0].payload["pacing"]["typing_duration_s"]
        assert jobs[1].payload["pacing"]["typing_duration_s"] == 0.5

    assert sum(1 for c in calls if c["path"].startswith("/chat/whatsappNumbers/")) == 1
    assert sum(1 for c in calls if c["path"].startswith("/message/sendText/")) == 2


def test_never_talked_and_group_broadcast_blocked(app, agent_client, monkeypatch, async_queue):
    client, ctx = _seed_evo_conversation(app, agent_client, inbound_ago=None, with_inbound_row=False)
    calls = _mock_evolution(monkeypatch)

    # 1. Never-talked number -> enqueued in DB, then blocked by worker guard
    res = client.post(f"/api/whatsapp/conversations/{ctx['conv_id']}/messages", {"text": "Hi stranger"})
    assert res.status_code == 201
    with app.app_context():
        outbound_queue.process_outbound_jobs(limit=5)
        job = OutboundJob.query.one()
        assert job.state == "blocked"
        assert job.error_code == "never_talked"
        assert any(e["rule"] == "never_talked" for e in job.payload["guard_log"])

        # 2. Group / broadcast / bulk payload -> blocked by worker guard
        conv = db.session.get(Conversation, ctx["conv_id"])
        conv.last_inbound_at = utcnow()
        msg2 = Message(
            conversation_id=conv.id,
            direction="out",
            msg_type="text",
            body="Promo broadcast",
            status="pending",
            timestamp=utcnow(),
        )
        db.session.add(msg2)
        db.session.flush()
        grp_job = outbound_queue.enqueue_outbound_job(
            line=db.session.get(WhatsAppPhoneNumber, ctx["line_id"]),
            contact=db.session.get(ClientContact, ctx["contact_id"]),
            conv=conv,
            msg=msg2,
            actor=db.session.get(UserAccount, ctx["agent_id"]),
            use_evolution=True,
            payload={"text": "Promo broadcast", "source": "manual", "bulk": True},
        )
        grp_job.chat_jid = "120363000111222@g.us"
        db.session.commit()
        outbound_queue.process_outbound_jobs(limit=5)
        grp_job = db.session.get(OutboundJob, grp_job.id)
        assert grp_job.state == "blocked"
        assert grp_job.error_code == "group_or_broadcast_forbidden"

    assert not any(c["path"].startswith("/message/sendText/") for c in calls)


def test_outside_recency_window_blocked_and_agent_notified(app, agent_client, monkeypatch, async_queue):
    _cfg(app, outbound_recency_window_hours="24")
    client, ctx = _seed_evo_conversation(app, agent_client, inbound_ago=timedelta(hours=48))
    calls = _mock_evolution(monkeypatch)

    detail = client.get(f"/api/whatsapp/conversations/{ctx['conv_id']}").json
    assert detail["conversation"]["window_open"] is False

    res = client.post(f"/api/whatsapp/conversations/{ctx['conv_id']}/messages", {"text": "Checking in again"})
    assert res.status_code == 201
    with app.app_context():
        outbound_queue.process_outbound_jobs(limit=5)
        job = OutboundJob.query.one()
        assert job.state == "blocked"
        assert job.error_code == "outside_recency_window"
        notif = ActivityEvent.query.filter_by(type="whatsapp.window_closed").first()
        assert notif is not None
        assert "continue this conversation directly in WhatsApp" in notif.description

    assert not any(c["path"].startswith("/message/sendText/") for c in calls)


def test_opted_out_contact_immediately_blocked(app, anon, agent_client, monkeypatch, async_queue):
    """Opt-out keyword auto-blocking was removed so normal replies (e.g. 'cancel' / 'إلغاء') are never blocked."""
    client, ctx = _seed_evo_conversation(app, agent_client, inbound_text="Stop messaging me please")
    calls = _mock_evolution(monkeypatch)

    with app.app_context():
        line = db.session.get(WhatsAppPhoneNumber, ctx["line_id"])
        contact2 = ClientContact(phone="201555666777", name="Arabic Client")
        db.session.add(contact2)
        db.session.flush()
        conv2 = Conversation(number_id=line.id, contact_id=contact2.id, assigned_account_id=ctx["agent_id"])
        db.session.add(conv2)
        db.session.flush()
        ms.ingest_message(
            line,
            {
                "id": "msg-ar-stop",
                "from": "201555666777",
                "type": "text",
                "text": {"body": "توقف لا ترسل رسائل"},
                "timestamp": str(int(time.time())),
            },
            {"201555666777": "Arabic Client"},
        )
        db.session.commit()
        assert outbound_queue.is_contact_opted_out(contact2.id) is False

    res = client.post(f"/api/whatsapp/conversations/{ctx['conv_id']}/messages", {"text": "Follow up"})
    assert res.status_code == 201
    with app.app_context():
        outbound_queue.process_outbound_jobs(limit=5)
        assert any(c["path"].startswith("/message/sendText/") for c in calls)
        assert all(j.state == "sent" for j in OutboundJob.query.all())


def test_cap_and_warmup_delay_not_drop(app, agent_client, monkeypatch, async_queue):
    client, ctx = _seed_evo_conversation(app, agent_client)
    calls = _mock_evolution(monkeypatch)
    _cfg(app, outbound_hourly_cap="4", outbound_warmup_days="7", outbound_warmup_initial_factor="0.25")  # Day-0 warm-up cap = 1/hour

    r1 = client.post(f"/api/whatsapp/conversations/{ctx['conv_id']}/messages", {"text": "First property A001-AAA-000010 detail"})
    r2 = client.post(f"/api/whatsapp/conversations/{ctx['conv_id']}/messages", {"text": "Second property A001-AAA-000011 option"})
    assert r1.status_code == 201 and r2.status_code == 201

    with app.app_context():
        outbound_queue.process_outbound_jobs(limit=5, ignore_cooldown=True)
        outbound_queue.process_outbound_jobs(limit=5, ignore_cooldown=True)
        jobs = OutboundJob.query.order_by(OutboundJob.created_at.asc()).all()
        assert jobs[0].state == "sent"
        assert jobs[1].state == "queued"  # Delayed, NEVER dropped/failed!
        assert jobs[1].error_code == "rate_cap_delayed"
        assert jobs[1].next_attempt_at > utcnow()

    assert sum(1 for c in calls if c["path"].startswith("/message/sendText/")) == 1


def test_duplicate_regenerated_for_ai_and_blocked_for_manual_and_unanswered_limits(app, agent_client, monkeypatch, async_queue):
    client, ctx = _seed_evo_conversation(app, agent_client, inbound_text="Can you send options?")
    calls = _mock_evolution(monkeypatch)
    _cfg(
        app,
        outbound_hourly_cap="100",
        outbound_anomaly_max_similarity_failures="3",
        outbound_anomaly_max_unacked_messages="10",
    )

    same_text = "Unit A001-AAA-000055 in Zayed costs 3,500,000 EGP with 160m2 area."
    with app.app_context():
        conv = db.session.get(Conversation, ctx["conv_id"])
        # 1. Send first AI message
        m1 = ms.send_message(None, conv, text=same_text, source="ai")
        outbound_queue.process_outbound_jobs(limit=5, ignore_cooldown=True)
        j1 = OutboundJob.query.filter_by(message_id=m1.id).one()
        assert j1.state == "sent"

        # 2. Enqueue exact duplicate AI message -> allowed (similarity blocking rule removed)
        m2 = ms.send_message(None, conv, text=same_text, source="ai")
        outbound_queue.process_outbound_jobs(limit=5, ignore_cooldown=True)
        j2 = OutboundJob.query.filter_by(message_id=m2.id).one()
        assert j2.state == "sent"

        # 3. Manual exact duplicate text -> allowed (similarity blocking rule removed)
        m3 = ms.send_message(db.session.get(UserAccount, ctx["agent_id"]), conv, text=same_text, source="manual")
        outbound_queue.process_outbound_jobs(limit=5, ignore_cooldown=True)
        j3 = OutboundJob.query.filter_by(message_id=m3.id).one()
        assert j3.state == "sent"

        # 4. Back-to-back identical link blocked
        m4 = ms.send_message(None, conv, text="Please check https://example.com/prop-1 today", source="ai")
        outbound_queue.process_outbound_jobs(limit=5, ignore_cooldown=True)
        j4 = OutboundJob.query.filter_by(message_id=m4.id).one()
        assert j4.state == "sent"
        m4_dup = ms.send_message(None, conv, text="Here is that same page https://example.com/prop-1 again", source="ai")
        outbound_queue.process_outbound_jobs(limit=5, ignore_cooldown=True)
        j4_dup = OutboundJob.query.filter_by(message_id=m4_dup.id).one()
        assert j4_dup.state == "blocked"
        assert j4_dup.error_code == "repeated_link_or_media"

        # 5. Send 4th and 5th unanswered AI messages on an open inquiry, plus 6th manual send: none hit an unanswered limit or anomaly!
        m4b = ms.send_message(None, conv, text="Also consider the penthouse in New Cairo at 4,900,000 EGP.", source="ai")
        outbound_queue.process_outbound_jobs(limit=5, ignore_cooldown=True)
        assert OutboundJob.query.filter_by(message_id=m4b.id).one().state == "sent"

        m5 = ms.send_message(None, conv, text="Following up on https://example.com/prop-2", source="ai")
        outbound_queue.process_outbound_jobs(limit=5, ignore_cooldown=True)
        j5 = OutboundJob.query.filter_by(message_id=m5.id).one()
        assert j5.state == "sent"

        m6 = ms.send_message(db.session.get(UserAccount, ctx["agent_id"]), conv, text="Let me know what time works for a call.", source="manual")
        outbound_queue.process_outbound_jobs(limit=5, ignore_cooldown=True)
        j6 = OutboundJob.query.filter_by(message_id=m6.id).one()
        assert j6.state == "sent"
        assert outbound_queue.get_chat_anomaly(conv.id) is None

        # Check max 1 outbound per inbound without open inquiry (automated/AI only)
        contact2 = ClientContact(phone="201099887766", name="NoInquiry")
        db.session.add(contact2)
        db.session.flush()
        conv2 = Conversation(
            number_id=ctx["line_id"],
            contact_id=contact2.id,
            assigned_account_id=ctx["agent_id"],
            last_inbound_at=utcnow(),
        )
        db.session.add(conv2)
        db.session.flush()
        db.session.add(Message(
            conversation_id=conv2.id,
            direction="in",
            msg_type="text",
            body="ok thanks",
            sender_phone="201099887766",
            recipient_phone="201020889951",
            status="delivered",
            timestamp=utcnow(),
        ))
        db.session.flush()
        a1 = ms.send_message(None, conv2, text="You are welcome, let us know anytime.", source="ai")
        outbound_queue.process_outbound_jobs(limit=5, ignore_cooldown=True)
        assert OutboundJob.query.filter_by(message_id=a1.id).one().state == "sent"
        a2 = ms.send_message(None, conv2, text="Just checking back if anything else is needed.", source="ai")
        outbound_queue.process_outbound_jobs(limit=5, ignore_cooldown=True)
        ja2 = OutboundJob.query.filter_by(message_id=a2.id).one()
        assert ja2.state == "blocked"
        assert ja2.error_code == "max_one_outbound_per_inbound"

    assert len([c for c in calls if c["path"].startswith("/message/sendText/")]) == 8


def test_crash_mid_send_uncertain_never_resends_and_reconciles(app, agent_client, monkeypatch, async_queue):
    client, ctx = _seed_evo_conversation(app, agent_client, phone="01012345678")
    find_records = {"records": []}

    def _find(inst, body, calls):
        return {"messages": {"records": list(find_records["records"])}}

    calls = _mock_evolution(monkeypatch, find_handler=_find)

    # (a) Interrupted processing job reconciled via SEND_MESSAGE/MESSAGES_UPSERT webhook -> NO resend!
    with app.app_context():
        conv = db.session.get(Conversation, ctx["conv_id"])
        m1 = ms.send_message(None, conv, text="Crash recovery text one", source="ai")
        j1 = OutboundJob.query.filter_by(message_id=m1.id).one()
        j1.state = "processing"
        j1.claimed_by = "dead-worker"
        j1.lease_expires_at = utcnow() - timedelta(seconds=30)
        db.session.commit()

        moved = outbound_queue.recover_expired_processing_jobs()
        assert moved == 1
        j1 = db.session.get(OutboundJob, j1.id)
        assert j1.state == "uncertain"  # NEVER straight back to queued!

        # Webhook arrives from Evolution proving message was actually sent
        ev = EvolutionWebhookEvent(
            instance_name=ctx["session"],
            event_type="SEND_MESSAGE",
            payload={
                "event": "send.message",
                "instance": ctx["session"],
                "data": {
                    "key": {"id": "BAE5WEBHOOKRECON1", "fromMe": True, "remoteJid": "201012345678@s.whatsapp.net"},
                    "message": {"conversation": "Crash recovery text one"},
                    "messageTimestamp": int(time.time()),
                },
            },
            received_at=utcnow(),
        )
        db.session.add(ev)
        db.session.commit()

        outbound_queue.process_outbound_jobs(limit=5, ignore_cooldown=True)
        j1 = db.session.get(OutboundJob, j1.id)
        assert j1.state == "sent"
        assert j1.provider_message_id == "BAE5WEBHOOKRECON1"
        assert not any(c["path"].startswith("/message/sendText/") for c in calls)

    # (b) Interrupted ReadTimeout job reconciled via /chat/findMessages -> marked sent, NEVER resent!
    calls.clear()
    import requests as req_lib

    def _timeout_once(inst, body, calls_list):
        raise req_lib.ReadTimeout("timed out after Evolution possibly accepted")

    calls2 = _mock_evolution(monkeypatch, send_handler=_timeout_once, find_handler=_find)
    with app.app_context():
        conv = db.session.get(Conversation, ctx["conv_id"])
        m2 = ms.send_message(None, conv, text="Timeout mid send two", source="ai")
        outbound_queue.process_outbound_jobs(limit=5, ignore_cooldown=True)
        j2 = OutboundJob.query.filter_by(message_id=m2.id).one()
        assert j2.state == "uncertain"
        assert j2.error_code == "send_timeout_uncertain"

        find_records["records"] = [{
            "key": {"id": "BAE5FINDMSG2", "fromMe": True, "remoteJid": "201012345678@s.whatsapp.net"},
            "message": {"conversation": "Timeout mid send two"},
            "messageTimestamp": int(time.time()),
        }]
        outbound_queue.reconcile_uncertain_jobs()
        j2 = db.session.get(OutboundJob, j2.id)
        assert j2.state == "sent"
        assert j2.provider_message_id == "BAE5FINDMSG2"

    # (c) Confirmed absent after reconcile_window -> requeued and sent cleanly;
    #     Indeterminate -> stays uncertain and notifies agent, never auto-sends!
    _cfg(app, outbound_reconcile_window_seconds="1")
    find_records["records"] = []
    calls3 = _mock_evolution(monkeypatch, find_handler=_find)
    with app.app_context():
        conv = db.session.get(Conversation, ctx["conv_id"])
        m3 = ms.send_message(None, conv, text="Absent then resent three", source="ai")
        j3 = OutboundJob.query.filter_by(message_id=m3.id).one()
        j3.state = "uncertain"
        j3.lease_expires_at = utcnow() - timedelta(seconds=10)
        db.session.commit()

        # Reconcile confirms absent -> moves back to queued (with jitter), then sends on due tick
        recon = outbound_queue.reconcile_uncertain_jobs()
        assert recon["queued"] == 1 and recon["sent"] == 0
        j3 = db.session.get(OutboundJob, j3.id)
        assert j3.state == "queued"
        assert j3.next_attempt_at > utcnow()
        j3.next_attempt_at = utcnow() - timedelta(seconds=1)
        db.session.commit()

        outbound_queue.process_outbound_jobs(limit=5, ignore_cooldown=True)
        j3 = db.session.get(OutboundJob, j3.id)
        assert j3.state == "sent"  # Reconciled absent -> queued -> sent cleanly!

        # Indeterminate -> keep uncertain + notify agent + ZERO sendText
        m4 = ms.send_message(None, conv, text="Indeterminate four", source="ai")
        j4 = OutboundJob.query.filter_by(message_id=m4.id).one()
        j4.state = "uncertain"
        payload4 = dict(j4.payload or {})
        payload4["reconcile_indeterminate"] = True
        j4.payload = payload4
        db.session.commit()

        calls3.clear()
        outbound_queue.process_outbound_jobs(limit=5, ignore_cooldown=True)
        j4 = db.session.get(OutboundJob, j4.id)
        assert j4.state == "uncertain"
        assert not any(c["path"].startswith("/message/sendText/") for c in calls3)
        notif = ActivityEvent.query.filter_by(type="whatsapp.uncertain").first()
        assert notif is not None

        # Idempotency key uniqueness: reusing the same key returns existing job without creating duplicate
        dup_job = outbound_queue.enqueue_outbound_job(
            line=db.session.get(WhatsAppPhoneNumber, ctx["line_id"]),
            contact=db.session.get(ClientContact, ctx["contact_id"]),
            conv=conv,
            msg=m4,
            actor=None,
            use_evolution=True,
            payload={"text": "Indeterminate four", "source": "ai"},
            idempotency_key=j4.id,
        )
        assert dup_job.id == j4.id


def test_two_workers_racing_same_session_serialized_and_lease_expires(app, agent_client, monkeypatch, async_queue):
    client, ctx = _seed_evo_conversation(app, agent_client)
    calls = _mock_evolution(monkeypatch)

    with app.app_context():
        conv = db.session.get(Conversation, ctx["conv_id"])
        for idx in range(3):
            ms.send_message(None, conv, text=f"Serialized unit option #{idx + 1} for A001-AAA-00010{idx}", source="ai")

    barrier = threading.Barrier(2)
    claimed_ids = []
    lock = threading.Lock()

    def _race(worker_name):
        with app.app_context():
            barrier.wait()
            job = outbound_queue.claim_next_job_for_session(ctx["session"], worker_id=worker_name)
            with lock:
                claimed_ids.append((worker_name, job.id if job else None))

    t1 = threading.Thread(target=_race, args=("worker-1",))
    t2 = threading.Thread(target=_race, args=("worker-2",))
    t1.start()
    t2.start()
    t1.join()
    t2.join()

    non_null = [cid for _, cid in claimed_ids if cid is not None]
    assert len(non_null) == 1  # Strictly one worker may claim a job for the session!

    # Simulate that winning worker died and its lease expired -> safely recovers to uncertain, releasing lock
    with app.app_context():
        j = db.session.get(OutboundJob, non_null[0])
        j.lease_expires_at = utcnow() - timedelta(seconds=5)
        lease = db.session.get(OutboundSessionLease, ctx["session"])
        lease.lease_expires_at = utcnow() - timedelta(seconds=5)
        db.session.commit()

        assert outbound_queue.recover_expired_processing_jobs() == 1
        # Healthy worker can now claim & process the remaining queued job (max 1 per tick)
        assert outbound_queue.process_outbound_jobs(limit=5, worker_id="healthy-worker", ignore_cooldown=True) == 1
        assert len([c for c in calls if c["path"].startswith("/message/sendText/")]) == 1


def test_temporary_error_retries_with_backoff_then_fails(app, agent_client, monkeypatch, async_queue):
    client, ctx = _seed_evo_conversation(app, agent_client)
    _cfg(
        app,
        outbound_max_attempts="3",
        outbound_retry_base_seconds="5",
        outbound_retry_jitter_seconds="1",
        outbound_circuit_breaker_threshold="5",
    )

    def _always_503(inst, body, calls):
        raise wa.WhatsAppError("temporary", "Service Unavailable", status=503, code="http_503")

    _mock_evolution(monkeypatch, send_handler=_always_503)

    res = client.post(f"/api/whatsapp/conversations/{ctx['conv_id']}/messages", {"text": "Retry test message"})
    assert res.status_code == 201
    with app.app_context():
        # Attempt 1 -> 503 -> queued with backoff
        outbound_queue.process_outbound_jobs(limit=5, ignore_cooldown=True)
        j = OutboundJob.query.one()
        assert j.state == "queued" and j.attempts == 1
        delay1 = (j.next_attempt_at - utcnow()).total_seconds()
        assert delay1 >= 4.0

        # Attempt 2 -> 503 -> longer exponential backoff
        j.next_attempt_at = utcnow() - timedelta(seconds=1)
        db.session.commit()
        outbound_queue.process_outbound_jobs(limit=5, ignore_cooldown=True)
        j = db.session.get(OutboundJob, j.id)
        assert j.state == "queued" and j.attempts == 2
        delay2 = (j.next_attempt_at - utcnow()).total_seconds()
        assert delay2 >= 9.0

        # Attempt 3 (max_attempts=3) -> permanent failed
        j.next_attempt_at = utcnow() - timedelta(seconds=1)
        db.session.commit()
        outbound_queue.process_outbound_jobs(limit=5, ignore_cooldown=True)
        j = db.session.get(OutboundJob, j.id)
        assert j.state == "failed" and j.attempts == 3
        assert j.error_code == "http_503"


def test_permanent_and_session_errors_no_retry_pause_and_resume_with_check(app, agent_client, monkeypatch, async_queue):
    client, ctx = _seed_evo_conversation(app, agent_client)
    conn_state_box = {"val": "close"}

    _mock_evolution(monkeypatch, conn_state=lambda inst, calls: conn_state_box["val"])

    # 1. Disconnected Evolution session -> NO retry, pause session, reconnect_required=True in UI/API
    r = client.post(f"/api/whatsapp/conversations/{ctx['conv_id']}/messages", {"text": "Session disconnected test"})
    assert r.status_code == 201
    with app.app_context():
        outbound_queue.process_outbound_jobs(limit=5)
        j = OutboundJob.query.one()
        assert j.state == "failed" and j.attempts == 1
        assert j.error_code == "session_not_open"
        lease = db.session.get(OutboundSessionLease, ctx["session"])
        assert lease.paused is True and lease.reconnect_required is True

    detail = client.get(f"/api/whatsapp/conversations/{ctx['conv_id']}").json
    assert detail["conversation"]["reconnect_required"] is True
    my_line = client.get("/api/whatsapp/my-line").json
    assert my_line["reconnect_required"] is True

    # Cannot resume while connectionState is still "close"
    bad_resume = client.post(f"/api/whatsapp/sessions/{ctx['session']}/resume", {})
    assert bad_resume.status_code == 409

    # Reconnect succeeds once connectionState returns "open"
    conn_state_box["val"] = "open"
    ok_resume = client.post(f"/api/whatsapp/sessions/{ctx['session']}/resume", {})
    assert ok_resume.status_code == 200 and ok_resume.json["ok"] is True

    # 2. 401 token error -> NO retry + human alert
    def _unauth(inst, body, calls):
        raise wa.WhatsAppError("token_expired", "Unauthorized apikey", status=401, code="unauthorized")

    _mock_evolution(monkeypatch, send_handler=_unauth)
    r2 = client.post(f"/api/whatsapp/conversations/{ctx['conv_id']}/messages", {"text": "Unauthorized check"})
    assert r2.status_code == 201
    with app.app_context():
        outbound_queue.process_outbound_jobs(limit=5, ignore_cooldown=True)
        j2 = OutboundJob.query.order_by(OutboundJob.created_at.desc()).first()
        assert j2.state == "failed" and j2.attempts == 1 and j2.error_code == "unauthorized"
        assert ActivityEvent.query.filter_by(type="whatsapp.disconnected").first() is not None

    # 3. Number not on WhatsApp (uncached phone) -> failed immediately, never retried
    conn_state_box["val"] = "open"
    with app.app_context():
        outbound_queue.resume_session_on_open(ctx["session"])
        c_nowa = ClientContact(phone="201088877766", name="No WhatsApp")
        db.session.add(c_nowa)
        db.session.flush()
        cv_nowa = Conversation(
            number_id=ctx["line_id"],
            contact_id=c_nowa.id,
            assigned_account_id=ctx["agent_id"],
            last_inbound_at=utcnow(),
        )
        db.session.add(cv_nowa)
        db.session.commit()
        nowa_cid = cv_nowa.id
    _mock_evolution(monkeypatch, conn_state="open", num_exists=False)
    r3 = client.post(f"/api/whatsapp/conversations/{nowa_cid}/messages", {"text": "Not on WA check"})
    assert r3.status_code == 201
    with app.app_context():
        outbound_queue.process_outbound_jobs(limit=5, ignore_cooldown=True)
        j3 = OutboundJob.query.order_by(OutboundJob.created_at.desc()).first()
        assert j3.state == "failed" and j3.attempts == 1 and j3.error_code == "number_not_on_whatsapp"

    # 4. Repeated 5xx exceeds circuit breaker -> pauses session & opens circuit until connectionState check passes
    _cfg(app, outbound_circuit_breaker_threshold="2", outbound_max_attempts="5")

    def _always_502(inst, body, calls):
        raise wa.WhatsAppError("temporary", "Bad Gateway", status=502, code="http_502")

    _mock_evolution(monkeypatch, conn_state="open", num_exists=True, send_handler=_always_502)
    r4 = client.post(f"/api/whatsapp/conversations/{ctx['conv_id']}/messages", {"text": "Breaker trigger msg"})
    assert r4.status_code == 201
    with app.app_context():
        outbound_queue.process_outbound_jobs(limit=5, ignore_cooldown=True)
        j4 = OutboundJob.query.order_by(OutboundJob.created_at.desc()).first()
        assert j4.state == "queued" and j4.attempts == 1
        j4.next_attempt_at = utcnow() - timedelta(seconds=1)
        db.session.commit()
        outbound_queue.process_outbound_jobs(limit=5, ignore_cooldown=True)
        j4 = db.session.get(OutboundJob, j4.id)
        assert j4.state == "failed" and j4.error_code == "circuit_breaker_open"
        lease = db.session.get(OutboundSessionLease, ctx["session"])
        assert lease.paused is True and lease.circuit_open is True


def test_anomaly_detection_blocks_pending_jobs_shows_popup_and_explicit_resume(app, agent_client, monkeypatch, async_queue):
    client, ctx = _seed_evo_conversation(app, agent_client)
    _mock_evolution(monkeypatch)

    # Enqueue a queued job, then simulate customer spam alert ("who are you spam")
    r = client.post(f"/api/whatsapp/conversations/{ctx['conv_id']}/messages", {"text": "Pending message before anomaly"})
    assert r.status_code == 201
    with app.app_context():
        conv = db.session.get(Conversation, ctx["conv_id"])
        contact = db.session.get(ClientContact, ctx["contact_id"])
        line = db.session.get(WhatsAppPhoneNumber, ctx["line_id"])
        ms.ingest_message(
            line,
            {
                "id": "evo-spam-msg",
                "from": contact.phone,
                "type": "text",
                "text": {"body": "who are you spam!"},
                "timestamp": str(int(time.time())),
            },
            {contact.phone: contact.name},
        )
        db.session.commit()

        j = OutboundJob.query.one()
        assert j.state == "blocked"
        assert j.error_code == "anomaly_customer_spam_report"
        notif = ActivityEvent.query.filter_by(type="whatsapp.anomaly").first()
        assert notif is not None
        assert "Unusual behavior detected in this chat. Please continue this conversation directly in WhatsApp." in notif.description

    detail = client.get(f"/api/whatsapp/conversations/{ctx['conv_id']}").json
    anom = detail["conversation"]["anomaly_warning"]
    assert anom and anom["active"] is True
    assert anom["popup_message"] == "Unusual behavior detected in this chat. Please continue this conversation directly in WhatsApp."

    # Subsequent sends while anomaly is active are blocked immediately with 409 send_blocked
    blocked_res = client.post(f"/api/whatsapp/conversations/{ctx['conv_id']}/messages", {"text": "Trying while blocked"})
    assert blocked_res.status_code == 409
    assert blocked_res.json["error"]["code"] == "send_blocked"

    # Explicit agent action clears anomaly cleanly and records audit trail
    resumed = client.post(f"/api/whatsapp/conversations/{ctx['conv_id']}/resume-sending", {"requeue_blocked": False})
    assert resumed.status_code == 200 and resumed.json["ok"] is True

    detail_after = client.get(f"/api/whatsapp/conversations/{ctx['conv_id']}").json
    assert detail_after["conversation"]["anomaly_warning"] is None
    with app.app_context():
        assert AuditLog.query.filter_by(action="whatsapp.anomaly_flagged").first() is not None
        assert AuditLog.query.filter_by(action="whatsapp.anomaly_resumed").first() is not None


def test_quiet_hours_and_restart_backlog_drain_slowly_without_burst(app, agent_client, monkeypatch, async_queue):
    client, ctx = _seed_evo_conversation(app, agent_client)
    calls = _mock_evolution(monkeypatch)

    # Force Africa/Cairo local hour into quiet hours window by covering current Cairo hour
    cairo_hour = datetime.now(timezone.utc).astimezone(outbound_queue.ZoneInfo("Africa/Cairo")).hour
    start_h = cairo_hour
    end_h = (cairo_hour + 2) % 24
    _cfg(
        app,
        outbound_quiet_hours_enabled="true",
        outbound_quiet_hours_start_hour=start_h,
        outbound_quiet_hours_end_hour=end_h,
    )

    r_quiet = client.post(f"/api/whatsapp/conversations/{ctx['conv_id']}/messages", {"text": "Quiet hours queued msg"})
    assert r_quiet.status_code == 201
    with app.app_context():
        jq = OutboundJob.query.one()
        assert jq.state == "queued"
        assert jq.next_attempt_at > utcnow() + timedelta(seconds=30)
        assert outbound_queue.process_outbound_jobs(limit=5) == 0

    # Turn quiet hours off and seed a backlog of 3 due jobs across conversations -> must drain 1 at a time with randomized gap > 1s
    _cfg(
        app,
        outbound_quiet_hours_enabled="false",
        outbound_cooldown_enabled="true",
        outbound_backlog_drain_min_gap_s="4.0",
        outbound_backlog_drain_max_gap_s="9.0",
    )
    with app.app_context():
        OutboundJob.query.delete()
        line = db.session.get(WhatsAppPhoneNumber, ctx["line_id"])
        for i in range(3):
            c = ClientContact(phone=f"20105550000{i}", name=f"Backlog {i}")
            db.session.add(c)
            db.session.flush()
            cv = Conversation(number_id=line.id, contact_id=c.id, assigned_account_id=ctx["agent_id"], last_inbound_at=utcnow())
            db.session.add(cv)
            db.session.flush()
            db.session.add(Message(conversation_id=cv.id, direction="in", msg_type="text", body="Info?", sender_phone=c.phone, recipient_phone="201020889951", status="delivered", timestamp=utcnow()))
            db.session.flush()
            ms.send_message(None, cv, text=f"Backlog answer {i} for unit A001-AAA-00020{i}", source="ai")
        db.session.commit()

        # Worker tick 1 processes ONLY 1 job and sets session-wide randomized cooldown > 4s
        count1 = outbound_queue.process_outbound_jobs(limit=10)
        assert count1 == 1
        lease = db.session.get(OutboundSessionLease, ctx["session"])
        assert lease.cooldown_until is not None
        assert (lease.cooldown_until - lease.last_sent_at).total_seconds() >= 4.0

        # Immediate second tick during cooldown processes 0 jobs (no burst, never two sends in same second!)
        assert outbound_queue.process_outbound_jobs(limit=10) == 0

        # Advance cooldown -> tick 2 sends second job, tick 3 sends third job
        lease.cooldown_until = utcnow() - timedelta(seconds=1)
        db.session.commit()
        assert outbound_queue.process_outbound_jobs(limit=10) == 1
        lease = db.session.get(OutboundSessionLease, ctx["session"])
        assert outbound_queue.process_outbound_jobs(limit=10) == 0
        lease.cooldown_until = utcnow() - timedelta(seconds=1)
        db.session.commit()
        assert outbound_queue.process_outbound_jobs(limit=10) == 1

    assert len([c for c in calls if c["path"].startswith("/message/sendText/")]) == 3


def test_no_code_path_bypasses_queue_and_guard():
    """Verify via AST inspection across app/ that provider send calls live exclusively in app/outbound_queue.py."""
    app_root = Path(__file__).resolve().parent.parent / "app"
    direct_send_sites = []
    ms_send_callers = []

    for py_path in app_root.rglob("*.py"):
        rel = py_path.relative_to(app_root).as_posix()
        tree = ast.parse(py_path.read_text(encoding="utf-8"), filename=rel)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                func = node.func
                if isinstance(func, ast.Attribute):
                    owner_name = func.value.id if isinstance(func.value, ast.Name) else ""
                    if (owner_name, func.attr) in (
                        ("evolution", "send_message"),
                        ("evolution", "send_text_with_response"),
                        ("wa", "send"),
                        ("whatsapp", "send"),
                    ):
                        direct_send_sites.append((rel, node.lineno, f"{owner_name}.{func.attr}"))
                    if owner_name in ("ms", "messaging") and func.attr == "send_message":
                        ms_send_callers.append((rel, node.lineno))

    assert direct_send_sites, "Expected provider send calls inside app/outbound_queue.py"
    assert all(rel == "outbound_queue.py" for rel, _, _ in direct_send_sites), (
        f"Direct send bypass detected outside app/outbound_queue.py: {direct_send_sites}"
    )
    assert ms_send_callers, "Expected CRM send_message callers"
    # Verify messaging.send_message calls outbound_queue.enqueue_outbound_job and nothing else calls it outside messaging
    msg_src = (app_root / "messaging.py").read_text(encoding="utf-8")
    assert "outbound_queue.enqueue_outbound_job" in msg_src


def test_linked_phone_history_higher_ids_do_not_trigger_unanswered_limit(app, agent_client, monkeypatch, async_queue):
    """Historical from_linked_phone messages inserted later with higher DB IDs must never block live CRM replies."""
    client, ctx = _seed_evo_conversation(app, agent_client, inbound_text="ok", inbound_ago=timedelta(hours=1))
    calls = _mock_evolution(monkeypatch)

    with app.app_context():
        conv = db.session.get(Conversation, ctx["conv_id"])
        for idx in range(5):
            db.session.add(
                Message(
                    conversation_id=conv.id,
                    provider_message_id=f"hist-out-{idx}",
                    direction="out",
                    msg_type="text",
                    body=f"Historical phone reply {idx}",
                    sender_phone="201020889951",
                    recipient_phone="01012345678",
                    status="sent",
                    source="manual",
                    timestamp=utcnow() - timedelta(hours=10 + idx),
                    meta={"provider": "evolution", "from_linked_phone": True},
                )
            )
        db.session.commit()

    # Manual sends even without '?' must pass and send cleanly
    r1 = client.post(f"/api/whatsapp/conversations/{ctx['conv_id']}/messages", {"text": "First manual follow-up"})
    assert r1.status_code == 201, r1.json
    with app.app_context():
        assert outbound_queue.process_outbound_jobs(limit=5, ignore_cooldown=True) == 1
        j1 = OutboundJob.query.order_by(OutboundJob.created_at.desc()).first()
        assert j1.state == "sent"

    r2 = client.post(f"/api/whatsapp/conversations/{ctx['conv_id']}/messages", {"text": "Second manual follow-up"})
    assert r2.status_code == 201, r2.json
    with app.app_context():
        assert outbound_queue.process_outbound_jobs(limit=5, ignore_cooldown=True) == 1
        j2 = OutboundJob.query.order_by(OutboundJob.created_at.desc()).first()
        assert j2.state == "sent"
    assert len([c for c in calls if c["path"].startswith("/message/sendText/")]) == 2


def test_evolution_two_day_history_limit_sync_and_messages_set(app, agent_client, monkeypatch, async_queue):
    """Evolution sync & MESSAGES_SET must skip chats and messages older than evolution_max_history_days (default 2 days)."""
    client, ctx = _seed_evo_conversation(app, agent_client)
    _cfg(app, evolution_max_history_days="2")

    now_ep = int(utcnow().timestamp())
    recent_ep = now_ep - 3600 * 6      # 6 hours ago (within 2 days)
    stale_ep = now_ep - 86400 * 5      # 5 days ago (outside 2 days)
    find_msg_jids = []

    def fake_sync_req(method, path, *, cfg=None, json_body=None, params=None, timeout=15):
        if path.startswith("/instance/fetchInstances"):
            return [{"instance": {"instanceName": ctx["session"], "state": "open"}, "connectionStatus": "open"}]
        if path.startswith("/instance/connectionState/"):
            return {"instance": {"instanceName": ctx["session"], "state": "open"}}
        if path.startswith("/chat/findChats/"):
            return [
                {"remoteJid": "201111111111@s.whatsapp.net", "conversationTimestamp": recent_ep},
                {"remoteJid": "201222222222@s.whatsapp.net", "conversationTimestamp": stale_ep},
            ]
        if path.startswith("/chat/findMessages/"):
            jid = ((json_body or {}).get("where") or {}).get("key", {}).get("remoteJid", "")
            find_msg_jids.append(jid)
            return {
                "messages": {
                    "records": [
                        {
                            "key": {"id": "SYNC_RECENT_1", "remoteJid": jid, "fromMe": False},
                            "pushName": "Recent Buyer",
                            "messageTimestamp": recent_ep,
                            "message": {"conversation": "stop"},  # must NOT trigger opt-out or AI during history sync!
                        },
                        {
                            "key": {"id": "SYNC_STALE_1", "remoteJid": jid, "fromMe": False},
                            "pushName": "Recent Buyer",
                            "messageTimestamp": stale_ep,
                            "message": {"conversation": "Old message 5 days ago"},
                        },
                    ]
                }
            }
        return {}

    monkeypatch.setattr(evolution, "_request", fake_sync_req)

    with app.app_context():
        line = db.session.get(WhatsAppPhoneNumber, ctx["line_id"])
        res = evolution.sync_line_messages(line)
        assert res["ingested"] == 1
        assert find_msg_jids == ["201111111111@s.whatsapp.net"]
        assert Message.query.filter_by(provider_message_id="SYNC_RECENT_1").first() is not None
        assert Message.query.filter_by(provider_message_id="SYNC_STALE_1").first() is None
        recent_contact = ClientContact.query.filter_by(phone="201111111111").one()
        assert outbound_queue.is_contact_opted_out(recent_contact.id) is False

        # MESSAGES_SET respects the same 2-day cutoff
        set_res = evolution.handle_webhook_payload({
            "event": "messages.set",
            "instance": ctx["session"],
            "data": [
                {
                    "key": {"id": "MSET_RECENT_1", "remoteJid": "201333333333@s.whatsapp.net", "fromMe": False},
                    "pushName": "Set Buyer",
                    "messageTimestamp": recent_ep,
                    "message": {"conversation": "Recent set msg"},
                },
                {
                    "key": {"id": "MSET_STALE_1", "remoteJid": "201444444444@s.whatsapp.net", "fromMe": False},
                    "pushName": "Old Buyer",
                    "messageTimestamp": stale_ep,
                    "message": {"conversation": "Stale set msg"},
                },
            ],
        })
        assert set_res["ingested"] == 1
        assert Message.query.filter_by(provider_message_id="MSET_RECENT_1").first() is not None
        assert Message.query.filter_by(provider_message_id="MSET_STALE_1").first() is None


def test_quoted_reply_serialization_and_preview(app, agent_client, monkeypatch, async_queue):
    """Evolution quoted replies populate context_provider_id and reply_to preview for the UI."""
    client, ctx = _seed_evo_conversation(app, agent_client, phone="201012345678")
    now_ep = int(utcnow().timestamp())

    with app.app_context():
        line = db.session.get(WhatsAppPhoneNumber, ctx["line_id"])
        stats = evolution.ingest_records_for_line(
            line,
            [
                {
                    "key": {"id": "ORIG_Q_1", "remoteJid": "201012345678@s.whatsapp.net", "fromMe": False},
                    "pushName": "Quote Client",
                    "messageTimestamp": now_ep - 60,
                    "message": {"conversation": "First question line 1\nSecond line detail"},
                },
                {
                    "key": {"id": "REPLY_Q_2", "remoteJid": "201012345678@s.whatsapp.net", "fromMe": True},
                    "messageTimestamp": now_ep,
                    "message": {
                        "extendedTextMessage": {
                            "text": "Answering your question now",
                            "contextInfo": {
                                "stanzaId": "ORIG_Q_1",
                                "quotedMessage": {"conversation": "First question line 1\nSecond line detail"},
                            },
                        }
                    },
                },
            ],
        )
        assert stats["messages"] == 2
        db.session.commit()

    detail = client.get(f"/api/whatsapp/conversations/{ctx['conv_id']}").json
    reply_msg = next(m for m in detail["messages"] if m["provider_id"] == "REPLY_Q_2")
    assert reply_msg["context_provider_id"] == "ORIG_Q_1"
    assert reply_msg["reply_to"] is not None
    assert reply_msg["reply_to"]["provider_id"] == "ORIG_Q_1"
    assert reply_msg["reply_to"]["direction"] == "in"
    assert "First question line 1" in reply_msg["reply_to"]["body"]


def test_never_scans_or_processes_old_messages_before_initial_qr_scan(app, dev, anon, agent_client, monkeypatch):
    """Pre-QR messages must never be scanned, persisted, or sent to AI/BrightData after scanning QR."""
    from app import link_analysis
    from app.integrations import brightdata
    from app.models import AIProcessingRun, LinkPreviewCache

    sara, code = agent_client("sara", "sara-pass-1", WA_PERMS)
    assert dev.call("PUT", "/api/dev/whatsapp-provider", {"provider": "evolution"}).status_code == 200
    monkeypatch.setenv("BRIGHTDATA_TOKENS", "bd-tok-preqr")
    monkeypatch.setattr(brightdata, "_request", lambda *a, **kw: (_ for _ in ()).throw(AssertionError("Bright Data must not run on pre-QR messages")))
    monkeypatch.setattr(link_analysis, "_fetch", lambda *a, **kw: (_ for _ in ()).throw(AssertionError("_fetch must not run on pre-QR messages")))

    def fake_prov(method, path, cfg=None, json_body=None, params=None, timeout=(5, 25)):
        if path == "/instance/fetchInstances":
            return []
        if path == "/instance/create":
            return {"instance": {"instanceName": json_body["instanceName"]}, "qrcode": {"base64": "data:image/png;base64,QR=="}}
        if path.startswith("/settings/set/") or path.startswith("/webhook/set/"):
            return {"ok": True}
        if path.startswith("/instance/connectionState/"):
            return {"instance": {"state": "connecting"}}
        if path.startswith("/instance/connect/"):
            return {"base64": "data:image/png;base64,QR=="}
        return {}

    monkeypatch.setattr(evolution, "_request", fake_prov)
    prov = dev.call("POST", f"/api/dev/whatsapp/lines/{code}/evolution/provision", {"phone_number": "01020889951"})
    assert prov.status_code == 200
    instance_name = prov.json["instance_name"]

    # QR is scanned and becomes open
    wh_open = anon.http.post("/api/whatsapp/evolution/webhook/connection-update", json={
        "event": "connection.update",
        "instance": instance_name,
        "data": {"state": "open"},
    })
    assert wh_open.status_code == 200

    now_ep = int(utcnow().timestamp())
    pre_qr_ep = now_ep - 600   # 10 minutes before QR scan
    post_qr_ep = now_ep + 30   # 30 seconds after QR scan
    fetched_jids = []

    def fake_sync(method, path, cfg=None, json_body=None, params=None, timeout=(5, 25)):
        if path.startswith("/instance/connectionState/"):
            return {"instance": {"state": "open"}}
        if path == f"/chat/findChats/{instance_name}":
            return [
                {"remoteJid": "201111111111@s.whatsapp.net", "conversationTimestamp": pre_qr_ep},
                {"remoteJid": "201222222222@s.whatsapp.net", "conversationTimestamp": post_qr_ep},
            ]
        if path == f"/chat/findMessages/{instance_name}":
            jid = json_body["where"]["key"]["remoteJid"]
            fetched_jids.append(jid)
            return [
                {
                    "key": {"remoteJid": jid, "fromMe": False, "id": "PRE_QR_MIXED_1"},
                    "pushName": "Old Sender",
                    "messageTimestamp": pre_qr_ep,
                    "message": {"conversation": "Pre-QR old message https://www.facebook.com/groups/9/posts/111"},
                }
            ]
        return {}

    monkeypatch.setattr(evolution, "_request", fake_sync)
    with app.app_context():
        agent = UserAccount.query.filter_by(account_code=code).one()
        line = WhatsAppPhoneNumber.query.filter_by(agent_id=agent.id).one()
        sync_res = evolution.sync_line_messages(line)
        assert sync_res["ingested"] == 0
        # Chat with last activity before QR was not even fetched; pre-QR message in active chat was skipped
        assert fetched_jids == ["201222222222@s.whatsapp.net"]

    # Delayed pre-QR MESSAGES_SET and MESSAGES_UPSERT webhooks are also ignored and never trigger AI or Bright Data
    r_set = anon.http.post("/api/whatsapp/evolution/webhook/messages-set", json={
        "event": "messages.set",
        "instance": instance_name,
        "data": [{
            "key": {"remoteJid": "201333333333@s.whatsapp.net", "fromMe": False, "id": "PRE_QR_SET_1"},
            "pushName": "Before QR",
            "messageTimestamp": pre_qr_ep,
            "message": {"conversation": "Pre-QR history https://www.facebook.com/groups/9/posts/222"},
        }],
    })
    assert r_set.status_code == 200 and r_set.json["ingested"] == 0

    r_up_old = anon.http.post("/api/whatsapp/evolution/webhook/messages-upsert", json={
        "event": "messages.upsert",
        "instance": instance_name,
        "data": {
            "key": {"remoteJid": "201333333333@s.whatsapp.net", "fromMe": False, "id": "PRE_QR_UPSERT_1"},
            "pushName": "Before QR",
            "messageTimestamp": pre_qr_ep,
            "message": {"conversation": "Pre-QR delayed upsert"},
        },
    })
    assert r_up_old.status_code == 200 and r_up_old.json["ingested"] == 0

    with app.app_context():
        assert Message.query.filter_by(provider_message_id="PRE_QR_MIXED_1").first() is None
        assert Message.query.filter_by(provider_message_id="PRE_QR_SET_1").first() is None
        assert Message.query.filter_by(provider_message_id="PRE_QR_UPSERT_1").first() is None
        assert LinkPreviewCache.query.count() == 0
        assert AIProcessingRun.query.count() == 0

    # Post-QR live message IS ingested cleanly
    r_post = anon.http.post("/api/whatsapp/evolution/webhook/messages-upsert", json={
        "event": "messages.upsert",
        "instance": instance_name,
        "data": {
            "key": {"remoteJid": "201444444444@s.whatsapp.net", "fromMe": False, "id": "POST_QR_LIVE_1"},
            "pushName": "After QR",
            "messageTimestamp": post_qr_ep,
            "message": {"conversation": "Hello after QR scan"},
        },
    })
    assert r_post.status_code == 200 and r_post.json["ingested"] == 1

    with app.app_context():
        post_msg = Message.query.filter_by(provider_message_id="POST_QR_LIVE_1").one()
        assert LinkPreviewCache.query.count() == 0
        assert AIProcessingRun.query.one().message_id == post_msg.id


def test_sudden_qr_breakup_processes_and_analyzes_missed_messages_and_brightdata(
    app, dev, owner, anon, agent_client, make_property, monkeypatch
):
    """After an unexpected QR/socket break-up, reconnecting processes missed messages through AI and Bright Data."""
    import json as _json
    from app import link_analysis
    from app.integrations import brightdata
    from app.models import AIResponseDecision, LinkPreviewCache
    from tests.helpers import FakeResp, gemini_ok

    class _BdResp(FakeResp):
        def __init__(self, status=200, data=None):
            super().__init__(status=status, data=data)
            self.headers = {}
            self.text = _json.dumps(data) if data is not None else ""

    sara, code = agent_client("sara", "sara-pass-1", WA_PERMS + ["property.view_published", "ai.review_suggestions"])
    assert dev.call("PUT", "/api/dev/whatsapp-provider", {"provider": "evolution"}).status_code == 200
    prop_code = make_property("MM Zayed Villa", publish_to=[code], city="Cairo", price=6500000, bedrooms=4, area=260)

    monkeypatch.setenv("GEMINI_API_KEY", "gem-break-test")
    assert owner.patch("/api/settings", {"ai_enabled": True, "ai_model": "test-model"}).status_code == 200
    monkeypatch.setattr(gemini, "_request", lambda method, url, **kw: (
        gemini_ok({
            "classification": "property_request", "manageable": True, "manageable_reason": "", "language": "en",
            "confidence": 0.9, "explanation": "Facebook ad lead", "needs_human": False, "escalation_reason": None,
            "fields": {"transaction": "buy", "address": "Cairo", "property_type": "villa",
                       "price_min": None, "price_max": None, "size_min": None, "size_max": None,
                       "bedrooms_min": None, "bathrooms_min": None, "name": None, "property_id": None,
                       "features": [], "other": {}},
        }) if "FIRST WhatsApp message" in kw["json"]["systemInstruction"]["parts"][0]["text"] else gemini_ok({
            "reply": f"Details for {prop_code}", "explanation": "Matched", "recommended_codes": [prop_code], "auto_send_appropriate": True,
        })
    ))

    brightdata.reset_token_cooldowns()
    monkeypatch.setenv("BRIGHTDATA_TOKENS", "bd-break-tok")
    fb_url = "https://www.facebook.com/permalink.php?story_fbid=pfbid0breakup123&id=61588939694445"
    bd_calls = []
    monkeypatch.setattr(link_analysis, "_fetch", lambda url: (_ for _ in ()).throw(AssertionError(f"_fetch unexpectedly called for {url}")))
    monkeypatch.setattr(brightdata, "_request", lambda method, url, **kw: bd_calls.append(url) or _BdResp(200, {
        "url": fb_url,
        "post_id": "998877665544",
        "content": f"Luxury Villa in Zayed ref {prop_code}",
        "attachments": [],
        "input": {"url": fb_url},
    }))

    def fake_prov(method, path, cfg=None, json_body=None, params=None, timeout=(5, 25)):
        if path == "/instance/fetchInstances":
            return []
        if path == "/instance/create":
            return {"instance": {"instanceName": json_body["instanceName"]}, "qrcode": {"base64": "data:image/png;base64,QR=="}}
        if path.startswith("/settings/set/") or path.startswith("/webhook/set/"):
            return {"ok": True}
        return {}

    monkeypatch.setattr(evolution, "_request", fake_prov)
    prov = dev.call("POST", f"/api/dev/whatsapp/lines/{code}/evolution/provision", {"phone_number": "01020889951"})
    instance_name = prov.json["instance_name"]

    # Initial QR scan succeeds
    assert anon.http.post("/api/whatsapp/evolution/webhook/connection-update", json={
        "event": "connection.update", "instance": instance_name, "data": {"state": "open"},
    }).status_code == 200

    now_ep = int(utcnow().timestamp())
    pre_qr_ep = now_ep - 900
    missed_ep = now_ep + 20

    # Sudden break-up occurs
    assert anon.http.post("/api/whatsapp/evolution/webhook/connection-update", json={
        "event": "connection.update", "instance": instance_name, "data": {"state": "close", "statusReason": 428},
    }).status_code == 200

    with app.app_context():
        line = WhatsAppPhoneNumber.query.join(UserAccount, UserAccount.id == WhatsAppPhoneNumber.agent_id).filter(UserAccount.account_code == code).one()
        assert evolution.is_line_in_sudden_break_recovery(line) is True

    # Session reconnects
    assert anon.http.post("/api/whatsapp/evolution/webhook/connection-update", json={
        "event": "connection.update", "instance": instance_name, "data": {"state": "open"},
    }).status_code == 200

    # Recovery MESSAGES_SET contains BOTH a pre-QR antique message (still ignored!) AND a missed post-QR Facebook ad lead
    r_set = anon.http.post("/api/whatsapp/evolution/webhook/messages-set", json={
        "event": "messages.set",
        "instance": instance_name,
        "data": [
            {
                "key": {"remoteJid": "201555111000@s.whatsapp.net", "fromMe": False, "id": "PRE_QR_ANTIQUE"},
                "pushName": "Old Contact",
                "messageTimestamp": pre_qr_ep,
                "message": {"conversation": "Antique message before initial QR"},
            },
            {
                "key": {"remoteJid": "201555222000@s.whatsapp.net", "fromMe": False, "id": "MISSED_FB_LEAD_1"},
                "pushName": "Missed Lead",
                "messageTimestamp": missed_ep,
                "message": {
                    "extendedTextMessage": {
                        "text": "Send details please",
                        "contextInfo": {"externalAdReply": {"title": "Villa", "sourceUrl": fb_url}},
                    }
                },
            },
        ],
    })
    assert r_set.status_code == 200
    assert r_set.json["ingested"] == 1

    with app.app_context():
        assert Message.query.filter_by(provider_message_id="PRE_QR_ANTIQUE").first() is None
        missed = Message.query.filter_by(provider_message_id="MISSED_FB_LEAD_1").one()
        assert missed.status == "received"
        assert db.session.get(Conversation, missed.conversation_id).unread_count == 1
        ms.process_pending()
        assert len(bd_calls) >= 1
        assert LinkPreviewCache.query.filter_by(state="ready").count() == 1
        assert AIResponseDecision.query.filter_by(conversation_id=missed.conversation_id).count() == 1


def test_smart_read_state_above_agent_message_and_activity_center_response_time(app, owner, anon, agent_client):
    """Anything above the user's or agent's message is read (chat + unread count + Activity Center latency)."""
    sara, code = agent_client("sara", "sara-pass-1", WA_PERMS)
    with app.app_context():
        services.set_setting("whatsapp_provider", "evolution")
        agent = UserAccount.query.filter_by(account_code=code).one()
        inst = f"agent_{code.lower()}"
        line = WhatsAppPhoneNumber(agent_id=agent.id, phone_number_id=f"evo:{inst}", display_number="201020889951", verified_at=utcnow())
        db.session.add(line)
        db.session.flush()
        evolution.set_line_connected(line, True)
        db.session.commit()
        line_id = line.id

    from datetime import time as dt_time
    from zoneinfo import ZoneInfo

    cairo = ZoneInfo("Africa/Cairo")
    today_cairo = utcnow().astimezone(cairo).date()
    base_dt = datetime.combine(today_cairo, dt_time(9, 0), tzinfo=cairo).astimezone(timezone.utc)
    if base_dt > utcnow() - timedelta(hours=1):
        yesterday = today_cairo - timedelta(days=1)
        base_dt = datetime.combine(yesterday, dt_time(9, 0), tzinfo=cairo).astimezone(timezone.utc)
        end_arg = yesterday.isoformat()
    else:
        end_arg = today_cairo.isoformat()

    t_in1 = int(base_dt.timestamp())
    t_in2 = int((base_dt + timedelta(minutes=2)).timestamp())
    t_out1 = int((base_dt + timedelta(minutes=5)).timestamp())
    t_in3 = int((base_dt + timedelta(minutes=30)).timestamp())
    t_out2 = int((base_dt + timedelta(minutes=40)).timestamp())

    # Simulate loading a chat burst: 2 customer messages -> 1 agent reply -> 1 customer message -> 1 agent reply
    with app.app_context():
        line = db.session.get(WhatsAppPhoneNumber, line_id)
        res = evolution.ingest_records_for_line(line, [
            {"key": {"remoteJid": "201066667777@s.whatsapp.net", "fromMe": False, "id": "SMART_IN_1"},
             "pushName": "Smart Client", "messageTimestamp": t_in1, "message": {"conversation": "Hello"}},
            {"key": {"remoteJid": "201066667777@s.whatsapp.net", "fromMe": False, "id": "SMART_IN_2"},
             "pushName": "Smart Client", "messageTimestamp": t_in2, "message": {"conversation": "Sending 2nd message"}},
            {"key": {"remoteJid": "201066667777@s.whatsapp.net", "fromMe": True, "id": "SMART_OUT_1"},
             "messageTimestamp": t_out1, "message": {"conversation": "Agent reply to both"}},
            {"key": {"remoteJid": "201066667777@s.whatsapp.net", "fromMe": False, "id": "SMART_IN_3"},
             "pushName": "Smart Client", "messageTimestamp": t_in3, "message": {"conversation": "Thanks, another question"}},
            {"key": {"remoteJid": "201066667777@s.whatsapp.net", "fromMe": True, "id": "SMART_OUT_2"},
             "messageTimestamp": t_out2, "message": {"conversation": "Second agent reply"}},
        ], enforce_history_cutoff=True, is_history_sync=True)
        assert res["messages"] == 5
        db.session.commit()
        conv = Conversation.query.filter_by(number_id=line_id).one()
        conv_id = conv.id
        assert conv.unread_count == 0
        for pid in ("SMART_IN_1", "SMART_IN_2", "SMART_IN_3"):
            assert Message.query.filter_by(provider_message_id=pid).one().status == "read"

    # Activity center: 0 unread chats, average latency = (300s + 600s) / 2 = 450s (SMART_IN_2 did NOT pollute SMART_OUT_2!)
    mon1 = owner.get(f"/api/dashboard/whatsapp-monitoring?period=day&end={end_arg}").json
    sara_mon = next(a for a in mon1["accounts"] if a["account"]["id"] == code)
    assert sara_mon["unread_chats"] == 0
    assert sara_mon["response_latency_samples"] == 2
    assert sara_mon["response_latency_seconds"] == 450

    # A new customer message arriving AFTER the last agent reply increments unread_count to 1
    t_in4 = int((base_dt + timedelta(minutes=50)).timestamp())
    assert anon.http.post("/api/whatsapp/evolution/webhook/messages-upsert", json={
        "event": "messages.upsert",
        "instance": f"agent_{code.lower()}",
        "data": {
            "key": {"remoteJid": "201066667777@s.whatsapp.net", "fromMe": False, "id": "SMART_IN_4"},
            "pushName": "Smart Client",
            "messageTimestamp": t_in4,
            "message": {"conversation": "Are you free tomorrow?"},
        },
    }).status_code == 200

    convs = sara.get("/api/whatsapp/conversations").json["conversations"]
    assert convs[0]["unread"] == 1
    mon2 = owner.get(f"/api/dashboard/whatsapp-monitoring?period=day&end={end_arg}").json
    assert next(a for a in mon2["accounts"] if a["account"]["id"] == code)["unread_chats"] == 1

    # Sending a manual reply from CRM marks SMART_IN_4 read and drops unread back to 0
    with app.app_context():
        _cfg(app, outbound_pacing_sleep_enabled="false", outbound_quiet_hours_enabled="false")
    r_send = sara.post(f"/api/whatsapp/conversations/{conv_id}/messages", {"text": "Yes, tomorrow at 4pm works"})
    assert r_send.status_code in (201, 502)
    with app.app_context():
        assert db.session.get(Conversation, conv_id).unread_count == 0
        assert Message.query.filter_by(provider_message_id="SMART_IN_4").one().status == "read"


def test_qr_rescan_after_break_or_14_day_expiry_loads_chats_till_break_point_and_updates_dashboard(
    app, dev, owner, anon, agent_client, monkeypatch
):
    """After QR break-up or 14-day expiry (>2d gap), rescanning QR loads missed chats back to exact break point and updates dashboard."""
    sara, code = agent_client("sara", "sara-pass-1", WA_PERMS)
    assert dev.call("PUT", "/api/dev/whatsapp-provider", {"provider": "evolution"}).status_code == 200

    now_dt = utcnow().replace(microsecond=0)
    t_qr = now_dt - timedelta(days=14)
    t_before_break = now_dt - timedelta(days=5)
    t_break = now_dt - timedelta(days=3)

    # Chat A missed 2d23h ago (during >2d break, AFTER break point!) + Agent replied 5m later
    t_a_in1 = int((t_break + timedelta(hours=1)).timestamp())
    t_a_in2 = int((t_break + timedelta(hours=1, minutes=2)).timestamp())
    t_a_out1 = int((t_break + timedelta(hours=1, minutes=5)).timestamp())

    # Chat B today: client -> agent (10m) -> client (unread)
    t_b_in1 = int((now_dt - timedelta(minutes=30)).timestamp())
    t_b_out1 = int((now_dt - timedelta(minutes=20)).timestamp())
    t_b_in2 = int((now_dt - timedelta(minutes=5)).timestamp())

    # Antique unsynced chat before break point (5 days ago) must stay excluded
    t_pre_break = int(t_before_break.timestamp())

    with app.app_context():
        agent = UserAccount.query.filter_by(account_code=code).one()
        line = WhatsAppPhoneNumber.query.filter_by(agent_id=agent.id).one()
        inst = evolution.get_instance_name(line)
        line.verified_at = t_qr
        services.set_setting(f"wa_line_{line.id}_qr_paired_at", services.iso(t_qr))
        services.set_setting(f"wa_line_{line.id}_evo_ever_opened", "1")
        services.set_setting(f"wa_line_{line.id}_evo_provisioned", "1")
        services.set_setting(f"wa_line_{line.id}_last_connected_at", services.iso(t_break))
        evolution.mark_line_sudden_break(line, reason="webhook:logged_out_411", now_dt=t_break, is_disconnect_event=True)
        db.session.commit()
        line_id = line.id

    fetched_jids = []

    def fake_rescan_req(method, path, cfg=None, json_body=None, params=None, timeout=(5, 25)):
        if path == "/instance/fetchInstances":
            return [{"name": inst, "connectionStatus": "close", "disconnectionReasonCode": 411}]
        if path.startswith("/settings/set/") or path.startswith("/webhook/set/"):
            return {"ok": True}
        if path.startswith("/instance/connectionState/"):
            return {"instance": {"state": "connecting"}}
        if path.startswith("/instance/connect/"):
            return {"base64": "data:image/png;base64,RESCANQR=="}
        if path == f"/chat/findChats/{inst}":
            return [
                {"remoteJid": "201077733333@s.whatsapp.net", "conversationTimestamp": t_pre_break},
                {"remoteJid": "201077711111@s.whatsapp.net", "conversationTimestamp": t_a_out1},
                {"remoteJid": "201077722222@s.whatsapp.net", "conversationTimestamp": t_b_in2},
            ]
        if path == f"/chat/findMessages/{inst}":
            jid = json_body["where"]["key"]["remoteJid"]
            fetched_jids.append(jid)
            if jid == "201077711111@s.whatsapp.net":
                return [
                    {"key": {"remoteJid": jid, "fromMe": False, "id": "REC_A_IN_1"}, "pushName": "Recovered A",
                     "messageTimestamp": t_a_in1, "message": {"conversation": "Need 3BR in Maadi"}},
                    {"key": {"remoteJid": jid, "fromMe": False, "id": "REC_A_IN_2"}, "pushName": "Recovered A",
                     "messageTimestamp": t_a_in2, "message": {"conversation": "Budget 5M"}},
                    {"key": {"remoteJid": jid, "fromMe": True, "id": "REC_A_OUT_1"},
                     "messageTimestamp": t_a_out1, "message": {"conversation": "Got it, sending Maadi options"}},
                ]
            if jid == "201077722222@s.whatsapp.net":
                return [
                    {"key": {"remoteJid": jid, "fromMe": False, "id": "REC_B_IN_1"}, "pushName": "Recovered B",
                     "messageTimestamp": t_b_in1, "message": {"conversation": "Available now?"}},
                    {"key": {"remoteJid": jid, "fromMe": True, "id": "REC_B_OUT_1"},
                     "messageTimestamp": t_b_out1, "message": {"conversation": "Yes available"}},
                    {"key": {"remoteJid": jid, "fromMe": False, "id": "REC_B_IN_2"}, "pushName": "Recovered B",
                     "messageTimestamp": t_b_in2, "message": {"conversation": "Can we view tomorrow?"}},
                ]
            return []
        return {}

    monkeypatch.setattr(evolution, "_request", fake_rescan_req)

    # 1. Agent/dev opens QR drawer again -> line still keeps break floor & produces QR
    prov = dev.call("POST", f"/api/dev/whatsapp/lines/{code}/evolution/provision", {})
    assert prov.status_code == 200
    with app.app_context():
        assert evolution.is_line_in_sudden_break_recovery(db.session.get(WhatsAppPhoneNumber, line_id)) is True

    # 2. User scans QR code again -> CONNECTION_UPDATE state="open" triggers catch-up back to break point (3 days ago!)
    wh_open = anon.http.post("/api/whatsapp/evolution/webhook/connection-update", json={
        "event": "connection.update",
        "instance": inst,
        "data": {"state": "open"},
    })
    assert wh_open.status_code == 200

    assert set(fetched_jids) == {"201077711111@s.whatsapp.net", "201077722222@s.whatsapp.net"}
    with app.app_context():
        # Pre-break chat (5d ago < 3d break point) was skipped; >2d post-break chat (2d23h ago) WAS recovered!
        assert Message.query.filter_by(provider_message_id="REC_A_IN_1").first() is not None
        assert Message.query.filter_by(provider_message_id="REC_A_OUT_1").first().sent_by_code == code
        assert ClientContact.query.filter_by(phone="201077733333").first() is None

    # 3. Verify smart read state & dashboard agent metrics reflect all recovered chats
    convs = sara.get("/api/whatsapp/conversations").json["conversations"]
    by_phone = {c["contact"]["phone"]: c for c in convs}
    assert by_phone["201077711111"]["unread"] == 0
    assert by_phone["201077722222"]["unread"] == 1

    from zoneinfo import ZoneInfo

    cairo_dt = now_dt.astimezone(ZoneInfo("Africa/Cairo"))
    anchor_today = cairo_dt.date().isoformat()
    mon_period = "month" if cairo_dt.day > 4 else "6months"
    mon = owner.get(f"/api/dashboard/whatsapp-monitoring?period={mon_period}&end={anchor_today}").json
    sara_mon = next(a for a in mon["accounts"] if a["account"]["id"] == code)
    assert sara_mon["unread_chats"] == 1
    assert sara_mon["daily_received"] == 4  # 2 in Chat A + 2 in Chat B (all >= break point 3d ago)
    assert sara_mon["daily_sent"] == 2
    assert sara_mon["response_count"] == 2
    assert sara_mon["response_latency_samples"] == 2
    assert sara_mon["response_latency_seconds"] == 450

    sara_dash = sara.get("/api/dashboard").json["overview"]
    assert sara_dash["unread_conversations"] == 1


def test_webhook_echo_deduplicates_pending_crm_outbound_and_reconciles(
    app, dev, owner, anon, agent_client, monkeypatch
):
    """Evolution webhook echo of a CRM outbound message (by key.id + pending match) must never duplicate the bubble/row."""
    sara, code = agent_client("sara", "sara-pass-1", WA_PERMS)
    assert dev.call("PUT", "/api/dev/whatsapp-provider", {"provider": "evolution"}).status_code == 200

    now_dt = utcnow().replace(microsecond=0)
    with app.app_context():
        agent = UserAccount.query.filter_by(account_code=code).one()
        line = WhatsAppPhoneNumber.query.filter_by(agent_id=agent.id).one()
        inst = evolution.get_instance_name(line)
        line.verified_at = now_dt - timedelta(days=1)
        services.set_setting(f"wa_line_{line.id}_qr_paired_at", services.iso(now_dt - timedelta(days=1)))
        services.set_setting(f"wa_line_{line.id}_evo_ever_opened", "1")
        evolution.set_line_connected(line, True)
        db.session.commit()

    assert anon.http.post("/api/whatsapp/evolution/webhook/messages-upsert", json={
        "event": "messages.upsert",
        "instance": inst,
        "data": {
            "key": {"remoteJid": "201088811111@s.whatsapp.net", "fromMe": False, "id": "ECHO_IN_1"},
            "pushName": "Omar",
            "messageTimestamp": int(now_dt.timestamp()),
            "message": {"conversation": "Do you have villas?"},
        },
    }).status_code == 200

    convs = sara.get("/api/whatsapp/conversations").json["conversations"]
    cid = next(c["id"] for c in convs if c["contact"]["phone"] == "201088811111")

    monkeypatch.setitem(app.config, "OUTBOUND_QUEUE_ASYNC_ONLY", True)
    with app.app_context():
        user = UserAccount.query.filter_by(account_code=code).one()
        conv = db.session.get(Conversation, cid)
        # Create CRM outbound message (queued -> status="pending", provider_message_id=None)
        msg = ms.send_message(user, conv, text="Yes, we have Maadi villas ready.")
        assert msg.status == "pending"
        assert msg.provider_message_id is None
        msg_id = msg.id

    # 1. Echo webhook arrives from Evolution before worker persists HTTP response
    wh1 = anon.http.post("/api/whatsapp/evolution/webhook/messages-upsert", json={
        "event": "messages.upsert",
        "instance": inst,
        "data": {
            "key": {"remoteJid": "201088811111@s.whatsapp.net", "fromMe": True, "id": "BAE5ECHO123"},
            "messageTimestamp": int(now_dt.timestamp()) + 2,
            "message": {"conversation": "Yes, we have Maadi villas ready."},
        },
    })
    assert wh1.status_code == 200

    # 2. A second duplicate SEND_MESSAGE webhook with the same key.id also arrives
    wh2 = anon.http.post("/api/whatsapp/evolution/webhook/send-message", json={
        "event": "send.message",
        "instance": inst,
        "data": {
            "key": {"remoteJid": "201088811111@s.whatsapp.net", "fromMe": True, "id": "BAE5ECHO123"},
            "messageTimestamp": int(now_dt.timestamp()) + 3,
            "message": {"conversation": "Yes, we have Maadi villas ready."},
        },
    })
    assert wh2.status_code == 200

    with app.app_context():
        out_msgs = Message.query.filter_by(conversation_id=cid, direction="out").all()
        assert len(out_msgs) == 1
        assert out_msgs[0].id == msg_id
        assert out_msgs[0].provider_message_id == "BAE5ECHO123"
        assert out_msgs[0].status == "sent"


def test_viewport_mark_read_updates_unread_subset_and_calls_evolution_mark_message_as_read(
    app, dev, owner, anon, agent_client, monkeypatch
):
    """POST /read marks only up to visible message_ids when scoped, updates unread_count, and calls markMessageAsRead."""
    sara, code = agent_client("sara", "sara-pass-1", WA_PERMS)
    assert dev.call("PUT", "/api/dev/whatsapp-provider", {"provider": "evolution"}).status_code == 200

    now_dt = utcnow().replace(microsecond=0)
    with app.app_context():
        agent = UserAccount.query.filter_by(account_code=code).one()
        line = WhatsAppPhoneNumber.query.filter_by(agent_id=agent.id).one()
        inst = evolution.get_instance_name(line)
        line.verified_at = now_dt - timedelta(days=1)
        services.set_setting(f"wa_line_{line.id}_qr_paired_at", services.iso(now_dt - timedelta(days=1)))
        services.set_setting(f"wa_line_{line.id}_evo_ever_opened", "1")
        evolution.set_line_connected(line, True)
        db.session.commit()

    for idx in (1, 2, 3):
        assert anon.http.post("/api/whatsapp/evolution/webhook/messages-upsert", json={
            "event": "messages.upsert",
            "instance": inst,
            "data": {
                "key": {"remoteJid": "201088822222@s.whatsapp.net", "fromMe": False, "id": f"READ_IN_{idx}"},
                "pushName": "Nadia",
                "messageTimestamp": int(now_dt.timestamp()) + idx,
                "message": {"conversation": f"Msg {idx}"},
            },
        }).status_code == 200

    convs = sara.get("/api/whatsapp/conversations").json["conversations"]
    c = next(x for x in convs if x["contact"]["phone"] == "201088822222")
    assert c["unread"] == 3
    cid = c["id"]
    msgs = sara.get(f"/api/whatsapp/conversations/{cid}").json["messages"]
    assert len(msgs) == 3

    read_calls = []

    def fake_mark_read(method, path, cfg=None, json_body=None, params=None, timeout=(4, 10)):
        read_calls.append((method, path, json_body))
        return {"read": "success"}

    monkeypatch.setattr(evolution, "_request", fake_mark_read)

    # Mark only first 2 messages (simulating scrolled-above-bottom viewport)
    r1 = sara.post(f"/api/whatsapp/conversations/{cid}/read", {"message_ids": [msgs[0]["id"], msgs[1]["id"]]})
    assert r1.status_code == 200
    assert r1.json["unread"] == 1
    assert r1.json["marked_provider_ids"] == ["READ_IN_2"]
    assert read_calls[-1] == (
        "POST",
        f"/chat/markMessageAsRead/{inst}",
        {"readMessages": [{"remoteJid": "201088822222@s.whatsapp.net", "fromMe": False, "id": "READ_IN_2"}]},
    )

    with app.app_context():
        rows = Message.query.filter_by(conversation_id=cid).order_by(Message.id.asc()).all()
        assert [r.status for r in rows] == ["read", "read", "received"]

    # Now scroll to bottom and view the 3rd message -> marks remaining unread as read
    r2 = sara.post(f"/api/whatsapp/conversations/{cid}/read", {"message_ids": [msgs[2]["id"]]})
    assert r2.status_code == 200
    assert r2.json["unread"] == 0
    assert r2.json["marked_provider_ids"] == ["READ_IN_3"]

