"""Virtual Production 2.5D Studio Set Builder for Blender 5.3 (Cycles Metal + EEVEE).

Replaces primitive cube rooms with:
- Photorealistic 4K AI-generated virtual studio backdrop mapped onto a curved LED cyclorama wall
- Matched CC0 Poly Haven 4K Studio HDRI for true physical IBL reflections & ambient fill
- 3-point softbox portrait lighting tuned for realistic eye cornea catchlights & hair rim light
- High-detail beveled PBR foreground presenter desk + floating brushed-metal studio monitor (`display_01`)
- Physical portrait cinema camera (50mm lens + Depth of Field f/2.4 locked onto the avatar's eyes)
- Apple Silicon Metal GPU Cycles + OpenImageDenoise + AgX color management (or vibrant EEVEE for VRM anime)
"""
from __future__ import annotations

import math
import sys
from pathlib import Path
from typing import Any

import bpy
from mathutils import Euler, Vector

_BLENDER_ORCH_DIR = Path(__file__).resolve().parent.parent / "blender_orchestration"
if str(_BLENDER_ORCH_DIR) not in sys.path:
    sys.path.insert(0, str(_BLENDER_ORCH_DIR))

import reelduct_bpy_kit as rk  # type: ignore[import-not-found]


# Curated 4K photorealistic empty-studio prompts (ZERO people, clean eye-level 50mm lens perspective)
VIRTUAL_STUDIO_BACKDROP_PROMPTS: dict[str, str] = {
    "tech_studio": (
        "Photorealistic architectural photograph of an empty modern high-end technology broadcast studio interior, "
        "no people, no presenter, eye-level 50mm camera perspective, dark walnut vertical acoustic wood slat wall "
        "with subtle warm amber and soft cyan LED architectural strip accents, sleek brushed dark slate concrete panels, "
        "soft blurred glass control room lights in the far distance, professional film studio lighting, natural optical "
        "bokeh depth of field f/2.0, ultra crisp clean luxury tech channel aesthetic, 8k broadcast photography"
    ),
    "warm_office": (
        "Photorealistic architectural interior photograph of an empty warm luxury modern study and creative executive office, "
        "no people, no presenter, eye-level 50mm camera perspective, natural oak floor-to-ceiling bookshelves filled with "
        "curated art books and ceramic accents, lush fiddle-leaf fig indoor plant in a travertine planter on the side, "
        "warm afternoon golden sunlight streaming through sheer linen curtains, glowing brass designer table lamp, "
        "soft natural optical bokeh depth of field f/2.0, cozy editorial magazine photography, 8k real camera look"
    ),
    "minimal_stage": (
        "Photorealistic architectural photograph of an empty ultra-clean Apple keynote style minimalist studio stage, "
        "no people, no presenter, eye-level 50mm camera perspective, smooth curved architectural matte alabaster and soft "
        "slate-blue gradient cyclorama wall, subtle recessed linear warm-white ceiling coves, gentle soft volumetric light "
        "falloff, refined contemporary museum gallery atmosphere, natural optical bokeh depth of field f/2.0, 8k photography"
    ),
}

STUDIO_LIGHTING_PRESETS: dict[str, dict[str, Any]] = {
    "tech_studio": {
        "hdri_candidates": ("tech_studio.exr", "tech_studio.hdr", "studio_small_09.exr"),
        "hdri_strength": 0.62,
        "backdrop_strength": 0.92,
        "key_color": (1.0, 0.95, 0.90),
        "key_energy": 85.0,
        "fill_color": (0.76, 0.88, 1.0),
        "fill_energy": 28.0,
        "rim_color": (0.62, 0.86, 1.0),
        "rim_energy": 115.0,
        "desk_wood": (0.10, 0.08, 0.07),
        "desk_metal": (0.28, 0.30, 0.34),
    },
    "warm_office": {
        "hdri_candidates": ("warm_office.exr", "warm_office.hdr", "brown_photostudio_02.exr"),
        "hdri_strength": 0.68,
        "backdrop_strength": 0.96,
        "key_color": (1.0, 0.92, 0.82),
        "key_energy": 90.0,
        "fill_color": (0.94, 0.95, 1.0),
        "fill_energy": 30.0,
        "rim_color": (1.0, 0.86, 0.68),
        "rim_energy": 110.0,
        "desk_wood": (0.22, 0.14, 0.08),
        "desk_metal": (0.58, 0.46, 0.28),
    },
    "minimal_stage": {
        "hdri_candidates": ("minimal_stage.exr", "minimal_stage.hdr", "photo_studio_loft_hall.exr"),
        "hdri_strength": 0.72,
        "backdrop_strength": 0.98,
        "key_color": (1.0, 0.97, 0.94),
        "key_energy": 88.0,
        "fill_color": (0.88, 0.93, 1.0),
        "fill_energy": 34.0,
        "rim_color": (0.95, 0.97, 1.0),
        "rim_energy": 105.0,
        "desk_wood": (0.76, 0.75, 0.73),
        "desk_metal": (0.72, 0.74, 0.78),
    },
}


def configure_digital_human_render(
    *,
    width: int = 1280,
    height: int = 720,
    fps: int = 24,
    engine: str = "CYCLES",
    samples: int = 28,
    stylized_vrm: bool = False,
) -> dict[str, Any]:
    """Configure Blender 5.3 Apple Metal GPU Cycles (OIDN + AgX) or vibrant EEVEE for digital humans."""
    rk.setup_scene(width=width, height=height, fps=fps, engine=engine, samples=samples)
    scene = bpy.context.scene

    # Tune bounces & OIDN for realistic SSS skin, glossy eye corneas, and fast Metal GPU renders
    if scene.render.engine == "CYCLES":
        scene.cycles.use_denoising = True
        if hasattr(scene.cycles, "denoiser"):
            try:
                scene.cycles.denoiser = "OPENIMAGEDENOISE"
            except Exception:
                pass
        if hasattr(scene.cycles, "denoising_input_passes"):
            try:
                scene.cycles.denoising_input_passes = "RGB_ALBEDO_NORMAL"
            except Exception:
                pass
        scene.cycles.use_adaptive_sampling = True
        scene.cycles.adaptive_threshold = 0.025
        scene.cycles.max_bounces = 6
        scene.cycles.diffuse_bounces = 3
        scene.cycles.glossy_bounces = 3
        scene.cycles.transmission_bounces = 4
        scene.cycles.transparent_max_bounces = 8  # Critical for layered Hair Cards alpha!
        scene.cycles.sample_clamp_indirect = 8.0
    else:
        if hasattr(scene.eevee, "taa_render_samples"):
            scene.eevee.taa_render_samples = max(16, samples)
        if hasattr(scene.eevee, "use_gtao"):
            scene.eevee.use_gtao = True
        if hasattr(scene.eevee, "use_raytracing"):
            try:
                scene.eevee.use_raytracing = True
            except Exception:
                pass

    # Color management: AgX Medium High Contrast for realistic skin; AgX Punchy or Standard for anime VRM
    try:
        scene.view_settings.view_transform = "AgX"
        scene.view_settings.look = "AgX - Base Contrast" if stylized_vrm else "AgX - Medium High Contrast"
        scene.view_settings.exposure = 0.04 if stylized_vrm else -0.08
    except Exception:
        scene.view_settings.view_transform = "Standard"

    return {
        "engine": scene.render.engine,
        "resolution": [width, height],
        "fps": fps,
        "samples": samples,
        "view_transform": scene.view_settings.view_transform,
    }


def _find_hdri_file(hdri_dir: Path, template: str) -> Path | None:
    preset = STUDIO_LIGHTING_PRESETS.get(template, STUDIO_LIGHTING_PRESETS["tech_studio"])
    for cand in preset["hdri_candidates"]:
        p = hdri_dir / cand
        if p.is_file() and p.stat().st_size > 10_000:
            return p
    if hdri_dir.is_dir():
        for ext in ("*.exr", "*.hdr"):
            found = sorted(hdri_dir.glob(ext))
            if found:
                return found[0]
    return None


def _setup_world_hdri_with_camera_isolation(hdri_path: Path | None, *, strength: float = 0.9, rotation_z_deg: float = 20.0) -> str:
    """Attach Poly Haven 4K Studio HDRI to World for realistic IBL reflections & ambient fill."""
    scene = bpy.context.scene
    if scene.world is None:
        scene.world = bpy.data.worlds.new("StudioWorld")
    world = scene.world
    world.use_nodes = True
    nt = world.node_tree
    nt.nodes.clear()

    out = nt.nodes.new("ShaderNodeOutputWorld")
    out.location = (620, 0)

    if hdri_path and hdri_path.is_file():
        tex_coord = nt.nodes.new("ShaderNodeTexCoord")
        tex_coord.location = (-520, 0)
        mapping = nt.nodes.new("ShaderNodeMapping")
        mapping.location = (-320, 0)
        mapping.inputs["Rotation"].default_value = (0.0, 0.0, math.radians(rotation_z_deg))
        env = nt.nodes.new("ShaderNodeTexEnvironment")
        env.location = (-80, 0)
        env.image = bpy.data.images.load(str(hdri_path), check_existing=True)

        bg = nt.nodes.new("ShaderNodeBackground")
        bg.location = (240, 0)
        bg.inputs["Strength"].default_value = float(strength)

        nt.links.new(tex_coord.outputs["Generated"], mapping.inputs["Vector"])
        nt.links.new(mapping.outputs["Vector"], env.inputs["Vector"])
        nt.links.new(env.outputs["Color"], bg.inputs["Color"])
        nt.links.new(bg.outputs["Background"], out.inputs["Surface"])
        return str(hdri_path)

    bg = nt.nodes.new("ShaderNodeBackground")
    bg.inputs["Color"].default_value = (0.14, 0.16, 0.20, 1.0)
    bg.inputs["Strength"].default_value = float(strength)
    nt.links.new(bg.outputs["Background"], out.inputs["Surface"])
    return "fallback_world"


def _build_curved_backdrop_wall(
    backdrop_image_path: Path,
    *,
    collection_name: str = "StudioScene",
    strength: float = 0.95,
    center_z: float = 1.48,
    distance_y: float = 2.65,
    width_m: float = 6.2,
    height_m: float = 3.5,
    curve_depth: float = 0.45,
) -> str:
    """Create a smooth slightly curved Virtual-Production LED cyclorama displaying the 4K studio backdrop."""
    old = bpy.data.objects.get("Studio_Backdrop_Cyclorama")
    if old is not None:
        bpy.data.objects.remove(old, do_unlink=True)

    segs_x = 24
    verts: list[tuple[float, float, float]] = []
    faces: list[tuple[int, int, int, int]] = []
    uvs_per_vert: list[tuple[float, float]] = []

    z_bot = center_z - height_m * 0.5
    z_top = center_z + height_m * 0.5
    for i in range(segs_x + 1):
        u = i / float(segs_x)
        x = (u - 0.5) * width_m
        # Gentle concave parabolic wrap toward the camera at the edges
        norm_x = (u - 0.5) * 2.0
        y = distance_y - curve_depth * (norm_x * norm_x)
        verts.append((x, y, z_bot))
        verts.append((x, y, z_top))
        uvs_per_vert.append((u, 0.0))
        uvs_per_vert.append((u, 1.0))

    for i in range(segs_x):
        v0 = i * 2
        v1 = v0 + 1
        v2 = v0 + 3
        v3 = v0 + 2
        # Winding facing -Y (toward camera)
        faces.append((v0, v3, v2, v1))

    mesh = bpy.data.meshes.new("Studio_Backdrop_Cyclorama_Mesh")
    mesh.from_pydata(verts, [], faces)
    mesh.update()

    uv_layer = mesh.uv_layers.new(name="UVMap")
    for poly in mesh.polygons:
        for li in poly.loop_indices:
            vi = mesh.loops[li].vertex_index
            uv_layer.data[li].uv = uvs_per_vert[vi]
    for poly in mesh.polygons:
        poly.use_smooth = True

    obj = bpy.data.objects.new("Studio_Backdrop_Cyclorama", mesh)
    rk.link_to_collection(obj, collection_name)

    # Light-Path isolated emission material: crisp photorealistic backdrop to camera, soft subtle bounce to avatar
    mat = bpy.data.materials.new(name="Mat_Studio_Backdrop_4K")
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()

    out = nt.nodes.new("ShaderNodeOutputMaterial")
    out.location = (620, 0)
    lp = nt.nodes.new("ShaderNodeLightPath")
    lp.location = (80, 240)
    mix = nt.nodes.new("ShaderNodeMixShader")
    mix.location = (380, 0)

    tex = nt.nodes.new("ShaderNodeTexImage")
    tex.location = (-360, 0)
    img = bpy.data.images.load(str(backdrop_image_path.resolve()), check_existing=True)
    tex.image = img
    tex.extension = "EXTEND"

    em_cam = nt.nodes.new("ShaderNodeEmission")
    em_cam.location = (80, 40)
    em_cam.inputs["Strength"].default_value = float(strength)

    em_bounce = nt.nodes.new("ShaderNodeEmission")
    em_bounce.location = (80, -140)
    em_bounce.inputs["Strength"].default_value = float(strength) * 0.22

    nt.links.new(tex.outputs["Color"], em_cam.inputs["Color"])
    nt.links.new(tex.outputs["Color"], em_bounce.inputs["Color"])
    nt.links.new(lp.outputs["Is Camera Ray"], mix.inputs["Fac"])
    nt.links.new(em_bounce.outputs["Emission"], mix.inputs[1])
    nt.links.new(em_cam.outputs["Emission"], mix.inputs[2])
    nt.links.new(mix.outputs["Shader"], out.inputs["Surface"])

    obj.data.materials.append(mat)
    # Disable shadow casting on the backdrop cyclorama so rim light passes cleanly from behind
    if hasattr(obj, "visible_shadow"):
        obj.visible_shadow = False
    return obj.name


def _build_foreground_desk(
    *,
    collection_name: str = "StudioScene",
    desk_top_z: float = 0.88,
    wood_rgb: tuple[float, float, float] = (0.14, 0.10, 0.08),
    metal_rgb: tuple[float, float, float] = (0.35, 0.37, 0.42),
) -> str:
    """Create a sleek beveled foreground broadcast desk to ground half-body presenter shots in 3D space."""
    for name in ("Studio_Desk_Top", "Studio_Desk_Trim", "Studio_Desk_Base"):
        old = bpy.data.objects.get(name)
        if old is not None:
            bpy.data.objects.remove(old, do_unlink=True)

    # Procedural fine-grained wood PBR material (subtle grain variation, realistic satin clearcoat)
    wood_mat = bpy.data.materials.new("Mat_Studio_Desk_Wood")
    wood_mat.use_nodes = True
    nt = wood_mat.node_tree
    bsdf = next(n for n in nt.nodes if n.type == "BSDF_PRINCIPLED")
    tex_coord = nt.nodes.new("ShaderNodeTexCoord")
    mapping = nt.nodes.new("ShaderNodeMapping")
    mapping.inputs["Scale"].default_value = (1.5, 10.0, 2.0)
    noise = nt.nodes.new("ShaderNodeTexNoise")
    noise.inputs["Scale"].default_value = 9.0
    noise.inputs["Detail"].default_value = 6.0
    noise.inputs["Roughness"].default_value = 0.58
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].color = (wood_rgb[0] * 0.72, wood_rgb[1] * 0.72, wood_rgb[2] * 0.72, 1.0)
    ramp.color_ramp.elements[1].color = (min(1.0, wood_rgb[0] * 1.25), min(1.0, wood_rgb[1] * 1.25), min(1.0, wood_rgb[2] * 1.25), 1.0)
    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.04
    nt.links.new(tex_coord.outputs["Object"], mapping.inputs["Vector"])
    nt.links.new(mapping.outputs["Vector"], noise.inputs["Vector"])
    nt.links.new(noise.outputs["Fac"], ramp.inputs["Fac"])
    nt.links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])
    nt.links.new(noise.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    bsdf.inputs["Roughness"].default_value = 0.34
    if "Coat Weight" in bsdf.inputs:
        bsdf.inputs["Coat Weight"].default_value = 0.35
        bsdf.inputs["Coat Roughness"].default_value = 0.14

    metal_mat = rk.make_pbr_material("Mat_Studio_Desk_Metal", base_color=metal_rgb, metallic=0.88, roughness=0.26)

    bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0.0, -0.58, desk_top_z - 0.025))
    top = bpy.context.active_object
    top.name = "Studio_Desk_Top"
    top.scale = (2.15, 0.56, 0.05)
    bpy.ops.object.transform_apply(scale=True)
    rk.shade_smooth_with_bevel(top, bevel_width=0.012, segments=3)
    rk.assign_material(top, wood_mat)
    rk.link_to_collection(top, collection_name)

    bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0.0, -0.86, desk_top_z - 0.025))
    trim = bpy.context.active_object
    trim.name = "Studio_Desk_Trim"
    trim.scale = (2.16, 0.014, 0.016)
    bpy.ops.object.transform_apply(scale=True)
    rk.assign_material(trim, metal_mat)
    rk.link_to_collection(trim, collection_name)

    return top.name


def build_virtual_production_studio(
    *,
    template: str = "tech_studio",
    backdrop_image_path: str | Path = "",
    hdri_dir: str | Path = "",
    avatar_head_z: float = 1.54,
    avatar_x: float = 0.24,
    render_engine: str = "CYCLES",
    width: int = 1280,
    height: int = 720,
    fps: int = 24,
    samples: int = 28,
    stylized_vrm: bool = False,
    include_desk: bool = False,
    collection_name: str = "StudioScene",
) -> dict[str, Any]:
    """Assemble a broadcast-grade 2.5D Virtual Production studio around the presenter avatar."""
    preset = STUDIO_LIGHTING_PRESETS.get(template, STUDIO_LIGHTING_PRESETS["tech_studio"])
    rk.ensure_collection(collection_name)

    # Remove old studio lights/backdrop cleanly so re-runs stay idempotent
    for obj in list(bpy.data.objects):
        if obj.name.startswith(("Studio_", "KeyLight", "FillLight", "RimLight")):
            bpy.data.objects.remove(obj, do_unlink=True)

    render_info = configure_digital_human_render(
        width=width,
        height=height,
        fps=fps,
        engine=render_engine,
        samples=samples,
        stylized_vrm=stylized_vrm,
    )

    # 1. Poly Haven 4K Studio HDRI IBL
    h_dir = Path(hdri_dir).expanduser().resolve() if hdri_dir else (Path.home() / "Reelduct" / "cache" / "hdri")
    hdri_file = _find_hdri_file(h_dir, template)
    hdri_used = _setup_world_hdri_with_camera_isolation(
        hdri_file,
        strength=float(preset["hdri_strength"]) * (0.78 if stylized_vrm else 1.0),
        rotation_z_deg=25.0,
    )

    # 2. Curved 4K Photorealistic Virtual Studio Backdrop Cyclorama
    bg_path = Path(backdrop_image_path).expanduser().resolve() if backdrop_image_path else None
    backdrop_obj = ""
    if bg_path and bg_path.is_file():
        backdrop_obj = _build_curved_backdrop_wall(
            bg_path,
            collection_name=collection_name,
            strength=float(preset["backdrop_strength"]),
            center_z=avatar_head_z - 0.08,
            distance_y=2.85,
            width_m=6.6,
            height_m=3.75,
        )

    # 3. 3-Point Portrait Softboxes (specifically placed for clear eye cornea catchlights + hair rim)
    target = (avatar_x, 0.0, avatar_head_z - 0.04)
    key_scale = 0.65 if stylized_vrm else 1.0
    key = rk.add_area_light(
        "Studio_KeyLight",
        location=(avatar_x + 1.55, -2.15, avatar_head_z + 0.65),
        target=target,
        energy=float(preset["key_energy"]) * key_scale,
        size=1.35,
        color=preset["key_color"],
        collection=collection_name,
    )
    fill = rk.add_area_light(
        "Studio_FillLight",
        location=(avatar_x - 1.85, -1.95, avatar_head_z + 0.25),
        target=target,
        energy=float(preset["fill_energy"]) * key_scale,
        size=2.1,
        color=preset["fill_color"],
        collection=collection_name,
    )
    rim = rk.add_area_light(
        "Studio_RimLight",
        location=(avatar_x - 1.05, 1.35, avatar_head_z + 0.78),
        target=(avatar_x, 0.0, avatar_head_z + 0.02),
        energy=float(preset["rim_energy"]) * key_scale,
        size=1.15,
        color=preset["rim_color"],
        collection=collection_name,
    )

    desk_name = ""
    if include_desk:
        desk_name = _build_foreground_desk(
            collection_name=collection_name,
            desk_top_z=max(0.72, avatar_head_z - 0.64),
            wood_rgb=preset["desk_wood"],
            metal_rgb=preset["desk_metal"],
        )

    # 4. Physical 52mm Broadcast Portrait Camera (f/8.0 deep studio focus: razor-sharp avatar + LED display,
    #    while the 4K virtual studio cyclorama behind already carries natural optical f/2.0 bokeh!)
    focus_empty = bpy.data.objects.get("Studio_Focus_Eyes")
    if focus_empty is None:
        focus_empty = bpy.data.objects.new("Studio_Focus_Eyes", None)
        focus_empty.empty_display_type = "SPHERE"
        focus_empty.empty_display_size = 0.05
        rk.link_to_collection(focus_empty, collection_name)
    focus_empty.location = Vector((avatar_x, -0.06, avatar_head_z))

    cam_obj = bpy.data.objects.get("DH_Cam_Main")
    cam_loc = (0.0, -2.05, avatar_head_z - 0.10)
    cam_tgt = (0.0, 0.0, avatar_head_z - 0.14)
    if cam_obj is None:
        cam_obj, _ = rk.setup_camera_rig(
            "DH_Cam_Main",
            location=cam_loc,
            target=cam_tgt,
            lens_mm=52.0,
            dof_fstop=8.0,
            collection=collection_name,
        )
    else:
        cam_obj.location = Vector(cam_loc)
        cam_obj.data.lens = 52.0
    cam_obj.data.dof.use_dof = True
    cam_obj.data.dof.focus_object = focus_empty
    cam_obj.data.dof.aperture_fstop = 8.0
    bpy.context.scene.camera = cam_obj

    return {
        "template": template,
        "backdrop_object": backdrop_obj,
        "backdrop_path": str(bg_path) if bg_path and bg_path.is_file() else "",
        "hdri": hdri_used,
        "lights": [key.name, fill.name, rim.name],
        "desk": desk_name,
        "camera": cam_obj.name,
        "render": render_info,
    }
