"""Deterministic local video editing & enhancement operators powered by FFmpeg + PIL + Qwen3-TTS."""
from __future__ import annotations

import base64
import json
import math
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import httpx

from reelduct.agent.engines.programmatic.qc import inspect_video_qc
from reelduct.agent.engines.video_editing.analyzer import _format_ts, probe_video_full
from reelduct.core.models import ASPECT_RATIOS, AspectRatio, QCReport

COLOR_GRADE_FILTERS: dict[str, str] = {
    "none": "",
    "natural_clean": "eq=contrast=1.05:brightness=0.015:saturation=1.08:gamma=1.02",
    "warm_cinema": "eq=contrast=1.09:brightness=0.01:saturation=1.14:gamma=0.98,colorbalance=rs=0.04:gs=0.01:bs=-0.04:rh=0.03:bh=-0.02",
    "cool_tech": "eq=contrast=1.08:brightness=0.01:saturation=1.06,colorbalance=rs=-0.03:gs=0.01:bs=0.05:rh=-0.02:bh=0.04",
    "vivid_commercial": "eq=contrast=1.12:brightness=0.025:saturation=1.24:gamma=1.03",
}


def _even(n: int) -> int:
    v = max(16, int(round(n)))
    return v if v % 2 == 0 else v + 1


def _run_ffmpeg(args: list[str], *, env: dict[str, str] | None = None, timeout: int = 600) -> None:
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *args]
    proc = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=timeout, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg 执行失败 (exit={proc.returncode}): {proc.stderr.strip()[-500:]}")


def _atempo_chain(speed: float) -> str:
    """Build valid FFmpeg atempo chain for any speed in [0.25, 4.0]."""
    sp = max(0.25, min(4.0, float(speed)))
    factors: list[float] = []
    while sp > 2.0:
        factors.append(2.0)
        sp /= 2.0
    while sp < 0.5:
        factors.append(0.5)
        sp /= 0.5
    factors.append(sp)
    return ",".join(f"atempo={f:.4f}" for f in factors)


def _escape_ass_path(path: Path) -> str:
    """Escape path for FFmpeg `ass=` filter on both POSIX and Windows."""
    s = path.resolve().as_posix()
    s = s.replace("\\", "/").replace(":", "\\:").replace("'", "\\'")
    return s


def _ass_time(sec: float) -> str:
    s = max(0.0, float(sec))
    h = int(s // 3600)
    m = int((s % 3600) // 60)
    rem = s % 60
    return f"{h}:{m:02d}:{rem:05.2f}"


def resolve_target_dimensions(
    source_w: int,
    source_h: int,
    aspect_ratio: str,
    *,
    target_width: int = 0,
    target_height: int = 0,
) -> tuple[int, int]:
    if target_width > 0 and target_height > 0:
        return _even(target_width), _even(target_height)
    spec = ASPECT_RATIOS.get(aspect_ratio)  # type: ignore[arg-type]
    if not spec:
        return _even(source_w), _even(source_h)
    # Keep 720p-class speed when source is 720p and ratio matches, otherwise use crisp standard HD
    src_ratio = source_w / float(max(1, source_h))
    dst_ratio = spec.width / float(spec.height)
    if abs(src_ratio - dst_ratio) <= 0.05 and source_w in (1280, 1920, 1080, 720):
        return _even(source_w), _even(source_h)
    return _even(spec.width), _even(spec.height)


def cut_and_splice_video(
    src_path: Path,
    out_path: Path,
    segments: list[dict[str, Any]],
    *,
    transition_sec: float = 0.0,
    env: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Precision frame-accurate cutting, speed ramping, and splicing of source segments."""
    info = probe_video_full(src_path, env=env)
    dur = float(info["duration_sec"] or 0.0)
    has_audio = bool(info.get("has_audio"))
    fps = float(info.get("fps") or 30.0)
    out_fps = 30 if fps <= 0 else min(60, max(15, int(round(fps))))

    cleaned: list[dict[str, float]] = []
    for seg in segments or []:
        s = max(0.0, float(seg.get("start_sec", seg.get("start", 0.0)) or 0.0))
        e = float(seg.get("end_sec", seg.get("end", dur)) or dur)
        e = min(dur, e) if dur > 0 else e
        sp = max(0.25, min(4.0, float(seg.get("speed", 1.0) or 1.0)))
        if e - s >= 0.12:
            cleaned.append({"start_sec": round(s, 3), "end_sec": round(e, 3), "speed": round(sp, 3)})

    if not cleaned:
        cleaned = [{"start_sec": 0.0, "end_sec": max(0.2, dur), "speed": 1.0}]

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="rd_cut_") as tmp_dir:
        tmp_root = Path(tmp_dir)
        clip_paths: list[Path] = []
        clip_durs: list[float] = []

        for idx, seg in enumerate(cleaned):
            clip_p = tmp_root / f"seg_{idx:02d}.mp4"
            s, e, sp = seg["start_sec"], seg["end_sec"], seg["speed"]
            seg_len = max(0.1, (e - s) / sp)
            vf = f"setpts=(PTS-STARTPTS)/{sp:.4f},fps={out_fps},format=yuv420p"
            if has_audio:
                af = f"asetpts=PTS-STARTPTS,{_atempo_chain(sp)},aresample=48000"
                _run_ffmpeg(
                    [
                        "-ss",
                        f"{s:.3f}",
                        "-to",
                        f"{e:.3f}",
                        "-i",
                        str(src_path),
                        "-vf",
                        vf,
                        "-af",
                        af,
                        "-c:v",
                        "libx264",
                        "-preset",
                        "fast",
                        "-crf",
                        "18",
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
                        str(clip_p),
                    ],
                    env=env,
                )
            else:
                _run_ffmpeg(
                    [
                        "-ss",
                        f"{s:.3f}",
                        "-to",
                        f"{e:.3f}",
                        "-i",
                        str(src_path),
                        "-f",
                        "lavfi",
                        "-t",
                        f"{seg_len:.3f}",
                        "-i",
                        "anullsrc=channel_layout=stereo:sample_rate=48000",
                        "-map",
                        "0:v:0",
                        "-map",
                        "1:a:0",
                        "-vf",
                        vf,
                        "-shortest",
                        "-c:v",
                        "libx264",
                        "-preset",
                        "fast",
                        "-crf",
                        "18",
                        "-pix_fmt",
                        "yuv420p",
                        "-c:a",
                        "aac",
                        "-b:a",
                        "192k",
                        str(clip_p),
                    ],
                    env=env,
                )
            clip_paths.append(clip_p)
            clip_durs.append(float(probe_video_full(clip_p, env=env)["duration_sec"] or seg_len))

        if len(clip_paths) == 1:
            shutil.copy2(clip_paths[0], out_path)
        else:
            t_sec = max(0.0, min(1.0, float(transition_sec or 0.0)))
            use_xfade = t_sec >= 0.08 and all(d > t_sec * 2.5 for d in clip_durs)
            inputs: list[str] = []
            for cp in clip_paths:
                inputs.extend(["-i", str(cp)])

            if use_xfade:
                v_filters: list[str] = []
                a_filters: list[str] = []
                cur_v = "[0:v]"
                cur_a = "[0:a]"
                offset = clip_durs[0] - t_sec
                for i in range(1, len(clip_paths)):
                    nxt_v = f"[{i}:v]"
                    nxt_a = f"[{i}:a]"
                    out_v = f"[v{i}]" if i < len(clip_paths) - 1 else "[vout]"
                    out_a = f"[a{i}]" if i < len(clip_paths) - 1 else "[aout]"
                    v_filters.append(f"{cur_v}{nxt_v}xfade=transition=fade:duration={t_sec:.3f}:offset={max(0.05, offset):.3f}{out_v}")
                    a_filters.append(f"{cur_a}{nxt_a}acrossfade=d={t_sec:.3f}{out_a}")
                    cur_v, cur_a = out_v, out_a
                    offset += clip_durs[i] - t_sec
                fc = ";".join(v_filters + a_filters)
            else:
                streams = "".join(f"[{i}:v][{i}:a]" for i in range(len(clip_paths)))
                fc = f"{streams}concat=n={len(clip_paths)}:v=1:a=1[vout][aout]"

            _run_ffmpeg(
                [
                    *inputs,
                    "-filter_complex",
                    fc,
                    "-map",
                    "[vout]",
                    "-map",
                    "[aout]",
                    "-c:v",
                    "libx264",
                    "-preset",
                    "fast",
                    "-crf",
                    "18",
                    "-pix_fmt",
                    "yuv420p",
                    "-c:a",
                    "aac",
                    "-b:a",
                    "192k",
                    "-movflags",
                    "+faststart",
                    str(out_path),
                ],
                env=env,
            )

    out_info = probe_video_full(out_path, env=env)
    return {
        "output_path": str(out_path),
        "segments_count": len(cleaned),
        "segments": cleaned,
        "duration_sec": out_info["duration_sec"],
        "width": out_info["width"],
        "height": out_info["height"],
    }


def reframe_video_ratio(
    src_path: Path,
    out_path: Path,
    *,
    aspect_ratio: str = "16:9",
    mode: str = "blur_bg",
    anchor_x: float = 0.5,
    anchor_y: float = 0.5,
    target_width: int = 0,
    target_height: int = 0,
    env: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Reframe a video to 16:9 / 9:16 / 3:4 via blur_bg, smart_crop, or letterbox."""
    info = probe_video_full(src_path, env=env)
    src_w, src_h = int(info["width"]), int(info["height"])
    dst_w, dst_h = resolve_target_dimensions(src_w, src_h, aspect_ratio, target_width=target_width, target_height=target_height)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    m = (mode or "blur_bg").strip().lower()
    if m == "smart_crop":
        ax = max(0.0, min(1.0, float(anchor_x)))
        ay = max(0.0, min(1.0, float(anchor_y)))
        vf = (
            f"scale={dst_w}:{dst_h}:force_original_aspect_ratio=increase:flags=lanczos,"
            f"crop={dst_w}:{dst_h}:(iw-{dst_w})*{ax:.3f}:(ih-{dst_h})*{ay:.3f},setsar=1,format=yuv420p"
        )
        args = [
            "-i",
            str(src_path),
            "-vf",
            vf,
            "-c:v",
            "libx264",
            "-preset",
            "fast",
            "-crf",
            "18",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "copy",
            "-movflags",
            "+faststart",
            str(out_path),
        ]
    elif m == "letterbox":
        vf = (
            f"scale={dst_w}:{dst_h}:force_original_aspect_ratio=decrease:flags=lanczos,"
            f"pad={dst_w}:{dst_h}:(ow-iw)/2:(oh-ih)/2:color=#0b0f19,setsar=1,format=yuv420p"
        )
        args = [
            "-i",
            str(src_path),
            "-vf",
            vf,
            "-c:v",
            "libx264",
            "-preset",
            "fast",
            "-crf",
            "18",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "copy",
            "-movflags",
            "+faststart",
            str(out_path),
        ]
    else:
        # Premium blurred background fill + centered crisp foreground
        fc = (
            f"[0:v]scale={dst_w}:{dst_h}:force_original_aspect_ratio=increase:flags=lanczos,"
            f"crop={dst_w}:{dst_h},gblur=sigma=28,eq=brightness=-0.12[bg];"
            f"[0:v]scale={dst_w}:{dst_h}:force_original_aspect_ratio=decrease:flags=lanczos[fg];"
            f"[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1,format=yuv420p[vout]"
        )
        args = [
            "-i",
            str(src_path),
            "-filter_complex",
            fc,
            "-map",
            "[vout]",
            "-map",
            "0:a?",
            "-c:v",
            "libx264",
            "-preset",
            "fast",
            "-crf",
            "18",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "copy",
            "-movflags",
            "+faststart",
            str(out_path),
        ]

    _run_ffmpeg(args, env=env)
    out_info = probe_video_full(out_path, env=env)
    return {
        "output_path": str(out_path),
        "mode": m,
        "aspect_ratio": aspect_ratio,
        "width": out_info["width"],
        "height": out_info["height"],
        "duration_sec": out_info["duration_sec"],
    }


def enhance_video_visuals(
    src_path: Path,
    out_path: Path,
    *,
    color_preset: str = "natural_clean",
    denoise: bool = False,
    stabilize: bool = False,
    sharpen: float = 0.35,
    contrast: float = 1.0,
    saturation: float = 1.0,
    brightness: float = 0.0,
    upscale_width: int = 0,
    upscale_height: int = 0,
    env: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Apply local color grading, denoising, stabilization, sharpening, and optional Lanczos upscale."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    filters: list[str] = []
    if stabilize:
        filters.append("deshake=edge=mirror")
    if denoise:
        filters.append("hqdn3d=3.0:2.2:4.5:3.5")
    if upscale_width > 0 and upscale_height > 0:
        filters.append(f"scale={_even(upscale_width)}:{_even(upscale_height)}:flags=lanczos")

    preset_flt = COLOR_GRADE_FILTERS.get((color_preset or "natural_clean").strip(), "")
    if preset_flt:
        filters.append(preset_flt)

    if abs(contrast - 1.0) > 0.01 or abs(saturation - 1.0) > 0.01 or abs(brightness) > 0.005:
        c = max(0.5, min(2.0, float(contrast)))
        s = max(0.0, min(2.5, float(saturation)))
        b = max(-0.5, min(0.5, float(brightness)))
        filters.append(f"eq=contrast={c:.3f}:saturation={s:.3f}:brightness={b:.3f}")

    sh = max(0.0, min(1.5, float(sharpen or 0.0)))
    if sh >= 0.05:
        filters.append(f"unsharp=5:5:{sh:.2f}:5:5:0.0")

    filters.append("format=yuv420p")
    vf = ",".join(filters)

    _run_ffmpeg(
        [
            "-i",
            str(src_path),
            "-vf",
            vf,
            "-c:v",
            "libx264",
            "-preset",
            "fast",
            "-crf",
            "18",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "copy",
            "-movflags",
            "+faststart",
            str(out_path),
        ],
        env=env,
    )
    out_info = probe_video_full(out_path, env=env)
    return {
        "output_path": str(out_path),
        "color_preset": color_preset,
        "denoise": denoise,
        "stabilize": stabilize,
        "sharpen": sh,
        "width": out_info["width"],
        "height": out_info["height"],
        "duration_sec": out_info["duration_sec"],
    }


def mask_or_blur_watermark(
    src_path: Path,
    out_path: Path,
    regions: list[dict[str, Any]],
    *,
    env: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Remove or obscure corner logos/watermarks using delogo, boxblur, or solid mask."""
    info = probe_video_full(src_path, env=env)
    vid_w, vid_h = int(info["width"]), int(info["height"])
    out_path.parent.mkdir(parents=True, exist_ok=True)

    if not regions:
        shutil.copy2(src_path, out_path)
        return {"output_path": str(out_path), "regions_applied": 0}

    norm_regions: list[dict[str, Any]] = []
    for r in regions:
        rx = float(r.get("x", 0))
        ry = float(r.get("y", 0))
        rw = float(r.get("w", 0))
        rh = float(r.get("h", 0))
        # Support normalized [0..1] coordinates automatically
        if 0.0 <= rx <= 1.0 and 0.0 <= ry <= 1.0 and 0.0 < rw <= 1.0 and 0.0 < rh <= 1.0:
            rx, rw = rx * vid_w, rw * vid_w
            ry, rh = ry * vid_h, rh * vid_h
        x = max(2, min(vid_w - 10, int(round(rx))))
        y = max(2, min(vid_h - 10, int(round(ry))))
        w = max(8, min(vid_w - x - 2, int(round(rw))))
        h = max(8, min(vid_h - y - 2, int(round(rh))))
        mode = str(r.get("mode") or "delogo").strip().lower()
        norm_regions.append({"x": x, "y": y, "w": w, "h": h, "mode": mode})

    # Build chained filter_complex handling mixed delogo / blur / solid regions cleanly
    fc_parts: list[str] = []
    cur = "[0:v]"
    for idx, reg in enumerate(norm_regions):
        nxt = f"[m{idx}]" if idx < len(norm_regions) - 1 else "[vout]"
        x, y, w, h, m = reg["x"], reg["y"], reg["w"], reg["h"], reg["mode"]
        if m == "blur":
            fc_parts.append(
                f"{cur}split=2[base{idx}][roi{idx}];"
                f"[roi{idx}]crop={w}:{h}:{x}:{y},boxblur=12:2[blur{idx}];"
                f"[base{idx}][blur{idx}]overlay={x}:{y}{nxt}"
            )
        elif m == "solid":
            fc_parts.append(f"{cur}drawbox=x={x}:y={y}:w={w}:h={h}:color=black@0.92:t=fill{nxt}")
        else:
            fc_parts.append(f"{cur}delogo=x={x}:y={y}:w={w}:h={h}:show=0{nxt}")
        cur = nxt

    fc = ";".join(fc_parts)
    _run_ffmpeg(
        [
            "-i",
            str(src_path),
            "-filter_complex",
            fc,
            "-map",
            "[vout]",
            "-map",
            "0:a?",
            "-c:v",
            "libx264",
            "-preset",
            "fast",
            "-crf",
            "18",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "copy",
            "-movflags",
            "+faststart",
            str(out_path),
        ],
        env=env,
    )
    return {"output_path": str(out_path), "regions_applied": len(norm_regions), "regions": norm_regions}


async def _synthesize_tts_line(
    *,
    tts_url: str,
    text: str,
    speaker: str,
    language: str,
    instruct: str,
    seed: int,
    wav_path: Path,
) -> Path:
    wav_path.parent.mkdir(parents=True, exist_ok=True)
    async with httpx.AsyncClient(timeout=180.0, trust_env=False) as client:
        resp = await client.post(
            f"{tts_url.rstrip('/')}/v1/synthesize",
            json={
                "text": text.strip(),
                "speaker": speaker,
                "language": language,
                "instruct": instruct,
                "seed": seed,
                "output_path": str(wav_path),
            },
        )
        resp.raise_for_status()
        ctype = (resp.headers.get("content-type") or "").lower()
        if "json" in ctype or resp.content[:1] == b"{":
            data = resp.json()
            src_wav = Path(str(data.get("wav_path") or "")).expanduser()
            if src_wav.is_file() and src_wav.resolve() != wav_path.resolve():
                shutil.copy2(src_wav, wav_path)
            elif data.get("wav_base64"):
                wav_path.write_bytes(base64.b64decode(str(data["wav_base64"])))
        else:
            wav_path.write_bytes(resp.content)
    if not wav_path.is_file() or wav_path.read_bytes()[:4] != b"RIFF":
        raise RuntimeError(f"Qwen3-TTS 未返回有效 RIFF WAV 文件: {wav_path}")
    return wav_path


async def enhance_or_dub_audio(
    src_path: Path,
    out_path: Path,
    *,
    mode: str = "enhance_original",
    voice_lines: list[dict[str, Any]] | None = None,
    speaker: str = "Vivian",
    language: str = "Chinese",
    voice_instruct: str = "",
    tts_url: str = "http://127.0.0.1:8791",
    duck_original_db: float = -14.0,
    target_lufs: float = -16.0,
    work_dir: Path | None = None,
    project_seed: int = 1042,
    env: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Enhance original audio (-16 LUFS + denoise) OR synthesize local Qwen3-TTS dubbing / voiceover."""
    info = probe_video_full(src_path, env=env)
    dur = max(0.2, float(info["duration_sec"] or 0.2))
    has_audio = bool(info.get("has_audio"))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    m = (mode or "enhance_original").strip().lower()

    if m == "keep_original":
        if has_audio:
            shutil.copy2(src_path, out_path)
        else:
            _run_ffmpeg(
                [
                    "-i",
                    str(src_path),
                    "-f",
                    "lavfi",
                    "-t",
                    f"{dur:.3f}",
                    "-i",
                    "anullsrc=channel_layout=stereo:sample_rate=48000",
                    "-map",
                    "0:v:0",
                    "-map",
                    "1:a:0",
                    "-c:v",
                    "copy",
                    "-c:a",
                    "aac",
                    "-b:a",
                    "192k",
                    "-shortest",
                    "-movflags",
                    "+faststart",
                    str(out_path),
                ],
                env=env,
            )
        return {"output_path": str(out_path), "mode": m, "tts_lines": 0}

    if m == "enhance_original" or not voice_lines:
        if has_audio:
            af = f"highpass=f=80,lowpass=f=15000,loudnorm=I={target_lufs:.1f}:TP=-1.5:LRA=11"
            _run_ffmpeg(
                [
                    "-i",
                    str(src_path),
                    "-map",
                    "0:v:0",
                    "-map",
                    "0:a:0",
                    "-c:v",
                    "copy",
                    "-af",
                    af,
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
                    str(out_path),
                ],
                env=env,
            )
        else:
            _run_ffmpeg(
                [
                    "-i",
                    str(src_path),
                    "-f",
                    "lavfi",
                    "-t",
                    f"{dur:.3f}",
                    "-i",
                    "anullsrc=channel_layout=stereo:sample_rate=48000",
                    "-map",
                    "0:v:0",
                    "-map",
                    "1:a:0",
                    "-c:v",
                    "copy",
                    "-c:a",
                    "aac",
                    "-b:a",
                    "192k",
                    "-shortest",
                    "-movflags",
                    "+faststart",
                    str(out_path),
                ],
                env=env,
            )
        return {"output_path": str(out_path), "mode": "enhance_original", "target_lufs": target_lufs, "tts_lines": 0}

    # Synthesize TTS lines via local Qwen3-TTS Base-bf16 (ICL voice-locked)
    audio_dir = (work_dir or out_path.parent) / "tts_dub"
    audio_dir.mkdir(parents=True, exist_ok=True)
    synthesized: list[tuple[float, Path]] = []
    for idx, line in enumerate(voice_lines):
        text = str(line.get("text") or "").strip()
        if not text:
            continue
        start_sec = max(0.0, float(line.get("start_sec", line.get("start", 0.0)) or 0.0))
        wav_p = audio_dir / f"dub_{idx + 1:02d}.wav"
        await _synthesize_tts_line(
            tts_url=tts_url,
            text=text,
            speaker=speaker,
            language=language,
            instruct=voice_instruct,
            seed=project_seed,
            wav_path=wav_p,
        )
        synthesized.append((start_sec, wav_p))

    if not synthesized:
        return await enhance_or_dub_audio(src_path, out_path, mode="enhance_original", env=env)

    inputs: list[str] = ["-i", str(src_path)]
    for _, wp in synthesized:
        inputs.extend(["-i", str(wp)])

    fc_parts: list[str] = []
    mix_labels: list[str] = []
    if m == "voiceover_duck" and has_audio:
        duck_db = min(-3.0, max(-30.0, float(duck_original_db)))
        fc_parts.append(f"[0:a]aresample=48000,aformat=channel_layouts=stereo,volume={duck_db:.1f}dB[orig]")
        mix_labels.append("[orig]")

    for idx, (st, _) in enumerate(synthesized, start=1):
        delay_ms = int(round(st * 1000))
        lbl = f"[tts{idx}]"
        fc_parts.append(f"[{idx}:a]aresample=48000,aformat=channel_layouts=stereo,adelay={delay_ms}|{delay_ms}{lbl}")
        mix_labels.append(lbl)

    if len(mix_labels) == 1:
        fc_parts.append(f"{mix_labels[0]}apad=whole_dur={dur:.3f},atrim=0:{dur:.3f},loudnorm=I={target_lufs:.1f}:TP=-1.5:LRA=11[aout]")
    else:
        fc_parts.append(
            f"{''.join(mix_labels)}amix=inputs={len(mix_labels)}:duration=longest:dropout_transition=0:normalize=0,"
            f"apad=whole_dur={dur:.3f},atrim=0:{dur:.3f},loudnorm=I={target_lufs:.1f}:TP=-1.5:LRA=11[aout]"
        )

    _run_ffmpeg(
        [
            *inputs,
            "-filter_complex",
            ";".join(fc_parts),
            "-map",
            "0:v:0",
            "-map",
            "[aout]",
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-ar",
            "48000",
            "-ac",
            "2",
            "-shortest",
            "-movflags",
            "+faststart",
            str(out_path),
        ],
        env=env,
    )
    return {
        "output_path": str(out_path),
        "mode": m,
        "speaker": speaker,
        "tts_lines": len(synthesized),
        "target_lufs": target_lufs,
    }


def _build_ass_content(
    subtitles: list[dict[str, Any]],
    *,
    width: int,
    height: int,
    style: str = "clean_zh",
) -> str:
    st = (style or "clean_zh").strip().lower()
    is_vertical = height > width
    base_font = int(round(height * (0.036 if is_vertical else 0.044)))
    margin_v = int(round(height * (0.10 if is_vertical else 0.065)))
    margin_h = int(round(width * 0.06))

    if st == "viral_bold":
        style_line = (
            f"Style: Default,PingFang SC,{int(base_font * 1.15)},&H0038E8FF,&H00FFFFFF,&H0012141E,&H80000000,"
            f"1,0,0,0,100,100,1,0,1,3.2,1.6,2,{margin_h},{margin_h},{margin_v},1"
        )
    elif st == "bilingual":
        style_line = (
            f"Style: Default,PingFang SC,{int(base_font * 0.96)},&H00FFFFFF,&H00FFFFFF,&H00101420,&HA00A0E18,"
            f"1,0,0,0,100,100,0.6,0,3,2.0,0.0,2,{margin_h},{margin_h},{margin_v},1"
        )
    else:
        style_line = (
            f"Style: Default,PingFang SC,{base_font},&H00FFFFFF,&H00FFFFFF,&H00101420,&H990A0E18,"
            f"1,0,0,0,100,100,0.6,0,3,2.2,0.0,2,{margin_h},{margin_h},{margin_v},1"
        )

    header = (
        "[Script Info]\n"
        "ScriptType: v4.00+\n"
        f"PlayResX: {width}\n"
        f"PlayResY: {height}\n"
        "WrapStyle: 1\n"
        "ScaledBorderAndShadow: yes\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"{style_line}\n\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )
    events: list[str] = []
    for item in subtitles:
        txt = str(item.get("text") or "").strip().replace("\n", "\\N")
        if not txt:
            continue
        s_t = max(0.0, float(item.get("start_sec", item.get("start", 0.0)) or 0.0))
        e_t = max(s_t + 0.35, float(item.get("end_sec", item.get("end", s_t + 2.0)) or (s_t + 2.0)))
        trans = str(item.get("translation") or "").strip().replace("\n", " ")
        body = f"{txt}\\N{{\\fs{max(16, int(base_font * 0.68))}\\c&H00E2E8F0&}}{trans}" if (st == "bilingual" and trans) else txt
        events.append(f"Dialogue: 0,{_ass_time(s_t)},{_ass_time(e_t)},Default,,0,0,0,,{body}")
    return header + "\n".join(events) + "\n"


def burn_subtitles(
    src_path: Path,
    out_path: Path,
    subtitles: list[dict[str, Any]],
    *,
    style: str = "clean_zh",
    ass_path: Path | None = None,
    env: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Burn crisp styled ASS subtitles into the video."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if (style or "none").strip().lower() == "none" or not subtitles:
        shutil.copy2(src_path, out_path)
        return {"output_path": str(out_path), "subtitles_burned": 0, "style": style}

    info = probe_video_full(src_path, env=env)
    target_ass = ass_path or out_path.with_suffix(".ass")
    target_ass.write_text(
        _build_ass_content(subtitles, width=int(info["width"]), height=int(info["height"]), style=style),
        encoding="utf-8",
    )
    vf = f"ass='{_escape_ass_path(target_ass)}'"
    _run_ffmpeg(
        [
            "-i",
            str(src_path),
            "-vf",
            vf,
            "-c:v",
            "libx264",
            "-preset",
            "fast",
            "-crf",
            "18",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "copy",
            "-movflags",
            "+faststart",
            str(out_path),
        ],
        env=env,
    )
    return {
        "output_path": str(out_path),
        "ass_path": str(target_ass),
        "subtitles_burned": len([s for s in subtitles if str(s.get("text") or "").strip()]),
        "style": style,
    }


def build_before_after_comparison(
    original_path: Path,
    edited_path: Path,
    out_path: Path,
    *,
    timestamps: list[float] | None = None,
    tile_width: int = 440,
    env: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Generate a side-by-side BEFORE vs AFTER visual QA sheet for multimodal self-inspection."""
    from PIL import Image, ImageDraw

    orig_info = probe_video_full(original_path, env=env)
    edit_info = probe_video_full(edited_path, env=env)
    orig_dur = max(0.2, float(orig_info["duration_sec"] or 0.2))
    edit_dur = max(0.2, float(edit_info["duration_sec"] or 0.2))

    if timestamps:
        edit_ts = [max(0.05, min(edit_dur - 0.05, float(t))) for t in timestamps[:4]]
    else:
        edit_ts = [round(edit_dur * f, 2) for f in (0.15, 0.50, 0.85)]

    tile_w = max(240, min(int(tile_width), 520))
    orig_h = max(120, int(round(tile_w * (orig_info["height"] / float(max(1, orig_info["width"]))))))
    edit_h = max(120, int(round(tile_w * (edit_info["height"] / float(max(1, edit_info["width"]))))))
    row_h = max(orig_h, edit_h) + 28
    sheet_w = tile_w * 2 + 24
    sheet_h = row_h * len(edit_ts) + 12

    sheet = Image.new("RGB", (sheet_w, sheet_h), (14, 17, 24))
    draw = ImageDraw.Draw(sheet)

    with tempfile.TemporaryDirectory(prefix="rd_ba_") as tmp_dir:
        tmp_root = Path(tmp_dir)
        for idx, ets in enumerate(edit_ts):
            ots = min(orig_dur - 0.05, max(0.05, (ets / edit_dur) * orig_dur))
            f_orig = tmp_root / f"o_{idx}.jpg"
            f_edit = tmp_root / f"e_{idx}.jpg"
            for src_p, ts_val, out_f in ((original_path, ots, f_orig), (edited_path, ets, f_edit)):
                subprocess.run(
                    [
                        "ffmpeg",
                        "-hide_banner",
                        "-loglevel",
                        "error",
                        "-y",
                        "-ss",
                        f"{ts_val:.3f}",
                        "-i",
                        str(src_p),
                        "-frames:v",
                        "1",
                        "-q:v",
                        "3",
                        str(out_f),
                    ],
                    capture_output=True,
                    env=env,
                    timeout=20,
                    check=False,
                )
            y_top = 8 + idx * row_h
            draw.text((10, y_top + 4), f"BEFORE ({orig_info['width']}x{orig_info['height']}) · {_format_ts(ots)}", fill=(180, 192, 214))
            draw.text((tile_w + 18, y_top + 4), f"AFTER ({edit_info['width']}x{edit_info['height']}) · {_format_ts(ets)}", fill=(94, 234, 212))
            if f_orig.is_file() and f_orig.stat().st_size > 0:
                with Image.open(f_orig) as im:
                    sheet.paste(im.convert("RGB").resize((tile_w, orig_h)), (8, y_top + 22))
            if f_edit.is_file() and f_edit.stat().st_size > 0:
                with Image.open(f_edit) as im:
                    sheet.paste(im.convert("RGB").resize((tile_w, edit_h)), (tile_w + 16, y_top + 22))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_path, format="JPEG", quality=86, optimize=True)
    return {
        "path": str(out_path),
        "timestamps": edit_ts,
        "original": {"width": orig_info["width"], "height": orig_info["height"], "duration_sec": orig_dur},
        "edited": {"width": edit_info["width"], "height": edit_info["height"], "duration_sec": edit_dur},
    }


def finalize_and_qc(
    src_path: Path,
    out_video: Path,
    out_poster: Path,
    *,
    expected_aspect_ratio: AspectRatio = "16:9",
    env: dict[str, str] | None = None,
) -> QCReport:
    """Ensure web-safe H.264 yuv420p + AAC + faststart MP4, extract poster.jpg, and run deterministic QC."""
    info = probe_video_full(src_path, env=env)
    dur = max(0.2, float(info["duration_sec"] or 0.2))
    out_video.parent.mkdir(parents=True, exist_ok=True)
    out_poster.parent.mkdir(parents=True, exist_ok=True)

    needs_reencode = (
        info.get("video_codec") != "h264"
        or info.get("pixel_format") != "yuv420p"
        or not info.get("has_audio")
        or (int(info["width"]) % 2 != 0)
        or (int(info["height"]) % 2 != 0)
    )
    if needs_reencode:
        w = _even(int(info["width"]))
        h = _even(int(info["height"]))
        if info.get("has_audio"):
            _run_ffmpeg(
                [
                    "-i",
                    str(src_path),
                    "-vf",
                    f"scale={w}:{h}:flags=lanczos,format=yuv420p",
                    "-c:v",
                    "libx264",
                    "-preset",
                    "fast",
                    "-crf",
                    "18",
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
                    str(out_video),
                ],
                env=env,
            )
        else:
            _run_ffmpeg(
                [
                    "-i",
                    str(src_path),
                    "-f",
                    "lavfi",
                    "-t",
                    f"{dur:.3f}",
                    "-i",
                    "anullsrc=channel_layout=stereo:sample_rate=48000",
                    "-map",
                    "0:v:0",
                    "-map",
                    "1:a:0",
                    "-vf",
                    f"scale={w}:{h}:flags=lanczos,format=yuv420p",
                    "-shortest",
                    "-c:v",
                    "libx264",
                    "-preset",
                    "fast",
                    "-crf",
                    "18",
                    "-pix_fmt",
                    "yuv420p",
                    "-c:a",
                    "aac",
                    "-b:a",
                    "192k",
                    "-movflags",
                    "+faststart",
                    str(out_video),
                ],
                env=env,
            )
    elif src_path.resolve() != out_video.resolve():
        _run_ffmpeg(
            ["-i", str(src_path), "-c", "copy", "-movflags", "+faststart", str(out_video)],
            env=env,
        )

    final_info = probe_video_full(out_video, env=env)
    poster_ts = min(max(0.1, final_info["duration_sec"] * 0.25), max(0.1, final_info["duration_sec"] - 0.1))
    _run_ffmpeg(
        [
            "-ss",
            f"{poster_ts:.3f}",
            "-i",
            str(out_video),
            "-frames:v",
            "1",
            "-q:v",
            "2",
            str(out_poster),
        ],
        env=env,
    )

    return inspect_video_qc(
        out_video,
        expected_aspect_ratio=expected_aspect_ratio,
        expected_width=int(final_info["width"]),
        expected_height=int(final_info["height"]),
        env=env,
        min_duration_sec=0.5,
    )
