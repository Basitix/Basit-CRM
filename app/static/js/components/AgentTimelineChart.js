/**
 * Zero-dependency SVG monotone-cubic timeline chart for Agent analytics.
 * Uses Fritsch-Carlson monotone cubic Hermite interpolation (never overshoots below 0).
 * Chart canvas stays LTR even inside RTL pages; legend follows page direction.
 */
import { translateText } from "../i18n.js";

const SVG_NS = "http://www.w3.org/2000/svg";

export function monotoneCubicPath(points, yBaseline = null) {
  if (!Array.isArray(points) || points.length === 0) return "";
  const fmt = (n) => Number(n.toFixed(2));
  if (points.length === 1) {
    return `M${fmt(points[0].x)},${fmt(points[0].y)}`;
  }
  const n = points.length;
  const dx = new Array(n - 1);
  const dy = new Array(n - 1);
  const slopes = new Array(n - 1);

  for (let i = 0; i < n - 1; i++) {
    dx[i] = Math.max(1e-6, points[i + 1].x - points[i].x);
    dy[i] = points[i + 1].y - points[i].y;
    slopes[i] = dy[i] / dx[i];
  }

  const m = new Array(n);
  m[0] = slopes[0];
  m[n - 1] = slopes[n - 2];
  for (let i = 1; i < n - 1; i++) {
    if (slopes[i - 1] * slopes[i] <= 0) {
      m[i] = 0;
    } else {
      m[i] = (slopes[i - 1] + slopes[i]) / 2;
    }
  }

  // Fritsch-Carlson monotonicity limiter
  for (let i = 0; i < n - 1; i++) {
    if (Math.abs(slopes[i]) < 1e-9) {
      m[i] = 0;
      m[i + 1] = 0;
    } else {
      const alpha = m[i] / slopes[i];
      const beta = m[i + 1] / slopes[i];
      const magSq = alpha * alpha + beta * beta;
      if (magSq > 9) {
        const tau = 3 / Math.sqrt(magSq);
        m[i] = tau * alpha * slopes[i];
        m[i + 1] = tau * beta * slopes[i];
      }
    }
  }

  let d = `M${fmt(points[0].x)},${fmt(points[0].y)}`;
  for (let i = 0; i < n - 1; i++) {
    const h = dx[i] / 3;
    const x1 = points[i].x + h;
    let y1 = points[i].y + h * m[i];
    const x2 = points[i + 1].x - h;
    let y2 = points[i + 1].y - h * m[i + 1];
    if (yBaseline != null) {
      y1 = Math.min(yBaseline, y1);
      y2 = Math.min(yBaseline, y2);
    }
    d += ` C${fmt(x1)},${fmt(y1)} ${fmt(x2)},${fmt(y2)} ${fmt(points[i + 1].x)},${fmt(points[i + 1].y)}`;
  }
  return d;
}

function hasDownBandBetween(bPrev, bNext, downBands) {
  if (!bPrev || !bNext || !downBands.length) return false;
  const tPrevMid = (Date.parse(bPrev.start_at) + Date.parse(bPrev.end_at)) / 2;
  const tNextMid = (Date.parse(bNext.start_at) + Date.parse(bNext.end_at)) / 2;
  for (const band of downBands) {
    const bs = Date.parse(band.start_at);
    const be = Date.parse(band.end_at);
    if (Number.isFinite(bs) && Number.isFinite(be) && be > tPrevMid && bs < tNextMid) {
      return true;
    }
  }
  return false;
}

export function splitSeriesSegments(buckets = [], bands = [], key = "incoming") {
  const downBands = (bands || []).filter((b) => b && b.kind === "whatsapp_down");
  const segments = [];
  const isolatedPoints = [];
  let current = [];
  let prevBucket = null;

  for (let idx = 0; idx < buckets.length; idx++) {
    const b = buckets[idx];
    const val = b && b.status === "ok" && b[key] != null ? Number(b[key]) : null;
    if (val == null || Number.isNaN(val)) {
      if (current.length === 1) isolatedPoints.push(current[0]);
      else if (current.length > 1) segments.push(current);
      current = [];
      prevBucket = null;
      continue;
    }
    if (prevBucket && hasDownBandBetween(prevBucket, b, downBands)) {
      if (current.length === 1) isolatedPoints.push(current[0]);
      else if (current.length > 1) segments.push(current);
      current = [];
    }
    current.push({ index: idx, value: val, bucket: b });
    prevBucket = b;
  }

  if (current.length === 1) isolatedPoints.push(current[0]);
  else if (current.length > 1) segments.push(current);

  return { segments, isolatedPoints };
}

export function classifyChartState({ graph, availability } = {}) {
  const effAvail = availability || graph?.availability || "full";
  if (effAvail === "unavailable") return "unavailable";
  const buckets = Array.isArray(graph?.buckets) ? graph.buckets : [];
  const nonNullCount = buckets.filter(
    (b) => b && b.status === "ok" && (b.incoming != null || b.replies != null || b.assigned_people != null || b.campaign_messages != null),
  ).length;
  const hasBands = Array.isArray(graph?.bands) && graph.bands.length > 0;
  if ((!graph?.has_data && !hasBands) || nonNullCount === 0) {
    return "empty";
  }
  if (nonNullCount === 1) return "single";
  if (effAvail === "partial" || buckets.some((b) => b.status === "unavailable" || b.status === "whatsapp_down")) {
    return "partial";
  }
  return "ready";
}

export function mergeUnavailableRuns(buckets = []) {
  const runs = [];
  let startIdx = -1;
  for (let i = 0; i < buckets.length; i++) {
    const isUnavail = buckets[i] && buckets[i].status === "unavailable";
    if (isUnavail) {
      if (startIdx === -1) startIdx = i;
    } else if (startIdx !== -1) {
      runs.push({
        startIdx,
        endIdx: i - 1,
        start_at: buckets[startIdx].start_at,
        end_at: buckets[i - 1].end_at,
      });
      startIdx = -1;
    }
  }
  if (startIdx !== -1) {
    runs.push({
      startIdx,
      endIdx: buckets.length - 1,
      start_at: buckets[startIdx].start_at,
      end_at: buckets[buckets.length - 1].end_at,
    });
  }
  return runs;
}

export function isIsolatedBesideBand(idx, buckets = [], bands = []) {
  if (!Array.isArray(buckets) || idx < 0 || idx >= buckets.length) return false;
  const downBands = (bands || []).filter((b) => b && b.kind === "whatsapp_down");
  const prev = buckets[idx - 1];
  const next = buckets[idx + 1];
  if (prev && (prev.status === "whatsapp_down" || prev.status === "unavailable")) return true;
  if (next && (next.status === "whatsapp_down" || next.status === "unavailable")) return true;
  if (prev && hasDownBandBetween(prev, buckets[idx], downBands)) return true;
  if (next && hasDownBandBetween(buckets[idx], next, downBands)) return true;
  return false;
}

export function computeYAxis(rawMax) {
  const v = Math.max(0, Math.ceil(Number(rawMax) || 0));
  if (v <= 2) return { yMax: 2, ticks: [0, 1, 2] };
  if (v === 3) return { yMax: 3, ticks: [0, 1, 2, 3] };
  if (v === 4) return { yMax: 4, ticks: [0, 1, 2, 3, 4] };
  if (v <= 6) return { yMax: 6, ticks: [0, 2, 4, 6] };
  if (v <= 8) return { yMax: 8, ticks: [0, 4, 8] };
  if (v <= 10) return { yMax: 10, ticks: [0, 5, 10] };

  const exp = Math.floor(Math.log10(v));
  const pow = 10 ** exp;
  const frac = v / pow;
  const choices = [1.2, 1.6, 2, 3, 4, 5, 6, 8, 10];
  const nice = choices.find((c) => frac <= c) || 10;
  const yMax = Math.ceil(nice * pow);
  return { yMax, ticks: [0, Math.round(yMax / 2), yMax] };
}

export function formatBucketLabel(bucket, range = "month", lang = "en", bucketUnit = "") {
  if (!bucket) return "";
  const unit = bucketUnit || (range === "today" ? "hour" : range === "year" ? "month" : range === "6months" ? "week" : "day");
  const locale = lang === "ar" ? "ar-EG-u-nu-latn" : "en-GB";
  const dt = new Date(bucket.start_at);
  if (Number.isNaN(dt.getTime())) return bucket.label || "";
  if (unit === "hour") {
    return new Intl.DateTimeFormat(locale, {
      timeZone: "Africa/Cairo",
      hour: "2-digit",
      minute: "2-digit",
      hour12: false,
    }).format(dt);
  }
  if (unit === "month") {
    return new Intl.DateTimeFormat(locale, {
      timeZone: "Africa/Cairo",
      month: "short",
      year: "numeric",
    }).format(dt);
  }
  return new Intl.DateTimeFormat(locale, {
    timeZone: "Africa/Cairo",
    day: "numeric",
    month: "short",
  }).format(dt);
}

function fmtCairoShort(isoStr, includeDate = false, lang = "en") {
  if (!isoStr) return "";
  const dt = new Date(isoStr);
  if (Number.isNaN(dt.getTime())) return isoStr;
  const locale = lang === "ar" ? "ar-EG-u-nu-latn" : "en-GB";
  const opts = includeDate
    ? { timeZone: "Africa/Cairo", month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", hour12: false }
    : { timeZone: "Africa/Cairo", hour: "2-digit", minute: "2-digit", hour12: false };
  return new Intl.DateTimeFormat(locale, opts).format(dt);
}

function formatBandLabel(band, range, lang, bucketUnit = "") {
  const tr = (s) => translateText(s, lang);
  const incDate = range !== "today" && bucketUnit !== "hour";
  const from = fmtCairoShort(band.start_at, incDate, lang);
  const to = band.ongoing ? tr("Ongoing") : fmtCairoShort(band.end_at, incDate, lang);
  const base = band.reason || (band.kind === "whatsapp_down" ? tr("WhatsApp disconnected") : tr("Scrape incomplete"));
  return `${base} ${from}–${to}`;
}

function svgEl(tag, attrs = {}) {
  const el = document.createElementNS(SVG_NS, tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v !== undefined && v !== null) el.setAttribute(k, String(v));
  }
  return el;
}

function escHtml(s) {
  return String(s ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

export function straightLinePath(points) {
  if (!Array.isArray(points) || points.length === 0) return "";
  return points
    .map((p, i) => `${i === 0 ? "M" : "L"}${Number(p.x).toFixed(2)},${Number(p.y).toFixed(2)}`)
    .join(" ");
}

export function createAgentTimelineChart({
  graph = {},
  range = "month",
  availability = "full",
  unavailableReason = "",
  animateDraw = true,
  lang = "en",
} = {}) {
  const tr = (s) => translateText(s, lang);
  const buckets = Array.isArray(graph.buckets) ? graph.buckets : [];
  const bands = Array.isArray(graph.bands) ? graph.bands : [];
  const bucketUnit = graph.bucket_unit || "";
  const stateKind = classifyChartState({ graph, availability });

  const assignedValOf = (b) => {
    if (!b || b.status !== "ok") return null;
    if (b.assigned_people != null) return Number(b.assigned_people);
    if (b.campaign_messages != null) return Number(b.campaign_messages);
    return null;
  };
  let incomingTotal = 0;
  let repliesTotal = 0;
  let campaignBucketSum = 0;
  let hasCampaignSeries = false;
  for (const b of buckets) {
    if (b && b.status === "ok") {
      if (b.incoming != null) incomingTotal += Number(b.incoming) || 0;
      if (b.replies != null) repliesTotal += Number(b.replies) || 0;
      const cv = assignedValOf(b);
      if (cv != null) {
        hasCampaignSeries = true;
        campaignBucketSum += cv || 0;
      }
    }
  }
  const campaignTotal = graph.assigned_people_total != null ? Number(graph.assigned_people_total) : campaignBucketSum;
  const campaignLabel = graph.selected_campaign_name
    ? String(graph.selected_campaign_name)
    : tr("Assigned property interactions");

  const wrap = document.createElement("div");
  wrap.className = "ag-chart-wrap";
  wrap.dataset.interacting = "0";
  let mouseInside = false;
  let draggingTouch = false;
  let dotFocused = false;
  const syncInteracting = () => {
    const next = mouseInside || draggingTouch || dotFocused ? "1" : "0";
    if (wrap.dataset.interacting === next) return;
    wrap.dataset.interacting = next;
    if (next === "0") {
      wrap.dispatchEvent(new CustomEvent("ag:chart-idle", { bubbles: true }));
    }
  };

  const legend = document.createElement("div");
  legend.className = "ag-chart-legend";
  legend.dir = lang === "ar" ? "rtl" : "ltr";
  const showTotals = stateKind !== "unavailable";
  const incTotalHtml = showTotals ? `<bdi class="ag-legend-total ag-num">${incomingTotal.toLocaleString("en-US")}</bdi>` : "";
  const repTotalHtml = showTotals ? `<bdi class="ag-legend-total ag-num">${repliesTotal.toLocaleString("en-US")}</bdi>` : "";
  const campTotalHtml = showTotals ? `<bdi class="ag-legend-total ag-num">${campaignTotal.toLocaleString("en-US")}</bdi>` : "";
  const campLegendItem = hasCampaignSeries
    ? `<span class="ag-legend-item"><i class="ag-legend-dot is-campaign" aria-hidden="true"></i><span>${escHtml(campaignLabel)}</span>${campTotalHtml}</span>`
    : "";
  legend.innerHTML = `
    <span class="ag-legend-item"><i class="ag-legend-dot is-incoming" aria-hidden="true"></i><span>${tr("Incoming")}</span>${incTotalHtml}</span>
    <span class="ag-legend-item"><i class="ag-legend-dot is-replies" aria-hidden="true"></i><span>${tr("Agent replies")}</span>${repTotalHtml}</span>
    ${campLegendItem}
    <span class="ag-legend-item"><i class="ag-legend-swatch is-nodata" aria-hidden="true"></i><span>${tr("No data")}</span></span>
  `;
  wrap.appendChild(legend);

  if (stateKind === "unavailable") {
    const msg = document.createElement("div");
    msg.className = "ag-chart-state muted";
    msg.textContent = tr(unavailableReason || "No tracking data available for this period.");
    wrap.appendChild(msg);
    return wrap;
  }
  if (stateKind === "empty") {
    const msg = document.createElement("div");
    msg.className = "ag-chart-state muted";
    msg.textContent = tr("No messages in this period.");
    wrap.appendChild(msg);
    return wrap;
  }

  const mobileTip = document.createElement("div");
  mobileTip.className = "ag-chart-mobile-tip";
  mobileTip.dir = lang === "ar" ? "rtl" : "ltr";
  mobileTip.setAttribute("aria-live", "polite");
  mobileTip.hidden = true;
  wrap.appendChild(mobileTip);

  const canvas = document.createElement("div");
  canvas.className = `ag-chart-canvas${animateDraw ? " is-initial-draw" : " is-range-fade"}`;
  canvas.setAttribute("dir", "ltr");
  wrap.appendChild(canvas);

  let rawMax = 0;
  for (const b of buckets) {
    if (b.status === "ok") {
      if (b.incoming != null) rawMax = Math.max(rawMax, Number(b.incoming));
      if (b.replies != null) rawMax = Math.max(rawMax, Number(b.replies));
      const cv = assignedValOf(b);
      if (cv != null) rawMax = Math.max(rawMax, cv);
    }
  }
  const { yMax, ticks: gridTicks } = computeYAxis(rawMax);

  const W = 760;
  const H = 250;
  const PAD_L = yMax >= 1000 ? 50 : 42;
  const PAD_R = 16;
  const PAD_T = 16;
  const PAD_B = 34;
  const PLOT_W = W - PAD_L - PAD_R;
  const PLOT_H = H - PAD_T - PAD_B;
  const BASE_Y = PAD_T + PLOT_H;

  const n = buckets.length;
  const xAt = (idx) => (n <= 1 ? PAD_L + PLOT_W / 2 : PAD_L + (idx / (n - 1)) * PLOT_W);
  const yAt = (val) => BASE_Y - (Math.max(0, val) / yMax) * PLOT_H;

  const uid = `ag_${Math.random().toString(36).slice(2, 9)}`;
  const svg = svgEl("svg", {
    viewBox: `0 0 ${W} ${H}`,
    class: "ag-chart-svg",
    role: "img",
    "aria-label": tr("Incoming messages and agent replies"),
  });

  const defs = svgEl("defs");
  defs.innerHTML = `
    <linearGradient id="${uid}_g_inc" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="var(--agent-chart-incoming)" stop-opacity="0.11"/>
      <stop offset="100%" stop-color="var(--agent-chart-incoming)" stop-opacity="0"/>
    </linearGradient>
    <linearGradient id="${uid}_g_rep" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="var(--agent-chart-replies)" stop-opacity="0.06"/>
      <stop offset="100%" stop-color="var(--agent-chart-replies)" stop-opacity="0"/>
    </linearGradient>
    <pattern id="${uid}_p_down" width="8" height="8" patternTransform="rotate(45)" patternUnits="userSpaceOnUse">
      <rect width="8" height="8" fill="var(--agent-chart-band-down)" fill-opacity="0.35"/>
      <line x1="0" y1="0" x2="0" y2="8" stroke="var(--agent-chart-band-down)" stroke-width="2.2"/>
    </pattern>
    <pattern id="${uid}_p_scrape" width="8" height="8" patternTransform="rotate(45)" patternUnits="userSpaceOnUse">
      <rect width="8" height="8" fill="var(--agent-chart-band-scrape)" fill-opacity="0.25"/>
      <line x1="0" y1="0" x2="0" y2="8" stroke="var(--agent-chart-band-scrape)" stroke-width="1.4"/>
    </pattern>
  `;
  svg.appendChild(defs);

  // Integer Y-axis gridlines
  const gridGroup = svgEl("g", { class: "ag-grid" });
  for (const tick of gridTicks) {
    const yy = yAt(tick);
    gridGroup.appendChild(svgEl("line", {
      x1: PAD_L,
      y1: yy,
      x2: W - PAD_R,
      y2: yy,
      class: tick === 0 ? "ag-grid-base" : "ag-grid-line",
    }));
    const lbl = svgEl("text", { x: PAD_L - 8, y: yy + 3.5, "text-anchor": "end", class: "ag-axis-lbl" });
    lbl.textContent = tick.toLocaleString("en-US");
    gridGroup.appendChild(lbl);
  }
  svg.appendChild(gridGroup);

  // Bands layer (merged contiguous unavailable runs + min 6px whatsapp_down / scrape_failed)
  const bandsGroup = svgEl("g", { class: "ag-bands" });
  const rangeStartMs = n ? Date.parse(buckets[0].start_at) : 0;
  const rangeEndMs = n ? Date.parse(buckets[n - 1].end_at) : 1;
  const spanMs = Math.max(1, rangeEndMs - rangeStartMs);
  const timeToX = (ms) => PAD_L + Math.max(0, Math.min(1, (ms - rangeStartMs) / spanMs)) * PLOT_W;

  const unavailRuns = mergeUnavailableRuns(buckets);
  const preTrackingEndIdx = unavailRuns.length && unavailRuns[0].startIdx === 0 ? unavailRuns[0].endIdx : -1;

  for (const run of unavailRuns) {
    const rawX1 = timeToX(Date.parse(run.start_at));
    const rawX2 = timeToX(Date.parse(run.end_at));
    const w = Math.max(6, rawX2 - rawX1);
    const x = Math.max(PAD_L, Math.min(rawX1, PAD_L + PLOT_W - w));
    const isPreTrack = run.startIdx === 0;
    const regionLabel = isPreTrack ? tr("Before tracking") : tr("No data");
    const rect = svgEl("rect", {
      x,
      y: PAD_T,
      width: w,
      height: PLOT_H,
      class: "ag-band-unavail",
    });
    const title = svgEl("title");
    title.textContent = regionLabel;
    rect.appendChild(title);
    bandsGroup.appendChild(rect);

    if (isPreTrack && w >= 84) {
      const preLbl = svgEl("text", {
        x: x + w / 2,
        y: PAD_T + PLOT_H / 2 + 4,
        "text-anchor": "middle",
        class: "ag-pretrack-lbl",
      });
      preLbl.textContent = regionLabel;
      bandsGroup.appendChild(preLbl);
    }
  }

  for (let i = 0; i < bands.length; i++) {
    const band = bands[i];
    const rawX1 = timeToX(Date.parse(band.start_at));
    const rawX2 = timeToX(Date.parse(band.end_at));
    const w = Math.max(6, rawX2 - rawX1);
    const x = Math.max(PAD_L, Math.min(rawX1, PAD_L + PLOT_W - w));
    const fill = band.kind === "whatsapp_down" ? `url(#${uid}_p_down)` : `url(#${uid}_p_scrape)`;
    const rect = svgEl("rect", {
      x,
      y: PAD_T,
      width: w,
      height: PLOT_H,
      fill,
      class: `ag-band ag-band-${band.kind}`,
      "data-band-idx": String(i),
    });
    const title = svgEl("title");
    title.textContent = formatBandLabel(band, range, lang);
    rect.appendChild(title);
    bandsGroup.appendChild(rect);
  }
  svg.appendChild(bandsGroup);

  // Interactive cursor line & markers (declared early so dot focus handlers can update them)
  const cursorLine = svgEl("line", { x1: PAD_L, y1: PAD_T, x2: PAD_L, y2: BASE_Y, class: "ag-cursor-line", hidden: "true", visibility: "hidden" });
  const incMarker = svgEl("circle", { r: "5", fill: "var(--agent-chart-incoming)", class: "ag-cursor-dot", hidden: "true", visibility: "hidden" });
  const repMarker = svgEl("circle", { r: "3.5", fill: "var(--agent-chart-replies)", "fill-opacity": "0.9", class: "ag-cursor-dot", hidden: "true", visibility: "hidden" });
  const campMarker = svgEl("circle", { r: "4.5", fill: "var(--agent-chart-campaign)", stroke: "var(--bg-surface)", "stroke-width": "1.2", class: "ag-cursor-dot", hidden: "true", visibility: "hidden" });

  // Desktop floating tooltip
  const tooltip = document.createElement("div");
  tooltip.className = "ag-chart-tooltip";
  tooltip.dir = lang === "ar" ? "rtl" : "ltr";
  tooltip.hidden = true;

  const showTooltipForIdx = (idx, { isTouch = false } = {}) => {
    const b = buckets[idx];
    if (!b) return;
    const cx = xAt(idx);
    cursorLine.setAttribute("x1", String(cx));
    cursorLine.setAttribute("x2", String(cx));
    cursorLine.setAttribute("visibility", "visible");
    cursorLine.removeAttribute("hidden");

    if (b.status === "ok" && b.incoming != null) {
      incMarker.setAttribute("cx", String(cx));
      incMarker.setAttribute("cy", String(yAt(b.incoming)));
      incMarker.setAttribute("visibility", "visible");
      incMarker.removeAttribute("hidden");
    } else {
      incMarker.setAttribute("visibility", "hidden");
      incMarker.setAttribute("hidden", "true");
    }
    if (b.status === "ok" && b.replies != null) {
      repMarker.setAttribute("cx", String(cx));
      repMarker.setAttribute("cy", String(yAt(b.replies)));
      repMarker.setAttribute("visibility", "visible");
      repMarker.removeAttribute("hidden");
    } else {
      repMarker.setAttribute("visibility", "hidden");
      repMarker.setAttribute("hidden", "true");
    }
    const campBucketVal = assignedValOf(b);
    if (hasCampaignSeries && campBucketVal != null) {
      campMarker.setAttribute("cx", String(cx));
      campMarker.setAttribute("cy", String(yAt(campBucketVal)));
      campMarker.setAttribute("visibility", "visible");
      campMarker.removeAttribute("hidden");
    } else {
      campMarker.setAttribute("visibility", "hidden");
      campMarker.setAttribute("hidden", "true");
    }

    const bMid = (Date.parse(b.start_at) + Date.parse(b.end_at)) / 2;
    const activeBand = bands.find((bd) => bMid >= Date.parse(bd.start_at) && bMid <= Date.parse(bd.end_at));

    const valInc = b.status === "ok" && b.incoming != null ? Number(b.incoming).toLocaleString("en-US") : "—";
    const valRep = b.status === "ok" && b.replies != null ? Number(b.replies).toLocaleString("en-US") : "—";
    const valCamp = campBucketVal != null ? Number(campBucketVal).toLocaleString("en-US") : "—";
    const campTipRow = hasCampaignSeries
      ? `<div class="ag-tip-row"><i class="ag-legend-dot is-campaign"></i><span>${escHtml(campaignLabel)}:</span><b class="ag-num"><bdi>${valCamp}</bdi></b></div>`
      : "";
    const bandLine = activeBand
      ? `<div class="ag-tip-band">${formatBandLabel(activeBand, range, lang, bucketUnit)}</div>`
      : (b.status === "unavailable"
          ? `<div class="ag-tip-band">${idx <= preTrackingEndIdx ? tr("Before tracking") : tr("No data")}</div>`
          : "");
    const timeLabel = formatBucketLabel(b, range, lang, bucketUnit);
    const html = `
      <div class="ag-tip-time">${timeLabel}</div>
      <div class="ag-tip-row"><i class="ag-legend-dot is-incoming"></i><span>${tr("Incoming")}:</span><b class="ag-num"><bdi>${valInc}</bdi></b></div>
      <div class="ag-tip-row"><i class="ag-legend-dot is-replies"></i><span>${tr("Agent replies")}:</span><b class="ag-num"><bdi>${valRep}</bdi></b></div>
      ${campTipRow}
      ${bandLine}
    `;

    if (isTouch) {
      tooltip.hidden = true;
      mobileTip.innerHTML = html;
      mobileTip.hidden = false;
    } else {
      mobileTip.hidden = true;
      tooltip.innerHTML = html;
      tooltip.hidden = false;
      const pct = (cx / W) * 100;
      tooltip.classList.toggle("is-flip", pct > 68);
      tooltip.style.setProperty("--tip-x", `${pct}%`);
    }
  };

  const clearPointer = () => {
    cursorLine.setAttribute("visibility", "hidden");
    cursorLine.setAttribute("hidden", "true");
    incMarker.setAttribute("visibility", "hidden");
    incMarker.setAttribute("hidden", "true");
    repMarker.setAttribute("visibility", "hidden");
    repMarker.setAttribute("hidden", "true");
    campMarker.setAttribute("visibility", "hidden");
    campMarker.setAttribute("hidden", "true");
    tooltip.hidden = true;
    mobileTip.hidden = true;
  };

  // Series paths (incoming base + thinner semi-transparent replies on top so overlaps stay distinct)
  const seriesGroup = svgEl("g", { class: "ag-series" });
  const drawSeries = (key, strokeVar, gradId, { strokeWidth, strokeOpacity, dotRadius, seriesTitle }) => {
    const { segments, isolatedPoints } = splitSeriesSegments(buckets, bands, key);
    for (const seg of segments) {
      const pts = seg.map((p) => ({ x: xAt(p.index), y: yAt(p.value) }));
      const lineD = monotoneCubicPath(pts, BASE_Y);
      const areaD = `${lineD} L${pts[pts.length - 1].x.toFixed(2)},${BASE_Y} L${pts[0].x.toFixed(2)},${BASE_Y} Z`;
      seriesGroup.appendChild(svgEl("path", { d: areaD, fill: `url(#${gradId})`, class: "ag-area" }));
      const linePath = svgEl("path", {
        d: lineD,
        fill: "none",
        stroke: strokeVar,
        "stroke-width": String(strokeWidth),
        "stroke-opacity": String(strokeOpacity),
        "stroke-linecap": "round",
        "stroke-linejoin": "round",
        class: `ag-line ag-line-${key}${animateDraw ? " is-draw-anim" : ""}`,
      });
      seriesGroup.appendChild(linePath);
    }
    for (const pt of isolatedPoints) {
      if (stateKind !== "single" && isIsolatedBesideBand(pt.index, buckets, bands)) {
        continue;
      }
      const bLbl = formatBucketLabel(pt.bucket, range, lang, bucketUnit);
      const dotTitleText = `${bLbl} · ${seriesTitle}: ${pt.value.toLocaleString("en-US")}`;
      const dot = svgEl("circle", {
        cx: xAt(pt.index),
        cy: yAt(pt.value),
        r: String(dotRadius),
        fill: strokeVar,
        "fill-opacity": String(strokeOpacity),
        class: "ag-single-dot",
        tabindex: "0",
        "data-bucket-idx": String(pt.index),
        "aria-label": dotTitleText,
      });
      const tNode = svgEl("title");
      tNode.textContent = dotTitleText;
      dot.appendChild(tNode);
      dot.addEventListener("pointerenter", () => showTooltipForIdx(pt.index, { isTouch: false }));
      dot.addEventListener("focus", () => {
        dotFocused = true;
        syncInteracting();
        showTooltipForIdx(pt.index, { isTouch: false });
      });
      dot.addEventListener("blur", () => {
        clearPointer();
        dotFocused = false;
        syncInteracting();
      });
      seriesGroup.appendChild(dot);
    }
  };
  drawSeries("incoming", "var(--agent-chart-incoming)", `${uid}_g_inc`, {
    strokeWidth: 2.6,
    strokeOpacity: 1,
    dotRadius: 5,
    seriesTitle: tr("Incoming"),
  });
  drawSeries("replies", "var(--agent-chart-replies)", `${uid}_g_rep`, {
    strokeWidth: 1.75,
    strokeOpacity: 0.78,
    dotRadius: 3.5,
    seriesTitle: tr("Agent replies"),
  });
  if (hasCampaignSeries) {
    const campKey = buckets.some((b) => b && b.assigned_people != null) ? "assigned_people" : "campaign_messages";
    const { segments: campSegs, isolatedPoints: campIso } = splitSeriesSegments(buckets, bands, campKey);
    for (const seg of campSegs) {
      const pts = seg.map((p) => ({ x: xAt(p.index), y: yAt(p.value) }));
      const lineD = straightLinePath(pts);
      seriesGroup.appendChild(svgEl("path", {
        d: lineD,
        fill: "none",
        stroke: "var(--agent-chart-campaign)",
        "stroke-width": "2.2",
        "stroke-linecap": "round",
        "stroke-linejoin": "round",
        class: `ag-line ag-line-campaign${animateDraw ? " is-draw-anim" : ""}`,
      }));
      for (const p of seg) {
        const bLbl = formatBucketLabel(p.bucket, range, lang, bucketUnit);
        const dotTitleText = `${bLbl} · ${campaignLabel}: ${p.value.toLocaleString("en-US")}`;
        const dot = svgEl("circle", {
          cx: xAt(p.index),
          cy: yAt(p.value),
          r: "3.2",
          fill: "var(--agent-chart-campaign)",
          stroke: "var(--bg-surface)",
          "stroke-width": "1.1",
          class: "ag-campaign-dot",
          tabindex: "0",
          "data-bucket-idx": String(p.index),
          "aria-label": dotTitleText,
        });
        const tNode = svgEl("title");
        tNode.textContent = dotTitleText;
        dot.appendChild(tNode);
        dot.addEventListener("pointerenter", () => showTooltipForIdx(p.index, { isTouch: false }));
        dot.addEventListener("focus", () => {
          dotFocused = true;
          syncInteracting();
          showTooltipForIdx(p.index, { isTouch: false });
        });
        dot.addEventListener("blur", () => {
          clearPointer();
          dotFocused = false;
          syncInteracting();
        });
        seriesGroup.appendChild(dot);
      }
    }
    for (const pt of campIso) {
      const bLbl = formatBucketLabel(pt.bucket, range, lang, bucketUnit);
      const dotTitleText = `${bLbl} · ${campaignLabel}: ${pt.value.toLocaleString("en-US")}`;
      const dot = svgEl("circle", {
        cx: xAt(pt.index),
        cy: yAt(pt.value),
        r: "4",
        fill: "var(--agent-chart-campaign)",
        stroke: "var(--bg-surface)",
        "stroke-width": "1.1",
        class: "ag-single-dot ag-campaign-dot",
        tabindex: "0",
        "data-bucket-idx": String(pt.index),
        "aria-label": dotTitleText,
      });
      const tNode = svgEl("title");
      tNode.textContent = dotTitleText;
      dot.appendChild(tNode);
      dot.addEventListener("pointerenter", () => showTooltipForIdx(pt.index, { isTouch: false }));
      dot.addEventListener("focus", () => {
        dotFocused = true;
        syncInteracting();
        showTooltipForIdx(pt.index, { isTouch: false });
      });
      dot.addEventListener("blur", () => {
        clearPointer();
        dotFocused = false;
        syncInteracting();
      });
      seriesGroup.appendChild(dot);
    }
  }
  svg.appendChild(seriesGroup);

  // Localized X axis labels (evenly spaced, edge-aligned)
  const xGroup = svgEl("g", { class: "ag-x-axis" });
  const maxLabels = lang === "ar" && (range === "year" || range === "6months" || (range === "custom" && (bucketUnit === "month" || bucketUnit === "week"))) ? 6 : 7;
  const step = n <= maxLabels ? 1 : Math.ceil((n - 1) / (maxLabels - 1));
  for (let i = 0; i < n; i += step) {
    const xx = xAt(i);
    const anchor = i === 0 ? "start" : (xx >= W - PAD_R - 24 ? "end" : "middle");
    const lbl = svgEl("text", { x: xx, y: H - 10, "text-anchor": anchor, class: "ag-axis-lbl" });
    lbl.textContent = formatBucketLabel(buckets[i], range, lang, bucketUnit);
    xGroup.appendChild(lbl);
  }
  svg.appendChild(xGroup);

  svg.append(cursorLine, incMarker, repMarker, campMarker);
  canvas.appendChild(svg);
  canvas.appendChild(tooltip);

  // Trigger initial draw stroke-dashoffset calculation once attached
  if (animateDraw) {
    requestAnimationFrame(() => {
      svg.querySelectorAll(".ag-line.is-draw-anim").forEach((path) => {
        try {
          const len = path.getTotalLength();
          path.style.setProperty("--ag-line-len", `${Math.ceil(len)}`);
          path.classList.add("is-drawing");
        } catch { /* fallback if getTotalLength unsupported */ }
      });
    });
  }

  const updatePointerAt = (clientX, { isTouch = false } = {}) => {
    if (!n) return;
    const rect = svg.getBoundingClientRect();
    if (!rect.width) return;
    const svgX = ((clientX - rect.left) / rect.width) * W;
    const ratio = Math.max(0, Math.min(1, (svgX - PAD_L) / PLOT_W));
    const idx = n === 1 ? 0 : Math.round(ratio * (n - 1));
    showTooltipForIdx(idx, { isTouch });
  };

  svg.addEventListener("pointerenter", (ev) => {
    if (ev.pointerType === "mouse") {
      mouseInside = true;
      syncInteracting();
    }
  });
  svg.addEventListener("pointerdown", (ev) => {
    if (ev.pointerType !== "mouse") {
      draggingTouch = true;
      syncInteracting();
      svg.setPointerCapture?.(ev.pointerId);
      updatePointerAt(ev.clientX, { isTouch: true });
    }
  });
  svg.addEventListener("pointermove", (ev) => {
    if (ev.pointerType === "mouse") {
      mouseInside = true;
      syncInteracting();
      updatePointerAt(ev.clientX, { isTouch: false });
    } else if (draggingTouch) {
      updatePointerAt(ev.clientX, { isTouch: true });
    }
  });
  svg.addEventListener("pointerup", () => {
    draggingTouch = false;
    syncInteracting();
  });
  svg.addEventListener("pointercancel", () => {
    draggingTouch = false;
    syncInteracting();
  });
  svg.addEventListener("pointerleave", (ev) => {
    if (ev.pointerType === "mouse") {
      mouseInside = false;
      clearPointer();
      syncInteracting();
    }
  });

  return wrap;
}
