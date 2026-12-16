from pathlib import Path

from app import secrets_store, services
from app.extensions import db
from app.models import AccountChangeRequest, OutboundJob, UserAccount, WhatsAppPhoneNumber
from werkzeug.security import check_password_hash


def test_agent_username_change_is_immediate(app, owner, agent_client):
    agent, code = agent_client("changeable", "changeable-pass-1")

    r = owner.patch(f"/api/accounts/{code}", {"username": "approved-username", "display_name": "Approved Name"})
    assert r.status_code == 200
    assert r.json.get("change_requested") is False

    with app.app_context():
        target = UserAccount.query.filter_by(account_code=code).one()
        assert target.username == "approved-username"
        assert target.display_name == "Approved Name"
        assert AccountChangeRequest.query.filter_by(account_id=target.id, change_type="username", status="pending").count() == 0


def test_agent_password_change_is_immediate(app, owner, agent_client):
    agent, code = agent_client("password-change", "old-password-1")

    r = owner.post(f"/api/accounts/{code}/reset-password", {"password": "developer-approved-new-password"})
    assert r.status_code == 200
    assert r.json.get("ok") is True

    with app.app_context():
        target = UserAccount.query.filter_by(account_code=code).one()
        assert check_password_hash(target.password_hash, "developer-approved-new-password")
        assert AccountChangeRequest.query.filter_by(account_id=target.id, change_type="password", status="pending").count() == 0


def test_agent_username_and_password_are_immediate(app, owner, agent_client, dev):
    agent, code = agent_client("approval-target", "approval-old-password")

    assert owner.patch(f"/api/accounts/{code}", {"username": "approval-new"}).status_code == 200
    assert owner.post(f"/api/accounts/{code}/reset-password", {"password": "approval-new-password"}).status_code == 200

    with app.app_context():
        target = UserAccount.query.filter_by(account_code=code).one()
        assert target.username == "approval-new"
        assert check_password_hash(target.password_hash, "approval-new-password")


def test_developer_approval_applies_password_and_owner_username_preserving_line_and_secrecy(app, owner, dev):
    with app.app_context():
        owner_account = UserAccount.query.filter_by(role="owner").one()
        owner_code = owner_account.account_code
        owner_id = owner_account.id
        owner_line = WhatsAppPhoneNumber(agent_id=owner_id, active=True, display_number="+201001112233")
        db.session.add(owner_line)
        db.session.commit()
        owner_line_id = owner_line.id

    patch_res = owner.patch(f"/api/accounts/{owner_code}", {"username": "new-owner-username"})
    assert patch_res.status_code == 200 and patch_res.json.get("change_requested") is True
    reset = owner.post(f"/api/accounts/{owner_code}/reset-password", {"password": "new-owner-password-1", "current_password": "Owner-Pass-123"})
    assert reset.status_code == 200 and reset.json["status"] == "pending"

    with app.app_context():
        username_req = AccountChangeRequest.query.filter_by(account_id=owner_id, change_type="username", status="pending").one()
        password_req = AccountChangeRequest.query.filter_by(account_id=owner_id, change_type="password", status="pending").one()
        # Owner plaintext password must NEVER be stored in app_secrets
        assert secrets_store.get_secret(f"account_change_password:{password_req.id}") is None
        assert secrets_store.get_secret(f"agent_pw:{owner_code}") is None

    assert dev.post(f"/api/dev/account-change-requests/{username_req.id}/approve", {}).status_code == 200
    assert dev.post(f"/api/dev/account-change-requests/{password_req.id}/approve", {}).status_code == 200

    with app.app_context():
        owner_account = UserAccount.query.filter_by(role="owner").one()
        assert owner_account.username == "new-owner-username"
        assert check_password_hash(owner_account.password_hash, "new-owner-password-1")
        # Owner WhatsApp line must stay active and zero plaintext owner secret may exist
        assert db.session.get(WhatsAppPhoneNumber, owner_line_id).active is True
        assert secrets_store.get_secret(f"agent_pw:{owner_code}") is None


def test_settings_owner_password_endpoint_enforces_developer_approval_gate(app, owner, dev):
    res = owner.post("/api/auth/owner-password", {
        "current_password": "Owner-Pass-123",
        "new_password": "Settings-New-Pass-1",
    })
    assert res.status_code == 200
    assert res.json.get("status") == "pending"

    with app.app_context():
        owner_account = UserAccount.query.filter_by(role="owner").one()
        assert check_password_hash(owner_account.password_hash, "Owner-Pass-123")
        req = AccountChangeRequest.query.filter_by(account_id=owner_account.id, change_type="password", status="pending").one()
        req_id = req.id

    assert dev.post(f"/api/dev/account-change-requests/{req_id}/approve", {}).status_code == 200
    with app.app_context():
        owner_account = UserAccount.query.filter_by(role="owner").one()
        assert check_password_hash(owner_account.password_hash, "Settings-New-Pass-1")


def test_owner_changes_do_not_deadlock_when_no_developer_exists(app, owner):
    with app.app_context():
        owner_account = UserAccount.query.filter_by(role="owner").one()
        owner_code = owner_account.account_code

    assert owner.patch(f"/api/accounts/{owner_code}", {"username": "solo-owner"}).status_code == 200
    assert owner.post(f"/api/accounts/{owner_code}/reset-password", {
        "password": "solo-owner-pass-1",
        "current_password": "Owner-Pass-123",
    }).status_code == 200

    with app.app_context():
        owner_account = UserAccount.query.filter_by(role="owner").one()
        assert owner_account.username == "solo-owner"
        assert check_password_hash(owner_account.password_hash, "solo-owner-pass-1")


def test_owner_reset_requires_current_password(app, owner):
    with app.app_context():
        owner_account = UserAccount.query.filter_by(role="owner").one()
        owner_code = owner_account.account_code

    wrong = owner.post(f"/api/accounts/{owner_code}/reset-password", {"password": "owner-password-new-1", "current_password": "wrong-password"})
    assert wrong.status_code == 400


def test_developer_can_disable_owner_approval_gate(app, owner, dev):
    policy = dev.put("/api/dev/account-change-policy", {"owner_change_approval_required": False})
    assert policy.status_code == 200

    with app.app_context():
        owner_account = UserAccount.query.filter_by(role="owner").one()
        owner_code = owner_account.account_code

    username = owner.patch(f"/api/accounts/{owner_code}", {"username": "owner-no-approval"})
    assert username.status_code == 200
    reset = owner.post(f"/api/accounts/{owner_code}/reset-password", {"password": "owner-no-approval-pass-1", "current_password": "Owner-Pass-123"})
    assert reset.status_code == 200

    with app.app_context():
        owner_account = UserAccount.query.filter_by(role="owner").one()
        assert owner_account.username == "owner-no-approval"
        assert check_password_hash(owner_account.password_hash, "owner-no-approval-pass-1")


def test_accounts_ui_scopes_approval_prompts_to_owner_account_only():
    root = Path(__file__).resolve().parents[1]
    accounts_js = (root / "app/static/js/accounts.js").read_text(encoding="utf-8")
    assert "viewerIsOwner" not in accounts_js
    assert 'res?.status === "pending"' in accounts_js
    assert "res?.change_requested" in accounts_js
