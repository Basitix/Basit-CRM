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
import { envelope, uiProgress } from "../utils/easing";

/**
 * Scene 5: WhatsApp Inbox & AI Auto-Replies (#whatsapp & #whatsapp/ai)
 * Duration: 760 frames (12.67s @ 60fps)
 * - 0..95: 2.5D Establishing Shot of full-width split-pane WhatsApp + inline AI Decision Card
 * - 95..290: Spotlight 1 — Approve AI Suggested Reply ("موافقة") → sends AI-badged bubble seamlessly
 * - 290..510: Spotlight 2 — Quick Waitlist popover + Schedule Viewing ("حجز معاينة") → docks countdown bubble
 * - 510..715: Spotlight 3 — Switch to AI Tab (#whatsapp/ai) → Toggle "رد تلقائي" / "بالموافقة فقط"
 * - 715..760: Release
 */
export const WhatsAppPageScene: React.FC = () => {
  const frame = useCurrentFrame();
  const T = DARK_THEME;

  // +70f extra breathing room on WhatsApp AI Approve wow moment
  const iso1 = envelope(frame, 102, 20, 335, 22);
  const iso2 = envelope(frame, 400, 20, 568, 22);
  const iso3 = envelope(frame, 628, 20, 770, 22);
  const isolate = Math.max(iso1, iso2, iso3);

  const aiApproved = frame >= 208;
  const waitlistPopoverP = envelope(frame, 462, 18, 560, 18);
  const waitlistSaved = frame >= 525;
  const isAiTab = frame >= 600;
  const aiMode = frame >= 678 ? "auto" : "approval";

  const keyframes: CameraKeyframe[] = [
    { frame: 0, zoom: 1.12, focusX: 590, focusY: 265, rotateX: 1.8, rotateY: -1.4, yOffset: 112 },
    { frame: 60, zoom: 1.16, focusX: 590, focusY: 270, rotateX: 0.4, rotateY: -0.3, yOffset: 104 },
    { frame: 102, zoom: 1.24, focusX: 590, focusY: 375, rotateX: 0, rotateY: 0, yOffset: 22 },
    // Zoom 1.44x to AI Decision Card & "موافقة" button (+70f extra hold!)
    { frame: 142, zoom: 1.44, focusX: 430, focusY: 610, rotateX: 0, rotateY: 0, yOffset: 10 },
    { frame: 328, zoom: 1.44, focusX: 430, focusY: 610, rotateX: 0, rotateY: 0, yOffset: 10 },
    // Glide up to Chat Thread Header ("قائمة الانتظار" & "حجز معاينة") keeping thread bubbles visible
    { frame: 438, zoom: 1.52, focusX: 310, focusY: 265, rotateX: 0, rotateY: 0, yOffset: 12 },
    { frame: 562, zoom: 1.52, focusX: 310, focusY: 265, rotateX: 0, rotateY: 0, yOffset: 12 },
    // Switch to AI Tab & zoom 1.48x to Auto/Approval radio selector
    { frame: 600, zoom: 1.2, focusX: 600, focusY: 340, rotateX: 0, rotateY: 0, yOffset: 22 },
    { frame: 655, zoom: 1.48, focusX: 730, focusY: 340, rotateX: 0, rotateY: 0, yOffset: 12 },
    { frame: 765, zoom: 1.48, focusX: 730, focusY: 340, rotateX: 0, rotateY: 0, yOffset: 12 },
    // Release
    { frame: 815, zoom: 1.22, focusX: 590, focusY: 375, rotateX: 0.8, rotateY: 0.6, yOffset: 24 },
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
              eyebrow="واتساب والذكاء الاصطناعي"
              headline="ردود أسرع، ومبيعات لا تتوقف."
              accentWord="أسرع،"
              subtitle="محادثات فريقك في شاشة واحدة مع ترشيح ذكي للعقارات."
            />
          </div>

          <GlassCallout
            frame={frame}
            enterFrame={136}
            exitFrame={332}
            tag="بطاقة قرار الذكاء الاصطناعي"
            title="موافقة بضغطة واحدة على الرد المقترح"
            description="يطابق طلب العميل بأقرب عقار ويصيغ رداً جاهزاً للإرسال."
            position="top-right"
          />

          <GlassCallout
            frame={frame}
            enterFrame={442}
            exitFrame={564}
            tag="قائمة الانتظار والمعاينات"
            title="سجّل ميزانية العميل واحجز المعاينة فوراً"
            description="احفظ معايير الباحث وجدول الزيارة دون مغادرة المحادثة."
            position="bottom-right"
            accentColor="#6ec2a1"
          />

          <GlassCallout
            frame={frame}
            enterFrame={648}
            exitFrame={768}
            tag="تحكّم كامل بالذكاء الاصطناعي"
            title="رد تلقائي كامل أو بموافقة الوكيل"
            description="اختر بين الأتمتة الكاملة أو المراجعة لكل وكيل على حدة."
            position="bottom-left"
          />
        </>
      }
      focusLayer={
        <>
          {/* Spotlight 1: Unblurred AI Decision Card + Approve Button */}
          {!isAiTab && iso1 > 0.03 && !aiApproved && (
            <div
              dir="rtl"
              lang="ar"
              style={{
                position: "absolute",
                left: 34,
                top: 562,
                width: 786,
                borderRadius: 14,
                background: T.bgRaised,
                border: `1.5px solid ${T.accent}`,
                boxShadow: "0 18px 48px rgba(0,0,0,0.62)",
                padding: "14px 16px",
                fontFamily: FONT_ARABIC,
                opacity: iso1,
                display: "flex",
                flexDirection: "column",
                gap: 10,
                zIndex: 64,
              }}
            >
              <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
                <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                  <span style={{ fontSize: 11.5, fontWeight: 600, padding: "2px 8px", borderRadius: 6, background: T.accentSoft, color: T.accent, border: `1px solid ${T.accentLine}` }}>
                    طلب عقار · تطابق 96%
                  </span>
                  <span style={{ fontSize: 12, color: T.textTertiary }}>
                    عقار مطابق: <bdi style={{ fontFamily: FONT_MONO, color: T.textPrimary }}>AAA-000001</bdi>
                  </span>
                </div>
                <span style={{ fontSize: 11.5, color: T.okText }}>جاهز للإرسال</span>
              </div>
              <div style={{ padding: "10px 12px", borderRadius: 10, background: T.bgApp, border: `1px solid ${T.border}`, fontSize: 13.5, color: T.textPrimary, lineHeight: 1.55 }}>
                أهلاً أستاذ حسام، شقة التجمع الخامس (185 م² — 3 غرف) متاحة حالياً بسعر 5,200,000 ج.م بمقدم 15% وتقسيط 7 سنوات. هل يناسبك معاينة غداً الساعة 4 عصراً؟
              </div>
              <div style={{ display: "flex", justifyContent: "flex-end", gap: 8 }}>
                <div style={{ padding: "6px 14px", borderRadius: 8, border: `1px solid ${T.border}`, fontSize: 12.5, color: T.textSecondary }}>
                  تجاهل
                </div>
                <div
                  style={{
                    padding: "6px 18px",
                    borderRadius: 8,
                    background: T.accent,
                    color: T.accentOn,
                    fontSize: 13,
                    fontWeight: 600,
                    display: "inline-flex",
                    alignItems: "center",
                    gap: 6,
                    transform: frame >= 201 && frame <= 211 ? "scale(0.96)" : "scale(1)",
                    boxShadow: "0 0 0 2px rgba(123,126,255,0.45)",
                  }}
                >
                  <CrmIcon name="check" size={14} color={T.accentOn} strokeWidth={2.2} />
                  <span>موافقة وإرسال</span>
                </div>
              </div>
            </div>
          )}

          {/* Newly Sent AI Message Bubble crisp highlight after approval */}
          {!isAiTab && aiApproved && iso1 > 0.03 && (
            <div
              dir="rtl"
              lang="ar"
              style={{
                position: "absolute",
                left: 52,
                top: 605,
                width: 560,
                borderRadius: 14,
                background: T.sentBubble,
                border: `1px solid ${T.sentBubbleBorder}`,
                borderInlineEnd: `3px solid ${T.accent}`,
                padding: "12px 16px",
                fontFamily: FONT_ARABIC,
                opacity: Math.min(iso1, uiProgress(frame, 210, 18)),
                transform: `translate3d(0, ${((1 - uiProgress(frame, 210, 18)) * 14).toFixed(1)}px, 0)`,
                boxShadow: T.shadowPopover,
                zIndex: 64,
              }}
            >
              <div style={{ fontSize: 13.5, color: T.textPrimary, lineHeight: 1.55 }}>
                أهلاً أستاذ حسام، شقة التجمع الخامس (185 م² — 3 غرف) متاحة حالياً بسعر 5,200,000 ج.م بمقدم 15% وتقسيط 7 سنوات. هل يناسبك معاينة غداً الساعة 4 عصراً؟
              </div>
              <div style={{ display: "flex", alignItems: "center", justifyContent: "flex-end", gap: 8, marginTop: 6 }}>
                <span style={{ fontSize: 10.5, fontWeight: 600, padding: "1px 6px", borderRadius: 5, background: T.accent, color: T.accentOn }}>
                  AI
                </span>
                <span style={{ fontSize: 11, color: T.textTertiary, fontFamily: FONT_MONO }}>10:44 ص ✓✓</span>
              </div>
            </div>
          )}

          {/* Spotlight 2: Quick Waitlist + Schedule Viewing Buttons & Popover */}
          {!isAiTab && (
            <SpotlightButton
              frame={frame}
              clickFrame={460}
              x={44}
              y={136}
              width={244}
              height={34}
              opacity={iso2}
            >
              <div style={{ width: "100%", height: "100%", display: "flex", gap: 8 }}>
                <div style={{ flex: 1, borderRadius: 8, background: T.bgRaised, border: `1px solid ${T.accent}`, display: "flex", alignItems: "center", justifyContent: "center", gap: 5, fontSize: 12, fontWeight: 600, color: T.textPrimary, fontFamily: FONT_ARABIC }}>
                  <CrmIcon name="waitlist" size={13} color={T.accent} />
                  <span>قائمة الانتظار</span>
                </div>
                <div style={{ flex: 1, borderRadius: 8, background: T.bgRaised, border: `1px solid ${T.borderStrong}`, display: "flex", alignItems: "center", justifyContent: "center", gap: 5, fontSize: 12, fontWeight: 600, color: T.okText, fontFamily: FONT_ARABIC }}>
                  <CrmIcon name="calendar" size={13} color={T.okText} />
                  <span>حجز معاينة</span>
                </div>
              </div>
            </SpotlightButton>
          )}

          {waitlistPopoverP > 0.02 && (
            <div
              dir="rtl"
              lang="ar"
              style={{
                position: "absolute",
                left: 44,
                top: 178,
                width: 340,
                borderRadius: 14,
                background: T.bgRaised,
                border: `1px solid ${T.borderStrong}`,
                boxShadow: T.shadowPopover,
                padding: 16,
                fontFamily: FONT_ARABIC,
                opacity: waitlistPopoverP,
                transform: `translate3d(0, ${((1 - waitlistPopoverP) * 10).toFixed(1)}px, 0)`,
                display: "flex",
                flexDirection: "column",
                gap: 10,
                zIndex: 66,
              }}
            >
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                <span style={{ fontSize: 13.5, fontWeight: 600, color: T.textPrimary }}>قائمة الانتظار السريعة</span>
                <span style={{ fontSize: 11.5, color: waitlistSaved ? T.okText : T.accent }}>
                  {waitlistSaved ? "تم الحفظ تلقائياً ✓" : "جارٍ الحفظ..."}
                </span>
              </div>
              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8 }}>
                <div style={{ padding: "6px 9px", borderRadius: 8, background: T.bgApp, border: `1px solid ${T.border}` }}>
                  <div style={{ fontSize: 10.5, color: T.textTertiary }}>الحد الأدنى (ج.م)</div>
                  <bdi style={{ fontSize: 12.5, fontFamily: FONT_MONO, color: T.textPrimary }}>4,500,000</bdi>
                </div>
                <div style={{ padding: "6px 9px", borderRadius: 8, background: T.bgApp, border: `1px solid ${T.border}` }}>
                  <div style={{ fontSize: 10.5, color: T.textTertiary }}>الحد الأقصى (ج.م)</div>
                  <bdi style={{ fontSize: 12.5, fontFamily: FONT_MONO, color: T.textPrimary }}>6,000,000</bdi>
                </div>
              </div>
              <div style={{ padding: "7px 10px", borderRadius: 8, background: T.bgApp, border: `1px solid ${T.border}`, fontSize: 12.5, color: T.textPrimary }}>
                المحافظة والمنطقة: القاهرة ← القاهرة الجديدة
              </div>
            </div>
          )}

          {/* Spotlight 3: AI Response Mode Selector Card on AI Tab */}
          {isAiTab && iso3 > 0.03 && (
            <div
              dir="rtl"
              lang="ar"
              style={{
                position: "absolute",
                left: 420,
                top: 256,
                width: 680,
                borderRadius: 14,
                background: T.bgRaised,
                border: `1.5px solid ${T.accent}`,
                boxShadow: T.shadowPopover,
                padding: "18px 20px",
                fontFamily: FONT_ARABIC,
                opacity: iso3,
                display: "flex",
                flexDirection: "column",
                gap: 12,
                zIndex: 66,
              }}
            >
              <div style={{ fontSize: 15, fontWeight: 600, color: T.textPrimary }}>وضع الردود الذكية (Gemini AI)</div>
              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12 }}>
                <div
                  style={{
                    padding: "12px 14px",
                    borderRadius: 10,
                    background: aiMode === "approval" ? T.bgSelected : T.bgApp,
                    border: `1px solid ${aiMode === "approval" ? T.accent : T.border}`,
                  }}
                >
                  <div style={{ fontSize: 13.5, fontWeight: 600, color: T.textPrimary }}>بالموافقة فقط</div>
                  <div style={{ fontSize: 12, color: T.textTertiary, marginTop: 3 }}>يُجهّز الرد وينتظر موافقة الوكيل قبل الإرسال</div>
                </div>
                <div
                  style={{
                    padding: "12px 14px",
                    borderRadius: 10,
                    background: aiMode === "auto" ? T.bgSelected : T.bgApp,
                    border: `1.5px solid ${aiMode === "auto" ? T.accent : T.border}`,
                    transform: frame >= 671 && frame <= 681 ? "scale(0.96)" : "scale(1)",
                  }}
                >
                  <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
                    <span style={{ fontSize: 13.5, fontWeight: 600, color: aiMode === "auto" ? T.accent : T.textPrimary }}>
                      رد تلقائي فوري
                    </span>
                    {aiMode === "auto" && <CrmIcon name="check" size={15} color={T.accent} strokeWidth={2.2} />}
                  </div>
                  <div style={{ fontSize: 12, color: T.textTertiary, marginTop: 3 }}>يرد فوراً على استفسارات العملاء 24/7 بدقة عالية</div>
                </div>
              </div>
            </div>
          )}

          <CrmToast frame={frame} enterFrame={234} exitFrame={328} message="تم إرسال الرد الذكي إلى حسام فتحي" />
          <CrmToast frame={frame} enterFrame={710} exitFrame={776} message="تم تفعيل وضع الرد التلقائي للفريق" tone="accent" />

          <AnimatedCursor
            frame={frame}
            enterFrame={115}
            exitFrame={760}
            waypoints={[
              { frame: 118, x: 480, y: 580 },
              { frame: 205, x: 96, y: 706, click: true },
              { frame: 420, x: 260, y: 240 },
              { frame: 460, x: 222, y: 153, click: true },
              { frame: 595, x: 990, y: 88, click: true },
              { frame: 675, x: 585, y: 332, click: true },
              { frame: 755, x: 585, y: 332 },
            ]}
          />
        </>
      }
    >
      <CrmShell
        activeRoute="whatsapp"
        showViewingBubble={frame >= 530}
        viewingBubbleText="معاينة حسام فتحي · غداً 4:00 م"
      >
        <div style={{ display: "flex", flexDirection: "column", gap: 10, height: "100%" }}>
          {/* Sub-tabs: Conversations | AI */}
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", borderBottom: `1px solid ${T.border}`, paddingBottom: 8 }}>
            <div style={{ display: "flex", gap: 8 }}>
              <div
                style={{
                  padding: "6px 14px",
                  borderRadius: 8,
                  background: !isAiTab ? T.bgSelected : "transparent",
                  border: `1px solid ${!isAiTab ? T.accentLine : "transparent"}`,
                  color: !isAiTab ? T.textPrimary : T.textTertiary,
                  fontSize: 13.5,
                  fontWeight: 600,
                }}
              >
                المحادثات
              </div>
              <div
                style={{
                  padding: "6px 14px",
                  borderRadius: 8,
                  background: isAiTab ? T.bgSelected : "transparent",
                  border: `1px solid ${isAiTab ? T.accentLine : "transparent"}`,
                  color: isAiTab ? T.accent : T.textTertiary,
                  fontSize: 13.5,
                  fontWeight: 600,
                  display: "inline-flex",
                  alignItems: "center",
                  gap: 6,
                }}
              >
                <CrmIcon name="sparkle" size={14} color={isAiTab ? T.accent : T.textTertiary} />
                <span>الذكاء الاصطناعي</span>
              </div>
            </div>
            <div style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 12.5 }}>
              <span style={{ padding: "4px 10px", borderRadius: 8, background: T.card, border: `1px solid ${T.border}`, color: T.textPrimary }}>
                صندوق: كل الوكلاء (3 غير مقروءة)
              </span>
            </div>
          </div>

          {!isAiTab ? (
            /* Split-Pane WhatsApp Workspace */
            <div style={{ flex: 1, minHeight: 0, display: "grid", gridTemplateColumns: "320px 1fr", gap: 12 }}>
              {/* Conversations List (Right pane in RTL) */}
              <div style={{ background: T.card, border: `1px solid ${T.border}`, borderRadius: 14, overflow: "hidden", display: "flex", flexDirection: "column" }}>
                {[
                  { name: "حسام فتحي", time: "10:42 ص", preview: "هل شقة التجمع الخامس متاحة للمعاينة؟", unread: aiApproved ? 0 : 1, ai: true, active: true },
                  { name: "منى عبدالرحمن", time: "09:15 ص", preview: "يرجى إخباري فور توفر فيلا في الشيخ زايد", unread: 0, ai: false, active: false },
                  { name: "يوسف نبيل", time: "أمس", preview: "شكراً، تم استلام تفاصيل الدوبلكس", unread: 2, ai: true, active: false },
                ].map((c) => (
                  <div
                    key={c.name}
                    style={{
                      padding: "13px 14px",
                      borderBottom: `1px solid ${T.border}`,
                      background: c.active ? T.bgSelected : "transparent",
                      display: "flex",
                      gap: 10,
                    }}
                  >
                    <div style={{ width: 34, height: 34, borderRadius: "50%", background: T.bgElevated, border: `1px solid ${T.borderStrong}`, display: "grid", placeItems: "center", fontSize: 12, fontWeight: 600, color: T.textPrimary, flexShrink: 0 }}>
                      {c.name.slice(0, 2)}
                    </div>
                    <div style={{ flex: 1, minWidth: 0 }}>
                      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                        <span style={{ fontSize: 13.5, fontWeight: 600, color: T.textPrimary }}>{c.name}</span>
                        <span style={{ fontSize: 11, color: T.textTertiary }}>{c.time}</span>
                      </div>
                      <div style={{ fontSize: 12, color: T.textTertiary, marginTop: 3, whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>
                        {c.preview}
                      </div>
                      <div style={{ display: "flex", gap: 6, marginTop: 6 }}>
                        {c.ai && (
                          <span style={{ fontSize: 10.5, padding: "1px 6px", borderRadius: 5, background: T.accentSoft, color: T.accent, border: `1px solid ${T.accentLine}` }}>
                            اقتراح AI
                          </span>
                        )}
                        {c.unread > 0 && (
                          <span style={{ fontSize: 10.5, padding: "1px 7px", borderRadius: 99, background: T.accent, color: T.accentOn, fontFamily: FONT_MONO, fontWeight: 600 }}>
                            {c.unread}
                          </span>
                        )}
                      </div>
                    </div>
                  </div>
                ))}
              </div>

              {/* Chat Thread Surface (Left pane in RTL) */}
              <div style={{ background: T.card, border: `1px solid ${T.border}`, borderRadius: 14, display: "flex", flexDirection: "column", overflow: "hidden" }}>
                {/* Thread Header */}
                <div style={{ padding: "10px 16px", borderBottom: `1px solid ${T.border}`, display: "flex", alignItems: "center", justifyContent: "space-between" }}>
                  <div>
                    <div style={{ fontSize: 14.5, fontWeight: 600, color: T.textPrimary }}>حسام فتحي</div>
                    <bdi style={{ fontSize: 11.5, color: T.textTertiary, fontFamily: FONT_MONO }}>+20 100 000 0101 · وكيل: نادية منصور</bdi>
                  </div>
                  <div style={{ display: "flex", gap: 8 }}>
                    <div style={{ height: 32, padding: "0 12px", borderRadius: 8, border: `1px solid ${T.border}`, background: T.bgApp, display: "flex", alignItems: "center", gap: 6, fontSize: 12, color: T.textPrimary }}>
                      <CrmIcon name="waitlist" size={13} color={T.accent} />
                      <span>قائمة الانتظار</span>
                    </div>
                    <div style={{ height: 32, padding: "0 12px", borderRadius: 8, border: `1px solid ${T.border}`, background: T.bgApp, display: "flex", alignItems: "center", gap: 6, fontSize: 12, color: T.okText }}>
                      <CrmIcon name="calendar" size={13} color={T.okText} />
                      <span>حجز معاينة</span>
                    </div>
                  </div>
                </div>

                {/* Dot-Grid Message Canvas */}
                <div
                  style={{
                    flex: 1,
                    padding: 18,
                    backgroundColor: T.chatSurface,
                    backgroundImage: `radial-gradient(${T.chatDot} 1px, transparent 1px)`,
                    backgroundSize: "16px 16px",
                    display: "flex",
                    flexDirection: "column",
                    gap: 12,
                  }}
                >
                  {/* Incoming Bubble */}
                  <div style={{ alignSelf: "flex-start", maxWidth: 460, padding: "10px 14px", borderRadius: 14, background: T.inBubble, border: `1px solid ${T.inBubbleBorder}`, fontSize: 13.5, color: T.textPrimary }}>
                    مساء الخير، شفت إعلان الشقة الـ 3 غرف في التجمع الخامس. هل لسه متاحة للمعاينة؟
                    <div style={{ fontSize: 10.5, color: T.textTertiary, marginTop: 4, fontFamily: FONT_MONO }}>10:42 ص</div>
                  </div>

                  {/* Property Link Reference Pill */}
                  <div style={{ alignSelf: "flex-start", display: "inline-flex", alignItems: "center", gap: 8, padding: "6px 10px", borderRadius: 9, background: T.card, border: `1px solid ${T.border}`, borderInlineStart: `2.5px solid ${T.accent}`, fontSize: 12 }}>
                    <bdi style={{ fontFamily: FONT_MONO, color: T.accent }}>AAA-000001</bdi>
                    <span style={{ color: T.textSecondary }}>شقة 3 غرف مشمسة — التجمع الخامس · 5.2M ج.م</span>
                  </div>

                  {/* Approved Outgoing AI Bubble */}
                  {aiApproved && (
                    <div
                      style={{
                        alignSelf: "flex-end",
                        maxWidth: 500,
                        padding: "10px 14px",
                        borderRadius: 14,
                        background: T.sentBubble,
                        border: `1px solid ${T.sentBubbleBorder}`,
                        borderInlineEnd: `2.5px solid ${T.accent}`,
                        fontSize: 13.5,
                        color: T.textPrimary,
                      }}
                    >
                      أهلاً أستاذ حسام، شقة التجمع الخامس (185 م² — 3 غرف) متاحة حالياً بسعر 5,200,000 ج.م بمقدم 15% وتقسيط 7 سنوات. هل يناسبك معاينة غداً الساعة 4 عصراً؟
                      <div style={{ display: "flex", justifyContent: "flex-end", gap: 8, marginTop: 5 }}>
                        <span style={{ fontSize: 10.5, fontWeight: 600, padding: "1px 6px", borderRadius: 5, background: T.accent, color: T.accentOn }}>AI</span>
                        <span style={{ fontSize: 10.5, color: T.textTertiary, fontFamily: FONT_MONO }}>10:44 ص ✓✓</span>
                      </div>
                    </div>
                  )}
                </div>

                {/* Inline AI Decision Card / Composer */}
                <div style={{ padding: "12px 16px", borderTop: `1px solid ${T.border}`, background: T.card }}>
                  {!aiApproved ? (
                    <div style={{ fontSize: 12.5, color: T.accent, display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                      <span>يوجد رد مقترح من الذكاء الاصطناعي بانتظار موافقتك</span>
                      <span style={{ padding: "4px 12px", borderRadius: 7, background: T.accent, color: T.accentOn, fontWeight: 600 }}>موافقة وإرسال</span>
                    </div>
                  ) : (
                    <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
                      <CrmIcon name="paperclip" size={16} color={T.textTertiary} />
                      <div style={{ flex: 1, height: 34, borderRadius: 8, background: T.bgApp, border: `1px solid ${T.border}`, padding: "0 12px", display: "flex", alignItems: "center", fontSize: 12.5, color: T.textTertiary }}>
                        اكتب رسالة أو أرفق صور عقار...
                      </div>
                      <div style={{ height: 34, padding: "0 14px", borderRadius: 8, background: T.accent, color: T.accentOn, display: "flex", alignItems: "center", fontSize: 12.5, fontWeight: 600 }}>
                        إرسال
                      </div>
                    </div>
                  )}
                </div>
              </div>
            </div>
          ) : (
            /* AI Control Tab (#whatsapp/ai) */
            <div style={{ display: "flex", flexDirection: "column", gap: 16, opacity: uiProgress(frame, 600, 18) }}>
              <div style={{ background: T.card, border: `1px solid ${T.border}`, borderRadius: 14, padding: 18, display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                <div>
                  <div style={{ fontSize: 15, fontWeight: 600, color: T.textPrimary }}>مفتاح Gemini AI متصل وجاهز</div>
                  <div style={{ fontSize: 12.5, color: T.textTertiary }}>يعمل تلقائياً على قراءة رسائل العملاء ومطابقتها بمخزون العقارات</div>
                </div>
                <span style={{ fontSize: 12, color: T.okText, background: T.okSoft, border: `1px solid ${T.okLine}`, padding: "4px 10px", borderRadius: 8 }}>
                  نشط ومفعّل
                </span>
              </div>
              <div style={{ background: T.card, border: `1px solid ${T.border}`, borderRadius: 14, padding: 18 }}>
                <div style={{ fontSize: 15, fontWeight: 600, color: T.textPrimary, marginBottom: 12 }}>وضع الردود الذكية</div>
                <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12 }}>
                  <div style={{ padding: 14, borderRadius: 10, background: aiMode === "approval" ? T.bgSelected : T.bgApp, border: `1px solid ${aiMode === "approval" ? T.accent : T.border}` }}>
                    <div style={{ fontSize: 14, fontWeight: 600, color: T.textPrimary }}>بالموافقة فقط</div>
                    <div style={{ fontSize: 12, color: T.textTertiary, marginTop: 4 }}>مراجعة الوكيل قبل الإرسال</div>
                  </div>
                  <div style={{ padding: 14, borderRadius: 10, background: aiMode === "auto" ? T.bgSelected : T.bgApp, border: `1px solid ${aiMode === "auto" ? T.accent : T.border}` }}>
                    <div style={{ fontSize: 14, fontWeight: 600, color: T.accent }}>رد تلقائي فوري</div>
                    <div style={{ fontSize: 12, color: T.textTertiary, marginTop: 4 }}>ردود فورية على مدار الساعة</div>
                  </div>
                </div>
              </div>
            </div>
          )}
        </div>
      </CrmShell>
    </Stage25D>
  );
};
