import { esc } from "./api.js";
import { translateText, currentLanguage } from "./i18n.js";
import { isMobileViewport } from "./components/state.js";
import { createBottomSheet } from "./components/BottomSheet.js";
import { createSearchInput } from "./components/Input.js";
import { createListRow } from "./components/ListRow.js";
import { createIcon } from "./components/icons.js";

const VIEWPORT_PAD = 8;
const SELECT_VALUE_DESC = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "value");
const SELECT_INDEX_DESC = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "selectedIndex");
const TEXTAREA_VALUE_DESC = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value");
const INPUT_VALUE_DESC = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value");

let activeOverlayCleanup = null;
let autoUpgradeInstalled = false;
let expandDelegationInstalled = false;

export const UI_ICONS = {
  open: "M15 12a3 3 0 11-6 0 3 3 0 016 0z M2.458 12C3.732 7.943 7.523 5 12 5c4.478 0 8.268 2.943 9.542 7-1.274 4.057-5.064 7-9.542 7-4.477 0-8.268-2.943-9.542-7z",
  edit: "M11 5H6a2 2 0 00-2 2v11a2 2 0 002 2h11a2 2 0 002-2v-5m-1.414-9.414a2 2 0 112.828 2.828L11.828 15H9v-2.828l8.586-8.586z",
  trash: "M19 7l-.867 12.142A2 2 0 0116.138 21H7.862a2 2 0 01-1.995-1.858L5 7m5 4v6m4-6v6m1-10V4a1 1 0 00-1-1h-4a1 1 0 00-1 1v3M4 7h16",
  plus: "M12 4v16m8-8H4",
  link: "M13.828 10.172a4 4 0 00-5.656 0l-4 4a4 4 0 105.656 5.656l1.102-1.101m-.758-4.899a4 4 0 005.656 0l4-4a4 4 0 00-5.656-5.656l-1.1 1.1",
  shield: "M12 15v2m-6 4h12a2 2 0 002-2v-6a2 2 0 00-2-2H6a2 2 0 00-2 2v6a2 2 0 002 2zm10-10V7a4 4 0 00-8 0v4h8z",
  send: "M12 19l9 2-9-18-9 18 9-2zm0 0v-8",
  check: "M5 13l4 4L19 7",
  copy: "M8 16H6a2 2 0 01-2-2V6a2 2 0 012-2h8a2 2 0 012 2v2m-6 12h8a2 2 0 002-2v-8a2 2 0 00-2-2h-8a2 2 0 00-2 2v8a2 2 0 002 2z",
  chevron: "M6 9l6 6 6-6",
};

function iconSvg(pathData, cls = "mm-icon") {
  if (!pathData) return "";
  return `<svg class="${cls}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${pathData}"></path></svg>`;
}

export function isRtl() {
  return document.body?.classList.contains("rtl") || document.documentElement?.dir === "rtl" || currentLanguage() === "ar";
}

function uiLabel(en, ar) {
  if (isRtl()) return ar;
  return translateText(en) || en;
}

function normalizeSearch(value) {
  return String(value || "")
    .toLocaleLowerCase()
    .replace(/[أإآ]/g, "ا")
    .replace(/ة/g, "ه")
    .replace(/ى/g, "ي")
    .trim();
}

export function portalContainer(anchorEl = null) {
  const openDialog = anchorEl?.closest?.("dialog[open]");
  return openDialog || document.body;
}

export function closeFloatingMenus() {
  if (typeof activeOverlayCleanup === "function") {
    const fn = activeOverlayCleanup;
    activeOverlayCleanup = null;
    fn();
  }
}

export function registerFloatingMenu(cleanupFn) {
  closeFloatingMenus();
  activeOverlayCleanup = typeof cleanupFn === "function" ? cleanupFn : null;
  return () => {
    if (activeOverlayCleanup === cleanupFn) activeOverlayCleanup = null;
  };
}

export function positionFloatingMenu(anchor, menuEl, { matchWidth = false, minWidth = 180, maxWidth = 380, gap = 4, portalTarget = null } = {}) {
  const portal = portalContainer(portalTarget || (anchor instanceof Element ? anchor : null));
  if (menuEl.parentElement !== portal) portal.append(menuEl);
  menuEl.style.position = "fixed";
  menuEl.style.left = "0px";
  menuEl.style.top = "0px";
  menuEl.style.maxHeight = "";

  const vw = window.innerWidth || document.documentElement.clientWidth || 1024;
  const vh = window.innerHeight || document.documentElement.clientHeight || 768;
  const isPoint = !(anchor instanceof Element);
  const rect = isPoint
    ? { left: anchor.x ?? 0, right: anchor.x ?? 0, top: anchor.y ?? 0, bottom: anchor.y ?? 0, width: 0, height: 0 }
    : anchor.getBoundingClientRect();

  if (matchWidth) {
    const width = Math.min(vw - VIEWPORT_PAD * 2, Math.max(rect.width, minWidth));
    menuEl.style.width = `${Math.round(width)}px`;
  } else {
    menuEl.style.minWidth = `${Math.min(minWidth, vw - VIEWPORT_PAD * 2)}px`;
    menuEl.style.maxWidth = `${Math.min(maxWidth, vw - VIEWPORT_PAD * 2)}px`;
  }

  const mRect = menuEl.getBoundingClientRect();
  const spaceBelow = Math.max(80, vh - rect.bottom - gap - VIEWPORT_PAD);
  const spaceAbove = Math.max(80, rect.top - gap - VIEWPORT_PAD);
  const placeAbove = mRect.height > spaceBelow && spaceAbove > spaceBelow;
  const availableH = Math.max(120, placeAbove ? spaceAbove : spaceBelow);

  const listInner = menuEl.querySelector("[data-menu-scroll]");
  if (listInner) {
    const chromeH = Math.max(0, mRect.height - listInner.getBoundingClientRect().height);
    listInner.style.maxHeight = `${Math.max(96, Math.floor(availableH - chromeH))}px`;
  } else if (mRect.height > availableH) {
    menuEl.style.maxHeight = `${Math.floor(availableH)}px`;
  }

  const finalRect = menuEl.getBoundingClientRect();
  const rtl = isRtl();
  let left;
  if (isPoint) {
    left = rtl ? rect.left - finalRect.width : rect.left;
  } else {
    left = rtl ? rect.right - finalRect.width : rect.left;
  }
  left = Math.max(VIEWPORT_PAD, Math.min(left, vw - finalRect.width - VIEWPORT_PAD));

  let top = placeAbove ? rect.top - finalRect.height - gap : rect.bottom + gap;
  top = Math.max(VIEWPORT_PAD, Math.min(top, vh - finalRect.height - VIEWPORT_PAD));

  menuEl.style.left = `${Math.round(left)}px`;
  menuEl.style.top = `${Math.round(top)}px`;
  menuEl.dataset.placement = placeAbove ? "top" : "bottom";
}

// ---------- Themed Fixed Dropdown & Dropdown Search ----------
export function enhanceSelect(selectEl) {
  if (!(selectEl instanceof HTMLSelectElement)) return null;
  if (selectEl.multiple || selectEl.dataset.nativeSelect === "1") return null;
  if (selectEl.dataset.mmEnhanced === "1" && selectEl._mmSelectApi) {
    selectEl._mmSelectApi.sync();
    return selectEl._mmSelectApi;
  }

  const parent = selectEl.parentElement;
  if (!parent) return null;

  const isCompact = Boolean(selectEl.closest(".field-inline, .toolbar, .wa-period-controls, .page-head"));
  const wrap = document.createElement("span");
  wrap.className = `mm-select-wrap${isCompact ? " is-compact" : ""}`;
  parent.insertBefore(wrap, selectEl);
  wrap.append(selectEl);

  selectEl.dataset.mmEnhanced = "1";
  selectEl.classList.add("mm-select-native");
  selectEl.tabIndex = -1;
  selectEl.setAttribute("aria-hidden", "true");

  const trigger = document.createElement("button");
  trigger.type = "button";
  trigger.className = "mm-select-trigger";
  trigger.setAttribute("aria-haspopup", "listbox");
  trigger.setAttribute("aria-expanded", "false");
  const labelText = selectEl.getAttribute("aria-label")
    || (selectEl.id ? parent.closest(".field, label")?.querySelector(`label[for="${CSS.escape(selectEl.id)}"]`)?.textContent?.trim() : "");
  if (labelText) trigger.setAttribute("aria-label", labelText);

  const valueSpan = document.createElement("span");
  valueSpan.className = "mm-select-value";
  valueSpan.setAttribute("dir", "auto");
  const arrowSpan = document.createElement("span");
  arrowSpan.className = "mm-select-arrow";
  arrowSpan.innerHTML = iconSvg(UI_ICONS.chevron, "mm-chevron");
  trigger.append(valueSpan, arrowSpan);
  wrap.append(trigger);

  let menuCleanup = null;

  const currentOption = () => {
    const idx = selectEl.selectedIndex;
    return (idx >= 0 ? selectEl.options[idx] : null) || [...selectEl.options].find((o) => o.selected) || selectEl.options[0] || null;
  };

  const syncTrigger = () => {
    const opt = currentOption();
    const rawText = opt ? (opt.textContent || "").trim() : "";
    const lang = currentLanguage();
    const text = rawText ? (translateText(rawText, lang) || rawText) : "";
    const isPlaceholder = !opt || (opt.value === "" && /^(any|choose|select|all|اختر|الكل|—)/i.test(rawText));
    valueSpan.textContent = text || "—";
    trigger.classList.toggle("is-placeholder", isPlaceholder);
    trigger.disabled = Boolean(selectEl.disabled);
    const invalid = selectEl.getAttribute("aria-invalid") === "true";
    if (invalid) trigger.setAttribute("aria-invalid", "true");
    else trigger.removeAttribute("aria-invalid");
  };

  if (SELECT_VALUE_DESC?.configurable !== false && !Object.getOwnPropertyDescriptor(selectEl, "value")) {
    Object.defineProperty(selectEl, "value", {
      configurable: true,
      get() { return SELECT_VALUE_DESC.get.call(this); },
      set(v) {
        SELECT_VALUE_DESC.set.call(this, v);
        syncTrigger();
      },
    });
  }
  if (SELECT_INDEX_DESC?.configurable !== false && !Object.getOwnPropertyDescriptor(selectEl, "selectedIndex")) {
    Object.defineProperty(selectEl, "selectedIndex", {
      configurable: true,
      get() { return SELECT_INDEX_DESC.get.call(this); },
      set(v) {
        SELECT_INDEX_DESC.set.call(this, v);
        syncTrigger();
      },
    });
  }

  const closeMenu = ({ restoreFocus = false } = {}) => {
    if (menuCleanup) {
      const fn = menuCleanup;
      menuCleanup = null;
      fn(restoreFocus);
    }
  };

  const openMenu = () => {
    if (selectEl.disabled) return;
    if (menuCleanup) { closeMenu(); return; }
    closeFloatingMenus();

    const lang = currentLanguage();
    const options = [...selectEl.options].map((o, index) => {
      const raw = (o.textContent || "").trim() || o.value || "—";
      const label = translateText(raw, lang) || raw;
      return {
        index,
        value: o.value,
        label,
        raw,
        disabled: o.disabled,
        selected: index === selectEl.selectedIndex || (selectEl.selectedIndex < 0 && o.value === selectEl.value),
      };
    });
    const searchable = selectEl.dataset.searchable === "true" || (selectEl.dataset.searchable !== "false" && options.length >= 6);

    if (isMobileViewport()) {
      const sheetBody = document.createElement("div");
      const sheetList = document.createElement("ul");
      sheetList.className = "m-sheet-select-list";
      sheetList.setAttribute("role", "listbox");

      let sheetFiltered = options;
      const sheet = createBottomSheet({
        title: labelText || uiLabel("Select options", "تحديد الخيارات"),
        content: sheetBody,
        returnFocusTo: trigger,
        onClose: () => {
          trigger.setAttribute("aria-expanded", "false");
          trigger.classList.remove("is-open");
          menuCleanup = null;
        },
      });

      const drawSheetItems = () => {
        sheetList.replaceChildren();
        if (!sheetFiltered.length) {
          const emptyLi = document.createElement("li");
          emptyLi.className = "mm-menu-empty";
          emptyLi.textContent = uiLabel("No match", "لا يوجد تطابق");
          sheetList.appendChild(emptyLi);
          return;
        }
        sheetFiltered.forEach((opt) => {
          const li = document.createElement("li");
          const row = createListRow({
            title: opt.label,
            trailing: opt.selected ? createIcon("check") : null,
            variant: "settings",
            ariaCurrent: opt.selected ? "true" : "",
            onClick: () => {
              if (opt.disabled) return;
              const changed = selectEl.value !== opt.value || selectEl.selectedIndex !== opt.index;
              if (SELECT_INDEX_DESC?.set) SELECT_INDEX_DESC.set.call(selectEl, opt.index);
              else if (SELECT_VALUE_DESC?.set) SELECT_VALUE_DESC.set.call(selectEl, opt.value);
              syncTrigger();
              sheet.close();
              if (changed) {
                selectEl.dispatchEvent(new Event("input", { bubbles: true }));
                selectEl.dispatchEvent(new Event("change", { bubbles: true }));
              }
            },
          });
          if (opt.disabled) row.disabled = true;
          li.appendChild(row);
          sheetList.appendChild(li);
        });
      };

      if (searchable) {
        const searchCtrl = createSearchInput({
          placeholder: uiLabel("Search...", "بحث..."),
          ariaLabel: uiLabel("Search options", "بحث في الخيارات"),
          className: "m-sheet-select-search",
          onInput: (val) => {
            const q = normalizeSearch(val);
            sheetFiltered = q
              ? options.filter((o) => normalizeSearch(o.label).includes(q) || normalizeSearch(o.raw).includes(q) || normalizeSearch(o.value).includes(q))
              : options;
            drawSheetItems();
          },
        });
        sheetBody.appendChild(searchCtrl.el);
      }

      sheetBody.appendChild(sheetList);
      drawSheetItems();
      trigger.setAttribute("aria-expanded", "true");
      trigger.classList.add("is-open");
      menuCleanup = () => sheet.close();
      activeOverlayCleanup = () => sheet.close({ immediate: true });
      sheet.open();
      return;
    }

    const menu = document.createElement("div");
    menu.className = "mm-floating-menu mm-select-menu";
    menu.setAttribute("role", "presentation");

    let searchInput = null;
    if (searchable) {
      const searchWrap = document.createElement("div");
      searchWrap.className = "mm-menu-search-wrap";
      searchInput = document.createElement("input");
      searchInput.type = "search";
      searchInput.className = "mm-menu-search";
      searchInput.placeholder = uiLabel("Search...", "بحث...");
      searchInput.setAttribute("aria-label", uiLabel("Search options", "بحث في الخيارات"));
      searchInput.autocomplete = "off";
      searchWrap.append(searchInput);
      menu.append(searchWrap);
    }

    const listEl = document.createElement("ul");
    listEl.className = "mm-menu-list";
    listEl.setAttribute("role", "listbox");
    listEl.setAttribute("data-menu-scroll", "1");
    menu.append(listEl);

    let filtered = options;
    let activeIdx = Math.max(0, filtered.findIndex((o) => o.selected && !o.disabled));
    if (filtered[activeIdx]?.disabled) activeIdx = filtered.findIndex((o) => !o.disabled);

    const reposition = () => {
      if (!trigger.isConnected) { closeFloatingMenus(); return; }
      positionFloatingMenu(trigger, menu, { matchWidth: true, minWidth: isCompact ? 170 : 210, maxWidth: 460 });
    };

    const renderItems = () => {
      if (!filtered.length) {
        listEl.innerHTML = `<li class="mm-menu-empty">${esc(uiLabel("No match", "لا يوجد تطابق"))}</li>`;
        return;
      }
      listEl.innerHTML = filtered.map((opt, pos) => `
        <li class="mm-menu-option${opt.selected ? " is-selected" : ""}${opt.disabled ? " is-disabled" : ""}"
            role="option"
            data-pos="${pos}"
            aria-selected="${opt.selected ? "true" : "false"}"
            aria-disabled="${opt.disabled ? "true" : "false"}"
            ${pos === activeIdx ? 'data-active="true"' : ""}>
          <span class="mm-menu-opt-label" dir="auto">${esc(opt.label)}</span>
          ${opt.selected ? iconSvg(UI_ICONS.check, "mm-opt-check") : ""}
        </li>`).join("");
      listEl.querySelector('[data-active="true"]')?.scrollIntoView({ block: "nearest" });
    };

    const applyFilter = (query) => {
      const q = normalizeSearch(query);
      filtered = q
        ? options.filter((o) => normalizeSearch(o.label).includes(q) || normalizeSearch(o.raw).includes(q) || normalizeSearch(o.value).includes(q))
        : options;
      const selPos = filtered.findIndex((o) => o.selected && !o.disabled);
      activeIdx = selPos >= 0 ? selPos : filtered.findIndex((o) => !o.disabled);
      renderItems();
      reposition();
    };

    const choosePos = (pos) => {
      const opt = filtered[pos];
      if (!opt || opt.disabled) return;
      const changed = selectEl.value !== opt.value || selectEl.selectedIndex !== opt.index;
      if (SELECT_INDEX_DESC?.set) SELECT_INDEX_DESC.set.call(selectEl, opt.index);
      else if (SELECT_VALUE_DESC?.set) SELECT_VALUE_DESC.set.call(selectEl, opt.value);
      syncTrigger();
      closeFloatingMenus();
      trigger.focus();
      if (changed) {
        selectEl.dispatchEvent(new Event("input", { bubbles: true }));
        selectEl.dispatchEvent(new Event("change", { bubbles: true }));
      }
    };

    const moveActive = (delta) => {
      if (!filtered.length) return;
      let next = activeIdx;
      for (let i = 0; i < filtered.length; i += 1) {
        next = (next + delta + filtered.length) % filtered.length;
        if (!filtered[next].disabled) {
          activeIdx = next;
          renderItems();
          break;
        }
      }
    };

    const onKeyDown = (ev) => {
      if (ev.key === "ArrowDown") { ev.preventDefault(); moveActive(1); }
      else if (ev.key === "ArrowUp") { ev.preventDefault(); moveActive(-1); }
      else if (ev.key === "Enter" && activeIdx >= 0) { ev.preventDefault(); choosePos(activeIdx); }
      else if (ev.key === "Escape") { ev.preventDefault(); ev.stopPropagation(); closeMenu({ restoreFocus: true }); }
      else if (ev.key === "Tab") { closeFloatingMenus(); }
    };

    const onPointerDownOutside = (ev) => {
      if (menu.contains(ev.target) || wrap.contains(ev.target)) return;
      closeFloatingMenus();
    };

    const onViewportScroll = (ev) => {
      if (menu.contains(ev.target)) return;
      reposition();
    };

    renderItems();
    trigger.setAttribute("aria-expanded", "true");
    trigger.classList.add("is-open");
    reposition();

    listEl.addEventListener("mousedown", (ev) => {
      ev.preventDefault();
      const li = ev.target.closest("[data-pos]");
      if (li) choosePos(Number(li.dataset.pos));
    });
    if (searchInput) {
      searchInput.addEventListener("input", () => applyFilter(searchInput.value));
      searchInput.addEventListener("keydown", onKeyDown);
    }
    menu.addEventListener("keydown", onKeyDown);
    document.addEventListener("pointerdown", onPointerDownOutside, true);
    window.addEventListener("resize", reposition);
    window.addEventListener("scroll", onViewportScroll, true);

    menuCleanup = (restoreFocus = false) => {
      document.removeEventListener("pointerdown", onPointerDownOutside, true);
      window.removeEventListener("resize", reposition);
      window.removeEventListener("scroll", onViewportScroll, true);
      menu.remove();
      trigger.setAttribute("aria-expanded", "false");
      trigger.classList.remove("is-open");
      if (restoreFocus && trigger.isConnected) trigger.focus();
    };
    activeOverlayCleanup = () => {
      if (menuCleanup) {
        const fn = menuCleanup;
        menuCleanup = null;
        fn(false);
      }
    };

    requestAnimationFrame(() => {
      reposition();
      (searchInput || menu).focus?.({ preventScroll: true });
    });
  };

  trigger.addEventListener("click", openMenu);
  trigger.addEventListener("keydown", (ev) => {
    if (ev.key === "ArrowDown" || ev.key === "ArrowUp" || ev.key === "Enter" || ev.key === " ") {
      ev.preventDefault();
      openMenu();
    }
  });
  selectEl.addEventListener("focus", () => { if (trigger.isConnected) trigger.focus(); });
  selectEl.addEventListener("change", syncTrigger);
  selectEl.addEventListener("input", syncTrigger);

  const observer = new MutationObserver(() => syncTrigger());
  observer.observe(selectEl, { childList: true, subtree: true, attributes: true, attributeFilter: ["disabled", "aria-invalid", "data-searchable", "selected"] });

  syncTrigger();
  const apiObj = {
    sync: syncTrigger,
    close: closeMenu,
    destroy() {
      observer.disconnect();
      closeMenu();
    },
  };
  selectEl._mmSelectApi = apiObj;
  return apiObj;
}

export function upgradeSelects(root = document) {
  if (!root?.querySelectorAll) return;
  root.querySelectorAll("select:not([data-mm-enhanced]):not([data-native-select='1']):not([multiple])").forEach((sel) => {
    if (sel.isConnected) enhanceSelect(sel);
  });
}

export function installSelectAutoUpgrade() {
  if (autoUpgradeInstalled || (typeof window !== "undefined" && window.__mmSelectAutoUpgradeInstalled) || typeof MutationObserver === "undefined") return;
  autoUpgradeInstalled = true;
  if (typeof window !== "undefined") window.__mmSelectAutoUpgradeInstalled = true;
  upgradeSelects(document);
  upgradeFieldWidgets(document);
  let scheduled = false;
  const pendingRoots = new Set();
  const flush = () => {
    scheduled = false;
    const roots = [...pendingRoots];
    pendingRoots.clear();
    for (const r of roots) {
      if (!r?.isConnected) continue;
      upgradeSelects(r);
      upgradeFieldWidgets(r);
    }
  };
  const mo = new MutationObserver((mutations) => {
    let dirty = false;
    for (const m of mutations) {
      if (m.type !== "childList" || !m.addedNodes.length) continue;
      for (const n of m.addedNodes) {
        if (n.nodeType !== 1) continue;
        const target = n.matches?.("select, input, textarea, label") ? (n.parentElement || n) : n;
        pendingRoots.add(target);
        dirty = true;
      }
    }
    if (dirty && !scheduled) {
      scheduled = true;
      queueMicrotask(flush);
    }
  });
  mo.observe(document.body, { childList: true, subtree: true });
}

// ---------- Themed Fixed Right-Click Context Menu ----------
export function showContextMenu(ev, { header = null, items = [], ignoreEditable = true } = {}) {
  if (ignoreEditable && ev?.target?.closest?.("input, textarea, select, [contenteditable='true']")) return null;
  const cleaned = [];
  for (const item of items || []) {
    if (!item || item.hidden) continue;
    if (item.type === "separator") {
      if (cleaned.length && cleaned[cleaned.length - 1].type !== "separator") cleaned.push(item);
      continue;
    }
    cleaned.push(item);
  }
  while (cleaned.length && cleaned[cleaned.length - 1].type === "separator") cleaned.pop();
  if (!cleaned.length) return null;

  ev.preventDefault?.();
  ev.stopPropagation?.();
  closeFloatingMenus();

  if (isMobileViewport()) {
    const stack = document.createElement("div");
    stack.className = "m-action-sheet-list";
    const sheetTitle = header?.title || uiLabel("Menu", "القائمة");
    const sheet = createBottomSheet({
      title: sheetTitle,
      content: stack,
      onClose: () => { activeOverlayCleanup = null; },
    });
    cleaned.forEach((item) => {
      if (item.type === "separator") return;
      const label = translateText(item.label, currentLanguage()) || item.label;
      const row = createListRow({
        title: label,
        subtitle: item.hint ? (translateText(item.hint, currentLanguage()) || item.hint) : "",
        variant: item.danger ? "destructive" : "settings",
        onClick: (clickEv) => {
          sheet.close();
          if (!item.disabled) item.onSelect?.(clickEv);
        },
      });
      if (item.disabled) row.disabled = true;
      stack.appendChild(row);
    });
    activeOverlayCleanup = () => sheet.close({ immediate: true });
    sheet.open();
    return sheet.root;
  }

  const menu = document.createElement("div");
  menu.className = "mm-floating-menu mm-context-menu";
  menu.setAttribute("role", "menu");
  menu.tabIndex = -1;

  if (header?.title || header?.code) {
    const head = document.createElement("div");
    head.className = "mm-ctx-head";
    head.innerHTML = `${header.title ? `<span class="mm-ctx-title" dir="auto">${esc(header.title)}</span>` : ""}
      ${header.code ? `<span class="mm-ctx-code code">${esc(header.code)}</span>` : ""}`;
    menu.append(head);
  }

  const actionButtons = [];
  cleaned.forEach((item) => {
    if (item.type === "separator") {
      const sep = document.createElement("div");
      sep.className = "mm-ctx-sep";
      sep.setAttribute("role", "separator");
      menu.append(sep);
      return;
    }
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = `mm-ctx-item${item.danger ? " is-danger" : ""}${item.disabled ? " is-disabled" : ""}`;
    btn.setAttribute("role", "menuitem");
    btn.disabled = Boolean(item.disabled);
    const label = translateText(item.label, currentLanguage()) || item.label;
    btn.innerHTML = `${item.icon ? iconSvg(UI_ICONS[item.icon] || item.icon, "mm-ctx-icon") : '<span class="mm-ctx-icon-spacer"></span>'}
      <span class="mm-ctx-label" dir="auto">${esc(label)}</span>
      ${item.hint ? `<span class="mm-ctx-hint">${esc(translateText(item.hint, currentLanguage()) || item.hint)}</span>` : ""}`;
    if (!item.disabled) {
      btn.addEventListener("click", (clickEv) => {
        clickEv.stopPropagation();
        closeFloatingMenus();
        item.onSelect?.(clickEv);
      });
      actionButtons.push(btn);
    }
    menu.append(btn);
  });

  const anchorTarget = ev.currentTarget instanceof Element ? ev.currentTarget : document.body;
  positionFloatingMenu({ x: ev.clientX ?? 24, y: ev.clientY ?? 24 }, menu, {
    matchWidth: false,
    minWidth: 205,
    maxWidth: 320,
    gap: 2,
    portalTarget: anchorTarget,
  });

  const onOutside = (e) => { if (!menu.contains(e.target)) closeFloatingMenus(); };
  const onKey = (e) => {
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); closeFloatingMenus(); return; }
    if (!actionButtons.length) return;
    const cur = actionButtons.indexOf(document.activeElement);
    if (e.key === "ArrowDown") { e.preventDefault(); actionButtons[(cur + 1 + actionButtons.length) % actionButtons.length].focus(); }
    else if (e.key === "ArrowUp") { e.preventDefault(); actionButtons[(cur - 1 + actionButtons.length) % actionButtons.length].focus(); }
  };
  const onScroll = (e) => { if (!menu.contains(e.target)) closeFloatingMenus(); };

  document.addEventListener("pointerdown", onOutside, true);
  document.addEventListener("keydown", onKey, true);
  window.addEventListener("scroll", onScroll, true);
  window.addEventListener("blur", closeFloatingMenus);

  activeOverlayCleanup = () => {
    document.removeEventListener("pointerdown", onOutside, true);
    document.removeEventListener("keydown", onKey, true);
    window.removeEventListener("scroll", onScroll, true);
    window.removeEventListener("blur", closeFloatingMenus);
    menu.remove();
  };

  requestAnimationFrame(() => (actionButtons[0] || menu).focus?.({ preventScroll: true }));
  return menu;
}

// ---------- Links, Multiline Pills, Yes/No Switch & Description Elements ----------
export function safeHttpUrl(raw) {
  const s = String(raw ?? "").trim();
  if (!s) return "";
  if (s.startsWith("/api/")) return s;
  const candidate = /^www\./i.test(s) ? `https://${s}` : s;
  try {
    const parsed = new URL(candidate);
    if (parsed.protocol === "http:" || parsed.protocol === "https:") return parsed.href;
  } catch { /* invalid url */ }
  return "";
}

function formatLinkLabel(href, customLabel = "") {
  if (customLabel) return String(customLabel);
  if (href.startsWith("/api/")) return href.split("?")[0];
  try {
    const u = new URL(href);
    const host = u.hostname.replace(/^www\./i, "");
    const tail = (u.pathname && u.pathname !== "/" ? u.pathname : "") + (u.search || "");
    const combined = `${host}${tail}`;
    return combined.length > 46 ? `${combined.slice(0, 43)}…` : combined;
  } catch {
    return href.length > 46 ? `${href.slice(0, 43)}…` : href;
  }
}

export function renderLinkPill(url, { label = "", compact = false, copyable = true } = {}) {
  const raw = String(url ?? "").trim();
  if (!raw) return "";
  installLongTextToggle();
  const href = safeHttpUrl(raw);
  if (!href) return `<span class="mm-pill" dir="auto">${esc(raw)}</span>`;
  const display = formatLinkLabel(href, label);
  const copyTitle = uiLabel("Copy link", "نسخ الرابط");
  return `<span class="mm-link-pill-group${compact ? " is-compact" : ""}">
    <a class="mm-link-pill${compact ? " is-compact" : ""}" href="${esc(href)}" target="_blank" rel="noopener noreferrer" title="${esc(href)}" dir="ltr">
      <svg class="mm-link-pill-ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${UI_ICONS.link}"/></svg>
      <span class="mm-link-pill-text">${esc(display)}</span>
      <span class="mm-link-pill-ext" aria-hidden="true">&nearr;</span>
    </a>${copyable ? `<button type="button" class="mm-link-copy" data-mm-copy-url="${esc(href)}" title="${esc(copyTitle)}" aria-label="${esc(copyTitle)}"><svg class="mm-link-copy-ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${UI_ICONS.copy}"/></svg></button>` : ""}
  </span>`;
}

export function renderBooleanPill(value, { yesText = "Yes", noText = "No" } = {}) {
  const isYes = Boolean(value);
  const label = isYes ? uiLabel(yesText, "نعم") : uiLabel(noText, "لا");
  return `<span class="badge ${isYes ? "active" : ""} mm-bool-pill ${isYes ? "is-yes" : "is-no"}">${isYes ? "&#10003; " : ""}${esc(label)}</span>`;
}

export function renderMultilinePills(value, { limit = 6, linkifyUrls = true, className = "" } = {}) {
  const lines = (Array.isArray(value) ? value : String(value ?? "").split(/\r?\n/))
    .map((s) => String(s ?? "").trim())
    .filter(Boolean);
  if (!lines.length) return "";
  installLongTextToggle();
  const overflow = Math.max(0, lines.length - limit);
  const moreLabel = isRtl() ? `عرض الكل (+${overflow})` : `+${overflow} more`;
  const lessLabel = uiLabel("Show less", "عرض أقل");
  const items = lines.map((line, idx) => {
    const extraAttr = idx >= limit ? " data-mm-pill-extra hidden" : "";
    const linkHref = linkifyUrls ? safeHttpUrl(line) : "";
    if (linkHref) {
      return `<span class="mm-pill-slot"${extraAttr}>${renderLinkPill(linkHref, { compact: true, copyable: true })}</span>`;
    }
    return `<span class="mm-pill" dir="auto"${extraAttr}>${esc(line)}</span>`;
  }).join("");
  return `<div class="mm-pill-list${className ? " " + esc(className) : ""}" data-mm-pill-box>
    ${items}
    ${overflow > 0 ? `<button type="button" class="mm-expand-btn" data-mm-pills-toggle data-more-label="${esc(moreLabel)}" data-less-label="${esc(lessLabel)}" aria-expanded="false">${esc(moreLabel)}</button>` : ""}
  </div>`;
}

function linkifyInlineHtml(text) {
  const raw = String(text ?? "");
  const re = /https?:\/\/[^\s<>"']+/g;
  let out = "";
  let last = 0;
  let m;
  while ((m = re.exec(raw))) {
    let url = m[0];
    let tail = "";
    const punct = url.match(/[.,;:!?)\]}\u060C\u061B\u061F]+$/);
    if (punct) {
      tail = punct[0];
      url = url.slice(0, -tail.length);
    }
    out += esc(raw.slice(last, m.index));
    const safe = safeHttpUrl(url);
    if (safe) {
      out += `<a class="mm-inline-link" href="${esc(safe)}" target="_blank" rel="noopener noreferrer" dir="ltr">${esc(url)}</a>${esc(tail)}`;
    } else {
      out += esc(m[0]);
    }
    last = m.index + m[0].length;
  }
  out += esc(raw.slice(last));
  return out;
}

export function renderDescriptionBox(value, { threshold = 200, lines = 4, className = "", muted = false, boxed = true } = {}) {
  const raw = String(value ?? "");
  if (!raw.trim()) return "";
  installLongTextToggle();
  const lineBreaks = (raw.match(/\n/g) || []).length;
  const long = raw.length > threshold || lineBreaks >= lines;
  const cls = `mm-long-text${muted ? " muted" : ""}${className ? " " + className : ""}`;
  const contentHtml = linkifyInlineHtml(raw);
  if (!long) {
    return boxed
      ? `<div class="mm-desc-box${muted ? " is-muted" : ""}"><div class="${cls}" dir="auto">${contentHtml}</div></div>`
      : `<div class="${cls}" dir="auto">${contentHtml}</div>`;
  }
  return `<div class="${boxed ? "mm-desc-box" : "mm-expandable"}${muted ? " is-muted" : ""}" data-mm-expand-box>
    <div class="${cls} mm-long-text--clamped" data-mm-expand-body dir="auto" style="--mm-lines:${Number(lines) || 4}">${contentHtml}</div>
    <button type="button" class="mm-expand-btn" data-mm-expand aria-expanded="false">${esc(uiLabel("Show more", "عرض المزيد"))}</button>
  </div>`;
}

export function installLongTextToggle() {
  if (expandDelegationInstalled || (typeof window !== "undefined" && window.__mmLongTextToggleInstalled)) return;
  expandDelegationInstalled = true;
  if (typeof window !== "undefined") window.__mmLongTextToggleInstalled = true;
  document.addEventListener("click", (ev) => {
    const expandBtn = ev.target.closest?.("[data-mm-expand]");
    if (expandBtn) {
      ev.preventDefault();
      ev.stopPropagation();
      ev.stopImmediatePropagation?.();
      const box = expandBtn.closest("[data-mm-expand-box]");
      const body = box?.querySelector("[data-mm-expand-body]");
      if (!body) return;
      const expanded = expandBtn.getAttribute("aria-expanded") === "true";
      const next = !expanded;
      body.classList.toggle("mm-long-text--clamped", !next);
      expandBtn.setAttribute("aria-expanded", String(next));
      expandBtn.textContent = next ? uiLabel("Show less", "عرض أقل") : uiLabel("Show more", "عرض المزيد");
      return;
    }

    const pillsToggle = ev.target.closest?.("[data-mm-pills-toggle]");
    if (pillsToggle) {
      ev.preventDefault();
      ev.stopPropagation();
      ev.stopImmediatePropagation?.();
      const box = pillsToggle.closest("[data-mm-pill-box]");
      if (!box) return;
      const expanded = pillsToggle.getAttribute("aria-expanded") === "true";
      const next = !expanded;
      box.querySelectorAll("[data-mm-pill-extra]").forEach((node) => { node.hidden = !next; });
      pillsToggle.setAttribute("aria-expanded", String(next));
      pillsToggle.textContent = next
        ? (pillsToggle.dataset.lessLabel || uiLabel("Show less", "عرض أقل"))
        : (pillsToggle.dataset.moreLabel || uiLabel("Show more", "عرض المزيد"));
      return;
    }

    const copyBtn = ev.target.closest?.("[data-mm-copy-url]");
    if (copyBtn) {
      ev.preventDefault();
      ev.stopPropagation();
      const url = copyBtn.dataset.mmCopyUrl || "";
      if (!url) return;
      navigator.clipboard?.writeText(url).catch(() => {});
      copyBtn.classList.add("is-copied");
      copyBtn.setAttribute("aria-label", uiLabel("Copied", "تم النسخ"));
      setTimeout(() => {
        copyBtn.classList.remove("is-copied");
        copyBtn.setAttribute("aria-label", uiLabel("Copy link", "نسخ الرابط"));
      }, 1500);
    }
  });
}

export function renderLongText(value, opts = {}) {
  return renderDescriptionBox(value, opts);
}

export function upgradeFieldWidgets(root = document) {
  if (!root?.querySelectorAll) return;

  // 1. Yes / No Switches (skips DataTable bulk-selection checkboxes)
  root.querySelectorAll('label.check > input[type="checkbox"]:not(.dt-checkbox):not([data-mm-switch-done])').forEach((cb) => {
    const label = cb.closest("label.check");
    if (!label) return;
    cb.dataset.mmSwitchDone = "1";
    cb.classList.add("mm-switch-native");
    const compact = Boolean(cb.closest(".perm-group, details, .dev-log-bar"));
    label.classList.add("mm-switch-field");
    if (compact) label.classList.add("is-compact");

    const uiWrap = document.createElement("span");
    uiWrap.className = "mm-switch-ui";
    uiWrap.setAttribute("aria-hidden", "true");

    const statePill = document.createElement("span");
    statePill.className = "mm-switch-state";
    statePill.dataset.yes = cb.dataset.yesLabel || uiLabel("Yes", "نعم");
    statePill.dataset.no = cb.dataset.noLabel || uiLabel("No", "لا");

    const track = document.createElement("span");
    track.className = "mm-switch-track";
    const thumb = document.createElement("span");
    thumb.className = "mm-switch-thumb";
    track.appendChild(thumb);
    uiWrap.append(statePill, track);
    label.appendChild(uiWrap);
  });

  // 2. Multiline Text Pills Editor (keeps underlying <textarea name="..."> synced)
  root.querySelectorAll('textarea[data-mm-pills="true"]:not([data-mm-pills-done])').forEach((ta) => {
    const parent = ta.parentElement;
    if (!parent) return;
    ta.dataset.mmPillsDone = "1";

    const editor = document.createElement("div");
    editor.className = "mm-pills-editor";
    parent.insertBefore(editor, ta);
    editor.appendChild(ta);

    const pillsWrap = document.createElement("div");
    pillsWrap.className = "mm-pill-list mm-pills-editable";

    const adderRow = document.createElement("div");
    adderRow.className = "mm-pill-adder-row";

    const addInput = document.createElement("input");
    addInput.type = "text";
    addInput.className = "mm-pill-adder-input";
    addInput.placeholder = uiLabel("Type an item and press Enter…", "اكتب عنصراً واضغط Enter…");
    addInput.setAttribute("aria-label", uiLabel("Add line item", "إضافة عنصر"));
    addInput.setAttribute("dir", "auto");

    const addBtn = document.createElement("button");
    addBtn.type = "button";
    addBtn.className = "btn small mm-pill-add-btn";
    addBtn.textContent = uiLabel("+ Add", "+ إضافة");

    const modeBtn = document.createElement("button");
    modeBtn.type = "button";
    modeBtn.className = "mm-expand-btn mm-pill-mode-btn";
    modeBtn.textContent = uiLabel("Edit text", "تحرير النص");

    adderRow.append(addInput, addBtn, modeBtn);
    editor.insertBefore(pillsWrap, ta);
    editor.insertBefore(adderRow, ta);

    let rawMode = false;
    ta.classList.add("mm-pills-raw-hidden");

    const parseLines = (str) => String(str ?? "").split(/\r?\n/).map((s) => s.trim()).filter(Boolean);
    const getTaVal = () => (TEXTAREA_VALUE_DESC?.get ? TEXTAREA_VALUE_DESC.get.call(ta) : ta.value);
    const setTaVal = (next) => {
      if (TEXTAREA_VALUE_DESC?.set) TEXTAREA_VALUE_DESC.set.call(ta, next);
      else ta.value = next;
    };

    const drawPills = () => {
      const items = parseLines(getTaVal());
      pillsWrap.replaceChildren();
      pillsWrap.hidden = items.length === 0;
      items.forEach((line, idx) => {
        const chip = document.createElement("span");
        chip.className = "mm-pill is-editable";
        chip.setAttribute("dir", "auto");
        const linkHref = safeHttpUrl(line);
        if (linkHref) {
          const a = document.createElement("a");
          a.className = "mm-pill-link";
          a.href = linkHref;
          a.target = "_blank";
          a.rel = "noopener noreferrer";
          a.title = linkHref;
          a.dir = "ltr";
          a.textContent = formatLinkLabel(linkHref);
          chip.appendChild(a);
        } else {
          const txt = document.createElement("span");
          txt.textContent = line;
          chip.appendChild(txt);
        }
        const rm = document.createElement("button");
        rm.type = "button";
        rm.className = "mm-pill-rm";
        rm.innerHTML = "&times;";
        rm.setAttribute("aria-label", `${uiLabel("Remove", "حذف")} ${line}`);
        rm.addEventListener("click", () => {
          const updated = parseLines(getTaVal()).filter((_, i) => i !== idx);
          setTaVal(updated.join("\n"));
          drawPills();
          ta.dispatchEvent(new Event("input", { bubbles: true }));
          ta.dispatchEvent(new Event("change", { bubbles: true }));
        });
        chip.appendChild(rm);
        pillsWrap.appendChild(chip);
      });
    };

    if (TEXTAREA_VALUE_DESC?.configurable !== false && !Object.getOwnPropertyDescriptor(ta, "value")) {
      Object.defineProperty(ta, "value", {
        configurable: true,
        get() { return TEXTAREA_VALUE_DESC.get.call(this); },
        set(v) {
          TEXTAREA_VALUE_DESC.set.call(this, v);
          drawPills();
        },
      });
    }

    const commitLines = (rawText) => {
      const incoming = parseLines(rawText);
      if (!incoming.length) return;
      const merged = [...parseLines(getTaVal()), ...incoming];
      setTaVal(merged.join("\n"));
      addInput.value = "";
      drawPills();
      ta.dispatchEvent(new Event("input", { bubbles: true }));
      ta.dispatchEvent(new Event("change", { bubbles: true }));
    };

    addInput.addEventListener("keydown", (ev) => {
      if (ev.key === "Enter") {
        ev.preventDefault();
        commitLines(addInput.value);
      }
    });
    addInput.addEventListener("paste", (ev) => {
      const pasted = ev.clipboardData?.getData("text") || "";
      if (pasted.includes("\n")) {
        ev.preventDefault();
        commitLines(pasted);
      }
    });
    addBtn.addEventListener("click", () => commitLines(addInput.value));
    modeBtn.addEventListener("click", () => {
      rawMode = !rawMode;
      ta.classList.toggle("mm-pills-raw-hidden", !rawMode);
      modeBtn.textContent = rawMode ? uiLabel("Hide text", "إخفاء النص") : uiLabel("Edit text", "تحرير النص");
      if (rawMode) ta.focus();
    });
    ta.addEventListener("input", drawPills);
    ta.addEventListener("change", drawPills);
    drawPills();
  });

  // 3. Link Field Live Pill Preview
  root.querySelectorAll('input[type="url"]:not([data-mm-link-done]), input[data-mm-link="true"]:not([data-mm-link-done])').forEach((inp) => {
    const field = inp.closest(".field") || inp.parentElement;
    if (!field) return;
    inp.dataset.mmLinkDone = "1";
    const preview = document.createElement("div");
    preview.className = "mm-link-preview";
    field.appendChild(preview);

    const getVal = () => (INPUT_VALUE_DESC?.get ? INPUT_VALUE_DESC.get.call(inp) : inp.value);
    const syncPreview = () => {
      const val = String(getVal() || "").trim();
      const safe = safeHttpUrl(val);
      preview.innerHTML = safe ? renderLinkPill(safe, { compact: true, copyable: true }) : "";
      preview.hidden = !safe;
    };
    if (INPUT_VALUE_DESC?.configurable !== false && !Object.getOwnPropertyDescriptor(inp, "value")) {
      Object.defineProperty(inp, "value", {
        configurable: true,
        get() { return INPUT_VALUE_DESC.get.call(this); },
        set(v) {
          INPUT_VALUE_DESC.set.call(this, v);
          syncPreview();
        },
      });
    }
    inp.addEventListener("input", syncPreview);
    inp.addEventListener("change", syncPreview);
    syncPreview();
  });

  // 4. Description Textarea Enhancement (live character count & smooth auto-grow)
  root.querySelectorAll('textarea:not([data-mm-pills="true"]):not([data-mm-desc-done]):not(.m-textarea):not(#ai-json-editor):not(.compose):not(#tcomponents)').forEach((ta) => {
    const field = ta.closest(".field") || ta.parentElement;
    if (!field) return;
    ta.dataset.mmDescDone = "1";
    ta.classList.add("mm-desc-textarea");

    const meta = document.createElement("div");
    meta.className = "mm-desc-meta muted small";
    const countSpan = document.createElement("span");
    countSpan.className = "mm-desc-count";
    meta.appendChild(countSpan);
    ta.insertAdjacentElement("afterend", meta);

    const getVal = () => (TEXTAREA_VALUE_DESC?.get ? TEXTAREA_VALUE_DESC.get.call(ta) : ta.value);
    const syncDesc = () => {
      const len = String(getVal() || "").length;
      countSpan.textContent = len ? `${len.toLocaleString("en-US")} ${uiLabel("chars", "حرف")}` : "";
      meta.hidden = !len;
      if (ta.scrollHeight > 0 && ta.isConnected) {
        ta.style.height = "auto";
        ta.style.height = `${Math.min(280, Math.max(76, ta.scrollHeight + 2))}px`;
      }
    };
    if (TEXTAREA_VALUE_DESC?.configurable !== false && !Object.getOwnPropertyDescriptor(ta, "value")) {
      Object.defineProperty(ta, "value", {
        configurable: true,
        get() { return TEXTAREA_VALUE_DESC.get.call(this); },
        set(v) {
          TEXTAREA_VALUE_DESC.set.call(this, v);
          syncDesc();
        },
      });
    }
    ta.addEventListener("input", syncDesc);
    ta.addEventListener("change", syncDesc);
    requestAnimationFrame(syncDesc);
  });
}

installLongTextToggle();
if (typeof window === "undefined" || !window.__mmFloatingDrawerCloseInstalled) {
  if (typeof window !== "undefined") window.__mmFloatingDrawerCloseInstalled = true;
  document.addEventListener("mm:drawer-close", closeFloatingMenus, true);
}
