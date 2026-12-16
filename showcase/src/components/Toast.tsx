import React from "react";
import { FONT_ARABIC } from "../styles/tokens";
import { envelope } from "../utils/easing";
import { CrmIcon } from "./Icons";

export interface CrmToastProps {
  frame: number;
  enterFrame: number;
  exitFrame: number;
  message: string;
  tone?: "success" | "accent" | "warning";
}

export const CrmToast: React.FC<CrmToastProps> = ({
  frame,
  enterFrame,
  exitFrame,
  message,
  tone = "success",
}) => {
  const p = envelope(frame, enterFrame, 16, exitFrame, 16);
  if (p <= 0.01) return null;

  const color =
    tone === "success" ? "#6ec2a1" : tone === "warning" ? "#dfb16b" : "#7b7eff";

  return (
    <div
      dir="rtl"
      lang="ar"
      style={{
        position: "absolute",
        bottom: 24,
        left: "50%",
        transform: `translate3d(-50%, ${((1 - p) * 18).toFixed(1)}px, 0)`,
        opacity: p,
        display: "inline-flex",
        alignItems: "center",
        gap: 10,
        padding: "10px 18px",
        borderRadius: 12,
        background: "#1b1b1f",
        border: `1px solid ${tone === "success" ? "rgba(76, 169, 134, 0.45)" : "rgba(123, 126, 255, 0.45)"}`,
        color: "#fafafa",
        fontFamily: FONT_ARABIC,
        fontSize: 13.5,
        fontWeight: 500,
        boxShadow: "0 12px 32px rgba(0,0,0,0.48)",
        zIndex: 85,
        whiteSpace: "nowrap",
      }}
    >
      <CrmIcon name="check" size={16} color={color} strokeWidth={2.2} />
      <span>{message}</span>
    </div>
  );
};
