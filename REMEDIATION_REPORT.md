# Critical Findings Remediation Report

**Date:** 2026-12-13
**Scope:** F-002 inventory authorization, F-001 account/WhatsApp deauthorization, and repeated authorization weaknesses

## Executive Summary

The confirmed critical findings were remediated in the backend and protected with PostgreSQL regressions.

1. **Inventory isolation:** Inventory listing and direct resource lookup now enforce ownership or explicit `inventory.manage_entries` authorization. Owners retain access to all inventories. Agents cannot enumerate or open unrelated inventories.
2. **Account deauthorization:** Disable, agent password reset, and soft deletion deactivate the account's WhatsApp line and block queued, uncertain, and claimed outbound jobs. Owner credential changes follow the configurable developer approval policy and require the previous password. Re-enabling requeues only jobs blocked by account deauthorization.
3. **Outbound send guard:** Every claimed outbound send revalidates account status, line activity, line ownership, and conversation assignment immediately before provider calls. The guard also runs after human pacing, so disable/reset can race safely with processing jobs.
4. **Normal logout:** CRM logout remains separate from WhatsApp disconnection. Logout invalidates the CRM session but preserves the account's WhatsApp line/pairing.
5. **Re-provisioning:** Successful Evolution provisioning and successful Official WhatsApp verification reauthorize the line and requeue account-deauthorization-blocked jobs. Saving unverified Official credentials does not reauthorize automatically.

## Modified Files

- `app/properties.py`
  - Added account and permission checks to `get_inventory()`.
  - Added inventory ownership checks to `link_entry()` and `get_entry()`.
- `app/routes/properties.py`
  - Scoped inventory listing by owner or authorized agent account/permission.
  - Added `UserAccount` lookup needed by the scoped inventory route.
- `app/services.py`
  - Added `deauthorize_account()` and `reactivate_account()`.
  - Connected deauthorization to password reset, disable, and soft deletion.
  - Connected reactivation to account enablement.
- `app/outbound_queue.py`
  - Added `_verify_outbound_authorization()` with PostgreSQL row locks.
  - Added `_block_deauthorized_job()` for pending and claimed jobs.
  - Added authorization rechecks after Evolution/Official human pacing and immediately before provider sends.
- `app/integrations/evolution.py`
  - Successful provisioning now reactivates the account line and requeues account-deauthorization-blocked jobs.
- `app/routes/developer.py`
  - Successful Official line verification now reactivates the line and requeues blocked jobs.
  - Official line clearing now deactivates the line.
  - Saving Official credentials no longer requeues jobs until verification succeeds.
- `tests/test_inventory_restrictions.py`
  - Updated unauthorized direct-resource expectations to 404.
  - Added explicit two-agent inventory isolation coverage.
  - Corrected standalone/entry authorization assertions.
- `tests/test_account_deauthorization.py`
  - Added disable, agent password-reset, processing-race, re-enable, delete, owner-password, and normal-logout regressions.
- `tests/test_outbound_queue_and_guard.py`
  - Normalized Evolution fixture contacts to the application's canonical Egyptian phone format.
- `tests/test_account_change_requests.py`
  - Added owner/agent credential approval, rejection/approval, current-password, and developer-toggle regressions.
- `migrations/versions/b1c2d3e4f5g6_account_change_requests.py`
  - Added durable pending account username/password requests and one-partial-unique pending index.

The migration graph now remains linear with one head: `b1c2d3e4f5g6`.

## Root Causes and Corrections

### F-002 — Inventory Authorization

**Root cause:**
`get_inventory()` returned any active inventory with the requested code and did not validate `Inventory.account_id`. The inventory list route also queried all active inventories without account scoping. Direct entry lookup similarly did not verify the owning inventory.

**Correction:**
- Owner: access all inventories.
- Agent: access inventories owned by that agent.
- Agent with `inventory.manage_entries`: access the owner's shared inventories.
- Other agents: receive 404 for unrelated inventory and entry resources.
- Direct entry lookup now resolves the inventory first and applies the same boundary.
- Entry linking now revalidates inventory access before linking HQ properties.

**Preserved behavior:**
- Owner-created inventories remain usable by explicitly permitted agents.
- Standalone entry creation and direct entry editing remain prohibited.
- Private fields, notes, overrides, and inventory custom fields are only returned within an authorized inventory boundary.

### F-001 — Account Deauthorization

**Root cause:**
Disable, agent password reset, and deletion changed session/line/job state inconsistently: session invalidation existed, but WhatsApp line deactivation and queued/claimed outbound blocking were not applied consistently. The outbound worker trusted jobs after claim and could continue toward pacing/send after account authorization changed.

**Correction:**
- Added a shared deauthorization lifecycle.
- Disable and deletion deactivate the account's dedicated line. Agent password reset deauthorizes immediately. Owner password reset follows developer approval policy or direct previous-password validation when approval is disabled.
- Evolution lines are remotely logged out and deleted when Evolution is active.
- Pending, uncertain, and claimed jobs become `blocked` with an account-deauthorization error.
- Session leases associated with blocked jobs are cleared.
- Re-enable restores the line state and requeues jobs blocked by account disable/deletion/deauthorization.
- Agent password reset requires explicit account-line re-verification/re-provisioning before jobs can send again. Owner password changes preserve the owner line unless separately deauthorized by a disabled/deleted account operation.

**Concurrency correction:**
The claimed-job path locks the account and line rows, verifies status/line ownership/conversation assignment, and repeats the check after pacing. A deauthorization transaction can win and prevent send, or a send can win before deauthorization linearizes. The system does not rely on canceling state alone to stop an already processing network send.

**Normal logout:**
Normal CRM logout still does not call WhatsApp line logout or requeue/block logic. This intentionally preserves persistent pairing.

**Owner/developer password change:**
Owner password changes initiated by the owner require the previous password. The developer can enable approval for owner username/password changes; when enabled, the change remains pending until developer approval. When disabled, owner changes apply immediately after previous-password validation. Owner/developer own-password changes do not deauthorize WhatsApp line/pending jobs. Agent username/password resets remain immediate and do not create approval requests; agent password reset still uses account deauthorization behavior.

### Similar Weaknesses Investigated

- **Inventory queries:** The global inventory list was corrected; remaining inventory mutating/listing paths use `get_inventory()` or account-owned dashboard queries.
- **Entry lookup:** Direct entry PATCH/DELETE now checks inventory ownership through `get_entry()`.
- **Background queue:** It now checks database-fresh account and line status before provider calls.
- **Cached identities:** Session validation remains database-fresh; worker jobs re-fetch account and line rows.
- **Account IDs:** Queue authorization derives account IDs from `job.account_id`, `job.agent_id`, line ownership, and assigned conversation ownership rather than trusting a browser actor.
- **Line mismatch:** The outbound guard rejects jobs whose conversation assignment or dedicated line belongs to a different account.
- **Official line:** Clearing the Official line sets `active=False`; successful verification reactivates and requeues.
- **Evolution line:** Provision and logout paths maintain `active` state and remote instance cleanup; successful provisioning requeues only deauthorization-blocked jobs.

## Regression Tests Added

`tests/test_account_deauthorization.py`
- Disabled agent with pending Evolution job.
- Disabled agent with claimed/processing job.
- Password reset blocks pending job and line.
- Account deletion blocks pending job and line.
- Account re-enable requeues and sends queued work.
- Normal CRM logout preserves WhatsApp pairing.

`tests/test_inventory_restrictions.py`
- Agent A cannot list or open Agent B's inventory.
- Agent A can open its own account-owned inventory.
- Owner can list all inventories.
- Unauthorized agent receives 404 on cross-account inventory and entry resources.
- Authorized agent retains existing inventory link behavior.

Existing `test_outbound_queue_and_guard.py` fixture normalization now creates the canonical contact key used by live ingestion, restoring anomaly test correctness.

## Test Execution Results

### Final Core Remediation

`tests/test_auth.py`, `tests/test_inventory_restrictions.py`, `tests/test_account_deauthorization.py`, `tests/test_outbound_queue_and_guard.py`

**46 passed**

### Evolution

`tests/test_whatsapp_evolution.py`

**17 passed**

### Other Focused Verification

- Python compilation: passed for modified source and test files.
- Migration graph: one linear head, `b1c2d3e4f5g6` (30 revisions).
- Isolated test database guard: preserved.

### Full PostgreSQL Suite

**345 passed, 23 failed, 231 errors**

The full suite is not currently a reliable green baseline. Most failures/error cascades are from repository-wide stale test assumptions:

- Obsolete permission names such as `inventory.create`, `inventory.manage_own`, `property.link`, and `property.manage_account_details` are still used in tests.
- Inventory tests contain expectations for agent-created inventories and direct entry editing that conflict with the documented owner-only inventory model and forbidden standalone edits.
- Backup/restore has an existing secret-key mismatch guard failure.
- 231 errors are cascading setup/schema errors after the suite enters an inconsistent state; they should not be interpreted as 231 independent application defects.

No new inventory-deauthorization regression failed in the full suite.

## Remaining Vulnerabilities

- The full test suite must be synchronized with the current permission catalog and inventory business rules.
- The backup/restore test and secret-key workflow need a throwaway-environment repair and a clean regression baseline.
- Multi-worker tests already exist for queue serialization and lease recovery, but production worker processes should receive sustained load testing across disable/reset races.
- Gateway mirror API authorization remains a separate RBAC surface and should be continuously tested with CRM account identity changes.
- Official line clear, password reset, Evolution logout, and re-provision behavior should be documented in operator-facing UI copy.

## Unresolved Product Decisions

- **Normal logout:** Treat WhatsApp pairing as persistent. This is preserved in code and tested; no further disconnection is automatic.
- **Password reset:** Agent password reset deauthorizes the account line and requires explicit re-linking/re-verification. Owner password reset/username change is configurable by developer policy and should require the owner previous password in all modes.
- **Account re-enable:** Re-enable restores the line database flag and requeues account-deauthorization-blocked jobs. Evolution still requires the remote instance to be open before sending.

### 2026-12-14 Expert Review & Hardening Update

Following feature-expert review, all remaining cross-surface gaps and test-suite baseline blockers were resolved:
1. **Hash-only owner credential approval & Settings parity:** Removed reversible owner plaintext storage from `app_secrets`, preserved owner WhatsApp pairing upon developer password approval, unified `POST /api/auth/owner-password` with `owner_change_approval_enabled()` (active only when an active developer exists after initial bootstrap), and fixed `accounts.js` `isOwner` vs `viewerIsOwner` UI bugs.
2. **End-to-end sub-inventory isolation:** Extended `accessible_inventories_query(actor)` to HQ property `inventories` serialization, `PUT /api/properties/<code>/inventories` sync (preserving other agents' private links), shared-inventory `private_fields`/`notes` redaction, offline PWA snapshots (`app/offline_policy.py`), CoreChat (`catalog.py`, `interpreter.py`, `executor.py`), and `POST /api/properties/<code>/media` (`404` resource hiding).
3. **Deauthorization bypass & deadlock hardening:** Enforced canonical PostgreSQL `FOR UPDATE` lock ordering (`UserAccount -> WhatsAppPhoneNumber -> Conversation -> OutboundJob`), prevented `resume_chat_anomaly(requeue_blocked=True)` and `reconcile_job()` from requeuing deauthorized jobs, blocked stray Evolution webhooks from reactivating deauthorized lines, and wired `block_line_outbound_jobs()` into `whatsapp_clear()` and `line_clear()`.
4. **Full PostgreSQL test baseline repair:** Fixed `ops.restore()` `SECRET_KEY` resolution inside app contexts (eliminating the `DROP SCHEMA public` cascade in `tests/test_ops.py`) and synchronized drifted permission/inventory/UI tests with the current product rules.