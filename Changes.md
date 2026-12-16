# Agent Property Assignment UI - Change Review

## Scope

This change replaces the temporary "under construction" assignment UI with a working assignment workflow and adds assignment entry points to the Agents analytics area.

The reviewer only needs these six changed source files:

1. `app/static/js/assignProperties.js`
2. `app/static/js/agents.js`
3. `app/static/js/workspace.js`
4. `app/static/css/app.css`
5. `app/static/js/ar_dict.js`
6. `app/static/js/app.js`

This document also records the existing APIs and contracts that those six files consume. It includes the relevant response shapes and service behavior so the review is not dependent on looking at the rest of the repository. A separately requested WhatsApp inbox/QR follow-up is documented at the end and changes `app/static/js/whatsapp.js`; that follow-up is outside the original six-file assignment scope.

## 1. `app/static/js/assignProperties.js`

### Role

This file was previously only a placeholder dialog. It is now the shared entry point used by:

- HQ inventory
- sub-inventory
- individual property actions
- bulk property selection
- Agents overview bulk selection
- Agent detail page

The public entry point is:

```js
export async function useAssignProperties(ctx, options = {})
```

Supported options are:

```js
{
  propertyIds: ["P-100", "P-101"], // properties already chosen by the caller
  agentIds: [12, "AGENT-CODE"],    // agents already chosen by the caller
  onDone: (createResult) => {}     // optional callback after successful creation
}
```

### Permission decision

The dialog exits unless the current user has `properties.assign`:

```js
const user = ctx?.state?.user;
if (!has(user, "properties.assign")) return null;
```

This is consistent with the assignment APIs, whose mutation and agent-list endpoints require `properties.assign`. Callers should not create assignment UI controls for users without the permission, and the dialog is also guarded defensively.

### Existing backend contract used

The backend assignment API is mounted at `/api/assignments/*`.

Agent list:

```http
GET /api/assignments/agents
```

Expected response:

```json
{
  "agents": [
    {
      "id": 12,
      "code": "AGT-001",
      "name": "Example Agent",
      "role": "agent"
    }
  ]
}
```

Preset list:

```http
GET /api/assignments/presets
```

Expected response:

```json
{
  "presets": [
    {
      "id": 1,
      "label": "Day",
      "kind": "fixed",
      "duration": 86400,
      "is_system": true
    }
  ]
}
```

Campaign creation:

```http
POST /api/assignments/batches
Content-Type: application/json
```

Request body used by the dialog:

```json
{
  "name": "Campaign name",
  "preset_id": 1,
  "agent_ids": [12, 15],
  "property_ids": ["P-100", "P-101"]
}
```

Successful response shape:

```json
{
  "batch": {
    "id": 44,
    "name": "Campaign name",
    "status": "active",
    "starts_at": "2026-12-15T10:00:00Z",
    "ends_at": "2026-12-16T10:00:00Z",
    "agents": [],
    "properties": []
  },
  "warnings": []
}
```

The backend accepts agent IDs or account codes and property IDs or property codes. The frontend sends numeric IDs and property codes because those are the values available in the existing UI.

The backend also provides overlap warnings instead of blocking assignment. The frontend surfaces a warning toast when `res.warnings.length > 0`.

### Dialog behavior

The file performs these operations:

1. Normalizes and deduplicates caller-provided property IDs and agent IDs/codes.
2. Loads assignable agents and duration presets concurrently.
3. Supports local agent search by agent name or code.
4. Pre-checks agents when `options.agentIds` is supplied.
5. Loads a property list from `/api/properties` when properties were not supplied by the caller.
6. Validates that at least one agent and one property are selected.
7. Submits the assignment and invokes `options.onDone(res)` after success.
8. Disables the submit button while the request is pending and restores it afterwards.
9. Escapes all backend/user values before inserting them into `innerHTML`.

Key implementation:

```js
const propertyIds = [
  ...new Set(
    (options.propertyIds || [])
      .map((v) => String(v || "").trim())
      .filter(Boolean),
  ),
];
```

Using a `Set` prevents duplicate property selection, especially for bulk inventory calls where one Central Property may be encountered more than once.

Property search uses the existing properties endpoint with pagination and a query parameter:

```js
const qs = new URLSearchParams({ page: "1", per_page: "100" });
if (q) qs.set("q", q);
const res = await api(`/properties?${qs}`, { coreBrain: false });
```

The frontend locally filters and limits the rendered result to 40 items. This keeps large property lists responsive while preserving the existing properties API contract.

For the submit request:

```js
const res = await api("/assignments/batches", {
  method: "POST",
  body: {
    name,
    preset_id: presetId,
    agent_ids: agentIds,
    property_ids: [...selectedProperties],
  },
});
```

The selected-property `Set` is used instead of relying on DOM state at submit time. This keeps caller-provided property selections and searched property selections in the same code path.

## 2. `app/static/js/workspace.js`

### Integration points

The placeholder text and actions in HQ and sub-inventory were replaced with real assignment labels and calls.

Examples:

```js
assignFilterBtn.textContent =
  translateText("Assign", currentLanguage());
```

```js
useAssignProperties(ctx, {
  propertyIds: selected,
  onDone: () => state.reload(),
});
```

The component is used in:

- filter-bar selected-property assignment
- bulk table assignment
- row action assignment
- context-menu assignment
- inventory-level assignment
- sub-inventory entry assignment

In every mutation path, `onDone` reloads the relevant DataTable state. This is important because assignment status is not purely local UI state: the existing `Assigned` pinned column is derived from backend assignment state returned with properties.

Existing assignment status contract:

```js
{
  assigned: true,
  assigned_to_me: true,
  agents: [
    {
      id: 12,
      code: "AGT-001",
      name: "Example Agent"
    }
  ]
}
```

The existing pinned first column still behaves as follows:

- regular agent without assignment: no indicator
- assigned to the current agent: `*`
- user with assignment visibility: `*` plus agent count if multiple agents

The assignment column is pinned first by existing DataTable configuration:

```js
{
  key: "assigned",
  pinnedFirst: true,
  hideable: false,
  reorderable: false
}
```

This change does not replace that behavior. It only makes the assignment actions functional and reloads inventory state after assignment changes.

## 3. `app/static/js/agents.js`

### Overview bulk campaign creation

The Agents overview DataTable now includes a bulk action:

```js
bulkActions: [{
  key: "assign",
  label: "Assign properties",
  variant: "primary",
  onClick: (rows, s) => {
    const agentIds = rows.map((r) => r.account.code);
    useAssignProperties(ctx, {
      agentIds,
      onDone: () => s.clearSelection(),
    });
  },
}],
```

The overview table gives account codes, not numeric database IDs. This is intentional because account codes are already the route and display identity for this page.

The backend assignment API supports account codes, so the dialog can send these values directly.

### Agent detail assignment button

The agent detail page adds:

```js
<button type="button" class="btn primary small" id="ag-assign-btn">
  Assign properties
</button>
```

The button opens the shared dialog with the current agent preselected:

```js
useAssignProperties(ctx, {
  agentIds: [agentCode],
  onDone: renderAssignmentTimeline,
});
```

The assignment button and assignment timeline are only shown when `ctx.state.user` has `properties.assign`. The timeline endpoint uses the same backend permission, so this avoids exposing controls or making a guaranteed-403 history request for a user who can see agent analytics but cannot assign properties.

Relevant permission code:

```js
const canAssign = has(ctx.state.user, "properties.assign");
const assignBtn = el.querySelector("#ag-assign-btn");
if (!canAssign) assignBtn?.setAttribute("hidden", "");
```

### Assignment timeline

A card is inserted into the Agent detail layout:

```html
<section class="card ag-assignment-timeline" id="ag-assignment-timeline">
  <div class="ag-card-head">
    <h3>Assignment timeline</h3>
  </div>
  <div id="ag-assignment-timeline-host">Loading…</div>
</section>
```

The card calls:

```http
GET /api/assignments/batches?agent=<account-code>
```

The frontend expects:

```json
{
  "batches": [
    {
      "id": 44,
      "name": "Campaign name",
      "status": "active",
      "starts_at": "2026-12-15T10:00:00Z",
      "ends_at": "2026-12-16T10:00:00Z",
      "properties": [
        {
          "id": 100,
          "code": "P-100",
          "title": "Example"
        }
      ]
    }
  ]
}
```

The card renders:

- campaign name or batch ID fallback
- active/expired/ended status
- start date
- end date or “Until next assignment”
- up to 12 property chips
- a `+N` chip when more than 12 properties exist

The timeline is reloaded after creating a new assignment with the `onDone` callback, which prevents stale display without a full page reload.

### Existing timeline chart

The existing agent chart already has a third campaign/assigned-properties series. The assignment timeline card is separate from that chart:

- existing chart: time series of incoming conversations, replies, and assigned-property interactions
- new card: chronological assignment batches and property membership

No existing chart rendering or live-poll logic was replaced.

## 4. `app/static/css/app.css`

### Dialog layout

The assignment dialog now uses the existing design tokens rather than hard-coded page colors:

- `--bg-raised`
- `--bg-input-deep`
- `--bg-surface-hover`
- `--text-primary`
- `--text-secondary`
- `--border`
- `--radius-lg`
- `--accent`
- `--shadow-popover`

The dialog width is `min(620px, 94vw)` and has a bounded height. This provides better use of desktop width while remaining usable on mobile.

The campaign-name and duration fields form a two-column grid. At viewport widths below `620px`, the grid becomes one column.

### Selection list

Agent and property lists use bounded scroll areas:

```css
.assign-prop-list {
  max-height: 170px;
  overflow-y: auto;
}
```

Each row is a full label/checkbox target, improving pointer and keyboard usability.

### Timeline

The assignment history uses a CSS vertical timeline:

- 18px marker column
- 11px circular status marker
- 1px connector line
- active marker highlighted with `--agent-chart-replies`
- each item is bounded and readable without an extra dependency

This decision reuses the existing visual status colors instead of introducing a separate palette.

## 5. `app/static/js/ar_dict.js`

Arabic translations were added for the new assignment UI and timeline states.

Examples:

```js
"Assign properties": "إسناد عقارات",
"Campaign name": "اسم الحملة",
"Duration": "المدة",
"Agents": "الوكلاء",
"Search agents": "البحث عن الوكلاء",
"Properties": "العقارات",
"Create assignment": "إنشاء الإسناد",
"Assignment timeline": "سجل الإسنادات",
"No assignments yet.": "لا توجد إسنادات بعد.",
"Assignment created.": "تم إنشاء الإسناد.",
"Assignment created with overlap warnings.": "تم إنشاء الإسناد مع تنبيهات تداخل."
```

The `translateText()` mechanism accepts exact English keys and therefore requires each new visible string to exist in this dictionary to render correctly in Arabic.

The older `"Under construction"` and `"This feature is currently under construction."` entries remain in the dictionary for compatibility with cached or unrelated UI strings; they are no longer the labels used by the assignment surfaces changed here.

## 6. `app/static/js/app.js`

The permission label is changed from:

```text
Property assignments (under construction)
```

to:

```text
Property assignments
```

The permission key remains unchanged:

```js
"properties.assign"
```

This is the correct migration choice because existing roles, API authorization, and serialized user permissions would break if the key itself had been renamed. Only the user-facing label was corrected.

## Why reuse the shared dialog

The previous implementation would have required separate popup logic for:

- workspace property tables
- inventory tables
- Agents overview
- Agent detail

The shared `useAssignProperties()` function centralizes:

- permission guard
- agent loading
- duration preset loading
- property selection
- validation
- API submission
- success/error feedback
- caller refresh callbacks

This reduces repeated code and keeps the assignment behavior consistent across the six UI surfaces.

## Existing backend decisions that this UI depends on

The frontend was implemented against existing assignment service behavior, rather than duplicating backend rules.

Important behavior:

- A batch assigns a property independently to every selected agent.
- Active assignment rows require `status === "active"` and cannot be expired.
- Fixed presets set `ends_at`; `Until next assignment` leaves `ends_at` as `null`.
- Creating a batch can close an existing open `until_next` assignment for the target agent.
- Overlapping assignments generate warnings but do not prevent creation.
- Batch and property IDs can be used together in the backend.
- Batch listing supports an optional `agent=<account-code>` filter.

The existing backend response serializes:

```text
id
name
preset_id
preset_label
kind
starts_at
ends_at
status
agents[]
properties[]
active_property_count
property_count
```

The frontend timeline uses only `id`, `name`, `status`, `starts_at`, `ends_at`, and `properties[]`. It does not maintain a separate copy of assignment state.

## Validation performed

JavaScript syntax was checked for:

- `assignProperties.js`
- `agents.js`
- `workspace.js`
- `ar_dict.js`

The existing backend assignment test files passed:

- `tests/test_property_assignments.py`
- `tests/test_assigned_reach.py`

Result:

```text
13 tests passed
```

No browser-level Playwright test was added in this change set. The UI should be browser-tested for:

1. Desktop and RTL layout.
2. Agent bulk selection.
3. Agent detail assignment.
4. HQ bulk assignment.
5. Sub-inventory assignment.
6. Property search and 40-result rendering.
7. Empty agent/property validation.
8. Overlap-warning success state.
9. Timeline refresh after assignment creation.
10. No visible assignment controls for a user without `properties.assign`.

## Review notes and limitations

1. The assignment dialog has no custom duration control. It loads the existing preset API. Custom durations remain a backend-supported feature but are not exposed in this UI.

2. The property search result is limited to 100 loaded records and 40 rendered matches. Very large inventories may require a dedicated server-paginated/property-autocomplete endpoint for production-scale search.

3. The timeline is gated by `properties.assign`, matching the existing `/api/assignments/batches` permission. A user with `agents.view` but no `properties.assign` will not see the timeline or assignment button.

4. The overview bulk action and detail assignment button depend on the existing assignment endpoints already returning account codes, IDs, and property codes. There is no duplicated data model in the frontend.

5. The assignment dialog closes and removes itself on the native dialog `close` event. There is no manual timer or stale DOM cleanup loop.

6. The dialog is only available from connected UI code. Assignment mutation uses the normal write API path and is not part of the offline-write allowlist.

## Senior-review findings disposition

The following confirmed review findings were fixed after the initial implementation:

- Agent selections now use a `selectedAgents` `Set`, independent from the currently rendered checkbox DOM.
- The Agents overview bulk assignment action is gated by `properties.assign`.
- The dialog opens immediately with loading placeholders; duplicate open dialogs are blocked.
- Preset loading disables submission until a valid preset is available, and `preset_id <= 0` is rejected.
- Invalid nested labels in the dialog were replaced by field containers and explicit labels.
- Property searches now use sequence and abort guards; closing the dialog cancels pending work.
- Property selection maintains a selected-count indicator outside the search result list.
- Inventory card assignment now follows inventory pagination and reports when no Central Property is assignable.
- Assignment surfaces are hidden or disabled in offline/read-only mode.
- Assignment and history API errors pass through `ctx.fail(err)` for standard authentication handling.
- Successful Agent Detail assignment refreshes both assignment timeline and the existing campaign chart data.
- The dialog has a theme-aware backdrop, bounded scrolling, wrapped header controls, and the correct assignment button class.
- Preset labels and timeline/status-related strings use the existing translation mechanism.
- Overlap warnings use a warning toast variant and include the first warning message when available.

## Follow-up: owner inbox selection and QR onboarding

### Affected file

`app/static/js/whatsapp.js` — this is a follow-up to the six-file assignment work above, not part of that assignment feature.

### Cause

`renderWhatsApp` used to decide `needsQrOnboarding` from the owner's Evolution line before it knew which inbox was selected. If that line was disconnected, it rendered the QR stage and hid `#wa-body`. The inbox selector is rendered inside `#wa-body`, so an owner who wanted an agent's inbox could not reach the selector; the QR onboarding appeared to trap them until they scanned.

### Change

The renderer now loads the owner inbox list before deciding which mode to show, and resolves the same requested/server/stored inbox used by `renderConversations`. QR onboarding for an owner is shown only when their own inbox is selected (or when their own line has not yet been provisioned and no other inbox was selected). The owner inbox selector and conversations remain visible alongside the QR stage, so the owner can change inbox without connecting their own line.

`onInboxChange` keeps the QR stage synchronized with selector changes, conversation assignment changes, server-side inbox changes, and `agent=` deep links in both desktop and mobile layouts. The periodic Evolution connection check is scoped to the owner's inbox, so a disconnected owner line does not redirect an owner who is viewing an agent inbox.

### Existing contract consumed

The existing `GET /api/whatsapp/agents` response provides `agents`, `owner_inbox.code`, `owner_inbox.has_line`, and `selected_inbox`. The existing `GET /api/whatsapp/my-line` response provides the current account's Evolution provider and `evolution_connected` state. No API or backend behavior was changed.

### Validation and manual check

`node --check app/static/js/whatsapp.js` passed after this follow-up.

No browser-level test was run. Verify these two flows in the browser:

1. As owner with an Evolution line disconnected, choose an agent inbox; the QR stage should disappear and that inbox's conversations should load without scanning.
2. Select the owner's own inbox; the QR stage should appear, and the inbox selector should remain available.
