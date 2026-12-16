# Gemini LLM API Client

## Purpose
Stateless REST client for Google's Generative Language API (`v1beta`) providing structured JSON generation, tool/function calling, model discovery/ranking, API key validation, and structured error classification.

## Where it lives
- `app/integrations/gemini.py` (215 lines — `GeminiError`, `config()`, `discover_models()`, `generate_json()`, `generate_with_tools()`, `generate_text()`, `check_key()`, `_request()`)
- Key management routes: `app/routes/ai.py` (`GET /status`, `PUT/DELETE /key`, `POST /key/check`)
- API trace label: `app/api_trace.py` (`generativelanguage.googleapis.com`)

## How it works
- **Config & Key Check**: `config(model=None)` resolves API key via `secrets_store.resolve("gemini_api_key", "GEMINI_API_KEY")` and model via parameter or `GEMINI_MODEL`. `check_key()` validates credentials via `GET /v1beta/models?pageSize=1`.
- **Discovery**: `discover_models(api_key)` queries `GET /v1beta/models?pageSize=100`, filters out non-text/embedding/media/thinking models, and ranks against a hard-coded `preferred_order` list.
- **Generation**: All HTTP I/O passes through `_request()` (`requests.request`, timeout `(5, 45)`s). `generate_json()` calls `POST /v1beta/models/{model}:generateContent` with `responseMimeType="application/json"` (`temperature=0.2`), strips `thought` parts and markdown fences, and parses JSON. `generate_with_tools()` supports function calling (`tool_mode="AUTO"`, returns `{"function_calls", "text"}`). `generate_text()` wraps `generate_with_tools(..., tools=None)` (currently unused).
- **Error Taxonomy**: `GeminiError(kind, message)` with kinds `not_configured | auth | quota | model_unavailable | temporary | blocked | invalid_response` and `.retryable` (`True` only for `temporary`).

## External dependencies
- **Third-party API**: Google Generative Language REST API (`https://generativelanguage.googleapis.com/v1beta/...`).
- **Libraries**: `requests`, stdlib `json`, `os`, `re`. (Does not use Google's Python SDK.)
- **Env vars**: `GEMINI_API_KEY`, `GEMINI_MODEL`.
- **Secrets (`AppSecret`)**: `gemini_api_key` (plus per-user `gemini_api_key:<account_code>` used by `app/properties.py`).
- **Rate limits & costs**: Paid per-token Gemini API usage; **currently discards `usageMetadata` completely** (zero token counting, latency telemetry, or spend caps).

## Data & DB
- **Reads (indirectly)**: `app_secrets` via `secrets_store.resolve()`.
- **Writes**: None.
- **Migrations needed**: Optional `llm_usage_events` table in Core if token/cost accounting is added.

## Coupling
- **Imports from app**: Only one lazy import `from ..secrets_store import resolve` inside `config()`. Zero CRM logic.
- **App imports from it**: `ai.py`, `ai_presenter.py`, `ai_pending.py`, `routes/ai.py`, `corechat/copilot.py`, `corechat/interpreter.py`, `outbound_queue.py` (dead helper), `properties.py` (post parser), `ops.py` (healthcheck).
- **Hard-coded values**: `v1beta` base URL, `(5, 45)`s timeout, `temperature=0.2` in `generate_json`, `preferred_order` model list (contains speculative names like `gemini-3.5-flash-lite`, `gemini-3.8-flash`).
- **Global state**: None.

## Configuration today
- **DB (`AppSecret` / `ApplicationSetting`) > Env**: API key (`AppSecret` > `GEMINI_API_KEY`); model resolved inconsistently per caller (`ApplicationSetting("ai_model")` > `GEMINI_MODEL` > caller-specific fallbacks).
- **Hard-coded**: API version/base URL, timeouts, model preference ranking, retry policy (delegated to callers).

## Extraction rating (1-5 each, with a one-line justification)
- **Separability: 5/5** — 215-line stateless REST client with zero CRM coupling and only one lazy `secrets_store` import.
- **Editability: 4/5** — Clean and compact, though `generate_json` and `generate_with_tools` duplicate ~55 lines of HTTP/error/candidate extraction logic.
- **Configurability: 3/5** — Key and model are configurable, but timeouts, temperature in `generate_json`, API version, and `preferred_order` are hard-coded, and `usageMetadata` is dropped.
- **Test coverage / verifiability: 3/5** — Indirectly tested through `test_ai.py`, `test_corechat.py`, and `test_search_engine_feasibility.py` (all mocked), **with no dedicated unit tests** for `discover_models`, `generate_with_tools` HTTP parsing, or `thought`-part stripping (static audit did not run `pytest`).
- **Overall Core-readiness: 3.75/5**

## Extraction plan
1. Lift into `packages/py-core/basitix_core/llm/gemini.py` behind a provider-agnostic `LLMClient` interface (so POS/Teacher/CRM can later swap models or providers without changing callers).
2. Deduplicate the shared `_generate_content()` transport/error/candidate parser between `generate_json`, `generate_with_tools`, and `generate_text`.
3. Return `LLMResponse(data, text, function_calls, model, usage: TokenUsage, latency_ms)` capturing `usageMetadata` and emitting an optional `UsageHook` for cost tracking and budget caps.
4. Centralize model discovery/fallback caching (currently duplicated across `copilot.py`, `interpreter.py`, and `properties.py`, with proper cache invalidation on key/setting changes).
5. Proposed public interface:
   ```python
   @dataclass(frozen=True)
   class GeminiConfig:
       api_key: str
       model: str
       base_url: str = "https://generativelanguage.googleapis.com/v1beta"
       timeout: tuple[float, float] = (5.0, 45.0)
       preferred_models: tuple[str, ...] = DEFAULT_PREFERRED_MODELS

   class GeminiClient:
       def __init__(self, cfg: GeminiConfig, session: requests.Session | None = None,
                    on_usage: Callable[[TokenUsage], None] | None = None): ...
       def discover_models(self) -> list[str]: ...
       def check_key(self) -> bool: ...
       def generate_json(self, system: str, user_text: str, *, temperature: float = 0.2) -> LLMResponse[Any]: ...
       def generate_with_tools(self, system: str, user_text: str, tools: Sequence[dict], *,
                               tool_mode: str = "AUTO", temperature: float = 0.2) -> LLMResponse[dict]: ...
       def generate_text(self, system: str, user_text: str, *, temperature: float = 0.35) -> LLMResponse[str]: ...
   ```
6. **Extension points**: `TokenUsage` telemetry callback, `BudgetGuard`, custom model ranking, provider adapter (`LLMClient` protocol for Gemini/OpenAI/local).

## Risks & blockers
- **Zero token/cost visibility**: `usageMetadata` is ignored, leaving no spend tracking or per-tenant daily quota enforcement.
- **Blocking synchronous HTTP (45s timeout)**: Inline calls from CoreChat (`/api/corechat/query`) and property post parsing can starve Waitress's 6 request threads.
- **Caller bug in `app/properties.py:2687`**: Checks `e.kind in ("model_unavailable", "temporary", "bad_json", "bad_response")`, whereas `GeminiError` emits `"invalid_response"`.
- **`v1beta` and speculative model names**: Hard-coded `preferred_order` includes non-standard names and `v1beta` endpoints may change.

## Effort
**S** — Depends only on [secrets-and-settings.md](./secrets-and-settings.md) for credential injection. High reuse across all Basitix apps.
