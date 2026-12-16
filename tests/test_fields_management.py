"""Tests for removed core fields, hide vs permanent delete, multiselect fields, and Arabic field-edit labels."""
from pathlib import Path

from app.models import CentralProperty, CustomFieldDefinition, InventoryEntry
from tests.conftest import Client

ALL = [
    "inventory.manage_entries",
    "property.view_published",
    "property.edit_permitted",
]

METER_OPTIONS = [
    "عداد الميه",
    "عداد الغاز",
    "عداد الكهربا",
    "عداد الكهربا (كودي) او (قديم)",
]


def test_removed_core_fields_are_excluded_everywhere(owner, agent_client, monkeypatch):
    from app.integrations import gemini

    res = owner.get("/api/fields")
    assert res.status_code == 200
    core_keys = {f["key"] for f in res.json["core_fields"]}
    for removed in ("source", "commission_details", "internal_notes", "bedrooms", "bathrooms"):
        assert removed not in core_keys
        assert removed not in res.json["core"]
        assert owner.patch(f"/api/fields/core/{removed}", {"label": "x"}).status_code == 404
        assert owner.delete(f"/api/fields/core/{removed}").status_code == 404

    agent, _ = agent_client(permissions=ALL + ["property.add_hq"])
    monkeypatch.setattr(
        gemini,
        "generate_json",
        lambda cfg, sys_prompt, user_text: {
            "property": {
                "title": "Apartment in Nasr City",
                "property_type": "apartment",
                "transaction": "sale",
                "price": 2500000,
                "currency": "EGP",
                "area": 140,
                "area_unit": "m2",
                "floor": "3",
                "furnishing": "unfurnished",
                "availability": "available",
                "city": "Cairo",
                "address": "Nasr City",
                "contact_info": "01000000001",
                "commission_details": "should be ignored",
                "source": "Facebook",
                "description": "Nice unit",
                "custom": {},
            },
            "missing_fields": [],
            "unparsed_notes": [],
            "assumptions": [],
            "summary": "Apartment in Nasr City",
        },
    )
    parsed = agent.post(
        "/api/properties/ai-parse",
        {"api_key": "AIzaSyTestAgentKey1234567890", "text": "شقة 140 متر مدينة نصر", "scope": "AAA"},
    )
    assert parsed.status_code == 200
    prop_data = parsed.json["property"]
    for removed in ("source", "commission_details", "internal_notes"):
        assert removed not in prop_data
        assert not any(m["field"] == removed for m in parsed.json["missing_fields"])


def test_custom_field_hide_preserves_values_while_permanent_delete_removes_everything(
    owner, agent_client, make_property
):
    agent, _ = agent_client(permissions=ALL)
    # 1. HQ field: hide keeps value, permanent delete strips field & values
    k = owner.post("/api/fields", {"label": "Finish Note", "data_type": "text"}).json["field"]["key"]
    pcode = make_property(custom={k: "Super Lux"})

    assert agent.delete(f"/api/fields/{k}?permanent=1").status_code == 403

    # Hide (archive)
    assert owner.delete(f"/api/fields/{k}").status_code == 200
    assert k not in owner.get(f"/api/properties/{pcode}").json["property"]["custom"]
    archived_keys = [f["key"] for f in owner.get("/api/fields?archived=1&scope=AAA").json["fields"]]
    assert k in archived_keys
    owner.patch(f"/api/fields/{k}", {"active": True})
    assert owner.get(f"/api/properties/{pcode}").json["property"]["custom"][k] == "Super Lux"

    # Permanent delete via ?permanent=1
    assert owner.delete(f"/api/fields/{k}?permanent=1").status_code == 200
    archived_after = [f["key"] for f in owner.get("/api/fields?archived=1&scope=AAA").json["fields"]]
    assert k not in archived_after
    assert k not in owner.get(f"/api/properties/{pcode}").json["property"]["custom"]

    with owner.http.application.app_context():
        assert CustomFieldDefinition.query.filter_by(key=k).first() is None
        row = CentralProperty.query.filter_by(code=pcode).one()
        assert k not in (row.custom or {})

    # 2. Inventory field permanent delete via JSON body (owner manages inventories & fields)
    assert agent.post("/api/inventories", {"name": "Agent Inv"}).status_code == 403
    inv_code = owner.post("/api/inventories", {"name": "Shared Inv"}).json["inventory"]["code"]
    assert agent.post("/api/fields", {"scope": inv_code, "label": "Lead Note", "data_type": "text"}).status_code == 403
    ik = owner.post("/api/fields", {"scope": inv_code, "label": "Lead Note", "data_type": "text"}).json["field"]["key"]
    ecode = owner.post(
        f"/api/inventories/{inv_code}/entries", {"central_code": pcode}
    ).json["entry"]["code"]
    with owner.http.application.app_context():
        from app.extensions import db
        entry = InventoryEntry.query.filter_by(code=ecode).one()
        entry.custom = {ik: "VIP"}
        db.session.commit()
    assert owner.call("DELETE", f"/api/fields/{ik}", {"permanent": True}).status_code == 200
    with owner.http.application.app_context():
        assert CustomFieldDefinition.query.filter_by(key=ik).first() is None
        entry = InventoryEntry.query.filter_by(code=ecode).one()
        assert ik not in (entry.custom or {})


def test_core_field_hide_and_delete_behavior(owner, agent_client):
    agent, _ = agent_client(permissions=ALL)

    # Locked field ("title") cannot be hidden or deleted
    assert owner.patch("/api/fields/core/title", {"active": False}).status_code == 400
    assert owner.delete("/api/fields/core/title").status_code == 400

    # Agent cannot hide or delete core fields
    assert agent.patch("/api/fields/core/floor", {"active": False}).status_code == 403
    assert agent.delete("/api/fields/core/floor").status_code == 403

    # Hide/Show keeps field in core_fields list with active flag toggled
    r_hide = owner.patch("/api/fields/core/floor", {"active": False})
    assert r_hide.status_code == 200 and r_hide.json["field"]["active"] is False
    listed = {f["key"]: f for f in owner.get("/api/fields").json["core_fields"]}
    assert listed["floor"]["active"] is False
    assert "floor" not in owner.get("/api/fields").json["core"]

    r_show = owner.patch("/api/fields/core/floor", {"active": True})
    assert r_show.status_code == 200 and r_show.json["field"]["active"] is True

    # Permanent delete removes core field completely from core_fields & core
    assert owner.delete("/api/fields/core/floor").status_code == 200
    after = owner.get("/api/fields").json
    assert not any(f["key"] == "floor" for f in after["core_fields"])
    assert "floor" not in after["core"]
    assert owner.delete("/api/fields/core/floor").status_code == 404


def test_multiselect_meters_custom_field_crud_and_filter(owner, make_property):
    res = owner.post(
        "/api/fields",
        {
            "label": "العدادات",
            "data_type": "multiselect",
            "options": METER_OPTIONS,
        },
    )
    assert res.status_code == 201
    field = res.json["field"]
    key = field["key"]
    assert field["options"] == METER_OPTIONS
    assert "multiselect" in owner.get("/api/fields").json["types"]

    # Create properties with multiple meters selected (and check deduplication + clearing)
    p1 = make_property(
        title="Full Meters Flat",
        custom={key: ["عداد الميه", "عداد الغاز", "عداد الميه"]},
    )
    p2 = make_property(
        title="Coded Meter Flat",
        custom={key: ["عداد الكهربا (كودي) او (قديم)"]},
    )
    got1 = owner.get(f"/api/properties/{p1}").json["property"]
    assert got1["custom"][key] == ["عداد الميه", "عداد الغاز"]

    # Invalid option rejected
    bad = owner.patch(f"/api/properties/{p1}", {"custom": {key: ["عداد غير موجود"]}})
    assert bad.status_code == 400

    # Filter HQ properties by one option inside the multiselect array
    filtered = owner.get(f"/api/properties?{key}=عداد الغاز").json["items"]
    assert [item["code"] for item in filtered] == [p1]

    # Clear selections with empty list
    cleared = owner.patch(f"/api/properties/{p2}", {"custom": {key: []}})
    assert cleared.status_code == 200
    assert key not in cleared.json["property"]["custom"]

    # Update options on multiselect field
    updated_opts = METER_OPTIONS + ["تليفون أرضي"]
    up = owner.patch(f"/api/fields/{key}", {"options": updated_opts})
    assert up.status_code == 200 and up.json["field"]["options"] == updated_opts


def test_frontend_labels_and_removed_fields_clean():
    root = Path(__file__).resolve().parents[1]
    ar_dict = (root / "app/static/js/ar_dict.js").read_text(encoding="utf-8")
    workspace = (root / "app/static/js/workspace.js").read_text(encoding="utf-8")
    filters_js = (root / "app/static/js/filters.js").read_text(encoding="utf-8")

    assert "تعديل الحقل الأساسي" not in ar_dict
    assert '["^Edit core field: (.+?) \\\\((.+?)\\\\)$", "تم"]' in ar_dict
    assert '"Save core field": "تم"' in ar_dict

    assert "commission_details" not in workspace
    assert "commission_details" not in filters_js
    assert '{ key: "source"' not in workspace
    assert '{ key: "source"' not in filters_js
    assert 'data-del-cf=' in workspace and 'data-del-core=' in workspace
    assert 'data-toggle-core=' in workspace and 'isCoreFieldVisible' in workspace
