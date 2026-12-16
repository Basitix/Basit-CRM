/**
 * Shared Agent Property Assignment dialog.
 */
import { api, esc, has, toast } from "./api.js";
import { currentLanguage, translateText } from "./i18n.js";
import { isOffline } from "./dataLayer.js";

export async function useAssignProperties(ctx, options = {}) {
  const user = ctx?.state?.user;
  if (!has(user, "properties.assign")) return null;
  if (isOffline()) {
    toast(tr("Available when you're online."));
    return null;
  }
  if (document.querySelector("dialog.assign-prop-dialog[open]")) return null;

  const lang = currentLanguage();
  const tr = (text) => translateText(text, lang);
  const propertyIds = [...new Set((options.propertyIds || []).map((v) => String(v || "").trim()).filter(Boolean))];
  const presetAgentIds = [...new Set((options.agentIds || []).map((v) => String(v || "").trim()).filter(Boolean))];

  const dlg = document.createElement("dialog");
  dlg.className = "assign-prop-dialog";
  dlg.innerHTML = `<form class="assign-prop-form">
    <div class="assign-prop-head">
      <div>
        <h2>${esc(tr("Assign properties"))}</h2>
        <p class="muted small">${esc(tr("Create a campaign and choose who receives these properties."))}</p>
      </div>
      <button type="button" class="btn ghost small" data-close-dlg aria-label="${esc(tr("Close"))}">&times;</button>
    </div>
    <div class="assign-prop-grid">
      <div class="field"><label for="assign-campaign-name">${esc(tr("Campaign name"))}</label><input class="input" id="assign-campaign-name" name="name" maxlength="120" placeholder="${esc(tr("Optional"))}"></div>
      <div class="field"><label for="assign-duration">${esc(tr("Duration"))}</label><select class="input" id="assign-duration" name="duration" disabled><option value="">${esc(tr("Loading…"))}</option></select></div>
    </div>
    <div class="field"><label for="assign-agent-search">${esc(tr("Agents"))}</label><input class="input" id="assign-agent-search" placeholder="${esc(tr("Search agents"))}" autocomplete="off"><div class="assign-prop-list" id="assign-agent-list"><div class="muted small">${esc(tr("Loading…"))}</div></div></div>
    ${propertyIds.length
      ? `<div class="field"><label>${esc(tr("Properties"))}</label><div class="assign-prop-chips">${propertyIds.map((code) => `<span class="chip">${esc(code)}</span>`).join("")}</div></div>`
      : `<div class="field"><label for="assign-property-search">${esc(tr("Properties"))}</label><input class="input" id="assign-property-search" placeholder="${esc(tr("Search properties"))}" autocomplete="off"><div class="assign-prop-selection muted small" id="assign-property-selection">${esc(tr("0 properties selected"))}</div><div class="assign-prop-list" id="assign-property-list"><div class="muted small">${esc(tr("Search properties by ID or title"))}</div></div></div>`}
    <div class="assign-prop-actions">
      <button type="button" class="btn ghost" data-close-dlg>${esc(tr("Cancel"))}</button>
      <button type="submit" class="btn primary" data-submit disabled>${esc(tr("Create assignment"))}</button>
    </div>
  </form>`;
  document.body.appendChild(dlg);
  dlg.showModal();
  dlg.querySelectorAll("[data-close-dlg]").forEach((button) => { button.onclick = () => dlg.close(); });
  dlg.addEventListener("close", () => dlg.remove(), { once: true });

  const agentList = dlg.querySelector("#assign-agent-list");
  const propertyList = dlg.querySelector("#assign-property-list");
  const propertySearch = dlg.querySelector("#assign-property-search");
  const agentSearch = dlg.querySelector("#assign-agent-search");
  const duration = dlg.querySelector('[name="duration"]');
  const submit = dlg.querySelector("[data-submit]");
  const selectedProperties = new Set(propertyIds);
  const selectedAgents = new Set();
  let agents = [];
  let propertySearchTimer = null;
  let propertySearchSequence = 0;
  let propertySearchAbort = null;
  let presetsLoaded = false;
  let agentsLoaded = false;

  const updateSubmitAvailability = () => {
    submit.disabled = !(presetsLoaded && agentsLoaded);
  };

  const renderAgents = () => {
    const q = String(agentSearch?.value || "").trim().toLowerCase();
    const filtered = agents.filter((a) => !q || `${a.name} ${a.code}`.toLowerCase().includes(q));
    agentList.innerHTML = filtered.map((a) => `
      <label class="assign-pick-row">
        <input type="checkbox" name="agent" value="${esc(a.id)}" ${selectedAgents.has(Number(a.id)) ? "checked" : ""}>
        <span><strong>${esc(a.name)}</strong> <span class="code muted">${esc(a.code)}</span></span>
      </label>`).join("") || `<div class="empty">${esc(tr("No agents found."))}</div>`;
    agentList.querySelectorAll('input[name="agent"]').forEach((input) => {
      input.onchange = () => {
        const id = Number(input.value);
        if (input.checked) selectedAgents.add(id);
        else selectedAgents.delete(id);
      };
    });
  };

  api("/assignments/agents").then((agentsRes) => {
    agents = Array.isArray(agentsRes.agents) ? agentsRes.agents : [];
    const presetTokens = new Set(presetAgentIds.map((v) => String(v).trim().toUpperCase()).filter(Boolean));
    for (const a of agents) {
      if (presetTokens.has(String(a.id)) || presetTokens.has(String(a.code || "").toUpperCase())) {
        selectedAgents.add(Number(a.id));
      }
    }
    agentsLoaded = true;
    agentSearch?.addEventListener("input", renderAgents);
    renderAgents();
  }).catch((err) => {
    if (ctx.fail(err)) return;
    agentList.innerHTML = `<div class="notice">${esc(err.message || tr("Could not load agents."))}</div>`;
  }).finally(updateSubmitAvailability);

  api("/assignments/presets").then((presetsRes) => {
    const presets = Array.isArray(presetsRes.presets) ? presetsRes.presets : [];
    if (!presets.length) {
      duration.innerHTML = `<option value="">${esc(tr("No durations available"))}</option>`;
      return;
    }
    duration.innerHTML = presets.map((p) => `<option value="${esc(p.id)}">${esc(tr(p.label))}</option>`).join("");
    duration.disabled = false;
    presetsLoaded = true;
  }).catch((err) => {
    duration.innerHTML = `<option value="">${esc(tr("Could not load durations"))}</option>`;
    if (ctx.fail(err)) return;
    toast(err.message || tr("Could not load durations."));
  }).finally(updateSubmitAvailability);

  const searchProperties = async () => {
    if (!propertyList) return;
    const q = String(propertySearch?.value || "").trim();
    const sequence = ++propertySearchSequence;
    propertySearchAbort?.abort();
    const ac = new AbortController();
    propertySearchAbort = ac;
    try {
      const qs = new URLSearchParams({ page: "1", per_page: "100" });
      if (q) qs.set("q", q);
      const res = await api(`/properties?${qs}`, { coreBrain: false, signal: ac.signal });
      if (sequence !== propertySearchSequence || !dlg.open) return;
      const items = Array.isArray(res.items) ? res.items : [];
      const filtered = q
        ? items.filter((p) => `${p.code} ${p.title || ""}`.toLowerCase().includes(q.toLowerCase()))
        : items;
      propertyList.innerHTML = filtered.slice(0, 40).map((p) => `
        <label class="assign-pick-row">
          <input type="checkbox" name="property" value="${esc(p.code)}" ${selectedProperties.has(String(p.code)) ? "checked" : ""}>
          <span><bdi class="code">${esc(p.code)}</bdi> <span>${esc(p.title || "")}</span></span>
        </label>`).join("") || `<div class="empty">${esc(tr("No properties found."))}</div>`;
      propertyList.querySelectorAll('input[name="property"]').forEach((input) => {
        input.onchange = () => {
          if (input.checked) selectedProperties.add(input.value);
          else selectedProperties.delete(input.value);
          updatePropertySelection();
        };
      });
      updatePropertySelection();
    } catch (err) {
      if (err?.name === "AbortError" || sequence !== propertySearchSequence || !dlg.open) return;
      if (ctx.fail(err)) return;
      propertyList.innerHTML = `<div class="notice">${esc(err.message || tr("Could not load properties."))}</div>`;
    }
  };
  const updatePropertySelection = () => {
    const host = dlg.querySelector("#assign-property-selection");
    if (!host) return;
    const count = selectedProperties.size;
    host.textContent = tr(count === 1 ? "{count} property selected" : "{count} properties selected").replace("{count}", String(count));
  };
  propertySearch?.addEventListener("input", () => {
    clearTimeout(propertySearchTimer);
    propertySearchTimer = setTimeout(searchProperties, 180);
  });
  dlg.addEventListener("close", () => {
    clearTimeout(propertySearchTimer);
    propertySearchAbort?.abort();
  }, { once: true });
  if (propertyList) searchProperties();

  dlg.querySelector("form").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const agentIds = [...selectedAgents];
    const form = ev.currentTarget;
    const name = String(new FormData(form).get("name") || "").trim();
    const presetId = Number(duration.value);
    if (!agentIds.length) { toast(tr("Choose at least one agent.")); return; }
    if (!selectedProperties.size) { toast(tr("Choose at least one property.")); return; }
    if (!Number.isFinite(presetId) || presetId <= 0) { toast(tr("Choose a duration.")); return; }
    submit.disabled = true;
    submit.setAttribute("aria-busy", "true");
    try {
      const res = await api("/assignments/batches", {
        method: "POST",
        body: { name, preset_id: presetId, agent_ids: agentIds, property_ids: [...selectedProperties] },
      });
      const warnings = Array.isArray(res.warnings) ? res.warnings : [];
      if (warnings.length) {
        const warningText = String(warnings[0]?.message || warnings[0] || tr("Assignment created with overlap warnings."));
        toast(`${tr("Assignment created with overlap warnings.")} ${warningText}`, { variant: "warning" });
      } else {
        toast(tr("Assignment created."), { variant: "success" });
      }
      dlg.close();
      options.onDone?.(res);
    } catch (err) {
      if (ctx.fail(err)) return;
      toast(err.message || tr("Could not create assignment."));
    } finally {
      submit.disabled = false;
      submit.removeAttribute("aria-busy");
    }
  });

  return null;
}
