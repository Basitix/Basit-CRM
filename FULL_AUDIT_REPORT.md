# Full Codebase Audit Report

**Audit date:** 2026-12-13
**Scope:** Main CRM and WhatsApp Gateway code in the current workspace
**Modification status:** Application code was not modified. Repository changes and deletions that existed before the audit were left untouched.

## Executive Summary

The project has strong tenant boundaries for several core flows: per-request session verification, WhatsApp conversation ownership, client conflict detection, HQ property access grants, and session invalidation after password reset/logout are implemented substantially and 68 focused high-risk tests passed. The main confirmed reliability concerns are account disablement and WhatsApp/queue cleanup, weak inventory ownership checks, and significant test-suite drift from the current permission and inventory model.

The audit did not confirm a property-visibility failure in the HQ inventory path. Published properties require an explicit `PropertyAccess` row for agents without an owner grant, and unpublished/draft/deleted properties are hidden except for the account that created them. This behavior is consistent with the documented rule that HQ publishing controls agent visibility.

The broad suite was not usable as a clean release gate. It reached 340 passing tests, but 22 tests failed and 231 setup/tests errored. Many failures are from tests requesting permission keys that no longer exist in `app/permissions.py`, while an operations restore test and later suite cleanup exposed additional test-environment drift. The 231 setup errors occurred as cascading PostgreSQL errors after the suite's database state changed; they should not be reported as 231 separate confirmed application bugs.

## Critical Findings Requiring Immediate Attention

1. **F-001 — P1: Disabling or resetting an agent does not revoke already queued WhatsApp sends or necessarily terminate the agent's WhatsApp line.**
2. **F-002 — P1: Sub-inventory APIs have missing ownership/authorization checks at the inventory lookup boundary.**

## Full Findings Categorized by Subsystem

### Authentication and Session Management

#### F-001 — P1 / Authentication, WhatsApp, Queue

**Status:** Confirmed

**Affected subsystem:** Agent disable/reset/delete; Evolution and Official WhatsApp lines; outbound queue.

**Relevant locations:**
- `app/services.py` — `set_status()`
- `app/routes/accounts.py` — `/api/accounts/<code>/disable`
- `app/services.py` — `reset_password()`
- `app/routes/auth.py` — `logout()`
- `app/outbound_queue.py` — `enqueue_outbound_job()`, `execute_claimed_job()`, `process_outbound_jobs()`
- `app/integrations/evolution.py` — `logout_line()`
- `app/messaging.py` — `send_message()`, `can_send()`

**Root cause:**
Account/session invalidation increments `session_version`, but it does not revoke queued outbound jobs or deactivate the account's WhatsApp line. `set_status()` only changes account status and the session version. Password reset also only changes credentials and session version. The dedicated Evolution line remains configured unless the account is soft-deleted, in which case `delete_account()` deactivates the line and, for Evolution, attempts remote logout.

Normal CRM logout intentionally does not call `logout_line()`. That behavior is consistent with the documented persistent-line model, but disablement and password reset are authorization-changing operations and should not leave the line usable for work belonging to a disabled account.

**Technical explanation:**
- `set_status(disabled)` updates status and `session_version`, but leaves `WhatsAppPhoneNumber.active=True` and the Evolution instance alive.
- `reset_password()` updates `session_version` and credentials but does not touch the WhatsApp line or existing outbound jobs.
- `delete_account()` deactivates the line and logs out Evolution, but disablement does not.
- The outbound worker is application-context-only and does not reload or verify account status before sending queued jobs.
- Route-time `can_send()` prevents a disabled/invalid session from initiating a new send, but already queued jobs are not necessarily canceled.

**Real-world consequences:**
- A disabled agent's WhatsApp account can remain connected to WhatsApp.
- Messages can continue to arrive and be stored under the line/conversation ownership model.
- In-flight or queued outbound jobs may still be sent after disablement or password reset.
- UI connection status can disagree with account authorization if it reports the Evolution instance as connected while the account is disabled.
- The operator loses a clear, consistent deauthorization guarantee.

**Reproduction:**
1. Create an active agent and Evolution line.
2. Pair the line and queue one or more outbound jobs.
3. Disable the agent through `POST /api/accounts/<code>/disable` or reset its password.
4. Observe that the CRM session is invalidated.
5. Observe whether the Evolution instance remains connected and queued jobs continue processing.

**Confirmed/suspected:** Confirmed for session invalidation; line and queued-send persistence is confirmed from code. Live provider behavior remains environment-dependent.

**Recommended correction:**
- Add a shared account-deauthorization service that:
  - increments `session_version`,
  - sets the WhatsApp line inactive,
  - logs out Evolution,
  - pauses or cancels queued jobs owned by the account,
  - invalidates refresh/reconnect logic for that account.
- Call it from disable, reset-password, delete, and optional normal CRM logout if disconnect-on-logout is a product requirement.
- Before sending an outbound job, verify the owning agent status and line status in the database transaction.

**Suggested regression test:**
Create a paired Evolution line and queued outbound job, disable the agent, and assert 401 for old sessions, no remaining active line, no remote instance, and no future outbound provider call. Add password-reset and delete variants.

#### F-003 — P2 / Authentication Policy

**Status:** Unverified policy gap

**Relevant locations:**
- `app/routes/auth.py` — `logout()`
- `app/static/js/app.js` — `signOut()`
- `app/routes/whatsapp.py` — `/my-line/evolution/logout`
- `app/integrations/evolution.py` — `logout_for_route()`, `logout_line()`

**Root cause:**
Logout and WhatsApp disconnect are separate operations. A CRM logout clears the Flask session and invalidates `session_version`, but it does not remove the Evolution/Meta line ownership or authorization.

**Technical explanation:**
This is intentional in the documented persistent WhatsApp model. WhatsApp pairing is treated as a line/account association rather than a browser-session association. However, the UI does not guarantee that users expect this behavior, and normal logout does not use the explicit `/evolution/logout` endpoint.

**Real-world consequences:**
- If operators believe logout also disconnects WhatsApp, the system can appear to keep the account connected.
- A disabled or logged-out account can still appear connected until line status is reconciled.
- Another account cannot normally inherit the database-owned line by session login, but stale UI status and line recovery logic require clear operational policy.

**Recommended correction:**
Document the intended behavior explicitly. If logout should disconnect the line, call `logout_line()` from logout and remove/revoke the Evolution instance. If persistent pairing is intended, add an unambiguous UI label and ensure disable/reset/delete always revoke it.

**Suggested regression test:**
Test logout in two modes. If persistent mode is intended, assert session invalidation and continued line state. If disconnect mode is intended, assert remote logout and local line deactivation.

### HQ Inventory and Property Visibility

#### Property visibility result

**Status:** No confirmed cross-account property leak found

**Relevant locations:**
- `app/properties.py` — `_visible_base()`, `visible_to()`, `get_visible_property()`
- `app/routes/properties.py` — property list/detail/update/publish/access routes
- `app/models.py` — `PropertyAccess`

**Technical result:**
For non-owner agents, `_visible_base()` permits only:
- published properties with a matching `PropertyAccess` row, if `property.view_published` is granted, or
- properties the agent itself created and is still permitted to add to HQ.

This prevents arbitrary published HQ properties from appearing to agents without a grant. A property access row is the account-specific visibility boundary.

**Testing:**
68 focused auth/property/client/Evolution tests passed. Existing property tests confirm owner-only publishing, private-field hiding, per-property/per-field edits, and access isolation.

**Potential issue:**
If an account cannot see an HQ property despite being eligible, trace `PropertyAccess`, property status, `property.view_published`, and creator status. Cache is not the primary visibility control; database filters control the list and detail endpoints.

#### F-002 — P1 / Inventory Isolation

**Status:** Confirmed missing authorization guard; real-world impact depends on inventory data and legacy records

**Affected subsystem:** Sub-inventory listing, inventory fields, inventory entries, custom/private inventory fields.

**Relevant locations:**
- `app/properties.py` — `get_inventory()`, `list_inventories()`, `serialize_inventories()`, `list_entries()`, `serialize_entry()`
- `app/routes/properties.py` — `/api/inventories`, `/api/inventories/<code>`, `/api/inventories/<code>/entries`

**Root cause:**
`get_inventory()` only checks code existence and deleted status. It does not verify `Inventory.account_id == actor.id` or manager/owner authorization. The comment at `list_field_defs()` says this lookup is intended to reject someone else's inventory, but the implementation does not enforce that.

The inventory list route also returns every non-deleted inventory with no account filter:
`Inventory.query.filter(Inventory.deleted_at.is_(None))`.

**Technical explanation:**
- `get_inventory(actor, code)` accepts any existing inventory code.
- `/api/inventories/<code>/entries` passes that inventory to `list_entries()` without an ownership check.
- `serialize_entry()` exposes standalone `title`, `private_fields`, `notes`, overrides, and inventory custom fields.
- Some legacy standalone entry APIs are now prohibited, but existing data can remain and can be listed through any inventory code.

**Real-world consequences:**
- An agent who knows or discovers another inventory code could retrieve its inventory entries.
- Legacy private entry fields and notes may be exposed outside the intended inventory/account boundary.
- Inventory field definitions and data can become inconsistent with the documented account-private model.
- Arbitrary enumeration through the global inventory list is possible.

**Reproduction:**
1. Create two agents and an owner-created inventory containing private/standalone entry data.
2. Authenticate as the first agent.
3. GET `/api/inventories` and enumerate inventory codes.
4. GET `/api/inventories/<other-code>/entries`.
5. Inspect private_fields/notes/custom values in the response.

**Recommended correction:**
- Enforce in `get_inventory()`:
  - owner can access all inventories, or
  - agent can access inventories explicitly owned/shared with that account.
- Filter `list_inventories()` by account ownership/share rules.
- Filter standalone entry fields and custom fields using the inventory's account and viewer permission context.
- Add tests for two agents, owner, and unrelated inventory codes.

**Suggested regression test:**
Create two agents and each account's inventory, authenticate separately, and assert inventory lists and entry/detail calls expose only authorized records.

### WhatsApp and Background Systems

#### F-004 — P1 / WhatsApp Cross-Account Routing

**Status:** No confirmed cross-agent routing leak found

**Relevant locations:**
- `app/clients_service.py` — `atomic_register_or_get_contact()`
- `app/clients_service.py` — `record_conflict_and_maybe_alert()`
- `app/messaging.py` — `conv_visible()`, `can_send()`, `visible_conversations_query()`
- `app/outbound_queue.py` — `enqueue_outbound_job()`

**Technical result:**
Client ownership uses PostgreSQL `ON CONFLICT` and a first-writer ownership rule. A later message from a different agent creates a conflict instead of changing the primary owner. Sending is scoped to the assigned conversation for agents, while owner visibility can be scoped by dedicated/shared inbox rules.

**Testing:**
The focused suite passed the concurrent atomic registration and conflict tests. It also passed Evolution and LID isolation tests in the 68-test focused run.

**Residual risks:**
- Live Evolution instance logout/reconnect state is environment-dependent.
- Account disablement must revoke line authorization and queued sends, as described in F-001.
- Keep a persistent queue reconciliation test under database worker restarts and duplicate provider ACKs.

### Database and Migration Integrity

#### F-005 — P2 / Test Suite and Migration Reliability

**Status:** Confirmed repository test drift; migration head consistency verified for one linear head

**Relevant locations:**
- `app/permissions.py` — `CATALOG`, `KEYS`, `DEFAULT_ENABLED`
- `tests/test_inventory_fields.py`, `tests/test_fields_management.py`, `tests/test_property_ids.py`
- `migrations/versions/` — 29 linear revisions
- `tests/conftest.py` — destructive test fixture and clean_db truncate logic

**Technical result:**
The Alembic graph has one head: `a0u1w2x3y4z5`. The migration chain is linear in the filesystem graph.

The test suite is not synchronized with the current product model:
- tests use removed permissions such as `inventory.create`, `inventory.manage_own`, `property.link`, and `property.manage_account_details`;
- inventory tests expect agent-created inventories even though `create_inventory()` currently rejects non-owner actors;
- entry-edit tests expect direct entry edits even though `update_entry()` always returns 403 by documented design.

**Real-world consequences:**
- CI cannot currently provide a reliable pass/fail signal.
- Regressions in auth, inventory, WhatsApp, and backup can be hidden by setup failures and stale assertions.
- Developers may interpret stale failures as expected behavior or ignore real failures in a noisy suite.

**Recommended correction:**
- Update the stale test constants to the 14 current permissions.
- Remove/replace direct-entry and agent-inventory tests that conflict with documented owner-only inventory creation and prohibited standalone editing.
- Repair the operations backup/restore test environment before broad regression runs.
- Make the test database setup fail loudly before any `TRUNCATE` or restore if `TEST_DATABASE_URL == DATABASE_URL`.

**Suggested regression test:**
Run the complete suite after migration and test synchronization, requiring one green baseline in PostgreSQL.

#### F-006 — P2 / Operations Backup/Restore

**Status:** Suspected/unverified; one test failure reproduced

**Relevant location:**
- `app/ops.py` — `backup()`, `restore()`
- `tests/test_ops.py` — `test_backup_and_restore_round_trip`

**Technical result:**
The backup/restore test failed with:
`The backup session key differs from SECRET_KEY. Set SECRET_KEY to the original key before restoring.`

This is a guard against restoring encrypted secrets under a different key. It is correct security behavior, but it means backup restore is sensitive to environment restoration order and secret-key preservation.

**Real-world consequences:**
- Restoring a backup without preserving the original `SECRET_KEY`/`MM_SECRETS_KEY` can leave Fernet secrets unreadable.
- Operators may restore database data successfully while API keys, WhatsApp credentials, and saved agent passwords become unusable.

**Recommended correction:**
- Document and automate restore-key ordering.
- Add a pre-restore cryptographic key compatibility check.
- Verify all encrypted `app_secrets` after restore before reporting success.

**Suggested regression test:**
Perform backup/restore in a throwaway PostgreSQL database with the original secret key, then a second test with a mismatched key that verifies restore is rejected before database mutation.

## Testing Performed

### Focused PostgreSQL Suite

Command category:
- `test_auth.py`
- `test_properties.py`
- `test_hq_private_history.py`
- `test_clients_conflicts_viewings.py`
- `test_whatsapp_evolution.py`

Result:
- **68 passed**
- **3 failed**

The 3 failures were stale implementation-rule mismatches:
1. Tests attempted direct `PATCH /api/entries/<code>` editing; current implementation deliberately returns 403.
2. The same direct-entry-edit rule was tested as owner override editing.
3. A test attempted agent-created sub-inventory; current implementation intentionally allows only owner inventory creation.

### Broad PostgreSQL Suite

Result:
- **340 passed**
- **22 failed**
- **231 errors**

The broad suite was not a clean release gate. Confirmed categories include:
- obsolete permission names,
- stale property/inventory behavior assumptions,
- one backup secret-key mismatch,
- later cascading PostgreSQL setup errors after suite state changed.

### Static and Code-Path Verification

Verified:
- Project architecture and entry points.
- Auth session invalidation behavior.
- Logout and Evolution line logout separation.
- Disable/reset/delete account behavior.
- HQ property visibility and access grants.
- Client registration/conflict isolation.
- WhatsApp conversation visibility and sending boundaries.
- Inventory route ownership gaps.
- Alembic migration head linearity.
- Test database separation guard in `tests/conftest.py`.

## Potential Issues Requiring Further Investigation

- Confirm whether disabling an agent under Official Cloud API should deactivate the dedicated line or preserve it for later re-enable.
- Confirm whether normal logout is expected to preserve WhatsApp pairing; user-visible semantics should match implementation.
- Verify outbound queue jobs are canceled or rejected immediately after account disablement and password reset.
- Verify inventory sharing should be owner-only, shared, or per-agent in a real multi-account deployment.
- Verify gateway Redis/SSE can expose mirror data outside the CRM session boundary.
- Verify the gateway and main CRM share exactly the same Evolution instance/secret ownership model.
- Reproduce backup/restore with the original secret and with mismatched keys in throwaway databases.
- Add a CI PostgreSQL service and run all migrations plus the complete suite from a clean schema.

## Areas Inspected with No Issue Found

- Account logout increments `session_version` and clears browser/server session state.
- Password reset and account disable invalidate existing sessions immediately on the next request.
- CSRF and `X-CSRF-Token` are required for mutating API calls except documented webhook receivers.
- HQ property detail/list/export routes use `visible_to()` or `_visible_base()` rather than unscoped property queries.
- Published properties require `PropertyAccess` for agents unless the agent created the property and retains HQ-add permission.
- Private owner-only and private custom property fields are excluded from agent serialization.
- Concurrent client registration uses PostgreSQL `ON CONFLICT`; the first registration owns the client and later agents become conflicts.
- Agent sending is limited to assigned conversations, while the owner and all-agent visibility model remains explicit.
- Evolution and CRM test fixtures use a dedicated test PostgreSQL database and refuse to run if it equals `DATABASE_URL`.
- The migration graph has a single Alembic head.

## Recommended Repair Order

1. Add account-deauthorization to disable/reset/delete: revoke WhatsApp lines and queued sends.
2. Add ownership and shared-access authorization to inventory lookup/list/entry APIs.
3. Reconcile stale inventory/property tests with the documented owner-only and forbidden-entry-edit behavior.
4. Update or remove obsolete permission names in tests.
5. Add focused account-disable/line-disconnection/queued-send regression tests.
6. Repair and document backup/restore secret-key handling and post-restore verification.
7. Establish a clean full-suite PostgreSQL baseline as a release gate.

## Overall Production-Readiness Assessment

**Assessment: Not ready for unrestricted production release until F-001 and F-002 are resolved and the test suite has a clean baseline.**

The core accounting and property/WhatsApp isolation patterns are generally rigorous, and the targeted suite shows that session revocation, property private-field hiding, and client conflict routing work as implemented. The principal gaps are operational authorization consistency for disabled accounts and missing ownership enforcement at the inventory lookup boundary.

The repository has substantial test coverage, but test-suite drift prevents it from serving as a dependable release gate. This is a high-priority engineering task because it hides real regressions behind setup failures and stale assertions.
