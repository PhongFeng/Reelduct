# Blender 5.3.1 Python (`bpy`) & `reelduct_bpy_kit` (`rk`) Reference

The headless Blender worker runs **Blender 5.3.1 on macOS Apple Silicon (M5 Pro, 16-core Metal GPU)** and pre-imports `bpy`, `rk` (`reelduct_bpy_kit`), and `WORKSPACE` (`pathlib.Path`) into every `blender_exec_python` call.

## Critical Blender 5.3.1 API Rules (Avoid Legacy 3.x / 4.x Crashes!)

1. **Slotted / Layered Actions (NO `action.fcurves`!)**:
   - In Blender 5.3, `action.fcurves` **does not exist** (`AttributeError`).
   - Always insert keyframes via `obj.keyframe_insert(...)` / `rk.keyframe_transform(...)` / `rk.keyframe_pose_bone(...)`.
   - Always iterate/smooth curves via `rk.get_action_fcurves(action)` or `rk.set_interpolation_smooth(obj, "BEZIER")`.
2. **NO `mesh.use_auto_smooth` (Removed in 4.1+/5.3!)**:
   - Calling `mesh.use_auto_smooth = True` raises `AttributeError`.
   - For crisp hard-surface shading in 5.3, use `rk.apply_hard_surface_stack(obj, ...)` which combines smooth faces + `BEVEL (limit_method='ANGLE')` + `WEIGHTED_NORMAL (keep_sharp=True)`.
3. **Compositor Uses `scene.compositing_node_group` + Socket Inputs (NO `scene.node_tree`!)**:
   - `scene.node_tree` **does not exist** in Blender 5.3!
   - `CompositorNodeGlare` and `CompositorNodeColorBalance` moved their settings from node attributes to **node input sockets** (`gl.inputs["Type"].default_value = "Fog Glow"`, `gl.inputs["Strength"]`, `cb.inputs["Type"].default_value = "Lift/Gamma/Gain"`).
   - Simply call `rk.setup_compositor_beauty_stack(...)` for a verified 5.3 AgX beauty post-process stack!
4. **Render Engine Identifiers**:
   - Cycles Metal GPU: `'CYCLES'` (`rk.setup_scene(..., engine='CYCLES', use_metal=True)`)
   - EEVEE Metal: `'BLENDER_EEVEE'` (NOT `'BLENDER_EEVEE_NEXT'`!)
5. **Materials & `ShaderNodeMix`**:
   - Do NOT assign `mat.use_nodes = True` (deprecated in 5.3; materials always have `mat.node_tree`).
   - Do NOT use removed `ShaderNodeMixRGB` — use `ShaderNodeMix` with `mix.data_type = "RGBA"`, where input indices are `0=Factor`, `6=A (RGBA)`, `7=B (RGBA)`, and output index `2=Result (RGBA)`.
   - Principled BSDF exact sockets in 5.3: `'Base Color'`, `'Metallic'`, `'Roughness'`, `'IOR'`, `'Alpha'`, `'Normal'`, `'Subsurface Weight'`, `'Subsurface Scale'`, `'Specular IOR Level'`, `'Transmission Weight'`, `'Coat Weight'`, `'Sheen Weight'`, `'Emission Color'`, `'Emission Strength'`.
6. **Boolean Solver**:
   - `BooleanModifier.solver` accepts `'EXACT'`, `'MANIFOLD'`, or `'FLOAT'` (default `'EXACT'` for hard-surface cuts; always apply scale first!).

---

## Complete `reelduct_bpy_kit` (`rk`) Production Cheatsheet

```python
# 1. Scene, Metal GPU & AgX Setup
rk.clear_scene()
rk.setup_scene(width=1280, height=720, fps=24, engine="CYCLES", samples=36, use_metal=True)

# 2. World, Studio Lighting, Volumetrics & 5.3 Compositor Beauty Stack
rk.setup_studio_lighting(target=(0, 0, 1.0), preset="daylight")  # "daylight" | "warm" | "scifi"
# Or attach a downloaded Poly Haven HDRI:
rk.setup_world_hdri("/path/to/hdri.exr", strength=0.9, rotation_z_deg=45.0)
rk.add_area_light("LGT_Accent", location=(2, -2, 3), target=(0, 0, 1), energy=140, size=1.5, color=(1.0, 0.9, 0.8))
# Optional atmospheric haze / volumetric light shafts (bounded box — won't extinguish sun/HDRI!):
rk.setup_volumetric_atmosphere(bounds_center=(0, 0, 2.5), bounds_size=(16, 16, 8), density=0.010, anisotropy=0.62)
# Optional subtle AgX-aware Fog Glow + Lift/Gamma/Gain color balance:
rk.setup_compositor_beauty_stack(glare_type="Fog Glow", glare_strength=0.18, glare_threshold=1.3)

# 3. Materials: Standard PBR, Procedural Weathering (AO Dirt + Edge Wear + Panel Variation), Stylized Rim Toon
mat_armor = rk.make_weathered_pbr_material(
    "MAT_Armor_Titanium",
    base_color=(0.36, 0.40, 0.46),
    metallic=0.85,
    roughness=0.36,
    wear_amount=0.40,
    dirt_amount=0.35,
    panel_variation=0.09,  # subtle per-object value contrast across panels!
)
mat_toon = rk.make_stylized_toon_material(
    "MAT_Hero_Blue", base_color=(0.20, 0.52, 0.90), rim_color=(1.0, 0.88, 0.65), rim_strength=0.45
)
# Dedicated per-object emissive material (NEVER share with structural hull when animating emission!):
mat_visor = rk.make_pbr_material(
    "MAT_LightInst_Visor", base_color=(0.15, 0.88, 1.0), roughness=0.1, emission_color=(0.2, 0.92, 1.0), emission_strength=3.5
)
# With Poly Haven downloaded texture_files dict:
mat_floor = rk.make_pbr_material("MAT_Floor_Oak", texture_files=ph_info["files"], uv_scale=4.0)
rk.assign_material(mesh_obj, mat_armor)

# 4. Non-Destructive Hard-Surface Stack & Smooth Beveling
# Applies Mirror -> Solidify -> Boolean (EXACT, hides cutters in COL_Booleans) -> Bevel (ANGLE) -> Weighted Normal
rk.apply_hard_surface_stack(
    chassis_obj,
    mirror_axis="X",
    boolean_cutters=[vent_cutter_obj],
    bevel_width=0.012,
    bevel_segments=3,
    weighted_normal=True,
)
# Lightweight smooth + bevel helper for simpler parts:
rk.shade_smooth_with_bevel(part_obj, bevel_width=0.02, segments=3, subdiv=1)

# 5. Geometry Nodes Procedural Helpers (Blender 5.3 Verified)
# Smooth parametric cable / hose / energy conduit along 3D control points:
cable = rk.create_cable_or_pipe(
    "SM_Cable_Power_01",
    [(0.3, 0.0, 1.1), (0.55, 0.15, 0.85), (0.45, 0.25, 0.45), (0.2, 0.1, 0.15)],
    radius=0.022,
    mat=mat_rubber,
    collection="COL_Greebles",
)
# Poisson-disk surface scatter with upward-slope filtering, random Z rotation & scale variation:
rk.scatter_instances_gn(
    ground_obj, rock_proto_obj, name="GN_Scatter_Rocks", density=0.6, min_distance=0.5, scale_min=0.7, scale_max=1.35, slope_min_z=0.75, seed=42
)

# 6. Clean Hierarchical Armature & Zero-Clipping Rigid Bone Parenting
rig = rk.create_articulated_rig(
    "ARM_Hero",
    [
        {"name": "Root", "head": [0, 0, 0.0], "tail": [0, 0, 0.35], "parent": None},
        {"name": "Torso", "head": [0, 0, 0.35], "tail": [0, 0, 1.05], "parent": "Root", "connected": True},
        {"name": "Head", "head": [0, 0, 1.05], "tail": [0, 0, 1.55], "parent": "Torso", "connected": True,
         "limit_rotation_deg": {"x": [-30, 30], "z": [-55, 55]}},
        {"name": "Arm_L", "head": [-0.36, 0, 0.96], "tail": [-0.72, 0, 0.56], "parent": "Torso"},
        {"name": "Arm_R", "head": [0.36, 0, 0.96], "tail": [0.72, 0, 0.56], "parent": "Torso"},
    ],
)
rk.parent_object_to_bone(head_mesh, rig, "Head")
rk.parent_object_to_bone(arm_l_mesh, rig, "Arm_L")

# 7. Pose Animation & Qwen3-TTS Audio-Driven Lip/Glow Sync
rk.keyframe_pose_bone(rig, "Head", frame=1, rotation_deg=(0, 0, -10))
rk.keyframe_pose_bone(rig, "Head", frame=36, rotation_deg=(5, 0, 12))
rk.apply_audio_envelope_to_bone(rig, "Jaw", str(WORKSPACE / "audio/scene_01_envelope.json"), start_frame=1, axis="x", max_deg=18.0)
rk.apply_audio_envelope_to_emission("MAT_LightInst_Visor", str(WORKSPACE / "audio/scene_01_envelope.json"), start_frame=1, base_strength=2.0, peak_boost=6.0)
rk.set_interpolation_smooth(rig, "BEZIER")

# 8. Cinematic Camera Rig & Multi-Camera Timeline Cuts
cam1, target1 = rk.setup_camera_rig("CAM_Wide", location=(3.6, -5.2, 2.2), target=(0, 0, 1.0), lens_mm=40, dof_fstop=4.0)
rk.animate_camera_arc(cam1, center=(0, 0, 1.0), radius=5.6, z_start=2.1, z_end=2.6, angle_start_deg=-68, angle_end_deg=-42, frame_start=1, frame_end=96)
cam2, target2 = rk.setup_camera_rig("CAM_Close", location=(1.4, -2.6, 1.45), target=(0, 0, 1.25), lens_mm=65, dof_fstop=2.8, set_active=False)
rk.bind_camera_marker(cam1, frame=1, marker_name="Act1_Wide")
rk.bind_camera_marker(cam2, frame=97, marker_name="Act2_Close")
```

## Unified Asset Library MCP Tools (Cross-Project & Cross-Paradigm Reuse)

- `blender_list_library_assets(category="")`: Inspect available reusable assets on the compute node (`avatar`, `studio_backdrop`, `character_3d`, `scene_3d`, `prop`, `hdri`).
- `blender_load_library_asset(asset_id, location_json="[0, 0, 0]", rotation_z_deg=0.0, scale=1.0, collection_name="")`: Append a reusable `.blend`/`.vrm`/`.glb`/`.fbx` model, mount a 4K studio backdrop cyclorama, or attach a cached HDRI straight into the live scene (always call AFTER `rk.clear_scene()`).
