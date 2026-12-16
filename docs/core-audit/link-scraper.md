# Link Scraper & Preview Analyzer

## Purpose
Extracts URLs and property reference codes from messages, caches public-web OpenGraph/Twitter metadata and preview images with SSRF-pinned HTTPS fetching, routes Facebook post URLs to Bright Data, and resolves viewer-authorized property reference cards.

## Where it lives
- `app/link_analysis.py` (815 lines — URL/code extraction, queue, SSRF-hardened fetcher, HTML metadata parser, Bright Data bridge, `FacebookPost` upsert, agent matching, property ref resolver)
- `app/leads.py` (38 lines — `extract_urls()`, `normalize_facebook_url()`, `facebook_urls_in()`)
- Models in `app/models.py`: `LinkPreviewCache` (L520), `FacebookPost` (L539)
- Migrations: `f1a2b3c4d5e6_whatsapp_link_previews.py`, `p9j0k1l2m3n4_facebook_posts_and_client_agent_binding.py`
- Tests: `tests/test_link_analysis.py` (7 tests), `tests/test_brightdata_evolution_links.py` (12 tests)

## How it works
- **Extraction & Queueing**: `extract_urls()` and `message_urls()` pull up to 3 URLs from `Message.body` and `Message.meta["context_links"]`; `queue_message()` inserts/refreshes `LinkPreviewCache` rows (`url_hash = sha256(url)`, `state = "pending"`).
- **Batch Worker (`process_pending(limit=10)`)**: Resets stale `processing` rows (>10 min) and claims due `pending`/retryable `failed` rows via `FOR UPDATE SKIP LOCKED`.
  - **Facebook branch**: If [brightdata-api.md](./brightdata-api.md) is configured, expands shortlinks (`_resolve_facebook_short_url()`), batch-scrapes via `brightdata.scrape_urls()`, upserts `FacebookPost` (`upsert_facebook_post()`), matches agent by phone/name (`match_agent_for_post_text()`), calls `messaging.reconcile_post_agent_attribution()`, downloads thumbnail via `fetch_public_image_bytes()`, updates `LinkPreviewCache`, and backfills inquiries (`agents_data`). Failures retry with backoff `(60, 180, 600, 1800)`s up to 5 attempts and log `SystemEvent(kind="scrape_failed")`.
  - **Public HTTPS branch**: Under `_FETCH_LIMIT = BoundedSemaphore(2)`, `analyze_url()` calls `_fetch_pinned_https()` → `_public_destination()` (HTTPS port 443 only, all resolved IPs must be `is_global`, connects to pinned IP via `_PinnedHTTPSConnection` with SNI, max 3 redirects, 4s deadline, 1 MiB page cap, rejects compressed responses). `_MetadataParser` extracts OG/Twitter/HTML metadata; `_image()` downloads up to 300 KiB validated JPEG/PNG/WebP.
- **Property Resolution**: `extract_property_codes()` / `extract_all_property_ids()` scan canonical `A###-AAA-######` and `REF-###` patterns; `resolve_property_reference(actor, code)` returns RBAC-scoped `CentralProperty`/`InventoryEntry` details.

## External dependencies
- **Third-party APIs**: Bright Data (via [brightdata-api.md](./brightdata-api.md)), arbitrary public HTTPS servers, Facebook shortlink hosts (`fb.me`, `l.facebook.com`, `lm.facebook.com`).
- **Libraries**: Stdlib `http.client`, `ssl`, `socket`, `ipaddress`, `html.parser`, `urllib.parse`, `hashlib`, `threading`; `requests` (lazy import in `_resolve_facebook_short_url`).
- **Env vars / Secrets**: None directly (Bright Data config delegated to `brightdata.py`).
- **Rate limits & costs**: In-process semaphore of 2 concurrent fetches; Facebook URLs incur Bright Data per-scrape costs.

## Data & DB
- **Reads/Writes**: `link_preview_cache` (`LinkPreviewCache`), `facebook_posts` (`FacebookPost`), plus indirect writes via `messaging` and `agents_data` (`system_events`, `property_inquiries`, `client_contacts`, `activity_events`).
- **Reads**: `central_properties`, `inventory_entries`, `inventories`, `user_accounts`, `whatsapp_phone_numbers`.
- **Migrations needed**: Keep `link_preview_cache` in Core without CRM-specific `property_codes` column (replace with generic `extracted_entities` JSONB); keep `facebook_posts` in CRM or a social-scraper extension.

## Coupling
- **Imports from app**: `extensions.db`, `models.*`; lazy imports of `properties`, `leads.normalize_facebook_url`, `agents_data`, `integrations.brightdata`, `messaging`.
- **App imports from it**: `messaging.py`, `routes/whatsapp.py`, `integrations/evolution.py` (calls private `_validated_image_bytes` at L1775!), `agents_data.py`, `ai.py`, `ai_parser.py`.
- **Hard-coded values**: `MAX_URLS_PER_MESSAGE=3`, `MAX_PAGE_BYTES=1MiB`, `MAX_IMAGE_BYTES=300KiB`, `MAX_SCRAPED_IMAGE_BYTES=2MiB`, `MAX_REDIRECTS=3`, `PREVIEW_TTL=1d`, `FAILURE_TTL=1h`, `PROCESSING_TTL=10m`, `SCRAPE_MAX_ATTEMPTS=5`, `SCRAPE_BACKOFF_SECONDS`, `_FETCH_LIMIT=2`, timeouts `4s`/`6s`, User-Agent `"MMCRM-LinkPreview/1.0"`, property code regexes.
- **CRM-specific logic mixed in**: Property code validation against `CentralProperty`/`InventoryEntry`, Egyptian phone/Arabic name agent matching (`أ/`, `م/`, `د/`), `FacebookPost` schema, `resolve_property_reference()` RBAC rules, and direct orchestration of `messaging` & `agents_data`.
- **Global state**: `_FETCH_LIMIT = threading.BoundedSemaphore(2)`.

## Configuration today
- **100% Hard-coded** — Zero env vars or `ApplicationSetting` keys in `app/link_analysis.py` or `app/leads.py`.

## Extraction rating (1-5 each, with a one-line justification)
- **Separability: 3/5** — The SSRF-hardened HTTPS fetcher (`_fetch_pinned_https`, `_MetadataParser`, `fetch_public_image_bytes`) is clean, but `process_pending()` and `resolve_property_reference()` are heavily entangled with CRM models and Bright Data.
- **Editability: 3/5** — Well-scoped 815-line module, but mixes 3 distinct responsibilities (SSRF fetcher, preview cache queue, CRM attribution) and exposes private `_validated_image_bytes` to `evolution.py`.
- **Configurability: 1/5** — Every timeout, byte cap, TTL, User-Agent, concurrency limit, and backoff schedule is hard-coded.
- **Test coverage / verifiability: 4/5** — 19 tests across `test_link_analysis.py` and `test_brightdata_evolution_links.py` cover SSRF, streaming deadlines, and Bright Data E2E (`_resolve_facebook_short_url` and backoff exhaustion lack tests; static audit did not run `pytest`).
- **Overall Core-readiness: 2.75/5**

## Extraction plan
1. Split into two modules:
   - **Core (`packages/py-core/basitix_core/link_preview/`)**: SSRF-pinned HTTPS fetcher (`SafeHttpFetcher`), HTML OG/Twitter parser, magic-byte image validator (`validate_image_bytes`), and generic `LinkPreviewCache` queue with pluggable URL handlers.
   - **CRM app (`app/crm_link_enrichment.py`)**: Property-code extractor, Facebook shortlink/Bright Data handler, `FacebookPost` upsert, agent matching, and `resolve_property_reference()`.
2. Remove duplicated Arabic normalization (`_normalize_match_text` → [arabic-text-utils.md](./arabic-text-utils.md)) and image validation (`_image()` vs `_validated_image_bytes()`).
3. Proposed public interface:
   ```python
   @dataclass(frozen=True)
   class LinkPreviewConfig:
       user_agent: str = "Basitix-LinkPreview/1.0"
       page_timeout_s: float = 4.0
       image_timeout_s: float = 6.0
       max_page_bytes: int = 1024 * 1024
       max_image_bytes: int = 300 * 1024
       max_redirects: int = 3
       max_concurrent_fetches: int = 2
       preview_ttl_seconds: int = 86400
       failure_ttl_seconds: int = 3600

   class SafeLinkPreviewService:
       def __init__(self, cfg: LinkPreviewConfig, handlers: Sequence[DomainLinkHandler] = ()): ...
       def fetch_metadata(self, url: str) -> LinkMetadata: ...
       def fetch_public_image(self, url: str, max_bytes: int | None = None) -> tuple[bytes, str]: ...
       def queue_urls(self, urls: Sequence[str]) -> list[str]: ...
       def process_pending(self, limit: int = 10) -> int: ...
   ```
4. **Extension points**: `DomainLinkHandler` protocol (e.g., Bright Data Facebook handler), `EntityExtractor` hook, `ImageStorageBackend` (store thumbnails on disk/media store instead of PostgreSQL `BYTEA`).

## Risks & blockers
- **Critical SSRF bypass (`link_analysis.py:657-675`)**: `_resolve_facebook_short_url()` calls `requests.head(url, allow_redirects=True)` without `_public_destination` IP checks; crafted `l.facebook.com/l.php?u=http://169.254.169.254/...` redirects can hit internal metadata/localhost services.
- **Database bloat**: `LinkPreviewCache.image_data` stores up to 2 MiB binary blobs directly in PostgreSQL `BYTEA` (and thumbnails are also cached on disk in `MEDIA_DIR/fb_previews`).
- **Scraping ToS & strict HTTP rejections**: Rejecting `Content-Encoding: gzip/br` and non-443/HTTP URLs causes silent `unavailable` results on valid web pages; direct scraping of Facebook fails on login walls.
- **Worker blocking**: One `process_pending(limit=10)` batch can trigger slow Bright Data polls + up to 30 HTTP calls on the single worker thread.

## Effort
**M** — Independent for the pure `SafeHttpFetcher` core; depends on [brightdata-api.md](./brightdata-api.md) and [arabic-text-utils.md](./arabic-text-utils.md) to finish decoupling CRM enrichment.
