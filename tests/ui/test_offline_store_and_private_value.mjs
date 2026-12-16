import test from "node:test";
import assert from "node:assert/strict";

import { api, ApiError } from "../../app/static/js/api.js";
import {
  configureDataLayer,
  resetDataLayerForTests,
  registerOfflineStore,
  markOffline,
  markOnline,
  setPermissionsContext,
  getProperties,
  getProperty,
  getInventories,
  isOffline,
} from "../../app/static/js/dataLayer.js";
import {
  useMemoryOfflineStoreForTests,
  resetOfflineStoreForTests,
  saveSnapshot,
  loadCachedSession,
  clearOfflineStore,
  isSnapshotExpired,
  offlineStoreAdapter,
} from "../../app/static/js/offlineStore.js";
import {
  getPrivateCopy,
  isFieldLockedOffline,
  privateMessageHtml,
  privateValueHtml,
} from "../../app/static/js/components/PrivateValue.js";

test("offlineStore: atomic full-replace snapshot serves dataLayer when offline and clears cleanly", async () => {
  resetDataLayerForTests();
  resetOfflineStoreForTests();
  useMemoryOfflineStoreForTests();
  registerOfflineStore(offlineStoreAdapter);

  const futureIso = new Date(Date.now() + 24 * 3600 * 1000).toISOString();
  await saveSnapshot({
    generated_at: "2026-12-03T09:00:00Z",
    expires_at: futureIso,
    user: { id: 7, code: "AG001", role: "agent" },
    permissions: { version: 3, can: { "properties.view": true, "properties.private_fields": false, "clients.view": false } },
    field_policy: { "property.contact_info": "properties.private_fields" },
    properties: [
      { code: "P-100", title: "Old Flat", city: "Cairo", price: 2000000 },
      { code: "P-101", title: "Deleted Soon", city: "Giza", price: 1500000 },
    ],
    inventories: [{ code: "AAB", name: "Main List", status: "active", entries: 2 }],
  }, { code: "AG001", display_name: "Sara", language: "ar" });

  // Second saveSnapshot must atomically replace all rows (no merge with P-101).
  await saveSnapshot({
    generated_at: "2026-12-03T10:00:00Z",
    expires_at: futureIso,
    user: { id: 7, code: "AG001", role: "agent" },
    permissions: { version: 4, can: { "properties.view": true, "properties.private_fields": false, "clients.view": false } },
    field_policy: { "property.contact_info": "properties.private_fields" },
    properties: [{ code: "P-100", title: "Updated Flat", city: "Cairo", price: 2100000 }],
    inventories: [{ code: "AAB", name: "Main List", status: "active", entries: 1 }],
  }, { code: "AG001", display_name: "Sara", language: "ar" });

  // Simulate network failure -> dataLayer serves the atomically replaced snapshot.
  configureDataLayer({
    apiClient: async () => { throw new ApiError(0, { code: "network", message: "Offline" }); },
  });

  const list = await getProperties();
  assert.equal(isOffline(), true);
  assert.equal(list._offline, true);
  assert.equal(list.items.length, 1);
  assert.equal(list.items[0].title, "Updated Flat");

  assert.equal(await offlineStoreAdapter.getProperty("P-101"), null);
  const single = await getProperty("P-100");
  assert.equal(single.property.code, "P-100");
  const invs = await getInventories();
  assert.equal(invs.inventories[0].entries, 1);

  const cached = await loadCachedSession();
  assert.equal(cached.expired, false);
  assert.equal(cached.meta.user_code, "AG001");

  // Clear wipes all stores.
  await clearOfflineStore();
  const afterClear = await loadCachedSession();
  assert.equal(afterClear.meta, null);
  assert.equal(afterClear.expired, true);
});

test("offlineStore: detects expired snapshot lease", () => {
  const past = new Date(Date.now() - 1000).toISOString();
  const future = new Date(Date.now() + 60000).toISOString();
  assert.equal(isSnapshotExpired({ expires_at: past }), true);
  assert.equal(isSnapshotExpired({ expires_at: future }), false);
  assert.equal(isSnapshotExpired(null), true);
});

test("PrivateValue: shows correct EN/AR copy for permitted-online vs no-access fields", () => {
  resetDataLayerForTests();
  markOffline();
  setPermissionsContext({
    permissions: { version: 5, can: { "properties.private_fields": false, "clients.view": true } },
    field_policy: { "property.contact_info": "properties.private_fields" },
  });

  // Field omitted offline & in field_policy -> locked.
  assert.equal(isFieldLockedOffline("property", "contact_info", undefined), true);
  assert.equal(isFieldLockedOffline("property", "contact_info", "01012345678"), false);
  assert.equal(isFieldLockedOffline("property", "title", undefined), false);

  // User lacks properties.private_fields -> "You don't have access to this." (no "Get online" hint).
  const deniedEn = getPrivateCopy({ capability: "properties.private_fields", lang: "en" });
  assert.equal(deniedEn.title, "Cannot be accessed");
  assert.equal(deniedEn.hint, "You don't have access to this.");

  const deniedAr = getPrivateCopy({ capability: "properties.private_fields", lang: "ar" });
  assert.equal(deniedAr.title, "لا يمكن الوصول إليه");
  assert.equal(deniedAr.hint, "ليس لديك صلاحية للوصول إلى هذا.");

  // User has clients.view online -> "Get online to see it."
  const allowedEn = getPrivateCopy({ capability: "clients.view", lang: "en" });
  assert.equal(allowedEn.title, "Cannot be accessed");
  assert.equal(allowedEn.hint, "Get online to see it.");

  const allowedAr = getPrivateCopy({ capability: "clients.view", lang: "ar" });
  assert.equal(allowedAr.title, "لا يمكن الوصول إليه");
  assert.equal(allowedAr.hint, "اتصل بالإنترنت لعرضه.");

  // Rendered HTML includes lock SVG and never renders blank/null.
  const html = privateValueHtml({ entity: "property", field: "contact_info", lang: "en" });
  assert.match(html, /pv-lock-ic/);
  assert.match(html, /Cannot be accessed/);
  assert.match(html, /You don&#39;t have access to this\./);

  // Tombstoned private message string.
  assert.match(privateMessageHtml({ lang: "en" }), /This message is private\. Get online to see it\./);
  assert.match(privateMessageHtml({ lang: "ar" }), /هذه الرسالة خاصة\. اتصل بالإنترنت لعرضها\./);

  markOnline();
  assert.equal(isFieldLockedOffline("property", "contact_info", undefined), false);
});

test("Layer 2 api.js offline guard rejects non-GET requests when offline without calling fetch", async () => {
  resetDataLayerForTests();
  markOffline();
  await assert.rejects(
    () => api("/properties", { method: "POST", body: { title: "Blocked" } }),
    (err) => err instanceof ApiError && err.code === "offline_readonly",
  );
  markOnline();
});
