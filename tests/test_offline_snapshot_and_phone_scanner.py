"""Phase 2 tests: Egyptian phone scanner, field privacy registry, CACHE_POLICY, and GET /api/offline/snapshot."""
import gzip
import io
import json
from datetime import datetime

import pytest
from PIL import Image

from app import offline_policy, phone_scanner, properties as props_svc
from app.extensions import db
from app.models import (
    ClientContact,
    Conversation,
    Message,
    UserAccount,
    WhatsAppPhoneNumber,
    utcnow,
)


# -------------------- Section 7: Phone Scanner Unit Tests --------------------
@pytest.mark.parametrize("text", [
    "Call me at 01012345678",
    "My Vodafone number is 010-1234-5678",
    "Etisalat: 011 2345 6789",
    "Orange: (012) 3456.7890",
    "WE: 015_9876_5432",
    "Intl plus: +20 100 123 4567",
    "Intl 0020: 0020 112-345-6789",
    "Intl compact: +201223344556",
    "Intl 0020 compact: 00201551234567",
    "WhatsApp bare 20: 201098765432",
    "Arabic-Indic mobile: رقمي ٠١٠١٢٣٤٥٦٧٨",
    "Arabic-Indic spaced: كلمني على ٠١٢ ٣٤٥٦ ٧٨٩٠",
    "Arabic-Indic +20: +٢٠ ١١١ ٢٢٢ ٣٣٣٣",
    "Persian digits: ۰۱۵۱۲۳۴۵۶۷۸",
    "RTL marks & slashes: \u200f010/1234\\5678\u200e",
    "Pipes: 011|2233|4455",
    "Cairo landline: 02 2345 6789",
    "Cairo landline dashed: 02-2735-1122",
    "Alexandria landline: 03 456 7890",
    "Mansoura landline: 050 234 5678",
    "Intl Cairo landline: +20 2 2345 6789",
    "Arabic landline: تليفون المكتب ٠٢ ٢٣٤٥ ٦٧٨٩",
])
def test_phone_scanner_matches_egyptian_numbers(text):
    assert phone_scanner.has_phone(text) is True, f"Expected phone match for: {text!r}"


@pytest.mark.parametrize("text", [
    "",
    "Apartment 180 m2 in New Cairo",
    "Price is 3,500,000 EGP",
    "Down payment 1500000 and installments over 8 years",
    "Total price 12000000 EGP",
    "Property ref A001-AAA-000001",
    "Property ref A002-AAB-000123",
    "Viewing on 01/05/2026 at 3:00 PM",
    "Delivery date 02/05/2026",
    "Available from 03/05/2026",
    "Created on 2026-12-03",
    "Order #1234567",
    "Floor 3, 3 bedrooms, 2 bathrooms, 150 sqm",
    "Invalid mobile prefix 01312345678",
    "Too short 0101234567",
    "Too long 010123456789",
])
def test_phone_scanner_ignores_non_phone_numbers(text):
    assert phone_scanner.has_phone(text) is False, f"Unexpected false positive for: {text!r}"


def test_message_hooks_and_rescan_job(app, owner):
    with app.app_context():
        owner = UserAccount.query.filter_by(role="owner").one()
        line = WhatsAppPhoneNumber(phone_number_id="test_scan_line", display_number="201099990000", agent_id=owner.id, active=True)
        db.session.add(line)
        contact = ClientContact(phone="201011112222", name="Scanner Client", primary_agent_id=owner.id)
        db.session.add(contact)
        db.session.flush()
        conv = Conversation(contact_id=contact.id, number_id=line.id, assigned_account_id=owner.id, last_inbound_at=utcnow())
        db.session.add(conv)
        db.session.flush()

        m1 = Message(conversation_id=conv.id, direction="in", msg_type="text", body="Looking for a 3BR flat, 3,000,000 EGP", status="received")
        m2 = Message(conversation_id=conv.id, direction="in", msg_type="text", body="رقمي ٠١٠١٢٣٤٥٦٧٨", status="received")
        db.session.add_all([m1, m2])
        db.session.commit()

        assert m1.has_phone is False and m1.scanner_version == phone_scanner.SCANNER_VERSION
        assert m2.has_phone is True and m2.scanner_version == phone_scanner.SCANNER_VERSION
        # Real message body is never deleted or altered
        assert m2.body == "رقمي ٠١٠١٢٣٤٥٦٧٨"

        # Editing message body re-evaluates has_phone automatically
        m1.body = "Actually call +20 122 333 4444"
        db.session.commit()
        assert m1.has_phone is True

        # Simulate outdated scanner_version=0 row and run re-scan job
        Message.query.filter_by(id=m2.id).update({"has_phone": False, "scanner_version": 0})
        db.session.commit()
        res = phone_scanner.rescan_messages()
        assert res["scanned"] == 1
        assert res["flagged"] == 1
        assert res["updated"] == 1
        refreshed = db.session.get(Message, m2.id)
        assert refreshed.has_phone is True
        assert refreshed.scanner_version == phone_scanner.SCANNER_VERSION


# -------------------- Section 5: Field Registry Privacy --------------------
def test_field_registry_private_defaults_fail_closed(app):
    with app.app_context():
        core_defs = {d["key"]: d for d in props_svc.list_core_field_defs()}
        assert core_defs["title"]["private"] is False
        assert core_defs["price"]["private"] is False
        assert core_defs["contact_info"]["private"] is True
        assert core_defs["ai_instructions"]["private"] is True

        assert offline_policy.is_field_private("property", "title") is False
        assert offline_policy.is_field_private("property", "contact_info") is True
        assert offline_policy.is_field_private("property", "internal_notes") is True
        assert offline_policy.is_field_private("property", "unknown_brand_new_field") is True
        assert offline_policy.is_field_private("client", "phone") is True
        assert offline_policy.is_field_private("unknown_entity", "anything") is True


# -------------------- Sections 4, 6, 7, 8: Snapshot Endpoint --------------------
def _jpeg_bytes():
    buf = io.BytesIO()
    Image.new("RGB", (16, 16), (30, 90, 180)).save(buf, "JPEG")
    return buf.getvalue()


def test_offline_snapshot_agent_excludes_clients_and_private_fields_and_tombstones_phones(app, owner, agent_client, anon):
    # Unauthenticated access is rejected
    assert anon.get("/api/offline/snapshot").status_code == 401

    # Create an agent with wide online permissions (including property.view_private & clients.manage_all)
    # to prove CACHE_POLICY still strictly withholds clients and private fields from the agent offline snapshot.
    agent, agent_code = agent_client(
        username="sara_agent",
        password="Password123!",
        permissions=["property.view_private", "clients.manage_all", "agents.view"],
    )
    owner.patch(f"/api/accounts/{agent_code}", {"contact_info": "01000009999"})

    # Create one public custom field and one private custom field
    pub_cf = owner.post("/api/fields", {"label": "Finishing Grade", "data_type": "text", "private": False})
    assert pub_cf.status_code == 201, pub_cf.json
    pub_key = pub_cf.json["field"]["key"]

    priv_cf = owner.post("/api/fields", {"label": "Seller National ID", "data_type": "text", "private": True})
    assert priv_cf.status_code == 201, priv_cf.json
    priv_key = priv_cf.json["field"]["key"]

    # Create a published HQ property with private fields, custom fields, and a thumbnail image
    p_res = owner.post("/api/properties", {
        "title": "New Cairo Garden Duplex",
        "city": "Cairo",
        "address": "Fifth Settlement",
        "property_type": "duplex",
        "transaction": "sale",
        "price": 6500000,
        "area": 210,
        "bedrooms": 3,
        "availability": "available",
        "ad": "Spacious garden duplex in Fifth Settlement.",
        "contact_info": "SECRET-OWNER-PHONE-01099887766",
        "commission_details": "SECRET-COMMISSION-2.5%",
        "internal_notes": "SECRET-INTERNAL-NOTE",
        "ai_instructions": "SECRET-AI-PROMPT",
        "facebook_urls": ["https://www.facebook.com/example/posts/123456"],
        "custom": {pub_key: "Super Lux", priv_key: "SECRET-NID-29901010101010"},
    })
    assert p_res.status_code == 201, p_res.json
    prop_code = p_res.json["property"]["code"]

    # Upload an image thumbnail for the property
    up = owner.http.post(
        f"/api/properties/{prop_code}/media",
        data={"file": (io.BytesIO(_jpeg_bytes()), "duplex.jpg", "image/jpeg")},
        content_type="multipart/form-data",
        headers={"X-CSRF-Token": owner.csrf},
    )
    assert up.status_code == 201

    # Grant the agent visibility to this property
    acc_put = owner.put(f"/api/properties/{prop_code}/access", {"accounts": [agent_code]})
    assert acc_put.status_code == 200

    # Create a client owned by this agent + WhatsApp conversation + 3 messages (clean, phone, image)
    with app.app_context():
        agent_user = UserAccount.query.filter_by(account_code=agent_code).one()
        line = WhatsAppPhoneNumber(phone_number_id="evo:sara_line", display_number="201055550001", agent_id=agent_user.id, active=True)
        db.session.add(line)
        client_row = ClientContact(phone="201044445555", name="VIP Secret Client", primary_agent_id=agent_user.id, notes="Private client note")
        db.session.add(client_row)
        db.session.flush()
        conv = Conversation(contact_id=client_row.id, number_id=line.id, assigned_account_id=agent_user.id, last_inbound_at=utcnow())
        db.session.add(conv)
        db.session.flush()

        m_clean = Message(conversation_id=conv.id, direction="in", msg_type="text", body="Is the garden duplex still available?", sender_phone=client_row.phone, recipient_phone=line.display_number, status="received")
        m_phone = Message(conversation_id=conv.id, direction="in", msg_type="text", body="Call my driver on ٠١٠٩٨٧٦٥٤٣٢ please", sender_phone=client_row.phone, recipient_phone=line.display_number, status="received")
        m_img = Message(conversation_id=conv.id, direction="in", msg_type="image", body="Photo caption", sender_phone=client_row.phone, recipient_phone=line.display_number, status="received")
        db.session.add_all([m_clean, m_phone, m_img])
        db.session.commit()
        clean_id, phone_id, img_id = m_clean.id, m_phone.id, m_img.id

    # Fetch GET /api/offline/snapshot as the agent
    resp = agent.get("/api/offline/snapshot")
    assert resp.status_code == 200
    assert "no-store" in resp.headers.get("Cache-Control", "")
    snap = resp.json
    raw_dump = json.dumps(snap, ensure_ascii=False)

    # Envelope metadata & 48h lease
    gen_dt = datetime.fromisoformat(snap["generated_at"])
    exp_dt = datetime.fromisoformat(snap["expires_at"])
    assert 47.9 <= (exp_dt - gen_dt).total_seconds() / 3600.0 <= 48.1
    assert snap["user"]["role"] == "agent"
    assert snap["permissions"]["version"] == 1
    assert snap["permissions"]["can"]["properties.view"] is True
    assert snap["field_policy"]["property.contact_info"] == "properties.private_fields"
    assert snap["field_policy"][f"property.custom.{priv_key}"] == "properties.private_fields"

    # ZERO client data in agent snapshot
    assert "clients" not in snap
    assert "conversations" not in snap
    assert "VIP Secret Client" not in raw_dump
    assert "201044445555" not in raw_dump
    assert "Private client note" not in raw_dump

    # Property has only allowlisted non-private fields + public custom field + thumb
    assert len(snap["properties"]) == 1
    sp = snap["properties"][0]
    assert sp["code"] == prop_code
    assert sp["title"] == "New Cairo Garden Duplex"
    assert sp["price"] == 6500000.0
    assert sp["thumb"].startswith("/api/properties/media/")
    assert sp["custom"] == {pub_key: "Super Lux"}
    assert "assigned_state" not in sp
    for secret_str in (
        "SECRET-OWNER-PHONE-01099887766",
        "SECRET-COMMISSION-2.5%",
        "SECRET-INTERNAL-NOTE",
        "SECRET-AI-PROMPT",
        "SECRET-NID-29901010101010",
        "facebook.com/example/posts/123456",
    ):
        assert secret_str not in raw_dump

    # Messages: clean kept (without phone headers), phone-containing & media tombstoned in order
    by_id = {m["id"]: m for m in snap["messages"]}
    assert [m["id"] for m in snap["messages"]] == [clean_id, phone_id, img_id]
    assert by_id[clean_id]["locked"] is False
    assert by_id[clean_id]["body"] == "Is the garden duplex still available?"
    assert "sender_phone" not in by_id[clean_id]
    assert "recipient_phone" not in by_id[clean_id]

    assert by_id[phone_id]["locked"] is True
    assert "body" not in by_id[phone_id]
    assert "٠١٠٩٨٧٦٥٤٣٢" not in raw_dump

    assert by_id[img_id]["locked"] is True
    assert "body" not in by_id[img_id]

    # Agents list has only id, account_code, name (no phone/contact_info)
    assert all(set(a.keys()) == {"id", "account_code", "name"} for a in snap["agents"])
    assert "01000009999" not in raw_dump

    # Permission mutation bumps perm_version immediately
    upd = owner.patch(f"/api/accounts/{agent_code}", {"permissions": ["agents.view"]})
    assert upd.status_code == 200
    snap2 = agent.get("/api/offline/snapshot").json
    assert snap2["permissions"]["version"] == 2

    # Owner snapshot supports gzip, includes clients, private fields, and full messages (plus after_id)
    gz_resp = owner.http.get("/api/offline/snapshot", headers={"Accept-Encoding": "gzip"})
    assert gz_resp.status_code == 200
    assert gz_resp.headers.get("Content-Encoding") == "gzip"
    owner_snap = json.loads(gzip.decompress(gz_resp.data).decode("utf-8"))
    assert owner_snap["user"]["role"] == "owner"
    assert len(owner_snap["clients"]) == 1
    assert owner_snap["clients"][0]["phone"] == "201044445555"
    assert owner_snap["properties"][0]["contact_info"] == "SECRET-OWNER-PHONE-01099887766"
    assert owner_snap["properties"][0]["custom"][priv_key] == "SECRET-NID-29901010101010"
    assert len(owner_snap["messages"]) == 3
    assert all(m["locked"] is False for m in owner_snap["messages"])

    # Owner incremental ?after_id= returns only newer messages
    inc_snap = owner.get(f"/api/offline/snapshot?after_id={clean_id}").json
    assert [m["id"] for m in inc_snap["messages"]] == [phone_id, img_id]
