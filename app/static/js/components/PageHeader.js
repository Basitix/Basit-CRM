/**
 * PageHeader:
 * Variant (a) Main shell: 44x44 hamburger button + current page title.
 * Variant (b) Chat detail: 44x44 Back button + 40px Avatar + name/status (ellipsis) + 44x44 overflow menu.
 * Fixed 56px bar height + safe-area top inset, sticky, themed header + backdrop blur.
 */
import { createIconButton } from "./Button.js";
import { createAvatar } from "./Avatar.js";
import { currentLanguage, translateText } from "../i18n.js";

export function createPageHeader({
  variant = "main", // "main" | "detail"
  title = "",
  subtitle = "",
  avatarName = "",
  avatarPhone = "",
  avatarSrc = "",
  onMenuClick = null,
  onBackClick = null,
  onMoreClick = null,
  menuButtonId = "",
  backButtonId = "",
  moreButtonId = "",
  className = "",
} = {}) {
  const lang = currentLanguage();
  const header = document.createElement("header");
  header.className = `m-page-header m-page-header--${variant} ${className}`.trim();

  if (variant === "detail") {
    const backBtn = createIconButton({
      icon: "back",
      ariaLabel: translateText("Back", lang),
      flipRtl: true,
      className: "m-header-back",
      onClick: onBackClick,
    });
    if (backButtonId) backBtn.id = backButtonId;

    let av = createAvatar({ name: avatarName || title, phone: avatarPhone, src: avatarSrc, size: 40 });

    const info = document.createElement("div");
    info.className = "m-header-detail-info";

    const titleEl = document.createElement("h2");
    titleEl.className = "m-header-detail-title";
    titleEl.dir = "auto";
    titleEl.textContent = title || "";

    const subEl = document.createElement("span");
    subEl.className = "m-header-detail-sub";
    subEl.dir = "auto";
    subEl.textContent = subtitle || "";
    subEl.hidden = !subtitle;
    info.append(titleEl, subEl);

    const moreBtn = createIconButton({
      icon: "more",
      ariaLabel: translateText("Menu", lang),
      className: "m-header-more",
      onClick: onMoreClick,
    });
    if (moreButtonId) moreBtn.id = moreButtonId;

    header.append(backBtn, av, info, moreBtn);

    return {
      el: header,
      backBtn,
      moreBtn,
      setTitle(t) { titleEl.textContent = t || ""; },
      setSubtitle(s) { subEl.textContent = s || ""; subEl.hidden = !s; },
      setAvatar({ name: nextName = "", phone: nextPhone = "", src = "" } = {}) {
        const nextAv = createAvatar({ name: nextName || titleEl.textContent, phone: nextPhone, src, size: 40 });
        av.replaceWith(nextAv);
        av = nextAv;
      },
    };
  }

  const menuBtn = createIconButton({
    icon: "menu",
    ariaLabel: translateText("Menu", lang),
    className: "m-header-menu",
    onClick: onMenuClick,
  });
  if (menuButtonId) menuBtn.id = menuButtonId;

  const titleEl = document.createElement("h1");
  titleEl.className = "m-header-title";
  titleEl.textContent = translateText(title, lang);

  header.append(menuBtn, titleEl);

  return {
    el: header,
    menuBtn,
    titleEl,
    setTitle(nextTitle) {
      titleEl.textContent = translateText(nextTitle, currentLanguage());
    },
  };
}
