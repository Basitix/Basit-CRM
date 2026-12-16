/* بسيط CRM Service Worker — static app shell & offline fallback only (zero /api/ caching) */
const CACHE_VERSION = "v90";
const CACHE_PREFIX = "corecrm-";
const SHELL_CACHE = `${CACHE_PREFIX}shell-${CACHE_VERSION}`;

const SHELL_ASSETS = [
  "/",
  "/offline.html",
  "/manifest.webmanifest",
  "/static/css/fonts.css?v=basitix-3",
  "/static/css/app.css?v=basitix-5",
  "/static/css/media.css?v=wa-ui-v3",
  "/static/css/brand.css?v=wa-ui-v10",
  "/static/css/mobile.css?v=clients-v1",
  "/static/css/survey.css",
  "/static/fonts/lexend-latin-400.woff2",
  "/static/fonts/lexend-latin-500.woff2",
  "/static/fonts/lexend-latin-600.woff2",
  "/static/fonts/readex-pro-arabic-400.woff2",
  "/static/fonts/readex-pro-arabic-500.woff2",
  "/static/fonts/readex-pro-arabic-600.woff2",
  "/static/fonts/readex-pro-latin-400.woff2",
  "/static/fonts/readex-pro-latin-500.woff2",
  "/static/fonts/readex-pro-latin-600.woff2",
  "/static/fonts/ibm-plex-mono-latin-400.woff2",
  "/core/corebrain/corebrain.css",
  "/core/corebrain/corebrain.js",
  "/static/img/logo-mark.svg?v=basitix-1",
  "/static/img/logo-full.svg?v=basitix-1",
  "/static/img/icon-192.png",
  "/static/img/icon-512.png",
  "/static/img/icon-maskable-512.png",
  "/static/data/egypt-locations.json",
  "/static/js/media.js?v=wa-ui-v4",
  "/static/js/app.js?v=basitix-5",
  "/static/js/clients.js",
  "/static/js/viewings.js",
  "/static/js/routing.js",
  "/static/js/agents.js?v=agents-v10",
  "/static/js/components/AgentTimelineChart.js?v=agents-v7",
  "/static/js/components/AssignedReachSection.js",
  "/static/js/accounts.js",
  "/static/js/admin.js",
  "/static/js/api.js",
  "/static/js/ar_dict.js",
  "/static/js/assignProperties.js",
  "/static/js/corechat.js?v=linear-8",
  "/static/js/cost.js",
  "/static/js/dataLayer.js",
  "/static/js/developer.js?v=evo-logout-v1",
  "/static/js/devlog.js",
  "/static/js/devmedia.js",
  "/static/js/filters.js",
  "/static/js/i18n.js",
  "/static/js/notifications.js",
  "/static/js/number-format.js",
  "/static/js/offlineStore.js",
  "/static/js/ownerCrypto.js",
  "/static/js/pwa.js",
  "/static/js/settings.js",
  "/static/js/survey.js",
  "/static/js/theme.js",
  "/static/js/ui.js",
  "/static/js/updates.js",
  "/static/js/whatsapp.js?v=wa-ui-v3",
  "/static/js/work.js?v=linear-8",
  "/static/js/workspace.js?v=linear-8",
  "/static/js/components/AppearanceControl.js",
  "/static/js/components/Avatar.js",
  "/static/js/components/Badge.js",
  "/static/js/components/BottomSheet.js",
  "/static/js/components/Button.js",
  "/static/js/components/ChatView.js",
  "/static/js/components/ClientList.js",
  "/static/js/components/ConfirmSheet.js",
  "/static/js/components/DataTable.js",
  "/static/js/components/DataTableState.js",
  "/static/js/components/DateRangePicker.js",
  "/static/js/components/Drawer.js",
  "/static/js/components/EmptyState.js",
  "/static/js/components/ErrorState.js",
  "/static/js/components/icons.js",
  "/static/js/components/index.js",
  "/static/js/components/logo.js",
  "/static/js/components/Input.js",
  "/static/js/components/ListRow.js",
  "/static/js/components/MediaUploadFlow.js",
  "/static/js/components/MessageBubble.js",
  "/static/js/components/OfflineBanner.js",
  "/static/js/components/PrivateValue.js",
  "/static/js/components/Overlay.js",
  "/static/js/components/PageHeader.js",
  "/static/js/components/PullToRefresh.js",
  "/static/js/components/SegmentedControl.js",
  "/static/js/components/SettingsPage.js",
  "/static/js/components/Skeleton.js",
  "/static/js/components/state.js",
  "/static/js/components/Switch.js",
  "/static/js/components/Toast.js",
];

function isAuthEndpoint(url) {
  return url.origin === self.location.origin
    && (url.pathname.startsWith("/api/auth/") || url.pathname === "/api/auth");
}

function isApiRequest(url) {
  return url.origin === self.location.origin
    && (url.pathname.startsWith("/api/") || url.pathname === "/api");
}

function isFontRequest(url) {
  return url.origin === self.location.origin
    && /\.(?:woff2?|ttf|otf|eot)$/i.test(url.pathname);
}

function isAppShellRequest(req, url) {
  if (url.origin !== self.location.origin) return false;
  if (req.mode === "navigate" || url.pathname === "/" || url.pathname === "/offline.html" || url.pathname === "/manifest.webmanifest") {
    return true;
  }
  return url.pathname.startsWith("/static/") || url.pathname.startsWith("/core/");
}

async function cacheFirst(req, cacheName, { fallbackUrl = null, offlineFallbackUrl = null, ignoreSearchFallback = false } = {}) {
  const cache = await caches.open(cacheName);
  let cached = await cache.match(req);
  if (!cached && ignoreSearchFallback) {
    cached = await cache.match(req, { ignoreSearch: true });
  }
  if (cached) return cached;

  try {
    const networkRes = await fetch(req);
    if (networkRes && networkRes.status === 200 && networkRes.type === "basic") {
      cache.put(req, networkRes.clone()).catch(() => {});
    }
    return networkRes;
  } catch {
    if (fallbackUrl) {
      const shell = await cache.match(fallbackUrl);
      if (shell) return shell;
    }
    if (offlineFallbackUrl) {
      const offline = await cache.match(offlineFallbackUrl);
      if (offline) return offline;
    }
    return new Response("Offline", { status: 503, headers: { "Content-Type": "text/plain; charset=utf-8" } });
  }
}

self.addEventListener("install", (event) => {
  event.waitUntil((async () => {
    const cache = await caches.open(SHELL_CACHE);
    const reqs = SHELL_ASSETS.map((url) => new Request(url, { cache: "reload" }));
    await cache.addAll(reqs);
  })());
});

self.addEventListener("activate", (event) => {
  const valid = new Set([SHELL_CACHE]);
  event.waitUntil((async () => {
    const keys = await caches.keys();
    await Promise.all(
      keys
        .filter((k) => k.startsWith(CACHE_PREFIX) && !valid.has(k))
        .map((k) => caches.delete(k)),
    );
    await self.clients.claim();
  })());
});

self.addEventListener("message", (event) => {
  const type = event.data?.type;
  if (type === "SKIP_WAITING") {
    self.skipWaiting();
    return;
  }
  if (type === "CLEAR_DATA_CACHES") {
    event.waitUntil((async () => {
      const keys = await caches.keys();
      await Promise.all(
        keys
          .filter((k) => k.startsWith(`${CACHE_PREFIX}api-`))
          .map((k) => caches.delete(k)),
      );
      event.ports?.[0]?.postMessage({ cleared: true });
    })());
  }
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const chatId = event.notification?.data?.chatId;
  const agentCode = event.notification?.data?.agentCode || "";
  const targetUrl = event.notification?.data?.url || (chatId ? `/#whatsapp/${chatId}${agentCode ? `?agent=${encodeURIComponent(agentCode)}` : ""}` : "/#whatsapp");
  event.waitUntil((async () => {
    const allClients = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
    for (const client of allClients) {
      if (new URL(client.url).origin === self.location.origin) {
        await client.focus();
        if (chatId && chatId !== "summary") {
          client.postMessage({ type: "OPEN_CHAT", chatId, agentCode });
        } else if (client.navigate) {
          client.navigate(targetUrl).catch(() => {});
        }
        return;
      }
    }
    if (self.clients.openWindow) {
      await self.clients.openWindow(targetUrl);
    }
  })());
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET" || req.headers.has("range")) return;

  const url = new URL(req.url);
  if (url.protocol !== "http:" && url.protocol !== "https:") return;
  if (url.pathname === "/sw.js") return;
  if (isAuthEndpoint(url) || isApiRequest(url)) return;

  if (isFontRequest(url)) {
    event.respondWith(cacheFirst(req, SHELL_CACHE, { ignoreSearchFallback: true }));
    return;
  }

  if (isAppShellRequest(req, url)) {
    const isNav = req.mode === "navigate" || url.pathname === "/";
    event.respondWith(cacheFirst(req, SHELL_CACHE, {
      fallbackUrl: isNav ? "/" : null,
      offlineFallbackUrl: isNav ? "/offline.html" : null,
      ignoreSearchFallback: !isNav,
    }));
  }
});
