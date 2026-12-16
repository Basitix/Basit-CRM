"""Add-to-HQ permission, private custom fields, and the recorded change history."""
from tests.conftest import Client

HQ = ["property.add_hq"]
PRIV = ["property.view_private"]


def other_agent(app, make_agent, name, perms=()):
    code, pw = make_agent(name, f"{name}-pass-1", perms)
    c = Client(app)
    c.login(name, pw)
    return c, code


# ---------- Permission A ----------
def test_adding_to_hq_needs_the_permission_and_stays_a_draft(app, owner, agent_client, make_agent):
    agent, code = agent_client("sara")
    assert agent.post("/api/properties", {"title": "Mine"}).status_code == 403
    owner.patch(f"/api/accounts/{code}", {"permissions": HQ})
    r = agent.post("/api/properties", {"title": "Mine", "city": "Cairo"})
    assert r.status_code == 201 and r.json["property"]["status"] == "draft"
    mine = r.json["property"]["code"]
    assert agent.get("/api/properties").json["total"] == 1 and agent.get(f"/api/properties/{mine}").status_code == 200
    other, _ = other_agent(app, make_agent, "tariq")
    assert other.get(f"/api/properties/{mine}").status_code == 404  # drafts are not visible to anyone else
    assert agent.post(f"/api/properties/{mine}/publish", {"accounts": [code]}).status_code == 403
    assert agent.post("/api/properties", {"title": "X", "internal_notes": "n"}).status_code == 403
    assert agent.patch(f"/api/properties/{mine}", {"price": 5}).status_code == 200
    assert "property.created" in [e["type"] for e in owner.get("/api/activity").json["items"]]


def test_revoking_add_to_hq_stops_it_at_once(owner, agent_client):
    agent, code = agent_client("sara", permissions=HQ)
    assert agent.post("/api/properties", {"title": "One"}).status_code == 201
    owner.patch(f"/api/accounts/{code}", {"permissions": []})
    assert agent.post("/api/properties", {"title": "Two"}).status_code == 403


# ---------- Private fields ----------
def private_setup(owner, make_property, code):
    pk = owner.post("/api/fields", {"label": "Owner phone", "data_type": "text", "private": True}).json["field"]["key"]
    ok = owner.post("/api/fields", {"label": "View", "data_type": "text"}).json["field"]["key"]
    central = make_property(publish_to=[code], editable={code: ["availability", pk, ok]}, custom={pk: "0100-SECRET", ok: "Nile"})
    return central, pk, ok


def test_private_fields_never_reach_unauthorized_accounts(owner, agent_client, make_property):
    agent, code = agent_client("sara")
    central, pk, ok = private_setup(owner, make_property, code)
    got = agent.get(f"/api/properties/{central}").json["property"]
    assert got["custom"] == {ok: "Nile"} and "0100-SECRET" not in agent.get(f"/api/properties/{central}").get_data(as_text=True)
    assert "0100-SECRET" not in agent.get("/api/properties").get_data(as_text=True)
    keys = [f["key"] for f in agent.get("/api/fields?scope=AAA").json["fields"]]
    assert ok in keys and pk not in keys
    assert "Owner phone" not in agent.get("/api/fields?scope=AAA&archived=1").get_data(as_text=True)
    assert agent.patch(f"/api/properties/{central}", {pk: "changed"}).status_code == 403  # not editable without the permission
    assert owner.get(f"/api/properties/{central}").json["property"]["custom"][pk] == "0100-SECRET"
    assert agent.patch(f"/api/fields/{pk}", {"private": False}).status_code == 403


def test_authorized_accounts_see_and_edit_private_fields(owner, agent_client, make_property):
    agent, code = agent_client("sara")
    central, pk, ok = private_setup(owner, make_property, code)
    owner.patch(f"/api/accounts/{code}", {"permissions": PRIV})
    assert agent.get(f"/api/properties/{central}").json["property"]["custom"][pk] == "0100-SECRET"
    assert pk in [f["key"] for f in agent.get("/api/fields?scope=AAA").json["fields"]]
    assert agent.patch(f"/api/properties/{central}", {pk: "0100-NEW"}).status_code == 200


def test_private_values_are_hidden_in_inventory_entries_and_history(owner, agent_client, make_property):
    agent, code = agent_client("sara")
    central, pk, ok = private_setup(owner, make_property, code)
    owner.patch(f"/api/properties/{central}", {"custom": {pk: "0100-CHANGED", ok: "Garden"}})
    inv = agent.post("/api/inventories", {"name": "Mine"}).json["inventory"]["code"]
    entry = agent.post(f"/api/inventories/{inv}/entries", {"central_code": central}).json["entry"]
    assert "0100" not in str(entry["central"]["custom"])
    blob = agent.get(f"/api/properties/{central}/changes").get_data(as_text=True)
    assert "0100" not in blob and "Owner phone" not in blob and "Garden" in blob


# ---------- Change history ----------
def test_changes_record_actor_previous_and_new_values(owner, agent_client, make_property):
    agent, code = agent_client("sara")
    central = make_property(publish_to=[code], editable={code: ["availability"]}, price=2000000, bedrooms=2)
    owner.patch(f"/api/properties/{central}", {"price": 2150000, "bedrooms": 3, "city": "Cairo"})  # city is unchanged
    agent.patch(f"/api/properties/{central}", {"availability": "reserved"})
    items = owner.get(f"/api/properties/{central}/changes").json["items"]
    assert [i["actor_code"] for i in items] == [code, "A001"]
    assert items[0]["changes"] == [{"field": "availability", "label": "Availability", "from": "available", "to": "reserved"}]
    rows = {r["field"]: (r["from"], r["to"]) for r in items[1]["changes"]}
    assert rows == {"price": (2000000.0, 2150000.0), "bedrooms": (2, 3)}
    owner.patch(f"/api/properties/{central}", {"price": 2150000})  # nothing changed: nothing recorded
    assert len(owner.get(f"/api/properties/{central}/changes").json["items"]) == 2


def test_owner_only_fields_are_not_shown_to_agents_and_access_is_checked(app, owner, agent_client, make_agent, make_property):
    agent, code = agent_client("sara")
    central = make_property(publish_to=[code])
    owner.patch(f"/api/properties/{central}", {"internal_notes": "secret note", "price": 1})
    blob = agent.get(f"/api/properties/{central}/changes").get_data(as_text=True)
    assert "secret note" not in blob and "internal_notes" not in blob and '"price"' in blob
    other, _ = other_agent(app, make_agent, "tariq")
    assert other.get(f"/api/properties/{central}/changes").status_code == 404


def test_dashboard_shows_who_actually_edited(owner, agent_client, make_property):
    agent, code = agent_client("sara")
    central = make_property(publish_to=[code], editable={code: ["description"]})
    owner.patch(f"/api/properties/{central}", {"price": 9})
    agent.patch(f"/api/properties/{central}", {"description": "New text"})
    recent = agent.get("/api/dashboard").json["overview"]["recent_properties"][0]
    assert recent["updated_by"]["actor_code"] == code
