# Hard-Surface Modeling, Non-Destructive Stack, Environment Composition & Geometry Nodes

Curated Blender 5.3 modeling & scene assembly playbook for mecha, robotics, product demos, stylized props, and rich 3D environments.

## 1. Scene Organization & Naming Conventions

Organize every scene from Step 1 so incremental edits and multi-pass iterations stay crystal clear:

```
COL_Environment   # Ground/cyclorama, architecture, backdrop layers
COL_Characters    # Hero & supporting characters (`ARM_*`, bound `SM_*` meshes)
COL_Props         # Midground interactive / storytelling props
COL_Greebles      # Reusable instanced micro-detail meshes (bolts, vents, ports)
COL_Booleans      # Live boolean cutters (always hide_render=True, display_type='WIRE')
COL_Lighting      # Lights (`LGT_*`) + bounded volumetric atmosphere (`SM_Volume_*`)
COL_Cameras       # Cameras (`CAM_*`) + Track-To empties (`EMPTY_CamTarget_*`)
```

- Prefixes: `SM_` (static/part mesh), `ARM_` (armature), `CTRL_` (control empty), `MAT_` (material), `MAT_LightInst_` (per-object animated emissive), `LGT_` (light), `CAM_` (camera), `GN_` (Geometry Nodes group).

## 2. Non-Destructive Hard-Surface Modifier Stack (Blender 5.3)

Always stack modifiers in this exact order (or call `rk.apply_hard_surface_stack(...)`):

```
1. Mirror          # Centerline symmetry (use_clip=True, merge_threshold=0.001)
2. Array           # Linear modular repetition (rails, ribs, floor tiles)
3. Solidify        # Shell / armor plate wall thickness
4. Boolean         # EXACT or MANIFOLD solver; apply scale on BOTH operands first!
                   # Cutters live in COL_Booleans (hidden from render)
5. Bevel           # MUST come AFTER Boolean (limit_method='ANGLE', angle=30°)
6. Weighted Normal # keep_sharp=True (replaces removed legacy `use_auto_smooth`!)
```

### Calibrated Bevel Widths by Detail Tier
| Detail Tier | Bevel Width | Segments | Usage |
| :--- | :--- | :--- | :--- |
| **Primary Silhouette Edges** | `0.008–0.025m` | `2–3` | Armor shells, robot torso, furniture, device enclosures |
| **Secondary Panel Seams** | `0.002–0.005m` | `2` | Access hatches, bezel rims, trim collars, recessed bays |
| **Micro Fasteners / Details** | `0.0005–0.0015m` | `1` | Bolts, port frames, hinge brackets |

### Manufacturing Logic & Reusable Greeble Kit
- Place panel seams where real hardware opens, joins, or transitions materials (chest hatch, shoulder cuff, lens housing, speaker grille).
- Model reusable mechanical accents once in `COL_Greebles` and instance via linked duplicates (`data` shared) or `rk.scatter_instances_gn(...)`:
  - **Hex bolts / rivets**: 6-sided beveled cylinder;
  - **Vent grilles**: arrayed recessed slats behind a dark `MAT_*_Recess` backing plate;
  - **Cables, hoses & glowing conduits**: `rk.create_cable_or_pipe(name, points, radius=0.02, mat=...)` (zero hand-modeling!);
  - **Rubber gaskets / joint bellows**: stacked dark matte (`roughness=0.82`) torus rings between limb segments.

## 3. 3-Layer Environment Composition (Zero Empty Voids!)

Every 3D shot must read with spatial depth from the camera:

| Depth Layer | Content & Role | Detail Density |
| :--- | :--- | :--- |
| **Foreground** | Subtle edge framing props (desk corner, foreground plant/console, rail, soft out-of-focus silhouette) | Medium (keeps lens depth) |
| **Midground (Hero Zone)** | Grounded stage/plinth/workbench/deck (`z = 0.0`) + hero character/product + 2–4 storytelling props | High (focal contrast) |
| **Background** | Architectural backdrop, cyclorama sweep, distant modular silhouettes, light panels, subtle volumetric haze | Low & desaturated (lets hero pop!) |

### Composition Principles
- **Scale Cues**: Anchor hero scale with familiar reference cues (workbench edge, studio plinth, architectural doorway `2.1m`, railing `1.0m`, desk height `0.75m`).
- **Leading Lines**: Use floor seams, light strips, cable runs, or desk edges to direct viewer eyes cleanly toward the hero.
- **Negative Space**: Leave clean visual breathing zones around the hero's head and along the **bottom 14% subtitle safe area** — never clutter behind the subject's silhouette!

## 4. Blender 5.3 Geometry Nodes Patterns

1. **Surface Scatter (`rk.scatter_instances_gn`)**:
   - Uses `GeometryNodeDistributePointsOnFaces (POISSON)` + upward-normal slope mask (`Normal.Z > 0.7`) + `GeometryNodeInstanceOnPoints` with exposed seed, random Z rotation (`0..2π`), and uniform scale range (`0.8..1.25`).
   - Great for rocks, pebbles, foliage tufts, workbench screws/chips, or diorama terrain dressing. Cap scatter count cleanly (≤ 300–800 instances) for fast Metal GPU renders!
2. **Parametric Cables / Pipes (`rk.create_cable_or_pipe`)**:
   - NURBS curve -> `GeometryNodeCurveToMesh` with circular profile (`Fill Caps=True`) -> `GeometryNodeSetMaterial`.
3. **Modular Architectural Grids**:
   - Snap repeating walls, columns, or floor slabs to clean `0.5m` / `1.0m` / `2.0m` intervals and reuse shared `mesh.data` instances so memory stays tiny and per-object `Object Info.Random` panel variation works automatically!
