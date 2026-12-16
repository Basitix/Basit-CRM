# Media Storage, Image Optimization Lifecycle & Maintenance

## Purpose
Provides path-safe disk storage and AVIF/WebP image encoding (`media_store`), a 3-stage background image optimization and verified-deletion state machine (`media_lifecycle`), and a resumable, dry-run-capable storage maintenance runner (`media_maintenance`).

## Where it lives
- `app/media_store.py` (221 lines — DB-free path safety, EXIF stripping, AVIF/WebP encoding, visual quality verification)
- `app/media_lifecycle.py` (578 lines — 3-stage optimization jobs, CPU/RAM pressure deferral, verified deletion queue, storage stats)
- `app/media_maintenance.py` (457 lines — resumable singleton maintenance runner, 10 step functions, heartbeat & schedule)
- `app/routes/media_admin.py` (178 lines — `/api/dev/media/*`, `/api/dev/logs*`, `/api/whatsapp/media/<id>/thumb`, `/protect`)
- `app/models.py`: `MessageMedia` (L417), `MediaJob` (L454), `MediaPendingDeletion` (L477), `MaintenanceRun` (L497), `PropertyMedia` (L165 — currently bypasses `media_store`!)
- Migration: `j4e5f6a7b8c9_media_lifecycle.py`
- Worker loop: `app/worker.py:process_media_lifecycle()`
- Frontend: `app/static/js/media.js` (1,677 lines, global `window.MMMedia` viewer/player), `app/static/js/devmedia.js` (122 lines), `app/static/js/components/MediaUploadFlow.js` (588 lines)
- Tests: `tests/test_media_lifecycle.py` (15 tests), `tests/test_media_maintenance.py` (14 tests)

## How it works
- **Storage & Encoding (`media_store.py`)**: `path_of(rel)` enforces path-traversal boundaries under `MEDIA_DIR/whatsapp`. `encode_variant()` transposes EXIF, strips GPS/metadata (preserving ICC profile), detects screenshots (`<=4096` colors), writes atomically via `.part` + `os.replace`, and `verify_variant()` decodes and checks aspect ratio + 48×48 visual diff (`mean <= 14/255`).
- **3-Stage Lifecycle (`media_lifecycle.py`)**: `on_stored()` enqueues `initial` `MediaJob` (stage 0→1: creates `thumb`/`preview`/`optimized` keeping original). After `monthly_days` (30d), `run_monthly()` promotes stage 1→2 and queues the original in `MediaPendingDeletion`. After `yearly_days` (365d), `run_yearly()` re-encodes stage 2→3. `process_deletions()` never deletes a referenced or last-remaining copy and uses exponential backoff. `under_pressure()` defers deep work via `psutil` CPU/RAM thresholds.
- **Maintenance Runner (`media_maintenance.py`)**: `request()` enforces a singleton active run (`uq_maintenance_active`); `execute()` runs a subset of 10 `STEP_FUNCS` (`backfill`, `deletions`, `optimize`, `monthly`, `yearly`, `retry_jobs`, `clean_pfps`, `clean_temp`, `integrity`, `report`) with 1-second heartbeats, `stop_event` interruption, and dry-run previews.

## External dependencies
- **Libraries**: `Pillow` (optional AVIF plugin), optional `psutil` (CPU/RAM pressure checks), `SQLAlchemy` (PostgreSQL `FOR UPDATE SKIP LOCKED`, partial unique indexes, `split_part`), `Flask`.
- **Env vars**: `MM_MEDIA_DIR` (defaults to `<instance_path>/media`).
- **Secrets / External APIs**: None.

## Data & DB
- **Reads/Writes**: `message_media`, `media_jobs`, `media_pending_deletions`, `maintenance_runs`, `application_settings` (`media_*` settings + `media_last_monthly_at`/`media_last_yearly_at`).
- **Also reads/cleans**: `messages`, `conversations`, `client_contacts` (PFP cleanup in `step_clean_pfps`).
- **Migrations needed**: Abstract `MessageMedia` into a generic `media_assets` table (or polymorphic FK) so property photos, field uploads, POS receipts, and Teacher attachments share the same optimization/deletion pipeline.

## Coupling
- **Imports from app**:
  - `media_store.py`: only `current_app.config["MEDIA_DIR"]` (zero DB/CRM imports!).
  - `media_lifecycle.py`: coupled to `MessageMedia`, `Message`, `Conversation`, `services.get_setting`.
  - `media_maintenance.py`: coupled to `media_lifecycle`, `integrations.evolution.delete_contact_avatar`, `ClientContact`, `Conversation`, `MessageMedia`, `services`.
  - `routes/media_admin.py`: mixes media admin, `/api/dev/logs` (belongs in [observability-ops-and-backup.md](./observability-ops-and-backup.md)), and WhatsApp thumbnail/protect endpoints.
- **App imports from it**: `messaging.py`, `integrations/evolution.py`, `worker.py`, `routes/whatsapp.py`, `routes/media_admin.py`. *(Notably, `app/properties.py` does NOT use `media_store.py`.)*
- **Hard-coded values**: `media_store.py:base_dir()` hard-codes `/ "whatsapp"` suffix, `PROFILES` dimensions/qualities, `MAX_PIXELS = 80_000_000`; `media_maintenance.py:SCHEDULE` hard-codes `(30, 365)` days instead of reading `monthly_days`/`yearly_days` from settings; `MediaUploadFlow.js` hard-codes Arabic-only labels and 15MB/100MB caps.
- **Global state**: `media_maintenance.stop_event` (`threading.Event`), `_last_check` (600s schedule throttle).

## Configuration today
- **Env**: `MM_MEDIA_DIR`.
- **DB (`application_settings`)**: `media_image_format`, `media_min_savings_pct`, `media_min_savings_kb`, `media_monthly_days`, `media_yearly_days`, `media_pfp_retention_days`, `media_max_job_attempts`, `media_pressure_cpu`, `media_pressure_ram`, `media_job_batch`.
- **Hard-coded**: Subdirectory layout, encoding profiles, visual diff threshold, `SCHEDULE` intervals (30/365d), stale timeouts (`STALE_JOB=15m`, `STALE_RUN=3m`).

## Extraction rating (1-5 each, with a one-line justification)
- **Separability: 4/5** — `media_store.py` is already 5/5 isolated; `media_lifecycle.py` and `media_maintenance.py` only need `MessageMedia` generalized to a `MediaAsset` protocol and `step_clean_pfps` extracted as a plugin step.
- **Editability: 4/5** — Very well-engineered, modular pipeline with atomic writes, verification guards, and clean crash recovery.
- **Configurability: 4/5** — Most lifecycle thresholds are DB-configurable via `/api/dev/media/settings`; parameterizing `base_dir`, `PROFILES`, and fixing `SCHEDULE` makes it fully app-configurable.
- **Test coverage / verifiability: 5/5** — 29 thorough tests in `tests/test_media_lifecycle.py` and `tests/test_media_maintenance.py` covering corruption, EXIF/GPS stripping, dry runs, crash recovery, CPU deferral, and RBAC (static audit did not run `pytest`).
- **Overall Core-readiness: 4.25/5**

## Extraction plan
1. Lift `app/media_store.py` immediately into `packages/py-core/basitix_core/media/store.py` with parameterized `root_dir` (removing hard-coded `/ "whatsapp"`) and optional S3/object-storage adapter interface.
2. Extract `media_lifecycle.py` and `media_maintenance.py` into `packages/py-core/basitix_core/media/{lifecycle,maintenance}.py` operating on a generic `MediaAsset` repository/table.
3. Convert `STEP_FUNCS` into a pluggable step registry so CRM registers `clean_pfps` while Core ships `backfill`, `deletions`, `optimize`, `monthly`, `yearly`, `retry_jobs`, `clean_temp`, `integrity`, `report`.
4. Move `/api/dev/logs*` out of `routes/media_admin.py` to [observability-ops-and-backup.md](./observability-ops-and-backup.md); unify `PropertyMedia` and field media onto Core `MediaStore`.
5. Proposed public interface:
   ```python
   @dataclass(frozen=True)
   class MediaStoreConfig:
       root_dir: Path
       profiles: Mapping[str, tuple[int, int, int]] = DEFAULT_PROFILES
       max_pixels: int = 80_000_000
       preference: Literal["auto", "avif", "webp"] = "auto"

   class LocalMediaStore:
       def __init__(self, cfg: MediaStoreConfig): ...
       def resolve_safe_path(self, rel: str) -> Path: ...
       def write_atomic(self, subdir: str, ext: str, data: bytes) -> StoredFile: ...
       def encode_variant(self, src_rel: str, purpose: str, subdir: str) -> VariantResult: ...
       def verify_variant(self, rel: str, source_rel: str, max_side: int | None = None) -> bool: ...
       def delete(self, rel: str) -> bool: ...

   class MaintenanceRunner:
       def register_step(self, name: str, fn: StepFunc) -> None: ...
       def request(self, kind: str, *, dry_run: bool = False, actor: str | None = None) -> MaintenanceRun: ...
       def process_next(self) -> bool: ...
   ```
6. **Extension points**: `StorageBackend` (local disk vs S3/R2), custom `MaintenanceStep` registry, `ReferenceChecker` callback for safe deletion.

## Risks & blockers
- **`SCHEDULE` ignores DB settings**: `media_maintenance.py` hard-codes `(30, 365)` days even if an operator changes `monthly_days` / `yearly_days` in settings.
- **Bypassed by CRM property & field uploads**: `app/properties.py` writes `MEDIA_DIR/properties` and `MEDIA_DIR/fields` directly without atomic `.part` writes, path-traversal guards, optimization, or orphan cleanup.
- **Synchronous disk walks on HTTP overview**: `storage_stats()` runs `rglob("*")` inside `GET /api/dev/media/overview` (risk of slow requests on large volumes); `_referenced()` loads all paths into an in-memory Python `set`.
- **Frontend gaps**: `media.js` calls `fetch()` directly (bypassing `api.js` offline guard); `MediaUploadFlow.js` hard-codes Arabic-only strings even in English UI mode.

## Effort
**S** (for `media_store`) / **M** (for `media_lifecycle` + `media_maintenance`) — Depends on [secrets-and-settings.md](./secrets-and-settings.md) and [background-worker-scheduler.md](./background-worker-scheduler.md).
