import pytest
from app import services
from app.extensions import db
from app.models import (
    CentralProperty,
    ClientContact,
    Conversation,
    CustomerRequirement,
    RequirementChange,
    WhatsAppPhoneNumber,
)
from app.ai_parser import fallback_rule_based_parse, build_search_criteria_from_parsed
from app.corechat.interpreter import interpret_query
from app.corechat.planner import QueryPlanner
from app.corechat.executor import QueryExecutor


def test_property_commercial_terms_crud(owner):
    # 1. Create property with price and area, no price_per_meter -> auto-calculates price_per_meter
    r = owner.post("/api/properties", {
        "title": "Luxury Apartment in Mansoura",
        "city": "Mansoura",
        "address": "Hai Al Jamea",
        "property_type": "apartment",
        "transaction": "sale",
        "price": 2000000,
        "area": 100,
        "down_payment": 500000,
        "installments_years": 5,
        "delivery_year": "2026",
    })
    assert r.status_code == 201, r.json
    code = r.json["property"]["code"]

    # Verify auto-calculation: 2,000,000 / 100 = 20,000
    p = owner.get(f"/api/properties/{code}").json["property"]
    assert p["price_per_meter"] == 20000.0
    assert p["down_payment"] == 500000.0
    assert p["installments_years"] == 5
    assert p["delivery_year"] == "2026"

    # 2. Update with explicit manual override for price_per_meter
    r_up = owner.patch(f"/api/properties/{code}", {
        "price_per_meter": 22500.50,
        "down_payment": 600000,
        "delivery_year": "فوري",
    })
    assert r_up.status_code == 200, r_up.json
    p_up = owner.get(f"/api/properties/{code}").json["property"]
    assert p_up["price_per_meter"] == 22500.50
    assert p_up["down_payment"] == 600000.0
    assert p_up["delivery_year"] == "فوري"

    # 3. Publish and verify fields remain intact and optional
    r_pub = owner.post(f"/api/properties/{code}/publish", {"accounts": []})
    assert r_pub.status_code == 200, r_pub.json
    p_pub = owner.get(f"/api/properties/{code}").json["property"]
    assert p_pub["status"] == "published"
    assert p_pub["price_per_meter"] == 22500.50


def test_property_commercial_filters(owner):
    # Create 3 properties with different terms
    owner.post("/api/properties", {
        "title": "Unit A - Ready Cash",
        "city": "Cairo",
        "price": 1000000,
        "area": 100,
        "price_per_meter": 10000,
        "down_payment": 1000000,
        "installments_years": 0,
        "delivery_year": "فوري",
    })
    owner.post("/api/properties", {
        "title": "Unit B - Long Installments",
        "city": "Cairo",
        "price": 3000000,
        "area": 150,
        "price_per_meter": 20000,
        "down_payment": 300000,
        "installments_years": 8,
        "delivery_year": "2027",
    })
    owner.post("/api/properties", {
        "title": "Unit C - High end Mansoura",
        "city": "Mansoura",
        "price": 5000000,
        "area": 100,
        "price_per_meter": 50000,
        "down_payment": 1000000,
        "installments_years": 4,
        "delivery_year": "2025",
    })

    # Filter down payment max: <= 500,000 -> only Unit B
    r_down = owner.get("/api/properties?down_payment_max=500000").json["items"]
    assert len(r_down) == 1
    assert r_down[0]["title"] == "Unit B - Long Installments"

    # Filter installments min: >= 5 years -> only Unit B
    r_inst = owner.get("/api/properties?installments_years_min=5").json["items"]
    assert len(r_inst) == 1
    assert r_inst[0]["title"] == "Unit B - Long Installments"

    # Filter delivery year: "فوري" -> Unit A
    r_deliv = owner.get("/api/properties?delivery_year=فوري").json["items"]
    assert len(r_deliv) == 1
    assert r_deliv[0]["title"] == "Unit A - Ready Cash"

    # Filter price per meter max: <= 25,000 -> Unit A (10k) and Unit B (20k)
    r_ppm = owner.get("/api/properties?price_per_meter_max=25000").json["items"]
    assert len(r_ppm) == 2
    titles = {item["title"] for item in r_ppm}
    assert titles == {"Unit A - Ready Cash", "Unit B - Long Installments"}


def test_whatsapp_quick_waitlist(app, owner):
    with app.app_context():
        # Setup line, contact, conversation
        line = WhatsAppPhoneNumber(phone_number_id="111222333", display_number="+201000000001", active=True)
        db.session.add(line)
        db.session.flush()

        contact = ClientContact(phone="201012345678", name="Ahmed Zaki")
        db.session.add(contact)
        db.session.flush()

        conv = Conversation(contact_id=contact.id, number_id=line.id)
        db.session.add(conv)
        db.session.commit()
        cid = conv.id
        contact_id = contact.id

    # 1. Initially, waitlist is None
    r_conv = owner.get(f"/api/whatsapp/conversations/{cid}")
    assert r_conv.status_code == 200, r_conv.json
    assert r_conv.json["waitlist"] is None

    r_wl = owner.get(f"/api/whatsapp/conversations/{cid}/waitlist")
    assert r_wl.status_code == 200, r_wl.json
    assert r_wl.json["waitlist"] is None

    # 2. Agent saves price range only (no address)
    r_save1 = owner.put(f"/api/whatsapp/conversations/{cid}/waitlist", {
        "budget_min": 1500000,
        "budget_max": 3000000,
        "address": "",
    })
    assert r_save1.status_code == 200, r_save1.json
    wl1 = r_save1.json["waitlist"]
    assert wl1["budget_min"] == 1500000.0
    assert wl1["budget_max"] == 3000000.0
    assert wl1["address"] == ""

    # Verify RequirementChange recorded
    with app.app_context():
        req = CustomerRequirement.query.filter_by(contact_id=contact_id).first()
        assert req is not None
        assert float(req.budget_min) == 1500000.0
        assert float(req.budget_max) == 3000000.0
        hist = RequirementChange.query.filter_by(requirement_id=req.id).all()
        assert len(hist) == 1
        assert "Updated via WhatsApp Quick Waitlist" in hist[0].notes

    # 3. Agent saves address only (or updates address alongside budget)
    r_save2 = owner.put(f"/api/whatsapp/conversations/{cid}/waitlist", {
        "budget_min": 1500000,
        "budget_max": 3000000,
        "address": "Mansoura, Hai Al Jamea",
    })
    assert r_save2.status_code == 200, r_save2.json
    wl2 = r_save2.json["waitlist"]
    assert wl2["address"] == "Mansoura, Hai Al Jamea"

    # 4. Opening conversation returns waitlist data directly
    r_conv2 = owner.get(f"/api/whatsapp/conversations/{cid}")
    assert r_conv2.json["waitlist"] is not None
    assert r_conv2.json["waitlist"]["budget_min"] == 1500000.0
    assert r_conv2.json["waitlist"]["budget_max"] == 3000000.0
    assert r_conv2.json["waitlist"]["address"] == "Mansoura, Hai Al Jamea"


def test_ai_parser_commercial_terms():
    # 1. Down payment and installments
    p1 = fallback_rule_based_parse("عايز شقة في المنصورة مقدم 500 الف وتقسيط 7 سنين")
    assert p1.classification == "property_request"
    assert p1.fields.down_payment == 500000.0
    assert p1.fields.installments_years == 7

    crit1 = build_search_criteria_from_parsed(p1, "عايز شقة في المنصورة مقدم 500 الف وتقسيط 7 سنين")
    assert crit1["down_payment_max"] == 500000.0
    assert crit1["installments_years_min"] == 7

    # 2. Immediate delivery and price per meter
    p2 = fallback_rule_based_parse("شقة للبيع استلام فوري وسعر المتر 35 الف")
    assert p2.fields.delivery_year == "فوري"
    assert p2.fields.price_per_meter == 35000.0

    crit2 = build_search_criteria_from_parsed(p2, "شقة للبيع استلام فوري وسعر المتر 35 الف")
    assert crit2["delivery_year"] == "فوري"
    assert crit2["price_per_meter_max"] == 35000.0

    # 3. Delivery year like 2026
    p3 = fallback_rule_based_parse("فيلا في التجمع استلام سنة 2026")
    assert p3.fields.delivery_year == "2026"


def test_corechat_commercial_terms(app, owner):
    with app.app_context():
        # Populate properties
        p1 = CentralProperty(
            code="A001-AAA-000001",
            title="Apartment A",
            property_type="apartment",
            transaction="sale",
            city="Mansoura",
            price=2000000,
            area=100,
            price_per_meter=20000,
            down_payment=400000,
            installments_years=6,
            delivery_year="فوري",
            created_by_code="A001",
            status="published",
            availability="available",
        )
        p2 = CentralProperty(
            code="A001-AAA-000002",
            title="Apartment B",
            property_type="apartment",
            transaction="sale",
            city="Mansoura",
            price=4000000,
            area=100,
            price_per_meter=40000,
            down_payment=800000,
            installments_years=4,
            delivery_year="2026",
            created_by_code="A001",
            status="published",
            availability="available",
        )
        db.session.add_all([p1, p2])
        db.session.commit()

        services.bootstrap_owner()
        from app.models import UserAccount
        admin = UserAccount.query.filter_by(role="owner").first()

        # 1. Average price per meter
        prop1 = interpret_query("متوسط سعر المتر")
        assert prop1.intent == "aggregate"
        assert prop1.operation == "avg"
        assert prop1.target_field == "price_per_meter"

        plan1 = QueryPlanner.plan(
            target_domain=prop1.domain,
            active_domain=None,
            active_filters=[],
            filter_changes=prop1.filter_changes,
            proposal=prop1,
        )
        res1 = QueryExecutor.execute_analytical(admin, plan1)
        # (20,000 + 40,000) / 2 = 30,000
        assert res1["summary"]["average_price_per_meter"] == 30000
        assert "30,000" in res1["headline"]

        # 2. Filter by down payment and delivery
        prop2 = interpret_query("شقق استلام فوري مقدم 500 الف")
        plan2 = QueryPlanner.plan(
            target_domain=prop2.domain,
            active_domain=None,
            active_filters=[],
            filter_changes=prop2.filter_changes,
            proposal=prop2,
        )
        cards2, total2 = QueryExecutor.execute(admin, "properties", plan2.filters)
        assert total2 == 1
        assert "Apartment A" in cards2[0].title
