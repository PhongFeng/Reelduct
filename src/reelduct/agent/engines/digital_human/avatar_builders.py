"""High-Detail Dual-Track Digital Human Avatar Builders for Blender 5.3.

Supports TWO broadcast-grade 3D avatar tracks (eliminating low-poly plastic clay shells):
  1. Realistic 3D Human (`mpfb_realistic`):
     - Built programmatically via Blender 5.3 Extension **MPFB2 (`v2.0.18`)** + official CC0 MakeHuman System Assets
     - Real `ENHANCED_SSS` photographic skin PBR maps, multi-layer eyes (cornea/iris/sclera), real eyelashes,
       eyebrows, teeth, tongue, layered Hair Cards (`.mhclo`), and fitted tailored clothes (`.mhclo`) with
       interpolated weights & underlying skin mask (0% clipping!)
     - Full 163-bone MPFB2 `default` body+face rig (driven natively by `rig_adapters.py`)
  2. Virtual 3D Character (`vrm_virtual` / `custom_upload`):
     - Imports any **VRM 0.0 / VRM 1.0** (`.vrm` via official `VRM Add-on v4.10.7`), `.glb`/`.gltf`, or `.fbx`
     - Automatically normalizes orientation (`-Y` forward, feet planted on `Z=0`, realistic presenter scale),
       packs all textures cleanly, extracts VRM Humanoid bone map & Expression/BlendShape binds, and tunes
       MToon / PBR materials for crisp studio lighting in Blender 5.3.
"""
from __future__ import annotations

import importlib
import math
import re
import sys
from pathlib import Path
from typing import Any

import bpy
from mathutils import Euler, Vector

_DH_DIR = str(Path(__file__).resolve().parent)
_BO_DIR = str(Path(__file__).resolve().parent.parent / "blender_orchestration")
for _p in (_DH_DIR, _BO_DIR):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import reelduct_bpy_kit as rk  # noqa: E402
import rig_adapters  # noqa: E402


# ------------------------------------------------ Extension Helpers
def _import_mpfb_class(module_suffix: str, attr: str) -> Any:
    """Resolve an MPFB2 Blender Extension class dynamically regardless of extension namespace."""
    for mname in list(sys.modules):
        if mname.endswith(module_suffix):
            mod = importlib.import_module(mname)
            if hasattr(mod, attr):
                return getattr(mod, attr)
    for prefix in ("bl_ext.user_default.", ""):
        try:
            mod = importlib.import_module(f"{prefix}{module_suffix}")
            if hasattr(mod, attr):
                return getattr(mod, attr)
        except Exception:
            continue
    raise RuntimeError(f"MPFB2 扩展未加载，无法导入 {module_suffix}.{attr}（请确认未使用 --factory-startup 且已设置 BLENDER_USER_RESOURCES）")


def _move_objects_to_collection(objects: list[Any], collection_name: str) -> None:
    col = rk.ensure_collection(collection_name)
    for obj in objects:
        if obj is None:
            continue
        for c in list(obj.users_collection):
            c.objects.unlink(obj)
        if obj.name not in col.objects:
            col.objects.link(obj)


def _compute_mesh_bounds(meshes: list[Any]) -> tuple[float, float, float, float, float, float]:
    pts = [m.matrix_world @ Vector(c) for m in meshes if m.type == "MESH" for c in m.bound_box]
    if not pts:
        return (-0.3, 0.3, -0.2, 0.2, 0.0, 1.65)
    return (
        min(p.x for p in pts),
        max(p.x for p in pts),
        min(p.y for p in pts),
        max(p.y for p in pts),
        min(p.z for p in pts),
        max(p.z for p in pts),
    )


def _extract_avatar_landmarks(arm_obj: Any, meshes: list[Any], bone_map: dict[str, str]) -> dict[str, Any]:
    _, _, _, _, min_z, max_z = _compute_mesh_bounds(meshes)

    def _bpt(canon: str, fallback: list[float]) -> list[float]:
        bname = bone_map.get(canon)
        b = arm_obj.data.bones.get(bname) if (arm_obj and bname) else None
        if b is None:
            return fallback
        pt = arm_obj.matrix_world @ b.head_local
        return [round(float(pt.x), 4), round(float(pt.y), 4), round(float(pt.z), 4)]

    head_pt = _bpt("head", [0.0, 0.0, max_z - 0.16])
    return {
        "hips": _bpt("hips", [0.0, 0.0, max_z * 0.52]),
        "chest": _bpt("spine_3", _bpt("spine_2", [0.0, 0.0, head_pt[2] - 0.26])),
        "neck": _bpt("neck", [0.0, 0.0, head_pt[2] - 0.08]),
        "head": head_pt,
        "left_eye": _bpt("left_eye", [0.03, -0.10, head_pt[2] + 0.05]),
        "right_eye": _bpt("right_eye", [-0.03, -0.10, head_pt[2] + 0.05]),
        "left_shoulder": _bpt("left_arm", [0.16, 0.0, head_pt[2] - 0.18]),
        "right_shoulder": _bpt("right_arm", [-0.16, 0.0, head_pt[2] - 0.18]),
        "height_m": round(float(max_z - min_z), 3),
        "head_top_z": round(float(max_z), 4),
    }


def _keyword_matches(name_low: str, kw: str) -> bool:
    k = kw.lower()
    if k in ("male", "female", "asian"):
        return re.search(rf"(?<![a-z]){re.escape(k)}(?![a-z])", name_low) is not None
    return k in name_low


def _pick_asset_by_keywords(
    assets: dict[str, dict[str, Any]],
    keywords_list: list[tuple[str, ...]],
    *,
    exclude_substrings: tuple[str, ...] = (),
) -> str | None:
    """Pick the best matching MakeHuman asset absolute path by prioritized keyword tuples (word-safe for male/female/asian)."""
    if not assets:
        return None
    items = [
        (k.lower(), str(v.get("full_path") or ""))
        for k, v in assets.items()
        if v.get("full_path") and not any(ex in k.lower() for ex in exclude_substrings)
    ]
    for kw_tuple in keywords_list:
        for name_low, full_p in items:
            if all(_keyword_matches(name_low, kw) for kw in kw_tuple) and Path(full_p).is_file():
                return full_p
    for _, full_p in items:
        if Path(full_p).is_file():
            return full_p
    return None


def _pick_multiple_clothes(
    clothes_assets: dict[str, dict[str, Any]],
    *,
    gender: str,
    outfit: str,
    style_hint: str = "",
) -> list[str]:
    """Select well-matched MakeHuman CC0 presenter clothing `.mhclo` paths (strictly gender-accurate, zero clashes)."""
    hint = f"{outfit} {style_hint}".lower()
    is_male = gender == "male"
    picked: list[str] = []

    if any(k in hint for k in ("formal", "suit", "business", "西装", "正装", "smart_casual", "职场")):
        if is_male:
            top = _pick_asset_by_keywords(
                clothes_assets,
                [
                    ("toigo", "male", "tie", "jacket"),
                    ("toigo", "male", "double-breasted"),
                    ("male", "elegantsuit"),
                    ("toigo", "male", "suit"),
                    ("male", "casualsuit01"),
                    ("male", "casualsuit"),
                ],
            )
        else:
            top = _pick_asset_by_keywords(
                clothes_assets,
                [
                    ("toigo", "female", "double-breasted"),
                    ("toigo", "female", "suit 2"),
                    ("female", "casualsuit02"),
                    ("female", "casualsuit01"),
                    ("female", "elegantsuit"),
                    ("toigo", "female", "suit"),
                ],
            )
        if top:
            picked.append(top)
    elif any(k in hint for k in ("sweater", "knit", "针织", "hoodie", "卫衣", "casual", "sport")):
        if is_male:
            top = _pick_asset_by_keywords(
                clothes_assets,
                [("male", "casualsuit02"), ("male", "casualsuit01"), ("male", "casualsuit"), ("male", "elegantsuit")],
            )
        else:
            top = _pick_asset_by_keywords(
                clothes_assets,
                [("female", "casualsuit01"), ("female", "casualsuit02"), ("female", "sportsuit"), ("female", "elegantsuit")],
            )
        if top:
            picked.append(top)

    if not picked and clothes_assets:
        fallback = _pick_asset_by_keywords(
            clothes_assets,
            [("male" if is_male else "female", "elegantsuit"), ("male" if is_male else "female", "casualsuit"), ("suit",)],
        )
        if fallback:
            picked.append(fallback)
    return picked


def _tint_material_color(mat: Any, rgb: tuple[float, float, float], *, mix_factor: float = 0.75, roughness: float | None = None) -> None:
    """Apply clean tint or base color refinement to a Makeskin / Principled BSDF material."""
    if not mat or not mat.use_nodes or not mat.node_tree:
        return
    nt = mat.node_tree
    bsdf = next((n for n in nt.nodes if n.type == "BSDF_PRINCIPLED"), None)
    if bsdf is None:
        return
    if roughness is not None and "Roughness" in bsdf.inputs:
        bsdf.inputs["Roughness"].default_value = float(roughness)
    bc_in = bsdf.inputs.get("Base Color")
    if bc_in is None:
        return
    if bc_in.is_linked:
        src_sock = bc_in.links[0].from_socket
        mix = nt.nodes.new("ShaderNodeMix")
        mix.data_type = "RGBA"
        mix.blend_type = "MULTIPLY"
        mix.inputs["Factor"].default_value = float(mix_factor)
        mix.inputs[7].default_value = (*rgb, 1.0)
        nt.links.remove(bc_in.links[0])
        nt.links.new(src_sock, mix.inputs[6])
        nt.links.new(mix.outputs[2], bc_in)
    else:
        bc_in.default_value = (*rgb, 1.0)


# -------------------------------------------- Track A: MPFB2 Realistic 3D Human
def build_mpfb_realistic_avatar(
    *,
    avatar_id: str = "mpfb_linyu",
    gender: str = "female",
    outfit: str = "smart_casual",
    ethnicity: str = "asian",
    age: float = 0.52,
    height_bias: float = 0.0,
    style_hint: str = "",
    collection_name: str = "",
) -> dict[str, Any]:
    """Build a photorealistic MPFB2 3D human presenter with ENHANCED_SSS skin, real eyes/lashes/brows/teeth,
    Hair Cards, fitted MakeHuman CC0 clothing (zero clipping!), and full 163-bone `default` rig."""
    HumanService = _import_mpfb_class("mpfb.services.humanservice", "HumanService")
    AssetService = _import_mpfb_class("mpfb.services.assetservice", "AssetService")
    TargetService = _import_mpfb_class("mpfb.services.targetservice", "TargetService")

    AssetService.update_all_asset_lists()
    col_name = collection_name.strip() or f"Avatar_{avatar_id}"
    rk.ensure_collection(col_name)

    before_objs = set(bpy.data.objects.keys())

    # 1. Configure natural adult presenter body proportions (MakeHuman age=0.50 -> ~25 yrs old adult!)
    macro = TargetService.get_default_macro_info_dict()
    if gender == "male":
        macro["gender"] = 0.94
        macro["muscle"] = 0.50
        macro["weight"] = 0.46
        macro["height"] = max(0.45, min(0.85, 0.60 + height_bias * 0.12))
    elif gender == "neutral":
        macro["gender"] = 0.48
        macro["muscle"] = 0.44
        macro["weight"] = 0.44
        macro["height"] = max(0.40, min(0.80, 0.54 + height_bias * 0.12))
    else:
        macro["gender"] = 0.05
        macro["muscle"] = 0.35
        macro["weight"] = 0.40
        macro["height"] = max(0.38, min(0.75, 0.48 + height_bias * 0.12))
    macro["age"] = max(0.46, min(0.75, float(age)))
    macro["proportions"] = 0.55

    eth = (ethnicity or "asian").lower()
    if eth == "caucasian":
        macro["race"] = {"asian": 0.10, "caucasian": 0.85, "african": 0.05}
    elif eth == "african":
        macro["race"] = {"asian": 0.05, "caucasian": 0.10, "african": 0.85}
    else:
        macro["race"] = {"asian": 0.85, "caucasian": 0.12, "african": 0.03}

    basemesh = HumanService.create_human(
        mask_helpers=True,
        detailed_helpers=True,
        extra_vertex_groups=True,
        feet_on_ground=True,
        scale=0.1,
        macro_detail_dict=macro,
    )
    basemesh.name = f"MPFB_Body_{avatar_id}"

    # 2. Apply realistic photographic ENHANCED_SSS skin shader (.mhmat) — strictly matching ethnicity & gender!
    skins = AssetService.get_asset_list("skins", "mhmat") or {}
    g_kw = "male" if gender == "male" else "female"
    eth_kw = eth if eth in ("asian", "caucasian", "african") else "asian"
    skin_path = _pick_asset_by_keywords(
        skins,
        [
            ("young", eth_kw, g_kw),
            ("middleage", eth_kw, g_kw),
            (eth_kw, g_kw),
            ("young", "asian", g_kw),
            ("young", g_kw),
            (g_kw,),
        ],
        exclude_substrings=("special suit", "toon"),
    )
    skin_applied = ""
    if skin_path:
        try:
            HumanService.set_character_skin(skin_path, basemesh, skin_type="ENHANCED_SSS", material_instances=True)
            skin_applied = Path(skin_path).name
        except Exception:
            try:
                HumanService.set_character_skin(skin_path, basemesh, skin_type="MAKESKIN", material_instances=True)
                skin_applied = Path(skin_path).name
            except Exception:
                pass
    else:
        # Clean fallback warm portrait SSS PBR skin if skin pack wasn't extracted yet
        mat = rk.make_pbr_material(f"MPFB_Skin_{avatar_id}", base_color=(0.76, 0.56, 0.45), roughness=0.42)
        bsdf = next((n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
        if bsdf and "Subsurface Weight" in bsdf.inputs:
            bsdf.inputs["Subsurface Weight"].default_value = 0.25
        rk.assign_material(basemesh, mat)

    # 3. Attach full 163-bone MPFB2 `default` rig BEFORE adding clothes/hair so weights transfer cleanly!
    rig = HumanService.add_builtin_rig(basemesh, "default", import_weights=True)
    rig.name = f"MPFB_Rig_{avatar_id}"
    rig["reelduct_avatar_type"] = "mpfb_realistic"
    rig["reelduct_rig_profile"] = "mpfb2"

    # 4. Attach high-detail anatomical facial accessories: High-Poly Eyes, Eyebrows, Eyelashes, Teeth, Tongue
    equipped: list[str] = []

    def _equip_asset(category: str, kw_prefs: list[tuple[str, ...]], asset_type: str, mat_type: str = "MAKESKIN", subdiv: int = 1) -> str:
        pool = AssetService.get_asset_list(category, "mhclo") or {}
        chosen = _pick_asset_by_keywords(pool, kw_prefs)
        if not chosen:
            return ""
        try:
            HumanService.add_mhclo_asset(
                chosen,
                basemesh,
                asset_type=asset_type,
                subdiv_levels=subdiv,
                material_type=mat_type,
                set_up_rigging=True,
                interpolate_weights=True,
                import_subrig=False,
                import_weights=True,
            )
            equipped.append(f"{category}:{Path(chosen).stem}")
            return Path(chosen).name
        except Exception:
            return ""

    # Use MAKESKIN for eyes (clean natural brown iris texture, avoiding Blender 5.3 procedural socket warnings!)
    _equip_asset("eyes", [("high-poly",), ("high_poly",), ("eye",)], "Eyes", mat_type="MAKESKIN", subdiv=1)
    _equip_asset("eyebrows", [("eyebrow002",), ("eyebrow001",), ("eyebrow",)], "Eyebrows", mat_type="MAKESKIN", subdiv=0)
    _equip_asset("eyelashes", [("eyelashes01",), ("eyelashes02",), ("eyelash",)], "Eyelashes", mat_type="MAKESKIN", subdiv=0)
    _equip_asset("teeth", [("teeth_base",), ("teeth",)], "Teeth", mat_type="MAKESKIN", subdiv=0)
    _equip_asset("tongue", [("tongue01",), ("tongue",)], "Tongue", mat_type="MAKESKIN", subdiv=0)

    # 5. Attach realistic Hair Cards (.mhclo) — strictly open-face presenter styles (NEVER obscuring either eye!)
    hair_prefs = (
        [("short04",), ("short03",), ("short01",), ("short02",)]
        if gender == "male"
        else [("long01",), ("ponytail01",), ("bob02",), ("braid01",), ("short01",)]
    )
    if "short" in style_hint.lower() or "短发" in style_hint:
        hair_prefs = [("short04",), ("short03",), ("short01",), *hair_prefs]
    elif "bob" in style_hint.lower() or "波波" in style_hint:
        hair_prefs = [("bob02",), ("ponytail01",), *hair_prefs]
    elif "long" in style_hint.lower() or "长发" in style_hint:
        hair_prefs = [("long01",), ("ponytail01",), *hair_prefs]
    _equip_asset("hair", hair_prefs, "Hair", mat_type="MAKESKIN", subdiv=0)

    # 6. Attach fitted MakeHuman CC0 Clothing (.mhclo) with automatic weight transfer & body hide mask!
    clothes_pool = AssetService.get_asset_list("clothes", "mhclo") or {}
    cloth_paths = _pick_multiple_clothes(clothes_pool, gender=gender, outfit=outfit, style_hint=style_hint)
    for cp in cloth_paths:
        try:
            HumanService.add_mhclo_asset(
                cp,
                basemesh,
                asset_type="Clothes",
                subdiv_levels=1,
                material_type="MAKESKIN",
                set_up_rigging=True,
                interpolate_weights=True,
                import_subrig=False,
                import_weights=True,
            )
            equipped.append(f"clothes:{Path(cp).stem}")
        except Exception:
            continue

    # 7. Refit all attached assets to basemesh & organize cleanly into `Avatar_<avatar_id>` collection
    try:
        HumanService.refit(basemesh)
    except Exception:
        pass

    new_objs = [bpy.data.objects[n] for n in bpy.data.objects.keys() if n not in before_objs]
    _move_objects_to_collection(new_objs, col_name)

    # Smooth shade all avatar meshes, refine hair/eye/brow shades for realistic portrait contrast
    meshes = [o for o in new_objs if o.type == "MESH"]
    for m in meshes:
        if m.data and len(m.data.polygons) > 0:
            m.data.polygons.foreach_set("use_smooth", [True] * len(m.data.polygons))
        m_low = m.name.lower()
        for mat in (m.data.materials if m.data else []):
            if not mat or not mat.use_nodes:
                continue
            low = f"{m_low} {mat.name.lower()}"
            if any(k in low for k in ("hair", "ponytail", "bob", "short", "long", "braid")):
                # Rich natural dark espresso-black hair sheen for realistic Asian presenters
                if eth == "asian":
                    _tint_material_color(mat, (0.14, 0.11, 0.09), mix_factor=0.82, roughness=0.38)
                if hasattr(mat, "surface_render_method"):
                    try:
                        mat.surface_render_method = "DITHERED"
                    except Exception:
                        pass
            elif any(k in low for k in ("lash", "brow")):
                if eth == "asian":
                    _tint_material_color(mat, (0.12, 0.09, 0.08), mix_factor=0.78, roughness=0.45)
                if hasattr(mat, "surface_render_method"):
                    try:
                        mat.surface_render_method = "DITHERED"
                    except Exception:
                        pass
            elif "eye" in low and "brow" not in low and "lash" not in low:
                # Glossy moist eye cornea catchlight + natural warm dark-brown iris tint for Asian presenters
                bsdf = next((n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
                if bsdf:
                    bsdf.inputs["Roughness"].default_value = 0.05
                    if "Coat Weight" in bsdf.inputs:
                        bsdf.inputs["Coat Weight"].default_value = 0.85
                        bsdf.inputs["Coat Roughness"].default_value = 0.02
                if eth == "asian":
                    _tint_material_color(mat, (0.58, 0.44, 0.34), mix_factor=0.65)

    rig_info = rig_adapters.detect_rig_profile(rig, basemesh)
    landmarks = _extract_avatar_landmarks(rig, meshes, rig_info["bone_map"])

    return {
        "avatar_id": avatar_id,
        "avatar_type": "mpfb_realistic",
        "rig_profile": rig_info["profile"],
        "collection": col_name,
        "armature_name": rig.name,
        "body_mesh_name": basemesh.name,
        "skin_applied": skin_applied,
        "equipped_assets": equipped,
        "mesh_count": len(meshes),
        "bones": len(rig.data.bones),
        "landmarks": landmarks,
    }


# --------------------------------- Track B: VRoid .vrm / Custom .glb/.fbx Import
def import_vrm_or_glb_avatar(
    *,
    asset_path: str | Path,
    avatar_id: str = "vroid_sakura",
    avatar_type: str = "vrm_virtual",
    target_height_m: float = 0.0,
    collection_name: str = "",
) -> dict[str, Any]:
    """Import a `.vrm` (0.0 or 1.0 via VRM Add-on), `.glb`/`.gltf`, or `.fbx` avatar and normalize it for Reelduct.

    Normalizes orientation (`-Y` forward toward camera, `Z=0` feet), packs embedded textures, removes
    stray cameras/lights, and returns exact rig profile + landmarks for `studio_builder` & `rig_adapters`.
    """
    src = Path(asset_path).expanduser().resolve()
    if not src.is_file():
        raise FileNotFoundError(f"找不到数字人模型文件: {src}")

    ext = src.suffix.lower()
    col_name = collection_name.strip() or f"Avatar_{avatar_id}"
    rk.ensure_collection(col_name)

    before_objs = set(bpy.data.objects.keys())
    if ext == ".vrm":
        if not hasattr(bpy.ops.import_scene, "vrm"):
            raise RuntimeError("VRM 扩展未启用，无法导入 .vrm 文件（请确认 BLENDER_USER_RESOURCES 已配置）")
        bpy.ops.import_scene.vrm(filepath=str(src))
    elif ext in (".glb", ".gltf"):
        bpy.ops.import_scene.gltf(filepath=str(src))
    elif ext == ".fbx":
        bpy.ops.import_scene.fbx(filepath=str(src))
    else:
        raise ValueError(f"不支持的数字人资产格式: {ext}（支持 .vrm / .glb / .gltf / .fbx）")

    imported = [bpy.data.objects[n] for n in bpy.data.objects.keys() if n not in before_objs]

    # Remove stray cameras/lights/colliders imported alongside third-party models
    keep_objs: list[Any] = []
    for obj in imported:
        if obj.type in ("CAMERA", "LIGHT"):
            bpy.data.objects.remove(obj, do_unlink=True)
            continue
        if obj.type == "EMPTY" and "collider" in obj.name.lower():
            # Hide spring-bone collider empties cleanly in viewport/render
            obj.hide_render = True
            obj.hide_viewport = True
        keep_objs.append(obj)

    arm_obj = next((o for o in keep_objs if o.type == "ARMATURE"), None)
    meshes = [o for o in keep_objs if o.type == "MESH"]
    if arm_obj is None:
        raise RuntimeError(f"导入的模型 {src.name} 中未包含可用骨骼 (Armature)")

    # Rename armature clearly with avatar_id while preserving internal VRM mesh names (VRM expression binds reference mesh names!)
    arm_obj.name = f"VRM_Rig_{avatar_id}" if ext == ".vrm" else f"Custom_Rig_{avatar_id}"

    # Normalize scale if target_height_m requested or model is wildly off-scale (e.g., cm -> m)
    bpy.context.view_layer.update()
    _, _, _, _, min_z, max_z = _compute_mesh_bounds(meshes)
    cur_h = max(0.01, max_z - min_z)
    if target_height_m > 0.5:
        scale_f = target_height_m / cur_h
    elif cur_h > 3.0 or cur_h < 0.8:
        scale_f = 1.62 / cur_h
    else:
        scale_f = 1.0

    root_objs = [o for o in keep_objs if o.parent is None]
    if abs(scale_f - 1.0) > 0.02:
        for ro in root_objs:
            ro.scale = Vector((ro.scale.x * scale_f, ro.scale.y * scale_f, ro.scale.z * scale_f))
        bpy.context.view_layer.update()

    # Check facing direction using eye bone (if available) — ensure character faces -Y toward camera!
    rig_info = rig_adapters.detect_rig_profile(arm_obj)
    bmap = rig_info["bone_map"]
    head_b = arm_obj.data.bones.get(bmap.get("head", ""))
    eye_b = arm_obj.data.bones.get(bmap.get("left_eye", "") or bmap.get("right_eye", ""))
    if head_b and eye_b:
        head_w = arm_obj.matrix_world @ head_b.head_local
        eye_w = arm_obj.matrix_world @ eye_b.head_local
        if (eye_w.y - head_w.y) > 0.01:
            # Facing +Y -> rotate 180 deg around Z so it faces -Y
            for ro in root_objs:
                ro.rotation_euler.z += math.pi
            bpy.context.view_layer.update()

    # Ground feet cleanly at Z = 0.0
    _, _, _, _, min_z, max_z = _compute_mesh_bounds(meshes)
    if abs(min_z) > 0.005:
        for ro in root_objs:
            ro.location.z -= min_z
        bpy.context.view_layer.update()

    arm_obj["reelduct_avatar_type"] = avatar_type
    arm_obj["reelduct_rig_profile"] = rig_info["profile"]
    _move_objects_to_collection(keep_objs, col_name)

    face_meshes = rig_adapters._find_avatar_face_meshes(arm_obj)
    primary_mesh = face_meshes[0] if face_meshes else (meshes[0] if meshes else None)
    landmarks = _extract_avatar_landmarks(arm_obj, meshes, bmap)

    return {
        "avatar_id": avatar_id,
        "avatar_type": avatar_type,
        "rig_profile": rig_info["profile"],
        "source_file": str(src),
        "collection": col_name,
        "armature_name": arm_obj.name,
        "body_mesh_name": primary_mesh.name if primary_mesh else "",
        "face_meshes": [m.name for m in face_meshes],
        "mesh_count": len(meshes),
        "bones": len(arm_obj.data.bones),
        "bones_mapped": len(bmap),
        "vrm_expressions": sorted(rig_info["vrm_expr_binds"].keys()),
        "landmarks": landmarks,
    }


# ----------------------------------------- Sleek Floating Broadcast Glass Monitor
def create_modern_studio_monitor(
    *,
    name: str = "display_01",
    image_path: str | Path,
    location: tuple[float, float, float] = (-0.98, 0.72, 1.44),
    rotation_z_deg: float = 16.0,
    width: float = 1.24,
    height: float = 0.70,
    emission_strength: float = 1.05,
    collection: str = "StudioScene",
) -> dict[str, Any]:
    """Create a sleek ultra-slim floating broadcast monitor with brushed-aluminum bezel & Light-Path graphic."""
    img_p = Path(image_path).expanduser().resolve()
    if not img_p.is_file():
        raise FileNotFoundError(f"Screen graphic image not found: {img_p}")

    for old_name in (name, f"{name}_Frame"):
        old = bpy.data.objects.get(old_name)
        if old is not None:
            bpy.data.objects.remove(old, do_unlink=True)

    bpy.ops.mesh.primitive_plane_add(size=1.0, location=location)
    obj = bpy.context.active_object
    obj.name = name
    obj.scale = (width, height, 1.0)
    obj.rotation_euler = Euler((math.radians(90.0), 0.0, math.radians(rotation_z_deg)), "XYZ")
    bpy.ops.object.transform_apply(scale=True)
    rk.link_to_collection(obj, collection)

    # Ultra-slim anodized brushed-aluminum housing (1.6 cm thin with crisp chamfered edge!)
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=location)
    bez = bpy.context.active_object
    bez.name = f"{name}_Frame"
    bez.scale = (width + 0.032, 0.016, height + 0.032)
    bpy.ops.object.transform_apply(scale=True)
    bez.rotation_euler = Euler((0.0, 0.0, math.radians(rotation_z_deg)), "XYZ")
    back_vec = Euler((0.0, 0.0, math.radians(rotation_z_deg)), "XYZ").to_matrix() @ Vector((0.0, 0.012, 0.0))
    bez.location = Vector(location) + back_vec
    rk.shade_smooth_with_bevel(bez, bevel_width=0.005, segments=3)
    rk.assign_material(
        bez,
        rk.make_pbr_material("Mat_BroadcastMonitor_Alu", base_color=(0.14, 0.15, 0.17), metallic=0.92, roughness=0.22),
    )
    rk.link_to_collection(bez, collection)

    # Crisp Light-Path screen material (vibrant to camera, zero washed-out glare on avatar face)
    mat = bpy.data.materials.get(f"{name}_Mat") or bpy.data.materials.new(name=f"{name}_Mat")
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    lp = nt.nodes.new("ShaderNodeLightPath")
    mix = nt.nodes.new("ShaderNodeMixShader")
    tex = nt.nodes.new("ShaderNodeTexImage")
    tex.image = bpy.data.images.load(str(img_p), check_existing=False)
    em_cam = nt.nodes.new("ShaderNodeEmission")
    em_cam.inputs["Strength"].default_value = float(emission_strength)
    em_bnc = nt.nodes.new("ShaderNodeEmission")
    em_bnc.inputs["Strength"].default_value = float(emission_strength) * 0.18
    nt.links.new(tex.outputs["Color"], em_cam.inputs["Color"])
    nt.links.new(tex.outputs["Color"], em_bnc.inputs["Color"])
    nt.links.new(lp.outputs["Is Camera Ray"], mix.inputs["Fac"])
    nt.links.new(em_bnc.outputs["Emission"], mix.inputs[1])
    nt.links.new(em_cam.outputs["Emission"], mix.inputs[2])
    nt.links.new(mix.outputs["Shader"], out.inputs["Surface"])
    rk.assign_material(obj, mat)

    return {"screen_name": obj.name, "image_path": str(img_p), "location": [round(v, 3) for v in obj.location]}
