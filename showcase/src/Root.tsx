import React from "react";
import { Composition } from "remotion";
import "./styles/fonts.css";
import { ensureFontsLoaded } from "./styles/loadFonts";
import { BasitCRMShowcase } from "./compositions/BasitCRMShowcase";
import { FPS, HEIGHT, WIDTH, resolveTimeline } from "./utils/timeline";

ensureFontsLoaded();
const { totalFrames } = resolveTimeline();

export const RemotionRoot: React.FC = () => {
  return (
    <Composition
      id="BasitCRMShowcase"
      component={BasitCRMShowcase}
      durationInFrames={totalFrames}
      fps={FPS}
      width={WIDTH}
      height={HEIGHT}
    />
  );
};
