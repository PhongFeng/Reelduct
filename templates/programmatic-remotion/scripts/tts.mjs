#!/usr/bin/env node
/**
 * Synthesize per-scene narration using local MLX Qwen3-TTS HTTP service
 * and generate public/manifest.json with exact audio-driven frame timings.
 */
import fs from "node:fs";
import path from "node:path";
import { execFileSync } from "node:child_process";

const cwd = process.cwd();
const ttsUrl = (process.env.REELDUCT_TTS_URL || "http://127.0.0.1:8791").replace(/\/$/, "");
const configPath = path.join(cwd, "project.config.json");
const storyboardPath = path.join(cwd, "storyboard.json");
const publicDir = path.join(cwd, "public");
const audioDir = path.join(publicDir, "audio");
const manifestPath = path.join(publicDir, "manifest.json");

if (!fs.existsSync(storyboardPath)) {
  console.error("[tts] storyboard.json not found in workspace");
  process.exit(1);
}

const projConfig = fs.existsSync(configPath)
  ? JSON.parse(fs.readFileSync(configPath, "utf-8"))
  : { width: 1920, height: 1080, fps: 30, voice: "Vivian", language: "Chinese", voiceInstruct: "" };

const storyboard = JSON.parse(fs.readFileSync(storyboardPath, "utf-8"));
const scenes = Array.isArray(storyboard.scenes) ? storyboard.scenes : [];
if (scenes.length === 0) {
  console.error("[tts] storyboard.json contains no scenes");
  process.exit(1);
}

fs.mkdirSync(audioDir, { recursive: true });

function probeDurationSec(filePath) {
  try {
    const out = execFileSync(
      "ffprobe",
      ["-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", filePath],
      { encoding: "utf-8" }
    ).trim();
    const val = Number.parseFloat(out);
    if (Number.isFinite(val) && val > 0) return val;
  } catch {
    // fallback to TTS service duration
  }
  return 0;
}

const fps = Number(projConfig.fps || 30);
const width = Number(projConfig.width || 1920);
const height = Number(projConfig.height || 1080);

const manifestScenes = [];
let cursorFrame = 0;

for (let i = 0; i < scenes.length; i++) {
  const sc = scenes[i];
  const sceneId = String(sc.id || `scene_${String(i + 1).padStart(2, "0")}`).replace(/[^a-zA-Z0-9_-]/g, "_");
  const narration = String(sc.narration || "").trim();
  const speaker = String(sc.voice || projConfig.voice || "Vivian");
  const language = String(sc.language || projConfig.language || "Chinese");
  const instruct = String(sc.instruct ?? projConfig.voiceInstruct ?? "");
  const pauseAfterSec = Number.isFinite(Number(sc.pauseAfterSec)) ? Math.max(0.15, Number(sc.pauseAfterSec)) : 0.4;

  let audioRel = "";
  let audioDurationSec = Number(sc.durationSec || 3.0);

  if (narration.length > 0) {
    const wavDest = path.join(audioDir, `${sceneId}.wav`);
    console.log(`[tts] (${i + 1}/${scenes.length}) synthesizing ${sceneId} (${speaker}, ${narration.length} chars)...`);
    const resp = await fetch(`${ttsUrl}/v1/synthesize`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        text: narration,
        speaker,
        language,
        instruct,
        output_path: wavDest,
      }),
    });
    if (!resp.ok) {
      const errText = await resp.text();
      console.error(`[tts] synthesis failed for ${sceneId}: HTTP ${resp.status} ${errText}`);
      process.exit(1);
    }
    const payload = await resp.json();
    const probed = probeDurationSec(wavDest);
    audioDurationSec = probed > 0 ? probed : Number(payload.duration_sec || 3.0);
    audioRel = `audio/${sceneId}.wav`;
    console.log(
      `[tts] (${i + 1}/${scenes.length}) ${sceneId} ready: ${audioDurationSec.toFixed(2)}s (${payload.cached ? "cached" : "generated"})`
    );
  }

  const totalSceneSec = audioDurationSec + pauseAfterSec;
  const durationInFrames = Math.max(Math.ceil(totalSceneSec * fps), Math.round(fps * 1.5));

  manifestScenes.push({
    ...sc,
    id: sceneId,
    narration,
    voice: speaker,
    language,
    audioSrc: audioRel,
    audioDurationSec: Number(audioDurationSec.toFixed(3)),
    pauseAfterSec,
    startFrame: cursorFrame,
    durationInFrames,
  });

  cursorFrame += durationInFrames;
}

const manifest = {
  fps,
  width,
  height,
  totalDurationSec: Number((cursorFrame / fps).toFixed(3)),
  totalDurationInFrames: Math.max(cursorFrame, fps * 2),
  scenes: manifestScenes,
};

fs.writeFileSync(manifestPath, JSON.stringify(manifest, null, 2), "utf-8");
console.log(`[tts] manifest written: ${manifestScenes.length} scenes, ${manifest.totalDurationSec}s (${manifest.totalDurationInFrames} frames @ ${fps}fps)`);
