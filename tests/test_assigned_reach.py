"""Tests for Phase 5: Assigned Reach (`client_property_records`, recording, read-only API, CSV BOM, backfill)."""
from datetime import timedelta

from app import agents_data, assigned_reach
from app.extensions import db
from app.models import (
    AssignmentBatch,
    CentralProperty,
    ClientContact,
    ClientPropertyRecord,
    Conversation,
    Message,
    PropertyAssignment,
    PropertyInquiry,
    UserAccount,
    WhatsAppPhoneNumber,
    utcnow,
)


def _preset_id(owner, label):
    presets = owner.get("/api/assignments/presets").json["presets"]
    return next(p["id"] for p in presets if p["label"] == label)


def _setup_wa_conversation(agent_code: str, client_phone: str, client_name: str):
    agent = UserAccount.query.filter_by(account_code=agent_code).first()
    assert agent is not None
    line = WhatsAppPhoneNumber.query.filter_by(agent_id=agent.id).first()
    if line is None:
        line = WhatsAppPhoneNumber(
            agent_id=agent.id,
            phone_number_id=f"pn-{agent.account_code}-{agent.id}",
            display_number=f"+20100000{agent.id:04d}",
            active=True,
        )
        db.session.add(line)
        db.session.flush()
    contact = ClientContact.query.filter_by(phone=client_phone).first()
    if contact is None:
        contact = ClientContact(phone=client_phone, name=client_name)
        db.session.add(contact)
        db.session.flush()
    conv = Conversation.query.filter_by(contact_id=contact.id, number_id=line.id).first()
    if conv is None:
        conv = Conversation(contact_id=contact.id, number_id=line.id, assigned_account_id=agent.id)
        db.session.add(conv)
        db.session.flush()
    return agent, line, contact, conv


def _add_inbound_inquiry_msg(conv, line, prop_code: str, occurred_at, provider_id: str):
    msg = Message(
        conversation_id=conv.id,
        direction="in",
        provider_message_id=provider_id,
        msg_type="text",
        body=f"Interested in property {prop_code}",
        sender_phone="201111111111",
        recipient_phone=line.display_number,
        timestamp=occurred_at,
        status="received",
    )
    db.session.add(msg)
    db.session.flush()
    res = agents_data.process_message_for_inquiries(msg, conv=conv, line=line)
    db.session.commit()
    return msg, res


def test_overlapping_categories_picks_most_recent_starts_at(app, owner, agent_client, make_property):
    _, a1_code = agent_client("reach_a1", permissions=["property.view_published"])
    prop_code = make_property("Sea View Villa", publish_to=[a1_code])
    week_id = _preset_id(owner, "Week")

    b1 = owner.post("/api/assignments/batches", {
        "preset_id": week_id, "agent_ids": [a1_code], "property_ids": [prop_code], "name": "Older Campaign",
    }).json["batch"]["id"]
    b2 = owner.post("/api/assignments/batches", {
        "preset_id": week_id, "agent_ids": [a1_code], "property_ids": [prop_code], "name": "Newer Campaign",
    }).json["batch"]["id"]

    now = utcnow()
    with app.app_context():
        pa1 = PropertyAssignment.query.filter_by(batch_id=b1).first()
        pa2 = PropertyAssignment.query.filter_by(batch_id=b2).first()
        pa1.starts_at = now - timedelta(days=5)
        pa1.ends_at = now + timedelta(days=5)
        pa2.starts_at = now - timedelta(days=1)
        pa2.ends_at = now + timedelta(days=5)
        db.session.commit()

        _, line, contact, conv = _setup_wa_conversation(a1_code, "201012345601", "Mona Adel")
        msg, res = _add_inbound_inquiry_msg(conv, line, prop_code, now - timedelta(hours=2), "wamid-overlap-1")
        assert res["inquiries_created"] == 1

        rec = ClientPropertyRecord.query.filter_by(message_id=msg.id).first()
        assert rec is not None
        assert rec.was_assigned is True
        assert rec.batch_id == b2
        assert rec.batch_name_snapshot == "Newer Campaign"
        assert rec.client_name_snapshot == "Mona Adel"
        assert rec.property_code_snapshot == prop_code
        assert rec.property_title_snapshot == "Sea View Villa"
        assert rec.backfilled is False


def test_expired_window_still_attributed_and_after_window_is_unassigned(app, owner, agent_client, make_property):
    _, a1_code = agent_client("reach_exp", permissions=["property.view_published"])
    prop_code = make_property("Garden Duplex", publish_to=[a1_code])
    day_id = _preset_id(owner, "Day")

    b_id = owner.post("/api/assignments/batches", {
        "preset_id": day_id, "agent_ids": [a1_code], "property_ids": [prop_code], "name": "Expired Batch",
    }).json["batch"]["id"]

    now = utcnow()
    with app.app_context():
        pa = PropertyAssignment.query.filter_by(batch_id=b_id).first()
        batch = db.session.get(AssignmentBatch, b_id)
        pa.starts_at = now - timedelta(days=10)
        pa.ends_at = now - timedelta(days=4)
        pa.status = "expired"
        batch.starts_at = pa.starts_at
        batch.ends_at = pa.ends_at
        batch.status = "expired"
        db.session.commit()

        _, line, _, conv = _setup_wa_conversation(a1_code, "201012345602", "Karim Hassan")
        # Inside expired window -> attributed!
        m_inside, _ = _add_inbound_inquiry_msg(conv, line, prop_code, now - timedelta(days=6), "wamid-exp-in")
        # After expired window (>24h after first inquiry) -> unassigned!
        m_after, _ = _add_inbound_inquiry_msg(conv, line, prop_code, now - timedelta(days=2), "wamid-exp-out")

        rec_in = ClientPropertyRecord.query.filter_by(message_id=m_inside.id).first()
        rec_out = ClientPropertyRecord.query.filter_by(message_id=m_after.id).first()
        assert rec_in is not None and rec_in.was_assigned is True and rec_in.batch_id == b_id
        assert rec_out is not None and rec_out.was_assigned is False and rec_out.batch_id is None


def test_unassigned_inquiry_saved_false_and_excluded_from_chart(app, owner, agent_client, make_property):
    _, a1_code = agent_client("reach_unass", permissions=["property.view_published"])
    prop_code = make_property("Unassigned Loft", publish_to=[a1_code])
    now = utcnow()

    with app.app_context():
        _, line, _, conv = _setup_wa_conversation(a1_code, "201012345603", "Nour Sami")
        msg, _ = _add_inbound_inquiry_msg(conv, line, prop_code, now - timedelta(hours=1), "wamid-unass-1")
        rec = ClientPropertyRecord.query.filter_by(message_id=msg.id).first()
        assert rec is not None
        assert rec.was_assigned is False
        assert rec.batch_id is None

    res = owner.get("/api/assignments/reach?scope=time&range=month")
    assert res.status_code == 200
    body = res.json
    assert body["total"]["total_inquiries"] == 0
    assert body["total"]["total_unique_clients"] == 0
    assert body["by_property"] == []
    assert body["records"]["total"] == 0


def test_deduplication_and_recording_failure_never_breaks_inquiry(app, owner, agent_client, make_property, monkeypatch):
    _, a1_code = agent_client("reach_dedup", permissions=["property.view_published"])
    prop_code = make_property("Corner Studio", publish_to=[a1_code])
    now = utcnow()

    with app.app_context():
        agent, line, contact, conv = _setup_wa_conversation(a1_code, "201012345604", "Youssef Ali")
        prop = CentralProperty.query.filter_by(code=prop_code).first()

        # Deduplicate on (client_id, property_id, agent_id, message_id)
        r1 = assigned_reach.record_client_property_reach(
            client_id=contact.id, property_id=prop.id, agent_id=agent.id, message_id=999001, occurred_at=now,
        )
        r2 = assigned_reach.record_client_property_reach(
            client_id=contact.id, property_id=prop.id, agent_id=agent.id, message_id=999001, occurred_at=now,
        )
        db.session.commit()
        assert r1 is not None and r2 is not None and r1.id == r2.id
        assert ClientPropertyRecord.query.filter_by(message_id=999001).count() == 1

        # Deduplicate even when message_id is None
        rn1 = assigned_reach.record_client_property_reach(
            client_id=contact.id, property_id=prop.id, agent_id=agent.id, message_id=None, occurred_at=now,
        )
        rn2 = assigned_reach.record_client_property_reach(
            client_id=contact.id, property_id=prop.id, agent_id=agent.id, message_id=None, occurred_at=now,
        )
        db.session.commit()
        assert rn1 is not None and rn2 is not None and rn1.id == rn2.id
        assert ClientPropertyRecord.query.filter(
            ClientPropertyRecord.client_id == contact.id,
            ClientPropertyRecord.property_id == prop.id,
            ClientPropertyRecord.message_id.is_(None),
        ).count() == 1

        # Simulate unexpected failure inside reach attribution -> inquiry write MUST still succeed!
        def _boom(*args, **kwargs):
            raise RuntimeError("simulated attribution failure")

        monkeypatch.setattr(assigned_reach, "find_assignment_for_reach", _boom)
        msg, res = _add_inbound_inquiry_msg(conv, line, prop_code, now - timedelta(minutes=10), "wamid-fail-safe")
        assert res["inquiries_created"] == 1
        assert PropertyInquiry.query.filter_by(trigger_message_id=msg.id).count() == 1


def test_permission_scoping_read_only_and_csv_bom(app, owner, agent_client, make_property):
    a1, a1_code = agent_client("reach_p1", permissions=["property.view_published"])
    a2, a2_code = agent_client("reach_p2", permissions=["property.view_published"])
    mgr, mgr_code = agent_client("reach_mgr", permissions=["property.view_published", "properties.assign"])
    p1 = make_property("شقة حي الجامعة", publish_to=[a1_code, a2_code])
    p2 = make_property("فيلا التجمع", publish_to=[a1_code, a2_code])
    week_id = _preset_id(owner, "Week")

    owner.post("/api/assignments/batches", {
        "preset_id": week_id, "agent_ids": [a1_code], "property_ids": [p1], "name": "حملة المنصورة",
    })
    owner.post("/api/assignments/batches", {
        "preset_id": week_id, "agent_ids": [a2_code], "property_ids": [p2], "name": "حملة القاهرة",
    })

    now = utcnow()
    with app.app_context():
        for pa in PropertyAssignment.query.all():
            pa.starts_at = now - timedelta(hours=2)
        db.session.commit()
        _, l1, _, c1 = _setup_wa_conversation(a1_code, "201022223301", "عميل أول")
        _, l2, _, c2 = _setup_wa_conversation(a2_code, "201022223302", "عميل ثاني")
        _add_inbound_inquiry_msg(c1, l1, p1, now - timedelta(minutes=30), "wamid-perm-1")
        _add_inbound_inquiry_msg(c2, l2, p2, now - timedelta(minutes=20), "wamid-perm-2")

    # Agent 1 sees ONLY own reach
    r_a1 = a1.get("/api/assignments/reach?scope=time&range=month")
    assert r_a1.status_code == 200
    assert r_a1.json["can_view_all"] is False
    assert r_a1.json["can_export_csv"] is False
    assert r_a1.json["total"]["total_inquiries"] == 1
    assert r_a1.json["records"]["items"][0]["property_code"] == p1

    # Agent 1 requesting Agent 2's reach -> 403
    assert a1.get(f"/api/assignments/reach?agent_id={a2_code}").status_code == 403
    # Agent 1 requesting CSV -> 403
    assert a1.get("/api/assignments/reach?format=csv").status_code == 403

    # Owner and properties.assign holder see both agents and can filter
    r_owner = owner.get("/api/assignments/reach?scope=time&range=month")
    assert r_owner.status_code == 200
    assert r_owner.json["total"]["total_inquiries"] == 2
    assert r_owner.json["can_export_csv"] is True

    r_mgr_filtered = mgr.get(f"/api/assignments/reach?scope=time&range=month&agent_id={a2_code}")
    assert r_mgr_filtered.status_code == 200
    assert r_mgr_filtered.json["total"]["total_inquiries"] == 1
    assert r_mgr_filtered.json["records"]["items"][0]["property_code"] == p2

    # CSV export includes UTF-8 BOM and Arabic content
    csv_res = mgr.get("/api/assignments/reach?format=csv&scope=time&range=month")
    assert csv_res.status_code == 200
    assert csv_res.data.startswith(b"\xef\xbb\xbf")
    text = csv_res.data.decode("utf-8-sig")
    assert "شقة حي الجامعة" in text
    assert "عميل أول" in text
    assert "حملة المنصورة" in text

    # Strictly read-only: no create/update/delete endpoints
    assert owner.post("/api/assignments/reach", {}).status_code == 405
    assert owner.delete("/api/assignments/reach").status_code == 405


def test_snapshots_unchanged_after_rename_or_delete(app, owner, agent_client, make_property):
    _, a1_code = agent_client("reach_snap", permissions=["property.view_published"])
    prop_code = make_property("Original Title", publish_to=[a1_code])
    week_id = _preset_id(owner, "Week")

    b_id = owner.post("/api/assignments/batches", {
        "preset_id": week_id, "agent_ids": [a1_code], "property_ids": [prop_code], "name": "Original Category",
    }).json["batch"]["id"]

    now = utcnow()
    with app.app_context():
        for pa in PropertyAssignment.query.all():
            pa.starts_at = now - timedelta(hours=2)
        db.session.commit()
        _, line, contact, conv = _setup_wa_conversation(a1_code, "201099998801", "Original Client")
        _add_inbound_inquiry_msg(conv, line, prop_code, now - timedelta(minutes=15), "wamid-snap-1")

        # Mutate / delete underlying records
        contact.name = "Renamed Client"
        prop = CentralProperty.query.filter_by(code=prop_code).first()
        prop.title = "Renamed Property"
        prop.status = "deleted"
        prop.deleted_at = utcnow()
        batch = db.session.get(AssignmentBatch, b_id)
        batch.name = "Renamed Category"
        db.session.delete(batch)
        db.session.commit()

    res = owner.get("/api/assignments/reach?scope=time&range=month")
    assert res.status_code == 200
    rec = res.json["records"]["items"][0]
    assert rec["client_name"] == "Original Client"
    assert rec["property_code"] == prop_code
    assert rec["property_title"] == "Original Title"
    assert rec["category"] == "Original Category"
    prop_row = res.json["by_property"][0]
    assert prop_row["title_snapshot"] == "Original Title"


def test_category_mode_default_range_union_clamped_to_now_and_backfill(app, owner, agent_client, make_property):
    _, a1_code = agent_client("reach_cat", permissions=["property.view_published"])
    prop_code = make_property("Penthouse A", publish_to=[a1_code])
    week_id = _preset_id(owner, "Week")

    b1 = owner.post("/api/assignments/batches", {
        "preset_id": week_id, "agent_ids": [a1_code], "property_ids": [prop_code], "name": "Cat One",
    }).json["batch"]["id"]
    b2 = owner.post("/api/assignments/batches", {
        "preset_id": week_id, "agent_ids": [a1_code], "property_ids": [prop_code], "name": "Cat Two",
    }).json["batch"]["id"]

    now = utcnow()
    today_cairo = assigned_reach._cairo_day(now).isoformat()
    expected_from = assigned_reach._cairo_day(now - timedelta(days=14)).isoformat()
    expected_b1_end = assigned_reach._cairo_day(now - timedelta(days=7)).isoformat()

    with app.app_context():
        batch1 = db.session.get(AssignmentBatch, b1)
        pa1 = PropertyAssignment.query.filter_by(batch_id=b1).first()
        batch1.starts_at = now - timedelta(days=14)
        batch1.ends_at = now - timedelta(days=7)
        pa1.starts_at = batch1.starts_at
        pa1.ends_at = batch1.ends_at

        batch2 = db.session.get(AssignmentBatch, b2)
        pa2 = PropertyAssignment.query.filter_by(batch_id=b2).first()
        batch2.starts_at = now - timedelta(days=4)
        batch2.ends_at = now + timedelta(days=10)  # future -> must clamp to now
        pa2.starts_at = batch2.starts_at
        pa2.ends_at = batch2.ends_at

        # Insert a past PropertyInquiry manually inside Cat One without a reach record, plus one outside all windows
        agent, line, contact, conv = _setup_wa_conversation(a1_code, "201077776601", "Backfill Client")
        m_past = Message(
            conversation_id=conv.id, direction="in", provider_message_id="wamid-bf-1",
            msg_type="text", body=prop_code, sender_phone="201077776601",
            recipient_phone=line.display_number, timestamp=now - timedelta(days=10), status="received",
        )
        m_unmatched = Message(
            conversation_id=conv.id, direction="in", provider_message_id="wamid-bf-2",
            msg_type="text", body=prop_code, sender_phone="201077776601",
            recipient_phone=line.display_number, timestamp=now - timedelta(days=20), status="received",
        )
        db.session.add_all([m_past, m_unmatched])
        db.session.flush()
        db.session.add_all([
            PropertyInquiry(
                contact_id=contact.id, conversation_id=conv.id, line_id=line.id, agent_id=agent.id,
                property_code=prop_code, source="post_text", trigger_message_id=m_past.id,
                inquired_at=now - timedelta(days=10), window_end_at=now - timedelta(days=9),
            ),
            PropertyInquiry(
                contact_id=contact.id, conversation_id=conv.id, line_id=line.id, agent_id=agent.id,
                property_code=prop_code, source="post_text", trigger_message_id=m_unmatched.id,
                inquired_at=now - timedelta(days=20), window_end_at=now - timedelta(days=19),
            ),
        ])
        db.session.commit()

        # Dry run first
        dry = assigned_reach.backfill_assigned_reach(dry_run=True)
        assert dry["matched_assignments"] == 1
        assert dry["records_created"] == 1
        assert ClientPropertyRecord.query.count() == 0

        # Real run -> creates 1 backfilled record; second run is idempotent
        real = assigned_reach.backfill_assigned_reach(dry_run=False)
        assert real["records_created"] == 1
        rec = ClientPropertyRecord.query.first()
        assert rec is not None and rec.backfilled is True and rec.was_assigned is True and rec.batch_id == b1

        again = assigned_reach.backfill_assigned_reach(dry_run=False)
        assert again["records_created"] == 0
        assert again["skipped_existing"] == 1

    # Category mode with both batches -> union clamped to now
    r_union = owner.get(f"/api/assignments/reach?scope=category&batch_ids[]={b1}&batch_ids[]={b2}")
    assert r_union.status_code == 200
    assert r_union.json["from"] == expected_from
    assert r_union.json["to"] == today_cairo

    # Category mode with only ended batch 1 -> exact batch 1 window
    r_b1 = owner.get(f"/api/assignments/reach?scope=category&batch_ids[]={b1}")
    assert r_b1.status_code == 200
    assert r_b1.json["from"] == expected_from
    assert r_b1.json["to"] == expected_b1_end


def test_agent_detail_timeline_includes_selected_campaign_messages_line(app, owner, agent_client, make_property):
    _, a1_code = agent_client("reach_line", permissions=["property.view_published"])
    p1 = make_property("Campaign Unit A", publish_to=[a1_code])
    p2 = make_property("Campaign Unit B", publish_to=[a1_code])
    week_id = _preset_id(owner, "Week")

    b1 = owner.post("/api/assignments/batches", {
        "preset_id": week_id, "agent_ids": [a1_code], "property_ids": [p1], "name": "Campaign Alpha",
    }).json["batch"]["id"]
    b2 = owner.post("/api/assignments/batches", {
        "preset_id": week_id, "agent_ids": [a1_code], "property_ids": [p2], "name": "Campaign Beta",
    }).json["batch"]["id"]

    now = utcnow()
    with app.app_context():
        for pa in PropertyAssignment.query.all():
            pa.starts_at = now - timedelta(hours=3)
        db.session.commit()
        _, line, _, conv1 = _setup_wa_conversation(a1_code, "201055554401", "Timeline Client 1")
        _, _, _, conv2 = _setup_wa_conversation(a1_code, "201055554402", "Timeline Client 2")
        # Client 1 interacts with BOTH p1 and p2; Client 2 interacts with p2 -> 2 unique people total, 1 in Alpha, 2 in Beta
        _add_inbound_inquiry_msg(conv1, line, p1, now - timedelta(minutes=25), "wamid-tl-1")
        _add_inbound_inquiry_msg(conv1, line, p2, now - timedelta(minutes=20), "wamid-tl-2")
        _add_inbound_inquiry_msg(conv2, line, p2, now - timedelta(minutes=10), "wamid-tl-3")

    # Default (all assigned properties) -> 2 unique people across ok buckets
    r_all = owner.get(f"/api/agents/{a1_code}?range=week")
    assert r_all.status_code == 200
    g_all = r_all.json["graph"]
    assert g_all["selected_campaign"] == "all"
    assert len(g_all["campaigns"]) == 2
    assert g_all["assigned_people_total"] == 2
    assert sum((b["assigned_people"] or 0) for b in g_all["buckets"]) == 2

    # Filtered to Campaign Alpha only -> 1 unique person (Client 1)
    r_b1 = owner.get(f"/api/agents/{a1_code}?range=week&batch_id={b1}")
    assert r_b1.status_code == 200
    g_b1 = r_b1.json["graph"]
    assert g_b1["selected_campaign"] == b1
    assert g_b1["selected_campaign_name"] == "Campaign Alpha"
    assert g_b1["assigned_people_total"] == 1
    assert sum((b["assigned_people"] or 0) for b in g_b1["buckets"]) == 1

    # Filtered to Campaign Beta only -> 2 unique people (Client 1 + Client 2)
    r_b2 = owner.get(f"/api/agents/{a1_code}?range=week&batch_id={b2}")
    assert r_b2.status_code == 200
    assert r_b2.json["graph"]["assigned_people_total"] == 2

    # Hidden via batch_id=none -> all assigned_people are None
    r_none = owner.get(f"/api/agents/{a1_code}?range=week&batch_id=none")
    assert r_none.status_code == 200
    assert all(b["assigned_people"] is None for b in r_none.json["graph"]["buckets"])
