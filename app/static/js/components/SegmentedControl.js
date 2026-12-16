/**
 * SegmentedControl: clean pill tab switcher for views and filters (min 44px touch target).
 */
import { currentLanguage, translateText } from "../i18n.js";

export function createSegmentedControl({
  items = [], // [{ id, label, href? }]
  activeId = "",
  ariaLabel = "View switcher",
  className = "",
  onChange = null,
} = {}) {
  const lang = currentLanguage();
  const wrap = document.createElement("div");
  wrap.className = `m-segmented ${className}`.trim();
  wrap.setAttribute("role", "tablist");
  wrap.setAttribute("aria-label", translateText(ariaLabel, lang));

  const controls = items.map((item) => {
    const el = document.createElement(item.href ? "a" : "button");
    if (!item.href) el.type = "button";
    else el.href = item.href;
    el.className = `m-segmented-item${item.id === activeId ? " is-active" : ""}`;
    el.setAttribute("role", "tab");
    el.setAttribute("aria-selected", String(item.id === activeId));
    el.dataset.segId = item.id;
    el.textContent = translateText(item.label, lang);
    el.addEventListener("click", (ev) => {
      if (!item.href) ev.preventDefault();
      setActive(item.id);
      onChange?.(item.id, item, ev);
    });
    wrap.appendChild(el);
    return el;
  });

  function setActive(nextId) {
    controls.forEach((btn) => {
      const on = btn.dataset.segId === nextId;
      btn.classList.toggle("is-active", on);
      btn.setAttribute("aria-selected", String(on));
    });
  }

  return { el: wrap, setActive };
}
