import { esc, fmtDate, toast, showFieldErrors, clearFieldErrors, clearSingleFieldError, markFieldError, uploadWithProgress, ApiError, isVersionConflict, showVersionConflictDialog, drawer, money, has, input, pager, debounce, savedColumns, saveColumns, confirmDialog } from "./api.js";
import {
  getProperties, getProperty, getPropertyFilterOptions, getPropertyHistory, getPropertyAccessCandidates,
  createProperty, updateProperty, deleteProperty, unpublishProperty, setPropertyAccess, syncPropertyInventories,
  exportProperties, getAiParseStatus, aiParseProperty, getForwardTargets,
  getInventories, createInventory, updateInventory, deleteInventory,
  getInventoryEntries, addInventoryEntry, deleteInventoryEntry as apiDeleteInventoryEntry,
  getFields, createField, updateField, deleteField, updateCoreField, deleteCoreField, deleteFieldMedia,
  deleteMedia, isOffline,
} from "./dataLayer.js";
import { mountFilters, propertyControls, locationFields, mountEgyptLocationFields, showLocationLoadError, countedLocationFilters, localizeLocationName, preloadLocationNames } from "./filters.js";
import { parseSortParam, readInitialRouteParams, serializeSortParam, syncRouteUrl, openWhatsAppWithDraft } from "./routing.js";
import { showContextMenu, renderLongText, renderDescriptionBox, renderLinkPill, renderMultilinePills, renderBooleanPill } from "./ui.js";
import { currentLanguage, translateText } from "./i18n.js";
import { createDataTable, createDataTableState, createButton, createMediaUploadFlow, iconMarkup, resolveRowStatusKey, isFieldLockedOffline, privateValueHtml } from "./components/index.js";
import { useAssignProperties } from "./assignProperties.js";
import { bindThousandsInputs, formatThousands, parseFormattedNumber } from "./number-format.js";

const propMediaUploader = (code) => (file, { onProgress, signal }) =>
  uploadWithProgress(`/properties/${code}/media`, file, { onProgress, signal });

const LABELS = { title: "Title", address: "Address", city: "City / area", property_type: "Type", transaction: "Transaction", price: "Price", currency: "Currency",
  area: "Area", area_unit: "Area unit", price_per_meter: "Price / m²", down_payment: "Down payment", installments_years: "Installment (years)", delivery_year: "Delivery year", floor: "Floor", furnishing: "Furnishing",
  availability: "Availability", description: "Description", ad: "Property Ad", contact_info: "Contact", ai_instructions: "AI instructions" };
const CORE_MANAGED_KEYS = new Set([
  "title", "property_type", "transaction", "price", "currency", "area", "area_unit",
  "price_per_meter", "down_payment", "installments_years", "delivery_year",
  "floor", "furnishing", "availability", "city", "address", "description", "ad",
  "contact_info", "ai_instructions",
]);
let coreFieldsMap = new Map();
let coreFieldsLoaded = false;
export function isCoreFieldVisible(key) {
  if (!CORE_MANAGED_KEYS.has(key)) return true;
  if (!coreFieldsLoaded) return true;
  const cf = coreFieldsMap.get(key);
  return Boolean(cf && cf.active !== false);
}
const formatAreaUnit = (u) => (u === "m2" || !u ? "m²" : u === "ft2" ? "ft²" : u);
const formatArea = (val, unit) => {
  if (val == null || val === "") return "";
  const n = Number(val);
  const formatted = typeof val !== "boolean" && String(val).trim() !== "" && Number.isFinite(n)
    ? n.toLocaleString("en-US")
    : String(val);
  return `${formatted} ${translateText(formatAreaUnit(unit), currentLanguage())}`;
};
const tableMoney = (v, cur = "EGP", detail = false) => money(v, cur, { showCurrency: detail });
function formatCodeCell(code) {
  const s = String(code ?? "").trim();
  if (!s) return "";
  const idx = s.lastIndexOf("-");
  if (idx <= 0 || idx === s.length - 1) {
    return `<span class="code id-chip" dir="ltr"><span class="id-num">${esc(s)}</span></span>`;
  }
  return `<span class="code id-chip" dir="ltr"><span class="id-prefix">${esc(s.slice(0, idx + 1))}</span><span class="id-num">${esc(s.slice(idx + 1))}</span></span>`;
}

const PROPERTY_TYPE_CHOICES = [
  ["", "Not specified"],
  ["apartment", "Apartment"],
  ["house", "House"],
  ["basement", "Basement"],
  ["studio", "Studio"],
  ["office", "Administrative office"],
  ["villa", "Villa"],
  ["duplex", "Duplex"],
  ["penthouse", "Penthouse"],
  ["chalet", "Chalet"],
  ["townhouse", "Townhouse"],
  ["twin_house", "Twin house"],
  ["commercial", "Commercial shop"],
  ["clinic", "Clinic"],
  ["building", "Building"],
  ["land", "Land"],
  ["warehouse", "Warehouse"],
];
const PROPERTY_TYPE_LABEL_MAP = new Map(
  PROPERTY_TYPE_CHOICES.filter(([v]) => v).map(([v, lbl]) => [v.toLowerCase(), lbl]),
);
const formatPropertyType = (val) => {
  if (!val) return "";
  const raw = String(val).trim();
  const mapped = PROPERTY_TYPE_LABEL_MAP.get(raw.toLowerCase()) || raw;
  return translateText(mapped, currentLanguage());
};
const propertyTypeFilterOptions = (existing = []) => {
  const opts = PROPERTY_TYPE_CHOICES.filter(([v]) => v);
  const seen = new Set(opts.map(([v]) => v.toLowerCase()));
  for (const raw of existing || []) {
    const s = String(raw || "").trim();
    if (s && !seen.has(s.toLowerCase())) {
      seen.add(s.toLowerCase());
      opts.push([s, s]);
    }
  }
  return opts;
};

const CHOICES = {
  property_type: PROPERTY_TYPE_CHOICES,
  transaction: [["sale", "For sale"], ["rent", "For rent"]],
  area_unit: [["m2", "m²"], ["ft2", "ft²"]],
  furnishing: [["", "Not stated"], "furnished", "semi_furnished", "unfurnished"],
  availability: ["available", "reserved", "sold", "rented", "unavailable"],
};
const NUMERIC = ["price", "area", "price_per_meter", "down_payment", "installments_years"];
const NUM_COLS = new Set(["price", "area", "price_per_meter", "down_payment", "installments_years", "bedrooms", "bathrooms"]);
const PRIMARY_COLS = new Set(["code", "title"]);
const COMPACT_COLS = new Set(["code", "media", "availability", "status", "updated_at", "created_at", "property_type", "transaction", "delivery_year", "floor", "furnishing", "created_by_code"]);
const COLS = {
  assigned: "Assigned",
  code: "ID", title: "Title", city: "Governorate", address: "Address", property_type: "Type", transaction: "Transaction",
  price: "Price (EGP)", price_per_meter: "Price/m² (EGP)", down_payment: "Down payment (EGP)",
  installments_years: "Installment (yrs)", delivery_year: "Delivery year", area: "Area",
  bedrooms: "Bedrooms", bathrooms: "Bathrooms", floor: "Floor", furnishing: "Furnishing",
  availability: "Availability", description: "Description", ad: "Property Ad", contact_info: "Contact",
  status: "Status", ai_instructions: "AI instructions", facebook_urls: "Facebook post links",
  ai_enabled: "AI suggestions", created_by_code: "Added by", media: "Image",
  updated_at: "Updated", created_at: "Created",
};
const COLS_KEY = "mm.cols.workspace";
const COLS_MEDIA_MIGRATED_KEY = "mm.cols.workspace.media_v2";
const FIELD_TYPE_OPTIONS = [
  ["date", "Date (Calendar picker)"],
  ["text", "Text (Short-form input)"],
  ["description", "Description (Long-form text area)"],
  ["link", "Link (URL)"],
  ["image", "Image (File upload / preview)"],
  ["video", "Video (File upload or embed link)"],
  ["address", "Address (Map & address formatter)"],
  ["number", "Number"],
  ["currency", "Currency"],
  ["boolean", "Yes / No"],
  ["select", "Select (Dropdown)"],
  ["multiselect", "Multi-select (Options)"],
  ["multiline", "Multiline text"],
];
let fieldsCache = null;

export async function loadFields(force = false) {
  if (!fieldsCache || force) {
    fieldsCache = await getFields();
    if (fieldsCache && Array.isArray(fieldsCache.core_fields)) {
      coreFieldsMap = new Map(fieldsCache.core_fields.map((cf) => [cf.key, cf]));
      coreFieldsLoaded = true;
      for (const cf of fieldsCache.core_fields) {
        if (cf.label) LABELS[cf.key] = cf.label;
        if (Array.isArray(cf.options) && cf.options.length) {
          if (cf.key === "area_unit") {
            CHOICES[cf.key] = cf.options.map((opt) => [opt, formatAreaUnit(opt)]);
          } else if (cf.key === "property_type") {
            const merged = [...PROPERTY_TYPE_CHOICES];
            const seen = new Set(merged.map(([v]) => String(v).toLowerCase()));
            for (const opt of cf.options) {
              const s = String(opt || "").trim();
              if (s && !seen.has(s.toLowerCase())) {
                seen.add(s.toLowerCase());
                merged.push([s, s]);
              }
            }
            CHOICES.property_type = merged;
          } else {
            CHOICES[cf.key] = cf.options.map((opt) => [opt, opt]);
          }
        }
      }
    }
  }
  return fieldsCache;
}
export const clearFieldCache = () => { fieldsCache = null; };

function buildCustomFieldColumns(defs = [], getCustomObj = (row) => row?.custom) {
  return (defs || []).map((f) => ({
    key: f.key,
    label: f.label,
    priority: 3,
    defaultVisible: false,
    numeric: ["number", "currency"].includes(f.data_type),
    compact: ["boolean", "date"].includes(f.data_type),
    media: ["image", "video"].includes(f.data_type),
    render: (row, rCtx) => {
      const custom = getCustomObj(row);
      const val = custom?.[f.key];
      if (val == null || val === "" || (Array.isArray(val) && !val.length)) return "";
      if (f.data_type === "boolean") return Boolean(val);
      if (f.data_type === "currency") return money(val, "EGP");
      if (f.data_type === "number") {
        const n = Number(val);
        return Number.isFinite(n) ? n.toLocaleString("en-US") : String(val);
      }
      if (f.data_type === "multiselect") {
        return (Array.isArray(val) ? val : [val]).map((v) => translateText(String(v), currentLanguage())).join(" · ");
      }
      if (f.data_type === "image") {
        return rCtx?.detail
          ? { html: formatCustomValue(f, val, { canDelete: false }), text: String(val) }
          : { html: `<img class="cf-table-thumb" loading="lazy" src="${esc(val)}" alt="${esc(f.label)}">`, text: String(val) };
      }
      if (f.data_type === "video") {
        return rCtx?.detail
          ? { html: formatCustomValue(f, val, { canDelete: false }), text: String(val) }
          : renderLinkPill(String(val), { label: translateText("Video", currentLanguage()), compact: true, copyable: false });
      }
      if (rCtx?.detail) {
        const html = formatCustomValue(f, val, { canDelete: false });
        return html ? { html, text: Array.isArray(val) ? val.join(", ") : String(val) } : "";
      }
      return String(val);
    },
  }));
}

export function propertyRowStatus(p) {
  if (!p) return "";
  const statuses = [];
  if (p.is_incomplete) statuses.push("incomplete");
  const st = String(p.status || "").trim().toLowerCase();
  if (st) statuses.push(st);
  return resolveRowStatusKey(statuses);
}

export function getPropertyStatusBadges(p, { includeAccess = false } = {}) {
  if (!p) return [];
  const lang = currentLanguage();
  const out = [];
  const st = String(p.status || "").trim().toLowerCase();
  if (st === "published") {
    out.push({
      key: "published",
      label: translateText("Published", lang),
      variant: "success",
      badgeClass: "published active status-published",
    });
  } else if (st === "unpublished") {
    out.push({
      key: "unpublished",
      label: translateText("Unpublished", lang),
      variant: "default",
      badgeClass: "unpublished status-unpublished",
    });
  } else if (st === "draft") {
    out.push({
      key: "draft",
      label: translateText("Draft", lang),
      variant: "warning",
      badgeClass: "draft disabled status-draft",
    });
  } else if (st) {
    out.push({
      key: st,
      label: translateText(st, lang),
      variant: "default",
      badgeClass: "status-unmapped",
    });
  }
  if (p.is_incomplete) {
    out.push({
      key: "incomplete",
      label: translateText("Incomplete", lang),
      variant: "danger",
      badgeClass: "incomplete status-incomplete",
    });
  }
  if (includeAccess && st === "published" && p.visible_to_all != null) {
    out.push({
      key: "shared",
      label: p.visible_to_all
        ? translateText("Visible to All Agents", lang)
        : `${translateText("Restricted", lang)} (${p.access_count || 0})`,
      variant: "info",
      badgeClass: "shared",
    });
  }
  return out;
}

function renderPropertyStatusCellHtml(p, { includeAccess = false } = {}) {
  const badges = getPropertyStatusBadges(p, { includeAccess });
  return {
    html: `<span class="vis-cell">${badges.map((b) => `<span class="badge ${b.badgeClass}">${esc(b.label)}</span>`).join(" ")}</span>`,
    text: badges.map((b) => b.label).join(" · "),
  };
}

const rowClass = () => "clickable";
const colClass = (c) => (
  NUM_COLS.has(c) ? ' class="num"'
  : c === "media" ? ' class="cell-media"'
  : c === "code" ? ' class="code cell-primary cell-compact"'
  : PRIMARY_COLS.has(c) ? ' class="cell-primary cell-text"'
  : c === "updated_at" ? ' class="cell-muted cell-compact"'
  : COMPACT_COLS.has(c) ? ' class="cell-compact"'
  : ' class="cell-text"'
);
const SORTABLE_COLS = new Set(["code", "price", "area", "updated_at"]);
const INV_SORTABLE_COLS = new Set(["code", "price"]);

const isVideoUrl = (url) => /^data:video\/|\.(mp4|webm)(\?|$)/i.test(String(url || ""));
const isMediaUrl = (url) => /^(\/api\/(fields\/)?media\/|data:(image|video)\/|https?:\/\/\S+\.(jpe?g|png|webp|gif|mp4|webm)(\?|$))/i.test(String(url || ""));

export function collectPropertyMedia(p, defs = [], entry = null, entryDefs = []) {
  const out = [];
  const seen = new Set();
  const add = (item) => {
    if (!item || !item.src || seen.has(item.src)) return;
    seen.add(item.src);
    out.push(item);
  };
  for (const m of (p?.media || [])) {
    const src = `/api/media/${m.id}`;
    add({
      kind: m.kind === "video" ? "video" : "image",
      src,
      download: `/api/media/${m.id}?download=1`,
      name: m.filename || p?.title || p?.code || (m.kind === "video" ? "Video" : "Photo"),
      caption: p?.title ? `${p.title} (${p.code})` : (p?.code || ""),
      time: p?.updated_at || p?.created_at || "",
      who: p?.code || "HQ Inventory",
      mime: m.mime || "",
      size: m.size || 0,
    });
  }
  for (const raw of [entry?.private_fields?.Image, entry?.private_fields?.Media].filter(Boolean)) {
    const s = String(raw).trim();
    if (!s) continue;
    const video = isVideoUrl(s);
    add({
      kind: video ? "video" : "image",
      src: s,
      download: s.startsWith("/api/") && !s.includes("?") ? `${s}?download=1` : s,
      name: entry?.title || entry?.code || (video ? "Video" : "Photo"),
      caption: entry?.title ? `${entry.title} (${entry.code})` : (entry?.code || ""),
      time: entry?.updated_at || entry?.created_at || "",
      who: entry?.code || "Inventory",
      mime: "",
      size: 0,
    });
  }
  const customSources = [
    [p?.custom, defs, p?.title, p?.code, p?.updated_at || p?.created_at],
    [entry?.custom, entryDefs, entry?.title || p?.title, entry?.code || p?.code, entry?.updated_at || entry?.created_at],
  ];
  for (const [customObj, fieldDefs, titleStr, codeStr, timeStr] of customSources) {
    if (!customObj || typeof customObj !== "object") continue;
    const byKey = new Map((fieldDefs || []).map((d) => [d.key, d]));
    for (const [k, raw] of Object.entries(customObj)) {
      if (raw == null || raw === "") continue;
      const d = byKey.get(k);
      const s = String(raw).trim();
      if (!s) continue;
      const isImg = d?.data_type === "image";
      const isVid = d?.data_type === "video";
      if (!isImg && !isVid && !isMediaUrl(s)) continue;
      const video = isVid || (!isImg && isVideoUrl(s));
      add({
        kind: video ? "video" : "image",
        src: s,
        download: s.startsWith("/api/") && !s.includes("?") ? `${s}?download=1` : s,
        name: d?.label ? `${d.label}${titleStr ? " \u00b7 " + titleStr : ""}` : (titleStr || codeStr || (video ? "Video" : "Photo")),
        caption: titleStr ? `${titleStr}${codeStr ? " (" + codeStr + ")" : ""}` : (codeStr || ""),
        time: timeStr || "",
        who: codeStr || "Property",
        mime: "",
        size: 0,
      });
    }
  }
  return out;
}

export function renderMediaCell(mediaItems = []) {
  if (!mediaItems.length) return '<span class="prop-media-empty muted">&mdash;</span>';
  const visible = mediaItems.slice(0, 3);
  const extra = mediaItems.length - visible.length;
  return `<div class="prop-media-strip">${visible.map((m, idx) => m.kind === "video"
    ? `<button type="button" class="prop-media-thumb is-video" data-media-idx="${idx}" title="${esc(m.name)}" aria-label="Open ${esc(m.name)}"><video preload="metadata" muted playsinline src="${esc(m.src)}#t=0.1"></video><span class="prop-media-play" aria-hidden="true"><svg viewBox="0 0 24 24"><polygon points="7 3.5 20 12 7 20.5" fill="currentColor"/></svg></span></button>`
    : `<button type="button" class="prop-media-thumb" data-media-idx="${idx}" title="${esc(m.name)}" aria-label="Open ${esc(m.name)}"><img loading="lazy" decoding="async" src="${esc(m.src)}" alt="${esc(m.name)}"></button>`
  ).join("")}${extra > 0 ? `<button type="button" class="prop-media-more" data-media-idx="${visible.length}" title="View all ${mediaItems.length} files">+${extra}</button>` : ""}</div>`;
}

export function openMediaPlayer(mediaItems, index = 0) {
  if (!mediaItems || !mediaItems.length) return;
  globalThis.MMMedia?.openViewer?.(mediaItems, index);
}

const sortHeader = (col, label, q, isNum = false, sortableSet = SORTABLE_COLS) => {
  const baseCls = isNum ? "num" : col === "media" ? "col-media" : COMPACT_COLS.has(col) ? "col-compact" : "";
  if (!sortableSet.has(col)) {
    return `<th${baseCls ? ` class="${baseCls}"` : ""}>${esc(label)}</th>`;
  }
  const sorts = q.sorts || [];
  const idx = sorts.findIndex((s) => s.col === col);
  const active = idx !== -1 ? sorts[idx] : null;
  const cls = [baseCls, active ? `sorted-${active.dir}` : ""].filter(Boolean).join(" ");
  const orderBadge = active && sorts.length > 1 ? `<sup>${idx + 1}</sup>` : "";
  const arrow = active ? (active.dir === "asc" ? `&uarr;${orderBadge}` : `&darr;${orderBadge}`) : "&varr;";
  const ariaSort = active ? (active.dir === "asc" ? "ascending" : "descending") : "none";
  return `<th${cls ? ` class="${cls}"` : ""} data-sort="${esc(col)}" role="button" tabindex="0" aria-sort="${ariaSort}">${esc(label)}<span class="sort-ind" aria-hidden="true">${arrow}</span></th>`;
};

const toggleSort = (q, col, onReload) => {
  if (!q.sorts) q.sorts = [];
  const idx = q.sorts.findIndex((s) => s.col === col);
  if (idx === -1) q.sorts.push({ col, dir: "asc" });
  else if (q.sorts[idx].dir === "asc") q.sorts[idx].dir = "desc";
  else q.sorts.splice(idx, 1);
  q.page = 1;
  onReload();
};

const applySortParam = (qs, q) => {
  if (q.sorts && q.sorts.length) {
    qs.set("sort", q.sorts.map((s) => `${s.col}:${s.dir}`).join(","));
  } else {
    qs.delete("sort");
  }
  qs.delete("dir");
};

function buildAssignedColumn(user, getAssignedState) {
  const canSeeAll = user?.role === "owner" || has(user, "properties.assign");
  return {
    key: "assigned",
    label: COLS.assigned,
    pinnedFirst: true,
    hideable: false,
    reorderable: false,
    priority: 1,
    compact: true,
    className: "cell-assigned",
    render: (row) => {
      const st = getAssignedState(row) || {};
      const agents = Array.isArray(st.agents) ? st.agents : [];
      const mine = Boolean(st.assigned_to_me);
      const any = Boolean(st.assigned);
      if (!mine && !(canSeeAll && any)) return "";
      const lang = currentLanguage();
      const names = agents.map((a) => a.name).filter(Boolean);
      const tip = canSeeAll && names.length
        ? (lang === "ar" ? `مُسند إلى: ${names.join("، ")}` : `Assigned to: ${names.join(", ")}`)
        : (lang === "ar" ? "مُسند إليك" : "Assigned to you");
      const countBadge = canSeeAll && names.length > 1
        ? `<span class="prop-assigned-count">${names.length}</span>`
        : "";
      const cls = mine ? "prop-assigned-star is-mine" : "prop-assigned-star";
      return {
        html: `<span class="${cls}" title="${esc(tip)}" aria-label="${esc(tip)}">*${countBadge}</span>`,
        text: mine || (canSeeAll && any) ? "*" : "",
        tooltip: tip,
      };
    },
  };
}

export async function renderWorkspace(el, ctx, param) {
  const { pathPart: propCode, params: initParams } = readInitialRouteParams(param, { routeId: "workspace", pathPart: "" });
  const [fieldData] = await Promise.all([loadFields(true), preloadLocationNames()]);
  const defs = fieldData?.fields || [];
  const user = ctx.state.user, owner = user.role === "owner";
  const mediaByCode = new Map();
  const canCreate = owner || has(user, "property.add_hq");
  const canDeleteHq = owner || has(user, "property.delete_hq");
  const canAssign = !isOffline() && has(user, "properties.assign");

  const columns = [
    buildAssignedColumn(user, (p) => p?.assigned_state),
    {
      key: "code",
      label: COLS.code,
      priority: 1,
      className: "cell-code cell-tertiary",
      compact: true,
      sortable: SORTABLE_COLS.has("code"),
      render: (p, rCtx) => (rCtx?.mobile ? p.code : ({ html: formatCodeCell(p.code), text: p.code })),
    },
    {
      key: "title",
      label: COLS.title,
      priority: 1,
      primary: true,
      sortable: SORTABLE_COLS.has("title"),
      render: (p) => p.title || "",
    },
    {
      key: "city",
      label: COLS.city,
      priority: 2,
      className: "cell-tertiary",
      sortable: SORTABLE_COLS.has("city"),
      render: (p) => localizeLocationName(p.city || ""),
    },
    {
      key: "address",
      label: COLS.address,
      priority: 3,
      render: (p) => localizeLocationName(p.address || ""),
    },
    {
      key: "property_type",
      label: COLS.property_type,
      priority: 3,
      className: "cell-secondary",
      compact: true,
      render: (p) => formatPropertyType(p.property_type),
    },
    {
      key: "transaction",
      label: COLS.transaction,
      priority: 3,
      compact: true,
      render: (p) => (p.transaction ? translateText(p.transaction === "sale" ? "For sale" : p.transaction === "rent" ? "For rent" : p.transaction, currentLanguage()) : ""),
    },
    {
      key: "price",
      label: COLS.price,
      priority: 2,
      primary: true,
      className: "cell-price",
      numeric: true,
      sortable: SORTABLE_COLS.has("price"),
      render: (p, rCtx) => tableMoney(p.price, p.currency, Boolean(rCtx?.detail)),
    },
    {
      key: "price_per_meter",
      label: COLS.price_per_meter,
      priority: 3,
      className: "cell-secondary",
      numeric: true,
      render: (p, rCtx) => tableMoney(p.price_per_meter, p.currency, Boolean(rCtx?.detail)),
    },
    {
      key: "down_payment",
      label: COLS.down_payment,
      priority: 3,
      className: "cell-secondary",
      numeric: true,
      render: (p, rCtx) => tableMoney(p.down_payment, p.currency, Boolean(rCtx?.detail)),
    },
    {
      key: "installments_years",
      label: COLS.installments_years,
      priority: 3,
      numeric: true,
      render: (p) => (p.installments_years != null ? Number(p.installments_years).toLocaleString("en-US") : ""),
    },
    { key: "delivery_year", label: COLS.delivery_year, priority: 3, compact: true },
    {
      key: "area",
      label: COLS.area,
      priority: 3,
      className: "cell-secondary",
      numeric: true,
      sortable: SORTABLE_COLS.has("area"),
      render: (p) => formatArea(p.area, p.area_unit),
    },
    { key: "bedrooms", label: COLS.bedrooms, priority: 3, numeric: true },
    { key: "bathrooms", label: COLS.bathrooms, priority: 3, numeric: true },
    { key: "floor", label: COLS.floor, priority: 3, compact: true },
    {
      key: "furnishing",
      label: COLS.furnishing,
      priority: 3,
      compact: true,
      render: (p) => (p.furnishing ? translateText(p.furnishing, currentLanguage()) : ""),
    },
    {
      key: "availability",
      label: COLS.availability,
      priority: 2,
      mobileBadge: true,
      compact: true,
      render: (p) => (p.availability
        ? { badge: p.availability, variant: p.availability === "available" ? "success" : "default", badgeClass: p.availability, text: p.availability }
        : ""),
    },
    { key: "description", label: COLS.description, priority: 3 },
    { key: "ad", label: COLS.ad, priority: 3 },
    {
      key: "contact_info",
      label: COLS.contact_info,
      priority: 3,
      render: (p) => (isFieldLockedOffline("property", "contact_info", p.contact_info)
        ? { html: privateValueHtml({ entity: "property", field: "contact_info", inline: true }), text: translateText("Cannot be accessed", currentLanguage()) }
        : (p.contact_info ?? "")),
    },
    ...(owner || has(user, "property.add_hq") ? [{
      key: "status",
      label: COLS.status,
      priority: 2,
      mobileBadge: true,
      compact: true,
      render: (p, rCtx) => renderPropertyStatusCellHtml(p, { includeAccess: owner && (!rCtx?.mobile || rCtx?.detail) }),
    }] : []),
    ...(owner ? [
    { key: "ai_instructions", label: COLS.ai_instructions, priority: 3 },
    {
      key: "facebook_urls",
      label: COLS.facebook_urls,
      priority: 3,
      render: (p) => (Array.isArray(p.facebook_urls) && p.facebook_urls.length ? p.facebook_urls.join(", ") : ""),
    },
    {
      key: "ai_enabled",
      label: COLS.ai_enabled,
      priority: 3,
      compact: true,
      render: (p) => (typeof p.ai_enabled === "boolean" ? p.ai_enabled : ""),
    },
    { key: "created_by_code", label: COLS.created_by_code, priority: 3, compact: true }] : []),
    {
      key: "media",
      label: COLS.media,
      priority: 3,
      media: true,
      render: (p) => {
        const mItems = mediaByCode.get(p.code) || [];
        return { html: renderMediaCell(mItems), text: mItems.length ? `${mItems.length} file(s)` : "" };
      },
    },
    {
      key: "updated_at",
      label: COLS.updated_at,
      priority: 3,
      compact: true,
      sortable: SORTABLE_COLS.has("updated_at"),
      render: (p) => (p.updated_at ? ({ html: `<span class="cell-muted">${esc(fmtDate(p.updated_at))}</span>`, text: fmtDate(p.updated_at) }) : ""),
    },
    {
      key: "created_at",
      label: COLS.created_at,
      priority: 3,
      compact: true,
      sortable: SORTABLE_COLS.has("created_at"),
      render: (p) => (p.created_at ? ({ html: `<span class="cell-muted">${esc(fmtDate(p.created_at))}</span>`, text: fmtDate(p.created_at) }) : ""),
    },
    ...buildCustomFieldColumns(defs, (p) => p.custom),
  ].filter((c) => !CORE_MANAGED_KEYS.has(c.key) || isCoreFieldVisible(c.key));

  const showStatusCol = owner || has(user, "property.add_hq");
  const all = columns.map((c) => c.key);
  let cols = savedColumns(COLS_KEY, all, ["code", "title", "city", "price", "area", "availability", ...(showStatusCol ? ["status"] : []), "media"].filter((c) => all.includes(c)));
  if (localStorage.getItem(COLS_MEDIA_MIGRATED_KEY) !== "1" && all.includes("media")) {
    cols = cols.filter((c) => c !== "media");
    const statusIdx = cols.indexOf("status");
    const availIdx = cols.indexOf("availability");
    const insertIdx = statusIdx >= 0 ? statusIdx + 1 : availIdx >= 0 ? availIdx + 1 : cols.length;
    cols.splice(insertIdx, 0, "media");
    saveColumns(COLS_KEY, cols);
    localStorage.setItem(COLS_MEDIA_MIGRATED_KEY, "1");
  }
  const COLS_STATUS_MIGRATED_KEY = "mm.cols.workspace.status_v2";
  if (showStatusCol && localStorage.getItem(COLS_STATUS_MIGRATED_KEY) !== "1" && all.includes("status") && !cols.includes("status")) {
    const mediaIdx = cols.indexOf("media");
    const availIdx = cols.indexOf("availability");
    const insertIdx = mediaIdx >= 0 ? mediaIdx : availIdx >= 0 ? availIdx + 1 : cols.length;
    cols.splice(insertIdx, 0, "status");
    saveColumns(COLS_KEY, cols);
    localStorage.setItem(COLS_STATUS_MIGRATED_KEY, "1");
  }

  const inlineFiltersBox = document.createElement("div");
  const filtersBox = document.createElement("div");
  filtersBox.className = "filters";
  filtersBox.id = "filters";

  const actionsEl = document.createElement("div");
  if (owner) {
    actionsEl.innerHTML = `<button class="btn" id="fields" type="button" data-online-only>Custom fields</button> <button class="btn primary" id="new" type="button" data-online-only>New property</button>`;
  } else if (has(user, "property.add_hq")) {
    actionsEl.innerHTML = `<button class="btn primary" id="new" type="button" data-online-only>New property</button>`;
  }

  let filters = null;
  let state = null;
  let syncingFromUrl = false;
  let didInitialLoad = false;

  const syncUrl = ({ replace = false } = {}) => {
    if (syncingFromUrl || !state) return;
    const isFirst = !didInitialLoad;
    didInitialLoad = true;
    const qs = filters ? filters.params() : new URLSearchParams();
    const snap = state.get();
    if (snap.query) qs.set("q", snap.query);
    const sortStr = serializeSortParam(snap.sorts);
    if (sortStr) qs.set("sort", sortStr);
    if (snap.page > 1) qs.set("page", String(snap.page));
    syncRouteUrl("workspace", "", qs, { replace: replace || isFirst });
  };

  const qProxy = {
    page: 1,
    get sorts() { return state ? state.get().sorts : []; },
    set sorts(v) {
      if (!state) return;
      if (!v || !v.length) state.clearSort();
      else state.syncFromUrl({ query: state.get().query, sorts: v, page: 1 });
    },
  };

  state = createDataTableState({
    columns,
    rowKey: (p) => p.code,
    storageKey: COLS_KEY,
    defaultVisibleCols: cols,
    initialQuery: initParams.get("q") || "",
    initialSorts: parseSortParam(initParams.get("sort")),
    initialPage: Number(initParams.get("page")) || 1,
    multiSort: true,
    pageSize: 25,
    fetchData: async ({ query, sorts, page }) => {
      syncUrl();
      filters?.refreshChips?.();
      const qs = filters ? filters.params() : new URLSearchParams();
      qs.set("q", query || "");
      qs.set("page", String(page));
      applySortParam(qs, { sorts });
      const [d, fieldRes] = await Promise.all([getProperties(qs), loadFields()]);
      const defs = fieldRes?.fields || [];
      for (const p of d.items) {
        mediaByCode.set(p.code, collectPropertyMedia(p, defs));
      }
      return {
        items: d.items || [],
        total: d.total ?? (d.items || []).length,
        page: d.page ?? page,
        perPage: d.per_page ?? 25,
      };
    },
  });

  const sortLabels = { ...COLS, ...Object.fromEntries(defs.map((d) => [d.key, d.label])) };
  filters = mountFilters(
    filtersBox,
    await propertyControls({ status: owner || has(user, "property.add_hq") }),
    () => state.load({ targetPage: 1 }),
    { q: qProxy, labels: sortLabels },
    { maxInline: 4, inlineHostEl: inlineFiltersBox, initialParams: initParams },
  );

  const openFullProp = (p, fn) => openFullProperty(p, ctx, fn);

  const canExport = owner || has(user, "property.view_published") || has(user, "property.add_hq");
  let exportBtn = null;
  if (canExport) {
    const lang = currentLanguage();
    exportBtn = createButton({
      label: translateText("Download as Excel sheet", lang),
      icon: "download",
      variant: "ghost",
      className: "hq-export-btn",
    });
    exportBtn.id = "hq-export-xlsx";
    exportBtn.setAttribute("data-online-only", "");
    exportBtn.addEventListener("click", async () => {
      if (exportBtn.disabled) return;
      const curLang = currentLanguage();
      const labelEl = exportBtn.querySelector(".m-btn-label");
      exportBtn.disabled = true;
      exportBtn.setAttribute("aria-busy", "true");
      if (labelEl) labelEl.textContent = translateText("Preparing Excel...", curLang);
      try {
        const snap = state.get();
        const qs = filters ? filters.params() : new URLSearchParams();
        qs.set("q", snap.query || "");
        applySortParam(qs, { sorts: snap.sorts || [] });
        qs.set("lang", curLang);
        const { blob, filename } = await exportProperties(qs, {
          fallbackError: translateText("Could not download Excel sheet.", curLang),
        });
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = filename;
        a.hidden = true;
        document.body.appendChild(a);
        a.click();
        a.remove();
        setTimeout(() => URL.revokeObjectURL(url), 60000);
        toast(translateText("Excel sheet downloaded.", curLang));
      } catch (err) {
        if (!ctx.fail(err)) toast(err.message || translateText("Could not download Excel sheet.", curLang));
      } finally {
        exportBtn.disabled = false;
        exportBtn.removeAttribute("aria-busy");
        if (labelEl) labelEl.textContent = translateText("Download as Excel sheet", currentLanguage());
      }
    });
  }

  let assignFilterBtn = null;
  if (canAssign) {
    assignFilterBtn = document.createElement("button");
    assignFilterBtn.type = "button";
    assignFilterBtn.id = "assign-props-btn";
    assignFilterBtn.className = "btn small dt-assign-btn";
    assignFilterBtn.textContent = translateText("Assign", currentLanguage());
    assignFilterBtn.onclick = () => {
      const selected = [...(state?.get()?.selectedKeys || [])];
      useAssignProperties(ctx, { propertyIds: selected, onDone: () => state.reload() });
    };
  }

  const dt = createDataTable({
    state,
    columns,
    rowKey: (p) => p.code,
    rowClass,
    rowStatus: propertyRowStatus,
    rowAttrs: (p) => ({ "data-code": p.code }),
    ariaLabel: "HQ Inventory",
    searchInputId: "q",
    searchPlaceholder: "Search title, city or ID",
    headerActionsEl: actionsEl.children.length ? actionsEl : null,
    filterBarActionsEl: assignFilterBtn,
    footerActionsEl: exportBtn,
    filtersHostEl: filtersBox,
    inlineFiltersHostEl: inlineFiltersBox,
    hasSecondaryFilters: () => filters.hasSecondary(),
    secondaryFilterCount: () => filters.getCounts().secondary,
    externalFilterCount: () => filters.getCounts().total,
    onResetFilters: () => filters.clearAll({ silent: true }),
    columnToggle: true,
    densityToggle: true,
    defaultDensity: "compact",
    densityStorageKey: `mm.density.workspace.${user?.code || "default"}`,
    richRow: {
      primaryKey: "title",
      mergedKeys: ["description", "address", "media"],
      getThumbnail: (p) => mediaByCode.get(p.code) || [],
      getTitle: (p) => p.title || "",
      getDescription: (p) => p.description || "",
      getAddress: (p) => localizeLocationName(p.address || p.city || ""),
      getBadges: (p) => getPropertyStatusBadges(p, { includeAccess: owner }),
    },
    paginationMode: "pages",
    emptyMessage: owner ? 'No properties match these filters. Add one with "New property" or reset the filters.' : "No properties match these filters, or none have been published to you yet.",
    emptyActionLabel: canCreate ? "New property" : "",
    onEmptyAction: canCreate ? () => openForm(null, ctx, () => state.reload()) : null,
    mobileThumbnail: (p) => mediaByCode.get(p.code) || [],
    onMediaClick: (idx, row) => {
      const items = row ? mediaByCode.get(row.code) : null;
      if (items?.length) openMediaPlayer(items, idx);
    },
    bulkActions: (owner || canDeleteHq || canAssign) ? [
      ...(canAssign ? [{
        key: "assign",
        label: "Assign",
        variant: "primary",
        onClick: async (rows, s) => {
          await useAssignProperties(ctx, {
            propertyIds: rows.map((p) => p.code),
            onDone: async () => {
              s.clearSelection();
              await state.reload();
            },
          });
        },
      }] : []),
      ...(owner ? [{
        key: "publish",
        label: "Publish to all",
        variant: "primary",
        onClick: async (rows, s) => {
          if (!await confirmDialog(`Publish ${rows.length} selected property(ies) to all active agents?`, "Publish")) return;
          try {
            await Promise.all(rows.map((p) => setPropertyAccess(
              p.code,
              { visible_to_all: true, accounts: [], editable_fields: {} },
              { isPublished: p.status === "published" },
            )));
            toast("Published.");
            s.clearSelection();
            await state.reload();
          } catch (err) { if (!ctx.fail(err)) toast(err.message); }
        },
      }] : []),
      ...(canDeleteHq ? [{
        key: "delete",
        label: "Delete",
        variant: "destructive",
        onClick: async (rows, s) => {
          if (!await confirmDialog(`Delete ${rows.length} selected property(ies)? Their IDs stay reserved.`, "Delete")) return;
          try {
            await Promise.all(rows.map((p) => deleteProperty(p.code)));
            toast("Property deleted.");
            s.clearSelection();
            await state.reload();
          } catch (err) { if (!ctx.fail(err)) toast(err.message); }
        },
      }] : []),
    ] : [],
    rowActions: (p) => {
      const canEditFull = owner || (p.created_by_code === user.code && has(user, "property.add_hq"));
      return [
        {
          label: "View details",
          icon: "open",
          variant: "primary",
          onClick: (row, closeSheet) => {
            closeSheet?.();
            openDetail(row.code, ctx, () => state.reload());
          },
        },
        {
          label: "Assign",
          icon: "users",
          hidden: !canAssign,
          onClick: (row, closeSheet) => {
            closeSheet?.();
            useAssignProperties(ctx, { propertyIds: [row.code], onDone: () => state.reload() });
          },
        },
        {
          label: "Forward",
          icon: "send",
          hidden: !has(user, "whatsapp.view_assigned"),
          onClick: (row, closeSheet) => {
            closeSheet?.();
            openFullProp(row, (full) => openForwardPropertyDialog(full, ctx));
          },
        },
        {
          label: "Inventories",
          icon: "link",
          hidden: !has(user, "inventory.manage_entries"),
          onClick: (row, closeSheet) => {
            closeSheet?.();
            openFullProp(row, (full) => openPropertyInventoriesDialog(full, ctx, () => state.reload()));
          },
        },
        {
          label: "Edit property",
          icon: "edit",
          hidden: !canEditFull,
          onClick: (row, closeSheet) => {
            closeSheet?.();
            openFullProp(row, (full) => openForm(full, ctx, () => state.reload()));
          },
        },
        {
          label: p.status === "published" ? "Restrict Visibility" : "Publish",
          icon: "settings",
          hidden: !owner,
          onClick: (row, closeSheet) => {
            closeSheet?.();
            openFullProp(row, (full) => openPublish(full, ctx, () => state.reload()));
          },
        },
        {
          label: "Make private",
          icon: "shield",
          hidden: !(owner && p.status === "published"),
          onClick: async (row, closeSheet) => {
            if (!await confirmDialog(`Make ${row.title} private? Agents will no longer see it.`, "Make private")) return;
            try {
              await unpublishProperty(row.code);
              toast("Property is now private.");
              closeSheet?.();
              await state.reload();
            } catch (err) { if (!ctx.fail(err)) toast(err.message); }
          },
        },
        {
          label: "Delete property",
          icon: "trash",
          danger: true,
          hidden: !canDeleteHq,
          onClick: async (row, closeSheet) => {
            if (!await confirmDialog(`Delete ${row.title}? Its ID ${row.code} stays reserved and is never reused.`, "Delete property")) return;
            try {
              await deleteProperty(row.code);
              toast("Property deleted.");
              closeSheet?.();
              await state.reload();
            } catch (err) { if (!ctx.fail(err)) toast(err.message); }
          },
        },
      ];
    },
    onRowClick: (p) => openDetail(p.code, ctx, () => state.reload()),
    mobileTapOpensDetailSheet: false,
    mobileAccordion: true,
    onRowContextMenu: (e, p, colMeta) => {
      if (!p) {
        if (!canCreate) return;
        showContextMenu(e, {
          items: [
            { label: "New property", icon: "plus", onSelect: () => openForm(null, ctx, () => state.reload()) },
          ],
        });
        return;
      }
      const canEditFull = owner || (p.created_by_code === user.code && has(user, "property.add_hq"));
      const canEditPermitted = !owner && !canEditFull && Array.isArray(p.editable_fields) && p.editable_fields.length > 0;
      showContextMenu(e, {
        header: { title: p.title, code: p.code },
        items: [
          { label: "View details", icon: "open", onSelect: () => openDetail(p.code, ctx, () => state.reload()) },
          {
            label: "Assign",
            icon: "users",
            hidden: !canAssign,
            onSelect: () => {
              const sel = state?.get()?.selectedKeys;
              const targetCodes = sel && sel.size > 1 && sel.has(p.code) ? [...sel] : [p.code];
              useAssignProperties(ctx, { propertyIds: targetCodes, onDone: () => state.reload() });
            },
          },
          { label: "Forward", icon: "send", hidden: !has(user, "whatsapp.view_assigned"), onSelect: () => openFullProp(p, (full) => openForwardPropertyDialog(full, ctx)) },
          { label: "Edit property", icon: "edit", hidden: !canEditFull, onSelect: () => openFullProp(p, (full) => openForm(full, ctx, () => state.reload())) },
          { label: "Update permitted details", icon: "edit", hidden: !canEditPermitted, onSelect: () => openDetail(p.code, ctx, () => state.reload()) },
          { label: p.status === "published" ? "Restrict Visibility" : "Publish", icon: "shield", hidden: !owner, onSelect: () => openFullProp(p, (full) => openPublish(full, ctx, () => state.reload())) },
          {
            label: "Make private",
            hint: "Hide for all",
            icon: "shield",
            hidden: !(owner && p.status === "published"),
            onSelect: async () => {
              if (!await confirmDialog(`Make ${p.title} private? Agents will no longer see it.`, "Make private")) return;
              try {
                await unpublishProperty(p.code);
                toast("Property is now private.");
                await state.reload();
              } catch (err) {
                if (!ctx.fail(err)) toast(err.message);
              }
            },
          },
          { label: "Inventories", icon: "link", hidden: !has(user, "inventory.manage_entries"), onSelect: () => openFullProp(p, (full) => openPropertyInventoriesDialog(full, ctx, () => state.reload())) },
          { label: "Hide column", hint: colMeta?.colLabel || "", icon: "columns", hidden: !colMeta?.canHideCol, onSelect: () => colMeta?.hideColumn?.() },
          { type: "separator", hidden: !canCreate },
          { label: "New property", icon: "plus", hidden: !canCreate, onSelect: () => openForm(null, ctx, () => state.reload()) },
          { type: "separator", hidden: !canDeleteHq },
          {
            label: "Delete property",
            icon: "trash",
            danger: true,
            hidden: !canDeleteHq,
            onSelect: async () => {
              if (!await confirmDialog(`Delete ${p.title}? Its ID ${p.code} stays reserved and is never reused.`, "Delete property")) return;
              try {
                await deleteProperty(p.code);
                toast("Property deleted.");
                await state.reload();
              } catch (err) {
                if (!ctx.fail(err)) toast(err.message);
              }
            },
          },
        ],
      });
    },
  });

  actionsEl.querySelector("#new")?.addEventListener("click", () => openForm(null, ctx, () => state.reload()));
  actionsEl.querySelector("#new-ai")?.addEventListener("click", () => openAiPropertyDrawer(ctx, () => state.reload()));
  actionsEl.querySelector("#fields")?.addEventListener("click", () => openFields(ctx, "AAA", async () => {
    const curParam = location.hash.startsWith("#workspace") ? location.hash.slice("#workspace".length).replace(/^\/+/, "") : "";
    await renderWorkspace(el, ctx, curParam);
  }));

  const onRouteQueryChange = (ev) => {
    if (ev.detail?.routeId !== "workspace" || ev.detail?.pathPart || !el.isConnected) return;
    const nextParams = ev.detail.params || new URLSearchParams();
    syncingFromUrl = true;
    filters.setParams(nextParams, { silent: true });
    state.syncFromUrl({
      query: nextParams.get("q") || "",
      sorts: parseSortParam(nextParams.get("sort")),
      page: Number(nextParams.get("page")) || 1,
    }).finally(() => {
      syncingFromUrl = false;
    });
  };
  window.addEventListener("mm:route-query-change", onRouteQueryChange);

  el.replaceChildren(dt.el);
  window.addEventListener("mm:before-route-leave", () => {
    window.removeEventListener("mm:route-query-change", onRouteQueryChange);
    filters.destroy();
    dt.destroy();
    state.destroy();
  }, { once: true });

  await state.load();
  didInitialLoad = true;
  if (propCode) openDetail(propCode, ctx, () => state.reload());
}

const LONG_FACT_KEYS = new Set(["description", "ad", "ai_instructions", "address"]);

function formatClientPropertyAd(p) {
  if (!p) return { text: "", isFallback: false };
  const explicit = String(p.ad || "").trim();
  if (explicit) return { text: explicit, isFallback: false };
  const serverFormatted = String(p.formatted_ad || "").trim();
  if (serverFormatted) return { text: serverFormatted, isFallback: true };
  const lines = [];
  if (p.title) lines.push(String(p.title).trim());
  const loc = [localizeLocationName(p.city || ""), p.address || ""].map((s) => String(s || "").trim()).filter(Boolean);
  if (loc.length) lines.push(loc.join(" - "));
  if (p.price != null) lines.push(`Price: ${money(p.price, p.currency)}`);
  if (p.description) lines.push(String(p.description).trim().slice(0, 1000));
  if (p.code) lines.push(`Ref: ${p.code}`);
  return { text: lines.join("\n").trim(), isFallback: true };
}

async function openForwardPropertyDialog(p, ctx) {
  if (!p) return;
  let prop = p;
  if (!Array.isArray(prop.media) && prop.code) {
    try {
      const fullRes = await getProperty(prop.code);
      if (fullRes?.property) prop = fullRes.property;
    } catch { /* fallback to partial prop */ }
  }
  const lang = currentLanguage();
  const isAr = lang === "ar";
  const { text: adText, isFallback } = formatClientPropertyAd(prop);
  const propMedia = (Array.isArray(prop.media) ? prop.media : []).filter((m) => m && (m.kind === "image" || m.kind === "video"));
  const imgCount = propMedia.filter((m) => m.kind === "image").length;
  const vidCount = propMedia.filter((m) => m.kind === "video").length;
  const mediaSummaryParts = [];
  if (imgCount) mediaSummaryParts.push(isAr ? `${imgCount} صور` : `${imgCount} ${imgCount === 1 ? "photo" : "photos"}`);
  if (vidCount) mediaSummaryParts.push(isAr ? `${vidCount} فيديو` : `${vidCount} ${vidCount === 1 ? "video" : "videos"}`);
  const mediaStripHtml = propMedia.length
    ? `<div class="prop-forward-media">
        <div class="muted small">${esc(isAr ? `الوسائط المرفقة (${mediaSummaryParts.join("، ")})` : `Included media (${mediaSummaryParts.join(", ")})`)}</div>
        <div class="prop-forward-media-strip">${propMedia.slice(0, 8).map((m) => {
          const url = esc(m.url || `/api/properties/media/${m.id}`);
          return m.kind === "video"
            ? `<div class="prop-forward-thumb is-video" title="${esc(m.filename || "Video")}"><video src="${url}#t=0.1" muted playsinline preload="metadata"></video><span class="prop-forward-thumb-badge">▶</span></div>`
            : `<div class="prop-forward-thumb" title="${esc(m.filename || "Photo")}"><img src="${url}" alt="" loading="lazy"></div>`;
        }).join("")}${propMedia.length > 8 ? `<div class="prop-forward-thumb is-more">+${propMedia.length - 8}</div>` : ""}</div>
      </div>`
    : "";
  const dialog = document.createElement("dialog");
  dialog.className = "prop-forward-dialog";
  dialog.innerHTML = `<div class="row" style="justify-content:space-between;align-items:center;">
      <h2 style="margin:0;">${esc(isAr ? "تحويل العقار إلى عميل" : "Forward property to client")}</h2>
      <button type="button" class="btn small" data-close-dlg>&times;</button>
    </div>
    <p class="muted small" style="margin:6px 0 0;">${esc(prop.title || prop.code)} <span class="code">${esc(prop.code || "")}</span></p>
    ${isFallback ? `<p class="muted small" style="margin:6px 0 0;">${esc(isAr ? "حقل الإعلان فارغ — سيتم استخدام ملخص تلقائي للعقار." : "Property Ad field is empty — using a generated summary instead.")}</p>` : ""}
    <div class="prop-forward-ad-box" dir="auto">${esc(adText || (isAr ? "لا يوجد نص إعلان" : "No ad text"))}</div>
    ${mediaStripHtml}
    <div class="field" style="margin:0;">
      <input type="search" id="prop-fwd-search" placeholder="${esc(isAr ? "ابحث عن عميل بالاسم أو الرقم..." : "Search clients by name or phone...")}" autocomplete="off">
    </div>
    <div class="prop-forward-list" id="prop-fwd-list"><div class="muted small">${esc(isAr ? "جارٍ تحميل العملاء..." : "Loading clients...")}</div></div>
    <div class="row" style="justify-content:flex-end;">
      <button type="button" class="btn" data-close-dlg>${esc(isAr ? "إغلاق" : "Cancel")}</button>
    </div>`;
  document.body.appendChild(dialog);
  dialog.addEventListener("close", () => dialog.remove(), { once: true });
  dialog.querySelectorAll("[data-close-dlg]").forEach((b) => { b.onclick = () => dialog.close(); });

  const searchEl = dialog.querySelector("#prop-fwd-search");
  const listEl = dialog.querySelector("#prop-fwd-list");
  let clientsCache = [];
  let seq = 0;

  const loadClients = async (q = "") => {
    const mySeq = ++seq;
    try {
      const qs = new URLSearchParams({ limit: "40" });
      if (q.trim()) qs.set("q", q.trim());
      const res = await getForwardTargets(qs);
      if (mySeq !== seq) return;
      clientsCache = Array.isArray(res?.clients) ? res.clients : [];
      if (!clientsCache.length) {
        listEl.innerHTML = `<div class="empty">${esc(isAr ? "لا يوجد عملاء مطابقون." : "No matching clients found.")}</div>`;
        return;
      }
      listEl.innerHTML = clientsCache.map((c) => {
        const sub = [c.display_phone || c.phone, c.owner_agent?.name].filter(Boolean).join(" · ");
        const badge = c.conversation_id
          ? `<span class="badge active">${esc(isAr ? "واتساب" : "WhatsApp")}</span>`
          : `<span class="badge">${esc(isAr ? "رابط خارجي" : "wa.me")}</span>`;
        return `<button type="button" class="prop-forward-client" data-fwd-client-id="${c.id}">
          <span class="prop-forward-client-meta">
            <strong dir="auto">${esc(c.label || c.name || c.phone)}</strong>
            <span class="muted small" dir="auto">${esc(sub)}</span>
          </span>
          ${badge}
        </button>`;
      }).join("");
    } catch (err) {
      if (mySeq !== seq) return;
      listEl.innerHTML = `<div class="empty">${esc(err?.message || "Could not load clients.")}</div>`;
    }
  };

  listEl.addEventListener("click", (ev) => {
    const btn = ev.target.closest("[data-fwd-client-id]");
    if (!btn) return;
    const target = clientsCache.find((c) => String(c.id) === String(btn.dataset.fwdClientId));
    if (!target) return;
    dialog.close();
    const res = openWhatsAppWithDraft({
      chatId: target.conversation_id,
      agentCode: ctx?.state?.user?.role === "owner" ? (target.agent_code || "") : "",
      text: adText,
      phone: target.phone,
      propertyCode: prop.code || "",
      propertyMedia: propMedia,
    });
    if (res.mode === "none") {
      toast(isAr ? "لا توجد محادثة واتساب أو رقم صالح لهذا العميل." : "No WhatsApp chat or valid phone number for this client.");
    }
  });

  searchEl.oninput = debounce(() => loadClients(searchEl.value), 200);
  dialog.showModal();
  await loadClients("");
  searchEl.focus();
}

async function openPropertyInventoriesDialog(p, ctx, done) {
  if (!p?.code) return;
  const lang = currentLanguage();
  const isAr = lang === "ar";
  let allInvs = [];
  let freshProp = p;
  try {
    const [invRes, propRes] = await Promise.all([
      getInventories(),
      getProperty(p.code),
    ]);
    allInvs = (invRes?.inventories || []).filter((i) => i.status === "active");
    if (propRes?.property) freshProp = propRes.property;
  } catch (err) {
    if (!ctx.fail(err)) toast(err.message);
    return;
  }
  const currentSet = new Set((freshProp.inventories || []).map((i) => i.code));
  const d = drawer({
    title: `${isAr ? "قوائم الجرد" : "Inventories"} — ${esc(freshProp.title || freshProp.code)}`,
    body: allInvs.length
      ? `<p class="muted small">${esc(isAr ? "اختر قوائم الجرد التي يجب أن يظهر فيها هذا العقار:" : "Choose which inventories should include this property:")}</p>
        <div class="prop-inv-picker" id="prop-inv-picker">
          ${allInvs.map((inv) => {
            const checked = currentSet.has(inv.code);
            return `<label class="prop-inv-pill">
              <input type="checkbox" name="inventory_codes" value="${esc(inv.code)}"${checked ? " checked" : ""}>
              <span class="prop-inv-dot" style="background:${esc(inv.color || "#2c5aa0")};"></span>
              <span dir="auto">${esc(inv.name)}</span>
              <span class="code muted">${esc(inv.code)}</span>
            </label>`;
          }).join("")}
        </div>`
      : `<div class="empty">${esc(isAr ? "لا توجد قوائم جرد بعد." : "No inventories created yet.")}</div>`,
    footer: `<button class="btn" data-close>${esc(isAr ? "إلغاء" : "Cancel")}</button>${allInvs.length ? `<button class="btn primary" id="save-prop-invs">${esc(isAr ? "حفظ" : "Save")}</button>` : ""}`,
  });
  d.el.querySelector("#save-prop-invs")?.addEventListener("click", async (ev) => {
    const btn = ev.currentTarget;
    btn.disabled = true;
    const selected = [...d.body.querySelectorAll('input[name="inventory_codes"]:checked')].map((cb) => cb.value);
    try {
      await syncPropertyInventories(freshProp.code, selected);
      toast(isAr ? "تم تحديث قوائم الجرد." : "Inventories updated.");
      d.close();
      await done?.();
    } catch (err) {
      btn.disabled = false;
      if (!ctx.fail(err)) toast(err.message);
    }
  });
}

function facts(p, keys) {
  return `<dl class="facts">${keys.filter((k) => {
    const v = p[k];
    if (isFieldLockedOffline("property", k, v)) return true;
    if (Array.isArray(v)) return v.length > 0;
    return v !== undefined && v !== "" && v !== null;
  }).map((k) => {
    if (isFieldLockedOffline("property", k, p[k])) {
      return `<dt>${LABELS[k] || k}</dt><dd>${privateValueHtml({ entity: "property", field: k, inline: false })}</dd>`;
    }
    let val;
    if (k === "price" || k === "down_payment" || k === "price_per_meter") val = money(p[k], p.currency);
    else if (k === "area") val = esc(formatArea(p.area, p.area_unit));
    else if (k === "installments_years") val = esc(`${Number(p.installments_years).toLocaleString("en-US")} yrs`);
    else if (k === "city") val = esc(localizeLocationName(p.city));
    else if (k === "property_type") val = esc(formatPropertyType(p[k]));
    else if (k === "facebook_urls") val = renderMultilinePills(p[k]);
    else if (LONG_FACT_KEYS.has(k)) val = renderDescriptionBox(k === "address" ? localizeLocationName(p[k]) : p[k], { threshold: 200, lines: 4 });
    else val = esc(p[k]);
    return `<dt>${LABELS[k] || k}</dt><dd>${val}</dd>`;
  }).join("")}</dl>`;
}

const FIELD_MEDIA_PATH_RE = /^\/api\/fields\/media\/([0-9a-f]{32}\.(?:jpg|png|webp|mp4|webm))(?:\?.*)?$/i;

async function deleteFieldMediaIfStored(url) {
  const m = FIELD_MEDIA_PATH_RE.exec(String(url || "").trim());
  if (!m) return;
  try { await deleteFieldMedia(m[1]); } catch { /* ignore */ }
}

export function formatCustomValue(d, val, { canDelete = false, fieldKey = "", clearAttr = "data-rm-cf-media" } = {}) {
  if (val == null || val === "") return "";
  if (d.data_type === "boolean") return renderBooleanPill(Boolean(val));
  if (d.data_type === "link") return renderLinkPill(val, { copyable: true });
  const key = fieldKey || d.key || "";
  const rmBtn = canDelete ? `<button type="button" class="media-rm-btn" ${clearAttr}="${esc(key)}" data-rm-cf-src="${esc(val)}" title="Delete media" aria-label="Delete ${esc(d.label || "media")}">&times;</button>` : "";
  if (d.data_type === "image") {
    return `<div class="cf-media-wrap"><a href="${esc(val)}" data-media-src="${esc(val)}" target="_blank" rel="noopener"><img class="cf-image-preview" src="${esc(val)}" alt="${esc(d.label)}"></a>${rmBtn}</div>`;
  }
  if (d.data_type === "video") {
    const s = String(val);
    if (s.startsWith("/api/") || /\.(mp4|webm)(\?|$)/i.test(s) || s.startsWith("data:video/")) {
      return `<div class="cf-media-wrap"><video class="cf-video-preview" data-media-src="${esc(s)}" controls preload="metadata" src="${esc(s)}"></video>${rmBtn}</div>`;
    }
    return renderLinkPill(s, { copyable: true });
  }
  if (d.data_type === "address") {
    const mapLabel = translateText("Open in Google Maps", currentLanguage());
    return `${renderLongText(val, { threshold: 200, lines: 3 })} ${renderLinkPill(`https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(val)}`, { label: mapLabel, compact: true, copyable: false })}`;
  }
  if (d.data_type === "multiline" || d.data_type === "multiselect") {
    return renderMultilinePills(val);
  }
  if (d.data_type === "description" || String(val).length > 180 || String(val).includes("\n")) {
    return renderDescriptionBox(val, { threshold: 200, lines: 4 });
  }
  return esc(val);
}

export function renderGalleryItems(mediaList = [], canDeleteMedia = false) {
  return (mediaList || []).map((m) => {
    const inner = m.kind === "image"
      ? `<a href="/api/media/${m.id}" data-media-src="/api/media/${m.id}" target="_blank" rel="noopener"><img loading="lazy" src="/api/media/${m.id}" alt="${esc(m.filename)}"></a>`
      : `<video data-media-src="/api/media/${m.id}" controls preload="metadata" src="/api/media/${m.id}" aria-label="${esc(m.filename)}"></video>`;
    const rmBtn = canDeleteMedia
      ? `<button type="button" class="media-rm-btn" data-rm-media="${m.id}" title="Delete ${esc(m.filename)}" aria-label="Delete ${esc(m.filename)}">&times;</button>`
      : "";
    return `<div class="gallery-item" data-media-item="${m.id}">${inner}${rmBtn}</div>`;
  }).join("");
}

export function propertyView(p, defs, { canDeleteMedia = false, editableKeys = null } = {}) {
  const editableSet = editableKeys ? new Set(editableKeys) : null;
  const custom = defs.filter((d) => {
    const val = p.custom ? p.custom[d.key] : undefined;
    if (isOffline() && d.private && (val === undefined || val === null)) return true;
    return val !== undefined && val !== null && val !== "";
  }).map((d) => {
    const val = p.custom ? p.custom[d.key] : undefined;
    if (isOffline() && d.private && (val === undefined || val === null)) {
      return `<dt>${esc(d.label)}</dt><dd>${privateValueHtml({ entity: "property", field: d.key, capability: "properties.private_fields", inline: false })}</dd>`;
    }
    return `<dt>${esc(d.label)}</dt><dd>${formatCustomValue(d, val, { canDelete: canDeleteMedia || Boolean(editableSet?.has(d.key)), fieldKey: d.key })}</dd>`;
  }).join("");
  const media = renderGalleryItems(p.media || [], canDeleteMedia);
  return `${facts(p, ["code", "status", "property_type", "price", "price_per_meter", "down_payment", "installments_years", "delivery_year", "area", "floor", "furnishing", "availability", "city", "address", "contact_info", "description", "ad"].filter((k) => isCoreFieldVisible(k)))}
    ${custom ? `<h3 class="section-title">Additional details</h3><dl class="facts">${custom}</dl>` : ""}
    ${media ? `<h3 class="section-title">Photos and videos</h3><div class="gallery">${media}</div>` : ""}`;
}

function mountDrawerMediaViewer(root, mediaItems = []) {
  if (!root) return;
  root.addEventListener("click", (ev) => {
    if (ev.target.closest(".media-rm-btn")) return;
    const trigger = ev.target.closest("[data-media-src]");
    if (!trigger) return;
    const src = trigger.dataset.mediaSrc;
    const idx = mediaItems.findIndex((m) => m.src === src);
    if (idx !== -1) {
      ev.preventDefault();
      ev.stopPropagation();
      openMediaPlayer(mediaItems, idx);
    }
  });
}

async function openDetail(code, ctx, reload) {
  const user = ctx.state.user, owner = user.role === "owner";
  let p, fieldsRes;
  try {
    [p, fieldsRes] = await Promise.all([
      getProperty(code).then((r) => r.property),
      loadFields(),
    ]);
  } catch (e) { return ctx.fail(e) ? null : toast(e.message); }
  const defs = fieldsRes.fields;
  const offlineNow = isOffline();
  const canUploadMedia = !offlineNow && (owner || (p.created_by_code === user.code && has(user, "property.add_hq")));
  const canDeleteHq = !offlineNow && (owner || has(user, "property.delete_hq"));
  const canManageInvs = !offlineNow && (owner || has(user, "inventory.manage_entries"));
  const canForward = !offlineNow && has(user, "whatsapp.view_assigned");
  const footerBtns = offlineNow ? "" : [
    ...(canForward ? [`<button class="btn primary" id="fwd" data-online-only>${esc(translateText("Forward", currentLanguage()))}</button>`] : []),
    ...(owner ? [`<button class="btn" id="hist" data-online-only>History</button>`] : []),
    ...(canManageInvs ? [`<button class="btn" id="invs" data-online-only>${esc(translateText("Inventories", currentLanguage()))}</button>`] : []),
    ...(owner ? [`<button class="btn" id="pub" data-online-only>${p.status === "published" ? "Restrict Visibility" : "Publish"}</button>`, `<button class="btn" id="edit" data-online-only>Edit</button>`] : []),
    ...(canDeleteHq ? [`<button class="btn danger" id="del" data-online-only>Delete</button>`] : []),
  ].join("");
  const d = drawer({ title: `${esc(p.title)} <span class="code muted">${esc(p.code)}</span>`, wide: true, body: "",
    footer: footerBtns });
  const sharedText = p.visible_to_all
    ? '<span class="badge active">Visible to All Agents</span>'
    : (p.access && p.access.length ? p.access.map((a) => `<span class="code">${esc(a.account)}</span>`).join(", ") : "Nobody");
  const mediaUploadBits = canUploadMedia ? `<div id="detail-media-host"></div>` : "";
  const ownerBits = owner ? `${isCoreFieldVisible("ai_instructions") ? facts(p, ["ai_instructions"]) : ""}<dl class="facts">${p.facebook_urls?.length ? `<dt>Facebook post links</dt><dd>${renderMultilinePills(p.facebook_urls)}</dd>` : ""}<dt>AI suggestions</dt><dd>${renderBooleanPill(p.ai_enabled, { yesText: "Included", noText: "Excluded" })}</dd>
      <dt>Visibility</dt><dd>${sharedText}</dd></dl>${mediaUploadBits}` : mediaUploadBits;
  const editable = !owner && p.editable_fields && p.editable_fields.length;
  d.body.innerHTML = propertyView(p, defs, { canDeleteMedia: canUploadMedia, editableKeys: owner ? defs.map((x) => x.key) : (p.editable_fields || []) }) + ownerBits + (!owner ? `<div class="danger-zone" id="agent-actions"></div>` : "");
  const mediaItems = collectPropertyMedia(p, defs);
  mountDrawerMediaViewer(d.body, mediaItems);

  const appendGalleryMedia = (m) => {
    if (!m) return;
    p.media = [...(p.media || []), m];
    mediaItems.splice(0, mediaItems.length, ...collectPropertyMedia(p, defs));
    let gal = d.body.querySelector(".gallery");
    if (!gal) {
      const anchor = d.body.querySelector("#detail-media-host") || d.body.lastElementChild;
      const head = document.createElement("h3");
      head.className = "section-title";
      head.textContent = translateText("Photos and videos", currentLanguage());
      gal = document.createElement("div");
      gal.className = "gallery";
      if (anchor && anchor.parentNode) {
        anchor.parentNode.insertBefore(head, anchor);
        anchor.parentNode.insertBefore(gal, anchor);
      } else {
        d.body.append(head, gal);
      }
    }
    gal.insertAdjacentHTML("beforeend", renderGalleryItems([m], canUploadMedia));
  };

  d.body.addEventListener("click", async (ev) => {
    const rmMediaBtn = ev.target.closest("[data-rm-media]");
    if (rmMediaBtn) {
      ev.preventDefault();
      ev.stopPropagation();
      const mediaId = rmMediaBtn.dataset.rmMedia;
      try {
        await deleteMedia(mediaId);
        toast("Media deleted.");
        rmMediaBtn.closest("[data-media-item]")?.remove();
        p.media = (p.media || []).filter((x) => String(x.id) !== String(mediaId));
        mediaItems.splice(0, mediaItems.length, ...collectPropertyMedia(p, defs));
        await reload?.();
      } catch (e) { toast(e.message); }
      return;
    }
    const rmCfBtn = ev.target.closest("[data-rm-cf-media]");
    if (rmCfBtn) {
      ev.preventDefault();
      ev.stopPropagation();
      const key = rmCfBtn.dataset.rmCfMedia;
      const src = rmCfBtn.dataset.rmCfSrc;
      try {
        await deleteFieldMediaIfStored(src);
        const body = owner || (p.created_by_code === user.code && has(user, "property.add_hq"))
          ? { custom: { [key]: "" } }
          : { [key]: "" };
        await updateProperty(p.code, body);
        toast("Media deleted.");
        await reload?.();
        d.close();
        openDetail(code, ctx, reload);
      } catch (e) { toast(e.message); }
    }
  });

  const detailMediaHost = canUploadMedia ? d.body.querySelector("#detail-media-host") : null;
  if (detailMediaHost) {
    const detailMediaFlow = createMediaUploadFlow({
      id: "file",
      multiple: true,
      acceptKinds: ["image", "video"],
      onUploadFile: propMediaUploader(p.code),
      onItemUploaded: (res) => {
        if (res?.media) appendGalleryMedia(res.media);
        reload?.();
      },
    });
    detailMediaHost.appendChild(detailMediaFlow.el);
  }

  if (canForward) {
    d.el.querySelector("#fwd").onclick = () => openForwardPropertyDialog(p, ctx);
  }
  if (canManageInvs) {
    d.el.querySelector("#invs").onclick = () => openPropertyInventoriesDialog(p, ctx, async () => {
      await reload?.();
      d.close();
      openDetail(code, ctx, reload);
    });
  }
  if (owner) {
    d.el.querySelector("#edit").onclick = () => { d.close(); openForm(p, ctx, async () => { await reload?.(); openDetail(code, ctx, reload); }); };
    d.el.querySelector("#pub").onclick = () => openPublish(p, ctx, async () => { d.close(); await reload?.(); openDetail(code, ctx, reload); })
      .catch((err) => { if (!ctx.fail(err)) toast(err.message); });
    d.el.querySelector("#hist").onclick = () => openHistory(p);
  }
  if (canDeleteHq) {
    d.el.querySelector("#del").onclick = async () => {
      if (!await confirmDialog(`Delete ${p.title}? Its ID ${p.code} stays reserved and is never reused.`, "Delete property")) return;
      try { await deleteProperty(p.code); d.close(); await reload?.(); toast("Property deleted."); } catch (e) { if (!ctx.fail(e)) toast(e.message); }
    };
  }
  if (!owner && !offlineNow) {
    const box = d.body.querySelector("#agent-actions");
    if (editable) {
      box.innerHTML = `<h3>Details you may update</h3><form id="ed" novalidate>${p.editable_fields.map((k) => fieldInput(k, p, defs)).join("")}<button class="btn primary">Save changes</button></form>`;
      mountCustomFieldWidgets(box);
      box.querySelector("#ed").onsubmit = async (ev) => {
        ev.preventDefault();
        const editBody = { ...readFields(ev.target, p.editable_fields, defs), base_version: p.version };
        try { await updateProperty(p.code, editBody); toast("Saved."); await reload?.(); d.close(); openDetail(code, ctx, reload); }
        catch (e) {
          if (isVersionConflict(e)) {
            showVersionConflictDialog(e, {
              reviewFields: p.editable_fields,
              onReload: () => { d.close(); openDetail(code, ctx, reload); },
            });
            return;
          }
          showFieldErrors(ev.target, e);
        }
      };
    }
    if (has(user, "inventory.manage_entries")) {
      let invs = [];
      try { invs = (await getInventories()).inventories.filter((i) => i.status === "active"); } catch { /* ignore */ }
      box.insertAdjacentHTML("beforeend", invs.length ? `<h3 class="section-title">Add to an inventory</h3><div class="row"><div class="field"><select id="inv" aria-label="Inventory">${
        invs.map((i) => `<option value="${esc(i.code)}">${esc(i.name)} (${esc(i.code)})</option>`).join("")}</select></div><button class="btn primary" id="link">Add</button></div>`
        : '<p class="muted">Create an inventory first, then you can add this property to it.</p>');
      box.querySelector("#link")?.addEventListener("click", async () => {
        try { await addInventoryEntry(box.querySelector("#inv").value, p.code); toast("Added to your inventory."); }
        catch (e) { toast(e.message); }
      });
    }
  }
}

export function fieldInput(k, p, defs) {
  const def = defs.find((d) => d.key === k);
  if (def) {
    const v = p.custom?.[k] ?? "";
    const id = "f-" + k.replace(/\W/g, "_");
    if (def.data_type === "boolean") return input(k, def.label, v === true, { type: "switch" });
    if (def.data_type === "select") return input(k, def.label, v, { options: ["", ...def.options] });
    if (def.data_type === "multiselect") return input(k, def.label, Array.isArray(v) ? v : [], { type: "multiselect", options: (def.options || []).map((o) => [o, o]) });
    if (def.data_type === "multiline") return input(k, def.label, v, { type: "textarea", rows: 3, pills: true });
    if (def.data_type === "description") return input(k, def.label, v, { type: "textarea", rows: 4 });
    if (def.data_type === "date") return input(k, def.label, v, { type: "date" });
    if (def.data_type === "link") return input(k, def.label, v, { type: "url", link: true, hint: "Enter a full URL (https://...)" });
    if (def.data_type === "image") {
      return `<div class="field" data-cf-media="image" data-cf-key="${esc(k)}">
        <label for="${id}">${esc(def.label)}</label>
        <input id="${id}" name="${esc(k)}" type="text" value="${esc(v)}" placeholder="Upload an image below or paste image URL">
        <div data-cf-upload="${esc(k)}"></div>
        <div data-cf-preview="${esc(k)}">${v ? formatCustomValue(def, v, { canDelete: true, fieldKey: k, clearAttr: "data-cf-clear" }) : ""}</div>
      </div>`;
    }
    if (def.data_type === "video") {
      return `<div class="field" data-cf-media="video" data-cf-key="${esc(k)}">
        <label for="${id}">${esc(def.label)}</label>
        <input id="${id}" name="${esc(k)}" type="text" value="${esc(v)}" placeholder="Upload a video below or paste video / embed link">
        <div data-cf-upload="${esc(k)}"></div>
        <div data-cf-preview="${esc(k)}">${v ? formatCustomValue(def, v, { canDelete: true, fieldKey: k, clearAttr: "data-cf-clear" }) : ""}</div>
      </div>`;
    }
    if (def.data_type === "address") {
      const parts = String(v || "").split(",").map((s) => s.trim()).filter(Boolean);
      const cityPart = parts[0] || "";
      const addrPart = parts.slice(1).join(", ");
      return `<div class="field span" data-cf-address="${esc(k)}">
        <label for="${id}">${esc(def.label)}</label>
        <input id="${id}" name="${esc(k)}" type="text" value="${esc(v)}" placeholder="Formatted address">
        ${locationFields({ city: cityPart, address: addrPart, cityName: `${k}__city`, addressName: `${k}__addr` })}
      </div>`;
    }
    return input(k, def.label, v, { type: def.data_type === "text" ? "text" : "number", formatThousands: def.data_type === "currency" });
  }
  const v = p[k] ?? "";
  if (CHOICES[k]) {
    let opts = CHOICES[k];
    if (k === "property_type" && v) {
      const s = String(v).trim();
      const lower = s.toLowerCase();
      const matched = opts.find((o) => {
        const val = Array.isArray(o) ? o[0] : o;
        return String(val).toLowerCase() === lower;
      });
      if (!matched) {
        opts = [...opts, [s, formatPropertyType(s)]];
      }
      const selectedVal = matched ? (Array.isArray(matched) ? matched[0] : matched) : s;
      return input(k, LABELS[k], selectedVal, { options: opts });
    }
    return input(k, LABELS[k], v, { options: opts });
  }
  if (["description", "ad", "ai_instructions", "address"].includes(k)) return input(k, LABELS[k], v, { type: "textarea", rows: k === "ad" ? 4 : 3 });
  return input(k, LABELS[k], v, { type: NUMERIC.includes(k) ? "number" : "text", formatThousands: ["price", "price_per_meter", "down_payment"].includes(k) });
}

export function mountCustomFieldWidgets(root, { onClearFieldMedia } = {}) {
  if (root.querySelector("[data-egypt-location]")) {
    mountEgyptLocationFields(root).catch((error) => {
      console.error("Could not load Egypt address suggestions", error);
      showLocationLoadError(root, error);
    });
  }
  root.querySelectorAll("[data-cf-address]").forEach((box) => {
    const key = box.dataset.cfAddress;
    const target = box.querySelector(`[name="${CSS.escape(key)}"]`);
    const cityOut = box.querySelector("[data-city-value-input]");
    const addrOut = box.querySelector("[data-address-value-input]");
    const sync = () => {
      const combined = [cityOut?.value, addrOut?.value].map((s) => (s || "").trim()).filter(Boolean).join(", ");
      if (target) target.value = combined;
    };
    box.addEventListener("input", (ev) => { if (ev.target !== target) sync(); });
    box.addEventListener("change", (ev) => { if (ev.target !== target) sync(); });
  });
  root.querySelectorAll("[data-cf-upload]").forEach((uploadHost) => {
    const key = uploadHost.dataset.cfUpload;
    const wrap = uploadHost.closest("[data-cf-media]");
    const textInput = wrap?.querySelector(`[name="${CSS.escape(key)}"]`);
    const preview = wrap?.querySelector(`[data-cf-preview="${CSS.escape(key)}"]`);
    const kind = wrap?.dataset.cfMedia || "image";
    const renderPrev = (val) => {
      if (!preview) return;
      preview.innerHTML = val ? formatCustomValue({ key, label: key, data_type: kind }, val, { canDelete: true, fieldKey: key, clearAttr: "data-cf-clear" }) : "";
    };
    const cfFlow = createMediaUploadFlow({
      multiple: false,
      compact: true,
      acceptKinds: [kind],
      onUploadFile: (file, { onProgress, signal }) =>
        uploadWithProgress("/fields/media", file, { onProgress, signal }),
      onItemUploaded: (res) => {
        const url = res?.media?.url || (res?.media?.stored_name ? `/api/fields/media/${res.media.stored_name}` : "");
        if (textInput && url) textInput.value = url;
        if (url) renderPrev(url);
        toast("File uploaded.");
      },
    });
    uploadHost.replaceChildren(cfFlow.el);
    textInput?.addEventListener("input", () => {
      renderPrev(textInput.value.trim());
    });
    preview?.addEventListener("click", async (ev) => {
      const clearBtn = ev.target.closest("[data-cf-clear]");
      if (!clearBtn) return;
      ev.preventDefault();
      ev.stopPropagation();
      const oldUrl = textInput?.value || clearBtn.dataset.rmCfSrc || "";
      await deleteFieldMediaIfStored(oldUrl);
      if (textInput) textInput.value = "";
      cfFlow.clear();
      renderPrev("");
      if (onClearFieldMedia) await onClearFieldMedia(key, oldUrl);
      toast("Media removed.");
    });
  });
}

export function readFields(form, keys, defs) {
  const out = {};
  for (const k of keys) {
    const el = form.elements[k]; if (!el) continue;
    const def = defs.find((d) => d.key === k);
    if (def?.data_type === "multiselect") {
      out[k] = [...form.querySelectorAll(`input[type="checkbox"][name="${CSS.escape(k)}"]:checked`)].map((cb) => cb.value);
      continue;
    }
    out[k] = el.type === "checkbox" ? el.checked : el.value;
    if ((def && ["number", "currency"].includes(def.data_type)) || NUMERIC.includes(k)) {
      if (el.value !== "") out[k] = parseFormattedNumber(el.value);
    }
  }
  return out;
}

const ESSENTIAL = [["title", "Title"], ["city", "Governorate"], ["price", "Price"]];
// What a property needs before it can be published: the core essentials plus every required custom field.
function missingEssentialEntries(form, defs) {
  const gaps = [];
  for (const [k, label] of ESSENTIAL) {
    if (!isCoreFieldVisible(k)) continue;
    if (String(form.elements[k]?.value ?? "").trim() === "") gaps.push({ key: k, label });
  }
  for (const f of defs) {
    if (!f.required) continue;
    if (f.data_type === "multiselect") {
      if (form.querySelectorAll(`input[type="checkbox"][name="${CSS.escape(f.key)}"]:checked`).length === 0) {
        gaps.push({ key: f.key, label: f.label });
      }
      continue;
    }
    const el = form.elements[f.key];
    if (!el || (el.type !== "checkbox" && String(el.value).trim() === "")) {
      gaps.push({ key: f.key, label: f.label });
    }
  }
  return gaps;
}

function isEssentialKeyEmpty(form, key, defs) {
  const def = defs.find((d) => d.key === key);
  if (def?.data_type === "multiselect") {
    return form.querySelectorAll(`input[type="checkbox"][name="${CSS.escape(key)}"]:checked`).length === 0;
  }
  const el = form.elements[key];
  return !el || (el.type !== "checkbox" && String(el.value).trim() === "");
}

const WIDE_FORM_KEYS = new Set(["title", "description", "ad", "ai_instructions", "address"]);
const WIDE_CUSTOM_TYPES = new Set(["description", "multiline", "multiselect", "address", "image", "video"]);

function renderSectionCells(items) {
  const out = [];
  let rowHalf = [];
  const flushRow = () => {
    if (rowHalf.length === 1) {
      out.push(`<div class="span">${rowHalf[0].html}</div>`);
    } else if (rowHalf.length === 2) {
      out.push(`<div>${rowHalf[0].html}</div><div>${rowHalf[1].html}</div>`);
    }
    rowHalf = [];
  };
  for (const item of items) {
    if (!item || !item.html) continue;
    if (item.span) {
      flushRow();
      out.push(`<div class="span">${item.html}</div>`);
    } else {
      rowHalf.push(item);
      if (rowHalf.length === 2) flushRow();
    }
  }
  flushRow();
  return out.join("");
}

function renderPropertyFormSections({ view, defs, isOwner, allowedKeys, mediaHostId, existingGalleryHtml = "", inventoriesList = null }) {
  const lang = currentLanguage();
  const tr = (s) => translateText(s, lang);
  const keySet = new Set(allowedKeys);
  const coreItem = (k, span = WIDE_FORM_KEYS.has(k)) => (
    keySet.has(k) && isCoreFieldVisible(k) ? { html: fieldInput(k, view, defs), span } : null
  );
  const section = (title, items) => {
    const inner = renderSectionCells(items);
    return inner ? `<section class="pf-section"><h3 class="pf-section-title">${esc(tr(title))}</h3><div class="form-grid">${inner}</div></section>` : "";
  };

  const basicItems = [
    coreItem("title", true),
    coreItem("property_type"),
    coreItem("transaction"),
    coreItem("availability"),
    coreItem("contact_info"),
    coreItem("description", true),
    coreItem("ad", true),
  ];
  const pricingItems = [
    coreItem("price"),
    coreItem("currency"),
    coreItem("price_per_meter"),
    coreItem("down_payment"),
    coreItem("installments_years"),
    coreItem("delivery_year"),
  ];
  const specItems = [
    coreItem("area"),
    coreItem("area_unit"),
    coreItem("bedrooms"),
    coreItem("bathrooms"),
    coreItem("floor"),
    coreItem("furnishing"),
  ];
  const locationHtml = isCoreFieldVisible("city") || isCoreFieldVisible("address")
    ? locationFields({ city: view.city, address: view.address })
    : "";
  const mediaHtml = `<div class="field span"><label for="pf-media-files">${esc(tr("Photos & videos"))}</label><div id="${mediaHostId}"></div>${existingGalleryHtml}</div>`;
  const customItems = (defs || []).map((f) => ({
    html: fieldInput(f.key, view, defs).replace("</label>", f.required ? ` (${esc(tr("required to publish"))})</label>` : "</label>"),
    span: WIDE_CUSTOM_TYPES.has(f.data_type),
  }));
  const inventoriesHtml = Array.isArray(inventoriesList) && inventoriesList.length
    ? `<div class="field span">
        <p class="muted small" style="margin:0 0 6px;">${esc(lang === "ar" ? "اختر قوائم الجرد لإضافة هذا العقار إليها (اختياري):" : "Optionally choose inventories to add this property to:")}</p>
        <div class="prop-inv-picker">
          ${inventoriesList.map((inv) => `<label class="prop-inv-pill">
            <input type="checkbox" name="inventory_codes" value="${esc(inv.code)}">
            <span class="prop-inv-dot" style="background:${esc(inv.color || "#2c5aa0")};"></span>
            <span dir="auto">${esc(inv.name)}</span>
            <span class="code muted">${esc(inv.code)}</span>
          </label>`).join("")}
        </div>
      </div>`
    : "";
  const ownerItems = isOwner ? [
    coreItem("ai_instructions", true),
    { html: input("facebook_urls", tr("Facebook post links (one per line)"), (view.facebook_urls || []).join("\n"), { type: "textarea", rows: 3, pills: true, hint: tr("Used to recognise customers who send a post link. Nothing is fetched from Facebook.") }), span: true },
    { html: input("ai_enabled", tr("Include in AI suggestions"), view.ai_enabled, { type: "switch" }), span: true },
  ] : [];

  return [
    section("Basic information", basicItems),
    section("Pricing & payment", pricingItems),
    section("Property specifications", specItems),
    locationHtml ? section("Location", [{ html: locationHtml, span: true }]) : "",
    section("Photos & videos", [{ html: mediaHtml, span: true }]),
    section("Additional details", customItems),
    inventoriesHtml ? section("Add to inventories (optional)", [{ html: inventoriesHtml, span: true }]) : "",
    section("Publishing & AI settings", ownerItems),
  ].filter(Boolean).join("");
}

async function openForm(p, ctx, done) {
  const user = ctx.state.user;
  const isOwner = user.role === "owner";
  const canPickInvs = !p && (isOwner || has(user, "inventory.manage_entries"));
  const [fieldsRes, invsRes] = await Promise.all([
    loadFields(),
    canPickInvs ? getInventories().catch(() => ({ inventories: [] })) : Promise.resolve({ inventories: [] }),
  ]);
  const defs = fieldsRes.fields;
  const inventoriesList = canPickInvs ? (invsRes?.inventories || []).filter((i) => i.status === "active") : null;
  const core = ["title", "property_type", "transaction", "price", "currency", "area", "area_unit", "price_per_meter", "down_payment", "installments_years", "delivery_year", "floor", "furnishing", "availability", "city", "address", "description", "ad", "contact_info", ...(isOwner ? ["ai_instructions"] : [])].filter((k) => isCoreFieldVisible(k));
  const view = p || { transaction: "sale", currency: "EGP", area_unit: "m2", availability: "available", custom: {}, ai_enabled: true, facebook_urls: [] };
  const existingGallery = `<div class="gallery" id="pf-existing-gallery"${p?.media?.length ? "" : " hidden"}>${p?.media?.length ? renderGalleryItems(p.media, true) : ""}</div>`;
  const d = drawer({ title: p ? "Edit property" : "New property", wide: true,
    body: `<form id="pf" novalidate>${renderPropertyFormSections({ view, defs, isOwner, allowedKeys: core, mediaHostId: "pf-media-flow-host", existingGalleryHtml: existingGallery, inventoriesList })}</form>`,
    footer: `<button class="btn" data-close>Cancel</button>${!p || p.status === "draft" ? '<button class="btn" form="pf" data-draft>Save as draft</button>' : ""}<button class="btn primary" form="pf">${p ? "Save changes" : "Create property"}</button>` });
  const form = d.body.querySelector("#pf");
  const existingGal = form.querySelector("#pf-existing-gallery");
  let activePropCode = p?.code || "";
  const mediaFlow = createMediaUploadFlow({
    id: "pf-media-files",
    multiple: true,
    acceptKinds: ["image", "video"],
    onUploadFile: activePropCode ? propMediaUploader(activePropCode) : null,
    onItemUploaded: (res) => {
      if (existingGal && res?.media) {
        existingGal.hidden = false;
        existingGal.insertAdjacentHTML("beforeend", renderGalleryItems([res.media], true));
      }
      if (activePropCode) done?.();
    },
    onDeferredUploadClick: !activePropCode ? () => form.requestSubmit() : null,
  });
  form.querySelector("#pf-media-flow-host")?.appendChild(mediaFlow.el);
  existingGal?.addEventListener("click", async (ev) => {
    const rmBtn = ev.target.closest("[data-rm-media]");
    if (!rmBtn) return;
    ev.preventDefault();
    ev.stopPropagation();
    const mediaId = rmBtn.dataset.rmMedia;
    try {
      await deleteMedia(mediaId);
      rmBtn.closest("[data-media-item]")?.remove();
      if (existingGal && !existingGal.children.length) existingGal.hidden = true;
      toast("Media deleted.");
    } catch (e) { toast(e.message); }
  });
  mountCustomFieldWidgets(form);
  bindThousandsInputs(form);
  const essentialKeys = [
    ...ESSENTIAL.map(([k]) => k).filter((k) => isCoreFieldVisible(k)),
    ...defs.filter((f) => f.required).map((f) => f.key),
  ];
  for (const key of essentialKeys) {
    const targetEl = key === "city"
      ? (form.querySelector("[data-governorate]") || form.elements[key])
      : (form.elements[key] || form.querySelector(`[data-multiselect-key="${CSS.escape(key)}"]`));
    const fieldEl = targetEl?.closest?.(".field");
    if (!fieldEl) continue;
    fieldEl.addEventListener("focusout", (ev) => {
      if (ev.relatedTarget && fieldEl.contains(ev.relatedTarget)) return;
      if (isEssentialKeyEmpty(form, key, defs)) {
        markFieldError(form, key, "This field is required.");
      } else {
        clearSingleFieldError(form.elements[key] || form.querySelector(`[data-multiselect-key="${CSS.escape(key)}"]`));
      }
    });
  }
  const priceInput = form.elements.price;
  const areaInput = form.elements.area;
  const ppmInput = form.elements.price_per_meter;
  let ppmManuallyEdited = Boolean(p && p.price_per_meter != null);
  if (ppmInput) {
    ppmInput.addEventListener("input", () => {
      ppmManuallyEdited = Boolean(ppmInput.value.trim());
    });
    const updatePpm = () => {
      if (ppmManuallyEdited) return;
      const pr = parseFormattedNumber(priceInput?.value);
      const ar = parseFormattedNumber(areaInput?.value);
      if (pr > 0 && ar > 0) {
        ppmInput.value = formatThousands(Math.round((pr / ar) * 100) / 100);
      }
    };
    priceInput?.addEventListener("input", updatePpm);
    areaInput?.addEventListener("input", updatePpm);
  }
  form.onsubmit = async (ev) => {
    ev.preventDefault();
    clearFieldErrors(form);
    const body = readFields(form, core, defs.map((x) => ({ key: x.key, data_type: "text" })));
    for (const k of NUMERIC) if (body[k] === "") body[k] = null;
    let asDraft = !!ev.submitter?.hasAttribute("data-draft");
    if (asDraft) body.draft = true;
    body.custom = readFields(form, defs.map((x) => x.key), defs);
    if (form.elements.ai_enabled) {
      body.ai_enabled = form.elements.ai_enabled.checked;
      body.facebook_urls = form.elements.facebook_urls.value.split("\n").map((s) => s.trim()).filter(Boolean);
    }
    if (!activePropCode && canPickInvs) {
      body.inventory_codes = [...form.querySelectorAll('input[name="inventory_codes"]:checked')].map((cb) => cb.value);
    }
    if (asDraft && isCoreFieldVisible("title") && String(form.elements.title?.value ?? "").trim() === "") {
      markFieldError(form, "title", "This field is required.");
      form.elements.title?.focus?.();
      return;
    }
    const gaps = !asDraft ? missingEssentialEntries(form, defs) : [];
    if (gaps.length) {
      for (const gap of gaps) {
        markFieldError(form, gap.key, "This field is required.");
      }
      const firstGapKey = gaps[0].key;
      const firstControl = firstGapKey === "city"
        ? (form.querySelector("[data-governorate]") || form.elements[firstGapKey])
        : (form.elements[firstGapKey] || form.querySelector(`[data-multiselect-key="${CSS.escape(firstGapKey)}"]`));
      firstControl?.scrollIntoView?.({ block: "center", behavior: "smooth" });
      firstControl?.focus?.();
      return;
    }
    if (mediaFlow.hasErrors()) {
      mediaFlow.el.scrollIntoView({ block: "center", behavior: "smooth" });
      return;
    }
    try {
      let saved;
      if (activePropCode) {
        if (p?.version != null) body.base_version = p.version;
        saved = (await updateProperty(activePropCode, body)).property;
      } else {
        saved = (await createProperty(body)).property;
        activePropCode = saved.code;
        p = saved;
        mediaFlow.setUploader(propMediaUploader(saved.code));
      }
      if (mediaFlow.getPendingCount() > 0) {
        const upRes = await mediaFlow.uploadAll(propMediaUploader(saved.code));
        if (upRes.failed > 0 && !upRes.aborted) {
          toast("Property saved, but some files failed to upload. Retry below.");
          await done?.();
          return;
        }
      }
      d.close();
      toast(asDraft ? "Draft saved. Only you can see it until it is published." : p ? "Saved." : saved.status === "published" ? "Property created and published to all agents." : "Property created.");
      await done?.();
    }
    catch (e) {
      if (isVersionConflict(e)) {
        showVersionConflictDialog(e, {
          reviewFields: ["title", "price", "area", "availability", "city", "address", "ad", "description"],
          onReload: (latest) => {
            d.close();
            if (latest) openForm(latest, ctx, done);
            else done?.();
          },
        });
        return;
      }
      if (e instanceof ApiError && e.status !== 401 && e.status !== 403) { remapCustom(e); showFieldErrors(form, e); } else ctx.fail(e);
    }
  };
}
function remapCustom(e) { if (e.fields && e.fields.custom && typeof e.fields.custom === "string") e.message = e.fields.custom; }

async function openAiPropertyDrawer(ctx, done) {
  const scope = "AAA";
  const [statusRes, defsRes] = await Promise.all([
    getAiParseStatus().catch(() => ({ key_saved: false, masked_key: "", model: "gemini-2.5-flash" })),
    loadFields(true),
  ]);
  const defs = defsRes?.fields || [];
  let keySaved = Boolean(statusRes?.key_saved);
  let maskedKey = statusRes?.masked_key || "";

  const d = drawer({
    title: "Add property with AI",
    wide: true,
    body: `<div class="ai-prop-parser">
      <form id="ai-parse-form" novalidate class="card ai-parse-step">
        <h3 class="section-title" style="margin-top:0">1. Gemini API Key &amp; Property Post Text</h3>
        <p class="muted small">Enter your Gemini API key and paste the raw property post text below. Gemini AI will parse the text into structured JSON for the application, note any fields that could not be parsed, and summarize the property before adding it.</p>
        <div class="form-grid">
          <div class="field span">
            <label for="ai-prop-key">Gemini API key ${keySaved ? `<span class="badge available" id="ai-key-badge">Saved (${esc(maskedKey)})</span>` : '<span class="badge">Required</span>'}</label>
            <input id="ai-prop-key" name="api_key" type="password" autocomplete="off" placeholder="${keySaved ? "Saved for your account — leave blank to use saved key or paste a new key" : "Paste your Gemini API key (AIza...)"}">
            <div class="field-error" data-err="api_key"></div>
          </div>
          <div class="field span">
            <label for="ai-prop-text">Property post text</label>
            <textarea id="ai-prop-text" name="text" rows="6" placeholder="Paste the full property post or description here (Arabic or English)..."></textarea>
            <div class="field-error" data-err="text"></div>
          </div>
        </div>
        <div class="toolbar" style="margin-top:10px;justify-content:flex-end">
          <button type="submit" class="btn primary" id="ai-parse-btn">Parse with Gemini AI</button>
        </div>
      </form>
      <div id="ai-parse-results" hidden></div>
    </div>`,
    footer: '<button class="btn" data-close>Cancel</button><button class="btn" form="ai-pf" data-draft id="ai-save-draft" hidden>Save as draft</button><button class="btn primary" form="ai-pf" id="ai-create-btn" hidden>Create property</button>',
  });

  const parseForm = d.body.querySelector("#ai-parse-form");
  const parseBtn = d.body.querySelector("#ai-parse-btn");
  const resultsBox = d.body.querySelector("#ai-parse-results");
  const saveDraftBtn = d.el.querySelector("#ai-save-draft");
  const createBtn = d.el.querySelector("#ai-create-btn");

  parseForm.onsubmit = async (ev) => {
    ev.preventDefault();
    parseForm.querySelectorAll("[data-err]").forEach((el) => { el.textContent = ""; });
    const apiKeyVal = parseForm.api_key.value.trim();
    const textVal = parseForm.text.value.trim();
    if (!keySaved && !apiKeyVal) {
      parseForm.querySelector('[data-err="api_key"]').textContent = "Please enter your Gemini API key.";
      parseForm.api_key.focus();
      return;
    }
    if (!textVal) {
      parseForm.querySelector('[data-err="text"]').textContent = "Please paste the property post text.";
      parseForm.text.focus();
      return;
    }
    parseBtn.disabled = true;
    const origText = parseBtn.textContent;
    parseBtn.textContent = "Parsing with Gemini AI...";
    try {
      const res = await aiParseProperty({ api_key: apiKeyVal, text: textVal, scope });
      if (apiKeyVal) {
        keySaved = true;
        maskedKey = apiKeyVal.length >= 12 ? `${apiKeyVal.slice(0, 4)}...${apiKeyVal.slice(-4)}` : "saved";
        parseForm.api_key.value = "";
        parseForm.api_key.placeholder = "Saved for your account — leave blank to use saved key or paste a new key";
      }
      await renderParsedResult(res);
      toast("Post parsed by Gemini AI. Review the summary below before creating the property.");
    } catch (e) {
      if (e instanceof ApiError && e.fields) {
        showFieldErrors(parseForm, e);
      } else {
        toast(e.message || "Could not parse the post with Gemini AI.");
      }
    } finally {
      parseBtn.disabled = false;
      parseBtn.textContent = origText;
    }
  };

  async function renderParsedResult(res) {
    const parsedProp = res.property || {};
    const missingFields = res.missing_fields || [];
    const unparsedNotes = res.unparsed_notes || [];
    const aiSummary = res.summary || "";

    const core = ["title", "property_type", "transaction", "price", "currency", "area", "area_unit", "floor", "furnishing", "availability", "city", "address", "description", "ad", "contact_info", ...(ctx.state.user.role === "owner" ? ["ai_instructions"] : [])];
    const wide = ["address", "description", "ad", "ai_instructions", "title"];
    const wrap = (k, html, isWide = false) => `<div class="${wide.includes(k) || isWide ? "span" : ""}">${html}</div>`;
    const coreFields = core.filter((key) => key !== "city" && key !== "address" && isCoreFieldVisible(key));
    const view = {
      transaction: "sale",
      currency: "EGP",
      area_unit: "m2",
      availability: "available",
      ai_enabled: true,
      facebook_urls: [],
      ...parsedProp,
      custom: parsedProp.custom || {},
    };
    const mediaDef = { key: "Image", label: "Photo / video", data_type: "image" };

    const assumptions = res.assumptions || [];
    const extractedDetails = res.extracted_details || {};
    const features = Array.isArray(extractedDetails.features) ? extractedDetails.features : [];
    const paymentPlans = Array.isArray(extractedDetails.payment_plans) ? extractedDetails.payment_plans : [];
    const units = Array.isArray(extractedDetails.units) ? extractedDetails.units : [];

    const assumptionsHtml = assumptions.length
      ? `<div class="card ai-assumptions-card" style="margin-top:12px">
          <h3 class="section-title" style="margin-top:0">Smart Assumptions Made by AI</h3>
          <p class="muted small">Gemini AI inferred the following fields from the context of your post:</p>
          <ul class="ai-assumptions-list">${assumptions.map((a) => `<li dir="auto"><b>${esc(a)}</b></li>`).join("")}</ul>
        </div>`
      : "";

    const detailsHtml = (features.length || paymentPlans.length || units.length)
      ? `<div class="card ai-features-card" style="margin-top:12px">
          <h3 class="section-title" style="margin-top:0">Property Features &amp; Payment Options Extracted</h3>
          ${features.length ? `
            <b style="display:block;margin-top:4px;">Key Features &amp; Finishes</b>
            <ul class="ai-features-list">${features.map((f) => `<li dir="auto">${esc(f)}</li>`).join("")}</ul>` : ""}
          ${paymentPlans.length ? `
            <b style="display:block;margin-top:12px;">Pricing &amp; Payment Plans</b>
            <ul class="ai-plans-list">${paymentPlans.map((p) => `<li dir="auto">${esc(typeof p === "object" ? `${p.type || "Plan"}: ${[p.total_price ? `Total ${p.total_price}` : "", p.down_payment ? `Down ${p.down_payment}` : "", p.installment ? `Installment ${p.installment}` : "", p.price_per_m2 ? `Per m² ${p.price_per_m2}` : "", p.details || ""].filter(Boolean).join(" · ")}` : p)}</li>`).join("")}</ul>` : ""}
          ${units.length ? `
            <b style="display:block;margin-top:12px;">Units / Spaces Mentioned</b>
            <ul class="ai-plans-list">${units.map((u) => `<li dir="auto">${esc(typeof u === "object" ? `${u.name || "Unit"}: ${[u.area ? `${u.area}m²` : "", u.floor ? `floor ${u.floor}` : "", u.price ? `(${u.price})` : ""].filter(Boolean).join(" · ")}` : u)}</li>`).join("")}</ul>` : ""}
        </div>`
      : "";

    const missingHtml = missingFields.length
      ? `<ul class="ai-missing-list">${missingFields.map((m) => `<li><b>${esc(m.label || m.field)}:</b> <span class="muted">${esc(m.reason || "Not available in the post text.")}</span></li>`).join("")}</ul>`
      : `<p class="muted small">All fields were found in the post text.</p>`;

    const unparsedHtml = unparsedNotes.length
      ? `<div style="margin-top:10px"><b>Additional unparsed notes from post:</b><ul class="ai-missing-list">${unparsedNotes.map((n) => `<li>${esc(n)}</li>`).join("")}</ul></div>`
      : "";

    const canPickAiInvs = ctx.state.user.role === "owner" || has(ctx.state.user, "inventory.manage_entries");
    const aiInvsList = canPickAiInvs
      ? ((await getInventories().catch(() => ({ inventories: [] }))).inventories || []).filter((i) => i.status === "active")
      : null;
    const formBodyHtml = renderPropertyFormSections({
      view,
      defs,
      isOwner: ctx.state.user.role === "owner",
      allowedKeys: core,
      mediaHostId: "ai-pf-media-flow-host",
      inventoriesList: aiInvsList,
    });

    resultsBox.hidden = false;
    resultsBox.innerHTML = `
      ${assumptionsHtml}
      ${detailsHtml}

      <div class="card ai-unparsed-card" style="margin-top:12px">
        <h3 class="section-title" style="margin-top:0">Unavailable Fields &amp; Unparsed Notes</h3>
        <p class="muted small">The following fields were not available in the post text or could not be mapped automatically. You can fill them in manually below:</p>
        ${missingHtml}
        ${unparsedHtml}
      </div>

      <details class="card ai-json-card" style="margin-top:12px" open>
        <summary><b>Parsed Application JSON (Changeable)</b> <span class="muted small">(${esc(res.model || "Gemini AI")}) &mdash; Click to view/edit raw JSON</span></summary>
        <div style="margin-top:10px;">
          <textarea id="ai-json-editor" class="code" style="width:100%;box-sizing:border-box;font-family:monospace;font-size:12px;padding:8px;border-radius:6px;" rows="10">${esc(JSON.stringify(parsedProp, null, 2))}</textarea>
          <div style="margin-top:8px;display:flex;gap:8px;">
            <button type="button" class="btn" id="ai-apply-json-btn">Apply JSON edits to form</button>
            <button type="button" class="btn" id="ai-reset-json-btn">Reset JSON to AI output</button>
          </div>
        </div>
      </details>

      <div class="card" style="margin-top:12px">
        <h3 class="section-title" style="margin-top:0">Review &amp; Complete Property Fields</h3>
        <form id="ai-pf" novalidate>${formBodyHtml}</form>
      </div>

      <div class="card ai-summary-card" id="ai-summary-card" style="margin-top:12px">
        <h3 class="section-title" style="margin-top:0">Final Summarization Before Creating Property</h3>
        <p class="ai-summary-text" dir="auto">${esc(aiSummary)}</p>
        <div id="ai-live-recap"></div>
      </div>
    `;

    const form = resultsBox.querySelector("#ai-pf");
    const liveRecap = resultsBox.querySelector("#ai-live-recap");
    const jsonEditor = resultsBox.querySelector("#ai-json-editor");
    const applyJsonBtn = resultsBox.querySelector("#ai-apply-json-btn");
    const resetJsonBtn = resultsBox.querySelector("#ai-reset-json-btn");

    mountCustomFieldWidgets(form);
    const aiMediaHost = form.querySelector("#ai-pf-media-flow-host");
    const aiMediaFlow = aiMediaHost
      ? createMediaUploadFlow({
          id: "pf-media-files",
          multiple: true,
          acceptKinds: ["image", "video"],
          onDeferredUploadClick: () => form.requestSubmit(),
        })
      : null;
    if (aiMediaHost && aiMediaFlow) aiMediaHost.appendChild(aiMediaFlow.el);
    bindThousandsInputs(form);
    const aiPriceInput = form.elements.price;
    const aiAreaInput = form.elements.area;
    const aiPpmInput = form.elements.price_per_meter;
    let aiPpmEdited = Boolean(aiPpmInput?.value.trim());
    if (aiPpmInput) {
      aiPpmInput.addEventListener("input", () => {
        aiPpmEdited = Boolean(aiPpmInput.value.trim());
      });
      const updateAiPpm = () => {
        if (aiPpmEdited) return;
        const pr = parseFormattedNumber(aiPriceInput?.value);
        const ar = parseFormattedNumber(aiAreaInput?.value);
        if (pr > 0 && ar > 0) {
          aiPpmInput.value = formatThousands(Math.round((pr / ar) * 100) / 100);
        }
      };
      aiPriceInput?.addEventListener("input", updateAiPpm);
      aiAreaInput?.addEventListener("input", updateAiPpm);
    }
    mountEgyptLocationFields(form).catch((err) => {
      console.warn("Failed to mount Egypt location fields in AI drawer", err);
    });

    const updateLiveRecap = () => {
      const getVal = (name) => (form.elements[name]?.value ?? "").trim();
      const titleVal = getVal("title") || view.title || "Untitled";
      const cityVal = localizeLocationName(getVal("city") || view.city) || translateText("Not specified", currentLanguage());
      const addrVal = localizeLocationName(getVal("address") || view.address) || translateText("Not specified", currentLanguage());
      const priceVal = getVal("price");
      const curVal = getVal("currency") || view.currency || "EGP";
      const typeVal = getVal("property_type") || view.property_type || "Not specified";
      const txVal = getVal("transaction") || view.transaction || "sale";
      const areaVal = getVal("area");
      const areaUnitVal = getVal("area_unit") || view.area_unit || "m2";
      liveRecap.innerHTML = `<dl class="facts" style="margin-top:10px">
        <dt>Title</dt><dd dir="auto">${esc(titleVal)}</dd>
        <dt>Type &amp; For</dt><dd>${esc(typeVal)} (${esc(txVal)})</dd>
        <dt>Location</dt><dd dir="auto">${esc(cityVal)} &mdash; ${esc(addrVal)}</dd>
        <dt>Price</dt><dd>${priceVal ? money(parseFormattedNumber(priceVal), curVal) : '<span class="muted">Not set</span>'}</dd>
        <dt>Area</dt><dd>${esc(areaVal ? formatArea(areaVal, areaUnitVal) : "Not set")}</dd>
        <dt>Unavailable fields noted</dt><dd>${missingFields.length}</dd>
      </dl>`;
    };

    if (applyJsonBtn && jsonEditor) {
      applyJsonBtn.onclick = () => {
        try {
          const edited = JSON.parse(jsonEditor.value);
          const setInput = (name, val) => {
            const el = form.elements[name];
            if (el) {
              if (el.type === "checkbox") el.checked = !!val;
              else el.value = el.hasAttribute("data-thousands") ? formatThousands(val ?? "") : (val ?? "");
            }
          };
          coreFields.forEach((k) => {
            if (edited[k] !== undefined) setInput(k, edited[k]);
          });
          setInput("city", edited.city);
          setInput("address", edited.address);
          const locWidget = form.querySelector("[data-egypt-location]");
          if (locWidget) {
            const govInput = locWidget.querySelector("[data-governorate]");
            const streetInput = locWidget.querySelector("[data-street]");
            const cityHidden = locWidget.querySelector("[data-city-value-input]");
            const addrHidden = locWidget.querySelector("[data-address-value-input]");
            if (govInput && edited.city) govInput.value = edited.city;
            if (cityHidden && edited.city) cityHidden.value = edited.city;
            if (streetInput && edited.address) streetInput.value = edited.address;
            if (addrHidden && edited.address) addrHidden.value = edited.address;
          }
          updateLiveRecap();
          toast("Applied JSON edits to property form.");
        } catch (err) {
          toast("Invalid JSON: " + err.message);
        }
      };
    }

    if (resetJsonBtn && jsonEditor) {
      resetJsonBtn.onclick = () => {
        jsonEditor.value = JSON.stringify(parsedProp, null, 2);
        applyJsonBtn?.click();
        toast("Reset JSON to original AI output.");
      };
    }

    const syncFormToJson = () => {
      if (!jsonEditor || document.activeElement === jsonEditor) return;
      try {
        const cur = JSON.parse(jsonEditor.value || "{}");
        const getVal = (name) => form.elements[name]?.value;
        if (getVal("title") !== undefined) cur.title = getVal("title").trim();
        if (getVal("property_type") !== undefined) cur.property_type = getVal("property_type").trim();
        if (getVal("transaction") !== undefined) cur.transaction = getVal("transaction").trim();
        const p = getVal("price");
        if (p !== undefined) cur.price = p ? parseFormattedNumber(p) : null;
        if (getVal("currency") !== undefined) cur.currency = getVal("currency").trim();
        const a = getVal("area");
        if (a !== undefined) cur.area = a ? Number(a) : null;
        if (getVal("area_unit") !== undefined) cur.area_unit = getVal("area_unit").trim();
        if (getVal("floor") !== undefined) cur.floor = getVal("floor").trim();
        if (getVal("furnishing") !== undefined) cur.furnishing = getVal("furnishing").trim();
        if (getVal("availability") !== undefined) cur.availability = getVal("availability").trim();
        const c = getVal("city");
        if (c !== undefined) cur.city = c.trim();
        const ad = getVal("address");
        if (ad !== undefined) cur.address = ad.trim();
        const descVal = getVal("description");
        if (descVal !== undefined) cur.description = descVal.trim();
        const adVal = getVal("ad");
        if (adVal !== undefined) cur.ad = adVal.trim();
        if (getVal("contact_info") !== undefined) cur.contact_info = getVal("contact_info").trim();
        jsonEditor.value = JSON.stringify(cur, null, 2);
      } catch {
        // ignore JSON serialization while typing
      }
    };

    form.addEventListener("input", () => {
      updateLiveRecap();
      syncFormToJson();
    });
    form.addEventListener("change", () => {
      updateLiveRecap();
      syncFormToJson();
    });
    updateLiveRecap();

    if (saveDraftBtn) saveDraftBtn.hidden = false;
    if (createBtn) createBtn.hidden = false;

    form.onsubmit = async (ev) => {
      ev.preventDefault();

      const body = readFields(form, core, defs.map((x) => ({ key: x.key, data_type: "text" })));
      for (const k of NUMERIC) if (body[k] === "") body[k] = null;
      let asDraft = !!ev.submitter?.hasAttribute("data-draft");
      if (asDraft) body.draft = true;
      body.custom = readFields(form, defs.map((x) => x.key), defs);
      if (form.elements.ai_enabled) {
        body.ai_enabled = form.elements.ai_enabled.checked;
        body.facebook_urls = form.elements.facebook_urls.value.split("\n").map((s) => s.trim()).filter(Boolean);
      }
      if (canPickAiInvs) {
        body.inventory_codes = [...form.querySelectorAll('input[name="inventory_codes"]:checked')].map((cb) => cb.value);
      }
      if (!asDraft && missingEssentialEntries(form, defs).length) {
        if (!await confirmDialog("Some required publishing fields (Title, Governorate, Price, or required custom fields) are missing. Save as draft instead?", "Save as draft")) return;
        asDraft = true;
        body.draft = true;
      }
      if (aiMediaFlow?.hasErrors()) {
        aiMediaFlow.el.scrollIntoView({ block: "center", behavior: "smooth" });
        return;
      }
      try {
        const saved = (await createProperty(body)).property;
        if (aiMediaFlow && aiMediaFlow.getPendingCount() > 0) {
          const upRes = await aiMediaFlow.uploadAll(propMediaUploader(saved.code));
          if (upRes.failed > 0 && !upRes.aborted) {
            toast("Property created, but some files failed to upload.");
          }
        }
        d.close();
        toast(asDraft ? "Draft saved. Only you can see it until it is published." : saved.status === "published" ? "Property created and published to all agents." : "Property created.");
        await done?.();
      } catch (e) {
        if (e instanceof ApiError && e.status !== 401 && e.status !== 403) {
          remapCustom(e);
          showFieldErrors(form, e);
        } else {
          ctx.fail(e);
        }
      }
    };
  }
}

async function openPublish(p, ctx, done) {
  const { accounts: agents } = await getPropertyAccessCandidates();
  const defs = (await loadFields()).fields;
  const editables = Object.keys(LABELS).filter((k) => k !== "ai_instructions" && k !== "title" && isCoreFieldVisible(k));
  const current = Object.fromEntries((p.access || []).map((a) => [a.account, a.editable_fields]));
  const hasExplicitAccess = (p.access || []).length > 0;
  const defaultChecked = (code) => (hasExplicitAccess ? code in current : p.status !== "published");
  const d = drawer({ title: p.status === "published" ? "Restrict Visibility & Assign Agents" : "Publish & Assign Agents", wide: true,
    body: agents.length ? `<div class="notice">Published HQ properties are <b>Visible to All Agents</b> by default. Select specific agent(s) below to restrict visibility and assign granular field editing access.</div>
      <div class="toolbar"><button type="button" class="btn small" id="vis-all">Select all agents (Visible to All)</button> <button type="button" class="btn small" id="vis-none">Clear selection</button></div>
      <form id="pu">${agents.map((a) => `
      <div class="card"><label class="check"><input type="checkbox" name="acct" value="${esc(a.code)}" ${defaultChecked(a.code) ? "checked" : ""}> <b>${esc(a.display_name)}</b> <span class="code muted">${esc(a.code)}</span></label>
      <details><summary class="muted small">Editable fields</summary>${[...editables.map((k) => [k, LABELS[k]]), ...defs.map((f) => [f.key, f.label])].map(([k, l]) =>
        `<label class="check"><input type="checkbox" data-for="${esc(a.code)}" value="${esc(k)}" ${(current[a.code] || []).includes(k) ? "checked" : ""}> ${esc(l)}</label>`).join("")}</details></div>`).join("")}</form>`
      : '<div class="empty">Create an agent account first (Accounts).</div>',
    footer: `<button class="btn" data-close>Cancel</button>${p.status === "published" ? '<button class="btn danger" id="unpub">Unpublish</button>' : ""}<button class="btn primary" id="go">${p.status === "published" ? "Save visibility" : "Publish"}</button>` });
  d.body.querySelector("#vis-all")?.addEventListener("click", () => d.body.querySelectorAll('[name="acct"]').forEach((c) => { c.checked = true; }));
  d.body.querySelector("#vis-none")?.addEventListener("click", () => d.body.querySelectorAll('[name="acct"]').forEach((c) => { c.checked = false; }));
  const collect = () => { const accts = [...d.body.querySelectorAll('[name="acct"]:checked')].map((c) => c.value);
    return { accounts: accts, editable: Object.fromEntries(accts.map((c) => [c, [...d.body.querySelectorAll(`[data-for="${c}"]:checked`)].map((x) => x.value)])) }; };
  d.el.querySelector("#go").onclick = async () => {
    try { await setPropertyAccess(p.code, collect(), { isPublished: p.status === "published" });
      d.close(); toast(p.status === "published" ? "Published. Access updated." : "Published."); done(); }
    catch (e) { toast((e.fields && Object.values(e.fields)[0]) || e.message); }
  };
  d.el.querySelector("#unpub")?.addEventListener("click", async () => {
    try { await unpublishProperty(p.code); d.close(); toast("Unpublished."); done(); } catch (e) { toast(e.message); }
  });
}

async function openHistory(p) {
  const { items } = await getPropertyHistory(p.code);
  drawer({ title: "Publication and change history", body: items.length ? `<ul class="list">${items.map((h) =>
    `<li><span><span class="code">${esc(h.action)}</span> <span class="muted small">by ${esc(h.actor_code || "system")}</span></span><span class="muted small">${esc(fmtDate(h.created_at))}</span></li>`).join("")}</ul>` : '<div class="empty">No history.</div>' });
}

export async function openFields(ctx, scope = "AAA", onChange = () => {}) {
  const d = drawer({ title: scope === "AAA" ? "HQ Inventory fields" : `Fields for inventory ${scope}`, wide: true, body: "" });
  async function draw() {
    const res = await getFields({ archived: true, scope });
    const fields = res.fields || [];
    const coreFields = res.core_fields || [];
    clearFieldCache();
    await loadFields(true);
    const isOwnerOrDev = ctx.state?.user?.role === "owner" || ctx.state?.user?.role === "developer";
    const coreSectionHtml = (scope === "AAA" && isOwnerOrDev && coreFields.length)
      ? `<h3 class="section-title" style="margin-top:0">Core property fields</h3>
        <p class="muted small">Standard built-in fields. You can customize their labels, options, and active status.</p>
        <ul class="list" style="margin-bottom:20px;">${coreFields.map((cf) => `<li>
          <span><b>${esc(cf.label)}</b> <span class="code muted">${esc(cf.key)}</span> <span class="badge">${esc(cf.data_type)}</span> ${cf.active ? '<span class="badge active">active</span>' : '<span class="badge disabled">hidden</span>'} ${cf.options?.length ? `<span class="muted small">(${cf.options.length} options)</span>` : ""}</span>
          <span class="row-actions" style="display:inline-flex;gap:6px;flex-wrap:wrap;">
            <button class="btn" data-edit-core="${esc(cf.key)}">Edit</button>
            ${!cf.locked ? `<button class="btn" data-toggle-core="${esc(cf.key)}" data-active="${cf.active}">${cf.active ? "Hide" : "Show"}</button><button class="btn danger" data-del-core="${esc(cf.key)}">Delete</button>` : ""}
          </span>
        </li>`).join("")}</ul>`
      : "";

    d.body.innerHTML = `${coreSectionHtml}
      <h3 class="section-title">Custom data fields</h3>
      <p class="muted small">Custom data fields apply to every property in this inventory and are strictly typed and validated.</p>
      <ul class="list">${fields.map((f) => `<li><span>${esc(f.label)} <span class="badge">${esc(f.data_type)}</span> ${f.required ? '<span class="badge">required</span>' : ""} ${f.private ? '<span class="badge disabled">private</span>' : ""} ${f.active ? "" : '<span class="badge disabled">hidden</span>'} ${f.options?.length ? `<span class="muted small">(${f.options.length} options)</span>` : ""}</span>
        <span class="row-actions" style="display:inline-flex;gap:6px;flex-wrap:wrap;">
          <button class="btn" data-edit-cf="${esc(f.key)}">Edit</button>
          <button class="btn" data-toggle="${esc(f.key)}" data-active="${f.active}">${f.active ? "Hide" : "Show"}</button>
          <button class="btn danger" data-del-cf="${esc(f.key)}">Delete</button>
        </span></li>`).join("") || '<li class="muted">No custom fields yet.</li>'}</ul>
      <h3 class="section-title">Add a custom field</h3><form id="nf" novalidate><div class="form-grid">${input("label", "Name")}${input("data_type", "Type", "text", { options: FIELD_TYPE_OPTIONS })}
        <div class="span" data-opts-row hidden>${input("options", "Options (one per line, for selection fields)", "", { type: "textarea", rows: 2, pills: true })}</div>${scope === "AAA" ? `<div class="span">${input("required", "Required before publishing", false, { type: "switch" })}</div><div class="span">${input("private", "Private field (only you and accounts allowed to view private fields)", false, { type: "switch" })}</div>` : ""}</div>
        <button class="btn primary">Add field</button></form>`;
    const nfForm = d.body.querySelector("#nf");
    const optsRow = nfForm?.querySelector("[data-opts-row]");
    const typeSel = nfForm?.elements?.data_type;
    const syncOptsVisibility = () => {
      if (optsRow && typeSel) optsRow.hidden = !["select", "multiselect"].includes(typeSel.value);
    };
    typeSel?.addEventListener("change", syncOptsVisibility);
    syncOptsVisibility();

    nfForm.onsubmit = async (ev) => {
      ev.preventDefault(); const f = ev.target;
      try { await createField({ scope, label: f.label.value, data_type: f.data_type.value, required: !!f.required?.checked, private: !!f.private?.checked,
        options: f.options.value.split("\n").map((s) => s.trim()).filter(Boolean) }); toast("Field added."); onChange(); draw(); } catch (e) { showFieldErrors(f, e); }
    };
    d.body.querySelectorAll("[data-toggle]").forEach((b) => (b.onclick = async () => {
      try { await updateField(b.dataset.toggle, { active: b.dataset.active !== "true" }); await loadFields(true); onChange(); draw(); } catch (e) { toast(e.message); }
    }));
    d.body.querySelectorAll("[data-del-cf]").forEach((b) => (b.onclick = async () => {
      const f = fields.find((x) => x.key === b.dataset.delCf);
      const lbl = f?.label || b.dataset.delCf;
      if (!await confirmDialog(`Delete ${lbl}? Stored values for this field will be permanently removed.`, "Delete")) return;
      try {
        await deleteField(b.dataset.delCf, { permanent: true });
        toast("Field deleted.");
        await loadFields(true);
        onChange();
        await draw();
      } catch (e) { toast(e.message); }
    }));
    d.body.querySelectorAll("[data-edit-cf]").forEach((b) => (b.onclick = () => {
      const f = fields.find((x) => x.key === b.dataset.editCf);
      if (f) editCustomFieldModal(f);
    }));
    d.body.querySelectorAll("[data-toggle-core]").forEach((b) => (b.onclick = async () => {
      try {
        await updateCoreField(b.dataset.toggleCore, { active: b.dataset.active !== "true" });
        await loadFields(true);
        onChange();
        await draw();
      } catch (e) { toast(e.message); }
    }));
    d.body.querySelectorAll("[data-del-core]").forEach((b) => (b.onclick = async () => {
      const cf = coreFields.find((x) => x.key === b.dataset.delCore);
      const lbl = cf?.label || b.dataset.delCore;
      if (!await confirmDialog(`Delete ${lbl}? This field will be permanently removed from forms, tables, and filters.`, "Delete")) return;
      try {
        await deleteCoreField(b.dataset.delCore);
        toast("Core field deleted.");
        await loadFields(true);
        onChange();
        await draw();
      } catch (e) { toast(e.message); }
    }));
    d.body.querySelectorAll("[data-edit-core]").forEach((b) => (b.onclick = () => {
      const cf = coreFields.find((x) => x.key === b.dataset.editCore);
      if (cf) editCoreFieldModal(cf);
    }));

    function editCustomFieldModal(f) {
      const hasOptions = ["select", "multiselect"].includes(f.data_type);
      const cd = drawer({
        title: `Edit field: ${esc(f.label)} (${esc(f.key)})`,
        body: `
          <form id="custom-field-edit-form" novalidate>
            ${input("label", "Field label", f.label)}
            ${input("active", "Active (visible in property forms and filters)", f.active, { type: "switch" })}
            ${scope === "AAA" ? input("required", "Required before publishing", f.required, { type: "switch" }) : ""}
            ${scope === "AAA" ? input("private", "Private field (only you and accounts allowed to view private fields)", f.private, { type: "switch" }) : ""}
            ${hasOptions ? input("options", "Options (one per line, for selection fields)", (f.options || []).join("\n"), { type: "textarea", rows: 4, pills: true, hint: "For dropdown choices, enter one option per line." }) : ""}
            <div class="toolbar" style="margin-top:16px;justify-content:flex-end">
              <button type="submit" class="btn primary">Save field</button>
            </div>
          </form>
        `
      });
      cd.body.querySelector("#custom-field-edit-form").onsubmit = async (ev) => {
        ev.preventDefault();
        const formEl = ev.target;
        const body = { label: formEl.label.value.trim(), active: !!formEl.active?.checked };
        if (formEl.required) body.required = !!formEl.required.checked;
        if (formEl.private) body.private = !!formEl.private.checked;
        if (hasOptions && formEl.options) {
          body.options = formEl.options.value.split("\n").map((s) => s.trim()).filter(Boolean);
        }
        try {
          await updateField(f.key, body);
          toast("Saved.");
          cd.close();
          await loadFields(true);
          onChange();
          await draw();
        } catch (e) {
          showFieldErrors(formEl, e);
        }
      };
    }

    function editCoreFieldModal(cf) {
      const isChoice = ["select", "currency", "text"].includes(cf.data_type) && ((cf.options && cf.options.length > 0) || ["transaction", "availability", "furnishing", "area_unit", "currency"].includes(cf.key));
      const cd = drawer({
        title: `Edit core field: ${esc(cf.label)} (${esc(cf.key)})`,
        body: `
          <form id="core-field-edit-form" novalidate>
            ${input("label", "Field label", cf.label)}
            ${!cf.locked ? input("active", "Active (visible in property forms and filters)", cf.active, { type: "switch" }) : '<p class="muted small">This field is essential and cannot be hidden.</p>'}
            ${isChoice ? input("options", "Dropdown choices (one per line)", (cf.options || []).join("\n"), { type: "textarea", rows: 4, pills: true, hint: "For dropdown choices, enter one option per line." }) : ""}
            <div class="toolbar" style="margin-top:16px;justify-content:flex-end">
              <button type="submit" class="btn primary">Save core field</button>
            </div>
          </form>
        `
      });
      cd.body.querySelector("#core-field-edit-form").onsubmit = async (ev) => {
        ev.preventDefault();
        const f = ev.target;
        const body = { label: f.label.value.trim() };
        if (!cf.locked && f.active) body.active = f.active.checked;
        if (f.options) {
          body.options = f.options.value.split("\n").map((s) => s.trim()).filter(Boolean);
        }
        try {
          await updateCoreField(cf.key, body);
          toast("Core field updated.");
          cd.close();
          await loadFields(true);
          onChange();
          await draw();
        } catch (e) {
          showFieldErrors(f, e);
        }
      };
    }
  }
  await draw();
}

const OVERRIDE_FIELDS = [["price", "Price", "number"], ["availability", "Availability", "select", [["", "Use HQ Inventory value"], "available", "reserved", "sold", "rented", "unavailable"]], ["area", "Area", "number"], ["floor", "Floor", "text"], ["description", "Description", "textarea"]];

const defaultInvColor = () => {
  if (typeof getComputedStyle !== "function" || typeof document === "undefined" || !document.documentElement) return "";
  const val = getComputedStyle(document.documentElement).getPropertyValue("--accent-solid").trim();
  return /^#[0-9a-fA-F]{6}$/.test(val) ? val : "";
};
const inkOn = (hex) => {
  if (!/^#[0-9a-fA-F]{6}$/.test(hex || "")) return "var(--accent-on)";
  const c = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255).map((v) => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4));
  return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2] > 0.4 ? "var(--on-light)" : "var(--on-dark)";
};
const tint = (i) => {
  const color = i.color || defaultInvColor();
  return color ? `data-inv-color="${esc(color)}"` : "";
};
const applyInventoryTints = (root) => root.querySelectorAll("[data-inv-color]").forEach((el) => {
  const color = el.dataset.invColor;
  if (!/^#[0-9a-f]{6}$/i.test(color)) return;
  el.style.setProperty("--inv", color);
  el.style.setProperty("--inv-ink", inkOn(color));
});

export async function renderInventories(el, ctx, param) {
  const user = ctx.state.user;
  const invs = (await getInventories()).inventories;
  const canCreate = user.role === "owner";
  const { pathPart, params: initParams } = readInitialRouteParams(param, { routeId: "inventories" });
  const [inventoryCode, entryCode] = (pathPart || "").split("/");
  const current = inventoryCode && invs.find((i) => i.code === inventoryCode);
  if (!current) return overview();

  function overview() {
    const lang = currentLanguage();
    const deleteInventoryAction = async (inv) => {
      if (!await confirmDialog(`Delete inventory "${inv.name}" (${inv.code})? Properties in the HQ Inventory are not deleted.`, "Delete inventory")) return;
      try {
        await deleteInventory(inv.code);
        toast("Inventory deleted.");
        await renderInventories(el, ctx, "");
      } catch (err) {
        if (!ctx.fail(err)) toast(err.message);
      }
    };
    const canAssignInv = !isOffline() && has(user, "properties.assign");
    const openCreateInv = () => inventoryForm("New inventory", { name: "", color: defaultInvColor() },
      async (v) => {
        const r = await createInventory(v);
        const targetHash = "#inventories/" + r.inventory.code;
        if (location.hash === targetHash) await renderInventories(el, ctx, r.inventory.code);
        else location.hash = targetHash;
      });
    const openInvCardMenu = (ev, inv) => {
      const canManage = user.role === "owner";
      showContextMenu(ev, {
        header: { title: inv.name, code: inv.code },
        items: [
          { label: "Open", icon: "open", onSelect: () => { location.hash = "#inventories/" + inv.code; } },
          {
            label: "Assign",
            icon: "users",
            hidden: !canAssignInv,
            onSelect: async () => {
              try {
                const codes = new Set();
                let page = 1;
                let total = 0;
                let perPage = 100;
                do {
                  const res = await getInventoryEntries(inv.code, { page, per_page: perPage });
                  total = Number(res?.total || 0);
                  perPage = Number(res?.per_page || perPage);
                  for (const entry of res?.items || []) {
                    const code = entry?.central?.code || entry?.central_code;
                    if (code) codes.add(String(code));
                  }
                  page += 1;
                } while ((page - 1) * perPage < total);
                if (!codes.size) {
                  toast(translateText("This inventory has no assignable properties.", currentLanguage()));
                  return;
                }
                await useAssignProperties(ctx, { propertyIds: [...codes] });
              } catch (err) {
                if (!ctx.fail(err)) toast(err.message);
              }
            },
          },
          {
            label: "Edit name & colour",
            icon: "edit",
            hidden: !canManage,
            onSelect: () => inventoryForm("Edit inventory", inv, async (v) => {
              await updateInventory(inv.code, v);
              toast("Inventory updated.");
              await renderInventories(el, ctx, param);
            }),
          },
          { type: "separator", hidden: !canManage },
          {
            label: "Delete",
            icon: "trash",
            danger: true,
            hidden: !canManage,
            onSelect: () => deleteInventoryAction(inv),
          },
        ],
      });
    };
    el.innerHTML = `<div class="page-head"><h2>Inventories</h2>${canCreate ? '<button class="btn primary" id="new-inv">New inventory</button>' : ""}</div>
      ${invs.length ? `<div class="inv-grid">${invs.map((i) => `<div class="inv-card-wrap"><a class="inv-card" data-inv-code="${esc(i.code)}" href="#inventories/${esc(i.code)}" ${tint(i)}>
        <span class="inv-name" dir="auto"><span class="inv-dot" aria-hidden="true"></span><span>${esc(i.name)}</span></span>
        <span class="inv-count">${i.entries}<small> propert${i.entries === 1 ? "y" : "ies"}</small></span>
        <span class="inv-meta"><span class="code">${esc(i.code)}</span>${user.role === "owner" ? ` &middot; ${esc(i.account)}` : ""}</span></a><button type="button" class="btn ghost small inv-card-menu-btn" data-inv-menu="${esc(i.code)}" aria-haspopup="menu" aria-label="${esc(translateText("More actions", lang))}" title="${esc(translateText("More actions", lang))}">&#8942;</button></div>`).join("")}</div>`
        : `<div class="card"><div class="empty">${canCreate ? 'You have no inventories yet. Create one with "New inventory".' : "You do not have an inventory. Ask the owner to enable inventories for your account."}</div></div>`}`;
    applyInventoryTints(el);
    el.querySelectorAll("[data-inv-menu]").forEach((btn) => {
      btn.addEventListener("click", (ev) => {
        ev.preventDefault();
        ev.stopPropagation();
        const inv = invs.find((x) => x.code === btn.dataset.invMenu);
        if (inv) openInvCardMenu(ev, inv);
      });
    });
    el.querySelector("#new-inv")?.addEventListener("click", openCreateInv);
    const invContainer = el.querySelector(".inv-grid, .card");
    if (invContainer) {
      invContainer.oncontextmenu = (ev) => {
        const card = ev.target.closest(".inv-card-wrap")?.querySelector(".inv-card[data-inv-code]") || ev.target.closest(".inv-card[data-inv-code]");
        const inv = card ? invs.find((x) => x.code === card.dataset.invCode) : null;
        if (!inv) {
          if (!canCreate) return;
          showContextMenu(ev, { items: [{ label: "New inventory", icon: "plus", onSelect: openCreateInv }] });
          return;
        }
        openInvCardMenu(ev, inv);
      };
    }
  }

  const inv = current;
  const owner = user.role === "owner";
  const own = inv.account === user.code || owner;
  const opt = await getPropertyFilterOptions(), pair = (a) => a.map((v) => [v, v]);
  const locations = await countedLocationFilters(opt);
  let hqDefs = (await loadFields()).fields || [];
  let invDefs = [];
  try { invDefs = (await getFields({ scope: inv.code })).fields || []; } catch { invDefs = []; }
  const mediaByEntry = new Map();
  const canLink = has(user, "inventory.manage_entries");
  const canRemoveEntry = owner || has(user, "inventory.manage_entries");
  const canDeleteFromBothPerm = owner || (has(user, "property.delete_hq") && has(user, "inventory.manage_entries"));
  const canManageInv = owner;
  const canAssign = !isOffline() && has(user, "properties.assign");

  const invCols = [
    ["assigned", "Assigned"], ["code", "Entry ID"], ["title", "Title"], ["city", "Governorate"], ["address", "Address"],
    ["property_type", "Type"], ["transaction", "Transaction"], ["price", "Price (EGP)"],
    ["price_per_meter", "Price/m² (EGP)"], ["down_payment", "Down payment (EGP)"],
    ["installments_years", "Installment (yrs)"], ["delivery_year", "Delivery year"],
    ["area", "Area"], ["floor", "Floor"], ["furnishing", "Furnishing"],
    ["availability", "Availability"], ["description", "Description"], ["contact_info", "Contact"],
    ["media", "Image"],
    ...hqDefs.map((f) => [f.key, f.label]),
    ...invDefs.map((f) => [f.key, f.label]),
  ];
  const columns = [
    buildAssignedColumn(user, (e) => e?.assigned_state || e?.central?.assigned_state),
    {
      key: "code",
      label: "Entry ID",
      priority: 1,
      className: "cell-code cell-tertiary",
      compact: true,
      sortable: INV_SORTABLE_COLS.has("code"),
      render: (e, rCtx) => (rCtx?.mobile ? e.code : ({ html: formatCodeCell(e.code), text: e.code })),
    },
    {
      key: "title",
      label: "Title",
      priority: 1,
      primary: true,
      sortable: INV_SORTABLE_COLS.has("title"),
      render: (e, rCtx) => {
        const c = e.central;
        const base = c ? c.title : e.title || "";
        return rCtx?.mobile
          ? `${base}${e.access_lost ? " (No longer shared)" : ""}`
          : ({ html: `${esc(base)}${e.access_lost ? ' <span class="badge disabled">No longer shared</span>' : ""}`, text: base });
      },
    },
    {
      key: "city",
      label: COLS.city,
      priority: 2,
      className: "cell-tertiary",
      sortable: INV_SORTABLE_COLS.has("city"),
      render: (e) => localizeLocationName(e.central?.city || e.private_fields?.City || ""),
    },
    {
      key: "address",
      label: COLS.address,
      priority: 3,
      defaultVisible: false,
      render: (e) => localizeLocationName(e.central?.address || e.private_fields?.Address || ""),
    },
    {
      key: "property_type",
      label: COLS.property_type,
      priority: 3,
      className: "cell-secondary",
      compact: true,
      defaultVisible: false,
      render: (e) => formatPropertyType(e.central?.property_type),
    },
    {
      key: "transaction",
      label: COLS.transaction,
      priority: 3,
      compact: true,
      defaultVisible: false,
      render: (e) => {
        const tx = e.central?.transaction;
        return tx ? translateText(tx === "sale" ? "For sale" : tx === "rent" ? "For rent" : tx, currentLanguage()) : "";
      },
    },
    {
      key: "price",
      label: COLS.price,
      priority: 2,
      primary: true,
      className: "cell-price",
      numeric: true,
      sortable: INV_SORTABLE_COLS.has("price"),
      render: (e, rCtx) => {
        const c = e.central, ov = e.overrides || {};
        const amt = tableMoney(ov.price ?? c?.price, c?.currency, Boolean(rCtx?.detail));
        if (!amt) return "";
        return rCtx?.mobile
          ? `${amt}${ov.price != null ? " (your value)" : ""}`
          : ({ html: `${amt}${ov.price != null ? ' <span class="badge">your value</span>' : ""}`, text: amt });
      },
    },
    { key: "price_per_meter", label: COLS.price_per_meter, priority: 3, className: "cell-secondary", numeric: true, defaultVisible: false, render: (e, rCtx) => tableMoney(e.central?.price_per_meter, e.central?.currency, Boolean(rCtx?.detail)) },
    { key: "down_payment", label: COLS.down_payment, priority: 3, className: "cell-secondary", numeric: true, defaultVisible: false, render: (e, rCtx) => tableMoney(e.central?.down_payment, e.central?.currency, Boolean(rCtx?.detail)) },
    { key: "installments_years", label: COLS.installments_years, priority: 3, numeric: true, defaultVisible: false, render: (e) => (e.central?.installments_years != null ? Number(e.central.installments_years).toLocaleString("en-US") : "") },
    { key: "delivery_year", label: COLS.delivery_year, priority: 3, compact: true, defaultVisible: false, render: (e) => e.central?.delivery_year || "" },
    { key: "area", label: COLS.area, priority: 3, className: "cell-secondary", numeric: true, defaultVisible: false, render: (e) => formatArea((e.overrides || {}).area ?? e.central?.area, e.central?.area_unit) },
    { key: "floor", label: COLS.floor, priority: 3, compact: true, defaultVisible: false, render: (e) => (e.overrides || {}).floor ?? e.central?.floor ?? "" },
    {
      key: "furnishing",
      label: COLS.furnishing,
      priority: 3,
      compact: true,
      defaultVisible: false,
      render: (e) => (e.central?.furnishing ? translateText(e.central.furnishing, currentLanguage()) : ""),
    },
    {
      key: "availability",
      label: COLS.availability,
      priority: 2,
      mobileBadge: true,
      compact: true,
      render: (e) => {
        const avail = (e.overrides || {}).availability || e.central?.availability || "";
        return avail ? ({ badge: avail, variant: avail === "available" ? "success" : "default", badgeClass: avail, text: avail }) : "";
      },
    },
    { key: "description", label: COLS.description, priority: 3, defaultVisible: false, render: (e) => (e.overrides || {}).description ?? e.central?.description ?? "" },
    { key: "contact_info", label: COLS.contact_info, priority: 3, defaultVisible: false, render: (e) => e.central?.contact_info || "" },
    {
      key: "media",
      label: COLS.media,
      priority: 3,
      media: true,
      render: (e) => {
        const mItems = mediaByEntry.get(e.code) || [];
        return { html: renderMediaCell(mItems), text: mItems.length ? `${mItems.length} file(s)` : "" };
      },
    },
    ...buildCustomFieldColumns(hqDefs, (e) => e.central?.custom),
    ...buildCustomFieldColumns(invDefs.filter((f) => !hqDefs.some((h) => h.key === f.key)), (e) => e.custom),
  ].filter((c) => !CORE_MANAGED_KEYS.has(c.key) || isCoreFieldVisible(c.key));

  el.innerHTML = `<div class="page-head"><div class="inv-head" ${tint(inv)}><a class="btn" href="#inventories">&larr; All inventories</a>
      <span class="inv-pill"><span class="inv-dot" aria-hidden="true"></span><b dir="auto">${esc(inv.name)}</b> <span class="code">${esc(inv.code)}</span></span></div></div>
    <div id="dt-entry-host"></div>`;
  applyInventoryTints(el);

  const actionsEl = document.createElement("div");
  actionsEl.innerHTML = `${canLink ? '<button class="btn primary" id="link" type="button">Add from HQ Inventory</button> ' : ""}${
    canManageInv ? '<button class="btn" id="fields" type="button">Fields</button> <button class="btn" id="edit" type="button">Edit name &amp; colour</button> <button class="btn danger" id="del-inv" type="button">Delete inventory</button>' : ""}`;

  const inlineFiltersBox = document.createElement("div");
  const filtersBox = document.createElement("div");
  filtersBox.className = "filters";
  filtersBox.id = "filters";

  let filters = null;
  let state = null;
  let syncingFromUrl = false;
  let didInitialLoad = false;

  const syncUrl = ({ replace = false } = {}) => {
    if (syncingFromUrl || !state) return;
    const isFirst = !didInitialLoad;
    didInitialLoad = true;
    const qs = filters ? filters.params() : new URLSearchParams();
    const snap = state.get();
    if (snap.query) qs.set("q", snap.query);
    const sortStr = serializeSortParam(snap.sorts);
    if (sortStr) qs.set("sort", sortStr);
    if (snap.page > 1) qs.set("page", String(snap.page));
    syncRouteUrl("inventories", inv.code, qs, { replace: replace || isFirst });
  };

  const qProxy = {
    page: 1,
    get sorts() { return state ? state.get().sorts : []; },
    set sorts(v) {
      if (!state) return;
      if (!v || !v.length) state.clearSort();
      else state.syncFromUrl({ query: state.get().query, sorts: v, page: 1 });
    },
  };

  const defaultInvCols = ["code", "title", "city", "price", "availability", "media"].filter((k) => columns.some((c) => c.key === k));
  state = createDataTableState({
    columns,
    rowKey: (e) => e.code,
    storageKey: `mm.cols.inventory.${inv.code}`,
    defaultVisibleCols: defaultInvCols,
    initialQuery: initParams.get("q") || "",
    initialSorts: parseSortParam(initParams.get("sort")),
    initialPage: Number(initParams.get("page")) || 1,
    multiSort: true,
    pageSize: 25,
    fetchData: async ({ query, sorts, page }) => {
      syncUrl();
      filters?.refreshChips?.();
      const qs = filters ? filters.params() : new URLSearchParams();
      qs.set("q", query || "");
      qs.set("page", String(page));
      applySortParam(qs, { sorts });
      const [d, fieldRes] = await Promise.all([getInventoryEntries(inv.code, qs), loadFields(true)]);
      hqDefs = fieldRes?.fields || hqDefs;
      for (const e of d.items) {
        mediaByEntry.set(e.code, collectPropertyMedia(e.central, hqDefs, e, invDefs));
      }
      return {
        items: d.items || [],
        total: d.total ?? (d.items || []).length,
        page: d.page ?? page,
        perPage: d.per_page ?? 25,
      };
    },
  });

  filters = mountFilters(
    filtersBox,
    [
      { key: "city", label: "Governorate", type: "multiselect", primary: true, options: locations.governorates },
      { key: "property_type", label: "Type", type: "multiselect", primary: true, options: propertyTypeFilterOptions(opt.property_types) },
      { key: "availability", label: "Availability", type: "multiselect", primary: true, options: pair(opt.availability) },
      { key: "date", label: "Date added", type: "daterange", minKey: "date_from", maxKey: "date_to", primary: true },
      { key: "assigned", label: "Assigned", type: "select", primary: false, options: [["assigned", "Assigned"], ["unassigned", "Not assigned"]] },
      ...(Array.isArray(opt.assigned_agents) && opt.assigned_agents.length ? [{ key: "assigned_agent", label: "Assigned agent", type: "multiselect", primary: false, options: opt.assigned_agents.map((a) => [a.code, a.name]) }] : []),
      { key: "district", label: "District", type: "multiselect", primary: false, dependsOn: "city", options: (fState) => locations.districtsFor(fState.city) },
      { key: "price", label: "Price", type: "range", minKey: "min_price", maxKey: "max_price", formatThousands: true, primary: false },
      { key: "title", label: "Title", type: "text", primary: false },
    ],
    () => state.load({ targetPage: 1 }),
    { q: qProxy, labels: Object.fromEntries(invCols) },
    { maxInline: 4, inlineHostEl: inlineFiltersBox, initialParams: initParams },
  );

  let assignInvBtn = null;
  if (canAssign) {
    assignInvBtn = document.createElement("button");
    assignInvBtn.type = "button";
    assignInvBtn.id = "assign-inv-props-btn";
    assignInvBtn.className = "btn small dt-assign-btn";
    assignInvBtn.textContent = translateText("Assign", currentLanguage());
    assignInvBtn.onclick = () => {
      const snap = state.get();
      const selectedRows = (snap.items || []).filter((e) => snap.selectedKeys.has(e.code));
      const propCodes = selectedRows.map((e) => e.central?.code || e.central_code).filter(Boolean);
      useAssignProperties(ctx, { propertyIds: propCodes, onDone: () => state.reload() });
    };
  }

  const dt = createDataTable({
    state,
    columns,
    rowKey: (e) => e.code,
    rowClass: (e) => (e.central ? rowClass(e.central) : "clickable"),
    rowAttrs: (e) => ({ "data-entry": e.code }),
    ariaLabel: inv.name || "Inventory",
    searchInputId: "q",
    searchPlaceholder: "Search this inventory",
    headerActionsEl: actionsEl.children.length ? actionsEl : null,
    filterBarActionsEl: assignInvBtn,
    filtersHostEl: filtersBox,
    inlineFiltersHostEl: inlineFiltersBox,
    hasSecondaryFilters: () => filters.hasSecondary(),
    secondaryFilterCount: () => filters.getCounts().secondary,
    externalFilterCount: () => filters.getCounts().total,
    onResetFilters: () => filters.clearAll({ silent: true }),
    columnToggle: true,
    paginationMode: "pages",
    emptyMessage: "This inventory is empty. Add a property from the HQ Inventory.",
    emptyActionLabel: canLink ? "Add from HQ Inventory" : "",
    onEmptyAction: canLink ? () => openLink(inv, ctx, () => state.reload()) : null,
    mobileThumbnail: (e) => mediaByEntry.get(e.code) || [],
    onMediaClick: (idx, row) => {
      const items = row ? mediaByEntry.get(row.code) : null;
      if (items?.length) openMediaPlayer(items, idx);
    },
    bulkActions: (canRemoveEntry || canAssign) ? [
      ...(canAssign ? [{
        key: "assign",
        label: "Assign",
        variant: "primary",
        onClick: async (rows, s) => {
          const codes = rows.map((entry) => entry.central?.code || entry.central_code).filter(Boolean);
          await useAssignProperties(ctx, {
            propertyIds: codes,
            onDone: async () => {
              s.clearSelection();
              await state.reload();
            },
          });
        },
      }] : []),
      ...(canRemoveEntry ? [{
        key: "remove",
        label: "Delete from inventory",
        variant: "destructive",
        onClick: async (rows, s) => {
          if (!await confirmDialog(`Delete ${rows.length} selected from this inventory? HQ Inventory properties are kept.`, "Delete from inventory")) return;
          try {
            await Promise.all(rows.map((entry) => apiDeleteInventoryEntry(entry.code)));
            toast("Deleted from inventory.");
            s.clearSelection();
            await state.reload();
          } catch (err) { if (!ctx.fail(err)) toast(err.message); }
        },
      }] : []),
    ] : [],
    rowActions: (entry) => {
      const central = entry?.central;
      const canEditCentral = Boolean(central?.code && (owner || (central.created_by_code === user?.code && has(user, "property.add_hq"))));
      const canDeleteBoth = Boolean(central?.code && !entry?.access_lost && canDeleteFromBothPerm);
      return [
        {
          label: "View entry",
          icon: "open",
          variant: "primary",
          onClick: (row, closeSheet) => {
            closeSheet?.();
            openEntry(row, ctx, () => state.reload(), inv.code);
          },
        },
        {
          label: "Assign",
          icon: "users",
          hidden: !(canAssign && central?.code),
          onClick: (row, closeSheet) => {
            closeSheet?.();
            if (!row.central?.code) return;
            useAssignProperties(ctx, { propertyIds: [row.central.code], onDone: () => state.reload() });
          },
        },
        {
          label: "Forward",
          icon: "send",
          hidden: !(central?.code && has(user, "whatsapp.view_assigned")),
          onClick: (row, closeSheet) => {
            closeSheet?.();
            if (!row.central?.code) return;
            openFullProperty(row.central, ctx, (full) => openForwardPropertyDialog(full, ctx));
          },
        },
        {
          label: "Edit property",
          icon: "edit",
          hidden: !canEditCentral,
          onClick: (row, closeSheet) => {
            closeSheet?.();
            if (!row.central?.code) return;
            openFullProperty(row.central, ctx, (full) => openForm(full, ctx, () => state.reload()));
          },
        },
        {
          label: "Delete from inventory",
          icon: "trash",
          danger: true,
          hidden: !canRemoveEntry,
          onClick: async (row, closeSheet) => {
            await deleteInventoryEntry(row, ctx, async () => {
              closeSheet?.();
              await state.reload();
            });
          },
        },
        {
          label: "Delete from inventory and HQ inventory",
          icon: "trash",
          danger: true,
          hidden: !canDeleteBoth,
          onClick: async (row, closeSheet) => {
            await deleteInventoryAndHqProperty(row.central, ctx, async () => {
              closeSheet?.();
              await state.reload();
            });
          },
        },
      ];
    },
    onRowClick: (e) => openEntry(e, ctx, () => state.reload(), inv.code),
    mobileTapOpensDetailSheet: false,
    mobileAccordion: true,
    onRowContextMenu: (ev, entry, colMeta) => {
      if (!entry) {
        if (!canLink && !canManageInv) return;
        showContextMenu(ev, {
          header: { title: inv.name, code: inv.code },
          items: [
            { label: "Add from HQ Inventory", icon: "plus", hidden: !canLink, onSelect: () => openLink(inv, ctx, () => state.reload()) },
            {
              label: "Edit name & colour",
              icon: "edit",
              hidden: !canManageInv,
              onSelect: () => inventoryForm("Edit inventory", inv, async (v) => {
                await updateInventory(inv.code, v);
                toast("Inventory updated.");
                await renderInventories(el, ctx, param);
              }),
            },
          ],
        });
        return;
      }
      const central = entry.central;
      const canMakePrivate = Boolean(owner && central?.code && central?.status === "published");
      const canDeleteBoth = Boolean(central?.code && !entry.access_lost && canDeleteFromBothPerm);
      showContextMenu(ev, {
        header: { title: central?.title || entry.title || entry.code, code: entry.code },
        items: [
          { label: "View entry", icon: "open", onSelect: () => openEntry(entry, ctx, () => state.reload(), inv.code) },
          {
            label: "Assign",
            icon: "users",
            hidden: !(canAssign && central?.code),
            onSelect: () => {
              const snap = state.get();
              const sel = snap.selectedKeys;
              const targetCodes = sel && sel.size > 1 && sel.has(entry.code)
                ? (snap.items || []).filter((e) => sel.has(e.code)).map((e) => e.central?.code || e.central_code).filter(Boolean)
                : [central.code];
              useAssignProperties(ctx, { propertyIds: targetCodes, onDone: () => state.reload() });
            },
          },
          { label: "Forward", icon: "send", hidden: !(central?.code && has(user, "whatsapp.view_assigned")), onSelect: () => openFullProperty(central, ctx, (full) => openForwardPropertyDialog(full, ctx)) },
          { label: "Add from HQ Inventory", icon: "plus", hint: "Choose HQ", hidden: !canLink, onSelect: () => openLink(inv, ctx, () => state.reload()) },
          { label: "Hide column", hint: colMeta?.colLabel || "", icon: "columns", hidden: !colMeta?.canHideCol, onSelect: () => colMeta?.hideColumn?.() },
          {
            label: "Make private",
            hint: "Hide for all",
            icon: "shield",
            hidden: !canMakePrivate,
            onSelect: async () => {
              if (!await confirmDialog(`Make ${central.title} private? Agents will no longer see it.`, "Make private")) return;
              try {
                await unpublishProperty(central.code);
                toast("Property is now private.");
                await state.reload();
              } catch (err) { if (!ctx.fail(err)) toast(err.message); }
            },
          },
          { type: "separator", hidden: !(canRemoveEntry || canDeleteBoth) },
          {
            label: "Delete from inventory",
            icon: "trash",
            danger: true,
            hidden: !canRemoveEntry,
            onSelect: () => deleteInventoryEntry(entry, ctx, () => state.reload()),
          },
          {
            label: "Delete from inventory and HQ inventory",
            icon: "trash",
            danger: true,
            hidden: !canDeleteBoth,
            onSelect: () => deleteInventoryAndHqProperty(central, ctx, () => state.reload()),
          },
        ],
      });
    },
  });

  el.querySelector("#dt-entry-host").replaceChildren(dt.el);

  actionsEl.querySelector("#fields")?.addEventListener("click", () => openFields(ctx, inv.code, async () => {
    try { invDefs = (await getFields({ scope: inv.code })).fields || []; } catch { /* ignore */ }
    state.reload();
  }));
  actionsEl.querySelector("#del-inv")?.addEventListener("click", async () => {
    if (!await confirmDialog(`Delete inventory "${inv.name}" (${inv.code})? Properties in the HQ Inventory are not deleted.`, "Delete inventory")) return;
    try {
      await deleteInventory(inv.code);
      toast("Inventory deleted.");
      location.hash = "#inventories";
    } catch (err) { if (!ctx.fail(err)) toast(err.message); }
  });
  actionsEl.querySelector("#edit")?.addEventListener("click", () => inventoryForm("Edit inventory", inv, async (v) => {
    await updateInventory(inv.code, v);
    toast("Inventory updated.");
    await renderInventories(el, ctx, param);
  }));
  actionsEl.querySelector("#link")?.addEventListener("click", () => openLink(inv, ctx, () => state.reload()));

  const onMutated = (ev) => {
    if (!document.body.contains(dt.el)) {
      window.removeEventListener("mm:data-mutated", onMutated);
      return;
    }
    const p = ev.detail?.path || "";
    if (p.startsWith("/properties") || p.startsWith("/media") || p.startsWith("/fields")) {
      state.reload();
    }
  };
  window.addEventListener("mm:data-mutated", onMutated);

  const invHead = el.querySelector(".inv-head");
  if (invHead && (canLink || canManageInv)) {
    invHead.oncontextmenu = (ev) => {
      showContextMenu(ev, {
        header: { title: inv.name, code: inv.code },
        items: [
          { label: "Add from HQ Inventory", icon: "plus", hidden: !canLink, onSelect: () => openLink(inv, ctx, () => state.reload()) },
          {
            label: "Edit name & colour",
            icon: "edit",
            hidden: !canManageInv,
            onSelect: () => inventoryForm("Edit inventory", inv, async (v) => {
              await updateInventory(inv.code, v);
              toast("Inventory updated.");
              await renderInventories(el, ctx, param);
            }),
          },
          { type: "separator", hidden: !canManageInv },
          {
            label: "Delete inventory",
            icon: "trash",
            danger: true,
            hidden: !canManageInv,
            onSelect: async () => {
              if (!await confirmDialog(`Delete inventory "${inv.name}" (${inv.code})? Properties in the HQ Inventory are not deleted.`, "Delete inventory")) return;
              try {
                await deleteInventory(inv.code);
                toast("Inventory deleted.");
                await renderInventories(el, ctx, "");
              } catch (err) {
                if (!ctx.fail(err)) toast(err.message);
              }
            },
          },
        ],
      });
    };
  }

  const onRouteQueryChange = (ev) => {
    if (ev.detail?.routeId !== "inventories" || ev.detail?.pathPart !== inv.code || !el.isConnected) return;
    const nextParams = ev.detail.params || new URLSearchParams();
    syncingFromUrl = true;
    filters.setParams(nextParams, { silent: true });
    state.syncFromUrl({
      query: nextParams.get("q") || "",
      sorts: parseSortParam(nextParams.get("sort")),
      page: Number(nextParams.get("page")) || 1,
    }).finally(() => {
      syncingFromUrl = false;
    });
  };
  window.addEventListener("mm:route-query-change", onRouteQueryChange);

  window.addEventListener("mm:before-route-leave", () => {
    window.removeEventListener("mm:data-mutated", onMutated);
    window.removeEventListener("mm:route-query-change", onRouteQueryChange);
    filters.destroy();
    dt.destroy();
    state.destroy();
  }, { once: true });

  await state.load();
  didInitialLoad = true;
  if (entryCode) {
    try {
      const entries = await getInventoryEntries(inv.code, { q: entryCode, per_page: 25 });
      const entry = entries.items.find((item) => item.code === entryCode);
      if (entry) openEntry(entry, ctx, () => state.reload(), inv.code);
    } catch (e) { ctx.fail(e); }
  }
}

function inventoryForm(title, v, save) {
  const d = drawer({ title, body: `<form id="np" novalidate>${input("name", "Name", v.name)}${input("color", "Colour", v.color || defaultInvColor(), { type: "color" })}</form>`,
    footer: '<button class="btn" data-close>Cancel</button><button class="btn primary" form="np">Save</button>' });
  d.body.querySelector("#np").onsubmit = async (ev) => { ev.preventDefault(); try { await save({ name: ev.target.name.value, color: ev.target.color.value }); d.close(); } catch (e) { showFieldErrors(ev.target, e); } };
}

async function openLink(inv, ctx, done) {
  const d = drawer({ title: "Add from the HQ Inventory", wide: true, body: '<div class="toolbar"><input type="search" id="s" placeholder="Search published properties" aria-label="Search published properties"></div><div class="card filters" id="hq-filters"></div><div id="res"></div><div class="pager" id="hq-pager"></div>' });
  const options = await getPropertyFilterOptions();
  const locations = await countedLocationFilters(options);
  const pair = (values) => values.map((value) => [value, value]);
  let page = 1;
  const filters = mountFilters(d.body.querySelector("#hq-filters"), [
    { key: "city", label: "Governorate", type: "multiselect", primary: true, options: locations.governorates },
    { key: "property_type", label: "Type", type: "multiselect", primary: true, options: propertyTypeFilterOptions(options.property_types) },
    { key: "availability", label: "Availability", type: "multipills", primary: false, options: pair(options.availability) },
    { key: "date", label: "Date added", type: "daterange", minKey: "date_from", maxKey: "date_to", primary: true },
    { key: "district", label: "District", type: "multiselect", primary: false, dependsOn: "city", options: (state) => locations.districtsFor(state.city) },
    { key: "price", label: "Price", type: "range", minKey: "min_price", maxKey: "max_price", formatThousands: true, primary: false },
    { key: "title", label: "Title", type: "text", primary: false },
  ], () => { page = 1; search(); }, null, { maxInline: 4 });
  d.holder?.addEventListener("mm:drawer-close", () => filters.destroy(), { once: true });
  let searchSequence = 0;
  const renderHqPickQa = (p) => {
    const lang = currentLanguage();
    const pairs = [
      ["ID", p.code],
      ["Type", formatPropertyType(p.property_type)],
      ["Transaction", p.transaction ? translateText(p.transaction === "sale" ? "For sale" : "For rent", lang) : ""],
      ["Governorate", localizeLocationName(p.city || "")],
      ["Address", localizeLocationName(p.address || "")],
      ["Price", p.price != null ? money(p.price, p.currency) : ""],
      ["Area", p.area != null ? formatArea(p.area, p.area_unit) : ""],
      ["Floor", p.floor || ""],
      ["Furnishing", p.furnishing ? translateText(p.furnishing, lang) : ""],
      ["Availability", p.availability ? translateText(p.availability, lang) : ""],
      ["Description", p.description || ""],
    ].filter(([, val]) => val !== "" && val != null);
    return `<dl class="hq-pick-qa">${pairs.map(([k, v]) => `<div class="hq-pick-qa-row"><dt>${esc(translateText(k, lang))}</dt><dd dir="auto">${esc(String(v))}</dd></div>`).join("")}</dl>`;
  };
  const search = async () => {
    const sequence = ++searchSequence;
    const qs = filters.params();
    qs.set("q", d.body.querySelector("#s").value);
    qs.set("page", String(page));
    qs.set("per_page", "20");
    try {
      const result = await getProperties(qs);
      if (sequence !== searchSequence) return;
      d.body.querySelector("#res").innerHTML = result.items.length ? `<ul class="hq-pick-list">${result.items.map((p) => `<li class="hq-pick-item" data-hq-code="${esc(p.code)}">
        <div class="hq-pick-row" role="button" tabindex="0" aria-expanded="false">
          <div class="hq-pick-meta">
            <span class="hq-pick-title">${esc(p.title)} <span class="code muted">${esc(p.code)}</span></span>
            <span class="muted small">${[localizeLocationName(p.city), formatPropertyType(p.property_type), money(p.price, p.currency)].filter(Boolean).map((x) => esc(x)).join(" · ")}</span>
          </div>
          <div class="hq-pick-actions">
            <span class="hq-pick-chevron" aria-hidden="true">${iconMarkup("chevronDown", { className: "m-icon" })}</span>
            <button type="button" class="btn primary small" data-add="${esc(p.code)}">${esc(translateText("Add", currentLanguage()))}</button>
          </div>
        </div>
        <div class="hq-pick-details" hidden>${renderHqPickQa(p)}</div>
      </li>`).join("")}</ul>` : '<div class="empty">Nothing published to you matches.</div>';
      pager(d.body.querySelector("#hq-pager"), result, (next) => { page = next; search(); });
    } catch (e) { if (sequence === searchSequence) ctx.fail(e); }
  };
  d.body.querySelector("#s").oninput = debounce(() => { page = 1; search(); });
  d.body.querySelector("#res").onclick = async (ev) => {
    const b = ev.target.closest("[data-add]");
    if (b) {
      ev.stopPropagation();
      try { await addInventoryEntry(inv.code, b.dataset.add); toast("Added."); b.disabled = true; b.textContent = translateText("Added", currentLanguage()); done(); } catch (e) { toast(e.message); }
      return;
    }
    if (ev.target.closest("a, button, input, select")) return;
    if (String(window.getSelection?.() || "").length > 0) return;
    const item = ev.target.closest(".hq-pick-item");
    if (item) {
      const details = item.querySelector(".hq-pick-details");
      const rowBtn = item.querySelector(".hq-pick-row");
      const next = !item.classList.contains("is-expanded");
      item.classList.toggle("is-expanded", next);
      item.classList.remove("is-flash");
      void item.offsetWidth;
      item.classList.add("is-flash");
      if (details) details.hidden = !next;
      if (rowBtn) rowBtn.setAttribute("aria-expanded", next ? "true" : "false");
    }
  };
  d.body.querySelector("#res").addEventListener("keydown", (ev) => {
    if ((ev.key === "Enter" || ev.key === " ") && ev.target.classList?.contains("hq-pick-row")) {
      ev.preventDefault();
      ev.target.click();
    }
  });
  await search();
}

async function openFullProperty(p, ctx, fn) {
  try {
    const res = await getProperty(p.code);
    await fn(res.property);
  } catch (err) {
    if (!ctx.fail(err)) toast(err.message);
  }
}

async function deleteInventoryEntry(entry, ctx, done) {
  if (!entry?.code) return;
  if (!await confirmDialog("Delete this property from this inventory? The property in the HQ Inventory is kept and this entry ID stays reserved.", "Delete from inventory")) return;
  try {
    await apiDeleteInventoryEntry(entry.code);
    toast("Deleted from inventory.");
    await done?.();
  } catch (err) {
    if (!ctx.fail(err)) toast(err.message);
  }
}

async function deleteInventoryAndHqProperty(central, ctx, done) {
  if (!central?.code) return;
  if (!await confirmDialog(`Delete ${central.title} from this inventory and permanently from the HQ Inventory? Its ID ${central.code} stays reserved and is never reused.`, "Delete from inventory and HQ inventory")) return;
  try {
    await deleteProperty(central.code, { fromInventory: true });
    toast("Deleted from inventory and HQ inventory.");
    await done?.();
  } catch (err) {
    if (!ctx.fail(err)) toast(err.message);
  }
}

async function openEntry(e, ctx, done, invCode = "") {
  if (!e) return;
  const user = ctx.state.user;
  const owner = user?.role === "owner";
  const canRemoveEntry = owner || has(user, "inventory.manage_entries");
  const canDeleteBoth = Boolean(e.central?.code && !e.access_lost && (owner || (has(user, "property.delete_hq") && has(user, "inventory.manage_entries"))));
  const scopeCode = e.inventory || invCode || "";
  let fieldRes, ownRes, freshProp;
  try {
    [fieldRes, ownRes, freshProp] = await Promise.all([
      loadFields(true),
      scopeCode ? getFields({ scope: scopeCode }).catch(() => ({ fields: [] })) : Promise.resolve({ fields: [] }),
      e.central_code && !e.access_lost ? getProperty(e.central_code).catch(() => null) : Promise.resolve(null),
    ]);
  } catch (err) {
    if (!ctx.fail(err)) toast(err.message);
    return;
  }
  if (freshProp?.property) e = { ...e, central: freshProp.property };
  const defs = fieldRes?.fields || [];
  const ownDefs = ownRes?.fields || [];
  const ownDetailsHtml = e.kind === "own"
    ? `<dl class="facts">${[
        e.title ? `<dt>${LABELS.title}</dt><dd dir="auto">${esc(e.title)}</dd>` : "",
        e.private_fields?.Price ? `<dt>${LABELS.price}</dt><dd>${money(e.private_fields.Price, e.central?.currency)}</dd>` : "",
        e.private_fields?.City ? `<dt>${LABELS.city}</dt><dd dir="auto">${esc(localizeLocationName(e.private_fields.City))}</dd>` : "",
        e.private_fields?.Address ? `<dt>${LABELS.address}</dt><dd dir="auto">${esc(localizeLocationName(e.private_fields.Address))}</dd>` : "",
        e.private_fields?.Image ? `<dt>Photo / video</dt><dd>${formatCustomValue({ key: "Image", label: "Photo / video", data_type: "image" }, e.private_fields.Image, { canDelete: false })}</dd>` : "",
      ].filter(Boolean).join("")}</dl>`
    : "";
  const overrideRows = e.central
    ? OVERRIDE_FIELDS.filter(([k]) => isCoreFieldVisible(k) && e.overrides && e.overrides[k] !== undefined && e.overrides[k] !== null && e.overrides[k] !== "")
        .map(([k, label]) => `<dt>${esc(label)}</dt><dd dir="auto">${k === "price" ? money(e.overrides[k], e.central.currency) : k === "description" ? renderDescriptionBox(e.overrides[k], { threshold: 200, lines: 4 }) : esc(e.overrides[k])}</dd>`)
    : [];
  if (e.notes) overrideRows.push(`<dt>Notes</dt><dd dir="auto">${renderDescriptionBox(e.notes, { threshold: 200, lines: 4 })}</dd>`);
  const ownFieldRows = ownDefs
    .filter((x) => e.custom && e.custom[x.key] !== undefined && e.custom[x.key] !== null && e.custom[x.key] !== "")
    .map((x) => `<dt>${esc(x.label)}</dt><dd>${formatCustomValue(x, e.custom[x.key], { canDelete: false })}</dd>`);
  const canForwardEntry = Boolean(e.central?.code && !e.access_lost && has(user, "whatsapp.view_assigned"));
  const d = drawer({
    title: `${esc(e.central?.title || e.title || "Entry")} <span class="code muted">${esc(e.code)}</span>`,
    wide: true,
    body: `
      ${e.access_lost ? '<div class="banner">The owner no longer shares this property with you. Its central details are hidden; your own inventory fields are kept.</div>' : ""}
      ${e.central ? `<h3>From the HQ Inventory <span class="badge">${esc(e.code)}</span></h3>${propertyView({ ...e.central, code: e.code }, defs, { canDeleteMedia: false, editableKeys: [] })}` : `<dl class="facts"><dt>${LABELS.code || "ID"}</dt><dd>${esc(e.code)}</dd></dl>`}
      ${ownDetailsHtml}
      ${overrideRows.length ? `<h3 class="section-title">Saved overrides</h3><dl class="facts">${overrideRows.join("")}</dl>` : ""}
      ${ownFieldRows.length ? `<h3 class="section-title">Inventory fields</h3><dl class="facts">${ownFieldRows.join("")}</dl>` : ""}`,
    footer: `${canForwardEntry ? `<button class="btn primary" id="fwd-entry">${esc(translateText("Forward", currentLanguage()))}</button> ` : ""}${canRemoveEntry ? '<button class="btn danger" id="rm">Delete from inventory</button>' : ""}${canDeleteBoth ? ' <button class="btn danger" id="rm-hq">Delete from inventory and HQ inventory</button>' : ""}`,
  });
  mountDrawerMediaViewer(d.body, collectPropertyMedia(e.central, defs, e, ownDefs));
  if (canForwardEntry) {
    d.el.querySelector("#fwd-entry")?.addEventListener("click", () => openForwardPropertyDialog(e.central, ctx));
  }
  if (canRemoveEntry) {
    d.el.querySelector("#rm")?.addEventListener("click", () => deleteInventoryEntry(e, ctx, async () => { d.close(); await done?.(); }));
  }
  if (canDeleteBoth) {
    d.el.querySelector("#rm-hq")?.addEventListener("click", () => deleteInventoryAndHqProperty(e.central, ctx, async () => { d.close(); await done?.(); }));
  }
}
