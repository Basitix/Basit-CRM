# Bright Data API (Facebook Post Scraper)

## Purpose
Scrapes public Facebook posts via Bright Data's Datasets v3 API with multi-token encrypted storage, automatic cooldown failover, synchronous/asynchronous snapshot polling, and normalized post-metadata extraction (used by the CRM to pull property codes and agent attribution from shared Facebook links).

## Where it lives
- `app/integrations/brightdata.py` (535 lines — token store/failover, Datasets v3 HTTP client, snapshot poller, NDJSON parser, Facebook post normalizer)
- Developer CRUD routes: `app/routes/developer.py` (L868–962: `GET/PUT /api/dev/brightdata`, `DELETE /api/dev/brightdata/tokens[/<index>]`, `POST /api/dev/brightdata/reset-cooldowns`)
- Consumer: `app/link_analysis.py` (L733–771) — see [link-scraper.md](./link-scraper.md)
- API trace label: `app/api_trace.py` (L13)
- Tests: `tests/test_brightdata_evolution_links.py` (12 tests)

## How it works
- **Token Management**: `_load_tokens()` reads Fernet-encrypted `AppSecret("brightdata_tokens")` falling back to `BRIGHTDATA_TOKENS` / `BRIGHTDATA_API_TOKEN` / `BRIGHTDATA_TOKEN`; `parse_token_input()` splits and deduplicates comma/whitespace/semicolon lists; `public_summary()` masks tokens (`_mask_token`) and reports active cooldowns.
- **Scraping (`scrape_urls(urls, cfg=None)`)**: Deduplicates URLs and iterates `_ordered_token_candidates()` (healthy tokens first, then cooled-down tokens). For each token, `_scrape_once_with_token()` submits `POST /datasets/v3/scrape?dataset_id=...&notify=false&include_errors=true`.
  - HTTP `200`: parses JSON/NDJSON immediately.
  - HTTP `202`: extracts `snapshot_id` and polls `GET /datasets/v3/progress/{snapshot_id}` up to `max_poll_attempts` within `poll_timeout_seconds`, then downloads `GET /datasets/v3/snapshot/{snapshot_id}?format=json`.
  - Failover errors (`401/402/403/429`, `>=500`, quota keywords, timeouts, invalid JSON) mark the token cooled down (`_mark_token_failed`) and try the next token.
- **Normalization**: `_map_results_by_url()` aligns responses to input URLs (exact → `_canonical_match_key` → positional fallback), and `_normalize_scraped_entry()` extracts text, `post_id`, thumbnail/gallery attachments (`_extract_attachment_urls`), timestamp, author, and `_compute_engagement_score()`.

## External dependencies
- **Third-party API**: Bright Data Datasets v3 (`https://api.brightdata.com/datasets/v3/{scrape,progress,snapshot}`).
- **Libraries**: `requests`, stdlib `hashlib`, `json`, `threading`, `time`, `urllib.parse`.
- **Env vars**: `BRIGHTDATA_TOKENS`, `BRIGHTDATA_API_TOKEN`, `BRIGHTDATA_TOKEN`, `BRIGHTDATA_DATASET_ID`, `BRIGHTDATA_API_BASE_URL`, `BRIGHTDATA_TIMEOUT_SECONDS` (75), `BRIGHTDATA_POLL_TIMEOUT_SECONDS` (120), `BRIGHTDATA_POLL_INTERVAL_SECONDS` (3), `BRIGHTDATA_MAX_POLL_ATTEMPTS` (30), `BRIGHTDATA_TOKEN_COOLDOWN_SECONDS` (300).
- **Secrets & DB settings**: `AppSecret("brightdata_tokens")`, `ApplicationSetting("brightdata_dataset_id")`.
- **Rate limits & costs**: Paid per-record / per-snapshot Bright Data billing; no built-in spend cap or request budget limit.

## Data & DB
- **Reads/Writes (indirectly)**: `app_secrets` (`AppSecret`), `application_settings` (`ApplicationSetting`). Does not touch `facebook_posts` directly (handled by `app/link_analysis.py`).
- **Migrations needed**: None for the client; optional Redis/DB-backed token cooldown table for multi-process deployments.

## Coupling
- **Imports from app**: Only lazy imports of `secrets_store`, `services`, and `extensions.db`.
- **App imports from it**: `app/link_analysis.py`, `app/routes/developer.py`, `app/api_trace.py`.
- **Hard-coded values**: Default Facebook dataset ID `"gd_lyclm1571iy3mv57zw"`, `FAILOVER_STATUSES = {401, 402, 403, 429}`, `QUOTA_ERROR_KEYWORDS`, connect timeout `min(5.0, timeout_seconds)`, max 50 tokens in `routes/developer.py:914`.
- **App/Facebook-specific logic mixed in**: `_normalize_scraped_entry()`, `_extract_attachment_urls()`, and `_compute_engagement_score()` hard-code Bright Data's Facebook-post JSON schema (`num_likes_type`, `comments_count`, `shortcode`, `post_image`, etc.).
- **Global state**: Process-local `_COOLDOWN_LOCK` and `_TOKEN_COOLDOWNS: dict[str, float]` keyed by 16-hex SHA-256 token fingerprint.

## Configuration today
- **DB > Env > Hard-coded**: `tokens` (`AppSecret` > env), `dataset_id` (`ApplicationSetting` > env > `"gd_lyclm1571iy3mv57zw"`).
- **Env > Hard-coded**: `base_url`, `timeout_seconds`, `poll_timeout_seconds`, `poll_interval_seconds`, `max_poll_attempts`, `cooldown_seconds`.
- **Hard-coded**: Failover status set, quota keywords, Facebook field mapper.

## Extraction rating (1-5 each, with a one-line justification)
- **Separability: 4/5** — Clean 535-line module with only lazy imports of `secrets_store`/`services`/`db` and zero ORM coupling.
- **Editability: 4/5** — Well-factored functions with clear token-failover and polling boundaries; easy to separate generic Datasets v3 client from Facebook post parser.
- **Configurability: 4/5** — Tokens, dataset ID, base URL, timeouts, polling cadence, and cooldowns are all configurable via DB or env.
- **Test coverage / verifiability: 4/5** — Thoroughly exercised across 12 tests in `tests/test_brightdata_evolution_links.py` (failover, 202 polling, secret masking/encryption, developer CRUD; NDJSON fallback & non-failover 400 untested; static audit did not run `pytest`).
- **Overall Core-readiness: 4.0/5**

## Extraction plan
1. Move to `packages/py-core/basitix_core/integrations/brightdata.py` split into:
   - `BrightDataDatasetsClient` (generic Datasets v3 scrape/poll/download + token pool failover).
   - `FacebookPostNormalizer` (optional adapter for Facebook dataset schema, kept in `brightdata_facebook.py` or CRM).
2. Inject a `TokenCooldownStore` interface (in-memory default, Redis/DB implementation for multi-worker apps) and a `BrightDataConfig` dataclass instead of lazy `secrets_store` imports.
3. Fix the cooldown-bypass and duplicate-billing bugs (below) during extraction.
4. Proposed public interface:
   ```python
   @dataclass(frozen=True)
   class BrightDataConfig:
       tokens: tuple[str, ...]
       dataset_id: str
       base_url: str = "https://api.brightdata.com"
       timeout_seconds: float = 75.0
       poll_timeout_seconds: float = 120.0
       poll_interval_seconds: float = 3.0
       max_poll_attempts: int = 30
       cooldown_seconds: float = 300.0
       skip_when_all_cooled: bool = True

   class BrightDataDatasetsClient:
       def __init__(self, cfg: BrightDataConfig, cooldown_store: CooldownStore | None = None,
                    session: requests.Session | None = None): ...
       def scrape_records(self, inputs: Sequence[dict], dataset_id: str | None = None) -> list[dict]: ...
       def scrape_urls(self, urls: Sequence[str], normalizer: Callable[[dict], dict] | None = None) -> dict[str, dict]: ...
       def public_summary(self) -> dict: ...
       def reset_cooldowns(self) -> None: ...
   ```
5. **Extension points**: Dataset-specific `RecordNormalizer`, pluggable `CooldownStore`, `BudgetGuard` (daily/monthly scrape quota hook).

## Risks & blockers
- **Duplicate billing on slow 202 snapshots**: `_poll_and_download_snapshot()` raises `_TokenFailure` on poll timeout (120s), causing `scrape_urls()` to submit a **new billable `/scrape`** on the next token while the first snapshot is still running.
- **Cooldown bypass when all tokens are cooled (`brightdata.py:204`)**: `_ordered_token_candidates()` returns `healthy + cooled`, so when every token is cooled down, every worker tick still hammers all cooled tokens immediately.
- **Worker head-of-line blocking**: Synchronous polling blocks up to `N × 195s` inside the single-threaded `mm-worker` (see [background-worker-scheduler.md](./background-worker-scheduler.md)).
- **No spend cap & ToS risk**: Inbound spam bursts of unique Facebook URLs can trigger unbounded billable scrapes; third-party Facebook scraping is subject to platform ToS and schema drift.
- **Process-local cooldowns**: `_TOKEN_COOLDOWNS` is lost on restart and not shared across WSGI/worker processes.

## Effort
**S** — Depends only on [secrets-and-settings.md](./secrets-and-settings.md) for credential loading; precedes decoupling [link-scraper.md](./link-scraper.md).
