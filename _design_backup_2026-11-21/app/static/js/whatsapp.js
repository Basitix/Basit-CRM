import { api, esc, fmtDate, parseTimestamp, toast, showFieldErrors, getCsrf, has, money, input, confirmDialog, setButtonLoading } from "./api.js";
import { mountFilters, mountWaitlistLocationSelects } from "./filters.js";
import { currentLanguage, translateText } from "./i18n.js";
import { isMobileViewport, onViewportChange } from "./components/state.js";
import { renderDescriptionBox, renderLinkPill } from "./ui.js";
import { createClientList } from "./components/ClientList.js?v=unslop-1";
import { createChatView } from "./components/ChatView.js?v=unslop-2";
import { createBottomSheet } from "./components/BottomSheet.js";
import { createListRow } from "./components/ListRow.js";
import { createIcon, iconMarkup } from "./components/icons.js?v=unslop-1";
import { createOfflineBanner } from "./components/OfflineBanner.js";
import { createDataTable, createDataTableState } from "./components/index.js?v=unslop-1";

let timer;
let qrInlineCtrl = null;
const stopTimer = () => clearInterval(timer);
const stopQrStage = () => {
  qrInlineCtrl?.abort();
  qrInlineCtrl = null;
};

function mountInlineQrStage(stageEl, { myLine, onConnected, signal }) {
  const lang = currentLanguage();
  const isAr = lang === "ar";
  const tr = (text) => translateText(text, lang);
  let qrPollTimer = null;
  let provisionPromise = null;
  let currentQr = "";
  let currentStatus = myLine?.evolution_connected ? "OPEN" : (myLine?.instance_name ? "CONNECTING" : "UNCONFIGURED");

  const stopQrPoll = () => {
    clearInterval(qrPollTimer);
    qrPollTimer = null;
  };
  signal?.addEventListener("abort", stopQrPoll, { once: true });

  const stepsHtml = isAr
    ? `<ol class="wa-qr-steps">
        <li><span class="wa-qr-step-num">1</span><span>افتح تطبيق <b>واتساب</b> على هاتفك.</span></li>
        <li><span class="wa-qr-step-num">2</span><span>اضغط على <b>القائمة (&#8942;)</b> في أندرويد أو <b>الإعدادات</b> في آيفون.</span></li>
        <li><span class="wa-qr-step-num">3</span><span>اختر <b>الأجهزة المرتبطة</b> ثم <b>ربط جهاز</b>.</span></li>
        <li><span class="wa-qr-step-num">4</span><span>وجّه كاميرا هاتفك نحو رمز الـ QR أعلاه للاتصال وعرض المحادثات.</span></li>
      </ol>`
    : `<ol class="wa-qr-steps">
        <li><span class="wa-qr-step-num">1</span><span>Open <b>WhatsApp</b> on your phone.</span></li>
        <li><span class="wa-qr-step-num">2</span><span>Tap <b>Menu (&#8942;)</b> on Android or <b>Settings</b> on iPhone.</span></li>
        <li><span class="wa-qr-step-num">3</span><span>Select <b>Linked Devices</b> &rarr; <b>Link a Device</b>.</span></li>
        <li><span class="wa-qr-step-num">4</span><span>Point your phone camera at this QR code to connect and start chatting.</span></li>
      </ol>`;

  stageEl.innerHTML = `<div class="card wa-inline-qr-card">
    <div class="wa-inline-qr-head">
      <div class="wa-inline-qr-title-wrap">
        <h2>${esc(tr("Connect Your WhatsApp via QR Code"))}</h2>
        <p class="muted small">${esc(isAr
          ? "لست مسجلاً في واتساب بعد. امسح رمز الاستجابة السريعة (QR) التالي بهاتفك لتفعيل المحادثات."
          : "You are not signed in to WhatsApp yet. Scan this QR code with your phone to connect your account.")}</p>
      </div>
      <div class="wa-inline-qr-badges">
        ${myLine?.instance_name ? `<span class="code muted small">${esc(myLine.instance_name)}</span>` : ""}
        <span class="badge disabled" id="wa-inline-qr-badge">${esc(tr("Generating QR code…"))}</span>
      </div>
    </div>
    <div class="wa-inline-qr-grid">
      <div class="wa-inline-qr-code-col">
        <div class="evo-qr-frame wa-inline-qr-frame">
          <div class="wa-inline-qr-placeholder" id="wa-inline-qr-placeholder">${esc(tr("Loading QR code…"))}</div>
          <img id="wa-inline-qr-img" src="" alt="${esc(tr("WhatsApp QR Code"))}" class="evo-qr-img" hidden>
        </div>
        <p class="small wa-inline-qr-status" id="wa-inline-qr-status" role="status">${esc(tr("Preparing QR code…"))}</p>
        <div class="wa-btn-row wa-btn-center">
          <button type="button" class="btn primary" id="wa-inline-qr-refresh">${esc(tr("Refresh QR Code"))}</button>
        </div>
      </div>
      <div class="wa-inline-qr-steps-col">
        <h3>${esc(tr("How to scan"))}</h3>
        ${stepsHtml}
        <p class="muted small wa-inline-qr-passive">${esc(isAr
          ? "تحديث الحالة يتم تلقائياً كل 4 ثوانٍ فور مسح الرمز."
          : "Status updates automatically every 4 seconds once scanned.")}</p>
      </div>
    </div>
    <div class="wa-scroll-chats-cue" id="wa-scroll-chats-cue" hidden>
      <span class="muted small" id="wa-scroll-chats-text"></span>
      <button type="button" class="btn small" id="wa-scroll-chats-btn">${esc(tr("Scroll down to previous chats"))} &darr;</button>
    </div>
  </div>`;

  const imgEl = stageEl.querySelector("#wa-inline-qr-img");
  const placeholderEl = stageEl.querySelector("#wa-inline-qr-placeholder");
  const badgeEl = stageEl.querySelector("#wa-inline-qr-badge");
  const statusEl = stageEl.querySelector("#wa-inline-qr-status");
  const refreshBtn = stageEl.querySelector("#wa-inline-qr-refresh");
  const cueEl = stageEl.querySelector("#wa-scroll-chats-cue");
  const cueTextEl = stageEl.querySelector("#wa-scroll-chats-text");
  const cueBtn = stageEl.querySelector("#wa-scroll-chats-btn");

  const applyQrState = ({ qr = "", status = "", message = "", isErr = false } = {}) => {
    if (!stageEl.isConnected || signal?.aborted) return;
    if (status) currentStatus = status;
    if (qr) currentQr = qr;
    const isConnected = currentStatus === "OPEN";
    if (badgeEl) {
      badgeEl.className = `badge ${isConnected ? "active" : "disabled"}`;
      badgeEl.textContent = isConnected
        ? tr("Connected")
        : (currentQr ? tr("Scan QR Code") : tr(currentStatus || "Connecting…"));
    }
    if (imgEl && placeholderEl) {
      if (currentQr && !isConnected) {
        if (imgEl.src !== currentQr) imgEl.src = currentQr;
        imgEl.hidden = false;
        placeholderEl.hidden = true;
      } else {
        imgEl.hidden = true;
        placeholderEl.hidden = false;
        placeholderEl.textContent = isConnected ? tr("Connected!") : tr("Loading QR code…");
      }
    }
    if (statusEl && message !== undefined) {
      statusEl.className = `small wa-inline-qr-status ${isErr ? "err" : isConnected ? "ok" : "muted"}`;
      statusEl.textContent = message;
    }
  };

  const handleConnected = async () => {
    stopQrPoll();
    applyQrState({ status: "OPEN", qr: "", message: tr("WhatsApp connected! Syncing chats…") });
    try {
      await api("/whatsapp/my-line/evolution/sync", { method: "POST", body: {} });
    } catch { /* non-fatal background sync */ }
    if (!signal?.aborted && stageEl.isConnected) {
      toast(tr("WhatsApp connected."));
      onConnected?.();
    }
  };

  const pollQr = async ({ forceRefresh = false } = {}) => {
    if (!stageEl.isConnected || signal?.aborted) { stopQrPoll(); return; }
    try {
      const r = await api(`/whatsapp/my-line/evolution/qr${forceRefresh ? "?refresh=1" : ""}`);
      if (!stageEl.isConnected || signal?.aborted) return;
      if (r.status === "OPEN" || r.connected) {
        await handleConnected();
        return;
      }
      if (r.qr_code) {
        applyQrState({
          qr: r.qr_code,
          status: r.status || "CONNECTING",
          message: tr("QR code ready. Scan it from WhatsApp on your phone."),
        });
      }
    } catch { /* ignore transient poll errors */ }
  };

  const startPoll = () => {
    stopQrPoll();
    qrPollTimer = setInterval(() => {
      if (!stageEl.isConnected || signal?.aborted) return stopQrPoll();
      if (document.visibilityState === "visible") pollQr();
    }, 4000);
  };

  const ensureProvision = async ({ force = false } = {}) => {
    if (provisionPromise && !force) return provisionPromise;
    if (refreshBtn) refreshBtn.disabled = true;
    applyQrState({ message: tr("Generating WhatsApp QR code…") });
    provisionPromise = api("/whatsapp/my-line/evolution/provision", { method: "POST", body: {} })
      .then(async (r) => {
        if (!stageEl.isConnected || signal?.aborted) return;
        if (r.status === "OPEN" || r.connected) {
          await handleConnected();
          return;
        }
        applyQrState({
          qr: r.qr_code || "",
          status: r.status || "CONNECTING",
          message: r.qr_code
            ? tr("QR code ready. Scan it from WhatsApp on your phone.")
            : tr("Waiting for QR code…"),
        });
        startPoll();
      })
      .catch((e) => {
        if (!stageEl.isConnected || signal?.aborted) return;
        applyQrState({
          message: e.message || tr("Could not generate QR code. Click Refresh QR Code to retry."),
          isErr: true,
        });
      })
      .finally(() => {
        provisionPromise = null;
        if (refreshBtn?.isConnected) refreshBtn.disabled = false;
      });
    return provisionPromise;
  };

  refreshBtn?.addEventListener("click", () => {
    if (currentQr) pollQr({ forceRefresh: true });
    else ensureProvision({ force: true });
  });
  cueBtn?.addEventListener("click", () => {
    const bodyEl = stageEl.parentElement?.querySelector("#wa-body");
    bodyEl?.scrollIntoView?.({ behavior: "smooth", block: "start" });
  });

  ensureProvision();

  return {
    setPreviousChatsState({ count = 0, showPreviousChats = false } = {}) {
      if (!cueEl) return;
      cueEl.hidden = !showPreviousChats;
      if (cueTextEl) {
        cueTextEl.textContent = isAr
          ? (count > 0 ? `لديك ${count} محادثة سابقة في الأسفل` : "لديك محادثات سابقة في الأسفل")
          : (count > 0 ? `You have ${count} previous conversation${count === 1 ? "" : "s"} below` : "Previous conversations available below");
      }
    },
  };
}

const MMMedia = globalThis.MMMedia || {
  configure() {},
  render() { return document.createElement("div"); },
  paint() { return null; },
  update() { return null; },
  groupReactions(items = []) { return items; },
  decorateThreadDom() {},
  openViewer() { return null; },
  icon() { return document.createElementNS("http://www.w3.org/2000/svg", "svg"); },
};
globalThis.MMMedia = globalThis.MMMedia || MMMedia;

MMMedia.configure({ csrf: getCsrf });  // Share the authenticated API module's current CSRF token.

const ownerInboxStorageKey = (user) => `wa-owner-inbox-agent:${user?.code || "owner"}`;

function readStoredOwnerInbox(user) {
  try {
    const persistent = localStorage.getItem(ownerInboxStorageKey(user));
    if (persistent !== null) return persistent;
  } catch { /* ignore unavailable storage */ }
  return sessionStorage.getItem("wa-owner-inbox-agent");
}

function writeStoredOwnerInbox(user, code, { syncServer = true } = {}) {
  const value = code || "shared";
  sessionStorage.setItem("wa-owner-inbox-agent", value);
  try { localStorage.setItem(ownerInboxStorageKey(user), value); } catch { /* ignore */ }
  if (syncServer && user?.role === "owner") {
    api("/whatsapp/active-inbox", { method: "PUT", body: { account: value } }).catch(() => {});
  }
}

function clearStoredOwnerInbox(user) {
  sessionStorage.removeItem("wa-owner-inbox-agent");
  try { localStorage.removeItem(ownerInboxStorageKey(user)); } catch { /* ignore */ }
}

function resolveSelectedInbox(inboxCodes, agentInbox, requestedAgent, user) {
  if (user?.role !== "owner") return "";
  if (requestedAgent && inboxCodes.has(requestedAgent)) return requestedAgent;
  const serverInbox = agentInbox?.selected_inbox;
  if (serverInbox === "shared") return "";
  if (serverInbox && inboxCodes.has(serverInbox)) return serverInbox;
  const stored = readStoredOwnerInbox(user);
  if (stored === "shared") return "";
  if (stored && inboxCodes.has(stored)) return stored;
  return agentInbox?.owner_inbox?.has_line ? agentInbox.owner_inbox.code : "";
}

function reconcileConversationPage(map, result, filters, { reset = false } = {}) {
  const rows = result?.conversations || [];
  const page = Number(result?.page) || 1;
  if (reset || (page <= 1 && !result?.has_more)) {
    map.clear();
  } else if (page <= 1 && rows.length) {
    const freshIds = new Set(rows.map((c) => c.id));
    const tailTs = parseTimestamp(rows[rows.length - 1]?.last_message_at || 0).getTime();
    const oldestFirst = filters?.params?.().get("sort") === "oldest";
    for (const [id, existing] of map.entries()) {
      if (freshIds.has(id)) continue;
      const ts = parseTimestamp(existing?.last_message_at || 0).getTime();
      if (!Number.isFinite(tailTs) || (oldestFirst ? ts <= tailTs : ts >= tailTs)) {
        map.delete(id);
      }
    }
  }
  rows.forEach((conv) => map.set(conv.id, conv));
}

const lineLabel = (c) => (c.line ? `${c.line.agent || "Earlier conversation"}${c.line.number ? " \u00b7 " + c.line.number : ""}` : "");
const contactLabel = (contact) => contact.label || contact.name || (/^\d+$/.test(contact.phone) ? `+${contact.phone}` : contact.phone);
const initials = (c) => {
  const w = (c.contact.name || "").trim().split(/\s+/).filter(Boolean);
  return w.length ? ([...w[0]][0] + (w[1] ? [...w[1]][0] : "")).toUpperCase() : "#";
};
const avatar = (c) => {
  const idx = Number(String(c?.contact?.phone || "").slice(-2)) % 6 || 0;
  const fallback = initials(c);
  const src = c?.contact?.avatar_url || "";
  if (src) {
    return `<span class="av av-${idx}" aria-hidden="true"><img src="${esc(src)}" alt="" loading="lazy" decoding="async" data-av-fallback="${esc(fallback)}"></span>`;
  }
  return `<span class="av av-${idx}" aria-hidden="true">${esc(fallback)}</span>`;
};

const FIELD_LABELS = { transaction: "Looking to", address: "Address / area", property_type: "Property type", name: "Name", property_id: "Property ID",
  bedrooms_min: "Bedrooms (min)", bathrooms_min: "Bathrooms (min)" };

export function parsedRows(f = {}) {
  const rows = [];
  if (f.transaction && f.transaction !== "unknown") rows.push([FIELD_LABELS.transaction, f.transaction === "buy" ? "Buy" : "Rent"]);
  for (const k of ["address", "property_type", "name", "property_id"]) if (f[k]) rows.push([FIELD_LABELS[k], f[k]]);
  if (f.price_min != null || f.price_max != null) rows.push(["Price range", `${f.price_min != null ? Number(f.price_min).toLocaleString() : "any"} – ${f.price_max != null ? Number(f.price_max).toLocaleString() : "any"}`]);
  if (f.size_min != null || f.size_max != null) rows.push(["Size (m²)", `${f.size_min ?? "any"} – ${f.size_max ?? "any"}`]);
  for (const k of ["bedrooms_min", "bathrooms_min"]) if (f[k] != null) rows.push([FIELD_LABELS[k], f[k]]);
  if ((f.features || []).length) rows.push(["Features", f.features.join(", ")]);
  for (const [k, v] of Object.entries(f.other || {})) rows.push([k, v]);
  return rows;
}

export function decisionCard(d, user, { link = false, onDone, ownerAgentCode = "" } = {}) {
  const fields = (d.requirements || {}).fields || {};
  const rows = parsedRows(fields);
  const pending = d.status === "pending";
  const canAct = pending && has(user, "ai.review_suggestions");
  const scopedDecision = (path) => ownerAgentCode
    ? `${path}${path.includes("?") ? "&" : "?"}agent=${encodeURIComponent(ownerAgentCode)}` : path;

  const decisionBadgeClass = d.decision === "approval" ? "warning"
    : d.decision === "auto_send" ? "active"
    : d.decision === "no_action" ? "disabled"
    : "warning";

  const decisionBadgeLabel = d.decision === "approval" ? "Awaiting approval"
    : d.decision === "auto_send" ? "Sent automatically"
    : d.decision === "no_action" ? "No reply"
    : "Needs you";

  const cleanWhy = d.explanation && !d.explanation.startsWith("Parsed criteria") && d.explanation !== "Waiting for your approval."
    ? d.explanation
    : (d.reason && !d.reason.startsWith("Parsed criteria") && d.reason !== "Waiting for your approval." ? d.reason : "Matched against available inventory criteria.");

  const wrap = document.createElement("div");
  wrap.className = "suggest";
  wrap.innerHTML = `<div class="row ai-head-row"><b>${esc(d.contact)}</b><span class="muted small">${esc(fmtDate(d.created_at))}</span>
      ${d.classification ? `<span class="badge">${d.classification === "property_request" ? "Property request" : "Not about a property"}</span>` : ""}
      ${d.language ? `<span class="badge">${d.language === "ar" ? "Arabic" : "English"}</span>` : ""}<span class="badge ${decisionBadgeClass}">${decisionBadgeLabel}</span></div>
    ${link ? `<p class="small ai-customer-quote">Customer wrote: <span class="ai-incoming-text" dir="auto">“${esc(d.incoming)}”</span></p>` : ""}
    ${rows.length ? `
      <div class="ai-chips-wrap">
        <div class="ai-section-title">Extracted Fields</div>
        <div class="ai-chips">
          ${rows.map(([k, v]) => `<span class="ai-chip"><span class="ai-chip-label">${esc(k)}:</span> <bdi class="ai-chip-val" dir="auto">${esc(v)}</bdi></span>`).join("")}
        </div>
      </div>`
      : '<p class="muted small">No property details were found in the message.</p>'}
    <div class="ai-why-block small"><b>Why:</b> <span>${esc(cleanWhy)}</span></div>
    ${d.properties.length ? `
      <div class="ai-matches-section">
        <div class="ai-section-title">Top matches from the database</div>
        <div class="ai-match-cards">
          ${d.properties.map((p, idx) => `
            <div class="ai-match-card">
              <div class="ai-match-header">
                <span class="ai-match-num">#${idx + 1}</span>
                <bdi class="ai-match-title" dir="auto" title="${esc(p.title)}">${esc(p.title)}</bdi>
                <span class="code ai-match-code">${esc(p.code)}</span>
              </div>
              <div class="ai-match-meta">
                <span class="ai-match-city"><bdi dir="auto">${esc(p.city || "")}</bdi></span>
                <span class="ai-match-price"><b>${money(p.price, p.currency)}</b></span>
              </div>
            </div>`).join("")}
        </div>
      </div>` : ""}
    ${d.suggested_reply ? `
      <div class="ai-reply-section">
        <div class="ai-section-title">
          <span>Suggested reply</span>
          ${canAct ? '<span class="ai-staging-tag">Draft &middot; Staging</span>' : ""}
        </div>
        <div class="ai-reply-container">
          ${canAct ? `
            <textarea class="ai-reply-textarea" rows="3" aria-label="Suggested reply" dir="auto">${esc(d.suggested_reply)}</textarea>`
            : `<p class="small suggested-reply" dir="auto">${esc(d.suggested_reply)}</p>`}
        </div>
      </div>` : ""}
    ${canAct ? `<div class="row ai-card-actions">${d.suggested_reply ? '<button class="btn primary" data-act="approve">Approve</button>' : ""}<button class="btn" data-act="dismiss">Dismiss</button>${link ? `<a class="btn" data-open-conversation href="#whatsapp/${d.conversation_id}">Open conversation</a>` : ""}</div>`
      : pending ? '<p class="muted small">You do not have permission to approve replies.</p>' : `<span class="badge">${esc(d.status)}</span>`}`;
  wrap.querySelector("[data-open-conversation]")?.addEventListener("click", () => {
    if (user.role === "owner") writeStoredOwnerInbox(user, ownerAgentCode);
  });
  wrap.onclick = async (ev) => {
    const b = ev.target.closest("[data-act]"); if (!b) return;
    setButtonLoading(b, true);
    try {
      if (b.dataset.act === "approve") { await api(scopedDecision(`/ai/decisions/${d.id}/approve`), { method: "POST", body: { text: wrap.querySelector("textarea")?.value || d.suggested_reply } }); toast("Reply approved and sent."); }
      else { await api(scopedDecision(`/ai/decisions/${d.id}/dismiss`), { method: "POST", body: {} }); toast("Dismissed."); }
      onDone && onDone();
    } catch (e) { toast(e.message); setButtonLoading(b, false); onDone && onDone(); }
  };
  return wrap;
}

export async function renderWhatsApp(el, ctx, param, { skipAutoQr = false } = {}) {
  stopTimer();
  stopQrStage();
  const user = ctx.state.user;
  const [st, myLine] = await Promise.all([
    api("/whatsapp/status"),
    api("/whatsapp/my-line").catch(() => null),
  ]);
  if (!el.isConnected) return;
  const isEvo = myLine?.whatsapp_provider === "evolution";
  if (param === "qr") {
    history.replaceState(null, "", "#whatsapp");
  }
  const cleanParam = param === "qr" ? "" : (param || "");
  const needsQrOnboarding = Boolean(isEvo && myLine && !myLine.evolution_connected);
  if (!st.setup_complete && !needsQrOnboarding) {
    el.innerHTML = `<div class="card empty"><h2>WhatsApp is not connected yet</h2><p>${user.role === "owner" ? "Your developer will set up the WhatsApp connection. This page will show your conversations as soon as that is finished." : "Your own WhatsApp line is not connected yet. Your developer sets it up; this page will show your conversations as soon as it is ready."}</p></div>`;
    return;
  }
  el.innerHTML = `<div class="tabs" role="tablist" aria-label="WhatsApp">
      <a class="btn" role="tab" href="#whatsapp" aria-pressed="${cleanParam !== "ai"}">Conversations</a>
      <a class="btn" role="tab" href="#whatsapp/ai" aria-pressed="${cleanParam === "ai"}">AI</a>
    </div>
    ${needsQrOnboarding && cleanParam !== "ai" ? `<section class="wa-inline-qr-stage" id="wa-inline-qr-stage"></section>` : ""}
    <div id="wa-body"${needsQrOnboarding && cleanParam !== "ai" ? " hidden" : ""}></div>`;

  const body = el.querySelector("#wa-body");
  if (cleanParam === "ai") return renderAITab(body, ctx);

  let qrStageApi = null;
  if (needsQrOnboarding) {
    qrInlineCtrl = new AbortController();
    window.addEventListener("mm:before-route-leave", stopQrStage, { once: true, signal: qrInlineCtrl.signal });
    const stageEl = el.querySelector("#wa-inline-qr-stage");
    if (stageEl) {
      qrStageApi = mountInlineQrStage(stageEl, {
        myLine,
        onConnected: () => renderWhatsApp(el, ctx, cleanParam, { skipAutoQr: true }),
        signal: qrInlineCtrl.signal,
      });
    }
  }

  let initialScrolled = false;
  return renderConversations(body, ctx, cleanParam, {
    onChatsLoaded: ({ total = 0, visibleCount = 0, hasActiveFilters = false, hasRequestedChat = false } = {}) => {
      if (!needsQrOnboarding) return;
      const showChats = total > 0 || visibleCount > 0 || hasActiveFilters;
      body.hidden = !showChats;
      qrStageApi?.setPreviousChatsState({ count: Math.max(total, visibleCount), showPreviousChats: showChats });
      if (showChats && hasRequestedChat && !initialScrolled) {
        initialScrolled = true;
        requestAnimationFrame(() => body.scrollIntoView?.({ behavior: "smooth", block: "start" }));
      }
    },
  });
}

const mediaBusy = (root) => !!document.querySelector(".mm-viewer") || [...root.querySelectorAll("audio, video")].some((m) => !m.paused);

async function renderConversations(el, ctx, param, { onChatsLoaded = null } = {}) {
  const user = ctx.state.user;
  const [conversationParam, query] = (param || "").split("?", 2);
  const requestedAgent = new URLSearchParams(query || "").get("agent");
  let agentInbox = user.role === "owner" ? await api("/whatsapp/agents") : null;
  const inboxCodesFor = (data) => new Set([
    ...(data?.agents || []).map((agent) => agent.code),
    ...(data?.owner_inbox?.has_line ? [data.owner_inbox.code] : []),
  ]);
  const inboxCodes = inboxCodesFor(agentInbox);
  let lastServerInbox = agentInbox?.selected_inbox ?? null;
  let selectedAgent = resolveSelectedInbox(inboxCodes, agentInbox, requestedAgent, user);
  if (user.role === "owner" && requestedAgent && inboxCodes.has(requestedAgent)) {
    writeStoredOwnerInbox(user, requestedAgent);
  } else if (user.role === "owner" && selectedAgent !== undefined) {
    writeStoredOwnerInbox(user, selectedAgent, { syncServer: false });
  }
  const scoped = (path) => {
    if (user.role !== "owner" || !selectedAgent) return path;
    return `${path}${path.includes("?") ? "&" : "?"}agent=${encodeURIComponent(selectedAgent)}`;
  };
  MMMedia.configure({ scopeQuery: user.role === "owner" && selectedAgent
    ? `agent=${encodeURIComponent(selectedAgent)}` : "" });
  const initialMobile = isMobileViewport();
  let active = conversationParam ? Number(conversationParam) : null;
  if (!active && user.role !== "owner" && !initialMobile) {  // agents reopen their own last chat on desktop
    try { active = (await api("/whatsapp/last-chat")).conversation_id || null; } catch { active = null; }
    if (active) history.replaceState(null, "", "#whatsapp/" + active);
  }
  const remember = (id) => api(scoped("/whatsapp/last-chat"), { method: "PUT", body: { conversation_id: id } }).catch(() => {});

  if (initialMobile) {
    const mobileCtrl = new AbortController();
    const { signal } = mobileCtrl;
    const conversationsById = new Map();
    let conversationPage = 0;
    let conversationHasMore = false;
    let loadingMoreConversations = false;
    let listSequence = 0;
    let listLoading = true;
    let listError = null;
    let chatView = null;
    let pushedHistory = false;
    let hasOlder = false;
    let loadingOlder = false;
    let markingRead = false;
    let currentMessages = [];
    const drafts = new Map();

    const curLang = currentLanguage();
    el.innerHTML = `<div class="filters" id="wa-filters" style="display:none;"></div><div class="m-chips-host" id="m-wa-chips"></div>${agentInbox ? `<div id="wa-agent-inbox-wrap"><label for="wa-agent-inbox">${esc(translateText("WhatsApp inbox", curLang))}</label><select id="wa-agent-inbox" aria-label="${esc(translateText("WhatsApp inbox", curLang))}">${agentInbox.owner_inbox?.has_line ? `<option value="${esc(agentInbox.owner_inbox.code)}" ${selectedAgent === agentInbox.owner_inbox.code ? "selected" : ""}>My account line — ${agentInbox.owner_inbox.unread} unread</option>` : ""}
      <option value="" ${selectedAgent === "" ? "selected" : ""}>Unassigned / shared inbox (${agentInbox.unassigned_unread || 0} unread)</option>
      ${agentInbox.agents.map((agent) => `<option value="${esc(agent.code)}"${agent.code === selectedAgent ? " selected" : ""}>${esc(agent.name)}${agent.status === "active" ? "" : ` (${esc(agent.status)})`} — ${agent.unread} unread</option>`).join("")}</select><span class="muted small">${esc(translateText("Choose an account to view only its WhatsApp conversations.", curLang))}</span></div>` : ""}`;

    const filtersBox = el.querySelector("#wa-filters");
    const mChipsHost = el.querySelector("#m-wa-chips");
    const inboxWrap = el.querySelector("#wa-agent-inbox-wrap");

    function syncMobileFilterChips() {
      if (!mChipsHost || !filtersBox) return;
      const srcChips = filtersBox.querySelector("#chips");
      mChipsHost.replaceChildren();
      if (!srcChips) return;
      Array.from(srcChips.children).forEach((child, idx) => {
        const clone = child.cloneNode(true);
        clone.addEventListener("click", (ev) => {
          const resetBtn = ev.target?.closest?.("[data-reset]");
          if (resetBtn) {
            srcChips.querySelector("[data-reset]")?.click();
            return;
          }
          const btn = ev.target?.closest?.("button");
          if (btn) {
            const orig = srcChips.children[idx]?.querySelector?.("button");
            orig?.click();
          }
        });
        mChipsHost.appendChild(clone);
      });
    }

    const filters = mountFilters(filtersBox, [
      { key: "read_state", label: "Status", type: "select", options: [["unread", "Unread"], ["read", "Read"]] },
      { key: "ai_responded", label: "AI responded", type: "bool" },
      { key: "date", label: "Last message date", type: "daterange", minKey: "date_from", maxKey: "date_to" },
      { key: "sort", label: "Order", type: "select", options: [["newest", "Newest first"], ["oldest", "Oldest first"]] }], () => {
      conversationsById.clear();
      conversationPage = 0;
      conversationHasMore = false;
      refreshMobileList(true);
    });

    function conversationUrl(page) {
      const p = filters.params();
      p.set("page", String(page));
      p.set("per_page", "100");
      return scoped(`/whatsapp/conversations?${p.toString()}`);
    }

    function applyFilters(all) {
      const p = filters.params(), ai = p.get("ai_responded"), st = p.get("read_state"), from = p.get("date_from"), to = p.get("date_to");
      const cairoDay = (timestamp) => new Intl.DateTimeFormat("en-CA", { timeZone: "Africa/Cairo" }).format(timestamp);
      const rows = all.filter((c) => {
        if (st === "unread" && !c.unread) return false;
        if (st === "read" && c.unread) return false;
        if (ai === "true" && !c.ai_replied) return false;
        if (ai === "false" && c.ai_replied) return false;
        const t = c.last_message_at ? parseTimestamp(c.last_message_at) : null;
        if ((from || to) && (!t || Number.isNaN(t.getTime()))) return false;
        const day = t ? cairoDay(t) : "";
        return !(from && day < from) && !(to && day > to);
      });
      const dir = p.get("sort") === "oldest" ? 1 : -1;
      return rows.sort((a, b) => dir * (parseTimestamp(a.last_message_at || 0) - parseTimestamp(b.last_message_at || 0)));
    }

    const clientList = createClientList({
      filterMountEl: filtersBox,
      ownerInboxControlEl: inboxWrap,
      onSelect: (c) => openMobileChat(c.id, c, { push: true }),
      onRefresh: () => refreshMobileList(false),
      onLoadMore: async () => {
        if (loadingMoreConversations || !conversationHasMore) return;
        loadingMoreConversations = true;
        try {
          const nextPage = conversationPage + 1;
          const result = await api(conversationUrl(nextPage));
          result.conversations.forEach((conv) => conversationsById.set(conv.id, conv));
          conversationPage = nextPage;
          conversationHasMore = result.has_more;
          updateClientListUi();
        } catch (err) {
          toast(`Could not load older conversations: ${err.message}`);
        } finally {
          loadingMoreConversations = false;
        }
      },
      onResetFilters: () => {
        filtersBox.querySelector("[data-reset]")?.click();
      },
      onLongPress: (c) => {
        const curLang = currentLanguage();
        const digits = String(c.contact?.phone || "").replace(/\D/g, "");
        const validDigits = digits.length >= 8 && digits.length <= 15 && !digits.startsWith("0") ? digits : "";
        const list = document.createElement("div");
        list.className = "m-action-sheet-list";
        const sheet = createBottomSheet({
          title: contactLabel(c.contact || {}),
          content: list,
        });
        list.appendChild(createListRow({
          leading: createIcon("whatsapp"),
          title: translateText("Open conversation", curLang),
          variant: "settings",
          onClick: () => {
            sheet.close();
            openMobileChat(c.id, c, { push: true });
          },
        }));
        if (validDigits) {
          list.appendChild(createListRow({
            leading: createIcon("share"),
            title: translateText("Open WhatsApp", curLang),
            subtitle: `+${validDigits}`,
            variant: "settings",
            onClick: () => {
              sheet.close();
              window.open(`https://wa.me/${validDigits}`, "_blank", "noopener");
            },
          }));
        }
        sheet.open();
      },
    });
    el.appendChild(clientList.el);
    const pageScroller = el.closest?.(".content");
    if (pageScroller) clientList.bindScrollHost?.(pageScroller);
    if (mChipsHost) {
      clientList.el.querySelector(".m-client-sticky-top")?.appendChild(mChipsHost);
      const srcChipsEl = filtersBox?.querySelector("#chips");
      if (srcChipsEl && typeof MutationObserver === "function") {
        const obs = new MutationObserver(() => syncMobileFilterChips());
        obs.observe(srcChipsEl, { childList: true, subtree: true });
        signal.addEventListener("abort", () => obs.disconnect(), { once: true });
      }
      syncMobileFilterChips();
    }

    function updateClientListUi() {
      syncMobileFilterChips();
      clientList.update({
        conversations: applyFilters([...conversationsById.values()]),
        loading: listLoading,
        error: listError,
        hasMore: conversationHasMore,
        activeId: active,
        activeFilterCount: [...filters.params().keys()].length,
      });
    }

    async function refreshAgentCountsMobile() {
      if (!agentInbox) return;
      agentInbox = await api("/whatsapp/agents");
      const nextCodes = inboxCodesFor(agentInbox);
      const serverInbox = agentInbox?.selected_inbox ?? null;
      const serverChanged = serverInbox && serverInbox !== lastServerInbox;
      lastServerInbox = serverInbox;
      if (serverChanged && (serverInbox === "shared" || nextCodes.has(serverInbox))) {
        const nextSelected = serverInbox === "shared" ? "" : serverInbox;
        if (nextSelected !== selectedAgent) {
          selectedAgent = nextSelected;
          writeStoredOwnerInbox(user, selectedAgent, { syncServer: false });
          MMMedia.configure({ scopeQuery: selectedAgent ? `agent=${encodeURIComponent(selectedAgent)}` : "" });
          active = null;
          conversationsById.clear();
          conversationPage = 0;
          conversationHasMore = false;
          closeMobileChat({ fromPop: false });
        }
      } else if (selectedAgent && !nextCodes.has(selectedAgent)) {
        selectedAgent = "";
        clearStoredOwnerInbox(user);
        MMMedia.configure({ scopeQuery: "" });
        active = null;
        conversationsById.clear();
        conversationPage = 0;
        conversationHasMore = false;
        closeMobileChat({ fromPop: false });
      }
      const select = inboxWrap?.querySelector("#wa-agent-inbox");
      if (!select) return;
      select.innerHTML = `${agentInbox.owner_inbox?.has_line ? `<option value="${esc(agentInbox.owner_inbox.code)}">My account line — ${agentInbox.owner_inbox.unread} unread</option>` : ""}
        <option value="">Unassigned / shared inbox (${agentInbox.unassigned_unread || 0} unread)</option>
        ${agentInbox.agents.map((agent) => `<option value="${esc(agent.code)}">${esc(agent.name)}${agent.status === "active" ? "" : ` (${esc(agent.status)})`} — ${agent.unread} unread</option>`).join("")}`;
      select.value = selectedAgent;
      select._mmSelectApi?.sync?.();
    }

    async function refreshMobileList(showLoading = false) {
      const sequence = ++listSequence;
      if (showLoading) { listLoading = true; listError = null; updateClientListUi(); }
      try {
        const result = await api(conversationUrl(1));
        if (sequence !== listSequence) return;
        reconcileConversationPage(conversationsById, result, filters, { reset: conversationPage <= 1 });
        conversationPage = Math.max(conversationPage, 1);
        conversationHasMore = result.has_more;
        listLoading = false;
        listError = null;
        updateClientListUi();
        onChatsLoaded?.({
          total: Number(result.total ?? conversationsById.size) || 0,
          visibleCount: conversationsById.size,
          hasActiveFilters: [...filters.params().keys()].length > 0,
          hasRequestedChat: Boolean(conversationParam),
        });
      } catch (err) {
        if (sequence !== listSequence) return;
        listLoading = false;
        listError = err.message || "Could not load conversations.";
        updateClientListUi();
        onChatsLoaded?.({
          total: conversationsById.size,
          visibleCount: conversationsById.size,
          hasActiveFilters: [...filters.params().keys()].length > 0,
          hasRequestedChat: Boolean(conversationParam),
        });
      }
    }

    async function mobileForwardDialog(message) {
      if (!["text", "button", "interactive"].includes(message.type) || !message.body?.trim()) {
        toast("Only text messages can be forwarded.");
        return;
      }
      try {
        const conversations = (await api(scoped("/whatsapp/conversations"))).conversations
          .filter((c) => c.id !== active && c.can_send && (c.window_open || c.provider === "evolution"));
        if (!conversations.length) { toast("No other conversation is currently available for sending a text message."); return; }
        const list = document.createElement("div");
        list.className = "m-action-sheet-list";
        const sheet = createBottomSheet({
          title: translateText("Forward message manually", currentLanguage()),
          content: list,
        });
        conversations.forEach((dest) => {
          list.appendChild(createListRow({
            title: contactLabel(dest.contact),
            subtitle: lineLabel(dest),
            variant: "settings",
            onClick: async () => {
              sheet.close();
              try {
                await api(scoped(`/whatsapp/conversations/${dest.id}/messages/${message.id}/forward`), { method: "POST", body: {} });
                toast("Message resent manually. It is not a native WhatsApp forward.");
                refreshMobileList(false);
              } catch (e) { toast(e.message); }
            },
          }));
        });
        sheet.open();
      } catch (e) { toast(e.message); }
    }

    async function loadMobileThread(scrollToLatest = false) {
      if (!active || !chatView) return;
      const requested = active;
      try {
        const [t, dec] = await Promise.all([
          api(scoped(`/whatsapp/conversations/${requested}`)),
          api(scoped("/ai/decisions?status=pending")).catch(() => ({ decisions: [] })),
        ]);
        if (active !== requested) return;
        const c = t.conversation;
        const latest = MMMedia.groupReactions(t.messages || []);
        const returnedOldest = Number(latest[0]?.id);
        const loadedOldest = currentMessages.map((m) => Number(m.id)).filter(Number.isFinite).sort((a, b) => a - b)[0];
        if (!latest.length) {
          currentMessages = [];
          hasOlder = false;
        } else if (!currentMessages.length || !Number.isFinite(loadedOldest) || !Number.isFinite(returnedOldest) || loadedOldest >= returnedOldest) {
          currentMessages = latest;
          hasOlder = Boolean(t.has_older);
        } else {
          const olderKept = currentMessages.filter((m) => Number(m.id) < returnedOldest);
          const seen = new Set(latest.map((m) => String(m.id)));
          currentMessages = [...olderKept.filter((m) => !seen.has(String(m.id))), ...latest];
        }
        const mine = (dec.decisions || []).filter((d) => d.conversation_id === requested);
        chatView.setData({
          detail: t,
          messages: currentMessages,
          hasOlder,
          loadingOlder,
          decisions: mine,
          agentsList: agentInbox?.agents || [],
          scrollToBottomOnOpen: scrollToLatest,
        });
      } catch (e) {
        if (active !== requested) return;
        if (e.status === 404) {
          closeMobileChat({ fromPop: false });
          refreshMobileList(false);
          return;
        }
        chatView?.setError(e.message || "Request failed.");
      }
    }

    let savedScrollTop = 0;
    async function openMobileChat(convId, cachedConv = null, { push = true } = {}) {
      const scroller = el.closest?.(".content");
      if (scroller && !active) savedScrollTop = scroller.scrollTop;
      if (active && active !== convId && chatView) {
        drafts.set(active, chatView.getDraft());
      }
      active = convId;
      currentMessages = [];
      hasOlder = false;
      updateClientListUi();
      if (push && !location.hash.endsWith("/" + active)) {
        history.pushState({ waChatId: active }, "", "#whatsapp/" + active);
        pushedHistory = true;
      }
      remember(active);
      if (active !== convId || !el.isConnected) return;
      try {
        if (!chatView) {
          chatView = createChatView({
            onBack: () => {
              if (pushedHistory) {
                pushedHistory = false;
                history.back();
              } else {
                history.pushState(null, "", "#whatsapp");
                closeMobileChat({ fromPop: true });
              }
            },
            onSendText: async (text, convId = active) => {
              const targetId = convId || active;
              if (!targetId) return null;
              const res = await api(scoped(`/whatsapp/conversations/${targetId}/messages`), { method: "POST", body: { text } });
              refreshMobileList(false);
              if (targetId === active) void loadMobileThread(false);
              return res?.message || null;
            },
            onSendTemplate: async (template) => {
              await api(scoped(`/whatsapp/conversations/${active}/messages`), { method: "POST", body: { template } });
              await loadMobileThread(true);
              refreshMobileList(false);
            },
            onVisibleUnread: (cid, { messageIds = [], providerIds = [] } = {}) => {
              if (!active || cid !== active || markingRead) return;
              markingRead = true;
              api(scoped(`/whatsapp/conversations/${cid}/read`), {
                method: "POST",
                body: { message_ids: messageIds, provider_ids: providerIds },
              })
                .then(() => refreshMobileList(false))
                .catch(() => {})
                .finally(() => { markingRead = false; });
            },
            onLoadOlder: async () => {
              if (!active || loadingOlder || !hasOlder) return;
              const requested = active;
              const oldest = currentMessages.map((m) => Number(m.id)).filter(Number.isFinite).sort((a, b) => a - b)[0];
              if (!oldest) {
                hasOlder = false;
                chatView?.setOlderState?.({ hasOlder: false, loadingOlder: false });
                return;
              }
              loadingOlder = true;
              chatView?.setOlderState?.({ hasOlder, loadingOlder: true });
              try {
                const page = await api(scoped(`/whatsapp/conversations/${requested}?before=${oldest}`));
                if (active !== requested) return;
                const prepended = MMMedia.groupReactions(page.messages || []);
                const existingIds = new Set(currentMessages.map((m) => String(m.id)));
                const uniqueOlder = prepended.filter((m) => !existingIds.has(String(m.id)));
                hasOlder = Boolean(page.has_older) && uniqueOlder.length > 0;
                currentMessages = [...uniqueOlder, ...currentMessages];
                chatView?.prependOlderMessages?.({ messages: currentMessages, hasOlder });
              } catch (e) {
                toast(e.message);
              } finally {
                loadingOlder = false;
                if (active === requested) {
                  chatView?.setOlderState?.({ hasOlder, loadingOlder: false });
                }
              }
            },
            onForwardMessage: (msg) => mobileForwardDialog(msg),
            onAssignAgent: async (code) => {
              await api(scoped(`/whatsapp/conversations/${active}/assign`), { method: "POST", body: { account: code } });
              selectedAgent = code || "";
              lastServerInbox = selectedAgent || "shared";
              writeStoredOwnerInbox(user, selectedAgent);
              MMMedia.configure({ scopeQuery: selectedAgent ? `agent=${encodeURIComponent(selectedAgent)}` : "" });
              conversationsById.clear();
              conversationPage = 0;
              conversationHasMore = false;
              const select = inboxWrap?.querySelector("#wa-agent-inbox");
              if (select) {
                select.value = selectedAgent;
                select._mmSelectApi?.sync?.();
              }
              toast("Conversation assignment updated.");
              await loadMobileThread(false);
              await refreshMobileList(false);
            },
            onSaveWaitlist: async (body) => {
              await api(scoped(`/whatsapp/conversations/${active}/waitlist`), { method: "PUT", body });
              toast("Saved.");
              await loadMobileThread(false);
            },
            onResumeSending: async (cid) => {
              await api(scoped(`/whatsapp/conversations/${cid}/resume-sending`), { method: "POST", body: { requeue_blocked: false } });
              toast("Sending resumed for this conversation.");
              await loadMobileThread(false);
              refreshMobileList(false);
            },
            onReconnectSession: async (sess) => {
              if (!sess) { window.location.hash = "#settings"; return; }
              await api(`/whatsapp/sessions/${encodeURIComponent(sess)}/resume`, { method: "POST", body: {} });
              toast("WhatsApp session reconnected.");
              await loadMobileThread(false);
            },
            onRetryLoad: () => loadMobileThread(true),
            renderRichBubble: (message, opts) => MMMedia.render(message, {
              ...opts,
              onForward: mobileForwardDialog,
            }),
            renderDecisionCard: (d) => decisionCard(d, user, {
              ownerAgentCode: selectedAgent,
              onDone: () => { loadMobileThread(true); refreshMobileList(false); },
            }),
          });
        }
        chatView.setDraft(drafts.get(active) || "");
        chatView.showLoading(cachedConv?.contact || conversationsById.get(active)?.contact || {});
        chatView.open();
      } catch (err) {
        active = null;
        updateClientListUi();
        toast(err?.message || "Could not open conversation.");
        return;
      }
      await loadMobileThread(true);
    }

    function closeMobileChat({ fromPop = false } = {}) {
      if (active && chatView) drafts.set(active, chatView.getDraft());
      active = null;
      pushedHistory = false;
      chatView?.close();
      updateClientListUi();
      const scroller = el.closest?.(".content");
      if (scroller && savedScrollTop > 0) {
        requestAnimationFrame(() => { scroller.scrollTop = savedScrollTop; });
      }
      if (!fromPop && location.hash !== "#whatsapp") {
        history.replaceState(null, "", "#whatsapp");
      }
    }

    inboxWrap?.querySelector("#wa-agent-inbox")?.addEventListener("change", (event) => {
      selectedAgent = event.target.value;
      lastServerInbox = selectedAgent || "shared";
      writeStoredOwnerInbox(user, selectedAgent);
      MMMedia.configure({ scopeQuery: selectedAgent ? `agent=${encodeURIComponent(selectedAgent)}` : "" });
      conversationsById.clear();
      conversationPage = 0;
      conversationHasMore = false;
      closeMobileChat({ fromPop: false });
      refreshMobileList(true);
    }, { signal });

    window.addEventListener("mm:wa-subroute", (ev) => {
      const nextParam = ev.detail?.param || "";
      if (!nextParam) {
        closeMobileChat({ fromPop: true });
      } else {
        const nextId = Number(nextParam);
        if (nextId && nextId !== active) {
          openMobileChat(nextId, conversationsById.get(nextId), { push: false });
        }
      }
    }, { signal });

    const cleanupMobile = () => {
      stopTimer();
      stopVp();
      mobileCtrl.abort();
      chatView?.destroy();
      clientList.destroy();
    };
    window.addEventListener("mm:before-route-leave", cleanupMobile, { once: true, signal });

    const stopVp = onViewportChange((nowMobile) => {
      if (!nowMobile && el.isConnected) {
        cleanupMobile();
        renderConversations(el, ctx, active ? String(active) : "", { onChatsLoaded });
      }
    });

    await refreshMobileList(true);
    if (active || conversationParam) {
      if (!active || !conversationsById.has(active)) {
        const match = [...conversationsById.values()].find(
          (c) => c.contact && (String(c.contact.phone) === String(conversationParam) ||
                 String(c.contact.phone).replace(/\D/g, "").endsWith(String(conversationParam).replace(/\D/g, ""))),
        );
        if (match) {
          active = match.id;
          history.replaceState(null, "", "#whatsapp/" + active);
        }
      }
      if (active) await openMobileChat(active, conversationsById.get(active), { push: false });
    }
    let mobileSyncInFlight = false;
    const syncMobileNow = async () => {
      if (!el.isConnected) { cleanupMobile(); return; }
      if (mobileSyncInFlight) return;
      mobileSyncInFlight = true;
      try {
        await refreshAgentCountsMobile();
        await refreshMobileList(false);
        if (active && !mediaBusy(chatView?.el || el)) await loadMobileThread(false);
      } catch (e) {
        if (e.status === 401 || e.code === "auth_required") { cleanupMobile(); ctx.fail(e); }
      } finally {
        mobileSyncInFlight = false;
      }
    };
    document.addEventListener("visibilitychange", () => {
      if (document.visibilityState === "visible") {
        syncMobileNow();
        chatView?.checkVisibleUnread?.();
      }
    }, { signal });
    window.addEventListener("focus", () => chatView?.checkVisibleUnread?.(), { signal });
    window.addEventListener("online", () => syncMobileNow(), { signal });
    timer = setInterval(syncMobileNow, 8000);
    return;
  }
  const desktopCtrl = new AbortController();
  let desktopOfflineBanner = null;
  const cleanupDesktop = () => {
    stopTimer();
    stopDesktopVp();
    desktopCtrl.abort();
    desktopOfflineBanner?.destroy();
  };
  const stopDesktopVp = onViewportChange((nowMobile) => {
    if (nowMobile && el.isConnected) {
      cleanupDesktop();
      renderConversations(el, ctx, active ? String(active) : "", { onChatsLoaded });
    }
  });
  const ownerInboxSelector = agentInbox ? `<div class="wa-inbox-controls">
    <div class="row wa-inbox-top-row">
      <div class="row" style="align-items: center; gap: 8px;">
        <label for="wa-agent-inbox">WhatsApp inbox</label>
        <select id="wa-agent-inbox">${agentInbox.owner_inbox?.has_line ? `<option value="${esc(agentInbox.owner_inbox.code)}" ${selectedAgent === agentInbox.owner_inbox.code ? "selected" : ""}>My account line — ${agentInbox.owner_inbox.unread} unread</option>` : ""}
          <option value="" ${selectedAgent === "" ? "selected" : ""}>Unassigned / shared inbox (${agentInbox.unassigned_unread || 0} unread)</option>
          ${agentInbox.agents.map((agent) => `<option value="${esc(agent.code)}"${agent.code === selectedAgent ? " selected" : ""}>${esc(agent.name)}${agent.status === "active" ? "" : ` (${esc(agent.status)})`} — ${agent.unread} unread</option>`).join("")}</select>
      </div>
    </div>
    <span class="muted small" style="display: block; margin-top: 2px;">Choose an account to view only its WhatsApp conversations.</span>
  </div>` : "";
  el.innerHTML = `${ownerInboxSelector}<div class="card filters" id="wa-filters"></div><div id="wa-offline-host"></div><div class="chat"><div class="card convs" id="convs" role="list" aria-label="Conversations"></div><div class="card thread" id="thread"><div class="empty">Select a conversation.</div></div></div>`;
  desktopOfflineBanner = createOfflineBanner({ onOnline: () => { loadList(); if (active) loadThread(false); } });
  el.querySelector("#wa-offline-host")?.replaceWith(desktopOfflineBanner.el);
  window.addEventListener("mm:before-route-leave", cleanupDesktop, { once: true, signal: desktopCtrl.signal });
  el.addEventListener("error", (ev) => {
    const img = ev.target;
    if (img && img.tagName === "IMG" && img.dataset.avFallback != null) {
      const holder = img.closest(".av");
      const fb = img.dataset.avFallback;
      img.remove();
      if (holder && !holder.textContent) holder.textContent = fb;
    }
  }, { capture: true, signal: desktopCtrl.signal });
  const convsEl = el.querySelector("#convs"), threadEl = el.querySelector("#thread");
  const refreshAgentCounts = async () => {
    if (!agentInbox) return;
    agentInbox = await api("/whatsapp/agents");
    const nextCodes = inboxCodesFor(agentInbox);
    const serverInbox = agentInbox?.selected_inbox ?? null;
    const serverChanged = serverInbox && serverInbox !== lastServerInbox;
    lastServerInbox = serverInbox;
    if (serverChanged && (serverInbox === "shared" || nextCodes.has(serverInbox))) {
      const nextSelected = serverInbox === "shared" ? "" : serverInbox;
      if (nextSelected !== selectedAgent) {
        selectedAgent = nextSelected;
        writeStoredOwnerInbox(user, selectedAgent, { syncServer: false });
        MMMedia.configure({ scopeQuery: selectedAgent ? `agent=${encodeURIComponent(selectedAgent)}` : "" });
        active = null;
        conversationsById.clear();
        conversationPage = 0;
        conversationHasMore = false;
        listMarkup = "";
        renderedThread = null;
        renderedMessages.clear();
        decisionMarkup.clear();
        threadEl.innerHTML = '<div class="empty">Select a conversation.</div>';
        history.replaceState(null, "", "#whatsapp");
      }
    } else if (selectedAgent && !nextCodes.has(selectedAgent)) {
      selectedAgent = "";
      clearStoredOwnerInbox(user);
      MMMedia.configure({ scopeQuery: "" });
      active = null;
      conversationsById.clear();
      conversationPage = 0;
      conversationHasMore = false;
      listMarkup = "";
      renderedThread = null;
      renderedMessages.clear();
      decisionMarkup.clear();
      threadEl.innerHTML = '<div class="empty">Select a conversation.</div>';
      history.replaceState(null, "", "#whatsapp");
    }
    const select = el.querySelector("#wa-agent-inbox");
    if (!select) return;
    select.innerHTML = `${agentInbox.owner_inbox?.has_line ? `<option value="${esc(agentInbox.owner_inbox.code)}">My account line — ${agentInbox.owner_inbox.unread} unread</option>` : ""}
      <option value="">Unassigned / shared inbox (${agentInbox.unassigned_unread || 0} unread)</option>
      ${agentInbox.agents.map((agent) => `<option value="${esc(agent.code)}">${esc(agent.name)}${agent.status === "active" ? "" : ` (${esc(agent.status)})`} — ${agent.unread} unread</option>`).join("")}`;
    select.value = selectedAgent;
    select._mmSelectApi?.sync?.();
  };
  let listMarkup = "", renderedThread = null, hasOlder = false, loadingOlder = false, markingRead = false, listSequence = 0;
  const renderedMessages = new Map(), drafts = new Map(), decisionMarkup = new Map();

  const filtersBox = el.querySelector("#wa-filters");

  const filters = mountFilters(filtersBox, [
    { key: "read_state", label: "Status", type: "select", options: [["unread", "Unread"], ["read", "Read"]] },
    { key: "ai_responded", label: "AI responded", type: "bool" },
    { key: "date", label: "Last message date", type: "daterange", minKey: "date_from", maxKey: "date_to" },
    { key: "sort", label: "Order", type: "select", options: [["newest", "Newest first"], ["oldest", "Oldest first"]] }], () => {
    conversationsById.clear();
    conversationPage = 0;
    conversationHasMore = false;
    listMarkup = "";
    loadList();
  });

  const conversationsById = new Map();
  let conversationPage = 0, conversationHasMore = false, loadingMoreConversations = false;

  function conversationUrl(page) {
    const p = filters.params();
    p.set("page", String(page));
    p.set("per_page", "100");
    return scoped(`/whatsapp/conversations?${p.toString()}`);
  }

  function applyFilters(all) {
    const p = filters.params(), ai = p.get("ai_responded"), state = p.get("read_state"), from = p.get("date_from"), to = p.get("date_to");
    const cairoDay = (timestamp) => new Intl.DateTimeFormat("en-CA", { timeZone: "Africa/Cairo" }).format(timestamp);
    const rows = all.filter((c) => {
      if (state === "unread" && !c.unread) return false;
      if (state === "read" && c.unread) return false;
      if (ai === "true" && !c.ai_replied) return false;
      if (ai === "false" && c.ai_replied) return false;
      const t = c.last_message_at ? parseTimestamp(c.last_message_at) : null;
      if ((from || to) && (!t || Number.isNaN(t.getTime()))) return false;
      const day = t ? cairoDay(t) : "";
      return !(from && day < from) && !(to && day > to);
    });
    const dir = p.get("sort") === "oldest" ? 1 : -1;
    return rows.sort((a, b) => dir * (parseTimestamp(a.last_message_at || 0) - parseTimestamp(b.last_message_at || 0)));
  }

  async function loadList() {
    const sequence = ++listSequence;
    const result = await api(conversationUrl(1));
    reconcileConversationPage(conversationsById, result, filters, { reset: conversationPage <= 1 });
    conversationPage = Math.max(conversationPage, 1);
    conversationHasMore = result.has_more;
    const all = [...conversationsById.values()], conversations = applyFilters(all);
    const hasActiveFilters = [...filters.params().keys()].length > 0;
    if (sequence !== listSequence) return;
    const markup = `${conversations.length ? conversations.map((c) => {
      const lang = currentLanguage();
      const lastMsg = c.last_message;
      const prefix = lastMsg && lastMsg.direction === "out" ? (lang === "ar" ? "أنت: " : "You: ") : "";
      const bodyRaw = lastMsg ? (lastMsg.body || lastMsg.type || "") : "";
      const isSystemPreview = !lastMsg?.body || /^(?:📷 Photo|🎥 Video|🎵 Audio|Sticker|📍 Location|👤 Contact|📄 Document|🎤 Voice message|Reaction|Unsupported|\(deleted\)|text|image|video|audio|sticker|location|contacts|document|reaction)$/.test(bodyRaw) || /^Unsupported \(.+\)$/.test(bodyRaw);
      const cleanBodyRaw = isSystemPreview ? bodyRaw.replace(/^[\u{1F300}-\u{1FAFF}\u{2600}-\u{27BF}]\s*/u, "") : bodyRaw;
      const bodyDisplay = lang === "ar" && isSystemPreview ? translateText(cleanBodyRaw, "ar") : cleanBodyRaw;
      const rawBody = lastMsg ? (prefix + bodyDisplay) : "";
      const isAr = /[\u0600-\u06FF]/.test(rawBody);
      return `<button class="conv" role="listitem" data-id="${c.id}" aria-current="${c.id === active}">${avatar(c)}<span class="conv-body">
      <bdi>${esc(contactLabel(c.contact))}</bdi>${c.unread ? `<span class="count">${c.unread}</span>` : ""}${c.cross_agent_warning?.active ? `<span class="badge disabled" title="${esc(c.cross_agent_warning.message)}">${iconMarkup("alert", { className: "mm-inline-ic" })} ${esc(c.cross_agent_warning.owner_agent?.name || "Other agent")}</span>` : ""}${c.ai_replied ? `<span class="mm-ai-tag" title="${c.ai_replied === "ai" ? "The AI replied automatically" : "A reply suggested by the AI was approved by a person"}">${c.ai_replied === "ai" ? "AI" : "AI-assisted"}</span>` : ""}${c.pending_ai ? '<span class="badge active">AI suggestion</span>' : ""}<br>
      <span class="muted small conv-preview ${isAr ? "is-rtl" : "is-ltr"}" dir="${isAr ? "rtl" : "ltr"}">${esc(rawBody)}</span><br>
      <span class="muted small">${esc(fmtDate(c.last_message_at))}${lineLabel(c) ? " &middot; " + esc(lineLabel(c)) : ""}</span></span></button>`;
    }).join("")
      : `<div class="empty">${all.length || hasActiveFilters ? "No conversations match these filters." : "No conversations yet. Messages sent to your WhatsApp Business number appear here."}</div>`}
      ${conversationHasMore ? '<button class="btn wa-load-more" type="button" data-load-more>Load older conversations</button>' : ""}`;
    if (markup !== listMarkup) { convsEl.innerHTML = markup; listMarkup = markup; }
    onChatsLoaded?.({
      total: Number(result.total ?? all.length) || 0,
      visibleCount: all.length,
      hasActiveFilters,
      hasRequestedChat: Boolean(conversationParam),
    });
  }

  async function loadMoreConversations() {
    if (loadingMoreConversations || !conversationHasMore) return;
    loadingMoreConversations = true;
    const button = convsEl.querySelector("[data-load-more]");
    if (button) button.disabled = true;
    try {
      const nextPage = conversationPage + 1;
      const result = await api(conversationUrl(nextPage));
      result.conversations.forEach((conversation) => conversationsById.set(conversation.id, conversation));
      conversationPage = nextPage;
      conversationHasMore = result.has_more;
      listMarkup = "";
      await loadList();
    } catch (error) {
      toast(`Could not load older conversations: ${error.message}`);
    } finally {
      loadingMoreConversations = false;
    }
  }

  function renderThread(t) {
    const c = t.conversation;
    const assignment = user.role === "owner" && agentInbox && !c.line?.agent ? `<label class="wa-assignment">Assign to
      <select id="wa-assignment"><option value="" ${!c.assigned ? "selected" : ""}>Unassigned</option>
        ${c.assigned && !agentInbox.agents.some((agent) => agent.code === c.assigned.code && agent.status === "active") ? `<option value="${esc(c.assigned.code)}" selected disabled>${esc(c.assigned.name)} (inactive)</option>` : ""}
        ${agentInbox.agents.filter((agent) => agent.status === "active").map((agent) => `<option value="${esc(agent.code)}" ${agent.code === c.assigned?.code ? "selected" : ""}>${esc(agent.name)}</option>`).join("")}</select></label>` : "";
    decisionMarkup.delete(active);
    const hasWlData = Boolean(t.waitlist && (
      t.waitlist.budget_min != null
      || t.waitlist.budget_max != null
      || (t.waitlist.governorate || "").trim()
      || (t.waitlist.district || "").trim()
      || (t.waitlist.address || "").trim()
    ));
    threadEl.innerHTML = `<div class="head"><div class="who">${avatar(c)}<div><b>${esc(c.contact.name || "")}</b> <bdi class="muted">${esc(c.contact.phone && /^\d+$/.test(c.contact.phone) ? `+${c.contact.phone}` : c.contact.phone)}</bdi>
        ${t.lead ? `<span class="badge">${esc(t.lead.source)}</span>${t.lead.source_url ? ` ${renderLinkPill(t.lead.source_url, { compact: true })}` : ""}` : ""}
        <span class="wa-waitlist-wrap">
          <button type="button" class="wa-waitlist-btn${hasWlData ? " has-data" : ""}" id="wa-waitlist-btn" title="Quick Waitlist" aria-label="Quick Waitlist">
            ${iconMarkup("waitlist", { className: "mm-inline-ic" })} <span>Waitlist</span>
            <span class="wa-waitlist-dot" id="wa-waitlist-dot" style="${hasWlData ? "" : "display:none"}"></span>
          </button>
          <div id="wa-waitlist-popover" class="wa-waitlist-popover" style="display:none;" role="dialog" aria-label="Quick Waitlist">
            <div class="wa-wl-head">
              <b>${iconMarkup("waitlist", { className: "mm-inline-ic" })} Quick Waitlist <span class="wa-wl-status" id="wa-wl-status"></span></b>
              <button type="button" class="wa-wl-close" id="wa-wl-close" title="Close" aria-label="Close">&times;</button>
            </div>
            <div class="wa-wl-field">
              <label for="wa-wl-min">Price Range (EGP)</label>
              <div class="wa-wl-range">
                <input type="number" id="wa-wl-min" placeholder="Min" value="${t.waitlist?.budget_min != null ? esc(String(t.waitlist.budget_min)) : ""}">
                <span class="muted">-</span>
                <input type="number" id="wa-wl-max" placeholder="Max" value="${t.waitlist?.budget_max != null ? esc(String(t.waitlist.budget_max)) : ""}">
              </div>
            </div>
            <div class="wa-wl-field">
              <label for="wa-wl-gov">Governorate</label>
              <select id="wa-wl-gov"></select>
            </div>
            <div class="wa-wl-field">
              <label for="wa-wl-dist">District</label>
              <select id="wa-wl-dist" disabled></select>
            </div>
            <div class="wa-wl-hint">Auto-saves instantly. Choose a price range, governorate and district, or both.</div>
          </div>
        </span></div></div>
      <div class="row">${c.client_owner ? `<span class="badge" title="Client connected agent">Client agent: ${esc(c.client_owner.name)}</span>` : ""}${lineLabel(c) ? `<span class="badge" title="The WhatsApp line this conversation runs on">${esc(lineLabel(c))}</span>` : ""}${assignment}</div></div>
      <div class="msgs" id="msgs" role="log"><button class="btn wa-older" id="older" type="button" hidden>${esc(translateText("Load older messages", currentLanguage()))}</button></div>
      <div id="wa-cross-agent-warning"></div><div id="wa-outbound-alerts"></div><div id="pending-state"></div><div id="sug"></div><div class="composer" id="composer"></div>`;
    renderedThread = active;
    syncCrossAgentWarning(c);
    syncOutboundAlerts(c);
    syncPendingState(c);
    const msgs = threadEl.querySelector("#msgs");
    threadEl.querySelector("#older").onclick = loadOlder;
    desktopReportedReadMids.clear();
    let desktopScrollReadTimer = null;
    msgs.addEventListener("scroll", () => {
      if (msgs.scrollTop <= 80 && hasOlder && !loadingOlder && renderedMessages.size) {
        loadOlder();
      }
      clearTimeout(desktopScrollReadTimer);
      desktopScrollReadTimer = setTimeout(checkDesktopVisibleUnread, 90);
    }, { passive: true });

    // Setup Quick Waitlist
    const wlWrap = threadEl.querySelector(".wa-waitlist-wrap");
    const wlBtn = threadEl.querySelector("#wa-waitlist-btn");
    const wlPop = threadEl.querySelector("#wa-waitlist-popover");
    const wlMin = threadEl.querySelector("#wa-wl-min");
    const wlMax = threadEl.querySelector("#wa-wl-max");
    const wlGov = threadEl.querySelector("#wa-wl-gov");
    const wlDist = threadEl.querySelector("#wa-wl-dist");
    const wlStatus = threadEl.querySelector("#wa-wl-status");
    const wlDot = threadEl.querySelector("#wa-waitlist-dot");
    const wlClose = threadEl.querySelector("#wa-wl-close");

    if (wlBtn && wlPop) {
      let wlSaveTimer = null;
      let lastSaved = JSON.stringify({
        min: wlMin?.value ?? "",
        max: wlMax?.value ?? "",
        gov: t.waitlist?.governorate ?? "",
        dist: t.waitlist?.district ?? "",
      });

      const autoSaveWaitlist = async () => {
        if (!active) return;
        const currentPayload = {
          min: wlMin?.value ?? "",
          max: wlMax?.value ?? "",
          gov: wlGov?.value ?? "",
          dist: wlDist?.value ?? "",
        };
        const currentStr = JSON.stringify(currentPayload);
        if (currentStr === lastSaved) return;

        if (wlStatus) {
          wlStatus.className = "wa-wl-status saving";
          wlStatus.textContent = "Saving...";
        }

        try {
          const body = {
            budget_min: wlMin?.value ? Number(wlMin.value) : null,
            budget_max: wlMax?.value ? Number(wlMax.value) : null,
            governorate: wlGov?.value || "",
            district: wlDist?.value || "",
          };
          const res = await api(scoped(`/whatsapp/conversations/${active}/waitlist`), {
            method: "PUT",
            body,
          });
          lastSaved = currentStr;
          const hasData = Boolean(
            res.waitlist?.budget_min != null
            || res.waitlist?.budget_max != null
            || (res.waitlist?.governorate || "").trim()
            || (res.waitlist?.district || "").trim()
            || (res.waitlist?.address || "").trim(),
          );
          if (wlBtn) wlBtn.classList.toggle("has-data", hasData);
          if (wlDot) wlDot.style.display = hasData ? "" : "none";
          if (wlStatus) {
            wlStatus.className = "wa-wl-status saved";
            wlStatus.dataset.saved = "1";
            wlStatus.textContent = translateText("Saved", currentLanguage());
            setTimeout(() => {
              if (wlStatus && wlStatus.dataset.saved === "1") {
                delete wlStatus.dataset.saved;
                wlStatus.textContent = "";
              }
            }, 2500);
          }
        } catch (err) {
          if (wlStatus) {
            delete wlStatus.dataset.saved;
            wlStatus.className = "wa-wl-status";
            wlStatus.textContent = translateText("Error saving", currentLanguage());
          }
        }
      };

      const triggerAutoSave = () => {
        clearTimeout(wlSaveTimer);
        wlSaveTimer = setTimeout(autoSaveWaitlist, 400);
      };

      mountWaitlistLocationSelects({
        govEl: wlGov,
        distEl: wlDist,
        initialGovernorate: t.waitlist?.governorate || "",
        initialDistrict: t.waitlist?.district || "",
        onReady: ({ governorate, district }) => {
          lastSaved = JSON.stringify({
            min: wlMin?.value ?? "",
            max: wlMax?.value ?? "",
            gov: governorate,
            dist: district,
          });
        },
        onChange: () => {
          clearTimeout(wlSaveTimer);
          autoSaveWaitlist();
        },
      });

      wlBtn.onclick = (e) => {
        e.stopPropagation();
        const isOpen = wlPop.style.display !== "none";
        wlPop.style.display = isOpen ? "none" : "";
        if (!isOpen) {
          (wlMin?.value ? (wlMax?.value ? wlGov : wlMax) : wlMin)?.focus();
        }
      };

      wlClose.onclick = (e) => {
        e.stopPropagation();
        clearTimeout(wlSaveTimer);
        autoSaveWaitlist();
        wlPop.style.display = "none";
      };

      wlPop.onclick = (e) => e.stopPropagation();

      [wlMin, wlMax].forEach((inputEl) => {
        if (!inputEl) return;
        inputEl.addEventListener("input", triggerAutoSave);
        inputEl.addEventListener("blur", () => {
          clearTimeout(wlSaveTimer);
          autoSaveWaitlist();
        });
        inputEl.addEventListener("keydown", (e) => {
          if (e.key === "Escape") {
            clearTimeout(wlSaveTimer);
            autoSaveWaitlist();
            wlPop.style.display = "none";
          }
        });
      });

      const onDocClick = (e) => {
        if (wlWrap && !wlWrap.contains(e.target) && wlPop.style.display !== "none") {
          clearTimeout(wlSaveTimer);
          autoSaveWaitlist();
          wlPop.style.display = "none";
        }
      };
      document.addEventListener("click", onDocClick, { signal: desktopCtrl.signal });
    }
    threadEl.querySelector("#wa-assignment")?.addEventListener("change", async (event) => {
      const code = event.target.value || null;
      event.target.disabled = true;
      try {
        await api(scoped(`/whatsapp/conversations/${active}/assign`), { method: "POST", body: { account: code } });
        selectedAgent = code || "";
        lastServerInbox = selectedAgent || "shared";
        writeStoredOwnerInbox(user, selectedAgent);
        MMMedia.configure({ scopeQuery: selectedAgent ? `agent=${encodeURIComponent(selectedAgent)}` : "" });
        const inboxSelect = el.querySelector("#wa-agent-inbox");
        if (inboxSelect) {
          inboxSelect.value = selectedAgent;
          inboxSelect._mmSelectApi?.sync?.();
        }
        conversationsById.clear();
        conversationPage = 0;
        conversationHasMore = false;
        listMarkup = "";
        await loadThread(false);
        await loadList();
        toast("Conversation assignment updated.");
      } catch (error) {
        toast(error.message);
        event.target.value = c.assigned?.code || "";
      } finally {
        if (event.target.isConnected) event.target.disabled = false;
      }
    });
    const sendTemplate = threadEl.querySelector("#send-template");
    syncComposer(t.can_send, c.window_open, c.provider);
    const empty = document.createElement("div");
    empty.className = "empty wa-empty-msgs";
    empty.textContent = translateText("No messages", currentLanguage());
    msgs.append(empty);
  }

  function updateOlderButton() {
    const older = threadEl.querySelector("#older");
    if (!older) return;
    const curLang = currentLanguage();
    older.hidden = !hasOlder || !renderedMessages.size;
    older.disabled = loadingOlder;
    older.textContent = translateText(loadingOlder ? "Loading…" : "Load older messages", curLang);
  }

  let desktopUnreadConvId = null;
  let desktopUnreadCount = 0;
  let desktopUnreadAnchorMid = null;
  let desktopActiveUnreadTotal = 0;
  const desktopReportedReadMids = new Set();

  function checkDesktopVisibleUnread() {
    if (!active || renderedThread !== active || markingRead) return;
    if (document.visibilityState !== "visible" || !document.hasFocus()) return;
    const msgs = threadEl.querySelector("#msgs");
    if (!msgs || !msgs.clientHeight) return;
    const sRect = msgs.getBoundingClientRect();
    if (!sRect.height) return;
    const hasExplicitUnread = [...renderedMessages.values()].some(
      (e) => e.message?.direction === "in" && e.message?.status !== "read" && e.message?.type !== "reaction",
    );
    if (!hasExplicitUnread && !(desktopActiveUnreadTotal > 0)) return;
    const messageIds = [];
    const providerIds = [];
    for (const b of msgs.querySelectorAll(":scope > .mm-bubble.mm-in")) {
      const m = b._mmMessage;
      if (!m || m.type === "reaction") continue;
      if (hasExplicitUnread && m.status === "read") continue;
      const mid = Number(b.dataset.mid);
      if (!Number.isFinite(mid) || desktopReportedReadMids.has(mid)) continue;
      const bRect = b.getBoundingClientRect();
      if (bRect.bottom > sRect.top + 4 && bRect.top < sRect.bottom - 4) {
        messageIds.push(mid);
        if (m.provider_id) providerIds.push(String(m.provider_id));
      }
    }
    if (!messageIds.length) return;
    const convId = active;
    markingRead = true;
    messageIds.forEach((id) => {
      desktopReportedReadMids.add(id);
      const entry = renderedMessages.get(String(id));
      if (entry?.message) entry.message.status = "read";
    });
    api(scoped(`/whatsapp/conversations/${convId}/read`), {
      method: "POST",
      body: { message_ids: messageIds, provider_ids: providerIds },
    })
      .then((res) => {
        if (typeof res?.unread === "number") desktopActiveUnreadTotal = res.unread;
        return loadList();
      })
      .catch((e) => toast("Could not mark the conversation as read: " + e.message))
      .finally(() => { markingRead = false; });
  }

  function captureDesktopUnreadAnchor(conv, messages) {
    if (!conv || !conv.id) return;
    if (conv.id !== desktopUnreadConvId) {
      desktopUnreadConvId = conv.id;
      const uCnt = Math.max(0, Number(conv.unread) || 0);
      const shown = MMMedia.groupReactions(messages || []);
      let lastOutIdx = -1;
      for (let i = shown.length - 1; i >= 0; i -= 1) {
        if (shown[i].direction === "out" && shown[i].source !== "ai") {
          lastOutIdx = i;
          break;
        }
      }
      let inboundAfterLastOut = 0;
      for (let i = lastOutIdx + 1; i < shown.length; i += 1) {
        if (shown[i].direction === "in" && shown[i].type !== "reaction") inboundAfterLastOut += 1;
      }
      const effectiveUnread = lastOutIdx >= 0 ? Math.min(uCnt, inboundAfterLastOut) : uCnt;
      desktopUnreadCount = effectiveUnread;
      if (effectiveUnread > 0 && shown.length) {
        const idx = Math.max(lastOutIdx + 1, shown.length - Math.min(effectiveUnread, shown.length));
        desktopUnreadAnchorMid = shown[idx]?.id != null ? String(shown[idx].id) : null;
      } else {
        desktopUnreadAnchorMid = null;
      }
    }
  }

  function syncMessages(messages, scrollToLatest = false, opts = {}) {
    const msgs = threadEl.querySelector("#msgs");
    if (!msgs) return;
    const initialOpen = Boolean(opts.initialOpen);
    const preservePrepend = Boolean(opts.preservePrepend);
    const prevScrollHeight = Number(opts.prevScrollHeight ?? msgs.scrollHeight);
    const prevScrollTop = Number(opts.prevScrollTop ?? msgs.scrollTop);
    const beforeRect = msgs.getBoundingClientRect();
    const wasAtBottom = msgs.scrollHeight - msgs.scrollTop - msgs.clientHeight <= 100;
    const oldScrollTop = msgs.scrollTop;
    const anchor = [...msgs.querySelectorAll(".mm-bubble")].find((item) => item.getBoundingClientRect().bottom > beforeRect.top);
    const anchorOffset = anchor ? anchor.getBoundingClientRect().top - beforeRect.top : null;
    const shown = MMMedia.groupReactions(messages);
    const byProvider = new Map();
    for (const [k, entry] of renderedMessages.entries()) {
      const pid = String(entry.element?.dataset?.providerId || entry.message?.provider_id || "");
      if (pid) byProvider.set(pid, k);
    }
    let added = 0;
    let addedBottom = 0;
    const who = threadEl.querySelector(".head .who b")?.textContent || "Client";
    for (const message of shown) {
      const key = String(message.id);
      const pid = String(message.provider_id || message.meta?.evolution_key?.id || "");
      let existing = renderedMessages.get(key);
      if (!existing && pid && byProvider.has(pid)) {
        const oldKey = byProvider.get(pid);
        existing = renderedMessages.get(oldKey);
        if (existing) {
          renderedMessages.delete(oldKey);
          existing.element.dataset.mid = key;
          renderedMessages.set(key, existing);
        }
      }
      if (!existing && message.direction === "out") {
        const trimmed = String(message.body || "").trim();
        for (const [optK, cand] of renderedMessages.entries()) {
          if (String(optK).startsWith("opt-") && cand.message?.direction === "out" && String(cand.message.body || "").trim() === trimmed) {
            existing = cand;
            renderedMessages.delete(optK);
            existing.element.dataset.mid = key;
            if (pid) existing.element.dataset.providerId = pid;
            renderedMessages.set(key, existing);
            break;
          }
        }
      }
      if (existing) {
        existing.message = message;
        MMMedia.update(existing.element, message);
        continue;
      }
      const element = MMMedia.render(message, { contactName: who, onForward: openForwardDialog });
      renderedMessages.set(key, { message, element });
      const msgNum = Number(message.id);
      const next = [...msgs.querySelectorAll(".mm-bubble")].find((item) => {
        const im = Number(item.dataset.mid);
        return Number.isFinite(im) && Number.isFinite(msgNum) && im > msgNum;
      });
      if (!initialOpen && !preservePrepend && !next) {
        element.classList.add("mm-bubble-enter");
        setTimeout(() => element.classList.remove("mm-bubble-enter"), 220);
        addedBottom++;
      }
      msgs.insertBefore(element, next || null);
      added++;
    }
    MMMedia.decorateThreadDom(msgs, {
      scrollContainer: msgs,
      unreadCount: desktopUnreadCount,
      unreadAnchorMid: desktopUnreadAnchorMid,
    });
    const empty = msgs.querySelector(".wa-empty-msgs");
    if (renderedMessages.size) empty?.remove();
    else if (!empty) {
      const placeholder = document.createElement("div");
      placeholder.className = "empty wa-empty-msgs";
      placeholder.textContent = translateText("No messages", currentLanguage());
      msgs.append(placeholder);
    }
    if (initialOpen) {
      if (desktopUnreadCount > 0) {
        const unreadEl = msgs.querySelector(".wa-unread-divider")
          || (desktopUnreadAnchorMid ? msgs.querySelector(`.mm-bubble[data-mid="${CSS.escape(String(desktopUnreadAnchorMid))}"]`) : null);
        msgs.scrollTop = unreadEl ? Math.max(0, unreadEl.offsetTop - Math.round(msgs.clientHeight * 0.25)) : msgs.scrollHeight;
      } else {
        msgs.scrollTop = msgs.scrollHeight;
      }
    } else if (preservePrepend) {
      const delta = msgs.scrollHeight - prevScrollHeight;
      msgs.scrollTop = prevScrollTop + Math.max(0, delta);
    } else if (scrollToLatest || (wasAtBottom && addedBottom > 0)) {
      msgs.scrollTop = msgs.scrollHeight;
    } else if (anchor && anchor.isConnected) {
      msgs.scrollTop = oldScrollTop + anchor.getBoundingClientRect().top - beforeRect.top - anchorOffset;
    } else {
      msgs.scrollTop = oldScrollTop;
    }
    setTimeout(checkDesktopVisibleUnread, 60);
  }

  let lastDesktopAnomalyKey = "";

  function openDesktopAnomalyPopup(c) {
    const anom = c?.anomaly_warning;
    if (!anom?.active) return;
    const key = `${c.id}:${anom.detected_at || anom.reason_code || "active"}`;
    if (lastDesktopAnomalyKey === key) return;
    lastDesktopAnomalyKey = key;

    const dialog = document.createElement("dialog");
    dialog.className = "wa-anomaly-dialog";
    const digits = String(c?.contact?.phone || "").replace(/\D/g, "");
    const msgText = anom.popup_message || "Unusual behavior detected in this chat. Please continue this conversation directly in WhatsApp.";
    const reasonText = anom.reason_code ? `${anom.reason_code}${anom.detail ? " — " + anom.detail : ""}` : (anom.detail || "");
    dialog.innerHTML = `<h2>Unusual Behavior Detected</h2>
      <p>${esc(msgText)}</p>
      ${reasonText ? `<p class="muted small">Reason: ${esc(reasonText)}</p>` : ""}
      <div class="row">
        ${digits ? `<a class="btn primary" href="https://wa.me/${esc(digits)}" target="_blank" rel="noopener noreferrer">Open WhatsApp</a>` : ""}
        <button class="btn" type="button" data-resume>Resume Sending</button>
        <button class="btn" type="button" data-dismiss>Close</button>
      </div>`;
    document.body.append(dialog);
    dialog.addEventListener("close", () => dialog.remove(), { once: true });
    dialog.querySelector("[data-dismiss]").onclick = () => dialog.close();
    dialog.querySelector("[data-resume]").onclick = async (ev) => {
      const btn = ev.currentTarget;
      btn.disabled = true;
      try {
        await api(scoped(`/whatsapp/conversations/${c.id}/resume-sending`), { method: "POST", body: { requeue_blocked: false } });
        toast("Sending resumed for this conversation.");
        dialog.close();
        await loadThread();
        await loadList();
      } catch (err) {
        toast(err.message);
        btn.disabled = false;
      }
    };
    if (typeof dialog.showModal === "function") dialog.showModal();
  }

  function syncOutboundAlerts(c) {
    const box = threadEl.querySelector("#wa-outbound-alerts");
    if (!box) return;
    const chunks = [];
    if (c?.reconnect_required) {
      const sess = c.session_status?.session || "";
      chunks.push(`<div class="wa-pending-banner error" role="alert">${iconMarkup("wifiOff", { className: "mm-inline-ic" })}<div><b>Reconnect WhatsApp</b> <span class="small">Session is paused or disconnected (${esc(c.session_status?.last_error_code || "disconnected")}).</span></div><button class="btn" type="button" data-reconnect-session="${esc(sess)}">Check &amp; Resume</button></div>`);
    }
    if (c?.anomaly_warning?.active) {
      const anom = c.anomaly_warning;
      const digits = String(c?.contact?.phone || "").replace(/\D/g, "");
      chunks.push(`<div class="wa-pending-banner warning" role="alert">${iconMarkup("alert", { className: "mm-inline-ic" })}<div><b>Outbound Paused</b> <span class="small">${esc(anom.popup_message || "Unusual behavior detected in this chat. Please continue this conversation directly in WhatsApp.")}</span></div>${digits ? `<a class="btn" href="https://wa.me/${esc(digits)}" target="_blank" rel="noopener noreferrer">Open WhatsApp</a>` : ""}<button class="btn" type="button" data-resume-conv="${c.id}">Resume Sending</button></div>`);
    }
    box.innerHTML = chunks.join("");
    const recBtn = box.querySelector("[data-reconnect-session]");
    if (recBtn) {
      recBtn.onclick = async () => {
        const sess = recBtn.dataset.reconnectSession;
        if (!sess) { window.location.hash = "#settings"; return; }
        recBtn.disabled = true;
        try {
          await api(`/whatsapp/sessions/${encodeURIComponent(sess)}/resume`, { method: "POST", body: {} });
          toast("WhatsApp session reconnected.");
          await loadThread();
        } catch (err) {
          toast(err.message || "Reconnect WhatsApp in Settings first.");
          recBtn.disabled = false;
        }
      };
    }
    const resBtn = box.querySelector("[data-resume-conv]");
    if (resBtn) {
      resBtn.onclick = async () => {
        resBtn.disabled = true;
        try {
          await api(scoped(`/whatsapp/conversations/${c.id}/resume-sending`), { method: "POST", body: { requeue_blocked: false } });
          toast("Sending resumed for this conversation.");
          await loadThread();
          await loadList();
        } catch (err) {
          toast(err.message);
          resBtn.disabled = false;
        }
      };
    }
    if (c?.anomaly_warning?.active) openDesktopAnomalyPopup(c);
  }

  function syncCrossAgentWarning(c) {
    const box = threadEl.querySelector("#wa-cross-agent-warning");
    if (!box) return;
    if (c?.cross_agent_warning?.active) {
      const cleanMsg = String(c.cross_agent_warning.message || "").replace(/^⚠️\s*/u, "");
      box.innerHTML = `<div class="wa-pending-banner warning" role="alert">${iconMarkup("alert", { className: "mm-inline-ic" })}<div><b>Client Assigned to Another Agent</b> <span class="small">${esc(cleanMsg)}</span></div></div>`;
    } else {
      box.innerHTML = "";
    }
  }

  function syncPendingState(c) {
    const box = threadEl.querySelector("#pending-state");
    if (!box) return;
    const isDevOrOwner = user.role === "owner" || user.role === "developer";
    if (c?.ai_pending_state?.active) {
      const rem = c.ai_pending_state.estimated_remaining_seconds || 8;
      box.innerHTML = `<div class="wa-pending-banner info">${iconMarkup("clock", { className: "mm-inline-ic" })} <b>Pending... Please wait</b> <span class="muted">(Estimated time: ${rem} seconds)</span></div>`;
    } else if (c?.ai_pending_state?.status === "failed") {
      box.innerHTML = `<div class="wa-pending-banner error">${iconMarkup("alert", { className: "mm-inline-ic" })} <b>AI processing failed</b>${isDevOrOwner ? `<span class="small">: ${esc(c.ai_pending_state.error || "")}</span>` : ""}</div>`;
    } else {
      box.innerHTML = "";
    }
  }

  function syncComposer(canSend, windowOpen, provider = "official") {
    const composer = threadEl.querySelector("#composer");
    if (!composer) return;
    const isEvolution = provider === "evolution";
    const allowTextComposer = Boolean(windowOpen) || isEvolution;
    const state = `${canSend}:${allowTextComposer}:${isEvolution}`;
    if (composer.dataset.state === state) return;
    const oldText = composer.querySelector("textarea.compose")?.value;
    if (oldText != null && active) drafts.set(active, oldText);
    composer.dataset.state = state;
    if (!canSend) {
      composer.className = "composer muted small";
      composer.textContent = "You can read this conversation but not reply to it.";
      return;
    }
    composer.className = "composer";
    const hasPending = !!(threadEl.querySelector("#sug .suggest") && threadEl.querySelector("#sug textarea"));
    if (hasPending) composer.style.display = "none";
    if (allowTextComposer) {
      composer.innerHTML = `<textarea class="compose" rows="2" placeholder="Write a message" aria-label="Message"></textarea><button class="btn primary" id="send">Send</button>`;
      const field = composer.querySelector("textarea.compose");
      field.value = drafts.get(active) || oldText || "";
      field.addEventListener("input", () => drafts.set(active, field.value));
      field.addEventListener("keydown", (e) => {
        if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); composer.querySelector("#send").click(); }
      });
      composer.querySelector("#send").onclick = async () => {
        const text = field.value.trim();
        const convAtSend = active;
        if (!text || !convAtSend) return;
        field.value = "";
        drafts.set(convAtSend, "");
        const button = composer.querySelector("#send");
        button.disabled = true;

        const optId = `opt-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`;
        const optMsg = {
          id: optId,
          provider_id: null,
          direction: "out",
          type: "text",
          body: text,
          status: "pending",
          timestamp: new Date().toISOString(),
          _optimistic: "sending",
          meta: {},
        };
        const msgsEl = threadEl.querySelector("#msgs");
        const who = threadEl.querySelector(".head .who b")?.textContent || "Client";
        let optEl = null;
        if (msgsEl) {
          msgsEl.querySelector(".wa-empty-msgs")?.remove();
          optEl = MMMedia.render(optMsg, { contactName: who, onForward: openForwardDialog });
          optEl.classList.add("mm-bubble-enter");
          setTimeout(() => optEl?.classList.remove("mm-bubble-enter"), 220);
          renderedMessages.set(optId, { message: optMsg, element: optEl });
          msgsEl.append(optEl);
          MMMedia.decorateThreadDom(msgsEl, {
            scrollContainer: msgsEl,
            unreadCount: desktopUnreadCount,
            unreadAnchorMid: desktopUnreadAnchorMid,
          });
          msgsEl.scrollTop = msgsEl.scrollHeight;
        }

        try {
          const res = await api(scoped(`/whatsapp/conversations/${convAtSend}/messages`), { method: "POST", body: { text } });
          if (res?.message && optEl?.isConnected && renderedMessages.has(optId) && active === convAtSend) {
            const realKey = String(res.message.id);
            renderedMessages.delete(optId);
            optEl.dataset.mid = realKey;
            optEl.dataset.providerId = res.message.provider_id || "";
            renderedMessages.set(realKey, { message: res.message, element: optEl });
            MMMedia.update(optEl, res.message);
          }
          if (active === convAtSend) await loadThread(false);
          await loadList();
        } catch (e) {
          toast(e.message);
          if (e.status === 409) {
            renderedMessages.delete(optId);
            optEl?.remove();
            if (active === convAtSend) loadThread().catch(() => {});
          } else if (optEl?.isConnected && renderedMessages.has(optId)) {
            const failedMsg = { ...optMsg, status: "failed", error: e.message || "Failed" };
            renderedMessages.get(optId).message = failedMsg;
            MMMedia.update(optEl, failedMsg);
          }
          if (!field.value) { field.value = text; drafts.set(convAtSend, text); }
        } finally { if (button.isConnected) button.disabled = false; }
      };
    } else {
      composer.innerHTML = `<span class="muted small">The 24-hour reply window is closed.</span>
        <input id="tname" placeholder="approved_template_name" aria-label="Template name"><input id="tlang" value="en_US" size="6" aria-label="Language">
        <textarea id="tcomponents" rows="2" placeholder='[{"type":"body","parameters":[{"type":"text","text":"Name"}]}]' aria-label="Template components as JSON"></textarea>
        <button class="btn primary" id="sendt">Send template</button>`;
      composer.querySelector("#sendt").onclick = async () => {
        const button = composer.querySelector("#sendt");
        button.disabled = true;
        try {
          let components;
          try { components = JSON.parse(composer.querySelector("#tcomponents").value || "[]"); }
          catch { throw new Error("Template components must be valid JSON."); }
          const template = { name: composer.querySelector("#tname").value.trim(), language: composer.querySelector("#tlang").value.trim() };
          if (components.length) template.components = components;
          await api(scoped(`/whatsapp/conversations/${active}/messages`), { method: "POST", body: {
            template,
          } });
          await loadThread(true);
          await loadList();
        } catch (e) { toast(e.message); }
        finally { if (button.isConnected) button.disabled = false; }
      };
    }
  }

  async function loadOlder() {
    if (!active || loadingOlder || !hasOlder) return;
    const numericIds = [...renderedMessages.keys()].map(Number).filter((n) => Number.isFinite(n) && n > 0);
    const oldest = numericIds.sort((a, b) => a - b)[0];
    if (!oldest) return;
    const conversationId = active, msgs = threadEl.querySelector("#msgs");
    loadingOlder = true;
    updateOlderButton();
    try {
      const page = await api(scoped(`/whatsapp/conversations/${conversationId}?before=${oldest}`));
      if (active !== conversationId) return;
      hasOlder = Boolean(page.has_older) && Boolean((page.messages || []).length);
      const prevScrollHeight = msgs ? msgs.scrollHeight : 0;
      const prevScrollTop = msgs ? msgs.scrollTop : 0;
      syncMessages(page.messages, false, { preservePrepend: true, prevScrollHeight, prevScrollTop });
    } catch (e) { toast(e.message); }
    finally { loadingOlder = false; updateOlderButton(); }
  }

  function syncDecisions(decisions) {
    const host = threadEl.querySelector("#sug"), signature = JSON.stringify(decisions);
    const composer = threadEl.querySelector("#composer");
    if (decisionMarkup.get(active) === signature) return;
    decisionMarkup.set(active, signature);
    host.replaceChildren();
    const hasPendingDecision = (decisions || []).some((d) => d.status === "pending" && d.suggested_reply);
    if (composer) {
      composer.style.display = hasPendingDecision ? "none" : "";
    }
    decisions.forEach((decision) => host.append(decisionCard(decision, user, {
      ownerAgentCode: selectedAgent, onDone: () => {
        if (composer) composer.style.display = "";
        loadThread();
        loadList();
      },
    })));
  }

  async function openForwardDialog(message) {
    if (!["text", "button", "interactive"].includes(message.type) || !message.body.trim()) {
      toast("Only text messages can be forwarded.");
      return;
    }
    try {
      const conversations = (await api(scoped("/whatsapp/conversations"))).conversations
        .filter((c) => c.id !== active && c.can_send && (c.window_open || c.provider === "evolution"));
      if (!conversations.length) { toast("No other conversation is currently available for sending a text message."); return; }
      const isEvolution = conversations.some((c) => c.provider === "evolution");
      const dialog = document.createElement("dialog");
      dialog.className = "wa-forward-dialog";
      dialog.innerHTML = `<h2>Forward message manually</h2>
        <p class="muted small">${isEvolution ? "WhatsApp does not provide native forwarding from this view." : "WhatsApp Cloud API does not provide native forwarding here."} This will resend the original text and mark it as manually forwarded.</p>
        <label class="field">Destination conversation<select id="forward-destination" required>${conversations.map((c) =>
          `<option value="${c.id}">${esc(contactLabel(c.contact))}${lineLabel(c) ? " · " + esc(lineLabel(c)) : ""}</option>`).join("")}</select></label>
        <div class="wa-forward-preview" dir="auto"></div>
        <div class="row"><button class="btn" type="button" data-cancel>Cancel</button><button class="btn primary" type="button" data-forward>Resend manually</button></div>`;
      dialog.querySelector(".wa-forward-preview").textContent = message.body.length > 700 ? message.body.slice(0, 700) + "\u2026" : message.body;
      document.body.append(dialog);
      dialog.addEventListener("close", () => dialog.remove(), { once: true });
      dialog.querySelector("[data-cancel]").onclick = () => dialog.close();
      dialog.querySelector("[data-forward]").onclick = async (event) => {
        const button = event.currentTarget, destination = dialog.querySelector("#forward-destination").value;
        button.disabled = true;
        try {
          await api(scoped(`/whatsapp/conversations/${destination}/messages/${message.id}/forward`), { method: "POST", body: {} });
          toast("Message resent manually. It is not a native WhatsApp forward.");
          dialog.close();
          await loadList();
        } catch (e) { toast(e.message); button.disabled = false; }
      };
      dialog.showModal();
    } catch (e) { toast(e.message); }
  }

  async function loadThread(scrollToLatest = false) {
    if (!active) return;
    const requestedConversation = active;
    let t, dec;
    try { [t, dec] = await Promise.all([api(scoped(`/whatsapp/conversations/${active}`)), api(scoped("/ai/decisions?status=pending")).catch(() => ({ decisions: [] }))]); }
    catch (e) {  // deleted or no longer visible: fall back to the list
      if (active !== requestedConversation) return;
      if (e.status !== 404) throw e;
      active = null; remember(null); history.replaceState(null, "", "#whatsapp");
      renderedThread = null; renderedMessages.clear(); decisionMarkup.clear();
      threadEl.innerHTML = '<div class="empty">Select a conversation.</div>'; return loadList();
    }
    if (active !== requestedConversation) return;
    const c = t.conversation, mine = dec.decisions.filter((d) => d.conversation_id === active);
    captureDesktopUnreadAnchor(c, t.messages);
    desktopActiveUnreadTotal = Math.max(0, Number(c.unread) || 0);
    if (renderedThread !== active) {
      renderedMessages.clear();
      renderThread(t);
      hasOlder = t.has_older;
      syncMessages(t.messages, false, { initialOpen: true });
    } else {
      const returnedOldest = Number(t.messages[0]?.id);
      const numericKeys = [...renderedMessages.keys()].map(Number).filter((n) => Number.isFinite(n) && n > 0);
      const loadedOldest = numericKeys.length ? Math.min(...numericKeys) : Infinity;
      if (!Number.isFinite(loadedOldest) || loadedOldest >= returnedOldest) hasOlder = t.has_older;
      syncComposer(t.can_send, c.window_open, c.provider);
      syncMessages(t.messages, scrollToLatest);
      syncCrossAgentWarning(c);
      syncOutboundAlerts(c);
      syncPendingState(c);
    }
    updateOlderButton();
    syncDecisions(mine);
    checkDesktopVisibleUnread();
  }

  convsEl.onclick = (e) => {
    if (e.target.closest("[data-load-more]")) { loadMoreConversations(); return; }
    const b = e.target.closest("[data-id]"); if (!b) return;
    const next = Number(b.dataset.id);
    if (active === next) return;
    if (active && active !== next) {
      const text = threadEl.querySelector("textarea.compose")?.value;
      if (text != null) drafts.set(active, text);
    }
    active = next;
    renderedThread = null; renderedMessages.clear();
    history.replaceState(null, "", "#whatsapp/" + active); remember(active); loadList(); loadThread(true).catch((er) => ctx.fail(er));
  };
  el.querySelector("#wa-agent-inbox")?.addEventListener("change", (event) => {
    selectedAgent = event.target.value;
    lastServerInbox = selectedAgent || "shared";
    writeStoredOwnerInbox(user, selectedAgent);
    MMMedia.configure({ scopeQuery: selectedAgent ? `agent=${encodeURIComponent(selectedAgent)}` : "" });
    active = null;
    conversationsById.clear();
    conversationPage = 0;
    conversationHasMore = false;
    listMarkup = "";
    renderedThread = null;
    renderedMessages.clear();
    decisionMarkup.clear();
    threadEl.innerHTML = '<div class="empty">Select a conversation.</div>';
    history.replaceState(null, "", "#whatsapp");
    loadList().catch((error) => ctx.fail(error));
  });
  await loadList();
  if (active) {
    if (!conversationsById.has(active)) {
      const match = [...conversationsById.values()].find(
        (c) => c.contact && (String(c.contact.phone) === String(conversationParam) ||
               String(c.contact.phone).replace(/\D/g, "").endsWith(String(conversationParam).replace(/\D/g, "")))
      );
      if (match) {
        active = match.id;
        history.replaceState(null, "", "#whatsapp/" + active);
      }
    }
    await loadThread(true);
  }
  let desktopSyncInFlight = false;
  const syncDesktopNow = async () => {
    if (!el.isConnected) { cleanupDesktop(); return; }
    if (desktopSyncInFlight) return;
    desktopSyncInFlight = true;
    try {
      await refreshAgentCounts();
      await loadList();
      if (active && !mediaBusy(threadEl)) await loadThread(false);
    } catch (e) {
      if (e.status === 401 || e.code === "auth_required") { cleanupDesktop(); ctx.fail(e); }
      else { console.error("Could not refresh WhatsApp; polling will retry.", e); }
    } finally {
      desktopSyncInFlight = false;
    }
  };
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") {
      syncDesktopNow();
      checkDesktopVisibleUnread();
    }
  }, { signal: desktopCtrl.signal });
  window.addEventListener("focus", checkDesktopVisibleUnread, { signal: desktopCtrl.signal });
  window.addEventListener("online", () => syncDesktopNow(), { signal: desktopCtrl.signal });
  timer = setInterval(syncDesktopNow, 8000);
}

async function renderAITab(el, ctx) {
  stopTimer();
  el?.classList?.add("wa-ai-body");
  const user = ctx.state.user;
  let showKeyForm = false;
  let queueAgentCode = sessionStorage.getItem("ai-owner-queue-agent") || "";

  async function draw() {
    const st = await api("/ai/status");
    const needKey = !st.key_set;
    let pending = [], runs = null;
    if (st.key_set) {
      const params = new URLSearchParams({ status: "pending" });
      if (user.role === "owner" && queueAgentCode && st.inbox_accounts.some((account) => account.code === queueAgentCode)) {
        params.set("agent", queueAgentCode);
      } else if (user.role === "owner") queueAgentCode = "";
      pending = (await api(`/ai/decisions?${params}`)).decisions;
    }
    if (user.role === "owner") runs = await api("/ai/runs");
    const modeRadios = (name, value, extra = "") => `<label class="check"><input type="radio" name="${name}" value="auto" ${value === "auto" ? "checked" : ""} ${extra}> <span><b>Automatic response</b> &mdash; the AI sends its reply as soon as every safety check passes.</span></label>
      <label class="check"><input type="radio" name="${name}" value="approval" ${value === "approval" ? "checked" : ""} ${extra}> <span><b>Approval only</b> &mdash; nothing is sent until you click Approve.</span></label>`;
    el.innerHTML = `
      ${needKey || showKeyForm ? `<div class="card keyprompt"><h2>${needKey ? "Enter your Gemini API key" : "Replace the Gemini API key"}</h2>
        <p class="muted">${st.can_set_key ? "AI replies need a Gemini API key. It is stored encrypted and is never shown again." : "The owner needs to add the Gemini API key before AI replies can work."}</p>
        ${st.can_set_key ? `<form id="keyform" novalidate class="form-narrow">${input("api_key", "Gemini API key", "", { type: "password" })}${input("model", "Model name (optional for now)", st.model, { hint: "The exact model can be chosen later." })}
          <button class="btn primary">Save key</button>${!needKey ? ' <button class="btn" type="button" id="cancelkey">Cancel</button>' : ""}</form>` : ""}</div>`
        : `<div class="card"><div class="row"><h2>Gemini API key</h2><span class="badge active">${st.key_in_app ? "Saved (encrypted)" : "Set on the server"}</span></div>
          <p class="muted small">Model: <span class="code">${esc(st.model || "not chosen yet")}</span></p>
          ${st.can_set_key ? '<div class="row"><button class="btn" id="checkkey">Check key</button><button class="btn" id="replacekey">Replace key</button>' + (st.key_in_app ? '<button class="btn danger" id="removekey">Remove key</button>' : "") + "</div>" : ""}</div>`}
      <div class="card"><h2>How AI Works</h2>${renderDescriptionBox(st.how_it_works, { threshold: 260, lines: 5, muted: true })}</div>
      ${st.key_set ? `<div class="card"><h2>AI replies</h2>
        <label class="check"><input type="checkbox" id="enabled" ${st.enabled ? "checked" : ""} ${user.role === "owner" ? "" : "disabled"}> <span>AI processing is on</span></label>
        <h3 class="section-title">Response mode</h3>
        ${user.role === "owner" ? `<p class="small muted">Default for everyone:</p><div id="gmode">${modeRadios("gmode", st.global_mode)}</div>
          ${st.agents.length ? `<h3 class="section-title">Per agent</h3><ul class="list">${st.agents.map((a) => `<li><span>${esc(a.name)} <span class="code muted">${esc(a.code)}</span></span><select data-agent="${esc(a.code)}" aria-label="Mode for ${esc(a.name)}"><option value="">Use the default</option><option value="auto" ${a.mode === "auto" ? "selected" : ""}>Automatic response</option><option value="approval" ${a.mode === "approval" ? "selected" : ""}>Approval only</option></select></li>`).join("")}</ul>` : ""}`
          : st.can_set_mode ? `<div id="mymode">${modeRadios("mymode", st.my_mode)}</div>` : `<p>Your conversations use <b>${st.my_mode === "auto" ? "Automatic response" : "Approval only"}</b>. The owner chooses this.</p>`}</div>
        <div class="card"><div class="page-head"><h2>Waiting for you</h2>${user.role === "owner" ? `<label class="field">Inbox<select id="ai-queue-agent"><option value="" ${!queueAgentCode ? "selected" : ""}>Shared / unassigned</option>${st.inbox_accounts.map((account) => `<option value="${esc(account.code)}" ${account.code === queueAgentCode ? "selected" : ""}>${esc(account.name)}${account.status === "active" ? "" : ` (${esc(account.status)})`}</option>`).join("")}</select></label>` : ""}</div><div id="pending">${pending.length ? "" : '<div class="empty">Nothing is waiting. Suggested replies appear here when the AI needs your approval or your help.</div>'}</div></div>` : ""}
      ${runs ? `<div class="card"><h2>Recent AI processing</h2>
        <p class="small muted">Traffic: ${runs.traffic.clients_in_window} client${runs.traffic.clients_in_window === 1 ? "" : "s"} in the last ${runs.traffic.window_seconds}s (limit ${runs.traffic.max_clients})${runs.traffic.high_traffic ? ' <span class="badge disabled">high traffic: new clients wait their turn</span>' : ""} &middot; waiting ${runs.traffic.waiting}, retrying ${runs.traffic.retrying}</p>
        ${runs.last_error ? `<div class="banner">Last provider problem: ${esc(runs.last_error.kind)} &mdash; ${esc(runs.last_error.message)}</div>` : ""}
        <div id="ai-runs-table-host"></div></div>` : ""}`;

    const runsHost = el.querySelector("#ai-runs-table-host");
    if (runsHost && runs) {
      const runCols = [
        { key: "id", label: "Run", priority: 1, primary: true, compact: true, render: (x) => `#${x.id}` },
        {
          key: "status",
          label: "Status",
          priority: 2,
          mobileBadge: true,
          compact: true,
          render: (x) => ({
            badge: x.status,
            variant: x.status === "done" || x.status === "completed" ? "success" : x.status === "failed" ? "danger" : "default",
            text: x.status || "",
          }),
        },
        {
          key: "detail",
          label: "Detail",
          priority: 2,
          render: (x) => [x.error_kind, x.error].filter(Boolean).join(" ") || "—",
        },
        { key: "attempts", label: "Tries", priority: 3, numeric: true, render: (x) => String(x.attempts ?? 0) },
      ];
      const runState = createDataTableState({ columns: runCols, rowKey: (x) => String(x.id), staticRows: runs.runs || [], pageSize: 50 });
      const runDt = createDataTable({
        state: runState,
        columns: runCols,
        rowKey: (x) => String(x.id),
        ariaLabel: "Recent AI processing",
        searchable: false,
        columnToggle: false,
        paginationMode: "none",
        embedded: true,
        emptyMessage: "Nothing processed yet.",
      });
      runsHost.replaceChildren(runDt.el);
    }

    el.querySelector("#keyform")?.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      try { await api("/ai/key", { method: "PUT", body: { api_key: ev.target.api_key.value, model: ev.target.model.value.trim() } }); showKeyForm = false; toast("API key saved."); draw(); }
      catch (e) { showFieldErrors(ev.target, e); }
    });
    el.querySelector("#cancelkey")?.addEventListener("click", () => { showKeyForm = false; draw(); });
    el.querySelector("#replacekey")?.addEventListener("click", () => { showKeyForm = true; draw(); });
    el.querySelector("#checkkey")?.addEventListener("click", async () => { try { await api("/ai/key/check", { method: "POST", body: {} }); toast("Google accepted the key."); } catch (e) { toast(e.message); } });
    el.querySelector("#removekey")?.addEventListener("click", async () => { if (!await confirmDialog("Remove the saved API key? AI replies will stop until you add one.", "Remove key")) return; try { await api("/ai/key", { method: "DELETE", body: {} }); draw(); } catch (e) { toast(e.message); } });
    el.querySelector("#enabled")?.addEventListener("change", async (e) => { try { await api("/settings", { method: "PATCH", body: { ai_enabled: e.target.checked } }); toast(e.target.checked ? "AI is on." : "AI is off."); } catch (er) { toast(er.message); e.target.checked = !e.target.checked; } });
    const setMode = async (body) => { try { await api("/ai/mode", { method: "PUT", body }); toast("Mode saved."); } catch (e) { toast(e.message); draw(); } };
    el.querySelectorAll('#gmode input').forEach((r) => (r.onchange = () => setMode({ mode: r.value })));
    el.querySelectorAll('#mymode input').forEach((r) => (r.onchange = () => setMode({ mode: r.value })));
    el.querySelectorAll("[data-agent]").forEach((sel) => (sel.onchange = () => setMode({ account: sel.dataset.agent, mode: sel.value || null })));
    const box = el.querySelector("#pending");
    el.querySelector("#ai-queue-agent")?.addEventListener("change", (event) => {
      queueAgentCode = event.target.value;
      sessionStorage.setItem("ai-owner-queue-agent", queueAgentCode);
      draw();
    });
    if (box) pending.forEach((d) => box.append(decisionCard(d, user, {
      link: true, onDone: draw, ownerAgentCode: user.role === "owner" ? queueAgentCode : "",
    })));
  }
  await draw();
}
