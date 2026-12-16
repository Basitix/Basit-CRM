# Encrypted Secrets Store & Application Settings

## Purpose
Provides Fernet-encrypted database storage for runtime credentials (`AppSecret`) with environment-variable fallback, alongside a PostgreSQL JSONB key-value settings store (`ApplicationSetting`) supporting advisory-locked atomic updates.

## Where it lives
- `app/secrets_store.py` (86 lines — `_derive_fernets()`, `set_secret()`, `get_secret()`, `has_secret()`, `delete_secret()`, `resolve()`)
- `app/services.py` (`get_setting()`, `set_setting()`, `update_setting()`, `patch_account_settings()`, `automation_settings()`, `auth_limits()`, `set_auth_limits()`, `ai_limits()`, `set_ai_limits()`)
- `app/models.py`: `AppSecret` (L639), `ApplicationSetting` (L56)
- `app/routes/admin.py` (`GET/PATCH /api/settings`)
- Tests: `tests/test_auth.py:158`, `tests/test_developer.py:217,291`, `tests/test_accounts.py:123`

## How it works
- **Encrypted Secrets (`app/secrets_store.py`)**: `_derive_fernets()` derives a v2 Fernet key using `PBKDF2-HMAC-SHA256` (100,000 iterations, static salt `b"mm-secrets-v2-salt"`) from `MM_SECRETS_KEY` (app config or env) falling back to `app.config["SECRET_KEY"]`, plus a legacy v1 SHA-256 key (`"mm-secrets-v1:" + raw_secret`) for backward-compatible reads. `set_secret()` encrypts into `app_secrets`; `resolve(name, env_name)` prefers the DB secret (when inside a Flask app context) over `os.environ.get(env_name)`.
- **Application Settings (`app/services.py`)**: `get_setting(key, default)` / `set_setting(key, value)` read/write JSONB values in `application_settings`. `update_setting(key, fn, default)` acquires `pg_advisory_xact_lock(hashtext(:key))` + `SELECT ... FOR UPDATE` for atomic read-modify-write. `patch_account_settings()` performs atomic PostgreSQL JSONB `||` / `-` updates on `user_accounts.settings`.

## External dependencies
- **Libraries**: `cryptography` (`Fernet`, `InvalidToken`), `SQLAlchemy`, `Flask` (`current_app`, `has_app_context`), stdlib `hashlib`, `base64`, `functools.lru_cache`.
- **Env vars**: `MM_SECRETS_KEY`, `SECRET_KEY`, plus fallback env vars passed into `resolve()` (`GEMINI_API_KEY`, `WHATSAPP_*`, `META_APP_SECRET`, `EVOLUTION_API_KEY`, `BRIGHTDATA_TOKENS`, etc.).

## Data & DB
- **Reads/Writes**: `app_secrets` (`name` `VARCHAR(60)` PK, `ciphertext` `TEXT`, `updated_at`), `application_settings` (`key` `VARCHAR(64)` PK, `value` `JSONB`, `updated_at`), `user_accounts.settings` (`JSONB`).
- **Migrations needed**: Widen `application_settings.key` (or move dynamic per-line/per-conversation runtime state out of `application_settings` into dedicated tables); add `key_version` / `salt` columns to `app_secrets` to support clean key rotation without downtime.

## Coupling
- **Imports from app**: `secrets_store.py` imports only `extensions.db` and `models.AppSecret` (clean!). `services.py` mixes settings helpers with auth, audit, and CRM branding (`DEFAULT_APP_NAME = "بسيط CRM"`, `LEGACY_APP_NAMES`).
- **App imports from it**: Used by almost every integration and service (`gemini.py`, `whatsapp.py`, `evolution.py`, `brightdata.py`, `properties.py`, `ai.py`, `outbound_queue.py`, `media_lifecycle.py`, `media_maintenance.py`, `updates.py`, `routes/developer.py`, `routes/ai.py`, `routes/admin.py`).
- **Hard-coded values**: Static salt `b"mm-secrets-v2-salt"`, 100,000 PBKDF2 iterations, `LEGACY_APP_NAMES` remap inside `get_setting("display_name")`, `VARCHAR(60)` / `VARCHAR(64)` key limits.
- **Global state**: `@lru_cache(maxsize=8)` on `_derive_fernets()`.

## Configuration today
- **Env**: `MM_SECRETS_KEY` (optional dedicated encryption key), `SECRET_KEY` (fallback).
- **Hard-coded**: PBKDF2 salt/iterations, key derivation cache size, `display_name` legacy remap.

## Extraction rating (1-5 each, with a one-line justification)
- **Separability: 5/5** — `app/secrets_store.py` (86 lines) and the `ApplicationSetting` CRUD primitives have near-zero domain coupling once `display_name` remapping is removed.
- **Editability: 4/5** — Small, clear primitives, though changing decryption behavior requires careful migration of existing ciphertexts.
- **Configurability: 4/5** — Clean env/DB fallback resolution; key-rotation support (`MultiFernet`) and configurable salt/KDF would bring it to 5.
- **Test coverage / verifiability: 4/5** — v1/v2 decryption compatibility, key mismatch, encryption-at-rest, and concurrent JSONB patching are tested across `test_auth.py`, `test_developer.py`, and `test_accounts.py` (static audit did not run `pytest`).
- **Overall Core-readiness: 4.25/5**

## Extraction plan
1. Extract into `packages/py-core/basitix_core/config_store/` (`secrets.py`, `settings.py`, `models.py`).
2. Upgrade `secrets.py` to support `MultiFernet` key rings (primary + previous keys via `BASITIX_SECRETS_KEYS`) and explicit `SecretDecryptionError` vs missing secret (fixing the `has_secret()`/`get_secret()` mismatch).
3. Extract `get_setting` / `set_setting` / `update_setting` out of `app/services.py` without CRM-specific `display_name` remapping; consolidate duplicated integer-bounds setting updaters (`set_auth_limits`, `set_ai_limits`, `routes/media_admin.py:settings_put`) into a generic `ValidatedSettingGroup`.
4. Proposed public interface:
   ```python
   class SecretsStore:
       def __init__(self, session_factory, encryption_keys: Sequence[str], salt: bytes): ...
       def set(self, name: str, plaintext: str) -> None: ...
       def get(self, name: str, *, raise_on_corrupt: bool = False) -> str | None: ...
       def has(self, name: str, *, verify_decryptable: bool = False) -> bool: ...
       def delete(self, name: str) -> None: ...
       def resolve(self, name: str, env_var: str, default: str = "") -> str: ...
       def rotate_all(self) -> int: ...

   class SettingsStore:
       def get(self, key: str, default: Any = None) -> Any: ...
       def set(self, key: str, value: Any) -> None: ...
       def update_atomic(self, key: str, fn: Callable[[Any], Any], default: Any = None) -> Any: ...
   ```
5. **Extension points**: Pluggable external KMS / Vault backend implementing `SecretsStore`, per-app typed setting schemas.

## Risks & blockers
- **Session key / encryption key coupling (HIGH)**: When `MM_SECRETS_KEY` is unset, rotating `SECRET_KEY` silently breaks decryption of every `app_secrets` row (`get_secret()` returns `None` while `has_secret()` still returns `True`). Also `ops.backup()` backs up `SECRET_KEY` but omits `MM_SECRETS_KEY` (see [observability-ops-and-backup.md](./observability-ops-and-backup.md)).
- **`application_settings` overloaded as a general KV store (MEDIUM)**: Modules store unbounded per-line, per-conversation, and per-contact dynamic keys (`wa_phrasing_session_*`, `wa_lid_only_*`, `wa_line_*`) inside a `VARCHAR(64)` PK table — risking truncation errors and table bloat.
- **Implicit commit expectation**: `set_secret()` and `set_setting()` do not commit; callers that mutate before validation rely on exception rollback.

## Effort
**S** — Zero upstream dependencies; should be one of the very first modules extracted into `packages/py-core/`, unblocking Gemini, WhatsApp, Bright Data, Auth, and Outbound Queue.
