import test from "node:test";
import assert from "node:assert/strict";

// Minimal storage shim for DataTableState in headless Node tests
const store = new Map();
globalThis.localStorage = {
  getItem: (k) => (store.has(k) ? store.get(k) : null),
  setItem: (k, v) => store.set(String(k), String(v)),
  removeItem: (k) => store.delete(String(k)),
  clear: () => store.clear(),
};

const { defaultLandingHash, resolveHashRoute } = await import("../../app/static/js/routing.js");
const { createDataTableState } = await import("../../app/static/js/components/DataTableState.js");
const { t, translateText } = await import("../../app/static/js/i18n.js");

const has = (u, perm) => {
  if (!u) return false;
  if (u.role === "owner") return true;
  if (u.role === "developer") return perm === "agents.view" || (u.permissions || []).includes(perm);
  return (u.permissions || []).includes(perm);
};

const HOME = { id: "home", labelKey: "home" };
const ROUTES = [
  { id: "agents", labelKey: "agents", show: (u) => has(u, "agents.view") },
  { id: "workspace", labelKey: "hq_inventory" },
  { id: "inventories", labelKey: "inventories" },
  { id: "whatsapp", labelKey: "whatsapp", show: (u) => has(u, "whatsapp.view_assigned") },
  { id: "accounts", labelKey: "accounts", owner: true },
  { id: "settings", labelKey: "settings" },
];
const DEV_ROUTES = [
  { id: "agents", labelKey: "agents", show: (u) => has(u, "agents.view") },
  { id: "settings", labelKey: "settings" },
  { id: "updates", labelKey: "updates" },
];

const ownerUser = { role: "owner", permissions: [] };
const devUser = { role: "developer", permissions: [] };
const devDenied = { role: "developer", permissions: [] }; // Note: developer has implicit agents.view unless overridden on show; test explicit denied agent:
const agentStd = { role: "agent", permissions: ["whatsapp.view_assigned", "whatsapp.send"] };
const agentMinimal = { role: "agent", permissions: [] };
const agentPermitted = { role: "agent", permissions: ["agents.view", "whatsapp.view_assigned"] };

test("defaultLandingHash routes each role per specification", () => {
  assert.equal(defaultLandingHash(ownerUser, has), "#agents");
  assert.equal(defaultLandingHash(devUser, has), "#agents");
  assert.equal(defaultLandingHash(agentStd, has), "#whatsapp");
  assert.equal(defaultLandingHash(agentMinimal, has), "#home");
  assert.equal(defaultLandingHash(agentPermitted, has), "#whatsapp");
});

test("empty hash, #dashboard redirect, #home reachability, and unauthorized #agents redirect", () => {
  const ctxOpts = { routes: ROUTES, devRoutes: DEV_ROUTES, homeRoute: HOME, hasFn: has };

  // Empty hash -> landing route per role
  assert.equal(resolveHashRoute("", ownerUser, ctxOpts).redirectHash, "#agents");
  assert.equal(resolveHashRoute("#", devUser, ctxOpts).redirectHash, "#agents");
  assert.equal(resolveHashRoute("", agentStd, ctxOpts).redirectHash, "#whatsapp");

  // #dashboard redirects to #agents (preserving ?range=) for agents.view users, else #whatsapp
  const ownerDash = resolveHashRoute("#dashboard?range=6months", ownerUser, ctxOpts);
  assert.equal(ownerDash.route.id, "agents");
  assert.equal(ownerDash.param, "?range=6months");
  assert.equal(ownerDash.redirectHash, "#agents?range=6months");

  const devDash = resolveHashRoute("#dashboard?range=week", devDenied, ctxOpts);
  assert.equal(devDash.route.id, "agents");
  assert.equal(devDash.redirectHash, "#agents?range=week");

  const agDash = resolveHashRoute("#dashboard?range=month", agentStd, ctxOpts);
  assert.equal(agDash.route.id, "whatsapp");
  assert.equal(agDash.redirectHash, "#whatsapp");

  const agPermDash = resolveHashRoute("#dashboard?range=today", agentPermitted, ctxOpts);
  assert.equal(agPermDash.route.id, "agents");
  assert.equal(agPermDash.redirectHash, "#agents?range=today");

  // #home stays reachable for all roles
  assert.equal(resolveHashRoute("#home", ownerUser, ctxOpts).route.id, "home");
  assert.equal(resolveHashRoute("#home", devUser, ctxOpts).route.id, "home");
  assert.equal(resolveHashRoute("#home", agentStd, ctxOpts).route.id, "home");

  // Unauthorized agent accessing #agents or #agents/A003 redirects to #whatsapp
  const unauthOverview = resolveHashRoute("#agents?range=week", agentStd, ctxOpts);
  assert.equal(unauthOverview.route.id, "whatsapp");
  assert.equal(unauthOverview.redirectHash, "#whatsapp");

  const unauthDetail = resolveHashRoute("#agents/A003?range=week", agentStd, ctxOpts);
  assert.equal(unauthDetail.route.id, "whatsapp");
  assert.equal(unauthDetail.redirectHash, "#whatsapp");

  // Permitted user accessing #agents/A003?range=week resolves detail route directly
  const okDetail = resolveHashRoute("#agents/A003?range=week", ownerUser, ctxOpts);
  assert.equal(okDetail.route.id, "agents");
  assert.equal(okDetail.param, "A003?range=week");
  assert.equal(okDetail.redirectHash, null);
});

test("Response-rate fixed column cannot be hidden even with tampered localStorage", () => {
  localStorage.clear();
  localStorage.setItem("agents.response_rate", JSON.stringify(["agent"]));

  const st = createDataTableState({
    columns: [
      { key: "agent", label: "Agent", hideable: false },
      { key: "response_rate", label: "Response rate", hideable: false },
    ],
    storageKey: "agents.response_rate",
    staticRows: [{ account: { code: "A003", name: "Sara" }, response_rate: { pct: 90, answered: 9, denominator: 10, pending: 0 } }],
  });

  assert.deepEqual(st.get().visibleCols, ["agent", "response_rate"]);

  st.setVisibleCols(["agent"]);
  assert.deepEqual(st.get().visibleCols, ["agent", "response_rate"]);
  assert.deepEqual(JSON.parse(localStorage.getItem("agents.response_rate")), ["agent", "response_rate"]);
});

test("Assigned pinnedFirst column stays first, cannot be hidden, and cannot be reordered", () => {
  localStorage.clear();
  // Tampered persisted settings omitting "assigned" or moving it later
  localStorage.setItem("mm.cols.workspace.test", JSON.stringify(["title", "assigned", "code"]));

  const st = createDataTableState({
    columns: [
      { key: "assigned", label: "Assigned", pinnedFirst: true, hideable: false, reorderable: false },
      { key: "code", label: "ID" },
      { key: "title", label: "Title" },
    ],
    storageKey: "mm.cols.workspace.test",
    staticRows: [],
  });

  // Always pinned first despite tampered storage
  assert.deepEqual(st.get().visibleCols, ["assigned", "title", "code"]);

  // Cannot be hidden
  st.setVisibleCols(["code", "title"]);
  assert.deepEqual(st.get().visibleCols, ["assigned", "title", "code"]);

  // Cannot drag "assigned" away, nor drop another column before "assigned"
  st.reorderCols("assigned", "code", "after");
  assert.deepEqual(st.get().visibleCols, ["assigned", "title", "code"]);
  st.reorderCols("code", "assigned", "before");
  assert.deepEqual(st.get().visibleCols, ["assigned", "title", "code"]);

  // Regular columns still reorder normally after "assigned"
  st.reorderCols("code", "title", "before");
  assert.deepEqual(st.get().visibleCols, ["assigned", "code", "title"]);
});

test("Agents EN/AR localization dictionaries contain required strings", () => {
  assert.equal(t("agents", "en"), "Agents");
  assert.equal(t("agents", "ar"), "الوكلاء");
  assert.equal(translateText("Response rate", "ar"), "معدل الاستجابة");
  assert.equal(translateText("Median latency", "ar"), "وسيط زمن الاستجابة");
  assert.equal(translateText("Live", "ar"), "مباشر");
  assert.equal(translateText("No data", "ar"), "لا توجد بيانات");
  assert.equal(
    translateText("Agent response latency, message volume, and property inquiry performance", "ar"),
    "زمن استجابة الوكلاء وحجم الرسائل وأداء استفسارات العقارات",
  );
  assert.equal(translateText("Owner Settings", "ar"), "إعدادات المالك");
});
