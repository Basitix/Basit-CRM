/**
 * Shared PrivateValue & Locked-Screen component (Read-Only Offline PWA — Section 5).
 *
 * Every private field or screen unavailable offline renders through this single module:
 *  - Shows a lock icon + "Cannot be accessed" ("لا يمكن الوصول إليه")
 *  - Sub-hint:
 *      - Allowed online -> "Get online to see it." ("اتصل بالإنترنت لعرضه.")
 *      - Not permitted  -> "You don't have access to this." ("ليس لديك صلاحية للوصول إلى هذا.")
 *  - Never renders an empty cell, null, undefined, or "—" for a private field.
 */
import { esc } from "../api.js";
import { can, getFieldPolicy, isFieldPrivateInPolicy, isOffline } from "../dataLayer.js";
import { currentLanguage, translateText } from "../i18n.js";

const LOCK_SVG = `<svg class="pv-lock-ic" viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="4" y="11" width="16" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/></svg>`;

function tr(str, lang = currentLanguage()) {
  return translateText(str, lang);
}

/**
 * Determine whether a field's value should render as PrivateValue because it was withheld offline.
 */
export function isFieldLockedOffline(entity, fieldName, value) {
  if (!isOffline()) return false;
  if (value !== undefined && value !== null) return false;
  return isFieldPrivateInPolicy(entity, fieldName);
}

export function resolveFieldCapability(entity, fieldName, explicitCapability = null) {
  if (explicitCapability) return explicitCapability;
  const policy = getFieldPolicy();
  return policy[`${entity}.${fieldName}`] || null;
}

/**
 * Compute the exact label & sub-hint for a private field or screen.
 */
export function getPrivateCopy({ capability = null, onlineOnly = false, lang = currentLanguage() } = {}) {
  if (onlineOnly) {
    return {
      title: tr("Available when you're online.", lang),
      hint: tr("Get online to see it.", lang),
      allowedOnline: true,
    };
  }
  const allowedOnline = !capability || can(capability);
  return {
    title: tr("Cannot be accessed", lang),
    hint: allowedOnline ? tr("Get online to see it.", lang) : tr("You don't have access to this.", lang),
    allowedOnline,
  };
}

/**
 * Render an inline or block PrivateValue HTML snippet for tables, cards, and detail drawers.
 */
export function privateValueHtml({ capability = null, entity = "", field = "", inline = true, lang = currentLanguage() } = {}) {
  const cap = entity && field ? resolveFieldCapability(entity, field, capability) : capability;
  const { title, hint } = getPrivateCopy({ capability: cap, lang });
  if (inline) {
    return `<span class="pv-inline" title="${esc(`${title} — ${hint}`)}">${LOCK_SVG}<span class="pv-label">${esc(title)}</span><span class="pv-hint">${esc(hint)}</span></span>`;
  }
  return `<div class="pv-block">${LOCK_SVG}<div class="pv-copy"><strong class="pv-label">${esc(title)}</strong><span class="pv-hint">${esc(hint)}</span></div></div>`;
}

export function createPrivateValue(opts = {}) {
  const wrap = document.createElement(opts.inline === false ? "div" : "span");
  wrap.innerHTML = privateValueHtml(opts);
  return wrap.firstElementChild || wrap;
}

/**
 * Render the tombstoned private message placeholder (Section 7).
 */
export function privateMessageHtml({ lang = currentLanguage() } = {}) {
  const text = tr("This message is private. Get online to see it.", lang);
  return `<div class="pv-message">${LOCK_SVG}<span>${esc(text)}</span></div>`;
}

/**
 * Render a full-page locked state for private screens (e.g. Clients for agents offline)
 * or online-only screens (e.g. Settings/Accounts/Audit/Agents stats offline).
 */
export function renderPrivateScreen(container, { heading = "", capability = null, onlineOnly = false, onRetry = null, lang = currentLanguage() } = {}) {
  if (!container) return;
  const { title, hint } = getPrivateCopy({ capability, onlineOnly, lang });
  const retryLabel = tr("Retry", lang);
  container.innerHTML = `<section class="card pv-screen" role="status">
    <div class="pv-screen-icon" aria-hidden="true">${LOCK_SVG}</div>
    ${heading ? `<p class="muted small pv-screen-kicker">${esc(heading)}</p>` : ""}
    <h2 class="pv-screen-title">${esc(title)}</h2>
    <p class="muted pv-screen-hint">${esc(hint)}</p>
    ${onRetry ? `<button type="button" class="btn" data-pv-retry>${esc(retryLabel)}</button>` : ""}
  </section>`;
  if (onRetry) {
    container.querySelector("[data-pv-retry]")?.addEventListener("click", () => onRetry());
  }
}
