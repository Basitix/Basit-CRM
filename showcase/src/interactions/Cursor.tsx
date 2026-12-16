import React from "react";
import { interpolate } from "remotion";
import { EASE_UI } from "../utils/easing";

export interface CursorWaypoint {
  frame: number;
  x: number;
  y: number;
  click?: boolean;
}

export interface AnimatedCursorProps {
  frame: number;
  waypoints: CursorWaypoint[];
  enterFrame?: number;
  exitFrame?: number;
}

export const AnimatedCursor: React.FC<AnimatedCursorProps> = ({
  frame,
  waypoints,
  enterFrame,
  exitFrame,
}) => {
  if (waypoints.length === 0) return null;

  const firstF = enterFrame ?? waypoints[0].frame;
  const lastF = exitFrame ?? waypoints[waypoints.length - 1].frame + 24;

  const opacityIn = interpolate(frame, [firstF - 10, firstF + 6], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: EASE_UI,
  });
  const opacityOut = interpolate(frame, [lastF - 10, lastF + 4], [1, 0], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: EASE_UI,
  });
  const opacity = Math.min(opacityIn, opacityOut);
  if (opacity <= 0.01) return null;

  let x = waypoints[0].x;
  let y = waypoints[0].y;
  for (let i = 0; i < waypoints.length - 1; i++) {
    const a = waypoints[i];
    const b = waypoints[i + 1];
    if (frame >= a.frame && frame <= b.frame) {
      const t =
        b.frame === a.frame
          ? 1
          : interpolate(frame, [a.frame, b.frame], [0, 1], {
              extrapolateLeft: "clamp",
              extrapolateRight: "clamp",
              easing: EASE_UI,
            });
      // Subtle organic arc lift along path
      const arc = Math.sin(t * Math.PI) * -12;
      x = a.x + (b.x - a.x) * t;
      y = a.y + (b.y - a.y) * t + arc;
      break;
    } else if (frame > b.frame) {
      x = b.x;
      y = b.y;
    }
  }

  // Click press compression + subtle ripple
  let pressScale = 1;
  let rippleT = -1;
  for (const wp of waypoints) {
    if (wp.click && frame >= wp.frame - 2 && frame <= wp.frame + 26) {
      if (frame <= wp.frame + 4) {
        pressScale = interpolate(frame, [wp.frame - 2, wp.frame + 4], [1, 0.86], {
          extrapolateLeft: "clamp",
          extrapolateRight: "clamp",
        });
      } else if (frame <= wp.frame + 12) {
        pressScale = interpolate(frame, [wp.frame + 4, wp.frame + 12], [0.86, 1], {
          extrapolateLeft: "clamp",
          extrapolateRight: "clamp",
          easing: EASE_UI,
        });
      }
      if (frame >= wp.frame && frame <= wp.frame + 24) {
        rippleT = interpolate(frame, [wp.frame, wp.frame + 24], [0, 1], {
          extrapolateLeft: "clamp",
          extrapolateRight: "clamp",
          easing: EASE_UI,
        });
      }
    }
  }

  return (
    <div
      style={{
        position: "absolute",
        left: 0,
        top: 0,
        transform: `translate3d(${x.toFixed(1)}px, ${y.toFixed(1)}px, 0)`,
        opacity,
        zIndex: 90,
        pointerEvents: "none",
      }}
    >
      {/* Subtle Indigo Click Ring */}
      {rippleT >= 0 && (
        <div
          style={{
            position: "absolute",
            left: -18,
            top: -18,
            width: 36,
            height: 36,
            borderRadius: "50%",
            border: "2px solid #7b7eff",
            transform: `scale(${(0.35 + rippleT * 1.15).toFixed(3)})`,
            opacity: Number((1 - rippleT).toFixed(3)),
          }}
        />
      )}
      {/* Crisp macOS Vector Pointer */}
      <svg
        width="28"
        height="32"
        viewBox="0 0 28 32"
        fill="none"
        style={{
          transform: `translate(-3px, -2px) scale(${pressScale.toFixed(3)})`,
          transformOrigin: "3px 2px",
          filter: "drop-shadow(0 4px 10px rgba(0,0,0,0.45))",
        }}
      >
        <path
          d="M3.5 2.5L3.5 24.5L9.2 19.3L13.5 28L17.1 26.2L12.8 17.6L20.5 17.2L3.5 2.5Z"
          fill="#0d0d10"
          stroke="#ffffff"
          strokeWidth="2"
          strokeLinejoin="round"
        />
      </svg>
    </div>
  );
};
