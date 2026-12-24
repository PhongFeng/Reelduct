"""Standard `stdio` MCP Server (`reelduct blender-mcp`) exposing Reelduct's 3D CG production toolchain.

Works uniformly with Codex CLI, Antigravity CLI, Qoder CN CLI, and any custom MCP Agent CLI.
Returns standard MCP `ImageContent` on concept art, viewport previews, and 6-frame contact sheets
so multimodal director models (such as `gpt-6.3-astra`) can visually inspect and refine their 3D work.
"""
from __future__ import annotations

import asyncio
import base64
import json
import math
import os
import re
import socket
import time
from pathlib import Path
from typing import Any

import httpx
try:
    from mcp.server.mcpserver import MCPServer
except ImportError:  # pragma: no cover - compatibility with mcp 1.x
    from mcp.server.fastmcp import FastMCP as MCPServer  # type: ignore[assignment]
from mcp.types import ImageContent, TextContent

from reelduct.agent.assets.asset_store import UnifiedAssetStore
from reelduct.agent.engines.blender_orchestration.asset3d_client import ExternalAsset3DClient
from reelduct.agent.engines.blender_orchestration.concept_image_client import ConceptImageClient
from reelduct.agent.engines.blender_orchestration.polyhaven_client import PolyHavenClient
from reelduct.agent.engines.blender_orchestration.video_composer import (
    compose_blender_video,
    compute_wav_duration_and_envelope,
)


def _stitch_contact_sheet_pil(tiles: list[dict[str, Any]], out_path: Path, tile_w: int, tile_h: int) -> Path:
    from PIL import Image, ImageDraw

    cols = min(3, max(1, len(tiles)))
    rows = (len(tiles) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * tile_w, rows * tile_h), (18, 20, 26))
    draw = ImageDraw.Draw(sheet)
    for idx, t in enumerate(tiles):
        r, c = divmod(idx, cols)
        p = Path(str(t["path"]))
        if p.is_file():
            with Image.open(p) as im:
                sheet.paste(im.convert("RGB").resize((tile_w, tile_h)), (c * tile_w, r * tile_h))
        x0, y0 = c * tile_w + 8, r * tile_h + 8
        draw.rectangle([x0 - 4, y0 - 2, x0 + 88, y0 + 20], fill=(10, 12, 18))
        draw.text((x0, y0), f"Frame {t['frame']}", fill=(255, 255, 255))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_path)
    return out_path


def _image_to_mcp_content(image_path: Path, max_dim: int = 960) -> ImageContent:
    """Load and downscale preview image into compact JPEG ImageContent for fast multimodal critique."""
    from PIL import Image
    import io

    with Image.open(image_path) as im:
        rgb = im.convert("RGB")
        if max(rgb.size) > max_dim:
            rgb.thumbnail((max_dim, max_dim))
        buf = io.BytesIO()
        rgb.save(buf, format="JPEG", quality=86, optimize=True)
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return ImageContent(type="image", data=b64, mimeType="image/jpeg")


class BlenderRpcClient:
    """Thin JSON-RPC over Unix Domain Socket client talking to `blender_worker.py`."""

    def __init__(self, socket_path: Path) -> None:
        self.socket_path = socket_path

    def call_sync(self, method: str, params: dict[str, Any] | None = None, timeout: float = 1800.0) -> dict[str, Any]:
        if not self.socket_path.exists():
            raise RuntimeError(f"Blender Headless Worker socket 未就绪: {self.socket_path}")
        payload = (json.dumps({"method": method, "params": params or {}}, ensure_ascii=False) + "\n").encode("utf-8")
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(timeout)
        try:
            sock.connect(str(self.socket_path))
            sock.sendall(payload)
            chunks: list[bytes] = []
            while True:
                data = sock.recv(65536)
                if not data:
                    break
                chunks.append(data)
                if b"\n" in data:
                    break
        finally:
            sock.close()
        raw = b"".join(chunks).decode("utf-8", errors="replace").strip()
        if not raw:
            raise RuntimeError(f"Blender Worker returned empty response for {method}")
        resp = json.loads(raw.splitlines()[0])
        if not resp.get("ok"):
            err = str(resp.get("error") or "Unknown Blender error")
            tb = str(resp.get("traceback") or "")
            raise RuntimeError(f"{err}\n{tb}".strip())
        return dict(resp.get("result") or {})

    async def call(self, method: str, params: dict[str, Any] | None = None, timeout: float = 1800.0) -> dict[str, Any]:
        return await asyncio.to_thread(self.call_sync, method, params, timeout)


def create_blender_mcp_server(
    *,
    workspace: Path,
    socket_path: Path | None = None,
    tts_url: str = "",
    polyhaven_cache: Path | None = None,
    image_api_key: str = "",
    image_api_base_url: str = "",
    asset3d_provider: str = "",
    asset3d_api_key: str = "",
) -> MCPServer:
    """Build and return the configured MCPServer instance for a Blender 3D project workspace."""
    ws = workspace.resolve()
    ws.mkdir(parents=True, exist_ok=True)
    sock = (socket_path or (ws / "blender_worker.sock")).resolve()
    events_file = ws / "mcp_events.jsonl"
    manifest_file = ws / "audio_manifest.json"
    cfg_file = ws / "project.config.json"

    resolved_tts = (tts_url or os.environ.get("REELDUCT_TTS_URL") or "http://127.0.0.1:8791").rstrip("/")
    resolved_ph_cache = polyhaven_cache or Path(os.environ.get("REELDUCT_POLYHAVEN_CACHE") or (Path.home() / "Reelduct" / "cache" / "polyhaven"))
    resolved_img_key = image_api_key or os.environ.get("REELDUCT_VIDEO_API_KEY") or ""
    resolved_img_base = image_api_base_url or os.environ.get("REELDUCT_VIDEO_API_BASE_URL") or ""
    resolved_3d_prov = asset3d_provider or os.environ.get("REELDUCT_ASSET3D_PROVIDER") or ""
    resolved_3d_key = asset3d_api_key or os.environ.get("REELDUCT_ASSET3D_API_KEY") or ""
    agent_home = Path(os.environ.get("REELDUCT_AGENT_HOME") or (Path.home() / "Reelduct")).expanduser()
    asset_store = UnifiedAssetStore(
        assets_dir=Path(os.environ.get("REELDUCT_ASSETS_DIR") or (agent_home / "assets")),
        avatars_dir=Path(os.environ.get("REELDUCT_AVATARS_DIR") or (agent_home / "avatars")),
        scenes_dir=Path(os.environ.get("REELDUCT_SCENES_DIR") or (agent_home / "scenes")),
        hdri_dir=Path(os.environ.get("REELDUCT_HDRI_CACHE_DIR") or (agent_home / "cache" / "hdri")),
    )

    rpc = BlenderRpcClient(sock)
    polyhaven = PolyHavenClient(resolved_ph_cache)
    asset3d = ExternalAsset3DClient(provider=resolved_3d_prov, api_key=resolved_3d_key)

    def _emit_event(stage: str, kind: str, title: str, detail: str, progress: float | None = None) -> None:
        rec = {
            "ts": time.time(),
            "stage": stage,
            "kind": kind,
            "title": title,
            "detail": detail[:600],
            "progress": progress,
        }
        try:
            with events_file.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        except Exception:
            pass

    def _load_cfg() -> dict[str, Any]:
        if cfg_file.is_file():
            try:
                return json.loads(cfg_file.read_text(encoding="utf-8"))
            except Exception:
                pass
        return {"width": 1280, "height": 720, "fps": 24, "aspect_ratio": "16:9", "voice": "Vivian", "language": "Chinese"}

    def _load_audio_manifest() -> dict[str, Any]:
        if manifest_file.is_file():
            try:
                return json.loads(manifest_file.read_text(encoding="utf-8"))
            except Exception:
                pass
        return {"fps": _load_cfg().get("fps", 24), "tracks": []}

    def _save_audio_manifest(data: dict[str, Any]) -> None:
        manifest_file.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    mcp = MCPServer("reelduct-blender")

    @mcp.tool()
    async def get_production_blueprint() -> str:
        """Read the approved 3D storyboard blueprint, project config, audio manifest, and existing concepts/snapshots."""
        _emit_event("preparing", "mcp", "读取 3D 制片蓝图", "加载已审批分镜、配置与工作区资产状态", 0.14)
        sb_path = ws / "storyboard.json"
        sb = json.loads(sb_path.read_text(encoding="utf-8")) if sb_path.is_file() else {}
        concepts = sorted(p.name for p in (ws / "concepts").glob("*.png")) if (ws / "concepts").is_dir() else []
        snaps = sorted(p.name for p in (ws / "snapshots").glob("*.blend")) if (ws / "snapshots").is_dir() else []
        payload = {
            "workspace": str(ws),
            "config": _load_cfg(),
            "storyboard": sb,
            "audio_manifest": _load_audio_manifest(),
            "existing_concepts": concepts,
            "existing_snapshots": snaps,
            "asset3d_provider_configured": asset3d.configured,
        }
        return json.dumps(payload, ensure_ascii=False, indent=2)

    @mcp.tool()
    async def synthesize_narration(
        scene_id: str,
        text: str,
        speaker: str = "",
        language: str = "",
        pause_after_sec: float = 0.35,
    ) -> str:
        """Synthesize voiceover WAV via local Qwen3-TTS Base-bf16 (voice-anchored), computing exact frame range & lip-sync audio envelope."""
        cfg = _load_cfg()
        fps = int(cfg.get("fps") or 24)
        spk = speaker.strip() or str(cfg.get("voice") or "Vivian")
        lang = language.strip() or str(cfg.get("language") or "Chinese")
        safe_id = re.sub(r"[^a-zA-Z0-9_-]", "_", scene_id.strip() or "scene_01")
        _emit_event("tts", "tts", f"合成旁白 · {safe_id}", f"{spk} ({lang}) · {text[:80]}", 0.20)

        audio_dir = ws / "audio"
        audio_dir.mkdir(parents=True, exist_ok=True)
        wav_path = audio_dir / f"{safe_id}.wav"
        env_path = audio_dir / f"{safe_id}_envelope.json"

        # Stable per-project seed so voice timbre stays locked across scenes
        proj_seed = abs(hash(ws.name)) % 100000 + 100
        async with httpx.AsyncClient(timeout=180.0, trust_env=False) as client:
            resp = await client.post(
                f"{resolved_tts}/v1/synthesize",
                json={
                    "text": text.strip(),
                    "speaker": spk,
                    "language": lang,
                    "instruct": str(cfg.get("voice_instruct") or ""),
                    "seed": proj_seed,
                    "output_path": str(wav_path),
                },
            )
            resp.raise_for_status()
            ctype = resp.headers.get("content-type", "").lower()
            if "json" in ctype or resp.content[:1] == b"{":
                tts_data = resp.json()
                src_wav = Path(str(tts_data.get("wav_path") or "")).expanduser()
                if src_wav.is_file() and src_wav.resolve() != wav_path.resolve():
                    import shutil

                    shutil.copy2(src_wav, wav_path)
                elif tts_data.get("wav_base64"):
                    wav_path.write_bytes(base64.b64decode(str(tts_data["wav_base64"])))
            else:
                wav_path.write_bytes(resp.content)

        if not wav_path.is_file() or wav_path.read_bytes()[:4] != b"RIFF":
            raise RuntimeError(f"Qwen3-TTS 未返回有效 RIFF WAV 文件: {wav_path}")

        dur_sec, envelope = compute_wav_duration_and_envelope(wav_path, fps=fps)
        env_path.write_text(json.dumps({"scene_id": safe_id, "fps": fps, "duration_sec": dur_sec, "envelope": envelope}), encoding="utf-8")

        manifest = _load_audio_manifest()
        tracks: list[dict[str, Any]] = [t for t in manifest.get("tracks", []) if t.get("scene_id") != safe_id]
        # Compute sequential start_sec based on prior tracks
        cursor_sec = 0.0
        for t in tracks:
            cursor_sec = max(cursor_sec, float(t.get("start_sec") or 0.0) + float(t.get("duration_sec") or 0.0) + float(t.get("pause_after_sec") or 0.35))
        start_frame = int(round(cursor_sec * fps)) + 1
        dur_frames = max(1, int(math.ceil((dur_sec + max(0.0, pause_after_sec)) * fps)))
        end_frame = start_frame + dur_frames - 1

        track_entry = {
            "scene_id": safe_id,
            "text": text.strip(),
            "speaker": spk,
            "wav_path": str(wav_path),
            "envelope_path": str(env_path),
            "start_sec": round(cursor_sec, 3),
            "duration_sec": dur_sec,
            "pause_after_sec": round(max(0.0, float(pause_after_sec)), 3),
            "start_frame": start_frame,
            "end_frame": end_frame,
            "frame_count": dur_frames,
        }
        tracks.append(track_entry)
        manifest["fps"] = fps
        manifest["tracks"] = tracks
        manifest["total_frames"] = max((int(t["end_frame"]) for t in tracks), default=fps * 4)
        _save_audio_manifest(manifest)

        return json.dumps(track_entry, ensure_ascii=False, indent=2)

    @mcp.tool()
    async def generate_concept_image(
        asset_id: str,
        prompt: str,
        aspect_ratio: str = "16:9",
        model: str = "",
    ) -> list[TextContent | ImageContent]:
        """Generate a 2D character turnaround or scene concept art image via Token Plan (qwen-image-3.0-pro) and return it visually."""
        cfg = _load_cfg()
        safe_id = re.sub(r"[^a-zA-Z0-9_-]", "_", asset_id.strip() or "concept_01")
        chosen_model = model.strip() or str(cfg.get("image_model") or "qwen-image-3.0-pro")
        _emit_event("concept", "concept", f"生成概念参考图 · {safe_id}", f"{chosen_model} · {prompt[:100]}", 0.28)

        client = ConceptImageClient(api_key=resolved_img_key, base_url=resolved_img_base)
        dest = ws / "concepts" / f"{safe_id}.png"
        res = await client.generate_image(
            asset_id=safe_id,
            prompt=prompt,
            dest_path=dest,
            model=chosen_model,
            aspect_ratio=aspect_ratio,
        )
        meta_json = json.dumps(
            {
                "asset_id": res.asset_id,
                "model": res.model,
                "local_path": str(res.local_path),
                "width": res.width,
                "height": res.height,
            },
            ensure_ascii=False,
        )
        return [
            TextContent(type="text", text=meta_json),
            _image_to_mcp_content(res.local_path),
        ]

    @mcp.tool()
    async def polyhaven_search(query: str, asset_type: str = "hdris", limit: int = 8) -> str:
        """Search free CC0 Poly Haven assets (asset_type: 'hdris' | 'textures' | 'models')."""
        _emit_event("modeling", "mcp", f"搜索 Poly Haven ({asset_type})", f"关键词: {query}", 0.34)
        items = await polyhaven.search_assets(query=query, asset_type=asset_type, limit=limit)
        return json.dumps(items, ensure_ascii=False, indent=2)

    @mcp.tool()
    async def polyhaven_download(asset_id: str, asset_type: str = "hdris", resolution: str = "1k") -> str:
        """Download and cache a free CC0 Poly Haven HDRI, PBR texture pack, or GLTF model."""
        _emit_event("modeling", "mcp", f"下载 Poly Haven 资产 · {asset_id}", f"type={asset_type} · {resolution}", 0.38)
        info = await polyhaven.download_asset(asset_id=asset_id, asset_type=asset_type, resolution=resolution)
        return json.dumps(info, ensure_ascii=False, indent=2)

    @mcp.tool()
    async def blender_exec_python(
        code: str,
        label: str = "step",
        snapshot_name: str = "",
        stage_hint: str = "modeling",
    ) -> str:
        """Execute modular Blender 5.3 Python (`bpy` + pre-imported `rk` = `reelduct_bpy_kit`) inside the persistent headless worker."""
        st = stage_hint if stage_hint in ("modeling", "rigging", "animation", "rendering") else "modeling"
        prog = {"modeling": 0.48, "rigging": 0.62, "animation": 0.72, "rendering": 0.80}.get(st, 0.50)
        _emit_event(st, "blender", f"Blender 执行脚本 · {label}", f"{len(code.splitlines())} 行 bpy 代码" + (f" · 快照 {snapshot_name}" if snapshot_name else ""), prog)
        res = await rpc.call("exec_python", {"code": code, "label": label, "snapshot_name": snapshot_name})
        return json.dumps(res, ensure_ascii=False, indent=2)

    @mcp.tool()
    async def blender_inspect_scene() -> str:
        """Inspect all objects, vertex counts, materials, armatures/bones, cameras, lights, timeline markers, and snapshots in Blender."""
        _emit_event("modeling", "blender", "检视 3D 场景树", "读取物体、骨骼、材质、摄像机与帧范围", None)
        res = await rpc.call("inspect_scene")
        return json.dumps(res, ensure_ascii=False, indent=2)

    @mcp.tool()
    async def blender_snapshot(action: str = "save", name: str = "v01_checkpoint") -> str:
        """Save or rollback a `.blend` scene snapshot (action: 'save' | 'load')."""
        method = "load_snapshot" if action.strip().lower() == "load" else "save_snapshot"
        _emit_event("modeling", "blender", f"Blender 快照 ({action}) · {name}", "", None)
        res = await rpc.call(method, {"name": name})
        return json.dumps(res, ensure_ascii=False, indent=2)

    @mcp.tool()
    async def blender_import_asset(
        path: str,
        collection: str = "ImportedAssets",
        location_json: str = "[0, 0, 0]",
        scale: float = 1.0,
    ) -> str:
        """Import a `.glb`, `.gltf`, `.fbx`, or `.obj` 3D model into the active Blender scene."""
        try:
            loc = json.loads(location_json)
        except Exception:
            loc = [0.0, 0.0, 0.0]
        _emit_event("modeling", "blender", f"导入 3D 模型 · {Path(path).name}", f"集合={collection}", None)
        res = await rpc.call("import_asset", {"path": path, "collection": collection, "location": loc, "scale": scale})
        return json.dumps(res, ensure_ascii=False, indent=2)

    @mcp.tool()
    async def blender_list_library_assets(category: str = "") -> str:
        """List reusable Reelduct Asset Library items (avatars, 4K studio backdrops, 3D characters, 3D scenes, props, HDRIs) available on this compute node."""
        cat = category.strip().lower()
        items = asset_store.scan_all_assets()
        if cat:
            items = [it for it in items if str(it.get("category") or "").lower() == cat]
        compact = [
            {
                "id": it["id"],
                "name": it["name"],
                "category": it["category"],
                "source": it["source"],
                "summary": it["summary"],
                "tags": it["tags"],
                "file_format": it["file_format"],
                "rig_profile": it.get("rig_profile", ""),
                "compatible_paradigms": it.get("compatible_paradigms", []),
            }
            for it in items
        ]
        _emit_event("modeling", "mcp", "查询统一资产库", f"分类={cat or '全部'} · 共 {len(compact)} 项可复用资产", None)
        return json.dumps(compact, ensure_ascii=False, indent=2)

    @mcp.tool()
    async def blender_load_library_asset(
        asset_id: str,
        location_json: str = "[0, 0, 0]",
        rotation_z_deg: float = 0.0,
        scale: float = 1.0,
        collection_name: str = "",
    ) -> str:
        """Load a reusable asset from the Reelduct Asset Library directly into the active Blender 5.3 scene (supports .blend, .vrm, .glb, .fbx, 4K studio backdrop, and HDRI)."""
        rec = asset_store.resolve_asset(asset_id)
        if not rec:
            raise FileNotFoundError(f"资产库中未找到 '{asset_id}'，可先调用 blender_list_library_assets 查看可用资产 ID。")
        try:
            loc = json.loads(location_json)
        except Exception:
            loc = [0.0, 0.0, 0.0]
        _emit_event(
            "modeling",
            "blender",
            f"加载资产库复用资产 · {rec['name']}",
            f"id={rec['id']} · category={rec['category']} · format={rec['file_format']}",
            0.44,
        )
        res = await rpc.call(
            "load_library_asset",
            {
                "asset_id": rec["id"],
                "category": rec["category"],
                "path": rec["primary_path"],
                "location": loc,
                "rotation_z_deg": float(rotation_z_deg),
                "scale": float(scale),
                "collection_name": collection_name.strip(),
            },
            timeout=150.0,
        )
        return json.dumps({**res, "asset_name": rec["name"], "summary": rec["summary"]}, ensure_ascii=False, indent=2)

    @mcp.tool()
    async def blender_render_preview(
        frame: int = 1,
        camera_name: str = "",
        width: int = 768,
        height: int = 432,
        samples: int = 16,
        tag: str = "check",
    ) -> list[TextContent | ImageContent]:
        """Render a fast single-frame preview in Blender 5.3 Metal GPU and return the PNG image directly for visual self-critique."""
        _emit_event("modeling", "blender", f"渲染视觉自检预览 · Frame {frame}", f"{width}x{height} · {samples}spp · {tag}", 0.56)
        res = await rpc.call(
            "render_preview",
            {
                "frame": int(frame),
                "camera_name": camera_name,
                "width": int(width),
                "height": int(height),
                "samples": int(samples),
                "tag": tag,
            },
        )
        img_path = Path(res["path"])
        return [
            TextContent(type="text", text=json.dumps(res, ensure_ascii=False)),
            _image_to_mcp_content(img_path),
        ]

    @mcp.tool()
    async def blender_render_contact_sheet(
        frames_csv: str = "",
        tile_width: int = 448,
        tile_height: int = 252,
        samples: int = 12,
    ) -> list[TextContent | ImageContent]:
        """Render up to 6 key animation frames stitched into a 2x3 contact sheet PNG for motion & framing review."""
        frames = [int(x.strip()) for x in frames_csv.split(",") if x.strip().isdigit()] if frames_csv.strip() else []
        _emit_event("animation", "blender", "渲染 6 宫格动作自检拼图", f"frames={frames or 'auto-6'}", 0.76)
        res = await rpc.call(
            "render_contact_sheet",
            {"frames": frames, "tile_width": int(tile_width), "tile_height": int(tile_height), "samples": int(samples)},
        )
        out_path = Path(res["path"])
        if res.get("needs_stitch") and res.get("tiles"):
            _stitch_contact_sheet_pil(res["tiles"], out_path, int(res["tile_width"]), int(res["tile_height"]))
            res["needs_stitch"] = False
        return [
            TextContent(type="text", text=json.dumps({k: v for k, v in res.items() if k != "tiles"}, ensure_ascii=False)),
            _image_to_mcp_content(out_path, max_dim=1344),
        ]

    @mcp.tool()
    async def blender_render_and_compose(
        frame_start: int = 1,
        frame_end: int = 0,
        burn_subtitles: bool = True,
    ) -> str:
        """Render the full Blender 5.3 Metal GPU PNG sequence, compose with Qwen3-TTS audio & subtitles via FFmpeg, and run QC."""
        cfg = _load_cfg()
        manifest = _load_audio_manifest()
        fps = int(cfg.get("fps") or 24)
        width = int(cfg.get("width") or 1280)
        height = int(cfg.get("height") or 720)
        aspect_ratio = str(cfg.get("aspect_ratio") or "16:9")
        samples = int(cfg.get("render_samples") or 36)
        resolved_end = int(frame_end) if int(frame_end) > 0 else int(manifest.get("total_frames") or fps * 6)
        progress_file = ws / "render_progress.json"
        progress_file.unlink(missing_ok=True)

        _emit_event(
            "rendering",
            "render",
            f"启动 Blender 5.3 动画渲染 ({frame_start}–{resolved_end} 帧)",
            f"{width}x{height} @ {fps}fps · {samples}spp · Metal GPU",
            0.80,
        )

        # Background monitor to stream live frame rendering progress into mcp_events.jsonl
        stop_mon = asyncio.Event()

        async def _monitor_progress() -> None:
            last_rendered = 0
            while not stop_mon.is_set():
                await asyncio.sleep(1.5)
                if progress_file.is_file():
                    try:
                        p = json.loads(progress_file.read_text(encoding="utf-8"))
                        cur = int(p.get("rendered") or 0)
                        tot = max(1, int(p.get("total") or 1))
                        if cur > last_rendered:
                            last_rendered = cur
                            frac = 0.80 + 0.13 * (cur / float(tot))
                            _emit_event(
                                "rendering",
                                "render",
                                f"Blender 渲染进度 {cur}/{tot} 帧 ({int(round(cur * 100 / tot))}%)",
                                f"已用 {p.get('elapsed_sec', 0)}s · 预计剩余 {p.get('eta_sec', 0)}s",
                                round(frac, 3),
                            )
                    except Exception:
                        pass

        mon_task = asyncio.create_task(_monitor_progress())
        try:
            render_res = await rpc.call(
                "render_animation",
                {
                    "frame_start": int(frame_start),
                    "frame_end": resolved_end,
                    "width": width,
                    "height": height,
                    "samples": samples,
                    "progress_file": str(progress_file),
                    "clean_frames": True,
                },
                timeout=2400.0,
            )
        finally:
            stop_mon.set()
            await asyncio.gather(mon_task, return_exceptions=True)

        _emit_event("rendering", "render", "FFmpeg 音画与字幕封装", "合成 PNG 帧序列 + Qwen3-TTS 旁白 + -16 LUFS 响度归一", 0.94)
        out_video = ws / "out" / "final.mp4"
        out_poster = ws / "out" / "poster.jpg"
        qc = await asyncio.to_thread(
            compose_blender_video,
            frames_dir=ws / "frames",
            audio_tracks=manifest.get("tracks") or [],
            out_video=out_video,
            out_poster=out_poster,
            fps=fps,
            width=width,
            height=height,
            aspect_ratio=aspect_ratio,  # type: ignore[arg-type]
            burn_subtitles=bool(burn_subtitles and cfg.get("enable_subtitles", True)),
        )
        qc_path = ws / "out" / "qc.json"
        qc_path.write_text(qc.model_dump_json(indent=2), encoding="utf-8")
        _emit_event(
            "qc",
            "qc",
            "3D 成片质量门禁通过" if qc.passed else "3D 成片质量门禁告警",
            f"{qc.width}x{qc.height} · {qc.duration_sec:.1f}s · {qc.video_codec}/{qc.audio_codec}" + (f" · issues={qc.issues}" if qc.issues else ""),
            0.96,
        )
        return json.dumps(
            {
                "video_path": str(out_video),
                "poster_path": str(out_poster),
                "render": render_res,
                "qc": qc.model_dump(),
            },
            ensure_ascii=False,
            indent=2,
        )

    if asset3d.configured:

        @mcp.tool()
        async def generate_3d_glb_from_image(
            asset_id: str,
            concept_image_path: str,
            auto_rig: bool = True,
        ) -> str:
            """Generate a textured & auto-rigged `.glb` 3D character/asset from a concept image via configured Tripo3D/Meshy API."""
            safe_id = re.sub(r"[^a-zA-Z0-9_-]", "_", asset_id.strip() or "char_01")
            _emit_event("modeling", "mcp", f"AI 图生 3D ({asset3d.provider}) · {safe_id}", f"auto_rig={auto_rig}", 0.45)
            dest = ws / "assets_3d" / f"{safe_id}.glb"
            res = await asset3d.image_to_glb(
                asset_id=safe_id,
                image_path=Path(concept_image_path),
                dest_glb=dest,
                auto_rig=auto_rig,
            )
            return json.dumps(
                {
                    "asset_id": res.asset_id,
                    "provider": res.provider,
                    "glb_path": str(res.glb_path),
                    "rigged": res.rigged,
                    "task_id": res.task_id,
                },
                ensure_ascii=False,
                indent=2,
            )

    return mcp


def run_blender_mcp_stdio(
    *,
    workspace: Path,
    socket_path: Path | None = None,
) -> int:
    server = create_blender_mcp_server(workspace=workspace, socket_path=socket_path)
    server.run(transport="stdio")
    return 0
