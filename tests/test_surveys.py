import uuid
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DatabaseError

from app import surveys
from app.extensions import db
from app.models import (
    Area,
    ClientContact,
    Conversation,
    SurveyFieldCode,
    SurveyOptOut,
    SurveyResponse,
    SurveySend,
    SurveyTenant,
    UserAccount,
    Viewing,
    WhatsAppPhoneNumber,
)


CAIRO_TZ = ZoneInfo("Africa/Cairo")


def _seed_tenant_and_agent(owner, make_agent, *, brand_color="#125B50", name="وكالة النيل العقارية"):
    code, _pw = make_agent(username="tariq", password="tariq-pass-1")
    surveys.ensure_registry_seeded()
    tenant = surveys.get_or_create_default_tenant()
    tenant.name = name
    tenant.brand_color = brand_color
    tenant.surveys_enabled = True
    tenant.working_hours_start = "10:00"
    tenant.working_hours_end = "19:00"
    tenant.hourly_send_limit = 50
    tenant.holidays = []
    acc = UserAccount.query.filter_by(account_code=code).first()
    num = WhatsAppPhoneNumber(
        phone_number_id=f"pn_{code}",
        display_number="+201000000001",
        agent_id=acc.id,
        active=True,
    )
    db.session.add(num)
    db.session.commit()
    return tenant, acc, num


def _make_conv_and_client(acc, num, *, phone="201099887766", last_msg_at=None, name="أحمد مشتري"):
    last_msg_at = last_msg_at or (datetime.now(timezone.utc) - timedelta(hours=30))
    contact = ClientContact(
        name=name,
        phone=phone,
        primary_agent_id=acc.id,
    )
    db.session.add(contact)
    db.session.flush()
    conv = Conversation(
        contact_id=contact.id,
        number_id=num.id,
        assigned_account_id=acc.id,
        last_message_at=last_msg_at,
        last_inbound_at=last_msg_at,
    )
    db.session.add(conv)
    db.session.commit()
    return contact, conv


def _issue_live_send(tenant, acc, *, survey_type="S1", phone="201011223344", conv_id=None, viewing_id=None):
    now = datetime.now(timezone.utc)
    buyer_hash = surveys.compute_buyer_hash(tenant.id, phone)
    send = SurveySend(
        id=str(uuid.uuid4()),
        tenant_id=tenant.id,
        type=survey_type,
        conversation_id=conv_id,
        viewing_id=viewing_id,
        agent_id=acc.id,
        buyer_hash=buyer_hash,
        trigger_at=now,
        scheduled_at=now,
        sent_at=now,
        status="sent",
        expires_at=now + timedelta(days=7),
    )
    db.session.add(send)
    db.session.flush()
    token = surveys.issue_token_for_send(send)
    db.session.commit()
    return send, token


def test_field_codes_immutable_trigger(app):
    with app.app_context():
        surveys.ensure_registry_seeded()
        db.session.commit()
        assert SurveyFieldCode.query.count() >= 45
        assert Area.query.count() >= 10

        # Deleting a registered field code must fail at the DB trigger level
        with pytest.raises(DatabaseError):
            db.session.execute(text("DELETE FROM survey_field_codes WHERE code = 'GOOD_RESPONSE_SPEED'"))
            db.session.commit()
        db.session.rollback()

        # Renaming a registered field code must also fail
        with pytest.raises(DatabaseError):
            db.session.execute(
                text("UPDATE survey_field_codes SET code = 'RENAMED_CODE' WHERE code = 'GOOD_RESPONSE_SPEED'")
            )
            db.session.commit()
        db.session.rollback()


def test_public_survey_shell_theme_privacy_and_config(app, anon, owner, make_agent):
    with app.app_context():
        tenant, acc, _num = _seed_tenant_and_agent(owner, make_agent, brand_color="#0D6E6E")
        _send, token = _issue_live_send(tenant, acc, survey_type="S1")

    # Public shell renders Arabic RTL page with footer and privacy link
    r = anon.get(f"/s/{token}")
    assert r.status_code == 200
    html = r.get_data(as_text=True)
    assert 'dir="rtl"' in html
    assert 'lang="ar"' in html
    assert "مدعوم من بسيطكس · يتم جمع بيانات التقييم لتحسين الخدمة" in html
    assert "/s/privacy" in html
    assert f"/s/{token}/theme.css" in html

    # CSP-safe per-agency theme stylesheet
    css = anon.get(f"/s/{token}/theme.css")
    assert css.status_code == 200
    assert "text/css" in css.content_type
    assert "#0D6E6E" in css.get_data(as_text=True)

    # Privacy placeholder page
    priv = anon.get("/s/privacy")
    assert priv.status_code == 200
    assert "سياسة الخصوصية" in priv.get_data(as_text=True)

    # Invalid token returns 404 on API
    assert anon.get("/api/public/surveys/not-a-valid-token").status_code == 404

    # Config endpoint requires staff
    assert anon.get("/api/dev/surveys/config").status_code == 401
    cfg = owner.get("/api/dev/surveys/config")
    assert cfg.status_code == 200
    assert cfg.json["tenant"]["brand_color"] == "#0D6E6E"

    upd = owner.put("/api/dev/surveys/config", {
        "name": "وكالة المعادي",
        "brand_color": "#1A4D2E",
        "hourly_send_limit": 25,
        "holidays": ["2026-07-23"],
    })
    assert upd.status_code == 200
    assert upd.json["tenant"]["name"] == "وكالة المعادي"
    assert upd.json["tenant"]["brand_color"] == "#1A4D2E"
    assert upd.json["tenant"]["hourly_send_limit"] == 25
    assert upd.json["tenant"]["holidays"] == ["2026-07-23"]


def test_s1_first_tap_save_and_single_use_submit(app, anon, owner, make_agent):
    with app.app_context():
        tenant, acc, _num = _seed_tenant_and_agent(owner, make_agent)
        send, token = _issue_live_send(tenant, acc, survey_type="S1")
        send_id = send.id
        acc_id = acc.id

    # Fetch payload
    res = anon.get(f"/api/public/surveys/{token}")
    assert res.status_code == 200
    body = res.json
    assert body["survey_type"] == "S1"
    assert body["tenant"]["name"] == "وكالة النيل العقارية"
    assert len(body["codes"]["s1_pos"]) == 6
    assert len(body["codes"]["s1_neg"]) == 7

    # 1) First-tap star rating persists immediately even before submit (no CSRF needed)
    tap = anon.post(f"/api/public/surveys/{token}/rating", {"rating": 5}, csrf=False)
    assert tap.status_code == 200
    assert tap.json["ok"] is True
    assert tap.json["rating"] == 5

    with app.app_context():
        s_row = db.session.get(SurveySend, send_id)
        resp_row = SurveyResponse.query.filter_by(send_id=send_id).first()
        assert s_row.status == "in_progress"
        assert resp_row is not None
        assert resp_row.rating == 5
        assert resp_row.agent_id == acc_id

    # 2) Reject note > 140 chars
    too_long = anon.post(f"/api/public/surveys/{token}/submit", {
        "rating": 5,
        "reason_codes": ["GOOD_RESPONSE_SPEED"],
        "note": "أ" * 141,
    }, csrf=False)
    assert too_long.status_code == 400

    # 3) Reject mismatched negative chip on 5-star rating
    mismatch = anon.post(f"/api/public/surveys/{token}/submit", {
        "rating": 5,
        "reason_codes": ["BAD_STAFF_ATTITUDE"],
    }, csrf=False)
    assert mismatch.status_code == 400

    # 4) Valid submit completes the survey
    sub = anon.post(f"/api/public/surveys/{token}/submit", {
        "rating": 5,
        "reason_codes": ["GOOD_RESPONSE_SPEED", "GOOD_PRICE_CLARITY"],
        "note": "تعامل ممتاز وسريع",
        "source_channel": "SRC_FACEBOOK",
    }, csrf=False)
    assert sub.status_code == 200
    assert sub.json["ok"] is True

    with app.app_context():
        s_row = db.session.get(SurveySend, send_id)
        resp_row = SurveyResponse.query.filter_by(send_id=send_id).first()
        assert s_row.status == "completed"
        assert resp_row.reason_codes == ["GOOD_RESPONSE_SPEED", "GOOD_PRICE_CLARITY"]
        assert resp_row.source_channel == "SRC_FACEBOOK"
        assert resp_row.note == "تعامل ممتاز وسريع"

    # 5) Single-use: second submit and rating tap are rejected
    assert anon.post(f"/api/public/surveys/{token}/submit", {"rating": 4}, csrf=False).status_code == 409
    assert anon.post(f"/api/public/surveys/{token}/rating", {"rating": 3}, csrf=False).status_code == 409


def test_s2_and_s3_flows(app, anon, owner, make_agent):
    with app.app_context():
        tenant, acc, _num = _seed_tenant_and_agent(owner, make_agent)
        area = Area.query.first()
        assert area is not None
        area_id = area.id

        s2_searching, tok_s2_search = _issue_live_send(tenant, acc, survey_type="S2", phone="201022334455")
        s2_elsewhere, tok_s2_else = _issue_live_send(tenant, acc, survey_type="S2", phone="201022334456")
        s2_us, tok_s2_us = _issue_live_send(tenant, acc, survey_type="S2", phone="201022334457")
        s3_send, tok_s3 = _issue_live_send(tenant, acc, survey_type="S3", phone="201022334458")
        s2_search_id, s2_else_id, s2_us_id, s3_id = s2_searching.id, s2_elsewhere.id, s2_us.id, s3_send.id

    # S2: Still searching with area_id + property_type + budget_band
    r1 = anon.post(f"/api/public/surveys/{tok_s2_search}/submit", {
        "found_status": "STILL_SEARCHING",
        "area_id": area_id,
        "property_type": "PROP_APARTMENT",
        "budget_band": "BUDGET_1M_2M",
    }, csrf=False)
    assert r1.status_code == 200
    with app.app_context():
        resp = SurveyResponse.query.filter_by(send_id=s2_search_id).first()
        assert resp.found_status == "STILL_SEARCHING"
        assert resp.area_id == area_id
        assert resp.property_type == "PROP_APARTMENT"
        assert resp.budget_band == "BUDGET_1M_2M"

    # S2: Found elsewhere with reason chip
    r2 = anon.post(f"/api/public/surveys/{tok_s2_else}/submit", {
        "found_status": "FOUND_ELSEWHERE",
        "reason_codes": ["ELSEWHERE_BETTER_PRICE"],
    }, csrf=False)
    assert r2.status_code == 200
    with app.app_context():
        resp = SurveyResponse.query.filter_by(send_id=s2_else_id).first()
        assert resp.found_status == "FOUND_ELSEWHERE"
        assert resp.reason_codes == ["ELSEWHERE_BETTER_PRICE"]

    # S2: Found with us (direct submit)
    r3 = anon.post(f"/api/public/surveys/{tok_s2_us}/submit", {
        "found_status": "FOUND_WITH_US",
    }, csrf=False)
    assert r3.status_code == 200
    with app.app_context():
        resp = SurveyResponse.query.filter_by(send_id=s2_us_id).first()
        assert resp.found_status == "FOUND_WITH_US"

    # S3: Viewing survey (first-tap rating + match + price + not suitable + fit reasons + negative chip)
    assert anon.post(f"/api/public/surveys/{tok_s3}/rating", {"rating": 2}, csrf=False).status_code == 200
    r4 = anon.post(f"/api/public/surveys/{tok_s3}/submit", {
        "rating": 2,
        "match_with_description": "MATCH_BIG_DIFF",
        "price_opinion": "PRICE_ABOVE_EXPECTED",
        "next_step": "NEXT_NOT_SUITABLE",
        "not_fit_reasons": ["NOT_FIT_PRICE", "NOT_FIT_LOCATION"],
        "reason_codes": ["BAD_PRICE_MISMATCH"],
    }, csrf=False)
    assert r4.status_code == 200
    with app.app_context():
        resp = SurveyResponse.query.filter_by(send_id=s3_id).first()
        assert resp.rating == 2
        assert resp.match_with_description == "MATCH_BIG_DIFF"
        assert resp.price_opinion == "PRICE_ABOVE_EXPECTED"
        assert resp.next_step == "NEXT_NOT_SUITABLE"
        assert set(resp.reason_codes) == {"BAD_PRICE_MISMATCH", "NOT_FIT_PRICE", "NOT_FIT_LOCATION"}


def test_expired_token_rejected(app, anon, owner, make_agent):
    with app.app_context():
        tenant, acc, _num = _seed_tenant_and_agent(owner, make_agent)
        send, token = _issue_live_send(tenant, acc, survey_type="S3")
        send.expires_at = datetime.now(timezone.utc) - timedelta(minutes=5)
        db.session.commit()

    r = anon.get(f"/api/public/surveys/{token}")
    assert r.status_code == 200
    assert r.json["state"] == "expired"
    r_sub = anon.post(f"/api/public/surveys/{token}/submit", {"rating": 5}, csrf=False)
    assert r_sub.status_code == 410


def test_working_hours_skips_friday_and_holidays(app, owner, make_agent):
    with app.app_context():
        tenant, _acc, _num = _seed_tenant_and_agent(owner, make_agent)
        tenant.holidays = ["2026-06-06"]  # Saturday holiday
        db.session.commit()

        # Friday 2026-06-05 11:00 Cairo -> must skip Friday AND Saturday holiday -> land on Sunday 2026-06-07
        friday_cairo = datetime(2026, 6, 5, 11, 0, tzinfo=CAIRO_TZ).astimezone(timezone.utc)
        picked_utc = surveys.pick_random_working_time_utc(friday_cairo, tenant, morning_only=False)
        picked_cairo = picked_utc.astimezone(CAIRO_TZ)
        assert picked_cairo.weekday() != 4  # not Friday
        assert picked_cairo.strftime("%Y-%m-%d") == "2026-06-07"
        assert 10 <= picked_cairo.hour < 19


def test_scheduler_s1_bidirectional_cancel_cooldown_and_stop(app, owner, make_agent, monkeypatch):
    sent_messages = []

    def fake_send_message(actor, conv, *, text="", source="manual", idempotency_key=None, extra_payload=None, **kw):
        sent_messages.append({
            "conv_id": conv.id,
            "body": text,
            "source": source,
            "extra": extra_payload,
        })
        return None

    monkeypatch.setattr("app.messaging.send_message", fake_send_message)

    with app.app_context():
        tenant, acc, num = _seed_tenant_and_agent(owner, make_agent)
        # Wednesday 12:00 Cairo -> inside working hours
        now_cairo = datetime(2026, 6, 10, 12, 0, tzinfo=CAIRO_TZ)
        now_utc = now_cairo.astimezone(timezone.utc)

        _contact, conv = _make_conv_and_client(
            acc, num, phone="201055551111", last_msg_at=now_utc - timedelta(hours=25)
        )

        # 1) Schedule S1 after 24h inactivity
        surveys.process_survey_schedules(now=now_utc)
        s1 = SurveySend.query.filter_by(type="S1", conversation_id=conv.id).first()
        assert s1 is not None
        assert s1.status in ("scheduled", "sent")

        # Force scheduled in future to test bidirectional cancel on outbound message
        s1.status = "scheduled"
        s1.scheduled_at = now_utc + timedelta(hours=2)
        db.session.commit()

        # Agent sends a message -> cancels scheduled S1
        surveys.on_conversation_message(conv, _contact, "أهلاً بحضرتك", direction="out", source="manual")
        db.session.commit()
        db.session.refresh(s1)
        assert s1.status == "cancelled"

        # 2) Schedule again after another 25h silence and dispatch
        conv.last_message_at = now_utc - timedelta(hours=25)
        db.session.commit()
        surveys.process_survey_schedules(now=now_utc)
        s1_new = SurveySend.query.filter_by(type="S1", conversation_id=conv.id, status="scheduled").first()
        if s1_new:
            s1_new.scheduled_at = now_utc - timedelta(minutes=1)
            db.session.commit()
            surveys.process_survey_schedules(now=now_utc)
        sent_s1 = SurveySend.query.filter_by(type="S1", conversation_id=conv.id, status="sent").first()
        assert sent_s1 is not None
        assert len(sent_messages) >= 1
        assert "لإيقاف هذه الرسائل ردّ بكلمة: إيقاف" in sent_messages[-1]["body"]
        assert "/s/" in sent_messages[-1]["body"]

        # Verify no raw phone number is stored in survey_sends
        assert "201055551111" not in (sent_s1.buyer_hash or "")
        assert "201055551111" not in (sent_s1.token_hash or "")

        # 3) 30-day cooldown: another conversation for the same buyer within 30 days does not create S1
        num2 = WhatsAppPhoneNumber(phone_number_id="pn_other", display_number="+201000000002", active=True)
        db.session.add(num2)
        db.session.flush()
        conv2 = Conversation(
            contact_id=conv.contact_id,
            number_id=num2.id,
            assigned_account_id=acc.id,
            last_message_at=now_utc - timedelta(hours=26),
        )
        db.session.add(conv2)
        db.session.commit()
        surveys.process_survey_schedules(now=now_utc + timedelta(days=5))
        assert SurveySend.query.filter_by(type="S1", conversation_id=conv2.id).count() == 0

        # 4) STOP opt-out cancels pending sends and blocks future ones
        _c_stop, conv_stop = _make_conv_and_client(
            acc, num, phone="201055552222", last_msg_at=now_utc - timedelta(hours=30)
        )
        surveys.on_conversation_message(conv_stop, _c_stop, "إيقاف", direction="in", source="webhook")
        db.session.commit()
        bhash = surveys.compute_buyer_hash(tenant.id, "201055552222")
        assert SurveyOptOut.query.filter_by(tenant_id=tenant.id, buyer_hash=bhash).count() == 1
        surveys.process_survey_schedules(now=now_utc)
        assert SurveySend.query.filter_by(conversation_id=conv_stop.id).count() == 0


def test_scheduler_s3_fires_non_cancelled_even_outside_working_hours(app, owner, make_agent, monkeypatch):
    sent_messages = []

    def fake_send_message(actor, conv, *, text="", source="manual", idempotency_key=None, extra_payload=None, **kw):
        sent_messages.append({"conv_id": conv.id, "body": text, "source": source, "extra": extra_payload})
        return None

    monkeypatch.setattr("app.messaging.send_message", fake_send_message)

    with app.app_context():
        _tenant, acc, num = _seed_tenant_and_agent(owner, make_agent)
        # Friday 23:30 Cairo (non-working day AND late night!)
        friday_night_utc = datetime(2026, 6, 5, 23, 30, tzinfo=CAIRO_TZ).astimezone(timezone.utc)

        c1, _conv1 = _make_conv_and_client(acc, num, phone="201066661111", last_msg_at=friday_night_utc - timedelta(hours=1))
        c2, _conv2 = _make_conv_and_client(acc, num, phone="201066662222", last_msg_at=friday_night_utc - timedelta(hours=1))
        c3, _conv3 = _make_conv_and_client(acc, num, phone="201066663333", last_msg_at=friday_night_utc - timedelta(hours=1))

        # Scheduled viewing (not marked done, not cancelled) 2.5h ago -> MUST fire S3 even on Friday night
        v_sched = Viewing(
            client_id=c1.id, agent_id=acc.id, scheduled_at=friday_night_utc - timedelta(hours=2, minutes=30), status="scheduled"
        )
        # Done viewing 2.5h ago -> MUST fire S3 even on Friday night
        v_done = Viewing(
            client_id=c2.id, agent_id=acc.id, scheduled_at=friday_night_utc - timedelta(hours=2, minutes=30), status="done"
        )
        # Cancelled viewing 2.5h ago -> MUST NOT fire S3
        v_cancel = Viewing(
            client_id=c3.id, agent_id=acc.id, scheduled_at=friday_night_utc - timedelta(hours=2, minutes=30), status="cancelled"
        )
        db.session.add_all([v_sched, v_done, v_cancel])
        db.session.commit()

        surveys.process_survey_schedules(now=friday_night_utc)

        s3_sched = SurveySend.query.filter_by(type="S3", viewing_id=v_sched.id).first()
        s3_done = SurveySend.query.filter_by(type="S3", viewing_id=v_done.id).first()
        s3_cancel = SurveySend.query.filter_by(type="S3", viewing_id=v_cancel.id).first()

        assert s3_sched is not None and s3_sched.status == "sent"
        assert s3_done is not None and s3_done.status == "sent"
        assert s3_cancel is None
        assert len(sent_messages) == 2
        assert all("قيّم معاينتك مع" in m["body"] for m in sent_messages)
        assert all(m["extra"] == {"bypass_quiet_hours": True} for m in sent_messages)


def test_scheduler_s2_skips_staff_complaint_and_fires_otherwise(app, owner, make_agent, monkeypatch):
    monkeypatch.setattr("app.messaging.send_message", lambda *a, **kw: None)

    with app.app_context():
        tenant, acc, num = _seed_tenant_and_agent(owner, make_agent)
        now_utc = datetime(2026, 6, 20, 10, 0, tzinfo=CAIRO_TZ).astimezone(timezone.utc)
        ten_days_ago = now_utc - timedelta(days=10, hours=1)

        _c_ok, conv_ok = _make_conv_and_client(acc, num, phone="201077771111", last_msg_at=ten_days_ago)
        _c_bad, conv_bad = _make_conv_and_client(acc, num, phone="201077772222", last_msg_at=ten_days_ago)

        s1_ok = SurveySend(
            id=str(uuid.uuid4()), tenant_id=tenant.id, type="S1", conversation_id=conv_ok.id,
            agent_id=acc.id, buyer_hash=surveys.compute_buyer_hash(tenant.id, "201077771111"),
            trigger_at=ten_days_ago, scheduled_at=ten_days_ago, sent_at=ten_days_ago, status="completed",
            expires_at=ten_days_ago + timedelta(days=7),
        )
        s1_bad = SurveySend(
            id=str(uuid.uuid4()), tenant_id=tenant.id, type="S1", conversation_id=conv_bad.id,
            agent_id=acc.id, buyer_hash=surveys.compute_buyer_hash(tenant.id, "201077772222"),
            trigger_at=ten_days_ago, scheduled_at=ten_days_ago, sent_at=ten_days_ago, status="completed",
            expires_at=ten_days_ago + timedelta(days=7),
        )
        db.session.add_all([s1_ok, s1_bad])
        db.session.flush()
        db.session.add(SurveyResponse(
            tenant_id=tenant.id, send_id=s1_ok.id, agent_id=acc.id,
            buyer_hash=s1_ok.buyer_hash, rating=5, reason_codes=["GOOD_RESPONSE_SPEED"],
        ))
        db.session.add(SurveyResponse(
            tenant_id=tenant.id, send_id=s1_bad.id, agent_id=acc.id,
            buyer_hash=s1_bad.buyer_hash, rating=1, reason_codes=["BAD_STAFF_ATTITUDE"],
        ))
        db.session.commit()

        surveys.process_survey_schedules(now=now_utc)

        s2_ok = SurveySend.query.filter_by(type="S2", parent_send_id=s1_ok.id).first()
        s2_bad = SurveySend.query.filter_by(type="S2", parent_send_id=s1_bad.id).first()
        assert s2_ok is not None and s2_ok.status in ("scheduled", "sent")
        assert s2_bad is not None and s2_bad.status == "skipped" and s2_bad.error == "staff_complaint_in_s1"


def test_tenant_isolation(app):
    with app.app_context():
        t1 = SurveyTenant(slug="agency-a", name="وكالة أ", brand_color="#111111")
        t2 = SurveyTenant(slug="agency-b", name="وكالة ب", brand_color="#222222")
        db.session.add_all([t1, t2])
        db.session.commit()

        h1 = surveys.compute_buyer_hash(t1.id, "201088889999")
        h2 = surveys.compute_buyer_hash(t2.id, "201088889999")
        assert h1 != h2


def test_agent_rating_card_threshold_and_90d_window(app, owner, make_agent):
    with app.app_context():
        tenant, acc, _num = _seed_tenant_and_agent(owner, make_agent)
        code = acc.account_code
        tenant_id = tenant.id
        acc_id = acc.id
        now = datetime.now(timezone.utc)

        # Add 4 recent ratings + 1 old rating (100 days ago -> excluded from 90d window)
        for i, (rating, days_ago) in enumerate([(5, 1), (4, 2), (5, 3), (4, 4), (1, 100)]):
            s = SurveySend(
                id=str(uuid.uuid4()), tenant_id=tenant_id, type="S1", agent_id=acc_id,
                buyer_hash=surveys.compute_buyer_hash(tenant_id, f"20109990000{i}"),
                trigger_at=now - timedelta(days=days_ago),
                scheduled_at=now - timedelta(days=days_ago),
                sent_at=now - timedelta(days=days_ago),
                status="completed",
                expires_at=now + timedelta(days=7),
            )
            db.session.add(s)
            db.session.flush()
            db.session.add(SurveyResponse(
                tenant_id=tenant_id, send_id=s.id, agent_id=acc_id,
                buyer_hash=s.buyer_hash, rating=rating,
                note="private buyer note should never leak",
                answered_at=now - timedelta(days=days_ago),
            ))
        db.session.commit()

    # With only 4 responses in 90d -> score MUST be hidden
    ov = owner.get("/api/agents/overview")
    assert ov.status_code == 200
    ag_row = next(a for a in ov.json["agents"] if a["account"]["code"] == code)
    assert ag_row["survey_rating"]["response_count"] == 4
    assert ag_row["survey_rating"]["avg_rating"] is None
    assert ag_row["survey_rating"]["hidden_below_threshold"] is True
    assert "private buyer note" not in ov.get_data(as_text=True)

    det = owner.get(f"/api/agents/{code}")
    assert det.status_code == 200
    assert det.json["survey_rating"]["response_count"] == 4
    assert det.json["survey_rating"]["avg_rating"] is None
    assert det.json["survey_rating"]["hidden_below_threshold"] is True
    assert "private buyer note" not in det.get_data(as_text=True)

    # Add 5th recent rating (5 stars -> average of [5,4,5,4,5] = 4.6)
    with app.app_context():
        s5 = SurveySend(
            id=str(uuid.uuid4()), tenant_id=tenant_id, type="S3", agent_id=acc_id,
            buyer_hash=surveys.compute_buyer_hash(tenant_id, "201099900099"),
            trigger_at=now, scheduled_at=now, sent_at=now, status="completed",
            expires_at=now + timedelta(days=3),
        )
        db.session.add(s5)
        db.session.flush()
        db.session.add(SurveyResponse(
            tenant_id=tenant_id, send_id=s5.id, agent_id=acc_id,
            buyer_hash=s5.buyer_hash, rating=5, answered_at=now,
        ))
        db.session.commit()

    det2 = owner.get(f"/api/agents/{code}")
    assert det2.status_code == 200
    assert det2.json["survey_rating"]["response_count"] == 5
    assert det2.json["survey_rating"]["avg_rating"] == 4.6
    assert det2.json["survey_rating"]["hidden_below_threshold"] is False


def test_s2_live_cascading_locations_suggestions_and_settings_permission(
    app, anon, owner, make_agent, agent_client, make_property
):
    # Create 4 published properties across locations & types (plus 1 draft that must NEVER appear)
    make_property(
        title="شقة مميزة في سموحة",
        city="Alexandria",
        address="Sidi Gaber - Smouha",
        property_type="apartment",
        price=1500000,
        bedrooms=3,
        bathrooms=2,
        area=145,
        draft=False,
        internal_notes="TOP SECRET OWNER NOTE",
        contact_info="01099999999",
    )
    make_property(
        title="فيلا فاخرة بالشيخ زايد",
        city="Giza",
        address="Sheikh Zayed",
        property_type="villa",
        price=5500000,
        bedrooms=5,
        bathrooms=4,
        area=420,
        draft=False,
        internal_notes="SECRET VILLA NOTE",
    )
    make_property(
        title="شقة التجمع الخامس",
        city="Cairo",
        address="New Cairo - Fifth Settlement",
        property_type="apartment",
        price=2500000,
        bedrooms=3,
        bathrooms=2,
        area=180,
        draft=False,
    )
    make_property(
        title="محل تجاري المعادي",
        city="Cairo",
        address="Maadi",
        property_type="shop",
        price=1800000,
        area=65,
        draft=False,
    )
    make_property(
        title="مسودة لا يجب أن تظهر",
        city="Alexandria",
        property_type="apartment",
        price=1200000,
        draft=True,
    )

    with app.app_context():
        tenant, acc, _num = _seed_tenant_and_agent(owner, make_agent)
        _send, token = _issue_live_send(tenant, acc, survey_type="S2", phone="201033445566")

    # 1) Initial S2 payload exposes governorates + s2_live_suggestions_enabled=True
    p_res = anon.get(f"/api/public/surveys/{token}")
    assert p_res.status_code == 200
    assert p_res.json["s2_live_suggestions_enabled"] is True
    assert len(p_res.json["governorates"]) >= 5

    # 2) Live cascading locations: Governorate -> District -> Neighborhood
    g_res = anon.get(f"/api/public/surveys/{token}/locations")
    assert g_res.status_code == 200
    assert g_res.json["level"] == "governorates"
    alex = next(g for g in g_res.json["items"] if g["en"] == "Alexandria")

    d_res = anon.get(f"/api/public/surveys/{token}/locations?governorate={alex['en']}")
    assert d_res.status_code == 200
    assert d_res.json["level"] == "districts"
    assert len(d_res.json["items"]) >= 3
    first_dist = d_res.json["items"][0]["en"]

    n_res = anon.get(
        f"/api/public/surveys/{token}/locations?governorate={alex['en']}&district={first_dist}"
    )
    assert n_res.status_code == 200
    assert n_res.json["level"] == "neighborhoods"
    assert len(n_res.json["items"]) >= 1
    first_area_id = n_res.json["items"][0]["id"]

    # 3) Live suggestions return AT LEAST 3 published properties with exact match first & zero private fields
    s_res = anon.get(
        f"/api/public/surveys/{token}/suggestions?governorate=Alexandria&area_id={first_area_id}"
        f"&property_type=PROP_APARTMENT&budget_band=BUDGET_1M_2M"
    )
    assert s_res.status_code == 200
    s_body = s_res.json
    assert s_body["enabled"] is True
    assert len(s_body["items"]) >= 3
    assert s_body["items"][0]["title"] == "شقة مميزة في سموحة"
    raw_text = s_res.get_data(as_text=True)
    assert "TOP SECRET OWNER NOTE" not in raw_text
    assert "01099999999" not in raw_text
    assert "مسودة لا يجب أن تظهر" not in raw_text

    # 4) Permission gating on Settings toggle (/api/surveys/settings)
    assert anon.get("/api/surveys/settings").status_code == 401

    no_perm_client, _ = agent_client(username="no_survey_perm", permissions=())
    assert no_perm_client.get("/api/surveys/settings").status_code == 403
    assert no_perm_client.put("/api/surveys/settings", {"s2_live_suggestions_enabled": False}).status_code == 403

    perm_client, _ = agent_client(username="survey_mgr", permissions=("surveys.manage",))
    g_cfg = perm_client.get("/api/surveys/settings")
    assert g_cfg.status_code == 200
    assert g_cfg.json["s2_live_suggestions_enabled"] is True

    # Permitted user disables S2 live suggestions from Settings
    off_res = perm_client.put("/api/surveys/settings", {"s2_live_suggestions_enabled": False})
    assert off_res.status_code == 200
    assert off_res.json["s2_live_suggestions_enabled"] is False

    # Public payload and suggestions endpoint immediately respect disabled toggle
    p_off = anon.get(f"/api/public/surveys/{token}")
    assert p_off.status_code == 200
    assert p_off.json["s2_live_suggestions_enabled"] is False

    s_off = anon.get(f"/api/public/surveys/{token}/suggestions?governorate=Alexandria")
    assert s_off.status_code == 200
    assert s_off.json == {"enabled": False, "items": []}
