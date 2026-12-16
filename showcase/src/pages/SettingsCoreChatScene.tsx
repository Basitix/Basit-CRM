import React from "react";
import { interpolate, useCurrentFrame } from "remotion";
import { Stage25D, CameraKeyframe } from "../camera/Stage25D";
import { CrmShell } from "../components/CrmShell";
import { CrmIcon } from "../components/Icons";
import { CoreBrainSvg } from "../components/CoreBrainSvg";
import { AnimatedCursor } from "../interactions/Cursor";
import { SpotlightButton } from "../interactions/SpotlightFrame";
import { KineticHeadline } from "../typography/KineticHeadline";
import { GlassCallout } from "../typography/GlassCallout";
import { DARK_THEME, LIGHT_THEME, FONT_ARABIC, FONT_MONO } from "../styles/tokens";
import { EASE_UI, envelope, uiProgress } from "../utils/easing";

/**
 * Scene 8: Settings (WhatsApp Line Setup + Smooth Dip-Transition Dark/Light Theme) + CoreChat AI Copilot
 * Duration: 580 frames (9.67s @ 60fps)
 */
export const SettingsCoreChatScene: React.FC = () => {
  const frame = useCurrentFrame();

  // Smooth dip-to-dark veil around theme switches (frame 170 Dark->Light and frame 266 Light->Dark)
  // so there is ZERO jarring white flash!
  const dipEnter = interpolate(frame, [158, 170, 188], [0, 0.88, 0], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: EASE_UI,
  });
  const dipExit = interpolate(frame, [252, 266, 284], [0, 0.88, 0], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: EASE_UI,
  });
  const transitionVeil = Math.max(dipEnter, dipExit);

  // Swap theme cleanly right under the peak of the dip veil
  const isLightMode = frame >= 170 && frame < 266;
  const lightStageBlend = envelope(frame, 166, 16, 256, 16);
  const T = isLightMode ? LIGHT_THEME : DARK_THEME;

  const iso1 = envelope(frame, 102, 20, 240, 20);
  const iso2 = envelope(frame, 290, 20, 522, 22);
  const isolate = Math.max(iso1, iso2);

  const coreChatOpenP = envelope(frame, 328, 22, 518, 20);
  const querySent = frame >= 362;
  const aiReplied = frame >= 425;

  const keyframes: CameraKeyframe[] = [
    { frame: 0, zoom: 1.12, focusX: 590, focusY: 255, rotateX: 1.8, rotateY: 1.4, yOffset: 112 },
    { frame: 60, zoom: 1.16, focusX: 590, focusY: 260, rotateX: 0.4, rotateY: 0.3, yOffset: 104 },
    { frame: 102, zoom: 1.24, focusX: 590, focusY: 335, rotateX: 0, rotateY: 0, yOffset: 24 },
    // Zoom 1.48x to Theme / Language Appearance Controls keeping WhatsApp Line Setup visible below
    { frame: 138, zoom: 1.48, focusX: 735, focusY: 240, rotateX: 0, rotateY: 0, yOffset: 12 },
    { frame: 236, zoom: 1.48, focusX: 735, focusY: 240, rotateX: 0, rotateY: 0, yOffset: 12 },
    // Glide down-left to Assistant FAB & opened panel keeping Settings context legible
    { frame: 312, zoom: 1.56, focusX: 210, focusY: 695, rotateX: 0, rotateY: 0, yOffset: 10 },
    { frame: 356, zoom: 1.38, focusX: 340, focusY: 530, rotateX: 0, rotateY: 0, yOffset: 12 },
    { frame: 525, zoom: 1.38, focusX: 340, focusY: 530, rotateX: 0, rotateY: 0, yOffset: 12 },
    // Release
    { frame: 575, zoom: 1.22, focusX: 590, focusY: 340, rotateX: 0.8, rotateY: -0.6, yOffset: 24 },
  ];

  return (
    <Stage25D
      frame={frame}
      keyframes={keyframes}
      isolate={isolate}
      lightStageBlend={lightStageBlend}
      transitionVeil={transitionVeil}
      hudLayer={
        <>
          <div style={{ position: "absolute", top: 0, left: 0, right: 0 }}>
            <KineticHeadline
              frame={frame}
              startFrame={6}
              exitFrame={86}
              eyebrow="الإعدادات ومساعد بسيط الذكي"
              headline="مرونة كاملة ومساعد يفهم لغتك."
              accentWord="يفهم"
              subtitle="اربط خطوط واتساب وبدّل المظهر واسأل مساعد بسيط بالعربية."
              light={isLightMode}
            />
          </div>

          <GlassCallout
            frame={frame}
            enterFrame={136}
            exitFrame={238}
            tag="المظهر واللغة وواتساب"
            title="واجهة فاتحة أو داكنة وعربية أو إنجليزية"
            description="ربط سريع لخطوط واتساب عبر QR أو Meta Cloud API."
            position="bottom-left"
          />

          <GlassCallout
            frame={frame}
            enterFrame={342}
            exitFrame={530}
            tag="مساعد بسيط الذكي"
            title="اسأل النظام بالعربية واحصل على نتائج فورية"
            description="ابحث عن العقارات والعملاء بلغة طبيعية وانتقل بضغطة واحدة."
            position="bottom-right"
          />
        </>
      }
      focusLayer={
        <>
          {/* Spotlight 1: Theme Toggle Segmented Control */}
          <SpotlightButton
            frame={frame}
            clickFrame={165}
            x={634}
            y={156}
            width={238}
            height={36}
            opacity={iso1}
            radius={10}
          >
            <div
              style={{
                width: "100%",
                height: "100%",
                display: "flex",
                gap: 4,
                padding: 3,
                borderRadius: 10,
                background: T.bgRaised,
                border: `1px solid ${T.borderStrong}`,
                fontFamily: FONT_ARABIC,
                fontSize: 12.5,
              }}
            >
              {[
                { k: "dark", l: "داكن" },
                { k: "light", l: "فاتح" },
                { k: "sys", l: "النظام" },
              ].map((m) => {
                const active = (isLightMode && m.k === "light") || (!isLightMode && m.k === "dark");
                return (
                  <div
                    key={m.k}
                    style={{
                      flex: 1,
                      borderRadius: 7,
                      display: "grid",
                      placeItems: "center",
                      background: active ? T.accent : "transparent",
                      color: active ? T.accentOn : T.textSecondary,
                      fontWeight: active ? 600 : 500,
                    }}
                  >
                    {m.l}
                  </div>
                );
              })}
            </div>
          </SpotlightButton>

          {/* Spotlight 2: CoreChat Floating Launcher Orb */}
          <SpotlightButton
            frame={frame}
            clickFrame={325}
            x={20}
            y={796}
            width={46}
            height={46}
            opacity={iso2}
            radius={999}
          >
            <div
              style={{
                width: "100%",
                height: "100%",
                borderRadius: "50%",
                background: DARK_THEME.accent,
                display: "grid",
                placeItems: "center",
              }}
            >
              <CrmIcon name="sparkle" size={20} color="#0a0a0a" />
            </div>
          </SpotlightButton>

          {/* Opened CoreChat AI Copilot Panel */}
          {coreChatOpenP > 0.02 && (
            <div
              dir="rtl"
              lang="ar"
              style={{
                position: "absolute",
                left: 20,
                bottom: 76,
                width: 440,
                height: 515,
                borderRadius: 20,
                background: DARK_THEME.bgRaised,
                border: `1.5px solid ${DARK_THEME.accentLine}`,
                boxShadow: "0 24px 64px rgba(0,0,0,0.68)",
                fontFamily: FONT_ARABIC,
                display: "flex",
                flexDirection: "column",
                overflow: "hidden",
                opacity: coreChatOpenP,
                transform: `translate3d(0, ${((1 - coreChatOpenP) * 24).toFixed(1)}px, 0) scale(${(0.95 + coreChatOpenP * 0.05).toFixed(3)})`,
                transformOrigin: "bottom left",
                zIndex: 68,
              }}
            >
              {/* CoreChat Header */}
              <div
                style={{
                  padding: "13px 16px",
                  borderBottom: `1px solid ${DARK_THEME.border}`,
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                }}
              >
                <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
                  <CoreBrainSvg active={querySent && !aiReplied} pulse={(frame % 26) / 26} size={30} />
                  <div>
                    <div style={{ fontSize: 14.5, fontWeight: 600, color: "#fafafa" }}>
                      مساعد بسيط <bdi style={{ color: DARK_THEME.accent, fontFamily: FONT_MONO }}>AI</bdi>
                    </div>
                    <div style={{ fontSize: 11.5, color: "#9a9aa2" }}>
                      {querySent && !aiReplied ? "جاري البحث في العقارات..." : "متصل بمخزون العقارات والعملاء"}
                    </div>
                  </div>
                </div>
                <span style={{ fontSize: 11.5, color: "#6ec2a1", background: DARK_THEME.okSoft, padding: "2px 8px", borderRadius: 99 }}>
                  موثّق
                </span>
              </div>

              {/* Conversation Body */}
              <div style={{ flex: 1, padding: 14, display: "flex", flexDirection: "column", gap: 12, overflow: "hidden" }}>
                {/* Greeting */}
                <div style={{ padding: "10px 12px", borderRadius: 12, background: DARK_THEME.bgApp, border: `1px solid ${DARK_THEME.border}`, fontSize: 12.5, color: "#d4d4d8", lineHeight: 1.5 }}>
                  أهلاً كريم! اسألني عن أي عقار، عميل، أو محادثات غير مقروءة.
                </div>

                {/* User Natural Arabic Query Bubble */}
                {querySent && (
                  <div
                    style={{
                      alignSelf: "flex-start",
                      padding: "9px 13px",
                      borderRadius: 12,
                      background: DARK_THEME.accent,
                      color: "#0a0a0a",
                      fontSize: 13,
                      fontWeight: 600,
                      opacity: uiProgress(frame, 362, 14),
                    }}
                  >
                    شقق متاحة في التجمع الخامس أقل من 6 مليون
                  </div>
                )}

                {/* Thinking Indicator */}
                {querySent && !aiReplied && (
                  <div style={{ display: "flex", alignItems: "center", gap: 8, padding: "8px 12px", borderRadius: 10, background: "rgba(255,122,24,0.10)", border: "1px solid rgba(255,122,24,0.28)", fontSize: 12, color: "#ffb347" }}>
                    <CoreBrainSvg active pulse={(frame % 20) / 20} size={22} />
                    <span>جاري تصفية المخزون ومطابقة الأسعار...</span>
                  </div>
                )}

                {/* Verified Result Card */}
                {aiReplied && (
                  <div
                    style={{
                      display: "flex",
                      flexDirection: "column",
                      gap: 8,
                      opacity: uiProgress(frame, 425, 18),
                      transform: `translate3d(0, ${((1 - uiProgress(frame, 425, 18)) * 12).toFixed(1)}px, 0)`,
                    }}
                  >
                    <div style={{ fontSize: 12.5, color: "#d4d4d8" }}>
                      وجدت <b>عقارين مطابقين</b> في القاهرة الجديدة ضمن الميزانية:
                    </div>
                    <div style={{ padding: "11px 13px", borderRadius: 12, background: DARK_THEME.bgApp, border: `1px solid ${DARK_THEME.accentLine}`, display: "flex", flexDirection: "column", gap: 6 }}>
                      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                        <span style={{ fontSize: 13.5, fontWeight: 600, color: "#fafafa" }}>شقة 3 غرف مشمسة — التجمع الخامس</span>
                        <bdi style={{ fontFamily: FONT_MONO, fontSize: 11.5, color: DARK_THEME.accent }}>AAA-000001</bdi>
                      </div>
                      <div style={{ fontSize: 12, color: "#9a9aa2" }}>
                        5,200,000 ج.م · 185 م² · مقدم 15% وتقسيط 7 سنوات
                      </div>
                      <div style={{ display: "flex", gap: 8, marginTop: 4 }}>
                        <span style={{ fontSize: 11.5, padding: "4px 10px", borderRadius: 7, background: DARK_THEME.accent, color: "#0a0a0a", fontWeight: 600 }}>
                          فتح العقار ↗
                        </span>
                        <span style={{ fontSize: 11.5, padding: "4px 10px", borderRadius: 7, border: `1px solid ${DARK_THEME.border}`, color: "#d4d4d8" }}>
                          نسخ الكود
                        </span>
                      </div>
                    </div>
                  </div>
                )}
              </div>

              {/* Composer Footer */}
              <div style={{ padding: "10px 12px", borderTop: `1px solid ${DARK_THEME.border}`, display: "flex", gap: 8 }}>
                <div style={{ flex: 1, height: 34, borderRadius: 9, background: DARK_THEME.bgApp, border: `1px solid ${DARK_THEME.border}`, padding: "0 12px", display: "flex", alignItems: "center", fontSize: 12.5, color: "#9a9aa2" }}>
                  ابحث عن عقار أو عميل...
                </div>
                <div style={{ width: 34, height: 34, borderRadius: 9, background: DARK_THEME.accent, display: "grid", placeItems: "center" }}>
                  <CrmIcon name="send" size={14} color="#0a0a0a" />
                </div>
              </div>
            </div>
          )}

          <AnimatedCursor
            frame={frame}
            enterFrame={116}
            exitFrame={500}
            waypoints={[
              { frame: 118, x: 920, y: 240 },
              { frame: 165, x: 753, y: 174, click: true },
              { frame: 295, x: 180, y: 740 },
              { frame: 325, x: 43, y: 819, click: true },
              { frame: 468, x: 380, y: 695 },
            ]}
          />
        </>
      }
    >
      <CrmShell
        activeRoute="settings"
        theme={T}
        coreBrainActive={querySent && !aiReplied}
        coreBrainPulse={(frame % 26) / 26}
      >
        <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
          <div>
            <div style={{ fontSize: 20, fontWeight: 600, color: T.textPrimary }}>الإعدادات</div>
            <div style={{ fontSize: 12.5, color: T.textTertiary }}>تفضيلات اللغة والمظهر، الإشعارات، وإعداد خطوط واتساب للأعمال</div>
          </div>

          {/* Language & Appearance Row */}
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 14 }}>
            <div style={{ background: T.card, border: `1px solid ${T.border}`, borderRadius: 14, padding: 16, display: "flex", justifyContent: "space-between", alignItems: "center" }}>
              <div>
                <div style={{ fontSize: 14.5, fontWeight: 600, color: T.textPrimary }}>المظهر</div>
                <div style={{ fontSize: 12, color: T.textTertiary }}>داكن، فاتح، أو مطابقة الجهاز</div>
              </div>
              <div style={{ width: 238, height: 36, display: "flex", gap: 4, padding: 3, borderRadius: 10, background: T.bgApp, border: `1px solid ${T.border}`, fontSize: 12.5 }}>
                {["داكن", "فاتح", "النظام"].map((l, idx) => {
                  const active = (isLightMode && idx === 1) || (!isLightMode && idx === 0);
                  return (
                    <div key={l} style={{ flex: 1, borderRadius: 7, display: "grid", placeItems: "center", background: active ? T.accent : "transparent", color: active ? T.accentOn : T.textSecondary, fontWeight: active ? 600 : 500 }}>
                      {l}
                    </div>
                  );
                })}
              </div>
            </div>

            <div style={{ background: T.card, border: `1px solid ${T.border}`, borderRadius: 14, padding: 16, display: "flex", justifyContent: "space-between", alignItems: "center" }}>
              <div>
                <div style={{ fontSize: 14.5, fontWeight: 600, color: T.textPrimary }}>اللغة</div>
                <div style={{ fontSize: 12, color: T.textTertiary }}>دعم كامل للعربية (RTL) والإنجليزية</div>
              </div>
              <div style={{ display: "flex", gap: 6 }}>
                <span style={{ padding: "5px 14px", borderRadius: 8, background: T.accent, color: T.accentOn, fontSize: 12.5, fontWeight: 600 }}>العربية</span>
                <span style={{ padding: "5px 14px", borderRadius: 8, border: `1px solid ${T.border}`, color: T.textSecondary, fontSize: 12.5 }}>English</span>
              </div>
            </div>
          </div>

          {/* WhatsApp Line Setup Table */}
          <div style={{ background: T.card, border: `1px solid ${T.border}`, borderRadius: 14, padding: 18, display: "flex", flexDirection: "column", gap: 12 }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
              <div>
                <div style={{ fontSize: 15, fontWeight: 600, color: T.textPrimary }}>إعداد خطوط واتساب للفريق</div>
                <div style={{ fontSize: 12, color: T.textTertiary }}>ربط مباشر عبر Evolution QR أو منصة Meta الرسمية للأعمال</div>
              </div>
              <span style={{ fontSize: 11.5, color: T.okText, background: T.okSoft, padding: "3px 10px", borderRadius: 99 }}>3 من 4 متصل</span>
            </div>
            {[
              { name: "كريم المنشاوي (A001)", status: "متصل", action: "إدارة الخط", ok: true },
              { name: "نادية منصور (A002)", status: "متصل", action: "إدارة الخط", ok: true },
              { name: "طارق السيد (A003)", status: "متصل", action: "إدارة الخط", ok: true },
              { name: "عمر الشريف (A005)", status: "بانتظار مسح QR", action: "مسح رمز QR", ok: false },
            ].map((line) => (
              <div key={line.name} style={{ display: "flex", alignItems: "center", justifyContent: "space-between", padding: "10px 12px", borderRadius: 10, background: T.bgApp, border: `1px solid ${T.border}` }}>
                <span style={{ fontSize: 13.5, fontWeight: 500, color: T.textPrimary }}>{line.name}</span>
                <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
                  <span style={{ fontSize: 11.5, padding: "2px 8px", borderRadius: 6, background: line.ok ? T.okSoft : T.warnSoft, color: line.ok ? T.okText : T.warnText }}>
                    {line.status}
                  </span>
                  <span style={{ fontSize: 12, padding: "4px 10px", borderRadius: 7, border: `1px solid ${T.border}`, color: T.textSecondary }}>
                    {line.action}
                  </span>
                </div>
              </div>
            ))}
          </div>
        </div>
      </CrmShell>
    </Stage25D>
  );
};
