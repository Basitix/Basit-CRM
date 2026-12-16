import json
import threading

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

from app import services
from app.extensions import db
from app.models import AccountChangeRequest, AuditLog, UserAccount


def test_account_codes_are_sequential(make_agent):
    assert [make_agent(f"agent{i}")[0] for i in range(3)] == ["A002", "A003", "A004"]  # owner holds A001


def test_deleted_account_code_is_never_reused_and_history_is_kept(app, owner, make_agent):
    code, _ = make_agent("sara")
    assert owner.delete(f"/api/accounts/{code}").status_code == 200
    new_code, _ = make_agent("tariq")
    assert new_code != code
    with app.app_context():
        row = UserAccount.query.filter_by(account_code=code).one()
        assert row.status == "deleted" and row.deleted_at is not None
        assert AuditLog.query.filter_by(action="account.create", target_id=code).count() == 1
    assert owner.patch(f"/api/accounts/{code}", {"display_name": "Zombie"}).status_code == 409
    assert code not in [a["code"] for a in owner.get("/api/accounts").json["accounts"]]
    assert code in [a["code"] for a in owner.get("/api/accounts?status=deleted").json["accounts"]]


def test_username_unique_case_insensitively_but_free_after_deletion(owner, make_agent):
    code, _ = make_agent("Sara")
    r = owner.post("/api/accounts", {"username": "sARa", "password": "password-1", "display_name": "Dup"})
    assert r.status_code == 409 and "username" in r.json["error"]["fields"]
    owner.delete(f"/api/accounts/{code}")
    assert owner.post("/api/accounts", {"username": "sara", "password": "password-1", "display_name": "Again"}).status_code == 201


def test_concurrent_account_creation_allocates_distinct_codes(app, owner):
    codes, errors = [], []

    def create(i):
        try:
            with app.app_context():
                actor = UserAccount.query.filter_by(role="owner").one()
                u = services.create_account(actor, {"username": f"user{i}", "password": "password-1", "display_name": f"U{i}"})
                codes.append(u.account_code)
                db.session.remove()
        except Exception as e:  # noqa: BLE001
            errors.append(e)

    threads = [threading.Thread(target=create, args=(i,)) for i in range(16)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not errors, errors
    assert sorted(codes) == [f"A{n:03d}" for n in range(2, 18)]  # no gaps, no duplicates


def test_audit_log_is_append_only(app, make_agent):
    make_agent("sara")
    with app.app_context():
        with pytest.raises(DBAPIError):
            db.session.execute(text("UPDATE audit_log SET action = 'tampered'"))
        db.session.rollback()
        with pytest.raises(DBAPIError):
            db.session.execute(text("DELETE FROM audit_log"))
        db.session.rollback()
        assert AuditLog.query.count() > 0


def test_audit_never_contains_passwords(app, owner, make_agent):
    code, _ = make_agent("sara", "very-secret-pw-1")
    owner.post(f"/api/accounts/{code}/reset-password", {"password": "another-secret-pw-2"})
    owner.post("/api/auth/owner-password", {"current_password": "Owner-Pass-123", "new_password": "Third-secret-pw-3"})
    with app.app_context():
        blob = json.dumps([[a.action, a.summary, a.target_id] for a in AuditLog.query.all()])
    for secret in ("very-secret-pw-1", "another-secret-pw-2", "Third-secret-pw-3", "Owner-Pass-123"):
        assert secret not in blob
    actions = {i["action"] for i in owner.get("/api/audit?limit=100").json["items"]}
    assert {"account.create", "account.password_reset", "auth.owner_password_changed", "auth.login"} <= actions


def test_only_one_owner_row_can_exist(app, owner):
    with app.app_context():
        db.session.add(UserAccount(account_code="A999", username="Second", display_name="Second", role="owner",
                                   password_hash="x"))
        with pytest.raises(IntegrityError):
            db.session.commit()
        db.session.rollback()


def test_validation_messages_are_field_specific(owner):
    r = owner.post("/api/accounts", {"username": "a", "password": "short", "display_name": "", "permissions": []})
    assert r.status_code == 400
    assert set(r.json["error"]["fields"]) == {"username", "password", "display_name"}
    assert owner.patch("/api/accounts/A404", {}).status_code == 404


def test_owner_can_grant_ai_permissions_to_existing_accounts(owner, make_agent):
    code, _ = make_agent("sara")
    optional = {row["key"] for row in owner.get("/api/accounts/permissions").json["permissions"]}
    assert {"ai.review_suggestions", "ai.set_mode"} <= optional
    response = owner.patch(f"/api/accounts/{code}", {"permissions": ["ai.review_suggestions", "ai.set_mode"]})
    assert response.status_code == 200
    assert {"ai.review_suggestions", "ai.set_mode"} <= set(response.json["account"]["permissions"])


def test_rename_and_profile_update(owner, make_agent):
    code, _ = make_agent("sara")
    r = owner.patch(f"/api/accounts/{code}", {"username": "sara2", "display_name": "Sara M", "contact_info": "0100"})
    assert r.status_code == 200 and r.json["account"]["username"] == "sara2"
    assert r.json["account"]["display_name"] == "Sara M"
    make_agent("tariq")
    assert owner.patch(f"/api/accounts/{code}", {"username": "TARIQ"}).status_code == 400


def test_settings_never_expose_secret_values(owner, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "sk-super-secret-value")
    assert "sk-super-secret-value" not in owner.get("/api/settings").get_data(as_text=True)
    assert owner.patch("/api/settings", {"display_name": "MM Properties Cairo"}).status_code == 200
    assert owner.get("/api/auth/me").json["app_name"] == "MM Properties Cairo"


def test_concurrent_account_settings_patches_preserve_both_keys(app, make_agent):
    code, _ = make_agent("sara", "sara-pass-1")
    barrier = threading.Barrier(2)
    failures = []

    def patch(key):
        try:
            with app.app_context():
                account = UserAccount.query.filter_by(account_code=code).one()
                barrier.wait()
                services.patch_account_settings(account, {key: key})
                db.session.commit()
        except Exception as error:
            failures.append(error)

    workers = [threading.Thread(target=patch, args=(key,)) for key in ("first", "second")]
    [worker.start() for worker in workers]
    [worker.join() for worker in workers]
    assert not failures, failures
    with app.app_context():
        account = UserAccount.query.filter_by(account_code=code).one()
        assert account.settings["first"] == "first" and account.settings["second"] == "second"


def test_owner_sees_agent_password_without_resetting_and_never_exposed_to_others(app, owner, dev, make_agent):
    from tests.conftest import Client

    code, pw = make_agent("sara", "SaraPass-99")

    # Owner sees agent_password on list and detail without resetting it
    listed = next(a for a in owner.get("/api/accounts").json["accounts"] if a["code"] == code)
    assert listed["agent_password"] == "SaraPass-99"
    detail = owner.get(f"/api/accounts/{code}").json["account"]
    assert detail["agent_password"] == "SaraPass-99"

    # Owner's own account never exposes a password
    owner_row = next(a for a in owner.get("/api/accounts").json["accounts"] if a["role"] == "owner")
    assert "agent_password" not in owner_row

    # Agent still logs in with SaraPass-99 and /api/auth/me never exposes agent_password
    agent_c = Client(app)
    assert agent_c.login("sara", "SaraPass-99").status_code == 200
    assert "agent_password" not in str(agent_c.get("/api/auth/me").json)

    # Developer never sees agent_password
    dev_c = dev
    dev_listed = next(a for a in dev_c.get("/api/accounts").json["accounts"] if a["code"] == code)
    assert "agent_password" not in dev_listed
    assert "agent_password" not in dev_c.get(f"/api/accounts/{code}").json["account"]

    # Resetting updates the owner-visible password; deleting removes it
    reset = owner.post(f"/api/accounts/{code}/reset-password", {"password": "NewSaraPass-77"})
    assert reset.status_code == 200
    assert owner.get(f"/api/accounts/{code}").json["account"]["agent_password"] == "NewSaraPass-77"
    assert owner.get(f"/api/accounts/{code}").json["account"]["agent_password"] == "NewSaraPass-77"
    assert owner.delete(f"/api/accounts/{code}").status_code == 200
    assert "agent_password" not in owner.get(f"/api/accounts/{code}").json["account"]
