import React from "react";
import { interpolate } from "remotion";
import { EASE_CAMERA } from "../utils/easing";

export interface CameraKeyframe {
  frame: number;
  zoom: number;       // 1.16..1.28 = readable establishing; 1.45..1.85 = macro spotlight
  focusX: number;     // 0..1440 inside CRM window coordinate space (720 = center)
  focusY: number;     // 0..860 inside CRM window coordinate space (430 = center)
  rotateX?: number;   // deg (gentle 2.5D establishing depth, <= 2.5deg for readability)
  rotateY?: number;   // deg
  yOffset?: number;   // px vertical shift on 1920x1080 stage
}

export const CRM_W = 1440;
export const CRM_H = 860;
export const STAGE_W = 1920;
export const STAGE_H = 1080;

function sampleKeyframes(frame: number, keyframes: CameraKeyframe[]) {
  if (keyframes.length === 0) {
    return { zoom: 1.18, focusX: CRM_W / 2, focusY: CRM_H / 2, rotateX: 0, rotateY: 0, yOffset: 24 };
  }
  if (frame <= keyframes[0].frame) {
    const k = keyframes[0];
    return {
      zoom: k.zoom,
      focusX: k.focusX,
      focusY: k.focusY,
      rotateX: k.rotateX ?? 0,
      rotateY: k.rotateY ?? 0,
      yOffset: k.yOffset ?? 24,
    };
  }
  const last = keyframes[keyframes.length - 1];
  if (frame >= last.frame) {
    return {
      zoom: last.zoom,
      focusX: last.focusX,
      focusY: last.focusY,
      rotateX: last.rotateX ?? 0,
      rotateY: last.rotateY ?? 0,
      yOffset: last.yOffset ?? 24,
    };
  }

  for (let i = 0; i < keyframes.length - 1; i++) {
    const a = keyframes[i];
    const b = keyframes[i + 1];
    if (frame >= a.frame && frame <= b.frame) {
      const t =
        b.frame === a.frame
          ? 1
          : interpolate(frame, [a.frame, b.frame], [0, 1], {
              extrapolateLeft: "clamp",
              extrapolateRight: "clamp",
              easing: EASE_CAMERA,
            });
      return {
        zoom: a.zoom + (b.zoom - a.zoom) * t,
        focusX: a.focusX + (b.focusX - a.focusX) * t,
        focusY: a.focusY + (b.focusY - a.focusY) * t,
        rotateX: (a.rotateX ?? 0) + ((b.rotateX ?? 0) - (a.rotateX ?? 0)) * t,
        rotateY: (a.rotateY ?? 0) + ((b.rotateY ?? 0) - (a.rotateY ?? 0)) * t,
        yOffset: (a.yOffset ?? 24) + ((b.yOffset ?? 24) - (a.yOffset ?? 24)) * t,
      };
    }
  }
  return { zoom: 1.18, focusX: CRM_W / 2, focusY: CRM_H / 2, rotateX: 0, rotateY: 0, yOffset: 24 };
}

export interface Stage25DProps {
  frame: number;
  keyframes: CameraKeyframe[];
  /** 0..1 isolation intensity: subtle dim (24%) + light blur(1.6px) keeps surrounding UI readable */
  isolate?: number;
  /** Optional light studio backdrop override (0..1 blend for smooth theme transitions) */
  lightStageBlend?: number;
  /** Optional smooth dip-to-dark veil (0..1) for seamless theme switches */
  transitionVeil?: number;
  /** Base CRM UI */
  children: React.ReactNode;
  /** Unblurred spotlighted UI (target control clone, opened modal/drawer, cursor) in CRM 1440x860 coords */
  focusLayer?: React.ReactNode;
  /** Fixed HUD overlays in 1920x1080 screen space (kinetic page headline, glassmorphic callout) */
  hudLayer?: React.ReactNode;
}

export const Stage25D: React.FC<Stage25DProps> = ({
  frame,
  keyframes,
  isolate = 0,
  lightStageBlend = 0,
  transitionVeil = 0,
  children,
  focusLayer,
  hudLayer,
}) => {
  const cam = sampleKeyframes(frame, keyframes);

  // Pan so (cam.focusX, cam.focusY) stays nicely framed inside 1920x1080
  const baseLeft = (STAGE_W - CRM_W) / 2;
  const baseTop = (STAGE_H - CRM_H) / 2 + cam.yOffset;
  const dx = (CRM_W / 2 - cam.focusX) * (cam.zoom - 1) * 0.90;
  const dy = (CRM_H / 2 - cam.focusY) * (cam.zoom - 1) * 0.86;

  // Restrained blur (max 1.6px) & light dimming (max 0.24) so surrounding context remains legible
  const blurPx = isolate > 0.03 ? Number((isolate * 1.6).toFixed(2)) : 0;
  const dimAlpha = isolate > 0.01 ? Number((isolate * 0.24).toFixed(3)) : 0;
  const isLight = lightStageBlend > 0.5;

  return (
    <div
      style={{
        position: "relative",
        width: STAGE_W,
        height: STAGE_H,
        overflow: "hidden",
        background:
          "radial-gradient(120% 95% at 50% -10%, #191b2b 0%, #0e0f14 55%, #09090d 100%)",
      }}
    >
      {/* Soft warm-stone light backdrop crossfade layer (never harsh blinding white) */}
      {lightStageBlend > 0.01 && (
        <div
          style={{
            position: "absolute",
            inset: 0,
            background: "radial-gradient(120% 90% at 50% 0%, #dcdcd7 0%, #cbc9c2 100%)",
            opacity: lightStageBlend,
            pointerEvents: "none",
          }}
        />
      )}

      {/* Subtle architectural hairline grid in background */}
      <div
        style={{
          position: "absolute",
          inset: 0,
          backgroundImage: isLight
            ? "linear-gradient(rgba(10,10,10,0.035) 1px, transparent 1px), linear-gradient(90deg, rgba(10,10,10,0.035) 1px, transparent 1px)"
            : "linear-gradient(rgba(255,255,255,0.028) 1px, transparent 1px), linear-gradient(90deg, rgba(255,255,255,0.028) 1px, transparent 1px)",
          backgroundSize: "96px 96px",
          pointerEvents: "none",
        }}
      />

      {/* 2.5D Perspective Camera Rig */}
      <div
        style={{
          position: "absolute",
          left: baseLeft,
          top: baseTop,
          width: CRM_W,
          height: CRM_H,
          perspective: 2000,
          transformStyle: "preserve-3d",
        }}
      >
        <div
          style={{
            position: "relative",
            width: CRM_W,
            height: CRM_H,
            borderRadius: 18,
            overflow: "hidden",
            transformOrigin: `${cam.focusX}px ${cam.focusY}px`,
            transform: `translate3d(${dx.toFixed(2)}px, ${dy.toFixed(2)}px, 0px) scale(${cam.zoom.toFixed(4)}) rotateX(${cam.rotateX.toFixed(3)}deg) rotateY(${cam.rotateY.toFixed(3)}deg)`,
            border: isLight ? "1px solid #c9c9c3" : "1px solid #353542",
            boxShadow: isLight
              ? "0 36px 90px rgba(0, 0, 0, 0.16), 0 0 0 1px rgba(255,255,255,0.5) inset"
              : "0 44px 110px rgba(0, 0, 0, 0.65), 0 1px 0 rgba(255, 255, 255, 0.10) inset",
            background: isLight ? "#f7f7f5" : "#0e0e11",
          }}
        >
          {/* Base CRM Layer (light subtle blur & dim during spotlight isolation so UI stays legible) */}
          <div
            style={{
              position: "absolute",
              inset: 0,
              filter: blurPx > 0 ? `blur(${blurPx}px)` : "none",
              willChange: blurPx > 0 ? "filter" : "auto",
            }}
          >
            {children}
          </div>

          {/* Subtle Dimming Scrim between base UI and crisp spotlighted target */}
          {dimAlpha > 0 && (
            <div
              style={{
                position: "absolute",
                inset: 0,
                backgroundColor: `rgba(6, 7, 12, ${dimAlpha})`,
                pointerEvents: "none",
              }}
            />
          )}

          {/* Crisp Unblurred Spotlight Target, Result Modal/Drawer & Cursor Layer */}
          {focusLayer && (
            <div style={{ position: "absolute", inset: 0, pointerEvents: "none" }}>
              {focusLayer}
            </div>
          )}
        </div>
      </div>

      {/* Smooth Dip-to-Dark Veil (used for silky, non-jarring theme switches) */}
      {transitionVeil > 0.01 && (
        <div
          style={{
            position: "absolute",
            inset: 0,
            backgroundColor: `rgba(8, 9, 13, ${transitionVeil.toFixed(3)})`,
            pointerEvents: "none",
            zIndex: 92,
          }}
        />
      )}

      {/* Screen-Space HUD Layer (Kinetic Headlines & Glassmorphic Callouts) */}
      {hudLayer && (
        <div style={{ position: "absolute", inset: 0, pointerEvents: "none", zIndex: 95 }}>
          {hudLayer}
        </div>
      )}
    </div>
  );
};
