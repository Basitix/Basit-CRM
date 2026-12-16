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
import { createMessageBubble, groupFlags } from "./MessageBubble.js";
import { createOfflineBanner } from "./OfflineBanner.js";
import { createBottomSheet } from "./BottomSheet.js";
import { createListRow } from "./ListRow.js";
import { createSkeletonList } from "./Skeleton.js";
import { createErrorState } from "./ErrorState.js";
import { createEmptyState } from "./EmptyState.js";
import { createIcon } from "./icons.js";
import { mountWaitlistLocationSelects, localizeLocationName, preloadLocationNames } from "../filters.js";
import { currentLanguage, translateText } from "../i18n.js";
import { isChatMuted, setMuted } from "../notifications.js";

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
  onSendMedia = null,
  onForwardProperty = null,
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
  canManageClients = false,
  onScheduleViewing = null,
  onOpenClient = null,
} = {}) {
  const lang = currentLanguage();
  const root = document.createElement("section");
  root.className = "m-chat-view";
  root.setAttribute("aria-label", translateText("Conversation", lang));

  let activeDetail = null;
  let currentDraft = "";
  let attachedFiles = [];
  let propertyForward = { code: "", media: [] };
  let sendingMedia = false;
  const previewUrls = new Map();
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

  const mobileViewingDock = document.createElement("span");
  mobileViewingDock.className = "wa-viewing-dock is-mobile";
  mobileViewingDock.dataset.viewingBubbleDock = "";
  header.el.insertBefore(mobileViewingDock, header.moreBtn);

  const viewingBtn = createIconButton({
    icon: "clock",
    ariaLabel: translateText("Schedule viewing", lang),
    className: "m-viewing-btn",
    onClick: () => {
      const conv = activeDetail?.conversation;
      if (conv && onScheduleViewing) onScheduleViewing(conv);
    },
  });
  viewingBtn.id = "m-chat-viewing-btn";
  viewingBtn.hidden = true;
  header.el.insertBefore(viewingBtn, header.moreBtn);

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
    const maybePromise = onVisibleUnread(conv.id, { messageIds, providerIds });
    if (maybePromise && typeof maybePromise.catch === "function") {
      maybePromise.catch(() => {
        messageIds.forEach((id) => reportedReadMids.delete(id));
      });
    }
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

  const fileInput = document.createElement("input");
  fileInput.type = "file";
  fileInput.multiple = true;
  fileInput.accept = "image/jpeg,image/png,image/webp,video/mp4,video/webm,video/3gpp,video/quicktime";
  fileInput.hidden = true;

  const attachmentsStrip = document.createElement("div");
  attachmentsStrip.className = "m-chat-attachments";
  attachmentsStrip.hidden = true;

  function hasAttachments() {
    return attachedFiles.length > 0 || (propertyForward.code && propertyForward.media.length > 0);
  }

  function syncSendVisibility() {
    sendBtn.hidden = !String(ta.el.value || currentDraft || "").trim() && !hasAttachments();
    sendBtn.disabled = sendingMedia;
  }

  function revokeUnusedPreviews() {
    const activeSet = new Set(attachedFiles);
    for (const [f, url] of previewUrls.entries()) {
      if (!activeSet.has(f)) {
        try { URL.revokeObjectURL(url); } catch { /* ignore */ }
        previewUrls.delete(f);
      }
    }
  }

  function getPreviewUrl(file) {
    if (!previewUrls.has(file)) {
      try { previewUrls.set(file, URL.createObjectURL(file)); } catch { return ""; }
    }
    return previewUrls.get(file) || "";
  }

  function renderAttachmentsStrip() {
    revokeUnusedPreviews();
    attachmentsStrip.replaceChildren();
    const hasProp = Boolean(propertyForward.code && propertyForward.media.length);
    if (!attachedFiles.length && !hasProp) {
      attachmentsStrip.hidden = true;
      syncSendVisibility();
      return;
    }
    attachmentsStrip.hidden = false;
    if (hasProp) {
      for (const pm of propertyForward.media) {
        const chip = document.createElement("div");
        chip.className = `wa-attach-chip${pm.kind === "video" ? " is-video" : ""}`;
        const url = pm.url || `/api/properties/media/${pm.id}`;
        if (pm.kind === "video") {
          const v = document.createElement("video");
          v.src = `${url}#t=0.1`;
          v.muted = true;
          v.playsInline = true;
          v.preload = "metadata";
          const badge = document.createElement("span");
          badge.className = "wa-attach-vid-badge";
          badge.textContent = "▶";
          chip.append(v, badge);
        } else {
          const img = document.createElement("img");
          img.src = url;
          img.alt = pm.filename || "";
          chip.append(img);
        }
        const rm = document.createElement("button");
        rm.type = "button";
        rm.className = "wa-attach-rm";
        rm.setAttribute("aria-label", translateText("Remove", currentLanguage()));
        rm.textContent = "×";
        rm.addEventListener("click", () => {
          propertyForward = {
            ...propertyForward,
            media: propertyForward.media.filter((x) => x.id !== pm.id),
          };
          if (!propertyForward.media.length) propertyForward = { code: "", media: [] };
          renderAttachmentsStrip();
        });
        chip.append(rm);
        attachmentsStrip.append(chip);
      }
    }
    for (let i = 0; i < attachedFiles.length; i++) {
      const f = attachedFiles[i];
      const isVideo = (f.type || "").startsWith("video/");
      const chip = document.createElement("div");
      chip.className = `wa-attach-chip${isVideo ? " is-video" : ""}`;
      const url = getPreviewUrl(f);
      if (isVideo) {
        const v = document.createElement("video");
        v.src = `${url}#t=0.1`;
        v.muted = true;
        v.playsInline = true;
        v.preload = "metadata";
        const badge = document.createElement("span");
        badge.className = "wa-attach-vid-badge";
        badge.textContent = "▶";
        chip.append(v, badge);
      } else {
        const img = document.createElement("img");
        img.src = url;
        img.alt = f.name || "";
        chip.append(img);
      }
      const rm = document.createElement("button");
      rm.type = "button";
      rm.className = "wa-attach-rm";
      rm.setAttribute("aria-label", translateText("Remove", currentLanguage()));
      rm.textContent = "×";
      rm.addEventListener("click", () => {
        attachedFiles = attachedFiles.filter((x) => x !== f);
        renderAttachmentsStrip();
      });
      chip.append(rm);
      attachmentsStrip.append(chip);
    }
    syncSendVisibility();
  }

  fileInput.addEventListener("change", () => {
    const picked = [...(fileInput.files || [])].filter((f) => /^(image\/(jpeg|png|webp)|video\/(mp4|webm|3gpp|quicktime))$/.test(f.type || ""));
    fileInput.value = "";
    if (!picked.length) return;
    attachedFiles = [...attachedFiles, ...picked].slice(0, 20);
    renderAttachmentsStrip();
  });

  const attachBtn = createIconButton({
    icon: "paperclip",
    variant: "ghost",
    ariaLabel: translateText("Attach images or videos", lang),
    className: "m-chat-attach-btn",
    onClick: () => fileInput.click(),
  });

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
    minHeight: 40,
    onInput: (val) => {
      currentDraft = val;
      syncSendVisibility();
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

  async function submitText() {
    const conv = activeDetail?.conversation;
    if (conv?.send_blocked || conv?.send_blocked_reason || conv?.reconnect_required || conv?.anomaly_warning?.active) return;
    if (sendingMedia) return;
    const text = String(ta.el.value || "").trim();
    const convId = currentConvId();
    const hasProp = Boolean(propertyForward.code && propertyForward.media.length);
    const hasFiles = attachedFiles.length > 0;
    if ((!text && !hasProp && !hasFiles) || convId == null) return;

    if (hasProp || hasFiles) {
      const filesToSend = [...attachedFiles];
      const propToForward = hasProp ? { code: propertyForward.code, media: [...propertyForward.media] } : null;
      ta.setValue("");
      currentDraft = "";
      attachedFiles = [];
      propertyForward = { code: "", media: [] };
      sendingMedia = true;
      renderAttachmentsStrip();
      try {
        if (propToForward && onForwardProperty) {
          const createdList = await onForwardProperty({
            convId,
            propertyCode: propToForward.code,
            text,
            mediaIds: propToForward.media.map((m) => m.id),
          });
          if (Array.isArray(createdList)) {
            for (const cm of createdList) {
              if (cm?.id != null && !cachedMessages.some((m) => String(m.id) === String(cm.id))) {
                cachedMessages = [...cachedMessages, cm];
              }
            }
            renderMessagesList(cachedMessages, true);
          }
        }
        if (filesToSend.length && onSendMedia) {
          const mediaCaption = propToForward ? "" : (text.length <= 1024 ? text : "");
          if (!propToForward && text.length > 1024 && onSendText) {
            const tm = await onSendText(text, convId);
            if (tm?.id != null && !cachedMessages.some((m) => String(m.id) === String(tm.id))) {
              cachedMessages = [...cachedMessages, tm];
            }
          }
          const createdList = await onSendMedia(filesToSend, mediaCaption, convId);
          if (Array.isArray(createdList)) {
            for (const cm of createdList) {
              if (cm?.id != null && !cachedMessages.some((m) => String(m.id) === String(cm.id))) {
                cachedMessages = [...cachedMessages, cm];
              }
            }
            renderMessagesList(cachedMessages, true);
          }
        }
      } catch {
        if (!ta.el.value && text) { ta.setValue(text); currentDraft = text; }
        if (filesToSend.length) attachedFiles = filesToSend;
        if (propToForward) propertyForward = propToForward;
      } finally {
        sendingMedia = false;
        renderAttachmentsStrip();
      }
      return;
    }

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
      composerBar.classList.remove("is-blocked");
      const readonlyMsg = document.createElement("p");
      readonlyMsg.className = "m-chat-readonly";
      readonlyMsg.textContent = translateText("You can read this conversation but not reply to it.", currentLanguage());
      composerBar.appendChild(readonlyMsg);
      return;
    }

    const blockedReason = String(
      conv?.send_blocked_reason
      || (conv?.reconnect_required ? "WhatsApp session is disconnected. Reconnect to send messages." : "")
      || (conv?.anomaly_warning?.active ? (conv.anomaly_warning.popup_message || "Sending is paused for this conversation.") : "")
      || "",
    ).trim();

    if (blockedReason) {
      composerBar.classList.add("is-blocked");
      const row = document.createElement("div");
      row.className = "m-composer-row";
      const blockedInput = document.createElement("textarea");
      blockedInput.className = "m-textarea";
      blockedInput.rows = 1;
      blockedInput.disabled = true;
      blockedInput.setAttribute("aria-disabled", "true");
      blockedInput.placeholder = translateText(blockedReason, currentLanguage());
      const disabledSend = createIconButton({
        icon: "send",
        variant: "primary",
        ariaLabel: translateText("Send", currentLanguage()),
        className: "m-chat-send-btn",
      });
      disabledSend.disabled = true;
      row.append(blockedInput, disabledSend);
      composerBar.appendChild(row);
      return;
    }

    composerBar.classList.remove("is-blocked");

    if (windowOpen || isEvolution) {
      const row = document.createElement("div");
      row.className = "m-composer-row";
      ta.setValue(currentDraft);
      renderAttachmentsStrip();
      row.append(fileInput, attachBtn, ta.el, sendBtn);
      const disclaimer = document.createElement("p");
      disclaimer.className = "m-compose-disclaimer";
      disclaimer.textContent = translateText(
        "The system is not responsible for any suspicious or spam activity. If the number gets banned, neither the developer nor the company is held responsible.",
        currentLanguage(),
      );
      composerBar.append(attachmentsStrip, row, disclaimer);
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
    preloadLocationNames();
    const wl = activeDetail?.waitlist;
    const wlSub = [localizeLocationName(wl?.governorate), localizeLocationName(wl?.district)].filter(Boolean).join(" — ") || wl?.address || "";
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
    if (conv.cross_agent_warning?.active) {
      const ownerName = conv.cross_agent_warning.owner_agent?.name || conv.client_owner?.name || translateText("Other agent", curLang);
      const chip = document.createElement("span");
      chip.className = "m-meta-chip m-meta-chip--warning";
      chip.textContent = `${translateText("Client agent", curLang)}: ${ownerName}`;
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
            ? (targetMsg) => renderRichBubble(targetMsg, { contactName })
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

    const canClientTools = Boolean(conv.client_id && (!conv.cross_agent_warning?.active || canManageClients));
    if (canClientTools && onScheduleViewing) {
      body.appendChild(createListRow({
        leading: createIcon("clock"),
        title: translateText("Schedule viewing", curLang),
        variant: "settings",
        onClick: () => {
          sheet.close();
          onScheduleViewing(conv);
        },
      }));
    }
    if (canClientTools && onOpenClient) {
      body.appendChild(createListRow({
        leading: createIcon("clients"),
        title: translateText("Client profile", curLang),
        variant: "settings",
        onClick: () => {
          sheet.close();
          onOpenClient(conv);
        },
      }));
    }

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
      const wlLabel = [localizeLocationName(wl?.governorate), localizeLocationName(wl?.district)].filter(Boolean).join(" — ") || wl?.address || (wl?.budget_max ? `${Number(wl.budget_max).toLocaleString("en-US")} EGP` : "");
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

    const muted = isChatMuted(conv.id);
    body.appendChild(createListRow({
      leading: createIcon("bell"),
      title: muted
        ? (curLang === "ar" ? "إلغاء كتم المحادثة" : "Unmute notifications")
        : (curLang === "ar" ? "كتم إشعارات المحادثة" : "Mute notifications"),
      subtitle: muted ? (curLang === "ar" ? "مكتومة" : "Muted") : "",
      variant: "settings",
      onClick: () => {
        sheet.close();
        if (muted) {
          setMuted(conv.id, false);
        } else {
          const mList = document.createElement("div");
          mList.className = "m-action-sheet-list";
          let mSheet = null;
          const opts = [
            [curLang === "ar" ? "لمدة ساعة" : "For 1 hour", 3600_000],
            [curLang === "ar" ? "لمدة 8 ساعات" : "For 8 hours", 8 * 3600_000],
            [curLang === "ar" ? "دائماً" : "Always", "always"],
          ];
          for (const [lbl, dur] of opts) {
            mList.appendChild(createListRow({
              title: lbl,
              variant: "settings",
              onClick: () => { mSheet?.close(); setMuted(conv.id, dur); },
            }));
          }
          mSheet = createBottomSheet({
            title: curLang === "ar" ? "كتم الإشعارات" : "Mute notifications",
            content: mList,
            returnFocusTo: header.moreBtn,
          });
          mSheet.open();
        }
      },
    }));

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
    const curLang = currentLanguage();
    const rawPhone = String(contact.phone || "").trim();
    const hasRealPhone = /^\d{7,13}$/.test(rawPhone);
    const isRawId = (v) => { const s = String(v || "").trim(); return Boolean(s && (s.startsWith("lid:") || /^WA-ID\s*\(/i.test(s) || /^EG\./i.test(s) || /^\d{14,}$/.test(s))); };
    const extractId = (v) => { const s = String(v || "").trim(); if (s.startsWith("lid:")) return s.split(":").slice(2).join(":") || s; const m = /^WA-ID\s*\(([^)]+)\)$/i.exec(s); return m ? m[1].trim() : s; };
    const cleanName = String(contact.name || "").trim();
    const name = (cleanName && !isRawId(cleanName)) ? cleanName : (hasRealPhone ? `+${rawPhone}` : translateText("No phone number", curLang));
    const subParts = [];
    if (hasRealPhone) subParts.push(`+${rawPhone}`);
    else {
      const rid = extractId(rawPhone || contact.label || cleanName);
      subParts.push(rid ? `${translateText("No phone number", curLang)} · ${rid}` : translateText("No phone number", curLang));
    }
    if (conv.cross_agent_warning?.active) {
      const warnOwner = conv.cross_agent_warning.owner_agent?.name || conv.client_owner?.name;
      if (warnOwner) subParts.push(`${translateText("Client agent", curLang)}: ${warnOwner}`);
    }

    header.setTitle(name);
    header.setAvatar?.({ name, phone: contact.phone, src: contact.avatar_url || "" });
    header.setSubtitle(subParts.join(" · "));
    viewingBtn.hidden = !(onScheduleViewing && conv.client_id && (!conv.cross_agent_warning?.active || canManageClients));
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
    window.dispatchEvent(new CustomEvent("mm:viewing-bubble-dock-refresh"));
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

  let scrolledUpNewCount = 0;
  const newMsgsPill = document.createElement("button");
  newMsgsPill.type = "button";
  newMsgsPill.className = "nt-new-msgs-pill";
  newMsgsPill.hidden = true;
  newMsgsPill.addEventListener("click", () => {
    scrolledUpNewCount = 0;
    newMsgsPill.hidden = true;
    scrollToBottom(true);
  });
  msgsScroll.appendChild(newMsgsPill);

  msgsScroll.addEventListener("scroll", () => {
    if (msgsScroll.scrollHeight - msgsScroll.scrollTop - msgsScroll.clientHeight <= 100 && scrolledUpNewCount > 0) {
      scrolledUpNewCount = 0;
      newMsgsPill.hidden = true;
    }
  }, { passive: true });

  function showNewMessagesPill(delta = 1) {
    scrolledUpNewCount += Math.max(1, Number(delta) || 1);
    const ar = currentLanguage() === "ar";
    newMsgsPill.textContent = ar
      ? `${scrolledUpNewCount} رسائل جديدة ↓`
      : `${scrolledUpNewCount} new message${scrolledUpNewCount === 1 ? "" : "s"} ↓`;
    newMsgsPill.hidden = false;
  }

  function isAtBottom() {
    return msgsScroll.scrollHeight - msgsScroll.scrollTop - msgsScroll.clientHeight <= 100;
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
    isAtBottom,
    showNewMessagesPill,
    setDraft(d) {
      currentDraft = d || "";
      if (ta && typeof ta.setValue === "function") {
        ta.setValue(currentDraft);
      }
      syncSendVisibility();
    },
    setDraftAttachments(att) {
      attachedFiles = Array.isArray(att?.files) ? [...att.files] : [];
      propertyForward = att?.propertyCode && Array.isArray(att?.propertyMedia) && att.propertyMedia.length
        ? { code: String(att.propertyCode), media: [...att.propertyMedia] }
        : { code: "", media: [] };
      renderAttachmentsStrip();
    },
    getDraftAttachments() {
      return {
        files: [...attachedFiles],
        propertyCode: propertyForward.code,
        propertyMedia: [...propertyForward.media],
      };
    },
    focusComposer() {
      ta?.el?.focus?.();
    },
    getDraft: () => currentDraft,
    destroy() {
      attachedFiles = [];
      revokeUnusedPreviews();
      document.body.classList.remove("m-chat-detail-open");
      offlineBanner.destroy();
      root.remove();
    },
  };
}
