"""Tests for CoreChat local zero-token NLU upgrades:
1. Egyptian Arabic colloquial NLU, sorting, recency, and street/feature keywords.
2. Viewings (معاينات) domain support with RBAC scoping.
3. Multi-stage near-match relaxation & tailored suggestions.
"""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from app import clients_service
from app.extensions import db
from app.models import CentralProperty, ClientContact, UserAccount, Viewing

CAIRO = ZoneInfo("Africa/Cairo")


def test_corechat_sorting_and_colloquial_slang(owner, make_property):
    make_property(
        title="شقة صغيرة شارع الجيش بحري",
        city="Mansoura",
        property_type="apartment",
        price=1200000,
        area=95,
        bedrooms=2,
        bathrooms=2,
        floor="G",
        furnishing="furnished",
        draft=False,
    )
    make_property(
        title="شقة كبيرة جداً",
        city="Mansoura",
        property_type="apartment",
        price=4800000,
        area=240,
        bedrooms=4,
        bathrooms=3,
        floor="3",
        furnishing="unfurnished",
        draft=False,
    )

    # Most expensive sort
    r_exp = owner.post("/api/corechat/query", {"query": "أغلى شقق"})
    assert r_exp.status_code == 200
    assert r_exp.json["status"] == "success"
    assert r_exp.json["cards"][0]["title"] == "شقة كبيرة جداً"
    assert any("الأعلى سعراً" in f["label"] for f in r_exp.json["applied_filters"])

    # Largest area sort
    r_big = owner.post("/api/corechat/query", {"query": "أكبر شقة مساحة"})
    assert r_big.status_code == 200
    assert r_big.json["cards"][0]["title"] == "شقة كبيرة جداً"

    # Smallest area sort
    r_small = owner.post("/api/corechat/query", {"query": "أصغر شقة مساحة"})
    assert r_small.status_code == 200
    assert r_small.json["cards"][0]["title"] == "شقة صغيرة شارع الجيش بحري"

    # Colloquial Egyptian Arabic: اوضتين + دور ارضي + مفروشة + شارع الجيش
    r_col = owner.post("/api/corechat/query", {"query": "شقة اوضتين دور ارضي مفروشة في شارع الجيش"})
    assert r_col.status_code == 200
    assert r_col.json["status"] == "success"
    assert len(r_col.json["cards"]) == 1
    assert r_col.json["cards"][0]["title"] == "شقة صغيرة شارع الجيش بحري"

    # Bride/ready-to-move-in slang ("شقة عريس")
    r_bride = owner.post("/api/corechat/query", {"query": "شقة عريس حمامين بحري"})
    assert r_bride.status_code == 200
    assert r_bride.json["status"] == "success"
    assert any("شارع الجيش" in c["title"] for c in r_bride.json["cards"])


def test_corechat_viewings_search_and_rbac(app, owner, agent_client, make_property):
    prop = make_property(title="شقة معاينة", city="Mansoura", property_type="apartment", price=2000000, draft=False)
    agent_c, agent_code = agent_client(username="agent_vw_cc", password="agent-pass-1", permissions=["property.view_published"])

    with app.app_context():
        owner_u = UserAccount.query.filter_by(role="owner").first()
        agent_u = UserAccount.query.filter_by(account_code=agent_code).first()
        p_row = CentralProperty.query.filter_by(code=prop).first()

        c1 = ClientContact(phone="201001112233", name="أحمد سامي", primary_agent_id=owner_u.id)
        c2 = ClientContact(phone="201009998877", name="منى حسن", primary_agent_id=agent_u.id)
        db.session.add_all([c1, c2])
        db.session.flush()

        now_cairo = datetime.now(CAIRO)
        today_utc = now_cairo.replace(hour=15, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
        tmr_utc = (now_cairo + timedelta(days=1)).replace(hour=14, minute=0, second=0, microsecond=0).astimezone(timezone.utc)

        v_today = Viewing(
            client_id=c1.id,
            agent_id=owner_u.id,
            created_by=owner_u.id,
            property_id=p_row.id,
            scheduled_at=today_utc,
            status="scheduled",
        )
        v_tmr = Viewing(
            client_id=c2.id,
            agent_id=agent_u.id,
            created_by=agent_u.id,
            property_id=p_row.id,
            scheduled_at=tmr_utc,
            status="scheduled",
        )
        db.session.add_all([v_today, v_tmr])
        db.session.commit()

    # Owner asks for today's viewings
    r_today = owner.post("/api/corechat/query", {"query": "معاينات النهاردة"})
    assert r_today.status_code == 200
    assert r_today.json["domain"] == "viewings"
    assert r_today.json["status"] == "success"
    assert len(r_today.json["cards"]) == 1
    assert "أحمد سامي" in r_today.json["cards"][0]["title"]
    assert r_today.json["cards"][0]["card_type"] == "viewing"

    # Owner asks for tomorrow's viewings
    r_tmr = owner.post("/api/corechat/query", {"query": "معاينات بكرة"})
    assert r_tmr.status_code == 200
    assert r_tmr.json["domain"] == "viewings"
    assert len(r_tmr.json["cards"]) == 1
    assert "منى حسن" in r_tmr.json["cards"][0]["title"]

    # Agent only sees their own viewings (RBAC enforced)
    r_agent = agent_c.post("/api/corechat/query", {"query": "المعاينات الجاية"})
    assert r_agent.status_code == 200
    assert r_agent.json["domain"] == "viewings"
    titles = [c["title"] for c in r_agent.json["cards"]]
    assert any("منى حسن" in t for t in titles)
    assert not any("أحمد سامي" in t for t in titles)


def test_corechat_multistage_relaxation_and_tailored_suggestions(owner, make_property):
    make_property(
        title="شقة الدور التالت",
        city="Mansoura",
        property_type="apartment",
        price=2100000,
        area=140,
        bedrooms=3,
        floor="3",
        draft=False,
    )

    # Search for floor 5 (doesn't exist) -> should relax floor and return the 3rd-floor apartment with clear note
    r = owner.post("/api/corechat/query", {"query": "شقة دور خامس"})
    assert r.status_code == 200
    assert r.json["status"] == "success"
    assert len(r.json["cards"]) == 1
    assert "تخفيف شرط الدور" in r.json["reply_text"]
    assert any("الدور" in a for a in (r.json.get("applied_assumptions") or []))
    assert len(r.json["suggested_queries"]) >= 2

    # Search for 4 bedrooms (only 3 exists) -> should relax bedrooms to 3+
    r_beds = owner.post("/api/corechat/query", {"query": "شقة 4 اوض"})
    assert r_beds.status_code == 200
    assert r_beds.json["status"] == "success"
    assert len(r_beds.json["cards"]) == 1
    assert "3 غرف" in r_beds.json["reply_text"]


def test_corechat_finishing_and_suffix_price_area_comparators(app, owner, make_property):
    from app.models import CustomFieldDefinition

    with app.app_context():
        if not CustomFieldDefinition.query.filter_by(key="finishing").first():
            db.session.add(
                CustomFieldDefinition(
                    key="finishing",
                    label="التشطيب / Finishing",
                    data_type="select",
                    options=["على الطوب", "محارة", "نصف تشطيب", "3/4 تشطيب", "لوكس", "سوبر لوكس"],
                    active=True,
                )
            )
            db.session.commit()

    make_property(
        title="شقة سوبر لوكس 2 مليون",
        city="Mansoura",
        property_type="apartment",
        price=2000000,
        area=170,
        custom={"finishing": "سوبر لوكس"},
        draft=False,
    )
    make_property(
        title="شقة على الطوب 800 الف",
        city="Mansoura",
        property_type="apartment",
        price=800000,
        area=110,
        custom={"finishing": "على الطوب"},
        draft=False,
    )

    # Suffix min price: "مليون و اعلي" -> returns 2M only, NOT 800k
    r_min = owner.post("/api/corechat/query", {"query": "شقة مليون و اعلي"})
    assert r_min.status_code == 200
    assert [c["title"] for c in r_min.json["cards"]] == ["شقة سوبر لوكس 2 مليون"]

    # Suffix max price: "مليون و اقل" -> returns 800k only
    r_max = owner.post("/api/corechat/query", {"query": "شقة مليون و اقل"})
    assert r_max.status_code == 200
    assert [c["title"] for c in r_max.json["cards"]] == ["شقة على الطوب 800 الف"]

    # Suffix min area: "150 متر و اعلي" -> returns 170m2 only
    r_area = owner.post("/api/corechat/query", {"query": "شقة 150 متر و اعلي"})
    assert r_area.status_code == 200
    assert [c["title"] for c in r_area.json["cards"]] == ["شقة سوبر لوكس 2 مليون"]

    # Standalone "تشطيب" -> finished units ("سوبر لوكس")
    r_fin = owner.post("/api/corechat/query", {"query": "شقة تشطيب"})
    assert r_fin.status_code == 200
    assert [c["title"] for c in r_fin.json["cards"]] == ["شقة سوبر لوكس 2 مليون"]

    # "بدون تشطيب" / "مش متشطبة" -> matches "على الطوب"
    r_unfin = owner.post("/api/corechat/query", {"query": "شقة بدون تشطيب"})
    assert r_unfin.status_code == 200
    assert [c["title"] for c in r_unfin.json["cards"]] == ["شقة على الطوب 800 الف"]


def test_badroom_never_matches_badr_city_and_ranges_work(app, owner, make_property):
    make_property(
        title="بدروم المعادي",
        city="Cairo",
        address="المعادي",
        property_type="basement",
        price=1500000,
        area=130,
        floor="بدروم",
        draft=False,
    )
    make_property(
        title="شقة المعادي 130 متر",
        city="Cairo",
        address="المعادي",
        property_type="apartment",
        price=1500000,
        area=130,
        floor="ثاني",
        draft=False,
    )
    make_property(
        title="شقة كبيرة 300 متر",
        city="Cairo",
        address="التجمع",
        property_type="apartment",
        price=6000000,
        area=300,
        floor="ثاني",
        draft=False,
    )

    # "بدروم" must match basement and MUST NOT be interpreted as "Badr City"
    r_base = owner.post("/api/corechat/query", {"query": "بدروم"})
    assert r_base.status_code == 200
    applied_str = str(r_base.json.get("applied_filters", []))
    assert "Badr City" not in applied_str
    assert "مدينة بدر" not in applied_str
    assert [c["title"] for c in r_base.json["cards"]] == ["بدروم المعادي"]

    # Price range with Arabic connector "من 1 لحد 2 مليون"
    r_pr = owner.post("/api/corechat/query", {"query": "شقة من 1 لحد 2 مليون"})
    assert r_pr.status_code == 200
    assert [c["title"] for c in r_pr.json["cards"]] == ["شقة المعادي 130 متر"]

    # Area range "من 100 لحد 150 متر"
    r_ar = owner.post("/api/corechat/query", {"query": "شقة من 100 لحد 150 متر"})
    assert r_ar.status_code == 200
    assert [c["title"] for c in r_ar.json["cards"]] == ["شقة المعادي 130 متر"]


