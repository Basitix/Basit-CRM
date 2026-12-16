"""Phase 3 tests: entity versioning, soft delete, append-only change_log, 409 conflicts, and v1 merge-rules seam."""
from datetime import timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app import versioning
from app.extensions import db
from app.models import CentralProperty, ChangeLog, ClientContact, Inventory, UserAccount, Viewing, utcnow


def _create_prop(client, **over):
    body = {
        "title": "Maadi Apartment",
        "city": "Cairo",
        "property_type": "apartment",
        "price": 3200000,
        "area": 140,
        "bedrooms": 3,
        "availability": "available",
        **over,
    }
    r = client.post("/api/properties", body)
    assert r.status_code == 201, r.json
    return r.json["property"]


def test_property_create_sets_version_and_logs_change(app, owner):
    prop = _create_prop(owner, title="Zamalek Flat")
    assert prop["version"] == 1
    assert prop["updated_by"]

    with app.app_context():
        logs = ChangeLog.query.filter_by(entity="property", entity_id=prop["code"]).order_by(ChangeLog.id.asc()).all()
        assert len(logs) == 1
        assert logs[0].version == 1
        assert logs[0].author_role == "owner"
        assert logs[0].changes.get("_action") == "create"


def test_simultaneous_online_edits_return_409_with_current_record(app, owner, agent_client):
    # Owner creates a property (v1), publishes it to the agent, and allows editing 'description'.
    agent, agent_code = agent_client("sara", "sara-pass-1", permissions=["property.view_published", "property.edit_permitted"])
    prop = _create_prop(owner, title="New Cairo Duplex", price=4500000)
    code = prop["code"]
    assert prop["version"] == 1
    r_pub = owner.post(
        f"/api/properties/{code}/publish",
        {"accounts": [agent_code], "editable": {agent_code: ["description"]}},
    )
    assert r_pub.status_code == 200, r_pub.json

    # Both owner and agent open the record at version 1.
    owner_v = owner.get(f"/api/properties/{code}").json["property"]["version"]
    agent_v = agent.get(f"/api/properties/{code}").json["property"]["version"]
    assert owner_v == 1 and agent_v == 1

    # User A (owner) edits first with base_version=1 -> succeeds and advances to version 2.
    r1 = owner.patch(f"/api/properties/{code}", {"title": "New Cairo Duplex (Updated)", "price": 4700000, "base_version": 1})
    assert r1.status_code == 200, r1.json
    assert r1.json["property"]["version"] == 2
    assert r1.json["property"]["title"] == "New Cairo Duplex (Updated)"

    # User B (owner or agent) submits stale base_version=1 -> 409 Conflict with current record.
    r2 = owner.patch(f"/api/properties/{code}", {"title": "Stale Owner Edit", "base_version": 1})
    assert r2.status_code == 409, r2.json
    assert r2.json["error"]["code"] == "version_conflict"
    assert r2.json["error"]["message"] == "This record changed since you opened it."
    assert r2.json["current_version"] == 2
    assert r2.json["base_version"] == 1
    assert r2.json["current"]["code"] == code
    assert r2.json["current"]["version"] == 2
    assert r2.json["current"]["title"] == "New Cairo Duplex (Updated)"

    # Agent also gets 409 when sending stale base_version=1.
    r_agent_stale = agent.patch(f"/api/properties/{code}", {"description": "Agent stale", "base_version": 1})
    assert r_agent_stale.status_code == 409, r_agent_stale.json
    assert r_agent_stale.json["error"]["code"] == "version_conflict"
    assert r_agent_stale.json["current_version"] == 2
    assert r_agent_stale.json["current"]["version"] == 2

    # Agent reloads version 2 and saves successfully -> version 3.
    r_agent_ok = agent.patch(f"/api/properties/{code}", {"description": "Agent fresh", "base_version": 2})
    assert r_agent_ok.status_code == 200, r_agent_ok.json
    assert r_agent_ok.json["property"]["version"] == 3
    assert r_agent_ok.json["property"]["updated_by"] == agent_code

    with app.app_context():
        logs = ChangeLog.query.filter_by(entity="property", entity_id=code).order_by(ChangeLog.id.asc()).all()
        assert [row.version for row in logs] == [1, 2, 3]
        assert logs[-1].author_code == agent_code
        assert logs[-1].author_role == "agent"


def test_omitted_base_version_backwards_compatible_and_invalid_rejected(owner):
    prop = _create_prop(owner, title="Compat Flat")
    code = prop["code"]

    # Omitting base_version still works for legacy callers and bumps version.
    r_ok = owner.patch(f"/api/properties/{code}", {"title": "Compat Flat 2"})
    assert r_ok.status_code == 200
    assert r_ok.json["property"]["version"] == 2

    # If-Match header is supported as an alternative optimistic lock token.
    r_hdr = owner.http.patch(
        f"/api/properties/{code}",
        json={"title": "Via Header"},
        headers={"X-CSRF-Token": owner.csrf, "If-Match": '"2"'},
    )
    assert r_hdr.status_code == 200, r_hdr.json
    assert r_hdr.json["property"]["version"] == 3

    # Stale If-Match returns 409.
    r_hdr_stale = owner.http.patch(
        f"/api/properties/{code}",
        json={"title": "Stale Header"},
        headers={"X-CSRF-Token": owner.csrf, "If-Match": "2"},
    )
    assert r_hdr_stale.status_code == 409

    # Invalid base_version values return 400.
    for bad in (0, -3, "abc", True):
        r_bad = owner.patch(f"/api/properties/{code}", {"title": "Bad", "base_version": bad})
        assert r_bad.status_code == 400, (bad, r_bad.json)
        assert r_bad.json["error"]["code"] == "invalid_base_version"


def test_soft_delete_property_and_inventory_sets_deleted_at_and_logs(app, owner):
    prop = _create_prop(owner, title="To Delete")
    pcode = prop["code"]
    r_del_p = owner.delete(f"/api/properties/{pcode}")
    assert r_del_p.status_code == 200

    inv = owner.post("/api/inventories", {"name": "Temp Inv", "color": "#112233"}).json["inventory"]
    icode = inv["code"]
    assert inv["version"] == 1
    r_del_i = owner.delete(f"/api/inventories/{icode}")
    assert r_del_i.status_code == 200
    assert all(i["code"] != icode for i in owner.get("/api/inventories").json["inventories"])
    assert owner.patch(f"/api/inventories/{icode}", {"name": "After Delete"}).status_code == 404

    with app.app_context():
        p_row = CentralProperty.query.filter_by(code=pcode).one()
        assert p_row.deleted_at is not None
        assert p_row.version == 2
        p_logs = ChangeLog.query.filter_by(entity="property", entity_id=pcode).order_by(ChangeLog.id.asc()).all()
        assert p_logs[-1].changes.get("_action") == "soft_delete"

        i_row = Inventory.query.filter_by(code=icode).one()
        assert i_row.deleted_at is not None
        assert i_row.status == "archived"
        assert i_row.version == 2
        i_logs = ChangeLog.query.filter_by(entity="inventory", entity_id=icode).order_by(ChangeLog.id.asc()).all()
        assert i_logs[-1].changes.get("_action") == "soft_delete"


def test_client_notes_and_viewing_versioning_and_409(app, owner):
    with app.app_context():
        me = UserAccount.query.filter_by(role="owner").one()
        client = ClientContact(phone="201099988877", name="Amr", primary_agent_id=me.id)
        db.session.add(client)
        db.session.flush()
        viewing = Viewing(
            client_id=client.id,
            agent_id=me.id,
            created_by=me.id,
            scheduled_at=utcnow() + timedelta(days=1),
            status="scheduled",
        )
        db.session.add(viewing)
        db.session.commit()
        cid = client.id
        vid = viewing.id

    # Client notes update with base_version=1 -> version 2.
    r1 = owner.patch(f"/api/clients/{cid}/notes", {"notes": "Serious buyer", "base_version": 1})
    assert r1.status_code == 200, r1.json
    assert r1.json["version"] == 2
    assert r1.json["notes"] == "Serious buyer"

    # Stale client notes update -> 409 with current client payload.
    r2 = owner.patch(f"/api/clients/{cid}/notes", {"notes": "Overwriting stale", "base_version": 1})
    assert r2.status_code == 409, r2.json
    assert r2.json["error"]["code"] == "version_conflict"
    assert r2.json["current_version"] == 2
    assert r2.json["current"]["notes"] == "Serious buyer"
    assert r2.json["current"]["version"] == 2

    # Viewing reschedule with base_version=1 -> version 2.
    new_time = (utcnow() + timedelta(days=2)).isoformat()
    v1 = owner.patch(f"/api/viewings/{vid}", {"scheduled_at": new_time, "base_version": 1})
    assert v1.status_code == 200, v1.json
    assert v1.json["viewing"]["version"] == 2

    # Stale viewing update -> 409 with current viewing payload.
    stale_time = (utcnow() + timedelta(days=3)).isoformat()
    v2 = owner.patch(f"/api/viewings/{vid}", {"scheduled_at": stale_time, "base_version": 1})
    assert v2.status_code == 409, v2.json
    assert v2.json["error"]["code"] == "version_conflict"
    assert v2.json["current_version"] == 2
    assert v2.json["current"]["version"] == 2

    with app.app_context():
        c_logs = ChangeLog.query.filter_by(entity="client", entity_id=str(cid)).all()
        v_logs = ChangeLog.query.filter_by(entity="viewing", entity_id=str(vid)).all()
        assert len(c_logs) == 1 and c_logs[0].version == 2
        assert len(v_logs) == 1 and v_logs[0].version == 2


def test_change_log_table_is_append_only_at_db_level(app, owner):
    prop = _create_prop(owner, title="Audit Flat")
    with app.app_context():
        row = ChangeLog.query.filter_by(entity="property", entity_id=prop["code"]).first()
        assert row is not None
        row_id = row.id

        with pytest.raises(DBAPIError) as upd_exc:
            db.session.execute(text("UPDATE change_log SET entity = 'hacked' WHERE id = :id"), {"id": row_id})
        assert "append-only" in str(upd_exc.value).lower()
        db.session.rollback()

        with pytest.raises(DBAPIError) as del_exc:
            db.session.execute(text("DELETE FROM change_log WHERE id = :id"), {"id": row_id})
        assert "append-only" in str(del_exc.value).lower()
        db.session.rollback()


def test_v1_merge_rules_seam_rejects_offline_writes():
    assert versioning.OFFLINE_WRITES_ENABLED is False
    assert versioning.effective_merge_policy("property") == ["reject_offline_writes"]
    assert versioning.effective_merge_policy("property", "price") == ["reject_offline_writes"]
    assert versioning.effective_merge_policy("client") == ["reject_offline_writes"]

    env = versioning.ChangeEnvelope(
        entity="property",
        id="P-001",
        base_version=1,
        changes={"price": 5000000},
        author={"code": "OWN01", "role": "owner"},
        device_id="dev-1",
    )
    decision = versioning.resolve_change(env)
    assert decision.action == "reject"
    assert decision.resolver == "reject_offline_writes"
    assert "disabled in v1" in decision.reason.lower()
