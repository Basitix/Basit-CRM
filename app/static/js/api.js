import { currentLanguage, translateText } from "./i18n.js";
import { isMobileViewport } from "./components/state.js";
import { showToast } from "./components/Toast.js";
import { confirmSheet } from "./components/ConfirmSheet.js";

// Shared client and UI primitives stay in one canonical module so every screen shares CSRF and drawer state.
let csrf = "";
export const setCsrf = (t) => { csrf = t; };
export const getCsrf = () => csrf;

let _offlineGuard = () => false;
export const setOfflineGuard = (fn) => { _offlineGuard = typeof fn === "function" ? fn : () => false; };
const OFFLINE_WRITE_ALLOWLIST = new Set(["/auth/logout", "/auth/login"]);
function assertOnlineForWrite(path, method) {
  if (String(method || "GET").toUpperCase() === "GET") return;
  const pathname = String(path || "").split("?")[0];
  if (OFFLINE_WRITE_ALLOWLIST.has(pathname)) return;
  if (_offlineGuard()) {
    throw new ApiError(0, { code: "offline_readonly", message: "Available when you're online." });
  }
}

export class ApiError extends Error {
  constructor(status, err, rawData = null) {
    super(err.message || "Request failed.");
    this.status = status; this.code = err.code; this.fields = err.fields || {};
    this.current = rawData && rawData.current !== undefined ? rawData.current : null;
    this.currentVersion = rawData && rawData.current_version !== undefined ? rawData.current_version : null;
    this.baseVersion = rawData && rawData.base_version !== undefined ? rawData.base_version : null;
  }
}

function classifyApiSteps(path, method) {
  const m = String(method || "GET").toUpperCase();
  const [pathname, query = ""] = String(path || "").split("?");
  if (pathname.startsWith("/auth/")) return [["stem", "Checking session & access"]];
  if (pathname === "/properties/ai-parse") {
    return [["temporal", "Reading property post"], ["frontal", "Building property draft"]];
  }
  if (pathname === "/properties/export" || pathname.includes("/evolution/sync")
      || pathname === "/activity" || pathname === "/viewings/bubble"
      || pathname === "/whatsapp/agents" || pathname === "/whatsapp/conversations"
      || pathname === "/dev/logs" || pathname === "/dev/media/overview") {
    return [["cerebellum", "Syncing updates"]];
  }
  if (pathname.includes("/media")) {
    return m === "GET"
      ? [["occipital", "Loading media"]]
      : [["occipital", "Processing media"], ["frontal", "Saving media"]];
  }
  if (m !== "GET") return [["frontal", "Saving changes"]];
  if (/(?:^|&)(?:q|sort|dir|city|district|status|date_from|date_to|range|period|has_conflict|read_state|min_price|max_price|property_type|transaction|agent)=/.test(query)) {
    return [["parietal", "Filtering & sorting"]];
  }
  return [["temporal", "Reading records"]];
}

export async function api(path, { method = "GET", body, signal, coreBrain, headers: extraHeaders } = {}) {
  assertOnlineForWrite(path, method);
  const exec = async () => {
    const headers = { Accept: "application/json", ...(extraHeaders || {}) };
    if (method !== "GET") { headers["Content-Type"] = "application/json"; headers["X-CSRF-Token"] = csrf; }
    let res;
    try {
      res = await fetch("/api" + path, { method, headers, credentials: "same-origin", cache: "no-store", signal,
        body: body === undefined ? undefined : JSON.stringify(body) });
    } catch (err) {
      if (err && err.name === "AbortError") throw err;
      const cb = globalThis.CoreBrain;
      if (cb) cb.setConnection(typeof navigator !== "undefined" && navigator.onLine === false ? "offline" : "reconnecting");
      throw new ApiError(0, { code: "network", message: "Cannot reach the server. Check that Basit CRM is running." });
    }
    const cb = globalThis.CoreBrain;
    if (cb && cb.getConnection && cb.getConnection() !== "online") cb.setConnection("online");
    const data = await res.json().catch(() => null);
    if (!res.ok) throw new ApiError(res.status, (data && data.error) || {}, data);
    if (method !== "GET") {
      window.dispatchEvent(new CustomEvent("mm:data-mutated", { detail: { path, method } }));
    }
    return data;
  };
  const cb = globalThis.CoreBrain;
  if (!cb || coreBrain === false) return exec();
  const steps = coreBrain || classifyApiSteps(path, method);
  return cb.run(steps, exec());
}

export const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

export const parseTimestamp = (iso) => {
  const value = typeof iso === "string" && /^\d{4}-\d\d-\d\dT\d\d:\d\d/.test(iso) &&
    !/(?:Z|[+-]\d\d:\d\d)$/.test(iso) ? `${iso}Z` : iso;
  return new Date(value);
};

export const fmtDate = (iso) => {
  if (!iso) return "Never";
  const date = parseTimestamp(iso);
  const locale = currentLanguage() === "ar" ? "ar-EG-u-nu-latn" : "en-EG";
  return Number.isNaN(date.getTime()) ? "—" : date.toLocaleString(locale, {
    timeZone: "Africa/Cairo", dateStyle: "medium", timeStyle: "short", hour12: true,
  });
};

export const fmtDateOnly = (iso) => {
  if (!iso) return "—";
  const date = parseTimestamp(iso);
  if (Number.isNaN(date.getTime())) return "—";
  const locale = currentLanguage() === "ar" ? "ar-EG-u-nu-latn" : "en-EG";
  return date.toLocaleDateString(locale, {
    timeZone: "Africa/Cairo",
    dateStyle: "medium",
  });
};

export const fmtRelativeTime = (iso, nowMs = Date.now()) => {
  if (!iso) return "—";
  const date = parseTimestamp(iso);
  const ts = date.getTime();
  if (Number.isNaN(ts)) return "—";
  const diffSec = Math.round((nowMs - ts) / 1000);
  const isAr = currentLanguage() === "ar";
  if (diffSec < 0) return fmtDateOnly(iso);
  if (diffSec < 60) return isAr ? "الآن" : "Just now";
  const mins = Math.floor(diffSec / 60);
  if (mins < 60) return isAr ? `منذ ${mins} د` : `${mins} min ago`;
  const hrs = Math.floor(mins / 60);
  if (hrs < 24) return isAr ? `منذ ${hrs} س` : `${hrs}h ago`;
  const days = Math.floor(hrs / 24);
  if (days < 30) return isAr ? `منذ ${days} ي` : `${days}d ago`;
  return fmtDateOnly(iso);
};

export function toast(msg, opts) {
  showToast(msg, 3000, opts);
}

export function isVersionConflict(err) {
  return Boolean(err && err.status === 409 && err.code === "version_conflict");
}

export function showVersionConflictDialog(err, { title = "", onReload = null, reviewFields = null } = {}) {
  const lang = currentLanguage();
  const tr = (s) => translateText(s, lang);
  const current = err?.current || null;
  const dialog = document.createElement("dialog");
  dialog.className = "prop-forward-dialog";
  const heading = title || tr("Record changed");
  const verLine = err?.currentVersion
    ? `${tr("Latest version")}: v${err.currentVersion}${current?.updated_by ? ` (${current.updated_by})` : ""}`
    : "";
  dialog.innerHTML = `<div class="row" style="justify-content:space-between;align-items:center;">
      <h2 style="margin:0;">${esc(heading)}</h2>
      <button type="button" class="btn small" data-close>&times;</button>
    </div>
    <p style="margin:8px 0 4px;">${esc(tr("This record changed since you opened it."))}</p>
    ${verLine ? `<p class="muted small" style="margin:0 0 10px;">${esc(verLine)}</p>` : ""}
    <div class="prop-forward-ad-box" data-review hidden dir="auto"></div>
    <div class="row" style="justify-content:flex-end;gap:8px;margin-top:12px;">
      <button type="button" class="btn" data-close>${esc(tr("Keep editing"))}</button>
      ${current ? `<button type="button" class="btn" data-toggle-review>${esc(tr("Review latest"))}</button>` : ""}
      ${onReload ? `<button type="button" class="btn primary" data-reload>${esc(tr("Reload latest"))}</button>` : ""}
    </div>`;
  document.body.appendChild(dialog);
  dialog.addEventListener("close", () => dialog.remove(), { once: true });
  dialog.querySelectorAll("[data-close]").forEach((b) => { b.onclick = () => dialog.close(); });
  const reviewBtn = dialog.querySelector("[data-toggle-review]");
  const reviewBox = dialog.querySelector("[data-review]");
  if (reviewBtn && reviewBox && current) {
    reviewBtn.onclick = () => {
      if (!reviewBox.hidden) {
        reviewBox.hidden = true;
        return;
      }
      const keys = Array.isArray(reviewFields) && reviewFields.length
        ? reviewFields
        : Object.keys(current).filter((k) => !["custom", "media", "access", "inventories", "assigned_state", "formatted_ad"].includes(k));
      const lines = keys
        .filter((k) => current[k] !== undefined && current[k] !== null && current[k] !== "")
        .map((k) => `${k}: ${typeof current[k] === "object" ? JSON.stringify(current[k]) : String(current[k])}`);
      reviewBox.textContent = lines.join("\n") || JSON.stringify(current, null, 2);
      reviewBox.hidden = false;
    };
  }
  const reloadBtn = dialog.querySelector("[data-reload]");
  if (reloadBtn && onReload) {
    reloadBtn.onclick = () => {
      dialog.close();
      onReload(current);
    };
  }
  dialog.showModal();
}

function _findFieldControl(form, name) {
  const escName = typeof CSS !== "undefined" && CSS.escape ? CSS.escape(name) : name.replace(/"/g, '\\"');
  return (
    form.querySelector(`[name="${escName}"]`)
    || form.querySelector(`[data-multiselect-key="${escName}"]`)
  );
}

function _visualTarget(form, name, control) {
  if (name === "city" && control?.hasAttribute("data-city-value-input")) {
    return control.closest("[data-egypt-location]")?.querySelector("[data-governorate]") || control;
  }
  if (control?.tagName === "SELECT") {
    const wrap = control.closest(".mm-select-wrap");
    if (wrap) return wrap.querySelector(".mm-select-trigger") || control;
  }
  if (control?.type === "hidden") {
    const field = control.closest(".field");
    return field?.querySelector(".mm-pills-editor, .mm-link-wrap, .mm-ms-group, input:not([type=hidden]), textarea") || control;
  }
  return control;
}

export function clearFieldErrors(form) {
  if (!form) return;
  form.querySelectorAll(".err").forEach((n) => n.remove());
  form.querySelectorAll("[aria-invalid]").forEach((n) => n.removeAttribute("aria-invalid"));
  form.querySelectorAll(".field.is-invalid").forEach((n) => n.classList.remove("is-invalid"));
  form.querySelector(".form-error")?.remove();
}

export function clearSingleFieldError(control) {
  if (!control) return;
  control.removeAttribute("aria-invalid");
  const field = control.closest(".field");
  if (field) {
    field.classList.remove("is-invalid");
    field.querySelectorAll("[aria-invalid]").forEach((n) => n.removeAttribute("aria-invalid"));
    field.querySelectorAll(".err").forEach((n) => n.remove());
  }
}

export function markFieldError(form, name, msg) {
  const control = _findFieldControl(form, name);
  const translatedMsg = translateText(msg);
  if (!control) return false;
  control.setAttribute("aria-invalid", "true");
  const visual = _visualTarget(form, name, control);
  if (visual && visual !== control) visual.setAttribute("aria-invalid", "true");
  const field = (visual || control).closest(".field") || control.closest(".field");
  if (field) {
    field.classList.remove("is-invalid");
    void field.offsetWidth;
    field.classList.add("is-invalid");
    field.querySelectorAll(".err").forEach((n) => n.remove());
    const span = document.createElement("span");
    span.className = "err";
    span.textContent = translatedMsg;
    field.append(span);
    if (!field.dataset.errClearBound) {
      field.dataset.errClearBound = "1";
      const onFix = () => clearSingleFieldError(control);
      field.addEventListener("input", onFix);
      field.addEventListener("change", onFix);
    }
  }
  return true;
}

export function showFieldErrors(form, err) {
  clearFieldErrors(form);
  const unplaced = [];
  for (const [name, msg] of Object.entries(err.fields || {})) {
    if (!markFieldError(form, name, msg)) {
      unplaced.push(translateText(msg));
    }
  }
  if (!Object.keys(err.fields || {}).length || unplaced.length) {
    const box = document.createElement("div");
    box.className = "form-error";
    box.setAttribute("role", "alert");
    box.textContent = unplaced[0] || translateText(err.message);
    form.prepend(box);
  }
}

export async function upload(path, file) {
  assertOnlineForWrite(path, "POST");
  const runUpload = async () => {
    const fd = new FormData(); fd.append("file", file);
    let res;
    try { res = await fetch("/api" + path, { method: "POST", headers: { "X-CSRF-Token": csrf }, body: fd, credentials: "same-origin", cache: "no-store" }); }
    catch { throw new ApiError(0, { code: "network", message: "Cannot reach the server." }); }
    const data = await res.json().catch(() => null);
    if (!res.ok) throw new ApiError(res.status, (data && data.error) || {}, data);
    window.dispatchEvent(new CustomEvent("mm:data-mutated", { detail: { path, method: "POST" } }));
    return data;
  };
  const cb = globalThis.CoreBrain;
  return cb ? cb.run([["occipital", "Uploading media"], ["frontal", "Saving media"]], runUpload()) : runUpload();
}

export async function uploadMedia(path, files, { caption = "" } = {}) {
  assertOnlineForWrite(path, "POST");
  const list = Array.isArray(files) ? files.filter(Boolean) : (files ? [files] : []);
  const runUpload = async () => {
    const fd = new FormData();
    list.forEach((f) => fd.append("files", f));
    if (caption) fd.append("caption", caption);
    let res;
    try { res = await fetch("/api" + path, { method: "POST", headers: { "X-CSRF-Token": csrf }, body: fd, credentials: "same-origin", cache: "no-store" }); }
    catch { throw new ApiError(0, { code: "network", message: "Cannot reach the server." }); }
    const data = await res.json().catch(() => null);
    if (!res.ok) throw new ApiError(res.status, (data && data.error) || {}, data);
    window.dispatchEvent(new CustomEvent("mm:data-mutated", { detail: { path, method: "POST" } }));
    return data;
  };
  const cb = globalThis.CoreBrain;
  return cb ? cb.run([["occipital", "Uploading media"], ["frontal", "Sending media"]], runUpload()) : runUpload();
}

export function uploadWithProgress(path, file, { caption = "", onProgress = null, signal = null } = {}) {
  try { assertOnlineForWrite(path, "POST"); } catch (err) { return Promise.reject(err); }
  const promise = new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", "/api" + path, true);
    xhr.withCredentials = true;
    xhr.setRequestHeader("X-CSRF-Token", csrf);
    xhr.setRequestHeader("Accept", "application/json");

    const cleanupSignal = () => {
      if (signal && onAbort) signal.removeEventListener("abort", onAbort);
    };
    const onAbort = () => {
      try { xhr.abort(); } catch { /* ignore */ }
    };
    if (signal) {
      if (signal.aborted) {
        reject(Object.assign(new Error("Upload cancelled."), { name: "AbortError" }));
        return;
      }
      signal.addEventListener("abort", onAbort, { once: true });
    }

    xhr.upload.onprogress = (ev) => {
      if (!onProgress || !ev.lengthComputable || !ev.total) return;
      const pct = Math.max(1, Math.min(100, Math.round((ev.loaded / ev.total) * 100)));
      onProgress(pct, ev.loaded, ev.total);
    };
    xhr.onload = () => {
      cleanupSignal();
      let data = null;
      try { data = JSON.parse(xhr.responseText || "null"); } catch { /* ignore */ }
      if (xhr.status >= 200 && xhr.status < 300) {
        onProgress?.(100, file.size, file.size);
        window.dispatchEvent(new CustomEvent("mm:data-mutated", { detail: { path, method: "POST" } }));
        resolve(data || {});
      } else {
        reject(new ApiError(xhr.status, (data && data.error) || { message: `Upload failed (${xhr.status})` }));
      }
    };
    xhr.onerror = () => {
      cleanupSignal();
      reject(new ApiError(0, { code: "network", message: "Cannot reach the server." }));
    };
    xhr.onabort = () => {
      cleanupSignal();
      reject(Object.assign(new Error("Upload cancelled."), { name: "AbortError" }));
    };

    const fd = new FormData();
    fd.append("file", file);
    if (caption) fd.append("caption", caption);
    xhr.send(fd);
  });
  const cb = globalThis.CoreBrain;
  return cb ? cb.run([["occipital", "Uploading media"], ["frontal", "Saving media"]], promise) : promise;
}

const openDrawers = new Set();
let drawerSequence = 0;

export const closeAllDrawers = () => { [...openDrawers].forEach((h) => h.__drawerClose?.()); openDrawers.clear(); };

export function registerDrawer(holder) {
  const previous = document.activeElement;
  openDrawers.add(holder);
  const panel = holder.querySelector('[role="dialog"]');
  const focusable = () => [...holder.querySelectorAll('a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])')];
  let closed = false;
  const close = () => {
    if (closed) return;
    closed = true;
    holder.removeEventListener("keydown", onKeyDown);
    openDrawers.delete(holder);
    holder.dispatchEvent(new Event("mm:drawer-close"));
    holder.remove();
    if (previous?.isConnected) previous.focus();
  };
  const onKeyDown = (event) => {
    if (event.key === "Escape") { event.preventDefault(); close(); return; }
    if (event.key !== "Tab") return;
    const items = focusable();
    if (!items.length) { event.preventDefault(); panel?.focus(); return; }
    if (event.shiftKey && document.activeElement === items[0]) { event.preventDefault(); items.at(-1).focus(); }
    else if (!event.shiftKey && document.activeElement === items.at(-1)) { event.preventDefault(); items[0].focus(); }
  };
  holder.addEventListener("keydown", onKeyDown);
  holder.__drawerClose = close;
  requestAnimationFrame(() => (focusable()[0] || panel)?.focus());
  return close;
}

export function drawer({ title, body = "", footer = "", wide = false }) {
  const holder = document.createElement("div");
  holder.className = "drawer-holder";
  const titleId = `drawer-title-${++drawerSequence}`;
  const lang = currentLanguage();
  const translatedTitle = translateText(title, lang);
  const closeLabel = lang === "ar" ? "إغلاق" : "Close";
  holder.innerHTML = `<div class="scrim"></div><aside class="drawer${wide ? " wide" : ""}" role="dialog" aria-modal="true" aria-labelledby="${titleId}" tabindex="-1">
    <header><h2 id="${titleId}">${translatedTitle}</h2><button class="btn" data-close type="button">${closeLabel}</button></header>
    <div class="body">${body}</div>${footer ? `<footer>${footer}</footer>` : ""}</aside>`;
  document.body.append(holder);
  const close = registerDrawer(holder);
  const api = { el: holder, body: holder.querySelector(".body"), footer: holder.querySelector("footer"), close };
  holder.querySelectorAll("[data-close], .scrim").forEach((n) => (n.onclick = api.close));
  return api;
}

export function confirmDialog(message, confirmLabel = "Confirm") {
  const lang = currentLanguage();
  if (isMobileViewport()) {
    return confirmSheet({
      title: lang === "ar" ? "يرجى التأكيد" : "Please confirm",
      message,
      confirmLabel,
      cancelLabel: lang === "ar" ? "إلغاء" : "Cancel",
      destructive: true,
    });
  }
  const cancelLabel = lang === "ar" ? "إلغاء" : "Cancel";
  const titleLabel = lang === "ar" ? "يرجى التأكيد" : "Please confirm";
  const d = drawer({
    title: titleLabel,
    body: `<p dir="auto">${esc(translateText(message, lang))}</p>`,
    footer: `<button class="btn" data-close type="button">${cancelLabel}</button><button class="btn danger" id="confirm-action" type="button">${esc(translateText(confirmLabel, lang))}</button>`,
  });
  return new Promise((resolve) => {
    let accepted = false;
    d.el.addEventListener("mm:drawer-close", () => resolve(accepted), { once: true });
    d.el.querySelector("#confirm-action").onclick = () => { accepted = true; d.close(); };
  });
}

export const money = (v, cur = "EGP", { showCurrency = true } = {}) => {
  if (v == null || v === "") return "";
  const isAr = currentLanguage() === "ar";
  const formatted = Number(v).toLocaleString("en-US");
  const code = cur || "EGP";
  if (!showCurrency && code === "EGP") return formatted;
  const curLabel = isAr && code === "EGP" ? "ج.م" : esc(code);
  return `${formatted} ${curLabel}`;
};
export const has = (user, perm) => user.role === "owner" || user.permissions.includes(perm);

export function setButtonLoading(btn, loading = true) {
  if (!btn) return;
  btn.classList.toggle("is-loading", Boolean(loading));
  btn.disabled = Boolean(loading);
  if (loading) btn.setAttribute("aria-busy", "true");
  else btn.removeAttribute("aria-busy");
}

export async function withButtonLoading(btn, fn) {
  setButtonLoading(btn, true);
  try {
    return await fn();
  } finally {
    if (btn?.isConnected) setButtonLoading(btn, false);
  }
}

export function input(name, label, value = "", { type = "text", options, hint = "", rows = 3, readonly = false, searchable, pills = false, link = false, yesLabel = "", noLabel = "", formatThousands = false } = {}) {
  const id = "f-" + name.replace(/\W/g, "_");
  let control;
  if (options && type === "multiselect") {
    const selected = new Set(Array.isArray(value) ? value.map(String) : String(value ?? "").split(",").map((s) => s.trim()).filter(Boolean));
    control = `<div id="${id}" class="mm-multiselect" role="group" aria-label="${esc(label)}">${options.map((o) => {
      const [v, l] = Array.isArray(o) ? o : [o, o || "—"];
      const checked = selected.has(String(v)) ? " checked" : "";
      return `<label class="mm-ms-opt"><input type="checkbox" name="${esc(name)}" value="${esc(v)}"${checked}><span class="mm-ms-check" aria-hidden="true">&#10003;</span><span dir="auto">${esc(l)}</span></label>`;
    }).join("")}</div>`;
  } else if (options) {
    const searchAttr = searchable === true ? ' data-searchable="true"' : searchable === false ? ' data-searchable="false"' : "";
    control = `<select id="${id}" name="${esc(name)}"${searchAttr}>${options.map((o) => { const [v, l] = Array.isArray(o) ? o : [o, o || "—"];
      return `<option value="${esc(v)}" ${String(v) === String(value ?? "") ? "selected" : ""}>${esc(l)}</option>`; }).join("")}</select>`;
  } else if (type === "textarea") {
    control = `<textarea id="${id}" name="${esc(name)}" rows="${rows}"${pills ? ' data-mm-pills="true"' : ""}${readonly ? " readonly" : ""}>${esc(value)}</textarea>`;
  } else if (type === "checkbox" || type === "switch") {
    const yesAttr = yesLabel ? ` data-yes-label="${esc(yesLabel)}"` : "";
    const noAttr = noLabel ? ` data-no-label="${esc(noLabel)}"` : "";
    return `<label class="check field mm-switch-field"><input type="checkbox" id="${id}" name="${esc(name)}"${value ? " checked" : ""}${yesAttr}${noAttr}> <span>${esc(label)}</span></label>`;
  } else {
    const inputType = formatThousands ? "text" : (link && type === "text" ? "url" : type);
    const linkAttr = link || inputType === "url" ? ' data-mm-link="true"' : "";
    const thousandsAttr = formatThousands ? ' data-thousands inputmode="decimal"' : "";
    control = `<input id="${id}" name="${esc(name)}" type="${inputType}"${linkAttr}${thousandsAttr} value="${esc(value)}" ${readonly ? "readonly" : ""}>`;
  }
  return `<div class="field"><label for="${id}">${esc(label)}</label>${control}${hint ? `<span class="muted small">${esc(hint)}</span>` : ""}</div>`;
}

export function pager(el, { page, per_page, total }, go) {
  if (!el) return;
  const totalNum = Math.max(0, Number(total) || 0);
  const perPageNum = Math.max(1, Number(per_page) || 1);
  const pages = Math.max(1, Math.ceil(totalNum / perPageNum));
  if (totalNum <= perPageNum || pages <= 1) {
    el.innerHTML = "";
    el.hidden = true;
    el.onclick = null;
    return;
  }
  el.hidden = false;
  const lang = currentLanguage();
  const summary = translateText(`${totalNum} result${totalNum === 1 ? "" : "s"} · page ${page} of ${pages}`, lang);
  const prevLabel = translateText("Previous", lang);
  const nextLabel = translateText("Next", lang);
  el.innerHTML = `<span class="muted small">${esc(summary)}</span>
    <button class="btn" data-p="${page - 1}" ${page <= 1 ? "disabled" : ""}>${esc(prevLabel)}</button>
    <button class="btn" data-p="${page + 1}" ${page >= pages ? "disabled" : ""}>${esc(nextLabel)}</button>`;
  el.onclick = (e) => { const b = e.target.closest("[data-p]"); if (b && !b.disabled) go(Number(b.dataset.p)); };
}

export const debounce = (fn, ms = 250) => {
  let t;
  const run = (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); };
  run.cancel = () => clearTimeout(t);
  return run;
};

export function savedColumns(key, all, defaults) {
  try { const s = JSON.parse(localStorage.getItem(key)); if (Array.isArray(s)) return s.filter((c) => all.includes(c)); } catch { /* ignore */ }
  return defaults;
}
export const saveColumns = (key, cols) => { try { localStorage.setItem(key, JSON.stringify(cols)); } catch { /* storage may be unavailable */ } };

export function savedDensity(key, fallback = "compact") {
  if (!key) return fallback;
  try {
    const v = localStorage.getItem(key);
    if (v === "compact" || v === "rich") return v;
  } catch { /* ignore */ }
  return fallback;
}
export const saveDensity = (key, val) => {
  if (!key) return;
  try { localStorage.setItem(key, val === "rich" ? "rich" : "compact"); } catch { /* storage may be unavailable */ }
};
