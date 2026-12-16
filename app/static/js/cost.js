import { api, esc } from "./api.js";
import { createDataTable, createDataTableState } from "./components/index.js";

const usd = (n) => "$" + (!n ? "0.00" : n < 0.01 ? n.toFixed(4) : n.toFixed(2));
const SWATCH = { agent: "s-agent", ai: "s-ai", template: "s-tpl", received: "s-in" };

function costHtml(u) {
  const c = Object.fromEntries(u.categories.map((x) => [x.key, x]));
  const tile = (label, value, hint) => `<div class="card stat"><span class="muted">${label}</span><b>${value}</b>${hint ? `<span class="muted small">${hint}</span>` : ""}</div>`;
  return `<div class="card"><div class="page-head"><div><h2>WhatsApp cost</h2>
      <p class="muted small">This estimate does not account for Meta's first 1,000 free messages.</p></div>
      <label class="small muted">Month <select id="cost-month" aria-label="Month">${u.months.map((m) => `<option value="${esc(m.value)}"${m.value === u.month ? " selected" : ""}>${esc(m.label)}</option>`).join("")}</select></label></div>
    <div class="grid">
      ${tile("Sent text", c.agent.count + c.ai.count)}
      ${tile("Templates sent", c.template.count)}
      ${tile("Received", c.received.count, c.received.rate ? usd(c.received.rate) + " each" : "free, not charged")}
      ${tile("Replied by AI", c.ai.count, `${c.ai.pct}% of all messages`)}
      ${tile("Unread", u.unread)}
      ${tile("Left unanswered", u.left, "conversations with no reply")}</div>
    <h3 class="section-title">Share of every message</h3>
    <div class="costbar" role="img" aria-label="Share of every message">${u.categories.map((x) => `<span class="${SWATCH[x.key]}" data-w="${x.pct}" title="${esc(x.label)}: ${x.pct}%"></span>`).join("")}</div>
    <div id="cost-table-host"></div>
    <div class="cost-total"><span>Estimated cost &middot; ${esc(u.label)}</span><b>${usd(u.cost_usd)}</b></div>
    ${u.lines.length ? `<h3 class="section-title">By line</h3><ul class="list">${u.lines.map((l) => `<li><span>${esc(l.label)} <span class="code muted">${esc(l.number || "")}</span></span><span>${l.sent} sent &middot; ${usd(l.cost_usd)}</span></li>`).join("")}</ul>` : ""}
    <p class="muted small support">Failed sends (${u.failed}) are not counted. Months are UTC. This is an estimate from the prices above, not Meta's invoice.</p></div>`;
}

function mountCostTable(host, u) {
  if (!host) return;
  const rows = [
    ...u.categories,
    { key: "total", label: "Total", count: u.total_messages, pct: u.total_messages ? 100 : 0, rate: null, cost_usd: u.cost_usd, _isSum: true },
  ];
  const columns = [
    {
      key: "label",
      label: "Kind",
      priority: 1,
      primary: true,
      render: (x, rCtx) => (x._isSum || rCtx?.mobile ? x.label : ({ html: `<span class="sw ${SWATCH[x.key] || ""}"></span>${esc(x.label)}`, text: x.label })),
    },
    { key: "count", label: "Messages", priority: 2, numeric: true, render: (x) => String(x.count ?? 0) },
    { key: "pct", label: "Share", priority: 3, numeric: true, render: (x) => `${x.pct ?? 0}%` },
    { key: "rate", label: "Price each", priority: 3, numeric: true, render: (x) => (x._isSum ? "" : usd(x.rate)) },
    { key: "cost_usd", label: "Cost", priority: 2, numeric: true, render: (x) => usd(x.cost_usd) },
  ];
  const state = createDataTableState({ columns, rowKey: (x) => x.key, staticRows: rows, pageSize: 20 });
  const dt = createDataTable({
    state,
    columns,
    rowKey: (x) => x.key,
    rowClass: (x) => (x._isSum ? "sum" : ""),
    ariaLabel: "WhatsApp cost",
    searchable: false,
    columnToggle: false,
    paginationMode: "none",
    embedded: true,
  });
  host.replaceChildren(dt.el);
}

export async function mountCost(host, month = "") {
  if (!host) return;
  try {
    const u = await api("/whatsapp/usage" + (month ? `?month=${encodeURIComponent(month)}` : ""));
    if (u.whatsapp_provider === "evolution" || u.cost_enabled === false) {
      host.innerHTML = "";
      host.style.display = "none";
      return;
    }
    host.style.display = "";
    host.innerHTML = costHtml(u);
    mountCostTable(host.querySelector("#cost-table-host"), u);
    host.querySelectorAll("[data-w]").forEach((n) => { n.style.width = n.dataset.w + "%"; });  // CSSOM: the CSP forbids inline style attributes
    host.querySelector("#cost-month").onchange = (e) => mountCost(host, e.target.value);
  } catch (error) {
    host.innerHTML = `<section class="card"><h2>WhatsApp cost</h2><p class="notice">Cost data could not be loaded: ${esc(error.message)}</p><button class="btn" type="button" id="retry-cost">Retry</button></section>`;
    host.querySelector("#retry-cost").onclick = () => mountCost(host, month);
  }
}
