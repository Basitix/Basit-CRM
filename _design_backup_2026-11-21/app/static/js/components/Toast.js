/**
 * Toast helper backed by the single #toast host; positioned bottom above thumb zone, 3s auto-dismiss
 * or persistent interactive action toast (e.g. PWA update reload prompt).
 */
import { currentLanguage, translateText } from "../i18n.js";

let timer = null;

export function showToast(message, durationMs = 3000, { actionLabel = "", onAction = null, persist = false } = {}) {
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

  const wasVisible = host.classList.contains("show");
  if (wasVisible) {
    host.classList.remove("is-bouncing");
    void host.offsetWidth;
    host.classList.add("is-bouncing");
  }
  host.classList.add("show");
  clearTimeout(timer);
  if (!persist && durationMs > 0) {
    timer = setTimeout(() => {
      host.classList.remove("show", "has-action", "is-bouncing");
    }, durationMs);
  }
}
