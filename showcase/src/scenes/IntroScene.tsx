import React from "react";
import { AbsoluteFill, interpolate, useCurrentFrame } from "remotion";
import { BrandLogo } from "../components/BrandLogo";
import { KineticHeadline } from "../typography/KineticHeadline";
import { FONT_ARABIC } from "../styles/tokens";
import { EASE_UI } from "../utils/easing";

/**
 * Scene 0: Cinematic Apple-style Introduction (Hook → Positioning → بسيط CRM Lockup)
 * Duration: 340 frames (5.67s @ 60fps)
 */
export const IntroScene: React.FC = () => {
  const frame = useCurrentFrame();

  // Beat 1 (0..145): Hook statement
  const beat1Out = interpolate(frame, [120, 148], [1, 0], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: EASE_UI,
  });

  // Beat 2 (145..340): Brand reveal lockup + positioning line
  const logoIn = interpolate(frame, [152, 200], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: EASE_UI,
  });
  const strokeDraw = interpolate(frame, [168, 224], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: EASE_UI,
  });
  const taglineIn = interpolate(frame, [202, 238], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: EASE_UI,
  });
  const pillIn = interpolate(frame, [232, 268], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: EASE_UI,
  });

  return (
    <AbsoluteFill
      style={{
        background:
          "radial-gradient(110% 90% at 50% 0%, #151624 0%, #09090b 55%, #050507 100%)",
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        fontFamily: FONT_ARABIC,
        overflow: "hidden",
      }}
    >
      {/* Subtle architectural hairline grid */}
      <div
        style={{
          position: "absolute",
          inset: 0,
          backgroundImage:
            "linear-gradient(rgba(255,255,255,0.025) 1px, transparent 1px), linear-gradient(90deg, rgba(255,255,255,0.025) 1px, transparent 1px)",
          backgroundSize: "96px 96px",
        }}
      />

      {/* Beat 1: Client-Focused Problem Hook */}
      {beat1Out > 0.01 && (
        <div
          style={{
            position: "absolute",
            inset: 0,
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            opacity: beat1Out,
            transform: `translate3d(0, ${((1 - beat1Out) * -22).toFixed(1)}px, 0)`,
            padding: "0 140px",
          }}
        >
          <KineticHeadline
            frame={frame}
            startFrame={8}
            eyebrow="لشركات التسويق والوساطة العقارية"
            headline="عقاراتك، عملاؤك، ورسائل واتساب في مكان واحد."
            accentWord="واحد."
            subtitle="بدون جداول مبعثرة، بدون استفسارات ضائعة، وبدون تعقيد يومي لفريق المبيعات."
            size="hero"
          />
        </div>
      )}

      {/* Beat 2: Product Lockup Reveal */}
      {frame >= 145 && (
        <div
          dir="rtl"
          lang="ar"
          style={{
            display: "flex",
            flexDirection: "column",
            alignItems: "center",
            gap: 26,
            opacity: logoIn,
            transform: `translate3d(0, ${((1 - logoIn) * 28).toFixed(1)}px, 0) scale(${(0.94 + logoIn * 0.06).toFixed(4)})`,
          }}
        >
          <div
            style={{
              padding: "30px 44px",
              borderRadius: 28,
              background: "#141416",
              border: "1px solid #2b2b33",
              boxShadow: "0 32px 90px rgba(0,0,0,0.65)",
            }}
          >
            <BrandLogo
              height={128}
              color="#fafafa"
              accentColor="#7b7eff"
              strokeProgress={strokeDraw}
            />
          </div>

          <div
            style={{
              textAlign: "center",
              opacity: taglineIn,
              transform: `translate3d(0, ${((1 - taglineIn) * 16).toFixed(1)}px, 0)`,
            }}
          >
            <div style={{ fontSize: 44, fontWeight: 600, color: "#fafafa", lineHeight: 1.3 }}>
              نظام إدارة عقارات <span style={{ color: "#7b7eff" }}>بسيط</span> وسريع.
            </div>
            <div style={{ fontSize: 21, color: "#a1a1aa", marginTop: 10 }}>
              مخزون موحّد · ردود واتساب بالذكاء الاصطناعي · متابعة دقيقة لأداء كل وكيل
            </div>
          </div>

          <div
            style={{
              display: "flex",
              gap: 12,
              marginTop: 4,
              opacity: pillIn,
              transform: `translate3d(0, ${((1 - pillIn) * 12).toFixed(1)}px, 0)`,
            }}
          >
            {["عربي / English", "واتساب وذكاء اصطناعي", "متابعة لحظية للوكلاء"].map((item) => (
              <span
                key={item}
                style={{
                  padding: "7px 16px",
                  borderRadius: 999,
                  background: "rgba(250,250,250,0.04)",
                  border: "1px solid #26262a",
                  color: "#d4d4d8",
                  fontSize: 15,
                  fontWeight: 500,
                }}
              >
                {item}
              </span>
            ))}
          </div>
        </div>
      )}
    </AbsoluteFill>
  );
};
