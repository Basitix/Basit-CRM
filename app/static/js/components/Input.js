/**
 * Input, SearchInput, and auto-growing Textarea (16px minimum text, >=44px high,
 * elevated card surface, 12px radius, subtle border, optional error state).
 */
import { createIcon } from "./icons.js";
import { createIconButton } from "./Button.js";
import { currentLanguage, translateText } from "../i18n.js";

export function createInput({
  id = "",
  name = "",
  type = "text",
  value = "",
  placeholder = "",
  ariaLabel = "",
  error = "",
  disabled = false,
  autocomplete = "off",
  className = "",
  onInput = null,
} = {}) {
  const wrap = document.createElement("div");
  wrap.className = `m-input-wrap ${error ? "has-error" : ""} ${className}`.trim();

  const input = document.createElement("input");
  input.type = type;
  input.className = "m-input";
  if (id) input.id = id;
  if (name) input.name = name;
  input.value = value;
  input.placeholder = placeholder ? translateText(placeholder, currentLanguage()) : "";
  if (ariaLabel) input.setAttribute("aria-label", translateText(ariaLabel, currentLanguage()));
  if (autocomplete) input.autocomplete = autocomplete;
  input.disabled = Boolean(disabled);
  if (error) input.setAttribute("aria-invalid", "true");
  wrap.appendChild(input);

  const errEl = document.createElement("span");
  errEl.className = "m-input-error";
  errEl.hidden = !error;
  errEl.textContent = error ? translateText(error, currentLanguage()) : "";
  wrap.appendChild(errEl);

  if (onInput) input.addEventListener("input", () => onInput(input.value, input));

  return {
    el: wrap,
    input,
    setError(msg) {
      const txt = msg ? translateText(msg, currentLanguage()) : "";
      errEl.textContent = txt;
      errEl.hidden = !txt;
      wrap.classList.toggle("has-error", Boolean(txt));
      if (txt) input.setAttribute("aria-invalid", "true");
      else input.removeAttribute("aria-invalid");
    },
  };
}

export function createSearchInput({
  id = "",
  value = "",
  placeholder = "Search...",
  ariaLabel = "Search",
  className = "",
  onInput = null,
  onClear = null,
} = {}) {
  const wrap = document.createElement("div");
  wrap.className = `m-search-wrap ${className}`.trim();

  const iconEl = createIcon("search", { className: "m-icon m-search-icon" });
  const input = document.createElement("input");
  input.type = "search";
  input.className = "m-search-input";
  if (id) input.id = id;
  input.value = value;
  input.autocomplete = "off";
  input.placeholder = translateText(placeholder, currentLanguage());
  input.setAttribute("aria-label", translateText(ariaLabel, currentLanguage()));

  const clearBtn = createIconButton({
    icon: "close",
    ariaLabel: translateText("Clear", currentLanguage()),
    className: "m-search-clear",
    onClick: () => {
      input.value = "";
      clearBtn.hidden = true;
      onClear?.();
      onInput?.("", input);
      input.focus();
    },
  });
  clearBtn.hidden = !value;

  let lastPulseAt = 0;
  input.addEventListener("input", () => {
    clearBtn.hidden = !input.value;
    const now = typeof performance !== "undefined" ? performance.now() : Date.now();
    if (now - lastPulseAt >= 180) {
      lastPulseAt = now;
      globalThis.CoreBrain?.pulse("temporal", { label: "Listening...", duration: 420 });
    }
    onInput?.(input.value, input);
  });

  wrap.append(iconEl, input, clearBtn);
  return {
    el: wrap,
    input,
    setValue(v) {
      input.value = v || "";
      clearBtn.hidden = !input.value;
    },
  };
}

export function createTextarea({
  id = "",
  value = "",
  placeholder = "",
  ariaLabel = "Message",
  maxRows = 4,
  minHeight = 44,
  className = "",
  onInput = null,
  onSubmitKey = null,
} = {}) {
  const ta = document.createElement("textarea");
  ta.rows = 1;
  ta.className = `m-textarea ${className}`.trim();
  if (id) ta.id = id;
  ta.value = value;
  ta.dir = "auto";
  ta.placeholder = placeholder ? translateText(placeholder, currentLanguage()) : "";
  ta.setAttribute("aria-label", translateText(ariaLabel, currentLanguage()));

  const syncHeight = () => {
    ta.style.height = "auto";
    const lineHeight = 20;
    const verticalPad = 18;
    const maxHeight = lineHeight * maxRows + verticalPad;
    const next = Math.min(Math.max(minHeight, ta.scrollHeight), maxHeight);
    ta.style.height = `${next}px`;
    ta.style.overflowY = ta.scrollHeight > maxHeight ? "auto" : "hidden";
  };

  ta.addEventListener("input", () => {
    syncHeight();
    onInput?.(ta.value, ta);
  });

  if (onSubmitKey) {
    ta.addEventListener("keydown", (ev) => {
      if (ev.key === "Enter" && !ev.shiftKey) {
        ev.preventDefault();
        onSubmitKey(ta.value, ev);
      }
    });
  }

  requestAnimationFrame(syncHeight);

  return {
    el: ta,
    syncHeight,
    setValue(v) {
      ta.value = v || "";
      syncHeight();
    },
  };
}
