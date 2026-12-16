# Demo Mode Sandbox & Standalone Demo Kit

## Purpose
Intercepts all `/api/*` requests in Flask with an auto-resetting, database-free in-memory synthetic CRM sandbox (`app/demo_mode.py`) and ships standalone static HTML/JS marketing demo bundles (`demo-kit/`). *(Discovered during audit; not named in initial prompt.)*

## Where it lives
- `app/demo_mode.py` (791 lines — `is_demo_enabled()`, `_build_seed_data()`, `get_demo_store()`, `init_demo_mode(app)`, `_demo_api_guard`)
- `demo-kit/basit-crm.js` (~77 KB), `demo-kit/basit-crm-page.html` (~840 KB), `demo-kit/basit-crm-elements.html` (~831 KB)
- Wired in `app/__init__.py:67` (`demo_mode.init_demo_mode(app)`)
- Tests: `tests/test_basitix_rebrand_and_demo.py` (2 tests)

## How it works
- **Flask Sandbox (`app/demo_mode.py`)**: Enabled when `app.config["DEMO_MODE"] = True` or env `DEMO` is truthy (`1|true|yes|on`). `init_demo_mode()` registers `@app.before_request` (`_demo_api_guard`) **before** `init_auth(app)` so every `/api/*` route returns seeded in-memory JSON (4 properties, 2 inventories, 3 agents, 3 clients, 2 chats, 1 viewing, synthetic reach metrics) without touching PostgreSQL, WhatsApp, or Gemini. State resets automatically after `DEMO_RESET_SECONDS` (1800s) or on `POST /api/demo/reset` / `?demo_reset=1`.
- **Static Demo Kit (`demo-kit/`)**: Completely independent zero-dependency HTML/JS marketing pages with embedded base64 WOFF2 fonts (`file://` compatible) and a standalone mock UI (`global.BasitDemo`).

## External dependencies
- **Libraries**: `Flask` (`jsonify`, `request`), stdlib `time`, `copy`, `os`.
- **Env vars**: `DEMO`, `DEMO_RESET_SECONDS` (default `1800`).
- **Secrets / DB**: None.

## Data & DB
- None — purely in-memory `_DEMO_STATE` dict.

## Coupling
- **Imports from app**: None (only called from `app/__init__.py:67`).
- **App imports from it**: Only `app/__init__.py`.
- **CRM-specific logic mixed in**: Almost 100% of `app/demo_mode.py` (700+ lines) hard-codes CRM JSON payloads (properties, inventories, clients, viewings, WhatsApp, CoreChat, AI, Egypt phones `+20100000010x`, `"بسيط CRM"`, 12 of 15 permission keys).
- **Global state**: Module-level mutable `_DEMO_STATE = {"loaded_at": 0.0, "data": None}` with **no `threading.Lock`**.

## Configuration today
- **Env / Flask config**: `DEMO` / `DEMO_MODE`, `DEMO_RESET_SECONDS`.
- **Hard-coded**: All seeded entities, API route mocks, synthetic responses.

## Extraction rating (1-5 each, with a one-line justification)
- **Separability: 2/5** — The 25-line `before_request` resettable store pattern is trivial to extract, but 95% of `demo_mode.py` is hard-coded CRM API response mocks.
- **Editability: 2/5** — Manually duplicating every backend API response shape guarantees silent contract drift whenever real endpoints evolve.
- **Configurability: 2/5** — Only toggle and reset interval are configurable; seed data and route handlers are hard-coded.
- **Test coverage / verifiability: 3/5** — Covered by `tests/test_basitix_rebrand_and_demo.py` (2 tests verifying DB-less boot, auto-auth, mutations, and reset; static audit did not run `pytest`).
- **Overall Core-readiness: 2.25/5**

## Extraction plan
1. Extract only the tiny reusable harness (~60 lines) into `packages/py-core/basitix_core/demo.py` (`DemoMiddleware`: thread-safe TTL-resetting store, per-session isolation option, `/api/demo/reset` endpoint, route matcher).
2. Keep each app's synthetic dataset and mocked handlers inside that app (`crm/demo_fixtures.py`, `pos/demo_fixtures.py`, `teacher/demo_fixtures.py`).
3. Proposed public interface:
   ```python
   class DemoSandbox:
       def __init__(self, seed_factory: Callable[[], dict], *, reset_seconds: int = 1800,
                    per_session: bool = True): ...
       def register(self, method: str, path_pattern: str, handler: Callable[[dict, Request], Response]) -> None: ...
       def init_app(self, app: Flask) -> None: ...
   ```
4. **Extension points**: Per-app `seed_factory`, route handler registry, per-visitor session isolation.

## Risks & blockers
- **Race condition & cross-visitor pollution**: `_DEMO_STATE` has no `threading.Lock` under 6-thread Waitress, and all concurrent demo visitors mutate the same shared dict.
- **Startup DB requirement mismatch**: `run.py` calls `services.startup(app)` and `ops.config_report(app)` before serving, which still requires PostgreSQL even when `DEMO=1` is set in env.
- **Contract drift**: Unknown routes return generic `{"ok": True}` / `{"items": []}` stubs, and seeded permissions omit 3 of the 15 real keys (`task.create`, `task.manage_own`, `property.view_private`).

## Effort
**S** (for the Core middleware harness; CRM seed fixtures stay in the CRM app). Zero upstream dependencies.
