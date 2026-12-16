/**
 * OfflineBanner: slim status banner displayed when navigator.onLine is false
 * or when optimistic messages are waiting in the offline queue.
 */
import { createIcon } from "./icons.js";
import { currentLanguage } from "../i18n.js";

export function createOfflineBanner({ onOnline = null } = {}) {
  const banner = document.createElement("div");
  banner.className = "m-offline-banner";
  banner.setAttribute("role", "status");
  banner.hidden = typeof navigator !== "undefined" ? navigator.onLine !== false : true;

  const icon = createIcon("wifiOff", { className: "m-offline-icon" });
  const label = document.createElement("span");

  const update = (queuedCount = 0) => {
    const offline = typeof navigator !== "undefined" && navigator.onLine === false;
    const isAr = currentLanguage() === "ar";
    if (offline) {
      label.textContent = queuedCount > 0
        ? (isAr ? `غير متصل بالإنترنت · ${queuedCount} قيد الانتظار للإرسال…` : `Offline · ${queuedCount} queued (Sending…)`)
        : (isAr ? "لا يوجد اتصال بالإنترنت" : "You are offline");
      banner.hidden = false;
    } else if (queuedCount > 0) {
      label.textContent = isAr ? `جارٍ إرسال ${queuedCount} رسالة…` : `Sending ${queuedCount} queued…`;
      banner.hidden = false;
    } else {
      banner.hidden = true;
    }
  };

  banner.append(icon, label);

  const onOff = () => update();
  const onOn = () => {
    update();
    onOnline?.();
  };
  if (typeof window !== "undefined") {
    window.addEventListener("offline", onOff);
    window.addEventListener("online", onOn);
  }
  update(0);

  return {
    el: banner,
    update,
    destroy() {
      if (typeof window !== "undefined") {
        window.removeEventListener("offline", onOff);
        window.removeEventListener("online", onOn);
      }
      banner.remove();
    },
  };
}
