# Materials, Procedural Shaders, Cinematic Lighting, Camera Language & 5.3 Compositor

## 1. Grounded PBR Value Reference (Avoid Plastic / Washed-Out CG!)

Never use pure black `(0, 0, 0)` or pure white `(1, 1, 1)` on dielectric surfaces; keep adjacent hull/armor panels separated by **ΔL ≥ 15% luminance contrast** plus a dark `MAT_*_Recess` (`(0.06, 0.06, 0.08)`, `roughness=0.75`) for seams and vents!

| Material | Base Color (RGB) | Metallic | Roughness | Extra 5.3 Sockets |
| :--- | :--- | :---: | :---: | :--- |
| **Polished Chrome / Steel** | `(0.84, 0.85, 0.87)` | `1.0` | `0.06–0.15` | — |
| **Brushed Aluminum / Titanium** | `(0.68, 0.71, 0.75)` | `1.0` | `0.26–0.42` | Procedural noise bump `0.04` |
| **Copper / Brass** | `(0.92, 0.60, 0.42)` | `1.0` | `0.28–0.40` | — |
| **Gold Accent** | `(0.96, 0.74, 0.32)` | `1.0` | `0.22–0.32` | — |
| **Satin Painted Metal / Ceramic** | *(palette color)* | `0.0` | `0.25–0.38` | `Coat Weight = 0.35–0.6` |
| **Matte Industrial Paint** | *(palette color)* | `0.0` | `0.48–0.65` | `rk.make_weathered_pbr_material` |
| **Warm Oak / Walnut Wood** | `(0.44, 0.27, 0.14)` / `(0.14, 0.09, 0.06)` | `0.0` | `0.42–0.60` | `Coat Weight = 0.25` |
| **Matte Rubber / Joint Bellows** | `(0.04, 0.04, 0.05)` | `0.0` | `0.78–0.88` | — |
| **Architectural Concrete** | `(0.42, 0.41, 0.39)` | `0.0` | `0.85–0.94` | Noise bump `0.08` |
| **Fabric / Felt** | *(palette color)* | `0.0` | `0.80–0.92` | `Sheen Weight = 0.35` |
| **Clear / Frosted Glass** | `(0.95, 0.98, 1.0)` | `0.0` | `0.02` / `0.26` | `Transmission Weight = 1.0`, `IOR = 1.45` |

## 2. 70-20-10 Color Palette Architecture

Follow **70% neutral/dominant base + 20% secondary structural tone + 10% saturated focal/emissive accent** (desaturate background relative to hero):

| Style Mood | 70% Primary | 20% Secondary | 10% Focal Accent | Backdrop / Shadow |
| :--- | :--- | :--- | :--- | :--- |
| **Cozy Stylized / Maker** | Warm Cream `#F0E6D3` | Sage / Teal `#629487` | Terracotta / Coral `#D96B43` | Warm Oak / Soft Sky |
| **Clean Tech / Robot** | Ceramic White `#DCE3EC` | Slate Cobalt `#2E5894` | Cyan Glow `#20D8FF` | Bright Studio Cyclorama |
| **Sci-Fi Mecha / Industrial** | Titanium Gray `#667584` | Dark Gunmetal `#262D38` | Safety Orange `#E87424` + Cyan `#00DDFF` | Deep Slate `#141B29` |
| **Minimal Product / Arch** | Alabaster `#ECEBE8` | Brushed Alu `#9AA0A8` | Warm Brass `#C89D54` | Soft Neutral Gradient |

## 3. Procedural Shading Recipes (1-Line `rk` Helpers)

- **Weathered / Grounded PBR (`rk.make_weathered_pbr_material`)**: Automatically wires `Object Info (Random)` panel value variation + `Ambient Occlusion` cavity dirt + `Geometry (Pointiness) × Noise` edge wear + roughness breakup + subtle bump. Ideal for mecha, industrial props, stone, wood, and hero robots!
- **Stylized Rim-Lit Look (`rk.make_stylized_toon_material`)**: Soft low-specular shading + `Layer Weight (Facing)` warm/cool rim glow — makes stylized characters pop cleanly against any background in Cycles & EEVEE AgX.
- **Emissive Isolation Rule**: Always create unique `MAT_LightInst_*` materials for eyes, visors, LED strips, or energy cores that pulse with audio. **Never** animate emission on shared hull/body materials!

## 4. Motivated Cinematic Lighting & Volumetrics

### Color Temperature Guide
- **Candle / Warm Practical (`1800–2700K`)**: `(1.0, 0.68, 0.36)`
- **Warm Tungsten / Golden Hour (`3200K`)**: `(1.0, 0.86, 0.68)`
- **Clean Studio Daylight (`5500K`)**: `(1.0, 0.97, 0.94)`
- **Cool Tech / Overcast Fill (`6800K`)**: `(0.80, 0.90, 1.0)`
- **Moonlight / Sci-Fi Rim (`8500K`)**: `(0.58, 0.78, 1.0)`

### Proven Light Rigs
1. **Studio 3-Point Hero**: Key Area (`45°` elevation, `30°` side, `5500K`), Fill Area (opposite side, `25–35%` of key energy, larger/softer), Rim Area/Spot (`135°` behind-above, warm or cyan contrast for crisp silhouette edge separation!).
2. **Product Showcase**: Oversized overhead/side softbox (`2–3m` Area) + dual left/right rear rim strips + curved gradient cyclorama + Poly Haven studio HDRI (`strength = 0.6–0.9`).
3. **Atmospheric Light Shafts (`rk.setup_volumetric_atmosphere`)**: Use a **bounded volume box** (`density = 0.008–0.015`, `anisotropy = 0.55–0.70`) around the stage rather than infinite World Volume Scatter so distant Sun/HDRI rays stay bright and crisp!

## 5. Lens Language, Camera Moves & 5.3 Compositor Post

### Focal Length & Depth-of-Field Language
| Shot Intent | Focal Length | Aperture (DoF) | Usage |
| :--- | :---: | :---: | :--- |
| **Establishing / World Reveal** | `24–32mm` | `f/5.6–f/8` (deep) | Show full diorama, workbench, or sci-fi hangar scale |
| **Hero Storytelling / Product** | `38–50mm` | `f/3.5–f/4.5` | Natural perspective, balanced character + environment |
| **Emotional Beat / Detail Close-Up** | `65–85mm` | `f/2.4–f/2.8` (shallow) | Flattering compression, soft background bokeh on hero details |

### Motivated Camera Moves
- **Orbit (`rk.animate_camera_arc`)**: Smooth 15°–35° arc for product/character reveal (use smoothstep ease-in/out; never spin dizzyingly!).
- **Dolly-In / Reveal**: Slowly push in toward hero during key narration emphasis.
- **Crane / Pedestal Lift**: Rise gently from low angle to establish monumental scale (mecha/architecture).
- **Multi-Camera Cuts (`rk.bind_camera_marker`)**: Pair 2–3 complementary cameras across acts (`Act1_Wide` -> `Act2_Hero` -> `Act3_Close`) synced to exact `audio_manifest.json` scene start frames!

### Blender 5.3 Compositor Beauty Stack (`rk.setup_compositor_beauty_stack`)
- Call `rk.setup_compositor_beauty_stack(glare_type="Fog Glow", glare_strength=0.18, glare_threshold=1.25)` to add subtle filmic bloom around glowing eyes/cores/highlights + AgX-aware Lift/Gamma/Gain balance without crushing shadows or over-glowing bright whites!
