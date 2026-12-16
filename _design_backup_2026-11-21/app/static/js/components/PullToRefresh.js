/**
 * PullToRefresh: lightweight transform-only pull gesture when scroll container is at top.
 */
import { createIcon } from "./icons.js";

export function attachPullToRefresh(scrollEl, onRefresh, indicatorHostEl = scrollEl) {
  if (!scrollEl || !onRefresh) return () => {};
  const indicator = document.createElement("div");
  indicator.className = "m-ptr-indicator";
  indicator.setAttribute("aria-hidden", "true");
  indicator.appendChild(createIcon("refresh", { className: "m-ptr-icon" }));
  (indicatorHostEl || scrollEl).prepend(indicator);

  let startY = 0;
  let pulling = false;
  let distance = 0;
  let refreshing = false;

  const reset = () => {
    indicator.style.transform = "";
    indicator.style.opacity = "";
    indicator.classList.remove("is-ready", "is-spinning");
    pulling = false;
    distance = 0;
  };

  const onTouchStart = (ev) => {
    if (refreshing || scrollEl.scrollTop > 0 || ev.touches.length !== 1) return;
    startY = ev.touches[0].clientY;
    pulling = true;
    distance = 0;
  };

  const onTouchMove = (ev) => {
    if (!pulling || ev.touches.length !== 1) return;
    const dy = ev.touches[0].clientY - startY;
    if (dy <= 4 || scrollEl.scrollTop > 0) {
      reset();
      return;
    }
    distance = Math.min(72, dy * 0.45);
    indicator.style.transform = `translateY(${Math.round(distance)}px)`;
    indicator.style.opacity = String(Math.min(1, distance / 44));
    indicator.classList.toggle("is-ready", distance >= 48);
  };

  const onTouchEnd = async () => {
    if (!pulling) return;
    if (distance >= 48 && !refreshing) {
      refreshing = true;
      indicator.classList.add("is-spinning");
      indicator.style.transform = "translateY(28px)";
      indicator.style.opacity = "1";
      try { await onRefresh(); } finally {
        refreshing = false;
        reset();
      }
    } else {
      reset();
    }
  };

  scrollEl.addEventListener("touchstart", onTouchStart, { passive: true });
  scrollEl.addEventListener("touchmove", onTouchMove, { passive: true });
  scrollEl.addEventListener("touchend", onTouchEnd, { passive: true });

  return () => {
    scrollEl.removeEventListener("touchstart", onTouchStart);
    scrollEl.removeEventListener("touchmove", onTouchMove);
    scrollEl.removeEventListener("touchend", onTouchEnd);
    indicator.remove();
  };
}
