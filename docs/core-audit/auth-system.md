# Auth System (Login, Sessions, CSRF, Lockout, Rate-Limiting & Accounts)

## Purpose
Manages user authentication, signed cookie sessions with versioned revocation, CSRF protection, security headers/CSP, account lockout, IP burst rate-limiting, single-owner bootstrap, and user account lifecycle. *(Note: this app uses a single-tenant owner + agent/developer model rather than multi-tenant workspaces; "Workspace" in the UI refers to the HQ property inventory.)*

## Where it lives
- `app/auth.py` (121 lines — session helpers, `current_user()`, `login_user()`, auth decorators, `csrf_protect`, `security_headers`)
- `app/routes/auth.py` (134 lines — `/api/auth/me`, `/login`, `/logout`, `/owner-password`, `/language`, `/notifications`, IP rate limiter)
- `app/routes/accounts.py` (79 lines — `/api/accounts/*` CRUD, password reset, enable/disable, soft delete)
- `app/services.py` (588 lines — `authenticate()`, `bootstrap_owner()`, `create_developer()`, `startup()`, account lifecycle, `auth_limits()`)
- `app/__init__.py` (session cookie config, `_secret_key()`, `_database_url()`)
- `app/models.py`: `UserAccount` (L14–46)
- Frontend: `app/static/js/api.js` (CSRF header injection), `app/static/js/accounts.js` (329 lines), `app/static/js/app.js` (login/logout/password-change shell)
- Tests: `tests/test_auth.py` (15 tests), `tests/test_accounts.py` (13 tests)

## How it works
- **Session & CSRF (`app/auth.py`)**: Signed Flask cookies store `uid`, `sv` (`session_version`), and `csrf`. `current_user()` reloads `UserAccount` on every request, checks `status == "active"` and `sv == u.session_version`, and caches on `flask.g.user`. `login_user()` clears any prior session (anti-fixation), rotates CSRF, and enables 12h sliding `permanent` sessions. `@app.before_request` `csrf_protect` validates `X-CSRF-Token` via `hmac.compare_digest` on all mutating `/api/*` requests except `CSRF_EXEMPT` webhooks. `security_headers` sets CSP, `X-Frame-Options`, `X-Content-Type-Options`, and `Referrer-Policy`.
- **Login & Lockout (`app/routes/auth.py`, `app/services.py`)**: `_check_ip_rate_limit()` enforces 20 failed attempts / 60s per `request.remote_addr` in memory. `authenticate()` verifies Werkzeug password hashes (using `_DUMMY_HASH` for unknown users), tracks `failed_attempts`/`locked_until` per account (configurable via `auth_max_failed_attempts=5`, `auth_lockout_minutes=15`; **owner is exempt**), and audits outcomes.
- **Bootstrap & Account Lifecycle**: `services.startup()` runs Alembic migrations, recovers expired outbound jobs, and runs `bootstrap_owner()` under PostgreSQL `pg_advisory_xact_lock(727001)` creating `Admin`/`Admin` (`A001`, `must_change_password=True`). `login_required` restricts routes to `ALLOWED_DURING_PASSWORD_CHANGE` until changed. `create_account()` allocates permanent sequential codes (`A001`, `A002`, ...) via [custom-fields-and-id-allocator.md](./custom-fields-and-id-allocator.md), encrypts a copy of the agent's password in `app_secrets` (`agent_pw:<code>`), and auto-provisions an Evolution line when active.

## External dependencies
- **Libraries**: `Flask`, `Werkzeug` (`generate_password_hash`/`check_password_hash`), `SQLAlchemy`, `Flask-Migrate`, stdlib `hmac`, `secrets`, `threading`, `collections`.
- **Env vars**: `SECRET_KEY`, `DATABASE_URL`, `MM_COOKIE_SECURE`, `MM_AUTO_MIGRATE`.
- **Files**: `instance/.secret_key` (`0o600` auto-generated fallback when `SECRET_KEY` is unset).
- **Rate limits & costs**: In-process IP rate limit (`LOGIN_RATE_LIMIT_MAX=20`, `LOGIN_RATE_LIMIT_WINDOW=60.0`); no external auth provider costs.

## Data & DB
- **Reads/Writes**: `user_accounts` (`UserAccount` with partial unique indexes `uq_user_username_live`, `uq_single_owner`, `uq_single_developer`), `id_counters` (`IdCounter`), `application_settings` (`initial_setup_done`, `display_name`, `auth_max_failed_attempts`, `auth_lockout_minutes`), `app_secrets` (`agent_pw:<code>`), `audit_log`, `whatsapp_phone_numbers` (on agent create/delete).
- **Migrations needed**: For multi-tenant / multi-app Core (CRM, POS, Teacher), add `workspace_id` / `tenant_id` scoping to `user_accounts`, relax `uq_single_owner` / `ck_user_role` constraints, and add a `user_sessions` or Redis rate-limit backend.

## Coupling
- **Imports from app**: `auth.py` imports `errors`, `extensions`, `models`, `permissions`; `services.py` lazily imports `secrets_store`, `integrations.evolution`, `properties`, `outbound_queue`, `WhatsAppPhoneNumber`.
- **App imports from it**: Every blueprint in `app/routes/*.py` imports decorators from `app/auth.py` and account/audit/settings helpers from `app/services.py`; `run.py`, `desktop/main.py`, `app/cli.py` call `services.startup()`.
- **Hard-coded values**: Roles `('owner','agent','developer')`, single-owner/single-developer DB constraints, default `Admin`/`Admin` owner, `DEFAULT_APP_NAME = "بسيط CRM"`, `LEGACY_APP_NAMES`, 12h session lifetime, CSP inline script SHA-256 hash coupled to `index.html`, `pg_advisory_xact_lock(727001)`.
- **App-specific logic mixed in**: `services.create_account()` auto-provisions Evolution WhatsApp lines; `services.delete_account()` logs out/disables WhatsApp lines; `services.startup()` calls `outbound_queue.recover_expired_processing_jobs()`.
- **Global state**: `app/routes/auth.py:_ip_failures` + `_ip_lock` (process-local, non-evicting); `app/services.py:_DUMMY_HASH`.

## Configuration today
- **Env**: `SECRET_KEY`, `MM_COOKIE_SECURE`, `MM_AUTO_MIGRATE`.
- **Flask config**: `LOGIN_RATE_LIMIT_MAX`, `LOGIN_RATE_LIMIT_WINDOW`, `PERMANENT_SESSION_LIFETIME` (hard-coded 12h).
- **DB (`application_settings`)**: `auth_max_failed_attempts`, `auth_lockout_minutes`, `display_name`, `initial_setup_done`.
- **Hard-coded**: Cookie SameSite/HttpOnly, role enum, CSP header string, default admin credentials, `CSRF_EXEMPT` endpoint names.

## Extraction rating (1-5 each, with a one-line justification)
- **Separability: 3/5** — `auth.py` and `routes/auth.py` are clean and concise, but `services.py` mixes account lifecycle with Evolution provisioning, outbound recovery, and CRM-specific single-owner constraints.
- **Editability: 3/5** — Straightforward Flask session code, but auth helpers are intertwined with `services.py` (588 lines of mixed responsibilities) and DB check constraints.
- **Configurability: 3/5** — Lockout thresholds and cookie flags are configurable, but roles, CSP hashes, CSRF exemptions, session lifetime, and tenant model are hard-coded.
- **Test coverage / verifiability: 4/5** — 28 solid tests in `tests/test_auth.py` and `tests/test_accounts.py` covering concurrency, CSRF, lockout, revocation, and IP rate limits (static audit did not execute `pytest`).
- **Overall Core-readiness: 3.25/5**

## Extraction plan
1. Extract into `packages/py-core/basitix_core/auth/` (`sessions.py`, `accounts.py`, `csrf.py`, `rate_limit.py`, `blueprint.py`, `models.py`).
2. Replace direct Evolution/outbound calls in `create_account()`, `delete_account()`, and `startup()` with lifecycle hooks (`on_account_created`, `on_account_deleted`, `on_startup`).
3. Introduce optional `workspace_id` / `TenantResolver` so CRM, POS, and Teacher apps can run single-tenant or multi-workspace without schema forks.
4. Extract a pluggable `RateLimiter` (Redis or DB sliding window, proxy-aware via `ProxyFix`) to replace `_ip_failures`.
5. Remove reversible plaintext `agent_pw:<code>` storage (replace with one-time password display at creation/reset).
6. Proposed public interface:
   ```python
   @dataclass(frozen=True)
   class AuthConfig:
       session_lifetime: timedelta = timedelta(hours=12)
       cookie_secure: bool = False
       csrf_exempt_endpoints: frozenset[str] = frozenset()
       csp_policy: str = ""
       allowed_roles: tuple[str, ...] = ("owner", "staff", "developer")
       owner_lockout_exempt: bool = False
       rate_limit_max: int = 20
       rate_limit_window_s: float = 60.0

   class AuthExtension:
       def init_app(self, app: Flask, cfg: AuthConfig, role_policy: RolePolicy,
                    rate_limiter: RateLimiter | None = None,
                    hooks: AccountLifecycleHooks | None = None) -> None: ...
   ```
7. **Extension points**: `AccountLifecycleHooks`, `RateLimiter`, `PasswordPolicy`, `TenantResolver`, custom `SecurityHeadersBuilder`.

## Risks & blockers
- **Plaintext agent passwords stored & returned (HIGH)**: `services.create_account()` (L317) and `reset_password()` (L435) store raw passwords in `app_secrets` (`agent_pw:<code>`) and return them in cleartext on every `GET /api/accounts` for the owner.
- **In-memory, proxy-blind IP rate limiter (HIGH)**: `_ip_failures` in `routes/auth.py` is process-local, leaks memory under distributed IP sprays, and uses `request.remote_addr` without `ProxyFix` (behind a reverse proxy, one attacker locks out all users).
- **Owner lockout exemption (MEDIUM)**: Combined with proxy-shared IPs or distributed attacks, the owner account has no per-account brute-force lock.
- **`MM_COOKIE_SECURE` defaults to `False`**: Must be explicitly set to `1` behind HTTPS.

## Effort
**M** — Depends on [roles-and-permissions.md](./roles-and-permissions.md), [secrets-and-settings.md](./secrets-and-settings.md), and [custom-fields-and-id-allocator.md](./custom-fields-and-id-allocator.md) (`allocate_id`). Foundational for every Basitix app.
