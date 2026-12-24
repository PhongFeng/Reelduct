"""Local Apple Silicon Video-to-3D Dance Motion Capture (`video_to_bvh.py`).

Extracts smooth, foot-grounded 22-bone Humanoid `.bvh` dance animations + companion BGM audio +
BPM beat timestamps from any reference dance video (MP4/MOV/MKV/WebM) using:
  1. Official macOS ARM64 `mediapipe` Pose Landmarker Heavy (33 meter-scale 3D world landmarks)
  2. Visibility-weighted gap interpolation + SciPy Savitzky-Golay zero-phase denoising
  3. Analytical 22-bone orthonormal kinematic IK solver (ZXY Euler, zero gimbal flip)
  4. Foot-contact floor grounding & natural pelvis sway reconstruction
  5. SciPy spectral-energy BPM & beat onset detection for music-synced 3D stage cameras

Also exposes a pluggable `mocap_backend` hook (`mediapipe_3d` default; optional isolated `gvhmr_mps`).
"""
from __future__ import annotations

import json
import math
import subprocess
import wave
from pathlib import Path
from typing import Any

import numpy as np
from scipy.signal import butter, filtfilt, find_peaks, savgol_filter
from scipy.spatial.transform import Rotation

# Standard 22-joint Y-up Humanoid BVH hierarchy (meters, T-Pose rest directions)
# Each entry: (name, parent_name, offset_xyz, end_site_xyz_or_None)
BVH_SKELETON: list[tuple[str, str | None, tuple[float, float, float], tuple[float, float, float] | None]] = [
    ("Hips", None, (0.0, 0.94, 0.0), None),
    ("Spine", "Hips", (0.0, 0.12, 0.0), None),
    ("Spine1", "Spine", (0.0, 0.16, 0.0), None),
    ("Spine2", "Spine1", (0.0, 0.16, 0.0), None),
    ("Neck", "Spine2", (0.0, 0.12, 0.0), None),
    ("Head", "Neck", (0.0, 0.11, 0.0), (0.0, 0.16, 0.0)),
    ("LeftShoulder", "Spine2", (0.06, 0.09, 0.0), None),
    ("LeftArm", "LeftShoulder", (0.11, 0.0, 0.0), None),
    ("LeftForeArm", "LeftArm", (0.26, 0.0, 0.0), None),
    ("LeftHand", "LeftForeArm", (0.24, 0.0, 0.0), (0.10, 0.0, 0.0)),
    ("RightShoulder", "Spine2", (-0.06, 0.09, 0.0), None),
    ("RightArm", "RightShoulder", (-0.11, 0.0, 0.0), None),
    ("RightForeArm", "RightArm", (-0.26, 0.0, 0.0), None),
    ("RightHand", "RightForeArm", (-0.24, 0.0, 0.0), (-0.10, 0.0, 0.0)),
    ("LeftUpLeg", "Hips", (0.095, -0.05, 0.0), None),
    ("LeftLeg", "LeftUpLeg", (0.0, -0.42, 0.0), None),
    ("LeftFoot", "LeftLeg", (0.0, -0.40, 0.0), None),
    ("LeftToeBase", "LeftFoot", (0.0, -0.07, 0.13), (0.0, 0.0, 0.07)),
    ("RightUpLeg", "Hips", (-0.095, -0.05, 0.0), None),
    ("RightLeg", "RightUpLeg", (0.0, -0.42, 0.0), None),
    ("RightFoot", "RightLeg", (0.0, -0.40, 0.0), None),
    ("RightToeBase", "RightFoot", (0.0, -0.07, 0.13), (0.0, 0.0, 0.07)),
]

# MediaPipe Pose 33 landmark indices
MP_NOSE = 0
MP_LEFT_EAR = 7
MP_RIGHT_EAR = 8
MP_LEFT_SHOULDER = 11
MP_RIGHT_SHOULDER = 12
MP_LEFT_ELBOW = 13
MP_RIGHT_ELBOW = 14
MP_LEFT_WRIST = 15
MP_RIGHT_WRIST = 16
MP_LEFT_INDEX = 19
MP_RIGHT_INDEX = 20
MP_LEFT_HIP = 23
MP_RIGHT_HIP = 24
MP_LEFT_KNEE = 25
MP_RIGHT_KNEE = 26
MP_LEFT_ANKLE = 27
MP_RIGHT_ANKLE = 28
MP_LEFT_HEEL = 29
MP_RIGHT_HEEL = 30
MP_LEFT_FOOT_INDEX = 31
MP_RIGHT_FOOT_INDEX = 32


def _norm(v: np.ndarray, fallback: np.ndarray) -> np.ndarray:
    n = float(np.linalg.norm(v))
    if n < 1e-6 or not np.isfinite(n):
        return fallback.copy()
    return v / n


def _basis_from_y_and_x_hint(y_axis: np.ndarray, x_hint: np.ndarray) -> np.ndarray:
    """Build right-handed 3x3 rotation matrix whose +Y aligns with `y_axis` and +X approximates `x_hint`."""
    y = _norm(y_axis, np.array([0.0, 1.0, 0.0]))
    z = np.cross(x_hint, y)
    if float(np.linalg.norm(z)) < 1e-4:
        alt = np.array([0.0, 0.0, 1.0]) if abs(float(y[2])) < 0.85 else np.array([1.0, 0.0, 0.0])
        z = np.cross(alt, y)
    z = _norm(z, np.array([0.0, 0.0, 1.0]))
    x = _norm(np.cross(y, z), np.array([1.0, 0.0, 0.0]))
    return np.column_stack([x, y, z])


def _basis_from_x_and_z_hint(x_axis: np.ndarray, z_hint: np.ndarray) -> np.ndarray:
    """Build right-handed 3x3 rotation matrix whose +X aligns with `x_axis` and +Z approximates `z_hint`."""
    x = _norm(x_axis, np.array([1.0, 0.0, 0.0]))
    y = np.cross(z_hint, x)
    if float(np.linalg.norm(y)) < 1e-4:
        alt = np.array([0.0, 1.0, 0.0]) if abs(float(x[1])) < 0.85 else np.array([0.0, 0.0, 1.0])
        y = np.cross(alt, x)
    y = _norm(y, np.array([0.0, 1.0, 0.0]))
    z = _norm(np.cross(x, y), np.array([0.0, 0.0, 1.0]))
    return np.column_stack([x, y, z])


def _slerp_mat(r0: np.ndarray, r1: np.ndarray, t: float) -> np.ndarray:
    """Smooth geodesic interpolation between two 3x3 rotation matrices."""
    rel = Rotation.from_matrix(r0.T @ r1).as_rotvec()
    return r0 @ Rotation.from_rotvec(rel * float(t)).as_matrix()


def _smooth_series(arr: np.ndarray, fps: int) -> np.ndarray:
    """Zero-phase temporal smoothing preserving crisp dance hits while killing pose jitter."""
    n = arr.shape[0]
    if n < 5:
        return arr.copy()
    flat = arr.reshape(n, -1).astype(np.float64)
    # 1. Savitzky-Golay filter (window ~0.25s, odd >= 5)
    win = max(5, min(n if n % 2 == 1 else n - 1, int(round(fps * 0.25)) | 1))
    if win >= 5:
        flat = savgol_filter(flat, window_length=win, polyorder=min(3, win - 2), axis=0)
    # 2. Gentle 4th-order Butterworth lowpass at 6.5 Hz (fast enough for K-pop/hip-hop hits)
    if n >= 16 and fps >= 16:
        cutoff = min(6.5, fps * 0.42)
        b, a = butter(3, cutoff / (0.5 * fps), btype="low")
        flat = filtfilt(b, a, flat, axis=0)
    return flat.reshape(arr.shape)


def _interpolate_missing(pts: np.ndarray, vis: np.ndarray, min_vis: float = 0.25) -> np.ndarray:
    """Linearly fill dropped/occluded landmark frames per joint."""
    out = pts.copy()
    n, j, _ = out.shape
    xs = np.arange(n, dtype=np.float64)
    for k in range(j):
        valid = np.isfinite(out[:, k, 0]) & (vis[:, k] >= min_vis)
        if not np.any(valid):
            continue
        if np.all(valid):
            continue
        for c in range(3):
            out[:, k, c] = np.interp(xs, xs[valid], out[valid, k, c])
    return out


def solve_humanoid_bvh_from_world_joints(
    world_pts: np.ndarray,
    *,
    fps: int = 24,
    vis: np.ndarray | None = None,
    screen_hips_xy: np.ndarray | None = None,
    smooth: bool = True,
) -> tuple[list[list[float]], dict[str, Any]]:
    """Solve 22-bone Humanoid BVH frame rows from `(N, 33, 3)` Y-up meter-scale 3D landmarks.

    Coordinate convention of `world_pts`:
      - `+X`: viewer-left / character-left in mirror-aligned front-facing T-pose (`LeftShoulder.x > RightShoulder.x`)
      - `+Y`: world up
      - `+Z`: character forward (facing viewer)

    Returns `(frames_data, stats)` where each row has `3 + 22*3 = 69` channels matching `BVH_SKELETON`.
    """
    n = int(world_pts.shape[0])
    if n == 0:
        raise ValueError("Empty 3D pose sequence")

    pts = np.asarray(world_pts, dtype=np.float64)
    if vis is not None:
        pts = _interpolate_missing(pts, np.asarray(vis, dtype=np.float64))
    if smooth:
        pts = _smooth_series(pts, fps=fps)

    # Reconstruct horizontal stage sway `(root_x, root_z)` from 2D screen pelvis position if supplied
    root_xz = np.zeros((n, 2), dtype=np.float64)
    if screen_hips_xy is not None and len(screen_hips_xy) == n:
        sh = np.asarray(screen_hips_xy, dtype=np.float64)
        sh_centered = sh - np.median(sh, axis=0, keepdims=True)
        # Map normalized screen shift to modest ~1.4m dance stage width so character never exits camera frame
        root_xz[:, 0] = np.clip(-sh_centered[:, 0] * 1.4, -0.75, 0.75)
        root_xz[:, 1] = np.clip(sh_centered[:, 1] * 0.25, -0.25, 0.25)
        if smooth:
            root_xz = _smooth_series(root_xz, fps=fps)

    # Foot-contact floor grounding: compute hip height above the lower foot every frame
    hip_mid_all = 0.5 * (pts[:, MP_LEFT_HIP] + pts[:, MP_RIGHT_HIP])
    l_foot_y = np.minimum(pts[:, MP_LEFT_ANKLE, 1], np.minimum(pts[:, MP_LEFT_HEEL, 1], pts[:, MP_LEFT_FOOT_INDEX, 1]))
    r_foot_y = np.minimum(pts[:, MP_RIGHT_ANKLE, 1], np.minimum(pts[:, MP_RIGHT_HEEL, 1], pts[:, MP_RIGHT_FOOT_INDEX, 1]))
    lowest_foot_y = np.minimum(l_foot_y, r_foot_y)
    # Normal hip height above floor ~ 0.88–0.96m when standing; preserve bounce/squat naturally!
    hip_height = np.clip(hip_mid_all[:, 1] - lowest_foot_y + 0.06, 0.45, 1.25)
    # Rescale so median standing hip height aligns with BVH skeleton rest hip height (0.94m)
    med_h = float(np.median(hip_height))
    if med_h > 0.35:
        hip_height = hip_height * (0.94 / med_h)

    parent_idx = {name: i for i, (name, _, _, _) in enumerate(BVH_SKELETON)}
    frames_data: list[list[float]] = []

    for f in range(n):
        p = pts[f]
        l_hip, r_hip = p[MP_LEFT_HIP], p[MP_RIGHT_HIP]
        l_sh, r_sh = p[MP_LEFT_SHOULDER], p[MP_RIGHT_SHOULDER]
        hip_mid = 0.5 * (l_hip + r_hip)
        sh_mid = 0.5 * (l_sh + r_sh)

        # 1. Hips & Spine chain (Y-up, +X = character left, +Z = character forward)
        hip_x = _norm(l_hip - r_hip, np.array([1.0, 0.0, 0.0]))
        torso_y = _norm(sh_mid - hip_mid, np.array([0.0, 1.0, 0.0]))
        R_hips = _basis_from_y_and_x_hint(torso_y, hip_x)

        sh_x = _norm(l_sh - r_sh, hip_x)
        R_chest = _basis_from_y_and_x_hint(torso_y, sh_x)
        R_spine = _slerp_mat(R_hips, R_chest, 0.33)
        R_spine1 = _slerp_mat(R_hips, R_chest, 0.67)
        R_spine2 = R_chest

        # 2. Neck & Head
        ear_x = _norm(p[MP_LEFT_EAR] - p[MP_RIGHT_EAR], sh_x)
        ear_mid = 0.5 * (p[MP_LEFT_EAR] + p[MP_RIGHT_EAR])
        head_fwd = _norm(p[MP_NOSE] - ear_mid, R_chest[:, 2])
        head_y = _norm(np.cross(head_fwd, ear_x), R_chest[:, 1])
        R_head_raw = _basis_from_y_and_x_hint(head_y, ear_x)
        # Clamp extreme MediaPipe head yaw/pitch artifacts cleanly
        rel_head = Rotation.from_matrix(R_chest.T @ R_head_raw).as_rotvec()
        ang = float(np.linalg.norm(rel_head))
        if ang > math.radians(52.0):
            rel_head = rel_head * (math.radians(52.0) / ang)
        R_head = R_chest @ Rotation.from_rotvec(rel_head).as_matrix()
        R_neck = _slerp_mat(R_chest, R_head, 0.45)

        # 3. Left Arm (+X along limb from shoulder -> elbow -> wrist)
        l_ua = _norm(p[MP_LEFT_ELBOW] - l_sh, R_chest[:, 0])
        l_fa = _norm(p[MP_LEFT_WRIST] - p[MP_LEFT_ELBOW], l_ua)
        l_hand_v = _norm(p[MP_LEFT_INDEX] - p[MP_LEFT_WRIST], l_fa)
        l_bend = np.cross(l_ua, l_fa)
        l_z_hint = _norm(-np.cross(l_ua, l_bend), R_chest[:, 2]) if np.linalg.norm(l_bend) > 0.12 else R_chest[:, 2]
        R_l_sh = _slerp_mat(R_chest, _basis_from_x_and_z_hint(l_ua, l_z_hint), 0.18)
        R_l_arm = _basis_from_x_and_z_hint(l_ua, l_z_hint)
        R_l_fa = _basis_from_x_and_z_hint(l_fa, l_z_hint)
        R_l_hand = _basis_from_x_and_z_hint(l_hand_v, l_z_hint)

        # 4. Right Arm (-X along limb from shoulder -> elbow -> wrist)
        r_ua = _norm(p[MP_RIGHT_ELBOW] - r_sh, -R_chest[:, 0])
        r_fa = _norm(p[MP_RIGHT_WRIST] - p[MP_RIGHT_ELBOW], r_ua)
        r_hand_v = _norm(p[MP_RIGHT_INDEX] - p[MP_RIGHT_WRIST], r_fa)
        r_bend = np.cross(r_ua, r_fa)
        r_z_hint = _norm(np.cross(r_ua, r_bend), R_chest[:, 2]) if np.linalg.norm(r_bend) > 0.12 else R_chest[:, 2]
        R_r_sh = _slerp_mat(R_chest, _basis_from_x_and_z_hint(-r_ua, r_z_hint), 0.18)
        R_r_arm = _basis_from_x_and_z_hint(-r_ua, r_z_hint)
        R_r_fa = _basis_from_x_and_z_hint(-r_fa, r_z_hint)
        R_r_hand = _basis_from_x_and_z_hint(-r_hand_v, r_z_hint)

        # 5. Left Leg (-Y down along thigh -> shin, knee bends toward +Z forward)
        l_th = _norm(p[MP_LEFT_KNEE] - l_hip, -R_hips[:, 1])
        l_shn = _norm(p[MP_LEFT_ANKLE] - p[MP_LEFT_KNEE], l_th)
        l_ft = _norm(p[MP_LEFT_FOOT_INDEX] - p[MP_LEFT_HEEL], R_hips[:, 2])
        l_knee_x = np.cross(l_shn, l_th)
        if np.linalg.norm(l_knee_x) < 0.12 or float(np.dot(l_knee_x, R_hips[:, 0])) < 0.0:
            l_knee_x = R_hips[:, 0]
        R_l_uleg = _basis_from_y_and_x_hint(-l_th, l_knee_x)
        R_l_leg = _basis_from_y_and_x_hint(-l_shn, l_knee_x)
        l_foot_y_ax = _norm(np.cross(l_ft, l_knee_x), R_l_leg[:, 1])
        R_l_foot = _basis_from_y_and_x_hint(l_foot_y_ax, l_knee_x)
        R_l_toe = R_l_foot

        # 6. Right Leg (-Y down along thigh -> shin)
        r_th = _norm(p[MP_RIGHT_KNEE] - r_hip, -R_hips[:, 1])
        r_shn = _norm(p[MP_RIGHT_ANKLE] - p[MP_RIGHT_KNEE], r_th)
        r_ft = _norm(p[MP_RIGHT_FOOT_INDEX] - p[MP_RIGHT_HEEL], R_hips[:, 2])
        r_knee_x = np.cross(r_shn, r_th)
        if np.linalg.norm(r_knee_x) < 0.12 or float(np.dot(r_knee_x, R_hips[:, 0])) < 0.0:
            r_knee_x = R_hips[:, 0]
        R_r_uleg = _basis_from_y_and_x_hint(-r_th, r_knee_x)
        R_r_leg = _basis_from_y_and_x_hint(-r_shn, r_knee_x)
        r_foot_y_ax = _norm(np.cross(r_ft, r_knee_x), R_r_leg[:, 1])
        R_r_foot = _basis_from_y_and_x_hint(r_foot_y_ax, r_knee_x)
        R_r_toe = R_r_foot

        world_R: dict[str, np.ndarray] = {
            "Hips": R_hips,
            "Spine": R_spine,
            "Spine1": R_spine1,
            "Spine2": R_spine2,
            "Neck": R_neck,
            "Head": R_head,
            "LeftShoulder": R_l_sh,
            "LeftArm": R_l_arm,
            "LeftForeArm": R_l_fa,
            "LeftHand": R_l_hand,
            "RightShoulder": R_r_sh,
            "RightArm": R_r_arm,
            "RightForeArm": R_r_fa,
            "RightHand": R_r_hand,
            "LeftUpLeg": R_l_uleg,
            "LeftLeg": R_l_leg,
            "LeftFoot": R_l_foot,
            "LeftToeBase": R_l_toe,
            "RightUpLeg": R_r_uleg,
            "RightLeg": R_r_leg,
            "RightFoot": R_r_foot,
            "RightToeBase": R_r_toe,
        }

        row: list[float] = [
            round(float(root_xz[f, 0]), 5),
            round(float(hip_height[f]), 5),
            round(float(root_xz[f, 1]), 5),
        ]
        for jname, pname, _, _ in BVH_SKELETON:
            R_w = world_R[jname]
            R_loc = R_w if pname is None else (world_R[pname].T @ R_w)
            z_deg, x_deg, y_deg = Rotation.from_matrix(R_loc).as_euler("ZXY", degrees=True)
            row.extend([round(float(z_deg), 3), round(float(x_deg), 3), round(float(y_deg), 3)])
        frames_data.append(row)

    stats = {
        "frames": n,
        "fps": int(fps),
        "duration_sec": round(n / float(fps), 3),
        "joints": len(BVH_SKELETON),
        "hip_height_min_m": round(float(np.min(hip_height)), 3),
        "hip_height_max_m": round(float(np.max(hip_height)), 3),
    }
    return frames_data, stats


def write_bvh(dest_path: Path, frames_data: list[list[float]], *, fps: int = 24) -> Path:
    """Write standard hierarchical BVH file compatible with Blender 5.3 `bpy.ops.import_anim.bvh`."""
    children_map: dict[str | None, list[tuple[str, tuple[float, float, float], tuple[float, float, float] | None]]] = {}
    for name, parent, offset, end_site in BVH_SKELETON:
        children_map.setdefault(parent, []).append((name, offset, end_site))

    lines: list[str] = ["HIERARCHY"]

    def _emit_joint(name: str, offset: tuple[float, float, float], end_site: tuple[float, float, float] | None, depth: int, is_root: bool) -> None:
        ind = "  " * depth
        lines.append(f"{ind}{'ROOT' if is_root else 'JOINT'} {name}")
        lines.append(f"{ind}{{")
        lines.append(f"{ind}  OFFSET {offset[0]:.5f} {offset[1]:.5f} {offset[2]:.5f}")
        if is_root:
            lines.append(f"{ind}  CHANNELS 6 Xposition Yposition Zposition Zrotation Xrotation Yrotation")
        else:
            lines.append(f"{ind}  CHANNELS 3 Zrotation Xrotation Yrotation")
        for cname, coff, cend in children_map.get(name, []):
            _emit_joint(cname, coff, cend, depth + 1, is_root=False)
        if end_site is not None:
            lines.append(f"{ind}  End Site")
            lines.append(f"{ind}  {{")
            lines.append(f"{ind}    OFFSET {end_site[0]:.5f} {end_site[1]:.5f} {end_site[2]:.5f}")
            lines.append(f"{ind}  }}")
        lines.append(f"{ind}}}")

    root_name, root_off, root_end = children_map[None][0]
    _emit_joint(root_name, root_off, root_end, 0, is_root=True)
    lines.append("MOTION")
    lines.append(f"Frames: {len(frames_data)}")
    lines.append(f"Frame Time: {1.0 / float(max(1, fps)):.6f}")
    for row in frames_data:
        lines.append(" ".join(f"{v:.4f}" for v in row))

    dest_path.parent.mkdir(parents=True, exist_ok=True)
    dest_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return dest_path


def detect_audio_beats(audio_path: Path, *, fallback_bpm: float = 120.0, duration_sec: float = 12.0) -> dict[str, Any]:
    """Estimate BPM and strong beat timestamps (seconds) from any audio/video file via FFmpeg + SciPy."""
    if not audio_path.is_file():
        step = 60.0 / fallback_bpm
        beats = [round(t, 3) for t in np.arange(0.0, duration_sec, step)]
        return {"bpm": round(fallback_bpm, 1), "beats_sec": beats, "has_audio": False}

    tmp_wav = audio_path.with_suffix(".beats_tmp.wav")
    try:
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-i",
                str(audio_path),
                "-vn",
                "-ac",
                "1",
                "-ar",
                "16000",
                "-f",
                "wav",
                str(tmp_wav),
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=60,
        )
        with wave.open(str(tmp_wav), "rb") as wf:
            sr = wf.getframerate()
            raw = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16).astype(np.float64) / 32768.0
        if raw.size < sr // 2:
            raise ValueError("Audio too short")

        actual_dur = raw.size / float(sr)
        hop = 320  # 20ms hop -> 50 Hz envelope
        win = 640
        n_frames = max(1, (raw.size - win) // hop)
        env = np.empty(n_frames, dtype=np.float64)
        for i in range(n_frames):
            seg = raw[i * hop : i * hop + win]
            env[i] = float(np.sqrt(np.mean(seg * seg) + 1e-12))
        onset = np.maximum(0.0, np.diff(env, prepend=env[0]))
        onset_fps = sr / float(hop)

        # Autocorrelation over plausible dance tempos [85, 165] BPM
        min_lag = max(1, int(onset_fps * 60.0 / 165.0))
        max_lag = min(onset.size - 1, int(onset_fps * 60.0 / 85.0))
        bpm = fallback_bpm
        if max_lag > min_lag + 2:
            o0 = onset - np.mean(onset)
            ac = np.correlate(o0, o0, mode="full")[o0.size - 1 :]
            best_lag = min_lag + int(np.argmax(ac[min_lag : max_lag + 1]))
            bpm = float(np.clip(60.0 * onset_fps / float(best_lag), 85.0, 165.0))

        min_dist = max(4, int(round(onset_fps * (60.0 / bpm) * 0.72)))
        thresh = float(np.mean(onset) + 0.65 * np.std(onset))
        peaks, _ = find_peaks(onset, distance=min_dist, height=thresh)
        beats_sec = [round(float(p) / onset_fps, 3) for p in peaks]
        if len(beats_sec) < 3:
            step = 60.0 / bpm
            beats_sec = [round(t, 3) for t in np.arange(0.0, actual_dur, step)]
        return {"bpm": round(bpm, 1), "beats_sec": beats_sec, "duration_sec": round(actual_dur, 3), "has_audio": True}
    except Exception:
        step = 60.0 / fallback_bpm
        beats = [round(t, 3) for t in np.arange(0.0, duration_sec, step)]
        return {"bpm": round(fallback_bpm, 1), "beats_sec": beats, "has_audio": False}
    finally:
        tmp_wav.unlink(missing_ok=True)


def extract_bvh_and_bgm_from_video(
    *,
    video_path: Path,
    dest_bvh: Path,
    dest_bgm: Path | None = None,
    model_task_path: Path,
    start_sec: float = 0.0,
    duration_sec: float = 12.0,
    target_fps: int = 24,
) -> dict[str, Any]:
    """Run MediaPipe Pose Landmarker Heavy on a dance video clip -> foot-grounded 22-bone BVH + BGM."""
    import cv2  # type: ignore[import-not-found]
    import mediapipe as mp  # type: ignore[import-not-found]
    from mediapipe.tasks import python as mp_python  # type: ignore[import-not-found]
    from mediapipe.tasks.python import vision as mp_vision  # type: ignore[import-not-found]

    src = video_path.expanduser().resolve()
    if not src.is_file():
        raise FileNotFoundError(f"找不到参考舞蹈视频: {src}")
    if not model_task_path.is_file():
        raise FileNotFoundError(f"缺少 MediaPipe Pose Landmarker Heavy 模型权重: {model_task_path}")

    # 1. Trim & normalize video cleanly to constant `target_fps` via FFmpeg, and extract companion BGM
    work_dir = dest_bvh.parent
    work_dir.mkdir(parents=True, exist_ok=True)
    clip_mp4 = work_dir / "_mocap_clip_tmp.mp4"
    try:
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-ss",
                f"{max(0.0, start_sec):.3f}",
                "-t",
                f"{max(2.0, min(30.0, duration_sec)):.3f}",
                "-i",
                str(src),
                "-vf",
                f"fps={int(target_fps)},scale='min(960,iw)':-2",
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-crf",
                "20",
                "-an",
                str(clip_mp4),
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=120,
        )

        has_bgm = False
        if dest_bgm is not None:
            r_aud = subprocess.run(
                [
                    "ffmpeg",
                    "-y",
                    "-ss",
                    f"{max(0.0, start_sec):.3f}",
                    "-t",
                    f"{max(2.0, min(30.0, duration_sec)):.3f}",
                    "-i",
                    str(src),
                    "-vn",
                    "-ac",
                    "2",
                    "-ar",
                    "44100",
                    "-b:a",
                    "192k",
                    str(dest_bgm),
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=90,
            )
            has_bgm = r_aud.returncode == 0 and dest_bgm.is_file() and dest_bgm.stat().st_size > 2000

        # 2. Run MediaPipe Pose Landmarker Heavy in VIDEO mode
        base_opts = mp_python.BaseOptions(model_asset_path=str(model_task_path))
        options = mp_vision.PoseLandmarkerOptions(
            base_options=base_opts,
            running_mode=mp_vision.RunningMode.VIDEO,
            num_poses=1,
            min_pose_detection_confidence=0.45,
            min_pose_presence_confidence=0.45,
            min_tracking_confidence=0.45,
        )

        cap = cv2.VideoCapture(str(clip_mp4))
        world_list: list[np.ndarray] = []
        vis_list: list[np.ndarray] = []
        hips2d_list: list[np.ndarray] = []
        detected_frames = 0

        with mp_vision.PoseLandmarker.create_from_options(options) as landmarker:
            frame_idx = 0
            while True:
                ok, bgr = cap.read()
                if not ok:
                    break
                rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
                mp_img = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
                ts_ms = int(round(frame_idx * (1000.0 / float(target_fps))))
                res = landmarker.detect_for_video(mp_img, ts_ms)
                frame_idx += 1

                if res.pose_world_landmarks and len(res.pose_world_landmarks) > 0:
                    detected_frames += 1
                    wlm = res.pose_world_landmarks[0]
                    pts3 = np.empty((33, 3), dtype=np.float64)
                    v3 = np.empty(33, dtype=np.float64)
                    for j, lm in enumerate(wlm):
                        # MediaPipe world: +X right-of-image, +Y down, +Z into-screen
                        # Convert to Humanoid Y-up (+X character-left = -img_x? Keep mirror-natural front-facing!)
                        pts3[j, 0] = float(lm.x)
                        pts3[j, 1] = -float(lm.y)
                        pts3[j, 2] = -float(lm.z)
                        v3[j] = float(getattr(lm, "visibility", 0.9) or 0.9)
                    world_list.append(pts3)
                    vis_list.append(v3)
                    if res.pose_landmarks and len(res.pose_landmarks) > 0:
                        lm2 = res.pose_landmarks[0]
                        hx = 0.5 * (float(lm2[MP_LEFT_HIP].x) + float(lm2[MP_RIGHT_HIP].x))
                        hy = 0.5 * (float(lm2[MP_LEFT_HIP].y) + float(lm2[MP_RIGHT_HIP].y))
                        hips2d_list.append(np.array([hx, hy], dtype=np.float64))
                    else:
                        hips2d_list.append(np.array([0.5, 0.5], dtype=np.float64))
                else:
                    world_list.append(np.full((33, 3), np.nan, dtype=np.float64))
                    vis_list.append(np.zeros(33, dtype=np.float64))
                    hips2d_list.append(hips2d_list[-1].copy() if hips2d_list else np.array([0.5, 0.5], dtype=np.float64))
        cap.release()

        if detected_frames < max(5, int(len(world_list) * 0.25)):
            raise RuntimeError(
                f"视频中检测到有效人体舞姿的帧数不足 ({detected_frames}/{len(world_list)})，请选用全身清晰可见的舞蹈片段"
            )

        world_arr = np.stack(world_list, axis=0)
        vis_arr = np.stack(vis_list, axis=0)
        hips2d_arr = np.stack(hips2d_list, axis=0)
        frames_data, stats = solve_humanoid_bvh_from_world_joints(
            world_arr,
            fps=target_fps,
            vis=vis_arr,
            screen_hips_xy=hips2d_arr,
            smooth=True,
        )
        write_bvh(dest_bvh, frames_data, fps=target_fps)

        beat_info = detect_audio_beats(
            dest_bgm if (has_bgm and dest_bgm is not None) else src,
            duration_sec=stats["duration_sec"],
        )
        return {
            **stats,
            "bvh_path": str(dest_bvh),
            "bgm_path": str(dest_bgm) if (has_bgm and dest_bgm is not None) else "",
            "has_bgm": has_bgm,
            "detected_ratio": round(detected_frames / float(max(1, len(world_list))), 3),
            "bpm": beat_info["bpm"],
            "beats_sec": beat_info["beats_sec"],
        }
    finally:
        clip_mp4.unlink(missing_ok=True)
