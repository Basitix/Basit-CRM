/**
 * BottomSheet component built cleanly on Overlay.
 * Mobile replacement for modals, dropdowns, pickers, filters, and confirmations.
 */
import { createOverlay } from "./Overlay.js";
import { createIconButton } from "./Button.js";
import { currentLanguage, translateText } from "../i18n.js";

let sheetSeq = 0;

export function createBottomSheet({
  title = "",
  content = null,
  footer = null,
  className = "",
  closeOnBackdrop = true,
  returnFocusTo = null,
  onClose = null,
} = {}) {
  const titleId = title ? `m-sheet-title-${++sheetSeq}` : "";
  const overlay = createOverlay({
    className: `m-sheet-root ${className}`.trim(),
    panelClassName: "m-sheet",
    swipeDirection: "down",
    ariaLabelledBy: titleId,
    ariaLabel: title ? "" : "Sheet",
    closeOnBackdrop,
    returnFocusTo,
    onClose,
  });

  const handle = document.createElement("div");
  handle.className = "m-sheet-handle";
  handle.setAttribute("aria-hidden", "true");
  overlay.panel.appendChild(handle);

  let titleEl = null;
  if (title) {
    const header = document.createElement("header");
    header.className = "m-sheet-header";
    titleEl = document.createElement("h2");
    titleEl.id = titleId;
    titleEl.className = "m-sheet-title";
    titleEl.textContent = translateText(title, currentLanguage());
    const closeBtn = createIconButton({
      icon: "close",
      ariaLabel: translateText("Close", currentLanguage()),
      onClick: () => overlay.close(),
    });
    header.append(titleEl, closeBtn);
    overlay.panel.appendChild(header);
  }

  const body = document.createElement("div");
  body.className = "m-sheet-body";
  if (typeof content === "string") body.innerHTML = content;
  else if (content instanceof Node) body.appendChild(content);
  overlay.panel.appendChild(body);

  let footerEl = null;
  if (footer) {
    footerEl = document.createElement("footer");
    footerEl.className = "m-sheet-footer";
    if (typeof footer === "string") footerEl.innerHTML = footer;
    else if (footer instanceof Node) footerEl.appendChild(footer);
    overlay.panel.appendChild(footerEl);
  }

  return {
    ...overlay,
    body,
    footer: footerEl,
    setTitle(nextTitle) {
      if (titleEl) titleEl.textContent = translateText(nextTitle, currentLanguage());
    },
    setContent(nodeOrHtml) {
      body.replaceChildren();
      if (typeof nodeOrHtml === "string") body.innerHTML = nodeOrHtml;
      else if (nodeOrHtml instanceof Node) body.appendChild(nodeOrHtml);
    },
  };
}
