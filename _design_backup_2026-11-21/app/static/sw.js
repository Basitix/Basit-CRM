/* CoreCRM Service Worker — offline shell & read-only API fallback */
const CACHE_VERSION = "v18";
const CACHE_PREFIX = "corecrm-";
const SHELL_CACHE = `${CACHE_PREFIX}shell-${CACHE_VERSION}`;
const API_CACHE = `${CACHE_PREFIX}api-${CACHE_VERSION}`;
const FONT_CACHE = `${CACHE_PREFIX}fonts-${CACHE_VERSION}`;

const SHELL_ASSETS = [
  "/",
  "/manifest.webmanifest",
  "/static/css/app.css?v=unslop-3",
  "/static/css/media.css?v=unslop-2",
  "/static/css/brand.css?v=unslop-3",
  "/static/css/mobile.css?v=unslop-3",
  "/static/img/logo-mark.png?v=corecrm",
  "/static/img/icon-192.png",
  "/static/img/icon-512.png",
  "/static/img/icon-maskable-512.png",
  "/static/data/egypt-locations.json",
  "/static/js/media.js?v=unslop-2",
  "/static/js/app.js?v=unslop-4",
  "/static/js/accounts.js",
  "/static/js/admin.js",
  "/static/js/api.js",
  "/static/js/ar_dict.js",
  "/static/js/corechat.js?v=unslop-1",
  "/static/js/cost.js",
  "/static/js/developer.js?v=unslop-1",
  "/static/js/devlog.js",
  "/static/js/devmedia.js?v=unslop-1",
  "/static/js/filters.js",
  "/static/js/i18n.js",
  "/static/js/pwa.js",
  "/static/js/settings.js",
  "/static/js/theme.js",
  "/static/js/ui.js",
  "/static/js/updates.js",
  "/static/js/whatsapp.js?v=unslop-2",
  "/static/js/work.js?v=flow-v3",
  "/static/js/workspace.js?v=unslop-3",
  "/static/js/components/AppearanceControl.js",
  "/static/js/components/Avatar.js",
  "/static/js/components/Badge.js",
  "/static/js/components/BottomSheet.js",
  "/static/js/components/Button.js",
  "/static/js/components/ChatView.js?v=unslop-2",
  "/static/js/components/ClientList.js?v=unslop-1",
  "/static/js/components/ConfirmSheet.js",
  "/static/js/components/DataTable.js",
  "/static/js/components/DataTableState.js",
  "/static/js/components/Drawer.js",
  "/static/js/components/EmptyState.js",
  "/static/js/components/ErrorState.js",
  "/static/js/components/icons.js",
  "/static/js/components/icons.js?v=unslop-1",
  "/static/js/components/index.js?v=unslop-1",
  "/static/js/components/Input.js",
  "/static/js/components/ListRow.js",
  "/static/js/components/MediaUploadFlow.js?v=flow-v3",
  "/static/js/components/MessageBubble.js?v=unslop-2",
  "/static/js/components/OfflineBanner.js",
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

function isFontRequest(url) {
  return url.origin === "https://fonts.googleapis.com"
    || url.origin === "https://fonts.gstatic.com"
    || /\.(?:woff2?|ttf|otf|eot)$/i.test(url.pathname);
}

function isAppShellRequest(req, url) {
  if (url.origin !== self.location.origin) return false;
  if (req.mode === "navigate" || url.pathname === "/" || url.pathname === "/manifest.webmanifest") {
    return true;
  }
  return url.pathname.startsWith("/static/");
}

async function cacheFirst(req, cacheName, { fallbackUrl = null, ignoreSearchFallback = false } = {}) {
  const cache = await caches.open(cacheName);
  let cached = await cache.match(req);
  if (!cached && ignoreSearchFallback) {
    cached = await cache.match(req, { ignoreSearch: true });
  }
  if (!cached && fallbackUrl) {
    cached = await cache.match(fallbackUrl);
  }
  if (cached) return cached;

  const networkRes = await fetch(req);
  if (networkRes && networkRes.status === 200) {
    cache.put(req, networkRes.clone()).catch(() => {});
  }
  return networkRes;
}

async function networkFirstApi(req) {
  const cache = await caches.open(API_CACHE);
  try {
    const liveReq = typeof Request === "function" ? new Request(req, { cache: "no-store" }) : req;
    const networkRes = await fetch(liveReq);
    if (networkRes && networkRes.status === 200) {
      cache.put(req.url, networkRes.clone()).catch(() => {});
    }
    return networkRes;
  } catch {
    const cached = await cache.match(req.url);
    if (cached) return cached;
    return new Response(
      JSON.stringify({ error: { code: "offline", message: "You are offline." } }),
      { status: 503, headers: { "Content-Type": "application/json" } },
    );
  }
}

async function networkFirstShell(req, cacheName, { fallbackUrl = null } = {}) {
  const cache = await caches.open(cacheName);
  try {
    const liveReq = typeof Request === "function" ? new Request(req, { cache: "no-cache" }) : req;
    const networkRes = await fetch(liveReq);
    if (networkRes && networkRes.status === 200) {
      cache.put(req, networkRes.clone()).catch(() => {});
    }
    return networkRes;
  } catch {
    let cached = await cache.match(req);
    if (!cached && fallbackUrl) cached = await cache.match(fallbackUrl);
    if (cached) return cached;
    return new Response("Offline", { status: 503 });
  }
}

self.addEventListener("install", (event) => {
  self.skipWaiting();
  event.waitUntil(
    caches.open(SHELL_CACHE).then((cache) => cache.addAll(SHELL_ASSETS)),
  );
});

self.addEventListener("activate", (event) => {
  const valid = new Set([SHELL_CACHE, API_CACHE, FONT_CACHE]);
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

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET" || req.headers.has("range")) return;

  const url = new URL(req.url);
  if (url.protocol !== "http:" && url.protocol !== "https:") return;
  if (url.pathname === "/sw.js") return;
  if (isAuthEndpoint(url)) return;
  if (url.origin === self.location.origin && url.pathname === "/api/properties/export") return;

  if (url.origin === self.location.origin && url.pathname.startsWith("/api/")) {
    if (url.pathname.endsWith("/avatar")) return;
    event.respondWith(networkFirstApi(req));
    return;
  }

  if (isFontRequest(url)) {
    event.respondWith(cacheFirst(req, FONT_CACHE));
    return;
  }

  if (isAppShellRequest(req, url)) {
    const isNav = req.mode === "navigate" || url.pathname === "/";
    event.respondWith(networkFirstShell(req, SHELL_CACHE, {
      fallbackUrl: isNav ? "/" : null,
    }));
  }
});
