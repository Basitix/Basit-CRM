# Code Change Handoff — Feature Expert Review

**Purpose:** Give a feature expert enough context to evaluate, repair, and extend the F-002 inventory authorization and F-001 account deauthorization changes.

## 1. Scope Summary

The changes are confined to:

- Sub-inventory listing and direct resource authorization.
- Account disable, password reset, enable, and deletion lifecycle.
- Outbound queue pre-send authorization.
- Evolution/Official line reauthorization after explicit verification or provisioning.
- PostgreSQL regressions for two-agent inventories and account/queue races.

Migration `b1c2d3e4f5g6_account_change_requests.py` adds `account_change_requests` with partial unique index `uq_pending_account_change`. The existing account, inventory, line, and queue models already contain the remaining authorization fields needed.

## 2. Owner/Developer Account Change Approval

Owner or admin account-management actions now distinguish direct profile changes from sensitive credentials.

### Owner-only credential approval policy

Only password and username changes for the owner account require developer approval (when `owner_change_approval_required=true` **and** an active `developer` account exists, after initial `must_change_password` bootstrap). Password and username changes for agent accounts are immediate and do not create approval requests. Both `POST /api/accounts/<owner_code>/reset-password` and `POST /api/auth/owner-password` enforce the exact same policy.

The developer can disable the owner credential-approval gate with `owner_change_approval_required=false`. When disabled:

- Owner username changes apply immediately.
- Owner password changes apply immediately after the owner supplies the correct previous password.
- Owner password changes still reject the default password and the existing password.

### Username changes

- Owner submissions create or update a pending `username` request.
- Developer account actions apply username changes immediately.
- Developer approval rechecks username format and uniqueness.
- Duplicate pending requests for the same account/type are prevented by a partial unique index.

### Password changes

- Owner submissions (from `#accounts` or `#settings`) create or update a pending `password` request after verifying `current_password`.
- **Hash-only secrecy:** Only the Werkzeug password hash (`proposed_password_hash`) is stored in `account_change_requests`. No reversible plaintext password for the owner is ever written to `app_secrets` (`account_change_password:*` or `agent_pw:*`).
- Developer approval applies `proposed_password_hash` and increments `session_version` while **preserving the owner's persistent WhatsApp pairing and queued outbound jobs** (deauthorization applies only to agent password resets).
- Developer password resets remain immediate and require no owner approval.
- Agent password resets remain immediate, store `agent_pw:<agent_code>` for owner visibility, and deauthorize the agent's WhatsApp line/jobs.
- Owner password changes from the owner account require the previous password even when the developer approval gate is disabled or when no developer account exists.

### Display name

Display name updates are direct. Username and password changes do not apply until developer approval.

### New endpoints

- `GET /api/dev/account-change-requests`
- `POST /api/dev/account-change-requests/<id>/approve`
- `POST /api/dev/account-change-requests/<id>/reject`
- `GET /api/accounts/change-requests`

### Migration

`b1c2d3e4f5g6_account_change_requests.py` adds the durable request table and pending uniqueness index. The developer toggle is stored in `application_settings.owner_change_approval_required` and defaults to `true`.

### Regressions

`tests/test_account_change_requests.py` covers owner request creation, developer username approval, password rejection/approval, owner account credentials, display-name updates, and password secrecy.

## 3. Inventory Authorization

### Why it changed

Before the fix, `get_inventory()` validated only code and deleted status. It did not validate `Inventory.account_id`. The `/api/inventories` route listed every non-deleted inventory. A direct entry lookup could therefore inherit the same account leak.

This violated the account-isolation requirement and could expose private inventory fields, notes, overrides, or custom values.

### Implementation

**Files:**
- [app/properties.py](app/properties.py#L1905)
- [app/routes/properties.py](app/routes/properties.py#L282)

`get_inventory()` now authorizes in this order:

1. Owner: any inventory.
2. Agent: inventory owned by that agent.
3. Agent with `inventory.manage_entries`: owner-created inventory.
4. Otherwise: 404 resource hiding.

Relevant code:

```python
if actor.role == "owner":
    return inv
if inv.account_id == actor.id:
    return inv
owner = UserAccount.query.filter_by(role="owner").first()
if owner and inv.account_id == owner.id and can(actor, "inventory.manage_entries"):
    return inv
raise ApiError(404, "not_found", "Inventory not found.")
```

The route mirrors this scope:

- Owner gets all inventories.
- Agent with `inventory.manage_entries` gets own inventories plus owner inventories.
- Agent without the permission gets only own inventories.

### Direct entry protection

**File:** [app/properties.py](app/properties.py#L2078)

`get_entry()` now resolves the entry's inventory and calls `get_inventory(actor, inv.code)`. This protects entry PATCH/DELETE/list operations inherited through entry codes.

`link_entry()` also revalidates inventory access before adding an HQ property:

```python
inv = get_inventory(actor, inv.code)
```

### Why 404 instead of 403

Unrelated inventory resources return 404. This avoids confirming resource existence to an unauthorized account. If the inventory is visible but the operation is prohibited, such as standalone entry creation or entry editing, the existing 403 behavior remains.

### Preserved behavior

- Standalone entry creation remains prohibited.
- Direct entry editing remains prohibited.
- Owner-created inventories remain accessible to explicitly permitted agents.
- Owner inventory management remains intact.

### Extended cross-surface enforcement (2026-12-14 hardening)

`accessible_inventories_query(actor)` and `can_access_inventory(actor, inv)` in `app/properties.py` now enforce the exact same boundary across every surface:
- `GET /api/inventories`, `get_inventory()`, `get_entry()`, `link_entry()`.
- `_load_property_inventories(prop_ids, actor)` in HQ property list, detail, and sync responses.
- `_sync_property_inventories_in_tx(actor, p, inventory_codes)` (`POST /api/properties` and `PUT /api/properties/<code>/inventories`) — rejects inaccessible inventory codes and never removes links belonging to another account's private inventory.
- `serialize_entry()` and `list_entries()` — redact legacy `private_fields` and `notes` on shared owner inventories unless `can_view_private(viewer)`.
- `app/offline_policy.py` (`build_snapshot`) — scopes `lookups.inventories` and per-property `inventories` badges to `actor`.
- `app/corechat/` (`catalog.py`, `interpreter.py`, `executor.py`) — scopes sub-inventory prompt listings, filter extraction, `field == "inventory"`, `group_by == "inventory"`, and card badges to `actor`.
- `POST /api/properties/<code>/media` — uses `get_visible_property(u, code)` (`404` instead of `403` existence leak).

## 4. Account Deauthorization Lifecycle

### Why it changed

Disable, password reset, and deletion previously invalidated only sessions through `session_version`. They did not:

- deactivate the WhatsApp line,
- remove or block Evolution instances,
- cancel queued outbound jobs,
- prevent claimed jobs from sending after authorization changed.

### Shared helpers

**File:** [app/services.py](app/services.py#L430)

`deauthorize_account(u, reason)`:

1. Locks the account row.
2. Locks the account's WhatsApp line row.
3. Sets `line.active=False`.
4. For Evolution, logs out and attempts to delete the remote instance.
5. Finds jobs by `account_id` or `agent_id`.
6. Changes queued, uncertain, and processing jobs to `blocked`.
7. Clears claimed state and session lease ownership.
8. Marks the associated message failed and updates its JSON metadata.

`reactivate_account(u)`:

1. Sets a re-linked line back to active.
2. Finds only jobs blocked with `account_%` error codes.
3. Requeues them and resets claimed/lease fields.

It intentionally does not requeue anomaly, anti-ban, or provider-configuration blocks. That prevents unrelated operational blocks from being accidentally cleared.

### Operation mapping

**Disable:** [app/services.py](app/services.py#L516)

A status change to `disabled` calls `deauthorize_account(u, "disabled")`. A status change to `active` calls `reactivate_account(u)`.

**Agent password reset:** [app/services.py](app/services.py#L496)

Agent password reset calls `deauthorize_account(u, "password_reset")`. The account stays active, but its line and pending jobs are blocked until explicit re-link/verification/re-provisioning restores authorization.

**Deletion:** [app/services.py](app/services.py#L535)

Soft deletion calls `deauthorize_account(u, "deleted")` before wiping the saved password secret.

**Owner/developer password change:** [app/services.py](app/services.py#L585)

This path invalidates sessions but intentionally does not call deauthorization. Owner/developer password changes should not disconnect their persistent WhatsApp pairing or block outbound work.

### Normal logout distinction

Normal logout is intentionally separate. It increments `session_version` and clears the browser session, but it does not deactivate the WhatsApp line or block outbound jobs.

The added regression is [tests/test_account_deauthorization.py](tests/test_account_deauthorization.py#L143).

## 5. Outbound Queue Authorization

### Why it changed

Claiming a queue job and later discovering account deauthorization could leave a worker with a valid claimed `processing` job. Existing guard/pacing code could continue toward a provider call even after disable/reset/deletion.

### Database-fresh verification

**File:** [app/outbound_queue.py](app/outbound_queue.py#L1656)

`_verify_outbound_authorization()` locks and revalidates:

- `job.account_id`
- `job.agent_id`
- assigned conversation account
- dedicated line owner
- account status
- account role
- `line.active`
- line/account ownership
- conversation assignment ownership

No browser actor or in-memory Flask user is trusted.

The function returns one of:

- `account_deauthorized`
- `line_deauthorized`
- `line_owner_mismatch`
- `conversation_owner_mismatch`

The job and session lease are then changed to `blocked` by `_block_deauthorized_job()` at [app/outbound_queue.py](app/outbound_queue.py#L1697).

### When verification runs

`execute_claimed_job()` verifies authorization immediately after line resolution at [app/outbound_queue.py](app/outbound_queue.py#L1720).

It also rechecks after human pacing in all send branches:

- Evolution media.
- Official media.
- Evolution text.
- Official text.

This closes the race where deauthorization happens during read/presence/typing delay.

### Concurrency model

The PostgreSQL row locks create a linearized ordering:

- If deauthorization wins the account/line/conversation locks, the worker sees inactive/deauthorized state and blocks.
- If the worker's authorization verification wins and then the provider call begins, deauthorization has not yet linearized at that point.
- The worker rechecks after pacing, which narrows the race window before the actual provider call.

This does not guarantee prevention of every in-flight network provider request after deauthorization begins concurrently, but it prevents stale pending and already-paced work from proceeding when deauthorization commits before the final verification.

### Review checklist

- Verify the provider call itself is not followed by a stale state commit that overwrites a newer deauthorization block.
- Add the same authorization guard to any future outbound provider send path.
- Consider a provider-send advisory transaction or two-phase provider receipt token if absolute deauthorization/send linearization is required.
- Check queue reconciliation does not requeue account_deauthorization jobs from `uncertain` or `processing`.

## 6. Evolution and Official Reauthorization

### Evolution provisioning

**File:** [app/integrations/evolution.py](app/integrations/evolution.py#L1172)

At the successful provisioning boundary, [app/integrations/evolution.py](app/integrations/evolution.py#L1267) calls `services.reactivate_account(account)` after the Evolution line is set active.

Why:

- A password-reset-blocked job should not automatically send because a stale session reconnects.
- It may send again only after an explicit successful provisioning/re-link action.

### Official verification

**File:** [app/routes/developer.py](app/routes/developer.py#L518)

Successful Official WhatsApp line verification:

- sets `line.verified_at`,
- sets `line.active=True`,
- calls `reactivate_account(agent)`.

Credential save does not reauthorize. It only saves credentials and resets verification.

**Line clear:** [app/routes/developer.py](app/routes/developer.py#L534)

Clearing the Official line sets `line.active=False`.

### Review checklist

- Confirm Evolution logout also deletes the remote instance before the account job commit completes.
- Confirm reconnect polling cannot set `line.active=True` without a successful verification/provision state.
- Confirm successful Official verification is scoped to the owner-authorized line and not only stored credentials.
- Verify any future WhatsApp provider switch reuses the same active-line invariant.

## 7. Test Coverage

### Inventory isolation

**File:** [tests/test_inventory_restrictions.py](tests/test_inventory_restrictions.py#L111)

Validates:

- Agent A cannot list Agent B's inventory.
- Agent B cannot open Agent A's inventory.
- Agent A can open its own inventory.
- Owner can see both.
- Cross-agent entry DELETE/GET is hidden.

### Account lifecycle

**File:** [tests/test_account_deauthorization.py](tests/test_account_deauthorization.py)

Validates:

- Disable blocks queued and processing jobs.
- Re-enable requeues and sends.
- Password reset blocks the line and job.
- Processing job is blocked rather than sent after disable.
- Soft delete blocks line and job.
- Owner password change preserves the WhatsApp line.
- Normal CRM logout preserves WhatsApp pairing.

### Queue fixture correction

**File:** [tests/test_outbound_queue_and_guard.py](tests/test_outbound_queue_and_guard.py#L83)

Evolution fixtures now normalize  Egyptian/local phone input to the canonical contact key before storing `ClientContact`. This prevents fixture-created conversations from splitting from live-ingested conversations and makes anomaly tests representative of production routing.

## 8. Known Incomplete Areas

1. The full PostgreSQL suite is not currently green because stale permission names and inventory expectations exist outside the modified focused suites.
2. No migration was needed for the fix, but new database-level authorization columns or sharing tables may be needed if explicit cross-agent inventory sharing becomes a product requirement.
3. Password reset is an agent account operation; owner/developer password changes preserve WhatsApp pairing.
4. Production concurrency needs sustained multi-process testing because this code is now database-locking out of the HTTP session but is still executed by workers.
5. Gateway mirror authorization is outside this change and should be audited separately.

## 9. Suggested Expert Evaluation

A feature expert should evaluate in this order:

1. Inventory boundary correctness across every route, serializer, CoreChat query, offline snapshot, export, and dashboard.
2. Whether `inventory.manage_entries` means owner-shared access or only entry mutation.
3. Whether account reset should always block the WhatsApp line or permit a persistent paired line until credentials are cleared.
4. Whether re-enable should requeue deauthorization-blocked jobs or require new explicit operator approval.
5. Whether worker send authorization must include permission changes, not only account status and line activity.
6. Whether a provider call already in flight can be canceled or reconciled after deauthorization.
7. Whether Official line verification has an equivalent remote active-state check to Evolution connection state.
8. Full-suite stale test repair, because a non-green suite cannot certify the complete patch.

## 10. Final Assessment

The core implementation fixes the reported inventory and outbound/account lifecycle flaws. It is more explicit and database-fresh than the previous behavior.

The patch should be considered release-candidate only after:

- a feature expert confirms inventory sharing semantics,
- password-reset/re-link semantics are product-approved,
- multi-process queue race tests pass,
- the full PostgreSQL suite is repaired and green.
