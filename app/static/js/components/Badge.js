/**
 * Badge components:
 * - createUnreadBadge: emerald accent bg, black text, pill, min 20px, 12px/600.
 * - createStatusPill: pairs color with explicit text/icon (never color alone).
 */
import { createIcon } from "./icons.js";
import { currentLanguage, translateText } from "../i18n.js";

export function createUnreadBadge(count, { max = 99, className = "" } = {}) {
  const n = Number(count) || 0;
  const badge = document.createElement("span");
  badge.className = `m-unread-badge ${className}`.trim();
  if (n <= 0) {
    badge.hidden = true;
    return badge;
  }
  badge.textContent = n > max ? `${max}+` : String(n);
  badge.setAttribute("aria-label", `${n}`);
  return badge;
}

export function createStatusPill({
  label = "",
  icon = "",
  variant = "neutral", // "neutral" | "success" | "warning" | "danger"
  className = "",
} = {}) {
  const pill = document.createElement("span");
  pill.className = `m-status-pill m-status-pill--${variant} ${className}`.trim();
  if (icon) pill.appendChild(createIcon(icon, { className: "m-status-pill-icon" }));
  const text = document.createElement("span");
  text.textContent = translateText(label, currentLanguage());
  pill.appendChild(text);
  return pill;
}
