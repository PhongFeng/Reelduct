"""Standard `stdio` MCP Server (`reelduct video-edit-mcp`) exposing Reelduct's local video editing,
enhancement, transcription, Qwen3-TTS dubbing, Before/After visual QA, and pluggable Ghost-Downloader-3 tools.
"""
from __future__ import annotations

import asyncio
import base64
import io
import json
import os
import time
from pathlib import Path
from typing import Any

try:
    from mcp.server.mcpserver import MCPServer
except ImportError:  # pragma: no cover - compatibility with mcp 1.x
    from mcp.server.fastmcp import FastMCP as MCPServer  # type: ignore[assignment]
from mcp.types import ImageContent, TextContent

from reelduct.agent.engines.video_editing import editor_ops
from reelduct.agent.engines.video_editing.analyzer import (
    extract_contact_sheet,
    probe_video_full,
    transcribe_audio_mlx,
)
from reelduct.agent.engines.video_editing.downloaders import DownloaderRegistry


def _image_to_mcp_content(image_path: Path, max_dim: int = 960) -> ImageContent:
    """Encode preview/comparison image into compact JPEG ImageContent for multimodal director inspection."""
    from PIL import Image

    with Image.open(image_path) as im:
        rgb = im.convert("RGB")
        if max(rgb.size) > max_dim:
            rgb.thumbnail((max_dim, max_dim))
        buf = io.BytesIO()
        rgb.save(buf, format="JPEG", quality=86, optimize=True)
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return ImageContent(type="image", data=b64, mimeType="image/jpeg")


def create_video_edit_mcp_server(
    *,
    workspace: Path,
    tts_url: str = "",
    ghd_bin: str = "",
    agent_home: Path | None = None,
) -> MCPServer:
    """Build and return the configured MCPServer instance for a Video Editing workspace."""
    ws = workspace.resolve()
    ws.mkdir(parents=True, exist_ok=True)
    work_dir = ws / "work"
    work_dir.mkdir(parents=True, exist_ok=True)
    previews_dir = ws / "previews"
    previews_dir.mkdir(parents=True, exist_ok=True)
    extra_media_dir = ws / "source" / "extra"
    extra_media_dir.mkdir(parents=True, exist_ok=True)

    events_file = ws / "mcp_events.jsonl"
    state_file = ws / "edit_state.json"
    ops_log_file = ws / "edit_ops_log.json"
    cfg_file = ws / "project.config.json"

    resolved_tts = (tts_url or os.environ.get("REELDUCT_TTS_URL") or "http://127.0.0.1:8791").rstrip("/")
    resolved_home = agent_home or Path(os.environ.get("REELDUCT_AGENT_HOME") or (Path.home() / "Reelduct")).expanduser()
    resolved_ghd = ghd_bin or os.environ.get("REELDUCT_GHD_BIN") or str(resolved_home / "bin" / "ghd")
    registry = DownloaderRegistry(ghd_bin=resolved_ghd, agent_home=resolved_home)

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
        return {"aspect_ratio": "16:9", "voice": "Vivian", "language": "Chinese"}

    def _load_state() -> dict[str, Any]:
        if state_file.is_file():
            try:
                return json.loads(state_file.read_text(encoding="utf-8"))
            except Exception:
                pass
        source_video = ""
        src_dir = ws / "source"
        if src_dir.is_dir():
            cands = sorted(
                [p for p in src_dir.iterdir() if p.is_file() and p.suffix.lower() in (".mp4", ".mov", ".mkv", ".webm", ".m4v")],
                key=lambda p: p.stat().st_size,
                reverse=True,
            )
            if cands:
                source_video = str(cands[0])
        return {"source_video": source_video, "current_video": source_video, "step_index": 0, "ops": []}

    def _save_state(st: dict[str, Any]) -> None:
        state_file.write_text(json.dumps(st, ensure_ascii=False, indent=2), encoding="utf-8")
        ops_log_file.write_text(json.dumps(st.get("ops") or [], ensure_ascii=False, indent=2), encoding="utf-8")

    def _resolve_input_video(input_path: str) -> Path:
        st = _load_state()
        raw = (input_path or "").strip() or str(st.get("current_video") or st.get("source_video") or "")
        if not raw:
            raise FileNotFoundError("工作区中尚未找到可用源视频")
        p = Path(raw)
        if not p.is_absolute():
            p = (ws / raw).resolve()
        if not p.is_file():
            raise FileNotFoundError(f"输入视频文件不存在: {p}")
        return p

    def _next_step_path(op_name: str) -> tuple[int, Path]:
        st = _load_state()
        idx = int(st.get("step_index") or 0) + 1
        return idx, work_dir / f"step_{idx:02d}_{op_name}.mp4"

    def _record_op(op_name: str, out_path: Path, params: dict[str, Any], result: dict[str, Any]) -> None:
        st = _load_state()
        idx = int(st.get("step_index") or 0) + 1
        st["step_index"] = idx
        st["current_video"] = str(out_path)
        ops = list(st.get("ops") or [])
        ops.append({"step": idx, "op": op_name, "output": str(out_path), "params": params, "result": result})
        st["ops"] = ops
        _save_state(st)

    def _load_download_headers() -> dict[str, str]:
        raw = os.environ.get("REELDUCT_DOWNLOADER_HEADERS_JSON", "").strip()
        if not raw:
            return {}
        try:
            obj = json.loads(raw)
            return {str(k): str(v) for k, v in obj.items() if str(k).strip() and str(v).strip()} if isinstance(obj, dict) else {}
        except Exception:
            return {}

    mcp = MCPServer("reelduct-video-edit")

    @mcp.tool()
    async def get_edit_workspace_state() -> str:
        """Read project config, approved editing blueprint, source analysis, transcript, and current edit chain state."""
        _emit_event("analyzing", "mcp", "读取剪辑工作区状态", "加载已审批剪辑蓝图、原片体检报告与当前素材指针", 0.14)
        sb = json.loads((ws / "storyboard.json").read_text(encoding="utf-8")) if (ws / "storyboard.json").is_file() else {}
        analysis = (
            json.loads((ws / "source_analysis.json").read_text(encoding="utf-8"))
            if (ws / "source_analysis.json").is_file()
            else {}
        )
        transcript = (
            json.loads((ws / "transcript.json").read_text(encoding="utf-8"))
            if (ws / "transcript.json").is_file()
            else {}
        )
        return json.dumps(
            {
                "workspace": str(ws),
                "config": _load_cfg(),
                "state": _load_state(),
                "storyboard": sb,
                "source_analysis": analysis,
                "transcript": transcript,
            },
            ensure_ascii=False,
            indent=2,
        )

    @mcp.tool()
    async def download_media_from_url(
        url: str,
        plugin_id: str = "auto",
        filename_hint: str = "",
    ) -> str:
        """Download additional video/B-roll media from an HTTP/HTTPS URL using Reelduct's pluggable Ghost-Downloader-3 registry."""
        _emit_event("downloading", "download", "MCP 调用下载插件获取辅助素材", f"plugin={plugin_id} · {url[:80]}", None)
        res = await registry.download(
            url,
            extra_media_dir,
            plugin_id=plugin_id,
            env=dict(os.environ),
            headers=_load_download_headers(),
            filename_hint=filename_hint,
        )
        info = await asyncio.to_thread(probe_video_full, res.local_path, dict(os.environ))
        return json.dumps(
            {
                "local_path": str(res.local_path),
                "plugin_id": res.plugin_id,
                "filename": res.filename,
                "file_size_bytes": res.file_size_bytes,
                "probe": info,
            },
            ensure_ascii=False,
            indent=2,
        )

    @mcp.tool()
    async def extract_storyboard_sheet(
        video_path: str = "",
        start_sec: float = 0.0,
        end_sec: float = 0.0,
        count: int = 9,
    ) -> list[TextContent | ImageContent]:
        """Extract a timestamped keyframe contact sheet JPEG from any video clip and return it visually for inspection."""
        src = _resolve_input_video(video_path)
        tag = f"sheet_{int(time.time() * 1000) % 100000}"
        out_img = previews_dir / f"{tag}.jpg"
        _emit_event("analyzing", "mcp", "抽取时间戳关键帧拼图", f"{src.name} · {count} 帧", None)
        res = await asyncio.to_thread(
            extract_contact_sheet,
            src,
            out_img,
            start_sec=float(start_sec),
            end_sec=float(end_sec) if float(end_sec) > 0 else None,
            count=int(count),
            cols=3 if int(count) <= 9 else 4,
            env=dict(os.environ),
        )
        return [
            TextContent(type="text", text=json.dumps(res, ensure_ascii=False)),
            _image_to_mcp_content(out_img, max_dim=960),
        ]

    @mcp.tool()
    async def transcribe_source_audio(video_path: str = "", language: str = "") -> str:
        """Transcribe video speech locally on Apple Silicon via mlx-whisper to get timestamped subtitle segments."""
        src = _resolve_input_video(video_path)
        _emit_event("analyzing", "mcp", "本地 mlx-whisper 语音识别", f"正在转写 {src.name}...", None)
        res = await asyncio.to_thread(
            transcribe_audio_mlx,
            src,
            ws,
            language=language or None,
            env=dict(os.environ),
        )
        return json.dumps(res, ensure_ascii=False, indent=2)

    @mcp.tool()
    async def cut_and_splice_video(
        segments_json: str,
        input_path: str = "",
        transition_sec: float = 0.0,
    ) -> str:
        """Trim, speed-ramp, and splice video segments. `segments_json`: JSON list of `{start_sec, end_sec, speed}`."""
        src = _resolve_input_video(input_path)
        segments = json.loads(segments_json) if isinstance(segments_json, str) else segments_json
        if not isinstance(segments, list):
            raise ValueError("segments_json 必须是 JSON 数组")
        _, out_p = _next_step_path("cut")
        _emit_event("editing", "edit", f"精准精剪与拼接 ({len(segments)} 段)", f"转场={transition_sec}s · 输入={src.name}", 0.42)
        res = await asyncio.to_thread(
            editor_ops.cut_and_splice_video,
            src,
            out_p,
            segments,
            transition_sec=float(transition_sec),
            env=dict(os.environ),
        )
        _record_op("cut_and_splice_video", out_p, {"segments": segments, "transition_sec": transition_sec}, res)
        return json.dumps(res, ensure_ascii=False, indent=2)

    @mcp.tool()
    async def reframe_video_ratio(
        aspect_ratio: str = "16:9",
        mode: str = "blur_bg",
        anchor_x: float = 0.5,
        anchor_y: float = 0.5,
        input_path: str = "",
    ) -> str:
        """Reframe video to target aspect ratio ('16:9' | '9:16' | '3:4') using mode 'blur_bg' | 'smart_crop' | 'letterbox'."""
        src = _resolve_input_video(input_path)
        _, out_p = _next_step_path("reframe")
        _emit_event("editing", "edit", f"重构画幅比例 · {aspect_ratio}", f"模式={mode} · 输入={src.name}", 0.52)
        res = await asyncio.to_thread(
            editor_ops.reframe_video_ratio,
            src,
            out_p,
            aspect_ratio=aspect_ratio,
            mode=mode,
            anchor_x=float(anchor_x),
            anchor_y=float(anchor_y),
            env=dict(os.environ),
        )
        _record_op("reframe_video_ratio", out_p, {"aspect_ratio": aspect_ratio, "mode": mode}, res)
        return json.dumps(res, ensure_ascii=False, indent=2)

    @mcp.tool()
    async def enhance_video_visuals(
        color_preset: str = "natural_clean",
        denoise: bool = False,
        stabilize: bool = False,
        sharpen: float = 0.35,
        contrast: float = 1.0,
        saturation: float = 1.0,
        brightness: float = 0.0,
        upscale_width: int = 0,
        upscale_height: int = 0,
        input_path: str = "",
    ) -> str:
        """Apply cinematic color grading, denoising, stabilization, sharpening, and optional upscale."""
        src = _resolve_input_video(input_path)
        _, out_p = _next_step_path("enhance")
        _emit_event(
            "editing",
            "edit",
            f"画质与调色增强 · {color_preset}",
            f"降噪={denoise} · 防抖={stabilize} · 锐化={sharpen}",
            0.62,
        )
        res = await asyncio.to_thread(
            editor_ops.enhance_video_visuals,
            src,
            out_p,
            color_preset=color_preset,
            denoise=bool(denoise),
            stabilize=bool(stabilize),
            sharpen=float(sharpen),
            contrast=float(contrast),
            saturation=float(saturation),
            brightness=float(brightness),
            upscale_width=int(upscale_width),
            upscale_height=int(upscale_height),
            env=dict(os.environ),
        )
        _record_op(
            "enhance_video_visuals",
            out_p,
            {"color_preset": color_preset, "denoise": denoise, "stabilize": stabilize, "sharpen": sharpen},
            res,
        )
        return json.dumps(res, ensure_ascii=False, indent=2)

    @mcp.tool()
    async def mask_or_blur_watermark(regions_json: str, input_path: str = "") -> str:
        """Remove or blur logos/watermarks. `regions_json`: JSON list of `{x, y, w, h, mode}` (pixels or 0..1 normalized)."""
        src = _resolve_input_video(input_path)
        regions = json.loads(regions_json) if isinstance(regions_json, str) else regions_json
        if not isinstance(regions, list):
            raise ValueError("regions_json 必须是 JSON 数组")
        _, out_p = _next_step_path("mask")
        _emit_event("editing", "edit", f"水印与杂物遮罩处理 ({len(regions)} 区域)", f"输入={src.name}", 0.68)
        res = await asyncio.to_thread(
            editor_ops.mask_or_blur_watermark,
            src,
            out_p,
            regions,
            env=dict(os.environ),
        )
        _record_op("mask_or_blur_watermark", out_p, {"regions": regions}, res)
        return json.dumps(res, ensure_ascii=False, indent=2)

    @mcp.tool()
    async def enhance_or_dub_audio(
        mode: str = "enhance_original",
        voice_lines_json: str = "[]",
        speaker: str = "",
        language: str = "",
        duck_original_db: float = -14.0,
        input_path: str = "",
    ) -> str:
        """Enhance original audio (-16 LUFS) OR synthesize local Qwen3-TTS dubbing/voiceover (`mode`: 'enhance_original'|'keep_original'|'dub_replace'|'voiceover_duck')."""
        src = _resolve_input_video(input_path)
        cfg = _load_cfg()
        spk = speaker.strip() or str(cfg.get("voice") or "Vivian")
        lang = language.strip() or str(cfg.get("language") or "Chinese")
        voice_lines = json.loads(voice_lines_json) if isinstance(voice_lines_json, str) and voice_lines_json.strip() else []
        _, out_p = _next_step_path("audio")
        _emit_event("tts" if mode in ("dub_replace", "voiceover_duck") else "editing", "tts" if mode in ("dub_replace", "voiceover_duck") else "edit", f"音轨处理 · {mode}", f"音色={spk} · 配音句数={len(voice_lines)}", 0.74)
        proj_seed = abs(hash(ws.name)) % 100000 + 100
        res = await editor_ops.enhance_or_dub_audio(
            src,
            out_p,
            mode=mode,
            voice_lines=voice_lines if isinstance(voice_lines, list) else [],
            speaker=spk,
            language=lang,
            voice_instruct=str(cfg.get("voice_instruct") or ""),
            tts_url=resolved_tts,
            duck_original_db=float(duck_original_db),
            work_dir=work_dir,
            project_seed=proj_seed,
            env=dict(os.environ),
        )
        _record_op("enhance_or_dub_audio", out_p, {"mode": mode, "speaker": spk, "lines": len(voice_lines)}, res)
        return json.dumps(res, ensure_ascii=False, indent=2)

    @mcp.tool()
    async def burn_subtitles(
        subtitles_json: str,
        style: str = "clean_zh",
        input_path: str = "",
    ) -> str:
        """Burn styled ASS subtitles (`style`: 'clean_zh' | 'viral_bold' | 'bilingual' | 'none'). `subtitles_json`: list of `{start_sec, end_sec, text, translation?}`."""
        src = _resolve_input_video(input_path)
        subs = json.loads(subtitles_json) if isinstance(subtitles_json, str) else subtitles_json
        if not isinstance(subs, list):
            raise ValueError("subtitles_json 必须是 JSON 数组")
        _, out_p = _next_step_path("sub")
        _emit_event("editing", "edit", f"烧录定制字幕 · {style}", f"共 {len(subs)} 条字幕", 0.80)
        res = await asyncio.to_thread(
            editor_ops.burn_subtitles,
            src,
            out_p,
            subs,
            style=style,
            env=dict(os.environ),
        )
        _record_op("burn_subtitles", out_p, {"style": style, "count": len(subs)}, res)
        return json.dumps(res, ensure_ascii=False, indent=2)

    @mcp.tool()
    async def compare_before_after(
        edited_path: str = "",
        timestamps_csv: str = "",
    ) -> list[TextContent | ImageContent]:
        """Generate a side-by-side BEFORE vs AFTER visual QA comparison JPEG and return it for multimodal inspection."""
        st = _load_state()
        orig = Path(str(st.get("source_video") or ""))
        edited = _resolve_input_video(edited_path)
        if not orig.is_file():
            orig = edited
        ts_list = [float(x.strip()) for x in timestamps_csv.split(",") if x.strip()] if timestamps_csv.strip() else None
        out_img = previews_dir / f"before_after_{int(time.time()) % 10000}.jpg"
        _emit_event("qc", "qc", "生成增强前后 Before / After 视觉对比图", f"{orig.name} vs {edited.name}", 0.88)
        res = await asyncio.to_thread(
            editor_ops.build_before_after_comparison,
            orig,
            edited,
            out_img,
            timestamps=ts_list,
            env=dict(os.environ),
        )
        return [
            TextContent(type="text", text=json.dumps(res, ensure_ascii=False)),
            _image_to_mcp_content(out_img, max_dim=1100),
        ]

    @mcp.tool()
    async def finalize_and_qc(input_path: str = "") -> str:
        """Finalize `out/final.mp4` (H.264 yuv420p + AAC + faststart), extract `out/poster.jpg`, and run deterministic QC."""
        src = _resolve_input_video(input_path)
        cfg = _load_cfg()
        aspect = str(cfg.get("aspect_ratio") or "16:9")
        out_video = ws / "out" / "final.mp4"
        out_poster = ws / "out" / "poster.jpg"
        out_qc = ws / "out" / "qc.json"
        _emit_event("rendering", "render", "封装高清成片并执行质量门禁", f"输入={src.name} · 输出=out/final.mp4", 0.93)
        qc = await asyncio.to_thread(
            editor_ops.finalize_and_qc,
            src,
            out_video,
            out_poster,
            expected_aspect_ratio=aspect,  # type: ignore[arg-type]
            env=dict(os.environ),
        )
        out_qc.write_text(qc.model_dump_json(indent=2), encoding="utf-8")
        _emit_event(
            "qc",
            "qc",
            "视频增强成片质量门禁通过" if qc.passed else "视频增强成片质量门禁告警",
            f"{qc.width}x{qc.height} · {qc.duration_sec:.1f}s · {qc.video_codec}/{qc.audio_codec}" + (f" · issues={qc.issues}" if qc.issues else ""),
            0.96,
        )
        return json.dumps(
            {
                "video_path": str(out_video),
                "poster_path": str(out_poster),
                "qc": qc.model_dump(),
            },
            ensure_ascii=False,
            indent=2,
        )

    return mcp


def run_video_edit_mcp_stdio(*, workspace: Path) -> int:
    server = create_video_edit_mcp_server(workspace=workspace)
    server.run(transport="stdio")
    return 0
