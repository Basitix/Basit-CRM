# CoreVia Technologies — Core Brand, Design System, UI Elements & CoreBrain Reference

> **Scope:** Complete technical documentation of CoreCRM / CoreVia Technologies' **CORE typography**, **CORE non-theme colors**, **non-theme structural tokens**, **main core UI elements**, and **complete CoreBrain documentation, source code, tests, and integration wiring**.
>
> **Excluded by request:** Dark and light theme surface/neutral palettes (`--bg-app`, `--side`, `--card`, `--bg-raised`, neutral `--text-*`, `--border*`, `--shadow-*`, `--scrim`).

---

## Table of Contents

1. [CORE Typography](#1-core-typography)
2. [CORE Colors (Non-Theme)](#2-core-colors-non-theme)
3. [CORE Non-Theme Structural Tokens](#3-core-non-theme-structural-tokens)
4. [Main Core UI Elements](#4-main-core-ui-elements)
5. [CoreBrain — Complete Documentation](#5-corebrain--complete-documentation)
6. [CoreBrain — Complete Source Code & Test Suite](#6-corebrain--complete-source-code--test-suite)
7. [CoreBrain — Server, PWA, Layout & Runtime Integration](#7-corebrain--server-pwa-layout--runtime-integration)
8. [Observed Code vs. `Project.md` Drift Note](#8-observed-code-vs-projectmd-drift-note)

---

## 1. CORE Typography

### 1.1 Webfont Loading (`app/templates/index.html:16`)

CoreCRM loads three font families from Google Fonts with weights `400`, `500`, and `600`:

```html
<link href="https://fonts.googleapis.com/css2?family=Geist+Mono:wght@400;500;600&family=Geist:wght@400;500;600&family=IBM+Plex+Sans+Arabic:wght@400;500;600&display=swap" rel="stylesheet" crossorigin>
```

### 1.2 CSS Typography Tokens (`app/static/css/app.css:319-323`)

| Token | Definition |
|---|---|
| `--font-sans` | `"Geist", "Geist Sans", "IBM Plex Sans Arabic", -apple-system, BlinkMacSystemFont, "Segoe UI", system-ui, sans-serif` |
| `--font` | `var(--font-sans)` |
| `--font-arabic` | `"IBM Plex Sans Arabic", "Geist", "Geist Sans", "Segoe UI", Tahoma, system-ui, sans-serif` |
| `--font-mono` | `"Geist Mono", ui-monospace, "Cascadia Mono", "SF Mono", Menlo, Consolas, monospace` |
| `--mono` | `var(--font-mono)` |

### 1.3 Typography Rules & Automated Guardrails

- **Maximum weight `600`:** Heavy weight `700` is prohibited and guarded by automated layout tests (`tests/test_ui_workspace_layout.py:238-239`).
- **No forced uppercase:** `text-transform: uppercase` is banned and guarded by automated layout tests (`tests/test_ui_workspace_layout.py:238-239`).
- **Disallowed legacy fonts:** `Inter` in `app/templates/index.html` and `JetBrains Mono` in `app/static/css/app.css` / `app/static/css/media.css` are checked against by `tests/test_ui_workspace_layout.py:214-215`.
- **RTL & Arabic script support:** `app/static/manifest.webmanifest` declares `"lang": "ar"` and `"dir": "rtl"`; Arabic runs switch seamlessly via `--font-arabic` (`IBM Plex Sans Arabic`) alongside `--font-sans` (`Geist`).
- **Mobile input zoom prevention (`app/static/css/mobile.css`):** Mobile form inputs enforce `font-size: 16px !important` to prevent viewport auto-zoom on focus.
- **Monospace font (`app/static/css/app.css`, `app/static/css/media.css`):** `Geist Mono` is bound via `--font-mono` / `--mono` and `.mm-fmt-mono` (`app/static/css/media.css`).

### 1.4 Sub-App Typography Note (`whatsapp_gateway/frontend/src/index.css:9,12`)

The separate WhatsApp Gateway React/Vite frontend (`whatsapp_gateway/frontend/src/index.css`) uses `"Inter"` with OpenType stylistic alternates:

```css
font-feature-settings: "cv02", "cv03", "cv04", "cv11";
```

---

## 2. CORE Colors *(Non-Theme)*

*(Dark/light background, surface, border, shadow, and neutral gray text palettes are intentionally omitted.)*

### 2.1 CoreVia Indigo Brand Ramp

| Role | Token / Reference | Hex / Value | Notes |
|---|---|---|---|
| Primary Brand Indigo | `--accent` (`app.css`) | `#4328EB` | RGB triplet: `67, 40, 235` |
| Brand Hover Indigo | `--accent-hover` (`app.css:379`) | `#6342F5` | `#3a20d8` in Gateway frontend |
| Accent Ink (On Accent) | `--accent-on` (`app.css`) | `#FFFFFF` | Foreground on `#4328EB` fills |
| Accent Text (Dark Mode) | `--accent-text` (`app.css`) | `#8B75FF` | Legible purple/indigo text on dark backgrounds |
| Accent Text (Light Mode) | `--accent-text` (`app.css`) | `#4328EB` | Accessible indigo text on light backgrounds |
| Accent Link (Dark Mode) | `--accent-link` (`app.css`) | `#A392FF` | Hyperlinks on dark backgrounds |
| Accent Link (Light Mode) | `--accent-link` (`app.css`) | `#4328EB` | Hyperlinks on light backgrounds |
| Brand SVG Primary Accent | `.brand-svg-accent` (`app.css:627`, `logo.js:3-7`) | `#4C38E2` | CoreVia geometric logo mark accent |
| Brand SVG Ink (Light / Default) | `.brand-svg-ink` (`app.css:628`, `logo.js`) | `#0F1834` | Deep navy-black wordmark / mark ink |
| Brand SVG Ink (Dark Mode) | `.brand-svg-ink` (`app.css:629`) | `#F7F8F8` | Near-white inverted wordmark / mark ink |

### 2.2 CoreBrain Identity & Neural State Palette (`core/corebrain/corebrain.css`)

CoreBrain enforces a strict visual rule: **strictly monochrome idle**, lighting up in **vivid orange** when working, soft orange when done, semantic red on errors, amber on reconnecting, and muted red on offline.

| State / Element | Token | Default / Light Value | Dark Mode Value (`:root[data-theme="dark"]`) |
|---|---|---|---|
| Idle stroke | `--cb-stroke` | `#8a93a3` | `#565f70` |
| Idle synaptic bridge | `--cb-bridge` | `#b8c0ce` | `#383e4d` |
| Idle neural node | `--cb-node` | `#6d7687` | `#6f788c` |
| Idle node ring | `--cb-node-ring` | `transparent` | `transparent` |
| Hover stroke | `--cb-hover-stroke` | `#2c323f` | `#b9c1d0` |
| Hover node | `--cb-hover-node` | `#111318` | `#eceef2` |
| Hover facet fill | `--cb-hover-facet` | `rgba(17, 19, 24, 0.05)` | `rgba(236, 238, 242, 0.06)` |
| Active primary | `--cb-active-primary` | `#ff7a18` | `#ff7a18` |
| Active hub highlight | `--cb-active-highlight` | `#ffb347` | `#ffb347` |
| Active facet fill | `--cb-active-facet` | `rgba(255, 122, 24, 0.22)` | `rgba(255, 122, 24, 0.22)` |
| Active typing pulse facet | `.is-pulse .cb-facet` | `rgba(255, 122, 24, 0.16)` | `rgba(255, 122, 24, 0.16)` |
| Active glow | `--cb-active-glow` | `rgba(255, 122, 24, 0.5)` | `rgba(255, 122, 24, 0.62)` |
| Done primary | `--cb-done-primary` | `#ff9d42` | `#ff9d42` |
| Done facet fill | `--cb-done-facet` | `rgba(255, 157, 66, 0.22)` | `rgba(255, 157, 66, 0.22)` |
| Done glow | `--cb-done-glow` | `rgba(255, 157, 66, 0.42)` | `rgba(255, 157, 66, 0.52)` |
| Error primary | `--cb-err-primary` | `#ef4444` | `#ef4444` |
| Error hub highlight | `--cb-err-highlight` | `#fca5a5` | `#f87171` |
| Error facet fill | `--cb-err-facet` | `rgba(239, 68, 68, 0.22)` | `rgba(239, 68, 68, 0.22)` |
| Error glow | `--cb-err-glow` | `rgba(239, 68, 68, 0.52)` | `rgba(239, 68, 68, 0.58)` |
| Reconnecting primary | `--cb-reconnect-primary` | `#f59e0b` | `#f59e0b` |
| Reconnecting highlight | `--cb-reconnect-highlight` | `#fcd34d` | `#fcd34d` |
| Reconnecting facet fill | `--cb-reconnect-facet` | `rgba(245, 158, 11, 0.22)` | `rgba(245, 158, 11, 0.22)` |
| Reconnecting glow | `--cb-reconnect-glow` | `rgba(245, 158, 11, 0.48)` | `rgba(245, 158, 11, 0.56)` |
| Offline stem primary | `--cb-offline-primary` | `#b94a4a` | `#c95656` |
| Offline stem facet fill | `--cb-offline-facet` | `rgba(185, 74, 74, 0.18)` | `rgba(185, 74, 74, 0.18)` |
| Offline stem glow | `--cb-offline-glow` | `rgba(185, 74, 74, 0.36)` | `rgba(201, 86, 86, 0.44)` |

### 2.3 Semantic & Operational Status Colors

| Semantic Role | Primary Token / Location | Observed Hex Values |
|---|---|---|
| Success / OK / Published | `--ok` (`app.css:69`) / Gateway `StatusBadge.tsx` | `#10B981` (dark/base), `#047857` (light text), `#059669` (published), `#3ECF8E` (Gateway Monitor) |
| Warning | `--warn` (`app.css`) | `#F59E0B`, `#D97706`, `#B45309`, `#FBBF24` |
| Danger / Error / Pinned | `--danger`, `--pin-color` (`app.css`) | `#EF4444`, `#DC2626`, `#B91C1C`, `#F87171` |
| Info / Link | `--info`, `--wa-link` (`app.css`, `brand.css`) | `#3B82F6`, `#60A5FA`, `#1D4ED8`, `--wa-link: #0284c7` |
| Unpublished / Draft | `app.css` status tokens | `#94A3B8` / `#CBD5E1` (dark), `#64748B` / `#334155` (light) |

### 2.4 Data Visualization, Chart & Inventory Colors

| Element | Token / Location | Observed Hex Value |
|---|---|---|
| Agent chart incoming messages | `--agent-chart-incoming` (`app.css`) | `#A855F7` (dark) / `#7C3AED` (light) |
| Agent chart replies | `--agent-chart-replies` (`app.css`) | `#10B981` (dark) / `#059669` (light) |
| Agent series / reply series | `--series-agent`, `--chart-reply` (`app.css`, `brand.css`) | `#4328EB` |
| AI series / reply peak | `--series-ai`, `--chart-reply-peak` (`app.css`, `brand.css`) | `#6342F5` |
| Template series | `--series-tpl` (`brand.css`) | `#8A8F98` |
| Default Inventory Color | `app/models.py:86` | `#2c5aa0` |

---

## 3. CORE Non-Theme Structural Tokens

| Category | Token / Specification | Source |
|---|---|---|
| Border radii | `6px`, `8px`, `12px` | `app/static/css/app.css:140-153` |
| Standard motion curve | `cubic-bezier(0.22, 1, 0.36, 1)` | `app/static/css/app.css:140-153`, `core/corebrain/corebrain.css:98,102` |
| Reduced motion hooks | `@media (prefers-reduced-motion: reduce)` and `:root[data-reduced-motion="true"]` | `core/corebrain/corebrain.css:249-273` |
| Icon geometry | `24x24` `viewBox`, outline style, `stroke="currentColor"`, `stroke-width="1.5"` | `app/static/js/components/icons.js` |

---

## 4. Main Core UI Elements

### 4.1 Brand Identity & Application Shell

- **SVG Logos (`app/static/js/components/logo.js`, `app/static/img/logo-mark.svg`, `app/static/img/logo-full.svg`):**
  - Exports `brandMarkSvg` and `brandFullSvg` using `.brand-svg-accent` (`#4C38E2`) and `.brand-svg-ink` (`#0F1834` light/default, `#F7F8F8` dark).
  - `formatBrandName` and `renderShell` render branding and shell layout in `app/static/js/app.js`.
- **Shell Structure (`app/static/js/app.js`, `app/static/css/app.css:653-717`):**
  - `renderShell()` builds `.side`, `.top`, and `.side .foot` containing `.side-account-row` -> `#corebrain-mount` alongside `.side-account-info` / `.side-account-text`.
- **Icons (`app/static/js/components/icons.js`):**
  - SVG icon registry using `24x24` geometry with `stroke="currentColor"` and `stroke-width="1.5"`.

### 4.2 CoreBrain (Neural Activity Indicator)

- Mounted strictly once inside `#corebrain-mount` inside `.side-account-row` (`.cb-mount`, `34px x 28px`, transparent background, `border: 0`, `box-shadow: none`).
- Tracks connection lifecycle, API calls, typing pulses, media loads, CoreChat pipelines, and Excel export tasks.
- Full specification, source code, tests, and integration details are in [Sections 5](#5-corebrain--complete-documentation)–[7](#7-corebrain--server-pwa-layout--runtime-integration).

### 4.3 CoreChat (`app/static/js/corechat.js`, `app/static/css/app.css:2063-2760`)

- Implemented by `CoreChatWidget` and mounted via `mountCoreChat` in `app/static/js/app.js`.
- Styled with `.corechat-*` rules and `initDockAvoidance`.
- Wired into CoreBrain:
  - Emits typing `CoreBrain.pulse("temporal")`.
  - Runs a 5-step `CoreBrain.run` pipeline (`app/static/js/corechat.js:855-869`).

### 4.4 Viewing Bubble (`app/static/js/viewings.js`, `app/static/css/app.css:4633-4744, 5375-5418`)

- Floating bubble element (`.viewing-bubble`) mounted via `mountViewingBubble` in `app/static/js/app.js`.

### 4.5 Notifications, Toasts & Offline Banner

- **Notification Stack & Bell (`app/static/js/app.js`, `app/static/css/app.css:940-960, 5540-5872`):**
  - Mounted via `mountNotifications`; styled via `.notif-*` and `.nt-stack` / `.nt-*`.
- **Toast (`app/static/js/components/Toast.js`, `app/static/css/app.css:922-930`):**
  - `#toast` status banner component.
- **Offline Banner (`app/static/js/components/OfflineBanner.js`):**
  - Offline connectivity banner component.

### 4.6 Shared Component Library (`app/static/js/components/`, `app/static/js/media.js` & Stylesheets)

Reusable UI modules under `app/static/js/components/` (32 files including barrel `index.js` and shared `state.js`) alongside `app/static/js/media.js`, `app.css`, `brand.css`, `media.css`, and `mobile.css`:

- **Data & Visualization:**
  - `DataTable.js`, `DataTableState.js`
  - `AgentTimelineChart.js` (`.ag-*` in `app.css:3885-4282`)
  - `DateRangePicker.js` (`.drp-*` in `app.css:4313-4530`)
- **Media & Messaging:**
  - `MediaUploadFlow.js`, `app/static/js/media.js` (`.mm-bubble`, `.mm-fmt-mono`, `.mm-meta`, `.mm-file-icon`, `.mm-viewer*` in `media.css`; `.mm-link-preview*` in `brand.css`)
  - `ClientList.js`, `ChatView.js`, `MessageBubble.js` (`.m-chat-view` in `mobile.css`)
- **Navigation, Overlays, Settings & Inputs:**
  - `Overlay.js`, `Drawer.js` (`.m-drawer` in `mobile.css`), `BottomSheet.js`, `ConfirmSheet.js`, `SettingsPage.js`
  - `Button.js` (`.btn`, `.m-btn`), `Input.js` (`createSearchInput` triggers `CoreBrain?.pulse("temporal")`), `SegmentedControl.js`, `Switch.js`, `AppearanceControl.js`
- **Display & Feedback:**
  - `Avatar.js`, `Badge.js` (`.badge`, `.m-unread-badge`, `.m-status-pill`), `ListRow.js`, `Skeleton.js`, `EmptyState.js`, `ErrorState.js`, `PullToRefresh.js`, `PageHeader.js` (`.m-page-header` in `mobile.css`)
- **Core Exports & Utilities:**
  - `index.js`, `state.js`, `icons.js`, `logo.js`, `Toast.js`, `OfflineBanner.js`
- **Brand & Inventory Utilities:**
  - `brand.css`: `.costbar`, `.s-*`, `.inv-grid`, `.inv-card`, `.inv-dot`, `.wa-inline-qr-*`.
  - `app/static/js/workspace.js:2205-2224`: `defaultInvColor`, `inkOn`, and `applyInventoryTints`.

---

## 5. CoreBrain — Complete Documentation

### 5.1 Design Philosophy & Invariants

CoreBrain (`core/corebrain/corebrain.js` + `core/corebrain/corebrain.css`) is a **zero-dependency ES module** serving as CoreVia/CoreCRM's geometric neural-node activity indicator.

Key architectural invariants:
1. **Strict Single-Mount Singleton:** `mount(hostEl)` always calls `unmount()` first so only one CoreBrain SVG exists in the DOM at any time.
2. **Transparent Container (Never a Card):** `.cb-mount` (`34px x 28px`) enforces `background: transparent`, `border: 0`, and `box-shadow: none`.
3. **Strict Monochrome Idle:** All 6 neural regions and 9 synaptic bridges remain muted gray until real activity, user input typing pulses, errors, or connectivity transitions occur.
4. **Crisp Vector Geometry at Any Scale:** `viewBox="0 0 240 200"` with `vector-effect: non-scaling-stroke` on every `.cb-edge`, `.cb-node`, `.cb-bridge-line`, and `.cb-bridge-pulse`.
5. **Concurrent Reference Counting:** Background jobs (e.g., `cerebellum`) and foreground requests (`frontal`/`parietal`/`temporal`) run simultaneously via an `activeOps` `Map` without cancelling each other.

### 5.2 Anatomical Regions (`REGIONS`)

| Region Key | Label | Cognitive Role (`role`) |
|---|---|---|
| `frontal` | `Frontal` | Planning, building & saving |
| `parietal` | `Parietal` | Filtering, sorting & organizing |
| `occipital` | `Occipital` | Visuals, media & rendering |
| `temporal` | `Temporal` | Listening, reading & database queries |
| `cerebellum` | `Cerebellum` | Background sync & bulk files |
| `stem` | `Brainstem` | Sign-in & connection status |

Each region renders faceted `<polygon class="cb-facet">` fills, primary & secondary `<line class="cb-edge">` edges (`.cb-edge-secondary` at `opacity: 0.42`), and `<circle class="cb-node">` nodes (`r: 3.4` for `.cb-node-hub`, `r: 2.1` for `.cb-node-sat` at `opacity: 0.65`).

### 5.3 Synaptic Bridges (`SIDE_BLUEPRINT.bridges`)

Nine structural `<path>` bridges link adjacent regions and animate directional synaptic sparks (`.cb-bridge.pulse-forward` / `.cb-bridge.pulse-reverse`, `520ms cubic-bezier(0.22, 1, 0.36, 1)`) during multi-step pipelines:

1. `frontal` `[146, 72]` <-> `parietal` `[142, 70]`
2. `frontal` `[150, 108]` <-> `temporal` `[146, 112]`
3. `parietal` `[82, 72]` <-> `occipital` `[78, 74]`
4. `parietal` `[112, 82]` <-> `temporal` `[114, 86]`
5. `temporal` `[76, 114]` <-> `occipital` `[72, 112]`
6. `occipital` `[58, 82]` <-> `cerebellum` `[66, 136]`
7. `temporal` `[98, 132]` <-> `cerebellum` `[90, 138]`
8. `temporal` `[112, 110]` <-> `stem` `[110, 138]`
9. `cerebellum` `[74, 156]` <-> `stem` `[96, 160]`

### 5.4 Timing, Flicker Guard, State Priority & Lifecycle

- **Flicker Guard & Minimum Show:**
  - Defaults in `run(stepsInput, task, opts)`: `delay = 250`, `minShow = 600`, `stepMs = 700`, `doneMs = 680`, `errorMs = 1100`.
  - Tasks resolving or aborting before `delay` (`250ms`) stay completely silent on success (`AbortError` cancels immediately with no error flash).
  - Non-abort errors flash the failing region with `.is-error` even if they fail faster than `delay`.
  - Once shown, the active state remains visible for at least `minShow` (`600ms`), transitions to `.is-done` (`680ms`) or `.is-error` (`1100ms`), and cleans up the op from `activeOps`.
- **Typing / Listening Pulse (`pulse`):**
  - Default `{ label = "Listening...", duration = 420 }`.
  - Applies `.is-pulse` (`cb-typing-pulse 420ms ease-out`) to the target region (unless it already holds `.is-active`), updating `aria-label` and host `title`.
- **Connection States (`connectionState` -> `stem`):**
  - `online` -> `"CoreBrain — Idle"`
  - `connecting` -> `.is-connecting` (`cb-stem-connect 1500ms ease-in-out infinite`) -> `"CoreBrain — Connecting"`
  - `reconnecting` -> `.is-reconnecting` (`cb-stem-reconnect 620ms ease-in-out infinite`) -> `"CoreBrain — Reconnecting"`
  - `offline` -> `.cb-svg.is-offline` dims non-active/non-error non-stem regions + `.cb-bridges-layer` to `opacity: 0.44` and lights `stem` with `.is-offline-stem` -> `"CoreBrain — Offline"`
- **Effective State Resolution (`computeEffectiveStates()`):**
  1. Connection state sets `effective.stem` (`connecting`, `reconnecting`, `offline`).
  2. Active pulses set `pulse` on any region without a higher state.
  3. Active operations merge with strict precedence: `error` > `active` > `done`.
- **Reduced Motion Compliance:**
  - Checked via `:root[data-reduced-motion="true"]` and `matchMedia("(prefers-reduced-motion: reduce)")`.
  - CSS disables region pulse/connect animations and suppresses synaptic bridge sparks (`opacity: 0 !important`), keeping static state colors legible.

### 5.5 Public API (`CoreBrain` & Named Exports)

Exported both as named exports and default/namespace object `CoreBrain` (also attached to `window.CoreBrain` in browser environments):

| Export | Signature | Behavior |
|---|---|---|
| `REGIONS` | Frozen Array | Metadata for the 6 regions (`key`, `label`, `role`). |
| `mount` | `mount(hostEl) -> SVGElement \| null` | Unmounts any previous host, applies `.cb-mount`, inserts SVG, syncs DOM. |
| `unmount` | `unmount() -> void` | Removes SVG element and clears `mountHost` / `svgNode`. |
| `run` | `run(stepsInput, task, opts?) -> Promise` | Wraps Promise/function task; `stepsInput` accepts `"frontal"`, `["temporal", "parietal"]`, or `[["temporal", "Reading"], ["frontal", "Saving"]]`. |
| `track` | `track(stepsInput, opts?) -> (outcome?: "done" \| "error") => void` | Returns a manual completion callback for non-Promise tasks (image loads, XHR uploads). |
| `pulse` | `pulse(regionKey, { label?, duration? }?) -> void` | Triggers a debounced gentle pulse (typically `"temporal"`). |
| `setConnection` | `setConnection("online" \| "connecting" \| "reconnecting" \| "offline") -> void` | Updates connection state and re-syncs DOM. |
| `getConnection` | `getConnection() -> string` | Returns current `connectionState`. |
| `bindNetworkEvents` | `bindNetworkEvents() -> void` | Attaches `window` `offline`/`online` listeners once (via `AbortController`) and checks initial `navigator.onLine`. |
| `reset` | `reset() -> void` | Clears all pulses and active ops, resets `connectionState` from `navigator.onLine`, syncs DOM. |
| `_debugState` | `_debugState() -> object` | Returns `{ mounted, activeOpCount, pulseCount, connectionState, effective }`. |

---

## 6. CoreBrain — Complete Source Code & Test Suite

### 6.1 `core/corebrain/corebrain.css` (lines 1–273)

```css
/* =========================================================================
   CoreBrain — Shared Core Identity Component (Zero-Dependency, Reusable)
   Strict monochrome idle + vivid orange active. Never in a card or colored box.
   ========================================================================= */

:root {
  --cb-stroke: #8a93a3;
  --cb-bridge: #b8c0ce;
  --cb-node: #6d7687;
  --cb-node-ring: transparent;
  --cb-hover-stroke: #2c323f;
  --cb-hover-node: #111318;
  --cb-hover-facet: rgba(17, 19, 24, 0.05);

  --cb-active-primary: #ff7a18;
  --cb-active-highlight: #ffb347;
  --cb-active-facet: rgba(255, 122, 24, 0.22);
  --cb-active-glow: rgba(255, 122, 24, 0.5);

  --cb-done-primary: #ff9d42;
  --cb-done-facet: rgba(255, 157, 66, 0.22);
  --cb-done-glow: rgba(255, 157, 66, 0.42);

  --cb-err-primary: #ef4444;
  --cb-err-highlight: #fca5a5;
  --cb-err-facet: rgba(239, 68, 68, 0.22);
  --cb-err-glow: rgba(239, 68, 68, 0.52);

  --cb-reconnect-primary: #f59e0b;
  --cb-reconnect-highlight: #fcd34d;
  --cb-reconnect-facet: rgba(245, 158, 11, 0.22);
  --cb-reconnect-glow: rgba(245, 158, 11, 0.48);

  --cb-offline-primary: #b94a4a;
  --cb-offline-facet: rgba(185, 74, 74, 0.18);
  --cb-offline-glow: rgba(185, 74, 74, 0.36);
}

:root[data-theme="dark"] {
  --cb-stroke: #565f70;
  --cb-bridge: #383e4d;
  --cb-node: #6f788c;
  --cb-node-ring: transparent;
  --cb-hover-stroke: #b9c1d0;
  --cb-hover-node: #eceef2;
  --cb-hover-facet: rgba(236, 238, 242, 0.06);

  --cb-active-glow: rgba(255, 122, 24, 0.62);
  --cb-done-glow: rgba(255, 157, 66, 0.52);
  --cb-err-highlight: #f87171;
  --cb-err-glow: rgba(239, 68, 68, 0.58);
  --cb-reconnect-glow: rgba(245, 158, 11, 0.56);
  --cb-offline-primary: #c95656;
  --cb-offline-glow: rgba(201, 86, 86, 0.44);
}

/* Transparent mount — never a card, never a colored container */
.cb-mount {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex: none;
  width: 34px;
  height: 28px;
  padding: 0;
  margin: 0;
  background: transparent;
  border: 0;
  box-shadow: none;
  user-select: none;
}

.cb-svg {
  width: 100%;
  height: 100%;
  display: block;
  overflow: visible;
  --cb-edge-w: 0.95px;
  --cb-bridge-w: 0.7px;
  --cb-pulse-w: 1.5px;
  --cb-glow-r: 3px;
}

.cb-svg .cb-edge-secondary {
  opacity: 0.42;
}

.cb-svg .cb-node-sat {
  opacity: 0.65;
}

.cb-svg .cb-bridge-line {
  stroke: var(--cb-bridge);
  stroke-width: var(--cb-bridge-w);
  stroke-linecap: round;
  vector-effect: non-scaling-stroke;
  transition: stroke 220ms ease;
}

.cb-svg .cb-bridge-pulse {
  fill: none;
  stroke: var(--cb-active-highlight);
  stroke-width: var(--cb-pulse-w);
  stroke-linecap: round;
  vector-effect: non-scaling-stroke;
  stroke-dasharray: 28 110;
  stroke-dashoffset: 28;
  opacity: 0;
  pointer-events: none;
  filter: drop-shadow(0 0 3px var(--cb-active-primary));
}

.cb-svg .cb-bridge.pulse-forward .cb-bridge-pulse {
  animation: cb-synaptic-forward 520ms cubic-bezier(0.22, 1, 0.36, 1) forwards;
}

.cb-svg .cb-bridge.pulse-reverse .cb-bridge-pulse {
  animation: cb-synaptic-reverse 520ms cubic-bezier(0.22, 1, 0.36, 1) forwards;
}

@keyframes cb-synaptic-forward {
  0%   { stroke-dashoffset: 28; opacity: 0; }
  18%  { opacity: 1; }
  82%  { opacity: 1; }
  100% { stroke-dashoffset: -102; opacity: 0; }
}

@keyframes cb-synaptic-reverse {
  0%   { stroke-dashoffset: -102; opacity: 0; }
  18%  { opacity: 1; }
  82%  { opacity: 1; }
  100% { stroke-dashoffset: 28; opacity: 0; }
}

.cb-svg .cb-region {
  transition: filter 220ms ease, opacity 220ms ease;
}

.cb-svg .cb-facet {
  fill: transparent;
  stroke: none;
  transition: fill 220ms ease;
}

.cb-svg .cb-edge {
  stroke: var(--cb-stroke);
  stroke-width: var(--cb-edge-w);
  stroke-linecap: round;
  stroke-linejoin: round;
  vector-effect: non-scaling-stroke;
  pointer-events: none;
  transition: stroke 220ms ease, opacity 220ms ease;
}

.cb-svg .cb-node {
  fill: var(--cb-node);
  stroke: var(--cb-node-ring);
  stroke-width: 0;
  vector-effect: non-scaling-stroke;
  pointer-events: none;
  transition: fill 220ms ease;
}

/* Live typing pulse */
.cb-svg .cb-region.is-pulse {
  filter: drop-shadow(0 0 calc(var(--cb-glow-r) * 0.75) var(--cb-active-glow));
  animation: cb-typing-pulse 420ms ease-out;
}
.cb-svg .cb-region.is-pulse .cb-facet { fill: rgba(255, 122, 24, 0.16); }
.cb-svg .cb-region.is-pulse .cb-edge { stroke: var(--cb-active-primary); }
.cb-svg .cb-region.is-pulse .cb-node { fill: var(--cb-active-primary); }
.cb-svg .cb-region.is-pulse .cb-node-hub { fill: var(--cb-active-highlight); }

/* Active working state */
.cb-svg .cb-region.is-active {
  filter: drop-shadow(0 0 var(--cb-glow-r) var(--cb-active-glow));
  animation: cb-node-pulse 1350ms ease-in-out infinite;
}
.cb-svg .cb-region.is-active .cb-facet { fill: var(--cb-active-facet); }
.cb-svg .cb-region.is-active .cb-edge { stroke: var(--cb-active-primary); }
.cb-svg .cb-region.is-active .cb-node { fill: var(--cb-active-primary); }
.cb-svg .cb-region.is-active .cb-node-hub { fill: var(--cb-active-highlight); }

/* Done completion flash */
.cb-svg .cb-region.is-done {
  filter: drop-shadow(0 0 calc(var(--cb-glow-r) * 0.75) var(--cb-done-glow));
}
.cb-svg .cb-region.is-done .cb-facet { fill: var(--cb-done-facet); }
.cb-svg .cb-region.is-done .cb-edge { stroke: var(--cb-done-primary); }
.cb-svg .cb-region.is-done .cb-node { fill: var(--cb-done-primary); }

/* Error state */
.cb-svg .cb-region.is-error {
  filter: drop-shadow(0 0 var(--cb-glow-r) var(--cb-err-glow));
}
.cb-svg .cb-region.is-error .cb-facet { fill: var(--cb-err-facet); }
.cb-svg .cb-region.is-error .cb-edge { stroke: var(--cb-err-primary); }
.cb-svg .cb-region.is-error .cb-node { fill: var(--cb-err-primary); }
.cb-svg .cb-region.is-error .cb-node-hub { fill: var(--cb-err-highlight); }

/* Connection states on brainstem */
.cb-svg .cb-region.is-connecting {
  filter: drop-shadow(0 0 var(--cb-glow-r) var(--cb-active-glow));
  animation: cb-stem-connect 1500ms ease-in-out infinite;
}
.cb-svg .cb-region.is-connecting .cb-facet { fill: var(--cb-active-facet); }
.cb-svg .cb-region.is-connecting .cb-edge { stroke: var(--cb-active-primary); }
.cb-svg .cb-region.is-connecting .cb-node { fill: var(--cb-active-primary); }
.cb-svg .cb-region.is-connecting .cb-node-hub { fill: var(--cb-active-highlight); }

.cb-svg .cb-region.is-reconnecting {
  filter: drop-shadow(0 0 var(--cb-glow-r) var(--cb-reconnect-glow));
  animation: cb-stem-reconnect 620ms ease-in-out infinite;
}
.cb-svg .cb-region.is-reconnecting .cb-facet { fill: var(--cb-reconnect-facet); }
.cb-svg .cb-region.is-reconnecting .cb-edge { stroke: var(--cb-reconnect-primary); }
.cb-svg .cb-region.is-reconnecting .cb-node { fill: var(--cb-reconnect-primary); }
.cb-svg .cb-region.is-reconnecting .cb-node-hub { fill: var(--cb-reconnect-highlight); }

.cb-svg.is-offline .cb-region:not([data-region="stem"]):not(.is-active):not(.is-error),
.cb-svg.is-offline .cb-bridges-layer {
  opacity: 0.44;
}
.cb-svg .cb-region.is-offline-stem {
  filter: drop-shadow(0 0 calc(var(--cb-glow-r) * 0.65) var(--cb-offline-glow));
}
.cb-svg .cb-region.is-offline-stem .cb-facet { fill: var(--cb-offline-facet); }
.cb-svg .cb-region.is-offline-stem .cb-edge { stroke: var(--cb-offline-primary); }
.cb-svg .cb-region.is-offline-stem .cb-node { fill: var(--cb-offline-primary); }

@keyframes cb-node-pulse {
  0%, 100% { opacity: 0.78; }
  50%      { opacity: 1; }
}
@keyframes cb-typing-pulse {
  0%   { opacity: 0.72; }
  35%  { opacity: 1; }
  100% { opacity: 0.86; }
}
@keyframes cb-stem-connect {
  0%, 100% { opacity: 0.58; }
  50%      { opacity: 1; }
}
@keyframes cb-stem-reconnect {
  0%, 100% { opacity: 0.45; }
  50%      { opacity: 1; }
}

@media (prefers-reduced-motion: reduce) {
  .cb-svg .cb-region.is-active,
  .cb-svg .cb-region.is-pulse,
  .cb-svg .cb-region.is-connecting,
  .cb-svg .cb-region.is-reconnecting {
    animation: none !important;
    opacity: 1;
  }
  .cb-svg .cb-bridge-pulse {
    animation: none !important;
    opacity: 0 !important;
  }
}

:root[data-reduced-motion="true"] .cb-svg .cb-region.is-active,
:root[data-reduced-motion="true"] .cb-svg .cb-region.is-pulse,
:root[data-reduced-motion="true"] .cb-svg .cb-region.is-connecting,
:root[data-reduced-motion="true"] .cb-svg .cb-region.is-reconnecting {
  animation: none !important;
  opacity: 1;
}
:root[data-reduced-motion="true"] .cb-svg .cb-bridge-pulse {
  animation: none !important;
  opacity: 0 !important;
}
```

### 6.2 `core/corebrain/corebrain.js` (lines 1–529)

```js
/**
 * CoreBrain — Reusable Geometric Neural-Node Activity Indicator (Zero Dependencies)
 * Shared Core product identity module.
 *
 * Regions:
 *   frontal    — planning, building filters, saving records
 *   parietal   — filtering, sorting, organizing lists
 *   occipital  — visuals, media, photos, rendering
 *   temporal   — live typing, reading/understanding queries, DB reads
 *   cerebellum — background sync, WhatsApp polling, import/export
 *   stem       — auth, session, connecting, reconnecting, offline
 */

const SVG_NS = "http://www.w3.org/2000/svg";

export const REGIONS = Object.freeze([
  { key: "frontal",    label: "Frontal",    role: "Planning, building & saving" },
  { key: "parietal",   label: "Parietal",   role: "Filtering, sorting & organizing" },
  { key: "occipital",  label: "Occipital",  role: "Visuals, media & rendering" },
  { key: "temporal",   label: "Temporal",   role: "Listening, reading & database queries" },
  { key: "cerebellum", label: "Cerebellum", role: "Background sync & bulk files" },
  { key: "stem",       label: "Brainstem",  role: "Sign-in & connection status" },
]);

const REGION_SET = new Set(REGIONS.map((r) => r.key));
const REGION_MAP = Object.fromEntries(REGIONS.map((r) => [r.key, r]));

const SIDE_BLUEPRINT = {
  regions: {
    frontal: {
      nodes: [
        [142, 30, false], [178, 38, false], [206, 64, false], [210, 96, false],
        [186, 118, false], [150, 108, false], [146, 72, false], [176, 76, true],
      ],
      facets: [[0, 1, 7], [1, 2, 7], [2, 3, 7], [3, 4, 7], [4, 5, 7], [5, 6, 7], [6, 0, 7]],
      edges: [
        [0, 1, false], [1, 2, false], [2, 3, false], [3, 4, false],
        [4, 5, false], [5, 6, false], [6, 0, false],
        [0, 7, true], [1, 7, false], [2, 7, true], [3, 7, false],
        [4, 7, true], [5, 7, false], [6, 7, true],
      ],
    },
    parietal: {
      nodes: [
        [84, 34, false], [114, 24, false], [140, 30, false], [142, 70, false],
        [112, 82, false], [82, 72, false], [112, 54, true],
      ],
      facets: [[0, 1, 6], [1, 2, 6], [2, 3, 6], [3, 4, 6], [4, 5, 6], [5, 0, 6]],
      edges: [
        [0, 1, false], [1, 2, false], [2, 3, false], [3, 4, false], [4, 5, false], [5, 0, false],
        [0, 6, true], [1, 6, false], [2, 6, true], [3, 6, false], [4, 6, true], [5, 6, false],
      ],
    },
    occipital: {
      nodes: [
        [52, 54, false], [80, 36, false], [78, 74, false], [72, 112, false],
        [40, 108, false], [32, 80, false], [58, 82, true],
      ],
      facets: [[0, 1, 6], [1, 2, 6], [2, 3, 6], [3, 4, 6], [4, 5, 6], [5, 0, 6]],
      edges: [
        [0, 1, false], [1, 2, false], [2, 3, false], [3, 4, false], [4, 5, false], [5, 0, false],
        [0, 6, true], [1, 6, false], [2, 6, true], [3, 6, false], [4, 6, true], [5, 6, false],
      ],
    },
    temporal: {
      nodes: [
        [82, 78, false], [114, 86, false], [146, 112, false], [136, 134, false],
        [98, 132, false], [76, 114, false], [112, 110, true],
      ],
      facets: [[0, 1, 6], [1, 2, 6], [2, 3, 6], [3, 4, 6], [4, 5, 6], [5, 0, 6]],
      edges: [
        [0, 1, false], [1, 2, false], [2, 3, false], [3, 4, false], [4, 5, false], [5, 0, false],
        [0, 6, true], [1, 6, false], [2, 6, true], [3, 6, false], [4, 6, true], [5, 6, false],
      ],
    },
    cerebellum: {
      nodes: [
        [46, 116, false], [76, 118, false], [90, 138, false],
        [74, 156, false], [46, 148, false], [66, 136, true],
      ],
      facets: [[0, 1, 5], [1, 2, 5], [2, 3, 5], [3, 4, 5], [4, 0, 5]],
      edges: [
        [0, 1, false], [1, 2, false], [2, 3, false], [3, 4, false], [4, 0, false],
        [0, 5, true], [1, 5, false], [2, 5, true], [3, 5, false], [4, 5, true],
      ],
    },
    stem: {
      nodes: [
        [98, 138, false], [122, 138, false], [116, 164, true],
        [108, 186, false], [92, 184, false], [96, 160, false],
      ],
      facets: [[0, 1, 2, 5], [5, 2, 3, 4]],
      edges: [
        [0, 1, false], [1, 2, false], [2, 3, false], [3, 4, false], [4, 5, false], [5, 0, false],
        [5, 2, false], [0, 2, true], [5, 3, true],
      ],
    },
  },
  bridges: [
    ["frontal",    [146, 72],  "parietal",   [142, 70]],
    ["frontal",    [150, 108], "temporal",   [146, 112]],
    ["parietal",   [82, 72],   "occipital",  [78, 74]],
    ["parietal",   [112, 82],  "temporal",   [114, 86]],
    ["temporal",   [76, 114],  "occipital",  [72, 112]],
    ["occipital",  [58, 82],   "cerebellum", [66, 136]],
    ["temporal",   [98, 132],  "cerebellum", [90, 138]],
    ["temporal",   [112, 110], "stem",       [110, 138]],
    ["cerebellum", [74, 156],  "stem",       [96, 160]],
  ],
};

function svgEl(tag, attrs = {}) {
  const node = document.createElementNS(SVG_NS, tag);
  for (const [k, v] of Object.entries(attrs)) {
    node.setAttribute(k, String(v));
  }
  return node;
}

function buildSVG() {
  const svg = svgEl("svg", {
    viewBox: "0 0 240 200",
    class: "cb-svg",
    role: "img",
    "aria-label": "CoreBrain",
  });

  const bridgesLayer = svgEl("g", { class: "cb-bridges-layer" });
  for (const [fromKey, p1, toKey, p2] of SIDE_BLUEPRINT.bridges) {
    const g = svgEl("g", {
      class: "cb-bridge",
      "data-bridge": `${fromKey}-${toKey}`,
    });
    const d = `M ${p1[0]} ${p1[1]} L ${p2[0]} ${p2[1]}`;
    g.appendChild(svgEl("path", { class: "cb-bridge-line", d }));
    g.appendChild(svgEl("path", { class: "cb-bridge-pulse", d }));
    bridgesLayer.appendChild(g);
  }
  svg.appendChild(bridgesLayer);

  for (const { key } of REGIONS) {
    const data = SIDE_BLUEPRINT.regions[key];
    if (!data) continue;
    const g = svgEl("g", { class: "cb-region", "data-region": key });

    for (const idxs of data.facets) {
      const pts = idxs.map((i) => `${data.nodes[i][0]},${data.nodes[i][1]}`).join(" ");
      g.appendChild(svgEl("polygon", { class: "cb-facet", points: pts }));
    }
    for (const [i, j, isSecondary] of data.edges) {
      const a = data.nodes[i];
      const b = data.nodes[j];
      g.appendChild(svgEl("line", {
        class: isSecondary ? "cb-edge cb-edge-secondary" : "cb-edge",
        x1: a[0], y1: a[1], x2: b[0], y2: b[1],
      }));
    }
    for (const [x, y, isHub] of data.nodes) {
      g.appendChild(svgEl("circle", {
        class: isHub ? "cb-node cb-node-hub" : "cb-node cb-node-sat",
        cx: x, cy: y, r: isHub ? 3.4 : 2.1,
      }));
    }
    svg.appendChild(g);
  }

  return svg;
}

const CONNECTION_LABELS = {
  online: "CoreBrain — Idle",
  connecting: "CoreBrain — Connecting",
  reconnecting: "CoreBrain — Reconnecting",
  offline: "CoreBrain — Offline",
};

// Singleton state (strict single mount, concurrent reference-counted ops)
let mountHost = null;
let svgNode = null;
let nextOpId = 1;
const activeOps = new Map();    // opId -> { regions: Map<region, mode>, label, mode }
const activePulses = new Map(); // region -> { timer, label }
let connectionState = "online"; // 'online' | 'connecting' | 'reconnecting' | 'offline'
let networkBound = false;
let networkAbort = null;

function nowPerf() {
  return typeof performance !== "undefined" && typeof performance.now === "function"
    ? performance.now()
    : Date.now();
}

function isReducedMotion() {
  if (typeof document !== "undefined" && document.documentElement?.getAttribute("data-reduced-motion") === "true") {
    return true;
  }
  try {
    return Boolean(globalThis.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches);
  } catch {
    return false;
  }
}

function fireSynapticPulse(fromRegion, toRegion) {
  if (!svgNode || !fromRegion || !toRegion || fromRegion === toRegion || isReducedMotion()) return;
  const forwardKey = `${fromRegion}-${toRegion}`;
  const reverseKey = `${toRegion}-${fromRegion}`;
  const forwardEl = svgNode.querySelector(`.cb-bridge[data-bridge="${forwardKey}"]`);
  const reverseEl = svgNode.querySelector(`.cb-bridge[data-bridge="${reverseKey}"]`);
  const target = forwardEl || reverseEl;
  if (!target) return;

  const cls = forwardEl ? "pulse-forward" : "pulse-reverse";
  target.classList.remove("pulse-forward", "pulse-reverse");
  try { target.getBoundingClientRect?.(); } catch { /* headless */ }
  target.classList.add(cls);
  const t = setTimeout(() => target.classList.remove(cls), 560);
  t?.unref?.();
}

function computeEffectiveStates() {
  const effective = {};

  if (connectionState === "connecting") effective.stem = "connecting";
  else if (connectionState === "reconnecting") effective.stem = "reconnecting";
  else if (connectionState === "offline") effective.stem = "offline";

  for (const regionKey of activePulses.keys()) {
    if (!effective[regionKey]) effective[regionKey] = "pulse";
  }

  for (const op of activeOps.values()) {
    for (const [regionKey, mode] of op.regions.entries()) {
      const prev = effective[regionKey];
      if (mode === "error" || prev === "error") {
        effective[regionKey] = "error";
      } else if (mode === "active" || prev === "active") {
        effective[regionKey] = "active";
      } else if (mode === "done" && prev !== "active" && prev !== "error") {
        effective[regionKey] = "done";
      }
    }
  }
  return effective;
}

function currentTooltipLabel() {
  if (activeOps.size > 0) {
    const ops = Array.from(activeOps.values());
    return ops[ops.length - 1].label || "CoreBrain — Working";
  }
  if (activePulses.size > 0) {
    const pulses = Array.from(activePulses.values());
    return pulses[pulses.length - 1].label || "CoreBrain — Listening";
  }
  return CONNECTION_LABELS[connectionState] || "CoreBrain";
}

function syncDOM() {
  if (!svgNode) return;
  const effective = computeEffectiveStates();
  const isOffline = connectionState === "offline";
  svgNode.classList.toggle("is-offline", isOffline);

  const label = currentTooltipLabel();
  svgNode.setAttribute("aria-label", label);
  if (mountHost) mountHost.title = label;

  svgNode.querySelectorAll(".cb-region").forEach((g) => {
    const key = g.dataset.region;
    const st = effective[key];
    g.classList.toggle("is-active",       st === "active");
    g.classList.toggle("is-done",         st === "done");
    g.classList.toggle("is-error",        st === "error");
    g.classList.toggle("is-pulse",        st === "pulse");
    g.classList.toggle("is-connecting",   st === "connecting");
    g.classList.toggle("is-reconnecting", st === "reconnecting");
    g.classList.toggle("is-offline-stem", st === "offline");
  });
}

function normalizeSteps(steps) {
  if (typeof steps === "string") {
    return REGION_SET.has(steps) ? [[steps, REGION_MAP[steps].role]] : [];
  }
  if (!Array.isArray(steps)) return [];
  return steps
    .map((item) => {
      if (typeof item === "string") return REGION_SET.has(item) ? [item, REGION_MAP[item].role] : null;
      if (Array.isArray(item) && REGION_SET.has(item[0])) return [item[0], item[1] || REGION_MAP[item[0]].role];
      return null;
    })
    .filter(Boolean);
}

/**
 * Mount CoreBrain in EXACTLY ONE place. Any previous mount is cleanly cleared.
 */
export function mount(hostEl) {
  unmount();
  if (!hostEl || typeof document === "undefined") return null;
  mountHost = hostEl;
  mountHost.classList.add("cb-mount");
  mountHost.replaceChildren();
  svgNode = buildSVG();
  mountHost.appendChild(svgNode);
  syncDOM();
  return svgNode;
}

export function unmount() {
  if (svgNode) svgNode.remove();
  svgNode = null;
  mountHost = null;
}

/**
 * Track a Promise with flicker guard (>=250ms), min show (>=600ms),
 * sequential multi-step sparks, concurrent reference counting, and done/error flashes.
 */
export function run(stepsInput, task, { delay = 250, minShow = 600, stepMs = 700, doneMs = 680, errorMs = 1100 } = {}) {
  const steps = normalizeSteps(stepsInput);
  const promise = typeof task === "function" ? Promise.resolve().then(task) : Promise.resolve(task);
  if (!steps.length) return promise;

  const opId = nextOpId++;
  let shown = false;
  let finished = false;
  let startedAt = 0;
  let stepIdx = 0;
  let stepTimer = null;
  let currentRegion = steps[0][0];

  const record = {
    regions: new Map(),
    label: steps[0][1] || "Working...",
    mode: "active",
  };

  const advance = () => {
    if (finished) return;
    const prevRegion = stepIdx > 0 ? currentRegion : null;
    const [regionKey, text] = steps[stepIdx % steps.length];
    currentRegion = regionKey;
    record.regions.clear();
    record.regions.set(regionKey, "active");
    record.label = text || REGION_MAP[regionKey]?.role || "Working...";
    record.mode = "active";
    activeOps.set(opId, record);

    if (prevRegion && prevRegion !== regionKey) {
      fireSynapticPulse(prevRegion, regionKey);
    }
    syncDOM();

    stepIdx += 1;
    if (steps.length > 1) {
      stepTimer = setTimeout(advance, stepMs);
      stepTimer?.unref?.();
    }
  };

  const delayTimer = setTimeout(() => {
    if (finished) return;
    shown = true;
    startedAt = nowPerf();
    advance();
  }, delay);
  delayTimer?.unref?.();

  const finish = async (outcome) => {
    finished = true;
    clearTimeout(delayTimer);
    clearTimeout(stepTimer);
    if (!shown) {
      // Even fast errors should flash the failing region briefly so users see failures
      if (outcome !== "error") return;
      shown = true;
      startedAt = nowPerf();
    } else {
      const elapsed = nowPerf() - startedAt;
      if (elapsed < minShow) {
        await new Promise((r) => {
          const t = setTimeout(r, minShow - elapsed);
          t?.unref?.();
        });
      }
    }

    record.regions.clear();
    if (outcome === "error") {
      record.regions.set(currentRegion, "error");
      record.label = "Error";
      record.mode = "error";
    } else {
      steps.forEach(([rk]) => record.regions.set(rk, "done"));
      record.label = "Done";
      record.mode = "done";
    }
    activeOps.set(opId, record);
    syncDOM();

    const clearTimer = setTimeout(() => {
      activeOps.delete(opId);
      syncDOM();
    }, outcome === "error" ? errorMs : doneMs);
    clearTimer?.unref?.();
  };

  return promise.then(
    (value) => { finish("done"); return value; },
    (err) => {
      if (err?.name === "AbortError") {
        finished = true;
        clearTimeout(delayTimer);
        clearTimeout(stepTimer);
        activeOps.delete(opId);
        syncDOM();
      } else {
        finish("error");
      }
      throw err;
    },
  );
}

/**
 * Manual start/stop tracker for non-Promise tasks (e.g., image loads, XHR uploads).
 */
export function track(stepsInput, opts = {}) {
  let resolveFn;
  let rejectFn;
  const p = new Promise((res, rej) => { resolveFn = res; rejectFn = rej; });
  run(stepsInput, p, opts).catch(() => {});
  let settled = false;
  return (outcome = "done") => {
    if (settled) return;
    settled = true;
    if (outcome === "error") rejectFn(new Error("CoreBrain tracked error"));
    else resolveFn();
  };
}

/**
 * Gentle typing / listening pulse on a region (typically 'temporal').
 */
export function pulse(regionKey, { label = "Listening...", duration = 420 } = {}) {
  if (!REGION_SET.has(regionKey)) return;
  const existing = activePulses.get(regionKey);
  if (existing) clearTimeout(existing.timer);

  const timer = setTimeout(() => {
    activePulses.delete(regionKey);
    syncDOM();
  }, duration);
  timer?.unref?.();

  activePulses.set(regionKey, { timer, label });
  syncDOM();

  if (svgNode && !isReducedMotion()) {
    const regionEl = svgNode.querySelector(`.cb-region[data-region="${regionKey}"]`);
    if (regionEl && !regionEl.classList.contains("is-active")) {
      regionEl.classList.remove("is-pulse");
      try { regionEl.getBoundingClientRect?.(); } catch { /* headless */ }
      regionEl.classList.add("is-pulse");
    }
  }
}

export function setConnection(nextState) {
  if (!CONNECTION_LABELS[nextState]) return;
  connectionState = nextState;
  syncDOM();
}

export function getConnection() {
  return connectionState;
}

export function bindNetworkEvents() {
  if (networkBound || typeof window === "undefined") return;
  networkBound = true;
  networkAbort = new AbortController();
  const { signal } = networkAbort;
  if (typeof navigator !== "undefined" && navigator.onLine === false) {
    setConnection("offline");
  }
  window.addEventListener("offline", () => setConnection("offline"), { signal });
  window.addEventListener("online", () => setConnection("reconnecting"), { signal });
}

export function reset() {
  for (const p of activePulses.values()) clearTimeout(p.timer);
  activePulses.clear();
  activeOps.clear();
  connectionState = (typeof navigator !== "undefined" && navigator.onLine === false) ? "offline" : "online";
  syncDOM();
}

export function _debugState() {
  return {
    mounted: Boolean(svgNode && mountHost),
    activeOpCount: activeOps.size,
    pulseCount: activePulses.size,
    connectionState,
    effective: computeEffectiveStates(),
  };
}

export const CoreBrain = {
  REGIONS,
  mount,
  unmount,
  run,
  track,
  pulse,
  setConnection,
  getConnection,
  bindNetworkEvents,
  reset,
  _debugState,
};

if (typeof window !== "undefined") {
  window.CoreBrain = CoreBrain;
}

export default CoreBrain;
```

### 6.3 `tests/ui/test_corebrain.mjs` (lines 1–199)

```js
/**
 * Headless Node unit tests for core/corebrain/corebrain.js
 * Verifies:
 *  - Single mount invariant (mounting a second time cleanly removes the first)
 *  - Exact 6 geometric regions & 9 synaptic bridges (vector-effect="non-scaling-stroke")
 *  - Monochrome idle state (no active/done/error/pulse classes)
 *  - Flicker guard (<250ms operations stay silent)
 *  - Concurrent reference counting (cerebellum + frontal/temporal run simultaneously)
 *  - Multi-step pipeline progression & done flash
 *  - Live typing pulse on temporal
 *  - Error state flash & clean recovery
 *  - Connection lifecycle (connecting, reconnecting, offline dim + muted red stem, online recovery)
 *  - Reduced-motion compliance
 */
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";

function makeNode(tag) {
  const attrs = new Map();
  const classes = new Set();
  const children = [];
  const node = {
    tagName: tag.toUpperCase(),
    dataset: {},
    title: "",
    parentNode: null,
    get children() { return children; },
    classList: {
      add: (...cs) => cs.forEach((c) => classes.add(c)),
      remove: (...cs) => cs.forEach((c) => classes.delete(c)),
      toggle: (c, f) => (f === undefined ? (classes.has(c) ? classes.delete(c) : classes.add(c)) : (f ? classes.add(c) : classes.delete(c))),
      contains: (c) => classes.has(c),
    },
    setAttribute(k, v) {
      attrs.set(k, String(v));
      if (k === "class") {
        classes.clear();
        String(v).split(/\s+/).filter(Boolean).forEach((c) => classes.add(c));
      }
      if (k.startsWith("data-")) {
        const key = k.slice(5).replace(/-([a-z])/g, (_, ch) => ch.toUpperCase());
        node.dataset[key] = String(v);
      }
    },
    getAttribute(k) { return attrs.get(k) ?? null; },
    appendChild(child) {
      child.parentNode = node;
      children.push(child);
      return child;
    },
    replaceChildren(...nodes) {
      children.forEach((c) => { c.parentNode = null; });
      children.length = 0;
      nodes.forEach((n) => n && node.appendChild(n));
    },
    remove() {
      if (!node.parentNode) return;
      const idx = node.parentNode.children.indexOf(node);
      if (idx >= 0) node.parentNode.children.splice(idx, 1);
      node.parentNode = null;
    },
    querySelectorAll(sel) {
      const out = [];
      const walk = (el) => {
        for (const c of el.children) {
          if (sel === ".cb-region" && c.classList.contains("cb-region")) out.push(c);
          walk(c);
        }
      };
      walk(node);
      return out;
    },
    querySelector(sel) {
      const m = sel.match(/^\.cb-region\[data-region="([^"]+)"\]$/);
      if (m) {
        return node.querySelectorAll(".cb-region").find((r) => r.dataset.region === m[1]) || null;
      }
      const b = sel.match(/^\.cb-bridge\[data-bridge="([^"]+)"\]$/);
      if (b) {
        let hit = null;
        const walk = (el) => {
          for (const c of el.children) {
            if (c.classList.contains("cb-bridge") && c.dataset.bridge === b[1]) hit = c;
            if (!hit) walk(c);
          }
        };
        walk(node);
        return hit;
      }
      return null;
    },
  };
  return node;
}

const fakeDocEl = makeNode("html");
globalThis.document = {
  documentElement: fakeDocEl,
  createElement: (t) => makeNode(t),
  createElementNS: (_ns, t) => makeNode(t),
};
globalThis.matchMedia = () => ({ matches: false });

const { CoreBrain } = await import("../../core/corebrain/corebrain.js");

const wait = (ms) => new Promise((r) => setTimeout(r, ms));

test("1. Single mount renders 6 geometric regions and replaces previous mount", () => {
  const host1 = makeNode("div");
  const host2 = makeNode("div");
  const svg1 = CoreBrain.mount(host1);
  assert.ok(svg1);
  assert.equal(host1.children.length, 1);
  assert.equal(svg1.querySelectorAll(".cb-region").length, 6);

  const svg2 = CoreBrain.mount(host2);
  assert.ok(svg2);
  assert.equal(host1.children.length, 0); // strictly single mount
  assert.equal(host2.children.length, 1);
  assert.equal(CoreBrain._debugState().mounted, true);
  CoreBrain.unmount();
});

test("2. Flicker guard keeps fast (<250ms) operations completely quiet", async () => {
  const host = makeNode("div");
  const svg = CoreBrain.mount(host);
  const res = await CoreBrain.run("frontal", wait(40).then(() => "ok"), { delay: 250, minShow: 600 });
  assert.equal(res, "ok");
  assert.equal(CoreBrain._debugState().activeOpCount, 0);
  const frontal = svg.querySelector('.cb-region[data-region="frontal"]');
  assert.equal(frontal.classList.contains("is-active"), false);
  assert.equal(frontal.classList.contains("is-done"), false);
  CoreBrain.unmount();
});

test("3. Concurrent operations (cerebellum + frontal) light up independently without cancelling each other", async () => {
  const host = makeNode("div");
  const svg = CoreBrain.mount(host);

  const p1 = CoreBrain.run("cerebellum", wait(220), { delay: 20, minShow: 100, doneMs: 60 });
  const p2 = CoreBrain.run("frontal", wait(260), { delay: 20, minShow: 100, doneMs: 60 });
  await wait(80);

  const st = CoreBrain._debugState();
  assert.equal(st.effective.cerebellum, "active");
  assert.equal(st.effective.frontal, "active");
  assert.equal(svg.querySelector('.cb-region[data-region="cerebellum"]').classList.contains("is-active"), true);
  assert.equal(svg.querySelector('.cb-region[data-region="frontal"]').classList.contains("is-active"), true);

  await Promise.all([p1, p2]);
  await wait(120);
  assert.equal(CoreBrain._debugState().activeOpCount, 0);
  CoreBrain.unmount();
});

test("4. Typing pulse activates temporal and fades back to idle", async () => {
  const host = makeNode("div");
  const svg = CoreBrain.mount(host);
  CoreBrain.pulse("temporal", { duration: 60 });
  assert.equal(svg.querySelector('.cb-region[data-region="temporal"]').classList.contains("is-pulse"), true);
  await wait(90);
  assert.equal(svg.querySelector('.cb-region[data-region="temporal"]').classList.contains("is-pulse"), false);
  CoreBrain.unmount();
});

test("5. Offline, reconnecting, connecting, and error states recover cleanly to monochrome idle", async () => {
  const host = makeNode("div");
  const svg = CoreBrain.mount(host);

  CoreBrain.setConnection("offline");
  assert.equal(svg.classList.contains("is-offline"), true);
  assert.equal(svg.querySelector('.cb-region[data-region="stem"]').classList.contains("is-offline-stem"), true);

  CoreBrain.setConnection("reconnecting");
  assert.equal(svg.classList.contains("is-offline"), false);
  assert.equal(svg.querySelector('.cb-region[data-region="stem"]').classList.contains("is-reconnecting"), true);

  CoreBrain.setConnection("online");
  assert.equal(svg.querySelector('.cb-region[data-region="stem"]').classList.contains("is-reconnecting"), false);

  await assert.rejects(
    CoreBrain.run("frontal", wait(40).then(() => { throw new Error("boom"); }), { delay: 10, minShow: 30, errorMs: 60 }),
    /boom/,
  );
  await wait(20);
  assert.equal(svg.querySelector('.cb-region[data-region="frontal"]').classList.contains("is-error"), true);
  await wait(90);
  assert.equal(svg.querySelector('.cb-region[data-region="frontal"]').classList.contains("is-error"), false);
  CoreBrain.unmount();
});

test("6. CSS invariants: transparent mount (never a card/colored box) & non-scaling-stroke", () => {
  const css = fs.readFileSync(new URL("../../core/corebrain/corebrain.css", import.meta.url), "utf8");
  assert.match(css, /\.cb-mount\s*\{[^}]*background:\s*transparent/s);
  assert.match(css, /\.cb-mount\s*\{[^}]*border:\s*0/s);
  assert.match(css, /vector-effect:\s*non-scaling-stroke/);
  assert.match(css, /prefers-reduced-motion:\s*reduce/);
});
```

---

## 7. CoreBrain — Server, PWA, Layout & Runtime Integration

| Layer | File & Reference | Integration Details |
|---|---|---|
| Flask Static Route & Cache Headers | `app/__init__.py:83-94` | `revalidate_static` sets `Cache-Control: no-cache` on paths starting with `/core/`. Route `@app.get("/core/corebrain/<path:filename>")` defines `corebrain_asset(filename)` serving from `Path(app.root_path).parent / "core" / "corebrain"`. |
| HTML Stylesheet Cascade | `app/templates/index.html:21` | Loads `<link rel="stylesheet" href="/core/corebrain/corebrain.css">`. |
| Service Worker Pre-Cache | `app/static/sw.js:2,15-16,99` | `CACHE_VERSION = "v55"`; `SHELL_ASSETS` includes `"/core/corebrain/corebrain.css"` and `"/core/corebrain/corebrain.js"`; `isAppShellRequest` matches URLs starting with `/static/` or `/core/`. |
| Sidebar Placement & Collapsed Rail | `app/static/css/app.css:688-700` | `.side .foot` hosts `.side-account-row`, grouping `.side-account-info`, `.side-account-text`, and `#corebrain-mount`. When the rail is collapsed, `.side-account-row` centers CoreBrain (`justify-content: center;`). |
| App Lifecycle & Visual Tracking | `app/static/js/app.js:8,111-116,140,210-211,278,641,862-898,914` | Imports `CoreBrain`, binds network listeners (`bindNetworkEvents`), updates connection states (`setConnection`, `unmount`, `reset`), mounts onto `#corebrain-mount` via `mount`, and triggers `track("occipital")` via image observer. |
| Automatic API Step Classification | `app/static/js/api.js:18-70,220-221,277-278` | `classifyApiSteps` integrates CoreBrain step tracking into `api()`, `upload()`, and `uploadWithProgress()`. |
| CoreChat Neural Pipeline | `app/static/js/corechat.js:265-272,855-869` | Fires typing `CoreBrain.pulse("temporal")` and executes a 5-step `CoreBrain.run` pipeline. |
| Search Input Pulse | `app/static/js/components/Input.js:96-105` | `createSearchInput` calls `CoreBrain?.pulse("temporal")` during live search input. |
| Bulk Export Tracking | `app/static/js/workspace.js:712-719` | Wraps Excel export workflow in `CoreBrain.run`. |

---

## 8. Observed Code vs. `Project.md` Drift Note

During the repository audit, minor documentation drift was observed between `Project.md` Section 9.4 (`lines 1763-1769`) and the live implementation files:

- **`--accent-hover`:** `Project.md` §9.4 lists `#351DC7` for light mode, whereas live `app/static/css/app.css:379` uses `#6342F5` (and Gateway frontend uses `#3a20d8`).
- **Success color token:** `Project.md` §9.4 lists `--success: #34D399`, whereas live `app/static/css/app.css:69` defines `--ok: #10B981` (with `#047857` / `#059669` light variants).
- **Service Worker version:** `Project.md` §9.4 mentions `sw.js v53`, whereas `app/static/sw.js:2` and `Project.md` §20 (`lines 2201-2202`) are on `v55`.
