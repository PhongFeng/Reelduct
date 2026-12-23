---
name: reelduct-native-video
description: >-
  Orchestrate native multimodal video shot generation for Reelduct workspaces using Qoder CN CLI's
  built-in VideoGen, VideoGenRetrieve, and ImageGen tools, saving local MP4 clips and a structured
  generation_manifest.json for deterministic FFmpeg assembly.
---

# Reelduct Native Multimodal Video Production Skill

Use this skill ONLY during **Stage 2 (Approved Render)** of a Reelduct `native_multimodal` workspace.
NEVER call `VideoGen` or `ImageGen` during Stage 1 (script planning).

## Workspace Contract

1. Read `storyboard.json` (director-approved and locked) and `project.config.json`.
2. Ensure directories `clips/` and `assets/` exist inside the workspace.
3. For each shot in `storyboard.json.scenes`:
   - Respect `id` (e.g. `shot_01`), `mode` (`text_to_video`, `first_frame_to_video`, `reference_to_video`), `duration_seconds` (clamped to `[2, 30]`), `video_prompt`, and target `size` from `project.config.json` (`1280x720`, `1920x1080`, `720x1280`, `1080x1920`, `720P`, or `1080P`).
   - If the storyboard enables `continuity_anchor` (or a shot uses `first_frame_to_video` / `reference_to_video` without an existing image):
     - Call `ImageGen` once to create a clean reference/keyframe image, copy it to `assets/<shot_id>_ref.png`, and pass its absolute local path in `media.first_frame` or `media.references`.
   - Call `VideoGen` with:
     - `name`: `<shot_id>`
     - `mode`: shot's mode (`text_to_video` when no media is passed!)
     - `prompt`: rich visual + camera motion + lighting + audio/ambience description from `video_prompt` (and `audio_cue` if `native_audio` is enabled).
     - `size`: target size enum supported by `VideoGen`.
     - `duration_seconds`: integer between `2` and `30`.
     - **Model parameter rule**: If your `VideoGen` tool schema declares a `model` parameter, pass `project.config.json`'s `qoderVideoModel` (`video_happywan`, `video_happywan_prime`, `video_wan`, or `video_wan_prime`). If your `VideoGen` tool schema does NOT declare `model`, omit `model` completely so validation never fails.
4. Immediately write/update `generation_manifest.json` after submitting each shot with:
   ```json
   {
     "provider": "qoder_agent",
     "requested_model": "happywan",
     "shots": [
       {
         "shot_id": "shot_01",
         "video_id": "<returned video_id if any>",
         "status": "submitted | downloaded | failed",
         "video_url": "<signed url if ready>",
         "local_path": "clips/shot_01.mp4",
         "duration_seconds": 5
       }
     ]
   }
   ```
5. When `VideoGen` returns a local file path or signed URL (either directly, via task-notification, or via `VideoGenRetrieve(video_id=...)`):
   - Download or copy the video to `clips/<shot_id>.mp4` (using `curl -fsSL "<url>" -o "clips/<shot_id>.mp4"`).
   - Verify the file is non-empty (`> 10 KB`).
   - Update `generation_manifest.json` marking `status: "downloaded"` and `local_path: "clips/<shot_id>.mp4"`.
6. Do NOT attempt to upload files to remote servers. Reelduct's local FFmpeg assembler will handle final scaling, audio normalization, multi-shot concatenation, QC, and upload once all `clips/<shot_id>.mp4` are saved.
