"""Deterministic FFmpeg/ffprobe QC verification and source snapshot bundler."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

from reelduct.core.models import ASPECT_RATIOS, AspectRatio, QCReport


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


def inspect_video_qc(
    video_path: Path,
    *,
    expected_aspect_ratio: AspectRatio = "16:9",
    expected_width: int | None = None,
    expected_height: int | None = None,
    env: dict[str, str] | None = None,
    min_duration_sec: float = 2.0,
) -> QCReport:
    """Run deterministic ffprobe inspection on rendered MP4."""
    issues: list[str] = []
    if not video_path.is_file():
        return QCReport(passed=False, issues=[f"Video file missing: {video_path.name}"])

    file_size = video_path.stat().st_size
    if file_size < 10_000:
        issues.append(f"Video file suspiciously small ({file_size} bytes)")

    try:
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
    except FileNotFoundError:
        return QCReport(passed=False, file_size_bytes=file_size, issues=["ffprobe binary not found in PATH"])
    except Exception as exc:
        return QCReport(passed=False, file_size_bytes=file_size, issues=[f"ffprobe invocation failed: {exc}"])

    if proc.returncode != 0:
        return QCReport(
            passed=False,
            file_size_bytes=file_size,
            issues=[f"ffprobe failed (exit {proc.returncode}): {proc.stderr.strip()[:300]}"],
        )

    try:
        data = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        return QCReport(passed=False, file_size_bytes=file_size, issues=[f"Invalid ffprobe JSON: {exc}"])

    streams = data.get("streams") or []
    fmt = data.get("format") or {}
    v_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    a_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)

    duration = float(fmt.get("duration") or (v_stream.get("duration") if v_stream else 0) or 0.0)
    if duration < min_duration_sec:
        issues.append(f"Duration {duration:.2f}s is shorter than minimum {min_duration_sec:.1f}s")

    width = int(v_stream.get("width") or 0) if v_stream else 0
    height = int(v_stream.get("height") or 0) if v_stream else 0
    fps = _parse_fps(v_stream.get("avg_frame_rate") or v_stream.get("r_frame_rate")) if v_stream else 0.0
    v_codec = str(v_stream.get("codec_name") or "") if v_stream else ""
    pix_fmt = str(v_stream.get("pix_fmt") or "") if v_stream else ""

    if not v_stream:
        issues.append("No video stream found")
    else:
        if v_codec != "h264":
            issues.append(f"Expected h264 video codec, got {v_codec!r}")
        if pix_fmt and pix_fmt != "yuv420p":
            issues.append(f"Expected yuv420p pixel format for browser playback, got {pix_fmt!r}")
        if expected_width and expected_height:
            if width != expected_width or height != expected_height:
                issues.append(f"Expected resolution {expected_width}x{expected_height}, got {width}x{height}")
        else:
            spec = ASPECT_RATIOS.get(expected_aspect_ratio)
            if spec and (width != spec.width or height != spec.height):
                issues.append(f"Expected resolution {spec.width}x{spec.height}, got {width}x{height}")

    has_audio = a_stream is not None
    a_codec = str(a_stream.get("codec_name") or "") if a_stream else ""
    a_sr = int(a_stream.get("sample_rate") or 0) if a_stream else 0
    if not has_audio:
        issues.append("No audio stream found (Qwen3-TTS voiceover missing)")

    return QCReport(
        passed=len(issues) == 0,
        duration_sec=round(duration, 3),
        width=width,
        height=height,
        fps=fps,
        video_codec=v_codec,
        pixel_format=pix_fmt,
        audio_codec=a_codec,
        audio_sample_rate=a_sr,
        file_size_bytes=file_size,
        has_audio=has_audio,
        issues=issues,
        extra={"format_name": fmt.get("format_name", "")},
    )


def build_source_bundle(workspace: Path, dest_path: Path, max_total_bytes: int = 300_000) -> Path:
    """Collect key authored source files into a JSON dictionary for Web UI code inspection."""
    bundle: dict[str, str] = {}
    total = 0
    candidates: list[Path] = []
    for name in ("storyboard.json", "project.config.json", "public/manifest.json"):
        p = workspace / name
        if p.is_file():
            candidates.append(p)
    src_dir = workspace / "src"
    if src_dir.is_dir():
        for p in sorted(src_dir.rglob("*")):
            if p.is_file() and p.suffix in (".ts", ".tsx", ".css", ".json"):
                candidates.append(p)

    for p in candidates:
        rel = p.relative_to(workspace).as_posix()
        try:
            content = p.read_text(encoding="utf-8", errors="replace")
        except Exception:
            continue
        if total + len(content) > max_total_bytes:
            content = content[: max(0, max_total_bytes - total)] + "\n// ... truncated ..."
        bundle[rel] = content
        total += len(content)
        if total >= max_total_bytes:
            break

    dest_path.parent.mkdir(parents=True, exist_ok=True)
    dest_path.write_text(json.dumps(bundle, ensure_ascii=False, indent=2), encoding="utf-8")
    return dest_path
