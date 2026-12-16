import test from "node:test";
import assert from "node:assert/strict";

// Minimal DOM & storage shims so ES module imports work in Node test runner.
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
  globalThis.document = {
    addEventListener() {},
    removeEventListener() {},
    querySelectorAll() { return []; },
    querySelector() { return null; },
    createElement() { return { style: {}, classList: { add() {}, toggle() {} }, appendChild() {}, append() {}, setAttribute() {} }; },
    body: null,
    documentElement: {},
  };
}
if (!globalThis.window) {
  globalThis.window = { addEventListener() {}, removeEventListener() {}, dispatchEvent() {} };
}

const {
  POST_VIEWING_ACTIONS,
  registerPostViewingAction,
  unregisterPostViewingAction,
  getPostViewingActions,
  formatBubbleCountdown,
  formatCairoDateAndTime,
  cairoTodayAndTomorrow,
  defaultViewingTime,
} = await import("../../app/static/js/viewings.js");

test("post-viewing registry ships only feedback by default and supports adding a second action", () => {
  const initialKeys = getPostViewingActions().map((a) => a.key);
  assert.deepEqual(initialKeys, ["feedback"]);

  const fbAction = POST_VIEWING_ACTIONS.get("feedback");
  assert.equal(fbAction.label, "Write feedback");

  // Register a dummy second action without changing schema or core registry implementation
  let savedRecord = null;
  registerPostViewingAction({
    key: "dummy_offer",
    label: "Record client offer",
    render({ container }) {
      return {
        focus() {},
        validate() { return null; },
        getPayload() { return { offer_amount: 4250000 }; },
      };
    },
    async save({ viewing, payload }) {
      savedRecord = { viewingId: viewing.id, outcome: { dummy_offer: payload } };
      return savedRecord;
    },
  });

  try {
    const keysWithSecond = getPostViewingActions().map((a) => a.key);
    assert.deepEqual(keysWithSecond, ["feedback", "dummy_offer"]);
    const dummy = POST_VIEWING_ACTIONS.get("dummy_offer");
    const ctrl = dummy.render({ viewing: { id: 99 }, container: {}, lang: "en" });
    assert.equal(ctrl.validate(), null);
    assert.deepEqual(ctrl.getPayload(), { offer_amount: 4250000 });
  } finally {
    unregisterPostViewingAction("dummy_offer");
  }
  assert.deepEqual(getPostViewingActions().map((a) => a.key), ["feedback"]);
});

test("formatBubbleCountdown uses server_now offset and switches to awaiting feedback at scheduled time", () => {
  const baseNow = Date.UTC(2026, 5, 10, 10, 0, 0); // 2026-06-10T10:00:00Z
  const scheduled = new Date(baseNow + 90 * 60000).toISOString(); // +1h 30m

  // Zero drift -> in 1h 30m
  const resFuture = formatBubbleCountdown(scheduled, 0, "en", baseNow);
  assert.equal(resFuture.awaitingFeedback, false);
  assert.equal(resFuture.minutes, 90);
  assert.equal(resFuture.label, "in 1h 30m");

  // Arabic formatting
  const resFutureAr = formatBubbleCountdown(scheduled, 0, "ar", baseNow);
  assert.equal(resFutureAr.label, "بعد 1 س 30 د");

  // Local client clock behind by 2 hours, compensated by serverOffsetMs -> past due!
  const resDrift = formatBubbleCountdown(scheduled, 2 * 3600 * 1000, "en", baseNow);
  assert.equal(resDrift.awaitingFeedback, true);
  assert.equal(resDrift.minutes, 0);
  assert.equal(resDrift.label, "Write feedback");

  const resDriftAr = formatBubbleCountdown(scheduled, 2 * 3600 * 1000, "ar", baseNow);
  assert.equal(resDriftAr.label, "اكتب الملاحظات");

  // Unknown/empty timestamp never renders as 0
  const resMissing = formatBubbleCountdown(null, 0, "en", baseNow);
  assert.equal(resMissing.label, "—");
  assert.equal(resMissing.minutes, null);
});

test("Cairo date/time helpers reflect Africa/Cairo DST transitions cleanly", () => {
  // Winter in Cairo (UTC+2): 10:00Z -> 12:00 Cairo
  const winter = new Date("2026-01-15T10:00:00Z");
  assert.deepEqual(formatCairoDateAndTime(winter), { dateStr: "2026-01-15", timeStr: "12:00" });

  // Summer DST in Cairo (UTC+3): 10:00Z -> 13:00 Cairo
  const summer = new Date("2026-07-15T10:00:00Z");
  assert.deepEqual(formatCairoDateAndTime(summer), { dateStr: "2026-07-15", timeStr: "13:00" });

  // Today/Tomorrow rollover near midnight Cairo
  const nearMidnight = new Date("2026-07-15T20:30:00Z"); // 23:30 Cairo
  assert.deepEqual(cairoTodayAndTomorrow(nearMidnight), { today: "2026-07-15", tomorrow: "2026-07-16" });

  assert.equal(defaultViewingTime("2026-07-16", nearMidnight), "12:00");
});
