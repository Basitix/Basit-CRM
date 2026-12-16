import { api, esc, fmtDate } from "./api.js";
import { mountFilters } from "./filters.js";
import { parseSortParam, readInitialRouteParams, serializeSortParam, syncRouteUrl } from "./routing.js";
import { createDataTable, createDataTableState } from "./components/index.js";

export async function renderAudit(el, ctx, param = "") {
  const { params: initParams } = readInitialRouteParams(param, { routeId: "audit", pathPart: "" });
  const inlineFiltersBox = document.createElement("div");
  const filtersBox = document.createElement("div");
  filtersBox.className = "filters";

  const actionLabel = (action) => ({
    "account.create": "Account created", "account.update": "Account updated", "account.disable": "Account disabled",
    "account.enable": "Account re-enabled", "account.delete": "Account deleted", "auth.login": "Signed in",
    "auth.logout": "Signed out", "property.create": "Property created", "property.update": "Property updated",
    "property.delete": "Property deleted", "property.publish": "Property published", "property.unpublish": "Property unpublished",
    "whatsapp.send": "WhatsApp message sent", "ai.decision": "AI decision", "announcement.create": "Announcement sent",
  }[action] || String(action || "").replace(/[._]/g, " "));

  const columns = [
    {
      key: "created_at",
      label: "Time",
      priority: 2,
      compact: true,
      sortable: true,
      render: (a) => ({ html: `<span class="small">${esc(fmtDate(a.created_at))}</span>`, text: fmtDate(a.created_at) }),
      sortValue: (a) => a.created_at || "",
    },
    {
      key: "actor_code",
      label: "By",
      priority: 2,
      compact: true,
      sortable: true,
      render: (a) => ({ html: `<span class="code">${esc(a.actor_code || "—")}</span>`, text: a.actor_code || "—" }),
    },
    {
      key: "action",
      label: "Action",
      priority: 1,
      primary: true,
      sortable: true,
      render: (a) => actionLabel(a.action),
      sortValue: (a) => actionLabel(a.action),
    },
    {
      key: "target_id",
      label: "Record",
      priority: 2,
      mobileBadge: true,
      compact: true,
      sortable: true,
      render: (a) => a.target_id
        ? ({ badge: a.target_id, badgeClass: "code", text: a.target_id })
        : ({ text: "" }),
    },
    {
      key: "summary",
      label: "Details",
      priority: 3,
      className: "summary",
      render: (a) => (Object.keys(a.summary || {}).length ? JSON.stringify(a.summary) : ""),
    },
  ];

  let filtersCtrl = null;
  let state = null;
  let syncingFromUrl = false;
  let didInitialLoad = false;

  const syncUrl = ({ replace = false } = {}) => {
    if (syncingFromUrl || !state) return;
    const isFirst = !didInitialLoad;
    didInitialLoad = true;
    const qs = filtersCtrl ? filtersCtrl.params() : new URLSearchParams();
    const snap = state.get();
    if (snap.query) qs.set("q", snap.query);
    const sortStr = serializeSortParam(snap.sorts);
    if (sortStr) qs.set("sort", sortStr);
    syncRouteUrl("audit", "", qs, { replace: replace || isFirst });
  };

  state = createDataTableState({
    columns,
    rowKey: (a) => String(a.id || `${a.created_at}-${a.action}-${a.target_id || ""}`),
    initialQuery: initParams.get("q") || "",
    initialSorts: parseSortParam(initParams.get("sort")),
    pageSize: 50,
    fetchData: async ({ query, sorts, cursor }) => {
      syncUrl();
      const qs = filtersCtrl ? filtersCtrl.params() : new URLSearchParams();
      qs.set("limit", "50");
      if (cursor) qs.set("before", String(cursor));
      const d = await api("/audit?" + qs);
      let rows = d.items || [];
      const q = (query || "").trim().toLocaleLowerCase();
      if (q) {
        rows = rows.filter((a) => [actionLabel(a.action), a.actor_code, a.target_id, JSON.stringify(a.summary || {})]
          .some((v) => String(v || "").toLocaleLowerCase().includes(q)));
      }
      if (sorts.length) {
        const s = sorts[0];
        const mul = s.dir === "desc" ? -1 : 1;
        rows = [...rows].sort((ra, rb) => String(ra[s.col] ?? "").localeCompare(String(rb[s.col] ?? ""), undefined, { numeric: true }) * mul);
      }
      return {
        items: rows,
        total: rows.length,
        hasMore: Boolean(d.next_before),
        nextCursor: d.next_before ?? null,
      };
    },
  });

  const qProxy = {
    get sorts() { return state.get().sorts; },
    set sorts(v) { if (!v || !v.length) state.clearSort(); },
  };
  filtersCtrl = mountFilters(
    filtersBox,
    [
      {
        key: "action",
        label: "Area",
        type: "select",
        emptyLabel: "All activity",
        primary: true,
        options: [
          ["auth.", "Sign-ins"],
          ["account.", "Accounts"],
          ["property.", "Properties"],
          ["whatsapp.", "WhatsApp"],
          ["ai.", "AI"],
          ["announcement.", "Announcements"],
          ["settings.", "Settings"],
          ["system.", "System"],
        ],
      },
      { key: "date", label: "Date", type: "daterange", minKey: "date_from", maxKey: "date_to", primary: true },
      { key: "actor", label: "Actor", type: "text", primary: true },
    ],
    () => state.load({ targetPage: 1 }),
    { q: qProxy, labels: { created_at: "Time", actor_code: "By", action: "Action", target_id: "Record" } },
    { maxInline: 4, inlineHostEl: inlineFiltersBox, initialParams: initParams },
  );

  const dt = createDataTable({
    state,
    columns,
    rowKey: (a) => String(a.id || `${a.created_at}-${a.action}-${a.target_id || ""}`),
    ariaLabel: "Audit log",
    searchInputId: "q",
    searchPlaceholder: "Search activity",
    filtersHostEl: filtersBox,
    inlineFiltersHostEl: inlineFiltersBox,
    hasSecondaryFilters: () => filtersCtrl.hasSecondary(),
    secondaryFilterCount: () => filtersCtrl.getCounts().secondary,
    externalFilterCount: () => filtersCtrl.getCounts().total,
    onResetFilters: () => filtersCtrl.clearAll({ silent: true }),
    paginationMode: "cursor",
    emptyMessage: "No activity recorded for this filter.",
  });

  const onRouteQueryChange = (ev) => {
    if (ev.detail?.routeId !== "audit" || !el.isConnected) return;
    const nextParams = ev.detail.params || new URLSearchParams();
    syncingFromUrl = true;
    filtersCtrl.setParams(nextParams, { silent: true });
    state.syncFromUrl({
      query: nextParams.get("q") || "",
      sorts: parseSortParam(nextParams.get("sort")),
      page: 1,
    }).finally(() => {
      syncingFromUrl = false;
    });
  };
  window.addEventListener("mm:route-query-change", onRouteQueryChange);

  el.replaceChildren(dt.el);
  window.addEventListener("mm:before-route-leave", () => {
    window.removeEventListener("mm:route-query-change", onRouteQueryChange);
    filtersCtrl.destroy();
    dt.destroy();
    state.destroy();
  }, { once: true });

  await state.load();
  didInitialLoad = true;
}
