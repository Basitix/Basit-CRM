"""Phase 1 tests: analytics schema, checkpoints, downtime events, property inquiries, backfill, and rebuild."""
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import inspect
from sqlalchemy.exc import IntegrityError

from app import agents_data, link_analysis, messaging, services
from app.extensions import db
from app.integrations import brightdata, evolution
from app.models import (
    ClientContact,
    Conversation,
    FacebookPost,
    LinkPreviewCache,
    Message,
    PropertyInquiry,
    SyncCheckpoint,
    SystemEvent,
    UserAccount,
    WhatsAppPhoneNumber,
    utcnow,
)
from tests.test_brightdata_evolution_links import BdResp, _evo_upsert_record, _provision_evolution_line


def _post_evo_webhook(anon, instance_name, data, event="MESSAGES_UPSERT"):
    slug = event.lower().replace("_", "-")
    return anon.http.post(
        f"/api/whatsapp/evolution/webhook/{slug}",
        json={"event": event, "instance": instance_name, "data": data},
    )


def test_phase1_tables_and_constraints_exist(app, owner, make_agent):
    with app.app_context():
        insp = inspect(db.engine)
        tables = set(insp.get_table_names())
        assert {"system_events", "sync_checkpoints", "property_inquiries"}.issubset(tables)
        lp_cols = {c["name"] for c in insp.get_columns("link_preview_cache")}
        assert {"attempts", "next_attempt_at", "last_error"}.issubset(lp_cols)

        line = WhatsAppPhoneNumber(phone_number_id="pn-constraint-1", display_number="+201001112233", active=True)
        db.session.add(line)
        db.session.flush()

        # Partial unique index allows only one open whatsapp_down event per line
        db.session.add(SystemEvent(kind="whatsapp_down", line_id=line.id, reason="drop 1"))
        db.session.commit()
        db.session.add(SystemEvent(kind="whatsapp_down", line_id=line.id, reason="drop 2"))
        with pytest.raises(IntegrityError):
            db.session.commit()
        db.session.rollback()

        # Check constraint on kind
        db.session.add(SystemEvent(kind="invalid_kind", line_id=line.id))
        with pytest.raises(IntegrityError):
            db.session.commit()
        db.session.rollback()


def test_first_login_vs_disconnect_reconnect_and_scoping(app, dev, owner, anon, agent_client, make_property, monkeypatch):
    prop_code = make_property(title="Maadi Villa")
    _, agent1_code, inst1 = _provision_evolution_line(dev, agent_client, monkeypatch, username="agent1", phone="01011111111")
    _, agent2_code, inst2 = _provision_evolution_line(dev, agent_client, monkeypatch, username="agent2", phone="01022222222")

    # 1. Initial QR pairing open for both lines + 2-day MESSAGES_SET history sync
    assert _post_evo_webhook(anon, inst1, {"state": "open"}, event="CONNECTION_UPDATE").status_code == 200
    assert _post_evo_webhook(anon, inst2, {"state": "open"}, event="CONNECTION_UPDATE").status_code == 200

    hist_ts = int((utcnow() + timedelta(seconds=1)).timestamp())
    assert _post_evo_webhook(
        anon,
        inst1,
        [
            _evo_upsert_record(
                "HIST_MSG_1",
                frm="201555111001@s.whatsapp.net",
                record_extra={"messageTimestamp": hist_ts},
                message_obj={"conversation": f"Interested in {prop_code}"},
            )
        ],
        event="MESSAGES_SET",
    ).status_code == 200

    with app.app_context():
        u1 = UserAccount.query.filter_by(account_code=agent1_code).one()
        u2 = UserAccount.query.filter_by(account_code=agent2_code).one()
        l1 = WhatsAppPhoneNumber.query.filter_by(agent_id=u1.id).one()
        l2 = WhatsAppPhoneNumber.query.filter_by(agent_id=u2.id).one()
        cp1 = SyncCheckpoint.query.filter_by(line_id=l1.id).one()
        assert cp1.tracking_started_at is not None

        hist_msg = Message.query.filter_by(provider_message_id="HIST_MSG_1").one()
        assert hist_msg.meta.get("is_historical") is True
        # First-login 2-day history creates NO scrapes and NO property inquiries
        assert LinkPreviewCache.query.count() == 0
        assert PropertyInquiry.query.count() == 0

    # 2. Disconnect only line 1 -> opens single whatsapp_down event scoped ONLY to line 1
    assert _post_evo_webhook(anon, inst1, {"state": "close", "statusReason": 500}, event="CONNECTION_UPDATE").status_code == 200
    assert _post_evo_webhook(anon, inst1, {"state": "close", "statusReason": 428}, event="CONNECTION_UPDATE").status_code == 200

    with app.app_context():
        open_l1 = SystemEvent.query.filter_by(kind="whatsapp_down", line_id=l1.id, end_at=None).all()
        open_l2 = SystemEvent.query.filter_by(kind="whatsapp_down", line_id=l2.id, end_at=None).all()
        assert len(open_l1) == 1
        assert open_l1[0].agent_id == u1.id
        assert len(open_l2) == 0

    # 3. Reconnect line 1 -> closes whatsapp_down event and catches up chronologically from last_processed_at
    missed_ts = int((utcnow() + timedelta(seconds=10)).timestamp())
    monkeypatch.setattr(
        evolution,
        "find_chats",
        lambda inst: [{"remoteJid": "201555111002@s.whatsapp.net", "updatedAt": str(missed_ts)}],
    )
    monkeypatch.setattr(
        evolution,
        "find_messages",
        lambda inst, jid, page=1, offset=50: [
            _evo_upsert_record(
                "RECOVERED_MSG_1",
                frm=jid,
                record_extra={"messageTimestamp": missed_ts},
                message_obj={"conversation": f"Tell me about {prop_code}"},
            )
        ],
    )
    assert _post_evo_webhook(anon, inst1, {"state": "open"}, event="CONNECTION_UPDATE").status_code == 200

    with app.app_context():
        assert SystemEvent.query.filter_by(kind="whatsapp_down", line_id=l1.id, end_at=None).count() == 0
        closed_ev = SystemEvent.query.filter_by(kind="whatsapp_down", line_id=l1.id).one()
        assert closed_ev.end_at is not None
        cp1 = SyncCheckpoint.query.filter_by(line_id=l1.id).one()
        assert cp1.last_disconnect_at is not None
        assert cp1.last_reconnect_at is not None
        assert cp1.last_processed_message_id == "RECOVERED_MSG_1"
        assert PropertyInquiry.query.filter_by(property_code=prop_code).count() == 1


def test_replay_idempotency_and_crash_recovery(app, dev, owner, anon, agent_client, make_property, monkeypatch):
    prop_code = make_property(title="Zamalek Penthouse")
    _, agent_code, inst = _provision_evolution_line(dev, agent_client, monkeypatch, username="replayag", phone="01033333333")
    assert _post_evo_webhook(anon, inst, {"state": "open"}, event="CONNECTION_UPDATE").status_code == 200

    ts1 = int(utcnow().timestamp())
    rec1 = _evo_upsert_record(
        "REPLAY_1",
        frm="201555222001@s.whatsapp.net",
        record_extra={"messageTimestamp": ts1},
        message_obj={"conversation": f"Need {prop_code}"},
    )
    assert _post_evo_webhook(anon, inst, [rec1], event="MESSAGES_UPSERT").status_code == 200
    assert _post_evo_webhook(anon, inst, [rec1], event="MESSAGES_UPSERT").status_code == 200

    with app.app_context():
        assert Message.query.filter_by(provider_message_id="REPLAY_1").count() == 1
        assert PropertyInquiry.query.filter_by(property_code=prop_code).count() == 1

        # Simulate crash mid-processing: messages exist beyond last_processed_db_id with processing_state='interrupted'
        u = UserAccount.query.filter_by(account_code=agent_code).one()
        line = WhatsAppPhoneNumber.query.filter_by(agent_id=u.id).one()
        conv = Conversation.query.filter_by(number_id=line.id).one()
        cp = SyncCheckpoint.query.filter_by(line_id=line.id).one()
        cp.processing_state = "interrupted"
        cp.processing_started_at = utcnow() - timedelta(minutes=10)

        # Insert raw message without running inquiry processor yet (simulating crash after DB store)
        crash_ts = utcnow() + timedelta(hours=25)
        raw_msg = Message(
            conversation_id=conv.id,
            direction="in",
            provider_message_id="CRASH_MSG_2",
            msg_type="text",
            body=f"Still looking at {prop_code}",
            sender_phone="201555222001",
            recipient_phone=line.display_number,
            timestamp=crash_ts,
            status="received",
            meta={},
        )
        db.session.add(raw_msg)
        db.session.flush()
        agents_data.mark_retrieved(line, crash_ts, "CRASH_MSG_2")
        db.session.commit()

        assert PropertyInquiry.query.filter_by(property_code=prop_code).count() == 1

        rec_stats = agents_data.recover_interrupted_checkpoints()
        assert rec_stats["checkpoints"] == 1
        assert rec_stats["messages_processed"] == 1
        assert rec_stats["inquiries_created"] == 1

        cp_after = SyncCheckpoint.query.filter_by(line_id=line.id).one()
        assert cp_after.processing_state == "idle"
        assert cp_after.last_processed_db_id == raw_msg.id
        assert PropertyInquiry.query.filter_by(property_code=prop_code).count() == 2


def test_inquiry_dedupe_24h_window_reply_attribution_and_unresolved_exclusion(
    app, dev, owner, anon, agent_client, make_property, monkeypatch
):
    prop1 = make_property(title="Compound A")
    prop2 = make_property(title="Compound B")
    _, agent_code, inst = _provision_evolution_line(dev, agent_client, monkeypatch, username="inqag", phone="01044444444")
    assert _post_evo_webhook(anon, inst, {"state": "open"}, event="CONNECTION_UPDATE").status_code == 200

    base = utcnow().replace(microsecond=0) - timedelta(days=3)
    with app.app_context():
        u = UserAccount.query.filter_by(account_code=agent_code).one()
        line = WhatsAppPhoneNumber.query.filter_by(agent_id=u.id).one()
        contact = ClientContact(phone="201555333001", name="Client One")
        db.session.add(contact)
        db.session.flush()
        conv = Conversation(contact_id=contact.id, number_id=line.id, assigned_account_id=u.id)
        db.session.add(conv)
        db.session.flush()

        # T0: inquiry #1 for prop1 (facebook button via FacebookPost) + message without property ID
        fb_url = "https://www.facebook.com/share/p/btnPost1/"
        db.session.add(FacebookPost(post_id="fb-btn-1", property_ref_id=prop1, post_url=fb_url, url_hash="", raw_post_text="Ad"))
        m1 = Message(
            conversation_id=conv.id, direction="in", provider_message_id="INQ_1", msg_type="text",
            body="Hi from button", sender_phone=contact.phone, recipient_phone=line.display_number,
            timestamp=base, status="received", meta={"context_links": [fb_url]},
        )
        m_none = Message(
            conversation_id=conv.id, direction="in", provider_message_id="INQ_NONE", msg_type="text",
            body="Just saying hello without any ID", sender_phone=contact.phone, recipient_phone=line.display_number,
            timestamp=base + timedelta(minutes=10), status="received", meta={},
        )
        # T0 + 1h: prop2 mentioned via post text
        m2 = Message(
            conversation_id=conv.id, direction="in", provider_message_id="INQ_2", msg_type="text",
            body=f"Also details on {prop2}", sender_phone=contact.phone, recipient_phone=line.display_number,
            timestamp=base + timedelta(hours=1), status="received", meta={},
        )
        # T0 + 23h59m: repeat prop1 within 24h -> deduped!
        m_dup = Message(
            conversation_id=conv.id, direction="in", provider_message_id="INQ_DUP", msg_type="text",
            body=f"Reminder {prop1}", sender_phone=contact.phone, recipient_phone=line.display_number,
            timestamp=base + timedelta(hours=23, minutes=59), status="received", meta={},
        )
        db.session.add_all([m1, m_none, m2, m_dup])
        db.session.flush()
        for m in (m1, m_none, m2, m_dup):
            agents_data.process_message_for_inquiries(m, conv=conv, line=line)

        assert PropertyInquiry.query.count() == 2
        inq1 = PropertyInquiry.query.filter_by(property_code=prop1).one()
        inq2 = PropertyInquiry.query.filter_by(property_code=prop2).one()
        assert inq1.source == "facebook_button"
        assert inq2.source == "facebook_button"

        # Failed outbound and reaction do NOT satisfy pending inquiries
        m_fail = Message(
            conversation_id=conv.id, direction="out", provider_message_id="OUT_FAIL", msg_type="text",
            body="Failed", sender_phone=line.display_number, recipient_phone=contact.phone,
            timestamp=base + timedelta(hours=2), status="failed", meta={},
        )
        m_react = Message(
            conversation_id=conv.id, direction="out", provider_message_id="OUT_REACT", msg_type="reaction",
            body="👍", sender_phone=line.display_number, recipient_phone=contact.phone,
            timestamp=base + timedelta(hours=2, minutes=1), status="sent", meta={},
        )
        db.session.add_all([m_fail, m_react])
        db.session.flush()
        agents_data.process_message_for_inquiries(m_fail, conv=conv, line=line)
        agents_data.process_message_for_inquiries(m_react, conv=conv, line=line)
        assert not PropertyInquiry.query.filter_by(is_replied=True).all()

        # T0 + 2h05m: single valid outbound reply satisfies BOTH pending inquiries!
        m_out = Message(
            conversation_id=conv.id, direction="out", provider_message_id="OUT_OK", msg_type="text",
            body="Here are both options", sender_phone=line.display_number, recipient_phone=contact.phone,
            timestamp=base + timedelta(hours=2, minutes=5), status="sent", sent_by_code=agent_code, meta={},
        )
        db.session.add(m_out)
        db.session.flush()
        agents_data.process_message_for_inquiries(m_out, conv=conv, line=line)
        db.session.refresh(inq1)
        db.session.refresh(inq2)
        assert inq1.is_replied is True and inq1.replied_message_id == m_out.id
        assert inq2.is_replied is True and inq2.replied_message_id == m_out.id

        # T0 + 24h01m: new mention after window expires opens inquiry #3; reply at +49h stays unreplied
        m3 = Message(
            conversation_id=conv.id, direction="in", provider_message_id="INQ_3", msg_type="text",
            body=f"New check {prop1}", sender_phone=contact.phone, recipient_phone=line.display_number,
            timestamp=base + timedelta(hours=24, minutes=1), status="received", meta={},
        )
        db.session.add(m3)
        db.session.flush()
        agents_data.process_message_for_inquiries(m3, conv=conv, line=line)
        assert PropertyInquiry.query.filter_by(property_code=prop1).count() == 2

        m_late = Message(
            conversation_id=conv.id, direction="out", provider_message_id="OUT_LATE", msg_type="text",
            body="Sorry late", sender_phone=line.display_number, recipient_phone=contact.phone,
            timestamp=base + timedelta(hours=49), status="sent", sent_by_code=agent_code, meta={},
        )
        db.session.add(m_late)
        db.session.flush()
        agents_data.process_message_for_inquiries(m_late, conv=conv, line=line)
        inq3 = PropertyInquiry.query.filter_by(trigger_message_id=m3.id).one()
        assert inq3.is_replied is False and inq3.replied_message_id is None


def test_bounded_scrape_retry_queue_and_backfill(app, dev, owner, anon, agent_client, make_property, monkeypatch):
    prop_code = make_property(title="Retry Villa")
    _, agent_code, inst = _provision_evolution_line(dev, agent_client, monkeypatch, username="retryag", phone="01055555555")
    assert _post_evo_webhook(anon, inst, {"state": "open"}, event="CONNECTION_UPDATE").status_code == 200

    monkeypatch.setenv("BRIGHTDATA_TOKENS", "bd-tok-1")
    brightdata.reset_token_cooldowns()
    fb_url = "https://www.facebook.com/share/p/retryPost1/"

    attempt_counter = {"n": 0, "succeed_on": 99}

    def fake_bd_post(method, url, **kw):
        attempt_counter["n"] += 1
        if attempt_counter["n"] < attempt_counter["succeed_on"]:
            return BdResp(503, {"error": "temporary scrape error"})
        return BdResp(200, [{"input": {"url": fb_url}, "url": fb_url, "post_id": "fb-retry-1", "content": f"Details {prop_code}", "attachments": []}])

    monkeypatch.setattr(brightdata, "_request", fake_bd_post)
    monkeypatch.setattr(link_analysis, "analyze_url", lambda url, content=None, meta=None: (
        link_analysis.parse_link_content(url, content, meta=meta) if content is not None
        else (_ for _ in ()).throw(ValueError("blocked"))
    ))

    # Incoming FB button message + agent reply within 24h
    assert _post_evo_webhook(
        anon,
        inst,
        _evo_upsert_record(
            "SCRAPE_IN_1",
            frm="201555444001@s.whatsapp.net",
            message_obj={"extendedTextMessage": {"text": "Info?", "contextInfo": {"externalAdReply": {"sourceUrl": fb_url}}}},
        ),
    ).status_code == 200

    with app.app_context():
        conv = Conversation.query.first()
        u = UserAccount.query.filter_by(account_code=agent_code).one()
        line = WhatsAppPhoneNumber.query.filter_by(agent_id=u.id).one()
        m_in = Message.query.filter_by(provider_message_id="SCRAPE_IN_1").one()
        m_reply = Message(
            conversation_id=conv.id, direction="out", provider_message_id="SCRAPE_REPLY_1", msg_type="text",
            body="Sent details", sender_phone=line.display_number, recipient_phone="201555444001",
            timestamp=m_in.timestamp + timedelta(minutes=15), status="sent", sent_by_code=agent_code, meta={},
        )
        db.session.add(m_reply)
        db.session.commit()

        # Run 3 failing attempts -> backoff increases (60, 180, 600), scrape_failed event open
        for idx, expected_backoff in enumerate((60, 180, 600), start=1):
            lp = LinkPreviewCache.query.one()
            if idx > 1:
                lp.next_attempt_at = utcnow() - timedelta(seconds=1)
                db.session.commit()
            link_analysis.process_pending()
            lp = LinkPreviewCache.query.one()
            assert lp.state == "failed"
            assert lp.attempts == idx
            assert lp.next_attempt_at is not None
            ev = SystemEvent.query.filter_by(kind="scrape_failed", line_id=line.id).one()
            assert ev.meta.get("resolved") is False and ev.meta.get("exhausted") is False

        # Attempt 4 succeeds -> clears scrape_failed band and backfills inquiry (including reply attribution)
        attempt_counter["succeed_on"] = 4
        lp = LinkPreviewCache.query.one()
        lp.next_attempt_at = utcnow() - timedelta(seconds=1)
        db.session.commit()
        link_analysis.process_pending()

        lp = LinkPreviewCache.query.one()
        assert lp.state == "ready"
        assert lp.attempts == 0
        assert lp.next_attempt_at is None
        ev = SystemEvent.query.filter_by(kind="scrape_failed", line_id=line.id).one()
        assert ev.end_at is not None
        assert ev.meta.get("resolved") is True
        inq = PropertyInquiry.query.filter_by(property_code=prop_code).one()
        assert inq.is_replied is True and inq.replied_message_id == m_reply.id

        # Verify bounded terminal exhaustion at max 5 attempts on a second permanently failing URL
        attempt_counter["n"] = 0
        attempt_counter["succeed_on"] = 99
        perm_fail_url = "https://www.facebook.com/share/p/permFail/"
        db.session.add(LinkPreviewCache(url_hash="deadhash", url=perm_fail_url, state="pending"))
        db.session.commit()
        for attempt_idx in range(1, link_analysis.SCRAPE_MAX_ATTEMPTS + 1):
            row = db.session.get(LinkPreviewCache, "deadhash")
            if attempt_idx > 1:
                row.next_attempt_at = utcnow() - timedelta(seconds=1)
                db.session.commit()
            link_analysis.process_pending()
            row = db.session.get(LinkPreviewCache, "deadhash")
            assert row.attempts == attempt_idx
        assert row.state == "failed" and row.next_attempt_at is None
        # Subsequent process_pending no longer retries exhausted URL
        prev_calls = attempt_counter["n"]
        link_analysis.process_pending()
        assert attempt_counter["n"] == prev_calls


def test_rebuild_from_messages_and_no_legacy_outage_reconstruction(app, dev, owner, agent_client, make_property, monkeypatch):
    prop_code = make_property(title="Rebuild Apt")
    _, agent_code, inst = _provision_evolution_line(dev, agent_client, monkeypatch, username="rebag", phone="01066666666")

    with app.app_context():
        u = UserAccount.query.filter_by(account_code=agent_code).one()
        line = WhatsAppPhoneNumber.query.filter_by(agent_id=u.id).one()
        # Legacy pre-tracking break flags in ApplicationSetting must NOT create SystemEvent rows on rebuild
        services.set_setting(f"wa_line_{line.id}_had_sudden_break", "1")
        services.set_setting(f"wa_line_{line.id}_sudden_break_at", "2026-01-01T10:00:00+00:00")
        db.session.commit()

        contact = ClientContact(phone="201555555001", name="Rebuild Client")
        db.session.add(contact)
        db.session.flush()
        conv = Conversation(contact_id=contact.id, number_id=line.id, assigned_account_id=u.id)
        db.session.add(conv)
        db.session.flush()

        t0 = datetime(2026, 11, 1, 10, 0, tzinfo=timezone.utc)
        db.session.add(Message(
            conversation_id=conv.id, direction="in", provider_message_id="REB_1", msg_type="text",
            body=f"Price for {prop_code}", sender_phone=contact.phone, recipient_phone=line.display_number,
            timestamp=t0, status="received", meta={},
        ))
        db.session.commit()

        res = agents_data.rebuild_analytics_from_messages(reset=True)
        assert res["inquiries_created"] == 1
        assert PropertyInquiry.query.filter_by(property_code=prop_code).count() == 1
        assert SystemEvent.query.filter_by(kind="whatsapp_down").count() == 0
        cp = SyncCheckpoint.query.filter_by(line_id=line.id).one()
        assert cp.tracking_started_at is not None
