from datetime import datetime, time, timedelta
import calendar
import uuid
from zoneinfo import ZoneInfo

from app.extensions import db
from app.models import ClientContact, Conversation, Message, UserAccount, WhatsAppPhoneNumber, utcnow
from tests.conftest import Client


def test_whatsapp_monitoring_uses_recorded_messages_and_is_owner_only(app, owner, make_agent):
    code, _ = make_agent("sara", "sara-pass-1", ["whatsapp.view_assigned", "whatsapp.send"])
    with app.app_context():
        account = UserAccount.query.filter_by(account_code=code).one()
        line = WhatsAppPhoneNumber(agent_id=account.id, phone_number_id=f"{uuid.uuid4().int % 10**15:015d}",
                                   display_number="+20 100 000 0000")
        contact = ClientContact(phone=f"8{uuid.uuid4().int % 10**14:014d}", name="Client")
        late_contact = ClientContact(phone=f"8{uuid.uuid4().int % 10**14:014d}", name="Late Client")
        old_contact = ClientContact(phone=f"8{uuid.uuid4().int % 10**14:014d}", name="Older Client")
        db.session.add_all([line, contact, late_contact, old_contact])
        db.session.flush()
        conversation = Conversation(contact_id=contact.id, number_id=line.id, assigned_account_id=account.id, unread_count=1)
        late_conversation = Conversation(contact_id=late_contact.id, number_id=line.id, assigned_account_id=account.id)
        old_conversation = Conversation(contact_id=old_contact.id, number_id=line.id, assigned_account_id=account.id)
        db.session.add_all([conversation, late_conversation, old_conversation])
        db.session.flush()
        received_day = (utcnow() - timedelta(days=3)).astimezone(ZoneInfo("Africa/Cairo")).date()
        received_at = datetime.combine(received_day, time(9), tzinfo=ZoneInfo("Africa/Cairo"))
        period_start = received_day.replace(day=1)
        old_received_at = datetime.combine(period_start - timedelta(days=2), time(9), tzinfo=ZoneInfo("Africa/Cairo"))
        old_replied_at = datetime.combine(period_start, time(10), tzinfo=ZoneInfo("Africa/Cairo"))
        db.session.add_all([
            Message(conversation_id=old_conversation.id, direction="out", body="Earlier introduction",
                    timestamp=old_received_at - timedelta(hours=1), status="sent", sent_by_code=code),
            Message(conversation_id=old_conversation.id, direction="in", body="Older question",
                    timestamp=old_received_at, status="received"),
            Message(conversation_id=old_conversation.id, direction="out", body="Delayed reply",
                    timestamp=old_replied_at, status="sent", sent_by_code=code),
            Message(conversation_id=conversation.id, direction="in", body="Interested", timestamp=received_at, status="received"),
            Message(conversation_id=conversation.id, direction="in", body="One more detail", timestamp=received_at + timedelta(minutes=2), status="received"),
            Message(conversation_id=conversation.id, direction="out", body="Can help", timestamp=received_at + timedelta(minutes=5),
                    status="sent", sent_by_code=code),
            Message(conversation_id=conversation.id, direction="in", body="Another question", timestamp=received_at + timedelta(hours=8, minutes=30), status="received"),
            Message(conversation_id=conversation.id, direction="out", body="Morning reply", timestamp=received_at + timedelta(days=1, minutes=5),
                    status="sent", sent_by_code=code),
            Message(conversation_id=conversation.id, direction="in", body="One more", timestamp=received_at + timedelta(days=1, hours=1), status="received"),
            Message(conversation_id=conversation.id, direction="out", body="Quick response", timestamp=received_at + timedelta(days=1, hours=1, minutes=10),
                    status="sent", sent_by_code=code),
            Message(conversation_id=late_conversation.id, direction="in", body="Evening question",
                    timestamp=received_at + timedelta(hours=8, minutes=30), status="received"),
            Message(conversation_id=late_conversation.id, direction="out", body="Evening reply",
                    timestamp=received_at + timedelta(hours=9, minutes=30), status="sent", sent_by_code=code),
            Message(conversation_id=late_conversation.id, direction="in", body="Follow-up",
                    timestamp=received_at + timedelta(hours=10), status="received"),
            Message(conversation_id=late_conversation.id, direction="out", body="Quick follow-up",
                    timestamp=received_at + timedelta(hours=10, minutes=1), status="sent", sent_by_code=code),
        ])
        db.session.commit()

    response = owner.get(f"/api/dashboard/whatsapp-monitoring?period=month&end={received_day}")
    assert response.status_code == 200
    sara = next(item for item in response.json["accounts"] if item["account"]["name"] == "Sara")
    assert sara["account"]["id"] == code
    assert sara["connection"] == "disconnected"
    assert sara["unread_chats"] == 1
    assert sara["response_latency_seconds"] == 45090
    assert sara["response_latency_samples"] == 4
    assert sara["response_speed_seconds"] == 45090 and sara["response_speed_samples"] == 4
    assert sara["daily_received"] == 5 and sara["daily_sent"] == 4
    assert sara["response_count"] == 4
    assert sara["average_daily_incoming"] == round(5 / received_day.day, 1)
    assert response.json["timezone"] == "Africa/Cairo"
    assert sara["activity_bucket"] == "day"
    assert len(sara["activity"]) == calendar.monthrange(received_day.year, received_day.month)[1]
    assert [int(item["label"]) for item in sara["activity"]] == list(range(1, len(sara["activity"]) + 1))
    received_key = received_day.isoformat()
    assert next(item for item in sara["activity"] if item["key"] == received_key) == {
        "key": received_key, "label": str(received_day.day), "incoming": 5, "replies": 3,
    }
    assert sara["peak_buckets"] == {"incoming": [received_key], "replies": [received_key]}
    assert sara["peak_summary"].startswith("Peak incoming day:")
    hourly = owner.get(f"/api/dashboard/whatsapp-monitoring?period=day&end={received_day}").json
    sara_hourly = next(item for item in hourly["accounts"] if item["account"]["name"] == "Sara")
    local_hour = received_at.astimezone(ZoneInfo("Africa/Cairo")).hour
    assert len(sara_hourly["activity"]) == 24
    assert sara_hourly["activity"][local_hour]["incoming"] == 2
    assert sara_hourly["activity"][local_hour]["replies"] == 1
    assert sara_hourly["peak_summary"] == "No standout peak hour"
    six_months = owner.get(f"/api/dashboard/whatsapp-monitoring?period=6months&end={received_day}")
    assert six_months.status_code == 200 and six_months.json["accounts"][0]["activity_bucket"] == "month"
    yearly = owner.get(f"/api/dashboard/whatsapp-monitoring?period=year&end={received_day}")
    assert yearly.status_code == 200 and yearly.json["accounts"][0]["activity_bucket"] == "month"
    tomorrow_cairo = utcnow().astimezone(ZoneInfo("Africa/Cairo")).date() + timedelta(days=1)
    assert owner.get(f"/api/dashboard/whatsapp-monitoring?period=month&end={tomorrow_cairo}").status_code == 400
    dashboard = owner.get("/api/dashboard")
    assert dashboard.json["overview"]["recent_chats"] == []
    assert owner.get("/api/dashboard/whatsapp-monitoring?period=bad").status_code == 400
    agent = Client(app)
    agent.login("sara", "sara-pass-1")
    assert agent.get("/api/dashboard/whatsapp-monitoring").status_code == 403


def test_owner_dashboard_counts_only_available_properties_and_own_inbox(app, owner, make_agent, make_property):
        code, _ = make_agent("sara", "sara-pass-1", ["whatsapp.view_assigned"])
        available = make_property("Available flat", publish_to=[code])
        make_property("Sold flat", publish_to=[code], availability="sold")
        make_property("Draft flat")
        with app.app_context():
                owner_account = UserAccount.query.filter_by(role="owner").one()
                agent = UserAccount.query.filter_by(account_code=code).one()
                owner_line = WhatsAppPhoneNumber(agent_id=owner_account.id, phone_number_id="2001")
                agent_line = WhatsAppPhoneNumber(agent_id=agent.id, phone_number_id="2002")
                shared_line = WhatsAppPhoneNumber(phone_number_id="2003")
                db.session.add_all([owner_line, agent_line, shared_line])
                db.session.flush()
                conversations = []
                for index, (line, assigned, name) in enumerate(((owner_line, owner_account.id, "Owner inbox"),
                                                                                                                (agent_line, agent.id, "Agent inbox"),
                                                                                                                (shared_line, None, "Unassigned inbox"))):
                        contact = ClientContact(phone=f"9{index:013d}", name=name)
                        db.session.add(contact)
                        db.session.flush()
                        conversation = Conversation(contact_id=contact.id, number_id=line.id, assigned_account_id=assigned,
                                                                                unread_count=1, last_message_at=utcnow())
                        db.session.add(conversation)
                        db.session.flush()
                        db.session.add(Message(conversation_id=conversation.id, direction="in", body=name, status="received"))
                        conversations.append(conversation.id)
                db.session.commit()

        overview = owner.get("/api/dashboard").json["overview"]
        assert overview["properties_available"] == 1
        assert overview["unread_conversations"] == 2
        assert {row["contact"]["name"] for row in overview["recent_chats"]} == {"Owner inbox", "Unassigned inbox"}


def test_shared_whatsapp_usage_endpoint_for_owner_settings_cost_view(app, owner, dev, make_agent):
        code, pw = make_agent("costag", pw := "costag-pass-1", ["whatsapp.view_assigned"])
        agent = Client(app)
        assert agent.login("costag", pw).status_code == 200

        # Official provider (default): cost view enabled for owner, forbidden for agent
        r_owner = owner.get("/api/whatsapp/usage")
        assert r_owner.status_code == 200
        assert r_owner.json["whatsapp_provider"] == "official"
        assert r_owner.json["cost_enabled"] is True
        assert agent.get("/api/whatsapp/usage").status_code == 403

        # Switch to evolution: cost_enabled becomes False (Settings hides mountCost)
        assert dev.call("PUT", "/api/dev/whatsapp-provider", {"provider": "evolution"}).status_code == 200
        r_evo = owner.get("/api/whatsapp/usage")
        assert r_evo.status_code == 200
        assert r_evo.json["whatsapp_provider"] == "evolution"
        assert r_evo.json["cost_enabled"] is False

        # Agent gets no response_rate telemetry on shared /api/dashboard either
        r_dash_agent = agent.get("/api/dashboard")
        assert r_dash_agent.status_code == 200
        assert "response_rate" not in r_dash_agent.json.get("overview", {})
