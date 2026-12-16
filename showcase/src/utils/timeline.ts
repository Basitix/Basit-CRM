/**
 * Data-driven scene manifest & dynamic timeline calculator.
 * Composition duration, click/confirm cues, and zoom whooshes automatically adapt to this manifest.
 */

export const FPS = 60;
export const WIDTH = 1920;
export const HEIGHT = 1080;
export const TRANSITION_FRAMES = 22;

export interface InteractionCue {
  id: string;
  label: string;
  zoomFrame?: number;   // local frame when camera begins macro zoom (triggers soft zoom whoosh)
  clickFrame: number;   // local frame within scene
  confirmFrame?: number;// local frame for soft confirmation chime
}

export interface SceneDefinition {
  id: string;
  route: string;
  titleAr: string;
  titleEn: string;
  durationInFrames: number;
  interactions: InteractionCue[];
}

export const SCENE_MANIFEST: SceneDefinition[] = [
  {
    id: "intro",
    route: "intro",
    titleAr: "مقدمة بسيط CRM",
    titleEn: "Brand Introduction",
    durationInFrames: 340,
    interactions: [],
  },
  {
    id: "home",
    route: "#home",
    titleAr: "الرئيسية",
    titleEn: "Home Dashboard",
    durationInFrames: 530,
    interactions: [
      { id: "quick-search", label: "بحث سريع (⌘K)", zoomFrame: 110, clickFrame: 155 },
      { id: "notif-waitlist-send", label: "الإشعارات → إرسال تطابق قائمة الانتظار", zoomFrame: 258, clickFrame: 325, confirmFrame: 390 },
    ],
  },
  {
    id: "agents",
    route: "#agents",
    titleAr: "الوكلاء",
    titleEn: "Agents Analytics & Detail",
    durationInFrames: 550,
    interactions: [
      { id: "agents-range", label: "فلتر الفترة الزمنية (هذا الشهر)", zoomFrame: 110, clickFrame: 155 },
      { id: "agent-detail-campaign", label: "تفاصيل الوكيل + منحنى الحملة", zoomFrame: 318, clickFrame: 384, confirmFrame: 390 },
    ],
  },
  {
    id: "workspace",
    route: "#workspace",
    titleAr: "مخزون المقر",
    titleEn: "HQ Inventory",
    durationInFrames: 850, // +70f extra breathing room on Gemini AI ad parser wow moment
    interactions: [
      { id: "add-with-ai", label: "إضافة بالذكاء الاصطناعي (Gemini AI)", zoomFrame: 102, clickFrame: 145, confirmFrame: 335 },
      { id: "assign-properties", label: "إسناد عقار لوكيل (حملة)", zoomFrame: 455, clickFrame: 490, confirmFrame: 575 },
      { id: "forward-export", label: "إعادة توجيه للواتساب + تصدير إكسل", zoomFrame: 660, clickFrame: 695, confirmFrame: 755 },
    ],
  },
  {
    id: "inventories",
    route: "#inventories",
    titleAr: "المخازن",
    titleEn: "Custom Inventories",
    durationInFrames: 430,
    interactions: [
      { id: "add-from-hq", label: "إضافة من مخزون المقر", zoomFrame: 145, clickFrame: 185, confirmFrame: 265 },
    ],
  },
  {
    id: "whatsapp",
    route: "#whatsapp",
    titleAr: "واتساب والردود الذكية",
    titleEn: "WhatsApp Inbox & AI",
    durationInFrames: 830, // +70f extra breathing room on WhatsApp AI approval wow moment
    interactions: [
      { id: "ai-approve", label: "موافقة على رد الذكاء الاصطناعي", zoomFrame: 108, clickFrame: 205, confirmFrame: 235 },
      { id: "quick-waitlist", label: "قائمة الانتظار السريعة + حجز معاينة", zoomFrame: 410, clickFrame: 460, confirmFrame: 535 },
      { id: "ai-mode-switch", label: "تبويب الذكاء الاصطناعي (تلقائي / موافقة)", zoomFrame: 635, clickFrame: 675, confirmFrame: 710 },
    ],
  },
  {
    id: "clients",
    route: "#clients",
    titleAr: "العملاء والمعاينات",
    titleEn: "Clients CRM, Conflicts & Viewings",
    durationInFrames: 625, // +65f extra breathing room on cross-agent conflict resolution wow moment
    interactions: [
      { id: "resolve-conflict", label: "حل تعارض عميل بين وكيلين", zoomFrame: 106, clickFrame: 205, confirmFrame: 240 },
      { id: "viewing-feedback", label: "فقاعة المعاينات + حفظ ملاحظات ما بعد المعاينة", zoomFrame: 395, clickFrame: 450, confirmFrame: 520 },
    ],
  },
  {
    id: "admin",
    route: "#accounts",
    titleAr: "الحسابات وسجل المراجعة",
    titleEn: "Accounts & Audit Log",
    durationInFrames: 490,
    interactions: [
      { id: "account-permissions", label: "مصفوفة الصلاحيات الـ 15", zoomFrame: 112, clickFrame: 165, confirmFrame: 226 },
      { id: "audit-filter", label: "تصفية سجل المراجعة الأمني", zoomFrame: 305, clickFrame: 345 },
    ],
  },
  {
    id: "settings-assistant",
    route: "#settings",
    titleAr: "الإعدادات ومساعد بسيط الذكي",
    titleEn: "Settings & Basit AI Assistant",
    durationInFrames: 590,
    interactions: [
      { id: "theme-toggle", label: "تبديل المظهر الفاتح/الداكن وإعداد واتساب", zoomFrame: 108, clickFrame: 165 },
      { id: "assistant-query", label: "استعلام مساعد بسيط الذكي بالعربية", zoomFrame: 292, clickFrame: 325, confirmFrame: 425 },
    ],
  },
  {
    id: "outro",
    route: "outro",
    titleAr: "خاتمة بسيط CRM",
    titleEn: "Capabilities & Closing",
    durationInFrames: 360,
    interactions: [],
  },
];

export interface ResolvedTimelineScene extends SceneDefinition {
  globalStart: number;
  globalEnd: number;
}

export function resolveTimeline(): {
  scenes: ResolvedTimelineScene[];
  totalFrames: number;
  clickFrames: number[];
  confirmFrames: number[];
  zoomFrames: number[];
  transitionFrames: number[];
} {
  let cursor = 0;
  const scenes: ResolvedTimelineScene[] = [];
  const clickFrames: number[] = [];
  const confirmFrames: number[] = [];
  const zoomFrames: number[] = [];
  const transitionFrames: number[] = [];

  SCENE_MANIFEST.forEach((scene, idx) => {
    const start = cursor;
    const end = start + scene.durationInFrames;
    scenes.push({ ...scene, globalStart: start, globalEnd: end });

    for (const inter of scene.interactions) {
      clickFrames.push(start + inter.clickFrame);
      if (inter.confirmFrame !== undefined) {
        confirmFrames.push(start + inter.confirmFrame);
      }
      if (inter.zoomFrame !== undefined) {
        zoomFrames.push(start + inter.zoomFrame);
      }
    }

    if (idx < SCENE_MANIFEST.length - 1) {
      transitionFrames.push(end - TRANSITION_FRAMES);
      cursor = end - TRANSITION_FRAMES;
    } else {
      cursor = end;
    }
  });

  return {
    scenes,
    totalFrames: cursor,
    clickFrames,
    confirmFrames,
    zoomFrames,
    transitionFrames,
  };
}
