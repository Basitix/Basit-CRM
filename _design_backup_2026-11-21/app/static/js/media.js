/* MM Properties - WhatsApp message renderer.
 *
 * Draws every kind of message the Cloud API can deliver: text, photos, stickers, video, voice notes, audio files,
 * documents, locations, contacts, reactions and unsupported types - each with its own layout, a built-in video and
 * voice player, download/retry states, and a full-screen attachment viewer (gallery, zoom, PDF/text preview).
 *
 *   const bubble = MMMedia.render(msg, { contactName: "Ahmed" });   // msg = one item of /conversations/<id>.messages
 *   thread.append(bubble);
 *
 * It owns the bubble's time + delivery ticks, so remove any time/status markup you add yourself.
 * Pass the conversation through MMMedia.groupReactions(messages) first to attach reactions to their messages.
 * All user text is inserted with textContent, never innerHTML.
 */
(function (global) {
  "use strict";

  const cfg = { api: "/api/whatsapp", csrf: () => "", mediaUrl: null, scopeQuery: "" };
  const isAr = () => document.documentElement?.lang === "ar";
  const locale = () => isAr() ? "ar-EG" : "en-EG";
  const configure = (o) => Object.assign(cfg, o || {});
  const scopedUrl = (url) => {
    if (!cfg.scopeQuery) return url;
    return `${url}${url.includes("?") ? "&" : "?"}${cfg.scopeQuery}`;
  };
  const mediaSrc = (id, download) => (cfg.mediaUrl ? cfg.mediaUrl(id, !!download) : scopedUrl(`${cfg.api}/media/${id}${download ? "?download=1" : ""}`));

  // ---------------------------------------------------------------- helpers
  function h(tag, props, ...kids) {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(props || {})) {
      if (v == null || v === false) continue;
      if (k === "class") e.className = v;
      else if (k === "text") e.textContent = v;
      else if (k === "style") Object.assign(e.style, v); // CSSOM, not an inline attribute: the app's CSP forbids style="..."
      else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
      else e.setAttribute(k, v === true ? "" : v);
    }
    for (const c of kids.flat()) if (c != null && c !== false) e.append(c.nodeType ? c : document.createTextNode(String(c)));
    return e;
  }

  const SVGNS = "http://www.w3.org/2000/svg";
  const ICONS = {
    play: [["polygon", "7 3.5 20 12 7 20.5"]], pause: [["rect", 6, 4, 4, 16], ["rect", 14, 4, 4, 16]],
    download: [["path", "M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"], ["polyline", "7 10 12 15 17 10"], ["line", 12, 15, 12, 3]],
    close: [["line", 18, 6, 6, 18], ["line", 6, 6, 18, 18]],
    left: [["polyline", "15 18 9 12 15 6"]], right: [["polyline", "9 18 15 12 9 6"]],
    mic: [["path", "M12 1a3 3 0 0 0-3 3v8a3 3 0 0 0 6 0V4a3 3 0 0 0-3-3z"], ["path", "M19 10v2a7 7 0 0 1-14 0v-2"], ["line", 12, 19, 12, 23]],
    music: [["path", "M9 18V5l12-2v13"], ["circle", 6, 18, 3], ["circle", 18, 16, 3]],
    pin: [["path", "M21 10c0 7-9 13-9 13s-9-6-9-13a9 9 0 0 1 18 0z"], ["circle", 12, 10, 3]],
    vol: [["polygon", "11 5 6 9 2 9 2 15 6 15 11 19 11 5"], ["path", "M19.07 4.93a10 10 0 0 1 0 14.14M15.54 8.46a5 5 0 0 1 0 7.07"]],
    mute: [["polygon", "11 5 6 9 2 9 2 15 6 15 11 19 11 5"], ["line", 23, 9, 17, 15], ["line", 17, 9, 23, 15]],
    full: [["path", "M8 3H5a2 2 0 0 0-2 2v3m18 0V5a2 2 0 0 0-2-2h-3m0 18h3a2 2 0 0 0 2-2v-3M3 16v3a2 2 0 0 0 2 2h3"]],
    expand: [["polyline", "15 3 21 3 21 9"], ["polyline", "9 21 3 21 3 15"], ["line", 21, 3, 14, 10], ["line", 3, 21, 10, 14]],
    pip: [["rect", 2, 4, 20, 14], ["rect", 12, 11, 8, 5]],
    zoomIn: [["circle", 11, 11, 8], ["line", 21, 21, 16.65, 16.65], ["line", 11, 8, 11, 14], ["line", 8, 11, 14, 11]],
    zoomOut: [["circle", 11, 11, 8], ["line", 21, 21, 16.65, 16.65], ["line", 8, 11, 14, 11]],
    link: [["path", "M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"], ["polyline", "15 3 21 3 21 9"], ["line", 10, 14, 21, 3]],
    user: [["path", "M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2"], ["circle", 12, 7, 4]],
    alert: [["path", "M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"], ["line", 12, 9, 12, 13], ["line", 12, 17, 12.01, 17]],
    retry: [["polyline", "23 4 23 10 17 10"], ["path", "M20.49 15a9 9 0 1 1-2.12-9.36L23 10"]],
    eye: [["path", "M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"], ["circle", 12, 12, 3]],
    thumb: [["path", "M14 9V5a3 3 0 0 0-3-3l-4 9v11h11.28a2 2 0 0 0 2-1.7l1.38-9a2 2 0 0 0-2-2.3zM7 22H4a2 2 0 0 1-2-2v-7a2 2 0 0 1 2-2h3"]],
  };
  const FILLED = new Set(["play", "pause"]);
  const ATTRS = { path: ["d"], polyline: ["points"], polygon: ["points"], line: ["x1", "y1", "x2", "y2"], circle: ["cx", "cy", "r"], rect: ["x", "y", "width", "height"] };
  function icon(name, extra) {
    const s = document.createElementNS(SVGNS, "svg");
    s.setAttribute("viewBox", "0 0 24 24");
    s.setAttribute("class", "mm-ic" + (FILLED.has(name) ? " mm-fill" : "") + (extra ? " " + extra : ""));
    s.setAttribute("aria-hidden", "true");
    for (const [tag, ...a] of ICONS[name]) {
      const n = document.createElementNS(SVGNS, tag);
      ATTRS[tag].forEach((k, i) => n.setAttribute(k, a[i]));
      s.append(n);
    }
    return s;
  }
  const iconBtn = (name, label, onclick) => h("button", { class: "mm-iconbtn", type: "button", "aria-label": label, title: label, onclick }, icon(name));

  const pad = (n) => String(n).padStart(2, "0");
  const parseTimestamp = (iso) => {
    const value = typeof iso === "string" && /^\d{4}-\d\d-\d\dT\d\d:\d\d/.test(iso) &&
      !/(?:Z|[+-]\d\d:\d\d)$/.test(iso) ? `${iso}Z` : iso;
    return new Date(value);
  };
  function fmtDur(sec) {
    if (!isFinite(sec) || sec < 0) return "0:00";
    sec = Math.round(sec);
    const hh = Math.floor(sec / 3600), mm = Math.floor((sec % 3600) / 60), ss = sec % 60;
    return hh ? `${hh}:${pad(mm)}:${pad(ss)}` : `${mm}:${pad(ss)}`;
  }
  function fmtSize(b) {
    if (!b) return "";
    if (b < 1024) return b + " B";
    if (b < 1048576) return (b / 1024).toFixed(b < 10240 ? 1 : 0) + " KB";
    return (b / 1048576).toFixed(1) + " MB";
  }
  function fmtClock(iso) {
    const d = parseTimestamp(iso);
    return isNaN(d) ? "" : d.toLocaleTimeString(locale(), {
      timeZone: "Africa/Cairo", hour: "numeric", minute: "2-digit", hour12: true,
    });
  }
  function fmtFull(iso) {
    const d = parseTimestamp(iso);
    return isNaN(d) ? "" : d.toLocaleString(locale(), {
      timeZone: "Africa/Cairo", dateStyle: "medium", timeStyle: "short", hour12: true,
    });
  }

  function appendFormattedInline(parent, text) {
    if (!text) return;
    const tokenRe = /(`[^`\n]+`)|(\*(?=\S)(?:[^*\n]*\S)?\*)|(_(?=\S)(?:[^_\n]*\S)?_)|(~(?=\S)(?:[^~\n]*\S)?~)/g;
    let last = 0;
    let m;
    while ((m = tokenRe.exec(text))) {
      if (m.index > last) parent.append(document.createTextNode(text.slice(last, m.index)));
      const whole = m[0];
      const inner = whole.slice(1, -1);
      if (m[1]) {
        parent.append(h("code", { class: "mm-fmt-mono", text: inner }));
      } else {
        const tag = m[2] ? "strong" : m[3] ? "em" : "s";
        const cls = m[2] ? "mm-fmt-bold" : m[3] ? "mm-fmt-italic" : "mm-fmt-strike";
        const node = h(tag, { class: cls });
        appendFormattedInline(node, inner);
        parent.append(node);
      }
      last = m.index + whole.length;
    }
    if (last < text.length) parent.append(document.createTextNode(text.slice(last)));
  }

  function formatWhatsAppText(text) {
    const frag = document.createDocumentFragment();
    const raw = String(text || "");
    const urlRe = /https?:\/\/[^\s<>"']+/g;
    let last = 0;
    let m;
    while ((m = urlRe.exec(raw))) {
      let url = m[0];
      let tail = "";
      const t = url.match(/[.,;:!?)\]}\u060C\u061B\u061F]+$/);
      if (t) {
        tail = t[0];
        url = url.slice(0, -tail.length);
      }
      if (m.index > last) appendFormattedInline(frag, raw.slice(last, m.index));
      frag.append(h("a", { class: "mm-link", href: url, target: "_blank", rel: "noopener noreferrer nofollow", text: url }));
      if (tail) appendFormattedInline(frag, tail);
      last = m.index + m[0].length;
    }
    if (last < raw.length) appendFormattedInline(frag, raw.slice(last));
    return frag;
  }

  function cairoDateKey(iso) {
    if (!iso) return "";
    const d = parseTimestamp(iso);
    if (isNaN(d)) return "";
    return new Intl.DateTimeFormat("en-CA", {
      timeZone: "Africa/Cairo",
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
    }).format(d);
  }

  function formatDateChip(iso) {
    const key = cairoDateKey(iso);
    if (!key) return "";
    const now = new Date();
    const todayKey = new Intl.DateTimeFormat("en-CA", { timeZone: "Africa/Cairo" }).format(now);
    const yestKey = new Intl.DateTimeFormat("en-CA", { timeZone: "Africa/Cairo" }).format(new Date(now.getTime() - 86400000));
    if (key === todayKey) return isAr() ? "اليوم" : "Today";
    if (key === yestKey) return isAr() ? "أمس" : "Yesterday";
    const d = parseTimestamp(iso);
    const opts = { timeZone: "Africa/Cairo", month: "long", day: "numeric", year: "numeric" };
    return d.toLocaleDateString(locale(), opts);
  }

  function formatUnreadLabel(count) {
    const n = Math.max(1, Number(count) || 1);
    if (isAr()) return n === 1 ? "رسالة واحدة غير مقروءة" : `${n} رسائل غير مقروءة`;
    return n === 1 ? "1 unread message" : `${n} unread messages`;
  }

  function restoreWindowedBubble(bubble) {
    if (!bubble) return;
    if (bubble._mmParkedChildren) {
      bubble.appendChild(bubble._mmParkedChildren);
      bubble._mmParkedChildren = null;
    }
    if (bubble.dataset && bubble.dataset.mmWindowed) {
      bubble.style.minHeight = "";
      delete bubble.dataset.mmWindowed;
    }
  }

  function bindVirtualWindow(listContainer, scrollContainer) {
    if (!listContainer || !scrollContainer) return;
    const applyWindow = () => {
      const bubbles = [...listContainer.querySelectorAll(":scope > .mm-bubble")];
      if (bubbles.length <= 120) {
        bubbles.forEach(restoreWindowedBubble);
        return;
      }
      const sRect = scrollContainer.getBoundingClientRect();
      if (!sRect.height) return;
      const buffer = 1600;
      const topLim = -buffer;
      const botLim = sRect.height + buffer;
      // Pass 1: measure all bubble rects before mutating DOM to avoid layout thrashing
      const plan = bubbles.map((b) => {
        const r = b.getBoundingClientRect();
        const visible = r.bottom >= topLim && r.top <= botLim;
        return { b, visible, h: r.height };
      });
      // Pass 2: restore in-window bubbles and dehydrate distant offscreen bubbles
      for (const { b, visible, h } of plan) {
        if (visible || b.classList.contains("mm-bubble-flash") || b.dataset.mmPinned === "1") {
          restoreWindowedBubble(b);
          continue;
        }
        const mediaPlaying = b.querySelector("video.mm-el, audio.mm-el");
        if (mediaPlaying && !mediaPlaying.paused) continue;
        if (!b._mmParkedChildren && b.firstChild) {
          b.style.minHeight = `${Math.max(28, Math.round(h || b.offsetHeight || 48))}px`;
          const frag = document.createDocumentFragment();
          while (b.firstChild) frag.appendChild(b.firstChild);
          b._mmParkedChildren = frag;
          b.dataset.mmWindowed = "1";
        }
      }
    };

    scrollContainer._mmWindowList = listContainer;
    if (!scrollContainer._mmWindowBound) {
      scrollContainer._mmWindowBound = true;
      let rafId = 0;
      const schedule = () => {
        if (rafId) return;
        rafId = requestAnimationFrame(() => {
          rafId = 0;
          if (!scrollContainer.isConnected) return;
          applyWindowNow();
        });
      };
      const applyWindowNow = () => {
        const activeList = scrollContainer._mmWindowList || listContainer;
        const prevList = listContainer;
        if (activeList !== prevList) {
          bindVirtualWindow(activeList, scrollContainer);
          return;
        }
        applyWindow();
      };
      scrollContainer.addEventListener("scroll", schedule, { passive: true });
      scrollContainer._mmScheduleWindow = schedule;
      scrollContainer._mmApplyWindowNow = applyWindowNow;
    } else {
      scrollContainer._mmApplyWindowNow = applyWindow;
    }
  }

  function scrollToQuotedBubble(container, targetId, targetProviderId) {
    const root = container?.closest?.("#msgs, .m-chat-messages") || container || document;
    let target = null;
    if (targetId != null && targetId !== "") {
      target = root.querySelector(`.mm-bubble[data-mid="${CSS.escape(String(targetId))}"]`);
    }
    if (!target && targetProviderId) {
      target = root.querySelector(`.mm-bubble[data-provider-id="${CSS.escape(String(targetProviderId))}"]`);
    }
    if (!target) {
      showToast(isAr() ? "الرسالة الأصلية غير معروضة حالياً." : "Original message is not loaded in view.");
      return;
    }
    restoreWindowedBubble(target);
    target.scrollIntoView({ behavior: "smooth", block: "center" });
    target.classList.remove("mm-bubble-flash");
    void target.offsetWidth;
    target.classList.add("mm-bubble-flash");
    clearTimeout(target._mmFlashTimer);
    target._mmFlashTimer = setTimeout(() => target.classList.remove("mm-bubble-flash"), 1600);
  }

  function bindStickyDate(scrollContainer) {
    if (!scrollContainer || scrollContainer._mmStickyBound) return;
    scrollContainer._mmStickyBound = true;
    let hideTimer = null;
    let header = scrollContainer.querySelector(":scope > .wa-sticky-date-wrap");
    if (!header) {
      header = h("div", { class: "wa-sticky-date-wrap", hidden: true }, h("span", { class: "wa-date-chip wa-sticky-date-chip" }));
      scrollContainer.prepend(header);
    }
    const updateSticky = (scrolling) => {
      const chip = header.querySelector(".wa-sticky-date-chip");
      const bubbles = [...scrollContainer.querySelectorAll(".mm-bubble[data-date-label]")];
      if (!bubbles.length || scrollContainer.scrollTop < 12) {
        header.hidden = true;
        return;
      }
      const viewTop = scrollContainer.getBoundingClientRect().top + 18;
      let activeBubble = bubbles[0];
      for (const b of bubbles) {
        const rect = b.getBoundingClientRect();
        if (rect.top <= viewTop) activeBubble = b;
        else break;
      }
      const lbl = activeBubble?.dataset?.dateLabel || "";
      if (!lbl) {
        header.hidden = true;
        return;
      }
      // Hide sticky float if the inline divider for this date is right under the header
      const div = scrollContainer.querySelector(`.wa-date-divider[data-date-key="${CSS.escape(activeBubble.dataset.dateKey || "")}"]`);
      const divTopRel = div ? div.getBoundingClientRect().top - scrollContainer.getBoundingClientRect().top : -999;
      if (div && divTopRel >= -4 && divTopRel <= 34) {
        header.hidden = true;
        return;
      }
      chip.textContent = lbl;
      header.hidden = false;
      if (scrolling) {
        clearTimeout(hideTimer);
        hideTimer = setTimeout(() => {
          if (scrollContainer.isConnected) updateSticky(false);
        }, 1200);
      }
    };
    scrollContainer.addEventListener("scroll", () => updateSticky(true), { passive: true });
    scrollContainer._mmUpdateSticky = () => updateSticky(false);
  }

  function decorateThreadDom(listContainer, opts = {}) {
    if (!listContainer) return;
    const scrollContainer = opts.scrollContainer || listContainer.closest(".m-chat-messages") || listContainer;
    listContainer.querySelectorAll(":scope > .wa-date-divider, :scope > .wa-unread-divider").forEach((n) => n.remove());

    const bubbles = [...listContainer.querySelectorAll(":scope > .mm-bubble")];
    const unreadCount = Math.max(0, Number(opts.unreadCount) || 0);
    const unreadAnchorMid = opts.unreadAnchorMid != null ? String(opts.unreadAnchorMid) : null;

    let prevDateKey = null;
    let prevSenderKey = null;
    let prevWasBreak = true;

    for (let i = 0; i < bubbles.length; i += 1) {
      const b = bubbles[i];
      const m = b._mmMessage || {};
      const iso = m.timestamp || m.created_at || b.dataset.timestamp || "";
      const dateKey = cairoDateKey(iso);
      const dateLabel = formatDateChip(iso);
      b.dataset.dateKey = dateKey;
      b.dataset.dateLabel = dateLabel;

      let hadBreakBefore = i === 0;
      if (dateKey && dateKey !== prevDateKey) {
        const div = h("div", { class: "wa-date-divider", "data-date-key": dateKey }, h("span", { class: "wa-date-chip", text: dateLabel }));
        listContainer.insertBefore(div, b);
        prevDateKey = dateKey;
        hadBreakBefore = true;
      }

      if (unreadAnchorMid && String(b.dataset.mid) === unreadAnchorMid && unreadCount > 0) {
        const uDiv = h("div", { class: "wa-unread-divider", role: "separator" },
          h("span", { class: "wa-unread-chip", text: formatUnreadLabel(unreadCount) }));
        listContainer.insertBefore(uDiv, b);
        hadBreakBefore = true;
      }

      const dir = m.direction || b.dataset.direction || (b.classList.contains("mm-out") ? "out" : "in");
      const senderKey = m._optimistic ? `opt:${b.dataset.mid}` : `${dir}:${m.sent_by || ""}`;
      const isFirst = hadBreakBefore || prevWasBreak || senderKey !== prevSenderKey;
      b.classList.toggle("is-group-first", isFirst);
      b.classList.toggle("is-group-follow", !isFirst);
      b.classList.toggle("mm-tail", isFirst && !b.classList.contains("mm-sticker"));

      if (i > 0) {
        const prevB = bubbles[i - 1];
        prevB.classList.toggle("is-group-last", isFirst);
      }
      if (i === bubbles.length - 1) {
        b.classList.add("is-group-last");
      }

      prevSenderKey = senderKey;
      prevWasBreak = false;
    }

    bindStickyDate(scrollContainer);
    scrollContainer._mmUpdateSticky?.();
    bindVirtualWindow(listContainer, scrollContainer);
    scrollContainer._mmScheduleWindow?.();
  }

  function fileKind(mime, name) {
    const ext = ((name || "").split(".").pop() || "").toLowerCase();
    if (mime === "application/pdf" || ext === "pdf") return { k: "pdf", label: "PDF", preview: "pdf" };
    if (/word/.test(mime) || ["doc", "docx"].includes(ext)) return { k: "doc", label: "DOC", preview: null };
    if (/excel|spreadsheet/.test(mime) || ["xls", "xlsx"].includes(ext)) return { k: "xls", label: "XLS", preview: null };
    if (/powerpoint|presentation/.test(mime) || ["ppt", "pptx"].includes(ext)) return { k: "ppt", label: "PPT", preview: null };
    if (/zip/.test(mime) || ["zip", "rar", "7z"].includes(ext)) return { k: "zip", label: "ZIP", preview: null };
    if (mime === "text/csv" || ext === "csv") return { k: "xls", label: "CSV", preview: "text" };
    if (/^text\//.test(mime)) return { k: "txt", label: "TXT", preview: "text" };
    return { k: "file", label: (ext || "FILE").toUpperCase().slice(0, 4), preview: null };
  }

  async function api(method, url) {
    url = scopedUrl(url);
    const r = await fetch(url, { method, credentials: "same-origin", headers: { "X-CSRF-Token": cfg.csrf() || "", Accept: "application/json" } });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error((j.error && j.error.message) || "Request failed (" + r.status + ")");
    return j;
  }

  let toastTimer = null;
  function showToast(msg) {
    const el = document.getElementById("toast");
    if (!el) return;
    el.textContent = msg;
    el.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.remove("show"), 3200);
  }

  function downloadFile(linkEl, getHref, getName, stopProp) {
    linkEl.addEventListener("click", async (e) => {
      if (stopProp) e.stopPropagation();
      const href = typeof getHref === "function" ? getHref() : getHref;
      const name = (typeof getName === "function" ? getName() : getName) || "media";
      if (!href || !window.URL || !URL.createObjectURL) return;
      e.preventDefault();
      if (linkEl.dataset.busy === "1") return;
      linkEl.dataset.busy = "1";
      try {
        const r = await fetch(href, { credentials: "same-origin" });
        if (!r.ok) {
          const j = await r.json().catch(() => ({}));
          showToast((j.error && j.error.message) || "File not available (" + r.status + ").");
          return;
        }
        const blob = await r.blob();
        const blobUrl = URL.createObjectURL(blob);
        const tmp = h("a", { href: blobUrl, download: name, hidden: true });
        document.body.append(tmp);
        tmp.click();
        tmp.remove();
        setTimeout(() => URL.revokeObjectURL(blobUrl), 10000);
      } catch {
        showToast("Could not download this file.");
      } finally {
        delete linkEl.dataset.busy;
      }
    });
    return linkEl;
  }

  // Only one thing plays at a time, like in WhatsApp.
  document.addEventListener("play", (e) => {
    document.querySelectorAll("audio.mm-el, video.mm-el").forEach((m) => { if (m !== e.target && !m.paused) m.pause(); });
  }, true);

  // ---------------------------------------------------------------- time + delivery ticks
  function populateTickSvg(s, status) {
    s.setAttribute("class", "mm-tick" + (status === "read" ? " mm-read" : status === "failed" ? " mm-failed" : ""));
    const nodes = [];
    const add = (tag, attrs) => {
      const n = document.createElementNS(SVGNS, tag);
      for (const k in attrs) n.setAttribute(k, attrs[k]);
      nodes.push(n);
    };
    if (status === "pending") { add("circle", { cx: 8, cy: 5.5, r: 4 }); add("polyline", { points: "8 3.3 8 5.7 9.6 6.6" }); }
    else if (status === "failed") { add("circle", { cx: 8, cy: 5.5, r: 4.4 }); add("line", { x1: 8, y1: 3.4, x2: 8, y2: 6 }); add("line", { x1: 8, y1: 7.7, x2: 8, y2: 7.8 }); }
    else if (status === "accepted" || status === "sent") add("polyline", { points: "4 5.8 7 8.8 12.5 1.8" });
    else { add("polyline", { points: "1.5 5.8 4.5 8.8 10 1.8" }); add("polyline", { points: "7 8.2 8 8.8 13.5 1.8" }); }
    s.replaceChildren(...nodes);
  }
  function buildTickSvg(status, extraClass = "") {
    const s = document.createElementNS(SVGNS, "svg");
    s.setAttribute("viewBox", "0 0 16 11");
    populateTickSvg(s, status);
    if (extraClass) s.classList.add(...extraClass.split(/\s+/).filter(Boolean));
    return s;
  }
  function tick(status, prevStatus) {
    const confirmed = status === "accepted" || status === "sent" || status === "delivered" || status === "read";
    if (prevStatus === "pending" && confirmed) {
      const outSvg = buildTickSvg("pending", "mm-tick-out");
      const inSvg = buildTickSvg(status, "mm-tick-in");
      const wrap = h("span", { class: "mm-tick-wrap is-crossfading" }, outSvg, inSvg);
      setTimeout(() => { if (outSvg.isConnected) outSvg.remove(); }, 160);
      return wrap;
    }
    return buildTickSvg(status);
  }
  function updateMetaTickInPlace(meta, msg, prevStatus) {
    if (!meta || msg.direction !== "out") return false;
    const confirmed = msg.status === "accepted" || msg.status === "sent" || msg.status === "delivered" || msg.status === "read";
    const curWrap = meta.querySelector(":scope > .mm-tick-wrap");
    const curSvg = curWrap ? curWrap.querySelector(".mm-tick-in") || curWrap.querySelector(".mm-tick") : meta.querySelector(":scope > .mm-tick");
    if (!curSvg) return false;
    if (prevStatus === "pending" && confirmed) {
      const wrap = tick(msg.status, "pending");
      (curWrap || curSvg).replaceWith(wrap);
      return true;
    }
    if (confirmed && prevStatus !== "pending" && !curWrap) {
      const wasRead = curSvg.classList.contains("mm-read");
      if (msg.status === "delivered" || msg.status === "read") {
        if (curSvg.querySelectorAll("polyline").length !== 2) {
          populateTickSvg(curSvg, "delivered");
        }
        curSvg.classList.remove("mm-failed");
        if (wasRead !== (msg.status === "read")) {
          if (msg.status === "read" && prevStatus !== "delivered") {
            curSvg.classList.remove("mm-read");
            requestAnimationFrame(() => curSvg.classList.add("mm-read"));
          } else {
            curSvg.classList.toggle("mm-read", msg.status === "read");
          }
        }
      } else {
        populateTickSvg(curSvg, msg.status);
      }
      return true;
    }
    return false;
  }
  const SRC = { ai: ["Auto", "Sent automatically by the AI"], assisted: ["AI-assisted", "Reply suggested by the AI and approved by a person"] };
  function metaEl(msg, prevStatus = null) {
    const label = { pending: "Sending", accepted: "Sent to WhatsApp", sent: "Sent", delivered: "Delivered", read: "Read", failed: "Failed" }[msg.status];
    const m = msg.meta || {};
    const editTitle = m.edited && Array.isArray(m.edit_history) && m.edit_history.length
      ? `Edited (${m.edit_history.length}x). Original: ${m.edit_history[0].body || ""}`
      : "Edited on WhatsApp";
    return h("span", { class: "mm-meta", title: fmtFull(msg.timestamp) + (msg.direction === "out" && label ? " - " + label : "") },
      msg.direction === "out" && SRC[msg.source] ? h("span", { class: "mm-src", title: SRC[msg.source][1], text: SRC[msg.source][0] }) : null,
      m.deleted_on_whatsapp ? h("span", { class: "mm-deleted-tag", title: m.deleted_on_whatsapp_at ? `Deleted on WhatsApp at ${fmtFull(m.deleted_on_whatsapp_at)} (preserved in CRM)` : "Deleted on WhatsApp (preserved in CRM)", text: "Deleted on WA" }) : null,
      m.edited ? h("span", { class: "mm-edited-tag", title: editTitle, text: "Edited" }) : null,
      fmtClock(msg.timestamp), msg.direction === "out" ? tick(msg.status, prevStatus) : null);
  }

  // ---------------------------------------------------------------- viewer registry
  const items = new WeakMap();
  function viewable(el, item) { el.setAttribute("data-mm-viewable", ""); items.set(el, item); return el; }

  // ---------------------------------------------------------------- photos & stickers
  function ratioClass(w, hgt) {
    const r = w / hgt;
    return r < 0.85 ? "mm-ratio-tall" : r > 1.6 ? "mm-ratio-wide" : r > 0.92 && r < 1.08 ? "mm-ratio-square" : "";
  }
  function brokenCard(title, detail, retry) {
    return h("div", { class: "mm-broken" }, icon("alert"),
      h("div", { class: "mm-broken-text" }, h("b", { text: title }), detail ? h("span", { text: detail }) : null),
      retry ? h("button", { class: "mm-linkbtn", type: "button", onclick: retry }, "Retry") : null);
  }

  function photo(msg, ctx) {
    const src = mediaSrc(msg.media.id);
    const thumbSrc = msg.media.thumb ? scopedUrl(`${cfg.api}/media/${msg.media.id}/thumb`) : src;
    const img = h("img", { src: thumbSrc, alt: msg.body || "Photo", loading: "lazy", decoding: "async", draggable: "false" });
    const btn = h("button", { class: "mm-visual mm-photo", type: "button", "aria-label": "Open photo" }, img, h("span", { class: "mm-expand" }, icon("expand")));
    img.addEventListener("load", () => {
      const c = ratioClass(img.naturalWidth, img.naturalHeight);
      if (c) btn.classList.add(c);
      btn.classList.add("mm-loaded");
    });
    let fellBack = false;
    img.addEventListener("error", () => {
      if (!fellBack && thumbSrc !== src) { fellBack = true; img.src = src; return; }
      btn.replaceWith(brokenCard("Photo unavailable", "It could not be loaded.", () => ctx.repaint()));
    });
    btn.addEventListener("click", () => openViewer(btn));
    viewable(btn, { kind: "image", src, download: mediaSrc(msg.media.id, true), name: msg.media.filename || "Photo", caption: msg.body, time: msg.timestamp, who: ctx.who(msg), mime: msg.media.mime, size: msg.media.size });
    return btn;
  }
  function sticker(msg, ctx) {
    const src = mediaSrc(msg.media.id);
    const img = h("img", { src, alt: "Sticker", loading: "lazy", decoding: "async", draggable: "false" });
    const btn = h("button", { class: "mm-sticker-img", type: "button", "aria-label": "Open sticker" }, img);
    img.addEventListener("error", () => btn.replaceWith(brokenCard("Sticker unavailable", "", () => ctx.repaint())));
    btn.addEventListener("click", () => openViewer(btn));
    viewable(btn, { kind: "image", src, download: mediaSrc(msg.media.id, true), name: "Sticker", caption: "", time: msg.timestamp, who: ctx.who(msg), mime: msg.media.mime, size: msg.media.size });
    return btn;
  }

  // ---------------------------------------------------------------- video player
  function videoPlayer(src, o) {
    o = o || {};
    const video = h("video", { class: "mm-el", playsinline: "", preload: "metadata", src: src + "#t=0.1" });
    const root = h("div", { class: "mm-video" + (o.large ? " mm-viewer-size" : ""), tabindex: "0" }, video);
    const big = h("button", { class: "mm-video-big", type: "button", "aria-label": "Play" }, h("span", {}, icon("play")));
    const durChip = h("span", { class: "mm-video-dur" }, "");
    const playBtn = iconBtn("play", "Play", () => toggle());
    const cur = h("span", { class: "mm-time", text: "0:00" });
    const tot = h("span", { class: "mm-time", text: "0:00" });
    const seek = h("input", { class: "mm-range", type: "range", min: 0, max: 1000, value: 0, step: 1, "aria-label": "Seek" });
    const muteBtn = iconBtn("vol", "Mute", () => { video.muted = !video.muted; });
    const vol = h("input", { class: "mm-range mm-vol", type: "range", min: 0, max: 100, value: 100, "aria-label": "Volume" });
    const speed = h("button", { class: "mm-speed", type: "button", title: "Playback speed" }, "1\u00d7");
    const bar = h("div", { class: "mm-video-bar" }, playBtn, cur, seek, tot);
    if (o.large) bar.append(muteBtn, vol, speed);
    else bar.append(muteBtn);
    if (o.large && document.pictureInPictureEnabled) bar.append(iconBtn("pip", "Picture in picture", () => (document.pictureInPictureElement ? document.exitPictureInPicture() : video.requestPictureInPicture()).catch(() => {})));
    if (o.large) bar.append(iconBtn("full", "Fullscreen", () => (document.fullscreenElement ? document.exitFullscreen() : root.requestFullscreen && root.requestFullscreen())));
    else if (o.onExpand) bar.append(iconBtn("expand", "Open", o.onExpand));
    root.append(big, durChip, bar);
    if (o.meta) root.append(h("span", { class: "mm-overlay-meta" }, o.meta));

    let dragging = false;
    const toggle = () => (video.paused ? video.play().catch(() => {}) : video.pause());
    const paintProgress = () => {
      const d = video.duration || 0, p = d ? (video.currentTime / d) * 1000 : 0;
      if (!dragging) { seek.value = p; seek.style.setProperty("--p", p / 10 + "%"); }
      cur.textContent = fmtDur(video.currentTime);
    };
    video.addEventListener("loadedmetadata", () => { tot.textContent = fmtDur(video.duration); durChip.textContent = fmtDur(video.duration); paintProgress(); });
    video.addEventListener("timeupdate", paintProgress);
    const state = () => {
      root.classList.toggle("mm-playing", !video.paused && !video.ended);
      if (!video.paused) root.classList.add("mm-started");
      playBtn.replaceChildren(icon(video.paused ? "play" : "pause"));
      playBtn.title = playBtn.ariaLabel = big.ariaLabel = video.paused ? "Play" : "Pause";
    };
    ["play", "pause", "ended"].forEach((ev) => video.addEventListener(ev, state));
    video.addEventListener("volumechange", () => { muteBtn.replaceChildren(icon(video.muted || video.volume === 0 ? "mute" : "vol")); vol.value = video.muted ? 0 : video.volume * 100; vol.style.setProperty("--p", vol.value + "%"); });
    video.addEventListener("error", () => {
      const dl = downloadFile(h("a", { href: o.download || src, download: "" }, "Download it instead"), o.download || src, "", false);
      root.replaceChildren(h("div", { class: "mm-broken" }, icon("alert"),
        h("div", { class: "mm-broken-text" }, h("b", { text: "This video can't be played here" }), dl)));
    });
    big.addEventListener("click", toggle);
    video.addEventListener("click", toggle);
    video.addEventListener("dblclick", () => o.large && (document.fullscreenElement ? document.exitFullscreen() : root.requestFullscreen && root.requestFullscreen()));
    seek.addEventListener("input", () => { dragging = true; seek.style.setProperty("--p", seek.value / 10 + "%"); if (video.duration) video.currentTime = (seek.value / 1000) * video.duration; });
    seek.addEventListener("change", () => { dragging = false; });
    vol.addEventListener("input", () => { video.muted = false; video.volume = vol.value / 100; });
    const speeds = [1, 1.25, 1.5, 2, 0.75];
    speed.addEventListener("click", () => { video.playbackRate = speeds[(speeds.indexOf(video.playbackRate) + 1) % speeds.length]; speed.textContent = video.playbackRate + "\u00d7"; });
    root.addEventListener("keydown", (e) => {
      if (e.target.matches("input")) return;
      const k = e.key.toLowerCase();
      if (k === " " || k === "k") { e.preventDefault(); toggle(); }
      else if (k === "arrowleft" && o.large) { e.preventDefault(); video.currentTime -= 5; }
      else if (k === "arrowright" && o.large) { e.preventDefault(); video.currentTime += 5; }
      else if (k === "m") video.muted = !video.muted;
      else if (k === "f" && o.large) root.requestFullscreen && root.requestFullscreen();
    });
    state();
    return { root, video };
  }

  function videoBubble(msg, ctx, withMeta) {
    const src = mediaSrc(msg.media.id);
    const info = { kind: "video", src, download: mediaSrc(msg.media.id, true), name: msg.media.filename || "Video", caption: msg.body, time: msg.timestamp, who: ctx.who(msg), mime: msg.media.mime, size: msg.media.size };
    const p = videoPlayer(src, { download: mediaSrc(msg.media.id, true), onExpand: () => { p.video.pause(); openViewer(p.root); }, meta: withMeta });
    viewable(p.root, info);
    return p.root;
  }

  // ---------------------------------------------------------------- voice notes & audio files
  function seeded(seed, n) {
    let a = 0; for (const c of String(seed)) a = (a * 31 + c.charCodeAt(0)) >>> 0;
    const rnd = () => { a = (a + 0x6d2b79f5) >>> 0; let t = a; t = Math.imul(t ^ (t >>> 15), t | 1); t ^= t + Math.imul(t ^ (t >>> 7), t | 61); return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
    const out = []; let prev = 0.5;
    for (let i = 0; i < n; i++) { prev = prev * 0.45 + rnd() * 0.55; const env = 0.55 + 0.45 * Math.sin((i / n) * Math.PI); out.push(Math.max(0.16, Math.min(1, prev * 1.25 * env + 0.1))); }
    return out;
  }

  function audioPlayer(msg) {
    const voice = !!(msg.meta && msg.meta.voice);
    const audio = h("audio", { class: "mm-el", preload: msg.media && msg.media.size ? "metadata" : "none", src: mediaSrc(msg.media.id) });
    const N = 38, heights = seeded(msg.media.id + ":" + (msg.media.size || 0), N);
    const bars = heights.map((v) => h("i", { style: { height: Math.round(v * 100) + "%" } }));
    const wave = h("div", { class: "mm-wave", role: "slider", tabindex: "0", "aria-label": "Seek", "aria-valuemin": 0, "aria-valuemax": 100, "aria-valuenow": 0 }, bars);
    const playBtn = h("button", { class: "mm-audio-play", type: "button", "aria-label": "Play" }, icon("play"));
    const time = h("span", { text: "0:00" });
    const speed = h("button", { class: "mm-speed", type: "button", title: "Playback speed" }, "1\u00d7");
    const badge = h("span", { class: "mm-audio-badge" }, icon(voice ? "mic" : "music"));
    const name = voice ? null : h("div", { class: "mm-audio-name", text: msg.media.filename || "Audio" });
    const main = h("div", { class: "mm-audio-main" }, name, wave, h("div", { class: "mm-audio-foot" }, time, speed));
    const root = h("div", { class: "mm-audio" }, playBtn, main, h("div", { class: "mm-audio-side" }, badge), audio);

    let dur = 0, shown = 0;
    const paint = () => {
      const f = dur ? Math.min(1, audio.currentTime / dur) : 0, on = Math.round(f * N);
      if (on !== shown) { bars.forEach((b, i) => b.classList.toggle("mm-on", i < on)); shown = on; }
      wave.setAttribute("aria-valuenow", Math.round(f * 100));
      time.textContent = fmtDur(!audio.paused || audio.currentTime > 0.05 ? audio.currentTime : dur);
    };
    audio.addEventListener("loadedmetadata", () => {
      if (audio.duration === Infinity) { // some OGG/Opus files carry no length: seeking far forward makes the browser compute it
        audio.currentTime = 1e101;
        audio.addEventListener("timeupdate", function fix() { audio.removeEventListener("timeupdate", fix); audio.currentTime = 0; }, { once: true });
      }
    });
    audio.addEventListener("durationchange", () => { if (isFinite(audio.duration)) { dur = audio.duration; paint(); } });
    audio.addEventListener("timeupdate", () => { if (isFinite(audio.duration)) dur = audio.duration; paint(); });
    const state = () => { playBtn.replaceChildren(icon(audio.paused ? "play" : "pause")); playBtn.setAttribute("aria-label", audio.paused ? "Play" : "Pause"); };
    audio.addEventListener("play", state); audio.addEventListener("pause", state);
    audio.addEventListener("ended", () => { audio.currentTime = 0; state(); paint(); });
    audio.addEventListener("error", () => { time.textContent = "Can't play this audio"; playBtn.disabled = true; });
    playBtn.addEventListener("click", () => (audio.paused ? audio.play().catch(() => {}) : audio.pause()));
    const speeds = [1, 1.5, 2];
    speed.addEventListener("click", () => { audio.playbackRate = speeds[(speeds.indexOf(audio.playbackRate) + 1) % speeds.length]; speed.textContent = audio.playbackRate + "\u00d7"; });
    const seekTo = (e) => { if (!dur) return; const r = wave.getBoundingClientRect(); audio.currentTime = Math.max(0, Math.min(1, (e.clientX - r.left) / r.width)) * dur; paint(); };
    let down = false;
    wave.addEventListener("pointerdown", (e) => { down = true; wave.setPointerCapture(e.pointerId); seekTo(e); });
    wave.addEventListener("pointermove", (e) => down && seekTo(e));
    wave.addEventListener("pointerup", () => { down = false; });
    wave.addEventListener("keydown", (e) => {
      if (e.key === "ArrowLeft") audio.currentTime = Math.max(0, audio.currentTime - 5);
      else if (e.key === "ArrowRight") audio.currentTime += 5;
      else if (e.key === " ") { e.preventDefault(); playBtn.click(); }
    });
    return root;
  }

  // ---------------------------------------------------------------- documents
  function documentCard(msg, ctx) {
    const m = msg.media, fk = fileKind(m.mime, m.filename);
    const name = m.filename || "Document";
    const dl = downloadFile(
      h("a", { class: "mm-iconbtn", href: mediaSrc(m.id, true), download: name, title: "Download", "aria-label": "Download " + name }, icon("download")),
      () => mediaSrc(m.id, true),
      name,
      true,
    );
    const card = h("div", { class: "mm-file mm-clickable", role: "button", tabindex: "0", "aria-label": "Preview " + name },
      h("div", { class: "mm-file-icon", "data-k": fk.k, text: fk.label }),
      h("div", { class: "mm-file-info" }, h("div", { class: "mm-file-name", text: name, title: name }), h("div", { class: "mm-file-sub", text: [fk.label, fmtSize(m.size)].filter(Boolean).join(" \u00b7 ") })),
      h("div", { class: "mm-file-actions" }, dl));
    const open = () => openViewer(card);
    card.addEventListener("click", open);
    card.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); open(); } });
    viewable(card, { kind: "document", preview: fk.preview, fk, src: mediaSrc(m.id), download: mediaSrc(m.id, true), name, caption: msg.body, time: msg.timestamp, who: ctx.who(msg), mime: m.mime, size: m.size });
    return card;
  }

  // ---------------------------------------------------------------- location, contacts, other
  function locationCard(msg) {
    const lat = Number(msg.meta && msg.meta.latitude), lon = Number(msg.meta && msg.meta.longitude);
    const ok = isFinite(lat) && isFinite(lon) && msg.meta && msg.meta.latitude != null;
    const name = (msg.meta && msg.meta.name) || "", addr = (msg.meta && msg.meta.address) || "";
    const card = h(ok ? "a" : "div", ok ? { class: "mm-place", href: `https://www.google.com/maps?q=${lat},${lon}`, target: "_blank", rel: "noopener noreferrer" } : { class: "mm-place" },
      h("div", { class: "mm-place-map" }, icon("pin")),
      h("div", { class: "mm-place-info" },
        h("div", { class: "mm-place-name", text: name || (msg.body && !addr ? msg.body : "Shared location") }),
        addr ? h("div", { class: "mm-place-sub", text: addr }) : null,
        ok ? h("div", { class: "mm-place-sub", text: `${lat.toFixed(5)}, ${lon.toFixed(5)}` }) : null,
        ok ? h("span", { class: "mm-place-open" }, "Open in Maps", icon("link")) : null));
    return card;
  }
  function contactCards(msg) {
    const list = (msg.meta && msg.meta.contacts) || [];
    const box = h("div", {});
    for (const c of list.length ? list : [{ name: msg.body || "Contact", phones: [] }])
      box.append(h("div", { class: "mm-contact" }, h("div", { class: "mm-avatar" }, icon("user")),
        h("div", {}, h("div", { class: "mm-contact-name", text: c.name || "Contact" }), ...(c.phones || []).map((p) => h("div", { class: "mm-contact-phone", text: p })))));
    return box;
  }

  // ---------------------------------------------------------------- pending / failed media states
  const KIND_WORD = { image: "photo", video: "video", audio: "audio", sticker: "sticker", document: "file" };
  function pendingBox(msg) {
    const small = msg.type === "audio" || msg.type === "document";
    return h("div", { class: "mm-skeleton mm-pending" + (small ? " mm-small" : "") }, h("span", { class: "mm-spin" }), h("span", { text: `Downloading ${KIND_WORD[msg.type] || "file"}\u2026` }));
  }

  function renderQuotedReply(msg, ctx) {
    const rep = msg.reply_to;
    const ctxPid = rep?.provider_id || msg.context_provider_id || msg.meta?.context_provider_id;
    if (!rep && !ctxPid) return null;

    let qDir = rep?.direction || (msg.meta?.quoted_from_me ? "out" : "in");
    let qBody = rep?.body || msg.meta?.quoted_preview || "";
    const targetId = rep?.id ?? null;

    if (!qBody && ctxPid) {
      const domMatch = document.querySelector(`.mm-bubble[data-provider-id="${CSS.escape(String(ctxPid))}"]`);
      if (domMatch?._mmMessage) {
        qBody = domMatch._mmMessage.body || `[${domMatch._mmMessage.type || "Message"}]`;
        qDir = domMatch._mmMessage.direction || qDir;
      }
    }
    if (!qBody) qBody = isAr() ? "رسالة سابقة" : "Original message";

    const senderLabel = qDir === "out"
      ? (isAr() ? "أنت" : "You")
      : (ctx.opts.contactName || (isAr() ? "العميل" : "Client"));

    const box = h("div", {
      class: `mm-quoted ${qDir === "out" ? "mm-quoted-out" : "mm-quoted-in"}`,
      role: "button",
      tabindex: "0",
      title: isAr() ? "الانتقال إلى الرسالة الأصلية" : "Jump to quoted message",
    },
      h("div", { class: "mm-quoted-sender", dir: "auto", text: senderLabel }),
      h("div", { class: "mm-quoted-text", dir: "auto", text: qBody }),
    );
    const jump = (ev) => {
      ev.stopPropagation();
      scrollToQuotedBubble(ctx.bubble || box, targetId, ctxPid);
    };
    box.addEventListener("click", jump);
    box.addEventListener("keydown", (ev) => {
      if (ev.key === "Enter" || ev.key === " ") {
        ev.preventDefault();
        jump(ev);
      }
    });
    return box;
  }

  // ---------------------------------------------------------------- the bubble
  const MEDIA_TYPES = new Set(["image", "video", "audio", "sticker", "document"]);
  const bubbleContexts = new WeakMap();

  function render(msg, opts) {
    opts = opts || {};
    const bubble = h("div", {
      class: "mm-bubble",
      "data-mid": msg.id,
      "data-provider-id": msg.provider_id || "",
      "data-direction": msg.direction || "in",
      "data-timestamp": msg.timestamp || msg.created_at || "",
    });
    let current = msg;
    const ctx = {
      bubble,
      who: (m) => (m.direction === "out" ? (isAr() ? "أنت" : "You") : opts.contactName || (isAr() ? "العميل" : "Client")),
      repaint: () => paint(bubble, current, ctx),
      opts,
    };
    bubbleContexts.set(bubble, (next) => { current = next; updateRendered(bubble, current, ctx); });
    paint(bubble, msg, ctx);
    return bubble;
  }

  function contentSignature(msg) {
    return JSON.stringify([msg.direction, msg.type, msg.body, msg.media, msg.source, msg.sent_by, msg.meta, msg.reply_to, msg.context_provider_id]);
  }

  function replaceRichBlock(bubble, selector, node, beforeSelector) {
    const old = bubble.querySelector(selector);
    if (old) node ? old.replaceWith(node) : old.remove();
    else if (node) {
      const before = beforeSelector ? bubble.querySelector(beforeSelector) : null;
      bubble.insertBefore(node, before || null);
    }
  }

  function updateRendered(bubble, msg, ctx) {
    restoreWindowedBubble(bubble);
    const old = bubble._mmMessage;
    const prevStatus = old?.status || null;
    if (!old || contentSignature(old) !== contentSignature(msg)) {
      paint(bubble, msg, ctx, prevStatus);
      return;
    }
    bubble.dataset.mid = String(msg.id);
    bubble.dataset.providerId = msg.provider_id || "";
    const statusLabel = { pending: "Sending", accepted: "Sent to WhatsApp", sent: "Sent", delivered: "Delivered", read: "Read", failed: "Failed" }[msg.status];
    bubble.querySelectorAll(".mm-meta").forEach((meta) => {
      if (meta.classList.contains("mm-meta-spacer")) {
        meta.remove();
        return;
      }
      if (updateMetaTickInPlace(meta, msg, prevStatus)) {
        meta.title = fmtFull(msg.timestamp) + (msg.direction === "out" && statusLabel ? " - " + statusLabel : "");
      } else {
        meta.replaceWith(metaEl(msg, prevStatus));
      }
    });
    let error = bubble.querySelector(".mm-error-line");
    if (msg.status === "failed" && msg.error) {
      if (!error) { error = h("div", { class: "mm-error-line" }); bubble.append(error); }
      error.textContent = msg.error;
    } else error?.remove();

    const previews = renderLinkPreviews(msg.link_previews || []);
    replaceRichBlock(bubble, ".mm-link-previews", previews, ".mm-text, .mm-caption, .mm-cross-agent-warn, .mm-meta-row");
    const references = renderPropertyReferences(msg);
    replaceRichBlock(bubble, ".mm-property-refs", references, ".mm-cross-agent-warn, .mm-meta-row");
    const crossWarn = renderCrossAgentWarning(msg);
    replaceRichBlock(bubble, ".mm-cross-agent-warn", crossWarn, ".mm-meta-row");
    bubble.querySelector(".mm-reactions")?.remove();
    bubble.classList.toggle("mm-has-reactions", !!(msg.reactions && msg.reactions.length));
    if (msg.reactions && msg.reactions.length) {
      bubble.append(h("div", { class: "mm-reactions", title: "Reactions" }, msg.reactions.map((r) => h("span", { text: r.emoji }))));
    }
    bubble._mmMessage = msg;
  }

  function renderCrossAgentWarning(msg) {
    const w = msg?.meta?.cross_agent_warning;
    if (!w) return null;
    return h("div", { class: "mm-cross-agent-warn", role: "alert" },
      icon("alert", "mm-inline-ic"),
      h("span", { text: " " + (w.reason || `Client belongs to ${w.owner_agent_name || "another agent"}.`) }));
  }

  function renderLinkPreviews(previews) {
    if (!previews.length) return null;
    const wrap = h("div", { class: "mm-link-previews" });
    for (const preview of previews) {
      const fb = preview.facebook_post;
      const proxyGallery = Array.isArray(fb?.preview_gallery_urls) ? fb.preview_gallery_urls : [];
      const thumbSrc = preview.image_url || proxyGallery[0] || null;
      const label = preview.state === "pending" ? "Loading post preview\u2026"
        : preview.state === "failed" ? "Preview unavailable"
          : preview.state === "unavailable" ? "No post preview available"
            : preview.title || preview.domain || "Post preview";
      const snippet = (preview.description || fb?.raw_post_text || "").trim();
      const card = h("a", { class: `mm-link-preview mm-preview-${preview.state}`, href: preview.url,
        target: "_blank", rel: "noopener noreferrer nofollow", dir: "auto",
        "aria-label": `Open ${preview.domain || "website"}` });
      if (thumbSrc) {
        card.append(h("img", { class: "mm-link-image", src: thumbSrc, alt: "", loading: "lazy", decoding: "async" }));
      }
      const hasMeta = Boolean(fb && (fb.property_ref_id || fb.attributed_agent_name || (fb.engagement_score && fb.engagement_score > 0)));
      const copy = h("span", { class: "mm-link-copy", dir: "auto" },
        h("b", { class: "mm-link-title", text: label }),
        snippet && preview.state !== "pending"
          ? h("span", { class: "mm-link-description", text: snippet.slice(0, 320) })
          : null,
        hasMeta ? h("span", { class: "mm-fb-meta" },
          fb.property_ref_id ? h("span", { class: "mm-ref-pill mm-ref-owned", text: fb.property_ref_id }) : null,
          fb.attributed_agent_name ? h("span", { class: "mm-ref-pill", text: `Agent · ${fb.attributed_agent_name}` }) : null,
          fb.engagement_score > 0 ? h("span", { class: "mm-ref-pill" }, icon("thumb", "mm-inline-ic"), h("span", { text: ` ${fb.engagement_score}` })) : null) : null,
        proxyGallery.length > 1 ? h("span", { class: "mm-fb-gallery" },
          proxyGallery.slice(0, 4).map((src) => h("img", { class: "mm-fb-thumb", src, alt: "", loading: "lazy", decoding: "async" }))) : null,
        preview.domain ? h("span", { class: "mm-link-domain", text: preview.domain }) : null);
      card.append(copy);
      wrap.append(card);
    }
    return wrap;
  }

  function renderPropertyReferences(msg) {
    const rawPreviews = Array.isArray(msg) ? msg : (msg?.link_previews || []);
    const directRefs = Array.isArray(msg?.property_references) ? msg.property_references : [];
    const previewRefs = rawPreviews.flatMap((preview) => preview.properties || []);
    const byCode = new Map();
    for (const ref of [...directRefs, ...previewRefs]) {
      if (ref?.code && !byCode.has(ref.code)) byCode.set(ref.code, ref);
    }
    const references = [...byCode.values()];
    const detectedIds = Array.isArray(msg?.detected_property_ids) ? msg.detected_property_ids : [];
    const postRefIds = new Set(rawPreviews.map((p) => p.facebook_post?.property_ref_id).filter(Boolean));
    const extraRefIds = detectedIds.filter((id) => !byCode.has(id) && !postRefIds.has(id));
    if (!references.length && !extraRefIds.length) return null;
    const wrap = h("div", { class: "mm-property-refs" });
    if (extraRefIds.length) {
      wrap.append(h("div", { class: "mm-property-pills" },
        extraRefIds.map((id) => h("span", { class: "mm-ref-pill mm-ref-property", text: `Property ID · ${id}` }))));
    }
    for (const ref of references) {
      const pills = h("div", { class: "mm-property-pills" });
      if (ref.available && ref.user) {
        const ownershipClass = ref.user_is_current ? " mm-ref-owned" : " mm-ref-other";
        pills.append(h("span", { class: `mm-ref-pill${ownershipClass}`, text: `User \u00b7 ${ref.user}` }));
        pills.append(h("span", { class: `mm-ref-pill${ownershipClass}`, text: `Inventory \u00b7 ${ref.inventory}` }));
      }
      const propertyLabel = !ref.available ? `Property \u00b7 ${ref.code} unavailable`
        : ref.details_available ? `Property \u00b7 ${ref.code}`
          : `Property \u00b7 ${ref.code} \u00b7 reference only`;
      const propertyOwnershipClass = ref.available ? (ref.user_is_current ? " mm-ref-owned" : " mm-ref-other") : " mm-ref-other";
      const prop = ref.href && ref.available
        ? h("a", { class: `mm-ref-pill mm-ref-property${propertyOwnershipClass}`, href: ref.href, text: propertyLabel })
        : h("span", { class: `mm-ref-pill mm-ref-property${propertyOwnershipClass}`, text: propertyLabel });
      pills.append(prop);
      wrap.append(pills);
      if (ref.details_available && ref.details) {
        const detail = h("div", { class: "mm-property-detail" });
        if (ref.image_url) detail.append(h("img", { src: ref.image_url, alt: "", loading: "lazy", decoding: "async" }));
        const lines = [ref.details.title, [ref.details.city, ref.details.address].filter(Boolean).join(" \u00b7 "),
          ref.details.price != null ? `${Number(ref.details.price).toLocaleString(locale())} ${ref.details.currency || ""}`.trim() : ""].filter(Boolean);
        detail.append(h("span", { class: "mm-property-detail-copy", dir: "auto" }, lines.map((line) => h("span", { dir: "auto", text: line }))));
        wrap.append(detail);
      }
    }
    return wrap;
  }

  function paint(bubble, msg, ctx, prevStatus = null) {
    restoreWindowedBubble(bubble);
    const out = msg.direction === "out", type = msg.type;
    const preserveMobile = bubble.classList.contains("m-bubble");
    const preserveEnter = bubble.classList.contains("mm-bubble-enter");
    bubble.dataset.mid = String(msg.id);
    bubble.dataset.providerId = msg.provider_id || "";
    bubble.dataset.direction = msg.direction || "in";
    bubble.dataset.timestamp = msg.timestamp || msg.created_at || "";
    bubble.className = `mm-bubble ${out ? "mm-out" : "mm-in"} mm-t-${type}${preserveMobile ? (out ? " m-bubble m-bubble--out" : " m-bubble m-bubble--in") : ""}${preserveEnter ? " mm-bubble-enter" : ""}`;
    if (out && SRC[msg.source]) bubble.classList.add(msg.source === "ai" ? "mm-ai" : "mm-assisted");
    if (msg.meta && msg.meta.deleted_on_whatsapp) bubble.classList.add("mm-wa-deleted");
    bubble.replaceChildren();
    const quoted = renderQuotedReply(msg, ctx);
    if (quoted) bubble.append(quoted);
    if (msg.meta && msg.meta.manually_forwarded) {
      bubble.append(h("span", { class: "mm-forwarded-tag", title: "Resent manually; this is not a native WhatsApp forward." },
        "Manually forwarded"));
    }
    const media = msg.media, ready = media && media.status === "stored";
    let overlay = null; // a visual that can carry the time on top of itself
    let metaPlaced = false;

    const placeMeta = (host) => { host.append(metaEl(msg, prevStatus)); metaPlaced = true; };
    const caption = (text) => {
      const c = h("div", { class: "mm-caption", dir: "auto" }, formatWhatsAppText(text));
      placeMeta(c);
      bubble.append(c);
    };
    const linkPreviews = renderLinkPreviews(msg.link_previews || []);
    if (linkPreviews) bubble.append(linkPreviews);

    if (type === "text" || type === "button" || type === "interactive") {
      bubble.classList.add("mm-textual");
      if (type !== "text") bubble.append(h("span", { class: "mm-tag", text: type === "button" ? "Quick reply" : "Selection" }));
      const t = h("div", { class: "mm-text", dir: "auto" }, formatWhatsAppText(msg.body));
      placeMeta(t); bubble.append(t);
    } else if (MEDIA_TYPES.has(type)) {
      if (type === "sticker") bubble.classList.add("mm-sticker"); else bubble.classList.add("mm-tight");
      if (!media) bubble.append(brokenCard("Attachment unavailable", "This message has no file attached."));
      else if (media.status === "pending") { bubble.append(pendingBox(msg)); watch(bubble, msg, ctx); }
      else if (!ready) {
        const failedDl = media.status === "failed";
        bubble.append(brokenCard(failedDl ? "Couldn't download this file" : "File not shown", media.error || (failedDl ? "WhatsApp did not deliver it." : "This file type is not supported."),
          failedDl ? async () => { try { msg.media = (await api("POST", `${cfg.api}/media/${media.id}/retry`)).media; paint(bubble, msg, ctx); } catch (e) { bubble.append(h("div", { class: "mm-error-line", text: e.message })); } } : null));
      } else if (type === "image") {
        const el = photo(msg, ctx); bubble.append(el);
        if (!msg.body) overlay = el;
      } else if (type === "sticker") {
        bubble.append(sticker(msg, ctx));
        bubble.append(h("div", { class: "mm-sticker-meta" }, metaEl(msg))); metaPlaced = true;
      } else if (type === "video") {
        const el = videoBubble(msg, ctx, msg.body ? null : metaEl(msg));
        bubble.append(el);
        if (!msg.body) metaPlaced = true;
      } else if (type === "audio") bubble.append(audioPlayer(msg));
      else bubble.append(documentCard(msg, ctx));
      if (msg.body && type !== "sticker" && type !== "audio") caption(msg.body);
    } else if (type === "location") {
      bubble.classList.add("mm-tight");
      bubble.append(locationCard(msg));
    } else if (type === "contacts") {
      bubble.classList.add("mm-tight");
      bubble.append(contactCards(msg));
    } else if (type === "reaction") {
      bubble.classList.add("mm-textual");
      bubble.append(h("div", { class: "mm-reaction-only" }, msg.body ? ["Reacted ", h("span", { style: { fontSize: "18px" }, text: msg.body })] : "Removed a reaction", metaEl(msg)));
      metaPlaced = true;
    } else {
      const orig = (msg.meta && msg.meta.original_type) || type;
      bubble.classList.add("mm-tight");
      bubble.append(h("div", { class: "mm-unsupported" }, `This type of message (${orig}) can't be displayed yet. Open it in the WhatsApp Business app.`));
    }

    if (overlay) { overlay.append(h("span", { class: "mm-overlay-meta" }, metaEl(msg))); metaPlaced = true; }
    const propertyReferences = renderPropertyReferences(msg);
    if (propertyReferences) bubble.append(propertyReferences);
    const crossWarn = renderCrossAgentWarning(msg);
    if (crossWarn) bubble.append(crossWarn);
    if (!metaPlaced) bubble.append(h("div", { class: "mm-meta-row" }, metaEl(msg)));
    if (msg.status === "failed" && msg.error) bubble.append(h("div", { class: "mm-error-line", text: msg.error }));

    if (ctx.opts.onForward) {
      const actions = h("div", { class: "mm-actions-bar" });
      const canForward = ["text", "button", "interactive"].includes(type) && !!msg.body.trim();
      actions.append(h("button", { class: "mm-forward-action", type: "button", disabled: !canForward,
        title: canForward ? "Forward message" : "Only text messages can be forwarded",
        "aria-label": canForward ? "Forward message" : "This message type cannot be forwarded",
        onclick: () => canForward && ctx.opts.onForward(msg) }, "Forward"));
      bubble.append(actions);
    }
    if (msg.reactions && msg.reactions.length) {
      bubble.classList.add("mm-has-reactions");
      bubble.append(h("div", { class: "mm-reactions", title: "Reactions" }, msg.reactions.map((r) => h("span", { text: r.emoji }))));
    }
    bubble._mmMessage = msg;
  }

  function update(bubble, msg) {
    bubbleContexts.get(bubble)?.(msg);
  }

  // poll while WhatsApp media is still being fetched by the server's background worker
  function watch(bubble, msg, ctx) {
    let tries = 0;
    const step = async () => {
      if (!bubble.isConnected || !msg.media || msg.media.status !== "pending") return;
      if (++tries > 30) { msg.media = { ...msg.media, status: "failed", error: "Still not downloaded. Try again." }; return paint(bubble, msg, ctx); }
      try {
        const r = await api("GET", `${cfg.api}/media/${msg.media.id}/status`);
        if (r.media.status !== "pending") { msg.media = r.media; return paint(bubble, msg, ctx); }
      } catch (e) { /* temporary network problem: keep trying */ }
      setTimeout(step, Math.min(1500 + tries * 500, 6000));
    };
    setTimeout(step, 1500);
  }

  const STATUS_RANK = { failed: 0, pending: 1, accepted: 2, sent: 3, delivered: 4, read: 5 };

  function messageKeyId(m) {
    return String(m?.provider_id || m?.key?.id || m?.meta?.evolution_key?.id || m?.meta?.key?.id || "").trim();
  }

  // Deduplicate by key.id / id and attach emoji reactions to the message they react to.
  function groupReactions(messages) {
    const deduped = [];
    const byId = new Map();
    const byKeyId = new Map();
    for (const raw of messages || []) {
      if (!raw) continue;
      const mid = raw.id != null ? String(raw.id) : "";
      const kid = messageKeyId(raw);
      const existingIdx = (kid && byKeyId.has(kid)) ? byKeyId.get(kid) : (mid && byId.has(mid) ? byId.get(mid) : -1);
      if (existingIdx >= 0) {
        const cur = deduped[existingIdx];
        const curRank = STATUS_RANK[cur.status] ?? -1;
        const rawRank = STATUS_RANK[raw.status] ?? -1;
        const mergedStatus = rawRank >= curRank ? raw.status : cur.status;
        const preferRawId = Number.isFinite(Number(raw.id)) && (!Number.isFinite(Number(cur.id)) || cur._optimistic);
        deduped[existingIdx] = {
          ...cur,
          ...raw,
          id: preferRawId ? raw.id : (cur.id ?? raw.id),
          provider_id: cur.provider_id || raw.provider_id || kid || null,
          status: mergedStatus,
          meta: { ...(cur.meta || {}), ...(raw.meta || {}) },
        };
        if (kid) byKeyId.set(kid, existingIdx);
        if (mid) byId.set(mid, existingIdx);
        continue;
      }
      const idx = deduped.length;
      deduped.push(kid && !raw.provider_id ? { ...raw, provider_id: kid } : raw);
      if (mid) byId.set(mid, idx);
      if (kid) byKeyId.set(kid, idx);
    }

    const byProvider = new Map();
    for (const m of deduped) {
      const pid = messageKeyId(m);
      if (pid) byProvider.set(pid, m);
    }
    const state = new Map(); // target id -> Map(direction -> emoji)
    const absorbed = new Set();
    for (const m of deduped) {
      if (m.type !== "reaction") continue;
      const target = byProvider.get(m.meta && m.meta.reaction_to);
      if (!target) continue;
      absorbed.add(m.id);
      if (!state.has(target.id)) state.set(target.id, new Map());
      if (m.body) state.get(target.id).set(m.direction, m.body); else state.get(target.id).delete(m.direction);
    }
    return deduped.filter((m) => !absorbed.has(m.id)).map((m) => {
      const s = state.get(m.id);
      return s && s.size ? { ...m, reactions: [...s].map(([direction, emoji]) => ({ direction, emoji })) } : { ...m, reactions: undefined };
    });
  }

  // ---------------------------------------------------------------- attachment viewer
  let viewer = null;
  function openViewer(startEl, startIdx = 0) {
    if (viewer) viewer.close();
    let entries;
    let index;
    if (Array.isArray(startEl)) {
      entries = startEl.filter(Boolean);
      index = Math.max(0, Math.min(entries.length - 1, Number(startIdx) || 0));
    } else {
      const group = startEl?.dataset?.mmGroup || "";
      const list = [...document.querySelectorAll("[data-mm-viewable]")].filter(
        (e) => items.has(e) && (e.dataset?.mmGroup || "") === group,
      );
      index = Math.max(0, list.indexOf(startEl));
      entries = list.map((e) => items.get(e));
    }
    if (!entries.length) return;
    const prevFocus = document.activeElement;
    const stage = h("div", { class: "mm-viewer-stage" });
    const title = h("b"), sub = h("span"), count = h("span", { class: "mm-viewer-count" });
    const caption = h("div", { class: "mm-viewer-caption", dir: "auto" });
    const dl = downloadFile(
      h("a", { class: "mm-iconbtn", title: "Download", "aria-label": "Download" }, icon("download")),
      () => dl.href,
      () => dl.getAttribute("download") || "media",
      false,
    );
    const tools = h("div", { class: "mm-viewer-tools" });
    const prev = h("button", { class: "mm-viewer-nav mm-viewer-prev", type: "button", "aria-label": "Previous" }, icon("left"));
    const next = h("button", { class: "mm-viewer-nav mm-viewer-next", type: "button", "aria-label": "Next" }, icon("right"));
    const root = h("div", { class: "mm-viewer", role: "dialog", "aria-modal": "true", "aria-label": "Attachment viewer", tabindex: "-1" },
      h("div", { class: "mm-viewer-top" }, h("div", { class: "mm-viewer-title" }, title, sub), count, tools, dl, iconBtn("close", "Close", () => close())),
      stage, caption);
    stage.append(prev, next);
    const prevOverflow = document.documentElement.style.overflow;
    document.documentElement.style.overflow = "hidden";
    document.body.append(root);
    root.focus();

    let zoom = { s: 1, x: 0, y: 0 }, imgEl = null, reqSeq = 0;
    const applyZoom = () => { if (imgEl) { imgEl.style.transform = `translate(${zoom.x}px, ${zoom.y}px) scale(${zoom.s})`; imgEl.classList.toggle("mm-zoomed", zoom.s > 1); } };
    const setZoom = (s) => { zoom.s = Math.max(1, Math.min(6, s)); if (zoom.s === 1) zoom.x = zoom.y = 0; applyZoom(); };

    function show(i) {
      index = (i + entries.length) % entries.length;
      const it = entries[index], seq = ++reqSeq;
      stage.querySelectorAll(":scope > :not(.mm-viewer-nav)").forEach((n) => n.remove());
      tools.replaceChildren();
      zoom = { s: 1, x: 0, y: 0 }; imgEl = null;
      title.textContent = it.name || "Media";
      sub.textContent = [it.who, it.time ? fmtFull(it.time) : "", it.size ? fmtSize(it.size) : ""].filter(Boolean).join(" \u00b7 ");
      count.textContent = entries.length > 1 ? `${index + 1} / ${entries.length}` : "";
      caption.textContent = it.caption || "";
      dl.href = it.download || it.src; dl.setAttribute("download", it.name || "media");
      prev.hidden = next.hidden = entries.length < 2;
      if (it.kind === "image") {
        imgEl = h("img", { src: it.src, alt: it.caption || it.name, draggable: "false" });
        stage.append(imgEl);
        tools.append(iconBtn("zoomOut", "Zoom out", () => setZoom(zoom.s / 1.4)), iconBtn("zoomIn", "Zoom in", () => setZoom(zoom.s * 1.4)));
        imgEl.addEventListener("dblclick", () => setZoom(zoom.s > 1 ? 1 : 2.5));
        let drag = null;
        imgEl.addEventListener("pointerdown", (e) => { if (zoom.s > 1) { drag = { x: e.clientX - zoom.x, y: e.clientY - zoom.y }; imgEl.setPointerCapture(e.pointerId); } });
        imgEl.addEventListener("pointermove", (e) => { if (drag) { zoom.x = e.clientX - drag.x; zoom.y = e.clientY - drag.y; applyZoom(); } });
        imgEl.addEventListener("pointerup", () => { drag = null; });
        [-1, 1].forEach((d) => { const ni = entries[(index + d + entries.length) % entries.length]; if (ni && ni.kind === "image") new Image().src = ni.src; });
      } else if (it.kind === "video") {
        const p = videoPlayer(it.src, { large: true, download: it.download || it.src });
        stage.append(p.root);
        p.video.play().catch(() => {});
      } else if (it.preview === "pdf") {
        const card = h("div", { class: "mm-viewer-card" }, h("div", { text: "Loading PDF\u2026" }));
        stage.append(card);
        fetch(it.src, { credentials: "same-origin" }).then(async (r) => {
          if (seq !== reqSeq) return;
          if (!r.ok) {
            const j = await r.json().catch(() => ({}));
            card.replaceWith(brokenCard("PDF unavailable", (j.error && j.error.message) || "File not available (" + r.status + ").", () => show(index)));
            return;
          }
          try { await r.body?.cancel?.(); } catch {}
          if (seq !== reqSeq) return;
          card.replaceWith(h("iframe", { src: it.src, title: it.name }));
        }).catch(() => {
          if (seq !== reqSeq) return;
          card.replaceWith(brokenCard("PDF unavailable", "Could not load this document.", () => show(index)));
        });
      } else if (it.preview === "text") {
        const pre = h("pre", { text: isAr() ? "جارٍ التحميل…" : "Loading\u2026" });
        stage.append(pre);
        fetch(it.src, { credentials: "same-origin" }).then(async (r) => {
          if (seq !== reqSeq) return;
          if (!r.ok) {
            const j = await r.json().catch(() => ({}));
            pre.replaceWith(brokenCard("File unavailable", (j.error && j.error.message) || "File not available (" + r.status + ").", () => show(index)));
            return;
          }
          const t = await r.text();
          if (seq !== reqSeq) return;
          pre.textContent = t.length > 200000 ? t.slice(0, 200000) + (isAr() ? "\n\n… (تم اقتطاع النص، نزّل الملف لعرضه كاملاً)" : "\n\n\u2026 (truncated, download the file to see everything)") : t;
        }).catch(() => { if (seq === reqSeq) pre.textContent = isAr() ? "تعذّر تحميل هذا الملف." : "Could not load this file."; });
      } else {
        const btn = downloadFile(h("a", { class: "mm-btn", href: it.download || it.src, download: it.name }, icon("download"), "Download"), it.download || it.src, it.name, false);
        stage.append(h("div", { class: "mm-viewer-card" }, h("div", { class: "mm-file-icon", "data-k": it.fk ? it.fk.k : "file", text: it.fk ? it.fk.label : "FILE" }),
          h("div", { text: it.name, style: { fontWeight: "600", fontSize: "16px" } }), h("div", { text: "A preview isn't available for this file type.", style: { opacity: ".7" } }),
          btn));
      }
    }

    const onKey = (e) => {
      if (e.key === "Escape") { if (!document.fullscreenElement) close(); }
      else if (e.target.matches("input, textarea")) return;
      else if (e.key === "ArrowLeft" && entries.length > 1) { e.preventDefault(); show(index - 1); }
      else if (e.key === "ArrowRight" && entries.length > 1) { e.preventDefault(); show(index + 1); }
      else if (e.key === "+" || e.key === "=") setZoom(zoom.s * 1.3);
      else if (e.key === "-") setZoom(zoom.s / 1.3);
    };
    document.addEventListener("keydown", onKey);
    prev.addEventListener("click", () => show(index - 1));
    next.addEventListener("click", () => show(index + 1));
    stage.addEventListener("click", (e) => { if (e.target === stage) close(); });
    stage.addEventListener("wheel", (e) => { if (imgEl) { e.preventDefault(); setZoom(zoom.s * (e.deltaY < 0 ? 1.15 : 0.87)); } }, { passive: false });
    let touch = null;
    stage.addEventListener("touchstart", (e) => { touch = e.touches.length === 1 ? { x: e.touches[0].clientX, y: e.touches[0].clientY } : null; }, { passive: true });
    stage.addEventListener("touchend", (e) => {
      if (!touch || zoom.s > 1 || entries.length < 2) return;
      const dx = e.changedTouches[0].clientX - touch.x, dy = e.changedTouches[0].clientY - touch.y;
      if (Math.abs(dx) > 60 && Math.abs(dy) < 50) show(index + (dx < 0 ? 1 : -1));
      touch = null;
    }, { passive: true });

    function close() {
      document.removeEventListener("keydown", onKey);
      root.remove();
      document.documentElement.style.overflow = prevOverflow;
      viewer = null;
      if (prevFocus && prevFocus.focus && prevFocus.isConnected) prevFocus.focus();
    }
    viewer = { close };
    show(index);
  }

  global.MMMedia = {
    configure,
    render,
    paint,
    update,
    groupReactions,
    formatText: formatWhatsAppText,
    cairoDateKey,
    formatDateChip,
    decorateThreadDom,
    restoreBubble: restoreWindowedBubble,
    openViewer,
    viewable,
    icon,
  };
})(window);
