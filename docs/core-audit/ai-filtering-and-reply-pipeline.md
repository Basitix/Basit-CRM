# AI Inbound Filtering, Classification & Auto-Reply Pipeline

## Purpose
Processes incoming WhatsApp messages asynchronously using Gemini to filter out-of-context or sensitive conversations, extract structured buyer requirements, search matching properties, enforce hallucination/confidence guardrails, and either auto-send, queue for human approval, or escalate.

## Where it lives
- `app/ai.py` (1,041 lines — main pipeline orchestrator `process_runs()`, `claim_run()`, `handle()`, `ai.search()`, `unverified_numbers()`, `compute_calibrated_confidence()`, `is_ai_session_active()`)
- `app/ai_pending.py` (200 lines — `AICircuitBreaker`, `compute_retry_backoff()`, `classify_error()`, `update_run_stage()`, `DEFAULT_STAGE_DURATIONS`)
- `app/ai_parser.py` (475 lines — Pydantic `Parsed` schemas, `SYSTEM_PARSE_ENHANCED`, `fallback_rule_based_parse()`, `EGYPT_LOCATIONS_MAP`)
- `app/ai_presenter.py` (100 lines — `PresenterReply`, `SYSTEM_REPLY_ENHANCED`, `prepare_ai_properties_payload()`, `generate_presentation_reply()` — **currently unused in runtime!**)
- `app/routes/ai.py` (198 lines — `/api/ai/status`, `/key`, `/key/check`, `/mode`, `/decisions`, `/decisions/<id>/approve|dismiss`, `/runs`)
- `app/models.py`: `AIProcessingRun` (L595), `AIResponseDecision` (L615)
- Tests: `tests/test_ai.py` (706 lines), `tests/test_search_engine_feasibility.py`, `tests/test_corechat_analytics.py`

## How it works
- **Job Claim & Circuit Breaker**: Triggered by `messaging.process_pending()` → `ai.process_runs(limit=10)` → `claim_run()` (recovers stale `running` jobs >5 min, enforces traffic cap `ai_traffic_max_clients / ai_traffic_window_seconds`) → `handle(run)`. `AICircuitBreaker` trips after 5 failures (30s cooldown).
- **Eligibility & Filtering**: Verifies `ai_enabled`, Gemini config, `is_ai_session_active()`, assigned active agent, escalates non-text media, and defers until `_link_previews_ready(msg)`.
- **Stage 1 (`interpretation`)**: Sends 8-message history + linked property references to `gemini.generate_json(cfg, SYSTEM_PARSE, ...)`, validates with `Parsed.model_validate()`. Filters `out_of_context` → `no_action`; escalates `needs_human`, `not manageable`, `SENSITIVE` regex, unmatched FB URLs, or >1 linked property codes.
- **Stage 2 (`sql_search`)**: Calls `ai.search()` (runs `SearchFeasibilityEngine.check_feasibility()` then executes its own SQLAlchemy query + 20%/30% budget relaxation + Python ranking).
- **Stage 3 (`property_retrieval`)**: Calibrates confidence (`compute_calibrated_confidence`) against `ai_confidence` (0.85) and checks WhatsApp recency window.
- **Stage 4 (`response_generation`)**: Generates reply via `gemini.generate_json(cfg, SYSTEM_REPLY, ...)` using `_clean_prop()` + `outbound_queue.get_recent_phrasing_history()`, validates `recommended_codes` subset, checks `unverified_numbers()`, verifies no mid-flight human reply (`Message.source == "manual"`), then auto-sends (`ms.send_message(..., source="ai")`), queues `approval`, or `escalate`s.

## External dependencies
- **Third-party API**: Gemini REST API (via [gemini-api-client.md](./gemini-api-client.md)).
- **Libraries**: `pydantic`, `SQLAlchemy`, `Flask`, stdlib `re`, `hashlib`, `threading`, `random`.
- **Env vars / Secrets**: Indirect via `gemini` (`GEMINI_API_KEY`, `GEMINI_MODEL`, `AppSecret("gemini_api_key")`).

## Data & DB
- **Reads/Writes**: `ai_processing_runs`, `ai_response_decisions`, `application_settings` (`ai_enabled`, `ai_mode`, `ai_model`, `ai_confidence`, `ai_traffic_*`, `ai_retry_*`, `ai_max_attempts`, `ai_circuit_breaker`, `ai_stage_averages`, `ai_last_error`), `app_secrets`, `messages`, `conversations`, `audit_log`, `activity_events`.
- **Reads**: `central_properties`, `property_access`, `client_contacts`, `user_accounts`, `link_preview_cache`, `message_media`, `whatsapp_phone_numbers`.
- **Migrations needed**: Keep generic run/decision/circuit-breaker tables (`ai_processing_runs`, `ai_response_decisions`) in Core without real-estate-specific `property_codes` / `requirements` columns (store domain output in generic `payload` JSONB).

## Coupling
- **Imports from app**: Deeply coupled to `CentralProperty`, `PropertyAccess`, `messaging`, `outbound_queue`, `outbound_config`, `evolution`, `leads`, `link_analysis`, `search_feasibility`, `search_engine` (imported but unused!), `arabic_utils`, `permissions`, `workflow`, `services`, `gemini`.
- **App imports from it**: `messaging.py` (`process_runs`, `is_ai_session_active`, `AIProcessingRun`), `routes/ai.py`, `routes/developer.py` (simulator calls `ai.handle(run)`).
- **Hard-coded values**: `SYSTEM_PARSE`, `SYSTEM_REPLY`, `NO_MATCH`, `SENSITIVE` regex, `AICircuitBreaker.FAILURE_THRESHOLD=5`, `COOLDOWN_SECONDS=30.0`, confidence penalties, relaxation bands (20%/30%), 5-min stale-run recovery.
- **Dead wiring / duplication**: `ai.py` imports `SYSTEM_PARSE_ENHANCED`, `SYSTEM_REPLY_ENHANCED`, `PropertySearchEngine`, `SearchPlanner`, `serialize_client_visible_property`, and `generate_presentation_reply` **without ever calling them in `handle()`**, running legacy `ai.search()` and legacy prompts instead.
- **Global state**: `AICircuitBreaker` class variables (`_failure_count`, `_last_failure_time`, `_state`, `_lock`) synced non-atomically with `ApplicationSetting("ai_circuit_breaker")`.

## Configuration today
- **DB (`ApplicationSetting` & `UserAccount.settings`)**: `ai_enabled`, `ai_mode` (`approval|auto`, plus per-agent override in `UserAccount.settings["ai_mode"]`), `ai_model`, `ai_confidence`, `ai_traffic_max_clients`, `ai_traffic_window_seconds`, `ai_retry_delay_seconds`, `ai_max_attempts`.
- **Hard-coded**: Prompts, classification taxonomy, sensitive-topic regex, circuit breaker thresholds, confidence weights, relaxation percentages.

## Extraction rating (1-5 each, with a one-line justification)
- **Separability: 2/5** — Only `app/ai_pending.py` (circuit breaker, stage tracker, retry backoff) and the approval-queue state machine (`AIProcessingRun` / `AIResponseDecision`) are generic; `ai.py`, `ai_parser.py`, and `ai_presenter.py` are 100% real-estate brokerage workflows.
- **Editability: 2/5** — `ai.py` (1,041 lines) has dead enhanced-pipeline imports, parallel search logic drifting from `search_engine.py`, an uncommitted return path (`L782`), and an unused `relaxation_stage` confidence penalty (`L832`).
- **Configurability: 3/5** — Mode, per-agent override, confidence threshold, traffic cap, and retry limits are DB-configurable, while prompts, classifiers, and guardrails are hard-coded.
- **Test coverage / verifiability: 4/5** — Strong 706-line `tests/test_ai.py` testing approval races, hallucination blocking, confidence thresholds, retries, and circuit breaker (static audit did not run `pytest`).
- **Overall Core-readiness: 2.75/5**

## Extraction plan
1. Extract **only the generic AI runner & approval workflow** into `packages/py-core/basitix_core/ai_workflow/`:
   - `circuit_breaker.py` (atomic DB/Redis-backed `CircuitBreaker`), `runner.py` (`AIRunQueue`, stage tracking, traffic caps, exponential backoff), `approvals.py` (`AIDecisionQueue` with atomic `pending -> processing -> sent|dismissed` claim), `guardrails.py` (`unverified_numbers`, citation subset checker).
2. Keep real-estate prompts, buyer requirement parsing (`ai_parser.py`), `SENSITIVE` regexes, and `ai.search()` inside the CRM app as a plugged-in `AIWorkflowHandler` (likewise POS or Teacher apps plug in their own domain handlers).
3. Proposed public interface:
   ```python
   class AIWorkflowHandler(Protocol):
       def classify_and_draft(self, ctx: MessageContext, llm: LLMClient) -> AIDraftDecision: ...

   class AIWorkflowEngine:
       def __init__(self, llm: LLMClient, handler: AIWorkflowHandler,
                    breaker: CircuitBreaker, cfg_provider: Callable[[], AIWorkflowConfig]): ...
       def process_pending(self, limit: int = 10) -> int: ...
       def approve_decision(self, decision_id: int, actor: Principal, *, edited_reply: str | None = None) -> Message: ...
       def dismiss_decision(self, decision_id: int, actor: Principal) -> None: ...
   ```
4. **Extension points**: `AIWorkflowHandler` per app, custom `OutputGuardrail` chain, `PromptProvider`, `HumanInterventionChecker`.

## Risks & blockers
- **Cross-customer data/PII leakage to Gemini (HIGH)**: `ai.py:879` sends `phrasing_history["session_texts"][:5]` (recent outbound replies sent to **other** customers on the same WhatsApp line) into the Gemini prompt, alongside unredacted 8-message customer histories.
- **Owner internal guidance exposure**: `ai.py:_cand()` sends `p.ai_instructions` to Gemini, contradicting `search_engine.serialize_client_visible_property()` which classifies `ai_instructions` as excluded private data.
- **Uncommitted DB state & race conditions**: `ai.py:782` returns `_finish(...)` without committing; `AICircuitBreaker._sync_to_storage()` performs unlocked read-modify-write on `ApplicationSetting` across workers.
- **Prompt injection & non-numeric hallucinations**: Deterministic guards check property codes and numbers only; free-text promises or fabricated amenities rely solely on prompt instructions.

## Effort
**M** (for extracting generic `ai_workflow` runner/approvals/circuit breaker; real-estate pipeline stays in CRM). Depends on [gemini-api-client.md](./gemini-api-client.md), [messaging-orchestration.md](./messaging-orchestration.md), and [secrets-and-settings.md](./secrets-and-settings.md).
