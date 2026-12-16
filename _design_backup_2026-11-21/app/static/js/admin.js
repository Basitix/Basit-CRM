import { api, esc, fmtDate } from "./api.js";
import { createDataTable, createDataTableState } from "./components/index.js";

export async function renderAudit(el, ctx) {
  const filtersBox = document.createElement("div");
  filtersBox.className = "filter-grid";
  filtersBox.innerHTML = `<div class="field"><label for="f">Filter by area</label><select id="f" aria-label="Filter by area">
    <option value="">All activity</option><option value="auth.">Sign-ins</option><option value="account.">Accounts</option>
    <option value="property.">Properties</option><option value="whatsapp.">WhatsApp</option><option value="ai.">AI</option>
    <option value="announcement.">Announcements</option><option value="settings.">Settings</option><option value="system.">System</option></select></div>`;
  const areaSelect = filtersBox.querySelector("#f");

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

  const state = createDataTableState({
    columns,
    rowKey: (a) => String(a.id || `${a.created_at}-${a.action}-${a.target_id || ""}`),
    pageSize: 50,
    fetchData: async ({ query, filters, sorts, cursor }) => {
      const qs = new URLSearchParams({ action: filters.area ?? areaSelect.value ?? "", limit: "50" });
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

  const dt = createDataTable({
    state,
    columns,
    rowKey: (a) => String(a.id || `${a.created_at}-${a.action}-${a.target_id || ""}`),
    ariaLabel: "Audit log",
    searchInputId: "q",
    searchPlaceholder: "Search activity",
    filtersHostEl: filtersBox,
    externalFilterCount: () => (areaSelect.value ? 1 : 0),
    onResetFilters: () => { areaSelect.value = ""; },
    paginationMode: "cursor",
    emptyMessage: "No activity recorded for this filter.",
  });

  areaSelect.onchange = () => state.setFilter("area", areaSelect.value);
  el.replaceChildren(dt.el);

  window.addEventListener("mm:before-route-leave", () => {
    dt.destroy();
    state.destroy();
  }, { once: true });

  await state.load();
}
