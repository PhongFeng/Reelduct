# High-Craft 3D Modeling, Rigging, Lighting & Animation Guide

## 1. Visual Craft & Anti-Amateur Checklist
- **Never render in an empty void**: Build a cohesive studio cyclorama, warm wooden/stone desk, sci-fi lab deck, or stylized diorama base with foreground, midground, and background depth props.
- **Silhouette & Secondary Detail**: Every hero character or product needs at least 12–30 purposeful parts (layered panels, trim rings, eyes/lenses/screen face, shoulder/elbow joints, antenna/collar/backpack, subtle emissive accents).
- **Bevels & Specular Catch-Lights**: Apply `rk.shade_smooth_with_bevel(...)` to hard-surface parts so rim lights produce crisp highlights rather than razor-sharp CG edges.
- **Material Contrast**: Mix matte (`roughness=0.65–0.85`), satin painted (`roughness=0.25–0.38`, `coat_weight=0.3`), brushed metal (`metallic=0.88`, `roughness=0.24`), and focal emissive accents.
- **Grounding**: Keep feet, wheels, and furniture bases cleanly resting on `z = 0.0` (verify visually in `blender_render_preview`!).

## 2. Clean Rigging Without Clipping
- **Articulated / Stylized / Mecha Characters**: Model limbs as clean sub-assemblies with spherical or cylindrical joint sockets at the exact bone head coordinates, then bind each assembly with `rk.parent_object_to_bone(part_obj, rig, bone_name)`. Result: **100% crisp articulation, zero rubbery mesh collapse**.
- **Organic Smooth Characters**: Place armature bones centered inside the mesh, parent with `ARMATURE_AUTO`, and verify joint bends at extreme frames using `blender_render_contact_sheet`.
- **Keep Animation Alive on Every Frame**:
  - Subtle chest/torso breathing cycle (`sin` wave every ~36–48 frames);
  - Expressive head nods/tilts & eye/visor blinks at speech pauses;
  - Audio-envelope driven jaw/mouth or chest/visor glow via `rk.apply_audio_envelope_to_bone` / `rk.apply_audio_envelope_to_emission`;
  - Continuous gentle camera motion (`rk.animate_camera_arc`) — never hold a dead static camera for more than 2 seconds!

## 3. Framing & Cinematography Rules
- Leave **bottom 14% visual breathing room** so burned-in Chinese subtitles never cover the character's face or primary action.
- Use **2–3 complementary cameras** (`Cam_Wide` 35–42mm establishing, `Cam_Medium` 50mm hero storytelling, `Cam_Close` 65–85mm emotional/detail beat with subtle shallow DoF `f/2.8–f/4.0`) switched cleanly at scene boundaries with `rk.bind_camera_marker(...)`.
- Bright, pleasing, high-contrast lighting by default (unless the user explicitly asks for dark/noir/cyberpunk). Always check exposure in `blender_render_preview` before final rendering.
