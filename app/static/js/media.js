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
  const locale = () => isAr() ? "ar-EG-u-nu-latn" : "en-EG";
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
    if (root && root !== document && typeof root.scrollTo === "function") {
      const rootRect = root.getBoundingClientRect();
      const targetRect = target.getBoundingClientRect();
      const nextTop = root.scrollTop + (targetRect.top - rootRect.top) - Math.max(0, (root.clientHeight - targetRect.height) / 2);
      root.scrollTo({ top: Math.max(0, nextTop), behavior: "smooth" });
    } else {
      target.scrollIntoView({ behavior: "smooth", block: "center" });
    }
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
  function populateTickSvg(s, status, errText = "") {
    s.setAttribute("class", "mm-tick" + (status === "read" ? " mm-read" : status === "failed" ? " mm-failed" : ""));
    const nodes = [];
    const add = (tag, attrs, textContent = "") => {
      const n = document.createElementNS(SVGNS, tag);
      for (const k in attrs) n.setAttribute(k, attrs[k]);
      if (textContent) n.textContent = textContent;
      nodes.push(n);
    };
    if (status === "failed") {
      const tip = errText
        ? (isAr() ? `فشل إرسال الرسالة: ${errText}` : `Message failed to send: ${errText}`)
        : (isAr() ? "فشل إرسال الرسالة" : "Message failed to send");
      s.setAttribute("aria-label", tip);
      s.setAttribute("role", "img");
      add("title", {}, tip);
    } else {
      s.removeAttribute("aria-label");
      s.removeAttribute("role");
    }
    if (status === "pending") { add("circle", { cx: 8, cy: 5.5, r: 4 }); add("polyline", { points: "8 3.3 8 5.7 9.6 6.6" }); }
    else if (status === "failed") { add("circle", { cx: 8, cy: 5.5, r: 4.4 }); add("line", { x1: 8, y1: 3.4, x2: 8, y2: 6 }); add("line", { x1: 8, y1: 7.7, x2: 8, y2: 7.8 }); }
    else if (status === "accepted" || status === "sent") add("polyline", { points: "4 5.8 7 8.8 12.5 1.8" });
    else { add("polyline", { points: "1.5 5.8 4.5 8.8 10 1.8" }); add("polyline", { points: "7 8.2 8 8.8 13.5 1.8" }); }
    s.replaceChildren(...nodes);
  }
  function buildTickSvg(status, extraClass = "", errText = "") {
    const s = document.createElementNS(SVGNS, "svg");
    s.setAttribute("viewBox", "0 0 16 11");
    populateTickSvg(s, status, errText);
    if (extraClass) s.classList.add(...extraClass.split(/\s+/).filter(Boolean));
    return s;
  }
  function tick(status, prevStatus, errText = "") {
    const confirmed = status === "accepted" || status === "sent" || status === "delivered" || status === "read";
    if (prevStatus === "pending" && confirmed) {
      const outSvg = buildTickSvg("pending", "mm-tick-out");
      const inSvg = buildTickSvg(status, "mm-tick-in", errText);
      const wrap = h("span", { class: "mm-tick-wrap is-crossfading" }, outSvg, inSvg);
      setTimeout(() => { if (outSvg.isConnected) outSvg.remove(); }, 160);
      return wrap;
    }
    if (status === "failed") {
      const tip = errText
        ? (isAr() ? `فشل إرسال الرسالة: ${errText}` : `Message failed to send: ${errText}`)
        : (isAr() ? "فشل إرسال الرسالة" : "Message failed to send");
      return h("span", { class: "mm-failed-marker", title: tip, "aria-label": tip }, buildTickSvg(status, "", errText));
    }
    return buildTickSvg(status, "", errText);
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
      fmtClock(msg.timestamp), msg.direction === "out" ? tick(msg.status, prevStatus, msg.error || "") : null);
  }

  // ---------------------------------------------------------------- viewer registry
  const items = new WeakMap();
  function viewable(el, item) { el.setAttribute("data-mm-viewable", ""); items.set(el, item); return el; }

  // ---------------------------------------------------------------- photos & stickers
  function applyMediaAspect(el, w, hgt) {
    if (!el || !w || !hgt) return;
    const raw = w / hgt;
    const clamped = Math.max(0.55, Math.min(1.85, raw));
    el.style.aspectRatio = String(Number(clamped.toFixed(4)));
    el.classList.remove("mm-is-portrait", "mm-is-square", "mm-is-landscape", "mm-ratio-tall", "mm-ratio-wide", "mm-ratio-square");
    if (raw < 0.85) el.classList.add("mm-is-portrait");
    else if (raw <= 1.15) el.classList.add("mm-is-square");
    else el.classList.add("mm-is-landscape");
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
      applyMediaAspect(btn, img.naturalWidth, img.naturalHeight);
      btn.classList.add("mm-loaded");
    });
    if (img.complete && img.naturalWidth) {
      applyMediaAspect(btn, img.naturalWidth, img.naturalHeight);
      btn.classList.add("mm-loaded");
    }
    let fellBack = false;
    img.addEventListener("error", () => {
      if (!fellBack && thumbSrc !== src) { fellBack = true; img.src = src; return; }
      btn.replaceWith(brokenCard("Photo unavailable", "It could not be loaded.", () => ctx.repaint()));
    });
    btn.addEventListener("click", () => openViewer(btn));
    viewable(btn, { kind: "image", src, download: mediaSrc(msg.media.id, true), name: msg.media.filename || "Photo", caption: msg.body, time: msg.timestamp, who: ctx.who(msg), mime: msg.media.mime, size: msg.media.size });
    return btn;
  }

  function albumGrid(msg, ctx, overlayMeta) {
    const list = Array.isArray(msg.album_items) ? msg.album_items : [];
    const albumCap = (msg.body || "").trim();
    const entries = list.map((m) => {
      const isVid = m.type === "video";
      const src = mediaSrc(m.media.id);
      return {
        kind: isVid ? "video" : "image",
        src,
        download: mediaSrc(m.media.id, true),
        name: m.media.filename || (isVid ? "Video" : "Photo"),
        caption: (m.body || "").trim() || albumCap,
        time: m.timestamp,
        who: ctx.who(m),
        mime: m.media.mime,
        size: m.media.size,
      };
    });
    const visibleCount = Math.min(4, list.length);
    const extraCount = Math.max(0, list.length - 4);
    const countCls = visibleCount === 2 ? "mm-album-2" : visibleCount === 3 ? "mm-album-3" : "mm-album-4";
    const grid = h("div", { class: `mm-album ${countCls}` });

    for (let i = 0; i < visibleCount; i++) {
      const m = list[i];
      const isVid = m.type === "video";
      const src = mediaSrc(m.media.id);
      const thumbSrc = !isVid && m.media.thumb ? scopedUrl(`${cfg.api}/media/${m.media.id}/thumb`) : src;
      let mediaNode;
      if (isVid) {
        const v = h("video", { src: src + "#t=0.1", preload: "metadata", muted: "", playsinline: "" });
        const dur = h("span", { class: "mm-album-vid-dur" });
        v.addEventListener("loadedmetadata", () => { if (isFinite(v.duration)) dur.textContent = fmtDur(v.duration); });
        mediaNode = [v, h("span", { class: "mm-album-play" }, icon("play")), dur];
      } else {
        const img = h("img", { src: thumbSrc, alt: m.body || "Photo", loading: "lazy", decoding: "async", draggable: "false" });
        let fellBack = false;
        img.addEventListener("error", () => { if (!fellBack && thumbSrc !== src) { fellBack = true; img.src = src; } });
        mediaNode = [img];
      }
      const tile = h(
        "button",
        {
          class: `mm-album-tile${i === 0 && visibleCount === 3 ? " mm-album-wide" : ""}`,
          type: "button",
          "aria-label": isVid ? "Open video" : "Open photo",
          onclick: () => openViewer(entries, i),
        },
        mediaNode,
      );
      if (i === visibleCount - 1 && extraCount > 0) {
        tile.append(h("span", { class: "mm-album-more", text: `+${extraCount}` }));
      }
      grid.append(tile);
    }
    if (overlayMeta) grid.append(h("span", { class: "mm-overlay-meta" }, overlayMeta));
    return grid;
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
    video.addEventListener("loadedmetadata", () => {
      if (!o.large && video.videoWidth && video.videoHeight) {
        applyMediaAspect(root, video.videoWidth, video.videoHeight);
      }
      tot.textContent = fmtDur(video.duration);
      durChip.textContent = fmtDur(video.duration);
      paintProgress();
    });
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

  // ---------------------------------------------------------------- voice notes & audio files (persistent player + auto-next + floating popup)
  function seeded(seed, n) {
    let a = 0; for (const c of String(seed)) a = (a * 31 + c.charCodeAt(0)) >>> 0;
    const rnd = () => { a = (a + 0x6d2b79f5) >>> 0; let t = a; t = Math.imul(t ^ (t >>> 15), t | 1); t ^= t + Math.imul(t ^ (t >>> 7), t | 61); return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
    const out = []; let prev = 0.5;
    for (let i = 0; i < n; i++) { prev = prev * 0.45 + rnd() * 0.55; const env = 0.55 + 0.45 * Math.sin((i / n) * Math.PI); out.push(Math.max(0.16, Math.min(1, prev * 1.25 * env + 0.1))); }
    return out;
  }

  const AUDIO_SPEEDS = [1, 1.5, 2];
  const globalAudio = typeof Audio === "function" ? new Audio() : h("audio");
  globalAudio.preload = "metadata";
  const audioListeners = new Set();
  const durationCache = new Map();

  const audioState = {
    track: null,          // { mediaId, src, voice, filename, who, chatId, chatName, onJumpToChat }
    queue: [],            // ordered list of track descriptors from the active conversation
    queueIndex: -1,
    rate: 1,
    view: { inWhatsApp: false, chatId: null, chatName: "", onJumpToChat: null },
    floatRoot: null,
    floatEls: null,
  };

  function collectQueueFromContainer(anchorEl, fallbackTrack) {
    const container = anchorEl?.closest?.(".wa-msgs, .cv-msgs, .mm-thread, [data-thread-msgs]") || anchorEl?.parentElement?.parentElement;
    if (!container) return fallbackTrack ? [fallbackTrack] : [];
    const nodes = [...container.querySelectorAll(".mm-audio[data-mm-audio-id]")];
    const seen = new Set();
    const list = [];
    for (const el of nodes) {
      const id = el.dataset.mmAudioId;
      if (!id || seen.has(id)) continue;
      seen.add(id);
      list.push({
        mediaId: id,
        src: el.dataset.mmAudioSrc || "",
        voice: el.dataset.mmAudioVoice === "1",
        filename: el.dataset.mmAudioName || "Audio",
        who: el.dataset.mmAudioWho || audioState.view.chatName || "",
        chatId: el.dataset.mmAudioChatId || (audioState.view.chatId != null ? String(audioState.view.chatId) : ""),
        chatName: el.dataset.mmAudioChatName || audioState.view.chatName || "",
        onJumpToChat: audioState.view.onJumpToChat || null,
      });
    }
    return list.length ? list : (fallbackTrack ? [fallbackTrack] : []);
  }

  function findInlineAudioEl(mediaId) {
    if (!mediaId) return null;
    try {
      return document.querySelector(`.mm-audio[data-mm-audio-id="${CSS.escape(String(mediaId))}"]`);
    } catch {
      return [...document.querySelectorAll(".mm-audio[data-mm-audio-id]")].find((el) => el.dataset.mmAudioId === String(mediaId)) || null;
    }
  }

  function isViewingActiveTrackInline() {
    if (!audioState.track) return false;
    const hash = String(global.location?.hash || "");
    const onWaRoute = audioState.view.inWhatsApp || hash === "#whatsapp" || hash.startsWith("#whatsapp/") || hash.startsWith("#whatsapp?");
    if (!onWaRoute) return false;
    const inlineEl = findInlineAudioEl(audioState.track.mediaId);
    if (!inlineEl || !inlineEl.isConnected) return false;
    if (audioState.track.chatId && audioState.view.chatId != null) {
      return String(audioState.view.chatId) === String(audioState.track.chatId);
    }
    return true;
  }

  function ensureFloatPopup() {
    if (audioState.floatRoot && audioState.floatRoot.isConnected) return audioState.floatEls;
    const playBtn = h("button", { class: "mm-audio-play mm-float-play", type: "button", "aria-label": "Play" }, icon("play"));
    const titleBtn = h("button", { class: "mm-float-title", type: "button" });
    const sub = h("div", { class: "mm-float-sub" });
    const progressFill = h("div", { class: "mm-float-bar-fill" });
    const progress = h("div", { class: "mm-float-bar", role: "slider", tabindex: "0", "aria-label": "Seek", "aria-valuemin": 0, "aria-valuemax": 100, "aria-valuenow": 0 }, progressFill);
    const timeEl = h("span", { class: "mm-float-time", text: "0:00" });
    const speedBtn = h("button", { class: "mm-speed mm-float-speed", type: "button", title: "Playback speed" }, "1\u00d7");
    const nextBtn = h("button", { class: "mm-iconbtn mm-float-next", type: "button", title: "Next recording", "aria-label": "Next recording" }, icon("right"));
    const closeBtn = h("button", { class: "mm-iconbtn mm-float-close", type: "button", title: "Close", "aria-label": "Close" }, icon("close"));
    const head = h("div", { class: "mm-float-head" }, titleBtn, sub);
    const body = h("div", { class: "mm-float-body" }, head, progress, h("div", { class: "mm-float-meta" }, timeEl, speedBtn));
    const actions = h("div", { class: "mm-float-actions" }, nextBtn, closeBtn);
    const root = h("aside", { class: "mm-audio-float", role: "region", "aria-label": isAr() ? "مشغّل الرسائل الصوتية" : "Voice message player", hidden: true }, playBtn, body, actions);

    playBtn.addEventListener("click", () => {
      if (!audioState.track) return;
      if (globalAudio.paused) globalAudio.play().catch(() => {});
      else globalAudio.pause();
    });
    speedBtn.addEventListener("click", () => cycleAudioSpeed());
    nextBtn.addEventListener("click", () => playNextInQueue());
    closeBtn.addEventListener("click", () => stopGlobalAudio());
    titleBtn.addEventListener("click", () => {
      const t = audioState.track;
      if (!t) return;
      if (t.chatId) {
        global.location.hash = `#whatsapp/${encodeURIComponent(t.chatId)}`;
      } else if (typeof t.onJumpToChat === "function") {
        t.onJumpToChat(t.chatId);
      } else {
        global.location.hash = "#whatsapp";
      }
    });

    const seekFloat = (e) => {
      const dur = isFinite(globalAudio.duration) ? globalAudio.duration : (durationCache.get(audioState.track?.mediaId) || 0);
      if (!dur) return;
      const r = progress.getBoundingClientRect();
      globalAudio.currentTime = Math.max(0, Math.min(1, (e.clientX - r.left) / r.width)) * dur;
      notifyAudioListeners();
    };
    let dragging = false;
    progress.addEventListener("pointerdown", (e) => { dragging = true; progress.setPointerCapture(e.pointerId); seekFloat(e); });
    progress.addEventListener("pointermove", (e) => dragging && seekFloat(e));
    progress.addEventListener("pointerup", () => { dragging = false; });

    document.body.append(root);
    audioState.floatRoot = root;
    audioState.floatEls = { root, playBtn, titleBtn, sub, progress, progressFill, timeEl, speedBtn, nextBtn };
    return audioState.floatEls;
  }

  function syncFloatPopup() {
    const t = audioState.track;
    const active = !!t && (!globalAudio.paused || globalAudio.currentTime > 0.05);
    const shouldShow = active && !isViewingActiveTrackInline();
    if (!shouldShow) {
      if (audioState.floatRoot) audioState.floatRoot.hidden = true;
      return;
    }
    const ui = ensureFloatPopup();
    ui.root.hidden = false;
    const ar = isAr();
    const label = t.chatName || t.who || (t.voice ? (ar ? "رسالة صوتية" : "Voice note") : t.filename);
    const hasNext = audioState.queueIndex >= 0 && audioState.queueIndex + 1 < audioState.queue.length;
    const queueLabel = audioState.queue.length > 1
      ? `${audioState.queueIndex + 1}/${audioState.queue.length}`
      : (t.voice ? (ar ? "رسالة صوتية" : "Voice note") : t.filename);
    ui.titleBtn.textContent = label;
    ui.titleBtn.title = ar ? "العودة إلى المحادثة" : "Return to chat";
    ui.sub.textContent = queueLabel;
    ui.playBtn.replaceChildren(icon(globalAudio.paused ? "play" : "pause"));
    ui.playBtn.setAttribute("aria-label", globalAudio.paused ? "Play" : "Pause");
    const dur = isFinite(globalAudio.duration) ? globalAudio.duration : (durationCache.get(t.mediaId) || 0);
    const pct = dur ? Math.min(100, Math.max(0, (globalAudio.currentTime / dur) * 100)) : 0;
    ui.progressFill.style.width = `${pct.toFixed(1)}%`;
    ui.progress.setAttribute("aria-valuenow", String(Math.round(pct)));
    ui.timeEl.textContent = `${fmtDur(globalAudio.currentTime)} / ${fmtDur(dur)}`;
    ui.speedBtn.textContent = `${audioState.rate}\u00d7`;
    ui.nextBtn.hidden = !hasNext;
  }

  function notifyAudioListeners() {
    for (const fn of [...audioListeners]) {
      try { fn(); } catch { audioListeners.delete(fn); }
    }
    syncFloatPopup();
  }

  function cycleAudioSpeed() {
    audioState.rate = AUDIO_SPEEDS[(AUDIO_SPEEDS.indexOf(audioState.rate) + 1) % AUDIO_SPEEDS.length];
    globalAudio.playbackRate = audioState.rate;
    notifyAudioListeners();
  }

  function startTrack(track, queue, queueIndex) {
    if (!track || !track.src) return;
    // Pause any playing <video> elements
    document.querySelectorAll("video.mm-el").forEach((v) => { if (!v.paused) v.pause(); });
    audioState.track = track;
    if (Array.isArray(queue) && queue.length) {
      audioState.queue = queue;
      audioState.queueIndex = queueIndex >= 0 ? queueIndex : queue.findIndex((x) => x.mediaId === track.mediaId);
    }
    if (globalAudio.src !== new URL(track.src, global.location?.href || "http://localhost").href) {
      globalAudio.src = track.src;
    }
    globalAudio.playbackRate = audioState.rate;
    globalAudio.play().catch(() => {});
    notifyAudioListeners();
  }

  function playNextInQueue() {
    if (!audioState.track) return false;
    // Refresh queue from live DOM if still on the same conversation so new voice notes are picked up
    const liveEl = findInlineAudioEl(audioState.track.mediaId);
    if (liveEl) {
      const refreshed = collectQueueFromContainer(liveEl, audioState.track);
      const idx = refreshed.findIndex((x) => x.mediaId === audioState.track.mediaId);
      if (idx >= 0) {
        audioState.queue = refreshed;
        audioState.queueIndex = idx;
      }
    }
    const nextIdx = audioState.queueIndex + 1;
    if (nextIdx >= 0 && nextIdx < audioState.queue.length) {
      const nextTrack = audioState.queue[nextIdx];
      startTrack(nextTrack, audioState.queue, nextIdx);
      const nextInline = findInlineAudioEl(nextTrack.mediaId);
      if (nextInline && nextInline.isConnected) {
        try { nextInline.scrollIntoView({ block: "nearest", behavior: "smooth" }); } catch {}
      }
      return true;
    }
    return false;
  }

  function stopGlobalAudio() {
    globalAudio.pause();
    globalAudio.currentTime = 0;
    audioState.track = null;
    audioState.queue = [];
    audioState.queueIndex = -1;
    notifyAudioListeners();
  }

  function setAudioContext({ inWhatsApp, chatId, chatName, onJumpToChat } = {}) {
    if (typeof inWhatsApp === "boolean") audioState.view.inWhatsApp = inWhatsApp;
    if (chatId !== undefined) audioState.view.chatId = chatId;
    if (chatName !== undefined) audioState.view.chatName = chatName || "";
    if (onJumpToChat !== undefined) audioState.view.onJumpToChat = onJumpToChat;
    syncFloatPopup();
  }

  function isAudioPlaying() {
    return !!audioState.track && !globalAudio.paused;
  }

  globalAudio.addEventListener("loadedmetadata", () => {
    if (globalAudio.duration === Infinity) {
      globalAudio.currentTime = 1e101;
      globalAudio.addEventListener("timeupdate", function fix() {
        globalAudio.removeEventListener("timeupdate", fix);
        globalAudio.currentTime = 0;
      }, { once: true });
    } else if (isFinite(globalAudio.duration) && audioState.track) {
      durationCache.set(audioState.track.mediaId, globalAudio.duration);
      notifyAudioListeners();
    }
  });
  globalAudio.addEventListener("durationchange", () => {
    if (isFinite(globalAudio.duration) && audioState.track) {
      durationCache.set(audioState.track.mediaId, globalAudio.duration);
      notifyAudioListeners();
    }
  });
  globalAudio.addEventListener("timeupdate", () => {
    if (isFinite(globalAudio.duration) && audioState.track) {
      durationCache.set(audioState.track.mediaId, globalAudio.duration);
    }
    notifyAudioListeners();
  });
  globalAudio.addEventListener("play", notifyAudioListeners);
  globalAudio.addEventListener("pause", notifyAudioListeners);
  globalAudio.addEventListener("ratechange", notifyAudioListeners);
  globalAudio.addEventListener("ended", () => {
    if (playNextInQueue()) return;
    globalAudio.currentTime = 0;
    notifyAudioListeners();
  });
  globalAudio.addEventListener("error", () => {
    notifyAudioListeners();
  });

  global.addEventListener("hashchange", () => {
    const hash = String(global.location?.hash || "");
    if (!hash.startsWith("#whatsapp")) {
      audioState.view.inWhatsApp = false;
    }
    syncFloatPopup();
  });
  global.addEventListener("mm:before-route-leave", (e) => {
    const next = e?.detail?.next;
    if (next && next !== "whatsapp") {
      audioState.view.inWhatsApp = false;
      syncFloatPopup();
    }
  });

  function audioPlayer(msg, ctx) {
    const voice = !!(msg.meta && msg.meta.voice);
    const mediaId = String(msg.media.id);
    const src = mediaSrc(msg.media.id);
    const who = (ctx && typeof ctx.who === "function" ? ctx.who(msg) : "") || audioState.view.chatName || "";
    const N = 38, heights = seeded(mediaId + ":" + (msg.media.size || 0), N);
    const bars = heights.map((v) => h("i", { style: { height: Math.round(v * 100) + "%" } }));
    const wave = h("div", { class: "mm-wave", role: "slider", tabindex: "0", "aria-label": "Seek", "aria-valuemin": 0, "aria-valuemax": 100, "aria-valuenow": 0 }, bars);
    const playBtn = h("button", { class: "mm-audio-play", type: "button", "aria-label": "Play" }, icon("play"));
    const time = h("span", { text: "0:00" });
    const speed = h("button", { class: "mm-speed", type: "button", title: "Playback speed" }, `${audioState.rate}\u00d7`);
    const badge = h("span", { class: "mm-audio-badge" }, icon(voice ? "mic" : "music"));
    const name = voice ? null : h("div", { class: "mm-audio-name", text: msg.media.filename || "Audio" });
    const main = h("div", { class: "mm-audio-main" }, name, wave, h("div", { class: "mm-audio-foot" }, time, speed));
    const root = h("div", {
      class: "mm-audio",
      "data-mm-audio-id": mediaId,
      "data-mm-audio-src": src,
      "data-mm-audio-voice": voice ? "1" : "0",
      "data-mm-audio-name": msg.media.filename || "Audio",
      "data-mm-audio-who": who,
      "data-mm-audio-chat-id": audioState.view.chatId != null ? String(audioState.view.chatId) : "",
      "data-mm-audio-chat-name": audioState.view.chatName || who,
    }, playBtn, main, h("div", { class: "mm-audio-side" }, badge));

    let shown = -1;
    const isThisActive = () => audioState.track && audioState.track.mediaId === mediaId;

    const paint = () => {
      if (!root.isConnected) {
        audioListeners.delete(paint);
        return;
      }
      const active = isThisActive();
      const playing = active && !globalAudio.paused;
      const dur = (active && isFinite(globalAudio.duration))
        ? globalAudio.duration
        : (durationCache.get(mediaId) || Number(msg.meta?.duration || msg.media?.duration || 0) || 0);
      const cur = active ? globalAudio.currentTime : 0;
      const f = dur ? Math.min(1, cur / dur) : 0;
      const on = Math.round(f * N);
      if (on !== shown) {
        bars.forEach((b, i) => b.classList.toggle("mm-on", i < on));
        shown = on;
      }
      wave.setAttribute("aria-valuenow", Math.round(f * 100));
      time.textContent = fmtDur(playing || cur > 0.05 ? cur : dur);
      playBtn.replaceChildren(icon(playing ? "pause" : "play"));
      playBtn.setAttribute("aria-label", playing ? "Pause" : "Play");
      speed.textContent = `${audioState.rate}\u00d7`;
      root.classList.toggle("mm-audio-playing", playing);
    };

    audioListeners.add(paint);
    requestAnimationFrame(() => {
      paint();
      syncFloatPopup();
    });

    const togglePlay = () => {
      if (isThisActive()) {
        if (globalAudio.paused) globalAudio.play().catch(() => {});
        else globalAudio.pause();
        return;
      }
      const thisTrack = {
        mediaId,
        src,
        voice,
        filename: msg.media.filename || "Audio",
        who,
        chatId: root.dataset.mmAudioChatId || (audioState.view.chatId != null ? String(audioState.view.chatId) : ""),
        chatName: root.dataset.mmAudioChatName || audioState.view.chatName || who,
        onJumpToChat: audioState.view.onJumpToChat || null,
      };
      const queue = collectQueueFromContainer(root, thisTrack);
      const idx = queue.findIndex((x) => x.mediaId === mediaId);
      startTrack(thisTrack, queue, idx >= 0 ? idx : 0);
    };

    playBtn.addEventListener("click", togglePlay);
    speed.addEventListener("click", () => cycleAudioSpeed());

    const seekTo = (e) => {
      if (!isThisActive()) togglePlay();
      const dur = isFinite(globalAudio.duration) ? globalAudio.duration : (durationCache.get(mediaId) || 0);
      if (!dur) return;
      const r = wave.getBoundingClientRect();
      globalAudio.currentTime = Math.max(0, Math.min(1, (e.clientX - r.left) / r.width)) * dur;
      notifyAudioListeners();
    };
    let down = false;
    wave.addEventListener("pointerdown", (e) => { down = true; wave.setPointerCapture(e.pointerId); seekTo(e); });
    wave.addEventListener("pointermove", (e) => down && seekTo(e));
    wave.addEventListener("pointerup", () => { down = false; });
    wave.addEventListener("keydown", (e) => {
      if (e.key === "ArrowLeft" && isThisActive()) { globalAudio.currentTime = Math.max(0, globalAudio.currentTime - 5); notifyAudioListeners(); }
      else if (e.key === "ArrowRight" && isThisActive()) { globalAudio.currentTime += 5; notifyAudioListeners(); }
      else if (e.key === " ") { e.preventDefault(); togglePlay(); }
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
    if (msg && msg.locked) {
      bubble.className = `mm-bubble mm-textual ${msg.direction === "out" ? "mm-out" : "mm-in"}`;
      const txt = isAr()
        ? "هذه الرسالة خاصة. اتصل بالإنترنت لعرضها."
        : "This message is private. Get online to see it.";
      bubble.append(h("div", { class: "pv-message", text: txt }));
      return bubble;
    }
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
    const albumSig = Array.isArray(msg.album_items) ? msg.album_items.map((x) => [x.id, x.status, x.media?.id, x.media?.status]) : null;
    return JSON.stringify([msg.direction, msg.type, msg.body, msg.media, msg.source, msg.sent_by, msg.meta, msg.reply_to, msg.context_provider_id, albumSig]);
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
          ref.details.price != null ? `${Number(ref.details.price).toLocaleString("en-US")} ${ref.details.currency || ""}`.trim() : ""].filter(Boolean);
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
    } else if (type === "album" && Array.isArray(msg.album_items) && msg.album_items.length) {
      bubble.classList.add("mm-tight", "mm-media-bubble");
      const hasCap = Boolean((msg.body || "").trim());
      bubble.append(albumGrid(msg, ctx, hasCap ? null : metaEl(msg, prevStatus)));
      if (!hasCap) metaPlaced = true;
      else caption(msg.body);
    } else if (MEDIA_TYPES.has(type)) {
      if (type === "sticker") bubble.classList.add("mm-sticker");
      else {
        bubble.classList.add("mm-tight");
        if (type === "image" || type === "video") bubble.classList.add("mm-media-bubble");
      }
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
      } else if (type === "audio") bubble.append(audioPlayer(msg, ctx));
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
    const reacted = deduped.filter((m) => !absorbed.has(m.id)).map((m) => {
      const s = state.get(m.id);
      return s && s.size ? { ...m, reactions: [...s].map(([direction, emoji]) => ({ direction, emoji })) } : { ...m, reactions: undefined };
    });

    // Group consecutive stored photos/videos from the same sender sent within 2 minutes into WhatsApp-style albums
    const ALBUM_WINDOW_MS = 2 * 60 * 1000;
    const isAlbumEligible = (m) => (
      m
      && (m.type === "image" || m.type === "video")
      && m.media && m.media.status === "stored"
      && !m._optimistic
      && !m.locked
      && !m.reply_to
      && !(m.meta && m.meta.deleted_on_whatsapp)
      && !(m.reactions && m.reactions.length)
    );
    const msgTimeMs = (m) => {
      const d = parseTimestamp(m.timestamp || m.created_at);
      return isNaN(d) ? 0 : d.getTime();
    };

    const grouped = [];
    let i = 0;
    while (i < reacted.length) {
      const first = reacted[i];
      if (!isAlbumEligible(first)) {
        grouped.push(first);
        i++;
        continue;
      }
      const run = [first];
      let j = i + 1;
      const firstHasCap = Boolean((first.body || "").trim());
      let capCount = firstHasCap ? 1 : 0;
      while (j < reacted.length) {
        const cand = reacted[j];
        if (!isAlbumEligible(cand) || cand.direction !== first.direction) break;
        const prev = run[run.length - 1];
        const dt = Math.abs(msgTimeMs(cand) - msgTimeMs(prev));
        if (dt > ALBUM_WINDOW_MS) break;
        const candHasCap = Boolean((cand.body || "").trim());
        // If two separate items both have distinct captions, keep them separate so neither caption is hidden
        if (candHasCap && capCount >= 1) break;
        if (candHasCap) capCount++;
        run.push(cand);
        j++;
      }
      if (run.length >= 2) {
        const last = run[run.length - 1];
        const captionItem = run.find((x) => (x.body || "").trim());
        grouped.push({
          ...last,
          id: first.id,
          provider_id: first.provider_id,
          type: "album",
          body: captionItem ? captionItem.body : "",
          album_items: run,
        });
      } else {
        grouped.push(first);
      }
      i = j;
    }
    return grouped;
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
      stage,
      h("div", { class: "mm-viewer-foot" }, caption));
    stage.append(prev, next);
    const prevOverflow = document.documentElement.style.overflow;
    document.documentElement.style.overflow = "hidden";
    document.body.append(root);
    root.focus();

    let zoom = { s: 1, x: 0, y: 0 }, imgEl = null, reqSeq = 0;
    const clampZoomPan = () => {
      if (!imgEl || zoom.s <= 1) { zoom.x = 0; zoom.y = 0; return; }
      const stageRect = stage.getBoundingClientRect();
      const baseW = imgEl.offsetWidth || stageRect.width;
      const baseH = imgEl.offsetHeight || stageRect.height;
      const maxX = Math.max(0, (baseW * zoom.s - stageRect.width) / 2 + 40);
      const maxY = Math.max(0, (baseH * zoom.s - stageRect.height) / 2 + 40);
      zoom.x = Math.max(-maxX, Math.min(maxX, zoom.x));
      zoom.y = Math.max(-maxY, Math.min(maxY, zoom.y));
    };
    const applyZoom = () => {
      if (imgEl) {
        clampZoomPan();
        imgEl.style.transform = `translate(${zoom.x}px, ${zoom.y}px) scale(${zoom.s})`;
        imgEl.classList.toggle("mm-zoomed", zoom.s > 1);
      }
    };
    const setZoom = (s) => { zoom.s = Math.max(1, Math.min(6, s)); if (zoom.s <= 1.01) { zoom.s = 1; zoom.x = zoom.y = 0; } applyZoom(); };

    function show(i) {
      index = (i + entries.length) % entries.length;
      const it = entries[index], seq = ++reqSeq;
      stage.querySelectorAll(":scope > :not(.mm-viewer-nav)").forEach((n) => n.remove());
      tools.replaceChildren();
      zoom = { s: 1, x: 0, y: 0 }; imgEl = null;
      title.textContent = it.name || "Media";
      sub.textContent = [it.who, it.time ? fmtFull(it.time) : "", it.size ? fmtSize(it.size) : ""].filter(Boolean).join(" \u00b7 ");
      count.textContent = entries.length > 1 ? `${index + 1} / ${entries.length}` : "";
      count.hidden = entries.length <= 1;
      caption.textContent = it.caption || "";
      dl.href = it.download || it.src; dl.setAttribute("download", it.name || "media");
      prev.hidden = next.hidden = entries.length < 2;
      if (it.kind === "image") {
        const loader = h("div", { class: "mm-viewer-loading" }, h("span", { class: "mm-spin" }));
        imgEl = h("img", { src: it.src, alt: it.caption || it.name, class: "mm-viewer-img-loading", draggable: "false" });
        const onReady = () => {
          loader.remove();
          imgEl?.classList.remove("mm-viewer-img-loading");
        };
        imgEl.addEventListener("load", onReady, { once: true });
        imgEl.addEventListener("error", () => {
          loader.remove();
          imgEl?.replaceWith(brokenCard("Photo unavailable", "Could not load the full-resolution photo.", () => show(index)));
        }, { once: true });
        stage.append(loader, imgEl);
        if (imgEl.complete && imgEl.naturalWidth) onReady();
        tools.append(
          iconBtn("zoomOut", "Zoom out", () => setZoom(zoom.s / 1.4)),
          iconBtn("zoomIn", "Zoom in", () => setZoom(zoom.s * 1.4)),
        );
        imgEl.addEventListener("dblclick", () => setZoom(zoom.s > 1 ? 1 : 2.5));
        let drag = null;
        imgEl.addEventListener("pointerdown", (e) => { if (zoom.s > 1) { drag = { x: e.clientX - zoom.x, y: e.clientY - zoom.y }; imgEl.setPointerCapture(e.pointerId); } });
        imgEl.addEventListener("pointermove", (e) => { if (drag) { zoom.x = e.clientX - drag.x; zoom.y = e.clientY - drag.y; applyZoom(); } });
        imgEl.addEventListener("pointerup", () => { drag = null; });
        imgEl.addEventListener("pointercancel", () => { drag = null; });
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
    setAudioContext,
    isAudioPlaying,
    stopAudio: stopGlobalAudio,
  };
})(window);
