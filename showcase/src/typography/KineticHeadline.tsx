import React from "react";
import { interpolate } from "remotion";
import { FONT_ARABIC } from "../styles/tokens";
import { EASE_UI } from "../utils/easing";

export interface KineticHeadlineProps {
  frame: number;
  startFrame?: number;
  exitFrame?: number;
  eyebrow?: string;
  headline: string;
  accentWord?: string;
  subtitle?: string;
  align?: "center" | "right";
  size?: "hero" | "banner";
  light?: boolean;
}

/**
 * Arabic-safe word-level kinetic typography (never splits Arabic letters, preserves joining,
 * zero letter-spacing, single indigo accent emphasis on one meaningful word).
 */
export const KineticHeadline: React.FC<KineticHeadlineProps> = ({
  frame,
  startFrame = 0,
  exitFrame,
  eyebrow,
  headline,
  accentWord,
  subtitle,
  align = "center",
  size = "banner",
  light = false,
}) => {
  const words = headline.trim().split(/\s+/);
  const exitOpacity =
    exitFrame !== undefined
      ? interpolate(frame, [exitFrame, exitFrame + 20], [1, 0], {
          extrapolateLeft: "clamp",
          extrapolateRight: "clamp",
          easing: EASE_UI,
        })
      : 1;
  const exitY =
    exitFrame !== undefined
      ? interpolate(frame, [exitFrame, exitFrame + 20], [0, -14], {
          extrapolateLeft: "clamp",
          extrapolateRight: "clamp",
          easing: EASE_UI,
        })
      : 0;

  if (exitOpacity <= 0.01) return null;

  const eyebrowP = interpolate(frame, [startFrame, startFrame + 16], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: EASE_UI,
  });

  const subStart = startFrame + words.length * 4 + 8;
  const subP = interpolate(frame, [subStart, subStart + 20], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: EASE_UI,
  });

  const isHero = size === "hero";
  const inkPrimary = light ? "#0a0a0a" : "#ffffff";
  const inkSecondary = light ? "#383840" : "#c8c8d4";
  const accentColor = light ? "#4B4EFC" : "#7b7eff";

  return (
    <div
      style={{
        position: "relative",
        width: "100%",
        display: "flex",
        justifyContent: align === "center" ? "center" : "flex-end",
        paddingTop: isHero ? 0 : 12,
        paddingBottom: isHero ? 0 : 28,
        background: isHero
          ? "transparent"
          : light
            ? "linear-gradient(180deg, rgba(220,220,215,0.96) 0%, rgba(220,220,215,0.80) 62%, rgba(220,220,215,0) 100%)"
            : "linear-gradient(180deg, rgba(9,10,15,0.96) 0%, rgba(9,10,15,0.82) 62%, rgba(9,10,15,0) 100%)",
        opacity: exitOpacity,
        pointerEvents: "none",
      }}
    >
      <div
        dir="rtl"
        lang="ar"
        style={{
          fontFamily: FONT_ARABIC,
          textAlign: align,
          transform: `translate3d(0, ${exitY.toFixed(1)}px, 0)`,
          display: "flex",
          flexDirection: "column",
          alignItems: align === "center" ? "center" : "flex-start",
          gap: isHero ? 18 : 4,
          letterSpacing: 0,
        }}
      >
        {eyebrow && (
          <div
            style={{
              display: "inline-flex",
              alignItems: "center",
              gap: 8,
              padding: "3px 13px",
              borderRadius: 999,
              background: light ? "rgba(75,78,252,0.10)" : "rgba(123,126,255,0.15)",
              border: `1px solid ${light ? "rgba(75,78,252,0.26)" : "rgba(123,126,255,0.36)"}`,
              color: accentColor,
              fontSize: isHero ? 17 : 13.5,
              fontWeight: 600,
              opacity: eyebrowP,
              transform: `translate3d(0, ${((1 - eyebrowP) * 8).toFixed(1)}px, 0)`,
            }}
          >
            <span
              style={{
                width: 7,
                height: 7,
                borderRadius: "50%",
                background: accentColor,
              }}
            />
            <span>{eyebrow}</span>
          </div>
        )}

        <div
          style={{
            display: "flex",
            flexWrap: "wrap",
            justifyContent: align === "center" ? "center" : "flex-start",
            gap: isHero ? "0 16px" : "0 10px",
            fontSize: isHero ? 64 : 36,
            fontWeight: 600,
            lineHeight: 1.22,
            color: inkPrimary,
          }}
        >
          {words.map((w, idx) => {
            const wStart = startFrame + 4 + idx * 4;
            const p = interpolate(frame, [wStart, wStart + 20], [0, 1], {
              extrapolateLeft: "clamp",
              extrapolateRight: "clamp",
              easing: EASE_UI,
            });
            const isAccent = accentWord && w.includes(accentWord);
            return (
              <span
                key={`${w}-${idx}`}
                style={{
                  display: "inline-block",
                  color: isAccent ? accentColor : inkPrimary,
                  opacity: p,
                  transform: `translate3d(0, ${((1 - p) * (isHero ? 26 : 14)).toFixed(1)}px, 0)`,
                }}
              >
                {w}
              </span>
            );
          })}
        </div>

        {subtitle && (
          <div
            style={{
              fontSize: isHero ? 23 : 17,
              fontWeight: 400,
              lineHeight: 1.45,
              color: inkSecondary,
              maxWidth: isHero ? 860 : 820,
              opacity: subP,
              transform: `translate3d(0, ${((1 - subP) * 10).toFixed(1)}px, 0)`,
            }}
          >
            {subtitle}
          </div>
        )}
      </div>
    </div>
  );
};
