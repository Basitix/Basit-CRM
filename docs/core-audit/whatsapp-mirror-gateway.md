# Standalone WhatsApp Mirror Gateway (`whatsapp_gateway`)

## Purpose
An independent Dockerized microservice stack (Evolution API + custom Baileys patch, Flask/Waitress router, Redis, PostgreSQL, optional Celery workers, and React Dev Monitor) that passively mirrors WhatsApp chats, handles disconnect recovery, and streams diagnostics over SSE. *(Discovered during audit; not named in initial prompt.)*

## Where it lives
- `docker-compose.yml` (root include) & `whatsapp_gateway/docker-compose.yml`, `whatsapp_gateway/init-db.sql`
- `whatsapp_gateway/evolution/Dockerfile`, `whatsapp_gateway/evolution/patches/baileys+7.0.0-rc14.patch`
- `whatsapp_gateway/backend/`: `app.py`, `config.py`, `celery_app.py`, `evolution_client.py`, `gap_scanner.py`, `instance_manager.py`, `message_parser.py`, `models.py`, `recovery_manager.py`, `routing_store.py`, `webhook_ingestor.py`, `dev_console_api.py`, `requirements.txt`, `Dockerfile`
- `whatsapp_gateway/frontend/`: React 19 + TypeScript + Tailwind v4 + Vite 5 (`src/App.tsx`, `src/pages/DevMonitorPage.tsx`, `src/types/whatsapp.ts`, `src/components/ui/*`, `nginx.conf`)
- `whatsapp_gateway/tests/test_mirror_gateway.py`

## How it works
- **Stack**: 5 Compose services (`postgres:16-alpine` on `:5433` hosting `crm_mirror` + `evolution_db`, `redis:7-alpine` on `:6380`, patched `evolution-api` on `:8080`, `backend-router` on `:5001->5000`, `frontend` on `:5173`).
- **Webhook & Persistence**: `webhook_ingestor.py:receive_evolution_webhook()` parses with `orjson` and runs `process_webhook_payload()` inline by default (`INLINE_WEBHOOK_PROCESSING=true`) or queues Celery (`tasks.process_webhook_task`) / Redis fallback list (`wa_mirror:webhook_fallback`). Uses dialect-aware atomic upserts (`_upsert_chat_atomic`, `_bulk_insert_messages_atomic`, `_atomic_upgrade_ack`, `_atomic_mark_deleted_on_phone`, `_atomic_apply_edit`) and publishes live events to Redis Pub/Sub (`dev_monitor:events`).
- **Lifecycle & Recovery**: `InstanceManager` provisions passive mirror instances; `ConnectionRecoveryManager._apply_disconnect_matrix()` handles codes `440/401/403/411/500/515/428/408/503`; `gap_scanner.py` reconciles missed chats and performs cross-DB verified 14-day cleanup of Evolution's `"Message"` table (`nightly_evolution_db_cleanup()`, triggered by an in-process daemon thread in `app.py` or Celery Beat).
- **Dev Monitor API & UI**: `dev_console_api.py` serves `/api/dev/instances`, `/chats`, `/messages`, `/media/<id>`, `/diagnostics`, and SSE `/api/dev/stream` consumed by `DevMonitorPage.tsx`.
- **Baileys Patch**: `evolution/Dockerfile` upgrades `evoapicloud/evolution-api:v2.3.8` from `baileys@7.0.0-rc.9` to `7.0.0-rc14` and applies a 258-line `patch-package` diff fixing `link_code_companion_reg`, `<status>` offline ACK stalls, and `companion_reg_refresh` QR rotation.

## External dependencies
- **Third-party APIs / Containers**: `evoapicloud/evolution-api:v2.3.8` + patched `baileys@7.0.0-rc14`, PostgreSQL 16, Redis 7, optional Docker Engine socket (`check_evolution_memory_and_rotate()`).
- **Python Libraries**: `Flask`, `Flask-SQLAlchemy`, `Flask-CORS`, `SQLAlchemy`, `psycopg[binary]`, `celery`, `redis`, `requests`, `python-dotenv`, `waitress`, `orjson`, `gunicorn`, `docker`.
- **Frontend Libraries**: `react`, `react-dom`, `clsx`, `tailwind-merge`, `tailwindcss`, `vite`, `typescript`.
- **Env vars**: `FLASK_SECRET_KEY`, `CRM_DATABASE_URL`, `EVOLUTION_DATABASE_URL`, `REDIS_URL`, `CELERY_BROKER_URL`, `CELERY_RESULT_BACKEND`, `EVOLUTION_API_BASE_URL`, `EVOLUTION_API_KEY`, `INTERNAL_WEBHOOK_BASE_URL`, `WEBHOOK_SHARED_SECRET`, `DEV_CONSOLE_API_KEY`, `MEDIA_STORAGE_DIR`, `CORS_ORIGINS`, `GAP_SCAN_TOP_CHATS`, `GAP_SCAN_MESSAGES_PER_CHAT`, `EVOLUTION_RETENTION_DAYS`, `EVOLUTION_MEM_CAP_MB`, `EVOLUTION_MEM_THRESHOLD_PCT`, `EVOLUTION_CONTAINER_NAME`, `ON_DEMAND_MEDIA_ONLY`, `INLINE_WEBHOOK_PROCESSING`, `ROUTING_TTL_SECONDS`, `GATEWAY_IDLE_SLEEP_SECONDS`, `GATEWAY_SLEEPING_SCAN_INTERVAL_SECONDS`, `DISABLE_CLEANUP_SCHEDULER`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `REDIS_PASSWORD`, `VITE_API_BASE_URL`, `VITE_DEV_CONSOLE_API_KEY`.

## Data & DB
- **Own DB (`crm_mirror`)**: `agent_instances` (`AgentInstance`), `mirrored_chats` (`MirroredChat`), `mirrored_messages` (`MirroredMessage`), `sync_diagnostic_logs` (`SyncDiagnosticLog`). Bootstrapped via `db.create_all()` under PG advisory lock `84729103` (no Alembic migrations).
- **Cross-DB**: `nightly_evolution_db_cleanup()` reads/deletes rows in Evolution's `evolution_db` (`"Message"`, `"Instance"`).
- **Migrations needed**: Add Alembic migrations if promoted to a shared Basitix Core service.

## Coupling
- **Imports from main `app/`**: **None** — completely decoupled codebase; only shares the Evolution API container port (`127.0.0.1:8080`) if run alongside the main CRM.
- **Main `app/` imports from it**: None.
- **App-specific logic mixed in**: Minimal (`MirroredChat.lead_tag`, `sender_role` enum `CUSTOMER|AGENT_PHONE|CRM_API`, role headers `DEV|OWNER|AGENT`).
- **Global state**: `config.py:settings` (evaluated at import time), `_redis_client` singleton, `app.py:_cleanup_scheduler_started` thread flag, `celery_app.py:_flask_app`.

## Configuration today
- **100% Env-driven**: via `.env.production` (`env_file`) and `docker-compose.yml` overrides. No DB-backed settings UI.
- **Hard-coded**: PG advisory lock ID `84729103`, Redis channel `dev_monitor:events`, fallback key `wa_mirror:webhook_fallback`, `STORE_MESSAGES=false` / `DATABASE_SAVE_DATA_*=false` in `docker-compose.yml`.

## Extraction rating (1-5 each, with a one-line justification)
- **Separability: 5/5** — Already a standalone microservice with zero code imports from `app/`.
- **Editability: 3/5** — Clean modular Python files, but duplicates `app/integrations/evolution.py` heavily and lacks Alembic migrations.
- **Configurability: 4/5** — Nearly every operational knob is exposed via typed `Settings` env vars, though `docker-compose.yml` overrides several flags.
- **Test coverage / verifiability: 3/5** — 10 tests in `whatsapp_gateway/tests/test_mirror_gateway.py`, but they run only against SQLite (PostgreSQL `pg_insert`/`jsonb ||`, Redis SSE, and Celery tasks are untested; static audit did not execute tests).
- **Overall Core-readiness: 3.75/5**

## Extraction plan
1. **Architectural decision first**: Consolidate `whatsapp_gateway/backend/` and `app/integrations/evolution.py` so Basitix Core maintains **one** Evolution client, Baileys parser, and disconnect recovery matrix rather than two diverging implementations.
2. Promote `whatsapp_gateway/evolution/` (Dockerfile + Baileys patch) into `infra/evolution-api/` as a shared runtime image for CRM, POS, and Teacher apps.
3. Extract `evolution_client.py`, `message_parser.py`, `routing_store.py`, and `recovery_manager.py` into `packages/py-core/basitix_core/whatsapp/evolution/`, or run `whatsapp_gateway` as a shared multi-tenant Basitix Gateway service emitting normalized webhooks to each app.
4. Proposed public interface (if library-extracted):
   ```python
   class MirrorGateway:
       def __init__(self, cfg: GatewayConfig, db_session_factory, redis_client): ...
       def handle_webhook(self, event_slug: str | None, raw_body: bytes, headers: Mapping[str, str]) -> tuple[dict, int]: ...
       def scan_gaps(self, instance_name: str, top_chats: int = 20) -> dict: ...
       def handle_disconnect(self, instance_name: str, status_code: int | None) -> RecoveryAction: ...
   ```
5. **Extension points**: Pluggable tenant/webhook forwarder, auth middleware replacing header-trusted `X-Role`, Alembic migration pack.

## Risks & blockers
- **Missing Celery containers in Compose**: `docker-compose.yml` omits Celery worker and Beat services, so scheduled reconnects, zombie socket watchdogs, gap scans, and Redis fallback drains never execute in default deployment.
- **Conflicting Evolution storage flags**: `STORE_MESSAGES=false` / `DATABASE_SAVE_DATA_*=false` in `docker-compose.yml` contradicts `gap_scanner.py` (`/chat/findMessages`) and `nightly_evolution_db_cleanup()`.
- **Insecure Dev Console auth**: Fail-open when `DEV_CONSOLE_API_KEY` or `WEBHOOK_SHARED_SECRET` is empty; accepts `?api_key=` in query strings; trusts client-supplied `X-Role` / `X-Agent-Id` headers without auth; `VITE_DEV_CONSOLE_API_KEY` is baked into frontend bundle; `CORS_ORIGINS` defaults to `*`.
- **Baileys RC patch maintenance**: `baileys@7.0.0-rc14` + `patch-package` diff can break on any WhatsApp Web protocol change or upstream Evolution upgrade.

## Effort
**M** (to harden and publish as shared service) / **L** (to unify with [evolution-api.md](./evolution-api.md)). Independent of CRM modules; precedes unifying Evolution across apps.
