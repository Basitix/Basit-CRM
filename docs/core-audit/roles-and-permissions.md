# Roles & Permissions

## Purpose
Implements role-based and fine-grained permission checks (`owner`, `agent`, `developer` + 15 named permission keys) with developer-configurable default permissions for newly created accounts and instant permission-version invalidation.

## Where it lives
- `app/permissions.py` (77 lines — `CATALOG`, `KEYS`, `OPTIONAL_KEYS`, `DEVELOPER_IMPLICIT_KEYS`, `DEFAULT_ENABLED`, `can()`, `effective()`, `default_keys()`, `optional_keys()`, `optional_catalog()`)
- `app/auth.py` (decorators: `owner_required`, `role_required()`, `developer_required`, `staff_required`, `permission_required()`)
- `app/models.py`: `UserAccount.role`, `UserAccount.permissions`, `UserAccount.perm_version`, `_bump_user_perm_version_hook` (L406–415)
- Route & service enforcement across `app/routes/*.py`, `app/properties.py`, `app/clients_service.py`, `app/workflow.py`, `app/offline_policy.py`
- Frontend: `app/static/js/api.js:has()`, `app/static/js/app.js` (`ROUTES` gating), `app/static/js/accounts.js`
- Tests: `tests/test_permissions.py` (7 tests)

## How it works
- **Role Hierarchy**: Three fixed roles (`owner`, `agent`, `developer`). `can(user, perm)` returns `True` for all keys if `user.role == "owner"`, checks `perm in DEVELOPER_IMPLICIT_KEYS or perm in user.permissions` for `developer`, and checks `perm in user.permissions` for `agent`.
- **Catalog & Defaults**: `CATALOG` defines 15 permission tuples (`(key, label, group, optional)`). 6 keys are `DEFAULT_ENABLED` (overridable in `application_settings["perm_defaults"]` by the developer); 9 keys are `OPTIONAL_KEYS` toggleable per agent by the owner via `/api/accounts`.
- **Live Propagation**: SQLAlchemy `before_update` listener `_bump_user_perm_version_hook` automatically increments `UserAccount.perm_version` whenever `role` or `permissions` change, which clients read via `/api/auth/me` to purge/rebuild offline snapshots (see [offline-storage-indexeddb-and-owner-crypto.md](./offline-storage-indexeddb-and-owner-crypto.md)).

## External dependencies
- **Libraries**: `SQLAlchemy` (`inspect` for history tracking in `models.py`), `Flask` (decorators in `auth.py`).
- **Env vars / Secrets**: None.

## Data & DB
- **Reads**: `application_settings` (`perm_defaults` via `services.get_setting()`).
- **Reads/Writes**: `user_accounts.role`, `user_accounts.permissions` (JSONB list of strings), `user_accounts.perm_version` (int).
- **Migrations needed**: To support custom roles per Basitix app (e.g., POS Cashier/Manager, Teacher/Student/Admin), replace the hard-coded `ck_user_role` check constraint (`IN ('owner','agent','developer')`) with app-defined role registries or a `roles` table.

## Coupling
- **Imports from app**: Lazy circular import of `services.get_setting` inside `permissions.default_keys()`; `services.py` imports `permissions` at top level.
- **App imports from it**: `auth.py`, `services.py`, `ai.py`, `workflow.py`, `messaging.py`, `properties.py`, `clients_service.py`, `assignments.py`, `assigned_reach.py`, `offline_policy.py`, `corechat/executor.py`, and 10+ route modules.
- **Hard-coded values**: All 15 CRM permission keys (`property.*`, `inventory.*`, `task.*`, `whatsapp.*`, `ai.*`, `agents.view`, `clients.manage_all`, `properties.assign`), 3 fixed role names, `DEVELOPER_IMPLICIT_KEYS = ("agents.view", "clients.manage_all")`.
- **App-specific logic mixed in**: The permission catalog itself is 100% real-estate CRM permissions; `offline_policy.py` separately remaps these 15 keys to a second capability vocabulary (`properties.view`, `chats.view`, etc.).
- **Global state**: None (reads DB `perm_defaults` per call).

## Configuration today
- **DB (`application_settings`)**: `perm_defaults` (developer-configurable subset of default permissions granted to newly created agents).
- **Hard-coded**: Role names, `CATALOG`, `OPTIONAL_KEYS`, `DEVELOPER_IMPLICIT_KEYS`, superuser semantics for `owner`.

## Extraction rating (1-5 each, with a one-line justification)
- **Separability: 4/5** — `app/permissions.py` is only 77 lines; separating the generic RBAC evaluator from the CRM permission catalog is straightforward.
- **Editability: 4/5** — Small, readable evaluation functions, though permission string literals are scattered across 12+ modules without typed constants.
- **Configurability: 2/5** — Only `perm_defaults` is configurable; roles and the permission catalog are hard-coded to CRM rather than registered per app.
- **Test coverage / verifiability: 3/5** — 7 tests in `tests/test_permissions.py`, but `test_permissions.py:21-25` has drifted out of sync (asserts 8 optional keys, missing `"properties.assign"` which makes 9; static audit did not run `pytest`).
- **Overall Core-readiness: 3.25/5**

## Extraction plan
1. Move the generic RBAC engine to `packages/py-core/basitix_core/rbac/` (`registry.py`, `evaluator.py`, `decorators.py`) while keeping each app's permission catalog in the app (`crm/permissions_catalog.py`, `pos/permissions_catalog.py`, `teacher/permissions_catalog.py`).
2. Eliminate the circular import between `permissions.py` and `services.py` by injecting a `SettingsProvider` into `PermissionRegistry`.
3. Unify backend permission keys with offline capability keys (eliminating the dual vocabulary that currently breaks offline agent `#whatsapp` access).
4. Proposed public interface:
   ```python
   @dataclass(frozen=True)
   class PermissionDef:
       key: str
       label: str
       group: str
       optional: bool = True
       default_enabled: bool = False

   class PermissionRegistry:
       def __init__(self, roles: Mapping[str, RoleDef], permissions: Sequence[PermissionDef],
                    defaults_store: DefaultsStore | None = None): ...
       def can(self, subject: Principal, perm: str) -> bool: ...
       def effective(self, subject: Principal) -> set[str]: ...
       def validate_assignment(self, requested: Iterable[str]) -> list[str]: ...
       def catalog(self, *, optional_only: bool = False) -> list[PermissionDef]: ...
   ```
5. **Extension points**: Per-app `PermissionDef` and `RoleDef` registration, custom `DefaultsStore`, `ResourcePolicy` hooks for row-level authorization.

## Risks & blockers
- **Developer data-isolation contradiction (HIGH)**: `app/routes/developer.py:1` claims the developer has no access to owner data, yet `permissions.py:38` implicitly grants `DEVELOPER_IMPLICIT_KEYS = ("agents.view", "clients.manage_all")`, exposing `/api/agents/*` and client/viewing records.
- **CoreChat RBAC gaps (HIGH)**: `app/corechat/executor.py` omits role checks on `_execute_agents_analytics`, `_execute_agents_cards`, `_execute_demand_cards`, and parts of `_execute_messages_analytics` (see [corechat-and-corebrain.md](./corechat-and-corebrain.md)).
- **Unprotected field media route (HIGH)**: `/api/fields/media/<stored_name>` checks only `@login_required`, allowing any agent to read or delete any field media file (see [custom-fields-and-id-allocator.md](./custom-fields-and-id-allocator.md)).
- **Dead role branch (`app/routes/admin.py:70-74`)**: Both `owner` and `developer` branches validate against the exact same `owner_allowed` set.
- **Drifted test**: `tests/test_permissions.py:21-25` does not reflect `"properties.assign"` in `OPTIONAL_KEYS`.

## Effort
**S** — No upstream dependencies (only decouple from `services.get_setting`); should be extracted immediately alongside [auth-system.md](./auth-system.md).
