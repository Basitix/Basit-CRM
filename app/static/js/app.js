import { api, setCsrf, esc, toast, showFieldErrors, ApiError, has, closeAllDrawers, setButtonLoading, withButtonLoading } from "./api.js";
import { renderAccounts } from "./accounts.js";
import { renderAudit } from "./admin.js";
import { renderSettings } from "./settings.js";
import { renderWorkspace, renderInventories, clearFieldCache } from "./workspace.js?v=linear-8";
import { mountNotifications, stopNotifications } from "./work.js?v=linear-8";
import { initNotifications, clearOnLogout, setBaseAppTitle } from "./notifications.js";
import CoreBrain from "/core/corebrain/corebrain.js";
import { renderWhatsApp } from "./whatsapp.js?v=wa-ui-v3";
import { renderDeveloper } from "./developer.js?v=evo-logout-v1";
import { renderAgents } from "./agents.js?v=agents-v10";
import { renderUpdatesAdmin } from "./updates.js";
import { renderClients } from "./clients.js";
import { mountViewingBubble } from "./viewings.js";
import { mountCoreChat } from "./corechat.js?v=linear-8";
import { clearRouteQueryMemory, defaultLandingHash, parseRouteParam, resolveHashRoute } from "./routing.js";
import { t, translateText, applyDocumentLanguage } from "./i18n.js";
import { installSelectAutoUpgrade, closeFloatingMenus } from "./ui.js";
import { initTheme, resolveTheme, setThemePreference, subscribeTheme } from "./theme.js";
import { initPwa, clearOfflineDataCaches, createInstallAppControl } from "./pwa.js";
import { getScreenCacheMode, isOffline, markOffline, markOnline, onOfflineChange } from "./dataLayer.js";
import { clearOfflineStore, initOfflineStore, isCurrentSnapshotExpired, isOwnerSnapshotLocked, loadCachedSession, reconcileOfflineSession, refreshSnapshot, unlockOwnerOffline } from "./offlineStore.js";
import { lockOwner, onOwnerLockChange } from "./ownerCrypto.js";
import { createAppearanceControl, createLanguageControl } from "./components/AppearanceControl.js";
import {
  createPageHeader,
  createDrawer,
  createListRow,
  createIcon,
  iconMarkup,
  brandMarkSvg,
  brandFullSvg,
  createUnreadBadge,
  createAvatar,
  createBottomSheet,
  createButton,
  createStatusPill,
  createOfflineBanner,
  renderPrivateScreen,
  confirmSheet,
} from "./components/index.js";

const root = document.getElementById("app");
const state = { user: null, appName: "بسيط CRM", demoMode: false };
let shellFor = null;
let shellController = null;
let offlineBanner = null;
let mobileHeader = null;
let mobileDrawer = null;
let activeRouteId = null;
let activeRouteBase = null;
let waSubTabWasAi = false;

function isDefaultBrandName(name) {
  const s = String(name || "").trim();
  return !s || /^(CoreCRM|Basitix(\s+CRM)?|Basit(\s+CRM)?|بسيطكس(\s+CRM)?|بسيط(\s+CRM)?)$/i.test(s);
}

function displayAppName(name = state.appName, lang = state.user?.language || "en") {
  if (isDefaultBrandName(name)) return lang === "ar" ? "بسيط CRM" : "Basit CRM";
  return String(name).trim();
}

function formatBrandName(name, lang = state.user?.language || "en") {
  if (isDefaultBrandName(name)) {
    return lang === "ar"
      ? 'بسيط <bdi class="brand-accent">CRM</bdi>'
      : 'Basit <span class="brand-accent">CRM</span>';
  }
  return esc(String(name));
}

function routeLabel(id) { return t(id); }

const HOME_ROUTE = { id: "home", labelKey: "home", render: renderHome };
const ROUTES = [
  { id: "agents", labelKey: "agents", show: (u) => has(u, "agents.view"), render: renderAgents },
  { id: "workspace", labelKey: "hq_inventory", render: renderWorkspace },
  { id: "inventories", labelKey: "inventories", render: renderInventories },
  { id: "whatsapp", labelKey: "whatsapp", show: (u) => has(u, "whatsapp.view_assigned"), render: renderWhatsApp },
  { id: "clients", labelKey: "clients", render: renderClients },
  { id: "accounts", labelKey: "accounts", owner: true, render: renderAccounts },
  { id: "audit", labelKey: "audit_log", owner: true, render: renderAudit },
  { id: "settings", labelKey: "settings", render: renderSettings },
  { id: "about", labelKey: "about", render: renderAbout },
];
// The developer account sees Settings, Updates, Agents (when permitted), and Clients (when permitted).
const DEV_ROUTES = [
  { id: "agents", labelKey: "agents", show: (u) => has(u, "agents.view"), render: renderAgents },
  { id: "clients", labelKey: "clients", show: (u) => has(u, "clients.manage_all"), render: renderClients },
  { id: "settings", labelKey: "settings", render: renderDeveloper },
  { id: "updates", labelKey: "updates", render: renderUpdatesAdmin },
  { id: "about", labelKey: "about", render: renderAbout },
];
const routes = () => (state.user.role === "developer" ? DEV_ROUTES : ROUTES);
const allowed = (r) => (!r.owner || state.user.role === "owner") && (!r.show || r.show(state.user));

const icon = (id, { flipRtl = false } = {}) => iconMarkup(id, { className: "", flipRtl });
const initials = (name) => { const w = String(name || "").trim().split(/\s+/).filter(Boolean); return w.length ? ([...w[0]][0] + (w[1] ? [...w[1]][0] : "")).toUpperCase() : "#"; };

function applyUiLanguage(language) {
  const chosen = applyDocumentLanguage(language || state.user?.language || "en");
  state.user = state.user ? { ...state.user, language: chosen } : state.user;
  return chosen;
}

const ctx = {
  state,
  setAppName(name) {
    const lang = state.user?.language || "en";
    state.appName = displayAppName(name, lang);
    setBaseAppTitle(state.appName);
    const b = document.querySelector(".brand b"); if (b) b.innerHTML = formatBrandName(name, lang);
    const c = document.querySelector(".crumb"); if (c) c.textContent = state.appName;
  },
  fail(e) {
    // the old security token belongs to the dead session, so fetch a fresh one before showing the sign-in form
    if (e instanceof ApiError && e.code === "auth_required") { clearOfflineStore().catch(() => {}); clearOfflineDataCaches().catch(() => {}); state.user = null; boot("Your session ended. Sign in again."); return true; }
    if (e instanceof ApiError && e.code === "password_change_required") { boot(); return true; }
    toast(e.message || "Something went wrong.");
    return false;
  },
};

let booting = null;
// One load at a time: overlapping /auth/me calls would each mint their own security token and cookie.
function boot(message) {
  if (!booting) booting = loadSession(message).finally(() => { booting = null; });
  return booting;
}

async function loadSession(message) {
  initOfflineStore();
  let me;
  CoreBrain.setConnection("connecting");
  try {
    me = await api("/auth/me", { coreBrain: false });
    markOnline();
    CoreBrain.setConnection("online");
  } catch (e) {
    markOffline();
    CoreBrain.setConnection("offline");
    const { meta, expired } = await loadCachedSession();
    if (meta && !expired && meta.user_code) {
      state.user = {
        id: meta.user_id,
        code: meta.user_code,
        role: meta.role || "agent",
        display_name: meta.display_name || meta.user_code,
        language: meta.language || "ar",
        permissions: Object.keys(meta.permissions?.can || {}).filter((k) => meta.permissions.can[k]),
        _offlineSnapshot: true,
      };
      state.demoMode = false;
      applyUiLanguage(state.user.language);
      ctx.setAppName(state.appName);
      if (!location.hash || location.hash === "#home") {
        history.replaceState(null, "", "#workspace");
      }
      render(message);
      return;
    }
    const lang = applyUiLanguage(meta?.language || "ar");
    const offlineMsg = expired && meta
      ? translateText("Please connect to refresh.", lang)
      : (e.message || translateText("Available when you're online.", lang));
    root.innerHTML = `<div class="center"><div class="card login"><h2>${t("cannot_reach_server", lang)}</h2><p class="muted">${esc(offlineMsg)}</p><button class="btn primary" id="retry">${t("retry", lang)}</button></div></div>`;
    document.getElementById("retry").onclick = () => boot();
    return;
  }
  if (state.user?.code !== me.user?.code) {
    clearFieldCache();
    if (state.user?.code || !me.user) {
      clearRouteQueryMemory();
      await clearOfflineStore();
      await clearOfflineDataCaches();
    }
  }
  setCsrf(me.csrf); state.user = me.user; state.demoMode = Boolean(me.demo_mode); applyUiLanguage(me.user?.language || "en"); ctx.setAppName(me.app_name);
  if (me.user && !me.user.must_change_password) {
    // Reconcile before rendering: wipes on user switch or perm_version change before showing any data!
    const rec = await reconcileOfflineSession(me.user);
    if (rec.action === "none" || rec.action === "kept" || rec.action === "wiped_user_switch") {
      refreshSnapshot(me.user).catch(() => {});
    }
  }
  render(message);
}

function render(message) {
  shellController?.abort();
  shellController = null;
  offlineBanner?.destroy();
  offlineBanner = null;
  mobileDrawer?.destroy();
  mobileDrawer = null;
  mobileHeader = null;
  activeRouteId = null;
  stopNotifications(); CoreBrain.unmount(); shellFor = null; closeAllDrawers();
  if (!state.user) return renderLogin(message);
  if (state.user.must_change_password) return renderPasswordChange();
  applyUiLanguage(state.user?.language || "en");
  renderShell();
}

function renderLogin(message) {
  const lang = applyUiLanguage(state.user?.language || "en");
  const appLabel = displayAppName(state.appName, lang);
  const isDefaultBrand = isDefaultBrandName(state.appName);
  const loginBrandMarkup = isDefaultBrand
    ? `<div class="brand login-brand is-full">${brandFullSvg({ className: "login-logo-full", label: appLabel })}</div>`
    : `<div class="brand login-brand"><span class="login-logo">${brandMarkSvg({ size: 28, label: appLabel })}</span><div><b>${formatBrandName(state.appName, lang)}</b></div></div>`;
  root.innerHTML = `<div class="center"><div class="card login">
    ${loginBrandMarkup}
    ${message ? `<div class="notice">${esc(message)}</div>` : ""}
    <form id="login" novalidate>
      <div class="field"><label for="u">${t("username", lang)}</label><input id="u" name="username" autocomplete="username" enterkeyhint="next" required autofocus></div>
      <div class="field"><label for="p">${t("password", lang)}</label><input id="p" name="password" type="password" autocomplete="current-password" enterkeyhint="done" required></div>
      <button class="btn primary block">${t("sign_in", lang)}</button>
    </form>
    <p class="muted small support">${t("support", lang)}: <bdi>01020889951</bdi></p></div></div>`;
  const form = document.getElementById("login");
  let shakeTimer = null;
  let submitSeq = 0;

  const cancelPendingShake = () => {
    if (shakeTimer) {
      clearTimeout(shakeTimer);
      shakeTimer = null;
    }
  };
  const clearLoginFieldInvalid = (input) => {
    if (!input) return;
    input.removeAttribute("aria-invalid");
    input.closest(".field")?.classList.remove("is-invalid", "is-shaking");
  };
  const clearAllLoginInvalid = () => {
    clearLoginFieldInvalid(form.username);
    clearLoginFieldInvalid(form.password);
  };
  const shakeTargetsForError = (err) => {
    const fieldKeys = err?.fields ? Object.keys(err.fields) : [];
    const targets = [];
    if (fieldKeys.includes("username")) targets.push(form.username);
    if (fieldKeys.includes("password")) targets.push(form.password);
    if (targets.length) return targets;
    const hasUser = Boolean(form.username.value.trim());
    const hasPass = Boolean(form.password.value);
    if (!hasUser && hasPass) return [form.username];
    if (hasUser && !hasPass) return [form.password];
    return [form.username, form.password];
  };

  form.username.addEventListener("keydown", (ev) => {
    if (ev.key === "Enter" && !ev.isComposing) {
      ev.preventDefault();
      form.password.focus();
    }
  });
  form.username.addEventListener("input", clearAllLoginInvalid);
  form.password.addEventListener("input", clearAllLoginInvalid);

  form.onsubmit = async (ev) => {
    ev.preventDefault();
    const seq = ++submitSeq;
    cancelPendingShake();
    clearAllLoginInvalid();
    const btn = form.querySelector("button");
    setButtonLoading(btn, true);
    try {
      const res = await api("/auth/login", { method: "POST", body: { username: form.username.value, password: form.password.value } });
      await clearOfflineStore();
      await clearOfflineDataCaches();
      clearFieldCache();
      clearRouteQueryMemory();
      setCsrf(res.csrf); state.user = res.user;
      if (res.user && !res.user.must_change_password) {
        refreshSnapshot(res.user, { force: true }).catch(() => {});
      }
      location.hash = "#home";
      render();
    } catch (e) {
      if (seq !== submitSeq || !form.isConnected) return;
      setButtonLoading(btn, false);
      form.querySelector(".form-error")?.remove();
      const targets = shakeTargetsForError(e);
      const reducedMotion = typeof window.matchMedia === "function" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      const finalizeError = () => {
        if (seq !== submitSeq || !form.isConnected) return;
        shakeTimer = null;
        for (const input of targets) {
          input.closest(".field")?.classList.remove("is-shaking");
        }
        showFieldErrors(form, e);
        for (const input of targets) {
          input.setAttribute("aria-invalid", "true");
          input.closest(".field")?.classList.add("is-invalid");
        }
        const focusUsername = targets.length === 1 && targets[0] === form.username;
        if (!focusUsername) form.password.value = "";
        (focusUsername ? form.username : form.password).focus();
      };
      for (const input of targets) {
        input.setAttribute("aria-invalid", "true");
        const field = input.closest(".field");
        if (field) {
          field.classList.remove("is-shaking");
          void field.offsetWidth;
          field.classList.add("is-invalid", "is-shaking");
        }
      }
      if (reducedMotion) {
        finalizeError();
      } else {
        shakeTimer = setTimeout(finalizeError, 340);
      }
    }
  };
}

function renderPasswordChange() {
  const lang = applyUiLanguage(state.user?.language || "en");
  root.innerHTML = `<div class="center"><div class="card login">
    <div class="brand"><b>${t("set_owner_password", lang)}</b><span>${esc(state.appName)}</span></div>
    <div class="notice">${t("password_notice", lang)}</div>
    <form id="pw" novalidate>
      <div class="field"><label for="c">${t("current_password", lang)}</label><input id="c" name="current_password" type="password" autocomplete="current-password" required></div>
      <div class="field"><label for="n">${t("new_password", lang)}</label><input id="n" name="new_password" type="password" autocomplete="new-password" required></div>
      <div class="field"><label for="m">${t("repeat_new_password", lang)}</label><input id="m" name="confirm" type="password" autocomplete="new-password" required></div>
      <button class="btn primary">${t("save_password", lang)}</button> <button class="btn" type="button" id="out">${t("sign_out", lang)}</button>
    </form></div></div>`;
  const form = document.getElementById("pw");
  document.getElementById("out").onclick = signOut;
  form.onsubmit = async (ev) => {
    ev.preventDefault();
    if (form.new_password.value !== form.confirm.value) return showFieldErrors(form, { fields: { confirm: "Passwords do not match." } });
    const btn = form.querySelector('button:not([type="button"])');
    await withButtonLoading(btn, async () => {
      try {
        const res = await api("/auth/owner-password", { method: "POST", body: { current_password: form.current_password.value, new_password: form.new_password.value } });
        state.user = res.user;
        location.hash = defaultLandingHash(res.user, has);
        render(); toast("Password updated.");
      } catch (e) { if (!(e instanceof ApiError && e.fields && Object.keys(e.fields).length) && ctx.fail(e)) return; showFieldErrors(form, e); }
    });
  };
}

async function signOut() {
  stopNotifications();
  clearOnLogout();
  CoreBrain.reset();
  CoreBrain.unmount();
  try {
    await api("/auth/logout", { method: "POST" });
  } catch {
    /* session may already be gone or device is offline — still wipe local data */
  } finally {
    lockOwner();
    await clearOfflineStore().catch(() => {});
    await clearOfflineDataCaches().catch(() => {});
    clearFieldCache();
    clearRouteQueryMemory();
    state.user = null;
    location.hash = "";
  }
  boot();
}

function currentRoute() {
  return resolveHashRoute(location.hash, state.user, {
    routes: ROUTES,
    devRoutes: DEV_ROUTES,
    homeRoute: HOME_ROUTE,
    hasFn: has,
  });
}

// Navigation grouped like the design: everyday pages under Main, owner-only pages under Administration.
function navHtml() {
  const lang = state.user?.language || "en";
  let last = "";
  return routes().filter(allowed).map((r) => {
    const group = r.owner ? t("administration", lang) : t("main", lang);
    const label = group !== last ? `<p class="nav-label">${group}</p>` : "";
    last = group;
    return `${label}<a href="#${r.id}" data-nav="${r.id}">${icon(r.id)}<span>${esc(t(r.labelKey, lang))}</span></a>`;
  }).join("");
}

function syncSidebarState(routeId = currentRoute().route.id) {
  const shell = document.querySelector(".shell");
  const side = document.querySelector(".side");
  const expanded = routeId !== "home";
  shell?.classList.toggle("sidebar-fixed", expanded);
  if (expanded) side?.classList.remove("rail-locked");
}

function lockSidebarsForTransition(toHome = false) {
  const side = document.querySelector(".side");
  if (!side) return;
  if (document.activeElement && side.contains(document.activeElement)) {
    document.activeElement.blur?.();
  }
  if (toHome) {
    side.classList.add("rail-locked");
  } else {
    side.classList.remove("rail-locked");
  }
}

function renderShell() {
  shellController = new AbortController();
  const { signal } = shellController;
  const dev = state.user.role === "developer";
  const lang = applyUiLanguage(state.user?.language || "en");
  const routeIdInit = currentRoute().route.id;
  const initialExpanded = routeIdInit !== "home";
  root.innerHTML = `<div class="shell${initialExpanded ? " sidebar-fixed" : ""}">
    <aside class="side"><div class="side-head"><a class="brand" href="#home" title="${esc(displayAppName(state.appName, lang))}"><div class="mark" aria-hidden="true">${brandMarkSvg({ size: 26 })}</div><div class="brand-text"><b>${formatBrandName(state.appName, lang)}</b></div></a>
      <button class="btn nav-toggle" id="nav-toggle" aria-expanded="false" aria-controls="main-nav">${t("menu", lang)}</button></div>
      <nav class="nav" id="main-nav" aria-label="${t("main", lang)}">${navHtml()}</nav>
      <div class="foot">
        <div class="side-account-row">
          <div class="side-account-info" title="${esc(state.user.display_name)} (${esc(state.user.code)})">
            <span class="me-av" aria-hidden="true">${esc(initials(state.user.display_name))}</span>
            <span class="side-account-text"><strong>${esc(state.user.display_name)}</strong><bdi class="code muted">${esc(state.user.code)}</bdi></span>
          </div>
          <div id="corebrain-mount" class="cb-mount"></div>
        </div>
        <a href="tel:01020889951">${icon("phone")}<span>${t("support", lang)} <bdi>01020889951</bdi></span></a>
      </div></aside>
    <div class="main"><header class="top"><div class="top-start"><h1 id="title"></h1>${state.demoMode ? `<span class="demo-pill" id="demo-badge" title="${esc(lang === "ar" ? "وضع تجريبي — بيانات وهمية فقط" : "Demo mode — seeded dummy data only")}">${esc(lang === "ar" ? "تجريبي" : "Demo")}</span>` : ""}</div>
      <div class="who">
        ${dev ? "" : `<form class="top-search" id="top-search-form" role="search">
          <span class="top-search-ic" aria-hidden="true">${icon("search")}</span>
          <input type="search" id="top-global-search" placeholder="${esc(lang === "ar" ? "بحث سريع... (⌘K)" : "Quick search… (⌘K)")}" aria-label="${esc(lang === "ar" ? "بحث سريع" : "Quick search")}" autocomplete="off">
        </form>`}
        <button class="btn ghost small top-util-btn" id="top-lang-btn" type="button" title="${esc(t("language", lang))}" aria-label="${esc(t("language", lang))}">${lang === "ar" ? "EN" : "عربي"}</button>
        <button class="btn ghost small top-util-btn top-theme-btn" id="top-theme-btn" type="button" title="${esc(lang === "ar" ? "تبديل المظهر" : "Toggle theme")}" aria-label="${esc(lang === "ar" ? "تبديل المظهر" : "Toggle theme")}">${icon(resolveTheme() === "dark" ? "sun" : "moon")}</button>
        ${dev ? "" : `<div class="notif-wrap" id="notif-wrap">
          <button class="btn notif-bell-btn" id="notif-bell-btn" type="button" aria-label="${esc(translateText("Notifications", lang))}" aria-haspopup="true" aria-expanded="false" aria-controls="notif-dropdown">
            ${icon("bell")}
            <span class="count notif-badge hidden" id="notif-badge">0</span>
          </button>
          <div class="notif-dropdown hidden" id="notif-dropdown" role="dialog" aria-label="${esc(translateText("Notifications", lang))}">
            <div class="notif-head">
              <h3>${esc(translateText("Notifications", lang))}</h3>
              <button class="btn small" id="notif-read-all" type="button">${esc(translateText("Mark all read", lang))}</button>
            </div>
            <div class="notif-list" id="notif-list" role="list"></div>
          </div>
        </div>`}
        <span class="me"><span class="me-av" aria-hidden="true">${esc(initials(state.user.display_name))}</span><span>${esc(state.user.display_name)} <bdi class="code muted">${esc(state.user.code)}</bdi></span></span></div></header>
      <main class="content" id="view"></main></div></div>`;
  const shell = document.querySelector(".shell");
  const mainEl = shell.querySelector(".main");
  const topEl = mainEl.querySelector(".top");
  offlineBanner?.destroy();
  offlineBanner = createOfflineBanner({
    onOnline: () => {
      if (state.user?._offlineSnapshot) boot();
    },
  });
  topEl?.insertAdjacentElement("afterend", offlineBanner.el);
  const syncOfflineAttr = (off) => {
    document.documentElement.dataset.offline = off ? "true" : "";
    offlineBanner?.update(0);
  };
  syncOfflineAttr(isOffline());
  const unsubOfflineUi = onOfflineChange(syncOfflineAttr);
  const unsubOwnerLock = onOwnerLockChange((locked) => {
    if (locked && isOffline() && state.user?.role === "owner") {
      renderRoute();
    }
  });
  signal.addEventListener("abort", () => {
    unsubOfflineUi();
    unsubOwnerLock();
    offlineBanner?.destroy();
    offlineBanner = null;
  }, { once: true });
  mobileHeader = createPageHeader({
    variant: "main",
    title: state.appName,
    menuButtonId: "m-hamburger",
    onMenuClick: () => openMobileDrawer(),
  });
  mainEl.insertBefore(mobileHeader.el, topEl);

  let latestActivityUnread = 0;

  const PERMISSION_CATALOG = [
    { key: "inventory.manage_entries", label: "Manage properties in inventories (add from HQ & remove)", group: "Inventories" },
    { key: "property.view_published", label: "View properties published to them", group: "Properties" },
    { key: "property.edit_permitted", label: "Edit central details the owner allows", group: "Properties" },
    { key: "task.create", label: "Create tasks", group: "Tasks" },
    { key: "task.manage_own", label: "Update and complete own tasks", group: "Tasks" },
    { key: "whatsapp.view_assigned", label: "View assigned WhatsApp conversations", group: "WhatsApp" },
    { key: "whatsapp.send", label: "Send WhatsApp messages", group: "WhatsApp" },
    { key: "ai.review_suggestions", label: "Approve or dismiss AI-suggested replies", group: "AI" },
    { key: "ai.set_mode", label: "Choose Automatic or Approval-only AI replies for own conversations", group: "AI" },
    { key: "property.add_hq", label: "Add properties to the HQ Inventory and choose who sees them", group: "Special" },
    { key: "property.delete_hq", label: "Delete properties from the HQ Inventory", group: "Special" },
    { key: "property.view_private", label: "View private property fields", group: "Special" },
    { key: "properties.assign", label: "Property assignments", group: "Special" },
    { key: "agents.view", label: "View Agents monitoring and response-rate analytics", group: "Special" },
    { key: "clients.manage_all", label: "Manage all clients, conflict resolution, ownership transfers, and all viewings", group: "Special" },
  ];

  function openAccountDetailsSheet() {
    const lang = state.user?.language || "en";
    const u = state.user || {};
    const wrap = document.createElement("div");
    wrap.className = "m-settings-page";

    const idCard = document.createElement("div");
    idCard.className = "m-settings-card";
    const idTop = document.createElement("div");
    idTop.style.cssText = "display:flex;align-items:center;gap:12px;";
    const av = createAvatar({ name: u.display_name || u.username || "User", size: 48 });
    const idMeta = document.createElement("div");
    idMeta.style.cssText = "min-width:0;flex:1;";
    const nm = document.createElement("div");
    nm.style.cssText = "font-size:16px;font-weight:600;color:var(--text-primary);";
    nm.textContent = u.display_name || u.username || "";
    const sub = document.createElement("div");
    sub.style.cssText = "font-size:13px;color:var(--text-secondary);";
    const roleLabel = translateText(u.role === "owner" ? "Owner" : u.role === "developer" ? "Developer" : "Agent", lang);
    sub.textContent = [u.code, roleLabel, u.username ? `@${u.username}` : ""].filter(Boolean).join(" · ");
    idMeta.append(nm, sub);
    idTop.append(av, idMeta);
    idCard.appendChild(idTop);
    if (u.contact_info) {
      const ci = document.createElement("div");
      ci.style.cssText = "font-size:13px;color:var(--text-secondary);";
      ci.textContent = `${translateText("Contact info", lang)}: ${u.contact_info}`;
      idCard.appendChild(ci);
    }
    wrap.appendChild(idCard);

    // Preferences (Language + Appearance)
    const prefGroup = document.createElement("div");
    prefGroup.className = "m-settings-group";
    prefGroup.appendChild(createLanguageControl({
      variant: "inline",
      lang: state.user.language || "en",
      current: state.user.language || "en",
      onSelect: async (nextLang) => {
        if (nextLang === (state.user?.language || "en")) return true;
        try {
          const res = await api("/auth/language", { method: "PATCH", body: { language: nextLang } });
          state.user = { ...state.user, ...res.user };
          sheet.close({ immediate: true });
          applyUiLanguage(state.user.language || "en");
          render();
          return true;
        } catch (e) {
          toast(e.message || t("could_not_change_language", lang));
          return false;
        }
      },
    }));
    prefGroup.appendChild(createAppearanceControl({
      variant: "inline",
      lang: state.user.language || "en",
      onChanged: () => toast(t("appearance_saved", state.user.language || "en")),
    }));
    prefGroup.appendChild(createInstallAppControl({
      variant: "inline",
      lang: state.user.language || "en",
    }));
    wrap.appendChild(prefGroup);

    // Permissions (mirrors Desktop Accounts/Role matrix cleanly without hitting owner-only endpoint)
    const permSection = document.createElement("div");
    permSection.className = "m-settings-card";
    const permHeading = document.createElement("div");
    permHeading.style.cssText = "font-size:14px;font-weight:600;color:var(--text-primary);display:flex;align-items:center;justify-content:space-between;gap:8px;";
    const permTitle = document.createElement("span");
    permTitle.textContent = translateText("Account permissions", lang);
    permHeading.appendChild(permTitle);

    if (u.role === "owner" || u.role === "developer") {
      permHeading.appendChild(createStatusPill({
        label: translateText(u.role === "owner" ? "Owner access" : "Developer access", lang),
        variant: "success",
      }));
      permSection.appendChild(permHeading);
    } else {
      const grantedCount = PERMISSION_CATALOG.filter((p) => has(u, p.key)).length;
      permHeading.appendChild(createStatusPill({
        label: `${grantedCount}/${PERMISSION_CATALOG.length}`,
        variant: grantedCount > 0 ? "success" : "default",
      }));
      permSection.appendChild(permHeading);
      const list = document.createElement("div");
      list.className = "m-perm-list";
      const groups = [];
      PERMISSION_CATALOG.forEach((p) => {
        let grp = groups.find((g) => g.name === p.group);
        if (!grp) {
          grp = { name: p.group, items: [] };
          groups.push(grp);
        }
        grp.items.push(p);
      });
      groups.forEach((g) => {
        const gEl = document.createElement("div");
        gEl.className = "m-perm-group";
        const gTitle = document.createElement("div");
        gTitle.className = "m-perm-group-title";
        gTitle.textContent = translateText(g.name, lang);
        gEl.appendChild(gTitle);
        g.items.forEach((p) => {
          const ok = has(u, p.key);
          const item = document.createElement("div");
          item.className = `m-perm-item${ok ? "" : " is-denied"}`;
          const txt = document.createElement("span");
          txt.textContent = translateText(p.label, lang);
          item.append(txt, createStatusPill({
            label: ok ? translateText("Enabled", lang) : translateText("Off", lang),
            variant: ok ? "success" : "default",
          }));
          gEl.appendChild(item);
        });
        list.appendChild(gEl);
      });
      permSection.appendChild(list);
    }
    wrap.appendChild(permSection);

    const outBtn = createButton({
      label: t("sign_out", lang),
      icon: "logout",
      variant: "destructive",
      block: true,
      onClick: async () => {
        const ok = await confirmSheet({
          title: t("sign_out", lang),
          message: translateText("Sign out of your account?", lang),
          confirmLabel: t("sign_out", lang),
          cancelLabel: translateText("Cancel", lang),
          destructive: true,
        });
        if (ok) {
          sheet.close({ immediate: true });
          signOut();
        }
      },
    });
    wrap.appendChild(outBtn);

    const sheet = createBottomSheet({
      title: translateText("Account details", lang),
      content: wrap,
      returnFocusTo: mobileHeader?.menuBtn,
    });
    sheet.open();
  }

  function openMobileDrawer() {
    mobileDrawer?.destroy();
    const curLang = state.user?.language || "en";
    const curId = currentRoute().route.id;

    const brand = document.createElement("div");
    brand.className = "m-drawer-brand";
    const markWrap = document.createElement("span");
    markWrap.className = "m-drawer-logo";
    markWrap.innerHTML = brandMarkSvg({ size: 22 });
    const b = document.createElement("b");
    b.textContent = displayAppName(state.appName, state.user?.language || "en");
    brand.append(markWrap, b);

    const navBody = document.createElement("div");
    const addDrawerLink = ({ id, label, iconName }) => {
      const active = curId === id;
      navBody.appendChild(createListRow({
        leading: createIcon(iconName || id),
        title: label,
        as: "a",
        href: `#${id}`,
        ariaCurrent: active ? "page" : "",
        variant: "drawer",
        onClick: () => {
          mobileDrawer?.close({ immediate: true });
          lockSidebarsForTransition(id === "home");
        },
      }));
    };

    const allowedRoutes = routes().filter(allowed);
    if (!dev) {
      const mainLbl = document.createElement("div");
      mainLbl.className = "m-drawer-section-label";
      mainLbl.textContent = t("main", curLang);
      navBody.appendChild(mainLbl);
      addDrawerLink({ id: "home", label: t("home", curLang), iconName: "home" });
    }
    let lastGroup = dev ? "" : t("main", curLang);
    allowedRoutes.forEach((r) => {
      const group = r.owner ? t("administration", curLang) : t("main", curLang);
      if (!dev && group !== lastGroup) {
        lastGroup = group;
        const lbl = document.createElement("div");
        lbl.className = "m-drawer-section-label";
        lbl.textContent = group;
        navBody.appendChild(lbl);
      }
      addDrawerLink({ id: r.id, label: t(r.labelKey, curLang), iconName: r.id });
    });

    const footerBody = document.createElement("div");
    const u = state.user || {};
    const userRowBtn = document.createElement("button");
    userRowBtn.type = "button";
    userRowBtn.className = "m-drawer-user";
    const uAv = createAvatar({ name: u.display_name || u.username || "User", size: 36 });
    const uInfo = document.createElement("span");
    uInfo.className = "m-drawer-user-info";
    const uName = document.createElement("span");
    uName.className = "m-drawer-user-name";
    uName.textContent = u.display_name || u.username || "";
    const uSub = document.createElement("span");
    uSub.className = "m-drawer-user-sub";
    const roleTxt = translateText(u.role === "owner" ? "Owner" : u.role === "developer" ? "Developer" : "Agent", curLang);
    uSub.textContent = [u.code, roleTxt].filter(Boolean).join(" · ");
    uInfo.append(uName, uSub);
    userRowBtn.append(uAv, uInfo, createIcon("chevronRight", { flipRtl: true }));
    userRowBtn.addEventListener("click", () => {
      mobileDrawer?.close({ immediate: true });
      openAccountDetailsSheet();
    });
    footerBody.appendChild(userRowBtn);

    if (!dev) {
      footerBody.appendChild(createListRow({
        leading: createIcon("activity"),
        title: translateText("Notifications", curLang),
        trailing: latestActivityUnread > 0 ? createUnreadBadge(latestActivityUnread) : null,
        variant: "drawer",
        onClick: () => {
          mobileDrawer?.close({ immediate: true });
          document.getElementById("notif-bell-btn")?.click();
        },
      }));
    }
    footerBody.appendChild(createListRow({
      leading: createIcon("phone"),
      title: `${t("support", curLang)} 01020889951`,
      as: "a",
      href: "tel:01020889951",
      variant: "drawer",
      onClick: () => mobileDrawer?.close({ immediate: true }),
    }));
    footerBody.appendChild(createListRow({
      leading: createIcon("logout"),
      title: t("sign_out", curLang),
      variant: "destructive",
      onClick: async () => {
        mobileDrawer?.close({ immediate: true });
        const ok = await confirmSheet({
          title: t("sign_out", curLang),
          message: translateText("Sign out of your account?", curLang),
          confirmLabel: t("sign_out", curLang),
          cancelLabel: translateText("Cancel", curLang),
          destructive: true,
        });
        if (ok) signOut();
      },
    }));

    mobileDrawer = createDrawer({
      ariaLabel: t("menu", curLang),
      headerContent: brand,
      bodyContent: navBody,
      footerContent: footerBody,
      returnFocusTo: mobileHeader?.menuBtn,
    });
    mobileDrawer.open();
  }

  window.addEventListener("mm:sign-out-requested", () => signOut(), { signal });
  window.addEventListener("mm:language-apply", (ev) => {
    applyUiLanguage(ev.detail?.language || state.user?.language || "en");
    render();
  }, { signal });

  const side = document.querySelector(".side"), navToggle = document.getElementById("nav-toggle"), nav = document.getElementById("main-nav");
  side.addEventListener("pointerleave", () => side.classList.remove("rail-locked"));
  side.addEventListener("pointerenter", () => side.classList.remove("rail-locked"));
  navToggle.onclick = () => {
    const expanded = !side.classList.contains("nav-open");
    side.classList.toggle("nav-open", expanded);
    navToggle.setAttribute("aria-expanded", String(expanded));
  };
  side.querySelector(".brand")?.addEventListener("click", () => {
    side.classList.remove("nav-open");
    navToggle.setAttribute("aria-expanded", "false");
    lockSidebarsForTransition(true);
  });
  nav.onclick = (event) => {
    if (!event.target.closest("a")) return;
    side.classList.remove("nav-open");
    navToggle.setAttribute("aria-expanded", "false");
    lockSidebarsForTransition(false);
    shell.classList.add("sidebar-fixed");
  };
  if (!dev) {
    initNotifications(ctx);
    mountNotifications(document.getElementById("notif-wrap"), ctx, (n) => {
      latestActivityUnread = Number(n) || 0;
    });
    window.addEventListener("mm:data-mutated", () => {
      const { route } = currentRoute();
      const view = document.getElementById("view");
      if (route.id === "home" && view && !document.querySelector("dialog[open]")) {
        renderHome(view).catch(() => {});
      }
    }, { signal });
  }
  const topSearchForm = document.getElementById("top-search-form");
  const topSearchInput = document.getElementById("top-global-search");
  if (topSearchForm && topSearchInput) {
    topSearchForm.addEventListener("submit", (ev) => {
      ev.preventDefault();
      const q = topSearchInput.value.trim();
      const { route } = currentRoute();
      const target = route.id === "clients" ? "clients" : "workspace";
      location.hash = q ? `#${target}?q=${encodeURIComponent(q)}` : `#${target}`;
      topSearchInput.blur();
    }, { signal });
    document.addEventListener("keydown", (ev) => {
      if ((ev.metaKey || ev.ctrlKey) && String(ev.key).toLowerCase() === "k") {
        ev.preventDefault();
        topSearchInput.focus();
        topSearchInput.select();
      }
    }, { signal });
  }
  const topLangBtn = document.getElementById("top-lang-btn");
  if (topLangBtn) {
    topLangBtn.addEventListener("click", async () => {
      const nextLang = (state.user?.language || "en") === "ar" ? "en" : "ar";
      topLangBtn.disabled = true;
      try {
        if (!state.demoMode) {
          const res = await api("/auth/language", { method: "PATCH", body: { language: nextLang } });
          if (res?.user) state.user = res.user;
        } else if (state.user) {
          state.user = { ...state.user, language: nextLang };
        }
        applyUiLanguage(nextLang);
        ctx.setAppName(state.appName);
        render();
      } catch (e) {
        topLangBtn.disabled = false;
        ctx.fail(e);
      }
    }, { signal });
  }
  const topThemeBtn = document.getElementById("top-theme-btn");
  if (topThemeBtn) {
    const syncThemeBtn = () => {
      topThemeBtn.innerHTML = icon(resolveTheme() === "dark" ? "sun" : "moon");
    };
    topThemeBtn.addEventListener("click", () => {
      const next = resolveTheme() === "dark" ? "light" : "dark";
      setThemePreference(next);
      syncThemeBtn();
    }, { signal });
    const unsubTheme = subscribeTheme(syncThemeBtn);
    signal.addEventListener("abort", unsubTheme, { once: true });
  }
  shellFor = state.user.code;
  CoreBrain.mount(document.getElementById("corebrain-mount"));
  installSelectAutoUpgrade();
  mountCoreChat();
  if (!dev) mountViewingBubble({ signal });
  renderRoute();
}

function renderRoute() {
  closeFloatingMenus();
  closeAllDrawers();
  mobileDrawer?.close({ immediate: true });
  const { route, param, redirectHash } = currentRoute();
  const prevRouteId = activeRouteId;
  activeRouteId = route.id;
  if (redirectHash && location.hash !== redirectHash) {
    history.replaceState(null, "", redirectHash);
  }
  const { pathPart, params: queryParams } = parseRouteParam(param || "");
  const nextBase = `${route.id}/${pathPart}`;
  const cleanWaParam = param === "qr" ? "" : (param || "");
  const isWaAi = route.id === "whatsapp" && cleanWaParam === "ai";
  const sameWaConvSession = prevRouteId === "whatsapp" && route.id === "whatsapp" && !waSubTabWasAi && !isWaAi && document.getElementById("wa-body");
  waSubTabWasAi = isWaAi;

  lockSidebarsForTransition(route.id === "home");
  syncSidebarState(route.id);
  const routeLabel = t(route.labelKey || route.id, state.user?.language || "en");
  mobileHeader?.setTitle(routeLabel);
  document.querySelectorAll("[data-nav]").forEach((a) => (a.dataset.nav === route.id ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current")));
  const sideBrand = document.querySelector(".side .brand");
  if (sideBrand) {
    if (route.id === "home") sideBrand.setAttribute("aria-current", "page");
    else sideBrand.removeAttribute("aria-current");
  }
  document.getElementById("title").innerHTML = `<a class="crumb" href="#home">${esc(state.appName)}</a><span class="sep">/</span>${esc(routeLabel)}`;
  document.title = `${routeLabel} · ${state.appName}`;

  if (sameWaConvSession) {
    activeRouteBase = nextBase;
    window.dispatchEvent(new CustomEvent("mm:wa-subroute", { detail: { param: cleanWaParam } }));
    return;
  }
  if (!redirectHash && prevRouteId === route.id && activeRouteBase === nextBase && document.getElementById("view")?.childElementCount > 0) {
    window.dispatchEvent(new CustomEvent("mm:route-query-change", { detail: { routeId: route.id, pathPart, params: queryParams } }));
    return;
  }
  activeRouteBase = nextBase;
  window.dispatchEvent(new CustomEvent("mm:before-route-leave", { detail: { next: route.id } }));
  const view = document.getElementById("view");
  const fresh = view.cloneNode(false); view.replaceWith(fresh);  // drops listeners and timers tied to the old view
  fresh.classList.toggle("wide", route.id === "whatsapp");  // the chat gets the full width of the content column
  fresh.classList.add("view-enter");
  fresh.innerHTML = `<div class="view-skeleton" aria-busy="true" aria-label="Loading">
    <div class="view-skel-head"><span class="view-skel-bar is-title"></span><span class="view-skel-bar is-pill"></span></div>
    <div class="view-skel-grid"><div class="view-skel-card"></div><div class="view-skel-card"></div><div class="view-skel-card"></div></div>
    <div class="view-skel-surface"></div>
  </div>`;
  fresh.addEventListener("click", (ev) => {
    const link = ev.target.closest("a[href^='#']");
    if (link) lockSidebarsForTransition();
  });
  if (isOffline()) {
    isCurrentSnapshotExpired().then((expired) => {
      if (!fresh.isConnected) return;
      if (expired) {
        const lang = state.user?.language || "ar";
        fresh.innerHTML = `<section class="card pv-screen" role="status">
          <h2 class="pv-screen-title">${esc(translateText("Please connect to refresh.", lang))}</h2>
          <p class="muted pv-screen-hint">${esc(translateText("Available when you're online.", lang))}</p>
          <button type="button" class="btn primary" data-exp-retry>${esc(translateText("Retry", lang))}</button>
        </section>`;
        fresh.querySelector("[data-exp-retry]")?.addEventListener("click", () => boot());
      }
    });
    const isOwner = state.user?.role === "owner";
    if (isOwner) {
      isOwnerSnapshotLocked().then((locked) => {
        if (!fresh.isConnected) return;
        if (locked) {
          const lang = state.user?.language || "ar";
          const tr = (s) => translateText(s, lang);
          fresh.innerHTML = `<section class="card pv-screen" role="dialog" aria-label="${esc(tr("Unlock offline data"))}">
            <h2 class="pv-screen-title">${esc(tr("Unlock offline data"))}</h2>
            <p class="muted pv-screen-hint">${esc(tr("Enter your offline PIN to decrypt local CRM data."))}</p>
            <form id="owner-pin-unlock-form" style="width:100%;max-width:260px;display:flex;flex-direction:column;gap:10px;margin-top:8px;" novalidate>
              <input type="password" inputmode="numeric" autocomplete="off" name="pin" placeholder="${esc(tr("Offline PIN"))}" required autofocus>
              <p class="small err" id="owner-pin-err" hidden></p>
              <button type="submit" class="btn primary">${esc(tr("Unlock"))}</button>
              <button type="button" class="btn small" id="owner-wipe-btn">${esc(tr("Wipe local data"))}</button>
            </form>
          </section>`;
          const pinForm = fresh.querySelector("#owner-pin-unlock-form");
          const pinErr = fresh.querySelector("#owner-pin-err");
          pinForm.onsubmit = async (ev) => {
            ev.preventDefault();
            pinErr.hidden = true;
            try {
              await unlockOwnerOffline(pinForm.pin.value);
              activeRouteBase = null;
              renderRoute();
            } catch (err) {
              pinErr.textContent = tr(err?.message || "Incorrect PIN.");
              pinErr.hidden = false;
              pinForm.pin.value = "";
              pinForm.pin.focus();
            }
          };
          fresh.querySelector("#owner-wipe-btn").onclick = async () => {
            lockOwner();
            await clearOfflineStore();
            boot();
          };
          return;
        }
        if (["accounts", "audit", "settings", "updates", "home"].includes(route.id)) {
          renderPrivateScreen(fresh, { heading: routeLabel, onlineOnly: true, onRetry: () => boot() });
          return;
        }
        Promise.resolve(route.render(fresh, ctx, param)).then(() => {
          fresh.classList.remove("view-enter");
          void fresh.offsetWidth;
          fresh.classList.add("view-enter");
        }).catch((e) => {
          if (!ctx.fail(e)) fresh.innerHTML = `<div class="card"><h2>This page could not load</h2><p class="muted">${esc(e.message)}</p></div>`;
        });
      });
      return;
    }
    const screenMode = getScreenCacheMode(route.id, state.user?.role || "agent");
    if (screenMode === "private_locked") {
      renderPrivateScreen(fresh, { heading: routeLabel, capability: "clients.view" });
      return;
    }
    if (screenMode === "online_only") {
      renderPrivateScreen(fresh, { heading: routeLabel, onlineOnly: true, onRetry: () => boot() });
      return;
    }
  }
  Promise.resolve(route.render(fresh, ctx, param)).then(() => {
    fresh.classList.remove("view-enter");
    void fresh.offsetWidth;
    fresh.classList.add("view-enter");
  }).catch((e) => {
    if (!ctx.fail(e)) fresh.innerHTML = `<div class="card"><h2>This page could not load</h2><p class="muted">${esc(e.message)}</p></div>`;
  });
}

const SHORTCUT_META = {
  workspace: {
    desc: "Shared inventory table, pricing, and publishing",
    badgeKey: "properties_available",
    badgeLabel: "properties",
    primary: true,
  },
  inventories: {
    desc: "Custom property collections and linked agent lists",
    badgeKey: "inventories",
    badgeLabel: "lists",
    primary: true,
  },
  whatsapp: {
    desc: "Client threads, suggested replies, and property links",
    badgeKey: "unread_conversations",
    badgeLabel: "unread",
    primary: true,
  },
  clients: {
    desc: "Client ownership, viewings, inquiries, notes, and conflicts",
    primary: true,
  },
  agents: {
    desc: "Agent response latency, message volume, and property inquiry performance",
    primary: true,
  },
  accounts: {
    desc: "Agent accounts, roles, and access permissions",
  },
  audit: {
    desc: "Security, account, and property change log",
  },
  settings: {
    desc: "Branding, language, and WhatsApp Business lines",
  },
  updates: {
    desc: "System-wide release announcements",
  },
};

function buildQuickShortcutsSection(overview) {
  const availableRoutes = routes().filter(allowed);
  const priorityOrder = ["workspace", "inventories", "whatsapp", "agents", "accounts", "audit", "settings", "updates"];
  const sortedRoutes = [...availableRoutes].sort((a, b) => {
    const ia = priorityOrder.indexOf(a.id);
    const ib = priorityOrder.indexOf(b.id);
    return (ia === -1 ? 99 : ia) - (ib === -1 ? 99 : ib);
  });
  const lang = state.user?.language || "en";
  const primaryRoutes = sortedRoutes.filter((r) => SHORTCUT_META[r.id]?.primary);
  const utilityRoutes = sortedRoutes.filter((r) => !SHORTCUT_META[r.id]?.primary);
  const primaryCards = (primaryRoutes.length ? primaryRoutes : sortedRoutes).map((r) => {
    const meta = SHORTCUT_META[r.id] || { desc: "" };
    const rawCount = meta.badgeKey && overview && overview[meta.badgeKey] != null ? Number(overview[meta.badgeKey]) : null;
    const badgeHtml = rawCount != null
      ? `<span class="shortcut-badge${rawCount > 0 && (meta.badgeKey === "unread_conversations" || meta.badgeKey === "pending_tasks" || meta.badgeKey === "unread_events") ? " highlight" : ""}">${rawCount} ${esc(meta.badgeLabel || "")}</span>`
      : "";
    return `<a class="card shortcut-card${meta.primary ? " shortcut-primary" : ""}" href="#${esc(r.id)}" data-shortcut="${esc(r.id)}">
      <div class="shortcut-top">
        <div class="shortcut-icon">${icon(r.id)}</div>
        ${badgeHtml}
      </div>
      <div class="shortcut-body">
        <h3>${esc(t(r.labelKey, lang))}</h3>
        <p class="muted small">${esc(meta.desc)}</p>
      </div>
      <div class="shortcut-go"><span class="small">Open page</span> ${icon("chevronRight", { flipRtl: true })}</div>
    </a>`;
  }).join("");
  const utilityHtml = utilityRoutes.length && primaryRoutes.length
    ? `<div class="home-shortcuts-utility-list">${utilityRoutes.map((r) => `
        <a class="shortcut-utility-row" href="#${esc(r.id)}" data-shortcut="${esc(r.id)}">
          <div class="shortcut-utility-main">${icon(r.id)}<span>${esc(t(r.labelKey, lang))}</span></div>
          <span class="shortcut-utility-arrow" aria-hidden="true">${icon("chevronRight", { flipRtl: true })}</span>
        </a>`).join("")}</div>`
    : "";

  return `<section class="home-shortcuts-section">
    <div class="page-head">
      <div>
        <h2>Quick Shortcuts</h2>
      </div>
    </div>
    <div class="home-shortcuts-grid">
      ${primaryCards}
    </div>
    ${utilityHtml}
  </section>`;
}

function buildMetricCards(o, ownerData) {
  const ov = o || {};
  const isOwner = state.user?.role === "owner" || Boolean(ownerData);
  const hqCount = ov.hq_updates ?? 0;
  const hqSummary = ov.hq_update_summary || (hqCount > 0 ? "Updates available in HQ Inventory" : "No recent HQ updates");
  return `<div class="grid dashboard-kpis">
      <a class="card stat" href="#whatsapp"><span class="muted">Unread Messages</span><b>${ov.unread_conversations ?? 0}</b></a>
      ${isOwner ? `<a class="card stat" href="#whatsapp"><span class="muted">Unread messages from Agents</span><b>${ov.unread_agent_messages ?? 0}</b></a>` : ""}
      <a class="card stat" href="#workspace"><span class="muted">Updates from the HQ inventory</span><b>${hqCount}</b><small class="stat-sub muted small">${esc(hqSummary)}</small></a>
      <a class="card stat" href="#workspace"><span class="muted">Properties available</span><b>${ov.properties_available ?? 0}</b></a></div>`;
}

function formatWorkspaceContextDate(lang) {
  try {
    return new Intl.DateTimeFormat(lang === "ar" ? "ar-EG" : "en-US", {
      timeZone: "Africa/Cairo",
      weekday: "short",
      day: "numeric",
      month: "long",
      year: "numeric",
    }).format(new Date());
  } catch {
    return "";
  }
}

function renderAbout(el) {
  const lang = state.user?.language || "en";
  const tr = (text) => translateText(text, lang);
  el.innerHTML = `<main class="about-page">
    <header class="about-header">
      <img class="about-logo" src="/static/img/logo-full.svg?v=basitix-1" alt="${esc(tr("Basit CRM logo"))}">
      <div class="about-title-row"><h2>${esc(tr("About Basit CRM"))}</h2><span class="about-version">v1.0.4</span></div>
      <p class="about-positioning">${esc(tr("Simple, fast business software built for local teams—no bloated menus, no learning curve"))}</p>
    </header>
    <section class="about-story" aria-labelledby="about-story-title">
      <h3 id="about-story-title">${esc(tr("Our mission"))}</h3>
      <p>${esc(tr("Basit CRM helps local real-estate teams manage properties, client follow-ups, and conversations in one straightforward workspace. We focus on the daily essentials so teams can get started quickly and spend less time navigating software."))}</p>
    </section>
    <section class="about-info-grid" aria-label="${esc(tr("App information"))}">
      <a class="about-info-card about-website-card" href="https://basitix.github.io/Basitix-website/ar/" target="_blank" rel="noopener noreferrer">
        <span class="about-info-label">${esc(tr("Website"))}</span>
        <span class="about-info-value">basitix.github.io/Basitix-website <span aria-hidden="true">↗</span></span>
      </a>
      <div class="about-info-card">
        <span class="about-info-label">${esc(tr("Support / Contact"))}</span>
        <span class="about-info-value"><a href="https://wa.me/201020889951" target="_blank" rel="noopener noreferrer">WhatsApp: 01020889951</a></span>
        <span class="about-info-value"><a href="mailto:contact.sief232mohamed@gmail.com">contact.sief232mohamed@gmail.com</a></span>
      </div>
      <div class="about-info-card">
        <span class="about-info-label">${esc(tr("Version & license"))}</span>
        <span class="about-info-value">${esc(tr("App version"))}: v1.0.4</span>
        <span class="about-info-value">${esc(tr("License status"))}: ${esc(tr("Not configured"))}</span>
      </div>
      <div class="about-info-card">
        <span class="about-info-label">${esc(tr("Last updated"))}</span>
        <span class="about-info-value">${esc(tr("December 1, 2026"))}</span>
      </div>
    </section>
    <footer class="about-footer">${esc(tr("All rights reserved. Copying, sharing, or redistributing this software without prior written permission from the company is prohibited."))}</footer>
  </main>`;
}

async function renderHome(el) {
  let overview = null;
  let ownerData = null;
  if (state.user?.role !== "developer") {
    try {
      const d = await api("/dashboard");
      overview = d?.overview || null;
      ownerData = d?.owner || null;
    } catch {
      overview = null;
    }
  }
  const lang = state.user?.language || "en";
  const displayName = state.user?.display_name || "Agent";
  const userCode = state.user?.code ? `<bdi class="code muted">${esc(state.user.code)}</bdi>` : "";
  const dateLabel = formatWorkspaceContextDate(lang);
  el.innerHTML = `<div class="home-page">
    <header class="workspace-greeting">
      <div class="greeting-speaker">
        <div class="greeting-avatar" title="${esc(displayAppName(state.appName, lang))}">
          ${brandMarkSvg({ className: "brand-svg-mark greeting-avatar-logo", size: 28, label: displayAppName(state.appName, lang) })}
        </div>
        <div class="greeting-bubble">
          <h2>${esc(displayAppName(state.appName, lang))} · <bdi>${esc(displayName)}</bdi></h2>
          <p class="muted small">${[dateLabel ? `<bdi>${esc(dateLabel)}</bdi>` : "", userCode].filter(Boolean).join(" · ")}</p>
        </div>
      </div>
    </header>
    ${state.user?.role !== "developer" ? buildMetricCards(overview, ownerData) : ""}
    ${buildQuickShortcutsSection(overview)}
  </div>`;
}

// Progressive image reveal (cached images resolve immediately without flicker).
const REVEAL_IMG_SELECTOR = ".prop-media-thumb img, .gallery img, .cf-image-preview, .mm-link-image, .mm-fb-thumb, .mm-property-detail img, .m-avatar img, img.img-blur-reveal";
const imgBrainTrackers = new WeakMap();
const trackPendingImg = (img) => {
  if (!img || img.tagName !== "IMG" || !img.matches(REVEAL_IMG_SELECTOR) || img.complete || imgBrainTrackers.has(img)) return;
  imgBrainTrackers.set(img, CoreBrain.track("occipital"));
};
const markImgLoaded = (img, isErr = false) => {
  if (img && img.tagName === "IMG" && img.matches(REVEAL_IMG_SELECTOR)) {
    img.classList.add("is-loaded");
    const stop = imgBrainTrackers.get(img);
    if (stop) {
      imgBrainTrackers.delete(img);
      stop(isErr ? "error" : "done");
    }
  }
};
document.addEventListener("load", (ev) => markImgLoaded(ev.target, false), true);
document.addEventListener("error", (ev) => markImgLoaded(ev.target, true), true);
if (typeof MutationObserver === "function") {
  const imgObs = new MutationObserver((muts) => {
    for (const mut of muts) {
      for (const node of mut.addedNodes) {
        if (!(node instanceof Element)) continue;
        if (node.tagName === "IMG") {
          if (node.complete) markImgLoaded(node);
          else trackPendingImg(node);
        } else if (node.querySelectorAll) {
          node.querySelectorAll(REVEAL_IMG_SELECTOR).forEach((img) => {
            if (img.complete) markImgLoaded(img);
            else trackPendingImg(img);
          });
        }
      }
    }
  });
  imgObs.observe(document.documentElement, { childList: true, subtree: true });
}

let pendingNavHref = null;
function onUrlNavigated() {
  const href = location.pathname + location.search + location.hash;
  if (href === pendingNavHref) return;
  pendingNavHref = href;
  queueMicrotask(() => {
    if (pendingNavHref === href) pendingNavHref = null;
  });
  if (state.user && !state.user.must_change_password && shellFor === state.user.code) renderRoute();
}
window.addEventListener("hashchange", onUrlNavigated);
window.addEventListener("popstate", onUrlNavigated);
initTheme();
initPwa();
CoreBrain.bindNetworkEvents();
boot();
