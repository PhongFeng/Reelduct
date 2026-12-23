"""Reelduct Blender 5.3 Production Kit (`import reelduct_bpy_kit as rk`).

Runs INSIDE Blender 5.3's embedded Python runtime to give Codex / Antigravity / other
Director Agents clean, rock-solid helpers for:
- Apple Silicon Metal GPU (Cycles) & EEVEE Metal setup + AgX color management
- Blender 5.3 Slotted/Layered Action F-Curve helpers (zero `action.fcurves` crashes!)
- Poly Haven HDRI & PBR texture material construction
- Clean beveled procedural meshes & articulated/Rigify character rigging
- Cinematic Track-To camera rigs, orbit/dolly trajectories, and multi-camera timeline markers
- Qwen3-TTS audio-envelope lip-sync / visor-glow animation baking
"""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Iterable

import bpy
from mathutils import Euler, Vector


# ------------------------------------------------------------------ Scene & GPU
def clear_scene() -> None:
    """Reset the active scene cleanly, removing objects/collections/orphan data WITHOUT wiping Blender 5.3 extensions."""
    scene = bpy.context.scene
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj, do_unlink=True)
    for col in list(bpy.data.collections):
        if col != scene.collection:
            bpy.data.collections.remove(col)
    if scene.timeline_markers:
        scene.timeline_markers.clear()
    try:
        bpy.ops.outliner.orphans_purge(do_local_ids=True, do_linked_ids=True, do_recursive=True)
    except Exception:
        pass


def ensure_collection(name: str) -> Any:
    col = bpy.data.collections.get(name)
    if col is None:
        col = bpy.data.collections.new(name)
        bpy.context.scene.collection.children.link(col)
    return col


def link_to_collection(obj: Any, collection_name: str) -> None:
    col = ensure_collection(collection_name)
    for c in list(obj.users_collection):
        c.objects.unlink(obj)
    col.objects.link(obj)


def setup_scene(
    *,
    width: int = 1280,
    height: int = 720,
    fps: int = 24,
    engine: str = "CYCLES",
    samples: int = 48,
    use_metal: bool = True,
    transparent_bg: bool = False,
) -> dict[str, Any]:
    """Configure Blender 5.3 render engine, Apple Silicon Metal GPU, denoising, and AgX color."""
    scene = bpy.context.scene
    scene.render.resolution_x = int(width)
    scene.render.resolution_y = int(height)
    scene.render.resolution_percentage = 100
    scene.render.fps = int(fps)
    scene.render.fps_base = 1.0
    scene.render.film_transparent = bool(transparent_bg)
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA" if transparent_bg else "RGB"
    scene.render.image_settings.color_depth = "8"

    # Color management: prefer AgX if available
    try:
        scene.view_settings.view_transform = "AgX"
        try:
            scene.view_settings.look = "AgX - Medium High Contrast"
        except Exception:
            pass
    except Exception:
        try:
            scene.view_settings.view_transform = "Filmic"
        except Exception:
            pass
    scene.view_settings.exposure = 0.0

    eng = (engine or "CYCLES").upper()
    metal_devices: list[str] = []

    if eng in ("EEVEE", "BLENDER_EEVEE", "BLENDER_EEVEE_NEXT"):
        scene.render.engine = "BLENDER_EEVEE"
        if hasattr(scene, "eevee"):
            if hasattr(scene.eevee, "taa_render_samples"):
                scene.eevee.taa_render_samples = max(16, min(128, int(samples)))
            if hasattr(scene.eevee, "use_raytracing"):
                scene.eevee.use_raytracing = True
    else:
        scene.render.engine = "CYCLES"
        scene.cycles.samples = max(8, int(samples))
        scene.cycles.use_adaptive_sampling = True
        scene.cycles.adaptive_threshold = 0.02
        scene.cycles.use_denoising = True
        try:
            scene.cycles.denoiser = "OPENIMAGEDENOISE"
        except Exception:
            pass
        scene.cycles.max_bounces = 8
        scene.cycles.diffuse_bounces = 4
        scene.cycles.glossy_bounces = 4
        scene.cycles.transmission_bounces = 6
        scene.cycles.transparent_max_bounces = 8

        if use_metal:
            try:
                prefs = bpy.context.preferences.addons["cycles"].preferences
                prefs.compute_device_type = "METAL"
                prefs.get_devices()
                for dev in prefs.devices:
                    if dev.type == "METAL":
                        dev.use = True
                        metal_devices.append(dev.name)
                    else:
                        dev.use = False
                if metal_devices:
                    scene.cycles.device = "GPU"
                else:
                    scene.cycles.device = "CPU"
            except Exception:
                scene.cycles.device = "CPU"
        else:
            scene.cycles.device = "CPU"

    return {
        "engine": scene.render.engine,
        "resolution": [width, height],
        "fps": fps,
        "samples": samples,
        "metal_devices": metal_devices,
    }


# --------------------------------------------------------------- Lighting & World
def setup_world_hdri(
    exr_path: str | Path,
    *,
    strength: float = 1.0,
    rotation_z_deg: float = 0.0,
) -> dict[str, Any]:
    """Attach a Poly Haven HDRI (.exr/.hdr) to the World shader with Z rotation control."""
    scene = bpy.context.scene
    if scene.world is None:
        scene.world = bpy.data.worlds.new("ReelductWorld")
    world = scene.world
    nt = world.node_tree
    nt.nodes.clear()

    out = nt.nodes.new("ShaderNodeOutputWorld")
    out.location = (600, 0)
    bg = nt.nodes.new("ShaderNodeBackground")
    bg.location = (350, 0)
    bg.inputs["Strength"].default_value = float(strength)

    env_tex = nt.nodes.new("ShaderNodeTexEnvironment")
    env_tex.location = (50, 0)
    img = bpy.data.images.load(str(Path(exr_path).resolve()), check_existing=True)
    env_tex.image = img

    mapping = nt.nodes.new("ShaderNodeMapping")
    mapping.location = (-200, 0)
    mapping.inputs["Rotation"].default_value = (0.0, 0.0, math.radians(rotation_z_deg))

    tex_coord = nt.nodes.new("ShaderNodeTexCoord")
    tex_coord.location = (-420, 0)

    nt.links.new(tex_coord.outputs["Generated"], mapping.inputs["Vector"])
    nt.links.new(mapping.outputs["Vector"], env_tex.inputs["Vector"])
    nt.links.new(env_tex.outputs["Color"], bg.inputs["Color"])
    nt.links.new(bg.outputs["Background"], out.inputs["Surface"])
    return {"hdri": str(exr_path), "strength": strength, "rotation_z_deg": rotation_z_deg}


def setup_world_gradient(
    horizon_color: tuple[float, float, float] = (0.86, 0.90, 0.96),
    zenith_color: tuple[float, float, float] = (0.48, 0.65, 0.88),
    strength: float = 0.85,
) -> None:
    """Create a clean procedural sky/studio gradient world (avoids pitch-black void renders)."""
    scene = bpy.context.scene
    if scene.world is None:
        scene.world = bpy.data.worlds.new("ReelductWorld")
    nt = scene.world.node_tree
    nt.nodes.clear()

    out = nt.nodes.new("ShaderNodeOutputWorld")
    bg = nt.nodes.new("ShaderNodeBackground")
    bg.inputs["Strength"].default_value = float(strength)

    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].position = 0.0
    ramp.color_ramp.elements[0].color = (*horizon_color, 1.0)
    ramp.color_ramp.elements[1].position = 0.65
    ramp.color_ramp.elements[1].color = (*zenith_color, 1.0)

    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    tc = nt.nodes.new("ShaderNodeTexCoord")

    nt.links.new(tc.outputs["Generated"], sep.inputs["Vector"])
    nt.links.new(sep.outputs["Z"], ramp.inputs["Fac"])
    nt.links.new(ramp.outputs["Color"], bg.inputs["Color"])
    nt.links.new(bg.outputs["Background"], out.inputs["Surface"])


def add_area_light(
    name: str,
    *,
    location: tuple[float, float, float],
    target: tuple[float, float, float] = (0.0, 0.0, 1.0),
    energy: float = 180.0,
    size: float = 3.0,
    color: tuple[float, float, float] = (1.0, 0.98, 0.95),
    collection: str = "Lighting",
) -> Any:
    """Create an aimed Area Light pointing cleanly at `target`."""
    ldata = bpy.data.lights.new(name=name, type="AREA")
    ldata.energy = float(energy)
    ldata.size = float(size)
    ldata.color = color
    lobj = bpy.data.objects.new(name=name, object_data=ldata)
    lobj.location = Vector(location)
    direction = Vector(target) - Vector(location)
    if direction.length > 1e-4:
        lobj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
    link_to_collection(lobj, collection)
    return lobj


def setup_studio_lighting(
    *,
    target: tuple[float, float, float] = (0.0, 0.0, 1.0),
    preset: str = "daylight",
) -> list[str]:
    """Create balanced 3-point cinema lighting (key, fill, rim) plus matching world sky."""
    if preset == "scifi":
        setup_world_gradient((0.08, 0.12, 0.22), (0.02, 0.04, 0.10), strength=0.65)
        lights = [
            add_area_light("KeyLight", location=(4.5, -4.5, 5.2), target=target, energy=320, size=2.6, color=(0.88, 0.94, 1.0)),
            add_area_light("FillLight", location=(-5.0, -3.0, 3.0), target=target, energy=120, size=4.0, color=(0.35, 0.68, 1.0)),
            add_area_light("RimLight", location=(-2.0, 5.0, 4.2), target=target, energy=260, size=2.2, color=(1.0, 0.62, 0.32)),
        ]
    elif preset == "warm":
        setup_world_gradient((0.96, 0.88, 0.78), (0.58, 0.68, 0.86), strength=0.9)
        lights = [
            add_area_light("KeyLight", location=(5.0, -4.5, 5.5), target=target, energy=300, size=3.2, color=(1.0, 0.90, 0.76)),
            add_area_light("FillLight", location=(-4.8, -3.2, 3.2), target=target, energy=110, size=4.5, color=(0.76, 0.86, 1.0)),
            add_area_light("RimLight", location=(0.5, 5.2, 4.0), target=target, energy=200, size=2.5, color=(1.0, 0.95, 0.85)),
        ]
    else:
        setup_world_gradient((0.90, 0.93, 0.97), (0.56, 0.72, 0.92), strength=0.95)
        lights = [
            add_area_light("KeyLight", location=(4.8, -4.2, 5.5), target=target, energy=280, size=3.4, color=(1.0, 0.97, 0.93)),
            add_area_light("FillLight", location=(-4.5, -3.5, 3.0), target=target, energy=115, size=4.8, color=(0.82, 0.90, 1.0)),
            add_area_light("RimLight", location=(-1.5, 4.8, 4.4), target=target, energy=190, size=2.6, color=(1.0, 0.95, 0.88)),
        ]
    return [l.name for l in lights]


# ------------------------------------------------------------------ Materials
def make_pbr_material(
    name: str,
    *,
    base_color: tuple[float, float, float, float] | tuple[float, float, float] = (0.75, 0.78, 0.84, 1.0),
    metallic: float = 0.0,
    roughness: float = 0.42,
    coat_weight: float = 0.0,
    emission_color: tuple[float, float, float] | None = None,
    emission_strength: float = 0.0,
    texture_files: dict[str, str] | None = None,
    uv_scale: float = 1.0,
) -> Any:
    """Create a Blender 5.3 Principled BSDF material (optionally wired to Poly Haven PBR maps)."""
    mat = bpy.data.materials.get(name) or bpy.data.materials.new(name=name)
    nt = mat.node_tree
    nt.nodes.clear()

    out = nt.nodes.new("ShaderNodeOutputMaterial")
    out.location = (520, 0)
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.location = (200, 0)

    rgba = (*base_color, 1.0) if len(base_color) == 3 else tuple(base_color)
    bsdf.inputs["Base Color"].default_value = rgba
    bsdf.inputs["Metallic"].default_value = float(metallic)
    bsdf.inputs["Roughness"].default_value = float(roughness)
    if "Coat Weight" in bsdf.inputs and coat_weight > 0:
        bsdf.inputs["Coat Weight"].default_value = float(coat_weight)
    if emission_color and emission_strength > 0:
        if "Emission Color" in bsdf.inputs:
            bsdf.inputs["Emission Color"].default_value = (*emission_color, 1.0)
        if "Emission Strength" in bsdf.inputs:
            bsdf.inputs["Emission Strength"].default_value = float(emission_strength)

    if texture_files:
        tc = nt.nodes.new("ShaderNodeTexCoord")
        tc.location = (-720, 0)
        mp = nt.nodes.new("ShaderNodeMapping")
        mp.location = (-500, 0)
        mp.inputs["Scale"].default_value = (uv_scale, uv_scale, uv_scale)
        nt.links.new(tc.outputs["UV"], mp.inputs["Vector"])

        if texture_files.get("base_color") and Path(texture_files["base_color"]).is_file():
            tex = nt.nodes.new("ShaderNodeTexImage")
            tex.location = (-220, 260)
            tex.image = bpy.data.images.load(texture_files["base_color"], check_existing=True)
            nt.links.new(mp.outputs["Vector"], tex.inputs["Vector"])
            nt.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])

        if texture_files.get("roughness") and Path(texture_files["roughness"]).is_file():
            tex = nt.nodes.new("ShaderNodeTexImage")
            tex.location = (-220, 0)
            tex.image = bpy.data.images.load(texture_files["roughness"], check_existing=True)
            tex.image.colorspace_settings.name = "Non-Color"
            nt.links.new(mp.outputs["Vector"], tex.inputs["Vector"])
            nt.links.new(tex.outputs["Color"], bsdf.inputs["Roughness"])

        if texture_files.get("normal") and Path(texture_files["normal"]).is_file():
            tex = nt.nodes.new("ShaderNodeTexImage")
            tex.location = (-220, -260)
            tex.image = bpy.data.images.load(texture_files["normal"], check_existing=True)
            tex.image.colorspace_settings.name = "Non-Color"
            nmap = nt.nodes.new("ShaderNodeNormalMap")
            nmap.location = (20, -240)
            nt.links.new(mp.outputs["Vector"], tex.inputs["Vector"])
            nt.links.new(tex.outputs["Color"], nmap.inputs["Color"])
            nt.links.new(nmap.outputs["Normal"], bsdf.inputs["Normal"])

    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    return mat


def assign_material(obj: Any, mat: Any) -> None:
    if obj.data is None or not hasattr(obj.data, "materials"):
        return
    if len(obj.data.materials) == 0:
        obj.data.materials.append(mat)
    else:
        obj.data.materials[0] = mat


def shade_smooth_with_bevel(obj: Any, bevel_width: float = 0.02, segments: int = 3, subdiv: int = 0) -> None:
    """Apply clean bevel + smooth shading so hard-surface models catch realistic specular highlights."""
    if obj.type != "MESH":
        return
    if bevel_width > 0:
        bev = obj.modifiers.new(name="Bevel", type="BEVEL")
        bev.width = float(bevel_width)
        bev.segments = int(segments)
        bev.limit_method = "ANGLE"
    if subdiv > 0:
        sd = obj.modifiers.new(name="Subsurf", type="SUBSURF")
        sd.levels = int(subdiv)
        sd.render_levels = int(subdiv)
    for poly in obj.data.polygons:
        poly.use_smooth = True


# ------------------------------------------------------- Blender 5.3 Animations
def get_action_fcurves(action: Any) -> list[Any]:
    """Blender 5.3-safe F-Curve collector (handles Slotted/Layered Actions AND legacy 4.x)."""
    if action is None:
        return []
    if hasattr(action, "fcurves"):
        return list(action.fcurves)
    fcurves: list[Any] = []
    if hasattr(action, "layers"):
        for layer in action.layers:
            for strip in getattr(layer, "strips", []):
                if hasattr(strip, "channelbags"):
                    for cb in strip.channelbags:
                        fcurves.extend(list(cb.fcurves))
                elif hasattr(strip, "fcurves"):
                    fcurves.extend(list(strip.fcurves))
    return fcurves


def set_interpolation_smooth(obj: Any, interpolation: str = "BEZIER") -> int:
    """Set interpolation on all keyframes of an object (Blender 5.3 Slotted-Action safe)."""
    if not obj or not obj.animation_data or not obj.animation_data.action:
        return 0
    count = 0
    for fc in get_action_fcurves(obj.animation_data.action):
        for kp in fc.keyframe_points:
            kp.interpolation = interpolation
            count += 1
    return count


def keyframe_transform(
    obj: Any,
    frame: int,
    *,
    location: tuple[float, float, float] | None = None,
    rotation_deg: tuple[float, float, float] | None = None,
    scale: tuple[float, float, float] | None = None,
) -> None:
    """Insert clean location/rotation/scale keyframes on an Object or PoseBone."""
    if location is not None:
        obj.location = Vector(location)
        obj.keyframe_insert(data_path="location", frame=int(frame))
    if rotation_deg is not None:
        if hasattr(obj, "rotation_mode") and obj.rotation_mode == "QUATERNION":
            obj.rotation_mode = "XYZ"
        obj.rotation_euler = Euler(tuple(math.radians(a) for a in rotation_deg), "XYZ")
        obj.keyframe_insert(data_path="rotation_euler", frame=int(frame))
    if scale is not None:
        obj.scale = Vector(scale)
        obj.keyframe_insert(data_path="scale", frame=int(frame))


# -------------------------------------------------------- Articulated Rigging
def create_articulated_rig(
    name: str,
    bones_spec: list[dict[str, Any]],
    *,
    collection: str = "Characters",
) -> Any:
    """Create a clean hierarchical Armature with optional bone rotation limits.

    bones_spec item example:
      {"name": "Root", "head": [0, 0, 0], "tail": [0, 0, 0.4], "parent": None}
      {"name": "Torso", "head": [0, 0, 0.4], "tail": [0, 0, 1.1], "parent": "Root", "connected": True}
    """
    arm_data = bpy.data.armatures.new(name=f"{name}_Data")
    arm_data.display_type = "OCTAHEDRAL"
    arm_obj = bpy.data.objects.new(name=name, object_data=arm_data)
    link_to_collection(arm_obj, collection)

    bpy.context.view_layer.objects.active = arm_obj
    arm_obj.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    edit_bones = arm_data.edit_bones
    created: dict[str, Any] = {}
    for spec in bones_spec:
        bname = str(spec["name"])
        eb = edit_bones.new(bname)
        eb.head = Vector(spec["head"])
        eb.tail = Vector(spec["tail"])
        if (eb.tail - eb.head).length < 1e-4:
            eb.tail = eb.head + Vector((0.0, 0.0, 0.2))
        if spec.get("roll") is not None:
            eb.roll = math.radians(float(spec["roll"]))
        created[bname] = eb

    for spec in bones_spec:
        pname = spec.get("parent")
        if pname and pname in created:
            eb = created[str(spec["name"])]
            eb.parent = created[str(pname)]
            eb.use_connect = bool(spec.get("connected", False))

    bpy.ops.object.mode_set(mode="POSE")
    for spec in bones_spec:
        pb = arm_obj.pose.bones.get(str(spec["name"]))
        if not pb:
            continue
        pb.rotation_mode = "XYZ"
        limits = spec.get("limit_rotation_deg")
        if isinstance(limits, dict):
            con = pb.constraints.new(type="LIMIT_ROTATION")
            con.owner_space = "LOCAL"
            for axis, attr_use, attr_min, attr_max in (
                ("x", "use_limit_x", "min_x", "max_x"),
                ("y", "use_limit_y", "min_y", "max_y"),
                ("z", "use_limit_z", "min_z", "max_z"),
            ):
                if axis in limits and isinstance(limits[axis], (list, tuple)) and len(limits[axis]) == 2:
                    setattr(con, attr_use, True)
                    setattr(con, attr_min, math.radians(float(limits[axis][0])))
                    setattr(con, attr_max, math.radians(float(limits[axis][1])))

    bpy.ops.object.mode_set(mode="OBJECT")
    return arm_obj


def parent_object_to_bone(mesh_obj: Any, armature_obj: Any, bone_name: str) -> None:
    """Zero-clipping rigid bone parenting preserving the mesh's world-space transform."""
    bone = armature_obj.data.bones.get(bone_name)
    if bone is None:
        raise ValueError(f"Bone {bone_name!r} not found in armature {armature_obj.name!r}")
    world_mat = mesh_obj.matrix_world.copy()
    mesh_obj.parent = armature_obj
    mesh_obj.parent_type = "BONE"
    mesh_obj.parent_bone = bone_name
    mesh_obj.matrix_world = world_mat


def keyframe_pose_bone(
    armature_obj: Any,
    bone_name: str,
    frame: int,
    *,
    location: tuple[float, float, float] | None = None,
    rotation_deg: tuple[float, float, float] | None = None,
    scale: tuple[float, float, float] | None = None,
) -> None:
    """Keyframe a pose bone cleanly in XYZ Euler space (Blender 5.3 compatible)."""
    pb = armature_obj.pose.bones.get(bone_name)
    if pb is None:
        raise ValueError(f"Pose bone {bone_name!r} not found in {armature_obj.name!r}")
    pb.rotation_mode = "XYZ"
    if location is not None:
        pb.location = Vector(location)
        pb.keyframe_insert(data_path="location", frame=int(frame))
    if rotation_deg is not None:
        pb.rotation_euler = Euler(tuple(math.radians(a) for a in rotation_deg), "XYZ")
        pb.keyframe_insert(data_path="rotation_euler", frame=int(frame))
    if scale is not None:
        pb.scale = Vector(scale)
        pb.keyframe_insert(data_path="scale", frame=int(frame))


# --------------------------------------------------------------- Camera Rigs
def setup_camera_rig(
    name: str = "MainCamera",
    *,
    location: tuple[float, float, float] = (4.0, -5.5, 2.4),
    target: tuple[float, float, float] = (0.0, 0.0, 1.0),
    lens_mm: float = 42.0,
    dof_fstop: float | None = None,
    set_active: bool = True,
    collection: str = "Cameras",
) -> tuple[Any, Any]:
    """Create a camera + Track-To target empty for effortless, drift-free cinematic framing."""
    target_empty = bpy.data.objects.new(name=f"{name}_Target", object_data=None)
    target_empty.empty_display_type = "PLAIN_AXES"
    target_empty.empty_display_size = 0.25
    target_empty.location = Vector(target)
    link_to_collection(target_empty, collection)

    cam_data = bpy.data.cameras.new(name=f"{name}_Data")
    cam_data.lens = float(lens_mm)
    cam_data.clip_start = 0.05
    cam_data.clip_end = 500.0
    if dof_fstop is not None:
        cam_data.dof.use_dof = True
        cam_data.dof.focus_object = target_empty
        cam_data.dof.aperture_fstop = float(dof_fstop)

    cam_obj = bpy.data.objects.new(name=name, object_data=cam_data)
    cam_obj.location = Vector(location)
    con = cam_obj.constraints.new(type="TRACK_TO")
    con.target = target_empty
    con.track_axis = "TRACK_NEGATIVE_Z"
    con.up_axis = "UP_Y"
    link_to_collection(cam_obj, collection)

    if set_active:
        bpy.context.scene.camera = cam_obj
    return cam_obj, target_empty


def animate_camera_arc(
    cam_obj: Any,
    *,
    center: tuple[float, float, float],
    radius: float,
    z_start: float,
    z_end: float,
    angle_start_deg: float,
    angle_end_deg: float,
    frame_start: int,
    frame_end: int,
    steps: int = 8,
) -> None:
    """Animate a smooth orbital / dolly camera arc around `center`."""
    cx, cy, _ = center
    steps = max(2, int(steps))
    for i in range(steps + 1):
        t = i / float(steps)
        # Smoothstep ease-in-out
        te = t * t * (3.0 - 2.0 * t)
        frame = int(round(frame_start + (frame_end - frame_start) * t))
        ang = math.radians(angle_start_deg + (angle_end_deg - angle_start_deg) * te)
        z = z_start + (z_end - z_start) * te
        cam_obj.location = Vector((cx + radius * math.cos(ang), cy + radius * math.sin(ang), z))
        cam_obj.keyframe_insert(data_path="location", frame=frame)
    set_interpolation_smooth(cam_obj, "BEZIER")


def bind_camera_marker(cam_obj: Any, frame: int, marker_name: str = "") -> None:
    """Bind a camera to a Blender Timeline Marker for multi-camera shot switching."""
    scene = bpy.context.scene
    m = scene.timeline_markers.new(marker_name or f"Cut_{frame}", frame=int(frame))
    m.camera = cam_obj


# ------------------------------------------------------- Audio-Driven Lip/Glow
def apply_audio_envelope_to_bone(
    armature_obj: Any,
    bone_name: str,
    envelope_json_path: str | Path,
    *,
    start_frame: int = 1,
    axis: str = "x",
    base_deg: float = 0.0,
    max_deg: float = 22.0,
) -> int:
    """Bake per-frame Qwen3-TTS audio loudness envelope into jaw/head pose bone keyframes."""
    data = json.loads(Path(envelope_json_path).read_text(encoding="utf-8"))
    env = data.get("envelope") if isinstance(data, dict) else data
    if not isinstance(env, list):
        return 0
    pb = armature_obj.pose.bones.get(bone_name)
    if pb is None:
        return 0
    pb.rotation_mode = "XYZ"
    axis_idx = {"x": 0, "y": 1, "z": 2}.get(axis.lower(), 0)
    count = 0
    for i, amp in enumerate(env):
        frame = int(start_frame) + i
        deg = base_deg + float(amp) * max_deg
        euler = [0.0, 0.0, 0.0]
        euler[axis_idx] = math.radians(deg)
        pb.rotation_euler = Euler(tuple(euler), "XYZ")
        pb.keyframe_insert(data_path="rotation_euler", frame=frame)
        count += 1
    return count


def apply_audio_envelope_to_emission(
    mat_name: str,
    envelope_json_path: str | Path,
    *,
    start_frame: int = 1,
    base_strength: float = 1.5,
    peak_boost: float = 6.0,
) -> int:
    """Bake Qwen3-TTS loudness envelope into a material's Principled BSDF Emission Strength."""
    mat = bpy.data.materials.get(mat_name)
    if not mat or not mat.node_tree:
        return 0
    bsdf = next((n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
    if not bsdf or "Emission Strength" not in bsdf.inputs:
        return 0
    data = json.loads(Path(envelope_json_path).read_text(encoding="utf-8"))
    env = data.get("envelope") if isinstance(data, dict) else data
    if not isinstance(env, list):
        return 0
    inp = bsdf.inputs["Emission Strength"]
    count = 0
    for i, amp in enumerate(env):
        frame = int(start_frame) + i
        inp.default_value = float(base_strength) + float(amp) * float(peak_boost)
        inp.keyframe_insert(data_path="default_value", frame=frame)
        count += 1
    return count
