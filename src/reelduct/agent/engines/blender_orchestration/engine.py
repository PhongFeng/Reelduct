"""Blender 5.3 3D MCP / Agent Orchestration Engine (paradigm_code = 'agent_orchestration')."""
from __future__ import annotations

import asyncio
import json
import os
import shutil
import signal
import time
from pathlib import Path
from typing import Any

from reelduct.agent.assets.asset_store import UnifiedAssetStore
from reelduct.agent.config import AgentConfig
from reelduct.agent.engines.base import EmitFn, EngineResult, VideoEngine
from reelduct.agent.engines.blender_orchestration.cli_adapters import (
    default_mcp_server_spec,
    run_orchestrator_cli,
)
from reelduct.agent.engines.blender_orchestration.mcp_server import BlenderRpcClient
from reelduct.agent.engines.blender_orchestration.prompts import (
    build_blender_blueprint_prompt,
    build_blender_execution_prompt,
)
from reelduct.agent.engines.blender_orchestration.video_composer import compose_blender_video
from reelduct.agent.engines.programmatic.qc import inspect_video_qc
from reelduct.agent.evolution import EvolutionMemory
from reelduct.core.models import ASPECT_RATIOS, GenerationOptions, QCReport
from reelduct.core.protocol import RunDispatchMessage

QUALITY_SAMPLES: dict[str, int] = {
    "preview": 20,
    "standard": 36,
    "cinema": 72,
}


def resolve_blender_dimensions(aspect_ratio: str, quality: str) -> tuple[int, int]:
    """Use crisp 720p-class dimensions for fast Preview/Standard Metal GPU renders and 1080p for Cinema."""
    if quality == "cinema":
        spec = ASPECT_RATIOS.get(aspect_ratio)  # type: ignore[arg-type]
        return (spec.width, spec.height) if spec else (1920, 1080)
    if aspect_ratio == "9:16":
        return (720, 1280)
    if aspect_ratio == "3:4":
        return (768, 1024)
    return (1280, 720)


def _extract_json_block(text: str) -> dict[str, Any] | None:
    s = (text or "").strip()
    if not s:
        return None
    if "```json" in s:
        try:
            block = s.split("```json", 1)[1].split("```", 1)[0].strip()
            obj = json.loads(block)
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


def _build_blender_source_bundle(workspace: Path, dest_path: Path, max_bytes: int = 350_000) -> Path:
    """Package storyboard, audio manifest, and authored Blender Python scripts for Web UI inspection."""
    bundle: dict[str, str] = {}
    total = 0
    candidates: list[Path] = []
    for name in ("storyboard.json", "project.config.json", "audio_manifest.json"):
        p = workspace / name
        if p.is_file():
            candidates.append(p)
    scripts_dir = workspace / "blender_scripts"
    if scripts_dir.is_dir():
        candidates.extend(sorted(scripts_dir.glob("*.py")))
    for p in candidates:
        rel = p.relative_to(workspace).as_posix()
        try:
            content = p.read_text(encoding="utf-8", errors="replace")
        except Exception:
            continue
        if total + len(content) > max_bytes:
            content = content[: max(0, max_bytes - total)] + "\n# ... truncated ..."
        bundle[rel] = content
        total += len(content)
        if total >= max_bytes:
            break
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    dest_path.write_text(json.dumps(bundle, ensure_ascii=False, indent=2), encoding="utf-8")
    return dest_path


class BlenderOrchestrationEngine(VideoEngine):
    """End-to-end Blender 5.3 3D CG production engine orchestrated via standard MCP & Agent CLIs."""

    paradigm_code = "agent_orchestration"

    def __init__(self, config: AgentConfig, memory: EvolutionMemory) -> None:
        self.config = config
        self.memory = memory

    def _prepare_workspace(self, project_id: str) -> Path:
        ws = self.config.workspaces_dir / project_id
        for sub in ("concepts", "audio", "snapshots", "previews", "frames", "blender_scripts", "out", "assets_3d"):
            (ws / sub).mkdir(parents=True, exist_ok=True)

        # Copy multi-role Blender 5.3 Skills into workspace so every CLI reads the same authoritative SOP
        skills_src = self.config.blender_skills_dir
        skills_dst = ws / "skills"
        if skills_src.is_dir():
            if skills_dst.exists():
                shutil.rmtree(skills_dst, ignore_errors=True)
            shutil.copytree(skills_src, skills_dst)
            # Also expose concise AGENTS.md pointer inside workspace for Codex / Antigravity auto-discovery
            agents_md = ws / "AGENTS.md"
            agents_md.write_text(
                "# Reelduct Blender 5.3 Project Workspace\n"
                "Follow `skills/SKILL.md` (Director-Router SOP) and its 5 Blender 5.3 specialist references:\n"
                "- `skills/references/blender53_api.md` (Blender 5.3 breaking APIs & `rk` production kit)\n"
                "- `skills/references/concept_match_and_qa.md` (Concept-to-3D convergence & QA gate)\n"
                "- `skills/references/modeling_hard_surface_and_gn.md` (Hard-surface modifier stack, greebles, composition & Geometry Nodes)\n"
                "- `skills/references/materials_lighting_cinematography.md` (Grounded PBR, weathering/toon shaders, Kelvin lights, volumetrics & 5.3 Compositor)\n"
                "- `skills/references/modeling_rigging_animation.md` (Articulated/mechanical rigs, walk cycles & Qwen3-TTS audio-driven animation)\n",
                encoding="utf-8",
            )
        return ws

    async def _start_blender_worker(
        self,
        *,
        workspace: Path,
        socket_path: Path,
        env: dict[str, str],
        load_blend: Path | None = None,
    ) -> asyncio.subprocess.Process:
        blender_bin = self.config.blender_bin
        if not Path(blender_bin).is_file() and not shutil.which(blender_bin, path=env.get("PATH")):
            raise RuntimeError(
                f"Mac mini 未检测到 Blender 5.3 运行时 ({blender_bin})，请先安装 Blender 至 ~/Reelduct/runtime/Blender.app"
            )
        worker_script = Path(__file__).resolve().parent / "blender_worker.py"
        if socket_path.exists():
            socket_path.unlink(missing_ok=True)

        cmd = [
            blender_bin,
            "-b",
            "--gpu-backend",
            "metal",
            "-noaudio",
            "--python",
            str(worker_script),
            "--",
            "--socket",
            str(socket_path),
            "--workspace",
            str(workspace),
        ]
        if load_blend and load_blend.is_file():
            cmd.extend(["--load-blend", str(load_blend)])
        else:
            cmd.append("--clean-scene")

        worker_log = (workspace / "blender_worker.log").open("wb")
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            cwd=str(workspace),
            stdin=asyncio.subprocess.DEVNULL,
            stdout=worker_log,
            stderr=asyncio.subprocess.STDOUT,
            env=env,
            start_new_session=(os.name == "posix"),
        )
        # Wait up to 30s for Unix socket + ping
        rpc = BlenderRpcClient(socket_path)
        deadline = time.monotonic() + 30.0
        while time.monotonic() < deadline:
            if proc.returncode is not None:
                worker_log.close()
                tail = (workspace / "blender_worker.log").read_text(encoding="utf-8", errors="replace")[-800:]
                raise RuntimeError(f"Blender 5.3 Headless Worker 启动失败 (exit={proc.returncode}): {tail}")
            if socket_path.exists():
                try:
                    await rpc.call("ping", timeout=5.0)
                    worker_log.close()
                    return proc
                except Exception:
                    pass
            await asyncio.sleep(0.35)

        worker_log.close()
        await self._stop_blender_worker(proc, socket_path)
        raise TimeoutError("Blender 5.3 Headless Worker 启动超时（30s 内未就绪）")

    @staticmethod
    async def _stop_blender_worker(proc: asyncio.subprocess.Process | None, socket_path: Path) -> None:
        if proc is None:
            return
        if proc.returncode is None:
            try:
                if socket_path.exists():
                    await BlenderRpcClient(socket_path).call("shutdown", timeout=3.0)
                    await asyncio.wait_for(proc.wait(), timeout=5.0)
            except Exception:
                pass
        if proc.returncode is None:
            try:
                if os.name == "posix":
                    os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
                else:
                    proc.terminate()
                await asyncio.wait_for(proc.wait(), timeout=4.0)
            except Exception:
                try:
                    if os.name == "posix":
                        os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
                    else:
                        proc.kill()
                except Exception:
                    pass
        socket_path.unlink(missing_ok=True)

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

        width, height = resolve_blender_dimensions(opts.aspect_ratio, opts.blender_quality)
        fps = int(opts.fps or 24)
        if fps not in (24, 25, 30):
            fps = 24
        render_samples = QUALITY_SAMPLES.get(opts.blender_quality, 36)
        asset_store = UnifiedAssetStore(
            assets_dir=self.config.assets_dir,
            avatars_dir=self.config.avatars_dir,
            scenes_dir=self.config.scenes_dir,
            hdri_dir=self.config.hdri_cache_dir,
        )
        referenced_assets: list[dict[str, Any]] = []
        for aid in opts.reference_asset_ids or []:
            rec = asset_store.resolve_asset(aid)
            if rec:
                referenced_assets.append(
                    {
                        "id": rec["id"],
                        "name": rec["name"],
                        "category": rec["category"],
                        "summary": rec["summary"],
                        "file_format": rec["file_format"],
                        "rig_profile": rec.get("rig_profile", ""),
                    }
                )

        proj_cfg = {
            "project_id": dispatch.project_id,
            "title": dispatch.project_title,
            "paradigm": self.paradigm_code,
            "aspect_ratio": opts.aspect_ratio,
            "width": width,
            "height": height,
            "fps": fps,
            "voice": opts.voice,
            "language": opts.language,
            "voice_instruct": opts.voice_instruct,
            "blender_style": opts.blender_style,
            "blender_render_engine": opts.blender_render_engine,
            "blender_quality": opts.blender_quality,
            "render_samples": render_samples,
            "concept_image_source": opts.concept_image_source,
            "image_model": opts.image_model,
            "enable_subtitles": opts.enable_subtitles,
            "reference_asset_ids": list(opts.reference_asset_ids or []),
            "referenced_assets": referenced_assets,
        }
        (ws / "project.config.json").write_text(json.dumps(proj_cfg, ensure_ascii=False, indent=2), encoding="utf-8")

        evolution_section = self.memory.render_prompt_section()

        # =====================================================================
        # STAGE 1: Script & 3D Production Blueprint (No GPU render / No paid calls)
        # =====================================================================
        if dispatch.mode == "script":
            await emit(
                "scripting",
                "status",
                "策划 3D 剧本与制片蓝图",
                f"由 {cli_backend} 生成世界观、概念图计划、角色骨骼架构与分幕运镜（待审批）",
                0.08,
                {"cli_backend": cli_backend, "paradigm": self.paradigm_code},
            )
            sb_path = ws / "storyboard.json"
            existing_sb = None
            if sb_path.is_file():
                try:
                    existing_sb = json.loads(sb_path.read_text(encoding="utf-8"))
                except Exception:
                    existing_sb = None

            prompt = build_blender_blueprint_prompt(
                dispatch,
                evolution_section=evolution_section,
                existing_storyboard=existing_sb,
                referenced_assets=referenced_assets,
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
            )
            if cli_res.returncode != 0:
                raise RuntimeError(f"3D 蓝图策划失败 ({cli_backend} exit={cli_res.returncode}): {cli_res.stderr_tail[:400]}")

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
                    sb_path.write_text(json.dumps(storyboard, ensure_ascii=False, indent=2), encoding="utf-8")
            if not storyboard or not isinstance(storyboard.get("scenes"), list) or not storyboard["scenes"]:
                raise RuntimeError("导演 CLI 未输出包含有效 scenes[] 的 3D 蓝图 storyboard.json")

            storyboard.setdefault("paradigm", self.paradigm_code)
            storyboard.setdefault("blender_style", opts.blender_style)
            sb_path.write_text(json.dumps(storyboard, ensure_ascii=False, indent=2), encoding="utf-8")

            scene_cnt = len(storyboard["scenes"])
            char_cnt = len(storyboard.get("characters") or [])
            summary = cli_res.last_message.strip() or (
                f"3D 制片蓝图已生成（共 {scene_cnt} 幕 · {char_cnt} 个 3D 角色规划）。请在右侧审阅世界观、概念图与分镜运镜，满意后点击「审批蓝图并启动 Blender 制片」。"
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
        # STAGE 2: Full 5-Stage Blender 5.3 MCP Production Execution
        # =====================================================================
        sb_path = ws / "storyboard.json"
        if dispatch.approved_storyboard and isinstance(dispatch.approved_storyboard.get("scenes"), list):
            sb_path.write_text(json.dumps(dispatch.approved_storyboard, ensure_ascii=False, indent=2), encoding="utf-8")
        if not sb_path.is_file():
            raise RuntimeError("未找到已审批的 3D 制片蓝图 storyboard.json")

        # Resolve concept image source cleanly:
        # "auto" -> Codex uses native image_generation; other CLIs use Token Plan if configured, else skip
        api_key = str(dispatch.provider_credentials.get("api_key") or self.config.video_api_key or "").strip()
        api_base = str(dispatch.provider_credentials.get("base_url") or self.config.video_api_base_url or "").strip()
        req_src = opts.concept_image_source
        if req_src == "auto":
            if cli_backend == "codex":
                resolved_concept_source = "codex_native"
            elif api_key:
                resolved_concept_source = "token_plan"
            else:
                resolved_concept_source = "skip"
        else:
            resolved_concept_source = req_src
            if resolved_concept_source == "token_plan" and not api_key:
                resolved_concept_source = "codex_native" if cli_backend == "codex" else "skip"

        existing_blend = ws / "scene.blend"
        out_video = ws / "out" / "final.mp4"
        is_iterate = bool(dispatch.is_followup and existing_blend.is_file() and out_video.is_file())
        if out_video.is_file():
            out_video.replace(ws / "out" / "prev_final.mp4")
        # macOS AF_UNIX socket paths have a 104-byte limit; keep socket path short under /tmp
        short_run = "".join(ch for ch in dispatch.run_id if ch.isalnum())[-12:] or str(int(time.time()))
        socket_path = Path("/tmp") / f"rd_b_{short_run}.sock"
        events_file = ws / "mcp_events.jsonl"
        events_file.unlink(missing_ok=True)

        await emit(
            "preparing",
            "blender",
            "启动 Blender 5.3.1 无头渲染工作节点",
            f"{width}×{height} @ {fps}fps · {opts.blender_render_engine} ({render_samples}spp) · 概念图通道: {resolved_concept_source}",
            0.08,
            {"blender_engine": opts.blender_render_engine, "concept_source": resolved_concept_source},
        )

        worker_proc = await self._start_blender_worker(
            workspace=ws,
            socket_path=socket_path,
            env=env,
            load_blend=existing_blend if is_iterate else None,
        )

        # Tail mcp_events.jsonl in real time so every MCP tool call & render frame streams to Web UI
        stop_tail = asyncio.Event()

        async def _tail_mcp_events() -> None:
            offset = 0
            while not stop_tail.is_set():
                if events_file.is_file():
                    try:
                        with events_file.open("r", encoding="utf-8", errors="replace") as fh:
                            fh.seek(offset)
                            for line in fh:
                                line = line.strip()
                                if not line:
                                    continue
                                try:
                                    rec = json.loads(line)
                                except Exception:
                                    continue
                                await emit(
                                    str(rec.get("stage") or "modeling"),
                                    str(rec.get("kind") or "mcp"),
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
                "REELDUCT_AGENT_HOME": str(self.config.agent_home),
                "REELDUCT_ASSETS_DIR": str(self.config.assets_dir),
                "REELDUCT_AVATARS_DIR": str(self.config.avatars_dir),
                "REELDUCT_SCENES_DIR": str(self.config.scenes_dir),
                "REELDUCT_HDRI_CACHE_DIR": str(self.config.hdri_cache_dir),
                "REELDUCT_POLYHAVEN_CACHE": str(self.config.agent_home / "cache" / "polyhaven"),
            }
            if api_key:
                mcp_env["REELDUCT_VIDEO_API_KEY"] = api_key
            if api_base:
                mcp_env["REELDUCT_VIDEO_API_BASE_URL"] = api_base
            if dispatch.provider_credentials.get("asset3d_provider"):
                mcp_env["REELDUCT_ASSET3D_PROVIDER"] = dispatch.provider_credentials["asset3d_provider"]
            if dispatch.provider_credentials.get("asset3d_api_key"):
                mcp_env["REELDUCT_ASSET3D_API_KEY"] = dispatch.provider_credentials["asset3d_api_key"]

            mcp_spec = default_mcp_server_spec(ws, socket_path)
            mcp_spec.env = mcp_env

            exec_prompt = build_blender_execution_prompt(
                dispatch,
                evolution_section=evolution_section,
                resolved_concept_source=resolved_concept_source,
                is_iterate_existing_blend=is_iterate,
                width=width,
                height=height,
                fps=fps,
                render_samples=render_samples,
                referenced_assets=referenced_assets,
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
                timeout_sec=max(3600, self.config.run_timeout_sec * 3),
            )

            out_video = ws / "out" / "final.mp4"
            out_poster = ws / "out" / "poster.jpg"
            out_qc = ws / "out" / "qc.json"

            # Deterministic safety net: if the Director built & animated the Blender scene but exited before
            # invoking `blender_render_and_compose`, complete rendering & FFmpeg composition automatically!
            if not out_video.is_file() or out_video.stat().st_size < 10_000:
                await emit(
                    "rendering",
                    "render",
                    "执行确定性兜底渲染与封装",
                    "检测到 Blender 场景已就绪，自动完成 Metal GPU 渲染与 FFmpeg 音画封装...",
                    0.82,
                    None,
                )
                rpc = BlenderRpcClient(socket_path)
                scene_info = await rpc.call("inspect_scene", timeout=30.0)
                manifest = {}
                mf_path = ws / "audio_manifest.json"
                if mf_path.is_file():
                    try:
                        manifest = json.loads(mf_path.read_text(encoding="utf-8"))
                    except Exception:
                        manifest = {}
                f_start = max(1, int(scene_info.get("frame_start") or 1))
                f_end = int(manifest.get("total_frames") or scene_info.get("frame_end") or fps * 5)
                await rpc.call(
                    "render_animation",
                    {
                        "frame_start": f_start,
                        "frame_end": max(f_start + fps, f_end),
                        "width": width,
                        "height": height,
                        "samples": render_samples,
                        "clean_frames": True,
                    },
                    timeout=2400.0,
                )
                qc = await asyncio.to_thread(
                    compose_blender_video,
                    frames_dir=ws / "frames",
                    audio_tracks=manifest.get("tracks") or [],
                    out_video=out_video,
                    out_poster=out_poster,
                    fps=fps,
                    width=width,
                    height=height,
                    aspect_ratio=opts.aspect_ratio,
                    burn_subtitles=opts.enable_subtitles,
                    env=env,
                )
                out_qc.write_text(qc.model_dump_json(indent=2), encoding="utf-8")
            else:
                qc = inspect_video_qc(
                    out_video,
                    expected_aspect_ratio=opts.aspect_ratio,
                    expected_width=width,
                    expected_height=height,
                    env=env,
                    min_duration_sec=1.5,
                )
                out_qc.write_text(qc.model_dump_json(indent=2), encoding="utf-8")

            if not qc.passed:
                raise RuntimeError(f"Blender 3D 成片质量门禁未通过: {'; '.join(qc.issues)}")

            source_bundle = _build_blender_source_bundle(ws, ws / "out" / "source_bundle.json")
            final_sb = json.loads(sb_path.read_text(encoding="utf-8")) if sb_path.is_file() else None
            summary = cli_res.last_message.strip() or (
                f"Blender 5.3 3D 动画制作完成（{qc.width}×{qc.height}, {qc.duration_sec:.1f}s），已通过全部质量检查。"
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
            await self._stop_blender_worker(worker_proc, socket_path)
