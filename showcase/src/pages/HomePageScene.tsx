import React from "react";
import { useCurrentFrame } from "remotion";
import { Stage25D, CameraKeyframe } from "../camera/Stage25D";
import { CrmShell } from "../components/CrmShell";
import { CrmIcon } from "../components/Icons";
import { BrandLogo } from "../components/BrandLogo";
import { CrmToast } from "../components/Toast";
import { AnimatedCursor } from "../interactions/Cursor";
import { SpotlightButton } from "../interactions/SpotlightFrame";
import { KineticHeadline } from "../typography/KineticHeadline";
import { GlassCallout } from "../typography/GlassCallout";
import { DARK_THEME, FONT_ARABIC, FONT_MONO } from "../styles/tokens";
import { DEMO_USER } from "../data/mockData";
import { envelope, uiProgress } from "../utils/easing";

const SHORTCUTS = [
  { id: "workspace", title: "مخزون المقر", desc: "جدول العقارات الموحد والأسعار والنشر", badge: "48 عقار" },
  { id: "inventories", title: "المخازن", desc: "مجموعات عقارية مخصصة وقوائم الوكلاء", badge: "4 قوائم" },
  { id: "whatsapp", title: "واتساب", desc: "محادثات العملاء والردود المقترحة بالذكاء الاصطناعي", badge: "3 غير مقروءة", highlight: true },
  { id: "clients", title: "العملاء", desc: "ملكية العملاء والمعاينات وقوائم الانتظار", badge: "124 عميل" },
  { id: "agents", title: "الوكلاء", desc: "متابعة سرعة الرد ومعدل الاستجابة لحظياً", badge: "4 وكلاء" },
];

/**
 * Scene 1: Home Dashboard (#home)
 * Duration: 520 frames (8.67s @ 60fps)
 * - 0..105: 2.5D Establishing Shot (Greeting + 4 KPI cards + Quick Shortcuts)
 * - 105..245: Spotlight 1 — Quick Search (⌘K) typing "التجمع" & instant preview
 * - 245..455: Spotlight 2 — Notifications Bell → Waitlist Match alert → Click "إرسال" to WhatsApp
 * - 455..520: Smooth release to wide overview
 */
export const HomePageScene: React.FC = () => {
  const frame = useCurrentFrame();
  const T = DARK_THEME;

  // Spotlight isolation windows
  const iso1 = envelope(frame, 108, 22, 222, 22);
  const iso2 = envelope(frame, 260, 22, 430, 24);
  const isolate = Math.max(iso1, iso2);

  // Typed text inside Quick Search after click @155
  const typedText = "التجمع الخامس";
  const typedChars = frame >= 162 ? Math.min(typedText.length, Math.floor((frame - 162) / 3)) : 0;
  const searchQuery = typedText.slice(0, typedChars);

  // Notifications dropdown open after click @325
  const dropdownP = envelope(frame, 326, 18, 434, 18);
  const sentWaitlist = frame >= 388;

  const keyframes: CameraKeyframe[] = [
    { frame: 0, zoom: 1.12, focusX: 690, focusY: 260, rotateX: 2.0, rotateY: -1.5, yOffset: 112 },
    { frame: 65, zoom: 1.16, focusX: 690, focusY: 265, rotateX: 0.5, rotateY: -0.3, yOffset: 104 },
    { frame: 108, zoom: 1.22, focusX: 690, focusY: 340, rotateX: 0, rotateY: 0, yOffset: 24 },
    // Macro zoom 1.62x to Quick Search in top bar (keeping KPIs visible below)
    { frame: 138, zoom: 1.62, focusX: 430, focusY: 135, rotateX: 0, rotateY: 0, yOffset: 10 },
    { frame: 222, zoom: 1.62, focusX: 430, focusY: 135, rotateX: 0, rotateY: 0, yOffset: 10 },
    // Glide across top bar to Notifications Bell & dropdown (keeping KPIs readable in background)
    { frame: 285, zoom: 1.56, focusX: 330, focusY: 185, rotateX: 0, rotateY: 0, yOffset: 12 },
    { frame: 440, zoom: 1.56, focusX: 330, focusY: 185, rotateX: 0, rotateY: 0, yOffset: 12 },
    // Smooth release to readable wide view
    { frame: 500, zoom: 1.2, focusX: 690, focusY: 360, rotateX: 0.8, rotateY: 0.6, yOffset: 24 },
  ];

  const kpis = [
    { label: "الرسائل غير المقروءة", value: "3", sub: "محادثات تحتاج رد سريع" },
    { label: "رسائل الوكلاء غير المقروءة", value: "11", sub: "إجمالي الفريق اليوم" },
    { label: "تحديثات مخزون المقر", value: "6", sub: "وحدات جديدة وأسعار محدّثة" },
    { label: "العقارات المتاحة", value: "48", sub: "منشورة ومجهزة للإرسال" },
  ];

  return (
    <Stage25D
      frame={frame}
      keyframes={keyframes}
      isolate={isolate}
      hudLayer={
        <>
          {/* Establishing Top Headline */}
          <div style={{ position: "absolute", top: 0, left: 0, right: 0 }}>
            <KineticHeadline
              frame={frame}
              startFrame={6}
              exitFrame={90}
              eyebrow="الشاشة الرئيسية"
              headline="نظرة واحدة واضحة على يومك."
              accentWord="واضحة"
              subtitle="مؤشرات المكتب والبحث السريع وتنبيهات الفرص أمامك فوراً."
            />
          </div>

          <GlassCallout
            frame={frame}
            enterFrame={132}
            exitFrame={226}
            tag="بحث سريع (⌘K)"
            title="اعثر على أي عقار أو عميل في ثانية"
            description="ابحث فورياً في المخزون والعملاء دون التنقل بين القوائم."
            position="bottom-right"
          />

          <GlassCallout
            frame={frame}
            enterFrame={314}
            exitFrame={446}
            tag="إشعارات قائمة الانتظار"
            title="حوّل كل وحدة جديدة لفرصة بيع فورية"
            description="تنبيه فوري عند تطابق طلب عميل مع زر «إرسال» مباشر لواتساب."
            position="bottom-right"
            accentColor="#6ec2a1"
          />
        </>
      }
      focusLayer={
        <>
          {/* Spotlight 1: Unblurred Quick Search Bar + Live Instant Result Preview */}
          <SpotlightButton
            frame={frame}
            clickFrame={155}
            x={304}
            y={10}
            width={236}
            height={32}
            opacity={iso1}
          >
            <div
              style={{
                width: "100%",
                height: "100%",
                borderRadius: 8,
                background: T.bgRaised,
                border: `1px solid ${T.accent}`,
                display: "flex",
                alignItems: "center",
                gap: 8,
                padding: "0 10px",
                fontFamily: FONT_ARABIC,
                fontSize: 13,
                color: searchQuery ? T.textPrimary : T.textTertiary,
              }}
            >
              <CrmIcon name="search" size={14} color={T.accent} />
              <span>{searchQuery || "بحث سريع... (⌘K)"}</span>
              {frame >= 155 && frame < 225 && (
                <span
                  style={{
                    width: 1.5,
                    height: 14,
                    background: T.accent,
                    opacity: Math.floor(frame / 18) % 2 === 0 ? 1 : 0,
                  }}
                />
              )}
            </div>
          </SpotlightButton>

          {/* Instant search autocomplete suggestion card */}
          {frame >= 175 && iso1 > 0.05 && (
            <div
              dir="rtl"
              lang="ar"
              style={{
                position: "absolute",
                left: 258,
                top: 50,
                width: 320,
                borderRadius: 12,
                background: T.bgRaised,
                border: `1px solid ${T.borderStrong}`,
                boxShadow: T.shadowPopover,
                padding: 10,
                fontFamily: FONT_ARABIC,
                opacity: Math.min(iso1, uiProgress(frame, 175, 16)),
                zIndex: 65,
              }}
            >
              <div style={{ fontSize: 11.5, color: T.textTertiary, padding: "2px 6px 6px" }}>
                نتائج فورية في مخزون المقر
              </div>
              <div
                style={{
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  padding: "8px 10px",
                  borderRadius: 8,
                  background: T.bgSelected,
                  border: `1px solid ${T.accentLine}`,
                }}
              >
                <div>
                  <div style={{ fontSize: 13, fontWeight: 600, color: T.textPrimary }}>
                    شقة 3 غرف مشمسة — التجمع الخامس
                  </div>
                  <div style={{ fontSize: 11.5, color: T.textTertiary }}>
                    <bdi style={{ fontFamily: FONT_MONO }}>AAA-000001</bdi> · 5,200,000 ج.م
                  </div>
                </div>
                <span style={{ fontSize: 11, color: T.okText, background: T.okSoft, padding: "2px 7px", borderRadius: 6 }}>
                  متاح
                </span>
              </div>
            </div>
          )}

          {/* Spotlight 2: Unblurred Notifications Bell */}
          <SpotlightButton
            frame={frame}
            clickFrame={325}
            x={178}
            y={10}
            width={32}
            height={32}
            opacity={iso2}
          >
            <div
              style={{
                width: "100%",
                height: "100%",
                borderRadius: 8,
                background: T.bgRaised,
                display: "grid",
                placeItems: "center",
                position: "relative",
              }}
            >
              <CrmIcon name="bell" size={15} color={T.textPrimary} />
              {!sentWaitlist && (
                <span
                  style={{
                    position: "absolute",
                    top: -4,
                    left: -4,
                    width: 16,
                    height: 16,
                    borderRadius: 999,
                    background: T.accent,
                    color: T.accentOn,
                    fontSize: 10,
                    fontWeight: 600,
                    display: "grid",
                    placeItems: "center",
                    fontFamily: FONT_MONO,
                  }}
                >
                  2
                </span>
              )}
            </div>
          </SpotlightButton>

          {/* Opened Notifications Dropdown with Waitlist Fulfilled Send Button */}
          {dropdownP > 0.02 && (
            <div
              dir="rtl"
              lang="ar"
              style={{
                position: "absolute",
                left: 110,
                top: 50,
                width: 390,
                borderRadius: 14,
                background: T.bgRaised,
                border: `1px solid ${T.borderStrong}`,
                boxShadow: T.shadowPopover,
                fontFamily: FONT_ARABIC,
                opacity: dropdownP,
                transform: `translate3d(0, ${((1 - dropdownP) * 10).toFixed(1)}px, 0)`,
                overflow: "hidden",
                zIndex: 66,
              }}
            >
              <div
                style={{
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  padding: "12px 14px",
                  borderBottom: `1px solid ${T.border}`,
                }}
              >
                <span style={{ fontSize: 14, fontWeight: 600, color: T.textPrimary }}>الإشعارات</span>
                <span style={{ fontSize: 12, color: T.textTertiary }}>تحديد الكل كمقروء</span>
              </div>
              <div style={{ padding: 10, display: "flex", flexDirection: "column", gap: 8 }}>
                <div
                  style={{
                    padding: "11px 12px",
                    borderRadius: 10,
                    background: sentWaitlist ? T.okSoft : T.bgSelected,
                    border: `1px solid ${sentWaitlist ? T.okLine : T.accentLine}`,
                    display: "flex",
                    flexDirection: "column",
                    gap: 8,
                  }}
                >
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                    <span style={{ fontSize: 12, fontWeight: 600, color: sentWaitlist ? T.okText : T.accent }}>
                      تطابق قائمة الانتظار
                    </span>
                    <span style={{ fontSize: 11, color: T.textTertiary }}>منذ دقيقتين</span>
                  </div>
                  <div style={{ fontSize: 13, color: T.textPrimary, lineHeight: 1.45 }}>
                    العقار <bdi style={{ fontFamily: FONT_MONO }}>AAA-000001</bdi> يطابق طلب العميل <b>حسام فتحي</b> (التجمع الخامس)
                  </div>
                  <div style={{ display: "flex", justifyContent: "flex-end" }}>
                    <div
                      style={{
                        padding: "5px 12px",
                        borderRadius: 8,
                        background: sentWaitlist ? T.ok : T.accent,
                        color: T.accentOn,
                        fontSize: 12.5,
                        fontWeight: 600,
                        display: "inline-flex",
                        alignItems: "center",
                        gap: 6,
                        transform: frame >= 384 && frame <= 394 ? "scale(0.96)" : "scale(1)",
                      }}
                    >
                      <CrmIcon name={sentWaitlist ? "check" : "send"} size={13} color={T.accentOn} />
                      <span>{sentWaitlist ? "تم التجهيز في واتساب" : "إرسال للعميل"}</span>
                    </div>
                  </div>
                </div>
              </div>
            </div>
          )}

          <CrmToast
            frame={frame}
            enterFrame={390}
            exitFrame={465}
            message="تم تجهيز إعلان AAA-000001 وإرفاق الصور في محادثة حسام فتحي"
            tone="success"
          />

          <AnimatedCursor
            frame={frame}
            enterFrame={120}
            exitFrame={435}
            waypoints={[
              { frame: 122, x: 580, y: 120 },
              { frame: 155, x: 422, y: 26, click: true },
              { frame: 240, x: 380, y: 80 },
              { frame: 325, x: 194, y: 26, click: true },
              { frame: 386, x: 175, y: 186, click: true },
              { frame: 430, x: 175, y: 186 },
            ]}
          />
        </>
      }
    >
      <CrmShell
        activeRoute="home"
        collapsedSidebar
        searchValue={searchQuery}
        unreadNotifs={sentWaitlist ? 1 : 2}
        coreBrainActive={frame >= 386 && frame <= 440}
        coreBrainPulse={(frame % 30) / 30}
      >
        <div style={{ display: "flex", flexDirection: "column", gap: 22 }}>
          {/* Greeting Header */}
          <div
            style={{
              display: "flex",
              alignItems: "center",
              gap: 14,
              padding: "16px 20px",
              borderRadius: 14,
              background: T.card,
              border: `1px solid ${T.border}`,
            }}
          >
            <div
              style={{
                width: 48,
                height: 48,
                borderRadius: 12,
                background: T.bgApp,
                border: `1px solid ${T.border}`,
                display: "grid",
                placeItems: "center",
              }}
            >
              <BrandLogo height={26} color={T.textPrimary} />
            </div>
            <div>
              <div style={{ fontSize: 18, fontWeight: 600, color: T.textPrimary }}>
                بسيط CRM · {DEMO_USER.displayName}
              </div>
              <div style={{ fontSize: 13, color: T.textTertiary }}>
                الخميس، 3 ديسمبر 2026 · <bdi style={{ fontFamily: FONT_MONO }}>{DEMO_USER.code}</bdi>
              </div>
            </div>
          </div>

          {/* 4 Metric KPI Cards */}
          <div style={{ display: "grid", gridTemplateColumns: "repeat(4, 1fr)", gap: 16 }}>
            {kpis.map((k) => (
              <div
                key={k.label}
                style={{
                  background: T.card,
                  border: `1px solid ${T.border}`,
                  borderRadius: 14,
                  padding: "16px 18px",
                  display: "flex",
                  flexDirection: "column",
                  gap: 6,
                }}
              >
                <span style={{ fontSize: 13, color: T.textTertiary }}>{k.label}</span>
                <bdi style={{ fontSize: 30, fontWeight: 600, color: T.textPrimary, fontFamily: FONT_MONO }}>
                  {k.value}
                </bdi>
                <span style={{ fontSize: 12, color: T.textTertiary }}>{k.sub}</span>
              </div>
            ))}
          </div>

          {/* Quick Shortcuts Grid */}
          <div>
            <div style={{ fontSize: 16, fontWeight: 600, color: T.textPrimary, marginBottom: 12 }}>
              اختصارات سريعة
            </div>
            <div style={{ display: "grid", gridTemplateColumns: "repeat(3, 1fr)", gap: 14 }}>
              {SHORTCUTS.map((s) => (
                <div
                  key={s.id}
                  style={{
                    background: T.card,
                    border: `1px solid ${T.border}`,
                    borderRadius: 14,
                    padding: "16px 18px",
                    display: "flex",
                    flexDirection: "column",
                    gap: 10,
                  }}
                >
                  <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
                    <div
                      style={{
                        width: 34,
                        height: 34,
                        borderRadius: 9,
                        background: "rgba(250,250,250,0.03)",
                        border: `1px solid ${T.border}`,
                        display: "grid",
                        placeItems: "center",
                      }}
                    >
                      <CrmIcon name={s.id} size={17} color={s.highlight ? T.accent : T.textSecondary} />
                    </div>
                    <span
                      style={{
                        fontSize: 11.5,
                        fontWeight: 500,
                        padding: "3px 9px",
                        borderRadius: 6,
                        background: s.highlight ? T.accentSoft : "rgba(250,250,250,0.05)",
                        border: `1px solid ${s.highlight ? T.accentLine : T.border}`,
                        color: s.highlight ? T.accent : T.textSecondary,
                      }}
                    >
                      {s.badge}
                    </span>
                  </div>
                  <div>
                    <div style={{ fontSize: 15, fontWeight: 600, color: T.textPrimary }}>{s.title}</div>
                    <div style={{ fontSize: 12.5, color: T.textTertiary, marginTop: 3 }}>{s.desc}</div>
                  </div>
                  <div style={{ display: "flex", alignItems: "center", gap: 4, fontSize: 12, color: T.accent }}>
                    <span>فتح الصفحة</span>
                    <CrmIcon name="chevronRight" size={14} color={T.accent} flipRtl />
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>
      </CrmShell>
    </Stage25D>
  );
};
