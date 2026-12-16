/**
 * ChatView (View B - Detail) for Mobile WhatsApp Master-Detail.
 * Dynamically imported on client selection so main inbox stays light.
 * Slides in via translateX(100% -> 0) over kept-mounted ClientList, supports popstate
 * Back navigation, sticky PageHeader (variant b), auto-growing Input + send IconButton
 * shown only with text, optimistic sends with offline queue + tap-to-retry, Jump to latest,
 * Quick Waitlist / Assign BottomSheets, and WhatsApp wa.me FAB in thumb zone.
 */
import { createPageHeader } from "./PageHeader.js";
import { createIconButton, createButton } from "./Button.js";
import { createTextarea } from "./Input.js";
import { createMessageBubble, groupFlags } from "./MessageBubble.js?v=unslop-2";
import { createOfflineBanner } from "./OfflineBanner.js";
import { createBottomSheet } from "./BottomSheet.js";
import { createListRow } from "./ListRow.js";
import { createSkeletonList } from "./Skeleton.js";
import { createErrorState } from "./ErrorState.js";
import { createEmptyState } from "./EmptyState.js";
import { createIcon } from "./icons.js";
import { mountWaitlistLocationSelects } from "../filters.js";
import { currentLanguage, translateText } from "../i18n.js";

export function parseWaDigits(phone) {
  const digits = String(phone || "").replace(/\D/g, "");
  // Strictly require valid country-coded digits (E.164: 8-15 digits, never leading 0 local)
  if (!digits || digits.length < 8 || digits.length > 15 || digits.startsWith("0")) {
    return "";
  }
  return digits;
}

export function createChatView({
  onBack = null,
  onSendText = null,
  onSendTemplate = null,
  onLoadOlder = null,
  onVisibleUnread = null,
  onForwardMessage = null,
  onAssignAgent = null,
  onSaveWaitlist = null,
  onResumeSending = null,
  onReconnectSession = null,
  onRetryLoad = null,
  renderRichBubble = null,
  renderDecisionCard = null,
} = {}) {
  const lang = currentLanguage();
  const root = document.createElement("section");
  root.className = "m-chat-view";
  root.setAttribute("aria-label", translateText("Conversation", lang));

  let activeDetail = null;
  let currentDraft = "";
  let cachedMessages = [];
  let optimisticQueue = [];
  let hasOlderMsgs = false;
  let loadingOlderMsgs = false;
  let currentDecisions = [];
  const renderedNodes = new Map();
  let openedConvId = null;
  let scrollReadTimer = null;
  const reportedReadMids = new Set();

  const header = createPageHeader({
    variant: "detail",
    title: "",
    subtitle: "",
    onBackClick: () => onBack?.(),
    onMoreClick: () => openOverflowSheet(),
    backButtonId: "m-chat-back",
    moreButtonId: "m-chat-more",
  });

  const waitlistBtn = createIconButton({
    icon: "waitlist",
    ariaLabel: translateText("Quick Waitlist", lang),
    className: "m-waitlist-btn",
    onClick: () => openWaitlistSheet(),
  });
  waitlistBtn.id = "m-chat-waitlist-btn";
  const waitlistDot = document.createElement("span");
  waitlistDot.className = "wa-waitlist-dot";
  waitlistDot.hidden = true;
  waitlistBtn.appendChild(waitlistDot);
  waitlistBtn.hidden = !onSaveWaitlist;
  header.el.insertBefore(waitlistBtn, header.moreBtn);

  const metaStrip = document.createElement("div");
  metaStrip.className = "m-chat-meta-strip";
  metaStrip.hidden = true;

  const offlineBanner = createOfflineBanner({
    onOnline: () => flushOfflineQueue(),
  });

  const bannersHost = document.createElement("div");
  bannersHost.className = "m-chat-banners";

  const msgsScroll = document.createElement("div");
  msgsScroll.className = "m-chat-messages";
  msgsScroll.setAttribute("role", "log");
  msgsScroll.setAttribute("aria-live", "polite");

  const olderBtn = createButton({
    label: translateText("Load older messages", lang),
    variant: "ghost",
    size: "sm",
    className: "m-chat-older-btn",
    onClick: () => onLoadOlder?.(),
  });
  olderBtn.hidden = true;

  const msgList = document.createElement("div");
  msgList.className = "m-chat-msg-list";
  const decisionsHost = document.createElement("div");
  decisionsHost.id = "m-chat-sug";
  decisionsHost.className = "m-chat-decisions";
  msgsScroll.append(olderBtn, msgList, decisionsHost);

  const jumpBtn = document.createElement("button");
  jumpBtn.type = "button";
  jumpBtn.className = "m-jump-latest";
  jumpBtn.hidden = true;
  jumpBtn.setAttribute("aria-label", translateText("Jump to latest", lang));
  jumpBtn.appendChild(createIcon("arrowDown", { className: "m-icon" }));
  jumpBtn.addEventListener("click", () => scrollToBottom(true));

  function checkVisibleUnread() {
    const conv = activeDetail?.conversation;
    if (!conv?.id || !onVisibleUnread || root.hidden || !root.classList.contains("is-open")) return;
    if (document.visibilityState !== "visible" || !document.hasFocus()) return;
    const sRect = msgsScroll.getBoundingClientRect();
    if (!sRect.height) return;
    const allIn = [...msgList.querySelectorAll(":scope > .mm-bubble.mm-in")];
    const hasExplicitUnread = cachedMessages.some((m) => m.direction === "in" && m.status !== "read" && m.type !== "reaction");
    if (!hasExplicitUnread && !(Number(conv.unread) > 0)) return;
    const messageIds = [];
    const providerIds = [];
    for (const b of allIn) {
      const m = b._mmMessage;
      if (!m || m.type === "reaction") continue;
      if (hasExplicitUnread && m.status === "read") continue;
      const mid = Number(b.dataset.mid);
      if (!Number.isFinite(mid) || reportedReadMids.has(mid)) continue;
      const bRect = b.getBoundingClientRect();
      if (bRect.bottom > sRect.top + 4 && bRect.top < sRect.bottom - 4) {
        messageIds.push(mid);
        if (m.provider_id) providerIds.push(String(m.provider_id));
      }
    }
    if (!messageIds.length) return;
    messageIds.forEach((id) => reportedReadMids.add(id));
    onVisibleUnread(conv.id, { messageIds, providerIds });
  }

  msgsScroll.addEventListener("scroll", () => {
    const gap = msgsScroll.scrollHeight - msgsScroll.scrollTop - msgsScroll.clientHeight;
    jumpBtn.hidden = gap < 180;
    if (msgsScroll.scrollTop <= 80 && hasOlderMsgs && !loadingOlderMsgs && cachedMessages.length) {
      onLoadOlder?.();
    }
    clearTimeout(scrollReadTimer);
    scrollReadTimer = setTimeout(checkVisibleUnread, 90);
  }, { passive: true });

  // WhatsApp native deep-link FAB (fixed bottom-20 right-4)
  const waFab = document.createElement("button");
  waFab.type = "button";
  waFab.className = "m-wa-fab";
  waFab.setAttribute("aria-label", translateText("Open WhatsApp", lang));
  waFab.appendChild(createIcon("whatsapp", { className: "m-icon m-wa-fab-icon" }));
  const fabLabel = document.createElement("span");
  fabLabel.className = "m-wa-fab-label";
  fabLabel.textContent = lang === "ar" ? "فتح واتساب" : "Open WhatsApp";
  waFab.appendChild(fabLabel);
  waFab.hidden = true;
  waFab.addEventListener("click", () => {
    const digits = parseWaDigits(activeDetail?.conversation?.contact?.phone);
    if (!digits) return;
    window.open(`https://wa.me/${digits}`, "_blank", "noopener");
  });

  // Sticky Bottom Composer with Safe Area Inset Bottom
  const composerBar = document.createElement("div");
  composerBar.className = "m-chat-composer";

  const sendBtn = createIconButton({
    icon: "send",
    variant: "primary",
    ariaLabel: translateText("Send", lang),
    className: "m-chat-send-btn",
    onClick: () => submitText(),
  });
  sendBtn.hidden = true;

  const ta = createTextarea({
    id: "m-chat-input",
    placeholder: translateText("Write a message", lang),
    ariaLabel: translateText("Message", lang),
    maxRows: 4,
    onInput: (val) => {
      currentDraft = val;
      sendBtn.hidden = !String(val || "").trim();
    },
    onSubmitKey: () => submitText(),
  });

  root.append(header.el, metaStrip, offlineBanner.el, bannersHost, msgsScroll, jumpBtn, waFab, composerBar);

  function scrollToBottom(smooth = false) {
    requestAnimationFrame(() => {
      if (smooth && typeof msgsScroll.scrollTo === "function") {
        msgsScroll.scrollTo({ top: msgsScroll.scrollHeight, behavior: "smooth" });
      } else {
        msgsScroll.scrollTop = msgsScroll.scrollHeight;
      }
      jumpBtn.hidden = true;
    });
  }

  function updateFab(phone) {
    const digits = parseWaDigits(phone);
    waFab.hidden = !digits;
    waFab.disabled = !digits;
  }

  function currentConvId() {
    return activeDetail?.conversation?.id ?? null;
  }

  function activeOptimisticMessages() {
    const cid = currentConvId();
    return cid == null ? [] : optimisticQueue.filter((m) => m.conversationId === cid);
  }

  function submitText() {
    const text = String(ta.el.value || "").trim();
    const convId = currentConvId();
    if (!text || convId == null) return;
    ta.setValue("");
    currentDraft = "";
    sendBtn.hidden = true;

    const nowIso = new Date().toISOString();
    const tempMsg = {
      id: `opt-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
      conversationId: convId,
      direction: "out",
      type: "text",
      body: text,
      status: "pending",
      timestamp: nowIso,
      created_at: nowIso,
      _optimistic: "sending",
    };
    optimisticQueue.push(tempMsg);
    offlineBanner.update(activeOptimisticMessages().filter((m) => m._queuedOffline).length);
    renderMessagesList(cachedMessages, true);

    if (typeof navigator !== "undefined" && navigator.onLine === false) {
      tempMsg._queuedOffline = true;
      offlineBanner.update(activeOptimisticMessages().filter((m) => m._queuedOffline).length);
      return;
    }

    dispatchOptimistic(tempMsg);
  }

  async function dispatchOptimistic(tempMsg) {
    tempMsg._optimistic = "sending";
    tempMsg._queuedOffline = false;
    tempMsg.status = "pending";
    offlineBanner.update(activeOptimisticMessages().filter((m) => m._queuedOffline).length);
    renderMessagesList(cachedMessages, false);
    try {
      const created = await onSendText?.(tempMsg.body, tempMsg.conversationId);
      optimisticQueue = optimisticQueue.filter((m) => m.id !== tempMsg.id);
      offlineBanner.update(activeOptimisticMessages().filter((m) => m._queuedOffline).length);
      if (created && created.id != null) {
        const optEntry = renderedNodes.get(String(tempMsg.id));
        if (optEntry) {
          renderedNodes.delete(String(tempMsg.id));
          optEntry.element.dataset.mid = String(created.id);
          if (created.provider_id) optEntry.element.dataset.providerId = String(created.provider_id);
          optEntry.element.classList.remove("is-sending", "is-failed");
          renderedNodes.set(String(created.id), optEntry);
        }
        if (!cachedMessages.some((m) => String(m.id) === String(created.id))) {
          cachedMessages = [...cachedMessages, created];
        }
      }
      renderMessagesList(cachedMessages, false);
    } catch {
      tempMsg._optimistic = "failed";
      tempMsg.status = "failed";
      renderMessagesList(cachedMessages, false);
    }
  }

  async function flushOfflineQueue() {
    const queued = activeOptimisticMessages().filter((m) => m._queuedOffline || m._optimistic === "failed");
    for (const msg of queued) {
      await dispatchOptimistic(msg);
    }
  }

  function renderComposerState() {
    composerBar.replaceChildren();
    const conv = activeDetail?.conversation;
    const canSend = activeDetail?.can_send !== false;
    const isEvolution = conv?.provider === "evolution";
    const windowOpen = conv?.window_open !== false;
    const hasPendingSuggestion = (currentDecisions || []).some((d) => d.status === "pending" && d.suggested_reply);

    if (!activeDetail) return;
    if (hasPendingSuggestion) {
      composerBar.hidden = true;
      return;
    }
    composerBar.hidden = false;

    if (!canSend) {
      const readonlyMsg = document.createElement("p");
      readonlyMsg.className = "m-chat-readonly";
      readonlyMsg.textContent = translateText("You can read this conversation but not reply to it.", currentLanguage());
      composerBar.appendChild(readonlyMsg);
      return;
    }

    if (windowOpen || isEvolution) {
      const row = document.createElement("div");
      row.className = "m-composer-row";
      ta.setValue(currentDraft);
      sendBtn.hidden = !String(currentDraft || "").trim();
      row.append(ta.el, sendBtn);
      composerBar.appendChild(row);
    } else {
      const tplWrap = document.createElement("div");
      tplWrap.className = "m-composer-template";
      const hint = document.createElement("span");
      hint.className = "m-composer-tpl-hint";
      hint.textContent = translateText("The 24-hour reply window is closed.", currentLanguage());
      const nameInput = document.createElement("input");
      nameInput.className = "m-input";
      nameInput.placeholder = "approved_template_name";
      const langInput = document.createElement("input");
      langInput.className = "m-input";
      langInput.value = "en_US";
      const compArea = document.createElement("textarea");
      compArea.className = "m-textarea";
      compArea.rows = 2;
      compArea.placeholder = '[{"type":"body","parameters":[{"type":"text","text":"Name"}]}]';
      const sendTplBtn = createButton({
        label: translateText("Send template", currentLanguage()),
        variant: "primary",
        onClick: async () => {
          sendTplBtn.disabled = true;
          try {
            const parsed = JSON.parse(compArea.value || "[]");
            await onSendTemplate?.({
              name: nameInput.value.trim(),
              language: langInput.value.trim(),
              ...(parsed.length ? { components: parsed } : {}),
            });
          } finally {
            sendTplBtn.disabled = false;
          }
        },
      });
      tplWrap.append(hint, nameInput, langInput, compArea, sendTplBtn);
      composerBar.appendChild(tplWrap);
    }
  }

  function renderMetaStrip() {
    metaStrip.replaceChildren();
    const conv = activeDetail?.conversation;
    if (!conv) {
      metaStrip.hidden = true;
      return;
    }
    const curLang = currentLanguage();
    const wl = activeDetail?.waitlist;
    const wlSub = [wl?.governorate, wl?.district].filter(Boolean).join(" — ") || wl?.address || "";
    const hasWaitlistData = Boolean(wl && (wl.budget_min != null || wl.budget_max != null || wlSub));
    waitlistDot.hidden = !hasWaitlistData;
    waitlistDot.classList.toggle("is-active", hasWaitlistData);
    waitlistBtn.hidden = !onSaveWaitlist;

    if (activeDetail?.lead?.source) {
      const chip = document.createElement("span");
      chip.className = "m-meta-chip";
      chip.textContent = activeDetail.lead.source;
      metaStrip.appendChild(chip);
    }
    if (conv.client_owner?.name) {
      const chip = document.createElement("span");
      chip.className = "m-meta-chip";
      chip.textContent = `${translateText("Client agent", curLang)}: ${conv.client_owner.name}`;
      metaStrip.appendChild(chip);
    }
    if (conv.line) {
      const lineAgent = conv.line.agent ? conv.line.agent : translateText("Earlier conversation", curLang);
      const lineLabel = `${lineAgent}${conv.line.number ? ` · ${conv.line.number}` : ""}`;
      const chip = document.createElement("span");
      chip.className = "m-meta-chip m-meta-chip--accent";
      chip.textContent = lineLabel;
      metaStrip.appendChild(chip);
    }
    if (activeDetail?.agentsList?.length && onAssignAgent && !conv.line?.agent) {
      const assignBtn = document.createElement("button");
      assignBtn.type = "button";
      assignBtn.className = "m-meta-assign-btn";
      assignBtn.textContent = `${translateText("Assign to", curLang)}: ${conv.assigned?.name || translateText("Unassigned", curLang)}`;
      assignBtn.addEventListener("click", () => openAssignSheet());
      metaStrip.appendChild(assignBtn);
    }
    metaStrip.hidden = metaStrip.children.length === 0;
  }

  let lastBannerConvAnomalyKey = "";

  function openAnomalyPopup(conv) {
    const anom = conv?.anomaly_warning;
    if (!anom?.active) return;
    const key = `${conv.id}:${anom.detected_at || anom.reason_code || "active"}`;
    if (lastBannerConvAnomalyKey === key) return;
    lastBannerConvAnomalyKey = key;

    const dialog = document.createElement("dialog");
    dialog.className = "wa-anomaly-dialog";
    const h = document.createElement("h2");
    h.textContent = translateText("Unusual Behavior Detected", currentLanguage());
    const p = document.createElement("p");
    p.textContent = translateText(
      anom.popup_message || "Unusual behavior detected in this chat. Please continue this conversation directly in WhatsApp.",
      currentLanguage(),
    );
    dialog.append(h, p);
    if (anom.detail || anom.reason_code) {
      const reason = document.createElement("p");
      reason.className = "muted small";
      reason.textContent = `Reason: ${anom.reason_code || ""}${anom.detail ? " — " + anom.detail : ""}`;
      dialog.appendChild(reason);
    }
    const actions = document.createElement("div");
    actions.className = "row";
    const digits = parseWaDigits(conv.contact?.phone);
    if (digits) {
      const waLink = document.createElement("a");
      waLink.className = "btn primary";
      waLink.href = `https://wa.me/${digits}`;
      waLink.target = "_blank";
      waLink.rel = "noopener noreferrer";
      waLink.textContent = translateText("Open in WhatsApp", currentLanguage());
      actions.appendChild(waLink);
    }
    if (onResumeSending) {
      const resumeBtn = document.createElement("button");
      resumeBtn.type = "button";
      resumeBtn.className = "btn";
      resumeBtn.textContent = translateText("Resume Sending", currentLanguage());
      resumeBtn.onclick = async () => {
        resumeBtn.disabled = true;
        try {
          await onResumeSending(conv.id);
          dialog.close();
        } finally {
          resumeBtn.disabled = false;
        }
      };
      actions.appendChild(resumeBtn);
    }
    const closeBtn = document.createElement("button");
    closeBtn.type = "button";
    closeBtn.className = "btn";
    closeBtn.textContent = translateText("Close", currentLanguage());
    closeBtn.onclick = () => dialog.close();
    actions.appendChild(closeBtn);
    dialog.appendChild(actions);
    document.body.appendChild(dialog);
    dialog.addEventListener("close", () => dialog.remove(), { once: true });
    if (typeof dialog.showModal === "function") dialog.showModal();
  }

  function renderBanners() {
    bannersHost.replaceChildren();
    const conv = activeDetail?.conversation;
    if (!conv) return;
    if (conv.reconnect_required) {
      const b = document.createElement("div");
      b.className = "m-chat-alert is-danger";
      b.setAttribute("role", "alert");
      b.appendChild(createIcon("wifiOff"));
      const msgSpan = document.createElement("span");
      msgSpan.textContent = translateText("Reconnect WhatsApp — session requires reconnection before sending.", currentLanguage());
      b.appendChild(msgSpan);
      if (onReconnectSession) {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "btn";
        btn.textContent = "Check Session";
        btn.onclick = () => onReconnectSession(conv.session_status?.session || "");
        b.appendChild(btn);
      }
      bannersHost.appendChild(b);
    }
    if (conv.anomaly_warning?.active) {
      const b = document.createElement("div");
      b.className = "m-chat-alert is-warn";
      b.setAttribute("role", "alert");
      b.appendChild(createIcon("alert"));
      const txt = document.createElement("span");
      txt.textContent = translateText(
        conv.anomaly_warning.popup_message || "Unusual behavior detected in this chat. Please continue this conversation directly in WhatsApp.",
        currentLanguage(),
      ).replace(/^⚠️\s*/u, "");
      b.appendChild(txt);
      if (onResumeSending) {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "btn";
        btn.textContent = translateText("Resume Sending", currentLanguage());
        btn.onclick = () => onResumeSending(conv.id);
        b.appendChild(btn);
      }
      bannersHost.appendChild(b);
      openAnomalyPopup(conv);
    }
    if (conv.cross_agent_warning?.active) {
      const b = document.createElement("div");
      b.className = "m-chat-alert is-warn";
      b.setAttribute("role", "alert");
      b.appendChild(createIcon("alert"));
      const txt = document.createElement("span");
      txt.textContent = translateText(conv.cross_agent_warning.message, currentLanguage()).replace(/^⚠️\s*/u, "");
      b.appendChild(txt);
      bannersHost.appendChild(b);
    }
    if (conv.ai_pending_state?.active) {
      const rem = conv.ai_pending_state.estimated_remaining_seconds || 8;
      const b = document.createElement("div");
      b.className = "m-chat-alert is-info";
      b.textContent = translateText(`Pending... Please wait (Estimated time: ${rem} seconds)`, currentLanguage());
      bannersHost.appendChild(b);
    } else if (conv.ai_pending_state?.status === "failed") {
      const b = document.createElement("div");
      b.className = "m-chat-alert is-danger";
      b.textContent = translateText("AI processing failed", currentLanguage());
      bannersHost.appendChild(b);
    }
  }

  function openMessageActions(message) {
    if (message._optimistic) return;
    const curLang = currentLanguage();
    const stack = document.createElement("div");
    stack.className = "m-action-sheet-list";

    if (message.body) {
      stack.appendChild(createListRow({
        leading: createIcon("copy"),
        title: translateText("Copy", curLang),
        variant: "settings",
        onClick: async () => {
          sheet.close();
          try { await navigator.clipboard?.writeText(message.body); } catch { /* ignore */ }
        },
      }));
    }

    if (["text", "button", "interactive"].includes(message.type) && message.body?.trim() && onForwardMessage) {
      stack.appendChild(createListRow({
        leading: createIcon("share"),
        title: translateText("Forward message", curLang),
        variant: "settings",
        onClick: () => {
          sheet.close();
          onForwardMessage(message);
        },
      }));
    }

    if (!stack.children.length) return;
    const sheet = createBottomSheet({
      title: translateText("Message", curLang),
      content: stack,
    });
    sheet.open();
  }

  function syncOlderButton() {
    const curLang = currentLanguage();
    const hasAnyMessages = Boolean(cachedMessages.length || activeOptimisticMessages().length);
    olderBtn.hidden = !hasOlderMsgs || !hasAnyMessages;
    olderBtn.disabled = Boolean(loadingOlderMsgs);
    olderBtn.textContent = loadingOlderMsgs
      ? translateText("Loading…", curLang)
      : translateText("Load older messages", curLang);
  }

  let unreadDividerConvId = null;
  let unreadDividerCount = 0;
  let unreadDividerAnchorMid = null;

  function renderMessagesList(messages = [], shouldScrollToLatest = false, { preservePrepend = false } = {}) {
    const prevHeight = msgsScroll.scrollHeight;
    const prevTop = msgsScroll.scrollTop;
    const wasNearBottom = prevHeight - prevTop - msgsScroll.clientHeight <= 100;

    cachedMessages = messages;
    const conv = activeDetail?.conversation || {};
    const isInitialConvOpen = Boolean(conv.id && conv.id !== openedConvId);

    if (conv.id && conv.id !== unreadDividerConvId) {
      unreadDividerConvId = conv.id;
      const uCnt = Math.max(0, Number(conv.unread) || 0);
      let lastOutIdx = -1;
      for (let i = messages.length - 1; i >= 0; i -= 1) {
        if (messages[i].direction === "out" && messages[i].source !== "ai") {
          lastOutIdx = i;
          break;
        }
      }
      let inboundAfterLastOut = 0;
      for (let i = lastOutIdx + 1; i < messages.length; i += 1) {
        if (messages[i].direction === "in" && messages[i].type !== "reaction") inboundAfterLastOut += 1;
      }
      const effectiveUnread = lastOutIdx >= 0 ? Math.min(uCnt, inboundAfterLastOut) : uCnt;
      unreadDividerCount = effectiveUnread;
      if (effectiveUnread > 0 && messages.length) {
        const idx = Math.max(lastOutIdx + 1, messages.length - Math.min(effectiveUnread, messages.length));
        unreadDividerAnchorMid = messages[idx]?.id != null ? String(messages[idx].id) : null;
      } else {
        unreadDividerAnchorMid = null;
      }
    }

    const rawCombined = [...messages, ...activeOptimisticMessages()];
    const dedupedCombined = window.MMMedia?.groupReactions ? window.MMMedia.groupReactions(rawCombined) : rawCombined;
    // Drop any in-flight optimistic bubble already echoed by a server message of same body & direction
    const serverOutBodies = new Set(
      dedupedCombined
        .filter((m) => !m._optimistic && m.direction === "out")
        .map((m) => String(m.body || "").trim()),
    );
    const combined = dedupedCombined.filter((m) => !(m._optimistic === "sending" && serverOutBodies.has(String(m.body || "").trim())));
    syncOlderButton();

    if (!combined.length) {
      olderBtn.hidden = true;
      renderedNodes.clear();
      msgList.replaceChildren(createEmptyState({ message: "No messages" }));
      return;
    }

    msgList.querySelector(".m-empty-state, .empty")?.remove();
    const contact = activeDetail?.conversation?.contact || {};
    const contactName = contact.label || contact.name || (/^\d+$/.test(String(contact.phone || "")) ? `+${contact.phone}` : contact.phone || "Client");

    const byProvider = new Map();
    for (const [k, v] of renderedNodes.entries()) {
      const pid = String(v.element?.dataset?.providerId || "");
      if (pid) byProvider.set(pid, k);
    }

    const prevMaxNumId = [...renderedNodes.keys()].map(Number).filter(Number.isFinite).reduce((a, b) => Math.max(a, b), 0);
    const nextNodes = [];
    const seenKeys = new Set();
    let addedBottom = 0;

    for (let i = 0; i < combined.length; i += 1) {
      const m = combined[i];
      const key = String(m.id);
      const pid = String(m.provider_id || m.meta?.evolution_key?.id || "");
      const { isGroupFirst, isGroupLast } = groupFlags(combined, i);

      let entry = renderedNodes.get(key);
      if (!entry && pid && byProvider.has(pid)) {
        const oldKey = byProvider.get(pid);
        entry = renderedNodes.get(oldKey);
        if (entry) {
          renderedNodes.delete(oldKey);
          entry.element.dataset.mid = key;
          renderedNodes.set(key, entry);
        }
      }
      if (!entry && !m._optimistic && m.direction === "out") {
        const trimmed = String(m.body || "").trim();
        for (const [k, cand] of renderedNodes.entries()) {
          if (String(k).startsWith("opt-") && cand.element?._mmMessage?.direction === "out" && String(cand.element._mmMessage.body || "").trim() === trimmed && !seenKeys.has(k)) {
            entry = cand;
            renderedNodes.delete(k);
            entry.element.dataset.mid = key;
            if (pid) entry.element.dataset.providerId = pid;
            entry.element.classList.remove("is-sending", "is-failed");
            renderedNodes.set(key, entry);
            break;
          }
        }
      }

      let node;
      if (entry && entry.element && !(m._optimistic && entry.message?._optimistic !== m._optimistic)) {
        node = entry.element;
        if (renderRichBubble && window.MMMedia?.update) {
          const updMsg = m._optimistic
            ? { ...m, status: m._optimistic === "failed" ? "failed" : "pending", timestamp: m.timestamp || m.created_at }
            : m;
          window.MMMedia.update(node, updMsg);
        }
        node.classList.toggle("is-sending", m._optimistic === "sending");
        node.classList.toggle("is-failed", m._optimistic === "failed");
        node.classList.toggle("is-group-first", isGroupFirst);
        node.classList.toggle("is-group-follow", !isGroupFirst);
        node.classList.toggle("is-group-last", isGroupLast);
        entry.message = m;
      } else {
        if (entry?.element) entry.element.remove();
        node = createMessageBubble({
          message: m,
          contactName,
          isGroupFirst,
          isGroupLast,
          onRetry: (failed) => dispatchOptimistic(failed),
          onLongPress: (targetMsg) => openMessageActions(targetMsg),
          renderRich: renderRichBubble
            ? (targetMsg) => renderRichBubble(targetMsg, { contactName, onForward: onForwardMessage })
            : null,
        });
        const numId = Number(m.id);
        const isNewBottom = m._optimistic === "sending" || (!isInitialConvOpen && !preservePrepend && (!Number.isFinite(numId) || numId > prevMaxNumId));
        if (isNewBottom) {
          addedBottom += 1;
          if (!isInitialConvOpen && !preservePrepend) {
            node.classList.add("mm-bubble-enter");
            setTimeout(() => node.classList.remove("mm-bubble-enter"), 220);
          }
        }
        renderedNodes.set(key, { message: m, element: node });
      }
      seenKeys.add(key);
      nextNodes.push(node);
    }

    for (const [k, oldEntry] of renderedNodes.entries()) {
      if (!seenKeys.has(k)) {
        oldEntry.element?.remove();
        renderedNodes.delete(k);
      }
    }

    // Reconcile DOM order without detaching already-in-order nodes
    let cursor = msgList.firstElementChild;
    for (const node of nextNodes) {
      while (cursor && !seenKeys.has(String(cursor.dataset?.mid))) {
        cursor = cursor.nextElementSibling;
      }
      if (cursor !== node) {
        msgList.insertBefore(node, cursor || null);
      } else {
        cursor = cursor.nextElementSibling;
      }
    }

    window.MMMedia?.decorateThreadDom?.(msgList, {
      scrollContainer: msgsScroll,
      unreadCount: unreadDividerCount,
      unreadAnchorMid: unreadDividerAnchorMid,
    });

    if (isInitialConvOpen && conv.id) {
      openedConvId = conv.id;
      if (unreadDividerCount > 0) {
        const unreadEl = msgList.querySelector(".wa-unread-divider")
          || (unreadDividerAnchorMid ? msgList.querySelector(`.mm-bubble[data-mid="${CSS.escape(unreadDividerAnchorMid)}"]`) : null);
        if (unreadEl) {
          msgsScroll.scrollTop = Math.max(0, unreadEl.offsetTop - Math.round(msgsScroll.clientHeight * 0.25));
          jumpBtn.hidden = msgsScroll.scrollHeight - msgsScroll.scrollTop - msgsScroll.clientHeight < 180;
        } else {
          scrollToBottom(false);
        }
      } else {
        scrollToBottom(false);
      }
    } else if (preservePrepend) {
      const delta = msgsScroll.scrollHeight - prevHeight;
      msgsScroll.scrollTop = prevTop + Math.max(0, delta);
    } else if (shouldScrollToLatest || (wasNearBottom && addedBottom > 0)) {
      scrollToBottom(false);
    }

    setTimeout(checkVisibleUnread, 60);
  }

  function openOverflowSheet() {
    const conv = activeDetail?.conversation;
    if (!conv) return;
    const curLang = currentLanguage();
    const body = document.createElement("div");
    body.className = "m-action-sheet-list";

    const digits = parseWaDigits(conv.contact?.phone);
    if (digits) {
      body.appendChild(createListRow({
        leading: createIcon("whatsapp"),
        title: translateText("Open WhatsApp", curLang),
        subtitle: `+${digits}`,
        variant: "settings",
        onClick: () => {
          sheet.close();
          window.open(`https://wa.me/${digits}`, "_blank", "noopener");
        },
      }));
    }

    if (onSaveWaitlist) {
      const wl = activeDetail?.waitlist;
      const wlLabel = [wl?.governorate, wl?.district].filter(Boolean).join(" — ") || wl?.address || (wl?.budget_max ? `${wl.budget_max} EGP` : "");
      body.appendChild(createListRow({
        leading: createIcon("waitlist"),
        title: translateText("Quick Waitlist", curLang),
        subtitle: wlLabel,
        variant: "settings",
        onClick: () => {
          sheet.close();
          openWaitlistSheet();
        },
      }));
    }

    if (activeDetail?.agentsList?.length && onAssignAgent && !conv.line?.agent) {
      body.appendChild(createListRow({
        leading: createIcon("user"),
        title: translateText("Assign to", curLang),
        subtitle: conv.assigned?.name || translateText("Unassigned", curLang),
        variant: "settings",
        onClick: () => {
          sheet.close();
          openAssignSheet();
        },
      }));
    }

    const sheet = createBottomSheet({
      title: conv.contact?.name || translateText("Conversation", curLang),
      content: body,
      returnFocusTo: header.moreBtn,
    });
    sheet.open();
  }

  function openWaitlistSheet() {
    const curLang = currentLanguage();
    const wl = activeDetail?.waitlist || {};
    const form = document.createElement("form");
    form.className = "m-waitlist-form";

    const minIn = document.createElement("input");
    minIn.type = "number";
    minIn.className = "m-input";
    minIn.placeholder = translateText("Min", curLang);
    minIn.value = wl.budget_min != null ? String(wl.budget_min) : "";

    const maxIn = document.createElement("input");
    maxIn.type = "number";
    maxIn.className = "m-input";
    maxIn.placeholder = translateText("Max", curLang);
    maxIn.value = wl.budget_max != null ? String(wl.budget_max) : "";

    const govSel = document.createElement("select");
    govSel.className = "m-input";
    govSel.id = "m-wl-gov";

    const distSel = document.createElement("select");
    distSel.className = "m-input";
    distSel.id = "m-wl-dist";
    distSel.disabled = true;

    const priceLbl = document.createElement("label");
    priceLbl.className = "m-field-label";
    priceLbl.textContent = translateText("Price Range (EGP)", curLang);
    const rangeRow = document.createElement("div");
    rangeRow.className = "m-range-pair";
    rangeRow.append(minIn, maxIn);

    const govLbl = document.createElement("label");
    govLbl.className = "m-field-label";
    govLbl.htmlFor = "m-wl-gov";
    govLbl.textContent = translateText("Governorate", curLang);

    const distLbl = document.createElement("label");
    distLbl.className = "m-field-label";
    distLbl.htmlFor = "m-wl-dist";
    distLbl.textContent = translateText("District", curLang);

    mountWaitlistLocationSelects({
      govEl: govSel,
      distEl: distSel,
      initialGovernorate: wl.governorate || "",
      initialDistrict: wl.district || "",
    });

    const saveBtn = createButton({
      label: translateText("Save", curLang),
      variant: "primary",
      type: "submit",
      className: "m-btn-block",
    });

    form.append(priceLbl, rangeRow, govLbl, govSel, distLbl, distSel, saveBtn);
    const sheet = createBottomSheet({
      title: translateText("Quick Waitlist", curLang),
      content: form,
      returnFocusTo: waitlistBtn,
    });
    form.onsubmit = async (ev) => {
      ev.preventDefault();
      saveBtn.disabled = true;
      try {
        await onSaveWaitlist?.({
          budget_min: minIn.value ? Number(minIn.value) : null,
          budget_max: maxIn.value ? Number(maxIn.value) : null,
          governorate: govSel.value || "",
          district: distSel.value || "",
        });
        sheet.close();
      } finally {
        saveBtn.disabled = false;
      }
    };
    sheet.open();
  }

  function openAssignSheet() {
    const curLang = currentLanguage();
    const list = document.createElement("div");
    list.className = "m-action-sheet-list";
    const conv = activeDetail?.conversation;
    const sheet = createBottomSheet({
      title: translateText("Assign to", curLang),
      content: list,
    });

    list.appendChild(createListRow({
      title: translateText("Unassigned", curLang),
      trailing: !conv?.assigned ? createIcon("check") : null,
      variant: "settings",
      onClick: async () => {
        sheet.close();
        await onAssignAgent?.(null);
      },
    }));

    for (const ag of (activeDetail?.agentsList || [])) {
      if (ag.status !== "active") continue;
      list.appendChild(createListRow({
        title: ag.name,
        trailing: conv?.assigned?.code === ag.code ? createIcon("check") : null,
        variant: "settings",
        onClick: async () => {
          sheet.close();
          await onAssignAgent?.(ag.code);
        },
      }));
    }
    sheet.open();
  }

  function showLoading(contact = {}) {
    const name = contact.label || contact.name || (/^\d+$/.test(String(contact.phone || "")) ? `+${contact.phone}` : contact.phone || "...");
    header.setTitle(name);
    header.setAvatar?.({ name, phone: contact.phone, src: contact.avatar_url || "" });
    header.setSubtitle(contact.phone ? (/^\d+$/.test(String(contact.phone)) ? `+${contact.phone}` : contact.phone) : "");
    metaStrip.hidden = true;
    waitlistDot.hidden = true;
    hasOlderMsgs = false;
    loadingOlderMsgs = false;
    cachedMessages = [];
    renderedNodes.clear();
    openedConvId = null;
    unreadDividerConvId = null;
    unreadDividerCount = 0;
    unreadDividerAnchorMid = null;
    reportedReadMids.clear();
    syncOlderButton();
    updateFab(contact.phone);
    bannersHost.replaceChildren();
    decisionsHost.replaceChildren();
    composerBar.replaceChildren();
    msgList.replaceChildren(createSkeletonList(5));
  }

  function setError(message) {
    bannersHost.replaceChildren(createErrorState({
      message,
      onRetry: () => onRetryLoad?.(),
    }));
  }

  function setData({
    detail,
    messages = [],
    hasOlder = false,
    loadingOlder = false,
    decisions = [],
    agentsList = [],
    scrollToBottomOnOpen = false,
  } = {}) {
    activeDetail = { ...detail, agentsList };
    hasOlderMsgs = Boolean(hasOlder);
    loadingOlderMsgs = Boolean(loadingOlder);
    currentDecisions = decisions;

    const conv = detail.conversation || {};
    const contact = conv.contact || {};
    const name = contact.label || contact.name || (/^\d+$/.test(String(contact.phone || "")) ? `+${contact.phone}` : contact.phone || "Client");
    const subParts = [];
    if (contact.phone) subParts.push(/^\d+$/.test(String(contact.phone)) ? `+${contact.phone}` : contact.phone);
    if (conv.line?.agent) subParts.push(conv.line.agent);
    else if (conv.assigned?.name) subParts.push(conv.assigned.name);

    header.setTitle(name);
    header.setAvatar?.({ name, phone: contact.phone, src: contact.avatar_url || "" });
    header.setSubtitle(subParts.join(" · "));
    updateFab(contact.phone);

    renderMetaStrip();
    renderBanners();
    decisionsHost.replaceChildren();
    if (decisions.length && renderDecisionCard) {
      decisions.forEach((d) => decisionsHost.appendChild(renderDecisionCard(d)));
    }
    renderComposerState();
    renderMessagesList(messages, scrollToBottomOnOpen);
  }

  function setOlderState({ hasOlder, loadingOlder } = {}) {
    if (hasOlder !== undefined) hasOlderMsgs = Boolean(hasOlder);
    if (loadingOlder !== undefined) loadingOlderMsgs = Boolean(loadingOlder);
    syncOlderButton();
  }

  function prependOlderMessages({ messages = [], hasOlder = false } = {}) {
    hasOlderMsgs = Boolean(hasOlder);
    loadingOlderMsgs = false;
    renderMessagesList(messages, false, { preservePrepend: true });
  }

  function open() {
    if (!root.isConnected) document.body.appendChild(root);
    document.body.classList.add("m-chat-detail-open");
    root.hidden = false;
    root.classList.remove("is-closing");
    void root.offsetWidth;
    root.classList.add("is-open");
  }

  function close({ immediate = false } = {}) {
    document.body.classList.remove("m-chat-detail-open");
    root.classList.remove("is-open");
    root.classList.add("is-closing");
    if (immediate) {
      root.hidden = true;
      root.classList.remove("is-closing");
    } else {
      setTimeout(() => {
        if (!root.classList.contains("is-open")) {
          root.hidden = true;
          root.classList.remove("is-closing");
        }
      }, 280);
    }
  }

  return {
    el: root,
    open,
    close,
    showLoading,
    setError,
    setData,
    setOlderState,
    prependOlderMessages,
    checkVisibleUnread,
    setDraft(d) { currentDraft = d || ""; },
    getDraft: () => currentDraft,
    destroy() {
      document.body.classList.remove("m-chat-detail-open");
      offlineBanner.destroy();
      root.remove();
    },
  };
}
