import threading

from app import services
from app.extensions import db
from app.models import AuditLog, UserAccount
from tests.conftest import Client


def test_owner_created_exactly_once(app):
    with app.app_context():
        assert services.bootstrap_owner() is True
        assert services.bootstrap_owner() is False
        assert services.bootstrap_owner() is False
        owners = UserAccount.query.filter_by(role="owner").all()
        assert len(owners) == 1 and owners[0].username == "Admin" and owners[0].account_code == "A001"
        assert AuditLog.query.filter_by(action="system.owner_created").count() == 1


def test_concurrent_startups_create_one_owner(app):
    results = []

    def start():
        with app.app_context():
            results.append(services.bootstrap_owner())
            db.session.remove()

    threads = [threading.Thread(target=start) for _ in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert results.count(True) == 1
    with app.app_context():
        assert UserAccount.query.filter_by(role="owner").count() == 1


def test_passwords_are_hashed(app, owner, make_agent):
    make_agent("sara", "sara-pass-1")
    with app.app_context():
        for u in UserAccount.query.all():
            assert u.password_hash.startswith(("scrypt:", "pbkdf2:"))
            assert u.password_hash not in ("Admin", "sara-pass-1")


def test_default_password_must_be_replaced(app, anon):
    with app.app_context():
        services.bootstrap_owner()
    assert anon.login("Admin", "Admin").status_code == 200
    blocked = anon.get("/api/dashboard")
    assert blocked.status_code == 403 and blocked.json["error"]["code"] == "password_change_required"
    assert anon.get("/api/auth/me").json["user"]["must_change_password"] is True
    change = "/api/auth/owner-password"
    assert anon.post(change, {"current_password": "Admin", "new_password": "Admin"}).status_code == 400
    assert anon.post(change, {"current_password": "Admin", "new_password": "short"}).status_code == 400
    assert anon.post(change, {"current_password": "wrong", "new_password": "A-better-pass-1"}).status_code == 400
    assert anon.post(change, {"current_password": "Admin", "new_password": "A-better-pass-1"}).status_code == 200
    assert anon.get("/api/dashboard").status_code == 200  # same session keeps working
    assert Client(app).login("Admin", "Admin").status_code == 401  # the default no longer works


def test_protected_endpoints_require_login(anon):
    for method, url in [("GET", "/api/dashboard"), ("GET", "/api/accounts"), ("POST", "/api/accounts"),
                        ("GET", "/api/audit"), ("GET", "/api/settings"), ("PATCH", "/api/settings")]:
        assert anon.call(method, url, {}).status_code == 401, (method, url)


def test_csrf_token_required_for_state_changes(owner):
    body = {"username": "x1x", "password": "password-1", "display_name": "X"}
    r = owner.post("/api/accounts", body, csrf=False)
    assert r.status_code == 403 and r.json["error"]["code"] == "csrf_failed"
    owner.csrf = "forged"
    assert owner.post("/api/accounts", body).status_code == 403


def test_login_errors_are_generic_and_lock_after_repeated_failures(app, make_agent):
    make_agent("sara", "sara-pass-1")
    c = Client(app)
    unknown = c.login("nobody", "whatever1")
    wrong = c.login("sara", "wrong-pass")
    assert unknown.status_code == wrong.status_code == 401
    assert unknown.json["error"]["message"] == wrong.json["error"]["message"]
    for _ in range(5):
        c.login("sara", "wrong-pass")
    assert c.login("sara", "sara-pass-1").status_code == 429  # right password refused while locked


def test_developer_can_disable_password_lockout_and_set_custom_limits(app, make_agent, dev):
    make_agent("sara", "sara-pass-1")
    assert dev.call("PUT", "/api/dev/auth-limits", {"max_failed_attempts": 0, "lockout_minutes": 0}).status_code == 200
    c = Client(app)
    for _ in range(3):
        c.login("sara", "wrong-pass")
    assert c.login("sara", "sara-pass-1").status_code == 200
    assert dev.call("PUT", "/api/dev/auth-limits", {"max_failed_attempts": 2, "lockout_minutes": 5}).status_code == 200
    for _ in range(2):
        c.login("sara", "wrong-pass")
    assert c.login("sara", "sara-pass-1").status_code == 429


def test_disabled_account_loses_access_immediately(app, owner, agent_client):
    agent, code = agent_client()
    assert agent.get("/api/dashboard").status_code == 200
    assert owner.post(f"/api/accounts/{code}/disable").status_code == 200
    assert agent.get("/api/dashboard").status_code == 401  # existing session is dead
    fresh = Client(app)
    r = fresh.login("sara", "sara-pass-1")
    assert r.status_code == 403 and r.json["error"]["code"] == "account_disabled"
    assert owner.post(f"/api/accounts/{code}/enable").status_code == 200
    assert fresh.login("sara", "sara-pass-1").status_code == 200


def test_agent_password_reset_is_immediate(app, owner, agent_client):
    agent, code = agent_client()
    r = owner.post(f"/api/accounts/{code}/reset-password", {"password": "brand-new-pass"})
    assert r.status_code == 200
    assert r.json.get("ok") is True
    assert agent.get("/api/dashboard").status_code == 401


def test_ordinary_users_cannot_change_password_or_username(owner, agent_client):
    agent, code = agent_client()
    assert agent.post("/api/auth/owner-password", {"current_password": "sara-pass-1", "new_password": "another-pass-1"}).status_code == 403
    assert agent.patch(f"/api/accounts/{code}", {"username": "renamed"}).status_code == 403
    assert agent.post(f"/api/accounts/{code}/reset-password", {"password": "another-pass-1"}).status_code == 403
    assert owner.get(f"/api/accounts/{code}").json["account"]["username"] == "sara"


def test_active_sessions_refresh_and_logout_revokes_stale_cookie(owner):
    r = owner.get("/api/dashboard")
    assert r.status_code == 200 and "Set-Cookie" in r.headers
    stale_cookie = owner.http.get_cookie("session").value
    out = owner.post("/api/auth/logout")
    assert out.status_code == 200 and "Set-Cookie" in out.headers
    owner.http.set_cookie("session", stale_cookie)
    assert owner.get("/api/dashboard").status_code == 401


def test_repeated_bad_passwords_cannot_lock_the_owner_out(app, owner):
    fresh = Client(app)
    for _ in range(8):
        assert fresh.login("Admin", "wrong-password").status_code == 401
    assert fresh.login("Admin", "Owner-Pass-123").status_code == 200


def test_ip_rate_limit_blocks_excessive_failed_login_bursts(app, owner, monkeypatch):
    from app.routes import auth as auth_routes
    monkeypatch.setitem(app.config, "LOGIN_RATE_LIMIT_MAX", 5)
    auth_routes.reset_rate_limits()
    try:
        fresh = Client(app)
        for _ in range(5):
            assert fresh.login("Admin", "wrong-password").status_code == 401
        blocked = fresh.login("Admin", "wrong-password")
        assert blocked.status_code == 429 and blocked.json["error"]["code"] == "rate_limited"
    finally:
        auth_routes.reset_rate_limits()


def test_secrets_store_pbkdf2_and_legacy_sha256_backward_compatibility(app):
    import base64
    import hashlib
    from cryptography.fernet import Fernet
    from app import secrets_store
    from app.extensions import db
    from app.models import AppSecret

    with app.app_context():
        secrets_store.set_secret("modern_secret", "v2-value")
        assert secrets_store.get_secret("modern_secret") == "v2-value"

        legacy_key = hashlib.sha256(("mm-secrets-v1:" + app.config["SECRET_KEY"]).encode("utf-8")).digest()
        legacy_token = Fernet(base64.urlsafe_b64encode(legacy_key)).encrypt(b"v1-legacy-value").decode()
        db.session.add(AppSecret(name="legacy_secret", ciphertext=legacy_token))
        db.session.commit()
        assert secrets_store.get_secret("legacy_secret") == "v1-legacy-value"
