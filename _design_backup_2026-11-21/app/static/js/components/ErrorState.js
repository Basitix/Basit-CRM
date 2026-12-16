/**
 * ErrorState: inline error message with a Retry button while preserving cached data below it.
 */
import { createButton } from "./Button.js";
import { createIcon } from "./icons.js";
import { currentLanguage, translateText } from "../i18n.js";

export function createErrorState({
  message = "Something went wrong.",
  retryLabel = "Retry",
  onRetry = null,
  className = "",
} = {}) {
  const lang = currentLanguage();
  const wrap = document.createElement("div");
  wrap.className = `m-error-state ${className}`.trim();
  wrap.setAttribute("role", "alert");

  const lead = createIcon("alert", { className: "m-icon m-error-icon" });
  const msg = document.createElement("span");
  msg.className = "m-error-text";
  msg.textContent = translateText(message, lang);
  wrap.append(lead, msg);

  if (onRetry) {
    wrap.appendChild(createButton({
      label: translateText(retryLabel, lang),
      variant: "ghost",
      size: "sm",
      onClick: onRetry,
    }));
  }

  return wrap;
}
