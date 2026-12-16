# Discovery Report — بسيط CRM (Basit CRM)

> **Source of Truth** generated from autonomous static & architectural inspection of the live codebase (`/home/bigfish/Develpoment/Basit CRM/v1 (Copy 4)SearchEngine, Gemini`). No original application files were modified.

---

## 1. Application Overview & Identity

- **Product Name:** **بسيط CRM** (`Basit CRM`, internal codename `Basitix Real-Estate CRM`, v1.0.4)
- **Positioning (from `#about`):** *"Simple, fast business software built for local teams—no bloated menus, no learning curve."*
- **Target Client & Industry:** Local Real Estate Brokerages and Property Sales Teams (Egyptian real estate market — Cairo, New Cairo / Fifth Settlement, Sheikh Zayed, Maadi, Nasr City; EGP currency, installment plans, Facebook/WhatsApp lead capture, property viewings).
- **Presentation Language & UI Direction:** **Arabic-first bilingual (`ar` RTL / `en` LTR)** — `manifest.webmanifest` declares `lang: "ar"`, `dir: "rtl"`; `<title>` is `بسيط CRM`; logo lockup is Arabic calligraphy (`بسيط` over `CRM`); CoreChat AI copilot is Arabic-first; users can toggle between Arabic (`عربي`, RTL) and English (`EN`, LTR) live from the top bar or Settings.
- **Visual Direction:** Quiet, hairline-separated, Linear-inspired dark-first (`#0a0a0a` / `#141416` / `#7b7eff`) and light (`#ffffff` / `#f5f5f3` / `#4B4EFC`) workspace with self-hosted `Readex Pro`, `Lexend`, and `IBM Plex Mono` typography.

---

## 2. Technology Stack

| Layer | Technology Discovered |
|---|---|
| **Backend** | Python 3, Flask, Waitress WSGI, SQLAlchemy / PostgreSQL, background worker (`app/worker.py`), isolated in-memory `DEMO_MODE` (`app/demo_mode.py`) |
| **Frontend** | Vanilla ES-module SPA (`app/static/js/`), hash-based router (`routing.js`), reusable UI component library (`components/DataTable.js`, `Drawer.js`, `BottomSheet.js`, `DateRangePicker.js`, `AgentTimelineChart.js`), PWA with Service Worker (`sw.js`) |
| **Styling & Typography** | CSS custom-property token architecture (`app.css`, `brand.css`, `media.css`, `mobile.css`, `corebrain.css`), self-hosted WOFF2 fonts (`Readex Pro`, `Lexend`, `IBM Plex Mono`) |
| **AI & Copilot** | Google Gemini API — powers (1) AI Property Ad Parser (`ai_parser.py`), (2) WhatsApp automatic/approval-only sales replies (`ai.py`, `ai_presenter.py`), (3) Stateless Arabic CoreChat Copilot (`app/corechat/*`) + CoreBrain synaptic indicator (`core/corebrain/`) |
| **Messaging & Attribution** | Dual WhatsApp providers: Meta Cloud API (official webhook + 24h templates + USD cost tracker) & Evolution API (self-hosted QR-code mirror); Bright Data Facebook post scraping for lead-to-property attribution |
| **Export & Data** | Server-side Excel `.xlsx` inventory export (`app/excel.py`), CSV reach export, Egypt location hierarchy (`egypt-locations.json`) |

---

## 3. User Roles & Permissions

1. **Owner (`owner`):** Full access to all workspace pages, agent analytics, HQ inventory creation/publishing/custom fields, property assignment, all WhatsApp inboxes & AI configuration, all clients & conflict resolution, Accounts & 15-permission matrix, Audit log, WhatsApp line setup & cost tracking. Default landing: `#agents`.
2. **Agent (`agent`):** Scoped by 15 granular permissions (`property.view_published`, `property.add_hq`, `property.edit_permitted`, `property.delete_hq`, `property.view_private`, `inventory.manage_entries`, `properties.assign`, `whatsapp.view_assigned`, `whatsapp.send`, `ai.review_suggestions`, `ai.set_mode`, `agents.view`, `clients.manage_all`, `task.create`, `task.manage_own`). Default landing: `#whatsapp`.
3. **Developer (`developer`):** Dedicated technical console (`#settings` → `developer.js`), Release Updates (`#updates`), and optionally `#agents` / `#clients` if permitted.

---

## 4. Complete Page & Route Inventory

| Route | EN Label | AR Label | Role / Permission | Purpose | Main Content | Visual Structure |
|---|---|---|---|---|---|---|
| `#home` | Home | الرئيسية | All non-dev | Daily command center & quick navigation | Greeting banner, 3–4 live KPI cards (Unread, Agent unread, HQ updates, Available properties), Quick Shortcuts grid with live counts | Collapsed icon-rail sidebar (60px) + top bar + KPI grid + 2-tier shortcut cards |
| `#agents` | Agents | الوكلاء | `agents.view` | Real-time team SLA & response monitoring | Date range presets + Custom picker, 3-KPI strip (Unread Live, Median latency, Best agent), Agent performance table with WA connection dot & response-rate progress bar | Fixed 244px sidebar + header controls + KPI strip + interactive DataTable |
| `#agents/<code>` | Agent Detail | تفاصيل الوكيل | `agents.view` | Deep performance audit per agent | 4-KPI strip, Fritsch-Carlson SVG Timeline Chart (Incoming, Replies, Campaign overlay, downtime bands), Property inquiry table, Agent clients & viewings | Back breadcrumb + status pill + full-width interactive SVG chart + sub-tables |
| `#workspace` | HQ Inventory | مخزون المقر | Authenticated | Central brokerage property catalog | Filter bar + More Filters drawer, multi-sort DataTable with status edge strips, media thumbnails, detail/edit/AI-parser/custom-fields/visibility drawers, Excel export | Dense DataTable workspace + slide-over drawers & floating bulk bar |
| `#inventories` | Inventories | المخازن | Authenticated | Curated property collections & agent lists | Color-coded inventory cards (`#inventories`) & entry DataTable (`#inventories/<code>`) with field overrides | Responsive card grid → inventory detail table + HQ picker drawer |
| `#whatsapp` | WhatsApp | واتساب | `whatsapp.view_assigned` | Unified multi-agent WhatsApp inbox | Owner inbox switcher, filter bar, conversation list with AI/conflict badges, split-pane chat thread, Quick Waitlist popover, Viewing dock, inline AI Decision cards, composer & media tray | Full-height wide split pane (340px list + flex thread on dot-grid surface) |
| `#whatsapp/ai` | WhatsApp AI | الذكاء الاصطناعي | `whatsapp.view_assigned` | AI reply controls & approval queue | Gemini key card (owner), Automatic vs Approval-only mode selector, Pending AI Decisions queue, Recent AI processing runs table | Stacked settings cards + decision review cards + runs DataTable |
| `#clients` | Clients | العملاء | Authenticated | Client CRM, ownership, waitlist & conflicts | Sub-tabs (All, Assigned, Waitlist), Owner inbox switcher, Open cross-agent conflicts panel, Bulk transfer, Clients DataTable, Assigned viewings card | Tabbed CRM workspace + alert conflict table + DataTable |
| `#clients/<id>` | Client Detail | ملف العميل | Authenticated | 360° client profile & mandatory viewing feedback | 5-KPI strip, Awaiting-feedback & upcoming viewings, Private notes, Waitlist match card, unified read-only chat history, Property inquiries & conflicts | Multi-section profile layout + inline feedback cards + history feed |
| `#accounts` | Accounts | الحسابات | `owner` only | Team account & permission administration | Status-filtered Accounts DataTable, Account creation/edit drawer with 15-permission matrix, password reset, enable/disable/soft-delete | DataTable + right-aligned account management drawer |
| `#audit` | Audit log | سجل المراجعة | `owner` only | Security & operational forensics | Area/Date/Actor filters, cursor-paginated audit table (Time, By, Action, Record, Details) | Filter bar + chronological DataTable with Load more |
| `#settings` | Settings | الإعدادات | Owner / Agent | Personal preferences & WhatsApp line setup | Language, Appearance (Dark/Light/System), Notification toggles, PWA Install, WhatsApp Line Setup table & QR/Meta 8-step wizard (owner), WhatsApp Cost estimator (Meta only), Password change, Sign out | Clean vertical settings cards + slide-over setup wizard |
| `#about` | About | حول التطبيق | All | Product identity & version info | Full SVG logo, v1.0.4 badge, mission statement, support/website/license cards | Centered editorial info layout |
| `#settings` (dev) | Developer Console | الإعدادات (مطوّر) | `developer` only | Infrastructure, AI prompts, simulator & live logs | 18 sections: WA provider switch, Bright Data tokens, AI prompt editor, Arabic AI Message Simulator, Media maintenance, Live log viewer | 17-link jump nav + technical admin cards |
| `#updates` | Updates | التحديثات | `developer` only | System release changelog management | Post update form + pinned release history | Composer card + changelog list |
| *Global Shell* | Top Bar, Notifications, Viewing Bubble, CoreChat | الشريط العلوي، الإشعارات، فقاعة المعاينات، CoreChat | All non-dev (CoreChat: All) | Always-accessible navigation, alerts, tour reminders & Arabic AI copilot | `⌘K` Quick Search, `EN`/`عربي` toggle, Dark/Light button, Bell dropdown with Waitlist Send, Floating Viewing countdown bubble, CoreChat floating drawer with CoreBrain thinking animation | Persistent header bar + floating corner overlays |

---

## 5. Important Interactive Elements & Business Value Matrix

| Page / Area | Button / Control (AR / EN) | Action & Resulting UI State | Business Value for Client |
|---|---|---|---|
| **Global Bar** | `بحث سريع... (⌘K)` / `Quick search` | Filters and jumps directly to `#workspace?q=...` or `#clients?q=...` | Find any unit or client in under a second |
| **Global Bar** | `الإشعارات` → `إرسال` / `Notifications → Send` | Opens date-grouped alerts; clicking `إرسال` on a Waitlist Match queues the listing ad + photos straight into WhatsApp | Turn new inventory uploads into instant sales outreach |
| **Global Bar** | `عربي` / `EN` & Theme toggle | Live RTL/LTR Arabic-English switch and Dark/Light theme swap | Fits every team member's preferred language and lighting |
| **Agents** | `هذا الأسبوع / هذا الشهر / نطاق مخصّص` | Reloads KPIs and agent SLA table for chosen window | Measure team speed and response quality over any period |
| **Agents Detail** | `الحملة` (Campaign selector) + Chart | Overlays assigned-property campaign inquiries onto incoming/replies SVG curves | Prove ROI of every property campaign and ad push |
| **HQ Inventory** | `إضافة بالذكاء الاصطناعي` / `Add with AI` | Opens Gemini AI Parser drawer; pastes raw ad text → extracts structured price, area, installments, location → prefills listing form | Turn messy broker posts into clean listings in seconds |
| **HQ Inventory** | `عقار جديد` / `New property` | Opens 8-section structured listing drawer with auto `Price / m²` and Egypt location cascade | Maintain a clean, standardized central catalog |
| **HQ Inventory** | `إسناد` / `Assign to agent` | Opens batch assignment modal (agents, duration preset, campaign batch name) with overlap warnings | Distribute hot inventory to the right agents with full tracking |
| **HQ Inventory** | `إعادة توجيه` / `Forward` | Opens client search modal with ad & media preview; queues listing into WhatsApp composer | Share formatted property ads + photos in one click |
| **HQ Inventory** | `تنزيل كملف إكسل` / `Download as Excel sheet` | Exports current filtered/sorted catalog to `.xlsx` | Instant owner/investor spreadsheet reports |
| **HQ Inventory** | `نشر` / `Publish` & `الحقول المخصصة` | Granular per-agent visibility + editable field rules; 13 custom field types | Control who sees private details and adapt schema to any market |
| **Inventories** | `مخزون جديد` & `إضافة من مخزون المقر` | Creates color-coded property collections and pulls units from HQ with custom overrides | Organize curated buyer shortlists and team portfolios |
| **WhatsApp** | `موافقة` / `Approve` (AI Decision Card) | Approves editable Gemini-drafted reply with matched property cards and sends it via WhatsApp | Respond to every inquiry in seconds with human control |
| **WhatsApp** | `قائمة الانتظار` / `Waitlist` (Header popover) | Auto-saves buyer budget range (EGP) + Egypt governorate/district during live chat | Never lose a buyer when no unit matches today |
| **WhatsApp** | `حجز معاينة` / `Schedule viewing` | Opens Cairo-time viewing modal (Today/Tomorrow chips + property picker) and docks live countdown bubble | Convert live chats into scheduled site visits |
| **WhatsApp AI** | `رد تلقائي` / `بالموافقة فقط` | Switches AI replies between full autopilot and human-approved mode per agent | Balance speed with brokerage brand supervision |
| **Clients** | `حل التعارض` / `Resolve` & `نقل جماعي` / `Bulk transfer` | Resolves cross-agent lead ownership conflicts or transfers an agent's full portfolio cleanly | Eliminate internal commission disputes and smooth handovers |
| **Client Detail** | `حفظ الملاحظات` (Mandatory post-viewing feedback) | Logs required post-viewing outcome from Client Detail or Floating Viewing Bubble | Guarantee 100% follow-up accountability after every viewing |
| **Accounts** | `حساب جديد` / 15-Permission Matrix | Creates agent account with granular capability toggles; supports instant disable/password reset | Scale team safely with least-privilege access |
| **Audit Log** | Area / Date / Actor filters | Filters full chronological security & property change trail | Complete visibility into every sensitive action |
| **Settings** | `إعداد الخط` / `Scan QR` (WhatsApp Setup) | Connects Meta Cloud API or Evolution QR mirror per agent line | Onboard new agent numbers without technical friction |
| **CoreChat** | Floating Copilot + `إرسال` + Card actions | Natural-language Arabic queries across properties, clients, and chats with 1-click navigation | Ask the CRM anything in plain Arabic and act immediately |

---

## 6. Business Workflows & Storytelling Narrative

The product showcase tells a cohesive **problem → mastery → proof → action** story tailored to a prospective real estate brokerage owner in Egypt/MENA:

1. **Hook & Brand Reveal:** Chaos of scattered broker spreadsheets, missed WhatsApp leads, and unmonitored agents → Meet **بسيط CRM** (clean, fast, built for real estate teams).
2. **Command Center (`#home`):** Everything visible at a glance — quick search (`⌘K`) and instant Waitlist Match notification sent straight to WhatsApp.
3. **Team Visibility (`#agents` → `#agents/A002`):** Owner sees live response latency, agent rankings, and interactive campaign timeline curves.
4. **Intelligent Inventory (`#workspace` & `#inventories`):** Add messy broker ads in seconds with **Gemini AI**, assign campaign batches to agents, forward formatted listings with media, export to Excel, and curate color-coded collections.
5. **WhatsApp & AI Sales Engine (`#whatsapp` & `#whatsapp/ai`):** One-click AI reply approval, live buyer Waitlist capture, instant viewing scheduling, and Automatic vs Approval-only AI control.
6. **Client Ownership & Viewings (`#clients` & `#clients/101`):** Zero commission conflicts with cross-agent resolution, bulk transfers, 360° client history, and mandatory post-viewing feedback via the Floating Viewing Bubble.
7. **Governance & Scale (`#accounts` & `#audit`):** Granular 15-permission agent accounts and a full security Audit Log.
8. **Bilingual Flexibility & CoreChat AI (`#settings` + `CoreChat`):** Effortless WhatsApp line onboarding, Light/Dark & Arabic/English adaptability, plus asking **CoreChat** in natural Arabic to surface matching properties immediately.
9. **Business Value & Closing Lockup:** Concrete operational impact and calm **بسيط CRM** end sting.

---

## 7. RTL / LTR Findings & Arabic Typography Rules

- `html[dir="rtl"]` and `body.rtl` switch base font from `Lexend` to `Readex Pro` (`14.5px`, `line-height: 1.6`, `letter-spacing: 0` across all children).
- Directional icons (chevrons, arrows) flip via `.m-icon-flip-rtl { transform: scaleX(-1); }`.
- Sidebar borders, drawers, and active accent strips use CSS logical properties (`border-inline-end`, `border-inline-start`, `margin-inline-start`).
- Mixed Arabic + English strings (brand `بسيط CRM`, codes `AAA-000001`, currency `EGP`, numbers) MUST be wrapped in `<bdi>` or isolated `dir="ltr"` spans with `font-variant-numeric: tabular-nums` so bidirectional text never reverses.
- Per Remotion Arabic best practices: animate Arabic headlines by **word or line** (never naive `.split("")`) to preserve cursive glyph joining.

---

## 8. Sensitive Information Sanitized

The following real/sensitive artifacts found in the codebase are strictly excluded and replaced with 100% synthetic demonstration data:
- Support phone number (`01020889951`) and developer email (`contact.sief232mohamed@gmail.com`) in `app.js` → replaced with fictional placeholder `+20 100 000 0000` and `hello@basit-demo.example`.
- All `.env` credentials, database records, Gemini API keys, Meta/Evolution tokens, Bright Data tokens, and plaintext `agent_password` fields → never read or exposed.
- All clients, agents, phone numbers (`+20 100 000 010x`), property IDs (`AAA-000001`–`AAA-000006`), prices, conversations, and viewings use consistent synthetic fixtures aligned with `app/demo_mode.py`.

---

## 9. Inaccessible, Unmounted, or Secondary Features Noted

- **Developer Console (`developer.js`, `devlog.js`, `devmedia.js`) & Updates Admin (`updates.js`):** Internal developer-only engineering tools; documented here for completeness, intentionally excluded from the client-facing sales showcase to keep the narrative focused on brokerage buyers.
- **Unmounted Legacy / Phase 5 Modules:** `renderTasks` & `renderAnnouncements` in `work.js` are not registered in `ROUTES` in `app.js`; `AssignedReachSection.js` (Phase 5 CSV reach analytics) and `mountPinnedUpdate` (`updates.js`) are implemented in source but not currently mounted in `agents.js` / `app.js`. They are not advertised as active navigation tabs in the showcase.
- **WhatsApp Cost Estimator (`cost.js`):** Only mounts on Owner `#settings` when Meta Official Cloud API is active (hidden under Evolution QR mode); referenced accurately as part of Settings/WhatsApp setup.
