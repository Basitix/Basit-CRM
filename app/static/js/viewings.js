import { api, esc, fmtDate, toast, showFieldErrors, ApiError, drawer, confirmDialog, withButtonLoading } from "./api.js";
import { upgradeSelects } from "./ui.js";
import { currentLanguage, translateText } from "./i18n.js";
import { iconMarkup } from "./components/icons.js";
import { mountWaitlistLocationSelects } from "./filters.js";
import { bindThousandsInputs, parseFormattedNumber } from "./number-format.js";

export const CAIRO_TZ = "Africa/Cairo";
export const POST_VIEWING_ACTIONS = new Map();

/**
 * Format an instant (ISO UTC string or Date) into Africa/Cairo YYYY-MM-DD and HH:MM.
 */
export function formatCairoDateAndTime(date = new Date()) {
  const d = date instanceof Date ? date : new Date(date);
  if (Number.isNaN(d.getTime())) return { dateStr: "", timeStr: "" };
  const dateStr = new Intl.DateTimeFormat("en-CA", {
    timeZone: CAIRO_TZ,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(d);
  const timeParts = new Intl.DateTimeFormat("en-GB", {
    timeZone: CAIRO_TZ,
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).formatToParts(d);
  const hh = timeParts.find((p) => p.type === "hour")?.value || "12";
  const mm = timeParts.find((p) => p.type === "minute")?.value || "00";
  const normHh = hh === "24" ? "00" : hh;
  return { dateStr, timeStr: `${normHh}:${mm}` };
}

/**
 * Return today and tomorrow YYYY-MM-DD strings in Africa/Cairo timezone.
 */
export function cairoTodayAndTomorrow(now = new Date()) {
  const { dateStr: today } = formatCairoDateAndTime(now);
  if (!today) return { today: "", tomorrow: "" };
  const [y, m, d] = today.split("-").map(Number);
  const next = new Date(Date.UTC(y, m - 1, d + 1));
  const tomorrow = [
    next.getUTCFullYear(),
    String(next.getUTCMonth() + 1).padStart(2, "0"),
    String(next.getUTCDate()).padStart(2, "0"),
  ].join("-");
  return { today, tomorrow };
}

/**
 * Default future time input value in Africa/Cairo for a chosen date string.
 */
export function defaultViewingTime(dateStr, now = new Date()) {
  const { today } = cairoTodayAndTomorrow(now);
  if (dateStr !== today) return "12:00";
  const { timeStr } = formatCairoDateAndTime(new Date(now.getTime() + 60 * 60000));
  const [hh, mm] = (timeStr || "12:00").split(":").map(Number);
  const roundedMin = Math.ceil(mm / 15) * 15;
  let nextHh = hh;
  let nextMm = roundedMin;
  if (nextMm >= 60) {
    nextHh = Math.min(23, nextHh + 1);
    nextMm = nextHh === 23 && hh === 23 ? 59 : 0;
  }
  return `${String(nextHh).padStart(2, "0")}:${String(nextMm).padStart(2, "0")}`;
}

/**
 * Pure countdown calculator aligned with server_now offset for the persistent Viewing Bubble.
 */
export function formatBubbleCountdown(scheduledIso, serverOffsetMs = 0, lang = "en", nowMs = Date.now()) {
  if (!scheduledIso) {
    return { awaitingFeedback: false, remainingMs: null, label: "—", minutes: null };
  }
  const targetMs = Date.parse(scheduledIso);
  if (Number.isNaN(targetMs)) {
    return { awaitingFeedback: false, remainingMs: null, label: "—", minutes: null };
  }
  const effectiveNow = nowMs + (Number.isFinite(serverOffsetMs) ? serverOffsetMs : 0);
  const remainingMs = targetMs - effectiveNow;
  if (remainingMs <= 0) {
    return {
      awaitingFeedback: true,
      remainingMs: 0,
      label: lang === "ar" ? "اكتب الملاحظات" : "Write feedback",
      minutes: 0,
    };
  }
  const totalMinutes = Math.max(1, Math.ceil(remainingMs / 60000));
  const hours = Math.floor(totalMinutes / 60);
  const mins = totalMinutes % 60;
  let label;
  if (lang === "ar") {
    label = hours > 0
      ? (mins > 0 ? `بعد ${hours} س ${mins} د` : `بعد ${hours} س`)
      : `بعد ${totalMinutes} د`;
  } else {
    label = hours > 0
      ? (mins > 0 ? `in ${hours}h ${mins}m` : `in ${hours}h`)
      : `in ${totalMinutes}m`;
  }
  return {
    awaitingFeedback: false,
    remainingMs,
    label,
    minutes: totalMinutes,
  };
}

/**
 * Register a post-viewing action in the shared registry.
 * Each entry requires `{ key, label, render, save }`.
 */
export function registerPostViewingAction({ key, label, render, save }) {
  const cleanKey = String(key || "").trim();
  if (!cleanKey) throw new Error("Post-viewing action requires a non-empty key.");
  if (typeof render !== "function") throw new Error(`Action "${cleanKey}" requires a render function.`);
  if (typeof save !== "function") throw new Error(`Action "${cleanKey}" requires a save function.`);
  const entry = {
    key: cleanKey,
    label: String(label || cleanKey),
    render,
    save,
  };
  POST_VIEWING_ACTIONS.set(cleanKey, entry);
  return entry;
}

export function unregisterPostViewingAction(key) {
  return POST_VIEWING_ACTIONS.delete(String(key || "").trim());
}

export function getPostViewingActions() {
  return [...POST_VIEWING_ACTIONS.values()];
}

// Ship only the "feedback" action at launch; additional actions register via registerPostViewingAction().
registerPostViewingAction({
  key: "feedback",
  label: "Write feedback",
  render({ viewing, container, lang }) {
    const tr = (txt) => translateText(txt, lang);
    const wrap = document.createElement("div");
    wrap.className = "field";
    const lbl = document.createElement("label");
    lbl.htmlFor = "f-feedback_text";
    lbl.textContent = tr("Post-viewing feedback");
    const ta = document.createElement("textarea");
    ta.id = "f-feedback_text";
    ta.name = "feedback_text";
    ta.rows = 4;
    ta.required = true;
    ta.placeholder = tr("How did the viewing go? Client interest, objections, next step…");
    ta.value = viewing?.feedback_text || "";
    wrap.append(lbl, ta);
    container.appendChild(wrap);
    return {
      focus: () => ta.focus(),
      validate: () => (ta.value.trim() ? null : { feedback_text: "Feedback is required." }),
      getPayload: () => ({ feedback_text: ta.value.trim() }),
    };
  },
  async save({ viewing, payload, apiFn = api }) {
    return apiFn(`/viewings/${viewing.id}/outcome`, {
      method: "POST",
      body: {
        action: "feedback",
        feedback_text: payload.feedback_text,
      },
    });
  },
});

function viewingClientTitle(client, fallback = "") {
  const nm = String(client?.name || "").trim();
  if (nm) return nm;
  const disp = String(client?.display_phone || "").trim();
  if (/^\+?\d{7,13}$/.test(disp)) return disp.startsWith("+") ? disp : `+${disp}`;
  const lbl = String(client?.label || "").trim();
  if (lbl && !/^WA-ID|^lid:|^\d{14,}$/.test(lbl)) return lbl;
  return fallback;
}

function viewingClientPhoneLabel(client, tr) {
  if (client?.has_phone === false) return tr("No phone number");
  const disp = String(client?.display_phone || "").trim();
  if (/^\+?\d{7,13}$/.test(disp)) return disp.startsWith("+") ? disp : `+${disp}`;
  const raw = String(client?.phone || "").trim();
  if (/^\d{7,13}$/.test(raw)) return `+${raw}`;
  return tr("No phone number");
}

/**
 * Open the post-viewing action drawer using the Post-Viewing Actions Registry.
 * Intentionally provides NO skip button — feedback stays pending until saved.
 */
export function openPostViewingModal(viewing, { initialAction = "feedback", onSaved = null } = {}) {
  if (!viewing) return null;
  const lang = currentLanguage();
  const tr = (txt) => translateText(txt, lang);
  const actions = getPostViewingActions();
  let selectedKey = actions.some((a) => a.key === initialAction) ? initialAction : (actions[0]?.key || "");

  const clientTitle = viewingClientTitle(viewing.client, `#${viewing.id}`);
  const clientSub = viewing.client ? viewingClientPhoneLabel(viewing.client, tr) : "";
  const propSummary = viewing.property
    ? `${viewing.property.code}${viewing.property.title ? ` — ${viewing.property.title}` : ""}`
    : "";

  const d = drawer({
    title: tr("Viewing outcome"),
    body: `<div class="viewing-modal-meta">
        <div class="viewing-modal-client"><b dir="auto">${esc(clientTitle)}</b>${clientSub ? ` <bdi class="muted small">${esc(clientSub)}</bdi>` : ""}</div>
        <div class="muted small">${esc(fmtDate(viewing.scheduled_at))}${propSummary ? ` · <span dir="auto">${esc(propSummary)}</span>` : ""}</div>
      </div>
      <div class="viewing-outcome-tabs" id="vo-tabs"></div>
      <form id="vo-form" novalidate></form>`,
    footer: `<button type="submit" form="vo-form" class="btn primary" id="vo-submit">${esc(tr("Save"))}</button>`,
  });

  const tabsHost = d.body.querySelector("#vo-tabs");
  const form = d.body.querySelector("#vo-form");
  const submitBtn = d.footer.querySelector("#vo-submit");
  let activeController = null;

  function renderSelectedAction() {
    form.replaceChildren();
    tabsHost.replaceChildren();
    const action = POST_VIEWING_ACTIONS.get(selectedKey) || actions[0];
    if (!action) return;

    if (actions.length > 1) {
      for (const act of actions) {
        const b = document.createElement("button");
        b.type = "button";
        b.className = `btn small${act.key === action.key ? " primary" : ""}`;
        b.textContent = tr(act.label);
        b.onclick = () => {
          selectedKey = act.key;
          renderSelectedAction();
        };
        tabsHost.appendChild(b);
      }
      tabsHost.hidden = false;
    } else {
      tabsHost.hidden = true;
    }

    activeController = action.render({ viewing, container: form, lang });
    if (submitBtn) submitBtn.textContent = tr(action.key === "feedback" ? "Save feedback" : action.label);
    requestAnimationFrame(() => activeController?.focus?.());
  }

  form.onsubmit = async (ev) => {
    ev.preventDefault();
    const action = POST_VIEWING_ACTIONS.get(selectedKey) || actions[0];
    if (!action) return;
    const fieldErr = activeController?.validate?.();
    if (fieldErr) {
      showFieldErrors(form, { message: tr("Please complete the required fields."), fields: fieldErr });
      return;
    }
    const payload = activeController?.getPayload?.() || {};
    await withButtonLoading(submitBtn, async () => {
      try {
        const res = await action.save({ viewing, payload, apiFn: api });
        toast(tr("Viewing feedback saved."));
        d.close();
        window.dispatchEvent(new CustomEvent("mm:viewings-updated"));
        onSaved?.(res);
        if (action.key === "feedback") {
          openPostViewingNextStepsModal({ viewing: res?.viewing || res || viewing, onDone: onSaved });
        }
      } catch (err) {
        if (err instanceof ApiError && err.fields && Object.keys(err.fields).length) {
          showFieldErrors(form, err);
        } else {
          showFieldErrors(form, { message: err?.message || tr("Could not save feedback."), fields: {} });
        }
      }
    });
  };

  renderSelectedAction();
  return d;
}

/**
 * Post-viewing next steps prompt shown after recording viewing feedback:
 * lets the agent immediately schedule a follow-up viewing or add the client to the waitlist.
 */
export function openPostViewingNextStepsModal({ viewing = null, client = null, isManager = false, onDone = null } = {}) {
  const lang = currentLanguage();
  const tr = (txt) => translateText(txt, lang);
  const v = viewing?.viewing || viewing;
  const clientId = client?.id || v?.client_id || v?.client?.id || null;
  const clientObj = client || (clientId ? {
    id: clientId,
    name: v?.client_name || v?.client?.name || "",
    phone: v?.client_phone || v?.client?.phone || "",
    display_phone: v?.client?.display_phone || "",
    label: v?.client_label || v?.client_name || v?.client?.name || v?.client?.label || `#${clientId}`,
  } : null);

  const d = drawer({
    title: tr("Next step after viewing"),
    body: `<div class="viewing-next-cards">
      <button type="button" class="viewing-next-card viewing-next-action" id="vn-new-appt">
        <span class="viewing-next-card-icon">${iconMarkup("calendar", { className: "mm-inline-ic" })}</span>
        <span class="viewing-next-card-text">
          <strong>${esc(tr("A new appointment?"))}</strong>
          <span class="muted small">${esc(tr("Follow-up viewing"))}</span>
        </span>
      </button>

      <details class="viewing-next-card viewing-next-waitlist" id="vn-waitlist-card" open>
        <summary class="viewing-next-card-summary">
          <span class="viewing-next-card-icon">${iconMarkup("waitlist", { className: "mm-inline-ic" })}</span>
          <span class="viewing-next-card-text">
            <strong>${esc(tr("Quick Waitlist"))}</strong>
            <span class="wa-wl-status" id="vn-wl-status"></span>
          </span>
        </summary>
        <div class="viewing-next-waitlist-body">
          <div class="wa-wl-field">
            <label for="vn-wl-min">${esc(tr("Price Range (EGP)"))}</label>
            <div class="wa-wl-range">
              <input type="text" inputmode="decimal" data-thousands id="vn-wl-min" placeholder="${esc(tr("Min"))}">
              <span class="muted">-</span>
              <input type="text" inputmode="decimal" data-thousands id="vn-wl-max" placeholder="${esc(tr("Max"))}">
            </div>
          </div>
          <div class="wa-wl-field">
            <label for="vn-wl-gov">${esc(tr("Governorate"))}</label>
            <select id="vn-wl-gov"></select>
          </div>
          <div class="wa-wl-field">
            <label for="vn-wl-dist">${esc(tr("District"))}</label>
            <select id="vn-wl-dist" disabled></select>
          </div>
          <div class="wa-wl-hint">${esc(tr("Auto-saves instantly. Choose a price range, governorate and district, or both."))}</div>
        </div>
      </details>

      <button type="button" class="viewing-next-card viewing-next-action" id="vn-done">
        <span class="viewing-next-card-icon">${iconMarkup("check", { className: "mm-inline-ic" })}</span>
        <span class="viewing-next-card-text">
          <strong>${esc(tr("Done"))}</strong>
          <span class="muted small">${esc(tr("Finish"))}</span>
        </span>
      </button>
    </div>`,
  });

  d.body.querySelector("#vn-new-appt").onclick = () => {
    d.close();
    openViewingFormModal({ client: clientObj, isManager, onSaved: onDone });
  };

  d.body.querySelector("#vn-done").onclick = () => d.close();

  const wlCard = d.body.querySelector("#vn-waitlist-card");
  const wlMin = d.body.querySelector("#vn-wl-min");
  const wlMax = d.body.querySelector("#vn-wl-max");
  const wlGov = d.body.querySelector("#vn-wl-gov");
  const wlDist = d.body.querySelector("#vn-wl-dist");
  const wlStatus = d.body.querySelector("#vn-wl-status");

  if (!clientId) {
    wlCard.hidden = true;
    return d;
  }

  bindThousandsInputs(wlCard);

  let saveTimer = null;
  let lastSaved = { min: "", max: "", gov: "", dist: "" };
  let saving = false;

  const saveWaitlist = async () => {
    if (saving) return;
    const minRaw = wlMin.value.trim();
    const maxRaw = wlMax.value.trim();
    const govVal = wlGov.value;
    const distVal = wlDist.value;
    if (minRaw === lastSaved.min && maxRaw === lastSaved.max && govVal === lastSaved.gov && distVal === lastSaved.dist) {
      return;
    }
    const minVal = minRaw ? parseFormattedNumber(minRaw) : null;
    const maxVal = maxRaw ? parseFormattedNumber(maxRaw) : null;
    if (minVal != null && maxVal != null && minVal > maxVal) {
      wlStatus.textContent = tr("Min cannot exceed Max");
      wlStatus.className = "wa-wl-status";
      return;
    }
    saving = true;
    wlStatus.textContent = tr("Saving…");
    wlStatus.className = "wa-wl-status saving";
    try {
      await api(`/clients/${clientId}/waitlist`, {
        method: "PUT",
        body: {
          budget_min: minVal,
          budget_max: maxVal,
          governorate: govVal,
          district: distVal,
        },
      });
      lastSaved = { min: minRaw, max: maxRaw, gov: govVal, dist: distVal };
      wlStatus.textContent = tr("Saved");
      wlStatus.className = "wa-wl-status saved";
      onDone?.();
    } catch (err) {
      wlStatus.textContent = err?.message || tr("Error saving");
      wlStatus.className = "wa-wl-status";
    } finally {
      saving = false;
    }
  };

  const scheduleSave = () => {
    clearTimeout(saveTimer);
    saveTimer = setTimeout(saveWaitlist, 400);
  };

  wlMin.addEventListener("input", scheduleSave);
  wlMax.addEventListener("input", scheduleSave);

  (async () => {
    let existing = {};
    try {
      const cRes = await api(`/clients/${clientId}`);
      existing = (cRes?.client?.waitlist || [])[0] || {};
    } catch {
      existing = {};
    }
    if (!d.el.isConnected) return;
    if (existing.budget_min != null) {
      wlMin.value = String(existing.budget_min);
      wlMin.dispatchEvent(new Event("input", { bubbles: true }));
    }
    if (existing.budget_max != null) {
      wlMax.value = String(existing.budget_max);
      wlMax.dispatchEvent(new Event("input", { bubbles: true }));
    }
    await mountWaitlistLocationSelects(wlGov, wlDist, {
      initialGovernorate: existing.governorate || "",
      initialDistrict: existing.district || "",
      onChange: (kind) => {
        if (kind === "gov") {
          if (!wlGov.value || !wlDist.disabled) saveWaitlist();
        } else {
          saveWaitlist();
        }
      },
    });
    lastSaved = {
      min: wlMin.value.trim(),
      max: wlMax.value.trim(),
      gov: wlGov.value,
      dist: wlDist.value,
    };
  })();

  return d;
}

/**
 * Open Schedule / Edit Viewing drawer.
 * - Fixed date quick chips (Today / Tomorrow / Pick a date) interpreted in Africa/Cairo.
 * - Optional HQ property picker + agent/client selectors for managers.
 */
export async function openViewingFormModal({
  client = null,
  agentCode = "",
  initialViewing = null,
  isManager = false,
  onSaved = null,
} = {}) {
  const lang = currentLanguage();
  const tr = (txt) => translateText(txt, lang);
  const { today, tomorrow } = cairoTodayAndTomorrow();
  const isEdit = Boolean(initialViewing?.id);

  let initialDate = initialViewing?.cairo_date || today;
  let initialTime = initialViewing?.cairo_time || defaultViewingTime(initialDate);
  if (!isEdit && initialDate === today && !initialTime) {
    initialTime = defaultViewingTime(today);
  }

  const d = drawer({
    title: tr(isEdit ? "Edit viewing" : "Schedule viewing"),
    body: `<form id="viewing-form" novalidate class="form-narrow">
      <div class="viewing-form-context" id="vf-context"></div>
      <div class="field" id="vf-client-wrap" hidden>
        <label for="f-client_id">${esc(tr("Client"))}</label>
        <select id="f-client_id" name="client_id" data-searchable="true"></select>
      </div>
      <div class="field" id="vf-agent-wrap" hidden>
        <label for="f-agent">${esc(tr("Assigned agent"))}</label>
        <select id="f-agent" name="agent"></select>
      </div>
      <div class="field">
        <label>${esc(tr("Date (Cairo time)"))}</label>
        <div class="viewing-chip-row" id="vf-date-chips">
          <button type="button" class="btn small viewing-chip" data-chip="today">${esc(tr("Today"))}</button>
          <button type="button" class="btn small viewing-chip" data-chip="tomorrow">${esc(tr("Tomorrow"))}</button>
          <button type="button" class="btn small viewing-chip" data-chip="custom">${esc(tr("Pick a date"))}</button>
        </div>
        <div class="viewing-datetime-grid">
          <div class="field">
            <label for="f-scheduled_at">${esc(tr("Date"))}</label>
            <input id="f-scheduled_at" name="scheduled_at" type="date" min="${esc(today)}" value="${esc(initialDate)}" required>
          </div>
          <div class="field">
            <label for="f-viewing_time">${esc(tr("Time"))}</label>
            <input id="f-viewing_time" name="viewing_time" type="time" value="${esc(initialTime)}" required>
          </div>
        </div>
      </div>
      <div class="field">
        <label for="f-property_code">${esc(tr("Property (optional)"))}</label>
        <select id="f-property_code" name="property_code" data-searchable="true">
          <option value="">${esc(tr("No specific property"))}</option>
        </select>
      </div>
    </form>`,
    footer: `<button type="button" class="btn" data-close>${esc(tr("Cancel"))}</button>
      <button type="submit" form="viewing-form" class="btn primary" id="vf-submit">${esc(tr(isEdit ? "Save changes" : "Schedule viewing"))}</button>`,
  });

  const form = d.body.querySelector("#viewing-form");
  const submitBtn = d.footer.querySelector("#vf-submit");
  const contextBox = form.querySelector("#vf-context");
  const clientWrap = form.querySelector("#vf-client-wrap");
  const clientSelect = form.querySelector("#f-client_id");
  const agentWrap = form.querySelector("#vf-agent-wrap");
  const agentSelect = form.querySelector("#f-agent");
  const dateInput = form.querySelector("#f-scheduled_at");
  const timeInput = form.querySelector("#f-viewing_time");
  const propSelect = form.querySelector("#f-property_code");
  const chipsRow = form.querySelector("#vf-date-chips");

  const resolvedClient = client || initialViewing?.client || null;
  if (resolvedClient && (resolvedClient.name || resolvedClient.label || resolvedClient.display_phone || resolvedClient.phone)) {
    const cname = viewingClientTitle(resolvedClient, tr("Unnamed client"));
    const cphone = viewingClientPhoneLabel(resolvedClient, tr);
    contextBox.innerHTML = `<div class="viewing-context-pill">
      <span class="muted small">${esc(tr("Client"))}:</span>
      <b dir="auto">${esc(cname)}</b>
      ${cphone ? `<bdi class="muted small">${esc(cphone)}</bdi>` : ""}
    </div>`;
  }

  function syncDateChips() {
    const cur = dateInput.value;
    let activeKey = "custom";
    if (cur === today) activeKey = "today";
    else if (cur === tomorrow) activeKey = "tomorrow";
    chipsRow.querySelectorAll(".viewing-chip").forEach((btn) => {
      const on = btn.dataset.chip === activeKey;
      btn.classList.toggle("is-active", on);
      btn.setAttribute("aria-pressed", String(on));
    });
  }

  chipsRow.addEventListener("click", (ev) => {
    const chip = ev.target.closest("[data-chip]");
    if (!chip) return;
    const kind = chip.dataset.chip;
    if (kind === "today") {
      dateInput.value = today;
      if (!isEdit) timeInput.value = defaultViewingTime(today);
    } else if (kind === "tomorrow") {
      dateInput.value = tomorrow;
      if (!isEdit) timeInput.value = defaultViewingTime(tomorrow);
    } else {
      dateInput.focus();
      dateInput.showPicker?.();
    }
    syncDateChips();
  });
  dateInput.addEventListener("change", syncDateChips);
  syncDateChips();

  // Populate HQ property options, plus client & agent pickers for managers
  const needsClientPicker = isManager && !isEdit && !resolvedClient?.id;
  const needsAgentPicker = isManager;

  const [propsRes, clientsRes, agentsRes] = await Promise.all([
    api("/properties?per_page=100").catch(() => ({ items: [] })),
    needsClientPicker ? api("/clients?per_page=100").catch(() => ({ items: [] })) : Promise.resolve(null),
    needsAgentPicker ? api("/clients/agents").catch(() => ({ agents: [] })) : Promise.resolve(null),
  ]);

  if (!d.el.isConnected) return d;

  const selectedPropCode = initialViewing?.property?.code || "";
  const propItems = Array.isArray(propsRes?.items) ? propsRes.items : [];
  for (const p of propItems) {
    if (!p?.code) continue;
    const opt = document.createElement("option");
    opt.value = p.code;
    const loc = [p.city, p.governorate].filter(Boolean).join(", ");
    opt.textContent = `${p.code} — ${p.title || p.property_type || ""}${loc ? ` (${loc})` : ""}`;
    if (selectedPropCode === p.code) opt.selected = true;
    propSelect.appendChild(opt);
  }

  if (needsClientPicker && clientsRes) {
    clientWrap.hidden = false;
    const emptyOpt = document.createElement("option");
    emptyOpt.value = "";
    emptyOpt.textContent = tr("Select a client…");
    clientSelect.appendChild(emptyOpt);
    for (const c of (clientsRes.items || [])) {
      const opt = document.createElement("option");
      opt.value = String(c.id);
      opt.textContent = `${viewingClientTitle(c, tr("Unnamed client"))} (${viewingClientPhoneLabel(c, tr)})`;
      clientSelect.appendChild(opt);
    }
  } else {
    clientWrap?.remove();
  }

  if (needsAgentPicker && agentsRes) {
    agentWrap.hidden = false;
    const preferredAgent = initialViewing?.agent?.code || agentCode || resolvedClient?.owner_agent?.code || "";
    for (const ag of (agentsRes.agents || [])) {
      const opt = document.createElement("option");
      opt.value = ag.code;
      opt.textContent = `${ag.name} (${ag.code})`;
      if (preferredAgent === ag.code) opt.selected = true;
      agentSelect.appendChild(opt);
    }
  } else {
    agentWrap?.remove();
  }

  upgradeSelects(form);

  form.onsubmit = async (ev) => {
    ev.preventDefault();
    const dateVal = dateInput.value;
    const timeVal = timeInput.value;
    if (!dateVal || !timeVal) {
      showFieldErrors(form, {
        message: tr("Choose a viewing date and time."),
        fields: { scheduled_at: "Choose a viewing date and time." },
      });
      return;
    }
    const clientId = resolvedClient?.id || Number(clientSelect.value || 0);
    if (!isEdit && !clientId) {
      showFieldErrors(form, {
        message: tr("Select a client."),
        fields: { client_id: "Select a client." },
      });
      return;
    }

    const body = {
      scheduled_at: `${dateVal}T${timeVal}:00`,
      property_code: propSelect.value || "",
    };
    if (!isEdit) body.client_id = clientId;
    if (needsAgentPicker && agentSelect.value) {
      body.agent = agentSelect.value;
    } else if (!isEdit && agentCode) {
      body.agent = agentCode;
    }

    await withButtonLoading(submitBtn, async () => {
      try {
        const res = isEdit
          ? await api(`/viewings/${initialViewing.id}`, { method: "PATCH", body })
          : await api("/viewings", { method: "POST", body });
        d.close();
        toast(tr(isEdit ? "Viewing updated." : "Viewing scheduled."));
        if (res?.overlap_warning?.message) {
          toast(translateText(res.overlap_warning.message, lang));
        }
        window.dispatchEvent(new CustomEvent("mm:viewings-updated"));
        onSaved?.(res);
      } catch (err) {
        if (err instanceof ApiError && err.fields && Object.keys(err.fields).length) {
          showFieldErrors(form, err);
        } else {
          showFieldErrors(form, { message: err?.message || tr("Could not save viewing."), fields: {} });
        }
      }
    });
  };

  return d;
}

/**
 * Mount the persistent floating Viewing Bubble across all authenticated app pages.
 */
export function mountViewingBubble({ signal } = {}) {
  if (typeof document === "undefined") return () => {};
  document.querySelectorAll(".viewing-bubble").forEach((n) => n.remove());

  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "viewing-bubble";
  btn.id = "viewing-bubble";
  btn.hidden = true;
  btn.setAttribute("aria-live", "polite");
  document.body.appendChild(btn);

  let state = {
    serverOffsetMs: 0,
    items: [],
    totalCount: 0,
  };
  let inflight = null;

  function pickDisplayItem() {
    const lang = currentLanguage();
    const withState = state.items.map((item) => {
      const cd = formatBubbleCountdown(item.scheduled_at, state.serverOffsetMs, lang);
      const awaiting = Boolean(item.awaiting_feedback || (cd.awaitingFeedback && !(item.feedback_text || "").trim()));
      return { item, cd, awaiting };
    });
    const awaitingFirst = withState.find((x) => x.awaiting);
    if (awaitingFirst) return { ...awaitingFirst, all: withState };
    return withState[0] ? { ...withState[0], all: withState } : { item: null, cd: null, awaiting: false, all: [] };
  }

  function syncBubbleHost() {
    if (!btn.isConnected && !document.body) return;
    const docks = [...document.querySelectorAll("[data-viewing-bubble-dock]")];
    const activeDock = docks.find((d) => d.isConnected && !d.hidden && !d.closest("[hidden], .is-closing"));
    if (activeDock) {
      if (btn.parentElement !== activeDock) activeDock.appendChild(btn);
      btn.classList.add("is-docked");
    } else {
      if (btn.parentElement !== document.body) document.body.appendChild(btn);
      btn.classList.remove("is-docked");
    }
  }

  function renderBubble() {
    syncBubbleHost();
    if (!btn.isConnected) return;
    if (!state.items.length) {
      btn.hidden = true;
      return;
    }
    const lang = currentLanguage();
    const tr = (txt) => translateText(txt, lang);
    const { item, cd, awaiting, all } = pickDisplayItem();
    if (!item) {
      btn.hidden = true;
      return;
    }

    const count = all.length;
    const awaitingCount = all.filter((x) => x.awaiting).length;
    const clientName = viewingClientTitle(item.client, tr("Viewing"));
    const statusText = awaiting
      ? tr("Write feedback")
      : (cd?.label || (item.cairo_time || ""));

    btn.hidden = false;
    btn.classList.toggle("is-awaiting-feedback", awaiting);
    btn.classList.toggle("has-multiple", count > 1);
    btn.setAttribute(
      "aria-label",
      `${tr("Viewing")}: ${clientName} — ${statusText}${count > 1 ? ` (${count})` : ""}`,
    );

    btn.innerHTML = `<span class="viewing-bubble-icon">${iconMarkup(awaiting ? "edit" : "clock", { className: "mm-inline-ic" })}</span>
      <span class="viewing-bubble-body">
        <span class="viewing-bubble-title" dir="auto">${esc(clientName)}</span>
        <span class="viewing-bubble-sub">${esc(statusText)}${item.property?.code ? ` · ${esc(item.property.code)}` : ""}</span>
      </span>
      ${count > 1 ? `<span class="viewing-bubble-count" title="${esc(tr("Active viewings"))}">${awaitingCount > 0 ? `${awaitingCount}/${count}` : count}</span>` : ""}`;
  }

  async function refreshBubble() {
    if (inflight) return inflight;
    inflight = api("/viewings/bubble", { signal })
      .then((res) => {
        if (signal?.aborted) return;
        const parsedServer = res?.server_now ? Date.parse(res.server_now) : NaN;
        state.serverOffsetMs = Number.isNaN(parsedServer) ? 0 : parsedServer - Date.now();
        state.items = Array.isArray(res?.items) ? res.items : [];
        state.totalCount = Number(res?.total_count || state.items.length || 0);
        renderBubble();
      })
      .catch(() => {
        // Keep current state silently on transient network hiccup
      })
      .finally(() => {
        inflight = null;
      });
    return inflight;
  }

  function openBubbleListDrawer() {
    const lang = currentLanguage();
    const tr = (txt) => translateText(txt, lang);
    const { all } = pickDisplayItem();
    if (!all.length) return;

    // Single awaiting-feedback viewing: open feedback modal directly on click/tap.
    if (all.length === 1 && all[0].awaiting) {
      openPostViewingModal(all[0].item, { onSaved: () => refreshBubble() });
      return;
    }

    const d = drawer({
      title: tr("Today's viewings & pending feedback"),
      body: `<div class="viewing-bubble-list" id="vb-list"></div>`,
    });
    const listEl = d.body.querySelector("#vb-list");

    for (const { item, cd, awaiting } of all) {
      const card = document.createElement("div");
      card.className = `viewing-bubble-item${awaiting ? " is-awaiting" : ""}`;
      const cname = viewingClientTitle(item.client, `#${item.id}`);
      const csub = item.client ? viewingClientPhoneLabel(item.client, tr) : "";
      const propLabel = item.property ? `${item.property.code}${item.property.title ? ` · ${item.property.title}` : ""}` : "";
      const timeMeta = `${fmtDate(item.scheduled_at)} (${awaiting ? tr("Awaiting feedback") : (cd?.label || "")})`;

      card.innerHTML = `<div class="viewing-bubble-item-head">
          <div>
            <b dir="auto">${esc(cname)}</b>
            ${csub ? `<bdi class="muted small"> ${esc(csub)}</bdi>` : ""}
          </div>
          <span class="badge ${awaiting ? "disabled" : "active"}">${esc(awaiting ? tr("Write feedback") : (item.cairo_time || tr("Scheduled")))}</span>
        </div>
        <div class="muted small">${esc(timeMeta)}${propLabel ? ` · <span dir="auto">${esc(propLabel)}</span>` : ""}</div>
        <div class="viewing-bubble-item-actions" data-vb-actions></div>`;

      const actHost = card.querySelector("[data-vb-actions]");
      if (item.can_submit_feedback) {
        const fbBtn = document.createElement("button");
        fbBtn.type = "button";
        fbBtn.className = `btn small${awaiting ? " primary" : ""}`;
        fbBtn.textContent = tr("Add viewing notes & finish");
        fbBtn.onclick = () => {
          d.close();
          openPostViewingModal(item, { onSaved: () => refreshBubble() });
        };
        actHost.appendChild(fbBtn);
      }
      if (!item.restricted && item.client_id) {
        const clientLink = document.createElement("a");
        clientLink.className = "btn small";
        clientLink.href = `#clients/${item.client_id}`;
        clientLink.textContent = tr("Open client");
        clientLink.onclick = () => d.close();
        actHost.appendChild(clientLink);
      }
      if (item.can_edit) {
        const editBtn = document.createElement("button");
        editBtn.type = "button";
        editBtn.className = "btn small";
        editBtn.textContent = tr("Edit");
        editBtn.onclick = () => {
          d.close();
          openViewingFormModal({
            initialViewing: item,
            isManager: Boolean(item.can_transfer || !item.restricted && item.owner_agent?.code && item.owner_agent.code !== item.agent?.code),
            onSaved: () => refreshBubble(),
          });
        };
        actHost.appendChild(editBtn);
      }
      if (item.can_cancel) {
        const cancelBtn = document.createElement("button");
        cancelBtn.type = "button";
        cancelBtn.className = "btn small danger";
        cancelBtn.textContent = tr("Cancel viewing");
        cancelBtn.onclick = async () => {
          const ok = await confirmDialog("Cancel this scheduled viewing?", "Cancel viewing");
          if (!ok) return;
          await api(`/viewings/${item.id}/cancel`, { method: "POST" });
          toast(tr("Viewing cancelled."));
          d.close();
          window.dispatchEvent(new CustomEvent("mm:viewings-updated"));
          refreshBubble();
        };
        actHost.appendChild(cancelBtn);
      }

      listEl.appendChild(card);
    }
  }

  btn.addEventListener("click", openBubbleListDrawer);

  const pollTimer = setInterval(refreshBubble, 30000);
  const tickTimer = setInterval(renderBubble, 30000);
  const onMutated = () => refreshBubble();
  const onDockSync = () => syncBubbleHost();
  window.addEventListener("mm:data-mutated", onMutated, { signal });
  window.addEventListener("mm:viewings-updated", onMutated, { signal });
  window.addEventListener("mm:language-apply", () => renderBubble(), { signal });
  window.addEventListener("mm:viewing-bubble-dock-refresh", onDockSync, { signal });
  window.addEventListener("hashchange", () => setTimeout(syncBubbleHost, 80), { signal });
  window.addEventListener("mm:before-route-leave", () => {
    if (btn.parentElement !== document.body) document.body.appendChild(btn);
    btn.classList.remove("is-docked");
  }, { signal });

  const cleanup = () => {
    clearInterval(pollTimer);
    clearInterval(tickTimer);
    btn.remove();
  };
  signal?.addEventListener("abort", cleanup, { once: true });

  refreshBubble();
  return cleanup;
}
