"""Tests for Agent Property Assignment (Phases 1-3):
- Default presets & custom preset permissions
- until_next closing when a new batch is created for an agent
- Adding properties to a running batch (every agent, batch ends_at, idempotent, notifications)
- Scheduled expiry idempotency (notified_expired_at guard, 1 notification per batch+agent to agent & assigner)
- Reading rows past ends_at as inactive before expiry job runs
- Permission enforcement (`properties.assign`)
- Multi-agent assignment (allowed + returns warning, does not block)
- Inventory integration (HQ + branch `assigned_state` & `assigned`/`assigned_agent` filters)
- Audit log entries
"""
from datetime import timedelta

from app import assignments as asvc
from app.extensions import db
from app.models import ActivityEvent, AssignmentBatch, AuditLog, CentralProperty, PropertyAssignment, UserAccount, utcnow


def _preset_id(owner, label):
    presets = owner.get("/api/assignments/presets").json["presets"]
    hit = next((p for p in presets if p["label"] == label), None)
    assert hit is not None, f"Preset {label!r} not found in {presets}"
    return hit["id"]


def test_default_presets_seeded_and_owner_can_add_custom(owner, agent_client):
    res = owner.get("/api/assignments/presets")
    assert res.status_code == 200
    labels = [p["label"] for p in res.json["presets"]]
    for expected in ("Day", "Week", "Month", "Until next assignment"):
        assert expected in labels

    # Owner creates custom preset
    c_res = owner.post("/api/assignments/presets", {"label": "3 Days", "kind": "fixed", "duration": 3 * 86400})
    assert c_res.status_code == 201
    assert c_res.json["preset"]["duration"] == 3 * 86400

    # Agent (even with properties.assign) cannot create custom presets
    agent, _ = agent_client(permissions=["properties.assign"])
    assert agent.post("/api/assignments/presets", {"label": "Nope", "kind": "fixed", "duration": 3600}).status_code == 403


def test_until_next_closing_on_new_batch(app, owner, agent_client, make_property):
    a1, a1_code = agent_client("until_a1", permissions=["property.view_published"])
    a2, a2_code = agent_client("until_a2", permissions=["property.view_published"])
    p1 = make_property("Prop One", publish_to=[a1_code, a2_code])
    p2 = make_property("Prop Two", publish_to=[a1_code, a2_code])
    p3 = make_property("Prop Three", publish_to=[a1_code, a2_code])

    until_next_id = _preset_id(owner, "Until next assignment")
    day_id = _preset_id(owner, "Day")

    # Assign p1 to a1 & a2 with until_next
    r1 = owner.post("/api/assignments/batches", {
        "preset_id": until_next_id,
        "agent_ids": [a1_code, a2_code],
        "property_ids": [p1],
        "name": "Initial Open Batch",
    })
    assert r1.status_code == 201
    b1_id = r1.json["batch"]["id"]
    assert r1.json["batch"]["ends_at"] is None

    # Create a new batch ONLY for a1 with Day preset -> closes a1's open until_next row, leaves a2's active!
    r2 = owner.post("/api/assignments/batches", {
        "preset_id": day_id,
        "agent_ids": [a1_code],
        "property_ids": [p2],
        "name": "Next Day Batch",
    })
    assert r2.status_code == 201

    with app.app_context():
        u1 = UserAccount.query.filter_by(account_code=a1_code).one()
        u2 = UserAccount.query.filter_by(account_code=a2_code).one()
        cp1 = CentralProperty.query.filter_by(code=p1).one()
        cp2 = CentralProperty.query.filter_by(code=p2).one()

        a1_p1 = PropertyAssignment.query.filter_by(batch_id=b1_id, agent_id=u1.id, property_id=cp1.id).one()
        a2_p1 = PropertyAssignment.query.filter_by(batch_id=b1_id, agent_id=u2.id, property_id=cp1.id).one()
        assert a1_p1.status == "ended"
        assert a2_p1.status == "active"

        # Now create a batch for a2 -> closes a2's open until_next row AND ends b1 since 0 active rows remain
        state_before = asvc.get_assigned_state([cp1.id, cp2.id], agent_id=u1.id)
        assert state_before[cp1.id]["assigned_to_me"] is False
        assert state_before[cp2.id]["assigned_to_me"] is True

    r3 = owner.post("/api/assignments/batches", {
        "preset_id": day_id,
        "agent_ids": [a2_code],
        "property_ids": [p3],
    })
    assert r3.status_code == 201

    with app.app_context():
        b1 = db.session.get(AssignmentBatch, b1_id)
        assert b1.status == "ended"


def test_add_properties_to_running_batch_is_idempotent_and_notifies_all_agents(app, owner, agent_client, make_property):
    a1, a1_code = agent_client("batch_a1", permissions=["property.view_published"])
    a2, a2_code = agent_client("batch_a2", permissions=["property.view_published"])
    p1 = make_property("Batch P1", publish_to=[a1_code, a2_code])
    p2 = make_property("Batch P2", publish_to=[a1_code, a2_code])

    week_id = _preset_id(owner, "Week")
    r_create = owner.post("/api/assignments/batches", {
        "preset_id": week_id,
        "agent_ids": [a1_code, a2_code],
        "property_ids": [p1],
        "name": "Weekly Push",
        "idempotency_key": "idem-weekly-1",
    })
    assert r_create.status_code == 201
    batch_id = r_create.json["batch"]["id"]
    batch_ends_at = r_create.json["batch"]["ends_at"]

    # Idempotency replay returns same batch without creating a second one
    r_replay = owner.post("/api/assignments/batches", {
        "preset_id": week_id,
        "agent_ids": [a1_code, a2_code],
        "property_ids": [p1],
        "name": "Weekly Push",
        "idempotency_key": "idem-weekly-1",
    })
    assert r_replay.status_code == 201
    assert r_replay.json["idempotent_replay"] is True
    assert r_replay.json["batch"]["id"] == batch_id

    # Add p2 to running batch -> inserts rows for BOTH a1 and a2 with batch's ends_at and notifies them
    r_add = owner.post(f"/api/assignments/batches/{batch_id}/properties", {"property_ids": [p2]})
    assert r_add.status_code == 200
    assert r_add.json["added_count"] == 1
    assert r_add.json["batch"]["ends_at"] == batch_ends_at

    # Re-adding p2 is idempotent (0 newly added rows, no duplicate notifications)
    r_add_again = owner.post(f"/api/assignments/batches/{batch_id}/properties", {"property_ids": [p2]})
    assert r_add_again.status_code == 200
    assert r_add_again.json["added_count"] == 0

    with app.app_context():
        cp2 = CentralProperty.query.filter_by(code=p2).one()
        rows = PropertyAssignment.query.filter_by(batch_id=batch_id, property_id=cp2.id).all()
        assert len(rows) == 2
        assert all(r.ends_at is not None for r in rows)
        ev_added = ActivityEvent.query.filter_by(type="assignment_properties_added").all()
        assert len(ev_added) == 2  # 1 per agent, NOT 4

    # Remove p2 and end batch
    r_rm = owner.delete(f"/api/assignments/batches/{batch_id}/properties/{p2}")
    assert r_rm.status_code == 200
    assert r_rm.json["removed_rows"] == 2
    assert owner.delete(f"/api/assignments/batches/{batch_id}/properties/{p2}").json["removed_rows"] == 0

    r_end = owner.post(f"/api/assignments/batches/{batch_id}/end", {})
    assert r_end.status_code == 200
    assert r_end.json["batch"]["status"] == "ended"
    # Cannot add to ended batch
    assert owner.post(f"/api/assignments/batches/{batch_id}/properties", {"property_ids": [p2]}).status_code == 409


def test_expiry_idempotency_and_inactive_read_before_job(app, owner, agent_client, make_property):
    a1, a1_code = agent_client(permissions=["property.view_published"])
    p1 = make_property("Expire P1", publish_to=[a1_code])
    p2 = make_property("Expire P2", publish_to=[a1_code])

    r = owner.post("/api/assignments/batches", {
        "custom_duration": 3600,
        "agent_ids": [a1_code],
        "property_ids": [p1, p2],
        "name": "Short Sprint",
    })
    assert r.status_code == 201
    batch_id = r.json["batch"]["id"]

    with app.app_context():
        past = utcnow() - timedelta(minutes=5)
        batch = db.session.get(AssignmentBatch, batch_id)
        batch.ends_at = past
        for pa in PropertyAssignment.query.filter_by(batch_id=batch_id).all():
            pa.ends_at = past
        db.session.commit()

        cp1 = CentralProperty.query.filter_by(code=p1).one()
        u1 = UserAccount.query.filter_by(account_code=a1_code).one()

        # Before running expiry job, reading treats past ends_at rows as INACTIVE
        st = asvc.get_assigned_state([cp1.id], agent_id=u1.id)
        assert st[cp1.id]["assigned"] is False
        assert st[cp1.id]["assigned_to_me"] is False

        # Run expiry job: marks both rows expired, sends ONE notification per (batch, agent) to agent AND ONE to assigner
        first = asvc.expire_due_assignments()
        assert first["expired_rows"] == 2
        assert first["notifications_sent"] == 2  # 1 to agent + 1 to owner (assigner)

        # Second run is completely idempotent
        second = asvc.expire_due_assignments()
        assert second["expired_rows"] == 0
        assert second["notifications_sent"] == 0

        expired_evs = ActivityEvent.query.filter_by(type="assignment_expired").all()
        assert len(expired_evs) == 2
        for pa in PropertyAssignment.query.filter_by(batch_id=batch_id).all():
            assert pa.status == "expired"
            assert pa.notified_expired_at is not None


def test_permission_enforcement_and_multi_agent_warning_and_inventory_filters(app, owner, agent_client, make_property):
    no_perm_agent, no_perm_code = agent_client("noperm_a", permissions=["property.view_published"])
    assigner_agent, assigner_code = agent_client("assigner_a", permissions=["property.view_published", "properties.assign"])
    p1 = make_property("Shared Prop 1", publish_to=[no_perm_code, assigner_code])
    p2 = make_property("Shared Prop 2", publish_to=[no_perm_code, assigner_code])

    day_id = _preset_id(owner, "Day")

    # Agent WITHOUT properties.assign is blocked on EVERY assignment management endpoint
    assert no_perm_agent.get("/api/assignments/batches").status_code == 403
    assert no_perm_agent.get("/api/assignments/agents").status_code == 403
    assert no_perm_agent.post("/api/assignments/batches", {
        "preset_id": day_id, "agent_ids": [no_perm_code], "property_ids": [p1],
    }).status_code == 403

    # Agent WITH properties.assign can assign p1 to no_perm_code
    r1 = assigner_agent.post("/api/assignments/batches", {
        "preset_id": day_id, "agent_ids": [no_perm_code], "property_ids": [p1], "name": "A1 Batch",
    })
    assert r1.status_code == 201
    assert r1.json["warnings"] == []

    # Assigning the SAME property p1 to assigner_code succeeds AND returns an overlap warning (does NOT block)
    r2 = owner.post("/api/assignments/batches", {
        "preset_id": day_id, "agent_ids": [assigner_code], "property_ids": [p1], "name": "Multi-agent Batch",
    })
    assert r2.status_code == 201
    assert len(r2.json["warnings"]) == 1
    assert r2.json["warnings"][0]["property_code"] == p1
    assert any(a["code"] == no_perm_code for a in r2.json["warnings"][0]["other_agents"])

    # HQ Inventory filtering: assigned / unassigned / assigned_agent
    hq_assigned = owner.get("/api/properties?assigned=assigned").json["items"]
    assert [p["code"] for p in hq_assigned] == [p1]
    assert len(hq_assigned[0]["assigned_state"]["agents"]) == 2

    hq_unassigned = owner.get("/api/properties?assigned=unassigned").json["items"]
    assert [p["code"] for p in hq_unassigned] == [p2]

    hq_by_agent = owner.get(f"/api/properties?assigned_agent={no_perm_code}").json["items"]
    assert [p["code"] for p in hq_by_agent] == [p1]

    # Regular agent sees assigned_to_me=True for p1, False for p2, and empty agents list
    ag_items = {p["code"]: p for p in no_perm_agent.get("/api/properties").json["items"]}
    assert ag_items[p1]["assigned_state"]["assigned_to_me"] is True
    assert ag_items[p1]["assigned_state"]["agents"] == []
    assert ag_items[p2]["assigned_state"]["assigned_to_me"] is False

    # Branch inventory also exposes assigned_state and supports assigned filter
    inv_code = owner.post("/api/inventories", {"name": "Branch A"}).json["inventory"]["code"]
    assert owner.post(f"/api/inventories/{inv_code}/entries", {"central_code": p1}).status_code == 201
    assert owner.post(f"/api/inventories/{inv_code}/entries", {"central_code": p2}).status_code == 201

    branch_assigned = owner.get(f"/api/inventories/{inv_code}/entries?assigned=assigned").json["items"]
    assert [e["central"]["code"] for e in branch_assigned] == [p1]
    assert branch_assigned[0]["assigned_state"]["assigned"] is True

    # Audit log recorded the batch creations
    with app.app_context():
        actions = {a.action for a in AuditLog.query.all()}
        assert "assignment.batch_created" in actions
