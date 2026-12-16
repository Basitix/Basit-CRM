/**
 * Toast helper backed by the single #toast host; centered on screen, 3s auto-dismiss
 * or persistent interactive action toast (e.g. PWA update reload prompt).
 */
import { currentLanguage, translateText } from "../i18n.js";

let timer = null;

export function showToast(message, durationMs = 3000, { variant = "info", actionLabel = "", onAction = null, persist = false } = {}) {
  if (typeof document === "undefined" || !message) return;
  let host = document.getElementById("toast");
  if (!host) {
    host = document.createElement("div");
    host.id = "toast";
    host.setAttribute("role", "status");
    document.body.appendChild(host);
  }
  const lang = currentLanguage();
  const translated = translateText(message, lang);
  host.replaceChildren();
  host.dataset.variant = variant || "info";
  host.classList.toggle("has-action", Boolean(actionLabel && typeof onAction === "function"));

  const msgSpan = document.createElement("span");
  msgSpan.textContent = translated;
  host.appendChild(msgSpan);

  if (actionLabel && typeof onAction === "function") {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "toast-action-btn";
    btn.textContent = translateText(actionLabel, lang);
    btn.addEventListener("click", () => {
      clearTimeout(timer);
      host.classList.remove("show", "has-action");
      onAction();
    });
    host.appendChild(btn);
  }

  host.classList.add("show");
  clearTimeout(timer);
  if (!persist && durationMs > 0) {
    timer = setTimeout(() => {
      host.classList.remove("show", "has-action");
    }, durationMs);
  }
}
