# Custom Fields Engine & Atomic ID / Code Allocator

## Purpose
Combines two reusable platform primitives currently embedded in the CRM: (1) an atomic PostgreSQL sequence allocator (`id_counters`) + permanent non-reusable code tombstone registry, and (2) a schema-driven custom fields engine supporting 13 data types, core-field visibility overrides, JSONB validation, and dynamic SQL filtering.

## Where it lives
- **ID / Code Allocator**: `app/services.py` (`allocate_id()`, `next_account_code()`), `app/properties.py` (L352–402: `_reserve()`, `new_central_code()`, `new_inventory_code()`, `inventory_letters()`, `new_entry_code()`)
- **Custom Fields Engine**: `app/properties.py` (`FIELD_TYPES`, `DEFAULT_CORE_FIELD_DEFS`, `get_core_fields_config()`, `list_core_field_defs()`, `update_core_field_def()`, `delete_core_field_def()`, `active_fields()`, `visible_fields()`, `private_keys()`, `clean_custom()`, `create_field()`, `update_field()`, `delete_field()`, `add_field_media()`, `remove_field_media()`, plus JSONB dynamic filtering in `apply_filters()` L1274–1300)
- **Routes**: `app/routes/properties.py` (L195–277: `GET/POST /api/fields`, `PATCH/DELETE /api/fields/<key>`, `PATCH/DELETE /api/fields/core/<key>`, `POST /api/fields/media`, `GET/DELETE /api/fields/media/<stored_name>`)
- **Models**: `IdCounter` (`app/models.py:49`), `PropertyIdReservation` (`app/models.py:99`), `CustomFieldDefinition` (`app/models.py:177`)
- **Tests**: `tests/test_fields_management.py` (5 tests), `tests/test_property_ids.py` (11 tests)

## How it works
- **ID Allocator**: `allocate_id(scope)` executes PostgreSQL `INSERT INTO id_counters ... ON CONFLICT (scope) DO UPDATE SET last_value = last_value + 1 RETURNING last_value` for collision-free sequential codes (`account` → `A001`, `field` → `cf_0001`, `inventory`, `prop:AAA`). `_reserve()` writes a never-deleted row to `property_id_reservations` guaranteeing codes are never reused after soft deletion.
- **Custom Fields**: Defines 13 types (`date`, `text`, `description`, `link`, `image`, `video`, `address`, `multiline`, `number`, `currency`, `boolean`, `select`, `multiselect`) stored in `custom_field_definitions`, scoped by `scope` (`AAA` for HQ or 3-letter inventory code). `clean_custom()` validates and coerces incoming payloads into JSONB; `apply_filters()` translates field types into PostgreSQL JSONB queries (`astext`, `Numeric` cast, `contains`, `ILIKE`). `application_settings["core_fields_config"]` allows hiding/renaming/deleting built-in fields.

## External dependencies
- **Libraries**: `SQLAlchemy` (PostgreSQL `ON CONFLICT`, `JSONB`), `Flask`, stdlib `uuid`, `pathlib`.
- **Env vars**: `MM_MEDIA_DIR` (via `app.config["MEDIA_DIR"]` for `field_media_dir()`).
- **Secrets**: None.

## Data & DB
- **Reads/Writes**: `id_counters` (`IdCounter`), `property_id_reservations` (`PropertyIdReservation`), `custom_field_definitions` (`CustomFieldDefinition`), `application_settings` (`core_fields_config`), and on field deletion mutates `central_properties.custom` & `inventory_entries.custom`.
- **Migrations needed**: Widen `CustomFieldDefinition.scope` from `VARCHAR(3)` to `VARCHAR(64)` (e.g., `"crm:property:AAA"`, `"pos:product"`, `"teacher:student"`); generalize `PropertyIdReservation` to `code_reservations` (dropping `kind IN ('central','entry')`).

## Coupling
- **Imports from app**: Embedded directly inside `app/properties.py` (2,919 lines), sharing helpers with `CentralProperty`, `InventoryEntry`, `InventoryStatsService.invalidate()`, `permissions.can("property.view_private")`, and `services.audit()`.
- **App imports from it**: `services.allocate_id` is used by accounts, properties, inventories, and fields; `properties.private_keys()` is imported by `search_engine.py`, `offline_policy.py`, `corechat/executor.py`, and `properties.py`.
- **Hard-coded values**: `scope` max 3 chars (`"AAA"`), `FIELD_TYPES`, `DEFAULT_CORE_FIELD_DEFS` (CRM property columns), `cf_%04d` key format, 15MB image / 100MB video limits in `add_field_media()` (duplicating `add_media()` and bypassing `media_store.py`).
- **Global state**: None.

## Configuration today
- **DB**: Field definitions (`custom_field_definitions`) and core-field overrides (`application_settings["core_fields_config"]`) are runtime-editable by owners.
- **Hard-coded**: Supported `FIELD_TYPES`, upload size limits, `scope` length, permission key (`property.view_private`), code formatting rules.

## Extraction rating (1-5 each, with a one-line justification)
- **Separability: 3/5** — `allocate_id()` is already 5/5 isolated, whereas the custom fields engine is tangled inside the 2,919-line `app/properties.py` and directly deletes keys from `CentralProperty`/`InventoryEntry`.
- **Editability: 3/5** — Field validation (`clean_custom`) is clean, but editing custom fields risks touching property CRUD and bypassing `media_store`.
- **Configurability: 4/5** — Rich runtime field definition and core-field override model; widening `scope` and parameterizing permissions makes it multi-app ready.
- **Test coverage / verifiability: 3/5** — 16 tests in `test_fields_management.py` and `test_property_ids.py` (including 16-thread concurrency), but recent owner-only restrictions in `properties.py` appear to conflict with older agent-inventory tests (static audit did not run `pytest`).
- **Overall Core-readiness: 3.25/5**

## Extraction plan
1. Lift `allocate_id()` + `IdCounter` + generalized `CodeReservation` immediately into `packages/py-core/basitix_core/ids.py`.
2. Extract custom fields (`CustomFieldDefinition`, `clean_custom`, `apply_custom_filters`, `CoreFieldsConfig`, CRUD service, Blueprint factory) from `app/properties.py` into `packages/py-core/basitix_core/custom_fields/`.
3. Replace direct `CentralProperty`/`InventoryEntry` deletion loops with a per-scope cleanup hook (ideally batch SQL `custom = custom - :key`), and route field media uploads through [media-storage-and-lifecycle.md](./media-storage-and-lifecycle.md) with proper RBAC checks.
4. Proposed public interface:
   ```python
   class IdAllocator:
       def next_value(self, scope: str) -> int: ...
       def reserve_code(self, code: str, kind: str) -> None: ...

   class CustomFieldsService:
       def __init__(self, scope_policies: Mapping[str, ScopePolicy],
                    media_store: MediaStore | None = None): ...
       def list_fields(self, scope: str, *, include_private: bool = False) -> list[FieldDef]: ...
       def validate_values(self, scope: str, values: Mapping[str, Any], *, partial: bool = False) -> dict[str, Any]: ...
       def apply_filters(self, query, jsonb_col, scope: str, filter_args: Mapping[str, Any]): ...
       def create_field(self, scope: str, spec: FieldCreateSpec, actor) -> FieldDef: ...
       def delete_field(self, key: str, actor, *, hard: bool = False) -> None: ...
   ```
5. **Extension points**: Per-scope `ScopePolicy` (read/write/private permission checks + on-delete cleanup callback), custom field type validators, `MediaStore` integration.

## Risks & blockers
- **Missing authorization on `/api/fields/media/<stored_name>` (HIGH)**: `app/routes/properties.py:255-276` only enforces `@login_required`, letting any authenticated agent read or delete any field media file by filename.
- **SQL `DataError` on JSONB numeric filter**: `apply_filters()` casts `CentralProperty.custom[key].astext` to `Numeric` without guarding malformed legacy values; `clean_custom` stores decimals as `float`.
- **Unbatched delete & row-lock contention**: `delete_field()` loads all matching rows into Python memory rather than running `UPDATE ... SET custom = custom - :key`; `allocate_id()` holds a lock on `id_counters` until commit (keep transactions short).
- **Potential test/code drift**: Inventory creation/standalone entry restrictions in `app/properties.py:1637,1950+` conflict with expectations in `tests/test_property_ids.py` and `tests/test_fields_management.py` (unverified without running `pytest`).

## Effort
**S** (for `IdAllocator`) / **M** (for `CustomFieldsService`) — Depends on [roles-and-permissions.md](./roles-and-permissions.md), [secrets-and-settings.md](./secrets-and-settings.md), and [media-storage-and-lifecycle.md](./media-storage-and-lifecycle.md).
