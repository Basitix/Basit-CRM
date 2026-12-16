/**
 * IndexedDB disposable read-only snapshot store (`basitix-offline`).
 *
 * - Agent/non-owner snapshots: non-private allowlisted rows stored directly in IndexedDB.
 * - Owner tier (Phase 6): private owner data is NEVER written in plaintext to IndexedDB.
 *   It is encrypted at rest with WebCrypto AES-GCM using a random DEK wrapped by the owner's
 *   PIN (PBKDF2). The unwrapped DEK lives strictly in JS memory and is cleared on lock/auto-lock/logout.
 * - Every successful full refresh atomically replaces all stores in a single readwrite transaction.
 * - Owner chats support lightweight append-only delta sync via `?after_id=<max>&delta=1` (90-day window).
 * - Revoked devices (`403 device_revoked`) wipe IndexedDB immediately on next contact.
 */
import {
  getOfflineSnapshot,
  onReconnectHint,
  registerOfflineStore,
  setLastSnapshotAt,
  setPermissionsContext,
} from "./dataLayer.js";
import {
  buildOwnerSearchIndex,
  createOwnerPinWrap,
  decryptJson,
  encryptJson,
  getActiveOwnerDek,
  getDeviceLabel,
  getOrCreateDeviceId,
  isOwnerUnlocked,
  isWebCryptoAvailable,
  lockOwner,
  onOwnerLockChange,
  unlockOwnerWithPin,
} from "./ownerCrypto.js";

export const OFFLINE_DB_NAME = "basitix-offline";
export const OFFLINE_DB_VERSION = 1;
const STORES = ["meta", "properties", "inventories", "lookups", "messages", "agents", "clients", "fields"];
const DATA_STORES = ["properties", "inventories", "lookups", "messages", "agents", "clients", "fields"];
const REFRESH_THROTTLE_MS = 5 * 60 * 1000;
const OWNER_CHAT_WINDOW_MS = 90 * 24 * 60 * 60 * 1000;

let _dbPromise = null;
let _memoryDb = null; // Optional in-memory store for Node unit tests
let _persistRequested = false;
let _lastRefreshMs = 0;
let _refreshInFlight = null;
let _currentUserMeta = null;
let _lifecycleBound = false;
let _decryptedOwnerCache = null; // Lives strictly in JS memory; cleared on lock/logout

function hasIndexedDb() {
  return typeof indexedDB !== "undefined" && indexedDB !== null;
}

function openDb() {
  if (_memoryDb) return Promise.resolve(null);
  if (!hasIndexedDb()) return Promise.resolve(null);
  if (!_dbPromise) {
    _dbPromise = new Promise((resolve, reject) => {
      const req = indexedDB.open(OFFLINE_DB_NAME, OFFLINE_DB_VERSION);
      req.onupgradeneeded = () => {
        const db = req.result;
        if (!db.objectStoreNames.contains("meta")) db.createObjectStore("meta", { keyPath: "key" });
        if (!db.objectStoreNames.contains("properties")) db.createObjectStore("properties", { keyPath: "code" });
        if (!db.objectStoreNames.contains("inventories")) db.createObjectStore("inventories", { keyPath: "code" });
        if (!db.objectStoreNames.contains("lookups")) db.createObjectStore("lookups", { keyPath: "key" });
        if (!db.objectStoreNames.contains("messages")) db.createObjectStore("messages", { keyPath: "id" });
        if (!db.objectStoreNames.contains("agents")) db.createObjectStore("agents", { keyPath: "id" });
        if (!db.objectStoreNames.contains("clients")) db.createObjectStore("clients", { keyPath: "id" });
        if (!db.objectStoreNames.contains("fields")) db.createObjectStore("fields", { keyPath: "key" });
      };
      req.onsuccess = () => resolve(req.result);
      req.onerror = () => {
        _dbPromise = null;
        reject(req.error || new Error("Could not open IndexedDB"));
      };
    });
  }
  return _dbPromise;
}

function reqToPromise(req) {
  return new Promise((resolve, reject) => {
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
}

function txDone(tx) {
  return new Promise((resolve, reject) => {
    tx.oncomplete = () => resolve();
    tx.onabort = () => reject(tx.error || new Error("IndexedDB transaction aborted"));
    tx.onerror = () => reject(tx.error || new Error("IndexedDB transaction error"));
  });
}

function requestPersistentStorageOnce() {
  if (_persistRequested) return;
  _persistRequested = true;
  try {
    if (typeof navigator !== "undefined" && navigator.storage && typeof navigator.storage.persist === "function") {
      navigator.storage.persist().catch(() => {});
    }
  } catch { /* best-effort only */ }
}

/** Enable an in-memory backing store (for Node ESM unit tests where IndexedDB is unavailable). */
export function useMemoryOfflineStoreForTests() {
  _memoryDb = Object.fromEntries(STORES.map((s) => [s, new Map()]));
  _lastRefreshMs = 0;
  _refreshInFlight = null;
  _currentUserMeta = null;
  _decryptedOwnerCache = null;
  return _memoryDb;
}

export function resetOfflineStoreForTests() {
  _memoryDb = null;
  _dbPromise = null;
  _persistRequested = false;
  _lastRefreshMs = 0;
  _refreshInFlight = null;
  _currentUserMeta = null;
  _decryptedOwnerCache = null;
}

export function isSnapshotExpired(meta, nowMs = Date.now()) {
  if (!meta || !meta.expires_at) return true;
  const exp = Date.parse(meta.expires_at);
  if (Number.isNaN(exp)) return true;
  return nowMs > exp;
}

async function readAll(storeName) {
  if (_memoryDb) return [..._memoryDb[storeName].values()];
  const db = await openDb().catch(() => null);
  if (!db) return [];
  const tx = db.transaction(storeName, "readonly");
  return (await reqToPromise(tx.objectStore(storeName).getAll())) || [];
}

async function readOne(storeName, key) {
  if (_memoryDb) return _memoryDb[storeName].get(key) || null;
  const db = await openDb().catch(() => null);
  if (!db) return null;
  const tx = db.transaction(storeName, "readonly");
  return (await reqToPromise(tx.objectStore(storeName).get(key))) || null;
}

async function putMeta(record) {
  if (_memoryDb) {
    _memoryDb.meta.set(record.key, record);
    return;
  }
  const db = await openDb().catch(() => null);
  if (!db) return;
  const tx = db.transaction(["meta"], "readwrite");
  tx.objectStore("meta").put(record);
  await txDone(tx);
}

export async function clearOfflineStore({ keepPinWrap = false } = {}) {
  _lastRefreshMs = 0;
  _decryptedOwnerCache = null;
  if (!keepPinWrap) lockOwner();
  setLastSnapshotAt(null);

  const savedWrap = keepPinWrap ? await readOne("meta", "owner_key_wrap") : null;
  if (_memoryDb) {
    for (const s of STORES) _memoryDb[s].clear();
    if (savedWrap) _memoryDb.meta.set("owner_key_wrap", savedWrap);
    return;
  }
  const db = await openDb().catch(() => null);
  if (!db) return;
  const tx = db.transaction(STORES, "readwrite");
  for (const s of STORES) tx.objectStore(s).clear();
  if (savedWrap) tx.objectStore("meta").put(savedWrap);
  await txDone(tx);
}

export async function getSnapshotMeta() {
  return readOne("meta", "snapshot");
}

export async function getOwnerPinWrap() {
  return readOne("meta", "owner_key_wrap");
}

export async function hasOwnerPinConfigured() {
  const wrap = await getOwnerPinWrap();
  return Boolean(wrap && wrap.wrappedDek);
}

export async function isOwnerSnapshotLocked() {
  const meta = await getSnapshotMeta();
  if (!meta || !meta.encrypted) return false;
  return !isOwnerUnlocked() || _decryptedOwnerCache === null;
}

/**
 * Configure or change the owner's offline PIN (wraps a fresh 256-bit AES-GCM DEK via PBKDF2).
 * Only the wrapped blob is stored in IndexedDB; the unwrapped DEK stays in memory.
 */
export async function setupOwnerPin(pin, userMeta = null, { iterations } = {}) {
  if (!isWebCryptoAvailable()) {
    throw new Error("Offline encryption requires HTTPS or localhost.");
  }
  const { wrap } = await createOwnerPinWrap(pin, iterations ? { iterations } : {});
  await putMeta({ key: "owner_key_wrap", ...wrap, updated_at: new Date().toISOString() });
  if (userMeta) _currentUserMeta = userMeta;
  if (_currentUserMeta) {
    await refreshSnapshot(_currentUserMeta, { force: true });
  }
  return true;
}

/**
 * Unlock the owner's encrypted offline snapshot in memory using their PIN.
 */
export async function unlockOwnerOffline(pin) {
  const wrap = await getOwnerPinWrap();
  const dek = await unlockOwnerWithPin(pin, wrap);
  const encRec = await readOne("meta", "owner_encrypted_payload");
  if (!encRec || !encRec.ct) {
    _decryptedOwnerCache = {
      properties: [],
      inventories: [],
      lookups: {},
      messages: [],
      agents: [],
      clients: [],
      conversations: [],
      fields: { fields: [], core_fields: [] },
    };
    buildOwnerSearchIndex(_decryptedOwnerCache);
    return _decryptedOwnerCache;
  }
  const decrypted = await decryptJson(dek, encRec);
  _decryptedOwnerCache = decrypted;
  buildOwnerSearchIndex(decrypted);
  return decrypted;
}

function buildOwnerPayloadObject(snapshot) {
  const messages = Array.isArray(snapshot.messages) ? snapshot.messages : [];
  const maxMessageId = messages.reduce((mx, m) => Math.max(mx, Number(m?.id || 0)), 0);
  return {
    properties: Array.isArray(snapshot.properties) ? snapshot.properties : [],
    inventories: Array.isArray(snapshot.inventories)
      ? snapshot.inventories
      : (Array.isArray(snapshot.lookups?.inventories) ? snapshot.lookups.inventories : []),
    lookups: snapshot.lookups && typeof snapshot.lookups === "object" ? snapshot.lookups : {},
    messages,
    max_message_id: maxMessageId,
    agents: Array.isArray(snapshot.agents) ? snapshot.agents : [],
    clients: Array.isArray(snapshot.clients) ? snapshot.clients : [],
    conversations: Array.isArray(snapshot.conversations) ? snapshot.conversations : [],
    fields: snapshot.fields && typeof snapshot.fields === "object"
      ? snapshot.fields
      : { fields: [], core_fields: [] },
  };
}

/** Atomically replace the entire offline snapshot in one transaction. */
export async function saveSnapshot(snapshot, userMeta = null) {
  if (!snapshot || typeof snapshot !== "object") return null;
  const snapUser = snapshot.user || {};
  const role = snapUser.role ?? userMeta?.role ?? "agent";
  const isOwnerRole = role === "owner";

  // Owner tier: never store private owner data in plaintext IndexedDB!
  if (isOwnerRole) {
    const dek = getActiveOwnerDek();
    const existingWrap = await getOwnerPinWrap();
    const ownerData = buildOwnerPayloadObject(snapshot);
    const metaRecord = {
      key: "snapshot",
      user_id: snapUser.id ?? userMeta?.id ?? null,
      user_code: snapUser.code ?? userMeta?.code ?? "",
      role: "owner",
      display_name: userMeta?.display_name ?? snapUser.name ?? snapUser.code ?? "",
      language: userMeta?.language ?? "ar",
      generated_at: snapshot.generated_at || new Date().toISOString(),
      expires_at: snapshot.expires_at || null,
      permissions: snapshot.permissions || { version: 0, can: {} },
      field_policy: snapshot.field_policy || {},
      encrypted: Boolean(dek && existingWrap),
      owner_pin_required: !existingWrap,
      max_message_id: ownerData.max_message_id,
      cached_at: new Date().toISOString(),
    };

    let encPayloadRecord = null;
    if (dek && existingWrap) {
      const encBlob = await encryptJson(dek, ownerData);
      encPayloadRecord = { key: "owner_encrypted_payload", ...encBlob };
      _decryptedOwnerCache = ownerData;
      buildOwnerSearchIndex(ownerData);
    }

    if (_memoryDb) {
      for (const s of DATA_STORES) _memoryDb[s].clear();
      _memoryDb.meta.set("snapshot", metaRecord);
      if (encPayloadRecord) _memoryDb.meta.set("owner_encrypted_payload", encPayloadRecord);
      else _memoryDb.meta.delete("owner_encrypted_payload");
    } else {
      const db = await openDb();
      if (db) {
        const tx = db.transaction(STORES, "readwrite");
        for (const s of DATA_STORES) tx.objectStore(s).clear();
        const metaStore = tx.objectStore("meta");
        metaStore.put(metaRecord);
        if (encPayloadRecord) metaStore.put(encPayloadRecord);
        else metaStore.delete("owner_encrypted_payload");
        await txDone(tx);
      }
    }

    setPermissionsContext({ permissions: metaRecord.permissions, field_policy: metaRecord.field_policy });
    setLastSnapshotAt(metaRecord.generated_at);
    requestPersistentStorageOnce();
    return metaRecord;
  }

  // Non-owner (agent) tier: store allowlisted non-private snapshot atomically.
  const metaRecord = {
    key: "snapshot",
    user_id: snapUser.id ?? userMeta?.id ?? null,
    user_code: snapUser.code ?? userMeta?.code ?? "",
    role,
    display_name: userMeta?.display_name ?? snapUser.name ?? snapUser.code ?? "",
    language: userMeta?.language ?? "ar",
    generated_at: snapshot.generated_at || new Date().toISOString(),
    expires_at: snapshot.expires_at || null,
    permissions: snapshot.permissions || { version: 0, can: {} },
    field_policy: snapshot.field_policy || {},
    encrypted: false,
    cached_at: new Date().toISOString(),
  };

  const properties = Array.isArray(snapshot.properties) ? snapshot.properties : [];
  const inventories = Array.isArray(snapshot.inventories)
    ? snapshot.inventories
    : (Array.isArray(snapshot.lookups?.inventories) ? snapshot.lookups.inventories : []);
  const messages = Array.isArray(snapshot.messages) ? snapshot.messages : [];
  const agents = Array.isArray(snapshot.agents) ? snapshot.agents : [];
  const clients = Array.isArray(snapshot.clients) ? snapshot.clients : [];
  const lookups = snapshot.lookups && typeof snapshot.lookups === "object" ? snapshot.lookups : {};
  const fieldsPayload = snapshot.fields && typeof snapshot.fields === "object"
    ? snapshot.fields
    : { fields: [], core_fields: [] };

  if (_memoryDb) {
    for (const s of STORES) _memoryDb[s].clear();
    _memoryDb.meta.set("snapshot", metaRecord);
    for (const p of properties) if (p && p.code) _memoryDb.properties.set(p.code, p);
    for (const inv of inventories) if (inv && inv.code) _memoryDb.inventories.set(inv.code, inv);
    _memoryDb.lookups.set("default", { key: "default", ...lookups });
    for (const m of messages) if (m && m.id != null) _memoryDb.messages.set(m.id, m);
    for (const a of agents) if (a && (a.id != null || a.code)) _memoryDb.agents.set(a.id ?? a.code, a);
    for (const c of clients) if (c && c.id != null) _memoryDb.clients.set(c.id, c);
    _memoryDb.fields.set("default", { key: "default", ...fieldsPayload });
  } else {
    const db = await openDb();
    if (!db) return metaRecord;
    const tx = db.transaction(STORES, "readwrite");
    for (const s of STORES) tx.objectStore(s).clear();
    tx.objectStore("meta").put(metaRecord);
    const propStore = tx.objectStore("properties");
    for (const p of properties) if (p && p.code) propStore.put(p);
    const invStore = tx.objectStore("inventories");
    for (const inv of inventories) if (inv && inv.code) invStore.put(inv);
    tx.objectStore("lookups").put({ key: "default", ...lookups });
    const msgStore = tx.objectStore("messages");
    for (const m of messages) if (m && m.id != null) msgStore.put(m);
    const agentStore = tx.objectStore("agents");
    for (const a of agents) if (a && (a.id != null || a.code)) agentStore.put({ ...a, id: a.id ?? a.code });
    const clientStore = tx.objectStore("clients");
    for (const c of clients) if (c && c.id != null) clientStore.put(c);
    tx.objectStore("fields").put({ key: "default", ...fieldsPayload });
    await txDone(tx);
  }

  setPermissionsContext({ permissions: metaRecord.permissions, field_policy: metaRecord.field_policy });
  setLastSnapshotAt(metaRecord.generated_at);
  requestPersistentStorageOnce();
  return metaRecord;
}

/**
 * Append-only owner chat delta sync (`?after_id=<max>&delta=1`, 90-day sliding window).
 */
export async function syncOwnerChatDelta() {
  const dek = getActiveOwnerDek();
  if (!dek || !_decryptedOwnerCache) return null;
  const maxId = Number(_decryptedOwnerCache.max_message_id || 0);
  if (maxId < 1) return null;

  const headers = { "X-Device-Id": getOrCreateDeviceId(), "X-Device-Label": getDeviceLabel() };
  let delta;
  try {
    delta = await getOfflineSnapshot({ afterId: maxId, delta: true, headers });
  } catch (err) {
    if (err && err.code === "device_revoked") {
      await clearOfflineStore();
    }
    return null;
  }

  const incoming = Array.isArray(delta?.messages) ? delta.messages : [];
  if (!incoming.length) return { added: 0, max_message_id: maxId };

  const cutoffMs = Date.now() - OWNER_CHAT_WINDOW_MS;
  const byId = new Map();
  for (const m of _decryptedOwnerCache.messages || []) {
    const ts = m?.timestamp ? Date.parse(m.timestamp) : Date.now();
    if (!Number.isNaN(ts) && ts >= cutoffMs) byId.set(m.id, m);
  }
  let added = 0;
  for (const m of incoming) {
    if (m && m.id != null && !byId.has(m.id)) {
      byId.set(m.id, m);
      added += 1;
    }
  }
  const merged = [...byId.values()].sort((a, b) => (a.id || 0) - (b.id || 0));
  const nextMax = merged.reduce((mx, m) => Math.max(mx, Number(m?.id || 0)), maxId);

  _decryptedOwnerCache = { ..._decryptedOwnerCache, messages: merged, max_message_id: nextMax };
  buildOwnerSearchIndex(_decryptedOwnerCache);

  const encBlob = await encryptJson(dek, _decryptedOwnerCache);
  await putMeta({ key: "owner_encrypted_payload", ...encBlob });
  const meta = await getSnapshotMeta();
  if (meta) {
    await putMeta({ ...meta, max_message_id: nextMax, generated_at: delta.generated_at || meta.generated_at });
  }
  return { added, max_message_id: nextMax };
}

export async function loadCachedSession(nowMs = Date.now()) {
  const meta = await getSnapshotMeta();
  if (!meta) return { meta: null, expired: true, locked: false };
  const expired = isSnapshotExpired(meta, nowMs);
  if (!expired) {
    setPermissionsContext({ permissions: meta.permissions, field_policy: meta.field_policy });
    setLastSnapshotAt(meta.generated_at);
  }
  const locked = Boolean(meta.encrypted && (!isOwnerUnlocked() || _decryptedOwnerCache === null));
  return { meta, expired, locked };
}

export async function isCurrentSnapshotExpired(nowMs = Date.now()) {
  const meta = await getSnapshotMeta();
  if (!meta) return false;
  return isSnapshotExpired(meta, nowMs);
}

/**
 * Reconcile the cached IndexedDB snapshot against the freshly authenticated server user
 * BEFORE showing any UI (Phase 7 lifecycle):
 *  - Shared-device user switch -> full wipe (including any previous owner PIN wrap).
 *  - Server perm_version changed -> purge stale snapshot & force rebuild before rendering.
 *  - Lease expired while online -> purge & force rebuild.
 */
export async function reconcileOfflineSession(serverUser, { nowMs = Date.now() } = {}) {
  if (!serverUser || !serverUser.code) {
    await clearOfflineStore();
    return { action: "wiped_no_user" };
  }
  _currentUserMeta = serverUser;
  const meta = await getSnapshotMeta();
  if (!meta) return { action: "none" };

  if (meta.user_code && meta.user_code !== serverUser.code) {
    await clearOfflineStore({ keepPinWrap: false });
    return { action: "wiped_user_switch" };
  }

  const serverPermVer = serverUser.perm_version != null ? Number(serverUser.perm_version) : null;
  const cachedPermVer = meta.permissions?.version != null ? Number(meta.permissions.version) : null;
  if (serverPermVer != null && cachedPermVer != null && serverPermVer !== cachedPermVer) {
    await clearOfflineStore({ keepPinWrap: serverUser.role === "owner" });
    await refreshSnapshot(serverUser, { force: true });
    return { action: "purged_perm_change" };
  }

  if (isSnapshotExpired(meta, nowMs)) {
    await clearOfflineStore({ keepPinWrap: serverUser.role === "owner" });
    await refreshSnapshot(serverUser, { force: true });
    return { action: "purged_expired" };
  }

  return { action: "kept" };
}

export async function refreshSnapshot(userMeta = null, { force = false } = {}) {
  if (userMeta) _currentUserMeta = userMeta;
  const activeUser = userMeta || _currentUserMeta;
  const now = Date.now();
  if (!force && _lastRefreshMs && (now - _lastRefreshMs) < REFRESH_THROTTLE_MS) {
    return null;
  }
  if (_refreshInFlight) return _refreshInFlight;

  _refreshInFlight = (async () => {
    try {
      const existing = await getSnapshotMeta();
      if (existing && activeUser?.code && existing.user_code && existing.user_code !== activeUser.code) {
        await clearOfflineStore();
      }
      const headers = { "X-Device-Id": getOrCreateDeviceId(), "X-Device-Label": getDeviceLabel() };
      const snapshot = await getOfflineSnapshot({ headers });
      const meta = await saveSnapshot(snapshot, activeUser);
      _lastRefreshMs = Date.now();
      return meta;
    } catch (err) {
      if (err && err.code === "device_revoked") {
        // Server revoked this device -> wipe local offline snapshot immediately!
        await clearOfflineStore();
      }
      return null;
    } finally {
      _refreshInFlight = null;
    }
  })();

  return _refreshInFlight;
}

async function readSection(storeName, ownerField) {
  const meta = await getSnapshotMeta();
  if (!meta || isSnapshotExpired(meta)) return [];
  if (meta.encrypted) {
    if (!isOwnerUnlocked() || !_decryptedOwnerCache) return [];
    const val = _decryptedOwnerCache[ownerField];
    return Array.isArray(val) ? val : [];
  }
  return readAll(storeName);
}

export const offlineStoreAdapter = {
  getSnapshotMeta,
  getProperties: () => readSection("properties", "properties"),
  getProperty: async (code) => {
    const meta = await getSnapshotMeta();
    if (!meta || isSnapshotExpired(meta)) return null;
    if (meta.encrypted) {
      if (!isOwnerUnlocked() || !_decryptedOwnerCache) return null;
      return (_decryptedOwnerCache.properties || []).find((p) => p.code === code) || null;
    }
    return readOne("properties", code);
  },
  getInventories: () => readSection("inventories", "inventories"),
  getLookups: async () => {
    const meta = await getSnapshotMeta();
    if (!meta || isSnapshotExpired(meta)) return null;
    if (meta.encrypted) {
      return isOwnerUnlocked() && _decryptedOwnerCache ? (_decryptedOwnerCache.lookups || null) : null;
    }
    const row = await readOne("lookups", "default");
    if (!row) return null;
    const { key: _k, ...rest } = row;
    return rest;
  },
  getFields: async () => {
    const meta = await getSnapshotMeta();
    if (!meta || isSnapshotExpired(meta)) return { fields: [], core_fields: [] };
    if (meta.encrypted) {
      return isOwnerUnlocked() && _decryptedOwnerCache
        ? (_decryptedOwnerCache.fields || { fields: [], core_fields: [] })
        : { fields: [], core_fields: [] };
    }
    const row = await readOne("fields", "default");
    if (!row) return { fields: [], core_fields: [] };
    return { fields: row.fields || [], core_fields: row.core_fields || [] };
  },
  getMessages: () => readSection("messages", "messages"),
  getConversations: async () => {
    const meta = await getSnapshotMeta();
    if (!meta || isSnapshotExpired(meta)) return [];
    if (meta.encrypted) {
      return isOwnerUnlocked() && _decryptedOwnerCache ? (_decryptedOwnerCache.conversations || []) : [];
    }
    return [];
  },
  getAgents: () => readSection("agents", "agents"),
  getClients: () => readSection("clients", "clients"),
};

export function initOfflineStore() {
  registerOfflineStore(offlineStoreAdapter);
  if (_lifecycleBound) return;
  _lifecycleBound = true;
  onOwnerLockChange((locked) => {
    if (locked) _decryptedOwnerCache = null;
  });
  if (typeof document !== "undefined" && typeof document.addEventListener === "function") {
    document.addEventListener("visibilitychange", () => {
      if (document.visibilityState === "visible" && _currentUserMeta) {
        refreshSnapshot(_currentUserMeta).catch(() => {});
      }
    });
  }
  onReconnectHint(() => {
    if (_currentUserMeta) {
      refreshSnapshot(_currentUserMeta, { force: true }).catch(() => {});
    }
  });
}
