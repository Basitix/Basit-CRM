import test from "node:test";
import assert from "node:assert/strict";

// Minimal DOM prototype shims for importing DateRangePicker helpers (via ui.js) in headless Node
for (const ctor of ["HTMLSelectElement", "HTMLTextAreaElement", "HTMLInputElement"]) {
  if (!globalThis[ctor]) {
    globalThis[ctor] = class {
      get value() { return ""; }
      set value(_) {}
      get selectedIndex() { return 0; }
      set selectedIndex(_) {}
    };
  }
}
if (!globalThis.document) {
  globalThis.document = { addEventListener() {}, removeEventListener() {}, body: null, documentElement: {} };
}
if (!globalThis.window) {
  globalThis.window = { addEventListener() {}, removeEventListener() {} };
}

const {
  MAX_INLINE_FILTERS,
  partitionFilterControls,
  parseRouteParam,
  buildRouteHash,
  parseSortParam,
  serializeSortParam,
  readInitialRouteParams,
  syncRouteUrl,
  readRouteQueryMemory,
  saveRouteQueryMemory,
  clearRouteQueryMemory,
} = await import("../../app/static/js/routing.js");

const {
  DATE_PRESETS,
  computeDatePreset,
  matchDatePreset,
  formatDateRangeSummary,
} = await import("../../app/static/js/components/DateRangePicker.js");

const {
  ROW_STATUS_PRIORITY,
  resolveRowStatusKey,
} = await import("../../app/static/js/components/DataTable.js");

test("resolveRowStatusKey enforces priority Incomplete > Draft > Unpublished > Published and ignores unmapped values", () => {
  assert.deepEqual(ROW_STATUS_PRIORITY, ["incomplete", "draft", "unpublished", "published"]);
  assert.equal(resolveRowStatusKey("published"), "published");
  assert.equal(resolveRowStatusKey("UNPUBLISHED"), "unpublished");
  assert.equal(resolveRowStatusKey("draft"), "draft");
  assert.equal(resolveRowStatusKey("incomplete"), "incomplete");

  // Multi-status precedence
  assert.equal(resolveRowStatusKey(["published", "incomplete"]), "incomplete");
  assert.equal(resolveRowStatusKey(["draft", "incomplete"]), "incomplete");
  assert.equal(resolveRowStatusKey(["published", "draft"]), "draft");
  assert.equal(resolveRowStatusKey(["published", "unpublished"]), "unpublished");

  // Unmapped / empty values return ""
  assert.equal(resolveRowStatusKey("deleted"), "");
  assert.equal(resolveRowStatusKey("available"), "");
  assert.equal(resolveRowStatusKey(null), "");
  assert.equal(resolveRowStatusKey(["deleted", "available"]), "");
});

test("partitionFilterControls enforces strict <= 5 inline filter cap", () => {
  assert.equal(MAX_INLINE_FILTERS, 5);
  const eightPrimary = Array.from({ length: 8 }, (_, i) => ({
    key: `f${i}`,
    label: `Filter ${i}`,
    type: "select",
    primary: true,
  }));
  const resDefault = partitionFilterControls(eightPrimary, 4);
  assert.equal(resDefault.primary.length, 4);
  assert.equal(resDefault.secondary.length, 4);

  // Even when caller requests maxInline: 99, never allow > 5 inline
  const resCapped = partitionFilterControls(eightPrimary, 99);
  assert.equal(resCapped.primary.length, 5);
  assert.equal(resCapped.secondary.length, 3);

  // Mixed primary/secondary preserves primary flags up to cap
  const mixed = [
    { key: "title", label: "Title", primary: false },
    { key: "status", label: "Status", primary: true },
    { key: "city", label: "Governorate", primary: true },
    { key: "price", label: "Price", primary: false },
    { key: "date", label: "Date added", primary: true },
  ];
  const resMixed = partitionFilterControls(mixed, 4);
  assert.deepEqual(resMixed.primary.map((c) => c.key), ["status", "city", "date"]);
  assert.deepEqual(resMixed.secondary.map((c) => c.key), ["title", "price"]);
});

test("parseRouteParam, buildRouteHash, parseSortParam, and serializeSortParam round-trip cleanly", () => {
  const parsed = parseRouteParam("A005?status=active&city=cairo&empty=");
  assert.equal(parsed.pathPart, "A005");
  assert.equal(parsed.params.get("status"), "active");
  assert.equal(parsed.params.get("city"), "cairo");

  const built = buildRouteHash("workspace", "", { status: "active", city: "mansoura", blank: "", nul: null });
  assert.equal(built, "#workspace?status=active&city=mansoura");

  const invHash = buildRouteHash("inventories", "INV1", new URLSearchParams("date_from=2026-11-01&empty="));
  assert.equal(invHash, "#inventories/INV1?date_from=2026-11-01");

  const sorts = parseSortParam("price:asc, created_at:desc, bad:nope, price:desc");
  assert.deepEqual(sorts, [
    { col: "price", dir: "asc" },
    { col: "created_at", dir: "desc" },
  ]);
  assert.equal(serializeSortParam(sorts), "price:asc,created_at:desc");
});

test("DateRangePicker presets handle Today, Yesterday, 7d, 30d, This Month, Last Month & leap/year rollovers", () => {
  assert.deepEqual(DATE_PRESETS.map((p) => p.key), [
    "today",
    "yesterday",
    "last_7_days",
    "last_30_days",
    "this_month",
    "last_month",
  ]);

  assert.deepEqual(computeDatePreset("today", "2026-11-22"), { from: "2026-11-22", to: "2026-11-22" });
  assert.deepEqual(computeDatePreset("yesterday", "2026-11-22"), { from: "2026-11-21", to: "2026-11-21" });
  assert.deepEqual(computeDatePreset("last_7_days", "2026-11-22"), { from: "2026-11-16", to: "2026-11-22" });
  assert.deepEqual(computeDatePreset("last_30_days", "2026-11-22"), { from: "2026-10-24", to: "2026-11-22" });
  assert.deepEqual(computeDatePreset("this_month", "2026-11-22"), { from: "2026-11-01", to: "2026-11-22" });
  assert.deepEqual(computeDatePreset("last_month", "2026-11-22"), { from: "2026-10-01", to: "2026-10-31" });

  // January -> previous December & Leap year March -> Feb 29
  assert.deepEqual(computeDatePreset("last_month", "2026-01-15"), { from: "2025-12-01", to: "2025-12-31" });
  assert.deepEqual(computeDatePreset("last_month", "2024-03-10"), { from: "2024-02-01", to: "2024-02-29" });

  assert.equal(matchDatePreset("2026-11-16", "2026-11-22", "2026-11-22")?.key, "last_7_days");
  assert.equal(matchDatePreset("2026-11-05", "2026-11-12", "2026-11-22"), null);

  const presetSummary = formatDateRangeSummary({
    from: "2026-11-01",
    to: "2026-11-22",
    label: "Date added",
    lang: "ar",
    todayIso: "2026-11-22",
  });
  assert.equal(presetSummary.active, true);
  assert.equal(presetSummary.presetKey, "this_month");
  assert.equal(presetSummary.text, "هذا الشهر");

  const customSummary = formatDateRangeSummary({
    from: "2026-11-03",
    to: "2026-11-10",
    label: "Date added",
    lang: "en",
    todayIso: "2026-11-22",
  });
  assert.equal(customSummary.active, true);
  assert.equal(customSummary.presetKey, null);
  assert.ok(customSummary.text.includes("–"), `Expected formatted custom range, got ${customSummary.text}`);
});

test("Route filter memory persists filters across page switches, isolates sub-routes, and clears on reset/logout", () => {
  clearRouteQueryMemory();

  // 1. Applying filters on workspace persists them even when returning later with a bare #workspace param
  syncRouteUrl("workspace", "", new URLSearchParams("status=draft&city=Cairo&min_price=1000000&q=villa"));
  const restoredWs = readInitialRouteParams("", { routeId: "workspace", pathPart: "" });
  assert.equal(restoredWs.params.get("status"), "draft");
  assert.equal(restoredWs.params.get("city"), "Cairo");
  assert.equal(restoredWs.params.get("min_price"), "1000000");
  assert.equal(restoredWs.params.get("q"), "villa");

  // Even entering a property deep link (#workspace/AAA005) shares HQ Inventory filter memory
  const restoredDeepWs = readInitialRouteParams("AAA005", { routeId: "workspace", pathPart: "" });
  assert.equal(restoredDeepWs.pathPart, "AAA005");
  assert.equal(restoredDeepWs.params.get("city"), "Cairo");

  // 2. Per-inventory filter isolation (#inventories/AAB vs #inventories/AAC)
  syncRouteUrl("inventories", "AAB", new URLSearchParams("city=Giza&availability=available"));
  syncRouteUrl("inventories", "AAC", new URLSearchParams("city=Alexandria"));
  assert.equal(readInitialRouteParams("AAB", { routeId: "inventories" }).params.get("city"), "Giza");
  assert.equal(readInitialRouteParams("AAB", { routeId: "inventories" }).params.get("availability"), "available");
  assert.equal(readInitialRouteParams("AAC", { routeId: "inventories" }).params.get("city"), "Alexandria");
  assert.equal(readInitialRouteParams("AAD", { routeId: "inventories" }).params.get("city"), null);

  // 3. Explicit URL query parameters overwrite stale stored filters
  const explicitWs = readInitialRouteParams("?status=published&city=Mansoura", { routeId: "workspace", pathPart: "" });
  assert.equal(explicitWs.params.get("status"), "published");
  assert.equal(explicitWs.params.get("city"), "Mansoura");
  assert.equal(explicitWs.params.get("min_price"), null);
  assert.equal(readRouteQueryMemory("workspace", ""), "status=published&city=Mansoura");

  // 4. Clearing filters (empty URLSearchParams) erases stored state so returning later stays clear
  syncRouteUrl("workspace", "", new URLSearchParams());
  assert.equal(readRouteQueryMemory("workspace", ""), "");
  assert.equal(readInitialRouteParams("", { routeId: "workspace", pathPart: "" }).params.toString(), "");

  // 5. WhatsApp & Agents range memory & clearRouteQueryMemory() on logout/account switch
  saveRouteQueryMemory("whatsapp", "conv123", { read_state: "unread", ai_responded: "true" });
  assert.equal(readRouteQueryMemory("whatsapp", ""), "read_state=unread&ai_responded=true");
  saveRouteQueryMemory("agents", "", { range: "week" });
  assert.equal(readRouteQueryMemory("agents", ""), "range=week");
  clearRouteQueryMemory();
  assert.equal(readRouteQueryMemory("whatsapp", ""), "");
  assert.equal(readRouteQueryMemory("agents", ""), "");
  assert.equal(readRouteQueryMemory("inventories", "AAB"), "");
});
