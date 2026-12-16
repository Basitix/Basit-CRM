import { api, esc, fmtDate, parseTimestamp, toast, showFieldErrors, drawer, has, input, debounce, confirmDialog } from "./api.js";
import { mountFilters, combobox } from "./filters.js";
import { showContextMenu, renderLongText, renderMultilinePills } from "./ui.js";
import { currentLanguage } from "./i18n.js";
import { ingestBatch, ingestActivityEvents, sendWaitlistFulfilledEvent } from "./notifications.js";

// The activity panel and the Tasks / Announcements pages stay synchronized immediately after any mutation.
const TASKS_CHANGED = "mm:tasks-changed";
const ANNOUNCEMENTS_CHANGED = "mm:announcements-changed";
const notifyTasksChanged = () => window.dispatchEvent(new Event(TASKS_CHANGED));
const notifyAnnouncementsChanged = () => window.dispatchEvent(new Event(ANNOUNCEMENTS_CHANGED));

// ---------- notifications bell ----------
let poll;
let notifMutatedCleanup = null;
const pendingNotifReads = new Set();

export function mountNotifications(wrapEl, ctx, onCount) {
  clearInterval(poll);
  notifMutatedCleanup?.();
  if (!wrapEl) return;

  const btn = wrapEl.querySelector("#notif-bell-btn");
  const dropdown = wrapEl.querySelector("#notif-dropdown");
  const listEl = wrapEl.querySelector("#notif-list");
  const readAllBtn = wrapEl.querySelector("#notif-read-all");
  const badgeEl = wrapEl.querySelector("#notif-badge");

  let refreshSequence = 0;
  const eventsById = new Map();
  let isOpen = false;
  let wasDisconnected = false;

  const setBadge = (count) => {
    const n = Math.max(0, Number(count) || 0);
    if (badgeEl) {
      badgeEl.textContent = n > 99 ? "99+" : String(n);
      badgeEl.classList.toggle("hidden", n === 0);
    }
    onCount?.(n);
  };

  const setOpen = (open) => {
    isOpen = Boolean(open);
    dropdown?.classList.toggle("hidden", !isOpen);
    btn?.setAttribute("aria-expanded", String(isOpen));
    if (isOpen) refresh();
  };

  async function refresh() {
    const sequence = ++refreshSequence;
    try {
      const d = await api("/activity");
      if (sequence !== refreshSequence || !wrapEl.isConnected) return;
      if (Array.isArray(d.incoming_messages) || typeof d.whatsapp_unread === "number") {
        ingestBatch(d.incoming_messages || [], {
          totalUnread: typeof d.whatsapp_unread === "number" ? d.whatsapp_unread : null,
          unreadChatIds: Array.isArray(d.unread_conversation_ids) ? d.unread_conversation_ids : null,
          isReconnect: wasDisconnected,
        });
        wasDisconnected = false;
      }
      setBadge(d.unread);
      if (readAllBtn) readAllBtn.disabled = !(Number(d.unread) > 0);
      const items = Array.isArray(d.items) ? d.items : [];
      eventsById.clear();
      items.forEach((it) => eventsById.set(Number(it.id), it));
      ingestActivityEvents(items);
      if (!listEl) return;
      if (!items.length) {
        listEl.innerHTML = `<div class="empty notif-empty">${currentLanguage() === "ar" ? "لا توجد إشعارات بعد." : "No notifications yet."}</div>`;
        return;
      }
      const groups = new Map();
      for (const item of items) {
        const date = parseTimestamp(item.created_at);
        const day = Number.isNaN(date.getTime())
          ? (currentLanguage() === "ar" ? "أخرى" : "Other")
          : date.toLocaleDateString(currentLanguage() === "ar" ? "ar-EG-u-nu-latn" : "en-EG", { timeZone: "Africa/Cairo", dateStyle: "medium" });
        if (!groups.has(day)) groups.set(day, []);
        groups.get(day).push(item);
      }
      listEl.innerHTML = [...groups.entries()].map(([day, groupItems]) => `<section class="notif-day">
        <h4 class="notif-day-title">${esc(day)}</h4>
        ${groupItems.map((e) => {
          const isUnread = !e.read && !pendingNotifReads.has(Number(e.id));
          const row = `<button type="button" class="notif-item${isUnread ? " unread" : ""}" role="listitem" data-id="${e.id}" data-link="${esc(e.link || "")}">
            <span class="notif-dot" aria-hidden="true"></span>
            <span class="notif-body">
              <span class="notif-desc" dir="auto">${esc(e.description)}</span>
              <span class="notif-when">${esc(fmtDate(e.created_at))}${e.property_code ? ` &middot; ${esc(e.property_code)}` : ""}</span>
            </span>
          </button>`;
          if (e.type === "waitlist.fulfilled" && e.meta?.ad_text) {
            return `<div class="notif-item-row">${row}<button type="button" class="btn primary small notif-action-btn" data-notif-action="send" data-event-id="${e.id}">${currentLanguage() === "ar" ? "إرسال" : "Send"}</button></div>`;
          }
          return row;
        }).join("")}
      </section>`).join("");
    } catch (e) {
      if (sequence !== refreshSequence) return;
      if (e.status === 401 || e.code === "auth_required") { clearInterval(poll); ctx.fail(e); }
      else { wasDisconnected = true; console.error("Could not refresh notifications; polling will retry.", e); }
    }
  }

  btn?.addEventListener("click", (ev) => {
    ev.stopPropagation();
    setOpen(!isOpen);
  });

  if (listEl) {
    listEl.onclick = async (ev) => {
      const sendBtn = ev.target.closest("[data-notif-action='send']");
      if (sendBtn) {
        ev.preventDefault();
        const evt = eventsById.get(Number(sendBtn.dataset.eventId));
        if (evt) {
          setOpen(false);
          await sendWaitlistFulfilledEvent(evt);
          refresh();
        }
        return;
      }
      const b = ev.target.closest("[data-id]");
      if (!b) return;
      const id = Number(b.dataset.id);
      if (pendingNotifReads.has(id)) return;
      const wasUnread = b.classList.contains("unread");
      if (wasUnread) {
        pendingNotifReads.add(id);
        b.classList.remove("unread");
      }
      const link = b.dataset.link || "";
      setOpen(false);
      if (link && !/^#(tasks|announcements)(\/|$)/.test(link)) {
        location.hash = link;
      }
      try {
        if (wasUnread) await api("/activity/read", { method: "POST", body: { ids: [id] } });
      } catch (e) {
        if (wasUnread) toast("Could not mark notification as read: " + e.message);
      } finally {
        if (wasUnread) pendingNotifReads.delete(id);
        refresh();
      }
    };
  }

  if (readAllBtn) {
    readAllBtn.onclick = async () => {
      readAllBtn.disabled = true;
      try {
        await api("/activity/read", { method: "POST", body: { all: true } });
        listEl?.querySelectorAll(".notif-item.unread").forEach((el) => el.classList.remove("unread"));
        setBadge(0);
        await refresh();
      } catch (e) {
        toast(e.message || "Could not mark all notifications as read.");
        readAllBtn.disabled = false;
      }
    };
  }

  const onDocClick = (ev) => {
    if (isOpen && !wrapEl.contains(ev.target)) setOpen(false);
  };
  const onDocKeydown = (ev) => {
    if (ev.key === "Escape" && isOpen) {
      setOpen(false);
      btn?.focus();
    }
  };
  const syncAll = debounce(() => {
    if (!wrapEl.isConnected) return;
    refresh();
  }, 80);
  const onDataMutated = (ev) => {
    const path = ev.detail?.path || "";
    if (path === "/activity/read") return;
    syncAll();
  };

  const onVisibilityChange = () => {
    if (document.visibilityState === "visible" && wrapEl.isConnected) {
      refresh();
    }
  };

  document.addEventListener("click", onDocClick);
  document.addEventListener("keydown", onDocKeydown);
  document.addEventListener("visibilitychange", onVisibilityChange);
  window.addEventListener("mm:data-mutated", onDataMutated);

  notifMutatedCleanup = () => {
    document.removeEventListener("click", onDocClick);
    document.removeEventListener("keydown", onDocKeydown);
    document.removeEventListener("visibilitychange", onVisibilityChange);
    window.removeEventListener("mm:data-mutated", onDataMutated);
  };

  refresh();
  poll = setInterval(refresh, 15000);
}

export const stopNotifications = () => {
  clearInterval(poll);
  notifMutatedCleanup?.();
  notifMutatedCleanup = null;
};

// ---------- tasks ----------
export async function renderTasks(el, ctx) {
  const user = ctx.state.user;
  let tab = "pending", accounts = [];
  if (user.role === "owner") accounts = (await api("/accounts?status=active")).accounts;
  const people = (await api("/tasks/assignees").catch(() => ({ accounts: [] }))).accounts;
  el.innerHTML = `<div class="page-head"><div class="tabs" role="group" aria-label="Show"><button class="btn" data-f="pending" aria-pressed="true">Pending</button><button class="btn" data-f="done" aria-pressed="false">Completed</button><button class="btn" data-f="" aria-pressed="false">All</button><button class="btn" data-f="draft" aria-pressed="false">Drafts</button></div>
    ${has(user, "task.create") ? '<button class="btn primary" id="new">New task</button>' : ""}</div><div class="card filters" id="filters"></div><div class="card" id="list"></div>`;
  const list = el.querySelector("#list");
  const filters = mountFilters(el.querySelector("#filters"), [
    { key: "q", label: "Search", type: "text" },
    { key: "assigned_by", label: "Sent by", type: "select", options: people.map((a) => [a.code, a.name]) },
    { key: "due", label: "Due date", type: "daterange", minKey: "due_from", maxKey: "due_to" },
    ...(user.role === "owner" ? [{ key: "account", label: "Assigned to", type: "select", options: accounts.map((a) => [a.code, a.display_name]) }] : [])], () => load());
  let taskListSequence = 0;
  async function load() {
    const sequence = ++taskListSequence;
    el.querySelectorAll("[data-f]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.f === tab)));
    const qs = filters.params();
    if (tab === "draft") qs.set("draft", "1"); else if (tab) qs.set("status", tab);
    try {
      const { tasks } = await api("/tasks?" + qs);
      if (sequence !== taskListSequence) return;
      list.innerHTML = tasks.length ? tasks.map((t) => `<div class="task ${t.status === "done" ? "done" : ""}">${t.is_draft ? '<span class="badge disabled">Draft</span>' : `<input type="checkbox" data-done="${t.id}" ${t.status === "done" ? "checked" : ""} ${has(user, "task.manage_own") ? "" : "disabled"} aria-label="Mark done">`}
        <div class="grow"><button class="linkish t-title" data-open="${t.id}">${esc(t.title)}</button>
        <div class="muted small">${user.role === "owner" || t.account !== user.code ? `${esc(t.account_name)} &middot; ` : ""}${t.due_date ? `due ${esc(t.due_date)}` : "no due date"}${t.property_code ? ` &middot; <span class="code">${esc(t.property_code)}</span>` : ""}
          ${t.overdue ? ' <span class="badge overdue">overdue</span>' : ""}${t.checklist.length ? ` &middot; ${t.checklist.filter((c) => c.done).length}/${t.checklist.length} steps` : ""}
          ${t.is_draft ? `<br><span class="fwd">Only you can see this draft${t.draft_target ? ` &middot; meant for ${esc(t.draft_target)}` : ""}</span>` : t.creator !== t.account ? `<br><span class="fwd">Sent by ${esc(t.creator_name)} <span class="code">${esc(t.creator)}</span>${t.forwarded_by ? ` &middot; forwarded by ${esc(t.forwarded_by_name)} <span class="code">${esc(t.forwarded_by)}</span>` : ""}</span>` : ""}</div></div></div>`).join("")
        : '<div class="empty">No tasks match.</div>';
      list._tasks = Object.fromEntries(tasks.map((t) => [t.id, t]));
    } catch (e) { if (sequence === taskListSequence) ctx.fail(e); }
  }
  el.querySelectorAll("[data-f]").forEach((b) => (b.onclick = () => { tab = b.dataset.f; load(); }));
  el.querySelector("#new")?.addEventListener("click", () => taskForm(null, ctx, accounts, load));
  list.onclick = async (ev) => {
    const cb = ev.target.closest("[data-done]"), op = ev.target.closest("[data-open]");
    if (cb) { try { await api("/tasks/" + cb.dataset.done, { method: "PATCH", body: { status: cb.checked ? "done" : "open" } }); load(); } catch (e) { toast(e.message); cb.checked = !cb.checked; } }
    if (op) taskForm(list._tasks[op.dataset.open], ctx, accounts, load);
  };
  const onChanged = () => { if (el.isConnected) load(); else window.removeEventListener(TASKS_CHANGED, onChanged); };
  window.addEventListener(TASKS_CHANGED, onChanged);
  await load();
}

async function taskForm(t, ctx, accounts, done) {
  const user = ctx.state.user, owner = user.role === "owner", draft = !!t?.is_draft;
  const mine = !t || owner || t.creator === user.code;
  const canForward = t && !draft && (owner || t.account === user.code || t.creator === user.code);
  const targets = canForward ? (await api("/tasks/assignees").catch(() => ({ accounts: [] }))).accounts.filter((a) => a.code !== t.account) : [];
  const d = drawer({ title: draft ? "Draft task" : t ? "Task" : "New task", wide: true, body: `<form id="tf" novalidate>${input("title", "Title", draft && t.title === "Untitled draft" ? "" : t?.title)}${input("description", "Description", t?.description, { type: "textarea" })}
    <div class="form-grid">${input("due_date", "Due date", t?.due_date || "", { type: "date" })}
    ${t && !draft ? input("status", "Status", t.status, { options: [["open", "Open"], ["in_progress", "In progress"], ["done", "Done"]] }) : ""}
    ${owner && (!t || draft) ? input("account", "For account", t?.draft_target || user.code, { options: accounts.map((a) => [a.code, `${a.display_name} (${a.code})`]) }) : ""}
    ${t ? `<div class="field"><label for="f-property_code">Linked property</label><input id="f-property_code" name="property_code" autocomplete="off" value="${esc(t.property_code || "")}" placeholder="Search a property you can see"><span class="muted small">Only properties both you and the assigned account can see are offered.</span></div>` : ""}</div>
    ${input("checklist", "Checklist (one step per line, prefix done steps with x: )", (t?.checklist || []).map((c) => (c.done ? "x: " : "") + c.text).join("\n"), { type: "textarea", pills: true })}
    ${input("notes", "Notes", t?.notes, { type: "textarea" })}
    ${t && !draft ? `<p class="muted small">Sent by ${esc(t.creator_name)} <span class="code">${esc(t.creator)}</span>, assigned to ${esc(t.account_name)}.</p>` : ""}
    ${t?.forward_history?.length ? `<h3>Forwarding history</h3><ol class="steps">${t.forward_history.map((h) => `<li>${esc(h.by_name)} <span class="code">${esc(h.by)}</span> forwarded it to ${esc(h.to_name)} <span class="code">${esc(h.to)}</span> <span class="muted small">${esc(fmtDate(h.at))}</span></li>`).join("")}</ol>` : ""}
    ${targets.length ? input("forward_to", "Forward to", "", { options: [["", "— keep with " + t.account_name + " —"], ...targets.map((a) => [a.code, `${a.name} (${a.code})`])] }) : ""}
    ${owner && mine && !draft ? `<h3>Share with</h3>${accounts.filter((a) => a.role === "agent").map((a) => `<label class="check"><input type="checkbox" name="share" value="${esc(a.code)}" ${t?.shared_with.includes(a.code) ? "checked" : ""}> ${esc(a.display_name)}</label>`).join("")}` : ""}</form>`,
    footer: `${t && mine ? '<button class="btn danger" id="del">Delete</button>' : ""}<button class="btn" data-close>Cancel</button>${!t || draft ? '<button class="btn" form="tf" data-draft>Save as draft</button>' : ""}<button class="btn primary" form="tf">${draft ? "Submit task" : t ? "Save" : "Create task"}</button>` });
  const f = d.body.querySelector("#tf");
  if (f.property_code) {
    let propItems = [];
    combobox(f.property_code, {
      items: () => propItems,
      onSelect: (item) => { f.property_code.value = item.text; },
    });
    const loadProps = debounce(async () => {
      const forCode = f.account ? f.account.value : user.code;
      try {
        const { properties } = await api(`/tasks/properties?for=${encodeURIComponent(forCode)}&q=${encodeURIComponent(f.property_code.value)}`);
        propItems = properties.map((p) => ({ text: p.code, label: `${p.code} — ${p.title} (${p.where})`, search: `${p.code} ${p.title} ${p.where}` }));
      } catch { /* the server validates anyway */ }
    }, 250);
    f.property_code.addEventListener("input", loadProps);
    if (f.account) f.account.onchange = loadProps;
    loadProps();
  }
  f.onsubmit = async (ev) => { ev.preventDefault();
    const asDraft = !!ev.submitter?.hasAttribute("data-draft");
    const body = { title: f.title.value, description: f.description.value, due_date: f.due_date.value || null, notes: f.notes.value,
      checklist: f.checklist.value.split("\n").map((s) => s.trim()).filter(Boolean).map((s) => (/^x:\s*/i.test(s) ? { text: s.replace(/^x:\s*/i, ""), done: true } : { text: s, done: false })) };
    if (f.property_code) body.property_code = f.property_code.value.trim() || null;
    if (f.status) body.status = f.status.value;
    if (f.forward_to?.value) body.forward_to = f.forward_to.value;
    if (f.account) body.account = f.account.value;
    if (owner && mine && !draft) body.shared_with = [...f.querySelectorAll('[name="share"]:checked')].map((c) => c.value);
    if (asDraft) body.draft = true; else if (draft) body.submit = true;
    try { await api(t ? "/tasks/" + t.id : "/tasks", { method: t ? "PATCH" : "POST", body }); d.close(); toast(asDraft ? "Draft saved. Only you can see it." : draft ? "Task submitted." : t ? "Task saved." : "Task created."); done(); } catch (e) { showFieldErrors(f, e); } };
  d.el.querySelector("#del")?.addEventListener("click", async () => { if (!await confirmDialog("Delete this task?", "Delete task")) return;
    try { await api("/tasks/" + t.id, { method: "DELETE", body: {} }); d.close(); done(); } catch (e) { toast(e.message); } });
}

// ---------- announcements ----------
export async function renderAnnouncements(el, ctx) {
  const owner = ctx.state.user.role === "owner";
  const agents = owner ? (await api("/accounts?status=active")).accounts.filter((a) => a.role === "agent") : [];
  let editing = null;
  async function draw() {
    const { announcements, developer_announcements: devAnn = [], drafts = [] } = await api("/announcements");
    const cur = drafts.find((x) => x.id === editing) || null;
    el.innerHTML = `${owner && devAnn.length ? `<div class="card"><h2>From your developer</h2><ul class="list">${devAnn.map((a) => `<li class="stack" data-dev-ann-id="${a.id}"><div class="grow"><b>${esc(a.title)}</b> ${a.read ? "" : '<span class="badge active">New</span>'}<div class="small muted">${esc(fmtDate(a.created_at))}</div>${renderLongText(a.body, { threshold: 220, lines: 4 })}</div><span>${a.read ? "" : `<button class="btn" data-read="${a.id}">Mark as read</button>`}<button class="btn" data-clear="${a.id}">Clear</button></span></li>`).join("")}</ul></div>` : ""}
    ${owner ? `<div class="card"><h2>${cur ? "Edit draft" : "New announcement"}</h2><form id="af" novalidate class="form-narrow">${input("title", "Title", cur && cur.title !== "Untitled draft" ? cur.title : "")}${input("body", "Message", cur?.body || "", { type: "textarea", rows: 4 })}
      ${input("audience", "Send to", cur?.audience || "all", { options: [["all", "All active agents"], ["selected", "Selected accounts"]] })}
      <div id="sel" class="${(cur?.audience || "all") === "selected" ? "" : "hidden"}">${agents.map((a) => `<label class="check"><input type="checkbox" name="acct" value="${esc(a.code)}" ${cur?.accounts?.includes(a.code) ? "checked" : ""}> ${esc(a.display_name)} <span class="code muted">${esc(a.code)}</span></label>`).join("") || '<p class="muted">No agent accounts yet.</p>'}</div>
      <button class="btn primary">Send announcement</button> <button class="btn" type="button" id="save-draft">Save as draft</button>${cur ? ' <button class="btn" type="button" id="cancel-edit">Cancel</button>' : ""}</form></div>
    ${drafts.length ? `<div class="card"><h2>Drafts <span class="badge disabled">Draft</span></h2><p class="muted small">Only you can see these. Nothing reaches anyone until you send it.</p><ul class="list">${drafts.map((x) => `<li class="stack" data-draft-id="${x.id}"><div class="grow"><b>${esc(x.title)}</b><div class="small muted">Saved ${esc(fmtDate(x.created_at))}</div>${x.body ? renderLongText(x.body, { threshold: 220, lines: 3, muted: true }) : ""}</div><span><button class="btn" data-edit="${x.id}">Edit</button> <button class="btn primary" data-send="${x.id}">Send</button> <button class="btn danger" data-rm="${x.id}">Delete</button></span></li>`).join("")}</ul></div>` : ""}` : ""}
    <div class="card"><h2>${owner ? "Sent" : "Announcements"}</h2>${announcements.length ? `<ul class="list">${announcements.map((a) => `<li class="stack" ${owner ? `data-sent-id="${a.id}"` : `data-recv-ann-id="${a.id}"`}><div class="grow"><b>${esc(a.title)}</b> ${!owner && !a.read ? '<span class="badge active">New</span>' : ""}
      <div class="small muted">${esc(fmtDate(a.created_at))}${owner ? ` &middot; ${a.recipients} recipient${a.recipients === 1 ? "" : "s"}, ${a.read} read` : ""}</div>${renderLongText(a.body, { threshold: 220, lines: 4 })}</div>${owner ? `<button class="btn danger" data-delete-ann="${a.id}">Delete announcement</button>` : `<span>${!a.read ? `<button class="btn" data-read="${a.id}">Mark as read</button>` : ""}<button class="btn" data-clear="${a.id}">Clear</button></span>`}</li>`).join("")}</ul>` : '<div class="empty">No announcements yet.</div>'}</div>`;
    const draftMap = Object.fromEntries(drafts.map((x) => [String(x.id), x]));
    const sentMap = Object.fromEntries(announcements.map((x) => [String(x.id), x]));
    const devMap = Object.fromEntries(devAnn.map((x) => [String(x.id), x]));
    const focusComposer = () => {
      editing = null;
      draw().then(() => el.querySelector("#af [name='title']")?.focus());
    };
    const sendDraftById = async (id) => {
      if (!await confirmDialog("Send this announcement now?", "Send announcement")) return;
      try { await api(`/announcements/${id}/send`, { method: "POST", body: {} }); toast("Announcement sent."); notifyAnnouncementsChanged(); await draw(); } catch (e) { toast(e.message); }
    };
    const deleteDraftById = async (id) => {
      if (!await confirmDialog("Delete this draft?", "Delete draft")) return;
      try { await api("/announcements/" + id, { method: "DELETE", body: {} }); notifyAnnouncementsChanged(); await draw(); } catch (e) { toast(e.message); }
    };
    const deleteSentById = async (id) => {
      if (!await confirmDialog("Delete this sent announcement for all recipients?", "Delete announcement")) return;
      try { await api("/announcements/" + id, { method: "DELETE", body: {} }); toast("Announcement deleted."); notifyAnnouncementsChanged(); await draw(); } catch (e) { toast(e.message); }
    };
    const copyAnnBody = async (item) => {
      const txt = [item?.title, item?.body].filter(Boolean).join("\n\n");
      if (!txt) return;
      try { await navigator.clipboard?.writeText(txt); toast("Copied."); } catch { /* ignore */ }
    };
    el.oncontextmenu = (ev) => {
      const draftRow = ev.target.closest("[data-draft-id]");
      if (draftRow) {
        const x = draftMap[draftRow.dataset.draftId];
        showContextMenu(ev, {
          header: { title: x?.title || "Draft" },
          items: [
            { label: "Edit draft", icon: "edit", onSelect: () => { editing = Number(draftRow.dataset.draftId); draw().then(() => el.querySelector("#af [name='title']")?.focus()); } },
            { label: "Send announcement", icon: "send", onSelect: () => sendDraftById(draftRow.dataset.draftId) },
            { label: "New announcement", icon: "plus", onSelect: focusComposer },
            { type: "separator" },
            { label: "Delete draft", icon: "trash", danger: true, onSelect: () => deleteDraftById(draftRow.dataset.draftId) },
          ],
        });
        return;
      }
      const sentRow = ev.target.closest("[data-sent-id]");
      if (sentRow) {
        const a = sentMap[sentRow.dataset.sentId];
        showContextMenu(ev, {
          header: { title: a?.title || "Announcement" },
          items: [
            { label: "Copy message", icon: "copy", onSelect: () => copyAnnBody(a) },
            { label: "New announcement", icon: "plus", hidden: !owner, onSelect: focusComposer },
            { type: "separator", hidden: !owner },
            { label: "Delete announcement", icon: "trash", danger: true, hidden: !owner, onSelect: () => deleteSentById(sentRow.dataset.sentId) },
          ],
        });
        return;
      }
      const recvRow = ev.target.closest("[data-recv-ann-id], [data-dev-ann-id]");
      if (recvRow) {
        const isDev = recvRow.hasAttribute("data-dev-ann-id");
        const id = isDev ? recvRow.dataset.devAnnId : recvRow.dataset.recvAnnId;
        const a = isDev ? devMap[id] : sentMap[id];
        showContextMenu(ev, {
          header: { title: a?.title || "Announcement" },
          items: [
            {
              label: "Mark as read",
              icon: "check",
              hidden: Boolean(a?.read),
              onSelect: async () => {
                try { await api(`/announcements/${id}/read`, { method: "POST", body: {} }); notifyAnnouncementsChanged(); await draw(); } catch (e) { toast(e.message); }
              },
            },
            { label: "Copy message", icon: "copy", onSelect: () => copyAnnBody(a) },
            { type: "separator" },
            {
              label: "Clear",
              icon: "trash",
              danger: true,
              onSelect: async () => {
                try { await api(`/announcements/${id}/clear`, { method: "POST", body: {} }); notifyAnnouncementsChanged(); await draw(); } catch (e) { toast(e.message); }
              },
            },
          ],
        });
        return;
      }
      if (owner && ev.target.closest(".card")) {
        showContextMenu(ev, { items: [{ label: "New announcement", icon: "plus", onSelect: focusComposer }] });
      }
    };
    const f = el.querySelector("#af");
    if (f) {
      const body = () => ({ title: f.title.value, body: f.body.value, audience: f.audience.value, accounts: [...f.querySelectorAll('[name="acct"]:checked')].map((c) => c.value) });
      f.audience.onchange = () => el.querySelector("#sel").classList.toggle("hidden", f.audience.value !== "selected");
      f.onsubmit = async (ev) => { ev.preventDefault();
        try {
          if (cur) { await api("/announcements/" + cur.id, { method: "PATCH", body: body() }); await api(`/announcements/${cur.id}/send`, { method: "POST", body: {} }); editing = null; }
          else await api("/announcements", { method: "POST", body: body() });
          toast("Announcement sent."); notifyAnnouncementsChanged(); await draw(); } catch (e) { showFieldErrors(f, e); } };
      el.querySelector("#save-draft").onclick = async () => { try {
        if (cur) await api("/announcements/" + cur.id, { method: "PATCH", body: body() }); else await api("/announcements", { method: "POST", body: { ...body(), draft: true } });
        editing = null; toast("Draft saved. Only you can see it."); notifyAnnouncementsChanged(); await draw(); } catch (e) { showFieldErrors(f, e); } };
      el.querySelector("#cancel-edit")?.addEventListener("click", () => { editing = null; draw(); });
    }
    el.querySelectorAll("[data-edit]").forEach((b) => (b.onclick = () => { editing = Number(b.dataset.edit); draw(); }));
    el.querySelectorAll("[data-send]").forEach((b) => (b.onclick = async () => { if (!await confirmDialog("Send this announcement now?", "Send announcement")) return; try { await api(`/announcements/${b.dataset.send}/send`, { method: "POST", body: {} }); toast("Announcement sent."); notifyAnnouncementsChanged(); await draw(); } catch (e) { toast(e.message); } }));
    el.querySelectorAll("[data-rm]").forEach((b) => (b.onclick = async () => { if (!await confirmDialog("Delete this draft?", "Delete draft")) return; try { await api("/announcements/" + b.dataset.rm, { method: "DELETE", body: {} }); notifyAnnouncementsChanged(); await draw(); } catch (e) { toast(e.message); } }));
    el.querySelectorAll("[data-delete-ann]").forEach((b) => (b.onclick = async () => { if (!await confirmDialog("Delete this sent announcement for all recipients?", "Delete announcement")) return; try { await api("/announcements/" + b.dataset.deleteAnn, { method: "DELETE", body: {} }); toast("Announcement deleted."); notifyAnnouncementsChanged(); await draw(); } catch (e) { toast(e.message); } }));
    el.querySelectorAll("[data-read]").forEach((b) => (b.onclick = async () => { try { await api(`/announcements/${b.dataset.read}/read`, { method: "POST", body: {} }); notifyAnnouncementsChanged(); await draw(); } catch (e) { toast(e.message); } }));
    el.querySelectorAll("[data-clear]").forEach((b) => (b.onclick = async () => { try { await api(`/announcements/${b.dataset.clear}/clear`, { method: "POST", body: {} }); notifyAnnouncementsChanged(); await draw(); } catch (e) { toast(e.message); } }));
  }
  const onAnnChanged = () => { if (el.isConnected) draw(); else window.removeEventListener(ANNOUNCEMENTS_CHANGED, onAnnChanged); };
  window.addEventListener(ANNOUNCEMENTS_CHANGED, onAnnChanged);
  await draw();
}
