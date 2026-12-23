"""Multimodal source video analyzer: ffprobe体检, silence/loudness/scene-cut detection,
timestamped PIL contact-sheet extraction, and local Apple Silicon `mlx-whisper` transcription.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any

LANG_TO_ISO = {
    "chinese": "zh",
    "zh": "zh",
    "zh-cn": "zh",
    "english": "en",
    "en": "en",
    "japanese": "ja",
    "ja": "ja",
    "korean": "ko",
    "ko": "ko",
}


def _parse_fps(rate_str: str | None) -> float:
    if not rate_str:
        return 0.0
    if "/" in rate_str:
        num, den = rate_str.split("/", 1)
        try:
            d = float(den)
            return round(float(num) / d, 3) if d else 0.0
        except ValueError:
            return 0.0
    try:
        return round(float(rate_str), 3)
    except ValueError:
        return 0.0


def _guess_aspect_label(width: int, height: int) -> str:
    if width <= 0 or height <= 0:
        return "16:9"
    ratio = width / float(height)
    if abs(ratio - (16 / 9)) <= 0.14:
        return "16:9"
    if abs(ratio - (9 / 16)) <= 0.10:
        return "9:16"
    if abs(ratio - (3 / 4)) <= 0.10:
        return "3:4"
    return f"{width}:{height}"


def _format_ts(sec: float) -> str:
    s = max(0.0, float(sec))
    mins = int(s // 60)
    rem = s - mins * 60
    return f"{mins:02d}:{rem:05.2f}"


def probe_video_full(video_path: Path, env: dict[str, str] | None = None) -> dict[str, Any]:
    """Run comprehensive ffprobe + silence + loudness + scene-cut analysis on a source video."""
    if not video_path.is_file():
        raise FileNotFoundError(f"源视频文件不存在: {video_path}")

    proc = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_format",
            "-show_streams",
            "-of",
            "json",
            str(video_path),
        ],
        capture_output=True,
        text=True,
        env=env,
        timeout=30,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"ffprobe 解析失败: {proc.stderr.strip()[:300]}")

    data = json.loads(proc.stdout or "{}")
    streams = data.get("streams") or []
    fmt = data.get("format") or {}
    v_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    a_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if not v_stream:
        raise RuntimeError("输入文件不包含有效视频轨 (no video stream)")

    width = int(v_stream.get("width") or 0)
    height = int(v_stream.get("height") or 0)
    # Respect display rotation metadata if present (e.g. phone vertical recordings)
    rotation = 0
    for sd in v_stream.get("side_data_list") or []:
        if isinstance(sd, dict) and sd.get("rotation") is not None:
            try:
                rotation = int(float(sd["rotation"]))
            except Exception:
                pass
    if abs(rotation) in (90, 270):
        width, height = height, width

    duration_sec = round(float(fmt.get("duration") or v_stream.get("duration") or 0.0), 3)
    fps = _parse_fps(v_stream.get("avg_frame_rate") or v_stream.get("r_frame_rate"))
    v_codec = str(v_stream.get("codec_name") or "")
    pix_fmt = str(v_stream.get("pix_fmt") or "")
    has_audio = a_stream is not None
    a_codec = str(a_stream.get("codec_name") or "") if a_stream else ""
    a_sr = int(a_stream.get("sample_rate") or 0) if a_stream else 0
    file_size = video_path.stat().st_size
    bitrate_raw = fmt.get("bit_rate") or v_stream.get("bit_rate")
    bitrate_kbps = round(int(bitrate_raw) / 1000.0, 1) if bitrate_raw and str(bitrate_raw).isdigit() else (
        round((file_size * 8 / 1000.0) / duration_sec, 1) if duration_sec > 0 else 0.0
    )

    silence_segments: list[dict[str, float]] = []
    loudness_lufs: float | None = None
    if has_audio and duration_sec > 0.2:
        try:
            p_aud = subprocess.run(
                [
                    "ffmpeg",
                    "-hide_banner",
                    "-i",
                    str(video_path),
                    "-vn",
                    "-af",
                    "silencedetect=n=-35dB:d=0.6,ebur128=framelog=quiet",
                    "-f",
                    "null",
                    "-",
                ],
                capture_output=True,
                text=True,
                env=env,
                timeout=35,
                check=False,
            )
            stderr_txt = p_aud.stderr or ""
            cur_start: float | None = None
            for line in stderr_txt.splitlines():
                ms = re.search(r"silence_start:\s*([0-9.]+)", line)
                if ms:
                    cur_start = float(ms.group(1))
                me = re.search(r"silence_end:\s*([0-9.]+)\s*\|\s*silence_duration:\s*([0-9.]+)", line)
                if me:
                    end_t = float(me.group(1))
                    dur_t = float(me.group(2))
                    start_t = cur_start if cur_start is not None else max(0.0, end_t - dur_t)
                    silence_segments.append(
                        {"start": round(start_t, 2), "end": round(end_t, 2), "duration": round(dur_t, 2)}
                    )
                    cur_start = None
            ml = re.findall(r"I:\s*(-?[0-9.]+)\s*LUFS", stderr_txt)
            if ml:
                val = float(ml[-1])
                if val > -69.5:
                    loudness_lufs = round(val, 1)
        except Exception:
            pass

    scene_cuts: list[float] = []
    if duration_sec >= 1.0:
        try:
            p_sc = subprocess.run(
                [
                    "ffmpeg",
                    "-hide_banner",
                    "-i",
                    str(video_path),
                    "-an",
                    "-vf",
                    "scale=320:-2,select='gt(scene,0.32)',showinfo",
                    "-vsync",
                    "vfr",
                    "-f",
                    "null",
                    "-",
                ],
                capture_output=True,
                text=True,
                env=env,
                timeout=40,
                check=False,
            )
            for m in re.finditer(r"pts_time:\s*([0-9.]+)", p_sc.stderr or ""):
                ts = round(float(m.group(1)), 2)
                if ts > 0.25 and (not scene_cuts or ts - scene_cuts[-1] >= 0.4):
                    scene_cuts.append(ts)
                if len(scene_cuts) >= 30:
                    break
        except Exception:
            pass

    diagnostics: list[str] = []
    if min(width, height) < 720:
        diagnostics.append(f"原片分辨率偏低 ({width}×{height})，建议开启锐化/超清放大输出至 1080p")
    if not has_audio:
        diagnostics.append("原片无音轨，可通过本地 Qwen3-TTS 配音或自动补全静音轨")
    elif loudness_lufs is not None:
        if loudness_lufs < -20.0:
            diagnostics.append(f"原片音量偏低 ({loudness_lufs} LUFS)，建议归一至广播级 -16 LUFS")
        elif loudness_lufs > -11.0:
            diagnostics.append(f"原片音量过载偏高 ({loudness_lufs} LUFS)，建议平滑压限至 -16 LUFS")
    if silence_segments:
        total_sil = round(sum(s["duration"] for s in silence_segments), 1)
        diagnostics.append(f"检测到 {len(silence_segments)} 段静音停顿（共 {total_sil}s），可按需自动剪除提速")
    if pix_fmt and pix_fmt != "yuv420p":
        diagnostics.append(f"原片像素格式为 {pix_fmt}，成片将自动转码为浏览器兼容的 H.264 yuv420p")
    if not diagnostics:
        diagnostics.append("原片封装与音画基线良好，可直接执行调色、精剪、字幕与质感增强")

    return {
        "filename": video_path.name,
        "file_size_bytes": file_size,
        "file_size_mb": round(file_size / (1024 * 1024), 2),
        "duration_sec": duration_sec,
        "width": width,
        "height": height,
        "aspect_ratio": _guess_aspect_label(width, height),
        "fps": fps,
        "video_codec": v_codec,
        "pixel_format": pix_fmt,
        "bitrate_kbps": bitrate_kbps,
        "has_audio": has_audio,
        "audio_codec": a_codec,
        "audio_sample_rate": a_sr,
        "loudness_lufs": loudness_lufs,
        "silence_segments": silence_segments[:25],
        "scene_cuts": scene_cuts,
        "diagnostics": diagnostics,
    }


def extract_contact_sheet(
    video_path: Path,
    out_path: Path,
    *,
    start_sec: float = 0.0,
    end_sec: float | None = None,
    count: int = 12,
    cols: int = 4,
    tile_width: int = 340,
    env: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Extract evenly-spaced keyframes with `MM:SS.xx` timestamps stitched into a JPEG contact sheet."""
    from PIL import Image, ImageDraw

    info = probe_video_full(video_path, env=env)
    dur = max(0.2, float(info["duration_sec"] or 0.2))
    src_w = max(16, int(info["width"] or 1280))
    src_h = max(16, int(info["height"] or 720))

    s_t = max(0.0, min(float(start_sec), max(0.0, dur - 0.1)))
    e_t = dur if end_sec is None or float(end_sec) <= 0 else min(dur, float(end_sec))
    if e_t <= s_t + 0.05:
        e_t = dur

    n = max(1, min(int(count), 16))
    if n == 1:
        timestamps = [round((s_t + e_t) / 2.0, 2)]
    else:
        margin = min(0.15, (e_t - s_t) * 0.04)
        span_start = s_t + margin
        span_end = max(span_start + 0.01, e_t - margin)
        step = (span_end - span_start) / float(n - 1)
        timestamps = [round(span_start + i * step, 2) for i in range(n)]

    tile_w = max(160, min(int(tile_width), 480))
    tile_h = max(90, int(round(tile_w * (src_h / float(src_w)))))
    grid_cols = max(1, min(int(cols), len(timestamps)))
    grid_rows = (len(timestamps) + grid_cols - 1) // grid_cols

    sheet = Image.new("RGB", (grid_cols * tile_w, grid_rows * tile_h), (16, 19, 27))
    draw = ImageDraw.Draw(sheet)

    with tempfile.TemporaryDirectory(prefix="rd_sheet_") as tmp_dir:
        tmp_root = Path(tmp_dir)
        for idx, ts in enumerate(timestamps):
            frame_file = tmp_root / f"f_{idx:02d}.jpg"
            subprocess.run(
                [
                    "ffmpeg",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-y",
                    "-ss",
                    f"{ts:.3f}",
                    "-i",
                    str(video_path),
                    "-frames:v",
                    "1",
                    "-q:v",
                    "3",
                    str(frame_file),
                ],
                capture_output=True,
                env=env,
                timeout=20,
                check=False,
            )
            r, c = divmod(idx, grid_cols)
            x0, y0 = c * tile_w, r * tile_h
            if frame_file.is_file() and frame_file.stat().st_size > 0:
                with Image.open(frame_file) as im:
                    sheet.paste(im.convert("RGB").resize((tile_w, tile_h)), (x0, y0))
            label = f"#{idx + 1} {_format_ts(ts)}"
            draw.rectangle([x0 + 6, y0 + 6, x0 + 6 + len(label) * 7 + 12, y0 + 26], fill=(10, 14, 24))
            draw.text((x0 + 12, y0 + 10), label, fill=(248, 250, 252))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_path, format="JPEG", quality=86, optimize=True)
    return {
        "path": str(out_path),
        "timestamps": timestamps,
        "count": len(timestamps),
        "width": sheet.width,
        "height": sheet.height,
        "source_duration_sec": dur,
    }


def transcribe_audio_mlx(
    video_path: Path,
    out_dir: Path,
    *,
    language: str | None = None,
    env: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Transcribe source video speech locally on Apple Silicon via `mlx-whisper` (graceful fallback if silent/unavailable)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    info = probe_video_full(video_path, env=env)
    if not info.get("has_audio"):
        result = {"available": True, "has_speech": False, "language": "", "text": "", "segments": []}
        (out_dir / "transcript.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        return result

    wav_path = out_dir / "source_16k.wav"
    proc = subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-i",
            str(video_path),
            "-vn",
            "-ac",
            "1",
            "-ar",
            "16000",
            "-c:a",
            "pcm_s16le",
            str(wav_path),
        ],
        capture_output=True,
        text=True,
        env=env,
        timeout=60,
        check=False,
    )
    if proc.returncode != 0 or not wav_path.is_file():
        return {
            "available": False,
            "has_speech": False,
            "error": f"音频提取失败: {proc.stderr.strip()[:200]}",
            "text": "",
            "segments": [],
        }

    if os.environ.get("REELDUCT_DISABLE_WHISPER", "").strip() in ("1", "true", "yes"):
        result = {"available": False, "has_speech": False, "language": "", "text": "", "segments": [], "skipped": True}
        (out_dir / "transcript.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        return result

    try:
        import mlx_whisper  # type: ignore[import-not-found]
    except Exception as exc:
        result = {
            "available": False,
            "has_speech": False,
            "error": f"mlx_whisper 未安装: {exc}",
            "language": "",
            "text": "",
            "segments": [],
        }
        (out_dir / "transcript.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        return result

    model_repo = os.environ.get("REELDUCT_WHISPER_MODEL", "mlx-community/whisper-small-mlx").strip()
    iso_lang = LANG_TO_ISO.get((language or "").strip().lower())
    kwargs: dict[str, Any] = {"path_or_hf_repo": model_repo, "word_timestamps": False}
    if iso_lang:
        kwargs["language"] = iso_lang

    try:
        raw = mlx_whisper.transcribe(str(wav_path), **kwargs)
        segments = []
        for idx, seg in enumerate(raw.get("segments") or []):
            text = str(seg.get("text") or "").strip()
            if not text:
                continue
            segments.append(
                {
                    "id": idx + 1,
                    "start": round(float(seg.get("start") or 0.0), 2),
                    "end": round(float(seg.get("end") or 0.0), 2),
                    "text": text,
                }
            )
        full_text = str(raw.get("text") or "").strip()
        result = {
            "available": True,
            "model": model_repo,
            "has_speech": bool(full_text),
            "language": str(raw.get("language") or iso_lang or ""),
            "text": full_text,
            "segments": segments,
        }
    except Exception as exc:
        result = {
            "available": False,
            "model": model_repo,
            "has_speech": False,
            "error": str(exc)[:300],
            "language": "",
            "text": "",
            "segments": [],
        }

    (out_dir / "transcript.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return result
