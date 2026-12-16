/**
 * ListRow component: base row for ClientList (64px min-height), SettingsPage (56px), and Drawer links.
 * Slots: leading, title, subtitle, trailing. Supports optional long-press handler and accessible tap feedback.
 */
import { isMobileViewport } from "./state.js";

export function createListRow({
  leading = null,
  title = "",
  titleNode = null,
  subtitle = "",
  subtitleNode = null,
  trailing = null,
  variant = "default", // "default" | "settings" | "drawer" | "destructive"
  as = "button",       // "button" | "a" | "div"
  href = "",
  ariaCurrent = "",
  ariaLabel = "",
  className = "",
  onClick = null,
  onLongPress = null,
} = {}) {
  const row = document.createElement(as);
  if (as === "button") row.type = "button";
  if (as === "a" && href) row.href = href;
  if (ariaCurrent) row.setAttribute("aria-current", ariaCurrent);
  if (ariaLabel) row.setAttribute("aria-label", ariaLabel);

  row.className = `m-list-row m-list-row--${variant} ${className}`.trim();

  if (leading) {
    const leadEl = document.createElement("span");
    leadEl.className = "m-list-row-leading";
    if (leading instanceof Node) leadEl.appendChild(leading);
    else leadEl.innerHTML = String(leading);
    row.appendChild(leadEl);
  }

  const content = document.createElement("span");
  content.className = "m-list-row-content";

  if (titleNode instanceof Node) {
    content.appendChild(titleNode);
  } else if (title !== undefined && title !== null) {
    const titleEl = document.createElement("span");
    titleEl.className = "m-list-row-title";
    titleEl.dir = "auto";
    const titleBdi = document.createElement("bdi");
    titleBdi.className = "dt-bdi-text";
    titleBdi.dir = "auto";
    titleBdi.textContent = String(title);
    titleEl.appendChild(titleBdi);
    content.appendChild(titleEl);
  }

  if (subtitleNode instanceof Node) {
    content.appendChild(subtitleNode);
  } else if (subtitle) {
    const subEl = document.createElement("span");
    subEl.className = "m-list-row-subtitle";
    subEl.dir = "auto";
    subEl.textContent = String(subtitle);
    content.appendChild(subEl);
  }
  row.appendChild(content);

  if (trailing) {
    const trailEl = document.createElement("span");
    trailEl.className = "m-list-row-trailing";
    if (trailing instanceof Node) trailEl.appendChild(trailing);
    else trailEl.innerHTML = String(trailing);
    row.appendChild(trailEl);
  }

  let longPressTimer = null;
  let longPressed = false;
  if (onLongPress) {
    row.addEventListener("pointerdown", (ev) => {
      if (ev.button && ev.button !== 0) return;
      longPressed = false;
      clearTimeout(longPressTimer);
      longPressTimer = setTimeout(() => {
        longPressed = true;
        onLongPress(ev, row);
      }, 480);
    }, { passive: true });
    const cancel = () => clearTimeout(longPressTimer);
    row.addEventListener("pointerup", cancel);
    row.addEventListener("pointercancel", cancel);
    row.addEventListener("pointermove", cancel, { passive: true });
    row.addEventListener("contextmenu", (ev) => {
      if (isMobileViewport()) {
        ev.preventDefault();
        onLongPress(ev, row);
      }
    });
  }

  if (onClick) {
    row.addEventListener("click", (ev) => {
      if (longPressed) {
        ev.preventDefault();
        longPressed = false;
        return;
      }
      onClick(ev, row);
    });
  }

  return row;
}
