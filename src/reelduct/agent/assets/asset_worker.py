"""Mac mini Asset Library Job Runner: sync, upload ingest, project extract, AI 4K studio & 3D asset generation."""
from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Awaitable, Callable
from urllib.parse import urlparse

import httpx

from reelduct.agent.assets.asset_store import (
    CATEGORY_DEFAULT_PARADIGMS,
    UnifiedAssetStore,
    sanitize_asset_id,
)
from reelduct.agent.assets.video_to_bvh import extract_bvh_and_bgm_from_video
from reelduct.agent.config import AgentConfig
from reelduct.agent.engines.blender_orchestration.cli_adapters import McpServerSpec, run_orchestrator_cli
from reelduct.agent.engines.blender_orchestration.concept_image_client import ConceptImageClient
from reelduct.agent.engines.blender_orchestration.engine import BlenderOrchestrationEngine
from reelduct.agent.engines.video_editing.downloaders import DownloaderRegistry, pull_uploaded_video
from reelduct.agent.evolution import EvolutionMemory
from reelduct.core.protocol import (
    AssetInspectProjectCommand,
    AssetInspectProjectResultMessage,
    AssetJobDispatchCommand,
    AssetJobEventMessage,
    AssetJobResultMessage,
)

logger = logging.getLogger("reelduct.asset_worker")

SendFn = Callable[[str], Awaitable[None]]


def _make_jpeg_thumb_from_image(src: Path, dest: Path, max_w: int = 960, max_h: int = 540) -> Path:
    from PIL import Image

    with Image.open(src) as im:
        rgb = im.convert("RGB")
        rgb.thumbnail((max_w, max_h))
        dest.parent.mkdir(parents=True, exist_ok=True)
        rgb.save(dest, format="JPEG", quality=86, optimize=True)
    return dest


def _stitch_motion_triptych(tiles: list[dict[str, Any]], dest_jpg: Path) -> Path:
    from PIL import Image, ImageDraw

    tw, th = 320, 400
    n = max(1, min(3, len(tiles)))
    canvas = Image.new("RGB", (tw * n, th), (14, 18, 32))
    draw = ImageDraw.Draw(canvas)
    for idx, t in enumerate(tiles[:3]):
        p = Path(str(t["path"]))
        if p.is_file():
            with Image.open(p) as im:
                canvas.paste(im.convert("RGB").resize((tw, th)), (idx * tw, 0))
        x0 = idx * tw + 8
        draw.rectangle([x0 - 3, 8, x0 + 68, 28], fill=(10, 14, 24))
        draw.text((x0 + 2, 11), f"F{t.get('frame', idx + 1)}", fill=(245, 248, 255))
    dest_jpg.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(dest_jpg, format="JPEG", quality=88, optimize=True)
    return dest_jpg


class AssetJobRunner:
    """Executes all Unified Asset Library jobs on the Mac mini compute node."""

    def __init__(self, config: AgentConfig, memory: EvolutionMemory) -> None:
        self.config = config
        self.memory = memory
        self.store = UnifiedAssetStore(
            assets_dir=config.assets_dir,
            avatars_dir=config.avatars_dir,
            scenes_dir=config.scenes_dir,
            hdri_dir=config.hdri_cache_dir,
        )
        self._blender_ops_script = Path(__file__).resolve().parent / "asset_blender_ops.py"

    async def _run_blender_op(self, op: str, params: dict[str, Any], timeout: float = 180.0) -> dict[str, Any]:
        blender_bin = self.config.blender_bin
        env = self.config.build_env()
        if not Path(blender_bin).is_file() and not shutil.which(blender_bin, path=env.get("PATH")):
            raise RuntimeError(f"Mac mini 未检测到 Blender 5.3 ({blender_bin})")

        with tempfile.TemporaryDirectory(prefix="rd_asset_op_") as tmp:
            td = Path(tmp)
            p_file = td / "params.json"
            r_file = td / "result.json"
            p_file.write_text(json.dumps(params, ensure_ascii=False), encoding="utf-8")
            cmd = [
                blender_bin,
                "-b",
                "--gpu-backend",
                "metal",
                "-noaudio",
                "--python",
                str(self._blender_ops_script),
                "--",
                "--op",
                op,
                "--params-json",
                str(p_file),
                "--result-json",
                str(r_file),
            ]
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                env=env,
            )
            out, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout)
            if r_file.is_file():
                data = json.loads(r_file.read_text(encoding="utf-8"))
                if data.get("ok"):
                    return dict(data.get("result") or {})
                raise RuntimeError(str(data.get("error") or "Blender asset op failed"))
            tail = out.decode("utf-8", errors="replace")[-600:]
            raise RuntimeError(f"Blender asset op `{op}` exited {proc.returncode}: {tail}")

    async def _upload_asset_sync(self, record: dict[str, Any], thumb_path: Path | None = None) -> None:
        asset_id = str(record["id"])
        url = f"{self.config.server_url}/api/node/assets/{asset_id}/sync"
        meta_payload = {
            "name": record.get("name") or asset_id,
            "category": record.get("category") or "prop",
            "source": record.get("source") or "builtin",
            "status": record.get("status") or "ready",
            "summary": record.get("summary") or "",
            "tags": record.get("tags") or [],
            "compatible_paradigms": record.get("compatible_paradigms") or [],
            "rig_profile": record.get("rig_profile") or "",
            "gender": record.get("gender") or "",
            "default_voice": record.get("default_voice") or "",
            "file_format": record.get("file_format") or "",
            "file_size_bytes": int(record.get("file_size_bytes") or 0),
            "source_project_id": record.get("source_project_id") or "",
            "node_id": self.config.node_id,
            "meta": record.get("meta") if isinstance(record.get("meta"), dict) else {},
        }
        has_thumb = bool(thumb_path and thumb_path.is_file() and thumb_path.stat().st_size > 200)

        if self.config.bind_interface:
            parsed = urlparse(url)
            host = parsed.hostname or ""
            port = parsed.port or (443 if parsed.scheme == "https" else 80)
            curl_cmd = [
                "curl",
                "-fsS",
                "--noproxy",
                "*",
                "--interface",
                self.config.bind_interface,
                "-H",
                f"Authorization: Bearer {self.config.node_token}",
                "-F",
                f"metadata_json={json.dumps(meta_payload, ensure_ascii=False)}",
            ]
            if self.config.server_ip and host:
                curl_cmd.extend(["--resolve", f"{host}:{port}:{self.config.server_ip}"])
            if has_thumb and thumb_path is not None:
                curl_cmd.extend(["-F", f"thumb=@{thumb_path};type=image/jpeg"])
            curl_cmd.append(url)
            proc = await asyncio.create_subprocess_exec(
                *curl_cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            _, stderr = await asyncio.wait_for(proc.communicate(), timeout=60.0)
            if proc.returncode != 0:
                raise RuntimeError(f"Asset sync failed ({asset_id}): {stderr.decode('utf-8', errors='replace')[:300]}")
            return

        headers = {"Authorization": f"Bearer {self.config.node_token}"}
        async with httpx.AsyncClient(timeout=60.0) as client:
            if has_thumb and thumb_path is not None:
                with thumb_path.open("rb") as fh:
                    resp = await client.post(
                        url,
                        headers=headers,
                        data={"metadata_json": json.dumps(meta_payload, ensure_ascii=False)},
                        files={"thumb": ("thumb.jpg", fh, "image/jpeg")},
                    )
            else:
                resp = await client.post(
                    url,
                    headers=headers,
                    data={"metadata_json": json.dumps(meta_payload, ensure_ascii=False)},
                )
            resp.raise_for_status()

    def _find_preview_avatar_blend(self) -> Path | None:
        for aid in ("vroid_ren", "vroid_sakura", "vroid_seed"):
            cand = self.config.avatars_dir / aid / "character.blend"
            if cand.is_file():
                return cand
        for p in sorted(self.config.avatars_dir.glob("*/character.blend")):
            return p
        return None

    async def _render_motion_triptych_thumb(self, motion_path: Path, dest_jpg: Path) -> dict[str, Any]:
        av_blend = self._find_preview_avatar_blend()
        if not av_blend:
            return {}
        with tempfile.TemporaryDirectory(prefix="rd_mot_thumb_") as td:
            res = await self._run_blender_op(
                "render_motion_thumb",
                {
                    "motion_path": str(motion_path),
                    "avatar_blend": str(av_blend),
                    "out_dir": td,
                },
                timeout=120.0,
            )
            tiles = list(res.get("tiles") or [])
            if tiles:
                await asyncio.to_thread(_stitch_motion_triptych, tiles, dest_jpg)
            return res

    async def sync_catalog(self) -> int:
        """Ensure every local asset has a crisp thumbnail, then sync catalog + thumbs to cloud."""
        records = self.store.scan_all_assets(node_id=self.config.node_id)
        synced = 0
        for rec in records:
            aid = rec["id"]
            cat = rec["category"]
            primary = Path(str(rec["primary_path"]))
            thumb_p = Path(str(rec["preview_path"])) if rec.get("preview_path") else None
            if not thumb_p or not thumb_p.is_file():
                try:
                    if cat == "studio_backdrop":
                        dest = primary.parent / "preview.jpg"
                        await asyncio.to_thread(_make_jpeg_thumb_from_image, primary, dest, 960, 540)
                        thumb_p = dest
                    elif cat == "hdri":
                        dest = (
                            self.config.hdri_cache_dir / f"{primary.stem}_preview.jpg"
                            if primary.parent == self.config.hdri_cache_dir
                            else primary.parent / "preview.jpg"
                        )
                        await self._run_blender_op("render_hdri_thumb", {"hdri_path": str(primary), "out_jpg": str(dest)}, timeout=90.0)
                        thumb_p = dest
                    elif cat == "motion":
                        dest = primary.parent / "preview.jpg"
                        await self._render_motion_triptych_thumb(primary, dest)
                        thumb_p = dest if dest.is_file() else None
                    elif primary.suffix.lower() == ".blend":
                        dest = primary.parent / "preview.jpg"
                        await self._run_blender_op(
                            "render_blend_thumb",
                            {"blend_path": str(primary), "out_jpg": str(dest), "category": cat},
                            timeout=120.0,
                        )
                        thumb_p = dest
                except Exception as exc:
                    logger.warning("Thumbnail generation failed for asset %s (%s): %s", aid, cat, exc)
                    thumb_p = None
            try:
                await self._upload_asset_sync(rec, thumb_p)
                synced += 1
            except Exception as exc:
                logger.warning("Failed syncing asset %s to cloud: %s", aid, exc)
        return synced

    async def handle_inspect_project(self, cmd: AssetInspectProjectCommand, send: SendFn) -> None:
        blend_path = self.config.workspaces_dir / cmd.project_id / "scene.blend"
        try:
            res = await self._run_blender_op("inspect_project", {"blend_path": str(blend_path)}, timeout=25.0)
            msg = AssetInspectProjectResultMessage(
                request_id=cmd.request_id,
                project_id=cmd.project_id,
                ok=bool(res.get("ok", True)),
                error=str(res.get("error") or ""),
                collections=list(res.get("collections") or []),
                objects=list(res.get("objects") or []),
                armatures=list(res.get("armatures") or []),
            )
        except Exception as exc:
            msg = AssetInspectProjectResultMessage(
                request_id=cmd.request_id,
                project_id=cmd.project_id,
                ok=False,
                error=f"{type(exc).__name__}: {exc}",
            )
        await send(msg.model_dump_json())

    async def handle_job(self, cmd: AssetJobDispatchCommand, send: SendFn) -> None:
        async def emit_job(stage: str, title: str, detail: str = "", progress: float | None = None) -> None:
            ev = AssetJobEventMessage(
                job_id=cmd.job_id,
                asset_id=cmd.asset_id,
                stage=stage,
                title=title,
                detail=detail[:400],
                progress=progress,
            )
            try:
                await send(ev.model_dump_json())
            except Exception:
                pass

        try:
            if cmd.action == "sync_catalog":
                cnt = await self.sync_catalog()
                await send(
                    AssetJobResultMessage(
                        job_id=cmd.job_id,
                        asset_id=cmd.asset_id,
                        ok=True,
                        status="ready",
                        asset_meta={"synced_count": cnt},
                    ).model_dump_json()
                )
                return

            if cmd.action == "delete_asset":
                self.store.delete_asset(cmd.asset_id, cmd.category)
                await send(
                    AssetJobResultMessage(job_id=cmd.job_id, asset_id=cmd.asset_id, ok=True, status="deleted").model_dump_json()
                )
                return

            if cmd.action == "ingest_upload":
                rec, thumb_p = await self._do_ingest_upload(cmd, emit_job)
                await self._upload_asset_sync(rec, thumb_p)
                await send(
                    AssetJobResultMessage(job_id=cmd.job_id, asset_id=cmd.asset_id, ok=True, status="ready", asset_meta=rec).model_dump_json()
                )
                return

            if cmd.action == "extract_from_project":
                rec, thumb_p = await self._do_extract_from_project(cmd, emit_job)
                await self._upload_asset_sync(rec, thumb_p)
                await send(
                    AssetJobResultMessage(job_id=cmd.job_id, asset_id=cmd.asset_id, ok=True, status="ready", asset_meta=rec).model_dump_json()
                )
                return

            if cmd.action == "generate_studio_backdrop":
                rec, thumb_p = await self._do_generate_studio_backdrop(cmd, emit_job)
                await self._upload_asset_sync(rec, thumb_p)
                await send(
                    AssetJobResultMessage(job_id=cmd.job_id, asset_id=cmd.asset_id, ok=True, status="ready", asset_meta=rec).model_dump_json()
                )
                return

            if cmd.action == "generate_3d_asset":
                rec, thumb_p = await self._do_generate_3d_asset(cmd, emit_job)
                await self._upload_asset_sync(rec, thumb_p)
                await send(
                    AssetJobResultMessage(job_id=cmd.job_id, asset_id=cmd.asset_id, ok=True, status="ready", asset_meta=rec).model_dump_json()
                )
                return

            if cmd.action == "extract_motion_from_video":
                rec, thumb_p = await self._do_extract_motion_from_video(cmd, emit_job)
                await self._upload_asset_sync(rec, thumb_p)
                await send(
                    AssetJobResultMessage(job_id=cmd.job_id, asset_id=cmd.asset_id, ok=True, status="ready", asset_meta=rec).model_dump_json()
                )
                return

            raise ValueError(f"Unsupported asset action: {cmd.action}")
        except Exception as exc:
            logger.exception("Asset job %s (%s) failed", cmd.job_id, cmd.action)
            await send(
                AssetJobResultMessage(
                    job_id=cmd.job_id,
                    asset_id=cmd.asset_id,
                    ok=False,
                    status="failed",
                    error=f"{type(exc).__name__}: {exc}",
                ).model_dump_json()
            )

    async def _do_ingest_upload(self, cmd: AssetJobDispatchCommand, emit_job: Any) -> tuple[dict[str, Any], Path]:
        aid = sanitize_asset_id(cmd.asset_id)
        cat = cmd.category or "prop"
        upload_id = str(cmd.params.get("upload_id") or "")
        filename = str(cmd.params.get("filename") or f"{aid}.glb")
        dest_dir = self.store.asset_dir(cat, aid)
        dest_dir.mkdir(parents=True, exist_ok=True)
        await emit_job("downloading", "从云端拉取上传资产", filename, 0.2)

        async def _noop_emit(*_a: Any, **_kw: Any) -> None:
            return None

        dl_dir = dest_dir / "_incoming"
        dl_dir.mkdir(parents=True, exist_ok=True)
        try:
            dl_res = await pull_uploaded_video(
                config=self.config,
                upload_id=upload_id,
                dest_dir=dl_dir,
                filename_hint=filename,
                emit=_noop_emit,
                cancel_event=asyncio.Event(),
            )
            src_path = dl_res.local_path
            ext = src_path.suffix.lower()
            thumb_p = dest_dir / "preview.jpg"
            rig_profile = ""

            if cat == "studio_backdrop":
                bg_dest = dest_dir / f"backdrop{ext if ext in ('.png', '.jpg', '.jpeg', '.webp') else '.png'}"
                shutil.copy2(src_path, bg_dest)
                await emit_job("thumbnail", "生成 4K 影棚高清预览图", bg_dest.name, 0.75)
                await asyncio.to_thread(_make_jpeg_thumb_from_image, bg_dest, thumb_p, 960, 540)
                file_format = bg_dest.suffix.lstrip(".")
                file_size = bg_dest.stat().st_size
            elif cat == "hdri":
                hdri_dest = dest_dir / f"env{ext if ext in ('.exr', '.hdr') else '.exr'}"
                shutil.copy2(src_path, hdri_dest)
                await emit_job("thumbnail", "渲染 HDRI 环境光反射预览球", hdri_dest.name, 0.75)
                await self._run_blender_op("render_hdri_thumb", {"hdri_path": str(hdri_dest), "out_jpg": str(thumb_p)}, timeout=90.0)
                file_format = hdri_dest.suffix.lstrip(".")
                file_size = hdri_dest.stat().st_size
            elif cat == "motion":
                mot_ext = ext if ext in (".bvh", ".fbx", ".vmd") else ".bvh"
                mot_dest = dest_dir / f"motion{mot_ext}"
                shutil.copy2(src_path, mot_dest)
                await emit_job("thumbnail", "渲染 3 联舞姿动态封面图", mot_dest.name, 0.68)
                t_info = await self._render_motion_triptych_thumb(mot_dest, thumb_p)
                file_format = mot_ext.lstrip(".")
                file_size = mot_dest.stat().st_size
                cmd.params["duration_sec"] = t_info.get("duration_sec")
                cmd.params["frames"] = t_info.get("total_frames")
            else:
                blend_dest = dest_dir / ("character.blend" if cat == "avatar" else "asset.blend")
                await emit_job("normalizing", "Blender 5.3 归一化朝向、接地并渲染定妆照", filename, 0.55)
                res = await self._run_blender_op(
                    "ingest_model",
                    {
                        "source_path": str(src_path),
                        "dest_blend": str(blend_dest),
                        "out_jpg": str(thumb_p),
                        "asset_id": aid,
                        "category": cat,
                    },
                    timeout=180.0,
                )
                rig_profile = str(res.get("rig_profile") or "")
                file_format = "blend"
                file_size = int(res.get("file_size_bytes") or blend_dest.stat().st_size)

            self.store.save_asset_meta(
                cat,
                aid,
                {
                    "name": cmd.name or aid,
                    "source": "upload",
                    "summary": str(cmd.params.get("summary") or f"上传自 {filename}"),
                    "tags": list(cmd.params.get("tags") or []),
                    "rig_profile": rig_profile,
                    "gender": str(cmd.params.get("gender") or ""),
                    "default_voice": str(cmd.params.get("default_voice") or ("Serena" if cat == "avatar" else "")),
                    "duration_sec": cmd.params.get("duration_sec"),
                    "frames": cmd.params.get("frames"),
                    "compatible_paradigms": CATEGORY_DEFAULT_PARADIGMS.get(cat, ["agent_orchestration"]),
                },
            )
            rec = self.store.resolve_asset(aid) or {
                "id": aid,
                "name": cmd.name or aid,
                "category": cat,
                "source": "upload",
                "status": "ready",
                "rig_profile": rig_profile,
                "file_format": file_format,
                "file_size_bytes": file_size,
            }
            return rec, thumb_p
        finally:
            shutil.rmtree(dl_dir, ignore_errors=True)

    async def _do_extract_motion_from_video(self, cmd: AssetJobDispatchCommand, emit_job: Any) -> tuple[dict[str, Any], Path]:
        aid = sanitize_asset_id(cmd.asset_id)
        source_url = str(cmd.params.get("source_url") or "").strip()
        source_upload_id = str(cmd.params.get("source_upload_id") or "").strip()
        source_filename = str(cmd.params.get("source_filename") or f"{aid}.mp4").strip()
        plugin_id = str(cmd.params.get("downloader_plugin") or "auto").strip()
        start_sec = float(cmd.params.get("start_sec") or 0.0)
        duration_sec = float(cmd.params.get("duration_sec") or 12.0)
        target_fps = int(cmd.params.get("target_fps") or 24)

        dest_dir = self.store.asset_dir("motion", aid)
        dest_dir.mkdir(parents=True, exist_ok=True)
        dl_dir = dest_dir / "_video_src"
        dl_dir.mkdir(parents=True, exist_ok=True)

        async def _noop_emit(*_a: Any, **_kw: Any) -> None:
            return None

        try:
            if source_upload_id:
                await emit_job("downloading", "从云端拉取参考舞蹈视频", source_filename, 0.15)
                dl_res = await pull_uploaded_video(
                    config=self.config,
                    upload_id=source_upload_id,
                    dest_dir=dl_dir,
                    filename_hint=source_filename,
                    emit=_noop_emit,
                    cancel_event=asyncio.Event(),
                )
                video_path = dl_res.local_path
            elif source_url:
                await emit_job("downloading", "正在下载参考舞蹈视频", source_url[:100], 0.15)
                reg = DownloaderRegistry(agent_home=self.config.agent_home)
                dl_headers: dict[str, str] = {}
                cookie_val = str(cmd.params.get("downloader_cookie") or "").strip()
                ua_val = str(cmd.params.get("downloader_ua") or "").strip()
                if cookie_val:
                    dl_headers["Cookie"] = cookie_val
                if ua_val:
                    dl_headers["User-Agent"] = ua_val
                dl_res = await reg.download(
                    url=source_url,
                    dest_dir=dl_dir,
                    plugin_id=plugin_id,
                    env=self.config.build_env(),
                    headers=dl_headers or None,
                    emit=_noop_emit,
                    cancel_event=asyncio.Event(),
                )
                video_path = dl_res.local_path
            else:
                raise ValueError("缺少参考舞蹈视频链接或上传文件")

            model_task = self.config.agent_home / "cache" / "mocap" / "pose_landmarker_heavy.task"
            bvh_dest = dest_dir / "motion.bvh"
            bgm_dest = dest_dir / "bgm.mp3"
            thumb_p = dest_dir / "preview.jpg"

            await emit_job(
                "analyzing",
                "Apple Silicon 本地提取 3D 舞蹈骨骼 (MediaPipe 3D + 解析 IK)",
                f"片段 {start_sec:.1f}s + {duration_sec:.1f}s @ {target_fps}fps",
                0.42,
            )
            info = await asyncio.to_thread(
                extract_bvh_and_bgm_from_video,
                video_path=video_path,
                dest_bvh=bvh_dest,
                dest_bgm=bgm_dest,
                model_task_path=model_task,
                start_sec=start_sec,
                duration_sec=duration_sec,
                target_fps=target_fps,
            )

            await emit_job("thumbnail", "渲染 3 联舞姿封面缩略图", f"{info['frames']} 帧 · {info['bpm']} BPM", 0.76)
            await self._render_motion_triptych_thumb(bvh_dest, thumb_p)

            self.store.save_asset_meta(
                "motion",
                aid,
                {
                    "name": cmd.name or aid,
                    "source": "extracted",
                    "summary": str(cmd.params.get("summary") or f"视频提取 3D 舞步 · {info['duration_sec']}s · {info['bpm']} BPM"),
                    "tags": list(cmd.params.get("tags") or ["舞蹈动捕", "视频提取"]),
                    "compatible_paradigms": CATEGORY_DEFAULT_PARADIGMS["motion"],
                    "bpm": info["bpm"],
                    "duration_sec": info["duration_sec"],
                    "frames": info["frames"],
                    "fps": info["fps"],
                    "beats_sec": info["beats_sec"],
                    "mocap_backend": "mediapipe_3d",
                    "meta": {
                        "bpm": info["bpm"],
                        "duration_sec": info["duration_sec"],
                        "frames": info["frames"],
                        "fps": info["fps"],
                        "beats_sec": info["beats_sec"],
                        "has_bgm": info["has_bgm"],
                        "detected_ratio": info["detected_ratio"],
                        "mocap_backend": "mediapipe_3d",
                    },
                },
            )
            rec = self.store.resolve_asset(aid) or {
                "id": aid,
                "name": cmd.name or aid,
                "category": "motion",
                "source": "extracted",
                "status": "ready",
                "file_format": "bvh",
                "file_size_bytes": bvh_dest.stat().st_size,
                "meta": info,
            }
            return rec, thumb_p
        finally:
            shutil.rmtree(dl_dir, ignore_errors=True)

    async def _do_extract_from_project(self, cmd: AssetJobDispatchCommand, emit_job: Any) -> tuple[dict[str, Any], Path]:
        aid = sanitize_asset_id(cmd.asset_id)
        cat = cmd.category or "character_3d"
        project_id = str(cmd.params.get("project_id") or "")
        scope = str(cmd.params.get("scope") or "characters")
        object_names = list(cmd.params.get("object_names") or [])
        collection_name = str(cmd.params.get("collection_name") or "")

        src_blend = self.config.workspaces_dir / project_id / "scene.blend"
        if not src_blend.is_file():
            raise FileNotFoundError(f"未在 Mac mini 工作区找到源工程文件 {project_id}/scene.blend")

        dest_dir = self.store.asset_dir(cat, aid)
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest_blend = dest_dir / ("character.blend" if cat == "avatar" else "asset.blend")
        thumb_p = dest_dir / "preview.jpg"

        await emit_job("extracting", "正在提取 3D 对象并打包独立 .blend", f"项目={project_id} · scope={scope}", 0.45)
        res = await self._run_blender_op(
            "extract_project",
            {
                "blend_path": str(src_blend),
                "dest_blend": str(dest_blend),
                "out_jpg": str(thumb_p),
                "asset_id": aid,
                "category": cat,
                "scope": scope,
                "object_names": object_names,
                "collection_name": collection_name,
            },
            timeout=180.0,
        )
        self.store.save_asset_meta(
            cat,
            aid,
            {
                "name": cmd.name or aid,
                "source": "extracted",
                "summary": str(cmd.params.get("summary") or f"提取自 3D 工程 {project_id}"),
                "tags": list(cmd.params.get("tags") or ["项目提取", "3D 资产"]),
                "rig_profile": str(res.get("rig_profile") or ""),
                "source_project_id": project_id,
                "compatible_paradigms": CATEGORY_DEFAULT_PARADIGMS.get(cat, ["agent_orchestration"]),
                "meta": {"extracted_objects": res.get("extracted_objects") or []},
            },
        )
        rec = self.store.resolve_asset(aid) or {
            "id": aid,
            "name": cmd.name or aid,
            "category": cat,
            "source": "extracted",
            "status": "ready",
            "source_project_id": project_id,
            "rig_profile": str(res.get("rig_profile") or ""),
            "file_format": "blend",
            "file_size_bytes": int(res.get("file_size_bytes") or 0),
        }
        return rec, thumb_p

    async def _do_generate_studio_backdrop(self, cmd: AssetJobDispatchCommand, emit_job: Any) -> tuple[dict[str, Any], Path]:
        aid = sanitize_asset_id(cmd.asset_id)
        user_prompt = str(cmd.params.get("prompt") or "").strip()
        image_source = str(cmd.params.get("image_source") or "auto").strip()
        image_model = str(cmd.params.get("image_model") or "qwen-image-3.0-pro").strip()
        aspect_ratio = str(cmd.params.get("aspect_ratio") or "16:9").strip()

        dest_dir = self.store.asset_dir("studio_backdrop", aid)
        dest_dir.mkdir(parents=True, exist_ok=True)
        bg_dest = dest_dir / "backdrop.png"
        thumb_p = dest_dir / "preview.jpg"

        full_prompt = (
            "Photorealistic 16:9 architectural interior photograph of an EMPTY modern broadcast studio background, "
            "strictly NO people, NO presenters, NO text, NO logos, eye-level 50mm cinema lens perspective, "
            f"natural f/2.0 optical shallow depth-of-field bokeh, 8k broadcast studio lighting: {user_prompt}"
        )

        api_key = str((cmd.provider_credentials or {}).get("api_key") or self.config.video_api_key or "").strip()
        api_base = str(
            (cmd.provider_credentials or {}).get("base_url")
            or self.config.video_api_base_url
            or "https://token-plan.cn-beijing.maas.aliyuncs.com/api/v1"
        ).strip()

        use_channel = image_source
        if use_channel == "auto":
            use_channel = "token_plan" if api_key else "codex_native"

        if use_channel == "token_plan":
            if not api_key:
                raise RuntimeError("选择了百炼 Token Plan 生图通道，但未检测到 API Key")
            await emit_job("generating", f"百炼 Token Plan ({image_model}) 生成 4K 虚拟影棚", user_prompt[:80], 0.35)
            client = ConceptImageClient(api_key=api_key, base_url=api_base, model=image_model)
            await client.generate_image(asset_id=aid, prompt=full_prompt, dest_path=bg_dest, aspect_ratio=aspect_ratio)
        else:
            await emit_job("generating", "Codex CLI 原生生图生成 4K 虚拟影棚", user_prompt[:80], 0.35)
            ws = self.config.workspaces_dir / f"_asset_{aid}"
            ws.mkdir(parents=True, exist_ok=True)
            codex_prompt = (
                f"Use your built-in `image_generation` tool to generate ONE high-resolution 16:9 empty virtual studio backdrop image "
                f"matching this exact prompt:\n\n{full_prompt}\n\n"
                f"Save or copy the generated PNG directly to `{bg_dest}` (absolute path) and verify the file exists (> 50KB). "
                "Do not include any people, text, or watermarks."
            )

            async def _noop_emit(*_a: Any, **_kw: Any) -> None:
                return None

            cli_res = await run_orchestrator_cli(
                config=self.config,
                cli_backend="codex",
                workspace=ws,
                prompt=codex_prompt,
                env=self.config.build_env(),
                emit=_noop_emit,
                cancel_event=asyncio.Event(),
                mcp_spec=None,
                model=str(cmd.params.get("model") or ""),
                reasoning_effort="low",
                timeout_sec=300,
                role_label="4K 虚拟影棚美术",
            )
            if not bg_dest.is_file():
                # Fallback search inside workspace for generated png/jpg/webp
                found = sorted(
                    [p for p in ws.rglob("*") if p.is_file() and p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp") and p.stat().st_size > 20_000],
                    key=lambda x: x.stat().st_mtime,
                    reverse=True,
                )
                if found:
                    shutil.copy2(found[0], bg_dest)
                else:
                    raise RuntimeError(f"Codex 原生生图未落盘目标背景图 ({cli_res.stderr_tail[:240]})")

        await emit_job("thumbnail", "压缩生成 16:9 高清缩略图并同步云端", bg_dest.name, 0.85)
        await asyncio.to_thread(_make_jpeg_thumb_from_image, bg_dest, thumb_p, 960, 540)
        self.store.save_asset_meta(
            "studio_backdrop",
            aid,
            {
                "name": cmd.name or aid,
                "source": "ai_generated",
                "summary": str(cmd.params.get("summary") or user_prompt[:180]),
                "tags": list(cmd.params.get("tags") or ["AI 影棚", "4K 虚化"]),
                "compatible_paradigms": CATEGORY_DEFAULT_PARADIGMS["studio_backdrop"],
                "meta": {"prompt": user_prompt, "image_source": use_channel, "image_model": image_model},
            },
        )
        rec = self.store.resolve_asset(aid) or {
            "id": aid,
            "name": cmd.name or aid,
            "category": "studio_backdrop",
            "source": "ai_generated",
            "status": "ready",
            "file_format": "png",
            "file_size_bytes": bg_dest.stat().st_size,
        }
        return rec, thumb_p

    async def _do_generate_3d_asset(self, cmd: AssetJobDispatchCommand, emit_job: Any) -> tuple[dict[str, Any], Path]:
        aid = sanitize_asset_id(cmd.asset_id)
        cat = cmd.category if cmd.category in ("character_3d", "prop", "scene_3d") else "prop"
        user_prompt = str(cmd.params.get("prompt") or "").strip()
        cli_backend = str(cmd.params.get("cli_backend") or "codex").strip() or "codex"
        model = str(cmd.params.get("model") or "").strip()

        dest_dir = self.store.asset_dir(cat, aid)
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest_blend = dest_dir / "asset.blend"
        thumb_p = dest_dir / "preview.jpg"

        bo_engine = BlenderOrchestrationEngine(self.config, self.memory)
        ws = bo_engine._prepare_workspace(f"_asset_{aid}")
        short_id = "".join(ch for ch in cmd.job_id if ch.isalnum())[-10:] or str(int(time.time()))
        sock = Path("/tmp") / f"rd_ast_{short_id}.sock"
        env = self.config.build_env()

        await emit_job("modeling", f"启动 Blender 5.3 + {cli_backend} 打造独立 3D 资产", user_prompt[:80], 0.20)
        worker_proc = await bo_engine._start_blender_worker(workspace=ws, socket_path=sock, env=env)
        try:
            mcp_spec = McpServerSpec(
                name="reelduct_blender",
                command=sys.executable,
                args=["-m", "reelduct.cli", "blender-mcp", "--workspace", str(ws), "--socket", str(sock)],
                env={
                    "REELDUCT_TTS_URL": self.config.tts_url,
                    "REELDUCT_POLYHAVEN_CACHE": str(self.config.agent_home / "cache" / "polyhaven"),
                    "REELDUCT_AGENT_HOME": str(self.config.agent_home),
                },
            )
            cat_role = {
                "character_3d": "可复用带骨骼 3D 主角（需完整 Armature 绑定、零穿模关节、双脚落地 z=0、面朝 -Y）",
                "prop": "高质感可复用 3D 道具/产品模型（无损倒角硬表面或精细材质、底部落地 z=0、居中原点）",
                "scene_3d": "三层纵深可复用 3D 场景舞台（地面/建筑/道具层次分明，无空旷灰背景）",
            }[cat]
            asset_prompt = f"""你是 Reelduct 3D 资产库首席技术美术。请先阅读工作区 `skills/SKILL.md` 及 `skills/references/` 下的 Blender 5.3 专家手册，通过已挂载的 `reelduct_blender` MCP 工具打造一件**可跨项目直接复用的精品 3D 资产**！

## 资产规格
- 资产 ID：`{aid}` | 名称：`{cmd.name}` | 分类：`{cat}`（{cat_role}）
- 创作需求：{user_prompt}

## 必选步骤（严禁跳过视觉自检！）
1. 调用 `blender_exec_python` 清空场景（`rk.clear_scene()`），配置临时棚拍灯光与摄像机，按 **轮廓 → 面板折线/倒角 → 细节件/材质** 三层级打造高质感资产（优先用 `rk.apply_hard_surface_stack`、`rk.make_weathered_pbr_material` / `rk.make_stylized_toon_material`、`rk.create_cable_or_pipe`）。
2. 若分类为 `character_3d`，必须建立清晰 `ARM_*` 骨架并用 `rk.parent_object_to_bone`（或合理自动权重）绑定，保证后续视频项目直接加载即可做动作动画！
3. **必须调用 `blender_render_preview(frame=1, tag="asset_qa")`** 视觉自检：检查比例、接地、光影与材质对比度；如有粗糙/穿模立即修复并再次预览确认！
4. 确认满意后，调用 `blender_snapshot(action="save", name="final_asset")` 将最终工程保存至 `scene.blend`，随后输出简短中文总结。不要执行长视频序列渲染！
"""

            async def _noop_emit(*_a: Any, **_kw: Any) -> None:
                return None

            await run_orchestrator_cli(
                config=self.config,
                cli_backend=cli_backend,
                workspace=ws,
                prompt=asset_prompt,
                env=env,
                emit=_noop_emit,
                cancel_event=asyncio.Event(),
                mcp_spec=mcp_spec,
                model=model,
                reasoning_effort="medium",
                timeout_sec=900,
                role_label="3D 资产库技术美术",
            )
        finally:
            await bo_engine._stop_blender_worker(worker_proc, sock)

        scene_blend = ws / "scene.blend"
        if not scene_blend.is_file():
            snaps = sorted((ws / "snapshots").glob("*.blend"), key=lambda x: x.stat().st_mtime, reverse=True)
            if snaps:
                shutil.copy2(snaps[0], scene_blend)
            else:
                raise RuntimeError("AI 制作 3D 资产未输出有效 scene.blend")

        await emit_job("packaging", "打包独立可复用 asset.blend 并渲染棚拍定妆封面", cmd.name, 0.85)
        scope = "characters" if cat == "character_3d" else ("environment" if cat == "scene_3d" else "all")
        res = await self._run_blender_op(
            "extract_project",
            {
                "blend_path": str(scene_blend),
                "dest_blend": str(dest_blend),
                "out_jpg": str(thumb_p),
                "asset_id": aid,
                "category": cat,
                "scope": scope if cat != "prop" else "all",
            },
            timeout=180.0,
        )
        self.store.save_asset_meta(
            cat,
            aid,
            {
                "name": cmd.name or aid,
                "source": "ai_generated",
                "summary": str(cmd.params.get("summary") or user_prompt[:180]),
                "tags": list(cmd.params.get("tags") or ["AI 生成", "Blender 5.3"]),
                "rig_profile": str(res.get("rig_profile") or ""),
                "compatible_paradigms": CATEGORY_DEFAULT_PARADIGMS.get(cat, ["agent_orchestration"]),
                "meta": {"prompt": user_prompt, "extracted_objects": res.get("extracted_objects") or []},
            },
        )
        rec = self.store.resolve_asset(aid) or {
            "id": aid,
            "name": cmd.name or aid,
            "category": cat,
            "source": "ai_generated",
            "status": "ready",
            "rig_profile": str(res.get("rig_profile") or ""),
            "file_format": "blend",
            "file_size_bytes": int(res.get("file_size_bytes") or 0),
        }
        return rec, thumb_p
