"""Video Editing & Enhancement Engine (paradigm_code = 'video_editing').

Two-stage Director-in-the-loop architecture:
  Stage 1 (`script`):
    Acquire source video (pluggable Ghost-Downloader-3 / yt-dlp / HTTP / custom plugin OR local uploaded file)
    -> Run ffprobe + silence/loudness/scene-cut analysis + keyframe contact sheet + local mlx-whisper transcription
    -> Invoke multimodal Director CLI (`gpt-6.3-astra` with `-i overview_sheet.jpg`) to author editable `storyboard.json`
  Stage 2 (`render`):
    Mount `reelduct_video_edit` stdio MCP server -> Director CLI executes deterministic FFmpeg / Qwen3-TTS / ASS tools
    -> Visual Before/After inspection (`compare_before_after`) -> `finalize_and_qc` (with deterministic safety fallback)
    -> Package source bundle (`storyboard.json`, `source_analysis.json`, `transcript.json`, `edit_ops_log.json`).
"""
from __future__ import annotations

import asyncio
import json
import shutil
import sys
from pathlib import Path
from typing import Any

from reelduct.agent.config import AgentConfig
from reelduct.agent.engines.base import EmitFn, EngineResult, VideoEngine
from reelduct.agent.engines.blender_orchestration.cli_adapters import McpServerSpec, run_orchestrator_cli
from reelduct.agent.engines.programmatic.qc import inspect_video_qc
from reelduct.agent.engines.video_editing import editor_ops
from reelduct.agent.engines.video_editing.analyzer import (
    extract_contact_sheet,
    probe_video_full,
    transcribe_audio_mlx,
)
from reelduct.agent.engines.video_editing.downloaders import (
    DownloaderRegistry,
    DownloadResult,
    pull_uploaded_video,
)
from reelduct.agent.engines.video_editing.prompts import (
    build_video_edit_blueprint_prompt,
    build_video_edit_execution_prompt,
)
from reelduct.agent.evolution import EvolutionMemory
from reelduct.core.models import GenerationOptions
from reelduct.core.protocol import RunDispatchMessage


def _extract_json_block(text: str) -> dict[str, Any] | None:
    s = (text or "").strip()
    if not s:
        return None
    if "```json" in s:
        try:
            obj = json.loads(s.split("```json", 1)[1].split("```", 1)[0].strip())
            if isinstance(obj, dict):
                return obj
        except Exception:
            pass
    first = s.find("{")
    last = s.rfind("}")
    if first != -1 and last > first:
        try:
            obj = json.loads(s[first : last + 1])
            if isinstance(obj, dict):
                return obj
        except Exception:
            pass
    return None


def _build_edit_source_bundle(workspace: Path, dest_path: Path, max_bytes: int = 350_000) -> Path:
    bundle: dict[str, str] = {}
    total = 0
    for name in (
        "storyboard.json",
        "project.config.json",
        "source_analysis.json",
        "transcript.json",
        "edit_ops_log.json",
    ):
        p = workspace / name
        if not p.is_file():
            continue
        try:
            content = p.read_text(encoding="utf-8", errors="replace")
        except Exception:
            continue
        if total + len(content) > max_bytes:
            content = content[: max(0, max_bytes - total)] + "\n// ... truncated ..."
        bundle[name] = content
        total += len(content)
        if total >= max_bytes:
            break
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    dest_path.write_text(json.dumps(bundle, ensure_ascii=False, indent=2), encoding="utf-8")
    return dest_path


def _parse_downloader_headers(dispatch: RunDispatchMessage) -> dict[str, str]:
    raw = str(dispatch.provider_credentials.get("downloader_headers_json") or "").strip()
    if not raw:
        return {}
    try:
        data = json.loads(raw)
        if isinstance(data, dict):
            return {str(k).strip(): str(v).strip() for k, v in data.items() if str(k).strip() and str(v).strip()}
    except Exception:
        pass
    return {}


class VideoEditingEngine(VideoEngine):
    """Local AI Video Editing & Enhancement Engine with pluggable Ghost-Downloader-3 and MCP tools."""

    paradigm_code = "video_editing"

    def __init__(self, config: AgentConfig, memory: EvolutionMemory) -> None:
        self.config = config
        self.memory = memory

    def _prepare_workspace(self, project_id: str) -> Path:
        ws = self.config.workspaces_dir / project_id
        for sub in ("source", "source/extra", "work", "previews", "out"):
            (ws / sub).mkdir(parents=True, exist_ok=True)

        skills_src = self.config.video_editing_skills_dir
        skills_dst = ws / "skills"
        if skills_src.is_dir():
            if skills_dst.exists():
                shutil.rmtree(skills_dst, ignore_errors=True)
            shutil.copytree(skills_src, skills_dst)
            (ws / "AGENTS.md").write_text(
                "# Reelduct Video Editing & Enhancement Workspace\n"
                "Follow `skills/SKILL.md` and `skills/references/ffmpeg_and_grading_guide.md` "
                "for all video cutting, reframing, color grading, audio/TTS, subtitle, and visual QA steps.\n",
                encoding="utf-8",
            )
        return ws

    async def _ensure_source_video(
        self,
        ws: Path,
        dispatch: RunDispatchMessage,
        env: dict[str, str],
        emit: EmitFn,
        cancel_event: asyncio.Event,
    ) -> tuple[Path, dict[str, Any]]:
        opts = dispatch.options
        meta_file = ws / "source_meta.json"
        source_url = (opts.source_url or "").strip()
        upload_id = (opts.source_upload_id or "").strip()
        source_key = f"upload:{upload_id}" if upload_id else f"url:{source_url}"

        # Reuse already-acquired source video for the same URL or upload_id (avoids redownload on stage 2 / followups)
        if meta_file.is_file():
            try:
                cached = json.loads(meta_file.read_text(encoding="utf-8"))
                cached_path = Path(str(cached.get("local_path") or ""))
                if cached_path.is_file() and cached_path.stat().st_size > 0:
                    if not source_url and not upload_id:
                        return cached_path, cached
                    if cached.get("source_key") == source_key:
                        await emit(
                            "downloading",
                            "download",
                            "复用工作区已下载源视频",
                            f"{cached_path.name} ({cached.get('plugin_id', 'cached')})",
                            0.18,
                            {"cached": True},
                        )
                        return cached_path, cached
            except Exception:
                pass

        source_dir = ws / "source"
        # Clean previous primary files if user supplied a new source
        for old_f in source_dir.iterdir():
            if old_f.is_file():
                old_f.unlink(missing_ok=True)

        dl_result: DownloadResult
        if upload_id:
            dl_result = await pull_uploaded_video(
                config=self.config,
                upload_id=upload_id,
                dest_dir=source_dir,
                filename_hint=opts.source_filename or f"{upload_id}.mp4",
                emit=emit,
                cancel_event=cancel_event,
            )
        elif source_url:
            registry = DownloaderRegistry(ghd_bin=self.config.ghd_bin, agent_home=self.config.agent_home)
            headers = _parse_downloader_headers(dispatch)
            dl_result = await registry.download(
                source_url,
                source_dir,
                plugin_id=opts.downloader_plugin or "auto",
                env=env,
                headers=headers,
                emit=emit,
                cancel_event=cancel_event,
            )
        else:
            raise RuntimeError("请提供源视频链接（source_url）或先上传本地视频文件（source_upload_id）")

        meta = {
            "source_key": source_key,
            "local_path": str(dl_result.local_path),
            "plugin_id": dl_result.plugin_id,
            "source_url": source_url,
            "source_upload_id": upload_id,
            "filename": dl_result.filename,
            "file_size_bytes": dl_result.file_size_bytes,
        }
        meta_file.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        return dl_result.local_path, meta

    def _build_fallback_storyboard(
        self,
        dispatch: RunDispatchMessage,
        analysis: dict[str, Any],
        transcript: dict[str, Any],
    ) -> dict[str, Any]:
        opts = dispatch.options
        dur = max(0.5, float(analysis.get("duration_sec") or 5.0))
        segs = transcript.get("segments") or []
        scenes: list[dict[str, Any]] = []
        if segs:
            for idx, s in enumerate(segs[:8], start=1):
                st = max(0.0, float(s.get("start") or 0.0))
                en = min(dur, float(s.get("end") or dur))
                if en - st >= 0.3:
                    scenes.append(
                        {
                            "id": f"seg_{idx:02d}",
                            "title": f"片段 {idx}",
                            "start_sec": round(st, 2),
                            "end_sec": round(en, 2),
                            "speed": 1.0,
                            "narration": str(s.get("text") or "").strip(),
                            "visual_plan": f"{opts.color_grade_preset} 调色增强 · 目标画幅 {opts.aspect_ratio}",
                        }
                    )
        if not scenes:
            scenes = [
                {
                    "id": "seg_01",
                    "title": "完整主片增强",
                    "start_sec": 0.0,
                    "end_sec": round(dur, 2),
                    "speed": 1.0,
                    "narration": "",
                    "visual_plan": f"{opts.color_grade_preset} 调色与清晰度增强 · 目标画幅 {opts.aspect_ratio}",
                }
            ]
        return {
            "title": dispatch.project_title or "视频编辑与增强成片",
            "paradigm": self.paradigm_code,
            "theme_summary": f"对源视频执行 {opts.color_grade_preset} 调色、{opts.aspect_ratio} 画幅适配与音轨增强。",
            "enhancement_plan": {
                "target_aspect_ratio": opts.aspect_ratio,
                "reframe_mode": "keep" if analysis.get("aspect_ratio") == opts.aspect_ratio else "blur_bg",
                "color_grade_preset": opts.color_grade_preset,
                "denoise": opts.enable_denoise,
                "stabilize": opts.enable_stabilize,
                "sharpen": 0.35,
                "remove_silence": opts.auto_remove_silence,
                "audio_mode": opts.edit_audio_mode,
                "subtitle_style": opts.subtitle_style,
                "watermark_regions": [],
                "transition_sec": 0.0,
                "notes": "；".join(analysis.get("diagnostics") or [])[:300],
            },
            "scenes": scenes,
        }

    async def _run_deterministic_fallback(
        self,
        *,
        ws: Path,
        source_video: Path,
        storyboard: dict[str, Any],
        opts: GenerationOptions,
        env: dict[str, str],
        emit: EmitFn,
    ) -> Any:
        """If the Director CLI exited before finalizing `out/final.mp4`, deterministically apply the blueprint & finalize."""
        state_file = ws / "edit_state.json"
        current_path = source_video
        ops_ran = 0
        if state_file.is_file():
            try:
                st = json.loads(state_file.read_text(encoding="utf-8"))
                ops_ran = len(st.get("ops") or [])
                cand = Path(str(st.get("current_video") or ""))
                if cand.is_file() and cand.stat().st_size > 0:
                    current_path = cand
            except Exception:
                pass

        work_dir = ws / "work"
        work_dir.mkdir(parents=True, exist_ok=True)

        if ops_ran == 0:
            await emit(
                "editing",
                "edit",
                "执行确定性兜底增强流水线",
                "按已审批蓝图自动完成精剪、画幅重构、调色、音轨增强与字幕封盘...",
                0.76,
                None,
            )
            plan = storyboard.get("enhancement_plan") if isinstance(storyboard.get("enhancement_plan"), dict) else {}
            scenes = storyboard.get("scenes") if isinstance(storyboard.get("scenes"), list) else []
            src_info = await asyncio.to_thread(probe_video_full, current_path, env)

            # 1. Cut/splice if scenes trim or speed-ramp the source
            if scenes:
                segs = [
                    {
                        "start_sec": float(s.get("start_sec", 0.0) or 0.0),
                        "end_sec": float(s.get("end_sec", src_info["duration_sec"]) or src_info["duration_sec"]),
                        "speed": float(s.get("speed", 1.0) or 1.0),
                    }
                    for s in scenes
                    if isinstance(s, dict)
                ]
                total_span = sum(max(0.0, s["end_sec"] - s["start_sec"]) for s in segs)
                needs_cut = len(segs) > 1 or any(abs(s["speed"] - 1.0) > 0.02 for s in segs) or abs(total_span - float(src_info["duration_sec"])) > 0.6
                if needs_cut and segs:
                    cut_out = work_dir / "fallback_01_cut.mp4"
                    await asyncio.to_thread(
                        editor_ops.cut_and_splice_video,
                        current_path,
                        cut_out,
                        segs,
                        transition_sec=float(plan.get("transition_sec") or 0.0),
                        env=env,
                    )
                    current_path = cut_out

            # 2. Reframe if aspect ratio differs
            target_ar = str(plan.get("target_aspect_ratio") or opts.aspect_ratio or "16:9")
            reframe_mode = str(plan.get("reframe_mode") or "blur_bg")
            if reframe_mode != "keep" and src_info.get("aspect_ratio") != target_ar:
                ref_out = work_dir / "fallback_02_reframe.mp4"
                await asyncio.to_thread(
                    editor_ops.reframe_video_ratio,
                    current_path,
                    ref_out,
                    aspect_ratio=target_ar,
                    mode=reframe_mode,
                    env=env,
                )
                current_path = ref_out

            # 3. Watermark mask if configured
            wm = plan.get("watermark_regions") if isinstance(plan.get("watermark_regions"), list) else []
            if wm:
                wm_out = work_dir / "fallback_03_mask.mp4"
                await asyncio.to_thread(editor_ops.mask_or_blur_watermark, current_path, wm_out, wm, env=env)
                current_path = wm_out

            # 4. Visual enhancement
            enh_out = work_dir / "fallback_04_enhance.mp4"
            await asyncio.to_thread(
                editor_ops.enhance_video_visuals,
                current_path,
                enh_out,
                color_preset=str(plan.get("color_grade_preset") or opts.color_grade_preset or "natural_clean"),
                denoise=bool(plan.get("denoise", opts.enable_denoise)),
                stabilize=bool(plan.get("stabilize", opts.enable_stabilize)),
                sharpen=float(plan.get("sharpen", 0.35)),
                env=env,
            )
            current_path = enh_out

            # 5. Audio enhance or TTS dub
            aud_mode = str(plan.get("audio_mode") or opts.edit_audio_mode or "enhance_original")
            voice_lines = []
            cursor = 0.0
            for s in scenes:
                if not isinstance(s, dict):
                    continue
                txt = str(s.get("narration") or "").strip()
                seg_dur = max(0.5, (float(s.get("end_sec", 0.0) or 0.0) - float(s.get("start_sec", 0.0) or 0.0)) / max(0.25, float(s.get("speed", 1.0) or 1.0)))
                if txt:
                    voice_lines.append({"start_sec": round(cursor, 2), "end_sec": round(cursor + seg_dur, 2), "text": txt, "translation": str(s.get("subtitle_translation") or "")})
                cursor += seg_dur

            aud_out = work_dir / "fallback_05_audio.mp4"
            await editor_ops.enhance_or_dub_audio(
                current_path,
                aud_out,
                mode=aud_mode,
                voice_lines=voice_lines if aud_mode in ("dub_replace", "voiceover_duck") else [],
                speaker=opts.voice,
                language=opts.language,
                voice_instruct=opts.voice_instruct,
                tts_url=self.config.tts_url,
                work_dir=work_dir,
                project_seed=abs(hash(ws.name)) % 100000 + 100,
                env=env,
            )
            current_path = aud_out

            # 6. Subtitles if enabled
            sub_style = str(plan.get("subtitle_style") or opts.subtitle_style or "clean_zh")
            if sub_style != "none" and voice_lines:
                sub_out = work_dir / "fallback_06_sub.mp4"
                await asyncio.to_thread(editor_ops.burn_subtitles, current_path, sub_out, voice_lines, style=sub_style, env=env)
                current_path = sub_out

        out_video = ws / "out" / "final.mp4"
        out_poster = ws / "out" / "poster.jpg"
        out_qc = ws / "out" / "qc.json"
        qc = await asyncio.to_thread(
            editor_ops.finalize_and_qc,
            current_path,
            out_video,
            out_poster,
            expected_aspect_ratio=opts.aspect_ratio,
            env=env,
        )
        out_qc.write_text(qc.model_dump_json(indent=2), encoding="utf-8")
        return qc

    async def execute(
        self,
        dispatch: RunDispatchMessage,
        emit: EmitFn,
        cancel_event: asyncio.Event,
    ) -> EngineResult:
        opts: GenerationOptions = dispatch.options
        cli_backend = (opts.cli_backend or "codex").strip() or "codex"
        env = self.config.build_env()
        ws = self._prepare_workspace(dispatch.project_id)

        proj_cfg = {
            "project_id": dispatch.project_id,
            "title": dispatch.project_title,
            "paradigm": self.paradigm_code,
            "source_url": opts.source_url,
            "source_upload_id": opts.source_upload_id,
            "source_filename": opts.source_filename,
            "downloader_plugin": opts.downloader_plugin,
            "aspect_ratio": opts.aspect_ratio,
            "edit_goal_preset": opts.edit_goal_preset,
            "color_grade_preset": opts.color_grade_preset,
            "enable_denoise": opts.enable_denoise,
            "enable_stabilize": opts.enable_stabilize,
            "auto_remove_silence": opts.auto_remove_silence,
            "edit_audio_mode": opts.edit_audio_mode,
            "subtitle_style": opts.subtitle_style,
            "voice": opts.voice,
            "language": opts.language,
            "voice_instruct": opts.voice_instruct,
        }
        (ws / "project.config.json").write_text(json.dumps(proj_cfg, ensure_ascii=False, indent=2), encoding="utf-8")

        # Step A: Always ensure source video is present locally in workspace/source/
        source_video, source_meta = await self._ensure_source_video(ws, dispatch, env, emit, cancel_event)
        evolution_section = self.memory.render_prompt_section()

        # =====================================================================
        # STAGE 1: Source Media Analysis + Multimodal Edit Blueprint
        # =====================================================================
        if dispatch.mode == "script":
            await emit(
                "analyzing",
                "status",
                "分析源视频画质、静音与切镜点",
                f"正在对 {source_video.name} 执行 ffprobe 体检、关键帧拼图抽取与本地 mlx-whisper 语音识别...",
                0.30,
                {"filename": source_video.name, "plugin_id": source_meta.get("plugin_id")},
            )

            analysis = await asyncio.to_thread(probe_video_full, source_video, env)
            analysis["source_plugin"] = source_meta.get("plugin_id", "")
            analysis["source_url"] = source_meta.get("source_url", "")
            (ws / "source_analysis.json").write_text(json.dumps(analysis, ensure_ascii=False, indent=2), encoding="utf-8")

            overview_sheet = ws / "previews" / "overview_sheet.jpg"
            await asyncio.to_thread(
                extract_contact_sheet,
                source_video,
                overview_sheet,
                count=9,
                cols=3,
                tile_width=320,
                env=env,
            )

            transcript = await asyncio.to_thread(
                transcribe_audio_mlx,
                source_video,
                ws,
                language=opts.language if opts.language else None,
                env=env,
            )
            await emit(
                "analyzing",
                "status",
                "原片体检与多模态感知完成",
                (
                    f"{analysis['width']}×{analysis['height']} · {analysis['duration_sec']:.1f}s · {analysis['fps']}fps"
                    + (f" · 响度 {analysis['loudness_lufs']} LUFS" if analysis.get("loudness_lufs") is not None else "")
                    + (f" · 识别 {len(transcript.get('segments') or [])} 段语音" if transcript.get("segments") else "")
                ),
                0.48,
                {"width": analysis["width"], "height": analysis["height"], "duration_sec": analysis["duration_sec"]},
            )

            sb_path = ws / "storyboard.json"
            existing_sb = None
            if sb_path.is_file():
                try:
                    existing_sb = json.loads(sb_path.read_text(encoding="utf-8"))
                except Exception:
                    existing_sb = None

            prompt = build_video_edit_blueprint_prompt(
                dispatch,
                source_analysis=analysis,
                transcript=transcript,
                contact_sheet_relpath="previews/overview_sheet.jpg",
                evolution_section=evolution_section,
                existing_storyboard=existing_sb,
            )

            cli_res = await run_orchestrator_cli(
                config=self.config,
                cli_backend=cli_backend,
                workspace=ws,
                prompt=prompt,
                env=env,
                emit=emit,
                cancel_event=cancel_event,
                mcp_spec=None,
                model=opts.model,
                reasoning_effort=opts.reasoning_effort,
                codex_thread_id=dispatch.codex_thread_id if dispatch.is_followup else None,
                agy_conversation_id=dispatch.agy_conversation_id if dispatch.is_followup else None,
                qoder_session_id=dispatch.qoder_session_id if dispatch.is_followup else None,
                timeout_sec=360,
                images=[overview_sheet] if overview_sheet.is_file() else None,
                role_label="视频后期导演",
            )
            if cli_res.returncode != 0:
                raise RuntimeError(f"视频编辑蓝图策划失败 ({cli_backend} exit={cli_res.returncode}): {cli_res.stderr_tail[:400]}")

            storyboard: dict[str, Any] | None = None
            if sb_path.is_file():
                try:
                    storyboard = json.loads(sb_path.read_text(encoding="utf-8"))
                except Exception:
                    storyboard = None
            if not storyboard or not isinstance(storyboard.get("scenes"), list) or not storyboard["scenes"]:
                parsed = _extract_json_block(cli_res.last_message)
                if parsed and isinstance(parsed.get("scenes"), list) and parsed["scenes"]:
                    storyboard = parsed
            if not storyboard or not isinstance(storyboard.get("scenes"), list) or not storyboard["scenes"]:
                storyboard = self._build_fallback_storyboard(dispatch, analysis, transcript)

            storyboard["paradigm"] = self.paradigm_code
            storyboard["source_info"] = {
                "filename": analysis["filename"],
                "plugin_id": source_meta.get("plugin_id", ""),
                "file_size_mb": analysis["file_size_mb"],
                "width": analysis["width"],
                "height": analysis["height"],
                "aspect_ratio": analysis["aspect_ratio"],
                "fps": analysis["fps"],
                "duration_sec": analysis["duration_sec"],
                "video_codec": analysis["video_codec"],
                "has_audio": analysis["has_audio"],
                "loudness_lufs": analysis.get("loudness_lufs"),
                "diagnostics": analysis.get("diagnostics") or [],
            }
            sb_path.write_text(json.dumps(storyboard, ensure_ascii=False, indent=2), encoding="utf-8")

            scene_cnt = len(storyboard["scenes"])
            summary = cli_res.last_message.strip() or (
                f"原片已完成体检（{analysis['width']}×{analysis['height']} · {analysis['duration_sec']:.1f}s），"
                f"已生成 {scene_cnt} 段剪辑与增强蓝图。请在右侧审阅或微调方案后点击「审批方案并执行视频增强」。"
            )
            return EngineResult(
                mode="script",
                storyboard_path=sb_path,
                storyboard=storyboard,
                assistant_summary=summary,
                codex_thread_id=cli_res.codex_thread_id,
                agy_conversation_id=cli_res.agy_conversation_id,
                qoder_session_id=cli_res.qoder_session_id,
                cli_backend=cli_backend,
                model_used=cli_res.model_used or opts.model,
            )

        # =====================================================================
        # STAGE 2: MCP-Driven Local Video Editing, Enhancement & Visual QA
        # =====================================================================
        sb_path = ws / "storyboard.json"
        if dispatch.approved_storyboard and isinstance(dispatch.approved_storyboard.get("scenes"), list):
            sb_path.write_text(json.dumps(dispatch.approved_storyboard, ensure_ascii=False, indent=2), encoding="utf-8")
        if not sb_path.is_file():
            analysis = await asyncio.to_thread(probe_video_full, source_video, env)
            (ws / "source_analysis.json").write_text(json.dumps(analysis, ensure_ascii=False, indent=2), encoding="utf-8")
            fb_sb = self._build_fallback_storyboard(dispatch, analysis, {})
            sb_path.write_text(json.dumps(fb_sb, ensure_ascii=False, indent=2), encoding="utf-8")

        storyboard = json.loads(sb_path.read_text(encoding="utf-8"))
        out_video = ws / "out" / "final.mp4"
        out_poster = ws / "out" / "poster.jpg"
        out_qc = ws / "out" / "qc.json"
        is_iterate = bool(dispatch.is_followup and out_video.is_file())
        if out_video.is_file():
            out_video.replace(ws / "out" / "prev_final.mp4")

        # Initialize clean edit_state.json pointing to source_video
        init_state = {
            "source_video": str(source_video),
            "current_video": str(source_video),
            "step_index": 0,
            "ops": [],
        }
        (ws / "edit_state.json").write_text(json.dumps(init_state, ensure_ascii=False, indent=2), encoding="utf-8")
        events_file = ws / "mcp_events.jsonl"
        events_file.unlink(missing_ok=True)

        await emit(
            "editing",
            "edit",
            "启动本地视频增强 MCP 引擎",
            f"源视频: {source_video.name} · 目标比例 {opts.aspect_ratio} · 调色 {opts.color_grade_preset}",
            0.12,
            {"paradigm": self.paradigm_code, "source": source_video.name},
        )

        stop_tail = asyncio.Event()

        async def _tail_mcp_events() -> None:
            offset = 0
            while not stop_tail.is_set():
                if events_file.is_file():
                    try:
                        with events_file.open("r", encoding="utf-8", errors="replace") as fh:
                            fh.seek(offset)
                            for line in fh:
                                s = line.strip()
                                if not s:
                                    continue
                                try:
                                    rec = json.loads(s)
                                except Exception:
                                    continue
                                await emit(
                                    str(rec.get("stage") or "editing"),
                                    str(rec.get("kind") or "edit"),
                                    str(rec.get("title") or ""),
                                    str(rec.get("detail") or ""),
                                    rec.get("progress"),
                                    None,
                                )
                            offset = fh.tell()
                    except Exception:
                        pass
                await asyncio.sleep(0.4)

        tail_task = asyncio.create_task(_tail_mcp_events())
        try:
            mcp_env: dict[str, str] = {
                "REELDUCT_TTS_URL": self.config.tts_url,
                "REELDUCT_GHD_BIN": self.config.ghd_bin,
                "REELDUCT_AGENT_HOME": str(self.config.agent_home),
            }
            if dispatch.provider_credentials.get("downloader_headers_json"):
                mcp_env["REELDUCT_DOWNLOADER_HEADERS_JSON"] = dispatch.provider_credentials["downloader_headers_json"]

            mcp_spec = McpServerSpec(
                name="reelduct_video_edit",
                command=sys.executable,
                args=["-m", "reelduct.cli", "video-edit-mcp", "--workspace", str(ws)],
                env=mcp_env,
            )

            exec_prompt = build_video_edit_execution_prompt(
                dispatch,
                evolution_section=evolution_section,
                is_iterate=is_iterate,
            )

            cli_res = await run_orchestrator_cli(
                config=self.config,
                cli_backend=cli_backend,
                workspace=ws,
                prompt=exec_prompt,
                env=env,
                emit=emit,
                cancel_event=cancel_event,
                mcp_spec=mcp_spec,
                model=opts.model,
                reasoning_effort=opts.reasoning_effort,
                codex_thread_id=dispatch.codex_thread_id if is_iterate else None,
                agy_conversation_id=dispatch.agy_conversation_id if is_iterate else None,
                qoder_session_id=dispatch.qoder_session_id if is_iterate else None,
                timeout_sec=max(1800, self.config.run_timeout_sec * 2),
                role_label="视频后期导演",
            )

            if not out_video.is_file() or out_video.stat().st_size < 10_000:
                qc = await self._run_deterministic_fallback(
                    ws=ws,
                    source_video=source_video,
                    storyboard=storyboard,
                    opts=opts,
                    env=env,
                    emit=emit,
                )
            else:
                final_info = await asyncio.to_thread(probe_video_full, out_video, env)
                qc = inspect_video_qc(
                    out_video,
                    expected_aspect_ratio=opts.aspect_ratio,
                    expected_width=int(final_info["width"]),
                    expected_height=int(final_info["height"]),
                    env=env,
                    min_duration_sec=0.5,
                )
                out_qc.write_text(qc.model_dump_json(indent=2), encoding="utf-8")

            if not qc.passed:
                raise RuntimeError(f"视频编辑与增强成片质量门禁未通过: {'; '.join(qc.issues)}")

            source_bundle = _build_edit_source_bundle(ws, ws / "out" / "source_bundle.json")
            final_sb = json.loads(sb_path.read_text(encoding="utf-8")) if sb_path.is_file() else storyboard
            summary = cli_res.last_message.strip() or (
                f"视频编辑与增强已完成（{qc.width}×{qc.height} · {qc.duration_sec:.1f}s），已通过画质、编码与音画质量检查。"
            )
            return EngineResult(
                mode="render",
                video_path=out_video,
                poster_path=out_poster if out_poster.is_file() else None,
                qc_path=out_qc,
                storyboard_path=sb_path if sb_path.is_file() else None,
                source_bundle_path=source_bundle,
                qc=qc,
                storyboard=final_sb,
                assistant_summary=summary,
                codex_thread_id=cli_res.codex_thread_id,
                agy_conversation_id=cli_res.agy_conversation_id,
                qoder_session_id=cli_res.qoder_session_id,
                cli_backend=cli_backend,
                model_used=cli_res.model_used or opts.model,
            )
        finally:
            stop_tail.set()
            await asyncio.gather(tail_task, return_exceptions=True)
