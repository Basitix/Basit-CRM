from pathlib import Path

from app.extensions import db
from app.models import Inventory, InventoryEntry, UserAccount


def test_inventories_disallow_standalone_creation_and_editing_for_all_while_keeping_hq_add(
    owner, agent_client, make_property
):
    link_agent, link_code = agent_client("linker", permissions=["property.view_published", "inventory.manage_entries"])
    hq_agent, _ = agent_client("hqcreator", permissions=["property.view_published", "property.add_hq", "inventory.manage_entries"])
    plain_agent, plain_code = agent_client("plain", permissions=["property.view_published"])

    hq_code = make_property("HQ Villa", price=5000000, city="Cairo", publish_to=[link_code, plain_code])
    inv_code = owner.post("/api/inventories", {"name": "Shared Inv"}).json["inventory"]["code"]

    # Standalone property creation inside Inventories is forbidden for EVERYONE (including owner & permitted agents)
    for client in (owner, link_agent, hq_agent):
        res = client.post(f"/api/inventories/{inv_code}/entries", {"title": "Standalone Unit"})
        assert res.status_code == 403, res.get_data(as_text=True)
    assert plain_agent.post(f"/api/inventories/{inv_code}/entries", {"title": "Standalone Unit"}).status_code == 404

    # AI parsing scoped to a non-HQ inventory is also rejected for everyone
    for client in (owner, link_agent):
        ai_res = client.post("/api/properties/ai-parse", {"scope": inv_code, "text": "3BR apartment in Nasr City"})
        assert ai_res.status_code == 403

    # Permission to add from HQ Inventory ("inventory.manage_entries") is kept and respected
    assert plain_agent.post(f"/api/inventories/{inv_code}/entries", {"central_code": hq_code}).status_code == 404

    added = link_agent.post(f"/api/inventories/{inv_code}/entries", {"central_code": hq_code})
    assert added.status_code == 201
    entry_code = added.json["entry"]["code"]
    assert added.json["entry"]["central_code"] == hq_code

    # Owner can also link from HQ Inventory
    hq_code_2 = make_property("HQ Studio", price=1500000, city="Giza", publish_to=[link_code])
    added_by_owner = owner.post(f"/api/inventories/{inv_code}/entries", {"central_code": hq_code_2})
    assert added_by_owner.status_code == 201

    # Editing entries inside Inventories is forbidden for EVERYONE (including owner and permitted agents)
    edit_agent, edit_code = agent_client(
        "editor",
        permissions=["property.view_published", "property.edit_permitted", "inventory.manage_entries"],
    )
    owner.patch(f"/api/accounts/{edit_code}", {"permissions": ["inventory.manage_entries"]})
    for client in (owner, link_agent, edit_agent):
        for payload in (
            {"overrides": {"price": 4200000}},
            {"private_fields": {"Client": "VIP"}},
            {"notes": "Cannot save notes"},
            {"custom": {}},
        ):
            r = client.patch(f"/api/entries/{entry_code}", payload)
            assert r.status_code == 403, (client, payload, r.status_code)
    for payload in ({"overrides": {"price": 4200000}}, {"notes": "Cannot save notes"}):
        assert plain_agent.patch(f"/api/entries/{entry_code}", payload).status_code == 404

    # Agents without inventory permission cannot remove entries; agents with inventory.manage_entries can delete from inventory without deleting from HQ
    assert plain_agent.delete(f"/api/entries/{entry_code}").status_code == 404
    assert link_agent.delete(f"/api/entries/{entry_code}").status_code == 200
    assert owner.get(f"/api/properties/{hq_code}").json["property"]["code"] == hq_code

    # Owner can also link & remove entries while keeping HQ intact
    hq_code_2_entry = added_by_owner.json["entry"]["code"]
    assert owner.delete(f"/api/entries/{hq_code_2_entry}").status_code == 200
    assert owner.get(f"/api/properties/{hq_code_2}").status_code == 200


def test_hq_inventory_permissions_and_dual_delete_rules(owner, agent_client, make_property):
    # Agent with property.add_hq can add properties in HQ Inventory, but CANNOT delete HQ properties (not even own ones)
    creator, _ = agent_client("creator", permissions=["property.add_hq", "inventory.manage_entries"])
    created = creator.post("/api/properties", {"title": "HQ Direct Listing", "city": "Cairo", "price": 2000000})
    assert created.status_code == 201
    own_hq_code = created.json["property"]["code"]
    assert creator.delete(f"/api/properties/{own_hq_code}").status_code == 403
    assert creator.delete(f"/api/properties/{own_hq_code}?from_inventory=1").status_code == 403

    # Agent with property.delete_hq WITHOUT inventory.manage_entries can delete from HQ directly, but NOT from inventories or via from_inventory=1
    inv_code = owner.post("/api/inventories", {"name": "Delete Rules Inv"}).json["inventory"]["code"]
    hq_del_only, hq_del_code = agent_client("hqdel", permissions=["property.view_published", "property.delete_hq"])
    prop_a = make_property("HQ Only Deletable", price=1200000, city="Cairo", publish_to=[hq_del_code])
    entry_a = owner.post(f"/api/inventories/{inv_code}/entries", {"central_code": prop_a}).json["entry"]["code"]
    assert hq_del_only.delete(f"/api/entries/{entry_a}").status_code == 404
    assert hq_del_only.delete(f"/api/properties/{prop_a}?from_inventory=1").status_code == 403
    assert hq_del_only.delete(f"/api/properties/{prop_a}").status_code == 200
    assert owner.get(f"/api/properties/{prop_a}").status_code == 404

    # Agent with BOTH property.delete_hq AND inventory.manage_entries can delete from both inventory and HQ inventory
    dual_agent, dual_code = agent_client(
        "dualdel",
        permissions=["property.view_published", "property.delete_hq", "inventory.manage_entries"],
    )
    prop_b = make_property("Both Deletable", price=2500000, city="Cairo", publish_to=[dual_code])
    assert dual_agent.post(f"/api/inventories/{inv_code}/entries", {"central_code": prop_b}).status_code == 201
    assert dual_agent.delete(f"/api/properties/{prop_b}?from_inventory=1").status_code == 200
    assert owner.get(f"/api/properties/{prop_b}").status_code == 404
    assert owner.get(f"/api/inventories/{inv_code}/entries").json["items"] == []

    # Agent with property.edit_permitted can still edit owner-permitted central HQ fields
    editor, editor_code = agent_client("hqeditor", permissions=["property.view_published", "property.edit_permitted"])
    central = make_property("Editable HQ Flat", publish_to=[editor_code], editable={editor_code: ["availability"]})
    assert editor.patch(f"/api/properties/{central}", {"availability": "reserved"}).status_code == 200
    assert owner.get(f"/api/properties/{central}").json["property"]["availability"] == "reserved"

    opt_keys = {p["key"] for p in owner.get("/api/accounts/permissions").json["permissions"]}
    assert "inventory.manage_entries" in opt_keys
    assert "property.delete_hq" in opt_keys


def test_two_agents_have_separate_inventory_boundaries(app, owner, agent_client):
    agent_a, code_a = agent_client("inventory_a", permissions=["inventory.manage_entries"])
    agent_b, code_b = agent_client("inventory_b", permissions=["inventory.manage_entries"])

    owner_inventory = owner.post("/api/inventories", {"name": "Owner Shared Inventory"}).json["inventory"]["code"]

    with app.app_context():
        ua = UserAccount.query.filter_by(account_code=code_a).one()
        ub = UserAccount.query.filter_by(account_code=code_b).one()
        own_inventory = Inventory(code="AAC", name="Agent A Inventory", account_id=ua.id, status="active")
        db.session.add(own_inventory)
        db.session.flush()
        own_entry = InventoryEntry(
            code="A001-AAC-000001",
            inventory_id=own_inventory.id,
            account_id=ua.id,
            title="Private Agent A Entry",
            private_fields={"Secret": "agent-a-only"},
            notes="private notes",
            status="active",
        )
        db.session.add(own_entry)
        db.session.commit()

    agent_a_list = agent_a.get("/api/inventories").json["inventories"]
    agent_b_list = agent_b.get("/api/inventories").json["inventories"]
    assert any(row["code"] == "AAC" for row in agent_a_list)
    assert any(row["code"] == owner_inventory for row in agent_a_list)
    assert all(row["code"] != "AAC" for row in agent_b_list)

    assert agent_a.get("/api/inventories/AAC/entries").status_code == 200
    assert agent_b.get("/api/inventories/AAC/entries").status_code == 404
    assert agent_b.delete("/api/entries/A001-AAC-000001").status_code == 404

    owner_list = owner.get("/api/inventories").json["inventories"]
    assert any(row["code"] == "AAC" for row in owner_list)
    assert any(row["code"] == owner_inventory for row in owner_list)


def test_inventory_isolation_extends_to_property_sync_offline_snapshot_corechat_and_private_entries(
    app, owner, agent_client, make_property
):
    import io
    from app import offline_policy
    from app.corechat.catalog import get_active_inventories
    from app.corechat.executor import QueryExecutor
    from app.corechat.schema import FilterOperator, TypedFilter
    from app.models import CentralProperty

    agent_a, code_a = agent_client("iso_a", permissions=["property.view_published", "inventory.manage_entries"])
    agent_b, code_b = agent_client("iso_b", permissions=["property.view_published", "inventory.manage_entries"])

    shared_prop = make_property("Shared HQ Penthouse", price=6000000, city="Cairo", publish_to=[code_a, code_b])
    unshared_prop = make_property("Owner Secret Villa", price=9000000, city="Giza")
    owner_inv = owner.post("/api/inventories", {"name": "Owner Shared Bucket"}).json["inventory"]["code"]

    with app.app_context():
        ua = UserAccount.query.filter_by(account_code=code_a).one()
        ub = UserAccount.query.filter_by(account_code=code_b).one()
        cp = CentralProperty.query.filter_by(code=shared_prop).one()
        owner_acc = UserAccount.query.filter_by(role="owner").one()
        owner_inv_row = Inventory.query.filter_by(code=owner_inv).one()

        priv_inv_a = Inventory(code="AAC", name="AgentASecretInv", account_id=ua.id, status="active")
        db.session.add(priv_inv_a)
        db.session.flush()
        db.session.add(
            InventoryEntry(
                code=f"{code_a}-AAC-000001",
                inventory_id=priv_inv_a.id,
                account_id=ua.id,
                central_property_id=cp.id,
                status="active",
            )
        )
        # Legacy owner private entry in shared owner inventory
        db.session.add(
            InventoryEntry(
                code="A001-AAB-999999",
                inventory_id=owner_inv_row.id,
                account_id=owner_acc.id,
                title="Legacy Entry",
                private_fields={"City": "Alexandria", "Price": "1234567", "SecretPhone": "01099999999"},
                notes="Owner private note",
                status="active",
            )
        )
        db.session.commit()

    # 1. Property list & detail must hide Agent A's private inventory link from Agent B
    prop_b_detail = agent_b.get(f"/api/properties/{shared_prop}").json["property"]
    assert all(i["code"] != "AAC" for i in prop_b_detail["inventories"])
    prop_b_list = agent_b.get("/api/properties").json["items"][0]
    assert all(i["code"] != "AAC" for i in prop_b_list["inventories"])
    prop_a_detail = agent_a.get(f"/api/properties/{shared_prop}").json["property"]
    assert any(i["code"] == "AAC" for i in prop_a_detail["inventories"])

    # 2. Agent B cannot link into Agent A's private inventory AND syncing Agent B's inventories never wipes Agent A's link
    assert agent_b.put(f"/api/properties/{shared_prop}/inventories", {"inventory_codes": ["AAC"]}).status_code == 400
    sync_b = agent_b.put(f"/api/properties/{shared_prop}/inventories", {"inventory_codes": [owner_inv]})
    assert sync_b.status_code == 200
    assert [i["code"] for i in sync_b.json["inventories"]] == [owner_inv]
    # Now Agent B removes it from owner_inv -> Agent A's AAC link MUST remain active!
    assert agent_b.put(f"/api/properties/{shared_prop}/inventories", {"inventory_codes": []}).status_code == 200
    assert any(i["code"] == "AAC" for i in agent_a.get(f"/api/properties/{shared_prop}").json["property"]["inventories"])

    # 3. Shared owner inventory entry must redact owner private_fields & notes from agents without property.view_private
    entries_b = agent_b.get(f"/api/inventories/{owner_inv}/entries").json["items"]
    legacy_seen_by_b = next(x for x in entries_b if x["code"] == "A001-AAB-999999")
    assert legacy_seen_by_b["private_fields"] == {}
    assert legacy_seen_by_b["notes"] == ""
    assert agent_b.get(f"/api/inventories/{owner_inv}/entries?city=Alexandria").json["items"] == []

    # 4. Offline snapshot & CoreChat must not leak Agent A's private inventory to Agent B
    with app.app_context():
        ub = UserAccount.query.filter_by(account_code=code_b).one()
        snap_b = offline_policy.build_snapshot(ub)
        assert all(i["code"] != "AAC" for i in snap_b["lookups"]["inventories"])
        assert all(
            all(i["code"] != "AAC" for i in p.get("inventories", []))
            for p in snap_b["properties"]
        )
        assert all(i.code != "AAC" for i in get_active_inventories(ub))
        cards_b, total_b = QueryExecutor._execute_properties(
            ub,
            [
                TypedFilter(
                    id="f_inv",
                    domain="properties",
                    field="inventory",
                    operator=FilterOperator.EQUALS,
                    value="AAC",
                    label="Inventory",
                    display_value="AAC",
                )
            ],
            limit=10,
            offset=0,
        )
        assert total_b == 0 and cards_b == []

    # 5. Uploading media to an invisible property returns 404 (no 403 existence oracle)
    jpeg = b"\xff\xd8\xff\xe0" + b"\x00" * 64
    up_hidden = agent_b.http.post(
        f"/api/properties/{unshared_prop}/media",
        data={"file": (io.BytesIO(jpeg), "probe.jpg", "image/jpeg")},
        headers={"X-CSRF-Token": agent_b.csrf},
        content_type="multipart/form-data",
    )
    assert up_hidden.status_code == 404



def test_inventory_frontend_removes_standalone_add_and_entry_edit_ui():
    root = Path(__file__).resolve().parents[1]
    ws = (root / "app/static/js/workspace.js").read_text(encoding="utf-8")
    dt = (root / "app/static/js/components/DataTable.js").read_text(encoding="utf-8")
    cl = (root / "app/static/js/components/ClientList.js").read_text(encoding="utf-8")

    assert 'id="link"' in ws and "Add from HQ Inventory" in ws
    assert 'id="own"' not in ws
    assert 'id="own-ai"' not in ws
    assert "openOwn" not in ws
    assert "Add my own property" not in ws
    assert 'form id="ef"' not in ws
    assert 'form="ef"' not in ws
    assert "canDeleteMedia: false, editableKeys: []" in ws
    assert "Delete from inventory" in ws
    assert "Delete from inventory and HQ inventory" in ws
    assert "property.delete_hq" in ws
    assert "openFullProperty" in ws
    assert "filterDrawer" not in dt and "filterSheet" not in dt
    assert "filterSheet" not in cl
