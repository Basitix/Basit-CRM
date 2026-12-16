import { api, setCsrf, esc, fmtDate, toast, showFieldErrors, ApiError, has, closeAllDrawers, drawer, setButtonLoading, withButtonLoading } from "./api.js";
import { renderAccounts } from "./accounts.js";
import { renderAudit } from "./admin.js";
import { renderSettings } from "./settings.js";
import { renderWorkspace, renderInventories, clearFieldCache } from "./workspace.js?v=unslop-3";
import { mountNotifications, stopNotifications } from "./work.js?v=flow-v3";
import { renderWhatsApp } from "./whatsapp.js?v=unslop-2";
import { renderDeveloper } from "./developer.js?v=unslop-1";
import { mountCost } from "./cost.js";
import { renderUpdatesAdmin } from "./updates.js";
import { mountCoreChat } from "./corechat.js?v=unslop-1";
import { t, translateText, applyDocumentLanguage } from "./i18n.js";
import { installSelectAutoUpgrade, closeFloatingMenus, renderBooleanPill, renderLinkPill, renderMultilinePills, renderDescriptionBox, safeHttpUrl } from "./ui.js";
import { initTheme } from "./theme.js";
import { initPwa, clearOfflineDataCaches, createInstallAppControl } from "./pwa.js";
import { createAppearanceControl, createLanguageControl } from "./components/AppearanceControl.js";
import {
  createPageHeader,
  createDrawer,
  createListRow,
  createIcon,
  iconMarkup,
  createUnreadBadge,
  createAvatar,
  createBottomSheet,
  createButton,
  createStatusPill,
  confirmSheet,
  createDataTable,
  createDataTableState,
} from "./components/index.js?v=unslop-1";

const root = document.getElementById("app");
const state = { user: null, appName: "CoreCRM" };
let shellFor = null;
let shellController = null;
let mobileHeader = null;
let mobileDrawer = null;
let activeRouteId = null;
let waSubTabWasAi = false;

function formatBrandName(name) {
  const s = String(name || "CoreCRM");
  if (/^CoreCRM$/i.test(s.trim())) return 'Core<span class="brand-accent">CRM</span>';
  return esc(s);
}

function routeLabel(id) { return t(id); }

const HOME_ROUTE = { id: "home", labelKey: "home", render: renderHome };
const ROUTES = [
  { id: "dashboard", labelKey: "dashboard", render: renderDashboard },
  { id: "workspace", labelKey: "hq_inventory", render: renderWorkspace },
  { id: "inventories", labelKey: "inventories", render: renderInventories },
  { id: "whatsapp", labelKey: "whatsapp", show: (u) => has(u, "whatsapp.view_assigned"), render: renderWhatsApp },
  { id: "accounts", labelKey: "accounts", owner: true, render: renderAccounts },
  { id: "audit", labelKey: "audit_log", owner: true, render: renderAudit },
  { id: "settings", labelKey: "settings", owner: true, render: renderSettings },
];
// The developer account sees one page: Settings (application name, license, announcements, accounts, WhatsApp setup, AI limits).
const DEV_ROUTES = [{ id: "settings", labelKey: "settings", render: renderDeveloper }, { id: "updates", labelKey: "updates", render: renderUpdatesAdmin }];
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
    state.appName = name; document.title = name;
    const b = document.querySelector(".brand b"); if (b) b.innerHTML = formatBrandName(name);
    const c = document.querySelector(".crumb"); if (c) c.textContent = name;
  },
  fail(e) {
    // the old security token belongs to the dead session, so fetch a fresh one before showing the sign-in form
    if (e instanceof ApiError && e.code === "auth_required") { clearOfflineDataCaches().catch(() => {}); state.user = null; boot("Your session ended. Sign in again."); return true; }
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
  let me;
  try {
    me = await api("/auth/me");
  } catch (e) {
    const lang = applyUiLanguage("en");
    root.innerHTML = `<div class="center"><div class="card login"><h2>${t("cannot_reach_server", lang)}</h2><p class="muted">${esc(e.message)}</p><button class="btn primary" id="retry">${t("retry", lang)}</button></div></div>`;
    document.getElementById("retry").onclick = () => boot();
    return;
  }
  if (state.user?.code !== me.user?.code) {
    clearFieldCache();
    if (state.user?.code || !me.user) await clearOfflineDataCaches();
  }
  setCsrf(me.csrf); state.user = me.user; applyUiLanguage(me.user?.language || "en"); ctx.setAppName(me.app_name);
  render(message);
}

function render(message) {
  shellController?.abort();
  shellController = null;
  mobileDrawer?.destroy();
  mobileDrawer = null;
  mobileHeader = null;
  activeRouteId = null;
  stopNotifications(); shellFor = null; closeAllDrawers();
  if (!state.user) return renderLogin(message);
  if (state.user.must_change_password) return renderPasswordChange();
  applyUiLanguage(state.user?.language || "en");
  renderShell();
}

function renderLogin(message) {
  const lang = applyUiLanguage(state.user?.language || "en");
  root.innerHTML = `<div class="center"><div class="card login">
    <div class="brand login-brand"><img class="login-logo" src="/static/img/logo-mark.png?v=corecrm" alt="${esc(state.appName)}"><div><b>${formatBrandName(state.appName)}</b><span>${t("by", lang)}</span></div></div>
    ${message ? `<div class="notice">${esc(message)}</div>` : ""}
    <form id="login" novalidate>
      <div class="field field-float"><input id="u" name="username" autocomplete="username" placeholder=" " required autofocus><label for="u">${t("username", lang)}</label></div>
      <div class="field field-float"><input id="p" name="password" type="password" autocomplete="current-password" placeholder=" " required><label for="p">${t("password", lang)}</label></div>
      <button class="btn primary block">${t("sign_in", lang)}</button>
    </form>
    <p class="muted small support">${t("support", lang)}: <bdi>01020889951</bdi></p></div></div>`;
  const form = document.getElementById("login");
  form.onsubmit = async (ev) => {
    ev.preventDefault();
    const btn = form.querySelector("button");
    setButtonLoading(btn, true);
    try {
      const res = await api("/auth/login", { method: "POST", body: { username: form.username.value, password: form.password.value } });
      await clearOfflineDataCaches();
      clearFieldCache();
      setCsrf(res.csrf); state.user = res.user;
      if (res.user?.role !== "developer") {
        location.hash = "#home";
      }
      render();
    } catch (e) { showFieldErrors(form, e); setButtonLoading(btn, false); form.password.value = ""; form.password.focus(); }
  };
}

function renderPasswordChange() {
  const lang = applyUiLanguage(state.user?.language || "en");
  root.innerHTML = `<div class="center"><div class="card login">
    <div class="brand"><b>${t("set_owner_password", lang)}</b><span>${esc(state.appName)}</span></div>
    <div class="notice">${t("password_notice", lang)}</div>
    <form id="pw" novalidate>
      <div class="field field-float"><input id="c" name="current_password" type="password" autocomplete="current-password" placeholder=" " required><label for="c">${t("current_password", lang)}</label></div>
      <div class="field field-float"><input id="n" name="new_password" type="password" autocomplete="new-password" placeholder=" " required><label for="n">${t("new_password", lang)}</label></div>
      <div class="field field-float"><input id="m" name="confirm" type="password" autocomplete="new-password" placeholder=" " required><label for="m">${t("repeat_new_password", lang)}</label></div>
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
        if (res.user?.role !== "developer") {
          location.hash = "#home";
        }
        render(); toast("Password updated.");
      } catch (e) { if (!(e instanceof ApiError && e.fields && Object.keys(e.fields).length) && ctx.fail(e)) return; showFieldErrors(form, e); }
    });
  };
}

async function signOut() {
  stopNotifications();
  try { await api("/auth/logout", { method: "POST" }); } catch { /* session may already be gone */ }
  await clearOfflineDataCaches();
  clearFieldCache();
  state.user = null; location.hash = ""; boot();
}

function currentRoute() {
  const [id, ...rest] = location.hash.slice(1).split("/");
  if (!id && state.user?.role !== "developer") {
    return { route: HOME_ROUTE, param: "" };
  }
  if (id === "home") return { route: HOME_ROUTE, param: rest.join("/") };
  const list = routes();
  const route = list.find((r) => r.id === id && allowed(r))
    || (state.user?.role !== "developer" ? HOME_ROUTE : list[0]);
  return { route, param: rest.join("/") };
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
    <aside class="side"><div class="side-head"><a class="brand" href="#home" title="${t("home", lang)}"><div class="mark" aria-hidden="true"><img src="/static/img/logo-mark.png?v=corecrm" alt=""></div><div class="brand-text"><b>${formatBrandName(state.appName)}</b><span>${t("by", lang)}</span></div></a>
      <button class="btn nav-toggle" id="nav-toggle" aria-expanded="false" aria-controls="main-nav">${t("menu", lang)}</button></div>
      <nav class="nav" id="main-nav" aria-label="${t("main", lang)}">${navHtml()}</nav>
      <div class="foot"><a href="tel:01020889951">${icon("phone")}<span>${t("support", lang)} <bdi>01020889951</bdi></span></a></div></aside>
    <div class="main"><header class="top"><h1 id="title"></h1>
      <div class="who">${dev ? "" : `<div class="notif-wrap" id="notif-wrap">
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
        <span class="me"><span class="me-av" aria-hidden="true">${esc(initials(state.user.display_name))}</span><span>${esc(state.user.display_name)} <bdi class="code muted">${esc(state.user.code)}</bdi></span></span>
        <label class="field-inline" for="language-select"><span class="muted small">${t("language", lang)}</span><select id="language-select" aria-label="${t("language_selector", lang)}"><option value="en" ${state.user.language === "en" ? "selected" : ""}>${t("english", lang)}</option><option value="ar" ${state.user.language === "ar" ? "selected" : ""}>${t("arabic", lang)}</option></select></label>
        <button class="btn" id="out">${t("sign_out", lang)}</button></div></header>
      <main class="content" id="view"></main></div></div>`;
  document.getElementById("out").onclick = signOut;
  const shell = document.querySelector(".shell");
  const mainEl = shell.querySelector(".main");
  const topEl = mainEl.querySelector(".top");
  mobileHeader = createPageHeader({
    variant: "main",
    title: state.appName,
    menuButtonId: "m-hamburger",
    onMenuClick: () => openMobileDrawer(),
  });
  mainEl.insertBefore(mobileHeader.el, topEl);

  let latestActivityUnread = 0;

  const PERMISSION_CATALOG = [
    { key: "inventory.manage_entries", label: "Add properties from the HQ Inventory to inventories", group: "Inventories" },
    { key: "property.view_published", label: "View properties published to them", group: "Properties" },
    { key: "property.edit_permitted", label: "Edit central details the owner allows", group: "Properties" },
    { key: "task.create", label: "Create tasks", group: "Tasks" },
    { key: "task.manage_own", label: "Update and complete own tasks", group: "Tasks" },
    { key: "whatsapp.view_assigned", label: "View assigned WhatsApp conversations", group: "WhatsApp" },
    { key: "whatsapp.send", label: "Send WhatsApp messages", group: "WhatsApp" },
    { key: "ai.review_suggestions", label: "Approve or dismiss AI-suggested replies", group: "AI" },
    { key: "ai.set_mode", label: "Choose Automatic or Approval-only AI replies for own conversations", group: "AI" },
    { key: "property.add_hq", label: "Add properties to the HQ Inventory and choose who sees them", group: "Special" },
    { key: "property.view_private", label: "View private property fields", group: "Special" },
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
    const img = document.createElement("img");
    img.src = "/static/img/logo-mark.png?v=corecrm";
    img.alt = "";
    const b = document.createElement("b");
    b.textContent = state.appName || "CoreCRM";
    brand.append(img, b);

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
  const languageSelect = document.getElementById("language-select");
  languageSelect?.addEventListener("change", async (event) => {
    const language = event.target.value;
    try {
      const res = await api("/auth/language", { method: "PATCH", body: { language } });
      state.user = { ...state.user, ...res.user };
      applyUiLanguage(state.user.language || "en");
      render();
    } catch (e) {
      if (!ctx.fail(e)) toast(e.message || "Could not change language.");
      event.target.value = state.user.language || "en";
    }
  });
  if (!dev) {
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
  shellFor = state.user.code;
  installSelectAutoUpgrade();
  mountCoreChat();
  renderRoute();
}

function renderRoute() {
  closeFloatingMenus();
  closeAllDrawers();
  mobileDrawer?.close({ immediate: true });
  const { route, param } = currentRoute();
  const prevRouteId = activeRouteId;
  activeRouteId = route.id;
  if ((!location.hash || location.hash === "#") && route.id === "home") {
    history.replaceState(null, "", "#home");
  }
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
    window.dispatchEvent(new CustomEvent("mm:wa-subroute", { detail: { param: cleanWaParam } }));
    return;
  }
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
  dashboard: {
    desc: "Unread queue, recent edits, and line monitoring",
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
  const priorityOrder = ["workspace", "inventories", "whatsapp", "dashboard", "accounts", "audit", "settings", "updates"];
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
        <div class="greeting-avatar" title="${esc(state.appName || "CoreCRM")}">
          <img class="greeting-avatar-logo" src="/static/img/logo-mark.png?v=corecrm" alt="${esc(state.appName || "CoreCRM")}">
        </div>
        <div class="greeting-bubble">
          <h2>${esc(state.appName || "CoreCRM")} · <bdi>${esc(displayName)}</bdi></h2>
          <p class="muted small">${[dateLabel ? `<bdi>${esc(dateLabel)}</bdi>` : "", userCode].filter(Boolean).join(" · ")}</p>
        </div>
      </div>
    </header>
    ${state.user?.role !== "developer" ? buildMetricCards(overview, ownerData) : ""}
    ${buildQuickShortcutsSection(overview)}
  </div>`;
}

const ACTION_LABELS = { "account.create": "Account created", "account.update": "Account updated", "account.disable": "Account disabled",
  "account.enable": "Account re-enabled", "account.delete": "Account deleted", "account.password_reset": "Password reset",
  "auth.login": "Signed in", "auth.logout": "Signed out", "auth.owner_password_changed": "Owner password changed",
  "settings.update": "Settings changed", "dev.announcement": "Developer announcement", "system.owner_created": "Owner account created", "property.create": "Property created",
  "property.publish": "Property published", "property.unpublish": "Property unpublished", "property.update": "Property updated",
  "property.delete": "Property deleted", "inventory.create": "Inventory created", "inventory.update": "Inventory updated",
  "inventory.delete": "Inventory deleted", "announcement.create": "Announcement sent", "whatsapp.send": "WhatsApp message sent", "ai.decision": "AI decision" };

async function renderDashboard(el) {
  const requests = [api("/dashboard")];
  if (state.user.role === "owner") requests.push(api("/dashboard/whatsapp-monitoring"));
  const resultsPromise = Promise.allSettled(requests);
  const d = await requests[0];
  const o = d.overview;
  const waProvider = d.owner?.whatsapp_provider || o?.whatsapp_provider || "official";
  const showCost = Boolean(d.owner && waProvider !== "evolution");
  let html = `<div class="dashboard">
    ${d.owner ? (showCost ? '<div id="cost"></div>' : '') :
      `<section class="card my-day"><div class="page-head"><h2>My day</h2></div>
        <div class="my-day-stats"><a href="#whatsapp"><span>Unread chats</span><b>${o.unread_conversations ?? 0}</b></a></div></section>`}
    <div class="card"><h2>Recently updated properties</h2>${o.recent_properties.length ? `<ul class="list">${o.recent_properties.map((p) =>
      `<li class="stack"><span><a dir="auto" href="#workspace/${esc(p.code)}">${esc(p.title)}</a><br>${p.updated_by
        ? `<button class="linkish small" data-changes="${esc(p.code)}" data-title="${esc(p.title)}">What changed</button>`
        : '<span class="muted small">No field changes recorded</span>'}</span>
        <span class="muted small right">${esc(fmtDate(p.updated_by ? p.updated_by.created_at : p.updated_at))}${p.updated_by ? `<br>by <bdi>${esc(p.updated_by.actor_name)}</bdi> <bdi class="code">${esc(p.updated_by.actor_code)}</bdi>` : ""}</span></li>`).join("")}</ul>` : '<div class="empty">Nothing yet.</div>'}</div>
    ${o.recent_chats?.length ? `<div class="card"><h2>Recent WhatsApp activity</h2><ul class="list">${o.recent_chats.map((c) =>
      `<li><a href="#whatsapp/${c.id}" dir="auto"><bdi>${esc(c.contact.label || c.contact.name || (/^\d+$/.test(c.contact.phone) ? "+" + c.contact.phone : c.contact.phone))}</bdi></a><span dir="auto" class="muted small wa-preview">${esc(c.last_message?.body?.slice(0, 90) || "")}</span></li>`).join("")}</ul></div>` : ""}`;
  if (d.owner) {
    html += `<div class="card"><div class="page-head"><h2>Recent administrative activity</h2><a href="#audit">Open audit log</a></div>
      ${d.owner.recent_activity.length ? `<ul class="list">${d.owner.recent_activity.map((r) =>
        `<li><span>${esc(ACTION_LABELS[r.action] || r.action)} ${r.target_id ? `<bdi class="code muted">${esc(r.target_id)}</bdi>` : ""}</span><span class="muted small">${esc(fmtDate(r.created_at))}</span></li>`).join("")}</ul>`
        : '<div class="empty">No activity yet.</div>'}</div>
      <div id="wa-monitor-host"><section class="card"><h2>WhatsApp account monitoring</h2><p class="muted">Loading activity…</p></section></div>`;
  }
  el.innerHTML = html + "</div>";
  el.querySelectorAll("[data-changes]").forEach((b) => (b.onclick = () => openChanges(b.dataset.changes, b.dataset.title)));
  if (d.owner) {
    if (showCost) mountCost(el.querySelector("#cost"));
    const monitoringHost = el.querySelector("#wa-monitor-host");
    resultsPromise.then((results) => {
      if (!monitoringHost || !el.contains(monitoringHost)) return;
      const monitoring = results[1];
      if (monitoring?.status === "fulfilled") mountWhatsAppMonitoring(monitoringHost, monitoring.value);
      else mountWhatsAppMonitoring(monitoringHost, null, monitoring?.reason?.message || "Unexpected monitoring response.");
    });
  }
}

function renderWhatsAppMonitoring(data, error) {
  if (error) return `<section class="card"><h2>WhatsApp account monitoring</h2><p class="notice">Monitoring data could not be loaded: ${esc(error)}</p><button class="btn" data-wa-retry>Retry</button></section>`;
  const cairoToday = () => new Intl.DateTimeFormat("en-CA", {
    timeZone: "Africa/Cairo", year: "numeric", month: "2-digit", day: "2-digit",
  }).format(new Date());
  const accounts = [...(data?.accounts || [])].sort((a, b) => {
    const disconnectedA = a?.connection === "disconnected", disconnectedB = b?.connection === "disconnected";
    if (disconnectedA !== disconnectedB) return disconnectedA ? -1 : 1;
    const unreadDiff = (Number(b?.unread_chats) || 0) - (Number(a?.unread_chats) || 0);
    return unreadDiff || (Number(b?.response_latency_seconds ?? b?.response_speed_seconds) || 0)
      - (Number(a?.response_latency_seconds ?? a?.response_speed_seconds) || 0);
  });
  const duration = (seconds) => {
    if (seconds == null) return "Not enough reply data";
    const rounded = Math.round(seconds);
    if (rounded < 60) return `${rounded}s`;
    const minutes = Math.round(rounded / 60);
    return minutes < 60 ? `${minutes} min` : `${Math.floor(minutes / 60)}h ${minutes % 60}m`;
  };
  const period = data?.period || "month";
  const cards = accounts.length ? accounts.map((account) => {
    try {
      if (!account?.account?.name || !Array.isArray(account.activity)) {
        throw new Error("Missing required monitoring fields");
      }
      const activity = account.activity.map((bucket) => ({
        ...bucket,
        incoming: Math.max(0, Number(bucket.incoming) || 0),
        replies: Math.max(0, Number(bucket.replies) || 0),
      }));
      const max = Math.max(1, ...activity.flatMap((bucket) => [bucket.incoming, bucket.replies]));
      const needsScroll = activity.length > 12;
      const chartWidth = needsScroll ? activity.length * 48 : Math.max(600, activity.length * 52);
      const groupWidth = chartWidth / Math.max(1, activity.length);
      const barWidth = Math.min(20, Math.max(4, groupWidth * 0.24));
      const hasActivity = activity.some((bucket) => bucket.incoming || bucket.replies);
      const chartTitle = account.activity_bucket === "hour" ? "hour"
        : account.activity_bucket === "day" ? "day" : "month";
      const chart = activity.map((bucket, index) => {
        const x = index * groupWidth + groupWidth / 2;
        const incomingHeight = bucket.incoming ? Math.max(2, Math.round(bucket.incoming / max * 108)) : 0;
        const replyHeight = bucket.replies ? Math.max(2, Math.round(bucket.replies / max * 108)) : 0;
        const inboundPeak = account.peak_buckets?.incoming?.includes(bucket.key);
        const replyPeak = account.peak_buckets?.replies?.includes(bucket.key);
        const incomingX = x - barWidth - 1, replyX = x + 1;
        const label = `${bucket.label}: ${bucket.incoming} incoming messages, ${bucket.replies} agent responses${inboundPeak ? ", peak incoming period" : ""}${replyPeak ? ", peak response period" : ""}.`;
        return `<g class="wa-period-bucket${inboundPeak || replyPeak ? " peak" : ""}" data-bucket-index="${index}" tabindex="-1" role="button" aria-label="${esc(label)}">
          <rect class="wa-period-hit" x="${index * groupWidth}" y="0" width="${groupWidth}" height="164" rx="4"/>
          <rect class="wa-bar incoming${inboundPeak ? " peak-bar" : ""}" x="${incomingX}" y="${116 - incomingHeight}" width="${barWidth}" height="${incomingHeight}" rx="3"/>
          <rect class="wa-bar reply${replyPeak ? " peak-bar" : ""}" x="${replyX}" y="${116 - replyHeight}" width="${barWidth}" height="${replyHeight}" rx="3"/>
          <text class="wa-period-label" x="${x}" y="140" text-anchor="middle">${esc(bucket.label)}</text>
        </g>`;
      }).join("");
      const initials = account.account.name.trim().split(/\s+/).slice(0, 2).map((part) => part[0]).join("").toUpperCase();
      return `<article class="wa-account-card">
        <header class="wa-account-head"><div class="wa-avatar" aria-hidden="true">${esc(initials)}</div><div class="wa-account-identity">
          <h3 dir="auto">${esc(account.account.name)}</h3><span class="muted small">Account ID ${esc(account.account.id)}</span></div>
          <span class="badge with-dot ${account.connection === "connected" ? "active" : "disconnected"}">${account.connection === "connected" ? "Verified" : "Setup needed"}</span>
          <span class="badge ${account.account.status === "active" ? "active" : "disabled"}">${esc(account.account.status || "unknown")}</span>
        </header>
        <div class="wa-account-stats">
          <div class="wa-stat"><span>Unread chats</span><b>${Number(account.unread_chats) || 0}</b></div>
          <div class="wa-stat"><span>Responses per day</span><b>${((Number(account.response_count) || 0) / Math.max(1, Number(data?.period_days) || 1)).toFixed(1)}</b><small>${Number(account.unread_chats) || 0} unread chats · ${Number(account.response_count) || 0} replies in period</small></div>
          <div class="wa-stat"><span>Response latency</span><b>${esc(duration(account.response_latency_seconds ?? account.response_speed_seconds))}</b><small>Average elapsed time across ${Number(account.response_latency_samples ?? account.response_speed_samples) || 0} measured message/reply pairs</small></div>
          <div class="wa-stat"><span>Incoming per day</span><b>${Number(account.average_daily_incoming) || 0}</b><small>${Number(account.daily_received) || 0} in selected period</small></div>
          <div class="wa-stat"><span>Last activity</span><b>${account.last_activity ? esc(fmtDate(account.last_activity)) : "No activity"}</b></div>
          <div class="wa-stat"><span>Last webhook received</span><b>${account.last_webhook_at ? esc(fmtDate(account.last_webhook_at)) : "Never"}</b></div>
        </div>
        <section class="wa-activity"><div class="wa-activity-title"><div><h4>Activity by ${chartTitle}</h4>
            <p class="wa-peak-summary">${esc(account.peak_summary || "No standout peak")}</p></div>
          <span class="wa-chart-legend"><span><i class="incoming"></i> Incoming</span><span><i class="reply"></i> Responses</span></span></div>
          ${hasActivity ? `<div class="wa-chart-scroll${needsScroll ? " is-scrollable" : ""}"><svg class="wa-period-chart" viewBox="0 0 ${chartWidth} 164" role="group" aria-label="${period === "day" ? "Hourly" : "Period"} incoming messages and responses, Africa/Cairo time" data-chart>${chart}</svg></div>`
            : '<div class="empty">No activity in this period.</div>'}
          <div class="wa-hour-detail muted small" aria-live="polite">Click a bar group to keep its details selected.</div>
        </section>
      </article>`;
    } catch (error) {
      console.error("Could not render WhatsApp monitoring account", account?.account?.id || "unknown", error);
      return '<div class="notice">Could not render this agent.</div>';
    }
  }).join("") : '<div class="empty">No agent accounts are available to monitor.</div>';
  return `<section class="wa-monitoring"><div class="wa-monitoring-head"><div><h2>WhatsApp account monitoring</h2>
    <p class="muted small">Times are shown in Egypt local time. Response latency is the average elapsed time from an incoming message to the agent's reply, including nights and weekends. A peak incoming hour is the busiest incoming-message hour, highlighted only when clearly busier than the next hour.</p></div>
    <div class="wa-period-controls"><label>Activity range<select data-wa-period aria-label="Activity period">
      ${[["day", "Day"], ["month", "Month"], ["6months", "6 months"], ["year", "Year"]].map(([value, label]) =>
        `<option value="${value}"${period === value ? " selected" : ""}>${label}</option>`).join("")}</select></label>
    </div></div><div class="wa-account-grid">${cards}</div></section>`;
}

function mountWhatsAppMonitoring(host, data, error) {
  host.innerHTML = renderWhatsAppMonitoring(data, error);
  const periodSelect = host.querySelector("[data-wa-period]");
  if (!periodSelect) {
    const retry = host.querySelector("[data-wa-retry]");
    if (retry) retry.onclick = async () => {
      try { mountWhatsAppMonitoring(host, await api("/dashboard/whatsapp-monitoring")); }
      catch (e) { mountWhatsAppMonitoring(host, null, e.message); }
    };
    return;
  }
  let latestRequest = 0;
  const loadPeriod = async () => {
    const requestId = ++latestRequest;
    periodSelect.disabled = true;
    try {
      const params = new URLSearchParams({ period: periodSelect.value });
      const next = await api(`/dashboard/whatsapp-monitoring?${params}`);
      if (requestId === latestRequest) mountWhatsAppMonitoring(host, next);
    } catch (e) {
      if (requestId === latestRequest) mountWhatsAppMonitoring(host, null, e.message);
    }
  };
  periodSelect.onchange = loadPeriod;
  host.querySelectorAll("[data-chart]").forEach((chart) => {
    if (chart.parentElement.classList.contains("is-scrollable")) {
      chart.style.width = `${chart.viewBox.baseVal.width}px`;
    }
    const groups = [...chart.querySelectorAll(".wa-period-bucket")];
    if (!groups.length) return;
    groups[0].setAttribute("tabindex", "0");
    const detail = chart.closest(".wa-activity").querySelector(".wa-hour-detail");
    let selected = null;
    const show = (bucketNode) => { detail.textContent = bucketNode.getAttribute("aria-label"); };
    const select = (bucketNode) => {
      selected?.classList.remove("selected");
      selected = bucketNode;
      selected.classList.add("selected");
      detail.textContent = `Selected — ${selected.getAttribute("aria-label")}`;
    };
    groups.forEach((bucketNode, index) => {
      bucketNode.addEventListener("click", () => select(bucketNode));
      bucketNode.addEventListener("mouseenter", () => show(bucketNode));
      bucketNode.addEventListener("mouseleave", () => selected
        ? (detail.textContent = `Selected — ${selected.getAttribute("aria-label")}`)
        : (detail.textContent = "Click a bar group to keep its details selected."));
      bucketNode.addEventListener("focus", () => show(bucketNode));
      bucketNode.addEventListener("keydown", (event) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          select(bucketNode);
          return;
        }
        const nextIndex = event.key === "ArrowRight" ? (index + 1) % groups.length
          : event.key === "ArrowLeft" ? (index - 1 + groups.length) % groups.length : -1;
        if (nextIndex >= 0) {
          event.preventDefault();
          groups[index].setAttribute("tabindex", "-1");
          groups[nextIndex].setAttribute("tabindex", "0");
          groups[nextIndex].focus();
        }
      });
    });
  });
}

// What an update actually changed: who edited, when, previous and new value (recorded when the edit was saved).
async function openChanges(code, title) {
  const d = drawer({ title: `${esc(title)} <span class="code muted">${esc(code)}</span>`, wide: true, body: '<div class="empty">Loading…</div>' });
  try {
    const { items } = await api(`/properties/${encodeURIComponent(code)}/changes`);
    const val = (v) => {
      if (v === null || v === undefined || v === "") return "—";
      if (typeof v === "boolean") return { html: renderBooleanPill(v), text: v ? "Yes" : "No" };
      if (Array.isArray(v)) {
        const clean = v.map((x) => String(x ?? "").trim()).filter(Boolean);
        return clean.length ? { html: renderMultilinePills(clean), text: clean.join(", ") } : "—";
      }
      if (typeof v === "number") return v.toLocaleString();
      const s = String(v);
      if (safeHttpUrl(s)) return { html: renderLinkPill(s, { copyable: true }), text: s };
      if (s.includes("\n") && s.split(/\r?\n/).filter((l) => l.trim()).length > 1) {
        return { html: renderMultilinePills(s), text: s };
      }
      if (s.length > 140) return { html: renderDescriptionBox(s, { threshold: 140, lines: 3 }), text: s };
      return s;
    };
    if (!items.length) {
      d.body.innerHTML = '<div class="empty">No field changes have been recorded for this property yet. Edits made before change tracking was added are not available.</div>';
      return;
    }
    d.body.replaceChildren();
    const diffCols = [
      { key: "label", label: "Field", priority: 1, primary: true },
      { key: "from", label: "Previous value", priority: 3, render: (r) => val(r.from) },
      { key: "to", label: "New value", priority: 2, render: (r) => val(r.to) },
    ];
    items.forEach((c) => {
      const h = document.createElement("h3");
      h.className = "section-title";
      h.innerHTML = `${esc(c.actor_name)} <span class="code muted">${esc(c.actor_code)}</span> <span class="muted small">&middot; ${esc(fmtDate(c.created_at))}</span>`;
      const host = document.createElement("div");
      const st = createDataTableState({ columns: diffCols, rowKey: (r) => r.label, staticRows: c.changes || [], pageSize: 100 });
      const dt = createDataTable({ state: st, columns: diffCols, rowKey: (r) => r.label, ariaLabel: "Field changes", searchable: false, columnToggle: false, paginationMode: "none", embedded: true });
      host.appendChild(dt.el);
      d.body.append(h, host);
    });
  } catch (e) { d.body.innerHTML = `<div class="empty">${esc(e.message)}</div>`; }
}

// Progressive image reveal (cached images resolve immediately without flicker).
const REVEAL_IMG_SELECTOR = ".prop-media-thumb img, .gallery img, .cf-image-preview, .mm-link-image, .mm-fb-thumb, .mm-property-detail img, .m-avatar img, img.img-blur-reveal";
const markImgLoaded = (img) => {
  if (img && img.tagName === "IMG" && img.matches(REVEAL_IMG_SELECTOR)) {
    img.classList.add("is-loaded");
  }
};
document.addEventListener("load", (ev) => markImgLoaded(ev.target), true);
document.addEventListener("error", (ev) => markImgLoaded(ev.target), true);
if (typeof MutationObserver === "function") {
  const imgObs = new MutationObserver((muts) => {
    for (const mut of muts) {
      for (const node of mut.addedNodes) {
        if (!(node instanceof Element)) continue;
        if (node.tagName === "IMG" && node.complete) markImgLoaded(node);
        else if (node.querySelectorAll) {
          node.querySelectorAll(REVEAL_IMG_SELECTOR).forEach((img) => {
            if (img.complete) markImgLoaded(img);
          });
        }
      }
    }
  });
  imgObs.observe(document.documentElement, { childList: true, subtree: true });
}

window.addEventListener("hashchange", () => { if (state.user && !state.user.must_change_password && shellFor === state.user.code) renderRoute(); });
initTheme();
initPwa();
boot();
