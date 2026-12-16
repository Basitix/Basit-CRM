/**
 * MessageBubble wrapper & grouping helper.
 * Delegates all real persisted messages to MMMedia.render() so every desktop detail
 * (AI / AI-assisted badges, Edited/Deleted markers, Link previews, Property refs,
 * Reactions, Cross-agent warnings, error lines, Forward/Delete) matches Desktop 100%,
 * while adding consecutive grouping, optimistic "Sending…" state, failed tap-to-retry,
 * and mobile long-press sheet support.
 */
import { createIcon } from "./icons.js";
import { privateMessageHtml } from "./PrivateValue.js";
import { currentLanguage, translateText } from "../i18n.js";

export function formatMessageTime(iso) {
  if (!iso) return "";
  const raw = typeof iso === "string" && /^\d{4}-\d\d-\d\dT\d\d:\d\d/.test(iso) &&
    !/(?:Z|[+-]\d\d:\d\d)$/.test(iso) ? `${iso}Z` : iso;
  const d = new Date(raw);
  if (Number.isNaN(d.getTime())) return "";
  return d.toLocaleTimeString(currentLanguage() === "ar" ? "ar-EG" : "en-EG", {
    timeZone: "Africa/Cairo",
    hour: "numeric",
    minute: "2-digit",
    hour12: true,
  });
}

export function createMessageBubble({
  message,
  isGroupFirst = true,
  isGroupLast = true,
  onRetry = null,
  onLongPress = null,
  renderRich = null,
} = {}) {
  const isOut = message.direction === "out";
  const lang = currentLanguage();

  if (message.locked) {
    const lockedBubble = document.createElement("div");
    lockedBubble.dataset.mid = String(message.id);
    lockedBubble.dataset.direction = message.direction || "in";
    lockedBubble.className = [
      "mm-bubble",
      "m-bubble",
      isOut ? "mm-out m-bubble--out" : "mm-in m-bubble--in",
      isGroupFirst ? "is-group-first" : "is-group-follow",
      isGroupLast ? "is-group-last" : "",
    ].filter(Boolean).join(" ");
    lockedBubble.innerHTML = privateMessageHtml({ lang });
    return lockedBubble;
  }

  if (renderRich) {
    const richMsg = message._optimistic
      ? {
          ...message,
          status: message._optimistic === "failed" ? "failed" : "pending",
          timestamp: message.timestamp || message.created_at,
        }
      : message;
    const rich = renderRich(richMsg);
    rich.classList.add("m-bubble", isOut ? "m-bubble--out" : "m-bubble--in");
    if (message._optimistic) rich.classList.add(`is-${message._optimistic}`);
    rich.classList.toggle("is-group-first", isGroupFirst);
    rich.classList.toggle("is-group-follow", !isGroupFirst);
    rich.classList.toggle("is-group-last", isGroupLast);
    if (message._optimistic === "failed") {
      const retryBtn = document.createElement("button");
      retryBtn.type = "button";
      retryBtn.className = "m-bubble-retry";
      retryBtn.setAttribute("aria-label", translateText("Retry", lang));
      retryBtn.appendChild(createIcon("retry", { className: "m-bubble-retry-icon" }));
      const txt = document.createElement("span");
      txt.textContent = lang === "ar" ? "فشل الإرسال · اضغط لإعادة المحاولة" : "Failed · Tap to retry";
      retryBtn.appendChild(txt);
      retryBtn.addEventListener("click", (ev) => {
        ev.stopPropagation();
        onRetry?.(message, rich);
      });
      rich.appendChild(retryBtn);
    } else {
      attachLongPress(rich, message, onLongPress);
    }
    return rich;
  }

  const bubble = document.createElement("div");
  bubble.dataset.mid = String(message.id);
  bubble.dataset.direction = message.direction || "in";
  if (message.created_at || message.timestamp) {
    bubble.dataset.timestamp = message.timestamp || message.created_at;
  }
  bubble.className = [
    "mm-bubble",
    "mm-textual",
    "m-bubble",
    isOut ? "mm-out m-bubble--out" : "mm-in m-bubble--in",
    isGroupFirst ? "is-group-first mm-tail" : "is-group-follow",
    isGroupLast ? "is-group-last" : "",
    message._optimistic ? `is-${message._optimistic}` : "",
    message.source === "ai" ? "mm-ai" : message.source === "human_edited" ? "mm-assisted" : "",
  ].filter(Boolean).join(" ");

  const body = document.createElement("div");
  body.className = "m-bubble-text mm-text";
  body.dir = "auto";
  const txtContent = message.body || (message.type && message.type !== "text" ? translateText(message.type, lang) : "");
  if (window.MMMedia?.formatText) {
    body.appendChild(window.MMMedia.formatText(txtContent));
  } else {
    body.textContent = txtContent;
  }

  if (message._optimistic === "failed") {
    bubble.appendChild(body);
    const retryBtn = document.createElement("button");
    retryBtn.type = "button";
    retryBtn.className = "m-bubble-retry";
    retryBtn.setAttribute("aria-label", translateText("Retry", lang));
    retryBtn.appendChild(createIcon("retry", { className: "m-bubble-retry-icon" }));
    const txt = document.createElement("span");
    txt.textContent = lang === "ar" ? "فشل الإرسال · اضغط لإعادة المحاولة" : "Failed · Tap to retry";
    retryBtn.appendChild(txt);
    retryBtn.addEventListener("click", (ev) => {
      ev.stopPropagation();
      onRetry?.(message, bubble);
    });
    bubble.appendChild(retryBtn);
  } else {
    const metaText = message._optimistic === "sending"
      ? (lang === "ar" ? "جارٍ الإرسال…" : "Sending…")
      : `${formatMessageTime(message.created_at)}${isOut ? (message.status === "read" || message.status === "delivered" ? " ✓✓" : message.status === "sent" ? " ✓" : "") : ""}`;
    const meta = document.createElement("span");
    meta.className = "mm-meta m-bubble-meta";
    meta.textContent = metaText;
    body.appendChild(meta);
    bubble.appendChild(body);
  }

  attachLongPress(bubble, message, onLongPress);
  return bubble;
}

function attachLongPress(el, message, onLongPress) {
  if (!onLongPress) return;
  let timer = null;
  el.addEventListener("pointerdown", (ev) => {
    if (ev.button && ev.button !== 0) return;
    if (ev.target?.closest?.("a, button")) return;
    clearTimeout(timer);
    timer = setTimeout(() => onLongPress(message, ev), 480);
  }, { passive: true });
  const clear = () => clearTimeout(timer);
  el.addEventListener("pointerup", clear);
  el.addEventListener("pointercancel", clear);
  el.addEventListener("pointermove", clear, { passive: true });
}

export function groupFlags(messages, idx) {
  const cur = messages[idx];
  const prev = idx > 0 ? messages[idx - 1] : null;
  const next = idx < messages.length - 1 ? messages[idx + 1] : null;
  const samePrev = Boolean(prev && prev.direction === cur.direction && !prev._optimistic && !cur._optimistic);
  const sameNext = Boolean(next && next.direction === cur.direction && !next._optimistic && !cur._optimistic);
  return {
    isGroupFirst: !samePrev,
    isGroupLast: !sameNext,
  };
}
