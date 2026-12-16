import test from "node:test";
import assert from "node:assert/strict";

import { ApiError } from "../../app/static/js/api.js";
import { configureDataLayer, resetDataLayerForTests, registerOfflineStore } from "../../app/static/js/dataLayer.js";
import {
  configureAutoLockMs,
  createOwnerPinWrap,
  decryptJson,
  encryptJson,
  isOwnerUnlocked,
  lockOwner,
  resetOwnerCryptoForTests,
  searchOwnerMemory,
  unlockOwnerWithPin,
} from "../../app/static/js/ownerCrypto.js";
import {
  getSnapshotMeta,
  isOwnerSnapshotLocked,
  offlineStoreAdapter,
  refreshSnapshot,
  resetOfflineStoreForTests,
  saveSnapshot,
  setupOwnerPin,
  syncOwnerChatDelta,
  unlockOwnerOffline,
  useMemoryOfflineStoreForTests,
} from "../../app/static/js/offlineStore.js";

test("ownerCrypto: PBKDF2 PIN wrapping, AES-GCM round-trip, wrong PIN rejection, and auto-lock", async () => {
  resetOwnerCryptoForTests();

  const { dek, wrap } = await createOwnerPinWrap("4829", { iterations: 10000 });
  assert.equal(isOwnerUnlocked(), true);
  assert.ok(wrap.salt && wrap.iv && wrap.wrappedDek);

  const blob = await encryptJson(dek, { secret: "01012345678", name: "Ahmed" });
  assert.ok(blob.iv && blob.ct);
  assert.equal(blob.ct.includes("01012345678"), false);

  // Lock drops in-memory DEK.
  lockOwner();
  assert.equal(isOwnerUnlocked(), false);

  // Wrong PIN fails cleanly.
  await assert.rejects(() => unlockOwnerWithPin("0000", wrap), /Incorrect PIN/);
  assert.equal(isOwnerUnlocked(), false);

  // Correct PIN unwraps DEK and decrypts payload.
  const unwrapped = await unlockOwnerWithPin("4829", wrap);
  assert.equal(isOwnerUnlocked(), true);
  const plain = await decryptJson(unwrapped, blob);
  assert.deepEqual(plain, { secret: "01012345678", name: "Ahmed" });

  // Inactivity auto-lock drops DEK automatically.
  configureAutoLockMs(120);
  await new Promise((r) => setTimeout(r, 180));
  assert.equal(isOwnerUnlocked(), false);
});

test("owner tier: zero plaintext in IndexedDB, PIN unlock restores in-memory search, and delta chat sync appends", async () => {
  resetDataLayerForTests();
  resetOwnerCryptoForTests();
  resetOfflineStoreForTests();
  const mem = useMemoryOfflineStoreForTests();
  registerOfflineStore(offlineStoreAdapter);

  const futureIso = new Date(Date.now() + 24 * 3600 * 1000).toISOString();
  const ownerSnapshot = {
    generated_at: "2026-12-03T10:00:00Z",
    expires_at: futureIso,
    user: { id: 1, code: "OWN01", role: "owner", name: "Boss" },
    permissions: { version: 1, can: { "properties.view": true, "clients.view": true } },
    field_policy: {},
    properties: [{ code: "P-900", title: "شقة المعادي", city: "Cairo", price: 4200000, contact_info: "01099887766" }],
    clients: [{ id: 10, name: "طارق حسن", phone: "201055544433", notes: "VIP buyer" }],
    agents: [{ id: 2, code: "AG01", name: "Sara" }],
    messages: [{ id: 100, conversation_id: 1, body: "مرحبا بك في المعادي", timestamp: new Date().toISOString() }],
  };

  configureDataLayer({
    apiClient: async (path) => {
      if (path.includes("delta=1")) {
        return {
          generated_at: "2026-12-03T10:05:00Z",
          delta: true,
          after_id: 100,
          max_message_id: 101,
          messages: [{ id: 101, conversation_id: 1, body: "رسالة جديدة عن الفيلا", timestamp: new Date().toISOString() }],
        };
      }
      return ownerSnapshot;
    },
  });

  // Setup owner PIN (fast iterations in test) -> encrypts and saves snapshot.
  await setupOwnerPin("9182", { id: 1, code: "OWN01", role: "owner", display_name: "Boss" }, { iterations: 10000 });

  // Verify ZERO plaintext rows exist in properties/clients/messages stores!
  assert.equal(mem.properties.size, 0);
  assert.equal(mem.clients.size, 0);
  assert.equal(mem.messages.size, 0);
  const encRec = mem.meta.get("owner_encrypted_payload");
  assert.ok(encRec && encRec.ct);
  assert.equal(encRec.ct.includes("201055544433"), false);
  assert.equal(encRec.ct.includes("01099887766"), false);

  // In-memory search works immediately while unlocked (Arabic normalization included).
  const hit1 = searchOwnerMemory("المعادي");
  assert.equal(hit1.locked, false);
  assert.equal(hit1.properties.length, 1);
  assert.equal(hit1.messages.length, 1);
  assert.equal(searchOwnerMemory("طارق").clients.length, 1);

  // Append-only delta chat sync appends message #101 and updates search index.
  const deltaRes = await syncOwnerChatDelta();
  assert.equal(deltaRes.added, 1);
  assert.equal(deltaRes.max_message_id, 101);
  assert.equal(searchOwnerMemory("الفيلا").messages.length, 1);

  // Lock clears decrypted memory & search index; adapter returns empty while locked.
  lockOwner();
  assert.equal(await isOwnerSnapshotLocked(), true);
  assert.equal((await offlineStoreAdapter.getProperties()).length, 0);
  assert.equal(searchOwnerMemory("المعادي").locked, true);

  // Unlock with PIN restores decrypted data including appended message #101!
  await unlockOwnerOffline("9182");
  assert.equal(await isOwnerSnapshotLocked(), false);
  assert.equal((await offlineStoreAdapter.getProperties()).length, 1);
  assert.equal((await offlineStoreAdapter.getMessages()).length, 2);
  assert.equal(searchOwnerMemory("الفيلا").messages.length, 1);
});

test("owner tier: revoked device (403 device_revoked) immediately wipes IndexedDB snapshot", async () => {
  resetDataLayerForTests();
  resetOwnerCryptoForTests();
  resetOfflineStoreForTests();
  const mem = useMemoryOfflineStoreForTests();

  await saveSnapshot({
    generated_at: "2026-12-03T10:00:00Z",
    expires_at: new Date(Date.now() + 3600 * 1000).toISOString(),
    user: { id: 7, code: "AG01", role: "agent" },
    properties: [{ code: "P-1", title: "Flat" }],
  });
  assert.equal(mem.properties.size, 1);

  configureDataLayer({
    apiClient: async () => {
      throw new ApiError(403, { code: "device_revoked", message: "Revoked" }, { wipe: true });
    },
  });

  await refreshSnapshot({ code: "AG01", role: "agent" }, { force: true });
  assert.equal(mem.properties.size, 0);
  assert.equal(await getSnapshotMeta(), null);
});
