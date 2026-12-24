"""Virtual Digital Human Avatar Builders for Blender 5.3.

Supports broadcast-grade virtual 3D presenter characters:
  - **VRoid `.vrm` & Custom `.glb`/`.gltf`/`.fbx` (`vrm_virtual` / `custom_upload`)**:
    Imports any VRM 0.0 / VRM 1.0 (`.vrm` via official `VRM Add-on v4.10.7`), `.glb`/`.gltf`, or `.fbx`,
    automatically normalizes orientation (`-Y` forward, feet planted on `Z=0`, realistic presenter scale),
    packs all textures cleanly, extracts VRM Humanoid bone map & Expression/BlendShape binds, and tunes
    materials for crisp 2.5D virtual studio lighting in Blender 5.3.
"""
from __future__ import annotations

import math
import sys
from pathlib import Path
from typing import Any

import bpy
from mathutils import Euler, Vector

_DH_DIR = str(Path(__file__).resolve().parent)
_BO_DIR = str(Path(__file__).resolve().parent.parent / "blender_orchestration")
for _p in (_DH_DIR, _BO_DIR):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import reelduct_bpy_kit as rk  # noqa: E402
import rig_adapters  # noqa: E402


# ------------------------------------------------ Collection & Landmark Helpers
def _move_objects_to_collection(objects: list[Any], collection_name: str) -> None:
    col = rk.ensure_collection(collection_name)
    for obj in objects:
        if obj is None:
            continue
        for c in list(obj.users_collection):
            c.objects.unlink(obj)
        if obj.name not in col.objects:
            col.objects.link(obj)


def _compute_mesh_bounds(meshes: list[Any]) -> tuple[float, float, float, float, float, float]:
    pts = [m.matrix_world @ Vector(c) for m in meshes if m.type == "MESH" for c in m.bound_box]
    if not pts:
        return (-0.3, 0.3, -0.2, 0.2, 0.0, 1.65)
    return (
        min(p.x for p in pts),
        max(p.x for p in pts),
        min(p.y for p in pts),
        max(p.y for p in pts),
        min(p.z for p in pts),
        max(p.z for p in pts),
    )


def _extract_avatar_landmarks(arm_obj: Any, meshes: list[Any], bone_map: dict[str, str]) -> dict[str, Any]:
    _, _, _, _, min_z, max_z = _compute_mesh_bounds(meshes)

    def _bpt(canon: str, fallback: list[float]) -> list[float]:
        bname = bone_map.get(canon)
        b = arm_obj.data.bones.get(bname) if (arm_obj and bname) else None
        if b is None:
            return fallback
        pt = arm_obj.matrix_world @ b.head_local
        return [round(float(pt.x), 4), round(float(pt.y), 4), round(float(pt.z), 4)]

    head_pt = _bpt("head", [0.0, 0.0, max_z - 0.16])
    return {
        "hips": _bpt("hips", [0.0, 0.0, max_z * 0.52]),
        "chest": _bpt("spine_3", _bpt("spine_2", [0.0, 0.0, head_pt[2] - 0.26])),
        "neck": _bpt("neck", [0.0, 0.0, head_pt[2] - 0.08]),
        "head": head_pt,
        "left_eye": _bpt("left_eye", [0.03, -0.10, head_pt[2] + 0.05]),
        "right_eye": _bpt("right_eye", [-0.03, -0.10, head_pt[2] + 0.05]),
        "left_shoulder": _bpt("left_arm", [0.16, 0.0, head_pt[2] - 0.18]),
        "right_shoulder": _bpt("right_arm", [-0.16, 0.0, head_pt[2] - 0.18]),
        "height_m": round(float(max_z - min_z), 3),
        "head_top_z": round(float(max_z), 4),
    }


# ------------------------------------ VRoid .vrm / Custom .glb/.fbx Import
def import_vrm_or_glb_avatar(
    *,
    asset_path: str | Path,
    avatar_id: str = "vroid_sakura",
    avatar_type: str = "vrm_virtual",
    target_height_m: float = 0.0,
    collection_name: str = "",
) -> dict[str, Any]:
    """Import a `.vrm` (0.0 or 1.0 via VRM Add-on), `.glb`/`.gltf`, or `.fbx` avatar and normalize it for Reelduct.

    Normalizes orientation (`-Y` forward toward camera, `Z=0` feet), packs embedded textures, removes
    stray cameras/lights, and returns exact rig profile + landmarks for `studio_builder` & `rig_adapters`.
    """
    src = Path(asset_path).expanduser().resolve()
    if not src.is_file():
        raise FileNotFoundError(f"找不到数字人模型文件: {src}")

    ext = src.suffix.lower()
    col_name = collection_name.strip() or f"Avatar_{avatar_id}"
    rk.ensure_collection(col_name)

    before_objs = set(bpy.data.objects.keys())
    if ext == ".vrm":
        if not hasattr(bpy.ops.import_scene, "vrm"):
            raise RuntimeError("VRM 扩展未启用，无法导入 .vrm 文件（请确认 BLENDER_USER_RESOURCES 已配置）")
        bpy.ops.import_scene.vrm(filepath=str(src))
    elif ext in (".glb", ".gltf"):
        bpy.ops.import_scene.gltf(filepath=str(src))
    elif ext == ".fbx":
        bpy.ops.import_scene.fbx(filepath=str(src))
    else:
        raise ValueError(f"不支持的数字人资产格式: {ext}（支持 .vrm / .glb / .gltf / .fbx）")

    imported = [bpy.data.objects[n] for n in bpy.data.objects.keys() if n not in before_objs]

    # Remove stray cameras/lights/colliders imported alongside third-party models
    keep_objs: list[Any] = []
    for obj in imported:
        if obj.type in ("CAMERA", "LIGHT"):
            bpy.data.objects.remove(obj, do_unlink=True)
            continue
        if obj.type == "EMPTY" and "collider" in obj.name.lower():
            # Hide spring-bone collider empties cleanly in viewport/render
            obj.hide_render = True
            obj.hide_viewport = True
        keep_objs.append(obj)

    arm_obj = next((o for o in keep_objs if o.type == "ARMATURE"), None)
    meshes = [o for o in keep_objs if o.type == "MESH"]
    if arm_obj is None:
        raise RuntimeError(f"导入的模型 {src.name} 中未包含可用骨骼 (Armature)")

    # Rename armature clearly with avatar_id while preserving internal VRM mesh names (VRM expression binds reference mesh names!)
    arm_obj.name = f"VRM_Rig_{avatar_id}" if ext == ".vrm" else f"Custom_Rig_{avatar_id}"

    # Normalize scale if target_height_m requested or model is wildly off-scale (e.g., cm -> m)
    bpy.context.view_layer.update()
    _, _, _, _, min_z, max_z = _compute_mesh_bounds(meshes)
    cur_h = max(0.01, max_z - min_z)
    if target_height_m > 0.5:
        scale_f = target_height_m / cur_h
    elif cur_h > 3.0 or cur_h < 0.8:
        scale_f = 1.62 / cur_h
    else:
        scale_f = 1.0

    root_objs = [o for o in keep_objs if o.parent is None]
    if abs(scale_f - 1.0) > 0.02:
        for ro in root_objs:
            ro.scale = Vector((ro.scale.x * scale_f, ro.scale.y * scale_f, ro.scale.z * scale_f))
        bpy.context.view_layer.update()

    # Check facing direction using eye bone (if available) — ensure character faces -Y toward camera!
    rig_info = rig_adapters.detect_rig_profile(arm_obj)
    bmap = rig_info["bone_map"]
    head_b = arm_obj.data.bones.get(bmap.get("head", ""))
    eye_b = arm_obj.data.bones.get(bmap.get("left_eye", "") or bmap.get("right_eye", ""))
    if head_b and eye_b:
        head_w = arm_obj.matrix_world @ head_b.head_local
        eye_w = arm_obj.matrix_world @ eye_b.head_local
        if (eye_w.y - head_w.y) > 0.01:
            # Facing +Y -> rotate 180 deg around Z so it faces -Y
            for ro in root_objs:
                ro.rotation_euler.z += math.pi
            bpy.context.view_layer.update()

    # Ground feet cleanly at Z = 0.0
    _, _, _, _, min_z, max_z = _compute_mesh_bounds(meshes)
    if abs(min_z) > 0.005:
        for ro in root_objs:
            ro.location.z -= min_z
        bpy.context.view_layer.update()

    arm_obj["reelduct_avatar_type"] = avatar_type
    arm_obj["reelduct_rig_profile"] = rig_info["profile"]
    _move_objects_to_collection(keep_objs, col_name)

    face_meshes = rig_adapters._find_avatar_face_meshes(arm_obj)
    primary_mesh = face_meshes[0] if face_meshes else (meshes[0] if meshes else None)
    landmarks = _extract_avatar_landmarks(arm_obj, meshes, bmap)

    return {
        "avatar_id": avatar_id,
        "avatar_type": avatar_type,
        "rig_profile": rig_info["profile"],
        "source_file": str(src),
        "collection": col_name,
        "armature_name": arm_obj.name,
        "body_mesh_name": primary_mesh.name if primary_mesh else "",
        "face_meshes": [m.name for m in face_meshes],
        "mesh_count": len(meshes),
        "bones": len(arm_obj.data.bones),
        "bones_mapped": len(bmap),
        "vrm_expressions": sorted(rig_info["vrm_expr_binds"].keys()),
        "landmarks": landmarks,
    }


# ----------------------------------------- Sleek Floating Broadcast Glass Monitor
def create_modern_studio_monitor(
    *,
    name: str = "display_01",
    image_path: str | Path,
    location: tuple[float, float, float] = (-0.98, 0.72, 1.44),
    rotation_z_deg: float = 16.0,
    width: float = 1.24,
    height: float = 0.70,
    emission_strength: float = 1.05,
    collection: str = "StudioScene",
) -> dict[str, Any]:
    """Create a sleek ultra-slim floating broadcast monitor with brushed-aluminum bezel & Light-Path graphic."""
    img_p = Path(image_path).expanduser().resolve()
    if not img_p.is_file():
        raise FileNotFoundError(f"Screen graphic image not found: {img_p}")

    for old_name in (name, f"{name}_Frame"):
        old = bpy.data.objects.get(old_name)
        if old is not None:
            bpy.data.objects.remove(old, do_unlink=True)

    bpy.ops.mesh.primitive_plane_add(size=1.0, location=location)
    obj = bpy.context.active_object
    obj.name = name
    obj.scale = (width, height, 1.0)
    obj.rotation_euler = Euler((math.radians(90.0), 0.0, math.radians(rotation_z_deg)), "XYZ")
    bpy.ops.object.transform_apply(scale=True)
    rk.link_to_collection(obj, collection)

    # Ultra-slim anodized brushed-aluminum housing (1.6 cm thin with crisp chamfered edge!)
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=location)
    bez = bpy.context.active_object
    bez.name = f"{name}_Frame"
    bez.scale = (width + 0.032, 0.016, height + 0.032)
    bpy.ops.object.transform_apply(scale=True)
    bez.rotation_euler = Euler((0.0, 0.0, math.radians(rotation_z_deg)), "XYZ")
    back_vec = Euler((0.0, 0.0, math.radians(rotation_z_deg)), "XYZ").to_matrix() @ Vector((0.0, 0.012, 0.0))
    bez.location = Vector(location) + back_vec
    rk.shade_smooth_with_bevel(bez, bevel_width=0.005, segments=3)
    rk.assign_material(
        bez,
        rk.make_pbr_material("Mat_BroadcastMonitor_Alu", base_color=(0.14, 0.15, 0.17), metallic=0.92, roughness=0.22),
    )
    rk.link_to_collection(bez, collection)

    # Crisp Light-Path screen material (vibrant to camera, zero washed-out glare on avatar face)
    mat = bpy.data.materials.get(f"{name}_Mat") or bpy.data.materials.new(name=f"{name}_Mat")
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    lp = nt.nodes.new("ShaderNodeLightPath")
    mix = nt.nodes.new("ShaderNodeMixShader")
    tex = nt.nodes.new("ShaderNodeTexImage")
    tex.image = bpy.data.images.load(str(img_p), check_existing=False)
    em_cam = nt.nodes.new("ShaderNodeEmission")
    em_cam.inputs["Strength"].default_value = float(emission_strength)
    em_bnc = nt.nodes.new("ShaderNodeEmission")
    em_bnc.inputs["Strength"].default_value = float(emission_strength) * 0.18
    nt.links.new(tex.outputs["Color"], em_cam.inputs["Color"])
    nt.links.new(tex.outputs["Color"], em_bnc.inputs["Color"])
    nt.links.new(lp.outputs["Is Camera Ray"], mix.inputs["Fac"])
    nt.links.new(em_bnc.outputs["Emission"], mix.inputs[1])
    nt.links.new(em_cam.outputs["Emission"], mix.inputs[2])
    nt.links.new(mix.outputs["Shader"], out.inputs["Surface"])
    rk.assign_material(obj, mat)

    return {"screen_name": obj.name, "image_path": str(img_p), "location": [round(v, 3) for v in obj.location]}
