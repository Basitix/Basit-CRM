import React from "react";

/**
 * CoreBrain synaptic indicator (monochrome idle + vivid #ff7a18 active pulse),
 * faithfully adapted from core/corebrain/corebrain.css & corebrain.js
 */
export const CoreBrainSvg: React.FC<{
  active?: boolean;
  pulse?: number; // 0..1
  size?: number;
}> = ({ active = false, pulse = 0, size = 28 }) => {
  const stroke = active ? "#ff7a18" : "#565f70";
  const node = active ? "#ffb347" : "#6f788c";
  const ringOpacity = active ? 0.35 + 0.45 * Math.sin(pulse * Math.PI) : 0;

  return (
    <svg
      width={size}
      height={Math.round(size * 0.82)}
      viewBox="0 0 36 28"
      fill="none"
      style={{ display: "block", flexShrink: 0 }}
    >
      <g stroke={stroke} strokeWidth={1.1} strokeLinecap="round">
        <path d="M9 14 L18 7 L27 14 L18 21 Z" opacity={0.85} />
        <path d="M18 7 L18 21" opacity={0.55} />
        <path d="M9 14 L27 14" opacity={0.55} />
        <path d="M4 10 L9 14 L4 18" opacity={0.45} />
        <path d="M32 10 L27 14 L32 18" opacity={0.45} />
      </g>
      {active && (
        <circle
          cx={18}
          cy={14}
          r={4.5 + pulse * 3}
          stroke="#ff7a18"
          strokeWidth={1.2}
          opacity={ringOpacity}
        />
      )}
      <circle cx={18} cy={7} r={1.8} fill={node} />
      <circle cx={9} cy={14} r={1.8} fill={node} />
      <circle cx={27} cy={14} r={1.8} fill={node} />
      <circle cx={18} cy={21} r={1.8} fill={node} />
      <circle cx={18} cy={14} r={2.2} fill={active ? "#ff7a18" : node} />
    </svg>
  );
};
