import React from "react";
import { AbsoluteFill, interpolate, useCurrentFrame } from "remotion";
import { BrandLogo } from "../components/BrandLogo";
import { CrmIcon } from "../components/Icons";
import { FONT_ARABIC, FONT_MONO } from "../styles/tokens";
import { EASE_UI } from "../utils/easing";

/**
 * 100% factual, codebase-backed product capability pillars (zero unbacked SLA percentages or claims).
 */
const VERIFIED_CAPABILITIES = [
  {
    icon: "whatsapp",
    tag: "واتساب + Gemini AI",
    title: "ردود ذكية بإشراف فريقك",
    desc: "تحليل رسائل العملاء وترشيح العقار المطابق من مخزونك، بوضع الموافقة قبل الإرسال أو الرد التلقائي.",
  },
  {
    icon: "workspace",
    tag: "مخزون موحّد",
    title: "تنظيم وإسناد وتوجيه فوري",
    desc: "استخراج تفاصيل الإعلان النصي تلقائياً، إسناد حملات الوكلاء، التوجيه المباشر لواتساب، والتصدير لإكسل.",
  },
  {
    icon: "clients",
    tag: "العملاء والمعاينات",
    title: "كشف التعارض ومتابعة المعاينات",
    desc: "تنبيه تلقائي عند تواصل العميل مع أكثر من وكيل، وتوثيق إلزامي لملاحظات كل معاينة في ملف العميل.",
  },
];

/**
 * Scene 9: Verified Capabilities Summary → Calm بسيط CRM Closing Lockup
 * Duration: 360 frames (6.0s @ 60fps)
 */
export const OutroScene: React.FC = () => {
  const frame = useCurrentFrame();

  const headerIn = interpolate(frame, [8, 36], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: EASE_UI,
  });

  const pillarsOut = interpolate(frame, [190, 218], [1, 0], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: EASE_UI,
  });

  const lockupIn = interpolate(frame, [215, 255], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: EASE_UI,
  });

  const strokeDraw = interpolate(frame, [224, 272], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: EASE_UI,
  });

  return (
    <AbsoluteFill
      dir="rtl"
      lang="ar"
      style={{
        background:
          "radial-gradient(110% 90% at 50% 0%, #191b2b 0%, #0e0f14 55%, #09090d 100%)",
        fontFamily: FONT_ARABIC,
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        overflow: "hidden",
      }}
    >
      <div
        style={{
          position: "absolute",
          inset: 0,
          backgroundImage:
            "linear-gradient(rgba(255,255,255,0.025) 1px, transparent 1px), linear-gradient(90deg, rgba(255,255,255,0.025) 1px, transparent 1px)",
          backgroundSize: "96px 96px",
        }}
      />

      {/* Beat 1: Verifiable Product Capability Cards */}
      {pillarsOut > 0.01 && (
        <div
          style={{
            position: "absolute",
            inset: 0,
            display: "flex",
            flexDirection: "column",
            alignItems: "center",
            justifyContent: "center",
            gap: 44,
            opacity: pillarsOut,
            transform: `translate3d(0, ${((1 - pillarsOut) * -20).toFixed(1)}px, 0)`,
            padding: "0 96px",
          }}
        >
          <div
            style={{
              textAlign: "center",
              opacity: headerIn,
              transform: `translate3d(0, ${((1 - headerIn) * 20).toFixed(1)}px, 0)`,
            }}
          >
            <div style={{ fontSize: 52, fontWeight: 600, color: "#ffffff", lineHeight: 1.3 }}>
              كل تفاصيل مكتبك العقاري <span style={{ color: "#7b7eff" }}>في نظام واحد.</span>
            </div>
            <div style={{ fontSize: 22, color: "#b8b8c4", marginTop: 10 }}>
              أدوات عملية مبنية خصيصاً لفرق المبيعات العقارية — بدون تعقيد
            </div>
          </div>

          <div style={{ display: "grid", gridTemplateColumns: "repeat(3, 1fr)", gap: 26, width: "100%", maxWidth: 1520 }}>
            {VERIFIED_CAPABILITIES.map((p, idx) => {
              const cardIn = interpolate(frame, [26 + idx * 12, 54 + idx * 12], [0, 1], {
                extrapolateLeft: "clamp",
                extrapolateRight: "clamp",
                easing: EASE_UI,
              });
              return (
                <div
                  key={p.title}
                  style={{
                    background: "#15161d",
                    border: "1px solid #2e303c",
                    borderTop: "3px solid #7b7eff",
                    borderRadius: 20,
                    padding: "30px 28px",
                    display: "flex",
                    flexDirection: "column",
                    gap: 16,
                    opacity: cardIn,
                    transform: `translate3d(0, ${((1 - cardIn) * 24).toFixed(1)}px, 0)`,
                    boxShadow: "0 20px 50px rgba(0,0,0,0.42)",
                  }}
                >
                  <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 12 }}>
                    <div
                      style={{
                        width: 48,
                        height: 48,
                        borderRadius: 12,
                        background: "rgba(123, 126, 255, 0.14)",
                        border: "1px solid rgba(123, 126, 255, 0.34)",
                        display: "grid",
                        placeItems: "center",
                      }}
                    >
                      <CrmIcon name={p.icon} size={24} color="#7b7eff" />
                    </div>
                    <span
                      style={{
                        fontSize: 16,
                        fontWeight: 600,
                        color: "#7b7eff",
                        background: "rgba(123, 126, 255, 0.12)",
                        border: "1px solid rgba(123, 126, 255, 0.28)",
                        padding: "5px 14px",
                        borderRadius: 999,
                      }}
                    >
                      {p.tag}
                    </span>
                  </div>
                  <div style={{ fontSize: 26, fontWeight: 600, color: "#ffffff", lineHeight: 1.3 }}>
                    {p.title}
                  </div>
                  <div style={{ fontSize: 18.5, color: "#d4d4de", lineHeight: 1.6 }}>
                    {p.desc}
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* Beat 2: Calm Brand Closing Lockup */}
      {frame >= 210 && (
        <div
          style={{
            display: "flex",
            flexDirection: "column",
            alignItems: "center",
            gap: 24,
            opacity: lockupIn,
            transform: `translate3d(0, ${((1 - lockupIn) * 20).toFixed(1)}px, 0)`,
          }}
        >
          <BrandLogo
            height={124}
            color="#ffffff"
            accentColor="#7b7eff"
            strokeProgress={strokeDraw}
          />
          <div style={{ fontSize: 42, fontWeight: 600, color: "#ffffff", marginTop: 4 }}>
            أدِر عقاراتك <span style={{ color: "#7b7eff" }}>ببساطة وثقة.</span>
          </div>
          <div
            style={{
              padding: "11px 28px",
              borderRadius: 999,
              background: "rgba(123,126,255,0.14)",
              border: "1px solid rgba(123,126,255,0.38)",
              color: "#e4e4ec",
              fontSize: 19,
              fontWeight: 500,
            }}
          >
            بسيط <bdi style={{ color: "#7b7eff", fontFamily: FONT_MONO }}>CRM</bdi> · صُمّم لفرق العقارات الحديثة
          </div>
        </div>
      )}
    </AbsoluteFill>
  );
};
