/**
 * CoreCRM Incoming-Message Notifications
 * Single-module coordinator for in-app toasts, Service Worker system notifications,
 * document title / app badges, optional Web Audio chime + vibration, per-chat mute,
 * BroadcastChannel multi-tab dedupe, and user preferences.
 *
 * Pure DOM (no innerHTML with message content), logical CSS properties, RTL-safe.
 */
import { api, has, toast } from "./api.js";
import { openWhatsAppWithDraft } from "./routing.js";
import { currentLanguage, translateText } from "./i18n.js";
import { createAvatar } from "./components/Avatar.js";
import { createIcon } from "./components/icons.js";
import { createSwitch } from "./components/Switch.js";
import { createButton } from "./components/Button.js";
import { createBottomSheet } from "./components/BottomSheet.js";
import { createListRow } from "./components/ListRow.js";
import { isMobileViewport, isRtlDir } from "./components/state.js";

export const DEFAULT_PREFS = Object.freeze({
  in_app: true,
  system: true,
  sound: false,
  show_preview: true,
  dnd: false,
  muted_chats: {},
});

const MAX_VISIBLE_TOASTS = 3;
const AUTO_DISMISS_MS = 6000;
const SOUND_THROTTLE_MS = 3000;
const MAX_SEEN_IDS = 1000;
const SUMMARY_THRESHOLD = 3;
const CHANNEL_NAME = "corecrm-notifications";
const PREFS_STORAGE_PREFIX = "mm.notif_prefs.v1:";
const SOFT_PROMPT_STORAGE_PREFIX = "mm.notif_prompted.v1:";

const TAB_ID = `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;

// Module state
let appCtx = null;
let userCode = "";
let baseTitle = "CoreCRM";
let prefs = { ...DEFAULT_PREFS, muted_chats: {} };
let seenMessageIds = new Set();
let baselineHydrated = false;
let seenEventIds = new Set();
let eventsBaselineHydrated = false;
let unreadTotal = 0;
let lastSoundAt = 0;
let audioCtx = null;
let bc = null;
let lastFocusTs = 0;
let peerFocusedTab = { tabId: null, ts: 0 };
let activeChat = null; // { chatId, isAtBottom, onNewWhileScrolledUp, onMarkRead }
let containerEl = null;
let softPromptEl = null;
let toastMap = new Map(); // key (chatId or "summary") -> toastState
let overflowQueue = []; // array of toastState beyond MAX_VISIBLE_TOASTS
let activeSystemNotifs = new Map(); // key (chatId or "summary") -> direct Notification instance
let overflowRowEl = null;
let listenersAbort = null;
let typingPollTimer = null;

function nowMs() {
  return Date.now();
}

function lang() {
  const docLang = typeof document !== "undefined" ? document.documentElement?.lang : "";
  return docLang || appCtx?.state?.user?.language || currentLanguage() || "en";
}

function tr(en, ar) {
  return lang() === "ar" ? ar : translateText(en, lang());
}

function prefsStorageKey(code = userCode) {
  return `${PREFS_STORAGE_PREFIX}${code || "anon"}`;
}

function promptStorageKey(code = userCode) {
  return `${SOFT_PROMPT_STORAGE_PREFIX}${code || "anon"}`;
}

function normalizePrefs(raw) {
  const src = raw && typeof raw === "object" ? raw : {};
  const muted = {};
  if (src.muted_chats && typeof src.muted_chats === "object") {
    for (const [k, v] of Object.entries(src.muted_chats)) {
      if (v === "always" || v === true) muted[String(k)] = "always";
      else if (typeof v === "string" && v) muted[String(k)] = v;
    }
  }
  return {
    in_app: typeof src.in_app === "boolean" ? src.in_app : DEFAULT_PREFS.in_app,
    system: typeof src.system === "boolean" ? src.system : DEFAULT_PREFS.system,
    sound: typeof src.sound === "boolean" ? src.sound : DEFAULT_PREFS.sound,
    show_preview: typeof src.show_preview === "boolean" ? src.show_preview : DEFAULT_PREFS.show_preview,
    dnd: typeof src.dnd === "boolean" ? src.dnd : DEFAULT_PREFS.dnd,
    muted_chats: muted,
  };
}

function loadLocalPrefs(code) {
  try {
    const raw = globalThis.localStorage?.getItem(prefsStorageKey(code));
    if (raw) return normalizePrefs(JSON.parse(raw));
  } catch { /* ignore */ }
  return null;
}

function saveLocalPrefs(code, next) {
  try {
    globalThis.localStorage?.setItem(prefsStorageKey(code), JSON.stringify(next));
  } catch { /* ignore */ }
}

export function getNotificationSettings() {
  return normalizePrefs(prefs);
}

export async function updateNotificationSettings(patch, { persistServer = true } = {}) {
  const merged = normalizePrefs({
    ...prefs,
    ...(patch || {}),
    muted_chats: patch && "muted_chats" in patch ? patch.muted_chats : prefs.muted_chats,
  });
  prefs = merged;
  if (userCode) saveLocalPrefs(userCode, merged);
  if (appCtx?.state?.user) {
    appCtx.state.user = { ...appCtx.state.user, notification_settings: merged };
  }
  postChannel({ type: "prefs_updated", prefs: merged });
  if (persistServer && userCode) {
    try {
      const res = await api("/auth/notifications", { method: "PATCH", body: merged });
      if (res?.notification_settings) {
        prefs = normalizePrefs(res.notification_settings);
        saveLocalPrefs(userCode, prefs);
      }
    } catch { /* offline fallback already stored in localStorage */ }
  }
  return getNotificationSettings();
}

export function isChatMuted(chatId, refNow = nowMs()) {
  if (chatId == null) return false;
  const val = prefs.muted_chats?.[String(chatId)];
  if (!val) return false;
  if (val === "always" || val === true) return true;
  const until = Date.parse(val);
  if (!Number.isFinite(until)) return false;
  if (until <= refNow) {
    // Expired mute; prune silently
    const nextMuted = { ...prefs.muted_chats };
    delete nextMuted[String(chatId)];
    prefs = { ...prefs, muted_chats: nextMuted };
    if (userCode) saveLocalPrefs(userCode, prefs);
    return false;
  }
  return true;
}

export async function setMuted(chatId, duration = "always") {
  if (chatId == null) return getNotificationSettings();
  const key = String(chatId);
  const nextMuted = { ...(prefs.muted_chats || {}) };
  if (duration === false || duration === null || duration === 0 || duration === "unmute") {
    delete nextMuted[key];
  } else if (duration === "always" || duration === true) {
    nextMuted[key] = "always";
  } else if (typeof duration === "number" && duration > 0) {
    nextMuted[key] = new Date(nowMs() + duration).toISOString();
  } else if (typeof duration === "string") {
    nextMuted[key] = duration;
  }
  if (nextMuted[key]) {
    dismissForChat(chatId, { read: false });
  }
  return updateNotificationSettings({ muted_chats: nextMuted });
}

export function formatDuration(seconds) {
  const s = Math.max(0, Math.round(Number(seconds) || 0));
  const m = Math.floor(s / 60);
  const rem = s % 60;
  return `${m}:${String(rem).padStart(2, "0")}`;
}

export function formatMessagePreview(msg, { showPreview = prefs.show_preview } = {}) {
  if (!showPreview) {
    return tr("New message", "رسالة جديدة");
  }
  const type = String(msg?.type || msg?.msg_type || "text").toLowerCase();
  const body = String(msg?.body || "").trim();
  if (type === "image" || type === "sticker") {
    const lbl = type === "sticker" ? tr("Sticker", "ملصق") : tr("Photo", "صورة");
    return body ? `📷 ${lbl}: ${body}` : `📷 ${lbl}`;
  }
  if (type === "video") {
    const lbl = tr("Video", "فيديو");
    return body ? `🎥 ${lbl}: ${body}` : `🎥 ${lbl}`;
  }
  if (type === "audio" || type === "voice" || type === "ptt") {
    const lbl = tr("Voice", "رسالة صوتية");
    const dur = msg?.media_duration ? ` ${formatDuration(msg.media_duration)}` : "";
    return `🎤 ${lbl}${dur}`;
  }
  if (type === "document") {
    const name = String(msg?.media_filename || "").trim() || tr("Document", "ملف");
    return `📄 ${name}`;
  }
  if (type === "location") {
    return `📍 ${tr("Location", "موقع")}`;
  }
  if (msg?.link_domain && (!body || /^https?:\/\/\S+$/i.test(body))) {
    return `🔗 ${msg.link_domain}`;
  }
  if (body) {
    return body.length > 140 ? `${body.slice(0, 140)}…` : body;
  }
  return tr("New message", "رسالة جديدة");
}

function formatToastTime(isoStr) {
  if (!isoStr) return tr("now", "الآن");
  const dt = new Date(isoStr);
  if (Number.isNaN(dt.getTime())) return tr("now", "الآن");
  if (Math.abs(nowMs() - dt.getTime()) < 60_000) {
    return tr("now", "الآن");
  }
  try {
    return dt.toLocaleTimeString(lang() === "ar" ? "ar-EG-u-nu-latn" : "en-GB", {
      hour: "2-digit",
      minute: "2-digit",
      hour12: false,
      timeZone: "Africa/Cairo",
    });
  } catch {
    return dt.toISOString().slice(11, 16);
  }
}

function markSeen(messageId) {
  if (messageId == null || messageId === "") return false;
  const key = String(messageId);
  if (seenMessageIds.has(key)) return false;
  seenMessageIds.add(key);
  if (seenMessageIds.size > MAX_SEEN_IDS) {
    const first = seenMessageIds.values().next().value;
    if (first !== undefined) seenMessageIds.delete(first);
  }
  return true;
}

function isTabVisible() {
  if (typeof document === "undefined") return true;
  return document.visibilityState === "visible";
}

function isTabFocused() {
  if (typeof document === "undefined") return true;
  if (document.visibilityState !== "visible") return false;
  if (typeof document.hasFocus === "function") return document.hasFocus();
  return true;
}

function shouldThisTabShowToast() {
  if (!isTabVisible()) return false;
  if (isTabFocused()) return true;
  // If another tab was focused more recently than us, defer to it
  if (peerFocusedTab.tabId && peerFocusedTab.tabId !== TAB_ID && peerFocusedTab.ts > lastFocusTs) {
    return false;
  }
  return true;
}

function isUserTypingElsewhere() {
  if (typeof document === "undefined") return false;
  const ae = document.activeElement;
  if (!ae || (containerEl && containerEl.contains(ae))) return false;
  const tag = String(ae.tagName || "").toUpperCase();
  if (tag === "TEXTAREA" || ae.isContentEditable) return true;
  if (tag === "INPUT") {
    const t = String(ae.type || "text").toLowerCase();
    return !["checkbox", "radio", "button", "submit", "reset", "range", "color", "file"].includes(t);
  }
  return false;
}

function prefersReducedMotion() {
  try {
    return Boolean(globalThis.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches);
  } catch {
    return false;
  }
}

function postChannel(payload) {
  try {
    bc?.postMessage({ ...payload, sender: TAB_ID, ts: nowMs() });
  } catch { /* ignore */ }
}

function playSoundAndVibrate() {
  if (!prefs.sound || prefs.dnd) return;
  const now = nowMs();
  if (now - lastSoundAt < SOUND_THROTTLE_MS) return;
  lastSoundAt = now;
  try {
    const Ctx = globalThis.AudioContext || globalThis.webkitAudioContext;
    if (Ctx) {
      if (!audioCtx) audioCtx = new Ctx();
      if (audioCtx.state === "suspended") audioCtx.resume().catch(() => {});
      const t0 = audioCtx.currentTime;
      const gain = audioCtx.createGain();
      gain.gain.setValueAtTime(0.0001, t0);
      gain.gain.exponentialRampToValueAtTime(0.06, t0 + 0.02);
      gain.gain.exponentialRampToValueAtTime(0.0001, t0 + 0.28);
      gain.connect(audioCtx.destination);
      const osc = audioCtx.createOscillator();
      osc.type = "sine";
      osc.frequency.setValueAtTime(587.33, t0); // D5
      osc.frequency.setValueAtTime(880.0, t0 + 0.09); // A5
      osc.connect(gain);
      osc.start(t0);
      osc.stop(t0 + 0.3);
    }
  } catch { /* audio autoplay blocked or unavailable */ }
  try {
    if (isMobileViewport() && typeof navigator !== "undefined" && typeof navigator.vibrate === "function") {
      navigator.vibrate(40);
    }
  } catch { /* ignore */ }
}

async function closeSystemNotification(chatId) {
  const key = String(chatId);
  const direct = activeSystemNotifs.get(key);
  if (direct) {
    activeSystemNotifs.delete(key);
    try { direct.close?.(); } catch { /* ignore */ }
  }
  try {
    if (typeof navigator === "undefined" || !navigator.serviceWorker?.ready) return;
    const reg = await navigator.serviceWorker.ready;
    const list = await reg.getNotifications({ tag: `chat-${chatId}` });
    list.forEach((n) => n.close());
  } catch { /* ignore */ }
}

async function showSystemNotification({ chatId, agentCode = "", title, body, icon }) {
  if (!prefs.system || prefs.dnd) return;
  if (typeof globalThis.Notification === "undefined") return;
  if (globalThis.Notification.permission !== "granted") return;
  const tag = chatId === "summary" ? "chat-summary" : `chat-${chatId}`;
  const query = agentCode ? `?agent=${encodeURIComponent(agentCode)}` : "";
  const options = {
    body,
    icon: icon || "/static/img/icon-192.png",
    badge: "/static/img/icon-192.png",
    tag,
    renotify: true,
    silent: !prefs.sound,
    dir: lang() === "ar" ? "rtl" : "auto",
    data: { chatId, agentCode, url: chatId === "summary" ? "/#whatsapp" : `/#whatsapp/${chatId}${query}` },
  };
  try {
    if (typeof navigator !== "undefined" && navigator.serviceWorker?.ready) {
      const reg = await navigator.serviceWorker.ready;
      if (typeof reg.showNotification === "function") {
        await reg.showNotification(title, options);
        return;
      }
    }
  } catch { /* fallback below */ }
  try {
    const key = String(chatId);
    const prev = activeSystemNotifs.get(key);
    if (prev) {
      try { prev.close?.(); } catch { /* ignore */ }
    }
    const n = new globalThis.Notification(title, options);
    activeSystemNotifs.set(key, n);
    n.onclose = () => {
      if (activeSystemNotifs.get(key) === n) activeSystemNotifs.delete(key);
    };
    n.onclick = () => {
      try { globalThis.focus?.(); } catch { /* ignore */ }
      if (chatId && chatId !== "summary") openChatFromNotification(chatId, agentCode);
      n.close();
    };
  } catch { /* ignore */ }
}

export async function requestSystemPermission() {
  if (typeof globalThis.Notification === "undefined") return "unsupported";
  if (globalThis.Notification.permission === "granted") return "granted";
  if (globalThis.Notification.permission === "denied") return "denied";
  try {
    const result = await globalThis.Notification.requestPermission();
    return result;
  } catch {
    return "default";
  }
}

export function getSystemPermissionState() {
  if (typeof globalThis.Notification === "undefined") return "unsupported";
  return globalThis.Notification.permission || "default";
}

export function promptPermissionIfAppropriate() {
  if (typeof document === "undefined" || !userCode) return;
  if (!prefs.system || prefs.dnd) return;
  if (getSystemPermissionState() !== "default") return;
  try {
    if (globalThis.localStorage?.getItem(promptStorageKey(userCode))) return;
  } catch { /* ignore */ }
  if (softPromptEl?.isConnected) return;

  const host = ensureContainer();
  if (!host) return;

  const card = document.createElement("div");
  card.className = "nt-soft-prompt";
  card.setAttribute("role", "region");
  card.setAttribute("aria-label", tr("System notifications", "إشعارات النظام"));

  const text = document.createElement("div");
  text.className = "nt-soft-prompt-text";
  text.setAttribute("dir", "auto");
  text.textContent = tr(
    "Get notified of new messages even when this tab is in the background?",
    "هل تريد تلقي إشعارات بالرسائل الجديدة حتى عندما تكون الصفحة في الخلفية؟",
  );

  const actions = document.createElement("div");
  actions.className = "nt-soft-prompt-actions";

  const enableBtn = createButton({
    label: tr("Enable", "تفعيل"),
    variant: "primary",
    size: "sm",
    onClick: async () => {
      try { globalThis.localStorage?.setItem(promptStorageKey(userCode), "1"); } catch { /* ignore */ }
      card.remove();
      softPromptEl = null;
      await requestSystemPermission();
    },
  });
  const laterBtn = createButton({
    label: tr("Not now", "ليس الآن"),
    variant: "ghost",
    size: "sm",
    onClick: () => {
      try { globalThis.localStorage?.setItem(promptStorageKey(userCode), "1"); } catch { /* ignore */ }
      card.remove();
      softPromptEl = null;
    },
  });
  actions.append(enableBtn, laterBtn);
  card.append(text, actions);
  host.appendChild(card);
  softPromptEl = card;
}

export function syncUnreadBadge(totalUnread) {
  const n = Math.max(0, Number(totalUnread) || 0);
  unreadTotal = n;
  if (typeof document !== "undefined") {
    const cleanBase = String(baseTitle || "CoreCRM").replace(/^\(\d+\+?\)\s*/, "");
    document.title = n > 0 ? `(${n > 99 ? "99+" : n}) ${cleanBase}` : cleanBase;
    const navLink = document.querySelector('#main-nav a[data-nav="whatsapp"]');
    if (navLink) {
      let badge = navLink.querySelector(".nt-nav-badge");
      if (n > 0) {
        if (!badge) {
          badge = document.createElement("span");
          badge.className = "count nt-nav-badge";
          navLink.appendChild(badge);
        }
        badge.textContent = n > 99 ? "99+" : String(n);
      } else if (badge) {
        badge.remove();
      }
    }
  }
  try {
    if (typeof navigator !== "undefined") {
      if (n > 0 && typeof navigator.setAppBadge === "function") {
        navigator.setAppBadge(n).catch?.(() => {});
      } else if (n === 0 && typeof navigator.clearAppBadge === "function") {
        navigator.clearAppBadge().catch?.(() => {});
      }
    }
  } catch { /* ignore */ }
}

function ensureContainer() {
  if (typeof document === "undefined") return null;
  if (containerEl && containerEl.isConnected) return containerEl;
  containerEl = document.getElementById("nt-stack");
  if (!containerEl) {
    containerEl = document.createElement("div");
    containerEl.id = "nt-stack";
    containerEl.className = "nt-stack";
    containerEl.setAttribute("role", "status");
    containerEl.setAttribute("aria-live", "polite");
    containerEl.setAttribute("aria-atomic", "false");
    document.body.appendChild(containerEl);
  }
  return containerEl;
}

function openChatFromNotification(chatId, agentCode = "") {
  dismissForChat(chatId, { read: true });
  if (typeof location !== "undefined") {
    const query = agentCode ? `?agent=${encodeURIComponent(agentCode)}` : "";
    const targetHash = `#whatsapp/${chatId}${query}`;
    if (location.hash !== targetHash) {
      location.hash = targetHash;
    } else {
      window.dispatchEvent(new CustomEvent("mm:wa-subroute", { detail: { param: `${chatId}${query}` } }));
    }
  }
}

async function markChatReadFromToast(chatId, agentCode = "") {
  dismissForChat(chatId, { read: true });
  const query = agentCode ? `?agent=${encodeURIComponent(agentCode)}` : "";
  try {
    await api(`/whatsapp/conversations/${chatId}/read${query}`, { method: "POST", body: {} });
  } catch { /* ignore */ }
}

function openMuteActionsSheet(chatId, contactName, returnFocusEl, agentCode = "") {
  const items = [
    { label: tr("Mark as read", "تحديد كمقروءة"), action: () => markChatReadFromToast(chatId, agentCode) },
    { label: tr("Mute for 1 hour", "كتم لمدة ساعة"), action: () => setMuted(chatId, 3600_000) },
    { label: tr("Mute for 8 hours", "كتم لمدة 8 ساعات"), action: () => setMuted(chatId, 8 * 3600_000) },
    { label: tr("Mute always", "كتم دائماً"), action: () => setMuted(chatId, "always") },
  ];
  const body = document.createElement("div");
  body.className = "m-action-sheet-list";
  let sheet = null;
  for (const it of items) {
    body.appendChild(createListRow({
      title: it.label,
      variant: "settings",
      onClick: () => {
        sheet?.close();
        it.action();
      },
    }));
  }
  sheet = createBottomSheet({
    title: contactName || tr("Chat options", "خيارات المحادثة"),
    content: body,
    returnFocusTo: returnFocusEl,
  });
  sheet.open();
}

function updateOverflowRow() {
  const host = ensureContainer();
  if (!host) return;
  if (overflowQueue.length === 0) {
    overflowRowEl?.remove();
    overflowRowEl = null;
    return;
  }
  if (!overflowRowEl) {
    overflowRowEl = document.createElement("button");
    overflowRowEl.type = "button";
    overflowRowEl.className = "nt-overflow-row";
    overflowRowEl.addEventListener("click", () => {
      document.getElementById("notif-bell-btn")?.click();
    });
    host.appendChild(overflowRowEl);
  }
  const n = overflowQueue.length;
  overflowRowEl.textContent = lang() === "ar" ? `+${n} رسائل أخرى` : `+${n} more`;
  host.appendChild(overflowRowEl);
}

function stopToastTimer(entry) {
  if (entry.timer) {
    clearTimeout(entry.timer);
    entry.timer = null;
  }
  if (entry.startedAt) {
    const elapsed = nowMs() - entry.startedAt;
    entry.remainingMs = Math.max(0, entry.remainingMs - elapsed);
    entry.startedAt = 0;
  }
  entry.progressEl?.classList.add("is-paused");
}

function startToastTimer(entry, reset = false) {
  if (reset) entry.remainingMs = AUTO_DISMISS_MS;
  if (entry.timer) clearTimeout(entry.timer);
  entry.timer = null;
  if (entry.paused || isUserTypingElsewhere()) {
    entry.progressEl?.classList.add("is-paused");
    return;
  }
  entry.startedAt = nowMs();
  if (entry.progressEl && !prefersReducedMotion()) {
    entry.progressEl.classList.remove("is-paused");
    entry.progressEl.style.transition = "none";
    const ratio = Math.max(0, Math.min(1, entry.remainingMs / AUTO_DISMISS_MS));
    entry.progressEl.style.transform = `scaleX(${ratio})`;
    void entry.progressEl.offsetWidth;
    entry.progressEl.style.transition = `transform ${entry.remainingMs}ms linear`;
    entry.progressEl.style.transform = "scaleX(0)";
  }
  entry.timer = setTimeout(() => {
    if (entry.paused || isUserTypingElsewhere()) {
      entry.remainingMs = 1500;
      startToastTimer(entry, false);
      return;
    }
    removeToast(entry.key);
  }, Math.max(200, entry.remainingMs));
}

function removeToast(key, { immediate = false } = {}) {
  const k = String(key);
  const entry = toastMap.get(k);
  if (!entry) {
    const idx = overflowQueue.findIndex((x) => x.key === k);
    if (idx >= 0) {
      overflowQueue.splice(idx, 1);
      updateOverflowRow();
    }
    return;
  }
  stopToastTimer(entry);
  toastMap.delete(k);
  const el = entry.el;
  const finish = () => {
    el?.remove();
    promoteOverflow();
  };
  if (immediate || prefersReducedMotion() || !el) {
    finish();
  } else {
    el.classList.add("is-leaving");
    setTimeout(finish, 155);
  }
}

function promoteOverflow() {
  while (toastMap.size < MAX_VISIBLE_TOASTS && overflowQueue.length > 0) {
    const next = overflowQueue.shift();
    if (next) mountToastEntry(next);
  }
  updateOverflowRow();
}

function attachSwipeDismiss(el, key) {
  let startX = 0;
  let startY = 0;
  let dx = 0;
  let dy = 0;
  let tracking = false;
  let longPressTimer = null;

  el.addEventListener("pointerdown", (ev) => {
    if (ev.target.closest("button")) return;
    tracking = true;
    startX = ev.clientX;
    startY = ev.clientY;
    dx = 0;
    dy = 0;
    const entry = toastMap.get(key);
    if (entry) {
      entry.paused = true;
      stopToastTimer(entry);
    }
    if (ev.pointerType === "touch" && key !== "summary") {
      longPressTimer = setTimeout(() => {
        tracking = false;
        const cur = toastMap.get(key);
        if (cur) openMuteActionsSheet(cur.chatId, cur.contactName, el, cur.agentCode || "");
      }, 480);
    }
  });

  el.addEventListener("pointermove", (ev) => {
    if (!tracking) return;
    dx = ev.clientX - startX;
    dy = ev.clientY - startY;
    if (Math.abs(dx) > 8 || Math.abs(dy) > 8) {
      clearTimeout(longPressTimer);
    }
    const rtl = isRtlDir();
    const towardEnd = rtl ? dx < 0 : dx > 0;
    if (Math.abs(dy) > Math.abs(dx) && dy < 0) {
      el.style.transform = `translate3d(0, ${dy}px, 0)`;
      el.style.opacity = String(Math.max(0.2, 1 + dy / 100));
    } else if (towardEnd) {
      el.style.transform = `translate3d(${dx}px, 0, 0)`;
      el.style.opacity = String(Math.max(0.2, 1 - Math.abs(dx) / 180));
    }
  });

  const endSwipe = () => {
    clearTimeout(longPressTimer);
    if (!tracking) return;
    tracking = false;
    const rtl = isRtlDir();
    const dismissHorizontal = rtl ? dx < -70 : dx > 70;
    const dismissUp = dy < -45;
    if (dismissHorizontal || dismissUp) {
      removeToast(key);
      return;
    }
    el.style.transform = "";
    el.style.opacity = "";
    const entry = toastMap.get(key);
    if (entry) {
      entry.paused = false;
      startToastTimer(entry, false);
    }
  };
  el.addEventListener("pointerup", endSwipe);
  el.addEventListener("pointercancel", endSwipe);
}

function buildToastElement(entry) {
  const card = document.createElement("div");
  card.className = "nt-toast";
  card.tabIndex = 0;
  card.dataset.chatId = String(entry.chatId);
  card.setAttribute("role", "group");
  card.setAttribute("aria-label", entry.contactName || tr("New message", "رسالة جديدة"));

  const mainBtn = document.createElement("div");
  mainBtn.className = "nt-toast-main";

  const av = createAvatar({
    name: entry.contactName || "?",
    phone: entry.contactPhone || "",
    src: entry.avatarUrl || "",
    size: 36,
    className: "nt-toast-avatar",
  });

  const bodyCol = document.createElement("div");
  bodyCol.className = "nt-toast-body";

  const headRow = document.createElement("div");
  headRow.className = "nt-toast-head";

  const nameEl = document.createElement("strong");
  nameEl.className = "nt-toast-name";
  nameEl.setAttribute("dir", "auto");
  nameEl.textContent = entry.contactName || tr("New message", "رسالة جديدة");

  const metaWrap = document.createElement("span");
  metaWrap.className = "nt-toast-meta";

  const timeEl = document.createElement("span");
  timeEl.className = "nt-toast-time";
  timeEl.textContent = formatToastTime(entry.timestamp);

  const countEl = document.createElement("span");
  countEl.className = "nt-toast-count";
  if (entry.count > 1) {
    countEl.textContent = String(entry.count);
  } else {
    countEl.hidden = true;
  }

  metaWrap.append(countEl, timeEl);
  headRow.append(nameEl, metaWrap);

  if (entry.channelLabel) {
    const chEl = document.createElement("div");
    chEl.className = "nt-toast-channel";
    chEl.setAttribute("dir", "auto");
    chEl.textContent = entry.channelLabel;
    bodyCol.append(headRow, chEl);
  } else {
    bodyCol.append(headRow);
  }

  const previewEl = document.createElement("div");
  previewEl.className = "nt-toast-preview";
  previewEl.setAttribute("dir", "auto");
  previewEl.textContent = entry.preview;
  bodyCol.appendChild(previewEl);

  mainBtn.append(av, bodyCol);

  const closeBtn = document.createElement("button");
  closeBtn.type = "button";
  closeBtn.className = "nt-toast-close";
  closeBtn.setAttribute("aria-label", lang() === "ar" ? "إغلاق الإشعار" : "Dismiss notification");
  closeBtn.appendChild(createIcon("close"));
  closeBtn.addEventListener("click", (ev) => {
    ev.stopPropagation();
    removeToast(entry.key);
  });

  const row = document.createElement("div");
  row.className = "nt-toast-row";
  row.append(mainBtn, closeBtn);
  card.appendChild(row);

  if (entry.kind === "activity") {
    if (entry.actions?.length) {
      const bar = document.createElement("div");
      bar.className = "nt-toast-actions is-always-visible";
      for (const act of entry.actions) {
        const b = document.createElement("button");
        b.type = "button";
        b.className = `nt-toast-action-btn${act.primary ? " is-primary" : ""}`;
        b.textContent = act.label;
        b.addEventListener("click", (ev) => {
          ev.stopPropagation();
          removeToast(entry.key);
          act.onClick?.();
        });
        bar.appendChild(b);
      }
      card.appendChild(bar);
    }
  } else if (entry.chatId !== "summary") {
    const actionsBar = document.createElement("div");
    actionsBar.className = "nt-toast-actions";

    const readBtn = document.createElement("button");
    readBtn.type = "button";
    readBtn.className = "nt-toast-action-btn";
    readBtn.textContent = tr("Mark as read", "تحديد كمقروءة");
    readBtn.addEventListener("click", (ev) => {
      ev.stopPropagation();
      markChatReadFromToast(entry.chatId, entry.agentCode || "");
    });

    const mute1hBtn = document.createElement("button");
    mute1hBtn.type = "button";
    mute1hBtn.className = "nt-toast-action-btn";
    mute1hBtn.textContent = tr("Mute 1h", "كتم ساعة");
    mute1hBtn.addEventListener("click", (ev) => {
      ev.stopPropagation();
      setMuted(entry.chatId, 3600_000);
    });

    const mute8hBtn = document.createElement("button");
    mute8hBtn.type = "button";
    mute8hBtn.className = "nt-toast-action-btn";
    mute8hBtn.textContent = tr("Mute 8h", "كتم 8س");
    mute8hBtn.addEventListener("click", (ev) => {
      ev.stopPropagation();
      setMuted(entry.chatId, 8 * 3600_000);
    });

    const muteAllBtn = document.createElement("button");
    muteAllBtn.type = "button";
    muteAllBtn.className = "nt-toast-action-btn";
    muteAllBtn.textContent = tr("Mute always", "كتم دائماً");
    muteAllBtn.addEventListener("click", (ev) => {
      ev.stopPropagation();
      setMuted(entry.chatId, "always");
    });

    actionsBar.append(readBtn, mute1hBtn, mute8hBtn, muteAllBtn);
    card.appendChild(actionsBar);
  }

  const progress = document.createElement("div");
  progress.className = "nt-toast-progress";
  progress.setAttribute("aria-hidden", "true");
  card.appendChild(progress);

  card.addEventListener("click", (ev) => {
    if (ev.target.closest("button")) return;
    if (entry.chatId === "summary") {
      removeToast(entry.key);
      if (typeof location !== "undefined") location.hash = "#whatsapp";
    } else {
      entry.kind === "activity" ? (removeToast(entry.key), entry.onOpen?.()) : openChatFromNotification(entry.chatId, entry.agentCode || "");
    }
  });

  card.addEventListener("keydown", (ev) => {
    if (ev.key === "Escape") {
      ev.preventDefault();
      removeToast(entry.key);
    } else if (ev.key === "Enter" || ev.key === " ") {
      if (ev.target.closest("button")) return;
      ev.preventDefault();
      if (entry.chatId === "summary") {
        removeToast(entry.key);
        if (typeof location !== "undefined") location.hash = "#whatsapp";
      } else {
        entry.kind === "activity" ? (removeToast(entry.key), entry.onOpen?.()) : openChatFromNotification(entry.chatId, entry.agentCode || "");
      }
    }
  });

  card.addEventListener("mouseenter", () => {
    entry.paused = true;
    stopToastTimer(entry);
  });
  card.addEventListener("mouseleave", () => {
    entry.paused = false;
    startToastTimer(entry, false);
  });
  card.addEventListener("focusin", () => {
    entry.paused = true;
    stopToastTimer(entry);
  });
  card.addEventListener("focusout", () => {
    if (!card.contains(document.activeElement)) {
      entry.paused = false;
      startToastTimer(entry, false);
    }
  });

  attachSwipeDismiss(card, entry.key);

  entry.el = card;
  entry.previewEl = previewEl;
  entry.timeEl = timeEl;
  entry.countEl = countEl;
  entry.progressEl = progress;
  return card;
}

function mountToastEntry(entry) {
  const host = ensureContainer();
  if (!host) return;
  const el = buildToastElement(entry);
  toastMap.set(entry.key, entry);
  // Newest on top
  host.insertBefore(el, host.firstChild);
  startToastTimer(entry, true);
  updateOverflowRow();
}

function upsertInAppToast(entryData) {
  const key = String(entryData.chatId);
  const existing = toastMap.get(key);
  if (existing) {
    existing.count += entryData.increment || 1;
    existing.preview = entryData.preview;
    existing.timestamp = entryData.timestamp;
    if (existing.previewEl) existing.previewEl.textContent = existing.preview;
    if (existing.timeEl) existing.timeEl.textContent = formatToastTime(existing.timestamp);
    if (existing.countEl) {
      existing.countEl.hidden = existing.count <= 1;
      existing.countEl.textContent = String(existing.count);
    }
    // Move updated toast to top
    if (containerEl && existing.el && containerEl.firstChild !== existing.el) {
      containerEl.insertBefore(existing.el, containerEl.firstChild);
    }
    startToastTimer(existing, true);
    return;
  }

  // Check overflow queue for same chat
  const queued = overflowQueue.find((x) => x.key === key);
  if (queued) {
    queued.count += entryData.increment || 1;
    queued.preview = entryData.preview;
    queued.timestamp = entryData.timestamp;
    updateOverflowRow();
    return;
  }

  const entry = {
    key,
    chatId: entryData.chatId,
    kind: entryData.kind || "chat",
    actions: entryData.actions || null,
    onOpen: entryData.onOpen || null,
    agentCode: entryData.agentCode || "",
    contactName: entryData.contactName,
    contactPhone: entryData.contactPhone || "",
    avatarUrl: entryData.avatarUrl || "",
    channelLabel: entryData.channelLabel || "",
    preview: entryData.preview,
    timestamp: entryData.timestamp,
    count: entryData.count || 1,
    remainingMs: AUTO_DISMISS_MS,
    startedAt: 0,
    paused: false,
    timer: null,
    el: null,
  };

  if (toastMap.size >= MAX_VISIBLE_TOASTS) {
    // Evict oldest visible toast into overflow so newest stays on top
    const visibleEntries = [...toastMap.values()];
    const oldest = visibleEntries[visibleEntries.length - 1];
    if (oldest) {
      stopToastTimer(oldest);
      oldest.el?.remove();
      toastMap.delete(oldest.key);
      overflowQueue.unshift({ ...oldest, el: null, timer: null });
      if (overflowQueue.length > 50) overflowQueue.length = 50;
    }
  }
  mountToastEntry(entry);
}

function isMessageEligible(msg) {
  if (!msg || typeof msg !== "object") return false;
  if (appCtx?.state?.user && !has(appCtx.state.user, "whatsapp.view_assigned")) return false;
  if (msg.direction && msg.direction !== "in") return false;
  const type = String(msg.type || msg.msg_type || "text").toLowerCase();
  if (type === "reaction") return false;
  const meta = msg.meta && typeof msg.meta === "object" ? msg.meta : {};
  if (meta.edited || meta.deleted_on_whatsapp || meta.is_historical || msg.is_historical || msg.from_history_sync) {
    return false;
  }
  const chatId = msg.conversation_id ?? msg.chatId;
  if (chatId == null) return false;
  if (isChatMuted(chatId)) return false;
  return true;
}

export function notify(message) {
  if (!isMessageEligible(message)) return { notified: false, reason: "filtered" };
  const msgId = message.id ?? message.message_id;
  if (msgId != null && !markSeen(msgId)) {
    return { notified: false, reason: "duplicate" };
  }
  if (msgId != null) postChannel({ type: "seen", id: String(msgId) });

  const chatId = message.conversation_id ?? message.chatId;
  const viewingSameChat = Boolean(
    activeChat && String(activeChat.chatId) === String(chatId) && isTabVisible(),
  );

  if (viewingSameChat) {
    if (activeChat.isAtBottom?.()) {
      return { notified: false, reason: "active_at_bottom" };
    }
    activeChat.onNewWhileScrolledUp?.(1);
    return { notified: true, layer: "in_chat_pill" };
  }

  if (prefs.dnd) {
    return { notified: false, reason: "dnd" };
  }

  const contactName = message.contact_name || message.contact?.name || tr("New message", "رسالة جديدة");
  const preview = formatMessagePreview(message);

  if (isTabVisible() && shouldThisTabShowToast()) {
    if (prefs.in_app) {
      upsertInAppToast({
        chatId,
        agentCode: message.agent_code || "",
        contactName,
        contactPhone: message.contact_phone || message.contact?.phone || "",
        avatarUrl: message.avatar_url || message.contact?.avatar_url || "",
        channelLabel: message.channel_label || "",
        preview,
        timestamp: message.timestamp || new Date().toISOString(),
        count: 1,
      });
    }
    playSoundAndVibrate();
    return { notified: Boolean(prefs.in_app), layer: "in_app" };
  }

  if (!isTabVisible()) {
    showSystemNotification({
      chatId,
      agentCode: message.agent_code || "",
      title: contactName,
      body: preview,
      icon: message.avatar_url || "/static/img/icon-192.png",
    });
    return { notified: Boolean(prefs.system), layer: "system" };
  }

  return { notified: false, reason: "background_tab" };
}

function dismissExternallyReadChats({ unreadChatIds = null, readChatIds = null, totalUnread = null } = {}) {
  const keysToDismiss = new Set();
  if (Array.isArray(readChatIds)) {
    for (const id of readChatIds) {
      if (id != null) keysToDismiss.add(String(id));
    }
  }
  if (Array.isArray(unreadChatIds)) {
    const unreadSet = new Set(unreadChatIds.map((id) => String(id)));
    for (const key of toastMap.keys()) {
      if (key !== "summary" && !unreadSet.has(key)) keysToDismiss.add(key);
    }
    for (const item of overflowQueue) {
      if (item?.key && item.key !== "summary" && !unreadSet.has(item.key)) keysToDismiss.add(item.key);
    }
    for (const key of activeSystemNotifs.keys()) {
      if (key !== "summary" && !unreadSet.has(key)) keysToDismiss.add(key);
    }
    if (unreadSet.size === 0) keysToDismiss.add("summary");
  } else if (totalUnread === 0) {
    for (const key of toastMap.keys()) keysToDismiss.add(key);
    for (const item of overflowQueue) {
      if (item?.key) keysToDismiss.add(item.key);
    }
    for (const key of activeSystemNotifs.keys()) keysToDismiss.add(key);
  }
  // Activity-event toasts (key "event:<id>") are not chats; the unread-chat list must never evict them.
  for (const k of [...keysToDismiss]) {
    if (String(k).startsWith("event:")) keysToDismiss.delete(k);
  }
  for (const key of keysToDismiss) {
    dismissForChat(key, { read: false, fromBroadcast: true });
  }
}

export function ingestBatch(
  messages,
  { totalUnread = null, unreadChatIds = null, readChatIds = null, isReconnect = false, isInitial = false } = {},
) {
  if (totalUnread != null) syncUnreadBadge(totalUnread);
  dismissExternallyReadChats({ unreadChatIds, readChatIds, totalUnread });
  const list = Array.isArray(messages) ? messages : [];

  // First hydration after login: record seen IDs silently (no catch-up flood)
  if (!baselineHydrated || isInitial) {
    for (const m of list) {
      if (m?.id != null) markSeen(m.id);
    }
    baselineHydrated = true;
    return { count: 0, mode: "baseline" };
  }

  // Filter eligible unseen incoming messages
  const fresh = [];
  for (const m of list) {
    if (!isMessageEligible(m)) continue;
    const mid = m.id ?? m.message_id;
    if (mid != null && seenMessageIds.has(String(mid))) continue;
    fresh.push(m);
  }
  if (!fresh.length) return { count: 0, mode: "none" };

  // Reconnect / catch-up summary when > 3 missed messages arrive together
  if (isReconnect && fresh.length > SUMMARY_THRESHOLD) {
    const chats = new Set();
    for (const m of fresh) {
      const mid = m.id ?? m.message_id;
      if (mid != null) markSeen(mid);
      chats.add(String(m.conversation_id ?? m.chatId));
    }
    if (!prefs.dnd) {
      const title = tr("New messages", "رسائل جديدة");
      const summary = lang() === "ar"
        ? `${fresh.length} رسالة جديدة من ${chats.size} محادثات`
        : `${fresh.length} new messages from ${chats.size} chats`;
      if (isTabVisible() && shouldThisTabShowToast() && prefs.in_app) {
        upsertInAppToast({
          chatId: "summary",
          contactName: title,
          preview: summary,
          timestamp: new Date().toISOString(),
          count: fresh.length,
        });
        playSoundAndVibrate();
      } else if (!isTabVisible()) {
        showSystemNotification({ chatId: "summary", title, body: summary });
      }
    }
    return { count: fresh.length, chats: chats.size, mode: "summary" };
  }

  // Process chronologically (oldest -> newest so newest ends up on top)
  const ordered = [...fresh].sort((a, b) => Number(a.id || 0) - Number(b.id || 0));
  let announced = 0;
  for (const m of ordered) {
    const r = notify(m);
    if (r.notified) announced += 1;
  }
  return { count: announced, mode: "individual" };
}

export async function sendWaitlistFulfilledEvent(ev) {
  const meta = (ev && ev.meta) || {};
  try {
    if (ev?.id != null && !ev.read) {
      await api("/activity/read", { method: "POST", body: { ids: [Number(ev.id)] } });
    }
  } catch (err) {
    toast(`${translateText("Could not mark the waitlist notification as read", currentLanguage())}: ${err?.message || "Request failed"}`);
  }
  if (ev?.id != null) removeToast(`event:${ev.id}`);
  const res = openWhatsAppWithDraft({
    chatId: meta.conversation_id,
    agentCode: meta.agent_code || "",
    text: meta.ad_text || "",
    phone: meta.client_phone || "",
    propertyCode: meta.property_code || ev?.property_code || "",
  });
  if (res.mode === "none" && meta.client_id && typeof location !== "undefined") {
    location.hash = `#clients/${meta.client_id}`;
  }
}

// Unread "waitlist.fulfilled" bell events become a toast with an always-visible Send button.
// The first call after login only records what already exists (no catch-up flood).
export function ingestActivityEvents(items, { isInitial = false } = {}) {
  const list = Array.isArray(items) ? items : [];
  const fresh = [];
  for (const e of list) {
    if (!e || e.type !== "waitlist.fulfilled" || e.read) continue;
    const id = String(e.id);
    if (seenEventIds.has(id)) continue;
    seenEventIds.add(id);
    if (eventsBaselineHydrated && !isInitial) fresh.push(e);
  }
  eventsBaselineHydrated = true;
  if (!fresh.length || prefs.dnd || !prefs.in_app) return 0;
  let shown = 0;
  for (const e of fresh.reverse()) {
    const meta = e.meta || {};
    const key = `event:${e.id}`;
    upsertInAppToast({
      chatId: key,
      kind: "activity",
      contactName: meta.client_name || tr("Waitlist match", "تطابق قائمة الانتظار"),
      channelLabel: meta.property_title || "",
      preview: e.description || "",
      timestamp: e.created_at || new Date().toISOString(),
      count: 1,
      actions: [{ label: tr("Send", "إرسال"), primary: true, onClick: () => sendWaitlistFulfilledEvent(e) }],
      onOpen: () => { if (e.link && typeof location !== "undefined") location.hash = e.link; },
    });
    shown += 1;
  }
  if (shown) playSoundAndVibrate();
  return shown;
}

export function dismissForChat(chatId, { read = false, fromBroadcast = false } = {}) {
  if (chatId == null) return;
  const key = String(chatId);
  removeToast(key);
  closeSystemNotification(chatId);
  if (read && !fromBroadcast) {
    postChannel({ type: "chat_read", chatId: key });
  }
}

export function setActiveChatContext(next) {
  activeChat = next ? { ...next } : null;
  if (activeChat?.chatId != null) {
    dismissForChat(activeChat.chatId, { read: false });
    promptPermissionIfAppropriate();
  }
}

export function createNotificationSettingsSection({ variant = "desktop", lang: uiLang = lang() } = {}) {
  const cur = getNotificationSettings();
  const isMobile = variant === "mobile";
  const wrap = document.createElement("div");
  wrap.className = isMobile ? "m-settings-group" : "card nt-settings-card";

  if (!isMobile) {
    const h2 = document.createElement("h2");
    h2.textContent = uiLang === "ar" ? "الإشعارات" : translateText("Notifications", uiLang);
    const hint = document.createElement("p");
    hint.className = "muted small";
    hint.textContent = uiLang === "ar"
      ? "تحكم في إشعارات الرسائل الواردة والصوت ووضع عدم الإزعاج."
      : "Control incoming message alerts, sound, previews, and Do Not Disturb.";
    wrap.append(h2, hint);
  }

  const list = document.createElement("div");
  list.className = "nt-settings-list";

  const addToggle = (key, labelEn, labelAr, subEn, subAr) => {
    const sw = createSwitch({
      id: `nt-pref-${key}`,
      label: uiLang === "ar" ? labelAr : labelEn,
      subtitle: uiLang === "ar" ? subAr : subEn,
      checked: Boolean(cur[key]),
      onChange: (checked) => {
        updateNotificationSettings({ [key]: checked });
      },
    });
    list.appendChild(sw.el);
    return sw;
  };

  addToggle("in_app", "In-app notifications", "الإشعارات داخل التطبيق", "Show toast popups while using the app", "عرض التنبيهات أثناء استخدام التطبيق");

  const permState = getSystemPermissionState();
  const permSubEn = permState === "granted"
    ? "Permission granted"
    : permState === "denied"
      ? "Blocked in browser settings"
      : permState === "unsupported"
        ? "Not supported in this browser"
        : "Notify when tab is in the background";
  const permSubAr = permState === "granted"
    ? "الإذن مفعّل"
    : permState === "denied"
      ? "محظور من إعدادات المتصفح"
      : permState === "unsupported"
        ? "غير مدعوم في هذا المتصفح"
        : "تنبيه عند وجود الصفحة في الخلفية";

  const sysSw = addToggle("system", "System notifications", "إشعارات النظام", permSubEn, permSubAr);
  if (permState === "default" || permState === "denied") {
    const permRow = document.createElement("div");
    permRow.className = "nt-perm-row";
    const reqBtn = createButton({
      label: uiLang === "ar"
        ? (permState === "denied" ? "إعادة طلب الإذن" : "تفعيل إشعارات المتصفح")
        : (permState === "denied" ? "Re-request permission" : "Allow browser notifications"),
      variant: "ghost",
      size: "sm",
      onClick: async () => {
        const res = await requestSystemPermission();
        if (res === "granted") {
          sysSw.setChecked(true);
          updateNotificationSettings({ system: true });
          permRow.remove();
        }
      },
    });
    permRow.appendChild(reqBtn);
    list.appendChild(permRow);
  }

  addToggle("sound", "Notification sound", "صوت الإشعارات", "Short soft chime and mobile vibration", "نغمة هادئة واهتزاز خفيف على الهاتف");
  addToggle("show_preview", "Show message preview", "إظهار معاينة الرسالة", "Hide message text for privacy when off", "إخفاء نص الرسالة للخصوصية عند الإيقاف");
  addToggle("dnd", "Do not disturb", "عدم الإزعاج", "Silence toasts, sound and system alerts (badges stay updated)", "إسكات التنبيهات والصوت مع استمرار تحديث العداد");

  wrap.appendChild(list);
  return wrap;
}

export function initNotifications(ctx) {
  cleanupNotifications();
  appCtx = ctx;
  const user = ctx?.state?.user || null;
  userCode = user?.code || "";
  baseTitle = ctx?.state?.appName || "CoreCRM";
  baselineHydrated = false;
  seenMessageIds.clear();

  const serverPrefs = user?.notification_settings ? normalizePrefs(user.notification_settings) : null;
  const localPrefs = userCode ? loadLocalPrefs(userCode) : null;
  prefs = serverPrefs || localPrefs || { ...DEFAULT_PREFS, muted_chats: {} };
  if (userCode) saveLocalPrefs(userCode, prefs);

  listenersAbort = new AbortController();
  const { signal } = listenersAbort;

  if (typeof globalThis.BroadcastChannel === "function") {
    try {
      bc = new globalThis.BroadcastChannel(CHANNEL_NAME);
      bc.onmessage = (ev) => {
        const d = ev?.data;
        if (!d || d.sender === TAB_ID) return;
        if (d.type === "focus") {
          peerFocusedTab = { tabId: d.sender, ts: d.ts || nowMs() };
        } else if (d.type === "seen" && d.id != null) {
          markSeen(d.id);
        } else if (d.type === "chat_read" && d.chatId != null) {
          dismissForChat(d.chatId, { read: false, fromBroadcast: true });
        } else if (d.type === "prefs_updated" && d.prefs) {
          prefs = normalizePrefs(d.prefs);
        } else if (d.type === "logout") {
          clearOnLogout({ fromBroadcast: true });
        }
      };
    } catch { bc = null; }
  }

  const announceFocus = () => {
    lastFocusTs = nowMs();
    peerFocusedTab = { tabId: TAB_ID, ts: lastFocusTs };
    postChannel({ type: "focus" });
  };

  if (typeof window !== "undefined") {
    window.addEventListener("focus", announceFocus, { signal });
    document.addEventListener("visibilitychange", () => {
      if (document.visibilityState === "visible") announceFocus();
    }, { signal });
    window.addEventListener("mm:before-route-leave", () => {
      activeChat = null;
    }, { signal });

    // Listen for Service Worker notificationclick OPEN_CHAT message
    if (navigator?.serviceWorker?.addEventListener) {
      navigator.serviceWorker.addEventListener("message", (ev) => {
        if (ev?.data?.type === "OPEN_CHAT" && ev.data.chatId) {
          openChatFromNotification(ev.data.chatId, ev.data.agentCode || "");
        }
      }, { signal });
    }
  }

  // Resume paused timers when user stops typing elsewhere
  typingPollTimer = setInterval(() => {
    if (!toastMap.size || isUserTypingElsewhere()) return;
    for (const entry of toastMap.values()) {
      if (!entry.paused && !entry.timer) {
        startToastTimer(entry, false);
      }
    }
  }, 1000);
  typingPollTimer?.unref?.();

  if (isTabFocused()) announceFocus();
}

export function cleanupNotifications() {
  listenersAbort?.abort();
  listenersAbort = null;
  clearInterval(typingPollTimer);
  typingPollTimer = null;
  for (const entry of toastMap.values()) {
    stopToastTimer(entry);
    entry.el?.remove();
  }
  toastMap.clear();
  overflowQueue = [];
  for (const n of activeSystemNotifs.values()) {
    try { n.close?.(); } catch { /* ignore */ }
  }
  activeSystemNotifs.clear();
  overflowRowEl?.remove();
  overflowRowEl = null;
  softPromptEl?.remove();
  softPromptEl = null;
  activeChat = null;
  try { bc?.close(); } catch { /* ignore */ }
  bc = null;
}

export function clearOnLogout({ fromBroadcast = false } = {}) {
  if (!fromBroadcast) postChannel({ type: "logout" });
  cleanupNotifications();
  seenMessageIds.clear();
  seenEventIds.clear();
  eventsBaselineHydrated = false;
  baselineHydrated = false;
  userCode = "";
  prefs = { ...DEFAULT_PREFS, muted_chats: {} };
  syncUnreadBadge(0);
  containerEl?.remove();
  containerEl = null;
}

export function setBaseAppTitle(name) {
  baseTitle = name || "CoreCRM";
  syncUnreadBadge(unreadTotal);
}

export function _debugState() {
  return {
    seenCount: seenMessageIds.size,
    visibleCount: toastMap.size,
    overflowCount: overflowQueue.length,
    unreadTotal,
    baselineHydrated,
    prefs: getNotificationSettings(),
  };
}
