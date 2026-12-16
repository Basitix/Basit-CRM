/**
 * Shared Appearance (System | Light | Dark) and Language (English | Arabic) segmented switchers
 * for Mobile Settings, Mobile Account Sheet, Desktop Settings, and Developer Settings.
 */
import { createSegmentedControl } from "./SegmentedControl.js";
import { getThemePreference, setThemePreference, subscribeTheme } from "../theme.js";
import { currentLanguage, t } from "../i18n.js";

const THEME_OPTIONS = [
  { id: "system", labelKey: "theme_system" },
  { id: "light", labelKey: "theme_light" },
  { id: "dark", labelKey: "theme_dark" },
];

function buildPreferenceCard({
  variant = "desktop",
  id = "",
  titleText = "",
  descText = "",
  items = [],
  activeId = "",
  ariaLabel = "",
  colsClass = "",
  onChange = null,
} = {}) {
  const seg = createSegmentedControl({
    items,
    activeId,
    ariaLabel,
    className: variant === "desktop" ? `theme-segmented ${colsClass}`.trim() : "",
    onChange,
  });

  const wrap = document.createElement("div");
  if (id) wrap.id = id;
  wrap.className = variant === "mobile"
    ? "m-settings-card"
    : variant === "inline"
      ? "m-appearance-row"
      : "card theme-settings-card";

  if (variant === "desktop") {
    const title = document.createElement("h2");
    title.textContent = titleText;
    const desc = document.createElement("p");
    desc.className = "muted small";
    desc.textContent = descText;
    wrap.append(title, desc, seg.el);
  } else {
    const top = document.createElement("div");
    top.className = "m-settings-card-top";
    const textWrap = document.createElement("div");
    textWrap.className = "m-settings-card-text";
    const title = document.createElement("p");
    title.className = "m-settings-card-title";
    title.textContent = titleText;
    const desc = document.createElement("p");
    desc.className = "m-settings-card-desc";
    desc.textContent = descText;
    textWrap.append(title, desc);
    top.appendChild(textWrap);
    wrap.append(top, seg.el);
  }

  return { wrap, seg };
}

/**
 * Create a localized Appearance switcher synchronized with theme.js.
 * @param {{ variant?: "desktop"|"mobile"|"inline", lang?: string, onChanged?: Function }} opts
 */
export function createAppearanceControl({
  variant = "desktop",
  lang = currentLanguage(),
  onChanged = null,
} = {}) {
  const items = THEME_OPTIONS.map((opt) => ({ id: opt.id, label: t(opt.labelKey, lang) }));
  const { wrap, seg } = buildPreferenceCard({
    variant,
    titleText: t("appearance", lang),
    descText: t("theme_hint", lang),
    items,
    activeId: getThemePreference(),
    ariaLabel: t("appearance", lang),
    onChange: (pref) => {
      const resolved = setThemePreference(pref);
      onChanged?.(pref, resolved);
    },
  });
  wrap.dataset.appearanceControl = "true";

  let wasConnected = Boolean(wrap.isConnected);
  const unsubscribe = subscribeTheme(({ preference }) => {
    if (wrap.isConnected) {
      wasConnected = true;
    } else if (wasConnected) {
      unsubscribe();
      return;
    }
    seg.setActive(preference);
  });

  return wrap;
}

/**
 * Create a localized Language segmented switcher matching createAppearanceControl.
 * @param {{ variant?: "desktop"|"mobile"|"inline", id?: string, lang?: string, current?: string, onSelect?: Function }} opts
 */
export function createLanguageControl({
  variant = "desktop",
  id = "",
  lang = currentLanguage(),
  current = lang,
  onSelect = null,
} = {}) {
  const active = current === "ar" ? "ar" : "en";
  const items = [
    { id: "en", label: t("english", lang) },
    { id: "ar", label: t("arabic", lang) },
  ];
  const { wrap, seg } = buildPreferenceCard({
    variant,
    id,
    titleText: t("language", lang),
    descText: t("language_hint", lang),
    items,
    activeId: active,
    ariaLabel: t("language", lang),
    colsClass: "cols-2",
    onChange: async (nextLang) => {
      const ok = await onSelect?.(nextLang);
      if (ok === false) seg.setActive(active);
    },
  });
  wrap.dataset.languageControl = "true";
  return wrap;
}
