# Background Worker & In-Process Task Scheduler

## Purpose
Runs two in-process daemon threads alongside the Waitress/Flask server to continuously process messaging pipelines, outbound deliveries, Evolution sync/pruning, assignment expiry, and media optimization/maintenance.

## Where it lives
- `app/worker.py` (118 lines — `Worker` class, `process_media_lifecycle()`, `start_worker()`)
- `run.py` (80 lines — CLI server entrypoint, `MM_DISABLE_WORKER` gate, Waitress + `Worker` startup/shutdown)
- `desktop/main.py` (also invokes `start_worker(app)`)

## How it works
- **Startup (`run.py:48-65`)**: Runs `services.startup(app)` (migrations, `outbound_queue.recover_expired_processing_jobs()`, `bootstrap_owner()`) and `ops.config_report(app)`, then calls `start_worker(app)` unless `MM_DISABLE_WORKER=1` or Flask's reloader parent is active.
- **Thread 1 — `mm-worker` (`Worker.run`, default `interval=2.0s`)**:
  - On start: recovers expired outbound leases and interrupted `agents_data` checkpoints.
  - Every ~2s: runs `messaging.process_pending(10)` (5 sequential batches: link analysis, media download, AI runs, outbound queue, morning viewing notifications).
  - Every 60s: `assignments.expire_due_assignments()`.
  - Every 30s (when Evolution active & not `TESTING`): recovers checkpoints, retries failed webhook events, archives pending media, syncs PFPs, and syncs connected lines.
  - Every 3600s (when Evolution active): prunes 30-day completed webhook events and unlinked contact avatars.
- **Thread 2 — `mm-media-worker` (`Worker._run_media`, `max(interval, 2.0)`)**:
  - Runs `process_media_lifecycle()`: `media_lifecycle.process_jobs()`, `process_deletions()`, `media_maintenance.schedule_due()`, `process_next()`.
- **Shutdown**: `worker.stop()` sets `_halt` and `media_maintenance.stop_event`, joining both threads up to 10s each.
- **Ad-hoc threads**: `outbound_queue.trigger_async_drain()` spawns separate per-message daemon threads outside `Worker`.

## External dependencies
- **Libraries**: Stdlib `threading`, `time`; `waitress` (`run.py`).
- **Env vars**: `MM_DISABLE_WORKER` (`run.py:65`), `WERKZEUG_RUN_MAIN`.
- **Secrets / External APIs**: None directly (delegated to scheduled tasks).

## Data & DB
- Indirectly reads/writes nearly every operational queue table (`outbound_jobs`, `link_preview_cache`, `ai_processing_runs`, `media_jobs`, `media_pending_deletions`, `maintenance_runs`, `evolution_webhook_events`, `sync_checkpoints`, `property_assignments`).
- **Migrations needed**: None for an in-process registry scheduler; would need a jobs/locks table (or Redis/Celery/RQ/APScheduler) for multi-process leader election.

## Coupling
- **Imports from app**: Hard-codes imports of `agents_data`, `messaging`, `outbound_queue`, `assignments`, `integrations.evolution`, `media_lifecycle`, `media_maintenance`, `extensions.db`.
- **App imports from it**: `run.py`, `desktop/main.py`, `tests/test_ops.py`.
- **Hard-coded values**: `interval=2.0`, `evo_sync_interval=30.0`, `evo_prune_interval=3600.0`, `assign_expiry_interval=60.0`, max backoff `60s`, stop join timeout `10s`, batch sizes (`10`, `20`, `5`, `15`), `retention_days=30`.
- **Global state**: Mutates module-level `media_maintenance.stop_event` on `stop()`.

## Configuration today
- **Env only**: `MM_DISABLE_WORKER` (`0`/`1`).
- **Hard-coded**: All task registrations, intervals, batch limits, error backoff cap, and thread count.

## Extraction rating (1-5 each, with a one-line justification)
- **Separability: 3/5** — Only 118 lines, so the thread/backoff loop is tiny, but all 12 scheduled callables and intervals are hard-coded inside `Worker.run()` / `_run_media()`.
- **Editability: 3/5** — Simple to modify, but tightly coupled to `messaging.process_pending()` re-raising aggregate errors and sticky `media_maintenance.stop_event`.
- **Configurability: 1/5** — Only a binary on/off env flag (`MM_DISABLE_WORKER`); no task registry or per-task interval config.
- **Test coverage / verifiability: 2/5** — Only 2 basic tests in `tests/test_ops.py` (start/stop and single error survival); periodic intervals, Evolution tasks, media lifecycle error handling, and restart behavior are untested (static audit did not run `pytest`).
- **Overall Core-readiness: 2.25/5**

## Extraction plan
1. Replace hard-coded loops with a generic task-registry scheduler in `packages/py-core/basitix_core/scheduler.py` supporting named lanes (e.g., `fast-io`, `slow-external`, `media`, `maintenance`), per-task intervals, independent per-task backoff, and per-lane stop events.
2. Move each CRM/WhatsApp/AI/Media task to register itself on app startup instead of `worker.py` importing domain modules.
3. Add optional PostgreSQL advisory-lock leader election (or Celery/RQ adapter) so multi-worker deployments don't double-run periodic jobs.
4. Proposed public interface:
   ```python
   @dataclass(frozen=True)
   class ScheduledTask:
       name: str
       fn: Callable[[], None]
       interval_seconds: float
       lane: str = "default"
       run_on_start: bool = False
       enabled_if: Callable[[], bool] | None = None
       max_backoff_seconds: float = 60.0

   class TaskScheduler:
       def __init__(self, app_context_factory, on_error: Callable[[str, Exception], None] | None = None): ...
       def register(self, task: ScheduledTask) -> None: ...
       def start(self) -> None: ...
       def stop(self, timeout_seconds: float = 10.0) -> None: ...
   ```
5. **Extension points**: Pluggable lane executors (threaded in-process vs external worker), `LeaderElector` protocol, telemetry/metrics hooks.

## Risks & blockers
- **Severe head-of-line blocking**: Slow Bright Data polls (up to 195s/token), Gemini calls, and Evolution typing delays all share ONE `mm-worker` thread.
- **Cross-task failure penalty (`worker.py:83-89`)**: Any sub-batch error in `messaging.process_pending()` raises `RuntimeError`, skipping `assignments` + `evolution` tasks for that tick and exponentially backing off the entire `mm-worker` up to 60s.
- **Sticky `media_maintenance.stop_event` (`worker.py:109`)**: `stop()` sets the global event, but `start()` never clears it — restarting a worker in-process breaks maintenance.
- **`process_media_lifecycle()` short-circuits (`worker.py:11-26`)**: A failure in `process_jobs()` aborts `process_deletions()`, `schedule_due()`, and `process_next()`.
- **Single-process only**: Cannot scale horizontally across multiple WSGI workers without duplicate periodic execution or moving workers to a dedicated process.

## Effort
**S** — Zero upstream dependencies; building a clean registry scheduler first simplifies extracting [evolution-anti-ban-outbound-queue.md](./evolution-anti-ban-outbound-queue.md), [link-scraper.md](./link-scraper.md), and [media-storage-and-lifecycle.md](./media-storage-and-lifecycle.md).
