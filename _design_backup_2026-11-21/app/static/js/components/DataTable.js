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
 *   Filters & Sort open inside a BottomSheet; supports infinite scroll + "Load more".
 * - Shared Skeleton / EmptyState / ErrorState matching the active renderer, keyed DOM
 *   updates, content-visibility: auto, and windowed virtualization above ~500 rows.
 */
import { createButton, createIconButton } from "./Button.js";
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
import { esc, pager, drawer } from "../api.js";
import { currentLanguage, translateText, t } from "../i18n.js";
import { renderLinkPill, renderMultilinePills, renderDescriptionBox, safeHttpUrl } from "../ui.js";

const VIRTUAL_THRESHOLD = 500;
const DESKTOP_ROW_HEIGHT = 44;
const MOBILE_ROW_HEIGHT = 76;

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
  } else {
    container.textContent = normalized.text || (numeric ? "" : "");
  }
}

export function createDataTable({
  state,
  columns = [],
  rowKey = defaultRowKey,
  rowClass = null,
  rowAttrs = null,
  ariaLabel = "Data table",
  searchable = true,
  searchInputId = "q",
  searchPlaceholder = "Search",
  headerActionsEl = null,
  footerActionsEl = null,
  filtersHostEl = null, // optional external mountFilters host
  onFiltersChanged = null,
  externalFilterCount = null, // () => number
  onResetFilters = null,
  columnToggle = null, // defaults to columns.length >= 8
  paginationMode = "pages", // "pages" | "cursor" | "none"
  bulkActions = [], // [{ key, label, icon?, variant?, hidden?(rows), onClick(rows, state) }]
  rowActions = null, // (row) => [{ label, icon?, variant?, danger?, hidden?, onClick(row, closeSheet) }]
  onRowClick = null, // optional desktop click handler; if null opens detail BottomSheet on both mobile & desktop
  onRowContextMenu = null,
  onMediaClick = null, // optional (idx, row, ev)
  mobileTapOpensDetailSheet = true,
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
  const colMap = new Map(columns.map((c) => [c.key, c]));

  const root = document.createElement("div");
  root.className = `dt-root ${embedded ? "dt-embedded" : "card"} ${className}`.trim();

  // --- Shared Top Toolbar (adapts between >=768px desktop toolbar and <768px compact search + filter sheet trigger) ---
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

  // Unified Filter trigger (Desktop popup drawer + Mobile BottomSheet)
  const filterBtn = document.createElement("button");
  filterBtn.type = "button";
  filterBtn.className = "dt-filter-trigger";
  filterBtn.setAttribute("aria-label", translateText("Filters", currentLanguage()));
  filterBtn.appendChild(createIcon("filter", { className: "m-icon" }));
  const filterBtnLabel = document.createElement("span");
  filterBtnLabel.className = "dt-filter-btn-label";
  filterBtnLabel.textContent = translateText("Filters", currentLanguage());
  const filterBadgeDot = document.createElement("span");
  filterBadgeDot.className = "m-filter-count-dot";
  filterBadgeDot.hidden = true;
  filterBtn.append(filterBtnLabel, filterBadgeDot);
  filterBtn.addEventListener("click", () => {
    if (desktopMode) openDesktopFilterDrawer();
    else openFilterSortSheet();
  });
  leftTools.appendChild(filterBtn);

  // Desktop Column-Visibility Dropdown (>= 768px when 8+ columns)
  let colsDetails = null;
  if (showColumnToggle) {
    colsDetails = document.createElement("details");
    colsDetails.className = "cols dt-cols";
    const sum = document.createElement("summary");
    sum.textContent = translateText("Columns", currentLanguage());
    const menu = document.createElement("div");
    menu.className = "menu";
    colsDetails.append(sum, menu);
    colsDetails.addEventListener("change", () => {
      const checked = [...menu.querySelectorAll("input[type='checkbox']:checked")].map((cb) => cb.dataset.col);
      if (!checked.length) {
        // Keep at least one column checked
        const first = menu.querySelector("input[type='checkbox']");
        if (first) {
          first.checked = true;
          checked.push(first.dataset.col);
        }
      }
      state.setVisibleCols(checked);
    });
    leftTools.appendChild(colsDetails);
  }

  topToolbar.appendChild(leftTools);
  if (headerActionsEl) {
    headerActionsEl.classList.add("dt-toolbar-actions");
    topToolbar.appendChild(headerActionsEl);
  }

  // Hidden filter host bin (never shown inline above the table) + removable active chips bar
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
  root.append(topToolbar, hiddenFiltersBin, chipsBar, desktopBulkBar, offlineBanner.el, errorSlot, bodyHost, footerSlot, mobileBulkBar);

  let filterSheet = null;
  let filterDrawer = null;
  const parkFiltersHost = () => {
    if (!filtersHostEl) return;
    if (filterDrawer || filterSheet?.isOpen?.()) return;
    filtersHostEl.style.display = "none";
    filtersHostEl.classList.remove("m-filters-in-sheet", "dt-filters-in-drawer");
    if (filtersHostEl.parentNode !== hiddenFiltersBin) {
      hiddenFiltersBin.appendChild(filtersHostEl);
    }
  };
  if (filtersHostEl) {
    parkFiltersHost();
    filtersHostEl.addEventListener("mm:filters-updated", () => {
      syncChips();
      syncFilterDot();
    });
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

  function syncFilterDot() {
    const snap = state.get();
    const extCount = typeof externalFilterCount === "function" ? externalFilterCount() : Object.values(snap.filters).filter((v) => v !== "" && v != null).length;
    const sortCount = snap.sorts.length;
    const totalCount = extCount + (desktopMode ? 0 : sortCount);
    const hasSortCols = columns.some((c) => c.sortable);
    filterBtn.hidden = desktopMode ? !filtersHostEl : (!filtersHostEl && !hasSortCols);
    filterBtn.classList.toggle("is-active", totalCount > 0);
    filterBadgeDot.textContent = totalCount > 0 ? String(totalCount) : "";
    filterBadgeDot.hidden = totalCount === 0;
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
      if (col.hideable === false) {
        cb.disabled = true;
        cb.checked = true;
      }
      const span = document.createElement("span");
      span.textContent = translateText(col.label, lang);
      lbl.append(cb, span);
      menu.appendChild(lbl);
    });
  }

  function openDesktopFilterDrawer() {
    if (!filtersHostEl) return;
    if (filterDrawer) {
      filterDrawer.close();
      return;
    }
    const lang = currentLanguage();
    const d = drawer({
      title: translateText("Filters", lang),
      wide: true,
      body: "",
      footer: `<button class="btn" type="button" id="dt-drawer-reset">${esc(translateText("Clear filters", lang))}</button><button class="btn primary" type="button" id="dt-drawer-done">${esc(translateText("Apply filters", lang))}</button>`,
    });
    filterDrawer = d;
    filtersHostEl.style.display = "block";
    filtersHostEl.classList.add("dt-filters-in-drawer");
    d.body.appendChild(filtersHostEl);
    d.footer?.querySelector("#dt-drawer-reset")?.addEventListener("click", () => {
      filtersHostEl.querySelector("[data-reset]")?.click();
      state.resetAll({ onExternalReset: onResetFilters });
    });
    d.footer?.querySelector("#dt-drawer-done")?.addEventListener("click", () => {
      onFiltersChanged?.();
      d.close();
    });
    d.el.addEventListener("mm:drawer-close", () => {
      filterDrawer = null;
      parkFiltersHost();
      syncChips();
      syncFilterDot();
    }, { once: true });
  }

  function openFilterSortSheet() {
    const lang = currentLanguage();
    const content = document.createElement("div");
    content.className = "dt-filter-sheet-body";

    const sortableCols = columns.filter((c) => c.sortable);
    if (sortableCols.length) {
      const sortTitle = document.createElement("h3");
      sortTitle.className = "dt-sheet-section-title";
      sortTitle.textContent = translateText("Sort by", lang);
      content.appendChild(sortTitle);

      const sortList = document.createElement("div");
      sortList.className = "dt-sort-options";
      const renderSortRows = () => {
        sortList.replaceChildren();
        const curSorts = state.get().sorts;
        sortableCols.forEach((col) => {
          const active = curSorts.find((s) => s.col === col.key);
          const dirLabel = active
            ? translateText(active.dir === "asc" ? "Ascending" : "Descending", lang)
            : "";
          sortList.appendChild(createListRow({
            leading: createIcon(active ? (active.dir === "asc" ? "arrowUp" : "arrowDown") : "arrowsUpDown"),
            title: translateText(col.label, lang),
            subtitle: dirLabel,
            ariaCurrent: active ? "true" : "",
            variant: "settings",
            onClick: () => {
              state.toggleSort(col.key);
              renderSortRows();
            },
          }));
        });
      };
      renderSortRows();
      content.appendChild(sortList);
    }

    if (filtersHostEl) {
      const filtTitle = document.createElement("h3");
      filtTitle.className = "dt-sheet-section-title";
      filtTitle.textContent = translateText("Filters", lang);
      content.appendChild(filtTitle);
      filtersHostEl.style.display = "block";
      filtersHostEl.classList.add("m-filters-in-sheet");
      content.appendChild(filtersHostEl);
    }

    const footerActions = document.createElement("div");
    footerActions.style.cssText = "display:flex;gap:8px;";
    const resetBtn = createButton({
      label: translateText("Reset all", lang),
      variant: "ghost",
      onClick: () => {
        filtersHostEl?.querySelector("[data-reset]")?.click();
        state.resetAll({ onExternalReset: onResetFilters });
        sheet.close();
      },
    });
    const doneBtn = createButton({
      label: translateText("Done", lang),
      variant: "primary",
      className: "grow",
      onClick: () => {
        onFiltersChanged?.();
        sheet.close();
      },
    });
    footerActions.append(resetBtn, doneBtn);

    const sheet = createBottomSheet({
      title: translateText("Filters & Sort", lang),
      content,
      footer: footerActions,
      returnFocusTo: filterBtn,
      onClose: () => {
        filterSheet = null;
        parkFiltersHost();
        syncChips();
        syncFilterDot();
      },
    });
    filterSheet = sheet;
    sheet.open();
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
        if (!th) return;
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
        ev.preventDefault();
        if (ev.dataTransfer) ev.dataTransfer.dropEffect = "move";
        const rect = th.getBoundingClientRect();
        const mid = rect.left + rect.width / 2;
        const rtlDir = getComputedStyle(th).direction === "rtl";
        const pos = (rtlDir ? ev.clientX > mid : ev.clientX < mid) ? "before" : "after";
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
        if (ev.target?.closest?.("button, a, input, select")) return;
        const tr = ev.target?.closest?.("tr[data-dt-key]");
        if (!tr) return;
        const entry = desktopRowCache.get(tr.dataset.dtKey);
        if (!entry) return;
        if (onRowClick) onRowClick(entry.row, ev);
        else openRowDetailSheet(entry.row);
      });

      desktopTableWrap.addEventListener("keydown", (ev) => {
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
          onRowContextMenu(ev, entry?.row || null);
        });
      }
    }

    if (bodyHost.firstChild !== desktopTableWrap) {
      bodyHost.replaceChildren(desktopTableWrap);
    }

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

    visibleCols.forEach((col) => {
      const th = document.createElement("th");
      th.setAttribute("scope", "col");
      th.draggable = true;
      th.dataset.colKey = col.key;
      th.title = translateText("Drag to reorder columns", lang);
      if (col.numeric || col.align === "right") th.classList.add("num");
      if (col.media) th.classList.add("col-media");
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
    const buildTr = (row) => {
      const k = String(rowKey(row));
      liveKeys.add(k);
      const isSelected = snap.selectedKeys.has(k);
      const colSig = visibleCols.map((c) => {
        const res = normalizeCellResult(c, row, { mobile: false, detail: false });
        return `${c.key}:${res.text || res.html || ""}`;
      }).join("|");
      const clsExtra = typeof rowClass === "function" ? rowClass(row) : "clickable";
      const attrs = typeof rowAttrs === "function" ? (rowAttrs(row) || {}) : {};
      const sig = `${lang}|${isSelected ? 1 : 0}|${hasBulk ? 1 : 0}|${clsExtra}|${colSig}|${JSON.stringify(attrs)}`;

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
        tr.className = `dt-tr ${clsExtra}${isSelected ? " is-selected" : ""}`.trim();
        tr.setAttribute("tabindex", "0");
        tr.dataset.dtKey = k;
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

        visibleCols.forEach((col) => {
          const td = document.createElement("td");
          buildDesktopCellAttrs(col, td);
          const norm = normalizeCellResult(col, row, { mobile: false, detail: false });
          appendCellContent(td, norm, { allowEllipsisWrap: !col.media, numeric: col.numeric, media: col.media });
          tr.appendChild(td);
        });
      }
      return entry.tr;
    };

    lastDesktopBuildTr = buildTr;
    lastDesktopColSpan = visibleCols.length + (hasBulk ? 1 : 0);

    if (snap.items.length > VIRTUAL_THRESHOLD) {
      updateDesktopVirtualSlice(snap.items, buildTr, lastDesktopColSpan);
    } else {
      for (const r of snap.items) rowNodes.push(buildTr(r));
      desktopTbody.replaceChildren(...rowNodes);
    }

    for (const oldKey of desktopRowCache.keys()) {
      if (!liveKeys.has(oldKey)) desktopRowCache.delete(oldKey);
    }
  }

  function updateDesktopVirtualSlice(itemsArg = state.get().items, buildTrFn = null, colSpan = 1) {
    if (!desktopTbody || !desktopTableWrap) return;
    if (!buildTrFn) return;
    const total = itemsArg.length;
    const viewH = desktopTableWrap.clientHeight || 600;
    const sTop = desktopTableWrap.scrollTop || 0;
    const overscan = 8;
    const startIdx = Math.max(0, Math.floor(sTop / DESKTOP_ROW_HEIGHT) - overscan);
    const endIdx = Math.min(total, Math.ceil((sTop + viewH) / DESKTOP_ROW_HEIGHT) + overscan);
    const topH = startIdx * DESKTOP_ROW_HEIGHT;
    const botH = Math.max(0, (total - endIdx) * DESKTOP_ROW_HEIGHT);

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
      nodes.push(buildTrFn(itemsArg[i]));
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
    const p1Cols = columns.filter((c) => c.primary || c.priority === 1);
    const p2Cols = columns.filter((c) => !c.primary && c.priority === 2);
    // Notice priority-3 columns are NEVER rendered in cards; only inside Detail BottomSheet

    const liveKeys = new Set();
    const buildCard = (row) => {
      const k = String(rowKey(row));
      liveKeys.add(k);
      const isSelected = snap.selectedKeys.has(k);
      const selMode = snap.selectionMode;

      const titleParts = p1Cols.map((c) => normalizeCellResult({ ...c, render: c.mobileRender || c.render }, row, { mobile: true, detail: false }).text).filter(Boolean);
      const titleText = titleParts.join(" · ") || k;

      const badgeCols = p2Cols.filter((c) => c.mobileBadge);
      const subTextCols = p2Cols.filter((c) => !c.mobileBadge);
      const subParts = subTextCols.map((c) => {
        const res = normalizeCellResult({ ...c, render: c.mobileRender || c.render }, row, { mobile: true, detail: false });
        return res.text;
      }).filter(Boolean);

      const thumbItems = !selMode && typeof mobileThumbnail === "function" ? (mobileThumbnail(row) || []) : null;
      const firstImgIdx = thumbItems ? thumbItems.findIndex((m) => m.kind === "image") : -1;
      const previewIdx = firstImgIdx >= 0 ? firstImgIdx : 0;
      const primaryThumb = thumbItems && thumbItems.length ? thumbItems[previewIdx] : null;
      const thumbSig = thumbItems ? `${thumbItems.length}:${primaryThumb?.kind || ""}:${primaryThumb?.src || ""}` : "";

      const badgeSigs = badgeCols.map((c) => normalizeCellResult(c, row, { mobile: true, detail: false }).text).join(",");
      const clsExtra = typeof rowClass === "function" ? rowClass(row) : "";
      const attrs = typeof rowAttrs === "function" ? (rowAttrs(row) || {}) : {};
      const sig = `${lang}|${isSelected ? 1 : 0}|${selMode ? 1 : 0}|${clsExtra}|${titleText}|${subParts.join("|")}|${badgeSigs}|${thumbSig}`;

      let entry = mobileRowCache.get(k);
      if (!entry || entry.sig !== sig) {
        const subtitleBlock = document.createElement("span");
        subtitleBlock.className = "dt-card-sub-block";
        if (subParts.length) {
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
          if (!bRes.text && bRes.kind !== "node" && bRes.kind !== "badge") return;
          if (bRes.kind === "badge") {
            badgeRow.appendChild(createStatusPill({
              label: bRes.label,
              variant: bRes.variant,
              className: bRes.badgeClass || "",
            }));
          } else if (bRes.kind === "node") {
            badgeRow.appendChild(bRes.node);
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
        } else if (typeof mobileThumbnail === "function") {
          if (primaryThumb && primaryThumb.src) {
            const thumbBtn = document.createElement("button");
            thumbBtn.type = "button";
            thumbBtn.className = `dt-card-thumb${primaryThumb.kind === "video" ? " is-video" : ""}`;
            thumbBtn.dataset.mediaIdx = String(previewIdx);
            thumbBtn.setAttribute("aria-label", translateText(`Open ${primaryThumb.name || titleText}`, lang));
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
              thumbBtn.append(vid, playBadge);
            } else {
              const img = document.createElement("img");
              img.loading = "lazy";
              img.decoding = "async";
              img.src = primaryThumb.src;
              img.alt = primaryThumb.name || titleText;
              thumbBtn.appendChild(img);
            }
            if (thumbItems.length > 1) {
              const countTag = document.createElement("span");
              countTag.className = "dt-card-thumb-more";
              countTag.setAttribute("aria-hidden", "true");
              countTag.textContent = `+${thumbItems.length - 1}`;
              thumbBtn.appendChild(countTag);
            }
            leadingNode = thumbBtn;
          } else {
            const emptyThumb = document.createElement("span");
            emptyThumb.className = "dt-card-thumb is-empty";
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

        const rowEl = createListRow({
          leading: leadingNode,
          title: titleText,
          subtitleNode: subtitleBlock,
          trailing: trailingNode,
          ariaCurrent: isSelected ? "true" : "",
          className: `dt-mobile-card ${clsExtra}${isSelected ? " is-selected" : ""}`.trim(),
          onClick: (ev) => {
            if (ev.target?.closest?.("[data-media-idx]")) return;
            const latest = state.get();
            if (latest.selectionMode) {
              state.toggleSelect(k);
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
        rowEl.setAttribute("role", "listitem");
        rowEl.dataset.dtKey = k;
        Object.entries(attrs).forEach(([ak, av]) => {
          if (av != null) rowEl.setAttribute(ak, String(av));
        });
        if (entry) {
          entry.el.replaceWith(rowEl);
        }
        entry = { el: rowEl, row, sig };
        mobileRowCache.set(k, entry);
      } else {
        entry.row = row;
      }
      return entry.el;
    };

    const items = snap.items;
    const nodes = [];
    if (items.length > VIRTUAL_THRESHOLD) {
      const viewH = mobileListEl.clientHeight || 640;
      const sTop = mobileListEl.scrollTop || 0;
      const overscan = 6;
      const start = Math.max(0, Math.floor(sTop / MOBILE_ROW_HEIGHT) - overscan);
      const end = Math.min(items.length, Math.ceil((sTop + viewH) / MOBILE_ROW_HEIGHT) + overscan);
      if (start > 0) {
        const sp = document.createElement("div");
        sp.style.height = `${start * MOBILE_ROW_HEIGHT}px`;
        nodes.push(sp);
      }
      for (let i = start; i < end; i += 1) nodes.push(buildCard(items[i]));
      if (end < items.length) {
        const sp = document.createElement("div");
        sp.style.height = `${(items.length - end) * MOBILE_ROW_HEIGHT}px`;
        nodes.push(sp);
      }
    } else {
      for (const r of items) nodes.push(buildCard(r));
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
      } else if (paginationMode === "pages" && snap.total > 0) {
        const pEl = document.createElement("div");
        pEl.className = "pager dt-pager";
        pEl.id = "pager";
        pager(pEl, { page: snap.page, per_page: snap.perPage, total: snap.total }, (p) => state.goToPage(p));
        startBox.appendChild(pEl);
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

  function renderAll(snap = state.get()) {
    if (searchCtrl && searchCtrl.input.value !== snap.query) {
      searchCtrl.setValue(snap.query);
    }
    parkFiltersHost();
    syncChips();
    syncFilterDot();
    renderColumnMenu(snap);
    topToolbar.hidden = !searchable && !headerActionsEl && (!showColumnToggle || !desktopMode) && filterBtn.hidden;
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
      intersectionObs?.disconnect();
      unsubState();
      unsubVp();
      filterDrawer?.close?.();
      filterSheet?.destroy?.();
      offlineBanner?.destroy?.();
    },
  };
}
