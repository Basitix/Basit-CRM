# Basitix Core — Architecture Extraction Audit Summary

**Scope**: Read-only architectural audit of the Basitix CRM codebase (`app/`, `whatsapp_gateway/`, `core/corebrain/`, `desktop/`, `scripts/`, `infra/`, `migrations/`, `tests/`).  
**Verification note**: Every rating and finding is grounded in direct file inspection (cited per report). Because this is a read-only static audit, `pytest`, Node UI tests, and live external APIs (Evolution/Baileys, Meta Cloud, Gemini, Bright Data) were **not executed**; test-coverage scores reflect inspected test files and explicitly note observed test drift or gaps.

---

## System Inventory & Core-Readiness Matrix

*(Readiness = arithmetic average of Separability, Editability, Configurability, and Test Coverage; see each linked file for test-coverage scores and line-level evidence.)*

| System | Files | Separability | Editability | Configurability | Readiness | Effort |
|---|---|---:|---:|---:|---:|---|
| [CoreBrain Activity Indicator](./corebrain-activity-indicator.md) *(undiscovered)* | `core/corebrain/*` | 5 | 5 | 4 | **4.75** | S |
| [Official Meta (WhatsApp Cloud) API](./whatsapp-cloud-api.md) | `app/integrations/whatsapp.py`, `app/routes/whatsapp.py`, `app/static/js/cost.js` | 5 | 5 | 4 | **4.50** | S |
| [Encrypted Secrets Store & App Settings](./secrets-and-settings.md) *(undiscovered)* | `app/secrets_store.py`, `app/services.py`, `app/models.py` | 5 | 4 | 4 | **4.25** | S |
| [Optimistic Versioning, Soft-Delete & Audit/ChangeLog](./versioning-audit-and-changelog.md) *(undiscovered)* | `app/versioning.py`, `app/services.py`, `app/routes/admin.py` | 5 | 5 | 3 | **4.25** | S |
| [Zero-Dependency Excel Export](./excel-export.md) *(undiscovered)* | `app/excel.py` | 5 | 5 | 3 | **4.25** | S |
| [Media Storage, Optimization Lifecycle & Maintenance](./media-storage-and-lifecycle.md) | `app/media_store.py`, `app/media_lifecycle.py`, `app/media_maintenance.py`, `app/routes/media_admin.py`, `app/static/js/{media,devmedia}.js` | 4 | 4 | 4 | **4.25** | S / M |
| [Bright Data API (Facebook Post Scraper)](./brightdata-api.md) | `app/integrations/brightdata.py`, `app/routes/developer.py` | 4 | 4 | 4 | **4.00** | S |
| [Gemini LLM API Client](./gemini-api-client.md) | `app/integrations/gemini.py`, `app/routes/ai.py` | 5 | 4 | 3 | **3.75** | S |
| [Standalone WhatsApp Mirror Gateway](./whatsapp-mirror-gateway.md) *(undiscovered)* | `whatsapp_gateway/**` (Docker, Flask, Celery, Baileys patch, React) | 5 | 3 | 4 | **3.75** | M / L |
| [Anti-Ban Layer & Outbound Queue](./evolution-anti-ban-outbound-queue.md) | `app/outbound_config.py`, `app/outbound_queue.py`, `app/models.py` | 3 | 3 | 4 | **3.50** | M–L |
| [Observability, Ops, Backup/Restore, CLI & Errors](./observability-ops-and-backup.md) *(undiscovered)* | `app/{errors,log_buffer,api_trace,ops,cli}.py`, `app/routes/developer.py`, `app/static/js/{devlog,developer}.js` | 4 | 4 | 3 | **3.50** | S / M |
| [Roles & Permissions](./roles-and-permissions.md) | `app/permissions.py`, `app/auth.py`, `app/models.py` | 4 | 4 | 2 | **3.25** | S |
| [Auth System (Sessions, CSRF, Lockout, Accounts)](./auth-system.md) | `app/auth.py`, `app/routes/{auth,accounts}.py`, `app/services.py`, `app/static/js/{api,accounts}.js` | 3 | 3 | 3 | **3.25** | M |
| [Custom Fields Engine & Atomic ID Allocator](./custom-fields-and-id-allocator.md) *(undiscovered)* | `app/services.py`, `app/properties.py`, `app/routes/properties.py` | 3 | 3 | 4 | **3.25** | S / M |
| [Notifications, Activity Feed, Announcements & Updates](./notifications-activity-and-updates.md) | `app/workflow.py`, `app/routes/{work,updates}.py`, `app/static/js/{notifications,updates}.js` | 3 | 3 | 3 | **3.25** | M |
| [Arabic Text Utilities](./arabic-text-utils.md) *(undiscovered)* | `app/arabic_utils.py` | 4 | 5 | 2 | **3.25** | S |
| [PWA, App Shell & Service Worker](./pwa-and-service-worker.md) | `app/static/{sw.js,manifest.webmanifest,offline.html}`, `app/static/js/pwa.js`, `app/__init__.py` | 4 | 3 | 2 | **3.25** | S |
| [Frontend UI Library, API Client, Routing, i18n & Theme](./frontend-ui-library-i18n-and-routing.md) *(undiscovered)* | `app/static/js/components/*`, `app/static/js/{api,routing,i18n,ar_dict,theme,number-format,ui}.js`, `app/static/css/*` | 4 | 3 | 3 | **3.25** | M |
| [Desktop Wrapper (PyWebView)](./desktop-wrapper.md) *(undiscovered)* | `desktop/main.py` | 5 | 5 | 2 | **3.25** | S |
| [Tasks, Checklists, Drafts & Personal Notes](./tasks-and-notes.md) *(undiscovered)* | `app/workflow.py`, `app/routes/work.py`, `app/static/js/work.js` | 4 | 3 | 2 | **3.00** | S–M |
| [Evolution API (WhatsApp) Integration](./evolution-api.md) | `app/integrations/evolution.py`, `scripts/merge_split_lid_conversations.py`, `infra/windows/*` | 2 | 2 | 3 | **2.75** | L |
| [Unified Messaging & Conversation Orchestration](./messaging-orchestration.md) | `app/messaging.py`, `app/routes/whatsapp.py`, `app/static/js/whatsapp.js` | 2 | 2 | 3 | **2.75** | L |
| [Link Scraper & Preview Analyzer](./link-scraper.md) | `app/link_analysis.py`, `app/leads.py` | 3 | 3 | 1 | **2.75** | M |
| [AI Inbound Filtering & Auto-Reply Pipeline](./ai-filtering-and-reply-pipeline.md) | `app/ai.py`, `app/ai_{parser,pending,presenter}.py`, `app/routes/ai.py` | 2 | 2 | 3 | **2.75** | M |
| [Offline Tier (Policy, Phone Scanner, IndexedDB, LocalStorage, Owner Crypto)](./offline-storage-indexeddb-and-owner-crypto.md) | `app/{offline_policy,phone_scanner}.py`, `app/routes/offline.py`, `app/static/js/{offlineStore,ownerCrypto,dataLayer}.js` | 3 | 2 | 3 | **2.75** | L |
| [CoreChat AI Copilot](./corechat-copilot.md) *(undiscovered)* | `app/corechat/*`, `app/routes/corechat.py`, `app/static/js/corechat.js` | 2 | 2 | 2 | **2.50** | M |
| [Property Search Engine & Feasibility Cache](./search-and-feasibility-engine.md) *(undiscovered)* | `app/search_engine.py`, `app/search_feasibility.py` | 1 | 3 | 1 | **2.50** | N/A (Keep) |
| [Demo Mode Sandbox & Demo Kit](./demo-mode.md) *(undiscovered)* | `app/demo_mode.py`, `demo-kit/*` | 2 | 2 | 2 | **2.25** | S |
| [Background Worker & In-Process Scheduler](./background-worker-scheduler.md) | `app/worker.py`, `run.py` | 3 | 3 | 1 | **2.25** | S |

---

## Recommended Extraction Order (Easiest & Most-Reused First)

### Wave 1 — Zero-Dependency Leaf Foundations (Immediate wins, ~1–2 weeks)
1. **Core Utilities (`packages/py-core/basitix_core/`):**
   - `errors.py`, `log_buffer.py`, `api_trace.py` ([observability-ops-and-backup.md](./observability-ops-and-backup.md)) — needed by every other module.
   - `secrets-and-settings` ([secrets-and-settings.md](./secrets-and-settings.md)) — unblocks every third-party integration (Gemini, WhatsApp, Evolution, Bright Data) and Auth.
   - `IdAllocator` (`allocate_id` + `IdCounter`, [custom-fields-and-id-allocator.md](./custom-fields-and-id-allocator.md)) — tiny, zero coupling, used by accounts, properties, POS orders, and Teacher enrollments.
   - `excel.py` ([excel-export.md](./excel-export.md)) & `arabic_utils.py` generic normalizer ([arabic-text-utils.md](./arabic-text-utils.md)) — zero-dependency pure functions immediately usable by CRM, POS, and Teacher.
   - `media_store.py` ([media-storage-and-lifecycle.md](./media-storage-and-lifecycle.md)) — DB-free path-safe AVIF/WebP image store.
2. **Frontend Leaf Primitives (`packages/ui/`):**
   - `core/corebrain/` ([corebrain-activity-indicator.md](./corebrain-activity-indicator.md)) — already isolated.
   - 21 zero-dependency UI primitives + `theme.js` + `number-format.js` + `DataTableState` ([frontend-ui-library-i18n-and-routing.md](./frontend-ui-library-i18n-and-routing.md)).
   - `pwa.js` + templated SW/Manifest generator ([pwa-and-service-worker.md](./pwa-and-service-worker.md)).
3. **Standalone API Clients (`packages/py-core/basitix_core/integrations/`):**
   - [whatsapp-cloud-api.md](./whatsapp-cloud-api.md) (4.50/5), [brightdata-api.md](./brightdata-api.md) (4.00/5), [gemini-api-client.md](./gemini-api-client.md) (3.75/5) — all stateless REST clients needing only config-object injection instead of direct `secrets_store` imports.

### Wave 2 — Core Platform Backbone (Shared by CRM, POS, Teacher)
4. **RBAC + Auth + Audit/Versioning**: Extract [roles-and-permissions.md](./roles-and-permissions.md) → [auth-system.md](./auth-system.md) (with multi-workspace support and lifecycle hooks) → [versioning-audit-and-changelog.md](./versioning-audit-and-changelog.md).
5. **Task Scheduler & Ops**: Build the lane-based `TaskScheduler` ([background-worker-scheduler.md](./background-worker-scheduler.md)) and `HealthCheckRegistry`/`BackupService` ([observability-ops-and-backup.md](./observability-ops-and-backup.md)), plus [desktop-wrapper.md](./desktop-wrapper.md) and the tiny [demo-mode.md](./demo-mode.md) middleware harness.
6. **Media Lifecycle, Notifications, Custom Fields, Tasks**: Extract [media-storage-and-lifecycle.md](./media-storage-and-lifecycle.md) (`media_lifecycle` + `media_maintenance`), [notifications-activity-and-updates.md](./notifications-activity-and-updates.md), [custom-fields-and-id-allocator.md](./custom-fields-and-id-allocator.md) (`CustomFieldsService`), and [tasks-and-notes.md](./tasks-and-notes.md).
7. **Frontend Platform Shell**: Consolidate `api.js`, `routing.js`, `DataTable.js`, `DateRangePicker.js`, and composable `i18n` into `packages/ui/`.

### Wave 3 — Heavy Stateful / Domain-Entangled Subsystems (Fix bugs & unify first)
8. **Link Scraper Core & AI Workflow Shell**: Extract `SafeHttpFetcher` + generic `LinkPreviewCache` ([link-scraper.md](./link-scraper.md)), generic `AIWorkflowEngine` / `CircuitBreaker` / approval queue ([ai-filtering-and-reply-pipeline.md](./ai-filtering-and-reply-pipeline.md)), and generic `CopilotEngine` + `CopilotWidget` ([corechat-copilot.md](./corechat-copilot.md)).
9. **Evolution + Mirror Gateway + Anti-Ban Queue + Messaging**: First decide on **one** Evolution architecture (consolidating [evolution-api.md](./evolution-api.md) and [whatsapp-mirror-gateway.md](./whatsapp-mirror-gateway.md)), fix the advisory-lock/UUID/reconcile bugs in [evolution-anti-ban-outbound-queue.md](./evolution-anti-ban-outbound-queue.md), then extract [messaging-orchestration.md](./messaging-orchestration.md) behind event hooks.
10. **Offline Tier**: Fix the auto-lock bypass and Python↔JS snapshot contract mismatches first, then extract `OfflineDevice`, `ownerCrypto` (`PinVault`), `indexedDbVault`, and `scopedStorage` ([offline-storage-indexeddb-and-owner-crypto.md](./offline-storage-indexeddb-and-owner-crypto.md)).

---

## Systems That Should Stay Inside the CRM App (and Why)

| Module / System | Files | Why it stays in CRM |
|---|---|---|
| **Properties, Inventories & Ad Formatter** | `app/properties.py`, `app/routes/properties.py`, `app/static/js/workspace.js` | Deeply real-estate specific (`CentralProperty`, bedrooms/area/down-payment/installments, HQ vs linked `InventoryEntry`, Egyptian governorates, `PropertyAccess`, `PropertyChange`). Only its embedded Custom Fields & ID Allocator belong in Core. |
| **Clients, Conflicts, Waitlist & Viewings** | `app/clients_service.py`, `app/routes/clients.py`, `app/leads.py`, `app/static/js/{clients,viewings}.js` | Brokerage-specific ownership (`primary_agent_id`, `ClientConflict` 24h alerts), buyer `CustomerRequirement` waitlist matching, and property `Viewing` (معاينة) scheduling/feedback. |
| **Property Assignments & Assigned Reach** | `app/assignments.py`, `app/assigned_reach.py`, `app/routes/assignments.py`, `app/static/js/{assignProperties,components/AssignedReachSection}.js` | Real-estate sales campaign batches (`AssignmentBatch`, `PropertyAssignment`) and append-only `ClientPropertyRecord` attribution analytics. |
| **Agents KPIs, Inquiries & Dashboard** | `app/agents_data.py`, `app/agents_metrics.py`, `app/routes/{agents,dashboard}.py`, `app/static/js/{agents,components/AgentTimelineChart}.js` | Rebuildable Facebook/WhatsApp `PropertyInquiry` 24h attribution, Cairo DST response-rate/latency KPIs, and brokerage dashboard views. |
| **Property Search & Feasibility Engine** | `app/search_engine.py`, `app/search_feasibility.py` | 100% real-estate fields, Egyptian compound clusters (`Mivida`, `Marassi`), and `CentralProperty` SQL tiers (see [search-and-feasibility-engine.md](./search-and-feasibility-engine.md)). |
| **Real-Estate AI Prompts, CoreChat Executors & CRM Snapshot Builders** | `app/ai.py` (domain logic), `app/ai_parser.py`, `app/corechat/{catalog,geo,copilot,executor,interpreter}.py`, `app/offline_policy.py` (CRM sections), `app/demo_mode.py` (CRM seed data), `app/static/js/ar_dict.js` (CRM copy) | Domain prompts, schemas, Egyptian geography, and synthetic fixtures must remain app-owned plugins registered onto Core engines. |

---

## Duplicated Code Across the Project (Core Candidates)

1. **Two full Evolution API / Baileys stacks**: `app/integrations/evolution.py` vs `whatsapp_gateway/backend/{evolution_client,instance_manager,message_parser,routing_store,recovery_manager,gap_scanner,webhook_ingestor}.py` duplicate REST clients, Baileys unwrapping, Redis routing, Auto-Sleep, disconnect matrices, and on-demand media proxying.
2. **Arabic text normalization (7 implementations)**: `app/arabic_utils.py`, `app/corechat/geo.py:norm_ar`, `app/corechat/interpreter.py:normalize_text`, `app/corechat/copilot.py`, `app/link_analysis.py:_normalize_match_text`, `app/phone_scanner.py`, `app/ai.py`, plus frontend `ownerCrypto.js` & `ui.js`.
3. **Timezone & UTC helpers (`_as_utc` + `ZoneInfo("Africa/Cairo")`)**: Reimplemented in 7+ backend files (`clients_service.py`, `assignments.py`, `assigned_reach.py`, `agents_data.py`, `agents_metrics.py`, `outbound_queue.py`, `routes/dashboard.py`, `workflow.py`, `routes/admin.py`, `messaging.py`) and 10+ frontend files (`api.js`, `updates.js`, `notifications.js`, `MessageBubble.js`, `media.js`, `whatsapp.js`, `DateRangePicker.js`, etc.) → extract `basitix_core/time.py` + `packages/ui/time.js`.
4. **Flask JSON body parsing (`_json()` / `_body()`)**: Copy-pasted across 12+ route files (`routes/{accounts,admin,ai,assignments,auth,clients,developer,media_admin,properties,whatsapp,work}.py` + `services._body()`) with inconsistent 400 vs `{}` error semantics → extract `basitix_core/http.py`.
5. **Pagination, multi-value query params & date-range bucketing**: Reimplemented with diverging rules in `properties.py`, `clients_service.py`, `assigned_reach.py`, `agents_metrics.py`, `routes/dashboard.py`, `routes/agents.py`, `workflow.py` → extract `basitix_core/pagination.py`.
6. **URL extraction & canonicalization (3 implementations)**: `app/link_analysis.py`, `app/leads.py`, and `app/integrations/brightdata.py:_canonical_match_key`.
7. **Media upload / validation / persistence (4 paths)**: `app/media_store.py`, `app/properties.py:add_media()`, `app/properties.py:add_field_media()`, and duplicated Evolution media persistence in `evolution.py` vs `messaging.py`.
8. **Integer-bounds DB setting updaters (3 copies)**: `services.set_auth_limits()`, `services.set_ai_limits()`, and `routes/media_admin.py:settings_put()`.
9. **Frontend UI duplication**: 3 toast systems (`Toast.js`, `media.js`, `notifications.js`), 4 modal/drawer stacks (`Overlay.js`, `api.js` drawer/confirm, ad-hoc `<dialog>`, `ui.js` floating menus), 4 SVG icon maps, 5 RTL/language helpers, and 3 overlapping full-body `MutationObserver`s.
10. **CRM-internal duplication**: `ai.py:search()` vs unused `search_engine.py:PropertySearchEngine`; 4 Egyptian geography tables (`geo.py`, `ai_parser.py`, `search_feasibility.py`, `interpreter.py`); 5 property-type synonym maps; `gemini.py` HTTP/candidate boilerplate between `generate_json` and `generate_with_tools`.

---

## Top 5 Risks

1. **Critical Credential, Secret & Access-Control Exposures**
   - Plaintext agent passwords are stored in `app_secrets` (`agent_pw:<code>`) and returned in cleartext on `GET /api/accounts` for owners (`app/services.py:276-278,317,435`).
   - `ops.backup()` writes plaintext `SECRET_KEY` into backup directories (and omits `MM_SECRETS_KEY`), while rotating `SECRET_KEY` without `MM_SECRETS_KEY` silently breaks all encrypted `app_secrets` (`app/ops.py:119-122`, `app/secrets_store.py`).
   - Fail-open webhook/console auth: Evolution webhook (`app/integrations/evolution.py:verify_webhook_secret`) and `whatsapp_gateway` accept unauthenticated traffic when secrets are unset/placeholder; `/api/fields/media/<stored_name>` allows any logged-in agent to read/delete any field file (`app/routes/properties.py:255-276`); `app/corechat/executor.py` leaks cross-agent analytics/demand data without role checks; `permissions.py:38` implicitly grants `developer` access to owner agent/client data.
2. **Critical SSRF & Security-Boundary Bypasses**
   - `app/link_analysis.py:657-675` (`_resolve_facebook_short_url`) follows arbitrary redirects via raw `requests.head(..., allow_redirects=True)` without `_public_destination` IP pinning (exploitable via `l.facebook.com/l.php?u=http://169.254.169.254/...`).
   - Owner offline auto-lock bypass (`app/static/js/app.js:394-398,841-844`) leaves decrypted owner data on screen after the 5-minute lock timer fires because `activeRouteBase` is not reset before `renderRoute()`.
   - In-memory, proxy-blind IP login rate limiter (`app/routes/auth.py:14-43`) shares `127.0.0.1` behind reverse proxies and leaves the `owner` account exempt from per-account lockout.
3. **Outbound Anti-Ban, Double-Send & WhatsApp Ban Fragility**
   - `app/outbound_queue.py:111-112` hashes only the first 8 bytes of `session_name` for PostgreSQL advisory locks (`"official:*"` and `"evo_line_*"` all collide).
   - Non-UUID `idempotency_key` (`f"{idem}:{idx}"` on multi-media sends) crashes PostgreSQL `UUID` PK `OutboundJob.id`; `reconcile_job()` falls back to `created_at` when `lease_expires_at` is `None`, risking double sends on delayed jobs; `cooldown_enabled=False`, `quiet_hours_enabled=False`, and disabled similarity variation weaken ban protection; unofficial `baileys@7.0.0-rc14` + `patch-package` diff is inherently fragile.
4. **Single-Process Bottlenecks, Unbounded Costs & Multi-Worker State Bugs**
   - Single-threaded `mm-worker` suffers severe head-of-line blocking from Bright Data polling (up to `N × 195s`) and Gemini calls (45s), plus cross-task backoff (`app/worker.py:83-89`); Bright Data poll timeouts trigger **duplicate billable scrapes** and cooldowns are bypassed when all tokens are cooled (`app/integrations/brightdata.py:204`); Gemini discards `usageMetadata` with zero token/spend caps.
   - `application_settings` (`VARCHAR(64)` PK) is overloaded with unbounded dynamic per-line/per-session/per-conversation runtime keys (risking `StringDataRightTruncation` on `wa_phrasing_session_*`); in-process caches (`InventoryStatsService`, `_TOKEN_COOLDOWNS`, `_ip_failures`, `_DEMO_STATE`, `log_buffer`) break or lose state across multi-worker deployments.
5. **Broken Offline Contract & Cross-Customer AI Privacy Leakage**
   - Python `offline_policy.py` and JS `dataLayer.js`/`offlineStore.js`/`app.js` have drifted on multiple fields (`account_code` vs `code`, `primary_agent_id` vs `owner_agent.code`, missing `fields`/`inventory_entries`, and capability vs permission key mismatch breaking offline agent `#whatsapp`).
   - `app/ai.py:879` sends recent outbound replies sent to *other* customers (`phrasing_history["session_texts"][:5]`) plus `p.ai_instructions` directly into Gemini prompts.
