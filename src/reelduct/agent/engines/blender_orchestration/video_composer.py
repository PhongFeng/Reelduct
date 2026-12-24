"""FFmpeg composer for Blender PNG frame sequences + Qwen3-TTS voiceover + Chinese subtitles + QC."""
from __future__ import annotations

import json
import math
import re
import struct
import subprocess
import wave
from pathlib import Path
from typing import Any

from reelduct.agent.engines.programmatic.qc import inspect_video_qc
from reelduct.core.models import AspectRatio, QCReport


def compute_wav_duration_and_envelope(wav_path: Path, fps: int = 24) -> tuple[float, list[float]]:
    """Return exact WAV duration (sec) and per-frame normalized RMS loudness envelope (0.0..1.0)."""
    if not wav_path.is_file():
        return 0.0, []
    try:
        with wave.open(str(wav_path), "rb") as wf:
            n_channels = wf.getnchannels()
            sampwidth = wf.getsampwidth()
            framerate = wf.getframerate()
            n_frames = wf.getnframes()
            duration = n_frames / float(framerate or 1)
            raw = wf.readframes(n_frames)
    except Exception:
        return 0.0, []

    if sampwidth != 2 or not raw or framerate <= 0:
        total_vframes = max(1, int(math.ceil(duration * max(1, fps))))
        return round(duration, 3), [0.0] * total_vframes

    total_samples = len(raw) // 2
    samples = struct.unpack(f"<{total_samples}h", raw)
    if n_channels > 1:
        mono = samples[::n_channels]
    else:
        mono = samples

    samples_per_vframe = max(1, int(round(framerate / float(max(1, fps)))))
    raw_rms: list[float] = []
    for i in range(0, len(mono), samples_per_vframe):
        chunk = mono[i : i + samples_per_vframe]
        if not chunk:
            continue
        sq = sum(s * s for s in chunk) / float(len(chunk))
        raw_rms.append(math.sqrt(sq) / 32768.0)

    peak = max(raw_rms) if raw_rms else 0.0
    if peak > 1e-4:
        norm = [round(min(1.0, v / peak), 3) for v in raw_rms]
    else:
        norm = [0.0 for _ in raw_rms]
    return round(duration, 3), norm


def _format_ass_ts(sec: float) -> str:
    sec = max(0.0, sec)
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = int(sec % 60)
    cs = int(round((sec - math.floor(sec)) * 100))
    if cs >= 100:
        cs = 99
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _wrap_subtitle(text: str, max_chars: int = 24) -> str:
    clean = re.sub(r"\s+", " ", (text or "").strip())
    if len(clean) <= max_chars:
        return clean
    lines: list[str] = []
    cur = ""
    for ch in clean:
        cur += ch
        if len(cur) >= max_chars and ch in "，。！？、；： ,.!?;:":
            lines.append(cur.strip())
            cur = ""
        elif len(cur) >= max_chars + 4:
            lines.append(cur.strip())
            cur = ""
    if cur.strip():
        lines.append(cur.strip())
    return r"\N".join(lines[:2])


def write_ass_subtitles(
    tracks: list[dict[str, Any]],
    dest_path: Path,
    *,
    width: int,
    height: int,
) -> Path | None:
    """Write a crisp, high-legibility ASS subtitle file for all narrated scenes."""
    events: list[str] = []
    for tr in tracks:
        text = str(tr.get("text") or "").strip()
        start = float(tr.get("start_sec") or 0.0)
        dur = float(tr.get("duration_sec") or 0.0)
        if not text or dur <= 0.1:
            continue
        # Split long narration across natural Chinese punctuation segments
        parts = [p.strip() for p in re.split(r"(?<=[。！？；!?])", text) if p.strip()]
        if not parts:
            parts = [text]
        total_chars = max(1, sum(len(p) for p in parts))
        cursor = start
        for part in parts:
            seg_dur = dur * (len(part) / float(total_chars))
            end = min(start + dur, cursor + max(0.6, seg_dur))
            wrapped = _wrap_subtitle(part, max_chars=22 if width < height else 26)
            events.append(
                f"Dialogue: 0,{_format_ass_ts(cursor)},{_format_ass_ts(end)},Default,,0,0,0,,{wrapped}"
            )
            cursor = end

    if not events:
        return None

    font_size = max(24, int(round(height * 0.042)))
    margin_v = max(28, int(round(height * 0.055)))
    ass = "\n".join(
        [
            "[Script Info]",
            "ScriptType: v4.00+",
            f"PlayResX: {width}",
            f"PlayResY: {height}",
            "ScaledBorderAndShadow: yes",
            "",
            "[V4+ Styles]",
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
            f"Style: Default,PingFang SC,{font_size},&H00FFFFFF,&H000000FF,&H00141820,&H7810141C,1,0,0,0,100,100,0,0,3,2.5,0,2,48,48,{margin_v},1",
            "",
            "[Events]",
            "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
            *events,
            "",
        ]
    )
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    dest_path.write_text(ass, encoding="utf-8")
    return dest_path


def _detect_frame_sequence(frames_dir: Path) -> tuple[Path, int, int]:
    """Detect sorted PNG frames and return (concat_list_file, frame_count, first_width_height_hint)."""
    pngs = sorted(p for p in frames_dir.glob("*.png") if p.is_file() and p.stat().st_size > 128)
    if not pngs:
        raise FileNotFoundError(f"No rendered PNG frames found in {frames_dir}")
    # Sort numerically by trailing digits so frame_10 follows frame_9
    def _sort_key(p: Path) -> tuple[int, str]:
        m = re.search(r"(\d+)$", p.stem)
        return (int(m.group(1)) if m else 0, p.name)

    pngs.sort(key=_sort_key)
    concat_file = frames_dir / "_frames_concat.txt"
    return concat_file, len(pngs), pngs


def compose_blender_video(
    *,
    frames_dir: Path,
    audio_tracks: list[dict[str, Any]],
    out_video: Path,
    out_poster: Path,
    fps: int = 24,
    width: int = 1280,
    height: int = 720,
    aspect_ratio: AspectRatio = "16:9",
    burn_subtitles: bool = True,
    bgm_path: Path | None = None,
    env: dict[str, str] | None = None,
) -> QCReport:
    """Assemble Blender PNG frames + aligned Qwen3-TTS audio tracks + ASS subtitles into final MP4."""
    pngs = sorted(
        (p for p in frames_dir.glob("*.png") if p.is_file() and p.stat().st_size > 128),
        key=lambda p: (int(m.group(1)) if (m := re.search(r"(\d+)$", p.stem)) else 0, p.name),
    )
    if not pngs:
        raise RuntimeError(f"Blender 帧目录为空，未找到 PNG 帧序列: {frames_dir}")

    out_video.parent.mkdir(parents=True, exist_ok=True)
    out_poster.parent.mkdir(parents=True, exist_ok=True)

    # Create FFmpeg concat demuxer file (handles arbitrary frame numbering cleanly)
    frame_dur = 1.0 / float(max(1, fps))
    concat_path = frames_dir / "_frames_concat.txt"
    lines: list[str] = []
    for p in pngs:
        safe = str(p.resolve()).replace("'", "'\\''")
        lines.append(f"file '{safe}'")
        lines.append(f"duration {frame_dur:.6f}")
    # Repeat final frame per FFmpeg concat demuxer spec
    last_safe = str(pngs[-1].resolve()).replace("'", "'\\''")
    lines.append(f"file '{last_safe}'")
    concat_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    video_dur = len(pngs) * frame_dur

    # Filter existing audio tracks
    valid_tracks = [
        tr for tr in audio_tracks if tr.get("wav_path") and Path(str(tr["wav_path"])).is_file()
    ]
    has_bgm = bool(bgm_path and bgm_path.is_file() and bgm_path.stat().st_size > 1000)
    max_audio_end = max(
        (float(tr.get("start_sec") or 0.0) + float(tr.get("duration_sec") or 0.0) for tr in valid_tracks),
        default=0.0,
    )
    total_dur = max(video_dur, max_audio_end)

    # Optional ASS subtitle burn-in
    ass_path: Path | None = None
    if burn_subtitles and valid_tracks:
        ass_path = write_ass_subtitles(
            valid_tracks,
            out_video.parent / "subtitles.ass",
            width=width,
            height=height,
        )

    # Build FFmpeg command
    cmd: list[str] = [
        "ffmpeg",
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        str(concat_path),
    ]

    for tr in valid_tracks:
        cmd.extend(["-i", str(tr["wav_path"])])

    bgm_input_idx: int | None = None
    if has_bgm and bgm_path is not None:
        bgm_input_idx = 1 + len(valid_tracks)
        cmd.extend(["-stream_loop", "-1", "-i", str(bgm_path)])

    # Always include a clean stereo silent bed so audio stream is guaranteed and spans full duration
    silent_input_idx = 1 + len(valid_tracks) + (1 if bgm_input_idx is not None else 0)
    cmd.extend(["-f", "lavfi", "-t", f"{total_dur + 0.25:.3f}", "-i", "anullsrc=r=44100:cl=stereo"])

    # Video filtergraph: normalize resolution/SAR + pad tail if audio slightly exceeds frame count + subtitles
    v_filters: list[str] = [
        f"scale={width}:{height}:force_original_aspect_ratio=decrease",
        f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=black",
        "setsar=1",
        f"fps={fps}",
    ]
    if total_dur > video_dur + 0.08:
        pad_sec = total_dur - video_dur
        v_filters.append(f"tpad=stop_mode=clone:stop_duration={pad_sec:.3f}")
    if ass_path and ass_path.is_file():
        # Escape path for FFmpeg libass filter
        esc_ass = str(ass_path.resolve()).replace("\\", "/").replace(":", r"\:").replace("'", r"\'")
        v_filters.append(f"ass='{esc_ass}'")
    v_filters.append("format=yuv420p")
    vf_chain = f"[0:v]{','.join(v_filters)}[vout]"

    # Audio filtergraph: delay each scene WAV to its exact start_sec, mix with silent bed, loudnorm -16 LUFS
    a_parts: list[str] = []
    mix_labels: list[str] = [f"[{silent_input_idx}:a]"]
    for idx, tr in enumerate(valid_tracks, start=1):
        delay_ms = max(0, int(round(float(tr.get("start_sec") or 0.0) * 1000)))
        a_parts.append(
            f"[{idx}:a]aformat=sample_rates=44100:channel_layouts=stereo,adelay={delay_ms}|{delay_ms}[a{idx}]"
        )
        mix_labels.append(f"[a{idx}]")

    if valid_tracks:
        a_parts.append(
            f"{''.join(mix_labels)}amix=inputs={len(mix_labels)}:duration=longest:dropout_transition=0:normalize=0,"
            f"highpass=f=70,loudnorm=I=-16:TP=-1.5:LRA=9[aout]"
        )
    elif bgm_input_idx is not None:
        fade_start = max(0.0, total_dur - 0.65)
        a_parts.append(
            f"[{bgm_input_idx}:a]aformat=sample_rates=44100:channel_layouts=stereo,"
            f"atrim=0:{total_dur:.3f},asetpts=PTS-STARTPTS,"
            f"afade=t=out:st={fade_start:.3f}:d=0.65,"
            f"loudnorm=I=-14:TP=-1.0:LRA=11[aout]"
        )
    else:
        a_parts.append(f"[{silent_input_idx}:a]anull[aout]")

    filter_complex = ";".join([vf_chain, *a_parts])
    cmd.extend(
        [
            "-filter_complex",
            filter_complex,
            "-map",
            "[vout]",
            "-map",
            "[aout]",
            "-c:v",
            "libx264",
            "-preset",
            "medium",
            "-crf",
            "18",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-ar",
            "44100",
            "-movflags",
            "+faststart",
            "-t",
            f"{total_dur:.3f}",
            str(out_video),
        ]
    )

    proc = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=300, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg 3D 封装失败 (exit {proc.returncode}): {proc.stderr.strip()[:500]}")

    # Extract crisp hero poster from ~35% into the sequence
    poster_src = pngs[min(len(pngs) - 1, max(0, int(len(pngs) * 0.35)))]
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(poster_src),
            "-vf",
            f"scale={width}:{height}:force_original_aspect_ratio=decrease,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=black",
            "-q:v",
            "3",
            str(out_poster),
        ],
        capture_output=True,
        env=env,
        timeout=30,
        check=False,
    )

    qc = inspect_video_qc(
        out_video,
        expected_aspect_ratio=aspect_ratio,
        expected_width=width,
        expected_height=height,
        env=env,
        min_duration_sec=1.5,
    )
    return qc
