/**
 * Theme manager: Dark | Light | System (default System).
 * Persists preference in localStorage("theme"), sets document.documentElement.dataset.theme,
 * listens to prefers-color-scheme changes while in System mode, and syncs <meta name="theme-color">.
 */

const STORAGE_KEY = "theme";
const VALID_PREFS = new Set(["system", "dark", "light"]);
const listeners = new Set();

let mediaQuery = null;
let initialized = false;

export function getThemePreference() {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    return VALID_PREFS.has(raw) ? raw : "system";
  } catch {
    return "system";
  }
}

export function prefersDarkMedia() {
  if (typeof window === "undefined" || typeof window.matchMedia !== "function") {
    return true;
  }
  return Boolean(window.matchMedia("(prefers-color-scheme: dark)").matches);
}

export function resolveTheme(pref = getThemePreference()) {
  if (pref === "dark" || pref === "light") return pref;
  return prefersDarkMedia() ? "dark" : "light";
}

export function syncThemeColorMeta() {
  if (typeof document === "undefined") return;
  const meta = document.querySelector('meta[name="theme-color"]');
  if (!meta) return;
  try {
    const bg = getComputedStyle(document.documentElement).getPropertyValue("--bg-app").trim();
    if (bg) meta.setAttribute("content", bg);
  } catch {
    /* ignore in JSDOM without CSSStyleDeclaration */
  }
}

let transitionTimer = null;

function triggerThemeCrossfade() {
  if (typeof document === "undefined" || !document.documentElement) return;
  const root = document.documentElement;
  root.classList.add("theme-transitioning");
  clearTimeout(transitionTimer);
  transitionTimer = setTimeout(() => {
    root.classList.remove("theme-transitioning");
  }, 260);
}

export function applyTheme(pref = getThemePreference(), { animate = false } = {}) {
  const normalized = VALID_PREFS.has(pref) ? pref : "system";
  const resolved = resolveTheme(normalized);
  if (typeof document !== "undefined") {
    if (animate) triggerThemeCrossfade();
    document.documentElement.dataset.theme = resolved;
    syncThemeColorMeta();
  }
  return resolved;
}

export function setThemePreference(pref) {
  const normalized = VALID_PREFS.has(pref) ? pref : "system";
  try {
    localStorage.setItem(STORAGE_KEY, normalized);
  } catch {
    /* storage blocked or unavailable */
  }
  const resolved = applyTheme(normalized, { animate: true });
  listeners.forEach((fn) => {
    try { fn({ preference: normalized, theme: resolved }); } catch { /* isolated listener */ }
  });
  return resolved;
}

export function subscribeTheme(fn) {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

export function initTheme() {
  const pref = getThemePreference();
  const resolved = applyTheme(pref);
  if (!initialized && typeof window !== "undefined" && typeof window.matchMedia === "function") {
    initialized = true;
    mediaQuery = window.matchMedia("(prefers-color-scheme: dark)");
    const onSystemChange = () => {
      if (getThemePreference() !== "system") return;
      const next = applyTheme("system", { animate: true });
      listeners.forEach((fn) => {
        try { fn({ preference: "system", theme: next }); } catch { /* isolated listener */ }
      });
    };
    mediaQuery.addEventListener("change", onSystemChange);
  }
  if (typeof window !== "undefined") {
    window.addEventListener("load", syncThemeColorMeta, { once: true });
  }
  return { preference: pref, theme: resolved };
}
