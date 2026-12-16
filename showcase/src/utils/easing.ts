import { Easing, interpolate } from "remotion";

/**
 * Mandatory Apple-style easing standards:
 * - UI reveals, drawers, headlines, callouts: cubic-bezier(0.16, 1, 0.3, 1)
 * - 2.5D camera dolly, macro zoom, perspective: cubic-bezier(0.22, 1, 0.36, 1)
 */
export const EASE_UI = Easing.bezier(0.16, 1, 0.3, 1);
export const EASE_CAMERA = Easing.bezier(0.22, 1, 0.36, 1);
export const EASE_PRESS = Easing.bezier(0.25, 0.1, 0.25, 1);

export function uiProgress(frame: number, start: number, duration: number): number {
  if (duration <= 0) return frame >= start ? 1 : 0;
  return interpolate(frame, [start, start + duration], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: EASE_UI,
  });
}

export function camProgress(frame: number, start: number, duration: number): number {
  if (duration <= 0) return frame >= start ? 1 : 0;
  return interpolate(frame, [start, start + duration], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: EASE_CAMERA,
  });
}

/**
 * Smooth in-hold-out envelope [0 -> 1 -> 1 -> 0]
 */
export function envelope(
  frame: number,
  enterStart: number,
  enterDur: number,
  exitStart: number,
  exitDur: number,
  easing = EASE_UI
): number {
  if (frame <= enterStart) return 0;
  if (frame < enterStart + enterDur) {
    return interpolate(frame, [enterStart, enterStart + enterDur], [0, 1], {
      extrapolateLeft: "clamp",
      extrapolateRight: "clamp",
      easing,
    });
  }
  if (frame <= exitStart) return 1;
  return interpolate(frame, [exitStart, exitStart + exitDur], [1, 0], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing,
  });
}

/**
 * Tactile button press curve: 1 -> 0.96 -> 1 around clickFrame
 */
export function buttonPressScale(frame: number, clickFrame: number): number {
  if (frame < clickFrame - 2 || frame > clickFrame + 14) return 1;
  if (frame <= clickFrame + 4) {
    return interpolate(frame, [clickFrame - 2, clickFrame + 4], [1, 0.96], {
      extrapolateLeft: "clamp",
      extrapolateRight: "clamp",
      easing: EASE_PRESS,
    });
  }
  return interpolate(frame, [clickFrame + 4, clickFrame + 14], [0.96, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: EASE_UI,
  });
}
