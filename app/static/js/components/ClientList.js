/**
 * ClientList (View A - Master) for Mobile WhatsApp Inbox.
 * Matches Desktop conversation details (contact label, unread badge, AI/AI-assisted tag,
 * AI suggestion pill, cross-agent warning, message preview, timestamp AND lineLabel),
 * with keyed DOM updates, Skeleton loading, EmptyState, inline ErrorState keeping
 * cached rows visible, and BottomSheet filters.
 */
import { createListRow } from "./ListRow.js";
import { createAvatar } from "./Avatar.js";
import { createUnreadBadge, createStatusPill } from "./Badge.js";
import { createSearchInput } from "./Input.js";
import { createIconButton, createButton } from "./Button.js";
import { createSkeletonList } from "./Skeleton.js";
import { createEmptyState } from "./EmptyState.js";
import { createErrorState } from "./ErrorState.js";
import { createBottomSheet } from "./BottomSheet.js";
import { createOfflineBanner } from "./OfflineBanner.js";
import { attachPullToRefresh } from "./PullToRefresh.js";
import { currentLanguage, translateText } from "../i18n.js";

function renderCompactTimeNodes(targetEl, iso) {
  targetEl.replaceChildren();
  if (!iso) return;
  const raw = typeof iso === "string" && /^\d{4}-\d\d-\d\dT\d\d:\d\d/.test(iso) &&
    !/(?:Z|[+-]\d\d:\d\d)$/.test(iso) ? `${iso}Z` : iso;
  const d = new Date(raw);
  if (Number.isNaN(d.getTime())) return;
  const lang = currentLanguage();
  const locale = lang === "ar" ? "ar-EG-u-nu-latn" : "en-EG";
  const timeStr = d.toLocaleTimeString(locale, { timeZone: "Africa/Cairo", hour: "numeric", minute: "2-digit", hour12: true });
  const dateStr = d.toLocaleDateString(locale, { timeZone: "Africa/Cairo", month: "short", day: "numeric" });
  const bTime = document.createElement("bdi");
  bTime.className = "conv-time-clock";
  bTime.textContent = timeStr;
  const bSep = document.createElement("bdi");
  bSep.className = "conv-time-sep";
  bSep.setAttribute("aria-hidden", "true");
  bSep.textContent = "·";
  const bDate = document.createElement("bdi");
  bDate.className = "conv-time-date";
  bDate.textContent = dateStr;
  targetEl.append(bTime, bSep, bDate);
}

function isRawWaId(val) {
  const s = String(val || "").trim();
  return Boolean(s && (s.startsWith("lid:") || /^WA-ID\s*\(/i.test(s) || /^EG\./i.test(s) || /^\d{14,}$/.test(s)));
}

function extractRawId(val) {
  const s = String(val || "").trim();
  if (s.startsWith("lid:")) return s.split(":").slice(2).join(":") || s;
  const m = /^WA-ID\s*\(([^)]+)\)$/i.exec(s);
  return m ? m[1].trim() : s;
}

function computeContactIdent(contact = {}) {
  const lang = currentLanguage();
  const rawPhone = String(contact.phone || "").trim();
  const hasRealPhone = /^\d{7,13}$/.test(rawPhone);
  const nm = String(contact.name || "").trim();
  if (nm && !isRawWaId(nm)) return { displayName: nm, rawId: "", isIdOnly: false };
  if (hasRealPhone) return { displayName: `+${rawPhone}`, rawId: "", isIdOnly: false };
  return {
    displayName: translateText("No phone number", lang),
    rawId: extractRawId(rawPhone || contact.label || nm),
    isIdOnly: true,
  };
}

function computeContactName(contact = {}) {
  return computeContactIdent(contact).displayName;
}

function computeLineLabel(c) {
  if (!c?.line) return "";
  const lang = currentLanguage();
  const agentName = c.line.agent ? c.line.agent : translateText("Earlier conversation", lang);
  return `${agentName}${c.line.number ? " · " + c.line.number : ""}`;
}

function previewText(c) {
  const lang = currentLanguage();
  const lastMsg = c.last_message;
  if (!lastMsg) return translateText("No messages", lang);
  const st = String(lastMsg.status || "").toLowerCase();
  const tickGlyph = lastMsg.direction === "out"
    ? (st === "read" || st === "delivered" ? "✓✓ " : st === "failed" ? "! " : st === "pending" ? "🕒 " : "✓ ")
    : "";
  const prefix = lastMsg.direction === "out" ? (lang === "ar" ? "أنت: " : "You: ") : "";
  const raw = lastMsg.body || lastMsg.type || "";
  const isSystem = !lastMsg.body
    || /^(?:📷 Photo|🎥 Video|🎵 Audio|Sticker|📍 Location|👤 Contact|📄 Document|🎤 Voice message|Reaction|Unsupported|\(deleted\)|text|image|video|audio|sticker|location|contacts|document|reaction)$/.test(raw)
    || /^Unsupported \(.+\)$/.test(raw);
  const cleanRaw = isSystem ? raw.replace(/^[\u{1F300}-\u{1FAFF}\u{2600}-\u{27BF}]\s*/u, "") : raw;
  const body = lang === "ar" && isSystem ? translateText(cleanRaw, "ar") : cleanRaw;
  return tickGlyph + prefix + body;
}

export function createClientList({
  onSelect = null,
  onRefresh = null,
  onLoadMore = null,
  onResetFilters = null,
  onLongPress = null,
  filterMountEl = null,
  ownerInboxControlEl = null,
} = {}) {
  const root = document.createElement("div");
  root.className = "m-client-list-screen";

  const stickyTop = document.createElement("div");
  stickyTop.className = "m-client-sticky-top";

  const searchBarRow = document.createElement("div");
  searchBarRow.className = "m-client-search-row";

  let query = "";
  const search = createSearchInput({
    id: "m-wa-search",
    placeholder: "Search conversations",
    ariaLabel: "Search conversations",
    onInput: (val) => {
      query = (val || "").trim().toLocaleLowerCase();
      renderCurrent();
    },
  });

  let filtersOpen = false;
  const filterBtn = createIconButton({
    icon: "filter",
    ariaLabel: translateText("Filter conversations", currentLanguage()),
    className: "m-filter-trigger",
    onClick: () => toggleInlineFilters(),
  });
  filterBtn.setAttribute("aria-expanded", "false");
  const filterDot = document.createElement("span");
  filterDot.className = "m-filter-count-dot";
  filterDot.hidden = true;
  filterBtn.appendChild(filterDot);

  searchBarRow.append(search.el, filterBtn);
  stickyTop.appendChild(searchBarRow);

  const filterSlide = document.createElement("div");
  filterSlide.className = "m-filter-slidedown";
  filterSlide.hidden = true;
  if (filterMountEl) {
    filterMountEl.style.display = "block";
    filterMountEl.classList.add("m-filters-in-slidedown");
    const slideInner = document.createElement("div");
    slideInner.className = "m-filter-slidedown-inner";
    slideInner.appendChild(filterMountEl);
    filterSlide.appendChild(slideInner);
  } else {
    filterBtn.hidden = true;
  }
  stickyTop.appendChild(filterSlide);

  const inboxHost = document.createElement("div");
  inboxHost.className = "m-client-inbox-host";
  if (ownerInboxControlEl) {
    ownerInboxControlEl.classList.add("m-client-inbox-select-wrap");
    inboxHost.appendChild(ownerInboxControlEl);
  }

  const offlineBanner = createOfflineBanner();
  const errorHost = document.createElement("div");
  errorHost.className = "m-client-error-host";

  const scroll = document.createElement("div");
  scroll.className = "m-client-scroll";
  scroll.setAttribute("role", "list");
  scroll.setAttribute("aria-label", translateText("Conversations", currentLanguage()));

  const listWrap = document.createElement("div");
  listWrap.className = "m-client-rows";
  const footerHost = document.createElement("div");
  footerHost.className = "m-client-list-footer";
  scroll.append(listWrap, footerHost);

  root.append(inboxHost, stickyTop, offlineBanner.el, errorHost, scroll);

  let activeScrollHost = null;
  let detachPtr = () => {};
  let detachInfinite = () => {};
  function bindScrollHost(hostEl = null) {
    const target = hostEl || scroll;
    if (activeScrollHost === target) return;
    detachPtr();
    detachInfinite();
    activeScrollHost = target;
    detachPtr = attachPullToRefresh(target, onRefresh, listWrap);
    const onScrollNearEnd = () => {
      if (!onLoadMore || lastState.loading || !lastState.hasMore || query) return;
      const gap = target.scrollHeight - target.scrollTop - target.clientHeight;
      if (gap < 220) onLoadMore();
    };
    target.addEventListener("scroll", onScrollNearEnd, { passive: true });
    detachInfinite = () => target.removeEventListener("scroll", onScrollNearEnd);
  }
  bindScrollHost(scroll);

  function toggleInlineFilters(force = null) {
    if (!filterMountEl) return;
    filtersOpen = force === null ? !filtersOpen : Boolean(force);
    filterBtn.setAttribute("aria-expanded", filtersOpen ? "true" : "false");
    filterBtn.classList.toggle("is-expanded", filtersOpen);
    if (filtersOpen) {
      filterSlide.hidden = false;
      requestAnimationFrame(() => filterSlide.classList.add("is-open"));
    } else {
      filterSlide.classList.remove("is-open");
      setTimeout(() => {
        if (!filtersOpen) filterSlide.hidden = true;
      }, 170);
    }
  }

  const rowCache = new Map();
  let lastConversations = [];
  let lastState = { loading: true, error: null, hasMore: false, activeId: null, activeFilterCount: 0 };

  function buildStatusNodes(c) {
    const lang = currentLanguage();
    const nodes = [];
    if (c.cross_agent_warning?.active) {
      const ag = c.cross_agent_warning.owner_agent || c.client_owner;
      const tip = c.cross_agent_warning.message
        || (ag ? (lang === "ar" ? `هذا العميل تابع للوكيل ${ag.name}${ag.code ? ` (${ag.code})` : ""}` : `This client is owned by ${ag.name}${ag.code ? ` (${ag.code})` : ""}`) : translateText("Other agent", lang));
      const pill = createStatusPill({
        label: ag?.name || translateText("Other agent", lang),
        icon: "alert",
        variant: "warning",
      });
      pill.title = tip;
      pill.setAttribute("aria-label", tip);
      nodes.push(pill);
    }
    if (c.ai_replied) {
      const tag = document.createElement("span");
      tag.className = "mm-ai-tag";
      tag.textContent = translateText(c.ai_replied === "ai" ? "AI" : "AI-assisted", lang);
      nodes.push(tag);
    }
    if (c.pending_ai) {
      nodes.push(createStatusPill({
        label: translateText("AI suggestion", lang),
        variant: "success",
      }));
    }
    return nodes;
  }

  function rowSignature(c, activeId) {
    const m = c.last_message;
    return [
      c.id === activeId ? "1" : "0",
      c.unread || 0,
      c.last_message_at || "",
      m?.direction || "",
      m?.body || "",
      m?.type || "",
      c.contact?.name || "",
      c.contact?.label || "",
      c.contact?.avatar_url || "",
      c.ai_replied || "",
      c.pending_ai ? "1" : "0",
      c.cross_agent_warning?.active ? "1" : "0",
      c.line?.agent || "",
      c.line?.number || "",
      currentLanguage(),
    ].join("|");
  }

  function createKeyedRow(c) {
    const name = computeContactName(c.contact);
    const av = createAvatar({ name, phone: c.contact?.phone, src: c.contact?.avatar_url || "", size: 40 });

    const titleWrap = document.createElement("span");
    titleWrap.className = "m-client-title-wrap";
    const nameSpan = document.createElement("span");
    nameSpan.className = "m-list-row-title";
    nameSpan.dir = "auto";
    nameSpan.textContent = name;
    titleWrap.appendChild(nameSpan);

    const statusHolder = document.createElement("span");
    statusHolder.className = "m-client-status-holder";
    buildStatusNodes(c).forEach((n) => statusHolder.appendChild(n));
    titleWrap.appendChild(statusHolder);

    const subBlock = document.createElement("span");
    subBlock.className = "m-client-sub-block";
    const subEl = document.createElement("span");
    subEl.className = "m-list-row-subtitle m-client-preview";
    subEl.dir = "auto";
    subEl.textContent = previewText(c);
    const lineMeta = document.createElement("span");
    lineMeta.className = "m-client-line-meta";
    const lineStr = c.cross_agent_warning?.active ? computeLineLabel(c) : "";
    lineMeta.textContent = lineStr;
    lineMeta.hidden = !lineStr;
    subBlock.append(subEl, lineMeta);

    const trailing = document.createElement("span");
    trailing.className = "m-client-trailing";
    const timeEl = document.createElement("span");
    timeEl.className = "m-client-time conv-time";
    renderCompactTimeNodes(timeEl, c.last_message_at);
    const badgeEl = createUnreadBadge(c.unread);
    trailing.append(timeEl, badgeEl);

    const rowEl = createListRow({
      leading: av,
      titleNode: titleWrap,
      subtitleNode: subBlock,
      trailing,
      ariaCurrent: c.id === lastState.activeId ? "true" : "",
      className: "m-client-row",
      onClick: () => onSelect?.(entry.data),
      onLongPress: onLongPress ? (ev) => onLongPress(entry.data, ev) : null,
    });
    rowEl.setAttribute("role", "listitem");
    rowEl.dataset.id = String(c.id);

    const entry = {
      data: c,
      el: rowEl,
      nameSpan,
      statusHolder,
      subEl,
      lineMeta,
      timeEl,
      badgeEl,
      sig: "",
    };
    return entry;
  }

  function updateKeyedRow(entry, c, activeId) {
    entry.data = c;
    const nextSig = rowSignature(c, activeId);
    if (entry.sig === nextSig) return;
    entry.sig = nextSig;

    entry.el.setAttribute("aria-current", c.id === activeId ? "true" : "false");
    entry.nameSpan.textContent = computeContactName(c.contact);
    entry.subEl.textContent = previewText(c);
    const lineStr = c.cross_agent_warning?.active ? computeLineLabel(c) : "";
    entry.lineMeta.textContent = lineStr;
    entry.lineMeta.hidden = !lineStr;
    renderCompactTimeNodes(entry.timeEl, c.last_message_at);

    entry.statusHolder.replaceChildren();
    buildStatusNodes(c).forEach((n) => entry.statusHolder.appendChild(n));

    const nextBadge = createUnreadBadge(c.unread);
    entry.badgeEl.replaceWith(nextBadge);
    entry.badgeEl = nextBadge;
  }

  function matchesSearch(c) {
    if (!query) return true;
    const name = computeContactName(c.contact).toLocaleLowerCase();
    const phone = String(c.contact?.phone || "").toLocaleLowerCase();
    const body = String(c.last_message?.body || "").toLocaleLowerCase();
    const line = computeLineLabel(c).toLocaleLowerCase();
    return name.includes(query) || phone.includes(query) || body.includes(query) || line.includes(query);
  }

  function renderCurrent() {
    const lang = currentLanguage();
    const { loading, error, hasMore, activeId, activeFilterCount } = lastState;

    filterDot.textContent = activeFilterCount ? String(activeFilterCount) : "";
    filterDot.hidden = !activeFilterCount;
    filterBtn.classList.toggle("is-active", activeFilterCount > 0);

    errorHost.replaceChildren();
    if (error) {
      errorHost.appendChild(createErrorState({
        message: error,
        onRetry: () => onRefresh?.(),
      }));
    }

    if (loading && !lastConversations.length) {
      footerHost.replaceChildren();
      listWrap.replaceChildren(createSkeletonList(6));
      return;
    }

    const filtered = lastConversations.filter(matchesSearch);
    if (!filtered.length) {
      footerHost.replaceChildren();
      const hasAnyFilter = Boolean(query || activeFilterCount);
      listWrap.replaceChildren(createEmptyState({
        message: hasAnyFilter ? "No conversations match these filters." : "No clients yet",
        actionLabel: hasAnyFilter ? (query ? "Clear" : "Reset all") : "Refresh",
        onAction: () => {
          if (query) {
            search.setValue("");
            query = "";
            renderCurrent();
          } else if (hasAnyFilter && onResetFilters) {
            onResetFilters();
          } else {
            onRefresh?.();
          }
        },
      }));
      return;
    }

    const nextNodes = [];
    for (const c of filtered) {
      let entry = rowCache.get(c.id);
      if (!entry) {
        entry = createKeyedRow(c);
        rowCache.set(c.id, entry);
      }
      updateKeyedRow(entry, c, activeId);
      nextNodes.push(entry.el);
    }

    const existingChildren = [...listWrap.children];
    const orderChanged = existingChildren.length !== nextNodes.length
      || nextNodes.some((node, i) => existingChildren[i] !== node);
    if (orderChanged) {
      listWrap.replaceChildren(...nextNodes);
    }

    footerHost.replaceChildren();
    if (hasMore && !query) {
      footerHost.appendChild(createButton({
        label: translateText("Load older conversations", lang),
        variant: "ghost",
        className: "m-load-more-btn",
        onClick: () => onLoadMore?.(),
      }));
    }
  }

  function update({
    conversations = lastConversations,
    loading = false,
    error = null,
    hasMore = false,
    activeId = null,
    activeFilterCount = 0,
  } = {}) {
    lastConversations = conversations;
    lastState = { loading, error, hasMore, activeId, activeFilterCount };
    renderCurrent();
  }

  return {
    el: root,
    scrollEl: scroll,
    bindScrollHost,
    update,
    destroy() {
      detachPtr();
      detachInfinite();
      offlineBanner.destroy();
      rowCache.clear();
    },
  };
}
