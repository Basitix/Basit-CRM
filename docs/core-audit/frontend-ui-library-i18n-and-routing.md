# Frontend UI Component Library, API Client, Hash Routing, i18n & Theme

## Purpose
Zero-bundler native ES-module frontend platform providing 26 generic UI primitives (including virtualized `DataTable`, overlays, drawers, inputs, date picker), a CSRF/offline-guarded HTTP client, hash routing with query memory, dark/light theming, Arabic/English RTL i18n, and DOM auto-upgraded form controls.

## Where it lives
- **Generic UI Primitives (`app/static/js/components/`, 26 of 34 files)**:
  - Re-exported via `index.js`: `state.js`, `Overlay.js`, `BottomSheet.js`, `Drawer.js`, `ConfirmSheet.js`, `Button.js`, `Input.js`, `Switch.js`, `SegmentedControl.js`, `Badge.js`, `Avatar.js`, `ListRow.js`, `PageHeader.js`, `EmptyState.js`, `ErrorState.js`, `Skeleton.js`, `Toast.js`, `PullToRefresh.js`, `icons.js`, `DateRangePicker.js`, `DataTableState.js`, `DataTable.js`, `logo.js`, `OfflineBanner.js`, `PrivateValue.js`, `MediaUploadFlow.js`, `MessageBubble.js`
  - Direct imports: `AppearanceControl.js` (generic), plus CRM-specific components (`ClientList.js`, `ChatView.js`, `SettingsPage.js`, `AgentTimelineChart.js`, `AssignedReachSection.js`)
- **Core Frontend Utilities**:
  - `app/static/js/api.js` (554 lines — HTTP client, CSRF, offline guard, `ApiError`, formatters, desktop drawer/confirm, `showVersionConflictDialog`)
  - `app/static/js/routing.js` (391 lines — hash router, sort/filter URL sync, `mm.route_query.v1:*` memory, WhatsApp draft handoff)
  - `app/static/js/i18n.js` (401 lines) + `app/static/js/ar_dict.js` (2,482 lines, 178.9 KB — 2,123 exact strings + 243 regex patterns + global DOM `MutationObserver`)
  - `app/static/js/theme.js` (108 lines — `system|dark|light` theme manager + crossfade + `meta[name="theme-color"]`)
  - `app/static/js/number-format.js` (43 lines — caret-preserving thousands input formatter)
  - `app/static/js/ui.js` (1,088 lines — global `MutationObserver` upgrading `<select>`/`<textarea>`/`<input type="url">`, context menus, pill renderers)
- **Styles, Fonts & Shell**: `app/static/css/{app,brand,fonts,media,mobile}.css`, `app/static/fonts/*.woff2` (Lexend, Readex Pro Arabic, IBM Plex Mono), `app/templates/index.html`, `app/static/js/app.js` (1,187 lines)
- **Tests**: `tests/ui/test_agents_routing.mjs`, `test_datatable_filtering.mjs`, `test_number_format.mjs`, `test_agents_chart.mjs`, `walkthrough.mjs`

## How it works
- **No build step**: `index.html` loads self-hosted WOFF2 fonts, 6 CSS files, global IIFE `media.js`, and ES module entry `app.js`. Inline FOUC-prevention theme script (matched by CSP SHA-256 hash) runs before paint.
- **UI Primitives**: Headless `DataTableState` + responsive `DataTable` (desktop table / mobile cards, >500-row virtualization, rich/compact density, pinned columns), accessible `Overlay` (ref-counted scroll lock, focus trap, RTL swipe) powering `BottomSheet`/`Drawer`/`ConfirmSheet`, plus form/status primitives.
- **API & Routing**: `api.js` injects `X-CSRF-Token`, enforces `dataLayer`'s Layer-2 offline write guard, classifies steps for `CoreBrain`, and normalizes `ApiError` / 409 conflict dialogs. `routing.js` manages hash navigation, filter overflow partitioning (`MAX_INLINE_FILTERS = 5`), and persisted per-route queries.
- **i18n & DOM Upgraders**: `i18n.js` translates via `t()`, `translateText()`, AND a global `MutationObserver` walking every added DOM text node/attribute in Arabic mode; `ui.js` runs a second global `MutationObserver` monkey-patching `<select>` descriptors into custom searchable dropdowns/bottom sheets.

## External dependencies
- **Zero npm/runtime dependencies** (vanilla ES modules + CSS custom properties + self-hosted fonts).
- **Env vars / Secrets / DB**: None directly (reads `UserAccount.settings.language` via `/api/auth/me`).

## Data & DB
- **Browser `localStorage`**: `theme`, `mm.route_query.v1:*`, `mm.density.workspace.*`, table column preferences (see full inventory in [offline-storage-indexeddb-and-owner-crypto.md](./offline-storage-indexeddb-and-owner-crypto.md)).

## Coupling
- **Cleanly isolated (5/5)**: 21 primitives (`state`, `Overlay`, `BottomSheet`, `Drawer`, `ConfirmSheet`, `Button`, `Input`, `Switch`, `SegmentedControl`, `Badge`, `Avatar`, `ListRow`, `PageHeader`, `EmptyState`, `ErrorState`, `Skeleton`, `Toast`, `PullToRefresh`, `icons`, `DataTableState`, `number-format`, `theme`).
- **Minor CRM coupling to clean up**:
  - `DataTable.js` hard-codes `ROW_STATUS_PRIORITY = ["incomplete","draft","unpublished","published"]` and embeds `OfflineBanner` & `ui.js`.
  - `DateRangePicker.js` and `api.js` hard-code `Africa/Cairo` timezone and `EGP`/`ج.م` currency.
  - `routing.js` hard-codes `#dashboard -> #agents` redirect and WhatsApp draft handoff (`queueWhatsAppDraft`).
  - `logo.js` hard-codes `"CRM"` in the Basitix SVG lockup; `ar_dict.js` mixes generic UI terms with 2,000+ real-estate CRM phrases.
  - `app.js` hard-codes support phone `01020889951`, personal email `contact.sief232mohamed@gmail.com`, version `v1.0.4`, and external GitHub Pages URL.
- **Global state**: Multiple module singletons (`_csrf` in `api.js`, `openDrawers` in `api.js`, `activeOverlayCleanup` in `ui.js`, 3 global `MutationObserver` instances across `i18n.js`, `ui.js`, `app.js`).

## Configuration today
- **CSS variables**: Dark/light design tokens in `app.css` / `brand.css`.
- **Hard-coded**: Timezone (`Africa/Cairo`), currency (`EGP`), brand wordmark/contact details, `ar_dict.js` monolith, storage prefixes, `MAX_INLINE_FILTERS = 5`, breakpoints (`<=1023px`, `>=768px`).

## Extraction rating (1-5 each, with a one-line justification)
- **Separability: 4/5** — 21 of 34 components plus `theme.js`, `number-format.js`, `DataTableState`, and `api.js` HTTP core are already zero-dependency ES modules ready to lift out; only `ar_dict.js`, `routing.js`, and 8 CRM components stay app-specific.
- **Editability: 3/5** — Individual primitives are clean, but the app has 3 toast systems, 4 modal/drawer implementations, 4 icon registries, 5 RTL detectors, and 3 overlapping full-body `MutationObserver`s.
- **Configurability: 3/5** — Theme tokens and responsive layouts are clean, but timezone, currency, brand lockup, storage prefixes, and i18n dictionaries are hard-coded.
- **Test coverage / verifiability: 3/5** — Good Node ESM unit tests for `DataTableState`, `DateRangePicker`, `routing`, `number-format`, and `walkthrough.mjs`, **but `theme.js`, `ui.js`, `Overlay`/`BottomSheet`/`Drawer`, `i18n.js`, and `api.js` core lack dedicated tests** (static audit did not run Node tests).
- **Overall Core-readiness: 3.25/5**

## Extraction plan
1. Move zero-dependency primitives into `packages/ui/`:
   - `packages/ui/primitives/`: `state`, `Overlay`, `BottomSheet`, `Drawer`, `ConfirmSheet`, `Button`, `Input`, `Switch`, `SegmentedControl`, `Badge`, `Avatar`, `ListRow`, `PageHeader`, `EmptyState`, `ErrorState`, `Skeleton`, `Toast`, `PullToRefresh`, `icons`, `theme`, `number-format`, `AppearanceControl`.
   - `packages/ui/data-table/`: `DataTableState` + `DataTable` (parameterizing `rowStatusPriority` and removing duplicate internal `OfflineBanner`), `DateRangePicker` (parameterizing timezone).
   - `packages/ui/net/`: `createApiClient(cfg)` (CSRF, offline guard hook, `ApiError`, conflict dialog, configurable timezone/currency formatters).
   - `packages/ui/routing/`: `createHashRouter(routes, storage)` (moving `#dashboard` redirect and WhatsApp draft handoff to CRM).
   - `packages/ui/i18n/`: `createI18n(dictionaries)` supporting per-app dictionary composition (`coreDict + crmDict`) instead of a single 179 KB global `ar_dict.js` + DOM-mutating observer.
2. Consolidate the 3 toast systems, 4 modal/drawer stacks, 4 icon maps, and 5 RTL helpers onto the single `packages/ui/` implementations.
3. Proposed public interface:
   ```js
   export function createApiClient(cfg: {
     baseUrl?: string;
     locale?: string;
     timeZone?: string;
     currency?: string;
     isOffline?: () => boolean;
     onNetworkError?: () => void;
     onStep?: (req: RequestInfo) => string[];
   }): ApiClient;

   export function createI18n(cfg: {
     defaultLang?: "ar" | "en";
     dictionaries: Record<string, Record<string, string>>;
   }): I18nInstance;
   ```
4. **Extension points**: Brand theme CSS variables + configurable wordmark (`createLogo({ product: "CRM" | "POS" | "Teacher" })`), composable i18n bundles, pluggable `ApiClient` interceptors.

## Risks & blockers
- **3 overlapping full-body `MutationObserver`s**: `i18n.js` (`characterData` + `attributes` + `childList`), `ui.js` (monkey-patching `<select>` prototypes), and `app.js` (image blur-reveal) all observe `document.body` simultaneously, plus `ar_dict.js` (178.9 KB) eagerly runs up to 243 regexes per non-exact string in Arabic mode.
- **Direct `api()` / `fetch()` bypasses**: `media.js` calls `fetch()` directly; 10+ screens call `api()` instead of `dataLayer`, bypassing offline detection (`markOffline()`).
- **Duplicate `OfflineBanner` mounting**: Mounted in `app.js`, `DataTable.js`, and `ChatView.js` simultaneously (renders 2 banners at once offline).
- **Inconsistent locale digits & hard-coded brand PII**: Mix of `ar-EG-u-nu-latn` vs `ar-EG`; personal support phone/email hardcoded in `app.js:221,353,1083-1084`.

## Effort
**M** — Primitives (`packages/ui/primitives/`, `theme`, `number-format`) are **S** and can be lifted immediately; consolidating `api.js`, `ui.js`, `DataTable`, and splitting `i18n`/`ar_dict` is **M**.
