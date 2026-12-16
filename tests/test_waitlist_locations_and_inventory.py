from app.extensions import db
from app.models import (
    ClientContact,
    Conversation,
    CustomerRequirement,
    IdCounter,
    Inventory,
    UserAccount,
    WhatsAppPhoneNumber,
)


def test_create_inventory_skips_stale_counter_and_blank_color(app, owner):
    with app.app_context():
        owner_acc = UserAccount.query.filter_by(role="owner").first()
        # Seed pre-existing inventories ahead of id_counters["inventory"] to mimic imported/stale counter DB
        for code in ("AAB", "AAC"):
            if not Inventory.query.filter_by(code=code).first():
                db.session.add(Inventory(code=code, name=f"Seed {code}", account_id=owner_acc.id))
        counter = db.session.get(IdCounter, "inventory")
        if counter:
            counter.last_value = 0
        else:
            db.session.add(IdCounter(scope="inventory", last_value=0))
        db.session.commit()

    # Empty color should fall back to default rather than fail validation,
    # and stale counter 1..2 (AAB..AAC) must be skipped cleanly to AAD (or next unused).
    r = owner.post("/api/inventories", {"name": "New Safe Inventory", "color": ""})
    assert r.status_code == 201, r.json
    created_code = r.json["inventory"]["code"]
    assert created_code not in ("AAA", "AAB", "AAC")
    assert r.json["inventory"]["color"].startswith("#")


def test_waitlist_requires_valid_governorate_and_district_no_custom_address(app, owner):
    with app.app_context():
        line = WhatsAppPhoneNumber(phone_number_id="555666777", display_number="+201000000099", active=True)
        db.session.add(line)
        db.session.flush()
        contact = ClientContact(phone="201099887766", name="Mona Ali")
        db.session.add(contact)
        db.session.flush()
        conv = Conversation(contact_id=contact.id, number_id=line.id)
        db.session.add(conv)
        db.session.commit()
        cid = conv.id
        contact_id = contact.id

    # 1. Free-text custom address without governorate is rejected
    r_custom = owner.put(f"/api/whatsapp/conversations/{cid}/waitlist", {
        "budget_min": 1000000,
        "address": "123 Custom Street Behind Mall",
    })
    assert r_custom.status_code == 400

    # 2. Unknown governorate is rejected
    r_bad_gov = owner.put(f"/api/whatsapp/conversations/{cid}/waitlist", {
        "governorate": "Atlantis",
        "district": "Center",
    })
    assert r_bad_gov.status_code == 400

    # 3. District without governorate is rejected
    r_orphan_dist = owner.put(f"/api/whatsapp/conversations/{cid}/waitlist", {
        "governorate": "",
        "district": "Bab Sharqi",
    })
    assert r_orphan_dist.status_code == 400

    # 4. District belonging to another governorate is rejected
    r_mismatch = owner.put(f"/api/whatsapp/conversations/{cid}/waitlist", {
        "governorate": "Alexandria",
        "district": "Shubra",
    })
    assert r_mismatch.status_code == 400

    # 5. Valid Egyptian Governorate + District succeeds
    r_ok = owner.put(f"/api/whatsapp/conversations/{cid}/waitlist", {
        "budget_min": 2000000,
        "budget_max": 3500000,
        "governorate": "Alexandria",
        "district": "Bab Sharqi",
    })
    assert r_ok.status_code == 200, r_ok.json
    wl = r_ok.json["waitlist"]
    assert wl["governorate"] == "Alexandria"
    assert wl["district"] == "Bab Sharqi"
    assert wl["address"] == "Alexandria — Bab Sharqi"

    with app.app_context():
        req = CustomerRequirement.query.filter_by(contact_id=contact_id).first()
        assert req is not None
        assert req.governorate == "Alexandria"
        assert req.city == "Alexandria"
        assert req.districts == ["Bab Sharqi"]
