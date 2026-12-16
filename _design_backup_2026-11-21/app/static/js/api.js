import { currentLanguage, translateText } from "./i18n.js";
import { isMobileViewport } from "./components/state.js";
import { showToast } from "./components/Toast.js";
import { confirmSheet } from "./components/ConfirmSheet.js";

// Shared client and UI primitives stay in one canonical module so every screen shares CSRF and drawer state.
let csrf = "";
export const setCsrf = (t) => { csrf = t; };
export const getCsrf = () => csrf;

export class ApiError extends Error {
  constructor(status, err) {
    super(err.message || "Request failed.");
    this.status = status; this.code = err.code; this.fields = err.fields || {};
  }
}

export async function api(path, { method = "GET", body, signal } = {}) {
  const headers = { Accept: "application/json" };
  if (method !== "GET") { headers["Content-Type"] = "application/json"; headers["X-CSRF-Token"] = csrf; }
  let res;
  try {
    res = await fetch("/api" + path, { method, headers, credentials: "same-origin", cache: "no-store", signal,
      body: body === undefined ? undefined : JSON.stringify(body) });
  } catch (err) {
    if (err && err.name === "AbortError") throw err;
    throw new ApiError(0, { code: "network", message: "Cannot reach the server. Check that CoreCRM is running." });
  }
  const data = await res.json().catch(() => null);
  if (!res.ok) throw new ApiError(res.status, (data && data.error) || {});
  if (method !== "GET") {
    window.dispatchEvent(new CustomEvent("mm:data-mutated", { detail: { path, method } }));
  }
  return data;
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
  const locale = currentLanguage() === "ar" ? "ar-EG" : "en-EG";
  return Number.isNaN(date.getTime()) ? "—" : date.toLocaleString(locale, {
    timeZone: "Africa/Cairo", dateStyle: "medium", timeStyle: "short", hour12: true,
  });
};

export function toast(msg) {
  showToast(msg, 3000);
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
  const fd = new FormData(); fd.append("file", file);
  let res;
  try { res = await fetch("/api" + path, { method: "POST", headers: { "X-CSRF-Token": csrf }, body: fd, credentials: "same-origin", cache: "no-store" }); }
  catch { throw new ApiError(0, { code: "network", message: "Cannot reach the server." }); }
  const data = await res.json().catch(() => null);
  if (!res.ok) throw new ApiError(res.status, (data && data.error) || {});
  window.dispatchEvent(new CustomEvent("mm:data-mutated", { detail: { path, method: "POST" } }));
  return data;
}

export function uploadWithProgress(path, file, { caption = "", onProgress = null, signal = null } = {}) {
  return new Promise((resolve, reject) => {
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
  const locale = isAr ? "ar-EG" : "en-US";
  const formatted = Number(v).toLocaleString(locale);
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

export function input(name, label, value = "", { type = "text", options, hint = "", rows = 3, readonly = false, floating, searchable, pills = false, link = false, yesLabel = "", noLabel = "" } = {}) {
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
    const inputType = link && type === "text" ? "url" : type;
    const linkAttr = link || inputType === "url" ? ' data-mm-link="true"' : "";
    const useFloating = Boolean(floating);
    if (useFloating) {
      return `<div class="field field-float"><input id="${id}" name="${esc(name)}" type="${inputType}"${linkAttr} value="${esc(value)}" placeholder=" " ${readonly ? "readonly" : ""}><label for="${id}">${esc(label)}</label>${hint ? `<span class="muted small">${esc(hint)}</span>` : ""}</div>`;
    }
    control = `<input id="${id}" name="${esc(name)}" type="${inputType}"${linkAttr} value="${esc(value)}" ${readonly ? "readonly" : ""}>`;
  }
  return `<div class="field"><label for="${id}">${esc(label)}</label>${control}${hint ? `<span class="muted small">${esc(hint)}</span>` : ""}</div>`;
}

export function pager(el, { page, per_page, total }, go) {
  const lang = currentLanguage();
  const pages = Math.max(1, Math.ceil(total / per_page));
  const summary = translateText(`${total} result${total === 1 ? "" : "s"} · page ${page} of ${pages}`, lang);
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
