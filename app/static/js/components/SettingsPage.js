/**
 * SettingsPage (lazy-loaded on demand via import())
 * Renders ALL Desktop Settings sections directly inline on mobile with 44px touch targets
 * and CoreCRM Zinc/Indigo tokens: Account summary + role badge, Language selector,
 * Focus mode toggle, inline WhatsApp line setup (#wa-lines) with status pills & QR wizard,
 * inline Change password form (#pw), and Sign out via ConfirmSheet.
 */
import { createListRow } from "./ListRow.js";
import { createAvatar } from "./Avatar.js";
import { createButton } from "./Button.js";
import { createStatusPill } from "./Badge.js";
import { createSkeletonList } from "./Skeleton.js";
import { confirmSheet } from "./ConfirmSheet.js";
import { createIcon } from "./icons.js";
import { createAppearanceControl, createLanguageControl } from "./AppearanceControl.js";
import { createInstallAppControl } from "../pwa.js";
import { createNotificationSettingsSection } from "../notifications.js";
import { mountCost } from "../cost.js";
import { api, esc, fmtDate, input, showFieldErrors, toast, withButtonLoading } from "../api.js";
import { currentLanguage, translateText, t } from "../i18n.js";

function sectionHeading(text) {
  const h = document.createElement("h2");
  h.className = "m-settings-heading";
  h.textContent = translateText(text, currentLanguage());
  return h;
}

function makeGroup(items) {
  const box = document.createElement("div");
  box.className = "m-settings-group";
  items.forEach((n) => n && box.appendChild(n));
  return box;
}

export async function renderMobileSettings(el, ctx, { openWizard } = {}) {
  const user = ctx.state.user || {};
  const lang = currentLanguage();
  const isOwner = user.role === "owner";
  const canManageSurveys =
    user.role === "owner" ||
    user.role === "developer" ||
    (Array.isArray(user.permissions) && user.permissions.includes("surveys.manage"));

  const screen = document.createElement("div");
  screen.className = "m-settings-page";

  // Group 1: Account Identity & Role
  const roleTxt = translateText(user.role === "owner" ? "Owner" : user.role === "developer" ? "Developer" : "Agent", lang);
  const accountRow = createListRow({
    leading: createAvatar({ name: user.display_name || user.username, size: 40 }),
    title: user.display_name || user.username || "User",
    subtitle: [user.code, roleTxt, user.username ? `@${user.username}` : ""].filter(Boolean).join(" · "),
    trailing: isOwner ? createStatusPill({ label: translateText("Owner access", lang), variant: "success" }) : null,
    as: "div",
    variant: "settings",
  });

  // Group 2: Language & Appearance
  const applyLanguage = async (nextLang) => {
    if (nextLang === (ctx.state.user?.language || "en")) return true;
    try {
      const res = await api("/auth/language", { method: "PATCH", body: { language: nextLang } });
      ctx.state.user = { ...ctx.state.user, ...res.user };
      toast(t("language_saved", nextLang));
      window.dispatchEvent(new CustomEvent("mm:language-apply", { detail: { language: nextLang } }));
      return true;
    } catch (e) {
      toast(e.message || t("could_not_change_language", lang));
      return false;
    }
  };

  const langCard = createLanguageControl({
    variant: "mobile",
    id: "lang-form",
    lang,
    current: user.language || "en",
    onSelect: applyLanguage,
  });

  const appearanceCard = createAppearanceControl({
    variant: "mobile",
    lang,
    onChanged: () => toast(t("appearance_saved", lang)),
  });

  const installCard = createInstallAppControl({ variant: "mobile", lang });
  const notifGroup = createNotificationSettingsSection({ variant: "mobile", lang });

  screen.append(
    sectionHeading("Account"),
    makeGroup([accountRow]),
    sectionHeading(t("language", lang)),
    langCard,
    appearanceCard,
    sectionHeading("Notifications"),
    notifGroup,
    installCard,
  );

  if (canManageSurveys) {
    const surveyCard = document.createElement("div");
    surveyCard.className = "m-settings-card";
    surveyCard.id = "survey-settings-card";
    const hint = document.createElement("p");
    hint.className = "muted small";
    hint.textContent = translateText("Control live property suggestions shown to buyers who are still searching in the 10-day survey.", lang);
    const lbl = document.createElement("label");
    lbl.className = "check";
    const chk = document.createElement("input");
    chk.type = "checkbox";
    chk.id = "survey-s2-suggestions-toggle";
    chk.disabled = true;
    const span = document.createElement("span");
    span.textContent = translateText("Live property suggestions in 10-day survey (S2)", lang);
    lbl.append(chk, span);
    surveyCard.append(hint, lbl);
    screen.append(sectionHeading("Buyer Surveys"), surveyCard);

    api("/surveys/settings")
      .then((res) => {
        chk.checked = Boolean(res?.s2_live_suggestions_enabled);
        chk.disabled = false;
      })
      .catch(() => {
        chk.disabled = false;
      });
    chk.addEventListener("change", async () => {
      const nextVal = chk.checked;
      chk.disabled = true;
      try {
        const res = await api("/surveys/settings", {
          method: "PUT",
          body: { s2_live_suggestions_enabled: nextVal },
        });
        chk.checked = Boolean(res?.s2_live_suggestions_enabled);
        toast(translateText("Survey settings saved.", lang));
      } catch (err) {
        chk.checked = !nextVal;
        toast(err?.message || translateText("Could not update survey settings.", lang));
      } finally {
        chk.disabled = false;
      }
    });
  }

  // Group 3: Owner Inline Sections matching Desktop (#wa-lines + #pw)
  if (isOwner) {
    const linesWrap = document.createElement("div");
    linesWrap.id = "wa-lines";
    linesWrap.className = "m-settings-group";
    linesWrap.appendChild(createSkeletonList(2));

    const costHost = document.createElement("div");
    costHost.id = "settings-cost-host";
    costHost.className = "hidden";
    costHost.style.display = "none";

    const loadLines = async () => {
      try {
        const { lines, whatsapp_provider: provider } = await api("/dev/whatsapp/lines");
        if (provider === "official") {
          costHost.classList.remove("hidden");
          costHost.style.display = "";
          mountCost(costHost);
        } else {
          costHost.innerHTML = "";
          costHost.className = "hidden";
          costHost.style.display = "none";
        }
        const activeLines = (lines || []).filter((line) => line.agent?.status !== "deleted");
        const isEvo = provider === "evolution";
        linesWrap.replaceChildren();

        if (!activeLines.length) {
          const emptyEl = document.createElement("div");
          emptyEl.className = "m-line-card";
          emptyEl.textContent = t("no_accounts_for_whatsapp", lang);
          linesWrap.appendChild(emptyEl);
          return;
        }

        activeLines.forEach((l) => {
          const card = document.createElement("div");
          card.className = "m-line-card";

          const head = document.createElement("div");
          head.className = "m-line-card-head";
          const left = document.createElement("div");
          left.style.cssText = "display:flex;align-items:center;gap:10px;min-width:0;";
          const av = createAvatar({ name: l.agent.name, size: 36 });
          const nm = document.createElement("strong");
          nm.style.cssText = "font-size:15px;color:var(--text-primary);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;";
          nm.textContent = l.agent.name;
          left.append(av, nm);

          let statusLabel = t("no_line_yet", lang);
          let statusVariant = "default";
          if (l.complete) {
            if (l.sleeping) {
              statusLabel = translateText("Sleeping (Idle)", lang);
              statusVariant = "warning";
            } else {
              statusLabel = t("connected", lang);
              statusVariant = "success";
            }
          } else if (isEvo) {
            statusLabel = l.instance_name ? translateText("Waiting QR scan", lang) : translateText("No Evolution QR", lang);
            statusVariant = l.instance_name ? "warning" : "default";
          } else if (l.has_line) {
            statusLabel = t("setup_unfinished", lang);
            statusVariant = "warning";
          }

          head.append(left, createStatusPill({ label: statusLabel, variant: statusVariant }));
          card.appendChild(head);

          if (l.last_webhook_at || l.display_number || l.phone_number) {
            const meta = document.createElement("div");
            meta.className = "m-line-card-meta";
            meta.textContent = [
              l.display_number || l.phone_number || "",
              l.last_webhook_at ? `${translateText("Last webhook", lang)}: ${fmtDate(l.last_webhook_at)}` : "",
            ].filter(Boolean).join(" · ");
            card.appendChild(meta);
          }

          const actionLabel = isEvo
            ? (l.complete || l.instance_name ? translateText("QR / Manage line", lang) : translateText("Scan QR", lang))
            : (l.has_line ? translateText("Manage line", lang) : translateText("Set up line", lang));
          const actionBtn = createButton({
            label: actionLabel,
            variant: l.complete ? "ghost" : "primary",
            size: "sm",
            block: true,
            onClick: async () => {
              if (!openWizard) return;
              try {
                await openWizard(ctx, loadLines, `/dev/whatsapp/lines/${l.agent.code}`, l.agent.name);
              } catch (err) {
                if (!ctx.fail(err)) toast(err.message);
              }
            },
          });
          card.appendChild(actionBtn);
          linesWrap.appendChild(card);
        });
      } catch (e) {
        linesWrap.replaceChildren();
        const errDiv = document.createElement("div");
        errDiv.className = "m-line-card";
        errDiv.innerHTML = `<span style="color:var(--danger-text);font-size:14px;">${esc(e.message || "Error")}</span>`;
        linesWrap.appendChild(errDiv);
      }
    };

    const pwCard = document.createElement("div");
    pwCard.className = "m-settings-card";
    const pwHint = document.createElement("p");
    pwHint.className = "muted small";
    pwHint.style.margin = "0";
    pwHint.textContent = t("password_change_hint", lang);

    const pwForm = document.createElement("form");
    pwForm.id = "pw";
    pwForm.noValidate = true;
    pwForm.innerHTML = `${input("current_password", t("current_password", lang), "", { type: "password" })}
      ${input("new_password", t("new_password", lang), "", { type: "password" })}
      ${input("confirm", t("repeat_new_password", lang), "", { type: "password" })}
      <button class="btn primary m-btn-block" type="submit">${t("change_password_button", lang)}</button>`;

    pwForm.onsubmit = async (ev) => {
      ev.preventDefault();
      if (pwForm.new_password.value !== pwForm.confirm.value) {
        return showFieldErrors(pwForm, { fields: { confirm: t("passwords_do_not_match", lang) } });
      }
      const btn = pwForm.querySelector("button[type='submit']");
      await withButtonLoading(btn, async () => {
        try {
          const res = await api("/auth/owner-password", {
            method: "POST",
            body: { current_password: pwForm.current_password.value, new_password: pwForm.new_password.value },
          });
          pwForm.reset();
          toast(
            res?.status === "pending"
              ? translateText("Password change sent to the developer for approval.", lang)
              : t("password_changed", lang),
          );
        } catch (e) {
          showFieldErrors(pwForm, e);
        }
      });
    };
    pwCard.append(pwHint, pwForm);

    screen.append(
      sectionHeading(t("whatsapp_line_setup", lang)),
      linesWrap,
      costHost,
      sectionHeading(t("password_heading", lang)),
      pwCard,
    );
    loadLines();
  }

  // Group 4: Sign out via ConfirmSheet
  const signOutRow = createListRow({
    leading: createIcon("logout"),
    title: t("sign_out", lang),
    variant: "destructive",
    className: "m-settings-signout",
    onClick: async () => {
      const confirmed = await confirmSheet({
        title: t("sign_out", lang),
        message: translateText("Sign out of your account?", lang),
        confirmLabel: t("sign_out", lang),
        cancelLabel: translateText("Cancel", lang),
        destructive: true,
      });
      if (confirmed) {
        window.dispatchEvent(new CustomEvent("mm:sign-out-requested"));
      }
    },
  });

  screen.append(makeGroup([signOutRow]));
  el.replaceChildren(screen);
}
