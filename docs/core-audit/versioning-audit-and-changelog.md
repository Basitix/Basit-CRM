# Optimistic Versioning, Soft-Delete & Append-Only Audit / Change Log

## Purpose
Provides optimistic concurrency control (`base_version` / `If-Match` 409 conflict detection), an append-only entity mutation log (`change_log`), an append-only scrubbed security audit trail (`audit_log`), and a stubbed v1 merge-rules seam for future offline writes.

## Where it lives
- `app/versioning.py` (186 lines — `extract_base_version()`, `check_base_version()`, `bump_and_log()`, `MERGE_POLICY`, `resolve_change()`)
- `app/services.py`: `_SENSITIVE`, `_scrub()`, `audit()`
- `app/routes/admin.py` (116 lines — `GET /api/audit` with Cairo date filters & cursor pagination)
- `app/models.py`: `AuditLog` (L63), `ChangeLog` (L1009), plus `version`/`updated_by`/`deleted_at` columns on `CentralProperty`, `Inventory`, `Task`, `ClientContact`, `CustomerRequirement`, `Viewing`
- Migrations: `c3d93702cf48_initial_schema.py` (`audit_log_no_change` trigger), `z9t0v1w2x3y4_versioning_soft_delete_change_log.py` (`change_log_no_change` trigger)
- Frontend conflict dialog: `app/static/js/api.js` (`isVersionConflict`, `showVersionConflictDialog`), `app/static/js/admin.js`
- Tests: `tests/test_versioning_and_conflicts.py` (7 tests), `tests/test_audit_filters.py` (1 test), `tests/test_accounts.py:59,71`

## How it works
- **Optimistic Concurrency (`app/versioning.py`)**: `extract_base_version(data)` checks `data["base_version"]` or `If-Match` header. `check_base_version(record, base_version, entity, current_payload)` raises `ApiError(409, "version_conflict", ..., extra={"current": ..., "current_version": ..., "base_version": ...})` on mismatch (backwards-compatible when omitted). `bump_and_log()` increments `record.version`, sets `updated_at`/`updated_by`, and inserts an immutable `ChangeLog` entry tagged with `X-Device-Id`.
- **Offline Merge Seam**: `OFFLINE_WRITES_ENABLED = False`; `resolve_change(envelope)` always returns `MergeDecision(action="reject", resolver="reject_offline_writes")`, reserving declarative per-field rules (`MERGE_POLICY`) for v2.
- **Audit Log (`app/services.py:audit`, `app/routes/admin.py`)**: `audit()` recursively redacts keys containing `password|token|secret|hash|key` to `"[redacted]"` and inserts an `AuditLog` row in the active transaction. `GET /api/audit` filters by `action` prefix, `actor`, Cairo day bounds, and keyset cursor `before`.

## External dependencies
- **Libraries**: `Flask` (`request`), `SQLAlchemy`, `zoneinfo`.
- **PostgreSQL triggers**: `audit_log_no_change` and `change_log_no_change` (`BEFORE UPDATE OR DELETE` raising an exception).
- **Env vars / Secrets**: None.

## Data & DB
- **Writes/Reads**: `audit_log` (`AuditLog`), `change_log` (`ChangeLog`), plus `version`/`updated_by`/`deleted_at` on versioned entities.
- **Migrations needed**: Package the `audit_log`, `change_log`, and append-only PostgreSQL triggers as a reusable Core migration/mixin (`VersionedMixin`, `SoftDeleteMixin`).

## Coupling
- **Imports from app**: `versioning.py` imports only `errors.ApiError`, `extensions.db`, `models.ChangeLog`, `models.utcnow` — very clean!
- **App imports from it**: `services.audit()` has 55+ call sites across the entire app; `versioning` is currently wired only into `app/properties.py` and `app/clients_service.py` (notes & viewings).
- **Hard-coded values**: `MERGE_POLICY` references CRM paths (`"property.price"`, `"property.notes"`, `"client"`); `routes/admin.py` hard-codes `CAIRO = ZoneInfo("Africa/Cairo")`; `_SENSITIVE` scrubbing tuple.
- **Global state**: None.

## Configuration today
- **Hard-coded**: `OFFLINE_WRITES_ENABLED = False`, `MERGE_POLICY`, `CAIRO` timezone, `_SENSITIVE` keys, audit query max `limit = 100`.

## Extraction rating (1-5 each, with a one-line justification)
- **Separability: 5/5** — `app/versioning.py` and `services.audit()` are already self-contained and domain-agnostic except for 3 sample keys in `MERGE_POLICY` and `CAIRO` in `routes/admin.py`.
- **Editability: 5/5** — Clean 186-line module with clear separation of optimistic lock checking, change logging, and merge resolution.
- **Configurability: 3/5** — Timezone, sensitive-key scrub patterns, merge policies, and strict-vs-optional `base_version` enforcement are hard-coded.
- **Test coverage / verifiability: 4/5** — 10 tests across `test_versioning_and_conflicts.py`, `test_audit_filters.py`, and `test_accounts.py` verify 409 flows, DB immutability triggers, and password redaction (static audit did not run `pytest`).
- **Overall Core-readiness: 4.25/5**

## Extraction plan
1. Move `versioning.py`, `audit()`, `AuditLog`, `ChangeLog`, and `routes/admin.py:audit_list` into `packages/py-core/basitix_core/audit_versioning/`.
2. Provide SQLAlchemy mixins `VersionedMixin` and `SoftDeleteMixin`, plus an Alembic helper `install_append_only_trigger(table_name)`.
3. Parameterize `MERGE_POLICY`, `scrub_keys`, `timezone`, and `require_base_version` via config; apply `_scrub()` to `ChangeLog.changes` as well.
4. Proposed public interface:
   ```python
   class AuditLogger:
       def __init__(self, scrub_patterns: Sequence[str] = DEFAULT_SENSITIVE): ...
       def record(self, action: str, *, actor_code: str | None = None, target_type: str | None = None,
                  target_id: Any = None, summary: dict | None = None, ip: str | None = None) -> AuditLog: ...

   class VersionManager:
       def __init__(self, merge_policy: Mapping[str, str] | None = None,
                    offline_writes_enabled: bool = False, scrub_patterns: Sequence[str] = DEFAULT_SENSITIVE): ...
       def extract_base_version(self, payload: Mapping | None, if_match: str | None = None) -> int | None: ...
       def check(self, record, base_version: int | None, *, entity: str, current_payload: Callable[[], dict]) -> None: ...
       def bump_and_log(self, record, *, entity: str, entity_id: Any, changes: dict,
                        actor_code: str | None, actor_role: str | None, device_id: str | None = None,
                        bump: bool = True) -> ChangeLog: ...
   ```
5. **Extension points**: Per-app `MERGE_POLICY` & custom `MergeResolver` callbacks, custom audit sinks (e.g., SIEM/syslog forwarding).

## Risks & blockers
- **Incomplete adoption across versioned models (MEDIUM)**: `Task` (`workflow.py`), `CustomerRequirement`, `Inventory.update`, and non-note `ClientContact` edits have `version`/`deleted_at` columns but never call `versioning.*` (`delete_task()` even hard-deletes!).
- **TOCTOU & optional `base_version`**: `check_base_version()` does not acquire `FOR UPDATE`, and omitting `base_version` silently overwrites newer revisions.
- **No scrubbing on `change_log`**: Unlike `audit_log`, `bump_and_log()` stores raw field diffs without redacting sensitive keys.
- **Unbounded immutable tables**: Hard DB triggers block `DELETE` on `audit_log` and `change_log` with no partitioning or archival mechanism; `PropertyChange` (`property_changes`) also duplicates property diff history.

## Effort
**S** — Depends only on [observability-ops-and-backup.md](./observability-ops-and-backup.md) (`ApiError`). High reuse across CRM, POS, and Teacher apps.
