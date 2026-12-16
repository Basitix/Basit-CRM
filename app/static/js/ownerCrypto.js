/**
 * Owner-tier offline encryption, PIN wrapping, inactivity auto-lock, and in-memory search (Phase 6).
 *
 * Security invariants:
 * - Data Encryption Key (DEK) is a random 256-bit AES-GCM key.
 * - The unwrapped DEK NEVER touches IndexedDB, localStorage, or sessionStorage; it lives only in JS memory.
 * - Only the PBKDF2-wrapped DEK blob `{ salt, iv, wrappedDek, iterations }` is persisted.
 * - Inactivity auto-lock drops the in-memory DEK and clears the decrypted in-memory search index.
 */

const DEVICE_ID_KEY = "basitix.device_id";
const DEFAULT_PBKDF2_ITERATIONS = 200000;
const DEFAULT_AUTO_LOCK_MS = 5 * 60 * 1000; // 5 minutes

let _activeDek = null;
let _autoLockMs = DEFAULT_AUTO_LOCK_MS;
let _autoLockTimer = null;
let _activityBound = false;
let _fallbackDeviceId = "";
let _searchIndex = { properties: [], clients: [], agents: [], messages: [] };
const _lockListeners = new Set();

function subtle() {
  if (!globalThis.crypto || !globalThis.crypto.subtle) {
    throw new Error("WebCrypto is unavailable in this context (requires HTTPS or localhost).");
  }
  return globalThis.crypto.subtle;
}

export function isWebCryptoAvailable() {
  return Boolean(globalThis.crypto && globalThis.crypto.subtle);
}

function toBase64(bytes) {
  const u8 = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
  if (typeof Buffer !== "undefined") return Buffer.from(u8).toString("base64");
  let bin = "";
  for (let i = 0; i < u8.length; i++) bin += String.fromCharCode(u8[i]);
  return btoa(bin);
}

function fromBase64(b64) {
  if (typeof Buffer !== "undefined") return new Uint8Array(Buffer.from(b64, "base64"));
  const bin = atob(b64);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

function randomBytes(len) {
  const out = new Uint8Array(len);
  globalThis.crypto.getRandomValues(out);
  return out;
}

export function getOrCreateDeviceId() {
  try {
    if (typeof localStorage !== "undefined") {
      let id = localStorage.getItem(DEVICE_ID_KEY);
      if (id && id.length >= 8) return id.slice(0, 64);
      id = (globalThis.crypto?.randomUUID?.() || Array.from(randomBytes(16), (b) => b.toString(16).padStart(2, "0")).join(""));
      localStorage.setItem(DEVICE_ID_KEY, id);
      return id;
    }
  } catch { /* ignore storage errors */ }
  if (!_fallbackDeviceId) {
    _fallbackDeviceId = Array.from(randomBytes(16), (b) => b.toString(16).padStart(2, "0")).join("");
  }
  return _fallbackDeviceId;
}

export function getDeviceLabel() {
  if (typeof navigator === "undefined") return "Node Test Device";
  const ua = String(navigator.userAgent || "").trim();
  return ua ? ua.slice(0, 120) : "Browser device";
}

function emitLockChange(locked) {
  for (const fn of _lockListeners) {
    try { fn(locked); } catch { /* ignore listener errors */ }
  }
}

export function onOwnerLockChange(fn) {
  if (typeof fn !== "function") return () => {};
  _lockListeners.add(fn);
  return () => _lockListeners.delete(fn);
}

export function isOwnerUnlocked() {
  return _activeDek !== null;
}

export function getActiveOwnerDek() {
  return _activeDek;
}

export function configureAutoLockMs(ms) {
  const n = Number(ms);
  if (Number.isFinite(n) && n >= 100) {
    _autoLockMs = n;
    if (_activeDek) resetAutoLockTimer();
  }
}

function clearAutoLockTimer() {
  if (_autoLockTimer !== null) {
    clearTimeout(_autoLockTimer);
    _autoLockTimer = null;
  }
}

export function resetAutoLockTimer() {
  clearAutoLockTimer();
  if (!_activeDek) return;
  _autoLockTimer = setTimeout(() => {
    lockOwner();
  }, _autoLockMs);
  if (typeof _autoLockTimer?.unref === "function") _autoLockTimer.unref();
}

function bindActivityListenersOnce() {
  if (_activityBound || typeof window === "undefined" || typeof window.addEventListener !== "function") return;
  _activityBound = true;
  const bump = () => { if (_activeDek) resetAutoLockTimer(); };
  for (const ev of ["pointerdown", "keydown", "scroll", "touchstart"]) {
    window.addEventListener(ev, bump, { passive: true });
  }
}

export function lockOwner() {
  const wasUnlocked = _activeDek !== null;
  _activeDek = null;
  _searchIndex = { properties: [], clients: [], agents: [], messages: [] };
  clearAutoLockTimer();
  if (wasUnlocked) emitLockChange(true);
}

async function deriveKek(pin, saltBytes, iterations) {
  const enc = new TextEncoder();
  const baseKey = await subtle().importKey("raw", enc.encode(String(pin)), "PBKDF2", false, ["deriveKey"]);
  return subtle().deriveKey(
    { name: "PBKDF2", salt: saltBytes, iterations, hash: "SHA-256" },
    baseKey,
    { name: "AES-GCM", length: 256 },
    false,
    ["encrypt", "decrypt"],
  );
}

/**
 * Create a new random 256-bit DEK, wrap it with the owner's PIN via PBKDF2 + AES-GCM,
 * and keep only a non-extractable CryptoKey in memory.
 */
export async function createOwnerPinWrap(pin, { iterations = DEFAULT_PBKDF2_ITERATIONS } = {}) {
  const cleanPin = String(pin || "").trim();
  if (cleanPin.length < 4 || cleanPin.length > 32) {
    throw new Error("PIN must be between 4 and 32 characters.");
  }
  const rawDek = randomBytes(32);
  const salt = randomBytes(16);
  const iv = randomBytes(12);
  const kek = await deriveKek(cleanPin, salt, iterations);
  const wrappedBuf = await subtle().encrypt({ name: "AES-GCM", iv }, kek, rawDek);

  // Import DEK into memory as non-extractable; zero the temporary raw buffer immediately.
  const dek = await subtle().importKey("raw", rawDek, { name: "AES-GCM", length: 256 }, false, ["encrypt", "decrypt"]);
  rawDek.fill(0);

  _activeDek = dek;
  bindActivityListenersOnce();
  resetAutoLockTimer();
  emitLockChange(false);

  return {
    dek,
    wrap: {
      v: 1,
      alg: "PBKDF2-SHA256-AES256GCM",
      iterations,
      salt: toBase64(salt),
      iv: toBase64(iv),
      wrappedDek: toBase64(new Uint8Array(wrappedBuf)),
    },
  };
}

/**
 * Unwrap the persisted DEK using the owner's PIN and keep it in memory until lock/auto-lock.
 */
export async function unlockOwnerWithPin(pin, wrap) {
  if (!wrap || !wrap.salt || !wrap.iv || !wrap.wrappedDek) {
    throw new Error("Offline PIN is not configured on this device.");
  }
  const salt = fromBase64(wrap.salt);
  const iv = fromBase64(wrap.iv);
  const wrappedBytes = fromBase64(wrap.wrappedDek);
  const iterations = Number(wrap.iterations || DEFAULT_PBKDF2_ITERATIONS);
  const kek = await deriveKek(String(pin || "").trim(), salt, iterations);

  let rawDekBuf;
  try {
    rawDekBuf = await subtle().decrypt({ name: "AES-GCM", iv }, kek, wrappedBytes);
  } catch {
    throw new Error("Incorrect PIN.");
  }

  const rawDek = new Uint8Array(rawDekBuf);
  const dek = await subtle().importKey("raw", rawDek, { name: "AES-GCM", length: 256 }, false, ["encrypt", "decrypt"]);
  rawDek.fill(0);

  _activeDek = dek;
  bindActivityListenersOnce();
  resetAutoLockTimer();
  emitLockChange(false);
  return dek;
}

export async function encryptJson(dek, data) {
  if (!dek) throw new Error("Encryption key is locked.");
  const iv = randomBytes(12);
  const plain = new TextEncoder().encode(JSON.stringify(data));
  const ct = await subtle().encrypt({ name: "AES-GCM", iv }, dek, plain);
  return { v: 1, iv: toBase64(iv), ct: toBase64(new Uint8Array(ct)) };
}

export async function decryptJson(dek, blob) {
  if (!dek) throw new Error("Encryption key is locked.");
  if (!blob || !blob.iv || !blob.ct) throw new Error("Corrupted encrypted payload.");
  const iv = fromBase64(blob.iv);
  const ct = fromBase64(blob.ct);
  const plainBuf = await subtle().decrypt({ name: "AES-GCM", iv }, dek, ct);
  return JSON.parse(new TextDecoder().decode(plainBuf));
}

// ---------------- Decrypted In-Memory Search Index (cleared on lock) ----------------

function normalizeSearchText(str) {
  return String(str || "")
    .toLowerCase()
    .replace(/[أإآ]/g, "ا")
    .replace(/ة/g, "ه")
    .replace(/ى/g, "ي")
    .replace(/\s+/g, " ")
    .trim();
}

export function buildOwnerSearchIndex(snapshot) {
  if (!_activeDek || !snapshot) {
    _searchIndex = { properties: [], clients: [], agents: [], messages: [] };
    return;
  }
  const indexList = (rows, fieldsFn) =>
    (Array.isArray(rows) ? rows : []).map((row) => ({
      row,
      hay: normalizeSearchText(fieldsFn(row).filter(Boolean).join(" ")),
    }));

  _searchIndex = {
    properties: indexList(snapshot.properties, (p) => [p.code, p.title, p.city, p.address, p.property_type, p.description, p.contact_info]),
    clients: indexList(snapshot.clients, (c) => [c.name, c.phone, c.notes, c.label]),
    agents: indexList(snapshot.agents, (a) => [a.name, a.display_name, a.code]),
    messages: indexList(snapshot.messages, (m) => [m.body, m.sender_phone, m.recipient_phone]),
  };
}

export function searchOwnerMemory(query, { limit = 50 } = {}) {
  if (!_activeDek) return { properties: [], clients: [], agents: [], messages: [], locked: true };
  const tokens = normalizeSearchText(query).split(" ").filter(Boolean);
  if (!tokens.length) return { properties: [], clients: [], agents: [], messages: [], locked: false };
  const match = (entries) => {
    const out = [];
    for (const item of entries) {
      if (tokens.every((tok) => item.hay.includes(tok))) {
        out.push(item.row);
        if (out.length >= limit) break;
      }
    }
    return out;
  };
  return {
    properties: match(_searchIndex.properties),
    clients: match(_searchIndex.clients),
    agents: match(_searchIndex.agents),
    messages: match(_searchIndex.messages),
    locked: false,
  };
}

export function resetOwnerCryptoForTests() {
  lockOwner();
  _autoLockMs = DEFAULT_AUTO_LOCK_MS;
  _fallbackDeviceId = "";
  _lockListeners.clear();
}
