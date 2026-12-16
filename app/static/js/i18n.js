import { EXACT as AR_EXACT, PATTERNS as AR_PATTERNS } from "./ar_dict.js";

// Precompile regex patterns for high performance
const LOOSE_ATTR_ONLY = new Set([
  "^Open (.+?)$",
  "^Preview (.+?)$",
  "^Download (.+?)$",
  "^Remove (.+?)$",
  "^Edit (.+?)$",
  "^Upload (.+?)$",
  "^Delete (.+?)$",
]);

const COMPILED_PATTERNS = AR_PATTERNS.map(([pattern, replacement]) => [
  new RegExp(pattern),
  replacement,
  LOOSE_ATTR_ONLY.has(pattern),
]);

export const DICTIONARY = {
  en: {
    home: "Home",
    agents: "Agents",
    hq_inventory: "HQ Inventory",
    inventories: "Inventories",
    tasks: "Tasks",
    whatsapp: "WhatsApp",
    clients: "Clients",
    announcements: "Announcements",
    accounts: "Accounts",
    audit_log: "Audit log",
    settings: "Settings",
    updates: "Updates",
    about: "About",
    main: "Main",
    administration: "Administration",
    sign_in: "Sign in",
    sign_out: "Sign out",
    username: "Username",
    password: "Password",
    support: "Support",
    language: "Language",
    english: "English",
    arabic: "العربية",
    app_name: "Basit CRM",
    by: "Basit",
    cannot_reach_server: "Cannot reach the server",
    retry: "Try again",
    set_owner_password: "Set your owner password",
    password_notice: "You are signed in with the default password. Choose a new one to continue.",
    current_password: "Current password",
    new_password: "New password",
    repeat_new_password: "Repeat new password",
    save_password: "Save password",
    menu: "Menu",
    activity: "Activity",
    save: "Save",
    language_hint: "Choose your preferred language for this account.",
    language_saved: "Language saved.",
    no_permission: "You do not have permission to view this page.",
    load_more: "Load more",
    loading: "Loading…",
    save_name: "Save name",
    app_settings: "App settings",
    language_selector: "Language",
    date_never: "Never",
    unsure: "Unknown",
    whatsapp_line_setup: "WhatsApp line setup",
    whatsapp_line_notice: "The owner and each agent can connect their own WhatsApp number to Meta's WhatsApp Business Platform.",
    account: "Account",
    line: "Line",
    last_message_received: "Last message received",
    connected: "Connected",
    setup_unfinished: "Setup unfinished",
    no_line_yet: "No line yet",
    manage_line: "Manage line",
    set_up_line: "Set up line",
    no_accounts_for_whatsapp: "No accounts are available for WhatsApp line setup.",
    could_not_open_whatsapp_setup: "Could not open WhatsApp line setup.",
    password_heading: "Password",
    password_change_hint: "Change the password you sign in with.",
    change_password_button: "Change password",
    passwords_do_not_match: "Passwords do not match.",
    password_changed: "Password changed.",
    could_not_change_language: "Could not change language.",
    copy_text: "Copy",
    copied: "Copied.",
    select_text_to_copy: "Select the text and copy it.",
    generate: "Generate",
    generate_new: "Generate a new one",
    back: "Back",
    next: "Next",
    close: "Close",
    clear_saved_credentials: "Clear saved WhatsApp credentials",
    clear_credentials_confirm: "Clear the saved WhatsApp credentials? This WhatsApp line will stop working until setup is repeated.",
    clear_credentials: "Clear credentials",
    done: "Done",
    missing: "Missing",
    not_yet: "Not yet",
    save_short: "Save",
    no_line_details: "No accounts are available for WhatsApp line setup.",
    appearance: "Appearance",
    theme_hint: "Choose dark, light, or match your device appearance.",
    theme_system: "System",
    theme_dark: "Dark",
    theme_light: "Light",
    appearance_saved: "Appearance saved.",
  },
  ar: {
    home: "الرئيسية",
    agents: "الوكلاء",
    hq_inventory: "مخزون المقر",
    inventories: "المخازن",
    tasks: "المهام",
    whatsapp: "واتساب",
    clients: "العملاء",
    announcements: "الإعلانات",
    accounts: "الحسابات",
    audit_log: "سجل المراجعة",
    settings: "الإعدادات",
    updates: "التحديثات",
    about: "حول التطبيق",
    main: "القائمة الرئيسية",
    administration: "الإدارة",
    sign_in: "تسجيل الدخول",
    sign_out: "تسجيل الخروج",
    username: "اسم المستخدم",
    password: "كلمة المرور",
    support: "الدعم الفني",
    language: "اللغة",
    english: "English",
    arabic: "العربية",
    app_name: "بسيط CRM",
    by: "بسيط",
    cannot_reach_server: "تعذّر الوصول إلى الخادم",
    retry: "إعادة المحاولة",
    set_owner_password: "تعيين كلمة مرور المالك",
    password_notice: "أنت مسجّل الدخول بكلمة المرور الافتراضية. يُرجى اختيار كلمة مرور جديدة للمتابعة.",
    current_password: "كلمة المرور الحالية",
    new_password: "كلمة المرور الجديدة",
    repeat_new_password: "تأكيد كلمة المرور الجديدة",
    save_password: "حفظ كلمة المرور",
    menu: "القائمة",
    activity: "النشاط",
    save: "حفظ",
    language_hint: "اختر اللغة المفضلة لواجهة هذا الحساب.",
    language_saved: "تم حفظ اللغة.",
    no_permission: "ليس لديك صلاحية لعرض هذه الصفحة.",
    load_more: "تحميل المزيد",
    loading: "جارٍ التحميل…",
    save_name: "حفظ الاسم",
    app_settings: "إعدادات التطبيق",
    language_selector: "اللغة",
    date_never: "لم يُسجَّل",
    unsure: "غير معروف",
    whatsapp_line_setup: "إعداد خط واتساب",
    whatsapp_line_notice: "يمكن للمالك ولكل وكيل ربط رقم واتساب الخاص به بمنصة واتساب للأعمال من Meta.",
    account: "الحساب",
    line: "الخط",
    last_message_received: "آخر رسالة مُستلمة",
    connected: "متصل",
    setup_unfinished: "الإعداد غير مكتمل",
    no_line_yet: "لا يوجد خط بعد",
    manage_line: "إدارة الخط",
    set_up_line: "إعداد الخط",
    no_accounts_for_whatsapp: "لا توجد حسابات متاحة لإعداد خط واتساب.",
    could_not_open_whatsapp_setup: "تعذّر فتح إعداد خط واتساب.",
    password_heading: "كلمة المرور",
    password_change_hint: "تغيير كلمة المرور التي تستخدمها لتسجيل الدخول.",
    change_password_button: "تغيير كلمة المرور",
    passwords_do_not_match: "كلمتا المرور غير متطابقتين.",
    password_changed: "تم تغيير كلمة المرور.",
    could_not_change_language: "تعذّر تغيير اللغة.",
    copy_text: "نسخ",
    copied: "تم النسخ.",
    select_text_to_copy: "حدّد النص وانسخه.",
    generate: "إنشاء",
    generate_new: "إنشاء رمز جديد",
    back: "السابق",
    next: "التالي",
    close: "إغلاق",
    clear_saved_credentials: "مسح بيانات اعتماد واتساب المحفوظة",
    clear_credentials_confirm: "هل تريد مسح بيانات اعتماد واتساب المحفوظة؟ سيتوقف خط واتساب هذا عن العمل حتى تُعيد إعداده.",
    clear_credentials: "مسح بيانات الاعتماد",
    done: "مكتمل",
    missing: "ناقص",
    not_yet: "لم يتم بعد",
    save_short: "حفظ",
    no_line_details: "لا توجد حسابات متاحة لإعداد خط واتساب.",
    appearance: "المظهر",
    theme_hint: "اختر الوضع الداكن أو الفاتح أو مطابقة مظهر جهازك.",
    theme_system: "النظام",
    theme_dark: "داكن",
    theme_light: "فاتح",
    appearance_saved: "تم حفظ المظهر.",
    ...AR_EXACT,
  },
};

export function normalizeLanguage(value) {
  const input = String(value ?? "").trim().toLowerCase();
  return input === "ar" ? "ar" : "en";
}

export function currentLanguage() {
  if (typeof document !== "undefined") {
    const lang = normalizeLanguage(document.documentElement?.lang || document.body?.dataset?.lang || "en");
    return lang;
  }
  return "en";
}

export function translateText(text, lang = currentLanguage(), { allowLooseAttrPatterns = true, depth = 0 } = {}) {
  if (lang !== "ar" || text == null) return text;
  const str = String(text);
  if (!str.trim() || !/[A-Za-z]/.test(str)) return text;

  const trimmed = str.trim();
  if (AR_EXACT[trimmed]) {
    return str.replace(trimmed, AR_EXACT[trimmed]);
  }

  for (const [re, repl, isAttrOnly] of COMPILED_PATTERNS) {
    if (isAttrOnly && !allowLooseAttrPatterns) continue;
    const match = re.exec(trimmed);
    if (match) {
      const res = repl.replace(/\$\$|\$(\d+)/g, (tok, idx) => {
        if (tok === "$$") return "$";
        const cap = match[Number(idx)] ?? "";
        return depth < 2 ? translateText(cap, "ar", { allowLooseAttrPatterns: false, depth: depth + 1 }) : cap;
      });
      return str.replace(trimmed, res);
    }
  }

  return text;
}

export function t(key, lang = currentLanguage()) {
  const selected = normalizeLanguage(lang);
  if (selected === "ar") {
    if (DICTIONARY.ar[key]) return DICTIONARY.ar[key];
    return translateText(key, "ar");
  }
  return DICTIONARY.en[key] || key;
}

let observer = null;
let isTranslating = false;

const USER_CONTENT_SELECTOR = [
  "td.cell-text",
  ".inv-name",
  ".ai-match-title",
  "bdi",
  'a[href^="#workspace/"]',
  'a[href^="#whatsapp/"]',
  ".wa-account-identity h3",
  ".conv-body > b",
  ".head .who > div > b",
  ".me > span:last-child",
].join(", ");

function shouldSkipElement(el) {
  if (!el || !el.tagName) return true;
  const tag = el.tagName;
  if (tag === "SCRIPT" || tag === "STYLE" || tag === "NOSCRIPT" || tag === "TEXTAREA") return true;
  if (el.closest) {
    if (el.closest(".dev-log, pre, .mm-long-text, .conv-preview, .wa-forward-preview, .ai-incoming-text, .suggested-reply, .corechat-user-text")) return true;
    const msgContainer = el.closest(".mm-text, .mm-caption");
    if (msgContainer && !el.closest(".mm-meta")) return true;
  }
  return false;
}

function shouldSkipTextNode(parent) {
  if (shouldSkipElement(parent)) return true;
  if (parent?.closest?.(USER_CONTENT_SELECTOR)) return true;
  return false;
}

function translateAttributes(root) {
  if (!root || root.nodeType !== Node.ELEMENT_NODE || shouldSkipElement(root)) return;
  const tag = root.tagName;

  if (root.placeholder) {
    const trans = translateText(root.placeholder, "ar", { allowLooseAttrPatterns: true });
    if (trans !== root.placeholder) root.placeholder = trans;
  }
  if (root.title) {
    const trans = translateText(root.title, "ar", { allowLooseAttrPatterns: true });
    if (trans !== root.title) root.title = trans;
  }
  const aria = root.getAttribute("aria-label");
  if (aria) {
    const trans = translateText(aria, "ar", { allowLooseAttrPatterns: true });
    if (trans !== aria) root.setAttribute("aria-label", trans);
  }
  if (tag === "INPUT" && (root.type === "button" || root.type === "submit")) {
    const trans = translateText(root.value, "ar", { allowLooseAttrPatterns: true });
    if (trans !== root.value) root.value = trans;
  }
  if (tag === "OPTION" && root.text) {
    const trans = translateText(root.text, "ar", { allowLooseAttrPatterns: false });
    if (trans !== root.text) root.text = trans;
  }
}

export function translateElement(root) {
  if (!root || currentLanguage() !== "ar") return;
  if (root.nodeType === Node.TEXT_NODE) {
    const raw = root.textContent;
    if (raw && /[A-Za-z]/.test(raw)) {
      if (!shouldSkipTextNode(root.parentElement)) {
        const trans = translateText(raw, "ar", { allowLooseAttrPatterns: false });
        if (trans !== raw) root.textContent = trans;
      }
    }
    return;
  }
  if (root.nodeType === Node.ELEMENT_NODE) {
    if (shouldSkipElement(root)) return;
    translateAttributes(root);

    for (let child = root.firstChild; child; child = child.nextSibling) {
      translateElement(child);
    }
  }
}

export function startDomObserver() {
  if (typeof document === "undefined") return;
  if (observer) {
    observer.disconnect();
    observer = null;
  }

  if (currentLanguage() !== "ar") return;

  isTranslating = true;
  try {
    if (document.body) translateElement(document.body);
  } finally {
    isTranslating = false;
  }

  observer = new MutationObserver((mutations) => {
    if (isTranslating || currentLanguage() !== "ar") return;
    isTranslating = true;
    try {
      for (const m of mutations) {
        if (m.type === "childList") {
          for (const node of m.addedNodes) {
            translateElement(node);
          }
        } else if (m.type === "characterData") {
          const raw = m.target.textContent;
          if (raw && /[A-Za-z]/.test(raw)) {
            if (!shouldSkipTextNode(m.target.parentElement)) {
              const trans = translateText(raw, "ar", { allowLooseAttrPatterns: false });
              if (trans !== raw) m.target.textContent = trans;
            }
          }
        } else if (m.type === "attributes") {
          translateAttributes(m.target);
        }
      }
      observer?.takeRecords();
    } finally {
      isTranslating = false;
    }
  });

  if (document.body) {
    observer.observe(document.body, {
      childList: true,
      subtree: true,
      characterData: true,
      attributes: true,
      attributeFilter: ["placeholder", "title", "aria-label", "value"],
    });
  }
}

export function applyDocumentLanguage(lang) {
  const selected = normalizeLanguage(lang);
  if (typeof document !== "undefined") {
    document.documentElement.lang = selected;
    document.documentElement.dir = selected === "ar" ? "rtl" : "ltr";
    if (document.body) {
      document.body.setAttribute("dir", selected === "ar" ? "rtl" : "ltr");
      document.body.classList.toggle("rtl", selected === "ar");
      document.body.dataset.lang = selected;
    }
    startDomObserver();
    if (typeof window !== "undefined") {
      window.dispatchEvent(new CustomEvent("mm:language-changed", { detail: { lang: selected } }));
    }
  }
  return selected;
}
