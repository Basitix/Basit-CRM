/**
 * Unified DateRangePicker with Africa/Cairo quick-select presets and custom calendar range selection.
 */
import { esc } from "../api.js";
import { positionFloatingMenu, closeFloatingMenus } from "../ui.js";
import { currentLanguage, translateText } from "../i18n.js";
import { createIcon } from "./icons.js";

const ISO_RE = /^\d{4}-\d{2}-\d{2}$/;

export const DATE_PRESETS = [
  { key: "today", label: "Today" },
  { key: "yesterday", label: "Yesterday" },
  { key: "last_7_days", label: "Last 7 Days" },
  { key: "last_30_days", label: "Last 30 Days" },
  { key: "this_month", label: "This Month" },
  { key: "last_month", label: "Last Month" },
];

export function cairoTodayIso(now = new Date()) {
  try {
    return new Intl.DateTimeFormat("en-CA", {
      timeZone: "Africa/Cairo",
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
    }).format(now);
  } catch {
    return now.toISOString().slice(0, 10);
  }
}

function parseIsoUtc(iso) {
  if (!ISO_RE.test(String(iso || ""))) return null;
  const [y, m, d] = String(iso).split("-").map(Number);
  const dt = new Date(Date.UTC(y, m - 1, d));
  if (dt.getUTCFullYear() !== y || dt.getUTCMonth() !== m - 1 || dt.getUTCDate() !== d) return null;
  return dt;
}

function formatUtcIso(dt) {
  const y = dt.getUTCFullYear();
  const m = String(dt.getUTCMonth() + 1).padStart(2, "0");
  const d = String(dt.getUTCDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

function addDaysIso(iso, deltaDays) {
  const dt = parseIsoUtc(iso);
  if (!dt) return "";
  dt.setUTCDate(dt.getUTCDate() + deltaDays);
  return formatUtcIso(dt);
}

export function computeDatePreset(presetKey, todayIso = cairoTodayIso()) {
  const todayDt = parseIsoUtc(todayIso);
  if (!todayDt) return { from: "", to: "" };
  const y = todayDt.getUTCFullYear();
  const m = todayDt.getUTCMonth();

  switch (presetKey) {
    case "today":
      return { from: todayIso, to: todayIso };
    case "yesterday": {
      const yd = addDaysIso(todayIso, -1);
      return { from: yd, to: yd };
    }
    case "last_7_days":
      return { from: addDaysIso(todayIso, -6), to: todayIso };
    case "last_30_days":
      return { from: addDaysIso(todayIso, -29), to: todayIso };
    case "this_month":
      return { from: `${y}-${String(m + 1).padStart(2, "0")}-01`, to: todayIso };
    case "last_month": {
      const firstPrev = new Date(Date.UTC(y, m - 1, 1));
      const lastPrev = new Date(Date.UTC(y, m, 0));
      return { from: formatUtcIso(firstPrev), to: formatUtcIso(lastPrev) };
    }
    default:
      return { from: "", to: "" };
  }
}

export function matchDatePreset(from, to, todayIso = cairoTodayIso()) {
  if (!from || !to) return null;
  for (const preset of DATE_PRESETS) {
    const res = computeDatePreset(preset.key, todayIso);
    if (res.from === from && res.to === to) return preset;
  }
  return null;
}

function formatShortDate(iso, lang = "en") {
  const dt = parseIsoUtc(iso);
  if (!dt) return iso || "";
  const locale = lang === "ar" ? "ar-EG-u-nu-latn" : "en-GB";
  try {
    return new Intl.DateTimeFormat(locale, {
      timeZone: "UTC",
      day: "numeric",
      month: "short",
      year: "numeric",
    }).format(dt);
  } catch {
    return iso;
  }
}

export function formatDateRangeSummary({
  from = "",
  to = "",
  label = "Date",
  emptyLabel = "",
  lang = "en",
  todayIso = cairoTodayIso(),
} = {}) {
  const cleanFrom = parseIsoUtc(from) ? from : "";
  const cleanTo = parseIsoUtc(to) ? to : "";
  if (!cleanFrom && !cleanTo) {
    return {
      text: translateText(emptyLabel || label, lang),
      active: false,
      presetKey: null,
    };
  }
  const preset = matchDatePreset(cleanFrom, cleanTo, todayIso);
  if (preset) {
    return {
      text: translateText(preset.label, lang),
      active: true,
      presetKey: preset.key,
    };
  }
  if (cleanFrom && cleanTo) {
    if (cleanFrom === cleanTo) {
      return { text: formatShortDate(cleanFrom, lang), active: true, presetKey: null };
    }
    return {
      text: `${formatShortDate(cleanFrom, lang)} – ${formatShortDate(cleanTo, lang)}`,
      active: true,
      presetKey: null,
    };
  }
  if (cleanFrom) {
    return {
      text: `${translateText("From", lang)} ${formatShortDate(cleanFrom, lang)}`,
      active: true,
      presetKey: null,
    };
  }
  return {
    text: `${translateText("To", lang)} ${formatShortDate(cleanTo, lang)}`,
    active: true,
    presetKey: null,
  };
}

export function createDateRangePicker({
  id = "",
  label = "Date",
  emptyLabel = "",
  from = "",
  to = "",
  onChange = null,
  compact = false,
} = {}) {
  let curFrom = parseIsoUtc(from) ? from : "";
  let curTo = parseIsoUtc(to) ? to : "";
  let draftFrom = curFrom;
  let draftTo = curTo;
  let hoverIso = "";
  let viewYear;
  let viewMonth;
  let open = false;

  const initAnchor = parseIsoUtc(curFrom || curTo || cairoTodayIso()) || new Date();
  viewYear = initAnchor.getUTCFullYear();
  viewMonth = initAnchor.getUTCMonth();

  const wrap = document.createElement("div");
  wrap.className = `drp${compact ? " is-compact" : ""}`;

  const trigger = document.createElement("button");
  trigger.type = "button";
  trigger.className = "drp-trigger";
  if (id) trigger.id = id;
  trigger.setAttribute("aria-haspopup", "dialog");
  trigger.setAttribute("aria-expanded", "false");

  const calIcon = createIcon("calendar", { className: "m-icon drp-cal-icon" });
  const valSpan = document.createElement("span");
  valSpan.className = "drp-value";
  valSpan.setAttribute("dir", "auto");
  const chevIcon = createIcon("chevronDown", { className: "m-icon drp-chev-icon" });
  trigger.append(calIcon, valSpan, chevIcon);

  const clearBtn = document.createElement("button");
  clearBtn.type = "button";
  clearBtn.className = "drp-clear";
  clearBtn.appendChild(createIcon("close", { className: "m-icon" }));
  clearBtn.hidden = true;

  wrap.append(trigger, clearBtn);

  const popover = document.createElement("div");
  popover.className = "drp-popover mm-floating-menu";
  popover.setAttribute("role", "dialog");
  popover.setAttribute("aria-modal", "false");
  popover.hidden = true;

  const syncTrigger = () => {
    const lang = currentLanguage();
    const fallbackEmpty = emptyLabel || (!compact ? "Select date range" : "");
    const summary = formatDateRangeSummary({ from: curFrom, to: curTo, label, emptyLabel: fallbackEmpty, lang });
    valSpan.textContent = summary.text;
    wrap.classList.toggle("is-active", summary.active);
    trigger.classList.toggle("is-active", summary.active);
    trigger.classList.toggle("is-placeholder", !summary.active);
    clearBtn.hidden = !summary.active;
    const clearLbl = translateText("Clear", lang);
    clearBtn.setAttribute("aria-label", `${clearLbl} ${translateText(label, lang)}`);
    clearBtn.title = clearLbl;
    const ariaFull = summary.active ? `${translateText(label, lang)}: ${summary.text}` : translateText(label, lang);
    trigger.setAttribute("aria-label", ariaFull);
    trigger.title = ariaFull;
  };

  const getEffectiveDraftRange = () => {
    if (draftFrom && draftTo) {
      return draftFrom <= draftTo ? [draftFrom, draftTo] : [draftTo, draftFrom];
    }
    if (draftFrom && hoverIso) {
      return draftFrom <= hoverIso ? [draftFrom, hoverIso] : [hoverIso, draftFrom];
    }
    return [draftFrom || "", draftTo || ""];
  };

  const paintPopover = () => {
    const lang = currentLanguage();
    const isAr = lang === "ar";
    const tr = (s) => translateText(s, lang);
    const todayIso = cairoTodayIso();
    const activePreset = matchDatePreset(draftFrom, draftTo, todayIso);
    const locale = isAr ? "ar-EG-u-nu-latn" : "en-US";
    const monthHeading = new Intl.DateTimeFormat(locale, {
      timeZone: "UTC",
      month: "long",
      year: "numeric",
    }).format(new Date(Date.UTC(viewYear, viewMonth, 1)));

    // Saturday-first calendar week matching regional/Egypt schedule conventions
    const weekdayStartOffset = 6; // 0=Sun..6=Sat
    const firstOfMonth = new Date(Date.UTC(viewYear, viewMonth, 1));
    const firstDow = firstOfMonth.getUTCDay();
    const leading = (firstDow - weekdayStartOffset + 7) % 7;
    const gridStart = new Date(Date.UTC(viewYear, viewMonth, 1 - leading));

    const weekdayLabels = [];
    for (let i = 0; i < 7; i += 1) {
      const ref = new Date(Date.UTC(2026, 10, 21 + i)); // Nov 21 2026 is Saturday
      weekdayLabels.push(
        new Intl.DateTimeFormat(locale, { timeZone: "UTC", weekday: "narrow" }).format(ref),
      );
    }

    const [effFrom, effTo] = getEffectiveDraftRange();
    const isHoverPreview = Boolean(draftFrom && !draftTo && hoverIso);

    const cellsHtml = [];
    for (let i = 0; i < 42; i += 1) {
      const d = new Date(gridStart.getTime());
      d.setUTCDate(gridStart.getUTCDate() + i);
      const iso = formatUtcIso(d);
      const isOutside = d.getUTCMonth() !== viewMonth;
      const isToday = iso === todayIso;
      const isStart = Boolean(effFrom && iso === effFrom);
      const isEnd = Boolean(effTo && iso === effTo);
      const inRange = Boolean(effFrom && effTo && iso > effFrom && iso < effTo);
      const cls = [
        "drp-day",
        isOutside ? "is-outside" : "",
        isToday ? "is-today" : "",
        isStart ? "is-range-start" : "",
        isEnd ? "is-range-end" : "",
        inRange ? (isHoverPreview ? "is-hover-range" : "is-in-range") : "",
      ].filter(Boolean).join(" ");
      cellsHtml.push(
        `<button type="button" class="${cls}" data-iso="${iso}" aria-pressed="${isStart || isEnd ? "true" : "false"}">${d.getUTCDate()}</button>`,
      );
    }

    const draftSummary = formatDateRangeSummary({
      from: draftFrom,
      to: draftTo || (draftFrom || ""),
      label: tr("Select date range"),
      lang,
      todayIso,
    });

    popover.dir = isAr ? "rtl" : "ltr";
    popover.setAttribute("aria-label", tr(label));
    popover.innerHTML = `
      <div class="drp-layout">
        <div class="drp-presets" role="group" aria-label="${esc(tr("Presets"))}">
          <div class="drp-presets-title">${esc(tr("Presets"))}</div>
          ${DATE_PRESETS.map((p) => `<button type="button" class="drp-preset-btn${activePreset?.key === p.key ? " is-active" : ""}" data-preset="${p.key}">${esc(tr(p.label))}</button>`).join("")}
        </div>
        <div class="drp-calendar">
          <div class="drp-cal-head">
            <button type="button" class="drp-nav-btn" data-nav="-1" aria-label="${esc(tr("Previous"))}"></button>
            <span class="drp-month-label" dir="auto">${esc(monthHeading)}</span>
            <button type="button" class="drp-nav-btn" data-nav="1" aria-label="${esc(tr("Next"))}"></button>
          </div>
          <div class="drp-weekdays" aria-hidden="true">${weekdayLabels.map((w) => `<span>${esc(w)}</span>`).join("")}</div>
          <div class="drp-days">${cellsHtml.join("")}</div>
        </div>
      </div>
      <div class="drp-footer">
        <span class="drp-footer-summary" dir="auto">${esc(draftSummary.text)}</span>
        <div class="drp-footer-actions">
          <button type="button" class="btn small ghost" data-drp-clear>${esc(tr("Clear"))}</button>
          <button type="button" class="btn small primary" data-drp-apply>${esc(tr("Apply"))}</button>
        </div>
      </div>
    `;

    const prevBtn = popover.querySelector('[data-nav="-1"]');
    const nextBtn = popover.querySelector('[data-nav="1"]');
    prevBtn?.appendChild(createIcon("chevronLeft", { className: "m-icon", flipRtl: true }));
    nextBtn?.appendChild(createIcon("chevronRight", { className: "m-icon", flipRtl: true }));
  };

  const syncCalendarVisuals = () => {
    const lang = currentLanguage();
    const tr = (s) => translateText(s, lang);
    const todayIso = cairoTodayIso();
    const [effFrom, effTo] = getEffectiveDraftRange();
    const isHoverPreview = Boolean(draftFrom && !draftTo && hoverIso);
    const activePreset = matchDatePreset(draftFrom, draftTo, todayIso);

    popover.querySelectorAll(".drp-preset-btn[data-preset]").forEach((btn) => {
      btn.classList.toggle("is-active", activePreset?.key === btn.dataset.preset);
    });

    popover.querySelectorAll(".drp-day[data-iso]").forEach((btn) => {
      const iso = btn.dataset.iso;
      const isStart = Boolean(effFrom && iso === effFrom);
      const isEnd = Boolean(effTo && iso === effTo);
      const inRange = Boolean(effFrom && effTo && iso > effFrom && iso < effTo);
      btn.classList.toggle("is-range-start", isStart);
      btn.classList.toggle("is-range-end", isEnd);
      btn.classList.toggle("is-in-range", inRange && !isHoverPreview);
      btn.classList.toggle("is-hover-range", inRange && isHoverPreview);
      btn.setAttribute("aria-pressed", isStart || isEnd ? "true" : "false");
    });

    const summaryEl = popover.querySelector(".drp-footer-summary");
    if (summaryEl) {
      const draftSummary = formatDateRangeSummary({
        from: draftFrom,
        to: draftTo || (draftFrom || ""),
        label: tr("Select date range"),
        lang,
        todayIso,
      });
      summaryEl.textContent = draftSummary.text;
    }
  };

  const reposition = () => {
    if (!open || !trigger.isConnected) {
      close();
      return;
    }
    positionFloatingMenu(trigger, popover, { minWidth: 320, maxWidth: 460, gap: 6, portalTarget: trigger });
  };

  const onDocMouseDown = (ev) => {
    if (!open) return;
    if (wrap.contains(ev.target) || popover.contains(ev.target)) return;
    close();
  };

  const onDocKeyDown = (ev) => {
    if (!open) return;
    if (ev.key === "Escape") {
      ev.preventDefault();
      ev.stopPropagation();
      close();
      trigger.focus();
    }
  };

  const commit = (nextFrom, nextTo) => {
    const a = parseIsoUtc(nextFrom) ? nextFrom : "";
    const b = parseIsoUtc(nextTo) ? nextTo : "";
    let finalFrom = a;
    let finalTo = b;
    if (finalFrom && finalTo && finalFrom > finalTo) {
      [finalFrom, finalTo] = [finalTo, finalFrom];
    }
    const changed = finalFrom !== curFrom || finalTo !== curTo;
    curFrom = finalFrom;
    curTo = finalTo;
    draftFrom = curFrom;
    draftTo = curTo;
    hoverIso = "";
    syncTrigger();
    close();
    if (changed) onChange?.({ from: curFrom, to: curTo });
  };

  const openPopover = () => {
    if (open) {
      close();
      return;
    }
    closeFloatingMenus();
    draftFrom = curFrom;
    draftTo = curTo;
    hoverIso = "";
    const anchor = parseIsoUtc(curFrom || curTo || cairoTodayIso()) || new Date();
    viewYear = anchor.getUTCFullYear();
    viewMonth = anchor.getUTCMonth();

    open = true;
    popover.hidden = false;
    trigger.setAttribute("aria-expanded", "true");
    paintPopover();
    reposition();
    document.addEventListener("mousedown", onDocMouseDown, true);
    document.addEventListener("keydown", onDocKeyDown, true);
    window.addEventListener("resize", reposition);
    window.addEventListener("scroll", reposition, true);
    window.addEventListener("mm:before-route-leave", close, { once: true });
  };

  function close() {
    if (!open) return;
    open = false;
    popover.hidden = true;
    popover.remove();
    trigger.setAttribute("aria-expanded", "false");
    document.removeEventListener("mousedown", onDocMouseDown, true);
    document.removeEventListener("keydown", onDocKeyDown, true);
    window.removeEventListener("resize", reposition);
    window.removeEventListener("scroll", reposition, true);
  }

  popover.addEventListener("click", (ev) => {
    const presetBtn = ev.target.closest("[data-preset]");
    if (presetBtn) {
      const range = computeDatePreset(presetBtn.dataset.preset);
      commit(range.from, range.to);
      return;
    }
    const navBtn = ev.target.closest("[data-nav]");
    if (navBtn) {
      const delta = Number(navBtn.dataset.nav) || 0;
      const d = new Date(Date.UTC(viewYear, viewMonth + delta, 1));
      viewYear = d.getUTCFullYear();
      viewMonth = d.getUTCMonth();
      paintPopover();
      reposition();
      return;
    }
    const dayBtn = ev.target.closest("[data-iso]");
    if (dayBtn) {
      const iso = dayBtn.dataset.iso;
      if (!draftFrom || (draftFrom && draftTo)) {
        draftFrom = iso;
        draftTo = "";
      } else if (iso < draftFrom) {
        draftTo = draftFrom;
        draftFrom = iso;
      } else {
        draftTo = iso;
      }
      hoverIso = "";
      syncCalendarVisuals();
      return;
    }
    if (ev.target.closest("[data-drp-clear]")) {
      commit("", "");
      return;
    }
    if (ev.target.closest("[data-drp-apply]")) {
      commit(draftFrom, draftTo || draftFrom);
    }
  });

  popover.addEventListener("mouseover", (ev) => {
    if (!draftFrom || draftTo) return;
    const dayBtn = ev.target.closest("[data-iso]");
    if (!dayBtn) return;
    const nextHover = dayBtn.dataset.iso;
    if (nextHover !== hoverIso) {
      hoverIso = nextHover;
      syncCalendarVisuals();
    }
  });

  trigger.addEventListener("click", openPopover);
  clearBtn.addEventListener("click", (ev) => {
    ev.stopPropagation();
    commit("", "");
  });

  syncTrigger();

  return {
    el: wrap,
    getValue: () => ({ from: curFrom, to: curTo }),
    setValue(nextFrom = "", nextTo = "") {
      curFrom = parseIsoUtc(nextFrom) ? nextFrom : "";
      curTo = parseIsoUtc(nextTo) ? nextTo : "";
      draftFrom = curFrom;
      draftTo = curTo;
      syncTrigger();
      if (open) paintPopover();
    },
    close,
    destroy() {
      close();
      popover.remove();
    },
  };
}
