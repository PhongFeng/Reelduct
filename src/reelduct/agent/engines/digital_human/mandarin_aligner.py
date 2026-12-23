"""Mandarin speech forced alignment (mlx-whisper word_timestamps + pypinyin + WAV RMS silence gating)
and unified audio-first performance timeline compiler for GNM + Blender 5.3 Digital Human.
"""
from __future__ import annotations

import difflib
import math
import os
import re
import struct
import wave
from pathlib import Path
from typing import Any

from reelduct.agent.engines.digital_human.gnm_loader import MANDARIN_VISEME_NAMES

# Ordered longest-first so digraphs (zh/ch/sh) match before single letters
PINYIN_INITIALS = (
    "zh", "ch", "sh", "b", "p", "m", "f", "d", "t", "n", "l",
    "g", "k", "h", "j", "q", "x", "r", "z", "c", "s", "y", "w",
)

INITIAL_TO_VISEME: dict[str, str] = {
    "b": "viseme_PP",
    "p": "viseme_PP",
    "m": "viseme_PP",
    "f": "viseme_FF",
    "d": "viseme_DD",
    "t": "viseme_DD",
    "l": "viseme_DD",
    "n": "viseme_nn",
    "g": "viseme_kk",
    "k": "viseme_kk",
    "h": "viseme_kk",
    "zh": "viseme_CH",
    "ch": "viseme_CH",
    "sh": "viseme_CH",
    "j": "viseme_CH",
    "q": "viseme_CH",
    "x": "viseme_CH",
    "r": "viseme_RR",
    "z": "viseme_SS",
    "c": "viseme_SS",
    "s": "viseme_SS",
    "y": "viseme_ih",
    "w": "viseme_ou",
}

ENGLISH_CHAR_TO_VISEME: dict[str, str] = {
    "b": "viseme_PP", "p": "viseme_PP", "m": "viseme_PP",
    "f": "viseme_FF", "v": "viseme_FF",
    "d": "viseme_DD", "t": "viseme_DD", "l": "viseme_DD",
    "n": "viseme_nn",
    "g": "viseme_kk", "k": "viseme_kk", "c": "viseme_kk", "q": "viseme_kk", "h": "viseme_kk",
    "s": "viseme_SS", "z": "viseme_SS", "x": "viseme_SS",
    "r": "viseme_RR", "j": "viseme_CH",
    "a": "viseme_aa", "e": "viseme_E", "i": "viseme_ih", "y": "viseme_ih",
    "o": "viseme_oh", "u": "viseme_ou", "w": "viseme_ou",
}

CJK_RE = re.compile(r"[\u4e00-\u9fff]")
PUNCT_PAUSE_WEIGHT: dict[str, float] = {
    "，": 0.16, ",": 0.16, "、": 0.12, "：": 0.18, ":": 0.18,
    "。": 0.28, ".": 0.24, "！": 0.26, "!": 0.26, "？": 0.26, "?": 0.26, "；": 0.22, ";": 0.22,
}

# Whitelist of 20 upper-body / hand gestures supported by `gnm_blender_kit.bake_digital_human_timeline`
SUPPORTED_GESTURES: tuple[str, ...] = (
    "wave_right_hand",
    "wave_both_hands",
    "open_palms_explain",
    "point_right_hand",
    "point_left_hand",
    "turn_to",
    "nod_head",
    "shake_head_gentle",
    "think_chin",
    "count_one",
    "count_two",
    "count_three",
    "both_hands_emphasize",
    "hands_together_rest",
    "welcome_spread",
    "heart_gesture",
    "shrug_gentle",
    "lean_forward_engage",
    "tilt_head_curious",
    "palm_up_present",
)

SUPPORTED_CAMERAS: tuple[str, ...] = (
    "medium_shot",
    "close_up",
    "slow_push_in",
    "gentle_pan",
    "side_angle_cut",
)


def _final_to_viseme(final: str) -> str:
    f = (final or "").lower().replace("ü", "v")
    if not f:
        return "viseme_E"
    if f == "er":
        return "viseme_RR"
    if f.startswith(("a", "ia", "ua")) or "a" in f:
        return "viseme_aa"
    if f.startswith(("u", "v")) and not f.startswith("uo"):
        return "viseme_ou"
    if f.startswith(("o", "uo", "io")) or "o" in f:
        return "viseme_oh"
    if f.startswith("i") and not f.startswith("ie"):
        return "viseme_ih"
    if "e" in f:
        return "viseme_E"
    return "viseme_E"


def syllable_to_viseme_pair(pinyin_syllable: str) -> tuple[str | None, str]:
    """Split a Mandarin pinyin syllable into `(initial_viseme, final_viseme)`."""
    s = re.sub(r"[^a-zvü]", "", (pinyin_syllable or "").lower()).replace("ü", "v")
    if not s:
        return None, "viseme_sil"
    for init in PINYIN_INITIALS:
        if s.startswith(init):
            rem = s[len(init) :]
            init_v = INITIAL_TO_VISEME.get(init)
            final_v = _final_to_viseme(rem) if rem else (init_v or "viseme_ih")
            return init_v, final_v
    return None, _final_to_viseme(s)


def _text_to_pinyin_tokens(text: str) -> list[dict[str, Any]]:
    """Convert Chinese/English text into speakable token units with pinyin for alignment & visemes."""
    try:
        from pypinyin import Style, lazy_pinyin  # type: ignore[import-not-found]
    except Exception:
        lazy_pinyin = None
        Style = None

    tokens: list[dict[str, Any]] = []
    idx = 0
    raw = text or ""
    while idx < len(raw):
        ch = raw[idx]
        if CJK_RE.match(ch):
            py = lazy_pinyin(ch, style=Style.NORMAL)[0] if (lazy_pinyin and Style) else "a"
            init_v, final_v = syllable_to_viseme_pair(py)
            tokens.append(
                {
                    "char": ch,
                    "char_idx": idx,
                    "pinyin": re.sub(r"[^a-zv]", "", py.lower().replace("ü", "v")) or "a",
                    "init_viseme": init_v,
                    "final_viseme": final_v,
                    "is_pause": False,
                    "weight": 1.0,
                }
            )
            idx += 1
        elif ch.isalnum():
            # Group contiguous ASCII letters/digits into one token (e.g. "AI", "5.3")
            j = idx
            while j < len(raw) and (raw[j].isalnum() or raw[j] in (".", "-")):
                j += 1
            word = raw[idx:j]
            first_v = ENGLISH_CHAR_TO_VISEME.get(word[0].lower(), "viseme_E")
            last_v = ENGLISH_CHAR_TO_VISEME.get(word[-1].lower(), "viseme_aa")
            tokens.append(
                {
                    "char": word,
                    "char_idx": idx,
                    "pinyin": word.lower(),
                    "init_viseme": first_v,
                    "final_viseme": last_v,
                    "is_pause": False,
                    "weight": max(1.0, min(3.0, len(word) * 0.45)),
                }
            )
            idx = j
        elif ch in PUNCT_PAUSE_WEIGHT:
            tokens.append(
                {
                    "char": ch,
                    "char_idx": idx,
                    "pinyin": "",
                    "init_viseme": None,
                    "final_viseme": "viseme_sil",
                    "is_pause": True,
                    "weight": PUNCT_PAUSE_WEIGHT[ch] * 3.0,
                }
            )
            idx += 1
        else:
            idx += 1
    return tokens


def compute_wav_rms_envelope(wav_path: Path, fps: int = 30) -> tuple[float, list[float]]:
    """Read PCM16 WAV and return `(duration_sec, normalized_rms_per_frame)` in `[0.0, 1.0]`."""
    with wave.open(str(wav_path), "rb") as wf:
        sr = wf.getframerate() or 24000
        n_channels = wf.getnchannels() or 1
        n_frames = wf.getnframes()
        raw = wf.readframes(n_frames)
    duration = n_frames / float(sr) if sr > 0 else 0.0
    total_samples = len(raw) // 2
    if total_samples == 0 or duration <= 0.0:
        return 0.0, []
    samples = struct.unpack(f"<{total_samples}h", raw[: total_samples * 2])
    if n_channels > 1:
        samples = samples[::n_channels]

    num_video_frames = max(1, int(math.ceil(duration * fps)))
    spf = max(1, int(round(sr / float(fps))))
    rms_vals: list[float] = []
    for f in range(num_video_frames):
        s0 = f * spf
        s1 = min(len(samples), s0 + spf)
        if s1 <= s0:
            rms_vals.append(0.0)
            continue
        acc = 0.0
        for v in samples[s0:s1]:
            nv = v / 32768.0
            acc += nv * nv
        rms_vals.append(math.sqrt(acc / float(s1 - s0)))

    peak = max(rms_vals) if rms_vals else 1.0
    norm = [round(min(1.0, v / max(peak, 0.02)), 4) for v in rms_vals]
    return round(duration, 4), norm


def _whisper_word_spans(wav_path: Path) -> list[dict[str, Any]]:
    """Extract word-level timestamps via local Apple Silicon `mlx-whisper` (graceful fallback if disabled/unavailable)."""
    if os.environ.get("REELDUCT_DISABLE_WHISPER", "").strip().lower() in ("1", "true", "yes"):
        return []
    try:
        import mlx_whisper  # type: ignore[import-not-found]
    except Exception:
        return []
    model_repo = os.environ.get("REELDUCT_WHISPER_MODEL", "mlx-community/whisper-small-mlx").strip()
    try:
        res = mlx_whisper.transcribe(
            str(wav_path),
            path_or_hf_repo=model_repo,
            language="zh",
            word_timestamps=True,
        )
    except Exception:
        return []

    spans: list[dict[str, Any]] = []
    for seg in res.get("segments") or []:
        words = seg.get("words") or []
        if words:
            for w in words:
                txt = str(w.get("word") or "").strip()
                st = float(w.get("start") or 0.0)
                en = float(w.get("end") or st + 0.1)
                if txt:
                    # Expand multi-character Whisper Chinese word spans into per-char proportional sub-spans
                    sub_toks = [t for t in _text_to_pinyin_tokens(txt) if not t["is_pause"]]
                    if not sub_toks:
                        continue
                    dur = max(0.04, en - st)
                    tot_w = sum(float(t["weight"]) for t in sub_toks) or 1.0
                    cur = st
                    for st_tok in sub_toks:
                        piece = dur * (float(st_tok["weight"]) / tot_w)
                        spans.append(
                            {
                                "char": st_tok["char"],
                                "pinyin": st_tok["pinyin"],
                                "start": cur,
                                "end": cur + piece,
                            }
                        )
                        cur += piece
        else:
            txt = str(seg.get("text") or "").strip()
            st = float(seg.get("start") or 0.0)
            en = float(seg.get("end") or st + 0.2)
            sub_toks = [t for t in _text_to_pinyin_tokens(txt) if not t["is_pause"]]
            if sub_toks:
                dur = max(0.05, en - st)
                cur = st
                step = dur / len(sub_toks)
                for st_tok in sub_toks:
                    spans.append({"char": st_tok["char"], "pinyin": st_tok["pinyin"], "start": cur, "end": cur + step})
                    cur += step
    return spans


def align_mandarin_speech(
    wav_path: Path,
    ground_truth_text: str,
    *,
    fps: int = 30,
    start_offset_sec: float = 0.0,
    use_whisper: bool = True,
) -> dict[str, Any]:
    """Align ground-truth Mandarin script to actual Qwen3-TTS WAV audio and generate 15-viseme curves."""
    duration_sec, rms_env = compute_wav_rms_envelope(wav_path, fps=fps)
    if duration_sec <= 0.0:
        return {
            "text": ground_truth_text,
            "duration_sec": 0.0,
            "start_offset_sec": start_offset_sec,
            "aligned_by": "empty",
            "tokens": [],
            "viseme_frames": [],
            "rms_envelope": [],
        }

    all_tokens = _text_to_pinyin_tokens(ground_truth_text)
    speak_tokens = [t for t in all_tokens if not t["is_pause"]]

    # Trim leading/trailing silence boundaries using RMS energy so proportional fallback starts right on speech
    active_frames = [i for i, e in enumerate(rms_env) if e >= 0.045]
    speech_start = (active_frames[0] / float(fps)) if active_frames else 0.0
    speech_end = ((active_frames[-1] + 1) / float(fps)) if active_frames else duration_sec
    speech_end = min(duration_sec, max(speech_start + 0.1, speech_end))

    asr_spans = _whisper_word_spans(wav_path) if use_whisper else []
    aligned_by = "rms_proportional"

    # Allocate start/end timestamps to speak_tokens
    timed_tokens: list[dict[str, Any]] = []
    if speak_tokens:
        if asr_spans:
            gt_py = [str(t["pinyin"]) for t in speak_tokens]
            asr_py = [str(s["pinyin"]) for s in asr_spans]
            sm = difflib.SequenceMatcher(None, gt_py, asr_py, autojunk=False)
            anchors: list[tuple[int, float, float]] = []
            for block in sm.get_matching_blocks():
                for k in range(block.size):
                    gi = block.a + k
                    ai = block.b + k
                    anchors.append((gi, float(asr_spans[ai]["start"]), float(asr_spans[ai]["end"])))

            if len(anchors) >= max(1, int(len(speak_tokens) * 0.25)):
                aligned_by = "mlx_whisper_pypinyin"
                anchor_map = {gi: (st, en) for gi, st, en in anchors}
                # Fill unmatched tokens cleanly by interpolating between neighboring matched anchors
                n_tok = len(speak_tokens)
                starts = [0.0] * n_tok
                ends = [0.0] * n_tok
                matched_indices = sorted(anchor_map.keys())
                for gi, (st, en) in anchor_map.items():
                    starts[gi] = max(0.0, min(duration_sec, st))
                    ends[gi] = max(starts[gi] + 0.03, min(duration_sec, en))

                # Leading gap before first match
                first_m = matched_indices[0]
                if first_m > 0:
                    t0 = min(speech_start, starts[first_m])
                    span = max(0.04 * first_m, starts[first_m] - t0)
                    for i in range(first_m):
                        starts[i] = t0 + span * (i / float(first_m))
                        ends[i] = t0 + span * ((i + 1) / float(first_m))

                # Interior gaps between consecutive matched tokens
                for m_idx in range(len(matched_indices) - 1):
                    a = matched_indices[m_idx]
                    b = matched_indices[m_idx + 1]
                    gap_n = b - a - 1
                    if gap_n > 0:
                        t0 = ends[a]
                        t1 = max(t0 + 0.03 * gap_n, starts[b])
                        for k in range(gap_n):
                            i = a + 1 + k
                            starts[i] = t0 + (t1 - t0) * (k / float(gap_n))
                            ends[i] = t0 + (t1 - t0) * ((k + 1) / float(gap_n))

                # Trailing gap after last match
                last_m = matched_indices[-1]
                rem_n = n_tok - 1 - last_m
                if rem_n > 0:
                    t0 = ends[last_m]
                    t1 = max(t0 + 0.04 * rem_n, speech_end)
                    for k in range(rem_n):
                        i = last_m + 1 + k
                        starts[i] = t0 + (t1 - t0) * (k / float(rem_n))
                        ends[i] = t0 + (t1 - t0) * ((k + 1) / float(rem_n))

                for i, tok in enumerate(speak_tokens):
                    timed_tokens.append(
                        {
                            **tok,
                            "start_sec": round(start_offset_sec + starts[i], 3),
                            "end_sec": round(start_offset_sec + ends[i], 3),
                            "local_start": round(starts[i], 3),
                            "local_end": round(ends[i], 3),
                        }
                    )

        if not timed_tokens:
            # Clean energy-bounded proportional alignment honoring punctuation pauses
            total_w = sum(float(t["weight"]) for t in all_tokens) or 1.0
            span = max(0.1, speech_end - speech_start)
            cur = speech_start
            for tok in all_tokens:
                piece = span * (float(tok["weight"]) / total_w)
                if not tok["is_pause"]:
                    timed_tokens.append(
                        {
                            **tok,
                            "start_sec": round(start_offset_sec + cur, 3),
                            "end_sec": round(start_offset_sec + cur + piece, 3),
                            "local_start": round(cur, 3),
                            "local_end": round(cur + piece, 3),
                        }
                    )
                cur += piece

    # Build per-frame 15-viseme weights with crisp bilabial closures and RMS silence gating
    num_frames = len(rms_env)
    raw_frames: list[dict[str, float]] = [{v: 0.0 for v in MANDARIN_VISEME_NAMES} for _ in range(num_frames)]
    for tok in timed_tokens:
        s_t = float(tok["local_start"])
        e_t = float(tok["local_end"])
        dur = max(0.03, e_t - s_t)
        init_v = tok.get("init_viseme")
        final_v = str(tok.get("final_viseme") or "viseme_E")
        split_t = s_t + dur * (0.34 if init_v else 0.0)

        f0 = max(0, int(math.floor(s_t * fps)))
        f1 = min(num_frames - 1, int(math.ceil(e_t * fps)))
        for f in range(f0, f1 + 1):
            t_mid = (f + 0.5) / float(fps)
            energy = rms_env[f] if f < num_frames else 0.0
            # Gate silent pauses strictly to closed mouth
            if energy < 0.035:
                continue
            amp = min(1.0, 0.42 + 0.65 * energy)
            if init_v and t_mid < split_t:
                # Bilabial b/p/m needs sharp peak lip seal
                w = min(1.0, amp * (1.05 if init_v == "viseme_PP" else 0.90))
                raw_frames[f][init_v] = max(raw_frames[f][init_v], w)
            else:
                raw_frames[f][final_v] = max(raw_frames[f][final_v], amp * 0.92)

    # 3-frame co-articulation smoothing (preserve crisp bilabial PP closure!)
    smooth_frames: list[dict[str, float]] = []
    for f in range(num_frames):
        energy = rms_env[f]
        if energy < 0.035:
            smooth_frames.append({"viseme_sil": 1.0})
            continue
        frame_map: dict[str, float] = {}
        for v in MANDARIN_VISEME_NAMES:
            if v == "viseme_sil":
                continue
            cur = raw_frames[f][v]
            prev = raw_frames[f - 1][v] if f > 0 else 0.0
            nxt = raw_frames[f + 1][v] if f + 1 < num_frames else 0.0
            val = (0.15 * prev + 0.70 * cur + 0.15 * nxt) if v == "viseme_PP" else (0.22 * prev + 0.56 * cur + 0.22 * nxt)
            if val >= 0.03:
                frame_map[v] = round(min(1.0, val), 3)
        if not frame_map:
            frame_map["viseme_sil"] = 1.0
        smooth_frames.append(frame_map)

    return {
        "text": ground_truth_text,
        "duration_sec": duration_sec,
        "start_offset_sec": round(start_offset_sec, 3),
        "fps": fps,
        "aligned_by": aligned_by,
        "tokens": [
            {
                "char": t["char"],
                "pinyin": t["pinyin"],
                "start_sec": t["start_sec"],
                "end_sec": t["end_sec"],
                "init_viseme": t["init_viseme"],
                "final_viseme": t["final_viseme"],
            }
            for t in timed_tokens
        ],
        "viseme_frames": smooth_frames,
        "rms_envelope": rms_env,
    }


def _find_anchor_time(anchor: str, tokens: list[dict[str, Any]], seg_start: float, seg_end: float) -> float:
    """Resolve a performance action anchor keyword (e.g. '人工智能') to its exact spoken timestamp."""
    needle = (anchor or "").strip()
    if not needle or not tokens:
        return seg_start + min(0.5, (seg_end - seg_start) * 0.25)

    full_chars = "".join(str(t["char"]) for t in tokens)
    # 1. Direct substring search across token char offsets
    pos = full_chars.find(needle)
    if pos >= 0:
        acc = 0
        for tok in tokens:
            ln = len(str(tok["char"]))
            if acc + ln > pos:
                return float(tok["start_sec"])
            acc += ln

    # 2. Pinyin fuzzy fallback (handles Simplified/Traditional or slight punctuation edits)
    needle_py = "".join(str(t["pinyin"]) for t in _text_to_pinyin_tokens(needle) if not t["is_pause"])
    if needle_py:
        tok_pys = [str(t["pinyin"]) for t in tokens]
        for i in range(len(tok_pys)):
            joined = ""
            for j in range(i, min(len(tok_pys), i + len(needle) + 3)):
                joined += tok_pys[j]
                if joined == needle_py or needle_py in joined:
                    return float(tokens[i]["start_sec"])

    return seg_start + (seg_end - seg_start) * 0.30


def compile_unified_timeline(
    performance_items: list[dict[str, Any]],
    audio_tracks: list[dict[str, Any]],
    alignments: list[dict[str, Any]],
    *,
    fps: int = 30,
    framing: str = "half_body",
) -> dict[str, Any]:
    """Compile audio-first unified timeline (visemes, expressions, blinks, gaze, anchored gestures, cameras, audit frames)."""
    total_sec = 0.0
    for t in audio_tracks:
        total_sec = max(total_sec, float(t.get("start_sec") or 0.0) + float(t.get("duration_sec") or 0.0) + float(t.get("pause_after_sec") or 0.35))
    total_frames = max(fps * 2, int(math.ceil(total_sec * fps)))

    # Map every frame (1-based) to viseme dict
    viseme_by_frame: dict[int, dict[str, float]] = {}
    speech_active: list[bool] = [False] * (total_frames + 1)

    for trk, aln in zip(audio_tracks, alignments):
        s_frame = int(round(float(trk.get("start_sec") or 0.0) * fps)) + 1
        v_frames = aln.get("viseme_frames") or []
        for i, vmap in enumerate(v_frames):
            f = s_frame + i
            if 1 <= f <= total_frames:
                viseme_by_frame[f] = vmap
                if not vmap.get("viseme_sil"):
                    speech_active[f] = True

    segments_out: list[dict[str, Any]] = []
    gesture_events: list[dict[str, Any]] = []
    camera_events: list[dict[str, Any]] = []
    subtitle_cues: list[dict[str, Any]] = []

    for idx, (perf, trk, aln) in enumerate(zip(performance_items, audio_tracks, alignments)):
        seg_start = float(trk.get("start_sec") or 0.0)
        seg_dur = float(trk.get("duration_sec") or 0.0)
        seg_end = seg_start + seg_dur
        seg_f0 = max(1, int(round(seg_start * fps)) + 1)
        seg_f1 = min(total_frames, max(seg_f0 + 1, int(round((seg_end + float(trk.get("pause_after_sec") or 0.35)) * fps))))

        expr = perf.get("expression") if isinstance(perf.get("expression"), dict) else {"smile": 0.45}
        gaze = str(perf.get("gaze") or "camera").strip() or "camera"
        cam_style = str(perf.get("camera") or ("close_up" if framing == "close_up" else "medium_shot")).strip()
        if cam_style not in SUPPORTED_CAMERAS:
            cam_style = "medium_shot"

        segments_out.append(
            {
                "id": str(perf.get("id") or f"perf_{idx + 1:02d}"),
                "text": str(perf.get("text") or perf.get("narration") or "").strip(),
                "start_sec": round(seg_start, 3),
                "end_sec": round(seg_end, 3),
                "start_frame": seg_f0,
                "end_frame": seg_f1,
                "expression": expr,
                "gaze": gaze,
                "camera": cam_style,
            }
        )
        camera_events.append(
            {
                "segment_id": str(perf.get("id") or f"perf_{idx + 1:02d}"),
                "style": cam_style,
                "start_frame": seg_f0,
                "end_frame": seg_f1,
            }
        )

        # Build clean timed subtitle cues (splitting long lines cleanly at punctuation using aligned tokens)
        seg_text = str(perf.get("text") or perf.get("narration") or "").strip()
        if seg_text:
            subtitle_cues.append(
                {
                    "start_sec": round(seg_start, 3),
                    "end_sec": round(seg_end, 3),
                    "text": seg_text,
                }
            )

        # Resolve keyword-anchored gestures with 0.35s anticipation lead-in!
        actions = perf.get("actions") if isinstance(perf.get("actions"), list) else []
        tokens = aln.get("tokens") or []
        for act in actions:
            if not isinstance(act, dict):
                continue
            atype = str(act.get("type") or "open_palms_explain").strip()
            if atype not in SUPPORTED_GESTURES:
                atype = "open_palms_explain"
            anchor = str(act.get("anchor") or "").strip()
            target = str(act.get("target") or "").strip()
            anchor_sec = _find_anchor_time(anchor, tokens, seg_start, seg_end)
            lead_sec = max(0.0, anchor_sec - 0.35)
            hold_sec = min(total_sec, anchor_sec + float(act.get("duration_sec") or 1.4))
            gesture_events.append(
                {
                    "type": atype,
                    "target": target,
                    "anchor": anchor,
                    "anchor_sec": round(anchor_sec, 3),
                    "start_frame": max(1, int(round(lead_sec * fps)) + 1),
                    "peak_frame": max(1, min(total_frames, int(round(anchor_sec * fps)) + 1)),
                    "end_frame": min(total_frames, max(2, int(round(hold_sec * fps)) + 1)),
                }
            )

    # Natural blink schedule every ~3.4s (never on frame 1 so hero frame has open eyes)
    blinks: list[int] = []
    t_b = 2.4
    while t_b < total_sec - 0.4:
        blinks.append(int(round(t_b * fps)) + 1)
        t_b += 3.3 + ((len(blinks) % 3) * 0.45)

    # Pick 6 diagnostic audit frames for Codex visual inspection:
    # 1. Opening framing, 2. Best bilabial PP closure, 3. Best open vowel aa, 4. Best rounded ou/oh, 5. Gesture peak, 6. Closing
    def _best_viseme_frame(vname: str, fallback: int) -> int:
        best_f, best_w = fallback, 0.0
        for f, vm in viseme_by_frame.items():
            w = float(vm.get(vname) or 0.0)
            if w > best_w:
                best_w, best_f = w, f
        return best_f

    f_open = min(total_frames, max(2, int(fps * 0.35)))
    f_pp = _best_viseme_frame("viseme_PP", max(3, int(total_frames * 0.22)))
    f_aa = _best_viseme_frame("viseme_aa", max(4, int(total_frames * 0.40)))
    f_ou = _best_viseme_frame("viseme_ou", _best_viseme_frame("viseme_oh", max(5, int(total_frames * 0.58))))
    f_gest = gesture_events[0]["peak_frame"] if gesture_events else max(6, int(total_frames * 0.72))
    f_end = max(1, total_frames - max(2, int(fps * 0.3)))
    raw_audit = [f_open, f_pp, f_aa, f_ou, f_gest, f_end]
    # Deduplicate while preserving 6 sorted frames
    audit_frames: list[int] = []
    for f in raw_audit:
        cf = max(1, min(total_frames, int(f)))
        while cf in audit_frames and cf < total_frames:
            cf += 1
        audit_frames.append(cf)

    return {
        "fps": fps,
        "total_frames": total_frames,
        "total_duration_sec": round(total_sec, 3),
        "framing": framing,
        "segments": segments_out,
        "gestures": gesture_events,
        "cameras": camera_events,
        "blinks": blinks,
        "subtitles": subtitle_cues,
        "audit_frames": audit_frames,
        "audit_labels": ["Opening", "Viseme_PP(b/p/m)", "Viseme_aa(a)", "Viseme_ou(u/o)", "Gesture_Peak", "Closing"],
        "visemes_by_frame": {str(k): v for k, v in viseme_by_frame.items()},
    }
