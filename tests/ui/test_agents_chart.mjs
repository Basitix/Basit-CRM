import test from "node:test";
import assert from "node:assert/strict";
import {
  classifyChartState,
  computeYAxis,
  formatBucketLabel,
  isIsolatedBesideBand,
  mergeUnavailableRuns,
  monotoneCubicPath,
  splitSeriesSegments,
} from "../../app/static/js/components/AgentTimelineChart.js";

test("monotoneCubicPath never overshoots below Y baseline (value 0)", () => {
  const baselineY = 200;
  const pts = [
    { x: 40, y: baselineY },
    { x: 140, y: 50 },
    { x: 240, y: baselineY },
    { x: 340, y: baselineY },
  ];
  const d = monotoneCubicPath(pts, baselineY);
  assert.ok(d.startsWith("M40,200"));
  assert.ok(!d.includes("NaN"));
  // Verify every Y coordinate in C commands is <= baselineY (200)
  const matches = [...d.matchAll(/(-?\d+(?:\.\d+)?),(-?\d+(?:\.\d+)?)/g)];
  assert.ok(matches.length >= 4);
  for (const m of matches) {
    const yVal = Number(m[2]);
    assert.ok(yVal <= baselineY, `Expected y (${yVal}) <= baselineY (${baselineY})`);
  }
});

test("splitSeriesSegments breaks on whatsapp_down and keeps scrape_failed continuous", () => {
  const buckets = [
    { start_at: "2026-11-10T08:00:00Z", end_at: "2026-11-10T09:00:00Z", status: "ok", incoming: 3, replies: 2 },
    { start_at: "2026-11-10T09:00:00Z", end_at: "2026-11-10T10:00:00Z", status: "whatsapp_down", incoming: null, replies: null },
    { start_at: "2026-11-10T10:00:00Z", end_at: "2026-11-10T11:00:00Z", status: "ok", incoming: 5, replies: 4 },
    { start_at: "2026-11-10T11:00:00Z", end_at: "2026-11-10T12:00:00Z", status: "ok", incoming: 2, replies: 1 },
  ];
  const scrapeBands = [
    { kind: "scrape_failed", start_at: "2026-11-10T10:30:00Z", end_at: "2026-11-10T11:30:00Z" },
  ];
  const res = splitSeriesSegments(buckets, scrapeBands, "incoming");
  assert.equal(res.isolatedPoints.length, 1);
  assert.equal(res.isolatedPoints[0].value, 3);
  assert.equal(res.segments.length, 1);
  assert.equal(res.segments[0].length, 2);

  // Short whatsapp_down band between two ok buckets also splits them
  const shortDown = [
    { kind: "whatsapp_down", start_at: "2026-11-10T10:40:00Z", end_at: "2026-11-10T11:20:00Z" },
  ];
  const resShort = splitSeriesSegments(buckets.slice(2), shortDown, "incoming");
  assert.equal(resShort.segments.length, 0);
  assert.equal(resShort.isolatedPoints.length, 2);
});

test("classifyChartState detects unavailable, empty, single, partial, and ready", () => {
  assert.equal(classifyChartState({ availability: "unavailable", graph: { buckets: [] } }), "unavailable");
  assert.equal(classifyChartState({ availability: "full", graph: { has_data: false, buckets: [], bands: [] } }), "empty");
  assert.equal(
    classifyChartState({
      availability: "full",
      graph: { has_data: true, buckets: [{ status: "ok", incoming: 4, replies: 1 }], bands: [] },
    }),
    "single",
  );
  assert.equal(
    classifyChartState({
      availability: "partial",
      graph: {
        has_data: true,
        buckets: [
          { status: "unavailable", incoming: null, replies: null },
          { status: "ok", incoming: 4, replies: 1 },
          { status: "ok", incoming: 2, replies: 2 },
        ],
        bands: [],
      },
    }),
    "partial",
  );
  assert.equal(
    classifyChartState({
      availability: "full",
      graph: {
        has_data: true,
        buckets: [
          { status: "ok", incoming: 1, replies: 1 },
          { status: "ok", incoming: 2, replies: 2 },
        ],
        bands: [],
      },
    }),
    "ready",
  );
});

test("mergeUnavailableRuns collapses contiguous unavailable buckets into single spans", () => {
  const buckets = [
    { start_at: "2026-01-01T00:00:00Z", end_at: "2026-02-01T00:00:00Z", status: "unavailable" },
    { start_at: "2026-02-01T00:00:00Z", end_at: "2026-03-01T00:00:00Z", status: "unavailable" },
    { start_at: "2026-03-01T00:00:00Z", end_at: "2026-04-01T00:00:00Z", status: "ok", incoming: 10, replies: 9 },
    { start_at: "2026-04-01T00:00:00Z", end_at: "2026-05-01T00:00:00Z", status: "unavailable" },
  ];
  const runs = mergeUnavailableRuns(buckets);
  assert.equal(runs.length, 2);
  assert.deepEqual(runs[0], {
    startIdx: 0,
    endIdx: 1,
    start_at: "2026-01-01T00:00:00Z",
    end_at: "2026-03-01T00:00:00Z",
  });
  assert.deepEqual(runs[1], {
    startIdx: 3,
    endIdx: 3,
    start_at: "2026-04-01T00:00:00Z",
    end_at: "2026-05-01T00:00:00Z",
  });
});

test("computeYAxis produces integer evenly spaced ticks for small and large values", () => {
  for (const raw of [0, 1, 2, 3, 4, 5, 7, 10, 15, 100, 3250]) {
    const { yMax, ticks } = computeYAxis(raw);
    assert.ok(yMax >= Math.max(2, raw));
    assert.ok(ticks.length >= 3);
    assert.equal(ticks[0], 0);
    assert.equal(ticks[ticks.length - 1], yMax);
    const step = ticks[1] - ticks[0];
    assert.ok(step > 0);
    for (let i = 0; i < ticks.length; i++) {
      assert.equal(Number.isInteger(ticks[i]), true, `Tick ${ticks[i]} for ${raw} must be integer`);
      if (i > 0) assert.equal(ticks[i] - ticks[i - 1], step, `Uneven tick step for ${raw}`);
    }
  }
});

test("formatBucketLabel localizes dates for Arabic and English across units", () => {
  const bMonth = { start_at: "2026-11-01T00:00:00+02:00", end_at: "2026-12-01T00:00:00+02:00", label: "Nov 2026" };
  const arMonth = formatBucketLabel(bMonth, "year", "ar", "month");
  const enMonth = formatBucketLabel(bMonth, "year", "en", "month");
  assert.ok(/[\u0600-\u06FF]/.test(arMonth), `Expected Arabic month in '${arMonth}'`);
  assert.ok(/[0-9]/.test(arMonth), `Expected Latin digits in '${arMonth}'`);
  assert.ok(/Nov/i.test(enMonth) && /2026/.test(enMonth), `Expected English month in '${enMonth}'`);

  const bDay = { start_at: "2026-11-15T00:00:00+02:00", end_at: "2026-11-16T00:00:00+02:00", label: "15 Nov" };
  const arDay = formatBucketLabel(bDay, "month", "ar", "day");
  const enDay = formatBucketLabel(bDay, "month", "en", "day");
  assert.ok(/[\u0600-\u06FF]/.test(arDay) && /15/.test(arDay), `Expected Arabic day label in '${arDay}'`);
  assert.ok(/15/.test(enDay) && /Nov/i.test(enDay), `Expected English day label in '${enDay}'`);

  const bHour = { start_at: "2026-11-22T09:00:00+02:00", end_at: "2026-11-22T10:00:00+02:00", label: "09:00" };
  assert.equal(formatBucketLabel(bHour, "today", "en", "hour"), "09:00");
  assert.ok(/09:00/.test(formatBucketLabel(bHour, "today", "ar", "hour")));
});

test("isIsolatedBesideBand identifies isolated buckets neighboring bands or unavailable spans", () => {
  const buckets = [
    { start_at: "2026-11-10T08:00:00Z", end_at: "2026-11-10T09:00:00Z", status: "unavailable" },
    { start_at: "2026-11-10T09:00:00Z", end_at: "2026-11-10T10:00:00Z", status: "ok", incoming: 3, replies: 2 },
    { start_at: "2026-11-10T10:00:00Z", end_at: "2026-11-10T11:00:00Z", status: "whatsapp_down" },
    { start_at: "2026-11-10T11:00:00Z", end_at: "2026-11-10T12:00:00Z", status: "ok", incoming: 4, replies: 4 },
    { start_at: "2026-11-10T12:00:00Z", end_at: "2026-11-10T13:00:00Z", status: "ok", incoming: 5, replies: 5 },
  ];
  assert.equal(isIsolatedBesideBand(1, buckets, []), true);
  assert.equal(isIsolatedBesideBand(3, buckets, []), true);
  assert.equal(isIsolatedBesideBand(4, buckets, []), false);

  const midBandBuckets = [
    { start_at: "2026-11-10T10:00:00Z", end_at: "2026-11-10T11:00:00Z", status: "ok", incoming: 5 },
    { start_at: "2026-11-10T11:00:00Z", end_at: "2026-11-10T12:00:00Z", status: "ok", incoming: 2 },
  ];
  const shortDown = [{ kind: "whatsapp_down", start_at: "2026-11-10T10:40:00Z", end_at: "2026-11-10T11:20:00Z" }];
  assert.equal(isIsolatedBesideBand(0, midBandBuckets, shortDown), true);
  assert.equal(isIsolatedBesideBand(1, midBandBuckets, shortDown), true);
});
