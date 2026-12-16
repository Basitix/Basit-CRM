import React from "react";
import { interpolate, useCurrentFrame } from "remotion";
import { Stage25D, CameraKeyframe } from "../camera/Stage25D";
import { CrmShell } from "../components/CrmShell";
import { CrmIcon } from "../components/Icons";
import { CrmToast } from "../components/Toast";
import { AnimatedCursor } from "../interactions/Cursor";
import { SpotlightButton } from "../interactions/SpotlightFrame";
import { KineticHeadline } from "../typography/KineticHeadline";
import { GlassCallout } from "../typography/GlassCallout";
import { DARK_THEME, FONT_ARABIC, FONT_MONO } from "../styles/tokens";
import { AI_PARSED_NEW_PROPERTY, DEMO_PROPERTIES } from "../data/mockData";
import { EASE_UI, envelope, uiProgress } from "../utils/easing";

/**
 * Scene 3: HQ Inventory (#workspace)
 * Duration: 780 frames (13.0s @ 60fps)
 * - 0..95: 2.5D Establishing Shot of HQ Inventory DataTable
 * - 95..345: Spotlight 1 — "إضافة بالذكاء الاصطناعي" (Add with AI) → Gemini Parser Drawer → New listing AAA-000006 added!
 * - 345..555: Spotlight 2 — "إسناد" (Assign to agent) → Batch modal → Assign campaign to نادية منصور
 * - 555..735: Spotlight 3 — Row "إعادة توجيه" (Forward) modal + Excel export highlight
 * - 735..780: Smooth release
 */
export const WorkspacePageScene: React.FC = () => {
  const frame = useCurrentFrame();
  const T = DARK_THEME;

  // Isolation envelopes (+70f extra breathing room on Gemini AI ad parser wow moment)
  const isoAI = envelope(frame, 98, 20, 392, 22);
  const isoAssign = envelope(frame, 438, 20, 605, 22);
  const isoForward = envelope(frame, 645, 20, 790, 22);
  const isolate = Math.max(isoAI, isoAssign, isoForward);

  // State progression
  const aiDrawerP = envelope(frame, 148, 22, 375, 20);
  const aiParsed = frame >= 218;
  const newPropCreated = frame >= 335;

  const assignModalP = envelope(frame, 492, 20, 590, 20);
  const assignConfirmed = frame >= 572;

  const forwardModalP = envelope(frame, 698, 20, 778, 20);
  const forwardSent = frame >= 752;

  const rows = newPropCreated ? [AI_PARSED_NEW_PROPERTY, ...DEMO_PROPERTIES.slice(0, 4)] : DEMO_PROPERTIES;

  const keyframes: CameraKeyframe[] = [
    { frame: 0, zoom: 1.12, focusX: 590, focusY: 255, rotateX: 1.8, rotateY: -1.5, yOffset: 112 },
    { frame: 60, zoom: 1.16, focusX: 590, focusY: 260, rotateX: 0.4, rotateY: -0.3, yOffset: 104 },
    { frame: 102, zoom: 1.24, focusX: 590, focusY: 345, rotateX: 0, rotateY: 0, yOffset: 22 },
    // Spotlight 1: Zoom 1.58x to "إضافة بالذكاء الاصطناعي" then hold AI Drawer generously (+70f)
    { frame: 132, zoom: 1.58, focusX: 320, focusY: 145, rotateX: 0, rotateY: 0, yOffset: 10 },
    { frame: 162, zoom: 1.28, focusX: 430, focusY: 390, rotateX: 0, rotateY: 0, yOffset: 14 },
    { frame: 380, zoom: 1.28, focusX: 430, focusY: 390, rotateX: 0, rotateY: 0, yOffset: 14 },
    // Spotlight 2: Glide to "إسناد" button then center Assign Modal over readable table
    { frame: 468, zoom: 1.56, focusX: 420, focusY: 155, rotateX: 0, rotateY: 0, yOffset: 10 },
    { frame: 508, zoom: 1.38, focusX: 585, focusY: 390, rotateX: 0, rotateY: 0, yOffset: 14 },
    { frame: 595, zoom: 1.38, focusX: 585, focusY: 390, rotateX: 0, rotateY: 0, yOffset: 14 },
    // Spotlight 3: Zoom to Row "إعادة توجيه" button + Forward Modal
    { frame: 675, zoom: 1.55, focusX: 280, focusY: 300, rotateX: 0, rotateY: 0, yOffset: 12 },
    { frame: 712, zoom: 1.38, focusX: 585, focusY: 385, rotateX: 0, rotateY: 0, yOffset: 14 },
    { frame: 785, zoom: 1.38, focusX: 585, focusY: 385, rotateX: 0, rotateY: 0, yOffset: 14 },
    // Release
    { frame: 835, zoom: 1.22, focusX: 590, focusY: 350, rotateX: 0.8, rotateY: 0.6, yOffset: 24 },
  ];

  const parseBarW = interpolate(frame, [182, 218], [0, 100], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: EASE_UI,
  });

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
              eyebrow="مخزون المقر الرئيسي"
              headline="مخزونك العقاري منظم في ثوانٍ."
              accentWord="منظم"
              subtitle="أضف العقارات بالذكاء الاصطناعي وأسند الحملات للوكلاء بضغطة واحدة."
            />
          </div>

          <GlassCallout
            frame={frame}
            enterFrame={136}
            exitFrame={386}
            tag="إضافة بالذكاء الاصطناعي · Gemini AI"
            title="حوّل أي إعلان نصي إلى بطاقة عقار"
            description="الصق النص ليستخرج السعر والمساحة والأقساط والموقع تلقائياً."
            position="bottom-right"
          />

          <GlassCallout
            frame={frame}
            enterFrame={474}
            exitFrame={602}
            tag="إسناد العقارات للوكلاء"
            title="وزّع الحملات وتابع نتائج كل دفعة"
            description="اختر الوكيل والمدة مع تنبيه تلقائي عند أي تداخل."
            position="bottom-left"
            accentColor="#F59E0B"
          />

          <GlassCallout
            frame={frame}
            enterFrame={675}
            exitFrame={786}
            tag="إعادة التوجيه والتصدير"
            title="شارك العقار وصوره مباشرة عبر واتساب"
            description="وجّه الإعلان المنسّق لأي عميل أو صدّر الجدول لإكسل."
            position="bottom-right"
            accentColor="#6ec2a1"
          />
        </>
      }
      focusLayer={
        <>
          {/* Spotlight 1 Button: "إضافة بالذكاء الاصطناعي" */}
          <SpotlightButton
            frame={frame}
            clickFrame={145}
            x={156}
            y={74}
            width={176}
            height={34}
            opacity={frame < 168 ? isoAI : 0}
          >
            <div
              style={{
                width: "100%",
                height: "100%",
                borderRadius: 8,
                background: T.accent,
                color: T.accentOn,
                display: "flex",
                alignItems: "center",
                justifyContent: "center",
                gap: 6,
                fontFamily: FONT_ARABIC,
                fontSize: 12.5,
                fontWeight: 600,
              }}
            >
              <CrmIcon name="sparkle" size={14} color={T.accentOn} />
              <span>إضافة بالذكاء الاصطناعي</span>
            </div>
          </SpotlightButton>

          {/* AI Parser Slide-Over Drawer (left edge in RTL, cleanly framed) */}
          {aiDrawerP > 0.02 && (
            <div
              dir="rtl"
              lang="ar"
              style={{
                position: "absolute",
                left: 24,
                top: 96,
                width: 520,
                borderRadius: 18,
                background: T.bgRaised,
                border: `1.5px solid ${T.accentLine}`,
                boxShadow: "0 20px 56px rgba(0,0,0,0.65)",
                padding: "22px 24px",
                fontFamily: FONT_ARABIC,
                display: "flex",
                flexDirection: "column",
                gap: 14,
                transform: `translate3d(${((1 - aiDrawerP) * -44).toFixed(1)}px, 0, 0)`,
                opacity: aiDrawerP,
                zIndex: 66,
              }}
            >
              <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", borderBottom: `1px solid ${T.border}`, paddingBottom: 12 }}>
                <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                  <CrmIcon name="sparkle" size={18} color={T.accent} />
                  <span style={{ fontSize: 16, fontWeight: 600, color: T.textPrimary }}>
                    إضافة عقار بالذكاء الاصطناعي
                  </span>
                </div>
                <span style={{ fontSize: 11.5, color: T.accent, background: T.accentSoft, padding: "2px 8px", borderRadius: 6, fontFamily: FONT_MONO }}>
                  Gemini AI
                </span>
              </div>

              <div>
                <div style={{ fontSize: 12, color: T.textTertiary, marginBottom: 6 }}>نص الإعلان الخام</div>
                <div
                  style={{
                    background: T.bgApp,
                    border: `1px solid ${T.border}`,
                    borderRadius: 10,
                    padding: "10px 12px",
                    fontSize: 13,
                    color: T.textSecondary,
                    lineHeight: 1.55,
                  }}
                >
                  للبيع شقة 210 متر بحري باللوتس الجنوبية التجمع الخامس، 3 غرف و3 حمام، السعر 5 مليون 850 ألف مقدم 15% والباقي على 6 سنوات.
                </div>
              </div>

              {!aiParsed ? (
                <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                  <div style={{ fontSize: 12.5, color: T.accent, fontWeight: 500 }}>
                    جاري تحليل الإعلان واستخراج البيانات...
                  </div>
                  <div style={{ height: 5, borderRadius: 99, background: T.border, overflow: "hidden" }}>
                    <div style={{ width: `${parseBarW}%`, height: "100%", background: T.accent }} />
                  </div>
                </div>
              ) : (
                <div
                  style={{
                    display: "flex",
                    flexDirection: "column",
                    gap: 10,
                    opacity: uiProgress(frame, 218, 16),
                  }}
                >
                  <div style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 12.5, color: T.okText, fontWeight: 600 }}>
                    <CrmIcon name="check" size={14} color={T.okText} />
                    <span>تم استخراج 8 حقول تلقائياً بدقة عالية</span>
                  </div>
                  <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8 }}>
                    {[
                      { k: "العنوان", v: "شقة 210 م² — اللوتس" },
                      { k: "السعر", v: "5,850,000 ج.م" },
                      { k: "سعر المتر (تلقائي)", v: "27,857 ج.م/م²" },
                      { k: "أنظمة السداد", v: "مقدم 15% · 6 سنوات" },
                      { k: "الموقع", v: "القاهرة ← القاهرة الجديدة" },
                      { k: "الغرف / الحمامات", v: "3 غرف · 3 حمام" },
                    ].map((f) => (
                      <div
                        key={f.k}
                        style={{
                          background: T.bgApp,
                          border: `1px solid ${T.border}`,
                          borderRadius: 8,
                          padding: "7px 10px",
                        }}
                      >
                        <div style={{ fontSize: 11, color: T.textTertiary }}>{f.k}</div>
                        <div style={{ fontSize: 12.5, fontWeight: 600, color: T.textPrimary, marginTop: 2 }}>{f.v}</div>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              <div style={{ marginTop: 10, display: "flex", justifyContent: "flex-end", gap: 8 }}>
                <div style={{ padding: "7px 14px", borderRadius: 8, border: `1px solid ${T.border}`, fontSize: 13, color: T.textSecondary }}>
                  حفظ كمسودة
                </div>
                <div
                  style={{
                    padding: "7px 18px",
                    borderRadius: 8,
                    background: newPropCreated ? T.ok : T.accent,
                    color: T.accentOn,
                    fontSize: 13,
                    fontWeight: 600,
                    transform: frame >= 331 && frame <= 341 ? "scale(0.96)" : "scale(1)",
                  }}
                >
                  {newPropCreated ? "تم إنشاء العقار ✓" : "إنشاء العقار"}
                </div>
              </div>
            </div>
          )}

          {/* Spotlight 2 Button: "إسناد" */}
          <SpotlightButton
            frame={frame}
            clickFrame={490}
            x={342}
            y={74}
            width={82}
            height={34}
            opacity={frame < 505 ? isoAssign : 0}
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
                justifyContent: "center",
                gap: 6,
                fontFamily: FONT_ARABIC,
                fontSize: 12.5,
                fontWeight: 600,
                color: T.textPrimary,
              }}
            >
              <CrmIcon name="agents" size={14} color={T.accent} />
              <span>إسناد</span>
            </div>
          </SpotlightButton>

          {/* Assign Batch Modal */}
          {assignModalP > 0.02 && (
            <div
              dir="rtl"
              lang="ar"
              style={{
                position: "absolute",
                left: 340,
                top: 210,
                width: 480,
                borderRadius: 18,
                background: T.bgRaised,
                border: `1px solid ${T.borderStrong}`,
                boxShadow: T.shadowPopover,
                padding: "20px 22px",
                fontFamily: FONT_ARABIC,
                display: "flex",
                flexDirection: "column",
                gap: 14,
                opacity: assignModalP,
                transform: `scale(${(0.95 + assignModalP * 0.05).toFixed(3)})`,
                zIndex: 66,
              }}
            >
              <div style={{ fontSize: 16, fontWeight: 600, color: T.textPrimary }}>إسناد عقارات إلى وكيل</div>
              <div style={{ fontSize: 12.5, color: T.textSecondary, background: T.bgApp, padding: "8px 12px", borderRadius: 8, border: `1px solid ${T.border}` }}>
                العقارات المختارة: <bdi style={{ fontFamily: FONT_MONO, color: T.accent }}>AAA-000006, AAA-000001</bdi>
              </div>
              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 10 }}>
                <div>
                  <div style={{ fontSize: 12, color: T.textTertiary, marginBottom: 4 }}>الوكيل المستلم</div>
                  <div style={{ padding: "8px 10px", borderRadius: 8, background: T.bgSelected, border: `1px solid ${T.accentLine}`, fontSize: 13, color: T.textPrimary, fontWeight: 500 }}>
                    نادية منصور (A002)
                  </div>
                </div>
                <div>
                  <div style={{ fontSize: 12, color: T.textTertiary, marginBottom: 4 }}>مدة الحملة</div>
                  <div style={{ padding: "8px 10px", borderRadius: 8, background: T.bgApp, border: `1px solid ${T.border}`, fontSize: 13, color: T.textPrimary }}>
                    أسبوع (7 أيام)
                  </div>
                </div>
              </div>
              <div>
                <div style={{ fontSize: 12, color: T.textTertiary, marginBottom: 4 }}>اسم الدفعة / الحملة</div>
                <div style={{ padding: "8px 10px", borderRadius: 8, background: T.bgApp, border: `1px solid ${T.border}`, fontSize: 13, color: T.textPrimary }}>
                  حملة التجمع الخامس — ديسمبر
                </div>
              </div>
              <div style={{ display: "flex", justifyContent: "flex-end", gap: 8, marginTop: 4 }}>
                <div style={{ padding: "7px 14px", borderRadius: 8, border: `1px solid ${T.border}`, fontSize: 13, color: T.textSecondary }}>
                  إلغاء
                </div>
                <div
                  style={{
                    padding: "7px 20px",
                    borderRadius: 8,
                    background: assignConfirmed ? T.ok : T.accent,
                    color: T.accentOn,
                    fontSize: 13,
                    fontWeight: 600,
                    transform: frame >= 568 && frame <= 578 ? "scale(0.96)" : "scale(1)",
                  }}
                >
                  {assignConfirmed ? "تم الإسناد ✓" : "تأكيد الإسناد"}
                </div>
              </div>
            </div>
          )}

          {/* Spotlight 3 Button: Row "إعادة توجيه" */}
          <SpotlightButton
            frame={frame}
            clickFrame={695}
            x={36}
            y={254}
            width={92}
            height={30}
            opacity={frame < 708 ? isoForward : 0}
          >
            <div
              style={{
                width: "100%",
                height: "100%",
                borderRadius: 7,
                background: T.bgRaised,
                border: `1px solid ${T.accent}`,
                display: "flex",
                alignItems: "center",
                justifyContent: "center",
                gap: 5,
                fontFamily: FONT_ARABIC,
                fontSize: 12,
                fontWeight: 600,
                color: T.accent,
              }}
            >
              <CrmIcon name="share" size={13} color={T.accent} flipRtl />
              <span>إعادة توجيه</span>
            </div>
          </SpotlightButton>

          {/* Forward to WhatsApp Client Modal */}
          {forwardModalP > 0.02 && (
            <div
              dir="rtl"
              lang="ar"
              style={{
                position: "absolute",
                left: 340,
                top: 215,
                width: 470,
                borderRadius: 18,
                background: T.bgRaised,
                border: `1px solid ${T.borderStrong}`,
                boxShadow: T.shadowPopover,
                padding: "20px 22px",
                fontFamily: FONT_ARABIC,
                display: "flex",
                flexDirection: "column",
                gap: 12,
                opacity: forwardModalP,
                transform: `scale(${(0.95 + forwardModalP * 0.05).toFixed(3)})`,
                zIndex: 66,
              }}
            >
              <div style={{ fontSize: 16, fontWeight: 600, color: T.textPrimary }}>إعادة توجيه العقار عبر واتساب</div>
              <div style={{ padding: 10, borderRadius: 10, background: T.bgApp, border: `1px solid ${T.border}`, fontSize: 12.5, color: T.textSecondary, lineHeight: 1.5 }}>
                {AI_PARSED_NEW_PROPERTY.adSnippet}
              </div>
              <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", padding: "10px 12px", borderRadius: 10, background: forwardSent ? T.okSoft : T.bgSelected, border: `1px solid ${forwardSent ? T.okLine : T.accentLine}` }}>
                <div>
                  <div style={{ fontSize: 13.5, fontWeight: 600, color: T.textPrimary }}>حسام فتحي</div>
                  <bdi style={{ fontSize: 12, color: T.textTertiary, fontFamily: FONT_MONO }}>+20 100 000 0101</bdi>
                </div>
                <div style={{ padding: "5px 14px", borderRadius: 8, background: forwardSent ? T.ok : T.accent, color: T.accentOn, fontSize: 12.5, fontWeight: 600 }}>
                  {forwardSent ? "تم الإرسال ✓" : "إرسال الآن"}
                </div>
              </div>
            </div>
          )}

          <CrmToast frame={frame} enterFrame={337} exitFrame={412} message="تم إضافة العقار AAA-000006 ونشره في مخزون المقر" />
          <CrmToast frame={frame} enterFrame={574} exitFrame={635} message="تم إسناد حملة التجمع الخامس إلى نادية منصور" tone="accent" />
          <CrmToast frame={frame} enterFrame={754} exitFrame={815} message="تم تجهيز الإعلان مع الصور في محادثة العميل" />

          <AnimatedCursor
            frame={frame}
            enterFrame={110}
            exitFrame={790}
            waypoints={[
              { frame: 112, x: 420, y: 170 },
              { frame: 145, x: 244, y: 91, click: true },
              { frame: 333, x: 105, y: 582, click: true },
              { frame: 452, x: 440, y: 150 },
              { frame: 490, x: 383, y: 91, click: true },
              { frame: 570, x: 405, y: 455, click: true },
              { frame: 660, x: 200, y: 268 },
              { frame: 695, x: 82, y: 268, click: true },
              { frame: 750, x: 410, y: 368, click: true },
              { frame: 785, x: 410, y: 368 },
            ]}
          />
        </>
      }
    >
      <CrmShell activeRoute="workspace" coreBrainActive={frame >= 180 && frame <= 220} coreBrainPulse={(frame % 24) / 24}>
        <div style={{ display: "flex", flexDirection: "column", gap: 14, height: "100%" }}>
          {/* Page Header & Action Buttons */}
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
            <div>
              <div style={{ fontSize: 20, fontWeight: 600, color: T.textPrimary }}>مخزون المقر</div>
              <div style={{ fontSize: 12.5, color: T.textTertiary }}>
                {rows.length} عقارات معروضة · إدارة مركزية للأسعار والظهور والصلاحيات
              </div>
            </div>
            {/* Action bar on LEFT (end in RTL): New Property (x=24..148), Add with AI (x=156..332), Assign (x=342..424), Custom Fields */}
            <div style={{ display: "flex", alignItems: "center", gap: 8, flexDirection: "row-reverse" }}>
              <div style={{ height: 34, width: 124, borderRadius: 8, border: `1px solid ${T.border}`, background: T.card, display: "flex", alignItems: "center", justifyContent: "center", gap: 6, fontSize: 12.5, color: T.textPrimary, fontWeight: 500 }}>
                <CrmIcon name="plus" size={14} color={T.textSecondary} />
                <span>عقار جديد</span>
              </div>
              <div style={{ height: 34, width: 176, borderRadius: 8, background: T.accent, color: T.accentOn, display: "flex", alignItems: "center", justifyContent: "center", gap: 6, fontSize: 12.5, fontWeight: 600 }}>
                <CrmIcon name="sparkle" size={14} color={T.accentOn} />
                <span>إضافة بالذكاء الاصطناعي</span>
              </div>
              <div style={{ height: 34, width: 82, borderRadius: 8, border: `1px solid ${T.border}`, background: T.card, display: "flex", alignItems: "center", justifyContent: "center", gap: 6, fontSize: 12.5, color: T.textPrimary }}>
                <CrmIcon name="agents" size={14} color={T.textSecondary} />
                <span>إسناد</span>
              </div>
              <div style={{ height: 34, padding: "0 12px", borderRadius: 8, border: `1px solid ${T.border}`, background: T.card, display: "flex", alignItems: "center", gap: 6, fontSize: 12.5, color: T.textSecondary }}>
                <CrmIcon name="sliders" size={14} color={T.textTertiary} />
                <span>الحقول المخصصة</span>
              </div>
            </div>
          </div>

          {/* Filter Strip */}
          <div style={{ display: "flex", alignItems: "center", gap: 8, padding: "10px 14px", borderRadius: 12, background: T.card, border: `1px solid ${T.border}` }}>
            {["المدينة: القاهرة والجيزة", "النوع: الكل", "المعاملة: بيع وإيجار", "الحالة: متاح"].map((f) => (
              <span key={f} style={{ fontSize: 12, padding: "4px 10px", borderRadius: 7, background: T.bgApp, border: `1px solid ${T.border}`, color: T.textSecondary }}>
                {f}
              </span>
            ))}
            <span style={{ fontSize: 12, padding: "4px 10px", borderRadius: 7, background: T.accentSoft, border: `1px solid ${T.accentLine}`, color: T.accent, display: "inline-flex", alignItems: "center", gap: 5 }}>
              <CrmIcon name="filter" size={12} color={T.accent} />
              المزيد من الفلاتر
            </span>
          </div>

          {/* HQ Properties DataTable */}
          <div style={{ flex: 1, background: T.card, border: `1px solid ${T.border}`, borderRadius: 14, overflow: "hidden", display: "flex", flexDirection: "column" }}>
            <div
              style={{
                display: "grid",
                gridTemplateColumns: "1.1fr 2.5fr 1.2fr 0.8fr 1fr 0.9fr 1.1fr",
                padding: "11px 16px",
                borderBottom: `1px solid ${T.border}`,
                fontSize: 12,
                color: T.textTertiary,
                fontWeight: 500,
              }}
            >
              <span>الكود</span>
              <span>العقار والموقع</span>
              <span>السعر</span>
              <span>المساحة</span>
              <span>المخزن</span>
              <span>الحالة</span>
              <span>إجراءات</span>
            </div>
            <div style={{ flex: 1 }}>
              {rows.map((p, idx) => {
                const strip = p.status === "published" ? T.statusPublishedStrip : T.statusDraftStrip;
                const isNew = p.code === "AAA-000006";
                return (
                  <div
                    key={p.code}
                    style={{
                      display: "grid",
                      gridTemplateColumns: "1.1fr 2.5fr 1.2fr 0.8fr 1fr 0.9fr 1.1fr",
                      alignItems: "center",
                      padding: "13px 16px",
                      borderBottom: `1px solid ${T.border}`,
                      borderInlineStart: `3px solid ${strip}`,
                      background: isNew ? "rgba(123,126,255,0.06)" : "transparent",
                    }}
                  >
                    <bdi style={{ fontFamily: FONT_MONO, fontSize: 12.5, color: T.accent, fontWeight: 500 }}>{p.code}</bdi>
                    <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
                      <div style={{ width: 34, height: 34, borderRadius: 7, background: p.accentThumb, flexShrink: 0, border: `1px solid ${T.border}` }} />
                      <div>
                        <div style={{ fontSize: 13.5, fontWeight: 600, color: T.textPrimary }}>{p.title}</div>
                        <div style={{ fontSize: 11.5, color: T.textTertiary }}>{p.address}</div>
                      </div>
                    </div>
                    <div>
                      <div style={{ fontSize: 13, fontWeight: 600, color: T.textPrimary }}>{p.priceLabel}</div>
                      <div style={{ fontSize: 11, color: T.textTertiary }}>{p.pricePerMeter}</div>
                    </div>
                    <span style={{ fontSize: 13, color: T.textSecondary }}>{p.area}</span>
                    <span style={{ display: "inline-flex", alignItems: "center", gap: 6, fontSize: 12, color: T.textSecondary }}>
                      <span style={{ width: 7, height: 7, borderRadius: "50%", background: p.inventoryColor }} />
                      {p.inventoryName}
                    </span>
                    <span
                      style={{
                        display: "inline-flex",
                        width: "fit-content",
                        padding: "2px 8px",
                        borderRadius: 6,
                        fontSize: 11.5,
                        background: p.status === "published" ? T.okSoft : T.warnSoft,
                        border: `1px solid ${p.status === "published" ? T.okLine : T.warnLine}`,
                        color: p.status === "published" ? T.okText : T.warnText,
                      }}
                    >
                      {p.statusLabel}
                    </span>
                    <div style={{ display: "flex", justifyContent: "flex-end" }}>
                      <div
                        style={{
                          padding: "4px 10px",
                          borderRadius: 7,
                          border: `1px solid ${T.border}`,
                          background: T.bgApp,
                          fontSize: 12,
                          color: idx === 0 ? T.accent : T.textSecondary,
                          display: "inline-flex",
                          alignItems: "center",
                          gap: 5,
                        }}
                      >
                        <CrmIcon name="share" size={12} color={idx === 0 ? T.accent : T.textTertiary} flipRtl />
                        <span>إعادة توجيه</span>
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>

            {/* Table Footer with Excel Export (offset cleanly from CoreChat FAB) */}
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", padding: "10px 16px", borderTop: `1px solid ${T.border}`, background: T.bgApp }}>
              <span style={{ fontSize: 12, color: T.textTertiary }}>صفحة 1 من 2 · إجمالي 48 عقار</span>
              <div style={{ marginInlineEnd: 56, display: "inline-flex", alignItems: "center", gap: 6, padding: "5px 12px", borderRadius: 8, border: `1px solid ${T.border}`, background: T.card, fontSize: 12.5, color: T.textPrimary }}>
                <CrmIcon name="download" size={13} color={T.okText} />
                <span>تنزيل كملف إكسل (.xlsx)</span>
              </div>
            </div>
          </div>
        </div>
      </CrmShell>
    </Stage25D>
  );
};
