"""Credentials entered through the app (Gemini key, WhatsApp token ...). Encrypted at rest with a key derived from
SECRET_KEY, so losing or rotating SECRET_KEY means they must be entered again. Environment variables remain a fallback."""
import base64
from functools import lru_cache
import hashlib
import os

from cryptography.fernet import Fernet, InvalidToken
from flask import current_app, has_app_context

from .extensions import db
from .models import AppSecret

_PBKDF2_SALT = b"mm-secrets-v2-salt"
_PBKDF2_ITERATIONS = 100_000


@lru_cache(maxsize=8)
def _derive_fernets(raw_secret: str):
    stretched = hashlib.pbkdf2_hmac(
        "sha256",
        raw_secret.encode("utf-8"),
        _PBKDF2_SALT,
        _PBKDF2_ITERATIONS,
        dklen=32,
    )
    legacy = hashlib.sha256(("mm-secrets-v1:" + raw_secret).encode("utf-8")).digest()
    return (
        Fernet(base64.urlsafe_b64encode(stretched)),
        Fernet(base64.urlsafe_b64encode(legacy)),
    )


def _raw_secret() -> str:
    return (
        current_app.config.get("MM_SECRETS_KEY")
        or os.environ.get("MM_SECRETS_KEY")
        or current_app.config["SECRET_KEY"]
    )


def _fernet():
    primary, _ = _derive_fernets(_raw_secret())
    return primary


def set_secret(name, value):
    token = _fernet().encrypt(value.encode()).decode()
    row = db.session.get(AppSecret, name)
    if row:
        row.ciphertext = token
    else:
        db.session.add(AppSecret(name=name, ciphertext=token))


def get_secret(name):
    row = db.session.get(AppSecret, name)
    if not row:
        return None
    primary, legacy = _derive_fernets(_raw_secret())
    data = row.ciphertext.encode()
    for cipher in (primary, legacy):
        try:
            return cipher.decrypt(data).decode()
        except InvalidToken:
            continue
    return None


def has_secret(name):
    return db.session.get(AppSecret, name) is not None


def delete_secret(name):
    row = db.session.get(AppSecret, name)
    if row:
        db.session.delete(row)


def resolve(name, env_name):
    """The value saved in the app, else the environment variable, else ''."""
    if has_app_context():
        v = get_secret(name)
        if v:
            return v
    return os.environ.get(env_name, "")
