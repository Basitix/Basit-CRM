import { api, esc, fmtDate, toast, showFieldErrors, ApiError, drawer, input, confirmDialog, setButtonLoading, withButtonLoading } from "./api.js";
import { openWizard } from "./settings.js";
import { renderMediaSection } from "./devmedia.js";
import { renderLogSection } from "./devlog.js";
import { createAppearanceControl, createLanguageControl } from "./components/AppearanceControl.js";
import { createInstallAppControl } from "./pwa.js";
import { t } from "./i18n.js";

const developerAnnouncementsMarkup = (announcements) => announcements.length
  ? `<ul class="list">${announcements.map((a) => `<li class="stack"><div><b>${esc(a.title)}</b> <span class="muted small">${esc(fmtDate(a.created_at))} · ${a.read ? "read" : "unread"}</span><p>${esc(a.body)}</p></div><button class="btn danger" data-ann-delete="${a.id}">Delete announcement</button></li>`).join("")}</ul>`
  : '<p class="muted small">None sent yet.</p>';

function brightDataCardInnerHtml(bdCfg) {
  const tokens = Array.isArray(bdCfg?.tokens) ? bdCfg.tokens : [];
  const source = bdCfg?.source || "none";
  const count = Number(bdCfg?.token_count ?? tokens.length ?? 0);
  const badge = count > 0
    ? `<span class="badge with-dot active">Active · ${count} token${count === 1 ? "" : "s"} (${source === "database" ? "Encrypted in CRM" : "Server .env"})</span>`
    : '<span class="badge disabled">Not configured</span>';
  const rowsHtml = tokens.length
    ? `<div class="table-wrap" style="margin-bottom:14px;"><table><thead><tr><th>Priority</th><th>API Token</th><th>Status</th><th></th></tr></thead><tbody>${tokens.map((t) => `
      <tr>
        <td class="code muted">#${t.index + 1}</td>
        <td><span class="code small">${esc(t.masked)}</span></td>
        <td>${t.in_cooldown
          ? `<span class="badge disabled">Cooldown (${t.cooldown_remaining_seconds}s)</span>`
          : '<span class="badge active">Healthy</span>'}</td>
        <td class="right">${source === "database"
          ? `<button type="button" class="btn small danger" data-bd-remove="${t.index}">Remove</button>`
          : '<span class="muted small">.env</span>'}</td>
      </tr>`).join("")}</tbody></table></div>`
    : '<p class="muted small" style="margin-bottom:12px;">No Bright Data tokens configured yet. Add one or more tokens below to enable automatic Facebook post scraping from incoming WhatsApp links.</p>';
  const envNotice = source === "env"
    ? '<div class="banner" role="status" style="margin-bottom:12px;">Currently reading tokens from server <code>.env</code>. Adding tokens here stores an encrypted failover list in the CRM and overrides <code>.env</code>.</div>'
    : "";
  return `
    <div class="page-head">
      <div>
        <h2>Bright Data Scraping Tokens</h2>
        <p class="muted small">Scrapes Facebook post links from incoming WhatsApp <code>contextInfo</code> messages to detect property IDs automatically. Multiple tokens are tried in priority order (#1, #2, …) with automatic failover on rate limits, quota errors, or timeouts.</p>
      </div>
      ${badge}
    </div>
    ${envNotice}
    ${rowsHtml}
    <form id="brightdata-form" novalidate class="form-narrow">
      <div class="field">
        <label for="f-tokens">Add API token(s) — one per line or comma-separated</label>
        <textarea id="f-tokens" name="tokens" rows="4" spellcheck="false" autocomplete="off" placeholder="Paste one or more Bright Data API tokens, e.g.&#10;bd_token_1&#10;bd_token_2"></textarea>
        <span class="muted small">Tokens are encrypted at rest and never shown again in full after saving.</span>
      </div>
      ${input("dataset_id", "Facebook Posts Dataset ID", bdCfg?.dataset_id || "gd_lyclm1571iy3mv57zw", { hint: "Default Facebook posts dataset: gd_lyclm1571iy3mv57zw" })}
      <div class="wa-btn-row">
        <button class="btn primary" type="submit">Add Token(s) &amp; Save</button>
        <button class="btn" type="button" id="btn-bd-replace">Replace All Tokens</button>
        ${tokens.length ? '<button class="btn" type="button" id="btn-bd-reset-cooldowns">Reset Cooldowns</button>' : ""}
        ${source === "database" ? '<button class="btn danger" type="button" id="btn-bd-clear">Clear Saved Tokens</button>' : ""}
      </div>
    </form>`;
}

export async function renderDeveloper(el, ctx, opts = {}) {
  const [ov, acc, ann, lineList, permissions, changeRequests] = await Promise.all([
    api("/dev/overview"), api("/accounts?status="), api("/dev/announcements"),
    api("/dev/whatsapp/lines"), api("/dev/permissions"), api("/dev/account-change-requests"),
  ]);
  const lim = ov.limits, authLim = ov.auth_limits, tr = ov.traffic, auto = ov.automation, perms = permissions.permissions;
  const activeProvider = ov.whatsapp_provider || auto.whatsapp_provider || lineList.whatsapp_provider || "official";
  const evoCfg = ov.evolution || { base_url: auto.evolution_base_url || "http://127.0.0.1:8080", has_api_key: true, webhook_url: "" };
  const bdCfg = ov.brightdata || { configured: false, source: "none", token_count: 0, tokens: [], dataset_id: "gd_lyclm1571iy3mv57zw" };
  const traceNote = opts.traceMsg || "";
  const traceKind = opts.traceKind || "";

  // Keep the owner line available even if an older API response only contains agent lines.
  const owner = acc.accounts.find((a) => a.role === "owner");
  const lines = [...lineList.lines];
  if (owner && !lines.some((l) => l.agent.code === owner.code)) {
    lines.unshift({ agent: { code: owner.code, name: owner.display_name + " (Owner)" },
      complete: false, has_line: false, display_number: "", last_webhook_at: null });
  }

  el.innerHTML = `
    <nav class="dev-sections" aria-label="Developer settings sections">${[
      ["dev-wa-provider", "WhatsApp Provider"], ["dev-lines", "WhatsApp lines"], ["dev-brightdata", "Bright Data Tokens"], ["dev-name", "App name"],
      ["dev-license", "License"], ["dev-settings", "App settings"],
      ["dev-ai-guidance", "How AI works"], ["dev-ai-parse-prompt", "AI property parser prompt"],
      ["dev-simulator", "Message simulator"], ["dev-permissions", "Permissions"], ["dev-media", "Media & maintenance"], ["dev-log", "Live log"],
      ["dev-retries", "Password retries"], ["dev-traffic", "AI traffic"], ["dev-announcements", "Announcements"],
      ["dev-account-changes", "Account change requests"], ["dev-accounts", "Accounts"], ["dev-password", "My password"],
    ].map(([id, label]) => `<button class="btn" type="button" data-target="${id}">${label}</button>`).join("")}<button class="btn danger" type="button" id="dev-top-signout-btn">${t("sign_out", ctx.state.user?.language || "en")}</button></nav>
    ${ov.whatsapp_problem ? `<div class="banner" role="status">WhatsApp ${esc(ov.whatsapp_problem.account ? `line for ${ov.whatsapp_problem.account}` : "connection")}: ${esc(ov.whatsapp_problem.kind)} &mdash; ${esc(ov.whatsapp_problem.message)} <span class="muted small">${esc(fmtDate(ov.whatsapp_problem.at))}</span></div>` : ""}

    <div class="card" id="dev-wa-provider">
      <div class="page-head">
        <div>
          <h2>WhatsApp Provider</h2>
          <p class="muted small">Switch the entire CRM between <b>WhatsApp Official (Meta Cloud API)</b> and <b>Evolution API (QR Code)</b>. When Evolution API is active, WhatsApp message costs are removed from Owner Settings and lines connect via QR scan with no 24-hour window restriction.</p>
        </div>
        <span class="badge with-dot active" id="wa-provider-badge">${activeProvider === "evolution" ? "Active: Evolution API (No Cost)" : "Active: WhatsApp Official"}</span>
      </div>
      <div class="wa-provider-grid">
        <div class="card wa-provider-card ${activeProvider === "official" ? "is-selected" : ""}">
          <div class="wa-provider-head">
            <b>WhatsApp Official (Meta Cloud API)</b>
            ${activeProvider === "official" ? '<span class="badge active">Selected</span>' : '<span class="badge disabled">Inactive</span>'}
          </div>
          <p class="muted small wa-provider-copy">Official Meta Business Platform. Uses Graph API tokens, requires 24-hour template windows, and tracks per-message USD cost in Owner Settings.</p>
          <div class="wa-btn-row">
            <button type="button" class="btn ${activeProvider === "official" ? "" : "primary"}" data-switch-provider="official" ${activeProvider === "official" ? "disabled" : ""}>
              ${activeProvider === "official" ? "Currently Using Official API" : "Switch to WhatsApp Official"}
            </button>
          </div>
        </div>
        <div class="card wa-provider-card ${activeProvider === "evolution" ? "is-selected" : ""}">
          <div class="wa-provider-head">
            <b>Evolution API (QR Code Mirror)</b>
            ${activeProvider === "evolution" ? '<span class="badge active">Selected</span>' : '<span class="badge disabled">Inactive</span>'}
          </div>
          <p class="muted small wa-provider-copy">Link agent phones directly by scanning a QR code. Passive message mirroring, unrestricted replies anytime, and <b>removes WhatsApp cost</b> from Owner Settings.</p>
          <div class="wa-btn-row">
            <button type="button" class="btn ${activeProvider === "evolution" ? "" : "primary"}" data-switch-provider="evolution" ${activeProvider === "evolution" ? "disabled" : ""}>
              ${activeProvider === "evolution" ? "Currently Using Evolution API" : "Switch to Evolution API"}
            </button>
            ${activeProvider === "evolution" ? '<button type="button" class="btn" id="btn-verify-provider-inline">Verify &amp; Trace Evolution</button>' : ""}
          </div>
        </div>
      </div>
      <div id="wa-provider-trace" class="wa-trace-box ${traceKind}${traceNote ? "" : " hidden"}" role="status">${esc(traceNote)}</div>
      ${activeProvider === "evolution" ? `
        <div class="wa-qr-quick" id="wa-qr-quick">
          <div>
            <b>Scan WhatsApp QR Code</b>
            <div class="muted small">Choose an account and open the QR scanner to link its WhatsApp phone (or manage lines below).</div>
          </div>
          <div class="wa-qr-quick-controls">
            <select id="evo-quick-line" class="input wa-qr-select" aria-label="Account for Evolution QR">
              ${lines.map((l) => `<option value="${esc(l.agent.code)}" data-name="${esc(l.agent.name)}" ${l.agent.code === (lines.find((x) => !x.complete)?.agent.code || lines[0]?.agent.code) ? "selected" : ""}>${esc(l.agent.name)} (${esc(l.agent.code)})${l.instance_name ? ` · ${esc(l.instance_name)}` : ""}${l.complete ? " · Connected" : ""}</option>`).join("")}
            </select>
            <button type="button" class="btn primary" id="btn-open-evo-qr">Scan WhatsApp QR</button>
          </div>
        </div>` : ""}
      <details ${activeProvider === "evolution" ? "open" : ""} class="wa-details">
        <summary>Evolution API Server Connection (${esc(evoCfg.base_url)})</summary>
        <form id="evo-config-form" novalidate class="form-narrow wa-form-mt">
          ${input("evolution_base_url", "Evolution API Base URL", evoCfg.base_url || "http://127.0.0.1:8080", { type: "url", link: true, hint: "Default local Docker container: http://127.0.0.1:8080" })}
          ${input("evolution_api_key", evoCfg.has_api_key ? "Global API Key (saved; leave blank to keep current)" : "Global API Key", "", { type: "password" })}
          <div class="field">
            <label>CRM Evolution Webhook URL (auto-registered per instance)</label>
            <input type="url" class="input" data-mm-link="true" readonly value="${esc(evoCfg.webhook_url || (window.location.origin + "/api/whatsapp/evolution/webhook"))}">
          </div>
          <div class="wa-btn-row">
            <button class="btn primary" type="submit">Save Evolution Server Settings</button>
            <button class="btn" type="button" id="btn-test-evolution">Test Evolution Server</button>
          </div>
          <div id="evo-test-output" class="small wa-form-mt" role="status"></div>
        </form>
      </details>
    </div>

    <div class="card" id="dev-lines">
      <div class="page-head">
        <div>
          <h2>WhatsApp lines (${activeProvider === "evolution" ? "Evolution API · QR Code Mode" : "WhatsApp Official · Meta Cloud API"})</h2>
          <p class="muted small">${activeProvider === "evolution"
            ? "Each account connects its WhatsApp number by scanning an Evolution API QR code. Click Scan QR or QR / Manage line to generate a QR code or sync messages."
            : "The owner and each agent can use a separate WhatsApp number and Meta credentials. All lines can use one shared callback; the signed phone number ID routes each event only to its matching account."}</p>
        </div>
      </div>
      <div class="table-wrap"><table><thead><tr><th>Account</th><th>Line</th><th>Last message received</th><th></th></tr></thead><tbody>${lines.map((l) => `<tr><td>${esc(l.agent.name)} <span class="code muted">${esc(l.agent.code)}</span>${activeProvider === "evolution" && l.instance_name ? ` <span class="code small muted">${esc(l.instance_name)}</span>` : ""}</td>
        <td>${l.complete
          ? `<span class="badge with-dot active">Connected</span> ${l.sleep_state === "sleeping" ? '<span class="badge">Sleeping (Idle)</span> ' : ""}<span class="code small">${esc(l.display_number || l.instance_name || "")}</span>`
          : activeProvider === "evolution"
            ? `<span class="badge disabled">${l.instance_name ? "Waiting QR scan" : "No Evolution QR"}</span> ${l.display_number ? `<span class="code small">${esc(l.display_number)}</span>` : ""}`
            : l.has_line
              ? `<span class="badge disabled">Setup unfinished</span> ${l.display_number ? `<span class="code small">${esc(l.display_number)}</span>` : ""}`
              : '<span class="badge disabled">No line yet</span>'}</td>
        <td class="muted small">${l.last_webhook_at ? esc(fmtDate(l.last_webhook_at)) : "Never"}</td><td class="right"><button class="btn ${activeProvider === "evolution" && !l.complete ? "primary" : ""}" data-line="${esc(l.agent.code)}" data-name="${esc(l.agent.name)}">${activeProvider === "evolution" ? (l.complete ? "QR / Manage line" : "Scan QR") : (l.has_line ? "Manage line" : "Set up line")}</button></td></tr>`).join("") || '<tr><td colspan="4" class="muted">No accounts yet.</td></tr>'}</tbody></table></div></div>

    <div class="card" id="dev-brightdata">${brightDataCardInnerHtml(bdCfg)}</div>

    <div class="card" id="dev-name"><h2>Application name</h2><form id="nameform" novalidate class="form-narrow">${input("display_name", "Name shown in the app", ov.app_name)}<button class="btn primary">Save name</button></form></div>

    <div class="card" id="dev-license"><h2>License</h2><p class="muted">License management will be added later. Nothing to configure yet.</p></div>

    <div id="dev-lang-host"></div>
    <div id="dev-appearance-host"></div>
    <div id="dev-install-host"></div>

    <div class="card" id="dev-settings"><h2>Application settings</h2>
      <p class="muted small">AI and WhatsApp behaviour for the whole application. The owner does not see these.</p>
      <form id="auto" novalidate class="form-narrow">
        ${input("ai_enabled", "AI replies enabled", auto.ai_enabled, { type: "checkbox" })}
        ${input("ai_model", "AI model", auto.ai_model)}
        ${input("ai_confidence", "Confidence needed for automatic replies (0.5 - 1)", auto.ai_confidence, { type: "number" })}
        ${input("whatsapp_visibility", "Who sees WhatsApp conversations", auto.whatsapp_visibility, { options: [["assigned", "Only the assigned account"], ["all_agents", "All agents"]] })}
        <button class="btn primary">Save</button></form></div>

    <div class="card" id="dev-ai-guidance"><h2>How AI Works</h2>
      <p class="muted small">This explanation appears on the WhatsApp AI page for the owner and agents. Editing it changes the displayed guidance, not the AI's safety rules or processing behavior.</p>
      <form id="ai-how" novalidate class="form-narrow">${input("content", "Explanation shown to users", auto.ai_how_it_works, { type: "textarea", rows: 5 })}<button class="btn primary">Save explanation</button></form></div>

    <div class="card" id="dev-ai-parse-prompt"><h2>AI property parser prompt</h2>
      <p class="muted small">This system prompt instructs Gemini how to parse property advertisement posts into structured JSON. You can modify guidelines, extraction rules, assumptions, and output schemas here.</p>
      <form id="ai-parse-prompt-form" novalidate class="form-narrow">
        ${input("prompt", "Prompt instructions", auto.ai_property_parse_prompt || "", { type: "textarea", rows: 14 })}
        <div style="display:flex;gap:8px;margin-top:10px;">
          <button class="btn primary" type="submit">Save prompt</button>
          <button class="btn" type="button" id="btn-reset-parse-prompt">Reset to default prompt</button>
        </div>
      </form>
    </div>

    <div class="card" id="dev-simulator"><h2>WhatsApp AI Message Simulator</h2>
      <p class="muted small">Simulate an incoming WhatsApp client message to any agent's line to test real scenarios through the complete AI workflow (Arabic normalization, requirement extraction, feasibility boundary checks, progressive SQL search, and reply drafting).</p>
      <form id="simform" novalidate class="form-narrow">
        <div class="field">
          <label for="sim_agent">Target Agent</label>
          <select id="sim_agent" name="agent_code" class="input" required>
            ${acc.accounts.filter((a) => a.status !== "deleted" && (a.role === "agent" || a.role === "owner")).map((a) =>
              `<option value="${esc(a.code)}">${esc(a.display_name)} (${esc(a.code)} - ${esc(a.role)})</option>`
            ).join("")}
          </select>
          <span class="muted small">The conversation, property permissions, and AI suggestions will be scoped to this account.</span>
        </div>
        <div class="field">
          <label for="sim_username">Client Name (Username)</label>
          <input id="sim_username" name="username" type="text" class="input" value="Ahmed Test" placeholder="e.g. Ahmed Ali" required>
        </div>
        <div class="field">
          <label for="sim_phone">Client Phone Number</label>
          <input id="sim_phone" name="phone" type="text" class="input" value="+201012345678" placeholder="e.g. +201012345678" required>
        </div>
        <div class="field">
          <label for="sim_msg_id">Message ID (wamid / Provider ID)</label>
          <div style="display:flex;gap:8px;">
            <input id="sim_msg_id" name="message_id" type="text" class="input" placeholder="Leave blank to auto-generate">
            <button type="button" class="btn small" id="btn-sim-gen-id">Randomize</button>
          </div>
        </div>
        <div class="field">
          <label>Scenario Presets</label>
          <div style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:4px;">
            <button type="button" class="btn small" data-sim-preset="mansoura">Mansoura Apt (1.2M)</button>
            <button type="button" class="btn small" data-sim-preset="zayed">Zayed Villa (Rent)</button>
            <button type="button" class="btn small" data-sim-preset="deadend">Dead-End (&lt; 300K)</button>
            <button type="button" class="btn small" data-sim-preset="negotiate">Price Negotiation</button>
            <button type="button" class="btn small" data-sim-preset="similar">Similar Property</button>
          </div>
        </div>
        <div class="field">
          <label for="sim_body">Message Body (Colloquial Arabic or English)</label>
          <textarea id="sim_body" name="body" class="input" rows="3" placeholder="e.g. عايز شقة في المنصورة في حدود مليون و200 ألف 3 غرف" required>عايز شقة في المنصورة في حدود مليون و200 ألف 3 غرف</textarea>
        </div>
        <div class="field">
          <label class="check">
            <input type="checkbox" name="force_ai" checked>
            <span>Force AI response (allow multi-turn testing with the same contact)</span>
          </label>
        </div>
        <div style="display:flex;gap:8px;margin-top:10px;">
          <button class="btn primary" type="submit" id="sim-submit-btn">Send Simulated Message</button>
          <button class="btn" type="button" id="sim-reset-btn">Reset</button>
        </div>
      </form>
      <div id="sim-output" class="dev-sim-output hidden"></div>
    </div>

    <div class="card" id="dev-permissions"><h2>Permissions for new accounts</h2>
      <p class="muted small">Ticked permissions are switched on automatically for every account created from now on. Unticked ones become optional: the owner chooses them per account. Existing accounts are not changed.</p>
      <form id="permdefs" novalidate>${perms.map((p) => `<label class="check"><input type="checkbox" name="perm" value="${esc(p.key)}" ${p.default ? "checked" : ""}> <span>${esc(p.label)} <span class="muted small">${esc(p.group)}</span></span></label>`).join("")}
        <button class="btn primary">Save defaults</button></form></div>

    <div class="card" id="dev-media"><h2>Media &amp; Maintenance</h2><p class="muted small">Loading&hellip;</p></div>

    <div class="card" id="dev-log"><h2>Live log</h2><p class="muted small">Loading&hellip;</p></div>

    <div class="card" id="dev-retries"><h2>Password retries</h2>
      <p class="muted small">Set a lockout after repeated bad passwords. Use <b>0</b> to disable the retry cap completely.</p>
      <form id="owner-change-policy" novalidate class="form-narrow" style="margin-bottom:12px">
        <label class="check"><input type="checkbox" name="owner_change_approval_required" ${auto.owner_change_approval_required ? "checked" : ""}> Owner username and password changes require developer approval</label>
        <button class="btn primary">Save credential approval policy</button></form>
      <form id="authlimits" novalidate class="form-narrow">
        ${input("max_failed_attempts", "Wrong-password lockout threshold (0 = disabled)", authLim.max_failed_attempts, { type: "number" })}
        ${input("lockout_minutes", "Lockout duration (minutes)", authLim.lockout_minutes, { type: "number" })}
        <button class="btn primary">Save lockout</button></form></div>

    <div class="card" id="dev-traffic"><h2>AI traffic and retries</h2>
      <p class="muted small">Right now: ${tr.clients_in_window} client${tr.clients_in_window === 1 ? "" : "s"} in the last ${tr.window_seconds}s ${tr.high_traffic ? '<span class="badge disabled">high traffic</span>' : '<span class="badge active">normal</span>'} &middot; waiting ${tr.waiting}, retrying ${tr.retrying}.</p>
      <form id="limits" novalidate class="form-narrow">
        ${input("traffic_max_clients", "Most new clients the AI starts per window", lim.traffic_max_clients, { type: "number" })}
        ${input("traffic_window_seconds", "Window length (seconds)", lim.traffic_window_seconds, { type: "number" })}
        ${input("retry_delay_seconds", "Wait before retrying after an error (seconds)", lim.retry_delay_seconds, { type: "number", hint: "The AI never retries immediately." })}
        ${input("max_attempts", "Maximum attempts per client (5 by default; 0 = keep trying)", lim.max_attempts, { type: "number" })}
        <button class="btn primary">Save limits</button></form></div>

    <div class="card" id="dev-announcements"><h2>Announcements to the owner</h2>
      <form id="annform" novalidate class="form-narrow">${input("title", "Title")}${input("body", "Message", "", { type: "textarea", rows: 3 })}<button class="btn primary">Send to owner</button></form>
      <div id="dev-announcement-list">${developerAnnouncementsMarkup(ann.announcements)}</div></div>

    <div class="card" id="dev-account-changes"><h2>Account change requests</h2>
      ${changeRequests.requests?.length ? `<div class="table-wrap"><table><thead><tr><th>Account</th><th>Change</th><th>Requested value</th><th>Requested</th><th></th></tr></thead><tbody>${changeRequests.requests.map((r) => `<tr data-change-row="${r.id}"><td><b>${esc(r.account_name || r.account_code)}</b> <span class="code muted">${esc(r.account_code)}</span></td><td>${r.change_type === "username" ? "Username" : "Password"}</td><td>${r.change_type === "username" ? esc(r.new_value) : '<span class="muted small">Hidden for security</span>'}</td><td>${esc(fmtDate(r.requested_at))}</td><td class="right"><button class="btn primary small" data-change-approve="${r.id}">Approve</button> <button class="btn danger small" data-change-reject="${r.id}">Reject</button></td></tr>`).join("")}</tbody></table></div>` : '<p class="muted small">No pending username or password change requests.</p>'}</div>

    <div class="card" id="dev-accounts"><h2>Accounts</h2><p class="muted small">Change names and passwords, or disable an account. Permissions stay with the owner.</p>
      <div class="table-wrap"><table><thead><tr><th>Code</th><th>Name</th><th>Username</th><th>Role</th><th>Status</th><th></th></tr></thead><tbody>${acc.accounts.map((a) => `<tr data-account-row="${esc(a.code)}"><td class="code">${esc(a.code)}</td><td data-account-name>${esc(a.display_name)}</td><td data-account-username>${esc(a.username)}</td><td>${esc(a.role)}</td><td><span class="badge ${a.status}" data-account-status>${a.status}</span></td><td class="right">${a.status === "deleted" ? "" : `<button class="btn" data-acct="${esc(a.code)}">Manage</button>`}</td></tr>`).join("")}</tbody></table></div></div>

    <div class="card" id="dev-password"><h2>My password</h2><form id="mypw" novalidate class="form-narrow">${input("current_password", "Current password", "", { type: "password" })}${input("new_password", "New password", "", { type: "password" })}<button class="btn">Change password</button></form></div>
    <div class="card" id="dev-signout"><div class="page-head"><div><h2>${t("sign_out", ctx.state.user?.language || "en")}</h2><p class="muted small">Sign out of your developer session.</p></div><button class="btn danger" type="button" id="dev-signout-btn">${t("sign_out", ctx.state.user?.language || "en")}</button></div></div>`;

  renderMediaSection(el.querySelector("#dev-media"), ctx);
  renderLogSection(el.querySelector("#dev-log"));
  const submit = (id, fn) => {
    const f = el.querySelector(id);
    f.onsubmit = async (ev) => {
      ev.preventDefault();
      const btn = ev.submitter || f.querySelector('button[type="submit"], button:not([type])');
      await withButtonLoading(btn, async () => {
        try { await fn(f); }
        catch (e) { if (e instanceof ApiError && e.fields && Object.keys(e.fields).length) showFieldErrors(f, e); else if (!ctx.fail(e)) showFieldErrors(f, e); }
      });
    };
  };
  el.querySelectorAll("[data-target]").forEach((button) => (button.onclick = () =>
    el.querySelector(`#${button.dataset.target}`)?.scrollIntoView({ behavior: "smooth", block: "start" })));
  el.querySelectorAll("[data-switch-provider]").forEach((btn) => {
    btn.onclick = async () => {
      const targetProvider = btn.dataset.switchProvider;
      const traceBox = el.querySelector("#wa-provider-trace");
      setButtonLoading(btn, true);
      if (traceBox) {
        traceBox.className = "wa-trace-box";
        traceBox.textContent = targetProvider === "evolution"
          ? "Switching CRM to Evolution API and verifying Evolution server…"
          : "Switching CRM to WhatsApp Official (Meta Cloud API)…";
      }
      try {
        const res = await api("/dev/whatsapp-provider", { method: "PUT", body: { provider: targetProvider } });
        let traceMsg = targetProvider === "evolution"
          ? "Switched to Evolution API. WhatsApp cost removed from Owner Settings."
          : "Switched to WhatsApp Official (Meta Cloud API).";
        let traceKind = "ok";
        if (targetProvider === "evolution" && res.evolution_status) {
          if (res.evolution_status.ok) {
            traceMsg += ` Server OK at ${res.evolution_status.base_url} (${res.evolution_status.count || 0} instance(s)).`;
          } else {
            traceMsg += ` Warning: Evolution server check failed (${res.evolution_status.error || "unreachable"}).`;
            traceKind = "err";
          }
        }
        toast(traceMsg);
        await renderDeveloper(el, ctx, { traceMsg, traceKind });
      } catch (e) {
        setButtonLoading(btn, false);
        const errMsg = e.message || "Could not switch WhatsApp provider.";
        if (traceBox) {
          traceBox.className = "wa-trace-box err";
          traceBox.textContent = errMsg;
        }
        if (!ctx.fail(e)) toast(errMsg);
      }
    };
  });
  submit("#evo-config-form", async (f) => {
    const payload = { evolution_base_url: f.evolution_base_url.value.trim() };
    if (f.evolution_api_key.value.trim()) payload.evolution_api_key = f.evolution_api_key.value.trim();
    await api("/dev/whatsapp-provider", { method: "PUT", body: payload });
    f.evolution_api_key.value = "";
    toast("Evolution API server settings saved.");
  });
  const testEvoBtn = el.querySelector("#btn-test-evolution");
  const runEvoConnectionTest = async () => withButtonLoading(testEvoBtn, async () => {
    const out = el.querySelector("#evo-test-output");
    const traceBox = el.querySelector("#wa-provider-trace");
    if (out) { out.className = "small muted wa-form-mt"; out.textContent = "Testing Evolution API connection…"; }
    if (traceBox) { traceBox.className = "wa-trace-box"; traceBox.textContent = "Testing Evolution API connection…"; }
    try {
      const res = await api("/dev/evolution/test", { method: "POST", body: {} });
      const names = (res.instances || []).map((i) => `${i.name} (${i.status})`).join(", ");
      const msg = `Connected to ${res.base_url} — ${res.count} instance(s)${names ? ": " + names : "."}`;
      if (out) { out.className = "small ok wa-form-mt"; out.textContent = msg; }
      if (traceBox) { traceBox.className = "wa-trace-box ok"; traceBox.textContent = msg; }
    } catch (e) {
      const msg = e.message || "Could not connect to Evolution API server.";
      if (out) { out.className = "small err wa-form-mt"; out.textContent = msg; }
      if (traceBox) { traceBox.className = "wa-trace-box err"; traceBox.textContent = msg; }
    }
  });
  testEvoBtn?.addEventListener("click", runEvoConnectionTest);
  el.querySelector("#btn-verify-provider-inline")?.addEventListener("click", runEvoConnectionTest);
  el.querySelector("#btn-open-evo-qr")?.addEventListener("click", async () => {
    const sel = el.querySelector("#evo-quick-line");
    const opt = sel?.selectedOptions?.[0];
    const code = sel?.value;
    const name = opt?.dataset?.name || code;
    if (!code) return;
    try { await openWizard(ctx, () => renderDeveloper(el, ctx), `/dev/whatsapp/lines/${code}`, name); }
    catch (e) { if (!ctx.fail(e)) toast(e.message || "Could not open QR scanner."); }
  });
  function renderBrightDataSection(nextCfg) {
    const host = el.querySelector("#dev-brightdata");
    if (!host) return;
    host.innerHTML = brightDataCardInnerHtml(nextCfg);
    const saveTokens = async (form, mode) => {
      const res = await api("/dev/brightdata", {
        method: "PUT",
        body: { tokens: form.tokens.value, dataset_id: form.dataset_id.value.trim(), mode },
      });
      toast(mode === "replace" ? "Bright Data tokens replaced." : "Bright Data settings saved.");
      renderBrightDataSection(res.brightdata);
    };
    submit("#brightdata-form", async (f) => saveTokens(f, "append"));
    const replaceBtn = host.querySelector("#btn-bd-replace");
    replaceBtn?.addEventListener("click", async () => {
      const f = host.querySelector("#brightdata-form");
      if (!f) return;
      if (nextCfg?.source === "database" && !await confirmDialog("Replace all currently saved Bright Data tokens with the tokens entered above?", "Replace tokens")) return;
      await withButtonLoading(replaceBtn, async () => {
        try { await saveTokens(f, "replace"); }
        catch (e) { if (e instanceof ApiError && e.fields && Object.keys(e.fields).length) showFieldErrors(f, e); else if (!ctx.fail(e)) showFieldErrors(f, e); }
      });
    });
    const resetCooldownBtn = host.querySelector("#btn-bd-reset-cooldowns");
    resetCooldownBtn?.addEventListener("click", async () => {
      await withButtonLoading(resetCooldownBtn, async () => {
        try {
          const res = await api("/dev/brightdata/reset-cooldowns", { method: "POST", body: {} });
          toast("Token cooldowns reset.");
          renderBrightDataSection(res.brightdata);
        } catch (e) { if (!ctx.fail(e)) toast(e.message || "Could not reset cooldowns."); }
      });
    });
    const clearBtn = host.querySelector("#btn-bd-clear");
    clearBtn?.addEventListener("click", async () => {
      if (!await confirmDialog("Remove all Bright Data tokens saved in the CRM?", "Clear tokens")) return;
      await withButtonLoading(clearBtn, async () => {
        try {
          const res = await api("/dev/brightdata/tokens", { method: "DELETE", body: {} });
          toast("Saved Bright Data tokens cleared.");
          renderBrightDataSection(res.brightdata);
        } catch (e) { if (!ctx.fail(e)) toast(e.message || "Could not clear tokens."); }
      });
    });
    host.querySelectorAll("[data-bd-remove]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const idx = Number(btn.dataset.bdRemove);
        await withButtonLoading(btn, async () => {
          try {
            const res = await api(`/dev/brightdata/tokens/${idx}`, { method: "DELETE", body: {} });
            toast(`Token #${idx + 1} removed.`);
            renderBrightDataSection(res.brightdata);
          } catch (e) { if (!ctx.fail(e)) toast(e.message || "Could not remove token."); }
        });
      });
    });
  }
  const devLang = ctx.state.user?.language || "en";
  el.querySelector("#dev-lang-host")?.replaceWith(
    createLanguageControl({
      variant: "desktop",
      lang: devLang,
      current: devLang,
      onSelect: async (nextLang) => {
        if (nextLang === (ctx.state.user?.language || "en")) return true;
        try {
          const res = await api("/auth/language", { method: "PATCH", body: { language: nextLang } });
          ctx.state.user = { ...ctx.state.user, ...res.user };
          toast(t("language_saved", nextLang));
          window.dispatchEvent(new CustomEvent("mm:language-apply", { detail: { language: nextLang } }));
          return true;
        } catch (e) {
          toast(e.message || t("could_not_change_language", devLang));
          return false;
        }
      },
    }),
  );
  const triggerSignOut = () => window.dispatchEvent(new CustomEvent("mm:sign-out-requested"));
  el.querySelector("#dev-top-signout-btn")?.addEventListener("click", triggerSignOut);
  el.querySelector("#dev-signout-btn")?.addEventListener("click", triggerSignOut);
  el.querySelector("#dev-appearance-host")?.replaceWith(
    createAppearanceControl({
      variant: "desktop",
      onChanged: () => toast(t("appearance_saved")),
    }),
  );
  el.querySelector("#dev-install-host")?.replaceWith(
    createInstallAppControl({ variant: "desktop" }),
  );
  renderBrightDataSection(bdCfg);
  submit("#nameform", async (f) => { const r = await api("/settings", { method: "PATCH", body: { display_name: f.display_name.value } }); ctx.setAppName(r.display_name); toast("Name saved."); });
  submit("#owner-change-policy", async (f) => { await api("/dev/account-change-policy", { method: "PUT", body: { owner_change_approval_required: f.owner_change_approval_required.checked } }); toast("Owner credential approval policy saved."); });
  submit("#authlimits", async (f) => { const n = (k) => (f[k].value === "" ? NaN : Number(f[k].value)); await api("/dev/auth-limits", { method: "PUT", body: Object.fromEntries(["max_failed_attempts", "lockout_minutes"].map((k) => [k, n(k)])) }); toast("Password lockout saved."); });
  submit("#limits", async (f) => { const n = (k) => (f[k].value === "" ? NaN : Number(f[k].value)); await api("/dev/ai-limits", { method: "PUT", body: Object.fromEntries(["traffic_max_clients", "traffic_window_seconds", "retry_delay_seconds", "max_attempts"].map((k) => [k, n(k)])) }); toast("Limits saved."); });
  submit("#annform", async (f) => {
    await api("/dev/announcements", { method: "POST", body: { title: f.title.value, body: f.body.value } });
    const updated = await api("/dev/announcements");
    el.querySelector("#dev-announcement-list").innerHTML = developerAnnouncementsMarkup(updated.announcements);
    bindAnnouncementDeletes();
    f.reset(); toast("Sent to the owner.");
  });
  submit("#mypw", async (f) => { await api("/auth/owner-password", { method: "POST", body: { current_password: f.current_password.value, new_password: f.new_password.value } }); f.reset(); toast("Password changed."); });
  submit("#auto", async (f) => { const confidence = f.ai_confidence.value === "" ? NaN : Number(f.ai_confidence.value); await api("/settings", { method: "PATCH", body: { ai_enabled: f.ai_enabled.checked, ai_model: f.ai_model.value.trim(), ai_confidence: confidence, whatsapp_visibility: f.whatsapp_visibility.value } }); toast("Saved."); });
  submit("#ai-how", async (f) => { await api("/dev/ai-how-it-works", { method: "PUT", body: { content: f.content.value } }); toast("AI explanation saved."); });
  submit("#ai-parse-prompt-form", async (f) => {
    const res = await api("/dev/ai-property-parse-prompt", { method: "PUT", body: { prompt: f.prompt.value } });
    if (f.prompt) f.prompt.value = res.prompt;
    toast("AI property parser prompt saved.");
  });
  const resetPromptBtn = el.querySelector("#btn-reset-parse-prompt");
  if (resetPromptBtn) {
    resetPromptBtn.onclick = async () => {
      if (!await confirmDialog("Reset the property parser prompt to system default?", "Reset prompt")) return;
      try {
        const res = await api("/dev/ai-property-parse-prompt", { method: "PUT", body: { reset: true } });
        const form = el.querySelector("#ai-parse-prompt-form");
        if (form && form.prompt) form.prompt.value = res.prompt;
        toast("Prompt reset to default.");
      } catch (e) {
        toast(e.message || "Could not reset prompt.");
      }
    };
  }
  submit("#permdefs", async (f) => { await api("/dev/permissions", { method: "PUT", body: { defaults: [...f.querySelectorAll('[name="perm"]:checked')].map((c) => c.value) } }); toast("Defaults saved for new accounts."); });
  el.querySelectorAll("[data-line]").forEach((b) => (b.onclick = async () => {
    try { await openWizard(ctx, () => renderDeveloper(el, ctx), `/dev/whatsapp/lines/${b.dataset.line}`, b.dataset.name); }
    catch (e) { if (!ctx.fail(e)) toast(e.message || "Could not open the line setup."); }
  }));
  function bindAnnouncementDeletes() {
    el.querySelectorAll("[data-ann-delete]").forEach((b) => (b.onclick = async () => {
    if (!await confirmDialog("Delete this announcement from the owner's inbox?", "Delete announcement")) return;
    try {
      await api(`/dev/announcements/${b.dataset.annDelete}`, { method: "DELETE", body: {} });
      b.closest("li").remove();
      if (!el.querySelector("#dev-announcement-list li")) el.querySelector("#dev-announcement-list").innerHTML = developerAnnouncementsMarkup([]);
      toast("Announcement deleted.");
    }
    catch (e) { toast(e.message); }
    }));
  }
  bindAnnouncementDeletes();
  const cleanupEmptyChangeTable = () => {
    const card = el.querySelector("#dev-account-changes");
    if (card && !card.querySelector("tbody tr")) {
      const wrap = card.querySelector(".table-wrap");
      if (wrap) wrap.outerHTML = '<p class="muted small">No pending username or password change requests.</p>';
    }
  };
  el.querySelectorAll("[data-change-approve]").forEach((b) => (b.onclick = async () => {
    if (!await confirmDialog("Approve this account change?", "Approve change")) return;
    try {
      const res = await api(`/dev/account-change-requests/${b.dataset.changeApprove}/approve`, { method: "POST", body: {} });
      b.closest("tr")?.remove();
      cleanupEmptyChangeTable();
      if (res?.change_type === "username") {
        const freshList = (await api("/accounts?status=")).accounts || [];
        for (const item of freshList) {
          const row = el.querySelector(`[data-account-row="${item.code}"]`);
          if (row) row.querySelector("[data-account-username]").textContent = item.username;
        }
      }
      toast("Account change approved.");
    } catch (e) { toast(e.message || "Could not approve the account change."); }
  }));
  el.querySelectorAll("[data-change-reject]").forEach((b) => (b.onclick = async () => {
    if (!await confirmDialog("Reject this account change?", "Reject change")) return;
    try {
      await api(`/dev/account-change-requests/${b.dataset.changeReject}/reject`, { method: "POST", body: {} });
      b.closest("tr")?.remove();
      cleanupEmptyChangeTable();
      toast("Account change rejected.");
    } catch (e) { toast(e.message || "Could not reject the account change."); }
  }));

  el.querySelectorAll("[data-acct]").forEach((b) => (b.onclick = () => {
    const account = acc.accounts.find((a) => a.code === b.dataset.acct);
    manageAccount(account, ctx, async () => {
      try {
        const fresh = (await api(`/accounts?status=`)).accounts.find((item) => item.code === account.code);
        const row = el.querySelector(`[data-account-row="${account.code}"]`);
        if (!fresh || !row) return;
        row.querySelector("[data-account-name]").textContent = fresh.display_name;
        row.querySelector("[data-account-username]").textContent = fresh.username;
        const status = row.querySelector("[data-account-status]");
        status.className = `badge ${fresh.status}`; status.textContent = fresh.status;
      } catch (error) { ctx.fail(error); }
    });
  }));

  // Simulator handlers
  const simForm = el.querySelector("#simform");
  const simOutput = el.querySelector("#sim-output");
  const simSubmitBtn = el.querySelector("#sim-submit-btn");
  const simGenIdBtn = el.querySelector("#btn-sim-gen-id");
  const simResetBtn = el.querySelector("#sim-reset-btn");

  const SIM_PRESETS = {
    mansoura: "عايز شقة في المنصورة في حدود مليون و200 ألف 3 غرف",
    zayed: "محتاج فيلا للايجار في الشيخ زايد 4 غرف نوم",
    deadend: "عايز شقة للبيع أقل من 300 ألف في التجمع",
    negotiate: "ممكن تفاوض في السعر؟ كلمت المالك ونزل كام؟",
    similar: "عايز حاجة زي الإعلان ده بس أرخص في نفس المنطقة",
  };

  el.querySelectorAll("[data-sim-preset]").forEach((btn) => {
    btn.onclick = () => {
      const presetKey = btn.dataset.simPreset;
      if (SIM_PRESETS[presetKey] && simForm && simForm.body) {
        simForm.body.value = SIM_PRESETS[presetKey];
      }
    };
  });

  if (simGenIdBtn) {
    simGenIdBtn.onclick = () => {
      const rand = "sim_" + Math.random().toString(36).slice(2, 10);
      if (simForm && simForm.message_id) simForm.message_id.value = rand;
    };
  }

  if (simResetBtn) {
    simResetBtn.onclick = () => {
      if (simForm) simForm.reset();
      if (simOutput) simOutput.classList.add("hidden");
    };
  }

  if (simForm) {
    simForm.onsubmit = async (ev) => {
      ev.preventDefault();
      if (simSubmitBtn) {
        setButtonLoading(simSubmitBtn, true);
        simSubmitBtn.textContent = "Processing AI Workflow...";
      }
      if (simOutput) {
        simOutput.classList.remove("hidden");
        simOutput.innerHTML = '<div class="card"><span class="muted small">Processing message through AI workflow pipeline (Dialect Normalization → Feasibility Boundary Check → SQL Search → Response Synthesis)...</span></div>';
      }
      try {
        const payload = {
          agent_code: simForm.agent_code.value,
          username: simForm.username.value,
          phone: simForm.phone.value,
          message_id: simForm.message_id.value,
          body: simForm.body.value,
          force_ai: simForm.force_ai.checked,
        };
        const res = await api("/dev/whatsapp/simulate", { method: "POST", body: payload });
        renderSimResult(simOutput, res);
        toast("Simulated message processed.");
      } catch (err) {
        if (simOutput) {
          simOutput.classList.remove("hidden");
          simOutput.innerHTML = `<div class="banner" role="alert">Simulation Error: ${esc(err.message || "Unknown error")}</div>`;
        }
        if (!ctx.fail(err)) showFieldErrors(simForm, err);
      } finally {
        if (simSubmitBtn) {
          setButtonLoading(simSubmitBtn, false);
          simSubmitBtn.textContent = "Send Simulated Message";
        }
      }
    };
  }
}

function renderSimResult(container, res) {
  const dec = res.decision || {};
  const run = res.run || {};
  const outbound = res.outbound_message;

  const statusBadge = dec.action === "auto_send"
    ? '<span class="badge active">Auto-Sent</span>'
    : dec.action === "approval"
    ? '<span class="badge disabled">Approval Required</span>'
    : dec.action === "escalate"
    ? '<span class="badge deleted">Escalated to Agent</span>'
    : dec.action === "no_action"
    ? '<span class="badge">Dismissed / Out of Context</span>'
    : `<span class="badge">${esc(run.status || "Done")}</span>`;

  const matchedCodes = dec.property_codes || [];

  container.classList.remove("hidden");
  container.innerHTML = `
    <div class="card dev-sim-card">
      <div class="dev-sim-head">
        <div class="dev-sim-title-row">
          <h3 class="dev-sim-title">Simulation Result</h3>
          ${statusBadge}
        </div>
        <div class="dev-sim-meta">
          <span class="muted small">Elapsed: <b>${res.elapsed_seconds}s</b></span>
          <a href="#whatsapp/${res.conversation_id}" class="btn small">Open in WhatsApp Inbox ↗</a>
        </div>
      </div>

      <div class="table-wrap dev-sim-table">
        <table>
          <tbody>
            <tr><td class="muted small dev-sim-key">Target Agent</td><td><b>${esc(res.agent.name)}</b> <span class="code muted">${esc(res.agent.code)}</span></td></tr>
            <tr><td class="muted small">Sender (Client)</td><td>${esc(res.contact.name)} (<span class="code small">${esc(res.contact.phone)}</span>)</td></tr>
            <tr><td class="muted small">Message ID</td><td><span class="code small">${esc(res.provider_message_id)}</span></td></tr>
            <tr><td class="muted small">Stage Traversal</td><td>${run.stage ? `<span class="badge active">${esc(run.stage)}</span>` : '<span class="badge">Completed</span>'} ${run.error_kind ? `<span class="badge deleted">${esc(run.error_kind)}: ${esc(run.error)}</span>` : ""}</td></tr>
          </tbody>
        </table>
      </div>

      ${dec.reason ? `
        <div class="dev-sim-block">
          <div class="muted small dev-sim-label">Decision &amp; Feasibility Reason:</div>
          <p class="dev-sim-reason">${esc(dec.reason)} ${dec.explanation ? `<span class="muted">(${esc(dec.explanation)})</span>` : ""}</p>
        </div>` : ""}

      ${matchedCodes.length ? `
        <div class="dev-sim-block">
          <div class="muted small dev-sim-label">Matched Property Codes (${matchedCodes.length}):</div>
          <div class="dev-sim-codes">
            ${matchedCodes.map((c) => `<span class="badge active">#${esc(c)}</span>`).join("")}
          </div>
        </div>` : '<div class="dev-sim-block"><span class="muted small">No property codes returned.</span></div>'}

      ${dec.suggested_reply ? `
        <div class="dev-sim-block">
          <div class="muted small dev-sim-label">${dec.action === "auto_send" ? "Sent AI WhatsApp Reply:" : "Drafted AI Reply (Pending Approval):"}</div>
          <div class="dev-sim-reply" dir="auto">${esc(dec.suggested_reply)}</div>
        </div>` : ""}

      ${outbound ? `
        <div class="dev-sim-outbound">
          <span class="badge active">Outbound Message Created</span>
          <span class="muted small">ID: ${esc(outbound.id)} &middot; Status: ${esc(outbound.status)}</span>
        </div>` : ""}
    </div>
  `;
}

function manageAccount(a, ctx, reload) {
  const d = drawer({ title: `${esc(a.display_name)} <span class="code muted">${esc(a.code)}</span>`, body: `
    <form id="pf" novalidate>${input("display_name", "Display name", a.display_name)}${input("username", "Username", a.username)}<button class="btn primary">Save</button></form>
    <h3 class="section-title">Password</h3><form id="rp" novalidate class="row">${input("password", "New password", "", { type: "password" })}<button class="btn">Set password</button></form>
    <p class="muted small">${a.role === "owner" ? "Setting a new password signs the owner out." : "Setting a new password signs the agent out."}</p>
    <div class="danger-zone"><button class="btn ${a.status === "active" ? "danger" : ""}" id="tog">${a.status === "active" ? "Disable account" : "Re-enable account"}</button>
      <p class="muted small">${a.status === "active" ? "Disabling signs the account out immediately." : ""}</p></div>` });
  const run = async (form, fn, msg) => { try { await fn(); d.close(); toast(msg); reload(); } catch (e) { if (e.fields && Object.keys(e.fields).length) showFieldErrors(form, e); else ctx.fail(e); } };
  const pf = d.body.querySelector("#pf"), rp = d.body.querySelector("#rp");
  pf.onsubmit = (ev) => { ev.preventDefault(); run(pf, () => api(`/accounts/${a.code}`, { method: "PATCH", body: { display_name: pf.display_name.value, username: pf.username.value.trim() } }), "Saved."); };
  rp.onsubmit = (ev) => { ev.preventDefault(); run(rp, () => api(`/accounts/${a.code}/reset-password`, { method: "POST", body: { password: rp.password.value } }), "Password updated."); };
  d.body.querySelector("#tog").onclick = () => run(pf, () => api(`/accounts/${a.code}/${a.status === "active" ? "disable" : "enable"}`, { method: "POST", body: {} }), a.status === "active" ? "Account disabled." : "Account re-enabled.");
}
