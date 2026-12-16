# PWA, App Shell & Service Worker

## Purpose
Turns the web application into an installable offline-capable Progressive Web App (Android, Desktop, iOS Safari) with a strictly zero-API-caching precached app shell, safe user-prompted update activation, and Service Worker notification click routing.

## Where it lives
- `app/static/sw.js` (236 lines — `SHELL_CACHE = "corecrm-shell-v76"`, 90 precached `SHELL_ASSETS`, cache-first static fetch, strict `/api*` bypass, `SKIP_WAITING`, `CLEAR_DATA_CACHES`, `notificationclick`)
- `app/static/manifest.webmanifest` (33 lines — RTL Arabic standalone manifest & icons)
- `app/static/offline.html` (26 lines — CSP-safe RTL offline fallback page)
- `app/static/js/pwa.js` (250 lines — SW registration, update toast flow, `beforeinstallprompt`, iOS Safari guidance, `createInstallAppControl()`)
- `app/__init__.py` (L84–113 — `revalidate_static`, `/offline.html`, `/manifest.webmanifest`, `/sw.js` with `Service-Worker-Allowed: /`)
- `app/templates/index.html` (manifest link, theme-color, icons, font preloads)
- Static icons: `app/static/img/icon-192.png`, `icon-512.png`, `icon-maskable-512.png`
- Tests: `tests/test_pwa.py` (111 lines — validates CSP, icon RGB/dimensions, zero API caching, no `skipWaiting()` in `install`, and 100% coverage of static `.js`/`.css` files in `SHELL_ASSETS`)

## How it works
- **Registration & Updates (`pwa.js`)**: `initPwa()` registers `/sw.js` (`scope: "/"`, `updateViaCache: "none"`), polls `swReg.update()` on `visibilitychange`, `online`, and bfcache `pageshow`. Because `sw.js` never calls `skipWaiting()` during `install`, waiting updates trigger a persistent toast `"New version available. Refresh."` → posts `SKIP_WAITING` → reloads once on `controllerchange`.
- **Caching Boundary (`sw.js`)**: Immediately returns (network passthrough) for non-`GET`, `Range` requests, `/sw.js`, `/api/auth*`, and ALL `/api*` paths (data caching lives strictly in [offline-storage-indexeddb-and-owner-crypto.md](./offline-storage-indexeddb-and-owner-crypto.md)). Serves precached fonts and shell assets `cacheFirst` with fallback `/` → `/offline.html`.
- **Install UX**: Captures `beforeinstallprompt` on Chromium/Desktop and detects iOS Safari (incl. iPadOS desktop-UA Macintosh touch) to guide `"Share > Add to Home Screen"`.
- **Notification Click**: `sw.js` focuses an existing same-origin tab and posts `{ type: "OPEN_CHAT", chatId, agentCode }` or opens `/#whatsapp/<chatId>`.

## External dependencies
- **Browser APIs**: Service Worker, Cache Storage, Web App Manifest, `beforeinstallprompt`.
- **Flask**: `send_from_directory` routes in `app/__init__.py`.
- **Env vars / Secrets / DB**: None.

## Data & DB
- **Browser CacheStorage**: `corecrm-shell-v76` (static shell assets only; legacy `corecrm-api-*` caches cleared via `CLEAR_DATA_CACHES`).
- **Backend DB**: None.

## Coupling
- **Imports from app**: `pwa.js` imports only `api.js` (`toast`) and `i18n.js` (`t`). `sw.js` has zero JS imports.
- **App imports from it**: `app.js` calls `initPwa()` and `clearOfflineDataCaches()`; `settings.js` & `SettingsPage.js` mount `createInstallAppControl()`.
- **Hard-coded values**: `CACHE_VERSION = "v76"`, `CACHE_PREFIX = "corecrm-"`, manually curated 90-entry `SHELL_ASSETS` list with hand-maintained `?v=...` query strings, `manifest.webmanifest` `"بسيط CRM"` branding, `notificationclick` hardcoded `/#whatsapp/<chatId>` route.
- **Global state**: Module-level install-prompt state and subscriber set in `pwa.js`.

## Configuration today
- **Hard-coded**: Cache version/prefix, asset list, manifest branding/colors/icons, notification click route.

## Extraction rating (1-5 each, with a one-line justification)
- **Separability: 4/5** — `pwa.js` and the SW lifecycle pattern are cleanly isolated; only the hardcoded `SHELL_ASSETS` list, `corecrm-` prefix, and `#whatsapp/` click route are app-specific.
- **Editability: 3/5** — Manual `?v=...` cache-busting query strings must be kept in sync across `sw.js`, `index.html`, `offline.html`, and 4 JS modules (enforced by `test_pwa.py` but error-prone).
- **Configurability: 2/5** — Cache prefix, precache manifest, branding, and notification click routing are hard-coded rather than generated per app.
- **Test coverage / verifiability: 4/5** — `tests/test_pwa.py` enforces strict security/completeness invariants (zero API caching, CSP, full `SHELL_ASSETS` coverage), though real browser SW lifecycle is not integration-tested (static audit did not run `pytest`).
- **Overall Core-readiness: 3.25/5**

## Extraction plan
1. Move `pwa.js` into `packages/ui/pwa/index.js` and create a templated/build-generated Service Worker generator (`packages/ui/pwa/sw-template.js` + `packages/py-core/basitix_core/pwa.py` Flask blueprint serving `/sw.js`, `/manifest.webmanifest`, `/offline.html` from app config + auto-hashed static asset list).
2. Parameterize `cachePrefix`, `appName`, `icons`, `themeColor`, and `notificationClickUrlBuilder` per app (CRM, POS, Teacher).
3. Eliminate hand-maintained `?v=...` strings by auto-generating the precache asset manifest from file content hashes at build/startup time.
4. Proposed public interface:
   ```js
   export function initPwa(options: {
     swUrl?: string;
     onUpdateAvailable?: (applyUpdate: () => void) => void;
     onInstallStateChange?: (state: InstallState) => void;
   }): PwaController;
   ```
   ```python
   def register_pwa_routes(app: Flask, cfg: PwaConfig) -> None: ...
   ```
5. **Extension points**: Per-app `PwaConfig` (manifest, icons, precache globs, `notificationclick` handler), custom update prompt UI.

## Risks & blockers
- **Fragile manual `?v=...` ESM cache busting**: `app.js`, `developer.js`, `agents.js`, `AssignedReachSection.js`, `index.html`, `offline.html`, and `sw.js` carry manual query-string versions; any mismatch creates duplicate ES module instances and breaks module singletons.
- **Legacy brand prefix**: `corecrm-shell-v76` / `corecrm-api-*` prefixes persist across `sw.js` and `pwa.js`.
- **No automated browser SW test**: Update flow (`SKIP_WAITING` → `controllerchange`) and offline navigation fallback are only statically asserted, not executed in Playwright/browser CI.

## Effort
**S** — Independent frontend/Flask module; works cleanly alongside [offline-storage-indexeddb-and-owner-crypto.md](./offline-storage-indexeddb-and-owner-crypto.md).
