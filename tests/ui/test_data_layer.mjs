import test from "node:test";
import assert from "node:assert/strict";

import { ApiError } from "../../app/static/js/api.js";
import {
  configureDataLayer,
  resetDataLayerForTests,
  registerOfflineStore,
  isOffline,
  onOfflineChange,
  setPermissionsContext,
  can,
  isFieldPrivateInPolicy,
  getProperties,
  getProperty,
  getInventories,
  getPropertyFilterOptions,
  getPropertyHistory,
  exportProperties,
  createProperty,
  updateProperty,
  deleteProperty,
  getScreenCacheMode,
  getClients,
  getClient,
  getConversations,
  getConversationDetail,
  getAgentsOverview,
} from "../../app/static/js/dataLayer.js";

const SAMPLE_PROPS = [
  { code: "P-001", title: "Maadi Garden Flat", city: "Cairo", property_type: "apartment", transaction: "sale", availability: "available", status: "published", price: 3200000, area: 140 },
  { code: "P-002", title: "Sheikh Zayed Villa", city: "Giza", property_type: "villa", transaction: "sale", availability: "reserved", status: "published", price: 9500000, area: 350 },
  { code: "P-003", title: "Zamalek Nile View", city: "Cairo", property_type: "apartment", transaction: "rent", availability: "available", status: "published", price: 45000, area: 180 },
];

function makeFakeStore() {
  return {
    getSnapshotMeta: async () => ({ generated_at: "2026-12-03T08:00:00Z", expires_at: "2026-12-05T08:00:00Z" }),
    getProperties: async () => SAMPLE_PROPS,
    getProperty: async (code) => SAMPLE_PROPS.find((p) => p.code === code) || null,
    getInventories: async () => [{ code: "AAB", name: "Hot List", status: "active", entries: 2 }],
  };
}

test("dataLayer: online reads pass through to network and keep offline=false", async () => {
  resetDataLayerForTests();
  const seen = [];
  configureDataLayer({
    apiClient: async (path) => {
      seen.push(path);
      if (path.startsWith("/properties?")) return { items: [SAMPLE_PROPS[0]], total: 1, page: 1, per_page: 25 };
      if (path === "/inventories") return { inventories: [{ code: "AAB", name: "Hot" }] };
      return {};
    },
  });

  const props = await getProperties({ city: "Cairo", page: 1 });
  assert.equal(isOffline(), false);
  assert.equal(props.items.length, 1);
  assert.equal(props._offline, undefined);
  assert.match(seen[0], /^\/properties\?/);

  const invs = await getInventories();
  assert.equal(invs.inventories.length, 1);
});

test("dataLayer: detects offline on network error, serves filtered/sorted snapshot, and recovers on next success", async () => {
  resetDataLayerForTests();
  registerOfflineStore(makeFakeStore());

  const transitions = [];
  onOfflineChange((flag) => transitions.push(flag));

  let failNetwork = true;
  configureDataLayer({
    apiClient: async () => {
      if (failNetwork) {
        throw new ApiError(0, { code: "network", message: "Network unreachable" });
      }
      return { items: SAMPLE_PROPS, total: SAMPLE_PROPS.length, page: 1, per_page: 25 };
    },
  });

  // Trigger network failure -> falls back to offline store with client-side filter + sort + pagination.
  const res = await getProperties({ city: "Cairo", sort: "price:desc", page: 1, per_page: 1 });
  assert.equal(isOffline(), true);
  assert.deepEqual(transitions, [true]);
  assert.equal(res._offline, true);
  assert.equal(res._snapshotAt, "2026-12-03T08:00:00Z");
  assert.equal(res.total, 2);
  assert.equal(res.items.length, 1);
  assert.equal(res.items[0].code, "P-001"); // 3,200,000 > 45,000

  // Single property + inventories + derived filter options also resolve from offline store.
  const detail = await getProperty("P-002");
  assert.equal(detail._offline, true);
  assert.equal(detail.property.title, "Sheikh Zayed Villa");

  const invs = await getInventories();
  assert.equal(invs._offline, true);
  assert.equal(invs.inventories[0].code, "AAB");

  const opts = await getPropertyFilterOptions();
  assert.equal(opts._offline, true);
  assert.deepEqual(opts.cities, ["Cairo", "Giza"]);

  // Next successful request flips offline back to false.
  failNetwork = false;
  const live = await getProperties();
  assert.equal(isOffline(), false);
  assert.deepEqual(transitions, [true, false]);
  assert.equal(live._offline, undefined);
});

test("dataLayer: blocks writes and online-only reads while offline without calling network", async () => {
  resetDataLayerForTests();
  registerOfflineStore(makeFakeStore());

  let networkCalls = 0;
  configureDataLayer({
    apiClient: async () => {
      networkCalls += 1;
      throw new ApiError(0, { code: "network", message: "Offline" });
    },
  });

  // Trigger offline detection via a failed read.
  await getProperties();
  assert.equal(isOffline(), true);
  const callsAfterRead = networkCalls;

  await assert.rejects(() => createProperty({ title: "New" }), (err) => err.code === "offline_readonly");
  await assert.rejects(() => updateProperty("P-001", { title: "Edit" }), (err) => err.code === "offline_readonly");
  await assert.rejects(() => deleteProperty("P-001"), (err) => err.code === "offline_readonly");
  await assert.rejects(() => getPropertyHistory("P-001"), (err) => err.code === "online_only");
  await assert.rejects(() => exportProperties({}), (err) => err.code === "online_only");

  // None of those offline-blocked operations should have hit the network adapter.
  assert.equal(networkCalls, callsAfterRead);
});

test("dataLayer: permissions and field_policy helpers reflect cached snapshot policy", () => {
  resetDataLayerForTests();
  setPermissionsContext({
    permissions: { version: 7, can: { "properties.view": true, "clients.view": false } },
    field_policy: { "property.contact_info": "properties.private_fields" },
  });

  assert.equal(can("properties.view"), true);
  assert.equal(can("clients.view"), false);
  assert.equal(can("unknown.cap"), false);
  assert.equal(isFieldPrivateInPolicy("property", "contact_info"), true);
  assert.equal(isFieldPrivateInPolicy("property", "title"), false);
});

test("dataLayer: SCREEN_CACHE_POLICY classifies screens per role and serves offline clients/chats/agents", async () => {
  assert.equal(getScreenCacheMode("workspace", "agent"), "cacheable");
  assert.equal(getScreenCacheMode("clients", "agent"), "private_locked");
  assert.equal(getScreenCacheMode("clients", "owner"), "cacheable");
  assert.equal(getScreenCacheMode("agents", "agent"), "online_only");
  assert.equal(getScreenCacheMode("agents", "owner"), "cacheable");
  assert.equal(getScreenCacheMode("settings", "owner"), "online_only");
  assert.equal(getScreenCacheMode("home", "owner"), "online_only");
  assert.equal(getScreenCacheMode("about", "agent"), "static");

  resetDataLayerForTests();
  registerOfflineStore({
    getSnapshotMeta: async () => ({ generated_at: "2026-12-03T10:00:00Z" }),
    getClients: async () => [{ id: 5, name: "Karim", phone: "201012345678", owner_agent: { code: "AG01" } }],
    getAgents: async () => [{ id: 2, code: "AG01", name: "Sara" }],
    getConversations: async () => [{ id: 9, contact_id: 5 }],
    getMessages: async () => [
      { id: 1, conversation_id: 9, body: "Hello", timestamp: "2026-12-03T09:00:00Z", locked: false },
      { id: 2, conversation_id: 9, locked: true, timestamp: "2026-12-03T09:01:00Z" },
    ],
  });
  configureDataLayer({
    apiClient: async () => { throw new ApiError(0, { code: "network", message: "Offline" }); },
  });

  const cl = await getClients({ q: "Karim" });
  assert.equal(cl._offline, true);
  assert.equal(cl.items.length, 1);

  const singleCl = await getClient(5);
  assert.equal(singleCl.client.name, "Karim");

  const convs = await getConversations();
  assert.equal(convs._offline, true);
  assert.equal(convs.conversations.length, 1);
  assert.match(convs.conversations[0].last_message, /This message is private/);

  const detail = await getConversationDetail("/whatsapp/conversations/9", 9);
  assert.equal(detail.messages.length, 2);
  assert.equal(detail.messages[1].locked, true);

  const ag = await getAgentsOverview();
  assert.equal(ag._offline, true);
  assert.equal(ag.stats_online_only, true);
  assert.equal(ag.agents[0].code, "AG01");
});
