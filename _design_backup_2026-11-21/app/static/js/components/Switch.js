/**
 * Switch / Toggle for Settings: >= 44px touch target, role="switch", aria-checked.
 */
import { currentLanguage, translateText } from "../i18n.js";

export function createSwitch({
  id = "",
  label = "",
  subtitle = "",
  checked = false,
  disabled = false,
  className = "",
  onChange = null,
} = {}) {
  const lang = currentLanguage();
  const btn = document.createElement("button");
  btn.type = "button";
  if (id) btn.id = id;
  btn.className = `m-switch-row ${className}`.trim();
  btn.setAttribute("role", "switch");
  btn.setAttribute("aria-checked", String(Boolean(checked)));
  btn.disabled = Boolean(disabled);

  const textCol = document.createElement("span");
  textCol.className = "m-switch-text";

  const titleEl = document.createElement("span");
  titleEl.className = "m-list-row-title";
  titleEl.textContent = translateText(label, lang);
  textCol.appendChild(titleEl);

  if (subtitle) {
    const subEl = document.createElement("span");
    subEl.className = "m-list-row-subtitle";
    subEl.textContent = translateText(subtitle, lang);
    textCol.appendChild(subEl);
  }

  const track = document.createElement("span");
  track.className = "m-switch-track";
  track.setAttribute("aria-hidden", "true");
  const thumb = document.createElement("span");
  thumb.className = "m-switch-thumb";
  track.appendChild(thumb);

  btn.append(textCol, track);

  let isChecked = Boolean(checked);
  const setChecked = (next) => {
    isChecked = Boolean(next);
    btn.setAttribute("aria-checked", String(isChecked));
    btn.classList.toggle("is-checked", isChecked);
  };
  setChecked(isChecked);

  btn.addEventListener("click", () => {
    if (btn.disabled) return;
    setChecked(!isChecked);
    onChange?.(isChecked, btn);
  });

  return {
    el: btn,
    setChecked,
    isChecked: () => isChecked,
  };
}
