"""Standard `stdio` MCP Server (`reelduct digital-human-mcp`) exposing Reelduct's GNM Body + Blender 5.3
Digital Human creation, avatar reuse, studio LED screen rendering, Qwen3-TTS + Mandarin alignment,
timeline baking, 6-frame lip-sync/gesture visual QA, and Metal GPU rendering tools.
"""
from __future__ import annotations

import asyncio
import base64
import io
import json
import math
import os
import re
import shutil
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
from reelduct.agent.assets.video_to_bvh import detect_audio_beats
from reelduct.agent.engines.blender_orchestration.concept_image_client import ConceptImageClient
from reelduct.agent.engines.blender_orchestration.mcp_server import BlenderRpcClient
from reelduct.agent.engines.blender_orchestration.video_composer import compose_blender_video
from reelduct.agent.engines.digital_human.avatar_store import AvatarStore, sanitize_asset_id
from reelduct.agent.engines.digital_human.mandarin_aligner import (
    align_mandarin_speech,
    compile_unified_timeline,
)


def _image_to_mcp_content(image_path: Path, max_dim: int = 960) -> ImageContent:
    from PIL import Image

    with Image.open(image_path) as im:
        rgb = im.convert("RGB")
        if max(rgb.size) > max_dim:
            rgb.thumbnail((max_dim, max_dim))
        buf = io.BytesIO()
        rgb.save(buf, format="JPEG", quality=86, optimize=True)
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return ImageContent(type="image", data=b64, mimeType="image/jpeg")


def _stitch_labeled_contact_sheet(
    tiles: list[dict[str, Any]],
    labels: list[str],
    out_path: Path,
    tile_w: int,
    tile_h: int,
) -> Path:
    from PIL import Image, ImageDraw

    cols = min(3, max(1, len(tiles)))
    rows = (len(tiles) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * tile_w, rows * tile_h), (16, 19, 26))
    draw = ImageDraw.Draw(sheet)
    for idx, t in enumerate(tiles):
        r, c = divmod(idx, cols)
        p = Path(str(t["path"]))
        if p.is_file():
            with Image.open(p) as im:
                sheet.paste(im.convert("RGB").resize((tile_w, tile_h)), (c * tile_w, r * tile_h))
        lbl = labels[idx] if idx < len(labels) else f"Frame {t['frame']}"
        tag_txt = f"F{t['frame']} · {lbl}"
        x0, y0 = c * tile_w + 8, r * tile_h + 8
        draw.rectangle([x0 - 4, y0 - 2, x0 + len(tag_txt) * 7 + 14, y0 + 22], fill=(10, 14, 24))
        draw.text((x0 + 2, y0 + 2), tag_txt, fill=(248, 250, 252))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_path, format="JPEG", quality=86, optimize=True)
    return out_path


def _render_led_screen_png(
    out_path: Path,
    *,
    title: str,
    bullets: list[str],
    theme: str = "dark_tech",
) -> Path:
    """Render an ultra-crisp 1920x1080 supersampled Chinese LED studio slide graphic via Pillow + macOS CJK fonts."""
    from PIL import Image, ImageDraw, ImageFont

    w, h = 1920, 1080
    if theme == "light_studio":
        bg_top, bg_bot = (244, 247, 253), (228, 236, 250)
        accent, title_col, body_col, card_col = (79, 70, 229), (15, 23, 42), (30, 41, 59), (255, 255, 255)
    elif theme == "warm_office":
        bg_top, bg_bot = (34, 28, 26), (52, 40, 34)
        accent, title_col, body_col, card_col = (245, 158, 11), (255, 251, 235), (236, 226, 214), (62, 49, 43)
    else:
        bg_top, bg_bot = (11, 18, 34), (20, 33, 60)
        accent, title_col, body_col, card_col = (56, 189, 248), (248, 250, 252), (226, 232, 240), (26, 40, 72)

    im = Image.new("RGB", (w, h), bg_top)
    draw = ImageDraw.Draw(im)
    for y in range(h):
        t = y / float(h)
        col = tuple(int(bg_top[c] * (1 - t) + bg_bot[c] * t) for c in range(3))
        draw.line([(0, y), (w, y)], fill=col)

    draw.rectangle([84, 82, 108, 212], fill=accent)

    font_candidates = [
        "/System/Library/Fonts/PingFang.ttc",
        "/System/Library/Fonts/STHeiti Medium.ttc",
        "/System/Library/Fonts/Hiragino Sans GB.ttc",
        "/Library/Fonts/Arial Unicode.ttf",
        "C:/Windows/Fonts/msyh.ttc",
    ]
    font_path = next((fp for fp in font_candidates if Path(fp).is_file()), None)

    def _load_font(size: int) -> Any:
        if font_path:
            try:
                return ImageFont.truetype(font_path, size=size)
            except Exception:
                pass
        return ImageFont.load_default()

    f_eyebrow = _load_font(34)
    f_title = _load_font(82)
    f_bullet = _load_font(50)

    draw.text((138, 84), "REELDUCT DIGITAL HUMAN STUDIO", fill=accent, font=f_eyebrow)
    draw.text((138, 138), (title or "AI 数字人演播室")[:26], fill=title_col, font=f_title)

    y_cursor = 314
    for idx, b in enumerate((bullets or ["实时中文口型同步 · 15 种标准音素口型", "关键词驱动手势锚点 · 跨场景人物复用"])[:4]):
        draw.rounded_rectangle([108, y_cursor, w - 108, y_cursor + 144], radius=24, fill=card_col, outline=accent, width=3)
        draw.ellipse([150, y_cursor + 45, 204, y_cursor + 99], fill=accent)
        draw.text((167, y_cursor + 50), str(idx + 1), fill=(255, 255, 255), font=f_eyebrow)
        draw.text((240, y_cursor + 42), str(b)[:36], fill=body_col, font=f_bullet)
        y_cursor += 176

    out_path.parent.mkdir(parents=True, exist_ok=True)
    im.save(out_path, format="PNG")
    return out_path


def create_digital_human_mcp_server(
    *,
    workspace: Path,
    socket_path: Path | None = None,
    tts_url: str = "",
    gnm_cache_dir: Path | None = None,
    avatars_dir: Path | None = None,
    scenes_dir: Path | None = None,
) -> MCPServer:
    """Build and return the configured MCPServer instance for a Digital Human project workspace."""
    ws = workspace.resolve()
    ws.mkdir(parents=True, exist_ok=True)
    sock = (socket_path or (ws / "blender_worker.sock")).resolve()
    events_file = ws / "mcp_events.jsonl"
    cfg_file = ws / "project.config.json"
    manifest_file = ws / "audio_manifest.json"
    timeline_file = ws / "timeline.json"
    alignment_file = ws / "alignment.json"

    agent_home = Path(os.environ.get("REELDUCT_AGENT_HOME") or (Path.home() / "Reelduct")).expanduser()
    resolved_tts = (tts_url or os.environ.get("REELDUCT_TTS_URL") or "http://127.0.0.1:8791").rstrip("/")
    resolved_gnm = gnm_cache_dir or Path(os.environ.get("REELDUCT_GNM_CACHE_DIR") or (agent_home / "cache" / "gnm"))
    resolved_avatars = avatars_dir or Path(os.environ.get("REELDUCT_AVATARS_DIR") or (agent_home / "avatars"))
    resolved_scenes = scenes_dir or Path(os.environ.get("REELDUCT_SCENES_DIR") or (agent_home / "scenes"))
    resolved_assets = Path(os.environ.get("REELDUCT_ASSETS_DIR") or (agent_home / "assets"))
    resolved_hdri = Path(os.environ.get("REELDUCT_HDRI_CACHE_DIR") or (agent_home / "cache" / "hdri"))
    resolved_vrm = Path(os.environ.get("REELDUCT_VRM_CACHE_DIR") or (agent_home / "cache" / "vrm"))
    video_api_key = os.environ.get("REELDUCT_VIDEO_API_KEY", "").strip()
    video_api_base = os.environ.get("REELDUCT_VIDEO_API_BASE_URL", "").strip()

    rpc = BlenderRpcClient(sock)
    store = AvatarStore(resolved_avatars, resolved_scenes)
    unified_store = UnifiedAssetStore(
        assets_dir=resolved_assets,
        avatars_dir=resolved_avatars,
        scenes_dir=resolved_scenes,
        hdri_dir=resolved_hdri,
    )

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
        return {
            "width": 1280,
            "height": 720,
            "fps": 24,
            "aspect_ratio": "16:9",
            "voice": "Vivian",
            "language": "Chinese",
            "avatar_id": "vroid_sakura",
            "dh_framing": "half_body",
            "dh_render_engine": "EEVEE",
            "render_samples": 24,
            "enable_subtitles": True,
        }

    mcp = MCPServer("reelduct-digital-human")

    @mcp.tool()
    async def dh_get_workspace_state() -> str:
        """Read project config, approved performance blueprint, audio manifest, timeline, and reusable avatar inventory."""
        _emit_event("preparing", "mcp", "读取数字人工作区状态", "加载表演蓝图、语音对齐进度与可用角色资产库", 0.12)
        sb = json.loads((ws / "storyboard.json").read_text(encoding="utf-8")) if (ws / "storyboard.json").is_file() else {}
        manifest = json.loads(manifest_file.read_text(encoding="utf-8")) if manifest_file.is_file() else {}
        timeline = json.loads(timeline_file.read_text(encoding="utf-8")) if timeline_file.is_file() else {}
        return json.dumps(
            {
                "workspace": str(ws),
                "config": _load_cfg(),
                "storyboard": sb,
                "audio_manifest": manifest,
                "timeline_ready": bool(timeline.get("total_frames")),
                "audit_frames": timeline.get("audit_frames") or [],
                "avatars": [a.model_dump() for a in store.list_avatars()],
                "gnm_cache_dir": str(resolved_gnm),
            },
            ensure_ascii=False,
            indent=2,
        )

    @mcp.tool()
    async def dh_list_avatars() -> str:
        """List all reusable VRoid / PMX / virtual digital human avatar assets stored in `~/Reelduct/avatars/`."""
        return json.dumps([a.model_dump() for a in store.list_avatars()], ensure_ascii=False, indent=2)

    @mcp.tool()
    async def dh_list_dance_motions() -> str:
        """List all reusable 3D dance motion capture assets (`category='motion'`, .bvh/.fbx/.vmd) in the Unified Asset Library."""
        motions = [a for a in unified_store.scan_all_assets() if a.get("category") == "motion"]
        compact = [
            {
                "id": m["id"],
                "name": m["name"],
                "summary": m["summary"],
                "file_format": m["file_format"],
                "bpm": (m.get("meta") or {}).get("bpm", 120.0),
                "duration_sec": (m.get("meta") or {}).get("duration_sec", 0.0),
                "has_bgm": bool((m.get("meta") or {}).get("has_bgm")),
            }
            for m in motions
        ]
        return json.dumps(compact, ensure_ascii=False, indent=2)

    @mcp.tool()
    async def dh_apply_dance_motion_and_physics(
        motion_id: str = "",
        max_duration_sec: float = 0.0,
        enable_physics: bool = True,
        armature_name: str = "",
    ) -> str:
        """Retarget a reusable 3D dance motion (.bvh/.fbx/.vmd) onto the loaded avatar's full 22-bone body, bake hair/skirt physics & idol stage expressions."""
        cfg = _load_cfg()
        fps = int(cfg.get("fps") or 24)
        mid = motion_id.strip() or str(cfg.get("dance_motion_id") or "").strip()
        rec = unified_store.resolve_asset(mid) if mid else None
        if rec is None or rec.get("category") != "motion":
            all_m = [a for a in unified_store.scan_all_assets() if a.get("category") == "motion"]
            if not all_m:
                raise FileNotFoundError("资产库中尚无舞蹈动作 (motion) 资产，请先在资产库上传 .bvh/.fbx/.vmd 或从舞蹈视频提取舞步")
            rec = all_m[0]
        dur_cap = float(max_duration_sec) if float(max_duration_sec) > 1.0 else float(cfg.get("dance_max_duration_sec") or 15.0)
        meta = rec.get("meta") or {}
        bgm_local = str(cfg.get("dance_bgm_local_path") or meta.get("bgm_path") or "").strip()
        beats_sec = list(meta.get("beats_sec") or [])
        if not beats_sec and bgm_local and Path(bgm_local).is_file():
            binfo = await asyncio.to_thread(detect_audio_beats, Path(bgm_local), duration_sec=dur_cap)
            beats_sec = list(binfo.get("beats_sec") or [])

        _emit_event(
            "baking",
            "blender",
            f"全身 22 骨舞蹈重定向与发裙物理烘焙 · {rec['name']}",
            f"motion={rec['id']} (.{rec['file_format']}) · physics={enable_physics} · max={dur_cap:.0f}s",
            0.46,
        )
        res = await rpc.call(
            "dh_apply_dance_motion",
            {
                "motion_path": rec["primary_path"],
                "armature_name": armature_name,
                "fps": fps,
                "max_duration_sec": dur_cap,
                "enable_physics": bool(enable_physics),
                "beats_sec": beats_sec,
            },
            timeout=240.0,
        )
        # Persist audio/dance manifest so `dh_render_and_compose` knows exact total_frames + BGM + audit_frames
        f0, f1 = int(res["frame_start"]), int(res["frame_end"])
        audit = [max(f0, int(round(f0 + (f1 - f0) * p))) for p in (0.05, 0.22, 0.40, 0.58, 0.76, 0.94)]
        manifest = {
            "fps": fps,
            "tracks": [],
            "bgm_path": bgm_local,
            "beats_sec": beats_sec,
            "total_frames": f1,
            "motion_id": rec["id"],
        }
        manifest_file.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        timeline_file.write_text(
            json.dumps(
                {
                    "total_frames": f1,
                    "audit_frames": audit,
                    "audit_labels": ["开场", "律动1", "律动2", "副歌", "高潮", "收尾"],
                    "beats_sec": beats_sec,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        return json.dumps({**res, "motion_id": rec["id"], "motion_name": rec["name"], "bgm_path": bgm_local, "audit_frames": audit}, ensure_ascii=False, indent=2)

    @mcp.tool()
    async def dh_setup_dance_stage(
        stage_template: str = "",
        camera_mode: str = "",
        render_engine: str = "",
        avatar_height: float = 1.60,
    ) -> str:
        """Assemble a true 3D music-reactive dance stage (reflective floor, neon/golden/white lighting, 5.3 Fog Glow) and BPM-synced multi-camera timeline cuts."""
        cfg = _load_cfg()
        width = int(cfg.get("width") or 1280)
        height = int(cfg.get("height") or 720)
        fps = int(cfg.get("fps") or 24)
        samples = int(cfg.get("render_samples") or 24)
        aspect_ratio = str(cfg.get("aspect_ratio") or "16:9")
        tmpl = stage_template.strip() or str(cfg.get("dance_stage_template") or "cyber_neon_stage")
        cam_m = camera_mode.strip() or str(cfg.get("dance_camera_mode") or "beat_auto")
        eng = render_engine.strip().upper() or str(cfg.get("dh_render_engine") or "EEVEE").upper()

        mf = json.loads(manifest_file.read_text(encoding="utf-8")) if manifest_file.is_file() else {}
        beats_sec = list(mf.get("beats_sec") or [])
        bgm_local = str(mf.get("bgm_path") or cfg.get("dance_bgm_local_path") or "").strip()
        if not beats_sec and bgm_local and Path(bgm_local).is_file():
            binfo = await asyncio.to_thread(detect_audio_beats, Path(bgm_local))
            beats_sec = list(binfo.get("beats_sec") or [])

        _emit_event(
            "modeling",
            "blender",
            f"搭建 3D 歌舞舞台与节拍运镜 · {tmpl}",
            f"运镜={cam_m} · 引擎={eng} Metal · {len(beats_sec)} 个节拍锚点",
            0.58,
        )
        res = await rpc.call(
            "dh_setup_dance_stage",
            {
                "stage_template": tmpl,
                "camera_mode": cam_m,
                "hdri_dir": str(resolved_hdri),
                "render_engine": eng,
                "width": width,
                "height": height,
                "fps": fps,
                "samples": samples,
                "aspect_ratio": aspect_ratio,
                "beats_sec": beats_sec,
                "avatar_height": float(avatar_height),
            },
            timeout=90.0,
        )
        return json.dumps(res, ensure_ascii=False, indent=2)

    @mcp.tool()
    async def dh_import_avatar_asset(
        asset_path: str,
        avatar_id: str = "vroid_custom",
        avatar_type: str = "vrm_virtual",
        target_height_m: float = 0.0,
    ) -> str:
        """Import a `.vrm` (VRoid 0.0/1.0), `.glb`/`.gltf`, or `.fbx` digital human model into Blender 5.3 with automatic orientation, grounding, and rig normalization."""
        aid = sanitize_asset_id(avatar_id, default="vroid_custom")
        raw_p = Path(asset_path).expanduser()
        if not raw_p.is_file():
            # Allow referencing pre-cached VRoid samples by bare filename (e.g. `AvatarSample_A.vrm`)
            cand = resolved_vrm / raw_p.name
            if cand.is_file():
                raw_p = cand
        _emit_event(
            "avatar",
            "avatar",
            f"导入 3D 虚拟角色资产 · {aid}",
            f"file={raw_p.name} · 自动归一化朝向、地面高度与 VRM 骨骼/表情绑定",
            0.22,
        )
        res = await rpc.call(
            "dh_import_avatar",
            {
                "asset_path": str(raw_p),
                "avatar_id": aid,
                "avatar_type": avatar_type,
                "target_height_m": float(target_height_m),
            },
            timeout=150.0,
        )
        return json.dumps(res, ensure_ascii=False, indent=2)

    @mcp.tool()
    async def dh_setup_virtual_studio(
        template: str = "tech_studio",
        custom_prompt: str = "",
        backdrop_image_path: str = "",
        avatar_head_z: float = 1.50,
        avatar_x: float = 0.0,
        render_engine: str = "",
        include_desk: bool = False,
        stylized_vrm: bool = True,
    ) -> str:
        """Assemble a broadcast-grade 2.5D Virtual Production Studio (4K AI studio blurred backdrop cyclorama + Poly Haven Studio HDRI + 3-point eye-catchlight softboxes + 52mm f/2.4 DoF cinema camera)."""
        cfg = _load_cfg()
        width = int(cfg.get("width") or 1280)
        height = int(cfg.get("height") or 720)
        fps = int(cfg.get("fps") or 24)
        samples = int(cfg.get("render_samples") or 24)
        eng = render_engine.strip().upper() or str(cfg.get("dh_render_engine") or "EEVEE").upper()

        bg_path: Path | None = Path(backdrop_image_path).expanduser() if backdrop_image_path.strip() else None
        if bg_path and not bg_path.is_file():
            bg_path = None

        # If `custom` template and no local backdrop provided yet, generate a 4K photorealistic empty studio via ConceptImageClient!
        if bg_path is None and template == "custom" and custom_prompt.strip() and video_api_key:
            _emit_event("modeling", "blender", "AI 生成定制 4K 实景虚化摄影棚背景", custom_prompt[:70], 0.34)
            gen_dest = ws / "previews" / "custom_studio_backdrop.png"
            full_prompt = (
                "Photorealistic 16:9 architectural interior photograph of an EMPTY studio background, "
                "strictly NO people, NO presenters, NO text, NO logos, eye-level 50mm cinema lens, "
                f"natural f/2.0 optical shallow depth-of-field bokeh: {custom_prompt.strip()}"
            )
            try:
                client = ConceptImageClient(api_key=video_api_key, base_url=video_api_base or "https://token-plan.cn-beijing.maas.aliyuncs.com/api/v1")
                c_res = await client.generate_image(
                    asset_id="custom_studio_backdrop",
                    prompt=full_prompt,
                    dest_path=gen_dest,
                    aspect_ratio=str(cfg.get("aspect_ratio") or "16:9"),
                )
                if c_res.local_path.is_file():
                    bg_path = c_res.local_path
            except Exception:
                bg_path = None

        if bg_path is None:
            rec = unified_store.resolve_asset(template)
            if rec and rec.get("category") == "studio_backdrop":
                cand_bg = Path(str(rec.get("primary_path") or ""))
                if cand_bg.is_file():
                    bg_path = cand_bg
        if bg_path is None:
            bg_path = store.get_scene_backdrop(template) or store.get_scene_backdrop("tech_studio")

        _emit_event(
            "modeling",
            "blender",
            f"搭建 2.5D 虚拟制片影棚 · {template}",
            f"4K 虚化背景 + Poly Haven HDRI + 三点眼神光 + 52mm f/2.4 景深 ({eng})",
            0.40,
        )
        res = await rpc.call(
            "dh_setup_virtual_studio",
            {
                "template": template if template in ("tech_studio", "warm_office", "minimal_stage") else "tech_studio",
                "backdrop_image_path": str(bg_path) if bg_path else "",
                "hdri_dir": str(resolved_hdri),
                "avatar_head_z": float(avatar_head_z),
                "avatar_x": float(avatar_x),
                "render_engine": eng,
                "width": width,
                "height": height,
                "fps": fps,
                "samples": samples,
                "stylized_vrm": bool(stylized_vrm),
                "include_desk": bool(include_desk),
            },
            timeout=90.0,
        )
        return json.dumps(res, ensure_ascii=False, indent=2)

    @mcp.tool()
    async def dh_gnm_create_base_avatar(
        avatar_id: str = "presenter_001",
        gender: str = "female",
        height_bias: float = 0.0,
        build_bias: float = 0.0,
        seed: int = 42,
    ) -> str:
        """Build an anatomically rigged Google GNM Body v4 human base mesh (37,105 verts, 64-joint LBS rig, 24 Mandarin viseme/expression Shape Keys) in Blender 5.3."""
        aid = sanitize_asset_id(avatar_id)
        av_dir = store.avatar_dir(aid)
        av_dir.mkdir(parents=True, exist_ok=True)
        id_npz = av_dir / "identity.npz"
        _emit_event("avatar", "avatar", f"从 Google GNM Body 构建数字人基底 · {aid}", f"gender={gender} · 37k 顶点 + 64 关节 + 15 口型/8 表情形态键", 0.24)
        res = await rpc.call(
            "dh_build_gnm_avatar",
            {
                "gnm_cache_dir": str(resolved_gnm),
                "avatar_id": aid,
                "identity_npz_path": str(id_npz),
                "gender": gender,
                "height_bias": float(height_bias),
                "build_bias": float(build_bias),
                "seed": int(seed),
            },
            timeout=120.0,
        )
        return json.dumps(res, ensure_ascii=False, indent=2)

    @mcp.tool()
    async def dh_save_reusable_avatar(
        avatar_id: str,
        name: str,
        style_summary: str = "",
        outfit: str = "smart_casual",
        default_voice: str = "Serena",
        gender: str = "female",
        avatar_type: str = "vrm_virtual",
        rig_profile: str = "vrm",
        collection_name: str = "",
    ) -> str:
        """Persist the virtual digital human avatar collection (VRoid VRM / Custom GLB/FBX) into reusable `character.blend`, `character.json`, and `preview.jpg`."""
        aid = sanitize_asset_id(avatar_id)
        av_dir = store.avatar_dir(aid)
        av_dir.mkdir(parents=True, exist_ok=True)
        col = collection_name.strip() or f"Avatar_{aid}"
        blend_dest = av_dir / "character.blend"
        _emit_event("avatar", "avatar", f"保存可复用数字人资产 · {aid}", f"{name} ({avatar_type}) -> character.blend", 0.36)

        save_res = await rpc.call("dh_save_avatar", {"avatar_collection_name": col, "dest_blend_path": str(blend_dest)})
        scene_info = await rpc.call("inspect_scene")
        armatures = scene_info.get("armatures") or []
        arm_name = next((a for a in armatures if aid in a), armatures[0] if armatures else f"VRM_Rig_{aid}")
        objs = scene_info.get("objects") or []
        body_name = next(
            (str(o["name"]) for o in objs if o.get("type") == "MESH" and (aid in str(o.get("name")) or str(o.get("name")).lower() in ("face", "head"))),
            "Face",
        )

        # Render portrait preview thumbnail if a camera exists
        preview_saved = False
        if scene_info.get("cameras"):
            try:
                prev_res = await rpc.call("render_preview", {"frame": 1, "width": 512, "height": 512, "samples": 12, "tag": f"avatar_{aid}"})
                p_src = Path(str(prev_res.get("path") or ""))
                if p_src.is_file():
                    from PIL import Image

                    with Image.open(p_src) as im:
                        im.convert("RGB").save(av_dir / "preview.jpg", format="JPEG", quality=88)
                    preview_saved = True
            except Exception:
                pass

        meta = store.save_avatar_metadata(
            aid,
            name=name,
            gender=gender,
            avatar_type=avatar_type,
            rig_profile=rig_profile,
            style_summary=style_summary,
            default_voice=default_voice,
            outfit=outfit,
            armature_name=arm_name,
            body_mesh_name=body_name,
            gnm_backed=(avatar_type == "gnm_legacy"),
        )
        return json.dumps({**save_res, "metadata": meta, "preview_saved": preview_saved}, ensure_ascii=False, indent=2)

    @mcp.tool()
    async def dh_load_avatar(
        avatar_id: str,
        location_json: str = "[0, 0, 0]",
        rotation_z_deg: float = 0.0,
    ) -> str:
        """Load an existing reusable digital human (`character.blend`) from `~/Reelduct/avatars/<avatar_id>/` into the active Blender scene."""
        aid = sanitize_asset_id(avatar_id)
        av = store.get_avatar(aid)
        if not av:
            raise FileNotFoundError(f"数字人资产 '{aid}' 不存在，请先调用 dh_gnm_create_base_avatar 制作并保存。")
        try:
            loc = json.loads(location_json)
        except Exception:
            loc = [0.0, 0.0, 0.0]
        _emit_event("avatar", "avatar", f"加载可复用数字人资产 · {av['name']}", f"id={aid} · 跳过重建直接复用", 0.28)
        res = await rpc.call(
            "dh_load_avatar",
            {
                "blend_path": av["blend_path"],
                "location": [float(loc[0]), float(loc[1]), float(loc[2])],
                "rotation_z_deg": float(rotation_z_deg),
            },
        )
        return json.dumps({**res, "avatar_metadata": av}, ensure_ascii=False, indent=2)

    @mcp.tool()
    async def dh_exec_python(
        code: str,
        label: str = "step",
        snapshot_name: str = "",
        stage_hint: str = "avatar",
    ) -> str:
        """Execute modular Blender 5.3 Python (`bpy`, `rk`, `dhk` pre-imported) to groom hair, tailor bone-bound clothing, build 3D studios/custom scenes, and light the shot."""
        st = stage_hint if stage_hint in ("avatar", "modeling", "rigging", "animation", "baking", "rendering") else "modeling"
        _emit_event(st, "blender", f"Blender 执行脚本 · {label}", f"{len(code.splitlines())} 行 bpy 代码" + (f" · 快照 {snapshot_name}" if snapshot_name else ""), None)
        res = await rpc.call("exec_python", {"code": code, "label": label, "snapshot_name": snapshot_name})
        return json.dumps(res, ensure_ascii=False, indent=2)

    @mcp.tool()
    async def dh_update_studio_screen(
        title: str,
        bullets_json: str = "[]",
        screen_obj_name: str = "display_01",
        theme: str = "dark_tech",
        location_json: str = "[0.38, 0.52, 1.38]",
        rotation_z_deg: float = -12.0,
        width: float = 0.88,
        height: float = 0.495,
    ) -> str:
        """Render a crisp 1920x1080 16:9 Chinese slide graphic and mount/update it on the 3D studio LED screen (`display_01`)."""
        try:
            bullets = json.loads(bullets_json) if bullets_json.strip() else []
            if not isinstance(bullets, list):
                bullets = [str(bullets)]
        except Exception:
            bullets = [bullets_json]
        try:
            loc = json.loads(location_json)
        except Exception:
            loc = [0.38, 0.52, 1.38]
        img_p = ws / "previews" / f"{re.sub(r'[^a-zA-Z0-9_-]', '_', screen_obj_name)}_slide.png"
        await asyncio.to_thread(_render_led_screen_png, img_p, title=title, bullets=[str(x) for x in bullets], theme=theme)
        _emit_event("modeling", "blender", f"更新演播室大屏 · {screen_obj_name}", title[:60], 0.45)
        res = await rpc.call(
            "dh_update_screen",
            {
                "name": screen_obj_name,
                "image_path": str(img_p),
                "location": [float(loc[0]), float(loc[1]), float(loc[2])],
                "rotation_z_deg": float(rotation_z_deg),
                "width": float(width),
                "height": float(height),
            },
        )
        return json.dumps(res, ensure_ascii=False, indent=2)

    @mcp.tool()
    async def dh_synthesize_and_align_performance(
        voice: str = "",
        language: str = "",
    ) -> str:
        """Synthesize all performance speech lines via local Qwen3-TTS Base-bf16, run mlx-whisper + pypinyin Mandarin forced alignment, and compile unified `timeline.json`."""
        cfg = _load_cfg()
        fps = int(cfg.get("fps") or 24)
        spk = voice.strip() or str(cfg.get("voice") or "Vivian")
        lang = language.strip() or str(cfg.get("language") or "Chinese")
        framing = str(cfg.get("dh_framing") or "half_body")
        sb = json.loads((ws / "storyboard.json").read_text(encoding="utf-8")) if (ws / "storyboard.json").is_file() else {}
        perf_list = sb.get("performance") if isinstance(sb.get("performance"), list) and sb["performance"] else (sb.get("scenes") or [])
        if not perf_list:
            raise RuntimeError("storyboard.json 中缺少 performance/scenes 台词条目")

        audio_dir = ws / "audio"
        audio_dir.mkdir(parents=True, exist_ok=True)
        proj_seed = abs(hash(ws.name)) % 100000 + 200
        tracks: list[dict[str, Any]] = []
        alignments: list[dict[str, Any]] = []
        cursor_sec = 0.0

        _emit_event("tts", "tts", f"批量合成数字人口播语音 ({len(perf_list)} 段)", f"音色={spk} ({lang}) · Qwen3-TTS Base-bf16", 0.48)

        async with httpx.AsyncClient(timeout=180.0, trust_env=False) as client:
            for idx, item in enumerate(perf_list, start=1):
                if not isinstance(item, dict):
                    continue
                seg_id = re.sub(r"[^a-zA-Z0-9_-]", "_", str(item.get("id") or f"perf_{idx:02d}"))
                text = str(item.get("text") or item.get("narration") or "").strip()
                if not text:
                    continue
                wav_path = audio_dir / f"{seg_id}.wav"
                resp = await client.post(
                    f"{resolved_tts}/v1/synthesize",
                    json={
                        "text": text,
                        "speaker": spk,
                        "language": lang,
                        "instruct": str(cfg.get("voice_instruct") or ""),
                        "seed": proj_seed,
                        "output_path": str(wav_path),
                    },
                )
                resp.raise_for_status()
                ctype = (resp.headers.get("content-type") or "").lower()
                if "json" in ctype or resp.content[:1] == b"{":
                    data = resp.json()
                    src_w = Path(str(data.get("wav_path") or "")).expanduser()
                    if src_w.is_file() and src_w.resolve() != wav_path.resolve():
                        shutil.copy2(src_w, wav_path)
                    elif data.get("wav_base64"):
                        wav_path.write_bytes(base64.b64decode(str(data["wav_base64"])))
                else:
                    wav_path.write_bytes(resp.content)
                if not wav_path.is_file() or wav_path.read_bytes()[:4] != b"RIFF":
                    raise RuntimeError(f"Qwen3-TTS 未返回有效 RIFF WAV: {wav_path}")

                _emit_event("aligning", "align", f"中文音素与关键词强对齐 · {seg_id}", f"{text[:48]}", 0.52 + 0.06 * (idx / max(1, len(perf_list))))
                aln = await asyncio.to_thread(
                    align_mandarin_speech,
                    wav_path,
                    text,
                    fps=fps,
                    start_offset_sec=cursor_sec,
                )
                dur = float(aln.get("duration_sec") or 1.0)
                pause_after = float(item.get("pauseAfterSec") or 0.35)
                tracks.append(
                    {
                        "scene_id": seg_id,
                        "text": text,
                        "speaker": spk,
                        "wav_path": str(wav_path),
                        "start_sec": round(cursor_sec, 3),
                        "duration_sec": round(dur, 3),
                        "pause_after_sec": round(pause_after, 3),
                    }
                )
                alignments.append(aln)
                cursor_sec += dur + pause_after

        timeline = compile_unified_timeline(perf_list[: len(tracks)], tracks, alignments, fps=fps, framing=framing)
        manifest = {"fps": fps, "tracks": tracks, "total_frames": timeline["total_frames"]}
        manifest_file.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        alignment_file.write_text(json.dumps(alignments, ensure_ascii=False, indent=2), encoding="utf-8")
        timeline_file.write_text(json.dumps(timeline, ensure_ascii=False, indent=2), encoding="utf-8")

        return json.dumps(
            {
                "segments_synthesized": len(tracks),
                "total_duration_sec": timeline["total_duration_sec"],
                "total_frames": timeline["total_frames"],
                "gestures_anchored": [
                    {"type": g["type"], "anchor": g["anchor"], "anchor_sec": g["anchor_sec"], "peak_frame": g["peak_frame"]}
                    for g in timeline["gestures"]
                ],
                "audit_frames": timeline["audit_frames"],
                "aligned_by": [a.get("aligned_by") for a in alignments],
            },
            ensure_ascii=False,
            indent=2,
        )

    @mcp.tool()
    async def dh_bake_performance_timeline(
        armature_name: str = "",
        body_mesh_name: str = "",
    ) -> str:
        """Bake `timeline.json` (15 Mandarin visemes, mouth-safe expressions, blinks, gaze, breathing, 20+ anchored gestures, and 5 camera moves) onto the GNM avatar in Blender 5.3."""
        if not timeline_file.is_file():
            raise FileNotFoundError("请先调用 dh_synthesize_and_align_performance 生成统一时间轴 timeline.json")
        _emit_event("baking", "blender", "烘焙四层数字人表演时间轴", "口型形态键 + 表情眨眼视线 + 呼吸/关键词手势 + 运镜", 0.64)
        res = await rpc.call(
            "dh_bake_timeline",
            {
                "armature_name": armature_name,
                "body_mesh_name": body_mesh_name,
                "timeline_json_path": str(timeline_file),
            },
            timeout=180.0,
        )
        return json.dumps(res, ensure_ascii=False, indent=2)

    @mcp.tool()
    async def dh_check_framing_and_occlusion(
        armature_name: str = "",
        camera_name: str = "",
        frame: int = 1,
    ) -> str:
        """Check whether the digital human's head and upper body are cleanly framed and unobstructed by foreground props."""
        res = await rpc.call(
            "dh_check_framing",
            {"armature_name": armature_name, "camera_name": camera_name, "frame": int(frame)},
        )
        return json.dumps(res, ensure_ascii=False, indent=2)

    @mcp.tool()
    async def dh_render_preview(
        frame: int = 1,
        camera_name: str = "",
        width: int = 768,
        height: int = 432,
        samples: int = 16,
        tag: str = "preview",
    ) -> list[TextContent | ImageContent]:
        """Render a single fast EEVEE/Cycles Metal preview frame and return it visually for character/scene inspection."""
        _emit_event("avatar", "blender", f"渲染数字人视觉自检图 · Frame {frame}", f"{width}x{height} · {tag}", None)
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
        return [
            TextContent(type="text", text=json.dumps(res, ensure_ascii=False)),
            _image_to_mcp_content(Path(res["path"]), max_dim=960),
        ]

    @mcp.tool()
    async def dh_render_lipsync_contact_sheet(
        frames_csv: str = "",
        tile_width: int = 448,
        tile_height: int = 252,
        samples: int = 12,
    ) -> list[TextContent | ImageContent]:
        """Render a 6-panel lip-sync & gesture audit contact sheet (Opening, Viseme_PP bilabial, Viseme_aa open, Viseme_ou rounded, Gesture Peak, Closing) for visual QA."""
        tl = json.loads(timeline_file.read_text(encoding="utf-8")) if timeline_file.is_file() else {}
        frames = (
            [int(x.strip()) for x in frames_csv.split(",") if x.strip().isdigit()]
            if frames_csv.strip()
            else [int(f) for f in (tl.get("audit_frames") or [])]
        )
        labels = list(tl.get("audit_labels") or [])
        _emit_event("baking", "blender", "渲染 6 宫格口型/闭唇/手势验收图", f"frames={frames or 'auto-6'}", 0.72)
        res = await rpc.call(
            "render_contact_sheet",
            {"frames": frames, "tile_width": int(tile_width), "tile_height": int(tile_height), "samples": int(samples)},
        )
        out_path = Path(res["path"]).with_suffix(".jpg")
        if res.get("tiles"):
            _stitch_labeled_contact_sheet(res["tiles"], labels, out_path, int(res["tile_width"]), int(res["tile_height"]))
        else:
            out_path = Path(res["path"])
        return [
            TextContent(type="text", text=json.dumps({"path": str(out_path), "frames": res.get("frames"), "labels": labels}, ensure_ascii=False)),
            _image_to_mcp_content(out_path, max_dim=1200),
        ]

    @mcp.tool()
    async def dh_render_and_compose(
        frame_start: int = 1,
        frame_end: int = 0,
        burn_subtitles: bool = True,
    ) -> str:
        """Render the full Blender 5.3 PNG sequence (EEVEE/Cycles Metal), compose with Qwen3-TTS audio & ASS subtitles via FFmpeg, and run QC."""
        cfg = _load_cfg()
        manifest = json.loads(manifest_file.read_text(encoding="utf-8")) if manifest_file.is_file() else {"tracks": []}
        fps = int(cfg.get("fps") or 24)
        width = int(cfg.get("width") or 1280)
        height = int(cfg.get("height") or 720)
        aspect_ratio = str(cfg.get("aspect_ratio") or "16:9")
        samples = int(cfg.get("render_samples") or 24)
        resolved_end = int(frame_end) if int(frame_end) > 0 else int(manifest.get("total_frames") or fps * 5)
        progress_file = ws / "render_progress.json"
        progress_file.unlink(missing_ok=True)

        _emit_event("rendering", "render", f"启动数字人动画渲染 ({frame_start}–{resolved_end} 帧)", f"{width}x{height} @ {fps}fps · {cfg.get('dh_render_engine', 'EEVEE')} Metal", 0.76)

        stop_mon = asyncio.Event()

        async def _monitor() -> None:
            last_cur = 0
            while not stop_mon.is_set():
                await asyncio.sleep(1.5)
                if progress_file.is_file():
                    try:
                        p = json.loads(progress_file.read_text(encoding="utf-8"))
                        cur = int(p.get("rendered") or 0)
                        tot = max(1, int(p.get("total") or 1))
                        if cur > last_cur:
                            last_cur = cur
                            frac = 0.76 + 0.17 * (cur / float(tot))
                            _emit_event("rendering", "render", f"数字人渲染进度 {cur}/{tot} 帧 ({int(round(cur * 100 / tot))}%)", f"已用 {p.get('elapsed_sec', 0)}s · 预计剩余 {p.get('eta_sec', 0)}s", round(frac, 3))
                    except Exception:
                        pass

        mon_task = asyncio.create_task(_monitor())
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
                timeout=3600.0,
            )
        finally:
            stop_mon.set()
            await asyncio.gather(mon_task, return_exceptions=True)

        _emit_event("rendering", "render", "FFmpeg 音画封装", "合成 PNG 帧序列 + 音乐/语音响度归一", 0.94)
        out_video = ws / "out" / "final.mp4"
        out_poster = ws / "out" / "poster.jpg"
        bgm_raw = str(manifest.get("bgm_path") or cfg.get("dance_bgm_local_path") or "").strip()
        bgm_p = Path(bgm_raw) if (bgm_raw and Path(bgm_raw).is_file()) else None
        is_dance_mode = str(cfg.get("dh_mode") or "speech") == "dance"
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
            burn_subtitles=bool(burn_subtitles and cfg.get("enable_subtitles", True) and not is_dance_mode),
            bgm_path=bgm_p,
        )
        (ws / "out" / "qc.json").write_text(qc.model_dump_json(indent=2), encoding="utf-8")
        _emit_event(
            "qc",
            "qc",
            "数字人成片质量门禁通过" if qc.passed else "数字人成片质量门禁告警",
            f"{qc.width}x{qc.height} · {qc.duration_sec:.1f}s · {qc.video_codec}/{qc.audio_codec}" + (f" · issues={qc.issues}" if qc.issues else ""),
            0.96,
        )
        return json.dumps({"video_path": str(out_video), "poster_path": str(out_poster), "render": render_res, "qc": qc.model_dump()}, ensure_ascii=False, indent=2)

    return mcp


def run_digital_human_mcp_stdio(*, workspace: Path, socket_path: Path | None = None) -> int:
    server = create_digital_human_mcp_server(workspace=workspace, socket_path=socket_path)
    server.run(transport="stdio")
    return 0
