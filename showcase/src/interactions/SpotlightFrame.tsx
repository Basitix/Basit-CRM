import React from "react";
import { buttonPressScale } from "../utils/easing";

export interface SpotlightButtonProps {
  frame: number;
  clickFrame: number;
  x: number;
  y: number;
  width: number;
  height: number;
  opacity: number;
  radius?: number;
  children: React.ReactNode;
}

/**
 * Unblurred spotlighted control clone placed in Stage25D.focusLayer at exact CRM coordinates.
 * Renders crisp above the 4px blurred & dimmed background with a restrained indigo focus ring
 * and tactile scale(0.96) press feedback at clickFrame.
 */
export const SpotlightButton: React.FC<SpotlightButtonProps> = ({
  frame,
  clickFrame,
  x,
  y,
  width,
  height,
  opacity,
  radius = 8,
  children,
}) => {
  if (opacity <= 0.02) return null;
  const press = buttonPressScale(frame, clickFrame);
  const hovered = frame >= clickFrame - 16 && frame <= clickFrame + 16;

  return (
    <div
      dir="rtl"
      lang="ar"
      style={{
        position: "absolute",
        left: x,
        top: y,
        width,
        height,
        opacity,
        transform: `scale(${press.toFixed(4)})`,
        transformOrigin: "center center",
        borderRadius: radius,
        boxShadow: hovered
          ? "0 0 0 2.5px #7b7eff, 0 12px 32px rgba(0, 0, 0, 0.55)"
          : "0 0 0 1.5px rgba(123, 126, 255, 0.72), 0 10px 26px rgba(0, 0, 0, 0.45)",
        zIndex: 60,
        display: "flex",
      }}
    >
      {children}
    </div>
  );
};
