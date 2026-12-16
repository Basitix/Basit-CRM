/**
 * Agents analytics section: Overview (`#agents`) and Agent Detail (`#agents/<code|?range=...>`).
 */
import { api, esc, fmtDate, has } from "./api.js";
import { getAgentsOverview, getAgentDetail } from "./dataLayer.js";
import { translateText } from "./i18n.js";
import { readRouteQueryMemory, saveRouteQueryMemory, syncRouteUrl } from "./routing.js";
import {
  createAvatar,
  createDataTable,
  createDataTableState,
  createIcon,
} from "./components/index.js";
import { createDateRangePicker } from "./components/DateRangePicker.js";
import { createAgentTimelineChart } from "./components/AgentTimelineChart.js?v=agents-v7";
import { renderAgentClientsAndViewingsSections } from "./clients.js";
import { useAssignProperties } from "./assignProperties.js";

// The four quick-range buttons; a custom Cairo date range comes from the shared DateRangePicker next to them.
const RANGE_OPTIONS = [
  ["week", "This week"],
  ["month", "This month"],
  ["6months", "Last 6 months"],
  ["year", "This year"],
];
const VALID_RANGES = new Set(["today", "week", "month", "6months", "year"]);
const ISO_DAY_RE = /^\d{4}-\d{2}-\d{2}$/;

// A range "token" is either a preset key or `custom:<start>:<end>`.
const baseRange = (token) => (String(token).startsWith("custom:") ? "custom" : token);
const makeCustomToken = (from, to) => `custom:${from}:${to}`;
function splitToken(token) {
  const t = String(token || "");
  if (!t.startsWith("custom:")) return { range: t };
  const [, start, end] = t.split(":");
  return { range: "custom", start, end };
}
function rangeQuery(token) {
  const r = splitToken(token);
  return r.range === "custom"
    ? `range=custom&start=${encodeURIComponent(r.start)}&end=${encodeURIComponent(r.end)}`
    : `range=${encodeURIComponent(r.range)}`;
}
const routeParamsFor = (token) => {
  const r = splitToken(token);
  return r.range === "custom" ? { range: "custom", start: r.start, end: r.end } : { range: r.range };
};
function tokenFromParams(params) {
  const range = (params.get("range") || "").toLowerCase();
  if (range === "custom") {
    const start = params.get("start") || "";
    const end = params.get("end") || "";
    if (ISO_DAY_RE.test(start) && ISO_DAY_RE.test(end)) return makeCustomToken(start, end);
    return "";
  }
  return range && VALID_RANGES.has(range) ? range : "";
}
const cairoTodayIsoDay = () => new Intl.DateTimeFormat("en-CA", { timeZone: "Africa/Cairo" }).format(new Date());
const LIVE_POLL_MS = 10000;
let stopActiveAgentsPoll = null;

function createAgentsLiveSync({ el, ctx, onPoll }) {
  stopActiveAgentsPoll?.();
  stopActiveAgentsPoll = null;

  const viewCtrl = new AbortController();
  let stopped = false;
  let timerId = null;
  let pollInFlight = false;
  let pollAbort = null;
  let pausedForManual = false;

  const clearTimer = () => {
    if (timerId != null) {
      clearTimeout(timerId);
      timerId = null;
    }
  };

  const cleanup = () => {
    if (stopped) return;
    stopped = true;
    clearTimer();
    pollAbort?.abort();
    pollAbort = null;
    viewCtrl.abort();
    if (stopActiveAgentsPoll === cleanup) stopActiveAgentsPoll = null;
  };

  const scheduleNext = () => {
    clearTimer();
    if (stopped || !el.isConnected) {
      cleanup();
      return;
    }
    if (!pausedForManual) {
      timerId = setTimeout(runPoll, LIVE_POLL_MS);
    }
  };

  const runPoll = async () => {
    clearTimer();
    if (stopped || !el.isConnected) {
      cleanup();
      return;
    }
    if (pausedForManual || pollInFlight || document.visibilityState === "hidden") {
      scheduleNext();
      return;
    }
    pollInFlight = true;
    const ac = new AbortController();
    pollAbort = ac;
    const onViewAbort = () => ac.abort();
    viewCtrl.signal.addEventListener("abort", onViewAbort, { once: true });
    try {
      await onPoll(ac.signal);
    } catch (err) {
      if (!stopped && err?.name !== "AbortError") {
        if (err?.status === 401 || err?.status === 403 || err?.code === "auth_required") {
          cleanup();
          ctx.fail(err);
          return;
        }
        // Ignore transient network/server errors silently during background polling
      }
    } finally {
      viewCtrl.signal.removeEventListener("abort", onViewAbort);
      if (pollAbort === ac) pollAbort = null;
      pollInFlight = false;
      if (!stopped && el.isConnected && !pausedForManual) {
        scheduleNext();
      }
    }
  };

  const triggerNow = () => {
    if (!stopped && el.isConnected && !pausedForManual && document.visibilityState === "visible") {
      runPoll();
    }
  };

  const beginManual = () => {
    pausedForManual = true;
    clearTimer();
    pollAbort?.abort();
    pollAbort = null;
  };

  const endManual = () => {
    pausedForManual = false;
    if (!stopped && el.isConnected) scheduleNext();
  };

  document.addEventListener(
    "visibilitychange",
    () => {
      if (document.visibilityState === "visible") triggerNow();
    },
    { signal: viewCtrl.signal },
  );
  window.addEventListener("online", () => triggerNow(), { signal: viewCtrl.signal });
  window.addEventListener("mm:data-mutated", () => triggerNow(), { signal: viewCtrl.signal });
  window.addEventListener("mm:before-route-leave", cleanup, { once: true, signal: viewCtrl.signal });

  stopActiveAgentsPoll = cleanup;
  scheduleNext();

  return { beginManual, endManual, cleanup, signal: viewCtrl.signal };
}

function parseAgentsParam(param = "", { useMemory = false } = {}) {
  const raw = String(param || "");
  const qIdx = raw.indexOf("?");
  const pathPart = qIdx === -1 ? raw : raw.slice(0, qIdx);
  const queryPart = qIdx === -1 ? "" : raw.slice(qIdx + 1);
  const agentCode = decodeURIComponent(pathPart.split("/").filter(Boolean)[0] || "");
  const params = new URLSearchParams(queryPart);
  const fromQuery = tokenFromParams(params);
  if (fromQuery) {
    return { agentCode, range: fromQuery, fromUrl: true, fromMemory: false };
  }
  if (useMemory) {
    const savedQs = readRouteQueryMemory("agents", agentCode)
      || (agentCode ? readRouteQueryMemory("agents", "") : "");
    if (savedQs) {
      const saved = tokenFromParams(new URLSearchParams(savedQs));
      if (saved) return { agentCode, range: saved, fromUrl: false, fromMemory: true };
    }
  }
  return { agentCode, range: "month", fromUrl: false, fromMemory: false };
}

function buildAgentsHash(agentCode, range) {
  const qs = `?${rangeQuery(range)}`;
  return agentCode ? `#agents/${encodeURIComponent(agentCode)}${qs}` : `#agents${qs}`;
}

function formatNum(v) {
  if (v == null || Number.isNaN(Number(v))) return "—";
  return Number(v).toLocaleString("en-US");
}

function formatNumHtml(v) {
  return `<bdi class="ag-num">${esc(formatNum(v))}</bdi>`;
}

function formatDurationText(seconds, lang) {
  if (seconds == null || Number.isNaN(Number(seconds))) return "—";
  const s = Math.max(0, Math.round(Number(seconds)));
  const isAr = lang === "ar";
  if (s < 60) return isAr ? `${formatNum(s)} ث` : `${formatNum(s)}s`;
  const mins = Math.floor(s / 60);
  const remS = s % 60;
  if (mins < 60) {
    if (isAr) return `${formatNum(mins)} د${remS ? ` ${formatNum(remS)} ث` : ""}`;
    return `${formatNum(mins)}m${remS ? ` ${formatNum(remS)}s` : ""}`;
  }
  const hrs = Math.floor(mins / 60);
  const remM = mins % 60;
  if (isAr) return `${formatNum(hrs)} س${remM ? ` ${formatNum(remM)} د` : ""}`;
  return `${formatNum(hrs)}h${remM ? ` ${formatNum(remM)}m` : ""}`;
}

function formatDurationHtml(seconds, lang) {
  if (seconds == null || Number.isNaN(Number(seconds))) {
    return `<span class="ag-dur"><bdi class="ag-num">—</bdi></span>`;
  }
  const s = Math.max(0, Math.round(Number(seconds)));
  const isAr = lang === "ar";
  const dir = isAr ? "rtl" : "ltr";
  const part = (n, unit) =>
    isAr
      ? `<bdi class="ag-num">${esc(formatNum(n))}</bdi> <bdi class="ag-unit">${esc(unit)}</bdi>`
      : `<bdi class="ag-num">${esc(formatNum(n))}</bdi><bdi class="ag-unit">${esc(unit)}</bdi>`;
  let parts;
  if (s < 60) {
    parts = [part(s, isAr ? "ث" : "s")];
  } else {
    const mins = Math.floor(s / 60);
    const remS = s % 60;
    if (mins < 60) {
      parts = [part(mins, isAr ? "د" : "m")];
      if (remS) parts.push(part(remS, isAr ? "ث" : "s"));
    } else {
      const hrs = Math.floor(mins / 60);
      const remM = mins % 60;
      parts = [part(hrs, isAr ? "س" : "h")];
      if (remM) parts.push(part(remM, isAr ? "د" : "m"));
    }
  }
  return `<span class="ag-dur" dir="${dir}">${parts.join(" ")}</span>`;
}

function formatAgentLabelHtml(name, code) {
  const safeName = `<bdi class="ag-agent-label-name">${esc(name || "")}</bdi>`;
  const safeCode = code ? `<bdi class="ag-agent-label-code code muted">${esc(code)}</bdi>` : "";
  return `<span class="ag-agent-label">${safeName}${safeCode}</span>`;
}

function formatPercentOnlyHtml(pct) {
  if (pct == null || Number.isNaN(Number(pct))) {
    return `<span class="ag-rr-val ag-rr-pct-only" dir="ltr"><bdi class="ag-rr-pct">—</bdi></span>`;
  }
  return `<span class="ag-rr-val ag-rr-pct-only" dir="ltr"><bdi class="ag-num">${esc(String(pct))}</bdi><bdi class="ag-unit">%</bdi></span>`;
}

function formatResponseRateTooltip(rr, lang) {
  if (!rr) return "";
  const tr = (s) => translateText(s, lang);
  if (rr.pct == null) {
    return rr.pending ? `${formatNum(rr.pending)} ${tr("pending")}` : "";
  }
  const ofWord = lang === "ar" ? "من" : "of";
  const base = `${formatNum(rr.answered)} ${ofWord} ${formatNum(rr.denominator)}`;
  return rr.pending ? `${base} · ${formatNum(rr.pending)} ${tr("pending")}` : base;
}

function formatResponseRateBarHtml(rr, lang) {
  const dir = lang === "ar" ? "rtl" : "ltr";
  const tip = formatResponseRateTooltip(rr, lang);
  if (!rr || rr.pct == null) {
    return `<span class="ag-rr-bar-cell is-empty"${tip ? ` data-tooltip="${esc(tip)}" title="${esc(tip)}"` : ""}><bdi class="ag-rr-pct">—</bdi></span>`;
  }
  const pctVal = Math.max(0, Math.min(100, Number(rr.pct)));
  const barW = 64;
  const fillW = Number(((pctVal / 100) * barW).toFixed(1));
  const fillX = lang === "ar" ? Number((barW - fillW).toFixed(1)) : 0;
  const tier = pctVal >= 85 ? "is-high" : (pctVal >= 65 ? "is-mid" : "is-low");
  return `<span class="ag-rr-bar-cell ${tier}" dir="${dir}" data-tooltip="${esc(tip)}" title="${esc(tip)}" tabindex="0" aria-label="${esc(`${rr.pct}% — ${tip}`)}">
    <span class="ag-pct ag-rr-pct" dir="ltr"><bdi class="ag-num">${esc(String(rr.pct))}</bdi><bdi class="ag-unit">%</bdi></span>
    <svg class="ag-rr-bar-svg" viewBox="0 0 ${barW} 6" aria-hidden="true">
      <rect class="ag-rr-bar-track" x="0" y="0" width="${barW}" height="6" rx="3"></rect>
      <rect class="ag-rr-bar-fill" x="${fillX}" y="0" width="${fillW}" height="6" rx="3"></rect>
    </svg>
  </span>`;
}

function formatSurveyRatingHtml(sr, lang) {
  const tr = (s) => translateText(s, lang);
  const isAr = lang === "ar";
  const dir = isAr ? "rtl" : "ltr";
  const count = Number(sr?.response_count ?? 0);
  const minResp = Number(sr?.min_responses ?? 5);
  if (!sr || sr.hidden_below_threshold || sr.avg_rating == null || count < minResp) {
    const sub = count > 0
      ? ` <span class="ag-rr-sub muted small">(<bdi class="ag-num">${esc(formatNum(count))}</bdi>/<bdi class="ag-num">${esc(formatNum(minResp))}</bdi>)</span>`
      : "";
    const tip = count > 0
      ? (isAr ? `أقل من ${minResp} تقييمات في آخر 90 يوماً (${count})` : `Under ${minResp} responses in last 90 days (${count})`)
      : tr("No data");
    return `<span class="ag-rr-val" dir="${dir}" title="${esc(tip)}"><bdi class="ag-rr-pct">—</bdi>${sub}</span>`;
  }
  const avgStr = Number(sr.avg_rating).toFixed(1);
  const countLabel = isAr ? "تقييم" : "responses";
  return `<span class="ag-rr-val" dir="${dir}"><span class="ag-pct ag-rr-pct" dir="ltr"><bdi class="ag-num">${esc(avgStr)}</bdi> <bdi class="ag-unit">★</bdi></span> <span class="ag-rr-sub muted small">(<bdi class="ag-num">${esc(formatNum(count))}</bdi> <bdi class="ag-unit">${esc(countLabel)}</bdi>)</span></span>`;
}

function formatSurveyRatingText(sr) {
  const count = Number(sr?.response_count ?? 0);
  const minResp = Number(sr?.min_responses ?? 5);
  if (!sr || sr.hidden_below_threshold || sr.avg_rating == null || count < minResp) return "—";
  return `${Number(sr.avg_rating).toFixed(1)} ★ (${count})`;
}

function formatResponseRateHtml(rr, lang) {
  const tr = (s) => translateText(s, lang);
  const isAr = lang === "ar";
  const dir = isAr ? "rtl" : "ltr";
  if (!rr || rr.pct == null) {
    const pend = rr?.pending
      ? ` <span class="ag-rr-sub muted small">(<bdi class="ag-num">${esc(formatNum(rr.pending))}</bdi> <bdi class="ag-unit">${esc(tr("pending"))}</bdi>)</span>`
      : "";
    return `<span class="ag-rr-val" dir="${dir}"><bdi class="ag-rr-pct">—</bdi>${pend}</span>`;
  }
  const pctHtml = `<span class="ag-pct ag-rr-pct" dir="ltr"><bdi class="ag-num">${esc(String(rr.pct))}</bdi><bdi class="ag-unit">%</bdi></span>`;
  const ofWord = isAr ? "من" : "of";
  const ratioHtml = `<bdi class="ag-num">${esc(formatNum(rr.answered))}</bdi> <bdi class="ag-unit">${ofWord}</bdi> <bdi class="ag-num">${esc(formatNum(rr.denominator))}</bdi>`;
  const pendHtml = rr.pending
    ? ` <span class="ag-rr-sep" aria-hidden="true">·</span> <bdi class="ag-num">${esc(formatNum(rr.pending))}</bdi> <bdi class="ag-unit">${esc(tr("pending"))}</bdi>`
    : "";
  return `<span class="ag-rr-val" dir="${dir}">${pctHtml} <span class="ag-rr-sub muted small">${ratioHtml}${pendHtml}</span></span>`;
}

function mountRangeControls(host, initialToken, lang, onPick) {
  const tr = (s) => translateText(s, lang);
  let token = initialToken;
  let picker = null;
  const wrap = document.createElement("div");
  wrap.className = "ag-range-controls";
  host.appendChild(wrap);

  const paint = () => {
    picker?.destroy?.();
    const custom = splitToken(token);
    wrap.innerHTML = `<div class="ag-range-btns" role="group" aria-label="${esc(tr("Date range"))}">${RANGE_OPTIONS.map(
      ([val, label]) => `<button type="button" class="ag-range-btn" data-range="${val}" aria-pressed="${val === token}">${esc(tr(label))}</button>`,
    ).join("")}</div><div class="ag-custom-drp" id="ag-custom-drp"></div>`;
    wrap.querySelectorAll("[data-range]").forEach((btn) => {
      btn.onclick = () => { if (btn.dataset.range !== token) onPick(btn.dataset.range); };
    });
    picker = createDateRangePicker({
      id: "ag-range-custom",
      label: "Custom range",
      from: custom.range === "custom" ? custom.start : "",
      to: custom.range === "custom" ? custom.end : "",
      onChange: ({ from, to }) => {
        if (!from && !to) { onPick("month"); return; }
        const today = cairoTodayIsoDay();
        let a = from || to;
        let b = to || from;
        if (a > today) a = today;
        if (b > today) b = today;
        if (a > b) [a, b] = [b, a];
        onPick(makeCustomToken(a, b));
      },
    });
    wrap.querySelector("#ag-custom-drp").appendChild(picker.el);
  };
  paint();

  return {
    set(next) {
      if (next === token) return;
      token = next;
      paint();
    },
  };
}

export async function renderAgents(el, ctx, param = "") {
  stopActiveAgentsPoll?.();
  stopActiveAgentsPoll = null;
  const { agentCode, range: initialRange, fromUrl, fromMemory } = parseAgentsParam(param, { useMemory: true });
  if (fromUrl) {
    saveRouteQueryMemory("agents", agentCode, routeParamsFor(initialRange));
  } else if (fromMemory) {
    syncRouteUrl("agents", agentCode, routeParamsFor(initialRange), { replace: true, persist: false });
  }
  const lang = ctx.state.user?.language || "en";
  if (agentCode) {
    return renderAgentDetailPage(el, ctx, agentCode, initialRange, lang);
  }
  return renderAgentsOverviewPage(el, ctx, initialRange, lang);
}

async function renderAgentsOverviewPage(el, ctx, initialRange, lang) {
  const tr = (s) => translateText(s, lang);
  let activeRange = initialRange;
  let reqSeq = 0;
  let overviewTableState = null;
  let overviewTable = null;
  let lastKpiSig = "";
  let lastAgentsSig = "";
  let lastHasResponseRate = null;

  const paintOverviewData = (data) => {
    const kpis = data.kpis || {};
    const kpiSig = JSON.stringify(kpis);
    if (kpiSig !== lastKpiSig) {
      lastKpiSig = kpiSig;
      const best = kpis.best_agent;
      const minReq = kpis.best_agent_min_received ?? 10;
      const bestTooltip = best
        ? tr("Eligible with ≥10 received conversations. Ranked by response rate (desc), then median latency (asc), then received conversations (desc).")
        : tr(`Minimum ${minReq} received conversations required in the selected range to rank a best agent. Ranked by response rate (desc), then median latency (asc), then received conversations (desc).`);

      const kpiStrip = el.querySelector("#ag-overview-kpis");
      if (kpiStrip) {
        kpiStrip.innerHTML = `
          <div class="ag-kpi-cell">
            <div class="ag-kpi-label"><span>${esc(tr("Unread"))}</span><span class="ag-live-inline"><i class="ag-live-dot" aria-hidden="true"></i>${esc(tr("Live"))}</span></div>
            <div class="ag-kpi-val">${formatNumHtml(kpis.live_unread_conversations ?? 0)}</div>
          </div>
          <div class="ag-kpi-cell">
            <div class="ag-kpi-label"><span>${esc(tr("Median latency"))}</span></div>
            <div class="ag-kpi-val">${formatDurationHtml(kpis.overall_median_latency_seconds, lang)}</div>
          </div>
          <div class="ag-kpi-cell">
            <div class="ag-kpi-label">
              <span>${esc(tr("Best agent"))}</span>
              <button type="button" class="ag-info-btn" title="${esc(bestTooltip)}" aria-label="${esc(bestTooltip)}"></button>
            </div>
            <div class="ag-kpi-val">${best ? formatAgentLabelHtml(best.name, best.code) : "—"}</div>
          </div>
        `;
        kpiStrip.querySelector(".ag-info-btn")?.appendChild(createIcon("info", { className: "ag-info-icon" }));
      }
    }

    const agents = Array.isArray(data.agents) ? data.agents : [];
    const hasResponseRate = !agents.length || agents.some((a) => a && Object.prototype.hasOwnProperty.call(a, "response_rate"));
    const agentsSig = JSON.stringify(agents);

    const tableHost = el.querySelector("#ag-overview-table-host");
    if (!tableHost) return;

    if (!overviewTableState || hasResponseRate !== lastHasResponseRate) {
      const cols = [
        {
          key: "agent",
          label: "Agent",
          priority: 1,
          primary: true,
          hideable: false,
          sortable: true,
          sortValue: (r) => r.account?.name || "",
          render: (r) => {
            const connected = r.connection === "connected";
            const statusTitle = tr(connected ? "WhatsApp connected" : "WhatsApp disconnected");
            const wrap = document.createElement("div");
            wrap.className = "ag-agent-ident";
            const av = createAvatar({ name: r.account.name, size: 30 });
            const dotWrap = document.createElement("span");
            dotWrap.className = "ag-conn-dot-wrap";
            dotWrap.dataset.tooltip = statusTitle;
            dotWrap.title = statusTitle;
            dotWrap.setAttribute("role", "img");
            dotWrap.setAttribute("aria-label", statusTitle);
            const dot = document.createElement("span");
            dot.className = `ag-conn-dot ${connected ? "is-on" : "is-off"}`;
            dotWrap.appendChild(dot);
            const nameSpan = document.createElement("span");
            nameSpan.className = "ag-agent-name";
            nameSpan.innerHTML = formatAgentLabelHtml(r.account.name, r.account.code);
            wrap.append(av, dotWrap, nameSpan);
            return { node: wrap, text: `${r.account.name} ${r.account.code}` };
          },
          mobileRender: (r) => ({
            html: formatAgentLabelHtml(r.account.name, r.account.code),
            text: `${r.account.name} ${r.account.code}`,
          }),
        },
        {
          key: "incoming",
          label: "Incoming",
          priority: 2,
          numeric: true,
          hideable: false,
          sortable: true,
          sortValue: (r) => (r.incoming_messages == null ? -1 : Number(r.incoming_messages)),
          render: (r) => ({ html: formatNumHtml(r.incoming_messages), text: formatNum(r.incoming_messages) }),
          mobileRender: (r) => `${formatNum(r.incoming_messages)} ${tr("Incoming")}`,
          detailRender: (r) => ({ html: formatNumHtml(r.incoming_messages), text: formatNum(r.incoming_messages) }),
        },
        {
          key: "median_latency",
          label: "Median",
          priority: 2,
          numeric: true,
          hideable: false,
          sortable: true,
          sortValue: (r) => (r.median_latency_seconds == null ? Number.MAX_SAFE_INTEGER : Number(r.median_latency_seconds)),
          render: (r) => ({
            html: formatDurationHtml(r.median_latency_seconds, lang),
            text: formatDurationText(r.median_latency_seconds, lang),
          }),
        },
        {
          key: "unread",
          label: "Unread",
          priority: 2,
          numeric: true,
          hideable: false,
          sortable: true,
          sortValue: (r) => Number(r.live_unread_conversations ?? 0),
          render: (r) => ({
            html: formatNumHtml(r.live_unread_conversations ?? 0),
            text: formatNum(r.live_unread_conversations ?? 0),
          }),
          mobileRender: (r) => `${formatNum(r.live_unread_conversations ?? 0)} ${tr("Unread")}`,
          detailRender: (r) => ({
            html: formatNumHtml(r.live_unread_conversations ?? 0),
            text: formatNum(r.live_unread_conversations ?? 0),
          }),
        },
        ...(hasResponseRate
          ? [
              {
                key: "response_rate",
                label: "Response rate",
                priority: 1,
                numeric: true,
                hideable: false,
                sortable: true,
                sortValue: (r) => (r.response_rate?.pct == null ? -1 : Number(r.response_rate.pct)),
                render: (r) => ({
                  html: formatResponseRateBarHtml(r.response_rate, lang),
                  text: r.response_rate?.pct == null ? "—" : `${r.response_rate.pct}%`,
                  tooltip: formatResponseRateTooltip(r.response_rate, lang),
                }),
                detailRender: (r) => ({
                  html: formatResponseRateHtml(r.response_rate, lang),
                  text: r.response_rate?.pct == null ? "—" : `${r.response_rate.pct}%`,
                }),
              },
            ]
          : []),
        {
          key: "survey_rating",
          label: "Buyer rating (90d)",
          priority: 2,
          numeric: true,
          hideable: true,
          sortable: true,
          sortValue: (r) => (r.survey_rating?.avg_rating == null || r.survey_rating?.hidden_below_threshold ? -1 : Number(r.survey_rating.avg_rating)),
          render: (r) => ({
            html: formatSurveyRatingHtml(r.survey_rating, lang),
            text: formatSurveyRatingText(r.survey_rating),
          }),
          detailRender: (r) => ({
            html: formatSurveyRatingHtml(r.survey_rating, lang),
            text: formatSurveyRatingText(r.survey_rating),
          }),
        },
        {
          key: "_chev",
          label: "",
          priority: 3,
          hideable: false,
          sortable: false,
          render: () => ({
            node: createIcon("chevronRight", { className: "m-icon ag-dir-chev", flipRtl: true }),
            text: "",
          }),
          detailRender: () => "",
        },
      ];

      overviewTableState = createDataTableState({
        columns: cols,
        rowKey: (r) => r.account.code,
        storageKey: "agents.response_rate",
        staticRows: agents,
        pageSize: 100,
      });
      overviewTable = createDataTable({
        state: overviewTableState,
        columns: cols,
        rowKey: (r) => r.account.code,
        ariaLabel: tr("Agents"),
        searchable: false,
        columnToggle: false,
        paginationMode: "none",
        className: "ag-overview-dt",
        rowAttrs: (r) => ({
          "data-conn": r.connection || "",
          "data-rr": r.response_rate
            ? `${r.response_rate.pct ?? ""}/${r.response_rate.answered ?? ""}/${r.response_rate.denominator ?? ""}/${r.response_rate.pending ?? ""}`
            : "",
        }),
        onRowClick: (r) => {
          location.hash = buildAgentsHash(r.account.code, activeRange);
        },
        bulkActions: has(ctx.state.user, "properties.assign") ? [{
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
        }] : [],
        emptyMessage: tr("No agents found."),
      });
      tableHost.replaceChildren(overviewTable.el);
    } else if (agentsSig !== lastAgentsSig) {
      overviewTableState.setStaticRows(agents);
    }
    lastAgentsSig = agentsSig;
    lastHasResponseRate = hasResponseRate;
  };

  const initialData = await getAgentsOverview(rangeQuery(activeRange));
  if (!el.isConnected) return;

  if (initialData?._offline) {
    const cachedAgents = Array.isArray(initialData.agents) ? initialData.agents : [];
    el.innerHTML = `<div class="ag-page">
      <header class="page-head ag-head"><h2>${esc(tr("Agents"))}</h2></header>
      <div class="card"><p class="muted small">${esc(tr("Available when you're online."))}</p></div>
      <div class="card">${cachedAgents.length
        ? `<ul class="list">${cachedAgents.map((a) => `<li><a href="#agents/${esc(a.code)}"><strong>${esc(a.display_name || a.name || a.code)}</strong> <span class="code muted">${esc(a.code)}</span></a></li>`).join("")}</ul>`
        : `<div class="empty">${esc(tr("Available when you're online."))}</div>`}</div>
    </div>`;
    return;
  }

  el.innerHTML = `<div class="ag-page">
    <header class="page-head ag-head">
      <h2>${esc(tr("Agents"))}</h2>
      <div class="ag-head-controls" id="ag-range-host"></div>
    </header>

    <section class="card ag-kpi-strip is-three" id="ag-overview-kpis" aria-label="${esc(tr("Overview metrics"))}"></section>

    <section class="ag-overview-table-section" id="ag-overview-table-host"></section>
  </div>`;

  const rangeCtl = mountRangeControls(el.querySelector("#ag-range-host"), activeRange, lang,
    (t) => loadRange(t).catch((e) => ctx.fail(e)));
  paintOverviewData(initialData);

  const liveSync = createAgentsLiveSync({
    el,
    ctx,
    onPoll: async (signal) => {
      const mySeq = reqSeq;
      const myRange = activeRange;
      const data = await getAgentsOverview(rangeQuery(myRange), { signal });
      if (mySeq !== reqSeq || activeRange !== myRange || !el.isConnected) return;
      paintOverviewData(data);
    },
  });

  const loadRange = async (range, { skipHistory = false } = {}) => {
    const mySeq = ++reqSeq;
    activeRange = range;
    rangeCtl.set(range);
    if (!skipHistory) syncRouteUrl("agents", "", routeParamsFor(range));
    else saveRouteQueryMemory("agents", "", routeParamsFor(range));

    liveSync.beginManual();
    const kpiStrip = el.querySelector("#ag-overview-kpis");
    const tableHost = el.querySelector("#ag-overview-table-host");
    kpiStrip?.classList.add("is-loading");
    tableHost?.classList.add("is-loading");
    try {
      const data = await getAgentsOverview(rangeQuery(range));
      if (mySeq !== reqSeq || !el.isConnected) return;
      paintOverviewData(data);
    } finally {
      if (mySeq === reqSeq && el.isConnected) {
        kpiStrip?.classList.remove("is-loading");
        tableHost?.classList.remove("is-loading");
        liveSync.endManual();
      }
    }
  };

  window.addEventListener(
    "mm:route-query-change",
    (ev) => {
      if (ev.detail?.routeId !== "agents" || ev.detail?.pathPart || !el.isConnected) return;
      const qs = ev.detail.params ? ev.detail.params.toString() : "";
      const nextRange = parseAgentsParam(qs ? `?${qs}` : "", { useMemory: false }).range;
      if (nextRange !== activeRange) {
        loadRange(nextRange, { skipHistory: true }).catch((e) => ctx.fail(e));
      }
    },
    { signal: liveSync.signal },
  );
}

async function renderAgentDetailPage(el, ctx, agentCode, initialRange, lang) {
  const tr = (s) => translateText(s, lang);
  let activeRange = initialRange;
  let selectedBatchId = "all";
  let reqSeq = 0;
  let propTableState = null;
  let propTable = null;
  let lastStatusSig = "";
  let lastKpiSig = "";
  let lastGraphSig = "";
  let lastCampaignsSig = "";
  let lastPropsSig = "";
  let pendingChartPayload = null;

  const detailQuery = (range, batchId = selectedBatchId) => {
    const base = rangeQuery(range);
    return batchId ? `${base}&batch_id=${encodeURIComponent(String(batchId))}` : base;
  };

  const syncCampaignControl = (graph) => {
    const bar = el.querySelector("#ag-graph-toolbar");
    const sel = el.querySelector("#ag-campaign-select");
    if (!bar || !sel) return;
    const campaigns = Array.isArray(graph?.campaigns) ? graph.campaigns : [];
    if (!campaigns.length) {
      bar.hidden = true;
      return;
    }
    bar.hidden = false;
    const sig = JSON.stringify(campaigns.map((c) => [c.id, c.name, c.status]));
    if (sig !== lastCampaignsSig) {
      lastCampaignsSig = sig;
      sel.innerHTML =
        `<option value="all">${esc(tr("All assigned properties"))}</option>`
        + campaigns
          .map((c) => `<option value="${esc(String(c.id))}">${esc(c.name)}</option>`)
          .join("")
        + `<option value="none">${esc(tr("Hide line"))}</option>`;
    }
    const desired = String(graph?.selected_campaign ?? selectedBatchId ?? "all");
    if (sel.value !== desired) sel.value = desired;
  };

  const renderChartNow = (payload, { animate = false } = {}) => {
    const graphHost = el.querySelector("#ag-graph-host");
    if (!graphHost || !payload) return;
    const { data, graphSig } = payload;
    const chart = createAgentTimelineChart({
      graph: data.graph,
      range: baseRange(activeRange),
      availability: data.availability,
      unavailableReason: data.unavailable_reason,
      animateDraw: animate,
      lang,
    });
    graphHost.replaceChildren(chart);
    lastGraphSig = graphSig;
    pendingChartPayload = null;
  };

  const paintDetailData = (data, { animateDraw = false, isLivePoll = false } = {}) => {
    const backBtn = el.querySelector(".ag-back-btn");
    if (backBtn) backBtn.href = buildAgentsHash("", activeRange);

    const statusSig = String(data.connection || "");
    if (statusSig !== lastStatusSig) {
      lastStatusSig = statusSig;
      const connected = data.connection === "connected";
      const statusText = tr(connected ? "Connected" : "Disconnected");
      const statusBadge = el.querySelector("#ag-detail-status");
      if (statusBadge) {
        statusBadge.className = `badge with-dot ${connected ? "active" : "disconnected"}`;
        statusBadge.textContent = statusText;
      }
    }

    const kpiSig = JSON.stringify({
      ml: data.median_latency_seconds,
      ppd: data.people_per_day,
      unread: data.live_unread_conversations ?? 0,
      rr: data.response_rate,
      sr: data.survey_rating,
    });
    if (kpiSig !== lastKpiSig) {
      lastKpiSig = kpiSig;
      const kpiStrip = el.querySelector("#ag-detail-kpis");
      if (kpiStrip) {
        kpiStrip.innerHTML = `
          <div class="ag-kpi-cell">
            <div class="ag-kpi-label"><span>${esc(tr("Median latency"))}</span></div>
            <div class="ag-kpi-val">${formatDurationHtml(data.median_latency_seconds, lang)}</div>
          </div>
          <div class="ag-kpi-cell">
            <div class="ag-kpi-label"><span>${esc(tr("People / day"))}</span></div>
            <div class="ag-kpi-val">${formatNumHtml(data.people_per_day)}</div>
          </div>
          <div class="ag-kpi-cell">
            <div class="ag-kpi-label"><span>${esc(tr("Unread"))}</span><span class="ag-live-inline"><i class="ag-live-dot" aria-hidden="true"></i>${esc(tr("Live"))}</span></div>
            <div class="ag-kpi-val">${formatNumHtml(data.live_unread_conversations ?? 0)}</div>
          </div>
          <div class="ag-kpi-cell">
            <div class="ag-kpi-label"><span>${esc(tr("Response rate"))}</span></div>
            <div class="ag-kpi-val">${formatResponseRateHtml(data.response_rate, lang)}</div>
          </div>
          <div class="ag-kpi-cell">
            <div class="ag-kpi-label"><span>${esc(tr("Buyer rating (90d)"))}</span></div>
            <div class="ag-kpi-val">${formatSurveyRatingHtml(data.survey_rating, lang)}</div>
          </div>
        `;
      }
    }

    syncCampaignControl(data.graph);

    const graphHost = el.querySelector("#ag-graph-host");
    if (graphHost) {
      const graphSig = JSON.stringify({
        range: baseRange(activeRange),
        availability: data.availability,
        unavailable_reason: data.unavailable_reason,
        graph: data.graph,
      });
      if (animateDraw || graphSig !== lastGraphSig) {
        const chartInteracting = Boolean(graphHost.querySelector('.ag-chart-wrap[data-interacting="1"]'));
        if (isLivePoll && chartInteracting) {
          pendingChartPayload = { data, graphSig };
        } else {
          renderChartNow({ data, graphSig }, { animate: animateDraw });
        }
      } else if (pendingChartPayload && graphSig === lastGraphSig) {
        pendingChartPayload = null;
      }
    }

    const propHost = el.querySelector("#ag-prop-host");
    if (propHost) {
      const nextProps = Array.isArray(data.properties) ? data.properties : [];
      const propsSig = JSON.stringify(nextProps);
      if (!propTableState) {
        propHost.replaceChildren();
        const propCols = [
          {
            key: "property_code",
            label: "Property ID",
            priority: 1,
            primary: true,
            hideable: false,
            sortable: true,
            render: (r) => ({
              html: `<bdi class="code">${esc(r.property_code)}</bdi>${r.incomplete ? ` <span class="badge warning ag-incomplete-badge">${esc(tr("Incomplete"))}</span>` : ""}`,
              text: `${r.property_code}${r.incomplete ? ` (${tr("Incomplete")})` : ""}`,
            }),
          },
          {
            key: "inquiries",
            label: "Inquiries",
            priority: 1,
            numeric: true,
            sortable: true,
            render: (r) => ({ html: formatNumHtml(r.inquiries), text: formatNum(r.inquiries) }),
          },
          {
            key: "replied",
            label: "Replied",
            priority: 2,
            numeric: true,
            sortable: true,
            render: (r) => ({ html: formatNumHtml(r.replied), text: formatNum(r.replied) }),
          },
          {
            key: "response_rate_pct",
            label: "Response rate",
            priority: 2,
            numeric: true,
            hideable: false,
            sortable: true,
            sortValue: (r) => (r.response_rate_pct == null ? -1 : Number(r.response_rate_pct)),
            render: (r) => ({
              html: formatPercentOnlyHtml(r.response_rate_pct),
              text: r.response_rate_pct == null ? "—" : `${r.response_rate_pct}%`,
            }),
          },
          {
            key: "last_received_at",
            label: "Last received",
            priority: 3,
            sortable: true,
            render: (r) => (r.last_received_at ? fmtDate(r.last_received_at) : "—"),
          },
        ];
        propTableState = createDataTableState({
          columns: propCols,
          rowKey: (r) => r.property_code,
          storageKey: "",
          staticRows: nextProps,
          initialSorts: [{ col: "inquiries", dir: "desc" }],
          pageSize: 100,
        });
        propTable = createDataTable({
          state: propTableState,
          columns: propCols,
          rowKey: (r) => r.property_code,
          ariaLabel: tr("Properties"),
          cardTitle: tr("Properties"),
          searchable: false,
          columnToggle: false,
          paginationMode: "none",
          className: "ag-prop-dt",
          rowAttrs: (r) => ({ "data-href": r.href || "" }),
          onRowClick: (r) => {
            if (r.href) location.hash = r.href;
          },
          emptyMessage: tr("No property inquiries in this period."),
        });
        propHost.appendChild(propTable.el);
        lastPropsSig = propsSig;
      } else if (propsSig !== lastPropsSig) {
        propTableState.setStaticRows(nextProps);
        lastPropsSig = propsSig;
      }
    }
  };

  const initialData = await getAgentDetail(agentCode, detailQuery(activeRange));
  if (!el.isConnected) return;
  if (initialData?._offline) {
    const ag = initialData.agent || { code: agentCode, name: agentCode };
    const agClients = Array.isArray(initialData.clients) ? initialData.clients : [];
    el.innerHTML = `<div class="ag-page">
      <header class="page-head ag-head"><h2>${esc(ag.name || ag.code)} <span class="code muted">${esc(ag.code)}</span></h2></header>
      <div class="card"><p class="muted small">${esc(tr("Available when you're online."))}</p></div>
      <div class="card"><h3>${esc(tr("Clients"))} (${agClients.length})</h3>${agClients.length
        ? `<ul class="list">${agClients.map((c) => `<li><a href="#clients/${esc(c.id)}"><strong>${esc(c.name || c.phone || c.id)}</strong> <bdi class="muted small">${esc(c.phone || "")}</bdi></a></li>`).join("")}</ul>`
        : `<div class="empty">${esc(tr("No cached clients for this agent."))}</div>`}</div>
    </div>`;
    return;
  }
  if (!el.isConnected) return;

  el.innerHTML = `<div class="ag-page ag-detail-page">
    <header class="page-head ag-head ag-detail-head">
      <div class="ag-detail-ident">
        <a class="btn ag-back-btn" href="${esc(buildAgentsHash("", activeRange))}" aria-label="${esc(tr("Agents"))}"></a>
        <div class="ag-agent-ident" id="ag-detail-ident"></div>
        <span class="badge with-dot" id="ag-detail-status"></span>
      </div>
      <div class="ag-head-controls" id="ag-range-host">
        <button type="button" class="btn primary small ag-assign-btn" id="ag-assign-btn" data-online-only>${esc(tr("Assign properties"))}</button>
      </div>
    </header>

    <section class="card ag-kpi-strip is-five" id="ag-detail-kpis" aria-label="${esc(tr("Agent metrics"))}"></section>

    <section class="card ag-graph-card" id="ag-graph-card">
      <div class="ag-graph-loader" role="progressbar" aria-label="${esc(tr("Loading…"))}" aria-hidden="true">
        <span class="ag-corner-bar is-tl"></span>
        <span class="ag-corner-bar is-tr"></span>
        <span class="ag-corner-bar is-br"></span>
        <span class="ag-corner-bar is-bl"></span>
        <span class="ag-loader-top"></span>
      </div>
      <div class="ag-graph-toolbar" id="ag-graph-toolbar" hidden>
        <label class="ag-campaign-label muted small" for="ag-campaign-select">${esc(tr("Campaign"))}</label>
        <select class="input small ag-campaign-select" id="ag-campaign-select" aria-label="${esc(tr("Campaign"))}"></select>
      </div>
      <div class="ag-graph-body" id="ag-graph-host"></div>
    </section>

    <section class="card ag-assignment-timeline" id="ag-assignment-timeline">
      <div class="ag-card-head"><h3>${esc(tr("Assignment timeline"))}</h3></div>
      <div id="ag-assignment-timeline-host"><div class="muted small">${esc(tr("Loading…"))}</div></div>
    </section>

    <section class="ag-prop-table-section" id="ag-prop-host"></section>

    <section class="ag-clients-viewings-section" id="ag-clients-viewings-host"></section>

    <p class="ag-footer-note muted small">${esc(tr("Based on incoming messages from the Facebook post → WhatsApp button, or when the client sends the post text. Property statistics use the property ID in the post; posts without an ID are not counted."))}</p>
  </div>`;

  const backBtn = el.querySelector(".ag-back-btn");
  backBtn?.append(createIcon("back", { flipRtl: true }), document.createTextNode(` ${tr("Agents")}`));

  const identHost = el.querySelector("#ag-detail-ident");
  const nameH2 = document.createElement("h2");
  nameH2.innerHTML = formatAgentLabelHtml(initialData.account.name, initialData.account.code);
  identHost?.append(createAvatar({ name: initialData.account.name, size: 36 }), nameH2);

  const rangeCtl = mountRangeControls(el.querySelector("#ag-range-host"), activeRange, lang,
    (t) => loadRange(t).catch((e) => ctx.fail(e)));
  const canAssign = has(ctx.state.user, "properties.assign");
  const assignBtn = el.querySelector("#ag-assign-btn");
  if (!canAssign) assignBtn?.setAttribute("hidden", "");

  const timelineHost = el.querySelector("#ag-assignment-timeline-host");
  const timelineCard = el.querySelector("#ag-assignment-timeline");
  const renderAssignmentTimeline = async () => {
    if (!timelineHost) return;
    try {
      const res = await api(`/assignments/batches?agent=${encodeURIComponent(agentCode)}`);
      const batches = Array.isArray(res.batches) ? res.batches : [];
      if (!batches.length) {
        timelineHost.innerHTML = `<div class="empty">${esc(tr("No assignments yet."))}</div>`;
        return;
      }
      timelineHost.innerHTML = `<div class="ag-assignment-list">${batches.map((batch) => {
        const status = String(batch.status || "active");
        const statusLabel = tr(status === "active" ? "Active" : status === "expired" ? "Expired" : "Ended");
        const starts = batch.starts_at ? fmtDate(batch.starts_at) : "";
        const ends = batch.ends_at ? fmtDate(batch.ends_at) : tr("Until next assignment");
        const properties = Array.isArray(batch.properties) ? batch.properties : [];
        return `<article class="ag-assignment-item">
          <div class="ag-assignment-marker ${status === "active" ? "is-active" : ""}" aria-hidden="true"></div>
          <div class="ag-assignment-content">
            <div class="ag-assignment-title"><strong>${esc(batch.name || `#${batch.id}`)}</strong><span class="badge ${status === "active" ? "active" : ""}">${esc(statusLabel)}</span></div>
            <div class="muted small">${esc(starts)}${ends ? ` — ${esc(ends)}` : ""}</div>
            <div class="assign-prop-chips">${properties.slice(0, 12).map((p) => `<span class="chip">${esc(p.code)}</span>`).join("")}${properties.length > 12 ? `<span class="chip">+${properties.length - 12}</span>` : ""}</div>
          </div>
        </article>`;
      }).join("")}</div>`;
    } catch (err) {
      if (ctx.fail(err)) return;
      timelineHost.innerHTML = `<div class="notice">${esc(err.message || tr("Could not load assignment history."))}</div>`;
    }
  };
  if (canAssign) {
    assignBtn?.addEventListener("click", () => {
      useAssignProperties(ctx, {
        agentIds: [agentCode],
        onDone: async () => {
          await Promise.all([
            renderAssignmentTimeline(),
            loadRange(activeRange, { skipHistory: true }),
          ]);
        },
      });
    });
    renderAssignmentTimeline();
  } else {
    timelineCard?.setAttribute("hidden", "");
  }

  el.querySelector("#ag-campaign-select")?.addEventListener("change", (ev) => {
    selectedBatchId = ev.target.value || "all";
    loadRange(activeRange, { skipHistory: true }).catch((e) => ctx.fail(e));
  });

  el.querySelector("#ag-graph-host")?.addEventListener("ag:chart-idle", () => {
    if (pendingChartPayload && el.isConnected) {
      renderChartNow(pendingChartPayload, { animate: false });
    }
  });

  paintDetailData(initialData, { animateDraw: true, isLivePoll: false });
  if (has(ctx.state.user, "clients.manage_all")) {
    renderAgentClientsAndViewingsSections(el.querySelector("#ag-clients-viewings-host"), ctx, agentCode).catch(() => {});
  }

  const liveSync = createAgentsLiveSync({
    el,
    ctx,
    onPoll: async (signal) => {
      const mySeq = reqSeq;
      const myRange = activeRange;
      const myBatch = selectedBatchId;
      const data = await getAgentDetail(agentCode, detailQuery(myRange, myBatch), { signal });
      if (mySeq !== reqSeq || activeRange !== myRange || selectedBatchId !== myBatch || !el.isConnected) return;
      paintDetailData(data, { animateDraw: false, isLivePoll: true });
    },
  });

  const loadRange = async (range, { skipHistory = false } = {}) => {
    const mySeq = ++reqSeq;
    activeRange = range;
    rangeCtl.set(range);
    if (!skipHistory) syncRouteUrl("agents", agentCode, routeParamsFor(range));
    else saveRouteQueryMemory("agents", agentCode, routeParamsFor(range));

    const bBtn = el.querySelector(".ag-back-btn");
    if (bBtn) bBtn.href = buildAgentsHash("", range);

    pendingChartPayload = null;
    liveSync.beginManual();
    const graphCard = el.querySelector("#ag-graph-card");
    const loaderEl = graphCard?.querySelector(".ag-graph-loader");
    const kpiStrip = el.querySelector("#ag-detail-kpis");
    graphCard?.classList.add("is-loading");
    loaderEl?.setAttribute("aria-hidden", "false");
    kpiStrip?.classList.add("is-loading");

    try {
      const data = await getAgentDetail(agentCode, detailQuery(range, selectedBatchId));
      if (mySeq !== reqSeq || !el.isConnected) return;
      paintDetailData(data, { animateDraw: false, isLivePoll: false });
    } finally {
      if (mySeq === reqSeq && el.isConnected) {
        graphCard?.classList.remove("is-loading");
        loaderEl?.setAttribute("aria-hidden", "true");
        kpiStrip?.classList.remove("is-loading");
        liveSync.endManual();
      }
    }
  };

  window.addEventListener(
    "mm:route-query-change",
    (ev) => {
      if (ev.detail?.routeId !== "agents" || ev.detail?.pathPart !== agentCode || !el.isConnected) return;
      const qs = ev.detail.params ? ev.detail.params.toString() : "";
      const nextRange = parseAgentsParam(`${agentCode}${qs ? `?${qs}` : ""}`, { useMemory: false }).range;
      if (nextRange !== activeRange) {
        loadRange(nextRange, { skipHistory: true }).catch((e) => ctx.fail(e));
      }
    },
    { signal: liveSync.signal },
  );
}
