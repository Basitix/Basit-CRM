# Desktop Wrapper (PyWebView)

## Purpose
Packages the Flask web application and background worker into a native local desktop window using Waitress + `pywebview` (falling back to the system browser when `pywebview` is unavailable). *(Discovered during audit; not named in initial prompt.)*

## Where it lives
- `desktop/main.py` (68 lines — `TITLE`, `start_server()`, `main()`)

## How it works
- Creates the Flask app via `app.create_app()`, executes `services.startup(app)` inside an app context, and starts `app.worker.start_worker(app)`.
- Binds `waitress.server.create_server` on `127.0.0.1` (ephemeral port `0` unless `MM_PORT` is set) on a daemon thread.
- Supports `--check` CLI flag to probe `GET /api/auth/me` and exit (for packaging smoke checks).
- Opens a `pywebview` window (`1360×860`, min `1000×640`) pointing at `http://127.0.0.1:<port>/`, falling back to `webbrowser.open()`, and displays a `tkinter.messagebox.showerror` dialog on startup errors. Cleanly stops the worker and server on close.

## External dependencies
- **Libraries**: `waitress`, optional `pywebview>=5.0`, optional stdlib `tkinter`, `webbrowser`, `urllib.request`, `threading`.
- **Env vars**: `MM_PORT` (default `0`).
- **Secrets / External APIs**: None directly.

## Data & DB
- None directly (triggers `services.startup(app)` migrations/bootstrap).

## Coupling
- **Imports from app**: `app.create_app`, `app.services`, `app.worker.start_worker`.
- **App imports from it**: None.
- **Hard-coded values**: Legacy `TITLE = "MM Properties - by Siefmohamed"`, error string `"MM Properties could not start."`, host `"127.0.0.1"`, window dimensions `1360×860` / min `1000×640`, health probe path `"/api/auth/me"`.
- **Global state**: None.

## Configuration today
- **Env**: `MM_PORT`.
- **Hard-coded**: App title, window size, startup hooks, health check path.

## Extraction rating (1-5 each, with a one-line justification)
- **Separability: 5/5** — 68 lines importing only 3 callables (`create_app`, `services.startup`, `start_worker`).
- **Editability: 5/5** — Minimal, self-contained launcher script with zero complex state.
- **Configurability: 2/5** — Only `MM_PORT` is configurable; window title, dimensions, branding, and health endpoint are hard-coded (and still carry legacy `"MM Properties"` branding).
- **Test coverage / verifiability: 1/5** — Zero automated tests exist for `desktop/main.py` (even `--check` is untested).
- **Overall Core-readiness: 3.25/5**

## Extraction plan
1. Move into `packages/py-core/basitix_core/desktop_launcher.py` as a parameterized launcher function reusable by CRM, POS, and Teacher desktop builds.
2. Add logging + optional `api_trace` + `ops.config_report` parity with `run.py`, and add a `--check` unit test.
3. Proposed public interface:
   ```python
   @dataclass(frozen=True)
   class DesktopAppConfig:
       title: str
       width: int = 1360
       height: int = 860
       min_size: tuple[int, int] = (1000, 640)
       host: str = "127.0.0.1"
       port: int = 0
       health_path: str = "/api/auth/me"
       waitress_threads: int = 6

   def launch_desktop_app(app_factory: Callable[[], Flask], cfg: DesktopAppConfig, *,
                          startup_fn: Callable[[Flask], None] | None = None,
                          worker_factory: Callable[[Flask], Any] | None = None,
                          check_only: bool = False) -> int: ...
   ```
4. **Extension points**: Custom `startup_fn`, `worker_factory`, logging initializer, and `DesktopAppConfig`.

## Risks & blockers
- **Stale branding**: Still displays `"MM Properties - by Siefmohamed"` and `"MM Properties could not start."`.
- **Parity gap with `run.py`**: Does not install `api_trace`, does not configure stdout logging, and does not run `ops.config_report(app)` before launching.
- **Zero test coverage**: Packaging regressions won't be caught by CI.

## Effort
**S** — Independent launcher; depends loosely on [background-worker-scheduler.md](./background-worker-scheduler.md) and [observability-ops-and-backup.md](./observability-ops-and-backup.md) for parity.
