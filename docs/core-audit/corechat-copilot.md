# CoreChat AI Copilot

## Purpose
Stateless natural-language Arabic/English CRM assistant that uses Gemini function-calling (with a rule-based fallback) to search properties, contacts, messages, tasks, and run verified CRM analytics, rendered via an RTL floating chat drawer.

## Where it lives
- **Backend (`app/corechat/` & routes)**:
  - `app/routes/corechat.py` (91 lines — `GET /api/corechat/greeting`, `POST /api/corechat/query`)
  - `app/corechat/copilot.py` (1,762 lines — v3.0 stateless Gemini tool-calling copilot, keyboard-typo fixer, fallback parser, ±15%/±30% auto-relaxation)
  - `app/corechat/executor.py` (1,563 lines — `QueryExecutor` card queries + 8 analytical operations across 6 CRM domains)
  - `app/corechat/interpreter.py` (1,302 lines — legacy v2.0 `interpret_query()` [unused by routes] + `rule_based_interpret()` [used by copilot fallback/analytics])
  - `app/corechat/catalog.py` (569 lines — `CRM_SCHEMA_CATALOG` for 6 CRM domains)
  - `app/corechat/planner.py` (443 lines — `QueryPlanner`, `ALLOWED_FIELDS`, contradiction/hard-stop validation)
  - `app/corechat/geo.py` (386 lines — 27 Egyptian governorates & localities hierarchy)
  - `app/corechat/schema.py` (194 lines — Pydantic v2 contracts: `TypedFilter`, `ResultCard`, `CoreChatResponse`, etc.)
  - `app/corechat/__init__.py` (39 lines)
- **Frontend**: `app/static/js/corechat.js` (1,114 lines — `CoreChatWidget`, dock-avoidance `MutationObserver`, 3-tier cards, analytics view)
- **Tests**: `tests/test_corechat.py` (962 lines), `tests/test_corechat_analytics.py` (484 lines)

## How it works
- `POST /api/corechat/query` dispatches to `copilot.handle_stateless_query(u, raw_query)`.
- Runs `fix_arabic_keyboard_typos()` (QWERTY-to-Arabic layout fix), resolves Gemini config (`_resolve_gemini_config()`), and invokes `gemini.generate_with_tools()` with 6 CRM tools (`search_properties`, `search_contacts`, `search_messages`, `search_tasks`, `run_crm_analytics`, `show_assistant_identity`).
- Executes `fcalls[0]` via tool handlers (`_execute_search_properties`, `_execute_analytics_tool`, etc.) backed by `QueryExecutor` (`executor.py`).
- If Gemini is unconfigured or errors, falls back to `_fallback_parse_and_execute()` using regex shortcuts + `interpreter.rule_based_interpret()` + `QueryPlanner` + `QueryExecutor`.
- Returns typed `CoreChatResponse` JSON (status, message, 3-tier `ResultCard`s, analytics breakdowns, quick-action pills) rendered by `CoreChatWidget` (which pulses [corebrain-activity-indicator.md](./corebrain-activity-indicator.md)).

## External dependencies
- **Third-party API**: Gemini REST API (via [gemini-api-client.md](./gemini-api-client.md)).
- **Libraries**: `pydantic`, `SQLAlchemy` (PostgreSQL `JSONB.contains`, `.op("~")` regex), `Flask`.
- **Env vars / Secrets**: Indirect via `gemini` (`GEMINI_API_KEY`, `GEMINI_MODEL`, `AppSecret("gemini_api_key")`).

## Data & DB
- **Reads (Read-Only)**: `central_properties`, `property_access`, `customer_requirements`, `client_contacts`, `leads`, `user_accounts`, `conversations`, `messages`, `tasks`, `whatsapp_phone_numbers`, `application_settings` (`ai_model`, `whatsapp_visibility`).
- **Writes**: None.
- **Migrations needed**: None.

## Coupling
- **Imports from app**: `integrations.gemini`, `models.*`, `permissions.can`, `services.get_setting`, `properties.private_keys`. *(Notably does NOT import `app/arabic_utils.py`, duplicating Arabic normalization 3× internally.)*
- **App imports from it**: `app/__init__.py` (blueprint), `demo_mode.py` (mock intercept), `app/static/js/app.js` (`mountCoreChat`).
- **CRM-specific logic mixed in**: ~90% of the package is Egyptian real-estate CRM specific (`geo.py` Egyptian governorates, `catalog.py` property/finishing/meter schemas, `copilot.py` Egyptian Arabic prompts & 6 CRM tools, `executor.py` CRM ORM queries & `#workspace/`/`#whatsapp/` hash links). Only `schema.py` primitives and the `CoreChatWidget` floating-drawer shell are generic.
- **Global state**: Module-level `_RESOLVED_MODEL` cache in both `copilot.py:47` and `interpreter.py:28` (never invalidated when `ai_model` or API key changes!); frontend `widgetInstance` singleton in `corechat.js`.

## Configuration today
- **DB / Env**: `ApplicationSetting("ai_model")` > `GEMINI_MODEL` > `discover_models()` > `"gemini-2.5-flash"`; `ApplicationSetting("whatsapp_visibility")`.
- **Hard-coded**: System prompts, tool schemas, `DEFAULT_STARTER_QUERIES`, `±15%` / `±30%` auto-relaxation, `limit=20`, PostgreSQL JSONB keys (`finishing`, `meters`, `build_year`).

## Extraction rating (1-5 each, with a one-line justification)
- **Separability: 2/5** — Only `schema.py` response contracts and the `CoreChatWidget` UI shell are generic; the 6,000+ lines of `copilot.py`, `executor.py`, `interpreter.py`, `catalog.py`, and `geo.py` are tightly bound to Egyptian real-estate CRM tables and colloquial Arabic prompts.
- **Editability: 2/5** — High complexity and dead/divergent code paths (`interpreter.py` v2 unused by routes; `copilot.py` bypasses `QueryPlanner` for standard search; `planner.py` missing `import re`).
- **Configurability: 2/5** — Prompts, tools, starter queries, schema catalog, and relaxation thresholds are all hard-coded.
- **Test coverage / verifiability: 4/5** — Extensive 1,446 lines across `tests/test_corechat.py` and `tests/test_corechat_analytics.py` (static audit did not run `pytest`; RBAC leaks in `executor.py` and `planner.py` `NameError` escaped coverage).
- **Overall Core-readiness: 2.5/5**

## Extraction plan
1. **Keep `app/corechat/` domain executors, Egyptian `geo.py`, and real-estate prompts inside the CRM app.**
2. Extract only two small, genuinely reusable pieces into Core:
   - `packages/py-core/basitix_core/copilot/` (`schema.py` card/analytics/response contracts + generic `ToolCopilotEngine` orchestrating `LLMClient.generate_with_tools`, model resolution, fallback dispatch, and RBAC-guarded tool registration).
   - `packages/ui/copilot/CopilotWidget.js` (RTL floating chat panel, chip strip, 3-tier result cards, analytics breakdown renderer, CoreBrain integration, pluggable action router).
3. Proposed public interface:
   ```python
   class CopilotTool(Protocol):
       name: str
       schema: dict
       def execute(self, actor: Principal, args: dict) -> CoreChatResponse: ...

   class CopilotEngine:
       def __init__(self, llm: LLMClient, system_prompt: str, tools: Sequence[CopilotTool],
                    fallback: Callable[[Principal, str], CoreChatResponse] | None = None): ...
       def handle_query(self, actor: Principal, raw_query: str) -> CoreChatResponse: ...
   ```
4. **Extension points**: Per-app `CopilotTool` registry (POS sales queries, Teacher attendance/grades queries), custom card action handlers in `CopilotWidget`.

## Risks & blockers
- **RBAC data leaks in `app/corechat/executor.py` (HIGH)**: `_execute_agents_analytics()` (L1067–1163) and `_execute_agents_cards()` (L1178) perform **no role check** (agents see all agents' KPIs); `_execute_messages_analytics()` leaks global counts; `_execute_demand_analytics()` (`unmet_demand`, L971) ignores `PropertyAccess`; `_execute_demand_cards()` (L1006) applies neither actor scoping nor filters.
- **Runtime bug in `app/corechat/planner.py:339-340`**: Calls `re.search` / `re.split` without importing `re` → `NameError` on string range normalization.
- **Fabricated analytics metric (`executor.py:1126`)**: Invents `15` (owner) or `8` (agent) minutes when no response-time deltas exist.
- **Performance & scaling risks**: Analytics queries load all `CentralProperty` rows into Python (`q.all()`), and `response_time` runs an N+1 loop over every message of every conversation; synchronous 45s Gemini call blocks Waitress threads.
- **Stale `_RESOLVED_MODEL` cache & multi-tool drop**: Model cache never resets on config change; `copilot.py:1705` executes only `fcalls[0]`.

## Effort
**M** (to extract generic `CopilotEngine` + `CopilotWidget` shell; full `app/corechat/` stays in CRM). Depends on [gemini-api-client.md](./gemini-api-client.md) and [corebrain-activity-indicator.md](./corebrain-activity-indicator.md).
