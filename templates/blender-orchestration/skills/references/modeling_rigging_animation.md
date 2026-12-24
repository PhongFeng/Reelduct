# Rigging, Mechanical Constraints & Living Animation Guide

## 1. Choosing the Right Rig Strategy (Zero Clipping!)

| Asset Type | Rigging Pattern | Why |
| :--- | :--- | :--- |
| **Articulated / Stylized Robots & Mecha** | `rk.create_articulated_rig(...)` + spherical/cylindrical joint sockets at exact bone heads + `rk.parent_object_to_bone(part, rig, bone)` | **100% crisp articulation, zero rubbery mesh tearing or weight-painting distortion** |
| **Mechanical Props (Pistons, Doors, Gears, Wings)** | **Constraint-First** (`CTRL_*` empties or pose bones): Hinges -> `LIMIT_ROTATION` (single axis); Pistons/Hydraulics -> `STRETCH_TO` + `COPY_LOCATION`; Gear trains -> Driver (`rot_b = rot_a * (-teeth_a / teeth_b)`); Sliding hatches -> `LIMIT_LOCATION` | Mechanically exact motion with zero skinning artifacts |
| **Organic / Soft Characters** | Centered bone hierarchy (`root -> spine_01..03 -> neck -> head`, `L/R_clavicle -> arm_upper -> arm_lower -> hand`) + `ARMATURE_AUTO` + verify extreme bends (arms raised, crouch, head turn) in `blender_render_contact_sheet` | Smooth organic deformation with verified joint integrity |

### Mandatory Rig Hygiene
- Set `pb.rotation_mode = "XYZ"` on animated pose bones; add `limit_rotation_deg` in `rk.create_articulated_rig` so limbs never hyper-extend backwards.
- **Never keyframe bone scale** unless intentionally doing stylized squash-and-stretch.
- Keep `Root` bone at ground contact `(0, 0, 0)` so grounding stays rock solid.

## 2. Animation Principles Applied to Short 3D Films

1. **Anticipation**: Before waving, pointing, or leaping, insert a subtle opposite wind-up pose `4–6 frames` prior so motion feels weighty and intentional.
2. **Overlap & Follow-Through**: Offset secondary parts (`Head`, `Antenna`, `Backpack`, `Cape`, `Arm_L`) by `3–6 frames` behind the primary `Torso` drive — never move every bone rigidly in lockstep!
3. **Natural Arcs**: Swing arms and turn heads along curved 2-axis arcs (e.g., slight pitch + roll alongside yaw) rather than robotic single-axis snaps.
4. **Smooth Splining**: Always call `rk.set_interpolation_smooth(rig, "BEZIER")` (Blender 5.3 Slotted-Action safe!) so organic motion accelerates and decelerates naturally.

### 4-Pose Walk Cycle Breakdown (When Character Walks)
At `24 fps` (~`20–24 frames` per full stride; `16 frames` for brisk stylized walk):
1. **Contact (0% / 50%)**: Front heel strikes ground, rear toe pushes off, hips neutral, opposite arm forward.
2. **Down (12.5% / 62.5%)**: Weight settles onto bent front knee, hips at **lowest** Z point.
3. **Passing (25% / 75%)**: Standing leg straightens, swinging leg passes underneath, hips rising.
4. **Up (37.5% / 87.5%)**: Push-off from standing foot, hips at **highest** Z point before next contact.

## 3. Keep Every Single Frame Alive (Audio-Driven Timing)

Even during narration explanations, avoid frozen mannequins:
- **Breathing & Idle Cycle**: Gentle `sin` chest/torso rise & subtle posture sway every `36–48 frames` (`±1.5–3°` pitch/roll).
- **Expressive Beats Synced to Narration**: Align head turns, welcoming waves, presentation gestures, and lean-ins to each scene's `start_frame..end_frame` from `audio_manifest.json`.
- **Eye / Visor Blinks**: Insert quick `4-frame` blinks (or subtle visor pulse dips) every `60–90 frames` around natural speech pauses.
- **Qwen3-TTS Audio-Envelope Lip / Core Sync**:
  - Talking jaw: `rk.apply_audio_envelope_to_bone(rig, "Jaw", envelope_path, start_frame=..., axis="x", max_deg=18.0)`
  - Talking robot visor/core: `rk.apply_audio_envelope_to_emission("MAT_LightInst_Visor", envelope_path, start_frame=..., base_strength=2.0, peak_boost=6.0)`
- **Continuous Camera Life**: Always animate gentle camera motion (`rk.animate_camera_arc`) — never hold a dead static camera for more than 2 seconds!

## 4. Subtitle-Safe Framing & Exposure Checklist
- Leave **bottom 14% visual breathing room** so burned-in Chinese subtitles never cover the hero's face, hands, or key product feature.
- Verify start, midpoint, and end framing of every camera arc via `blender_render_contact_sheet()` (6 frames evenly across `1 .. total_frames`) before invoking Stage 5 render!
