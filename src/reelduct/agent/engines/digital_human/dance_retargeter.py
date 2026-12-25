"""Universal Full-Body Dance Retargeter & Secondary Physics Baker for Blender 5.3.

Retargets `.bvh`, Mixamo `.fbx`, and MMD `.vmd` full-body dance animations onto any VRM 0.0/1.0,
PMX, Mixamo/FBX, or GLB digital human avatar using:
  1. Rest-Pose world-delta quaternion propagation (top-down topological order, zero gimbal lock,
     immune to T-Pose vs A-Pose rest differences)
  2. Automatic facing-direction yaw alignment (guarantees dancer faces -Y camera)
  3. Pelvis height-ratio scaling + per-frame foot-floor anti-penetration clamping (zero floor clipping!)
  4. Headless damped 2nd-order spring physics baking for hair/skirt/ribbon/accessory bones
  5. Beat-synced idol stage facial expressions (blinks, charming smile, chorus wink)
"""
from __future__ import annotations

import math
import sys
from pathlib import Path
from typing import Any

import bpy
from mathutils import Euler, Matrix, Quaternion, Vector

_DH_DIR = str(Path(__file__).resolve().parent)
_BO_DIR = str(Path(__file__).resolve().parent.parent / "blender_orchestration")
for _p in (_DH_DIR, _BO_DIR):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import reelduct_bpy_kit as rk  # noqa: E402
import rig_adapters  # noqa: E402

# Strict top-down hierarchical order for 22-bone full-body dance retargeting
TOPOLOGICAL_DANCE_ROLES: list[str] = [
    "hips",
    "spine_1",
    "spine_2",
    "spine_3",
    "neck",
    "head",
    "left_shoulder",
    "left_arm",
    "left_elbow",
    "left_hand",
    "right_shoulder",
    "right_arm",
    "right_elbow",
    "right_hand",
    "left_upper_leg",
    "left_lower_leg",
    "left_foot",
    "left_toes",
    "right_upper_leg",
    "right_lower_leg",
    "right_foot",
    "right_toes",
]

SECONDARY_PHYSICS_KEYWORDS: tuple[str, ...] = (
    "hair",
    "bang",
    "tail",
    "twin",
    "pony",
    "skirt",
    "ribbon",
    "cloth",
    "coat",
    "cape",
    "sleeve",
    "tie",
    "scarf",
    "belt",
    "bust",
    "breast",
    "hairjoint",
    "j_sec_",
    "髪",
    "スカート",
    "リボン",
    "袖",
)


def _find_target_avatar_armature(armature_name: str = "") -> Any:
    if armature_name and bpy.data.objects.get(armature_name):
        obj = bpy.data.objects[armature_name]
        if obj.type == "ARMATURE":
            return obj
    arms = [o for o in bpy.data.objects if o.type == "ARMATURE" and not o.name.startswith("SRC_MOTION_")]
    if not arms:
        raise RuntimeError("场景中未找到目标数字人骨骼 (Armature)")
    return arms[0]


def _import_source_motion(motion_path: Path, *, target_fps: int) -> tuple[Any, list[Any], int, int]:
    """Import `.bvh` or `.fbx` dance motion into a temporary source armature, returning `(src_arm, created_objs, f_start, f_end)`."""
    ext = motion_path.suffix.lower()
    before = set(bpy.data.objects.keys())
    before_actions = set(bpy.data.actions.keys())

    if ext == ".bvh":
        bpy.ops.import_anim.bvh(
            filepath=str(motion_path),
            target="ARMATURE",
            global_scale=1.0,
            frame_start=1,
            use_fps_scale=True,
            update_scene_fps=False,
            update_scene_duration=False,
            axis_forward="-Z",
            axis_up="Y",
        )
    elif ext == ".fbx":
        bpy.ops.import_scene.fbx(
            filepath=str(motion_path),
            use_anim=True,
            ignore_leaf_bones=True,
            automatic_bone_orientation=False,
        )
    else:
        raise ValueError(f"Unsupported motion format for source rig import: {ext}")

    created = [bpy.data.objects[n] for n in bpy.data.objects.keys() if n not in before]
    src_arm = next((o for o in created if o.type == "ARMATURE"), None)
    if src_arm is None:
        raise RuntimeError(f"动捕文件 {motion_path.name} 中未包含有效骨骼动画")
    src_arm.name = f"SRC_MOTION_{src_arm.name}"

    f_start, f_end = 1, target_fps * 8
    act = src_arm.animation_data.action if (src_arm.animation_data and src_arm.animation_data.action) else None
    if act is None:
        new_acts = [bpy.data.actions[n] for n in bpy.data.actions.keys() if n not in before_actions]
        if new_acts:
            act = new_acts[0]
            if not src_arm.animation_data:
                src_arm.animation_data_create()
            src_arm.animation_data.action = act
    if act is not None:
        fr0, fr1 = act.frame_range
        f_start = max(1, int(round(fr0)))
        f_end = max(f_start + 1, int(round(fr1)))

    return src_arm, created, f_start, f_end


def _bone_head_w(arm: Any, bone_name: str, *, use_pose: bool) -> Vector:
    if use_pose:
        return arm.matrix_world @ arm.pose.bones[bone_name].head
    return arm.matrix_world @ arm.data.bones[bone_name].head_local


def _bone_tail_w(arm: Any, bone_name: str, *, use_pose: bool) -> Vector:
    if use_pose:
        return arm.matrix_world @ arm.pose.bones[bone_name].tail
    return arm.matrix_world @ arm.data.bones[bone_name].tail_local


def _is_rest_pose_upright(arm: Any, bmap: dict[str, str]) -> bool:
    """Detect whether Edit-Mode rest pose is a standard standing T/A-pose (vs Maya/Bandai Namco collapsed-X rest)."""
    if "hips" not in bmap:
        return False
    p_hips = _bone_head_w(arm, bmap["hips"], use_pose=False)
    top_role = next((r for r in ("head", "neck", "spine_3", "spine_2", "spine_1") if r in bmap), None)
    if not top_role:
        return False
    v_up = _bone_head_w(arm, bmap[top_role], use_pose=False) - p_hips
    if v_up.length < 1e-4 or (v_up.z / v_up.length) < 0.72:
        return False
    for u_role, f_role in (("left_upper_leg", "left_foot"), ("right_upper_leg", "right_foot")):
        if u_role in bmap and f_role in bmap:
            v_leg = _bone_head_w(arm, bmap[f_role], use_pose=False) - _bone_head_w(arm, bmap[u_role], use_pose=False)
            if v_leg.length > 1e-4 and (v_leg.z / v_leg.length) > -0.55:
                return False
    return True


def _find_calibration_frame(src_arm: Any, src_map: dict[str, str], f0: int, f1: int) -> int:
    """Pick the most upright, neutral standing frame in Pose Space (used for scale & Maya collapsed-rest calibration)."""
    scene = bpy.context.scene
    span = max(1, f1 - f0)
    step = max(1, span // 36)
    candidates = sorted(set([f0] + list(range(f0, f1 + 1, step))))
    best_f = f0
    best_score = -1e9
    top_role = next((r for r in ("head", "neck", "spine_2", "spine_1") if r in src_map), None)

    for f in candidates:
        scene.frame_set(f)
        bpy.context.view_layer.update()
        score = 0.0
        if "hips" in src_map and top_role:
            v_up = _bone_head_w(src_arm, src_map[top_role], use_pose=True) - _bone_head_w(src_arm, src_map["hips"], use_pose=True)
            if v_up.length > 1e-5:
                score += 3.0 * (v_up.z / v_up.length)
        for u_role, f_role in (("left_upper_leg", "left_foot"), ("right_upper_leg", "right_foot")):
            if u_role in src_map and f_role in src_map:
                v_leg = _bone_head_w(src_arm, src_map[f_role], use_pose=True) - _bone_head_w(src_arm, src_map[u_role], use_pose=True)
                if v_leg.length > 1e-5:
                    score += 1.5 * (-v_leg.z / v_leg.length)
        if score > best_score:
            best_score = score
            best_f = f
    return best_f


def _normalize_source_scale_at_frame(src_arm: Any, f_cal: int) -> None:
    """Normalize cm/mm-scale BVH/FBX skeletons to ~1.60m using Pose Space standing height at `f_cal`."""
    bpy.context.scene.frame_set(f_cal)
    bpy.context.view_layer.update()
    zs = [float((src_arm.matrix_world @ pb.head).z) for pb in src_arm.pose.bones]
    if not zs:
        return
    span = max(zs) - min(zs)
    if span > 6.0 or (0.0 < span < 0.45):
        s = 1.60 / span
        src_arm.scale = Vector((src_arm.scale.x * s, src_arm.scale.y * s, src_arm.scale.z * s))
        bpy.context.view_layer.update()


def _find_active_dance_start(src_arm: Any, src_map: dict[str, str], f0: int, f1: int, fps: int) -> int:
    """Trim dead standing count-in slate at the beginning of long optical mocap clips (e.g. Bandai Namco)."""
    total = f1 - f0 + 1
    if total < fps * 5:
        return f0
    probe_roles = [r for r in ("hips", "left_hand", "right_hand", "left_foot", "right_foot") if r in src_map]
    if len(probe_roles) < 3:
        return f0
    scene = bpy.context.scene
    step = max(2, fps // 4)
    prev: dict[str, Vector] = {}
    first_active: int | None = None
    scan_end = min(f1 - fps * 2, f0 + fps * 25)
    for f in range(f0, max(f0 + 1, scan_end), step):
        scene.frame_set(f)
        bpy.context.view_layer.update()
        cur = {r: _bone_head_w(src_arm, src_map[r], use_pose=True).copy() for r in probe_roles}
        if prev:
            disp = sum((cur[r] - prev[r]).length for r in probe_roles)
            if disp > 0.16:
                first_active = f
                break
        prev = cur
    if first_active is not None and first_active > f0 + int(fps * 1.5) and (f1 - first_active) >= fps * 2:
        return max(f0, first_active - int(fps * 0.25))
    return f0


def _ortho_frame_zx(z_vec: Vector, x_hint: Vector) -> Matrix:
    """Right-handed orthonormal 3×3 matrix with columns `[X, Y, Z]` aligned to primary `Z` and secondary `X`."""
    z = z_vec.normalized() if z_vec.length > 1e-6 else Vector((0.0, 0.0, 1.0))
    x = x_hint - z * x_hint.dot(z)
    if x.length < 1e-4:
        alt = Vector((1.0, 0.0, 0.0)) if abs(z.x) < 0.8 else Vector((0.0, 1.0, 0.0))
        x = alt - z * alt.dot(z)
    x.normalize()
    y = z.cross(x).normalized()
    x = y.cross(z).normalized()
    return Matrix((x, y, z)).transposed()


def _ortho_frame_zy(z_vec: Vector, y_hint: Vector) -> Matrix:
    """Right-handed orthonormal 3×3 matrix with columns `[X, Y, Z]` aligned to primary `Z` and secondary `Y`."""
    z = z_vec.normalized() if z_vec.length > 1e-6 else Vector((0.0, 0.0, 1.0))
    y = y_hint - z * y_hint.dot(z)
    if y.length < 1e-4:
        alt = Vector((0.0, 1.0, 0.0)) if abs(z.y) < 0.8 else Vector((1.0, 0.0, 0.0))
        y = alt - z * alt.dot(z)
    y.normalize()
    x = y.cross(z).normalized()
    y = z.cross(x).normalized()
    return Matrix((x, y, z)).transposed()


def _build_anatomical_frames(
    arm: Any,
    bmap: dict[str, str],
    *,
    use_pose: bool,
) -> tuple[dict[str, Matrix], Vector, Vector]:
    """Construct canonical right-handed world anatomical frames `[X, Y, Z]` for every mapped bone.

    Produces identical anatomical bases whether the rig is in T-Pose, A-Pose, hanging-arms standing pose,
    or Maya/Bandai-Namco collapsed-X Edit-Rest (when evaluated in Pose Space at `f_cal`).
    """
    up_w = Vector((0.0, 0.0, 1.0))

    def pos(role: str) -> Vector:
        return _bone_head_w(arm, bmap[role], use_pose=use_pose)

    def tail(role: str) -> Vector:
        return _bone_tail_w(arm, bmap[role], use_pose=use_pose)

    def dir_to(role: str, children: tuple[str, ...], fallback: Vector) -> Vector:
        p0 = pos(role)
        for ch in children:
            if ch in bmap:
                v = pos(ch) - p0
                if v.length > 1e-4:
                    return v.normalized()
        vt = tail(role) - p0
        if vt.length > 1e-4:
            return vt.normalized()
        return fallback.normalized()

    # Determine horizontal Left and Forward vectors of the standing character
    left_w = Vector((1.0, 0.0, 0.0))
    for l_r, r_r in (("left_arm", "right_arm"), ("left_upper_leg", "right_upper_leg"), ("left_shoulder", "right_shoulder")):
        if l_r in bmap and r_r in bmap:
            lv = pos(l_r) - pos(r_r)
            lv.z = 0.0
            if lv.length > 1e-4:
                left_w = lv.normalized()
                break
    # Standing facing -Y has Left = +X -> Left x Up = (+1,0,0) x (0,0,1) = (0,-1,0) = -Y (Forward!)
    fwd_w = left_w.cross(up_w).normalized()
    left_w = up_w.cross(fwd_w).normalized()

    hip_left = left_w
    if "left_upper_leg" in bmap and "right_upper_leg" in bmap:
        hl = pos("left_upper_leg") - pos("right_upper_leg")
        if hl.length > 1e-4:
            hip_left = hl.normalized()

    frames: dict[str, Matrix] = {}

    # 1. Spine / Pelvis / Head chain: primary Z = upward along spine, X = character Left
    spine_children: dict[str, tuple[str, ...]] = {
        "hips": ("spine_1", "spine_2", "spine_3", "neck", "head"),
        "spine_1": ("spine_2", "spine_3", "neck", "head"),
        "spine_2": ("spine_3", "neck", "head"),
        "spine_3": ("neck", "head"),
        "neck": ("head",),
    }
    for role, chs in spine_children.items():
        if role in bmap:
            z = dir_to(role, chs, up_w)
            frames[role] = _ortho_frame_zx(z, hip_left if role == "hips" else left_w)
    if "head" in bmap:
        z_head = up_w
        if "neck" in bmap:
            vh = pos("head") - pos("neck")
            if vh.length > 1e-4 and (vh.z / vh.length) > 0.5:
                z_head = vh.normalized()
        frames["head"] = _ortho_frame_zx(z_head, left_w)

    # 2. Arms: primary Z = distal along arm; if elbow bent > 16°, Y = elbow hinge normal (d_upper x d_lower),
    # otherwise X = character Forward (exact match across T-pose, A-pose, and hanging-at-sides!).
    for side, side_sign in (("left", 1.0), ("right", -1.0)):
        r_sh = f"{side}_shoulder"
        r_arm = f"{side}_arm"
        r_elb = f"{side}_elbow"
        r_hnd = f"{side}_hand"
        default_arm = left_w * side_sign

        d_upper = dir_to(r_arm, (r_elb, r_hnd), default_arm) if r_arm in bmap else default_arm
        d_lower = dir_to(r_elb, (r_hnd,), d_upper) if r_elb in bmap else d_upper
        elbow_cross = d_upper.cross(d_lower)
        use_hinge_y = elbow_cross.length > 0.28
        y_hinge = elbow_cross.normalized() if use_hinge_y else Vector((0.0, 0.0, -side_sign))

        if r_sh in bmap:
            d_sh = dir_to(r_sh, (r_arm, r_elb), default_arm)
            frames[r_sh] = _ortho_frame_zx(d_sh, fwd_w)
        if r_arm in bmap:
            frames[r_arm] = _ortho_frame_zy(d_upper, y_hinge) if use_hinge_y else _ortho_frame_zx(d_upper, fwd_w)
        if r_elb in bmap:
            frames[r_elb] = _ortho_frame_zy(d_lower, y_hinge) if use_hinge_y else _ortho_frame_zx(d_lower, fwd_w)
        if r_hnd in bmap:
            d_hnd = dir_to(r_hnd, (), d_lower)
            frames[r_hnd] = _ortho_frame_zy(d_hnd, y_hinge) if use_hinge_y else _ortho_frame_zx(d_hnd, fwd_w)

    # 3. Legs & Feet: primary Z = downward along thigh/shin, X = character Left (or knee hinge d_thigh x d_shin)
    down_w = Vector((0.0, 0.0, -1.0))
    for side in ("left", "right"):
        r_up = f"{side}_upper_leg"
        r_lo = f"{side}_lower_leg"
        r_ft = f"{side}_foot"
        r_to = f"{side}_toes"
        d_thigh = dir_to(r_up, (r_lo, r_ft), down_w) if r_up in bmap else down_w
        d_shin = dir_to(r_lo, (r_ft, r_to), down_w) if r_lo in bmap else down_w
        knee_cross = d_thigh.cross(d_shin)
        knee_x = knee_cross.normalized() if knee_cross.length > 0.25 else left_w
        if knee_x.dot(left_w) < 0.0:
            knee_x = -knee_x

        if r_up in bmap:
            frames[r_up] = _ortho_frame_zx(d_thigh, knee_x)
        if r_lo in bmap:
            frames[r_lo] = _ortho_frame_zx(d_shin, knee_x)
        if r_ft in bmap:
            d_ft = dir_to(r_ft, (r_to,), fwd_w)
            frames[r_ft] = _ortho_frame_zx(d_ft, left_w)
        if r_to in bmap:
            d_to = dir_to(r_to, (), fwd_w)
            frames[r_to] = _ortho_frame_zx(d_to, left_w)

    return frames, left_w, fwd_w


def _compute_yaw_align_from_forwards(src_fwd: Vector, tgt_fwd: Vector) -> float:
    """Snap source character forward vector onto target forward vector (`-Y`) at nearest 90° increment."""
    ang_src = math.atan2(src_fwd.y, src_fwd.x)
    ang_tgt = math.atan2(tgt_fwd.y, tgt_fwd.x)
    diff = ang_tgt - ang_src
    snapped = round(diff / (math.pi * 0.5)) * (math.pi * 0.5)
    return float(snapped)


def _measure_hips_height_over_feet(arm: Any, bmap: dict[str, str], *, use_pose: bool = False) -> float:
    hips_n = bmap.get("hips")
    if not hips_n or hips_n not in arm.data.bones:
        return 0.92
    hz = float(_bone_head_w(arm, hips_n, use_pose=use_pose).z)
    foot_zs = []
    for role in ("left_foot", "right_foot", "left_toes", "right_toes"):
        fn = bmap.get(role)
        if fn and fn in arm.data.bones:
            foot_zs.append(float(_bone_tail_w(arm, fn, use_pose=use_pose).z))
            foot_zs.append(float(_bone_head_w(arm, fn, use_pose=use_pose).z))
    if not foot_zs:
        foot_zs = [float(_bone_head_w(arm, b.name, use_pose=use_pose).z) for b in arm.data.bones]
    min_z = min(foot_zs) if foot_zs else 0.0
    return max(0.35, hz - min_z)


def _clamp_quaternion_swing_twist(
    q: Quaternion,
    *,
    max_swing_deg: float,
    max_twist_deg: float,
) -> Quaternion:
    """Decompose local PoseBone quaternion into Y-axis twist + perpendicular swing and clamp to human anatomical limits."""
    qn = q.normalized()
    if qn.w < 0.0:
        qn.negate()
    # In Blender PoseBone local space, +Y is always the bone longitudinal (head->tail) axis
    twist = Quaternion((qn.w, 0.0, qn.y, 0.0))
    if twist.magnitude < 1e-6:
        twist = Quaternion((1.0, 0.0, 0.0, 0.0))
    else:
        twist.normalize()
    swing = (qn @ twist.inverted()).normalized()

    max_t = math.radians(max(1.0, float(max_twist_deg)))
    if twist.angle > max_t and twist.axis.length > 1e-6:
        twist = Quaternion(twist.axis, max_t)

    max_s = math.radians(max(1.0, float(max_swing_deg)))
    if swing.angle > max_s and swing.axis.length > 1e-6:
        swing = Quaternion(swing.axis, max_s)

    return (swing @ twist).normalized()


def _bake_idol_dance_fingers(
    arm_obj: Any,
    bone_map: dict[str, str],
    frame_start: int,
    frame_end: int,
    fps: int,
    beats_sec: list[float],
) -> int:
    """Pose all 30 finger bones into a graceful, softly curved idol dance hand with gentle beat-synced breath.

    Eliminates stiff flat mannequin paddle hands on body-only BVH/MoCap retargets!
    """
    finger_keys = [
        k
        for k in bone_map.keys()
        if any(k.startswith(p) for p in ("l_thumb_", "l_index_", "l_middle_", "l_ring_", "l_little_", "r_thumb_", "r_index_", "r_middle_", "r_ring_", "r_little_"))
    ]
    if not finger_keys:
        return 0

    # Natural graceful cascade curl (index gentlest, pinky deepest) — classic idol/dancer open-grace hand
    base_curl_deg = {
        "index": 16.0,
        "middle": 24.0,
        "ring": 32.0,
        "little": 38.0,
    }
    seg_scale = {1: 0.92, 2: 0.80, 3: 0.55}
    step = max(2, fps // 4)
    sample_frames = sorted(set(range(frame_start, frame_end + 1, step)) | {frame_start, frame_end})
    bpm_hz = 0.5
    if len(beats_sec) >= 2:
        avg_gap = (beats_sec[-1] - beats_sec[0]) / float(max(1, len(beats_sec) - 1))
        if 0.25 < avg_gap < 1.5:
            bpm_hz = 1.0 / (avg_gap * 4.0)  # gentle phrase wave every 4 beats

    for f in sample_frames:
        t = (f - frame_start) / float(max(1, fps))
        # Subtle graceful hand breath between softly open and lightly curled
        wave = 0.5 + 0.5 * math.sin(2.0 * math.pi * bpm_hz * t)
        curl_mult = 0.78 + 0.36 * wave
        for side, sign in (("l", 1.0), ("r", -1.0)):
            for fname, bdeg in base_curl_deg.items():
                for seg_i in (1, 2, 3):
                    fkey = f"{side}_{fname}_{seg_i}"
                    bn = bone_map.get(fkey)
                    if bn and bn in arm_obj.pose.bones:
                        deg = sign * bdeg * seg_scale[seg_i] * curl_mult
                        rig_adapters._set_bone_char_euler(arm_obj, bn, (0.0, deg, 0.0), f, canon_role=fkey)
            # Soft inward thumb tuck so thumb sits naturally against palm rather than sticking straight out
            for seg_i, t_deg in ((1, (14.0, 10.0, -18.0)), (2, (8.0, 12.0, -10.0)), (3, (4.0, 10.0, -6.0))):
                fkey = f"{side}_thumb_{seg_i}"
                bn = bone_map.get(fkey)
                if bn and bn in arm_obj.pose.bones:
                    rx, ry, rz = t_deg
                    rot = (rx * curl_mult, sign * ry * curl_mult, sign * rz * curl_mult)
                    rig_adapters._set_bone_char_euler(arm_obj, bn, rot, f, canon_role=fkey)
    return len(finger_keys)


def _discover_secondary_physics_bones(arm_obj: Any, primary_bone_names: set[str]) -> list[tuple[str, str]]:
    """Return ordered list of `(bone_name, kind)` (`hair` | `skirt` | `cloth`) for damped spring simulation."""
    found: list[tuple[str, str]] = []
    seen: set[str] = set()

    # 1. Inspect official VRM 0.0 / VRM 1.0 spring bone declarations first!
    ext = getattr(arm_obj.data, "vrm_addon_extension", None)
    if ext is not None:
        try:
            if hasattr(ext, "vrm0") and hasattr(ext.vrm0, "secondary_animation"):
                for grp in getattr(ext.vrm0.secondary_animation, "bone_groups", []):
                    for b in getattr(grp, "bones", []):
                        bn = str(getattr(b, "bone_name", "") or "")
                        if bn and bn in arm_obj.data.bones and bn not in primary_bone_names and bn not in seen:
                            kind = "skirt" if ("skirt" in bn.lower() or "スカート" in bn) else "hair"
                            seen.add(bn)
                            found.append((bn, kind))
                            # Include descendants along the spring chain
                            stack = list(arm_obj.data.bones[bn].children)
                            while stack:
                                ch = stack.pop(0)
                                if ch.name not in primary_bone_names and ch.name not in seen:
                                    seen.add(ch.name)
                                    found.append((ch.name, kind))
                                stack.extend(ch.children)
            if hasattr(ext, "spring_bone1"):
                for sp in getattr(ext.spring_bone1, "springs", []):
                    for j in getattr(sp, "joints", []):
                        bn = str(getattr(getattr(j, "node", None), "bone_name", "") or "")
                        if bn and bn in arm_obj.data.bones and bn not in primary_bone_names and bn not in seen:
                            kind = "skirt" if ("skirt" in bn.lower() or "スカート" in bn) else "hair"
                            seen.add(bn)
                            found.append((bn, kind))
        except Exception:
            pass

    # 2. Fallback name-matching for FBX/GLB/PMX/VRoid secondary bones
    for b in arm_obj.data.bones:
        if b.name in primary_bone_names or b.name in seen:
            continue
        low = b.name.lower()
        if any(kw in low or kw in b.name for kw in SECONDARY_PHYSICS_KEYWORDS):
            kind = "skirt" if ("skirt" in low or "dress" in low or "スカート" in b.name) else "hair"
            seen.add(b.name)
            found.append((b.name, kind))

    # Limit to top 96 secondary bones so baking stays fast & super smooth
    return found[:96]


def _bake_secondary_spring_physics(
    arm_obj: Any,
    secondary_bones: list[tuple[str, str]],
    frame_start: int,
    frame_end: int,
    fps: int,
) -> int:
    """Headless damped 2nd-order angular spring solver for hair, twin-tails, ribbons & skirts."""
    if not secondary_bones:
        return 0
    scene = bpy.context.scene
    dt = 1.0 / float(max(12, fps))

    # Track per-bone parent world position history and damped angular state `(rx, ry)`
    prev_pos: dict[str, Vector] = {}
    prev_vel: dict[str, Vector] = {}
    state_ang: dict[str, Vector] = {bn: Vector((0.0, 0.0, 0.0)) for bn, _ in secondary_bones}
    state_vel: dict[str, Vector] = {bn: Vector((0.0, 0.0, 0.0)) for bn, _ in secondary_bones}

    for bn, _ in secondary_bones:
        pb = arm_obj.pose.bones.get(bn)
        if pb:
            pb.rotation_mode = "XYZ"

    for f in range(frame_start, frame_end + 1):
        scene.frame_set(f)
        bpy.context.view_layer.update()
        for bn, kind in secondary_bones:
            pb = arm_obj.pose.bones.get(bn)
            if pb is None:
                continue
            w_pos = arm_obj.matrix_world @ pb.head
            if bn not in prev_pos:
                prev_pos[bn] = w_pos.copy()
                prev_vel[bn] = Vector((0.0, 0.0, 0.0))
                pb.rotation_euler = Euler((0.0, 0.0, 0.0), "XYZ")
                pb.keyframe_insert(data_path="rotation_euler", frame=f)
                continue

            vel = (w_pos - prev_pos[bn]) / dt
            acc = (vel - prev_vel[bn]) / dt
            prev_pos[bn] = w_pos.copy()
            prev_vel[bn] = vel.copy()

            # Clamp extreme teleport acceleration impulses cleanly
            if acc.length > 22.0:
                acc = acc.normalized() * 22.0

            # Convert inertial force `-acc` into local bone sway angles
            inv_rot = (arm_obj.matrix_world @ pb.matrix).to_3x3().normalized().inverted()
            local_force = inv_rot @ (-acc)
            stiffness = 34.0 if kind == "skirt" else 26.0
            damping = 7.2 if kind == "skirt" else 5.8
            gain = 0.032 if kind == "skirt" else 0.048
            max_rad = math.radians(18.0 if kind == "skirt" else 28.0)

            target_ang = Vector(
                (
                    max(-max_rad, min(max_rad, local_force.z * gain)),
                    0.0,
                    max(-max_rad, min(max_rad, -local_force.x * gain)),
                )
            )
            ang = state_ang[bn]
            avel = state_vel[bn]
            a_acc = (target_ang - ang) * stiffness - avel * damping
            avel = avel + a_acc * dt
            ang = ang + avel * dt
            ang.x = max(-max_rad, min(max_rad, ang.x))
            ang.z = max(-max_rad, min(max_rad, ang.z))
            state_ang[bn] = ang
            state_vel[bn] = avel

            pb.rotation_euler = Euler((ang.x, 0.0, ang.z), "XYZ")
            pb.keyframe_insert(data_path="rotation_euler", frame=f)

    return len(secondary_bones)


def _bake_idol_stage_expressions(
    arm_obj: Any,
    rig_info: dict[str, Any],
    frame_start: int,
    frame_end: int,
    fps: int,
    beats_sec: list[float],
) -> None:
    """Layer natural idol stage facial expressions (gentle smile, periodic blinks, playful beat winks)."""
    face_meshes = rig_adapters._find_avatar_face_meshes(arm_obj)
    if not face_meshes:
        return
    expr_binds = rig_info.get("vrm_expr_binds") or {}

    def _set_expr_key(preset: str, value: float, frame: int) -> None:
        binds = expr_binds.get(preset) or []
        if binds:
            for mname, sk_name, w in binds:
                mobj = bpy.data.objects.get(mname)
                if mobj and mobj.data and mobj.data.shape_keys:
                    kb = mobj.data.shape_keys.key_blocks.get(sk_name)
                    if kb is not None:
                        kb.value = max(0.0, min(1.0, float(value) * float(w)))
                        kb.keyframe_insert(data_path="value", frame=frame)
        else:
            # Generic ARKit / VRoid fallback shape keys
            cand_map = {
                "joy": ("Fcl_ALL_Joy", "Fcl_MTH_Fun", "mouthSmileLeft", "mouthSmileRight", "笑い"),
                "blink": ("Fcl_EYE_Close", "eyeBlinkLeft", "eyeBlinkRight", "まばたき"),
                "blink_l": ("Fcl_EYE_Close_L", "eyeBlinkLeft", "ウィンク"),
            }
            for mobj in face_meshes:
                if not (mobj.data and mobj.data.shape_keys):
                    continue
                kbs = mobj.data.shape_keys.key_blocks
                for cand in cand_map.get(preset, ()):
                    if cand in kbs:
                        kbs[cand].value = max(0.0, min(1.0, float(value)))
                        kbs[cand].keyframe_insert(data_path="value", frame=frame)

    # Charming stage smile breathing slightly across the performance
    for f in range(frame_start, frame_end + 1, max(1, fps // 2)):
        t = (f - frame_start) / float(max(1, fps))
        smile_w = 0.28 + 0.14 * (0.5 + 0.5 * math.sin(2.0 * math.pi * 0.35 * t))
        _set_expr_key("joy", smile_w, f)

    # Natural blinks every ~3.2s
    blink_step = max(24, int(round(fps * 3.2)))
    for bf in range(frame_start + fps, frame_end - 4, blink_step):
        _set_expr_key("blink", 0.0, bf - 2)
        _set_expr_key("blink", 1.0, bf)
        _set_expr_key("blink", 0.0, bf + 3)

    # Playful wink on every 16th beat (chorus accent)
    if beats_sec and len(beats_sec) >= 8:
        for idx in range(7, len(beats_sec), 16):
            wf = frame_start + int(round(beats_sec[idx] * fps))
            if frame_start + 4 < wf < frame_end - 6:
                _set_expr_key("blink_l", 0.0, wf - 3)
                _set_expr_key("blink_l", 0.92, wf)
                _set_expr_key("blink_l", 0.92, wf + 3)
                _set_expr_key("blink_l", 0.0, wf + 7)


def apply_dance_motion_to_avatar(
    *,
    motion_path: str | Path,
    armature_name: str = "",
    fps: int = 24,
    max_duration_sec: float = 15.0,
    enable_physics: bool = True,
    beats_sec: list[float] | None = None,
) -> dict[str, Any]:
    """Retarget a `.bvh` / `.fbx` / `.vmd` dance motion onto the loaded avatar, bake hair/skirt physics & expressions."""
    mpath = Path(motion_path).expanduser().resolve()
    if not mpath.is_file():
        raise FileNotFoundError(f"找不到舞蹈动作资产文件: {mpath}")

    tgt_arm = _find_target_avatar_armature(armature_name)
    tgt_rig_info = rig_adapters.detect_rig_profile(tgt_arm)
    tgt_map: dict[str, str] = tgt_rig_info["bone_map"]
    if len(tgt_map) < 6:
        raise RuntimeError(f"目标角色 {tgt_arm.name} 仅匹配到 {len(tgt_map)} 根骨骼，无法执行全身舞蹈重定向")

    scene = bpy.context.scene
    scene.render.fps = int(fps)
    ext = mpath.suffix.lower()

    # Clear existing animation on target armature cleanly
    if tgt_arm.animation_data:
        tgt_arm.animation_data.action = None
    for pb in tgt_arm.pose.bones:
        pb.location = (0.0, 0.0, 0.0)
        pb.rotation_mode = "QUATERNION"
        pb.rotation_quaternion = Quaternion((1.0, 0.0, 0.0, 0.0))
        pb.scale = (1.0, 1.0, 1.0)
    bpy.context.view_layer.update()

    # Special fast-path: Direct MMD `.vmd` onto PMX model via `mmd_tools`!
    if ext == ".vmd" and tgt_arm.name.startswith("PMX_Rig_") and hasattr(bpy.ops, "mmd_tools"):
        bpy.ops.object.select_all(action="DESELECT")
        tgt_arm.select_set(True)
        bpy.context.view_layer.objects.active = tgt_arm
        bpy.ops.mmd_tools.import_vmd(filepath=str(mpath), margin=0)
        act = tgt_arm.animation_data.action if tgt_arm.animation_data else None
        f_start = 1
        raw_end = int(round(act.frame_range[1])) if act else int(fps * 8)
        max_frames = max(fps * 2, int(round(max_duration_sec * fps)))
        f_end = min(raw_end, f_start + max_frames - 1)
        scene.frame_start = f_start
        scene.frame_end = f_end
        phys_baked = 0
        if enable_physics:
            try:
                if hasattr(bpy.ops.mmd_tools, "build_rig"):
                    bpy.ops.mmd_tools.build_rig()
                bpy.ops.ptcache.bake_all(bake=True)
                phys_baked = 1
            except Exception:
                phys_baked = 0
        return {
            "mode": "mmd_direct_vmd",
            "armature": tgt_arm.name,
            "motion_file": str(mpath),
            "frame_start": f_start,
            "frame_end": f_end,
            "total_frames": f_end - f_start + 1,
            "duration_sec": round((f_end - f_start + 1) / float(fps), 3),
            "bones_retargeted": len(tgt_map),
            "physics_bones_baked": phys_baked,
        }

    # Universal Anatomical-Frame Retargeter (`.bvh` / `.fbx`) — immune to Maya collapsed-X rest & T/A-pose mismatch!
    src_arm, created_objs, src_f0, src_f1 = _import_source_motion(mpath, target_fps=fps)
    calibration_mode = "rest_pose"
    f_cal = src_f0
    play_f0 = src_f0
    try:
        src_rig_info = rig_adapters.detect_rig_profile(src_arm)
        src_map: dict[str, str] = src_rig_info["bone_map"]
        shared_roles = [r for r in TOPOLOGICAL_DANCE_ROLES if r in src_map and r in tgt_map]
        if "hips" not in shared_roles or len(shared_roles) < 8:
            raise RuntimeError(
                f"源动作 ({mpath.name}) 与目标角色 ({tgt_arm.name}) 共有可映射骨骼不足 ({len(shared_roles)}): {shared_roles}"
            )

        # Find best upright calibration frame & normalize source rig scale in Pose Space
        f_cal = _find_calibration_frame(src_arm, src_map, src_f0, src_f1)
        _normalize_source_scale_at_frame(src_arm, f_cal)

        # Build canonical anatomical frames on target Edit-Rest (always upright facing -Y)
        tgt_frames, _tgt_left, tgt_fwd = _build_anatomical_frames(tgt_arm, tgt_map, use_pose=False)
        tgt_rest_w: dict[str, Matrix] = {}
        T_tgt: dict[str, Matrix] = {}
        for role in shared_roles:
            tb = tgt_arm.data.bones[tgt_map[role]]
            r_tw = (tgt_arm.matrix_world @ tb.matrix_local).to_3x3().normalized()
            tgt_rest_w[role] = r_tw
            T_tgt[role] = tgt_frames[role].inverted() @ r_tw

        # Build canonical anatomical frames on source: use Edit-Rest if upright T/A-pose, else Pose Space at `f_cal`!
        src_upright_rest = _is_rest_pose_upright(src_arm, src_map)
        C_src: dict[str, Matrix] = {}
        if src_upright_rest:
            calibration_mode = "rest_pose"
            src_frames, _src_left, src_fwd = _build_anatomical_frames(src_arm, src_map, use_pose=False)
            for role in shared_roles:
                sb = src_arm.data.bones[src_map[role]]
                r_sw = (src_arm.matrix_world @ sb.matrix_local).to_3x3().normalized()
                C_src[role] = r_sw.inverted() @ src_frames[role]
        else:
            calibration_mode = "pose_space"
            scene.frame_set(f_cal)
            bpy.context.view_layer.update()
            src_frames, _src_left, src_fwd = _build_anatomical_frames(src_arm, src_map, use_pose=True)
            for role in shared_roles:
                spb = src_arm.pose.bones[src_map[role]]
                r_sw = (src_arm.matrix_world @ spb.matrix).to_3x3().normalized()
                C_src[role] = r_sw.inverted() @ src_frames[role]

        # Automatically skip leading dead standing count-in slate on long optical mocap clips
        play_f0 = _find_active_dance_start(src_arm, src_map, src_f0, src_f1, fps)
        max_frames = max(fps * 2, int(round(max_duration_sec * fps)))
        total_frames = min(max(2, src_f1 - play_f0 + 1), max_frames)
        f_start = 1
        f_end = total_frames

        # Compute yaw alignment from the AVERAGE facing direction during the actual danced segment (`play_f0..play_f0+total_frames`)
        # so the dancer always faces the front stage camera (-Y), even if `f_cal` was a side-turned frame!
        fwd_sum = Vector((0.0, 0.0, 0.0))
        seg_step = max(1, total_frames // 16)
        up_w = Vector((0.0, 0.0, 1.0))
        for sf_probe in range(play_f0, play_f0 + total_frames, seg_step):
            scene.frame_set(sf_probe)
            bpy.context.view_layer.update()
            for l_r, r_r in (("left_arm", "right_arm"), ("left_upper_leg", "right_upper_leg")):
                if l_r in src_map and r_r in src_map:
                    lv = _bone_head_w(src_arm, src_map[l_r], use_pose=True) - _bone_head_w(src_arm, src_map[r_r], use_pose=True)
                    lv.z = 0.0
                    if lv.length > 1e-4:
                        fwd_sum += lv.normalized().cross(up_w).normalized()
                        break
        seg_fwd = fwd_sum.normalized() if fwd_sum.length > 1e-3 else src_fwd
        yaw_delta = _compute_yaw_align_from_forwards(seg_fwd, tgt_fwd)
        R_align = Matrix.Rotation(yaw_delta, 3, "Z")

        # Measure standing hips-to-feet height in Pose Space at `f_cal` (always valid even for collapsed rest!)
        scene.frame_set(f_cal)
        bpy.context.view_layer.update()
        src_h = _measure_hips_height_over_feet(src_arm, src_map, use_pose=True)
        tgt_h = _measure_hips_height_over_feet(tgt_arm, tgt_map, use_pose=False)
        h_scale = max(0.55, min(1.85, tgt_h / max(0.25, src_h)))
        src_hips_name = src_map["hips"]
        src_hips_base_z = float((src_arm.matrix_world @ src_arm.pose.bones[src_hips_name].head).z)

        # Precompute target parent rest world rotation for every mapped target bone
        tgt_arm_rot_w = tgt_arm.matrix_world.to_3x3().normalized()
        tgt_bone_to_role = {tgt_map[r]: r for r in shared_roles}
        tgt_parent_rest_w: dict[str, Matrix] = {}
        tgt_parent_role: dict[str, str | None] = {}
        for role in shared_roles:
            tb = tgt_arm.data.bones[tgt_map[role]]
            p = tb.parent
            p_role = None
            while p is not None:
                if p.name in tgt_bone_to_role:
                    p_role = tgt_bone_to_role[p.name]
                    break
                p = p.parent
            tgt_parent_role[role] = p_role
            if tb.parent is not None:
                tgt_parent_rest_w[role] = (tgt_arm.matrix_world @ tb.parent.matrix_local).to_3x3().normalized()
            else:
                tgt_parent_rest_w[role] = tgt_arm_rot_w

        # Capture initial dance-start XY offset so dancer starts centered on the stage at (0, 0)
        tgt_hips_name = tgt_map["hips"]
        scene.frame_set(play_f0)
        bpy.context.view_layer.update()
        src_hips_f0_w = (src_arm.matrix_world @ src_arm.pose.bones[src_hips_name].head).copy()

        tgt_hips_pb = tgt_arm.pose.bones[tgt_hips_name]
        tgt_hips_bone_mat_inv = (tgt_arm.matrix_world @ tgt_arm.data.bones[tgt_hips_name].matrix_local).to_3x3().normalized().inverted()

        # Foot roles to guard against floor penetration
        foot_check_bones = [
            tgt_map[r]
            for r in ("left_foot", "right_foot", "left_toes", "right_toes")
            if r in tgt_map and tgt_map[r] in tgt_arm.pose.bones
        ]
        # Measure rest foot clearance so high-heels stay grounded cleanly at Z=0!
        tgt_meshes = [o for o in bpy.data.objects if o.type == "MESH" and not o.hide_render and o.find_armature() == tgt_arm]
        rest_foot_bone_z = (
            min(float((tgt_arm.matrix_world @ tgt_arm.data.bones[bn].head_local).z) for bn in foot_check_bones)
            if foot_check_bones
            else 0.08
        )
        rest_mesh_min_z = 0.0
        if tgt_meshes:
            mzs = [float((m.matrix_world @ Vector(c)).z) for m in tgt_meshes for c in m.bound_box]
            if mzs:
                rest_mesh_min_z = min(mzs)
        foot_clearance = max(0.03, rest_foot_bone_z - rest_mesh_min_z)

        # Detect zero-length / End-Site optical hands (e.g. Bandai Namco BVH / MediaPipe 3D BVH)
        # where raw BVH Hand channels contain uncalibrated Maya offsets or 100°–160° optical wrist folds!
        src_hand_endsite: dict[str, bool] = {}
        src_hand_rel_cal: dict[str, Matrix] = {}
        scene.frame_set(f_cal)
        bpy.context.view_layer.update()
        for h_role, e_role in (("left_hand", "left_elbow"), ("right_hand", "right_elbow")):
            if h_role in shared_roles:
                sb_h = src_arm.data.bones[src_map[h_role]]
                is_end = (len(sb_h.children) == 0) or (float(sb_h.length) < 0.025)
                src_hand_endsite[h_role] = is_end
                if e_role in src_map:
                    r_e_cal = (src_arm.matrix_world @ src_arm.pose.bones[src_map[e_role]].matrix).to_3x3().normalized()
                    r_h_cal = (src_arm.matrix_world @ src_arm.pose.bones[src_map[h_role]].matrix).to_3x3().normalized()
                    src_hand_rel_cal[h_role] = r_e_cal.inverted() @ r_h_cal

        lower_leg_motion_sum = 0.0
        min_foot_z_observed = 99.0
        max_wrist_deg_observed = 0.0
        prev_q: dict[str, Quaternion] = {}

        for idx in range(total_frames):
            sf = play_f0 + idx
            tf = f_start + idx
            scene.frame_set(sf)
            bpy.context.view_layer.update()

            solved_tgt_w: dict[str, Matrix] = {}
            for role in shared_roles:
                spb = src_arm.pose.bones[src_map[role]]
                tpb = tgt_arm.pose.bones[tgt_map[role]]
                p_role = tgt_parent_role[role]
                if p_role is not None and p_role in solved_tgt_w:
                    R_anc_delta = solved_tgt_w[p_role] @ tgt_rest_w[p_role].inverted()
                    R_parent_cur_w = R_anc_delta @ tgt_parent_rest_w[role]
                else:
                    R_parent_cur_w = tgt_parent_rest_w[role]
                R_rest_rel = tgt_parent_rest_w[role].inverted() @ tgt_rest_w[role]

                if role in ("left_hand", "right_hand") and src_hand_endsite.get(role, False):
                    # Body-only optical mocap has no hand/finger markers: extract gentle damped forearm-relative
                    # wrist delta instead of raw broken 100°–160° End-Site orientation!
                    e_role = "left_elbow" if role == "left_hand" else "right_elbow"
                    if e_role in src_map and role in src_hand_rel_cal:
                        r_e = (src_arm.matrix_world @ src_arm.pose.bones[src_map[e_role]].matrix).to_3x3().normalized()
                        r_h = (src_arm.matrix_world @ spb.matrix).to_3x3().normalized()
                        rel_cur = r_e.inverted() @ r_h
                        rel_delta = src_hand_rel_cal[role].inverted() @ rel_cur
                        q_raw = rel_delta.to_quaternion()
                        if q_raw.w < 0.0:
                            q_raw.negate()
                        # Attenuate noisy End-Site wrist sway cleanly and clamp to graceful human limits!
                        q = Quaternion((1.0, 0.0, 0.0, 0.0)).slerp(q_raw, 0.30)
                        q = _clamp_quaternion_swing_twist(q, max_swing_deg=22.0, max_twist_deg=10.0)
                    else:
                        q = Quaternion((1.0, 0.0, 0.0, 0.0))
                else:
                    R_src_w = (src_arm.matrix_world @ spb.matrix).to_3x3().normalized()
                    F_src_cur_w = R_align @ (R_src_w @ C_src[role])
                    R_desired_w = F_src_cur_w @ T_tgt[role]
                    R_pose_local = R_rest_rel.inverted() @ (R_parent_cur_w.inverted() @ R_desired_w)
                    q = R_pose_local.to_quaternion()
                    if role in ("left_hand", "right_hand"):
                        q = _clamp_quaternion_swing_twist(q, max_swing_deg=42.0, max_twist_deg=20.0)
                    elif role in ("left_elbow", "right_elbow"):
                        q = _clamp_quaternion_swing_twist(q, max_swing_deg=138.0, max_twist_deg=72.0)

                # Continuity hemisphere check + light temporal slerp smoothing on arms/wrists to prevent jitter/pops
                if role in prev_q:
                    pq = prev_q[role]
                    if q.dot(pq) < 0.0:
                        q.negate()
                    if role in ("left_hand", "right_hand"):
                        q = pq.slerp(q, 0.42).normalized()
                    elif role in ("left_elbow", "right_elbow"):
                        q = pq.slerp(q, 0.78).normalized()
                prev_q[role] = q.copy()

                # Record actual post-clamped world matrix for children in the kinematic chain
                solved_tgt_w[role] = R_parent_cur_w @ R_rest_rel @ q.to_matrix()

                tpb.rotation_mode = "QUATERNION"
                tpb.rotation_quaternion = q
                tpb.keyframe_insert(data_path="rotation_quaternion", frame=tf)

                if role in ("left_lower_leg", "right_lower_leg"):
                    lower_leg_motion_sum += abs(q.angle)
                elif role in ("left_hand", "right_hand"):
                    max_wrist_deg_observed = max(max_wrist_deg_observed, math.degrees(q.angle))

            # Root (hips) world translation: centered horizontally at stage (0,0), height-scaled vertically
            src_hips_cur_w = src_arm.matrix_world @ src_arm.pose.bones[src_hips_name].head
            disp_w = Vector(
                (
                    (src_hips_cur_w.x - src_hips_f0_w.x) * h_scale,
                    (src_hips_cur_w.y - src_hips_f0_w.y) * h_scale,
                    (src_hips_cur_w.z - src_hips_base_z) * h_scale,
                )
            )
            disp_aligned_w = R_align @ disp_w
            # Keep dancer gracefully within 1.8m stage radius so framing stays crisp
            disp_aligned_w.x = max(-0.95, min(0.95, disp_aligned_w.x))
            disp_aligned_w.y = max(-0.85, min(0.85, disp_aligned_w.y))
            tgt_hips_pb.location = tgt_hips_bone_mat_inv @ disp_aligned_w

            # Floor anti-penetration check!
            if foot_check_bones:
                bpy.context.view_layer.update()
                cur_foot_z = min(float((tgt_arm.matrix_world @ tgt_arm.pose.bones[bn].head).z) for bn in foot_check_bones)
                if cur_foot_z < foot_clearance:
                    lift = foot_clearance - cur_foot_z
                    disp_aligned_w.z += lift
                    tgt_hips_pb.location = tgt_hips_bone_mat_inv @ disp_aligned_w
                    cur_foot_z += lift
                min_foot_z_observed = min(min_foot_z_observed, cur_foot_z - foot_clearance)

            tgt_hips_pb.keyframe_insert(data_path="location", frame=tf)

        scene.frame_start = f_start
        scene.frame_end = f_end
        rk.set_interpolation_smooth(tgt_arm, "BEZIER")
    finally:
        # Cleanly remove temporary source motion rig objects
        for o in created_objs:
            if o and o.name in bpy.data.objects:
                bpy.data.objects.remove(o, do_unlink=True)

    # Graceful articulated idol dance finger poses (eliminates stiff flat mannequin paddles!)
    finger_bones_baked = _bake_idol_dance_fingers(tgt_arm, tgt_map, f_start, f_end, fps, list(beats_sec or []))

    # Secondary hair & skirt physics baking
    phys_count = 0
    if enable_physics:
        sec_bones = _discover_secondary_physics_bones(tgt_arm, set(tgt_map.values()))
        phys_count = _bake_secondary_spring_physics(tgt_arm, sec_bones, f_start, f_end, fps)

    # Charming stage facial expressions (smile + blinks + chorus wink)
    _bake_idol_stage_expressions(tgt_arm, tgt_rig_info, f_start, f_end, fps, list(beats_sec or []))

    scene.frame_set(f_start)
    bpy.context.view_layer.update()
    return {
        "mode": "universal_retarget",
        "armature": tgt_arm.name,
        "motion_file": str(mpath),
        "frame_start": f_start,
        "frame_end": f_end,
        "total_frames": f_end - f_start + 1,
        "duration_sec": round((f_end - f_start + 1) / float(fps), 3),
        "bones_retargeted": len(shared_roles),
        "retargeted_roles": shared_roles,
        "height_scale": round(h_scale, 3),
        "yaw_align_deg": round(math.degrees(yaw_delta), 1),
        "calibration_mode": calibration_mode,
        "calibration_frame": f_cal,
        "trimmed_start_frame": play_f0,
        "lower_leg_motion_rad": round(lower_leg_motion_sum, 3),
        "max_wrist_deg": round(max_wrist_deg_observed, 1),
        "finger_bones_baked": finger_bones_baked,
        "min_foot_floor_delta_m": round(min_foot_z_observed, 4) if min_foot_z_observed < 50 else 0.0,
        "physics_bones_baked": phys_count,
    }
