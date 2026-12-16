# Tasks, Checklists, Drafts & Personal Notes Engine

## Purpose
Manages assignable team tasks and private personal notes with due dates, JSONB checklists, sharing, draft-before-submit workflows, immutable forwarding history, and optional entity linking.

## Where it lives
- `app/workflow.py` (L190–491 — `task_visible()`, `serialize_task()`, `create_task()`, `update_task()`, `submit_draft()`, `forward_task()`, `delete_task()`, `list_tasks()`, `property_reference()`, `referenceable_properties()`)
- `app/routes/work.py` (L28–69 — `GET/POST /api/tasks`, `GET /api/tasks/assignees`, `GET /api/tasks/properties`, `PATCH/DELETE /api/tasks/<task_id>`)
- `app/models.py`: `Task` (L227–254)
- Frontend: `app/static/js/work.js` (434 lines)
- Tests: `tests/test_work.py` (5 task tests)

## How it works
- **Creation & Drafts**: `create_task(actor, data)` creates either `kind="task"` or `kind="note"` (private personal note) and optionally `is_draft=True` with `draft_target`. `submit_draft()` publishes a draft to the target assignee and emits an `ActivityEvent` via [notifications-activity-and-updates.md](./notifications-activity-and-updates.md).
- **Lifecycle & Forwarding**: `update_task()` handles checklist updates (up to 50 items × 200 chars), status transitions (`open|in_progress|done`, setting `completed_at`), sharing (`shared_with` account codes), and `forward_task()` (appending `{by, to, at}` to `forward_history` while preserving `creator_code`).
- **Overdue & Visibility**: `serialize_task()` computes `overdue` against midnight in `Africa/Cairo`; `list_tasks()` filters by owner/assignee/creator/shared_with (`JSONB.contains`) up to 200 rows.

## External dependencies
- **Libraries**: `Flask`, `SQLAlchemy` (PostgreSQL `JSONB`), `zoneinfo`.
- **Env vars / Secrets**: None.

## Data & DB
- **Reads/Writes**: `tasks` (`Task`), `activity_events`, `audit_log`.
- **Reads**: `user_accounts`, `central_properties`, `inventory_entries` (for `property_reference()` / `referenceable_properties()`).
- **Migrations needed**: Replace `Task.property_code` with generic `entity_type`/`entity_id`; add GIN index on `tasks.shared_with` if `contains()` queries scale.

## Coupling
- **Imports from app**: `extensions.db`, `models.*`, `permissions.can`, `services.audit`, `properties` (for property reference lookup).
- **App imports from it**: `routes/work.py`, `routes/dashboard.py`, `corechat/executor.py`, `demo_mode.py`.
- **CRM-specific logic mixed in**: Only `property_code`, `property_reference()`, `referenceable_properties()`, and `GET /api/tasks/properties`.
- **Hard-coded values**: `TASK_STATUS`, `PRIORITY`, `CAIRO = ZoneInfo("Africa/Cairo")`, checklist cap (`50 × 200`), text caps (`160`, `5000`), unpaginated `.limit(200)`, `"Untitled draft"`, permission keys `task.create` / `task.manage_own`.
- **Global state**: None.

## Configuration today
- **Hard-coded**: All limits, timezone, statuses, and permission keys.

## Extraction rating (1-5 each, with a one-line justification)
- **Separability: 4/5** — Only `property_reference()` / `property_code` couples tasks to the CRM; the rest is a generic task/note/draft/forwarding engine.
- **Editability: 3/5** — Clean 300-line slice of `workflow.py`, though it shares a file with activity/announcements and has unwired `priority`/versioning columns.
- **Configurability: 2/5** — Timezone, pagination caps, permission keys, and entity-reference providers are all hard-coded.
- **Test coverage / verifiability: 3/5** — 5 tests in `tests/test_work.py` verify privacy, sharing, lifecycle, and Cairo overdue, but miss drafts, forwarding, and the dead `priority` field (static audit did not run `pytest`).
- **Overall Core-readiness: 3.0/5**

## Extraction plan
1. Split tasks/notes out of `app/workflow.py` into `packages/py-core/basitix_core/tasks/` (`service.py`, `models.py`, `blueprint.py`).
2. Replace `property_code` / `property_reference()` with an optional injectable `EntityRefProvider` (e.g., CRM property, POS order, Teacher assignment).
3. Wire `Task.priority` (currently dead!), wire `versioning.check_base_version` / `bump_and_log` + soft-delete `deleted_at`, and add proper keyset/page pagination.
4. Proposed public interface:
   ```python
   class TaskService:
       def __init__(self, cfg: TaskConfig, notifier: NotificationService,
                    entity_refs: Mapping[str, EntityRefProvider] | None = None): ...
       def create(self, actor: Principal, data: TaskCreateInput) -> Task: ...
       def update(self, actor: Principal, task_id: int, data: TaskUpdateInput, *, base_version: int | None = None) -> Task: ...
       def forward(self, actor: Principal, task_id: int, target_account_code: str) -> Task: ...
       def soft_delete(self, actor: Principal, task_id: int) -> None: ...
       def list_tasks(self, actor: Principal, filters: TaskFilter) -> Page[Task]: ...
   ```
5. **Extension points**: `EntityRefProvider` (validate + autocomplete linked domain objects), custom status workflows, due-date reminder hooks.

## Risks & blockers
- **Dead `priority` column (`workflow.py:12`)**: `Task.priority` exists in DB and `test_work.py:16` sends `"priority": "high"`, yet `_apply_task()` never reads it and `serialize_task()` never outputs it.
- **Versioning & soft-delete bypassed**: `Task` has `version`/`updated_by`/`deleted_at` columns, yet `update_task()` skips `versioning.*` and `delete_task()` executes hard `db.session.delete(t)`.
- **Over-broad shared edit rights**: Shared recipients with `task.manage_own` can overwrite `title`, `description`, `due_date`, `checklist`, and `property_code` (not just status/notes).
- **Unindexed JSONB query**: `Task.shared_with.contains([code])` lacks a GIN index and caps at 200 rows without pagination.

## Effort
**S–M** — Depends on [auth-system.md](./auth-system.md), [roles-and-permissions.md](./roles-and-permissions.md), [notifications-activity-and-updates.md](./notifications-activity-and-updates.md), and [versioning-audit-and-changelog.md](./versioning-audit-and-changelog.md).
