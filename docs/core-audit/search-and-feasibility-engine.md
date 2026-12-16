# Property Search Engine & Feasibility Cache

## Purpose
Pre-screens buyer search criteria against cached per-scope inventory bounds (`SearchFeasibilityEngine` / `InventoryStatsService`) to eliminate impossible queries before LLM calls, and provides progressive tier-ranked SQL property search with private-field stripping (`PropertySearchEngine` / `SearchPlanner`).

## Where it lives
- `app/search_feasibility.py` (583 lines — `FeasibilityState`, `FeasibilityReport`, `InventoryStatsService`, `SearchFeasibilityEngine`, `PTYPE_SYNONYMS`, `LOC_CLUSTERS`, `expand_location_tokens()`)
- `app/search_engine.py` (734 lines — `CandidateMatch`, `serialize_client_visible_property()`, `SearchPlanner`, `PropertySearchEngine`)
- Tests: `tests/test_search_engine_feasibility.py` (654 lines, 13 benchmark scenarios)

## How it works
- **Inventory Stats Cache (`InventoryStatsService`)**: Computes and caches per-scope (`scope:owner` / `scope:agent:<id>`) aggregates (`total_count`, min/max price/area/bedrooms/bathrooms, distinct `property_types`, `cities`, `transactions`, `districts`) over `CentralProperty(status="published", ai_enabled=True, availability="available")` in a thread-locked in-memory dict (300s TTL). Invalidated from 8 mutation sites in `app/properties.py`.
- **Feasibility Check (`SearchFeasibilityEngine.check_feasibility`)**: Runs O(1) boundary checks against cached stats, then executes `SELECT EXISTS(...)` via `_check_combined_exists()`. Catches `SQLAlchemyError` to return `FeasibilityState.ERROR` rather than `IMPOSSIBLE`.
- **Progressive Search (`PropertySearchEngine` / `SearchPlanner`)**: Supports reference-listing baselines (`resolve_reference_baseline()`), single-query tier ranking (`±10%` / `±20%` / `±30%`), progressive relaxation, two-step DB hydration (`CentralProperty` + `PropertyMedia`), and strict private-field stripping (`serialize_client_visible_property()`). **Important finding: `PropertySearchEngine`, `SearchPlanner`, and `serialize_client_visible_property()` currently have ZERO active production callers** (`app/ai.py` imports them but still executes its own legacy `ai.search()`!).

## External dependencies
- **Libraries**: `SQLAlchemy`, stdlib `decimal`, `threading`, `time`.
- **Env vars / Secrets / External APIs**: None.

## Data & DB
- **Reads (Read-Only)**: `central_properties`, `property_access`, `property_media`, `custom_field_definitions` (via `app.properties.private_keys()`).
- **Writes**: None.
- **Migrations needed**: None.

## Coupling
- **Imports from app**: `extensions.db`, `models.*`, `arabic_utils`, `properties.private_keys`.
- **App imports from it**: `app/properties.py` (`InventoryStatsService.invalidate()`, `get_ptype_synonyms`), `app/ai.py` (`SearchFeasibilityEngine.check_feasibility()`, `get_ptype_synonyms()`, `expand_location_tokens()`), `app/clients_service.py` (`get_ptype_synonyms()`).
- **CRM-specific logic**: 100% real-estate domain (`CentralProperty`, bedrooms/bathrooms/area/sale/rent, Egyptian compounds like Mivida/Hyde Park/Marassi in `LOC_CLUSTERS`, `PTYPE_SYNONYMS`).
- **Global state**: Process-local `InventoryStatsService._cache` and `_cache_time` protected by `threading.Lock()`.

## Configuration today
- **100% Hard-coded**: `TTL_SECONDS = 300.0`, limits (`30`, `15`, `3`), relaxation tiers (`±10%/20%/30%`, `0.95` cheaper ceiling), `PTYPE_SYNONYMS`, `LOC_CLUSTERS`.

## Extraction rating (1-5 each, with a one-line justification)
- **Separability: 1/5** — Entirely domain-specific to real-estate properties, Egyptian compounds, and `CentralProperty`/`PropertyAccess` ORM schemas; **should stay inside the CRM app**.
- **Editability: 3/5** — Clean class structure, but `_normalize_criteria()` is duplicated between `search_engine.py` and `search_feasibility.py`, and `PropertySearchEngine` is currently dead/unwired in favor of `ai.py:search()`.
- **Configurability: 1/5** — Zero env or DB settings; all TTLs, synonym maps, location clusters, and relaxation bands are hard-coded.
- **Test coverage / verifiability: 5/5** — 13 comprehensive benchmark scenarios in `tests/test_search_engine_feasibility.py` (static audit did not run `pytest`).
- **Overall Core-readiness: 2.5/5**

## Extraction plan
- **Recommendation: Do NOT extract into Basitix Core.** Keep `search_engine.py` and `search_feasibility.py` inside the CRM app (and wire `ai.py` to actually use `PropertySearchEngine` so there is only one search implementation).
- If POS or Teacher later need fast catalog bounds caching, extract only a tiny generic `ScopedTtlCache` helper (~50 lines, Redis/memory backed) into `packages/py-core/basitix_core/cache.py`.

## Risks & blockers
- **Multi-worker stale cache (HIGH)**: `InventoryStatsService._cache` is in-process memory; `invalidate()` in `properties.py` only clears the worker handling the write, leaving other workers stale up to 5 minutes and risking false `IMPOSSIBLE` rejections on new listings.
- **Currency & area-unit mixing**: Ignores `CentralProperty.currency` and `area_unit == "ft2"`, so USD rents pollute EGP `min_price` bounds and sq-ft values skew `m²` bounds.
- **Unbounded memory scan**: `_compute_stats()` loads every non-null `CentralProperty.address` string into Python memory.
- **Divergent dead search stack**: `PropertySearchEngine` is tested but never called in production while `app/ai.py:search()` diverges independently.

## Effort
**N/A (Keep in CRM)** — `S` only if extracting a tiny generic `ScopedTtlCache` utility.
