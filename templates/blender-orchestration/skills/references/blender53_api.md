# Blender 5.3.1 Python (`bpy`) & `reelduct_bpy_kit` Reference

The headless Blender worker runs **Blender 5.3.1 on macOS Apple Silicon (M5 Pro, 16-core Metal GPU)** and pre-imports `bpy`, `rk` (`reelduct_bpy_kit`), and `WORKSPACE` (`pathlib.Path`) into every `blender_exec_python` call.

## Critical Blender 5.3 API Rules (Avoid Legacy 3.x / 4.x Pitfalls!)

1. **Slotted / Layered Actions (NO `action.fcurves`!)**:
   - In Blender 5.3, `action.fcurves` **does not exist** (`AttributeError`).
   - Always insert keyframes via `obj.keyframe_insert(...)` / `rk.keyframe_transform(...)` / `rk.keyframe_pose_bone(...)`.
   - To iterate or smooth F-Curves, ALWAYS use `rk.get_action_fcurves(action)` or `rk.set_interpolation_smooth(obj, "BEZIER")`.
2. **Render Engine Identifiers**:
   - Cycles Metal GPU: `'CYCLES'` (configured via `rk.setup_scene(..., engine='CYCLES', use_metal=True)`)
   - EEVEE Metal: `'BLENDER_EEVEE'` (NOT `'BLENDER_EEVEE_NEXT'`!)
3. **Materials**:
   - Do NOT assign `mat.use_nodes = True` (deprecated in 5.3; materials always have `mat.node_tree`).
   - Principled BSDF socket names in Blender 5.3: `'Base Color'`, `'Metallic'`, `'Roughness'`, `'IOR'`, `'Alpha'`, `'Normal'`, `'Subsurface Weight'`, `'Specular IOR Level'`, `'Transmission Weight'`, `'Coat Weight'`, `'Emission Color'`, `'Emission Strength'`.
4. **Color Management**:
   - Prefer `AgX` (`AgX - Medium High Contrast`) via `rk.setup_scene(...)`.

## `reelduct_bpy_kit` (`rk`) Quick Cheatsheet

```python
# 1. Scene & Metal GPU setup
rk.clear_scene()
rk.setup_scene(width=1280, height=720, fps=24, engine="CYCLES", samples=32, use_metal=True)

# 2. World & 3-Point Studio Lighting
rk.setup_studio_lighting(target=(0, 0, 1.0), preset="daylight")  # presets: "daylight" | "warm" | "scifi"
# Or attach a downloaded Poly Haven HDRI:
rk.setup_world_hdri("/path/to/hdri.exr", strength=0.9, rotation_z_deg=45.0)
rk.add_area_light("Accent", location=(2, -2, 3), target=(0, 0, 1), energy=140, size=1.5, color=(1.0, 0.9, 0.8))

# 3. PBR Materials & Smooth Beveling
mat_body = rk.make_pbr_material(
    "HeroBody", base_color=(0.16, 0.42, 0.88), metallic=0.25, roughness=0.28, coat_weight=0.4
)
mat_glow = rk.make_pbr_material(
    "VisorGlow", base_color=(0.2, 0.9, 1.0), roughness=0.1, emission_color=(0.25, 0.92, 1.0), emission_strength=3.5
)
# With Poly Haven downloaded texture_files dict:
mat_floor = rk.make_pbr_material("WoodFloor", texture_files=ph_info["files"], uv_scale=4.0)
rk.assign_material(mesh_obj, mat_body)
rk.shade_smooth_with_bevel(mesh_obj, bevel_width=0.025, segments=3, subdiv=1)

# 4. Clean Hierarchical Armature & Zero-Clipping Rigid Bone Parenting
rig = rk.create_articulated_rig(
    "HeroRig",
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

# 5. Pose Animation & Qwen3-TTS Audio-Driven Lip/Glow Sync
rk.keyframe_pose_bone(rig, "Head", frame=1, rotation_deg=(0, 0, -10))
rk.keyframe_pose_bone(rig, "Head", frame=36, rotation_deg=(5, 0, 12))
rk.apply_audio_envelope_to_bone(rig, "Jaw", str(WORKSPACE / "audio/scene_01_envelope.json"), start_frame=1, axis="x", max_deg=18.0)
rk.apply_audio_envelope_to_emission("VisorGlow", str(WORKSPACE / "audio/scene_01_envelope.json"), start_frame=1, base_strength=2.0, peak_boost=6.0)
rk.set_interpolation_smooth(rig, "BEZIER")

# 6. Cinematic Camera Rig & Multi-Camera Timeline Cuts
cam1, target1 = rk.setup_camera_rig("Cam_Wide", location=(3.6, -5.2, 2.2), target=(0, 0, 1.0), lens_mm=40, dof_fstop=4.0)
rk.animate_camera_arc(cam1, center=(0, 0, 1.0), radius=5.6, z_start=2.1, z_end=2.6, angle_start_deg=-68, angle_end_deg=-42, frame_start=1, frame_end=96)
cam2, target2 = rk.setup_camera_rig("Cam_Close", location=(1.4, -2.6, 1.45), target=(0, 0, 1.25), lens_mm=65, dof_fstop=2.8, set_active=False)
rk.bind_camera_marker(cam1, frame=1, marker_name="Act1_Wide")
rk.bind_camera_marker(cam2, frame=97, marker_name="Act2_Close")
```
