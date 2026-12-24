# Concept-to-3D Visual Convergence & Pre-Render QA Gate

Use this protocol whenever concept art plates (`concepts/char_hero.png`, `concepts/env_main.png`) exist OR before passing Stage 3 (`blender_render_preview`) and Stage 4 (`blender_render_contact_sheet`).

## 1. Phase 0 — Concept Reference Analysis (Before Modeling!)

Before writing your first geometry script, extract these concrete visual targets from the concept plates:

| Category | What to Extract & Lock |
| :--- | :--- |
| **Silhouette & Proportions** | Overall width/depth/height ratio (1 unit = 1m); head-to-body or nose-to-tail mass distribution; curved vs chamfered shape language |
| **3-Tier Form Breakdown** | Tier 1 primary masses -> Tier 2 panel breaks/ribs/recesses/collars -> Tier 3 hero details (eyes/visor, antennas, vents, decals, cables) |
| **Color Palette (5–8 Colors)** | Dominant neutral (70%), secondary trim (20%), accent/emissive (10%), dark recess color, backdrop/sky mood |
| **Material Reads** | Matte vs satin vs brushed metal vs glass; clean studio vs subtle AO/edge wear |
| **Camera & Framing** | Lens feel (wide 24–32mm / story 35–50mm / hero 65–85mm), elevation angle, subject frame fill %, bottom 14% subtitle clearance |
| **Lighting Mood** | Key light azimuth/elevation, shadow fill level (never pure black crush unless noir), rim separation color |

## 2. Three-Tier Geometry Progression (Cure the "Boxy Toy" Look!)

Build geometry strictly from macro to micro:

1. **Tier 1 — Silhouette Blockout**: Lock overall scale, grounding (`z = 0.0`), forward axis (`-Y` toward camera), and primary volume ratios.
2. **Tier 2 — Panel Breaks & Surface Depth**: Before adding tiny decorations, break flat faces with horizontal ribs, recessed bays, stepped bevels, shoulder/collar rings, waist joints, chamfered frames, and cylinders/tori that soften 90° edges.
3. **Tier 3 — Instanced Greebles & Hero Features**: Add eyes/visor, vents, cable runs (`rk.create_cable_or_pipe`), fasteners, decals, and environmental storytelling props — placed flush on parent surfaces (never floating at origin!).

## 3. Iterative Visual Critique Loop (Max 3 Focused Passes)

After `blender_render_preview` (Stage 3) and `blender_render_contact_sheet` (Stage 4):

```
1. Inspect image side-by-side against concept art & storyboard intent
2. Prioritize top gaps (max 5) strictly in top-down order:
   (1) Camera / framing / bottom 14% subtitle clearance
   (2) Silhouette / proportions / grounding (z=0.0)
   (3) Surface depth (boxy? missing Tier-2 panel breaks/bevels?)
   (4) Material value contrast (ΔL >= 15% between adjacent panels? metal reading as metal?)
   (5) Lighting direction, rim separation & exposure (no clipped whites or pitch-black shadow crush)
   (6) Hero features & pose readability across all 6 contact-sheet frames
3. Fix all Blocker & Major defects in one targeted script -> re-verify!
```

## 4. Defect Severity & Explicit QA Verdict

| Severity | Definition | Gate Rule |
| :--- | :--- | :--- |
| **Blocker** | Black/empty render, wrong camera angle (showing rear), blown-out white hull, severe limb clipping, floating character, missing hero prop | **NO-SHIP** — MUST fix & re-verify before rendering |
| **Major** | Boxy un-beveled silhouette, flat grey clay look, hero cropped or covered by bottom 14% subtitle zone, dead static camera across acts | **NO-SHIP** — Fix before Stage 5 render |
| **Minor** | Subtle specular tweak, minor prop spacing polish | **SHIP WITH NOTES** or quick polish |

### Auto-Fail Conditions (Fix Immediately!)
- Entire hero or hull turns bright white during speech/animation (**Cause**: `apply_audio_envelope_to_emission` was run on a shared structural material -> **Fix**: isolate glowing mesh onto its own `MAT_LightInst_*` material).
- Black or inside-out camera render (**Cause**: camera placed inside wall/mesh or lights missing -> **Fix**: reposition `CAM_*` outside bounds, verify `LGT_Key` + World HDRI/gradient).
- Boxy toy-like look (**Cause**: Tier-2 ribs/recesses/chamfers skipped -> **Fix**: apply `rk.apply_hard_surface_stack` + stepped trims & recessed bays).
- Floating details or detached limbs (**Cause**: local origin/parenting not set -> **Fix**: `rk.parent_object_to_bone` preserving world transform, ground feet at `z = 0.0`).
- Flat grey plastic surface (**Cause**: uniform albedo/roughness -> **Fix**: `rk.make_weathered_pbr_material` + light/dark panel contrast ≥ 15% + rim light).
