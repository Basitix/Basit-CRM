/**
 * Headless Node unit tests for app/static/js/notifications.js
 * Covers all Section 9 scenarios: first message, burst of 10 from 1 chat,
 * burst across 4 chats, reconnect catch-up (>3 summary), viewing chat at bottom
 * vs scrolled up, outgoing/edit/delete/reaction suppression, muted chat, DND,
 * two tabs (BroadcastChannel), hidden tab with permission granted/denied,
 * RTL mixed-language text, media previews & hide-preview privacy, keyboard Esc,
 * reduced motion, and logout cleanup.
 */
import test from "node:test";
import assert from "node:assert/strict";

// Minimal DOM & Browser API shims for headless Node
function createFakeElement(tag) {
  const listeners = new Map();
  const children = [];
  const attrs = new Map();
  const classes = new Set();
  const el = {
    tagName: tag.toUpperCase(),
    id: "",
    className: "",
    textContent: "",
    hidden: false,
    disabled: false,
    tabIndex: -1,
    dataset: {},
    style: {},
    parentNode: null,
    get isConnected() {
      let p = this;
      while (p) {
        if (p === fakeBody || p === fakeDocEl) return true;
        p = p.parentNode;
      }
      return false;
    },
    get children() { return children; },
    get firstChild() { return children[0] || null; },
    get offsetWidth() { return 360; },
    classList: {
      add: (...cs) => cs.forEach((c) => classes.add(c)),
      remove: (...cs) => cs.forEach((c) => classes.delete(c)),
      toggle: (c, f) => (f === undefined ? (classes.has(c) ? classes.delete(c) : classes.add(c)) : (f ? classes.add(c) : classes.delete(c))),
      contains: (c) => classes.has(c),
    },
    setAttribute(k, v) { attrs.set(k, String(v)); },
    getAttribute(k) { return attrs.get(k) ?? null; },
    appendChild(child) {
      if (child.parentNode) child.remove?.();
      child.parentNode = el;
      children.push(child);
      return child;
    },
    append(...nodes) { nodes.forEach((n) => n && el.appendChild(n)); },
    insertBefore(child, ref) {
      if (child.parentNode) child.remove?.();
      child.parentNode = el;
      const idx = ref ? children.indexOf(ref) : -1;
      if (idx >= 0) children.splice(idx, 0, child);
      else children.push(child);
      return child;
    },
    replaceChildren(...nodes) {
      children.forEach((c) => { c.parentNode = null; });
      children.length = 0;
      nodes.forEach((n) => n && el.appendChild(n));
    },
    remove() {
      if (!el.parentNode) return;
      const idx = el.parentNode.children.indexOf(el);
      if (idx >= 0) el.parentNode.children.splice(idx, 1);
      el.parentNode = null;
    },
    contains(other) {
      let p = other;
      while (p) {
        if (p === el) return true;
        p = p.parentNode;
      }
      return false;
    },
    closest(sel) {
      if (sel === "button" && el.tagName === "BUTTON") return el;
      return null;
    },
    querySelector(sel) {
      for (const c of children) {
        if (sel.startsWith(".") && c.className.split(/\s+/).includes(sel.slice(1))) return c;
        if (sel.startsWith("#") && c.id === sel.slice(1)) return c;
        const found = c.querySelector?.(sel);
        if (found) return found;
      }
      return null;
    },
    addEventListener(type, fn) {
      if (!listeners.has(type)) listeners.set(type, []);
      listeners.get(type).push(fn);
    },
    removeEventListener(type, fn) {
      const arr = listeners.get(type);
      if (arr) listeners.set(type, arr.filter((f) => f !== fn));
    },
    dispatchEvent(ev) {
      ev.target = ev.target || el;
      ev.preventDefault = ev.preventDefault || (() => {});
      ev.stopPropagation = ev.stopPropagation || (() => {});
      for (const fn of listeners.get(ev.type) || []) fn(ev);
      return true;
    },
    click() { el.dispatchEvent({ type: "click" }); },
  };
  return el;
}

const fakeDocEl = createFakeElement("html");
const fakeBody = createFakeElement("body");
fakeBody.parentNode = fakeDocEl;
let fakeVisibility = "visible";
let fakeFocused = true;
let fakeReducedMotion = false;
let fakeBadge = 0;
const storage = new Map();
const sentSystemNotifs = [];
const closedTags = [];
const bcChannels = [];

class FakeBroadcastChannel {
  constructor(name) {
    this.name = name;
    this.onmessage = null;
    bcChannels.push(this);
  }
  postMessage(data) {
    for (const ch of bcChannels) {
      if (ch !== this && ch.name === this.name && ch.onmessage) {
        ch.onmessage({ data });
      }
    }
  }
  close() {
    const idx = bcChannels.indexOf(this);
    if (idx >= 0) bcChannels.splice(idx, 1);
  }
}

class FakeNotification {
  static permission = "default";
  static async requestPermission() { return FakeNotification.permission; }
  constructor(title, opts) {
    this.title = title;
    this.opts = opts;
    sentSystemNotifs.push({ title, opts });
  }
  close() {}
}

globalThis.BroadcastChannel = FakeBroadcastChannel;
globalThis.Notification = FakeNotification;
globalThis.localStorage = {
  getItem: (k) => (storage.has(k) ? storage.get(k) : null),
  setItem: (k, v) => storage.set(k, String(v)),
  removeItem: (k) => storage.delete(k),
  clear: () => storage.clear(),
};
globalThis.matchMedia = (q) => ({
  matches: q.includes("prefers-reduced-motion") ? fakeReducedMotion : false,
  addEventListener() {},
  removeEventListener() {},
});
globalThis.CustomEvent = class CustomEvent {
  constructor(type, init = {}) { this.type = type; this.detail = init.detail; }
};
globalThis.location = { hash: "#home" };
globalThis.window = {
  addEventListener() {},
  removeEventListener() {},
  dispatchEvent() {},
};
globalThis.document = {
  documentElement: fakeDocEl,
  body: fakeBody,
  title: "CoreCRM",
  activeElement: null,
  get visibilityState() { return fakeVisibility; },
  hasFocus: () => fakeFocused,
  createElement: (tag) => createFakeElement(tag),
  createElementNS: (_ns, tag) => createFakeElement(tag),
  getElementById: (id) => {
    const find = (node) => {
      if (node.id === id) return node;
      for (const c of node.children || []) {
        const hit = find(c);
        if (hit) return hit;
      }
      return null;
    };
    return find(fakeBody);
  },
  querySelector: () => null,
  addEventListener() {},
  removeEventListener() {},
};
Object.defineProperty(globalThis, "navigator", {
  configurable: true,
  value: {
    setAppBadge: async (n) => { fakeBadge = n; },
    clearAppBadge: async () => { fakeBadge = 0; },
    vibrate: () => true,
    serviceWorker: {
      addEventListener() {},
      ready: Promise.resolve({
        showNotification: async (title, opts) => { sentSystemNotifs.push({ title, opts }); },
        getNotifications: async ({ tag } = {}) => [{ close: () => closedTags.push(tag) }],
      }),
    },
  },
});

const mod = await import("../../app/static/js/notifications.js");

function makeCtx(overrides = {}) {
  return {
    state: {
      appName: "CoreCRM",
      user: {
        code: "A002",
        role: "agent",
        language: "en",
        permissions: ["whatsapp.view_assigned", "whatsapp.send"],
        notification_settings: { in_app: true, system: true, sound: false, show_preview: true, dnd: false, muted_chats: {} },
        ...overrides,
      },
    },
  };
}

function resetAll(userOverrides = {}) {
  storage.clear();
  sentSystemNotifs.length = 0;
  closedTags.length = 0;
  fakeVisibility = "visible";
  fakeFocused = true;
  fakeReducedMotion = false;
  fakeBadge = 0;
  fakeDocEl.lang = userOverrides.language || "en";
  globalThis.document.title = "CoreCRM";
  globalThis.location.hash = "#home";
  FakeNotification.permission = "default";
  mod.clearOnLogout({ fromBroadcast: true });
  mod.initNotifications(makeCtx(userOverrides));
  // Hydrate empty baseline so subsequent messages are treated as new
  mod.ingestBatch([], { totalUnread: 0, isInitial: true });
}

test("1. First message creates toast, updates badge, and deduplicates by ID", () => {
  resetAll();
  const r1 = mod.notify({ id: 101, conversation_id: 10, direction: "in", contact_name: "Ahmed", body: "Hello!", timestamp: new Date().toISOString() });
  assert.equal(r1.notified, true);
  assert.equal(r1.layer, "in_app");
  assert.equal(mod._debugState().visibleCount, 1);

  const dup = mod.notify({ id: 101, conversation_id: 10, direction: "in", contact_name: "Ahmed", body: "Hello!" });
  assert.equal(dup.notified, false);
  assert.equal(dup.reason, "duplicate");

  mod.syncUnreadBadge(3);
  assert.equal(document.title, "(3) CoreCRM");
  assert.equal(fakeBadge, 3);
});

test("2. Burst of 10 from one chat coalesces into 1 toast with count 10", () => {
  resetAll();
  for (let i = 1; i <= 10; i += 1) {
    mod.notify({ id: 200 + i, conversation_id: 20, direction: "in", contact_name: "Sara", body: `Msg ${i}` });
  }
  const st = mod._debugState();
  assert.equal(st.visibleCount, 1);
  assert.equal(st.overflowCount, 0);
  const stack = document.getElementById("nt-stack");
  const countChip = stack.querySelector(".nt-toast-count");
  assert.equal(countChip.textContent, "10");
});

test("3. Burst across 4 chats caps at 3 visible toasts + 1 overflow row", () => {
  resetAll();
  for (let c = 1; c <= 4; c += 1) {
    mod.notify({ id: 300 + c, conversation_id: 30 + c, direction: "in", contact_name: `Client ${c}`, body: `Hi ${c}` });
  }
  const st = mod._debugState();
  assert.equal(st.visibleCount, 3);
  assert.equal(st.overflowCount, 1);
  const overflowBtn = document.getElementById("nt-stack").querySelector(".nt-overflow-row");
  assert.ok(overflowBtn);
  assert.match(overflowBtn.textContent, /\+1/);
});

test("4. Reconnect catch-up (>3 missed messages) collapses into 1 summary toast", () => {
  resetAll();
  const batch = [];
  for (let i = 1; i <= 12; i += 1) {
    batch.push({ id: 400 + i, conversation_id: 40 + (i % 4), direction: "in", contact_name: `C${i % 4}`, body: `Missed ${i}` });
  }
  const res = mod.ingestBatch(batch, { totalUnread: 12, isReconnect: true });
  assert.equal(res.mode, "summary");
  assert.equal(res.count, 12);
  assert.equal(res.chats, 4);
  assert.equal(mod._debugState().visibleCount, 1);
  const preview = document.getElementById("nt-stack").querySelector(".nt-toast-preview");
  assert.match(preview.textContent, /12 new messages from 4 chats/);
});

test("5. Viewing active chat: at bottom = no toast; scrolled up = in-chat pill callback", () => {
  resetAll();
  let pillCalls = 0;
  let atBottom = true;
  mod.setActiveChatContext({
    chatId: 55,
    isAtBottom: () => atBottom,
    onNewWhileScrolledUp: (n) => { pillCalls += n; },
  });

  const rBottom = mod.notify({ id: 501, conversation_id: 55, direction: "in", contact_name: "Omar", body: "At bottom" });
  assert.equal(rBottom.notified, false);
  assert.equal(rBottom.reason, "active_at_bottom");
  assert.equal(mod._debugState().visibleCount, 0);

  atBottom = false;
  const rUp = mod.notify({ id: 502, conversation_id: 55, direction: "in", contact_name: "Omar", body: "Scrolled up" });
  assert.equal(rUp.notified, true);
  assert.equal(rUp.layer, "in_chat_pill");
  assert.equal(pillCalls, 1);
  assert.equal(mod._debugState().visibleCount, 0);
});

test("6. Never notify on outgoing, reaction, edit, delete, history sync, muted chat, or DND", async () => {
  resetAll();
  assert.equal(mod.notify({ id: 601, conversation_id: 60, direction: "out", body: "From phone" }).notified, false);
  assert.equal(mod.notify({ id: 602, conversation_id: 60, direction: "in", type: "reaction", body: "👍" }).notified, false);
  assert.equal(mod.notify({ id: 603, conversation_id: 60, direction: "in", body: "Edited", meta: { edited: true } }).notified, false);
  assert.equal(mod.notify({ id: 604, conversation_id: 60, direction: "in", body: "Del", meta: { deleted_on_whatsapp: true } }).notified, false);
  assert.equal(mod.notify({ id: 605, conversation_id: 60, direction: "in", body: "Hist", meta: { is_historical: true } }).notified, false);

  await mod.setMuted(61, "always");
  assert.equal(mod.isChatMuted(61), true);
  assert.equal(mod.notify({ id: 606, conversation_id: 61, direction: "in", body: "Muted chat" }).notified, false);

  await mod.updateNotificationSettings({ dnd: true }, { persistServer: false });
  assert.equal(mod.notify({ id: 607, conversation_id: 62, direction: "in", body: "During DND" }).reason, "dnd");
  mod.syncUnreadBadge(5);
  assert.equal(document.title, "(5) CoreCRM"); // badge still updates under DND
});

test("7. Hidden tab: system notification when granted (tag=chat-ID); silent fallback when denied", async () => {
  resetAll();
  fakeVisibility = "hidden";
  fakeFocused = false;
  FakeNotification.permission = "granted";

  const r1 = mod.notify({ id: 701, conversation_id: 77, direction: "in", contact_name: "Mona", body: "Hidden tab msg" });
  assert.equal(r1.layer, "system");
  await new Promise((r) => setTimeout(r, 10));
  assert.equal(sentSystemNotifs.length, 1);
  assert.equal(sentSystemNotifs[0].opts.tag, "chat-77");

  sentSystemNotifs.length = 0;
  FakeNotification.permission = "denied";
  mod.notify({ id: 702, conversation_id: 78, direction: "in", contact_name: "Mona", body: "Denied perm" });
  await new Promise((r) => setTimeout(r, 10));
  assert.equal(sentSystemNotifs.length, 0);
});

test("8. Media previews, hide-preview privacy, RTL dir='auto', Esc dismiss, and logout cleanup", async () => {
  resetAll({ language: "ar" });
  assert.match(mod.formatMessagePreview({ type: "image" }), /📷/);
  assert.match(mod.formatMessagePreview({ type: "voice", media_duration: 12 }), /🎤.*0:12/);
  assert.match(mod.formatMessagePreview({ type: "document", media_filename: "contract.pdf" }), /📄 contract\.pdf/);
  assert.match(mod.formatMessagePreview({ type: "location" }), /📍/);
  assert.match(mod.formatMessagePreview({ type: "text", body: "https://example.com/p", link_domain: "example.com" }), /🔗 example\.com/);
  assert.equal(mod.formatMessagePreview({ type: "text", body: "Secret" }, { showPreview: false }), "رسالة جديدة");

  fakeReducedMotion = true;
  mod.notify({ id: 801, conversation_id: 88, direction: "in", contact_name: "أحمد Ahmed", body: "شقة 120m في New Cairo" });
  const toastEl = document.getElementById("nt-stack").querySelector(".nt-toast");
  assert.equal(toastEl.querySelector(".nt-toast-name").getAttribute("dir"), "auto");
  assert.equal(toastEl.querySelector(".nt-toast-preview").getAttribute("dir"), "auto");

  // Esc dismisses focused toast
  toastEl.dispatchEvent({ type: "keydown", key: "Escape" });
  assert.equal(mod._debugState().visibleCount, 0);

  // Logout clears seen IDs, toasts, and badges
  mod.notify({ id: 802, conversation_id: 89, direction: "in", contact_name: "User", body: "Before logout" });
  mod.syncUnreadBadge(4);
  mod.clearOnLogout();
  assert.equal(mod._debugState().visibleCount, 0);
  assert.equal(mod._debugState().seenCount, 0);
  assert.equal(document.title, "CoreCRM");
  assert.equal(fakeBadge, 0);
});

test("9. Two tabs via BroadcastChannel: read elsewhere dismisses toast", () => {
  resetAll();
  mod.notify({ id: 901, conversation_id: 99, direction: "in", contact_name: "Peer", body: "Hello" });
  assert.equal(mod._debugState().visibleCount, 1);

  const peerTab = new FakeBroadcastChannel("corecrm-notifications");
  peerTab.postMessage({ type: "chat_read", chatId: "99", sender: "other-tab", ts: Date.now() });
  assert.equal(mod._debugState().visibleCount, 0);
  peerTab.close();
});

test("10. Externally read chat (native WhatsApp / other device) dismisses open toasts via unreadChatIds and readChatIds", () => {
  resetAll();
  fakeReducedMotion = true;
  mod.ingestBatch([
    { id: 1001, conversation_id: 101, direction: "in", contact_name: "Ali", body: "Ping 1", agent_code: "A001" },
    { id: 1002, conversation_id: 102, direction: "in", contact_name: "Mona", body: "Ping 2", agent_code: "A001" },
  ], { totalUnread: 2, unreadChatIds: [101, 102] });
  assert.equal(mod._debugState().visibleCount, 2);

  // Authoritative /api/activity poll shows chat 101 was read on native WhatsApp (only 102 remains unread)
  mod.ingestBatch([
    { id: 1002, conversation_id: 102, direction: "in", contact_name: "Mona", body: "Ping 2", agent_code: "A001" },
  ], { totalUnread: 1, unreadChatIds: [102] });
  assert.equal(mod._debugState().visibleCount, 1);
  const remainingToast = document.getElementById("nt-stack").querySelector(".nt-toast");
  assert.equal(remainingToast.dataset.chatId, "102");

  // Explicit readChatIds dismisses chat 102 too
  mod.ingestBatch([], { totalUnread: 0, readChatIds: [102] });
  assert.equal(mod._debugState().visibleCount, 0);
  assert.equal(document.title, "CoreCRM");
});

test("11. Toast click and Mark as read propagate owner agent_code query parameter", async () => {
  resetAll({ role: "owner", code: "A001" });
  fakeReducedMotion = true;
  const apiCalls = [];
  const prevFetch = globalThis.fetch;
  globalThis.fetch = async (url, init) => {
    apiCalls.push({ url: String(url), method: init?.method || "GET" });
    return {
      ok: true,
      status: 200,
      headers: { get: () => "application/json" },
      json: async () => ({ ok: true, unread: 0 }),
      text: async () => JSON.stringify({ ok: true, unread: 0 }),
    };
  };
  try {
    mod.ingestBatch([
      { id: 1101, conversation_id: 111, direction: "in", contact_name: "Karim", body: "Hi", agent_code: "A001" },
    ], { totalUnread: 1, unreadChatIds: [111] });
    const toastEl = document.getElementById("nt-stack").querySelector(".nt-toast");
    const readBtn = toastEl.querySelector(".nt-toast-action-btn");
    readBtn.dispatchEvent({ type: "click" });
    await new Promise((r) => setTimeout(r, 15));
    assert.ok(apiCalls.some((c) => c.url.includes("/whatsapp/conversations/111/read?agent=A001")));

    // Click toast body navigates to #whatsapp/112?agent=A001
    mod.ingestBatch([
      { id: 1102, conversation_id: 112, direction: "in", contact_name: "Hana", body: "Yo", agent_code: "A001" },
    ], { totalUnread: 1, unreadChatIds: [112] });
    const toast2 = document.getElementById("nt-stack").querySelector(".nt-toast");
    toast2.dispatchEvent({ type: "click" });
    assert.equal(globalThis.location.hash, "#whatsapp/112?agent=A001");
  } finally {
    globalThis.fetch = prevFetch;
  }
});

test("12. Waitlist fulfilled activity event shows Send toast, survives chat read-sync, and opens WhatsApp draft", async () => {
  resetAll({ role: "owner", code: "A001" });
  fakeReducedMotion = true;
  const apiCalls = [];
  const prevFetch = globalThis.fetch;
  globalThis.fetch = async (url, init) => {
    apiCalls.push({ url: String(url), method: init?.method || "GET" });
    return {
      ok: true,
      status: 200,
      headers: { get: () => "application/json" },
      json: async () => ({ ok: true }),
      text: async () => JSON.stringify({ ok: true }),
    };
  };
  try {
    // Hydrate activity baseline first (matches work.js initial poll)
    assert.equal(mod.ingestActivityEvents([], { isInitial: true }), 0);
    const ev = {
      id: 9001,
      type: "waitlist.fulfilled",
      description: "Waitlist match for Sara: Nasr City 3BR",
      read: false,
      meta: {
        client_id: 42,
        client_name: "Sara",
        client_phone: "+201001112222",
        conversation_id: 77,
        agent_code: "A001",
        property_code: "P-101",
        property_title: "Nasr City 3BR",
        ad_text: "Luxury 3BR in Nasr City — 2.5M EGP",
      },
    };
    const r1 = mod.ingestActivityEvents([ev]);
    assert.equal(r1, 1);
    assert.equal(mod._debugState().visibleCount, 1);

    // Deduplicates same event id
    const rDup = mod.ingestActivityEvents([ev]);
    assert.equal(rDup, 0);

    // External WhatsApp chat read-sync must NOT evict event:* waitlist toasts
    mod.ingestBatch([], { totalUnread: 0, unreadChatIds: [], readChatIds: [77] });
    assert.equal(mod._debugState().visibleCount, 1);

    const toastEl = document.getElementById("nt-stack").querySelector(".nt-toast");
    assert.ok(toastEl);
    const sendBtn = toastEl.querySelector(".nt-toast-action-btn");
    assert.ok(sendBtn);
    sendBtn.dispatchEvent({ type: "click" });
    await new Promise((r) => setTimeout(r, 15));

    assert.ok(apiCalls.some((c) => c.url.includes("/activity/read") && c.method === "POST"));
    assert.equal(globalThis.location.hash, "#whatsapp/77?agent=A001");
    assert.equal(mod._debugState().visibleCount, 0);
  } finally {
    globalThis.fetch = prevFetch;
  }
});

test.after(() => {
  mod.clearOnLogout({ fromBroadcast: true });
});
