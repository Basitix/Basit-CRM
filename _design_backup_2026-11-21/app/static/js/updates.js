import { api, esc, parseTimestamp, toast, showFieldErrors, confirmDialog } from "./api.js";
import { renderMultilinePills } from "./ui.js";
import { currentLanguage } from "./i18n.js";

const day = (iso) => {
  if (!iso) return "";
  const date = parseTimestamp(iso);
  return Number.isNaN(date.getTime()) ? "" : date.toLocaleDateString(currentLanguage() === "ar" ? "ar-EG" : "en-EG", { timeZone: "Africa/Cairo", dateStyle: "medium" });
};
const list = (u) => renderMultilinePills(u.items || [], { limit: 12 });

let timer;
let updateMutatedCleanup = null;
export const stopPinnedUpdate = () => { clearInterval(timer); updateMutatedCleanup?.(); updateMutatedCleanup = null; };

// The newest update, pinned at the top of the activity panel until the next one is posted.
export async function mountPinnedUpdate(host) {
  stopPinnedUpdate();
  const draw = async () => {
    if (!host.isConnected) return stopPinnedUpdate();
    try {
      const { update } = await api("/updates/latest");
      host.innerHTML = update ? `<section class="pin-update" aria-label="Latest update"><div class="pin-head"><span class="badge active">Update</span><span class="muted small">${esc(day(update.created_at))}</span></div><b dir="auto">${esc(update.title)}</b>${list(update)}</section>` : "";
    } catch { /* keep what is shown */ }
  };
  const onMutated = (ev) => {
    if ((ev.detail?.path || "").startsWith("/updates")) draw();
  };
  window.addEventListener("mm:data-mutated", onMutated);
  updateMutatedCleanup = () => window.removeEventListener("mm:data-mutated", onMutated);
  await draw();
  timer = setInterval(draw, 30000);
}

// Developer page: post the next update and see the history.
export async function renderUpdatesAdmin(el, ctx) {
  const { updates } = await api("/updates");
  el.innerHTML = `<div class="card"><h2>Post an update</h2>
      <p class="muted small">The newest update is pinned at the top of the activity panel for the owner and every agent, with today's date, until you post the next one.</p>
      <form id="upd" novalidate class="form-narrow">
        <div class="field"><label for="ut">Title</label><input id="ut" name="title" maxlength="80" placeholder="e.g. New WhatsApp media design" required></div>
        <div class="field"><label for="ui">What changed (one line each, up to 12)</label><textarea id="ui" name="items" rows="6" data-mm-pills="true" required></textarea></div>
        <button class="btn primary">Post update</button></form></div>
    <div class="card"><h2>History</h2>${updates.length ? updates.map((u, i) => `<div class="task"><div class="grow"><b dir="auto">${esc(u.title)}</b>${i === 0 ? ' <span class="badge active">Pinned</span>' : ""}
        <div class="muted small">${esc(day(u.created_at))}</div>${list(u)}</div><button class="btn danger" data-del="${esc(u.id)}">Remove</button></div>`).join("") : '<div class="empty">No updates yet.</div>'}</div>`;
  const form = el.querySelector("#upd");
  form.onsubmit = async (ev) => {
    ev.preventDefault();
    try {
      await api("/updates", { method: "POST", body: { title: form.title.value, items: form.items.value.split("\n") } });
      toast("Update pinned."); renderUpdatesAdmin(el, ctx);
    } catch (e) { showFieldErrors(form, e); }
  };
  el.querySelectorAll("[data-del]").forEach((b) => (b.onclick = async () => {
    if (!await confirmDialog("Remove this update? If it is the pinned one, the previous update is pinned again.", "Remove update")) return;
    try { await api(`/updates/${b.dataset.del}`, { method: "DELETE" }); renderUpdatesAdmin(el, ctx); } catch (e) { toast(e.message); }
  }));
}
