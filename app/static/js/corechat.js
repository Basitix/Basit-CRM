/**
 * CoreChat — Stateless Conversational AI Copilot for CoreCRM (RTL Arabic).
 *
 * - Icon-to-icon conversational thread from the very first moment it opens.
 * - Strictly stateless per-message queries (zero carried-over filters across turns).
 * - Per-message applied_filters pills rendered inside each AI turn.
 * - Clean 3-tier property/CRM cards with monochrome Lucide SVG icons (zero OS emojis).
 */
import { api, esc } from "./api.js";
import { brandMarkSvg } from "./components/logo.js";
import { currentLanguage, translateText } from "./i18n.js";

const DEFAULT_STARTER_QUERIES = [
  "شقق متاحة في المنصورة بأقل من 2 مليون",
  "مين العملاء اللي منتظرين رد؟",
  "لخص لي الرسائل غير المقروءة",
  "ما هي مهامي المفتوحة اليوم؟",
];

/** Clean greeting emoji noise rendered by API fallbacks while preserving real data. */
function stripUiEmoji(text) {
  return String(text || "").replace(/\s*[\u{1F44B}\u{2728}]\s*/gu, " ").replace(/\s{2,}/g, " ").trim();
}

/** Crisp monochrome SVG icons (14px-16px, stroke-width 1.5). */
function lucideIcon(name, size = 15) {
  const s = `width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"`;
  switch (name) {
    case "send":
      return `<svg ${s}><path d="m22 2-7 20-4-9-9-4Z"/><path d="M22 2 11 13"/></svg>`;
    case "square":
      return `<svg ${s}><rect width="12" height="12" x="6" y="6" rx="2" fill="currentColor" stroke="none"/></svg>`;
    case "rotate-ccw":
      return `<svg ${s}><path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"/><path d="M3 3v5h5"/></svg>`;
    case "x":
      return `<svg ${s}><path d="M18 6 6 18"/><path d="m6 6 12 12"/></svg>`;
    case "user":
      return `<svg ${s}><path d="M19 21v-2a4 4 0 0 0-4-4H9a4 4 0 0 0-4 4v2"/><circle cx="12" cy="7" r="4"/></svg>`;
    case "filter":
      return `<svg ${s}><polygon points="22 3 2 3 10 12.46 10 19 14 21 14 12.46 22 3"/></svg>`;
    case "map-pin":
      return `<svg ${s}><path d="M20 10c0 4.993-5.539 10.193-7.399 11.799a1 1 0 0 1-1.202 0C9.539 20.193 4 14.993 4 10a8 8 0 0 1 16 0"/><circle cx="12" cy="10" r="3"/></svg>`;
    case "external-link":
      return `<svg ${s}><path d="M15 3h6v6"/><path d="M10 14 21 3"/><path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/></svg>`;
    case "copy":
      return `<svg ${s}><rect width="14" height="14" x="8" y="8" rx="2" ry="2"/><path d="M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2"/></svg>`;
    case "check":
      return `<svg ${s}><path d="M20 6 9 17l-5-5"/></svg>`;
    case "message-square":
      return `<svg ${s}><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/></svg>`;
    case "phone":
      return `<svg ${s}><path d="M22 16.92v3a2 2 0 0 1-2.18 2 19.79 19.79 0 0 1-8.63-3.07 19.5 19.5 0 0 1-6-6 19.79 19.79 0 0 1-3.07-8.67A2 2 0 0 1 4.11 2h3a2 2 0 0 1 2 1.72 12.84 12.84 0 0 0 .7 2.81 2 2 0 0 1-.45 2.11L8.09 9.91a16 16 0 0 0 6 6l1.27-1.27a2 2 0 0 1 2.11-.45 12.84 12.84 0 0 0 2.81.7A2 2 0 0 1 22 16.92z"/></svg>`;
    case "check-square":
      return `<svg ${s}><rect width="18" height="18" x="3" y="3" rx="2"/><path d="m9 12 2 2 4-4"/></svg>`;
    case "building-2":
      return `<svg ${s}><path d="M6 22V4a2 2 0 0 1 2-2h8a2 2 0 0 1 2 2v18Z"/><path d="M6 12H4a2 2 0 0 0-2 2v6a2 2 0 0 0 2 2h2"/><path d="M18 9h2a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2h-2"/><path d="M10 6h4"/><path d="M10 10h4"/><path d="M10 14h4"/><path d="M10 18h4"/></svg>`;
    case "users":
      return `<svg ${s}><path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/></svg>`;
    case "alert-circle":
      return `<svg ${s}><circle cx="12" cy="12" r="10"/><line x1="12" x2="12" y1="8" y2="12"/><line x1="12" x2="12.01" y1="16" y2="16"/></svg>`;
    case "arrow-down":
      return `<svg ${s}><path d="M12 5v14"/><path d="m19 12-7 7-7-7"/></svg>`;
    case "chevron-left":
      return `<svg ${s}><path d="m15 18-6-6 6-6"/></svg>`;
    case "chevron-right":
      return `<svg ${s}><path d="m9 18 6-6-6-6"/></svg>`;
    case "search":
    default:
      return `<svg ${s}><circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/></svg>`;
  }
}

async function copyToClipboard(text) {
  const str = String(text ?? "");
  if (!str) return false;
  if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
    try {
      await navigator.clipboard.writeText(str);
      return true;
    } catch {
      // Fallback below (common on non-HTTPS origins)
    }
  }
  try {
    const ta = document.createElement("textarea");
    ta.value = str;
    ta.setAttribute("readonly", "");
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    ta.style.pointerEvents = "none";
    document.body.appendChild(ta);
    ta.select();
    const ok = document.execCommand("copy");
    document.body.removeChild(ta);
    return ok;
  } catch {
    return false;
  }
}

function inferThinkingLabel(queryText) {
  const q = String(queryText || "").toLowerCase();
  if (/(عميل|عملاء|عملا|مردوش|منتظرين|contact|client)/.test(q)) {
    return "جاري البحث في العملاء...";
  }
  if (/(رسائل|رسالة|رساله|محادث|مقروء|واتساب|message|unread)/.test(q)) {
    return "جاري البحث في الرسائل...";
  }
  if (/(مهام|مهمة|مهمه|تاسك|task)/.test(q)) {
    return "جاري مراجعة المهام...";
  }
  if (/(شقة|شقه|شقق|فيلا|فلل|عقار|دوبلكس|متر|مليون|كاش|تقسيط|لقطة|لقطه|apartment|villa|property)/.test(q)) {
    return "جاري البحث في العقارات...";
  }
  return "جاري التفكير...";
}

class CoreChatWidget {
  constructor() {
    this.isOpen = false;
    this.conversation = []; // Array of { id, type: 'user'|'bot', text, status, data, thinkingLabel, isGreeting }
    this.isLoading = false;
    this.abortController = null;
    this.greetingLoaded = false;
    this.userInfo = { first_name: "", initials: "" };
    this.suggestedQueries = [...DEFAULT_STARTER_QUERIES];
    this.rootEl = null;
    this._globalListenersBound = false;
    this._isDocked = false;
    this._dockSide = "right";
    this._isPeeking = false;
    this._peekHideTimer = null;
    this._dockCheckTimer = null;
    this._dockObserver = null;
  }

  mount() {
    if (document.getElementById("corechat-root")) return;

    const root = document.createElement("div");
    root.id = "corechat-root";
    root.className = "corechat-widget";
    document.body.appendChild(root);
    this.rootEl = root;
    this.renderShell();
    this.bindGlobalEvents();
    this.syncLanguageDir();
    this.initDockAvoidance();
  }

  hasUserMessages() {
    return this.conversation.some((m) => m.type === "user");
  }

  renderShell() {
    if (!this.rootEl) return;
    this.rootEl.innerHTML = `
      <!-- Floating Launcher Button -->
      <button class="corechat-launcher${this.isOpen ? " is-active" : ""}" id="corechat-launcher" type="button" aria-label="فتح مساعد CoreChat" title="CoreChat">
        <span class="corechat-launcher-inner">
          ${brandMarkSvg({ className: "brand-svg-mark corechat-logo-svg", size: 22 })}
        </span>
      </button>

      <!-- Conversational Copilot Panel -->
      <section class="corechat-panel${this.isOpen ? " is-open" : ""}" id="corechat-panel" aria-label="مساعد CoreChat" role="dialog" aria-modal="false" ${this.isOpen ? "" : "hidden"}>
        <!-- Minimal Header -->
        <header class="corechat-header">
          <div class="corechat-header-brand">
            <span class="corechat-brand-icon" aria-hidden="true">
              ${brandMarkSvg({ className: "brand-svg-mark corechat-logo-svg", size: 18 })}
            </span>
            <div class="corechat-title-row">
              <span class="corechat-title">CoreChat</span>
              <span class="corechat-live-dot" title="متصل"></span>
            </div>
          </div>
          <div class="corechat-header-actions">
            <button class="corechat-btn-restart${this.hasUserMessages() ? "" : " hidden"}" id="corechat-restart-btn" type="button" title="بدء محادثة جديدة" aria-label="إعادة بدء">
              ${lucideIcon("rotate-ccw", 14)}
              <span>إعادة بدء</span>
            </button>
            <button class="corechat-btn-close" id="corechat-close-btn" type="button" aria-label="إغلاق CoreChat">
              ${lucideIcon("x", 16)}
            </button>
          </div>
        </header>

        <!-- Icon-to-Icon Conversational Thread -->
        <div class="corechat-body-wrap">
          <div class="corechat-body" id="corechat-body" tabindex="-1">
            <div class="corechat-feed" id="corechat-feed"></div>
          </div>
          <button
            class="corechat-scroll-bottom hidden"
            id="corechat-scroll-bottom"
            type="button"
            aria-label="الانتقال لآخر المحادثة"
            title="الانتقال لآخر المحادثة"
          >
            ${lucideIcon("arrow-down", 16)}
          </button>
        </div>

        <!-- Suggested Chips + Pill Input Composer -->
        <footer class="corechat-footer">
          <div class="corechat-suggestions-wrap" id="corechat-suggestions-wrap">
            <button class="corechat-strip-nav is-prev" id="corechat-strip-prev" type="button" aria-label="تمرير لليمين">
              ${lucideIcon("chevron-right", 14)}
            </button>
            <div class="corechat-suggestions-strip" id="corechat-suggestions-strip" aria-label="اقتراحات سريعة"></div>
            <button class="corechat-strip-nav is-next" id="corechat-strip-next" type="button" aria-label="تمرير لليسار">
              ${lucideIcon("chevron-left", 14)}
            </button>
          </div>
          <form class="corechat-input-form" id="corechat-input-form">
            <div class="corechat-input-wrapper">
              <input
                type="text"
                class="corechat-input"
                id="corechat-input"
                placeholder="ابحث عن عقار أو عميل"
                autocomplete="off"
                spellcheck="false"
              />
              <button class="corechat-btn-send" id="corechat-btn-send" type="submit" aria-label="إرسال">
                ${lucideIcon("send", 15)}
              </button>
            </div>
          </form>
        </footer>
      </section>
    `;
    this.bindEvents();
    this.updateSendButtonState();
    this.renderSuggestions();
  }

  bindEvents() {
    const panel = document.getElementById("corechat-panel");
    const launcher = document.getElementById("corechat-launcher");
    const closeBtn = document.getElementById("corechat-close-btn");
    const restartBtn = document.getElementById("corechat-restart-btn");
    const form = document.getElementById("corechat-input-form");
    const input = document.getElementById("corechat-input");
    const sendBtn = document.getElementById("corechat-btn-send");
    const strip = document.getElementById("corechat-suggestions-strip");
    const prevBtn = document.getElementById("corechat-strip-prev");
    const nextBtn = document.getElementById("corechat-strip-next");
    const body = document.getElementById("corechat-body");
    const scrollBottomBtn = document.getElementById("corechat-scroll-bottom");

    if (body) {
      body.addEventListener("scroll", () => this.updateScrollBottomButton(), { passive: true });
    }
    if (scrollBottomBtn) {
      scrollBottomBtn.addEventListener("click", () => this.scrollToBottom());
    }

    launcher.addEventListener("pointerdown", (e) => {
      if (e.pointerType === "touch" && this._isDocked && !this._isPeeking) {
        this._suppressNextClick = true;
        this.setPeeking(true);
      }
    });
    launcher.addEventListener("click", () => {
      if (this._suppressNextClick) {
        this._suppressNextClick = false;
        return;
      }
      this.toggle();
      this.scheduleDockCheck(60);
    });
    closeBtn.addEventListener("click", () => {
      this.close();
      this.scheduleDockCheck(60);
    });
    restartBtn.addEventListener("click", () => this.restart());

    sendBtn.addEventListener("click", (e) => {
      if (this.isLoading) {
        e.preventDefault();
        this.stopGeneration();
      }
    });

    let lastPulseAt = 0;
    input.addEventListener("input", () => {
      const now = performance.now();
      if (now - lastPulseAt >= 180) {
        lastPulseAt = now;
        globalThis.CoreBrain?.pulse("temporal", { label: "Listening as you type...", duration: 420 });
      }
    });

    form.addEventListener("submit", (e) => {
      e.preventDefault();
      if (this.isLoading) {
        this.stopGeneration();
        return;
      }
      const text = input.value.trim();
      if (!text) return;
      input.value = "";
      this.sendQuery(text);
    });

    // Delegated click handler for ALL interactive buttons inside CoreChat panel
    panel.addEventListener("click", (e) => {
      const chip = e.target.closest(".corechat-suggestion-chip");
      if (chip) {
        if (this._justDragged) {
          this._justDragged = false;
          return;
        }
        if (this.isLoading) return;
        const q = chip.dataset.query;
        if (q) this.sendQuery(q);
        return;
      }

      const actionBtn = e.target.closest(".corechat-card-action");
      if (actionBtn) {
        e.preventDefault();
        this.handleCardAction(actionBtn);
      }
    });

    // Swipe / drag-to-scroll + mouse wheel horizontal scroll on suggestions strip
    if (strip) {
      let isPointerDown = false;
      let startX = 0;
      let startScrollLeft = 0;
      let moved = false;

      strip.addEventListener("pointerdown", (e) => {
        if (e.pointerType === "mouse" && e.button !== 0) return;
        isPointerDown = true;
        moved = false;
        this._justDragged = false;
        startX = e.clientX;
        startScrollLeft = strip.scrollLeft;
        strip.classList.add("is-dragging");
      });

      strip.addEventListener("pointermove", (e) => {
        if (!isPointerDown) return;
        const dx = e.clientX - startX;
        if (Math.abs(dx) > 6) {
          moved = true;
          this._justDragged = true;
          strip.scrollLeft = startScrollLeft - dx;
        }
      });

      const endDrag = () => {
        if (!isPointerDown) return;
        isPointerDown = false;
        strip.classList.remove("is-dragging");
        if (moved) {
          setTimeout(() => { this._justDragged = false; }, 60);
        }
      };
      strip.addEventListener("pointerup", endDrag);
      strip.addEventListener("pointercancel", endDrag);
      strip.addEventListener("pointerleave", endDrag);

      // Translate vertical mouse wheel into horizontal chip scroll
      strip.addEventListener("wheel", (e) => {
        if (Math.abs(e.deltaY) > Math.abs(e.deltaX)) {
          e.preventDefault();
          strip.scrollLeft += e.deltaY;
        }
      }, { passive: false });
    }

    // Left / Right scroll buttons for desktop & touch convenience
    prevBtn?.addEventListener("click", () => {
      if (!strip) return;
      const dir = this.rootEl?.classList.contains("is-rtl") ? 1 : -1;
      strip.scrollBy({ left: dir * 180, behavior: "smooth" });
    });
    nextBtn?.addEventListener("click", () => {
      if (!strip) return;
      const dir = this.rootEl?.classList.contains("is-rtl") ? -1 : 1;
      strip.scrollBy({ left: dir * 180, behavior: "smooth" });
    });
  }

  bindGlobalEvents() {
    if (this._globalListenersBound) return;
    this._globalListenersBound = true;

    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && this.isOpen) {
        this.close();
      }
    });

    window.addEventListener("mm:language-changed", () => {
      const prevInput = document.getElementById("corechat-input")?.value || "";
      this.renderShell();
      this.syncLanguageDir();
      const nextInput = document.getElementById("corechat-input");
      if (nextInput && prevInput) nextInput.value = prevInput;
      this.renderConversation();
    });
  }

  syncLanguageDir() {
    const lang = currentLanguage();
    const isAr = lang !== "en";
    if (this.rootEl) {
      this.rootEl.setAttribute("dir", isAr ? "rtl" : "ltr");
      this.rootEl.classList.toggle("is-rtl", isAr);
    }
  }

  toggle() {
    if (this.isOpen) this.close();
    else this.open();
  }

  open() {
    this.isOpen = true;
    const panel = document.getElementById("corechat-panel");
    const launcher = document.getElementById("corechat-launcher");
    panel.hidden = false;
    requestAnimationFrame(() => {
      panel.classList.add("is-open");
      launcher.classList.add("is-active");
    });

    const input = document.getElementById("corechat-input");
    setTimeout(() => input?.focus(), 150);

    if (!this.greetingLoaded && !this.conversation.length) {
      this.loadGreeting();
    } else {
      this.renderConversation();
    }
  }

  close() {
    this.isOpen = false;
    const panel = document.getElementById("corechat-panel");
    const launcher = document.getElementById("corechat-launcher");
    panel.classList.remove("is-open");
    launcher.classList.remove("is-active");
    setTimeout(() => {
      if (!this.isOpen) panel.hidden = true;
    }, 280);
  }

  async loadGreeting() {
    this.greetingLoaded = true;
    try {
      const data = await api("/corechat/greeting");
      const greetingText = stripUiEmoji(data.reply_text || data.greeting) || "اكتب مواصفات العقار أو اسم العميل للبحث في قاعدة البيانات";
      this.userInfo = {
        first_name: data.user?.first_name || "",
        initials: data.user?.initials || "",
      };
      this.suggestedQueries = Array.isArray(data.suggested_queries) && data.suggested_queries.length
        ? data.suggested_queries
        : [...DEFAULT_STARTER_QUERIES];

      if (!this.conversation.length) {
        this.conversation.push({
          id: `greet_${Date.now()}`,
          type: "bot",
          isGreeting: true,
          status: "chat",
          data: { reply_text: greetingText, applied_filters: [], cards: [] },
        });
      }
      this.renderConversation();
      this.renderSuggestions();
    } catch {
      if (!this.conversation.length) {
        this.conversation.push({
          id: `greet_${Date.now()}`,
          type: "bot",
          isGreeting: true,
          status: "chat",
          data: {
            reply_text: "اكتب مواصفات العقار أو اسم العميل للبحث في قاعدة البيانات",
            applied_filters: [],
            cards: [],
          },
        });
      }
      this.suggestedQueries = [...DEFAULT_STARTER_QUERIES];
      this.renderConversation();
      this.renderSuggestions();
    }
  }

  updateScrollBottomButton() {
    const body = document.getElementById("corechat-body");
    const btn = document.getElementById("corechat-scroll-bottom");
    if (!body || !btn) return;
    const distanceFromBottom = body.scrollHeight - body.scrollTop - body.clientHeight;
    btn.classList.toggle("hidden", distanceFromBottom <= 36);
  }

  scrollToBottom() {
    const body = document.getElementById("corechat-body");
    if (!body) return;
    requestAnimationFrame(() => {
      body.scrollTo({ top: body.scrollHeight, behavior: "smooth" });
      setTimeout(() => this.updateScrollBottomButton(), 260);
    });
  }

  scrollToMessageStart(msgId) {
    const body = document.getElementById("corechat-body");
    if (!body) return;
    requestAnimationFrame(() => {
      const target = msgId
        ? body.querySelector(`.corechat-msg-row[data-msg-id="${CSS.escape(String(msgId))}"]`)
        : null;
      if (!target) {
        body.scrollTo({ top: body.scrollHeight, behavior: "smooth" });
        setTimeout(() => this.updateScrollBottomButton(), 260);
        return;
      }
      const targetTop = Math.max(0, target.offsetTop - 12);
      body.scrollTo({ top: targetTop, behavior: "smooth" });
      this.updateScrollBottomButton();
      setTimeout(() => this.updateScrollBottomButton(), 260);
    });
  }

  updateHeaderControls() {
    const restartBtn = document.getElementById("corechat-restart-btn");
    if (restartBtn) {
      restartBtn.classList.toggle("hidden", !this.hasUserMessages());
    }
  }

  updateSendButtonState() {
    const btn = document.getElementById("corechat-btn-send");
    if (!btn) return;
    if (this.isLoading) {
      btn.classList.add("is-stop");
      btn.setAttribute("aria-label", "إيقاف");
      btn.setAttribute("title", "إيقاف");
      btn.innerHTML = lucideIcon("square", 14);
    } else {
      btn.classList.remove("is-stop");
      btn.setAttribute("aria-label", "إرسال");
      btn.setAttribute("title", "إرسال");
      btn.innerHTML = lucideIcon("send", 15);
    }
  }

  stopGeneration() {
    if (this.abortController) {
      this.abortController.abort();
      this.abortController = null;
    }
  }

  renderUserAvatar() {
    const initial = (this.userInfo.initials || "").trim();
    if (initial) {
      return `<div class="corechat-msg-avatar user-avatar" aria-hidden="true"><span>${esc(initial)}</span></div>`;
    }
    return `<div class="corechat-msg-avatar user-avatar" aria-hidden="true">${lucideIcon("user", 15)}</div>`;
  }

  renderBotAvatar() {
    return `<div class="corechat-msg-avatar bot-avatar" aria-hidden="true">${brandMarkSvg({ className: "brand-svg-mark corechat-logo-svg", size: 16 })}</div>`;
  }

  renderSuggestions() {
    const wrap = document.getElementById("corechat-suggestions-wrap");
    const strip = document.getElementById("corechat-suggestions-strip");
    if (!strip) return;
    const queries = (this.suggestedQueries || []).filter(Boolean);
    if (!queries.length) {
      strip.innerHTML = "";
      wrap?.classList.add("hidden");
      return;
    }
    wrap?.classList.remove("hidden");
    strip.innerHTML = queries
      .map((q) => `
        <button class="corechat-suggestion-chip" type="button" data-query="${esc(q)}">
          ${esc(q)}
        </button>
      `)
      .join("");
  }

  renderConversation(scrollMode = "bottom", focusMsgId = null) {
    const feed = document.getElementById("corechat-feed");
    if (!feed) return;

    this.updateHeaderControls();

    feed.innerHTML = this.conversation.map((msg, idx) => {
      // User Message Row (Icon-to-Icon)
      if (msg.type === "user") {
        return `
          <div class="corechat-msg-row user-row" data-msg-id="${esc(msg.id || `u_${idx}`)}">
            ${this.renderUserAvatar()}
            <div class="corechat-user-bubble">
              <span class="corechat-user-text">${esc(msg.text)}</span>
            </div>
          </div>
        `;
      }

      // Bot Thinking / Tool-Use Row
      if (msg.status === "searching") {
        return `
          <div class="corechat-msg-row bot-row searching-row" id="corechat-searching-${idx}" data-msg-id="${esc(msg.id || `b_${idx}`)}">
            ${this.renderBotAvatar()}
            <div class="corechat-bot-col">
              <div class="corechat-thinking-pill">
                <span class="corechat-thinking-pulse"></span>
                <span>${esc(msg.thinkingLabel || "جاري البحث...")}</span>
              </div>
            </div>
          </div>
        `;
      }

      // Bot Error / Aborted Row
      if (msg.status === "error") {
        return `
          <div class="corechat-msg-row bot-row" data-msg-id="${esc(msg.id || `b_${idx}`)}">
            ${this.renderBotAvatar()}
            <div class="corechat-bot-col">
              <div class="corechat-bot-bubble is-error" role="alert">
                <span class="corechat-inline-icon">${lucideIcon("alert-circle", 15)}</span>
                <span>${esc(msg.error || "حصل خطأ أثناء البحث. جرب مرة تانية.")}</span>
              </div>
            </div>
          </div>
        `;
      }

      // Bot Reply Row (reply_text -> per-message applied_filters -> summary/breakdown -> cards)
      const res = msg.data || {};
      const replyText = res.reply_text || res.headline || "";
      const rawApplied = Array.isArray(res.applied_filters) ? res.applied_filters : [];
      const fallbackPills = !rawApplied.length && Array.isArray(res.filter_pills)
        ? res.filter_pills.map((p) => ({
            key: p.field || p.id || "filter",
            label: p.label && p.display_value ? `${p.label}: ${p.display_value}` : (p.display_value || p.label || ""),
            relaxed: false,
          })).filter((p) => p.label)
        : [];
      const appliedFilters = rawApplied.length ? rawApplied : fallbackPills;
      const cards = Array.isArray(res.cards) ? res.cards : [];
      const hasSummary = res.summary && Object.keys(res.summary).length > 0;
      const hasBreakdown = Array.isArray(res.breakdown) && res.breakdown.length > 0;

      return `
        <div class="corechat-msg-row bot-row" data-msg-id="${esc(msg.id || `b_${idx}`)}">
          ${this.renderBotAvatar()}
          <div class="corechat-bot-col">
            ${replyText ? `<div class="corechat-bot-bubble">${esc(replyText)}</div>` : ""}

            ${appliedFilters.length ? `
              <div class="corechat-msg-filters" aria-label="الفلاتر المطبقة">
                ${appliedFilters.map((f) => `
                  <span class="corechat-msg-filter-pill${f.relaxed ? " is-relaxed" : ""}">
                    ${lucideIcon("filter", 11)}
                    <span>${esc(f.label)}</span>
                  </span>
                `).join("")}
              </div>
            ` : ""}

            ${hasSummary ? this.renderSummary(res.summary) : ""}
            ${hasBreakdown ? this.renderBreakdown(res.breakdown) : ""}

            ${cards.length ? `
              <div class="corechat-cards-list">
                ${cards.map((c) => this.renderSingleCard(c)).join("")}
              </div>
            ` : ""}
          </div>
        </div>
      `;
    }).join("");

    if (scrollMode === "msg-start") {
      this.scrollToMessageStart(focusMsgId);
    } else if (scrollMode !== "none") {
      this.scrollToBottom();
    } else {
      requestAnimationFrame(() => this.updateScrollBottomButton());
    }
  }

  renderSummary(summary) {
    if (!summary || typeof summary !== "object") return "";
    const entries = Object.entries(summary).filter(([k]) => k !== "currency");
    if (!entries.length) return "";
    const lang = currentLanguage();

    return `
      <div class="corechat-summary-grid">
        ${entries.map(([k, v]) => {
          const rawLabel = k.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
          const label = translateText(rawLabel, lang);
          let valStr = typeof v === "number" ? v.toLocaleString("en-US") : translateText(String(v), lang);
          if (k.toLowerCase().includes("price") || k.toLowerCase().includes("budget")) {
            valStr += " ج.م";
          } else if (k.toLowerCase().includes("percentage")) {
            valStr += "%";
          }
          return `
            <div class="corechat-summary-tile">
              <span class="corechat-tile-label">${esc(label)}</span>
              <span class="corechat-tile-value">${esc(valStr)}</span>
            </div>
          `;
        }).join("")}
      </div>
    `;
  }

  renderBreakdown(breakdown) {
    if (!Array.isArray(breakdown) || !breakdown.length) return "";
    const lang = currentLanguage();
    return `
      <div class="corechat-breakdown-card">
        <div class="corechat-breakdown-list">
          ${breakdown.map((item) => {
            const entityKey = Object.keys(item).find((k) => !["property_count", "demand_count", "count", "percentage", "available_inventory", "inventory_deficit", "pending_tasks", "unanswered_count", "replies_today", "avg_response_minutes", "assigned_clients"].includes(k)) || "item";
            const entityVal = item[entityKey] ? translateText(String(item[entityKey]), lang) : "غير محدد";
            const countVal = item.property_count ?? item.demand_count ?? item.pending_tasks ?? item.unanswered_count ?? item.replies_today ?? item.assigned_clients ?? item.count ?? "";
            const pctVal = item.percentage !== undefined ? `${item.percentage}%` : "";
            return `
              <div class="corechat-breakdown-row">
                <span class="corechat-breakdown-label">${esc(entityVal)}</span>
                <span class="corechat-breakdown-val">
                  <b>${esc(countVal !== "" ? String(countVal) : "")}</b>
                  ${pctVal ? `<small class="corechat-breakdown-pct">(${esc(pctVal)})</small>` : ""}
                </span>
              </div>
            `;
          }).join("")}
        </div>
      </div>
    `;
  }

  renderSingleCard(card) {
    if (card.card_type === "identity") {
      return this.renderIdentityCard(card);
    }

    const isProperty = card.card_type === "property";
    const statusVariant = card.badge_variant || "neutral";

    const badgeHtml = card.badge ? `
      <span class="corechat-status-badge badge-${esc(statusVariant)}">
        <span class="corechat-status-dot"></span>
        <span>${esc(card.badge)}</span>
      </span>
    ` : "";

    const metaItems = Array.isArray(card.meta_items) && card.meta_items.length
      ? card.meta_items
      : (card.metadata || []).slice(0, 4).map((m) => String(m.value ?? "")).filter(Boolean);

    const metaStripHtml = metaItems.length ? `
      <div class="corechat-card-meta-strip">
        ${metaItems.map((item) => `<span class="corechat-meta-token">${esc(item)}</span>`).join('<span class="corechat-meta-sep" aria-hidden="true">•</span>')}
      </div>
    ` : "";

    const locationHtml = (isProperty && card.location) ? `
      <div class="corechat-card-location">
        ${lucideIcon("map-pin", 13)}
        <span>${esc(card.location)}</span>
      </div>
    ` : (!isProperty && card.subtitle ? `
      <p class="corechat-card-sub">${esc(card.subtitle)}</p>
    ` : "");

    const actionsHtml = (card.actions || []).map((a) => `
      <button
        class="corechat-card-action btn-${esc(a.variant || "primary")}"
        type="button"
        data-action-type="${esc(a.action_type)}"
        data-target="${esc(a.target)}"
      >
        ${a.icon ? `<span class="corechat-action-icon">${lucideIcon(a.icon, 14)}</span>` : ""}
        <span class="corechat-action-label">${esc(a.label || "")}</span>
      </button>
    `).join("");

    return `
      <article class="corechat-card card-${esc(card.card_type)}" data-id="${esc(card.id)}">
        <!-- Tier 1: Header (Title + Bold Price + Status Badge) -->
        <header class="corechat-card-head">
          <div class="corechat-card-title-group">
            <h4 class="corechat-card-title">${esc(card.title)}</h4>
            ${card.price_display ? `<div class="corechat-card-price">${esc(card.price_display)}</div>` : ""}
          </div>
          ${badgeHtml}
        </header>

        ${locationHtml}

        <!-- Tier 2: Clean Inline Meta Strip -->
        ${metaStripHtml}

        <!-- Tier 3: Footer Actions -->
        ${actionsHtml ? `<footer class="corechat-card-actions">${actionsHtml}</footer>` : ""}
      </article>
    `;
  }

  renderIdentityCard(card) {
    const capabilities = Array.isArray(card.metadata) ? card.metadata : [];
    const traits = Array.isArray(card.meta_items) ? card.meta_items : [];
    const actionsHtml = (card.actions || []).map((a) => `
      <button
        class="corechat-card-action btn-${esc(a.variant || "primary")}"
        type="button"
        data-action-type="${esc(a.action_type)}"
        data-target="${esc(a.target)}"
      >
        ${a.icon ? `<span class="corechat-action-icon">${lucideIcon(a.icon, 14)}</span>` : ""}
        <span class="corechat-action-label">${esc(a.label || "")}</span>
      </button>
    `).join("");

    return `
      <article class="corechat-card corechat-identity-card" data-id="${esc(card.id)}">
        <header class="corechat-identity-head">
          <div class="corechat-identity-brand">
            <span class="corechat-identity-mark" aria-hidden="true">
              ${brandMarkSvg({ className: "brand-svg-mark corechat-logo-svg", size: 20 })}
            </span>
            <div class="corechat-identity-titles">
              <h4 class="corechat-identity-name">${esc(card.title || "CoreChat")}</h4>
              ${card.subtitle ? `<p class="corechat-identity-sub">${esc(card.subtitle)}</p>` : ""}
            </div>
          </div>
          ${card.badge ? `
            <span class="corechat-status-badge badge-${esc(card.badge_variant || "success")}">
              <span class="corechat-status-dot"></span>
              <span>${esc(card.badge)}</span>
            </span>
          ` : ""}
        </header>

        ${traits.length ? `
          <div class="corechat-identity-traits">
            ${traits.map((t) => `<span class="corechat-identity-trait">${esc(t)}</span>`).join("")}
          </div>
        ` : ""}

        ${capabilities.length ? `
          <div class="corechat-identity-guide">
            <div class="corechat-identity-guide-title">كيف تستخدمني؟ اضغط على أي مثال للتجربة:</div>
            <div class="corechat-identity-list">
              ${capabilities.map((item) => `
                <button
                  class="corechat-identity-example corechat-card-action"
                  type="button"
                  data-action-type="run_query"
                  data-target="${esc(item.value)}"
                >
                  <span class="corechat-identity-ex-icon">${lucideIcon(item.icon || "search", 14)}</span>
                  <span class="corechat-identity-ex-body">
                    <span class="corechat-identity-ex-label">${esc(item.label)}</span>
                    <span class="corechat-identity-ex-prompt">«${esc(item.value)}»</span>
                  </span>
                </button>
              `).join("")}
            </div>
          </div>
        ` : ""}

        ${actionsHtml ? `<footer class="corechat-card-actions">${actionsHtml}</footer>` : ""}
      </article>
    `;
  }

  async sendQuery(queryText) {
    if (this.isLoading) return;
    const clean = String(queryText || "").trim();
    if (!clean) return;

    this.isLoading = true;
    this.abortController = new AbortController();
    this.updateSendButtonState();

    // 1. User message row appears immediately
    this.conversation.push({
      id: `u_${Date.now()}`,
      type: "user",
      text: clean,
    });

    // 2. Thinking indicator row appears immediately
    const botMsg = {
      id: `b_${Date.now()}`,
      type: "bot",
      status: "searching",
      thinkingLabel: inferThinkingLabel(clean),
    };
    this.conversation.push(botMsg);
    this.renderConversation();

    try {
      // Strictly stateless: send ONLY this message's query text
      const queryPromise = api("/corechat/query", {
        method: "POST",
        body: { query: clean },
        signal: this.abortController.signal,
        coreBrain: false,
      });
      const res = await (globalThis.CoreBrain
        ? globalThis.CoreBrain.run([
            ["temporal", "Understanding your question"],
            ["frontal", "Planning & building filters"],
            ["parietal", "Narrowing & sorting matches"],
            ["temporal", "Pulling up saved records"],
            ["occipital", "Rendering results"],
          ], queryPromise)
        : queryPromise);

      this.isLoading = false;
      this.abortController = null;
      botMsg.status = res.status || "success";
      botMsg.data = res;

      if (Array.isArray(res.suggested_queries) && res.suggested_queries.length) {
        this.suggestedQueries = res.suggested_queries;
      }
      this.updateSendButtonState();
      this.renderConversation("msg-start", botMsg.id);
      this.renderSuggestions();
    } catch (err) {
      this.isLoading = false;
      this.abortController = null;
      this.updateSendButtonState();

      if (err && err.name === "AbortError") {
        botMsg.status = "chat";
        botMsg.data = {
          reply_text: "تم إيقاف البحث. اكتب سؤالك الجديد وقت ما تحب.",
          applied_filters: [],
          cards: [],
        };
      } else {
        botMsg.status = "error";
        botMsg.error = err?.message || "تعذر تنفيذ البحث حالياً. جرب مرة تانية.";
      }
      this.renderConversation();
    }
  }

  restart() {
    this.stopGeneration();
    this.isLoading = false;
    this.conversation = [];
    this.greetingLoaded = false;
    this.suggestedQueries = [...DEFAULT_STARTER_QUERIES];
    this.updateSendButtonState();
    this.loadGreeting();
  }

  async handleCardAction(btn) {
    const type = btn.dataset.actionType;
    const target = btn.dataset.target || "";

    if (type === "run_query") {
      if (target && !this.isLoading) {
        this.sendQuery(target);
      }
    } else if (type === "navigate" || type === "open_chat") {
      this.close();
      const destHash = target.startsWith("#") ? target : `#${target.replace(/^\//, "")}`;
      if (location.hash === destHash) {
        window.dispatchEvent(new HashChangeEvent("hashchange"));
      } else {
        location.hash = destHash;
      }
    } else if (type === "call") {
      window.open(target, "_blank");
    } else if (type === "copy_code") {
      const ok = await copyToClipboard(target);
      if (ok) {
        const labelEl = btn.querySelector(".corechat-action-label");
        const iconEl = btn.querySelector(".corechat-action-icon");
        const origLabel = labelEl ? labelEl.textContent : "";
        const origIcon = iconEl ? iconEl.innerHTML : "";
        if (labelEl) labelEl.textContent = "تم النسخ";
        if (iconEl) iconEl.innerHTML = lucideIcon("check", 14);
        btn.classList.add("btn-copied");
        setTimeout(() => {
          if (labelEl) labelEl.textContent = origLabel;
          if (iconEl) iconEl.innerHTML = origIcon;
          btn.classList.remove("btn-copied");
        }, 1800);
      }
    }
  }

  initDockAvoidance() {
    if (this._dockAvoidanceInit) return;
    this._dockAvoidanceInit = true;

    const onViewportOrRoute = () => this.scheduleDockCheck(120);
    window.addEventListener("resize", onViewportOrRoute, { passive: true });
    window.addEventListener("scroll", onViewportOrRoute, { passive: true, capture: true });
    window.addEventListener("hashchange", () => this.scheduleDockCheck(180));

    this._dockObserver = new MutationObserver((mutations) => {
      for (const m of mutations) {
        if (this.rootEl && this.rootEl.contains(m.target)) continue;
        this.scheduleDockCheck(150);
        return;
      }
    });
    this._dockObserver.observe(document.body, {
      childList: true,
      subtree: true,
      attributes: true,
      attributeFilter: ["class", "style", "hidden", "open"],
    });

    // Edge-hover peek for mouse pointers
    document.addEventListener("mousemove", (e) => {
      if (!this._isDocked || this.isOpen) return;
      const launcher = document.getElementById("corechat-launcher");
      if (!launcher) return;
      const edgeThreshold = 28;
      const nearRight = this._dockSide === "right" && (window.innerWidth - e.clientX) <= edgeThreshold;
      const nearLeft = this._dockSide === "left" && e.clientX <= edgeThreshold;
      const rect = launcher.getBoundingClientRect();
      const overLauncher = e.clientX >= rect.left - 8 && e.clientX <= rect.right + 8
        && e.clientY >= rect.top - 8 && e.clientY <= rect.bottom + 8;

      if (nearRight || nearLeft || overLauncher) {
        clearTimeout(this._peekHideTimer);
        this._peekHideTimer = null;
        this.setPeeking(true);
      } else if (this._isPeeking && !this._peekHideTimer) {
        this._peekHideTimer = setTimeout(() => {
          this._peekHideTimer = null;
          this.setPeeking(false);
        }, 220);
      }
    }, { passive: true });

    // Tap outside on touch devices tucks the peeking bubble back
    document.addEventListener("pointerdown", (e) => {
      if (e.pointerType !== "touch" || !this._isDocked || !this._isPeeking) return;
      const launcher = document.getElementById("corechat-launcher");
      if (launcher && !launcher.contains(e.target)) {
        this.setPeeking(false);
      }
    }, { passive: true });

    this.scheduleDockCheck(200);
  }

  scheduleDockCheck(delayMs = 120) {
    if (this._dockCheckTimer) return;
    this._dockCheckTimer = setTimeout(() => {
      this._dockCheckTimer = null;
      this.checkLauncherOverlap();
    }, delayMs);
  }

  checkLauncherOverlap() {
    const launcher = document.getElementById("corechat-launcher");
    if (!launcher || !launcher.isConnected) return;
    const isPhone = typeof window.matchMedia === "function" && window.matchMedia("(max-width: 768px)").matches;
    if (this.isOpen || isPhone) {
      this.setDocked(false);
      return;
    }

    const INTERACTIVE_SEL = 'button, a[href], input:not([type="hidden"]), select, textarea, [role="button"], [role="link"], [role="tab"], [tabindex]:not([tabindex="-1"]), label[for]';

    // Compute the launcher's resting (un-docked) bounding box
    const isRtl = this.rootEl?.classList.contains("is-rtl") || document.documentElement.dir === "rtl";
    const width = launcher.offsetWidth || 56;
    const height = launcher.offsetHeight || 56;
    const style = getComputedStyle(launcher);
    const bottom = parseFloat(style.bottom) || 24;
    const top = window.innerHeight - bottom - height;
    let left;
    if (isRtl) {
      const cssLeft = parseFloat(style.left);
      left = Number.isFinite(cssLeft) ? cssLeft : 24;
    } else {
      const cssRight = parseFloat(style.right);
      const right = Number.isFinite(cssRight) ? cssRight : 24;
      left = window.innerWidth - right - width;
    }
    const right = left + width;

    const points = [
      [left + width / 2, top + height / 2],
      [left + 6, top + 6],
      [right - 6, top + 6],
      [left + 6, top + height - 6],
      [right - 6, top + height - 6],
    ];

    let overlapsInteractive = false;
    for (const [x, y] of points) {
      if (x < 0 || y < 0 || x >= window.innerWidth || y >= window.innerHeight) continue;
      const stack = document.elementsFromPoint(x, y);
      for (const node of stack) {
        if (this.rootEl && this.rootEl.contains(node)) continue;
        const interactive = node.closest?.(INTERACTIVE_SEL);
        if (interactive && !(this.rootEl && this.rootEl.contains(interactive))) {
          const r = interactive.getBoundingClientRect();
          if (r.width > 0 && r.height > 0) {
            overlapsInteractive = true;
            break;
          }
        }
      }
      if (overlapsInteractive) break;
    }

    if (overlapsInteractive) {
      const distLeft = left;
      const distRight = window.innerWidth - right;
      const side = distLeft <= distRight ? "left" : "right";
      this.setDocked(true, side);
    } else {
      this.setDocked(false);
    }
  }

  setDocked(docked, side = "right") {
    const launcher = document.getElementById("corechat-launcher");
    if (!launcher) return;
    this._isDocked = Boolean(docked);
    if (docked) {
      this._dockSide = side;
      launcher.classList.add("is-docked");
      launcher.classList.toggle("dock-left", side === "left");
      launcher.classList.toggle("dock-right", side === "right");
    } else {
      clearTimeout(this._peekHideTimer);
      this._peekHideTimer = null;
      this._isPeeking = false;
      launcher.classList.remove("is-docked", "dock-left", "dock-right", "is-peeking");
    }
  }

  setPeeking(peeking) {
    const launcher = document.getElementById("corechat-launcher");
    if (!launcher || !this._isDocked) return;
    this._isPeeking = Boolean(peeking);
    launcher.classList.toggle("is-peeking", this._isPeeking);
  }
}

let widgetInstance = null;

export function mountCoreChat() {
  if (!widgetInstance) {
    widgetInstance = new CoreChatWidget();
  }
  widgetInstance.mount();
  return widgetInstance;
}
