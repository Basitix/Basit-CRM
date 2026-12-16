# Offline Tier: Snapshot Policy, Phone Scanner, IndexedDB, LocalStorage & Owner Crypto

## Purpose
Delivers a strict, fail-closed, role-tiered read-only offline mode: the backend builds stripped/redacted snapshots (`offline_policy`, `phone_scanner`) with remote device revocation (`OfflineDevice`), while the browser persists agent snapshots in IndexedDB (`offlineStore`), encrypts owner snapshots under a PIN-derived WebCrypto AES-256-GCM key (`ownerCrypto`), and mediates online/offline reads via `dataLayer`.

## Where it lives
- **Backend**:
  - `app/offline_policy.py` (568 lines — `CACHE_POLICY`, `STATIC_FIELD_REGISTRY`, `is_field_private()`, `build_capabilities()`, `build_field_policy()`, `build_snapshot()`)
  - `app/routes/offline.py` (154 lines — `GET /api/offline/snapshot`, `GET /api/offline/devices`, `POST /api/offline/devices/<id>/revoke`, `DELETE /api/offline/devices/<id>`)
  - `app/phone_scanner.py` (86 lines — `SCANNER_VERSION=1`, Egyptian mobile/landline regexes, `scan_message_row()`, `rescan_messages()`)
  - `app/models.py`: `OfflineDevice` (L1027), `Message.has_phone`/`scanner_version` + `_scan_message_phone_hook` (L388–404), `UserAccount.perm_version` + `_bump_user_perm_version_hook` (L406–415)
  - Migrations: `y8s9u0v1w2x3_offline_snapshot_groundwork.py`, `a0u1w2x3y4z5_offline_devices.py`
- **Frontend**:
  - `app/static/js/offlineStore.js` (610 lines — IndexedDB `basitix-offline` v1 with 8 stores, atomic full-replace, encrypted owner blob, lease/perm_version reconciliation, delta sync)
  - `app/static/js/ownerCrypto.js` (295 lines — WebCrypto PBKDF2-SHA256 200k iters + AES-256-GCM DEK wrap, 5-min inactivity auto-lock, in-memory Arabic search index)
  - `app/static/js/dataLayer.js` (851 lines — online/offline read facade, `SCREEN_CACHE_POLICY`, client-side filter/sort/pagination fallback, Layer-2 write guard)
  - `app/static/js/components/OfflineBanner.js` (62 lines), `app/static/js/components/PrivateValue.js` (99 lines)
  - `localStorage` / `sessionStorage` usage spread across `theme.js`, `ownerCrypto.js`, `routing.js`, `notifications.js`, `workspace.js`, `api.js`, `DataTable.js`, `agents.js`, `filters.js`, `whatsapp.js`, `clients.js`
- **Tests**: `tests/test_offline_snapshot_and_phone_scanner.py` (295 lines), `tests/test_owner_offline_tier.py` (108 lines), `tests/ui/test_data_layer.mjs`, `test_offline_store_and_private_value.mjs`, `test_owner_crypto_and_tier.mjs`, `test_offline_lifecycle.mjs`

## How it works
- **Backend Snapshot & Redaction**: SQLAlchemy `before_insert`/`before_update` hooks run `phone_scanner.scan_message_row()` to flag Egyptian phone numbers on every `Message`. `GET /api/offline/snapshot` registers `OfflineDevice` (`X-Device-Id`, `X-Device-Label`), returns `403 device_revoked` (`wipe: True`) if revoked, and builds a gzipped JSON snapshot (`Cache-Control: no-store`) governed by fail-closed `CACHE_POLICY` and `STATIC_FIELD_REGISTRY` (agents receive 28 allowlisted property fields, zero clients, and phone/media-redacted messages; owners receive full data + 90-day chat window + `?after_id=&delta=1` support).
- **IndexedDB & Owner Crypto**: `offlineStore.js` manages IndexedDB `basitix-offline` v1 (`meta`, `properties`, `inventories`, `lookups`, `messages`, `agents`, `clients`, `fields`). For agents, writes an atomic full-replace transaction across all stores. For owners, clears all 7 plaintext stores and saves one AES-256-GCM ciphertext blob in `meta["owner_encrypted_payload"]`, wrapped by a non-extractable DEK derived via PBKDF2-SHA256 (200,000 iterations) in `ownerCrypto.js`, auto-locking after 5 minutes of inactivity.
- **Read-Only Offline Facade (`dataLayer.js`)**: Detects offline state solely from failed network requests (`ApiError` status `0` / `TypeError`, never `navigator.onLine`), installs Layer-2 write guard in `api.js`, and serves client-side filtered/sorted/paginated reads from IndexedDB or `_decryptedOwnerCache`.
- **Browser `localStorage` / `sessionStorage` Inventory**: 14 `localStorage` keys (`theme`, `basitix.device_id`, `mm.route_query.v1:*`, `mm.notif_prefs.v1:*`, `mm.notif_prompted.v1:*`, `mm.cols.workspace*`, `mm.cols.inventory.*`, `mm.density.workspace.*`, `agents.response_rate`, `mm.last-egypt-governorate`, `wa-owner-inbox-agent:*`, `cl-owner-inbox:*`) and 3 `sessionStorage` keys (`mm.wa.pending_draft.v1`, `wa-owner-inbox-agent`, `ai-owner-queue-agent`).

## External dependencies
- **Backend**: `Flask`, `SQLAlchemy`, stdlib `gzip`, `re`.
- **Frontend**: WebCrypto API (`crypto.subtle`), IndexedDB, StorageManager (`navigator.storage.persist`), `localStorage`/`sessionStorage`.
- **Env vars**: `OFFLINE_SNAPSHOT_LEASE_HOURS` (default `48`), `OFFLINE_OWNER_CHAT_DAYS` (default `90`).
- **DB settings**: `offline_snapshot_lease_hours`, `offline_owner_chat_days`.

## Data & DB
- **Writes/Reads**: `offline_devices` (`OfflineDevice`, unique `(user_id, device_id)`), `messages.has_phone`/`scanner_version`.
- **Reads**: `central_properties`, `property_media`, `inventories`, `inventory_entries`, `custom_field_definitions`, `user_accounts`, `client_contacts`, `conversations`, `whatsapp_phone_numbers`, `messages`.
- **Migrations needed**: `offline_devices` table is already 100% generic Core; keep CRM snapshot section builders in the CRM app.

## Coupling
- **Generic Core-ready pieces**: `OfflineDevice` + device revocation routes (`routes/offline.py`), `ownerCrypto.js` (WebCrypto PIN wrap + auto-lock), `offlineStore.js` IndexedDB/encryption lifecycle, and a unified `StorageNamespace` wrapper for `localStorage`.
- **CRM-specific pieces**: `CACHE_POLICY`, `STATIC_FIELD_REGISTRY`, `_build_*_section()` in `offline_policy.py`; `phone_scanner.py` Egyptian regexes; `dataLayer.js` entity adapters (`getProperties`, `getClients`, `getConversations`, `getAgentsOverview`) and 7 CRM IndexedDB store names.
- **Global state**: `_decryptedOwnerCache` (`offlineStore.js`), `_activeDek` & `_searchIndex` & inactivity timer (`ownerCrypto.js`), `_offline` flag & listener sets (`dataLayer.js`).

## Configuration today
- **DB > Env > Default**: `offline_snapshot_lease_hours` (48h), `offline_owner_chat_days` (90d).
- **Hard-coded**: `DEFAULT_PBKDF2_ITERATIONS = 200000`, `DEFAULT_AUTO_LOCK_MS = 5 min`, `REFRESH_THROTTLE_MS = 5 min`, IndexedDB name `basitix-offline`, 8 object store names, `CACHE_POLICY` matrix, `STATIC_FIELD_REGISTRY`, Egyptian phone regexes, fragmented `localStorage` prefixes (`mm.*`, `basitix.*`, `wa-*`, `cl-*`, `agents.*`).

## Extraction rating (1-5 each, with a one-line justification)
- **Separability: 3/5** — `ownerCrypto.js`, `OfflineDevice` revocation, and the generic IndexedDB/reconciliation core are cleanly separable, while `offline_policy.py` and `dataLayer.js` embed CRM entity schemas and adapters.
- **Editability: 2/5** — Contract drift between Python `offline_policy.py` and JS `dataLayer.js`/`offlineStore.js`/`app.js` has already introduced multiple silent schema mismatches and an auto-lock bypass bug.
- **Configurability: 3/5** — Lease TTL and owner chat window are configurable; PBKDF2/auto-lock timers, store schemas, redaction policies, and storage key prefixes are hard-coded.
- **Test coverage / verifiability: 3/5** — Good isolated unit tests in Python (2 suites) and Node (4 suites), **but zero cross-language contract tests** feeding real `build_snapshot()` JSON into `offlineStore.js`/`dataLayer.js` and zero real IndexedDB tests (static audit did not run tests).
- **Overall Core-readiness: 2.75/5**

## Extraction plan
1. Extract reusable Core primitives first:
   - `packages/py-core/basitix_core/offline/` (`devices.py` [`OfflineDevice` + revoke/delete endpoints], `policy.py` [fail-closed `FieldPolicyRegistry` + gzipped snapshot endpoint builder], `scanners.py` [pluggable PII/phone regex scanner]).
   - `packages/ui/offline/` (`pinCrypto.js` [WebCrypto PBKDF2 + AES-GCM + auto-lock], `indexedDbVault.js` [schema-driven atomic store + encrypted tier + lease/`perm_version` lifecycle], `networkGuard.js` [real-request offline detector + write guard], `scopedStorage.js` [user-scoped `localStorage`/`sessionStorage` namespace wiped cleanly on logout]).
2. Keep CRM snapshot section builders and `dataLayer.js` CRM entity filter adapters in the CRM app, backed by a shared JSON schema contract test in CI.
3. Proposed public interface:
   ```js
   export function createPinVault(cfg: { pbkdf2Iterations?: number; autoLockMs?: number }): PinVault;
   export function createOfflineStore(cfg: {
     dbName: string; version: number; stores: StoreSpec[];
     vault: PinVault; fetchSnapshot: (opts) => Promise<SnapshotPayload>;
   }): OfflineStore;
   export function createScopedStorage(prefix: string, getUserKey: () => string): ScopedStorage;
   ```
4. **Extension points**: Per-app `SnapshotSectionBuilder`s, `FieldPolicyRegistry`, `PiiScanner` regex packs, `EntityOfflineAdapter`s.

## Risks & blockers
- **Auto-lock bypass while offline (CRITICAL — `app.js:394-398, 841-844`)**: When the 5-minute owner auto-lock fires, `app.js` calls `renderRoute()` without clearing `activeRouteBase = null`, so `renderRoute()` returns early and **leaves decrypted owner data visible on screen**.
- **Offline agent boot breaks `#whatsapp` (`app.js:151` vs `offline_policy.py:168`)**: `offline_policy` emits capability keys (`chats.view`) instead of backend permission keys (`whatsapp.view_assigned`), causing `ROUTES` to block `#whatsapp` when an agent boots offline.
- **Backend ↔ Frontend snapshot field mismatches (HIGH)**: `offline_policy.py` emits `account_code` & `primary_agent_id` & `{areas, types, inventories}`, while `dataLayer.js`/`offlineStore.js`/`ownerCrypto.js` read `a.code`, `c.owner_agent?.code`, and omit `fields`/`inventory_entries`.
- **Async race on expired snapshots (`app.js:860-936`) & PIN wrap wiped on normal login (`app.js:229`)**: Fire-and-forget `isCurrentSnapshotExpired().then(...)` races against screen render; `renderLogin()` wipes `owner_key_wrap` on every normal re-login.
- **Unbounded agent message snapshot (`offline_policy.py:462`)**: Agent `FILTER_NO_PHONE` messages have no time/row cap (unlike owner's 90-day window); monolithic owner JSON blob re-encrypts everything on every chat delta.
- **Unscoped `localStorage` & unwired code**: `mm.cols.workspace`, `mm.cols.inventory.*`, `agents.response_rate` leak across users on shared devices; `sessionStorage` keys aren't cleared on logout; `syncOwnerChatDelta()` and `searchOwnerMemory()` are dead/unwired in prod; mobile `SettingsPage.js` omits Owner Offline PIN & Devices UI.

## Effort
**L** — Depends on [auth-system.md](./auth-system.md), [roles-and-permissions.md](./roles-and-permissions.md), [pwa-and-service-worker.md](./pwa-and-service-worker.md), and fixing the contract/auto-lock bugs above before extraction.
