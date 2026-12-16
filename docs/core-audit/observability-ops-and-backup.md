# Observability, Ops Diagnostics, Backup/Restore, CLI & Error Handling

## Purpose
Provides structured JSON error handling (`ApiError`), an in-memory developer log ring buffer, an outbound HTTP API tracer, startup configuration diagnostics, PostgreSQL + media backup/restore with SHA-256 manifests, Flask CLI management commands, and the `/api/dev` developer console.

## Where it lives
- `app/errors.py` (41 lines — `ApiError`, `register_error_handlers()`)
- `app/log_buffer.py` (59 lines — thread-safe 1,000-line `BufferHandler` on `mm` logger)
- `app/api_trace.py` (58 lines — `requests.Session.send` monkey-patch logging to `mm.api`)
- `app/ops.py` (176 lines — `config_report()`, `backup()`, `restore()`, `_restore_media()`)
- `app/cli.py` (110 lines — 9 Click commands: `init-owner`, `create-developer`, `reset-owner-password`, `check-config`, `backup`, `restore`, `rebuild-agent-analytics`, `backfill-assigned-reach`, `rescan-message-phones`)
- `app/routes/developer.py` (962 lines — `/api/dev/*` god-route)
- `app/routes/media_admin.py` (L128–150 — `GET /api/dev/logs`, `POST /api/dev/logs/clear`)
- `run.py` (`_configure_logging()`, `_print_integrations()`)
- Frontend: `app/static/js/devlog.js` (72 lines), `app/static/js/developer.js` (708 lines)
- Tests: `tests/test_ops.py` (8 tests), `tests/test_developer.py` (22 tests)

## How it works
- **Errors (`errors.py`)**: `ApiError(status, code, message, fields=None, extra=None)` rolls back `db.session` and emits `{"error": {"code", "message", "fields"?}, ...extra}`; unhandled exceptions roll back, log traceback, and return generic 500 JSON.
- **Live Logs & API Trace (`log_buffer.py`, `api_trace.py`)**: `log_buffer.install()` attaches a 1,000-entry ring buffer to `logging.getLogger("mm")`; `api_trace.install()` wraps `requests.Session.send` to log method, service label, URL path (without query strings/headers), status, and elapsed ms. `devlog.js` polls `/api/dev/logs?after=<seq>` every 1.5s.
- **Ops & Backup/Restore (`ops.py`, `cli.py`)**: `config_report()` validates PostgreSQL, Alembic head, owner bootstrap, media dir, `SECRET_KEY`, `MM_COOKIE_SECURE`, WhatsApp/Gemini config, and `pg_dump`. `backup()` executes `pg_dump -Fc`, copies `SECRET_KEY` to `mm-{stamp}-secret.key` (`0o600`), tars `MEDIA_DIR`, and writes a SHA-256 manifest. `restore()` verifies checksums, checks `SECRET_KEY` compatibility, runs `pg_restore --clean --if-exists --no-owner`, and extracts media with `filter="data"`.
- **Developer Console (`routes/developer.py`)**: Aggregates system status, WhatsApp provider/lines, auth/AI limits, dev announcements, default permissions, Bright Data tokens, and a live WhatsApp AI simulator (`POST /api/dev/whatsapp/simulate`).

## External dependencies
- **External binaries**: `pg_dump`, `pg_restore` (PostgreSQL client tools).
- **Libraries**: `Flask`, `click`, `alembic`, `requests`, `waitress`, stdlib `subprocess`, `tarfile`, `hashlib`, `logging`.
- **Env vars**: `DATABASE_URL`, `PGHOST`, `PGPORT`, `SECRET_KEY`, `MM_MEDIA_DIR`, `MM_COOKIE_SECURE`, `MM_LOG_LEVEL`, `MM_TRACE_API`, `MM_HOST`, `MM_PORT`, `MM_DISABLE_WORKER`.

## Data & DB
- **Reads/Writes**: `alembic_version`, `user_accounts`, `application_settings`, `app_secrets`, `audit_log`; `routes/developer.py` simulator writes directly to `whatsapp_phone_numbers`, `client_contacts`, `conversations`, `messages`, `ai_processing_runs`, `ai_response_decisions`.
- **Migrations needed**: None.

## Coupling
- **Imports from app**:
  - `errors.py`, `log_buffer.py`, `api_trace.py`: near-zero app coupling! (`errors.py` imports only `extensions.db`.)
  - `ops.py`: imports `integrations.evolution`, `integrations.gemini`, `integrations.whatsapp`, `models.UserAccount`, `extensions.db`.
  - `cli.py`: imports `services`, `ops`, plus CRM commands (`agents_data`, `assigned_reach`, `phone_scanner`).
  - `routes/developer.py`: tightly coupled god-route importing 10+ CRM/integration modules.
- **Hard-coded values**: Logger namespace `"mm"`, `SIZE = 1000`, `api_trace.SERVICES` host map (`graph.facebook.com`, `generativelanguage.googleapis.com`, `api.brightdata.com`, port `8080`), backup filename prefix `mm-`, `devlog.js` 1.5s poll & `MAX_LINES = 600`.
- **Global state**: `log_buffer._handler`, `api_trace._installed` + process-wide monkey-patch of `requests.Session.send`.

## Configuration today
- **Env**: `MM_LOG_LEVEL`, `MM_TRACE_API`, `MM_MEDIA_DIR`, `MM_COOKIE_SECURE`, `DATABASE_URL`, `SECRET_KEY`.
- **Hard-coded**: Ring buffer capacity, logger root (`"mm"`), traced service map, backup prefix, CLI command list.

## Extraction rating (1-5 each, with a one-line justification)
- **Separability: 4/5** — `errors.py`, `log_buffer.py`, `api_trace.py`, and the `pg_dump`/tar backup core of `ops.py` are cleanly separable; only `routes/developer.py` (962 lines) and CRM-specific `config_report()` checks need splitting.
- **Editability: 4/5** — Small, focused utility modules (41–176 lines each), except `routes/developer.py` which mixes 8 domains and has duplicated Meta test/save helpers.
- **Configurability: 3/5** — Log level and trace toggle use env vars, but logger prefix, buffer size, host labels, health checks, and backup naming are hard-coded.
- **Test coverage / verifiability: 3/5** — `test_ops.py` (8 tests, real `pg_dump`/`pg_restore`) and `test_developer.py` (22 tests) are strong, **but `log_buffer.py`, `api_trace.py`, `errors.py` 500 handler, `cli.py` subcommands, and `ops.restore` key-mismatch path have no dedicated tests** (static audit did not run `pytest`).
- **Overall Core-readiness: 3.5/5**

## Extraction plan
1. Extract `errors.py`, `log_buffer.py`, `api_trace.py`, `ops.py` (health check registry + backup/restore), and core CLI commands (`init-owner`, `create-developer`, `check-config`, `backup`, `restore`) into `packages/py-core/basitix_core/ops/`.
2. Replace `config_report()`'s hard-coded WhatsApp/Gemini checks with a `HealthCheckRegistry` where each enabled Core/app module registers its own check.
3. Move `GET/POST /api/dev/logs` out of `routes/media_admin.py` into `basitix_core/ops/blueprint.py`, and break `routes/developer.py` into per-module admin blueprints.
4. Proposed public interface:
   ```python
   class HealthCheckRegistry:
       def register(self, name: str, fn: Callable[[], list[CheckResult]]) -> None: ...
       def run_all(self) -> list[CheckResult]: ...

   class BackupService:
       def __init__(self, database_url: str, media_dir: Path, prefix: str = "basitix"): ...
       def backup(self, out_dir: Path, *, include_secret_key: bool = False) -> BackupManifest: ...
       def restore(self, manifest_path: Path, *, allow_key_overwrite: bool = False) -> None: ...

   def install_log_buffer(logger_names: Sequence[str], capacity: int = 1000) -> BufferHandler: ...
   def install_api_tracer(service_map: Mapping[str, str], logger_name: str) -> None: ...
   ```
5. **Extension points**: `HealthCheckRegistry`, pluggable log sink (ring buffer / Redis stream / structured JSON), per-app CLI group registration.

## Risks & blockers
- **Plaintext `SECRET_KEY` written into backup directory & `MM_SECRETS_KEY` omitted (HIGH)**: `ops.backup()` writes `mm-{stamp}-secret.key` alongside unencrypted `.dump` and `-media.tar.gz` (only `.key` gets `chmod 0o600`), AND fails to back up `MM_SECRETS_KEY` if set separately!
- **Observability blind spot**: `log_buffer` attaches only to `logging.getLogger("mm")`, missing all `app.*` loggers (`outbound_queue`, `evolution`, `brightdata`, `link_analysis`, `corechat`).
- **AI Simulator pollutes live tables**: `POST /api/dev/whatsapp/simulate` (`developer.py:705-864`) inserts real rows into `messages`/`conversations`/`ai_processing_runs` and runs Gemini synchronously on a web thread.
- **Fragile `pg_restore` check & missing rollback**: `ops.py:161` checks `"error" in res.stderr.lower()`; `errors.py:http_error()` omits `db.session.rollback()`.
- **Single-process log buffer & global monkey-patch**: In-memory ring buffer fragments under multi-worker WSGI; `api_trace.install()` mutates `requests.Session.send` globally and isn't installed in `desktop/main.py`.

## Effort
**S** (for `errors`, `log_buffer`, `api_trace`, `ops` backup/health) / **M** (to decompose `routes/developer.py`). Zero upstream dependencies for `errors.py` and `log_buffer.py` — extract first.
