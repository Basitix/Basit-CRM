/**
 * DataTableState: Shared state manager for DataTable search, filters, sorting,
 * pagination (desktop page navigation + mobile infinite/load-more cursor/page),
 * column visibility persistence, bulk selection, scroll preservation, and
 * async request cancellation (preserving cached items on error).
 */
import { debounce, savedColumns, saveColumns } from "../api.js";

export function defaultRowKey(row) {
  if (!row || typeof row !== "object") return String(row ?? "");
  return String(row.id ?? row.code ?? row.key ?? "");
}

function defaultCompare(a, b, dir = "asc") {
  const mul = dir === "desc" ? -1 : 1;
  if (a == null && b == null) return 0;
  if (a == null) return 1;
  if (b == null) return -1;
  if (typeof a === "number" && typeof b === "number") return (a - b) * mul;
  const na = Number(a);
  const nb = Number(b);
  if (a !== "" && b !== "" && !Number.isNaN(na) && !Number.isNaN(nb)) {
    return (na - nb) * mul;
  }
  return String(a).localeCompare(String(b), undefined, { numeric: true, sensitivity: "base" }) * mul;
}

export function createDataTableState({
  columns = [],
  rowKey = defaultRowKey,
  storageKey = "",
  defaultVisibleCols = null,
  initialQuery = "",
  initialFilters = {},
  initialSorts = [],
  multiSort = false,
  pageSize = 25,
  initialPage = 1,
  searchDebounceMs = 250,
  fetchData = null, // async ({ query, filters, sorts, page, perPage, cursor, append }) => { items, total, page?, perPage?, hasMore?, nextCursor? }
  staticRows = null, // optional static array when no async fetchData
} = {}) {
  const allColKeys = columns.map((c) => c.key);
  const pinnedFirstKeys = columns.filter((c) => c.pinnedFirst === true).map((c) => c.key);
  const pinnedFirstSet = new Set(pinnedFirstKeys);
  const lockedColKeys = columns.filter((c) => c.hideable === false || c.pinnedFirst === true).map((c) => c.key);
  const nonReorderableKeys = new Set(columns.filter((c) => c.reorderable === false || c.pinnedFirst === true).map((c) => c.key));
  const ensureLockedCols = (cols) => {
    const out = [...pinnedFirstKeys];
    const set = new Set(out);
    for (const k of cols || []) {
      if (allColKeys.includes(k) && !set.has(k)) {
        out.push(k);
        set.add(k);
      }
    }
    for (const k of lockedColKeys) {
      if (!set.has(k)) {
        out.push(k);
        set.add(k);
      }
    }
    return out;
  };
  const baseDefaults = ensureLockedCols(defaultVisibleCols || columns.filter((c) => c.defaultVisible !== false).map((c) => c.key));
  let visibleCols = ensureLockedCols(storageKey ? savedColumns(storageKey, allColKeys, baseDefaults) : [...baseDefaults]);
  if (!visibleCols.length && allColKeys.length) visibleCols = [allColKeys[0]];

  let query = String(initialQuery || "");
  let filters = { ...initialFilters };
  let sorts = Array.isArray(initialSorts) ? initialSorts.map((s) => ({ ...s })) : [];
  let page = Math.max(1, Number(initialPage) || 1);
  let perPage = pageSize;
  let total = Array.isArray(staticRows) ? staticRows.length : 0;
  let hasMore = false;
  let cursor = null;
  let rawStaticRows = Array.isArray(staticRows) ? [...staticRows] : [];
  let items = [];
  let loading = Boolean(fetchData);
  let loadingMore = false;
  let error = null;
  const selectedKeys = new Set();
  let selectionMode = false;
  let scrollTop = 0;
  let sequence = 0;

  const listeners = new Set();

  function emit() {
    const snap = snapshot();
    listeners.forEach((fn) => {
      try { fn(snap); } catch { /* listener isolated */ }
    });
  }

  function filterAndSortClient(sourceRows) {
    const colMap = new Map(columns.map((c) => [c.key, c]));
    let out = [...sourceRows];

    const q = query.trim().toLocaleLowerCase();
    if (q) {
      out = out.filter((r) => columns.some((col) => {
        const raw = col.sortValue ? col.sortValue(r) : r?.[col.key];
        return raw != null && String(raw).toLocaleLowerCase().includes(q);
      }));
    }

    for (const [fk, fv] of Object.entries(filters)) {
      if (fv === "" || fv == null) continue;
      const col = colMap.get(fk);
      out = out.filter((r) => {
        const val = col?.filterValue ? col.filterValue(r) : r?.[fk];
        if (typeof fv === "function") return fv(val, r);
        return String(val ?? "") === String(fv);
      });
    }

    if (sorts.length) {
      out.sort((ra, rb) => {
        for (const s of sorts) {
          const col = colMap.get(s.col);
          const va = col?.sortValue ? col.sortValue(ra) : ra?.[s.col];
          const vb = col?.sortValue ? col.sortValue(rb) : rb?.[s.col];
          const cmp = defaultCompare(va, vb, s.dir);
          if (cmp !== 0) return cmp;
        }
        return 0;
      });
    }
    return out;
  }

  async function runFetch({ append = false, targetPage = null, keepPreviousOnLoad = true } = {}) {
    if (!fetchData) {
      const processed = filterAndSortClient(rawStaticRows);
      total = processed.length;
      if (targetPage != null) page = Math.max(1, targetPage);
      const start = append ? 0 : (page - 1) * perPage;
      const end = append ? Math.min(total, page * perPage) : Math.min(total, start + perPage);
      items = processed.slice(append ? 0 : start, end);
      hasMore = end < total;
      loading = false;
      loadingMore = false;
      error = null;
      emit();
      return;
    }

    const seq = ++sequence;
    if (targetPage != null) page = Math.max(1, targetPage);
    if (append) {
      loadingMore = true;
    } else {
      loading = keepPreviousOnLoad ? items.length === 0 : true;
      if (!keepPreviousOnLoad) items = [];
    }
    error = null;
    emit();

    try {
      const result = await fetchData({
        query,
        filters: { ...filters },
        sorts: sorts.map((s) => ({ ...s })),
        page,
        perPage,
        cursor: append ? cursor : null,
        append,
      });
      if (seq !== sequence) return;
      const nextItems = Array.isArray(result?.items) ? result.items : [];
      if (append) {
        const seen = new Set(items.map((r) => String(rowKey(r))));
        const merged = [...items];
        nextItems.forEach((r) => {
          const k = String(rowKey(r));
          if (!seen.has(k)) {
            seen.add(k);
            merged.push(r);
          }
        });
        items = merged;
      } else {
        items = nextItems;
      }
      total = Number.isFinite(Number(result?.total)) ? Number(result.total) : items.length;
      if (Number.isFinite(Number(result?.page))) page = Number(result.page);
      if (Number.isFinite(Number(result?.perPage ?? result?.per_page))) {
        perPage = Number(result.perPage ?? result.per_page);
      }
      if ("nextCursor" in (result || {}) || "next_before" in (result || {})) {
        cursor = result.nextCursor ?? result.next_before ?? null;
        hasMore = Boolean(cursor);
      } else if (typeof result?.hasMore === "boolean") {
        hasMore = result.hasMore;
      } else if (typeof result?.has_more === "boolean") {
        hasMore = result.has_more;
      } else {
        hasMore = page * perPage < total;
      }
      loading = false;
      loadingMore = false;
      error = null;
      emit();
    } catch (err) {
      if (seq !== sequence) return;
      loading = false;
      loadingMore = false;
      error = err?.message || "Could not load data.";
      emit();
    }
  }

  const debouncedQueryFetch = debounce(() => {
    page = 1;
    cursor = null;
    runFetch({ append: false, keepPreviousOnLoad: items.length > 0 });
  }, searchDebounceMs);

  function snapshot() {
    return {
      query,
      filters: { ...filters },
      sorts: sorts.map((s) => ({ ...s })),
      page,
      perPage,
      total,
      hasMore,
      cursor,
      items,
      loading,
      loadingMore,
      error,
      visibleCols: [...visibleCols],
      selectedKeys: new Set(selectedKeys),
      selectionMode: selectionMode || selectedKeys.size > 0,
      scrollTop,
    };
  }

  // Initialize static rows immediately if supplied
  if (!fetchData && Array.isArray(staticRows)) {
    const processed = filterAndSortClient(rawStaticRows);
    total = processed.length;
    items = processed.slice(0, perPage);
    hasMore = items.length < total;
  }

  return {
    get: snapshot,
    subscribe(fn) {
      listeners.add(fn);
      return () => listeners.delete(fn);
    },
    load(opts = {}) {
      return runFetch({ append: false, targetPage: 1, ...opts });
    },
    reload(opts = {}) {
      return runFetch({ append: false, targetPage: page, keepPreviousOnLoad: true, ...opts });
    },
    retry() {
      return runFetch({ append: false, targetPage: page, keepPreviousOnLoad: true });
    },
    setStaticRows(nextRows = []) {
      rawStaticRows = Array.isArray(nextRows) ? [...nextRows] : [];
      return runFetch({ append: false, targetPage: 1 });
    },
    setQuery(nextQ, { immediate = false } = {}) {
      query = String(nextQ ?? "");
      if (immediate) {
        debouncedQueryFetch.cancel?.();
        page = 1;
        cursor = null;
        emit();
        return runFetch({ append: false, keepPreviousOnLoad: true });
      }
      emit();
      debouncedQueryFetch();
    },
    setFilter(key, val) {
      if (val === "" || val == null) delete filters[key];
      else filters[key] = val;
      page = 1;
      cursor = null;
      return runFetch({ append: false, keepPreviousOnLoad: true });
    },
    setFilters(next = {}) {
      filters = { ...next };
      page = 1;
      cursor = null;
      return runFetch({ append: false, keepPreviousOnLoad: true });
    },
    syncFromUrl({ query: nextQ = "", sorts: nextSorts = [], page: nextPage = 1 } = {}) {
      query = String(nextQ ?? "");
      sorts = Array.isArray(nextSorts) ? nextSorts.map((s) => ({ ...s })) : [];
      page = Math.max(1, Number(nextPage) || 1);
      cursor = null;
      debouncedQueryFetch.cancel?.();
      emit();
      return runFetch({ append: false, targetPage: page, keepPreviousOnLoad: true });
    },
    resetAll({ onExternalReset } = {}) {
      query = "";
      filters = {};
      sorts = [];
      page = 1;
      cursor = null;
      debouncedQueryFetch.cancel?.();
      onExternalReset?.();
      return runFetch({ append: false, keepPreviousOnLoad: false });
    },
    toggleSort(colKey) {
      const idx = sorts.findIndex((s) => s.col === colKey);
      if (!multiSort) {
        if (idx === -1) sorts = [{ col: colKey, dir: "asc" }];
        else if (sorts[idx].dir === "asc") sorts = [{ col: colKey, dir: "desc" }];
        else sorts = [];
      } else {
        if (idx === -1) sorts.push({ col: colKey, dir: "asc" });
        else if (sorts[idx].dir === "asc") sorts[idx] = { col: colKey, dir: "desc" };
        else sorts.splice(idx, 1);
      }
      page = 1;
      cursor = null;
      return runFetch({ append: false, keepPreviousOnLoad: true });
    },
    setSort(colKey, dir = "asc") {
      sorts = colKey ? [{ col: colKey, dir }] : [];
      page = 1;
      cursor = null;
      return runFetch({ append: false, keepPreviousOnLoad: true });
    },
    clearSort() {
      sorts = [];
      page = 1;
      cursor = null;
      return runFetch({ append: false, keepPreviousOnLoad: true });
    },
    goToPage(nextPage) {
      page = Math.max(1, Number(nextPage) || 1);
      return runFetch({ append: false, targetPage: page, keepPreviousOnLoad: true });
    },
    loadMore() {
      if (loading || loadingMore || !hasMore) return Promise.resolve();
      page += 1;
      return runFetch({ append: true, targetPage: page });
    },
    getDefaultCols: () => [...baseDefaults],
    setVisibleCols(keys) {
      const nextSet = new Set((keys || []).filter((k) => allColKeys.includes(k)));
      for (const k of lockedColKeys) nextSet.add(k);
      const kept = visibleCols.filter((k) => nextSet.has(k));
      const added = [...nextSet].filter((k) => allColKeys.includes(k) && !visibleCols.includes(k));
      const next = ensureLockedCols([...kept, ...added]);
      visibleCols = next.length ? next : allColKeys.slice(0, 1);
      // Drop sorts for hidden columns on desktop
      sorts = sorts.filter((s) => visibleCols.includes(s.col));
      if (storageKey) saveColumns(storageKey, visibleCols);
      emit();
    },
    reorderCols(fromKey, toKey, position = "before") {
      if (!fromKey || !toKey || fromKey === toKey) return;
      if (nonReorderableKeys.has(fromKey)) return;
      if (pinnedFirstSet.has(toKey) && position === "before") return;
      const fromIdx = visibleCols.indexOf(fromKey);
      if (fromIdx === -1 || !visibleCols.includes(toKey)) return;
      const next = [...visibleCols];
      const [moved] = next.splice(fromIdx, 1);
      const targetIdx = next.indexOf(toKey);
      if (targetIdx === -1) return;
      next.splice(position === "after" ? targetIdx + 1 : targetIdx, 0, moved);
      visibleCols = ensureLockedCols(next);
      if (storageKey) saveColumns(storageKey, visibleCols);
      emit();
    },
    toggleSelect(key) {
      const k = String(key);
      if (selectedKeys.has(k)) selectedKeys.delete(k);
      else selectedKeys.add(k);
      if (!selectedKeys.size) selectionMode = false;
      emit();
    },
    setRowSelected(key, selected) {
      const k = String(key);
      if (selected) selectedKeys.add(k);
      else selectedKeys.delete(k);
      if (!selectedKeys.size) selectionMode = false;
      emit();
    },
    enterSelectionMode(initialKey = null) {
      selectionMode = true;
      if (initialKey != null) selectedKeys.add(String(initialKey));
      emit();
    },
    exitSelectionMode() {
      selectionMode = false;
      selectedKeys.clear();
      emit();
    },
    selectAll(rows = items) {
      selectionMode = true;
      rows.forEach((r) => selectedKeys.add(String(rowKey(r))));
      emit();
    },
    clearSelection() {
      selectionMode = false;
      selectedKeys.clear();
      emit();
    },
    getSelectedRows() {
      return items.filter((r) => selectedKeys.has(String(rowKey(r))));
    },
    setScrollTop(top) {
      scrollTop = Math.max(0, Number(top) || 0);
    },
    getScrollTop: () => scrollTop,
    destroy() {
      debouncedQueryFetch.cancel?.();
      listeners.clear();
    },
  };
}
