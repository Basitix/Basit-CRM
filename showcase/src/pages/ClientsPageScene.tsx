import React from "react";
import { useCurrentFrame } from "remotion";
import { Stage25D, CameraKeyframe } from "../camera/Stage25D";
import { CrmShell } from "../components/CrmShell";
import { CrmIcon } from "../components/Icons";
import { CrmToast } from "../components/Toast";
import { AnimatedCursor } from "../interactions/Cursor";
import { SpotlightButton } from "../interactions/SpotlightFrame";
import { KineticHeadline } from "../typography/KineticHeadline";
import { GlassCallout } from "../typography/GlassCallout";
import { DARK_THEME, FONT_ARABIC, FONT_MONO } from "../styles/tokens";
import { DEMO_CLIENTS } from "../data/mockData";
import { envelope, uiProgress } from "../utils/easing";

/**
 * Scene 6: Clients CRM, Cross-Agent Conflicts & Mandatory Viewing Feedback (#clients → #clients/101)
 * Duration: 560 frames (9.33s @ 60fps)
 * - 0..95: 2.5D Establishing Shot of Clients CRM + Open Cross-Agent Conflict Alert
 * - 95..255: Spotlight 1 — Resolve Conflict ("حل التعارض") → Clears conflict cleanly
 * - 255..510: Client Detail (#clients/101) + Floating Viewing Bubble → Mandatory Post-Viewing Feedback ("حفظ الملاحظات")
 * - 510..560: Release
 */
export const ClientsPageScene: React.FC = () => {
  const frame = useCurrentFrame();
  const T = DARK_THEME;

  // +65f extra breathing room on cross-agent conflict resolution wow moment
  const conflictResolved = frame >= 208;
  const isDetail = frame >= 330;
  const feedbackDrawerP = envelope(frame, 451, 18, 557, 18);
  const feedbackSaved = frame >= 520;

  const iso1 = envelope(frame, 102, 20, 305, 20);
  const iso2 = envelope(frame, 395, 20, 563, 22);
  const isolate = Math.max(iso1, iso2);

  const keyframes: CameraKeyframe[] = [
    { frame: 0, zoom: 1.12, focusX: 590, focusY: 250, rotateX: 1.8, rotateY: 1.4, yOffset: 112 },
    { frame: 60, zoom: 1.16, focusX: 590, focusY: 255, rotateX: 0.4, rotateY: 0.3, yOffset: 104 },
    { frame: 100, zoom: 1.24, focusX: 590, focusY: 325, rotateX: 0, rotateY: 0, yOffset: 22 },
    // Zoom 1.48x to Open Cross-Agent Conflict banner (+65f extra hold!)
    { frame: 138, zoom: 1.48, focusX: 390, focusY: 235, rotateX: 0, rotateY: 0, yOffset: 10 },
    { frame: 300, zoom: 1.48, focusX: 390, focusY: 235, rotateX: 0, rotateY: 0, yOffset: 10 },
    // Transition into readable Client 360° Detail (#clients/101)
    { frame: 335, zoom: 1.22, focusX: 590, focusY: 350, rotateX: 0, rotateY: 0, yOffset: 20 },
    // Zoom 1.42x to Viewing Bubble & Post-Viewing Feedback Modal with client profile visible behind
    { frame: 430, zoom: 1.42, focusX: 380, focusY: 545, rotateX: 0, rotateY: 0, yOffset: 10 },
    { frame: 557, zoom: 1.42, focusX: 380, focusY: 545, rotateX: 0, rotateY: 0, yOffset: 10 },
    // Release
    { frame: 607, zoom: 1.22, focusX: 590, focusY: 350, rotateX: 0.8, rotateY: -0.6, yOffset: 24 },
  ];

  return (
    <Stage25D
      frame={frame}
      keyframes={keyframes}
      isolate={isolate}
      hudLayer={
        <>
          <div style={{ position: "absolute", top: 0, left: 0, right: 0 }}>
            <KineticHeadline
              frame={frame}
              startFrame={6}
              exitFrame={86}
              eyebrow="العملاء والمعاينات"
              headline="ملكية واضحة لكل عميل بلا تعارض."
              accentWord="بلا تعارض."
              subtitle="تتبّع تواصل العميل وامنع تداخل العمولات ووثّق كل معاينة."
            />
          </div>

          <GlassCallout
            frame={frame}
            enterFrame={136}
            exitFrame={306}
            tag="حماية العمولات وحل التعارضات"
            title="اكتشف تواصل العميل مع وكيلين فوراً"
            description="تنبيه تلقائي للمالك مع خيارات «حل التعارض» أو «نقل الملكية»."
            position="bottom-right"
            accentColor="#dfb16b"
          />

          <GlassCallout
            frame={frame}
            enterFrame={432}
            exitFrame={562}
            tag="فقاعة المعاينات والملاحظات"
            title="لا تفقد متابعة أي معاينة بعد اليوم"
            description="تطالب الفقاعة الوكيل بتسجيل انطباع العميل فور انتهاء الموعد."
            position="top-right"
            accentColor="#6ec2a1"
          />
        </>
      }
      focusLayer={
        <>
          {/* Spotlight 1: Resolve Conflict Action Pill */}
          {!isDetail && (
            <SpotlightButton
              frame={frame}
              clickFrame={205}
              x={42}
              y={166}
              width={186}
              height={32}
              opacity={iso1}
            >
              <div style={{ width: "100%", height: "100%", display: "flex", gap: 6, fontFamily: FONT_ARABIC }}>
                <div
                  style={{
                    flex: 1,
                    borderRadius: 7,
                    background: conflictResolved ? T.ok : T.accent,
                    color: T.accentOn,
                    fontSize: 12,
                    fontWeight: 600,
                    display: "grid",
                    placeItems: "center",
                  }}
                >
                  {conflictResolved ? "تم الحل ✓" : "حل التعارض"}
                </div>
                <div
                  style={{
                    padding: "0 10px",
                    borderRadius: 7,
                    background: T.bgRaised,
                    border: `1px solid ${T.borderStrong}`,
                    color: T.textSecondary,
                    fontSize: 12,
                    display: "grid",
                    placeItems: "center",
                  }}
                >
                  نقل
                </div>
              </div>
            </SpotlightButton>
          )}

          {/* Spotlight 2: Urgent Floating Viewing Bubble */}
          {isDetail && (
            <SpotlightButton
              frame={frame}
              clickFrame={450}
              x={82}
              y={802}
              width={215}
              height={36}
              opacity={frame < 470 ? iso2 : 0}
              radius={999}
            >
              <div
                style={{
                  width: "100%",
                  height: "100%",
                  borderRadius: 999,
                  background: "#261f14",
                  border: `1.5px solid ${T.warn}`,
                  color: T.warnText,
                  fontFamily: FONT_ARABIC,
                  fontSize: 12.5,
                  fontWeight: 600,
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "center",
                  gap: 7,
                }}
              >
                <CrmIcon name="calendar" size={14} color={T.warnText} />
                <span>اكتب ملاحظات المعاينة (1)</span>
              </div>
            </SpotlightButton>
          )}

          {/* Mandatory Post-Viewing Feedback Modal */}
          {feedbackDrawerP > 0.02 && (
            <div
              dir="rtl"
              lang="ar"
              style={{
                position: "absolute",
                left: 64,
                top: 392,
                width: 470,
                borderRadius: 18,
                background: T.bgRaised,
                border: `1.5px solid ${feedbackSaved ? T.ok : T.warn}`,
                boxShadow: T.shadowPopover,
                padding: "18px 20px",
                fontFamily: FONT_ARABIC,
                opacity: feedbackDrawerP,
                transform: `translate3d(0, ${((1 - feedbackDrawerP) * 16).toFixed(1)}px, 0)`,
                display: "flex",
                flexDirection: "column",
                gap: 12,
                zIndex: 66,
              }}
            >
              <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
                <span style={{ fontSize: 15.5, fontWeight: 600, color: T.textPrimary }}>
                  تقييم ما بعد المعاينة (إلزامي)
                </span>
                <span style={{ fontSize: 11.5, padding: "2px 8px", borderRadius: 6, background: T.warnSoft, color: T.warnText }}>
                  حسام فتحي · AAA-000001
                </span>
              </div>
              <div style={{ padding: "10px 12px", borderRadius: 10, background: T.bgApp, border: `1px solid ${T.border}`, fontSize: 13, color: T.textPrimary, lineHeight: 1.55 }}>
                العميل أُعجب بمساحة الريسبشن والإطلالة، وطلب مراجعة خطة السداد لـ 7 سنوات قبل الحجز النهائي غداً.
              </div>
              <div style={{ display: "flex", justifyContent: "flex-end" }}>
                <div
                  style={{
                    padding: "7px 18px",
                    borderRadius: 8,
                    background: feedbackSaved ? T.ok : T.accent,
                    color: T.accentOn,
                    fontSize: 13,
                    fontWeight: 600,
                    transform: frame >= 516 && frame <= 526 ? "scale(0.96)" : "scale(1)",
                  }}
                >
                  {feedbackSaved ? "تم حفظ الملاحظات ✓" : "حفظ الملاحظات"}
                </div>
              </div>
            </div>
          )}

          <CrmToast frame={frame} enterFrame={216} exitFrame={310} message="تم تثبيت ملكية منى عبدالرحمن للوكيلة نادية منصور" />
          <CrmToast frame={frame} enterFrame={523} exitFrame={595} message="تم توثيق ملاحظات معاينة حسام فتحي في ملف العميل" />

          <AnimatedCursor
            frame={frame}
            enterFrame={112}
            exitFrame={560}
            waypoints={[
              { frame: 115, x: 320, y: 240 },
              { frame: 205, x: 168, y: 182, click: true },
              { frame: 410, x: 240, y: 740 },
              { frame: 450, x: 185, y: 820, click: true },
              { frame: 519, x: 145, y: 534, click: true },
              { frame: 555, x: 145, y: 534 },
            ]}
          />
        </>
      }
    >
      <CrmShell
        activeRoute="clients"
        showViewingBubble={isDetail && !feedbackSaved}
        viewingBubbleText="اكتب ملاحظات المعاينة (1)"
        viewingBubbleUrgent
      >
        {!isDetail ? (
          <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
              <div>
                <div style={{ fontSize: 20, fontWeight: 600, color: T.textPrimary }}>العملاء</div>
                <div style={{ fontSize: 12.5, color: T.textTertiary }}>ملكية العملاء، قوائم الانتظار، وحل التعارضات</div>
              </div>
              <div style={{ display: "flex", gap: 8 }}>
                <div style={{ height: 34, padding: "0 12px", borderRadius: 8, border: `1px solid ${T.border}`, background: T.card, display: "flex", alignItems: "center", fontSize: 12.5, color: T.textPrimary }}>
                  نقل جماعي
                </div>
                <div style={{ height: 34, padding: "0 14px", borderRadius: 8, background: T.accent, color: T.accentOn, display: "flex", alignItems: "center", gap: 6, fontSize: 12.5, fontWeight: 600 }}>
                  <CrmIcon name="calendar" size={14} color={T.accentOn} />
                  <span>حجز معاينة</span>
                </div>
              </div>
            </div>

            {/* Open Cross-Agent Conflict Alert Banner */}
            <div
              style={{
                padding: "13px 16px",
                borderRadius: 14,
                background: conflictResolved ? T.okSoft : T.warnSoft,
                border: `1px solid ${conflictResolved ? T.okLine : T.warnLine}`,
                display: "flex",
                alignItems: "center",
                justifyContent: "space-between",
              }}
            >
              <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
                <CrmIcon name={conflictResolved ? "check" : "alert"} size={18} color={conflictResolved ? T.okText : T.warnText} />
                <div>
                  <div style={{ fontSize: 13.5, fontWeight: 600, color: conflictResolved ? T.okText : T.warnText }}>
                    {conflictResolved ? "لا توجد تعارضات مفتوحة بين الوكلاء" : "تعارض مفتوح بين وكيلين — منى عبدالرحمن"}
                  </div>
                  <div style={{ fontSize: 12, color: T.textSecondary }}>
                    {conflictResolved ? "تم تثبيت الملكية وحفظ السجل في سجل المراجعة" : "المالك: نادية منصور (A002) · رسالة جديدة على خط طارق السيد (A003)"}
                  </div>
                </div>
              </div>
              {!conflictResolved && (
                <div style={{ width: 186, height: 32, display: "flex", gap: 6 }}>
                  <div style={{ flex: 1, borderRadius: 7, background: T.accent, color: T.accentOn, fontSize: 12, fontWeight: 600, display: "grid", placeItems: "center" }}>
                    حل التعارض
                  </div>
                  <div style={{ padding: "0 10px", borderRadius: 7, background: T.card, border: `1px solid ${T.border}`, fontSize: 12, color: T.textSecondary, display: "grid", placeItems: "center" }}>
                    نقل
                  </div>
                </div>
              )}
            </div>

            {/* Sub-tabs */}
            <div style={{ display: "flex", gap: 8 }}>
              {["كل العملاء (124)", "العملاء المُسندون (96)", "عملاء قائمة الانتظار (18)"].map((tab, i) => (
                <span
                  key={tab}
                  style={{
                    padding: "5px 12px",
                    borderRadius: 8,
                    fontSize: 12.5,
                    background: i === 0 ? T.bgSelected : T.card,
                    border: `1px solid ${i === 0 ? T.accentLine : T.border}`,
                    color: i === 0 ? T.textPrimary : T.textSecondary,
                    fontWeight: i === 0 ? 600 : 400,
                  }}
                >
                  {tab}
                </span>
              ))}
            </div>

            {/* Clients Table */}
            <div style={{ background: T.card, border: `1px solid ${T.border}`, borderRadius: 14, overflow: "hidden" }}>
              <div style={{ display: "grid", gridTemplateColumns: "2fr 1.2fr 1.8fr 1fr 0.8fr", padding: "11px 16px", borderBottom: `1px solid ${T.border}`, fontSize: 12, color: T.textTertiary }}>
                <span>العميل</span>
                <span>الوكيل المسؤول</span>
                <span>قائمة الانتظار</span>
                <span>آخر رسالة</span>
                <span>المعاينات</span>
              </div>
              {DEMO_CLIENTS.map((c) => (
                <div key={c.id} style={{ display: "grid", gridTemplateColumns: "2fr 1.2fr 1.8fr 1fr 0.8fr", alignItems: "center", padding: "13px 16px", borderBottom: `1px solid ${T.border}` }}>
                  <div>
                    <div style={{ fontSize: 13.5, fontWeight: 600, color: T.textPrimary }}>{c.name}</div>
                    <bdi style={{ fontSize: 11.5, color: T.textTertiary, fontFamily: FONT_MONO }}>{c.phone}</bdi>
                  </div>
                  <span style={{ fontSize: 13, color: T.textSecondary }}>{c.ownerAgent}</span>
                  <span
                    style={{
                      fontSize: 12,
                      padding: "2px 8px",
                      borderRadius: 6,
                      width: "fit-content",
                      background: c.waitlistStatus === "fulfilled" ? T.okSoft : c.waitlistStatus === "active" ? T.accentSoft : "transparent",
                      color: c.waitlistStatus === "fulfilled" ? T.okText : c.waitlistStatus === "active" ? T.accent : T.textTertiary,
                    }}
                  >
                    {c.waitlistText}
                  </span>
                  <span style={{ fontSize: 12.5, color: T.textTertiary }}>{c.lastMessage}</span>
                  <bdi style={{ fontFamily: FONT_MONO, fontSize: 13, color: T.textPrimary }}>{c.viewings}</bdi>
                </div>
              ))}
            </div>
          </div>
        ) : (
          /* Client 360° Detail (#clients/101) */
          <div style={{ display: "flex", flexDirection: "column", gap: 16, opacity: uiProgress(frame, 330, 20) }}>
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
              <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
                <span style={{ fontSize: 13, color: T.accent }}>العملاء ←</span>
                <div style={{ width: 40, height: 40, borderRadius: "50%", background: T.bgElevated, border: `1px solid ${T.borderStrong}`, display: "grid", placeItems: "center", fontWeight: 600, color: T.textPrimary }}>
                  حف
                </div>
                <div>
                  <div style={{ fontSize: 18, fontWeight: 600, color: T.textPrimary }}>حسام فتحي</div>
                  <div style={{ fontSize: 12, color: T.textTertiary }}>
                    <bdi style={{ fontFamily: FONT_MONO }}>+20 100 000 0101</bdi> · الوكيل المسؤول: نادية منصور
                  </div>
                </div>
              </div>
              <div style={{ padding: "6px 14px", borderRadius: 8, background: T.accent, color: T.accentOn, fontSize: 12.5, fontWeight: 600 }}>
                حجز معاينة جديدة
              </div>
            </div>

            {/* 5-KPI Strip */}
            <div style={{ display: "grid", gridTemplateColumns: "repeat(5, 1fr)", gap: 10 }}>
              {[
                { k: "أول تواصل", v: "12 نوفمبر" },
                { k: "آخر رسالة", v: "منذ 18 د" },
                { k: "الرسائل (وارد/صادر)", v: "14 / 12" },
                { k: "المعاينات", v: "1 مكتملة" },
                { k: "استفسارات العقارات", v: "2 عقار" },
              ].map((m) => (
                <div key={m.k} style={{ background: T.card, border: `1px solid ${T.border}`, borderRadius: 12, padding: "11px 13px" }}>
                  <div style={{ fontSize: 11.5, color: T.textTertiary }}>{m.k}</div>
                  <div style={{ fontSize: 16, fontWeight: 600, color: T.textPrimary, marginTop: 4 }}>{m.v}</div>
                </div>
              ))}
            </div>

            {/* Waitlist + Unified History Grid */}
            <div style={{ display: "grid", gridTemplateColumns: "1fr 1.2fr", gap: 14 }}>
              <div style={{ background: T.card, border: `1px solid ${T.border}`, borderRadius: 14, padding: 16, display: "flex", flexDirection: "column", gap: 10 }}>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                  <span style={{ fontSize: 14.5, fontWeight: 600, color: T.textPrimary }}>قائمة الانتظار</span>
                  <span style={{ fontSize: 11.5, color: T.okText, background: T.okSoft, padding: "2px 8px", borderRadius: 6 }}>تم التطابق (1)</span>
                </div>
                <div style={{ fontSize: 12.5, color: T.textSecondary }}>
                  شقة للبيع · القاهرة الجديدة · الميزانية: 4.5M – 6M ج.م
                </div>
                <div style={{ padding: "10px 12px", borderRadius: 10, background: T.bgApp, border: `1px solid ${T.border}`, display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                  <div>
                    <div style={{ fontSize: 13, fontWeight: 600, color: T.textPrimary }}>شقة 3 غرف مشمسة — التجمع الخامس</div>
                    <bdi style={{ fontSize: 11.5, fontFamily: FONT_MONO, color: T.accent }}>AAA-000001</bdi>
                  </div>
                  <span style={{ fontSize: 12, color: T.accent }}>إرسال ↗</span>
                </div>
              </div>

              <div style={{ background: T.card, border: `1px solid ${T.border}`, borderRadius: 14, padding: 16, display: "flex", flexDirection: "column", gap: 10 }}>
                <div style={{ fontSize: 14.5, fontWeight: 600, color: T.textPrimary }}>سجل المعاينات والملاحظات</div>
                <div style={{ padding: "11px 13px", borderRadius: 10, background: feedbackSaved ? T.okSoft : T.warnSoft, border: `1px solid ${feedbackSaved ? T.okLine : T.warnLine}` }}>
                  <div style={{ fontSize: 13, fontWeight: 600, color: feedbackSaved ? T.okText : T.warnText }}>
                    {feedbackSaved ? "تم حفظ تقييم المعاينة ✓" : "بانتظار تسجيل ملاحظات المعاينة"}
                  </div>
                  <div style={{ fontSize: 12.5, color: T.textSecondary, marginTop: 4 }}>
                    {feedbackSaved
                      ? "العميل أُعجب بمساحة الريسبشن والإطلالة وطلب مراجعة خطة السداد."
                      : "معاينة AAA-000001 انتهت — يرجى توثيق نتيجة الزيارة."}
                  </div>
                </div>
              </div>
            </div>
          </div>
        )}
      </CrmShell>
    </Stage25D>
  );
};
