/**
 * PWA installation & Service Worker lifecycle manager:
 * - Registers /sw.js at root scope "/"
 * - Detects waiting SW and surfaces "Update available - Reload" toast (skipWaiting on confirm)
 * - Captures beforeinstallprompt (Android/Desktop) & detects iOS Safari for "Share > Add to Home Screen"
 * - Clears offline API caches on sign-out
 */
import { showToast } from "./components/Toast.js";
import { createListRow } from "./components/ListRow.js";
import { createButton } from "./components/Button.js";
import { createIcon } from "./components/icons.js";
import { currentLanguage, translateText } from "./i18n.js";

const API_CACHE_PREFIX = "corecrm-api-";

let deferredPrompt = null;
let swReg = null;
let pwaInitialized = false;
let refreshingOnControllerChange = false;
let promptedWaitingWorker = null;
const installListeners = new Set();

export function isStandaloneApp() {
  if (typeof window === "undefined") return false;
  return Boolean(
    window.matchMedia?.("(display-mode: standalone)")?.matches
    || window.navigator?.standalone === true,
  );
}

export function isIosDevice() {
  if (typeof navigator === "undefined") return false;
  const ua = String(navigator.userAgent || "");
  if (/iPad|iPhone|iPod/.test(ua)) return true;
  return /Macintosh/.test(ua) && Number(navigator.maxTouchPoints || 0) > 1;
}

export function getInstallState() {
  const standalone = isStandaloneApp();
  const canPrompt = Boolean(deferredPrompt) && !standalone;
  const iosHint = !standalone && !canPrompt && isIosDevice();
  return { standalone, canPrompt, iosHint };
}

function notifyInstallListeners() {
  const st = getInstallState();
  installListeners.forEach((fn) => {
    try { fn(st); } catch { /* ignore subscriber error */ }
  });
}

export function subscribeInstallState(fn) {
  installListeners.add(fn);
  return () => installListeners.delete(fn);
}

export async function promptInstall() {
  if (!deferredPrompt) return { outcome: "unavailable" };
  const promptEvt = deferredPrompt;
  deferredPrompt = null;
  notifyInstallListeners();
  try {
    await promptEvt.prompt();
    const res = await promptEvt.userChoice;
    return res || { outcome: "dismissed" };
  } catch {
    return { outcome: "dismissed" };
  } finally {
    notifyInstallListeners();
  }
}

export function notifyWaitingUpdate(worker) {
  if (!worker || worker === promptedWaitingWorker) return;
  promptedWaitingWorker = worker;
  showToast("New version available. Refresh.", 0, {
    persist: true,
    actionLabel: "Refresh",
    onAction: () => {
      try {
        worker.postMessage({ type: "SKIP_WAITING" });
      } catch {
        window.location?.reload?.();
      }
    },
  });
}

function wireRegistration(reg) {
  swReg = reg;
  if (!reg) return;
  if (reg.waiting && typeof navigator !== "undefined" && navigator.serviceWorker?.controller) {
    notifyWaitingUpdate(reg.waiting);
  }
  reg.addEventListener?.("updatefound", () => {
    const installing = reg.installing;
    if (!installing) return;
    installing.addEventListener("statechange", () => {
      if (installing.state === "installed" && navigator.serviceWorker?.controller) {
        notifyWaitingUpdate(reg.waiting || installing);
      }
    });
  });
}

export async function clearOfflineDataCaches() {
  if (typeof navigator !== "undefined" && navigator.serviceWorker) {
    const target = navigator.serviceWorker.controller || swReg?.active;
    if (target) {
      await new Promise((resolve) => {
        const done = () => resolve();
        const timer = setTimeout(done, 350);
        try {
          if (typeof MessageChannel !== "undefined") {
            const ch = new MessageChannel();
            ch.port1.onmessage = () => { clearTimeout(timer); done(); };
            target.postMessage({ type: "CLEAR_DATA_CACHES" }, [ch.port2]);
          } else {
            target.postMessage({ type: "CLEAR_DATA_CACHES" });
            clearTimeout(timer);
            done();
          }
        } catch {
          clearTimeout(timer);
          done();
        }
      });
    }
  }
  if (typeof caches !== "undefined") {
    try {
      const keys = await caches.keys();
      await Promise.all(
        keys.filter((k) => k.startsWith(API_CACHE_PREFIX)).map((k) => caches.delete(k)),
      );
    } catch {
      /* ignore unavailable CacheStorage */
    }
  }
}

export function initPwa() {
  if (pwaInitialized || typeof window === "undefined") return;
  pwaInitialized = true;

  window.addEventListener("beforeinstallprompt", (ev) => {
    ev.preventDefault();
    deferredPrompt = ev;
    notifyInstallListeners();
  });

  window.addEventListener("appinstalled", () => {
    deferredPrompt = null;
    notifyInstallListeners();
  });

  if (typeof navigator !== "undefined" && navigator.serviceWorker) {
    navigator.serviceWorker.addEventListener("controllerchange", () => {
      if (refreshingOnControllerChange) return;
      refreshingOnControllerChange = true;
      window.location?.reload?.();
    });
    navigator.serviceWorker.register("/sw.js", { scope: "/", updateViaCache: "none" })
      .then(wireRegistration)
      .catch(() => { /* SW registration skipped or unavailable */ });
    const checkSwUpdate = () => {
      if (typeof document === "undefined" || document.visibilityState === "visible") {
        swReg?.update?.().catch?.(() => {});
      }
    };
    if (typeof document !== "undefined") {
      document.addEventListener("visibilitychange", checkSwUpdate);
    }
    window.addEventListener("online", checkSwUpdate);
    window.addEventListener("pageshow", (ev) => {
      if (ev?.persisted) swReg?.update?.().catch?.(() => {});
    });
  }
}

/**
 * Create a Settings > "Install app" control (Android/desktop beforeinstallprompt or iOS Safari hint).
 * Automatically hides when standalone or unpromptable and reacts to beforeinstallprompt / appinstalled.
 */
export function createInstallAppControl({
  variant = "mobile",
  lang = currentLanguage(),
} = {}) {
  const tr = (text) => translateText(text, lang);
  const host = document.createElement("div");
  host.dataset.installAppControl = "true";

  const sync = (st = getInstallState()) => {
    host.replaceChildren();
    if (st.standalone || (!st.canPrompt && !st.iosHint)) {
      host.hidden = true;
      return;
    }
    host.hidden = false;

    const subtitle = st.canPrompt
      ? tr("Install Basit CRM on your device")
      : tr("Share > Add to Home Screen");

    if (variant === "desktop") {
      host.className = "card theme-settings-card";
      const h2 = document.createElement("h2");
      h2.textContent = tr("Install app");
      const p = document.createElement("p");
      p.className = "muted small";
      p.textContent = subtitle;
      host.append(h2, p);
      if (st.canPrompt) {
        const btn = createButton({
          label: tr("Install"),
          variant: "primary",
          onClick: () => promptInstall(),
        });
        btn.className = "btn primary";
        host.appendChild(btn);
      }
      return;
    }

    host.className = variant === "inline" ? "m-install-inline" : "m-settings-group";
    const row = createListRow({
      leading: createIcon("download"),
      title: tr("Install app"),
      subtitle,
      variant: "settings",
      onClick: st.canPrompt ? () => promptInstall() : null,
    });
    host.appendChild(row);
  };

  sync();

  let wasConnected = Boolean(host.isConnected);
  const unsub = subscribeInstallState((st) => {
    if (host.isConnected) {
      wasConnected = true;
    } else if (wasConnected) {
      unsub();
      return;
    }
    sync(st);
  });

  return host;
}
