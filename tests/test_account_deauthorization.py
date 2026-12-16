from __future__ import annotations

from datetime import timedelta

from app import messaging as ms, outbound_queue, services
from app.extensions import db
from app.integrations import evolution
from app.models import Conversation, OutboundJob, UserAccount, WhatsAppPhoneNumber, utcnow
from tests.conftest import Client
from tests.test_outbound_queue_and_guard import _mock_evolution, _seed_evo_conversation


WA_PERMS = ["whatsapp.view_assigned", "whatsapp.send"]


def _async_queue(app):
    app.config["OUTBOUND_QUEUE_ASYNC_ONLY"] = True
    with app.app_context():
        for key, value in {
            "outbound_pacing_sleep_enabled": "false",
            "outbound_quiet_hours_enabled": "false",
        }.items():
            services.set_setting(key, value)
        db.session.commit()


def _enqueue(app, ctx):
    with app.app_context():
        conv = db.session.get(Conversation, ctx["conv_id"])
        ms.send_message(None, conv, text="Deauthorization regression message", source="manual")
        db.session.commit()


def test_disabled_agent_blocks_pending_and_processing_jobs(app, agent_client, monkeypatch):
    _async_queue(app)
    client, ctx = _seed_evo_conversation(app, agent_client)
    calls = _mock_evolution(monkeypatch)
    _enqueue(app, ctx)

    with app.app_context():
        agent = UserAccount.query.filter_by(account_code=ctx["agent_code"]).one()
        owner = UserAccount.query.filter_by(role="owner").one()
        line = db.session.get(WhatsAppPhoneNumber, ctx["line_id"])
        job = OutboundJob.query.filter_by(conversation_id=ctx["conv_id"]).one()

        services.set_status(owner, agent, "disabled")
        db.session.refresh(line)
        db.session.refresh(job)
        assert line.active is False
        assert job.state == "blocked"

        assert outbound_queue.process_outbound_jobs(limit=5, ignore_cooldown=True) == 0
        assert not [c for c in calls if c["path"].startswith("/message/send")]

        services.set_status(owner, agent, "active")
        db.session.refresh(line)
        db.session.refresh(job)
        assert line.active is True
        assert job.state == "queued"
        assert outbound_queue.process_outbound_jobs(limit=5, ignore_cooldown=True) == 1
        db.session.refresh(job)
        assert job.state == "sent"


def test_password_reset_deauthorizes_line_and_pending_job(app, dev, agent_client, monkeypatch):
    _async_queue(app)
    client, ctx = _seed_evo_conversation(app, agent_client)
    _mock_evolution(monkeypatch)
    _enqueue(app, ctx)

    with app.app_context():
        agent = UserAccount.query.filter_by(account_code=ctx["agent_code"]).one()
        developer = UserAccount.query.filter_by(role="developer").one()
        line = db.session.get(WhatsAppPhoneNumber, ctx["line_id"])
        job = OutboundJob.query.filter_by(conversation_id=ctx["conv_id"]).one()

        services.reset_password(developer, agent, "brand-new-pass-2")
        db.session.refresh(line)
        db.session.refresh(job)
        assert line.active is False
        assert job.state == "blocked"
        assert job.error_code == "account_password_reset"


def test_processing_job_is_not_sent_after_deauthorization(app, agent_client, monkeypatch):
    _async_queue(app)
    client, ctx = _seed_evo_conversation(app, agent_client)
    calls = _mock_evolution(monkeypatch)
    _enqueue(app, ctx)

    with app.app_context():
        owner = UserAccount.query.filter_by(role="owner").one()
        agent = UserAccount.query.filter_by(account_code=ctx["agent_code"]).one()
        job = outbound_queue.claim_next_job_for_session(ctx["session"], worker_id="deauth-race-worker")
        assert job is not None
        assert job.state == "processing"

        services.set_status(owner, agent, "disabled")
        db.session.refresh(job)
        assert job.state == "blocked"
        assert outbound_queue.execute_claimed_job(job) == "blocked"
        assert not [c for c in calls if c["path"].startswith("/message/send")]


def test_account_delete_deauthorizes_line_and_pending_job(app, agent_client, monkeypatch):
    _async_queue(app)
    client, ctx = _seed_evo_conversation(app, agent_client)
    _mock_evolution(monkeypatch)
    _enqueue(app, ctx)

    with app.app_context():
        agent = UserAccount.query.filter_by(account_code=ctx["agent_code"]).one()
        line = db.session.get(WhatsAppPhoneNumber, ctx["line_id"])
        job = OutboundJob.query.filter_by(conversation_id=ctx["conv_id"]).one()

        owner = UserAccount.query.filter_by(role="owner").one()
        services.delete_account(owner, agent)
        db.session.refresh(line)
        db.session.refresh(job)
        assert line.active is False
        assert job.state == "blocked"


def test_owner_password_change_preserves_whatsapp_pairing(app, owner):
    with app.app_context():
        owner_account = UserAccount.query.filter_by(role="owner").one()
        owner_id = owner_account.id
        line = WhatsAppPhoneNumber(agent_id=owner_id, active=True)
        db.session.add(line)
        db.session.commit()

    assert owner.post("/api/auth/owner-password", {
        "current_password": "Owner-Pass-123",
        "new_password": "Owner-Pass-456",
    }).status_code == 200

    with app.app_context():
        line = WhatsAppPhoneNumber.query.filter_by(agent_id=owner_id).one()
        assert line.active is True


def test_normal_logout_preserves_whatsapp_pairing(app, agent_client):
    _async_queue(app)
    client, ctx = _seed_evo_conversation(app, agent_client)

    with app.app_context():
        line = db.session.get(WhatsAppPhoneNumber, ctx["line_id"])
        assert line.active is True

    assert client.post("/api/auth/logout").status_code == 200

    with app.app_context():
        line = db.session.get(WhatsAppPhoneNumber, ctx["line_id"])
        assert line.active is True


def test_anomaly_resume_never_requeues_deauthorized_jobs(app, agent_client, monkeypatch):
    _async_queue(app)
    client, ctx = _seed_evo_conversation(app, agent_client)
    _mock_evolution(monkeypatch)
    _enqueue(app, ctx)

    with app.app_context():
        owner = UserAccount.query.filter_by(role="owner").one()
        agent = UserAccount.query.filter_by(account_code=ctx["agent_code"]).one()
        conv = db.session.get(Conversation, ctx["conv_id"])
        job = OutboundJob.query.filter_by(conversation_id=ctx["conv_id"]).one()

        services.set_status(owner, agent, "disabled")
        db.session.refresh(job)
        assert job.state == "blocked" and job.error_code == "account_disabled"

        res = outbound_queue.resume_chat_anomaly(conv, owner, requeue_blocked=True)
        assert res["requeued_jobs"] == 0
        db.session.refresh(job)
        assert job.state == "blocked"
        assert job.error_code == "account_disabled"


def test_deauthorized_line_ignores_stray_evolution_webhooks(app, agent_client, monkeypatch):
    _async_queue(app)
    client, ctx = _seed_evo_conversation(app, agent_client)
    _mock_evolution(monkeypatch)

    with app.app_context():
        owner = UserAccount.query.filter_by(role="owner").one()
        agent = UserAccount.query.filter_by(account_code=ctx["agent_code"]).one()
        line = db.session.get(WhatsAppPhoneNumber, ctx["line_id"])
        inst_name = ctx["session"]

        services.set_status(owner, agent, "disabled")
        db.session.refresh(line)
        assert line.active is False

        res = evolution.handle_webhook_payload({
            "event": "CONNECTION_UPDATE",
            "instance": inst_name,
            "data": {"state": "open", "wuid": "201001234567@s.whatsapp.net"},
        })
        db.session.commit()
        db.session.refresh(line)
        assert line.active is False
        assert evolution.is_line_connected(line) is False
        assert "ignored" in res


def test_clearing_agent_line_blocks_pending_outbound_jobs(app, dev, agent_client, monkeypatch):
    _async_queue(app)
    client, ctx = _seed_evo_conversation(app, agent_client)
    _mock_evolution(monkeypatch)
    _enqueue(app, ctx)

    clear_res = dev.delete(f"/api/dev/whatsapp/lines/{ctx['agent_code']}")
    assert clear_res.status_code == 200

    with app.app_context():
        line = db.session.get(WhatsAppPhoneNumber, ctx["line_id"])
        job = OutboundJob.query.filter_by(conversation_id=ctx["conv_id"]).one()
        assert line.active is False
        assert job.state == "blocked"
        assert job.error_code == "line_cleared"
