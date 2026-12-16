import { api, esc, toast } from "./api.js";

const MAX_LINES = 600;
const SOURCES = [["", "Everything"], ["api", "API traffic"], ["media", "Media processing"], ["maintenance", "Maintenance"]];
const clock = (iso) => new Date(iso).toLocaleTimeString([], { hour12: false });
const cls = (e) => (e.levelno >= 40 ? "err" : e.levelno >= 30 ? "warn" : "");
const plain = (e) => `${clock(e.t)} ${e.level} ${e.source}: ${e.msg}`;

export function renderLogSection(el) {
  let after = 0, paused = false, timer = null, lines = [];
  el.innerHTML = `<h2>Live log</h2>
    <p class="muted small">API requests (method, service, path, status, time &mdash; never keys or query strings), media processing and maintenance, as they happen. Kept in memory only; it empties when the application restarts.</p>
    <div class="dev-log-bar">
      <label class="small">Show <select data-log-source>${SOURCES.map(([v, l]) => `<option value="${v}">${l}</option>`).join("")}</select></label>
      <label class="check small"><input type="checkbox" data-log-warn> <span>Problems only</span></label>
      <button class="btn" type="button" data-log-pause>Pause</button>
      <button class="btn" type="button" data-log-copy>Copy</button>
      <button class="btn" type="button" data-log-clear>Clear</button>
      <span class="muted small" data-log-state></span>
    </div>
    <div class="dev-log" data-log-box role="log" aria-live="off"><p class="muted small">Waiting for activity&hellip;</p></div>`;
  const box = el.querySelector("[data-log-box]"), state = el.querySelector("[data-log-state]");
  const source = () => el.querySelector("[data-log-source]").value;
  const warn = () => el.querySelector("[data-log-warn]").checked;

  function add(entries, gap) {
    if (!entries.length && !gap) return;
    const atEnd = box.scrollTop + box.clientHeight >= box.scrollHeight - 24;
    if (box.querySelector("p")) box.innerHTML = "";
    if (gap) box.insertAdjacentHTML("beforeend", '<div class="gap">&hellip; older lines were dropped (the log keeps the latest 1000) &hellip;</div>');
    box.insertAdjacentHTML("beforeend", entries.map((e) =>
      `<div class="ln ${cls(e)}"><span class="tm">${esc(clock(e.t))}</span> <span class="src">${esc(e.source)}</span> ${esc(e.msg)}</div>`).join(""));
    lines = lines.concat(entries.map(plain)).slice(-MAX_LINES);
    while (box.childElementCount > MAX_LINES) box.firstElementChild.remove();
    if (atEnd) box.scrollTop = box.scrollHeight;
  }

  async function tick() {
    if (!el.isConnected) return;  // the page was left: stop polling
    if (!paused) {
      try {
        const q = new URLSearchParams({ after, limit: 300 });
        if (source()) q.set("source", source());
        if (warn()) q.set("level", "warning");
        const r = await api(`/dev/logs?${q}`);
        after = r.last;
        add(r.entries, r.gap);
        state.textContent = "Live";
      } catch (e) { state.textContent = "Connection lost, retrying"; }
    }
    timer = setTimeout(tick, 1500);
  }

  function reset() {  // a different filter starts a fresh view
    after = 0; lines = [];
    box.innerHTML = '<p class="muted small">Waiting for activity&hellip;</p>';
  }
  el.querySelector("[data-log-source]").onchange = reset;
  el.querySelector("[data-log-warn]").onchange = reset;
  el.querySelector("[data-log-pause]").onclick = (ev) => {
    paused = !paused;
    ev.target.textContent = paused ? "Resume" : "Pause";
    state.textContent = paused ? "Paused" : "Live";
  };
  el.querySelector("[data-log-copy]").onclick = async () => {
    try { await navigator.clipboard.writeText(lines.join("\n")); toast("Log copied."); } catch (e) { toast("Could not copy."); }
  };
  el.querySelector("[data-log-clear]").onclick = async () => {
    try { await api("/dev/logs/clear", { method: "POST", body: {} }); reset(); } catch (e) { toast(e.message || "Could not clear."); }
  };
  tick();
}
