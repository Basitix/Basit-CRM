import test from "node:test";
import assert from "node:assert/strict";

// Minimal DOM globals so browser-only module-level descriptor reads in ui.js load cleanly in Node.
globalThis.HTMLSelectElement ??= class { get value() { return ""; } set value(_) {} get selectedIndex() { return 0; } set selectedIndex(_) {} };
globalThis.HTMLTextAreaElement ??= class { get value() { return ""; } set value(_) {} };
globalThis.HTMLInputElement ??= class { get value() { return ""; } set value(_) {} };
globalThis.document ??= { addEventListener() {}, removeEventListener() {}, documentElement: { lang: "en", dir: "ltr" } };
globalThis.window ??= { addEventListener() {}, removeEventListener() {}, matchMedia: () => ({ matches: false, addEventListener() {} }) };

const {
  REACH_SERIES_TOKENS,
  REACH_TOTAL_TOKEN,
  buildReachChartModel,
  buildStraightLinePath,
  formatReachDate,
  formatReachNumber,
  sortPropertyBreakdown,
} = await import("../../app/static/js/components/AssignedReachSection.js");

test("buildStraightLinePath produces strictly straight M/L segments without splines", () => {
  const d = buildStraightLinePath([
    { x: 42, y: 200 },
    { x: 142, y: 120 },
    { x: 242, y: 160 },
    { x: 342, y: 80 },
  ]);
  assert.equal(d, "M42.00,200.00 L142.00,120.00 L242.00,160.00 L342.00,80.00");
  assert.ok(!/[CcQqSsTtAa]/.test(d), "Path must not use spline or arc commands");
});

test("buildReachChartModel caps category series at 6 plus Total and uses CSS color tokens", () => {
  const payload = {
    dates: ["2026-11-28", "2026-11-29"],
    series: Array.from({ length: 9 }, (_, i) => ({
      batch_id: i + 1,
      name: `Batch ${i + 1}`,
      total_unique_clients: 10 - i,
      total_inquiries: 12 - i,
      points: [
        { date: "2026-11-28", unique_clients: 1, inquiries: 1 },
        { date: "2026-11-29", unique_clients: 2, inquiries: 2 },
      ],
    })),
    total: {
      total_unique_clients: 25,
      total_inquiries: 40,
      points: [
        { date: "2026-11-28", unique_clients: 10, inquiries: 15 },
        { date: "2026-11-29", unique_clients: 15, inquiries: 25 },
      ],
    },
  };
  const model = buildReachChartModel(payload, 6);
  assert.equal(model.lines.length, 6);
  assert.equal(model.allLines.length, 7);
  assert.equal(model.totalLine.color, REACH_TOTAL_TOKEN);
  model.lines.forEach((line, idx) => {
    assert.equal(line.color, REACH_SERIES_TOKENS[idx]);
    assert.ok(line.color.startsWith("var(--reach-s"), "Must use CSS variable token, not hardcoded hex");
  });
});

test("formatReachDate and formatReachNumber enforce Western digits (0-9) in Arabic", () => {
  const arDate = formatReachDate("2026-11-28", "ar", { includeYear: true });
  const arNum = formatReachNumber(12345, "ar");
  assert.ok(/[0-9]/.test(arDate), `Expected Western digits in Arabic date, got: ${arDate}`);
  assert.ok(!/[\u0660-\u0669]/.test(arDate), `Arabic-Indic digits not allowed: ${arDate}`);
  assert.ok(!/[\u0660-\u0669]/.test(arNum), `Arabic-Indic digits not allowed: ${arNum}`);
  assert.ok(arNum.includes("12") && arNum.includes("345"));
});

test("sortPropertyBreakdown sorts by inquiries, unique_clients, code, and first_contact", () => {
  const rows = [
    { code: "P002", title_snapshot: "B Villa", unique_clients: 5, inquiries: 6, first_contact: "2026-11-20T10:00:00Z" },
    { code: "P001", title_snapshot: "A Flat", unique_clients: 2, inquiries: 9, first_contact: "2026-11-22T10:00:00Z" },
  ];
  assert.equal(sortPropertyBreakdown(rows, "inquiries", "desc")[0].code, "P001");
  assert.equal(sortPropertyBreakdown(rows, "unique_clients", "desc")[0].code, "P002");
  assert.equal(sortPropertyBreakdown(rows, "code", "asc")[0].code, "P001");
  assert.equal(sortPropertyBreakdown(rows, "first_contact", "asc")[0].code, "P002");
});
