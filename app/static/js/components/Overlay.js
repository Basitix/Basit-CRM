/**
 * Base Overlay primitive: manages backdrop fade, body scroll lock (ref-counted),
 * focus trap + focus restoration, Esc dismissal, and GPU-only touch swipe dismissal.
 * Both BottomSheet and Drawer derive directly from createOverlay().
 */

let lockCount = 0;
let prevOverflow = "";

function lockBodyScroll() {
  if (typeof document === "undefined") return;
  if (lockCount === 0) {
    prevOverflow = document.body.style.overflow || "";
    document.body.style.overflow = "hidden";
    document.body.classList.add("m-scroll-locked");
  }
  lockCount += 1;
}

function unlockBodyScroll() {
  if (typeof document === "undefined") return;
  lockCount = Math.max(0, lockCount - 1);
  if (lockCount === 0) {
    document.body.style.overflow = prevOverflow;
    document.body.classList.remove("m-scroll-locked");
  }
}

function getFocusable(root) {
  return [...root.querySelectorAll(
    'a[href], button:not([disabled]), input:not([disabled]):not([type="hidden"]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])',
  )].filter((el) => !el.closest("[hidden]") && !el.closest('[aria-hidden="true"]'));
}

export function createOverlay({
  role = "dialog",
  ariaModal = true,
  ariaLabel = "",
  ariaLabelledBy = "",
  className = "",
  panelClassName = "",
  backdropClassName = "",
  swipeDirection = null, // "down" | "left" | "right" | null
  closeOnBackdrop = true,
  closeOnEscape = true,
  returnFocusTo = null,
  onClose = null,
} = {}) {
  const root = document.createElement("div");
  root.className = `m-overlay ${className}`.trim();
  root.hidden = true;

  const backdrop = document.createElement("div");
  backdrop.className = `m-overlay-backdrop ${backdropClassName}`.trim();
  backdrop.setAttribute("aria-hidden", "true");

  const panel = document.createElement("div");
  panel.className = `m-overlay-panel ${panelClassName}`.trim();
  panel.setAttribute("role", role);
  if (ariaModal) panel.setAttribute("aria-modal", "true");
  if (ariaLabel) panel.setAttribute("aria-label", ariaLabel);
  if (ariaLabelledBy) panel.setAttribute("aria-labelledby", ariaLabelledBy);
  panel.tabIndex = -1;

  root.append(backdrop, panel);

  let isOpened = false;
  let closeTimer = null;
  let previouslyFocused = null;
  let lockedByMe = false;

  const releaseLock = () => {
    if (lockedByMe) {
      lockedByMe = false;
      unlockBodyScroll();
    }
  };

  const handleKeyDown = (ev) => {
    if (!isOpened) return;
    if (closeOnEscape && ev.key === "Escape") {
      ev.preventDefault();
      ev.stopPropagation();
      close();
      return;
    }
    if (ev.key !== "Tab") return;
    const focusables = getFocusable(panel);
    if (!focusables.length) {
      ev.preventDefault();
      panel.focus();
      return;
    }
    const first = focusables[0];
    const last = focusables[focusables.length - 1];
    if (ev.shiftKey && document.activeElement === first) {
      ev.preventDefault();
      last.focus();
    } else if (!ev.shiftKey && document.activeElement === last) {
      ev.preventDefault();
      first.focus();
    }
  };

  // GPU-transform-only interactive finger swipe / handle drag dismissal
  let touchStartX = 0;
  let touchStartY = 0;
  let lastTrackCoord = 0;
  let lastTrackTime = 0;
  let velocity = 0;
  let dragging = false;
  let pointerDragging = false;
  let activePointerId = null;
  let dragDelta = 0;

  const canSwipeFrom = (target, isPointer = false) => {
    if (!swipeDirection) return false;
    if (isPointer) {
      return Boolean(target.closest?.(".m-sheet-handle, .m-sheet-header"));
    }
    if (swipeDirection === "down") {
      const scrollable = target.closest?.(".m-sheet-body");
      if (scrollable && scrollable.scrollTop > 2) return false;
    }
    return true;
  };

  const beginDrag = (x, y) => {
    touchStartX = x;
    touchStartY = y;
    lastTrackCoord = swipeDirection === "down" ? y : x;
    lastTrackTime = performance.now();
    velocity = 0;
    dragging = true;
    dragDelta = 0;
    panel.classList.add("is-dragging");
  };

  const updateDrag = (x, y) => {
    if (!dragging) return;
    const now = performance.now();
    const dt = Math.max(1, now - lastTrackTime);
    const dx = x - touchStartX;
    const dy = y - touchStartY;
    if (swipeDirection === "down") {
      if (dy > 4 && Math.abs(dy) >= Math.abs(dx) * 0.85) {
        dragDelta = dy;
        velocity = (y - lastTrackCoord) / dt;
        lastTrackCoord = y;
        lastTrackTime = now;
        panel.style.transition = "none";
        panel.style.transform = `translate3d(0, ${Math.round(dy)}px, 0)`;
        const panelH = Math.max(240, panel.offsetHeight || 360);
        const progress = Math.min(1, dy / panelH);
        backdrop.style.transition = "none";
        backdrop.style.opacity = String(Math.max(0.12, 1 - progress * 0.85));
      } else if (dy < -4 && Math.abs(dy) > Math.abs(dx)) {
        // Gentle upward elastic resistance at rest
        const damped = Math.round(Math.max(-22, dy * 0.16));
        dragDelta = damped;
        panel.style.transition = "none";
        panel.style.transform = `translate3d(0, ${damped}px, 0)`;
      }
    } else if (swipeDirection === "left") {
      if (dx < -4 && Math.abs(dx) >= Math.abs(dy) * 0.85) {
        dragDelta = dx;
        velocity = (lastTrackCoord - x) / dt;
        lastTrackCoord = x;
        lastTrackTime = now;
        panel.style.transition = "none";
        panel.style.transform = `translate3d(${Math.round(dx)}px, 0, 0)`;
        const panelW = Math.max(240, panel.offsetWidth || 300);
        const progress = Math.min(1, Math.abs(dx) / panelW);
        backdrop.style.transition = "none";
        backdrop.style.opacity = String(Math.max(0.12, 1 - progress * 0.85));
      }
    } else if (swipeDirection === "right") {
      if (dx > 4 && Math.abs(dx) >= Math.abs(dy) * 0.85) {
        dragDelta = dx;
        velocity = (x - lastTrackCoord) / dt;
        lastTrackCoord = x;
        lastTrackTime = now;
        panel.style.transition = "none";
        panel.style.transform = `translate3d(${Math.round(dx)}px, 0, 0)`;
        const panelW = Math.max(240, panel.offsetWidth || 300);
        const progress = Math.min(1, dx / panelW);
        backdrop.style.transition = "none";
        backdrop.style.opacity = String(Math.max(0.12, 1 - progress * 0.85));
      }
    }
  };

  const endDrag = () => {
    if (!dragging) return;
    dragging = false;
    pointerDragging = false;
    activePointerId = null;
    panel.classList.remove("is-dragging");
    panel.style.transition = "";
    panel.style.transform = "";
    backdrop.style.transition = "";
    backdrop.style.opacity = "";
    const threshold = swipeDirection === "down"
      ? Math.min(110, (panel.offsetHeight || 340) * 0.26)
      : Math.min(110, (panel.offsetWidth || 300) * 0.28);
    if ((swipeDirection === "down" ? dragDelta : Math.abs(dragDelta)) > threshold || velocity > 0.55) {
      close();
    }
    dragDelta = 0;
    velocity = 0;
  };

  const onTouchStart = (ev) => {
    if (!isOpened || ev.touches.length !== 1 || !canSwipeFrom(ev.target, false)) return;
    beginDrag(ev.touches[0].clientX, ev.touches[0].clientY);
  };

  const onTouchMove = (ev) => {
    if (!dragging || pointerDragging || ev.touches.length !== 1) return;
    updateDrag(ev.touches[0].clientX, ev.touches[0].clientY);
  };

  const onTouchEnd = () => {
    if (!pointerDragging) endDrag();
  };

  const onPointerDown = (ev) => {
    if (ev.pointerType === "touch" || ev.button !== 0 || !isOpened || !canSwipeFrom(ev.target, true)) return;
    pointerDragging = true;
    activePointerId = ev.pointerId;
    panel.setPointerCapture?.(ev.pointerId);
    beginDrag(ev.clientX, ev.clientY);
  };

  const onPointerMove = (ev) => {
    if (!pointerDragging || ev.pointerId !== activePointerId) return;
    updateDrag(ev.clientX, ev.clientY);
  };

  const onPointerUp = (ev) => {
    if (!pointerDragging || ev.pointerId !== activePointerId) return;
    try { panel.releasePointerCapture?.(ev.pointerId); } catch { /* ignore */ }
    endDrag();
  };

  if (closeOnBackdrop) {
    backdrop.addEventListener("click", () => close());
  }
  root.addEventListener("keydown", handleKeyDown);
  if (swipeDirection) {
    panel.addEventListener("touchstart", onTouchStart, { passive: true });
    panel.addEventListener("touchmove", onTouchMove, { passive: true });
    panel.addEventListener("touchend", onTouchEnd, { passive: true });
    panel.addEventListener("touchcancel", onTouchEnd, { passive: true });
    panel.addEventListener("pointerdown", onPointerDown);
    panel.addEventListener("pointermove", onPointerMove);
    panel.addEventListener("pointerup", onPointerUp);
    panel.addEventListener("pointercancel", onPointerUp);
  }

  function open() {
    clearTimeout(closeTimer);
    if (!root.isConnected) document.body.appendChild(root);
    if (!isOpened) {
      previouslyFocused = returnFocusTo || document.activeElement;
      lockBodyScroll();
      lockedByMe = true;
    }
    isOpened = true;
    root.hidden = false;
    root.classList.remove("is-closing");
    // Flush layout before adding open class so CSS transform & opacity transitions play
    void root.offsetWidth;
    root.classList.add("is-open");
    requestAnimationFrame(() => {
      const target = getFocusable(panel)[0] || panel;
      target?.focus?.({ preventScroll: true });
    });
  }

  function close({ immediate = false } = {}) {
    if (!isOpened && root.hidden) return;
    isOpened = false;
    root.classList.remove("is-open");
    root.classList.add("is-closing");
    releaseLock();

    const finish = () => {
      if (isOpened) return;
      root.hidden = true;
      root.classList.remove("is-closing");
      const restoreTarget = returnFocusTo || previouslyFocused;
      if (restoreTarget?.isConnected && typeof restoreTarget.focus === "function") {
        restoreTarget.focus({ preventScroll: true });
      }
      onClose?.();
    };

    clearTimeout(closeTimer);
    if (immediate) {
      finish();
    } else {
      closeTimer = setTimeout(finish, 300);
    }
  }

  function destroy() {
    clearTimeout(closeTimer);
    releaseLock();
    root.remove();
  }

  return {
    root,
    backdrop,
    panel,
    open,
    close,
    destroy,
    isOpen: () => isOpened,
    setReturnFocus(el) { returnFocusTo = el; },
  };
}
