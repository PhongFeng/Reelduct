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
  resolveTheme,
} from "./components/Primitives";
import type { ManifestScene, StoryboardTheme, VideoManifest } from "./types";

const manifest = manifestJson as VideoManifest;
const rawTheme: StoryboardTheme = (storyboardJson as { theme?: StoryboardTheme }).theme || {};

const SceneView: React.FC<{
  scene: ManifestScene;
  index: number;
  total: number;
}> = ({ scene, index, total }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const resolved = resolveTheme(rawTheme);
  const progress = Math.min(1, frame / Math.max(1, scene.durationInFrames - 1));

  return (
    <StudioCanvas theme={rawTheme}>
      {scene.audioSrc ? <Audio src={staticFile(scene.audioSrc)} /> : null}

      <SceneHeader
        kicker={(storyboardJson as { subtitle?: string }).subtitle || "REELDUCT"}
        title={scene.title}
        theme={rawTheme}
        sceneIndex={index}
        totalScenes={total}
      />

      <div style={{ flex: 1, display: "flex", flexDirection: "column", justifyContent: "center", gap: 28 }}>
        {scene.metrics && scene.metrics.length > 0 && (
          <MetricGrid items={scene.metrics} theme={rawTheme} />
        )}
        {scene.bars && scene.bars.length > 0 && (
          <ProgressBarChart bars={scene.bars} theme={rawTheme} />
        )}
        {scene.steps && scene.steps.length > 0 && (
          <FlowDiagram steps={scene.steps} theme={rawTheme} />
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
                    background: resolved.surface,
                    border: `1px solid ${resolved.border}`,
                    boxShadow: resolved.isLight ? resolved.cardShadow : "none",
                    color: resolved.text,
                    fontSize: 32,
                    fontWeight: 600,
                    display: "flex",
                    alignItems: "center",
                    gap: 16,
                  }}
                >
                  <span style={{ color: resolved.accent, fontWeight: 800 }}>▸</span>
                  <span>{b}</span>
                </div>
              );
            })}
          </div>
        )}
      </div>

      <SubtitleBar text={scene.narration} theme={rawTheme} progress={progress} />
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
