import React from "react";
import { AbsoluteFill } from "remotion";
import { TransitionSeries, linearTiming } from "@remotion/transitions";
import { fade } from "@remotion/transitions/fade";
import { SCENE_MANIFEST, TRANSITION_FRAMES } from "../utils/timeline";
import { SoundLayer } from "../components/SoundLayer";
import { IntroScene } from "../scenes/IntroScene";
import { OutroScene } from "../scenes/OutroScene";
import { HomePageScene } from "../pages/HomePageScene";
import { AgentsPageScene } from "../pages/AgentsPageScene";
import { WorkspacePageScene } from "../pages/WorkspacePageScene";
import { InventoriesPageScene } from "../pages/InventoriesPageScene";
import { WhatsAppPageScene } from "../pages/WhatsAppPageScene";
import { ClientsPageScene } from "../pages/ClientsPageScene";
import { AdminPageScene } from "../pages/AdminPageScene";
import { SettingsCoreChatScene } from "../pages/SettingsCoreChatScene";

const SCENE_COMPONENTS: Record<string, React.FC> = {
  intro: IntroScene,
  home: HomePageScene,
  agents: AgentsPageScene,
  workspace: WorkspacePageScene,
  inventories: InventoriesPageScene,
  whatsapp: WhatsAppPageScene,
  clients: ClientsPageScene,
  admin: AdminPageScene,
  "settings-assistant": SettingsCoreChatScene,
  outro: OutroScene,
};

/**
 * Data-driven master composition for بسيط CRM (Basit CRM) — 1920x1080 @ 60FPS.
 * Timeline order, durations, transitions, and sound cues are generated dynamically from SCENE_MANIFEST.
 */
export const BasitCRMShowcase: React.FC = () => {
  return (
    <AbsoluteFill style={{ backgroundColor: "#050507" }}>
      <SoundLayer />
      <TransitionSeries>
        {SCENE_MANIFEST.map((scene, idx) => {
          const Component = SCENE_COMPONENTS[scene.id];
          const isLast = idx === SCENE_MANIFEST.length - 1;
          return (
            <React.Fragment key={scene.id}>
              <TransitionSeries.Sequence durationInFrames={scene.durationInFrames}>
                <Component />
              </TransitionSeries.Sequence>
              {!isLast && (
                <TransitionSeries.Transition
                  presentation={fade()}
                  timing={linearTiming({ durationInFrames: TRANSITION_FRAMES })}
                />
              )}
            </React.Fragment>
          );
        })}
      </TransitionSeries>
    </AbsoluteFill>
  );
};
