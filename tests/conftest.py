import os
import tempfile
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text

from app import create_app, services
from app.extensions import db

TEST_URL = os.environ.get("TEST_DATABASE_URL", "postgresql+psycopg://mm:1@localhost:5432/mm_properties_test")
OWNER_PASSWORD = "Owner-Pass-123"


@pytest.fixture(scope="session")
def app():
    if TEST_URL == os.environ.get("DATABASE_URL"):
        pytest.exit("TEST_DATABASE_URL must differ from DATABASE_URL: tests wipe their database.")
    eng = create_engine(TEST_URL, isolation_level="AUTOCOMMIT")
    with eng.connect() as c:  # start from an empty schema so the migration itself is tested
        c.execute(text("DROP SCHEMA public CASCADE"))
        c.execute(text("CREATE SCHEMA public"))
    eng.dispose()
    application = create_app({"SQLALCHEMY_DATABASE_URI": TEST_URL, "SECRET_KEY": "test-secret", "TESTING": True,
                              "AUTO_MIGRATE": True,
                              "MEDIA_DIR": tempfile.mkdtemp(prefix="mm-test-media-")})
    with application.app_context():
        from flask_migrate import upgrade
        upgrade(directory=str(Path(application.root_path).parent / "migrations"))
    return application


@pytest.fixture(autouse=True)
def clean_db(app):
    from app.routes import auth as auth_routes
    from app.ai_pending import AICircuitBreaker
    from app.search_feasibility import InventoryStatsService
    auth_routes.reset_rate_limits()
    AICircuitBreaker.reset()
    InventoryStatsService.clear()
    with app.app_context():
        names = [r[0] for r in db.session.execute(text(
            "SELECT tablename FROM pg_tables WHERE schemaname='public' AND tablename <> 'alembic_version'"))]
        db.session.execute(text("TRUNCATE " + ", ".join(names) + " RESTART IDENTITY CASCADE"))
        db.session.commit()
        db.session.remove()
    yield


class Client:
    """Test client that tracks the CSRF token the way the browser frontend does."""

    def __init__(self, app):
        self.http = app.test_client()
        self.csrf = self.http.get("/api/auth/me").json["csrf"]

    def call(self, method, url, body=None, csrf=True):
        kw = {"headers": {"X-CSRF-Token": self.csrf} if csrf else {}}
        if method != "GET":
            kw["json"] = body if body is not None else {}
        return self.http.open(url, method=method, **kw)

    def get(self, url):
        return self.call("GET", url)

    def post(self, url, body=None, csrf=True):
        return self.call("POST", url, body, csrf)

    def put(self, url, body=None, csrf=True):
        return self.call("PUT", url, body, csrf)

    def patch(self, url, body=None):
        return self.call("PATCH", url, body)

    def delete(self, url):
        return self.call("DELETE", url)

    def login(self, username, password):
        r = self.post("/api/auth/login", {"username": username, "password": password})
        if r.status_code == 200:
            self.csrf = r.json["csrf"]
        return r


@pytest.fixture
def anon(app):
    return Client(app)


@pytest.fixture
def owner(app):
    with app.app_context():
        services.bootstrap_owner()
    c = Client(app)
    assert c.login("Admin", "Admin").status_code == 200
    r = c.post("/api/auth/owner-password", {"current_password": "Admin", "new_password": OWNER_PASSWORD})
    assert r.status_code == 200
    return c


@pytest.fixture
def make_agent(owner):
    """Create an agent through the API; returns (account code, password)."""
    def _make(username="sara", password="sara-pass-1", permissions=()):
        r = owner.post("/api/accounts", {"username": username, "password": password,
                                         "display_name": username.title(), "permissions": list(permissions)})
        assert r.status_code == 201, r.json
        return r.json["account"]["code"], password
    return _make


@pytest.fixture
def agent_client(app, make_agent):
    def _login(username="sara", password="sara-pass-1", permissions=()):
        code, pw = make_agent(username, password, permissions)
        c = Client(app)
        assert c.login(username, pw).status_code == 200
        return c, code
    return _login


@pytest.fixture
def make_property(owner):
    def _make(title="Nile View Apartment", publish_to=(), editable=None, **extra):
        body = {"title": title, "city": "Cairo", "property_type": "apartment", "price": 3500000, "bedrooms": 3,
                "bathrooms": 2, "area": 160, "description": "Bright flat", "internal_notes": "owner only"}
        body.update(extra)
        body.setdefault("draft", True)
        r = owner.post("/api/properties", body)
        assert r.status_code == 201, r.json
        code = r.json["property"]["code"]
        if publish_to:
            r = owner.post(f"/api/properties/{code}/publish", {"accounts": list(publish_to), "editable": editable or {}})
            assert r.status_code == 200, r.json
        return code
    return _make


class FakeNetwork:
    """Records every outbound HTTP call and answers from a replaceable handler."""

    def __init__(self):
        self.calls, self.handler = [], None

    def __call__(self, method, url, **kw):
        self.calls.append({"method": method, "url": url, **kw})
        return self.handler(method, url, **kw)

    def sent(self, fragment="/messages"):
        return [c for c in self.calls if fragment in c["url"]]


@pytest.fixture
def wa_env(monkeypatch):
    for k, v in {"WHATSAPP_ACCESS_TOKEN": "tok", "WHATSAPP_PHONE_NUMBER_ID": "1001", "WHATSAPP_VERIFY_TOKEN": "verify-me",
                 "META_APP_SECRET": "app-secret"}.items():
        monkeypatch.setenv(k, v)


@pytest.fixture
def net(monkeypatch, wa_env):
    from tests.helpers import FakeResp
    from app.integrations import whatsapp, gemini
    from app import link_analysis
    n = FakeNetwork()
    n.handler = lambda m, u, **kw: FakeResp(200, {"messages": [{"id": f"wamid.OUT{len(n.calls)}"}]})
    monkeypatch.setattr(whatsapp, "_request", n)
    monkeypatch.setattr(link_analysis, "analyze_url", lambda url: {
        "state": "unavailable", "title": "", "description": "", "domain": "",
        "image_data": None, "image_mime": "", "property_codes": [],
    })
    g = FakeNetwork()
    g.handler = lambda m, u, **kw: FakeResp(500, {"error": {"message": "not set up"}})
    monkeypatch.setattr(gemini, "_request", g)
    n.gemini = g
    return n


@pytest.fixture
def run_worker(app):
    def _run():
        from app import messaging
        with app.app_context():
            total = messaging.process_pending()
            db.session.remove()
        return total
    return _run


@pytest.fixture
def dev(app):
    """A signed-in developer account (created the way the CLI does)."""
    with app.app_context():
        services.create_developer("devuser", "dev-pass-123")
    c = Client(app)
    assert c.login("devuser", "dev-pass-123").status_code == 200
    return c
