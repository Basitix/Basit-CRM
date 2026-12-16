# Design System — بسيط CRM (Basit CRM)

> Extracted directly from `app/static/css/app.css`, `brand.css`, `fonts.css`, `core/corebrain/corebrain.css`, `app/static/js/components/logo.js`, and `app/static/js/components/icons.js`.

---

## 1. Visual Philosophy

**Quiet, hairline-separated surfaces across Dark & Light and RTL & LTR.**
- **Zero decorative bloat:** No heavy drop shadows on cards or buttons (`--shadow: none`), no neon glow halos (`--accent-glow: none`), no rainbow multi-accent clutter.
- **Single Brand Accent:** **Basitix Indigo** (`#7b7eff` on Dark / `#4B4EFC` on Light) reserved strictly for primary CTAs, active nav highlights, AI indicators, and key metrics.
- **Desaturated Semantic Statuses:** Subtle tinted pills with 1px translucent borders so statuses communicate clearly without shouting.
- **Single Motion Easing:** Restrained exponential ease-out with zero bounce (`cubic-bezier(0.22, 1, 0.36, 1)` in app; paired with `cubic-bezier(0.16, 1, 0.3, 1)` for showcase UI reveals).

---

## 2. Color Tokens

### Dark Theme (Primary Showcase Surface — `data-theme="dark"`)

| Token | Hex / Value | Usage |
|---|---|---|
| `--bg-app` | `#0a0a0a` | Primary application canvas & top bar |
| `--side` / `--card` / `--bg-surface` | `#141416` | Sidebar, cards, panels, inputs, incoming chat bubbles |
| `--bg-elevated` / `--bg-raised` / `--toast-bg` | `#1b1b1f` | Modals, drawers, popovers, dropdowns, toasts |
| `--bg-surface-hover` | `rgba(250, 250, 250, 0.04)` | Hover fill on rows, ghost buttons, cards |
| `--bg-selected` | `rgba(123, 126, 255, 0.08)` | Active nav item, selected table rows |
| `--border` / `--side-line` | `#26262a` | 1px hairlines on cards, sidebar, inputs, table dividers |
| `--border-strong` | `#35353b` | Focused/hovered hairlines, avatars, summary rows |
| `--text-primary` | `#fafafa` | Headings, active labels, primary cell values |
| `--text-secondary` | `#d4d4d8` | Body copy, secondary labels |
| `--text-tertiary` | `#9a9aa2` | Muted metadata, timestamps, icons, helper hints |
| `--text-disabled` | `#686870` | Disabled inputs, timeline dots |
| `--accent` / `--accent-solid` | `#7b7eff` | Primary CTA background, active indicators, AI borders |
| `--accent-hover` | `#8f92ff` | Primary CTA hover |
| `--accent-on` | `#0a0a0a` | Text/icon on solid dark-mode indigo button |
| `--accent-soft` | `rgba(123, 126, 255, 0.10)` | AI tags, soft callout fills |
| `--accent-line` | `rgba(123, 126, 255, 0.30)` | Accent pill border, sent chat bubble border |
| `--sent-bubble` | `rgba(123, 126, 255, 0.14)` | Outgoing WhatsApp bubble fill |

### Light Theme (`data-theme="light"` — demonstrated in Settings theme preview)

| Token | Hex / Value | Usage |
|---|---|---|
| `--bg-app` / `--bg-raised` | `#ffffff` | Main canvas, top bar, inputs, drawers |
| `--side` / `--card` / `--bg-surface` | `#f5f5f3` | Warm neutral sidebar, cards, incoming bubbles |
| `--border` | `#e7e7e4` | 1px light hairline dividers |
| `--border-strong` | `#d4d4cf` | Hovered borders & avatars |
| `--text-primary` | `#0a0a0a` | Primary ink |
| `--text-secondary` | `#383838` | Body ink |
| `--text-tertiary` | `#6b6b6b` | Muted metadata |
| `--accent` / `--accent-solid` | `#4B4EFC` | Basitix Indigo (Light) with `#ffffff` ink |

### Semantic Status & Data Visualization Tokens (Dark)

| Semantic Role | Fill (`-soft`) | Border (`-line`) | Text (`-text`) | Edge Strip |
|---|---|---|---|---|
| **Success / Published / Connected** | `rgba(76, 169, 134, 0.12)` | `rgba(76, 169, 134, 0.26)` | `#6ec2a1` | `#10B981` |
| **Warning / Draft / Pending Feedback** | `rgba(207, 154, 75, 0.12)` | `rgba(207, 154, 75, 0.26)` | `#dfb16b` | `#F59E0B` |
| **Danger / Conflict / Incomplete** | `rgba(212, 106, 106, 0.12)` | `rgba(212, 106, 106, 0.26)` | `#e38b8b` | `#EF4444` |
| **Info / Rent / Shared** | `rgba(108, 146, 201, 0.12)` | `rgba(108, 146, 201, 0.26)` | `#8fb0de` | `#94A3B8` |

**Chart Series (AgentTimelineChart & CoreBrain):**
- Incoming messages curve: `#A855F7`
- Agent replies curve: `#10B981`
- Assigned campaign overlay: `#F59E0B`
- Chart gridlines: `rgba(255, 255, 255, 0.08)`
- CoreBrain active synaptic pulse: `#ff7a18` / `#ffb347` (idle: monochrome `#565f70`)

---

## 3. Typography & Self-Hosted Font Assets

All fonts are bundled locally in `app/static/fonts/` and copied into `showcase/public/fonts/` so rendering is 100% offline and deterministic:

| Font Family | Weights | Role | Source Files |
|---|---|---|---|
| **Readex Pro** | 400, 500, 600 | Primary Arabic + bilingual UI font (`body.rtl`) | `readex-pro-arabic-{400,500,600}.woff2`, `readex-pro-latin-{400,500,600}.woff2` |
| **Lexend** | 400, 500, 600 | Primary Latin UI font (`dir="ltr"`) | `lexend-latin-{400,500,600}.woff2` |
| **IBM Plex Mono** | 400 | Property codes (`AAA-000001`), agent codes (`A001`), metrics, timestamps | `ibm-plex-mono-latin-400.woff2` |

### Type Scale & RTL Rules
- `h1` (top breadcrumb): `14px`, weight `600`; Page heading `h1`: `20px`, `line-height: 1.3`.
- `h2` (card/section title): `16px`, weight `600`, `line-height: 1.4`.
- `h3`: `14px`, weight `600`.
- Body (RTL): `14.5px`, `line-height: 1.6`, `letter-spacing: 0` (strictly zero tracking on Arabic!).
- Table cells (RTL): `td` `13.5px`, `th` / `.small` / labels `12.5px`.
- Numeric alignment: `font-variant-numeric: tabular-nums` globally.

---

## 4. Layout, Radii & Elevation

| Element | Dimension / Spec |
|---|---|
| **Sidebar (Expanded)** | `244px` width, `1px solid var(--side-line)` on inline-end |
| **Sidebar (Home Rail)** | `60px` width (expands on hover) |
| **Top Header Bar** | `52px` height, `24px` horizontal padding, `1px solid var(--border)` bottom |
| **Content Padding** | `24px` standard; `12px 24px` on wide WhatsApp split-pane |
| **WhatsApp Split Grid** | `minmax(260px, 340px) minmax(0, 1fr)` |
| **Inputs & Buttons** | `32px` min-height (`36px` `.lg`), `8px` radius (`--radius-sm`), `5px 12px` padding |
| **Badges & Chips** | `6px` radius (`--radius-xs`), `2px 8px` padding, `12px` weight `500` |
| **Cards & Panels** | `14px` radius (`--radius`), `16px` padding, `1px solid var(--border)`, `box-shadow: none` |
| **Drawers & Modals** | `20px` radius (`--radius-lg`), `var(--bg-raised)` (`#1b1b1f`), `0 8px 24px rgba(0,0,0,0.36)` |
| **Scrim Backdrop** | `rgba(0, 0, 0, 0.56)` |

---

## 5. Brand Assets & Iconography

- **Logo Lockup (`logo.js` / `logo-full.svg`):** Custom Arabic path (`بسيط`) stacked above geometric rounded-stroke `CRM`, rendered in `currentColor` (`#fafafa` on dark, `#0a0a0a` on light).
- **Icon System (`icons.js`):** Unified `24×24` outline SVG stroke icons (`stroke-width="1.5"` to `1.75`, `stroke-linecap="round"`, `stroke-linejoin="round"`), automatically flipping directional icons in RTL.

---

## 6. Motion Standards for Showcase Production

- **UI Reveals, Drawers, Callouts, Typography:** `Easing.bezier(0.16, 1, 0.3, 1)`
- **2.5D Camera Dolly, Macro Zoom (`1.6x–2.2x`), Perspective Tilt:** `Easing.bezier(0.22, 1, 0.36, 1)`
- **Button Press Tactile Compression:** `scale(0.96)` during simulated click hold (8 frames @ 60fps)
- **Focus Isolation Layer:** Non-focused UI dimmed (`rgba(5, 5, 8, 0.55)`) + `blur(4px)` while target interactive control + resulting UI stay razor-sharp above the scrim
- **Glassmorphic Callout Badges:** `rgba(20, 20, 24, 0.86)` with `backdrop-filter: blur(18px)`, `1px solid rgba(123, 126, 255, 0.35)`, subtle accent indicator dot, crisp Arabic `Readex Pro` headline + 1-line client benefit.
