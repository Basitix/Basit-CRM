/**
 * Phase 5: "Assigned reach" (وصول العقارات المسندة) analytics chart, property breakdown,
 * and expandable paginated records list. Display-only.
 */
import { api, esc } from "../api.js";
import { translateText } from "../i18n.js";
import { positionFloatingMenu, registerFloatingMenu } from "../ui.js";
import { computeYAxis } from "./AgentTimelineChart.js?v=agents-v7";

const SVG_NS = "http://www.w3.org/2000/svg";

export const REACH_TOTAL_TOKEN = "var(--reach-total)";
export const REACH_SERIES_TOKENS = [
  "var(--reach-s1)",
  "var(--reach-s2)",
  "var(--reach-s3)",
  "var(--reach-s4)",
  "var(--reach-s5)",
  "var(--reach-s6)",
];

export function reachLocale(lang) {
  return lang === "ar" ? "ar-EG-u-nu-latn" : "en-US-u-nu-latn";
}

export function formatReachNumber(val, lang = "en") {
  if (val == null || Number.isNaN(Number(val))) return "—";
  try {
    return new Intl.NumberFormat(reachLocale(lang)).format(Number(val));
  } catch {
    return Number(val).toLocaleString("en-US");
  }
}

export function formatReachDate(isoDay, lang = "en", { includeYear = false } = {}) {
  if (!isoDay) return "—";
  const parts = String(isoDay).slice(0, 10).split("-").map(Number);
  if (parts.length !== 3 || parts.some(Number.isNaN)) return String(isoDay);
  const dt = new Date(Date.UTC(parts[0], parts[1] - 1, parts[2], 12, 0, 0));
  try {
    return new Intl.DateTimeFormat(reachLocale(lang), {
      timeZone: "UTC",
      day: "numeric",
      month: "short",
      ...(includeYear ? { year: "numeric" } : {}),
    }).format(dt);
  } catch {
    return String(isoDay);
  }
}

export function formatReachDateTime(isoStr, lang = "en") {
  if (!isoStr) return "—";
  const dt = new Date(isoStr);
  if (Number.isNaN(dt.getTime())) return String(isoStr);
  try {
    return new Intl.DateTimeFormat(reachLocale(lang), {
      timeZone: "Africa/Cairo",
      day: "numeric",
      month: "short",
      year: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    }).format(dt);
  } catch {
    return String(isoStr);
  }
}

/**
 * Build a strictly straight-line SVG path (`M` and `L` commands only — never spline curves).
 */
export function buildStraightLinePath(points) {
  if (!Array.isArray(points) || points.length === 0) return "";
  const segs = [];
  for (let i = 0; i < points.length; i += 1) {
    const p = points[i];
    const cmd = i === 0 ? "M" : "L";
    segs.push(`${cmd}${Number(p.x).toFixed(2)},${Number(p.y).toFixed(2)}`);
  }
  return segs.join(" ");
}

/**
 * Normalize API payload into chart lines: up to `maxSeries` (6) category lines plus the Total line.
 */
export function buildReachChartModel(payload = {}, maxSeries = 6) {
  const dates = Array.isArray(payload.dates) ? payload.dates : [];
  const rawSeries = Array.isArray(payload.series) ? payload.series : [];
  const capped = rawSeries.slice(0, Math.max(1, maxSeries));

  const lines = capped.map((s, idx) => ({
    key: `batch:${s.batch_id}`,
    batch_id: s.batch_id,
    name: s.name || `Batch #${s.batch_id}`,
    color: REACH_SERIES_TOKENS[idx % REACH_SERIES_TOKENS.length],
    isTotal: false,
    total_unique_clients: Number(s.total_unique_clients || 0),
    total_inquiries: Number(s.total_inquiries || 0),
    points: Array.isArray(s.points) ? s.points : [],
  }));

  const totalObj = payload.total || {};
  const totalLine = {
    key: "total",
    batch_id: null,
    name: "Total",
    color: REACH_TOTAL_TOKEN,
    isTotal: true,
    total_unique_clients: Number(totalObj.total_unique_clients || 0),
    total_inquiries: Number(totalObj.total_inquiries || 0),
    points: Array.isArray(totalObj.points) ? totalObj.points : [],
  };

  return {
    dates,
    lines,
    totalLine,
    allLines: [...lines, totalLine],
    hasData: totalLine.total_inquiries > 0,
  };
}

export function sortPropertyBreakdown(rows, col = "inquiries", dir = "desc") {
  const list = Array.isArray(rows) ? [...rows] : [];
  const mult = dir === "asc" ? 1 : -1;
  list.sort((a, b) => {
    let cmp = 0;
    if (col === "code") {
      cmp = String(a.code || "").localeCompare(String(b.code || ""), undefined, { numeric: true });
    } else if (col === "title_snapshot") {
      cmp = String(a.title_snapshot || "").localeCompare(String(b.title_snapshot || ""));
    } else if (col === "unique_clients") {
      cmp = Number(a.unique_clients || 0) - Number(b.unique_clients || 0);
    } else if (col === "first_contact") {
      cmp = String(a.first_contact || "").localeCompare(String(b.first_contact || ""));
    } else {
      cmp = Number(a.inquiries || 0) - Number(b.inquiries || 0);
    }
    if (cmp !== 0) return cmp * mult;
    return String(a.code || "").localeCompare(String(b.code || ""));
  });
  return list;
}

function svgEl(tag, attrs = {}) {
  const el = document.createElementNS(SVG_NS, tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v !== undefined && v !== null) el.setAttribute(k, String(v));
  }
  return el;
}

function renderReachSvgChart({ payload, lang, tr }) {
  const model = buildReachChartModel(payload, 6);
  const { dates, lines, totalLine, allLines, hasData } = model;

  const wrap = document.createElement("div");
  wrap.className = "ar-chart-wrap";

  if (!hasData) {
    const empty = document.createElement("div");
    empty.className = "ag-chart-state muted ar-empty";
    empty.textContent = tr("No assigned property inquiries in this selection.");
    wrap.appendChild(empty);
    return wrap;
  }

  // Legend (colors strictly match SVG line tokens)
  const legend = document.createElement("div");
  legend.className = "ag-chart-legend ar-legend";
  legend.dir = lang === "ar" ? "rtl" : "ltr";

  const makeLegendItem = (line) => {
    const item = document.createElement("span");
    item.className = `ag-legend-item ar-legend-item${line.isTotal ? " is-total" : ""}`;
    const swatch = document.createElement("i");
    swatch.className = `ar-legend-swatch${line.isTotal ? " is-total" : ""}`;
    swatch.style.setProperty("--series-color", line.color);
    swatch.setAttribute("aria-hidden", "true");
    const label = document.createElement("span");
    label.className = "ar-legend-name";
    label.textContent = line.isTotal ? tr("Total") : line.name;
    const count = document.createElement("bdi");
    count.className = "ag-legend-total ag-num";
    count.textContent = formatReachNumber(line.total_unique_clients, lang);
    item.append(swatch, label, count);
    return item;
  };

  legend.appendChild(makeLegendItem(totalLine));
  for (const line of lines) legend.appendChild(makeLegendItem(line));
  wrap.appendChild(legend);

  if (payload.series_capped) {
    const capNote = document.createElement("div");
    capNote.className = "ar-cap-note muted small";
    capNote.textContent = tr("Showing top 6 categories plus Total.");
    wrap.appendChild(capNote);
  }

  const mobileTip = document.createElement("div");
  mobileTip.className = "ag-chart-mobile-tip";
  mobileTip.dir = lang === "ar" ? "rtl" : "ltr";
  mobileTip.setAttribute("aria-live", "polite");
  mobileTip.hidden = true;
  wrap.appendChild(mobileTip);

  const canvas = document.createElement("div");
  canvas.className = "ag-chart-canvas ar-chart-canvas";
  canvas.setAttribute("dir", "ltr");
  wrap.appendChild(canvas);

  let rawMax = 0;
  for (const line of allLines) {
    for (const pt of line.points) {
      rawMax = Math.max(rawMax, Number(pt.unique_clients || 0));
    }
  }
  const { yMax, ticks: gridTicks } = computeYAxis(rawMax);

  const W = 760;
  const H = 256;
  const PAD_L = yMax >= 1000 ? 50 : 42;
  const PAD_R = 16;
  const PAD_T = 16;
  const PAD_B = 34;
  const PLOT_W = W - PAD_L - PAD_R;
  const PLOT_H = H - PAD_T - PAD_B;
  const BASE_Y = PAD_T + PLOT_H;
  const n = dates.length;
  const xAt = (i) => (n <= 1 ? PAD_L + PLOT_W / 2 : PAD_L + (i / (n - 1)) * PLOT_W);
  const yAt = (v) => BASE_Y - (Math.max(0, Number(v) || 0) / yMax) * PLOT_H;

  const svg = svgEl("svg", {
    viewBox: `0 0 ${W} ${H}`,
    class: "ag-chart-svg ar-chart-svg",
    role: "img",
    "aria-label": tr("Assigned reach"),
  });

  // Y grid & labels
  const gridGroup = svgEl("g", { class: "ag-grid" });
  for (const tv of gridTicks) {
    const yy = yAt(tv);
    gridGroup.appendChild(svgEl("line", { x1: PAD_L, y1: yy, x2: W - PAD_R, y2: yy, class: "ag-grid-line" }));
    const lbl = svgEl("text", { x: PAD_L - 8, y: yy + 4, "text-anchor": "end", class: "ag-axis-lbl ag-num" });
    lbl.textContent = formatReachNumber(tv, lang);
    gridGroup.appendChild(lbl);
  }
  svg.appendChild(gridGroup);

  const cursorLine = svgEl("line", {
    x1: PAD_L,
    y1: PAD_T,
    x2: PAD_L,
    y2: BASE_Y,
    class: "ag-cursor-line",
    visibility: "hidden",
    hidden: "true",
  });

  const tooltip = document.createElement("div");
  tooltip.className = "ag-chart-tooltip ar-tooltip";
  tooltip.dir = lang === "ar" ? "rtl" : "ltr";
  tooltip.hidden = true;

  const renderTooltipHtml = (idx) => {
    const dayStr = dates[idx];
    const dateLabel = formatReachDate(dayStr, lang, { includeYear: true });
    const tPt = totalLine.points[idx] || { unique_clients: 0, inquiries: 0 };
    const rows = [
      `<div class="ag-tip-time">${esc(dateLabel)}</div>`,
      `<div class="ag-tip-row ar-tip-row is-total">
        <i class="ar-tip-dot is-total" style="--series-color:${totalLine.color}"></i>
        <span>${esc(tr("Total"))}</span>
        <b class="ag-num">${esc(formatReachNumber(tPt.unique_clients, lang))} ${esc(tr("clients"))} · ${esc(formatReachNumber(tPt.inquiries, lang))} ${esc(tr("inquiries"))}</b>
      </div>`,
    ];
    for (const line of lines) {
      const pt = line.points[idx] || { unique_clients: 0, inquiries: 0 };
      rows.push(
        `<div class="ag-tip-row ar-tip-row">
          <i class="ar-tip-dot" style="--series-color:${line.color}"></i>
          <span class="ar-tip-name">${esc(line.name)}</span>
          <b class="ag-num">${esc(formatReachNumber(pt.unique_clients, lang))} · ${esc(formatReachNumber(pt.inquiries, lang))}</b>
        </div>`,
      );
    }
    return rows.join("");
  };

  const showIdx = (idx, { isTouch = false } = {}) => {
    if (idx < 0 || idx >= n) return;
    const cx = xAt(idx);
    cursorLine.setAttribute("x1", String(cx));
    cursorLine.setAttribute("x2", String(cx));
    cursorLine.removeAttribute("hidden");
    cursorLine.setAttribute("visibility", "visible");

    const html = renderTooltipHtml(idx);
    if (isTouch) {
      tooltip.hidden = true;
      mobileTip.innerHTML = html;
      mobileTip.hidden = false;
    } else {
      mobileTip.hidden = true;
      tooltip.innerHTML = html;
      tooltip.hidden = false;
      const pct = (cx / W) * 100;
      tooltip.style.setProperty("--tip-x", `${pct.toFixed(2)}%`);
      tooltip.classList.toggle("is-flip", pct > 58);
    }
  };

  const clearPointer = () => {
    cursorLine.setAttribute("visibility", "hidden");
    cursorLine.setAttribute("hidden", "true");
    tooltip.hidden = true;
    mobileTip.hidden = true;
  };

  // Straight line segments + visible data points for every series
  const seriesGroup = svgEl("g", { class: "ar-series" });
  const drawOrder = [...lines, totalLine]; // Total on top
  for (const line of drawOrder) {
    const coords = line.points.map((pt, i) => ({
      x: xAt(i),
      y: yAt(pt.unique_clients),
      pt,
      idx: i,
    }));

    if (coords.length >= 2) {
      const d = buildStraightLinePath(coords);
      seriesGroup.appendChild(
        svgEl("path", {
          d,
          fill: "none",
          stroke: line.color,
          "stroke-width": line.isTotal ? "2.6" : "2",
          ...(line.isTotal ? { "stroke-dasharray": "6 3" } : {}),
          "stroke-linecap": "round",
          "stroke-linejoin": "round",
          class: `ar-line${line.isTotal ? " is-total" : ""}`,
        }),
      );
    }

    const r = line.isTotal ? "3.8" : "3.2";
    for (const c of coords) {
      const labelDate = formatReachDate(dates[c.idx], lang, { includeYear: true });
      const titleText = `${labelDate} · ${line.isTotal ? tr("Total") : line.name}: ${formatReachNumber(c.pt.unique_clients, lang)} ${tr("clients")}, ${formatReachNumber(c.pt.inquiries, lang)} ${tr("inquiries")}`;
      const dot = svgEl("circle", {
        cx: c.x.toFixed(2),
        cy: c.y.toFixed(2),
        r,
        fill: line.color,
        stroke: "var(--bg-surface)",
        "stroke-width": "1.2",
        class: `ar-point${line.isTotal ? " is-total" : ""}`,
        tabindex: "0",
        "aria-label": titleText,
      });
      const tNode = svgEl("title");
      tNode.textContent = titleText;
      dot.appendChild(tNode);
      dot.addEventListener("pointerenter", () => showIdx(c.idx, { isTouch: false }));
      dot.addEventListener("focus", () => showIdx(c.idx, { isTouch: false }));
      dot.addEventListener("blur", clearPointer);
      seriesGroup.appendChild(dot);
    }
  }
  svg.appendChild(seriesGroup);

  // X-axis date labels (Western digits via -u-nu-latn)
  const xGroup = svgEl("g", { class: "ag-x-axis" });
  const maxLabels = lang === "ar" ? 6 : 7;
  const step = n <= maxLabels ? 1 : Math.ceil((n - 1) / (maxLabels - 1));
  const includeYear = dates.length > 0 && dates[0].slice(0, 4) !== dates[dates.length - 1].slice(0, 4);
  for (let i = 0; i < n; i += step) {
    const xx = xAt(i);
    const anchor = i === 0 ? "start" : (xx >= W - PAD_R - 24 ? "end" : "middle");
    const lbl = svgEl("text", { x: xx, y: H - 10, "text-anchor": anchor, class: "ag-axis-lbl ag-num" });
    lbl.textContent = formatReachDate(dates[i], lang, { includeYear });
    xGroup.appendChild(lbl);
  }
  svg.appendChild(xGroup);
  svg.appendChild(cursorLine);

  // Pointer scrubbing hit area
  const hitRect = svgEl("rect", {
    x: PAD_L,
    y: PAD_T,
    width: PLOT_W,
    height: PLOT_H,
    fill: "transparent",
    class: "ag-hit-rect",
  });
  const idxFromClientX = (clientX) => {
    const rect = svg.getBoundingClientRect();
    if (!rect.width || n <= 1) return 0;
    const svgX = ((clientX - rect.left) / rect.width) * W;
    const clamped = Math.max(PAD_L, Math.min(W - PAD_R, svgX));
    return Math.round(((clamped - PAD_L) / PLOT_W) * (n - 1));
  };
  hitRect.addEventListener("pointermove", (ev) => {
    showIdx(idxFromClientX(ev.clientX), { isTouch: ev.pointerType === "touch" });
  });
  hitRect.addEventListener("pointerdown", (ev) => {
    showIdx(idxFromClientX(ev.clientX), { isTouch: ev.pointerType === "touch" });
  });
  hitRect.addEventListener("pointerleave", clearPointer);
  svg.appendChild(hitRect);

  canvas.append(svg, tooltip);
  return wrap;
}

export function mountAssignedReachSection(
  host,
  {
    ctx,
    agentCode = "",
    getRangeParams = () => ({ range: "month" }),
    agentsList = [],
    lang = "en",
  } = {},
) {
  if (!host) return { reload: () => {}, setAgentsList: () => {}, destroy: () => {} };
  const tr = (s) => translateText(s, lang);
  const isOverview = !agentCode;

  let scope = "time"; // "time" | "category"
  let selectedAgent = agentCode || "";
  let selectedBatchIds = new Set(); // empty = "All"
  let sortCol = "inquiries";
  let sortDir = "desc";
  let recordsExpanded = false;
  let recordsPage = 1;
  const recordsPerPage = 20;
  let reqSeq = 0;
  let latestPayload = null;
  let currentAgentsList = Array.isArray(agentsList) ? agentsList : [];
  let destroyed = false;
  let closeCatMenu = null;

  host.innerHTML = `<section class="card ar-section" aria-label="${esc(tr("Assigned reach"))}">
    <div class="ag-graph-loader" role="progressbar" aria-label="${esc(tr("Loading…"))}" aria-hidden="true">
      <span class="ag-corner-bar is-tl"></span>
      <span class="ag-corner-bar is-tr"></span>
      <span class="ag-corner-bar is-br"></span>
      <span class="ag-corner-bar is-bl"></span>
      <span class="ag-loader-top"></span>
    </div>
    <div class="ar-head">
      <div class="ar-title-group">
        <h3 class="ar-title">${esc(tr("Assigned reach"))}</h3>
        <div class="ar-summary-pills" id="ar-summary-pills"></div>
      </div>
      <div class="ar-controls">
        <div class="ar-scope-seg" role="group" aria-label="${esc(tr("Chart scope"))}">
          <button type="button" class="btn small ar-scope-btn is-active" data-scope="time" aria-pressed="true">${esc(tr("By time"))}</button>
          <button type="button" class="btn small ar-scope-btn" data-scope="category" aria-pressed="false">${esc(tr("By category"))}</button>
        </div>
        <button type="button" class="btn small ar-cat-trigger" id="ar-cat-trigger" hidden></button>
        <select class="input small ar-agent-select" id="ar-agent-select" aria-label="${esc(tr("Filter by agent"))}" hidden></select>
        <button type="button" class="btn small ar-csv-btn" id="ar-csv-btn" hidden>${esc(tr("Export CSV"))}</button>
      </div>
    </div>
    <div class="ar-body">
      <div class="ar-chart-host" id="ar-chart-host"></div>
      <div class="ar-breakdown-host" id="ar-breakdown-host"></div>
      <div class="ar-records-host" id="ar-records-host"></div>
    </div>
  </section>`;

  const sectionEl = host.querySelector(".ar-section");
  const loaderEl = host.querySelector(".ag-graph-loader");
  const summaryHost = host.querySelector("#ar-summary-pills");
  const chartHost = host.querySelector("#ar-chart-host");
  const breakdownHost = host.querySelector("#ar-breakdown-host");
  const recordsHost = host.querySelector("#ar-records-host");
  const catBtn = host.querySelector("#ar-cat-trigger");
  const agentSel = host.querySelector("#ar-agent-select");
  const csvBtn = host.querySelector("#ar-csv-btn");
  const scopeBtns = [...host.querySelectorAll(".ar-scope-btn")];

  const syncAgentSelectOptions = () => {
    if (!agentSel || !isOverview) return;
    const canViewAll = Boolean(latestPayload?.can_view_all);
    agentSel.hidden = !canViewAll || currentAgentsList.length === 0;
    if (agentSel.hidden) return;
    const curVal = selectedAgent;
    agentSel.innerHTML = `<option value="">${esc(tr("All agents"))}</option>`
      + currentAgentsList
        .map((a) => `<option value="${esc(a.code)}">${esc(a.name)}${a.code ? ` (${esc(a.code)})` : ""}</option>`)
        .join("");
    agentSel.value = curVal;
  };

  const syncCatTriggerLabel = () => {
    if (!catBtn) return;
    catBtn.hidden = scope !== "category";
    if (scope !== "category") return;
    const cats = Array.isArray(latestPayload?.categories) ? latestPayload.categories : [];
    if (selectedBatchIds.size === 0) {
      catBtn.textContent = `${tr("Categories")}: ${tr("All")}`;
    } else if (selectedBatchIds.size === 1) {
      const onlyId = [...selectedBatchIds][0];
      const match = cats.find((c) => Number(c.id) === Number(onlyId));
      catBtn.textContent = match ? match.name : `${tr("Categories")}: 1`;
    } else {
      catBtn.textContent = `${tr("Categories")}: ${formatReachNumber(selectedBatchIds.size, lang)}`;
    }
  };

  const buildQueryParams = ({ forCsv = false } = {}) => {
    const qs = new URLSearchParams();
    qs.set("scope", scope);
    qs.set("bucket", "day");
    if (selectedAgent) qs.set("agent_id", selectedAgent);

    if (scope === "time") {
      const rp = getRangeParams() || {};
      if (rp.start) qs.set("from", rp.start);
      if (rp.end) qs.set("to", rp.end);
      if (rp.range && !rp.start && !rp.end) qs.set("range", rp.range);
    }

    if (selectedBatchIds.size > 0) {
      for (const bid of selectedBatchIds) qs.append("batch_ids[]", String(bid));
    } else {
      qs.set("batch_ids", "all");
    }

    if (forCsv) {
      qs.set("format", "csv");
    } else {
      qs.set("page", String(recordsPage));
      qs.set("per_page", String(recordsPerPage));
    }
    return qs;
  };

  const renderSummary = (data) => {
    if (!summaryHost) return;
    const totalClients = data?.total?.total_unique_clients ?? 0;
    const totalInq = data?.total?.total_inquiries ?? 0;
    const fromLabel = data?.from ? formatReachDate(data.from, lang, { includeYear: true }) : "";
    const toLabel = data?.to ? formatReachDate(data.to, lang, { includeYear: true }) : "";
    const windowHtml = fromLabel && toLabel
      ? `<span class="ar-pill ar-pill-range muted"><bdi class="ag-num">${esc(fromLabel)}</bdi> – <bdi class="ag-num">${esc(toLabel)}</bdi></span>`
      : "";
    summaryHost.innerHTML = `
      <span class="ar-pill"><span class="muted">${esc(tr("Unique clients"))}:</span> <strong class="ag-num">${esc(formatReachNumber(totalClients, lang))}</strong></span>
      <span class="ar-pill"><span class="muted">${esc(tr("Inquiries"))}:</span> <strong class="ag-num">${esc(formatReachNumber(totalInq, lang))}</strong></span>
      ${windowHtml}
    `;
  };

  const renderBreakdown = (data) => {
    if (!breakdownHost) return;
    const rows = sortPropertyBreakdown(data?.by_property || [], sortCol, sortDir);
    if (!rows.length) {
      breakdownHost.innerHTML = "";
      return;
    }

    const cols = [
      { key: "code", label: tr("Code"), numeric: false },
      { key: "title_snapshot", label: tr("Property"), numeric: false },
      { key: "unique_clients", label: tr("Unique clients"), numeric: true },
      { key: "inquiries", label: tr("Inquiries"), numeric: true },
      { key: "first_contact", label: tr("First contact"), numeric: true },
    ];

    const thHtml = cols
      .map((c) => {
        const active = sortCol === c.key;
        const arrow = active ? (sortDir === "asc" ? " ▲" : " ▼") : "";
        return `<th class="${c.numeric ? "num" : ""}">
          <button type="button" class="ar-sort-btn${active ? " is-active" : ""}" data-sort="${esc(c.key)}" aria-sort="${active ? (sortDir === "asc" ? "ascending" : "descending") : "none"}">
            ${esc(c.label)}<span class="ar-sort-arrow" aria-hidden="true">${arrow}</span>
          </button>
        </th>`;
      })
      .join("");

    const trHtml = rows
      .map(
        (r) => `<tr>
          <td><bdi dir="ltr" class="code ar-code">${esc(r.code || "—")}</bdi></td>
          <td class="ar-prop-title">${esc(r.title_snapshot || tr("Untitled"))}</td>
          <td class="num ag-num">${esc(formatReachNumber(r.unique_clients, lang))}</td>
          <td class="num ag-num">${esc(formatReachNumber(r.inquiries, lang))}</td>
          <td class="num ag-num">${esc(formatReachDateTime(r.first_contact, lang))}</td>
        </tr>`,
      )
      .join("");

    breakdownHost.innerHTML = `<div class="ar-sub-block">
      <div class="ar-sub-head">
        <h4>${esc(tr("Breakdown by property"))}</h4>
      </div>
      <div class="ar-table-scroll">
        <table class="ar-table" aria-label="${esc(tr("Breakdown by property"))}">
          <thead><tr>${thHtml}</tr></thead>
          <tbody>${trHtml}</tbody>
        </table>
      </div>
    </div>`;

    breakdownHost.querySelectorAll(".ar-sort-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const nextCol = btn.dataset.sort;
        if (sortCol === nextCol) {
          sortDir = sortDir === "desc" ? "asc" : "desc";
        } else {
          sortCol = nextCol;
          sortDir = nextCol === "code" || nextCol === "title_snapshot" ? "asc" : "desc";
        }
        renderBreakdown(latestPayload);
      });
    });
  };

  const renderRecords = (data) => {
    if (!recordsHost) return;
    const recBox = data?.records || { items: [], page: 1, per_page: recordsPerPage, total: 0, total_pages: 1 };
    const total = Number(recBox.total || 0);
    if (total === 0) {
      recordsHost.innerHTML = "";
      return;
    }

    const items = Array.isArray(recBox.items) ? recBox.items : [];
    const showAgentCol = isOverview;
    const toggleLabel = recordsExpanded
      ? `${tr("Hide records")} (${formatReachNumber(total, lang)})`
      : `${tr("Show records")} (${formatReachNumber(total, lang)})`;

    let bodyHtml = "";
    if (recordsExpanded) {
      const rowsHtml = items
        .map(
          (r) => `<tr>
            <td>
              <div class="ar-client-name">${esc(r.client_name || "—")}</div>
              ${r.client_phone ? `<div class="ar-client-phone muted small"><bdi dir="ltr" class="ag-num">${esc(r.client_phone)}</bdi></div>` : ""}
            </td>
            <td>
              <bdi dir="ltr" class="code ar-code">${esc(r.property_code || "—")}</bdi>
              ${r.property_title ? `<div class="ar-prop-sub muted small">${esc(r.property_title)}</div>` : ""}
            </td>
            <td><span class="ar-cat-chip">${esc(r.category || "—")}</span></td>
            ${showAgentCol ? `<td>${esc(r.agent_name || "—")}${r.agent_code ? ` <bdi dir="ltr" class="code muted small">${esc(r.agent_code)}</bdi>` : ""}</td>` : ""}
            <td class="num ag-num">${esc(formatReachDateTime(r.occurred_at, lang))}</td>
          </tr>`,
        )
        .join("");

      const pagerHtml = recBox.total_pages > 1
        ? `<div class="ar-pager">
            <button type="button" class="btn small" id="ar-prev-page" ${recBox.page <= 1 ? "disabled" : ""}>${esc(tr("Previous"))}</button>
            <span class="muted small ag-num">${esc(formatReachNumber(recBox.page, lang))} / ${esc(formatReachNumber(recBox.total_pages, lang))}</span>
            <button type="button" class="btn small" id="ar-next-page" ${recBox.page >= recBox.total_pages ? "disabled" : ""}>${esc(tr("Next"))}</button>
          </div>`
        : "";

      bodyHtml = `<div class="ar-table-scroll">
        <table class="ar-table ar-records-table" aria-label="${esc(tr("Reach records"))}">
          <thead>
            <tr>
              <th>${esc(tr("Client"))}</th>
              <th>${esc(tr("Property"))}</th>
              <th>${esc(tr("Category"))}</th>
              ${showAgentCol ? `<th>${esc(tr("Agent"))}</th>` : ""}
              <th class="num">${esc(tr("Time"))}</th>
            </tr>
          </thead>
          <tbody>${rowsHtml}</tbody>
        </table>
      </div>${pagerHtml}`;
    }

    recordsHost.innerHTML = `<div class="ar-sub-block ar-records-block">
      <div class="ar-sub-head">
        <button type="button" class="btn small ar-records-toggle" id="ar-records-toggle" aria-expanded="${recordsExpanded ? "true" : "false"}">${esc(toggleLabel)}</button>
      </div>
      ${bodyHtml}
    </div>`;

    recordsHost.querySelector("#ar-records-toggle")?.addEventListener("click", () => {
      recordsExpanded = !recordsExpanded;
      renderRecords(latestPayload);
    });
    recordsHost.querySelector("#ar-prev-page")?.addEventListener("click", () => {
      if (recordsPage > 1) {
        recordsPage -= 1;
        fetchAndPaint();
      }
    });
    recordsHost.querySelector("#ar-next-page")?.addEventListener("click", () => {
      if (recordsPage < (latestPayload?.records?.total_pages || 1)) {
        recordsPage += 1;
        fetchAndPaint();
      }
    });
  };

  const paint = (data) => {
    latestPayload = data;
    if (csvBtn) csvBtn.hidden = !data?.can_export_csv;
    syncAgentSelectOptions();
    syncCatTriggerLabel();
    renderSummary(data);
    if (chartHost) {
      chartHost.replaceChildren(renderReachSvgChart({ payload: data, lang, tr }));
    }
    renderBreakdown(data);
    renderRecords(data);
  };

  const fetchAndPaint = async () => {
    if (destroyed || !host.isConnected) return;
    const mySeq = ++reqSeq;
    sectionEl?.classList.add("is-loading");
    loaderEl?.setAttribute("aria-hidden", "false");
    if (!latestPayload && chartHost) {
      chartHost.innerHTML = `<div class="ag-chart-state muted">${esc(tr("Loading…"))}</div>`;
    }
    try {
      const qs = buildQueryParams({ forCsv: false });
      const data = await api(`/assignments/reach?${qs.toString()}`);
      if (destroyed || mySeq !== reqSeq || !host.isConnected) return;
      paint(data);
    } catch (err) {
      if (destroyed || mySeq !== reqSeq || !host.isConnected) return;
      if (chartHost) {
        chartHost.innerHTML = `<div class="ag-chart-state muted">${esc(tr("Could not load assigned reach."))}</div>`;
      }
      ctx?.fail?.(err);
    } finally {
      if (!destroyed && mySeq === reqSeq && host.isConnected) {
        sectionEl?.classList.remove("is-loading");
        loaderEl?.setAttribute("aria-hidden", "true");
      }
    }
  };

  // Scope segmented buttons ("By time" vs "By category")
  scopeBtns.forEach((btn) => {
    btn.addEventListener("click", () => {
      const next = btn.dataset.scope;
      if (!next || next === scope) return;
      scope = next;
      recordsPage = 1;
      scopeBtns.forEach((b) => {
        const active = b.dataset.scope === scope;
        b.classList.toggle("is-active", active);
        b.setAttribute("aria-pressed", active ? "true" : "false");
      });
      if (scope === "time") {
        closeCatMenu?.();
      }
      syncCatTriggerLabel();
      fetchAndPaint();
    });
  });

  // Category multi-select dropdown ("By category" scope)
  catBtn?.addEventListener("click", (ev) => {
    ev.stopPropagation();
    if (closeCatMenu) {
      closeCatMenu();
      return;
    }
    const cats = Array.isArray(latestPayload?.categories) ? latestPayload.categories : [];
    const menu = document.createElement("div");
    menu.className = "mm-floating-menu mm-ms-dd-menu ar-cat-menu";
    menu.setAttribute("role", "listbox");
    menu.setAttribute("aria-multiselectable", "true");

    const buildMenuRows = () => {
      const isAll = selectedBatchIds.size === 0;
      const allRow = `<label class="mm-ms-opt${isAll ? " is-checked" : ""}">
        <input type="checkbox" value="all" ${isAll ? "checked" : ""}>
        <span>${esc(tr("All"))}</span>
      </label>`;
      const catRows = cats.length
        ? cats
            .map((c) => {
              const checked = selectedBatchIds.has(Number(c.id));
              return `<label class="mm-ms-opt${checked ? " is-checked" : ""}">
                <input type="checkbox" value="${esc(String(c.id))}" ${checked ? "checked" : ""}>
                <span>${esc(c.name)}</span>
              </label>`;
            })
            .join("")
        : `<div class="muted small" style="padding:8px 10px">${esc(tr("No assignment categories yet."))}</div>`;
      menu.innerHTML = allRow + catRows;

      menu.querySelectorAll('input[type="checkbox"]').forEach((cb) => {
        cb.addEventListener("change", () => {
          if (cb.value === "all") {
            selectedBatchIds.clear();
          } else {
            const id = Number(cb.value);
            if (cb.checked) selectedBatchIds.add(id);
            else selectedBatchIds.delete(id);
          }
          recordsPage = 1;
          syncCatTriggerLabel();
          buildMenuRows();
          fetchAndPaint();
        });
      });
    };

    buildMenuRows();
    const cleanup = () => {
      menu.remove();
      document.removeEventListener("pointerdown", onDocDown, true);
      document.removeEventListener("keydown", onKey, true);
      if (closeCatMenu === cleanup) closeCatMenu = null;
    };
    const onDocDown = (e) => {
      if (!menu.contains(e.target) && !catBtn.contains(e.target)) cleanup();
    };
    const onKey = (e) => {
      if (e.key === "Escape") cleanup();
    };
    const unregister = registerFloatingMenu(cleanup);
    closeCatMenu = () => {
      unregister();
      cleanup();
    };
    positionFloatingMenu(catBtn, menu, { minWidth: 220, maxWidth: 320 });
    document.addEventListener("pointerdown", onDocDown, true);
    document.addEventListener("keydown", onKey, true);
  });

  // Agent filter (overview page, owner / properties.assign only)
  agentSel?.addEventListener("change", () => {
    selectedAgent = agentSel.value || "";
    selectedBatchIds.clear();
    recordsPage = 1;
    syncCatTriggerLabel();
    fetchAndPaint();
  });

  // CSV export (owner / properties.assign only)
  csvBtn?.addEventListener("click", () => {
    const qs = buildQueryParams({ forCsv: true });
    const a = document.createElement("a");
    a.href = `/api/assignments/reach?${qs.toString()}`;
    a.download = "assigned-reach.csv";
    document.body.appendChild(a);
    a.click();
    a.remove();
  });

  // Initial load
  fetchAndPaint();

  return {
    reload() {
      if (scope === "time") {
        recordsPage = 1;
        fetchAndPaint();
      }
    },
    setAgentsList(list) {
      currentAgentsList = Array.isArray(list) ? list : [];
      syncAgentSelectOptions();
    },
    destroy() {
      destroyed = true;
      closeCatMenu?.();
    },
  };
}
