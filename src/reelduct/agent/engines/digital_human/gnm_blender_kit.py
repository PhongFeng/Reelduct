"""Reelduct Digital Human Blender 5.3 Production Kit (`import gnm_blender_kit as dhk`).

Runs INSIDE Blender 5.3's embedded Python 3.13 + NumPy 2.3.4 runtime.
Provides rock-solid deterministic helpers for:
- Building full-body 37,105-vert Google GNM Body v4 avatars with 64-joint Armature, LBS weights,
  7 realistic face/eye/teeth/skin materials, and 24 Mandarin viseme + expression + blink Shape Keys
- Saving & loading reusable `character.blend` avatars (preserving Codex-crafted hair, clothing, shaders)
- Rendering studio LED screen display boards (`display_01`)
- Baking unified audio-first timelines (15 visemes, mouth-safe expressions, natural blinks, gaze,
  breathing, 20 anatomical world-space gestures with keyword-anchor timing, and 5 camera moves)
- Framing & occlusion geometry verification prior to Metal GPU rendering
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
import numpy as np

# Ensure sibling modules (`gnm_loader` and `reelduct_bpy_kit`) are importable inside Blender Python
_DH_DIR = str(Path(__file__).resolve().parent)
_BO_DIR = str(Path(__file__).resolve().parent.parent / "blender_orchestration")
for _p in (_DH_DIR, _BO_DIR):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import gnm_loader  # noqa: E402
import reelduct_bpy_kit as rk  # noqa: E402


# ------------------------------------------------------------ Portrait Materials
def _build_default_avatar_materials(prefix: str = "DH") -> list[Any]:
    """Create 8 clean Principled BSDF materials for GNM Body face, lips, eyes, cornea, teeth, gums/tongue."""
    mats: list[Any] = []

    def _mk(
        suffix: str,
        *,
        color: tuple[float, float, float],
        roughness: float = 0.42,
        subsurface: float = 0.0,
        coat: float = 0.0,
        alpha: float = 1.0,
        transmission: float = 0.0,
        ior: float = 1.45,
    ) -> Any:
        name = f"{prefix}_{suffix}"
        mat = bpy.data.materials.get(name) or bpy.data.materials.new(name=name)
        mat.use_nodes = True
        nt = mat.node_tree
        nt.nodes.clear()
        out = nt.nodes.new("ShaderNodeOutputMaterial")
        out.location = (420, 0)
        bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
        bsdf.location = (120, 0)
        bsdf.inputs["Base Color"].default_value = (*color, 1.0)
        bsdf.inputs["Roughness"].default_value = float(roughness)
        if "IOR" in bsdf.inputs:
            bsdf.inputs["IOR"].default_value = float(ior)
        if subsurface > 0 and "Subsurface Weight" in bsdf.inputs:
            bsdf.inputs["Subsurface Weight"].default_value = float(subsurface)
            if "Subsurface Scale" in bsdf.inputs:
                bsdf.inputs["Subsurface Scale"].default_value = 0.008
        if coat > 0 and "Coat Weight" in bsdf.inputs:
            bsdf.inputs["Coat Weight"].default_value = float(coat)
        if transmission > 0 and "Transmission Weight" in bsdf.inputs:
            bsdf.inputs["Transmission Weight"].default_value = float(transmission)
        if alpha < 0.99 and "Alpha" in bsdf.inputs:
            bsdf.inputs["Alpha"].default_value = float(alpha)
            if hasattr(mat, "surface_render_method"):
                try:
                    mat.surface_render_method = "BLENDED"
                except Exception:
                    pass
        nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
        return mat

    # 0: Natural warm portrait skin (SSS)
    mats.append(_mk("Skin", color=(0.76, 0.56, 0.45), roughness=0.44, subsurface=0.22, coat=0.06))
    # 1: Soft natural rose lips
    mats.append(_mk("Lips", color=(0.64, 0.34, 0.31), roughness=0.34, subsurface=0.18, coat=0.18))
    # 2: Sclera
    mats.append(_mk("Sclera", color=(0.90, 0.89, 0.87), roughness=0.14, subsurface=0.10, coat=0.35))
    # 3: Iris (warm dark brown)
    mats.append(_mk("Iris", color=(0.14, 0.08, 0.04), roughness=0.10, coat=0.55))
    # 4: Pupil
    mats.append(_mk("Pupil", color=(0.015, 0.015, 0.018), roughness=0.04, coat=0.4))
    # 5: Translucent glossy cornea (must NOT block iris/pupil in EEVEE!)
    mats.append(_mk("Cornea", color=(1.0, 1.0, 1.0), roughness=0.02, coat=0.8, alpha=0.04, transmission=0.95, ior=1.38))
    # 6: Ivory teeth
    mats.append(_mk("Teeth", color=(0.88, 0.85, 0.78), roughness=0.18, subsurface=0.08, coat=0.35))
    # 7: Gums & tongue
    mats.append(_mk("GumsTongue", color=(0.58, 0.25, 0.26), roughness=0.32, subsurface=0.15, coat=0.28))
    return mats


# -------------------------------------------------------- GNM Body -> Blender
def build_gnm_avatar_in_blender(
    *,
    gnm_cache_dir: str | Path,
    avatar_id: str = "presenter_001",
    identity_npz_path: str | Path | None = None,
    gender: str = "female",
    height_bias: float = 0.0,
    build_bias: float = 0.0,
    seed: int = 42,
    collection_name: str = "",
) -> dict[str, Any]:
    """Build a complete, rigged, Mandarin-viseme-ready Google GNM Body v4 avatar directly in Blender 5.3."""
    cache_root = Path(gnm_cache_dir).expanduser().resolve()
    v4_dir = cache_root / "v4_0"
    body_path = v4_dir / "gnm_body.npz"
    head_path = v4_dir / "gnm_head.npz"
    oxr_path = v4_dir / "gnm_openxr_head.npz"
    for p in (body_path, head_path, oxr_path):
        if not p.is_file():
            raise FileNotFoundError(f"缺少 GNM v4 权重文件: {p}")

    body_data = np.load(body_path, allow_pickle=True)
    head_data = np.load(head_path, allow_pickle=True)
    oxr_data = np.load(oxr_path, allow_pickle=True)

    id_path = Path(identity_npz_path) if identity_npz_path else None
    if id_path and id_path.is_file():
        id_arc = np.load(id_path, allow_pickle=True)
        identity_vec = np.asarray(id_arc["identity"], dtype=np.float32)
    else:
        identity_vec = gnm_loader.sample_gnm_body_identity(
            body_data,
            gender=gender,
            height_bias=height_bias,
            build_bias=build_bias,
            seed=seed,
        )
        if id_path:
            id_path.parent.mkdir(parents=True, exist_ok=True)
            np.savez(id_path, identity=identity_vec, gender=gender, seed=int(seed))

    verts_bl, joints_bl = gnm_loader.evaluate_gnm_body_rest_pose(body_data, identity_vec)
    quads = np.asarray(body_data["quads"], dtype=np.int32)
    joint_names = [str(x) for x in body_data["joint_names"]]
    parent_indices = [int(x) for x in body_data["joint_parent_indices"]]
    skin_weights = np.asarray(body_data["skinning_weights"], dtype=np.float32)  # (J, V)
    vg_names = [str(x) for x in body_data["vertex_group_names"]]
    vgroups = np.asarray(body_data["vertex_groups"], dtype=np.float32)

    col_name = collection_name.strip() or f"Avatar_{avatar_id}"
    rk.ensure_collection(col_name)

    # 1. Build Quad Mesh
    mesh_name = f"GNM_Body_{avatar_id}"
    mesh_data = bpy.data.meshes.new(name=f"{mesh_name}_Mesh")
    mesh_data.from_pydata(verts_bl.tolist(), [], quads.tolist())
    mesh_data.update()

    # Smooth shading on all polygons
    mesh_data.polygons.foreach_set("use_smooth", [True] * len(mesh_data.polygons))

    # UV Map from quad_uvs
    if "quad_uvs" in body_data:
        quad_uvs = np.asarray(body_data["quad_uvs"], dtype=np.float32)
        if quad_uvs.shape[0] == len(mesh_data.polygons):
            uv_layer = mesh_data.uv_layers.new(name="UVMap")
            flat_uv = quad_uvs.reshape(-1, 2)
            if len(flat_uv) == len(uv_layer.data):
                uv_layer.data.foreach_set("uv", flat_uv.reshape(-1))

    body_obj = bpy.data.objects.new(name=mesh_name, object_data=mesh_data)
    rk.link_to_collection(body_obj, col_name)

    # 2. Assign 8 realistic portrait materials per GNM semantic vertex group
    mats = _build_default_avatar_materials(prefix=f"DH_{avatar_id}")
    for m in mats:
        mesh_data.materials.append(m)

    def _vg_mask(name: str) -> np.ndarray:
        if name in vg_names:
            return vgroups[vg_names.index(name)] > 0.5
        return np.zeros(len(verts_bl), dtype=bool)

    m_cornea = _vg_mask("eye_exteriors")
    m_pupil = _vg_mask("pupils")
    m_iris = _vg_mask("irises")
    m_sclera = _vg_mask("scleras")
    m_teeth = _vg_mask("teeth")
    m_gums = _vg_mask("gums") | _vg_mask("tongue")
    m_lips = _vg_mask("upper_lip") | _vg_mask("lower_lip")

    # Classify each vertex into priority slot 0..7, then assign polygon by max/priority of its 4 vertices
    v_slot = np.zeros(len(verts_bl), dtype=np.int32)
    v_slot[m_lips] = 1
    v_slot[m_sclera] = 2
    v_slot[m_iris] = 3
    v_slot[m_pupil] = 4
    v_slot[m_cornea] = 5
    v_slot[m_teeth] = 6
    v_slot[m_gums] = 7
    poly_slots = v_slot[quads].max(axis=1)
    mesh_data.polygons.foreach_set("material_index", poly_slots.tolist())

    # 3. Build 64-joint Blender Armature with exact joint hierarchy & Dual-Quaternion LBS skinning
    arm_name = f"GNM_Armature_{avatar_id}"
    arm_data = bpy.data.armatures.new(name=f"{arm_name}_Data")
    arm_data.display_type = "STICK"
    arm_obj = bpy.data.objects.new(name=arm_name, object_data=arm_data)
    rk.link_to_collection(arm_obj, col_name)

    bpy.context.view_layer.objects.active = arm_obj
    arm_obj.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    edit_bones = arm_data.edit_bones

    # Precompute children lists to orient bone tails naturally toward primary child
    children_map: dict[int, list[int]] = {i: [] for i in range(len(joint_names))}
    for idx, p_idx in enumerate(parent_indices):
        if 0 <= p_idx < len(joint_names) and p_idx != idx:
            children_map[p_idx].append(idx)

    created_bones: list[Any] = []
    for idx, jname in enumerate(joint_names):
        eb = edit_bones.new(jname)
        head_pt = Vector(joints_bl[idx].tolist())
        eb.head = head_pt
        kids = children_map.get(idx) or []
        if jname == "head":
            tail_pt = head_pt + Vector((0.0, 0.0, 0.16))
        elif jname in ("left_eye", "right_eye"):
            tail_pt = head_pt + Vector((0.0, -0.05, 0.0))
        elif kids:
            # Prefer spine/arm/leg continuation child over side branches
            chosen = kids[0]
            for c_idx in kids:
                cn = joint_names[c_idx]
                if jname == "hips" and cn == "spine_1":
                    chosen = c_idx
                    break
                if jname == "spine_3" and cn == "neck":
                    chosen = c_idx
                    break
                if "hand" in jname and "middle_1" in cn:
                    chosen = c_idx
                    break
            tail_pt = Vector(joints_bl[chosen].tolist())
        else:
            p_idx = parent_indices[idx]
            if 0 <= p_idx < len(joint_names) and p_idx != idx:
                d = head_pt - Vector(joints_bl[p_idx].tolist())
                tail_pt = head_pt + (d.normalized() * 0.04 if d.length > 1e-4 else Vector((0.0, 0.0, 0.04)))
            else:
                tail_pt = head_pt + Vector((0.0, 0.0, 0.08))
        if (tail_pt - head_pt).length < 1e-4:
            tail_pt = head_pt + Vector((0.0, 0.0, 0.05))
        eb.tail = tail_pt
        created_bones.append(eb)

    for idx, p_idx in enumerate(parent_indices):
        if 0 <= p_idx < len(joint_names) and p_idx != idx:
            created_bones[idx].parent = created_bones[p_idx]
            created_bones[idx].use_connect = False

    bpy.ops.object.mode_set(mode="POSE")
    for pb in arm_obj.pose.bones:
        pb.rotation_mode = "XYZ"
    bpy.ops.object.mode_set(mode="OBJECT")

    # Populate exact skinning weights as Blender Vertex Groups
    for j_idx, jname in enumerate(joint_names):
        vg = body_obj.vertex_groups.new(name=jname)
        w_row = skin_weights[j_idx]
        nz = np.where(w_row > 1e-4)[0]
        for v_idx in nz:
            vg.add([int(v_idx)], float(w_row[v_idx]), "REPLACE")

    # Also keep handy anatomical vertex groups (`head`, `skin`, `upper_lip`, `lower_lip`) for Codex styling
    for keep_g in ("head", "forehead_region", "left_brow_region", "right_brow_region", "left_hand", "right_hand"):
        if keep_g in vg_names and body_obj.vertex_groups.get(f"gnm_{keep_g}") is None:
            vg = body_obj.vertex_groups.new(name=f"gnm_{keep_g}")
            nz = np.where(vgroups[vg_names.index(keep_g)] > 0.5)[0]
            if len(nz) > 0:
                vg.add([int(v) for v in nz], 1.0, "REPLACE")

    body_obj.parent = arm_obj
    arm_mod = body_obj.modifiers.new(name="GNM_Armature_Deform", type="ARMATURE")
    arm_mod.object = arm_obj
    arm_mod.use_vertex_groups = True
    arm_mod.use_deform_preserve_volume = True

    # 4. Bake 15 Mandarin Viseme + 8 Expression + 2 Blink native Blender Shape Keys
    deltas = gnm_loader.compute_mandarin_viseme_and_expression_deltas(
        body_data, head_data, oxr_data, cache_dir=v4_dir
    )
    body_obj.shape_key_add(name="Basis", from_mix=False)
    created_keys: list[str] = []
    for kname, disp in deltas.items():
        if kname == "viseme_sil":
            continue
        sk = body_obj.shape_key_add(name=kname, from_mix=False)
        sk.slider_min = 0.0
        sk.slider_max = 1.25
        sk.value = 0.0
        coords = (verts_bl + disp).astype(np.float32).reshape(-1)
        sk.data.foreach_set("co", coords)
        created_keys.append(kname)

    # Helpful landmarks for Codex CLI hair/clothing/camera positioning
    def _jpt(name: str) -> list[float]:
        if name in joint_names:
            return [round(float(x), 4) for x in joints_bl[joint_names.index(name)]]
        return [0.0, 0.0, 1.5]

    return {
        "avatar_id": avatar_id,
        "collection": col_name,
        "armature_name": arm_obj.name,
        "body_mesh_name": body_obj.name,
        "vertices": len(verts_bl),
        "polygons": len(quads),
        "joints": len(joint_names),
        "shape_keys": created_keys,
        "height_m": round(float(verts_bl[:, 2].max()), 3),
        "landmarks": {
            "hips": _jpt("hips"),
            "chest": _jpt("spine_3"),
            "neck": _jpt("neck"),
            "head": _jpt("head"),
            "left_eye": _jpt("left_eye"),
            "right_eye": _jpt("right_eye"),
            "left_shoulder": _jpt("left_arm"),
            "right_shoulder": _jpt("right_arm"),
            "head_top_z": round(float(verts_bl[:, 2].max()), 4),
        },
    }


def save_avatar_blend(avatar_collection_name: str, dest_blend_path: str | Path) -> dict[str, Any]:
    """Save the avatar collection (GNM body + armature + hair + clothing) into a reusable `character.blend`."""
    dest = Path(dest_blend_path).expanduser().resolve()
    dest.parent.mkdir(parents=True, exist_ok=True)
    col = bpy.data.collections.get(avatar_collection_name)
    if col is None:
        raise ValueError(f"Avatar collection not found: {avatar_collection_name}")
    # Pack any external images so the avatar .blend is 100% self-contained
    try:
        bpy.ops.file.pack_all()
    except Exception:
        pass
    bpy.data.libraries.write(str(dest), {col}, fake_user=True)
    return {
        "blend_path": str(dest),
        "collection": col.name,
        "objects": [o.name for o in col.all_objects],
        "size_bytes": dest.stat().st_size,
    }


def load_avatar_blend(
    blend_path: str | Path,
    *,
    location: tuple[float, float, float] = (0.0, 0.0, 0.0),
    rotation_z_deg: float = 0.0,
) -> dict[str, Any]:
    """Append a reusable `character.blend` avatar collection cleanly into the active Blender scene."""
    src = Path(blend_path).expanduser().resolve()
    if not src.is_file():
        raise FileNotFoundError(f"Avatar blend not found: {src}")

    before_objs = set(bpy.data.objects.keys())
    with bpy.data.libraries.load(str(src), link=False) as (data_from, data_to):
        avatar_cols = [c for c in data_from.collections if c.startswith("Avatar_")] or list(data_from.collections)
        data_to.collections = avatar_cols[:1]

    loaded_col = None
    for col in data_to.collections:
        if col is not None:
            if col.name not in bpy.context.scene.collection.children:
                bpy.context.scene.collection.children.link(col)
            loaded_col = col

    new_objs = [bpy.data.objects[n] for n in bpy.data.objects.keys() if n not in before_objs]
    arm_obj = next((o for o in new_objs if o.type == "ARMATURE"), None)
    body_obj = next((o for o in new_objs if o.type == "MESH" and o.data and o.data.shape_keys), None)
    if body_obj is None:
        body_obj = next((o for o in new_objs if o.type == "MESH" and "GNM_Body" in o.name), None)
    if body_obj is None:
        body_obj = next((o for o in new_objs if o.type == "MESH"), None)

    loc_vec = Vector(location)
    rot_rad = math.radians(rotation_z_deg)
    root_objs = [o for o in new_objs if o.parent is None]
    if loc_vec.length > 1e-6 or abs(rot_rad) > 1e-6:
        for ro in root_objs:
            ro.location = ro.location + loc_vec
            ro.rotation_euler = Euler((ro.rotation_euler.x, ro.rotation_euler.y, ro.rotation_euler.z + rot_rad), "XYZ")

    return {
        "collection": loaded_col.name if loaded_col else "",
        "armature_name": arm_obj.name if arm_obj else "",
        "body_mesh_name": body_obj.name if body_obj else "",
        "avatar_type": str(arm_obj.get("reelduct_avatar_type") or "gnm_legacy") if arm_obj else "gnm_legacy",
        "rig_profile": str(arm_obj.get("reelduct_rig_profile") or "gnm") if arm_obj else "gnm",
        "objects": [o.name for o in new_objs],
    }


# ----------------------------------------------------------- Studio LED Screen
def create_studio_led_screen(
    *,
    name: str = "display_01",
    image_path: str | Path,
    location: tuple[float, float, float] = (0.38, 0.52, 1.38),
    rotation_z_deg: float = -12.0,
    width: float = 0.88,
    height: float = 0.495,
    emission_strength: float = 1.05,
    collection: str = "StudioScene",
) -> dict[str, Any]:
    """Create or update a framed 16:9 studio LED screen (`display_01`) displaying a crisp packed 1080p graphic."""
    img_p = Path(image_path).expanduser().resolve()
    if not img_p.is_file():
        raise FileNotFoundError(f"Screen graphic image not found: {img_p}")

    obj = bpy.data.objects.get(name)
    if obj is None:
        bpy.ops.mesh.primitive_plane_add(size=1.0, location=location)
        obj = bpy.context.active_object
        obj.name = name
        obj.scale = (width, height, 1.0)
        obj.rotation_euler = Euler((math.radians(90.0), 0.0, math.radians(rotation_z_deg)), "XYZ")
        rk.link_to_collection(obj, collection)

        # Add thin dark metallic bezel frame behind the screen
        bezel_name = f"{name}_Frame"
        if bpy.data.objects.get(bezel_name) is None:
            bpy.ops.mesh.primitive_cube_add(size=1.0, location=location)
            bez = bpy.context.active_object
            bez.name = bezel_name
            bez.scale = (width + 0.06, 0.03, height + 0.06)
            bez.rotation_euler = Euler((0.0, 0.0, math.radians(rotation_z_deg)), "XYZ")
            # Offset bezel slightly behind screen along local +Y
            back_vec = Euler((0.0, 0.0, math.radians(rotation_z_deg)), "XYZ").to_matrix() @ Vector((0.0, 0.024, 0.0))
            bez.location = Vector(location) + back_vec
            rk.shade_smooth_with_bevel(bez, bevel_width=0.010, segments=2)
            rk.assign_material(bez, rk.make_pbr_material("StudioScreenBezel", base_color=(0.06, 0.07, 0.09), metallic=0.8, roughness=0.25))
            rk.link_to_collection(bez, collection)

    mat = bpy.data.materials.get(f"{name}_Mat") or bpy.data.materials.new(name=f"{name}_Mat")
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.inputs["Roughness"].default_value = 0.22
    tex = nt.nodes.new("ShaderNodeTexImage")
    img = bpy.data.images.load(str(img_p), check_existing=False)
    try:
        img.pack()
    except Exception:
        pass
    tex.image = img
    tex.interpolation = "Cubic"
    tex.extension = "EXTEND"
    nt.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
    if "Emission Color" in bsdf.inputs:
        nt.links.new(tex.outputs["Color"], bsdf.inputs["Emission Color"])
    if "Emission Strength" in bsdf.inputs:
        bsdf.inputs["Emission Strength"].default_value = float(emission_strength)
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    rk.assign_material(obj, mat)
    return {"screen_name": obj.name, "image_path": str(img_p), "location": [round(v, 3) for v in obj.location], "packed": True}


# ------------------------------------------- Anatomical World-Space Bone Helper
def _set_bone_char_euler(
    arm_obj: Any,
    bone_name: str,
    rot_deg_xyz: tuple[float, float, float],
    frame: int,
) -> None:
    """Apply an intuitive character-space Euler delta `(pitch_x, roll_y, yaw_z)` cleanly into bone local space.

    Character space (Blender Z-up, facing -Y):
      +X = character's LEFT (pitch_x > 0 tilts forward/down; pitch_x < 0 lifts forward/up)
      -Y = FORWARD toward camera (roll_y > 0 rolls right-down / abducts left arm)
      +Z = UP (yaw_z > 0 turns left; yaw_z < 0 turns right)
    """
    pb = arm_obj.pose.bones.get(bone_name)
    if pb is None:
        return
    pb.rotation_mode = "XYZ"
    rest_rot = pb.bone.matrix_local.to_3x3()
    r_char = Euler(tuple(math.radians(a) for a in rot_deg_xyz), "XYZ").to_matrix()
    r_local = rest_rot.inverted() @ r_char @ rest_rot
    pb.rotation_euler = r_local.to_euler("XYZ")
    pb.keyframe_insert(data_path="rotation_euler", frame=int(frame))


# Relaxed presenter half-body base pose (lowers A-pose arms ~45deg -> natural presenter stance!)
# Character right arm is on -X side, left arm is on +X side.
PRESENTER_BASE_POSE: dict[str, tuple[float, float, float]] = {
    "right_shoulder": (0.0, -4.0, 0.0),
    "right_arm": (8.0, -34.0, 12.0),
    "right_elbow": (-26.0, 0.0, 14.0),
    "right_hand": (0.0, 0.0, 6.0),
    "left_shoulder": (0.0, 4.0, 0.0),
    "left_arm": (8.0, 34.0, -12.0),
    "left_elbow": (-26.0, 0.0, -14.0),
    "left_hand": (0.0, 0.0, -6.0),
    "spine_1": (0.0, 0.0, 0.0),
    "spine_2": (0.0, 0.0, 0.0),
    "spine_3": (0.0, 0.0, 0.0),
    "neck": (0.0, 0.0, 0.0),
    "head": (0.0, 0.0, 0.0),
}

# 20 upper-body & hand gestures expressed as additive character-space Euler deltas over PRESENTER_BASE_POSE
GESTURE_DELTAS: dict[str, dict[str, tuple[float, float, float]]] = {
    "wave_right_hand": {
        "right_shoulder": (-6.0, 8.0, 0.0),
        "right_arm": (-42.0, 38.0, 18.0),
        "right_elbow": (-62.0, 10.0, 12.0),
        "right_hand": (-8.0, 14.0, 18.0),
        "head": (-2.0, -4.0, 4.0),
    },
    "wave_both_hands": {
        "right_arm": (-38.0, 34.0, 14.0),
        "right_elbow": (-58.0, 8.0, 10.0),
        "left_arm": (-38.0, -34.0, -14.0),
        "left_elbow": (-58.0, -8.0, -10.0),
        "head": (-3.0, 0.0, 0.0),
    },
    "open_palms_explain": {
        "right_arm": (-26.0, 14.0, 14.0),
        "right_elbow": (-46.0, 6.0, 18.0),
        "right_hand": (-12.0, 18.0, 10.0),
        "left_arm": (-24.0, -14.0, -14.0),
        "left_elbow": (-44.0, -6.0, -18.0),
        "left_hand": (-12.0, -18.0, -10.0),
    },
    "point_right_hand": {
        "right_shoulder": (-5.0, 8.0, -6.0),
        "right_arm": (-44.0, 40.0, -16.0),
        "right_elbow": (-20.0, 0.0, -6.0),
        "right_hand": (-6.0, 0.0, 0.0),
        "spine_3": (0.0, 0.0, -8.0),
        "head": (0.0, 0.0, -10.0),
    },
    "point_left_hand": {
        "left_shoulder": (-5.0, -8.0, 6.0),
        "left_arm": (-44.0, -40.0, 16.0),
        "left_elbow": (-20.0, 0.0, 6.0),
        "left_hand": (-6.0, 0.0, 0.0),
        "spine_3": (0.0, 0.0, 8.0),
        "head": (0.0, 0.0, 10.0),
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
        "right_arm": (-48.0, 12.0, 26.0),
        "right_elbow": (-78.0, 6.0, 20.0),
        "head": (5.0, 6.0, -4.0),
    },
    "count_one": {
        "right_arm": (-36.0, 18.0, 16.0),
        "right_elbow": (-56.0, 4.0, 12.0),
        "right_hand": (-10.0, 0.0, 8.0),
        "head": (-2.0, 3.0, 0.0),
    },
    "count_two": {
        "right_arm": (-38.0, 22.0, 14.0),
        "right_elbow": (-58.0, 6.0, 10.0),
        "left_arm": (-14.0, -6.0, -6.0),
        "head": (-2.0, -3.0, 2.0),
    },
    "count_three": {
        "right_arm": (-40.0, 24.0, 12.0),
        "right_elbow": (-56.0, 8.0, 8.0),
        "left_arm": (-20.0, -10.0, -10.0),
        "left_elbow": (-36.0, -4.0, -10.0),
    },
    "both_hands_emphasize": {
        "right_arm": (-34.0, 16.0, 16.0),
        "right_elbow": (-54.0, 0.0, 14.0),
        "left_arm": (-34.0, -16.0, -16.0),
        "left_elbow": (-54.0, 0.0, -14.0),
        "spine_3": (4.0, 0.0, 0.0),
    },
    "hands_together_rest": {
        "right_arm": (-18.0, 4.0, 22.0),
        "right_elbow": (-48.0, 0.0, 24.0),
        "left_arm": (-18.0, -4.0, -22.0),
        "left_elbow": (-48.0, 0.0, -24.0),
    },
    "welcome_spread": {
        "right_arm": (-24.0, 28.0, -8.0),
        "right_elbow": (-36.0, 8.0, 8.0),
        "left_arm": (-24.0, -28.0, 8.0),
        "left_elbow": (-36.0, -8.0, -8.0),
        "spine_3": (-3.0, 0.0, 0.0),
    },
    "heart_gesture": {
        "right_arm": (-32.0, 8.0, 28.0),
        "right_elbow": (-68.0, 0.0, 22.0),
        "head": (3.0, -4.0, 0.0),
    },
    "shrug_gentle": {
        "right_shoulder": (0.0, 10.0, 0.0),
        "left_shoulder": (0.0, -10.0, 0.0),
        "right_arm": (-18.0, 20.0, 6.0),
        "left_arm": (-18.0, -20.0, -6.0),
        "right_elbow": (-42.0, 0.0, 12.0),
        "left_elbow": (-42.0, 0.0, -12.0),
        "head": (2.0, 7.0, 0.0),
    },
    "lean_forward_engage": {
        "spine_2": (4.0, 0.0, 0.0),
        "spine_3": (5.0, 0.0, 0.0),
        "neck": (-4.0, 0.0, 0.0),
        "right_arm": (-22.0, 12.0, 14.0),
        "right_elbow": (-42.0, 0.0, 14.0),
    },
    "tilt_head_curious": {
        "neck": (0.0, 5.0, 4.0),
        "head": (-2.0, 9.0, 6.0),
    },
    "palm_up_present": {
        "left_arm": (-28.0, -24.0, -8.0),
        "left_elbow": (-44.0, -8.0, -10.0),
        "left_hand": (-14.0, -18.0, 0.0),
        "spine_3": (0.0, 0.0, 6.0),
    },
}


def _add_deg(a: tuple[float, float, float], b: tuple[float, float, float], scale: float = 1.0) -> tuple[float, float, float]:
    return (a[0] + b[0] * scale, a[1] + b[1] * scale, a[2] + b[2] * scale)


# ------------------------------------------------------- Unified Timeline Bake
def bake_digital_human_timeline(
    *,
    armature_name: str,
    body_mesh_name: str,
    timeline_json_path: str | Path,
) -> dict[str, Any]:
    """Deterministically bake the audio-first unified timeline into Blender 5.3 Shape Keys, Bones & Camera."""
    tl = json.loads(Path(timeline_json_path).read_text(encoding="utf-8"))
    arm_obj = bpy.data.objects.get(armature_name)
    body_obj = bpy.data.objects.get(body_mesh_name)
    if arm_obj is None or arm_obj.type != "ARMATURE":
        arm_obj = next((o for o in bpy.data.objects if o.type == "ARMATURE"), None)
    if body_obj is None or body_obj.type != "MESH":
        body_obj = next((o for o in bpy.data.objects if o.type == "MESH" and o.data and o.data.shape_keys), None)
    if arm_obj is None or body_obj is None:
        raise RuntimeError(f"未在场景中找到数字人骨架 ({armature_name}) 或网格 ({body_mesh_name})")

    fps = int(tl.get("fps") or 30)
    total_frames = max(fps, int(tl.get("total_frames") or fps * 5))
    scene = bpy.context.scene
    scene.render.fps = fps
    scene.frame_start = 1
    scene.frame_end = total_frames

    # Clear existing animation data on armature & shape keys cleanly before baking
    if arm_obj.animation_data:
        arm_obj.animation_data_clear()
    sk_block = body_obj.data.shape_keys
    if sk_block and sk_block.animation_data:
        sk_block.animation_data_clear()

    visemes_by_frame: dict[str, dict[str, float]] = tl.get("visemes_by_frame") or {}
    segments: list[dict[str, Any]] = tl.get("segments") or []
    gestures: list[dict[str, Any]] = tl.get("gestures") or []
    blinks: list[int] = [int(f) for f in (tl.get("blinks") or [])]

    # Pre-index active segment per frame
    seg_by_frame: dict[int, dict[str, Any]] = {}
    for seg in segments:
        for f in range(int(seg.get("start_frame") or 1), int(seg.get("end_frame") or total_frames) + 1):
            seg_by_frame[f] = seg

    # Layer 1 & Layer 2: Shape Keys (15 Visemes + Mouth-Safe Expressions + Natural Blinks)
    key_blocks = sk_block.key_blocks if sk_block else {}
    viseme_keys = [k for k in key_blocks.keys() if k.startswith("viseme_")]
    expr_keys = [k for k in key_blocks.keys() if k.startswith("expr_")]

    blink_map: dict[int, float] = {}
    for bf in blinks:
        for offset, val in ((-2, 0.0), (-1, 0.45), (0, 1.0), (1, 0.92), (2, 0.38), (3, 0.0)):
            ff = bf + offset
            if 1 <= ff <= total_frames:
                blink_map[ff] = max(blink_map.get(ff, 0.0), val)

    prev_vals: dict[str, float] = {}
    for f in range(1, total_frames + 1):
        vmap = visemes_by_frame.get(str(f)) or {}
        speaking = not bool(vmap.get("viseme_sil")) and any(float(val) > 0.05 for k, val in vmap.items() if k != "viseme_sil")

        for vk in viseme_keys:
            val = float(vmap.get(vk) or 0.0)
            if f in (1, total_frames) or abs(val - prev_vals.get(vk, -1.0)) > 0.015:
                key_blocks[vk].value = val
                key_blocks[vk].keyframe_insert(data_path="value", frame=f)
                prev_vals[vk] = val

        seg = seg_by_frame.get(f) or (segments[-1] if segments else {})
        expr_cfg = seg.get("expression") if isinstance(seg.get("expression"), dict) else {"smile": 0.4}
        mouth_damp = 0.45 if speaking else 1.0

        expr_target: dict[str, float] = {ek: 0.0 for ek in expr_keys}
        for ename, eweight in expr_cfg.items():
            w = max(0.0, min(1.0, float(eweight or 0.0)))
            ek = f"expr_{ename}" if not str(ename).startswith("expr_") else str(ename)
            if ek == "expr_brow_raise":
                ek = "expr_brow_up"
            if ek in expr_target:
                if ek in ("expr_smile", "expr_warm", "expr_excited"):
                    expr_target[ek] = round(w * mouth_damp, 3)
                else:
                    expr_target[ek] = round(w, 3)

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

    # Layer 3: Upper-Body Breathing, Gaze, and 20 Keyword-Anchored Gestures (sampled every 3 frames + peaks)
    # Build keyframe set: every 4 frames + gesture start/peak/end + segment boundaries
    pose_frames: set[int] = set(range(1, total_frames + 1, 4)) | {1, total_frames}
    for g in gestures:
        for fk in ("start_frame", "peak_frame", "end_frame"):
            ff = max(1, min(total_frames, int(g.get(fk) or 1)))
            pose_frames.add(ff)
            if ff > 1:
                pose_frames.add(ff - 1)
            if ff < total_frames:
                pose_frames.add(ff + 1)

    avatar_loc = arm_obj.location.copy()

    def _compute_target_yaw_deg(target_name: str) -> float:
        if not target_name or target_name == "camera":
            return 0.0
        if target_name == "left":
            return 16.0
        if target_name == "right":
            return -16.0
        tobj = bpy.data.objects.get(target_name)
        if tobj is None:
            return 18.0
        rel = tobj.location - avatar_loc
        # Forward is -Y; +X is character's left (+yaw)
        ang = math.degrees(math.atan2(rel.x, max(0.25, -rel.y + 1.2)))
        return float(max(-28.0, min(28.0, ang)))

    for f in sorted(pose_frames):
        t_sec = (f - 1) / float(fps)
        pose: dict[str, tuple[float, float, float]] = dict(PRESENTER_BASE_POSE)

        # Continuous natural breathing & micro sway
        breath = math.sin(2.0 * math.pi * t_sec / 3.8)
        sway = math.sin(2.0 * math.pi * t_sec / 6.5)
        pose["spine_2"] = _add_deg(pose["spine_2"], (breath * 1.1, sway * 1.0, sway * 1.4))
        pose["spine_3"] = _add_deg(pose["spine_3"], (-breath * 1.4, sway * 0.8, 0.0))
        pose["head"] = _add_deg(pose["head"], (math.sin(2.0 * math.pi * t_sec / 2.6) * 1.6, sway * 1.2, 0.0))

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

        # Blend active keyword-anchored gestures with smooth ease-in (0.35s anticipation) & ease-out
        for g in gestures:
            sf = int(g.get("start_frame") or 1)
            pf = int(g.get("peak_frame") or sf + 6)
            ef = int(g.get("end_frame") or pf + 20)
            if not (sf <= f <= ef):
                continue
            if f <= pf:
                u = (f - sf) / float(max(1, pf - sf))
            else:
                u = 1.0 - (f - pf) / float(max(1, ef - pf))
            # Smoothstep bell curve
            w = max(0.0, min(1.0, u * u * (3.0 - 2.0 * u)))
            gtype = str(g.get("type") or "open_palms_explain")
            deltas_map = dict(GESTURE_DELTAS.get(gtype) or GESTURE_DELTAS["open_palms_explain"])

            # Aim pointing / turning gestures dynamically toward target prop (e.g. display_01)
            target_name = str(g.get("target") or "")
            if target_name and gtype in ("point_right_hand", "point_left_hand", "turn_to"):
                tyaw = _compute_target_yaw_deg(target_name)
                deltas_map["spine_3"] = (0.0, 0.0, tyaw * 0.45)
                deltas_map["head"] = (-2.0, 0.0, tyaw * 0.55)
                if gtype == "point_right_hand" and tyaw > 0:
                    # Target is to character's left (+X): sweep right arm gently across or swap naturally
                    deltas_map["right_arm"] = (-42.0, 22.0, min(32.0, tyaw * 1.1))
                elif gtype == "point_left_hand" and tyaw < 0:
                    deltas_map["left_arm"] = (-42.0, -22.0, max(-32.0, tyaw * 1.1))

            # Add subtle wave oscillation during wave_right_hand / wave_both_hands
            if gtype in ("wave_right_hand", "wave_both_hands"):
                osc = math.sin(2.0 * math.pi * t_sec * 3.0) * 14.0
                if "right_hand" in deltas_map:
                    deltas_map["right_hand"] = _add_deg(deltas_map["right_hand"], (0.0, osc, 0.0))

            for bname, d_rot in deltas_map.items():
                base = pose.get(bname, (0.0, 0.0, 0.0))
                pose[bname] = _add_deg(base, d_rot, scale=w)

        for bname, rot_xyz in pose.items():
            _set_bone_char_euler(arm_obj, bname, rot_xyz, f)

    rk.set_interpolation_smooth(arm_obj, "BEZIER")

    # Layer 4: Camera Choreography (5 studio camera motions anchored to avatar's head/chest height)
    head_bone = arm_obj.data.bones.get("head")
    chest_bone = arm_obj.data.bones.get("spine_3")
    head_z = float((arm_obj.matrix_world @ head_bone.head_local).z) if head_bone else 1.53
    chest_z = float((arm_obj.matrix_world @ chest_bone.head_local).z) if chest_bone else 1.24
    cx, cy = float(avatar_loc.x), float(avatar_loc.y)
    framing = str(tl.get("framing") or "half_body")
    base_target_z = head_z - 0.05 if framing == "close_up" else (chest_z + head_z) * 0.5 + 0.04
    base_dist = 1.18 if framing == "close_up" else 1.82

    cam_obj = bpy.data.objects.get("MainCamera")
    tgt_obj = bpy.data.objects.get("MainCamera_Target")
    if cam_obj is None or tgt_obj is None:
        cam_obj, tgt_obj = rk.setup_camera_rig(
            "MainCamera",
            location=(cx, cy - base_dist, base_target_z + 0.03),
            target=(cx, cy, base_target_z),
            lens_mm=52.0 if framing == "close_up" else 48.0,
            dof_fstop=3.2,
            set_active=True,
        )
    else:
        scene.camera = cam_obj
        tgt_obj.location = Vector((cx, cy, base_target_z))

    if cam_obj.animation_data:
        cam_obj.animation_data_clear()

    cam_events = tl.get("cameras") or [{"style": "medium_shot", "start_frame": 1, "end_frame": total_frames}]
    for ce in cam_events:
        sf = max(1, int(ce.get("start_frame") or 1))
        ef = min(total_frames, max(sf + 1, int(ce.get("end_frame") or total_frames)))
        style = str(ce.get("style") or "medium_shot")
        if style == "close_up":
            p0 = (cx, cy - 1.18, head_z - 0.03)
            p1 = (cx, cy - 1.12, head_z - 0.02)
        elif style == "slow_push_in":
            p0 = (cx, cy - base_dist, base_target_z + 0.04)
            p1 = (cx, cy - (base_dist * 0.78), head_z - 0.04)
        elif style == "gentle_pan":
            p0 = (cx - 0.24, cy - base_dist, base_target_z + 0.04)
            p1 = (cx + 0.24, cy - base_dist, base_target_z + 0.04)
        elif style == "side_angle_cut":
            p0 = (cx - 0.58, cy - (base_dist * 0.92), base_target_z + 0.05)
            p1 = (cx - 0.45, cy - (base_dist * 0.88), base_target_z + 0.04)
        else:
            p0 = (cx, cy - base_dist, base_target_z + 0.03)
            p1 = (cx + 0.04, cy - (base_dist - 0.06), base_target_z + 0.03)

        cam_obj.location = Vector(p0)
        cam_obj.keyframe_insert(data_path="location", frame=sf)
        cam_obj.location = Vector(p1)
        cam_obj.keyframe_insert(data_path="location", frame=ef)

    rk.set_interpolation_smooth(cam_obj, "BEZIER")

    return {
        "armature": arm_obj.name,
        "body_mesh": body_obj.name,
        "camera": cam_obj.name,
        "fps": fps,
        "frame_start": 1,
        "frame_end": total_frames,
        "viseme_keys_baked": len(viseme_keys),
        "gestures_baked": len(gestures),
        "blinks_baked": len(blinks),
        "audit_frames": tl.get("audit_frames") or [],
    }


# ------------------------------------------- Framing & Occlusion Pre-Render QA
def check_framing_and_occlusion(
    *,
    armature_name: str = "",
    camera_name: str = "",
    frame: int = 1,
) -> dict[str, Any]:
    """Verify avatar head/chest framing inside camera view and check for foreground face occlusion."""
    scene = bpy.context.scene
    scene.frame_set(int(frame))
    arm_obj = bpy.data.objects.get(armature_name) if armature_name else next((o for o in bpy.data.objects if o.type == "ARMATURE"), None)
    cam_obj = bpy.data.objects.get(camera_name) if camera_name else scene.camera
    if arm_obj is None or cam_obj is None:
        return {"ok": False, "issues": ["场景中缺少数字人骨架或活动摄像机"]}

    head_b = arm_obj.pose.bones.get("head")
    chest_b = arm_obj.pose.bones.get("spine_3")
    head_pt = (arm_obj.matrix_world @ head_b.head) if head_b else (arm_obj.location + Vector((0, 0, 1.53)))
    head_top = head_pt + Vector((0.0, 0.0, 0.16))
    chest_pt = (arm_obj.matrix_world @ chest_b.head) if chest_b else (arm_obj.location + Vector((0, 0, 1.24)))

    ndc_head = world_to_camera_view(scene, cam_obj, head_pt)
    ndc_top = world_to_camera_view(scene, cam_obj, head_top)
    ndc_chest = world_to_camera_view(scene, cam_obj, chest_pt)

    issues: list[str] = []
    if not (0.15 <= ndc_head.x <= 0.85 and 0.20 <= ndc_head.y <= 0.90 and ndc_head.z > 0):
        issues.append(f"人物头部偏离构图安全区: ndc=({ndc_head.x:.2f}, {ndc_head.y:.2f})")
    if ndc_top.y > 0.97:
        issues.append(f"人物头顶切边/留白不足: top_y={ndc_top.y:.2f}")

    # Raycast from camera toward face center to catch accidental foreground prop occlusion
    face_front = head_pt + Vector((0.0, -0.09, 0.03))
    ray_dir = face_front - cam_obj.location
    dist = ray_dir.length
    occluder = ""
    if dist > 0.1:
        deps = bpy.context.evaluated_depsgraph_get()
        hit, hit_loc, _, _, hit_obj, _ = scene.ray_cast(deps, cam_obj.location, ray_dir.normalized(), distance=dist - 0.06)
        if hit and hit_obj is not None:
            oname = hit_obj.name
            if "GNM_Body" not in oname and "Avatar" not in oname and "Hair" not in oname and "Glasses" not in oname:
                occluder = oname
                issues.append(f"前景物体 '{oname}' 遮挡了数字人面部")

    return {
        "ok": len(issues) == 0,
        "frame": frame,
        "camera": cam_obj.name,
        "head_ndc": [round(ndc_head.x, 3), round(ndc_head.y, 3)],
        "head_top_ndc_y": round(ndc_top.y, 3),
        "chest_ndc": [round(ndc_chest.x, 3), round(ndc_chest.y, 3)],
        "occluder": occluder,
        "issues": issues,
    }
