import threading

import pytest
from sqlalchemy.exc import IntegrityError

from app import properties as pr
from app.extensions import db
from app.models import CentralProperty, CustomFieldDefinition, Inventory, InventoryEntry, PropertyIdReservation, UserAccount
from tests.conftest import Client

ALL = ["inventory.manage_entries", "property.view_published", "property.edit_permitted"]


def _make_agent_owned_inventory(app, account_code: str, inv_code: str, name: str = "Mine") -> str:
    with app.app_context():
        u = UserAccount.query.filter_by(account_code=account_code).one()
        db.session.add(Inventory(code=inv_code, name=name, account_id=u.id, status="active"))
        db.session.commit()
    return inv_code


def test_central_inventory_id_is_aaa_and_properties_use_the_canonical_format(owner, make_property):
    code = make_property()
    assert code == "A001-AAA-000001"
    assert make_property("Second") == "A001-AAA-000002"


def test_aaa_is_reserved_for_the_workspace(app, owner, agent_client):
    agent, _ = agent_client(permissions=ALL)
    assert agent.post("/api/inventories", {"name": "Forbidden"}).status_code == 403
    codes = [owner.post("/api/inventories", {"name": f"Inv {i}"}).json["inventory"]["code"] for i in range(3)]
    assert codes == ["AAB", "AAC", "AAD"] and "AAA" not in codes
    assert pr.inventory_letters(1) == "AAB" and pr.inventory_letters(26) == "ABA"
    with app.app_context():  # the database itself refuses AAA, not only the service
        owner_id = UserAccount.query.filter_by(role="owner").one().id
        db.session.add(Inventory(code="AAA", name="x", account_id=owner_id))
        with pytest.raises(IntegrityError):
            db.session.commit()
        db.session.rollback()
        db.session.add(Inventory(code="aab", name="x", account_id=owner_id))
        with pytest.raises(IntegrityError):
            db.session.commit()
        db.session.rollback()


def test_deleted_property_ids_are_never_reused_and_remain_reserved(app, owner, make_property):
    first, second = make_property("One"), make_property("Two")
    assert owner.delete(f"/api/properties/{second}").status_code == 200
    third = make_property("Three")
    assert third == "A001-AAA-000003"
    assert owner.get(f"/api/properties/{second}").status_code == 404
    with app.app_context():
        row = PropertyIdReservation.query.filter_by(code=second).one()
        assert row.status == "deleted"
        assert CentralProperty.query.filter_by(code=second).one().status == "deleted"  # tombstone kept
        assert PropertyIdReservation.query.count() == 3


def test_concurrent_property_creation_never_duplicates_ids(app, owner):
    codes, errors = [], []

    def make(i):
        try:
            with app.app_context():
                actor = UserAccount.query.filter_by(role="owner").one()
                p = pr.create_property(actor, {"title": f"P{i}"})
                codes.append(p.code)
                db.session.remove()
        except Exception as e:  # noqa: BLE001
            errors.append(e)

    ts = [threading.Thread(target=make, args=(i,)) for i in range(16)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert not errors, errors
    assert sorted(codes) == [f"A001-AAA-{n:06d}" for n in range(1, 17)]


def test_linking_keeps_the_canonical_identity(app, owner, agent_client, make_property):
    agent, acode = agent_client(permissions=ALL)
    central = make_property(publish_to=[acode])
    inv = _make_agent_owned_inventory(app, acode, "AAB", "Mine")
    r = agent.post(f"/api/inventories/{inv}/entries", {"central_code": central})
    assert r.status_code == 201
    entry = r.json["entry"]
    assert entry["central_code"] == central and entry["code"] == f"{acode}-{inv}-000001" and entry["code"] != central
    with app.app_context():
        assert CentralProperty.query.count() == 1  # no copy was made
        e = InventoryEntry.query.one()
        assert e.central_property_id == CentralProperty.query.one().id
    assert agent.post(f"/api/inventories/{inv}/entries", {"central_code": central}).status_code == 409


def test_central_and_account_specific_data_stay_separate(app, owner, agent_client, make_property):
    agent, acode = agent_client(permissions=ALL)
    central = make_property(publish_to=[acode], price=3500000)
    inv = _make_agent_owned_inventory(app, acode, "AAB", "Mine")
    entry = agent.post(f"/api/inventories/{inv}/entries", {"central_code": central}).json["entry"]
    assert agent.patch(f"/api/entries/{entry['code']}", {"overrides": {"price": 3300000}}).status_code == 403
    with app.app_context():
        entry_row = InventoryEntry.query.filter_by(code=entry["code"]).one()
        entry_row.private_fields = {"Client": "Mr Adel"}
        entry_row.overrides = {"price": 3300000.0}
        entry_row.notes = "call Sunday"
        db.session.commit()
    got_before = agent.get(f"/api/inventories/{inv}/entries").json["items"][0]
    assert got_before["overrides"] == {"price": 3300000.0}
    assert got_before["central"]["price"] == 3500000.0  # the central value is untouched
    owner.patch(f"/api/properties/{central}", {"price": 3600000})  # owner updates reach the linked entry and sync changed fields
    got = agent.get(f"/api/inventories/{inv}/entries").json["items"][0]
    assert got["central"]["price"] == 3600000.0 and got["private_fields"] == {"Client": "Mr Adel"} and "price" not in got["overrides"]
    assert "internal_notes" not in got["central"] and "ai_instructions" not in got["central"]


def test_unpublish_removes_central_details_from_old_links(app, owner, agent_client, make_property):
    agent, acode = agent_client(permissions=ALL)
    central = make_property(publish_to=[acode])
    inv = _make_agent_owned_inventory(app, acode, "AAB", "Mine")
    agent.post(f"/api/inventories/{inv}/entries", {"central_code": central})
    assert owner.post(f"/api/properties/{central}/unpublish").status_code == 200
    item = agent.get(f"/api/inventories/{inv}/entries").json["items"][0]
    assert item["access_lost"] is True and item["central"] is None
    assert agent.get(f"/api/properties/{central}").status_code == 404
    assert agent.get("/api/properties").json["total"] == 0


def test_agents_cannot_see_unpublished_or_unshared_properties(app, owner, agent_client, make_agent, make_property):
    a1, c1 = agent_client("sara", permissions=ALL)
    c2, _ = make_agent("tariq", "tariq-pass-1", ALL)
    draft = make_property("Draft")
    shared = make_property("Shared", publish_to=[c2])
    for code in (draft, shared):
        assert a1.get(f"/api/properties/{code}").status_code == 404
    assert a1.get("/api/properties").json["total"] == 0
    inv = _make_agent_owned_inventory(app, c1, "AAB", "Mine")
    assert a1.post(f"/api/inventories/{inv}/entries", {"central_code": shared}).status_code == 404


def test_inventories_are_private_to_their_account(app, owner, agent_client, make_agent):
    a1, c1 = agent_client("sara", permissions=ALL)
    make_agent("tariq", "tariq-pass-1", ALL)
    a2 = Client(a1.http.application)
    a2.login("tariq", "tariq-pass-1")
    inv = _make_agent_owned_inventory(app, c1, "AAB", "Sara's")
    assert a2.get(f"/api/inventories/{inv}/entries").status_code == 404
    assert a2.get("/api/inventories").json["inventories"] == []
    assert owner.get(f"/api/inventories/{inv}/entries").status_code == 200  # owner can audit any inventory


def test_exported_hq_property_uses_account_and_inventory_ownership_while_keeping_property_id(app, owner, agent_client, make_property):
    agent, acode = agent_client(permissions=ALL)
    p1 = make_property("First", publish_to=[acode])
    p2 = make_property("Second", publish_to=[acode])
    p3 = make_property("Third", publish_to=[acode])
    assert p1.endswith("-000001") and p2.endswith("-000002") and p3.endswith("-000003")

    inv = _make_agent_owned_inventory(app, acode, "AAB", "Agent Inv")
    # Export p3 first: property ID (000003) must remain 000003 with agent's account and inventory prefix
    e3 = agent.post(f"/api/inventories/{inv}/entries", {"central_code": p3}).json["entry"]
    assert e3["code"] == f"{acode}-{inv}-000003"

    # Even if owner exports p2 into the agent's inventory, ownership prefix is the agent's account & inventory, keeping 000002
    e2 = owner.post(f"/api/inventories/{inv}/entries", {"central_code": p2}).json["entry"]
    assert e2["code"] == f"{acode}-{inv}-000002"


def test_delete_inventory_cleans_up_wrappers_without_touching_central_hq(app, owner, agent_client, make_property):
    agent, acode = agent_client("sara", permissions=ALL)
    central = make_property("HQ Nile Villa", publish_to=[acode])
    inv = owner.post("/api/inventories", {"name": "Sara Portfolio"}).json["inventory"]["code"]
    field_res = owner.post("/api/fields", {"scope": inv, "label": "Stage", "data_type": "text"})
    assert field_res.status_code == 201
    linked = agent.post(f"/api/inventories/{inv}/entries", {"central_code": central}).json["entry"]
    with app.app_context():
        inv_row = Inventory.query.filter_by(code=inv).one()
        owner_acc = UserAccount.query.filter_by(role="owner").one()
        own_code = "A001-AAB-888888"
        db.session.add(InventoryEntry(code=own_code, inventory_id=inv_row.id, account_id=owner_acc.id, title="Own Flat", status="active"))
        db.session.add(PropertyIdReservation(code=own_code, kind="entry", status="active"))
        db.session.commit()

    assert agent.delete(f"/api/inventories/{inv}").status_code == 403
    res = owner.delete(f"/api/inventories/{inv}")
    assert res.status_code == 200 and res.json == {"ok": True}
    assert owner.get("/api/inventories").json["inventories"] == []
    assert owner.get(f"/api/inventories/{inv}/entries").status_code == 404
    assert owner.get(f"/api/fields?scope={inv}").status_code == 404
    # The central HQ property remains completely intact.
    assert owner.get(f"/api/properties/{central}").status_code == 200
    assert owner.get(f"/api/properties/{central}").json["property"]["title"] == "HQ Nile Villa"
    # Entry codes remain reserved even after deletion and scoped fields are removed.
    with app.app_context():
        assert CustomFieldDefinition.query.filter_by(scope=inv).count() == 0
        r_linked = PropertyIdReservation.query.filter_by(code=linked["code"]).first()
        r_own = PropertyIdReservation.query.filter_by(code=own_code).first()
        assert r_linked and r_linked.status == "deleted"
        assert r_own and r_own.status == "deleted"


def test_delete_inventory_permission_and_isolation(app, owner, agent_client, make_agent):
    a1, acode = agent_client("nora", permissions=ALL)
    inv = _make_agent_owned_inventory(app, acode, "AAB", "Restricted")
    assert a1.delete(f"/api/inventories/{inv}").status_code == 403

    make_agent("tariq", "tariq-pass-1", ALL)
    other = Client(a1.http.application)
    other.login("tariq", "tariq-pass-1")
    assert other.delete(f"/api/inventories/{inv}").status_code == 404

    assert owner.delete(f"/api/inventories/{inv}").status_code == 200
