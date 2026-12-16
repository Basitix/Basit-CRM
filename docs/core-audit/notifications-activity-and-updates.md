# Notifications, Activity Feed, Announcements & Product Updates

## Purpose
Delivers per-user in-app activity bell notifications, broadcast announcements with draft/read/clear tracking, "What's New" pinned product updates, and a multi-tab browser notification client (in-app toasts, Service Worker system notifications, Web Audio chime, vibration, and app badges).

## Where it lives
- **Backend**:
  - `app/workflow.py` (L16–188, L493–680 — `emit()`, `list_events()`, `mark_read()`, `_incoming_whatsapp_summary()`, announcements CRUD/drafts/delivery/read/clear)
  - `app/routes/work.py` (`/api/activity`, `/api/activity/read`, `/api/announcements*`)
  - `app/routes/developer.py` (L208–226 — `/api/dev/announcements*`)
  - `app/routes/updates.py` (75 lines — `/api/updates/latest`, `/api/updates`, `POST/DELETE /api/updates`)
  - `app/services.py` (`DEFAULT_NOTIFICATION_SETTINGS`, `normalize_notification_settings()`)
  - `app/models.py`: `ActivityEvent` (L257), `Announcement` (L271), `AnnouncementRecipient` (L284)
- **Frontend**:
  - `app/static/js/notifications.js` (1,478 lines — toast stack, SW system notifications, `BroadcastChannel("corecrm-notifications")`, Web Audio chime, vibration, badges, settings UI)
  - `app/static/js/updates.js` (58 lines — 30s polling banner + dev admin CRUD)
  - `app/static/js/work.js` (15s polling of `/api/activity`)
  - `app/static/sw.js` (`notificationclick` handler)
- **Tests**: `tests/test_work.py`, `tests/test_whatsapp_notifications_and_read_sync.py` (5 tests), `tests/ui/test_notifications.mjs` (10 scenarios, 536 lines)

## How it works
- **Event Bus & Activity Feed**: Any backend module calls `workflow.emit(recipients, type_, description, link, property_code, actor, meta)` to insert `ActivityEvent` rows. `work.js` polls `GET /api/activity` every 15s (plus `visibilitychange` and `mm:data-mutated`); `workflow.list_events()` returns the latest 50 events, unread count, AND an inline `_incoming_whatsapp_summary(actor)` block.
- **Announcements & Product Updates**: Owners/developers create announcements (`audience`: `all|selected|developer`, optional `draft` state) generating `AnnouncementRecipient` rows with per-user `read_at`/`cleared_at`. Developers post pinned release notes (`ApplicationSetting["app_updates"]`, capped at 50) polled every 30s by `updates.js`.
- **Browser Notification Client (`notifications.js`)**: Consumes polled events, deduplicates across tabs via `BroadcastChannel("corecrm-notifications")`, shows up to 3 stacked in-app toasts (with overflow queue, RTL swipe, long-press mute), fires Service Worker notifications when hidden, plays a two-tone Web Audio chime (3s throttle), updates `document.title` / nav badge / `navigator.setAppBadge`, and syncs preferences via `PATCH /api/auth/notifications` + `localStorage`.

## External dependencies
- **Libraries**: `Flask`, `SQLAlchemy`, `zoneinfo`; browser Web Notifications API, Service Worker API, `BroadcastChannel`, Web Audio API, Badging API, Vibration API.
- **Env vars / Secrets**: None.

## Data & DB
- **Reads/Writes**: `activity_events`, `announcements`, `announcement_recipients`, `application_settings` (`app_updates`), `user_accounts.settings["notifications"]`.
- **Reads (inside `_incoming_whatsapp_summary`)**: `conversations`, `messages`, `message_media`, `client_contacts`, `whatsapp_phone_numbers`, `user_accounts`.
- **Migrations needed**: Replace `ActivityEvent.property_code` column with generic `entity_type`/`entity_id`; add composite index `(account_id, read_at, id)` on `activity_events`.

## Coupling
- **Imports from app**: `workflow.list_events()` directly imports `leads`, `messaging`, and 6 WhatsApp/contact ORM models for `_incoming_whatsapp_summary()`; `emit()` is called by 7 backend modules (`workflow`, `properties`, `messaging`, `ai`, `outbound_queue`, `clients_service`, `assignments`).
- **Hard-coded values**: `CAIRO = ZoneInfo("Africa/Cairo")`, 50-event limit, 100-announcement limit, `app_updates` `KEEP = 50`, UI hash links (`#tasks`, `#announcements`, `#whatsapp/...`), `BroadcastChannel("corecrm-notifications")`, brand string `"CoreCRM"`, `localStorage` keys `mm.notif_prefs.v1:<userCode>`, polling intervals (15s activity, 30s updates).
- **CRM-specific logic mixed in**: `_incoming_whatsapp_summary()` inside `list_events()`, `ActivityEvent.property_code`, and `notifications.js` hardcoded handling of WhatsApp chat muting (`muted_chats`) and `waitlist.fulfilled`.
- **Global state**: In-memory toast stack/seen-ID sets and `BroadcastChannel` instance inside `notifications.js`.

## Configuration today
- **Per-user DB + `localStorage`**: `UserAccount.settings["notifications"]` (sound, browser push, in-app toast, muted chats, etc.).
- **Hard-coded**: Polling cadence (15s/30s), toast cap (3), auto-dismiss (6s), chime frequencies, event retention (none), feed enrichment providers.

## Extraction rating (1-5 each, with a one-line justification)
- **Separability: 3/5** — `ActivityEvent`, `Announcement`, `routes/updates.py`, and the browser toast/channel coordinator are largely domain-agnostic, but `_incoming_whatsapp_summary()` and `notifications.js` WhatsApp handlers are baked directly in.
- **Editability: 3/5** — Backend `emit()`/`Announcement` code is concise; frontend `notifications.js` is 1,478 lines handling both generic toast/push orchestration and WhatsApp chat suppression.
- **Configurability: 3/5** — User notification preferences are rich, but polling intervals, feed enrichers, channel names, and retention policies are hard-coded.
- **Test coverage / verifiability: 4/5** — Strong tests for activity, announcements, WhatsApp read sync, and 10 frontend scenarios in `test_notifications.mjs`, **except `app/routes/updates.py` has zero backend tests** (static audit did not run tests).
- **Overall Core-readiness: 3.25/5**

## Extraction plan
1. Extract backend `packages/py-core/basitix_core/notifications/` (`events.py`, `announcements.py`, `product_updates.py`, `blueprint.py`) with generic `entity_type`/`entity_id` columns and a **feed-enricher hook registry** so CRM registers `_incoming_whatsapp_summary` externally.
2. Add `ETag` / watermark (`?after_id=`) support to `GET /api/activity` to avoid 7–9 SQL queries every 15s per user, and add a configurable retention pruner.
3. Extract frontend `packages/ui/notifications/` (`NotificationHub.js`, `ToastStack.js`, `SoundChime.js`, `TabSync.js`) parameterized by app channel name, storage prefix, and domain event formatters.
4. Proposed public interface:
   ```python
   class NotificationService:
       def emit(self, recipient_ids: Sequence[int], event_type: str, description: str, *,
                link: str | None = None, entity_type: str | None = None, entity_id: str | None = None,
                actor_code: str | None = None, meta: dict | None = None, allow_self: bool = False) -> list[ActivityEvent]: ...
       def register_feed_enricher(self, key: str, fn: Callable[[Principal], dict]) -> None: ...
       def list_feed(self, actor: Principal, *, after_id: int | None = None, limit: int = 50) -> dict: ...
   ```
5. **Extension points**: `FeedEnricher` hooks (WhatsApp unread summary, POS order alerts, Teacher reminders), transport sinks (in-app, Web Push, SSE/WebSocket), frontend event-type renderers.

## Risks & blockers
- **Polling DB load**: `GET /api/activity` executes ~7–9 SQL queries every 15s per active tab with no `ETag` or watermark fast-path.
- **Unbounded `activity_events` growth**: No retention/pruning job and no composite index `(account_id, read_at, id)`.
- **Null-owner crash**: `workflow.create_dev_announcement()` dereferences `owner_account().id` without guarding `None`.
- **Untested endpoint & uncleaned storage**: `app/routes/updates.py` has 0 tests; `mm.notif_prefs.v1:*` and `mm.notif_prompted.v1:*` in `localStorage` are not cleared on logout; `updates.js` and `notifications.js` call `api()` directly rather than `dataLayer`.

## Effort
**M** — Depends on [auth-system.md](./auth-system.md), [roles-and-permissions.md](./roles-and-permissions.md), and [secrets-and-settings.md](./secrets-and-settings.md). High reuse across all Basitix apps.
