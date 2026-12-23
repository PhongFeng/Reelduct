"""Deterministic FFmpeg multi-shot video assembler for Native Multimodal Generation."""
from __future__ import annotations

import asyncio
import json
import subprocess
from pathlib import Path
from typing import Any

import httpx

from reelduct.agent.engines.base import EmitFn
from reelduct.core.models import ASPECT_RATIOS


def _probe_media(path: Path, env: dict[str, str]) -> dict[str, Any]:
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_format",
        "-show_streams",
        "-of",
        "json",
        str(path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=30, check=False)
    if res.returncode != 0:
        raise RuntimeError(f"ffprobe failed for {path.name}: {res.stderr[:300]}")
    data = json.loads(res.stdout or "{}")
    streams = data.get("streams") or []
    v_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    a_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)
    fmt = data.get("format") or {}
    dur = float(fmt.get("duration") or (v_stream or {}).get("duration") or 0.0)
    return {
        "duration_sec": dur,
        "has_video": v_stream is not None,
        "has_audio": a_stream is not None,
        "width": int((v_stream or {}).get("width") or 0),
        "height": int((v_stream or {}).get("height") or 0),
    }


def _target_dimensions(aspect_ratio: str, resolution: str) -> tuple[int, int]:
    spec = ASPECT_RATIOS.get(aspect_ratio)  # type: ignore[arg-type]
    if resolution.upper() == "720P":
        if aspect_ratio == "9:16":
            return 720, 1280
        if aspect_ratio == "3:4":
            return 720, 960
        return 1280, 720
    if spec:
        return spec.width, spec.height
    return 1920, 1080


async def _run_ffmpeg(cmd: list[str], env: dict[str, str], cancel_event: asyncio.Event | None = None) -> None:
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env=env,
    )
    try:
        while proc.returncode is None:
            if cancel_event and cancel_event.is_set():
                proc.terminate()
                raise asyncio.CancelledError("Cancelled during FFmpeg assembly")
            try:
                await asyncio.wait_for(proc.wait(), timeout=0.5)
            except asyncio.TimeoutError:
                continue
    finally:
        if proc.returncode is None:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
    _, stderr = await proc.communicate()
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg failed (exit {proc.returncode}): {stderr.decode('utf-8', errors='replace')[-500:]}")


async def _synthesize_tts_overlay(
    *,
    text: str,
    speaker: str,
    language: str,
    tts_url: str,
    dest_wav: Path,
    seed: int,
) -> Path | None:
    if not text.strip():
        return None
    async with httpx.AsyncClient(timeout=90.0, trust_env=False) as client:
        resp = await client.post(
            f"{tts_url.rstrip('/')}/v1/synthesize",
            json={
                "text": text.strip(),
                "speaker": speaker or "Vivian",
                "language": language or "Chinese",
                "seed": seed,
                "output_path": str(dest_wav),
            },
        )
        resp.raise_for_status()
    return dest_wav if dest_wav.is_file() else None


async def assemble_native_video(
    *,
    clips: list[tuple[dict[str, Any], Path]],
    output_mp4: Path,
    poster_jpg: Path,
    aspect_ratio: str,
    resolution: str,
    audio_mode: str,
    voice: str,
    language: str,
    tts_url: str,
    work_dir: Path,
    env: dict[str, str],
    emit: EmitFn | None = None,
    cancel_event: asyncio.Event | None = None,
) -> dict[str, Any]:
    """Normalize resolution/fps/pixel_format/audio across 1..N generated shots and mux final MP4."""
    if not clips:
        raise RuntimeError("没有任何可用镜头片段可供组装")

    target_w, target_h = _target_dimensions(aspect_ratio, resolution)
    norm_dir = work_dir / "normalized"
    norm_dir.mkdir(parents=True, exist_ok=True)
    output_mp4.parent.mkdir(parents=True, exist_ok=True)

    normalized_paths: list[Path] = []
    clip_reports: list[dict[str, Any]] = []

    if emit:
        await emit(
            "rendering",
            "render",
            "组装与标准化原生镜头",
            f"共 {len(clips)} 个镜头 · 目标 {target_w}x{target_h} · 音频模式 {audio_mode}",
            0.80,
            None,
        )

    for idx, (scene, src_path) in enumerate(clips, start=1):
        if not src_path.is_file() or src_path.stat().st_size < 1024:
            raise RuntimeError(f"镜头文件缺失或损坏: {src_path}")

        info = _probe_media(src_path, env)
        if not info["has_video"]:
            raise RuntimeError(f"镜头 {src_path.name} 不包含视频流")

        norm_mp4 = norm_dir / f"norm_{idx:02d}.mp4"
        # Scale and center-crop to exact target WxH with clean yuv420p and 24fps
        vf = (
            f"scale={target_w}:{target_h}:force_original_aspect_ratio=increase,"
            f"crop={target_w}:{target_h},fps=24,format=yuv420p,setsar=1"
        )

        tts_wav: Path | None = None
        if audio_mode == "tts_voiceover":
            narration = str(scene.get("narration") or "").strip()
            if narration:
                try:
                    tts_wav = await _synthesize_tts_overlay(
                        text=narration,
                        speaker=str(scene.get("voice") or voice or "Vivian"),
                        language=str(scene.get("language") or language or "Chinese"),
                        tts_url=tts_url,
                        dest_wav=norm_dir / f"tts_{idx:02d}.wav",
                        seed=4200 + idx,
                    )
                except Exception:
                    tts_wav = None

        cmd: list[str] = ["ffmpeg", "-y", "-i", str(src_path)]

        if tts_wav is not None:
            cmd.extend(["-i", str(tts_wav)])
            if info["has_audio"]:
                # Duck native ambient audio lightly under studio voiceover
                cmd.extend(
                    [
                        "-filter_complex",
                        f"[0:v]{vf}[v];[0:a]volume=0.25,aresample=48000[bg];[1:a]highpass=f=70,loudnorm=I=-16:TP=-1.5:LRA=9,aresample=48000[vo];[bg][vo]amix=inputs=2:duration=first:dropout_transition=2[a]",
                        "-map",
                        "[v]",
                        "-map",
                        "[a]",
                    ]
                )
            else:
                cmd.extend(
                    [
                        "-filter_complex",
                        f"[0:v]{vf}[v];[1:a]highpass=f=70,loudnorm=I=-16:TP=-1.5:LRA=9,aresample=48000,apad[a]",
                        "-map",
                        "[v]",
                        "-map",
                        "[a]",
                        "-shortest",
                    ]
                )
        elif audio_mode == "native_audio" and info["has_audio"]:
            cmd.extend(
                [
                    "-vf",
                    vf,
                    "-af",
                    "loudnorm=I=-16:TP=-1.5:LRA=9,aresample=48000",
                    "-map",
                    "0:v:0",
                    "-map",
                    "0:a:0",
                ]
            )
        else:
            # Generate compliant silent AAC track when source has no audio or silent mode requested
            cmd.extend(
                [
                    "-f",
                    "lavfi",
                    "-i",
                    "anullsrc=channel_layout=stereo:sample_rate=48000",
                    "-vf",
                    vf,
                    "-map",
                    "0:v:0",
                    "-map",
                    "1:a:0",
                    "-shortest",
                ]
            )

        cmd.extend(
            [
                "-c:v",
                "libx264",
                "-preset",
                "medium",
                "-crf",
                "19",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-b:a",
                "192k",
                "-ar",
                "48000",
                "-ac",
                "2",
                "-movflags",
                "+faststart",
                str(norm_mp4),
            ]
        )

        await _run_ffmpeg(cmd, env, cancel_event)
        normalized_paths.append(norm_mp4)
        clip_reports.append(
            {
                "shot_id": str(scene.get("id") or f"shot_{idx:02d}"),
                "source_file": src_path.name,
                "source_duration_sec": round(info["duration_sec"], 3),
                "source_has_audio": info["has_audio"],
                "tts_overlay_applied": tts_wav is not None,
            }
        )

    if len(normalized_paths) == 1:
        # Single-shot: normalized file is already exact spec + faststart
        normalized_paths[0].replace(output_mp4)
    else:
        concat_list = norm_dir / "concat.txt"
        lines = [f"file '{p.resolve().as_posix()}'" for p in normalized_paths]
        concat_list.write_text("\n".join(lines) + "\n", encoding="utf-8")
        concat_cmd = [
            "ffmpeg",
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(concat_list),
            "-c:v",
            "libx264",
            "-preset",
            "medium",
            "-crf",
            "19",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-ar",
            "48000",
            "-ac",
            "2",
            "-movflags",
            "+faststart",
            str(output_mp4),
        ]
        await _run_ffmpeg(concat_cmd, env, cancel_event)

    # Extract crisp poster image from ~35% into the final video
    final_info = _probe_media(output_mp4, env)
    seek_sec = max(0.2, min(final_info["duration_sec"] * 0.35, max(0.2, final_info["duration_sec"] - 0.3)))
    poster_cmd = [
        "ffmpeg",
        "-y",
        "-ss",
        f"{seek_sec:.2f}",
        "-i",
        str(output_mp4),
        "-vframes",
        "1",
        "-q:v",
        "3",
        str(poster_jpg),
    ]
    await _run_ffmpeg(poster_cmd, env, cancel_event)

    return {
        "target_width": target_w,
        "target_height": target_h,
        "total_duration_sec": round(final_info["duration_sec"], 3),
        "clips": clip_reports,
    }
