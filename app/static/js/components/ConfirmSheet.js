/**
 * ConfirmSheet: BottomSheet preset for destructive or high-impact actions (Sign out, Delete).
 */
import { createBottomSheet } from "./BottomSheet.js";
import { createButton } from "./Button.js";
import { currentLanguage, translateText } from "../i18n.js";

export function confirmSheet({
  title = "Please confirm",
  message = "",
  confirmLabel = "Confirm",
  cancelLabel = "Cancel",
  destructive = true,
} = {}) {
  const lang = currentLanguage();
  return new Promise((resolve) => {
    let resolved = false;
    const finish = (accepted) => {
      if (resolved) return;
      resolved = true;
      resolve(accepted);
    };

    const bodyMsg = document.createElement("p");
    bodyMsg.className = "m-confirm-message";
    bodyMsg.dir = "auto";
    bodyMsg.textContent = translateText(message, lang);

    const footer = document.createElement("div");
    footer.className = "m-confirm-actions";

    const sheet = createBottomSheet({
      title,
      content: bodyMsg,
      footer,
      onClose: () => finish(false),
    });

    const cancelBtn = createButton({
      label: translateText(cancelLabel, lang),
      variant: "ghost",
      className: "m-confirm-btn",
      onClick: () => {
        finish(false);
        sheet.close();
      },
    });

    const confirmBtn = createButton({
      label: translateText(confirmLabel, lang),
      variant: destructive ? "destructive" : "primary",
      className: "m-confirm-btn",
      onClick: () => {
        finish(true);
        sheet.close();
      },
    });

    footer.append(cancelBtn, confirmBtn);
    sheet.open();
  });
}
