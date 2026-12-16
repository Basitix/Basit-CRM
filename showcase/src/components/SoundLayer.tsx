import React from "react";
import { Audio, Sequence, interpolate, staticFile, useCurrentFrame } from "remotion";
import { resolveTimeline } from "../utils/timeline";

const AmbientBed: React.FC<{ totalFrames: number }> = ({ totalFrames }) => {
  const frame = useCurrentFrame();
  const vol = interpolate(
    frame,
    [0, 50, totalFrames - 90, totalFrames],
    [0, 0.72, 0.72, 0],
    { extrapolateLeft: "clamp", extrapolateRight: "clamp" }
  );
  return <Audio src={staticFile("audio/ambient.wav")} volume={vol} />;
};

/**
 * Synchronized Apple-keynote soundscape derived automatically from SCENE_MANIFEST:
 * - Warm minimal 108 BPM ambient beat bed
 * - Crisp tactile UI clicks on every simulated button press
 * - Crystalline two-tone confirmation chimes on completed actions
 * - Soft airy whooshes on every camera macro zoom AND scene transition
 */
export const SoundLayer: React.FC = () => {
  const { totalFrames, clickFrames, confirmFrames, zoomFrames, transitionFrames } = resolveTimeline();

  return (
    <>
      <AmbientBed totalFrames={totalFrames} />

      {clickFrames.map((f, idx) => (
        <Sequence key={`click-${idx}`} from={f} durationInFrames={16}>
          <Audio src={staticFile("audio/click.wav")} volume={0.78} />
        </Sequence>
      ))}

      {confirmFrames.map((f, idx) => (
        <Sequence key={`confirm-${idx}`} from={f} durationInFrames={32}>
          <Audio src={staticFile("audio/confirm.wav")} volume={0.62} />
        </Sequence>
      ))}

      {zoomFrames.map((f, idx) => (
        <Sequence key={`zoom-${idx}`} from={Math.max(0, f)} durationInFrames={30}>
          <Audio src={staticFile("audio/whoosh.wav")} volume={0.42} />
        </Sequence>
      ))}

      {transitionFrames.map((f, idx) => (
        <Sequence key={`whoosh-${idx}`} from={Math.max(0, f - 4)} durationInFrames={30}>
          <Audio src={staticFile("audio/whoosh.wav")} volume={0.36} />
        </Sequence>
      ))}
    </>
  );
};
