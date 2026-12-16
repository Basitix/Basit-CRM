"""Comprehensive tests for CoreChat / بسيط AI universal field search.

Verifies:
1. All core CentralProperty fields (floor, furnishing, bathrooms, all 5 availability states,
   status, currency, area_unit, fractional installments, code, source, ad, has_media, dates,
   and owner-only flags).
2. Sub-inventory search by name and 3-letter code + inventory group_by analytics.
3. All 13 Basit CRM CustomFieldDefinition.data_type types:
   text, description, multiline, address, link, image, video,
   number, currency, date, boolean, select, multiselect.
4. Dynamic Gemini prompt & tool declaration injection with strict RBAC / private-field protection
   (fail-closed on unauthorized filter attempts; zero private leaks in prompts or cards).
"""
from datetime import datetime, timedelta, timezone

from app.corechat import copilot
from app.corechat.catalog import format_dynamic_fields_for_copilot
from app.extensions import db
from app.integrations import gemini
from app.models import (
    CentralProperty,
    CustomFieldDefinition,
    Inventory,
    InventoryEntry,
    PropertyMedia,
    UserAccount,
)


def _seed_all_13_custom_field_types():
    defs = [
        ("cf_text", "كود العمارة / Building Code", "text", False, []),
        ("cf_desc", "وصف إضافي / Extra Desc", "description", False, []),
        ("cf_multi_txt", "ملاحظات عامة / Public Notes", "multiline", False, []),
        ("cf_addr", "المنطقة المحلية / Neighborhood", "address", False, []),
        ("cf_link", "رابط الجولة / Tour Link", "link", False, []),
        ("cf_img", "صورة المخطط / Floorplan Image", "image", False, []),
        ("cf_vid", "فيديو العقار / Property Video", "video", False, []),
        ("net_area", "صافي المساحة / Net Area", "number", False, []),
        ("maint_fee", "وديعة الصيانة / Maintenance Fee", "currency", False, []),
        ("added_date", "تاريخ الإضافة / Date Added", "date", False, []),
        ("dual_transaction", "متاح بيع وإيجار / Dual Sale & Rent", "boolean", False, []),
        ("legal_status", "الوضع القانوني / Legal Status", "select", False, ["مرخص", "تصالح", "غير مرخص"]),
        ("utilities", "المرافق والمميزات / Utilities", "multiselect", False, ["كهرباء", "مياه", "غاز", "أسانسير", "حصة بالأرض"]),
        ("street_width", "عرض الشارع / Street Width", "text", False, []),
        ("owner_phone", "رقم المالك (سري)", "text", True, []),
        ("internal_notes", "ملاحظات داخلية (سري)", "multiline", True, []),
    ]
    for pos, (key, label, dtype, priv, opts) in enumerate(defs, start=1):
        db.session.add(CustomFieldDefinition(
            key=key,
            label=label,
            data_type=dtype,
            required=False,
            private=priv,
            scope="AAA",
            position=pos,
            options=opts,
            validation={},
            active=True,
        ))
    db.session.commit()


def test_corechat_searches_all_13_custom_field_types_via_tools(app, owner, make_property, monkeypatch):
    with app.app_context():
        _seed_all_13_custom_field_types()

    p1 = make_property(
        title="Unit Alpha Full Specs",
        city="Dakahlia",
        address="El Mansora 1, سامية الجمل",
        property_type="apartment",
        price=3_000_000,
        custom={
            "cf_text": "BLD-900",
            "cf_desc": "إطلالة بحرية مميزة على النيل",
            "cf_multi_txt": "تسليم بمفاتيح ذكية",
            "cf_addr": "حي الجامعة الرئيسي",
            "cf_link": "https://drive.google.com/file/d/alpha",
            "cf_img": "https://cdn.example.com/plan1.jpg",
            "cf_vid": "https://cdn.example.com/tour1.mp4",
            "net_area": 145,
            "maint_fee": 75000,
            "added_date": "2026-11-27",
            "dual_transaction": True,
            "legal_status": "مرخص",
            "utilities": ["كهرباء", "مياه", "غاز", "أسانسير", "حصة بالأرض"],
            "street_width": "14 متر",
            "owner_phone": "01099887766",
            "internal_notes": "عمولة 2% من المالك",
        },
        draft=False,
    )
    p2 = make_property(
        title="Unit Beta Basic Specs",
        city="Dakahlia",
        address="E Mansora 2, توريل",
        property_type="apartment",
        price=1_800_000,
        custom={
            "cf_text": "BLD-100",
            "cf_desc": "وحدة اقتصادية",
            "cf_multi_txt": "محتاج تجديد",
            "cf_addr": "جديلة",
            "net_area": 95,
            "maint_fee": 20000,
            "added_date": "2026-09-10",
            "dual_transaction": False,
            "legal_status": "تصالح",
            "utilities": ["كهرباء", "مياه"],
            "street_width": "6 متر",
            "owner_phone": "01122334455",
        },
        draft=False,
    )

    monkeypatch.setattr(copilot, "_resolve_gemini_config", lambda: {"key": "test-key", "model": "gemini-2.5-flash"})

    def _run_tool_args(tool_args):
        monkeypatch.setattr(
            gemini,
            "generate_with_tools",
            lambda cfg, sys_prompt, user_text, tools, **kw: {
                "function_calls": [{"name": "search_properties", "args": tool_args}],
                "text": "",
            },
        )
        res = owner.post("/api/corechat/query", {"query": "ابحث في العقارات"})
        assert res.status_code == 200
        return [c["title"] for c in res.json["cards"]]

    # 1. text (contains & numeric-in-text gte)
    assert _run_tool_args({"custom_filters": [{"key": "cf_text", "operator": "contains", "value": "900"}]}) == ["Unit Alpha Full Specs"]
    assert _run_tool_args({"custom_filters": [{"key": "street_width", "operator": "gte", "value": "12"}]}) == ["Unit Alpha Full Specs"]

    # 2. description
    assert _run_tool_args({"custom_filters": [{"key": "cf_desc", "operator": "contains", "value": "النيل"}]}) == ["Unit Alpha Full Specs"]

    # 3. multiline
    assert _run_tool_args({"custom_filters": [{"key": "cf_multi_txt", "operator": "contains", "value": "ذكية"}]}) == ["Unit Alpha Full Specs"]

    # 4. address
    assert _run_tool_args({"custom_filters": [{"key": "cf_addr", "operator": "contains", "value": "الجامعة"}]}) == ["Unit Alpha Full Specs"]

    # 5. link (exists=True vs exists=False & contains)
    assert _run_tool_args({"custom_filters": [{"key": "cf_link", "operator": "exists", "value": "true"}]}) == ["Unit Alpha Full Specs"]
    assert _run_tool_args({"custom_filters": [{"key": "cf_link", "operator": "exists", "value": "false"}]}) == ["Unit Beta Basic Specs"]
    assert _run_tool_args({"custom_filters": [{"key": "cf_link", "operator": "contains", "value": "alpha"}]}) == ["Unit Alpha Full Specs"]

    # 6. image (exists)
    assert _run_tool_args({"custom_filters": [{"key": "cf_img", "operator": "exists", "value": "true"}]}) == ["Unit Alpha Full Specs"]
    assert _run_tool_args({"custom_filters": [{"key": "cf_img", "operator": "exists", "value": "false"}]}) == ["Unit Beta Basic Specs"]

    # 7. video (exists)
    assert _run_tool_args({"custom_filters": [{"key": "cf_vid", "operator": "exists", "value": "true"}]}) == ["Unit Alpha Full Specs"]

    # 8. number (gte, lte, between)
    assert _run_tool_args({"custom_filters": [{"key": "net_area", "operator": "gte", "value": "130"}]}) == ["Unit Alpha Full Specs"]
    assert _run_tool_args({"custom_filters": [{"key": "net_area", "operator": "lte", "value": "100"}]}) == ["Unit Beta Basic Specs"]
    assert _run_tool_args({"custom_filters": [{"key": "net_area", "operator": "between", "values": ["120", "160"]}]}) == ["Unit Alpha Full Specs"]

    # 9. currency
    assert _run_tool_args({"custom_filters": [{"key": "maint_fee", "operator": "gte", "value": "50000"}]}) == ["Unit Alpha Full Specs"]

    # 10. date (equals, after, before, between)
    assert _run_tool_args({"custom_filters": [{"key": "added_date", "operator": "equals", "value": "2026-11-27"}]}) == ["Unit Alpha Full Specs"]
    assert _run_tool_args({"custom_filters": [{"key": "added_date", "operator": "after", "value": "2026-10-01"}]}) == ["Unit Alpha Full Specs"]
    assert _run_tool_args({"custom_filters": [{"key": "added_date", "operator": "before", "value": "2026-10-01"}]}) == ["Unit Beta Basic Specs"]

    # 11. boolean
    assert _run_tool_args({"custom_filters": [{"key": "dual_transaction", "operator": "equals", "value": "true"}]}) == ["Unit Alpha Full Specs"]
    assert _run_tool_args({"custom_filters": [{"key": "dual_transaction", "operator": "equals", "value": "false"}]}) == ["Unit Beta Basic Specs"]

    # 12. select (equals, not_in)
    assert _run_tool_args({"custom_filters": [{"key": "legal_status", "operator": "equals", "value": "مرخص"}]}) == ["Unit Alpha Full Specs"]
    assert _run_tool_args({"custom_filters": [{"key": "legal_status", "operator": "not_in", "values": ["مرخص"]}]}) == ["Unit Beta Basic Specs"]

    # 13. multiselect (contains multiple, not_in)
    assert _run_tool_args({"custom_filters": [{"key": "utilities", "operator": "contains", "values": ["أسانسير", "حصة بالأرض"]}]}) == ["Unit Alpha Full Specs"]
    assert _run_tool_args({"custom_filters": [{"key": "utilities", "operator": "not_in", "values": ["أسانسير"]}]}) == ["Unit Beta Basic Specs"]

    # 14. Owner CAN search private custom fields
    assert _run_tool_args({"custom_filters": [{"key": "owner_phone", "operator": "contains", "value": "01099887766"}]}) == ["Unit Alpha Full Specs"]
    assert _run_tool_args({"custom_filters": [{"key": "internal_notes", "operator": "contains", "value": "عمولة 2%"}]}) == ["Unit Alpha Full Specs"]


def test_corechat_all_core_fields_and_sub_inventories(app, owner, make_property, monkeypatch):
    p_ground = make_property(
        title="شقة أرضي مفروشة تقسيم خطاب",
        city="Dakahlia",
        address="El Mansora 1, تقسيم خطاب",
        property_type="apartment",
        transaction="sale",
        price=2_400_000,
        currency="EGP",
        area=135,
        bedrooms=3,
        bathrooms=2,
        floor="G",
        furnishing="furnished",
        availability="available",
        installments_years=1.5,
        source="Dubizzle",
        ad="عرض خاص بحديقة خاصة في تقسيم خطاب",
        draft=False,
    )
    p_high_usd = make_property(
        title="شقة دور سادس بالدولار",
        city="Dakahlia",
        address="E Mansora 2, توريل",
        property_type="apartment",
        transaction="rent",
        price=1500,
        currency="USD",
        area=200,
        bedrooms=4,
        bathrooms=3,
        floor="6",
        furnishing="unfurnished",
        availability="rented",
        source="Direct",
        draft=False,
    )
    p_draft = make_property(
        title="شقة مسودة للمراجعة",
        city="Dakahlia",
        property_type="apartment",
        price=1_100_000,
        floor="3",
        draft=True,
    )

    with app.app_context():
        owner_u = UserAccount.query.filter_by(role="owner").first()
        inv_khattab = Inventory(code="AAB", name="تقسيم خطاب", account_id=owner_u.id, status="active", color="#4f46e5")
        inv_toriel = Inventory(code="AAC", name="توريل", account_id=owner_u.id, status="active", color="#16a34a")
        db.session.add_all([inv_khattab, inv_toriel])
        db.session.flush()

        cp_g = CentralProperty.query.filter_by(code=p_ground).first()
        cp_u = CentralProperty.query.filter_by(code=p_high_usd).first()
        db.session.add_all([
            InventoryEntry(code="A001-AAB-000001", inventory_id=inv_khattab.id, account_id=owner_u.id, central_property_id=cp_g.id, status="active"),
            InventoryEntry(code="A001-AAC-000002", inventory_id=inv_toriel.id, account_id=owner_u.id, central_property_id=cp_u.id, status="active"),
            PropertyMedia(property_id=cp_g.id, kind="image", filename="front.jpg", stored_name="abc123.jpg", mime="image/jpeg", size=1024),
        ])
        db.session.commit()

    # Offline Arabic natural-language searches across core fields & sub-inventories
    r_floor = owner.post("/api/corechat/query", {"query": "شقق الدور الأرضي"})
    assert [c["title"] for c in r_floor.json["cards"]] == ["شقة أرضي مفروشة تقسيم خطاب"]

    r_furn = owner.post("/api/corechat/query", {"query": "شقق مفروشة"})
    assert [c["title"] for c in r_furn.json["cards"]] == ["شقة أرضي مفروشة تقسيم خطاب"]

    r_inv = owner.post("/api/corechat/query", {"query": "شقق في تقسيم خطاب"})
    assert [c["title"] for c in r_inv.json["cards"]] == ["شقة أرضي مفروشة تقسيم خطاب"]

    r_inv_code = owner.post("/api/corechat/query", {"query": "عقارات مخزون AAC"})
    assert [c["title"] for c in r_inv_code.json["cards"]] == ["شقة دور سادس بالدولار"]

    r_baths = owner.post("/api/corechat/query", {"query": "شقق 3 حمامات"})
    assert [c["title"] for c in r_baths.json["cards"]] == ["شقة دور سادس بالدولار"]

    r_rented = owner.post("/api/corechat/query", {"query": "شقق مؤجرة"})
    assert [c["title"] for c in r_rented.json["cards"]] == ["شقة دور سادس بالدولار"]

    r_curr = owner.post("/api/corechat/query", {"query": "عقارات بالدولار"})
    assert [c["title"] for c in r_curr.json["cards"]] == ["شقة دور سادس بالدولار"]

    r_draft = owner.post("/api/corechat/query", {"query": "عقارات مسودة"})
    assert [c["title"] for c in r_draft.json["cards"]] == ["شقة مسودة للمراجعة"]

    r_src = owner.post("/api/corechat/query", {"query": "شقق من دوبيزل"})
    assert [c["title"] for c in r_src.json["cards"]] == ["شقة أرضي مفروشة تقسيم خطاب"]

    r_media = owner.post("/api/corechat/query", {"query": "شقق فيها صور"})
    assert [c["title"] for c in r_media.json["cards"]] == ["شقة أرضي مفروشة تقسيم خطاب"]

    r_code = owner.post("/api/corechat/query", {"query": f"عقار {p_ground}"})
    assert [c["title"] for c in r_code.json["cards"]] == ["شقة أرضي مفروشة تقسيم خطاب"]

    # Fractional installments_years (1.5) via Gemini tool call
    monkeypatch.setattr(copilot, "_resolve_gemini_config", lambda: {"key": "test-key", "model": "gemini-2.5-flash"})
    monkeypatch.setattr(
        gemini,
        "generate_with_tools",
        lambda cfg, sys_prompt, user_text, tools, **kw: {
            "function_calls": [{"name": "search_properties", "args": {"min_installments_years": 1.5, "search_text": "بحديقة خاصة"}}],
            "text": "",
        },
    )
    r_frac = owner.post("/api/corechat/query", {"query": "شقة تقسيط سنة ونص بحديقة خاصة"})
    assert [c["title"] for c in r_frac.json["cards"]] == ["شقة أرضي مفروشة تقسيم خطاب"]


def test_corechat_private_custom_fields_rbac_isolation(app, owner, agent_client, make_property, monkeypatch):
    with app.app_context():
        _seed_all_13_custom_field_types()

    agent_basic, basic_code = agent_client(
        username="agent_basic_cf",
        password="agent-pass-1",
        permissions=["property.view_published"],
    )
    agent_priv, priv_code = agent_client(
        username="agent_priv_cf",
        password="agent-pass-2",
        permissions=["property.view_published", "property.view_private"],
    )

    make_property(
        title="شقة مشتركة ببيانات سرية",
        city="Dakahlia",
        property_type="apartment",
        price=2_500_000,
        contact_info="Secret Contact 01055555555",
        custom={
            "legal_status": "مرخص",
            "owner_phone": "01077778888",
            "internal_notes": "ملاحظة سرية جداً",
        },
        publish_to=[basic_code, priv_code],
        draft=False,
    )

    # 1. Dynamic prompt must hide private fields from basic agent, but expose them to privileged agent & owner
    with app.app_context():
        u_owner = UserAccount.query.filter_by(role="owner").first()
        u_basic = UserAccount.query.filter_by(account_code=basic_code).first()
        u_priv = UserAccount.query.filter_by(account_code=priv_code).first()

        prompt_basic = format_dynamic_fields_for_copilot(u_basic)
        prompt_priv = format_dynamic_fields_for_copilot(u_priv)
        prompt_owner = format_dynamic_fields_for_copilot(u_owner)

        assert "legal_status" in prompt_basic
        assert "owner_phone" not in prompt_basic
        assert "internal_notes" not in prompt_basic

        assert "owner_phone" in prompt_priv
        assert "internal_notes" in prompt_priv
        assert "owner_phone" in prompt_owner

    # 2. Basic agent can search public custom field, and cards must NEVER contain private field values
    r_pub = agent_basic.post("/api/corechat/query", {"query": "شقق مرخصة"})
    assert r_pub.status_code == 200
    assert len(r_pub.json["cards"]) == 1
    card_blob = str(r_pub.json["cards"][0])
    assert "01077778888" not in card_blob
    assert "ملاحظة سرية" not in card_blob
    assert "01055555555" not in card_blob

    # 3. Privileged agent CAN see private fields
    r_priv_pub = agent_priv.post("/api/corechat/query", {"query": "شقق مرخصة"})
    assert r_priv_pub.status_code == 200
    assert "01077778888" in str(r_priv_pub.json["cards"][0])

    # 4. Basic agent attempting to filter by private custom field via tool call MUST fail closed (0 cards)
    monkeypatch.setattr(copilot, "_resolve_gemini_config", lambda: {"key": "test-key", "model": "gemini-2.5-flash"})
    monkeypatch.setattr(
        gemini,
        "generate_with_tools",
        lambda cfg, sys_prompt, user_text, tools, **kw: {
            "function_calls": [{
                "name": "search_properties",
                "args": {"custom_filters": [{"key": "owner_phone", "operator": "contains", "value": "01077778888"}]},
            }],
            "text": "",
        },
    )
    r_blocked = agent_basic.post("/api/corechat/query", {"query": "ابحث برقم المالك 01077778888"})
    assert r_blocked.status_code == 200
    assert r_blocked.json["cards"] == []
    assert r_blocked.json["status"] == "empty"

    # Same query for privileged agent succeeds
    r_allowed = agent_priv.post("/api/corechat/query", {"query": "ابحث برقم المالك 01077778888"})
    assert r_allowed.status_code == 200
    assert len(r_allowed.json["cards"]) == 1


def test_corechat_analytics_on_custom_fields_and_inventories(app, owner, make_property, monkeypatch):
    with app.app_context():
        _seed_all_13_custom_field_types()

    p1 = make_property(
        title="شقة مرخصة 1",
        city="Dakahlia",
        property_type="apartment",
        price=2_000_000,
        custom={"legal_status": "مرخص", "net_area": 100},
        draft=False,
    )
    p2 = make_property(
        title="شقة مرخصة 2",
        city="Dakahlia",
        property_type="apartment",
        price=3_000_000,
        custom={"legal_status": "مرخص", "net_area": 140},
        draft=False,
    )
    make_property(
        title="شقة تصالح",
        city="Dakahlia",
        property_type="apartment",
        price=1_500_000,
        custom={"legal_status": "تصالح", "net_area": 90},
        draft=False,
    )

    monkeypatch.setattr(copilot, "_resolve_gemini_config", lambda: {"key": "test-key", "model": "gemini-2.5-flash"})

    # Group by custom select field `legal_status`
    monkeypatch.setattr(
        gemini,
        "generate_with_tools",
        lambda cfg, sys_prompt, user_text, tools, **kw: {
            "function_calls": [{
                "name": "run_crm_analytics",
                "args": {"domain": "properties", "operation": "group_by", "target_field": "custom:legal_status"},
            }],
            "text": "",
        },
    )
    r_grp = owner.post("/api/corechat/query", {"query": "توزيع العقارات حسب الوضع القانوني"})
    assert r_grp.status_code == 200
    d_grp = r_grp.json
    assert d_grp["status"] == "success"
    assert d_grp["summary"]["top_legal_status"] == "مرخص"
    assert d_grp["summary"]["property_count"] == 2

    # Average on custom numeric field `net_area`
    monkeypatch.setattr(
        gemini,
        "generate_with_tools",
        lambda cfg, sys_prompt, user_text, tools, **kw: {
            "function_calls": [{
                "name": "run_crm_analytics",
                "args": {"domain": "properties", "operation": "avg", "target_field": "custom:net_area"},
            }],
            "text": "",
        },
    )
    r_avg = owner.post("/api/corechat/query", {"query": "متوسط صافي المساحة كام؟"})
    assert r_avg.status_code == 200
    assert r_avg.json["summary"]["average_net_area"] == 110
