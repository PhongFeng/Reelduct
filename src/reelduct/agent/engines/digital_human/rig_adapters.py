"""Universal Cross-Rig Digital Human Performance Layer for Blender 5.3.

Drives 15 Mandarin visemes, mouth-safe expressions, natural blinks, eye gaze, breathing,
20 keyword-anchored upper-body + finger gestures, and 5 studio camera motions uniformly across:
  - `vrm`       : VRoid / VRM 0.0 and VRM 1.0 avatars (native humanoid + BlendShape / Expression binds)
  - `mpfb2`     : MPFB2 163-bone realistic 3D humans (body + facial bone articulation + optional shape keys)
  - `arkit_glb` : Custom uploaded `.glb` / `.fbx` avatars (Mixamo / Ready Player Me / ARKit 52)
  - `gnm`       : Legacy Google GNM Body v4 64-joint avatars (100% backward compatible)
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from typing import Any

import bpy
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Euler, Matrix, Vector

_DH_DIR = str(Path(__file__).resolve().parent)
_BO_DIR = str(Path(__file__).resolve().parent.parent / "blender_orchestration")
for _p in (_DH_DIR, _BO_DIR):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import reelduct_bpy_kit as rk  # noqa: E402


# ------------------------------------------------ Canonical Bone Mapping
# Canonical bone roles used by our 20 presenter gestures:
#   hips, spine_1, spine_2, spine_3, neck, head, left_eye, right_eye,
#   left_shoulder, left_arm, left_elbow, left_hand,
#   right_shoulder, right_arm, right_elbow, right_hand,
#   plus optional finger chains: {l|r}_{thumb|index|middle|ring|little}_{1|2|3}

VRM0_TO_CANONICAL: dict[str, str] = {
    "hips": "hips",
    "spine": "spine_1",
    "chest": "spine_2",
    "upperChest": "spine_3",
    "neck": "neck",
    "head": "head",
    "leftEye": "left_eye",
    "rightEye": "right_eye",
    "leftShoulder": "left_shoulder",
    "leftUpperArm": "left_arm",
    "leftLowerArm": "left_elbow",
    "leftHand": "left_hand",
    "rightShoulder": "right_shoulder",
    "rightUpperArm": "right_arm",
    "rightLowerArm": "right_elbow",
    "rightHand": "right_hand",
    "leftThumbProximal": "l_thumb_1",
    "leftThumbIntermediate": "l_thumb_2",
    "leftThumbDistal": "l_thumb_3",
    "leftIndexProximal": "l_index_1",
    "leftIndexIntermediate": "l_index_2",
    "leftIndexDistal": "l_index_3",
    "leftMiddleProximal": "l_middle_1",
    "leftMiddleIntermediate": "l_middle_2",
    "leftMiddleDistal": "l_middle_3",
    "leftRingProximal": "l_ring_1",
    "leftRingIntermediate": "l_ring_2",
    "leftRingDistal": "l_ring_3",
    "leftLittleProximal": "l_little_1",
    "leftLittleIntermediate": "l_little_2",
    "leftLittleDistal": "l_little_3",
    "rightThumbProximal": "r_thumb_1",
    "rightThumbIntermediate": "r_thumb_2",
    "rightThumbDistal": "r_thumb_3",
    "rightIndexProximal": "r_index_1",
    "rightIndexIntermediate": "r_index_2",
    "rightIndexDistal": "r_index_3",
    "rightMiddleProximal": "r_middle_1",
    "rightMiddleIntermediate": "r_middle_2",
    "rightMiddleDistal": "r_middle_3",
    "rightRingProximal": "r_ring_1",
    "rightRingIntermediate": "r_ring_2",
    "rightRingDistal": "r_ring_3",
    "rightLittleProximal": "r_little_1",
    "rightLittleIntermediate": "r_little_2",
    "rightLittleDistal": "r_little_3",
}

VRM1_ATTR_TO_CANONICAL: dict[str, str] = {
    "hips": "hips",
    "spine": "spine_1",
    "chest": "spine_2",
    "upper_chest": "spine_3",
    "neck": "neck",
    "head": "head",
    "left_eye": "left_eye",
    "right_eye": "right_eye",
    "left_shoulder": "left_shoulder",
    "left_upper_arm": "left_arm",
    "left_lower_arm": "left_elbow",
    "left_hand": "left_hand",
    "right_shoulder": "right_shoulder",
    "right_upper_arm": "right_arm",
    "right_lower_arm": "right_elbow",
    "right_hand": "right_hand",
    "left_thumb_metacarpal": "l_thumb_1",
    "left_thumb_proximal": "l_thumb_2",
    "left_thumb_distal": "l_thumb_3",
    "left_index_proximal": "l_index_1",
    "left_index_intermediate": "l_index_2",
    "left_index_distal": "l_index_3",
    "left_middle_proximal": "l_middle_1",
    "left_middle_intermediate": "l_middle_2",
    "left_middle_distal": "l_middle_3",
    "left_ring_proximal": "l_ring_1",
    "left_ring_intermediate": "l_ring_2",
    "left_ring_distal": "l_ring_3",
    "left_little_proximal": "l_little_1",
    "left_little_intermediate": "l_little_2",
    "left_little_distal": "l_little_3",
    "right_thumb_metacarpal": "r_thumb_1",
    "right_thumb_proximal": "r_thumb_2",
    "right_thumb_distal": "r_thumb_3",
    "right_index_proximal": "r_index_1",
    "right_index_intermediate": "r_index_2",
    "right_index_distal": "r_index_3",
    "right_middle_proximal": "r_middle_1",
    "right_middle_intermediate": "r_middle_2",
    "right_middle_distal": "r_middle_3",
    "right_ring_proximal": "r_ring_1",
    "right_ring_intermediate": "r_ring_2",
    "right_ring_distal": "r_ring_3",
    "right_little_proximal": "r_little_1",
    "right_little_intermediate": "r_little_2",
    "right_little_distal": "r_little_3",
}

MPFB2_BONE_MAP: dict[str, str] = {
    "hips": "root",
    "spine_1": "spine04",
    "spine_2": "spine02",
    "spine_3": "spine01",
    "neck": "neck02",
    "head": "head",
    "left_eye": "eye.L",
    "right_eye": "eye.R",
    "left_shoulder": "clavicle.L",
    "left_arm": "upperarm01.L",
    "left_elbow": "lowerarm01.L",
    "left_hand": "wrist.L",
    "right_shoulder": "clavicle.R",
    "right_arm": "upperarm01.R",
    "right_elbow": "lowerarm01.R",
    "right_hand": "wrist.R",
    "l_thumb_1": "finger1-1.L",
    "l_thumb_2": "finger1-2.L",
    "l_thumb_3": "finger1-3.L",
    "l_index_1": "finger2-1.L",
    "l_index_2": "finger2-2.L",
    "l_index_3": "finger2-3.L",
    "l_middle_1": "finger3-1.L",
    "l_middle_2": "finger3-2.L",
    "l_middle_3": "finger3-3.L",
    "l_ring_1": "finger4-1.L",
    "l_ring_2": "finger4-2.L",
    "l_ring_3": "finger4-3.L",
    "l_little_1": "finger5-1.L",
    "l_little_2": "finger5-2.L",
    "l_little_3": "finger5-3.L",
    "r_thumb_1": "finger1-1.R",
    "r_thumb_2": "finger1-2.R",
    "r_thumb_3": "finger1-3.R",
    "r_index_1": "finger2-1.R",
    "r_index_2": "finger2-2.R",
    "r_index_3": "finger2-3.R",
    "r_middle_1": "finger3-1.R",
    "r_middle_2": "finger3-2.R",
    "r_middle_3": "finger3-3.R",
    "r_ring_1": "finger4-1.R",
    "r_ring_2": "finger4-2.R",
    "r_ring_3": "finger4-3.R",
    "r_little_1": "finger5-1.R",
    "r_little_2": "finger5-2.R",
    "r_little_3": "finger5-3.R",
}

GNM_BONE_MAP: dict[str, str] = {
    "hips": "hips",
    "spine_1": "spine_1",
    "spine_2": "spine_2",
    "spine_3": "spine_3",
    "neck": "neck",
    "head": "head",
    "left_eye": "left_eye",
    "right_eye": "right_eye",
    "left_shoulder": "left_shoulder",
    "left_arm": "left_arm",
    "left_elbow": "left_elbow",
    "left_hand": "left_hand",
    "right_shoulder": "right_shoulder",
    "right_arm": "right_arm",
    "right_elbow": "right_elbow",
    "right_hand": "right_hand",
    "l_thumb_1": "left_thumb_1",
    "l_thumb_2": "left_thumb_2",
    "l_thumb_3": "left_thumb_3",
    "l_index_1": "left_index_1",
    "l_index_2": "left_index_2",
    "l_index_3": "left_index_3",
    "l_middle_1": "left_middle_1",
    "l_middle_2": "left_middle_2",
    "l_middle_3": "left_middle_3",
    "l_ring_1": "left_ring_1",
    "l_ring_2": "left_ring_2",
    "l_ring_3": "left_ring_3",
    "l_little_1": "left_pinky_1",
    "l_little_2": "left_pinky_2",
    "l_little_3": "left_pinky_3",
    "r_thumb_1": "right_thumb_1",
    "r_thumb_2": "right_thumb_2",
    "r_thumb_3": "right_thumb_3",
    "r_index_1": "right_index_1",
    "r_index_2": "right_index_2",
    "r_index_3": "right_index_3",
    "r_middle_1": "right_middle_1",
    "r_middle_2": "right_middle_2",
    "r_middle_3": "right_middle_3",
    "r_ring_1": "right_ring_1",
    "r_ring_2": "right_ring_2",
    "r_ring_3": "right_ring_3",
    "r_little_1": "right_pinky_1",
    "r_little_2": "right_pinky_2",
    "r_little_3": "right_pinky_3",
}

FUZZY_BONE_ALIASES: dict[str, tuple[str, ...]] = {
    "hips": ("hips", "pelvis", "mixamorig:hips", "j_bip_c_hips", "root"),
    "spine_1": ("spine", "spine1", "spine_1", "mixamorig:spine", "j_bip_c_spine", "spine04"),
    "spine_2": ("spine2", "spine_2", "chest", "mixamorig:spine1", "j_bip_c_chest", "spine02"),
    "spine_3": ("spine3", "spine_3", "upperchest", "upper_chest", "mixamorig:spine2", "j_bip_c_upperchest", "spine01"),
    "neck": ("neck", "neck02", "neck_01", "mixamorig:neck", "j_bip_c_neck"),
    "head": ("head", "head 1", "mixamorig:head", "j_bip_c_head"),
    "left_eye": ("lefteye", "left_eye", "eye.l", "j_adj_l_faceeye"),
    "right_eye": ("righteye", "right_eye", "eye.r", "j_adj_r_faceeye"),
    "left_shoulder": ("leftshoulder", "left_shoulder", "clavicle.l", "shoulder.l", "mixamorig:leftshoulder", "j_bip_l_shoulder"),
    "left_arm": ("leftarm", "leftupperarm", "left_arm", "upperarm01.l", "upper_arm.l", "mixamorig:leftarm", "j_bip_l_upperarm"),
    "left_elbow": ("leftforearm", "leftlowerarm", "left_elbow", "lowerarm01.l", "lower_arm.l", "mixamorig:leftforearm", "j_bip_l_lowerarm"),
    "left_hand": ("lefthand", "left_hand", "hand.l", "wrist.l", "mixamorig:lefthand", "j_bip_l_hand"),
    "right_shoulder": ("rightshoulder", "right_shoulder", "clavicle.r", "shoulder.r", "mixamorig:rightshoulder", "j_bip_r_shoulder"),
    "right_arm": ("rightarm", "rightupperarm", "right_arm", "upperarm01.r", "upper_arm.r", "mixamorig:rightarm", "j_bip_r_upperarm"),
    "right_elbow": ("rightforearm", "rightlowerarm", "right_elbow", "lowerarm01.r", "lower_arm.r", "mixamorig:rightforearm", "j_bip_r_lowerarm"),
    "right_hand": ("righthand", "right_hand", "hand.r", "wrist.r", "mixamorig:righthand", "j_bip_r_hand"),
}


# ----------------------------------------- Mandarin 15 Visemes -> VRM 5 Vowels
# Maps our 15 Mandarin visemes cleanly into VRM's canonical vowels (`a`, `i`, `u`, `e`, `o`)
# Note: bilabial `viseme_PP` intentionally yields 0.0 on all open vowels -> crisp lip closure!
MANDARIN_TO_VRM_VOWELS: dict[str, dict[str, float]] = {
    "viseme_sil": {},
    "viseme_PP": {},  # b/p/m bilabial seal (closed mouth!)
    "viseme_FF": {"i": 0.28, "u": 0.16},
    "viseme_TH": {"i": 0.22, "e": 0.22},
    "viseme_DD": {"e": 0.34, "i": 0.18},
    "viseme_kk": {"e": 0.38, "a": 0.20},
    "viseme_CH": {"u": 0.38, "i": 0.22},
    "viseme_SS": {"i": 0.48},
    "viseme_nn": {"e": 0.30, "i": 0.16},
    "viseme_RR": {"u": 0.34, "o": 0.24},
    "viseme_aa": {"a": 0.92},
    "viseme_E": {"e": 0.78, "a": 0.14},
    "viseme_ih": {"i": 0.78},
    "viseme_oh": {"o": 0.85},
    "viseme_ou": {"u": 0.88},
}

# Maps our 15 Mandarin visemes -> ARKit 52 blendshape weights (for RPM / custom GLB/FBX)
MANDARIN_TO_ARKIT: dict[str, dict[str, float]] = {
    "viseme_sil": {},
    "viseme_PP": {"mouthClose": 0.85, "mouthPressLeft": 0.45, "mouthPressRight": 0.45},
    "viseme_FF": {"mouthLowerDownLeft": 0.25, "mouthLowerDownRight": 0.25, "mouthRollLower": 0.55},
    "viseme_TH": {"jawOpen": 0.18, "mouthStretchLeft": 0.22, "mouthStretchRight": 0.22},
    "viseme_DD": {"jawOpen": 0.24, "mouthUpperUpLeft": 0.18, "mouthUpperUpRight": 0.18},
    "viseme_kk": {"jawOpen": 0.32},
    "viseme_CH": {"jawOpen": 0.22, "mouthFunnel": 0.52},
    "viseme_SS": {"jawOpen": 0.12, "mouthStretchLeft": 0.42, "mouthStretchRight": 0.42},
    "viseme_nn": {"jawOpen": 0.20},
    "viseme_RR": {"jawOpen": 0.22, "mouthFunnel": 0.42},
    "viseme_aa": {"jawOpen": 0.72, "mouthLowerDownLeft": 0.35, "mouthLowerDownRight": 0.35},
    "viseme_E": {"jawOpen": 0.38, "mouthStretchLeft": 0.45, "mouthStretchRight": 0.45},
    "viseme_ih": {"jawOpen": 0.20, "mouthSmileLeft": 0.35, "mouthSmileRight": 0.35, "mouthStretchLeft": 0.30, "mouthStretchRight": 0.30},
    "viseme_oh": {"jawOpen": 0.52, "mouthFunnel": 0.65},
    "viseme_ou": {"jawOpen": 0.28, "mouthPucker": 0.82},
}

# Maps our 15 Mandarin visemes -> MPFB2 `default` facial bone character-space rotations (degrees)
# Tested against MPFB2 `default` 163-bone rig:
#   jaw pitch_x > 0 opens mouth downward!
#   oris01/02 = lower lip center, oris06/05 = upper lip center, oris03/04.L/R = mouth corners, risorius02/03 = cheek pull!
MANDARIN_TO_MPFB2_FACE: dict[str, dict[str, tuple[float, float, float]]] = {
    "viseme_sil": {},
    "viseme_PP": {
        "jaw": (-2.5, 0.0, 0.0),
        "oris01": (-10.0, 0.0, 0.0),
        "oris06": (9.0, 0.0, 0.0),
    },
    "viseme_FF": {
        "jaw": (3.5, 0.0, 0.0),
        "oris01": (-12.0, 0.0, 0.0),
        "oris06": (-6.0, 0.0, 0.0),
    },
    "viseme_TH": {"jaw": (5.5, 0.0, 0.0)},
    "viseme_DD": {"jaw": (7.5, 0.0, 0.0)},
    "viseme_kk": {"jaw": (9.5, 0.0, 0.0)},
    "viseme_CH": {
        "jaw": (6.0, 0.0, 0.0),
        "oris03.L": (0.0, 0.0, -14.0),
        "oris03.R": (0.0, 0.0, 14.0),
        "oris06": (-8.0, 0.0, 0.0),
    },
    "viseme_SS": {
        "jaw": (3.8, 0.0, 0.0),
        "oris03.L": (0.0, 0.0, 14.0),
        "oris03.R": (0.0, 0.0, -14.0),
    },
    "viseme_nn": {"jaw": (6.0, 0.0, 0.0)},
    "viseme_RR": {
        "jaw": (6.5, 0.0, 0.0),
        "oris03.L": (0.0, 0.0, -12.0),
        "oris03.R": (0.0, 0.0, 12.0),
    },
    "viseme_aa": {
        "jaw": (16.5, 0.0, 0.0),
        "oris01": (8.0, 0.0, 0.0),
        "oris06": (-7.0, 0.0, 0.0),
    },
    "viseme_E": {
        "jaw": (10.5, 0.0, 0.0),
        "oris03.L": (0.0, 0.0, 15.0),
        "oris03.R": (0.0, 0.0, -15.0),
    },
    "viseme_ih": {
        "jaw": (5.0, 0.0, 0.0),
        "oris03.L": (-5.0, 0.0, 18.0),
        "oris03.R": (-5.0, 0.0, -18.0),
    },
    "viseme_oh": {
        "jaw": (13.0, 0.0, 0.0),
        "oris03.L": (0.0, 0.0, -18.0),
        "oris03.R": (0.0, 0.0, 18.0),
        "oris06": (-10.0, 0.0, 0.0),
    },
    "viseme_ou": {
        "jaw": (8.0, 0.0, 0.0),
        "oris03.L": (0.0, 0.0, -24.0),
        "oris03.R": (0.0, 0.0, 24.0),
        "oris06": (-12.0, 0.0, 0.0),
        "oris01": (10.0, 0.0, 0.0),
    },
}


# ------------------------------------------- Rig Inspection & Profile Detection
def _extract_vrm_metadata(arm_obj: Any) -> tuple[dict[str, str], dict[str, list[tuple[str, str, float]]]]:
    """Extract canonical bone map and expression/viseme morph binds from VRM 0.0 or VRM 1.0 extension."""
    bone_map: dict[str, str] = {}
    expr_binds: dict[str, list[tuple[str, str, float]]] = {}
    ext = getattr(arm_obj.data, "vrm_addon_extension", None)
    if ext is None:
        return bone_map, expr_binds

    spec = str(getattr(ext, "spec_version", "") or "")
    if spec == "1.0" and hasattr(ext, "vrm1"):
        hb = ext.vrm1.humanoid.human_bones
        for attr, canon in VRM1_ATTR_TO_CANONICAL.items():
            entry = getattr(hb, attr, None)
            bname = getattr(getattr(entry, "node", None), "bone_name", "") if entry else ""
            if bname and bname in arm_obj.data.bones:
                bone_map[canon] = bname

        preset = ext.vrm1.expressions.preset
        vrm1_presets = {
            "a": "aa",
            "i": "ih",
            "u": "ou",
            "e": "ee",
            "o": "oh",
            "blink": "blink",
            "blink_l": "blink_left",
            "blink_r": "blink_right",
            "joy": "happy",
            "fun": "relaxed",
            "angry": "angry",
            "sorrow": "sad",
            "surprised": "surprised",
        }
        for key, attr in vrm1_presets.items():
            ex = getattr(preset, attr, None)
            if ex is None:
                continue
            binds: list[tuple[str, str, float]] = []
            for b in getattr(ex, "morph_target_binds", []):
                mname = getattr(getattr(b, "node", None), "mesh_object_name", "")
                idx = str(getattr(b, "index", "") or "")
                w = float(getattr(b, "weight", 1.0) or 1.0)
                if mname and idx:
                    binds.append((mname, idx, w))
            if binds:
                expr_binds[key] = binds
    elif hasattr(ext, "vrm0"):
        for h in getattr(ext.vrm0.humanoid, "human_bones", []):
            bname = getattr(getattr(h, "node", None), "bone_name", "")
            canon = VRM0_TO_CANONICAL.get(str(getattr(h, "bone", "")))
            if canon and bname and bname in arm_obj.data.bones:
                bone_map[canon] = bname

        for g in getattr(ext.vrm0.blend_shape_master, "blend_shape_groups", []):
            pname = str(getattr(g, "preset_name", "") or "").lower()
            gname = str(getattr(g, "name", "") or "").lower()
            key = pname if pname and pname != "unknown" else gname
            binds = []
            for b in getattr(g, "binds", []):
                mname = getattr(getattr(b, "mesh", None), "mesh_object_name", "")
                idx = str(getattr(b, "index", "") or "")
                w = float(getattr(b, "weight", 1.0) or 1.0)
                if mname and idx:
                    binds.append((mname, idx, w))
            if key and binds:
                expr_binds[key] = binds

    return bone_map, expr_binds


def detect_rig_profile(arm_obj: Any, body_obj: Any | None = None) -> dict[str, Any]:
    """Detect whether an armature is `vrm`, `mpfb2`, `gnm`, or `arkit_glb` and resolve bone + facial bindings."""
    bones = set(arm_obj.data.bones.keys())
    custom_profile = str(arm_obj.get("reelduct_rig_profile") or "").strip().lower()

    # 1. Check VRM 0.0 / 1.0 extension first
    vrm_bones, vrm_expr_binds = _extract_vrm_metadata(arm_obj)
    if vrm_bones and len(vrm_bones) >= 6:
        return {
            "profile": "vrm",
            "bone_map": vrm_bones,
            "vrm_expr_binds": vrm_expr_binds,
        }

    # 2. Check MPFB2 default rig (`upperarm01.L`, `spine01`, `jaw`)
    if custom_profile == "mpfb2" or ("upperarm01.L" in bones and "spine01" in bones):
        bmap = {k: v for k, v in MPFB2_BONE_MAP.items() if v in bones}
        return {
            "profile": "mpfb2",
            "bone_map": bmap,
            "vrm_expr_binds": {},
        }

    # 3. Check GNM v4 (`spine_3`, `left_arm`, `right_elbow`)
    if custom_profile == "gnm" or ("spine_3" in bones and "left_arm" in bones and "right_elbow" in bones):
        bmap = {k: v for k, v in GNM_BONE_MAP.items() if v in bones}
        return {
            "profile": "gnm",
            "bone_map": bmap,
            "vrm_expr_binds": {},
        }

    # 4. Generic / Mixamo / ARKit GLB/FBX fuzzy resolution
    lower_lookup = {b.lower(): b for b in bones}
    bmap: dict[str, str] = {}
    for canon, aliases in FUZZY_BONE_ALIASES.items():
        for al in aliases:
            if al in lower_lookup:
                bmap[canon] = lower_lookup[al]
                break
        if canon not in bmap:
            for al in aliases:
                hit = next((orig for low, orig in lower_lookup.items() if al in low), None)
                if hit:
                    bmap[canon] = hit
                    break

    # Check if VRM-like Face shape keys exist even if VRM metadata was stripped
    profile = "arkit_glb"
    if body_obj and body_obj.data and body_obj.data.shape_keys:
        sks = set(body_obj.data.shape_keys.key_blocks.keys())
        if any(k.startswith("viseme_") for k in sks):
            profile = "gnm"
        elif any("Fcl_MTH_A" in k or k in ("A", "aa", "lip_a") for k in sks):
            profile = "vrm"
    return {
        "profile": profile,
        "bone_map": bmap,
        "vrm_expr_binds": {},
    }


# ----------------------------------------- Dynamic T-pose vs A-pose Calibration
def compute_calibrated_presenter_base_pose(arm_obj: Any, bone_map: dict[str, str]) -> dict[str, tuple[float, float, float]]:
    """Auto-calibrate presenter resting arm-drop angles from the rig's actual rest pose (T-pose vs A-pose!).

    Character space (+X = character left, -Y = forward toward camera, +Z = up):
      - Left arm extends along +X (T-pose) or +X/-Z (A-pose).
      - Positive roll_y rotates +X -> -Z (lowering the left arm).
      - Negative roll_y rotates -X -> -Z (lowering the right arm).
    We drop upper arms to ~78 deg below horizontal (relaxed natural presenter sides close to torso)
    and apply a gentle ~28 deg natural elbow flexion so arms NEVER stick out in a stiff A/T-pose!
    """
    target_drop_deg = 78.0

    def _measure_arm_drop(upper_key: str, lower_key: str, default_rest_below_horiz: float) -> float:
        ub_name = bone_map.get(upper_key)
        lb_name = bone_map.get(lower_key)
        ub = arm_obj.data.bones.get(ub_name) if ub_name else None
        lb = arm_obj.data.bones.get(lb_name) if lb_name else None
        if ub is None:
            return max(8.0, target_drop_deg - default_rest_below_horiz)
        vec = (lb.head_local - ub.head_local) if lb is not None else (ub.tail_local - ub.head_local)
        horiz = math.hypot(vec.x, vec.y)
        if horiz < 1e-4:
            return 8.0
        rest_below_deg = math.degrees(math.atan2(-vec.z, horiz))
        delta = target_drop_deg - rest_below_deg
        return max(6.0, min(80.0, delta))

    l_drop = _measure_arm_drop("left_arm", "left_elbow", default_rest_below_horiz=40.0)
    r_drop = _measure_arm_drop("right_arm", "right_elbow", default_rest_below_horiz=40.0)

    return {
        "right_shoulder": (0.0, -3.5, 0.0),
        "right_arm": (-4.0, -r_drop, -4.0),
        "right_elbow": (-22.0, 0.0, 4.0),
        "right_hand": (0.0, 0.0, 2.0),
        "left_shoulder": (0.0, 3.5, 0.0),
        "left_arm": (-4.0, l_drop, 4.0),
        "left_elbow": (-22.0, 0.0, -4.0),
        "left_hand": (0.0, 0.0, -2.0),
        "spine_1": (0.0, 0.0, 0.0),
        "spine_2": (0.0, 0.0, 0.0),
        "spine_3": (0.0, 0.0, 0.0),
        "neck": (0.0, 0.0, 0.0),
        "head": (0.0, 0.0, 0.0),
    }


def _set_bone_char_euler(
    arm_obj: Any,
    bone_name: str,
    rot_deg_xyz: tuple[float, float, float],
    frame: int,
    *,
    canon_role: str = "",
) -> None:
    """Apply character-space Euler `(pitch_x, roll_y, yaw_z)` cleanly into any skeleton's local bone space.

    Crucial cross-rig invariance for T-pose (VRM) vs A-pose (MPFB2/GNM):
      - Upper arms (`left_arm` / `right_arm`): compose `Rx(pitch) @ Rz(yaw) @ Ry(roll)` so `Ry(roll)` FIRST
        drops any T-pose/A-pose arm down to natural sides (`-Z`), and THEN `Rx(pitch < 0)` cleanly lifts
        the arm forward toward camera (`-Y`) rather than twisting around the T-pose bone axis!
      - Forearms/Elbows (`left_elbow` / `right_elbow`): use the true anatomical hinge axis
        `axis_flex = u_rest.cross(Vector((0, -1, 0)))` so `pitch < 0` ALWAYS flexes the elbow cleanly
        forward/upward toward the chest on T-pose, A-pose, and down-pose rigs alike!
    """
    pb = arm_obj.pose.bones.get(bone_name)
    if pb is None:
        return
    pb.rotation_mode = "XYZ"
    rest_rot = pb.bone.matrix_local.to_3x3()
    px, ry, yz = (math.radians(a) for a in rot_deg_xyz)

    if canon_role in ("left_arm", "right_arm"):
        r_char = Matrix.Rotation(px, 3, "X") @ Matrix.Rotation(yz, 3, "Z") @ Matrix.Rotation(ry, 3, "Y")
    elif canon_role in ("left_elbow", "right_elbow"):
        u = pb.bone.tail_local - pb.bone.head_local
        if u.length < 1e-4:
            u = Vector((1.0 if canon_role == "left_elbow" else -1.0, 0.0, 0.0))
        else:
            u = u.normalized()
        # Anatomical elbow flexion bends forearm toward -Y (forward toward camera/chest!)
        axis_flex = u.cross(Vector((0.0, -1.0, 0.0)))
        if axis_flex.length < 1e-4:
            axis_flex = Vector((1.0, 0.0, 0.0))
        else:
            axis_flex.normalize()
        # `px < 0` in our gesture table means forward flexion; map `-px` onto `axis_flex`, `yz` as inward sweep, `ry` as pronation/supination
        r_flex = Matrix.Rotation(-px, 3, axis_flex)
        r_twist = Matrix.Rotation(ry, 3, u)
        # Inward sweep toward torso center (`yaw_z` bends across body)
        r_inward = Matrix.Rotation(yz, 3, Vector((0.0, 0.0, 1.0)))
        r_char = r_inward @ r_flex @ r_twist
    else:
        r_char = Euler((px, ry, yz), "XYZ").to_matrix()

    r_local = rest_rot.inverted() @ r_char @ rest_rot
    pb.rotation_euler = r_local.to_euler("XYZ")
    pb.keyframe_insert(data_path="rotation_euler", frame=int(frame))


def _add_deg(a: tuple[float, float, float], b: tuple[float, float, float], scale: float = 1.0) -> tuple[float, float, float]:
    return (a[0] + b[0] * scale, a[1] + b[1] * scale, a[2] + b[2] * scale)


# 20 Presenter gestures expressed in canonical character space (additive over calibrated base pose!)
GESTURE_DELTAS: dict[str, dict[str, tuple[float, float, float]]] = {
    "wave_right_hand": {
        "right_shoulder": (-5.0, 7.0, 0.0),
        "right_arm": (-40.0, 42.0, 16.0),
        "right_elbow": (-60.0, 10.0, 12.0),
        "right_hand": (-8.0, 14.0, 16.0),
        "head": (-2.0, -4.0, 4.0),
    },
    "wave_both_hands": {
        "right_arm": (-36.0, 38.0, 14.0),
        "right_elbow": (-56.0, 8.0, 10.0),
        "left_arm": (-36.0, -38.0, -14.0),
        "left_elbow": (-56.0, -8.0, -10.0),
        "head": (-3.0, 0.0, 0.0),
    },
    "open_palms_explain": {
        "right_arm": (-18.0, 14.0, -8.0),
        "right_elbow": (-34.0, 10.0, 3.0),
        "right_hand": (-8.0, 14.0, 4.0),
        "left_arm": (-18.0, -14.0, 8.0),
        "left_elbow": (-34.0, -10.0, -3.0),
        "left_hand": (-8.0, -14.0, -4.0),
    },
    "point_right_hand": {
        "right_shoulder": (-5.0, 8.0, -6.0),
        "right_arm": (-44.0, 44.0, -14.0),
        "right_elbow": (-22.0, 0.0, -6.0),
        "right_hand": (-6.0, 0.0, 0.0),
        "spine_3": (0.0, 0.0, -7.0),
        "head": (0.0, 0.0, -9.0),
    },
    "point_left_hand": {
        "left_shoulder": (-5.0, -8.0, 6.0),
        "left_arm": (-44.0, -44.0, 14.0),
        "left_elbow": (-22.0, 0.0, 6.0),
        "left_hand": (-6.0, 0.0, 0.0),
        "spine_3": (0.0, 0.0, 7.0),
        "head": (0.0, 0.0, 9.0),
    },
    "turn_to": {
        "spine_2": (0.0, 0.0, 6.0),
        "spine_3": (0.0, 0.0, 10.0),
        "neck": (0.0, 0.0, 8.0),
        "head": (-2.0, 0.0, 12.0),
    },
    "nod_head": {
        "neck": (6.0, 0.0, 0.0),
        "head": (10.0, 0.0, 0.0),
    },
    "shake_head_gentle": {
        "neck": (0.0, 0.0, 5.0),
        "head": (0.0, 0.0, 10.0),
    },
    "think_chin": {
        "right_arm": (-46.0, 14.0, 26.0),
        "right_elbow": (-74.0, 6.0, 20.0),
        "head": (5.0, 6.0, -4.0),
    },
    "count_one": {
        "right_arm": (-36.0, 22.0, 16.0),
        "right_elbow": (-56.0, 4.0, 12.0),
        "right_hand": (-10.0, 0.0, 8.0),
        "head": (-2.0, 3.0, 0.0),
    },
    "count_two": {
        "right_arm": (-38.0, 24.0, 14.0),
        "right_elbow": (-58.0, 6.0, 10.0),
        "left_arm": (-14.0, -8.0, -6.0),
        "head": (-2.0, -3.0, 2.0),
    },
    "count_three": {
        "right_arm": (-40.0, 26.0, 12.0),
        "right_elbow": (-56.0, 8.0, 8.0),
        "left_arm": (-20.0, -12.0, -10.0),
        "left_elbow": (-36.0, -4.0, -10.0),
    },
    "both_hands_emphasize": {
        "right_arm": (-34.0, 18.0, 16.0),
        "right_elbow": (-54.0, 0.0, 14.0),
        "left_arm": (-34.0, -18.0, -16.0),
        "left_elbow": (-54.0, 0.0, -14.0),
        "spine_3": (4.0, 0.0, 0.0),
    },
    "hands_together_rest": {
        "right_arm": (-18.0, 6.0, 22.0),
        "right_elbow": (-48.0, 0.0, 24.0),
        "left_arm": (-18.0, -6.0, -22.0),
        "left_elbow": (-48.0, 0.0, -24.0),
    },
    "welcome_spread": {
        "right_arm": (-24.0, 32.0, -8.0),
        "right_elbow": (-36.0, 8.0, 8.0),
        "left_arm": (-24.0, -32.0, 8.0),
        "left_elbow": (-36.0, -8.0, -8.0),
        "spine_3": (-3.0, 0.0, 0.0),
    },
    "heart_gesture": {
        "right_arm": (-32.0, 10.0, 28.0),
        "right_elbow": (-68.0, 0.0, 22.0),
        "head": (3.0, -4.0, 0.0),
    },
    "shrug_gentle": {
        "right_shoulder": (0.0, 10.0, 0.0),
        "left_shoulder": (0.0, -10.0, 0.0),
        "right_arm": (-18.0, 24.0, 6.0),
        "left_arm": (-18.0, -24.0, -6.0),
        "right_elbow": (-42.0, 0.0, 12.0),
        "left_elbow": (-42.0, 0.0, -12.0),
        "head": (2.0, 7.0, 0.0),
    },
    "lean_forward_engage": {
        "spine_2": (4.0, 0.0, 0.0),
        "spine_3": (5.0, 0.0, 0.0),
        "neck": (-4.0, 0.0, 0.0),
        "right_arm": (-22.0, 14.0, 14.0),
        "right_elbow": (-42.0, 0.0, 14.0),
    },
    "tilt_head_curious": {
        "neck": (0.0, 5.0, 4.0),
        "head": (-2.0, 9.0, 6.0),
    },
    "palm_up_present": {
        "left_arm": (-28.0, -26.0, -8.0),
        "left_elbow": (-44.0, -8.0, -10.0),
        "left_hand": (-14.0, -18.0, 0.0),
        "spine_3": (0.0, 0.0, 6.0),
    },
}


# ----------------------------------------- Facial Channel Baking Helpers
def _find_avatar_face_meshes(arm_obj: Any, preferred_name: str = "") -> list[Any]:
    """Find all meshes driven by `arm_obj` that possess Shape Keys."""
    out: list[Any] = []
    if preferred_name:
        pref = bpy.data.objects.get(preferred_name)
        if pref and pref.type == "MESH" and pref.data and pref.data.shape_keys:
            out.append(pref)
    for obj in bpy.data.objects:
        if obj.type != "MESH" or obj in out or not (obj.data and obj.data.shape_keys):
            continue
        driven = obj.parent == arm_obj or any(
            m.type == "ARMATURE" and m.object == arm_obj for m in obj.modifiers
        )
        if driven:
            out.append(obj)
    if not out:
        for obj in bpy.data.objects:
            if obj.type == "MESH" and obj.data and obj.data.shape_keys:
                out.append(obj)
    return out


def _resolve_vrm_shapekey_map(
    arm_obj: Any,
    face_meshes: list[Any],
    vrm_expr_binds: dict[str, list[tuple[str, str, float]]],
) -> dict[str, list[tuple[Any, str, float]]]:
    """Resolve logical VRM channels (`a`,`i`,`u`,`e`,`o`,`blink`,`blink_l`,`blink_r`,`joy`,`fun`,`angry`,`sorrow`,`surprised`)
    into concrete `(mesh_obj, shape_key_name, max_weight)` tuples."""
    resolved: dict[str, list[tuple[Any, str, float]]] = {}
    for ch, binds in vrm_expr_binds.items():
        items: list[tuple[Any, str, float]] = []
        for mname, sk_name, w in binds:
            mobj = bpy.data.objects.get(mname)
            if mobj is None:
                mobj = next((m for m in face_meshes if m.data.shape_keys and sk_name in m.data.shape_keys.key_blocks), None)
            if mobj and mobj.data and mobj.data.shape_keys and sk_name in mobj.data.shape_keys.key_blocks:
                items.append((mobj, sk_name, float(w)))
        if items:
            resolved[ch] = items

    # Fallback direct scan on face_meshes if any essential channel wasn't bound via VRM metadata
    fallback_patterns: dict[str, tuple[str, ...]] = {
        "a": ("fcl_mth_a", "lip_a", "vrc.v_aa", "aa", "a"),
        "i": ("fcl_mth_i", "lip_i", "vrc.v_ih", "ih", "i"),
        "u": ("fcl_mth_u", "lip_u", "vrc.v_ou", "ou", "u"),
        "e": ("fcl_mth_e", "lip_e", "vrc.v_e", "ee", "e"),
        "o": ("fcl_mth_o", "lip_o", "vrc.v_oh", "oh", "o"),
        "blink": ("fcl_eye_close", "eye_close", "blink"),
        "blink_l": ("fcl_eye_close_l", "blink_l", "eye_close_l"),
        "blink_r": ("fcl_eye_close_r", "blink_r", "eye_close_r"),
        "joy": ("fcl_all_joy", "fcl_eye_joy", "happy", "joy", "smile"),
        "fun": ("fcl_all_fun", "fcl_eye_fun", "relaxed", "fun"),
        "angry": ("fcl_all_angry", "fcl_brw_angry", "angry"),
        "sorrow": ("fcl_all_sorrow", "sad", "sorrow"),
        "surprised": ("fcl_all_surprised", "surprised"),
    }
    for ch, pats in fallback_patterns.items():
        if ch in resolved:
            continue
        for m in face_meshes:
            kbs = m.data.shape_keys.key_blocks
            for pat in pats:
                hit = next((k for k in kbs.keys() if k.lower() == pat or k.lower().endswith("_" + pat) or pat in k.lower()), None)
                if hit:
                    resolved[ch] = [(m, hit, 1.0)]
                    break
            if ch in resolved:
                break
    return resolved


# ------------------------------------------------ Main Universal Timeline Baker
def bake_universal_digital_human_timeline(
    *,
    armature_name: str = "",
    body_mesh_name: str = "",
    timeline_json_path: str | Path,
) -> dict[str, Any]:
    """Bake audio-first unified timeline onto ANY Digital Human rig (`vrm`, `mpfb2`, `arkit_glb`, or `gnm`)."""
    tl = json.loads(Path(timeline_json_path).read_text(encoding="utf-8"))
    arm_obj = bpy.data.objects.get(armature_name) if armature_name else None
    if arm_obj is None or arm_obj.type != "ARMATURE":
        arm_obj = next((o for o in bpy.data.objects if o.type == "ARMATURE"), None)
    if arm_obj is None:
        raise RuntimeError(f"未在场景中找到数字人骨架 ({armature_name})")

    face_meshes = _find_avatar_face_meshes(arm_obj, preferred_name=body_mesh_name)
    body_obj = bpy.data.objects.get(body_mesh_name) if body_mesh_name else None
    if body_obj is None:
        body_obj = face_meshes[0] if face_meshes else next(
            (o for o in bpy.data.objects if o.type == "MESH" and (o.parent == arm_obj or any(m.type == "ARMATURE" and m.object == arm_obj for m in o.modifiers))),
            None,
        )

    rig_info = detect_rig_profile(arm_obj, body_obj)
    profile = str(rig_info["profile"])
    bone_map: dict[str, str] = dict(rig_info["bone_map"])
    vrm_expr_binds: dict[str, list[tuple[str, str, float]]] = dict(rig_info["vrm_expr_binds"])

    fps = int(tl.get("fps") or 24)
    total_frames = max(fps, int(tl.get("total_frames") or fps * 5))
    scene = bpy.context.scene
    scene.render.fps = fps
    scene.frame_start = 1
    scene.frame_end = total_frames

    # Clear prior animations cleanly
    if arm_obj.animation_data:
        arm_obj.animation_data_clear()
    for fm in face_meshes:
        if fm.data.shape_keys and fm.data.shape_keys.animation_data:
            fm.data.shape_keys.animation_data_clear()

    visemes_by_frame: dict[str, dict[str, float]] = tl.get("visemes_by_frame") or {}
    segments: list[dict[str, Any]] = tl.get("segments") or []
    gestures: list[dict[str, Any]] = tl.get("gestures") or []
    blinks: list[int] = [int(f) for f in (tl.get("blinks") or [])]

    seg_by_frame: dict[int, dict[str, Any]] = {}
    for seg in segments:
        for f in range(int(seg.get("start_frame") or 1), int(seg.get("end_frame") or total_frames) + 1):
            seg_by_frame[f] = seg

    blink_map: dict[int, float] = {}
    for bf in blinks:
        for offset, val in ((-2, 0.0), (-1, 0.45), (0, 1.0), (1, 0.92), (2, 0.38), (3, 0.0)):
            ff = bf + offset
            if 1 <= ff <= total_frames:
                blink_map[ff] = max(blink_map.get(ff, 0.0), val)

    # =========================================================================
    # LAYER 1 & 2: Facial Visemes + Mouth-Safe Expressions + Blinks
    # =========================================================================
    viseme_keys_baked = 0

    if profile == "gnm" and body_obj and body_obj.data.shape_keys:
        key_blocks = body_obj.data.shape_keys.key_blocks
        viseme_keys = [k for k in key_blocks.keys() if k.startswith("viseme_")]
        expr_keys = [k for k in key_blocks.keys() if k.startswith("expr_")]
        viseme_keys_baked = len(viseme_keys)
        prev_vals: dict[str, float] = {}
        for f in range(1, total_frames + 1):
            vmap = visemes_by_frame.get(str(f)) or {}
            speaking = not bool(vmap.get("viseme_sil")) and any(float(v) > 0.05 for k, v in vmap.items() if k != "viseme_sil")
            for vk in viseme_keys:
                val = float(vmap.get(vk) or 0.0)
                if f in (1, total_frames) or abs(val - prev_vals.get(vk, -1.0)) > 0.015:
                    key_blocks[vk].value = val
                    key_blocks[vk].keyframe_insert(data_path="value", frame=f)
                    prev_vals[vk] = val

            seg = seg_by_frame.get(f) or (segments[-1] if segments else {})
            expr_cfg = seg.get("expression") if isinstance(seg.get("expression"), dict) else {"smile": 0.4}
            mouth_damp = 0.45 if speaking else 1.0
            expr_target = {ek: 0.0 for ek in expr_keys}
            for ename, eweight in expr_cfg.items():
                w = max(0.0, min(1.0, float(eweight or 0.0)))
                ek = f"expr_{ename}" if not str(ename).startswith("expr_") else str(ename)
                if ek == "expr_brow_raise":
                    ek = "expr_brow_up"
                if ek in expr_target:
                    expr_target[ek] = round(w * (mouth_damp if ek in ("expr_smile", "expr_warm", "expr_excited") else 1.0), 3)
            b_val = blink_map.get(f, 0.0)
            if "expr_blink_l" in expr_target:
                expr_target["expr_blink_l"] = b_val
            if "expr_blink_r" in expr_target:
                expr_target["expr_blink_r"] = b_val
            for ek, val in expr_target.items():
                if f in (1, total_frames) or abs(val - prev_vals.get(ek, -1.0)) > 0.02:
                    key_blocks[ek].value = val
                    key_blocks[ek].keyframe_insert(data_path="value", frame=f)
                    prev_vals[ek] = val

    elif profile == "vrm":
        vrm_sk = _resolve_vrm_shapekey_map(arm_obj, face_meshes, vrm_expr_binds)
        viseme_keys_baked = sum(1 for k in ("a", "i", "u", "e", "o") if k in vrm_sk)
        # Collect unique `(mesh, sk_name)` targets so overlapping bindings sum/max cleanly without fighting
        prev_sk: dict[tuple[str, str], float] = {}
        for f in range(1, total_frames + 1):
            vmap = visemes_by_frame.get(str(f)) or {}
            speaking = not bool(vmap.get("viseme_sil")) and any(float(v) > 0.05 for k, v in vmap.items() if k != "viseme_sil")

            ch_weights: dict[str, float] = {ch: 0.0 for ch in vrm_sk}
            # Combine 15 Mandarin visemes into VRM 5 vowels (`a`, `i`, `u`, `e`, `o`)
            if not vmap.get("viseme_sil"):
                for m_vis, mv_w in vmap.items():
                    mw = float(mv_w or 0.0)
                    if mw < 0.02:
                        continue
                    for vow, scale in MANDARIN_TO_VRM_VOWELS.get(m_vis, {}).items():
                        if vow in ch_weights:
                            ch_weights[vow] = min(1.0, max(ch_weights[vow], mw * scale))

            # Mouth-safe semantic expressions (soften full-face joy/fun while talking so lips stay crisp!)
            seg = seg_by_frame.get(f) or (segments[-1] if segments else {})
            expr_cfg = seg.get("expression") if isinstance(seg.get("expression"), dict) else {"smile": 0.45}
            expr_damp = 0.28 if speaking else 0.65
            smile_w = max(float(expr_cfg.get("smile") or 0.0), float(expr_cfg.get("warm") or 0.0))
            if "joy" in ch_weights and smile_w > 0.01:
                ch_weights["joy"] = round(min(0.65, smile_w * expr_damp), 3)
            if "fun" in ch_weights and float(expr_cfg.get("excited") or 0.0) > 0.01:
                ch_weights["fun"] = round(min(0.55, float(expr_cfg["excited"]) * expr_damp), 3)
            if "surprised" in ch_weights and float(expr_cfg.get("curious") or 0.0) > 0.01:
                ch_weights["surprised"] = round(min(0.35, float(expr_cfg["curious"]) * 0.4), 3)
            if "angry" in ch_weights and float(expr_cfg.get("serious") or 0.0) > 0.01:
                ch_weights["angry"] = round(min(0.25, float(expr_cfg["serious"]) * 0.35), 3)

            # Natural blinks (prefer `blink` or `blink_l` + `blink_r`)
            b_val = blink_map.get(f, 0.0)
            if "blink" in ch_weights:
                ch_weights["blink"] = b_val
            else:
                if "blink_l" in ch_weights:
                    ch_weights["blink_l"] = b_val
                if "blink_r" in ch_weights:
                    ch_weights["blink_r"] = b_val

            # Resolve to concrete `(mesh, sk_name) -> value`
            per_sk: dict[tuple[str, str], tuple[Any, float]] = {}
            for ch, binds in vrm_sk.items():
                val = ch_weights.get(ch, 0.0)
                for mobj, sk_name, max_w in binds:
                    key = (mobj.name, sk_name)
                    cur = per_sk.get(key, (mobj, 0.0))[1]
                    per_sk[key] = (mobj, min(1.0, max(cur, val * max_w)))

            for (mname, sk_name), (mobj, val) in per_sk.items():
                if f in (1, total_frames) or abs(val - prev_sk.get((mname, sk_name), -1.0)) > 0.015:
                    kb = mobj.data.shape_keys.key_blocks[sk_name]
                    kb.value = val
                    kb.keyframe_insert(data_path="value", frame=f)
                    prev_sk[(mname, sk_name)] = val

    elif profile == "arkit_glb" and face_meshes:
        # Drive ARKit 52 blendshapes across all face meshes
        arkit_targets: dict[str, list[tuple[Any, str]]] = {}
        for m in face_meshes:
            for k in m.data.shape_keys.key_blocks.keys():
                arkit_targets.setdefault(k.lower(), []).append((m, k))
        viseme_keys_baked = sum(1 for k in ("jawopen", "mouthpucker", "mouthfunnel", "mouthclose") if k in arkit_targets)
        prev_ak: dict[tuple[str, str], float] = {}
        for f in range(1, total_frames + 1):
            vmap = visemes_by_frame.get(str(f)) or {}
            speaking = not bool(vmap.get("viseme_sil")) and any(float(v) > 0.05 for k, v in vmap.items() if k != "viseme_sil")
            ak_vals: dict[str, float] = {}
            if not vmap.get("viseme_sil"):
                for m_vis, mv_w in vmap.items():
                    mw = float(mv_w or 0.0)
                    if mw < 0.02:
                        continue
                    for ak_k, sc in MANDARIN_TO_ARKIT.get(m_vis, {}).items():
                        lk = ak_k.lower()
                        ak_vals[lk] = min(1.0, max(ak_vals.get(lk, 0.0), mw * sc))
            seg = seg_by_frame.get(f) or (segments[-1] if segments else {})
            expr_cfg = seg.get("expression") if isinstance(seg.get("expression"), dict) else {"smile": 0.45}
            smile_w = max(float(expr_cfg.get("smile") or 0.0), float(expr_cfg.get("warm") or 0.0)) * (0.45 if speaking else 0.85)
            ak_vals["mouthsmileleft"] = max(ak_vals.get("mouthsmileleft", 0.0), smile_w)
            ak_vals["mouthsmileright"] = max(ak_vals.get("mouthsmileright", 0.0), smile_w)
            b_val = blink_map.get(f, 0.0)
            ak_vals["eyeblinkleft"] = b_val
            ak_vals["eyeblinkright"] = b_val
            for lk, pairs in arkit_targets.items():
                if lk in ("basis",):
                    continue
                val = ak_vals.get(lk, 0.0)
                for mobj, orig_k in pairs:
                    if f in (1, total_frames) or abs(val - prev_ak.get((mobj.name, orig_k), -1.0)) > 0.015:
                        kb = mobj.data.shape_keys.key_blocks[orig_k]
                        kb.value = val
                        kb.keyframe_insert(data_path="value", frame=f)
                        prev_ak[(mobj.name, orig_k)] = val

    elif profile == "mpfb2":
        # MPFB2 `default` 163-bone rig: articulate jaw, lips, mouth corners, cheeks, eyelids, brows per frame!
        mpfb_face_bones = [
            b for b in (
                "jaw", "oris01", "oris02", "oris06", "oris05",
                "oris03.L", "oris03.R", "oris04.L", "oris04.R",
                "risorius02.L", "risorius02.R", "risorius03.L", "risorius03.R",
                "orbicularis03.L", "orbicularis03.R", "orbicularis04.L", "orbicularis04.R",
                "levator03.L", "levator03.R", "levator04.L", "levator04.R",
            )
            if b in arm_obj.pose.bones
        ]
        viseme_keys_baked = len(mpfb_face_bones)
        prev_fb: dict[str, tuple[float, float, float]] = {}
        for f in range(1, total_frames + 1):
            vmap = visemes_by_frame.get(str(f)) or {}
            speaking = not bool(vmap.get("viseme_sil")) and any(float(v) > 0.05 for k, v in vmap.items() if k != "viseme_sil")
            fb_rot: dict[str, tuple[float, float, float]] = {b: (0.0, 0.0, 0.0) for b in mpfb_face_bones}

            if not vmap.get("viseme_sil"):
                for m_vis, mv_w in vmap.items():
                    mw = float(mv_w or 0.0)
                    if mw < 0.02:
                        continue
                    for bname, rot in MANDARIN_TO_MPFB2_FACE.get(m_vis, {}).items():
                        if bname in fb_rot:
                            fb_rot[bname] = _add_deg(fb_rot[bname], rot, scale=mw)

            # Warm smile + brow expressions on MPFB2 face bones
            seg = seg_by_frame.get(f) or (segments[-1] if segments else {})
            expr_cfg = seg.get("expression") if isinstance(seg.get("expression"), dict) else {"smile": 0.45}
            smile_w = max(float(expr_cfg.get("smile") or 0.0), float(expr_cfg.get("warm") or 0.0)) * (0.45 if speaking else 0.9)
            if smile_w > 0.01:
                for b_l, b_r in (("oris03.L", "oris03.R"), ("risorius03.L", "risorius03.R")):
                    if b_l in fb_rot:
                        fb_rot[b_l] = _add_deg(fb_rot[b_l], (-8.0, 0.0, 12.0), scale=smile_w)
                    if b_r in fb_rot:
                        fb_rot[b_r] = _add_deg(fb_rot[b_r], (-8.0, 0.0, -12.0), scale=smile_w)

            # Natural eyelid blinks (`orbicularis03.L/R` upper eyelid down, `orbicularis04.L/R` slight lift)
            b_val = blink_map.get(f, 0.0)
            if b_val > 0.01:
                for b_up in ("orbicularis03.L", "orbicularis03.R"):
                    if b_up in fb_rot:
                        fb_rot[b_up] = _add_deg(fb_rot[b_up], (26.0, 0.0, 0.0), scale=b_val)

            for bname, rxyz in fb_rot.items():
                prev = prev_fb.get(bname)
                if f in (1, total_frames) or prev is None or max(abs(rxyz[i] - prev[i]) for i in range(3)) > 0.6:
                    _set_bone_char_euler(arm_obj, bname, rxyz, f)
                    prev_fb[bname] = rxyz

    # =========================================================================
    # LAYER 3: Upper-Body Breathing, Gaze, 20 Keyword-Anchored Gestures + Fingers
    # =========================================================================
    base_pose = compute_calibrated_presenter_base_pose(arm_obj, bone_map)
    pose_frames: set[int] = set(range(1, total_frames + 1, 4)) | {1, total_frames}
    for g in gestures:
        for fk in ("start_frame", "peak_frame", "end_frame"):
            ff = max(1, min(total_frames, int(g.get(fk) or 1)))
            pose_frames.update({ff, max(1, ff - 1), min(total_frames, ff + 1)})

    avatar_loc = arm_obj.location.copy()

    def _compute_target_yaw_deg(target_name: str) -> float:
        if not target_name or target_name == "camera":
            return 0.0
        if target_name == "left":
            return 15.0
        if target_name == "right":
            return -15.0
        tobj = bpy.data.objects.get(target_name)
        if tobj is None:
            return 16.0
        rel = tobj.location - avatar_loc
        ang = math.degrees(math.atan2(rel.x, max(0.3, -rel.y + 1.2)))
        return float(max(-26.0, min(26.0, ang)))

    for f in sorted(pose_frames):
        t_sec = (f - 1) / float(fps)
        pose: dict[str, tuple[float, float, float]] = dict(base_pose)

        # Gentle natural breathing & posture sway
        breath = math.sin(2.0 * math.pi * t_sec / 3.8)
        sway = math.sin(2.0 * math.pi * t_sec / 6.5)
        pose["spine_2"] = _add_deg(pose["spine_2"], (breath * 1.1, sway * 0.9, sway * 1.3))
        pose["spine_3"] = _add_deg(pose["spine_3"], (-breath * 1.3, sway * 0.7, 0.0))
        pose["head"] = _add_deg(pose["head"], (math.sin(2.0 * math.pi * t_sec / 2.7) * 1.5, sway * 1.1, 0.0))

        # Segment gaze direction
        seg = seg_by_frame.get(f) or (segments[-1] if segments else {})
        gaze_yaw = _compute_target_yaw_deg(str(seg.get("gaze") or "camera"))
        if abs(gaze_yaw) > 1.0:
            pose["neck"] = _add_deg(pose["neck"], (0.0, 0.0, gaze_yaw * 0.35))
            pose["head"] = _add_deg(pose["head"], (0.0, 0.0, gaze_yaw * 0.55))
            pose["left_eye"] = (0.0, 0.0, gaze_yaw * 0.35)
            pose["right_eye"] = (0.0, 0.0, gaze_yaw * 0.35)
        else:
            pose["left_eye"] = (0.0, 0.0, 0.0)
            pose["right_eye"] = (0.0, 0.0, 0.0)

        # Blend active keyword-anchored gestures with 0.35s smoothstep anticipation
        active_right_finger_style = "relaxed"
        active_left_finger_style = "relaxed"
        for g in gestures:
            sf = int(g.get("start_frame") or 1)
            pf = int(g.get("peak_frame") or sf + 6)
            ef = int(g.get("end_frame") or pf + 20)
            if not (sf <= f <= ef):
                continue
            u = (f - sf) / float(max(1, pf - sf)) if f <= pf else 1.0 - (f - pf) / float(max(1, ef - pf))
            w = max(0.0, min(1.0, u * u * (3.0 - 2.0 * u)))
            gtype = str(g.get("type") or "open_palms_explain")
            deltas_map = dict(GESTURE_DELTAS.get(gtype) or GESTURE_DELTAS["open_palms_explain"])

            target_name = str(g.get("target") or "")
            if target_name and gtype in ("point_right_hand", "point_left_hand", "turn_to"):
                tyaw = _compute_target_yaw_deg(target_name)
                deltas_map["spine_3"] = (0.0, 0.0, tyaw * 0.45)
                deltas_map["head"] = (-2.0, 0.0, tyaw * 0.55)
                if gtype == "point_right_hand" and tyaw > 0:
                    deltas_map["right_arm"] = (-42.0, 26.0, min(30.0, tyaw * 1.05))
                elif gtype == "point_left_hand" and tyaw < 0:
                    deltas_map["left_arm"] = (-42.0, -26.0, max(-30.0, tyaw * 1.05))

            if gtype in ("wave_right_hand", "wave_both_hands"):
                osc = math.sin(2.0 * math.pi * t_sec * 3.0) * 14.0
                if "right_hand" in deltas_map:
                    deltas_map["right_hand"] = _add_deg(deltas_map["right_hand"], (0.0, osc, 0.0))

            if w > 0.35:
                if gtype in ("point_right_hand", "count_one"):
                    active_right_finger_style = "point_one"
                elif gtype == "count_two":
                    active_right_finger_style = "count_two"
                elif gtype == "count_three":
                    active_right_finger_style = "count_three"
                elif gtype in ("wave_right_hand", "open_palms_explain", "welcome_spread"):
                    active_right_finger_style = "open"
                if gtype in ("point_left_hand",):
                    active_left_finger_style = "point_one"
                elif gtype in ("open_palms_explain", "welcome_spread", "palm_up_present"):
                    active_left_finger_style = "open"

            for canon_b, d_rot in deltas_map.items():
                pose[canon_b] = _add_deg(pose.get(canon_b, (0.0, 0.0, 0.0)), d_rot, scale=w)

        # Articulated finger poses (subtle natural curl so hands never look stiff/flat!)
        for side, style in (("r", active_right_finger_style), ("l", active_left_finger_style)):
            sign = -1.0 if side == "r" else 1.0
            for finger in ("index", "middle", "ring", "little"):
                if style == "open":
                    curl = 8.0
                elif style == "point_one":
                    curl = 5.0 if finger == "index" else 58.0
                elif style == "count_two":
                    curl = 5.0 if finger in ("index", "middle") else 58.0
                elif style == "count_three":
                    curl = 5.0 if finger in ("index", "middle", "ring") else 58.0
                else:
                    curl = 22.0
                for seg_i in (1, 2, 3):
                    fkey = f"{side}_{finger}_{seg_i}"
                    if fkey in bone_map:
                        pose[fkey] = (0.0, sign * curl * (0.9 if seg_i == 1 else 0.75), 0.0)

        for canon_b, rot_xyz in pose.items():
            actual_bone = bone_map.get(canon_b)
            if actual_bone:
                _set_bone_char_euler(arm_obj, actual_bone, rot_xyz, f, canon_role=canon_b)

    rk.set_interpolation_smooth(arm_obj, "BEZIER")

    # =========================================================================
    # LAYER 4: Studio Cinema Camera Choreography (Preserving Virtual Studio DoF!)
    # =========================================================================
    head_bone = arm_obj.data.bones.get(bone_map.get("head", ""))
    chest_bone = arm_obj.data.bones.get(bone_map.get("spine_3", "") or bone_map.get("spine_2", ""))
    head_z = float((arm_obj.matrix_world @ head_bone.head_local).z) if head_bone else (float(avatar_loc.z) + 1.48)
    chest_z = float((arm_obj.matrix_world @ chest_bone.head_local).z) if chest_bone else (head_z - 0.26)
    cx, cy = float(avatar_loc.x), float(avatar_loc.y)
    framing = str(tl.get("framing") or "half_body")
    base_target_z = head_z + 0.02 if framing == "close_up" else (chest_z + head_z) * 0.5 + 0.07
    base_dist = 1.25 if framing == "close_up" else 1.92

    # Prefer Virtual Production Studio camera (`DH_Cam_Main`) if present, else `MainCamera`
    cam_obj = bpy.data.objects.get("DH_Cam_Main") or bpy.data.objects.get("MainCamera")
    tgt_obj = bpy.data.objects.get("DH_Cam_Main_Target") or bpy.data.objects.get("MainCamera_Target")
    if cam_obj is None:
        cam_obj, tgt_obj = rk.setup_camera_rig(
            "DH_Cam_Main",
            location=(cx, cy - base_dist, base_target_z + 0.03),
            target=(cx, cy, base_target_z),
            lens_mm=52.0,
            dof_fstop=2.4,
            set_active=True,
        )
    else:
        scene.camera = cam_obj
        if tgt_obj is not None:
            tgt_obj.location = Vector((cx, cy, base_target_z))

    # Keep optical DoF focus locked onto the avatar's eyes
    focus_empty = bpy.data.objects.get("Studio_Focus_Eyes")
    if focus_empty is not None:
        focus_empty.location = Vector((cx, cy - 0.06, head_z + 0.06))
        cam_obj.data.dof.use_dof = True
        cam_obj.data.dof.focus_object = focus_empty

    if cam_obj.animation_data:
        cam_obj.animation_data_clear()

    cam_events = tl.get("cameras") or [{"style": "medium_shot", "start_frame": 1, "end_frame": total_frames}]
    for ce in cam_events:
        sf = max(1, int(ce.get("start_frame") or 1))
        ef = min(total_frames, max(sf + 1, int(ce.get("end_frame") or total_frames)))
        style = str(ce.get("style") or "medium_shot")
        # Keep slight horizontal offset if a studio monitor `display_01` is on one side
        screen_obj = bpy.data.objects.get("display_01")
        frame_cx = (cx + float(screen_obj.location.x) * 0.25) if (screen_obj and style != "close_up") else cx

        if style == "close_up":
            p0 = (cx, cy - 1.24, head_z + 0.02)
            p1 = (cx, cy - 1.18, head_z + 0.03)
        elif style == "slow_push_in":
            p0 = (frame_cx, cy - base_dist, base_target_z + 0.03)
            p1 = (cx, cy - (base_dist * 0.80), head_z + 0.01)
        elif style == "gentle_pan":
            p0 = (frame_cx - 0.20, cy - base_dist, base_target_z + 0.03)
            p1 = (frame_cx + 0.20, cy - base_dist, base_target_z + 0.03)
        elif style == "side_angle_cut":
            p0 = (frame_cx - 0.52, cy - (base_dist * 0.92), base_target_z + 0.04)
            p1 = (frame_cx - 0.40, cy - (base_dist * 0.88), base_target_z + 0.03)
        else:
            p0 = (frame_cx, cy - base_dist, base_target_z + 0.02)
            p1 = (frame_cx + 0.03, cy - (base_dist - 0.05), base_target_z + 0.02)

        cam_obj.location = Vector(p0)
        cam_obj.keyframe_insert(data_path="location", frame=sf)
        cam_obj.location = Vector(p1)
        cam_obj.keyframe_insert(data_path="location", frame=ef)

    rk.set_interpolation_smooth(cam_obj, "BEZIER")

    return {
        "rig_profile": profile,
        "armature": arm_obj.name,
        "body_mesh": body_obj.name if body_obj else "",
        "camera": cam_obj.name,
        "fps": fps,
        "frame_start": 1,
        "frame_end": total_frames,
        "bones_mapped": len(bone_map),
        "viseme_keys_baked": viseme_keys_baked,
        "gestures_baked": len(gestures),
        "blinks_baked": len(blinks),
        "audit_frames": tl.get("audit_frames") or [],
    }


def check_universal_framing(
    *,
    armature_name: str = "",
    camera_name: str = "",
    frame: int = 1,
) -> dict[str, Any]:
    """Verify avatar head/chest framing inside camera view across VRM, MPFB2, GLB, and GNM avatars."""
    scene = bpy.context.scene
    scene.frame_set(int(frame))
    arm_obj = bpy.data.objects.get(armature_name) if armature_name else next((o for o in bpy.data.objects if o.type == "ARMATURE"), None)
    cam_obj = bpy.data.objects.get(camera_name) if camera_name else scene.camera
    if arm_obj is None or cam_obj is None:
        return {"ok": False, "issues": ["场景中缺少数字人骨架或活动摄像机"]}

    rig_info = detect_rig_profile(arm_obj)
    bmap = rig_info["bone_map"]
    head_b = arm_obj.pose.bones.get(bmap.get("head", ""))
    chest_b = arm_obj.pose.bones.get(bmap.get("spine_3", "") or bmap.get("spine_2", ""))

    head_pt = (arm_obj.matrix_world @ head_b.head) if head_b else (arm_obj.location + Vector((0, 0, 1.48)))
    head_top = head_pt + Vector((0.0, 0.0, 0.18))
    chest_pt = (arm_obj.matrix_world @ chest_b.head) if chest_b else (head_pt - Vector((0, 0, 0.28)))

    ndc_head = world_to_camera_view(scene, cam_obj, head_pt)
    ndc_top = world_to_camera_view(scene, cam_obj, head_top)
    ndc_chest = world_to_camera_view(scene, cam_obj, chest_pt)

    issues: list[str] = []
    if not (0.12 <= ndc_head.x <= 0.88 and 0.18 <= ndc_head.y <= 0.92 and ndc_head.z > 0):
        issues.append(f"人物头部偏离构图安全区: ndc=({ndc_head.x:.2f}, {ndc_head.y:.2f})")
    if ndc_top.y > 0.98:
        issues.append(f"人物头顶切边/留白不足: top_y={ndc_top.y:.2f}")

    # Collect all mesh names owned by the avatar armature so hair/glasses/clothes are never flagged as occluders
    avatar_mesh_names = {
        o.name
        for o in bpy.data.objects
        if o.type == "MESH"
        and (o.parent == arm_obj or any(m.type == "ARMATURE" and m.object == arm_obj for m in o.modifiers))
    }

    face_front = head_pt + Vector((0.0, -0.09, 0.04))
    ray_dir = face_front - cam_obj.location
    dist = ray_dir.length
    occluder = ""
    if dist > 0.12:
        deps = bpy.context.evaluated_depsgraph_get()
        hit, _, _, _, hit_obj, _ = scene.ray_cast(deps, cam_obj.location, ray_dir.normalized(), distance=dist - 0.08)
        if hit and hit_obj is not None and hit_obj.name not in avatar_mesh_names:
            oname = hit_obj.name
            if not any(k in oname for k in ("Avatar", "Hair", "Glasses", "Face", "Body", "Human")):
                occluder = oname
                issues.append(f"前景物体 '{oname}' 遮挡了数字人面部")

    return {
        "ok": len(issues) == 0,
        "rig_profile": rig_info["profile"],
        "frame": frame,
        "camera": cam_obj.name,
        "head_ndc": [round(ndc_head.x, 3), round(ndc_head.y, 3)],
        "head_top_ndc_y": round(ndc_top.y, 3),
        "chest_ndc": [round(ndc_chest.x, 3), round(ndc_chest.y, 3)],
        "occluder": occluder,
        "issues": issues,
    }
