"""True 3D Music-Reactive Dance Stage Builder & Beat Multi-Cam Director for Blender 5.3.

Builds 3 broadcast-grade 3D concert/MV stages tailored for stylized VRM/PMX virtual idols under
Apple Silicon Metal EEVEE (fast vibrant output + Raytracing reflections + 5.3 Compositor Fog Glow):
  - `cyber_neon_stage`     : Glossy obsidian reflective floor + cyan/magenta neon light pillars + volumetric spotlights
  - `golden_cabaret_stage` : Warm gold circular stage + crimson velvet backdrop + warm golden bokeh rim lighting
  - `kpop_white_cyc`       : Bright curved glossy white cyclorama + pastel accent light bars (highlights fashion outfits)

Includes BPM-synced multi-camera timeline markers (`beat_auto`, `orbit_full`, `front_idol`) and
subtle bass-beat-driven rim light pulses.
"""
from __future__ import annotations

import math
import sys
from pathlib import Path
from typing import Any

import bpy
from mathutils import Euler, Vector

_BO_DIR = str(Path(__file__).resolve().parent.parent / "blender_orchestration")
if _BO_DIR not in sys.path:
    sys.path.insert(0, _BO_DIR)

import reelduct_bpy_kit as rk  # noqa: E402


STAGE_COL = "DanceStage"


def _clear_stage_collection() -> None:
    col = bpy.data.collections.get(STAGE_COL)
    if col is not None:
        for obj in list(col.objects):
            bpy.data.objects.remove(obj, do_unlink=True)
        bpy.data.collections.remove(col)
    # Remove previous dance cameras & markers
    for obj in list(bpy.data.objects):
        if obj.name.startswith("DCAM_") or obj.name.startswith("DTGT_"):
            bpy.data.objects.remove(obj, do_unlink=True)
    bpy.context.scene.timeline_markers.clear()


def _configure_dance_eevee_render(
    *,
    width: int,
    height: int,
    fps: int,
    engine: str = "EEVEE",
    samples: int = 24,
    glare_strength: float = 0.22,
) -> None:
    rk.setup_scene(width=width, height=height, fps=fps, engine=engine, samples=samples, use_metal=True)
    scene = bpy.context.scene
    if scene.render.engine == "BLENDER_EEVEE":
        if hasattr(scene.eevee, "taa_render_samples"):
            scene.eevee.taa_render_samples = max(16, samples)
        if hasattr(scene.eevee, "use_gtao"):
            scene.eevee.use_gtao = True
        if hasattr(scene.eevee, "use_raytracing"):
            try:
                scene.eevee.use_raytracing = True
            except Exception:
                pass
    try:
        scene.view_settings.view_transform = "AgX"
        scene.view_settings.look = "AgX - Punchy"
        scene.view_settings.exposure = 0.08
    except Exception:
        scene.view_settings.view_transform = "Standard"

    # Blender 5.3 Compositor subtle stage glow (Fog Glow)
    try:
        rk.setup_compositor_beauty_stack(
            glare_type="Fog Glow",
            glare_strength=glare_strength,
            glare_threshold=1.15,
        )
    except Exception:
        pass


def _build_cyber_neon_stage(hdri_dir: Path | None) -> list[Any]:
    """Glossy obsidian mirror stage floor + glowing cyan/magenta vertical light bars + dramatic rim spots."""
    rk.setup_world_gradient(horizon_color=(0.04, 0.05, 0.11), zenith_color=(0.015, 0.02, 0.05), strength=0.65)
    if hdri_dir and hdri_dir.is_dir():
        cand = next((hdri_dir / n for n in ("tech_studio.exr", "tech_studio.hdr") if (hdri_dir / n).is_file()), None)
        if cand:
            rk.setup_world_hdri(cand, strength=0.32, rotation_z_deg=35.0)

    # Glossy dark reflective floor (clean mirror reflection of the dancer!)
    bpy.ops.mesh.primitive_cylinder_add(vertices=64, radius=6.8, depth=0.14, location=(0.0, 0.0, -0.07))
    floor = bpy.context.active_object
    floor.name = "SM_Stage_MirrorFloor"
    for p in floor.data.polygons:
        p.use_smooth = True
    rk.assign_material(
        floor,
        rk.make_pbr_material(
            "MAT_Stage_ObsidianMirror",
            base_color=(0.025, 0.03, 0.055),
            metallic=0.35,
            roughness=0.09,
            coat_weight=0.85,
        ),
    )
    rk.link_to_collection(floor, STAGE_COL)

    # Outer glowing neon stage ring
    bpy.ops.mesh.primitive_torus_add(
        major_radius=2.65,
        minor_radius=0.024,
        major_segments=64,
        minor_segments=12,
        location=(0.0, 0.0, 0.01),
    )
    ring = bpy.context.active_object
    ring.name = "SM_Stage_NeonRing"
    mat_cyan = rk.make_pbr_material(
        "MAT_LightInst_CyberCyan",
        base_color=(0.12, 0.88, 1.0),
        roughness=0.15,
        emission_color=(0.12, 0.88, 1.0),
        emission_strength=6.5,
    )
    mat_magenta = rk.make_pbr_material(
        "MAT_LightInst_CyberMagenta",
        base_color=(1.0, 0.20, 0.72),
        roughness=0.15,
        emission_color=(1.0, 0.20, 0.72),
        emission_strength=6.0,
    )
    rk.assign_material(ring, mat_cyan)
    rk.link_to_collection(ring, STAGE_COL)

    # Curved dark backdrop acoustic wall + vertical neon light pillars
    bpy.ops.mesh.primitive_cylinder_add(vertices=48, radius=6.2, depth=5.8, location=(0.0, 0.0, 2.8))
    wall = bpy.context.active_object
    wall.name = "SM_Stage_BackdropDrum"
    # Keep only rear arc facing camera (delete front faces)
    rk.assign_material(
        wall,
        rk.make_pbr_material("MAT_Stage_DarkWall", base_color=(0.03, 0.035, 0.065), metallic=0.15, roughness=0.52),
    )
    rk.link_to_collection(wall, STAGE_COL)

    for idx, ang_deg in enumerate([-52, -32, -14, 14, 32, 52]):
        ang = math.radians(ang_deg)
        px = 4.4 * math.sin(ang)
        py = 4.4 * math.cos(ang)
        bpy.ops.mesh.primitive_cube_add(size=1.0, location=(px, py, 2.2))
        bar = bpy.context.active_object
        bar.name = f"SM_Stage_NeonPillar_{idx:02d}"
        bar.scale = (0.065, 0.065, 4.4)
        bar.rotation_euler = Euler((0.0, 0.0, -ang), "XYZ")
        bpy.ops.object.transform_apply(scale=True)
        rk.assign_material(bar, mat_cyan if idx % 2 == 0 else mat_magenta)
        rk.link_to_collection(bar, STAGE_COL)

    # Overhead truss ring
    bpy.ops.mesh.primitive_torus_add(
        major_radius=3.1,
        minor_radius=0.045,
        major_segments=48,
        minor_segments=12,
        location=(0.0, 0.0, 4.15),
    )
    truss = bpy.context.active_object
    truss.name = "SM_Stage_OverheadTruss"
    rk.assign_material(truss, rk.make_pbr_material("MAT_Stage_Truss", base_color=(0.12, 0.13, 0.16), metallic=0.88, roughness=0.30))
    rk.link_to_collection(truss, STAGE_COL)

    # Flattering idol front key + cool cyan & hot magenta rim lights
    key = rk.add_area_light("LGT_Dance_Key", location=(1.4, -3.2, 2.55), target=(0.0, 0.0, 1.15), energy=220, size=2.2, color=(1.0, 0.96, 0.94), collection=STAGE_COL)
    fill = rk.add_area_light("LGT_Dance_Fill", location=(-2.3, -2.5, 1.85), target=(0.0, 0.0, 1.05), energy=90, size=2.6, color=(0.82, 0.90, 1.0), collection=STAGE_COL)
    rim_l = rk.add_area_light("LGT_Dance_RimCyan", location=(-2.4, 2.2, 2.65), target=(0.0, 0.0, 1.15), energy=260, size=1.3, color=(0.25, 0.88, 1.0), collection=STAGE_COL)
    rim_r = rk.add_area_light("LGT_Dance_RimMagenta", location=(2.4, 2.2, 2.65), target=(0.0, 0.0, 1.15), energy=260, size=1.3, color=(1.0, 0.30, 0.78), collection=STAGE_COL)
    return [rim_l, rim_r, key, fill]


def _build_golden_cabaret_stage(hdri_dir: Path | None) -> list[Any]:
    """Warm luxury golden stage + velvet rear arch + glamorous warm rim spotlight."""
    rk.setup_world_gradient(horizon_color=(0.10, 0.055, 0.045), zenith_color=(0.03, 0.015, 0.02), strength=0.72)
    if hdri_dir and hdri_dir.is_dir():
        cand = next((hdri_dir / n for n in ("warm_office.exr", "warm_office.hdr") if (hdri_dir / n).is_file()), None)
        if cand:
            rk.setup_world_hdri(cand, strength=0.40, rotation_z_deg=15.0)

    bpy.ops.mesh.primitive_cylinder_add(vertices=64, radius=6.4, depth=0.16, location=(0.0, 0.0, -0.08))
    floor = bpy.context.active_object
    floor.name = "SM_Stage_GoldMarble"
    rk.assign_material(
        floor,
        rk.make_pbr_material("MAT_Stage_DarkWalnut", base_color=(0.08, 0.045, 0.032), metallic=0.15, roughness=0.14, coat_weight=0.8),
    )
    rk.link_to_collection(floor, STAGE_COL)

    bpy.ops.mesh.primitive_torus_add(major_radius=2.55, minor_radius=0.035, major_segments=64, minor_segments=12, location=(0.0, 0.0, 0.015))
    ring = bpy.context.active_object
    ring.name = "SM_Stage_BrassRing"
    mat_gold = rk.make_pbr_material("MAT_LightInst_WarmGold", base_color=(1.0, 0.78, 0.38), metallic=0.85, roughness=0.18, emission_color=(1.0, 0.76, 0.32), emission_strength=4.8)
    rk.assign_material(ring, mat_gold)
    rk.link_to_collection(ring, STAGE_COL)

    # Curved deep-crimson velvet stage backdrop shell (keeps warm HDRI speculars without leaking room props)
    bpy.ops.mesh.primitive_cylinder_add(vertices=64, radius=5.6, depth=6.2, end_fill_type="NOTHING", location=(0.0, 0.0, 3.0))
    velvet_wall = bpy.context.active_object
    velvet_wall.name = "SM_Stage_CabaretVelvetWall"
    for p in velvet_wall.data.polygons:
        p.use_smooth = True
    rk.assign_material(
        velvet_wall,
        rk.make_pbr_material(
            "MAT_Stage_DeepVelvetBackdrop",
            base_color=(0.14, 0.018, 0.032),
            roughness=0.82,
            emission_color=(0.12, 0.015, 0.028),
            emission_strength=0.22,
        ),
    )
    rk.link_to_collection(velvet_wall, STAGE_COL)

    # Warm gold vertical columns + bokeh light orbs
    for idx, ang_deg in enumerate([-48, -24, 0, 24, 48]):
        ang = math.radians(ang_deg)
        px, py = 4.2 * math.sin(ang), 4.2 * math.cos(ang)
        bpy.ops.mesh.primitive_cylinder_add(vertices=24, radius=0.07, depth=4.4, location=(px, py, 2.2))
        col_o = bpy.context.active_object
        col_o.name = f"SM_Stage_GoldPillar_{idx:02d}"
        rk.assign_material(col_o, mat_gold if idx % 2 == 0 else rk.make_pbr_material("MAT_CrimsonVelvet", base_color=(0.28, 0.035, 0.06), roughness=0.65))
        rk.link_to_collection(col_o, STAGE_COL)

    key = rk.add_area_light("LGT_Dance_Key", location=(1.3, -3.1, 2.6), target=(0.0, 0.0, 1.15), energy=240, size=2.1, color=(1.0, 0.93, 0.84), collection=STAGE_COL)
    fill = rk.add_area_light("LGT_Dance_Fill", location=(-2.2, -2.4, 1.8), target=(0.0, 0.0, 1.05), energy=95, size=2.4, color=(1.0, 0.84, 0.76), collection=STAGE_COL)
    rim_l = rk.add_area_light("LGT_Dance_RimGoldL", location=(-2.1, 2.3, 2.7), target=(0.0, 0.0, 1.2), energy=290, size=1.4, color=(1.0, 0.80, 0.42), collection=STAGE_COL)
    rim_r = rk.add_area_light("LGT_Dance_RimGoldR", location=(2.1, 2.3, 2.7), target=(0.0, 0.0, 1.2), energy=250, size=1.4, color=(1.0, 0.56, 0.45), collection=STAGE_COL)
    return [rim_l, rim_r, key, fill]


def _build_kpop_white_cyc(hdri_dir: Path | None) -> list[Any]:
    """Bright glossy K-pop fashion studio cyclorama with pastel neon accent bars."""
    rk.setup_world_gradient(horizon_color=(0.86, 0.89, 0.96), zenith_color=(0.72, 0.78, 0.92), strength=0.95)
    if hdri_dir and hdri_dir.is_dir():
        cand = next((hdri_dir / n for n in ("minimal_stage.exr", "minimal_stage.hdr") if (hdri_dir / n).is_file()), None)
        if cand:
            rk.setup_world_hdri(cand, strength=0.72, rotation_z_deg=25.0)

    bpy.ops.mesh.primitive_plane_add(size=18.0, location=(0.0, 0.0, 0.0))
    floor = bpy.context.active_object
    floor.name = "SM_Stage_WhiteGloss"
    rk.assign_material(
        floor,
        rk.make_pbr_material("MAT_Stage_WhiteGloss", base_color=(0.90, 0.92, 0.96), metallic=0.05, roughness=0.14, coat_weight=0.65),
    )
    rk.link_to_collection(floor, STAGE_COL)

    # Bright luminous white infinity cyclorama wall behind the pastel bars (clean K-pop studio look!)
    bpy.ops.mesh.primitive_cylinder_add(vertices=64, radius=6.4, depth=7.0, end_fill_type="NOTHING", location=(0.0, 0.0, 3.4))
    cyc_wall = bpy.context.active_object
    cyc_wall.name = "SM_Stage_WhiteCycWall"
    for p in cyc_wall.data.polygons:
        p.use_smooth = True
    rk.assign_material(
        cyc_wall,
        rk.make_pbr_material(
            "MAT_Stage_WhiteCycWall",
            base_color=(0.94, 0.95, 0.98),
            roughness=0.72,
            emission_color=(0.90, 0.92, 0.98),
            emission_strength=0.45,
        ),
    )
    rk.link_to_collection(cyc_wall, STAGE_COL)

    mat_pastel_a = rk.make_pbr_material("MAT_LightInst_PastelViolet", base_color=(0.56, 0.48, 1.0), roughness=0.15, emission_color=(0.56, 0.48, 1.0), emission_strength=3.6)
    mat_pastel_b = rk.make_pbr_material("MAT_LightInst_PastelPink", base_color=(1.0, 0.45, 0.76), roughness=0.15, emission_color=(1.0, 0.45, 0.76), emission_strength=3.6)
    for idx, x in enumerate([-2.6, -1.5, 1.5, 2.6]):
        bpy.ops.mesh.primitive_cube_add(size=1.0, location=(x, 3.6, 2.0))
        bar = bpy.context.active_object
        bar.name = f"SM_Stage_PastelBar_{idx:02d}"
        bar.scale = (0.09, 0.09, 3.8)
        bpy.ops.object.transform_apply(scale=True)
        rk.assign_material(bar, mat_pastel_a if idx % 2 == 0 else mat_pastel_b)
        rk.link_to_collection(bar, STAGE_COL)

    key = rk.add_area_light("LGT_Dance_Key", location=(1.6, -3.2, 2.7), target=(0.0, 0.0, 1.15), energy=190, size=2.8, color=(1.0, 0.98, 0.96), collection=STAGE_COL)
    fill = rk.add_area_light("LGT_Dance_Fill", location=(-2.2, -2.8, 2.0), target=(0.0, 0.0, 1.05), energy=120, size=3.2, color=(0.92, 0.95, 1.0), collection=STAGE_COL)
    rim_l = rk.add_area_light("LGT_Dance_RimPastelL", location=(-2.0, 2.2, 2.6), target=(0.0, 0.0, 1.2), energy=180, size=1.8, color=(0.76, 0.72, 1.0), collection=STAGE_COL)
    rim_r = rk.add_area_light("LGT_Dance_RimPastelR", location=(2.0, 2.2, 2.6), target=(0.0, 0.0, 1.2), energy=180, size=1.8, color=(1.0, 0.74, 0.88), collection=STAGE_COL)
    return [rim_l, rim_r, key, fill]


def _animate_beat_lights(rim_lights: list[Any], beats_sec: list[float], f_start: int, f_end: int, fps: int) -> None:
    if not rim_lights or not beats_sec:
        return
    base_energies = [float(l.data.energy) for l in rim_lights[:2]]
    for b_idx, bt in enumerate(beats_sec):
        bf = f_start + int(round(bt * fps))
        if bf < f_start + 1 or bf > f_end - 2:
            continue
        for li, lobj in enumerate(rim_lights[:2]):
            base_e = base_energies[li]
            boost = 1.48 if (b_idx + li) % 2 == 0 else 1.22
            lobj.data.energy = base_e
            lobj.data.keyframe_insert(data_path="energy", frame=max(f_start, bf - 2))
            lobj.data.energy = base_e * boost
            lobj.data.keyframe_insert(data_path="energy", frame=bf)
            lobj.data.energy = base_e
            lobj.data.keyframe_insert(data_path="energy", frame=min(f_end, bf + 4))


def _setup_dance_cameras(
    *,
    camera_mode: str,
    avatar_height: float,
    aspect_ratio: str,
    f_start: int,
    f_end: int,
    fps: int,
    beats_sec: list[float],
) -> list[str]:
    """Build idol-flattering cameras (full-body long-leg low angle, 45° orbit, upper-body glamour close-up)."""
    is_vertical = aspect_ratio == "9:16"
    full_dist = 3.15 if is_vertical else 3.75
    mid_z = avatar_height * 0.54
    upper_z = avatar_height * 0.78

    # Cam 1: Hero Full-Body Front (slight low angle for flattering idol proportions & stage reflection!)
    c_front, _ = rk.setup_camera_rig(
        "DCAM_FrontFull",
        location=(0.0, -full_dist, avatar_height * 0.48),
        target=(0.0, 0.0, mid_z),
        lens_mm=38.0 if is_vertical else 42.0,
        dof_fstop=3.2,
        set_active=True,
    )
    # Gentle rhythmic push-pull on front cam
    rk.keyframe_transform(c_front, frame=f_start, location=(0.0, -full_dist, avatar_height * 0.48))
    rk.keyframe_transform(c_front, frame=(f_start + f_end) // 2, location=(0.14, -(full_dist - 0.35), avatar_height * 0.52))
    rk.keyframe_transform(c_front, frame=f_end, location=(-0.10, -full_dist, avatar_height * 0.48))
    rk.set_interpolation_smooth(c_front, "BEZIER")

    # Cam 2: Smooth 3/4 Orbit Sweep
    c_orbit, _ = rk.setup_camera_rig(
        "DCAM_Orbit",
        location=(full_dist * 0.65, -full_dist * 0.78, avatar_height * 0.58),
        target=(0.0, 0.0, mid_z),
        lens_mm=44.0,
        dof_fstop=2.8,
        set_active=(camera_mode == "orbit_full"),
    )
    rk.animate_camera_arc(
        c_orbit,
        center=(0.0, 0.0, mid_z),
        radius=full_dist * 0.96,
        z_start=avatar_height * 0.50,
        z_end=avatar_height * 0.66,
        angle_start_deg=-118.0,
        angle_end_deg=-62.0,
        frame_start=f_start,
        frame_end=f_end,
    )

    # Cam 3: Glamorous Upper-Body Close-Up (highlights idol face, eyes, hair physics & expressions!)
    c_close, _ = rk.setup_camera_rig(
        "DCAM_CloseIdol",
        location=(-0.38, -(1.65 if is_vertical else 1.85), upper_z + 0.02),
        target=(0.0, 0.0, upper_z - 0.04),
        lens_mm=62.0,
        dof_fstop=2.4,
        set_active=False,
    )
    rk.keyframe_transform(c_close, frame=f_start, location=(-0.38, -(1.65 if is_vertical else 1.85), upper_z + 0.02))
    rk.keyframe_transform(c_close, frame=f_end, location=(0.35, -(1.55 if is_vertical else 1.75), upper_z + 0.04))
    rk.set_interpolation_smooth(c_close, "BEZIER")

    # Cam 4: Dramatic Low-Angle Stage Hero
    c_low, _ = rk.setup_camera_rig(
        "DCAM_LowHero",
        location=(0.95, -(full_dist * 0.88), avatar_height * 0.28),
        target=(0.0, 0.0, avatar_height * 0.62),
        lens_mm=34.0,
        dof_fstop=3.5,
        set_active=False,
    )

    scene = bpy.context.scene
    if camera_mode == "front_idol":
        scene.camera = c_front
        rk.bind_camera_marker(c_front, frame=f_start, marker_name="Shot_Front")
    elif camera_mode == "orbit_full":
        scene.camera = c_orbit
        rk.bind_camera_marker(c_orbit, frame=f_start, marker_name="Shot_Orbit")
    else:
        # Beat-synced dynamic MV cuts every ~4–8 beats (min ~2.2s per shot so it feels cinematic, not chaotic!)
        cams_cycle = [c_front, c_orbit, c_close, c_low]
        cut_frames: list[int] = [f_start]
        min_gap = max(fps * 2, int(round(fps * 2.2)))
        for bt in beats_sec:
            bf = f_start + int(round(bt * fps))
            if bf - cut_frames[-1] >= min_gap and bf < f_end - fps:
                cut_frames.append(bf)
        if len(cut_frames) == 1 and (f_end - f_start) > fps * 4:
            seg = max(fps * 2, (f_end - f_start) // 3)
            cut_frames = [f_start, f_start + seg, f_start + seg * 2]

        for idx, cf in enumerate(cut_frames):
            cam = cams_cycle[idx % len(cams_cycle)]
            rk.bind_camera_marker(cam, frame=cf, marker_name=f"MV_Cut_{idx + 1:02d}")
        scene.camera = cams_cycle[0]

    return [c_front.name, c_orbit.name, c_close.name, c_low.name]


def build_dance_stage_and_cameras(
    *,
    stage_template: str = "cyber_neon_stage",
    camera_mode: str = "beat_auto",
    hdri_dir: str = "",
    render_engine: str = "EEVEE",
    width: int = 1280,
    height: int = 720,
    fps: int = 24,
    samples: int = 24,
    aspect_ratio: str = "16:9",
    beats_sec: list[float] | None = None,
    avatar_height: float = 1.60,
) -> dict[str, Any]:
    """Assemble a 3D music-reactive dance stage, configure Metal EEVEE/Cycles & bind beat-synced MV cameras."""
    _clear_stage_collection()
    glare = 0.28 if stage_template == "cyber_neon_stage" else (0.20 if stage_template == "golden_cabaret_stage" else 0.14)
    _configure_dance_eevee_render(
        width=width,
        height=height,
        fps=fps,
        engine=render_engine,
        samples=samples,
        glare_strength=glare,
    )
    hdri_p = Path(hdri_dir).expanduser() if hdri_dir else None
    if stage_template == "golden_cabaret_stage":
        lights = _build_golden_cabaret_stage(hdri_p)
    elif stage_template == "kpop_white_cyc":
        lights = _build_kpop_white_cyc(hdri_p)
    else:
        lights = _build_cyber_neon_stage(hdri_p)

    scene = bpy.context.scene
    f_start = max(1, int(scene.frame_start))
    f_end = max(f_start + fps, int(scene.frame_end))
    beats = list(beats_sec or [])
    _animate_beat_lights(lights, beats, f_start, f_end, fps)
    cams = _setup_dance_cameras(
        camera_mode=camera_mode,
        avatar_height=max(1.2, float(avatar_height)),
        aspect_ratio=aspect_ratio,
        f_start=f_start,
        f_end=f_end,
        fps=fps,
        beats_sec=beats,
    )
    return {
        "stage_template": stage_template,
        "camera_mode": camera_mode,
        "cameras": cams,
        "marker_count": len(scene.timeline_markers),
        "engine": scene.render.engine,
        "resolution": [width, height],
        "frame_range": [f_start, f_end],
    }
