from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from app import agents_metrics, clients_service, messaging
from app.extensions import db
from app.models import (
    ActivityEvent,
    AuditLog,
    ClientConflict,
    ClientContact,
    Conversation,
    Message,
    PropertyInquiry,
    UserAccount,
    Viewing,
    WhatsAppPhoneNumber,
)

CAIRO = ZoneInfo("Africa/Cairo")


def _future_cairo_str(hours=3):
    dt = datetime.now(timezone.utc).astimezone(CAIRO) + timedelta(hours=hours)
    return dt.strftime("%Y-%m-%dT%H:%M:00")


def test_egyptian_phone_normalization_and_lid_isolation(app, make_agent):
    assert clients_service.normalize_client_phone("01012345678") == "201012345678"
    assert clients_service.normalize_client_phone("+201012345678") == "201012345678"
    assert clients_service.normalize_client_phone("201012345678") == "201012345678"
    assert clients_service.normalize_client_phone("00201012345678") == "201012345678"
    assert clients_service.normalize_client_phone("+20 11-2345-6789") == "201123456789"
    assert clients_service.normalize_client_phone("123456789@s.whatsapp.net") == "123456789"

    # Unmapped @lid stays strictly scoped per agent session (no guessing/merging)
    lid_a = clients_service.normalize_client_phone("998877665544@lid", agent_code="A1")
    lid_b = clients_service.normalize_client_phone("998877665544@lid", agent_code="B2")
    assert lid_a == "lid:A1:998877665544"
    assert lid_b == "lid:B2:998877665544"
    assert lid_a != lid_b
    assert clients_service.format_client_phone(lid_a) == ""
    assert clients_service.is_known_phone(lid_a) is False
    assert clients_service.extract_client_raw_id(lid_a) == "998877665544"
    assert clients_service.is_known_phone("112953546285180") is False
    assert clients_service.format_client_phone("112953546285180") == ""
    assert clients_service.extract_client_raw_id("112953546285180") == "112953546285180"
    assert clients_service.is_known_phone("201012345678") is True
    assert clients_service.format_client_phone("201012345678") == "+201012345678"

    code_a, _ = make_agent("lida", "lida-pass-1", ["whatsapp.view_assigned"])
    code_b, _ = make_agent("lidb", "lidb-pass-1", ["whatsapp.view_assigned"])
    with app.app_context():
        ua = UserAccount.query.filter_by(account_code=code_a).first()
        ub = UserAccount.query.filter_by(account_code=code_b).first()
        na = WhatsAppPhoneNumber(agent_id=ua.id, phone_number_id="pn-lid-a", display_number="20100000001", active=True)
        nb = WhatsAppPhoneNumber(agent_id=ub.id, phone_number_id="pn-lid-b", display_number="20100000002", active=True)
        db.session.add_all([na, nb])
        db.session.commit()

        ts = int(datetime.now(timezone.utc).timestamp())
        res_a = messaging.ingest_message(na, {"id": "mid.lid.a", "from": "998877665544@lid", "timestamp": str(ts), "type": "text", "text": {"body": "Hi A"}}, {"998877665544@lid": "LID User"})
        res_b = messaging.ingest_message(nb, {"id": "mid.lid.b", "from": "998877665544@lid", "timestamp": str(ts + 1), "type": "text", "text": {"body": "Hi B"}}, {"998877665544@lid": "LID User"})
        db.session.commit()
        assert res_a == "new" and res_b == "new"
        lid_rows = ClientContact.query.filter(ClientContact.phone.like("lid:%")).all()
        assert len(lid_rows) == 2
        assert all(r.is_lid_scoped for r in lid_rows)
        assert ClientConflict.query.count() == 0


def test_concurrent_atomic_client_registration(app, make_agent):
    code_a, _ = make_agent("race_a", "racea-pass-1")
    code_b, _ = make_agent("race_b", "raceb-pass-1")
    with app.app_context():
        ua_id = UserAccount.query.filter_by(account_code=code_a).first().id
        ub_id = UserAccount.query.filter_by(account_code=code_b).first().id

    def worker_reg(raw_phone, ag_id, name):
        with app.app_context():
            contact = clients_service.atomic_register_or_get_contact(
                raw_phone, name, agent_id=ag_id, source="whatsapp"
            )
            db.session.commit()
            res = (contact.id, contact.primary_agent_id)
            db.session.remove()
            return res

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(worker_reg, "01007778899", ua_id, "Race Client A")
        f2 = pool.submit(worker_reg, "+201007778899", ub_id, "Race Client B")
        r1 = f1.result()
        r2 = f2.result()

    assert r1[0] == r2[0]
    assert r1[1] == r2[1]
    assert r1[1] in (ua_id, ub_id)
    with app.app_context():
        assert ClientContact.query.filter_by(phone="201007778899").count() == 1


def test_conflict_detection_alerts_history_suppression_and_analytics_exclusion(app, owner, make_agent, make_property):
    from tests.conftest import Client

    code_a, pw_a = make_agent("alpha", "alpha-pass-1", ["whatsapp.view_assigned", "whatsapp.send"])
    code_b, pw_b = make_agent("bravo", "bravo-pass-1", ["whatsapp.view_assigned", "whatsapp.send"])
    code_m, pw_m = make_agent("mgr", "mgr-pass-1", ["clients.manage_all", "whatsapp.view_assigned"])
    prop_code = make_property(title="Zamalek Flat", publish_to=[code_a, code_b])

    with app.app_context():
        ua = UserAccount.query.filter_by(account_code=code_a).first()
        ub = UserAccount.query.filter_by(account_code=code_b).first()
        um = UserAccount.query.filter_by(account_code=code_m).first()
        owner_u = UserAccount.query.filter_by(role="owner").first()

        na = WhatsAppPhoneNumber(agent_id=ua.id, phone_number_id="pn-alpha", display_number="20100000101", active=True)
        nb = WhatsAppPhoneNumber(agent_id=ub.id, phone_number_id="pn-bravo", display_number="20100000102", active=True)
        db.session.add_all([na, nb])
        db.session.commit()

        now = datetime.now(timezone.utc)
        t_a = int((now - timedelta(minutes=10)).timestamp())
        t_b_hist = int((now - timedelta(minutes=8)).timestamp())
        t_b1 = int((now - timedelta(minutes=5)).timestamp())
        t_b2 = int((now - timedelta(minutes=2)).timestamp())
        t_b3 = int(now.timestamp())

        # 1) First message to A registers client with A
        assert messaging.ingest_message(
            na,
            {"id": "mid.a1", "from": "01005551234", "timestamp": str(t_a), "type": "text", "text": {"body": f"Hello about #{prop_code}"}},
            {"01005551234": "Mona Client"},
        ) == "new"
        db.session.commit()

        c1 = ClientContact.query.filter_by(phone="201005551234").first()
        assert c1 is not None and c1.primary_agent_id == ua.id
        conv_a = Conversation.query.filter_by(contact_id=c1.id, number_id=na.id).first()
        assert conv_a.counts_for_analytics is True
        assert Message.query.filter_by(provider_message_id="mid.a1").first().counts_for_analytics is True

        # 2) History sync conflict on B updates ClientConflict + excludes analytics, but suppresses alerts
        alerts_before = ActivityEvent.query.filter_by(type="whatsapp.cross_agent_warning").count()
        assert messaging.ingest_message(
            nb,
            {"id": "mid.b_hist", "from": "+201005551234", "timestamp": str(t_b_hist), "type": "text", "text": {"body": f"History #{prop_code}"}, "is_history_sync": True},
            {"+201005551234": "Mona Alt"},
        ) == "new"
        db.session.commit()
        assert ActivityEvent.query.filter_by(type="whatsapp.cross_agent_warning").count() == alerts_before

        # 3) Live inbound to B emits 4-party alert once (A, B, Owner, Manager)
        assert messaging.ingest_message(
            nb,
            {"id": "mid.b1", "from": "201005551234", "timestamp": str(t_b1), "type": "text", "text": {"body": f"Ask #{prop_code}"}},
            {"201005551234": "Mona Alt"},
        ) == "new"
        db.session.commit()

        conv_b = Conversation.query.filter_by(contact_id=c1.id, number_id=nb.id).first()
        assert conv_b is not None and conv_b.counts_for_analytics is False
        assert Message.query.filter_by(provider_message_id="mid.b1").first().counts_for_analytics is False

        cf = ClientConflict.query.filter_by(client_id=c1.id, contacting_agent_id=ub.id).first()
        assert cf is not None and cf.status == "open" and cf.count >= 2
        alert_users = {e.account_id for e in ActivityEvent.query.filter_by(type="whatsapp.cross_agent_warning").all()}
        assert alert_users == {ua.id, ub.id, um.id, owner_u.id}

        # 4) Second message within 24h increments count without duplicating alerts
        alerts_mid = ActivityEvent.query.filter_by(type="whatsapp.cross_agent_warning").count()
        assert messaging.ingest_message(
            nb,
            {"id": "mid.b2", "from": "201005551234", "timestamp": str(t_b2), "type": "text", "text": {"body": "Still here"}},
            {},
        ) == "new"
        db.session.commit()
        assert ActivityEvent.query.filter_by(type="whatsapp.cross_agent_warning").count() == alerts_mid

        # 5) Advance last_alerted_at > 24h -> re-alerts again once
        cf.last_alerted_at = now - timedelta(hours=25)
        db.session.commit()
        assert messaging.ingest_message(
            nb,
            {"id": "mid.b3", "from": "201005551234", "timestamp": str(t_b3), "type": "text", "text": {"body": "Next day ping"}},
            {},
        ) == "new"
        db.session.commit()
        assert ActivityEvent.query.filter_by(type="whatsapp.cross_agent_warning").count() == alerts_mid * 2

        # 6) Property inquiries from B's conflict conversation have counts_for_analytics=False & are excluded from metrics
        assert PropertyInquiry.query.filter_by(conversation_id=conv_a.id, counts_for_analytics=True).count() >= 1
        assert PropertyInquiry.query.filter_by(conversation_id=conv_b.id, counts_for_analytics=True).count() == 0

        overview = agents_metrics.get_agents_overview("month")
        row_a = next(r for r in overview["agents"] if r["account"]["code"] == code_a)
        row_b = next(r for r in overview["agents"] if r["account"]["code"] == code_b)
        assert (row_a["received_conversations"] or 0) >= 1
        assert (row_a["incoming_messages"] or 0) >= 1
        assert (row_b["incoming_messages"] or 0) == 0
        assert (row_b["received_conversations"] or 0) == 0
        assert overview["kpis"]["live_unread_conversations"] == 1

        detail_b = agents_metrics.get_agent_detail(ub, "month")
        assert (detail_b["incoming_messages"] or 0) == 0
        assert detail_b["properties"] == []
        cid = c1.id

    # B has no client record, 403 on detail, notes, and booking viewing
    client_b = Client(app)
    assert client_b.login("bravo", pw_b).status_code == 200
    assert client_b.get("/api/clients").json["items"] == []
    assert client_b.get(f"/api/clients/{cid}").status_code == 403
    assert client_b.patch(f"/api/clients/{cid}/notes", {"notes": "hack"}).status_code == 403
    assert client_b.post("/api/viewings", {"client_id": cid, "scheduled_at": _future_cairo_str(4)}).status_code == 403


def test_backfill_legacy_duplicates_assigns_oldest_and_marks_conflicts(app, make_agent):
    code_a, _ = make_agent("old_agent", "old-pass-1")
    code_b, _ = make_agent("new_agent", "new-pass-1")
    with app.app_context():
        ua = UserAccount.query.filter_by(account_code=code_a).first()
        ub = UserAccount.query.filter_by(account_code=code_b).first()
        na = WhatsAppPhoneNumber(agent_id=ua.id, phone_number_id="pn-old", display_number="20100000201", active=True)
        nb = WhatsAppPhoneNumber(agent_id=ub.id, phone_number_id="pn-new", display_number="20100000202", active=True)
        c = ClientContact(phone="201099887766", name="Legacy Client", primary_agent_id=None)
        db.session.add_all([na, nb, c])
        db.session.flush()

        t0 = datetime.now(timezone.utc) - timedelta(days=5)
        conv_old = Conversation(contact_id=c.id, number_id=na.id, assigned_account_id=ua.id, created_at=t0, last_message_at=t0 + timedelta(hours=1), counts_for_analytics=True)
        conv_new = Conversation(contact_id=c.id, number_id=nb.id, assigned_account_id=ub.id, created_at=t0 + timedelta(hours=2), last_message_at=t0 + timedelta(hours=3), counts_for_analytics=True)
        db.session.add_all([conv_old, conv_new])
        db.session.flush()
        msg_old = Message(conversation_id=conv_old.id, direction="in", sender_phone="201099887766", body="old", timestamp=t0 + timedelta(minutes=1), counts_for_analytics=True)
        msg_new = Message(conversation_id=conv_new.id, direction="in", sender_phone="201099887766", body="dup", timestamp=t0 + timedelta(hours=2), counts_for_analytics=True)
        db.session.add_all([msg_old, msg_new])
        db.session.flush()
        db.session.add(
            PropertyInquiry(contact_id=c.id, conversation_id=conv_new.id, agent_id=ub.id, property_code="P1", source="post_text", trigger_message_id=msg_new.id, inquired_at=t0 + timedelta(hours=2), window_end_at=t0 + timedelta(hours=26), counts_for_analytics=True)
        )
        db.session.commit()

        stats = clients_service.backfill_existing_contacts()
        db.session.commit()
        assert stats["owners_assigned"] >= 1
        assert stats["conflicts_created"] >= 1

        c_refreshed = db.session.get(ClientContact, c.id)
        assert c_refreshed.primary_agent_id == ua.id
        assert db.session.get(Conversation, conv_old.id).counts_for_analytics is True
        assert db.session.get(Conversation, conv_new.id).counts_for_analytics is False
        assert Message.query.filter_by(conversation_id=conv_new.id).first().counts_for_analytics is False
        assert PropertyInquiry.query.filter_by(conversation_id=conv_new.id).first().counts_for_analytics is False
        cf = ClientConflict.query.filter_by(client_id=c.id, contacting_agent_id=ub.id).first()
        assert cf is not None and cf.status == "open"


def test_delegated_management_transfers_audit_and_notifications(app, owner, dev, make_agent):
    from tests.conftest import Client

    code_a, pw_a = make_agent("ag_one", "ag1-pass-1", [])
    code_b, pw_b = make_agent("ag_two", "ag2-pass-1", [])
    code_m, pw_m = make_agent("mgr_one", "mgr1-pass-1", ["clients.manage_all"])

    # Developer defaults endpoint includes clients.manage_all; Developer implicitly has clients.manage_all, cannot grant perms
    perm_res = dev.get("/api/dev/permissions")
    assert perm_res.status_code == 200
    assert any(p["key"] == "clients.manage_all" for p in perm_res.json["permissions"])
    assert dev.get("/api/clients").status_code == 200
    assert dev.patch(f"/api/accounts/{code_a}", {"permissions": []}).status_code == 403

    with app.app_context():
        ua = UserAccount.query.filter_by(account_code=code_a).first()
        ub = UserAccount.query.filter_by(account_code=code_b).first()
        na = WhatsAppPhoneNumber(agent_id=ua.id, phone_number_id="pn-ag1", display_number="20100000301", active=True)
        c1 = ClientContact(phone="201211111111", name="Client One", primary_agent_id=ua.id)
        c2 = ClientContact(phone="201222222222", name="Client Two", primary_agent_id=ua.id)
        db.session.add_all([na, c1, c2])
        db.session.flush()
        cf = ClientConflict(client_id=c1.id, contacting_agent_id=ub.id, status="open", count=1)
        conv_a = Conversation(contact_id=c1.id, number_id=na.id, assigned_account_id=ua.id, counts_for_analytics=True)
        db.session.add_all([cf, conv_a])
        db.session.commit()
        cid1, cid2, cf_id, conv_id, ua_id, ub_id = c1.id, c2.id, cf.id, conv_a.id, ua.id, ub.id
        owner_id = UserAccount.query.filter_by(role="owner").first().id

    mgr = Client(app)
    assert mgr.login("mgr_one", pw_m).status_code == 200

    # Holder without agents.view cannot hit /api/agents/overview or owner-only permissions endpoints, nor read A's WhatsApp chat
    assert mgr.get("/api/agents/overview").status_code == 403
    assert mgr.patch(f"/api/accounts/{code_a}", {"permissions": []}).status_code == 403
    assert mgr.get(f"/api/whatsapp/conversations/{conv_id}").status_code in (403, 404)

    # Holder resolves conflict -> audited & Owner notified
    assert mgr.post(f"/api/conflicts/{cf_id}/resolve").status_code == 200
    with app.app_context():
        assert AuditLog.query.filter_by(action="client.conflict_resolve", target_id=str(cf_id)).count() == 1
        assert ActivityEvent.query.filter(ActivityEvent.account_id == owner_id, ActivityEvent.type.like("management.%")).count() == 1

    # Single transfer -> past conversation remains counted under Agent A; Owner notified
    assert mgr.post(f"/api/clients/{cid1}/transfer", {"agent": code_b}).status_code == 200
    with app.app_context():
        assert db.session.get(ClientContact, cid1).primary_agent_id == ub_id
        assert db.session.get(Conversation, conv_id).assigned_account_id == ua_id
        assert db.session.get(Conversation, conv_id).counts_for_analytics is True
        assert ActivityEvent.query.filter(ActivityEvent.account_id == owner_id, ActivityEvent.type.like("management.%")).count() == 2

    # Bulk transfer of remaining clients from A -> B sends ONE summary notification to Owner
    with app.app_context():
        owner_events_before = ActivityEvent.query.filter(ActivityEvent.account_id == owner_id, ActivityEvent.type.like("management.%")).count()
    bulk_res = mgr.post("/api/clients/bulk-transfer", {"from_agent": code_a, "to_agent": code_b})
    assert bulk_res.status_code == 200 and bulk_res.json["count"] == 1
    with app.app_context():
        assert ActivityEvent.query.filter(ActivityEvent.account_id == owner_id, ActivityEvent.type.like("management.%")).count() == owner_events_before + 1
        assert db.session.get(ClientContact, cid2).primary_agent_id == ub_id

    # Owner transfer does NOT notify Owner itself, while still writing to AuditLog
    assert owner.post(f"/api/clients/{cid1}/transfer", {"agent": code_a}).status_code == 200
    with app.app_context():
        assert ActivityEvent.query.filter(ActivityEvent.account_id == owner_id, ActivityEvent.type.like("management.%")).count() == owner_events_before + 1
        assert AuditLog.query.filter_by(action="client.transfer").count() == 2

    # Manager creates a viewing on their own client for self -> does NOT notify Owner
    with app.app_context():
        um_id = UserAccount.query.filter_by(account_code=code_m).first().id
        cm = ClientContact(phone="201299999999", name="Mgr Own Client", primary_agent_id=um_id)
        db.session.add(cm)
        db.session.commit()
        cm_id = cm.id
    assert mgr.post("/api/viewings", {"client_id": cm_id, "scheduled_at": _future_cairo_str(4)}).status_code == 201
    with app.app_context():
        assert ActivityEvent.query.filter(ActivityEvent.account_id == owner_id, ActivityEvent.type.like("management.%")).count() == owner_events_before + 1

    # Revoke permission -> immediate 403 on holder endpoints
    assert owner.patch(f"/api/accounts/{code_m}", {"permissions": []}).status_code == 200
    assert mgr.get("/api/conflicts").status_code == 403
    assert mgr.post(f"/api/clients/{cid1}/transfer", {"agent": code_b}).status_code == 403


def test_viewings_crud_cross_agent_privacy_morning_job_and_outcome_registry(app, owner, make_agent, make_property):
    from tests.conftest import Client

    code_a, pw_a = make_agent("va_agent", "va-pass-1", [])
    code_b, pw_b = make_agent("vb_agent", "vb-pass-1", [])
    code_m, pw_m = make_agent("vm_mgr", "vm-pass-1", ["clients.manage_all"])
    prop_code = make_property(title="Maadi Villa", publish_to=[code_a, code_b])

    with app.app_context():
        ua = UserAccount.query.filter_by(account_code=code_a).first()
        ub = UserAccount.query.filter_by(account_code=code_b).first()
        c_a = ClientContact(phone="201555555555", name="Hana OwnerClient", primary_agent_id=ua.id)
        db.session.add(c_a)
        db.session.commit()
        cid_a, ua_id, ub_id = c_a.id, ua.id, ub.id
        owner_id = UserAccount.query.filter_by(role="owner").first().id

    ag_a = Client(app)
    assert ag_a.login("va_agent", pw_a).status_code == 200
    ag_b = Client(app)
    assert ag_b.login("vb_agent", pw_b).status_code == 200
    mgr = Client(app)
    assert mgr.login("vm_mgr", pw_m).status_code == 200

    # Past time rejected
    past_str = (datetime.now(timezone.utc).astimezone(CAIRO) - timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:00")
    assert ag_a.post("/api/viewings", {"client_id": cid_a, "scheduled_at": past_str}).status_code == 400

    # Agent A creates viewing for self on own client
    t1 = _future_cairo_str(hours=3)
    r1 = ag_a.post("/api/viewings", {"client_id": cid_a, "scheduled_at": t1, "property_code": prop_code})
    assert r1.status_code == 201
    assert r1.json["overlap_warning"] is None
    v1_id = r1.json["viewing"]["id"]

    # 60-minute overlap warning on Agent A (does not block save)
    t2 = _future_cairo_str(hours=3.5)
    r2 = ag_a.post("/api/viewings", {"client_id": cid_a, "scheduled_at": t2})
    assert r2.status_code == 201
    assert r2.json["overlap_warning"] is not None

    # Agent A edits and cancels own viewing
    t1_upd = _future_cairo_str(hours=5)
    assert ag_a.patch(f"/api/viewings/{v1_id}", {"scheduled_at": t1_upd}).status_code == 200
    assert ag_a.post(f"/api/viewings/{v1_id}/cancel").status_code == 200

    # Manager assigns cross-agent viewing on A's client to Agent B
    t_cross = _future_cairo_str(hours=6)
    rc = mgr.post("/api/viewings", {"client_id": cid_a, "agent": code_b, "scheduled_at": t_cross, "property_code": prop_code})
    assert rc.status_code == 201
    vc_id = rc.json["viewing"]["id"]

    # Agent B sees ONLY restricted view in /api/clients/{cid_a}, /api/viewings & /api/viewings/bubble; 403 on notes/chat/edit/cancel
    rb_client = ag_b.get(f"/api/clients/{cid_a}")
    assert rb_client.status_code == 200
    assert rb_client.json["client"]["restricted"] is True
    assert "notes" not in rb_client.json["client"]
    assert "messages_counts" not in rb_client.json["client"]
    assert ag_b.get(f"/api/clients/{cid_a}/chat").status_code == 403
    assert ag_b.patch(f"/api/clients/{cid_a}/notes", {"notes": "blocked"}).status_code == 403
    assert ag_b.patch(f"/api/clients/{cid_a}/notes", {"notes": "nope"}).status_code == 403
    assert ag_b.patch(f"/api/viewings/{vc_id}", {"scheduled_at": _future_cairo_str(7)}).status_code == 403
    assert ag_b.post(f"/api/viewings/{vc_id}/cancel").status_code == 403

    vb_list = ag_b.get("/api/viewings").json["items"]
    assert len(vb_list) == 1
    assert vb_list[0]["restricted"] is True
    assert "client_id" not in vb_list[0]
    assert vb_list[0]["client"]["name"] == "Hana OwnerClient"
    assert ag_b.get("/api/clients").json["items"] == []

    # Manager cross-agent booking notified B, A, and Owner, and created NO conflict
    with app.app_context():
        assert ClientConflict.query.count() == 0
        types_sent = {(e.account_id, e.type) for e in ActivityEvent.query.all()}
        assert (ub_id, "viewing.create") in types_sent
        assert (ua_id, "viewing.client_create") in types_sent
        assert (owner_id, "management.viewing.create") in types_sent

    # Simulate viewing time reached -> bubble flags awaiting_feedback; save feedback + custom action key
    with app.app_context():
        v_obj = db.session.get(Viewing, vc_id)
        v_obj.scheduled_at = datetime.now(timezone.utc) - timedelta(minutes=10)
        db.session.commit()

    bubble = ag_b.get("/api/viewings/bubble").json
    assert bubble["awaiting_feedback_count"] == 1
    assert bubble["nearest"]["id"] == vc_id

    out_fb = ag_b.post(f"/api/viewings/{vc_id}/outcome", {"action": "feedback", "feedback_text": "Client liked the balcony"})
    assert out_fb.status_code == 200
    assert out_fb.json["viewing"]["feedback_text"] == "Client liked the balcony"
    assert out_fb.json["viewing"]["status"] == "done"

    out_extra = ag_b.post(f"/api/viewings/{vc_id}/outcome", {"action": "dummy_offer", "data": {"offer_amount": 4000000}})
    assert out_extra.status_code == 200
    assert out_extra.json["viewing"]["outcome"]["dummy_offer"]["offer_amount"] == 4000000
    assert ag_b.get("/api/viewings/bubble").json["awaiting_feedback_count"] == 0

    # 08:00 Africa/Cairo Morning Job (including summer DST UTC+3 catch-up + idempotency + same-day-after-08:00 skip)
    with app.app_context():
        sched_summer = datetime(2026, 7, 15, 11, 0, tzinfo=timezone.utc)
        created_early = datetime(2026, 7, 15, 4, 30, tzinfo=timezone.utc)  # 07:30 Cairo
        created_late = datetime(2026, 7, 15, 5, 30, tzinfo=timezone.utc)   # 08:30 Cairo (skip)

        v_early = Viewing(client_id=cid_a, agent_id=ua_id, scheduled_at=sched_summer, created_at=created_early, created_by=ua_id)
        v_late = Viewing(client_id=cid_a, agent_id=ua_id, scheduled_at=sched_summer, created_at=created_late, created_by=ua_id)
        db.session.add_all([v_early, v_late])
        db.session.commit()

        # Before 08:00 Cairo (04:59Z) -> 0 notifications
        assert clients_service.process_morning_viewing_notifications(datetime(2026, 7, 15, 4, 59, tzinfo=timezone.utc)) == 0
        # After 08:00 Cairo (catch-up at 08:40 Cairo == 05:40Z) -> notifies v_early once, skips v_late
        assert clients_service.process_morning_viewing_notifications(datetime(2026, 7, 15, 5, 40, tzinfo=timezone.utc)) == 1
        db.session.commit()
        # Re-run is strictly idempotent -> 0
        assert clients_service.process_morning_viewing_notifications(datetime(2026, 7, 15, 6, 0, tzinfo=timezone.utc)) == 0
        assert db.session.get(Viewing, v_early.id).notified_at is not None
        assert db.session.get(Viewing, v_late.id).notified_at is None


def test_client_chat_endpoint_permissions_readonly_merge_cursor_markers_and_restricted_view(
    app, owner, agent_client
):
    from app import services
    from app.models import MessageMedia

    ag_owner, code_owner = agent_client("ch_owner", "pass-1234", ["whatsapp.view_assigned"])
    ag_prev, code_prev = agent_client("ch_prev", "pass-1234", ["whatsapp.view_assigned"])
    ag_holder, code_holder = agent_client("ch_holder", "pass-1234", ["whatsapp.view_assigned", "clients.manage_all"])
    ag_assigned, code_assigned = agent_client("ch_assigned", "pass-1234", ["whatsapp.view_assigned"])
    ag_other, code_other = agent_client("ch_other", "pass-1234", ["whatsapp.view_assigned"])

    t0 = datetime(2026, 6, 1, 10, 0, tzinfo=timezone.utc)
    with app.app_context():
        u_owner = UserAccount.query.filter_by(account_code=code_owner).first()
        u_prev = UserAccount.query.filter_by(account_code=code_prev).first()
        u_assigned = UserAccount.query.filter_by(account_code=code_assigned).first()

        l_prev = WhatsAppPhoneNumber(agent_id=u_prev.id, phone_number_id="pn-ch-prev", display_number="20100000901", active=True)
        l_owner = WhatsAppPhoneNumber(agent_id=u_owner.id, phone_number_id="pn-ch-owner", display_number="20100000902", active=True)
        db.session.add_all([l_prev, l_owner])
        db.session.flush()

        client = ClientContact(phone="201099112233", name="Unified Chat Client", primary_agent_id=u_prev.id, created_at=t0)
        db.session.add(client)
        db.session.flush()

        # Previous owner conversation (with unread_count=3 to verify read-only guarantee)
        conv_prev = Conversation(
            contact_id=client.id,
            number_id=l_prev.id,
            assigned_account_id=u_prev.id,
            unread_count=3,
            created_at=t0,
            last_message_at=t0 + timedelta(minutes=10),
        )
        # Current owner conversation (with unread_count=2)
        conv_owner = Conversation(
            contact_id=client.id,
            number_id=l_owner.id,
            assigned_account_id=u_owner.id,
            unread_count=2,
            created_at=t0 + timedelta(minutes=20),
            last_message_at=t0 + timedelta(minutes=40),
        )
        db.session.add_all([conv_prev, conv_owner])
        db.session.flush()

        m1 = Message(conversation_id=conv_prev.id, direction="in", msg_type="text", body="M1 prev in", sender_phone=client.phone, timestamp=t0 + timedelta(minutes=1), status="received")
        m2 = Message(conversation_id=conv_prev.id, direction="out", msg_type="image", body="M2 prev img", recipient_phone=client.phone, timestamp=t0 + timedelta(minutes=5), status="delivered")
        m3 = Message(conversation_id=conv_owner.id, direction="in", msg_type="audio", body="", sender_phone=client.phone, timestamp=t0 + timedelta(minutes=25), status="received")
        m4 = Message(conversation_id=conv_owner.id, direction="out", msg_type="document", body="Brochure", recipient_phone=client.phone, timestamp=t0 + timedelta(minutes=30), status="delivered")
        m5 = Message(conversation_id=conv_owner.id, direction="in", msg_type="text", body="M5 latest", sender_phone=client.phone, timestamp=t0 + timedelta(minutes=40), status="received")
        db.session.add_all([m1, m2, m3, m4, m5])
        db.session.flush()

        db.session.add_all([
            MessageMedia(message_id=m2.id, media_id="med-img-1", mime="image/jpeg", filename="villa.jpg", status="stored"),
            MessageMedia(message_id=m3.id, media_id="med-aud-1", mime="audio/ogg", filename="voice.ogg", status="stored"),
            MessageMedia(message_id=m4.id, media_id="med-doc-1", mime="application/pdf", filename="brochure.pdf", status="stored"),
        ])
        db.session.commit()
        cid = client.id
        conv_prev_id = conv_prev.id
        conv_owner_id = conv_owner.id

    # Perform ownership transfer (prev -> owner) + schedule/edit/cancel viewing so markers are recorded in AuditLog
    tr_res = owner.post(f"/api/clients/{cid}/transfer", {"agent": code_owner})
    assert tr_res.status_code == 200

    v_create = owner.post("/api/viewings", {
        "client_id": cid,
        "agent": code_assigned,
        "scheduled_at": _future_cairo_str(hours=6),
    })
    assert v_create.status_code == 201
    vid = v_create.json["viewing"]["id"]

    v_edit = owner.patch(f"/api/viewings/{vid}", {"scheduled_at": _future_cairo_str(hours=8)})
    assert v_edit.status_code == 200

    v_cancel = owner.post(f"/api/viewings/{vid}/cancel")
    assert v_cancel.status_code == 200

    # --- 1. Permission Matrix for GET /api/clients/<id>/chat ---
    # Owner -> 200
    assert owner.get(f"/api/clients/{cid}/chat").status_code == 200
    # Current owning agent -> 200
    assert ag_owner.get(f"/api/clients/{cid}/chat").status_code == 200
    # Holder of clients.manage_all with default whatsapp_visibility='assigned' -> 403
    r_holder_denied = ag_holder.get(f"/api/clients/{cid}/chat")
    assert r_holder_denied.status_code == 403
    assert r_holder_denied.json["error"]["code"] == "chat_forbidden"
    # Assigned non-owning agent -> NEVER allowed (403)
    assert ag_assigned.get(f"/api/clients/{cid}/chat").status_code == 403
    # Other unrelated agent -> 403
    assert ag_other.get(f"/api/clients/{cid}/chat").status_code == 403

    # Holder of clients.manage_all when whatsapp_visibility='all_agents' -> 200 (matches existing app visibility)
    with app.app_context():
        services.set_setting("whatsapp_visibility", "all_agents")
        db.session.commit()
    assert ag_holder.get(f"/api/clients/{cid}/chat").status_code == 200
    # Assigned non-owning agent STILL 403 even when whatsapp_visibility='all_agents'
    assert ag_assigned.get(f"/api/clients/{cid}/chat").status_code == 403
    with app.app_context():
        services.set_setting("whatsapp_visibility", "assigned")
        db.session.commit()

    # --- 2. Read-only guarantee: unread counts and message statuses must NOT change ---
    with app.app_context():
        assert db.session.get(Conversation, conv_prev_id).unread_count == 3
        assert db.session.get(Conversation, conv_owner_id).unread_count == 2

    # --- 3. Cross-agent merge ordering, agent labels, media chips, and transfer/viewing markers ---
    full_chat = owner.get(f"/api/clients/{cid}/chat?limit=50").json
    msgs = full_chat["messages"]
    assert [m["body"] for m in msgs] == ["M1 prev in", "M2 prev img", "", "Brochure", "M5 latest"]
    assert [m["agent"]["code"] for m in msgs] == [code_prev, code_prev, code_owner, code_owner, code_owner]
    assert msgs[1]["media"][0]["label"] == "Image"
    assert msgs[2]["media"][0]["label"] == "Voice"
    assert msgs[3]["media"][0]["label"] == "Document"
    assert full_chat["has_more"] is False

    marker_kinds = [mk["kind"] for mk in full_chat["markers"]]
    assert "transfer" in marker_kinds
    assert "viewing_create" in marker_kinds
    assert "viewing_update" in marker_kinds
    assert "viewing_cancel" in marker_kinds

    # --- 4. Cursor pagination walks backward cleanly without duplicates ---
    p1 = owner.get(f"/api/clients/{cid}/chat?limit=2").json
    assert len(p1["messages"]) == 2
    assert [m["body"] for m in p1["messages"]] == ["Brochure", "M5 latest"]
    assert p1["has_more"] is True and p1["next_before"]

    p2 = owner.get(f"/api/clients/{cid}/chat?limit=2&before={p1['next_before']}").json
    assert len(p2["messages"]) == 2
    assert [m["body"] for m in p2["messages"]] == ["M2 prev img", ""]
    assert p2["has_more"] is True and p2["next_before"]

    p3 = owner.get(f"/api/clients/{cid}/chat?limit=2&before={p2['next_before']}").json
    assert len(p3["messages"]) == 1
    assert [m["body"] for m in p3["messages"]] == ["M1 prev in"]
    assert p3["has_more"] is False

    all_paginated_ids = [m["id"] for m in p3["messages"] + p2["messages"] + p1["messages"]]
    assert all_paginated_ids == [m["id"] for m in msgs]

    # --- 5. Restricted view contents for assigned non-owning agent ---
    # Create an active viewing assigned to ag_assigned so restricted view has a viewing + feedback box
    r_det = ag_assigned.get(f"/api/clients/{cid}")
    assert r_det.status_code == 200
    rc = r_det.json["client"]
    assert rc["restricted"] is True
    assert rc["name"] == "Unified Chat Client"
    assert rc["display_phone"] == "+201099112233"
    assert len(rc["viewings"]) == 1
    assert rc["can_view_chat"] is False
    assert rc["can_edit_notes"] is False
    assert "notes" not in rc
    assert "messages_counts" not in rc
    assert "property_inquiries" not in rc
    assert "conflicts" not in rc
    assert "owner_agent" not in rc

    # Unrelated agent still gets 403 on client detail
    assert ag_other.get(f"/api/clients/{cid}").status_code == 403

    # Notes PATCH returns notes_last_edited metadata
    n_res = ag_owner.patch(f"/api/clients/{cid}/notes", {"notes": "VIP client"})
    assert n_res.status_code == 200
    assert n_res.json["notes"] == "VIP client"
    assert n_res.json["notes_last_edited"]["by_code"] == code_owner

