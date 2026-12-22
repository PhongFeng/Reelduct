import React from "react";
import { Audio, Series, interpolate, spring, staticFile, useCurrentFrame, useVideoConfig } from "remotion";
import manifestJson from "../public/manifest.json";
import storyboardJson from "../storyboard.json";
import {
  CodeWindow,
  FlowDiagram,
  MetricGrid,
  ProgressBarChart,
  SceneHeader,
  StudioCanvas,
  SubtitleBar,
} from "./components/Primitives";
import type { ManifestScene, StoryboardTheme, VideoManifest } from "./types";

const manifest = manifestJson as VideoManifest;
const theme: StoryboardTheme = (storyboardJson as { theme?: StoryboardTheme }).theme || {};

const SceneView: React.FC<{
  scene: ManifestScene;
  index: number;
  total: number;
}> = ({ scene, index, total }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const accent = theme.accent || "#38bdf8";
  const secondary = theme.secondary || "#10b981";
  const progress = Math.min(1, frame / Math.max(1, scene.durationInFrames - 1));

  return (
    <StudioCanvas bg={theme.bg || "#070b14"} accent={accent} secondary={secondary}>
      {scene.audioSrc ? <Audio src={staticFile(scene.audioSrc)} /> : null}

      <SceneHeader
        kicker={(storyboardJson as { subtitle?: string }).subtitle || "REELDUCT PROGRAMMATIC ENGINE"}
        title={scene.title}
        accent={accent}
        sceneIndex={index}
        totalScenes={total}
      />

      <div style={{ flex: 1, display: "flex", flexDirection: "column", justifyContent: "center", gap: 28 }}>
        {scene.metrics && scene.metrics.length > 0 && (
          <MetricGrid items={scene.metrics} accent={accent} />
        )}
        {scene.bars && scene.bars.length > 0 && (
          <ProgressBarChart bars={scene.bars} accent={accent} secondary={secondary} />
        )}
        {scene.steps && scene.steps.length > 0 && (
          <FlowDiagram steps={scene.steps} accent={accent} />
        )}
        {scene.code && <CodeWindow title={scene.code.title} content={scene.code.content} />}
        {scene.bullets && scene.bullets.length > 0 && (
          <div style={{ display: "flex", flexDirection: "column", gap: 18 }}>
            {scene.bullets.map((b, idx) => {
              const s = spring({ frame: Math.max(0, frame - idx * 8), fps, config: { damping: 17 } });
              return (
                <div
                  key={b}
                  style={{
                    opacity: s,
                    transform: `translateX(${interpolate(s, [0, 1], [-24, 0])}px)`,
                    padding: "20px 26px",
                    borderRadius: 16,
                    background: "rgba(17, 24, 39, 0.78)",
                    border: "1px solid rgba(255,255,255,0.12)",
                    fontSize: 32,
                    fontWeight: 600,
                    display: "flex",
                    alignItems: "center",
                    gap: 16,
                  }}
                >
                  <span style={{ color: accent, fontWeight: 800 }}>▸</span>
                  <span>{b}</span>
                </div>
              );
            })}
          </div>
        )}
      </div>

      <SubtitleBar text={scene.narration} accent={accent} progress={progress} />
    </StudioCanvas>
  );
};

export const ReelductVideo: React.FC = () => {
  return (
    <Series>
      {manifest.scenes.map((scene, idx) => (
        <Series.Sequence key={scene.id} durationInFrames={scene.durationInFrames}>
          <SceneView scene={scene} index={idx} total={manifest.scenes.length} />
        </Series.Sequence>
      ))}
    </Series>
  );
};
