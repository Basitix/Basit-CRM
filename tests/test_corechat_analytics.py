"""Comprehensive Automated Test Suite for CoreChat Analytical Capabilities & Open-Ended Queries.

Covers Section 12 Requirements:
1. Property Analytics:
   - Distinct governorates count with breakdown ("في كام محافظة عندنا فيها حاليا عقارات؟")
   - Distinct cities count ("في كام مدينة عندنا عقارات؟")
   - Top city ranking ("ايه اكتر مدينة عندنا فيها شقق؟")
   - Top governorate ranking ("أنهي محافظة فيها أكبر عدد عقارات؟")
   - Governorate-level distribution ("ايه توزيع العقارات على المحافظات؟")
   - Average property price ("متوسط سعر العقارات عندنا كام؟")
   - Highest property price ("اعلى سعر عقار")
   - Price range counting ("كام عقار بين 2 مليون و 5 مليون")
   - Inventory percentage ("what percentage of inventory consists of apartments")

2. Customer Demand Analytics:
   - Demand count by property type ("كام عميل بيدوروا على شقق")
   - High budget count ("كام عميل ميزانيته فوق 5 مليون؟")
   - Top demanded property type ("ايه اكتر نوع عقار العملاء بيدوروا عليه؟")
   - Unmet demand inventory gap analysis ("ايه المناطق اللي الطلب عليها عالي والمخزون فيها قليل؟")

3. Agent Analytics:
   - Agent with most pending tasks ("مين اكتر وكيل عنده مهام معلقة؟")
   - Client assignment distribution across agents

4. Communication Analytics:
   - Conversations awaiting human response ("كام محادثة مستنية رد بشري")
   - Automated replies count ("كام رد الي تم ارساله")

5. Geographic Semantic Hierarchy:
   - Strict hierarchy: Dakahlia is a governorate, Mansoura is a city inside Dakahlia.
   - Distinct governorate counts use governorate-level data; city counts use city-level data.
   - No flattening into interchangeable synonyms.

6. Natural Language Robustness:
   - Egyptian Colloquial Arabic, Modern Standard Arabic, English, mixed phrasing, and typos.
"""
import pytest
from app.extensions import db
from app.models import (
    CentralProperty,
    ClientContact,
    Conversation,
    CustomerRequirement,
    Message,
    Task,
    UserAccount,
    WhatsAppPhoneNumber,
)
from app.corechat.geo import (
    is_city,
    is_governorate,
    resolve_property_city,
    resolve_property_governorate,
)


# =============================================================================
# 1. GEOGRAPHIC SEMANTIC HIERARCHY TESTS (SECTION 6)
# =============================================================================

def test_geographic_hierarchy_distinction():
    # Dakahlia is a governorate, not a city
    assert is_governorate("Dakahlia")
    assert is_governorate("الدقهلية")
    assert is_governorate("الدقلهليه")  # Typo resilience
    assert not is_city("Dakahlia")

    # Mansoura is a city, not a governorate
    assert is_city("Mansoura")
    assert is_city("المنصورة")
    assert not is_governorate("Mansoura")

    # Talkha and Mit Ghamr are cities
    assert is_city("Talkha")
    assert is_city("طلخا")
    assert is_city("Mit Ghamr")
    assert not is_governorate("Talkha")


def test_geographic_property_resolution():
    # Property with city="Dakahlia" and address="المنصورة"
    gov = resolve_property_governorate("Dakahlia", "المنصورة")
    city = resolve_property_city("Dakahlia", "المنصورة")
    assert gov == "Dakahlia"
    assert city == "Mansoura"

    # Property with city="Mansoura"
    gov2 = resolve_property_governorate("Mansoura", "")
    assert gov2 == "Dakahlia"


# =============================================================================
# 2. PROPERTY ANALYTICS TESTS (SECTIONS 3, 5, 12)
# =============================================================================

def test_distinct_governorates_count_arabic(app, owner, make_property):
    # Setup properties across 3 governorates: Dakahlia, Cairo, Alexandria
    make_property(title="Apartment in Mansoura", city="Dakahlia", address="المنصورة", property_type="apartment", price=2500000, draft=False, availability="available")
    make_property(title="Flat in Talkha", city="Dakahlia", address="طلخا", property_type="apartment", price=2100000, draft=False, availability="available")
    make_property(title="Villa in New Cairo", city="Cairo", address="التجمع الخامس", property_type="villa", price=8000000, draft=False, availability="available")
    make_property(title="Studio in Miami", city="Alexandria", address="ميامي", property_type="apartment", price=1800000, draft=False, availability="available")
    # Unavailable property should not be counted in current active inventory
    make_property(title="Sold unit", city="Giza", address="الدقي", property_type="apartment", price=3000000, draft=False, availability="sold")

    # Question from Section 5: "في كام محافظة عندنا فيها حاليا عقارات؟"
    r = owner.post("/api/corechat/query", {"query": "في كام محافظة عندنا فيها حاليا عقارات؟"})
    assert r.status_code == 200
    data = r.json
    assert data["status"] == "success"
    assert data["summary"] is not None
    assert data["summary"]["distinct_governorates"] == 3
    assert data["summary"]["qualifying_properties"] == 4

    # Verify structured breakdown contains all 3 governorates
    breakdown = data["breakdown"]
    assert len(breakdown) == 3
    gov_names = [b["governorate"] for b in breakdown]
    assert "Dakahlia" in gov_names
    assert "Cairo" in gov_names
    assert "Alexandria" in gov_names

    # Dakahlia has 2 properties
    dakahlia_entry = next(b for b in breakdown if b["governorate"] == "Dakahlia")
    assert dakahlia_entry["property_count"] == 2

    # Verify headline mentions the count
    assert "3" in data["headline"]


def test_distinct_cities_count(owner, make_property):
    make_property(title="Mansoura flat", city="Dakahlia", address="المنصورة", draft=False)
    make_property(title="Talkha flat", city="Dakahlia", address="طلخا", draft=False)
    make_property(title="Zayed villa", city="Giza", address="الشيخ زايد", draft=False)

    r = owner.post("/api/corechat/query", {"query": "في كام مدينة عندنا عقارات؟"})
    assert r.status_code == 200
    data = r.json
    assert data["status"] == "success"
    assert data["summary"]["distinct_cities"] >= 2
    assert len(data["breakdown"]) >= 2


def test_city_ranking_most_apartments(owner, make_property):
    # Mansoura has 2 apartments, Talkha has 1
    make_property(title="Apt 1", city="Dakahlia", address="المنصورة", property_type="apartment", draft=False)
    make_property(title="Apt 2", city="Dakahlia", address="المنصورة", property_type="apartment", draft=False)
    make_property(title="Apt 3", city="Dakahlia", address="طلخا", property_type="apartment", draft=False)

    r = owner.post("/api/corechat/query", {"query": "ايه اكتر مدينة عندنا فيها شقق؟"})
    assert r.status_code == 200
    data = r.json
    assert data["status"] == "success"
    assert "Mansoura" in data["summary"]["top_city"]
    assert data["summary"]["property_count"] == 2


def test_governorate_ranking_most_properties(owner, make_property):
    # Cairo has 3 properties, Dakahlia has 1
    make_property(title="Cairo 1", city="Cairo", property_type="apartment", draft=False)
    make_property(title="Cairo 2", city="Cairo", property_type="apartment", draft=False)
    make_property(title="Cairo 3", city="Cairo", property_type="villa", draft=False)
    make_property(title="Dakahlia 1", city="Dakahlia", property_type="apartment", draft=False)

    r = owner.post("/api/corechat/query", {"query": "أنهي محافظة فيها أكبر عدد عقارات؟"})
    assert r.status_code == 200
    data = r.json
    assert data["status"] == "success"
    assert data["summary"]["top_governorate"] == "Cairo"
    assert data["summary"]["property_count"] == 3


def test_property_distribution_across_governorates(owner, make_property):
    make_property(title="P1", city="Cairo", draft=False)
    make_property(title="P2", city="Cairo", draft=False)
    make_property(title="P3", city="Dakahlia", draft=False)

    r = owner.post("/api/corechat/query", {"query": "ايه توزيع العقارات على المحافظات؟"})
    assert r.status_code == 200
    data = r.json
    assert data["status"] == "success"
    assert data["summary"]["total_inventory"] == 3
    breakdown = data["breakdown"]
    cairo_stat = next(b for b in breakdown if b["governorate"] == "Cairo")
    assert cairo_stat["property_count"] == 2
    assert cairo_stat["percentage"] == pytest.approx(66.7, 0.5)


def test_average_and_max_property_price(owner, make_property):
    # Prices: 2M, 4M, 6M -> Avg: 4M, Max: 6M
    make_property(title="P1", price=2000000, draft=False)
    make_property(title="P2", price=4000000, draft=False)
    make_property(title="P3", price=6000000, draft=False)

    # Average
    r1 = owner.post("/api/corechat/query", {"query": "متوسط سعر العقارات عندنا كام؟"})
    assert r1.status_code == 200
    assert r1.json["summary"]["average_price"] == 4000000
    assert "4,000,000" in r1.json["headline"]

    # Maximum
    r2 = owner.post("/api/corechat/query", {"query": "اعلى سعر عقار"})
    assert r2.status_code == 200
    assert r2.json["summary"]["highest_price"] == 6000000


def test_properties_price_range_and_percentage(owner, make_property):
    make_property(title="Apt 1", price=1500000, property_type="apartment", draft=False)
    make_property(title="Apt 2", price=3000000, property_type="apartment", draft=False)
    make_property(title="Villa 1", price=4500000, property_type="villa", draft=False)
    make_property(title="Villa 2", price=8000000, property_type="villa", draft=False)

    # Between 2M and 5M: Apt 2 and Villa 1 (2 properties)
    r1 = owner.post("/api/corechat/query", {"query": "كام عقار بين 2 مليون و 5 مليون"})
    assert r1.status_code == 200
    assert r1.json["summary"]["qualifying_properties"] == 2

    # Percentage of inventory consisting of apartments: 2 of 4 (50%)
    r2 = owner.post("/api/corechat/query", {"query": "what percentage of inventory consists of apartments"})
    assert r2.status_code == 200
    assert r2.json["summary"]["percentage"] == 50.0


# =============================================================================
# 3. CUSTOMER DEMAND ANALYTICS TESTS (SECTIONS 3, 12)
# =============================================================================

def test_customer_demand_analytics(app, owner):
    with app.app_context():
        c1 = ClientContact(phone="201011111111", name="Client One")
        c2 = ClientContact(phone="201022222222", name="Client Two")
        c3 = ClientContact(phone="201033333333", name="Client Three")
        db.session.add_all([c1, c2, c3])
        db.session.flush()

        # Customer requirements
        r1 = CustomerRequirement(contact_id=c1.id, property_type="apartment", city="Mansoura", budget_max=3000000)
        r2 = CustomerRequirement(contact_id=c2.id, property_type="apartment", city="New Cairo", budget_max=7000000)
        r3 = CustomerRequirement(contact_id=c3.id, property_type="villa", city="New Cairo", budget_max=9000000)
        db.session.add_all([r1, r2, r3])
        db.session.commit()

    # How many looking for apartments: 2
    res1 = owner.post("/api/corechat/query", {"query": "كام عميل بيدوروا على شقق"})
    assert res1.status_code == 200
    assert res1.json["summary"]["matching_requirements"] == 2

    # How many with budget exceeding 5M: 2 (r2 and r3)
    res2 = owner.post("/api/corechat/query", {"query": "كام عميل ميزانيته فوق 5 مليون؟"})
    assert res2.status_code == 200
    assert res2.json["summary"]["matching_requirements"] == 2

    # Most demanded property type: apartment (2 requests)
    res3 = owner.post("/api/corechat/query", {"query": "ايه اكتر نوع عقار العملاء بيدوروا عليه؟"})
    assert res3.status_code == 200
    assert "Apartment" in res3.json["summary"]["top_property_type"]
    assert res3.json["summary"]["demand_count"] == 2


def test_unmet_demand_gap_analysis(app, owner, make_property):
    # Mansoura has 1 published property
    make_property(title="Mansoura flat", city="Dakahlia", address="المنصورة", draft=False)

    with app.app_context():
        c1 = ClientContact(phone="201055555555", name="Client A")
        c2 = ClientContact(phone="201066666666", name="Client B")
        db.session.add_all([c1, c2])
        db.session.flush()

        # 2 clients looking in Hurghada (where there is 0 available inventory!)
        r1 = CustomerRequirement(contact_id=c1.id, property_type="chalet", city="Hurghada", budget_max=4000000)
        r2 = CustomerRequirement(contact_id=c2.id, property_type="chalet", city="Hurghada", budget_max=5000000)
        db.session.add_all([r1, r2])
        db.session.commit()

    r = owner.post("/api/corechat/query", {"query": "ايه المناطق اللي الطلب عليها عالي والمخزون فيها قليل؟"})
    assert r.status_code == 200
    data = r.json
    assert data["status"] == "success"
    # Hurghada should have inventory deficit = 2
    hurghada = next(b for b in data["breakdown"] if "Hurghada" in b["location"])
    assert hurghada["inventory_deficit"] == 2
    assert hurghada["demand_count"] == 2
    assert hurghada["available_inventory"] == 0


# =============================================================================
# 4. AGENT & COMMUNICATION ANALYTICS TESTS (SECTIONS 3, 12)
# =============================================================================

def test_agent_with_most_pending_tasks(app, owner, make_agent):
    code_sara, _ = make_agent("sara_agent", "pass-123")
    code_ahmed, _ = make_agent("ahmed_agent", "pass-123")

    with app.app_context():
        u_sara = UserAccount.query.filter_by(account_code=code_sara).first()
        u_ahmed = UserAccount.query.filter_by(account_code=code_ahmed).first()

        # Ahmed has 2 open tasks, Sara has 1
        t1 = Task(account_id=u_ahmed.id, creator_code="A000", title="Follow up A1", status="open", priority="high")
        t2 = Task(account_id=u_ahmed.id, creator_code="A000", title="Follow up A2", status="open", priority="normal")
        t3 = Task(account_id=u_sara.id, creator_code="A000", title="Follow up S1", status="open", priority="low")
        db.session.add_all([t1, t2, t3])
        db.session.commit()

    r = owner.post("/api/corechat/query", {"query": "مين اكتر وكيل عنده مهام معلقة؟"})
    assert r.status_code == 200
    data = r.json
    assert data["status"] == "success"
    assert "Ahmed" in data["summary"]["top_agent"]
    assert data["summary"]["pending_tasks"] == 2


def test_communication_unanswered_conversations(app, owner):
    with app.app_context():
        contact = ClientContact(phone="201099998888", name="Awaiting Client")
        db.session.add(contact)
        db.session.flush()

        line = WhatsAppPhoneNumber(phone_number_id="meta_line_cc", display_number="+201099998888")
        db.session.add(line)
        db.session.flush()

        # Unanswered conversation with unread_count = 2
        conv = Conversation(contact_id=contact.id, number_id=line.id, unread_count=2)
        db.session.add(conv)
        db.session.commit()

    r = owner.post("/api/corechat/query", {"query": "كام محادثة مستنية رد بشري"})
    assert r.status_code == 200
    data = r.json
    assert data["status"] == "success"
    assert data["summary"]["unanswered_conversations"] >= 1
    assert "1" in data["headline"] or "conversations" in data["headline"]


def test_automated_replies_count(app, owner):
    with app.app_context():
        contact = ClientContact(phone="201077776666", name="Auto Client")
        db.session.add(contact)
        db.session.flush()

        line = WhatsAppPhoneNumber(phone_number_id="meta_line_auto", display_number="+201077776666")
        db.session.add(line)
        db.session.flush()

        conv = Conversation(contact_id=contact.id, number_id=line.id)
        db.session.add(conv)
        db.session.flush()

        m1 = Message(conversation_id=conv.id, direction="out", source="auto", provider_message_id="auto_1", body="Auto reply 1")
        m2 = Message(conversation_id=conv.id, direction="out", source="auto", provider_message_id="auto_2", body="Auto reply 2")
        db.session.add_all([m1, m2])
        db.session.commit()

    r = owner.post("/api/corechat/query", {"query": "كام رد الي تم ارساله"})
    assert r.status_code == 200
    data = r.json
    assert data["status"] == "success"
    assert data["summary"]["automated_replies"] == 2


# =============================================================================
# 5. NATURAL LANGUAGE ROBUSTNESS TESTS (SECTION 12)
# =============================================================================

def test_natural_language_robustness_english(owner, make_property):
    make_property(title="Alex Villa", city="Alexandria", property_type="villa", draft=False)
    make_property(title="Cairo Flat", city="Cairo", property_type="apartment", draft=False)

    # English query for distinct governorates
    r = owner.post("/api/corechat/query", {"query": "How many governorates currently have properties?"})
    assert r.status_code == 200
    data = r.json
    assert data["status"] == "success"
    assert data["summary"]["distinct_governorates"] == 2


def test_natural_language_robustness_typos(owner, make_property):
    # Typo: "الدقلهليه" -> Dakahlia
    make_property(title="Mansoura Apt", city="Dakahlia", property_type="apartment", draft=False)

    r = owner.post("/api/corechat/query", {"query": "هات لي شقق في الدقلهليه"})
    assert r.status_code == 200
    data = r.json
    assert data["status"] == "success"
    assert len(data["cards"]) >= 1


def test_agent_assigned_clients_and_response_time_and_ai_source_count(app, owner, make_agent):
    from datetime import datetime, timedelta, timezone

    code_fast, _ = make_agent("fast_agent", "pass-123")
    code_slow, _ = make_agent("slow_agent", "pass-123")

    with app.app_context():
        u_fast = UserAccount.query.filter_by(account_code=code_fast).first()
        u_slow = UserAccount.query.filter_by(account_code=code_slow).first()

        c1 = ClientContact(phone="201012340001", name="Client Fast")
        c2 = ClientContact(phone="201012340002", name="Client Slow")
        line = WhatsAppPhoneNumber(phone_number_id="meta_line_perf", display_number="+201012340000")
        db.session.add_all([c1, c2, line])
        db.session.flush()

        conv1 = Conversation(contact_id=c1.id, number_id=line.id, assigned_account_id=u_fast.id)
        conv2 = Conversation(contact_id=c2.id, number_id=line.id, assigned_account_id=u_slow.id)
        db.session.add_all([conv1, conv2])
        db.session.flush()

        t0 = datetime.now(timezone.utc) - timedelta(hours=1)
        # Fast agent responds in 2 minutes using AI ("ai" source); slow agent responds in 20 minutes
        db.session.add_all([
            Message(conversation_id=conv1.id, direction="in", source="customer", provider_message_id="in_f1", body="Hi", timestamp=t0),
            Message(conversation_id=conv1.id, direction="out", source="ai", provider_message_id="out_f1", body="Hello!", timestamp=t0 + timedelta(minutes=2)),
            Message(conversation_id=conv2.id, direction="in", source="customer", provider_message_id="in_s1", body="Hi", timestamp=t0),
            Message(conversation_id=conv2.id, direction="out", source="manual", provider_message_id="out_s1", body="Hello", timestamp=t0 + timedelta(minutes=20)),
        ])
        db.session.commit()

    # 1. Assigned clients per agent ("كام عميل مسند لكل وكيل")
    r_assign = owner.post("/api/corechat/query", {"query": "كام عميل مسند لكل وكيل"})
    assert r_assign.status_code == 200
    assert r_assign.json["status"] == "success"
    by_code = {b["account_code"]: b["assigned_clients"] for b in r_assign.json["breakdown"]}
    assert by_code[code_fast] == 1
    assert by_code[code_slow] == 1

    # 2. Fastest response time ("مين اسرع وكيل في الرد؟")
    r_rt = owner.post("/api/corechat/query", {"query": "مين اسرع وكيل في الرد؟"})
    assert r_rt.status_code == 200
    assert r_rt.json["status"] == "success"
    rt_by_code = {b["account_code"]: b["avg_response_minutes"] for b in r_rt.json["breakdown"]}
    assert rt_by_code[code_fast] == 2.0
    assert rt_by_code[code_slow] == 20.0

    # 3. Automated replies count includes source="ai"
    r_auto = owner.post("/api/corechat/query", {"query": "كام رد الي تم ارساله"})
    assert r_auto.status_code == 200
    assert r_auto.json["summary"]["automated_replies"] >= 1


def test_ai_search_commercial_terms_and_unverified_numbers(app, owner, make_property):
    from app import ai
    from app.ai_parser import Fields

    make_property(
        title="New Cairo Installment Apt",
        city="Cairo",
        address="New Cairo",
        property_type="apartment",
        price=4000000,
        down_payment=400000,
        installments_years=8,
        delivery_year="2027",
        draft=False,
    )
    make_property(
        title="New Cairo Cash Only Apt",
        city="Cairo",
        address="New Cairo",
        property_type="apartment",
        price=4000000,
        down_payment=2000000,
        installments_years=2,
        delivery_year="2029",
        draft=False,
    )

    with app.app_context():
        owner_acc = UserAccount.query.filter_by(role="owner").first()
        f = Fields(
            property_type="apartment",
            address="New Cairo",
            down_payment=500000,
            installments_years=7,
            delivery_year="2027",
        )
        matches = ai.search(owner_acc, f, limit=5)
        assert len(matches) == 1
        assert matches[0]["title"] == "New Cairo Installment Apt"

        # Verified commercial numbers (down_payment=400000, installments_years=8, delivery_year=2027) must be allowed
        reply = "الوحدة متاحة بسعر 4,000,000 ومقدم 400,000 وتقسيط 8 سنوات واستلام 2027."
        assert ai.unverified_numbers(reply, matches, "عايز شقة في التجمع") == []
