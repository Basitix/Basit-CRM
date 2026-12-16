# Unified Messaging & Conversation Orchestration

## Purpose
Unifies Evolution API and Meta Cloud API behind a single conversation, message, media, read-sync, RBAC visibility, and REST API layer for inbox operations, outbound queueing, and webhook ingestion.

## Where it lives
- `app/messaging.py` (2,008 lines — ingestion, visibility, read reconciliation, outbound enqueueing, media download, serialization, `process_pending`)
- `app/routes/whatsapp.py` (1,309 lines — `/api/whatsapp/*` webhooks, inbox CRUD, media serving, quick waitlist, FB post gallery, Evolution line self-service, cost usage)
- `app/static/js/whatsapp.js` (3,004 lines), `app/static/js/cost.js` (80 lines), `app/static/js/components/ChatView.js` (1,475 lines), `app/static/js/components/ClientList.js` (466 lines), `app/static/js/components/MessageBubble.js` (169 lines)
- Models in `app/models.py`: `WhatsAppPhoneNumber`, `ClientContact`, `Conversation`, `ConversationAssignment`, `Message`, `MessageMedia`, `MessageStatusEvent`

## How it works
- **Inbound**: Meta webhooks (`routes/whatsapp.py:_receive_shared`/`_receive`) call `messaging.ingest()` → `ingest_message()`; Evolution webhooks (`evolution.py:ingest_records_for_line()`) also call `ingest_message()`. Handles idempotent upsert by `(conversation_id, provider_message_id)`, contact/conversation creation, unread counters, read-state reconciliation (`reconcile_conversation_read_state()`), anomaly scanning, 3-second debounced `AIProcessingRun` creation, link preview queueing, Facebook lead attribution, and inquiry attribution.
- **Outbound**: `send_message()` and `send_media_bytes()` check RBAC (`can_send()`), Meta 24h window (`WINDOW`), and active AI processing locks, dismiss pending AI decisions, store local outbound media, and delegate delivery exclusively to [evolution-anti-ban-outbound-queue.md](./evolution-anti-ban-outbound-queue.md). `forward_property_to_conversation()` batches a CRM property's ad text and media.
- **Background orchestration**: `process_pending(limit=10)` runs 5 sequential batches: `link_analysis.process_pending`, `messaging.process_media`, `ai.process_runs`, `outbound_queue.process_outbound_jobs`, and `clients_service.process_morning_viewing_notifications`.
- **HTTP & UI**: `routes/whatsapp.py` exposes ~35 endpoints covering webhooks, inbox listing/filtering, read receipts, media upload/Range streaming, cost usage (`/usage`), diagnostics (`/diagnostics`), self-service QR setup (`/my-line/*`), plus CRM-specific `/conversations/<cid>/waitlist` and `/facebook-posts/*`.

## External dependencies
- **Libraries**: `Flask`, `SQLAlchemy`, `zoneinfo` (`Africa/Cairo`), stdlib (`hmac`, `hashlib`, `uuid`, `pathlib`, `functools.lru_cache`).
- **Env vars**: `WHATSAPP_MEDIA_MAX_MB` (default `16`), `WHATSAPP_COST_PER_MESSAGE_USD`, `WHATSAPP_COST_TEXT_USD`, `WHATSAPP_COST_TEMPLATE_USD`, `WHATSAPP_COST_RECEIVED_USD`.
- **Flask config**: `MEDIA_DIR`, `TESTING`, `OUTBOUND_QUEUE_ASYNC_ONLY`.

## Data & DB
- **Reads/Writes**: `whatsapp_phone_numbers`, `client_contacts`, `conversations`, `conversation_assignments`, `messages`, `message_media`, `message_status_events`, `media_jobs`, `media_pending_deletions`, `link_preview_cache`, `facebook_posts`, `leads`, `central_properties`, `property_media`, `property_inquiries`, `ai_processing_runs`, `ai_response_decisions`, `outbound_jobs`, `customer_requirements`, `requirement_changes`, `activity_events`, `user_accounts`, `application_settings`.
- **Migrations needed**: Split generic messaging tables (`channels`, `contacts`, `conversations`, `messages`, `message_media`, `message_status_events`) from CRM tables (`leads`, `central_properties`, `customer_requirements`, `property_inquiries`) using extension hooks or foreign-key adapters.

## Coupling
- **Imports from app**: Nearly every subsystem — `evolution`, `whatsapp`, `outbound_queue`, `outbound_config`, `link_analysis`, `media_store`, `media_lifecycle`, `ai`, `clients_service`, `agents_data`, `properties`, `leads`, `workflow`, `services`, `permissions`, `secrets_store`, `errors`.
- **App imports from it**: `worker.py`, `ai.py`, `outbound_queue.py`, `clients_service.py`, `agents_metrics.py`, `workflow.py`, `link_analysis.py`, `offline_policy.py`, `evolution.py`, and 5 route modules.
- **CRM-specific logic mixed in**: Property forwarding (`CentralProperty`/`PropertyMedia`), property code scanning, Facebook lead attribution (`Lead.property_id`), cross-agent `ClientConflict` ownership, `CustomerRequirement` quick waitlist (validating `app/static/data/egypt-locations.json`), `PropertyInquiry` analytics, and `clients_service.process_morning_viewing_notifications` inside `process_pending()`.
- **Hard-coded values**: `WEBHOOK_MAX_BYTES = 2MB`, `WINDOW = 24h`, AI burst debounce `3s`, max 20 upload files, 15MB image / 64MB video limits, 3 media download retries, `Africa/Cairo` timezone.
- **Global state**: `@lru_cache(maxsize=1)` on `_egypt_locations_index()` in `routes/whatsapp.py`.

## Configuration today
- **DB (`ApplicationSetting` & `UserAccount.settings`)**: `whatsapp_visibility` (`assigned|all_agents`), `wa_webhook_issues`, `wa_last_error`, `wa_last_webhook_at*`, `wa_last_chat*`, `wa_owner_inbox`.
- **Env**: `WHATSAPP_MEDIA_MAX_MB`, `WHATSAPP_COST_*_USD`.
- **Hard-coded**: Debounce intervals, media caps, timezone, RBAC visibility semantics.

## Extraction rating (1-5 each, with a one-line justification)
- **Separability: 2/5** — Acts as the central CRM integration hub; deeply intertwines generic chat/inbox logic with real-estate properties, waitlist, conflicts, inquiries, and AI.
- **Editability: 2/5** — 2,008-line `messaging.py` + 1,309-line `routes/whatsapp.py` + 3,004-line `whatsapp.js` with duplicated webhook/media/send-line boilerplate.
- **Configurability: 3/5** — Provider switching, visibility mode, and cost rates are configurable, but timezone, debounce, media caps, and pipeline stages are hard-coded.
- **Test coverage / verifiability: 4/5** — Strongly covered across 77+ tests in `tests/test_whatsapp.py`, `test_agent_lines.py`, `test_whatsapp_media_send_and_property_forward.py`, and `test_whatsapp_notifications_and_read_sync.py` (static audit did not run `pytest`).
- **Overall Core-readiness: 2.75/5**

## Extraction plan
1. Extract a clean generic messaging core into `packages/py-core/basitix_core/messaging/` (`models.py`, `inbox_service.py`, `webhook_router.py`, `media_ingest.py`) that owns only channels/lines, contacts, conversations, messages, statuses, media, and visibility scopes.
2. Replace inline calls to `ai`, `link_analysis`, `clients_service`, `agents_data`, and `leads` with an event-hook bus (`on_inbound_message`, `on_outbound_message`, `on_status_update`, `on_conversation_read`).
3. Keep CRM-specific endpoints (`/forward-property`, `/waitlist`, `/facebook-posts/*`) in the CRM app's own blueprint.
4. Remove `process_pending()`'s hard-coded 5-step pipeline and register each job directly with [background-worker-scheduler.md](./background-worker-scheduler.md).
5. Proposed public interface:
   ```python
   class MessagingService:
       def __init__(self, cfg: MessagingConfig, outbound: OutboundQueueService, hooks: MessagingHooks): ...
       def ingest_message(self, line_id: int, normalized: IncomingMessage) -> Message: ...
       def ingest_status(self, status_event: StatusEvent) -> None: ...
       def send_text(self, actor, conversation_id: int, body: str, **opts) -> Message: ...
       def send_media(self, actor, conversation_id: int, file_bytes: bytes, mime: str, **opts) -> Message: ...
       def mark_read(self, actor, conversation_id: int) -> None: ...
       def list_conversations(self, actor, filters: ConversationFilter) -> Page[Conversation]: ...
   ```
6. **Extension points**: `MessagingHooks` (AI, link scraper, CRM lead attribution, analytics), `ConversationVisibilityPolicy`, `MessageSerializer` enrichers.

## Risks & blockers
- **Synchronous image fetch in request thread**: `routes/whatsapp.py:facebook_post_image()` downloads uncached remote images synchronously (up to 6s) on one of 6 Waitress worker threads.
- **Duplicated persistence paths**: `messaging.process_media()` duplicates Evolution media validation/storage from `evolution._persist_downloaded_media_bytes()`; `_receive_shared()` duplicates `_receive()`.
- **Offline contradiction in frontend**: `ChatView.js` still maintains a legacy `optimisticQueue` checking `navigator.onLine` instead of honoring the read-only offline contract in [offline-storage-indexeddb-and-owner-crypto.md](./offline-storage-indexeddb-and-owner-crypto.md).

## Effort
**L** — Must follow [whatsapp-cloud-api.md](./whatsapp-cloud-api.md), [evolution-api.md](./evolution-api.md), [evolution-anti-ban-outbound-queue.md](./evolution-anti-ban-outbound-queue.md), and [media-storage-and-lifecycle.md](./media-storage-and-lifecycle.md).
