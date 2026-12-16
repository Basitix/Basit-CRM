"""Fixtures and builders for the WhatsApp media lifecycle tests. Needs PostgreSQL: set TEST_DATABASE_URL."""
import io
import os
import random
import uuid
from datetime import timedelta

import pytest
from flask import g
from flask.testing import FlaskClient
from PIL import Image

from app import create_app, media_lifecycle as lc, media_store as store
from app.extensions import db
from app.models import (ClientContact, Conversation, MediaJob, MediaPendingDeletion, Message, MessageMedia,
                        WhatsAppPhoneNumber, utcnow)

TABLES = "maintenance_runs, media_pending_deletions, media_jobs, message_media, messages, conversations, " \
         "whatsapp_phone_numbers, client_contacts, application_settings, user_accounts, audit_log"


class _Client(FlaskClient):
    """The fixture keeps one app context open for the whole test, so Flask's `g` would carry the previous request's user
    into the next request. Production never does that; clear it so each request authenticates from its own session."""
    def open(self, *args, **kwargs):
        g.pop("user", None)
        return super().open(*args, **kwargs)


@pytest.fixture()
def media_app(tmp_path, monkeypatch):
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is not set")
    app = create_app({"SQLALCHEMY_DATABASE_URI": url.replace("postgresql://", "postgresql+psycopg://"), "SECRET_KEY": "test",
                      "MEDIA_DIR": str(tmp_path / "media"), "TESTING": True, "AUTO_MIGRATE": False})
    app.test_client_class = _Client
    with app.app_context():
        db.create_all()
        db.session.execute(db.text(f"TRUNCATE {TABLES} RESTART IDENTITY CASCADE"))
        db.session.commit()
        monkeypatch.setattr(lc, "under_pressure", lambda: (False, ""))
        yield app
        db.session.rollback()


def photo_bytes(w=2400, h=1800, exif=True, fmt="JPEG"):
    rnd = random.Random(7)
    im = Image.new("RGB", (w // 8, h // 8))
    im.putdata([(rnd.randrange(256), rnd.randrange(256), rnd.randrange(256)) for _ in range(im.width * im.height)])
    im = im.resize((w, h), Image.BICUBIC)  # photo-like: noisy but smooth enough to compress
    buf = io.BytesIO()
    kw = {}
    if exif and fmt == "JPEG":
        e = Image.Exif()
        e[0x0112] = 1
        e[0x8825] = {1: "N", 2: (30.0, 3.0, 0.0), 3: "E", 4: (31.0, 14.0, 0.0)}  # GPS block that must not survive
        kw["exif"] = e
    im.save(buf, fmt, quality=95, **kw)
    return buf.getvalue()


def add_media(data=None, ext=".jpg", mime="image/jpeg", days_old=0, msg_type="image", arrive=True):
    """A received attachment: row, file on disk, and (like messaging.process_media) the lifecycle hook."""
    data = data if data is not None else photo_bytes()
    n = uuid.uuid4().hex
    phone = ClientContact(phone=str(random.randrange(10**9, 10**10)), name="C")
    number = WhatsAppPhoneNumber(phone_number_id=n[:20], display_number="+20")
    db.session.add_all([phone, number])
    db.session.flush()
    conv = Conversation(contact_id=phone.id, number_id=number.id)
    db.session.add(conv)
    db.session.flush()
    msg = Message(conversation_id=conv.id, direction="in", provider_message_id=n, msg_type=msg_type)
    db.session.add(msg)
    db.session.flush()
    name = n + ext
    store.path_of(name).write_bytes(data)
    m = MessageMedia(message_id=msg.id, media_id=n, mime=mime, filename="IMG" + ext, stored_name=name, size=len(data),
                     status="stored", received_at=utcnow() - timedelta(days=days_old))
    db.session.add(m)
    db.session.flush()
    if arrive:
        lc.on_stored(m, msg)
    db.session.commit()
    return m.id


def age(media_id, days):
    m = db.session.get(MessageMedia, media_id)
    m.received_at = utcnow() - timedelta(days=days)
    db.session.commit()


def get(media_id):
    db.session.expire_all()
    return db.session.get(MessageMedia, media_id)


def make_user(role, permissions=None):
    from werkzeug.security import generate_password_hash
    from app.models import UserAccount
    n = uuid.uuid4().hex[:8]
    u = UserAccount(account_code=n[:12], username=f"{role}-{n}", display_name=role.title(), role=role, status="active",
                    password_hash=generate_password_hash("x"), permissions=permissions or [])
    db.session.add(u)
    db.session.commit()
    return u


def login(app, user):
    client = app.test_client()
    with client.session_transaction() as s:
        s.update(uid=user.id, sv=user.session_version, csrf="tok")
    client.environ_base["HTTP_X_CSRF_TOKEN"] = "tok"
    return client
