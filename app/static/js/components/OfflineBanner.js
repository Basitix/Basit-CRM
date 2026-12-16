/**
 * OfflineBanner: persistent read-only banner driven by failed-request offline detection
 * (dataLayer.isOffline / onOfflineChange), displaying "Offline, read only. Last updated {time}."
 */
import { createIcon } from "./icons.js";
import { fmtDate } from "../api.js";
import { getLastSnapshotAt, isOffline, onOfflineChange, onReconnectHint } from "../dataLayer.js";
import { currentLanguage } from "../i18n.js";

export function createOfflineBanner({ onOnline = null } = {}) {
  const banner = document.createElement("div");
  banner.className = "m-offline-banner";
  banner.setAttribute("role", "status");
  banner.setAttribute("aria-live", "polite");
  banner.hidden = !isOffline();

  const icon = createIcon("wifiOff", { className: "m-offline-icon" });
  const label = document.createElement("span");
  label.className = "m-offline-label";

  const update = (queuedCount = 0) => {
    const offline = isOffline();
    const isAr = currentLanguage() === "ar";
    if (offline) {
      const snapAt = getLastSnapshotAt();
      const timeStr = snapAt ? fmtDate(snapAt) : (isAr ? "—" : "—");
      if (snapAt) {
        label.textContent = isAr
          ? `غير متصل، للعرض فقط. آخر تحديث ${timeStr}.`
          : `Offline, read only. Last updated ${timeStr}.`;
      } else {
        label.textContent = isAr
          ? "غير متصل، للعرض فقط."
          : "Offline, read only.";
      }
      banner.hidden = false;
    } else if (queuedCount > 0) {
      label.textContent = isAr ? `جارٍ إرسال ${queuedCount} رسالة…` : `Sending ${queuedCount} queued…`;
      banner.hidden = false;
    } else {
      banner.hidden = true;
    }
  };

  banner.append(icon, label);

  const unsubOffline = onOfflineChange(() => update(0));
  const unsubHint = onReconnectHint(() => {
    onOnline?.();
  });
  update(0);

  return {
    el: banner,
    update,
    destroy() {
      unsubOffline();
      unsubHint();
      banner.remove();
    },
  };
}
