import io

from app import properties as pr
from app.extensions import db
from app.models import Inventory, InventoryEntry, UserAccount
from tests.conftest import Client

ALL = ["inventory.manage_entries", "property.view_published"]


def inv(owner, name="Shared"):
    return owner.post("/api/inventories", {"name": name}).json["inventory"]["code"]


def test_an_inventory_has_typed_fields_just_like_hq_inventory(owner, agent_client):
    agent, _ = agent_client(permissions=ALL)
    code = inv(owner)
    r = owner.post("/api/fields", {"scope": code, "label": "Client budget", "data_type": "currency", "validation": {"min": 0}})
    assert r.status_code == 201 and r.json["field"]["scope"] == code
    owner.post("/api/fields", {"scope": code, "label": "Stage", "data_type": "select", "options": ["Lead", "Viewing", "Offer"]})
    assert owner.post("/api/fields", {"scope": code, "label": "STAGE", "data_type": "text"}).status_code == 400  # duplicate name in this inventory
    types = agent.get(f"/api/fields?scope={code}").json
    assert [f["label"] for f in types["fields"]] == ["Client budget", "Stage"] and "select" in types["types"]
    assert agent.get("/api/fields").json["fields"] == []  # HQ Inventory fields are a separate list


def test_entry_values_are_validated_by_the_inventory_fields(app, owner, agent_client, make_property):
    agent, acode = agent_client(permissions=ALL)
    code = inv(owner)
    budget = owner.post("/api/fields", {"scope": code, "label": "Client budget", "data_type": "currency", "validation": {"min": 0, "max": 9000000}}).json["field"]["key"]
    stage = owner.post("/api/fields", {"scope": code, "label": "Stage", "data_type": "select", "options": ["Lead", "Viewing"]}).json["field"]["key"]
    seen = owner.post("/api/fields", {"scope": code, "label": "Seen", "data_type": "boolean"}).json["field"]["key"]
    central = make_property("Linked Flat", publish_to=[acode])
    entry = agent.post(f"/api/inventories/{code}/entries", {"central_code": central})
    assert entry.status_code == 201
    ecode = entry.json["entry"]["code"]
    # Direct HTTP entry PATCH is forbidden by design (403), while the typed field validator enforces every rule
    assert agent.patch(f"/api/entries/{ecode}", {"custom": {stage: "Viewing"}}).status_code == 403
    with app.app_context():
        inv_row = Inventory.query.filter_by(code=code).one()
        errors = {}
        merged = pr._entry_custom(inv_row, {budget: 3000000, stage: "Lead"}, errors)
        assert not errors and merged == {budget: 3000000.0, stage: "Lead"}
        for bad in ({stage: "Closed"}, {budget: 99999999}, {seen: "yes"}, {"cf_9999": 1}):
            bad_errs = {}
            pr._entry_custom(inv_row, bad, bad_errs, current=merged)
            assert bad_errs, bad
        ok_errs = {}
        merged = pr._entry_custom(inv_row, {seen: True, stage: "Viewing"}, ok_errs, current=merged)
        assert not ok_errs and merged == {budget: 3000000.0, stage: "Viewing", seen: True}
        clr_errs = {}
        merged = pr._entry_custom(inv_row, {stage: ""}, clr_errs, current=merged)
        assert not clr_errs and merged == {budget: 3000000.0, seen: True}


def test_linked_hq_properties_can_carry_the_agents_own_typed_values(app, owner, agent_client, make_property):
    agent, acode = agent_client(permissions=ALL)
    central = make_property(publish_to=[acode])
    code = inv(owner)
    note = owner.post("/api/fields", {"scope": code, "label": "Follow up", "data_type": "date"}).json["field"]["key"]
    entry = agent.post(f"/api/inventories/{code}/entries", {"central_code": central}).json["entry"]
    with app.app_context():
        inv_row = Inventory.query.filter_by(code=code).one()
        entry_row = InventoryEntry.query.filter_by(code=entry["code"]).one()
        errs = {}
        entry_row.custom = pr._entry_custom(inv_row, {note: "2030-05-01"}, errs)
        assert not errs
        bad_errs = {}
        pr._entry_custom(inv_row, {note: "tomorrow"}, bad_errs)
        assert bad_errs
        db.session.commit()
    listed = agent.get(f"/api/inventories/{code}/entries").json["items"][0]
    assert listed["custom"] == {note: "2030-05-01"} and listed["central"]["code"] == central
    assert note not in owner.get(f"/api/properties/{central}").json["property"]["custom"]  # never leaks into the HQ record


def test_fields_are_private_to_the_inventorys_account(app, owner, agent_client, make_agent):
    a1, c1 = agent_client("sara", permissions=ALL)
    make_agent("tariq", "tariq-pass-1", ALL)
    a2 = Client(a1.http.application)
    a2.login("tariq", "tariq-pass-1")
    with app.app_context():
        u1 = UserAccount.query.filter_by(account_code=c1).one()
        sara_inv = Inventory(code="AAC", name="Sara Private", account_id=u1.id, status="active")
        db.session.add(sara_inv)
        db.session.commit()
    code = "AAC"
    key = owner.post("/api/fields", {"scope": code, "label": "Secret", "data_type": "text"}).json["field"]["key"]
    assert a1.get(f"/api/fields?scope={code}").status_code == 200
    assert a2.get(f"/api/fields?scope={code}").status_code == 404
    assert a2.post("/api/fields", {"scope": code, "label": "x", "data_type": "text"}).status_code == 404
    assert a2.patch(f"/api/fields/{key}", {"label": "hacked"}).status_code == 404
    assert a2.delete(f"/api/fields/{key}").status_code == 404
    assert owner.get(f"/api/fields?scope={code}").status_code == 200  # the owner can audit it


def test_permissions_still_apply_to_fields(owner, agent_client, dev):
    assert dev.call("PUT", "/api/dev/permissions", {"defaults": ["property.view_published"]}).status_code == 200
    code = inv(owner)
    agent, _ = agent_client(permissions=["inventory.manage_entries"])
    assert agent.post("/api/fields", {"scope": code, "label": "x", "data_type": "text"}).status_code == 403
    full, _ = agent_client("tariq", "tariq-pass-1", permissions=ALL)
    assert full.post("/api/fields", {"scope": "AAA", "label": "x", "data_type": "text"}).status_code == 403  # HQ fields are the owner's


def test_archiving_an_inventory_field_keeps_values_and_the_type_is_fixed(app, owner, agent_client, make_property):
    agent, acode = agent_client(permissions=ALL)
    code = inv(owner)
    key = owner.post("/api/fields", {"scope": code, "label": "Client", "data_type": "text"}).json["field"]["key"]
    central = make_property("Flat", publish_to=[acode])
    ecode = agent.post(f"/api/inventories/{code}/entries", {"central_code": central}).json["entry"]["code"]
    with app.app_context():
        entry_row = InventoryEntry.query.filter_by(code=ecode).one()
        entry_row.custom = {key: "Mr Adel"}
        db.session.commit()
    assert owner.patch(f"/api/fields/{key}", {"data_type": "number"}).status_code == 400
    assert owner.delete(f"/api/fields/{key}").status_code == 200
    items = agent.get(f"/api/inventories/{code}/entries").json["items"]
    assert items[0]["custom"] == {} and agent.get(f"/api/fields?scope={code}").json["fields"] == []
    assert owner.patch(f"/api/fields/{key}", {"active": True}).status_code == 200
    assert agent.get(f"/api/inventories/{code}/entries").json["items"][0]["custom"] == {key: "Mr Adel"}  # nothing was lost


def test_inventory_supports_all_structured_field_formats_and_media_uploads(app, owner, agent_client):
    agent, _ = agent_client(permissions=ALL)
    code = inv(owner)
    f_date = owner.post("/api/fields", {"scope": code, "label": "Available from", "data_type": "date"}).json["field"]["key"]
    f_text = owner.post("/api/fields", {"scope": code, "label": "Ref tag", "data_type": "text"}).json["field"]["key"]
    f_desc = owner.post("/api/fields", {"scope": code, "label": "Full description", "data_type": "description"}).json["field"]["key"]
    f_link = owner.post("/api/fields", {"scope": code, "label": "Listing URL", "data_type": "link"}).json["field"]["key"]
    f_img = owner.post("/api/fields", {"scope": code, "label": "Floorplan image", "data_type": "image"}).json["field"]["key"]
    f_vid = owner.post("/api/fields", {"scope": code, "label": "Walkthrough video", "data_type": "video"}).json["field"]["key"]
    f_addr = owner.post("/api/fields", {"scope": code, "label": "Exact address", "data_type": "address"}).json["field"]["key"]

    jpeg = b"\xff\xd8\xff\xe0" + b"\x00" * 64
    up = agent.http.post("/api/fields/media", data={"file": (io.BytesIO(jpeg), "plan.jpg", "image/jpeg")},
                         headers={"X-CSRF-Token": agent.csrf}, content_type="multipart/form-data")
    assert up.status_code == 201
    img_url = up.json["media"]["url"]
    assert agent.get(img_url).status_code == 200

    with app.app_context():
        inv_row = Inventory.query.filter_by(code=code).one()
        errs = {}
        custom = pr._entry_custom(inv_row, {
            f_date: "2026-12-15",
            f_text: "Tag-A1",
            f_desc: "Long form description text.",
            f_link: "https://example.com/listing/123",
            f_img: img_url,
            f_vid: "https://example.com/embed/video1",
            f_addr: "Cairo, Nasr City, District 1",
        }, errs)
        assert not errs
        assert custom[f_date] == "2026-12-15"
        assert custom[f_text] == "Tag-A1"
        assert custom[f_desc] == "Long form description text."
        assert custom[f_link] == "https://example.com/listing/123"
        assert custom[f_img] == img_url
        assert custom[f_vid] == "https://example.com/embed/video1"
        assert custom[f_addr] == "Cairo, Nasr City, District 1"

        for bad_payload in ({f_link: "not-a-url"}, {f_img: "javascript:alert(1)"}, {f_vid: "ftp://bad"}):
            bad_errs = {}
            pr._entry_custom(inv_row, bad_payload, bad_errs)
            assert bad_errs, bad_payload
