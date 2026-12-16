import { api, esc, fmtDate, fmtDateOnly, fmtRelativeTime, parseTimestamp, toast, showFieldErrors, ApiError, isVersionConflict, showVersionConflictDialog, drawer, confirmDialog, has, withButtonLoading, pager, money } from "./api.js";
import { getClients, getClient, getClientAgents, getClientChat } from "./dataLayer.js";
import { mountFilters, mountWaitlistLocationSelects, localizeLocationName, preloadLocationNames } from "./filters.js";
import { upgradeSelects } from "./ui.js";
import { currentLanguage, translateText } from "./i18n.js";
import { parseRouteParam, readInitialRouteParams, syncRouteUrl, saveRouteQueryMemory, openWhatsAppWithDraft } from "./routing.js";
import { createAvatar, createDataTable, createDataTableState } from "./components/index.js";
import { iconMarkup } from "./components/icons.js";
import { openViewingFormModal, openPostViewingModal, openPostViewingNextStepsModal, getPostViewingActions, formatBubbleCountdown } from "./viewings.js";
import { bindThousandsInputs, parseFormattedNumber } from "./number-format.js";

function extractPhoneInfo(obj) {
  if (!obj) return { hasPhone: false, phone: "", rawId: "" };
  if (obj.has_phone === false) {
    const raw = String(obj.raw_id || obj.phone || obj.display_phone || "").trim();
    const lidParts = raw.startsWith("lid:") ? raw.split(":") : null;
    const lidId = lidParts ? lidParts.slice(2).join(":") : "";
    const waMatch = /^WA-ID\s*\(([^)]+)\)$/.exec(raw);
    return { hasPhone: false, phone: "", rawId: waMatch ? waMatch[1].trim() : (lidId || raw) };
  }
  const disp = String(obj.display_phone || "").trim();
  if (/^\+?\d{7,13}$/.test(disp)) {
    return { hasPhone: true, phone: disp.startsWith("+") ? disp : `+${disp}`, rawId: "" };
  }
  const raw = String(obj.raw_id || obj.phone || disp).trim();
  if (!raw) return { hasPhone: false, phone: "", rawId: "" };
  if (raw.startsWith("lid:")) {
    return { hasPhone: false, phone: "", rawId: raw.split(":").slice(2).join(":") || raw };
  }
  const waMatch = /^WA-ID\s*\(([^)]+)\)$/.exec(raw);
  if (waMatch) {
    return { hasPhone: false, phone: "", rawId: waMatch[1].trim() };
  }
  if (/^\d{7,13}$/.test(raw)) {
    return { hasPhone: true, phone: `+${raw}`, rawId: "" };
  }
  return { hasPhone: false, phone: "", rawId: raw };
}

function clientDisplayName(c, tr, fallback = "Unnamed client") {
  const { hasPhone, phone } = extractPhoneInfo(c);
  const nm = String(c?.name || "").trim();
  if (nm) return nm;
  if (hasPhone && phone) return phone;
  const lbl = String(c?.label || "").trim();
  if (lbl && !/^WA-ID|^lid:|^\d{14,}$/.test(lbl)) return lbl;
  return tr ? tr(fallback) : fallback;
}

function isNameSameAsIdentifier(obj, name) {
  const nm = String(name || "").trim();
  if (!nm) return false;
  const { hasPhone, phone, rawId } = extractPhoneInfo(obj);
  if (hasPhone && phone) {
    const norm = (s) => String(s || "").replace(/[^\d+]/g, "").replace(/^\+/, "");
    const a = norm(nm);
    const b = norm(phone);
    return Boolean(a && b && a === b);
  }
  return Boolean(rawId && nm === rawId);
}

function renderPhoneOrIdHtml(obj, tr, { omitRawId = false } = {}) {
  const { hasPhone, phone, rawId } = extractPhoneInfo(obj);
  if (hasPhone && phone) {
    return `<bdi class="cl-phone">${esc(phone)}</bdi>`;
  }
  const copyBtn = rawId && !omitRawId
    ? ` <button type="button" class="cl-raw-id-btn code" data-copy-raw-id="${esc(rawId)}" title="${esc(tr("Click to copy ID"))}" aria-label="${esc(tr("Copy ID"))}"><bdi>${esc(rawId)}</bdi></button>`
    : "";
  return `<span class="cl-no-phone muted small">${esc(tr("No phone number"))}</span>${copyBtn}`;
}

function displayPhoneText(obj, tr) {
  const { hasPhone, phone } = extractPhoneInfo(obj);
  return hasPhone && phone ? phone : (tr ? tr("No phone number") : "No phone number");
}

function renderAgentIdentNode(agent) {
  if (!agent) return "—";
  const wrap = document.createElement("div");
  wrap.className = "ag-agent-ident cl-agent-ident";
  const av = createAvatar({ name: agent.name || agent.code || "?", size: 28 });
  const nameSpan = document.createElement("span");
  nameSpan.className = "ag-agent-name";
  nameSpan.innerHTML = `<span class="ag-agent-label"><bdi class="ag-agent-label-name">${esc(agent.name || "")}</bdi>${agent.code ? `<bdi class="ag-agent-label-code code muted">${esc(agent.code)}</bdi>` : ""}</span>`;
  wrap.append(av, nameSpan);
  return { node: wrap, text: `${agent.name || ""} ${agent.code || ""}`.trim() };
}

function bindCopyRawId(rootEl, tr) {
  if (!rootEl || rootEl.dataset.copyRawIdBound) return;
  rootEl.dataset.copyRawIdBound = "1";
  rootEl.addEventListener("click", (ev) => {
    const btn = ev.target?.closest?.("[data-copy-raw-id]");
    if (!btn) return;
    ev.preventDefault();
    ev.stopPropagation();
    const rawId = btn.dataset.copyRawId || "";
    if (!rawId) return;
    const notify = () => toast(tr("ID copied."));
    if (navigator.clipboard?.writeText) {
      navigator.clipboard.writeText(rawId).then(notify).catch(() => {});
    } else {
      notify();
    }
  });
}

function viewingStatusCell(v, tr) {
  if (v.status === "cancelled") {
    return { html: `<span class="badge archived">${esc(tr("Cancelled"))}</span>`, text: tr("Cancelled") };
  }
  if (v.awaiting_feedback) {
    return { html: `<span class="badge disabled">${esc(tr("Awaiting feedback"))}</span>`, text: tr("Awaiting feedback") };
  }
  if (v.status === "done" || (v.feedback_text || "").trim()) {
    return { html: `<span class="badge active">${esc(tr("Completed"))}</span>`, text: tr("Completed") };
  }
  return { html: `<span class="badge with-dot active">${esc(tr("Scheduled"))}</span>`, text: tr("Scheduled") };
}

function mountStaticDataTable(host, {
  tableId,
  columns,
  rows = [],
  rowKey = (r) => r.id,
  pageSize = 50,
  cardTitle = "",
  embedded = true,
  className = "",
  emptyMessage = "Nothing matches right now.",
  onRowClick = null,
} = {}) {
  const dtState = createDataTableState({
    columns,
    rowKey,
    storageKey: "",
    staticRows: rows,
    pageSize,
  });
  const dt = createDataTable({
    state: dtState,
    columns,
    rowKey,
    ariaLabel: cardTitle || tableId,
    cardTitle,
    searchable: false,
    columnToggle: false,
    paginationMode: "none",
    embedded,
    className,
    emptyMessage,
    onRowClick,
  });
  host.replaceChildren(dt.el);
  return { dt, dtState };
}

function openTransferClientModal(client, agentsList, { onDone } = {}) {
  const lang = currentLanguage();
  const tr = (txt) => translateText(txt, lang);
  const currentOwnerCode = client.owner_agent?.code || "";
  const activeAgents = (agentsList || []).filter((a) => a.code !== currentOwnerCode);

  const d = drawer({
    title: tr("Transfer client ownership"),
    body: `<form id="cl-transfer-form" novalidate class="form-narrow">
      <p class="muted small">${esc(tr("Past response-rate and message analytics stay attributed to the previous agent; only future activity counts for the new owner."))}</p>
      <div class="field">
        <label>${esc(tr("Client"))}</label>
        <div class="viewing-context-pill"><b dir="auto">${esc(clientDisplayName(client, tr))}</b> <span class="muted small">${renderPhoneOrIdHtml(client, tr)}</span></div>
      </div>
      <div class="field">
        <label for="f-transfer_agent">${esc(tr("New owning agent"))}</label>
        <select id="f-transfer_agent" name="agent" required>
          <option value="">${esc(tr("Select an agent…"))}</option>
          ${activeAgents.map((a) => `<option value="${esc(a.code)}">${esc(a.name)} (${esc(a.code)})</option>`).join("")}
        </select>
      </div>
    </form>`,
    footer: `<button type="button" class="btn" data-close>${esc(tr("Cancel"))}</button>
      <button type="submit" form="cl-transfer-form" class="btn primary" id="cl-transfer-submit">${esc(tr("Transfer ownership"))}</button>`,
  });

  const form = d.body.querySelector("#cl-transfer-form");
  const submitBtn = d.footer.querySelector("#cl-transfer-submit");
  upgradeSelects(form);

  form.onsubmit = async (ev) => {
    ev.preventDefault();
    const targetCode = form.agent.value;
    if (!targetCode) {
      showFieldErrors(form, { message: tr("Choose a target agent."), fields: { agent: "Choose a target agent." } });
      return;
    }
    const targetAgent = activeAgents.find((a) => a.code === targetCode);
    const targetLabel = targetAgent ? `${targetAgent.name} (${targetAgent.code})` : targetCode;
    const confirmed = await confirmDialog(
      lang === "ar"
        ? `نقل ملكية «${clientDisplayName(client, tr)}» إلى ${targetLabel}؟`
        : `Transfer ownership of ${clientDisplayName(client, tr)} to ${targetLabel}?`,
      tr("Transfer ownership"),
    );
    if (!confirmed) return;
    await withButtonLoading(submitBtn, async () => {
      try {
        const res = await api(`/clients/${client.id}/transfer`, { method: "POST", body: { agent: targetCode } });
        toast(tr("Client ownership transferred."));
        d.close();
        onDone?.(res);
      } catch (err) {
        if (err instanceof ApiError && err.fields && Object.keys(err.fields).length) showFieldErrors(form, err);
        else showFieldErrors(form, { message: err?.message || tr("Transfer failed."), fields: {} });
      }
    });
  };
  return d;
}

function openBulkTransferModal(agentsList, { initialFromCode = "", onDone } = {}) {
  const lang = currentLanguage();
  const tr = (txt) => translateText(txt, lang);

  const d = drawer({
    title: tr("Bulk transfer clients"),
    body: `<form id="cl-bulk-transfer-form" novalidate class="form-narrow">
      <p class="muted small">${esc(tr("Move all clients owned by one agent to another agent. One summary notification is sent to the owner; past analytics are never rewritten."))}</p>
      <div class="field">
        <label for="f-from_agent">${esc(tr("From agent"))}</label>
        <select id="f-from_agent" name="from_agent" required>
          <option value="">${esc(tr("Select source agent…"))}</option>
          ${(agentsList || []).map((a) => `<option value="${esc(a.code)}"${a.code === initialFromCode ? " selected" : ""}>${esc(a.name)} (${esc(a.code)})</option>`).join("")}
        </select>
      </div>
      <div class="field">
        <label for="f-to_agent">${esc(tr("To agent"))}</label>
        <select id="f-to_agent" name="to_agent" required>
          <option value="">${esc(tr("Select target agent…"))}</option>
          ${(agentsList || []).map((a) => `<option value="${esc(a.code)}">${esc(a.name)} (${esc(a.code)})</option>`).join("")}
        </select>
      </div>
    </form>`,
    footer: `<button type="button" class="btn" data-close>${esc(tr("Cancel"))}</button>
      <button type="submit" form="cl-bulk-transfer-form" class="btn primary" id="cl-bulk-submit">${esc(tr("Transfer all clients"))}</button>`,
  });

  const form = d.body.querySelector("#cl-bulk-transfer-form");
  const submitBtn = d.footer.querySelector("#cl-bulk-submit");
  upgradeSelects(form);

  form.onsubmit = async (ev) => {
    ev.preventDefault();
    const from_agent = form.from_agent.value;
    const to_agent = form.to_agent.value;
    if (!from_agent || !to_agent || from_agent === to_agent) {
      showFieldErrors(form, {
        message: tr("Choose two different agents."),
        fields: { to_agent: "Source and destination agents must differ." },
      });
      return;
    }
    const ok = await confirmDialog(`Transfer all clients from ${from_agent} to ${to_agent}?`, "Transfer all clients");
    if (!ok) return;
    await withButtonLoading(submitBtn, async () => {
      try {
        const res = await api("/clients/bulk-transfer", { method: "POST", body: { from_agent, to_agent } });
        toast(tr(`Transferred ${res.count || 0} client(s).`));
        d.close();
        onDone?.(res);
      } catch (err) {
        if (err instanceof ApiError && err.fields && Object.keys(err.fields).length) showFieldErrors(form, err);
        else showFieldErrors(form, { message: err?.message || tr("Bulk transfer failed."), fields: {} });
      }
    });
  };
  return d;
}

function buildViewingRowActions(v, isManager, tr, onRefresh) {
  const wrap = document.createElement("div");
  wrap.className = "row viewing-row-actions";

  if (v.can_submit_feedback) {
    const fbBtn = document.createElement("button");
    fbBtn.type = "button";
    fbBtn.className = `btn small${v.awaiting_feedback ? " primary" : ""}`;
    fbBtn.textContent = tr("Add viewing notes & finish");
    fbBtn.onclick = () => openPostViewingModal(v, { onSaved: onRefresh });
    wrap.appendChild(fbBtn);
  }
  if (v.can_edit) {
    const editBtn = document.createElement("button");
    editBtn.type = "button";
    editBtn.className = "btn small";
    editBtn.textContent = tr("Edit");
    editBtn.onclick = () => openViewingFormModal({ initialViewing: v, isManager, onSaved: onRefresh });
    wrap.appendChild(editBtn);
  }
  if (v.can_cancel) {
    const cancelBtn = document.createElement("button");
    cancelBtn.type = "button";
    cancelBtn.className = "btn small danger";
    cancelBtn.textContent = tr("Cancel");
    cancelBtn.onclick = async () => {
      const ok = await confirmDialog("Cancel this scheduled viewing?", "Cancel viewing");
      if (!ok) return;
      await api(`/viewings/${v.id}/cancel`, { method: "POST" });
      toast(tr("Viewing cancelled."));
      window.dispatchEvent(new CustomEvent("mm:viewings-updated"));
      onRefresh?.();
    };
    wrap.appendChild(cancelBtn);
  }
  return wrap;
}

function fmtShortTime(iso, lang) {
  if (!iso) return "";
  const d = parseTimestamp(iso);
  if (Number.isNaN(d.getTime())) return "";
  const locale = lang === "ar" ? "ar-EG-u-nu-latn" : "en-EG";
  return d.toLocaleTimeString(locale, { timeZone: "Africa/Cairo", hour: "numeric", minute: "2-digit", hour12: true });
}

function cairoDayKey(iso) {
  if (!iso) return "";
  const d = parseTimestamp(iso);
  if (Number.isNaN(d.getTime())) return "";
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: "Africa/Cairo",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(d);
}

function renderPropertyMetaHtml(prop, tr) {
  if (!prop) return `<span class="muted small">${esc(tr("No property"))}</span>`;
  const codeHtml = prop.href
    ? `<a class="pill-link" href="${esc(prop.href)}">${esc(prop.code)}</a>`
    : `<span class="code">${esc(prop.code)}</span>`;
  return `${codeHtml}${prop.title ? ` <span class="muted small cl-v-prop-title" dir="auto">${esc(prop.title)}</span>` : ""}`;
}

function mountInlinePostViewingForm(hostEl, viewing, { lang, tr, onSaved } = {}) {
  const actions = getPostViewingActions();
  if (!actions.length) return;
  let selectedKey = actions[0].key;
  let activeController = null;

  const wrap = document.createElement("div");
  wrap.className = "cl-inline-feedback";

  const tabsRow = document.createElement("div");
  tabsRow.className = "viewing-outcome-tabs";
  const form = document.createElement("form");
  form.noValidate = true;
  form.className = "cl-inline-fb-form";
  const fieldsHost = document.createElement("div");
  const foot = document.createElement("div");
  foot.className = "cl-inline-fb-foot";
  const submitBtn = document.createElement("button");
  submitBtn.type = "submit";
  submitBtn.className = "btn primary small";
  foot.appendChild(submitBtn);
  form.append(fieldsHost, foot);

  function renderSelected() {
    const act = actions.find((a) => a.key === selectedKey) || actions[0];
    if (!act) return;
    tabsRow.replaceChildren();
    tabsRow.hidden = actions.length <= 1;
    if (actions.length > 1) {
      for (const a of actions) {
        const b = document.createElement("button");
        b.type = "button";
        b.className = `btn small viewing-chip${a.key === act.key ? " is-active" : ""}`;
        b.textContent = tr(a.label);
        b.onclick = () => { selectedKey = a.key; renderSelected(); };
        tabsRow.appendChild(b);
      }
    }
    fieldsHost.replaceChildren();
    activeController = act.render({ viewing, container: fieldsHost, lang });
    // Ensure unique textarea IDs when multiple awaiting-feedback viewings exist on one page
    const ta = fieldsHost.querySelector("#f-feedback_text");
    const lbl = fieldsHost.querySelector('label[for="f-feedback_text"]');
    if (ta) {
      const uid = `f-feedback_text-${viewing.id}`;
      ta.id = uid;
      ta.rows = 3;
      if (lbl) lbl.htmlFor = uid;
    }
    submitBtn.textContent = tr(act.key === "feedback" ? "Save feedback" : "Save");
  }

  form.onsubmit = async (ev) => {
    ev.preventDefault();
    const act = actions.find((a) => a.key === selectedKey) || actions[0];
    if (!act || !activeController) return;
    const fieldErrs = activeController.validate?.();
    if (fieldErrs && Object.keys(fieldErrs).length) {
      showFieldErrors(form, { message: tr(Object.values(fieldErrs)[0] || "Check the highlighted fields."), fields: fieldErrs });
      return;
    }
    const payload = activeController.getPayload?.() || {};
    await withButtonLoading(submitBtn, async () => {
      try {
        const res = await act.save({ viewing, payload, apiFn: api });
        toast(tr(act.key === "feedback" ? "Viewing feedback saved." : "Saved."));
        window.dispatchEvent(new CustomEvent("mm:viewings-updated"));
        onSaved?.();
        if (act.key === "feedback") {
          openPostViewingNextStepsModal({ viewing: res || viewing, onDone: onSaved });
        }
      } catch (err) {
        if (err instanceof ApiError && err.fields && Object.keys(err.fields).length) showFieldErrors(form, err);
        else showFieldErrors(form, { message: err?.message || tr("Could not save."), fields: {} });
      }
    });
  };

  renderSelected();
  if (actions.length > 1) wrap.appendChild(tabsRow);
  wrap.appendChild(form);
  hostEl.replaceChildren(wrap);
}

function renderViewingsSection(hostEl, client, { isManager, lang, tr, onSchedule, onRefresh } = {}) {
  const viewings = Array.isArray(client.viewings) ? client.viewings : [];
  hostEl.replaceChildren();

  if (!viewings.length) {
    const empty = document.createElement("div");
    empty.className = "cl-empty-viewings";
    empty.innerHTML = `<p class="muted small">${esc(tr("No viewings scheduled for this client yet."))}</p>`;
    if (client.can_schedule_viewing) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "btn primary small";
      btn.innerHTML = `${iconMarkup("clock", { className: "mm-inline-ic" })} ${esc(tr("Schedule viewing"))}`;
      btn.onclick = () => onSchedule?.();
      empty.appendChild(btn);
    }
    hostEl.appendChild(empty);
    return;
  }

  const awaiting = viewings.filter((v) => v.awaiting_feedback);
  const upcoming = viewings
    .filter((v) => v.status === "scheduled" && !v.awaiting_feedback)
    .sort((a, b) => String(a.scheduled_at || "").localeCompare(String(b.scheduled_at || "")));
  const past = viewings.filter((v) => v.status === "done" || v.status === "cancelled");

  const stack = document.createElement("div");
  stack.className = "cl-viewings-stack";

  // 1. Awaiting feedback (amber inline feedback cards)
  for (const v of awaiting) {
    const card = document.createElement("article");
    card.className = "cl-v-card is-awaiting";
    card.dataset.viewingId = String(v.id);

    const head = document.createElement("div");
    head.className = "cl-v-card-head";
    const meta = document.createElement("div");
    meta.className = "cl-v-card-meta";
    meta.innerHTML = `<div class="cl-v-time-row">
        <span class="cl-v-time">${esc(fmtDate(v.scheduled_at))}</span>
        <span class="badge warning">${esc(tr("Awaiting feedback"))}</span>
      </div>
      <div class="cl-v-sub-row">${renderPropertyMetaHtml(v.property, tr)}</div>`;
    const agentWrap = document.createElement("div");
    agentWrap.className = "cl-v-agent";
    const agNode = renderAgentIdentNode(v.agent);
    if (agNode?.node) agentWrap.appendChild(agNode.node);
    head.append(meta, agentWrap);
    card.appendChild(head);

    if (v.can_submit_feedback) {
      const fbHost = document.createElement("div");
      fbHost.className = "cl-v-inline-fb-host";
      mountInlinePostViewingForm(fbHost, v, { lang, tr, onSaved: onRefresh });
      card.appendChild(fbHost);
    } else {
      const note = document.createElement("p");
      note.className = "muted small cl-v-awaiting-note";
      note.textContent = tr("Waiting for the assigned agent to record feedback.");
      card.appendChild(note);
    }
    stack.appendChild(card);
  }

  // 2. Upcoming scheduled viewings
  for (const v of upcoming) {
    const cd = formatBubbleCountdown(v.scheduled_at, 0, lang);
    const card = document.createElement("article");
    card.className = "cl-v-card is-upcoming";
    card.dataset.viewingId = String(v.id);

    const head = document.createElement("div");
    head.className = "cl-v-card-head";
    const meta = document.createElement("div");
    meta.className = "cl-v-card-meta";
    meta.innerHTML = `<div class="cl-v-time-row">
        <span class="cl-v-time">${esc(fmtDate(v.scheduled_at))}</span>
        <span class="badge with-dot active">${esc(cd?.label || tr("Scheduled"))}</span>
      </div>
      <div class="cl-v-sub-row">${renderPropertyMetaHtml(v.property, tr)}</div>`;
    const right = document.createElement("div");
    right.className = "cl-v-card-right";
    const agNode = renderAgentIdentNode(v.agent);
    if (agNode?.node) right.appendChild(agNode.node);

    const actionsRow = document.createElement("div");
    actionsRow.className = "cl-v-actions";
    if (v.can_edit) {
      const editBtn = document.createElement("button");
      editBtn.type = "button";
      editBtn.className = "btn small";
      editBtn.textContent = tr("Edit");
      editBtn.onclick = () => openViewingFormModal({ initialViewing: v, isManager, onSaved: onRefresh });
      actionsRow.appendChild(editBtn);
    }
    if (v.can_cancel) {
      const cancelBtn = document.createElement("button");
      cancelBtn.type = "button";
      cancelBtn.className = "btn small danger";
      cancelBtn.textContent = tr("Cancel");
      cancelBtn.onclick = async () => {
        const ok = await confirmDialog("Cancel this scheduled viewing?", "Cancel viewing");
        if (!ok) return;
        await api(`/viewings/${v.id}/cancel`, { method: "POST" });
        toast(tr("Viewing cancelled."));
        window.dispatchEvent(new CustomEvent("mm:viewings-updated"));
        onRefresh?.();
      };
      actionsRow.appendChild(cancelBtn);
    }
    if (actionsRow.childElementCount) right.appendChild(actionsRow);
    head.append(meta, right);
    card.appendChild(head);
    stack.appendChild(card);
  }

  // 3. Past viewings (compact list)
  if (past.length) {
    const pastWrap = document.createElement("div");
    pastWrap.className = "cl-past-section";
    if (awaiting.length || upcoming.length) {
      const lbl = document.createElement("div");
      lbl.className = "cl-sub-label muted small";
      lbl.textContent = tr("Past viewings");
      pastWrap.appendChild(lbl);
    }
    const list = document.createElement("div");
    list.className = "cl-past-list";
    for (const v of past) {
      const row = document.createElement("div");
      row.className = "cl-past-row";
      row.dataset.viewingId = String(v.id);

      const top = document.createElement("div");
      top.className = "cl-past-top";
      const left = document.createElement("div");
      left.className = "cl-past-meta";
      const stCell = viewingStatusCell(v, tr);
      left.innerHTML = `<span class="cl-past-date" title="${esc(fmtDate(v.scheduled_at))}">${esc(fmtDate(v.scheduled_at))}</span>
        ${stCell.html}
        <span class="cl-past-prop">${renderPropertyMetaHtml(v.property, tr)}</span>`;
      const agHolder = document.createElement("div");
      agHolder.className = "cl-past-agent";
      const agNode = renderAgentIdentNode(v.agent);
      if (agNode?.node) agHolder.appendChild(agNode.node);
      top.append(left, agHolder);
      row.appendChild(top);

      if ((v.feedback_text || "").trim()) {
        const fb = document.createElement("div");
        fb.className = "cl-past-feedback";
        fb.dir = "auto";
        fb.textContent = v.feedback_text.trim();
        row.appendChild(fb);
      }
      list.appendChild(row);
    }
    pastWrap.appendChild(list);
    stack.appendChild(pastWrap);
  }

  hostEl.appendChild(stack);
}

function formatMarkerText(mk, lang, tr) {
  if (mk.kind === "transfer") {
    return lang === "ar"
      ? `تم نقل الملكية من ${mk.from_agent} إلى ${mk.to_agent}`
      : `Ownership transferred from ${mk.from_agent} to ${mk.to_agent}`;
  }
  const when = mk.scheduled_at ? fmtDate(mk.scheduled_at) : "";
  const ag = mk.assigned_agent ? ` · ${mk.assigned_agent}` : "";
  if (mk.kind === "viewing_create") {
    return lang === "ar"
      ? `تم حجز معاينة${when ? ` ليوم ${when}` : ""}${ag}`
      : `Viewing scheduled${when ? ` for ${when}` : ""}${ag}`;
  }
  if (mk.kind === "viewing_update") {
    return lang === "ar"
      ? `تم تعديل المعاينة${when ? ` (${when})` : ""}${ag}`
      : `Viewing updated${when ? ` (${when})` : ""}${ag}`;
  }
  if (mk.kind === "viewing_cancel") {
    return lang === "ar"
      ? `تم إلغاء المعاينة${when ? ` (${when})` : ""}${ag}`
      : `Viewing cancelled${when ? ` (${when})` : ""}${ag}`;
  }
  return tr("Event");
}

function mountClientChatPanel(sectionEl, client, { lang, tr } = {}) {
  const viewport = sectionEl.querySelector("#cl-chat-viewport");
  const singleNote = sectionEl.querySelector("#cl-chat-single-note");
  const openBtn = sectionEl.querySelector("#cl-chat-open-btn");
  const toggleBtn = sectionEl.querySelector("#cl-chat-toggle-btn");
  if (!viewport) return;

  if (toggleBtn) {
    toggleBtn.addEventListener("click", () => {
      const expanded = sectionEl.classList.toggle("is-mobile-expanded");
      toggleBtn.setAttribute("aria-expanded", String(expanded));
      toggleBtn.textContent = tr(expanded ? "Collapse" : "Expand");
      if (expanded) {
        requestAnimationFrame(() => { viewport.scrollTop = viewport.scrollHeight; });
      }
    });
  }

  if (!client.can_view_chat) {
    viewport.innerHTML = `<div class="cl-chat-empty muted small">${esc(tr("Chat not available"))}</div>`;
    return;
  }

  let messages = [];
  let markers = [];
  let hasMore = false;
  let nextBefore = null;
  let loadingOlder = false;
  const seenMsgIds = new Set();
  const seenMarkerIds = new Set();

  function renderTimeline({ preserveScroll = false, scrollToBottom = false } = {}) {
    const prevHeight = viewport.scrollHeight;
    const prevTop = viewport.scrollTop;

    const combined = [
      ...messages.map((m) => ({ _type: "msg", ts: m.timestamp || "", ord: m.id || 0, data: m })),
      ...markers.map((mk) => ({ _type: "marker", ts: mk.timestamp || "", ord: Number.MAX_SAFE_INTEGER, data: mk })),
    ].sort((a, b) => {
      const cmp = String(a.ts).localeCompare(String(b.ts));
      if (cmp !== 0) return cmp;
      if (a._type !== b._type) return a._type === "msg" ? -1 : 1;
      return a.ord - b.ord;
    });

    if (!combined.length) {
      viewport.innerHTML = `<div class="cl-chat-empty muted small">${esc(tr("No messages recorded for this client yet."))}</div>`;
      return;
    }

    const frag = document.createDocumentFragment();
    if (hasMore) {
      const loadBanner = document.createElement("div");
      loadBanner.className = "cl-chat-load-more muted small";
      loadBanner.textContent = tr(loadingOlder ? "Loading older messages…" : "Scroll up to load older messages");
      frag.appendChild(loadBanner);
    }

    let lastDay = "";
    let lastAgentKey = null;

    for (const item of combined) {
      const day = cairoDayKey(item.ts);
      if (day && day !== lastDay) {
        lastDay = day;
        const sep = document.createElement("div");
        sep.className = "cl-chat-date-sep";
        sep.innerHTML = `<span>${esc(fmtDateOnly(item.ts))}</span>`;
        frag.appendChild(sep);
      }

      if (item._type === "marker") {
        const mk = item.data;
        const elMk = document.createElement("div");
        elMk.className = `cl-chat-event-marker is-${mk.kind}`;
        elMk.dataset.markerKind = mk.kind;
        elMk.innerHTML = `<span title="${esc(fmtDate(mk.timestamp))}">${esc(formatMarkerText(mk, lang, tr))}</span>`;
        frag.appendChild(elMk);
        continue;
      }

      const m = item.data;
      const ag = m.agent;
      const agKey = ag ? `${ag.code || ag.id}` : "__none__";
      if (agKey !== lastAgentKey && ag) {
        lastAgentKey = agKey;
        const div = document.createElement("div");
        div.className = `cl-chat-agent-divider${m.is_conflict_conv ? " is-conflict" : ""}`;
        div.dataset.agentCode = ag.code || "";
        const label = lang === "ar"
          ? `محادثة مع ${ag.name} (${ag.code})`
          : `Chat with ${ag.name} (${ag.code})`;
        div.innerHTML = `<span>${esc(label)}</span>`;
        frag.appendChild(div);
      }

      const row = document.createElement("div");
      row.className = `cl-chat-row ${m.direction === "out" ? "is-out" : "is-in"}`;
      const bubble = document.createElement("div");
      bubble.className = `mm-bubble mm-bubble--compact cl-chat-bubble ${m.direction === "out" ? "mm-out out" : "mm-in in"}`;

      if (Array.isArray(m.media) && m.media.length) {
        const chipsWrap = document.createElement("div");
        chipsWrap.className = "cl-chat-media-chips";
        for (const chip of m.media) {
          const a = document.createElement("a");
          a.className = "cl-media-chip";
          a.href = m.conv_link || client.chat_link || "#whatsapp";
          a.title = chip.filename || tr("Open in WhatsApp");
          a.innerHTML = `<span>${esc(tr(chip.label || "Document"))}</span>${chip.filename ? `<span class="cl-media-chip-name muted">${esc(chip.filename)}</span>` : ""}`;
          chipsWrap.appendChild(a);
        }
        bubble.appendChild(chipsWrap);
      }

      if ((m.body || "").trim()) {
        const txt = document.createElement("div");
        txt.className = "cl-chat-text";
        txt.dir = "auto";
        txt.textContent = m.body;
        bubble.appendChild(txt);
      }

      const meta = document.createElement("div");
      meta.className = "cl-chat-meta";
      meta.title = fmtDate(m.timestamp);
      const timeSpan = document.createElement("span");
      timeSpan.textContent = fmtShortTime(m.timestamp, lang);
      meta.appendChild(timeSpan);
      if (m.direction === "out") {
        const tickSpan = document.createElement("span");
        const st = String(m.status || "").toLowerCase();
        tickSpan.className = `cl-chat-ticks${st === "read" ? " is-read" : st === "failed" ? " is-failed" : ""}`;
        tickSpan.textContent = st === "read" || st === "delivered" ? " ✓✓" : st === "failed" ? " !" : st === "pending" ? " 🕒" : " ✓";
        meta.appendChild(tickSpan);
      }
      bubble.appendChild(meta);

      row.appendChild(bubble);
      frag.appendChild(row);
    }

    viewport.replaceChildren(frag);
    if (scrollToBottom) {
      viewport.scrollTop = viewport.scrollHeight;
    } else if (preserveScroll) {
      viewport.scrollTop = prevTop + (viewport.scrollHeight - prevHeight);
    }
  }

  async function loadPage({ cursor = null, isInitial = false } = {}) {
    if (loadingOlder) return;
    loadingOlder = true;
    if (!isInitial) renderTimeline({ preserveScroll: true });
    try {
      const qs = new URLSearchParams({ limit: "50" });
      if (cursor) qs.set("before", cursor);
      const res = await getClientChat(client.id, qs);
      if (!viewport.isConnected) return;

      if (singleNote) {
        singleNote.hidden = !res.single_session_only;
      }
      if (openBtn && res.chat_link && !openBtn.getAttribute("href")) {
        openBtn.setAttribute("href", res.chat_link);
        openBtn.hidden = false;
      }

      const incomingMsgs = (res.messages || []).filter((m) => !seenMsgIds.has(m.id));
      incomingMsgs.forEach((m) => seenMsgIds.add(m.id));
      const incomingMks = (res.markers || []).filter((mk) => !seenMarkerIds.has(mk.id));
      incomingMks.forEach((mk) => seenMarkerIds.add(mk.id));

      messages = isInitial ? incomingMsgs : [...incomingMsgs, ...messages];
      markers = isInitial ? incomingMks : [...incomingMks, ...markers];
      hasMore = Boolean(res.has_more);
      nextBefore = res.next_before || null;
      loadingOlder = false;
      renderTimeline({ preserveScroll: !isInitial, scrollToBottom: isInitial });
    } catch (err) {
      loadingOlder = false;
      if (err instanceof ApiError && err.status === 403) {
        viewport.innerHTML = `<div class="cl-chat-empty muted small">${esc(tr("Chat not available"))}</div>`;
      } else if (isInitial) {
        viewport.innerHTML = `<div class="cl-chat-empty muted small">${esc(err?.message || tr("Chat not available"))}</div>`;
      }
    }
  }

  viewport.addEventListener("scroll", () => {
    if (viewport.scrollTop <= 48 && hasMore && !loadingOlder && nextBefore) {
      loadPage({ cursor: nextBefore, isInitial: false });
    }
  }, { passive: true });

  viewport.innerHTML = `<div class="cl-chat-empty muted small">${esc(tr("Loading…"))}</div>`;
  loadPage({ isInitial: true });
}

async function renderClientDetail(el, ctx, clientId) {
  const user = ctx.state.user;
  const lang = currentLanguage();
  const tr = (txt) => translateText(txt, lang);
  const isManager = has(user, "clients.manage_all");

  const [detailRes, agentsRes] = await Promise.all([
    getClient(clientId),
    isManager ? getClientAgents().catch(() => ({ agents: [] })) : Promise.resolve({ agents: [] }),
  ]);
  if (!el.isConnected) return;

  const c = detailRes.client;
  const isRestricted = Boolean(c.restricted);
  const agentsList = agentsRes?.agents || [];
  const reload = () => renderClientDetail(el, ctx, clientId);

  const openSchedule = () => openViewingFormModal({
    client: c,
    agentCode: c.owner_agent?.code || user.code,
    isManager,
    onSaved: reload,
  });

  const msgCounts = c.messages_counts || { in: 0, out: 0, total: 0 };
  const nextViewingHtml = c.next_viewing?.scheduled_at
    ? `<div class="cl-kpi-sub muted small" title="${esc(fmtDate(c.next_viewing.scheduled_at))}">${esc(tr("Next"))}: ${esc(fmtDate(c.next_viewing.scheduled_at))}</div>`
    : "";

  const formatNotesMeta = (info) => {
    if (!info || !info.at) return "";
    const by = info.by_name || info.by_code || "";
    return lang === "ar"
      ? `آخر تعديل بواسطة ${by} في ${fmtDate(info.at)}`
      : `Last edited by ${by} at ${fmtDate(info.at)}`;
  };

  const detailName = clientDisplayName(c, tr, "Client");
  const detailSameId = isNameSameAsIdentifier(c, detailName);
  const detailHasPhone = extractPhoneInfo(c).hasPhone;
  const showDetailIdentSub = !(detailSameId && detailHasPhone);

  el.innerHTML = `<div class="cl-detail-page${isRestricted ? " is-restricted" : ""}${!isRestricted && c.can_schedule_viewing ? " has-mobile-bar" : ""}">
    <header class="page-head cl-detail-head">
      <div class="cl-detail-ident">
        <a class="btn small" href="#clients">${iconMarkup("back", { flipRtl: true })} ${esc(tr("Clients"))}</a>
        <span id="cl-avatar-host"></span>
        <div class="cl-detail-title-col">
          <h2 dir="auto">${esc(detailName)}</h2>
          ${(showDetailIdentSub || (!isRestricted && c.owner_agent)) ? `<div class="cl-detail-sub">
            ${showDetailIdentSub ? `<span class="cl-detail-ident-phone">${renderPhoneOrIdHtml(c, tr, { omitRawId: detailSameId })}</span>` : ""}
            ${showDetailIdentSub && !isRestricted && c.owner_agent ? `<span class="cl-detail-sep muted" aria-hidden="true">·</span>` : ""}
            ${!isRestricted && c.owner_agent ? `<span id="cl-owner-agent-host"></span>` : ""}
          </div>` : ""}
        </div>
      </div>
      ${!isRestricted ? `<div class="row cl-detail-actions" id="cl-detail-actions">
        ${c.can_schedule_viewing ? `<button type="button" class="btn primary" id="cl-schedule-btn">${iconMarkup("clock", { className: "mm-inline-ic" })} ${esc(tr("Schedule viewing"))}</button>` : ""}
        ${c.can_transfer ? `<details class="cl-more-menu" id="cl-more-menu">
          <summary class="btn" aria-label="${esc(tr("More actions"))}">&hellip;</summary>
          <div class="menu cl-more-dropdown">
            <button type="button" class="cl-menu-item" id="cl-transfer-btn">${esc(tr("Transfer ownership"))}</button>
          </div>
        </details>` : ""}
      </div>` : ""}
    </header>

    ${!isRestricted ? `<section class="cl-kpi-strip" aria-label="${esc(tr("Client summary"))}">
      <div class="cl-kpi-item" title="${esc(c.first_contact_at ? fmtDate(c.first_contact_at) : "")}">
        <div class="cl-kpi-label">${esc(tr("First contact"))}</div>
        <div class="cl-kpi-val">${c.first_contact_at ? esc(fmtDateOnly(c.first_contact_at)) : "—"}</div>
      </div>
      <div class="cl-kpi-item" title="${esc(c.last_message_at ? fmtDate(c.last_message_at) : "")}">
        <div class="cl-kpi-label">${esc(tr("Last message"))}</div>
        <div class="cl-kpi-val">${c.last_message_at ? esc(fmtRelativeTime(c.last_message_at)) : "—"}</div>
      </div>
      <div class="cl-kpi-item" title="${esc(tr("Incoming / Outgoing"))}">
        <div class="cl-kpi-label">${esc(tr("Messages"))}</div>
        <div class="cl-kpi-val code"><bdi>${esc(String(msgCounts.in))} / ${esc(String(msgCounts.out))}</bdi></div>
        <div class="cl-kpi-sub muted small">${esc(tr("In / Out"))}</div>
      </div>
      <div class="cl-kpi-item">
        <div class="cl-kpi-label">${esc(tr("Viewings"))}</div>
        <div class="cl-kpi-val code">${esc(String((c.viewings || []).length))}</div>
        ${nextViewingHtml}
      </div>
      <div class="cl-kpi-item">
        <div class="cl-kpi-label">${esc(tr("Property inquiries"))}</div>
        <div class="cl-kpi-val code">${esc(String(c.inquiries_count ?? (c.property_inquiries || []).length))}</div>
      </div>
    </section>` : ""}

    <div class="cl-workspace-grid${isRestricted ? " is-single" : ""}">
      <section class="card cl-viewings-section">
        <div class="cl-sec-head">
          <h3>${esc(tr("Viewings & feedback"))}</h3>
        </div>
        <div id="cl-viewings-host"></div>
      </section>

      ${!isRestricted ? `<section class="card cl-notes-section">
        <div class="cl-sec-head">
          <h3>${esc(tr("Notes"))}</h3>
          <span class="cl-notes-status muted small" id="cl-notes-status"></span>
        </div>
        <form id="cl-notes-form" novalidate>
          <div class="field">
            <label for="cl-notes-input" class="sr-only">${esc(tr("Client notes"))}</label>
            <textarea id="cl-notes-input" name="notes" rows="6" placeholder="${esc(tr("Add private notes about this client…"))}">${esc(c.notes || "")}</textarea>
          </div>
          <div class="cl-notes-foot">
            <span class="muted small cl-notes-meta" id="cl-notes-meta">${esc(formatNotesMeta(c.notes_last_edited))}</span>
            <button type="submit" class="btn primary small" id="cl-notes-save" disabled>${esc(tr("Save"))}</button>
          </div>
        </form>
      </section>` : ""}
    </div>

    ${!isRestricted ? `<section class="card cl-wl-card" id="cl-wl-section">
      <div class="cl-sec-head">
        <h3>${esc(tr("Waitlist"))}</h3>
        ${c.can_edit_notes ? `<button type="button" class="btn small" id="cl-wl-edit-btn">${esc((c.waitlist || []).length ? tr("Edit waitlist") : tr("Add to waitlist"))}</button>` : ""}
      </div>
      <div id="cl-wl-host"></div>
    </section>

    <section class="card cl-chat-section" id="cl-chat-section">
      <div class="cl-sec-head cl-chat-head">
        <div class="cl-chat-title-wrap">
          <h3>${esc(tr("Chat history"))}</h3>
          <span class="muted small" id="cl-chat-single-note" hidden>${esc(tr("Single session (phone number unavailable)"))}</span>
        </div>
        <div class="cl-chat-head-actions">
          ${c.chat_link ? `<a class="btn small" id="cl-chat-open-btn" href="${esc(c.chat_link)}">${iconMarkup("whatsapp", { className: "mm-inline-ic" })} ${esc(tr("Open in WhatsApp"))}</a>` : `<a class="btn small" id="cl-chat-open-btn" hidden>${iconMarkup("whatsapp", { className: "mm-inline-ic" })} ${esc(tr("Open in WhatsApp"))}</a>`}
          <button type="button" class="btn small cl-chat-toggle" id="cl-chat-toggle-btn" aria-expanded="false">${esc(tr("Expand"))}</button>
        </div>
      </div>
      <div class="cl-chat-viewport" id="cl-chat-viewport" role="log" aria-live="off"></div>
    </section>

    <section class="card cl-inquiries-section">
      <div class="cl-sec-head"><h3>${esc(tr("Property inquiries"))}</h3></div>
      <div id="cl-inquiries-host"></div>
    </section>

    ${isManager && (c.conflicts || []).length ? `<section class="card cl-conflicts-card">
      <div class="cl-sec-head"><h3>${esc(tr("Cross-agent conflicts"))}</h3></div>
      <div id="cl-conflicts-host"></div>
    </section>` : ""}

    ${c.can_schedule_viewing ? `<div class="cl-mobile-sticky-bar">
      <button type="button" class="btn primary block" id="cl-mobile-schedule-btn">${iconMarkup("clock", { className: "mm-inline-ic" })} ${esc(tr("Schedule viewing"))}</button>
    </div>` : ""}` : ""}
  </div>`;

  bindCopyRawId(el, tr);
  el.querySelector("#cl-avatar-host")?.appendChild(createAvatar({
    name: clientDisplayName(c, tr, "#"),
    phone: extractPhoneInfo(c).phone || extractPhoneInfo(c).rawId || "",
    src: c.avatar_url || "",
    size: 40,
  }));

  if (!isRestricted && c.owner_agent) {
    const agHost = el.querySelector("#cl-owner-agent-host");
    const agNode = renderAgentIdentNode(c.owner_agent);
    if (agHost && agNode?.node) agHost.appendChild(agNode.node);
  }

  el.querySelector("#cl-schedule-btn")?.addEventListener("click", openSchedule);
  el.querySelector("#cl-mobile-schedule-btn")?.addEventListener("click", openSchedule);

  const moreMenu = el.querySelector("#cl-more-menu");
  el.querySelector("#cl-transfer-btn")?.addEventListener("click", () => {
    if (moreMenu) moreMenu.open = false;
    openTransferClientModal(c, agentsList, { onDone: reload });
  });

  // Viewings & feedback section (rendered for both full and restricted views)
  const viewingsHost = el.querySelector("#cl-viewings-host");
  renderViewingsSection(viewingsHost, c, {
    isManager,
    lang,
    tr,
    onSchedule: openSchedule,
    onRefresh: reload,
  });

  if (isRestricted) return;

  // Waitlist section (shows requirements, Fulfilled/Not fulfilled badge, matched properties, and Send button)
  const wlHost = el.querySelector("#cl-wl-host");
  const renderClientWaitlist = (items) => {
    if (!wlHost) return;
    const list = Array.isArray(items) ? items : [];
    if (!list.length) {
      wlHost.innerHTML = `<div class="empty">${esc(lang === "ar" ? "هذا العميل غير مضاف لقائمة الانتظار حالياً." : "This client has no waitlist criteria yet.")}</div>`;
      return;
    }
    wlHost.innerHTML = `<div class="cl-wl-list">${list.map((req) => {
      const badgeHtml = req.fulfilled
        ? `<span class="badge active">${esc(lang === "ar" ? `مُحقَّق (${req.match_count})` : `Fulfilled (${req.match_count})`)}</span>`
        : `<span class="badge disabled">${esc(lang === "ar" ? "غير محقق بعد" : "Not fulfilled yet")}</span>`;
      const locParts = [localizeLocationName(req.governorate || ""), localizeLocationName(req.district || "")].filter(Boolean);
      const budgetStr = (req.budget_min != null || req.budget_max != null)
        ? `${req.budget_min != null ? money(req.budget_min, req.currency) : tr("Any")} – ${req.budget_max != null ? money(req.budget_max, req.currency) : tr("Any")}`
        : "";
      const metaBits = [
        locParts.join(" — "),
        budgetStr,
        req.property_type ? translateText(req.property_type, lang) : "",
        req.intent === "rent" ? tr("For rent") : "",
      ].filter(Boolean);
      const matchesHtml = req.fulfilled && Array.isArray(req.matching_properties) && req.matching_properties.length
        ? `<div class="cl-wl-matches">${req.matching_properties.map((mp) => {
            const mpLoc = [localizeLocationName(mp.city || ""), mp.address || ""].filter(Boolean).join(" — ");
            const mpMeta = [mpLoc, mp.price != null ? money(mp.price, mp.currency) : ""].filter(Boolean).join(" · ");
            return `<div class="cl-wl-match-row">
              <div>
                <a class="pill-link" href="${esc(mp.href)}"><strong dir="auto">${esc(mp.title || mp.code)}</strong> <span class="code">${esc(mp.code)}</span></a>
                ${mpMeta ? `<div class="muted small" dir="auto">${esc(mpMeta)}</div>` : ""}
              </div>
              <button type="button" class="btn primary small" data-wl-send-code="${esc(mp.code)}" data-wl-req-id="${req.id}">${esc(tr("Send"))}</button>
            </div>`;
          }).join("")}</div>`
        : "";
      return `<div class="cl-wl-item">
        <div class="cl-wl-item-head">
          <div dir="auto"><strong>${esc(metaBits.join(" · ") || tr("Waitlist request"))}</strong>${req.notes ? `<div class="muted small">${esc(req.notes)}</div>` : ""}</div>
          ${badgeHtml}
        </div>
        ${matchesHtml}
      </div>`;
    }).join("")}</div>`;

    wlHost.querySelectorAll("[data-wl-send-code]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const req = list.find((r) => String(r.id) === String(btn.dataset.wlReqId));
        const mp = req?.matching_properties?.find((m) => m.code === btn.dataset.wlSendCode);
        if (!mp) return;
        const adText = mp.formatted_ad || mp.ad || `${mp.title || mp.code}\nRef: ${mp.code}`;
        const res = openWhatsAppWithDraft({
          chatId: c.primary_conversation_id,
          agentCode: user.role === "owner" ? (c.chat_agent_code || "") : "",
          text: adText,
          phone: c.phone,
          propertyCode: mp.code || "",
        });
        if (res.mode === "none") {
          toast(lang === "ar" ? "لا توجد محادثة واتساب أو رقم صالح لهذا العميل." : "No WhatsApp chat or valid phone number for this client.");
        }
      });
    });
  };
  preloadLocationNames().then(() => renderClientWaitlist(c.waitlist || []));

  el.querySelector("#cl-wl-edit-btn")?.addEventListener("click", async () => {
    const existing = (c.waitlist || [])[0] || {};
    const d = drawer({
      title: lang === "ar" ? "قائمة انتظار العميل" : "Client waitlist",
      body: `<form id="cl-wl-form" novalidate>
        <div class="form-grid">
          <div class="field"><label for="cl-wl-gov">${esc(tr("Governorate"))}</label><select id="cl-wl-gov" name="governorate"></select></div>
          <div class="field"><label for="cl-wl-dist">${esc(tr("District"))}</label><select id="cl-wl-dist" name="district"></select></div>
          <div class="field"><label for="cl-wl-min">${esc(lang === "ar" ? "أقل ميزانية (ج.م)" : "Min budget (EGP)")}</label><input id="cl-wl-min" name="budget_min" type="text" inputmode="decimal" data-thousands value="${existing.budget_min != null ? esc(String(existing.budget_min)) : ""}"></div>
          <div class="field"><label for="cl-wl-max">${esc(lang === "ar" ? "أعلى ميزانية (ج.م)" : "Max budget (EGP)")}</label><input id="cl-wl-max" name="budget_max" type="text" inputmode="decimal" data-thousands value="${existing.budget_max != null ? esc(String(existing.budget_max)) : ""}"></div>
          <div class="field"><label for="cl-wl-type">${esc(tr("Property type"))}</label><input id="cl-wl-type" name="property_type" type="text" placeholder="${esc(lang === "ar" ? "مثال: شقة، فيلا" : "e.g. apartment, villa")}" value="${esc(existing.property_type || "")}"></div>
          <div class="field"><label for="cl-wl-intent">${esc(tr("Transaction"))}</label><select id="cl-wl-intent" name="intent"><option value="buy"${existing.intent !== "rent" ? " selected" : ""}>${esc(tr("For sale"))}</option><option value="rent"${existing.intent === "rent" ? " selected" : ""}>${esc(tr("For rent"))}</option></select></div>
          <div class="field span"><label for="cl-wl-notes">${esc(tr("Notes"))}</label><textarea id="cl-wl-notes" name="notes" rows="2">${esc(existing.notes || "")}</textarea></div>
        </div>
      </form>`,
      footer: `<button type="button" class="btn" data-close>${esc(tr("Cancel"))}</button><button type="submit" form="cl-wl-form" class="btn primary">${esc(tr("Save"))}</button>`,
    });
    const form = d.body.querySelector("#cl-wl-form");
    await mountWaitlistLocationSelects(
      form.querySelector("#cl-wl-gov"),
      form.querySelector("#cl-wl-dist"),
      { governorate: existing.governorate || "", district: existing.district || "" },
    );
    bindThousandsInputs(form);
    upgradeSelects(form);
    form.onsubmit = async (ev) => {
      ev.preventDefault();
      const body = {
        governorate: form.governorate.value || "",
        district: form.district.value || "",
        budget_min: parseFormattedNumber(form.budget_min.value),
        budget_max: parseFormattedNumber(form.budget_max.value),
        property_type: form.property_type.value.trim(),
        intent: form.intent.value || "buy",
        notes: form.notes.value.trim(),
      };
      try {
        const res = await api(`/clients/${c.id}/waitlist`, { method: "PUT", body });
        c.waitlist = res.waitlist || [];
        renderClientWaitlist(c.waitlist);
        const editBtn = el.querySelector("#cl-wl-edit-btn");
        if (editBtn) editBtn.textContent = c.waitlist.length ? tr("Edit waitlist") : tr("Add to waitlist");
        toast(tr("Saved."));
        d.close();
      } catch (err) {
        toast(err?.message || "Could not save waitlist.");
      }
    };
  });

  if (window.__mmAutoOpenWaitlistForClient === Number(c.id)) {
    window.__mmAutoOpenWaitlistForClient = null;
    requestAnimationFrame(() => el.querySelector("#cl-wl-edit-btn")?.click());
  }

  // Notes section: disabled Save until changed, Saved state, unsaved-changes warning, Last edited by
  const notesForm = el.querySelector("#cl-notes-form");
  const notesInput = el.querySelector("#cl-notes-input");
  const notesBtn = el.querySelector("#cl-notes-save");
  const notesStatus = el.querySelector("#cl-notes-status");
  const notesMeta = el.querySelector("#cl-notes-meta");
  if (notesForm && notesInput && notesBtn) {
    let savedValue = c.notes || "";
    let isDirty = false;

    const syncNotesUi = ({ justSaved = false } = {}) => {
      isDirty = notesInput.value !== savedValue;
      notesBtn.disabled = !isDirty;
      if (notesStatus) {
        if (isDirty) {
          notesStatus.textContent = tr("Unsaved changes");
          notesStatus.className = "cl-notes-status is-dirty small";
        } else if (justSaved) {
          notesStatus.textContent = tr("Saved");
          notesStatus.className = "cl-notes-status is-saved small";
        } else {
          notesStatus.textContent = "";
          notesStatus.className = "cl-notes-status muted small";
        }
      }
    };

    notesInput.addEventListener("input", () => syncNotesUi());

    const onBeforeUnload = (ev) => {
      if (!isDirty) return;
      ev.preventDefault();
      ev.returnValue = "";
    };
    window.addEventListener("beforeunload", onBeforeUnload);
    window.addEventListener("mm:before-route-leave", () => {
      window.removeEventListener("beforeunload", onBeforeUnload);
    }, { once: true });

    let clientVersion = Number(c.version || 1);
    notesForm.onsubmit = async (ev) => {
      ev.preventDefault();
      if (!isDirty) return;
      await withButtonLoading(notesBtn, async () => {
        try {
          const res = await api(`/clients/${c.id}/notes`, { method: "PATCH", body: { notes: notesInput.value, base_version: clientVersion } });
          if (res.version != null) clientVersion = Number(res.version);
          savedValue = res.notes ?? notesInput.value.trim();
          notesInput.value = savedValue;
          if (notesMeta && res.notes_last_edited) {
            notesMeta.textContent = formatNotesMeta(res.notes_last_edited);
          }
          syncNotesUi({ justSaved: true });
          toast(tr("Notes saved."));
        } catch (err) {
          if (isVersionConflict(err)) {
            showVersionConflictDialog(err, {
              reviewFields: ["notes", "version", "updated_by"],
              onReload: (latest) => {
                if (latest) {
                  clientVersion = Number(latest.version || clientVersion);
                  savedValue = latest.notes ?? "";
                  notesInput.value = savedValue;
                  syncNotesUi();
                }
              },
            });
            return;
          }
          if (err instanceof ApiError && err.fields && Object.keys(err.fields).length) showFieldErrors(notesForm, err);
          else toast(err?.message || tr("Could not save notes."));
        }
      });
    };
  }

  // Read-only unified chat panel
  const chatSection = el.querySelector("#cl-chat-section");
  if (chatSection) {
    mountClientChatPanel(chatSection, c, { lang, tr });
  }

  const inqHost = el.querySelector("#cl-inquiries-host");
  mountStaticDataTable(inqHost, {
    tableId: "client-inquiries",
    cardTitle: "",
    emptyMessage: tr("No property inquiries recorded for this client yet."),
    rows: c.property_inquiries || [],
    rowKey: (r) => r.id,
    columns: [
      {
        key: "property_code",
        label: tr("Property"),
        priority: 1,
        render: (r) => ({
          html: r.href
            ? `<a class="pill-link" href="${esc(r.href)}">${esc(r.property_code)}</a>${r.property_title ? ` <span dir="auto">${esc(r.property_title)}</span>` : ""}`
            : `<span class="code">${esc(r.property_code)}</span>`,
          text: r.property_code || "—",
        }),
      },
      { key: "source", label: tr("Source"), priority: 2, render: (r) => ({ html: `<span class="badge">${esc(r.source || "—")}</span>`, text: r.source || "—" }) },
      { key: "inquired_at", label: tr("Inquired at"), priority: 2, render: (r) => (r.inquired_at ? fmtDate(r.inquired_at) : "—") },
      { key: "is_replied", label: tr("Replied"), priority: 3, render: (r) => ({ html: `<span class="badge ${r.is_replied ? "active" : "disabled"}">${esc(tr(r.is_replied ? "Yes" : "No"))}</span>`, text: tr(r.is_replied ? "Yes" : "No") }) },
    ],
  });

  const cfHost = el.querySelector("#cl-conflicts-host");
  if (cfHost && (c.conflicts || []).length) {
    mountStaticDataTable(cfHost, {
      tableId: "client-conflicts",
      cardTitle: tr("Cross-agent conflicts"),
      rows: c.conflicts,
      rowKey: (cf) => cf.id,
      columns: [
        { key: "contacting_agent", label: tr("Contacting agent"), priority: 1, render: (cf) => (cf.contacting_agent ? `${cf.contacting_agent.name} (${cf.contacting_agent.code})` : "—") },
        { key: "last_seen", label: tr("Last seen"), priority: 2, render: (cf) => (cf.last_seen ? fmtDate(cf.last_seen) : "—") },
        { key: "count", label: tr("Messages"), priority: 3, render: (cf) => String(cf.count ?? 0) },
        { key: "status", label: tr("Status"), priority: 2, render: (cf) => ({ html: `<span class="badge ${cf.status === "open" ? "disabled" : "active"}">${esc(tr(cf.status === "open" ? "Open" : "Resolved"))}</span>`, text: tr(cf.status === "open" ? "Open" : "Resolved") }) },
        {
          key: "actions",
          label: "",
          priority: 1,
          render: (cf) => {
            const box = document.createElement("div");
            box.className = "row";
            if (cf.status === "open") {
              const resBtn = document.createElement("button");
              resBtn.type = "button";
              resBtn.className = "btn small";
              resBtn.textContent = tr("Resolve");
              resBtn.onclick = async () => {
                await api(`/conflicts/${cf.id}/resolve`, { method: "POST" });
                toast(tr("Conflict resolved."));
                reload();
              };
              box.appendChild(resBtn);
            }
            if (cf.contacting_agent?.code && cf.contacting_agent.code !== c.owner_agent?.code) {
              const trBtn = document.createElement("button");
              trBtn.type = "button";
              trBtn.className = "btn small";
              trBtn.textContent = tr("Transfer to this agent");
              trBtn.onclick = async () => {
                const ok = await confirmDialog(`Transfer ownership of ${c.name || c.label || "this client"} to ${cf.contacting_agent.name}?`, "Transfer ownership");
                if (!ok) return;
                await api(`/clients/${c.id}/transfer`, { method: "POST", body: { agent: cf.contacting_agent.code } });
                toast(tr("Client ownership transferred."));
                reload();
              };
              box.appendChild(trBtn);
            }
            return box;
          },
        },
      ],
    });
  }
}

const clientsOwnerInboxKey = (user) => `cl-owner-inbox:${user?.code || "owner"}`;

function readStoredClientsInbox(user) {
  try {
    return localStorage.getItem(clientsOwnerInboxKey(user));
  } catch { return null; }
}

function writeStoredClientsInbox(user, value, { syncServer = true } = {}) {
  const clean = value || "all";
  try { localStorage.setItem(clientsOwnerInboxKey(user), clean); } catch { /* ignore */ }
  if (syncServer && user && has(user, "clients.manage_all")) {
    api("/clients/active-inbox", { method: "PUT", body: { account: clean } }).catch(() => {});
  }
}

function resolveClientsInbox(agentsRes, requestedAgent, user, isManager) {
  if (!isManager) return "";
  const validCodes = new Set((agentsRes?.agents || []).map((a) => a.code));
  const checkVal = (v) => {
    if (!v) return null;
    if (v === "all" || v === "unassigned") return v;
    if (validCodes.has(v)) return v;
    return null;
  };
  const fromReq = checkVal(requestedAgent);
  if (fromReq) return fromReq;
  const fromServer = checkVal(agentsRes?.selected_inbox);
  if (fromServer) return fromServer;
  const fromLocal = checkVal(readStoredClientsInbox(user));
  if (fromLocal) return fromLocal;
  // Default Owner to their own clients inbox (just like WhatsApp defaults Owner to their own line)
  if (user?.role === "owner" && agentsRes?.owner_inbox?.code && validCodes.has(agentsRes.owner_inbox.code)) {
    return agentsRes.owner_inbox.code;
  }
  return "all";
}

async function renderClientsList(el, ctx, rawParam) {
  const user = ctx.state.user;
  const lang = currentLanguage();
  const tr = (txt) => translateText(txt, lang);
  const isManager = has(user, "clients.manage_all");

  const { params: initialParams } = readInitialRouteParams(rawParam, { routeId: "clients", pathPart: "" });
  const initialPage = Math.max(1, Number(initialParams.get("page") || 1) || 1);
  const rawInitTab = String(initialParams.get("tab") || "all").toLowerCase();
  let activeTab = ["all", "assigned", "waitlist"].includes(rawInitTab) ? rawInitTab : "all";

  const [agentsRes, conflictsRes] = await Promise.all([
    isManager ? getClientAgents().catch(() => ({ agents: [] })) : Promise.resolve({ agents: [] }),
    isManager ? api("/conflicts?status=open").catch(() => ({ items: [] })) : Promise.resolve({ items: [] }),
    preloadLocationNames(),
  ]);
  if (!el.isConnected) return;

  const agentsList = agentsRes?.agents || [];
  const openConflicts = conflictsRes?.items || [];
  let selectedInbox = resolveClientsInbox(agentsRes, initialParams.get("agent"), user, isManager);
  if (isManager && initialParams.get("agent") && initialParams.get("agent") === selectedInbox) {
    writeStoredClientsInbox(user, selectedInbox, { syncServer: false });
  }

  const nonOwnerAgents = agentsList.filter((a) => a.code !== user.code);
  const ownerInboxHtml = isManager
    ? `<div class="cl-owner-inbox-wrap">
        <select id="cl-owner-inbox" aria-label="${esc(tr("Clients inbox"))}">
          ${agentsRes?.owner_inbox?.code ? `<option value="${esc(agentsRes.owner_inbox.code)}"${selectedInbox === agentsRes.owner_inbox.code ? " selected" : ""}>${esc(lang === "ar" ? "عملائي" : "My clients")} — ${Number(agentsRes.owner_inbox.count || 0)}</option>` : ""}
          <option value="all"${selectedInbox === "all" ? " selected" : ""}>${esc(lang === "ar" ? "جميع العملاء" : "All clients")} (${Number(agentsRes?.all_count || 0)})</option>
          <option value="unassigned"${selectedInbox === "unassigned" ? " selected" : ""}>${esc(lang === "ar" ? "غير معيّنين" : "Unassigned clients")} (${Number(agentsRes?.unassigned_count || 0)})</option>
          ${nonOwnerAgents.map((a) => `<option value="${esc(a.code)}"${selectedInbox === a.code ? " selected" : ""}>${esc(a.name)} — ${Number(a.count || 0)}</option>`).join("")}
        </select>
      </div>`
    : "";

  el.innerHTML = `<div class="cl-page">
    <div class="page-head cl-head">
      <div class="cl-head-left">
        <h2>${esc(tr("Clients"))}</h2>
        ${ownerInboxHtml}
      </div>
      <div class="row">
        <button type="button" class="btn primary" id="cl-list-schedule-btn">${iconMarkup("clock", { className: "mm-inline-ic" })} ${esc(tr("Schedule viewing"))}</button>
        ${isManager ? `<button type="button" class="btn" id="cl-bulk-transfer-btn">${esc(tr("Bulk transfer"))}</button>` : ""}
      </div>
    </div>

    <div class="tabs cl-tabs" role="tablist" aria-label="${esc(tr("Clients view"))}">
      <button type="button" class="btn" role="tab" data-cl-tab="all" aria-pressed="${activeTab === "all"}">${esc(lang === "ar" ? "جميع العملاء" : "All Clients")}</button>
      <button type="button" class="btn" role="tab" data-cl-tab="assigned" aria-pressed="${activeTab === "assigned"}">${esc(lang === "ar" ? "العملاء المعيّنون" : "Assigned Clients")}</button>
      <button type="button" class="btn" role="tab" data-cl-tab="waitlist" aria-pressed="${activeTab === "waitlist"}">${esc(lang === "ar" ? "عملاء قائمة الانتظار" : "Waitlist Clients")}</button>
    </div>

    ${isManager && openConflicts.length ? `<section class="card cl-conflicts-panel" id="cl-open-conflicts-card">
      <div class="page-head">
        <div>
          <h3>${esc(tr("Open cross-agent conflicts"))} <span class="badge disabled">${esc(String(openConflicts.length))}</span></h3>
          <p class="muted small">${esc(tr("Clients who also messaged another agent. Only messages with their owning agent count in analytics."))}</p>
        </div>
      </div>
      <div id="cl-open-conflicts-host"></div>
    </section>` : ""}

    <div class="filters cl-filters" id="cl-filters"></div>
    <div id="cl-table-host"></div>
    <div id="cl-pager-host"></div>

    <section class="cl-past-viewings-card" id="cl-assigned-viewings-card" hidden>
      <div class="page-head">
        <div>
          <h3>${esc(tr("Past viewings"))}</h3>
          <p class="muted small">${esc(tr("Completed, cancelled, or past viewings."))}</p>
        </div>
      </div>
      <div id="cl-assigned-viewings-host"></div>
    </section>
  </div>`;

  upgradeSelects(el.querySelector(".cl-owner-inbox-wrap"));
  bindCopyRawId(el, tr);
  const filterHost = el.querySelector("#cl-filters");
  const tableHost = el.querySelector("#cl-table-host");
  const pagerHost = el.querySelector("#cl-pager-host");
  const assignedCard = el.querySelector("#cl-assigned-viewings-card");
  const assignedHost = el.querySelector("#cl-assigned-viewings-host");
  const conflictsHost = el.querySelector("#cl-open-conflicts-host");

  let page = initialPage;
  let lastClients = [];

  const listCols = [
    {
      key: "client",
      label: tr("Client"),
      priority: 1,
      primary: true,
      render: (c) => {
        const info = extractPhoneInfo(c);
        const name = clientDisplayName(c, tr);
        const sameAsId = isNameSameAsIdentifier(c, name);
        const showSub = !(sameAsId && info.hasPhone);
        const wrap = document.createElement("div");
        wrap.className = "cl-client-ident";
        const av = createAvatar({
          name,
          phone: info.phone || info.rawId || "",
          src: c.avatar_url || "",
          size: 36,
          className: "cl-client-avatar",
        });
        const main = document.createElement("div");
        main.className = "cl-cell-main";
        main.innerHTML = `<span class="cl-client-name" dir="auto">${esc(name)}</span>${showSub ? `<div class="cl-client-sub">${renderPhoneOrIdHtml(c, tr, { omitRawId: sameAsId })}</div>` : ""}`;
        wrap.append(av, main);
        return {
          node: wrap,
          text: `${name} ${info.phone || info.rawId || ""}`.trim(),
        };
      },
    },
    {
      key: "agent",
      label: tr("Owning agent"),
      priority: 2,
      render: (c) => renderAgentIdentNode(c.owner_agent),
    },
    {
      key: "waitlist",
      label: tr("Waitlist"),
      priority: 2,
      render: (c) => {
        const wl = c.waitlist_summary;
        if (!wl || !wl.has_waitlist) return "—";
        const badge = wl.fulfilled
          ? `<span class="badge active">${esc(lang === "ar" ? `مُحقَّق (${wl.match_count})` : `Fulfilled (${wl.match_count})`)}</span>`
          : `<span class="badge disabled">${esc(lang === "ar" ? "في الانتظار" : "Waiting")}</span>`;
        return {
          html: `<div class="cl-wl-cell">${badge}${wl.summary_text ? `<div class="muted small" dir="auto">${esc(wl.summary_text)}</div>` : ""}</div>`,
          text: `${wl.fulfilled ? "Fulfilled" : "Waiting"} ${wl.summary_text || ""}`.trim(),
        };
      },
    },
    {
      key: "first_contact_at",
      label: tr("First contact"),
      priority: 3,
      compact: true,
      tooltip: (c) => (c.first_contact_at ? fmtDate(c.first_contact_at) : ""),
      render: (c) => (c.first_contact_at
        ? {
            html: `<span class="cl-date-cell" title="${esc(fmtDate(c.first_contact_at))}">${esc(fmtDateOnly(c.first_contact_at))}</span>`,
            text: fmtDateOnly(c.first_contact_at),
          }
        : "—"),
    },
    {
      key: "last_message_at",
      label: tr("Last message"),
      priority: 2,
      compact: true,
      tooltip: (c) => (c.last_message_at ? fmtDate(c.last_message_at) : ""),
      render: (c) => (c.last_message_at
        ? {
            html: `<span class="cl-date-cell" title="${esc(fmtDate(c.last_message_at))}">${esc(fmtRelativeTime(c.last_message_at))}</span>`,
            text: fmtRelativeTime(c.last_message_at),
          }
        : "—"),
    },
    {
      key: "viewings_count",
      label: tr("Viewings"),
      priority: 3,
      compact: true,
      render: (c) => (c.viewings_count != null ? String(c.viewings_count) : "—"),
    },
    ...(isManager && openConflicts.length
      ? [{
          key: "open_conflicts",
          label: tr("Conflicts"),
          priority: 2,
          compact: true,
          render: (c) => (c.open_conflicts > 0
            ? { html: `<span class="badge disabled">${esc(String(c.open_conflicts))} ${esc(tr("open"))}</span>`, text: `${c.open_conflicts} open` }
            : "—"),
        }]
      : []),
    {
      key: "actions",
      label: "",
      priority: 3,
      render: (c) => {
        const box = document.createElement("div");
        box.className = "row";

        if (c.waitlist_summary?.fulfilled && c.waitlist_summary?.top_match) {
          const sendBtn = document.createElement("button");
          sendBtn.type = "button";
          sendBtn.className = "btn primary small";
          sendBtn.textContent = tr("Send");
          sendBtn.onclick = () => {
            const mp = c.waitlist_summary.top_match;
            const res = openWhatsAppWithDraft({
              chatId: c.primary_conversation_id,
              agentCode: user.role === "owner" ? (c.chat_agent_code || "") : "",
              text: mp.formatted_ad || mp.ad || `${mp.title || mp.code}\nRef: ${mp.code}`,
              phone: c.phone,
              propertyCode: mp.code || "",
            });
            if (res.mode === "none") {
              toast(lang === "ar" ? "لا توجد محادثة واتساب أو رقم صالح لهذا العميل." : "No WhatsApp chat or valid phone number for this client.");
            }
          };
          box.appendChild(sendBtn);
        }

        const schedBtn = document.createElement("button");
        schedBtn.type = "button";
        schedBtn.className = "btn small";
        schedBtn.textContent = tr("Viewing");
        schedBtn.onclick = () => openViewingFormModal({
          client: c,
          agentCode: c.owner_agent?.code || user.code,
          isManager,
          onSaved: () => loadClients(page),
        });
        box.appendChild(schedBtn);

        if (c.chat_link) {
          const chatLink = document.createElement("a");
          chatLink.className = "btn small";
          chatLink.href = c.chat_link;
          chatLink.textContent = tr("Chat");
          box.appendChild(chatLink);
        }
        return box;
      },
    },
  ];

  const { dtState } = mountStaticDataTable(tableHost, {
    tableId: "clients-list",
    cardTitle: "",
    embedded: false,
    className: "cl-clients-dt",
    columns: listCols,
    rows: [],
    rowKey: (c) => c.id,
    pageSize: 25,
    emptyMessage: tr("No clients match these filters."),
    onRowClick: (c, ev) => {
      if (ev?.target?.closest?.("button, a, input, select, [data-copy-raw-id]")) return;
      location.hash = `#clients/${c.id}`;
    },
  });

  // Conflicts filter only appears IF there are open conflicts; owner inbox switcher lives in the header (like WhatsApp)
  const controls = [
    { key: "q", label: "Search name or phone", type: "text", primary: true },
  ];
  if (isManager && openConflicts.length > 0) {
    controls.push(
      { key: "has_conflict", label: "Has open conflict", type: "bool", primary: true },
    );
  }

  let filtersApi = null;
  function buildQueryParams() {
    const p = filtersApi ? filtersApi.params() : new URLSearchParams();
    if (activeTab !== "all") p.set("tab", activeTab);
    if (isManager && selectedInbox) p.set("agent", selectedInbox);
    return p;
  }

  async function loadClients(targetPage = 1) {
    page = Math.max(1, targetPage);
    const urlParams = buildQueryParams();
    const apiParams = new URLSearchParams(urlParams);
    apiParams.set("page", String(page));
    apiParams.set("per_page", "25");
    syncRouteUrl("clients", "", urlParams);
    saveRouteQueryMemory("clients", "", urlParams);

    const res = await getClients(apiParams);
    if (!el.isConnected) return;
    lastClients = res.items || [];
    dtState.setStaticRows(lastClients);
    pager(pagerHost, { page: res.page || 1, per_page: res.per_page || 25, total: res.total || 0 }, (nextP) => loadClients(nextP));
  }

  filtersApi = mountFilters(
    filterHost,
    controls,
    () => loadClients(1),
    null,
    { initialParams },
  );
  filterHost.addEventListener("mm:filters-updated", () => {
    saveRouteQueryMemory("clients", "", buildQueryParams());
  });

  el.querySelectorAll("[data-cl-tab]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const nextTab = btn.dataset.clTab;
      if (!nextTab || nextTab === activeTab) return;
      activeTab = nextTab;
      el.querySelectorAll("[data-cl-tab]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.clTab === activeTab)));
      loadClients(1);
    });
  });

  el.querySelector("#cl-owner-inbox")?.addEventListener("change", (ev) => {
    selectedInbox = ev.target.value || "all";
    writeStoredClientsInbox(user, selectedInbox);
    loadClients(1);
    loadAssignedViewings();
  });

  if (conflictsHost && openConflicts.length) {
    mountStaticDataTable(conflictsHost, {
      tableId: "open-conflicts",
      cardTitle: tr("Open cross-agent conflicts"),
      rows: openConflicts,
      rowKey: (cf) => cf.id,
      pageSize: 50,
      columns: [
        {
          key: "client_label",
          label: tr("Client"),
          priority: 1,
          render: (cf) => {
            const cObj = { name: cf.client_name, label: cf.client_label, phone: cf.client_phone, has_phone: cf.client_has_phone, display_phone: cf.client_display_phone, raw_id: cf.client_raw_id };
            const name = clientDisplayName(cObj, tr);
            return {
              html: `<a class="cl-client-link" href="#clients/${cf.client_id}"><span class="cl-client-name" dir="auto">${esc(name)}</span></a> ${renderPhoneOrIdHtml(cObj, tr)}`,
              text: name,
            };
          },
        },
        { key: "owner_agent", label: tr("Owning agent"), priority: 2, render: (cf) => renderAgentIdentNode(cf.owner_agent) },
        { key: "contacting_agent", label: tr("Contacting agent"), priority: 2, render: (cf) => renderAgentIdentNode(cf.contacting_agent) },
        { key: "count", label: tr("Messages"), priority: 3, render: (cf) => String(cf.count ?? 0) },
        {
          key: "actions",
          label: "",
          priority: 1,
          render: (cf) => {
            const box = document.createElement("div");
            box.className = "row";
            const resBtn = document.createElement("button");
            resBtn.type = "button";
            resBtn.className = "btn small";
            resBtn.textContent = tr("Resolve");
            resBtn.onclick = async () => {
              await api(`/conflicts/${cf.id}/resolve`, { method: "POST" });
              toast(tr("Conflict resolved."));
              renderClientsList(el, ctx, rawParam);
            };
            box.appendChild(resBtn);
            if (cf.contacting_agent?.code) {
              const trBtn = document.createElement("button");
              trBtn.type = "button";
              trBtn.className = "btn small";
              trBtn.textContent = tr("Transfer");
              trBtn.onclick = async () => {
                const ok = await confirmDialog(`Transfer ownership of ${cf.client_name || cf.client_label} to ${cf.contacting_agent.name}?`, "Transfer ownership");
                if (!ok) return;
                await api(`/clients/${cf.client_id}/transfer`, { method: "POST", body: { agent: cf.contacting_agent.code } });
                toast(tr("Client ownership transferred."));
                renderClientsList(el, ctx, rawParam);
              };
              box.appendChild(trBtn);
            }
            return box;
          },
        },
      ],
    });
  }

  el.querySelector("#cl-list-schedule-btn")?.addEventListener("click", () => {
    if (isManager) {
      openViewingFormModal({ isManager: true, onSaved: () => { loadClients(page); loadAssignedViewings(); } });
      return;
    }
    if (!lastClients.length) {
      toast(tr("You have no clients yet. A client is registered automatically once they message your WhatsApp line."));
      return;
    }
    const d = drawer({
      title: tr("Select your client for viewing"),
      body: `<form id="pick-own-client" novalidate class="form-narrow">
        <div class="field">
          <label for="f-own_client_id">${esc(tr("Your client"))}</label>
          <select id="f-own_client_id" name="client_id" data-searchable="true">
            ${lastClients.map((c) => `<option value="${c.id}">${esc(clientDisplayName(c, tr))} (${esc(displayPhoneText(c, tr))})</option>`).join("")}
          </select>
        </div>
      </form>`,
      footer: `<button type="button" class="btn" data-close>${esc(tr("Cancel"))}</button>
        <button type="submit" form="pick-own-client" class="btn primary">${esc(tr("Continue"))}</button>`,
    });
    const pickForm = d.body.querySelector("#pick-own-client");
    upgradeSelects(pickForm);
    pickForm.onsubmit = (ev) => {
      ev.preventDefault();
      const cid = Number(pickForm.client_id.value);
      const chosen = lastClients.find((x) => x.id === cid);
      d.close();
      if (chosen) {
        openViewingFormModal({
          client: chosen,
          agentCode: user.code,
          isManager: false,
          onSaved: () => { loadClients(page); loadAssignedViewings(); },
        });
      }
    };
  });

  el.querySelector("#cl-bulk-transfer-btn")?.addEventListener("click", () => {
    openBulkTransferModal(agentsList, {
      onDone: () => renderClientsList(el, ctx, rawParam),
    });
  });

  async function loadAssignedViewings() {
    if (isManager && selectedInbox !== user.code) {
      assignedCard.hidden = true;
      return;
    }
    try {
      const vUrl = isManager ? `/viewings?agent=${encodeURIComponent(user.code)}` : "/viewings";
      const vRes = await api(vUrl);
      if (!el.isConnected) return;
      const nowMs = Date.now();
      const items = (vRes?.items || []).filter((v) => (
        v.status === "done"
        || v.status === "cancelled"
        || (v.scheduled_at && Date.parse(v.scheduled_at) < nowMs)
      ));
      if (!items.length) {
        assignedCard.hidden = true;
        return;
      }
      assignedCard.hidden = false;
      mountStaticDataTable(assignedHost, {
        tableId: "assigned-viewings",
        cardTitle: "",
        embedded: false,
        rows: items,
        rowKey: (v) => v.id,
        columns: [
          {
            key: "client",
            label: tr("Client"),
            priority: 1,
            render: (v) => {
              const name = clientDisplayName(v.client, tr);
              const href = v.client_href || (v.client_id ? `#clients/${v.client_id}` : "");
              return {
                html: v.restricted
                  ? `<div>${href ? `<a class="cl-client-link" href="${esc(href)}"><span class="cl-client-name" dir="auto">${esc(name)}</span></a>` : `<span class="cl-client-name" dir="auto">${esc(name)}</span>`} <span class="badge disabled">${esc(tr("Restricted"))}</span><div class="cl-client-sub">${renderPhoneOrIdHtml(v.client, tr)}</div></div>`
                  : `<div><a class="cl-client-link" href="#clients/${v.client_id}"><span class="cl-client-name" dir="auto">${esc(name)}</span></a><div class="cl-client-sub">${renderPhoneOrIdHtml(v.client, tr)}</div></div>`,
                text: name,
              };
            },
          },
          { key: "scheduled_at", label: tr("Date & Time"), priority: 2, render: (v) => fmtDate(v.scheduled_at) },
          {
            key: "property",
            label: tr("Property"),
            priority: 3,
            render: (v) => (v.property
              ? {
                  html: v.property.href
                    ? `<a class="pill-link" href="${esc(v.property.href)}">${esc(v.property.code)}</a>`
                    : `<span class="code">${esc(v.property.code)}</span>`,
                  text: v.property.code,
                }
              : "—"),
          },
          { key: "status", label: tr("Status"), priority: 2, render: (v) => viewingStatusCell(v, tr) },
          { key: "actions", label: "", priority: 1, render: (v) => buildViewingRowActions(v, false, tr, loadAssignedViewings) },
        ],
      });
    } catch {
      assignedCard.hidden = true;
    }
  }

  await Promise.all([loadClients(page), loadAssignedViewings()]);
}

export async function renderClients(el, ctx, param = "") {
  const { pathPart } = parseRouteParam(param || "");
  const cleanId = pathPart.trim();
  if (cleanId && /^\d+$/.test(cleanId)) {
    return renderClientDetail(el, ctx, Number(cleanId));
  }
  return renderClientsList(el, ctx, param);
}

/**
 * Mount Clients & Viewings sections inside #agents/<code> for clients.manage_all holders.
 */
export async function renderAgentClientsAndViewingsSections(hostEl, ctx, agentCode) {
  if (!hostEl || !has(ctx.state.user, "clients.manage_all")) return;
  const lang = currentLanguage();
  const tr = (txt) => translateText(txt, lang);

  const [clientsRes, viewingsRes, agentsRes] = await Promise.all([
    getClients({ agent: agentCode, per_page: 50 }).catch(() => ({ items: [], total: 0 })),
    api(`/viewings?agent=${encodeURIComponent(agentCode)}`).catch(() => ({ items: [] })),
    getClientAgents().catch(() => ({ agents: [] })),
  ]);
  if (!hostEl.isConnected) return;

  const clientItems = clientsRes?.items || [];
  const viewingItems = viewingsRes?.items || [];
  const agentsList = agentsRes?.agents || [];

  hostEl.innerHTML = `<div class="ag-cv-grid">
    <section class="card ag-cv-card">
      <div class="page-head">
        <div>
          <h3>${esc(tr("Agent clients"))} <span class="badge">${esc(String(clientsRes?.total ?? clientItems.length))}</span></h3>
          <p class="muted small">${esc(tr("Clients currently owned by this agent."))}</p>
        </div>
        ${clientItems.length ? `<button type="button" class="btn small" id="ag-bulk-transfer-btn">${esc(tr("Bulk transfer"))}</button>` : ""}
      </div>
      <div id="ag-clients-table-host"></div>
    </section>

    <section class="card ag-cv-card">
      <div class="page-head">
        <div>
          <h3>${esc(tr("Agent viewings"))} <span class="badge">${esc(String(viewingItems.length))}</span></h3>
          <p class="muted small">${esc(tr("Scheduled and past viewings assigned to this agent."))}</p>
        </div>
        <button type="button" class="btn small primary" id="ag-schedule-viewing-btn">${iconMarkup("clock", { className: "mm-inline-ic" })} ${esc(tr("Schedule viewing"))}</button>
      </div>
      <div id="ag-viewings-table-host"></div>
    </section>
  </div>`;

  const reload = () => renderAgentClientsAndViewingsSections(hostEl, ctx, agentCode);

  hostEl.querySelector("#ag-bulk-transfer-btn")?.addEventListener("click", () => {
    openBulkTransferModal(agentsList, { initialFromCode: agentCode, onDone: reload });
  });
  hostEl.querySelector("#ag-schedule-viewing-btn")?.addEventListener("click", () => {
    openViewingFormModal({ agentCode, isManager: true, onSaved: reload });
  });

  bindCopyRawId(hostEl, tr);
  const clHost = hostEl.querySelector("#ag-clients-table-host");
  mountStaticDataTable(clHost, {
    tableId: `ag-clients-${agentCode}`,
    cardTitle: tr("Agent clients"),
    emptyMessage: tr("No clients owned by this agent yet."),
    rows: clientItems,
    rowKey: (c) => c.id,
    onRowClick: (c, ev) => {
      if (ev?.target?.closest?.("button, a, input, select, [data-copy-raw-id]")) return;
      location.hash = `#clients/${c.id}`;
    },
    columns: [
      {
        key: "name",
        label: tr("Client"),
        priority: 1,
        render: (c) => {
          const name = clientDisplayName(c, tr);
          return {
            html: `<a class="cl-client-link" href="#clients/${c.id}"><span class="cl-client-name" dir="auto">${esc(name)}</span></a> <span class="cl-client-sub">${renderPhoneOrIdHtml(c, tr)}</span>`,
            text: name,
          };
        },
      },
      {
        key: "last_message_at",
        label: tr("Last message"),
        priority: 2,
        tooltip: (c) => (c.last_message_at ? fmtDate(c.last_message_at) : ""),
        render: (c) => (c.last_message_at
          ? { html: `<span class="cl-date-cell" title="${esc(fmtDate(c.last_message_at))}">${esc(fmtRelativeTime(c.last_message_at))}</span>`, text: fmtRelativeTime(c.last_message_at) }
          : "—"),
      },
      {
        key: "open_conflicts",
        label: tr("Conflicts"),
        priority: 2,
        render: (c) => (c.open_conflicts > 0
          ? { html: `<span class="badge disabled">${esc(String(c.open_conflicts))}</span>`, text: String(c.open_conflicts) }
          : "—"),
      },
      {
        key: "actions",
        label: "",
        priority: 3,
        render: (c) => {
          const box = document.createElement("div");
          box.className = "row";
          const trBtn = document.createElement("button");
          trBtn.type = "button";
          trBtn.className = "btn small";
          trBtn.textContent = tr("Transfer");
          trBtn.onclick = () => openTransferClientModal(c, agentsList, { onDone: reload });
          box.appendChild(trBtn);
          return box;
        },
      },
    ],
  });

  const vwHost = hostEl.querySelector("#ag-viewings-table-host");
  mountStaticDataTable(vwHost, {
    tableId: `ag-viewings-${agentCode}`,
    cardTitle: tr("Agent viewings"),
    emptyMessage: tr("No viewings assigned to this agent yet."),
    rows: viewingItems,
    rowKey: (v) => v.id,
    columns: [
      {
        key: "client",
        label: tr("Client"),
        priority: 1,
        render: (v) => ({
          html: v.client_id
            ? `<a href="#clients/${v.client_id}"><b dir="auto">${esc(v.client?.name || v.client?.label || "")}</b></a>`
            : `<b dir="auto">${esc(v.client?.name || "")}</b>`,
          text: v.client?.name || v.client?.label || "",
        }),
      },
      { key: "scheduled_at", label: tr("Date & Time"), priority: 2, render: (v) => fmtDate(v.scheduled_at) },
      { key: "property", label: tr("Property"), priority: 3, render: (v) => (v.property ? { html: `<span class="code">${esc(v.property.code)}</span>`, text: v.property.code } : "—") },
      { key: "status", label: tr("Status"), priority: 2, render: (v) => viewingStatusCell(v, tr) },
      { key: "actions", label: "", priority: 1, render: (v) => buildViewingRowActions(v, true, tr, reload) },
    ],
  });
}
