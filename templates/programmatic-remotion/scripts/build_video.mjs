#!/usr/bin/env node
/**
 * Build pipeline: TypeScript check -> Remotion headless render -> FFmpeg loudnorm/faststart -> Poster & QC JSON.
 */
import fs from "node:fs";
import path from "node:path";
import { execFileSync, spawnSync } from "node:child_process";

const cwd = process.cwd();
const outDir = path.join(cwd, "out");
const rawMp4 = path.join(outDir, "raw.mp4");
const finalMp4 = path.join(outDir, "final.mp4");
const posterJpg = path.join(outDir, "poster.jpg");
const manifestPath = path.join(cwd, "public", "manifest.json");

fs.mkdirSync(outDir, { recursive: true });

function runStep(label, cmd, args) {
  console.log(`[build] ${label}: ${cmd} ${args.join(" ")}`);
  const res = spawnSync(cmd, args, {
    cwd,
    stdio: "inherit",
    env: process.env,
  });
  if (res.status !== 0) {
    console.error(`[build] FAILED at step "${label}" (exit=${res.status})`);
    process.exit(res.status || 1);
  }
}

// 1. Ensure manifest exists (synthesize TTS automatically if missing audio)
if (!fs.existsSync(manifestPath)) {
  runStep("TTS Synthesis", "node", ["scripts/tts.mjs"]);
} else {
  const m = JSON.parse(fs.readFileSync(manifestPath, "utf-8"));
  const missingAudio = (m.scenes || []).some(
    (s) => s.narration && (!s.audioSrc || !fs.existsSync(path.join(cwd, "public", s.audioSrc)))
  );
  if (missingAudio) {
    runStep("TTS Synthesis (missing audio)", "node", ["scripts/tts.mjs"]);
  }
}

// 2. TypeScript typecheck
const tscBin = path.join(cwd, "node_modules", ".bin", "tsc");
runStep("TypeScript Check", fs.existsSync(tscBin) ? tscBin : "npx", ["--noEmit"]);

// 3. Remotion headless render
const remotionBin = path.join(cwd, "node_modules", ".bin", "remotion");
const renderArgs = [
  "render",
  "src/index.ts",
  "ReelductVideo",
  rawMp4,
  "--codec=h264",
  "--pixel-format=yuv420p",
  "--audio-codec=aac",
  "--overwrite",
];
if (fs.existsSync(remotionBin)) {
  runStep("Remotion Render", remotionBin, renderArgs);
} else {
  runStep("Remotion Render", "npx", ["remotion", ...renderArgs]);
}

// 4. Probe streams on raw.mp4
const probeRaw = JSON.parse(
  execFileSync("ffprobe", ["-v", "error", "-show_format", "-show_streams", "-of", "json", rawMp4], {
    encoding: "utf-8",
  })
);
const vStream = (probeRaw.streams || []).find((s) => s.codec_type === "video");
const hasAudio = (probeRaw.streams || []).some((s) => s.codec_type === "audio");
const durationSec = Number.parseFloat(probeRaw.format?.duration || "0") || 0;
const needsPixFmtFix = vStream && vStream.pix_fmt && vStream.pix_fmt !== "yuv420p";

const videoArgs = needsPixFmtFix
  ? ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-color_range", "tv", "-crf", "18", "-preset", "veryfast"]
  : ["-c:v", "copy"];

// 5. FFmpeg mastering: loudness normalize audio to -16 LUFS + faststart for instant browser streaming
if (hasAudio) {
  runStep("FFmpeg Mastering (loudnorm + faststart)", "ffmpeg", [
    "-y",
    "-i",
    rawMp4,
    ...videoArgs,
    "-af",
    "loudnorm=I=-16:TP=-1.5:LRA=11",
    "-c:a",
    "aac",
    "-b:a",
    "192k",
    "-ar",
    "48000",
    "-movflags",
    "+faststart",
    finalMp4,
  ]);
} else {
  runStep("FFmpeg Faststart Remux", "ffmpeg", [
    "-y",
    "-i",
    rawMp4,
    ...videoArgs,
    "-movflags",
    "+faststart",
    finalMp4,
  ]);
}

// 6. Extract poster thumbnail around 18% into the video (title / key visual frame)
const posterAt = Math.min(Math.max(durationSec * 0.18, 0.5), Math.max(0.5, durationSec - 0.5));
runStep("Extract Poster Frame", "ffmpeg", [
  "-y",
  "-ss",
  posterAt.toFixed(2),
  "-i",
  finalMp4,
  "-vframes",
  "1",
  "-q:v",
  "2",
  posterJpg,
]);

// Remove intermediate raw.mp4 to save disk space
try {
  fs.unlinkSync(rawMp4);
} catch {
  // ignore
}

console.log(`[build] SUCCESS: ${finalMp4} (${durationSec.toFixed(2)}s) & ${posterJpg}`);
