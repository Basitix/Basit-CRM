import test from "node:test";
import assert from "node:assert/strict";

import { configureDataLayer, resetDataLayerForTests, registerOfflineStore } from "../../app/static/js/dataLayer.js";
import { resetOwnerCryptoForTests } from "../../app/static/js/ownerCrypto.js";
import {
  clearOfflineStore,
  getSnapshotMeta,
  isCurrentSnapshotExpired,
  offlineStoreAdapter,
  reconcileOfflineSession,
  resetOfflineStoreForTests,
  saveSnapshot,
  setupOwnerPin,
  useMemoryOfflineStoreForTests,
} from "../../app/static/js/offlineStore.js";

test("lifecycle: shared-device user switch wipes all cached data and owner PIN wrap", async () => {
  resetDataLayerForTests();
  resetOwnerCryptoForTests();
  resetOfflineStoreForTests();
  const mem = useMemoryOfflineStoreForTests();

  const futureIso = new Date(Date.now() + 24 * 3600 * 1000).toISOString();
  configureDataLayer({
    apiClient: async () => ({
      generated_at: "2026-12-03T10:00:00Z",
      expires_at: futureIso,
      user: { id: 1, code: "OWN01", role: "owner" },
      permissions: { version: 1, can: {} },
      properties: [{ code: "P-1", title: "Owner Flat" }],
    }),
  });
  await setupOwnerPin("1234", { id: 1, code: "OWN01", role: "owner" }, { iterations: 10000 });
  assert.ok(mem.meta.get("owner_key_wrap"));
  assert.ok(mem.meta.get("owner_encrypted_payload"));

  // Another user signs in on the same device -> full wipe including owner PIN wrap!
  const res = await reconcileOfflineSession({ code: "AG002", role: "agent", perm_version: 1 });
  assert.equal(res.action, "wiped_user_switch");
  assert.equal(mem.meta.size, 0);
  assert.equal(mem.properties.size, 0);
});

test("lifecycle: perm_version bump purges stale snapshot and rebuilds before rendering", async () => {
  resetDataLayerForTests();
  resetOwnerCryptoForTests();
  resetOfflineStoreForTests();
  const mem = useMemoryOfflineStoreForTests();

  const futureIso = new Date(Date.now() + 24 * 3600 * 1000).toISOString();
  await saveSnapshot({
    generated_at: "2026-12-03T09:00:00Z",
    expires_at: futureIso,
    user: { id: 7, code: "AG001", role: "agent" },
    permissions: { version: 2, can: { "properties.view": true } },
    properties: [{ code: "P-OLD", title: "Revoked Access Prop" }],
  }, { code: "AG001", role: "agent" });

  assert.equal(mem.properties.has("P-OLD"), true);

  // Server now reports perm_version = 3 and a reduced snapshot without P-OLD.
  configureDataLayer({
    apiClient: async () => ({
      generated_at: "2026-12-03T10:00:00Z",
      expires_at: futureIso,
      user: { id: 7, code: "AG001", role: "agent" },
      permissions: { version: 3, can: { "properties.view": true } },
      properties: [{ code: "P-NEW", title: "Allowed Prop" }],
    }),
  });

  const rec = await reconcileOfflineSession({ code: "AG001", role: "agent", perm_version: 3 });
  assert.equal(rec.action, "purged_perm_change");
  assert.equal(mem.properties.has("P-OLD"), false);
  assert.equal(mem.properties.has("P-NEW"), true);
  assert.equal((await getSnapshotMeta()).permissions.version, 3);
});

test("lifecycle: runtime expiry guard refuses to serve expired snapshot rows", async () => {
  resetDataLayerForTests();
  resetOwnerCryptoForTests();
  resetOfflineStoreForTests();
  useMemoryOfflineStoreForTests();
  registerOfflineStore(offlineStoreAdapter);

  const pastIso = new Date(Date.now() - 60 * 1000).toISOString();
  await saveSnapshot({
    generated_at: "2026-12-01T00:00:00Z",
    expires_at: pastIso,
    user: { id: 7, code: "AG001", role: "agent" },
    permissions: { version: 1, can: { "properties.view": true } },
    properties: [{ code: "P-EXPIRED", title: "Stale Prop" }],
  });

  assert.equal(await isCurrentSnapshotExpired(), true);
  assert.deepEqual(await offlineStoreAdapter.getProperties(), []);
  assert.equal(await offlineStoreAdapter.getProperty("P-EXPIRED"), null);
  assert.equal(await offlineStoreAdapter.getLookups(), null);

  await clearOfflineStore();
});
