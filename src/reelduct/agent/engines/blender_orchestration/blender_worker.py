"""Persistent Headless Blender 5.3 Worker Daemon (Unix Domain Socket JSON-RPC).

Launched by `BlenderOrchestrationEngine` via:
    Blender -b --gpu-backend metal -noaudio --factory-startup \
        --python blender_worker.py -- --socket <sock> --workspace <ws>

Maintains live `.blend` scene state in memory with automatic stage snapshots,
multimodal preview rendering, 6-frame contact sheet stitching, and frame-sequence
rendering with live progress reporting.
"""
from __future__ import annotations

import argparse
import io
import json
import os
import socket
import sys
import time
import traceback
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from typing import Any

import bpy

# Ensure `reelduct_bpy_kit` and `gnm_blender_kit` are importable inside Blender Python
_THIS_DIR = str(Path(__file__).resolve().parent)
_DH_DIR = str(Path(__file__).resolve().parent.parent / "digital_human")
for _d in (_THIS_DIR, _DH_DIR):
    if _d not in sys.path:
        sys.path.insert(0, _d)

import reelduct_bpy_kit as rk  # noqa: E402
try:
    import gnm_blender_kit as dhk  # noqa: E402
except Exception:
    dhk = None  # type: ignore[assignment]
try:
    import avatar_builders as dh_av  # noqa: E402
except Exception:
    dh_av = None  # type: ignore[assignment]
try:
    import rig_adapters as dh_rig  # noqa: E402
except Exception:
    dh_rig = None  # type: ignore[assignment]
try:
    import studio_builder as dh_studio  # noqa: E402
except Exception:
    dh_studio = None  # type: ignore[assignment]
try:
    import dance_retargeter as dh_dance  # noqa: E402
except Exception:
    dh_dance = None  # type: ignore[assignment]
try:
    import dance_stage_builder as dh_dance_stage  # noqa: E402
except Exception:
    dh_dance_stage = None  # type: ignore[assignment]


def _parse_args() -> argparse.Namespace:
    argv = sys.argv
    if "--" in argv:
        argv = argv[argv.index("--") + 1 :]
    else:
        argv = []
    parser = argparse.ArgumentParser(description="Reelduct Headless Blender 5.3 Worker")
    parser.add_argument("--socket", required=True, help="Unix domain socket path")
    parser.add_argument("--workspace", required=True, help="Project workspace directory")
    parser.add_argument("--load-blend", default="", help="Optional existing .blend file to open on boot")
    parser.add_argument("--clean-scene", action="store_true", help="Remove default Cube/Light/Camera without wiping user extension preferences")
    return parser.parse_args(argv)


class BlenderWorkerServer:
    def __init__(self, workspace: Path) -> None:
        self.workspace = workspace.resolve()
        self.snapshots_dir = self.workspace / "snapshots"
        self.previews_dir = self.workspace / "previews"
        self.frames_dir = self.workspace / "frames"
        self.scripts_dir = self.workspace / "blender_scripts"
        for d in (self.snapshots_dir, self.previews_dir, self.frames_dir, self.scripts_dir):
            d.mkdir(parents=True, exist_ok=True)
        self._exec_counter = 0
        self._namespace: dict[str, Any] = {
            "bpy": bpy,
            "rk": rk,
            "dhk": dhk,
            "dh_av": dh_av,
            "dh_rig": dh_rig,
            "dh_studio": dh_studio,
            "WORKSPACE": self.workspace,
        }

    def handle_request(self, req: dict[str, Any]) -> dict[str, Any]:
        method = str(req.get("method") or "")
        params = req.get("params") or {}
        try:
            if method == "ping":
                return {"ok": True, "result": {"blender_version": bpy.app.version_string, "pid": os.getpid()}}
            if method == "exec_python":
                return {"ok": True, "result": self._exec_python(params)}
            if method == "inspect_scene":
                return {"ok": True, "result": self._inspect_scene()}
            if method == "save_snapshot":
                return {"ok": True, "result": self._save_snapshot(str(params.get("name") or "latest"))}
            if method == "load_snapshot":
                return {"ok": True, "result": self._load_snapshot(str(params.get("name") or "latest"))}
            if method == "import_asset":
                return {"ok": True, "result": self._import_asset(params)}
            if method == "load_library_asset":
                return {"ok": True, "result": self._load_library_asset(params)}
            if method == "render_preview":
                return {"ok": True, "result": self._render_preview(params)}
            if method == "render_contact_sheet":
                return {"ok": True, "result": self._render_contact_sheet(params)}
            if method == "render_animation":
                return {"ok": True, "result": self._render_animation(params)}
            if method == "dh_build_gnm_avatar":
                if dhk is None:
                    raise RuntimeError("gnm_blender_kit unavailable inside Blender worker")
                return {"ok": True, "result": dhk.build_gnm_avatar_in_blender(**params)}
            if method == "dh_import_avatar":
                if dh_av is None:
                    raise RuntimeError("avatar_builders unavailable inside Blender worker")
                return {"ok": True, "result": dh_av.import_vrm_or_glb_avatar(**params)}
            if method == "dh_setup_virtual_studio":
                if dh_studio is None:
                    raise RuntimeError("studio_builder unavailable inside Blender worker")
                return {"ok": True, "result": dh_studio.build_virtual_production_studio(**params)}
            if method == "dh_save_avatar":
                if dhk is None:
                    raise RuntimeError("gnm_blender_kit unavailable inside Blender worker")
                return {"ok": True, "result": dhk.save_avatar_blend(**params)}
            if method == "dh_load_avatar":
                if dhk is None:
                    raise RuntimeError("gnm_blender_kit unavailable inside Blender worker")
                return {"ok": True, "result": dhk.load_avatar_blend(**params)}
            if method == "dh_update_screen":
                if dh_av is not None:
                    return {"ok": True, "result": dh_av.create_modern_studio_monitor(**params)}
                if dhk is None:
                    raise RuntimeError("gnm_blender_kit unavailable inside Blender worker")
                return {"ok": True, "result": dhk.create_studio_led_screen(**params)}
            if method == "dh_bake_timeline":
                if dh_rig is not None:
                    return {"ok": True, "result": dh_rig.bake_universal_digital_human_timeline(**params)}
                if dhk is None:
                    raise RuntimeError("gnm_blender_kit unavailable inside Blender worker")
                return {"ok": True, "result": dhk.bake_digital_human_timeline(**params)}
            if method == "dh_check_framing":
                if dh_rig is not None:
                    return {"ok": True, "result": dh_rig.check_universal_framing(**params)}
                if dhk is None:
                    raise RuntimeError("gnm_blender_kit unavailable inside Blender worker")
                return {"ok": True, "result": dhk.check_framing_and_occlusion(**params)}
            if method == "dh_apply_dance_motion":
                if dh_dance is None:
                    raise RuntimeError("dance_retargeter unavailable inside Blender worker")
                return {"ok": True, "result": dh_dance.apply_dance_motion_to_avatar(**params)}
            if method == "dh_setup_dance_stage":
                if dh_dance_stage is None:
                    raise RuntimeError("dance_stage_builder unavailable inside Blender worker")
                return {"ok": True, "result": dh_dance_stage.build_dance_stage_and_cameras(**params)}
            if method == "shutdown":
                return {"ok": True, "result": {"shutting_down": True}}
            return {"ok": False, "error": f"Unknown method: {method}"}
        except Exception as exc:
            return {
                "ok": False,
                "error": f"{type(exc).__name__}: {exc}",
                "traceback": traceback.format_exc()[-1800:],
            }

    def _exec_python(self, params: dict[str, Any]) -> dict[str, Any]:
        code = str(params.get("code") or "")
        snapshot_name = str(params.get("snapshot_name") or "").strip()
        label = str(params.get("label") or "").strip()
        if not code.strip():
            raise ValueError("Empty Python code")

        self._exec_counter += 1
        safe_label = "".join(ch if ch.isalnum() or ch in ("_", "-") else "_" for ch in (label or f"step_{self._exec_counter:02d}"))[:40]
        script_file = self.scripts_dir / f"{self._exec_counter:02d}_{safe_label}.py"
        script_file.write_text(code, encoding="utf-8")

        buf_out = io.StringIO()
        buf_err = io.StringIO()
        ns = {
            "__name__": "__main__",
            "bpy": bpy,
            "rk": rk,
            "dhk": dhk,
            "dh_av": dh_av,
            "dh_rig": dh_rig,
            "dh_studio": dh_studio,
            "WORKSPACE": self.workspace,
        }
        with redirect_stdout(buf_out), redirect_stderr(buf_err):
            exec(compile(code, str(script_file), "exec"), ns, ns)

        saved_path = ""
        if snapshot_name:
            saved_path = self._save_snapshot(snapshot_name)["path"]

        return {
            "script_path": str(script_file),
            "stdout": buf_out.getvalue()[-3000:],
            "stderr": buf_err.getvalue()[-1500:],
            "snapshot_path": saved_path,
            "object_count": len(bpy.data.objects),
        }

    def _inspect_scene(self) -> dict[str, Any]:
        scene = bpy.context.scene
        objects_info: list[dict[str, Any]] = []
        for obj in bpy.data.objects:
            info: dict[str, Any] = {
                "name": obj.name,
                "type": obj.type,
                "location": [round(v, 3) for v in obj.location],
                "scale": [round(v, 3) for v in obj.scale],
                "parent": obj.parent.name if obj.parent else None,
            }
            if obj.type == "MESH" and obj.data:
                info["vertices"] = len(obj.data.vertices)
                info["polygons"] = len(obj.data.polygons)
                info["materials"] = [m.name for m in obj.data.materials if m]
            elif obj.type == "ARMATURE" and obj.data:
                info["bones"] = [b.name for b in obj.data.bones][:40]
            if obj.animation_data and obj.animation_data.action:
                act = obj.animation_data.action
                info["action"] = act.name
                info["fcurve_count"] = len(rk.get_action_fcurves(act))
            objects_info.append(info)

        snapshots = sorted(p.name for p in self.snapshots_dir.glob("*.blend"))
        return {
            "blender_version": bpy.app.version_string,
            "engine": scene.render.engine,
            "resolution": [scene.render.resolution_x, scene.render.resolution_y],
            "fps": scene.render.fps,
            "frame_start": scene.frame_start,
            "frame_end": scene.frame_end,
            "active_camera": scene.camera.name if scene.camera else None,
            "cameras": [o.name for o in bpy.data.objects if o.type == "CAMERA"],
            "lights": [o.name for o in bpy.data.objects if o.type == "LIGHT"],
            "armatures": [o.name for o in bpy.data.objects if o.type == "ARMATURE"],
            "materials": [m.name for m in bpy.data.materials],
            "timeline_markers": [
                {"name": m.name, "frame": m.frame, "camera": m.camera.name if m.camera else None}
                for m in scene.timeline_markers
            ],
            "objects": objects_info[:120],
            "snapshots": snapshots,
        }

    def _save_snapshot(self, name: str) -> dict[str, Any]:
        safe = "".join(ch if ch.isalnum() or ch in ("_", "-") else "_" for ch in name.strip()) or "latest"
        if not safe.endswith(".blend"):
            safe += ".blend"
        dest = self.snapshots_dir / safe
        bpy.ops.wm.save_as_mainfile(filepath=str(dest))
        latest = self.workspace / "scene.blend"
        bpy.ops.wm.save_as_mainfile(filepath=str(latest))
        return {"name": safe, "path": str(dest), "size_bytes": dest.stat().st_size}

    def _load_snapshot(self, name: str) -> dict[str, Any]:
        safe = name.strip()
        if not safe.endswith(".blend"):
            safe += ".blend"
        src = self.snapshots_dir / safe
        if not src.is_file():
            alt = self.workspace / safe
            if alt.is_file():
                src = alt
            else:
                raise FileNotFoundError(f"Snapshot not found: {safe}")
        bpy.ops.wm.open_mainfile(filepath=str(src))
        return {"loaded": str(src), "object_count": len(bpy.data.objects)}

    def _import_asset(self, params: dict[str, Any]) -> dict[str, Any]:
        path = Path(str(params.get("path") or "")).expanduser().resolve()
        if not path.is_file():
            raise FileNotFoundError(f"Asset file not found: {path}")
        col_name = str(params.get("collection") or "ImportedAssets")
        loc = params.get("location") or [0.0, 0.0, 0.0]
        scale = params.get("scale")
        before = set(bpy.data.objects.keys())

        ext = path.suffix.lower()
        if ext in (".glb", ".gltf"):
            bpy.ops.import_scene.gltf(filepath=str(path))
        elif ext == ".fbx":
            bpy.ops.import_scene.fbx(filepath=str(path))
        elif ext == ".obj":
            bpy.ops.wm.obj_import(filepath=str(path))
        else:
            raise ValueError(f"Unsupported 3D asset format: {ext}")

        new_names = [n for n in bpy.data.objects.keys() if n not in before]
        roots = []
        for n in new_names:
            obj = bpy.data.objects[n]
            rk.link_to_collection(obj, col_name)
            if obj.parent is None:
                obj.location = (float(loc[0]), float(loc[1]), float(loc[2]))
                if isinstance(scale, (int, float)):
                    obj.scale = (float(scale), float(scale), float(scale))
                elif isinstance(scale, list) and len(scale) == 3:
                    obj.scale = (float(scale[0]), float(scale[1]), float(scale[2]))
                roots.append(n)
        return {"imported_objects": new_names, "root_objects": roots, "collection": col_name}

    def _load_library_asset(self, params: dict[str, Any]) -> dict[str, Any]:
        """Load a reusable Reelduct Asset Library item (.blend/.vrm/.glb/.fbx/.exr/.hdr/.png/.jpg) into the live scene."""
        import math

        path = Path(str(params.get("path") or "")).expanduser().resolve()
        if not path.is_file():
            raise FileNotFoundError(f"Library asset file not found: {path}")
        category = str(params.get("category") or "prop").strip()
        asset_id = str(params.get("asset_id") or path.stem).strip()
        loc = params.get("location") or [0.0, 0.0, 0.0]
        if not isinstance(loc, list) or len(loc) < 3:
            loc = [0.0, 0.0, 0.0]
        rot_z = float(params.get("rotation_z_deg") or 0.0)
        scale_val = params.get("scale", 1.0)
        strength = float(params.get("strength") or 0.95)
        default_col = {
            "avatar": "COL_Characters",
            "character_3d": "COL_Characters",
            "scene_3d": "COL_Environment",
            "studio_backdrop": "COL_Environment",
            "prop": "COL_Props",
        }.get(category, "COL_LibraryAssets")
        target_col = str(params.get("collection_name") or "").strip() or default_col

        ext = path.suffix.lower()
        # 1. HDRI environment map
        if category == "hdri" or ext in (".exr", ".hdr"):
            rk.setup_world_hdri(str(path), strength=strength, rotation_z_deg=rot_z)
            return {
                "asset_id": asset_id,
                "category": category,
                "loaded_type": "hdri",
                "path": str(path),
                "strength": strength,
                "rotation_z_deg": rot_z,
            }

        # 2. 4K Studio Backdrop Cyclorama
        if category == "studio_backdrop" or ext in (".png", ".jpg", ".jpeg", ".webp"):
            if dh_studio is not None and hasattr(dh_studio, "_build_curved_backdrop_wall"):
                wall_name = dh_studio._build_curved_backdrop_wall(
                    path,
                    collection_name=target_col,
                    strength=strength,
                )
                return {
                    "asset_id": asset_id,
                    "category": category,
                    "loaded_type": "studio_backdrop",
                    "object": wall_name,
                    "collection": target_col,
                }
            raise RuntimeError("studio_builder unavailable to mount studio_backdrop cyclorama")

        # 3. Native Blender .blend asset (avatar, character_3d, scene_3d, prop)
        if ext == ".blend":
            before = set(bpy.data.objects.keys())
            with bpy.data.libraries.load(str(path), link=False) as (data_from, data_to):
                data_to.objects = list(data_from.objects)

            include_cams_lights = bool(params.get("include_cameras_lights", category == "scene_3d"))
            loaded_objs = []
            for obj in list(data_to.objects):
                if obj is None:
                    continue
                if not include_cams_lights and obj.type in ("CAMERA", "LIGHT"):
                    bpy.data.objects.remove(obj, do_unlink=True)
                    continue
                rk.link_to_collection(obj, target_col)
                loaded_objs.append(obj)

            roots: list[str] = []
            for obj in loaded_objs:
                if obj.parent is None:
                    obj.location.x += float(loc[0])
                    obj.location.y += float(loc[1])
                    obj.location.z += float(loc[2])
                    if abs(rot_z) > 1e-6:
                        obj.rotation_euler.z += math.radians(rot_z)
                    if isinstance(scale_val, (int, float)) and abs(float(scale_val) - 1.0) > 1e-6:
                        s = float(scale_val)
                        obj.scale = (obj.scale.x * s, obj.scale.y * s, obj.scale.z * s)
                    elif isinstance(scale_val, list) and len(scale_val) == 3:
                        obj.scale = (
                            obj.scale.x * float(scale_val[0]),
                            obj.scale.y * float(scale_val[1]),
                            obj.scale.z * float(scale_val[2]),
                        )
                    roots.append(obj.name)

            new_names = [o.name for o in loaded_objs if o.name not in before]
            return {
                "asset_id": asset_id,
                "category": category,
                "loaded_type": "blend",
                "collection": target_col,
                "loaded_objects": new_names,
                "root_objects": roots,
                "armatures": [o.name for o in loaded_objs if o.type == "ARMATURE"],
            }

        # 4. VRM / GLB / GLTF / FBX / OBJ asset
        if ext == ".vrm" and dh_av is not None:
            res = dh_av.import_vrm_or_glb_avatar(
                asset_path=str(path),
                avatar_id=asset_id,
                avatar_type="vrm_virtual",
            )
            arm_name = str(res.get("armature_name") or "")
            arm_obj = bpy.data.objects.get(arm_name) if arm_name else None
            if arm_obj is not None:
                arm_obj.location = (float(loc[0]), float(loc[1]), float(loc[2]))
                if abs(rot_z) > 1e-6:
                    arm_obj.rotation_euler.z += math.radians(rot_z)
                if isinstance(scale_val, (int, float)) and abs(float(scale_val) - 1.0) > 1e-6:
                    s = float(scale_val)
                    arm_obj.scale = (arm_obj.scale.x * s, arm_obj.scale.y * s, arm_obj.scale.z * s)
            return {**res, "asset_id": asset_id, "category": category, "loaded_type": "vrm"}

        imp = self._import_asset({"path": str(path), "collection": target_col, "location": loc, "scale": scale_val})
        if abs(rot_z) > 1e-6:
            for rname in imp.get("root_objects") or []:
                robj = bpy.data.objects.get(rname)
                if robj is not None:
                    robj.rotation_euler.z += math.radians(rot_z)
        return {**imp, "asset_id": asset_id, "category": category, "loaded_type": ext.lstrip(".")}

    def _render_preview(self, params: dict[str, Any]) -> dict[str, Any]:
        scene = bpy.context.scene
        frame = int(params.get("frame") or scene.frame_current or 1)
        width = int(params.get("width") or 768)
        height = int(params.get("height") or 432)
        samples = int(params.get("samples") or 16)
        cam_name = str(params.get("camera_name") or "").strip()
        tag = str(params.get("tag") or f"f{frame:04d}").strip()
        safe_tag = "".join(ch if ch.isalnum() or ch in ("_", "-") else "_" for ch in tag)[:40]

        prev_cam = scene.camera
        prev_res = (scene.render.resolution_x, scene.render.resolution_y, scene.render.resolution_percentage)
        prev_samples = scene.cycles.samples if scene.render.engine == "CYCLES" else getattr(scene.eevee, "taa_render_samples", 16)
        prev_path = scene.render.filepath

        try:
            if cam_name:
                cam_obj = bpy.data.objects.get(cam_name)
                if cam_obj and cam_obj.type == "CAMERA":
                    scene.camera = cam_obj
            if scene.camera is None:
                cams = [o for o in bpy.data.objects if o.type == "CAMERA"]
                if not cams:
                    raise RuntimeError("场景中没有摄像机，请先用 rk.setup_camera_rig() 创建摄像机。")
                scene.camera = cams[0]

            scene.frame_set(frame)
            scene.render.resolution_x = width
            scene.render.resolution_y = height
            scene.render.resolution_percentage = 100
            if scene.render.engine == "CYCLES":
                scene.cycles.samples = max(8, samples)
            elif hasattr(scene, "eevee") and hasattr(scene.eevee, "taa_render_samples"):
                scene.eevee.taa_render_samples = max(8, samples)

            out_file = self.previews_dir / f"preview_{safe_tag}_{int(time.time())}.png"
            scene.render.filepath = str(out_file)
            t0 = time.time()
            bpy.ops.render.render(write_still=True)
            elapsed = round(time.time() - t0, 2)
            return {
                "path": str(out_file),
                "frame": frame,
                "camera": scene.camera.name,
                "width": width,
                "height": height,
                "render_sec": elapsed,
            }
        finally:
            scene.camera = prev_cam
            scene.render.resolution_x, scene.render.resolution_y, scene.render.resolution_percentage = prev_res
            if scene.render.engine == "CYCLES":
                scene.cycles.samples = prev_samples
            elif hasattr(scene, "eevee") and hasattr(scene.eevee, "taa_render_samples"):
                scene.eevee.taa_render_samples = prev_samples
            scene.render.filepath = prev_path

    def _render_contact_sheet(self, params: dict[str, Any]) -> dict[str, Any]:
        scene = bpy.context.scene
        frames = params.get("frames")
        if not isinstance(frames, list) or not frames:
            f0 = max(1, int(scene.frame_start))
            f1 = max(f0 + 1, int(scene.frame_end))
            frames = [int(round(f0 + (f1 - f0) * i / 5.0)) for i in range(6)]
        frames = [int(f) for f in frames[:6]]
        tile_w = int(params.get("tile_width") or 480)
        tile_h = int(params.get("tile_height") or 270)
        samples = int(params.get("samples") or 12)

        tile_paths: list[tuple[int, Path]] = []
        for f in frames:
            res = self._render_preview({"frame": f, "width": tile_w, "height": tile_h, "samples": samples, "tag": f"cs_f{f:04d}"})
            tile_paths.append((f, Path(res["path"])))

        out_sheet = self.previews_dir / f"contact_sheet_{int(time.time())}.png"
        # Stitch tiles into 3x2 grid using pure-Python Blender bpy.data.images or raw bytes if PIL isn't in Blender Python
        cols = min(3, len(tile_paths))
        rows = (len(tile_paths) + cols - 1) // cols
        try:
            from PIL import Image, ImageDraw  # type: ignore[import-not-found]

            sheet = Image.new("RGB", (cols * tile_w, rows * tile_h), (18, 20, 26))
            draw = ImageDraw.Draw(sheet)
            for idx, (fnum, p) in enumerate(tile_paths):
                r, c = divmod(idx, cols)
                with Image.open(p) as im:
                    sheet.paste(im.convert("RGB").resize((tile_w, tile_h)), (c * tile_w, r * tile_h))
                x0, y0 = c * tile_w + 8, r * tile_h + 8
                draw.rectangle([x0 - 4, y0 - 2, x0 + 82, y0 + 20], fill=(10, 12, 18))
                draw.text((x0, y0), f"Frame {fnum}", fill=(255, 255, 255))
            sheet.save(out_sheet)
        except Exception:
            # Blender's bundled Python may not have Pillow; write manifest so MCP server (venv with PIL) stitches it!
            return {
                "path": str(out_sheet),
                "needs_stitch": True,
                "tiles": [{"frame": fnum, "path": str(p)} for fnum, p in tile_paths],
                "tile_width": tile_w,
                "tile_height": tile_h,
                "frames": frames,
            }

        return {
            "path": str(out_sheet),
            "needs_stitch": False,
            "frames": frames,
            "width": cols * tile_w,
            "height": rows * tile_h,
        }

    def _sanitize_scene_before_render(self, f_start: int, f_end: int) -> dict[str, Any]:
        """Pre-render guard: prevents missing-sequence purple/magenta screens, blurry studio displays & eye-bone sawtooth flickers."""
        import math as _math
        import re as _re
        import shutil as _shutil

        fixes: list[str] = []
        scene = bpy.context.scene

        # 1. Image & Image-Sequence Missing-Frame Guard (eliminates Blender solid magenta/purple screen at tail!)
        for mat in bpy.data.materials:
            if not getattr(mat, "use_nodes", False) or not mat.node_tree:
                continue
            for node in mat.node_tree.nodes:
                if node.type != "TEX_IMAGE" or node.image is None:
                    continue
                img = node.image
                if img.source == "SEQUENCE":
                    raw_fp = bpy.path.abspath(img.filepath) if img.filepath else ""
                    fp = Path(raw_fp) if raw_fp else None
                    if fp and fp.parent.is_dir():
                        m = _re.match(r"^(.*?)(\d+)(\.[^.]+)$", fp.name)
                        if m:
                            prefix, digits, ext = m.group(1), m.group(2), m.group(3)
                            pad_w = len(digits)
                            pat = _re.compile(rf"^{_re.escape(prefix)}(\d+){_re.escape(ext)}$")
                            found: list[tuple[int, Path]] = []
                            for cand in fp.parent.iterdir():
                                mm = pat.match(cand.name)
                                if mm and cand.is_file():
                                    found.append((int(mm.group(1)), cand))
                            if found:
                                found.sort(key=lambda x: x[0])
                                min_idx, _ = found[0]
                                max_idx, max_file = found[-1]
                                iu = node.image_user
                                # Ensure frame_start maps safely to existing indices and pad tail frames if sequence is short!
                                eff_start = int(getattr(iu, "frame_start", 1) or 1)
                                eff_off = int(getattr(iu, "frame_offset", 0) or 0)
                                needed_max = max(f_end - eff_start + 1 + eff_off, f_end + eff_off, max_idx)
                                if min_idx == 0 and eff_off == 0 and eff_start == 1:
                                    # 0-indexed sequence (`element-000.png..element-132.png`) with frame_start=1 requests
                                    # index 1..133 -> shift frame_offset=-1 OR pad tail index safely!
                                    needed_max = max(needed_max, f_end)
                                padded = 0
                                if needed_max > max_idx and (needed_max - max_idx) <= 120:
                                    for extra_i in range(max_idx + 1, needed_max + 2):
                                        dst = fp.parent / f"{prefix}{extra_i:0{pad_w}d}{ext}"
                                        if not dst.exists():
                                            _shutil.copy2(max_file, dst)
                                            padded += 1
                                    max_idx = needed_max + 1
                                iu.frame_duration = max(int(iu.frame_duration or 1), max_idx - min_idx + 2, f_end - f_start + 4)
                                iu.use_auto_refresh = True
                                if padded:
                                    fixes.append(f"padded_seq:{img.name}:+{padded}")
                elif img.source == "FILE" and not img.packed_file and img.filepath:
                    fp = Path(bpy.path.abspath(img.filepath))
                    if fp.is_file():
                        try:
                            img.pack()
                        except Exception:
                            pass

        # 2. Studio Display DoF Guard: when a crisp LED display (`display_01`) is in scene, prevent f/2.4 bokeh from blurring text!
        has_display = any(
            o.type == "MESH" and not o.hide_render and ("display_" in o.name.lower() or "studio_screen" in o.name.lower())
            for o in bpy.data.objects
        )
        if has_display and scene.camera and scene.camera.data.dof.use_dof:
            if float(scene.camera.data.dof.aperture_fstop) < 5.6:
                scene.camera.data.dof.aperture_fstop = 8.0
                fixes.append("raised_studio_dof_fstop_8.0")

        # 3. Eye-Bone Sawtooth Flicker Guard: prevent additive scripts from creating rapid eye-roll flickering (>5° spikes)
        max_eye_rad = _math.radians(4.5)
        for obj in bpy.data.objects:
            if obj.type != "ARMATURE" or not obj.animation_data or not obj.animation_data.action:
                continue
            act = obj.animation_data.action
            fcurves: list[Any] = []
            if hasattr(act, "layers") and act.layers:
                for lay in act.layers:
                    for st in lay.strips:
                        for bag in st.channelbags:
                            fcurves.extend(bag.fcurves)
            elif hasattr(act, "fcurves"):
                fcurves = list(act.fcurves)
            for fc in fcurves:
                dp = str(getattr(fc, "data_path", "") or "").lower()
                if not any(tok in dp for tok in ("faceeye", "left_eye", "right_eye", "eye.l", "eye.r")):
                    continue
                if "rotation_euler" not in dp:
                    continue
                kps = list(fc.keyframe_points)
                if len(kps) < 3:
                    continue
                vals = [float(kp.co.y) for kp in kps]
                has_spike = any(abs(v) > max_eye_rad for v in vals)
                has_sawtooth = any(
                    abs(vals[i] - vals[i - 1]) > _math.radians(3.5) and (kps[i].co.x - kps[i - 1].co.x) <= 5.0
                    for i in range(1, len(vals))
                )
                if has_spike or has_sawtooth:
                    # 5-point moving average + anatomical clamp (±4.5°) eliminates flicker while keeping smooth glance!
                    clamped = [max(-max_eye_rad, min(max_eye_rad, v)) for v in vals]
                    smoothed = []
                    for i in range(len(clamped)):
                        lo, hi = max(0, i - 2), min(len(clamped) - 1, i + 2)
                        smoothed.append(sum(clamped[lo : hi + 1]) / float(hi - lo + 1))
                    for kp, nv in zip(kps, smoothed):
                        kp.co.y = nv
                        kp.handle_left_type = "AUTO_CLAMPED"
                        kp.handle_right_type = "AUTO_CLAMPED"
                    fc.update()
                    fixes.append(f"smoothed_eye_fc:{dp}[{fc.array_index}]")

        return {"fixes": fixes}

    def _render_animation(self, params: dict[str, Any]) -> dict[str, Any]:
        scene = bpy.context.scene
        f_start = int(params.get("frame_start") or scene.frame_start or 1)
        f_end = int(params.get("frame_end") or scene.frame_end or f_start)
        if f_end < f_start:
            f_end = f_start
        width = int(params.get("width") or scene.render.resolution_x or 1280)
        height = int(params.get("height") or scene.render.resolution_y or 720)
        samples = int(params.get("samples") or (scene.cycles.samples if scene.render.engine == "CYCLES" else 32))
        progress_file = Path(str(params.get("progress_file") or (self.workspace / "render_progress.json")))

        # Run pre-render sanitizer to prevent purple missing-sequence screens, blurry displays & eye-bone flickers!
        self._sanitize_scene_before_render(f_start, f_end)

        # Persist a fresh scene.blend checkpoint before long frame rendering so daemon restarts can resume!
        try:
            bpy.ops.wm.save_as_mainfile(filepath=str(self.workspace / "scene.blend"))
        except Exception:
            pass

        resume_existing = bool(params.get("resume_existing_frames", False))
        clean_frames = bool(params.get("clean_frames", True)) and not resume_existing

        # Clear stale frames if range changed or overwrite requested (preserve when resuming from checkpoint!)
        if clean_frames:
            for old in self.frames_dir.glob("*.png"):
                old.unlink(missing_ok=True)

        scene.frame_start = f_start
        scene.frame_end = f_end
        scene.render.resolution_x = width
        scene.render.resolution_y = height
        scene.render.resolution_percentage = 100
        scene.render.image_settings.file_format = "PNG"
        if scene.render.engine == "CYCLES":
            scene.cycles.samples = max(8, samples)
        elif hasattr(scene, "eevee") and hasattr(scene.eevee, "taa_render_samples"):
            scene.eevee.taa_render_samples = max(8, samples)

        if scene.camera is None:
            cams = [o for o in bpy.data.objects if o.type == "CAMERA"]
            if not cams:
                raise RuntimeError("场景中没有摄像机，无法执行动画渲染")
            scene.camera = cams[0]

        total = f_end - f_start + 1
        t0 = time.time()
        rendered = 0
        skipped = 0
        newly_rendered = 0
        for frame in range(f_start, f_end + 1):
            out_frame = self.frames_dir / f"frame_{frame:04d}.png"
            if resume_existing and out_frame.is_file() and out_frame.stat().st_size >= 4096:
                skipped += 1
                rendered += 1
                continue

            scene.frame_set(frame)
            # Apply timeline camera marker binding manually so frame-by-frame render respects multi-cam cuts
            active_marker_cam = None
            best_f = -10**9
            for m in scene.timeline_markers:
                if m.camera and m.frame <= frame and m.frame >= best_f:
                    best_f = m.frame
                    active_marker_cam = m.camera
            if active_marker_cam is not None:
                scene.camera = active_marker_cam

            scene.render.filepath = str(out_frame)
            bpy.ops.render.render(write_still=True)
            rendered += 1
            newly_rendered += 1
            if newly_rendered == 1 or rendered == total or newly_rendered % max(1, min(6, total // 10 or 1)) == 0:
                elapsed = time.time() - t0
                fps_rate = newly_rendered / max(0.01, elapsed)
                eta = (total - rendered) / max(0.01, fps_rate)
                progress_file.write_text(
                    json.dumps(
                        {
                            "rendered": rendered,
                            "total": total,
                            "frame": frame,
                            "pct": round(rendered / float(total), 3),
                            "elapsed_sec": round(elapsed, 1),
                            "eta_sec": round(eta, 1),
                            "resumed_skipped_frames": skipped,
                        }
                    ),
                    encoding="utf-8",
                )

        return {
            "frames_dir": str(self.frames_dir),
            "frame_start": f_start,
            "frame_end": f_end,
            "rendered_frames": rendered,
            "newly_rendered_frames": newly_rendered,
            "resumed_skipped_frames": skipped,
            "width": width,
            "height": height,
            "elapsed_sec": round(time.time() - t0, 2),
        }


def _recv_line(conn: socket.socket) -> str:
    chunks: list[bytes] = []
    while True:
        data = conn.recv(65536)
        if not data:
            break
        chunks.append(data)
        if b"\n" in data:
            break
    raw = b"".join(chunks)
    if b"\n" in raw:
        raw = raw.split(b"\n", 1)[0]
    return raw.decode("utf-8", errors="replace").strip()


def main() -> int:
    args = _parse_args()
    sock_path = Path(args.socket)
    workspace = Path(args.workspace)
    if args.load_blend and Path(args.load_blend).is_file():
        bpy.ops.wm.open_mainfile(filepath=str(Path(args.load_blend).resolve()))
    elif args.clean_scene:
        # Remove default startup objects while preserving BLENDER_USER_RESOURCES extensions (VRM)
        for o in list(bpy.data.objects):
            bpy.data.objects.remove(o, do_unlink=True)
        for c in list(bpy.data.collections):
            if c != bpy.context.scene.collection:
                bpy.data.collections.remove(c)

    worker = BlenderWorkerServer(workspace)
    sock_path.parent.mkdir(parents=True, exist_ok=True)
    if sock_path.exists():
        sock_path.unlink(missing_ok=True)

    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(str(sock_path))
    srv.listen(8)
    print(f"[reelduct-blender-worker] ready version={bpy.app.version_string} socket={sock_path}", flush=True)

    try:
        while True:
            conn, _ = srv.accept()
            with conn:
                line = _recv_line(conn)
                if not line:
                    continue
                try:
                    req = json.loads(line)
                except json.JSONDecodeError as exc:
                    resp = {"ok": False, "error": f"Invalid JSON: {exc}"}
                else:
                    resp = worker.handle_request(req)
                payload = (json.dumps(resp, ensure_ascii=False) + "\n").encode("utf-8")
                conn.sendall(payload)
                if req.get("method") == "shutdown":
                    break
    finally:
        srv.close()
        sock_path.unlink(missing_ok=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
