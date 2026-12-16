# CoreBrain Activity Indicator (`core/corebrain/`)

## Purpose
Zero-dependency, reusable SVG geometric brain activity indicator that visualizes live background operations, network connection states, and multi-region cognitive pulses across the web app. *(Discovered during audit; already placed under `core/corebrain/`.)*

## Where it lives
- `core/corebrain/corebrain.js` (529 lines — `mount`, `unmount`, `run`, `track`, `pulse`, `setConnection`, `getConnection`, `bindNetworkEvents`, `reset`, `_debugState`)
- `core/corebrain/corebrain.css` (273 lines — animations, theme tokens, reduced-motion support)
- Served by Flask at `/core/corebrain/<path:filename>` (`app/__init__.py:91-94`), precached in `app/static/sw.js`
- Callers: `app/static/js/app.js`, `app/static/js/api.js` (`classifyApiSteps`), `app/static/js/dataLayer.js`, `app/static/js/corechat.js`, `app/static/js/components/Input.js`
- Tests: `tests/ui/test_corebrain.mjs` (6 headless Node tests, 199 lines)

## How it works
- Defines 6 anatomical SVG regions (`frontal`, `parietal`, `occipital`, `temporal`, `cerebellum`, `stem`) linked by 9 synaptic bridges.
- `mount(hostElement)` attaches a singleton SVG instance; `run(regions, fn)` / `track(regions)` reference-count concurrent operations with a 250ms flicker guard; `pulse(region)` triggers transient typing/interaction feedback.
- `setConnection(state)` / `bindNetworkEvents()` reflect online/offline/error states; attaches API to `window.CoreBrain` as well as ES/global access.

## External dependencies
- **Zero third-party libraries**, zero build tools, zero backend APIs, zero env vars/secrets.

## Data & DB
- None.

## Coupling
- **Imports from app**: **None** — completely self-contained.
- **App imports from it**: `app.js`, `api.js`, `dataLayer.js`, `corechat.js`, `Input.js` call `globalThis.CoreBrain` optionally (graceful no-op if unmounted).
- **Hard-coded values**: 6 region IDs, 250ms flicker guard, `navigator.onLine` checks inside `bindNetworkEvents()` (L486, L497 — slightly conflicts with `dataLayer.js`'s network-probe-only offline policy).
- **Global state**: Module-level singleton (`mountHost`, `svgNode`, `activeOps`, `activePulses`, `connectionState`) and `window.CoreBrain`.

## Configuration today
- **CSS variables**: Inherits app theme tokens cleanly; respects `prefers-reduced-motion`.
- **Hard-coded**: Flicker guard duration, region names, singleton mount (only one active instance per page).

## Extraction rating (1-5 each, with a one-line justification)
- **Separability: 5/5** — Already lives in `core/corebrain/` with zero imports from `app/` or external libraries.
- **Editability: 5/5** — Small, clean vanilla JS/CSS module with zero side effects outside its mounted host.
- **Configurability: 4/5** — Theme-token driven and respects reduced motion; parameterizing flicker threshold, instance scoping (non-singleton), and custom network state source would make it 5/5.
- **Test coverage / verifiability: 5/5** — Dedicated `tests/ui/test_corebrain.mjs` verifies single mount, all 6 regions, flicker guard, concurrent ref-counting, pulses, error recovery, and CSS invariants (static audit did not run Node tests).
- **Overall Core-readiness: 4.75/5**

## Extraction plan
1. Move `core/corebrain/` directly into `packages/ui/corebrain/` as a standalone ES module + CSS asset (publishing both ESM export and optional UMD/window shim).
2. Allow instantiable `createCoreBrain(opts)` alongside the default singleton, and make `bindNetworkEvents()` accept an external connection-state stream (e.g., from `dataLayer`) rather than reading `navigator.onLine` directly.
3. Proposed public interface:
   ```js
   export function createCoreBrain(options?: {
     flickerGuardMs?: number;
     subscribeConnection?: (cb: (state: "online" | "offline" | "error") => void) => () => void;
   }): {
     mount(host: HTMLElement): void;
     unmount(): void;
     run<T>(regions: string[], task: () => Promise<T>): Promise<T>;
     track(regions: string[]): () => void;
     pulse(region: string, durationMs?: number): void;
     setConnection(state: "online" | "offline" | "error"): void;
   };
   ```
4. **Extension points**: Custom connection source, CSS theme custom properties, custom region-to-API step mappers per app.

## Risks & blockers
- **Minor `navigator.onLine` discrepancy**: `bindNetworkEvents()` checks `navigator.onLine` (L486, L497), which can momentarily disagree with `dataLayer.js`'s real-request offline detector.
- **Singleton assumption**: Only one mounted brain per document; fine for header indicators, easily generalized if needed.

## Effort
**S** — Zero dependencies; ready to move into `packages/ui/` immediately.
