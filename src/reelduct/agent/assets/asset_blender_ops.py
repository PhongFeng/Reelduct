"""Standalone Blender 5.3.1 headless utility for Reelduct Unified Asset Library.

Invoked via:
    Blender -b --gpu-backend metal -noaudio --python asset_blender_ops.py -- \
        --op <render_blend_thumb|ingest_model|inspect_project|extract_project|render_hdri_thumb> \
        --params-json <params.json> --result-json <result.json>

Always preserves `BLENDER_USER_RESOURCES` (VRM Add-on 4.10.7) by NEVER passing `--factory-startup`.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import traceback
from pathlib import Path
from typing import Any

import bpy
from mathutils import Euler, Vector

_HERE = Path(__file__).resolve()
_BO_DIR = str(_HERE.parents[1] / "engines" / "blender_orchestration")
_DH_DIR = str(_HERE.parents[1] / "engines" / "digital_human")
for _d in (_BO_DIR, _DH_DIR):
    if _d not in sys.path:
        sys.path.insert(0, _d)

import reelduct_bpy_kit as rk  # noqa: E402

try:
    import avatar_builders as dh_av  # noqa: E402
    import dance_retargeter as dh_dance  # noqa: E402
    import rig_adapters as dh_rig  # noqa: E402
except Exception:
    dh_av = None  # type: ignore[assignment]
    dh_dance = None  # type: ignore[assignment]
    dh_rig = None  # type: ignore[assignment]


def _mesh_bounds(objs: list[Any]) -> tuple[Vector, Vector]:
    pts = [
        o.matrix_world @ Vector(c)
        for o in objs
        if o.type == "MESH" and not o.hide_render and o.bound_box
        for c in o.bound_box
    ]
    if not pts:
        return Vector((-0.5, -0.5, 0.0)), Vector((0.5, 0.5, 1.5))
    mn = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    mx = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    return mn, mx


def _setup_preview_studio_and_render(
    *,
    target_objs: list[Any],
    out_jpg: Path,
    category: str,
    width: int = 768,
    height: int = 768,
) -> dict[str, Any]:
    """Frame `target_objs` cleanly under bright balanced studio light and render a fast EEVEE Metal JPEG."""
    bpy.context.view_layer.update()
    mn, mx = _mesh_bounds(target_objs)
    size = mx - mn
    center = (mn + mx) * 0.5
    max_dim = max(0.35, size.x, size.y, size.z)

    rk.setup_scene(width=width, height=height, fps=24, engine="EEVEE", samples=24, use_metal=True)
    scene = bpy.context.scene
    scene.render.image_settings.file_format = "JPEG"
    scene.render.image_settings.quality = 88

    # Clean light-neutral studio backdrop gradient (bright & flattering for dark AND light models!)
    rk.setup_world_gradient(
        horizon_color=(0.88, 0.91, 0.96),
        zenith_color=(0.66, 0.74, 0.88),
        strength=0.95,
    )

    if category == "avatar":
        # Upper-body portrait framing locked to Head bone world XYZ (immune to asymmetric backpacks/props!)
        arms = [o for o in target_objs if o.type == "ARMATURE"]
        head_x, head_y, head_z = float(center.x), float(center.y), float(mx.z - 0.16)
        if arms and dh_rig is not None:
            arm_obj = arms[0]
            try:
                rig_info = dh_rig.detect_rig_profile(arm_obj)
                bmap = rig_info["bone_map"]
                # Drop T-pose arms gently so portrait thumbnail looks natural & relaxed!
                base_pose = dh_rig.compute_calibrated_presenter_base_pose(arm_obj, bmap)
                for canon_b, rot_deg in base_pose.items():
                    bname = bmap.get(canon_b)
                    if bname:
                        dh_rig._set_bone_char_euler(arm_obj, bname, rot_deg, 1, canon_role=canon_b)
                bpy.context.view_layer.update()
                hb = arm_obj.data.bones.get(bmap.get("head", ""))
                if hb:
                    hw = arm_obj.matrix_world @ hb.head_local
                    head_x, head_y, head_z = float(hw.x), float(hw.y), float(hw.z)
            except Exception:
                pass
        tgt = (head_x, head_y, head_z - 0.06)
        cam_loc = (head_x + 0.18, head_y - 1.44, head_z - 0.02)
        lens_mm = 55.0
        rk.add_area_light("Preview_Key", location=(head_x + 1.6, head_y - 2.0, head_z + 0.7), target=tgt, energy=68, size=1.4, color=(1.0, 0.96, 0.92), collection="PreviewRig")
        rk.add_area_light("Preview_Fill", location=(head_x - 1.8, head_y - 1.7, head_z + 0.2), target=tgt, energy=26, size=2.2, color=(0.86, 0.92, 1.0), collection="PreviewRig")
        rk.add_area_light("Preview_Rim", location=(head_x - 0.9, head_y + 1.4, head_z + 0.8), target=tgt, energy=78, size=1.2, color=(0.90, 0.95, 1.0), collection="PreviewRig")
    else:
        # Clean 3/4 hero studio angle covering entire asset bounding box
        dist = max_dim * (1.85 if category == "scene_3d" else 2.15)
        ang = math.radians(-58.0)
        tgt = (center.x, center.y, center.z)
        cam_loc = (center.x + dist * math.cos(ang), center.y + dist * math.sin(ang), center.z + max_dim * 0.48)
        lens_mm = 42.0 if category == "scene_3d" else 50.0
        light_scale = max(1.0, (dist / 2.2) ** 2)
        rk.add_area_light(
            "Preview_Key",
            location=(center.x + dist * 0.75, center.y - dist * 0.75, center.z + max_dim * 1.1),
            target=tgt,
            energy=140.0 * light_scale,
            size=max_dim * 0.8,
            color=(1.0, 0.97, 0.93),
            collection="PreviewRig",
        )
        rk.add_area_light(
            "Preview_Fill",
            location=(center.x - dist * 0.85, center.y - dist * 0.55, center.z + max_dim * 0.5),
            target=tgt,
            energy=55.0 * light_scale,
            size=max_dim * 1.2,
            color=(0.82, 0.90, 1.0),
            collection="PreviewRig",
        )
        rk.add_area_light(
            "Preview_Rim",
            location=(center.x - dist * 0.4, center.y + dist * 0.95, center.z + max_dim * 1.0),
            target=tgt,
            energy=110.0 * light_scale,
            size=max_dim * 0.7,
            color=(1.0, 0.94, 0.85),
            collection="PreviewRig",
        )

    cam, _ = rk.setup_camera_rig("Preview_Cam", location=cam_loc, target=tgt, lens_mm=lens_mm, set_active=True, collection="PreviewRig")
    scene.camera = cam
    out_jpg.parent.mkdir(parents=True, exist_ok=True)
    scene.render.filepath = str(out_jpg)
    bpy.ops.render.render(write_still=True)
    return {"preview_path": str(out_jpg), "width": width, "height": height, "bounds_size": [round(v, 3) for v in size]}


def _op_render_blend_thumb(params: dict[str, Any]) -> dict[str, Any]:
    blend_path = Path(str(params["blend_path"])).resolve()
    out_jpg = Path(str(params["out_jpg"])).resolve()
    category = str(params.get("category") or "prop")
    width = int(params.get("width") or (960 if category == "scene_3d" else 768))
    height = int(params.get("height") or (540 if category == "scene_3d" else 768))

    rk.clear_scene()
    with bpy.data.libraries.load(str(blend_path), link=False) as (data_from, data_to):
        if data_from.collections:
            data_to.collections = list(data_from.collections)
        else:
            data_to.objects = list(data_from.objects)

    imported: list[Any] = []
    for col in data_to.collections:
        if col is None:
            continue
        if col.name not in bpy.context.scene.collection.children:
            bpy.context.scene.collection.children.link(col)
        imported.extend(list(col.all_objects))
    for obj in getattr(data_to, "objects", []) or []:
        if obj is not None and obj.name not in bpy.context.scene.collection.objects:
            bpy.context.scene.collection.objects.link(obj)
            imported.append(obj)

    # Remove imported cameras/lights/booleans from thumbnail render stage
    render_targets: list[Any] = []
    for o in list(set(imported)):
        if o.type in ("CAMERA", "LIGHT"):
            bpy.data.objects.remove(o, do_unlink=True)
            continue
        if o.type == "EMPTY" and "collider" in o.name.lower():
            o.hide_render = True
            o.hide_viewport = True
            continue
        render_targets.append(o)

    return _setup_preview_studio_and_render(
        target_objs=render_targets,
        out_jpg=out_jpg,
        category=category,
        width=width,
        height=height,
    )


def _op_ingest_model(params: dict[str, Any]) -> dict[str, Any]:
    src = Path(str(params["source_path"])).resolve()
    dest_blend = Path(str(params["dest_blend"])).resolve()
    out_jpg = Path(str(params["out_jpg"])).resolve()
    asset_id = str(params["asset_id"])
    category = str(params.get("category") or "prop")
    ext = src.suffix.lower()

    rk.clear_scene()
    col_name = f"Avatar_{asset_id}" if category == "avatar" else f"Asset_{asset_id}"
    rig_profile = ""

    if category == "avatar" and ext in (".vrm", ".pmx", ".glb", ".gltf", ".fbx") and dh_av is not None:
        info = dh_av.import_vrm_or_glb_avatar(
            asset_path=src,
            avatar_id=asset_id,
            avatar_type="custom_upload",
            collection_name=col_name,
        )
        rig_profile = str(info.get("rig_profile") or "vrm")
        col = bpy.data.collections.get(col_name)
        objs = list(col.all_objects) if col else list(bpy.data.objects)
    else:
        before = set(bpy.data.objects.keys())
        if ext == ".vrm":
            bpy.ops.import_scene.vrm(filepath=str(src))
        elif ext == ".pmx":
            bpy.ops.mmd_tools.import_model(filepath=str(src), scale=0.08, clean_model=True, remove_doubles=False)
        elif ext in (".glb", ".gltf"):
            bpy.ops.import_scene.gltf(filepath=str(src))
        elif ext == ".fbx":
            bpy.ops.import_scene.fbx(filepath=str(src))
        elif ext == ".blend":
            with bpy.data.libraries.load(str(src), link=False) as (df, dt):
                if df.collections:
                    dt.collections = list(df.collections)
                else:
                    dt.objects = list(df.objects)
            for c in dt.collections:
                if c is not None:
                    bpy.context.scene.collection.children.link(c)
            for o in getattr(dt, "objects", []) or []:
                if o is not None:
                    bpy.context.scene.collection.objects.link(o)
        else:
            raise ValueError(f"Unsupported 3D model extension: {ext}")

        raw_objs = [bpy.data.objects[n] for n in bpy.data.objects.keys() if n not in before]
        objs = []
        col = rk.ensure_collection(col_name)
        for o in raw_objs:
            if o.type in ("CAMERA", "LIGHT"):
                bpy.data.objects.remove(o, do_unlink=True)
                continue
            rk.link_to_collection(o, col_name)
            objs.append(o)

        # Normalize grounding (`min_z = 0`) and center XY for single-asset imports (not full scenes)
        bpy.context.view_layer.update()
        mn, mx = _mesh_bounds(objs)
        roots = [o for o in objs if o.parent is None]
        if category != "scene_3d":
            cx, cy = (mn.x + mx.x) * 0.5, (mn.y + mx.y) * 0.5
            for ro in roots:
                ro.location.x -= cx
                ro.location.y -= cy
                ro.location.z -= mn.z
            bpy.context.view_layer.update()
        arms = [o for o in objs if o.type == "ARMATURE"]
        if arms and dh_rig is not None:
            rig_profile = str(dh_rig.detect_rig_profile(arms[0]).get("profile") or "custom")
        elif arms:
            rig_profile = "armature"

    try:
        bpy.ops.file.pack_all()
    except Exception:
        pass
    dest_blend.parent.mkdir(parents=True, exist_ok=True)
    col = bpy.data.collections.get(col_name)
    if col is not None:
        bpy.data.libraries.write(str(dest_blend), {col}, fake_user=True)
    else:
        bpy.ops.wm.save_as_mainfile(filepath=str(dest_blend))

    thumb_res = _setup_preview_studio_and_render(
        target_objs=objs,
        out_jpg=out_jpg,
        category=category,
        width=960 if category == "scene_3d" else 768,
        height=540 if category == "scene_3d" else 768,
    )
    return {
        "blend_path": str(dest_blend),
        "file_size_bytes": dest_blend.stat().st_size if dest_blend.is_file() else 0,
        "rig_profile": rig_profile,
        "object_count": len(objs),
        **thumb_res,
    }


def _op_inspect_project(params: dict[str, Any]) -> dict[str, Any]:
    blend_path = Path(str(params["blend_path"])).resolve()
    if not blend_path.is_file():
        return {"ok": False, "error": f"项目尚未生成可提取的 3D 工程文件: {blend_path.name}", "collections": [], "objects": [], "armatures": []}
    bpy.ops.wm.open_mainfile(filepath=str(blend_path))
    cols = [c.name for c in bpy.data.collections if not c.name.startswith("COL_Booleans")]
    armatures = [o.name for o in bpy.data.objects if o.type == "ARMATURE"]
    objects: list[dict[str, Any]] = []
    for o in sorted(bpy.data.objects, key=lambda x: (0 if x.type == "ARMATURE" else 1, x.name)):
        if o.type in ("CAMERA", "LIGHT"):
            continue
        col_names = [c.name for c in o.users_collection]
        if any("Boolean" in cn for cn in col_names) or o.hide_render:
            continue
        objects.append(
            {
                "name": o.name,
                "type": o.type,
                "collection": col_names[0] if col_names else "Scene Collection",
                "collections": col_names or ["Scene Collection"],
                "parent": o.parent.name if o.parent else "",
                "dims": [round(float(v), 2) for v in o.dimensions],
            }
        )
    return {
        "ok": True,
        "collections": cols,
        "armatures": armatures,
        "objects": objects,
    }


def _op_extract_project(params: dict[str, Any]) -> dict[str, Any]:
    blend_path = Path(str(params["blend_path"])).resolve()
    dest_blend = Path(str(params["dest_blend"])).resolve()
    out_jpg = Path(str(params["out_jpg"])).resolve()
    asset_id = str(params["asset_id"])
    category = str(params.get("category") or "character_3d")
    scope = str(params.get("scope") or "characters")
    object_names = list(params.get("object_names") or [])
    collection_name = str(params.get("collection_name") or "").strip()

    if not blend_path.is_file():
        raise FileNotFoundError(f"找不到源项目工程文件: {blend_path}")

    bpy.ops.wm.open_mainfile(filepath=str(blend_path))

    picked: set[Any] = set()
    if scope == "objects" and object_names:
        for nm in object_names:
            o = bpy.data.objects.get(str(nm))
            if o is not None:
                picked.add(o)
    elif collection_name and bpy.data.collections.get(collection_name):
        for o in bpy.data.collections[collection_name].all_objects:
            if o.type not in ("CAMERA", "LIGHT") and not o.hide_render:
                picked.add(o)
    elif scope == "characters":
        for cname in ("COL_Characters", "Characters"):
            c = bpy.data.collections.get(cname)
            if c:
                for o in c.all_objects:
                    if o.type not in ("CAMERA", "LIGHT") and not o.hide_render:
                        picked.add(o)
        # Also pick all armatures + their children/deformed meshes
        for o in bpy.data.objects:
            if o.type == "ARMATURE":
                picked.add(o)
    elif scope == "environment":
        for cname in ("COL_Environment", "Environment", "StudioScene", "COL_Props", "Props"):
            c = bpy.data.collections.get(cname)
            if c:
                for o in c.all_objects:
                    if o.type not in ("CAMERA", "LIGHT") and not o.hide_render:
                        picked.add(o)
    else:
        for o in bpy.data.objects:
            if o.type in ("MESH", "ARMATURE", "CURVE", "EMPTY") and not o.hide_render:
                if any("Boolean" in c.name for c in o.users_collection):
                    continue
                if o.type == "EMPTY" and "Target" in o.name:
                    continue
                picked.add(o)

    # Expand selection cleanly: include children of picked armatures/parents AND parent armatures of picked meshes
    changed = True
    while changed:
        changed = False
        for o in list(bpy.data.objects):
            if o in picked or o.type in ("CAMERA", "LIGHT") or o.hide_render:
                continue
            if o.parent in picked:
                picked.add(o)
                changed = True
                continue
            if any(m.type == "ARMATURE" and m.object in picked for m in o.modifiers):
                picked.add(o)
                changed = True
        for o in list(picked):
            if o.parent and o.parent.type == "ARMATURE" and o.parent not in picked:
                picked.add(o.parent)
                changed = True

    if not picked:
        raise RuntimeError(f"在工程中未找到符合提取条件 (scope={scope}) 的 3D 对象")

    col_name = f"Asset_{asset_id}"
    export_col = bpy.data.collections.new(col_name)
    bpy.context.scene.collection.children.link(export_col)
    for o in picked:
        if o.name not in export_col.objects:
            export_col.objects.link(o)

    try:
        bpy.ops.file.pack_all()
    except Exception:
        pass
    dest_blend.parent.mkdir(parents=True, exist_ok=True)
    bpy.data.libraries.write(str(dest_blend), {export_col}, fake_user=True)

    arms = [o for o in picked if o.type == "ARMATURE"]
    rig_profile = ""
    if arms:
        rig_profile = str(dh_rig.detect_rig_profile(arms[0]).get("profile") or "armature") if dh_rig else "armature"
    extracted_names = sorted(o.name for o in picked)

    # Now render clean isolated thumbnail from the freshly saved standalone `asset.blend`!
    thumb_res = _op_render_blend_thumb(
        {
            "blend_path": str(dest_blend),
            "out_jpg": str(out_jpg),
            "category": category,
            "width": 960 if category == "scene_3d" else 768,
            "height": 540 if category == "scene_3d" else 768,
        }
    )
    return {
        "blend_path": str(dest_blend),
        "file_size_bytes": dest_blend.stat().st_size if dest_blend.is_file() else 0,
        "rig_profile": rig_profile,
        "extracted_objects": extracted_names,
        **thumb_res,
    }


def _op_render_hdri_thumb(params: dict[str, Any]) -> dict[str, Any]:
    hdri_path = Path(str(params["hdri_path"])).resolve()
    out_jpg = Path(str(params["out_jpg"])).resolve()
    rk.clear_scene()
    rk.setup_scene(width=960, height=540, fps=24, engine="EEVEE", samples=24, use_metal=True)
    rk.setup_world_hdri(hdri_path, strength=1.0, rotation_z_deg=20.0)

    # Classic LookDev Chrome + Matte Gray spheres floating cleanly in front of the HDRI environment!
    bpy.ops.mesh.primitive_uv_sphere_add(segments=48, ring_count=24, radius=0.42, location=(-0.55, 0.0, 0.0))
    s_chrome = bpy.context.active_object
    for p in s_chrome.data.polygons:
        p.use_smooth = True
    rk.assign_material(s_chrome, rk.make_pbr_material("LookDev_Chrome", base_color=(0.92, 0.93, 0.95), metallic=1.0, roughness=0.04))

    bpy.ops.mesh.primitive_uv_sphere_add(segments=48, ring_count=24, radius=0.42, location=(0.55, 0.0, 0.0))
    s_matte = bpy.context.active_object
    for p in s_matte.data.polygons:
        p.use_smooth = True
    rk.assign_material(s_matte, rk.make_pbr_material("LookDev_Matte", base_color=(0.62, 0.62, 0.62), metallic=0.0, roughness=0.58))

    cam, _ = rk.setup_camera_rig("HDRI_Cam", location=(0.0, -2.85, 0.15), target=(0.0, 0.0, 0.0), lens_mm=38.0, set_active=True)
    scene = bpy.context.scene
    scene.camera = cam
    scene.render.image_settings.file_format = "JPEG"
    scene.render.image_settings.quality = 88
    out_jpg.parent.mkdir(parents=True, exist_ok=True)
    scene.render.filepath = str(out_jpg)
    bpy.ops.render.render(write_still=True)
    return {"preview_path": str(out_jpg), "width": 960, "height": 540}


def _op_render_motion_thumb(params: dict[str, Any]) -> dict[str, Any]:
    """Retarget dance motion onto a clean preview avatar and render 3 iconic pose frames for triptych preview."""
    motion_path = Path(str(params["motion_path"])).resolve()
    avatar_blend = Path(str(params["avatar_blend"])).resolve()
    out_dir = Path(str(params["out_dir"])).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    if dh_dance is None:
        raise RuntimeError("dance_retargeter unavailable inside Blender ops")

    rk.clear_scene()
    # Load preview avatar blend
    with bpy.data.libraries.load(str(avatar_blend), link=False) as (df, dt):
        if df.collections:
            dt.collections = list(df.collections)
        else:
            dt.objects = list(df.objects)
    for c in getattr(dt, "collections", []) or []:
        if c is not None:
            bpy.context.scene.collection.children.link(c)
    for o in getattr(dt, "objects", []) or []:
        if o is not None and o.name not in bpy.context.scene.collection.objects:
            bpy.context.scene.collection.objects.link(o)

    ret = dh_dance.apply_dance_motion_to_avatar(
        motion_path=motion_path,
        fps=24,
        max_duration_sec=10.0,
        enable_physics=False,
    )
    f0, f1 = int(ret["frame_start"]), int(ret["frame_end"])
    sample_frames = [
        max(f0, int(round(f0 + (f1 - f0) * p)))
        for p in (0.18, 0.50, 0.82)
    ]

    rk.setup_scene(width=320, height=400, fps=24, engine="EEVEE", samples=16, use_metal=True)
    rk.setup_world_gradient(horizon_color=(0.12, 0.14, 0.24), zenith_color=(0.05, 0.06, 0.14), strength=0.95)
    # Glossy subtle stage floor disc
    bpy.ops.mesh.primitive_cylinder_add(vertices=48, radius=3.5, depth=0.06, location=(0.0, 0.0, -0.03))
    fl = bpy.context.active_object
    rk.assign_material(fl, rk.make_pbr_material("MAT_MotFloor", base_color=(0.05, 0.06, 0.11), metallic=0.25, roughness=0.14))

    rk.add_area_light("Mot_Key", location=(1.4, -2.8, 2.4), target=(0, 0, 0.95), energy=180, size=2.0, color=(1.0, 0.96, 0.94), collection="PreviewRig")
    rk.add_area_light("Mot_RimL", location=(-2.0, 1.8, 2.2), target=(0, 0, 1.0), energy=190, size=1.2, color=(0.28, 0.86, 1.0), collection="PreviewRig")
    rk.add_area_light("Mot_RimR", location=(2.0, 1.8, 2.2), target=(0, 0, 1.0), energy=190, size=1.2, color=(1.0, 0.34, 0.78), collection="PreviewRig")

    cam, _ = rk.setup_camera_rig("Mot_Cam", location=(0.0, -3.15, 0.95), target=(0.0, 0.0, 0.90), lens_mm=42.0, set_active=True)
    scene = bpy.context.scene
    scene.camera = cam
    scene.render.image_settings.file_format = "PNG"

    tiles: list[dict[str, Any]] = []
    for idx, fn in enumerate(sample_frames):
        scene.frame_set(fn)
        bpy.context.view_layer.update()
        tile_p = out_dir / f"pose_{idx}.png"
        scene.render.filepath = str(tile_p)
        bpy.ops.render.render(write_still=True)
        tiles.append({"frame": fn, "path": str(tile_p)})

    return {
        "tiles": tiles,
        "duration_sec": ret["duration_sec"],
        "total_frames": ret["total_frames"],
        "bones_retargeted": ret["bones_retargeted"],
    }


def main() -> int:
    argv = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
    parser = argparse.ArgumentParser()
    parser.add_argument("--op", required=True)
    parser.add_argument("--params-json", required=True)
    parser.add_argument("--result-json", required=True)
    args = parser.parse_args(argv)

    params = json.loads(Path(args.params_json).read_text(encoding="utf-8"))
    out_file = Path(args.result_json)
    try:
        ops = {
            "render_blend_thumb": _op_render_blend_thumb,
            "ingest_model": _op_ingest_model,
            "inspect_project": _op_inspect_project,
            "extract_project": _op_extract_project,
            "render_hdri_thumb": _op_render_hdri_thumb,
            "render_motion_thumb": _op_render_motion_thumb,
        }
        fn = ops.get(args.op)
        if fn is None:
            raise ValueError(f"Unknown asset op: {args.op}")
        res = fn(params)
        out_file.write_text(json.dumps({"ok": True, "result": res}, ensure_ascii=False, indent=2), encoding="utf-8")
        return 0
    except Exception as exc:
        out_file.write_text(
            json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}", "traceback": traceback.format_exc()[-1800:]}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
