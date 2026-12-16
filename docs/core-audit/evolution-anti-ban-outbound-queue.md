# Anti-Ban Layer & Outbound Queue (Evolution API & Cloud API)

## Purpose
Serializes and guards all outbound WhatsApp messages (Evolution and Meta Official) in a persistent PostgreSQL queue with customer-service-only anti-ban checks, human-like typing pacing, warm-up caps, circuit breakers, crash recovery, and webhook reconciliation.

## Where it lives
- `app/outbound_config.py` (337 lines — 57-field `OutboundConfig` dataclass & DB/env resolver)
- `app/outbound_queue.py` (1,986 lines — queue, lease/heartbeat, 11-rule sending guard, pacing, retry/circuit breaker, reconciliation, anomaly blocking)
- Models in `app/models.py`: `OutboundSessionLease` (L717), `OutboundJob` (L737)
- Migration: `migrations/versions/q0k1l2m3n4p5_outbound_jobs_queue.py`
- Route controls: `app/routes/whatsapp.py` (`/conversations/<cid>/resume-sending`, `/sessions/<session_name>/resume`)
- Tests: `tests/test_outbound_queue_and_guard.py` (1,683 lines)

## How it works
- **Enqueue (`enqueue_outbound_job`)**: Invoked exclusively by `app/messaging.py:send_message()` and `send_media_bytes()`. Writes `OutboundJob` DB-only (no network I/O), checks idempotency (`OutboundJob.id`), enforces agent enqueue rate limit, blocks on active chat anomaly, applies quiet-hours scheduling, and triggers `trigger_async_drain()` (spawns daemon thread `outbound-async-drain` in prod; runs synchronously in `TESTING`).
- **Recovery & Reconciliation (`process_outbound_jobs`)**: Calls `recover_expired_processing_jobs()` (moves expired `processing` leases to `uncertain`, never straight to `queued`), then `reconcile_uncertain_jobs()` (verifies against `Message`, `EvolutionWebhookEvent`, normalized text echo, or `evolution.find_messages()` before confirming sent or requeuing).
- **Per-Session Claim (`claim_next_job_for_session`)**: Acquires PostgreSQL `pg_try_advisory_xact_lock`, locks `OutboundSessionLease FOR UPDATE`, and claims 1 due `OutboundJob` via `FOR UPDATE SKIP LOCKED`.
- **Sending Guard (`check_sending_guard`)**: Enforces 11 rules returning `GuardResult(outcome, rule, detail, delay_until, final_text)`: active chat anomaly, no group/broadcast/bulk JIDs, prior inbound required (`never_talked`), recency window (168h Evolution / 24h Official), spam/abuse keyword detection, max 1 automated reply per inbound unless open inquiry, max links & no back-to-back duplicate URL/media, *(content variation disabled at L854)*, quiet hours (`Africa/Cairo`), hourly/daily caps with warm-up ramp, and cached WhatsApp number check (`verify_whatsapp_number`).
- **Pacing, Dispatch & Circuit Breaker (`execute_claimed_job`)**: Checks connection state (`open`), marks last inbound read, sends typing presence (`compute_typing_duration` with lease heartbeats), dispatches via [evolution-api.md](./evolution-api.md) or [whatsapp-cloud-api.md](./whatsapp-cloud-api.md), handles 401/403/429/5xx retries & session pause/circuit breaker, records phrasing history, and logs audit trail.

## External dependencies
- **APIs**: Evolution API (`connectionState`, `whatsappNumbers`, `markMessageAsRead`, `sendPresence`, `sendText`, `sendMedia`, `findMessages`), Meta Graph API (`send`, `upload_media`, `send_typing`), Gemini API (in dead helper `_try_gemini_regenerate`).
- **Libraries**: `SQLAlchemy` (PostgreSQL `pg_try_advisory_xact_lock`, `SKIP LOCKED`, `UUID`, `JSONB`), `Pillow` (Official image JPEG conversion), `zoneinfo`, `difflib`.
- **Env vars**: 54 `OUTBOUND_*` variables plus `EVOLUTION_MAX_HISTORY_DAYS` and `STORE_MESSAGES` (all resolved in `app/outbound_config.py`).
- **Secrets**: None directly (provider credentials resolved by Evolution/WhatsApp clients).

## Data & DB
- **Writes/Reads**: `outbound_jobs` (`OutboundJob`), `outbound_session_leases` (`OutboundSessionLease`), `messages` (`Message`), `message_media` (`MessageMedia`), `application_settings` (`OUTBOUND_*` overrides plus dynamic keys `wa_conv_anomaly_{id}`, `wa_conv_sim_fail_{id}`, `wa_conv_delivery_fail_{id}`, `wa_phrasing_contact_{id}`, `wa_phrasing_session_{name}`, `wa_num_verified_{phone}`), `audit_log`, `activity_events`.
- **Reads**: `client_contacts`, `conversations`, `customer_requirements`, `evolution_webhook_events`, `message_status_events`, `user_accounts`, `whatsapp_phone_numbers`.
- **Migrations needed**: Replace dynamic `application_settings` state keys with dedicated `outbound_chat_anomalies`, `outbound_phrasing_history`, and `whatsapp_number_verification_cache` tables; decouple `OutboundJob` FK columns from CRM `client_contacts`/`conversations`.

## Coupling
- **Imports from app**: `link_analysis`, `outbound_config`, `services`, `arabic_utils.normalize_arabic`, `extensions.db`, `integrations.evolution`, `integrations.whatsapp`, `models.*`, `workflow.emit`, `workflow.owner_account`; lazy imports of `messaging`, `media_store`, `integrations.gemini`.
- **App imports from it**: `messaging.py`, `routes/whatsapp.py`, `integrations/evolution.py`, `ai.py` (`get_recent_phrasing_history`, `recency_window_hours`), `services.py` (startup recovery), `worker.py`.
- **App-specific logic mixed in**: Real-estate inquiry keywords (`DEFAULT_INQUIRY_KEYWORDS`: villa, chalet, شقة, معاينة), Egyptian greetings/closers (`_GREETINGS_AR`/`_CLOSERS_AR`), `CustomerRequirement` open-inquiry check, `property_forward_batch_id` rate-limit bypass, `evolution.normalize_egypt_phone`.
- **Dead / half-disabled code**: Opt-out hooks (`is_contact_opted_out` always `False`), content similarity/variation (`check_and_vary_content`, `_try_gemini_regenerate`), 7 unused `OutboundConfig` fields (`heartbeat_interval_seconds`, `read_delay_*`, `similar_length_ratio`, `consecutive_extra_delay_base_s`, `opt_out_keywords`).
- **Global state**: `_WORKER_INSTANCE_ID`, `_LAST_JITTER_LOCK`, unbounded `_LAST_JITTER_VALUES` dict.

## Configuration today
- **DB (`ApplicationSetting`) > Env > Hard-coded**: All 57 numeric/boolean/string fields of `OutboundConfig`.
- **Hard-coded**: Keyword tuples (`DEFAULT_OPT_OUT_KEYWORDS`, `DEFAULT_SPAM_ANOMALY_KEYWORDS`, `DEFAULT_INQUIRY_KEYWORDS`), `_GREETINGS_*`/`_CLOSERS_*`, async drain cap (`25` ticks), reconcile lookback (`-60s`, `limit=50`), cooldown floor (`1.1s`).

## Extraction rating (1-5 each, with a one-line justification)
- **Separability: 3/5** — Queue, lease, circuit breaker, and guard architecture are well-structured, but directly query CRM models (`ClientContact`, `Conversation`, `CustomerRequirement`, `Message`) and `application_settings`.
- **Editability: 3/5** — `outbound_queue.py` is 1,986 lines with dead/commented guard branches, though `OutboundConfig` cleanly centralizes parameters.
- **Configurability: 4/5** — 57 typed knobs with DB > env > default precedence; only keyword lists and a few loop bounds remain hard-coded.
- **Test coverage / verifiability: 4/5** — 17 comprehensive tests in `tests/test_outbound_queue_and_guard.py` including concurrency races, crash reconciliation, and an AST invariant verifying no send bypasses the queue (static audit did not run `pytest`; media/Official/non-UUID key paths lack tests).
- **Overall Core-readiness: 3.5/5**

## Extraction plan
1. Move `outbound_config.py` and `outbound_queue.py` to `packages/py-core/basitix_core/outbound/` (`config.py`, `queue.py`, `guard.py`, `pacing.py`, `models.py`).
2. Abstract transport via a `ChannelSender` protocol (`send_text`, `send_media`, `send_presence`, `mark_read`, `check_connection`, `verify_recipient`, `find_recent_messages`) implemented by Evolution and Cloud API adapters.
3. Replace CRM-specific checks (`CustomerRequirement`, `property_forward_batch_id`, inquiry keywords) with injectable `GuardRule` plugins and configurable keyword packs.
4. Migrate dynamic `wa_*` state keys out of `application_settings` into dedicated tables.
5. Proposed public interface:
   ```python
   class OutboundQueueService:
       def __init__(self, cfg_provider: Callable[[], OutboundConfig],
                    senders: Mapping[str, ChannelSender],
                    extra_rules: Sequence[GuardRule] = (),
                    notifier: Callable[[str, dict], None] | None = None): ...
       def enqueue(self, cmd: EnqueueCommand) -> OutboundJob: ...
       def process_due(self, limit: int = 10, session: str | None = None) -> list[JobOutcome]: ...
       def recover_expired_leases(self, expire_all: bool = False) -> int: ...
       def reconcile_uncertain(self, limit: int = 20) -> int: ...
       def resume_session(self, session: str) -> SessionStatus: ...
       def resume_chat_anomaly(self, conversation_id: str, actor_id: str) -> None: ...
   ```
6. **Extension points**: Custom `GuardRule` chain, `ContentVariator` hook, `AnomalyNotifier`, per-app `OutboundConfig` provider.

## Risks & blockers
- **Advisory lock collision bug (`outbound_queue.py:111-112`)**: `_session_lock_id` hashes only `session_name.encode("utf-8")[:8]` — every `"official:*"` session and every `"evo_line_*"` session collides on the same advisory lock! Must hash full string (`blake2b`/`sha256`).
- **UUID PK crash on non-UUID `idempotency_key` (`outbound_queue.py:1055`, `routes/whatsapp.py:732`)**: Multi-file media sends pass `f"{idem}:{idx}"` into `UUID` column `OutboundJob.id`, risking PostgreSQL syntax errors.
- **`ApplicationSetting.key` 64-char overflow**: `wa_phrasing_session_{session_name}` exceeds `VARCHAR(64)` for session names >44 chars.
- **Double-send risk in `reconcile_job()` (`outbound_queue.py:1344-1352`)**: Because `lease_expires_at` is cleared to `None`, fallback to `job.created_at` causes delayed jobs (>120s old) to requeue immediately on first reconcile pass.
- **Ban-risk defaults & unbounded threads**: `cooldown_enabled=False`, `quiet_hours_enabled=False`, and disabled similarity variation weaken anti-ban protection; `trigger_async_drain()` spawns unbounded daemon threads.

## Effort
**M–L** — Depends on [evolution-api.md](./evolution-api.md), [whatsapp-cloud-api.md](./whatsapp-cloud-api.md), and [secrets-and-settings.md](./secrets-and-settings.md); fixes for lock hashing, UUID keys, and reconcile window should land before extraction.
