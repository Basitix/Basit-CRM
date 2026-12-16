"""Property Ad field, multi-value filters, inventory linking, client tabs/inbox, waitlist matching + notification, agents custom range."""
from datetime import timedelta

from app.extensions import db
from app.models import ClientContact, CustomerRequirement, Inventory, UserAccount, utcnow


def _prop(owner, **over):
    body = {"title": "Nile Flat", "city": "Cairo", "property_type": "apartment", "price": 3000000, "area": 120,
            "bedrooms": 3, "availability": "available", **over}
    r = owner.post("/api/properties", body)
    assert r.status_code == 201, r.json
    return r.json["property"]


def _inv(owner, name="Hot"):
    r = owner.post("/api/inventories", {"name": name, "color": "#2c5aa0"})
    assert r.status_code == 201, r.json
    return r.json["inventory"]["code"]


def test_property_ad_saved_and_summary_fallback(owner):
    with_ad = _prop(owner, title="With Ad", ad="Beautiful flat, call now!")
    assert with_ad["ad"] == "Beautiful flat, call now!"
    assert with_ad["formatted_ad"] == "Beautiful flat, call now!"
    no_ad = _prop(owner, title="No Ad", description="Sunny")
    assert no_ad["ad"] == ""
    assert "No Ad" in no_ad["formatted_ad"] and no_ad["code"] in no_ad["formatted_ad"]


def test_multi_value_filters(owner):
    _prop(owner, title="Cairo apt", city="Cairo", availability="available")
    _prop(owner, title="Giza villa", city="Giza", property_type="villa", availability="reserved")
    _prop(owner, title="Alex shop", city="Alexandria", property_type="commercial", availability="sold")
    r = owner.get("/api/properties?city=Cairo&city=Giza")
    assert {p["title"] for p in r.json["items"]} == {"Cairo apt", "Giza villa"}
    r = owner.get("/api/properties?availability=reserved,sold")
    assert {p["title"] for p in r.json["items"]} == {"Giza villa", "Alex shop"}
    r = owner.get("/api/properties?property_type=villa&property_type=apartment")
    assert {p["title"] for p in r.json["items"]} == {"Cairo apt", "Giza villa"}


def test_create_with_inventories_and_sync_endpoint(owner):
    a, b = _inv(owner, "A list"), _inv(owner, "B list")
    p = _prop(owner, title="Linked", inventory_codes=[a])
    assert [i["code"] for i in p["inventories"]] == [a]
    r = owner.put(f"/api/properties/{p['code']}/inventories", {"inventory_codes": [b]})
    assert r.status_code == 200
    assert [i["code"] for i in r.json["inventories"]] == [b]
    assert owner.put(f"/api/properties/{p['code']}/inventories", {"inventory_codes": ["ZZZ"]}).status_code == 400
    assert owner.put(f"/api/properties/{p['code']}/inventories", {}).status_code == 400
    # removing everything is allowed
    assert owner.put(f"/api/properties/{p['code']}/inventories", {"inventory_codes": []}).json["inventories"] == []


def test_inventory_delete_endpoint_still_works(owner):
    code = _inv(owner, "Temp")
    assert owner.delete(f"/api/inventories/{code}").status_code == 200
    assert all(i["code"] != code for i in owner.get("/api/inventories").json["inventories"])


def test_clients_tabs_owner_inbox_and_conditional_conflicts(app, owner):
    with app.app_context():
        me = UserAccount.query.filter_by(role="owner").one()
        db.session.add(ClientContact(phone="201000000010", name="Mine", primary_agent_id=me.id))
        db.session.add(ClientContact(phone="201000000011", name="Nobody"))
        db.session.commit()
        code = me.account_code
    agents = owner.get("/api/clients/agents").json
    assert agents["owner_inbox"]["code"] == code and agents["owner_inbox"]["count"] == 1
    assert agents["all_count"] == 2 and agents["unassigned_count"] == 1
    mine = owner.get(f"/api/clients?agent={code}").json
    assert [c["name"] for c in mine["items"]] == ["Mine"]
    unassigned = owner.get("/api/clients?agent=unassigned").json
    assert [c["name"] for c in unassigned["items"]] == ["Nobody"]
    assert owner.get("/api/clients?agent=all").json["total"] == 2
    # no conversations => nobody has history
    assert owner.get("/api/clients?tab=assigned&agent=all").json["total"] == 0
    assert owner.put("/api/clients/active-inbox", {"account": "unassigned"}).json["selected_inbox"] == "unassigned"


def test_waitlist_match_notifies_with_ad_and_client_waitlist_section(app, owner):
    with app.app_context():
        me = UserAccount.query.filter_by(role="owner").one()
        client = ClientContact(phone="201000000020", name="Waiting Wael", primary_agent_id=me.id)
        db.session.add(client)
        db.session.flush()
        db.session.add(CustomerRequirement(contact_id=client.id, governorate="Cairo", city="Cairo",
                                           budget_max=5000000, status="confirmed", created_by_code=me.account_code))
        db.session.commit()
        client_id = client.id

    wl_tab = owner.get("/api/clients?tab=waitlist&agent=all").json
    assert [c["id"] for c in wl_tab["items"]] == [client_id]
    assert wl_tab["items"][0]["waitlist_summary"]["fulfilled"] is False

    # a non-matching property (too expensive) does nothing
    _prop(owner, title="Too pricey", price=9000000, ad="x")
    assert not [e for e in owner.get("/api/activity").json["items"] if e["type"] == "waitlist.fulfilled"]

    p = _prop(owner, title="Match me", price=3000000, ad="Match ad text")
    events = [e for e in owner.get("/api/activity").json["items"] if e["type"] == "waitlist.fulfilled"]
    assert len(events) == 1
    meta = events[0]["meta"]
    assert meta["client_id"] == client_id and meta["property_code"] == p["code"] and meta["ad_text"] == "Match ad text"

    detail = owner.get(f"/api/clients/{client_id}").json["client"]
    assert detail["waitlist"][0]["fulfilled"] is True
    assert detail["waitlist"][0]["matching_properties"][0]["code"] == p["code"]
    assert owner.get("/api/clients?tab=waitlist&agent=all").json["items"][0]["waitlist_summary"]["fulfilled"] is True

    # re-saving the same property does not duplicate the notification
    owner.patch(f"/api/properties/{p['code']}", {"description": "edited"})
    events = [e for e in owner.get("/api/activity").json["items"] if e["type"] == "waitlist.fulfilled"]
    assert len(events) == 1


def test_client_waitlist_put_and_forward_targets(app, owner):
    with app.app_context():
        me = UserAccount.query.filter_by(role="owner").one()
        client = ClientContact(phone="201000000030", name="Fwd Fatma", primary_agent_id=me.id)
        db.session.add(client)
        db.session.commit()
        cid = client.id
    r = owner.put(f"/api/clients/{cid}/waitlist", {"governorate": "Cairo", "budget_max": 4000000})
    assert r.status_code == 200 and len(r.json["waitlist"]) == 1
    t = owner.get("/api/clients/forward-targets?q=Fatma").json["clients"]
    assert [c["id"] for c in t] == [cid] and t[0]["conversation_id"] is None


def test_agents_custom_range(owner):
    today = (utcnow() - timedelta(days=1)).date().isoformat()
    start = (utcnow() - timedelta(days=5)).date().isoformat()
    ok = owner.get(f"/api/agents/overview?range=custom&start={start}&end={today}")
    assert ok.status_code == 200, ok.json
    assert owner.get("/api/agents/overview?range=week").status_code == 200
    bad = owner.get(f"/api/agents/overview?range=custom&start={today}&end={start}")
    assert bad.status_code == 400
    future = (utcnow() + timedelta(days=30)).date().isoformat()
    assert owner.get(f"/api/agents/overview?range=custom&start={start}&end={future}").status_code == 400
