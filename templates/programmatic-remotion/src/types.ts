export interface ManifestScene {
  id: string;
  title: string;
  narration: string;
  voice?: string;
  language?: string;
  audioSrc: string;
  audioDurationSec: number;
  pauseAfterSec: number;
  startFrame: number;
  durationInFrames: number;
  bullets?: string[];
  metrics?: Array<{ label: string; value: string; delta?: string }>;
  bars?: Array<{ label: string; value: number; unit?: string; highlight?: boolean }>;
  steps?: string[];
  code?: { title?: string; content: string };
  visual?: Record<string, unknown>;
}

export interface VideoManifest {
  fps: number;
  width: number;
  height: number;
  totalDurationSec: number;
  totalDurationInFrames: number;
  scenes: ManifestScene[];
}

export interface StoryboardTheme {
  bg?: string;
  surface?: string;
  accent?: string;
  secondary?: string;
  text?: string;
  muted?: string;
}
