# CoreCRM (MM Properties) — Complete Project Documentation

> **Single Source of Truth**: This document (`Project.md`) is the sole authoritative technical and domain reference for the entire repository. Every statement is derived directly from source code inspection.

## Table of Contents

1. [Overview](#1-overview)
2. [Users & Roles](#2-users--roles)
3. [Architecture](#3-architecture)
4. [Diagrams (Mermaid)](#4-diagrams-mermaid)
5. [Directory & File Reference](#5-directory--file-reference)
6. [Backend Reference](#6-backend-reference)
7. [API Reference](#7-api-reference)
8. [Database Reference](#8-database-reference)
9. [Frontend Reference](#9-frontend-reference)
10. [Configuration & Environment](#10-configuration--environment)
11. [Build, Run, Test, Deploy](#11-build-run-test-deploy)
12. [Design Principles](#12-design-principles)
13. [Code Habits & Conventions (Observed)](#13-code-habits--conventions-observed)
14. [Integrations & Dependencies](#14-integrations--dependencies)
15. [Known Issues, Tech Debt & Gaps](#15-known-issues-tech-debt--gaps)
16. [Glossary](#16-glossary)
17. [Rules for AI Agents & Contributors](#17-rules-for-ai-agents--contributors)
18. [Change Log of This Documentation](#18-change-log-of-this-documentation)
19. [Change Impact Map](#19-change-impact-map)
20. [CoreBrain (Core Product Identity Component)](#20-corebrain-core-product-identity-component)
21. [Complete Process & CoreBrain State Registry](#21-complete-process--corebrain-state-registry)

---

## 1. Overview

### What the Project Is
**CoreCRM** (internally and historically branded **MM Properties** / **Estra**; `DEFAULT_APP_NAME = "CoreCRM"` in `app/services.py`) is a full-stack, bilingual (**English & Arabic**, full **RTL**) real-estate brokerage CRM, inventory management system, WhatsApp messaging platform, and AI-assisted sales copilot built for the Egyptian real-estate market (`Africa/Cairo` timezone, EGP currency, 27 Egyptian governorates and 366 districts).

The repository contains two coordinated applications:
1. **Main CRM Application (`app/`, `run.py`, `desktop/main.py`)**: A Flask + PostgreSQL monolith serving a zero-bundler ES-module Progressive Web App (PWA) and an optional PyWebView desktop shell. It manages HQ central property inventory, sub-inventories, custom fields, team accounts & granular permissions, dual-provider WhatsApp messaging (Meta WhatsApp Cloud API **or** self-hosted Evolution API v2 / Baileys), durable anti-ban outbound message queueing, Gemini AI automated/approval-gated client replies, a stateless internal AI copilot (**CoreChat**), Bright Data Facebook post scraping & agent attribution, cross-agent client conflict tracking, property viewings (`معاينات`), agent response-rate analytics, client waitlists with property-match notifications and WhatsApp ad forwarding, and a 3-stage image compression & maintenance pipeline.
2. **WhatsApp Mirror Gateway Microservice (`whatsapp_gateway/`)**: A standalone Docker Compose stack (PostgreSQL 16, Redis 7, Evolution API v2.3.8 with patched Baileys `7.0.0-rc14`, Flask/Waitress backend router, and a React 19 + TypeScript + Tailwind v4 Developer Monitor UI) engineered for low-RAM (8 GB) hosts to passively mirror agent WhatsApp lines with zero-bloat stateless Evolution flags, gap scanning, disconnect recovery, and 14-day safe database pruning.

### Who Uses It & Business Purpose
- **Real-estate brokerage owners** manage centralized property listings (HQ Inventory `AAA`), control which agents see or edit specific properties/fields, monitor agent WhatsApp response rates and response latency, manage client ownership & cross-agent conflicts, oversee scheduled viewings, and audit all team activity.
- **Real-estate sales agents** browse published properties they have access to, organize sub-inventories, chat with leads via their own or company WhatsApp lines, review/approve AI-drafted replies, record client waitlists/requirements, manage their assigned clients, and schedule/log property viewings.
- **Technical operators / developers** configure WhatsApp providers (Official Cloud API vs. Evolution API), Bright Data scraping tokens, Gemini AI prompts/limits/circuit-breaker/simulator, default permissions, media compression maintenance, live in-memory server logs, and release notes.

### Tech Stack Summary
| Layer | Main CRM (`app/`) | WhatsApp Gateway (`whatsapp_gateway/`) |
|---|---|---|
| **Backend** | Python 3.12+, Flask 3.1, Flask-SQLAlchemy 3.1, Flask-Migrate 4.1 (Alembic), Waitress 3.0, Pydantic 2.5+, Pillow 10+, Cryptography (Fernet/PBKDF2), `orjson`, `requests`, `psutil` | Python 3.12, Flask 3.1, Flask-SQLAlchemy, Flask-CORS, Waitress 3.0, Celery 5.4, Redis 6.1+, `orjson`, `docker` SDK |
| **Database** | PostgreSQL (`psycopg[binary]>=3.2`, JSONB, partial unique indexes, advisory locks, triggers; SQLite explicitly rejected) | PostgreSQL 16 Alpine (`crm_mirror` + `evolution_db`), Redis 7 Alpine (`allkeys-lru`) |
| **Frontend** | Vanilla ES Modules (no build step), CSS Custom Properties (Dark/Light themes, RTL), PWA Service Worker (`sw.js`), Google Fonts (`Geist`, `Geist Mono`, `IBM Plex Sans Arabic`) | React 19.3, TypeScript 5.6, Vite 5.4, Tailwind CSS 4.3, Nginx 1.27 Alpine |
| **Desktop** | PyWebView 5.0 (`desktop/main.py`) wrapping in-process Waitress | N/A |
| **External APIs** | Google Gemini REST API (`v1beta`), Meta WhatsApp Cloud API (`v26.0` default in code / `v21.0` in `.env.example`), Evolution API v2 (`v2.3.8` + Baileys `7.0.0-rc14`), Bright Data Datasets v3 | Evolution API v2 (`v2.3.8` + Baileys `7.0.0-rc14`) |
| **Testing** | `pytest>=8.0` (36 test files, 466 tests on PostgreSQL) + Node `node:test` (4 UI unit suites) + JSDOM E2E (`walkthrough.mjs`) | `pytest>=8.3` (8 tests on SQLite) |

### Current Status
- Actively developed production-grade v1 system with **24 linear Alembic migrations** (`c3d93702cf48` through `v5p6r7s8t9u0`).
- `CommissionAgreement` (`commission_agreements` table) is explicitly **data-model only** (no calculation/approval routes or UI yet).
- Tasks (`#tasks`) and Announcements (`#announcements`) retain full backend routes and frontend renderers in `work.js`, but have been removed from the primary SPA navigation (`ROUTES` in `app.js`).
- No CI/CD pipeline configuration (`.github/workflows`, etc.) exists in the repository.

---

## 2. Users & Roles

The system enforces **three mutually exclusive roles** on `user_accounts.role` (`CheckConstraint("role IN ('owner','agent','developer')")`), with database-enforced singleton partial unique indexes for `owner` (`uq_single_owner`) and `developer` (`uq_single_developer`).

### Role Matrix

| Capability | `owner` (Singleton) | `agent` (Unlimited) | `developer` (Singleton, CLI-only creation) |
|---|---|---|---|
| **Bootstrap / Creation** | Auto-created on first run (`Admin`/`Admin`, `must_change_password=True`) | Created by `owner` via `POST /api/accounts` | Created only via CLI `flask --app run create-developer` |
| **Visibility in Account Lists** | Visible to owner & developer | Visible to owner & developer | **Invisible** to owner & agents (`get_account` returns 404; excluded from `list_accounts`) |
| **Permissions** | Implicitly holds **all 14 permissions** | Holds `default_keys()` + owner-assigned optional keys | Implicitly holds `agents.view` and `clients.manage_all` (`DEVELOPER_IMPLICIT_KEYS`) |
| **Default Landing Route** | `#agents` (fallback `#home`) | `#whatsapp` (if `whatsapp.view_assigned`), else `#home` | `#agents` (if `agents.view`), else `#settings` |
| **Sidebar / Nav Routes** | `agents`, `workspace`, `inventories`, `whatsapp`, `clients`, `accounts`, `audit`, `settings` | Permission-filtered subset of `agents`, `workspace`, `inventories`, `whatsapp`, `clients`, `settings` | `agents`, `clients`, `settings` (Developer Panel), `updates` |
| **Password Lockout** | **Exempt** from failed-login lockout | Subject to `auth_max_failed_attempts` / `auth_lockout_minutes` | Subject to lockout |
| **Change Own Password** | Yes (`POST /api/auth/owner-password`) | **No** (only owner/developer can reset) | Yes (`POST /api/auth/owner-password`) |
| **Manage Agent Accounts** | Create, edit, permissions, reset pw, enable/disable, soft-delete, view saved agent pw | No | Edit (no permissions), reset pw (including owner), enable/disable (including owner); cannot create/delete |

### Complete Permission Catalog (`app/permissions.py`)

Everyday permissions (`DEFAULT_ENABLED`) are granted automatically to newly created agent accounts (customizable by the developer via `PUT /api/dev/permissions`). Optional permissions (`OPTIONAL_KEYS`) are toggled explicitly by the owner.

| Key | Group | Default Enabled? | Meaning |
|---|---|---|---|
| `property.view_published` | Properties | Yes | View HQ properties published to the agent |
| `property.edit_permitted` | Properties | Yes | Edit central property fields explicitly allowed by the owner in `PropertyAccess.editable_fields` |
| `task.create` | Tasks | Yes | Create tasks/notes |
| `task.manage_own` | Tasks | Yes | Update and complete own tasks |
| `whatsapp.view_assigned` | WhatsApp | Yes | View assigned WhatsApp conversations (or all if `whatsapp_visibility == "all_agents"`) |
| `whatsapp.send` | WhatsApp | Yes | Send WhatsApp messages on permitted conversations |
| `inventory.manage_entries` | Inventories | Optional | Link HQ properties into sub-inventories and remove entries |
| `ai.review_suggestions` | AI | Optional | Approve or dismiss AI-suggested WhatsApp replies |
| `ai.set_mode` | AI | Optional | Choose `auto` vs `approval` AI reply mode for own conversations |
| `property.add_hq` | Special | Optional | Add properties to HQ Inventory (`AAA`) and choose visibility for properties they created |
| `property.delete_hq` | Special | Optional | Delete properties from HQ Inventory |
| `property.view_private` | Special | Optional | View `private=True` custom fields on properties |
| `agents.view` | Special | Optional (Implicit for `developer`) | View Agents Monitoring & Response-Rate Analytics (`#agents`) |
| `clients.manage_all` | Special | Optional (Implicit for `developer`) | View/manage all clients, viewings, conflicts, and ownership transfers |

### Core User Workflows & Business Rules

1. **First-Run & Authentication**:
   - On startup, `services.bootstrap_owner()` acquires PG advisory lock `727001` and creates `A001` (`Admin`/`Admin`, `must_change_password=True`).
   - Until the owner replaces the default password (`POST /api/auth/owner-password`), all authenticated endpoints except `auth.me`, `auth.logout`, and `auth.owner_password` return `403 password_change_required`.
   - Every authenticated request reloads `UserAccount` fresh from PostgreSQL and verifies `status == "active"` and `session["sv"] == user.session_version`. Disabling an account, resetting a password, or logging out increments `session_version` and immediately invalidates all sessions.

2. **HQ Property & Sub-Inventory Lifecycle**:
   - Every property receives an immutable canonical code `<account_code>-AAA-<6-digit-seq>` (e.g., `A001-AAA-000001`) recorded in `property_id_reservations`; deleted codes are **never reused**.
   - Sub-inventories receive 3-letter codes (`AAB`..`ZZZ`; `AAA` is reserved for HQ). Standalone entry creation and direct entry editing are disabled (`403`); sub-inventories hold links (`InventoryEntry`) pointing to `CentralProperty`.
   - New HQ properties publish immediately when complete; incomplete listings save as `status="draft", is_incomplete=True`.
   - Private fields (`internal_notes`, `ai_instructions`, `ai_enabled`, `facebook_urls`, and `private=True` custom fields) are stripped from agent views unless authorized (`property.view_private` reveals private custom fields only; `OWNER_ONLY` remains owner-only).
   - Every central property edit appends an immutable diff to `property_changes`.

3. **WhatsApp Messaging, Client Ownership & Cross-Agent Conflicts**:
   - Supports two mutually exclusive active providers (`ApplicationSetting("whatsapp_provider")`): `"official"` (Meta Cloud API with shared company line and/or per-agent dedicated lines) or `"evolution"` (self-hosted Evolution API v2 with per-agent QR-paired instances).
   - First agent to receive a message from a normalized phone (`201XXXXXXXXX` for Egypt, or `lid:<agent>:<id>` for WhatsApp LID-only contacts) atomically becomes `ClientContact.primary_agent_id` (`ON CONFLICT DO NOTHING`).
   - If an already-owned client messages a *different* agent's WhatsApp session, `ClientConflict` is recorded/incremented, the owner and managers are alerted, and that conflicting conversation (plus its messages and property inquiries) is tagged `counts_for_analytics = False` so it cannot distort agent response-rate metrics.
   - All outbound messages pass through the durable `OutboundJob` queue with per-session PostgreSQL leases, anti-ban sending guards (24h/recency window, hourly/daily caps with 7-day warm-up ramp, quiet hours, content similarity variation, anomaly detection, human-like read-receipt + typing-presence pacing).

4. **AI Auto-Reply & Approval Workflow**:
   - When `ai_enabled` is true and Gemini is configured, inbound text messages on a customer's first turn (or active AI session before any manual agent reply or escalation) enqueue an `AIProcessingRun` (debounced 3s in production).
   - Pipeline: Link preview gating -> Stage 1 Gemini intent & criteria extraction -> feasibility check & 3-phase progressive SQL search (`±10%` / `±20%` / `±30%`) restricted to `published`, `available`, `ai_enabled=True` properties visible to the assigned agent -> confidence calibration -> Stage 4 Gemini reply generation -> number & code hallucination verification -> mid-flight human-reply check.
   - Decision outcomes: `auto_send` (only in `auto` mode when confidence >= threshold and all safety checks pass), `approval` (waits in agent's AI tab for approve/edit/dismiss), `escalate` (sensitive topics, media, multi-code ambiguity, low confidence, or zero matches), or `no_action` (`out_of_context`).

5. **Property Viewings (`معاينات`)**:
   - Agents schedule viewings for their own clients; managers (`owner` or `clients.manage_all`) can schedule for any agent/client.
   - Overlap warnings trigger if the target agent has another active viewing within ±60 minutes.
   - A persistent floating/dockable **Viewing Bubble** (`#viewing-bubble`) counts down to the nearest upcoming viewing and flags overdue viewings awaiting post-viewing feedback. A background job emits 08:00 `Africa/Cairo` morning reminders.

6. **Agents Monitoring & Analytics (`#agents`)**:
   - Computes per-agent KPIs over `Africa/Cairo` calendar ranges (`today`, `week` starting Saturday, `month`, `6months`, `year`) using `PropertyInquiry` (24h deduplicated client-property inquiries) and `SystemEvent` (`whatsapp_down` / `scrape_failed` intervals).
   - Downtime intervals are subtracted from availability (`full | partial | unavailable`); agent-started chats and `counts_for_analytics=False` rows are excluded; Best Agent requires `>= 10` received inquiries.

---

## 3. Architecture

### Architectural Layers & Boundaries

```
┌───────────────────────────────────────────────────────────────────────────┐
│  Presentation Layer                                                       │
│  • CRM SPA (app/templates/index.html + Vanilla ESM app/static/js/*.js)    │
│  • Optional PyWebView Desktop Shell (desktop/main.py)                     │
│  • Gateway Dev Monitor (whatsapp_gateway/frontend React 19 + Vite/Nginx)  │
└───────────────────────────────────┬───────────────────────────────────────┘
                                    │ HTTPS / JSON + X-CSRF-Token + Cookies
┌───────────────────────────────────▼───────────────────────────────────────┐
│  HTTP / Transport Layer                                                   │
│  • CRM: 14 Flask Blueprints (app/routes/*.py) served by Waitress (6 thr)  │
│  • Auth & CSRF Middleware (app/auth.py) + Error Handler (app/errors.py)   │
│  • Gateway: webhook_ingestor.py & dev_console_api.py (Waitress, port 5001)│
└───────────────────────────────────┬───────────────────────────────────────┘
                                    │
┌───────────────────────────────────▼───────────────────────────────────────┐
│  Domain & Application Services Layer (app/*.py)                           │
│  • Core CRM: services, properties, clients_service, workflow, excel       │
│  • Messaging: messaging, outbound_queue, outbound_config, link_analysis   │
│  • AI & Search: ai, ai_parser, ai_pending, ai_presenter, search_engine,   │
│                 search_feasibility, arabic_utils, corechat/*              │
│  • Analytics & Media: agents_data, agents_metrics, media_store,           │
│                       media_lifecycle, media_maintenance                  │
│  • Ops & Security: ops, cli, secrets_store, log_buffer, api_trace         │
└──────────────┬────────────────────────────────────────┬───────────────────┘
               │                                        │
┌──────────────▼──────────────────┐      ┌──────────────▼───────────────────┐
│  Background Workers             │      │  External Integrations Layer     │
│  • mm-worker (2s loop: links,   │      │  • integrations/gemini.py        │
│    media DL, AI, outbound,      │      │  • integrations/whatsapp.py      │
│    viewing reminders, Evo sync) │      │  • integrations/evolution.py     │
│  • mm-media-worker (2s loop:    │      │  • integrations/brightdata.py    │
│    image opt, deletions, maint) │      │  • link_analysis (Pinned HTTPS)  │
└──────────────┬──────────────────┘      └──────────────────────────────────┘
               │
┌──────────────▼────────────────────────────────────────────────────────────┐
│  Persistence & Infrastructure Layer                                       │
│  • PostgreSQL (44 CRM tables via SQLAlchemy 2.0 + 23 Alembic migrations)  │
│  • Local Filesystem (MEDIA_DIR: originals, optimized, thumbnails,         │
│    previews, avatars, field_media)                                        │
│  • Optional Redis (Evolution JID routing cache / Gateway PubSub & Celery) │
│  • Evolution API v2.3.8 Container (Baileys 7.0.0-rc14, stateless bridge)  │
└───────────────────────────────────────────────────────────────────────────┘
```

### Key Architectural Boundaries
- **Thin Routes, Atomic Services**: Blueprint handlers in `app/routes/` parse HTTP inputs and delegate all DB mutations and business rules to service modules (`services.py`, `properties.py`, `clients_service.py`, `messaging.py`, `workflow.py`, `ai.py`, `outbound_queue.py`).
- **PostgreSQL-Only Persistence**: `app/__init__.py` explicitly rejects non-PostgreSQL `DATABASE_URL` values because the codebase relies heavily on PostgreSQL-specific primitives: `JSONB`, `pg_advisory_xact_lock`, `SELECT ... FOR UPDATE SKIP LOCKED`, `ON CONFLICT DO UPDATE/NOTHING`, partial unique indexes, regex `CHECK` constraints, and PL/pgSQL triggers (`audit_log_immutable`).
- **Two-Thread In-Process Background Worker (`app/worker.py`)**:
  - `mm-worker`: Runs every 2s (exponential backoff up to 60s on failure). Executes `messaging.process_pending()` (link analysis -> Meta media downloads -> AI runs -> outbound queue -> 08:00 Cairo viewing reminders) and every 30s (when Evolution is active) runs interrupted checkpoint recovery, failed webhook replay, background media archival, profile picture sync, and active chat sync (plus hourly pruning of 30-day webhook logs and unlinked avatars).
  - `mm-media-worker`: Runs every 2s independently so heavy Pillow image encoding and maintenance runs never block WhatsApp messaging or AI replies.
- **Encrypted-at-Rest Secrets (`app/secrets_store.py`)**: API keys and tokens entered through the UI are encrypted with Fernet using a PBKDF2-HMAC-SHA256 key (100,000 iterations) derived from `MM_SECRETS_KEY` or `SECRET_KEY` (with legacy SHA-256 fallback) and stored in `app_secrets`. Environment variables serve as a fallback when no DB secret is stored.
- **Zero-Bundler Frontend + PWA**: `app/templates/index.html` loads native ES modules directly from `/static/js/`. All API responses send `Cache-Control: no-store`; static assets send `Cache-Control: no-cache` while `sw.js` (`v53`) manages versioned shell/API/font caches for offline resilience.

### Runtime & Deployment Model
1. **Production Web Server (`python run.py`)**: Runs Waitress (`threads=6, connection_limit=100, channel_timeout=30`) on `MM_HOST:MM_PORT` (default `0.0.0.0:5000`), runs Alembic auto-migrations (`MM_AUTO_MIGRATE=1`), recovers expired outbound jobs, bootstraps the owner account, validates configuration via `ops.config_report()`, and starts `Worker` (unless `MM_DISABLE_WORKER=1`).
2. **Development Server (`python run.py --debug`)**: Runs Flask's dev server with reloader; disables the background worker in the reloader parent process.
3. **Desktop Mode (`python desktop/main.py`)**: Binds Waitress to `127.0.0.1:<ephemeral_or_MM_PORT>` in a daemon thread, starts `Worker`, and opens a `1360x860` PyWebView window (falling back to the system browser if `pywebview` is unavailable).
4. **Evolution / WhatsApp Gateway Stack (`docker compose up -d`)**: Root `docker-compose.yml` includes `./whatsapp_gateway/docker-compose.yml`, starting 5 memory-capped containers (`postgres`, `redis`, `evolution-api`, `backend-router`, `frontend`) sized for an 8 GB RAM host (paired with `infra/windows/.wslconfig` and daily 04:00 Evolution restart task on Windows/WSL2).

---

## 4. Diagrams (Mermaid)

### 4.1 System Architecture

```mermaid
flowchart TB
    subgraph Clients["Client Interfaces"]
        Browser["Web Browser / PWA (Vanilla ESM + sw.js)"]
        Desktop["PyWebView Desktop App (desktop/main.py)"]
        DevUI["Gateway Dev Monitor (React 19 + Nginx :5173)"]
    end

    subgraph CRM["Main CRM Process (run.py / Waitress :5000)"]
        Routes["14 Flask Blueprints (app/routes/*.py)"]
        AuthMW["Auth & CSRF Middleware (app/auth.py)"]
        Services["Domain Services (properties, clients, messaging, workflow, ai, corechat, agents_metrics)"]
        Worker1["mm-worker Thread (2s loop: links, media DL, AI, outbound, Evo sync)"]
        Worker2["mm-media-worker Thread (2s loop: Pillow opt, deletions, maintenance)"]
    end

    subgraph Gateway["WhatsApp Gateway Stack (docker-compose.yml)"]
        GWFlask["backend-router (Waitress :5001)"]
        Evo["Evolution API v2.3.8 (:8080)"]
        GWRedis["Redis 7 (:6380)"]
        GWPG["Gateway Postgres 16 (:5433 - crm_mirror & evolution_db)"]
    end

    subgraph Data["CRM Persistence"]
        CRMPG[("CRM PostgreSQL (44 tables)")]
        MediaFS[("Local Media Filesystem (MEDIA_DIR)")]
    end

    subgraph External["External APIs"]
        Gemini["Google Gemini REST API (v1beta)"]
        MetaWA["Meta WhatsApp Cloud API (graph.facebook.com)"]
        BrightData["Bright Data Datasets v3 (api.brightdata.com)"]
        PublicWeb["Public HTTPS Web (IP-Pinned Link Previews)"]
    end

    Browser --> AuthMW
    Desktop --> AuthMW
    AuthMW --> Routes
    Routes --> Services
    Services --> CRMPG
    Services --> MediaFS
    Worker1 --> Services
    Worker2 --> MediaFS
    Worker2 --> CRMPG

    Services --> Gemini
    Services --> MetaWA
    Services --> Evo
    Worker1 --> BrightData
    Worker1 --> PublicWeb
    Worker1 --> GWRedis

    MetaWA -- "HMAC Webhook" --> Routes
    Evo -- "Webhook (x-webhook-secret)" --> Routes
    Evo -- "Webhook" --> GWFlask
    DevUI --> GWFlask
    GWFlask --> GWPG
    GWFlask --> GWRedis
    GWFlask --> Evo
    Evo --> GWRedis
    Evo --> GWPG
```

### 4.2 Backend Component & Module Dependency Graph

```mermaid
flowchart LR
    Init["app/__init__.py"] --> Auth["auth.py"]
    Init --> Errors["errors.py"]
    Init --> Ext["extensions.py"]
    Init --> Models["models.py"]
    Init --> Routes["routes/* (14 blueprints)"]
    Init --> CLI["cli.py"]
    Init --> LogBuf["log_buffer.py"]

    Auth --> Perms["permissions.py"]
    Services["services.py"] --> Perms
    Services --> Models
    Services --> Secrets["secrets_store.py"]

    Routes --> Services
    Routes --> Props["properties.py"]
    Routes --> ClientsSvc["clients_service.py"]
    Routes --> WorkSvc["workflow.py"]
    Routes --> Msg["messaging.py"]
    Routes --> AI["ai.py"]
    Routes --> CoreChat["corechat/copilot.py"]
    Routes --> AgMetrics["agents_metrics.py"]
    Routes --> MediaMaint["media_maintenance.py"]

    Props --> Excel["excel.py"]
    Props --> Leads["leads.py"]
    Props --> SearchFeas["search_feasibility.py"]
    Props --> Gemini["integrations/gemini.py"]

    Msg --> ClientsSvc
    Msg --> OutQ["outbound_queue.py"]
    Msg --> LinkAn["link_analysis.py"]
    Msg --> AgData["agents_data.py"]
    Msg --> WAInt["integrations/whatsapp.py"]
    Msg --> EvoInt["integrations/evolution.py"]
    Msg --> MediaLC["media_lifecycle.py"]

    OutQ --> OutCfg["outbound_config.py"]
    OutQ --> WAInt
    OutQ --> EvoInt
    OutQ --> Gemini

    LinkAn --> BrightData["integrations/brightdata.py"]
    LinkAn --> Leads

    AI --> AIParser["ai_parser.py"]
    AI --> AIPending["ai_pending.py"]
    AI --> AIPresenter["ai_presenter.py"]
    AI --> SearchEng["search_engine.py"]
    AI --> SearchFeas
    AI --> Arabic["arabic_utils.py"]
    AI --> Gemini
    AI --> OutQ

    CoreChat --> CCInterp["corechat/interpreter.py"]
    CoreChat --> CCPlan["corechat/planner.py"]
    CoreChat --> CCExec["corechat/executor.py"]
    CoreChat --> CCCat["corechat/catalog.py"]
    CoreChat --> CCGeo["corechat/geo.py"]
    CoreChat --> CCSchema["corechat/schema.py"]
    CoreChat --> Gemini

    MediaLC --> MediaStore["media_store.py"]
    MediaMaint --> MediaLC
    MediaMaint --> MediaStore

    Worker["worker.py"] --> Msg
    Worker --> EvoInt
    Worker --> AgData
    Worker --> OutQ
    Worker --> MediaLC
    Worker --> MediaMaint
```

### 4.3 Database Entity-Relationship Diagram (CRM PostgreSQL — 44 Tables)

```mermaid
erDiagram
    user_accounts ||--o{ inventories : "owns"
    user_accounts ||--o{ property_access : "granted"
    user_accounts ||--o{ inventory_entries : "owns"
    user_accounts ||--o{ tasks : "assigned"
    user_accounts ||--o{ activity_events : "receives"
    user_accounts ||--o{ announcement_recipients : "receives"
    user_accounts ||--o| whatsapp_phone_numbers : "dedicated_line"
    user_accounts ||--o{ whatsapp_lid_mappings : "agent_lid_map"
    user_accounts ||--o{ client_contacts : "primary_agent"
    user_accounts ||--o{ conversations : "assigned_agent"
    user_accounts ||--o{ conversation_assignments : "assigned_to"
    user_accounts ||--o{ facebook_posts : "attributed_agent"
    user_accounts ||--o{ commission_agreements : "agent"
    user_accounts ||--o{ outbound_jobs : "account_or_agent"
    user_accounts ||--o{ system_events : "agent"
    user_accounts ||--o{ sync_checkpoints : "agent"
    user_accounts ||--o{ property_inquiries : "agent"
    user_accounts ||--o{ client_conflicts : "contacting_agent"
    user_accounts ||--o{ viewings : "agent_or_creator"

    central_properties ||--o{ property_access : "grants"
    central_properties ||--o{ property_media : "has_media"
    central_properties ||--o{ inventory_entries : "linked_by"
    central_properties ||--o{ leads : "referenced_by"
    central_properties ||--o{ commission_agreements : "for_property"
    central_properties ||--o{ viewings : "viewed_in"

    inventories ||--o{ inventory_entries : "contains"
    announcements ||--o{ announcement_recipients : "delivered_to"

    whatsapp_phone_numbers ||--o{ conversations : "hosts"
    whatsapp_phone_numbers ||--o{ whatsapp_lid_mappings : "lid_map"
    whatsapp_phone_numbers ||--o{ evolution_webhook_events : "line"
    whatsapp_phone_numbers ||--o{ system_events : "line"
    whatsapp_phone_numbers ||--o| sync_checkpoints : "checkpoint"
    whatsapp_phone_numbers ||--o{ property_inquiries : "line"

    client_contacts ||--o{ conversations : "participates"
    client_contacts ||--o{ leads : "source_of"
    client_contacts ||--o{ customer_requirements : "has_waitlist"
    client_contacts ||--o{ outbound_jobs : "target"
    client_contacts ||--o{ property_inquiries : "inquired"
    client_contacts ||--o{ client_conflicts : "conflicted"
    client_contacts ||--o{ viewings : "attends"

    customer_requirements ||--o{ requirement_changes : "audit_history"

    conversations ||--o{ conversation_assignments : "history"
    conversations ||--o{ messages : "contains"
    conversations ||--o{ leads : "origin"
    conversations ||--o{ ai_response_decisions : "decisions"
    conversations ||--o{ outbound_jobs : "queued_for"
    conversations ||--o{ property_inquiries : "inquiries"

    messages ||--o{ message_media : "attachments"
    messages ||--o| ai_processing_runs : "processed_by"
    messages ||--o{ ai_response_decisions : "sent_message"
    messages ||--o{ outbound_jobs : "dispatched_by"
    messages ||--o{ property_inquiries : "trigger_or_reply"

    ai_processing_runs ||--o| ai_response_decisions : "produces"

    message_media ||--o{ media_jobs : "scheduled_jobs"
    message_media ||--o{ media_pending_deletions : "deferred_deletes"

    user_accounts {
        bigint id PK
        string account_code UK
        string username
        string role
        string status
        int session_version
    }
    central_properties {
        bigint id PK
        string code UK
        string status
        string title
        string city
        string property_type
        string transaction
        numeric price
        text ad
    }
    client_contacts {
        bigint id PK
        string phone UK
        string name
        bigint primary_agent_id FK
    }
    conversations {
        bigint id PK
        bigint contact_id FK
        bigint number_id FK
        bigint assigned_account_id FK
        bool counts_for_analytics
    }
    messages {
        bigint id PK
        bigint conversation_id FK
        string direction
        string provider_message_id
        string status
        bool counts_for_analytics
    }
    outbound_jobs {
        uuid id PK
        string session
        bigint contact_id FK
        string state
        string provider_message_id UK
    }
    property_inquiries {
        bigint id PK
        bigint contact_id FK
        bigint conversation_id FK
        string property_code
        bool is_replied
    }
    viewings {
        bigint id PK
        bigint client_id FK
        bigint agent_id FK
        bigint property_id FK
        timestamptz scheduled_at
        string status
    }
    activity_events {
        bigint id PK
        bigint account_id FK
        string type
        string property_code
        jsonb meta
    }
```

> Standalone/unlinked CRM tables (no FKs): `id_counters`, `application_settings`, `audit_log`, `property_id_reservations`, `custom_field_definitions`, `property_changes`, `maintenance_runs`, `link_preview_cache`, `message_status_events`, `app_secrets`, `outbound_session_leases`.

#### WhatsApp Gateway Database ER Diagram (`crm_mirror` — 4 Tables)

```mermaid
erDiagram
    agent_instances ||--o{ mirrored_chats : "has_chats"
    agent_instances ||--o{ mirrored_messages : "has_messages"
    agent_instances ||--o{ sync_diagnostic_logs : "logs"
    mirrored_chats ||--o{ mirrored_messages : "contains"

    agent_instances {
        int id PK
        string agent_id
        string instance_name UK
        string socket_status
        int reconnect_attempts
    }
    mirrored_chats {
        int id PK
        int instance_id FK
        string remote_jid
        int unread_count
        timestamptz last_message_at
    }
    mirrored_messages {
        int id PK
        int instance_id FK
        int chat_id FK
        string wa_message_id
        string sender_role
        string media_status
        string sync_source
    }
    sync_diagnostic_logs {
        int id PK
        int instance_id FK
        string event_type
        string severity
    }
```

### 4.4 Sequence Diagrams for Major Flows

#### 4.4.1 Authentication, CSRF & Session Validation

```mermaid
sequenceDiagram
    actor User
    participant SPA as Frontend SPA (api.js)
    participant AuthMW as Flask Middleware (auth.py)
    participant AuthRoute as routes/auth.py
    participant Services as services.py
    participant DB as PostgreSQL

    User->>SPA: Open App
    SPA->>AuthRoute: GET /api/auth/me
    AuthRoute->>AuthMW: current_user() + csrf_token()
    AuthRoute-->>SPA: 200 {authenticated: false, csrf, app_name}

    User->>SPA: Submit username & password
    SPA->>AuthMW: POST /api/auth/login (Header: X-CSRF-Token)
    AuthMW->>AuthMW: hmac.compare_digest(header, session["csrf"])
    AuthMW->>AuthRoute: login() (IP rate-limit check)
    AuthRoute->>Services: authenticate(username, password)
    Services->>DB: SELECT user_accounts (live, case-insensitive)
    Services->>Services: check_password_hash (timing-safe dummy fallback)
    Services->>DB: Check lockout (agents/dev) + INSERT audit_log + UPDATE last_login_at
    Services-->>AuthRoute: UserAccount
    AuthRoute->>AuthMW: login_user(u) (clears session, sets uid, sv, new csrf)
    AuthRoute-->>SPA: 200 {csrf, user}
    Note over SPA,DB: Every subsequent request reloads UserAccount and verifies status=='active' and session['sv']==u.session_version
```

#### 4.4.2 Central Property Create, Publish & Permitted Agent Edit

```mermaid
sequenceDiagram
    actor Owner
    actor Agent
    participant PropRoute as routes/properties.py
    participant PropSvc as properties.py
    participant Feas as InventoryStatsService
    participant DB as PostgreSQL

    Owner->>PropRoute: POST /api/properties {title, city, price, ad?, inventory_codes?}
    PropRoute->>PropSvc: create_property(owner, data)
    PropSvc->>DB: allocate_id("prop:AAA") + INSERT property_id_reservations
    PropSvc->>DB: INSERT central_properties (including Property Ad; published if complete, else draft/is_incomplete)
    opt inventory.manage_entries permission and inventory_codes supplied
        PropSvc->>DB: Link property to selected sub-inventories
    end
    PropSvc->>DB: Match published/available property against active client requirements
    PropSvc->>DB: Insert waitlist.fulfilled ActivityEvent with client, property, and ad metadata
    PropSvc->>DB: INSERT audit_log
    PropSvc->>Feas: invalidate()
    PropSvc-->>PropRoute: CentralProperty
    PropRoute-->>Owner: 201 {property}

    Owner->>PropRoute: PUT /api/properties/{code}/access {accounts: [A002], editable: ["price"]}
    PropRoute->>PropSvc: set_access(owner, p, ["A002"], editable=["price"])
    PropSvc->>DB: Upsert property_access + emit ActivityEvent to A002
    PropSvc->>Feas: invalidate()
    PropRoute-->>Owner: 200 {property}

    Agent->>PropRoute: PATCH /api/properties/{code} {price: 5200000}
    PropRoute->>PropSvc: update_property -> agent_edit_central(agent, p, data)
    PropSvc->>DB: Verify property.edit_permitted & "price" in editable_fields
    PropSvc->>DB: UPDATE central_properties + INSERT property_changes (from/to diff) + INSERT audit_log
    PropSvc->>Feas: invalidate()
    PropRoute-->>Agent: 200 {property}
```

#### 4.4.3 Property Match -> Client Waitlist Notification -> WhatsApp Draft

```mermaid
sequenceDiagram
    participant PropUI as workspace.js
    participant PropRoute as routes/properties.py
    participant PropSvc as properties.py
    participant ClientSvc as clients_service.py
    participant DB as PostgreSQL
    participant Notif as notifications.js
    participant WA as WhatsApp inbox

    PropUI->>PropRoute: Create, update, or publish property
    PropRoute->>PropSvc: create_property / update_property / set_access
    PropSvc->>ClientSvc: evaluate_waitlist_for_property(p)
    ClientSvc->>DB: Match active customer_requirements to published, available property
    ClientSvc->>DB: Mark matching requirement fulfilled; emit waitlist.fulfilled with ad_text
    Notif->>DB: Poll activity event
    Notif-->>PropUI: Show toast with Send action
    PropUI->>WA: Open client WhatsApp with Property Ad (or generated summary) prefilled
```

#### 4.4.4 Inbound WhatsApp Message -> AI Pipeline -> Outbound Queue

```mermaid
sequenceDiagram
    participant WA as Meta Cloud / Evolution API
    participant WARoute as routes/whatsapp.py
    participant MsgSvc as messaging.py
    participant Worker as mm-worker (worker.py)
    participant AI as ai.py + search_engine.py
    participant Gemini as Google Gemini API
    participant OutQ as outbound_queue.py
    participant DB as PostgreSQL

    WA->>WARoute: POST Webhook (HMAC / x-webhook-secret)
    WARoute->>MsgSvc: ingest / handle_webhook_payload
    MsgSvc->>DB: atomic_register_or_get_contact + INSERT Message + INSERT AIProcessingRun(pending)
    WARoute-->>WA: 200 OK

    loop Every 2 seconds
        Worker->>AI: process_runs() -> claim_run() (FOR UPDATE SKIP LOCKED)
        AI->>AI: Stage 1 (interpretation) + CircuitBreaker check
        AI->>Gemini: generate_json(SYSTEM_PARSE)
        Gemini-->>AI: Parsed(intent, criteria, confidence)
        AI->>DB: Stage 2 & 3 (Feasibility -> 3-phase SQL Search)
        AI->>Gemini: Stage 4 (generate_json SYSTEM_REPLY)
        Gemini-->>AI: Reply(text, recommended_codes)
        AI->>AI: Verify numbers & codes + mid-flight human reply check
        alt Mode == auto AND safe
            AI->>MsgSvc: send_message(source="ai") -> enqueue_outbound_job
            AI->>DB: INSERT AIResponseDecision(auto_send, sent)
        else Mode == approval
            AI->>DB: INSERT AIResponseDecision(approval, pending)
        else Escalate
            AI->>DB: INSERT AIResponseDecision(escalate, pending) + emit ActivityEvent
        end

        Worker->>OutQ: process_outbound_jobs()
        OutQ->>DB: PG advisory lock + claim OutboundSessionLease + OutboundJob(processing)
        OutQ->>OutQ: check_sending_guard (caps, warmup, quiet hours, similarity, anomaly)
        OutQ->>WA: Human pacing (markRead + typing presence) -> sendText
        WA-->>OutQ: provider_message_id
        OutQ->>DB: UPDATE OutboundJob(sent) + UPDATE Message(sent/accepted) + set lease cooldown
    end
```

#### 4.4.5 Evolution API + Bright Data Facebook Post Scraping & Client Conflict Detection

```mermaid
sequenceDiagram
    participant Evo as Evolution API v2
    participant EvoInt as integrations/evolution.py
    participant MsgSvc as messaging.py
    participant ClientSvc as clients_service.py
    participant LinkAn as link_analysis.py
    participant BD as Bright Data Datasets v3
    participant DB as PostgreSQL

    Evo->>EvoInt: POST /api/whatsapp/evolution/webhook (messages.upsert w/ contextInfo FB URL)
    EvoInt->>DB: INSERT evolution_webhook_events(pending)
    EvoInt->>MsgSvc: ingest_records_for_line -> ingest_message
    MsgSvc->>ClientSvc: atomic_register_or_get_contact(phone, agent_id)
    alt Client already owned by another agent
        MsgSvc->>ClientSvc: record_conflict_and_maybe_alert()
        ClientSvc->>DB: Upsert client_conflicts + SET counts_for_analytics=FALSE + emit owner alert
    end
    MsgSvc->>LinkAn: queue_message(msg) -> INSERT link_preview_cache(pending)
    EvoInt->>DB: UPDATE evolution_webhook_events(done)

    Note over LinkAn,BD: Background mm-worker pass
    LinkAn->>DB: Claim pending Facebook URLs (SKIP LOCKED)
    LinkAn->>BD: POST /datasets/v3/scrape (token failover + 202 snapshot polling)
    BD-->>LinkAn: Post text, attachments, engagement
    LinkAn->>DB: Upsert facebook_posts + extract property_ref_id + match_agent_for_post_text
    LinkAn->>DB: UPDATE link_preview_cache(ready) + backfill_inquiries_for_url()
```

#### 4.4.6 CoreChat Stateless Copilot Query Flow

```mermaid
sequenceDiagram
    actor User
    participant Widget as corechat.js
    participant Route as routes/corechat.py
    participant Copilot as corechat/copilot.py
    participant Gemini as Google Gemini API
    participant Planner as corechat/planner.py
    participant Exec as corechat/executor.py
    participant DB as PostgreSQL

    User->>Widget: Enter Arabic/English query
    Widget->>Route: POST /api/corechat/query {query}
    Route->>Copilot: handle_stateless_query(actor, query)
    Copilot->>Copilot: fix_arabic_keyboard_typos(query)
    Copilot->>Gemini: generate_with_tools(CORECHAT_TOOLS)
    alt Gemini returns tool call
        Gemini-->>Copilot: functionCall (e.g. search_properties / run_crm_analytics)
        Copilot->>Exec: Execute RBAC-scoped SQL / analytics (auto ±15% -> ±30% price relaxation)
        Exec->>DB: Query CentralProperty / CustomerRequirement / etc.
        DB-->>Exec: Rows
    else Gemini unavailable or error
        Copilot->>Copilot: _fallback_parse_and_execute -> rule_based_interpret
        Copilot->>Planner: QueryPlanner.plan() (field allowlist, contradiction check)
        Planner-->>Copilot: PlanResult
        Copilot->>Exec: QueryExecutor.execute() / execute_analytical()
        Exec->>DB: Query DB
    end
    Copilot-->>Route: CoreChatResponse (reply_text, cards, applied_filters, summary_tiles, pills)
    Route-->>Widget: 200 JSON
```

#### 4.4.7 Viewing Scheduling & Post-Viewing Outcome Flow

```mermaid
sequenceDiagram
    actor Agent
    participant UI as viewings.js / clients.js
    participant Route as routes/clients.py
    participant ClientSvc as clients_service.py
    participant DB as PostgreSQL

    Agent->>UI: Schedule Viewing (client, property, Cairo datetime)
    UI->>Route: POST /api/viewings
    Route->>ClientSvc: create_viewing(actor, data)
    ClientSvc->>DB: Check future time + check ±60m overlap warning + INSERT viewings(scheduled)
    ClientSvc->>DB: INSERT audit_log + emit ActivityEvent
    Route-->>UI: 201 {viewing, overlap_warning}

    Note over UI: Viewing Bubble polls GET /api/viewings/bubble every 30s
    Note over UI: Once scheduled_at passes, status displays as awaiting_feedback

    Agent->>UI: Open Post-Viewing Modal & submit feedback
    UI->>Route: POST /api/viewings/{id}/outcome {action: "feedback", feedback_text}
    Route->>ClientSvc: save_viewing_outcome(actor, id, data)
    ClientSvc->>DB: UPDATE viewings SET status='done', feedback_text, feedback_at, outcome
    Route-->>UI: 200 {viewing}
```

### 4.5 State Diagrams for Lifecycle Entities

#### 4.5.1 `CentralProperty` Status Lifecycle

```mermaid
stateDiagram-v2
    [*] --> draft : Created incomplete (is_incomplete=true) or explicit draft
    [*] --> published : Created complete (default for HQ)
    draft --> published : Owner publishes / completes missing fields
    published --> unpublished : POST /api/properties/{code}/unpublish
    unpublished --> published : POST /api/properties/{code}/publish
    draft --> deleted : DELETE /api/properties/{code}
    published --> deleted : DELETE /api/properties/{code}
    unpublished --> deleted : DELETE /api/properties/{code}
    deleted --> [*] : Code stays reserved forever
```

#### 4.5.2 `AIProcessingRun` & `AIResponseDecision` Lifecycle

```mermaid
stateDiagram-v2
    [*] --> pending : Inbound text message (3s debounce)
    pending --> running : claim_run() (SKIP LOCKED)
    running --> pending : Link previews not ready (+2s) OR retryable error (exp backoff)
    running --> skipped : ai_enabled=false / no key / not first msg / already answered
    running --> done : Decision created (auto_send / approval / escalate / no_action)
    running --> failed : Non-retryable error OR attempts >= max_attempts OR crash

    state "AIResponseDecision.status" as Dec {
        [*] --> dec_pending : approval or escalate
        [*] --> dec_sent : auto_send succeeded
        [*] --> dec_dismissed : no_action
        dec_pending --> dec_processing : Approve clicked
        dec_processing --> dec_sent : Outbound send succeeded
        dec_processing --> dec_pending : Send failed
        dec_pending --> dec_dismissed : Agent dismissed OR manual reply sent
    }
```

#### 4.5.3 `OutboundJob` & `OutboundSessionLease` Lifecycle

```mermaid
stateDiagram-v2
    [*] --> queued : enqueue_outbound_job()
    [*] --> blocked : Chat anomaly or agent rate-limit at enqueue
    queued --> processing : claim_next_job_for_session() (PG advisory lock + lease)
    processing --> queued : Guard delay (quiet hours / cap) OR retryable 5xx backoff
    processing --> blocked : Guard block (anomaly / opt-out)
    processing --> sent : Provider ACK (provider_message_id stored, lease cooldown set)
    processing --> uncertain : Read timeout OR worker crash / lease expiry
    uncertain --> sent : reconcile_job() finds message in DB/webhook/Evolution
    uncertain --> queued : Confirmed absent after reconcile_window_seconds (120s)
    processing --> failed : Permanent 4xx / 401 / 403 / max_attempts / circuit open
    blocked --> queued : Manager/agent calls resume-sending (requeue_blocked=true)
```

#### 4.5.4 `MessageMedia` Optimization & `MediaJob` Lifecycle

```mermaid
stateDiagram-v2
    [*] --> Stage0 : MessageMedia stored (opt_stage=0, opt_status=queued)
    Stage0 --> Stage1 : run_initial (priority 10) - thumb, preview, optimized <=1920px, keep original
    Stage1 --> Stage2 : run_monthly (>=30d, not protected, priority 50) - <=1600px, queue original deletion
    Stage2 --> Stage3 : run_yearly (>=365d, not protected, priority 80) - <=1280px, queue stage2 deletion
    Stage1 --> Protected : PUT /api/whatsapp/media/{id}/protect {protected: true}
    Stage2 --> Protected : Protected media skips monthly/yearly downgrade
```

#### 4.5.5 `Viewing` Lifecycle

```mermaid
stateDiagram-v2
    [*] --> scheduled : POST /api/viewings (future scheduled_at)
    scheduled --> scheduled : PATCH /api/viewings/{id} (reschedule / reassign)
    scheduled --> cancelled : POST /api/viewings/{id}/cancel
    scheduled --> done : POST /api/viewings/{id}/outcome (feedback recorded)
    done --> done : Subsequent outcome/feedback updates
    cancelled --> [*] : Terminal (409 viewing_cancelled on edit/outcome)
```

### 4.6 Deployment Diagram

```mermaid
flowchart TB
    subgraph Host["Host Machine (Linux / Windows + WSL2 5GB RAM Cap)"]
        subgraph CRMRuntime["Main CRM Runtime"]
            PythonCRM["Waitress WSGI (:5000, 6 threads) + mm-worker + mm-media-worker"]
            PGMain[("PostgreSQL (mm_properties :5432)")]
            DiskMedia[("MEDIA_DIR (instance/media)")]
        end

        subgraph DockerNet["Docker Bridge Network: wa_internal (docker-compose.yml)"]
            C_PG["wa_mirror_postgres (postgres:16-alpine, 1536MB, 127.0.0.1:5433)"]
            C_Redis["wa_mirror_redis (redis:7-alpine, 384MB, 127.0.0.1:6380)"]
            C_Evo["wa_mirror_evolution (evolution-api:v2.3.8 + rc14, 2048MB, 127.0.0.1:8080)"]
            C_GW["wa_mirror_flask (Waitress, 1024MB, :5001)"]
            C_UI["wa_mirror_frontend (Nginx, 48MB, :5173)"]
        end

        WinTask["Windows Scheduled Task: 04:00 Daily restart-evolution.ps1"]
    end

    PythonCRM --> PGMain
    PythonCRM --> DiskMedia
    PythonCRM --> C_Evo
    PythonCRM --> C_Redis
    C_Evo -- "host.docker.internal:5000" --> PythonCRM
    C_Evo --> C_Redis
    C_Evo --> C_PG
    C_GW --> C_PG
    C_GW --> C_Redis
    C_GW --> C_Evo
    C_UI --> C_GW
    WinTask -.-> C_Evo
```

### 4.7 Frontend Navigation & Screen Map

```mermaid
flowchart TD
    Entry["/ (index.html -> app.js boot)"] --> AuthCheck{"GET /api/auth/me"}
    AuthCheck -- "Unauthenticated" --> Login["Login Screen"]
    AuthCheck -- "must_change_password" --> ForcePW["Force Password Change"]
    AuthCheck -- "Authenticated" --> Shell["App Shell (Desktop Sidebar / Mobile Header + Drawer)"]

    Shell --> Home["#home (Dashboard Overview)"]
    Shell --> Agents["#agents (Agents Monitoring KPIs & Table)"]
    Agents --> AgentDetail["#agents/{code} (Timeline Chart, Inquiries, Clients & Viewings)"]

    Shell --> Workspace["#workspace (HQ Inventory DataTable + Multi-Select Filters + Export)"]
    Workspace --> PropDrawer["Property Detail / Edit / Property Ad / Inventory Links / Forward / History / AI Parse / Fields Drawers"]

    Shell --> Inventories["#inventories (Sub-Inventory Cards + Delete)"]
    Inventories --> InvEntries["#inventories/{code} (Linked Entries DataTable + HQ Link Picker)"]

    Shell --> WhatsApp["#whatsapp (Inbox / Evolution QR Onboarding)"]
    WhatsApp --> WAThread["#whatsapp/{id} (Thread / Waitlist / Forward / Anomaly Modal)"]
    WhatsApp --> WAAI["#whatsapp/ai (AI Mode, Key, Pending Decisions, Run Logs)"]

    Shell --> Clients["#clients (All / Assigned-with-history / Waitlist Tabs, Owner Inbox Switcher, Conditional Conflicts, Bulk Transfer, Viewings)"]
    Clients --> ClientDetail["#clients/{id} (KPIs, Viewings, Notes, Unified Chat, Inquiries, Conflicts)"]

    Shell --> Accounts["#accounts (Owner: Team Accounts & Permissions)"]
    Shell --> Audit["#audit (Owner: Append-Only Audit Log)"]
    Shell --> Settings["#settings (Owner/Agent: Lang, Theme, PWA, WA Lines, Cost, PW)"]
    Shell --> DevSettings["#settings (Developer: 17-Section Control Panel, Media, Live Logs)"]
    Shell --> DevUpdates["#updates (Developer: Release Notes Admin)"]

    Shell -. "Global Overlay" .-> CoreChat["CoreChat Floating AI Copilot Widget"]
    Shell -. "Global Overlay" .-> ViewBubble["Floating / Docked Viewing Bubble"]
    Shell -. "Global Overlay" .-> NotifBell["Top-bar Activity Notifications Dropdown"]
```

---

## 5. Directory & File Reference

Every tracked directory and file in the repository (277 scanned files + `Project.md`; excludes `.git/`, `__pycache__/`, `.pytest_cache/`, `node_modules/`, `backups/`, `_design_backup_2026-11-21/`, `instance/`, `dist/`).

### Root Directory (`/`)
| Path | Purpose |
|---|---|
| `Project.md` | Single authoritative technical and domain documentation for the entire project. |
| `.env` | Local runtime environment overrides (gitignored; contains `DATABASE_URL`, `SECRET_KEY`, `TEST_DATABASE_URL`). |
| `.env.example` | Annotated template of all CRM, WhatsApp, Gemini, Evolution, Redis, and Bright Data environment variables. |
| `.gitignore` | Ignores `.env`, `instance/`, `__pycache__/`, `*.pyc`, `.pytest_cache/`, `backups/`, and `media/`. |
| `docker-compose.yml` | Root Docker Compose entry point (pinned `name: whatsapp_gateway`) including `./whatsapp_gateway/docker-compose.yml`. |
| `requirements.txt` | Python package dependencies for the main CRM application and pytest suite. |
| `run.py` | Main web server entry point (Waitress WSGI + logging/API tracing + auto-migrations + background worker). |
| `scraped_post.json` | Sample Bright Data Facebook post scrape JSON fixture used for reference/testing. |
| `seed_intense_data.py` | Demo seeder generating luxury Egyptian real-estate listings with procedurally rendered Pillow images. |
| `core/corebrain/corebrain.css` | Reusable, zero-dependency CoreBrain monochrome/orange neural-node SVG styles (transparent mount, logical properties, reduced motion). |
| `core/corebrain/corebrain.js` | Reusable, zero-dependency CoreBrain controller (`mount`, `run`, `track`, `pulse`, `setConnection`, flicker guard, concurrent ref-counting). |

### `app/` — Main CRM Backend Package
| Path | Purpose |
|---|---|
| `app/__init__.py` | Flask application factory (`create_app`), PostgreSQL enforcement, cookie/upload config, blueprint & CLI registration, PWA routes. |
| `app/extensions.py` | Shared Flask extension instances (`db = SQLAlchemy()`, `migrate = Migrate()`). |
| `app/models.py` | All 43 SQLAlchemy 2.0 ORM models, check constraints, unique constraints, and PostgreSQL indexes. |
| `app/errors.py` | `ApiError` exception class and centralized Flask error handlers returning uniform JSON error payloads. |
| `app/auth.py` | Session cookie management, fresh per-request user/session_version validation, CSRF middleware, CSP/security headers, and RBAC decorators. |
| `app/permissions.py` | 14-permission catalog (`CATALOG`), default vs. optional keys, developer implicit keys, and `can()`/`effective()` helpers. |
| `app/services.py` | Core account CRUD, authentication with timing-safe hashing & lockout, atomic ID allocation, settings, audit logging with secret redaction, and startup bootstrap. |
| `app/cli.py` | Flask CLI commands: `init-owner`, `create-developer`, `reset-owner-password`, `check-config`, `backup`, `restore`, `rebuild-agent-analytics`, `backfill-assigned-reach`. |
| `app/ops.py` | Installation health checks (`config_report`) and checksum-verified PostgreSQL + media + secret-key `backup()` / `restore()`. |
| `app/secrets_store.py` | Fernet (PBKDF2-HMAC-SHA256 + legacy SHA-256 fallback) encryption/decryption of UI-entered secrets in `app_secrets`. |
| `app/log_buffer.py` | Thread-safe in-memory 1,000-line ring buffer capturing `mm.*` logger output for Developer Settings live logs. |
| `app/api_trace.py` | Monkey-patches `requests.Session.send` to log outgoing HTTP requests (service, method, path, status, ms) without secrets. |
| `app/worker.py` | Two-thread background daemon (`mm-worker` for messaging/AI/outbound/Evolution sync; `mm-media-worker` for image optimization/maintenance). |
| `app/properties.py` | HQ Inventory CRUD, Property Ad serialization/fallback, multi-value filters, access grants, permitted edits, property-to-inventory linking, core/custom field definitions, property/field media, XLSX export, change history, AI post parsing, and waitlist-match hooks. |
| `app/clients_service.py` | Egyptian phone/LID normalization, atomic client upsert, cross-agent conflict tracking, ownership transfers, all/assigned-with-history/waitlist client queries, client waitlist CRUD and property matching, WhatsApp-forward targets, unified read-only client chat, notes, and viewings (`معاينات`). |
| `app/workflow.py` | Activity feed notifications (`ActivityEvent`, including structured event metadata), tasks/notes/drafts/forwarding (`Task`), and owner/developer announcements (`Announcement`). |
| `app/leads.py` | Pure-Python URL extractor and canonical Facebook post URL normalizer. |
| `app/excel.py` | Zero-dependency in-memory OOXML `.xlsx` generator with RTL support, frozen headers, auto-filters, and XML sanitization. |
| `app/arabic_utils.py` | Arabic normalization (diacritics/alef/ta-marbuta/digits) and Egyptian real-estate dialect synonym expansion. |
| `app/agents_data.py` | Rebuildable analytical layer: `SyncCheckpoint`, `SystemEvent` (`whatsapp_down`/`scrape_failed`), 24h deduplicated `PropertyInquiry`, and Phase 5 `client_property_records` savepoint hook. |
| `app/assigned_reach.py` | Phase 5 append-only assigned-reach attribution (`record_client_property_reach`), optional `backfill_assigned_reach()`, read-only `get_assigned_reach()`, and UTF-8 BOM CSV exporter. |
| `app/agents_metrics.py` | `Africa/Cairo` DST-aware agent KPI calculator (response rate, median latency, people/day, downtime subtraction, time-series buckets, best-agent ranking, preset and custom date ranges). |
| `app/messaging.py` | WhatsApp conversation management, Meta webhook ingestion, smart read-state reconciliation, conflict/lead hooks, outbound queueing, media downloads, and deletion. |
| `app/link_analysis.py` | SSRF-safe IP-pinned HTTPS link preview fetcher, Bright Data Facebook post scraping batcher, property code extraction, and agent attribution. |
| `app/outbound_config.py` | Frozen 52-field `OutboundConfig` dataclass loading queue, lease, guard, warm-up, pacing, variation, and anomaly parameters. |
| `app/outbound_queue.py` | Persistent per-session serialized outbound WhatsApp queue with PG advisory locks, leases, anti-ban guards, human pacing, similarity variation, and crash reconciliation. |
| `app/ai.py` | WhatsApp AI auto-reply/approval/escalation orchestrator, traffic limiter, search & confidence calibration, hallucination verification, and decision serializer. |
| `app/ai_parser.py` | Pydantic schemas for 4-tier requirement extraction (`mandatory`/`flexible`/`assumed`/`unknown`), Egyptian location map, and rule-based Arabic fallback parser. |
| `app/ai_pending.py` | AI pipeline stage progress/ETA tracker, distributed `AICircuitBreaker`, exponential retry backoff, and exception classifier. |
| `app/ai_presenter.py` | Client-safe property sanitizer and Gemini presentation reply generator with honest relaxation disclosure. |
| `app/search_engine.py` | 3-phase progressive SQL property search engine, tier-ranked budget SQL, two-step hydration, and reference-listing similarity planner. |
| `app/search_feasibility.py` | Thread-safe 300s cached `InventoryStatsService` and pre-search feasibility/boundary elimination with SQL `EXISTS`. |
| `app/media_store.py` | Pure filesystem/Pillow layer: path-traversal-safe resolution, EXIF stripping, multi-format (`avif`/`webp`/`jpeg`/`png`) encoding, and variant verification. |
| `app/media_lifecycle.py` | 3-stage image optimization lifecycle (initial, 30-day monthly, 365-day yearly), pending deletion queue, CPU/RAM pressure throttling, and storage stats. |
| `app/media_maintenance.py` | Single-concurrency persistent maintenance runner (`monthly`, `yearly`, `full`, `optimize`, `retry_deletions`, `clean_pfps`, `clean_temp`, `integrity`) with dry-run & heartbeats. |

### `app/corechat/` — Internal AI Copilot Package
| Path | Purpose |
|---|---|
| `app/corechat/__init__.py` | Package facade re-exporting CoreChat schemas, planner, interpreter, executor, copilot, catalog, and geo helpers. |
| `app/corechat/schema.py` | Pydantic v2 contracts (`CoreChatDomain`, `TypedFilter`, `ResultCard`, `CoreChatAIProposal` v2.0, `CoreChatResponse` v3.0). |
| `app/corechat/catalog.py` | Authoritative 6-domain CRM analytical schema catalog (`properties`, `demand`, `contacts`, `agents`, `messages`, `tasks`). |
| `app/corechat/geo.py` | Strict Egyptian geographic hierarchy (27 governorates, 74 canonical localities) and property location resolvers. |
| `app/corechat/planner.py` | Deterministic query validator: field/operator allowlists, cross-domain hard-stops, filter diffing, and range contradiction detection. |
| `app/corechat/interpreter.py` | Gemini JSON-mode query interpreter (v2.0) with comprehensive deterministic Arabic/English rule-based fallback. |
| `app/corechat/executor.py` | Executes planned searches and 8 analytical operations (`count`, `avg`, `max`, `group_by`, `distribution`, `unmet_demand`, `percentage`, etc.) with RBAC scoping. |
| `app/corechat/copilot.py` | Stateless conversational copilot (v3.0) with Gemini tool calling, QWERTY-to-Arabic typo correction, smart ±15%/±30% relaxation, and offline fallback. |

### `app/integrations/` — Third-Party API Clients
| Path | Purpose |
|---|---|
| `app/integrations/__init__.py` | Empty package marker. |
| `app/integrations/gemini.py` | Google Gemini `v1beta` REST client (model discovery, JSON generation, tool calling, plain text, key health check). |
| `app/integrations/whatsapp.py` | Meta WhatsApp Business Cloud API client (HMAC verification, message send, media fetch/download, WABA subscription checks). |
| `app/integrations/evolution.py` | Evolution API v2 (Baileys) integration: provisioning, QR pairing, passive mirroring, auto-sleep, sudden-break recovery, durable webhook ledger, media/avatar sync. |
| `app/integrations/brightdata.py` | Bright Data Datasets v3 Facebook post batch scraper with async `202` snapshot polling and multi-token failover/cooldowns. |

### `app/routes/` — Flask HTTP Blueprints
| Path | Purpose |
|---|---|
| `app/routes/__init__.py` | Empty package marker. |
| `app/routes/accounts.py` | `/api/accounts/*` — Team account CRUD, permission catalog, password reset, enable/disable, soft-delete. |
| `app/routes/admin.py` | `/api/audit` and `/api/settings` — Audit log listing with Cairo date filters and app/automation settings. |
| `app/routes/agents.py` | `/api/agents/*` — Agents monitoring overview and per-agent detail analytics. |
| `app/routes/ai.py` | `/api/ai/*` — AI status, Gemini key CRUD/check, auto/approval mode, pending decision review/approve/dismiss, run logs. |
| `app/routes/auth.py` | `/api/auth/*` — Session bootstrap (`me`), IP-rate-limited `login`, `language`, `logout`, and `owner-password`. |
| `app/routes/clients.py` | `/api/clients/*`, `/api/conflicts/*`, `/api/viewings/*` — Client tabs and inbox selection, forward targets, waitlists, avatars, unified chat, notes, transfers, conflicts, viewings, and viewing bubble. |
| `app/routes/corechat.py` | `/api/corechat/*` — CoreChat greeting and stateless query endpoint. |
| `app/routes/dashboard.py` | `/api/dashboard` and `/api/dashboard/whatsapp-monitoring` — Role-scoped dashboard overview and owner WA monitoring. |
| `app/routes/developer.py` | `/api/dev/*` — Developer control panel: provider, Evolution, Bright Data, auth/AI limits, prompts, announcements, WA lines, default perms, simulator. |
| `app/routes/media_admin.py` | `/api/dev/media/*`, `/api/dev/logs*`, `/api/whatsapp/media/<id>/thumb|protect` — Media maintenance, live logs, thumbnails, and protection toggle. |
| `app/routes/properties.py` | `/api/properties/*`, `/api/media/*`, `/api/fields/*`, `/api/inventories/*`, `/api/entries/*` — Property Ads, multi-value filters, property-to-inventory assignment, properties, export, AI parse, media, fields, and sub-inventories. |
| `app/routes/updates.py` | `/api/updates/*` — Release notes / product updates CRUD. |
| `app/routes/whatsapp.py` | `/api/whatsapp/*` — Meta & Evolution webhooks, conversations, messages, forwarding, waitlist, avatars, media, numbers, usage, diagnostics, my-line, FB posts, resume. |
| `app/routes/work.py` | `/api/activity/*`, `/api/tasks/*`, `/api/announcements/*` — Activity notifications, tasks/notes, and announcements. |

### `app/templates/` & `app/static/` — CRM Frontend SPA & PWA
| Path | Purpose |
|---|---|
| `app/templates/index.html` | Single-page app HTML shell with pre-paint theme FOUC-prevention script, Google Fonts, CSS cascade, and ESM bootstrap. |
| `app/static/manifest.webmanifest` | PWA manifest (`standalone`, Arabic RTL default, `#08090A` theme, 3 app icons). |
| `app/static/sw.js` | Service Worker (`v53`) implementing network-first shell/API caching, cache-first fonts, offline 503 fallback, and cache-clear messaging. |
| `app/static/css/app.css` | Core dark/light design tokens, desktop layout, tables, drawers, WhatsApp, agents, clients, viewings, and CoreChat styles. |
| `app/static/css/media.css` | WhatsApp message bubble styling, audio waveform player, video player, and full-screen attachment viewer styles. |
| `app/static/css/brand.css` | CoreCRM brand accents, inline SVG mark/logo theme overrides, and shell/login surface refinements. |
| `app/static/css/mobile.css` | Mobile-first responsive shell (`<=1023px`), overlays, BottomSheet, Drawer, DataTable mobile cards, mobile WA, and mobile Settings. |
| `app/static/data/egypt-locations.json` | 322 KB structured Egyptian location dataset (27 governorates, 366 districts, areas in EN & AR). |
| `app/static/img/icon-192.png` | 192×192 PWA app icon. |
| `app/static/img/icon-512.png` | 512×512 PWA app icon. |
| `app/static/img/icon-maskable-512.png` | 512×512 maskable PWA icon for Android adaptive launchers. |
| `app/static/img/logo-full.png` | Raster full horizontal CoreCRM logo. |
| `app/static/img/logo-full.svg` | Vector full horizontal CoreCRM logo. |
| `app/static/img/logo-mark.png` | Raster square CoreCRM brand mark. |
| `app/static/img/logo-mark.svg` | Vector square CoreCRM brand mark. |
| `app/static/img/logo.png` | Legacy/primary raster logo asset. |
| `app/static/js/app.js` | SPA entry point: auth bootstrap, role-based shell & route dispatcher, login, force-password-change, and `#home`. |
| `app/static/js/api.js` | CSRF-aware `fetch`/XHR HTTP client, `mm:data-mutated` emitter, formatting, drawers, dialogs, and form error helpers. |
| `app/static/js/routing.js` | Hash URL parser/builder (`#<route>/<param>?<query>`) and persistent per-route query memory in `localStorage`. |
| `app/static/js/theme.js` | System/dark/light theme controller with smooth transitions and `matchMedia` subscription. |
| `app/static/js/pwa.js` | Service Worker registration, update toast/reload prompt, offline cache clearing, and PWA install control (incl. iOS guide). |
| `app/static/js/i18n.js` | Bilingual (`en`/`ar`) translation engine (`t()`, `translateText()`) and live RTL `MutationObserver`. |
| `app/static/js/notifications.js` | Incoming-message and waitlist-match notifications (toast stack with Send action, Service Worker system alerts, title/app badges, Web Audio chime, per-chat mute, BroadcastChannel sync, Settings UI). |
| `app/static/js/ar_dict.js` | Exact-match (~1,100+ phrases) and regex-pattern English-to-Arabic translation dictionary. |
| `app/static/js/ui.js` | Custom `<select>` auto-upgrader (desktop menu / mobile BottomSheet), floating context menus, link/boolean/description renderers. |
| `app/static/js/filters.js` | Reusable filter bar (`text`, `select`, multi-select dropdowns, multi-pills, `combo`, `range`, `daterange`, `bool`), cascading Egypt location selectors, URL filter state, and chip bar. |
| `app/static/js/media.js` | Classic script (`window.MMMedia`) rendering WhatsApp media bubbles, waveform audio, link/FB previews, reactions, dehydration, and lightbox viewer. |
| `app/static/js/agents.js` | `#agents` overview and `#agents/<code>` detail view with 10s live sync, four preset range buttons plus the shared custom Cairo DateRangePicker, timeline chart, and inquiry table. |
| `app/static/js/workspace.js` | `#workspace` HQ Inventory and `#inventories` sub-inventories: DataTables, multi-value filters, inventory deletion, Property Ad editor, optional inventory assignment, property detail inventory links, WhatsApp Forward action, media uploads, AI parser, Excel export, and fields manager. |
| `app/static/js/whatsapp.js` | `#whatsapp` dual desktop/mobile inbox, Evolution QR onboarding, waitlist popover, forwarding, anomaly modal, and `#whatsapp/ai` tab. |
| `app/static/js/clients.js` | `#clients` All / Assigned Clients (with chat history) / Waitlist Clients tabs, owner inbox switcher, conflicts panel shown only when open conflicts exist, waitlist fulfillment status and Send action, bulk transfer modal, and `#clients/<id>` profile with waitlists, notes, viewings, and unified chat. |
| `app/static/js/viewings.js` | Viewing create/edit modals, extensible post-viewing outcome registry, and persistent floating/dockable Viewing Bubble. |
| `app/static/js/accounts.js` | `#accounts` owner-only team management DataTable, permission editor, password reset, and saved agent password reveal. |
| `app/static/js/admin.js` | `#audit` owner-only cursor-paginated audit log viewer with area, actor, and Cairo date filters. |
| `app/static/js/settings.js` | `#settings` desktop settings page (delegates mobile to `SettingsPage.js`) and dual Evolution/Meta WhatsApp setup wizard (`openWizard`). |
| `app/static/js/cost.js` | Meta Cloud API WhatsApp USD usage/cost breakdown card (hidden for Evolution provider). |
| `app/static/js/developer.js` | Developer `#settings` 17-section control panel (providers, Bright Data tokens, AI prompts/simulator, limits, default perms, accounts). |
| `app/static/js/devmedia.js` | Developer media storage analytics, dry-run/live maintenance triggers, failed job retry, and lifecycle settings. |
| `app/static/js/devlog.js` | Developer live in-memory server log viewer polling `/api/dev/logs` every 1.5s. |
| `app/static/js/updates.js` | Developer `#updates` release-notes admin (plus legacy unmounted pinned-update helpers). |
| `app/static/js/work.js` | Top-bar notifications bell dropdown (`mountNotifications`), plus legacy unmounted `renderTasks`/`renderAnnouncements`. |
| `app/static/js/corechat.js` | Floating CoreChat AI Copilot widget with tool-result cards, analytics tiles, starter chips, and overlap-avoiding edge docking. |

### `app/static/js/components/` — Vanilla DOM UI Component Library (32 files)
| Path | Purpose |
|---|---|
| `app/static/js/components/index.js` | Barrel re-exporting 26 core UI components and utilities. |
| `app/static/js/components/state.js` | Responsive viewport observers (`isMobileViewport`, `isDesktopTableViewport`), `isRtlDir()`, and unused `createStore`. |
| `app/static/js/components/icons.js` | 24×24 SVG icon registry (~46 icons) with RTL flip support. |
| `app/static/js/components/logo.js` | Inline CoreCRM SVG mark and full logo renderers. |
| `app/static/js/components/Overlay.js` | Accessible modal/overlay base with ref-counted scroll lock, focus trap, Esc/backdrop close, and touch/pointer swipe dismissal. |
| `app/static/js/components/BottomSheet.js` | Mobile swipe-down bottom sheet built on `Overlay`. |
| `app/static/js/components/Drawer.js` | Side drawer (RTL-aware swipe direction) built on `Overlay`. |
| `app/static/js/components/ConfirmSheet.js` | Promise-based confirmation dialog built on `BottomSheet`. |
| `app/static/js/components/Button.js` | Primary/ghost/destructive buttons and accessible icon buttons with `>=44×44` touch targets. |
| `app/static/js/components/Input.js` | Standard input, clearable search input, and auto-growing submit-on-Enter textarea primitives. |
| `app/static/js/components/Avatar.js` | Lazy-loaded avatar with initials fallback and deterministic 6-color palette. |
| `app/static/js/components/Badge.js` | Unread count badge and semantic status pills (`neutral`/`success`/`warning`/`danger`). |
| `app/static/js/components/ListRow.js` | Mobile list item row supporting 480ms long-press and context-menu callbacks. |
| `app/static/js/components/Switch.js` | Accessible ARIA switch toggle component (currently unused). |
| `app/static/js/components/SegmentedControl.js` | Accessible `tablist`/`tab` segmented pill control. |
| `app/static/js/components/PageHeader.js` | Sticky 56px mobile header (`main` and `detail` variants with avatar/back/more actions). |
| `app/static/js/components/Skeleton.js` | Loading shimmer block, row, and list placeholders. |
| `app/static/js/components/EmptyState.js` | Centered empty-state display with icon, message, and optional CTA. |
| `app/static/js/components/ErrorState.js` | Accessible `role="alert"` error banner with retry button. |
| `app/static/js/components/Toast.js` | Single-host `#toast` notification manager with optional action button and persistence. |
| `app/static/js/components/OfflineBanner.js` | Network `offline`/`online` status banner with queued-message counter. |
| `app/static/js/components/PullToRefresh.js` | Transform-only pull-to-refresh gesture handler for mobile scroll containers. |
| `app/static/js/components/AppearanceControl.js` | Live-synced System/Dark/Light theme selector and Language switcher controls. |
| `app/static/js/components/DataTableState.js` | Headless state engine for DataTables (debounced search, filters, sorting, pagination, column order/visibility, bulk selection). |
| `app/static/js/components/DataTable.js` | Responsive dual-renderer DataTable (`>=768px` semantic `<table>` with DnD columns; `<768px` `ListRow` cards + infinite scroll). |
| `app/static/js/components/DateRangePicker.js` | Floating Saturday-first calendar popover with `Africa/Cairo` date presets and hover range preview. |
| `app/static/js/components/MediaUploadFlow.js` | 3-step media dropzone/paste queue with validation, circular SVG upload progress rings, cancel, and retry. |
| `app/static/js/components/AgentTimelineChart.js` | Zero-dependency SVG timeline chart (`Incoming` vs `Agent replies` + 3rd straight-line `assigned_people` series counting unique people who interacted with the agent's assigned properties by property ID, with visible points, outage/scrape-failure hatched bands, and interactive crosshair). |
| `app/static/js/components/AssignedReachSection.js` | Phase 5 display-only "Assigned reach" (`وصول العقارات المسندة`) straight-line SVG chart (By time / By category, 6 lines + Total, `-u-nu-latn`), sortable property breakdown table, expandable paginated records list, and owner/`properties.assign` CSV export button. |
| `app/static/js/components/ClientList.js` | Mobile WhatsApp master conversation list with pull-to-refresh, filters, infinite scroll, and status badges. |
| `app/static/js/components/MessageBubble.js` | Mobile chat bubble wrapper with consecutive grouping, optimistic retry, and long-press actions. |
| `app/static/js/components/ChatView.js` | Lazy-loaded mobile WhatsApp thread view with sticky composer, offline queue, waitlist/assign sheets, and `wa.me` FAB. |
| `app/static/js/components/SettingsPage.js` | Lazy-loaded mobile Settings page (`<=1023px`) with appearance, language, PWA install, WA lines, password, and sign-out. |

### `desktop/`, `infra/`, `scripts/`, `migrations/`, `skills/`
| Path | Purpose |
|---|---|
| `desktop/main.py` | PyWebView desktop launcher running in-process Waitress + Worker (with `--check` diagnostic mode and browser fallback). |
| `infra/windows/.wslconfig` | WSL2 memory cap (`5GB` RAM, `2GB` swap, gradual reclaim) for 8 GB Windows hosts. |
| `infra/windows/apply-wsl-limits.ps1` | Installs `.wslconfig` into `%USERPROFILE%` with timestamped backup. |
| `infra/windows/restart-evolution.ps1` | Daily Docker restart script for `evolution-api` / `wa_mirror_evolution` to defragment V8 heap. |
| `infra/windows/register-scheduled-task.ps1` | Registers 04:00 AM daily Windows Scheduled Task `EvolutionAPI-Daily-V8-Heap-Reset`. |
| `scripts/seed_full_year_demo.py` | Destructive 1-year realistic CRM dataset generator (~235k+ messages, 500 clients, 120 properties, inquiries, outages) in Cairo time. |
| `scripts/seed_assignments_and_reach_demo.py` | Idempotent fake-data seeder for Phases 1–5 (8 published bilingual properties, 4 assignment batches/categories across agents, and multi-day `client_property_records` including assigned & unassigned rows). |
| `scripts/merge_split_lid_conversations.py` | One-off reconciliation script (`--dry-run`, `--line-id`, `--no-evolution-api`) discovering deterministic per-line LID -> phone pairs and merging split `lid:` conversations into their canonical phone conversations. |
| `migrations/alembic.ini` | Alembic configuration file. |
| `migrations/env.py` | Flask-Migrate Alembic environment binding to SQLAlchemy metadata. |
| `migrations/README` | Standard Alembic generated README template. |
| `migrations/script.py.mako` | Alembic migration file template. |
| `migrations/versions/c3d93702cf48_initial_schema.py` | Rev 1: `user_accounts`, `id_counters`, `application_settings`, `audit_log` + immutability trigger. |
| `migrations/versions/64ac9dda3345_phases_2_5_schema.py` | Rev 2: Core CRM, property, inventory, task, announcement, WhatsApp, lead, commission, and AI tables (17 tables). |
| `migrations/versions/a63798978649_developer_role_ai_workflow_inventory_.py` | Rev 3: `developer` role, `app_secrets`, AI decision metadata, and `inventory_entries.custom`. |
| `migrations/versions/981ab34b9c46_per_agent_whatsapp_lines.py` | Rev 4: Per-agent dedicated WhatsApp lines (`agent_id`, `verified_at`, nullable `phone_number_id`). |
| `migrations/versions/b7c1d2e3f4a5_inventory_color.py` | Rev 5: `inventories.color` hex identity color. |
| `migrations/versions/c8d2e3f4a5b6_private_fields_and_property_changes.py` | Rev 6: `custom_field_definitions.private` and `property_changes` table. |
| `migrations/versions/d9e3f4a5b6c7_notes_and_task_forwarding.py` | Rev 7: `tasks.kind` and `tasks.forward_history`. |
| `migrations/versions/e0f4a5b6c7d8_drafts_source_filters.py` | Rev 8: Draft flags/targets on properties, tasks, announcements, and `central_properties.source`. |
| `migrations/versions/f1a2b3c4d5e6_whatsapp_link_previews.py` | Rev 9: `link_preview_cache` table. |
| `migrations/versions/g1b2c3d4e5f6_property_transaction.py` | Rev 10: `central_properties.transaction` (`sale`/`rent`). |
| `migrations/versions/h2c3d4e5f6a7_claim_ai_approvals.py` | Rev 11: Adds `processing` state to `ai_response_decisions.status`. |
| `migrations/versions/i3d4e5f6a7b8_announcement_recipient_clear.py` | Rev 12: `announcement_recipients.cleared_at`. |
| `migrations/versions/j4e5f6a7b8c9_media_lifecycle.py` | Rev 13: 18 lifecycle columns on `message_media` + `media_jobs`, `media_pending_deletions`, `maintenance_runs`. |
| `migrations/versions/k5f6a7b8c9d0_search_engine_optimization.py` | Rev 14: AI stage tracking columns + 10 search/access composite & partial indexes. |
| `migrations/versions/l6g7h8i9j0k1_customer_requirements.py` | Rev 15: `customer_requirements` and `requirement_changes` tables. |
| `migrations/versions/m7h8i9j0k1l2_property_commercial_terms_and_waitlist.py` | Rev 16: Property commercial terms (`price_per_meter`, `down_payment`, `installments_years`, `delivery_year`) & waitlist `address`. |
| `migrations/versions/n8i9j0k1l2m3_evolution_forever_storage.py` | Rev 17: Per-conversation `provider_message_id` uniqueness + `evolution_webhook_events` ledger. |
| `migrations/versions/p9j0k1l2m3n4_facebook_posts_and_client_agent_binding.py` | Rev 18: `facebook_posts` table + `client_contacts.{primary_agent_id, agent_connected_at, connection_source}`. |
| `migrations/versions/q0k1l2m3n4p5_outbound_jobs_queue.py` | Rev 19: `outbound_session_leases` and `outbound_jobs` queue tables. |
| `migrations/versions/r1l2m3n4p5q6_client_contact_avatars.py` | Rev 20: Contact avatar metadata columns on `client_contacts`. |
| `migrations/versions/s2m3n4p5q6r7_agents_analytics_data_layer.py` | Rev 21: `system_events`, `sync_checkpoints`, `property_inquiries`, and `link_preview_cache` retry columns. |
| `migrations/versions/t3n4p5q6r7s8_clients_conflicts_viewings.py` | Rev 22: `client_conflicts`, `viewings`, `counts_for_analytics` flags, widened phone cols, and legacy backfill. |
| `migrations/versions/u4o5q6r7s8t9_whatsapp_lid_mappings.py` | Rev 23: `whatsapp_lid_mappings` table (`(line_id, lid)` unique) for persistent per-line/per-agent LID -> phone resolution. |
- `migrations/versions/a0u1w2x3y4z5_offline_devices.py` | Rev 29: `offline_devices` table for owner offline device registry & remote wipe revocation. |
| `migrations/versions/b1c2d3e4f5g6_account_change_requests.py` | Rev 30 (HEAD): `account_change_requests` table + partial unique index `uq_pending_account_change` for developer-gated owner username/password changes. |
| `skills/unslop/*` (16 files) | Local UI design/audit agent skill (`SKILL.md`, `agents/openai.yaml`, `references/*.md`, `references/refs/*.webp`, `scripts/*.mjs`). |

### `tests/` — CRM Automated Test Suite (46 files)
| Path | Purpose |
|---|---|
| `tests/__init__.py` | Empty package marker. |
| `tests/conftest.py` | PostgreSQL test app fixture, per-test truncation, CSRF client, `FakeNetwork`, and worker fixtures. |
| `tests/helpers.py` | `FakeResp`, HMAC `sign()`, Meta webhook payload builders, and Gemini mock helper. |
| `tests/media_helpers.py` | Standalone PostgreSQL fixture and synthetic EXIF JPEG generator for media lifecycle/maintenance tests. |
| `tests/test_accounts.py` | Tests sequential account codes, username uniqueness, audit immutability, and secret redaction. |
| `tests/test_agent_lines.py` | Tests per-agent WhatsApp lines, encrypted credentials, and routing isolation. |
| `tests/test_agents_data_layer.py` | Tests sync checkpoints, `whatsapp_down`/`scrape_failed` events, 24h inquiry dedupe, and rebuilds. |
| `tests/test_agents_metrics_api.py` | Tests agents overview/detail APIs, Cairo DST ranges, latency, outages, and best-agent ranking. |
| `tests/test_ai.py` | Tests Gemini AI auto/approval/escalation pipeline, hallucinations, permissions, and traffic throttling. |
| `tests/test_audit_filters.py` | Tests `GET /api/audit` action, actor, and Cairo date filtering. |
| `tests/test_auth.py` | Tests owner bootstrap, password hashing, forced change, CSRF, lockout, and session revocation. |
| `tests/test_brightdata_evolution_links.py` | Tests Bright Data scraping, token failover, 202 polling, `FacebookPost`, and agent binding. |
| `tests/test_clients_conflicts_viewings.py` | Tests phone/LID normalization, conflicts, analytics exclusion, transfers, viewings, and client chat. |
| `tests/test_commercial_terms_and_waitlist.py` | Tests commercial terms CRUD/filters, waitlist CRUD, and AI/CoreChat integration. |
| `tests/test_property_ad_waitlist_clients_features.py` | Tests Property Ad fallback, repeated/comma-separated filters, optional multi-inventory assignment, clients tabs/inbox, waitlist fulfillment events, forward targets, and custom agent date ranges. |
| `tests/test_corechat.py` | Tests CoreChat EN/AR interpreter, planner contradictions, domain routing, and API endpoints. |
| `tests/test_corechat_analytics.py` | Tests CoreChat geo hierarchy, rankings, price stats, unmet demand, and agent/task analytics. |
| `tests/test_dashboard.py` | Tests role-scoped dashboard overview, WhatsApp monitoring, and usage endpoints. |
| `tests/test_developer.py` | Tests developer isolation, settings, AI limits/prompts, announcements, and account controls. |
| `tests/test_fields_management.py` | Tests core/custom field hiding, permanent deletion, multiselect meters, and Arabic labels. |
| `tests/test_hq_excel_export.py` | Tests XLSX export RBAC, private field redaction, filter fidelity, and SW bypass. |
| `tests/test_hq_private_history.py` | Tests `property.add_hq`, private field isolation, and `PropertyChange` audit history. |
| `tests/test_inventory_fields.py` | Tests per-inventory typed custom fields, validation, archiving, and media uploads. |
| `tests/test_inventory_restrictions.py` | Tests prohibition of standalone entries/edits and dual delete rules. |
| `tests/test_link_analysis.py` | Tests SSRF safety, trickling timeouts, property-code extraction, and viewer scoping. |
| `tests/test_media_lifecycle.py` | Tests EXIF stripping, 3-stage image compression, pending deletions, and protection. |
| `tests/test_media_maintenance.py` | Tests single-concurrency maintenance runs, dry-run, interruption recovery, and dev endpoints. |
| `tests/test_ops.py` | Tests `config_report`, PostgreSQL-only guard, backup/restore round-trip, and worker lifecycle. |
| `tests/test_outbound_queue_and_guard.py` | Tests outbound queue serialization, leases, anti-ban guards, pacing, variation, and crash reconciliation. |
| `tests/test_permissions.py` | Tests RBAC enforcement, default everyday permissions, and permission update auditing. |
| `tests/test_properties.py` | Tests central property CRUD, publishing, per-field editing, and location ranking. |
| `tests/test_property_ids.py` | Tests `AAA` reservation, canonical ID non-reuse, concurrency, and inventory isolation. |
| `tests/test_pwa.py` | Tests PWA HTML metadata, `manifest.webmanifest`, and `sw.js` headers/assets. |
| `tests/test_search_engine_feasibility.py` | Tests dead-end elimination, progressive relaxation, Arabic dialect matching, and stats caching. |
| `tests/test_ui_workspace_layout.py` | Tests static CSS/JS/SW version synchronization and workspace UI invariants. |
| `tests/test_waitlist_locations_and_inventory.py` | Tests stale counter skip and strict governorate/district waitlist validation. |
| `tests/test_whatsapp.py` | Tests Meta webhooks, HMAC verification, message/status ingestion, reactions, and routing. |
| `tests/test_whatsapp_diagnostics.py` | Tests webhook issue recording, burst deduplication, secret redaction, and WABA checks. |
| `tests/test_whatsapp_evolution.py` | Tests Evolution provider switch, QR provisioning, on-demand media, LID/newsletter handling, and logout. |
| `tests/test_whatsapp_evolution_forever.py` | Tests scoped provider IDs, history sync, edit/revoke audit, webhook replay, archival, sleep, and avatars. |
| `tests/test_whatsapp_evolution_lid_merge.py` | Tests persistent DB LID -> phone mappings, self-LID guard, device-suffixed LID ACKs, duplicate-safe split chat auto-merge, line isolation, and merge script idempotency. |
| `tests/test_work.py` | Tests tasks/notes, Cairo overdue dates, announcements, and activity read state. |
| `tests/ui/seed.py` | Seeds a pending AI approval decision for offline UI walkthrough testing. |
| `tests/ui/test_agents_chart.mjs` | Node `node:test` unit suite for `AgentTimelineChart.js`. |
| `tests/ui/test_agents_routing.mjs` | Node `node:test` unit suite for `routing.js`, `DataTableState.js`, and `i18n.js`. |
| `tests/ui/test_datatable_filtering.mjs` | Node `node:test` unit suite for `DataTable.js`, `routing.js`, and `DateRangePicker.js`. |
| `tests/ui/test_viewings_registry.mjs` | Node `node:test` unit suite for `viewings.js` post-viewing registry and Cairo time helpers. |
| `tests/ui/test_notifications.mjs` | Node `node:test` suite for incoming-message notifications, cross-tab/read-state synchronization, toast actions, and waitlist notification interactions. |
| `tests/ui/test_corebrain.mjs` | Node `node:test` suite for CoreBrain shared state and region activity. |
| `tests/ui/walkthrough.mjs` | JSDOM end-to-end Owner/Developer/Agent walkthrough against a live server on port 5056. |

### `whatsapp_gateway/` — Standalone WhatsApp Mirror Gateway Stack (39 files)
| Path | Purpose |
|---|---|
| `whatsapp_gateway/docker-compose.yml` | 5-service low-RAM Docker Compose stack (`postgres`, `redis`, `evolution-api`, `backend-router`, `frontend`) with pinned `name: whatsapp_gateway` and zero host bind mounts. |
| `whatsapp_gateway/evolution/Dockerfile` | Custom Evolution API `v2.3.8` Docker build upgrading Baileys to `7.0.0-rc14` and applying `patch-package` fixes. |
| `whatsapp_gateway/evolution/patches/baileys+7.0.0-rc14.patch` | Baileys `7.0.0-rc14` patch restoring `companion_reg_refresh` QR pairing, `link_code_companion_reg` safety, and `<status>` stanza acks. |
| `whatsapp_gateway/init-db.sql` | Reference Postgres initialization SQL creating `evolution_db` alongside `crm_mirror` (applied at Postgres container boot via entrypoint so container restarts do not depend on a host bind-mount path). |
| `whatsapp_gateway/.env` | Local gateway runtime environment variables (gitignored/secret values never documented). |
| `whatsapp_gateway/.env.example` | Template of gateway Postgres, Redis, Celery, Evolution, and Bright Data environment variables. |
| `whatsapp_gateway/.env.production` | Production gateway environment variable definitions (values never documented). |
| `whatsapp_gateway/backend/Dockerfile` | Python 3.12-slim Waitress container build for `backend-router`. |
| `whatsapp_gateway/backend/requirements.txt` | Gateway backend Python dependencies (Flask, SQLAlchemy, Celery, Redis, Waitress, `orjson`, `docker`). |
| `whatsapp_gateway/backend/app.py` | Gateway Flask factory, PG advisory-locked table init, `/health`, and 24h DB cleanup daemon thread. |
| `whatsapp_gateway/backend/config.py` | Frozen `Settings` dataclass, Redis singleton, and per-instance Auto-Sleep activity helpers. |
| `whatsapp_gateway/backend/models.py` | 4 SQLAlchemy models (`agent_instances`, `mirrored_chats`, `mirrored_messages`, `sync_diagnostic_logs`). |
| `whatsapp_gateway/backend/evolution_client.py` | REST client for Evolution API v2 instance, chat, message, media, and PFP endpoints. |
| `whatsapp_gateway/backend/instance_manager.py` | Enforces passive mirror settings, webhook subscriptions, QR refresh, restart/logout, and Redis Pub/Sub publishing. |
| `whatsapp_gateway/backend/message_parser.py` | Unwraps Baileys message containers, normalizes ACK codes, parses edits/revokes/quotes, and assigns `sender_role`. |
| `whatsapp_gateway/backend/routing_store.py` | Stateless 24h Redis `SETEX` stanza/JID routing cache and `orjson` serialization helpers. |
| `whatsapp_gateway/backend/webhook_ingestor.py` | `/api/webhooks/evolution` ingestion with `orjson`, atomic SQL upserts, Celery/Redis fallback, and on-demand media download. |
| `whatsapp_gateway/backend/gap_scanner.py` | Active gap reconciliation, deep history pagination, and cross-DB safe 14-day `evolution_db` pruner. |
| `whatsapp_gateway/backend/recovery_manager.py` | Deterministic Baileys disconnect recovery matrix (401/403/408/411/428/440/500/503/515), zombie socket watchdog, and Docker RAM rotation. |
| `whatsapp_gateway/backend/celery_app.py` | Celery 5-queue config, 9 async tasks, and 5 Beat schedules. |
| `whatsapp_gateway/backend/dev_console_api.py` | `/api/dev/*` REST + Redis SSE endpoints for the Gateway Developer Monitor UI. |
| `whatsapp_gateway/tests/test_mirror_gateway.py` | 8 pytest tests (SQLite) covering gateway provisioning, upserts, gap scan, recovery matrix, RBAC, cleanup, and sleep. |
| `whatsapp_gateway/frontend/Dockerfile` | Multi-stage Node 20 -> Nginx 1.27 Alpine container build serving on port 5173. |
| `whatsapp_gateway/frontend/.gitignore` | Ignores `node_modules`, `dist`, logs, and local env files. |
| `whatsapp_gateway/frontend/index.html` | Vite SPA HTML entry point. |
| `whatsapp_gateway/frontend/nginx.conf` | Nginx SPA `try_files` and gzip configuration on port 5173. |
| `whatsapp_gateway/frontend/package.json` | React 19, Tailwind CSS v4, Vite 5, and TypeScript 5 dependencies & scripts. |
| `whatsapp_gateway/frontend/package-lock.json` | Locked npm dependency tree. |
| `whatsapp_gateway/frontend/tsconfig.json` | TypeScript strict compiler configuration. |
| `whatsapp_gateway/frontend/vite.config.ts` | Vite React + Tailwind v4 plugin configuration. |
| `whatsapp_gateway/frontend/src/main.tsx` | React 19 root mount. |
| `whatsapp_gateway/frontend/src/App.tsx` | Root component rendering `DevMonitorPage`. |
| `whatsapp_gateway/frontend/src/index.css` | Tailwind v4 imports and dark glass spotlight utility styles. |
| `whatsapp_gateway/frontend/src/vite-env.d.ts` | Vite client ambient type definitions. |
| `whatsapp_gateway/frontend/src/lib/cn.ts` | `clsx` + `tailwind-merge` className utility. |
| `whatsapp_gateway/frontend/src/types/whatsapp.ts` | TypeScript interfaces for gateway instances, chats, messages, diagnostics, and SSE events. |
| `whatsapp_gateway/frontend/src/pages/DevMonitorPage.tsx` | 3-pane Gateway Developer Monitor UI (role switcher, line health matrix, chats, messages, SSE firehose, QR/provision modals). |
| `whatsapp_gateway/frontend/src/components/ui/index.ts` | Barrel export for gateway UI primitives. |
| `whatsapp_gateway/frontend/src/components/ui/AnimatedButton.tsx` | Animated glass/accent button component. |
| `whatsapp_gateway/frontend/src/components/ui/FloatingLabelInput.tsx` | Floating-label text input component. |
| `whatsapp_gateway/frontend/src/components/ui/GlassCard.tsx` | Frosted glass card surface container. |
| `whatsapp_gateway/frontend/src/components/ui/StatusBadge.tsx` | Socket/sync status pill badge component. |

---

## 6. Backend Reference

### 6.1 Application Core & Infrastructure (`app/`)

#### `app/__init__.py`
- `create_app(test_config=None) -> Flask`: Loads `.env` (unless `test_config`), enforces PostgreSQL `DATABASE_URL` (`_database_url` normalizes `postgres://` and `postgresql://` to `postgresql+psycopg://`; raises `RuntimeError` on SQLite), resolves or generates `instance/.secret_key` (`0600`), configures session cookies (`HttpOnly`, `SameSite=Lax`, 12h lifetime, refresh each request, `MAX_CONTENT_LENGTH=8MB` dynamically raised to `110MB` for `properties.upload_media` / `properties.upload_field_media`), initializes SQLAlchemy, Flask-Migrate, `log_buffer`, `init_auth`, error handlers, registers all 14 blueprints + CLI commands, adds `Cache-Control: no-cache` on `/static/*`, `/`, `/sw.js`, `/manifest.webmanifest`, and serves `/`, `/manifest.webmanifest`, and `/sw.js` (`Service-Worker-Allowed: /`).

#### `app/errors.py`
- `ApiError(status, code, message, fields=None)`: Domain HTTP exception.
- `register_error_handlers(app)`: Rolls back `db.session` on `ApiError` and unhandled `Exception`; converts `HTTPException` on `/api/*` paths into `{"error": {"code": ..., "message": ..., "fields"?: ...}}`.

#### `app/auth.py`
- `SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}`; `ALLOWED_DURING_PASSWORD_CHANGE = {"auth.me", "auth.logout", "auth.owner_password"}`; `CSRF_EXEMPT = {"whatsapp.shared_webhook_receive", "whatsapp.line_webhook_receive", "whatsapp.evolution_webhook_receive"}`.
- `csrf_token() -> str`: Lazily generates 32-byte URL-safe token into `session["csrf"]`.
- `current_user() -> Optional[UserAccount]`: Per-request cached in `flask.g`; fetches `UserAccount` fresh from DB, validating `status == "active"` and `session["sv"] == u.session_version` (clears session otherwise).
- `login_user(u)` / `refresh_session(u)`: Regenerates session on login to prevent fixation; updates `session["sv"]` after password change.
- Decorators: `@login_required`, `@owner_required`, `@role_required(*roles)`, `@developer_required`, `@staff_required` (`owner` or `developer`), `@permission_required(*needed)`.
- `init_auth(app)`: Registers `csrf_protect` (`before_request`, constant-time `hmac.compare_digest` on `X-CSRF-Token`) and `security_headers` (`after_request`: `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: same-origin`, strict CSP with SHA-256 hash for `index.html`'s inline theme script, `Cache-Control: no-store` on `/api/*`).

#### `app/permissions.py`
- `CATALOG` (14 dicts), `KEYS`, `OPTIONAL_KEYS` (8 keys), `DEVELOPER_IMPLICIT_KEYS = ("agents.view", "clients.manage_all")`, `DEFAULT_ENABLED`.
- `default_keys() -> list[str]`: Reads `perm_defaults` setting or falls back to `DEFAULT_ENABLED`.
- `optional_keys() -> list[str]` / `optional_catalog() -> list[dict]`.
- `can(user, perm) -> bool` / `effective(user) -> list[str]`.

#### `app/services.py`
- Constants: `DEFAULT_APP_NAME = "CoreCRM"`, `LEGACY_APP_NAMES = ("MM Properties", "Estra")`, `USERNAME_RE`, `LANGUAGE_CODES = ("en", "ar")`, `AUTH_LIMITS`, `AI_LIMITS`, `DEFAULT_AI_HOW_IT_WORKS`.
- Settings: `get_setting(key, default=None)`, `set_setting(key, value)`, `update_setting(key, default, fn)` (uses `pg_advisory_xact_lock(hashtext(:key))` + `FOR UPDATE`), `patch_account_settings(account, values=None, remove=())` (atomic JSONB `||` / `-`), `auth_limits()`, `set_auth_limits(actor, data)`, `ai_limits()`, `set_ai_limits(actor, data)`, `automation_settings()`.
- IDs & Audit: `allocate_id(scope) -> int` (atomic `INSERT ... ON CONFLICT DO UPDATE RETURNING`), `next_account_code() -> str` (`A001`..), `audit(action, actor=None, target_type=None, target_id=None, summary=None)` (recursively redacts keys containing `password`/`token`/`secret`/`hash`/`key`).
- Validation: `check_password`, `check_username`, `check_text`, `normalize_language`, `iso(dt)`.
- Accounts & Auth: `serialize(u, viewer=None)` (includes decrypted `agent_pw:<code>` for owner viewing live agents), `find_live_by_username(username)`, `create_account(actor, data)` (provisions Evolution line if active), `get_account(code, actor=None)` (hides developer from non-developers), `list_accounts(actor, status="", term="")`, `update_account(actor, u, data)`, `reset_password(actor, u, new_password)`, `set_status(actor, u, status)`, `delete_account(actor, u)` (soft-delete, wipes saved password secret, deactivates agent WhatsApp line, and tears down its Evolution instance when Evolution is active), `authenticate(username, password)` (timing-safe dummy hash, lockout for non-owners), `change_owner_password(u, current, new)`.
- Bootstrap: `bootstrap_owner() -> bool` (PG advisory lock `727001`), `create_developer(username, password)`, `startup(app)` (runs Alembic `upgrade()`, recovers expired outbound jobs, runs `bootstrap_owner()`).

#### `app/secrets_store.py`, `app/ops.py`, `app/cli.py`, `app/log_buffer.py`, `app/api_trace.py`, `app/worker.py`
- **`secrets_store.py`**: `set_secret(name, value)`, `get_secret(name)`, `has_secret(name)`, `delete_secret(name)`, `resolve(name, env_name)`. Derives primary Fernet key via `PBKDF2-HMAC-SHA256` (100k iterations, salt `mm-secrets-v2-salt`) from `MM_SECRETS_KEY` or `SECRET_KEY`, with legacy SHA-256 fallback.
- **`ops.py`**: `config_report(app) -> list[(level, item, msg)]` (checks DB, Alembic head, owner account, writable `MEDIA_DIR`, `SECRET_KEY`, `MM_COOKIE_SECURE`, WhatsApp/Evolution API connectivity when Evolution is active, Gemini config, `pg_dump`); `backup(out_dir) -> (manifest, dump_path)` (`pg_dump -Fc`, secret key `0600`, media `.tar.gz`, SHA-256 manifest); `restore(dump_path, target_url=None, media_dir=None)` (verifies all manifest checksums, runs `pg_restore --clean --if-exists --no-owner`, restores media & `.secret_key`).
- **`cli.py`**: `register_cli(app)` registers 7 Click commands (`init-owner`, `create-developer`, `reset-owner-password`, `check-config`, `backup`, `restore`, `rebuild-agent-analytics`).
- **`log_buffer.py`**: `BufferHandler(size=1000)` capturing `mm.*` logs in a lock-protected `deque`; `install()`, `handler()`, `read(after=0, limit=300, source=None, min_level=0)`, `clear()`.
- **`api_trace.py`**: `install()` / `uninstall()` wrapping `requests.Session.send` to log `mm.api` method, service (`WhatsApp`, `Gemini`, `BrightData`, `Evolution`), path, status, and duration in ms (stripping headers & query strings).
- **`worker.py`**: `Worker(app, interval=2.0)` running `mm-worker` (2s loop: `messaging.process_pending()`, plus 30s Evolution sync/replay/archival/PFP sync and 3600s pruning) and `mm-media-worker` (2s loop: `process_media_lifecycle()`); `start_worker(app)`.

---

### 6.2 Core CRM Domain Services

#### `app/properties.py` (2,593 lines)
- **Constants**: `CENTRAL = "AAA"`, `CORE` (24 field specs), `OWNER_ONLY = {"internal_notes", "ai_instructions"}`, `AGENT_BLOCKED = OWNER_ONLY | {"ai_enabled", "facebook_urls"}`, `REMOVED_CORE_FIELDS = {"source", "commission_details", "internal_notes"}`, `FIELD_TYPES` (13 custom field types), `MEDIA_LIMITS` (15 MB image / 100 MB video), `_EXPORT_MAX_ROWS = 10000`, `DEFAULT_AI_PROPERTY_PARSE_PROMPT`.
- **ID Allocation**: `new_central_code(owner)` (`<acct>-AAA-<000001>`), `new_inventory_code()` (`AAB..ZZZ`), `new_entry_code(account, inv, central_property=None)`. Every code is recorded in `property_id_reservations` and never reused.
- **Property CRUD & Access**: `create_property(actor, data)`, `update_property(actor, p, data)`, `agent_edit_central(actor, p, data)`, `delete_property(actor, p)`, `set_access(actor, p, account_codes, editable=None, publish=False)`, `unpublish(actor, p)`, `visible_to(actor, p)`, `serialize_property(p, viewer, detail=False, ...)`, `record_change(actor, p, before)`, `property_changes(actor, p, limit=50)`, `history(p)`. Invalidates `InventoryStatsService` cache on mutations.
- **Filtering & Export**: `apply_filters(q, actor, args)`, `list_properties(actor, args)`, `filter_options(actor)`, `export_properties_xlsx(actor, args)` (uses `app/excel.py`, redacts private fields, max 10,000 rows).
- **Fields & Media**: `list_core_field_defs`, `update_core_field_def`, `delete_core_field_def`, `list_field_defs`, `create_field`, `update_field`, `delete_field`, `add_media`, `remove_media`, `add_field_media`, `remove_field_media`, `sniff(head, claimed)` (magic-byte verification).
- **Sub-Inventories**: `create_inventory`, `update_inventory`, `delete_inventory`, `link_entry`, `remove_entry`, `list_entries`. (`create_standalone` and `update_entry` intentionally raise `403 forbidden`.)
- **AI Property Post Parser**: `get_ai_property_parse_prompt()`, `set_ai_property_parse_prompt(actor, content)`, `get_ai_parse_status(actor)`, `parse_property_post_with_ai(actor, data)` (calls Gemini to extract structured property fields from raw Arabic/English posts).

#### `app/clients_service.py`
- **Phone Normalization**: `normalize_client_phone(raw, *, is_lid_only=False, agent_code="", line_id=None)` normalizes Egyptian formats (`010...`, `+2010...`, `002010...`, `+20 010...`) to `201XXXXXXXXX`; isolates unresolved WhatsApp LID-only contacts per agent/line as `lid:<scope>:<id>` (stripping any `:<device>` suffix before `@lid`).
- **Atomic Registration, Conflicts & LID Contact Merging**: `atomic_register_or_get_contact(phone, name="", *, agent_id=None, source="whatsapp", connected_at=None)` (`INSERT ... ON CONFLICT DO NOTHING`); `record_conflict_and_maybe_alert(...)` (upserts `ClientConflict`, sets `counts_for_analytics=False` on conflicting conversation/messages/inquiries, emits owner/manager alert); `find_lid_contacts_for_line(line, lid_digits)` & `merge_lid_contact_into_phone(line, lid_digits, phone, *, dry_run=False)` (PG advisory-locked in-place rename or duplicate-safe `_merge_contacts()` handling `uq_msg_conv_provider_id` collisions, `MessageMedia`, `AIProcessingRun`, `AIResponseDecision`, `Lead`, `PropertyInquiry`, `OutboundJob`, `ConversationAssignment`, `CustomerRequirement`, `Viewing`, `ClientConflict`, and read-state reconciliation); `backfill_existing_contacts()`; `list_conflicts(actor, args)`; `resolve_conflict(actor, conflict_id)`.
- **Ownership & Clients**: `is_manager(user)` (`owner` or `clients.manage_all`), `transfer_client_ownership(actor, client_id, target_agent_code)`, `bulk_transfer_agent_clients(actor, from_agent_code, to_agent_code)`, `list_clients_for_user(viewer, args)`, `get_client_detail(viewer, client_id)` (restricted viewing-only view for non-owning agents with assigned viewing), `get_client_chat(viewer, client_id, *, before=None, limit=50)` (unified read-only chat with cursor pagination and agent/conflict audit markers), `update_client_notes(actor, client_id, notes)`, `get_client_avatar_file(viewer, client_id)`.
- **Viewings (`معاينات`)**: `list_viewings_for_user(viewer, args)`, `create_viewing(actor, data)` (rejects past times, flags ±60 min overlaps), `update_viewing(actor, viewing_id, data)`, `cancel_viewing(actor, viewing_id)`, `save_viewing_outcome(actor, viewing_id, data)`, `get_bubble_payload(user, now_utc=None)`, `process_morning_viewing_notifications(now_utc=None)` (fires at 08:00 `Africa/Cairo`).

#### `app/workflow.py`, `app/leads.py`, `app/excel.py`, `app/arabic_utils.py`
- **`workflow.py`**: `emit(recipients, type_, description, link=None, property_code=None, actor=None)`, `list_events`, `mark_read`; Tasks/Notes (`create_task`, `update_task`, `submit_draft`, `forward_task`, `delete_task`, `list_tasks`, `assignees`, `referenceable_properties`); Announcements (`create_announcement`, `update_announcement_draft`, `send_announcement`, `delete_announcement`, `create_dev_announcement`, `list_announcements`, `mark_announcement_read`, `clear_announcement`).
- **`leads.py`**: `extract_urls(text)` (max 10), `normalize_facebook_url(url)` (canonicalizes to `www.facebook.com`, keeps only `{story_fbid, id, fbid, v}`), `facebook_urls_in(text)`.
- **`excel.py`**: `build_xlsx_bytes(sheet_name, headers, rows, *, rtl=False, text_cols=None, centered_cols=None) -> bytes` (zero-dependency OOXML generator).
- **`arabic_utils.py`**: `normalize_arabic(text)`, `extract_keywords(text)`, `expand_synonyms(token)`, `contains_egyptian_real_estate_terms(text)`, `matches_arabic_text(pattern_words, target_text)`.

#### `app/agents_data.py` & `app/agents_metrics.py`
- **`agents_data.py`**:
  - Checkpoints: `get_or_create_checkpoint`, `mark_retrieved`, `begin_processing_batch`, `advance_processed`, `finish_processing_batch`, `mark_checkpoint_disconnect`, `mark_checkpoint_reconnect`, `recover_interrupted_checkpoints(stale_seconds=300, line_id=None)`.
  - System Events: `open_whatsapp_down`, `close_whatsapp_down`, `record_scrape_failure`, `resolve_scrape_failure`.
  - Inquiries: `resolve_message_property_ids(msg)`, `process_message_for_inquiries(msg, conv=None, line=None)` (24h dedupe + 24h reply attribution), `backfill_inquiries_for_url(url, url_hash=None)`, `rebuild_analytics_from_messages(line_id=None, reset=False)`.
- **`agents_metrics.py`**:
  - `resolve_range(range_key, anchor_date=None, now_utc=None)` (`today`, `week` starting Saturday, `month`, `6months`, `year` in `Africa/Cairo` DST-aware time), `build_buckets(range_info)`.
  - `get_agents_overview(range_key, anchor_date=None, now_utc=None)` & `get_agent_detail(account, range_key, anchor_date=None, now_utc=None)`: Computes response rate, plain elapsed median latency, people/day, availability (`full`/`partial`/`unavailable`), outage & scrape-failure bands, per-property inquiry stats, and Best Agent (`>= 10` received inquiries).

---

### 6.3 Messaging, Outbound Queue, Link Analysis & Media

#### `app/messaging.py` (1,687 lines)
- **Ingestion & Smart Read Detection**: `ingest(payload, line)` (Meta Cloud API webhook), `ingest_message(number, m, names)` (saves `Message` + `MessageMedia`, honors `already_read` provider status and native-WhatsApp `from_linked_phone` reply boundaries, queues `link_analysis`, triggers `agents_data`, debounces burst `AIProcessingRun` by 3s, checks spam anomaly, notes Facebook leads, emits notifications), `ingest_status(s, number=None)` + `apply_status(msg, status, err=None)` (monotonic `RANK`: `pending < accepted < sent < delivered < read`, plus inbound `READ`/`PLAYED` receipts via `mark_inbound_read_up_to(msg)`), `reconcile_conversation_read_state(conv)` (marks all inbound messages at or before the latest human reply as read — including same-second/out-of-order native WhatsApp `from_linked_phone` replies — recomputes `unread_count`, and clears matching `whatsapp.message` `ActivityEvent`s via `clear_whatsapp_message_events(conv_id)` / `sync_whatsapp_message_events_for_conversation(conv)`).
- **Visibility & Sending**: `conv_visible(actor, conv, owner_agent=None)`, `get_visible_conversation`, `can_send(actor, conv)`, `visible_conversations_query`, `send_message(actor, conv, text=None, template=None, source="manual", forwarded=False, *, idempotency_key=None, extra_payload=None)` (enqueues `OutboundJob` and triggers async drain), `assign(actor, conv, code)`, `delete_message`, `delete_conversation`.
- **Worker Pass**: `process_pending(limit=10)` runs `link_analysis.process_pending` -> `process_media` -> `ai.process_runs` -> `outbound_queue.process_outbound_jobs` -> `clients_service.process_morning_viewing_notifications`.

#### `app/outbound_config.py` & `app/outbound_queue.py` (2,196 lines combined)
- **`outbound_config.py`**: `OutboundConfig` (frozen dataclass with 52 parameters loaded with precedence `ApplicationSetting` -> env var -> default) and `get_config()`.
- **`outbound_queue.py`**:
  - Enqueue & Lease: `enqueue_outbound_job(...)`, `claim_next_job_for_session(session_name, worker_id=None)` (PG transaction advisory lock + `OutboundSessionLease` + `FOR UPDATE SKIP LOCKED`), `execute_claimed_job(job)`, `process_outbound_jobs(...)`, `trigger_async_drain(app_obj, session_name=None)`.
  - Anti-Ban Guards (`check_sending_guard`): Enforces 24h official / recency window, opt-out check, hourly/daily caps with 7-day linear warm-up ramp (25% -> 100%, resets after 72h idle), Cairo quiet hours, max links per message, unacked message threshold, agent rate limit, and content similarity variation (`compute_text_similarity`, `vary_reply_text`, `_try_gemini_regenerate`).
  - Human Pacing (`_execute_human_pacing`): Simulated read-receipt delay (`markMessageAsRead`) + length-proportional typing presence (`sendPresence`) + skewed inter-message cooldown.
  - Crash & Anomaly Recovery: `recover_expired_processing_jobs`, `reconcile_job`, `reconcile_uncertain_jobs`, `reconcile_from_webhook`, `detect_inbound_opt_out_or_anomaly`, `flag_chat_anomaly`, `resume_chat_anomaly`, `resume_session_on_open`, `resume_session_with_check`.

#### `app/link_analysis.py` (815 lines)
- `_PinnedHTTPSConnection` + `_public_destination(url)` + `_fetch_pinned_https(...)`: SSRF-safe public HTTPS fetcher (port 443 only, global IP check on all DNS answers, IP-pinned TLS, max 3 redirects, `BoundedSemaphore(2)`, 1 MB page / 300 KB image caps).
- `extract_urls`, `extract_property_codes` (`A\d{3,}-[A-Z]{3}-\d{6}`), `extract_property_ref_id` (`REF-\d+`), `match_agent_for_post_text`, `upsert_facebook_post`, `queue_message`, `resolve_property_reference`, `process_pending(limit=10)` (batches Facebook URLs to Bright Data with 5-attempt backoff `(60s, 180s, 600s, 1800s)`).

#### `app/media_store.py`, `app/media_lifecycle.py`, `app/media_maintenance.py`
- **`media_store.py`**: `path_of(rel)` (traversal guard), `sha256_file`, `new_name`, `delete_file`, `avif_available`, `pick_format`, `inspect`, `is_animated`, `encode_variant(src_rel, purpose, subdir, preference="auto")` (strips EXIF, normalizes orientation, profiles `thumb=320px`, `preview=1280px`, `initial=1920px`, `monthly=1600px`, `yearly=1280px`), `verify_variant`.
- **`media_lifecycle.py`**: `on_stored(m, message)`, `enqueue(media, kind, run_after=None)`, `under_pressure()` (CPU/RAM via `psutil`), `process_jobs(limit=None)` (skips priority >= 50 under pressure), `run_initial`, `run_monthly` (>=30d), `run_yearly` (>=365d), `process_deletions`, `storage_stats()`.
- **`media_maintenance.py`**: `request(kind, dry_run=False, actor_code=None, trigger="manual")` (singleton active run enforced by DB partial unique index), `recover_runs`, `process_next`, `execute(run_id)` (10 step functions with heartbeats & `stop_event` graceful interrupt), `schedule_due` (30d monthly, 365d yearly).

---

### 6.4 AI, Search Engine & CoreChat

#### `app/ai.py`, `app/ai_parser.py`, `app/ai_pending.py`, `app/ai_presenter.py`
- **`ai.py`**: `claim_run()` (prioritizes first attempts within `traffic_max_clients` / `traffic_window_seconds`), `process_runs(limit=10)`, `handle(run)` (4-stage pipeline: `interpretation` -> `sql_search` -> `property_retrieval` -> `response_generation`), `search(account, f, ref_code=None, limit=3)`, `compute_calibrated_confidence`, `unverified_numbers`, `is_ai_session_active`, `mode_for(agent)`, `traffic_snapshot()`, `serialize_decision` / `serialize_decisions`.
- **`ai_parser.py`**: Pydantic models (`RequirementStatus`, `FieldRequirement`, `ExtractedCriteria`, `Fields`, `Parsed`), `EGYPT_LOCATIONS_MAP` (23 Arabic keys), `build_search_criteria_from_parsed`, `fallback_rule_based_parse` (offline Arabic regex parser).
- **`ai_pending.py`**: `AICircuitBreaker` (5 failures -> OPEN for 30s -> HALF_OPEN, synced via `ApplicationSetting("ai_circuit_breaker")`), `update_run_stage`, `calculate_estimated_remaining`, `compute_retry_backoff`, `classify_error`.
- **`ai_presenter.py`**: `PresenterReply`, `prepare_ai_properties_payload` (strips private fields, max 4 images), `generate_presentation_reply`.

#### `app/search_engine.py` & `app/search_feasibility.py`
- **`search_engine.py`**: `PropertySearchEngine` (`_search_full`, `_execute_progressive_search` with Tier 1 tight / Tier 2 ±20% / Tier 3 ±30% + drop district, `_execute_tier_ranked_search` SQL `CASE` tiering, `_retrieve_full_client_properties`, `_rank_candidates`), `SearchPlanner` (`resolve_reference_baseline`, `search_similar`), `serialize_client_visible_property`.
- **`search_feasibility.py`**: `InventoryStatsService` (thread-safe 300s cached per-agent inventory bounds/counts), `SearchFeasibilityEngine.check_feasibility(account, criteria)` (instant dead-end elimination + combined SQL `EXISTS`), `canonical_ptype`, `get_ptype_synonyms` (16 canonical types), `expand_location_tokens` (15 Egyptian clusters).

#### `app/corechat/` (8 files)
- **`schema.py`**: `CoreChatDomain`, `FilterOperator`, `TypedFilter`, `ResultCard`, `CoreChatAIProposal` (v2.0), `CoreChatResponse` (v3.0).
- **`catalog.py`**: `CRM_SCHEMA_CATALOG` (6 domains), `is_field_allowed`, `is_operation_allowed`, `format_catalog_for_prompt`.
- **`geo.py`**: 27 `EGYPTIAN_GOVERNORATES`, 74 `EGYPTIAN_LOCALITIES`, `resolve_property_governorate`, `resolve_property_city`.
- **`planner.py`**: `QueryPlanner.plan()` (field allowlist, cross-domain hard-stops, range contradiction detection, filter diffing).
- **`interpreter.py`**: `interpret_query()` (Gemini JSON v2.0 + `rule_based_interpret()` EN/AR fallback).
- **`executor.py`**: `QueryExecutor.execute()` & `execute_analytical()` (8 analytical operations with RBAC scoping & Arabic card formatting).
- **`copilot.py`**: `handle_stateless_query(actor, raw_query)` (Gemini function calling with 6 `CORECHAT_TOOLS`, `fix_arabic_keyboard_typos`, smart ±15%/±30% relaxation, offline fallback).

---

### 6.5 Integrations (`app/integrations/`)
- **`gemini.py`**: `config`, `discover_models`, `generate_json`, `generate_with_tools`, `generate_text`, `check_key`, `GeminiError`.
- **`whatsapp.py`**: `config`, `config_for(line)`, `verify_signature` (HMAC-SHA256), `send`, `media_meta`, `download`, `phone_number_info`, `app_subscriptions`, `waba_apps`, `subscribe_waba`, `WhatsAppError`.
- **`brightdata.py`**: `config`, `public_summary`, `save_tokens`, `remove_saved_token`, `reset_token_cooldowns`, `scrape_urls(urls)` (sync & 202 async snapshot polling, NDJSON fallback, ordered multi-token failover with 300s cooldowns).
- **`evolution.py`**: Instance lifecycle (`ensure_line_for_account`, `provision_line`, `refresh_qr_or_status`, `logout_line`, `check_connection_state`, `ensure_instance_webhook`), auto-sleep (`wake_line`, `sleep_line`, `evaluate_line_sleep`), sudden-break recovery (`mark_line_sudden_break`, `start_sudden_break_recovery_window`, `line_message_cutoff_epoch`), Baileys unwrapping (`parse_evolution_record` including normalized `provider_status` for `READ`/`PLAYED` sync reconciliation, `parse_protocol_action`), persistent per-line DB LID -> phone resolution & auto-merge (`lookup_lid_phone`, `record_lid_mapping`, `get_line_self_lid`, `set_line_self_lid`, `_learn_lid_mappings_from_batch`, plus cross-JID learning from `remoteJidAlt`/`senderPn`, `CONTACTS_*`/`CHATS_*` dual-JID payloads, quoted `contextInfo.stanzaId`/`participant` excluding `self_lid`, shared `provider_message_id`s, and `MESSAGES_UPDATE` ACKs), durable webhook ledger (`handle_webhook_payload`, including `MESSAGES_UPDATE` inbound `fromMe: false` `READ`/`PLAYED` read-receipt sync, `retry_failed_webhook_events`, `prune_completed_webhook_events`), messaging (`send_text_with_response`, `mark_chat_read`, `send_presence`, `verify_whatsapp_number`), media/avatars (`ensure_media_downloaded_on_demand`, `archive_pending_media`, `sync_contact_avatar`, `sync_pending_profile_pictures`, `prune_unlinked_contact_avatars`), and polling sync (`sync_line_messages`, `sync_connected_lines`, `health_summary`).

---

### 6.6 WhatsApp Gateway Backend (`whatsapp_gateway/backend/`)
- **`app.py`**: `create_app()`, PG advisory lock `84729103` for `db.create_all()`, `GET /health`, 24h `wa-14d-db-cleanup` daemon thread.
- **`config.py`**: Frozen `Settings` dataclass, Redis singleton `get_redis()`, Auto-Sleep `touch_instance_activity()` / `get_instance_sleep_state()`.
- **`evolution_client.py`**: `EvolutionClient` wrapping Evolution API v2 instance, settings, webhook, chat, message, media, and PFP endpoints.
- **`instance_manager.py`**: Enforces `PASSIVE_MIRROR_SETTINGS`, 9 `MIRROR_WEBHOOK_EVENTS`, Redis Pub/Sub `dev_monitor:events`, idempotent `provision_agent_instance`, `refresh_qr_code`, `soft_restart_instance`, `logout_and_wipe_instance`.
- **`message_parser.py`**: Unwraps nested Baileys containers, parses text/media/location/contact/poll/reaction/protocol (REVOKE=0, EDIT=14), normalizes ACK codes `0..5`.
- **`routing_store.py`**: 24h Redis `SETEX` (`wa_route:stanza:*`, `wa_route:jid:*`) + `orjson` helpers.
- **`webhook_ingestor.py`**: Atomic SQL upserts (`ON CONFLICT`), monotonic ACK upgrades, audit soft-delete, JSONB edit history, on-demand media proxy, Celery/Redis fallback.
- **`gap_scanner.py`**: `scan_instance_gaps`, `fetch_deep_history_for_chat`, cross-DB safe `nightly_evolution_db_cleanup` (verifies presence in `crm_mirror.mirrored_messages` before deleting from `evolution_db."Message"`).
- **`recovery_manager.py`**: Baileys disconnect matrix (`440` conflict, `401`/`411` wipe+QR, `403` banned, `500` restart->wipe, `515` soft restart, `428` backoff `[15,45,120]s`, `408` 10s, `503` 180s), `check_zombie_sockets`, `check_evolution_memory_and_rotate`.
- **`celery_app.py`**: 5 queues (`webhooks_queue`, `media_queue`, `gap_scan_queue`, `recovery_queue`, `history_sync_queue`), 9 tasks, 5 Beat schedules.
- **`dev_console_api.py`**: `/api/dev/*` REST + SSE (`dev_monitor:events`) endpoints with optional `DEV_CONSOLE_API_KEY` and `X-Role`/`X-Agent-Id` scoping.

---

## 7. API Reference

All CRM API endpoints live under `/api/*`, return JSON (unless streaming media or `.xlsx`), and return uniform errors via `app/errors.py`:
```json
{ "error": { "code": "<machine_code>", "message": "<human_message>", "fields": { "<field>": "<msg>" } } }
```
All mutating requests (`POST`, `PUT`, `PATCH`, `DELETE`) require the `X-CSRF-Token` header matching `session["csrf"]`, **except** the 3 webhook receiver endpoints (`CSRF_EXEMPT` in `app/auth.py`).

### 7.1 Root & PWA Routes (`app/__init__.py`)
| Method | Path | Auth | Response |
|---|---|---|---|
| GET | `/` | Public | Renders `app/templates/index.html` (`Cache-Control: no-cache`) |
| GET | `/manifest.webmanifest` | Public | Serves `app/static/manifest.webmanifest` (`application/manifest+json`) |
| GET | `/sw.js` | Public | Serves `app/static/sw.js` (`Service-Worker-Allowed: /`, `Cache-Control: no-cache`) |

### 7.2 Auth (`app/routes/auth.py`, prefix `/api/auth`)
| Method | Path | Auth | Inputs | Response | Errors |
|---|---|---|---|---|---|
| GET | `/api/auth/me` | Public | — | `200` `{authenticated, csrf, app_name, user}` | — |
| POST | `/api/auth/login` | Public (IP rate-limited: 20 fails/60s) | JSON: `{username, password}` | `200` `{csrf, user}` | `400 invalid_json`, `401 invalid_credentials`, `403 account_disabled`, `429 rate_limited\|locked` |
| PATCH | `/api/auth/language` | `@login_required` | JSON: `{language ("en"\|"ar")}` | `200` `{user}` | `400 invalid_json\|validation_failed` |
| PATCH | `/api/auth/notifications` | `@login_required` | JSON: `{in_app?, system?, sound?, show_preview?, dnd?, muted_chats?}` | `200` `{notification_settings, user}` | `400 invalid_json\|validation_failed` |
| POST | `/api/auth/logout` | Public | — | `200` `{ok: true}` (increments `session_version`) | — |
| POST | `/api/auth/owner-password` | `@login_required` (`owner`/`developer`) | JSON: `{current_password, new_password}` | `200` `{user}` | `400 validation_failed`, `403 forbidden` |

### 7.3 Accounts (`app/routes/accounts.py`, prefix `/api/accounts`)
| Method | Path | Auth | Inputs | Response | Errors |
|---|---|---|---|---|---|
| GET | `/api/accounts/permissions` | `@owner_required` | — | `200` `{permissions: [...]}` (optional catalog) | `401`/`403` |
| GET | `/api/accounts` | `@staff_required` | Query: `status`, `q` | `200` `{accounts: [serialized]}` | `401`/`403` |
| POST | `/api/accounts` | `@owner_required` | JSON: `{username, password, display_name, contact_info?, permissions?}` | `201` `{account}` | `400 validation_failed`, `409 conflict` |
| GET | `/api/accounts/<code>` | `@staff_required` | Path: `code` | `200` `{account}` | `404 not_found` |
| PATCH | `/api/accounts/<code>` | `@staff_required` | Path: `code`; JSON: `{display_name?, contact_info?, username?, permissions?, language?}` | `200` `{account}` | `400`, `403 forbidden`, `404`, `409 account_deleted\|conflict` |
| POST | `/api/accounts/<code>/reset-password` | `@staff_required` | Path: `code`; JSON: `{password}` | `200` `{ok: true}` | `400`, `403`, `404`, `409` |
| POST | `/api/accounts/<code>/disable` | `@staff_required` | Path: `code` | `200` `{account}` | `403`, `404`, `409` |
| POST | `/api/accounts/<code>/enable` | `@staff_required` | Path: `code` | `200` `{account}` | `403`, `404`, `409` |
| DELETE | `/api/accounts/<code>` | `@owner_required` | Path: `code` | `200` `{ok: true}` (soft delete) | `403`, `404`, `409` |

### 7.4 Admin & Settings (`app/routes/admin.py`, prefix `/api`)
| Method | Path | Auth | Inputs | Response | Errors |
|---|---|---|---|---|---|
| GET | `/api/audit` | `@owner_required` | Query: `action`, `actor`, `date_from`, `date_to` (Cairo `YYYY-MM-DD`), `before` (id), `limit` (1–100) | `200` `{items: [...], next_before}` | `400 invalid_filter` |
| GET | `/api/settings` | `@owner_required` | — | `200` `{display_name}` | `401`/`403` |
| PATCH | `/api/settings` | `@staff_required` | JSON: `{display_name?, ai_enabled?, ai_model?, ai_confidence? (0.5–1), whatsapp_visibility?, whatsapp_provider?}` | `200` `{display_name, automation}` | `400 invalid_json\|validation_failed`, `403 forbidden` |

### 7.5 Dashboard (`app/routes/dashboard.py`, prefix `/api`)
| Method | Path | Auth | Inputs | Response | Errors |
|---|---|---|---|---|---|
| GET | `/api/dashboard` | `@login_required` | — | `200` `{account, permissions, overview, (owner only: owner)}` | `401` |
| GET | `/api/dashboard/whatsapp-monitoring` | `@owner_required` | Query: `period` (`day\|month\|6months\|year`), `end` (`YYYY-MM-DD`) | `200` `{accounts, timezone, period, end, start, period_days, measured_since}` | `400 invalid_period\|invalid_date` |

### 7.6 Agents Analytics (`app/routes/agents.py`, prefix `/api/agents`)
| Method | Path | Auth | Inputs | Response | Errors |
|---|---|---|---|---|---|
| GET | `/api/agents/overview` | `@permission_required("agents.view")` | Query: `range` (`today\|week\|month\|6months\|year\|custom`), `start` / `date_from`, `end` / `date_to` (`YYYY-MM-DD`, max 730 days) | `200` `{timezone, range, start, end, kpis, agents}` | `400 invalid_range\|invalid_date` |
| GET | `/api/agents/<agent_code>` | `@permission_required("agents.view")` | Path: `agent_code`; Query: `range`, `start`, `end` | `200` `{agent, kpis, graph, properties, availability, ...}` | `400 invalid_range\|invalid_date`, `404 not_found` |

### 7.7 Properties, Fields & Sub-Inventories (`app/routes/properties.py`, prefix `/api`)
| Method | Path | Auth | Inputs | Response | Errors |
|---|---|---|---|---|---|
| GET | `/api/properties` | `@login_required` | Query: `q`, multi-value `status`/`city`/`district`/`source`/`transaction`/`property_type`/`availability`/custom select, `title`, price/bed/bath/area/commercial ranges, `delivery_year`, `date_from/to`, `sort`, `dir`, `page`, `per_page` | `200` `{items, page, per_page, total}` | `400 invalid_filter` |
| GET | `/api/properties/export` | `@login_required` | Same filters as list + `lang` | `200` `.xlsx` attachment (`hq-inventory-YYYY-MM-DD.xlsx`) | `403 forbidden`, `400 invalid_filter` |
| GET | `/api/properties/filter-options` | `@login_required` | — | `200` `{cities, city_counts, district_counts, sources, availability, property_types}` | `401` |
| GET | `/api/properties/access-candidates` | `@owner_required` | — | `200` `{accounts: [{code, display_name, role}]}` | `401`/`403` |
| POST | `/api/properties` | `@login_required` (`owner` or `property.add_hq`) | JSON: core fields (incl. `ad`), `custom`, `draft?`, `accounts?`, `editable?`, `ai_enabled?`, `facebook_urls?`, `inventory_codes?` | `201` `{property}` (triggers waitlist match notifications) | `400`, `403 forbidden\|field_not_editable` |
| GET | `/api/properties/ai-parse/status` | `@login_required` | — | `200` `{key_saved, masked_key, model}` | `401` |
| POST | `/api/properties/ai-parse` | `@login_required` (`owner` or `property.add_hq`) | JSON: `{text (<=12000), scope?, api_key?, model?}` | `200` `{property, extracted_details, assumptions, missing_fields, unparsed_notes, summary, model}` | `400`, `403`, `502` |
| GET | `/api/properties/<code>` | `@login_required` | Path: `code` | `200` `{property}` (detail view incl. `ad`, `formatted_ad`, `inventories`) | `404 not_found` |
| GET | `/api/properties/<code>/changes` | `@login_required` | Path: `code` | `200` `{items: [...]}` | `404 not_found` |
| PUT | `/api/properties/<code>/inventories` | `@login_required` (`owner` or `inventory.manage_entries`) | Path: `code`; JSON: `{inventory_codes: [...]}` | `200` `{inventories, property}` | `400`, `403`, `404` |
| PATCH | `/api/properties/<code>` | `@login_required` (owner, creator, or `property.edit_permitted`) | Path: `code`; JSON: partial core/custom fields | `200` `{property}` | `400`, `403`, `404` |
| DELETE | `/api/properties/<code>` | `@login_required` (`owner` or `property.delete_hq`) | Path: `code`; Query: `from_inventory?` | `200` `{ok: true}` | `403`, `404` |
| POST | `/api/properties/<code>/publish` | `@owner_required` | Path: `code`; JSON: `{visible_to_all?, accounts?, editable?}` | `200` `{property}` | `400`, `404` |
| PUT | `/api/properties/<code>/access` | `@owner_required` | Path: `code`; JSON: `{visible_to_all?, accounts?, editable?}` | `200` `{property}` | `400`, `404` |
| POST | `/api/properties/<code>/unpublish` | `@owner_required` | Path: `code` | `200` `{property}` | `404`, `409 not_published` |
| GET | `/api/properties/<code>/history` | `@owner_required` | Path: `code` | `200` `{items: [...]}` | `404` |
| POST | `/api/properties/<code>/media` | `@login_required` (owner or creator) | Multipart: `file` (max 110 MB) | `201` `{media: {id, kind, filename, mime, size}}` | `400 no_file`, `403`, `404`, `413 too_large`, `415 unsupported_type\|content_mismatch` |
| GET | `/api/media/<int:media_id>` | `@login_required` | Query: `download?` (`"1"`) | `200` media file (`private, max-age=300`) | `404` |
| DELETE | `/api/media/<int:media_id>` | `@login_required` | Path: `media_id` | `200` `{ok: true}` | `403`, `404` |
| GET | `/api/fields` | `@login_required` | Query: `scope` (default `AAA`), `archived` (`"1"`) | `200` `{fields, types, scope, core, core_fields}` | `404` |
| PATCH | `/api/fields/core/<key>` | `@login_required` (owner/dev) | JSON: `{label?, active?, options?}` | `200` `{field}` | `400`, `403`, `404` |
| DELETE | `/api/fields/core/<key>` | `@login_required` (owner/dev) | Path: `key` | `200` `{ok: true}` | `400 essential_field`, `403`, `404` |
| POST | `/api/fields` | `@login_required` (owner) | JSON: `{scope?, label, data_type, options?, validation?, required?, private?, position?}` | `201` `{field}` | `400`, `403` |
| PATCH | `/api/fields/<key>` | `@login_required` (owner) | JSON: partial field spec | `200` `{field}` | `400`, `403`, `404` |
| DELETE | `/api/fields/<key>` | `@login_required` (owner) | Query/JSON: `permanent?` | `200` `{ok: true}` | `403`, `404` |
| POST | `/api/fields/media` | `@login_required` | Multipart: `file` (max 110 MB) | `201` `{media: {kind, filename, stored_name, url, mime, size}}` | `400`, `413`, `415` |
| GET | `/api/fields/media/<stored_name>` | `@login_required` | Query: `download?` | `200` file | `404` |
| DELETE | `/api/fields/media/<stored_name>` | `@login_required` | Path: `stored_name` | `200` `{ok: true}` | `404` |
| GET | `/api/inventories` | `@login_required` | — | `200` `{inventories: [...]}` | `401` |
| POST | `/api/inventories` | `@login_required` (owner) | JSON: `{name, color?}` | `201` `{inventory}` | `400`, `403`, `409 inventory_ids_exhausted` |
| PATCH | `/api/inventories/<code>` | `@login_required` (owner) | JSON: `{name?, color?}` | `200` `{inventory}` | `400`, `403`, `404` |
| DELETE | `/api/inventories/<code>` | `@login_required` (owner) | Path: `code` | `200` `{ok: true}` | `403`, `404` |
| GET | `/api/inventories/<code>/entries` | `@login_required` | Query: filters (incl. `assigned`, `assigned_agent`), `sort`, `dir`, `page`, `per_page` | `200` `{items (incl. assigned_state), page, per_page, total}` | `400`, `404` |
| POST | `/api/inventories/<code>/entries` | `@login_required` (`inventory.manage_entries`) | JSON: `{central_code}` | `201` `{entry}` | `403`, `404`, `409 already_linked` |
| PATCH | `/api/entries/<code>` | `@login_required` | JSON | Always `403 forbidden` | `403`, `404` |
| DELETE | `/api/entries/<code>` | `@login_required` (`owner` or `inventory.manage_entries`) | Path: `code` | `200` `{ok: true}` | `403`, `404` |

### 7.7b Agent Property Assignments (`app/routes/assignments.py`, prefix `/api/assignments`)
| Method | Path | Auth | Inputs | Response | Errors |
|---|---|---|---|---|---|
| GET | `/api/assignments/presets` | `@login_required` | — | `200` `{presets: [{id, label, kind, duration, is_system}]}` (seeds Day/Week/Month/Until next assignment) | `401` |
| POST | `/api/assignments/presets` | `@owner_required` | JSON: `{label, kind ('fixed'\|'until_next'), duration?}` | `201` `{preset}` | `400`, `403` |
| GET | `/api/assignments/agents` | `@permission_required("properties.assign")` | — | `200` `{agents: [{id, code, name, role}]}` | `403` |
| GET | `/api/assignments/batches` | `@permission_required("properties.assign")` | Query: `status?`, `agent?` | `200` `{batches}` | `403` |
| POST | `/api/assignments/batches` | `@permission_required("properties.assign")` | JSON: `{preset_id\|custom_duration, agent_ids[], property_ids[], name?, idempotency_key?}` | `201` `{batch, warnings, idempotent_replay}` (closes target agents' open `until_next` rows; emits `assignment_created`) | `400`, `403`, `404` |
| POST | `/api/assignments/batches/<int:batch_id>/properties` | `@permission_required("properties.assign")` | JSON: `{property_ids[]}` | `200` `{batch, added_count, warnings}` (idempotent; uses batch `ends_at`; emits `assignment_properties_added`) | `400`, `403`, `404`, `409` |
| POST | `/api/assignments/batches/<int:batch_id>/end` | `@permission_required("properties.assign")` | — | `200` `{batch, ended_rows}` (idempotent) | `403`, `404` |
| DELETE | `/api/assignments/batches/<int:batch_id>/properties/<prop_ref>` | `@permission_required("properties.assign")` | Path: `batch_id`, `prop_ref` (ID or code) | `200` `{batch, removed_rows}` (idempotent) | `403`, `404` |
| GET | `/api/assignments/reach` | `@login_required` (agents scoped strictly to self; owner & `properties.assign` see all + CSV) | Query: `agent_id?`, `batch_ids[]\|"all"`, `property_ids[]`, `from?`, `to?`, `range?`, `scope ('time'\|'category')`, `bucket='day'`, `page`, `per_page`, `format ('json'\|'csv')` | `200` `{dates, series (<=6), total, by_property, records (paginated), categories}` or UTF-8 BOM `text/csv` (read-only; no POST/PUT/PATCH/DELETE) | `400`, `401`, `403`, `404` |

### 7.8 Clients, Conflicts & Viewings (`app/routes/clients.py`, prefix `/api`)
| Method | Path | Auth | Inputs | Response | Errors |
|---|---|---|---|---|---|
| GET | `/api/clients` | `@login_required` | Query: `q`, `agent` (`all\|unassigned\|<code>`), `tab` (`all\|assigned\|waitlist`), `has_conflict`, `page`, `per_page` | `200` `{items (incl. has_history, chat_agent_code, waitlist_summary), total, page, per_page}` | `403` |
| GET | `/api/clients/agents` | `@login_required` | — | `200` `{agents: [{code, name, role, count}], owner_inbox, all_count, unassigned_count, open_conflicts_count, selected_inbox}` | `401` |
| PUT | `/api/clients/active-inbox` | `@login_required` (manager) | JSON: `{account ("all"\|"unassigned"\|<code>\|null)}` | `200` `{selected_inbox}` (persisted in `user_accounts.settings["clients_owner_inbox"]`) | `400`, `403` |
| GET | `/api/clients/forward-targets` | `@login_required` | Query: `q`, `limit` (default 30) | `200` `{clients: [{id, label, name, phone, display_phone, conversation_id, agent_code, owner_agent}]}` | `401` |
| GET | `/api/clients/<int:client_id>` | `@login_required` | Path: `client_id` | `200` `{client (incl. waitlist, chat_agent_code)}` | `403`, `404` |
| PUT | `/api/clients/<int:client_id>/waitlist` | `@login_required` | Path: `client_id`; JSON: `{budget_min?, budget_max?, governorate?, district?, address?, property_type?, intent?, notes?}` | `200` `{waitlist}` | `400`, `403`, `404` |
| GET | `/api/clients/<int:client_id>/avatar` | `@login_required` | Path: `client_id` | `200` image (`private, max-age=3600`) | `404` |
| GET | `/api/clients/<int:client_id>/chat` | `@login_required` | Query: `before` (cursor), `limit` (1–100) | `200` `{client_id, is_lid_scoped, single_session_only, chat_link, messages, markers, has_more, next_before}` | `400 invalid_cursor`, `403 chat_forbidden`, `404` |
| PATCH | `/api/clients/<int:client_id>/notes` | `@login_required` | JSON: `{notes}` | `200` `{ok: true, notes, notes_last_edited}` | `400`, `403`, `404` |
| POST | `/api/clients/<int:client_id>/transfer` | `@login_required` (manager) | JSON: `{agent}` | `200` `{ok: true, client}` | `400 invalid_agent`, `403`, `404` |
| POST | `/api/clients/bulk-transfer` | `@login_required` (manager) | JSON: `{from_agent, to_agent}` | `200` `{ok: true, count}` | `400 invalid_agent\|invalid_transfer`, `403` |
| GET | `/api/conflicts` | `@login_required` (manager) | Query: `status` (`open\|resolved`), `agent` | `200` `{items}` | `403` |
| POST | `/api/conflicts/<int:conflict_id>/resolve` | `@login_required` (manager) | Path: `conflict_id` | `200` `{ok: true, conflict}` | `403`, `404` |
| GET | `/api/viewings` | `@login_required` | Query: `agent`, `client_id`, `status` (`scheduled\|cancelled\|done\|awaiting_feedback`), `date_from`, `date_to` | `200` `{items}` | `400`, `403` |
| POST | `/api/viewings` | `@login_required` | JSON: `{client_id, agent?, scheduled_at, property_code?}` | `201` `{viewing, overlap_warning}` | `400 validation_failed\|past_time`, `403`, `404` |
| PATCH | `/api/viewings/<int:viewing_id>` | `@login_required` | JSON: `{agent?, scheduled_at?, property_code?}` | `200` `{viewing, overlap_warning}` | `400`, `403`, `404`, `409 viewing_cancelled` |
| POST | `/api/viewings/<int:viewing_id>/cancel` | `@login_required` | Path: `viewing_id` | `200` `{viewing}` | `403`, `404` |
| POST | `/api/viewings/<int:viewing_id>/outcome` & `/feedback` | `@login_required` | JSON: `{action?, feedback_text?, data?}` | `200` `{viewing}` | `400`, `403`, `404`, `409 viewing_cancelled` |
| GET | `/api/viewings/bubble` | `@login_required` | — | `200` `{server_now, cairo_today, items, nearest, awaiting_feedback_count, upcoming_today_count, total_count}` | `401` |

### 7.9 WhatsApp (`app/routes/whatsapp.py`, prefix `/api/whatsapp`)
| Method | Path | Auth | Inputs | Response | Errors |
|---|---|---|---|---|---|
| GET/POST | `/api/whatsapp/webhook` | Public (Verify Token / HMAC) | Meta hub params / JSON (<=2MB) | `200` challenge or `{ok: true, ...stats}` | `400`, `403`, `413`, `503`, `500` |
| GET/POST | `/api/whatsapp/webhook/<int:line_id>` | Public (Per-line Token / HMAC) | Meta hub params / JSON (<=2MB) | `200` challenge or `{ok: true, ...stats}` | `404`, `403`, `413`, `503`, `500` |
| POST | `/api/whatsapp/evolution/webhook[/<event_slug>]` | Public (`x-webhook-secret`) | JSON (<=2MB) | `200` `{ok: true, ...stats}` or `202` | `401`, `400`, `413`, `500` |
| GET | `/api/whatsapp/status` | `@login_required` | — | `200` `{setup_complete, own_line}` | `401` |
| GET/PUT | `/api/whatsapp/last-chat` | `@login_required` | Query: `agent?`; PUT JSON: `{conversation_id}` | `200` `{conversation_id}` / `{ok: true}` | `400`, `404` |
| GET | `/api/whatsapp/conversations` | `@login_required` | Query: `page`, `per_page` (<=100), `agent?`, `read_state?`, `ai_responded?`, `date_from/to?`, `sort?` | `200` `{conversations, page, per_page, total, has_more}` | `400` |
| GET | `/api/whatsapp/agents` | `@owner_required` | — | `200` `{agents, unassigned_unread, owner_inbox, selected_inbox}` | `403` |
| PUT | `/api/whatsapp/active-inbox` | `@owner_required` | JSON: `{account}` | `200` `{selected_inbox}` | `400` |
| GET | `/api/whatsapp/conversations/<int:cid>` | `@login_required` | Query: `before?`, `agent?` | `200` `{conversation, can_send, lead, waitlist, client_properties, messages, has_older}` | `404` |
| GET/PUT | `/api/whatsapp/conversations/<int:cid>/waitlist` | `@login_required` | PUT JSON: `{budget_min?, budget_max?, governorate?, district?, address?}` | `200` `{waitlist}` | `400 invalid_budget\|invalid_location`, `404` |
| POST | `/api/whatsapp/conversations/<int:cid>/read` | `@login_required` | JSON: `{message_ids?, provider_ids?}`, Query: `agent?` | `200` `{ok: true, unread, marked_provider_ids}` (also clears matching `whatsapp.message` bell events; owners can mark their own line read with or without `?agent=`) | `404` |
| POST | `/api/whatsapp/conversations/<int:cid>/messages` | `@login_required` | JSON: `{text?, template?, idempotency_key?}` | `201` `{message}`, `409` blocked, `502` failed | `403`, `404` |
| POST | `/api/whatsapp/conversations/<int:cid>/media` | `@login_required` | `multipart/form-data`: `file` or `files` (up to 20 JPEG/PNG/WebP images <=15MB or MP4/WebM/3GP/MOV videos <=64MB; 110MB request cap), `caption?`, `idempotency_key?` | `201` `{message, messages}`, `409` blocked, `502` failed | `400`, `403`, `404`, `413`, `415` |
| POST | `/api/whatsapp/conversations/<int:cid>/forward-property` | `@login_required` | JSON: `{property_code, text?, media_ids?, idempotency_key?}` | `201` `{message, messages, property_code, media_count}`, `409` blocked, `502` failed | `400`, `403`, `404` |
| POST | `/api/whatsapp/conversations/<int:cid>/messages/<int:message_id>/forward` | `@login_required` | JSON: `{idempotency_key?}` (supports text, image, and video messages) | `201` `{message}`, `409`, `502` | `400`, `403`, `404`, `409` |
| GET | `/api/whatsapp/conversations/<int:cid>/avatar` | `@login_required` | Query: `agent?` | `200` image file | `404` |
| DELETE | `/api/whatsapp/conversations/<int:cid>` | `@login_required` | Query: `agent?` | `200` `{ok: true, deleted_conversation_id}` | `403`, `404` |
| DELETE | `/api/whatsapp/conversations/<int:cid>/messages/<int:message_id>` | `@login_required` | Query: `agent?` | `200` `{ok: true}` | `404` |
| GET | `/api/whatsapp/conversations/<int:cid>/messages/<int:message_id>/link-preview/<int:index>/image` | `@login_required` | Query: `agent?` | `200` image bytes | `404` |
| POST | `/api/whatsapp/conversations/<int:cid>/assign` | `@owner_required` | JSON: `{account}` | `200` `{conversation}` | `404` |
| GET | `/api/whatsapp/media/<int:media_id>` | `@login_required` | Query: `download?`, `agent?` | `200` media file (Range-capable) | `404` |
| GET | `/api/whatsapp/media/<int:media_id>/status` | `@login_required` | Query: `agent?` | `200` `{media}` | `404` |
| POST | `/api/whatsapp/media/<int:media_id>/retry` | `@login_required` | Query: `agent?` | `200` `{media}` | `404`, `409 not_retryable` |
| GET/PUT | `/api/whatsapp/numbers` & `/numbers/<int:number_id>` | `@owner_required` | PUT JSON: `{default_agent?, active?}` | `200` `{numbers}` / `{number}` | `400`, `409 dedicated_line` |
| GET | `/api/whatsapp/usage` | `@owner_required` | Query: `month?` (`YYYY-MM`) | `200` `{month, rates, whatsapp_provider, cost_enabled, categories, total_messages, cost_usd, lines, ...}` | `400 invalid_month` |
| GET | `/api/whatsapp/diagnostics` | `@owner_required` | — | `200` `{configured, last_webhook_at, lines, issues, last_error, failed_messages, pending_media, visibility}` | `403` |
| GET/POST | `/api/whatsapp/my-line[/evolution/(provision\|qr\|sync\|logout)]` | `@role_required("owner","agent")` | Query `refresh?` on `qr` | `200` line + Evolution QR/status payload | `401`/`403` |
| GET | `/api/whatsapp/facebook-posts` & `/<post_id>/image/<int:img_idx>` | `@role_required("owner","agent")` | Query: `property_ref_id?` | `200` `{posts}` (max 100) / image bytes | `404` |
| POST | `/api/whatsapp/conversations/<int:cid>/resume-sending` | `@role_required("owner","agent")` | JSON: `{requeue_blocked?}` | `200` `{ok: true, anomaly}` | `403`, `404` |
| POST | `/api/whatsapp/sessions/<session_name>/resume` | `@login_required` (owner/dev/own) | Path: `session_name` | `200` or `409` resume status | `403` |

### 7.10 AI (`app/routes/ai.py`, prefix `/api/ai`) & CoreChat (`app/routes/corechat.py`, prefix `/api/corechat`)
| Method | Path | Auth | Inputs | Response | Errors |
|---|---|---|---|---|---|
| GET | `/api/ai/status` | `@login_required` (`owner`/`dev`/`whatsapp.view_assigned`) | — | `200` `{key_set, model, enabled, global_mode, my_mode, how_it_works, can_*, (owner: agents, traffic)}` | `403` |
| PUT/DELETE | `/api/ai/key` | `@role_required("owner","developer")` | PUT JSON: `{api_key (20–300), model?}` | `200` status payload | `400` |
| POST | `/api/ai/key/check` | `@role_required("owner","developer")` | — | `200` `{ok: true}` | `400`, `502 key_check_failed` |
| PUT | `/api/ai/mode` | `@login_required` (`owner` or `ai.set_mode`) | JSON: `{mode ("automatic"\|"approval"\|null), account?}` | `200` status payload | `400`, `403` |
| GET | `/api/ai/decisions` | `@login_required` | Query: `agent?`, `status?` | `200` `{decisions}` (max 100) | `404` |
| POST | `/api/ai/decisions/<int:did>/approve` | `@permission_required("ai.review_suggestions")` | JSON: `{text?}` | `200` `{ok: true, message}` | `403`, `404`, `409`, `502` |
| POST | `/api/ai/decisions/<int:did>/dismiss` | `@permission_required("ai.review_suggestions")` | Query: `agent?` | `200` `{ok: true}` | `404` |
| GET | `/api/ai/runs` | `@owner_required` | — | `200` `{runs (max 50), last_error, traffic}` | `403` |
| GET | `/api/corechat/greeting` | `@login_required` | — | `200` `{status, greeting, reply_text, user, suggested_queries}` | `401` |
| POST | `/api/corechat/query` | `@login_required` | JSON: `{action?: "restart", query?, message?}` | `200` `CoreChatResponse` JSON | `401` |
| GET | `/api/offline/snapshot` | `@login_required` | Query: `after_id?` (positive int); supports `Accept-Encoding: gzip` | `200` Role-aware read-only snapshot built strictly from `CACHE_POLICY` (`Cache-Control: no-store`) | `400`, `401` |

### 7.11 Developer, Media Admin, Updates & Work (`developer.py`, `media_admin.py`, `updates.py`, `work.py`)
| Method | Path | Auth | Summary |
|---|---|---|---|
| GET | `/api/dev/overview` | `@developer_required` | Full developer overview (limits, traffic, automation, Evolution, Bright Data, lines, license) |
| PUT | `/api/dev/whatsapp-provider` | `@staff_required` | Switch `official` vs `evolution`, save Evolution base URL & API key |
| POST | `/api/dev/evolution/test` | `@staff_required` | Test Evolution API connectivity (`502` if unreachable) |
| GET / POST | `/api/dev/evolution/health`, `/retry-failed` | `@developer_required` | Evolution health summary & manual replay of failed webhooks/media |
| PUT | `/api/dev/auth-limits`, `/ai-limits`, `/ai-how-it-works` | `@developer_required` | Update lockout limits, AI traffic/retry limits, or "How AI Works" copy |
| GET / PUT | `/api/dev/ai-property-parse-prompt` | `@developer_required` | Read, update, or reset Gemini property-post parsing prompt |
| GET / POST / DELETE | `/api/dev/announcements[/<int:id>]` | `@developer_required` | Developer-to-owner announcements CRUD |
| GET / PUT / DELETE / POST | `/api/dev/whatsapp[/(verify-token\|test\|check-webhook\|subscription)]` | `@developer_required` | Shared company WhatsApp Cloud API config, token gen, test, webhook & WABA checks |
| GET / PUT / DELETE / POST | `/api/dev/whatsapp/lines[/<code>[/...]]` | `@staff_required` | Per-agent line config, Official Cloud API checks, and Evolution `provision`/`qr`/`sync`/`logout`/`wake`/`sleep` |
| GET / PUT | `/api/dev/permissions` | `@developer_required` | Manage default permissions granted to newly created agent accounts |
| POST | `/api/dev/whatsapp/simulate` | `@staff_required` | Run end-to-end simulated inbound WhatsApp message through AI pipeline |
| GET / PUT / DELETE / POST | `/api/dev/brightdata[/tokens[/<int:idx>]\|/reset-cooldowns]` | `@developer_required` | Manage Bright Data dataset ID, failover token pool, and cooldown resets |
| GET / POST / PUT | `/api/dev/media/(overview\|maintenance[/<int:id>]\|jobs/<int:id>/retry\|settings)` | `@developer_required` | Media lifecycle stats, trigger/poll maintenance runs (`202`), retry failed jobs, update worker settings |
| GET / POST | `/api/dev/logs`, `/api/dev/logs/clear` | `@developer_required` | Read/clear in-memory `mm.*` server log ring buffer |
| GET / PUT | `/api/whatsapp/media/<int:id>/thumb`, `/protect` | `@login_required` / `@owner_required` | Serve WebP thumbnail / toggle `protected` flag against monthly/yearly compression |
| GET / POST / DELETE | `/api/updates[/latest\|/<uid>]` | `@login_required` / `@staff_required` / `@developer_required` | Release notes read & developer management |
| GET / POST | `/api/activity`, `/api/activity/read` | `@login_required` | Activity notifications feed (`items`, `unread`, `whatsapp_unread`, `incoming_messages`, `unread_conversation_ids`; owner scope includes own dedicated line + assigned/unassigned shared inbox) & mark-read |
| GET / POST / PATCH / DELETE | `/api/tasks[/assignees\|/properties\|/<int:id>]` | `@login_required` (`task.*`) | Tasks/notes/drafts/forwarding CRUD |
| GET / POST / PATCH / DELETE | `/api/announcements[/<int:id>[/(send\|read\|clear)]]` | `@login_required` / `@owner_required` | Announcements CRUD, draft sending, read/clear tracking |

### 7.12 WhatsApp Gateway Microservice API (`whatsapp_gateway/backend/`, port `5001`)
| Method | Path | Auth | Summary |
|---|---|---|---|
| GET | `/health` | Public | Health check (`{"status": "ok"}`) |
| POST | `/api/webhooks/evolution[/<event_slug>]` | `x-webhook-secret` / `apikey` HMAC | Zero-bloat Evolution webhook ingestion (inline or Celery + Redis fallback) |
| GET / POST | `/api/dev/instances` | Optional `DEV_CONSOLE_API_KEY` + `X-Role` | List instances (with 24h parity & sleep state) / provision new passive mirror instance |
| GET / POST | `/api/dev/instances/<id>/(qr\|gap-sync\|restart\|logout)` | Optional API Key + `X-Role` | Fetch QR/pairing code, trigger gap scan, soft restart, or logout & wipe |
| GET / POST | `/api/dev/chats[/<id>/(messages\|deep-history)]` | Optional API Key + `X-Role` | List mirrored chats, inspect messages, trigger on-demand deep history pagination |
| GET | `/api/dev/media/<message_id>` | Optional API Key + `X-Role` | On-demand media download from Evolution API + local cache serving |
| GET | `/api/dev/diagnostics` | `DEV`/`OWNER` | Diagnostic logs + Celery Redis queue depths |
| GET | `/api/dev/stream` | Optional API Key + `X-Role` | Server-Sent Events (SSE) stream from Redis Pub/Sub `dev_monitor:events` (15s heartbeat) |

---

## 8. Database Reference

The main CRM uses **PostgreSQL exclusively** (`postgresql+psycopg://`, enforced in `app/__init__.py`). All timestamps are `TIMESTAMPTZ` (`DateTime(timezone=True)`, UTC).

### 8.1 CRM Database Tables (`app/models.py` — 44 Tables)

#### 1. `user_accounts`
| Column | Type | Constraints / Defaults |
|---|---|---|
| `id` | `BIGINT` | PK |
| `account_code` | `VARCHAR(12)` | `NOT NULL`, `UNIQUE` (permanent, never reused, e.g. `A001`) |
| `username` | `VARCHAR(64)` | `NOT NULL`; partial unique `uq_user_username_live` on `lower(username)` where `status <> 'deleted'` |
| `display_name` | `VARCHAR(80)` | `NOT NULL` |
| `contact_info` | `VARCHAR(120)` | `NOT NULL`, default `""` |
| `role` | `VARCHAR(10)` | `NOT NULL`, default `'agent'`, `CHECK (role IN ('owner','agent','developer'))`; partial uniques `uq_single_owner` & `uq_single_developer` |
| `status` | `VARCHAR(10)` | `NOT NULL`, default `'active'`, `CHECK (status IN ('active','disabled','deleted'))` |
| `password_hash` | `VARCHAR(255)` | `NOT NULL` |
| `must_change_password` | `BOOLEAN` | `NOT NULL`, default `false` |
| `permissions` | `JSONB` | `NOT NULL`, default `[]` |
| `settings` | `JSONB` | `NOT NULL`, default `{}` |
| `session_version` | `INTEGER` | `NOT NULL`, default `1` |
| `failed_attempts` | `INTEGER` | `NOT NULL`, default `0` |
| `locked_until`, `last_login_at`, `disabled_at`, `deleted_at` | `TIMESTAMPTZ` | Nullable |
| `created_at`, `updated_at` | `TIMESTAMPTZ` | `NOT NULL`, default `utcnow` |

#### 2. `id_counters`
- `scope` (`VARCHAR(40)`, PK), `last_value` (`BIGINT`, `NOT NULL`, default `0`). Atomic sequence allocator (`account`, `prop:AAA`, `inventory`, etc.).

#### 3. `application_settings`
- `key` (`VARCHAR(64)`, PK), `value` (`JSONB`, `NOT NULL`), `updated_at` (`TIMESTAMPTZ`, `NOT NULL`).

#### 4. `audit_log`
- `id` (`BIGINT`, PK), `created_at` (`TIMESTAMPTZ`, `NOT NULL`, idx), `actor_code` (`VARCHAR(12)`, idx), `action` (`VARCHAR(64)`, `NOT NULL`, idx), `target_type` (`VARCHAR(32)`), `target_id` (`VARCHAR(64)`), `summary` (`JSONB`, `NOT NULL`, default `{}`), `ip` (`VARCHAR(45)`).
- **Database Trigger**: `audit_log_no_change` (`BEFORE UPDATE OR DELETE FOR EACH ROW EXECUTE FUNCTION audit_log_immutable()`) raises an exception on any modification or deletion, enforcing strict append-only immutability.

#### 5. `app_secrets`
- `name` (`VARCHAR(60)`, PK), `ciphertext` (`TEXT`, `NOT NULL` — Fernet-encrypted), `updated_at` (`TIMESTAMPTZ`, `NOT NULL`).

#### 6. `inventories`
- `id` (`BIGINT`, PK), `code` (`VARCHAR(3)`, `NOT NULL`, `UNIQUE`, `CHECK (code ~ '^[A-Z]{3}$' AND code <> 'AAA')`), `name` (`VARCHAR(80)`, `NOT NULL`), `account_id` (`BIGINT`, FK `user_accounts.id`, `NOT NULL`, idx), `status` (`VARCHAR(10)`, `NOT NULL`, default `'active'`, `CHECK (status IN ('active','archived'))`), `color` (`VARCHAR(7)`, `NOT NULL`, default `'#2c5aa0'`), `created_at`, `updated_at` (`TIMESTAMPTZ`, `NOT NULL`).

#### 7. `property_id_reservations`
- `id` (`BIGINT`, PK), `code` (`VARCHAR(40)`, `NOT NULL`, `UNIQUE`), `kind` (`VARCHAR(10)`, `NOT NULL`, `CHECK (kind IN ('central','entry'))`), `status` (`VARCHAR(10)`, `NOT NULL`, default `'active'`), `created_at` (`TIMESTAMPTZ`, `NOT NULL`), `deleted_at` (`TIMESTAMPTZ`). Rows are never deleted.

#### 8. `central_properties`
| Column | Type | Constraints / Defaults |
|---|---|---|
| `id` | `BIGINT` | PK |
| `code` | `VARCHAR(40)` | `NOT NULL`, `UNIQUE` (e.g. `A001-AAA-000001`) |
| `status` | `VARCHAR(12)` | `NOT NULL`, default `'draft'`, idx, `CHECK (status IN ('draft','published','unpublished','deleted'))` |
| `is_incomplete` | `BOOLEAN` | `NOT NULL`, default `false` |
| `source` | `VARCHAR(80)` | `NOT NULL`, default `""` |
| `title` | `VARCHAR(160)` | `NOT NULL` |
| `address` | `VARCHAR(200)` | `NOT NULL`, default `""` |
| `city` | `VARCHAR(80)` | `NOT NULL`, default `""` |
| `property_type` | `VARCHAR(40)` | `NOT NULL`, default `""` |
| `transaction` | `VARCHAR(8)` | `NOT NULL`, default `'sale'` |
| `price`, `down_payment` | `NUMERIC(14,2)` | Nullable |
| `price_per_meter` | `NUMERIC(12,2)` | Nullable |
| `installments_years` | `NUMERIC(4,1)` | Nullable |
| `delivery_year` | `VARCHAR(40)` | `NOT NULL`, default `""` |
| `currency` | `VARCHAR(3)` | `NOT NULL`, default `'EGP'` |
| `bedrooms`, `bathrooms` | `INTEGER` | Nullable |
| `area` | `NUMERIC(10,2)` | Nullable |
| `area_unit` | `VARCHAR(10)` | `NOT NULL`, default `'m2'` |
| `floor`, `furnishing`, `availability` | `VARCHAR(20)` | `NOT NULL`, defaults `""`, `""`, `'available'` |
| `description`, `commission_details`, `internal_notes`, `ai_instructions` | `TEXT` | `NOT NULL`, default `""` |
| `contact_info` | `VARCHAR(120)` | `NOT NULL`, default `""` |
| `ai_enabled` | `BOOLEAN` | `NOT NULL`, default `true` |
| `facebook_urls`, `custom` | `JSONB` | `NOT NULL`, defaults `[]`, `{}` |
| `created_by_code` | `VARCHAR(12)` | `NOT NULL` |
| `created_at`, `updated_at`, `published_at`, `deleted_at` | `TIMESTAMPTZ` | `created_at`/`updated_at` `NOT NULL` |
- **Search Indexes** (from Rev 14): 9 indexes including partial `ix_central_properties_ai_search_base` (`status='published' AND ai_enabled=true AND availability='available'`).

#### 9. `property_access`
- `id` (`BIGINT`, PK), `property_id` (`BIGINT`, FK `central_properties.id`, `NOT NULL`, idx), `account_id` (`BIGINT`, FK `user_accounts.id`, `NOT NULL`, idx), `editable_fields` (`JSONB`, `NOT NULL`, default `[]`), `granted_at` (`TIMESTAMPTZ`, `NOT NULL`). Unique: `uq_property_account (property_id, account_id)`, composite index `ix_property_access_account_prop`.

#### 10. `property_media`
- `id` (`BIGINT`, PK), `property_id` (`BIGINT`, FK `central_properties.id`, `NOT NULL`, idx), `kind` (`VARCHAR(8)`), `filename` (`VARCHAR(120)`), `stored_name` (`VARCHAR(80)`, `UNIQUE`), `mime` (`VARCHAR(60)`), `size` (`INTEGER`), `created_at` (`TIMESTAMPTZ`).

#### 11. `custom_field_definitions`
- `id` (`BIGINT`, PK), `key` (`VARCHAR(20)`, `UNIQUE`), `label` (`VARCHAR(60)`), `data_type` (`VARCHAR(12)`), `required` (`BOOLEAN`, default `false`), `scope` (`VARCHAR(3)`, default `'AAA'`), `position` (`INTEGER`, default `0`), `options` (`JSONB`, default `[]`), `validation` (`JSONB`, default `{}`), `active` (`BOOLEAN`, default `true`), `private` (`BOOLEAN`, default `false`), `created_at` (`TIMESTAMPTZ`).

#### 12. `property_changes`
- `id` (`BIGINT`, PK), `property_code` (`VARCHAR(40)`, `NOT NULL`, idx), `actor_code` (`VARCHAR(12)`, `NOT NULL`), `created_at` (`TIMESTAMPTZ`, `NOT NULL`, idx), `changes` (`JSONB`, `NOT NULL`, `{field: {"from": old, "to": new}}`).

#### 13. `inventory_entries`
- `id` (`BIGINT`, PK), `code` (`VARCHAR(40)`, `UNIQUE`), `inventory_id` (`BIGINT`, FK `inventories.id`, idx), `account_id` (`BIGINT`, FK `user_accounts.id`, idx), `central_property_id` (`BIGINT`, FK `central_properties.id`, idx), `title` (`VARCHAR(160)`), `private_fields` (`JSONB`), `custom` (`JSONB`), `overrides` (`JSONB`), `notes` (`TEXT`), `status` (`VARCHAR(10)`, `CHECK (status IN ('active','removed'))`), `created_at`, `updated_at`.
- Partial unique index `uq_entry_link_active (inventory_id, central_property_id)` where `status = 'active' AND central_property_id IS NOT NULL`.

#### 14. `tasks`
- `id` (`BIGINT`, PK), `account_id` (`BIGINT`, FK `user_accounts.id`, idx), `creator_code` (`VARCHAR(12)`), `title` (`VARCHAR(160)`), `description`, `notes` (`TEXT`), `property_code` (`VARCHAR(40)`), `due_date` (`DATE`), `status` (`VARCHAR(12)`, `CHECK (status IN ('open','in_progress','done'))`), `priority` (`VARCHAR(8)`, `CHECK (priority IN ('low','normal','high'))`), `completed_at` (`TIMESTAMPTZ`), `checklist`, `shared_with`, `forward_history` (`JSONB`), `is_draft` (`BOOLEAN`), `draft_target` (`VARCHAR(12)`), `kind` (`VARCHAR(8)`, default `'task'`), `created_at`, `updated_at`.

#### 15. `activity_events`
- `id` (`BIGINT`, PK), `account_id` (`BIGINT`, FK `user_accounts.id`, idx), `type` (`VARCHAR(40)`), `description` (`VARCHAR(300)`), `link` (`VARCHAR(120)`), `property_code` (`VARCHAR(40)`), `related_account_code` (`VARCHAR(12)`), `created_at` (`TIMESTAMPTZ`, idx), `read_at` (`TIMESTAMPTZ`).

#### 16. `announcements` & 17. `announcement_recipients`
- `announcements`: `id`, `author_code`, `title` (`VARCHAR(120)`), `body` (`TEXT`), `audience` (`CHECK (audience IN ('all','selected','developer'))`), `status` (`VARCHAR(8)`, default `'sent'`), `draft_accounts` (`JSONB`), `created_at`.
- `announcement_recipients`: `id`, `announcement_id` (FK `announcements.id`, idx), `account_id` (FK `user_accounts.id`, idx), `read_at`, `cleared_at`. Unique: `uq_announcement_recipient (announcement_id, account_id)`.

#### 18. `whatsapp_phone_numbers`
- `id` (`BIGINT`, PK), `phone_number_id` (`VARCHAR(40)`, `UNIQUE`, nullable), `display_number` (`VARCHAR(30)`), `default_agent_id` (`BIGINT`, FK `user_accounts.id`), `agent_id` (`BIGINT`, FK `user_accounts.id`, `UNIQUE`), `verified_at` (`TIMESTAMPTZ`), `active` (`BOOLEAN`, default `true`), `created_at`.

#### 19. `client_contacts`
- `id` (`BIGINT`, PK), `phone` (`VARCHAR(64)`, `NOT NULL`, `UNIQUE`), `name` (`VARCHAR(120)`), `primary_agent_id` (`BIGINT`, FK `user_accounts.id ON DELETE SET NULL`, idx), `agent_connected_at` (`TIMESTAMPTZ`), `connection_source` (`VARCHAR(32)`), `notes` (`TEXT`), `avatar_stored_name` (`VARCHAR(120)`), `avatar_mime` (`VARCHAR(60)`), `avatar_source_url` (`VARCHAR(2048)`), `avatar_updated_at`, `avatar_checked_at`, `created_at`.

#### 20. `conversations` & 21. `conversation_assignments`
- `conversations`: `id` (`BIGINT`, PK), `contact_id` (FK `client_contacts.id`), `number_id` (FK `whatsapp_phone_numbers.id`), `assigned_account_id` (FK `user_accounts.id`, idx), `counts_for_analytics` (`BOOLEAN`, default `true`, idx), `last_message_at` (idx), `last_inbound_at`, `unread_count` (`INTEGER`), `created_at`. Unique: `uq_conversation_contact_number (contact_id, number_id)`.
- `conversation_assignments`: `id`, `conversation_id` (FK `conversations.id`, idx), `account_id` (FK `user_accounts.id`), `assigned_by_code` (`VARCHAR(12)`), `created_at`.

#### 22. `messages`
- `id` (`BIGINT`, PK), `conversation_id` (FK `conversations.id`, idx), `direction` (`VARCHAR(3)`, `CHECK (direction IN ('in','out'))`), `provider_message_id` (`VARCHAR(120)`, idx), `msg_type` (`VARCHAR(20)`, default `'text'`), `body`, `error` (`TEXT`), `sender_phone`, `recipient_phone` (`VARCHAR(64)`), `timestamp` (`TIMESTAMPTZ`, idx), `status` (`VARCHAR(10)`, `CHECK (status IN ('received','pending','accepted','sent','delivered','read','failed'))`), `context_provider_id` (`VARCHAR(120)`), `meta` (`JSONB`), `sent_by_code` (`VARCHAR(12)`), `source` (`VARCHAR(10)`, default `'manual'`), `counts_for_analytics` (`BOOLEAN`, default `true`, idx), `created_at`.
- Unique: `uq_msg_conv_provider_id (conversation_id, provider_message_id)`.

#### 23. `message_media`, 24. `media_jobs`, 25. `media_pending_deletions`, 26. `maintenance_runs`
- `message_media`: `id`, `message_id` (FK `messages.id`, idx), `media_id` (`VARCHAR(120)`), `mime`, `filename`, `sha256`, `stored_name`, `size`, `status` (`CHECK (status IN ('pending','stored','failed','rejected'))`), `attempts`, `error`, `received_at` (idx), `original_name`, `thumb_name`, `preview_name`, `format`, `width`, `height`, `original_size`, `original_width`, `original_height`, `checksum`, `opt_stage` (`SMALLINT`), `opt_status` (`CHECK (opt_status IN ('none','queued','processing','done','failed','skipped'))`), `opt_note`, `protected` (`BOOLEAN`), `last_processed_at`, `last_optimized_at`, `original_deleted_at`.
- `media_jobs`: `id`, `media_id` (FK `message_media.id`, idx), `kind` (`CHECK (kind IN ('initial','monthly','yearly'))`), `status` (`CHECK (status IN ('queued','running','done','failed','skipped'))`), `priority`, `attempts`, `run_after`, `error`, `created_at`, `started_at`, `finished_at`, `duration_ms`. Indexes: `ix_media_jobs_queue`, partial unique `uq_media_job_active (media_id, kind)` where `status IN ('queued','running')`.
- `media_pending_deletions`: `id`, `media_id` (FK `message_media.id`), `path`, `reason`, `bytes`, `status` (`CHECK (status IN ('pending','done','cancelled'))`), `attempts`, `last_error`, `created_at`, `last_attempt_at`, `deleted_at`. Partial unique: `uq_pending_deletion_path (path)` where `status = 'pending'`.
- `maintenance_runs`: `id`, `kind`, `dry_run`, `trigger`, `status` (`CHECK (status IN ('queued','running','done','failed'))`), `step`, `counters` (`JSONB`), `report` (`JSONB`), `error`, `requested_by`, `created_at`, `started_at`, `finished_at`, `heartbeat_at`. Partial unique singleton: `uq_maintenance_active ((1))` where `status IN ('queued','running')`.

#### 27. `link_preview_cache`, 28. `facebook_posts`, 29. `message_status_events`, 30. `leads`, 31. `commission_agreements`
- `link_preview_cache`: `url_hash` (`VARCHAR(64)`, PK), `url` (`VARCHAR(2048)`), `state` (`CHECK (state IN ('pending','processing','ready','unavailable','failed'))`), `domain`, `title`, `description`, `image_data` (`BYTEA`), `image_mime`, `property_codes` (`JSONB`), `attempts`, `next_attempt_at` (idx), `last_error`, `updated_at` (idx).
- `facebook_posts`: `post_id` (`VARCHAR(80)`, PK), `property_ref_id` (idx), `attributed_agent_id` (FK `user_accounts.id ON DELETE SET NULL`, idx), `raw_post_text`, `thumbnail_url`, `engagement_score`, `posted_at`, `last_scraped_at` (idx), `post_url` (idx), `url_hash` (idx), `gallery_urls` (`JSONB`).
- `message_status_events`: `id`, `provider_message_id` (idx), `status`, `timestamp`, `error` (`JSONB`). Unique: `uq_status_event (provider_message_id, status, timestamp)`.
- `leads`: `id`, `contact_id` (FK `client_contacts.id`, idx), `conversation_id` (FK `conversations.id`), `source`, `source_url`, `property_id` (FK `central_properties.id`), `status`, `created_at`.
- `commission_agreements` *(data model only)*: `id`, `property_id`, `account_id`, `payer` (`CHECK (payer IN ('developer','client','both'))`), `rate_percent` (`NUMERIC(6,3)`), `fixed_amount` (`NUMERIC(14,2)`), `currency`, `requires_owner_approval`, `status`, `notes`, `created_at`.

#### 32–35. AI & Requirements Tables (`ai_processing_runs`, `ai_response_decisions`, `customer_requirements`, `requirement_changes`)
- `ai_processing_runs`: `id`, `message_id` (FK `messages.id`, `UNIQUE`), `status` (`CHECK (status IN ('pending','running','done','failed','skipped'))`, idx), `attempts`, `error_kind`, `error`, `model`, `current_stage`, `estimated_remaining_seconds`, `stage_metadata` (`JSONB`), `next_attempt_at`, `created_at`, `first_started_at` (idx), `started_at`, `finished_at`.
- `ai_response_decisions`: `id`, `run_id` (FK `ai_processing_runs.id`, `UNIQUE`), `conversation_id` (FK `conversations.id`, idx), `decision` (`CHECK (decision IN ('auto_send','approval','escalate','no_action'))`), `reason`, `explanation`, `classification`, `language`, `mode`, `suggested_reply`, `property_codes` (`JSONB`), `requirements` (`JSONB`), `status` (`CHECK (status IN ('pending','processing','sent','dismissed'))`), `sent_message_id` (FK `messages.id`), `handled_by_code`, `created_at`.
- `customer_requirements`: `id`, `contact_id` (FK `client_contacts.id`, idx), `property_type`, `governorate`, `city`, `address`, `districts` (`JSONB`), `budget_min`, `budget_max`, `budget_target`, `currency`, `area_min`, `area_max`, `area_target`, `bedrooms`, `bathrooms`, `payment_preference`, `intent` (`buy`/`rent`), `purpose` (`residential`/`investment`/`commercial`), `status` (`confirmed`/`unverified`/`closed`/`fulfilled`), `notes`, `created_by_code`, `created_at`, `updated_at`.
- `requirement_changes`: `id`, `requirement_id` (FK `customer_requirements.id`, idx), `actor_code`, `created_at` (idx), `changes` (`JSONB`), `notes`.

#### 36–44. Evolution Ledger, Outbound Queue, Analytics, Conflicts, Viewings & LID Mappings
- `evolution_webhook_events`: `id`, `instance_name` (idx), `line_id` (FK `whatsapp_phone_numbers.id ON DELETE SET NULL`, idx), `event_type` (idx), `status` (`CHECK (status IN ('pending','done','failed','ignored'))`, idx), `attempts`, `payload` (`JSONB`), `stats` (`JSONB`), `error`, `received_at` (idx), `processed_at`. Index: `ix_evo_webhook_status_received`.
- `outbound_session_leases`: `session` (`VARCHAR(120)`, PK), `claimed_by`, `job_id` (`UUID`), `lease_expires_at` (idx), `heartbeat_at`, `cooldown_until` (idx), `paused`, `circuit_open`, `reconnect_required`, `consecutive_errors`, `last_error_code`, `last_error_detail`, `last_sent_at`, `warmup_started_at`, `updated_at`.
- `outbound_jobs`: `id` (`UUID`, PK), `session` (idx), `account_id`, `agent_id` (FK `user_accounts.id ON DELETE SET NULL`), `contact_id` (FK `client_contacts.id ON DELETE CASCADE`), `conversation_id` (FK `conversations.id ON DELETE CASCADE`), `message_id` (FK `messages.id ON DELETE SET NULL`), `chat_jid` (idx), `payload` (`JSONB`), `state` (`CHECK (state IN ('queued','processing','sent','failed','uncertain','blocked'))`, idx), `attempts`, `next_attempt_at` (idx), `claimed_by`, `lease_expires_at` (idx), `provider_message_id` (`UNIQUE`), `provider_response` (`JSONB`), `error_code`, `error_detail`, `created_at` (idx), `sent_at` (idx). Index: `ix_outbound_jobs_session_state_next`.
- `system_events`: `id`, `kind` (`CHECK (kind IN ('whatsapp_down','scrape_failed'))`, idx), `line_id` (FK), `agent_id` (FK), `session_name`, `source_key` (idx), `start_at` (idx), `end_at` (idx), `reason`, `meta` (`JSONB`), `created_at`. Partial unique: `uq_system_events_open_wa_down (line_id)` where `kind = 'whatsapp_down' AND end_at IS NULL AND line_id IS NOT NULL`.
- `sync_checkpoints`: `id`, `line_id` (FK `whatsapp_phone_numbers.id ON DELETE CASCADE`, `UNIQUE`), `agent_id` (FK), `session_name`, `tracking_started_at`, `last_retrieved_at`, `last_retrieved_message_id`, `last_processed_at`, `last_processed_message_id`, `last_processed_db_id`, `processing_state` (`CHECK (processing_state IN ('idle','processing','interrupted','failed'))`), `processing_started_at`, `last_disconnect_at`, `last_reconnect_at`, `updated_at`.
- `property_inquiries`: `id`, `contact_id`, `conversation_id`, `line_id`, `agent_id`, `property_code` (idx), `source` (`CHECK (source IN ('facebook_button','post_text','facebook_link'))`), `source_url`, `trigger_message_id` (FK `messages.id ON DELETE CASCADE`), `inquired_at` (idx), `window_end_at` (idx), `replied_message_id` (FK `messages.id ON DELETE SET NULL`), `replied_at`, `is_replied` (idx), `counts_for_analytics` (idx), `created_at`. Unique: `uq_inquiry_msg_property (trigger_message_id, property_code)`.
- `client_conflicts`: `id`, `client_id` (FK `client_contacts.id ON DELETE CASCADE`, idx), `contacting_agent_id` (FK `user_accounts.id ON DELETE CASCADE`, idx), `first_seen`, `last_seen`, `last_alerted_at`, `count`, `status` (`CHECK (status IN ('open','resolved'))`, idx), `resolved_at`, `resolved_by_code`. Unique: `uq_client_conflict_pair (client_id, contacting_agent_id)`.
- `viewings`: `id`, `client_id` (FK `client_contacts.id ON DELETE CASCADE`, idx), `agent_id` (FK `user_accounts.id ON DELETE CASCADE`, idx), `created_by` (FK `user_accounts.id ON DELETE SET NULL`), `property_id` (FK `central_properties.id ON DELETE SET NULL`), `scheduled_at` (`TIMESTAMPTZ`, idx), `status` (`CHECK (status IN ('scheduled','cancelled','done'))`, idx), `feedback_text`, `feedback_at`, `notified_at`, `outcome` (`JSONB`), `created_at`, `updated_at`. Indexes: `ix_viewings_agent_scheduled`, `ix_viewings_client_scheduled`.
- `whatsapp_lid_mappings`: `id`, `line_id` (FK `whatsapp_phone_numbers.id ON DELETE CASCADE`, idx), `agent_id` (FK `user_accounts.id ON DELETE SET NULL`, idx), `lid` (`VARCHAR(64)`, canonical LID digits stripped of `@lid` and `:device`), `phone` (`VARCHAR(64)`, normalized client phone), `source` (`VARCHAR(32)`), `created_at`, `updated_at`. Unique: `uq_whatsapp_lid_mapping_line_lid (line_id, lid)`; Index: `ix_whatsapp_lid_mappings_line_phone (line_id, phone)`.
- `assignment_presets`: `id`, `label`, `kind` (`CHECK (kind IN ('fixed','until_next'))`), `duration` (seconds, nullable for `until_next`), `is_system`, `created_by`, `created_at`. Seeded with `Day`, `Week`, `Month`, `Until next assignment`.
- `assignment_batches`: `id`, `name`, `preset_id` (FK `assignment_presets.id ON DELETE SET NULL`), `starts_at`, `ends_at` (nullable for `until_next`), `status` (`CHECK (status IN ('active','expired','ended'))`, idx), `created_by` (FK `user_accounts.id`, idx), `idempotency_key` (`UNIQUE`), `created_at`.
- `batch_agents`: composite PK `(batch_id, agent_id)` (FKs cascade).
- `property_assignments`: `id`, `batch_id` (FK cascade, idx), `agent_id` (FK cascade), `property_id` (FK `central_properties.id` cascade), `starts_at`, `ends_at`, `status` (`CHECK (status IN ('active','expired','ended'))`), `notified_expired_at`, `created_at`. Unique: `uq_property_assignment_batch_agent_prop (batch_id, agent_id, property_id)`; Index: `ix_property_assignments_agent_prop_status_ends (agent_id, property_id, status, ends_at)`.
- `client_property_records`: append-only reach records (`id`, `client_id`, `property_id`, `agent_id`, `message_id` nullable, `channel`, `occurred_at` UTC, `batch_id` nullable, `was_assigned` bool, `client_name_snapshot`, `property_code_snapshot`, `property_title_snapshot`, `batch_name_snapshot`, `backfilled` bool default `false`, `created_at`). No cascading FKs so snapshots remain immutable after rename/delete. Unique: `uq_cpr_client_prop_agent_msg (client_id, property_id, agent_id, message_id)`; Indexes: `ix_cpr_batch_occurred`, `ix_cpr_agent_occurred`, `ix_cpr_property_occurred`.
- `offline_devices`: owner offline device registry (`id`, `user_id` FK `user_accounts.id` cascade, `device_id`, `label`, `last_seen_at`, `revoked_at`, `created_at`). Unique: `uq_offline_device_user_device (user_id, device_id)`.
- `account_change_requests`: durable developer-reviewed owner credential change requests (`id`, `account_id` FK `user_accounts.id` cascade idx, `change_type` `CHECK IN ('username','password')`, `old_value`, `new_value`, `proposed_password_hash` — Werkzeug hash only; zero plaintext stored in `app_secrets`, `status` `CHECK IN ('pending','approved','rejected')` idx, `requested_by_code`, `reviewed_by_code`, `requested_at`, `reviewed_at`). Partial unique: `uq_pending_account_change (account_id, change_type) WHERE status = 'pending'`.
- **Buyer Survey & Market-Intelligence Tables (Rev 31 `c2d3e4f5g6h7`)**:
  - `survey_tenants`: multi-tenant agency branding & scheduler config (`id`, `slug` `UNIQUE`, `name`, `logo_url`, `brand_color`, `working_hours_start`, `working_hours_end`, `holidays` `JSONB`, `hourly_send_limit`, `privacy_policy_url`, `surveys_enabled`, `created_at`, `updated_at`).
  - `areas`: seeded Egyptian real-estate locations (`id`, `governorate_en`, `governorate_ar`, `district_en`, `district_ar`, `name_en`, `name_ar`, `active`). Unique: `uq_areas_gov_dist_name`.
  - `survey_field_codes`: permanent versioned chip registry (`code` PK, `category`, `version`, `label_ar`, `sort_order`, `active`, `created_at`) guarded by PostgreSQL trigger `survey_field_codes_no_delete_or_rename` (blocks `DELETE` and renaming `code`).
  - `survey_opt_outs`: permanent STOP opt-out registry (`id`, `tenant_id` FK cascade, `buyer_hash` HMAC-SHA256, `opted_out_at`). Unique: `uq_survey_opt_out_tenant_buyer`.
  - `survey_sends`: scheduled/sent/completed survey instances (`id` UUID, `tenant_id`, `type` `S1|S2|S3`, `lead_id`, `conversation_id`, `viewing_id`, `agent_id`, `property_id`, `parent_send_id`, `buyer_hash`, `token_hash` `UNIQUE`, `trigger_at`, `scheduled_at`, `sent_at`, `expires_at`, `status`, `opted_out`, `error`, `created_at`). Zero phone numbers or chat text stored.
  - `survey_responses`: structured answers (`id`, `tenant_id`, `send_id` `UNIQUE`, `agent_id`, `property_id`, `area_id`, `buyer_hash`, `rating`, `reason_codes` `JSONB`, `note` max 140 chars, `source_channel`, `found_status`, `property_type`, `budget_band`, `match_with_description`, `price_opinion`, `next_step`, `answered_at`, `updated_at`).

### 8.2 WhatsApp Gateway Database Tables (`whatsapp_gateway/backend/models.py` — 4 Tables)
1. `agent_instances`: `id`, `agent_id`, `agent_name`, `phone_number`, `instance_name` (`UNIQUE`), `evolution_instance_id`, `avatar_url`, `socket_status` (default `CREATED`), `last_disconnect_code`, `last_disconnect_reason`, `last_bad_session_at`, `qr_code_base64`, `pairing_code`, `qr_updated_at`, `phone_battery`, `phone_plugged`, `phone_online`, `last_heartbeat_at`, `last_message_at`, `reconnect_attempts`, `next_retry_at`, `proxy_config`, `mirror_settings`, `settings_synced_at`, `created_at`, `updated_at`.
2. `mirrored_chats`: `id`, `instance_id` (FK cascade), `remote_jid`, `contact_name`, `profile_pic_url`, `is_group`, `unread_count`, `last_message_at`, `last_scanned_at`, `last_message_preview`, `last_message_from_me`, `lead_tag`, `created_at`, `updated_at`. Unique: `uq_mirrored_chat_instance_jid`.
3. `mirrored_messages`: `id`, `instance_id` (FK cascade), `chat_id` (FK cascade), `remote_jid`, `wa_message_id`, `from_me`, `sender_role` (`CUSTOMER|AGENT_PHONE|CRM_API`), `participant_jid`, `message_type`, `body`, `caption`, `media_url`, `media_mime_type`, `media_local_path`, `media_status` (`NONE|PENDING|PERSISTED|FAILED`), `quoted_wa_message_id`, `quoted_preview`, `ack_status`, `ack_code`, `sync_source` (`LIVE_WEBHOOK|ACTIVE_SCANNER_BACKFILL|HISTORY_SYNC|DEEP_HISTORY_PULL`), `is_deleted_on_phone`, `deleted_at`, `edit_history` (`JSONB`), `raw_payload` (`JSONB`), `message_timestamp`, `captured_at`. Unique: `uq_mirrored_msg_instance_wa_id`.
4. `sync_diagnostic_logs`: `id`, `instance_id` (FK cascade, nullable), `event_type`, `source`, `severity`, `status_code`, `latency_ms`, `message`, `payload` (`JSONB`), `created_at`.

### 8.3 Alembic Migration History (`migrations/versions/` — 32 Linear Revisions)
| # | Revision | Down Revision | Key Changes |
|---|---|---|---|
| 1 | `c3d93702cf48` | `None` | Initial schema (`user_accounts`, `id_counters`, `application_settings`, `audit_log`) + `audit_log_no_change` immutability trigger. |
| 2 | `64ac9dda3345` | `c3d93702cf48` | Phases 2–5 schema (17 core CRM, property, task, announcement, WhatsApp, lead, commission, AI tables). |
| 3 | `a63798978649` | `64ac9dda3345` | `developer` role + `uq_single_developer`, `app_secrets`, AI decision metadata, `inventory_entries.custom`. |
| 4 | `981ab34b9c46` | `a63798978649` | Per-agent WhatsApp lines (`agent_id`, `verified_at`, nullable `phone_number_id`). |
| 5 | `b7c1d2e3f4a5` | `981ab34b9c46` | `inventories.color` (`#2c5aa0`). |
| 6 | `c8d2e3f4a5b6` | `b7c1d2e3f4a5` | `custom_field_definitions.private` and `property_changes` table. |
| 7 | `d9e3f4a5b6c7` | `c8d2e3f4a5b6` | `tasks.kind` and `tasks.forward_history`. |
| 8 | `e0f4a5b6c7d8` | `d9e3f4a5b6c7` | Draft flags on properties/tasks/announcements + `central_properties.source`. |
| 9 | `f1a2b3c4d5e6` | `e0f4a5b6c7d8` | `link_preview_cache` table. |
| 10 | `g1b2c3d4e5f6` | `f1a2b3c4d5e6` | `central_properties.transaction` (`sale`/`rent`). |
| 11 | `h2c3d4e5f6a7` | `g1b2c3d4e5f6` | Adds `'processing'` to `ai_response_decisions.status`. |
| 12 | `i3d4e5f6a7b8` | `h2c3d4e5f6a7` | `announcement_recipients.cleared_at`. |
| 13 | `j4e5f6a7b8c9` | `i3d4e5f6a7b8` | 18 media lifecycle columns + `media_jobs`, `media_pending_deletions`, `maintenance_runs`. |
| 14 | `k5f6a7b8c9d0` | `j4e5f6a7b8c9` | AI run stage tracking + 10 property/access search indexes. |
| 15 | `l6g7h8i9j0k1` | `k5f6a7b8c9d0` | `customer_requirements` and `requirement_changes` tables. |
| 16 | `m7h8i9j0k1l2` | `l6g7h8i9j0k1` | Property commercial terms + `customer_requirements.address`. |
| 17 | `n8i9j0k1l2m3` | `m7h8i9j0k1l2` | Per-conversation `provider_message_id` uniqueness + `evolution_webhook_events`. |
| 18 | `p9j0k1l2m3n4` | `n8i9j0k1l2m3` | `facebook_posts` + `client_contacts.{primary_agent_id, agent_connected_at, connection_source}`. |
| 19 | `q0k1l2m3n4p5` | `p9j0k1l2m3n4` | `outbound_session_leases` and `outbound_jobs`. |
| 20 | `r1l2m3n4p5q6` | `q0k1l2m3n4p5` | Contact avatar metadata columns on `client_contacts`. |
| 21 | `s2m3n4p5q6r7` | `r1l2m3n4p5q6` | `system_events`, `sync_checkpoints`, `property_inquiries`, `link_preview_cache` retry cols. |
| 22 | `t3n4p5q6r7s8` | `s2m3n4p5q6r7` | `client_conflicts`, `viewings`, `counts_for_analytics`, widened phone cols (`64`), legacy backfill. |
| 23 | `u4o5q6r7s8t9` | `t3n4p5q6r7s8` | `whatsapp_lid_mappings` table for persistent per-line/per-agent WhatsApp LID -> phone resolution. |
| 24 | `v5p6r7s8t9u0` | `u4o5q6r7s8t9` | `central_properties.ad` Property Ad text and structured `activity_events.meta` JSONB payloads. |
| 25 | `w6q7s8t9u0v1` | `v5p6r7s8t9u0` | `assignment_presets`, `assignment_batches`, `batch_agents`, `property_assignments` tables + 4 seeded presets (Day/Week/Month/Until next assignment). |
| 26 | `x7r8t9u0v1w2` | `w6q7s8t9u0v1` | Append-only `client_property_records` table for Phase 5 Assigned Reach attribution and immutable snapshots. |
| 27 | `y8s9u0v1w2x3` | `x7r8t9u0v1w2` | `user_accounts.perm_version` + `messages.has_phone` / `messages.scanner_version` (indexed) for Read-Only Offline PWA snapshots. |
| 28 | `z9t0v1w2x3y4` | `y8s9u0v1w2x3` | Entity versioning (`version`, `updated_by`, `updated_at`, `deleted_at`) on `central_properties`, `client_contacts`, `customer_requirements`, `viewings`, `inventories`, `tasks` + append-only `change_log` table with `change_log_no_change` DB immutability trigger. |
| 29 | `a0u1w2x3y4z5` | `z9t0v1w2x3y4` | `offline_devices` table (`user_id`, `device_id`, `label`, `last_seen_at`, `revoked_at`) for owner offline device registry and remote wipe revocation. |
| 30 | `b1c2d3e4f5g6` | `a0u1w2x3y4z5` | `account_change_requests` table + partial unique `uq_pending_account_change` for developer-approved owner username/password changes. |
| 31 | `c2d3e4f5g6h7` | `b1c2d3e4f5g6` | Buyer survey & market-intelligence tables (`survey_tenants`, `areas`, `survey_field_codes` with immutability trigger `survey_field_codes_no_delete_or_rename`, `survey_opt_outs`, `survey_sends`, `survey_responses`), 49 seeded permanent chip codes, and Egyptian `areas` seed. |
| 32 | `d3e4f5g6h7i8` | `c2d3e4f5g6h7` | Adds `survey_tenants.s2_live_suggestions_enabled` (default `true`) and seeds full 3-level Egyptian neighborhoods (`governorate -> district -> neighborhood`) into `areas`. |

---

## 9. Frontend Reference

### 9.1 CRM SPA Architecture (`app/templates/index.html`, `app/static/js/`)
- **Zero-Bundler Native ESM**: `index.html` loads Google Fonts (`Geist`, `Geist Mono`, `IBM Plex Sans Arabic`), runs a synchronous pre-paint inline script (CSP SHA-256 allowlisted) to set `data-theme` and `<meta name="theme-color">` from `localStorage.getItem("theme") || "system"`, loads 4 stylesheets (`app.css`, `media.css`, `brand.css`, `mobile.css`), loads classic script `media.js` (`window.MMMedia`), and boots `<script type="module" src="/static/js/app.js">`.
- **Hash Routing (`routing.js` & `app.js`)**:
  - Format: `#<routeId>[/<param>][?<query>]`.
  - Per-route query strings are remembered in-memory and in `localStorage` (`mm.route_query.v1:<routeId>[/<subSegment>]`) and cleared on sign-in/sign-out.
  - Custom DOM events: `mm:before-route-leave`, `mm:route-query-change`, `mm:wa-subroute`, `mm:data-mutated` (emitted on every non-GET `api()` call), `mm:viewings-updated`, `mm:viewing-bubble-dock-refresh`, `mm:language-changed`, `mm:language-apply`, `mm:sign-out-requested`, `ag:chart-idle`.
- **Live Polling Cadences**:
  - Activity notifications (`work.js`): 15s + debounced 80ms on `mm:data-mutated`.
  - Viewing Bubble (`viewings.js`): 30s fetch + 30s local countdown tick (clock-drift adjusted via `server_now`).
  - Agents Analytics (`agents.js`): 10s when tab visible (pauses chart redraw during pointer/touch interaction).
  - WhatsApp Inbox (`whatsapp.js`): 8s (pauses thread refresh if media viewer is open or audio/video is playing); QR poll: 4s.
  - Developer Live Logs (`devlog.js`): 1.5s; Media Maintenance (`devmedia.js`): 2.5s while active.

### 9.2 Page & Feature Modules (`app/static/js/*.js`)
| Module | Routes / Scope | Key Exports & Responsibilities |
|---|---|---|
| `app.js` | Global shell, `#home` | `boot()`, login (`Enter` on username focuses password; failed login shakes invalid field(s) first before rendering error), forced password change, desktop sidebar / mobile header+drawer, role route filtering, global progressive image observer. |
| `api.js` | HTTP & UI helpers | `api()`, `upload()`, `uploadMedia()`, `uploadWithProgress()`, `setCsrf`/`getCsrf`, `esc`, `fmtDate`, `money`, `toast`, `drawer`, `confirmDialog`, `showFieldErrors`, `pager`, `debounce`, `savedColumns`/`savedDensity`. |
| `routing.js` | URL & query memory | `parseHash`, `buildHash`, `navigate`, `replaceRouteQuery`, `rememberRouteQuery`, `recallRouteQuery`, `clearRouteQueryMemory`, `syncQueryParams`, `queueWhatsAppDraft`, `consumeWhatsAppDraft`, `consumeWhatsAppDraftPayload`, `openWhatsAppWithDraft` (multi-value query params + WhatsApp text & property-media draft handoff). |
| `agents.js` | `#agents`, `#agents/<code>` | `renderAgents` — KPI cards, agents DataTable, 4 preset range buttons (`This week`/`This month`/`Last 6 months`/`This year`) + custom `DateRangePicker`, `AgentTimelineChart`, inquiry breakdown, and (for managers) embedded clients & viewings. |
| `workspace.js` | `#workspace`, `#inventories` | `renderWorkspace`, `renderInventories`, `loadFields`, `propertyView`, `openFields`, `propertyRowStatus` — HQ & sub-inventory DataTables, Property Ad (`ad`), Forward client picker dialog (with included property image/video preview strip & handoff), optional inventory picker on create, per-property `Inventories` dialog, visible inventory Delete buttons, density toggle, bulk publish/delete, XLSX export, AI property parser, core/custom field manager, media gallery. |
| `whatsapp.js` | `#whatsapp[/<id>\|/ai]` | `renderWhatsApp`, `parsedRows`, `decisionCard` — Evolution QR onboarding, desktop 2-pane & mobile `ClientList`/`ChatView`, image/video attachment composer (file picker, paste, drag-and-drop, preview tray), `consumeWhatsAppDraftPayload` text + property-media prefill & forwarding, waitlist popover, text/image/video message forwarding, anomaly modal, owner multi-inbox switcher, and AI approval/key/runs tab. |
| `clients.js` | `#clients[/<id>]` | `renderClients`, `renderAgentClientsAndViewingsSections` — Owner `#cl-owner-inbox` switcher (default `My clients`), 3 tabs (`All Clients`, `Assigned Clients`, `Waitlist Clients`), conditional `has_conflict` filter (shown only when open conflicts exist), open conflicts panel, bulk transfer modal, client profile with 5 KPIs, Waitlist fulfillment section with `Send` button, viewings, notes (`beforeunload` guard), unified paginated chat, inquiries. |
| `viewings.js` | Global overlay + modals | `mountViewingBubble`, `openViewingFormModal`, `openPostViewingModal`, `registerPostViewingAction`, `formatCairoDateAndTime`, `formatBubbleCountdown`. |
| `accounts.js` | `#accounts` (owner) | `renderAccounts` — Team accounts DataTable, bulk enable/disable, create/edit/permissions/reset-pw/delete drawer, owner saved-password reveal. |
| `admin.js` | `#audit` (owner) | `renderAudit` — Cursor-paginated audit log DataTable with area, actor, and Cairo date range filters. |
| `settings.js` | `#settings` (owner/agent) | `renderSettings`, `openWizard` — Delegates mobile (`<=1023px`) to `SettingsPage.js`; desktop language, theme, PWA install, WA lines, `mountCost`, owner password, and dual Evolution/Meta setup wizard. |
| `cost.js` | Inside `#settings` | `mountCost` — Meta Cloud API monthly USD estimate table (auto-hidden for Evolution provider). |
| `developer.js` | `#settings` (developer) | `renderDeveloper` — 17-section control panel (provider switch, WA lines, Bright Data tokens, AI limits/prompts/simulator, default permissions, announcements, accounts, lockout, media, logs). |
| `devmedia.js` | Inside dev `#settings` | `renderMediaSection`, `bytes` — Storage stats, maintenance dry-run/execute triggers, failed job retry, lifecycle settings. |
| `devlog.js` | Inside dev `#settings` | `renderLogSection` — Pauseable 1.5s live server log viewer with source/warning filters, copy, clear. |
| `updates.js` | `#updates` (developer) | `renderUpdatesAdmin` — Release notes CRUD (`mountPinnedUpdate` / `stopPinnedUpdate` are legacy unmounted). |
| `work.js` | Top-bar bell | `mountNotifications`, `stopNotifications` (`renderTasks` / `renderAnnouncements` are legacy unmounted). |
| `corechat.js` | Global floating widget | `mountCoreChat` — Stateless AI Copilot widget with 3-tier result cards, analytics tiles, starter chips, and overlap-avoiding edge docking. |
| `filters.js` | Reusable filter engine | `mountFilters`, `propertyControls`, `loadLocations`, `mountEgyptLocationFields`, `mountWaitlistLocationSelects`, `combobox` (including searchable multi-select dropdown `multiselect` & inline toggle `multipills` controls, progressive disclosure + removable chips). |
| `ui.js` | Form & menu upgrades | `installSelectAutoUpgrade` (custom desktop dropdown / mobile BottomSheet `<select>`), `showContextMenu`, `positionFloatingMenu`, `renderLinkPill`, `renderDescriptionBox`. |
| `media.js` | `window.MMMedia` | Classic script rendering WhatsApp media bubbles, waveform audio & video players, link/FB previews, reactions, >120-bubble dehydration, sticky date chip, and zoom/pan lightbox viewer. |
| `theme.js` | Theme controller | `initTheme`, `setThemePreference`, `subscribeTheme` (`system` / `dark` / `light`). |
| `pwa.js` | PWA lifecycle | `initPwa`, `clearOfflineDataCaches`, `createInstallAppControl` (update toast + iOS Add-to-Home-Screen guide). |
| `i18n.js` & `ar_dict.js` | Bilingual EN/AR | `t()`, `translateText()`, `applyDocumentLanguage()`, live `MutationObserver` DOM translator with `AR_EXACT` (~1,100+ phrases) and `AR_PATTERNS`. |

### 9.3 Vanilla DOM UI Component Library (`app/static/js/components/` — 32 Files)
- **Layout & Overlays**: `Overlay.js` (focus trap, ref-counted scroll lock, GPU touch/pointer swipe dismissal), `BottomSheet.js` (swipe down), `Drawer.js` (RTL-aware swipe left/right), `ConfirmSheet.js` (Promise boolean), `PageHeader.js` (sticky 56px mobile header), `SettingsPage.js` (mobile settings).
- **Inputs & Controls**: `Button.js` (`>=44×44` touch targets, `primary`/`ghost`/`destructive`), `Input.js` (`createInput`, `createSearchInput`, `createTextarea`), `SegmentedControl.js`, `AppearanceControl.js`, `DateRangePicker.js` (Saturday-first Cairo calendar + presets), `MediaUploadFlow.js` (dropzone + Ctrl+V paste + circular SVG upload progress rings + AbortController), `Switch.js` *(unused)*.
- **Data Display & Feedback**: `DataTableState.js` (headless search/filter/sort/pagination/column-order/bulk state), `DataTable.js` (responsive `<table>` `>=768px` with DnD columns & virtualization >500 rows / `ListRow` cards `<768px` with infinite scroll), `AgentTimelineChart.js` (SVG Fritsch-Carlson monotone cubic chart + outage bands + crosshair), `Avatar.js`, `Badge.js`, `ListRow.js` (480ms long-press), `Skeleton.js`, `EmptyState.js`, `ErrorState.js`, `Toast.js`, `OfflineBanner.js`, `PullToRefresh.js`, `icons.js` (~46 24×24 icons), `logo.js`.
- **Mobile WhatsApp**: `ClientList.js` (master list with pull-to-refresh & infinite scroll), `MessageBubble.js` (grouping + optimistic retry + long-press), `ChatView.js` (lazy-loaded detail view, sticky composer, offline queue, waitlist/assign BottomSheets, `wa.me` FAB).

### 9.4 Design Tokens, Theming, Breakpoints & RTL/i18n
- **Typography**: `--font-sans` (`Geist`, `IBM Plex Sans Arabic`, system sans), `--font-mono` (`Geist Mono`); radii `--radius-sm: 6px`, `--radius-md: 8px`, `--radius-lg: 12px`.
- **Dark Theme (`[data-theme="dark"]`)**: `--bg-app: #08090A`, `--side: #0F1011`, `--card: #141516`, `--bg-raised: #191A1B`, `--text: #F7F8F8`, `--text-secondary: #8A8F98`, `--accent: #4328EB`, `--accent-text: #8B75FF`, `--success: #34D399`, `--warn: #F59E0B`, `--danger: #EF4444`.
- **Light Theme (`[data-theme="light"]`)**: `--bg-app: #FFFFFF`, `--side: #FBFBFB`, `--card: #F7F8F8`, `--text: #0F1115`, `--text-secondary: #5C626E`, `--accent: #4328EB`, `--accent-hover: #351DC7`.
- **Responsive Breakpoints**: `1023px` (desktop sidebar vs mobile header/drawer/WhatsApp/Settings), `960px` (Agents KPI 4->2 cols), `900px` (Client detail stack), `800px` (Desktop WA 2-pane collapse), `768px` (`DataTable` `<table>` vs mobile `ListRow` cards), `640px`/`520px` (filter & picker stacking).
- **RTL & Bilingual Handling**: `applyDocumentLanguage("ar")` sets `<html lang="ar" dir="rtl">` and `<body class="rtl" dir="rtl">`, runs `MutationObserver` text/attribute translation (skipping user content selectors `.mm-text`, `pre`, `.dev-log`), uses `<bdi dir="auto">` for phone numbers/codes, flips directional icons (`.m-icon-flip-rtl`), and keeps `AgentTimelineChart` SVG `dir="ltr"`.
- **PWA (`sw.js` `v88`)**: Pre-caches the static app shell only (HTML `/`, `/offline.html`, `/manifest.webmanifest`, all static JS/CSS/icons/data including `dataLayer.js`, `offlineStore.js`, `ownerCrypto.js`, `components/PrivateValue.js`, `survey.css`, and `survey.js`, CoreBrain assets, and self-hosted `Lexend`, `Readex Pro`, & `IBM Plex Mono` WOFF2 fonts) into a single versioned cache (`corecrm-shell-v88`). Strictly ignores all `/api/` and non-GET requests (no API caching in SW; legacy `corecrm-api-*` caches purged on activate). New SW versions stay in `waiting` until the user confirms `"New version available. Refresh."` (`SKIP_WAITING`), preventing mixed old/new assets.

### 9.5 WhatsApp Gateway Frontend (`whatsapp_gateway/frontend/`)
- React 19.3 + TypeScript 5.6 + Vite 5.4 + Tailwind CSS v4.3 SPA served by Nginx 1.27 Alpine on port `5173`.
- Single page (`DevMonitorPage.tsx`, 866 lines) with role switcher (`DEV`/`OWNER`/`AGENT`), agent line health matrix (24h parity & sleep state), 3-pane split view (mirrored chats, messages with raw payload toggle & media proxy, live Redis SSE firehose), QR/pairing & provisioning modals, using frosted glass primitives (`GlassCard`, `AnimatedButton`, `FloatingLabelInput`, `StatusBadge`).

### 9.6 Incoming-Message Notifications (`app/static/js/notifications.js`)
- **Module Location**: `app/static/js/notifications.js` (pre-cached in `app/static/sw.js`, `CACHE_VERSION = "v64"`), styled in `app/static/css/app.css` using existing tokens and logical CSS properties only.
- **Waitlist Fulfillment Toasts & Bell Actions**: `ingestActivityEvents()` turns unread `waitlist.fulfilled` activity events into in-app toasts (keyed `event:<id>`, protected from WhatsApp read-sync eviction) with an always-visible `Send` button (`sendWaitlistFulfilledEvent()`); the bell dropdown in `work.js` renders the same `Send` button, which marks the event read (`POST /api/activity/read`) and opens the client's WhatsApp chat prefilled with the matching Property Ad.
- **Events & Channels Handled (No New Polling Loops)**:
  - Reuses existing `GET /api/activity` 15s poll (`app/static/js/work.js`, plus immediate refresh on `visibilitychange`, enriched in `app/workflow.py` with `whatsapp_unread`, `incoming_messages` including owner `agent_code` + scoped `avatar_url`, and authoritative `unread_conversation_ids`) and existing 8s WhatsApp list polls (`app/static/js/whatsapp.js`).
  - For owners, `_incoming_whatsapp_summary()` queries the union of the owner's own dedicated WhatsApp line(s), chats directly assigned to the owner, and unassigned shared-line chats — so incoming WhatsApp notifications appear on every CRM route (`#home`, `#clients`, `#workspace`, etc.) without needing to open `#whatsapp` first.
  - Uses `BroadcastChannel("corecrm-notifications")` (`focus`, `seen`, `chat_read`, `prefs_updated`, `logout`) so only the visible/focused tab shows toasts/sound and reading a chat in one tab dismisses toasts/system alerts across all tabs.
  - Automatically dismisses open in-app toasts, overflow items, and both Service Worker and direct browser `Notification` alerts whenever a conversation disappears from `unread_conversation_ids` (or appears in `readChatIds` / `totalUnread === 0`) — keeping notifications synchronized when messages are read or replied to on native WhatsApp or in CoreCRM.
  - Handles Service Worker `notificationclick` (`app/static/sw.js`) -> `OPEN_CHAT` message (`{chatId, agentCode}`) and in-page `mm:wa-subroute` navigation (both mobile and desktop) to focus/open `#whatsapp/<chatId>?agent=<agentCode>`.
- **Settings Keys**:
  - Persisted per user in `user_accounts.settings["notifications"]` via `PATCH /api/auth/notifications` (and mirrored locally in `localStorage` under `mm.notif_prefs.v1:<account_code>`): `in_app` (`true`), `system` (`true`), `sound` (`false` by default, 3s throttle), `show_preview` (`true`), `dnd` (`false`), `muted_chats` (`{ "<chatId>": "<isoUntil>" | "always" }`).
  - Soft permission prompt state stored per user in `localStorage` under `mm.notif_prompted.v1:<account_code>` (triggered only on first chat open, never on page load).
- **Rules (When to Notify / When Not To)**:
  - **Notify on**: New inbound (`direction === "in"`) messages in conversations visible to the user (`whatsapp.view_assigned`), deduplicated by `message.id`. Max 3 visible toasts (newest on top, same-chat coalesced, `+N more` overflow row), 6s auto-dismiss paused on hover/focus/touch/typing, `<768px` positioned below `env(safe-area-inset-top)`. Reconnect/catch-up batches with `>3` missed messages collapse into one summary toast.
  - **Never notify on**: Outgoing messages, initial login baseline hydration, history sync (`is_historical`), messages already read or superseded by a native WhatsApp agent reply (`already_read` / `reconcile_conversation_read_state`), edits (`meta.edited`), deletions (`meta.deleted_on_whatsapp`), reactions, muted chats, or DND (badges still update). When actively viewing that chat: at bottom = no toast; scrolled up = in-chat `.nt-new-msgs-pill` (`"N new messages ↓"`) instead of a toast. Cleared completely on logout.

---

## 10. Configuration & Environment

> **Security Policy**: Only environment variable names, defaults, and purposes are documented below. Actual secret values are never stored in documentation or logs.

### 10.1 Main CRM Environment Variables (`.env.example`, `app/`)
| Variable | Default | Purpose |
|---|---|---|
| `DATABASE_URL` | *(required)* | PostgreSQL connection URI (`postgresql+psycopg://...`; SQLite rejected). |
| `TEST_DATABASE_URL` | `postgresql+psycopg://mm:1@localhost:5432/mm_properties_test` (`conftest.py`) | Separate PostgreSQL DB for `pytest` (must differ from `DATABASE_URL`). |
| `SECRET_KEY` | Auto-generated in `instance/.secret_key` (`0600`) | Flask session signing & fallback key for `secrets_store.py`. |
| `MM_SECRETS_KEY` | Falls back to `SECRET_KEY` | Optional dedicated key for PBKDF2-Fernet `app_secrets` encryption. |
| `MM_HOST` / `MM_PORT` | `0.0.0.0` (`run.py`) / `127.0.0.1` (`.env.example`) / `5000` | Server listen host and port (`desktop/main.py` defaults to ephemeral `0`). |
| `MM_COOKIE_SECURE` | `0` | Set to `1` when served behind HTTPS to set `Secure` flag on session cookie. |
| `MM_AUTO_MIGRATE` | `1` | Run `flask_migrate.upgrade()` automatically on startup. |
| `MM_MEDIA_DIR` | `<instance_path>/media` | Local directory for property media, WhatsApp media, thumbnails, and avatars. |
| `MM_DISABLE_WORKER` | `0` | Set to `1` to disable `mm-worker` and `mm-media-worker` background threads. |
| `MM_LOG_LEVEL` | `INFO` | Root Python log level (`DEBUG` enables per-image encoding details). |
| `MM_TRACE_API` | `1` | Set to `0` to disable `app/api_trace.py` outgoing HTTP request tracing. |
| `MM_DOCKER_HOST_ALIAS` | Auto-detected | Override Docker host alias when constructing Evolution webhook URLs. |
| `WHATSAPP_ACCESS_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_VERIFY_TOKEN`, `META_APP_SECRET` | `""` | Env fallbacks for encrypted `app_secrets` Meta WhatsApp Cloud API credentials. |
| `WHATSAPP_API_VERSION` | `v26.0` (code) / `v21.0` (`.env.example`) | Meta Graph API version. |
| `WHATSAPP_MEDIA_MAX_MB` | `16` | Max inbound WhatsApp media download size in MiB. |
| `GEMINI_API_KEY`, `GEMINI_MODEL` | `""` | Env fallbacks for Google Gemini API key and preferred model ID. |
| `EVOLUTION_API_BASE_URL`, `EVOLUTION_API_KEY`, `WEBHOOK_SHARED_SECRET`, `EVOLUTION_CRM_WEBHOOK_URL` | `http://127.0.0.1:8080`, `""`, `""`, auto | Evolution API v2 connection, auth, and webhook callback settings. |
| `EVOLUTION_IDLE_SLEEP_SECONDS` / `EVOLUTION_AWAKE_SYNC_INTERVAL_SECONDS` / `EVOLUTION_SLEEPING_SYNC_INTERVAL_SECONDS` / `EVOLUTION_WEBHOOK_REPAIR_INTERVAL_SECONDS` | `600` / `60` / `1800` / `3600` | Evolution auto-sleep polling & webhook repair intervals. |
| `EVOLUTION_SYNC_FULL_HISTORY` / `EVOLUTION_MAX_HISTORY_DAYS` | `false` / `2.0` | Evolution history sync scope and cutoff window. |
| `REDIS_URL` | `""` | Optional Redis connection for 24h Evolution JID/instance routing cache. |
| `STORE_MESSAGES` | `""` | When `"false"`, empty Evolution `findMessages` does not prove absence during crash reconciliation. |
| `BRIGHTDATA_TOKENS` (aliases `BRIGHTDATA_API_TOKEN`, `BRIGHTDATA_TOKEN`) | `""` | Comma-separated Bright Data bearer tokens for ordered failover. |
| `BRIGHTDATA_DATASET_ID`, `BRIGHTDATA_API_BASE_URL`, `BRIGHTDATA_TIMEOUT_SECONDS`, `BRIGHTDATA_POLL_TIMEOUT_SECONDS`, `BRIGHTDATA_POLL_INTERVAL_SECONDS`, `BRIGHTDATA_MAX_POLL_ATTEMPTS`, `BRIGHTDATA_TOKEN_COOLDOWN_SECONDS` | `gd_lyclm1571iy3mv57zw`, `https://api.brightdata.com`, `75` (code)/`30` (`.env.example`), `120`, `3`, `30`, `300` | Bright Data Datasets v3 scraping, async polling, and token cooldown tuning. |
| `OUTBOUND_*` (49 variables in `app/outbound_config.py`) | See `OutboundConfig` | Lease TTL, reconcile window, batch size, heartbeat, retry backoff, circuit breaker threshold (`3`), 24h/recency windows, hourly/daily caps, 7-day warm-up ramp, Cairo quiet hours, max links, read/typing pacing delays, similarity threshold, and anomaly thresholds. Overridable via `application_settings` (`outbound_*`). |

### 10.2 WhatsApp Gateway Environment Variables (`whatsapp_gateway/.env.example`, `.env`, `.env.production`)
- **Database & Cache**: `POSTGRES_USER`, `POSTGRES_PASSWORD`, `CRM_DATABASE_URL`, `EVOLUTION_DATABASE_URL`, `DATABASE_ENABLED`, `DATABASE_PROVIDER`, `DATABASE_CONNECTION_URI`, `DATABASE_CONNECTION_CLIENT_NAME`, `DATABASE_SAVE_DATA_*`, `REDIS_PASSWORD`, `REDIS_URL`, `CACHE_REDIS_ENABLED`, `CACHE_REDIS_URI`, `CACHE_REDIS_PREFIX_KEY`, `CACHE_REDIS_SAVE_INSTANCES`, `CACHE_REDIS_TTL`, `CACHE_LOCAL_ENABLED`, `CELERY_BROKER_URL`, `CELERY_RESULT_BACKEND`.
- **Evolution & Gateway Runtime**: `AUTHENTICATION_TYPE`, `AUTHENTICATION_API_KEY`, `AUTHENTICATION_EXPOSE_IN_FETCH_INSTANCES`, `EVOLUTION_API_BASE_URL`, `EVOLUTION_API_KEY`, `EVOLUTION_CONTAINER_NAME`, `EVOLUTION_MEM_CAP_MB`, `EVOLUTION_MEM_THRESHOLD_PCT`, `EVOLUTION_RETENTION_DAYS` (note: `.env.example` also lists `RETENTION_DAYS`), `FLASK_SECRET_KEY`, `WEBHOOK_SHARED_SECRET`, `DEV_CONSOLE_API_KEY`, `INTERNAL_WEBHOOK_BASE_URL`, `MEDIA_STORAGE_DIR`, `NODE_OPTIONS` (`--max-old-space-size=1536`), `SERVER_TYPE`, `SERVER_PORT`, `SERVER_URL`, `CORS_ORIGINS`, `CONFIG_SESSION_PHONE_CLIENT`, `CONFIG_SESSION_PHONE_NAME`, `CONFIG_SESSION_PHONE_VERSION`, `DEL_INSTANCE`, `DEL_TEMP_INSTANCES`, `QRCODE_LIMIT`, `EVENT_EMITTER_MAX_LISTENERS`, `STORE_MESSAGES`, `STORE_CONTACTS`, `STORE_CHATS`, `SYNC_FULL_HISTORY`, `IGNORE_GROUPS`, `WEBHOOK_BASE64`, `WEBHOOK_GLOBAL_*`, `WEBHOOK_EVENTS_*`, `WEBHOOK_REQUEST_TIMEOUT_MS`, `WEBHOOK_RETRY_MAX_ATTEMPTS`, `ON_DEMAND_MEDIA_ONLY`, `GAP_SCAN_TOP_CHATS`, `GAP_SCAN_MESSAGES_PER_CHAT`.

### 10.3 Secrets Handling
- UI-entered credentials (`gemini_api_key`, `whatsapp_*`, `wa_line_*`, `evolution_api_key`, `evolution_webhook_secret`, `brightdata_tokens`, `agent_pw:<code>`) are stored in PostgreSQL `app_secrets` encrypted via Fernet (`PBKDF2-HMAC-SHA256`, 100k iterations from `MM_SECRETS_KEY` or `SECRET_KEY`).
- `services.audit()` recursively scrubs any dictionary key containing `password`, `token`, `secret`, `hash`, or `key` before inserting into `audit_log`.
- `api_trace.py` strips query strings and HTTP headers from all logged requests.

---

## 11. Build, Run, Test, Deploy

### 11.1 Local Setup & Running the Main CRM
```bash
# 1. Create virtualenv & install dependencies
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# 2. Configure environment (PostgreSQL required)
cp .env.example .env   # Edit DATABASE_URL and TEST_DATABASE_URL

# 3. Run production-style Waitress server (auto-migrates & creates Admin/Admin on first run)
python run.py

# 4. Run Flask debug server with reloader (worker disabled in reloader parent)
python run.py --debug

# 5. Run PyWebView Desktop App (or --check for headless diagnostic)
python desktop/main.py
python desktop/main.py --check
```

### 11.2 Flask CLI Commands (`flask --app run <command>`)
```bash
flask --app run db upgrade                     # Apply Alembic migrations
flask --app run init-owner                     # Idempotently bootstrap Owner (Admin/Admin)
flask --app run create-developer               # Create singleton developer account (interactive)
flask --app run reset-owner-password           # Recover owner password from server console
flask --app run check-config                   # Run ops.config_report() health checks
flask --app run backup --out backups           # pg_dump + media tar.gz + secret key + SHA-256 manifest
flask --app run restore backups/mm-*.dump --yes # Checksum-verified restore
flask --app run rebuild-agent-analytics --reset # Rebuild PropertyInquiry & SyncCheckpoint from messages
```

### 11.3 Demo Data Seeders
```bash
python seed_intense_data.py              # Visual demo dataset with procedural Pillow images
python scripts/seed_full_year_demo.py    # Destructive 1-year realistic dataset (~235k+ messages; auto-backs up first)
```

### 11.4 Running Tests
```bash
# Full CRM pytest suite (requires PostgreSQL TEST_DATABASE_URL)
export TEST_DATABASE_URL=postgresql+psycopg://mm:1@localhost:5432/mm_properties_test
pytest

# Media lifecycle & maintenance tests (skipped unless TEST_DATABASE_URL is explicitly exported)
pytest tests/test_media_lifecycle.py tests/test_media_maintenance.py

# Frontend Node unit tests (no browser required)
node --test tests/ui/test_agents_chart.mjs tests/ui/test_agents_routing.mjs tests/ui/test_datatable_filtering.mjs tests/ui/test_viewings_registry.mjs

# WhatsApp Gateway backend tests (SQLite)
pytest whatsapp_gateway/tests/test_mirror_gateway.py

# WhatsApp Gateway frontend typecheck & build
cd whatsapp_gateway/frontend && npm install && npm run build
```

### 11.5 Docker & Production Deployment
```bash
# Start WhatsApp Gateway + Evolution API v2.3.8 (patched Baileys 7.0.0-rc14) + Redis + Gateway Postgres + Dev Monitor UI
# Works identically from the repo root or whatsapp_gateway/ (pinned project name: whatsapp_gateway)
docker compose up -d --build
```
- **Path-Move & Copy Resilience**: Both `docker-compose.yml` and `whatsapp_gateway/docker-compose.yml` pin `name: whatsapp_gateway` and use named Docker volumes only (no host bind mounts on Postgres or `backend-router`), so copying or renaming the repository directory will not break container restarts or split volumes. Rebuild `backend-router` or `evolution-api` with `docker compose up -d --build` after editing `whatsapp_gateway/backend/` or `whatsapp_gateway/evolution/`.
- **Evolution Pairing & Connection Safeguards**:
  - `whatsapp_gateway/evolution/Dockerfile` builds on `evoapicloud/evolution-api:v2.3.8`, upgrades `baileys` to `7.0.0-rc14`, and applies `patches/baileys+7.0.0-rc14.patch` (handling `<notification type="companion_reg_refresh">`, guarding `link_code_companion_reg`, and acking `<status>` stanzas), with `NODE_OPTIONS="--max-old-space-size=1536 --dns-result-order=ipv4first"` so IPv6 routing issues cannot block WhatsApp WebSockets.
  - `WEBHOOK_GLOBAL_ENABLED=false` in `whatsapp_gateway/.env.production` / `.env` prevents unauthenticated global webhook `401` retry storms against `backend-router`; CoreCRM and `whatsapp_gateway` both register per-instance webhooks carrying `x-webhook-secret`.
  - `app/integrations/evolution.py` automatically wipes stale `401/403/411` or `refused` Evolution instances before provisioning, waits for Evolution's async `remove.instance` Prisma cleanup via `_delete_remote_instance()` (plus retries transient `Webhook_instanceId_fkey` races on `POST /instance/create`), clears expired QR caches on `QRCODE_LIMIT` (`statusCode: 500`), restarts exhausted sessions on manual QR refresh, and cleans up Evolution instances when an agent is soft-deleted (`services.delete_account()`).
  - `app/ops.py` (`config_report()`) and `run.py` report live Evolution API reachability at startup when `whatsapp_provider == "evolution"` (warning with `docker compose up -d` hint if unreachable).
- **Evolution LID vs. Phone Split Bug & Safeguards**:
  - **Root cause**: Evolution API v2.3.8 rewrites `c.key.remoteJid = c.key.remoteJidAlt` before emitting `messages.upsert` whenever `remoteJidAlt` is present (e.g., all linked-phone `fromMe: true` echoes via Baileys `peer_recipient_pn`), discarding the original `@lid`. For contacts whose inbound (`fromMe: false`) WhatsApp LID stanzas omit `sender_pn`, `remoteJidAlt` is absent, so inbound webhooks arrive as `<lid>@lid` while outbound echoes arrive as `<phone>@s.whatsapp.net`. Previously CoreCRM only checked `remoteJidAlt`/`senderPn` and Redis (`REDIS_URL` unset by default), causing split `lid:<agent>:<digits>` vs. `<phone>` conversations.
  - **CoreCRM fix (without modifying Evolution/Baileys)**: Persistent per-line/per-agent `whatsapp_lid_mappings` table (`u4o5q6r7s8t9`) checked by `_resolve_phone_from_record()` before Redis or `lid:...` fallback. Deterministic mappings (never by `pushName` alone, and guarding against mapping the line's own `wa_line_<id>_self_lid` or `display_number`) are learned automatically from dual-JID payloads (`remoteJidAlt`/`senderPn`/`CONTACTS_*`/`CHATS_*`), quoted `contextInfo.stanzaId`/`participant`, shared `provider_message_id`s across `MESSAGES_UPSERT`/`MESSAGES_SET`/`findMessages`, and `MESSAGES_UPDATE` ACKs (stripping `:device@lid` suffixes). Learning a mapping automatically merges or renames any existing `lid:` contact/conversation into the phone-keyed conversation via `clients_service.merge_lid_contact_into_phone()` (handling `uq_msg_conv_provider_id` duplicate message collisions and all FKs).
  - **Reconciliation script**: `python scripts/merge_split_lid_conversations.py --dry-run` (preview) / `python scripts/merge_split_lid_conversations.py` (apply, idempotent) backfills historical mappings and merges pre-existing split pairs.
- **Windows / WSL2 8 GB Host Tuning**:
  1. Run `infra/windows/apply-wsl-limits.ps1` (installs `5GB` RAM / `2GB` swap `.wslconfig`), then `wsl --shutdown` and restart Docker Desktop.
  2. Run `infra/windows/register-scheduled-task.ps1` to register the daily `04:00 AM` Evolution V8 heap restart task (`restart-evolution.ps1`).
- **CI/CD**: No CI/CD pipeline files currently exist in the repository.

---

## 12. Design Principles

1. **PostgreSQL-Native Correctness**: Concurrency safety relies on database primitives rather than brittle in-process locks — `pg_advisory_xact_lock` for owner bootstrap, settings updates, and outbound session claims; `SELECT ... FOR UPDATE SKIP LOCKED` for multi-worker AI/media/link/outbound queues; `INSERT ... ON CONFLICT DO NOTHING/UPDATE` for atomic IDs and client registration; partial unique indexes for singleton roles and active maintenance runs; and a DB trigger enforcing `audit_log` immutability.
2. **Immutable Identifiers & Auditability**: Account codes (`A001`), central property codes (`A001-AAA-000001`), and inventory entry codes are permanently reserved (`property_id_reservations`) and never reused after soft deletion. Every central property edit writes a `property_changes` diff; every WhatsApp message edit/revoke preserves history in `meta` rather than erasing records.
3. **Defense-in-Depth Security & Privacy**: Every request re-validates `UserAccount.status` and `session_version`; CSRF tokens use `hmac.compare_digest`; webhooks verify HMAC-SHA256 or shared secrets; outbound link fetching pins DNS-resolved global IPs over HTTPS port 443 to prevent SSRF; private property fields are stripped before serialization to agents, XLSX exports, or Gemini prompts; audit summaries and API traces automatically redact secrets.
4. **Anti-Ban WhatsApp Resilience**: Outbound sending is strictly serialized per session (`OutboundSessionLease`), protected by 7-day warm-up caps, Cairo quiet hours, content similarity variation, anomaly detection, human-like read/typing pacing, and crash reconciliation (`uncertain` state never blindly re-sent).
5. **Graceful Degradation & Offline Readiness**: AI search uses cached feasibility checks and progressive relaxation (`±10%` -> `±20%` -> `±30%`); CoreChat and AI parsing both provide deterministic Arabic/English rule-based fallbacks when Gemini is unreachable; the CRM SPA operates as an offline-capable PWA with network-first API caching and optimistic mobile chat queues.
6. **Zero-Build Simplicity (CRM Frontend) & Bilingual RTL First**: The main CRM frontend avoids bundler overhead by shipping native ES modules and CSS custom properties, supporting live Dark/Light theming, desktop-to-mobile responsive adaptation (`DataTable` `<table>` <-> `ListRow` cards), and full English/Arabic RTL support with `Africa/Cairo` calendar semantics.

---

## 13. Code Habits & Conventions (Observed)

### 13.1 Naming & File Layout
- **Python**: `snake_case` for modules, functions, variables, and DB columns; `PascalCase` for SQLAlchemy models, Pydantic schemas, and exception classes; `UPPER_SNAKE_CASE` for module constants; leading underscore (`_helper`) for module-private functions.
- **Database Constraints & Indexes**: Explicit prefixes — `ck_<entity>_<field>` (CheckConstraint), `uq_<entity>_<cols>` (UniqueConstraint / partial unique index), `ix_<entity>_<cols>` (Index).
- **JavaScript**: `camelCase` for functions/variables, `PascalCase` for component filenames (`DataTable.js`, `BottomSheet.js`, `ChatView.js`) and factory prefixes `create*` (`createButton`, `createDataTable`), `render*` for route/view renderers (`renderWorkspace`, `renderClients`), `mount*` for persistent shell overlays (`mountCoreChat`, `mountViewingBubble`, `mountNotifications`).
- **CSS**: Class prefixes group subsystems — `.m-*` (mobile shell & primitives), `.dt-*` (DataTable), `.ag-*` (Agents analytics), `.wa-*` / `.mm-*` (WhatsApp & media), `.cc-*` (CoreChat), `.cl-*` (Clients), `.vw-*` (Viewings).

### 13.2 Thin Routes & Atomic Service Transactions
Routes parse JSON/query args and delegate to service functions that validate, mutate, write `audit()`, and `db.session.commit()` atomically. Errors raise `ApiError` and let `app/errors.py` roll back the session.

```python
# app/services.py (lines 164-170) — Atomic PostgreSQL ID allocator
def allocate_id(scope):
    """Atomic, never-decreasing counter. The row lock is held until the caller commits,
    so concurrent callers are serialized and no value is ever handed out twice."""
    return db.session.execute(
        text("INSERT INTO id_counters (scope, last_value) VALUES (:s, 1) "
             "ON CONFLICT (scope) DO UPDATE SET last_value = id_counters.last_value + 1 "
             "RETURNING last_value"), {"s": scope}).scalar_one()
```

### 13.3 Validation & Uniform Error Handling
Service functions accumulate field errors in an `errors = {}` dict and raise a single `400 validation_failed` via `_fail(errors)`:

```python
# app/services.py (lines 202-211)
def _fail(errors):
    raise ApiError(400, "validation_failed", "Check the highlighted fields.", errors)

def check_password(value, errors, field="password"):
    if not isinstance(value, str) or len(value) < 8:
        errors[field] = "Use at least 8 characters."
    elif len(value) > 128:
        errors[field] = "Use at most 128 characters."
```

### 13.4 Concurrency, Locking & Background Workers
- Transactional advisory locks (`pg_advisory_xact_lock`) serialize critical read-modify-write paths (`services.update_setting`, `services.bootstrap_owner`, `outbound_queue.claim_next_job_for_session`).
- Queue workers claim rows with `with_for_update(skip_locked=True)` (`ai.claim_run`, `link_analysis.process_pending`, `media_lifecycle._claim`, `outbound_queue.claim_next_job_for_session`).
- Background threads wrap every pass in `with self.app.app_context():` so SQLAlchemy sessions are cleanly released on exit, and apply exponential backoff capped at 60s on unhandled exceptions (`app/worker.py`).

### 13.5 Lazy Imports to Break Circular Dependencies
Service modules frequently import sibling modules lazily inside function bodies (e.g. `from . import secrets_store`, `from .integrations import evolution`, `from .excel import build_xlsx_bytes`) to avoid circular import cycles at app startup.

### 13.6 Logging & Secret Scrubbing
- Operational loggers use the `mm.*` namespace (`mm.api`, `mm.media`, `mm.maintenance`) so `app/log_buffer.py` automatically streams them to Developer Settings without capturing third-party noise.
- `services.audit()` runs `_scrub()` on every `summary` payload, replacing any key containing `password`, `token`, `secret`, `hash`, or `key` with `"[redacted]"`.

### 13.7 Frontend Vanilla DOM & Event-Driven Sync
- Components construct DOM nodes imperatively (`document.createElement`) and escape interpolated strings with `esc()` from `api.js`.
- Every non-GET `api()` call dispatches `mm:data-mutated`, allowing independent live widgets (`mountNotifications`, `mountViewingBubble`, `agents.js`) to refresh without tight coupling.
- Long-running views clean up timers/listeners on `mm:before-route-leave`, and `app.js` clones `#view` (`view.cloneNode(false)`) on route transitions to guarantee zero leaked listeners.

---

## 14. Integrations & Dependencies

### 14.1 External Services & APIs
| Service | Client Module | Purpose & Key Mechanics |
|---|---|---|
| **Google Gemini API (`v1beta`)** | `app/integrations/gemini.py` | Powers (1) WhatsApp AI intent/criteria parsing & reply generation (`ai.py`, `ai_presenter.py`), (2) CoreChat stateless tool-calling copilot (`corechat/copilot.py`, `corechat/interpreter.py`), (3) HQ AI property-post parser (`properties.py`), and (4) outbound reply phrasing regeneration (`outbound_queue.py`). Protected by `AICircuitBreaker` (5 failures -> 30s cooldown) and deterministic fallbacks. |
| **Meta WhatsApp Business Cloud API** | `app/integrations/whatsapp.py` | Official WhatsApp provider (`whatsapp_provider="official"`): HMAC-SHA256 webhook verification, shared company line & per-agent dedicated lines, text/template sending, streamed media downloads, WABA app subscription diagnostics. |
| **Evolution API v2 (`v2.3.8`, patched Baileys `7.0.0-rc14`)** | `app/integrations/evolution.py` & `whatsapp_gateway/backend/evolution_client.py` | Self-hosted WhatsApp Web mirror (`whatsapp_provider="evolution"`): QR pairing, passive mirroring, Baileys container unwrapping, `@lid` routing, auto-sleep resource control, sudden-break recovery, on-demand media & PFP sync, durable webhook ledger. |
| **Bright Data Datasets v3** | `app/integrations/brightdata.py` | Batch-scrapes Facebook property post URLs extracted from WhatsApp `contextInfo` / message bodies (`dataset_id=gd_lyclm1571iy3mv57zw`), supporting sync & `202` async snapshot polling, NDJSON fallback, and ordered multi-token failover with 300s cooldowns. |
| **Public Web (HTTPS Link Previews)** | `app/link_analysis.py` | SSRF-hardened IP-pinned HTTPS (port 443, global IPs only) metadata & thumbnail fetcher for non-Facebook URLs shared in WhatsApp messages. |
| **Google Fonts** | `app/templates/index.html`, `app/static/sw.js` | Loads `Geist`, `Geist Mono`, and `IBM Plex Sans Arabic` (cached cache-first by `sw.js`). |

### 14.2 Main CRM Python Dependencies (`requirements.txt`)
| Package | Version Spec | Purpose |
|---|---|---|
| `Flask` | `>=3.1,<4` | WSGI web framework, blueprints, sessions, Jinja2 template rendering. |
| `Flask-SQLAlchemy` | `>=3.1,<4` | SQLAlchemy integration with Flask app context and session lifecycle. |
| `Flask-Migrate` | `>=4.1,<5` | Alembic schema migration CLI and startup `upgrade()`. |
| `SQLAlchemy` | `>=2.0,<3` | ORM models, PostgreSQL dialect (`JSONB`, `UUID`, `ON CONFLICT`, `SKIP LOCKED`). |
| `psycopg[binary]` | `>=3.2,<4` | PostgreSQL v3 DBAPI driver. |
| `python-dotenv` | `>=1.0` | Loads `.env` into process environment at startup. |
| `waitress` | `>=3.0` | Production multi-threaded pure-Python WSGI server (`run.py`, `desktop/main.py`). |
| `orjson` | `>=3.10` | High-speed JSON parsing for Evolution webhook payloads. |
| `redis` | `>=6.1.0` | Optional Redis client for 24h Evolution JID/instance routing cache. |
| `pywebview` | `>=5.0` | Optional native desktop window wrapper (`desktop/main.py`). |
| `pytest` | `>=8.0` | Automated backend test runner. |
| `requests` | `>=2.31` | Outgoing HTTP client for Gemini, Meta, Evolution, Bright Data (traced by `api_trace.py`). |
| `pydantic` | `>=2.5` | Strict v2 schemas for AI parsing (`ai_parser.py`, `ai_presenter.py`) and CoreChat (`corechat/schema.py`). |
| `cryptography` | `>=42` | Fernet symmetric encryption for `app_secrets` (`secrets_store.py`). |
| `Pillow` | `>=10.0` | Image decoding, EXIF stripping, AVIF/WebP/JPEG encoding (`media_store.py`), and procedural demo images (`seed_intense_data.py`). |
| `psutil` | `>=5.9` | Host CPU/RAM utilization checks for `media_lifecycle.under_pressure()`. |

### 14.3 WhatsApp Gateway Dependencies
- **Backend (`whatsapp_gateway/backend/requirements.txt`)**: `Flask>=3.1,<4`, `Flask-SQLAlchemy>=3.1,<4`, `Flask-CORS>=5.0,<6`, `SQLAlchemy>=2.0,<3`, `psycopg[binary]>=3.2,<4`, `celery>=5.4,<6` (async task queues/beat), `redis>=6.1.0,<7` (Pub/Sub, routing cache, Celery broker), `requests>=2.32,<3`, `python-dotenv>=1.0`, `waitress>=3.0,<4`, `orjson>=3.10,<4`, `gunicorn>=23.0,<24`, `docker>=7.1,<8` (Evolution container RAM watchdog), `pytest>=8.3,<9`.
- **Frontend (`whatsapp_gateway/frontend/package.json`)**: `react ^19.3.1`, `react-dom ^19.3.1`, `clsx ^2.1.1`, `tailwind-merge ^3.7.0`; dev: `tailwindcss ^4.3.5`, `@tailwindcss/vite ^4.3.5`, `vite ^5.4.11`, `typescript ^5.6.3`, `@vitejs/plugin-react ^4.7.0`.

---

## 15. Known Issues, Tech Debt & Gaps

### 15.1 Backend Bugs & Logic Inconsistencies
1. **Arabic Synonym Lookup Mismatch (`app/arabic_utils.py:42-45, 81`)**: `KEYWORD_TO_ROOT` indexes un-normalized keys (e.g., `"شقة"`, `"غرفة"`, `"إيجار"`), while `expand_synonyms()` looks up normalized forms (`"شقه"`, `"غرفه"`, `"ايجار"`), causing misses for spellings that change under normalization. Additionally, `"دور"` appears in both `SYNONYMS` (`:26`) and `extract_keywords` `stopwords` (`:73`).
2. **Developer Settings Check Bug (`app/routes/admin.py:71-74`)**: `PATCH /api/settings` runs identical checks for `owner` and `developer` against `owner_allowed` and returns `"This setting is managed by your developer."` even when the caller is `developer`. `GET /api/settings` (`:55-60`) is `@owner_required` and returns only `display_name`, while `PATCH /api/settings` is `@staff_required`.
3. **Effective Agent Precedence Mismatch**: `app/routes/whatsapp.py:317` uses `coalesce(WhatsAppPhoneNumber.agent_id, Conversation.assigned_account_id)`, whereas `app/routes/dashboard.py:259` and `app/agents_metrics.py:224` use `coalesce(Conversation.assigned_account_id, WhatsAppPhoneNumber.agent_id)`.
4. **Unscoped `?agent=` Parameter (`app/routes/media_admin.py:152`)**: `_visible_media` invokes `ms.owner_agent_scope(request.args.get("agent"))` unconditionally instead of gating on `u.role == "owner"`.
5. **Inventory & Property Media Authorization (Resolved 2026-12-14)**: `accessible_inventories_query()`, `get_inventory()`, `get_entry()`, `_load_property_inventories()`, `_sync_property_inventories_in_tx()`, `offline_policy.build_snapshot()`, and `corechat` (`catalog.py`, `interpreter.py`, `executor.py`) now enforce strict account/permission scoping, redact private standalone fields on shared inventories, and `POST /api/properties/<code>/media` uses `get_visible_property()` (`404` instead of `403`).
6. **GET Endpoints Mutating DB**: `GET /api/inventories/<code>/entries` (`app/properties.py:1844`) reconciles entry codes and commits; `GET /api/properties/export` (`:1289`) writes an audit row and commits.
7. **Missing Null Checks**: `app/workflow.py:485` (`create_dev_announcement` assumes `owner_account()` is non-null); `app/routes/whatsapp.py:904, 999` (`UserAccount` lookup without null check).
8. **Inconsistent Validation & Error Shapes**: `app/clients_service.py:1646-1653` silently ignores invalid `date_from`/`date_to` in `list_viewings_for_user`; `app/routes/dashboard.py:233, 242, 244` returns raw `jsonify(error=...)` instead of raising `ApiError`.
9. **WhatsApp Clear Lifecycle (Resolved 2026-12-14)**: Both `whatsapp_clear()` and `line_clear()` (`app/routes/developer.py`) now clear display metadata, deactivate the `WhatsAppPhoneNumber` row, clean up Evolution instances when active, and block pending/processing outbound jobs (`line_cleared`).
10. **Core Field Definition Drift (`app/properties.py:109-129, 1056-1078, 2015-2030`)**: `bedrooms`, `bathrooms`, `price_per_meter`, `down_payment`, `installments_years`, and `delivery_year` exist in `CORE` and `_EXPORT_CORE_SPECS` but are missing from `DEFAULT_CORE_FIELD_DEFS` and `CORE_FIELD_LABELS`.
11. **Performance / N+1 Queries**: `app/clients_service.py` `list_conflicts` (`:1383-1431`, 3 queries/row) and `list_viewings_for_user` (`:1499-1657`, 5 queries/row); `app/properties.py:2203-2208` re-reads `egypt-locations.json` from disk on every `_infer_egypt_location()` call instead of caching like `whatsapp.py:362`.
12. **Outbound Opt-Out Stubs (`app/outbound_queue.py`)**: `is_contact_opted_out` and `set_contact_opted_out` are currently stub implementations.
13. **Duplicate / Dead Backend Code**: `CAIRO`/`_as_utc()` duplicated across 6 modules; `_shared_issues` (`routes/whatsapp.py:29`), `get_manageable_property` (`properties.py:418`), `_private`/`_entry_custom` (`properties.py:1739-1766`), `_int_or_none` (`properties.py:2414`), `PRIORITY` (`workflow.py:12`), and unused imports across 10 files.

### 15.2 Frontend Bugs & Tech Debt
1. **Runtime TypeError (`app/static/js/components/DataTable.js:1165`)**: Context-menu `hideColumn` calls `state.toggleCol(colDef.key)`, which does not exist on `DataTableState.js` (only `setVisibleCols` / `reorderCols` exist).
2. **ES Module Split-Instance Bug (`app/static/js/app.js` vs sibling modules)**: `app.js` imports modules with cache-busting query strings (e.g., `./viewings.js?v=wa-ui-v2`, `./clients.js?v=clients-v9`) while `agents.js`, `clients.js`, and `whatsapp.js` import them without query strings, creating duplicate module instances and split module-level state.
3. **Component Prop/Variant Mismatches**: `DataTable.js:1979` & `SettingsPage.js:182` pass unsupported `block: true` to `createButton()`; `DataTable.js:1662` passes unsupported `variant: "secondary"` to `createButton()`; `DataTable.js:69,86` & `SettingsPage.js:145` pass unsupported `variant: "default"` to `createStatusPill()`.
4. **Hardcoded Arabic in English Mode**: `app/static/js/corechat.js` (entire widget UI) and `app/static/js/components/MediaUploadFlow.js:20-21,31-33` hardcode Arabic strings even when `lang === "en"`.
5. **Duplicate Keys & Broken Translations**: `app/static/js/components/icons.js` defines `calendar` twice (L11, L56); `app/static/js/ar_dict.js` has ~20 duplicate keys in `AR_EXACT` and maps `"Save core field"` / `"Save field"` / `"Edit core/custom field: ..."` all to `"تم"` ("Done").
6. **Undefined CSS Variables & Dead Code**: `app/static/css/mobile.css:1690,1718,1725` reference undefined `var(--shadow-modal)`; unmounted `renderTasks`/`renderAnnouncements` (`work.js`), `mountPinnedUpdate` (`updates.js`), `Switch.js`, `createStore` (`state.js`), and ~150 lines of legacy `.home-hero` / `.panel` CSS remain in the bundle.
7. **CSP vs Inline Styles**: Inline `style="..."` attributes remain in several JS modules despite `cost.js`/`media.js` noting CSP restrictions.

### 15.3 WhatsApp Gateway & Test Coverage Gaps
1. **No Celery Workers/Beat in `whatsapp_gateway/docker-compose.yml`**: `celery_app.py` defines 5 queues and 5 Beat schedules, but Compose only runs `backend-router` (`INLINE_WEBHOOK_PROCESSING=true`), so scheduled reconnects, 60s gap scans, and zombie watchdogs do not run automatically in the default Docker stack.
2. **Missing Docker Socket Mount**: `recovery_manager.check_evolution_memory_and_rotate` calls `docker.from_env()`, which fails inside `backend-router` unless `/var/run/docker.sock` is mounted.
3. **Gateway Env & Auth Gaps**: `.env.example` uses `RETENTION_DAYS` while `config.py` reads `EVOLUTION_RETENTION_DAYS`; if `DEV_CONSOLE_API_KEY` is empty, `dev_console_api.py` endpoints are unauthenticated and trust `X-Role` headers.
4. **Testing Gaps**: No Playwright/Cypress browser E2E suite (`walkthrough.mjs` requires a manual server on port 5056 and hardcoded `psql`); zero unit tests for `whatsapp_gateway/frontend/`; gateway backend tests run on SQLite instead of PostgreSQL; Alembic `downgrade()` paths are untested; media tests skip if `TEST_DATABASE_URL` is not explicitly exported.

---

## 16. Glossary

| Term (EN) | Term (AR) | Definition in CoreCRM |
|---|---|---|
| **HQ Inventory (`AAA`)** | المخزون الرئيسي | The centralized company property catalog (`central_properties`). Code `AAA` is permanently reserved. |
| **Sub-Inventory (`AAB`–`ZZZ`)** | مخزون فرعي | A color-coded collection (`inventories`) holding links (`inventory_entries`) to HQ properties. |
| **Central Property Code** | كود العقار | Permanent immutable listing ID `<AccountCode>-AAA-<000001>`, never reused after deletion. |
| **Viewing** | معاينة | A scheduled property visit (`viewings`) between a client and an agent, tracked with a live countdown bubble and post-viewing feedback. |
| **Waitlist / Customer Requirement** | قائمة الانتظار / طلب عميل | A client's structured buying/renting criteria (`customer_requirements`) with change history (`requirement_changes`). |
| **Primary Agent / Client Owner** | الوكيل الأساسي | The first agent whose WhatsApp session received a message from a client (`client_contacts.primary_agent_id`). |
| **Client Conflict** | تعارض عملاء | Logged (`client_conflicts`) when an already-owned client messages a different agent; excludes that chat from analytics (`counts_for_analytics=false`). |
| **Property Inquiry** | استفسار عقار | A rebuildable 24-hour deduplicated client-property inquiry (`property_inquiries`) used to compute agent response rate and latency. |
| **CoreChat** | مساعد CoreChat | The floating stateless internal AI copilot (`app/corechat/`) supporting natural-language CRM search and analytics in Arabic/English. |
| **Outbound Session Lease** | عقد جلسة الإرسال | Per-WhatsApp-line PostgreSQL lock (`outbound_session_leases`) serializing sends, cooldowns, 7-day warm-up caps, and circuit-breaker state. |
| **Evolution API / Passive Mirror** | مرآة واتساب (Evolution) | Self-hosted Baileys WhatsApp bridge mirroring agent phones with `STORE_MESSAGES=false` and `ON_DEMAND_MEDIA_ONLY=true`. |
| **LID (`@lid`)** | معرّف واتساب الخفي | WhatsApp's privacy-scoped user identifier stored as `lid:<scope>:<id>` when no numeric phone number is exposed. |
| **Down Payment / Installments / Price per Meter** | مقدم / تقسيط / سعر المتر | Commercial payment terms on `central_properties` (`down_payment`, `installments_years`, `price_per_meter`, `delivery_year`). |
| **Finishing** | تشطيب | Property finishing level (e.g., Core & Shell / طوب أحمر, Semi-finished / نصف تشطيب, Super Lux / سوبر لوكس). |
| **Cairo Time (`Africa/Cairo`)** | توقيت القاهرة | Authoritative timezone for analytics ranges, Saturday-start weeks, audit filters, quiet hours, and 08:00 viewing reminders. |

---

## 17. Rules for AI Agents & Contributors

### When Writing Code
- Read `Project.md` and the relevant source files before editing; never guess — inspect the code.
- Reuse existing functions and components; search for duplicates first.
- Follow the conventions in Section 13; match existing naming, style, and structure.
- Make the smallest change that fully solves the problem; introduce no unnecessary abstractions or dead code.
- Preserve backwards compatibility; never remove features unless explicitly asked.
- Search all usages before renaming or deleting anything.
- Fix root causes, not symptoms; explicitly state assumptions.
- Verify nothing else broke (run tests, build, and lint) before finishing.

### When Adding a Feature
1. Check `Project.md` for existing related code, then plan before implementing.
2. Implement following the existing architecture (thin routes, atomic services, PostgreSQL-safe concurrency, vanilla ESM frontend).
3. Update **EVERY** affected `Project.md` section in the same change: Directory & File Reference, Backend Reference, API Reference, Database Reference, Frontend Reference, Configuration, Glossary, and Change Log.
4. Update or add the Mermaid diagrams in Section 4 that the feature touches.
5. Summarize exactly what changed.

### Documentation Maintenance
- **A task is not done until `Project.md` matches the code.**
- Never document something not verified in code; mark any unverified item `UNVERIFIED`.
- Keep `Project.md` as the single source of truth; do not create parallel documentation files (`README.md`, `docs/*.md`, etc.).

---

## 18. Change Log of This Documentation

| Date | Scope | Summary & Verification Notes |
|---|---|---|
| **2026-11-26** | Full repository (`277` tracked files across `app/`, `desktop/`, `infra/`, `migrations/`, `scripts/`, `tests/`, `whatsapp_gateway/`, `skills/`) | Initial exhaustive single-source-of-truth rewrite into `Project.md`. Backed up and removed 9 legacy documentation files (`README.md`, `PROBLEMS_AND_POTENTIAL_BUGS.md`, `docs/*`, `tests/ui/README.md`) to `../v1 (Copy 4)SearchEngine, Gemini-docs-backup/`. **Could not be verified at runtime**: live test execution against a running PostgreSQL/Docker stack was not performed during this read-only documentation pass (`UNVERIFIED` runtime pass status); `.env` / `whatsapp_gateway/.env*` secret values were intentionally never read (variable names only). |
| **2026-11-26** | Section 19 & TOC | Added **Section 19: Change Impact Map** (16 recurring coupling rows with real paths, grep commands, and test suites) and **19.2 Hidden Couplings** (DOM events, `localStorage`, `ApplicationSetting`, `AppSecret`, JSONB keys, CSP hash, ESM `?v=` cache-busting, and duplicated helpers), derived strictly by grepping the codebase. |
| **2026-11-29** | Docker Compose resilience, Evolution startup checks & `/api/dev/overview` | Pinned `name: whatsapp_gateway` in `docker-compose.yml` & `whatsapp_gateway/docker-compose.yml`, removed host bind mounts (`./init-db.sql`, `./backend:/app:z`) so moving/copying the repo folder cannot break Postgres/Evolution restarts, updated `app/routes/developer.py` `overview()` to call `evolution.resolve_webhook_url()`, and added Evolution status reporting to `app/ops.py` & `run.py`. |
| **2026-11-29** | Evolution v2.3.8 + Baileys `7.0.0-rc14` pairing patch & stale-401 wipe | Added `whatsapp_gateway/evolution/Dockerfile` and `patches/baileys+7.0.0-rc14.patch` on top of `evoapicloud/evolution-api:v2.3.8` (fixing `companion_reg_refresh` QR linking, `link_code_companion_reg`, `<status>` stanza acks, and IPv4-first DNS); updated `app/integrations/evolution.py` `provision_line()` to wipe stale `401/403/411` remote instances before recreating QR sessions. |
| **2026-11-30** | Evolution lifecycle hardening, agent delete cleanup & global webhook fix | Extracted `_delete_remote_instance()` in `app/integrations/evolution.py` to wait out Evolution's async Prisma deletion in both `logout_line()` and `provision_line()`, added QR-limit (`refused_428`) clearing & single-restart recovery on manual QR refresh, wired `services.delete_account()` to deactivate & delete deleted agents' Evolution instances, set `WEBHOOK_GLOBAL_ENABLED=false` in `whatsapp_gateway/.env*` to eliminate unauthenticated `401` retry noise, and documented all Evolution/Docker safeguards in Section 11.5. |
| **2026-11-30** | Evolution LID vs. phone JID split fix & conversation merge | Added `whatsapp_lid_mappings` model (`app/models.py`) + Rev 23 migration (`migrations/versions/u4o5q6r7s8t9_whatsapp_lid_mappings.py`), DB-first LID resolution & multi-source deterministic mapping learner with `wa_line_<id>_self_lid` guard in `app/integrations/evolution.py`, duplicate-safe `merge_lid_contact_into_phone()` / hardened `_merge_contacts()` in `app/clients_service.py`, LID-aware outbound reconciliation in `app/outbound_queue.py`, one-off merge script `scripts/merge_split_lid_conversations.py` (`--dry-run` + apply), and `tests/test_whatsapp_evolution_lid_merge.py`. Merged 8 existing live split pairs on line #1 (verified `0` duplicate provider IDs and unaffected `conv #16` untouched). |
| **2026-11-30** | Cross-page WhatsApp notifications & smart read-state sync | Fixed `app/workflow.py` `_incoming_whatsapp_summary()` so owners polling `/api/activity` from any CRM page receive notifications for their own dedicated line + assigned/unassigned shared inbox (with `agent_code`, scoped `avatar_url`, and `unread_conversation_ids`); enhanced `app/messaging.py` & `app/integrations/evolution.py` so native WhatsApp agent replies (`fromMe: true`, including same-second/out-of-order), native WhatsApp passive read receipts (`MESSAGES_UPDATE` `READ`/`PLAYED` and `findMessages` sync status), and CoreCRM normal reads (`POST /api/whatsapp/conversations/<cid>/read`) all mark inbound messages read, update `unread_count`, and clear matching `whatsapp.message` `ActivityEvent` bell items; updated `notifications.js`, `work.js`, `whatsapp.js`, `ChatView.js`, and `sw.js` (`v56`) to auto-dismiss externally read toasts/system alerts and route owner toast actions with `?agent=<code>`. Verified with `tests/test_whatsapp_notifications_and_read_sync.py` (5/5) & `tests/ui/test_notifications.mjs` (11/11). |
| **2026-11-30** | Property Ads, inventory assignment, client tabs/waitlists & agent ranges | Added Rev 24 migration (`v5p6r7s8t9u0`) for `central_properties.ad` and `activity_events.meta`; wired Property Ad creation/editing, formatted-summary fallback, multi-inventory assignment (`PUT /api/properties/<code>/inventories`) and delete controls, multi-value `multiselect`/`multipills` filters, owner inbox (`#cl-owner-inbox` + `PUT /api/clients/active-inbox`), `Assigned Clients` & `Waitlist Clients` tabs, conditional conflicts filter, fulfilled-waitlist matching & notifications (`waitlist.fulfilled` toasts + bell `Send`), Forward client picker (`GET /api/clients/forward-targets` + WhatsApp draft handoff), 4 preset + custom `DateRangePicker` agent ranges (`AgentTimelineChart.js` custom `bucketUnit` handling), Arabic dictionary additions, and `sw.js` `v57`. Verified with `tests/test_property_ad_waitlist_clients_features.py` (8/8) and `tests/ui/test_*.mjs` (37/37). |
| **2026-11-30** | Basitix CRM visual rebrand, self-hosted fonts & isolated `DEMO` mode | Rebranded UI to **Basitix CRM / بسيطكس CRM** with ink-adaptive `currentColor` SVG lockups (`logo.js`, `logo-mark.svg`, `logo-full.svg`), regenerated RGB PWA icons (`icon-192.png`, `icon-512.png`, `icon-maskable-512.png`), updated `manifest.webmanifest`, self-hosted 23 WOFF2 subsets (`app/static/fonts/` + `app/static/css/fonts.css`) and removed third-party Google Fonts CDN from `index.html` and CSP (`app/auth.py`). Updated Basitix light/dark tokens (`#0a0a0a`/`#ffffff`/`#f5f5f3`/`#e7e7e4`/`#141416`/`#1b1b1f`/`#26262a`/`#4B4EFC`/`#7b7eff`), desaturated status tokens, 8/14/20px radii, 1.75px icon strokes, 36px sidebar rows with 2px inline-start accent bar, top-bar global search/language/theme/Demo badge, 44px tables, ink-fill primary buttons, 40px form inputs, strict zero Arabic letter-spacing, `sw.js` `v60`, and isolated in-memory `DEMO` mode (`app/demo_mode.py`). Verified with `tests/test_basitix_rebrand_and_demo.py`, `tests/test_pwa.py`, and `tests/ui/test_*.mjs` (37/37). |
| **2026-12-01** | Agent property assignment (Phases 1–3) | Added additive Rev 25 migration (`w6q7s8t9u0v1`) for `assignment_presets` (seeded Day/Week/Month/Until next assignment), `assignment_batches`, `batch_agents`, and `property_assignments`; added `properties.assign` permission (`app/permissions.py`), single assignment service module (`app/assignments.py`) with `create_batch`, `add_properties_to_batch`, `end_batch`, `remove_property`, `get_assigned_state`, `until_next` closing, multi-agent overlap warnings, idempotent 60s expiry sweep (`app/worker.py`) emitting `assignment_created`/`assignment_properties_added`/`assignment_expired` notifications and audit logs, and `/api/assignments/*` routes (`app/routes/assignments.py`). Integrated fixed first `Assigned` column (`pinnedFirst` + `reorderable: false` in `DataTableState.js`/`DataTable.js`), `assigned`/`assigned_agent` filters, `*` agent indicators with hover names, 3-dots + right-click inventory card menu (replacing Delete button), filter-bar `Assign` button, multi-select bulk/context `Assign to agent`, Agents page `Assign properties` buttons, shared `useAssignProperties` dialog (`app/static/js/assignProperties.js`), bilingual EN/AR strings, and `sw.js` `v64`. Verified with `tests/test_property_assignments.py` (5/5), `tests/test_pwa.py` (3/3), `tests/test_property_ad_waitlist_clients_features.py` (8/8), `tests/test_basitix_rebrand_and_demo.py` (2/2), and `tests/ui/test_*.mjs` (38/38). |
| **2026-12-01** | Phase 5: Assigned reach (`client_property_records`, read-only API & Agents chart) | Added additive idempotent Rev 26 migration (`x7r8t9u0v1w2`) creating append-only `client_property_records` (`uq_cpr_client_prop_agent_msg` + 3 composite indexes, no cascading FKs so snapshots survive rename/delete); implemented `app/assigned_reach.py` (savepoint-isolated `record_client_property_reach` hooked inside `app/agents_data.py` `process_message_for_inquiries` in the same transaction, `starts_at <= t AND (ends_at IS NULL OR t < ends_at)` most-recent-`starts_at` attribution including expired windows, optional `backfill-assigned-reach` CLI in `app/cli.py` not executed on live DB, read-only `GET /api/assignments/reach` with strict server-side permission scoping, category-mode union range clamped to now, and owner/`properties.assign` UTF-8 BOM CSV export). Built display-only `AssignedReachSection.js` mounted on both `#agents` overview and `#agents/<code>` detail with "By time" / "By category" scope toggle, straight-line SVG segments + visible points, token-based series colors (`--reach-total`, `--reach-s1`..`--reach-s6`), Western digits via `-u-nu-latn`, sortable property breakdown, expandable paginated records list, EN/AR strings (`ar_dict.js`), and `sw.js` `v65`. Verified with `tests/test_assigned_reach.py` (7/7), `tests/test_property_assignments.py` (5/5), `tests/test_agents_data_layer.py` (6/6), `tests/test_agents_metrics_api.py` (7/7), `tests/test_pwa.py` (3/3), `tests/test_basitix_rebrand_and_demo.py` (2/2), and `tests/ui/test_*.mjs` (42/42). |
| **2026-12-01** | WhatsApp outbound images/videos & property forwarding with media | Added `upload_media()` in `app/integrations/whatsapp.py` (Meta Cloud API `/media` upload + WebP-to-JPEG conversion) and `send_media_with_response()`/`send_media()` in `app/integrations/evolution.py` (Evolution API v2 `/message/sendMedia`); extended `app/outbound_queue.py` (`execute_claimed_job` media dispatch, property-forward batch rate & unacked anomaly handling), `app/messaging.py` (`send_media_bytes`, `send_media_message`, `forward_property_to_conversation` copying property images/videos into WhatsApp storage), `app/__init__.py` (110 MB limit for `whatsapp.send_media`), and `app/routes/whatsapp.py` (`POST /conversations/<cid>/media`, `POST /conversations/<cid>/forward-property`, and image/video support in `/messages/<mid>/forward`). Added desktop (`whatsapp.js`) and mobile (`ChatView.js`) media attachment composers (file picker, Ctrl+V paste, drag-and-drop, preview tray), property-media preview & handoff (`workspace.js`, `clients.js`, `notifications.js`, `routing.js`), `paperclip`/`video` icons (`icons.js`), `uploadMedia()` (`api.js`), CSS styles (`app.css`), Arabic translations (`ar_dict.js`), and `sw.js` `v69`. Verified with `tests/test_whatsapp_media_send_and_property_forward.py` (5/5), `tests/test_pwa.py` (3/3), `tests/test_property_ad_waitlist_clients_features.py` (8/8), and `tests/ui/test_*.mjs` (45/45). |
| **2026-12-02** | Length-based WhatsApp typing delay & `Typing...` indicator | Disabled default fixed/random post-send session cooldown (`cooldown_enabled=False`, configurable via `OUTBOUND_COOLDOWN_ENABLED` / `outbound_cooldown_enabled`) and random pre-send read/similar-length delays in `app/outbound_config.py` & `app/outbound_queue.py`; added `compute_typing_duration()` scaling delay purely by message length (`0.05s/char`, clamped `0.5s`–`12.0s`; `0s` for captionless media). Wired `Typing...` presence on both Evolution API (`/chat/sendPresence` `composing` for exact `delay_ms`, with `delay_ms=0` on `sendText`/`sendMedia`) and Meta Cloud API (`wa.send_typing()` with `typing_indicator: {"type": "text"}` in `app/integrations/whatsapp.py`), and updated `trigger_async_drain()` to flush consecutive queued messages smoothly. Verified with `tests/test_whatsapp_media_send_and_property_forward.py` (6/6) and `tests/test_outbound_queue_and_guard.py` pacing/cooldown tests (2/2). |
| **2026-12-03** | Read-Only Offline PWA — Phase 1 (Manifest, shell-only SW, `/offline.html`) | Added CSP-safe bilingual RTL offline fallback page `app/static/offline.html` + `GET /offline.html` (`app/__init__.py`); added `id` and bilingual `description` to `app/static/manifest.webmanifest`; refactored `app/static/sw.js` (`v70`) to cache strictly the static app shell (`corecrm-shell-v70`, including `/offline.html` and previously missing `/static/js/number-format.js`), ignore all `/api/` and non-GET requests (removed `API_CACHE`/`networkFirstApi`, purging legacy `corecrm-api-*` caches on activate), use `cacheFirst` with `ignoreSearchFallback` to prevent mixed old/new assets, and wait for user confirmation (`SKIP_WAITING`) instead of auto-skipping on install. Updated `app/static/js/pwa.js` (`"New version available. Refresh."` + `online` update check) and added Section 5 offline/privacy i18n strings to `app/static/js/ar_dict.js`. Verified with `tests/test_pwa.py` (4/4), `tests/test_basitix_rebrand_and_demo.py` (2/2), and `tests/ui/test_*.mjs` (45/45). |
| **2026-12-03** | Read-Only Offline PWA — Phase 2 (Private field registry, `CACHE_POLICY`, phone scanner & snapshot endpoint) | Added Rev 27 idempotent migration (`y8s9u0v1w2x3`) for `user_accounts.perm_version` and `messages.has_phone` / `messages.scanner_version`; added Egyptian mobile/landline scanner (`app/phone_scanner.py`, `SCANNER_VERSION=1`, Arabic-Indic/Persian digit + separator normalization), automatic SQLAlchemy `before_insert`/`before_update` scan hooks on `Message` and `perm_version` bump hooks on `UserAccount` (`app/models.py`, `app/services.py`), and `flask --app run rescan-message-phones` CLI (`app/cli.py`). Added `private: true\|false` (fail-closed default `True`) to `app/properties.py` core field defs, implemented central declarative `CACHE_POLICY` and role-aware `build_snapshot()` in `app/offline_policy.py` (agent allowlist excludes all clients, private fields, online-only assignments/stats/notifications, and replaces phone-containing/media messages with `{id, locked: true}` tombstones; owner gets full data with 90-day window & `?after_id=`), and added gzip-enabled `GET /api/offline/snapshot` (`app/routes/offline.py`). Verified with `tests/test_offline_snapshot_and_phone_scanner.py` (41/41), `tests/test_pwa.py` (4/4), and `tests/test_property_ad_waitlist_clients_features.py` (8/8). |
| **2026-12-03** | Read-Only Offline PWA — Phase 3 (Versioning, soft delete, append-only `change_log`, `409 Conflict` & merge-rules seam) | Added Rev 28 idempotent migration (`z9t0v1w2x3y4`) adding `version`, `updated_by`, `updated_at` (on `client_contacts`), and indexed `deleted_at` to `central_properties`, `client_contacts`, `customer_requirements`, `viewings`, `inventories`, and `tasks`, plus append-only `change_log` table guarded by PostgreSQL trigger `change_log_no_change`. Added `app/versioning.py` (`extract_base_version`, `check_base_version` raising `409 version_conflict` with `current` record, `bump_and_log`, and Section 12 merge-rules seam `OFFLINE_WRITES_ENABLED=False` / `MERGE_POLICY` / `ChangeEnvelope` / `resolve_change` returning `reject_offline_writes` in v1); extended `ApiError` (`app/errors.py`) with `extra` payload support; wired `base_version` checks, version bumps, soft-delete (`deleted_at` on `delete_inventory`), and `change_log` logging in `app/properties.py`, `app/clients_service.py`, `app/routes/clients.py`, and `app/offline_policy.py`. Added frontend `isVersionConflict` & `showVersionConflictDialog` (`app/static/js/api.js`), wired `base_version` + conflict dialog in `app/static/js/workspace.js` and `app/static/js/clients.js`, added Arabic conflict strings (`app/static/js/ar_dict.js`), and bumped `app/static/sw.js` to `v71`. Verified with `tests/test_versioning_and_conflicts.py` (7/7), `tests/test_offline_snapshot_and_phone_scanner.py` (41/41), `tests/test_pwa.py` (4/4), `tests/test_property_ad_waitlist_clients_features.py` (8/8), `node --check`, and `tests/ui/test_*.mjs` (45/45). |
| **2026-12-03** | Read-Only Offline PWA — Phase 4 (Unified frontend data layer & inventory screen conversion) | Created single frontend data-layer module `app/static/js/dataLayer.js` encapsulating network vs. pluggable offline store (`registerOfflineStore`), failed-request offline detection (`isOffline`, `onOfflineChange`, `onReconnectHint` without trusting `navigator.onLine`), client-side offline property query/filter/sort/pagination, read-only write blocking (`offline_readonly`), online-only read blocking (`online_only`), and `can()`/`field_policy` helpers. Migrated the entire inventory/workspace screen (`app/static/js/workspace.js` — zero remaining direct `api()`/`fetch()` calls, plus fixed `openEditor` -> `openForm` reload callback) and property filter lookups (`app/static/js/filters.js`) to call `dataLayer.js`. Added `/static/js/dataLayer.js` to `app/static/sw.js` `SHELL_ASSETS` (`v72`) and added `tests/ui/test_data_layer.mjs` (4/4). Verified with `node --check`, `tests/ui/test_*.mjs` (49/49), `tests/test_pwa.py` (4/4), and `tests/test_property_ad_waitlist_clients_features.py` (8/8). |
| **2026-12-03** | Read-Only Offline PWA — Phase 5 (IndexedDB snapshot, 3-layer read-only mode, `PrivateValue` & lock screens) | Created `app/static/js/offlineStore.js` (`basitix-offline` IndexedDB store with atomic full-replace transactions, user-switch/logout wipe, `navigator.storage.persist()`, 5-min throttled refresh on login/boot/visibility/reconnect, expiry check, and `dataLayer` registration). Created shared `app/static/js/components/PrivateValue.js` (`privateValueHtml`, `createPrivateValue`, `privateMessageHtml`, `renderPrivateScreen`, `isFieldLockedOffline`) showing lock icon + `"Cannot be accessed"` with role-aware sub-hint (`"Get online to see it."` vs `"You don't have access to this."`). Upgraded `app/static/js/components/OfflineBanner.js` to follow failed-request offline state (`"Offline, read only. Last updated {time}."`), added Layer 2 offline non-GET guard in `app/static/js/api.js` (`api`, `upload`, `uploadMedia`, `uploadWithProgress`), wired offline session boot, persistent banner, `html[data-offline="true"]` Layer 1 CSS read-only mode (`app/static/css/app.css`), and full-page private/online-only lock screens in `app/static/js/app.js`, and wired `PrivateValue` into `app/static/js/workspace.js` table cells and property details. Pre-cached new modules in `app/static/sw.js` (`v73`) and added `tests/ui/test_offline_store_and_private_value.mjs` (4/4). Verified with `node --check`, `tests/ui/test_*.mjs` (53/53), `tests/test_pwa.py` (4/4), and `tests/test_offline_snapshot_and_phone_scanner.py` (41/41). |
| **2026-12-03** | Read-Only Offline PWA — Phase 6 (Owner tier: AES-GCM encryption, PIN app lock, auto-lock, in-memory search, chat delta sync & device revocation) | Added Rev 29 idempotent migration (`a0u1w2x3y4z5`) & `OfflineDevice` model (`app/models.py`); updated `app/routes/offline.py` to register/check `X-Device-Id` on `GET /api/offline/snapshot` (returning `403 device_revoked` with `wipe: true` for revoked devices), support owner append-only chat delta sync (`?after_id=<id>&delta=1`), and expose owner-only `GET /api/offline/devices`, `POST /api/offline/devices/<id>/revoke`, and `DELETE /api/offline/devices/<id>`. Created `app/static/js/ownerCrypto.js` (WebCrypto AES-GCM-256 encryption, PBKDF2-SHA256 200k-iteration PIN key wrapping keeping unwrapped DEK strictly in JS memory, 5-min inactivity auto-lock, Arabic/English in-memory search index cleared on lock). Updated `app/static/js/offlineStore.js` so owner snapshots store zero plaintext rows in IndexedDB (only `owner_encrypted_payload`), support `setupOwnerPin`, `unlockOwnerOffline`, `syncOwnerChatDelta`, and immediate local wipe on `403 device_revoked`. Added Owner PIN unlock screen & auto-lock listener in `app/static/js/app.js`, Owner Offline Security & Devices card in `app/static/js/settings.js`, Arabic translations in `app/static/js/ar_dict.js`, and `app/static/sw.js` (`v74`). Verified with `tests/test_owner_offline_tier.py` (2/2), `tests/test_offline_snapshot_and_phone_scanner.py` (41/41), `tests/test_pwa.py` (4/4), `node --check`, and `tests/ui/test_*.mjs` (56/56). |
| **2026-12-03** | Read-Only Offline PWA — Phase 7 (Security lifecycle: `perm_version` purge, runtime expiry guard, shared-device wipe & guaranteed logout wipe) | Exposed `perm_version` in `services.serialize(u)` (`app/services.py`) so `/api/auth/me` and `/api/auth/login` report the live permission version; added `reconcileOfflineSession()` and `isCurrentSnapshotExpired()` in `app/static/js/offlineStore.js` (wiping all data including owner PIN wraps on shared-device user switch, purging & rebuilding before rendering when `perm_version` changes or lease expires, and blocking expired reads at runtime in `offlineStoreAdapter`). Wired pre-render `reconcileOfflineSession()`, runtime expiry screen (`"Please connect to refresh."`), and `finally`-guaranteed offline/online `signOut()` wipe (`lockOwner()` + `clearOfflineStore()`) in `app/static/js/app.js`; bumped `app/static/sw.js` to `v75`. Added `tests/ui/test_offline_lifecycle.mjs` (3/3) and `perm_version` auth test in `tests/test_owner_offline_tier.py` (3/3). Verified with `node --check`, `tests/ui/test_*.mjs` (59/59), `tests/test_owner_offline_tier.py` (3/3), and `tests/test_pwa.py` (4/4). |
| **2026-12-03** | Read-Only Offline PWA — Phase 8 (Remaining screens on unified data layer, `SCREEN_CACHE_POLICY` & tombstone rendering) | Added declarative `SCREEN_CACHE_POLICY` + `getScreenCacheMode()` plus offline-aware read helpers for Clients (`getClients`, `getClient`, `getClientAgents`, `getClientChat`), WhatsApp/Chats (`getWhatsAppStatus`, `getWhatsAppAgents`, `getConversations`, `getConversationDetail`), and Agents (`getAgentsOverview`, `getAgentDetail`, keeping stats/charts strictly online-only) in `app/static/js/dataLayer.js` and `getConversations` in `app/static/js/offlineStore.js`. Migrated read paths in `app/static/js/clients.js`, `app/static/js/whatsapp.js`, and `app/static/js/agents.js` (with owner offline agent/client list & online-only stats notice); drove offline route gating in `app/static/js/app.js` from `getScreenCacheMode()`; wired `{ id, locked: true }` tombstone message rendering (`"This message is private. Get online to see it."`) in both `app/static/js/components/MessageBubble.js` (mobile) and `app/static/js/media.js` (desktop); bumped `app/static/sw.js` to `v76`. Verified with `node --check`, `tests/ui/test_*.mjs` (60/60), and `tests/test_pwa.py` (4/4). |
| **2026-12-13** | Login form UX (Enter-to-password focus & shake-first error feedback) | Updated `renderLogin()` in `app/static/js/app.js` so pressing `Enter` in the username input moves focus to the password input instead of submitting (with `enterkeyhint="next"` / `"done"` for mobile keyboards), and invalid credentials shake the relevant `.field` container(s) first (340ms `loginFieldShake` keyframes in `app/static/css/app.css`, respecting `prefers-reduced-motion: reduce`) before rendering the error message and clearing/focusing the target field; bumped `app/static/sw.js` to `v77`. Verified with `node --check`, `tests/ui/test_*.mjs` (64/64), and `pytest tests/test_pwa.py tests/test_auth.py`. |
| **2026-12-13** | CoreChat local zero-token NLU upgrades (Egyptian slang/sorting, Viewings domain, multi-stage relaxation) | Enhanced `app/corechat/copilot.py`, `app/corechat/executor.py`, and `app/corechat/schema.py` with: (1) local Egyptian Arabic colloquial NLU (`اوضتين`/`3 اوض`/`حمامين`, `شقة عريس`/`جاهزة للسكن`, colloquial floors/furnishing/media, Cairo-timezone recency filters with Arabic word boundaries, street/compound/feature extraction into `search_text`, and 5 sort intents including `area_asc` and `newest`); (2) `viewings` (`معاينات`) domain (`CoreChatDomain.VIEWINGS`, `search_viewings` tool, and RBAC-scoped `_execute_search_viewings()` backed by `clients_service.list_viewings_for_user()`); (3) 4-stage near-match auto-relaxation (price ±30%/±20%, area ±25%/±20%, bedrooms -1, and secondary constraint relaxation for floor/furnishing/finishing/payment_type/search_text) with explicit Arabic explanations and context-aware suggestion chips. Added `tests/test_corechat_local_smarts.py` and verified all 56 CoreChat tests (`pytest tests/test_corechat_local_smarts.py tests/test_corechat_all_fields.py tests/test_corechat.py tests/test_corechat_analytics.py`). |
| **2026-12-13** | CoreChat finishing/suffix comparators, visible relaxed filter pills & smart result scrolling | Extended `app/corechat/interpreter.py` and `app/corechat/copilot.py` with suffix price/area comparators (`مليون و اعلي`, `وطالع`, `و اقل`, `2م+`, `150 متر و اعلي`) and comprehensive `finishing` (`تشطيب`, `متشطبة`, `بدون تشطيب`/`مش متشطبة` matching `على الطوب`); added `AppliedFilter.relaxed` (`app/corechat/schema.py`) so every parsed/relaxed filter remains visible as a pill (`... (مُخفّف)`); updated `app/static/js/corechat.js` and `app/static/css/app.css` to scroll new results to the **start** of the result (`scrollToMessageStart`) instead of jumping to the bottom, with a floating scroll-to-bottom arrow button (`#corechat-scroll-bottom`) that appears whenever the thread extends below the viewport; bumped `app/static/sw.js` to `v78`. Verified with `node --check` and `pytest tests/test_corechat_local_smarts.py tests/test_pwa.py` (8/8). |
| **2026-12-13** | Field-wide dropdown & column chooser text wrapping fix | Fixed column chooser (`details.cols .menu`, `.dt-cols-actions`, `.dt-col-option` in `app/static/css/app.css` & `title` tooltip in `app/static/js/components/DataTable.js`) from `block`/`inline-flex` to vertical flex rows with full-width wrapping (`min-width: 0`, `overflow-wrap: anywhere`, `word-break: break-word`, `overflow-x: hidden`), and applied the same safe wrapping field-wide across `.check:not(.mm-switch-field)`, `.mm-ms-opt`, `.mm-ms-dd-opt`/`.mm-ms-dd-menu`, and `.mm-menu-option`/`.mm-menu-opt-label`; bumped `app/static/sw.js` to `v80`. Verified with `node --check`, `tests/ui/test_datatable_filtering.mjs`, `tests/ui/test_filters_ui.mjs`, and `pytest tests/test_pwa.py`. |
| **2026-12-14** | Security remediation hardening (F-001 account/queue/Evolution deauthorization, F-002 end-to-end inventory isolation, hash-only owner credential approval & full PostgreSQL test baseline) | Audited and rewrote critical gaps in the F-001/F-002 remediation and `b1c2d3e4f5g6` (`account_change_requests`) feature: (1) **Owner credential approval (`app/services.py`, `app/routes/auth.py`, `app/routes/accounts.py`, `app/routes/developer.py`, `accounts.js`, `settings.js`, `SettingsPage.js`, `developer.js`)**: eliminated reversible plaintext owner password storage in `app_secrets` (`proposed_password_hash` only), preserved owner WhatsApp pairing on developer approval (no `deauthorize_account` or `agent_pw:<owner>` write), unified `POST /api/auth/owner-password` with `owner_change_approval_enabled()` (active only when an active developer exists and `!must_change_password`), and fixed `accounts.js` `isOwner` vs `viewerIsOwner` UI bugs + pending request status banners; (2) **End-to-end inventory isolation (`app/properties.py`, `app/routes/properties.py`, `app/offline_policy.py`, `app/corechat/*`)**: introduced canonical `accessible_inventories_query(actor)` enforced across `GET /api/inventories`, `get_inventory`, `get_entry`, `_load_property_inventories`, `_sync_property_inventories_in_tx` (preventing cross-agent link injection/removal), offline snapshots, CoreChat NLU/executor, entry `private_fields`/`notes` redaction, and `POST /api/properties/<code>/media` (`get_visible_property` 404); (3) **Account/line deauthorization & queue concurrency (`app/services.py`, `app/outbound_queue.py`, `app/integrations/evolution.py`, `app/routes/developer.py`)**: deterministic `FOR UPDATE` lock ordering (`UserAccount -> WhatsAppPhoneNumber -> Conversation -> OutboundJob`), guarded `resume_chat_anomaly()` and `reconcile_job()` against requeuing deauthorized jobs, blocked stray Evolution webhooks on inactive/deauthorized lines, wired `block_line_outbound_jobs()` on `whatsapp_clear`/`line_clear`, fixed `ops.restore()` `SECRET_KEY` resolution, bumped `sw.js` to `v82`, and synchronized drifted test suites (`test_properties.py`, `test_permissions.py`, `test_fields_management.py`, `test_inventory_fields.py`, `test_property_ids.py`, `test_ui_workspace_layout.py`, `test_ops.py`). |
| **2026-12-14** | Public Buyer Survey Engine & Market-Intelligence Add-on (S1 / S2 / S3) | Added Rev 31 migration (`migrations/versions/c2d3e4f5g6h7_buyer_surveys.py`) and 6 models in `app/models.py` (`SurveyTenant`, `Area`, `SurveyFieldCode` with PostgreSQL immutability trigger `survey_field_codes_no_delete_or_rename`, `SurveyOptOut`, `SurveySend`, `SurveyResponse`) seeded with 49 permanent versioned chip codes and Egyptian `areas`. Built `app/surveys.py` (HMAC `buyer_hash` scoped to `tenant_id`, single-use opaque signed tokens with S1 7d / S2 14d / S3 3d expiry, normal Evolution WhatsApp messages with Arabic opt-out footer, 60s worker scheduler `process_survey_schedules()` with PG advisory lock `727091` & `SKIP LOCKED`: S1 after 24h bidirectional silence in agency working hours skipping Fridays/holidays with hourly cap & 30d cooldown + cancel-on-message hook in `app/messaging.py`, S2 10d later in morning skipping opt-out/staff-complaint/already-found, S3 2h after any non-cancelled viewing even outside working hours with `bypass_quiet_hours`, permanent STOP opt-out, and 90-day agent rating summaries hiding `< 5` responses). Added public routes (`GET /s/<token>`, `GET /s/<token>/theme.css`, `GET /s/privacy`, `GET /api/public/surveys/<token>`, `POST /api/public/surveys/<token>/rating` first-tap persistence, `POST /api/public/surveys/<token>/submit`) and staff config (`GET/PUT /api/dev/surveys/config`) in `app/routes/surveys.py`, mobile-first Arabic RTL survey UI (`app/templates/survey.html`, `app/static/css/survey.css`, `app/static/js/survey.js`), 90-day Buyer Rating card & column in `app/static/js/agents.js` + `app/agents_metrics.py`, `sw.js` `v84`, and `tests/test_surveys.py` (11/11). |
| **2026-12-14** | S2 live 3-level location filters, ≥3 property suggestions & permission-gated Settings toggle | Added Rev 32 migration (`migrations/versions/d3e4f5g6h7i8_survey_s2_live_suggestions.py`) adding `survey_tenants.s2_live_suggestions_enabled` (default `true`) and seeding full 3-level Egyptian neighborhoods (`governorate -> district -> neighborhood`) into `areas`; added `surveys.manage` optional permission in `app/permissions.py`; added live public endpoints `GET /api/public/surveys/<token>/locations` and `GET /api/public/surveys/<token>/suggestions` (progressive fallback guaranteeing ≥3 published available properties with zero private/internal fields) and permission-gated `GET/PUT /api/surveys/settings` in `app/routes/surveys.py` & `app/surveys.py`; upgraded S2 `STILL_SEARCHING` UI (`app/static/js/survey.js`, `app/static/css/survey.css`) with cascading Governorate -> District -> Neighborhood selects and live property cards; added Buyer Surveys toggle in desktop (`app/static/js/settings.js`) & mobile (`app/static/js/components/SettingsPage.js`) Settings, Arabic labels (`ar_dict.js`), `sw.js` `v85`, and test coverage in `tests/test_surveys.py` (12/12). |
| **2026-12-14** | Pause outbound behavioral guard & anomaly blocks + WhatsApp composer disclaimer | Added `guard_and_anomaly_enabled` (`OUTBOUND_GUARD_AND_ANOMALY_ENABLED`, default `False`) in `app/outbound_config.py`, `app/outbound_queue.py`, and `app/messaging.py`, pausing all behavioral/anti-spam/anomaly/recency/rate/link/never-talked outbound blocks while keeping account/line deauthorization intact; added the spam/ban liability disclaimer right beneath both desktop (`app/static/js/whatsapp.js`) and mobile (`app/static/js/components/ChatView.js`) WhatsApp writing boxes with Arabic translation (`ar_dict.js`), CSS (`app.css`), and `sw.js` `v86`. |
| **2026-12-14** | WhatsApp media viewer, dynamic aspect ratios, caption shrink-wrap & album grouping | Upgraded `app/static/js/media.js` and `app/static/css/media.css` (shared by both desktop & mobile WhatsApp threads): (1) switched `.mm-viewer-stage` to flex containment with loading spinner, clamped zoom/pan, and adaptive video sizing so large/4K/portrait photos & videos never clip; (2) dynamically sized both photos and videos to their actual clamped aspect ratio (`0.55`–`1.85`) with portrait/square/landscape classes (`mm-is-portrait`, `mm-is-square`, `mm-is-landscape`); (3) constrained `.mm-bubble.mm-media-bubble` to `width: min-content` so long captions wrap strictly within the media width with zero empty space; (4) grouped consecutive same-sender stored photos/videos sent within 2 minutes into WhatsApp-style 2/3/2×2 (`+N`) album grids opening the full album gallery in the viewer. Added `tests/ui/test_whatsapp_media_albums.mjs` and bumped `sw.js` to `v87`. |
| **2026-12-14** | Post-viewing follow-up/waitlist & notes permission, Clients/Settings/WhatsApp polish, CoreChat `بدروم`/range fixes, Columns RTL & Inventory rename | Added `viewings.notes_notify` optional permission (`app/permissions.py`) delivering `viewing.notes_added` notifications to owner and permitted admins on viewing feedback (`app/clients_service.py`) plus post-viewing next-steps prompt (`Follow-up viewing` / `Add to waitlist` in `viewings.js` & `clients.js`); fixed RTL viewer `<`/`>` physical arrow alignment, caption/album `X / N` counter (`media.js`, `media.css`), and outbound delivery/read checkmarks in client chat timeline & WhatsApp conversation lists (`clients.js`, `whatsapp.js`, `ClientList.js`); fixed Clients `assigned` tab to filter clients with scheduled viewings, sorted active-viewing clients first, renamed bottom card to `Past viewings` (`المعاينات السابقة`) with proper card spacing; removed WhatsApp `AI` tab, `Add with AI` button (`workspace.js`), and `Registered offline devices` section (`settings.js`, adding `.settings-stack` spacing); fixed CoreChat strict word-boundary locality matching (`بدروم` no longer matches `مدينة بدر`) and expanded Arabic/English price & area range connectors (`app/corechat/copilot.py`, `app/corechat/interpreter.py`); fixed RTL `الأعمدة` dropdown positioning (`DataTable.js`), renamed Arabic Inventory labels to `المعروض الرئيسي` / `المعروض المقسمة` (`ar_dict.js`), and bumped `sw.js` to `v88`. |
| **2026-12-14** | Disable automated S1/S2/S3 survey scheduling by default | Guarded `surveys.process_survey_schedules()` in `app/surveys.py` and `app/worker.py` behind `is_survey_auto_send_enabled()` (`SURVEYS_AUTO_SEND_ENABLED=1` required in non-test environments) and defaulted `SurveyTenant.surveys_enabled=False` for new tenants so zero automated S1/S2/S3 WhatsApp survey messages are scheduled or sent while the feature remains in development. |

---

## 19. Change Impact Map

Every row below is derived directly from imports, string references, database queries, and test assertions in this repository.

### 19.1 Master Impact Table ("If you change X → check/update Y, and run Z")

| Trigger (If you change X) | Files You MUST Check / Update (Y) | Grep Command to Find All Usages | Tests to Run (Z) |
|---|---|---|---|
| **1. Database schema (`app/models.py`)** | New Alembic migration in `migrations/versions/`; serializers & queries in `app/properties.py`, `app/clients_service.py`, `app/messaging.py`, `app/services.py`, `app/agents_data.py`, `app/agents_metrics.py`, `app/workflow.py`, `app/ai.py`; `app/corechat/catalog.py`, `app/corechat/planner.py`, `app/corechat/executor.py`, `app/corechat/copilot.py`; `scripts/seed_full_year_demo.py`, `seed_intense_data.py`; `Project.md` Sections 4.3 & 8. | `grep -rn "<ModelName>\|<column_name>" app/ migrations/ scripts/ seed_intense_data.py tests/` | `pytest tests/test_ops.py` + domain test file(s) for touched model + `flask --app run db upgrade` |
| **2. Gateway DB schema (`whatsapp_gateway/backend/models.py`)** | `whatsapp_gateway/backend/webhook_ingestor.py`, `gap_scanner.py`, `instance_manager.py`, `recovery_manager.py`, `dev_console_api.py`, `whatsapp_gateway/frontend/src/types/whatsapp.ts`, `whatsapp_gateway/frontend/src/pages/DevMonitorPage.tsx`, `Project.md` Section 8.2. | `grep -rn "<column_or_table>" whatsapp_gateway/` | `pytest whatsapp_gateway/tests/test_mirror_gateway.py` & `cd whatsapp_gateway/frontend && npm run build` |
| **3. Permissions (`app/permissions.py`)** | Route decorators & inline `can()` checks (`app/routes/*.py`, `app/properties.py`, `app/clients_service.py`, `app/messaging.py`, `app/workflow.py`, `app/ai.py`, `app/corechat/executor.py`, `app/outbound_queue.py`); frontend nav & gating (`app/static/js/app.js`, `routing.js`, `accounts.js`, `developer.js`, `workspace.js`, `whatsapp.js`, `clients.js`, `agents.js`, `admin.js`, `work.js`); `perm_defaults` handling (`app/routes/developer.py`); `Project.md` Section 2. | `grep -rn "<perm_key>\|OPTIONAL_KEYS\|DEVELOPER_IMPLICIT_KEYS" app/ tests/` | `pytest tests/test_permissions.py tests/test_accounts.py tests/test_developer.py` & `node --test tests/ui/test_agents_routing.mjs` |
| **4. API route (`app/routes/*.py`)** | Blueprint registration (`app/__init__.py`); auth/role/permission decorators & `CSRF_EXEMPT` / `ALLOWED_DURING_PASSWORD_CHANGE` (`app/auth.py`); upload limit (`app/__init__.py:set_upload_size_limit`); frontend callers (`app/static/js/*.js` via `api()`/`upload()`); Service Worker bypass rules (`app/static/sw.js`: `isAuthEndpoint`, `/api/properties/export`, `/avatar`); `Project.md` Section 7. | `grep -rn "/api/<segment>\|<endpoint_name>" app/ tests/` | `pytest tests/test_auth.py tests/test_pwa.py` + route's domain test file |
| **5. Frontend JS/CSS asset or `?v=` query string** | `app/templates/index.html` includes; `app/static/sw.js` (`CACHE_VERSION` bump + `SHELL_ASSETS` list); **every** relative `import`/`export` across `app/static/js/**/*.js` (shared modules must NOT have conflicting `?v=` specifiers or ESM splits singletons!); `tests/test_ui_workspace_layout.py` (`test_sw_and_index_asset_versions_in_sync`, `test_shared_js_modules_and_whatsapp_viewport_regression`); `tests/test_pwa.py`. | `grep -rn "<filename>\.js\|<filename>\.css\|CACHE_VERSION" app/templates/ app/static/ tests/` | `pytest tests/test_ui_workspace_layout.py tests/test_pwa.py` & `node --test tests/ui/test_*.mjs` |
| **6. Inline `<script>` in `app/templates/index.html`** | Recompute SHA-256 hash and update `script-src 'self' 'sha256-...'` in `app/auth.py:117` (`security_headers`), otherwise browsers block the pre-paint theme script under CSP. | `grep -rn "script-src\|sha256-" app/ tests/` | `pytest tests/test_pwa.py tests/test_auth.py` |
| **7. CSS design tokens, fonts, `#toast`, or layout rules** | `app/static/css/app.css`, `brand.css`, `media.css`, `mobile.css`; `app/templates/index.html` (theme-color + Google Fonts); `app/static/js/theme.js`; `tests/test_ui_workspace_layout.py` (hard-asserts hex tokens, fonts, no `font-weight: 700` / `text-transform: uppercase`, centered `#toast`, sticky headers). | `grep -rn "--<token_name>\|font-weight: 700\|text-transform: uppercase" app/static/css/ tests/` | `pytest tests/test_ui_workspace_layout.py tests/test_pwa.py` |
| **8. User-facing text / EN-AR translations** | `app/static/js/i18n.js` (`DICTIONARY`) & `app/static/js/ar_dict.js` (`AR_EXACT`, `AR_PATTERNS`); check RTL layout (`body.rtl`, logical properties, `<bdi dir="auto">`); verify no hardcoded Arabic in English mode (`corechat.js`, `MediaUploadFlow.js`); check `tests/test_ui_workspace_layout.py:108-120` required `ar_dict.js` keys. | `grep -rn "<English phrase>" app/static/js/ tests/` | `pytest tests/test_ui_workspace_layout.py` & `node --test tests/ui/test_agents_routing.mjs` |
| **9. Core or custom property fields (`app/properties.py`)** | `CORE`, `DEFAULT_CORE_FIELD_DEFS`, `CORE_FIELD_LABELS`, `OWNER_ONLY`, `AGENT_BLOCKED`, `REMOVED_CORE_FIELDS`, `_EXPORT_CORE_SPECS`, `_EXPORT_TRANSLATIONS` in `app/properties.py`; `app/search_engine.py`, `app/ai.py`, `app/ai_presenter.py`; `app/corechat/catalog.py`, `planner.py`, `executor.py`, `copilot.py`; `app/static/js/workspace.js` & `filters.js`. | `grep -rn "<field_key>" app/ tests/` | `pytest tests/test_properties.py tests/test_fields_management.py tests/test_hq_private_history.py tests/test_hq_excel_export.py tests/test_commercial_terms_and_waitlist.py` |
| **10. Outbound WhatsApp queue & anti-ban guard** | `app/outbound_config.py`, `app/outbound_queue.py`, `app/messaging.py`, `app/routes/whatsapp.py` (`send`, `forward`, `resume-sending`, `sessions/<name>/resume`), `app/ai.py` (`auto_send` path), `app/worker.py`, `app/services.py:startup()`, `app/static/js/whatsapp.js` & `components/ChatView.js` (anomaly modal / blocked state). | `grep -rn "OutboundJob\|OutboundSessionLease\|enqueue_outbound_job\|wa_conv_anomaly_" app/ tests/` | `pytest tests/test_outbound_queue_and_guard.py tests/test_whatsapp.py` |
| **11. AI reply pipeline & Search Engine** | `app/ai.py`, `app/ai_parser.py`, `app/ai_pending.py`, `app/ai_presenter.py`, `app/search_engine.py`, `app/search_feasibility.py`, `app/arabic_utils.py`, `app/routes/ai.py`, `app/routes/developer.py` (`whatsapp_simulate`, `ai_limits`), `app/properties.py` (`InventoryStatsService.invalidate()`), `app/static/js/whatsapp.js` (AI tab). | `grep -rn "AIProcessingRun\|AIResponseDecision\|InventoryStatsService\|AICircuitBreaker" app/ tests/` | `pytest tests/test_ai.py tests/test_search_engine_feasibility.py tests/test_commercial_terms_and_waitlist.py` |
| **12. Analytics & `counts_for_analytics`** | `app/models.py` (`Conversation`, `Message`, `PropertyInquiry`, `SystemEvent`, `SyncCheckpoint`), `app/agents_data.py`, `app/agents_metrics.py`, `app/clients_service.py` (conflict exclusion), `app/messaging.py`, `app/integrations/evolution.py`, `app/routes/agents.py`, `app/routes/dashboard.py` (`whatsapp_monitoring`), `app/static/js/agents.js`, `components/AgentTimelineChart.js`. | `grep -rn "counts_for_analytics\|PropertyInquiry\|SyncCheckpoint\|SystemEvent" app/ tests/` | `pytest tests/test_agents_data_layer.py tests/test_agents_metrics_api.py tests/test_clients_conflicts_viewings.py tests/test_dashboard.py` & `node --test tests/ui/test_agents_chart.mjs` |
| **13. Media lifecycle & maintenance** | `app/media_store.py`, `app/media_lifecycle.py`, `app/media_maintenance.py`, `app/worker.py` (`mm-media-worker`), `app/messaging.py` (`on_stored`), `app/routes/media_admin.py`, `app/static/js/devmedia.js`. | `grep -rn "media_lifecycle\|media_maintenance\|MediaJob\|MaintenanceRun\|media_pending_deletions" app/ tests/` | `TEST_DATABASE_URL=... pytest tests/test_media_lifecycle.py tests/test_media_maintenance.py` |
| **14. Evolution vs. Meta provider split** | `app/integrations/evolution.py`, `app/integrations/whatsapp.py`, `app/messaging.py`, `app/outbound_queue.py`, `app/worker.py`, `app/routes/whatsapp.py`, `app/routes/developer.py`, `app/routes/dashboard.py`, `app/services.py` (`automation_settings`, `create_account`), `app/static/js/whatsapp.js`, `settings.js`, `cost.js`, `developer.js`, plus `whatsapp_gateway/backend/*`. | `grep -rn "whatsapp_provider\|is_evolution_active\|PROVIDER_EVOLUTION" app/ whatsapp_gateway/ tests/` | `pytest tests/test_whatsapp.py tests/test_agent_lines.py tests/test_whatsapp_evolution.py tests/test_whatsapp_evolution_forever.py tests/test_whatsapp_diagnostics.py whatsapp_gateway/tests/test_mirror_gateway.py` |
| **15. Bright Data & Facebook link analysis** | `app/integrations/brightdata.py`, `app/link_analysis.py`, `app/leads.py`, `app/messaging.py`, `app/ai.py` (`_link_previews_ready`), `app/agents_data.py` (`backfill_inquiries_for_url`, `record_scrape_failure`), `app/routes/developer.py` (`/brightdata*`), `app/routes/whatsapp.py` (`/facebook-posts*`), `app/static/js/media.js` & `developer.js`. | `grep -rn "brightdata\|FacebookPost\|LinkPreviewCache\|context_links" app/ tests/` | `pytest tests/test_brightdata_evolution_links.py tests/test_link_analysis.py tests/test_agents_data_layer.py` |
| **16. Duplicated logic (from Section 15)** | Update **all** copies together until refactored:<br>• Cairo TZ (`ZoneInfo("Africa/Cairo")`) & `_as_utc`: `app/agents_metrics.py`, `clients_service.py`, `messaging.py`, `workflow.py`, `routes/admin.py`, `routes/dashboard.py`.<br>• Effective conversation agent `coalesce(...)`: `app/routes/whatsapp.py:317` vs `app/routes/dashboard.py:259` & `app/agents_metrics.py:224`.<br>• Location dataset `egypt-locations.json`: `app/properties.py`, `app/routes/whatsapp.py`, `app/static/js/filters.js`, `app/static/sw.js`.<br>• Arabic normalization: `app/arabic_utils.py:normalize_arabic`, `app/properties.py:_norm_ar`, `app/corechat/geo.py:norm_ar`.<br>• `WHATSAPP_API_VERSION`: `app/integrations/whatsapp.py` (`v26.0`) vs `.env.example` (`v21.0`).<br>• Retention env var: `whatsapp_gateway/.env.example` (`RETENTION_DAYS`) vs `whatsapp_gateway/backend/config.py` (`EVOLUTION_RETENTION_DAYS`). | `grep -rn 'ZoneInfo("Africa/Cairo")\|egypt-locations\.json\|def _norm_ar\|def norm_ar\|def normalize_arabic' app/ whatsapp_gateway/` | Run the combined test suites of every touched module above. |

---

### 19.2 Hidden Couplings (Not Obvious from Imports)

These runtime contracts use string literals, JSONB keys, DOM events, or cryptographic hashes. Renaming either side breaks behavior silently without triggering an `ImportError`.

#### 1. Custom Browser DOM Events (`window` / element `dispatchEvent`)
| Event Name | Emitters / Listeners |
|---|---|
| `mm:data-mutated` | Emitted on every non-GET `api()` call (`api.js`); listened to by `app.js`, `agents.js`, `work.js`, `viewings.js`, `updates.js`, `workspace.js`. |
| `mm:before-route-leave` | Emitted by `app.js` on route change; cleans up timers/popovers in `accounts.js`, `admin.js`, `agents.js`, `clients.js`, `DateRangePicker.js`, `viewings.js`, `whatsapp.js`, `workspace.js`. |
| `mm:route-query-change` | Emitted by `app.js` on query-only hash changes; consumed by `accounts.js`, `admin.js`, `agents.js`, `workspace.js`. |
| `mm:wa-subroute` | Emitted by `app.js` when switching `#whatsapp` <-> `#whatsapp/<id>`; consumed by `whatsapp.js`. |
| `mm:drawer-close` | Emitted by `api.js`; listened to by `MediaUploadFlow.js`, `settings.js`, `ui.js`, `workspace.js`. |
| `mm:filters-updated` | Emitted by `filters.js`; consumed by `DataTable.js`, `clients.js`, `whatsapp.js`. |
| `mm:language-apply` | Emitted by `settings.js`, `SettingsPage.js`, `developer.js`; consumed by `app.js`, `viewings.js`. |
| `mm:language-changed` | Emitted by `i18n.js`; consumed by `corechat.js`. |
| `mm:sign-out-requested` | Emitted by `settings.js`, `SettingsPage.js`, `developer.js`; handled by `app.js`. |
| `mm:viewings-updated` | Emitted by `viewings.js` & `clients.js`; refreshes Viewing Bubble and viewings tables. |
| `mm:viewing-bubble-dock-refresh` | Emitted by `whatsapp.js` & `ChatView.js`; docks/undocks `#viewing-bubble` in `viewings.js`. |
| `ag:chart-idle` | Emitted by `AgentTimelineChart.js` when pointer/touch ends; resumes 10s live polling redraw in `agents.js`. |
| `mm:tasks-changed` / `mm:announcements-changed` | Internal to legacy `work.js`. |

#### 2. `localStorage` Keys
- `theme` (`app/templates/index.html` pre-paint script <-> `app/static/js/theme.js`)
- `mm.route_query.v1:<routeId>[/<subSegment>]` (`app/static/js/routing.js`, cleared on login/logout)
- `mm.cols.*` & `mm.density.*` (`app/static/js/api.js`, `workspace.js` `mm.cols.inventory.<code|hq>`, `DataTableState.js`)
- `COLS_MEDIA_MIGRATED_KEY` / `COLS_STATUS_MIGRATED_KEY` (`app/static/js/workspace.js`)
- `LAST_GOVERNORATE_KEY` (`app/static/js/filters.js`)
- `ownerInboxStorageKey(user)` (`app/static/js/whatsapp.js`)

#### 3. Cross-Module `ApplicationSetting` String Keys
| Key / Prefix | Modules Reading / Writing |
|---|---|
| `display_name` | `services.py`, `routes/admin.py`, `routes/auth.py`, `routes/developer.py` |
| `whatsapp_provider` | `services.py`, `integrations/evolution.py`, `routes/dashboard.py`, `routes/developer.py` |
| `whatsapp_visibility` | `messaging.py`, `clients_service.py`, `corechat/executor.py`, `routes/whatsapp.py` |
| `ai_model` | `routes/ai.py`, `properties.py`, `outbound_queue.py`, `corechat/copilot.py`, `corechat/interpreter.py` |
| `ai_enabled`, `ai_mode`, `ai_confidence`, `ai_last_error`, `ai_traffic_high_at` | `ai.py`, `routes/ai.py`, `services.py` |
| `ai_circuit_breaker`, `ai_stage_averages` | `ai_pending.py` |
| `ai_property_parse_prompt`, `ai_parse_working_model`, `core_fields_config` | `properties.py`, `routes/developer.py` |
| `perm_defaults` | `permissions.py`, `routes/developer.py` |
| `auth_*`, `ai_*` (limits) | `services.py` |
| `media_*`, `media_last_monthly_at`, `media_last_yearly_at` | `media_lifecycle.py`, `media_maintenance.py`, `routes/media_admin.py` |
| `outbound_*` (49 keys), `wa_conv_anomaly_<cid>`, `wa_phrasing_*`, `wa_num_verified_*` | `outbound_config.py`, `outbound_queue.py` |
| `wa_last_error`, `wa_last_webhook_at[_<id>]`, `wa_webhook_issues`, `wa_line_<id>_*` (incl. `wa_line_<id>_self_lid`) | `messaging.py`, `integrations/evolution.py`, `routes/developer.py`, `routes/whatsapp.py` |

#### 4. `AppSecret` Encrypted Key Names (`app_secrets.name`)
- `gemini_api_key` (`integrations/gemini.py`, `routes/ai.py`)
- `whatsapp_access_token`, `whatsapp_phone_number_id`, `whatsapp_verify_token`, `meta_app_secret`, `wa_line_<id>_{token,verify_token,app_secret}` (`integrations/whatsapp.py`, `routes/developer.py`)
- `evolution_api_key`, `evolution_webhook_secret` (`integrations/evolution.py`, `routes/developer.py`)
- `brightdata_tokens` (`integrations/brightdata.py`)
- `agent_pw:<account_code>` (`services.py`: set on create/reset, deleted on soft-delete, decrypted only when `viewer.role == "owner"`)

#### 5. Critical JSONB Field Contracts
- **`user_accounts.settings`**: `language` (`services.py`, `routes/auth.py`, `properties.py`), `ai_mode` (`ai.py`, `routes/ai.py`), `wa_owner_inbox` (`routes/whatsapp.py`), dynamic last-chat keys (`routes/whatsapp.py`).
- **`messages.meta`**: `provider`, `evolution_key`, `evolution_message`, `remote_jid` (`integrations/evolution.py`, `messaging.py`, `routes/whatsapp.py`); `context_links` (`link_analysis.py`, `ai.py`, `agents_data.py`); `is_historical`, `resolved`, `backfilled_inquiries` (`agents_data.py`, `agents_metrics.py`); `outbound_job_state`, `guard_rule`, `anomaly_reason`, `pacing`, `reconciled`, `regenerated` (`outbound_queue.py`, `routes/whatsapp.py`); `edited`, `edit_history`, `deleted_on_whatsapp`, `evolution_media_archive_*` (`integrations/evolution.py`); `cross_agent_warning` (`messaging.py`, `ChatView.js`); `simulated`, `force_ai` (`ai.py`, `routes/developer.py`).
- **`central_properties.custom`**: Keys correspond to `custom_field_definitions.key`; `private=True` keys must be stripped before sending to non-privileged agents (`properties.py`), XLSX export (`properties.py`), CoreChat (`executor.py`), or Gemini (`search_engine.py`, `ai_presenter.py`).
- **`viewings.outcome`**: Extensible JSONB dict populated by `POST_VIEWING_ACTIONS` registry in `app/static/js/viewings.js` and persisted via `POST /api/viewings/<id>/outcome`.

#### 6. Buildless Static / Security Couplings
- **CSP Inline Script Hash**: `app/auth.py:117` hardcodes `'sha256-0lg95CMHbTuu+wEqpoDpxfl5jU2X0cA9zCOYV9YJUVI='` matching the exact byte-for-byte contents of the `<script>` tag in `app/templates/index.html`. Even a single whitespace change in that inline script breaks theme loading.
- **ESM Module Identity (`?v=...`)**: Because there is no bundler, importing `./foo.js?v=1` in one file and `./foo.js` in another creates two separate ES module singletons in the browser. Enforced by `tests/test_ui_workspace_layout.py:test_shared_js_modules_and_whatsapp_viewport_regression`.
- **Service Worker Cache Version (`sw.js`)**: Any static file addition/rename must be mirrored in `SHELL_ASSETS` and `CACHE_VERSION` bumped; `tests/test_pwa.py` verifies every `SHELL_ASSETS` URL returns HTTP 200.

---

## 20. CoreBrain (Core Product Identity Component)

### What CoreBrain Is
**CoreBrain** is a small, stylized geometric neural-node brain shared across Core products. Its job is to show—at a glance, without clutter—which part of CoreCRM is working for you right now.

When nothing is waiting, CoreBrain stays **completely plain and colorless** (neutral monochrome in both light and dark themes) so it never distracts you. The moment CoreCRM starts listening, searching, sorting, saving, loading visuals, syncing in the background, or checking your connection, only the matching region lights up in **vivid orange** (`#ff7a18` / `#ffb347`).

### Where CoreBrain Lives (Strict Single-Placement Rule)
- **Reusable Core Files**:
  - `core/corebrain/corebrain.css` (served at `/core/corebrain/corebrain.css`, pre-cached in `app/static/sw.js` `v55`)
  - `core/corebrain/corebrain.js` (served at `/core/corebrain/corebrain.js`, pre-cached in `app/static/sw.js` `v55`)
- **Exact Mount Point (Nowhere Else)**:
  - Mounted **once** inside `<aside class="side"><div class="foot">` (`#corebrain-mount`), at the bottom of the main side navbar directly next to the user account bar with the profile picture (PFP).
  - Positioned automatically on the **left** in English/LTR and on the **right** in Arabic/RTL via CSS logical properties.
  - **Transparent by design**: never placed inside a card, border, or differently colored container.
  - **Nowhere else**: never mounted in search bars, headers, modals, cards, or floating corners.

### The 6 Regions
| Region | Location on Brain | What It Means to a User |
|---|---|---|
| **Frontal** (`frontal`) | Front | Planning, building filters, creating or saving changes to records. |
| **Parietal** (`parietal`) | Top middle | Filtering, narrowing, and sorting lists or tables. |
| **Occipital** (`occipital`) | Back | Loading property photos, media previews, uploads, and rendering results. |
| **Temporal** (`temporal`) | Lower side | Listening while you type in search/CoreChat, understanding questions, and reading saved records. |
| **Cerebellum** (`cerebellum`) | Lower back | Quiet background syncing, WhatsApp/notification polling, and exporting files. |
| **Brainstem** (`stem`) | Base | Signing in, session verification, connecting, reconnecting, and offline status. |

### Visual States
| State | Appearance | Behavior & Timing |
|---|---|---|
| **Idle** | Plain neutral monochrome outlines & nodes; no glow, no motion. | Default state when nothing is waiting. Operations faster than **250ms** stay completely quiet (flicker guard). |
| **Listening (Typing Pulse)** | Soft brief orange pulse on **Temporal**. | Fires gently as you type in CoreChat or search bars, then fades when you pause. |
| **Working (Active)** | Vivid orange glow (`#ff7a18`) and gentle pulse on active region(s). | Stays visible at least **600ms** once shown so it never blinks abruptly. Multiple regions can glow simultaneously (reference-counted). |
| **Step Spark (Pipeline)** | Quick orange spark traveling along the bridge between regions. | Shown when a multi-step flow (like CoreChat search or AI property parse) hands off to the next region. |
| **Finished (Done)** | Brief warm amber flash (`#ff9d42`), then returns to monochrome. | Confirms a visible operation completed cleanly. |
| **Error** | Failing region turns red (`#ef4444`) briefly, then clears. | Signals a failed save, load, or query that needs attention. |
| **Connecting** | Smooth steady orange pulse on **Brainstem**. | App startup / session handshake (`/api/auth/me`). |
| **Reconnecting** | Faster amber pulse (`#f59e0b`) on **Brainstem**. | Browser returned online or a network request dropped and is retrying. |
| **Offline** | Brain dims softly; **Brainstem** holds a steady muted red (`#b94a4a`/`#c95656`). | Browser is offline; clears automatically when connection returns. |
| **Reduced Motion** | Static calm glow with **no pulsing** and **no traveling sparks**. | Honors `prefers-reduced-motion: reduce` and `[data-reduced-motion="true"]`. |

---

## 21. Complete Process & CoreBrain State Registry

Every real user-facing and background process discovered across the CoreCRM codebase and how it is wired to `CoreBrain`:

| Process / Feature Name | Where It Lives (File / Module) | What It Actually Does | CoreBrain Region(s) / Pipeline | Method & State Triggered |
|---|---|---|---|---|
| **App Boot & Session Handshake** | `app/static/js/app.js` (`loadSession`) → `app/routes/auth.py` (`/api/auth/me`) | Checks active session, loads user profile, permissions, language, and CSRF token. | `stem` | `setConnection('connecting')` → `'online'` (or `'offline'`/`'reconnecting'` on network error) |
| **Sign-In, Logout & Password Change** | `app/static/js/app.js`, `settings.js`, `SettingsPage.js` → `app/routes/auth.py` (`/api/auth/login`, `/logout`, `/owner-password`, `/language`, `/notifications`) | Authenticates user, updates password/language/notification prefs, or signs out and resets state. | `stem` | `run('stem', ...)` via `api.js`; `reset()` + `unmount()` on logout; red error on failure |
| **Network Online / Offline Recovery** | `core/corebrain/corebrain.js` (`bindNetworkEvents`), `app/static/js/api.js` | Detects browser `offline`/`online` events and fetch network failures; restores `'online'` on next successful API call. | `stem` (+ dimmed brain when offline) | `setConnection('offline' \| 'reconnecting' \| 'online')` |
| **CoreChat Live Typing** | `app/static/js/corechat.js` (`#corechat-input`) | Listens to user keystrokes (throttled every 180ms) while composing an Arabic/English CRM query. | `temporal` | `pulse('temporal', { duration: 420 })` |
| **CoreChat Stateless AI Query** | `app/static/js/corechat.js` (`sendQuery`) → `app/routes/corechat.py` → `app/corechat/copilot.py` | Interprets natural-language query, plans filters, narrows/sorts DB matches, fetches records, and renders cards. | `temporal` → `frontal` → `parietal` → `temporal` → `occipital` | `run(5-step pipeline, promise)` with synaptic sparks; red on failure; silent clear on abort |
| **Search Inputs Live Typing** | `app/static/js/components/Input.js` (`createSearchInput` — used by `DataTable`, `ClientList`, `clients.js`, `agents.js`) | Listens to live search typing across HQ inventory, sub-inventories, WhatsApp, clients, and accounts. | `temporal` | `pulse('temporal', { duration: 420 })` (throttled 180ms) |
| **AI Property Post Parser** | `app/static/js/workspace.js` → `app/routes/properties.py` (`/api/properties/ai-parse`) | Sends pasted Arabic/English listing text to Gemini and extracts structured property fields. | `temporal` → `frontal` | `run([['temporal'], ['frontal']], ...)` via `api.js` |
| **Create / Edit / Publish / Delete Property** | `app/static/js/workspace.js` → `app/routes/properties.py` (`POST`/`PATCH`/`PUT`/`DELETE /api/properties*`) | Creates, edits, publishes, unpublishes, updates access, or deletes HQ listings and sub-inventory links. | `frontal` | `run('frontal', ...)` via `api.js`; amber done / red error |
| **Core & Custom Fields Management** | `app/static/js/workspace.js` → `app/routes/properties.py` (`/api/fields*`) | Adds, edits, reorders, hides, or deletes core/custom property fields. | `frontal` (writes) / `temporal` (reads) | `run('frontal' \| 'temporal', ...)` via `api.js` |
| **Sub-Inventories Management** | `app/static/js/workspace.js` → `app/routes/properties.py` (`/api/inventories*`, `/api/entries*`) | Creates/updates/deletes sub-inventories and links/removes HQ property entries. | `frontal` (writes) / `parietal` (filtered entries) / `temporal` (reads) | `run(...)` via `api.js` |
| **HQ Inventory Excel Export (.xlsx)** | `app/static/js/workspace.js` → `app/routes/properties.py` (`/api/properties/export`) → `app/excel.py` | Generates and downloads an `.xlsx` workbook matching active filters and sort order. | `cerebellum` | `run([['cerebellum']], fetch)` |
| **Table / List Filtering & Sorting** | `app/static/js/components/DataTable.js`, `DataTableState.js`, `filters.js`, `workspace.js`, `clients.js`, `agents.js`, `admin.js`, `whatsapp.js` | Applies query filters (`q`, `city`, `status`, `range`, `date_from/to`, price/area bounds, `sort`/`dir`) across all tables & lists. | `parietal` | `run('parietal', ...)` via `api.js` when filter/sort query params are present |
| **Reading Records & Detail Views** | `app/static/js/workspace.js`, `clients.js`, `whatsapp.js`, `agents.js`, `accounts.js`, `admin.js`, `app.js` (`#home`) | Fetches property details, client profiles, unified chat history, conversation threads, dashboard KPIs, audit logs, and accounts. | `temporal` | `run('temporal', ...)` via `api.js` |
| **Property & Field Media Uploads** | `app/static/js/components/MediaUploadFlow.js`, `api.js` (`upload`, `uploadWithProgress`) → `app/routes/properties.py` (`/media`) | Uploads property photos, videos, and custom-field media attachments with progress tracking. | `occipital` → `frontal` | `run([['occipital'], ['frontal']], promise)` |
| **Progressive Image & Media Loading** | `app/static/js/app.js` (`REVEAL_IMG_SELECTOR` observer), `media.js` | Loads property thumbnails, galleries, link previews, Facebook post thumbs, and contact avatars. | `occipital` | `track('occipital')` (250ms flicker guard keeps cached images silent) |
| **Client Notes, Transfers, Conflicts & Viewings** | `app/static/js/clients.js`, `viewings.js` → `app/routes/clients.py` (`/api/clients/*`, `/api/conflicts/*`, `/api/viewings/*`) | Saves client notes, transfers ownership (single/bulk), resolves conflicts, schedules/updates/cancels viewings, logs outcomes. | `frontal` (mutations) / `parietal` (filtered lists) / `temporal` (detail reads) | `run(...)` via `api.js` |
| **WhatsApp Messaging, Waitlist & AI Review** | `app/static/js/whatsapp.js`, `components/ChatView.js` → `app/routes/whatsapp.py`, `app/routes/ai.py` | Sends/forwards/deletes messages, marks read, saves waitlist, assigns chats, resumes sending, approves/dismisses AI replies. | `frontal` (actions) / `temporal` (thread & AI decisions reads) | `run(...)` via `api.js` |
| **Global Activity & Incoming-Message Polling** | `app/static/js/work.js` (15s `/api/activity`), `notifications.js` | Polls notifications and incoming unread WhatsApp messages every 15s and on mutations. | `cerebellum` | `run('cerebellum', ...)` via `api.js` (concurrent-safe with foreground work) |
| **Viewing Bubble Polling** | `app/static/js/viewings.js` (30s `/api/viewings/bubble`) | Polls upcoming/overdue viewings every 30s to keep the floating viewing bubble accurate. | `cerebellum` | `run('cerebellum', ...)` via `api.js` |
| **WhatsApp Inbox & Agent Counts Polling** | `app/static/js/whatsapp.js` (8s `/api/whatsapp/conversations`, `/api/whatsapp/agents`) | Refreshes conversation lists and per-agent unread counts in the background while on `#whatsapp`. | `cerebellum` | `run('cerebellum', ...)` via `api.js` |
| **Evolution QR Provisioning & Chat Sync** | `app/static/js/settings.js`, `whatsapp.js`, `developer.js` → `/evolution/provision`, `/qr`, `/sync`, `/logout` | Pairs Evolution API WhatsApp lines via QR and syncs recent chats into CRM. | `cerebellum` (sync) / `frontal` (provision/logout) | `run('cerebellum' \| 'frontal', ...)` via `api.js` |
| **Account, Permission & Developer Admin** | `app/static/js/accounts.js`, `developer.js`, `devmedia.js`, `devlog.js`, `updates.js` → `/api/accounts/*`, `/api/dev/*`, `/api/updates/*` | Manages team accounts, permissions, Bright Data tokens, AI limits/prompts/simulator, media maintenance runs, live logs, and release notes. | `frontal` (saves/triggers) / `cerebellum` (live logs & media overview polls) / `temporal` (reads) | `run(...)` via `api.js` |
