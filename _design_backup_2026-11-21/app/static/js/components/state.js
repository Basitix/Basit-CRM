/**
 * Lightweight reactive UI state + viewport helpers.
 * Safe in JSDOM / headless test environments where matchMedia may be absent.
 */

export function createStore(initial = {}) {
  let value = { ...initial };
  const listeners = new Set();

  return {
    get() {
      return value;
    },
    set(patch) {
      const next = typeof patch === "function" ? patch(value) : { ...value, ...patch };
      if (!next || Object.is(next, value)) return value;
      value = next;
      listeners.forEach((fn) => {
        try { fn(value); } catch { /* listener error isolated */ }
      });
      return value;
    },
    subscribe(fn) {
      listeners.add(fn);
      return () => listeners.delete(fn);
    },
  };
}

export function isRtlDir() {
  if (typeof document === "undefined") return false;
  return document.documentElement?.dir === "rtl" || document.body?.classList?.contains("rtl");
}

export function isMobileViewport() {
  if (typeof window === "undefined") return false;
  if (typeof window.matchMedia === "function") {
    return window.matchMedia("(max-width: 1023px)").matches;
  }
  return (window.innerWidth || 1024) < 1024;
}

export function onViewportChange(callback) {
  if (typeof window === "undefined" || typeof window.matchMedia !== "function") {
    return () => {};
  }
  const mq = window.matchMedia("(max-width: 1023px)");
  const handler = (ev) => callback(Boolean(ev.matches));
  mq.addEventListener("change", handler);
  return () => mq.removeEventListener("change", handler);
}

export function isDesktopTableViewport() {
  if (typeof window === "undefined") return true;
  if (typeof window.matchMedia === "function") {
    return window.matchMedia("(min-width: 768px)").matches;
  }
  return (window.innerWidth || 1024) >= 768;
}

export function onTableViewportChange(callback) {
  if (typeof window === "undefined" || typeof window.matchMedia !== "function") {
    return () => {};
  }
  const mq = window.matchMedia("(min-width: 768px)");
  const handler = (ev) => callback(Boolean(ev.matches));
  mq.addEventListener("change", handler);
  return () => mq.removeEventListener("change", handler);
}
