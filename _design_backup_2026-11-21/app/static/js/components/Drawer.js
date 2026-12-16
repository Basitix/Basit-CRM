/**
 * Slide-out Navigation Drawer built on Overlay.
 * 300ms ease-in-out transform, fading scrim backdrop, closes on backdrop tap,
 * swipe (left in LTR, right in RTL), Esc, and after navigation. Returns focus to opener.
 */
import { createOverlay } from "./Overlay.js";
import { createIconButton } from "./Button.js";
import { isRtlDir } from "./state.js";
import { currentLanguage, translateText } from "../i18n.js";

export function createDrawer({
  ariaLabel = "Navigation",
  headerContent = null,
  bodyContent = null,
  footerContent = null,
  className = "",
  returnFocusTo = null,
  onClose = null,
} = {}) {
  const rtl = isRtlDir();
  const overlay = createOverlay({
    className: `m-drawer-root ${className}`.trim(),
    panelClassName: "m-drawer",
    swipeDirection: rtl ? "right" : "left",
    ariaLabel: translateText(ariaLabel, currentLanguage()),
    closeOnBackdrop: true,
    closeOnEscape: true,
    returnFocusTo,
    onClose,
  });

  const header = document.createElement("div");
  header.className = "m-drawer-header";
  if (headerContent instanceof Node) header.appendChild(headerContent);
  else if (typeof headerContent === "string") header.innerHTML = headerContent;
  const closeBtn = createIconButton({
    icon: "close",
    ariaLabel: translateText("Close", currentLanguage()),
    onClick: () => overlay.close(),
  });
  header.appendChild(closeBtn);

  const body = document.createElement("nav");
  body.className = "m-drawer-body m-drawer-nav";
  body.setAttribute("aria-label", translateText(ariaLabel, currentLanguage()));
  if (bodyContent instanceof Node) body.appendChild(bodyContent);
  else if (typeof bodyContent === "string") body.innerHTML = bodyContent;

  const footer = document.createElement("div");
  footer.className = "m-drawer-footer";
  if (footerContent instanceof Node) footer.appendChild(footerContent);
  else if (typeof footerContent === "string") footer.innerHTML = footerContent;

  overlay.panel.append(header, body, footer);

  return {
    ...overlay,
    header,
    body,
    footer,
  };
}
