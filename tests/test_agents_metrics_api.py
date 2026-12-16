"""Phase 2 tests: Agents metrics API, Cairo DST/week boundaries, latency, outages, response rate, best agent, and permissions."""
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from app import agents_metrics, permissions
from app.extensions import db
from app.models import (
    ClientContact,
    Conversation,
    Message,
    PropertyInquiry,
    SyncCheckpoint,
    SystemEvent,
    UserAccount,
    WhatsAppPhoneNumber,
)

CAIRO = ZoneInfo("Africa/Cairo")


def _seed_agent_line(agent_code: str, phone: str, *, tracking_started_at: datetime | None = None):
    acc = UserAccount.query.filter_by(account_code=agent_code).one()
    line = WhatsAppPhoneNumber(
        phone_number_id=f"pn-{agent_code}",
        display_number=phone,
        agent_id=acc.id,
        verified_at=tracking_started_at,
        active=True,
    )
    db.session.add(line)
    db.session.flush()
    if tracking_started_at is not None:
        db.session.add(SyncCheckpoint(
            line_id=line.id,
            agent_id=acc.id,
            session_name=f"inst_{agent_code}",
            tracking_started_at=tracking_started_at,
        ))
        db.session.flush()
    return acc, line


def _add_conv(line, agent, contact_phone: str, *, unread_count: int = 0):
    contact = ClientContact.query.filter_by(phone=contact_phone).first()
    if contact is None:
        contact = ClientContact(phone=contact_phone, name=f"Client {contact_phone[-4:]}")
        db.session.add(contact)
        db.session.flush()
    conv = Conversation(
        contact_id=contact.id,
        number_id=line.id,
        assigned_account_id=agent.id,
        unread_count=unread_count,
    )
    db.session.add(conv)
    db.session.flush()
    return contact, conv


def _add_msg(conv, direction: str, ts: datetime, body: str, pid: str, *, status: str = "received", msg_type: str = "text", agent_code: str | None = None):
    m = Message(
        conversation_id=conv.id,
        direction=direction,
        provider_message_id=pid,
        msg_type=msg_type,
        body=body,
        sender_phone="client" if direction == "in" else "agent",
        recipient_phone="agent" if direction == "in" else "client",
        timestamp=ts,
        status=status if direction == "in" else ("failed" if status == "failed" else "sent"),
        sent_by_code=agent_code if direction == "out" else None,
        meta={},
    )
    db.session.add(m)
    db.session.flush()
    return m


def test_agents_api_permissions_and_developer_defaults(app, anon, owner, dev, agent_client, make_agent):
    agent, agent_code = agent_client("agperm", "agperm-pass-1", permissions=[])

    # Unauthenticated -> 401
    assert anon.get("/api/agents/overview").status_code == 401
    assert anon.get(f"/api/agents/{agent_code}").status_code == 401

    # Unauthorized agent -> 403 on both routes, no response_rate leaked
    r1 = agent.get("/api/agents/overview")
    r2 = agent.get(f"/api/agents/{agent_code}")
    assert r1.status_code == 403 and "response_rate" not in r1.json
    assert r2.status_code == 403 and "response_rate" not in r2.json

    # Owner and Developer allowed by default
    assert owner.get("/api/agents/overview").status_code == 200
    assert owner.get(f"/api/agents/{agent_code}").status_code == 200
    assert dev.get("/api/agents/overview").status_code == 200
    assert dev.get(f"/api/agents/{agent_code}").status_code == 200
    assert "agents.view" in dev.get("/api/auth/me").json["user"]["permissions"]

    # Owner grants agents.view -> 200; revokes -> 403 immediately
    assert owner.patch(f"/api/accounts/{agent_code}", {"permissions": ["agents.view"]}).status_code == 200
    assert agent.get("/api/agents/overview").status_code == 200
    assert agent.get(f"/api/agents/{agent_code}").status_code == 200
    assert owner.patch(f"/api/accounts/{agent_code}", {"permissions": []}).status_code == 200
    assert agent.get("/api/agents/overview").status_code == 403

    # Developer can manage default-on for new accounts via /api/dev/permissions
    assert dev.call("PUT", "/api/dev/permissions", {"defaults": [*permissions.DEFAULT_ENABLED, "agents.view"]}).status_code == 200
    new_code, new_pw = make_agent("agdef", "agdef-pass-1")
    c_new = type(agent)(app)
    assert c_new.login("agdef", new_pw).status_code == 200
    assert c_new.get("/api/agents/overview").status_code == 200


def test_cairo_dst_week_start_and_midnight_bucketing(app, owner, make_agent):
    code, _ = make_agent("dstag", "dstag-pass-1")
    with app.app_context():
        acc, line = _seed_agent_line(code, "+201001111111", tracking_started_at=datetime(2026, 4, 1, tzinfo=timezone.utc))
        _, conv = _add_conv(line, acc, "201555000100")
        # Winter midnight check (2026-11-10 Cairo is UTC+2):
        # 21:59:59 UTC = 23:59:59 Cairo on Nov 10; 22:00:00 UTC = 00:00:00 Cairo on Nov 11
        _add_msg(conv, "in", datetime(2026, 11, 10, 21, 59, 59, tzinfo=timezone.utc), "Nov 10", "MID_1")
        _add_msg(conv, "in", datetime(2026, 11, 10, 22, 0, 0, tzinfo=timezone.utc), "Nov 11", "MID_2")
        db.session.commit()

        # DST spring-forward (2026-04-24 -> 23 hours) & fall-back (2026-10-29 -> 25 hours)
        spring = agents_metrics.get_agent_detail(acc, "today", anchor_date=date(2026, 4, 24), now_utc=datetime(2026, 11, 20, tzinfo=timezone.utc))
        fall = agents_metrics.get_agent_detail(acc, "today", anchor_date=date(2026, 10, 29), now_utc=datetime(2026, 11, 20, tzinfo=timezone.utc))
        assert len(spring["graph"]["buckets"]) == 23
        assert len(fall["graph"]["buckets"]) == 25

        # Week starts Saturday: 2026-11-13 is Friday -> Saturday 2026-11-07
        wk = agents_metrics.get_agent_detail(acc, "week", anchor_date=date(2026, 11, 13), now_utc=datetime(2026, 11, 20, tzinfo=timezone.utc))
        assert wk["start"] == "2026-11-07" and wk["end"] == "2026-11-13"
        by_day = {b["key"]: b["incoming"] for b in wk["graph"]["buckets"]}
        assert by_day["2026-11-10"] == 1
        assert by_day["2026-11-11"] == 1

        # Saturday anchor starts on itself
        sat_wk = agents_metrics.get_agent_detail(acc, "week", anchor_date=date(2026, 11, 14), now_utc=datetime(2026, 11, 20, tzinfo=timezone.utc))
        assert sat_wk["start"] == "2026-11-14"


def test_plain_elapsed_overnight_latency_pooled_median_and_agent_started_exclusion(app, make_agent):
    code_a, _ = make_agent("lat_a", "lat_a-pass-1")
    code_b, _ = make_agent("lat_b", "lat_b-pass-1")
    anchor_day = date(2026, 11, 15)
    t_start = datetime(2026, 11, 1, 0, 0, tzinfo=CAIRO).astimezone(timezone.utc)
    now_utc = datetime(2026, 11, 17, 12, 0, tzinfo=CAIRO).astimezone(timezone.utc)

    with app.app_context():
        acc_a, line_a = _seed_agent_line(code_a, "+201001111112", tracking_started_at=t_start)
        acc_b, line_b = _seed_agent_line(code_b, "+201001111113", tracking_started_at=t_start)

        # Agent A: 1 received conversation (60s reply) + 1 agent-started conversation (excluded!)
        _, conv_a1 = _add_conv(line_a, acc_a, "201555000201", unread_count=1)
        t_a1 = datetime(2026, 11, 15, 10, 0, tzinfo=CAIRO).astimezone(timezone.utc)
        _add_msg(conv_a1, "in", t_a1, "Hello", "LA_1")
        _add_msg(conv_a1, "out", t_a1 + timedelta(seconds=60), "Hi", "LA_2", agent_code=code_a)

        _, conv_a_started = _add_conv(line_a, acc_a, "201555000202")
        _add_msg(conv_a_started, "out", t_a1, "Outbound cold message", "LA_S1", agent_code=code_a)
        _add_msg(conv_a_started, "in", t_a1 + timedelta(minutes=5), "Who is this?", "LA_S2")
        _add_msg(conv_a_started, "out", t_a1 + timedelta(minutes=15), "Agent A", "LA_S3", agent_code=code_a)

        # Agent B: 5 received conversations with 600s latency + 1 overnight anchor (23:00 -> 09:00 = 36000s)
        # Wait: let's test overnight latency on Agent A's 2nd client or dedicated test, AND test pooled median = 600!
        for idx in range(5):
            _, cb = _add_conv(line_b, acc_b, f"20155500030{idx}", unread_count=1 if idx == 0 else 0)
            tb = datetime(2026, 11, 15, 11, idx, tzinfo=CAIRO).astimezone(timezone.utc)
            _add_msg(cb, "in", tb, "Hi", f"LB_IN_{idx}")
            _add_msg(cb, "out", tb + timedelta(seconds=600), "Reply", f"LB_OUT_{idx}", agent_code=code_b)

        db.session.commit()

        ov = agents_metrics.get_agents_overview("today", anchor_date=anchor_day, now_utc=now_utc)
        by_code = {a["account"]["code"]: a for a in ov["agents"]}
        assert by_code[code_a]["received_conversations"] == 1
        assert by_code[code_a]["median_latency_seconds"] == 60
        assert by_code[code_b]["received_conversations"] == 5
        assert by_code[code_b]["median_latency_seconds"] == 600
        # Pooled median of [60, 600, 600, 600, 600, 600] = 600 (NOT median of [60, 600] = 330)
        assert ov["kpis"]["overall_median_latency_seconds"] == 600
        assert ov["kpis"]["live_unread_conversations"] == 2

        # Overnight plain elapsed latency check (23:00 Cairo Nov 15 -> 09:00 Cairo Nov 16 = 36000s)
        _, conv_overnight = _add_conv(line_a, acc_a, "201555000209")
        t_night = datetime(2026, 11, 15, 23, 0, tzinfo=CAIRO).astimezone(timezone.utc)
        _add_msg(conv_overnight, "in", t_night, "Night inquiry", "ON_1")
        _add_msg(conv_overnight, "out", t_night + timedelta(hours=10), "Morning reply", "ON_2", agent_code=code_a)
        db.session.commit()
        det_a = agents_metrics.get_agent_detail(acc_a, "month", anchor_date=date(2026, 11, 16), now_utc=now_utc)
        # Samples for A are [60, 36000] -> median = 18030
        assert det_a["median_latency_seconds"] == 18030


def test_outage_breaks_graph_excludes_people_day_and_pretracking_unavailable(app, make_agent):
    code, _ = make_agent("outag", "outag-pass-1")
    track_start = datetime(2026, 11, 10, 0, 0, tzinfo=CAIRO).astimezone(timezone.utc)
    now_utc = datetime(2026, 11, 13, 12, 0, tzinfo=CAIRO).astimezone(timezone.utc)

    with app.app_context():
        acc, line = _seed_agent_line(code, "+201001111114", tracking_started_at=track_start)
        # Full-day outage on Nov 11 (2026-11-11 00:00 -> 2026-11-12 00:00 Cairo)
        ev_full = SystemEvent(
            kind="whatsapp_down",
            line_id=line.id,
            agent_id=acc.id,
            start_at=datetime(2026, 11, 11, 0, 0, tzinfo=CAIRO).astimezone(timezone.utc),
            end_at=datetime(2026, 11, 12, 0, 0, tzinfo=CAIRO).astimezone(timezone.utc),
            reason="Evolution crash",
        )
        db.session.add(ev_full)

        # Nov 10: 2 distinct contacts; Nov 12: 4 distinct contacts (Nov 11 excluded -> average = (2+4)/2 = 3.0)
        for i in range(2):
            _, c = _add_conv(line, acc, f"20155500040{i}")
            _add_msg(c, "in", datetime(2026, 11, 10, 10 + i, 0, tzinfo=CAIRO).astimezone(timezone.utc), "hi", f"D10_{i}")
        for i in range(4):
            _, c = _add_conv(line, acc, f"20155500041{i}")
            _add_msg(c, "in", datetime(2026, 11, 12, 10 + i, 0, tzinfo=CAIRO).astimezone(timezone.utc), "hi", f"D12_{i}")
        db.session.commit()

        # Pre-tracking date (Nov 9) -> unavailable, all period metrics None (never 0)
        pre = agents_metrics.get_agent_detail(acc, "today", anchor_date=date(2026, 11, 9), now_utc=now_utc)
        assert pre["availability"] == "unavailable"
        assert pre["incoming_messages"] is None
        assert pre["people_per_day"] is None
        assert pre["response_rate"]["pct"] is None

        # Week ending Nov 12: Nov 7..9 unavailable, Nov 11 whatsapp_down (null), Nov 10=2, Nov 12=4 -> people/day = 3.0
        wk = agents_metrics.get_agent_detail(acc, "week", anchor_date=date(2026, 11, 12), now_utc=now_utc)
        assert wk["availability"] == "partial"
        assert wk["excluded_downtime_days"] == 1
        assert wk["people_per_day"] == 3.0
        buckets = {b["key"]: b for b in wk["graph"]["buckets"]}
        assert buckets["2026-11-09"]["status"] == "unavailable" and buckets["2026-11-09"]["incoming"] is None
        assert buckets["2026-11-11"]["status"] == "whatsapp_down" and buckets["2026-11-11"]["incoming"] is None
        assert buckets["2026-11-10"]["status"] == "ok" and buckets["2026-11-10"]["incoming"] == 2
        assert buckets["2026-11-12"]["status"] == "ok" and buckets["2026-11-12"]["incoming"] == 4
        assert any(b["kind"] == "whatsapp_down" for b in wk["graph"]["bands"])


def test_response_rate_pending_exclusion_best_agent_tiebreakers_and_properties(app, owner, make_agent):
    code1, _ = make_agent("best1", "best1-pass-1")
    code2, _ = make_agent("best2", "best2-pass-1")
    code3, _ = make_agent("small3", "small3-pass-1")
    t_start = datetime(2026, 11, 1, 0, 0, tzinfo=CAIRO).astimezone(timezone.utc)
    anchor_day = date(2026, 11, 10)
    now_utc = datetime(2026, 11, 11, 20, 0, tzinfo=CAIRO).astimezone(timezone.utc)

    with app.app_context():
        acc1, line1 = _seed_agent_line(code1, "+201001111115", tracking_started_at=t_start)
        acc2, line2 = _seed_agent_line(code2, "+201001111116", tracking_started_at=t_start)
        acc3, line3 = _seed_agent_line(code3, "+201001111117", tracking_started_at=t_start)

        # Agent 1: 10 received, all 10 answered within 24h (one replied AFTER Nov 10 end, on Nov 11 08:00!), latency 120s
        for i in range(10):
            _, c = _add_conv(line1, acc1, f"20155500050{i}")
            ts_in = datetime(2026, 11, 10, 22 if i == 9 else 10, 0, tzinfo=CAIRO).astimezone(timezone.utc)
            _add_msg(c, "in", ts_in, "Msg", f"B1_IN_{i}")
            delay = timedelta(hours=10) if i == 9 else timedelta(seconds=120)
            _add_msg(c, "out", ts_in + delay, "Rep", f"B1_OUT_{i}", agent_code=code1)

        # Agent 2: 10 received, all 10 answered within 24h, faster latency (60s) -> wins tiebreaker over Agent 1!
        for i in range(10):
            _, c = _add_conv(line2, acc2, f"20155500060{i}")
            ts_in = datetime(2026, 11, 10, 10, i, tzinfo=CAIRO).astimezone(timezone.utc)
            _add_msg(c, "in", ts_in, "Msg", f"B2_IN_{i}")
            _add_msg(c, "out", ts_in + timedelta(seconds=60), "Rep", f"B2_OUT_{i}", agent_code=code2)

        # Agent 3: only 2 received (<10 min) + 1 pending near now_utc (within 24h)
        _, c3a = _add_conv(line3, acc3, "201555000701")
        _add_msg(c3a, "in", datetime(2026, 11, 10, 9, 0, tzinfo=CAIRO).astimezone(timezone.utc), "Old unanswered", "B3_1")
        _, c3b = _add_conv(line3, acc3, "201555000702")
        _add_msg(c3b, "in", now_utc - timedelta(hours=2), "Recent pending", "B3_2")

        # Property inquiries & unresolved scrape_failed for Agent 1
        m_ref = Message.query.filter_by(provider_message_id="B1_IN_0").one()
        m_conv = db.session.get(Conversation, m_ref.conversation_id)
        db.session.add(PropertyInquiry(
            contact_id=m_conv.contact_id,
            conversation_id=m_ref.conversation_id,
            line_id=line1.id,
            agent_id=acc1.id,
            property_code="A001-AAA-000099",
            source="post_text",
            trigger_message_id=m_ref.id,
            inquired_at=datetime(2026, 11, 10, 10, 0, tzinfo=CAIRO).astimezone(timezone.utc),
            window_end_at=datetime(2026, 11, 11, 10, 0, tzinfo=CAIRO).astimezone(timezone.utc),
            is_replied=True,
            replied_at=datetime(2026, 11, 10, 10, 2, tzinfo=CAIRO).astimezone(timezone.utc),
        ))
        db.session.add(SystemEvent(
            kind="scrape_failed",
            line_id=line1.id,
            agent_id=acc1.id,
            source_key="fb-err-hash",
            start_at=datetime(2026, 11, 10, 12, 0, tzinfo=CAIRO).astimezone(timezone.utc),
            reason="Bright Data timeout",
            meta={"resolved": False},
        ))
        db.session.commit()

        # Check pending exclusion on Nov 11 for Agent 3
        det3 = agents_metrics.get_agent_detail(acc3, "month", anchor_date=date(2026, 11, 11), now_utc=now_utc)
        assert det3["response_rate"]["answered"] == 0
        assert det3["response_rate"]["denominator"] == 1
        assert det3["response_rate"]["pending"] == 1
        assert det3["response_rate"]["pct"] == 0.0

        # Check Best Agent tiebreaker (Agent 2 beats Agent 1 on lower latency)
        ov = agents_metrics.get_agents_overview("today", anchor_date=anchor_day, now_utc=now_utc)
        assert ov["kpis"]["best_agent"]["code"] == code2

        # Check Property table & scrape_failed incomplete indicator
        det1 = agents_metrics.get_agent_detail(acc1, "today", anchor_date=anchor_day, now_utc=now_utc)
        assert det1["response_rate"]["answered"] == 10 and det1["response_rate"]["denominator"] == 10
        assert det1["properties_incomplete"] is True
        assert det1["properties"][0]["property_code"] == "A001-AAA-000099"
        assert det1["properties"][0]["incomplete"] is True
        assert det1["properties"][0]["response_rate_pct"] == 100.0

        # Check HTTP validation errors
        assert owner.get("/api/agents/overview?range=bad").status_code == 400
        assert owner.get("/api/agents/overview?end=2099-01-01").status_code == 400
        assert owner.get("/api/agents/overview?end=not-a-date").status_code == 400
        assert owner.get("/api/agents/A99999").status_code == 404


def test_best_agent_minimum_volume_and_third_tiebreaker(app, make_agent):
    code_a, _ = make_agent("vol_a", "vol_a-pass-1")
    code_b, _ = make_agent("vol_b", "vol_b-pass-1")
    t_start = datetime(2026, 11, 1, 0, 0, tzinfo=CAIRO).astimezone(timezone.utc)
    anchor_day = date(2026, 11, 10)
    now_utc = datetime(2026, 11, 12, 12, 0, tzinfo=CAIRO).astimezone(timezone.utc)

    with app.app_context():
        acc_a, line_a = _seed_agent_line(code_a, "+201001112221", tracking_started_at=t_start)
        acc_b, line_b = _seed_agent_line(code_b, "+201001112222", tracking_started_at=t_start)

        # 9 received each (< 10 minimum): nobody is eligible -> best_agent is None
        for idx in range(9):
            ts = datetime(2026, 11, 10, 9, idx, tzinfo=CAIRO).astimezone(timezone.utc)
            _, ca = _add_conv(line_a, acc_a, f"201666001{idx:02d}")
            _add_msg(ca, "in", ts, "Hi", f"VA_IN_{idx}")
            _add_msg(ca, "out", ts + timedelta(seconds=60), "Rep", f"VA_OUT_{idx}", agent_code=code_a)

            _, cb = _add_conv(line_b, acc_b, f"201666002{idx:02d}")
            _add_msg(cb, "in", ts, "Hi", f"VB_IN_{idx}")
            _add_msg(cb, "out", ts + timedelta(seconds=60), "Rep", f"VB_OUT_{idx}", agent_code=code_b)

        db.session.commit()
        ov_under = agents_metrics.get_agents_overview("today", anchor_date=anchor_day, now_utc=now_utc)
        assert ov_under["kpis"]["best_agent"] is None
        assert ov_under["kpis"]["best_agent_min_received"] == 10

        # Bump Agent A to 10 and Agent B to 12 with identical 100% rate & 60s latency -> Agent B wins 3rd tiebreaker
        for idx in range(9, 10):
            ts = datetime(2026, 11, 10, 9, idx, tzinfo=CAIRO).astimezone(timezone.utc)
            _, ca = _add_conv(line_a, acc_a, f"201666001{idx:02d}")
            _add_msg(ca, "in", ts, "Hi", f"VA_IN_{idx}")
            _add_msg(ca, "out", ts + timedelta(seconds=60), "Rep", f"VA_OUT_{idx}", agent_code=code_a)

        for idx in range(9, 12):
            ts = datetime(2026, 11, 10, 9, idx, tzinfo=CAIRO).astimezone(timezone.utc)
            _, cb = _add_conv(line_b, acc_b, f"201666002{idx:02d}")
            _add_msg(cb, "in", ts, "Hi", f"VB_IN_{idx}")
            _add_msg(cb, "out", ts + timedelta(seconds=60), "Rep", f"VB_OUT_{idx}", agent_code=code_b)

        db.session.commit()
        ov_tie3 = agents_metrics.get_agents_overview("today", anchor_date=anchor_day, now_utc=now_utc)
        assert ov_tie3["kpis"]["best_agent"] is not None
        assert ov_tie3["kpis"]["best_agent"]["code"] == code_b
        assert ov_tie3["kpis"]["best_agent"]["received_conversations"] == 12


def test_agents_metrics_reflect_live_incoming_and_reply_immediately(app, owner, make_agent):
    from app import agents_data

    code, _ = make_agent("live_ag", "live-pass-1")
    now_ref = datetime.now(timezone.utc)
    today_start = datetime.combine(now_ref.astimezone(CAIRO).date(), datetime.min.time(), tzinfo=CAIRO).astimezone(timezone.utc)
    t_track = today_start - timedelta(days=1)

    with app.app_context():
        acc, line = _seed_agent_line(code, "+201009998881", tracking_started_at=t_track)
        db.session.commit()
        acc_id, line_id = acc.id, line.id

    res0 = owner.get("/api/agents/overview?range=today")
    assert res0.status_code == 200
    ag0 = next(a for a in res0.get_json()["agents"] if a["account"]["code"] == code)
    assert ag0["incoming_messages"] == 0
    assert ag0["live_unread_conversations"] == 0

    det0 = owner.get(f"/api/agents/{code}?range=today").get_json()
    assert det0["incoming_messages"] == 0
    assert det0["properties"] == []
    assert det0["response_rate"] == {"pct": None, "answered": 0, "denominator": 0, "pending": 0}

    with app.app_context():
        acc = db.session.get(UserAccount, acc_id)
        line = db.session.get(WhatsAppPhoneNumber, line_id)
        t_in = max(today_start, datetime.now(timezone.utc) - timedelta(seconds=5))
        _, conv = _add_conv(line, acc, "201777666555", unread_count=1)
        m_in = _add_msg(conv, "in", t_in, "Interested in A001-AAA-000777", "LIVE_IN_1")
        agents_data.process_message_for_inquiries(m_in, conv=conv, line=line)
        conv_id = conv.id
        db.session.commit()

    ov1 = owner.get("/api/agents/overview?range=today").get_json()
    ag1 = next(a for a in ov1["agents"] if a["account"]["code"] == code)
    assert ag1["incoming_messages"] == 1
    assert ag1["live_unread_conversations"] == 1
    assert ag1["response_rate"]["pending"] == 1

    det1 = owner.get(f"/api/agents/{code}?range=today").get_json()
    assert det1["incoming_messages"] == 1
    assert det1["live_unread_conversations"] == 1
    assert sum((b["incoming"] or 0) for b in det1["graph"]["buckets"]) == 1
    assert len(det1["properties"]) == 1
    assert det1["properties"][0]["property_code"] == "A001-AAA-000777"
    assert det1["properties"][0]["inquiries"] == 1
    assert det1["properties"][0]["replied"] == 0

    with app.app_context():
        acc = db.session.get(UserAccount, acc_id)
        line = db.session.get(WhatsAppPhoneNumber, line_id)
        conv = db.session.get(Conversation, conv_id)
        conv.unread_count = 0
        t_out = max(today_start, datetime.now(timezone.utc) - timedelta(seconds=1))
        m_out = _add_msg(conv, "out", t_out, "Details sent right away!", "LIVE_OUT_1", agent_code=acc.account_code)
        agents_data.process_message_for_inquiries(m_out, conv=conv, line=line)
        db.session.commit()

    ov2 = owner.get("/api/agents/overview?range=today").get_json()
    ag2 = next(a for a in ov2["agents"] if a["account"]["code"] == code)
    assert ag2["live_unread_conversations"] == 0
    assert ag2["response_rate"]["answered"] == 1
    assert ag2["response_rate"]["denominator"] == 1
    assert ag2["response_rate"]["pct"] == 100.0
    assert ag2["response_rate"]["pending"] == 0

    det2 = owner.get(f"/api/agents/{code}?range=today").get_json()
    assert det2["live_unread_conversations"] == 0
    assert det2["response_rate"]["pct"] == 100.0
    assert sum((b["replies"] or 0) for b in det2["graph"]["buckets"]) == 1
    assert det2["properties"][0]["replied"] == 1
    assert det2["properties"][0]["response_rate_pct"] == 100.0
