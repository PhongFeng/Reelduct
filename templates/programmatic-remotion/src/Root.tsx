import React from "react";
import { Composition } from "remotion";
import manifestJson from "../public/manifest.json";
import { ReelductVideo } from "./Video";
import type { VideoManifest } from "./types";

const manifest = manifestJson as VideoManifest;

export const RemotionRoot: React.FC = () => {
  return (
    <Composition
      id="ReelductVideo"
      component={ReelductVideo}
      durationInFrames={Math.max(30, manifest.totalDurationInFrames || 150)}
      fps={manifest.fps || 30}
      width={manifest.width || 1920}
      height={manifest.height || 1080}
    />
  );
};
