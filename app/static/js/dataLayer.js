/**
 * Single frontend data-layer module (Read-Only Offline PWA — Phase 4).
 *
 * UI screens call domain functions here (getProperties, getProperty, getInventories, ...)
 * and never call fetch() directly. Only this module knows about network vs. offline cache.
 *
 * Offline detection is driven strictly by failed network requests (status 0 / network error),
 * never by navigator.onLine. The browser "online" event is used solely as a hint to retry.
 */
import { api as defaultApi, ApiError, setOfflineGuard } from "./api.js";

let _api = defaultApi;
let _fetch = (...args) => globalThis.fetch(...args);
let _offlineStore = null;
let _offline = false;
let _lastSnapshotAt = null;
let _permissions = { version: 0, can: {} };
let _fieldPolicy = {};

const _offlineListeners = new Set();
const _reconnectHintListeners = new Set();

function _emitOfflineChange() {
  for (const fn of _offlineListeners) {
    try { fn(_offline); } catch { /* listener error must not break data layer */ }
  }
}

export function isOffline() {
  return _offline;
}
setOfflineGuard(isOffline);

export function setOffline(next) {
  const val = Boolean(next);
  if (val === _offline) return;
  _offline = val;
  _emitOfflineChange();
}

export function markOnline() {
  setOffline(false);
}

export function markOffline() {
  setOffline(true);
}

export function onOfflineChange(fn) {
  if (typeof fn !== "function") return () => {};
  _offlineListeners.add(fn);
  return () => _offlineListeners.delete(fn);
}

export function onReconnectHint(fn) {
  if (typeof fn !== "function") return () => {};
  _reconnectHintListeners.add(fn);
  return () => _reconnectHintListeners.delete(fn);
}

if (typeof window !== "undefined" && typeof window.addEventListener === "function") {
  // Use browser "online" event strictly as a hint to retry; never flip _offline=false until a request succeeds.
  window.addEventListener("online", () => {
    for (const fn of _reconnectHintListeners) {
      try { fn(); } catch { /* ignore */ }
    }
  });
}

export function registerOfflineStore(store) {
  _offlineStore = store || null;
}

export function getOfflineStore() {
  return _offlineStore;
}

export function setLastSnapshotAt(iso) {
  _lastSnapshotAt = iso || null;
}

export function getLastSnapshotAt() {
  return _lastSnapshotAt;
}

/** Configure network adapters (primarily for unit tests). */
export function configureDataLayer({ apiClient, fetchClient } = {}) {
  if (apiClient) _api = apiClient;
  if (fetchClient) _fetch = fetchClient;
}

export function resetDataLayerForTests() {
  _api = defaultApi;
  _fetch = (...args) => globalThis.fetch(...args);
  _offlineStore = null;
  _offline = false;
  _lastSnapshotAt = null;
  _permissions = { version: 0, can: {} };
  _fieldPolicy = {};
  _offlineListeners.clear();
  _reconnectHintListeners.clear();
}

// ---------------- Cached permissions & field policy (UX hints only) ----------------

export function setPermissionsContext({ permissions, field_policy } = {}) {
  if (permissions && typeof permissions === "object") {
    _permissions = {
      version: Number(permissions.version || 0),
      can: { ...(permissions.can || {}) },
    };
  }
  if (field_policy && typeof field_policy === "object") {
    _fieldPolicy = { ...field_policy };
  }
}

export function getPermissionsContext() {
  return {
    permissions: { version: _permissions.version, can: { ..._permissions.can } },
    field_policy: { ..._fieldPolicy },
  };
}

export function can(capability) {
  return Boolean(_permissions.can && _permissions.can[capability]);
}

export function getFieldPolicy() {
  return { ..._fieldPolicy };
}

export function isFieldPrivateInPolicy(entity, fieldName) {
  return Object.prototype.hasOwnProperty.call(_fieldPolicy, `${entity}.${fieldName}`);
}

// ---------------- Internal network & fallback helpers ----------------

function isNetworkFailure(err) {
  if (!err) return false;
  if (err.name === "AbortError") return false;
  if (err instanceof ApiError && err.status === 0 && err.code === "network") return true;
  if (err.status === 0 && (err.code === "network" || !err.code)) return true;
  if (err instanceof TypeError) return true;
  return false;
}

function makeOfflineReadOnlyError() {
  return new ApiError(0, {
    code: "offline_readonly",
    message: "Available when you're online.",
  });
}

function makeOnlineOnlyError() {
  return new ApiError(0, {
    code: "online_only",
    message: "Available when you're online.",
  });
}

async function networkRead(path, opts) {
  try {
    const res = await _api(path, opts);
    markOnline();
    return res;
  } catch (err) {
    if (isNetworkFailure(err)) markOffline();
    throw err;
  }
}

async function networkWrite(path, opts) {
  if (_offline) {
    throw makeOfflineReadOnlyError();
  }
  try {
    const res = await _api(path, opts);
    markOnline();
    return res;
  } catch (err) {
    if (isNetworkFailure(err)) markOffline();
    throw err;
  }
}

function toSearchParams(params) {
  if (!params) return new URLSearchParams();
  if (params instanceof URLSearchParams) return new URLSearchParams(params.toString());
  if (typeof params === "string") return new URLSearchParams(params.startsWith("?") ? params.slice(1) : params);
  const qs = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v === undefined || v === null || v === "") continue;
    if (Array.isArray(v)) {
      for (const item of v) {
        if (item !== undefined && item !== null && item !== "") qs.append(k, String(item));
      }
    } else {
      qs.set(k, String(v));
    }
  }
  return qs;
}

function splitMultiValues(qs, key) {
  const out = [];
  for (const raw of qs.getAll(key)) {
    for (const part of String(raw || "").split(",")) {
      const s = part.trim().toLowerCase();
      if (s) out.push(s);
    }
  }
  return out;
}

function applyOfflinePropertyQuery(rows, qs) {
  const list = Array.isArray(rows) ? [...rows] : [];
  const q = (qs.get("q") || "").trim().toLowerCase();
  const cities = splitMultiValues(qs, "city");
  const types = splitMultiValues(qs, "property_type");
  const txns = splitMultiValues(qs, "transaction");
  const avails = splitMultiValues(qs, "availability");
  const statuses = splitMultiValues(qs, "status");
  const minPrice = qs.get("min_price") ? Number(qs.get("min_price")) : null;
  const maxPrice = qs.get("max_price") ? Number(qs.get("max_price")) : null;
  const minArea = qs.get("min_area") ? Number(qs.get("min_area")) : null;
  const maxArea = qs.get("max_area") ? Number(qs.get("max_area")) : null;

  let filtered = list.filter((p) => {
    if (!p) return false;
    if (q) {
      const hay = [p.code, p.title, p.city, p.governorate, p.district, p.property_type, p.address, p.description]
        .filter(Boolean)
        .join(" ")
        .toLowerCase();
      if (!hay.includes(q)) return false;
    }
    if (cities.length && !cities.includes(String(p.city || "").trim().toLowerCase())) return false;
    if (types.length && !types.includes(String(p.property_type || p.type || "").trim().toLowerCase())) return false;
    if (txns.length && !txns.includes(String(p.transaction || "").trim().toLowerCase())) return false;
    if (avails.length && !avails.includes(String(p.availability || "").trim().toLowerCase())) return false;
    if (statuses.length && !statuses.includes(String(p.status || "").trim().toLowerCase())) return false;
    if (minPrice !== null && Number.isFinite(minPrice) && (p.price == null || Number(p.price) < minPrice)) return false;
    if (maxPrice !== null && Number.isFinite(maxPrice) && (p.price == null || Number(p.price) > maxPrice)) return false;
    if (minArea !== null && Number.isFinite(minArea) && (p.area == null || Number(p.area) < minArea)) return false;
    if (maxArea !== null && Number.isFinite(maxArea) && (p.area == null || Number(p.area) > maxArea)) return false;
    return true;
  });

  const sortParam = (qs.get("sort") || "").trim();
  if (sortParam) {
    const specs = sortParam.split(",").map((part) => {
      const [col, dirRaw] = part.split(":");
      return { col: (col || "").trim(), dir: (dirRaw || qs.get("dir") || "asc").toLowerCase() === "desc" ? -1 : 1 };
    }).filter((s) => s.col);
    if (specs.length) {
      filtered.sort((a, b) => {
        for (const { col, dir } of specs) {
          const av = a[col];
          const bv = b[col];
          if (av == null && bv == null) continue;
          if (av == null) return 1;
          if (bv == null) return -1;
          if (typeof av === "number" && typeof bv === "number") {
            if (av !== bv) return (av - bv) * dir;
          } else {
            const cmp = String(av).localeCompare(String(bv), undefined, { numeric: true, sensitivity: "base" });
            if (cmp !== 0) return cmp * dir;
          }
        }
        return 0;
      });
    }
  }

  const page = Math.max(1, parseInt(qs.get("page") || "1", 10) || 1);
  const perPage = Math.max(1, Math.min(200, parseInt(qs.get("per_page") || "25", 10) || 25));
  const total = filtered.length;
  const start = (page - 1) * perPage;
  const items = filtered.slice(start, start + perPage);
  return { items, total, page, per_page: perPage };
}

async function readSnapshotTimestamp() {
  if (_offlineStore && typeof _offlineStore.getSnapshotMeta === "function") {
    const meta = await _offlineStore.getSnapshotMeta();
    if (meta && meta.generated_at) return meta.generated_at;
  }
  return _lastSnapshotAt;
}

// ---------------- Declarative screen cache policy (Section 4 & Phase 8) ----------------

export const SCREEN_CACHE_POLICY = {
  workspace: "cacheable",
  inventories: "cacheable",
  whatsapp: "cacheable",
  clients: "owner_only_cache",
  agents: "owner_only_cache",
  home: "online_only",
  accounts: "online_only",
  audit: "online_only",
  settings: "online_only",
  updates: "online_only",
  about: "static",
};

export function getScreenCacheMode(routeId, role = "agent") {
  const mode = SCREEN_CACHE_POLICY[routeId] || "online_only";
  if (mode === "static") return "static";
  if (mode === "cacheable") return "cacheable";
  if (mode === "owner_only_cache") {
    if (role === "owner") return "cacheable";
    return routeId === "clients" ? "private_locked" : "online_only";
  }
  return "online_only";
}

// ---------------- Offline Snapshot API ----------------

export async function getOfflineSnapshot({ afterId = null, delta = false, headers = {} } = {}) {
  const qs = new URLSearchParams();
  if (afterId != null) qs.set("after_id", String(afterId));
  if (delta) qs.set("delta", "1");
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return networkRead(`/offline/snapshot${suffix}`, { coreBrain: false, headers });
}

export async function getOfflineDevices(headers = {}) {
  if (_offline) throw makeOnlineOnlyError();
  return networkRead("/offline/devices", { headers });
}

export async function revokeOfflineDevice(deviceId) {
  return networkWrite(`/offline/devices/${encodeURIComponent(deviceId)}/revoke`, { method: "POST", body: {} });
}

export async function deleteOfflineDevice(deviceId) {
  return networkWrite(`/offline/devices/${encodeURIComponent(deviceId)}`, { method: "DELETE", body: {} });
}

// ---------------- Properties & HQ Inventory (cacheable reads) ----------------

export async function getProperties(params = {}) {
  const qs = toSearchParams(params);
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  try {
    return await networkRead(`/properties${suffix}`);
  } catch (err) {
    if (isNetworkFailure(err) && _offlineStore && typeof _offlineStore.getProperties === "function") {
      const cached = await _offlineStore.getProperties();
      const paged = applyOfflinePropertyQuery(cached, qs);
      const snapshotAt = await readSnapshotTimestamp();
      return { ...paged, _offline: true, _snapshotAt: snapshotAt };
    }
    throw err;
  }
}

export async function getProperty(code) {
  const enc = encodeURIComponent(code);
  try {
    return await networkRead(`/properties/${enc}`);
  } catch (err) {
    if (isNetworkFailure(err) && _offlineStore && typeof _offlineStore.getProperty === "function") {
      const prop = await _offlineStore.getProperty(code);
      if (prop) {
        const snapshotAt = await readSnapshotTimestamp();
        return { property: prop, _offline: true, _snapshotAt: snapshotAt };
      }
    }
    throw err;
  }
}

export async function getPropertyFilterOptions() {
  try {
    return await networkRead("/properties/filter-options");
  } catch (err) {
    if (isNetworkFailure(err) && _offlineStore) {
      if (typeof _offlineStore.getLookups === "function") {
        const lookups = await _offlineStore.getLookups();
        if (lookups) return { ...lookups, _offline: true };
      }
      if (typeof _offlineStore.getProperties === "function") {
        const props = (await _offlineStore.getProperties()) || [];
        const uniq = (fn) => [...new Set(props.map(fn).filter(Boolean))].sort();
        return {
          cities: uniq((p) => p.city),
          property_types: uniq((p) => p.property_type || p.type),
          transactions: uniq((p) => p.transaction),
          availabilities: uniq((p) => p.availability),
          statuses: uniq((p) => p.status),
          _offline: true,
        };
      }
    }
    throw err;
  }
}

export async function getInventories() {
  try {
    return await networkRead("/inventories");
  } catch (err) {
    if (isNetworkFailure(err) && _offlineStore && typeof _offlineStore.getInventories === "function") {
      const inventories = (await _offlineStore.getInventories()) || [];
      const snapshotAt = await readSnapshotTimestamp();
      return { inventories, _offline: true, _snapshotAt: snapshotAt };
    }
    throw err;
  }
}

export async function getFields({ scope = "", archived = false } = {}) {
  const qs = new URLSearchParams();
  if (archived) qs.set("archived", "1");
  if (scope) qs.set("scope", scope);
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  try {
    return await networkRead(`/fields${suffix}`);
  } catch (err) {
    if (isNetworkFailure(err) && _offlineStore && typeof _offlineStore.getFields === "function") {
      const cached = await _offlineStore.getFields(scope);
      if (cached) return { ...cached, _offline: true };
    }
    throw err;
  }
}

export async function getInventoryEntries(invCode, params = {}) {
  const qs = toSearchParams(params);
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  try {
    return await networkRead(`/inventories/${encodeURIComponent(invCode)}/entries${suffix}`);
  } catch (err) {
    if (isNetworkFailure(err) && _offlineStore && typeof _offlineStore.getInventoryEntries === "function") {
      const cached = await _offlineStore.getInventoryEntries(invCode, qs);
      if (cached) {
        const snapshotAt = await readSnapshotTimestamp();
        return { ...cached, _offline: true, _snapshotAt: snapshotAt };
      }
    }
    throw err;
  }
}

// ---------------- Online-only reads (never served from offline cache) ----------------

export async function getPropertyHistory(code) {
  if (_offline) throw makeOnlineOnlyError();
  return networkRead(`/properties/${encodeURIComponent(code)}/history`);
}

export async function getPropertyAccessCandidates() {
  if (_offline) throw makeOnlineOnlyError();
  return networkRead("/properties/access-candidates");
}

export async function getForwardTargets(params = {}) {
  if (_offline) throw makeOnlineOnlyError();
  const qs = toSearchParams(params);
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return networkRead(`/clients/forward-targets${suffix}`);
}

export async function getAiParseStatus() {
  if (_offline) throw makeOnlineOnlyError();
  return networkRead("/properties/ai-parse/status");
}

export async function exportProperties(params = {}, { fallbackError = "Could not download Excel sheet." } = {}) {
  if (_offline) throw makeOnlineOnlyError();
  const qs = toSearchParams(params);
  let res;
  try {
    const req = _fetch(`/api/properties/export?${qs.toString()}`, {
      method: "GET",
      credentials: "same-origin",
      cache: "no-store",
    });
    res = await (globalThis.CoreBrain
      ? globalThis.CoreBrain.run([["cerebellum", "Exporting Excel sheet"]], req)
      : req);
  } catch (err) {
    if (isNetworkFailure(err)) markOffline();
    throw new ApiError(0, { code: "network", message: "Cannot reach the server. Check that Basit CRM is running." });
  }
  markOnline();
  if (!res.ok) {
    const data = await res.json().catch(() => null);
    throw new ApiError(res.status, (data && data.error) || { message: fallbackError }, data);
  }
  const blob = await res.blob();
  const disp = res.headers.get("Content-Disposition") || "";
  const m = disp.match(/filename="?([^";\n]+)"?/i);
  const filename = m?.[1]?.trim() || "hq-inventory.xlsx";
  return { blob, filename };
}

// ---------------- Mutations (blocked when offline; server is authority) ----------------

export async function createProperty(body) {
  return networkWrite("/properties", { method: "POST", body });
}

export async function updateProperty(code, body) {
  return networkWrite(`/properties/${encodeURIComponent(code)}`, { method: "PATCH", body });
}

export async function deleteProperty(code, { fromInventory = false } = {}) {
  const qs = fromInventory ? "?from_inventory=1" : "";
  return networkWrite(`/properties/${encodeURIComponent(code)}${qs}`, { method: "DELETE", body: {} });
}

export async function unpublishProperty(code) {
  return networkWrite(`/properties/${encodeURIComponent(code)}/unpublish`, { method: "POST", body: {} });
}

export async function setPropertyAccess(code, body, { isPublished = false } = {}) {
  const path = isPublished
    ? `/properties/${encodeURIComponent(code)}/access`
    : `/properties/${encodeURIComponent(code)}/publish`;
  return networkWrite(path, { method: isPublished ? "PUT" : "POST", body });
}

export async function syncPropertyInventories(code, inventoryCodes) {
  return networkWrite(`/properties/${encodeURIComponent(code)}/inventories`, {
    method: "PUT",
    body: { inventory_codes: inventoryCodes },
  });
}

export async function aiParseProperty(body, opts = {}) {
  return networkWrite("/properties/ai-parse", { method: "POST", body, ...opts });
}

export async function createInventory(body) {
  return networkWrite("/inventories", { method: "POST", body });
}

export async function updateInventory(code, body) {
  return networkWrite(`/inventories/${encodeURIComponent(code)}`, { method: "PATCH", body });
}

export async function deleteInventory(code) {
  return networkWrite(`/inventories/${encodeURIComponent(code)}`, { method: "DELETE", body: {} });
}

export async function addInventoryEntry(invCode, centralCode) {
  return networkWrite(`/inventories/${encodeURIComponent(invCode)}/entries`, {
    method: "POST",
    body: { central_code: centralCode },
  });
}

export async function deleteInventoryEntry(entryCode) {
  return networkWrite(`/entries/${encodeURIComponent(entryCode)}`, { method: "DELETE", body: {} });
}

export async function createField(body) {
  return networkWrite("/fields", { method: "POST", body });
}

export async function updateField(key, body) {
  return networkWrite(`/fields/${encodeURIComponent(key)}`, { method: "PATCH", body });
}

export async function deleteField(key, { permanent = false } = {}) {
  const qs = permanent ? "?permanent=1" : "";
  return networkWrite(`/fields/${encodeURIComponent(key)}${qs}`, { method: "DELETE", body: {} });
}

export async function updateCoreField(key, body) {
  return networkWrite(`/fields/core/${encodeURIComponent(key)}`, { method: "PATCH", body });
}

export async function deleteCoreField(key) {
  return networkWrite(`/fields/core/${encodeURIComponent(key)}`, { method: "DELETE", body: {} });
}

export async function deleteFieldMedia(id) {
  return networkWrite(`/fields/media/${encodeURIComponent(id)}`, { method: "DELETE", body: {} });
}

export async function deleteMedia(mediaId) {
  return networkWrite(`/media/${encodeURIComponent(mediaId)}`, { method: "DELETE", body: {} });
}

// ---------------- Clients (owner-only encrypted cache; private for agents) ----------------

export async function getClients(params = {}) {
  const qs = toSearchParams(params);
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  try {
    return await networkRead(`/clients${suffix}`);
  } catch (err) {
    if (isNetworkFailure(err) && _offlineStore && typeof _offlineStore.getClients === "function") {
      const all = (await _offlineStore.getClients()) || [];
      const q = (qs.get("q") || "").trim().toLowerCase();
      const agentFilter = (qs.get("agent") || "").trim();
      let filtered = all.filter((c) => {
        if (!c) return false;
        if (agentFilter && agentFilter !== "all" && agentFilter !== "unassigned") {
          const code = c.owner_agent?.code || c.agent_code || "";
          if (code && code !== agentFilter) return false;
        }
        if (q) {
          const hay = [c.name, c.phone, c.label, c.notes].filter(Boolean).join(" ").toLowerCase();
          if (!hay.includes(q)) return false;
        }
        return true;
      });
      const page = Math.max(1, parseInt(qs.get("page") || "1", 10) || 1);
      const perPage = Math.max(1, Math.min(200, parseInt(qs.get("per_page") || "25", 10) || 25));
      const start = (page - 1) * perPage;
      return {
        items: filtered.slice(start, start + perPage),
        total: filtered.length,
        page,
        per_page: perPage,
        _offline: true,
        _snapshotAt: await readSnapshotTimestamp(),
      };
    }
    throw err;
  }
}

export async function getClient(clientId) {
  try {
    return await networkRead(`/clients/${encodeURIComponent(clientId)}`);
  } catch (err) {
    if (isNetworkFailure(err) && _offlineStore && typeof _offlineStore.getClients === "function") {
      const all = (await _offlineStore.getClients()) || [];
      const found = all.find((c) => String(c.id) === String(clientId));
      if (found) {
        return {
          client: found,
          conflicts: [],
          viewings: [],
          waitlist: [],
          _offline: true,
          _snapshotAt: await readSnapshotTimestamp(),
        };
      }
    }
    throw err;
  }
}

export async function getClientAgents() {
  try {
    return await networkRead("/clients/agents");
  } catch (err) {
    if (isNetworkFailure(err) && _offlineStore && typeof _offlineStore.getAgents === "function") {
      const agents = (await _offlineStore.getAgents()) || [];
      return {
        agents: agents.map((a) => ({ code: a.code, name: a.name || a.display_name || a.code, count: 0 })),
        all_count: 0,
        unassigned_count: 0,
        _offline: true,
      };
    }
    throw err;
  }
}

export async function getClientChat(clientId, params = {}) {
  const qs = toSearchParams(params);
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  try {
    return await networkRead(`/clients/${encodeURIComponent(clientId)}/chat${suffix}`);
  } catch (err) {
    if (isNetworkFailure(err) && _offlineStore && typeof _offlineStore.getMessages === "function") {
      const [msgs, convs] = await Promise.all([
        _offlineStore.getMessages(),
        typeof _offlineStore.getConversations === "function" ? _offlineStore.getConversations() : [],
      ]);
      const convIds = new Set(
        (convs || []).filter((c) => String(c.contact_id) === String(clientId)).map((c) => c.id),
      );
      const filtered = (msgs || []).filter((m) => convIds.has(m.conversation_id));
      return {
        client_id: Number(clientId),
        messages: filtered,
        markers: [],
        has_more: false,
        next_before: null,
        _offline: true,
      };
    }
    throw err;
  }
}

// ---------------- WhatsApp / Chats (cacheable: agent non-phone + tombstones; owner 90d encrypted) ----------------

export async function getWhatsAppStatus() {
  try {
    return await networkRead("/whatsapp/status");
  } catch (err) {
    if (isNetworkFailure(err) && _offlineStore) {
      return { configured: true, connected: false, provider: "offline", _offline: true };
    }
    throw err;
  }
}

export async function getWhatsAppAgents() {
  try {
    return await networkRead("/whatsapp/agents");
  } catch (err) {
    if (isNetworkFailure(err) && _offlineStore && typeof _offlineStore.getAgents === "function") {
      const agents = (await _offlineStore.getAgents()) || [];
      return {
        agents: agents.map((a) => ({ code: a.code, name: a.name || a.display_name || a.code, unread: 0 })),
        _offline: true,
      };
    }
    throw err;
  }
}

export async function getConversations(path = "/whatsapp/conversations") {
  try {
    return await networkRead(path);
  } catch (err) {
    if (isNetworkFailure(err) && _offlineStore && typeof _offlineStore.getMessages === "function") {
      const [msgs, convs, clients] = await Promise.all([
        _offlineStore.getMessages(),
        typeof _offlineStore.getConversations === "function" ? _offlineStore.getConversations() : [],
        typeof _offlineStore.getClients === "function" ? _offlineStore.getClients() : [],
      ]);
      const clientById = new Map((clients || []).map((c) => [c.id, c]));
      const lastMsgByConv = new Map();
      for (const m of msgs || []) {
        const prev = lastMsgByConv.get(m.conversation_id);
        if (!prev || (m.id || 0) > (prev.id || 0)) lastMsgByConv.set(m.conversation_id, m);
      }
      const list = (convs && convs.length)
        ? convs.map((c) => {
            const cl = clientById.get(c.contact_id);
            const last = lastMsgByConv.get(c.id);
            return {
              id: c.id,
              contact_id: c.contact_id,
              contact_name: cl?.name || cl?.phone || `#${c.id}`,
              contact_phone: cl?.phone || "",
              last_message: last ? (last.locked ? "This message is private. Get online to see it." : (last.body || "")) : "",
              last_timestamp: last?.timestamp || c.last_inbound_at || null,
              unread_count: 0,
              _offline: true,
            };
          })
        : [...lastMsgByConv.entries()].map(([cid, last]) => ({
            id: cid,
            contact_name: `Chat #${cid}`,
            contact_phone: "",
            last_message: last.locked ? "This message is private. Get online to see it." : (last.body || ""),
            last_timestamp: last.timestamp || null,
            unread_count: 0,
            _offline: true,
          }));
      return { conversations: list, _offline: true, _snapshotAt: await readSnapshotTimestamp() };
    }
    throw err;
  }
}

export async function getConversationDetail(path, conversationId) {
  try {
    return await networkRead(path);
  } catch (err) {
    if (isNetworkFailure(err) && _offlineStore && typeof _offlineStore.getMessages === "function") {
      const [msgs, convs, clients] = await Promise.all([
        _offlineStore.getMessages(),
        typeof _offlineStore.getConversations === "function" ? _offlineStore.getConversations() : [],
        typeof _offlineStore.getClients === "function" ? _offlineStore.getClients() : [],
      ]);
      const cid = Number(conversationId);
      const conv = (convs || []).find((c) => Number(c.id) === cid);
      const cl = conv ? (clients || []).find((c) => c.id === conv.contact_id) : null;
      const convMsgs = (msgs || [])
        .filter((m) => Number(m.conversation_id) === cid)
        .sort((a, b) => (a.id || 0) - (b.id || 0));
      return {
        conversation: {
          id: cid,
          contact_id: conv?.contact_id || null,
          contact_name: cl?.name || `Chat #${cid}`,
          contact_phone: cl?.phone || "",
          _offline: true,
        },
        messages: convMsgs,
        has_more: false,
        _offline: true,
      };
    }
    throw err;
  }
}

// ---------------- Agents (owner cached agent list; stats & charts are strictly online-only) ----------------

export async function getAgentsOverview(qs = "", opts = {}) {
  const suffix = qs ? `?${qs}` : "";
  try {
    return await networkRead(`/agents/overview${suffix}`, opts);
  } catch (err) {
    if (isNetworkFailure(err) && _offlineStore && typeof _offlineStore.getAgents === "function") {
      const agents = (await _offlineStore.getAgents()) || [];
      return {
        agents: agents.map((a) => ({
          code: a.code,
          name: a.name || a.display_name || a.code,
          display_name: a.name || a.display_name || a.code,
          status: a.status || "active",
        })),
        kpis: null,
        stats_online_only: true,
        _offline: true,
        _snapshotAt: await readSnapshotTimestamp(),
      };
    }
    throw err;
  }
}

export async function getAgentDetail(agentCode, qs = "", opts = {}) {
  const suffix = qs ? `?${qs}` : "";
  try {
    return await networkRead(`/agents/${encodeURIComponent(agentCode)}${suffix}`, opts);
  } catch (err) {
    if (isNetworkFailure(err) && _offlineStore && typeof _offlineStore.getAgents === "function") {
      const [agents, clients] = await Promise.all([
        _offlineStore.getAgents(),
        typeof _offlineStore.getClients === "function" ? _offlineStore.getClients() : [],
      ]);
      const ag = (agents || []).find((a) => a.code === agentCode) || { code: agentCode, name: agentCode };
      return {
        agent: { code: ag.code, name: ag.name || ag.display_name || ag.code, status: ag.status || "active" },
        clients: (clients || []).filter((c) => c.owner_agent?.code === agentCode || c.agent_code === agentCode),
        stats_online_only: true,
        _offline: true,
        _snapshotAt: await readSnapshotTimestamp(),
      };
    }
    throw err;
  }
}
