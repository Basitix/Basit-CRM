/**
 * Pure hash-routing & role-based landing helpers for CoreCRM.
 */

export function defaultLandingHash(user, hasFn = () => false) {
  if (!user) return "#home";
  const canAgents = Boolean(hasFn?.(user, "agents.view"));
  if (user.role === "owner") return canAgents ? "#agents" : "#home";
  if (user.role === "developer") return canAgents ? "#agents" : "#settings";
  if (hasFn?.(user, "whatsapp.view_assigned")) return "#whatsapp";
  return "#home";
}

function findAllowed(list, id, user) {
  if (!id || !Array.isArray(list)) return null;
  return list.find((r) => r.id === id && (!r.owner || user?.role === "owner") && (!r.show || r.show(user))) || null;
}

export function resolveHashRoute(rawHash, user, { routes = [], devRoutes = [], homeRoute = null, hasFn = () => false } = {}) {
  const cleaned = String(rawHash || "").replace(/^#/, "");
  const qIdx = cleaned.indexOf("?");
  const pathPart = qIdx === -1 ? cleaned : cleaned.slice(0, qIdx);
  const queryPart = qIdx === -1 ? "" : cleaned.slice(qIdx);
  const [id, ...rest] = pathPart.split("/");

  const list = user?.role === "developer" ? devRoutes : routes;
  const landingId = defaultLandingHash(user, hasFn).replace(/^#/, "");
  const fallbackRoute = (landingId === homeRoute?.id ? homeRoute : findAllowed(list, landingId, user))
    || (user?.role === "developer" ? (list.find((r) => (!r.owner || user?.role === "owner") && (!r.show || r.show(user))) || list[0]) : homeRoute);

  if (!id) {
    const fbId = fallbackRoute?.id || "home";
    const keepQuery = fbId === "agents" ? queryPart : "";
    return {
      route: fallbackRoute,
      param: keepQuery,
      redirectHash: `#${fbId}${keepQuery}`,
    };
  }

  if (id === "home" && homeRoute) {
    return {
      route: homeRoute,
      param: rest.join("/") + queryPart,
      redirectHash: null,
    };
  }

  if (id === "dashboard") {
    const agentsRoute = hasFn?.(user, "agents.view") ? findAllowed(list, "agents", user) : null;
    if (agentsRoute) {
      return {
        route: agentsRoute,
        param: queryPart,
        redirectHash: `#agents${queryPart}`,
      };
    }
    const waRoute = findAllowed(list, "whatsapp", user);
    const target = waRoute || fallbackRoute;
    const tid = target?.id || "home";
    return {
      route: target,
      param: "",
      redirectHash: `#${tid}`,
    };
  }

  const matched = findAllowed(list, id, user);
  if (matched) {
    return {
      route: matched,
      param: rest.join("/") + queryPart,
      redirectHash: null,
    };
  }

  const fbId = fallbackRoute?.id || "home";
  return {
    route: fallbackRoute,
    param: "",
    redirectHash: `#${fbId}`,
  };
}

export const MAX_INLINE_FILTERS = 5;

export function partitionFilterControls(controls = [], maxInline = 4) {
  const list = Array.isArray(controls) ? controls : [];
  const cap = Math.max(1, Math.min(MAX_INLINE_FILTERS, Number(maxInline) || 4));
  const flagged = list.filter((c) => c && c.primary === true);
  if (flagged.length > 0) {
    const primary = flagged.slice(0, cap);
    const primarySet = new Set(primary);
    const secondary = list.filter((c) => c && !primarySet.has(c));
    return { primary, secondary };
  }
  return {
    primary: list.slice(0, cap),
    secondary: list.slice(cap),
  };
}

export function parseRouteParam(rawParam = "") {
  const raw = String(rawParam || "");
  const qIdx = raw.indexOf("?");
  const pathPart = qIdx === -1 ? raw : raw.slice(0, qIdx);
  const queryString = qIdx === -1 ? "" : raw.slice(qIdx + 1);
  return {
    pathPart,
    queryString,
    params: new URLSearchParams(queryString),
  };
}

const ROUTE_QUERY_STORAGE_PREFIX = "mm.route_query.v1:";
const ROUTES_WITHOUT_FILTER_SUBPATH = new Set(["workspace", "accounts", "audit", "whatsapp", "clients"]);
const memoryRouteQueries = new Map();

function readLocalStorageItem(key) {
  try {
    if (typeof localStorage !== "undefined" && typeof localStorage.getItem === "function") {
      return localStorage.getItem(key);
    }
  } catch { /* ignore storage restrictions */ }
  return null;
}

function writeLocalStorageItem(key, value) {
  try {
    if (typeof localStorage !== "undefined") {
      if (value) localStorage.setItem?.(key, value);
      else localStorage.removeItem?.(key);
    }
  } catch { /* ignore storage restrictions */ }
}

function serializeRouteParams(params = null) {
  const sp = new URLSearchParams();
  const seen = new Set();
  const addPair = (k, v) => {
    if (v === "" || v == null) return;
    const sv = String(v);
    const sig = `${k}\u0000${sv}`;
    if (seen.has(sig)) return;
    seen.add(sig);
    sp.append(k, sv);
  };
  if (typeof params === "string") {
    const raw = params.startsWith("?") ? params.slice(1) : params;
    for (const [k, v] of new URLSearchParams(raw).entries()) addPair(k, v);
  } else if (params instanceof URLSearchParams) {
    for (const [k, v] of params.entries()) addPair(k, v);
  } else if (params && typeof params === "object") {
    for (const [k, v] of Object.entries(params)) {
      if (Array.isArray(v)) v.forEach((item) => addPair(k, item));
      else addPair(k, v);
    }
  }
  return sp.toString();
}

export function resolveRouteMemoryKey(routeId = "", pathPart = "") {
  const cleanRoute = String(routeId || "").trim().replace(/^#/, "");
  if (!cleanRoute) return "";
  const cleanSub = String(pathPart || "").replace(/^\/+|\/+$/g, "");
  const subSegment = ROUTES_WITHOUT_FILTER_SUBPATH.has(cleanRoute)
    ? ""
    : (cleanSub.split("/")[0] || "");
  return `${ROUTE_QUERY_STORAGE_PREFIX}${cleanRoute}${subSegment ? `/${subSegment}` : ""}`;
}

export function saveRouteQueryMemory(routeId = "", pathPart = "", params = null) {
  const key = resolveRouteMemoryKey(routeId, pathPart);
  if (!key) return "";
  const qs = serializeRouteParams(params);
  if (qs) {
    memoryRouteQueries.set(key, qs);
    writeLocalStorageItem(key, qs);
  } else {
    memoryRouteQueries.delete(key);
    writeLocalStorageItem(key, "");
  }
  return qs;
}

export function readRouteQueryMemory(routeId = "", pathPart = "") {
  const key = resolveRouteMemoryKey(routeId, pathPart);
  if (!key) return "";
  const stored = readLocalStorageItem(key);
  if (stored != null) {
    if (stored) memoryRouteQueries.set(key, stored);
    else memoryRouteQueries.delete(key);
    return stored;
  }
  return memoryRouteQueries.get(key) || "";
}

export function clearRouteQueryMemory() {
  memoryRouteQueries.clear();
  try {
    if (typeof localStorage !== "undefined" && typeof localStorage.length === "number") {
      const toRemove = [];
      for (let i = 0; i < localStorage.length; i++) {
        const k = localStorage.key(i);
        if (k && k.startsWith(ROUTE_QUERY_STORAGE_PREFIX)) toRemove.push(k);
      }
      for (const k of toRemove) localStorage.removeItem(k);
    }
  } catch { /* ignore storage restrictions */ }
}

export function buildRouteHash(routeId, pathPart = "", params = null) {
  const cleanPath = String(pathPart || "").replace(/^\/+|\/+$/g, "");
  const qs = serializeRouteParams(params);
  return `#${routeId}${cleanPath ? "/" + cleanPath : ""}${qs ? "?" + qs : ""}`;
}

export function parseSortParam(sortStr = "") {
  const out = [];
  const seen = new Set();
  for (const raw of String(sortStr || "").split(",")) {
    const part = raw.trim();
    if (!part) continue;
    const [colRaw, dirRaw] = part.split(":");
    const col = String(colRaw || "").trim();
    const dir = String(dirRaw || "").trim().toLowerCase();
    if (!col || (dir !== "asc" && dir !== "desc") || seen.has(col)) continue;
    seen.add(col);
    out.push({ col, dir });
  }
  return out;
}

export function serializeSortParam(sorts = []) {
  return (Array.isArray(sorts) ? sorts : [])
    .filter((s) => s && s.col && (s.dir === "asc" || s.dir === "desc"))
    .map((s) => `${s.col}:${s.dir}`)
    .join(",");
}

export function readInitialRouteParams(rawParam = "", { routeId = "", pathPart: explicitPathPart = null } = {}) {
  const parsed = parseRouteParam(rawParam);
  const params = new URLSearchParams(parsed.queryString);
  let hasExplicitQuery = Boolean(parsed.queryString);

  const winHash = typeof window !== "undefined" ? String(window.location?.hash || "") : "";
  const hashRouteId = winHash.replace(/^#/, "").split(/[/?]/)[0] || "";
  const effectiveRouteId = String(routeId || hashRouteId || "").trim().replace(/^#/, "");
  const memoryPath = explicitPathPart !== null ? explicitPathPart : parsed.pathPart;

  if (typeof window !== "undefined" && window.location?.search) {
    const searchParams = new URLSearchParams(window.location.search);
    let mergedFromSearch = false;
    for (const [k, v] of searchParams.entries()) {
      if (v !== "" && !params.has(k)) {
        params.set(k, v);
      }
      if (v !== "") mergedFromSearch = true;
    }
    if (mergedFromSearch) {
      hasExplicitQuery = true;
      if (window.history?.replaceState) {
        const cleanHash = buildRouteHash(
          effectiveRouteId || "home",
          parsed.pathPart,
          params,
        );
        window.history.replaceState(null, "", window.location.pathname + cleanHash);
      }
    }
  }

  if (hasExplicitQuery) {
    if (effectiveRouteId) {
      saveRouteQueryMemory(effectiveRouteId, memoryPath, params);
    }
  } else if (effectiveRouteId) {
    const savedQs = readRouteQueryMemory(effectiveRouteId, memoryPath);
    if (savedQs) {
      for (const [k, v] of new URLSearchParams(savedQs).entries()) {
        if (v !== "") params.append(k, v);
      }
      if (typeof window !== "undefined" && window.history?.replaceState && (!hashRouteId || hashRouteId === effectiveRouteId)) {
        const restoredHash = buildRouteHash(effectiveRouteId, parsed.pathPart, params);
        const curUrl = window.location.pathname + window.location.search + window.location.hash;
        const nextUrl = window.location.pathname + restoredHash;
        if (curUrl !== nextUrl) {
          window.history.replaceState(null, "", nextUrl);
        }
      }
    }
  }

  return { pathPart: parsed.pathPart, params };
}

export function syncRouteUrl(routeId, pathPart = "", params = null, { replace = false, persist = true } = {}) {
  if (persist !== false) {
    saveRouteQueryMemory(routeId, pathPart, params);
  }
  const nextHash = buildRouteHash(routeId, pathPart, params);
  if (typeof window === "undefined" || !window.location || !window.history) return nextHash;
  const curUrl = window.location.pathname + window.location.search + window.location.hash;
  const nextUrl = window.location.pathname + nextHash;
  if (curUrl !== nextUrl) {
    window.history[replace ? "replaceState" : "pushState"](null, "", nextUrl);
  }
  return nextHash;
}

const WA_PENDING_DRAFT_KEY = "mm.wa.pending_draft.v1";

export function queueWhatsAppDraft(convId, text, extra = null) {
  const cleanText = String(text ?? "");
  const key = convId != null && String(convId).trim() !== "" ? String(convId) : "";
  if (!key) return;
  const propertyCode = extra && extra.propertyCode ? String(extra.propertyCode).trim() : "";
  const propertyMedia = extra && Array.isArray(extra.propertyMedia)
    ? extra.propertyMedia
      .filter((m) => m && m.id != null && (m.kind === "image" || m.kind === "video"))
      .map((m) => ({
        id: Number(m.id),
        kind: m.kind,
        filename: String(m.filename || ""),
        mime: String(m.mime || ""),
        size: Number(m.size || 0),
        url: String(m.url || `/api/properties/media/${m.id}`),
      }))
    : null;
  const payload = { convId: key, text: cleanText, propertyCode, propertyMedia, ts: Date.now() };
  try {
    sessionStorage.setItem(WA_PENDING_DRAFT_KEY, JSON.stringify(payload));
  } catch { /* ignore */ }
  try {
    globalThis.__mmPendingWaDraft = payload;
  } catch { /* ignore */ }
}

export function consumeWhatsAppDraftPayload(convId) {
  const targetKey = convId != null && String(convId).trim() !== "" ? String(convId) : "";
  if (!targetKey) return null;
  let payload = globalThis.__mmPendingWaDraft || null;
  if (!payload) {
    try {
      const raw = sessionStorage.getItem(WA_PENDING_DRAFT_KEY);
      if (raw) payload = JSON.parse(raw);
    } catch { payload = null; }
  }
  if (!payload || String(payload.convId) !== targetKey) return null;
  if (Date.now() - Number(payload.ts || 0) > 5 * 60 * 1000) {
    try { sessionStorage.removeItem(WA_PENDING_DRAFT_KEY); } catch { /* ignore */ }
    globalThis.__mmPendingWaDraft = null;
    return null;
  }
  try { sessionStorage.removeItem(WA_PENDING_DRAFT_KEY); } catch { /* ignore */ }
  globalThis.__mmPendingWaDraft = null;
  return {
    text: String(payload.text ?? ""),
    propertyCode: String(payload.propertyCode || ""),
    propertyMedia: Array.isArray(payload.propertyMedia) ? payload.propertyMedia : null,
  };
}

export function consumeWhatsAppDraft(convId) {
  const p = consumeWhatsAppDraftPayload(convId);
  return p ? p.text : null;
}

export function openWhatsAppWithDraft({ chatId = null, agentCode = "", text = "", phone = "", propertyCode = "", propertyMedia = null } = {}) {
  const draftText = String(text ?? "").trim();
  if (chatId != null && Number(chatId) > 0) {
    queueWhatsAppDraft(chatId, draftText, { propertyCode, propertyMedia });
    const query = agentCode ? `?agent=${encodeURIComponent(agentCode)}` : "";
    const targetHash = `#whatsapp/${chatId}${query}`;
    if (typeof location !== "undefined") {
      if (location.hash !== targetHash) {
        location.hash = targetHash;
      } else if (typeof window !== "undefined") {
        window.dispatchEvent(new CustomEvent("mm:wa-subroute", { detail: { param: `${chatId}${query}` } }));
      }
    }
    return { mode: "crm", hash: targetHash };
  }
  const digits = String(phone || "").replace(/\D/g, "");
  if (digits.length >= 8 && digits.length <= 15 && !digits.startsWith("0")) {
    const url = `https://wa.me/${digits}${draftText ? `?text=${encodeURIComponent(draftText)}` : ""}`;
    if (typeof window !== "undefined") window.open(url, "_blank", "noopener");
    return { mode: "wa_me", url };
  }
  return { mode: "none" };
}
