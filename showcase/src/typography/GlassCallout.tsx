import React from "react";
import { FONT_ARABIC } from "../styles/tokens";
import { envelope } from "../utils/easing";

export type CalloutPosition = "bottom-right" | "bottom-left" | "top-right" | "top-left";

export interface GlassCalloutProps {
  frame: number;
  enterFrame: number;
  exitFrame: number;
  tag: string;
  title: string;
  description: string;
  position?: CalloutPosition;
  accentColor?: string;
}

/**
 * Large, high-legibility glassmorphic callout badge designed to read effortlessly
 * at 1080p desktop AND downscaled mobile screens, with generous reading hold time.
 */
export const GlassCallout: React.FC<GlassCalloutProps> = ({
  frame,
  enterFrame,
  exitFrame,
  tag,
  title,
  description,
  position = "bottom-left",
  accentColor = "#7b7eff",
}) => {
  // Generous reading hold: enters slightly earlier and holds slightly longer
  const effectiveEnter = Math.max(0, enterFrame - 8);
  const effectiveExit = exitFrame + 12;
  const p = envelope(frame, effectiveEnter, 18, effectiveExit, 18);
  if (p <= 0.01) return null;

  const posStyle: React.CSSProperties = {
    position: "absolute",
    ...(position.includes("bottom") ? { bottom: 38 } : { top: 38 }),
    ...(position.includes("left") ? { left: 46 } : { right: 46 }),
  };

  return (
    <div
      dir="rtl"
      lang="ar"
      style={{
        ...posStyle,
        minWidth: 500,
        maxWidth: 680,
        padding: "24px 30px",
        borderRadius: 20,
        background: "rgba(15, 16, 22, 0.94)",
        border: "1.5px solid rgba(123, 126, 255, 0.50)",
        borderInlineStart: `5px solid ${accentColor}`,
        boxShadow: "0 24px 64px rgba(0, 0, 0, 0.68), 0 1px 0 rgba(255,255,255,0.08) inset",
        fontFamily: FONT_ARABIC,
        opacity: p,
        transform: `translate3d(0, ${((1 - p) * 16).toFixed(1)}px, 0) scale(${(0.97 + p * 0.03).toFixed(3)})`,
        zIndex: 100,
      }}
    >
      <div
        style={{
          display: "inline-flex",
          alignItems: "center",
          gap: 9,
          fontSize: 16,
          fontWeight: 600,
          color: accentColor,
          marginBottom: 8,
        }}
      >
        <span
          style={{
            width: 9,
            height: 9,
            borderRadius: "50%",
            background: accentColor,
          }}
        />
        <span>{tag}</span>
      </div>
      <div
        style={{
          fontSize: 29,
          fontWeight: 600,
          color: "#ffffff",
          lineHeight: 1.32,
          marginBottom: 8,
        }}
      >
        {title}
      </div>
      <div
        style={{
          fontSize: 20,
          fontWeight: 400,
          color: "#dedee6",
          lineHeight: 1.55,
        }}
      >
        {description}
      </div>
    </div>
  );
};
