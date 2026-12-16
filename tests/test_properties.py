import io

from tests.conftest import Client

ALL = ["inventory.manage_entries", "property.view_published", "property.edit_permitted"]
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 64


def test_only_the_owner_can_publish_or_manage_central_data(agent_client, make_property):
    agent, code = agent_client(permissions=ALL)
    central = make_property(publish_to=[code])
    assert agent.post("/api/properties", {"title": "Mine"}).status_code == 403
    assert agent.post(f"/api/properties/{central}/publish", {"accounts": [code]}).status_code == 403
    assert agent.post(f"/api/properties/{central}/unpublish").status_code == 403
    assert agent.delete(f"/api/properties/{central}").status_code == 403
    assert agent.post("/api/fields", {"label": "x", "data_type": "text"}).status_code == 403
    assert agent.get(f"/api/properties/{central}/history").status_code == 403
    assert agent.get("/api/properties/access-candidates").status_code == 403


def test_owner_lists_agents_for_restrict_visibility(owner, agent_client):
    _, code = agent_client(permissions=ALL)
    r = owner.get("/api/properties/access-candidates")
    assert r.status_code == 200
    assert code in [a["code"] for a in r.json["accounts"]]


def test_location_filters_are_ranked_by_visible_property_count(owner, make_property):
    first = make_property(title="Nasr City one", city="Cairo", address="Nasr City, District 1")
    second = make_property(title="Nasr City two", city="Cairo", address="Street 2, Nasr City, District 2")
    make_property(title="Maadi", city="Cairo", address="Maadi, Zahraa")

    options = owner.get("/api/properties/filter-options").json
    assert options["city_counts"]["Cairo"] == 3
    assert options["district_counts"]["Cairo::Nasr City"] == 2
    assert options["district_counts"]["Cairo::Maadi"] == 1

    filtered = owner.get("/api/properties?city=Cairo&district=Cairo%3A%3ANasr%20City").json["items"]
    assert {item["code"] for item in filtered} == {first, second}


def test_inventory_district_filter_matches_visible_linked_property(owner, agent_client, make_property):
    agent, code = agent_client(permissions=ALL)
    central = make_property(publish_to=[code], city="Cairo", address="Nasr City, District 1")
    inventory = owner.post("/api/inventories", {"name": "Location filter"}).json["inventory"]["code"]
    entry = agent.post(f"/api/inventories/{inventory}/entries", {"central_code": central}).json["entry"]

    filtered = agent.get(f"/api/inventories/{inventory}/entries?district=Cairo%3A%3ANasr%20City").json["items"]
    assert [item["code"] for item in filtered] == [entry["code"]]


def test_saving_draft_with_unstated_furnishing_keeps_non_null_value(owner, make_property):
    code = make_property("Draft with unstated furnishing")
    response = owner.patch(f"/api/properties/{code}", {"furnishing": ""})

    assert response.status_code == 200
    assert response.json["property"]["furnishing"] == ""


def test_agents_never_receive_owner_only_fields(agent_client, owner, make_property):
    agent, code = agent_client(permissions=ALL)
    central = make_property(publish_to=[code], ai_instructions="mention the garden")
    seen = agent.get(f"/api/properties/{central}").json["property"]
    assert "internal_notes" not in seen and "ai_instructions" not in seen and "access" not in seen
    assert "internal_notes" in owner.get(f"/api/properties/{central}").json["property"]
    assert agent.patch(f"/api/properties/{central}", {"internal_notes": "x"}).status_code == 403


def test_edit_permission_is_per_property_and_per_field(owner, agent_client, make_property):
    agent, code = agent_client(permissions=ALL)
    central = make_property(publish_to=[code], editable={code: ["availability", "description"]})
    assert agent.patch(f"/api/properties/{central}", {"availability": "reserved"}).status_code == 200
    r = agent.patch(f"/api/properties/{central}", {"price": 1})
    assert r.status_code == 403 and r.json["error"]["code"] == "field_not_editable"
    assert owner.get(f"/api/properties/{central}").json["property"]["availability"] == "reserved"
    # an agent allowed to edit still cannot publish, and without the permission the grant does nothing
    assert agent.post(f"/api/properties/{central}/publish", {"accounts": [code]}).status_code == 403
    with agent.http.application.app_context():  # revoke the (default) permission directly: the owner cannot toggle it
        from app.extensions import db
        from app.models import UserAccount
        u = UserAccount.query.filter_by(account_code=code).one()
        u.permissions = [k for k in u.permissions if k != "property.edit_permitted"]
        db.session.commit()
    assert agent.patch(f"/api/properties/{central}", {"availability": "available"}).status_code == 403


def test_owner_edit_notifies_authorized_agents_only(owner, agent_client, make_agent, make_property):
    a1, c1 = agent_client("sara", permissions=ALL)
    c2, _ = make_agent("tariq", "tariq-pass-1", ALL)
    central = make_property(publish_to=[c1])
    owner.patch(f"/api/properties/{central}", {"price": 4000000})
    types = [e["type"] for e in a1.get("/api/activity").json["items"]]
    assert "property.published" in types and "property.updated" in types
    t = Client(a1.http.application)
    t.login("tariq", "tariq-pass-1")
    assert t.get("/api/activity").json["items"] == []


def test_publish_unpublish_and_access_changes_are_recorded_in_history(owner, agent_client, make_property):
    agent, code = agent_client(permissions=ALL)
    central = make_property(publish_to=[code])
    owner.put = lambda url, body: owner.call("PUT", url, body)
    assert owner.put(f"/api/properties/{central}/access", {"accounts": []}).status_code == 200
    assert agent.get(f"/api/properties/{central}").status_code == 404
    owner.post(f"/api/properties/{central}/unpublish")
    actions = [h["action"] for h in owner.get(f"/api/properties/{central}/history").json["items"]]
    assert {"property.create", "property.publish", "property.access", "property.unpublish"} <= set(actions)
    assert "property.access_removed" in [e["type"] for e in agent.get("/api/activity").json["items"]]


def test_custom_fields_validate_types_and_archive_without_losing_values(owner, make_property):
    r = owner.post("/api/fields", {"label": "Elevator", "data_type": "boolean"})
    assert r.status_code == 201
    key = r.json["field"]["key"]
    sel = owner.post("/api/fields", {"label": "View", "data_type": "select", "options": ["Nile", "Garden"], "required": True}).json["field"]["key"]
    num = owner.post("/api/fields", {"label": "Service fee", "data_type": "currency", "validation": {"min": 0, "max": 5000}}).json["field"]["key"]
    assert owner.post("/api/fields", {"label": "elevator", "data_type": "text"}).status_code == 400  # duplicate label
    central = make_property(custom={key: True, sel: "Nile", num: 1200})
    assert owner.patch(f"/api/properties/{central}", {"custom": {sel: "Ocean"}}).status_code == 400
    assert owner.patch(f"/api/properties/{central}", {"custom": {num: 99999}}).status_code == 400
    assert owner.patch(f"/api/properties/{central}", {"custom": {key: "yes"}}).status_code == 400
    assert owner.patch(f"/api/properties/{central}", {"custom": {"cf_9999": 1}}).status_code == 400
    assert owner.patch(f"/api/fields/{key}", {"data_type": "text"}).status_code == 400  # type is fixed
    assert owner.delete(f"/api/fields/{key}").status_code == 200
    shown = owner.get(f"/api/properties/{central}").json["property"]["custom"]
    assert key not in shown and shown[sel] == "Nile"  # archived field hidden...
    owner.patch(f"/api/fields/{key}", {"active": True})
    assert owner.get(f"/api/properties/{central}").json["property"]["custom"][key] is True  # ...value was kept


def test_required_custom_fields_block_publishing(owner, agent_client, make_property):
    agent, code = agent_client(permissions=ALL)
    key = owner.post("/api/fields", {"label": "Registry no", "data_type": "text", "required": True}).json["field"]["key"]
    central = make_property()
    r = owner.post(f"/api/properties/{central}/publish", {"accounts": [code]})
    assert r.status_code == 400 and "Registry no" in r.json["error"]["fields"]["custom"]
    owner.patch(f"/api/properties/{central}", {"custom": {key: "123"}})
    assert owner.post(f"/api/properties/{central}/publish", {"accounts": [code]}).status_code == 200


def test_property_validation_and_listing_filters(owner, make_property):
    r = owner.post("/api/properties", {"title": "", "price": -5, "bedrooms": 2.5, "currency": "EGPX", "availability": "gone"})
    assert r.status_code == 400 and {"title", "price", "bedrooms", "currency", "availability"} <= set(r.json["error"]["fields"])
    make_property("Cheap flat", price=1000000, city="Giza")
    make_property("Villa", price=9000000, city="Cairo")
    make_property("Unpriced", price=None, city="Cairo")
    got = owner.get("/api/properties?city=giza").json
    assert got["total"] == 1 and got["items"][0]["title"] == "Cheap flat"
    assert owner.get("/api/properties?min_price=5000000").json["total"] == 1
    assert [p["title"] for p in owner.get("/api/properties?sort=price&dir=asc").json["items"]] == ["Cheap flat", "Villa", "Unpriced"]
    assert [p["title"] for p in owner.get("/api/properties?sort=price&dir=desc").json["items"]] == ["Villa", "Cheap flat", "Unpriced"]
    assert [p["title"] for p in owner.get("/api/properties?sort=city:asc,title:asc,code:asc,price:desc,area:asc").json["items"]] == ["Unpriced", "Villa", "Cheap flat"]
    assert [p["title"] for p in owner.get("/api/properties?sort=city:asc,title:desc").json["items"]] == ["Villa", "Unpriced", "Cheap flat"]
    assert [p["title"] for p in owner.get("/api/properties?sort=").json["items"]] == ["Unpriced", "Villa", "Cheap flat"]
    assert owner.get("/api/properties?per_page=1&page=3").json["items"][0]["title"] == "Cheap flat"


def test_price_and_area_limits_match_database_columns(owner):
    over_price = owner.post("/api/properties", {"title": "Over price limit", "price": "1000000000000"})
    over_area = owner.post("/api/properties", {"title": "Over area limit", "area": "100000000"})
    assert over_price.status_code == 400 and "price" in over_price.json["error"]["fields"]
    assert over_area.status_code == 400 and "area" in over_area.json["error"]["fields"]
    accepted = owner.post("/api/properties", {
        "title": "At database limits", "price": "999999999999.99", "area": "99999999.99",
    })
    assert accepted.status_code == 201


def test_inventory_price_filters_and_owner_added_entries(app, agent_client, owner, make_property):
    from app.extensions import db
    from app.models import Inventory, InventoryEntry, UserAccount

    agent, code = agent_client(permissions=ALL + ["property.view_private"])
    inventory = owner.post("/api/inventories", {"name": "Agent's inventory"}).json["inventory"]["code"]
    shared = make_property("Shared price", price=900000, publish_to=[code])
    linked = agent.post(f"/api/inventories/{inventory}/entries", {"central_code": shared}).json["entry"]
    # Direct HTTP entry editing and standalone entry creation are forbidden (403)
    assert owner.patch(f"/api/entries/{linked['code']}", {"overrides": {"price": 700000}}).status_code == 403

    with app.app_context():
        inv_row = Inventory.query.filter_by(code=inventory).one()
        owner_acc = UserAccount.query.filter_by(role="owner").one()
        linked_row = InventoryEntry.query.filter_by(code=linked["code"]).one()
        linked_row.overrides = {"price": 700000}
        own_row = InventoryEntry(
            code="A001-AAB-900001",
            inventory_id=inv_row.id,
            account_id=owner_acc.id,
            title="Own price",
            private_fields={"Price": "500000"},
            status="active",
        )
        unpriced_row = InventoryEntry(
            code="A001-AAB-900002",
            inventory_id=inv_row.id,
            account_id=owner_acc.id,
            title="No price",
            status="active",
        )
        db.session.add_all([own_row, unpriced_row])
        db.session.commit()
        own = {"code": own_row.code}
        unpriced = {"code": unpriced_row.code}

    filtered = agent.get(f"/api/inventories/{inventory}/entries?min_price=600000").json
    assert [item["code"] for item in filtered["items"]] == [linked["code"]]
    ordered = agent.get(f"/api/inventories/{inventory}/entries?sort=price&dir=desc").json["items"]
    assert [item["code"] for item in ordered] == [linked["code"], own["code"], unpriced["code"]]
    mixed = agent.get(f"/api/inventories/{inventory}/entries?sort=city:asc,title:asc,code:asc,price:asc").json["items"]
    assert len(mixed) == 3

    owner_added = make_property("Owner linked", price=1000000, publish_to=[code])
    created = owner.post(f"/api/inventories/{inventory}/entries", {"central_code": owner_added})
    assert created.status_code == 201
    agent_entries = agent.get(f"/api/inventories/{inventory}/entries").json["items"]
    assert created.json["entry"]["code"] in {item["code"] for item in agent_entries}


def test_archived_field_cannot_be_reactivated_with_duplicate_name(owner):
    first = owner.post("/api/fields", {"label": "Window view", "data_type": "text"}).json["field"]["key"]
    assert owner.delete(f"/api/fields/{first}").status_code == 200
    owner.post("/api/fields", {"label": "Window view", "data_type": "text"})
    duplicate = owner.patch(f"/api/fields/{first}", {"active": True})
    assert duplicate.status_code == 400 and "label" in duplicate.json["error"]["fields"]
    select_key = owner.post("/api/fields", {"label": "Balcony", "data_type": "select", "options": ["Yes"]}).json["field"]["key"]
    invalid_options = owner.patch(f"/api/fields/{select_key}", {"options": [None]})
    assert invalid_options.status_code == 400


def test_agents_do_not_see_ai_or_facebook_changes_in_property_history(owner, agent_client, make_property):
    agent, code = agent_client(permissions=ALL)
    central = make_property(publish_to=[code])
    assert owner.patch(f"/api/properties/{central}", {"ai_enabled": False}).status_code == 200
    changes = agent.get(f"/api/properties/{central}/changes").json["items"]
    assert all(change["field"] not in {"ai_enabled", "facebook_urls"} for item in changes for change in item["changes"])


def test_media_upload_is_validated_and_access_controlled(app, owner, agent_client, make_property):
    agent, code = agent_client(permissions=ALL)
    central = make_property(publish_to=[code])
    other = make_property("Unshared")

    def upload(url, data, name, mime):
        return owner.http.post(url, data={"file": (io.BytesIO(data), name, mime)}, headers={"X-CSRF-Token": owner.csrf},
                               content_type="multipart/form-data")

    assert upload(f"/api/properties/{central}/media", b"MZ\x90\x00 malware", "a.jpg", "image/jpeg").status_code == 415  # wrong content
    assert upload(f"/api/properties/{central}/media", b"<?php ?>", "a.php", "application/x-php").status_code == 415
    ok = upload(f"/api/properties/{central}/media", JPEG, "front.jpg", "image/jpeg")
    assert ok.status_code == 201
    mid = ok.json["media"]["id"]
    hidden = upload(f"/api/properties/{other}/media", JPEG, "x.jpg", "image/jpeg").json["media"]["id"]
    assert agent.get(f"/api/media/{mid}").status_code == 200
    assert owner.get(f"/api/media/{mid}").headers["Cache-Control"] == "private, max-age=300"
    assert agent.get(f"/api/media/{hidden}").status_code == 404
    assert Client(app).get(f"/api/media/{mid}").status_code == 401
    assert agent.http.get("/media/anything").status_code == 404  # no guessable public path
    assert owner.get(f"/api/properties/{central}").json["property"]["media"][0]["id"] == mid
    assert owner.delete(f"/api/media/{mid}").status_code == 200


def test_agent_can_upload_photos_to_a_property_they_created(app, agent_client):
    agent, _ = agent_client(permissions=["property.add_hq"])
    created = agent.post("/api/properties", {"title": "Agent listing", "city": "Cairo", "property_type": "apartment"})
    assert created.status_code == 201
    code = created.json["property"]["code"]
    response = agent.http.post(f"/api/properties/{code}/media", data={"file": (io.BytesIO(JPEG), "front.jpg", "image/jpeg")},
                               headers={"X-CSRF-Token": agent.csrf}, content_type="multipart/form-data")
    assert response.status_code == 201
    assert agent.delete(f"/api/media/{response.json['media']['id']}").status_code == 200


def test_published_hq_property_is_visible_to_all_agents_by_default_and_can_be_restricted(owner, agent_client, make_agent):
    a1, c1 = agent_client("sara", permissions=ALL)
    c2, _ = make_agent("tariq", "tariq-pass-1", ALL)
    a2 = Client(a1.http.application)
    a2.login("tariq", "tariq-pass-1")

    created = owner.post("/api/properties", {
        "title": "Global HQ Villa", "city": "Cairo", "price": 8000000,
    })
    assert created.status_code == 201
    prop = created.json["property"]
    code = prop["code"]
    assert prop["status"] == "published"
    assert prop["visible_to_all"] is True
    assert a1.get(f"/api/properties/{code}").status_code == 200
    assert a2.get(f"/api/properties/{code}").status_code == 200

    # Restrict visibility to only Sara
    restricted = owner.call("PUT", f"/api/properties/{code}/access", {"accounts": [c1]})
    assert restricted.status_code == 200
    assert restricted.json["property"]["visible_to_all"] is False
    assert a1.get(f"/api/properties/{code}").status_code == 200
    assert a2.get(f"/api/properties/{code}").status_code == 404


def test_hq_property_changes_propagate_to_linked_agent_inventory(app, owner, agent_client, make_property):
    from app.extensions import db
    from app.models import InventoryEntry

    agent, code = agent_client(permissions=ALL)
    central = make_property("Initial HQ Title", price=2500000, city="Cairo", publish_to=[code])
    inv = owner.post("/api/inventories", {"name": "Sara Inventory"}).json["inventory"]["code"]
    linked = agent.post(f"/api/inventories/{inv}/entries", {"central_code": central}).json["entry"]

    # Direct entry PATCH is forbidden (403); legacy overrides stored on an entry are cleared when HQ updates those fields
    assert owner.patch(f"/api/entries/{linked['code']}", {
        "overrides": {"price": 2400000, "availability": "available"},
    }).status_code == 403
    with app.app_context():
        entry_row = InventoryEntry.query.filter_by(code=linked["code"]).one()
        entry_row.overrides = {"price": 2400000, "availability": "available"}
        db.session.commit()

    assert owner.patch(f"/api/properties/{central}", {
        "title": "Updated HQ Title",
        "city": "Giza",
        "price": 3200000,
        "availability": "reserved",
    }).status_code == 200

    entries = agent.get(f"/api/inventories/{inv}/entries").json["items"]
    assert len(entries) == 1
    entry = entries[0]
    assert entry["central"]["title"] == "Updated HQ Title"
    assert entry["central"]["city"] == "Giza"
    assert entry["central"]["price"] == 3200000
    assert entry["central"]["availability"] == "reserved"
    assert "price" not in entry["overrides"]
    assert "availability" not in entry["overrides"]


def test_ai_property_post_parser_requires_key_and_returns_parsed_json_missing_fields_and_summary(owner, agent_client, monkeypatch):
    from app.integrations import gemini

    agent, _ = agent_client(permissions=ALL + ["property.add_hq"])
    status0 = agent.get("/api/properties/ai-parse/status").json
    assert status0["key_saved"] is False

    # Missing API key is rejected
    no_key = agent.post("/api/properties/ai-parse", {"text": "3BR Apartment in New Cairo for 4.5M EGP"})
    assert no_key.status_code == 400 and "api_key" in no_key.json["error"]["fields"]

    calls = []

    def fake_generate_json(cfg, system, user_text):
        assert cfg["key"] == "AIzaSyTestAgentKey1234567890"
        calls.append(cfg["model"])
        if len(calls) == 1:
            raise gemini.GeminiError("model_unavailable", "Model not found")
        return {
            "property": {
                "title": "Luxury 3BR Apartment in Fifth Settlement",
                "property_type": "Apartment",
                "transaction": "sale",
                "price": 4500000,
                "currency": "EGP",
                "area": 185,
                "area_unit": "m2",
                "floor": "",
                "furnishing": "semi-furnished",
                "availability": "available",
                "city": "Cairo",
                "address": "New Cairo — Fifth Settlement",
                "contact_info": "01012345678",
                "commission_details": "",
                "source": "Facebook",
                "description": "Luxury 3BR apartment in Fifth Settlement, 185m2, 10% down payment over 7 years.",
                "custom": {},
            },
            "missing_fields": [
                {"field": "floor", "label": "Floor", "reason": "Floor number was not stated in the post."},
                {"field": "commission_details", "label": "Commission Details", "reason": "No commission details in post."},
            ],
            "unparsed_notes": [
                "10% down payment over 7 years (installment plan noted in description; no dedicated installment field)."
            ],
            "summary": "Parsed a 3-bedroom, 2-bathroom apartment (185 m2) for sale in New Cairo, Cairo at 4,500,000 EGP. Floor and commission details were not mentioned in the post.",
        }

    monkeypatch.setattr(gemini, "generate_json", fake_generate_json)

    res = agent.post("/api/properties/ai-parse", {
        "api_key": "AIzaSyTestAgentKey1234567890",
        "text": "Luxury 3BR apartment in Fifth Settlement, 185m2, 4.5M EGP, 10% down over 7 years. Call 01012345678",
        "scope": "AAA",
    })
    assert res.status_code == 200
    data = res.json
    assert data["property"]["title"] == "Luxury 3BR Apartment in Fifth Settlement"
    assert data["property"]["price"] == 4500000.0
    assert data["property"]["city"] == "Cairo"
    assert any(m["field"] == "floor" and "Floor number" in m["reason"] for m in data["missing_fields"])
    assert any("10% down payment" in n for n in data["unparsed_notes"])
    assert "4,500,000 EGP" in data["summary"]

    # Subsequent calls can reuse the saved key without re-entering it, and the parsed JSON creates a real property
    status1 = agent.get("/api/properties/ai-parse/status").json
    assert status1["key_saved"] is True
    created = agent.post("/api/properties", data["property"])
    assert created.status_code == 201
    assert created.json["property"]["title"] == "Luxury 3BR Apartment in Fifth Settlement"


def test_core_fields_are_changeable_by_owner_and_validated(owner, agent_client):
    agent, _ = agent_client(permissions=ALL)
    fields_resp = owner.get("/api/fields")
    assert fields_resp.status_code == 200
    core_defs = fields_resp.json.get("core_fields", [])
    assert len(core_defs) > 0
    assert not any(x["key"] in ("bedrooms", "bathrooms") for x in core_defs)
    prop_type_def = next(x for x in core_defs if x["key"] == "property_type")
    assert prop_type_def["label"] == "Type"

    patch_resp = owner.patch("/api/fields/core/property_type", {
        "label": "Property Category",
        "options": ["Villa", "Apartment", "Penthouse", "Chalet"],
    })
    assert patch_resp.status_code == 200
    assert patch_resp.json["field"]["label"] == "Property Category"
    assert "Penthouse" in patch_resp.json["field"]["options"]

    agent_patch = agent.patch("/api/fields/core/property_type", {"label": "Hacked"})
    assert agent_patch.status_code == 403

    created = owner.post("/api/properties", {
        "title": "Beachfront Chalet",
        "city": "Matrouh",
        "property_type": "Chalet",
    })
    assert created.status_code == 201


def test_ai_property_parse_smart_assumptions_and_extracted_details(agent_client, monkeypatch):
    from app.integrations import gemini
    agent, _ = agent_client(permissions=ALL + ["property.add_hq"])

    ad_text = """🔹 مميزات العقار والاستلام:
* واجهة متشطبة.
* مدخل متشطب.
* سلم رخام.
* 2 أسانسير.

🔹 الأسعار وأنظمة السداد:
الشقة الأولى – 195 متر – الدور السابع:
* كاش: 5,460,000 جنيه (سعر المتر 28,000 جنيه).
* تقسيط على سنة: 5,850,000 جنيه (سعر المتر 30,000 جنيه).
موقع مميز جدا في المنصوره
"""

    def fake_generate_json(cfg, system, user_text):
        return {
            "property": {
                "title": "شقة للبيع في المنصورة",
                "property_type": "شقة",
                "transaction": "sale",
                "price": 5460000,
                "currency": "EGP",
                "area": 195,
                "area_unit": "m2",
                "floor": "",
                "furnishing": "",
                "availability": "available",
                "city": "",
                "address": "",
                "contact_info": "",
                "commission_details": "",
                "source": "Facebook",
                "description": "",
                "custom": {},
            },
            "extracted_details": {
                "features": ["واجهة متشطبة", "مدخل متشطب", "سلم رخام", "2 أسانسير"],
                "payment_plans": [
                    {"type": "cash", "total_price": 5460000, "price_per_m2": 28000},
                    {"type": "installment", "total_price": 5850000, "price_per_m2": 30000, "installment": "على سنة"},
                ],
                "units": [
                    {"name": "الشقة الأولى", "area": 195, "floor": "السابع"}
                ]
            },
            "missing_fields": [],
            "unparsed_notes": [],
            "assumptions": [],
            "summary": "شقة 195 متر في المنصورة بالدور السابع",
        }

    monkeypatch.setattr(gemini, "generate_json", fake_generate_json)

    res = agent.post("/api/properties/ai-parse", {
        "api_key": "AIzaSyTestAgentKey1234567890",
        "text": ad_text,
        "scope": "AAA",
    })
    assert res.status_code == 200
    data = res.json

    assert data["property"]["city"] == "Dakahlia"
    assert "المنصورة" in data["property"]["address"]
    assert str(data["property"]["floor"]) == "7"
    assert "واجهة متشطبة" in data["extracted_details"]["features"]
    assert "2 أسانسير" in data["extracted_details"]["features"]
    assert len(data["extracted_details"]["payment_plans"]) >= 2
    assert any("Dakahlia" in a or "المنصورة" in a for a in data["assumptions"])
    assert any("7" in a or "السابع" in a for a in data["assumptions"])
    assert "bedrooms" not in data["property"] and "bathrooms" not in data["property"]
    assert not any(m["field"] in ("bedrooms", "bathrooms") for m in data["missing_fields"])
    assert "واجهة متشطبة" in data["property"]["description"]
    assert "5,460,000" in data["property"]["description"]


def test_property_type_select_options_and_synonym_filter(owner, agent_client, make_property):
    fields = owner.get("/api/fields").json
    pt_def = next(x for x in fields["core_fields"] if x["key"] == "property_type")
    assert pt_def["data_type"] == "select"
    for expected in ("apartment", "house", "basement", "studio", "office", "villa", "commercial", "warehouse"):
        assert expected in pt_def["options"]

    make_property(title="منزل مستقل", city="Cairo", property_type="house", draft=False)
    make_property(title="بدروم واسع", city="Cairo", property_type="بدروم", draft=False)
    make_property(title="ستوديو حديث", city="Cairo", property_type="studio", draft=False)
    make_property(title="مكتب إداري فاخر", city="Cairo", property_type="office", draft=False)

    res_house = owner.get("/api/properties?property_type=منزل").json["items"]
    assert [p["title"] for p in res_house] == ["منزل مستقل"]

    res_base = owner.get("/api/properties?property_type=basement").json["items"]
    assert [p["title"] for p in res_base] == ["بدروم واسع"]

    res_office = owner.get("/api/properties?property_type=office").json["items"]
    assert [p["title"] for p in res_office] == ["مكتب إداري فاخر"]
