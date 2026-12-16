/**
 * EmptyState: one short line plus a single clear action.
 */
import { createButton } from "./Button.js";
import { createIcon } from "./icons.js";
import { currentLanguage, translateText } from "../i18n.js";

export function createEmptyState({
  icon = "inbox",
  message = "Nothing yet.",
  actionLabel = "",
  href = "",
  onAction = null,
  className = "",
} = {}) {
  const lang = currentLanguage();
  const wrap = document.createElement("div");
  wrap.className = `m-empty-state ${className}`.trim();

  if (icon) {
    wrap.appendChild(createIcon(icon, { className: "m-icon m-empty-icon" }));
  }

  const p = document.createElement("p");
  p.className = "m-empty-text";
  p.textContent = translateText(message, lang);
  wrap.appendChild(p);

  if (actionLabel) {
    if (href) {
      const a = document.createElement("a");
      a.href = href;
      a.className = "m-btn m-btn--primary m-btn--md";
      a.textContent = translateText(actionLabel, lang);
      wrap.appendChild(a);
    } else if (onAction) {
      wrap.appendChild(createButton({
        label: translateText(actionLabel, lang),
        variant: "primary",
        onClick: onAction,
      }));
    }
  }

  return wrap;
}
