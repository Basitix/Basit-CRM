"""Automated Test Suite for CoreChat AI CRM Copilot.

Tests:
1. Natural language interpretation (English, Modern Standard Arabic, Colloquial Egyptian Arabic).
2. Deterministic Query Planning (Allowlisting, reconciliation, contradiction detection, hard-stop domain switching).
3. Security, Authorization & Privacy (Owner vs Agent permissions, private fields protection, scoping).
4. REST API Endpoints (/api/corechat/greeting and /api/corechat/query).
5. 100% WYSIWYG database execution into typed ResultCard schemas.
"""
import pytest
from app.corechat.interpreter import rule_based_interpret
from app.corechat.planner import QueryPlanner
from app.corechat.schema import FilterChange, TypedFilter
from app.extensions import db
from app.models import CentralProperty, ClientContact, Conversation, Message, Task, UserAccount


# -----------------------------------------------------------------------------
# 1. INTERPRETATION UNIT TESTS
# -----------------------------------------------------------------------------

def test_interpreter_english_property_query():
    proposal = rule_based_interpret("Show me apartments in Mansoura under 5M")
    assert proposal.domain == "properties"
    fields = {c.field: (c.operator, c.value) for c in proposal.filter_changes}
    assert "city" not in fields
    assert fields.get("property_type") == ("equals", "apartment")
    assert fields.get("price_max") == ("lte", 5000000.0)


def test_interpreter_arabic_property_query():
    proposal = rule_based_interpret("عايز شقة في المنصورة اقل من 5 مليون و 3 غرف")
    assert proposal.domain == "properties"
    fields = {c.field: (c.operator, c.value) for c in proposal.filter_changes}
    assert "city" not in fields
    assert fields.get("property_type") == ("equals", "apartment")
    assert fields.get("price_max") == ("lte", 5000000.0)
    assert fields.get("bedrooms") == ("gte", 3)


def test_interpreter_dakahlia_typo_and_search():
    proposal = rule_based_interpret("هات لي شقق في الدقلهليه")
    assert proposal.domain == "properties"
    fields = {c.field: (c.operator, c.value) for c in proposal.filter_changes}
    assert "city" not in fields
    assert fields.get("property_type") == ("equals", "apartment")


def test_interpreter_messages_domain():
    proposal = rule_based_interpret("Show me unread messages")
    assert proposal.domain == "messages"
    fields = {c.field: (c.operator, c.value) for c in proposal.filter_changes}
    assert fields.get("read_state") == ("equals", "unread")

    # Arabic variant
    proposal_ar = rule_based_interpret("وريني الرسائل الغير مقروءة")
    assert proposal_ar.domain == "messages"
    fields_ar = {c.field: (c.operator, c.value) for c in proposal_ar.filter_changes}
    assert fields_ar.get("read_state") == ("equals", "unread")


def test_interpreter_tasks_domain():
    proposal = rule_based_interpret("Show my open tasks")
    assert proposal.domain == "tasks"
    fields = {c.field: (c.operator, c.value) for c in proposal.filter_changes}
    assert fields.get("status") == ("equals", "open")

    # Arabic variant
    proposal_ar = rule_based_interpret("المهام المعلقة")
    assert proposal_ar.domain == "tasks"
    fields_ar = {c.field: (c.operator, c.value) for c in proposal_ar.filter_changes}
    assert fields_ar.get("status") == ("equals", "open")


def test_interpreter_restart_intent():
    proposal = rule_based_interpret("restart")
    assert proposal.intent == "restart"

    proposal_ar = rule_based_interpret("ابدا من جديد")
    assert proposal_ar.intent == "restart"


def test_interpreter_filter_removal():
    proposal = rule_based_interpret("remove price", active_domain="properties")
    assert proposal.domain == "properties"
    change = proposal.filter_changes[0]
    assert change.operation == "remove"
    assert change.field == "price"


# -----------------------------------------------------------------------------
# 2. QUERY PLANNER & CONTRADICTION UNIT TESTS
# -----------------------------------------------------------------------------

def test_planner_detects_price_contradiction():
    # Min price > Max price
    active = [
        TypedFilter(
            id="f1",
            domain="properties",
            field="price_min",
            operator="gte",
            value=6000000,
            label="Min Price",
            display_value="6,000,000 EGP",
        )
    ]
    changes = [
        FilterChange(
            operation="add",
            domain="properties",
            field="price_max",
            operator="lte",
            value=4000000,
            label="Max Price",
            display_value="4,000,000 EGP",
        )
    ]

    plan = QueryPlanner.plan("properties", "properties", active, changes)
    assert not plan.is_valid
    assert plan.status == "invalid_query"
    assert "Contradiction" in (plan.contradiction_message or "")


def test_planner_detects_bedroom_contradiction():
    active = [
        TypedFilter(
            id="f1",
            domain="properties",
            field="bedrooms",
            operator="gte",
            value=4,
            label="Min Beds",
            display_value="4+ Beds",
        )
    ]
    changes = [
        FilterChange(
            operation="add",
            domain="properties",
            field="bedrooms",
            operator="lte",
            value=2,
            label="Max Beds",
            display_value="2 Beds",
        )
    ]

    plan = QueryPlanner.plan("properties", "properties", active, changes)
    assert not plan.is_valid
    assert plan.status == "invalid_query"
    assert "Contradiction" in (plan.contradiction_message or "")


def test_planner_hard_stop_domain_conflict():
    active = [
        TypedFilter(
            id="p_city",
            domain="properties",
            field="city",
            operator="equals",
            value="Mansoura",
            label="City",
            display_value="Mansoura",
        )
    ]
    # Incompatible domain switch to messages
    plan = QueryPlanner.plan("messages", "properties", active, [])
    assert not plan.is_valid
    assert plan.status == "hard_stop"
    assert plan.hard_stop_error is not None
    assert plan.hard_stop_error.from_domain == "Properties"
    assert plan.hard_stop_error.to_domain == "Messages"


# -----------------------------------------------------------------------------
# 3. API ENDPOINTS & INTEGRATION TESTS
# -----------------------------------------------------------------------------

def test_greeting_endpoint_unauthorized(anon):
    r = anon.get("/api/corechat/greeting")
    assert r.status_code == 401


def test_greeting_endpoint_authorized(owner):
    r = owner.get("/api/corechat/greeting")
    assert r.status_code == 200
    data = r.json
    assert data["status"] == "success"
    assert "👋" in data["greeting"]
    assert "Owner" not in data["greeting"]
    assert "قاعدة البيانات" not in data["greeting"]
    assert len(data["suggested_queries"]) == 4


def test_query_properties_full_flow(owner, make_property):
    # Create test properties
    p1 = make_property(title="Villa in Mansoura", city="Mansoura", property_type="villa", price=4500000, draft=False)
    p2 = make_property(title="Apartment in Cairo", city="Cairo", property_type="apartment", price=3000000, draft=False)

    # Search for Mansoura properties
    r = owner.post(
        "/api/corechat/query",
        {
            "query": "Show villas in Mansoura",
        },
    )
    assert r.status_code == 200
    data = r.json
    assert data["status"] == "success"
    assert data["domain"] == "properties"
    assert data["reply_text"]
    assert isinstance(data["applied_filters"], list) and len(data["applied_filters"]) >= 1
    assert isinstance(data["suggested_queries"], list) and len(data["suggested_queries"]) >= 1
    assert len(data["cards"]) >= 1

    card = next(c for c in data["cards"] if "Mansoura" in c["title"] or "المنصورة" in (c.get("subtitle") or ""))
    assert card["card_type"] == "property"
    assert card["price_display"] == "4,500,000 ج.م"
    assert "4,500,000 ج.م" in [m["value"] for m in card["metadata"]]
    assert any(a["action_type"] == "copy_code" and a["label"] == "نسخ الرمز" for a in card["actions"])


def test_query_dakahlia_apartments_end_to_end(owner, make_property):
    # Property in Dakahlia with Arabic type 'شقة'
    make_property(
        title="شقة مميزة في الدقهلية",
        city="Dakahlia",
        property_type="شقة",
        price=2200000,
        draft=False,
    )
    # Villa (different property type)
    make_property(
        title="فيلا فاخرة",
        city="Dakahlia",
        property_type="فيلا",
        price=9500000,
        draft=False,
    )

    r = owner.post(
        "/api/corechat/query",
        {
            "query": "هات لي شقق في الدقلهليه",
            "active_domain": None,
            "active_filters": [],
        },
    )
    assert r.status_code == 200
    data = r.json
    assert data["status"] == "success"
    assert data["domain"] == "properties"
    # City filtering is disabled; property_type filter is recognized
    filter_fields = [f["field"] for f in data["filters"]]
    assert "city" not in filter_fields
    assert "property_type" in filter_fields

    # Apartment is returned, villa is not
    assert len(data["cards"]) >= 1
    card_titles = [c["title"] for c in data["cards"]]
    assert any("شقة مميزة في الدقهلية" in t for t in card_titles)
    assert not any("فيلا فاخرة" in t for t in card_titles)


def test_agent_property_scoping_and_privacy(owner, agent_client, make_property):
    # Property 1: Created by owner, not published to agent
    p_secret = make_property(
        title="Exclusive Penthouse",
        city="Giza",
        property_type="apartment",
        price=10000000,
        contact_info="Secret Owner 01000000000",
        draft=False,
    )

    agent_c, agent_code = agent_client(
        username="agent_corechat",
        password="agent-pass-1",
        permissions=["property.view_published"],
    )

    # Property 2: Published to agent
    p_shared = make_property(
        title="Shared Studio",
        city="Mansoura",
        property_type="apartment",
        price=1500000,
        publish_to=[agent_code],
        draft=False,
    )

    # Agent searches properties
    r = agent_c.post(
        "/api/corechat/query",
        {
            "query": "Show properties",
            "active_domain": None,
            "active_filters": [],
        },
    )
    assert r.status_code == 200
    data = r.json

    # Agent sees p_shared, but NEVER p_secret!
    card_titles = [c["title"] for c in data["cards"]]
    assert any("Shared Studio" in t for t in card_titles)
    assert not any("Exclusive Penthouse" in t for t in card_titles)

    # Privacy verification: agent without 'property.view_private' never receives contact_info in card metadata
    shared_card = next(c for c in data["cards"] if "Shared Studio" in c["title"])
    meta_labels = [m["label"] for m in shared_card["metadata"]]
    assert "Owner Contact" not in meta_labels


def test_action_restart_and_stateless_queries(owner, make_property):
    make_property(title="Sea View Chalet", city="Alexandria", property_type="chalet", price=2500000, draft=False)
    make_property(title="Luxury Villa", city="Cairo", property_type="villa", price=8000000, draft=False)

    # 1. Initial query with 2 filters (property_type + price_max)
    r1 = owner.post("/api/corechat/query", {"query": "chalet under 3M"})
    assert r1.status_code == 200
    assert len(r1.json["applied_filters"]) >= 2

    # 2. Next turn is strictly stateless: prior filters passed by a client are ignored
    r2 = owner.post(
        "/api/corechat/query",
        {
            "query": "فيلا في القاهرة",
            "active_domain": "properties",
            "active_filters": r1.json["filters"],
        },
    )
    assert r2.status_code == 200
    assert r2.json["status"] == "success"
    titles2 = [c["title"] for c in r2.json["cards"]]
    assert any("Luxury Villa" in t for t in titles2)
    assert not any(f["key"] == "max_price" for f in r2.json["applied_filters"])

    # 3. Restart session
    r3 = owner.post("/api/corechat/query", {"action": "restart"})
    assert r3.status_code == 200
    assert r3.json["applied_filters"] == []
    assert r3.json["cards"] == []
    assert len(r3.json["suggested_queries"]) == 4


def test_planner_detects_area_contradiction():
    active = [
        TypedFilter(
            id="a_min",
            domain="properties",
            field="area",
            operator="gte",
            value=300,
            label="Min Area",
            display_value="300 m²",
        )
    ]
    changes = [
        FilterChange(
            operation="add",
            domain="properties",
            field="area",
            operator="lte",
            value=150,
            label="Max Area",
            display_value="150 m²",
        )
    ]
    plan = QueryPlanner.plan("properties", "properties", active, changes)
    assert not plan.is_valid
    assert plan.status == "invalid_query"
    assert "area" in (plan.contradiction_message or "").lower()


def test_injection_resistance_and_unknown_fields():
    # Attempting to plan an unauthorized field or SQL injection string
    changes = [
        FilterChange(
            operation="add",
            domain="properties",
            field="DROP TABLE central_properties;--",
            operator="equals",
            value="malicious",
            label="Inject",
            display_value="Inject",
        ),
        FilterChange(
            operation="add",
            domain="properties",
            field="internal_notes",  # disallowed in search planner allowlist
            operator="equals",
            value="secret",
            label="Internal",
            display_value="Internal",
        ),
    ]
    plan = QueryPlanner.plan("properties", "properties", [], changes)
    assert plan.is_valid
    # The allowlist in planner strictly strips unknown / unallowed fields
    planned_fields = [f.field for f in plan.filters]
    assert "DROP TABLE central_properties;--" not in planned_fields
    assert "internal_notes" not in planned_fields


def test_query_messages_execution(app, owner):
    with app.app_context():
        contact = ClientContact(phone="201011112222", name="Tarek Client")
        db.session.add(contact)
        db.session.flush()

        from app.models import WhatsAppPhoneNumber
        line = WhatsAppPhoneNumber(phone_number_id="meta_line_1", display_number="+201011112222")
        db.session.add(line)
        db.session.flush()

        conv = Conversation(contact_id=contact.id, number_id=line.id, unread_count=1)
        db.session.add(conv)
        db.session.flush()

        msg = Message(
            conversation_id=conv.id,
            direction="in",
            provider_message_id="msg_test_001",
            body="عايز استفسر عن الشقق المتاحة",
            sender_phone="201011112222",
            status="delivered",
        )
        db.session.add(msg)
        db.session.commit()

    r = owner.post(
        "/api/corechat/query",
        {
            "query": "Show unread messages",
            "active_domain": None,
            "active_filters": [],
        },
    )
    assert r.status_code == 200
    data = r.json
    assert data["status"] == "success"
    assert data["domain"] == "messages"
    assert len(data["cards"]) >= 1
    card = data["cards"][0]
    assert card["card_type"] == "message"
    assert "Tarek Client" in card["title"] or "Tarek Client" in [m["value"] for m in card["metadata"]]
    assert any(a["action_type"] == "open_chat" for a in card["actions"])


def test_query_tasks_execution(app, owner):
    with app.app_context():
        u = UserAccount.query.filter_by(role="owner").first()
        task = Task(
            account_id=u.id,
            creator_code=u.account_code,
            title="Follow up with buyer for Mansoura Villa",
            status="open",
            priority="high",
        )
        db.session.add(task)
        db.session.commit()

    r = owner.post(
        "/api/corechat/query",
        {
            "query": "Show my open tasks",
            "active_domain": None,
            "active_filters": [],
        },
    )
    assert r.status_code == 200
    data = r.json
    assert data["status"] == "success"
    assert data["domain"] == "tasks"
    assert len(data["cards"]) >= 1
    task_card = next(c for c in data["cards"] if "Mansoura Villa" in c["title"])
    assert task_card["card_type"] == "task"
    assert task_card["badge"] == "مفتوحة"
    assert any(m["label"] == "الأولوية" and m["value"] == "عالية" for m in task_card["metadata"])


def test_corechat_finishing_meters_and_build_year_search(app, owner, make_property):
    with app.app_context():
        from app.models import CustomFieldDefinition
        for idx, (k, lbl, dtype, opts) in enumerate([
            ("finishing", "مستوى التشطيب", "select", ["على الأحمر", "نصف تشطيب", "لوكس", "سوبر لوكس", "الترا سوبر لوكس"]),
            ("meters", "العدادات", "multiselect", ["عداد الميه", "عداد الغاز", "عداد الكهربا"]),
            ("build_year", "سنة البناء", "text", []),
        ], start=1):
            db.session.add(CustomFieldDefinition(
                key=k, label=lbl, data_type=dtype, scope="AAA",
                position=idx, required=False, private=False, options=opts, active=True,
            ))
        db.session.commit()

    make_property(
        title="Super Lux Gas & Water 2022",
        city="Dakahlia",
        property_type="شقة",
        price=3000000,
        custom={"finishing": "سوبر لوكس", "meters": ["عداد الغاز", "عداد الميه", "عداد الكهربا"], "build_year": "2022"},
        draft=False,
    )
    make_property(
        title="Red Brick Old Meter 2014",
        city="Dakahlia",
        property_type="شقة",
        price=1500000,
        custom={"finishing": "على الأحمر", "meters": ["عداد الكهربا"], "build_year": "2014"},
        draft=False,
    )
    make_property(
        title="Lux Bad Year String",
        city="Dakahlia",
        property_type="شقة",
        price=2200000,
        custom={"finishing": "لوكس", "meters": ["عداد الكهربا"], "build_year": "غير محدد"},
        draft=False,
    )

    # 1. Combined finishing + meters + build_year >= 2018
    r1 = owner.post("/api/corechat/query", {
        "query": "شقق سوبر لوكس فيها عداد غاز وميه مباني بعد 2018",
        "active_domain": None,
        "active_filters": [],
    })
    assert r1.status_code == 200
    d1 = r1.json
    assert d1["status"] == "success"
    titles1 = [c["title"] for c in d1["cards"]]
    assert len(titles1) == 1 and titles1[0].startswith("Super Lux Gas & Water 2022")
    meta_labels = {m["label"]: m["value"] for m in d1["cards"][0]["metadata"]}
    assert meta_labels["التشطيب"] == "سوبر لوكس"
    assert "عداد الغاز" in meta_labels["العدادات"]
    assert meta_labels["سنة البناء"] == "2022"

    # 2. Electricity meter matches both regular and coded/old electricity meters
    r2 = owner.post("/api/corechat/query", {
        "query": "شقق فيها عداد كهرباء",
    })
    assert r2.status_code == 200
    titles2 = " | ".join(c["title"] for c in r2.json["cards"])
    assert "Super Lux Gas & Water 2022" in titles2
    assert "Red Brick Old Meter 2014" in titles2
    assert "Lux Bad Year String" in titles2

    # 3. Red brick finishing + build year 2014
    r3 = owner.post("/api/corechat/query", {
        "query": "شقق على الاحمر مباني 2014",
    })
    assert r3.status_code == 200
    titles3 = [c["title"] for c in r3.json["cards"]]
    assert len(titles3) == 1 and titles3[0].startswith("Red Brick Old Meter 2014")

    # 4. Stateless per-message query ignores stale active_filters from earlier turns
    r4 = owner.post("/api/corechat/query", {
        "query": "شقق مباني قبل 2015",
        "active_domain": "properties",
        "active_filters": [{
            "id": "properties_build_year_gte_2020",
            "domain": "properties",
            "field": "build_year",
            "operator": "gte",
            "value": 2020,
            "data_type": "number",
            "label": "Build Year",
            "display_value": "2020+",
            "icon": "calendar",
            "removable": True,
        }],
    })
    assert r4.status_code == 200
    assert r4.json["status"] == "success"
    titles4 = [c["title"] for c in r4.json["cards"]]
    assert len(titles4) == 1 and titles4[0].startswith("Red Brick Old Meter 2014")


def test_corechat_price_range_queries(owner, make_property):
    from app.corechat.interpreter import rule_based_interpret

    p_ar = rule_based_interpret("شقق من 2 ل 4 مليون")
    f_ar = next(c for c in p_ar.filter_changes if c.field == "price")
    assert f_ar.operator == "between"
    assert f_ar.value == [2_000_000.0, 4_000_000.0]

    p_mix = rule_based_interpret("شقق من 500 الف لمليون")
    f_mix = next(c for c in p_mix.filter_changes if c.field == "price")
    assert f_mix.operator == "between"
    assert f_mix.value == [500_000.0, 1_000_000.0]

    p_en = rule_based_interpret("apartments between 2M and 4M")
    f_en = next(c for c in p_en.filter_changes if c.field == "price")
    assert f_en.operator == "between"
    assert f_en.value == [2_000_000.0, 4_000_000.0]

    p_yr = rule_based_interpret("شقق مباني من 2015 ل 2022")
    assert not any(c.field in ("price", "price_min", "price_max") for c in p_yr.filter_changes)
    f_yr = next(c for c in p_yr.filter_changes if c.field == "build_year")
    assert f_yr.operator == "between"
    assert f_yr.value == [2015, 2022]

    make_property(title="Cheap 1.2M Flat", city="Dakahlia", property_type="شقة", price=1_200_000, draft=False)
    make_property(title="Target 3.0M Flat", city="Dakahlia", property_type="شقة", price=3_000_000, draft=False)
    make_property(title="Luxury 5.5M Flat", city="Dakahlia", property_type="شقة", price=5_500_000, draft=False)

    r = owner.post("/api/corechat/query", {
        "query": "شقق من 2 ل 4 مليون",
        "active_domain": None,
        "active_filters": [],
    })
    assert r.status_code == 200
    data = r.json
    assert data["status"] == "success"
    titles = [c["title"] for c in data["cards"]]
    assert len(titles) == 1 and titles[0].startswith("Target 3.0M Flat")
    price_chip = next(f for f in data["filters"] if f["field"] == "price")
    assert price_chip["operator"] == "between"
    assert "2,000,000" in price_chip["display_value"] and "4,000,000" in price_chip["display_value"]


def test_corechat_area_and_area_range_queries(owner, make_property):
    from app.corechat.interpreter import rule_based_interpret

    p_rng = rule_based_interpret("شقق مساحة من 120 ل 180 متر")
    f_rng = next(c for c in p_rng.filter_changes if c.field == "area")
    assert f_rng.operator == "between"
    assert f_rng.value == [120.0, 180.0]

    p_en = rule_based_interpret("apartments between 120 and 180 sqm")
    f_en = next(c for c in p_en.filter_changes if c.field == "area")
    assert f_en.operator == "between"
    assert f_en.value == [120.0, 180.0]

    p_gte = rule_based_interpret("شقق اكبر من 150 متر")
    f_gte = next(c for c in p_gte.filter_changes if c.field == "area")
    assert f_gte.operator == "gte"
    assert f_gte.value == 150.0

    p_lte = rule_based_interpret("شقق اقل من 110 متر")
    f_lte = next(c for c in p_lte.filter_changes if c.field == "area")
    assert f_lte.operator == "lte"
    assert f_lte.value == 110.0

    p_eq = rule_based_interpret("شقة 160 متر")
    f_eq = next(c for c in p_eq.filter_changes if c.field == "area")
    assert f_eq.operator == "equals"
    assert f_eq.value == 160.0

    p_trail_gte = rule_based_interpret("عايز شقق 100 متر و فوق")
    f_trail_gte = next(c for c in p_trail_gte.filter_changes if c.field == "area")
    assert f_trail_gte.operator == "gte"
    assert f_trail_gte.value == 100.0

    p_trail_lte = rule_based_interpret("شقق 120 متر وتحت")
    f_trail_lte = next(c for c in p_trail_lte.filter_changes if c.field == "area")
    assert f_trail_lte.operator == "lte"
    assert f_trail_lte.value == 120.0

    p_street = rule_based_interpret("شقة على شارع 10 متر وسعر المتر 20 الف")
    assert not any(c.field == "area" for c in p_street.filter_changes)

    make_property(title="Small 90m Flat", city="Dakahlia", property_type="شقة", area=90, price=1500000, draft=False)
    make_property(title="Target 145m Flat", city="Dakahlia", property_type="شقة", area=145, price=2500000, draft=False)
    make_property(title="Huge 260m Flat", city="Dakahlia", property_type="شقة", area=260, price=4500000, draft=False)

    r = owner.post("/api/corechat/query", {
        "query": "شقق مساحة من 120 ل 180 متر",
        "active_domain": None,
        "active_filters": [],
    })
    assert r.status_code == 200
    data = r.json
    assert data["status"] == "success"
    titles = [c["title"] for c in data["cards"]]
    assert len(titles) == 1 and titles[0].startswith("Target 145m Flat")
    area_chip = next(f for f in data["filters"] if f["field"] == "area")
    assert area_chip["operator"] == "between"
    assert "120" in area_chip["display_value"] and "180" in area_chip["display_value"]



# -----------------------------------------------------------------------------
# 6. STATELESS CONVERSATIONAL COPILOT, COLLOQUIAL ARABIC & TOOL-CALLING TESTS
# -----------------------------------------------------------------------------

def test_colloquial_egyptian_queries_and_zero_emojis(app, owner, make_property):
    make_property(
        title="شقة لقطة شارع الجيش",
        city="El Mansora",
        address="شارع الجيش",
        property_type="شقة",
        price=1_600_000,
        area=125,
        bedrooms=3,
        installments_years=0,
        draft=False,
    )
    make_property(
        title="شقة غالية بالتقسيط",
        city="El Mansora",
        property_type="شقة",
        price=3_500_000,
        area=180,
        bedrooms=4,
        installments_years=5,
        draft=False,
    )

    # 1. Messy Egyptian Arabic with compact '2م' abbreviation and typo 'المنصوره'
    r1 = owner.post("/api/corechat/query", {"query": "شقه ف المنصوره تحت 2م"})
    assert r1.status_code == 200
    d1 = r1.json
    assert d1["status"] == "success"
    assert d1["reply_text"]
    assert len(d1["cards"]) == 1
    card = d1["cards"][0]
    assert card["title"] == "شقة لقطة شارع الجيش"
    assert card["price_display"] == "1,600,000 ج.م"
    assert card["badge"] == "متاح"
    assert any("125 م²" in m for m in card["meta_items"])
    # Verify zero OS emojis in card metadata/actions
    forbidden_emojis = {"💰", "📏", "🛏️", "📐", "📅", "🏢", "👤", "📩", "📋"}
    card_blob = str(card)
    assert not any(e in card_blob for e in forbidden_emojis)
    assert any(f["key"] == "max_price" for f in d1["applied_filters"])

    # 2. Colloquial cash bargain query ("وريني حاجة لقطة كاش")
    r2 = owner.post("/api/corechat/query", {"query": "وريني حاجة لقطة كاش"})
    assert r2.status_code == 200
    d2 = r2.json
    assert d2["status"] == "success"
    assert len(d2["cards"]) == 1
    assert d2["cards"][0]["title"] == "شقة لقطة شارع الجيش"
    assert any(f["key"] == "payment_type" for f in d2["applied_filters"])


def test_colloquial_waiting_clients_query(app, owner):
    with app.app_context():
        from app.models import WhatsAppPhoneNumber
        line = WhatsAppPhoneNumber(phone_number_id="meta_line_wait_1", display_number="+201099988877")
        db.session.add(line)
        db.session.flush()

        contact = ClientContact(phone="201055544433", name="كريم العميل")
        db.session.add(contact)
        db.session.flush()

        conv = Conversation(contact_id=contact.id, number_id=line.id, unread_count=2)
        db.session.add(conv)
        db.session.commit()

    r = owner.post("/api/corechat/query", {"query": "عملا مردوش"})
    assert r.status_code == 200
    d = r.json
    assert d["status"] == "success"
    assert d["domain"] == "contacts"
    assert any("كريم العميل" in c["title"] for c in d["cards"])
    assert any(f["key"] == "waiting_for_reply" for f in d["applied_filters"])


def test_graceful_greeting_out_of_context_and_zero_results(owner):
    # Greeting -> natural Arabic reply without forcing DB filter
    r_greet = owner.post("/api/corechat/query", {"query": "أهلاً ازيك"})
    assert r_greet.status_code == 200
    dg = r_greet.json
    assert dg["status"] == "chat"
    assert dg["applied_filters"] == []
    assert dg["cards"] == []
    assert dg["reply_text"]
    assert len(dg["suggested_queries"]) >= 2

    # Out-of-context / vague input -> graceful conversational Arabic response
    r_vague = owner.post("/api/corechat/query", {"query": "الطقس عامل ايه النهاردة"})
    assert r_vague.status_code == 200
    dv = r_vague.json
    assert dv["status"] == "chat"
    assert dv["applied_filters"] == []
    assert dv["cards"] == []
    assert dv["reply_text"]
    assert len(dv["suggested_queries"]) >= 2

    # Zero results -> conversational explanation + broader standalone suggested_queries
    r_empty = owner.post("/api/corechat/query", {"query": "فيلا في المنصورة تحت 100 الف"})
    assert r_empty.status_code == 200
    de = r_empty.json
    assert de["status"] == "empty"
    assert de["cards"] == []
    assert de["reply_text"]
    assert len(de["suggested_queries"]) >= 2


def test_gemini_tool_calling_integration(owner, make_property, monkeypatch):
    from app.integrations import gemini
    from app.corechat import copilot

    make_property(
        title="شقة شارع الجيش",
        city="El Mansora",
        address="شارع الجيش",
        property_type="شقة",
        price=1_800_000,
        draft=False,
    )

    monkeypatch.setattr(copilot, "_resolve_gemini_config", lambda: {"key": "test-key", "model": "gemini-2.5-flash"})
    monkeypatch.setattr(
        gemini,
        "generate_with_tools",
        lambda cfg, sys_prompt, user_text, tools, **kw: {
            "function_calls": [
                {
                    "name": "search_properties",
                    "args": {
                        "city_or_area": "المنصوره",
                        "property_type": "شقه",
                        "max_price": "2م",
                    },
                }
            ],
            "text": "",
        },
    )

    r = owner.post("/api/corechat/query", {"query": "شقه ف المنصوره تحت 2م"})
    assert r.status_code == 200
    d = r.json
    assert d["status"] == "success"
    assert len(d["cards"]) == 1
    assert d["cards"][0]["title"] == "شقة شارع الجيش"
    assert any(f["key"] == "max_price" and "2,000,000" in f["label"] for f in d["applied_filters"])
    assert any(f["key"] == "type" and "شقة" in f["label"] for f in d["applied_filters"])

    # Direct conversational reply (no tool call)
    monkeypatch.setattr(
        gemini,
        "generate_with_tools",
        lambda cfg, sys_prompt, user_text, tools, **kw: {
            "function_calls": [],
            "text": "أهلاً بك! كيف أقدر أساعدك النهاردة في العقارات أو العملاء؟",
        },
    )
    r2 = owner.post("/api/corechat/query", {"query": "ازيك يا بطل"})
    assert r2.status_code == 200
    d2 = r2.json
    assert d2["status"] == "chat"
    assert "أهلاً" in d2["reply_text"]
    assert d2["cards"] == []
    assert d2["applied_filters"] == []


def test_smart_assumptions_spoken_fractions_and_keyboard_typos(owner, make_property):
    from app.corechat.copilot import (
        extract_smart_arabic_price,
        fix_arabic_keyboard_typos,
        parse_colloquial_number,
    )

    # 1. Accidental English-layout Arabic keyboard typos
    assert "مليون" in fix_arabic_keyboard_typos("شقه ب lgd,k و نص")
    assert "مليون" in fix_arabic_keyboard_typos("lgd,k")
    assert fix_arabic_keyboard_typos("Show villas in Mansoura") == "Show villas in Mansoura"

    # 2. Spoken Egyptian Arabic fractions
    assert parse_colloquial_number("مليون و نص") == 1_500_000
    assert parse_colloquial_number("مليون ونص") == 1_500_000
    assert parse_colloquial_number("مليون و ربع") == 1_250_000
    assert parse_colloquial_number("مليون الا ربع") == 750_000
    assert parse_colloquial_number("مليونين ونص") == 2_500_000
    assert parse_colloquial_number("نص مليون") == 500_000
    assert parse_colloquial_number("مليون و 200 الف") == 1_200_000

    assert extract_smart_arabic_price("شقه بمليون و نص") == ("target_price", 1_500_000)
    assert extract_smart_arabic_price("شقه ب lgd,k و نص") == ("target_price", 1_500_000)

    # 3. Smart ±15% target_price assumption & closeness sorting
    make_property(title="شقة قريبة 1.45M", city="El Mansora", property_type="شقة", price=1_450_000, draft=False)
    make_property(title="شقة قريبة 1.65M", city="El Mansora", property_type="شقة", price=1_650_000, draft=False)
    make_property(title="شقة بعيدة 4M", city="El Mansora", property_type="شقة", price=4_000_000, draft=False)

    r1 = owner.post("/api/corechat/query", {"query": "شقه بمليون و نص"})
    assert r1.status_code == 200
    d1 = r1.json
    assert d1["status"] == "success"
    titles1 = [c["title"] for c in d1["cards"]]
    assert titles1 == ["شقة قريبة 1.45M", "شقة قريبة 1.65M"]
    assert any(f["key"] == "target_price" and "1,500,000" in f["label"] for f in d1["applied_filters"])

    # Same query with accidental English keyboard layout ('lgd,k' = 'مليون')
    r2 = owner.post("/api/corechat/query", {"query": "شقه ب lgd,k و نص"})
    assert r2.status_code == 200
    d2 = r2.json
    assert d2["status"] == "success"
    assert [c["title"] for c in d2["cards"]] == ["شقة قريبة 1.45M", "شقة قريبة 1.65M"]


def test_smart_auto_relaxation_near_budget(owner, make_property):
    # Only a 1.85M flat exists (~23% above 1.5M — outside ±15% but inside ±30% auto-relaxation)
    make_property(title="شقة 1.85M", city="El Mansora", property_type="شقة", price=1_850_000, draft=False)

    r = owner.post("/api/corechat/query", {"query": "شقه بمليون و نص"})
    assert r.status_code == 200
    d = r.json
    assert d["status"] == "success"
    assert len(d["cards"]) == 1
    assert d["cards"][0]["title"] == "شقة 1.85M"
    assert "وسّعت النطاق" in d["reply_text"]


def test_assistant_visual_identity_and_how_to_use(owner, monkeypatch):
    from app.integrations import gemini
    from app.corechat import copilot

    for prompt in ("اسمك ايه", "ازاي استخدمك", "who are you", "how to use"):
        r = owner.post("/api/corechat/query", {"query": prompt})
        assert r.status_code == 200
        d = r.json
        assert d["status"] == "chat"
        assert "CoreChat" in d["reply_text"]
        assert len(d["cards"]) == 1
        card = d["cards"][0]
        assert card["card_type"] == "identity"
        assert card["title"] == "CoreChat"
        assert len(card["metadata"]) == 4
        assert any(a["action_type"] == "run_query" for a in card["actions"])

    # Also verify Gemini tool call path for show_assistant_identity
    monkeypatch.setattr(copilot, "_resolve_gemini_config", lambda: {"key": "test-key", "model": "gemini-2.5-flash"})
    monkeypatch.setattr(
        gemini,
        "generate_with_tools",
        lambda cfg, sys_prompt, user_text, tools, **kw: {
            "function_calls": [{"name": "show_assistant_identity", "args": {}}],
            "text": "",
        },
    )
    r_ai = owner.post("/api/corechat/query", {"query": "عرفني بنفسك"})
    assert r_ai.status_code == 200
    assert r_ai.json["cards"][0]["card_type"] == "identity"
    assert r_ai.json["cards"][0]["title"] == "CoreChat"


def test_corechat_filters_expanded_property_types(owner, make_property):
    make_property(title="منزل المنصورة", city="El Mansora", property_type="house", price=3_000_000, draft=False)
    make_property(title="بدروم تجاري", city="El Mansora", property_type="basement", price=1_200_000, draft=False)
    make_property(title="ستوديو جامعة", city="El Mansora", property_type="studio", price=900_000, draft=False)
    make_property(title="مكتب إداري مركزي", city="El Mansora", property_type="office", price=2_100_000, draft=False)

    for q_text, expected_title in (
        ("منزل في المنصورة", "منزل المنصورة"),
        ("بدروم في المنصورة", "بدروم تجاري"),
        ("ستوديو في المنصورة", "ستوديو جامعة"),
        ("مكتب اداري في المنصورة", "مكتب إداري مركزي"),
    ):
        res = owner.post("/api/corechat/query", {"query": q_text})
        assert res.status_code == 200
        d = res.json
        assert d["status"] == "success", f"Failed for {q_text}: {d}"
        assert any(c["title"] == expected_title for c in d["cards"]), f"Expected {expected_title} in {d['cards']}"

