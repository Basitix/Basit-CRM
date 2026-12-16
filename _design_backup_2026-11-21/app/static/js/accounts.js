import { api, esc, fmtDate, toast, showFieldErrors, ApiError, confirmDialog, registerDrawer, withButtonLoading } from "./api.js";
import { createDataTable, createDataTableState } from "./components/index.js";

let catalog = null;

export async function renderAccounts(el, ctx) {
  if (!catalog) catalog = (await api("/accounts/permissions")).permissions;

  const filtersBox = document.createElement("div");
  filtersBox.className = "filter-grid";
  filtersBox.innerHTML = `<div class="field"><label for="st">Status</label><select id="st" aria-label="Status">
    <option value="">Active and disabled</option><option value="active">Active</option>
    <option value="disabled">Disabled</option><option value="deleted">Deleted</option></select></div>`;
  const stSelect = filtersBox.querySelector("#st");

  const newBtn = document.createElement("button");
  newBtn.type = "button";
  newBtn.className = "btn primary";
  newBtn.id = "new";
  newBtn.textContent = "New account";

  const columns = [
    {
      key: "code",
      label: "Code",
      priority: 2,
      compact: true,
      sortable: true,
      hideable: false,
      render: (a) => ({ html: `<span class="code">${esc(a.code)}</span>`, text: a.code }),
    },
    {
      key: "display_name",
      label: "Name",
      priority: 1,
      primary: true,
      sortable: true,
      hideable: false,
      render: (a, rCtx) => rCtx?.mobile
        ? `${a.display_name || ""}${a.role === "owner" ? " (Owner)" : ""}`
        : ({ html: `${esc(a.display_name)}${a.role === "owner" ? ' <span class="badge">Owner</span>' : ""}`, text: a.display_name || "" }),
    },
    {
      key: "username",
      label: "Username",
      priority: 2,
      sortable: true,
    },
    {
      key: "status",
      label: "Status",
      priority: 2,
      mobileBadge: true,
      sortable: true,
      compact: true,
      render: (a) => ({
        badge: a.locked ? `${a.status} · Locked` : a.status,
        variant: a.status === "active" ? "success" : a.status === "deleted" ? "danger" : "warning",
        badgeClass: `with-dot ${a.status}`,
        text: a.locked ? `${a.status} Locked` : a.status,
      }),
    },
    {
      key: "contact_info",
      label: "Contact",
      priority: 3,
      sortable: false,
      render: (a) => a.contact_info || "—",
    },
    {
      key: "last_login_at",
      label: "Last sign-in",
      priority: 3,
      compact: true,
      sortable: true,
      render: (a) => fmtDate(a.last_login_at),
      sortValue: (a) => a.last_login_at || "",
    },
  ];

  let allLoadedAccounts = [];
  const state = createDataTableState({
    columns,
    rowKey: (a) => a.code,
    pageSize: 25,
    fetchData: async ({ query, filters, sorts, page, perPage }) => {
      const qs = new URLSearchParams({ q: query || "", status: filters.status ?? stSelect.value ?? "" });
      const { accounts } = await api("/accounts?" + qs);
      allLoadedAccounts = accounts || [];
      let rows = [...allLoadedAccounts];
      if (sorts.length) {
        const s = sorts[0];
        const mul = s.dir === "desc" ? -1 : 1;
        rows.sort((ra, rb) => String(ra[s.col] ?? "").localeCompare(String(rb[s.col] ?? ""), undefined, { numeric: true }) * mul);
      }
      const total = rows.length;
      const start = (page - 1) * perPage;
      const slice = rows.slice(start, start + perPage);
      return { items: slice, total, page, perPage, hasMore: start + slice.length < total };
    },
  });

  const bulkToggle = async (rows, enable, dtState) => {
    const targets = rows.filter((a) => a.role !== "owner" && a.status !== "deleted" && (enable ? a.status !== "active" : a.status === "active"));
    if (!targets.length) {
      toast("No eligible agent accounts selected.");
      return;
    }
    const ok = await confirmDialog(
      `${enable ? "Re-enable" : "Disable"} ${targets.length} selected account(s)?`,
      enable ? "Re-enable" : "Disable",
    );
    if (!ok) return;
    try {
      await Promise.all(targets.map((a) => api(`/accounts/${a.code}/${enable ? "enable" : "disable"}`, { method: "POST", body: {} })));
      toast(enable ? "Accounts re-enabled." : "Accounts disabled.");
      dtState.clearSelection();
      await state.reload();
    } catch (e) {
      if (!ctx.fail(e)) toast(e.message || "Update failed.");
    }
  };

  const dt = createDataTable({
    state,
    columns,
    rowKey: (a) => a.code,
    ariaLabel: "Accounts",
    searchInputId: "q",
    searchPlaceholder: "Search name, username or code",
    headerActionsEl: newBtn,
    filtersHostEl: filtersBox,
    externalFilterCount: () => (stSelect.value ? 1 : 0),
    onResetFilters: () => { stSelect.value = ""; },
    paginationMode: "pages",
    mobileAvatar: (a) => ({ name: a.display_name || a.username || a.code }),
    emptyMessage: 'No accounts match. Create the first agent account with "New account".',
    emptyActionLabel: "New account",
    onEmptyAction: () => openDrawer(null, ctx, () => state.reload()),
    bulkActions: [
      {
        key: "disable",
        label: "Disable",
        variant: "ghost",
        hidden: (rows) => !rows.some((a) => a.role !== "owner" && a.status === "active"),
        onClick: (rows, s) => bulkToggle(rows, false, s),
      },
      {
        key: "enable",
        label: "Re-enable",
        variant: "ghost",
        hidden: (rows) => !rows.some((a) => a.role !== "owner" && a.status === "disabled"),
        onClick: (rows, s) => bulkToggle(rows, true, s),
      },
    ],
    rowActions: (a) => [
      {
        label: a.status === "deleted" ? "View" : "Edit",
        icon: "edit",
        variant: "primary",
        onClick: (row, closeSheet) => {
          closeSheet?.();
          openDrawer(row, ctx, () => state.reload());
        },
      },
    ],
    onRowClick: (a) => openDrawer(a, ctx, () => state.reload()),
    mobileTapOpensDetailSheet: true,
  });

  stSelect.onchange = () => state.setFilter("status", stSelect.value);
  newBtn.onclick = () => openDrawer(null, ctx, () => state.reload());

  el.replaceChildren(dt.el);
  window.addEventListener("mm:before-route-leave", () => {
    dt.destroy();
    state.destroy();
  }, { once: true });

  await state.load();
}

function permissionBoxes(selected, disabled) {
  const groups = [...new Set(catalog.map((p) => p.group))];
  return groups.map((g) => `<div class="perm-group"><h3>${esc(g)}</h3>${catalog.filter((p) => p.group === g).map((p) =>
    `<label class="check"><input type="checkbox" name="perm" value="${esc(p.key)}" ${selected.includes(p.key) ? "checked" : ""} ${disabled ? "disabled" : ""}> <span>${esc(p.label)}</span></label>`).join("")}</div>`).join("");
}

function openDrawer(acct, ctx, reload) {
  const isNew = !acct, isOwner = acct && acct.role === "owner", locked = acct && acct.status === "deleted";
  const viewerIsOwner = ctx?.state?.user?.role === "owner";
  const savedPw = acct?.agent_password ?? null;
  const holder = document.createElement("div");
  holder.innerHTML = `<div class="scrim"></div><aside class="drawer" role="dialog" aria-modal="true" aria-labelledby="account-drawer-title" tabindex="-1">
    <header><h2 id="account-drawer-title">${isNew ? "New account" : esc(acct.display_name) + ' <span class="code muted">' + esc(acct.code) + "</span>"}</h2><button class="btn" data-close>Close</button></header>
    <form class="body" novalidate id="acct">
      <div class="field field-float"><input id="f-username" name="username" value="${esc(acct?.username)}" placeholder=" " ${isOwner || locked ? "readonly" : ""} autocomplete="off"><label for="f-username">Username</label></div>
      <div class="field field-float"><input id="f-dn" name="display_name" value="${esc(acct?.display_name)}" placeholder=" " ${locked ? "readonly" : ""}><label for="f-dn">Display name</label></div>
      <div class="field field-float"><input id="f-ci" name="contact_info" value="${esc(acct?.contact_info)}" placeholder=" " ${locked ? "readonly" : ""}><label for="f-ci">Contact (optional)</label></div>
      ${isNew ? '<div class="field field-float"><input id="f-pw" name="password" type="text" placeholder=" " autocomplete="off"><label for="f-pw">Password</label><span class="muted small">At least 8 characters. Share it with the agent yourself; they cannot change it.</span></div>' : ""}
      <h3 class="h-perm">Optional permissions</h3>
      ${isOwner || locked ? "" : '<p class="muted small">Inventories, tasks, WhatsApp, AI and viewing published properties are switched on automatically for every account. Choose only the extra access below.</p>'}
      ${isOwner ? '<p class="muted">The owner always holds every permission.</p>' : permissionBoxes(acct?.permissions || [], locked)}
      ${!isNew && !isOwner && !locked ? `<div class="danger-zone"><h3>Password</h3>
        ${viewerIsOwner ? (savedPw
          ? `<div class="row" style="margin-bottom:10px;"><div class="field field-float" style="flex:1;margin-bottom:0;"><input id="f-cur-pw" type="password" value="${esc(savedPw)}" readonly placeholder=" " autocomplete="off"><label for="f-cur-pw">Current password</label></div>
             <button class="btn" type="button" id="toggle-pw">Show</button>
             <button class="btn" type="button" id="copy-pw">Copy</button></div>`
          : '<p class="muted small" style="margin-bottom:10px;">Not saved for this account yet. Set a new password below to make it viewable here.</p>') : ""}
        <div class="row"><div class="field field-float"><input id="f-np" name="new_password" type="text" placeholder=" " autocomplete="off"><label for="f-np">New password</label></div>
        <button class="btn" type="button" id="setpw">Set password</button></div>
        <div class="row spaced"><button class="btn" type="button" id="toggle">${acct.status === "active" ? "Disable account" : "Re-enable account"}</button>
        <button class="btn danger" type="button" id="del">Delete account</button></div>
        <p class="muted small">Disabling signs the agent out immediately. Deleting keeps the account code and history but cannot be undone.</p></div>` : ""}
    </form>
    <footer>${locked ? "" : `<button class="btn" data-close>Cancel</button><button class="btn primary" form="acct" id="save">${isNew ? "Create account" : "Save changes"}</button>`}</footer></aside>`;
  document.body.append(holder);
  const close = registerDrawer(holder);
  holder.querySelectorAll("[data-close], .scrim").forEach((n) => (n.onclick = close));
  const form = holder.querySelector("#acct");
  form.querySelector("input:not([readonly])")?.focus();
  const perms = () => [...form.querySelectorAll('[name="perm"]:checked')].map((c) => c.value);

  async function run(btn, fn, okMsg) {
    await withButtonLoading(btn, async () => {
      try { await fn(); close(); toast(okMsg); reload(); }
      catch (e) { if (e instanceof ApiError && (e.status === 400 || e.status === 409) && e.fields) showFieldErrors(form, e); else if (!ctx.fail(e)) showFieldErrors(form, e); }
    });
  }

  form.onsubmit = (ev) => {
    ev.preventDefault();
    if (locked) return;
    const body = { username: form.username.value.trim(), display_name: form.display_name.value, contact_info: form.contact_info.value };
    if (!isOwner) body.permissions = perms();
    const saveBtn = holder.querySelector("#save");
    if (isNew) { body.password = form.password.value; run(saveBtn, () => api("/accounts", { method: "POST", body }), "Account created."); }
    else { if (isOwner) delete body.username; run(saveBtn, () => api(`/accounts/${acct.code}`, { method: "PATCH", body }), "Changes saved."); }
  };
  const setPwBtn = holder.querySelector("#setpw");
  setPwBtn?.addEventListener("click", () =>
    run(setPwBtn, () => api(`/accounts/${acct.code}/reset-password`, { method: "POST", body: { password: form.new_password.value } }), "Password updated. The agent was signed out."));
  const curPwInput = holder.querySelector("#f-cur-pw");
  const togglePwBtn = holder.querySelector("#toggle-pw");
  togglePwBtn?.addEventListener("click", () => {
    if (!curPwInput) return;
    const showing = curPwInput.type === "text";
    curPwInput.type = showing ? "password" : "text";
    togglePwBtn.textContent = showing ? "Show" : "Hide";
  });
  holder.querySelector("#copy-pw")?.addEventListener("click", async () => {
    if (!savedPw) return;
    try { await navigator.clipboard.writeText(savedPw); toast("Copied."); }
    catch { curPwInput?.select?.(); toast("Select the text and copy it."); }
  });
  const toggleBtn = holder.querySelector("#toggle");
  toggleBtn?.addEventListener("click", () =>
    run(toggleBtn, () => api(`/accounts/${acct.code}/${acct.status === "active" ? "disable" : "enable"}`, { method: "POST", body: {} }),
      acct.status === "active" ? "Account disabled." : "Account re-enabled."));
  const delBtn = holder.querySelector("#del");
  delBtn?.addEventListener("click", async () => {
    if (await confirmDialog(`Delete ${acct.display_name} (${acct.code})? The account code and history are kept, but the account cannot be restored.`, "Delete account"))
      run(delBtn, () => api(`/accounts/${acct.code}`, { method: "DELETE", body: {} }), "Account deleted.");
  });
}
