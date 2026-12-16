/**
 * DataTable: Unified responsive data renderer backed by a single columns config
 * and DataTableState.
 *
 * - >= 768px (matchMedia '(min-width: 768px)'): semantic <table> with sticky header,
 *   <th scope="col">, click-to-sort + aria-sort, 44px rows, hover highlight,
 *   ellipsis + full title tooltips, 8+ column visibility dropdown, checkboxes + bulk bar,
 *   and page pagination.
 * - < 768px: NO <table>; role="list" / role="listitem" ListRow cards using
 *   priority-1 (title), priority-2 (subtitle/badges), omitting priority-3 until tapped.
 *   Tap opens a Detail BottomSheet showing ALL columns as label/value pairs (+ actions).
 *   Long-press enters Selection Mode with a bottom bulk action bar.
 *   Filters & Sort open inside an inline dropdown; supports infinite scroll + "Load more".
 * - Shared Skeleton / EmptyState / ErrorState matching the active renderer, keyed DOM
 *   updates, content-visibility: auto, and windowed virtualization above ~500 rows.
 */
import { createButton } from "./Button.js";
import { createSearchInput } from "./Input.js";
import { createListRow } from "./ListRow.js";
import { createStatusPill } from "./Badge.js";
import { createAvatar } from "./Avatar.js";
import { createBottomSheet } from "./BottomSheet.js";
import { createSkeletonBlock, createSkeletonList } from "./Skeleton.js";
import { createEmptyState } from "./EmptyState.js";
import { createErrorState } from "./ErrorState.js";
import { createOfflineBanner } from "./OfflineBanner.js";
import { createIcon } from "./icons.js";
import { isDesktopTableViewport, onTableViewportChange } from "./state.js";
import { defaultRowKey } from "./DataTableState.js";
import { esc, pager, drawer, savedDensity, saveDensity } from "../api.js";
import { currentLanguage, translateText, t } from "../i18n.js";
import { renderLinkPill, renderMultilinePills, renderDescriptionBox, safeHttpUrl } from "../ui.js";

const VIRTUAL_THRESHOLD = 500;
const DESKTOP_ROW_HEIGHT = 44;
const DESKTOP_RICH_ROW_HEIGHT = 80;
const MOBILE_ROW_HEIGHT = 76;
const MOBILE_RICH_ROW_HEIGHT = 116;

export const ROW_STATUS_PRIORITY = ["incomplete", "draft", "unpublished", "published"];
const ROW_STATUS_ORDER = new Map(ROW_STATUS_PRIORITY.map((key, idx) => [key, idx]));

export function resolveRowStatusKey(raw) {
  if (raw == null || raw === "") return "";
  const candidates = Array.isArray(raw) ? raw : [raw];
  let bestKey = "";
  let bestRank = Infinity;
  for (const item of candidates) {
    const norm = String(item ?? "").trim().toLowerCase();
    const rank = ROW_STATUS_ORDER.get(norm);
    if (rank !== undefined && rank < bestRank) {
      bestRank = rank;
      bestKey = norm;
    }
  }
  return bestKey;
}

function normalizeCellResult(col, row, ctx) {
  const raw = col.render ? col.render(row, ctx) : row?.[col.key];
  if (raw == null || raw === "") {
    return { kind: "text", text: "", html: "", tooltip: "" };
  }
  if (typeof raw === "boolean") {
    const label = translateText(raw ? "Yes" : "No", currentLanguage());
    return {
      kind: "badge",
      label,
      variant: raw ? "success" : "default",
      badgeClass: `mm-bool-pill ${raw ? "is-yes" : "is-no"}`,
      text: label,
      tooltip: col.tooltip ? col.tooltip(row) : label,
    };
  }
  if (typeof Node !== "undefined" && raw instanceof Node) {
    const txt = col.tooltip ? col.tooltip(row) : (raw.textContent || "").trim();
    return { kind: "node", node: raw, text: txt, tooltip: txt };
  }
  if (typeof raw === "object" && !Array.isArray(raw)) {
    if ("badge" in raw) {
      const label = raw.text ?? raw.badge;
      const tip = col.tooltip ? col.tooltip(row) : String(label ?? "");
      return {
        kind: "badge",
        label: String(label ?? ""),
        variant: raw.variant || "default",
        badgeClass: raw.badgeClass || "",
        text: String(label ?? ""),
        tooltip: tip,
      };
    }
    if ("html" in raw) {
      const txt = col.tooltip ? col.tooltip(row) : (raw.text ?? stripTags(raw.html));
      return { kind: "html", html: String(raw.html ?? ""), text: txt, tooltip: txt };
    }
    if ("node" in raw && raw.node) {
      const txt = col.tooltip ? col.tooltip(row) : (raw.text ?? raw.node.textContent ?? "");
      return { kind: "node", node: raw.node, text: txt, tooltip: txt };
    }
    if ("text" in raw) {
      const txt = String(raw.text ?? "");
      const tip = col.tooltip ? col.tooltip(row) : txt;
      return { kind: "text", text: txt, tooltip: tip };
    }
  }
  const txt = String(raw);
  const tip = col.tooltip ? col.tooltip(row) : txt;
  if (safeHttpUrl(txt)) {
    return { kind: "html", html: renderLinkPill(txt, { compact: !ctx?.detail, copyable: true }), text: txt, tooltip: tip };
  }
  if (ctx?.detail) {
    if (txt.includes("\n") && txt.split(/\r?\n/).filter((l) => l.trim()).length > 1) {
      return { kind: "html", html: renderMultilinePills(txt), text: txt, tooltip: tip };
    }
    if (txt.length > 140) {
      return { kind: "html", html: renderDescriptionBox(txt, { threshold: 140, lines: 4 }), text: txt, tooltip: tip };
    }
  }
  return { kind: "text", text: txt, tooltip: tip };
}

function stripTags(html) {
  return String(html || "").replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").trim();
}

function appendCellContent(target, normalized, { allowEllipsisWrap = false, numeric = false, media = false } = {}) {
  target.replaceChildren();
  let container = target;
  if (allowEllipsisWrap && !media) {
    const inner = document.createElement("div");
    inner.className = "dt-cell-inner";
    if (!numeric) inner.dir = "auto";
    if (normalized.tooltip) inner.title = normalized.tooltip;
    target.appendChild(inner);
    container = inner;
  } else if (normalized.tooltip && target.setAttribute) {
    target.title = normalized.tooltip;
  }

  if (normalized.kind === "node") {
    container.appendChild(normalized.node);
  } else if (normalized.kind === "badge") {
    const pill = createStatusPill({
      label: normalized.label,
      variant: normalized.variant,
      className: normalized.badgeClass || "",
    });
    container.appendChild(pill);
  } else if (normalized.kind === "html") {
    container.innerHTML = normalized.html || "";
  } else if (!numeric && normalized.text) {
    const bdi = document.createElement("bdi");
    bdi.className = "dt-bdi-text";
    bdi.dir = "auto";
    bdi.textContent = normalized.text;
    container.appendChild(bdi);
  } else {
    container.textContent = normalized.text || "";
  }
}

export function createDataTable({
  state,
  columns = [],
  rowKey = defaultRowKey,
  rowClass = null,
  rowStatus = null, // optional (row) => status key or string[] mapped via resolveRowStatusKey
  rowAttrs = null,
  ariaLabel = "Data table",
  searchable = true,
  searchInputId = "q",
  searchPlaceholder = "Search",
  headerActionsEl = null,
  footerActionsEl = null,
  filterBarActionsEl = null, // optional action element placed next to filter buttons
  filtersHostEl = null, // optional external mountFilters host (secondary/dropdown controls)
  inlineFiltersHostEl = null, // optional external inline primary controls host (>=768px toolbar)
  onFiltersChanged = null,
  externalFilterCount = null, // () => number
  secondaryFilterCount = null, // () => number
  hasSecondaryFilters = null, // boolean | () => boolean
  onResetFilters = null,
  columnToggle = null, // defaults to columns.length >= 8
  densityToggle = false, // opt-in Compact | Rich switcher
  defaultDensity = "compact", // "compact" | "rich"
  densityStorageKey = "",
  richRow = null, // optional rich row config: { primaryKey?, mergedKeys?, getThumbnail?, getTitle?, getDescription?, getAddress?, getBadges? }
  paginationMode = "pages", // "pages" | "cursor" | "none"
  bulkActions = [], // [{ key, label, icon?, variant?, hidden?(rows), onClick(rows, state) }]
  rowActions = null, // (row) => [{ label, icon?, variant?, danger?, hidden?, onClick(row, closeSheet) }]
  onRowClick = null, // optional desktop click handler; if null opens detail BottomSheet on both mobile & desktop
  onRowContextMenu = null,
  onMediaClick = null, // optional (idx, row, ev)
  mobileTapOpensDetailSheet = true,
  mobileAccordion = false,
  mobileAvatar = null, // optional (row) => { name, phone?, src? }
  mobileThumbnail = null, // optional (row) => [{ kind, src, name }]
  emptyMessage = "Nothing matches right now.",
  emptyActionLabel = "",
  onEmptyAction = null,
  cardTitle = "", // optional card heading for embedded tables
  embedded = false,
  className = "",
} = {}) {
  let desktopMode = isDesktopTableViewport();
  const showColumnToggle = columnToggle ?? columns.length >= 8;
  const showDensityToggle = Boolean(densityToggle || richRow);
  let density = showDensityToggle ? savedDensity(densityStorageKey, defaultDensity === "rich" ? "rich" : "compact") : "compact";
  const colMap = new Map(columns.map((c) => [c.key, c]));

  const root = document.createElement("div");
  root.className = `dt-root ${embedded ? "dt-embedded" : ""} ${className}`.trim();
  root.classList.add(density === "rich" ? "dt-density-rich" : "dt-density-compact");
  root.dataset.density = density;

  // --- Shared Top Toolbar (adapts between >=768px desktop toolbar and <768px compact search + filter drawer trigger) ---
  const topToolbar = document.createElement("div");
  topToolbar.className = "dt-toolbar page-head";

  const leftTools = document.createElement("div");
  leftTools.className = "dt-toolbar-left toolbar flush";

  let searchCtrl = null;
  if (searchable) {
    const lang = currentLanguage();
    searchCtrl = createSearchInput({
      id: searchInputId,
      placeholder: translateText(searchPlaceholder, lang),
      ariaLabel: translateText(searchPlaceholder, lang),
      value: state.get().query,
      onInput: (val) => state.setQuery(val),
    });
    searchCtrl.el.classList.add("dt-search-wrap");
    leftTools.appendChild(searchCtrl.el);
  }

  // Mobile (& legacy no-inline) Filter trigger opening inline dropdown
  const filterBtn = document.createElement("button");
  filterBtn.type = "button";
  filterBtn.className = "dt-filter-trigger";
  filterBtn.setAttribute("aria-label", translateText("Filters", currentLanguage()));
  filterBtn.setAttribute("aria-expanded", "false");
  filterBtn.appendChild(createIcon("filter", { className: "m-icon" }));
  const filterBtnLabel = document.createElement("span");
  filterBtnLabel.className = "dt-filter-btn-label";
  filterBtnLabel.textContent = translateText("Filters", currentLanguage());
  const filterBadgeDot = document.createElement("span");
  filterBadgeDot.className = "m-filter-count-dot";
  filterBadgeDot.hidden = true;
  filterBtn.append(filterBtnLabel, filterBadgeDot);
  filterBtn.addEventListener("click", () => {
    toggleFilterDropdown();
  });
  leftTools.appendChild(filterBtn);

  // Desktop Column-Visibility Dropdown (>= 768px when 8+ columns)
  let colsDetails = null;
  let onColsOutsideClick = null;
  let onColsKeydown = null;
  let onColsViewportMove = null;
  const positionColsMenu = () => {
    if (!colsDetails || !colsDetails.open) return;
    const sumEl = colsDetails.querySelector("summary");
    const menuEl = colsDetails.querySelector(".menu");
    if (!sumEl || !menuEl || typeof window === "undefined") return;
    const vw = window.innerWidth || document.documentElement.clientWidth || 1024;
    const vh = window.innerHeight || document.documentElement.clientHeight || 768;
    const pad = 12;
    const gap = 6;
    const rect = sumEl.getBoundingClientRect();
    const maxW = Math.max(180, Math.min(320, vw - pad * 2));
    menuEl.style.position = "fixed";
    menuEl.style.insetInlineStart = "auto";
    menuEl.style.insetInlineEnd = "auto";
    menuEl.style.maxWidth = `${Math.floor(maxW)}px`;
    menuEl.style.minWidth = `${Math.floor(Math.min(220, maxW))}px`;
    menuEl.style.right = "auto";
    menuEl.style.bottom = "auto";
    menuEl.style.left = `${pad}px`;
    menuEl.style.top = `${Math.round(rect.bottom + gap)}px`;
    menuEl.style.maxHeight = "";

    const mRect = menuEl.getBoundingClientRect();
    const menuW = Math.min(mRect.width || 240, maxW);
    const rtl = isRtlDir();
    let left = rtl ? rect.right - menuW : rect.left;
    left = Math.max(pad, Math.min(left, vw - menuW - pad));

    const spaceBelow = Math.max(80, vh - rect.bottom - gap - pad);
    const spaceAbove = Math.max(80, rect.top - gap - pad);
    const placeAbove = (mRect.height > spaceBelow) && (spaceAbove > spaceBelow);
    const availH = Math.max(140, Math.min(Math.floor(vh * 0.65), Math.floor(placeAbove ? spaceAbove : spaceBelow)));
    const finalH = Math.min(mRect.height || availH, availH);
    const top = placeAbove
      ? Math.max(pad, Math.round(rect.top - gap - finalH))
      : Math.min(vh - pad - finalH, Math.round(rect.bottom + gap));

    menuEl.style.left = `${Math.round(left)}px`;
    menuEl.style.top = `${Math.round(top)}px`;
    menuEl.style.maxHeight = `${availH}px`;
  };
  if (showColumnToggle) {
    colsDetails = document.createElement("details");
    colsDetails.className = "cols dt-cols";
    const sum = document.createElement("summary");
    sum.textContent = translateText("Columns", currentLanguage());
    const menu = document.createElement("div");
    menu.className = "menu";
    colsDetails.append(sum, menu);
    colsDetails.addEventListener("toggle", () => {
      if (colsDetails.open) {
        requestAnimationFrame(positionColsMenu);
      } else {
        menu.style.position = "";
        menu.style.insetInlineStart = "";
        menu.style.insetInlineEnd = "";
        menu.style.left = "";
        menu.style.top = "";
        menu.style.right = "";
        menu.style.bottom = "";
        menu.style.maxHeight = "";
        menu.style.minWidth = "";
        menu.style.maxWidth = "";
      }
    });
    colsDetails.addEventListener("change", () => {
      const checked = [...menu.querySelectorAll("input[type='checkbox']:checked")].map((cb) => cb.dataset.col);
      if (!checked.length) {
        const first = menu.querySelector("input[type='checkbox']");
        if (first) {
          first.checked = true;
          checked.push(first.dataset.col);
        }
      }
      state.setVisibleCols(checked);
    });
    onColsOutsideClick = (ev) => {
      if (colsDetails?.open && !colsDetails.contains(ev.target)) colsDetails.open = false;
    };
    onColsKeydown = (ev) => {
      if (ev.key === "Escape" && colsDetails?.open) {
        colsDetails.open = false;
        sum.focus();
      }
    };
    onColsViewportMove = () => {
      if (colsDetails?.open) positionColsMenu();
    };
    document.addEventListener("click", onColsOutsideClick);
    document.addEventListener("keydown", onColsKeydown);
    window.addEventListener("resize", onColsViewportMove);
    window.addEventListener("scroll", onColsViewportMove, true);
    leftTools.appendChild(colsDetails);
  }

  // Opt-in Row Density Toggle (Compact | Rich)
  let densityGroup = null;
  let compactBtn = null;
  let richBtn = null;
  const closeDescPopover = () => {
    root.querySelectorAll(".is-desc-open").forEach((node) => {
      node.classList.remove("is-desc-open");
    });
    root.querySelectorAll("[data-desc-popover][aria-expanded='true']").forEach((btn) => {
      btn.setAttribute("aria-expanded", "false");
    });
  };
  const syncDensityToggle = () => {
    if (!densityGroup) return;
    const lang = currentLanguage();
    densityGroup.setAttribute("aria-label", translateText("Row density", lang));
    if (compactBtn) {
      const active = density !== "rich";
      compactBtn.textContent = translateText("Compact", lang);
      compactBtn.classList.toggle("is-active", active);
      compactBtn.setAttribute("aria-pressed", String(active));
    }
    if (richBtn) {
      const active = density === "rich";
      richBtn.textContent = translateText("Rich", lang);
      richBtn.classList.toggle("is-active", active);
      richBtn.setAttribute("aria-pressed", String(active));
    }
  };
  if (showDensityToggle) {
    densityGroup = document.createElement("div");
    densityGroup.className = "dt-density-toggle";
    densityGroup.setAttribute("role", "group");
    const makeDensityBtn = (mode, lblKey) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = `dt-density-btn${density === mode ? " is-active" : ""}`;
      btn.dataset.densityMode = mode;
      btn.setAttribute("aria-pressed", String(density === mode));
      btn.textContent = translateText(lblKey, currentLanguage());
      btn.addEventListener("click", () => {
        if (density === mode) return;
        density = mode;
        saveDensity(densityStorageKey, density);
        root.dataset.density = density;
        root.classList.toggle("dt-density-rich", density === "rich");
        root.classList.toggle("dt-density-compact", density !== "rich");
        closeDescPopover();
        syncDensityToggle();
        renderAll(state.get());
      });
      return btn;
    };
    compactBtn = makeDensityBtn("compact", "Compact");
    richBtn = makeDensityBtn("rich", "Rich");
    densityGroup.append(compactBtn, richBtn);
    syncDensityToggle();
    leftTools.appendChild(densityGroup);
  }

  topToolbar.appendChild(leftTools);
  if (headerActionsEl) {
    headerActionsEl.classList.add("dt-toolbar-actions");
    topToolbar.appendChild(headerActionsEl);
  }

  // Desktop Horizontal Progressive Disclosure Bar (3-5 primary controls + accent "More Filters" dropdown trigger)
  const inlineFilterBar = document.createElement("div");
  inlineFilterBar.className = "dt-filter-bar";
  inlineFilterBar.hidden = true;

  const inlineFiltersSlot = document.createElement("div");
  inlineFiltersSlot.className = "dt-inline-filters-slot";

  const moreFiltersBtn = document.createElement("button");
  moreFiltersBtn.type = "button";
  moreFiltersBtn.className = "dt-more-filters-btn";
  moreFiltersBtn.setAttribute("aria-label", translateText("More Filters", currentLanguage()));
  moreFiltersBtn.setAttribute("aria-expanded", "false");
  moreFiltersBtn.appendChild(createIcon("sliders", { className: "m-icon" }));
  const moreFiltersLabel = document.createElement("span");
  moreFiltersLabel.textContent = translateText("More Filters", currentLanguage());
  const moreFiltersBadge = document.createElement("span");
  moreFiltersBadge.className = "m-filter-count-dot";
  moreFiltersBadge.hidden = true;
  const moreFiltersChevron = createIcon("chevronDown", { className: "m-icon dt-more-chev" });
  moreFiltersBtn.append(moreFiltersLabel, moreFiltersBadge, moreFiltersChevron);
  moreFiltersBtn.hidden = true;
  moreFiltersBtn.addEventListener("click", () => {
    toggleFilterDropdown();
  });

  inlineFilterBar.append(inlineFiltersSlot, moreFiltersBtn);
  if (filterBarActionsEl) {
    filterBarActionsEl.classList.add("dt-filter-bar-actions");
    inlineFilterBar.appendChild(filterBarActionsEl);
  }

  // Inline slide-down dropdown panel below toolbar/filter bar (no side drawer or sheet)
  const filterDropdown = document.createElement("div");
  filterDropdown.className = "dt-filter-slidedown";
  filterDropdown.hidden = true;
  filterDropdown.setAttribute("role", "region");
  filterDropdown.setAttribute("aria-label", translateText("Filters", currentLanguage()));

  const filterDropdownInner = document.createElement("div");
  filterDropdownInner.className = "dt-filter-slidedown-inner";

  const dropdownSortSlot = document.createElement("div");
  dropdownSortSlot.className = "dt-slidedown-sort";
  dropdownSortSlot.hidden = true;

  const dropdownPrimarySlot = document.createElement("div");
  dropdownPrimarySlot.className = "dt-slidedown-primary";
  dropdownPrimarySlot.hidden = true;

  const dropdownBodySlot = document.createElement("div");
  dropdownBodySlot.className = "dt-slidedown-body";
  dropdownBodySlot.hidden = true;

  const dropdownFoot = document.createElement("div");
  dropdownFoot.className = "dt-slidedown-foot";

  filterDropdownInner.append(dropdownSortSlot, dropdownPrimarySlot, dropdownBodySlot, dropdownFoot);
  filterDropdown.appendChild(filterDropdownInner);

  // Hidden filter host bin + removable active chips bar
  const hiddenFiltersBin = document.createElement("div");
  hiddenFiltersBin.className = "dt-hidden-filters-bin";
  hiddenFiltersBin.hidden = true;
  const chipsBar = document.createElement("div");
  chipsBar.className = "chips dt-chips-bar";
  chipsBar.hidden = true;

  // Bulk Action Bar (Desktop top bar / Mobile docked bottom bar)
  const desktopBulkBar = document.createElement("div");
  desktopBulkBar.className = "dt-bulk-bar dt-bulk-bar--desktop";
  desktopBulkBar.hidden = true;

  const mobileBulkBar = document.createElement("div");
  mobileBulkBar.className = "dt-bulk-bar dt-bulk-bar--mobile";
  mobileBulkBar.hidden = true;

  // Status banner slots (OfflineBanner + ErrorState keeping cached rows visible)
  const offlineBanner = createOfflineBanner({ onOnline: () => state.reload?.() });
  const errorSlot = document.createElement("div");
  errorSlot.className = "dt-error-slot";

  // Body viewport slot
  const bodyHost = document.createElement("div");
  bodyHost.className = "dt-body-host";

  // Pagination / Load more slot
  const footerSlot = document.createElement("div");
  footerSlot.className = "dt-footer-slot";

  if (cardTitle) {
    const heading = document.createElement("h2");
    heading.className = "dt-card-title";
    heading.textContent = translateText(cardTitle, currentLanguage());
    root.appendChild(heading);
  }
  root.append(topToolbar, inlineFilterBar, filterDropdown, hiddenFiltersBin, chipsBar, desktopBulkBar, offlineBanner.el, errorSlot, bodyHost, footerSlot, mobileBulkBar);

  let filtersOpen = false;
  let dropdownCloseTimer = null;

  filterDropdown.addEventListener("keydown", (ev) => {
    if (ev.key !== "Escape" || !filtersOpen) return;
    if (document.querySelector(".mm-floating-menu, .drp-popover")) return;
    ev.preventDefault();
    ev.stopPropagation();
    toggleFilterDropdown(false);
    const opener = desktopMode && !moreFiltersBtn.hidden ? moreFiltersBtn : filterBtn;
    opener?.focus?.();
  });

  const checkHasSecondary = () => {
    if (typeof hasSecondaryFilters === "function") return Boolean(hasSecondaryFilters());
    if (hasSecondaryFilters != null) return Boolean(hasSecondaryFilters);
    return Boolean(filtersHostEl);
  };

  const parkFiltersHost = () => {
    const dropdownActive = filtersOpen || dropdownCloseTimer !== null;
    if (inlineFiltersHostEl) {
      if (desktopMode) {
        inlineFiltersHostEl.classList.remove("dt-filters-in-dropdown");
        inlineFiltersHostEl.hidden = inlineFiltersHostEl.childElementCount === 0;
        if (inlineFiltersHostEl.parentNode !== inlineFiltersSlot) {
          inlineFiltersSlot.replaceChildren(inlineFiltersHostEl);
        }
      } else if (!dropdownActive) {
        inlineFiltersHostEl.classList.remove("dt-filters-in-dropdown");
        inlineFiltersHostEl.hidden = true;
        if (inlineFiltersHostEl.parentNode !== hiddenFiltersBin) {
          hiddenFiltersBin.appendChild(inlineFiltersHostEl);
        }
      }
    }
    if (filtersHostEl && !dropdownActive) {
      filtersHostEl.hidden = true;
      filtersHostEl.classList.remove("m-filters-in-sheet", "dt-filters-in-dropdown", "dt-filters-inline");
      if (filtersHostEl.parentNode !== hiddenFiltersBin) {
        hiddenFiltersBin.appendChild(filtersHostEl);
      }
    }
  };
  if (filtersHostEl) {
    parkFiltersHost();
    filtersHostEl.addEventListener("mm:filters-updated", () => {
      syncChips();
      syncFilterDot();
    });
  } else if (inlineFiltersHostEl) {
    parkFiltersHost();
  }

  function syncChips() {
    const lang = currentLanguage();
    chipsBar.replaceChildren();
    const srcChips = filtersHostEl?.querySelector("#chips");
    if (srcChips && srcChips.children.length) {
      Array.from(srcChips.children).forEach((ch, idx) => {
        const clone = ch.cloneNode(true);
        clone.addEventListener("click", (ev) => {
          const resetBtn = ev.target?.closest?.("[data-reset]");
          if (resetBtn) {
            srcChips.querySelector("[data-reset]")?.click();
            state.clearSort();
            return;
          }
          const origBtn = srcChips.children[idx];
          origBtn?.click?.();
        });
        chipsBar.appendChild(clone);
      });
    } else {
      const snap = state.get();
      snap.sorts.forEach((s) => {
        const col = colMap.get(s.col);
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "chip";
        btn.textContent = `${translateText("Sort", lang)}: ${translateText(col?.label || s.col, lang)} ${s.dir === "asc" ? "↑" : "↓"} ×`;
        btn.addEventListener("click", () => state.clearSort());
        chipsBar.appendChild(btn);
      });
    }
    chipsBar.hidden = chipsBar.children.length === 0;
  }

  let dropdownStatusEl = null;
  let dropdownClearBtn = null;
  let dropdownApplyBtn = null;

  function syncDropdownFooter(totalCount = null) {
    if (!dropdownStatusEl && !dropdownClearBtn && !dropdownApplyBtn) return;
    const lang = currentLanguage();
    const isAr = lang === "ar";
    const snap = state.get();
    const count = totalCount !== null
      ? totalCount
      : (typeof externalFilterCount === "function"
        ? externalFilterCount()
        : Object.values(snap.filters).filter((v) => v !== "" && v != null).length);
    if (dropdownStatusEl) {
      dropdownStatusEl.classList.toggle("is-active", count > 0);
      if (count === 0) {
        dropdownStatusEl.textContent = translateText("No active filters", lang);
      } else if (count === 1) {
        dropdownStatusEl.textContent = translateText("1 active filter", lang);
      } else {
        dropdownStatusEl.textContent = isAr
          ? `${count} ${translateText("active filters", lang)}`
          : `${count} active filters`;
      }
    }
    if (dropdownClearBtn) {
      dropdownClearBtn.disabled = count === 0;
    }
    if (dropdownApplyBtn) {
      const baseApply = translateText("Apply filters", lang);
      dropdownApplyBtn.textContent = count > 0 ? `${baseApply} (${count})` : baseApply;
    }
  }

  function syncFilterDot() {
    const snap = state.get();
    const totalCount = typeof externalFilterCount === "function"
      ? externalFilterCount()
      : Object.values(snap.filters).filter((v) => v !== "" && v != null).length;
    const secCount = typeof secondaryFilterCount === "function" ? secondaryFilterCount() : totalCount;
    const secAvailable = checkHasSecondary();
    const hasInline = Boolean(inlineFiltersHostEl && inlineFiltersHostEl.childElementCount > 0);
    const hasSortCols = columns.some((c) => c.sortable);

    moreFiltersBtn.hidden = !desktopMode || !secAvailable;
    moreFiltersBtn.classList.toggle("is-active", secCount > 0);
    moreFiltersBadge.textContent = secCount > 0 ? String(secCount) : "";
    moreFiltersBadge.hidden = secCount === 0;
    inlineFilterBar.hidden = !desktopMode || (!hasInline && !secAvailable && !filterBarActionsEl);

    if (filterBarActionsEl) {
      if (desktopMode) {
        if (filterBarActionsEl.parentNode !== inlineFilterBar) inlineFilterBar.appendChild(filterBarActionsEl);
      } else if (filterBarActionsEl.parentNode !== leftTools) {
        filterBtn.after(filterBarActionsEl);
      }
    }

    if (desktopMode) {
      filterBtn.hidden = inlineFiltersHostEl ? true : !secAvailable;
      filterBtn.classList.toggle("is-active", totalCount > 0);
      filterBadgeDot.textContent = totalCount > 0 ? String(totalCount) : "";
      filterBadgeDot.hidden = totalCount === 0;
    } else {
      const mobileTotal = totalCount + snap.sorts.length;
      filterBtn.hidden = !hasInline && !secAvailable && !hasSortCols;
      filterBtn.classList.toggle("is-active", mobileTotal > 0);
      filterBadgeDot.textContent = mobileTotal > 0 ? String(mobileTotal) : "";
      filterBadgeDot.hidden = mobileTotal === 0;
    }
    syncDropdownFooter(totalCount);
  }

  function renderColumnMenu(snap) {
    if (!colsDetails) return;
    colsDetails.hidden = !desktopMode;
    if (!desktopMode) return;
    const lang = currentLanguage();
    const menu = colsDetails.querySelector(".menu");
    if (!menu) return;
    const sig = `${snap.visibleCols.join(",")}|${columns.map((c) => c.key).join(",")}|${lang}`;
    if (menu.dataset.sig === sig) return;
    menu.dataset.sig = sig;
    menu.replaceChildren();

    const quickRow = document.createElement("div");
    quickRow.className = "dt-cols-actions";
    const showAllBtn = document.createElement("button");
    showAllBtn.type = "button";
    showAllBtn.className = "linkish small";
    showAllBtn.textContent = translateText("Show all", lang);
    showAllBtn.onclick = () => state.setVisibleCols(columns.map((c) => c.key));
    const resetDefBtn = document.createElement("button");
    resetDefBtn.type = "button";
    resetDefBtn.className = "linkish small";
    resetDefBtn.textContent = translateText("Reset default", lang);
    resetDefBtn.onclick = () => state.setVisibleCols(state.getDefaultCols ? state.getDefaultCols() : columns.slice(0, 6).map((c) => c.key));
    quickRow.append(showAllBtn, resetDefBtn);
    menu.appendChild(quickRow);

    const visibleSet = new Set(snap.visibleCols);
    const orderedCols = [
      ...snap.visibleCols.map((k) => colMap.get(k)).filter(Boolean),
      ...columns.filter((c) => !visibleSet.has(c.key)),
    ];
    orderedCols.forEach((col) => {
      const lbl = document.createElement("label");
      lbl.className = "check dt-col-option";
      const cb = document.createElement("input");
      cb.type = "checkbox";
      cb.dataset.col = col.key;
      cb.checked = visibleSet.has(col.key);
      if (col.hideable === false || col.pinnedFirst === true) {
        cb.disabled = true;
        cb.checked = true;
      }
      const labelText = translateText(col.label, lang);
      lbl.title = labelText;
      const span = document.createElement("span");
      span.textContent = labelText;
      lbl.append(cb, span);
      menu.appendChild(lbl);
    });
  }

  function renderDropdownSortOptions(sortSlot) {
    const lang = currentLanguage();
    const sortableCols = columns.filter((c) => c.sortable);
    sortSlot.replaceChildren();
    if (desktopMode || !sortableCols.length) {
      sortSlot.hidden = true;
      return;
    }
    sortSlot.hidden = false;
    const title = document.createElement("div");
    title.className = "dt-slidedown-sort-label";
    title.textContent = translateText("Sort by", lang);
    const pillsWrap = document.createElement("div");
    pillsWrap.className = "dt-slidedown-sort-pills";
    const curSorts = state.get().sorts;
    sortableCols.forEach((col) => {
      const active = curSorts.find((s) => s.col === col.key);
      const pill = document.createElement("button");
      pill.type = "button";
      pill.className = `dt-sort-pill${active ? " is-active" : ""}`;
      const dirMark = active ? (active.dir === "asc" ? " \u2191" : " \u2193") : "";
      pill.textContent = `${translateText(col.label, lang)}${dirMark}`;
      pill.addEventListener("click", () => {
        state.toggleSort(col.key);
        renderDropdownSortOptions(sortSlot);
      });
      pillsWrap.appendChild(pill);
    });
    sortSlot.append(title, pillsWrap);
  }

  function toggleFilterDropdown(force = null, { immediate = false } = {}) {
    const wantOpen = force === null ? !filtersOpen : Boolean(force);
    clearTimeout(dropdownCloseTimer);
    dropdownCloseTimer = null;

    if (!wantOpen) {
      filtersOpen = false;
      filterBtn.setAttribute("aria-expanded", "false");
      moreFiltersBtn.setAttribute("aria-expanded", "false");
      filterBtn.classList.remove("is-expanded");
      moreFiltersBtn.classList.remove("is-expanded");
      filterDropdown.classList.remove("is-open");

      const finishClose = () => {
        dropdownCloseTimer = null;
        if (filtersOpen) return;
        filterDropdown.hidden = true;
        parkFiltersHost();
        dropdownPrimarySlot.replaceChildren();
        dropdownPrimarySlot.hidden = true;
        dropdownBodySlot.replaceChildren();
        dropdownBodySlot.hidden = true;
        syncChips();
        syncFilterDot();
      };

      if (immediate) finishClose();
      else dropdownCloseTimer = setTimeout(finishClose, 175);
      return;
    }

    const lang = currentLanguage();
    const opener = desktopMode && !moreFiltersBtn.hidden ? moreFiltersBtn : filterBtn;
    const otherBtn = opener === moreFiltersBtn ? filterBtn : moreFiltersBtn;
    filtersOpen = true;
    opener.setAttribute("aria-expanded", "true");
    opener.classList.add("is-expanded");
    otherBtn.setAttribute("aria-expanded", "false");
    otherBtn.classList.remove("is-expanded");

    filterDropdown.setAttribute("aria-label", translateText(desktopMode ? "More Filters" : "Filters", lang));
    renderDropdownSortOptions(dropdownSortSlot);

    if (!desktopMode && inlineFiltersHostEl && inlineFiltersHostEl.childElementCount > 0) {
      inlineFiltersHostEl.hidden = false;
      inlineFiltersHostEl.classList.add("dt-filters-in-dropdown");
      dropdownPrimarySlot.replaceChildren(inlineFiltersHostEl);
      dropdownPrimarySlot.hidden = false;
    } else {
      dropdownPrimarySlot.replaceChildren();
      dropdownPrimarySlot.hidden = true;
    }

    if (filtersHostEl && checkHasSecondary()) {
      filtersHostEl.hidden = false;
      filtersHostEl.classList.add("dt-filters-inline", "dt-filters-in-dropdown");
      dropdownBodySlot.replaceChildren(filtersHostEl);
      dropdownBodySlot.hidden = false;
    } else {
      dropdownBodySlot.replaceChildren();
      dropdownBodySlot.hidden = true;
    }

    const statusEl = document.createElement("div");
    statusEl.className = "dt-slidedown-status";
    statusEl.setAttribute("role", "status");
    statusEl.setAttribute("aria-live", "polite");

    const clearBtn = createButton({
      label: translateText("Clear filters", lang),
      variant: "ghost",
      size: "sm",
      className: "dt-slidedown-clear-btn",
      onClick: () => {
        if (filtersHostEl?.querySelector("[data-reset]")) {
          filtersHostEl.querySelector("[data-reset]")?.click();
          state.resetAll({ onExternalReset: onResetFilters });
        } else {
          state.resetAll({ onExternalReset: onResetFilters });
        }
        renderDropdownSortOptions(dropdownSortSlot);
        syncDropdownFooter();
      },
    });
    const doneBtn = createButton({
      label: translateText("Apply filters", lang),
      variant: "primary",
      size: "sm",
      className: "dt-slidedown-apply-btn",
      onClick: () => {
        onFiltersChanged?.();
        toggleFilterDropdown(false);
      },
    });

    const actionsWrap = document.createElement("div");
    actionsWrap.className = "dt-slidedown-actions";
    actionsWrap.append(doneBtn, clearBtn);

    dropdownStatusEl = statusEl;
    dropdownClearBtn = clearBtn;
    dropdownApplyBtn = doneBtn;
    dropdownFoot.replaceChildren(actionsWrap, statusEl);
    syncDropdownFooter();

    filterDropdown.hidden = false;
    requestAnimationFrame(() => {
      if (filtersOpen) filterDropdown.classList.add("is-open");
    });
  }

  function openRowDetailSheet(row) {
    const lang = currentLanguage();
    const body = document.createElement("div");
    body.className = "dt-detail-sheet";

    const primaryCols = columns.filter((c) => c.primary || c.priority === 1);
    const titleCol = primaryCols[0] || columns[0];
    const titleText = titleCol ? normalizeCellResult(titleCol, row, { mobile: true, detail: true }).text : String(rowKey(row));

    const dl = document.createElement("dl");
    dl.className = "facts dt-detail-pairs";
    columns.forEach((col) => {
      const res = normalizeCellResult({
        ...col,
        render: col.detailRender || col.render,
      }, row, { mobile: true, detail: true });
      if (!res.text && !res.html && res.kind !== "node" && res.kind !== "badge") return;
      const dt = document.createElement("dt");
      dt.textContent = translateText(col.label, lang);
      const dd = document.createElement("dd");
      dd.dir = "auto";
      appendCellContent(dd, res, { allowEllipsisWrap: false, numeric: col.numeric, media: col.media });
      dl.append(dt, dd);
    });
    body.appendChild(dl);
    if (onMediaClick) {
      body.addEventListener("click", (ev) => {
        const mb = ev.target?.closest?.("[data-media-idx]");
        if (!mb) return;
        ev.preventDefault();
        ev.stopPropagation();
        onMediaClick(Number(mb.dataset.mediaIdx) || 0, row, ev);
      });
    }

    const actions = typeof rowActions === "function" ? rowActions(row).filter((a) => !a.hidden) : [];
    let footerNode = null;
    if (actions.length) {
      footerNode = document.createElement("div");
      footerNode.className = "dt-detail-actions";
      actions.forEach((act) => {
        footerNode.appendChild(createButton({
          label: translateText(act.label, lang),
          icon: act.icon || "",
          variant: act.danger ? "destructive" : (act.variant || "ghost"),
          size: "md",
          onClick: () => act.onClick?.(row, () => sheet.close()),
        }));
      });
    }

    const sheet = createBottomSheet({
      title: titleText || translateText("Details", lang),
      content: body,
      footer: footerNode,
    });
    sheet.open();
  }

  function renderBulkBars(snap) {
    const lang = currentLanguage();
    const count = snap.selectedKeys.size;
    const hasBulk = bulkActions.length > 0;

    // Desktop bulk bar (>= 768px)
    desktopBulkBar.hidden = !desktopMode || !hasBulk || count === 0;
    if (!desktopBulkBar.hidden) {
      desktopBulkBar.replaceChildren();
      const info = document.createElement("span");
      info.className = "dt-bulk-count";
      info.textContent = `${count} ${translateText("selected", lang)}`;
      desktopBulkBar.appendChild(info);

      const selectedRows = state.getSelectedRows();
      const btns = document.createElement("div");
      btns.className = "dt-bulk-actions";
      bulkActions.forEach((act) => {
        if (act.hidden && act.hidden(selectedRows)) return;
        btns.appendChild(createButton({
          label: translateText(act.label, lang),
          icon: act.icon || "",
          variant: act.variant || "ghost",
          size: "sm",
          onClick: () => act.onClick?.(selectedRows, state),
        }));
      });
      btns.appendChild(createButton({
        label: translateText("Clear selection", lang),
        variant: "ghost",
        size: "sm",
        onClick: () => state.clearSelection(),
      }));
      desktopBulkBar.appendChild(btns);
    }

    // Mobile bottom bulk bar (< 768px)
    mobileBulkBar.hidden = desktopMode || !snap.selectionMode;
    if (!mobileBulkBar.hidden) {
      mobileBulkBar.replaceChildren();
      const topRow = document.createElement("div");
      topRow.className = "dt-bulk-mobile-top";
      const info = document.createElement("span");
      info.className = "dt-bulk-count";
      info.textContent = `${count} ${translateText("selected", lang)}`;
      const controls = document.createElement("div");
      controls.style.cssText = "display:flex;gap:8px;";
      controls.append(
        createButton({
          label: translateText("Select all", lang),
          variant: "ghost",
          size: "sm",
          onClick: () => state.selectAll(snap.items),
        }),
        createButton({
          label: translateText("Cancel", lang),
          variant: "ghost",
          size: "sm",
          onClick: () => state.exitSelectionMode(),
        }),
      );
      topRow.append(info, controls);
      mobileBulkBar.appendChild(topRow);

      const selectedRows = state.getSelectedRows();
      const actionRow = document.createElement("div");
      actionRow.className = "dt-bulk-mobile-actions";
      bulkActions.forEach((act) => {
        if (act.hidden && act.hidden(selectedRows)) return;
        actionRow.appendChild(createButton({
          label: translateText(act.label, lang),
          icon: act.icon || "",
          variant: act.variant || "primary",
          size: "sm",
          disabled: selectedRows.length === 0,
          onClick: () => act.onClick?.(selectedRows, state),
        }));
      });
      if (selectedRows.length === 1 && typeof rowActions === "function") {
        rowActions(selectedRows[0]).filter((a) => !a.hidden).slice(0, 2).forEach((ra) => {
          actionRow.appendChild(createButton({
            label: translateText(ra.label, lang),
            icon: ra.icon || "",
            variant: ra.danger ? "destructive" : "ghost",
            size: "sm",
            onClick: () => {
              state.exitSelectionMode();
              ra.onClick?.(selectedRows[0], () => {});
            },
          }));
        });
      }
      if (actionRow.children.length) mobileBulkBar.appendChild(actionRow);
    }
  }

  // --- Keyed caches & active scroll container tracking for resize preservation ---
  const desktopRowCache = new Map();
  const mobileRowCache = new Map();
  let desktopTableWrap = null;
  let desktopTbody = null;
  let desktopThead = null;
  let lastDesktopBuildTr = null;
  let lastDesktopColSpan = 1;
  let mobileListEl = null;
  let mobileScrollSentinel = null;
  let intersectionObs = null;

  function activeScrollContainer() {
    return desktopMode ? desktopTableWrap : mobileListEl;
  }

  function renderDesktopTableSkeleton(visibleCols, snap) {
    const lang = currentLanguage();
    const wrap = document.createElement("div");
    wrap.className = "dt-table-wrap table-wrap";
    const table = document.createElement("table");
    table.className = "dt-table dt-table--skeleton";
    table.setAttribute("aria-label", translateText(ariaLabel, lang));
    const thead = document.createElement("thead");
    thead.className = "dt-thead";
    const htr = document.createElement("tr");
    if (bulkActions.length) {
      const thCb = document.createElement("th");
      thCb.setAttribute("scope", "col");
      thCb.className = "dt-col-check";
      htr.appendChild(thCb);
    }
    visibleCols.forEach((col) => {
      const th = document.createElement("th");
      th.setAttribute("scope", "col");
      th.textContent = translateText(col.label, lang);
      if (col.numeric || col.align === "right") th.classList.add("num");
      htr.appendChild(th);
    });
    thead.appendChild(htr);

    const tbody = document.createElement("tbody");
    tbody.setAttribute("role", "status");
    tbody.setAttribute("aria-label", translateText("Loading", lang));
    for (let i = 0; i < 6; i += 1) {
      const tr = document.createElement("tr");
      tr.className = "dt-tr";
      if (bulkActions.length) {
        const tdCb = document.createElement("td");
        tdCb.className = "dt-col-check";
        tdCb.appendChild(createSkeletonBlock({ width: "18px", height: "18px" }));
        tr.appendChild(tdCb);
      }
      visibleCols.forEach((col, ci) => {
        const td = document.createElement("td");
        td.appendChild(createSkeletonBlock({ width: ci === 0 ? "68%" : col.numeric ? "52%" : "80%", height: "14px" }));
        tr.appendChild(td);
      });
      tbody.appendChild(tr);
    }
    table.append(thead, tbody);
    wrap.appendChild(table);
    return wrap;
  }

  function buildDesktopCellAttrs(col, td) {
    td.dataset.colKey = col.key;
    if (col.numeric || col.align === "right") td.classList.add("num");
    if (col.align === "center") td.style.textAlign = "center";
    if (col.media) td.classList.add("cell-media");
    else if (col.compact) td.classList.add("cell-compact");
    else td.classList.add("cell-text");
    if (col.primary) td.classList.add("cell-primary");
    if (col.key === "code") td.classList.add("code");
    if (col.className) td.classList.add(...col.className.split(/\s+/).filter(Boolean));
  }

  function renderDesktopTable(snap) {
    const lang = currentLanguage();
    const visibleCols = snap.visibleCols.map((k) => colMap.get(k)).filter(Boolean);
    const hasBulk = bulkActions.length > 0;

    if (snap.loading && !snap.items.length) {
      bodyHost.replaceChildren(renderDesktopTableSkeleton(visibleCols, snap));
      desktopTableWrap = null;
      desktopTbody = null;
      desktopThead = null;
      return;
    }

    if (!snap.loading && !snap.items.length) {
      if (snap.error) {
        bodyHost.replaceChildren();
      } else {
        bodyHost.replaceChildren(createEmptyState({
          message: emptyMessage,
          actionLabel: emptyActionLabel,
          onAction: onEmptyAction,
        }));
      }
      desktopTableWrap = null;
      desktopTbody = null;
      desktopThead = null;
      return;
    }

    if (!desktopTableWrap || !desktopTableWrap.isConnected) {
      desktopTableWrap = document.createElement("div");
      desktopTableWrap.className = "dt-table-wrap table-wrap";
      desktopTableWrap.addEventListener("scroll", () => {
        state.setScrollTop(desktopTableWrap.scrollTop);
        const curItems = state.get().items;
        if (curItems.length > VIRTUAL_THRESHOLD && lastDesktopBuildTr) {
          updateDesktopVirtualSlice(curItems, lastDesktopBuildTr, lastDesktopColSpan);
        }
      }, { passive: true });

      const table = document.createElement("table");
      table.className = "dt-table";
      table.setAttribute("aria-label", translateText(ariaLabel, lang));
      desktopThead = document.createElement("thead");
      desktopThead.className = "dt-thead";
      desktopTbody = document.createElement("tbody");
      desktopTbody.className = "dt-tbody";
      table.append(desktopThead, desktopTbody);
      desktopTableWrap.appendChild(table);

      let dragColKey = null;
      let suppressSortUntil = 0;
      const clearDragClasses = () => {
        desktopThead?.querySelectorAll("th").forEach((cell) => {
          cell.classList.remove("is-dragging", "is-drop-before", "is-drop-after");
        });
      };
      desktopThead.addEventListener("dragstart", (ev) => {
        const th = ev.target?.closest?.("th[data-col-key]");
        if (!th || th.draggable === false) return;
        const colDef = colMap.get(th.dataset.colKey);
        if (colDef && (colDef.reorderable === false || colDef.pinnedFirst === true)) {
          ev.preventDefault();
          return;
        }
        dragColKey = th.dataset.colKey;
        th.classList.add("is-dragging");
        if (ev.dataTransfer) {
          ev.dataTransfer.effectAllowed = "move";
          ev.dataTransfer.setData("text/plain", dragColKey);
        }
      });
      desktopThead.addEventListener("dragover", (ev) => {
        const th = ev.target?.closest?.("th[data-col-key]");
        if (!dragColKey || !th || th.dataset.colKey === dragColKey) return;
        const targetDef = colMap.get(th.dataset.colKey);
        const rect = th.getBoundingClientRect();
        const mid = rect.left + rect.width / 2;
        const rtlDir = getComputedStyle(th).direction === "rtl";
        let pos = (rtlDir ? ev.clientX > mid : ev.clientX < mid) ? "before" : "after";
        if (targetDef?.pinnedFirst === true && pos === "before") pos = "after";
        ev.preventDefault();
        if (ev.dataTransfer) ev.dataTransfer.dropEffect = "move";
        desktopThead.querySelectorAll("th.is-drop-before, th.is-drop-after").forEach((cell) => {
          if (cell !== th) cell.classList.remove("is-drop-before", "is-drop-after");
        });
        th.classList.toggle("is-drop-before", pos === "before");
        th.classList.toggle("is-drop-after", pos === "after");
        th.dataset.dropPos = pos;
      });
      desktopThead.addEventListener("dragleave", (ev) => {
        const th = ev.target?.closest?.("th[data-col-key]");
        if (th && !th.contains(ev.relatedTarget)) {
          th.classList.remove("is-drop-before", "is-drop-after");
        }
      });
      desktopThead.addEventListener("drop", (ev) => {
        const th = ev.target?.closest?.("th[data-col-key]");
        if (!dragColKey || !th || th.dataset.colKey === dragColKey) {
          clearDragClasses();
          return;
        }
        ev.preventDefault();
        const pos = th.dataset.dropPos === "after" ? "after" : "before";
        const targetKey = th.dataset.colKey;
        const fromKey = dragColKey;
        dragColKey = null;
        suppressSortUntil = Date.now() + 250;
        clearDragClasses();
        state.reorderCols?.(fromKey, targetKey, pos);
      });
      desktopThead.addEventListener("dragend", () => {
        dragColKey = null;
        suppressSortUntil = Date.now() + 150;
        clearDragClasses();
      });

      // Event delegation on desktop table
      desktopTableWrap.addEventListener("click", (ev) => {
        const descBtn = ev.target?.closest?.("[data-desc-popover]");
        if (descBtn) {
          ev.preventDefault();
          ev.stopPropagation();
          const tr = descBtn.closest?.("tr[data-dt-key]");
          if (!tr) return;
          const nextOpen = !tr.classList.contains("is-desc-open");
          closeDescPopover();
          tr.classList.toggle("is-desc-open", nextOpen);
          descBtn.setAttribute("aria-expanded", String(nextOpen));
          return;
        }
        if (ev.target?.closest?.(".dt-desc-popover")) {
          ev.stopPropagation();
          return;
        }
        closeDescPopover();
        const mediaBtn = ev.target?.closest?.("[data-media-idx]");
        if (mediaBtn) {
          ev.preventDefault();
          ev.stopPropagation();
          const tr = mediaBtn.closest?.("tr[data-dt-key]");
          const entry = tr ? desktopRowCache.get(tr.dataset.dtKey) : null;
          onMediaClick?.(Number(mediaBtn.dataset.mediaIdx) || 0, entry?.row || null, ev);
          return;
        }
        const cb = ev.target?.closest?.(".dt-row-check");
        if (cb) {
          ev.stopPropagation();
          state.toggleSelect(cb.dataset.rowKey);
          return;
        }
        const th = ev.target?.closest?.("th[data-sort]");
        if (th) {
          if (Date.now() < suppressSortUntil) return;
          state.toggleSort(th.dataset.sort);
          return;
        }
        const checkCell = ev.target?.closest?.("td.dt-col-check, th.dt-col-check");
        if (checkCell && !ev.target?.closest?.("input[type='checkbox']")) {
          const cb = checkCell.querySelector("input[type='checkbox']");
          if (cb && !cb.disabled) cb.click();
          return;
        }
        if (ev.target?.closest?.("button, a, input, select")) return;
        const tr = ev.target?.closest?.("tr[data-dt-key]");
        if (!tr) return;
        const entry = desktopRowCache.get(tr.dataset.dtKey);
        if (!entry) return;
        if (onRowClick) onRowClick(entry.row, ev);
        else openRowDetailSheet(entry.row);
      });

      desktopTableWrap.addEventListener("keydown", (ev) => {
        if (ev.key === "Escape") {
          closeDescPopover();
          return;
        }
        if (ev.key === "Enter" || ev.key === " ") {
          const th = ev.target?.closest?.("th[data-sort]");
          if (th) {
            ev.preventDefault();
            state.toggleSort(th.dataset.sort);
            return;
          }
        }
        if (ev.key === "Enter") {
          const tr = ev.target?.closest?.("tr[data-dt-key]");
          if (!tr) return;
          const entry = desktopRowCache.get(tr.dataset.dtKey);
          if (entry) {
            if (onRowClick) onRowClick(entry.row, ev);
            else openRowDetailSheet(entry.row);
          }
        }
      });

      if (onRowContextMenu) {
        desktopTableWrap.addEventListener("contextmenu", (ev) => {
          const tr = ev.target?.closest?.("tr[data-dt-key]");
          const entry = tr ? desktopRowCache.get(tr.dataset.dtKey) : null;
          const cell = ev.target?.closest?.("td[data-col-key], th[data-col-key]");
          const colKey = cell?.dataset?.colKey || "";
          const colDef = colKey ? colMap.get(colKey) : null;
          onRowContextMenu(ev, entry?.row || null, {
            colKey,
            colLabel: colDef?.label || "",
            canHideCol: Boolean(colDef && colDef.hideable !== false && colDef.pinnedFirst !== true),
            hideColumn: () => {
              if (colDef && colDef.hideable !== false && colDef.pinnedFirst !== true) state.toggleCol(colDef.key);
            },
          });
        });
      }
    }

    if (bodyHost.firstChild !== desktopTableWrap) {
      bodyHost.replaceChildren(desktopTableWrap);
    }

    const isRich = density === "rich" && Boolean(richRow);
    const richPrimaryKey = isRich ? (richRow.primaryKey || "title") : "";
    const mergedSet = isRich ? new Set(richRow.mergedKeys || ["description", "address", "media"]) : new Set();
    let activeCols = isRich ? visibleCols.filter((c) => !mergedSet.has(c.key)) : visibleCols;
    if (isRich && richPrimaryKey && !activeCols.some((c) => c.key === richPrimaryKey) && colMap.has(richPrimaryKey)) {
      const codeIdx = activeCols.findIndex((c) => c.key === "code");
      const insertAt = codeIdx >= 0 ? codeIdx + 1 : 0;
      activeCols = [...activeCols.slice(0, insertAt), colMap.get(richPrimaryKey), ...activeCols.slice(insertAt)];
    }
    const showInlineBadges = isRich && typeof richRow?.getBadges === "function" && !activeCols.some((c) => c.key === "status");

    // Header row (<th scope="col" aria-sort="...">)
    const htr = document.createElement("tr");
    if (hasBulk) {
      const thCb = document.createElement("th");
      thCb.setAttribute("scope", "col");
      thCb.className = "dt-col-check";
      const allSelected = snap.items.length > 0 && snap.items.every((r) => snap.selectedKeys.has(String(rowKey(r))));
      const selAll = document.createElement("input");
      selAll.type = "checkbox";
      selAll.className = "dt-checkbox";
      selAll.checked = allSelected;
      selAll.setAttribute("aria-label", translateText("Select all", lang));
      selAll.addEventListener("change", () => {
        if (selAll.checked) state.selectAll(snap.items);
        else state.clearSelection();
      });
      thCb.appendChild(selAll);
      htr.appendChild(thCb);
    }

    activeCols.forEach((col) => {
      const th = document.createElement("th");
      th.setAttribute("scope", "col");
      const isReorderable = col.reorderable !== false && col.pinnedFirst !== true;
      th.draggable = isReorderable;
      th.dataset.colKey = col.key;
      if (isReorderable) th.title = translateText("Drag to reorder columns", lang);
      if (col.pinnedFirst) th.classList.add("col-pinned-first");
      if (col.numeric || col.align === "right") th.classList.add("num");
      if (isRich && col.key === richPrimaryKey) th.classList.add("col-rich-main");
      else if (col.media) th.classList.add("col-media");
      else if (col.compact) th.classList.add("col-compact");

      const sortIdx = snap.sorts.findIndex((s) => s.col === col.key);
      const activeSort = sortIdx >= 0 ? snap.sorts[sortIdx] : null;
      const lblSpan = document.createElement("span");
      lblSpan.textContent = translateText(col.label, lang);
      th.appendChild(lblSpan);

      if (col.sortable) {
        th.dataset.sort = col.key;
        th.setAttribute("role", "button");
        th.setAttribute("tabindex", "0");
        th.setAttribute("aria-sort", activeSort ? (activeSort.dir === "asc" ? "ascending" : "descending") : "none");
        if (activeSort) th.classList.add(`sorted-${activeSort.dir}`);
        const ind = document.createElement("span");
        ind.className = "sort-ind";
        ind.setAttribute("aria-hidden", "true");
        const orderBadge = activeSort && snap.sorts.length > 1 ? String(sortIdx + 1) : "";
        ind.innerHTML = `${activeSort ? (activeSort.dir === "asc" ? "&uarr;" : "&darr;") : "&varr;"}${orderBadge ? `<sup>${orderBadge}</sup>` : ""}`;
        th.appendChild(ind);
      }
      htr.appendChild(th);
    });
    desktopThead.replaceChildren(htr);

    // Build/update keyed desktop <tr> rows
    const liveKeys = new Set();
    const rowNodes = [];
    const totalRows = snap.items.length;
    const buildTr = (row, rowIdx = 0) => {
      const k = String(rowKey(row));
      liveKeys.add(k);
      const isSelected = snap.selectedKeys.has(k);
      const statusKey = typeof rowStatus === "function" ? resolveRowStatusKey(rowStatus(row)) : "";
      const statusCls = statusKey ? `row--status-${statusKey}` : "";
      const popAbove = totalRows > 3 && rowIdx >= totalRows - 2;
      const colSig = activeCols.map((c) => {
        if (isRich && c.key === richPrimaryKey) {
          const thumbs = richRow.getThumbnail ? (richRow.getThumbnail(row) || []) : (typeof mobileThumbnail === "function" ? (mobileThumbnail(row) || []) : []);
          const rTitle = String(richRow.getTitle?.(row) ?? row?.[c.key] ?? "");
          const rDesc = String(richRow.getDescription?.(row) ?? row?.description ?? "");
          const rAddr = String(richRow.getAddress?.(row) ?? row?.address ?? "");
          const rBadges = showInlineBadges ? (richRow.getBadges(row) || []).map((b) => b.label).join(",") : "";
          const tFirst = thumbs[0]?.src || "";
          return `${c.key}:RICH:${rTitle}:${rDesc}:${rAddr}:${thumbs.length}:${tFirst}:${rBadges}:${popAbove ? 1 : 0}`;
        }
        const res = normalizeCellResult(c, row, { mobile: false, detail: false });
        return `${c.key}:${res.text || res.html || ""}`;
      }).join("|");
      const clsExtra = typeof rowClass === "function" ? rowClass(row) : "clickable";
      const attrs = typeof rowAttrs === "function" ? (rowAttrs(row) || {}) : {};
      const sig = `${lang}|${isRich ? "rich" : "compact"}|${isSelected ? 1 : 0}|${hasBulk ? 1 : 0}|${statusKey}|${clsExtra}|${colSig}|${JSON.stringify(attrs)}`;

      let entry = desktopRowCache.get(k);
      if (!entry) {
        const tr = document.createElement("tr");
        entry = { tr, row, sig: "" };
        desktopRowCache.set(k, entry);
      }
      entry.row = row;
      if (entry.sig !== sig) {
        entry.sig = sig;
        const tr = entry.tr;
        tr.className = `dt-tr ${clsExtra} ${statusCls}${isSelected ? " is-selected" : ""}`.replace(/\s+/g, " ").trim();
        tr.setAttribute("tabindex", "0");
        tr.dataset.dtKey = k;
        if (statusKey) tr.dataset.rowStatus = statusKey;
        else delete tr.dataset.rowStatus;
        Object.entries(attrs).forEach(([ak, av]) => {
          if (av != null) tr.setAttribute(ak, String(av));
        });
        tr.replaceChildren();

        if (hasBulk) {
          const tdCb = document.createElement("td");
          tdCb.className = "dt-col-check";
          const cb = document.createElement("input");
          cb.type = "checkbox";
          cb.className = "dt-checkbox dt-row-check";
          cb.dataset.rowKey = k;
          cb.checked = isSelected;
          cb.setAttribute("aria-label", translateText("Select", lang));
          tdCb.appendChild(cb);
          tr.appendChild(tdCb);
        }

        activeCols.forEach((col) => {
          const td = document.createElement("td");
          if (isRich && col.key === richPrimaryKey) {
            td.dataset.colKey = col.key;
            td.className = "cell-text cell-primary cell-rich-main";
            const cellWrap = document.createElement("div");
            cellWrap.className = "dt-rich-cell";

            const thumbItems = richRow.getThumbnail
              ? (richRow.getThumbnail(row) || [])
              : (typeof mobileThumbnail === "function" ? (mobileThumbnail(row) || []) : []);
            const rTitle = String(richRow.getTitle?.(row) ?? row?.[col.key] ?? "").trim();
            const rDesc = String(richRow.getDescription?.(row) ?? row?.description ?? "").trim();
            const rAddr = String(richRow.getAddress?.(row) ?? row?.address ?? "").trim();

            buildThumbEl(thumbItems, rTitle || k, lang, { baseClass: "dt-rich-thumb", target: cellWrap });

            const bodyCol = document.createElement("div");
            bodyCol.className = "dt-rich-body";

            const headRow = document.createElement("div");
            headRow.className = "dt-rich-head";
            const titleEl = document.createElement("span");
            titleEl.className = "dt-rich-title";
            titleEl.dir = "auto";
            if (rTitle) titleEl.title = rTitle;
            const titleBdi = document.createElement("bdi");
            titleBdi.className = "dt-bdi-text";
            titleBdi.dir = "auto";
            titleBdi.textContent = rTitle || "—";
            titleEl.appendChild(titleBdi);
            headRow.appendChild(titleEl);

            if (showInlineBadges) {
              const badges = richRow.getBadges(row) || [];
              if (badges.length) {
                const badgeStrip = document.createElement("span");
                badgeStrip.className = "dt-rich-badges";
                badges.forEach((b) => {
                  const pill = document.createElement("span");
                  pill.className = `badge ${b.badgeClass || ""}`.trim();
                  pill.textContent = b.label;
                  badgeStrip.appendChild(pill);
                });
                headRow.appendChild(badgeStrip);
              }
            }
            bodyCol.appendChild(headRow);

            bodyCol.appendChild(buildDescPopoverWrap(rDesc, lang, {
              asButton: true,
              popAbove,
              wrapClass: "dt-rich-desc-wrap",
              descClass: "dt-rich-desc",
            }));

            const addrEl = document.createElement("span");
            addrEl.className = `dt-rich-addr${rAddr ? "" : " is-empty"}`;
            addrEl.dir = "auto";
            if (rAddr) addrEl.title = rAddr;
            const addrBdi = document.createElement("bdi");
            addrBdi.className = "dt-bdi-text";
            addrBdi.dir = "auto";
            addrBdi.textContent = rAddr || "—";
            addrEl.appendChild(addrBdi);
            bodyCol.appendChild(addrEl);

            cellWrap.appendChild(bodyCol);
            td.appendChild(cellWrap);
            tr.appendChild(td);
            return;
          }
          buildDesktopCellAttrs(col, td);
          const norm = normalizeCellResult(col, row, { mobile: false, detail: false });
          appendCellContent(td, norm, { allowEllipsisWrap: !col.media, numeric: col.numeric, media: col.media });
          tr.appendChild(td);
        });
      }
      return entry.tr;
    };

    lastDesktopBuildTr = buildTr;
    lastDesktopColSpan = activeCols.length + (hasBulk ? 1 : 0);

    if (snap.items.length > VIRTUAL_THRESHOLD) {
      updateDesktopVirtualSlice(snap.items, buildTr, lastDesktopColSpan);
    } else {
      for (let i = 0; i < snap.items.length; i += 1) rowNodes.push(buildTr(snap.items[i], i));
      desktopTbody.replaceChildren(...rowNodes);
    }

    for (const oldKey of desktopRowCache.keys()) {
      if (!liveKeys.has(oldKey)) desktopRowCache.delete(oldKey);
    }
  }

  function populateThumbMedia(targetEl, thumbItems, primaryThumb, titleText) {
    if (primaryThumb.kind === "video") {
      const vid = document.createElement("video");
      vid.muted = true;
      vid.playsInline = true;
      vid.preload = "metadata";
      vid.src = `${primaryThumb.src}#t=0.1`;
      const playBadge = document.createElement("span");
      playBadge.className = "dt-card-thumb-play";
      playBadge.setAttribute("aria-hidden", "true");
      playBadge.appendChild(createIcon("play"));
      targetEl.append(vid, playBadge);
    } else {
      const img = document.createElement("img");
      img.loading = "lazy";
      img.decoding = "async";
      img.src = primaryThumb.src;
      img.alt = primaryThumb.name || titleText;
      targetEl.appendChild(img);
    }
    if (thumbItems.length > 1) {
      const countTag = document.createElement("span");
      countTag.className = "dt-card-thumb-more";
      countTag.setAttribute("aria-hidden", "true");
      countTag.textContent = `+${thumbItems.length - 1}`;
      targetEl.appendChild(countTag);
    }
  }

  function buildThumbEl(thumbItems, titleText, lang, { baseClass = "dt-card-thumb", target = null } = {}) {
    const firstImgIdx = thumbItems ? thumbItems.findIndex((m) => m.kind === "image") : -1;
    const previewIdx = firstImgIdx >= 0 ? firstImgIdx : 0;
    const primaryThumb = thumbItems && thumbItems.length ? thumbItems[previewIdx] : null;
    let node;
    if (primaryThumb?.src) {
      node = document.createElement("button");
      node.type = "button";
      node.className = `${baseClass}${primaryThumb.kind === "video" ? " is-video" : ""}`;
      node.dataset.mediaIdx = String(previewIdx);
      node.setAttribute("aria-label", translateText(`Open ${primaryThumb.name || titleText}`, lang));
      populateThumbMedia(node, thumbItems, primaryThumb, titleText);
    } else {
      node = document.createElement("span");
      node.className = `${baseClass} is-empty`;
      node.setAttribute("aria-hidden", "true");
      node.appendChild(createIcon("image"));
    }
    if (target) target.appendChild(node);
    return node;
  }

  function buildDescPopoverWrap(descText, lang, { asButton = true, popAbove = false, wrapClass = "dt-rich-desc-wrap", descClass = "dt-rich-desc" } = {}) {
    const wrap = document.createElement("div");
    wrap.className = wrapClass;
    const descEl = document.createElement("span");
    descEl.className = `${descClass}${descText ? "" : " is-empty"}`;
    descEl.dir = "auto";
    const descBdi = document.createElement("bdi");
    descBdi.className = "dt-bdi-text dt-rich-desc-bdi";
    descBdi.dir = "auto";
    descBdi.textContent = descText || translateText("No description", lang);
    descEl.appendChild(descBdi);
    wrap.appendChild(descEl);

    if (descText) {
      const btn = document.createElement(asButton ? "button" : "span");
      if (asButton) btn.type = "button";
      else {
        btn.setAttribute("role", "button");
        btn.tabIndex = 0;
        btn.addEventListener("keydown", (ev) => {
          if (ev.key === "Enter" || ev.key === " ") {
            ev.preventDefault();
            ev.stopPropagation();
            btn.click();
          }
        });
      }
      btn.className = "dt-rich-desc-btn";
      btn.dataset.descPopover = "1";
      btn.setAttribute("aria-label", translateText("Full description", lang));
      btn.setAttribute("aria-expanded", "false");
      btn.appendChild(createIcon("chevronDown", { className: "m-icon" }));
      wrap.appendChild(btn);

      const pop = document.createElement("div");
      pop.className = `dt-desc-popover${popAbove ? " is-above" : ""}`;
      pop.setAttribute("role", "tooltip");
      pop.dir = "auto";
      const popHead = document.createElement("div");
      popHead.className = "dt-desc-popover-title";
      popHead.textContent = translateText("Full description", lang);
      const popBody = document.createElement("bdi");
      popBody.className = "dt-desc-popover-body";
      popBody.dir = "auto";
      popBody.textContent = descText;
      pop.append(popHead, popBody);
      wrap.appendChild(pop);
    }
    return wrap;
  }

  function updateDesktopVirtualSlice(itemsArg = state.get().items, buildTrFn = null, colSpan = 1) {
    if (!desktopTbody || !desktopTableWrap) return;
    if (!buildTrFn) return;
    const total = itemsArg.length;
    const viewH = desktopTableWrap.clientHeight || 600;
    const sTop = desktopTableWrap.scrollTop || 0;
    const rowH = (density === "rich" && richRow) ? DESKTOP_RICH_ROW_HEIGHT : DESKTOP_ROW_HEIGHT;
    const overscan = 8;
    const startIdx = Math.max(0, Math.floor(sTop / rowH) - overscan);
    const endIdx = Math.min(total, Math.ceil((sTop + viewH) / rowH) + overscan);
    const topH = startIdx * rowH;
    const botH = Math.max(0, (total - endIdx) * rowH);

    const nodes = [];
    if (topH > 0) {
      const topSpacer = document.createElement("tr");
      topSpacer.className = "dt-virtual-spacer";
      const td = document.createElement("td");
      td.colSpan = colSpan;
      td.style.height = `${topH}px`;
      topSpacer.appendChild(td);
      nodes.push(topSpacer);
    }
    for (let i = startIdx; i < endIdx; i += 1) {
      nodes.push(buildTrFn(itemsArg[i], i));
    }
    if (botH > 0) {
      const botSpacer = document.createElement("tr");
      botSpacer.className = "dt-virtual-spacer";
      const td = document.createElement("td");
      td.colSpan = colSpan;
      td.style.height = `${botH}px`;
      botSpacer.appendChild(td);
      nodes.push(botSpacer);
    }
    desktopTbody.replaceChildren(...nodes);
  }

  // --- Mobile ListRow Card Renderer (< 768px): NO <table> ---
  function renderMobileList(snap) {
    const lang = currentLanguage();
    if (snap.loading && !snap.items.length) {
      bodyHost.replaceChildren(createSkeletonList(6));
      mobileListEl = null;
      return;
    }

    if (!snap.loading && !snap.items.length) {
      if (snap.error) {
        bodyHost.replaceChildren();
      } else {
        bodyHost.replaceChildren(createEmptyState({
          message: emptyMessage,
          actionLabel: emptyActionLabel,
          onAction: onEmptyAction,
        }));
      }
      mobileListEl = null;
      return;
    }

    if (!mobileListEl || !mobileListEl.isConnected) {
      mobileListEl = document.createElement("div");
      mobileListEl.className = "dt-mobile-list";
      mobileListEl.setAttribute("role", "list");
      mobileListEl.setAttribute("aria-label", translateText(ariaLabel, lang));
      mobileListEl.addEventListener("scroll", () => {
        state.setScrollTop(mobileListEl.scrollTop);
        const cur = state.get();
        if (cur.items.length > VIRTUAL_THRESHOLD) {
          renderMobileCards(cur);
        }
        if (cur.hasMore && !cur.loading && !cur.loadingMore) {
          const gap = mobileListEl.scrollHeight - mobileListEl.scrollTop - mobileListEl.clientHeight;
          if (gap < 180) state.loadMore();
        }
      }, { passive: true });
      mobileListEl.addEventListener("click", (ev) => {
        const descBtn = ev.target?.closest?.("[data-desc-popover]");
        if (descBtn) {
          ev.preventDefault();
          ev.stopPropagation();
          const card = descBtn.closest("[data-dt-key]");
          if (!card) return;
          const nextOpen = !card.classList.contains("is-desc-open");
          closeDescPopover();
          card.classList.toggle("is-desc-open", nextOpen);
          descBtn.setAttribute("aria-expanded", String(nextOpen));
          return;
        }
        if (ev.target?.closest?.(".dt-desc-popover")) {
          ev.stopPropagation();
          return;
        }
        const mediaBtn = ev.target?.closest?.("[data-media-idx]");
        if (!mediaBtn || !onMediaClick) return;
        ev.preventDefault();
        ev.stopPropagation();
        const card = mediaBtn.closest("[data-dt-key]");
        const entry = card ? mobileRowCache.get(card.dataset.dtKey) : null;
        if (entry?.row) {
          onMediaClick(Number(mediaBtn.dataset.mediaIdx) || 0, entry.row, ev);
        }
      });
    }

    if (bodyHost.firstChild !== mobileListEl) {
      bodyHost.replaceChildren(mobileListEl);
    }
    renderMobileCards(snap);
  }

  function renderMobileCards(snap) {
    if (!mobileListEl) return;
    const lang = currentLanguage();
    const isRich = density === "rich" && Boolean(richRow);
    const p1Cols = columns.filter((c) => c.primary || c.priority === 1);
    const p2Cols = columns.filter((c) => !c.primary && c.priority === 2);

    const buildAccordionContent = (accEl, row) => {
      accEl.replaceChildren();
      const dl = document.createElement("dl");
      dl.className = "dt-card-qa";
      const shownTitle = new Set(p1Cols.slice(0, 1).map((c) => c.key));
      let addedPairs = 0;
      columns.forEach((col) => {
        if (col.media || shownTitle.has(col.key)) return;
        const res = normalizeCellResult({ ...col, render: col.detailRender || col.render }, row, { mobile: true, detail: true });
        if (!res.text && !res.html && res.kind !== "node" && res.kind !== "badge") return;
        const item = document.createElement("div");
        item.className = "dt-card-qa-row";
        const dt = document.createElement("dt");
        dt.textContent = translateText(col.label, lang);
        const dd = document.createElement("dd");
        dd.dir = "auto";
        appendCellContent(dd, res, { allowEllipsisWrap: false, numeric: col.numeric, media: false });
        item.append(dt, dd);
        dl.appendChild(item);
        addedPairs += 1;
      });
      if (addedPairs) accEl.appendChild(dl);

      const actRow = document.createElement("div");
      actRow.className = "dt-card-qa-actions";
      const moreBtn = createButton({
        label: translateText("More details", lang),
        variant: "primary",
        size: "sm",
        onClick: (ev) => {
          ev.stopPropagation();
          if (onRowClick) onRowClick(row, ev);
          else openRowDetailSheet(row);
        },
      });
      actRow.appendChild(moreBtn);

      const actions = typeof rowActions === "function" ? rowActions(row).filter((a) => !a.hidden) : [];
      const editAct = actions.find((a) => !a.danger && (/^edit/i.test(a.label || "") || /update/i.test(a.label || "") || a.isEdit));
      if (editAct) {
        actRow.appendChild(createButton({
          label: translateText("Edit", lang),
          icon: editAct.icon || "edit",
          variant: "secondary",
          size: "sm",
          onClick: (ev) => {
            ev.stopPropagation();
            editAct.onClick?.(row);
          },
        }));
      }
      accEl.appendChild(actRow);
    };

    if (!mobileListEl.dataset.accordionBound) {
      mobileListEl.dataset.accordionBound = "1";
      mobileListEl._expandedKeys = mobileListEl._expandedKeys || new Set();
    }
    const expandedKeys = mobileListEl._expandedKeys;

    const liveKeys = new Set();
    const totalRows = snap.items.length;
    const buildCard = (row, rowIdx = 0) => {
      const k = String(rowKey(row));
      liveKeys.add(k);
      const isSelected = snap.selectedKeys.has(k);
      const selMode = snap.selectionMode;
      const isExpanded = !selMode && expandedKeys.has(k);
      const statusKey = typeof rowStatus === "function" ? resolveRowStatusKey(rowStatus(row)) : "";
      const statusCls = statusKey ? `row--status-${statusKey}` : "";
      const popAbove = totalRows > 2 && rowIdx >= totalRows - 2;

      const titleParts = isRich && richRow?.getTitle
        ? [String(richRow.getTitle(row) || "").trim()].filter(Boolean)
        : p1Cols.map((c) => normalizeCellResult({ ...c, render: c.mobileRender || c.render }, row, { mobile: true, detail: false }).text).filter(Boolean);
      const titleText = titleParts.join(" · ") || k;

      const rDesc = isRich ? String(richRow.getDescription?.(row) ?? row?.description ?? "").trim() : "";
      const rAddr = isRich ? String(richRow.getAddress?.(row) ?? row?.address ?? "").trim() : "";

      const badgeCols = p2Cols.filter((c) => c.mobileBadge);
      const subTextCols = p2Cols.filter((c) => !c.mobileBadge);
      const subParts = subTextCols.map((c) => {
        const res = normalizeCellResult({ ...c, render: c.mobileRender || c.render }, row, { mobile: true, detail: false });
        return res.text;
      }).filter(Boolean);

      const thumbItems = !selMode && (isRich ? (richRow.getThumbnail?.(row) || mobileThumbnail?.(row) || []) : (typeof mobileThumbnail === "function" ? (mobileThumbnail(row) || []) : null));
      const firstImgIdx = thumbItems ? thumbItems.findIndex((m) => m.kind === "image") : -1;
      const previewIdx = firstImgIdx >= 0 ? firstImgIdx : 0;
      const primaryThumb = thumbItems && thumbItems.length ? thumbItems[previewIdx] : null;
      const thumbSig = thumbItems ? `${thumbItems.length}:${primaryThumb?.kind || ""}:${primaryThumb?.src || ""}` : "";

      const badgeSigs = badgeCols.map((c) => normalizeCellResult(c, row, { mobile: true, detail: false }).text).join(",");
      const clsExtra = typeof rowClass === "function" ? rowClass(row) : "";
      const attrs = typeof rowAttrs === "function" ? (rowAttrs(row) || {}) : {};
      const sig = `${lang}|${isRich ? "rich" : "compact"}|${isSelected ? 1 : 0}|${selMode ? 1 : 0}|${isExpanded ? 1 : 0}|${statusKey}|${clsExtra}|${titleText}|${rDesc}|${rAddr}|${subParts.join("|")}|${badgeSigs}|${thumbSig}|${popAbove ? 1 : 0}|${JSON.stringify(attrs)}`;

      let entry = mobileRowCache.get(k);
      if (!entry || entry.sig !== sig) {
        const subtitleBlock = document.createElement("span");
        subtitleBlock.className = "dt-card-sub-block";
        if (isRich) {
          subtitleBlock.appendChild(buildDescPopoverWrap(rDesc, lang, {
            asButton: false,
            popAbove,
            wrapClass: "dt-rich-desc-wrap dt-card-rich-desc-wrap",
            descClass: "dt-card-rich-desc",
          }));
          const addrLine = document.createElement("span");
          addrLine.className = `dt-card-rich-addr${rAddr ? "" : " is-empty"}`;
          addrLine.dir = "auto";
          const addrBdi = document.createElement("bdi");
          addrBdi.className = "dt-bdi-text";
          addrBdi.dir = "auto";
          addrBdi.textContent = rAddr || "—";
          addrLine.appendChild(addrBdi);
          subtitleBlock.appendChild(addrLine);
        } else if (subParts.length) {
          const subLine = document.createElement("span");
          subLine.className = "m-list-row-subtitle";
          subLine.dir = "auto";
          subLine.textContent = subParts.join(" · ");
          subtitleBlock.appendChild(subLine);
        }
        const badgeRow = document.createElement("span");
        badgeRow.className = "dt-card-badges";
        badgeCols.forEach((bc) => {
          const bRes = normalizeCellResult(bc, row, { mobile: true, detail: false });
          if (!bRes.text && !bRes.html && bRes.kind !== "node" && bRes.kind !== "badge") return;
          if (bRes.kind === "badge") {
            badgeRow.appendChild(createStatusPill({
              label: bRes.label,
              variant: bRes.variant,
              className: bRes.badgeClass || "",
            }));
          } else if (bRes.kind === "node") {
            badgeRow.appendChild(bRes.node);
          } else if (bRes.kind === "html") {
            const tmp = document.createElement("span");
            tmp.innerHTML = bRes.html || "";
            const pills = [...tmp.querySelectorAll(".badge, .m-status-pill")];
            if (pills.length) pills.forEach((p) => badgeRow.appendChild(p));
            else if (bRes.text) badgeRow.appendChild(createStatusPill({ label: bRes.text }));
          } else if (bRes.text) {
            badgeRow.appendChild(createStatusPill({ label: bRes.text }));
          }
        });
        if (badgeRow.children.length) subtitleBlock.appendChild(badgeRow);

        let leadingNode = null;
        if (selMode) {
          const checkBox = document.createElement("span");
          checkBox.className = `dt-card-select-dot${isSelected ? " is-checked" : ""}`;
          checkBox.setAttribute("aria-hidden", "true");
          if (isSelected) checkBox.appendChild(createIcon("check"));
          leadingNode = checkBox;
        } else if (isRich || typeof mobileThumbnail === "function") {
          const thumbBase = isRich ? "dt-card-thumb dt-card-thumb--rich" : "dt-card-thumb";
          if (primaryThumb && primaryThumb.src) {
            const thumbBtn = document.createElement("span");
            thumbBtn.className = `${thumbBase}${primaryThumb.kind === "video" ? " is-video" : ""}`;
            thumbBtn.dataset.mediaIdx = String(previewIdx);
            thumbBtn.setAttribute("role", "button");
            thumbBtn.tabIndex = 0;
            thumbBtn.setAttribute("aria-label", translateText(`Open ${primaryThumb.name || titleText}`, lang));
            thumbBtn.addEventListener("keydown", (ev) => {
              if (ev.key === "Enter" || ev.key === " ") {
                ev.preventDefault();
                ev.stopPropagation();
                thumbBtn.click();
              }
            });
            populateThumbMedia(thumbBtn, thumbItems, primaryThumb, titleText);
            leadingNode = thumbBtn;
          } else {
            const emptyThumb = document.createElement("span");
            emptyThumb.className = `${thumbBase} is-empty`;
            emptyThumb.setAttribute("aria-hidden", "true");
            emptyThumb.appendChild(createIcon("image"));
            leadingNode = emptyThumb;
          }
        } else if (typeof mobileAvatar === "function") {
          const avInfo = mobileAvatar(row);
          if (avInfo) leadingNode = createAvatar({ ...avInfo, size: 40 });
        }

        const trailingNode = document.createElement("span");
        trailingNode.className = "dt-card-trailing";
        if (!selMode) {
          trailingNode.appendChild(createIcon("chevronRight", { flipRtl: true }));
        }

        const cardWrap = document.createElement("div");
        cardWrap.className = `dt-mobile-card-wrap${isRich ? " dt-mobile-card-wrap--rich" : ""}${mobileAccordion && isExpanded ? " is-expanded" : ""}${isSelected ? " is-selected" : ""} ${statusCls}`.replace(/\s+/g, " ").trim();
        cardWrap.setAttribute("role", "listitem");
        cardWrap.dataset.dtKey = k;
        if (statusKey) cardWrap.dataset.rowStatus = statusKey;
        Object.entries(attrs).forEach(([ak, av]) => {
          if (av != null) cardWrap.setAttribute(ak, String(av));
        });

        const accEl = mobileAccordion ? document.createElement("div") : null;
        let toggleAccordion = null;
        if (accEl) {
          accEl.className = "dt-card-accordion";
          accEl.hidden = !isExpanded;
          if (isExpanded) buildAccordionContent(accEl, row);
        }

        const rowEl = createListRow({
          leading: leadingNode,
          title: titleText,
          subtitleNode: subtitleBlock,
          trailing: trailingNode,
          ariaCurrent: isSelected ? "true" : "",
          className: `dt-mobile-card${isRich ? " dt-mobile-card--rich" : ""} ${clsExtra} ${statusCls}${isSelected ? " is-selected" : ""}`.replace(/\s+/g, " ").trim(),
          onClick: (ev) => {
            if (ev.target?.closest?.("[data-media-idx], [data-desc-popover], .dt-desc-popover")) return;
            closeDescPopover();
            const latest = state.get();
            if (latest.selectionMode) {
              state.toggleSelect(k);
              return;
            }
            if (mobileAccordion && toggleAccordion) {
              toggleAccordion();
              return;
            }
            if (mobileTapOpensDetailSheet || !onRowClick) {
              openRowDetailSheet(row);
            } else {
              onRowClick(row, ev);
            }
          },
          onLongPress: () => {
            if (bulkActions.length > 0) {
              state.enterSelectionMode(k);
            } else {
              openRowDetailSheet(row);
            }
          },
        });
        if (mobileAccordion && accEl) {
          toggleAccordion = () => {
            const nextExpanded = !expandedKeys.has(k);
            if (nextExpanded) {
              expandedKeys.add(k);
              buildAccordionContent(accEl, row);
            } else {
              expandedKeys.delete(k);
            }
            accEl.hidden = !nextExpanded;
            cardWrap.classList.toggle("is-expanded", nextExpanded);
            cardWrap.classList.remove("is-flash");
            void cardWrap.offsetWidth;
            cardWrap.classList.add("is-flash");
            rowEl.setAttribute("aria-expanded", nextExpanded ? "true" : "false");
          };
          accEl.addEventListener("click", (ev) => {
            if (ev.target?.closest?.("button, a, input, select, [data-media-idx]")) return;
            if (String(window.getSelection?.() || "").length > 0) return;
            toggleAccordion();
          });
        }
        if (mobileAccordion) rowEl.setAttribute("aria-expanded", isExpanded ? "true" : "false");
        cardWrap.appendChild(rowEl);
        if (accEl) cardWrap.appendChild(accEl);
        if (entry) {
          entry.el.replaceWith(cardWrap);
        }
        entry = { el: cardWrap, row, sig };
        mobileRowCache.set(k, entry);
      } else {
        entry.row = row;
      }
      return entry.el;
    };

    const items = snap.items;
    const nodes = [];
    const mobileRowH = isRich ? MOBILE_RICH_ROW_HEIGHT : MOBILE_ROW_HEIGHT;
    if (items.length > VIRTUAL_THRESHOLD) {
      const viewH = mobileListEl.clientHeight || 640;
      const sTop = mobileListEl.scrollTop || 0;
      const overscan = 6;
      const start = Math.max(0, Math.floor(sTop / mobileRowH) - overscan);
      const end = Math.min(items.length, Math.ceil((sTop + viewH) / mobileRowH) + overscan);
      if (start > 0) {
        const sp = document.createElement("div");
        sp.style.height = `${start * mobileRowH}px`;
        nodes.push(sp);
      }
      for (let i = start; i < end; i += 1) nodes.push(buildCard(items[i], i));
      if (end < items.length) {
        const sp = document.createElement("div");
        sp.style.height = `${(items.length - end) * mobileRowH}px`;
        nodes.push(sp);
      }
    } else {
      for (let i = 0; i < items.length; i += 1) nodes.push(buildCard(items[i], i));
    }
    mobileListEl.replaceChildren(...nodes);

    for (const oldKey of mobileRowCache.keys()) {
      if (!liveKeys.has(oldKey)) mobileRowCache.delete(oldKey);
    }
  }

  function renderFooter(snap) {
    const lang = currentLanguage();
    footerSlot.replaceChildren();

    if (desktopMode) {
      const bar = document.createElement("div");
      bar.className = "dt-footer-bar";
      const startBox = document.createElement("div");
      startBox.className = "dt-footer-start";
      if (paginationMode === "cursor") {
        const wrap = document.createElement("div");
        wrap.className = "dt-cursor-pager";
        const btn = createButton({
          label: snap.loadingMore ? translateText("Loading...", lang) : translateText("Load more", lang),
          variant: "ghost",
          disabled: snap.loadingMore,
          onClick: () => state.loadMore(),
        });
        btn.id = "more";
        btn.hidden = !snap.hasMore;
        btn.classList.add("dt-load-more");
        if (!snap.hasMore) btn.classList.add("hidden");
        wrap.appendChild(btn);
        startBox.appendChild(wrap);
      } else if (paginationMode === "pages" && snap.total > Math.max(1, snap.perPage)) {
        const pEl = document.createElement("div");
        pEl.className = "pager dt-pager";
        pEl.id = "pager";
        pager(pEl, { page: snap.page, per_page: snap.perPage, total: snap.total }, (p) => state.goToPage(p));
        if (pEl.childElementCount > 0) startBox.appendChild(pEl);
      }
      if (startBox.children.length || footerActionsEl) {
        bar.appendChild(startBox);
        if (footerActionsEl) {
          const endBox = document.createElement("div");
          endBox.className = "dt-footer-end";
          endBox.appendChild(footerActionsEl);
          bar.appendChild(endBox);
        }
        footerSlot.appendChild(bar);
      }
      return;
    }

    // Mobile (< 768px): infinite scroll sentinel + accessible 44px "Load more" button
    if (snap.hasMore) {
      const moreWrap = document.createElement("div");
      moreWrap.className = "dt-mobile-more-wrap";
      const loadMoreBtn = createButton({
        label: snap.loadingMore ? translateText("Loading...", lang) : translateText("Load more", lang),
        variant: "ghost",
        block: true,
        disabled: snap.loadingMore,
        onClick: () => state.loadMore(),
      });
      loadMoreBtn.id = "more";
      loadMoreBtn.classList.add("dt-load-more");
      moreWrap.appendChild(loadMoreBtn);
      footerSlot.appendChild(moreWrap);
      mobileScrollSentinel = moreWrap;

      if (typeof IntersectionObserver === "function") {
        intersectionObs?.disconnect();
        intersectionObs = new IntersectionObserver((entries) => {
          if (entries.some((e) => e.isIntersecting)) {
            const cur = state.get();
            if (cur.hasMore && !cur.loading && !cur.loadingMore) {
              state.loadMore();
            }
          }
        }, { rootMargin: "120px" });
        intersectionObs.observe(mobileScrollSentinel);
      }
    } else if (paginationMode === "cursor") {
      // Keep hidden #more button in DOM for walkthrough/script selector compatibility
      const hiddenMore = document.createElement("button");
      hiddenMore.type = "button";
      hiddenMore.id = "more";
      hiddenMore.className = "btn hidden";
      hiddenMore.hidden = true;
      hiddenMore.textContent = translateText("Load more", lang);
      footerSlot.appendChild(hiddenMore);
    }
    if (footerActionsEl) {
      const mFootEnd = document.createElement("div");
      mFootEnd.className = "dt-footer-end";
      mFootEnd.style.cssText = "padding-top:8px;display:flex;justify-content:flex-end;";
      mFootEnd.appendChild(footerActionsEl);
      footerSlot.appendChild(mFootEnd);
    }
  }

  function renderError(snap) {
    errorSlot.replaceChildren();
    if (!snap.error) return;
    errorSlot.appendChild(createErrorState({
      message: snap.error,
      onRetry: () => state.retry(),
    }));
  }

  const onDocDescClose = (ev) => {
    if (!root.querySelector(".is-desc-open")) return;
    if (ev.type === "keydown" && ev.key === "Escape") {
      closeDescPopover();
      return;
    }
    if (ev.type === "click" && !ev.target?.closest?.(".dt-rich-desc-wrap")) {
      closeDescPopover();
    }
  };
  document.addEventListener("click", onDocDescClose);
  document.addEventListener("keydown", onDocDescClose);

  function renderAll(snap = state.get()) {
    if (searchCtrl && searchCtrl.input.value !== snap.query) {
      searchCtrl.setValue(snap.query);
    }
    parkFiltersHost();
    syncChips();
    syncFilterDot();
    syncDensityToggle();
    renderColumnMenu(snap);
    topToolbar.hidden = !searchable && !headerActionsEl && (!showColumnToggle || !desktopMode) && filterBtn.hidden && !densityGroup;
    renderBulkBars(snap);
    renderError(snap);
    if (desktopMode) {
      renderDesktopTable(snap);
    } else {
      renderMobileList(snap);
    }
    renderFooter(snap);
  }

  const unsubState = state.subscribe((snap) => renderAll(snap));
  const unsubVp = onTableViewportChange((nowDesktop) => {
    const prevScroll = activeScrollContainer()?.scrollTop ?? state.getScrollTop();
    state.setScrollTop(prevScroll);
    if (filtersOpen || dropdownCloseTimer !== null) {
      toggleFilterDropdown(false, { immediate: true });
    }
    closeDescPopover();
    desktopMode = nowDesktop;
    intersectionObs?.disconnect();
    renderAll(state.get());
    const targetTop = state.getScrollTop();
    requestAnimationFrame(() => {
      const nextScrollEl = activeScrollContainer();
      if (nextScrollEl) nextScrollEl.scrollTop = targetTop;
    });
  });

  // Initial render
  renderAll(state.get());

  return {
    el: root,
    state,
    refresh: () => renderAll(state.get()),
    isDesktop: () => desktopMode,
    openDetailSheet: openRowDetailSheet,
    getRowByKey: (k) => (desktopRowCache.get(String(k))?.row || mobileRowCache.get(String(k))?.row || null),
    destroy() {
      clearTimeout(dropdownCloseTimer);
      dropdownCloseTimer = null;
      filtersOpen = false;
      document.removeEventListener("click", onDocDescClose);
      document.removeEventListener("keydown", onDocDescClose);
      if (onColsOutsideClick) document.removeEventListener("click", onColsOutsideClick);
      if (onColsKeydown) document.removeEventListener("keydown", onColsKeydown);
      if (onColsViewportMove) {
        window.removeEventListener("resize", onColsViewportMove);
        window.removeEventListener("scroll", onColsViewportMove, true);
      }
      intersectionObs?.disconnect();
      unsubState();
      unsubVp();
      offlineBanner?.destroy?.();
    },
  };
}
