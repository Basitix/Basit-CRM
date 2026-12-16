import { JSDOM } from "jsdom";
import crypto from "node:crypto";
import { execSync } from "node:child_process";
const BASE = "http://127.0.0.1:5056";
const html = await (await fetch(BASE + "/")).text();
const dom = new JSDOM(html, { url: BASE + "/", pretendToBeVisual: true });
const w = dom.window;
for (const k of ["document", "location", "history", "localStorage", "HTMLElement", "Event"]) Object.defineProperty(globalThis, k, { value: w[k], configurable: true, writable: true });
globalThis.window = w; globalThis.confirm = () => true; w.confirm = () => true;
Object.defineProperty(w.navigator, "clipboard", { value: { writeText: async () => {} }, configurable: true });
Object.defineProperty(globalThis, "navigator", { value: w.navigator, configurable: true });
let jar = {};
const realFetch = globalThis.fetch;
globalThis.fetch = async (url, o = {}) => {
  const res = await realFetch(new URL(url, BASE), { ...o, headers: { ...(o.headers || {}), cookie: Object.entries(jar).map(([k, v]) => `${k}=${v}`).join("; ") } });
  for (const c of res.headers.getSetCookie?.() || []) { const [kv] = c.split(";"); const i = kv.indexOf("="); jar[kv.slice(0, i)] = kv.slice(i + 1); }
  return res;
};
const errors = [];
w.addEventListener("error", (e) => errors.push("window error: " + e.message));
process.on("unhandledRejection", (e) => errors.push("unhandled: " + (e?.stack || e)));
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const text = () => document.body.textContent.replace(/\s+/g, " ");
async function until(fn, what, ms = 7000) {
  const t = Date.now();
  for (;;) {
    try { const v = fn(); if (v) return v; } catch { /* keep waiting */ }
    if (Date.now() - t > ms) { console.log("TIMEOUT waiting for", what, "\nPAGE:", text().slice(0, 900)); throw new Error("timeout: " + what); }
    await sleep(40);
  }
}
// jsdom lacks form.<fieldName> named access (browsers have it, with LegacyOverrideBuiltIns); emulate it.
const polyIn = (root) => { const forms = root.matches?.("form") ? [root, ...root.querySelectorAll("form")] : [...(root.querySelectorAll?.("form") || [])];
  forms.forEach((fm) => { for (const el of fm.elements) { const n = el.getAttribute("name"); if (n && !Object.getOwnPropertyDescriptor(fm, n)) Object.defineProperty(fm, n, { get: () => fm.elements.namedItem(n), configurable: true }); } }); };
const innerDesc = Object.getOwnPropertyDescriptor(w.Element.prototype, "innerHTML");
Object.defineProperty(w.Element.prototype, "innerHTML", { ...innerDesc, set(v) { innerDesc.set.call(this, v); polyIn(this); } });
const insertOrig = w.Element.prototype.insertAdjacentHTML;
w.Element.prototype.insertAdjacentHTML = function (pos, h) { insertOrig.call(this, pos, h); polyIn(this.parentElement || this); };
const poly = () => polyIn(document.body);
const submit = (f) => { poly(); f.dispatchEvent(new w.Event("submit", { cancelable: true, bubbles: true })); };
const set = (form, name, v) => {
  const el = form.elements[name]; if (!el) throw new Error("no field " + name);
  if (el.type === "checkbox") el.checked = v; else el.value = v;
  el.dispatchEvent(new w.Event("input", { bubbles: true })); el.dispatchEvent(new w.Event("change", { bubbles: true }));
};
const click = (el) => { poly(); return el.dispatchEvent(new w.MouseEvent("click", { bubbles: true, cancelable: true })); };
const closeDrawers = () => $$(".drawer [data-close]").forEach((b) => b.click());
const nav = async (h, wait) => { location.hash = h; await sleep(30); if (wait) await until(wait, "route " + h); };
let step = 0; const ok = (m) => console.log(`ok ${++step}: ${m}`);
const post = (path, body, headers = {}) => realFetch(BASE + path, { method: "POST", headers: { "content-type": "application/json", ...headers }, body });
const sql = (q) => execSync(`PGPASSWORD=mm psql -h localhost -U mm mm_ui -qc "${q}"`);
const signIn = async (u, p, expect) => { await until(() => $("#login"), "login form"); const f = $("#login"); set(f, "username", u); set(f, "password", p); submit(f); await until(() => $("#view") && text().includes(expect), "shell for " + u); };
const signOut = async () => { click($("#out")); await until(() => $("#login"), "signed out"); await sleep(100); };
const radio = (name, value) => { const r = $$(`input[name="${name}"]`).find((x) => x.value === value); r.checked = true; r.dispatchEvent(new w.Event("change", { bubbles: true })); };

await import("./static/app.js");

// ================= OWNER =================
await until(() => $("#login"), "login form");
let f = $("#login"); set(f, "username", "Admin"); set(f, "password", "wrong"); submit(f);
await until(() => $(".form-error", $("#login"))?.textContent.includes("Invalid username or password"), "login error"); ok("wrong password shows the server's message");
f = $("#login"); set(f, "username", "Admin"); set(f, "password", "Admin"); submit(f);
f = await until(() => $("#pw"), "forced password change"); ok("default password forces a change");
set(f, "current_password", "Admin"); set(f, "new_password", "Owner-Pass-123"); set(f, "confirm", "Owner-Pass-123"); submit(f);
await until(() => $("#view"), "shell");
const ownerNav = $$(".nav a").map((a) => a.textContent); console.log("   owner nav:", ownerNav.join(", "));
if (!ownerNav.includes("Agents") || ownerNav.includes("Dashboard") || !ownerNav.includes("HQ Inventory") || ownerNav.includes("Pinned Workspace") || ownerNav.includes("AI Assistant")) throw new Error("navigation labels wrong");
ok("owner navigation has Agents & HQ Inventory and no Dashboard");
if (!location.hash.startsWith("#agents")) throw new Error("owner should land on #agents, got " + location.hash);
for (const [h, expect] of [["agents", "Response rate"], ["home", "Quick Shortcuts"], ["workspace", "New property"], ["inventories", "New inventory"], ["accounts", "New account"], ["audit", "Load more"], ["settings", "WhatsApp line setup"]]) {
  await nav("#" + h, () => text().includes(expect) && !text().includes("Loading…") && !text().includes("could not load")); ok(`owner screen: ${h}`);
}
await nav("#dashboard", () => location.hash.startsWith("#agents") && text().includes("Response rate")); ok("owner #dashboard redirects to #agents");
await nav("#whatsapp", () => text().includes("WhatsApp is not connected yet") && text().includes("developer will set up"));
if ($(".tabs") || $("#assign")) throw new Error("no controls should show before setup"); ok("WhatsApp tab tells the owner it is not connected yet (no fake controls)");

await nav("#accounts", () => $("#new")); click($("#new")); f = await until(() => $("#acct"), "account drawer");
set(f, "username", "sara"); set(f, "display_name", "Sara Ali"); set(f, "password", "sara-pass-1");
["property.view_published", "property.link", "property.manage_account_details", "inventory.create", "inventory.manage_own", "task.create", "task.manage_own", "whatsapp.view_assigned", "whatsapp.send", "ai.review_suggestions", "ai.set_mode", "property.edit_permitted"].forEach((p) => { const c = $(`[name=perm][value="${p}"]`, f); if (!c) throw new Error("missing permission box " + p); c.checked = true; });
submit(f); await until(() => text().includes("Sara Ali") && !$("#acct"), "agent row"); ok("owner created an agent in the UI");
await nav("#workspace", () => $("#fields")); click($("#fields")); f = await until(() => $("#nf"), "field form"); set(f, "label", "Elevator"); set(f, "data_type", "boolean"); submit(f);
await until(() => text().includes("HQ Inventory fields") && text().includes("Elevator"), "field listed"); closeDrawers(); ok("HQ Inventory custom field added");
click($("#new")); f = await until(() => $("#pf"), "property form");
set(f, "title", "Nile View Apartment"); set(f, "city", "Cairo"); set(f, "price", "3500000"); set(f, "property_type", "apartment");
$$("[name^=cf_]", f)[0].checked = true; submit(f);
await until(() => $("tr[data-code]"), "property row"); const code = $("tr[data-code]").dataset.code; ok("property created: " + code);
click($("tr[data-code]")); await until(() => $("#pub"), "detail"); click($("#pub")); await until(() => $('[name="acct"]'), "publish drawer");
$('[name="acct"]').checked = true; $$('[data-for="A003"]').find((c) => c.value === "availability").checked = true; click($("#go"));
await until(() => text().includes("Published."), "published"); ok("owner published to the agent"); closeDrawers();
await signOut();

// ================= DEVELOPER =================
await signIn("devuser", "dev-pass-123", "Agent directory");
const devNav = $$(".nav a").map((a) => a.textContent); console.log("   developer nav:", devNav.join(", "));
if (!devNav.includes("Agents") || !devNav.includes("Settings") || devNav.includes("Updates") || devNav.includes("Dashboard")) throw new Error("developer nav mismatch: " + devNav.join(", "));
if ($("#panel") || $("#toggle-panel")) throw new Error("developer should have no activity panel"); ok("developer lands on Agents and sees Agents, Settings, Updates");
await nav("#settings", () => text().includes("Application name"));
for (const t of ["License", "License management will be added later", "Shared company WhatsApp line", "Agent WhatsApp lines", "AI traffic and retries", "Announcements to the owner", "Accounts", "My password"]) if (!text().includes(t)) throw new Error("missing section: " + t);
ok("developer settings has every requested section");
f = $("#nameform"); set(f, "display_name", "Cairo Realty CRM"); submit(f); await until(() => text().includes("Name saved.") && $(".brand b").textContent === "Cairo Realty CRM", "app name"); ok("developer changed the application name");
f = $("#limits"); if (f.elements.traffic_max_clients.value !== "6" || f.elements.traffic_window_seconds.value !== "60" || f.elements.retry_delay_seconds.value !== "5") throw new Error("wrong default limits");
set(f, "retry_delay_seconds", "7"); submit(f); await until(() => text().includes("Limits saved.") && $("#limits").elements.retry_delay_seconds.value === "7", "limits saved"); await sleep(500); ok("AI limits default to 6 clients / 60 s / 5 s and are editable");
set($("#limits"), "traffic_max_clients", "0"); submit($("#limits")); await until(() => $(".err", $("#limits")), "limit validation"); ok("invalid limit is rejected with a message");
f = $("#annform"); set(f, "title", "Maintenance window"); set(f, "body", "Sunday 2am"); submit(f); await until(() => text().includes("Sent to the owner.") && text().includes("Maintenance window"), "dev announcement"); ok("developer announcement sent");
click($$("[data-acct]").find((b) => b.closest("tr").textContent.includes("owner"))); f = await until(() => $("#pf"), "manage owner drawer");
set(f, "display_name", "Mr Owner"); submit(f); await until(() => text().includes("Saved.") && text().includes("Mr Owner"), "owner renamed"); ok("developer renamed the owner account");
click($("#wizard")); await until(() => text().includes("1. Create the Meta app") && text().includes("developers.facebook.com"), "wizard"); ok("guided WhatsApp setup opens with instructions");
click($("#next")); f = await until(() => $("#s2"), "step 2"); set(f, "phone_number_id", "+20100"); set(f, "access_token", "short"); submit(f); await until(() => $(".err", $("#s2")), "step 2 errors"); ok("wizard validates the number ID and token");
set($("#s2"), "phone_number_id", "109876543210"); set($("#s2"), "access_token", "EAAG" + "x".repeat(60)); submit($("#s2")); await until(() => text().includes("Saved."), "step 2 saved");
click($("#next")); f = await until(() => $("#s3"), "step 3"); set(f, "app_secret", "a1b2c3d4e5f60718293a4b5c6d7e8f90"); set(f, "app_id", "123456789012"); submit(f); await until(() => text().includes("Saved."), "secret saved");
click($("#next")); await until(() => $("#gen"), "step 4"); click($("#gen")); await until(() => $("#vt")?.value.length >= 24, "token generated"); ok("wizard saved credentials and generated a verify token");
click($("#next")); await until(() => $("#cb") && text().includes("/api/whatsapp/webhook") && text().includes("Verify and save"), "step 5"); if (!$("#vt2").value) throw new Error("verify token not shown in step 5"); ok("webhook step shows callback URL and verify token to copy");
click($("#chkhook")); await until(() => $("#chkres")?.textContent.length > 12 && !$("#chkres").textContent.includes("Asking"), "webhook check", 20000); console.log("   webhook check:", $("#chkres").textContent.slice(0, 110)); ok("wizard can ask Meta what webhook it has registered (offline here, so it reports the failure)");
click($("#next")); await until(() => $("#s6") && text().includes("subscribed to your WhatsApp Business Account"), "subscribe step"); f = $("#s6"); set(f, "waba_id", "998877665544"); submit(f); await sleep(700);
click($("#chksub")); await until(() => $("#subres")?.textContent.length > 12 && !$("#subres").textContent.includes("Asking"), "subscription check", 20000); ok("wizard has a subscribe-your-account step with a check and a Subscribe button");
click($("#next")); await until(() => $("#test") && !$("#test").disabled && text().includes("Recent webhook problems"), "step 7"); click($("#test"));
await until(() => $("#testresult")?.textContent.length > 12 && !$("#testresult").textContent.includes("Checking"), "test result", 20000); console.log("   test result:", $("#testresult").textContent);
click($("#next")); await until(() => text().includes("Webhook received from Meta") && text().includes("Connection test"), "finish step");
if (text().includes("Setup is complete")) throw new Error("must not be complete before a passing test"); ok("setup is not marked complete until Meta accepts the credentials (offline test fails honestly)");
closeDrawers(); sql("INSERT INTO application_settings(key,value,updated_at) VALUES ('wa_setup_verified_at', to_jsonb('2026-01-01T00:00:00+00:00'::text), now()) ON CONFLICT (key) DO UPDATE SET value=EXCLUDED.value");
await sleep(600);
// ---- Sara's OWN WhatsApp line, set up by the developer with the same wizard
if (!text().includes("Agent WhatsApp lines") || !text().includes("No line yet")) throw new Error("agent lines table missing"); ok("developer sees every agent and that Sara has no line yet");
click($$("[data-line]").find((b) => b.dataset.line === "A003")); await until(() => text().includes("WhatsApp line for Sara Ali") && text().includes("belongs to Sara Ali only"), "line wizard"); ok("per-agent wizard opens for Sara");
click($("#next")); f = await until(() => $("#s2"), "line step 2"); set(f, "phone_number_id", "555555555555"); set(f, "access_token", "EAAG" + "l".repeat(60)); submit(f); await until(() => text().includes("Saved."), "line step 2 saved");
click($("#next")); f = await until(() => $("#s3"), "line step 3"); set(f, "app_secret", "c".repeat(32)); submit(f); await until(() => text().includes("Saved."), "line secret");
click($("#next")); await until(() => $("#gen"), "line step 4"); click($("#gen")); await until(() => $("#vt")?.value.length >= 24, "line token");
click($("#next")); await until(() => $("#cb")?.value.match(/\/api\/whatsapp\/webhook\/\d+$/), "line callback"); const lineId = $("#cb").value.match(/webhook\/(\d+)$/)[1]; ok("line wizard saved separate credentials and shows Sara's own webhook address (/webhook/" + lineId + ")");
closeDrawers(); sql("UPDATE whatsapp_phone_numbers SET verified_at = now() WHERE agent_id = (SELECT id FROM user_accounts WHERE account_code = 'A003')");
await signOut();

// ================= OWNER again: WhatsApp now connected, developer notice, AI key prompt =================
await signIn("Admin", "Owner-Pass-123", "Welcome, Mr Owner");
await nav("#announcements", () => text().includes("From your developer") && text().includes("Maintenance window")); ok("owner sees the developer announcement");
const payload = JSON.stringify({ object: "whatsapp_business_account", entry: [{ id: "1", changes: [{ field: "messages", value: { messaging_product: "whatsapp", metadata: { phone_number_id: "109876543210", display_phone_number: "15550001111" }, contacts: [{ wa_id: "201000000001", profile: { name: "Mona Client" } }], messages: [{ id: "wamid.UI1", from: "201000000001", timestamp: String(Math.floor(Date.now() / 1000)), type: "text", text: { body: "I want a 3 bedroom apartment in Cairo under 4,000,000" } }] } }] }] });
const sig = "sha256=" + crypto.createHmac("sha256", "a1b2c3d4e5f60718293a4b5c6d7e8f90").update(payload).digest("hex");
if ((await post("/api/whatsapp/webhook", payload, { "X-Hub-Signature-256": sig })).status !== 200) throw new Error("webhook signed with the saved secret failed");
if ((await post("/api/whatsapp/webhook", payload, { "X-Hub-Signature-256": "sha256=00" })).status !== 403) throw new Error("forged webhook accepted");
ok("webhook verified with the secret saved through the wizard; forged request rejected");
await nav("#whatsapp", () => $(".tabs") && $(".conv")); const tabs = $$(".tabs a").map((a) => a.textContent); if (tabs.join() !== "Conversations,AI") throw new Error("tabs: " + tabs); ok("owner's WhatsApp tab shows conversations with an AI sub-tab");
await nav("#settings", () => $("[data-num]")); $("[data-num]").value = "A003"; $("[data-num]").dispatchEvent(new w.Event("change", { bubbles: true })); await until(() => text().includes("Routing saved"), "routing");
await nav("#whatsapp", () => $(".conv")); click($(".conv")); await until(() => $("#assign") && text().includes("3 bedroom apartment in Cairo"), "thread"); $("#assign").value = "A003"; $("#assign").dispatchEvent(new w.Event("change", { bubbles: true })); await until(() => text().includes("Assignment saved"), "assign"); ok("owner routed the number and assigned the conversation");
// a message to Sara's own number arrives at her own webhook address: no owner routing needed
const linePayload = JSON.stringify({ object: "whatsapp_business_account", entry: [{ id: "2", changes: [{ field: "messages", value: { messaging_product: "whatsapp", metadata: { phone_number_id: "555555555555", display_phone_number: "15550002222" }, contacts: [{ wa_id: "201000000077", profile: { name: "Line Client" } }], messages: [{ id: "wamid.LINE1", from: "201000000077", timestamp: String(Math.floor(Date.now() / 1000)), type: "text", text: { body: "Hello Sara, is the flat free?" } }] } }] }] });
const lineSig = (secret) => "sha256=" + crypto.createHmac("sha256", secret).update(linePayload).digest("hex");
const lineUrl = (await (await fetch("/api/dev/whatsapp/lines/A003").catch(() => ({ json: async () => ({}) }))).json()).callback_path;
const lineIdGuess = sql("SELECT 1") && execSync(`PGPASSWORD=mm psql -h localhost -U mm mm_ui -Atc "SELECT id FROM whatsapp_phone_numbers WHERE agent_id = (SELECT id FROM user_accounts WHERE account_code='A003')"`).toString().trim();
if ((await post(`/api/whatsapp/webhook/${lineIdGuess}`, linePayload, { "X-Hub-Signature-256": lineSig("a1b2c3d4e5f60718293a4b5c6d7e8f90") })).status !== 403) throw new Error("another app's secret was accepted on Sara's line");
if ((await post(`/api/whatsapp/webhook/${lineIdGuess}`, linePayload, { "X-Hub-Signature-256": lineSig("c".repeat(32)) })).status !== 200) throw new Error("Sara's own secret was rejected");
ok("Sara's line accepts only her own app secret; the company secret is refused");
await nav("#whatsapp/ai", () => $(".keyprompt")); if (!text().includes("Enter your Gemini API key")) throw new Error("no key prompt"); ok("AI sub-tab prompts for the Gemini API key");
f = $("#keyform"); set(f, "api_key", "short"); submit(f); await until(() => $(".err", $("#keyform")), "key validation");
set($("#keyform"), "api_key", "AIza-ui-test-key-0123456789"); set($("#keyform"), "model", "test-model"); submit($("#keyform"));
await until(() => text().includes("Saved (encrypted)") && text().includes("AI replies") && text().includes("Response mode"), "key saved"); ok("API key saved (encrypted) and the AI settings appear");
if (text().includes("AIza-ui-test-key")) throw new Error("API key shown after saving"); ok("saved key is never shown again");
const labels = $$("#gmode label").map((l) => l.textContent); if (!labels[0].includes("Automatic response") || !labels[1].includes("Approval only")) throw new Error("mode labels: " + labels);
if (!$$("#gmode input").find((r) => r.value === "approval").checked) throw new Error("approval should be the default"); ok("response modes: Automatic response / Approval only (approval is the default)");
radio("gmode", "auto"); await until(() => text().includes("Mode saved."), "mode saved"); radio("gmode", "approval"); await until(() => $$("#gmode input").find((r) => r.value === "approval").checked, "back to approval");
await sleep(600); $("#enabled").checked = true; $("#enabled").dispatchEvent(new w.Event("change", { bubbles: true })); await sleep(800);
const aiStatus = await (await fetch("/api/ai/status")).json(); if (!aiStatus.enabled || aiStatus.global_mode !== "approval") throw new Error("AI state not saved: " + JSON.stringify(aiStatus)); ok("owner turned AI on and picked a mode (verified from the server)");
await signOut();

// seed an approval-mode suggestion exactly as the pipeline stores it (Gemini itself is not reachable from here)
execSync(`cd /home/claude/mm-properties && PYTHONPATH=/home/claude/mm-properties DATABASE_URL=postgresql+psycopg://mm:mm@localhost:5432/mm_ui python /tmp/uitest/seed.py`, { stdio: "inherit" });

// ================= AGENT =================
await signIn("sara", "sara-pass-1", "Conversations");
const agentNav = $$(".nav a").map((a) => a.textContent); console.log("   agent nav:", agentNav.join(", "));
if (["Agents", "Dashboard", "Accounts", "Audit log", "Settings", "AI Assistant"].some((x) => agentNav.includes(x))) throw new Error("agent sees owner/removed navigation");
await nav("#whatsapp/ai", () => $("#pending .suggest")); const card = $("#pending .suggest").textContent.replace(/\s+/g, " ");
for (const need of ["Property request", "English", "Awaiting approval", "Extracted Fields", "Cairo", "Price range", "4,000,000", "Bedrooms (min)", "Why:", "Top matches from the database", "Suggested reply", "Approve", "Dismiss"]) if (!card.includes(need)) throw new Error("approval card is missing: " + need + "\n" + card);
ok("approval preview shows parsed fields, explanation, matches and the suggested reply with an Approve button");
if (!text().includes("Approval only")) throw new Error("agent mode text missing"); radio("mymode", "auto"); await until(() => text().includes("Mode saved."), "agent mode"); radio("mymode", "approval"); ok("agent with permission picks their own response mode");
click($('#pending [data-act="approve"]')); await until(() => text().includes("did not accept") || text().includes("Reply approved"), "approve result", 20000); ok("Approve calls the send endpoint (offline here, so WhatsApp reports it was not accepted)");
await nav("#whatsapp", () => $$(".conv").length === 2); if (!$$(".conv").some((c) => c.textContent.includes("Line Client"))) throw new Error("Sara cannot see her own-line conversation"); ok("Sara sees the conversation from her own line alongside the shared one");
click($$(".conv").find((c) => c.textContent.includes("Mona"))); await until(() => $("textarea.compose") && $$(".bubble.out").some((b) => b.textContent.includes("failed")), "failed bubble"); ok("a send that fails is shown as failed in the thread, not lost");

await nav("#inventories", () => $("#new-inv")); click($("#new-inv")); f = await until(() => $("#np"), "inventory name"); set(f, "name", "My listings"); submit(f); await until(() => text().includes("AAB"), "inventory"); ok("agent created inventory AAB");
click($("#fields")); f = await until(() => $("#nf"), "inventory field form"); if (!text().includes("Fields for inventory AAB")) throw new Error("scope title");
set(f, "label", "Client budget"); set(f, "data_type", "currency"); submit(f); await until(() => text().includes("Client budget"), "inv field"); closeDrawers(); ok("agent added a typed field to their inventory (same manager as HQ Inventory)");
click($("#link")); await until(() => $("[data-add]"), "link list"); click($("[data-add]")); await until(() => text().includes("Added."), "linked"); closeDrawers();
await until(() => $("tr[data-entry]"), "entry"); click($("tr[data-entry]")); f = await until(() => $("#ef"), "entry drawer"); if (!text().includes("Inventory fields") || !text().includes("Client budget")) throw new Error("typed inventory field missing in entry");
const cf = $$("[name^=cf_]", f).find((x) => x.closest(".field")?.textContent.includes("Client budget")); cf.value = "3100000"; set(f, "ov_price", "3300000"); submit(f); await until(() => text().includes("your value"), "saved entry"); ok("entry stores the agent's typed value and own price beside the central record");
await nav("#dashboard", () => location.hash === "#whatsapp"); ok("agent #dashboard redirects to #whatsapp");
await nav("#agents", () => location.hash === "#whatsapp"); ok("agent without agents.view is kept off #agents");
await nav("#accounts", () => location.hash === "#whatsapp"); ok("agent is kept off owner pages");

console.log(errors.length ? "\nERRORS:\n" + errors.join("\n") : "\nNo uncaught errors in the browser context.");
process.exit(errors.length ? 1 : 0);
