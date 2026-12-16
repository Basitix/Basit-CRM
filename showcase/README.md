# بسيط CRM (Basit CRM) — Autonomous Product Showcase

A modular, data-driven **Remotion** production generating a cinematic, Apple-style **1920×1080 @ 60 FPS** product demonstration video for **بسيط CRM (Basit CRM)**.

All showcase assets, fonts, audio, and React components live cleanly inside `./showcase/` without altering a single file of the original CRM application.

---

## Directory Structure

```text
showcase/
├── remotion.config.ts           # Concurrency=2, H.264, yuv420p, JPEG frames
├── package.json                 # Remotion 4 + React 18 + TypeScript
├── public/
│   ├── fonts/                   # Self-hosted Readex Pro, Lexend, IBM Plex Mono (.woff2)
│   ├── img/                     # Official Basit CRM SVG lockups
│   └── audio/                   # Original synthesized UI SFX & ambient pad (.wav)
└── src/
    ├── index.ts                 # Remotion entry point (registerRoot)
    ├── Root.tsx                 # Composition registration & dynamic duration
    ├── compositions/
    │   └── BasitCRMShowcase.tsx # Data-driven TransitionSeries orchestrator
    ├── styles/
    │   ├── fonts.css            # Base reset & Arabic/RTL typographic defaults
    │   ├── loadFonts.ts         # Deterministic FontFace + delayRender preloader
    │   └── tokens.ts            # Exact Basit CRM Dark & Light CSS tokens
    ├── utils/
    │   ├── easing.ts            # Apple-style cubic-bezier(0.16,1,0.3,1) & (0.22,1,0.36,1)
    │   └── timeline.ts          # SCENE_MANIFEST & dynamic duration / SFX cue resolver
    ├── data/
    │   └── mockData.ts          # 100% synthetic Egyptian real-estate fixtures
    ├── camera/
    │   └── Stage25D.tsx         # 2.5D perspective camera, macro zoom & 4px blur isolation
    ├── interactions/
    │   ├── Cursor.tsx           # Vector macOS pointer with arc motion & click ripple
    │   └── SpotlightFrame.tsx   # Unblurred control spotlight with tactile scale(0.96) press
    ├── typography/
    │   ├── KineticHeadline.tsx  # Arabic-safe word-level kinetic headlines
    │   └── GlassCallout.tsx     # Dark glassmorphic business-value callout badges
    ├── components/
    │   ├── BrandLogo.tsx        # Exact بسيط CRM SVG lockup with stroke-draw support
    │   ├── CoreBrainSvg.tsx     # Monochrome/orange synaptic CoreBrain indicator
    │   ├── CrmShell.tsx         # Authentic RTL 244px/60px sidebar, 52px topbar & overlays
    │   ├── Icons.tsx            # Exact 24x24 stroke icons extracted from app/static/js/components/icons.js
    │   ├── SoundLayer.tsx       # Synchronized clicks, chimes, transition swells & ambient pad
    │   └── Toast.tsx            # Authentic Basit CRM bottom toast notification
    ├── scenes/
    │   ├── IntroScene.tsx       # Cinematic problem hook & بسيط CRM brand reveal
    │   └── OutroScene.tsx       # Operational value pillars & calm closing lockup
    └── pages/
        ├── HomePageScene.tsx        # #home — Quick Search (⌘K) & Notifications Waitlist Send
        ├── AgentsPageScene.tsx      # #agents → #agents/A002 — SLA Table & SVG Timeline Chart
        ├── WorkspacePageScene.tsx   # #workspace — Add with AI, Assign Batch, Forward & Excel
        ├── InventoriesPageScene.tsx # #inventories — Curated Collections & Add from HQ
        ├── WhatsAppPageScene.tsx    # #whatsapp & #whatsapp/ai — Approve AI, Waitlist & Mode
        ├── ClientsPageScene.tsx     # #clients → #clients/101 — Conflict Resolution & Feedback
        ├── AdminPageScene.tsx       # #accounts & #audit — 15 Permissions & Audit Trail
        └── SettingsCoreChatScene.tsx# #settings & CoreChat — Theme/Lines & Arabic AI Copilot
```

---

## 1. Install Dependencies

From the repository root:

```bash
cd showcase
npm install
npx remotion browser ensure
```

---

## 2. Launch Remotion Studio (Interactive Preview)

```bash
cd showcase
npm run studio
```

Open the printed URL (default `http://localhost:3000`) to scrub through any scene, inspect interactions frame-by-frame, and preview audio sync.

---

## 3. Render the Final 1080p 60FPS MP4

```bash
cd showcase
npm run render
```

This runs:

```bash
remotion render BasitCRMShowcase ../showcase-output/crm-product-showcase.mp4 \
  --codec=h264 --pixel-format=yuv420p --audio-codec=aac --concurrency=2
```

Output is written directly to `../showcase-output/crm-product-showcase.mp4`.

---

## 4. Adding or Modifying Page Sequences

The composition timeline is **100% data-driven** via `src/utils/timeline.ts`:

1. Create a new scene component in `src/pages/MyNewPageScene.tsx` using `<Stage25D>` and `<CrmShell activeRoute="...">`.
2. Add an entry to `SCENE_MANIFEST` in `src/utils/timeline.ts` with its `id`, `route`, `durationInFrames`, and `interactions` (click and confirm frame offsets).
3. Register the component in `SCENE_COMPONENTS` inside `src/compositions/BasitCRMShowcase.tsx`.
4. Total video duration, `<TransitionSeries>` sequencing, and synchronized sound cues (`click.wav`, `confirm.wav`, `whoosh.wav`) recalculate automatically.

---

## 5. Adding or Modifying Button Spotlights

Every button spotlight follows the 7-stage choreography:

1. **Camera Macro Zoom:** Add keyframes in `Stage25D`'s `keyframes` prop zooming `1.65x–1.95x` onto the target control's `(focusX, focusY)` inside the `1440×860` CRM window.
2. **Focus Isolation:** Drive `Stage25D`'s `isolate` prop with `envelope(frame, start, 20, end, 20)` to dim and apply `blur(4px)` to the surrounding UI.
3. **Unblurred Target:** Mount `<SpotlightButton frame={frame} clickFrame={...} x={...} y={...} width={...} height={...} opacity={iso}>` in `focusLayer` for crisp rendering + tactile `scale(0.96)` press.
4. **Cursor & Feedback:** Add matching waypoints to `<AnimatedCursor>` and register `clickFrame` / `confirmFrame` in `SCENE_MANIFEST` so audio clicks stay frame-locked.
5. **Client Callout:** Pair with `<GlassCallout>` positioned in an opposite corner so the demonstrated control and resulting modal/drawer remain unobstructed.
