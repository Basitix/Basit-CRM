# Evolution API (WhatsApp) Integration

## Purpose
Provides unofficial WhatsApp Web / Baileys connectivity via Evolution API v2 for per-account QR pairing, passive message mirroring, outbound text/media delivery, deterministic `@lid`-to-phone resolution, forever archival, contact avatar caching, and resource-aware Auto-Sleep polling.

## Where it lives
- `app/integrations/evolution.py` (4,408 lines — HTTP client, webhook ingestion, parsing, LID mapping, media/avatar sync, Auto-Sleep)
- `scripts/merge_split_lid_conversations.py` (413 lines — historical split `@lid` reconciliation CLI)
- `infra/windows/restart-evolution.ps1`, `infra/windows/register-scheduled-task.ps1`, `infra/windows/apply-wsl-limits.ps1`, `infra/windows/.wslconfig` (host memory/V8 defrag ops)
- Related routes & orchestration: [messaging-orchestration.md](./messaging-orchestration.md) (`app/routes/whatsapp.py`, `app/messaging.py`)
- Related anti-ban queue: [evolution-anti-ban-outbound-queue.md](./evolution-anti-ban-outbound-queue.md)
- Parallel standalone gateway: [whatsapp-mirror-gateway.md](./whatsapp-mirror-gateway.md)

## How it works
- **Provisioning & Lifecycle**: `ensure_line_for_account()`, `provision_line()`, `refresh_qr_or_status()`, `logout_line()`, `check_connection_state()`, `ensure_instance_webhook()`, and route helpers (`provision_for_route()`, `qr_for_route()`, `sync_for_route()`, `logout_for_route()`) manage per-agent Evolution instances and webhook registration.
- **Inbound Webhook Ledger**: `handle_webhook_payload()` persists raw payloads to `EvolutionWebhookEvent` first, then executes `_dispatch_webhook_payload()` in a nested savepoint (`begin_nested()`). Failures remain in the ledger (`failed`) for replay via `retry_failed_webhook_events()`. Dispatches `QRCODE_UPDATED`, `CONNECTION_UPDATE` (401/403/411 logout, 440 split-brain, 408/428/500/515 reconnect), `MESSAGES_UPSERT`/`SEND_MESSAGE`, `MESSAGES_SET` (100-item chunks), `MESSAGES_UPDATE` (ACKs, edits, revokes), `MESSAGES_DELETE` (soft-marks `meta["deleted_on_whatsapp"]`), and `CONTACTS_*`/`CHATS_*`.
- **Parsing & LID Resolution**: `_unwrap_baileys_message()`, `parse_protocol_action()`, `parse_evolution_record()`, `_extract_context_info()`, `_learn_lid_mappings_from_batch()`, and `record_lid_mapping()` unwrap Baileys messages and deterministically link `@lid` JIDs to phone numbers (alt JIDs, shared `provider_message_id`, quoted `stanzaId`; never `pushName`), triggering `clients_service.merge_lid_contact_into_phone()`.
- **Outbound, Media & Auto-Sleep**: `send_text_with_response()`, `send_media_with_response()`, `verify_whatsapp_number()`, `mark_chat_read()`, `send_presence()` serve the outbound queue; `ensure_media_downloaded_on_demand()`, `archive_pending_media()`, and `sync_contact_avatar()` manage media/PFPs; `wake_line()`, `sleep_line()`, and `sync_connected_lines()` throttle background sync.

## External dependencies
- **Third-party API**: Evolution API v2 HTTP endpoints (`/instance/*`, `/settings/set/*`, `/webhook/*`, `/message/sendText|sendMedia`, `/chat/whatsappNumbers|markMessageAsRead|sendPresence|getBase64FromMediaMessage|findMessages|findChats|findContacts|fetchProfilePictureUrl`).
- **Libraries**: `requests`, optional `orjson`, optional `redis` (lazy import), `SQLAlchemy` (PostgreSQL `INSERT ... ON CONFLICT`), stdlib `fcntl`/`socket` (Docker bridge IP discovery).
- **Env vars**: `EVOLUTION_API_BASE_URL`, `EVOLUTION_API_KEY`, `WEBHOOK_SHARED_SECRET`, `EVOLUTION_CRM_WEBHOOK_URL`, `MM_DOCKER_HOST_ALIAS`, `REDIS_URL`, `EVOLUTION_IDLE_SLEEP_SECONDS`, `EVOLUTION_AWAKE_SYNC_INTERVAL_SECONDS`, `EVOLUTION_SLEEPING_SYNC_INTERVAL_SECONDS`, `EVOLUTION_WEBHOOK_REPAIR_INTERVAL_SECONDS`, `EVOLUTION_SYNC_FULL_HISTORY`, `EVOLUTION_MAX_HISTORY_DAYS`.
- **Secrets (`AppSecret`)**: `evolution_api_key`, `evolution_webhook_secret` (see [secrets-and-settings.md](./secrets-and-settings.md)).
- **Rate limits & costs**: Zero per-message API fee; constrained by WhatsApp Web anti-ban limits enforced via [evolution-anti-ban-outbound-queue.md](./evolution-anti-ban-outbound-queue.md).

## Data & DB
- **Reads/Writes**: `whatsapp_phone_numbers` (`WhatsAppPhoneNumber`), `evolution_webhook_events` (`EvolutionWebhookEvent`), `whatsapp_lid_mappings` (`WhatsAppLidMapping`), `application_settings` (`wa_line_{id}_*`, `evo_inst_owner_*`, `wa_lid_only_*`, `wa_last_webhook_at*`, `whatsapp_provider`, `evolution_base_url`, `evolution_webhook_url`, `evolution_max_history_days`), `app_secrets`, `client_contacts`, `conversations`, `messages`, `message_media`, `outbound_jobs`, `sync_checkpoints`, `user_accounts`.
- **Migrations needed**: Isolate `evolution_webhook_events`, `whatsapp_lid_mappings`, and structured per-line connection state into Core messaging tables instead of scattering ~15 dynamic keys per line in `application_settings`.

## Coupling
- **Imports from app**: `services`, `extensions.db`, `models.*`, `integrations.whatsapp.WhatsAppError`; lazy imports of `outbound_config`, `outbound_queue`, `agents_data`, `clients_service`, `secrets_store`, `link_analysis` (including private `_validated_image_bytes` at L1775), `media_store`, `media_lifecycle`, `messaging`, `errors.ApiError`.
- **App imports from it**: `messaging.py`, `routes/whatsapp.py`, `routes/developer.py`, `outbound_queue.py`, `worker.py`, `ai.py`, `ops.py`, `services.py`, `clients_service.py`, `media_maintenance.py`, `scripts/merge_split_lid_conversations.py`.
- **Hard-coded values**: Default base URL `http://127.0.0.1:8080`, placeholder secret strings, port `5000` in default webhook URL, `ROUTING_TTL_SECONDS = 86400`, `MAX_WEBHOOK_ATTEMPTS = 5`, `MAX_MEDIA_ARCHIVE_ATTEMPTS = 5`, `_MAX_AVATAR_BYTES = 2MB`, 12s/18s QR cache TTLs, 600s echo dedup window, `phone_number_id = f"evo:{instance_name}"[:40]`.
- **App-specific logic mixed in**: `ingest_records_for_line()` calls `agents_data` checkpoints/inquiries, `link_analysis.extract_all_property_ids()`, `outbound_queue` echo reconciliation, and `clients_service.merge_lid_contact_into_phone()`; `normalize_egypt_phone()` hardcodes Egyptian `010/011/012/015` prefixes; route wrappers raise `ApiError` and commit DB transactions directly.
- **Global state**: `PASSIVE_MIRROR_SETTINGS` evaluates `_sync_full_history_enabled()` once at import time; `_DEFAULT_REQUEST`/`_DEFAULT_SEND_MESSAGE`/`_DEFAULT_SEND_MEDIA` sentinels for test monkeypatch detection.

## Configuration today
- **DB (`ApplicationSetting` / `AppSecret`) > Env > Hard-coded**: `whatsapp_provider`, `evolution_base_url`, `evolution_webhook_url`, `evolution_max_history_days`, `evolution_api_key`, `evolution_webhook_secret`.
- **Env only**: `EVOLUTION_IDLE_SLEEP_SECONDS` (600), `EVOLUTION_AWAKE_SYNC_INTERVAL_SECONDS` (60), `EVOLUTION_SLEEPING_SYNC_INTERVAL_SECONDS` (1800), `EVOLUTION_WEBHOOK_REPAIR_INTERVAL_SECONDS` (3600), `EVOLUTION_SYNC_FULL_HISTORY`, `MM_DOCKER_HOST_ALIAS`, `REDIS_URL`.
- **Hard-coded**: Retry caps, QR cache TTLs, avatar size cap, Egypt phone normalization, `byEvents=False`, webhook event list.

## Extraction rating (1-5 each, with a one-line justification)
- **Separability: 2/5** — `app/integrations/evolution.py` is a 4,408-line monolith mixing raw Evolution HTTP transport, Baileys parsing, Flask route helpers, `agents_data` checkpoints, `clients_service` merges, and `outbound_queue` hooks.
- **Editability: 2/5** — High regression surface across webhook ingestion, LID merging, and DB-setting key sprawl (`wa_line_{id}_*`); changes frequently ripple into `messaging.py` and `outbound_queue.py`.
- **Configurability: 3/5** — Connection URLs, secrets, and polling intervals are configurable via DB/env, but Egypt phone rules, retry caps, event lists, and mirror flags are hard-coded.
- **Test coverage / verifiability: 4/5** — 28+ dedicated tests across `tests/test_whatsapp_evolution.py`, `test_whatsapp_evolution_forever.py`, `test_whatsapp_evolution_lid_merge.py`, `test_whatsapp_media_send_and_property_forward.py`, and `test_whatsapp_notifications_and_read_sync.py` (all HTTP-mocked; static audit did not execute `pytest` or live Baileys).
- **Overall Core-readiness: 2.75/5**

## Extraction plan
1. Split `app/integrations/evolution.py` into three layers inside `packages/py-core/basitix_core/whatsapp/evolution/`:
   - `client.py`: pure stateless HTTP client (`EvolutionClient`) with connection pooling (replacing per-call Redis TCP opens and coupling to `WhatsAppError`).
   - `parser.py`: pure Baileys payload unwrapping, protocol actions, and LID extraction (consolidating duplicated logic from [whatsapp-mirror-gateway.md](./whatsapp-mirror-gateway.md)).
   - `adapter.py`: webhook ledger, LID store, Auto-Sleep, and media downloader driven by injected repositories and event callbacks.
2. Replace direct calls to `agents_data`, `clients_service`, `link_analysis`, and `outbound_queue` with typed lifecycle hooks (`on_message_ingested`, `on_lid_resolved`, `on_connection_state_changed`, `on_outbound_echo`).
3. Move per-line state out of `application_settings` into a dedicated `evolution_line_states` table.
4. Proposed public interface:
   ```python
   @dataclass(frozen=True)
   class EvolutionConfig:
       base_url: str
       api_key: str
       webhook_url: str
       webhook_secret: str
       redis_url: str | None = None
       default_country_code: str = "20"
       idle_sleep_seconds: int = 600
       max_history_days: int = 14
       sync_full_history: bool = False

   class EvolutionClient:
       def __init__(self, cfg: EvolutionConfig, http_session: requests.Session | None = None): ...
       def provision_instance(self, instance_name: str, webhook_events: Sequence[str]) -> dict: ...
       def connect_qr(self, instance_name: str) -> dict: ...
       def connection_state(self, instance_name: str) -> str: ...
       def send_text(self, instance_name: str, recipient: str, text: str, **opts) -> dict: ...
       def send_media(self, instance_name: str, recipient: str, media_b64: str, mime: str, **opts) -> dict: ...
       def verify_number(self, instance_name: str, phone: str) -> bool: ...
       def mark_read(self, instance_name: str, keys: list[dict]) -> None: ...
       def send_presence(self, instance_name: str, recipient: str, presence: str, delay_ms: int) -> None: ...
       def download_media_base64(self, instance_name: str, message_key: dict) -> bytes: ...
   ```
5. **Extension points**: `PhoneNormalizer` strategy (Egypt vs other locales), `MediaArchiver` protocol, `LidMergeHandler` callback, `WebhookLedgerStore` repository.

## Risks & blockers
- **Fail-open webhook auth**: `verify_webhook_secret()` returns `True` when `webhook_secret` is empty or equals `DEFAULT_WEBHOOK_SECRET_PLACEHOLDER`, and does not perform HMAC body signing.
- **Unofficial Baileys ban & protocol fragility**: Active sends, `whatsappNumbers`, `sendPresence`, and `markMessageAsRead` risk WhatsApp bans/logouts; `routes/whatsapp.py:mark_read()` invokes `mark_chat_read()` without target validation.
- **Conflicting Evolution deployment config**: `whatsapp_gateway/docker-compose.yml` disables Evolution storage (`STORE_MESSAGES=false`, `STORE_CHATS=false`), which breaks `/chat/findMessages` & `/chat/findChats` used by `sync_line_messages()`.
- **Performance bottlenecks**: `_redis_setex_route()` / `_redis_get_route()` open and close a fresh TCP connection on every message; `resolve_line_for_instance()` falls back to full-table `WhatsAppPhoneNumber.query.all()` scans.
- **ID truncation & PG lock-in**: `phone_number_id = f"evo:{instance_name}"[:40]` risks collisions; `record_lid_mapping()` uses PostgreSQL-only `ON CONFLICT`.

## Effort
**L** — Depends on extracting [secrets-and-settings.md](./secrets-and-settings.md), [media-storage-and-lifecycle.md](./media-storage-and-lifecycle.md), and consolidating with [whatsapp-mirror-gateway.md](./whatsapp-mirror-gateway.md) and [evolution-anti-ban-outbound-queue.md](./evolution-anti-ban-outbound-queue.md).
