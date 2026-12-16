import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

// Minimal DOM prototype shims for importing UI modules in headless Node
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
  const makeEl = (tag) => {
    const attrs = new Map();
    const children = [];
    return {
      tagName: tag,
      setAttribute(k, v) { attrs.set(k, String(v)); },
      getAttribute(k) { return attrs.get(k) ?? null; },
      appendChild(c) { children.push(c); return c; },
      get outerHTML() {
        const a = [...attrs.entries()].map(([k, v]) => ` ${k}="${v}"`).join("");
        return `<${tag}${a}>${children.map((c) => c.outerHTML).join("")}</${tag}>`;
      },
    };
  };
  globalThis.document = {
    addEventListener() {},
    removeEventListener() {},
    createElementNS(_ns, tag) { return makeEl(tag); },
    body: null,
    documentElement: { lang: "ar", dir: "rtl" },
  };
}
if (!globalThis.window) {
  globalThis.window = { addEventListener() {}, removeEventListener() {} };
}

const ROOT = path.resolve(import.meta.dirname, "../..");
const { localizeFieldLabel } = await import("../../app/static/js/filters.js");
const { formatDateRangeSummary } = await import("../../app/static/js/components/DateRangePicker.js");
const { iconMarkup } = await import("../../app/static/js/components/icons.js");

test("localizeFieldLabel splits bilingual AR/EN labels cleanly and strips (سري) without bidi breaks", () => {
  assert.equal(localizeFieldLabel("صافي المساحة (م²) / Net Area", "ar"), "صافي المساحة (م²)");
  assert.equal(localizeFieldLabel("صافي المساحة (م²) / Net Area", "en"), "Net Area");

  // Also handles Arabic unit inside Latin half cleanly
  assert.equal(localizeFieldLabel("صافي المساحة / Net Area (م²)", "ar"), "صافي المساحة");
  assert.equal(localizeFieldLabel("صافي المساحة / Net Area (م²)", "en"), "Net Area");

  assert.equal(localizeFieldLabel("التشطيب / Finishing", "ar"), "التشطيب");
  assert.equal(localizeFieldLabel("التشطيب / Finishing", "en"), "Finishing");
  assert.equal(localizeFieldLabel("المرافق والمميزات / Utilities", "ar"), "المرافق والمميزات");
  assert.equal(localizeFieldLabel("المرافق والمميزات / Utilities", "en"), "Utilities");
  assert.equal(localizeFieldLabel("لينك الميديا / Media Link", "ar"), "لينك الميديا");
  assert.equal(localizeFieldLabel("لينك الميديا / Media Link", "en"), "Media Link");

  // Strips (سري) and maps Arabic-only labels cleanly in EN mode
  assert.equal(localizeFieldLabel("اسم المالك أو الوسيط (سري)", "ar"), "اسم المالك أو الوسيط");
  assert.equal(localizeFieldLabel("اسم المالك أو الوسيط (سري)", "en"), "Owner / Broker Name");
  assert.equal(localizeFieldLabel("رقم المالك أو الوسيط (سري)", "ar"), "رقم المالك أو الوسيط");
  assert.equal(localizeFieldLabel("رقم المالك أو الوسيط (سري)", "en"), "Owner / Broker Phone");
  assert.equal(localizeFieldLabel("ملاحظات داخلية / تصوير / عمولة (سري)", "ar"), "ملاحظات داخلية / تصوير / عمولة");
  assert.equal(localizeFieldLabel("ملاحظات داخلية / تصوير / عمولة (سري)", "en"), "Internal Notes");

  // Standard Arabic-only label with slash stays intact in AR and translates in EN
  assert.equal(localizeFieldLabel("كود العمارة / الإعلان", "ar"), "كود العمارة / الإعلان");
  assert.equal(localizeFieldLabel("كود العمارة / الإعلان", "en"), "Building / Ad Code");
});

test("DateRangePicker uses neutral emptyLabel placeholder instead of repeating field label", () => {
  const emptyAr = formatDateRangeSummary({
    from: "",
    to: "",
    label: "تاريخ الإضافة",
    emptyLabel: "اختر الفترة...",
    lang: "ar",
  });
  assert.equal(emptyAr.active, false);
  assert.equal(emptyAr.text, "اختر الفترة...");

  const emptyEn = formatDateRangeSummary({
    from: "",
    to: "",
    label: "Date Added",
    emptyLabel: "Select date range",
    lang: "en",
  });
  assert.equal(emptyEn.active, false);
  assert.equal(emptyEn.text, "Select date range");
});

test("icons.js provides lock SVG icon for private fields", () => {
  const svg = iconMarkup("lock", { className: "m-icon flt-lock-icon" });
  assert.ok(svg.includes("<svg"), "Expected SVG markup for lock icon");
  assert.ok(svg.includes("flt-lock-icon"), "Expected flt-lock-icon class");
});

test("Filter UI invariants: sections, 40px controls, unified chevrons, no number spinners, private lock/tint, RTL footer", () => {
  const filtersJs = fs.readFileSync(path.join(ROOT, "app/static/js/filters.js"), "utf8");
  const dtJs = fs.readFileSync(path.join(ROOT, "app/static/js/components/DataTable.js"), "utf8");
  const appCss = fs.readFileSync(path.join(ROOT, "app/static/css/app.css"), "utf8");
  const mobileCss = fs.readFileSync(path.join(ROOT, "app/static/css/mobile.css"), "utf8");

  // 1. No tiny Unicode triangle chevron ▾ remaining in filters.js
  assert.ok(!filtersJs.includes("▾"), "filters.js should use unified SVG chevronDown instead of ▾");
  assert.ok(filtersJs.includes('iconMarkup("chevronDown"'), "filters.js should render SVG chevronDown");

  // 2. Sectioned filter panel markup and private section separation
  assert.ok(filtersJs.includes("flt-sections"), "Expected sectioned container .flt-sections");
  assert.ok(filtersJs.includes("is-private-section"), "Expected dedicated private section styling");
  assert.ok(filtersJs.includes('iconMarkup("lock"'), "Expected lock icon on private fields/section");
  assert.ok(filtersJs.includes("placeholderForFilter"), "Expected non-repeating contextual placeholders");

  // 3. Standardized 40px height, unified 14px chevrons, no number spinners, full-width multipills
  assert.ok(appCss.includes("height: 40px;"), "Expected standardized 40px control height");
  assert.ok(appCss.includes('.flt-section-grid .field[data-type="multipills"]'), "Expected full-width multipills row");
  assert.ok(appCss.includes("-webkit-outer-spin-button"), "Expected number spinner suppression");
  assert.ok(appCss.includes("appearance: textfield;"), "Expected Firefox/standard spinner suppression");
  assert.ok(appCss.includes(".flt-section.is-private-section"), "Expected private section warm tint");

  // 4. Footer: live status feedback & RTL primary action on the right
  assert.ok(dtJs.includes("dt-slidedown-status"), "Expected live active filter status in footer");
  assert.ok(dtJs.includes("syncDropdownFooter"), "Expected footer state sync on filter changes");
  assert.ok(mobileCss.includes("body.rtl .dt-slidedown-foot"), "Expected RTL footer direction override");
  assert.ok(mobileCss.includes("body.rtl .dt-slidedown-actions"), "Expected RTL footer actions alignment");
});
