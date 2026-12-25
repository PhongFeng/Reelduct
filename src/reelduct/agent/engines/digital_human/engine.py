"""Digital Human & Avatar Driven Generation Engine (paradigm_code = 'digital_human').

Orchestrates Google GNM Body v4 + Blender 5.3 + Codex CLI (`gpt-6.3-astra`) + local Qwen3-TTS Base-bf16
+ local mlx-whisper/pypinyin Mandarin forced alignment for reusable, lip-synced, gesture-anchored digital human videos.
"""
from __future__ import annotations

import asyncio
import json
import os
import shutil
import signal
import sys
import time
from pathlib import Path
from typing import Any

from reelduct.agent.assets.asset_store import UnifiedAssetStore
from reelduct.agent.assets.video_to_bvh import detect_audio_beats
from reelduct.agent.config import AgentConfig
from reelduct.agent.engines.base import EmitFn, EngineResult, VideoEngine
from reelduct.agent.engines.blender_orchestration.cli_adapters import McpServerSpec, run_orchestrator_cli
from reelduct.agent.engines.blender_orchestration.engine import resolve_blender_dimensions
from reelduct.agent.engines.blender_orchestration.mcp_server import BlenderRpcClient
from reelduct.agent.engines.blender_orchestration.video_composer import compose_blender_video
from reelduct.agent.engines.digital_human.avatar_store import AvatarStore, sanitize_asset_id
from reelduct.agent.engines.digital_human.gnm_loader import ensure_gnm_v4_weights
from reelduct.agent.engines.digital_human.prompts import (
    build_dance_mv_blueprint_prompt,
    build_dance_mv_execution_prompt,
    build_digital_human_blueprint_prompt,
    build_digital_human_execution_prompt,
)
from reelduct.agent.engines.programmatic.qc import inspect_video_qc
from reelduct.agent.engines.video_editing.downloaders import DownloaderRegistry, pull_uploaded_video
from reelduct.agent.evolution import EvolutionMemory
from reelduct.core.models import GenerationOptions
from reelduct.core.protocol import RunDispatchMessage

DH_QUALITY_SAMPLES: dict[str, int] = {
    "preview": 16,
    "standard": 24,
    "cinema": 48,
}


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


def _normalize_dh_storyboard(sb: dict[str, Any], dispatch: RunDispatchMessage) -> dict[str, Any]:
    """Ensure `performance` and `scenes` stay synchronized for both GNM/VRM speech & 3D Dance MV."""
    opts = dispatch.options
    is_dance = opts.dh_mode == "dance" or str(sb.get("dh_mode") or "") == "dance"
    perf = sb.get("performance") if isinstance(sb.get("performance"), list) and sb["performance"] else None
    scenes = sb.get("scenes") if isinstance(sb.get("scenes"), list) and sb["scenes"] else None
    items = perf or scenes or []
    normalized: list[dict[str, Any]] = []
    for idx, it in enumerate(items, start=1):
        if not isinstance(it, dict):
            continue
        txt = str(it.get("text") or it.get("narration") or "").strip()
        if not txt and is_dance:
            txt = str(it.get("visual_plan") or it.get("title") or f"舞蹈段落 {idx}").strip()
        if not txt:
            continue
        entry = {
            **it,
            "id": str(it.get("id") or (f"mv_{idx:02d}" if is_dance else f"perf_{idx:02d}")),
            "title": str(it.get("title") or (f"舞段 {idx}" if is_dance else f"段落 {idx}")),
            "text": txt,
            "narration": txt,
            "expression": it.get("expression") if isinstance(it.get("expression"), dict) else {"smile": 0.55},
            "gaze": str(it.get("gaze") or "camera"),
            "actions": it.get("actions") if isinstance(it.get("actions"), list) else [],
            "camera": str(it.get("camera") or ("DCAM_FrontFull" if is_dance else "medium_shot")),
            "visual_plan": str(
                it.get("visual_plan")
                or (
                    f"舞台 {opts.dance_stage_template} · 机位 {it.get('camera', opts.dance_camera_mode)}"
                    if is_dance
                    else f"景别 {opts.dh_framing} · 视线 {it.get('gaze', 'camera')}"
                )
            ),
        }
        normalized.append(entry)

    sb["paradigm"] = "digital_human"
    sb["dh_mode"] = "dance" if is_dance else "speech"
    sb["performance"] = normalized
    sb["scenes"] = normalized
    sb.setdefault("title", dispatch.project_title or ("虚拟偶像 3D 舞蹈 MV" if is_dance else "数字人口播成片"))
    sb.setdefault(
        "character",
        {"id": sanitize_asset_id(opts.avatar_id), "gender": opts.avatar_gender, "outfit": opts.avatar_outfit},
    )
    if is_dance:
        sb["scene"] = {"template": opts.dance_stage_template, "lighting": "beat_reactive_stage"}
        sb.setdefault("motion", {"id": opts.dance_motion_id})
    else:
        sb.setdefault(
            "scene",
            {"template": opts.dh_scene_template, "custom_prompt": opts.dh_scene_prompt, "lighting": "soft_studio"},
        )
    return sb


def _build_dh_source_bundle(workspace: Path, dest_path: Path, max_bytes: int = 350_000) -> Path:
    bundle: dict[str, str] = {}
    total = 0
    candidates: list[Path] = []
    for name in ("storyboard.json", "project.config.json", "audio_manifest.json", "alignment.json"):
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


class DigitalHumanEngine(VideoEngine):
    """GNM Body v4 + Blender 5.3 + Codex CLI reusable digital human video production engine."""

    paradigm_code = "digital_human"

    def __init__(self, config: AgentConfig, memory: EvolutionMemory) -> None:
        self.config = config
        self.memory = memory

    def _prepare_workspace(self, project_id: str) -> Path:
        ws = self.config.workspaces_dir / project_id
        for sub in ("audio", "snapshots", "previews", "frames", "blender_scripts", "out"):
            (ws / sub).mkdir(parents=True, exist_ok=True)

        skills_src = self.config.digital_human_skills_dir
        skills_dst = ws / "skills"
        if skills_src.is_dir():
            if skills_dst.exists():
                shutil.rmtree(skills_dst, ignore_errors=True)
            shutil.copytree(skills_src, skills_dst)
            (ws / "AGENTS.md").write_text(
                "# Reelduct GNM + Blender 5.3 Digital Human Workspace\n"
                "Follow `skills/SKILL.md` and `skills/references/gnm_avatar_and_performance.md` "
                "for GNM avatar grooming, bone-bound clothing, scene lighting, lip-sync alignment, and rendering.\n",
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
            raise RuntimeError(f"Mac mini 未检测到 Blender 5.3 运行时 ({blender_bin})")
        worker_script = Path(__file__).resolve().parent.parent / "blender_orchestration" / "blender_worker.py"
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
        rpc = BlenderRpcClient(socket_path)
        deadline = time.monotonic() + 30.0
        while time.monotonic() < deadline:
            if proc.returncode is not None:
                worker_log.close()
                tail = (workspace / "blender_worker.log").read_text(encoding="utf-8", errors="replace")[-800:]
                raise RuntimeError(f"Blender 5.3 Worker 启动失败 (exit={proc.returncode}): {tail}")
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
        raise TimeoutError("Blender 5.3 Worker 启动超时（30s 内未就绪）")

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
        store = AvatarStore(self.config.avatars_dir, self.config.scenes_dir)
        unified_store = UnifiedAssetStore(
            assets_dir=self.config.assets_dir,
            avatars_dir=self.config.avatars_dir,
            scenes_dir=self.config.scenes_dir,
            hdri_dir=self.config.hdri_cache_dir,
        )
        avatar_id = sanitize_asset_id(opts.avatar_id)
        is_dance = opts.dh_mode == "dance"

        width, height = resolve_blender_dimensions(opts.aspect_ratio, opts.dh_quality)
        fps = int(opts.fps or 24)
        if fps not in (24, 25, 30):
            fps = 24
        render_samples = DH_QUALITY_SAMPLES.get(opts.dh_quality, 24)

        all_motions = [a for a in unified_store.scan_all_assets() if a.get("category") == "motion"]
        resolved_motion = (
            next((m for m in all_motions if m["id"] == opts.dance_motion_id), None)
            if opts.dance_motion_id
            else None
        ) or (all_motions[0] if all_motions else None)
        resolved_motion_id = resolved_motion["id"] if resolved_motion else opts.dance_motion_id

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
            "avatar_type": opts.avatar_type,
            "avatar_id": avatar_id,
            "avatar_upload_id": opts.avatar_upload_id,
            "avatar_upload_filename": opts.avatar_upload_filename,
            "avatar_upload_local_path": "",
            "avatar_create_prompt": opts.avatar_create_prompt,
            "avatar_gender": opts.avatar_gender,
            "avatar_outfit": opts.avatar_outfit,
            "dh_mode": opts.dh_mode,
            "dance_motion_id": resolved_motion_id,
            "dance_stage_template": opts.dance_stage_template,
            "dance_camera_mode": opts.dance_camera_mode,
            "dance_enable_physics": opts.dance_enable_physics,
            "dance_bgm_upload_id": opts.dance_bgm_upload_id,
            "dance_bgm_filename": opts.dance_bgm_filename,
            "dance_bgm_url": opts.dance_bgm_url,
            "dance_bgm_local_path": "",
            "dance_max_duration_sec": opts.dance_max_duration_sec,
            "dh_scene_template": opts.dh_scene_template,
            "dh_backdrop_mode": opts.dh_backdrop_mode,
            "dh_scene_prompt": opts.dh_scene_prompt,
            "dh_framing": opts.dh_framing,
            "dh_render_engine": opts.dh_render_engine,
            "dh_quality": opts.dh_quality,
            "render_samples": render_samples,
            "dh_speech_speed": opts.dh_speech_speed,
            "enable_subtitles": opts.enable_subtitles,
        }
        (ws / "project.config.json").write_text(json.dumps(proj_cfg, ensure_ascii=False, indent=2), encoding="utf-8")
        evolution_section = self.memory.render_prompt_section()

        # =====================================================================
        # STAGE 1: Performance Protocol Blueprint (No TTS / No Blender Render)
        # =====================================================================
        if dispatch.mode == "script":
            await emit(
                "scripting",
                "status",
                "策划 3D 舞蹈 MV 舞美与运镜蓝图" if is_dance else "策划数字人表演与分镜蓝图",
                (
                    f"偶像={avatar_id} · 舞步={resolved_motion_id or 'auto'} · 舞台={opts.dance_stage_template} · 由 {cli_backend} 策划节拍运镜与灯光方案"
                    if is_dance
                    else f"角色={avatar_id} · 场景={opts.dh_scene_template} · 由 {cli_backend} 生成台词、表情、关键词手势与运镜协议"
                ),
                0.08,
                {"cli_backend": cli_backend, "avatar_id": avatar_id, "dh_mode": opts.dh_mode},
            )
            sb_path = ws / "storyboard.json"
            existing_sb = None
            if sb_path.is_file():
                try:
                    existing_sb = json.loads(sb_path.read_text(encoding="utf-8"))
                except Exception:
                    existing_sb = None

            prompt = (
                build_dance_mv_blueprint_prompt(
                    dispatch,
                    available_motions=all_motions,
                    evolution_section=evolution_section,
                    existing_storyboard=existing_sb,
                )
                if is_dance
                else build_digital_human_blueprint_prompt(
                    dispatch,
                    existing_avatars=[a.model_dump() for a in store.list_avatars()],
                    evolution_section=evolution_section,
                    existing_storyboard=existing_sb,
                )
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
                codex_thread_id=dispatch.codex_thread_id if (dispatch.is_followup and cli_backend == "codex") else None,
                agy_conversation_id=dispatch.agy_conversation_id if (dispatch.is_followup and cli_backend == "antigravity") else None,
                qoder_session_id=dispatch.qoder_session_id if (dispatch.is_followup and cli_backend == "qoder") else None,
                timeout_sec=360,
                role_label="数字人表演导演",
            )
            if cli_res.returncode != 0:
                raise RuntimeError(f"数字人蓝图策划失败 ({cli_backend} exit={cli_res.returncode}): {cli_res.stderr_tail[:400]}")

            storyboard: dict[str, Any] | None = None
            if sb_path.is_file():
                try:
                    storyboard = json.loads(sb_path.read_text(encoding="utf-8"))
                except Exception:
                    storyboard = None
            if not storyboard or not (storyboard.get("performance") or storyboard.get("scenes")):
                parsed = _extract_json_block(cli_res.last_message)
                if parsed and (parsed.get("performance") or parsed.get("scenes")):
                    storyboard = parsed
            if not storyboard or not (storyboard.get("performance") or storyboard.get("scenes")):
                raise RuntimeError("导演 CLI 未输出包含有效 performance/scenes 的数字人表演蓝图")

            storyboard = _normalize_dh_storyboard(storyboard, dispatch)
            sb_path.write_text(json.dumps(storyboard, ensure_ascii=False, indent=2), encoding="utf-8")

            seg_cnt = len(storyboard["scenes"])
            summary = cli_res.last_message.strip() or (
                (
                    f"3D 舞蹈 MV 蓝图已生成（共 {seg_cnt} 段舞美运镜 · 偶像 `{avatar_id}` · 舞步 `{resolved_motion_id}` · 舞台 `{opts.dance_stage_template}`）。"
                    "请在右侧审阅机位切换与舞台灯光方案，确认后点击「审批蓝图并生成舞蹈 MV」。"
                )
                if is_dance
                else (
                    f"数字人表演蓝图已生成（共 {seg_cnt} 段台词 · 角色 `{avatar_id}` · 场景 `{opts.dh_scene_template}`）。"
                    "请在右侧审阅口播文案、表情与关键词手势锚点，确认后点击「审批蓝图并生成数字人视频」。"
                )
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
        # STAGE 2: GNM Avatar (Reuse or Create) + Audio Alignment + Blender 5.3
        # =====================================================================
        sb_path = ws / "storyboard.json"
        if dispatch.approved_storyboard and (
            dispatch.approved_storyboard.get("performance") or dispatch.approved_storyboard.get("scenes")
        ):
            norm_sb = _normalize_dh_storyboard(dict(dispatch.approved_storyboard), dispatch)
            sb_path.write_text(json.dumps(norm_sb, ensure_ascii=False, indent=2), encoding="utf-8")
        if not sb_path.is_file():
            raise RuntimeError("未找到已审批的数字人表演蓝图 storyboard.json")

        avatar_exists = store.has_avatar(avatar_id)
        force_recreate = bool(opts.avatar_create_prompt.strip() and not avatar_exists)
        uploaded_avatar_local = ""
        if opts.avatar_upload_id.strip():
            up_dir = ws / "uploads"
            up_dir.mkdir(parents=True, exist_ok=True)
            await emit("avatar", "avatar", "拉取自定义 3D 数字人模型", f"upload_id={opts.avatar_upload_id} ({opts.avatar_upload_filename or 'avatar.vrm'})", 0.05, None)
            dl_res = await pull_uploaded_video(
                config=self.config,
                upload_id=opts.avatar_upload_id.strip(),
                dest_dir=up_dir,
                filename_hint=opts.avatar_upload_filename or f"{opts.avatar_upload_id}.vrm",
                emit=emit,
                cancel_event=cancel_event,
            )
            uploaded_avatar_local = str(dl_res.local_path)
            proj_cfg["avatar_upload_local_path"] = uploaded_avatar_local
            (ws / "project.config.json").write_text(json.dumps(proj_cfg, ensure_ascii=False, indent=2), encoding="utf-8")

        if not avatar_exists and opts.avatar_type == "gnm_legacy":
            await emit("avatar", "avatar", "校验 Google GNM v4 权重缓存", f"检查 {self.config.gnm_cache_dir}/v4_0...", 0.06, None)
            await asyncio.to_thread(ensure_gnm_v4_weights, self.config.gnm_cache_dir)

        dance_bgm_local = ""
        if is_dance:
            bgm_dir = ws / "audio"
            bgm_dir.mkdir(parents=True, exist_ok=True)
            if opts.dance_bgm_upload_id.strip():
                await emit("preparing", "tts", "拉取自定义背景音乐 (BGM)", opts.dance_bgm_filename or opts.dance_bgm_upload_id, 0.06, None)
                dl_bgm = await pull_uploaded_video(
                    config=self.config,
                    upload_id=opts.dance_bgm_upload_id.strip(),
                    dest_dir=bgm_dir,
                    filename_hint=opts.dance_bgm_filename or f"{opts.dance_bgm_upload_id}.mp3",
                    emit=emit,
                    cancel_event=cancel_event,
                )
                dance_bgm_local = str(dl_bgm.local_path)
            elif opts.dance_bgm_url.strip():
                await emit("preparing", "tts", "下载背景音乐 (BGM)", opts.dance_bgm_url[:80], 0.06, None)
                dl_bgm = await DownloaderRegistry().download(
                    url=opts.dance_bgm_url.strip(),
                    dest_dir=bgm_dir,
                    plugin_id="auto",
                    env=env,
                    emit=emit,
                    cancel_event=cancel_event,
                )
                dance_bgm_local = str(dl_bgm.local_path)
            elif resolved_motion and (resolved_motion.get("meta") or {}).get("bgm_path"):
                cand_bgm = Path(str((resolved_motion.get("meta") or {})["bgm_path"]))
                if cand_bgm.is_file():
                    dance_bgm_local = str(cand_bgm)
            if not dance_bgm_local:
                demo_bgm = self.config.agent_home / "cache" / "mocap" / "demo_pop_120bpm.wav"
                if demo_bgm.is_file():
                    dance_bgm_local = str(demo_bgm)
            proj_cfg["dance_bgm_local_path"] = dance_bgm_local
            (ws / "project.config.json").write_text(json.dumps(proj_cfg, ensure_ascii=False, indent=2), encoding="utf-8")

        out_video = ws / "out" / "final.mp4"
        out_poster = ws / "out" / "poster.jpg"
        out_qc = ws / "out" / "qc.json"
        # When regenerating from an approved/edited storyboard (in-place script edit -> regenerate),
        # always start from a clean scene (`load_blend=None`) so cached reusable avatar + new storyboard
        # render cleanly with zero stale textures, eye flickers, or duplicated avatars!
        existing_checkpoint_frames = sorted((ws / "frames").glob("frame_*.png")) if (ws / "frames").is_dir() else []
        can_resume_checkpoint = bool(
            (dispatch.resume_checkpoint or opts.resume_checkpoint)
            and (ws / "scene.blend").is_file()
            and len(existing_checkpoint_frames) > 0
        )
        is_iterate = bool(
            dispatch.is_followup
            and not dispatch.approved_storyboard
            and (ws / "scene.blend").is_file()
            and out_video.is_file()
        )
        if out_video.is_file():
            out_video.replace(ws / "out" / "prev_final.mp4")

        short_run = "".join(ch for ch in dispatch.run_id if ch.isalnum())[-12:] or str(int(time.time()))
        socket_path = Path("/tmp") / f"rd_dh_{short_run}.sock"
        events_file = ws / "mcp_events.jsonl"
        events_file.unlink(missing_ok=True)

        await emit(
            "preparing",
            "avatar",
            "启动 Blender 5.3 数字人制片工作节点" + ("（断点恢复）" if can_resume_checkpoint else ""),
            f"{width}×{height} @ {fps}fps · {opts.dh_render_engine} Metal · 角色={avatar_id} ({'复用' if avatar_exists else '首次构建'})"
            + (f" · 检测到 {len(existing_checkpoint_frames)} 帧断点缓存" if can_resume_checkpoint else ""),
            0.09,
            {"avatar_id": avatar_id, "avatar_reused": avatar_exists, "resume_checkpoint": can_resume_checkpoint},
        )

        worker_proc = await self._start_blender_worker(
            workspace=ws,
            socket_path=socket_path,
            env=env,
            load_blend=(ws / "scene.blend") if (is_iterate or can_resume_checkpoint) else None,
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
                                    str(rec.get("stage") or "avatar"),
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
            api_key = str((dispatch.provider_credentials or {}).get("api_key") or self.config.video_api_key or "").strip()
            api_base = str((dispatch.provider_credentials or {}).get("base_url") or self.config.video_api_base_url or "").strip()
            mcp_env: dict[str, str] = {
                "REELDUCT_TTS_URL": self.config.tts_url,
                "REELDUCT_AGENT_HOME": str(self.config.agent_home),
                "REELDUCT_ASSETS_DIR": str(self.config.assets_dir),
                "REELDUCT_GNM_CACHE_DIR": str(self.config.gnm_cache_dir),
                "REELDUCT_AVATARS_DIR": str(self.config.avatars_dir),
                "REELDUCT_SCENES_DIR": str(self.config.scenes_dir),
                "REELDUCT_BLENDER_USER_DIR": str(self.config.blender_user_dir),
                "REELDUCT_HDRI_CACHE_DIR": str(self.config.hdri_cache_dir),
                "REELDUCT_VRM_CACHE_DIR": str(self.config.vrm_cache_dir),
                "REELDUCT_VIDEO_API_KEY": api_key,
                "REELDUCT_VIDEO_API_BASE_URL": api_base,
            }
            mcp_spec = McpServerSpec(
                name="reelduct_digital_human",
                command=sys.executable,
                args=["-m", "reelduct.cli", "digital-human-mcp", "--workspace", str(ws), "--socket", str(socket_path)],
                env=mcp_env,
            )

            exec_prompt = (
                build_dance_mv_execution_prompt(
                    dispatch,
                    width=width,
                    height=height,
                    fps=fps,
                    render_samples=render_samples,
                    resolved_motion_id=resolved_motion_id,
                    evolution_section=evolution_section,
                )
                if is_dance
                else build_digital_human_execution_prompt(
                    dispatch,
                    avatar_exists=avatar_exists,
                    force_recreate_avatar=force_recreate,
                    width=width,
                    height=height,
                    fps=fps,
                    render_samples=render_samples,
                    evolution_section=evolution_section,
                )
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
                codex_thread_id=dispatch.codex_thread_id if (is_iterate and cli_backend == "codex") else None,
                agy_conversation_id=dispatch.agy_conversation_id if (is_iterate and cli_backend == "antigravity") else None,
                qoder_session_id=dispatch.qoder_session_id if (is_iterate and cli_backend == "qoder") else None,
                timeout_sec=max(3600, self.config.run_timeout_sec * 3),
                role_label="数字人美术与表演导演",
            )

            # Deterministic safety fallback if Director exited before calling `dh_render_and_compose`
            if not out_video.is_file() or out_video.stat().st_size < 10_000:
                diag_detail = (cli_res.stderr_tail or cli_res.last_message or "未产出成片，转入确定性补全渲染").strip()[:360]
                if cli_res.returncode != 0 or diag_detail:
                    await emit(
                        "codex",
                        "warning",
                        f"导演 CLI ({cli_backend}) 退出 (code={cli_res.returncode})",
                        diag_detail,
                        0.80,
                        {"cli_backend": cli_backend, "returncode": cli_res.returncode},
                    )
                await emit(
                    "rendering",
                    "render",
                    "执行确定性数字人兜底渲染与封装" + ("（断点续渲）" if can_resume_checkpoint else ""),
                    (
                        f"沿用已有 {len(existing_checkpoint_frames)} 帧断点缓存继续渲染剩余帧并完成 FFmpeg 封装..."
                        if can_resume_checkpoint
                        else "自动补齐未完成的对齐/烘焙/Metal 渲染与 FFmpeg 音画封装..."
                    ),
                    0.82,
                    None,
                )
                rpc = BlenderRpcClient(socket_path)
                scene_info = await rpc.call("inspect_scene", timeout=30.0)
                if not can_resume_checkpoint and not (scene_info.get("armatures") or []):
                    av = store.get_avatar(avatar_id) or store.get_avatar("vroid_sakura")
                    if av:
                        await rpc.call("dh_load_avatar", {"blend_path": av["blend_path"]})
                    elif uploaded_avatar_local:
                        await rpc.call(
                            "dh_import_avatar",
                            {"asset_path": uploaded_avatar_local, "avatar_id": avatar_id, "avatar_type": "custom_upload"},
                            timeout=120.0,
                        )
                    else:
                        vrm_name = "AvatarSample_B.vrm" if opts.avatar_gender == "male" else "AvatarSample_A.vrm"
                        vrm_p = self.config.vrm_cache_dir / vrm_name
                        await rpc.call(
                            "dh_import_avatar",
                            {"asset_path": str(vrm_p), "avatar_id": avatar_id, "avatar_type": "vrm_virtual"},
                            timeout=120.0,
                        )
                if is_dance and resolved_motion:
                    beats = list((resolved_motion.get("meta") or {}).get("beats_sec") or [])
                    if not beats and dance_bgm_local and Path(dance_bgm_local).is_file():
                        binfo = await asyncio.to_thread(detect_audio_beats, Path(dance_bgm_local), duration_sec=opts.dance_max_duration_sec)
                        beats = list(binfo.get("beats_sec") or [])
                    if can_resume_checkpoint and (scene_info.get("armatures") or []):
                        f_end = int(scene_info.get("frame_end") or round(fps * float(opts.dance_max_duration_sec or 15.0)))
                    else:
                        d_ret = await rpc.call(
                            "dh_apply_dance_motion",
                            {
                                "motion_path": resolved_motion["primary_path"],
                                "fps": fps,
                                "max_duration_sec": opts.dance_max_duration_sec,
                                "enable_physics": opts.dance_enable_physics,
                                "beats_sec": beats,
                            },
                            timeout=240.0,
                        )
                        await rpc.call(
                            "dh_setup_dance_stage",
                            {
                                "stage_template": opts.dance_stage_template,
                                "camera_mode": opts.dance_camera_mode,
                                "hdri_dir": str(self.config.hdri_cache_dir),
                                "render_engine": opts.dh_render_engine,
                                "width": width,
                                "height": height,
                                "fps": fps,
                                "samples": render_samples,
                                "aspect_ratio": opts.aspect_ratio,
                                "beats_sec": beats,
                            },
                            timeout=90.0,
                        )
                        f_end = int(d_ret.get("frame_end") or fps * 8)
                    await rpc.call(
                        "render_animation",
                        {
                            "frame_start": 1,
                            "frame_end": max(fps, f_end),
                            "width": width,
                            "height": height,
                            "samples": render_samples,
                            "clean_frames": not can_resume_checkpoint,
                            "resume_existing_frames": can_resume_checkpoint,
                        },
                        timeout=2400.0,
                    )
                    qc = await asyncio.to_thread(
                        compose_blender_video,
                        frames_dir=ws / "frames",
                        audio_tracks=[],
                        out_video=out_video,
                        out_poster=out_poster,
                        fps=fps,
                        width=width,
                        height=height,
                        aspect_ratio=opts.aspect_ratio,
                        burn_subtitles=False,
                        bgm_path=Path(dance_bgm_local) if (dance_bgm_local and Path(dance_bgm_local).is_file()) else None,
                        env=env,
                    )
                    out_qc.write_text(qc.model_dump_json(indent=2), encoding="utf-8")
                else:
                    bg_p = store.get_scene_backdrop(opts.dh_scene_template) or store.get_scene_backdrop("tech_studio")
                    if bg_p and "Studio_Backdrop_Cyclorama" not in {o.get("name") for o in (scene_info.get("objects") or [])}:
                        await rpc.call(
                            "dh_setup_virtual_studio",
                            {
                                "template": opts.dh_scene_template if opts.dh_scene_template in ("tech_studio", "warm_office", "minimal_stage") else "tech_studio",
                                "backdrop_image_path": str(bg_p),
                                "hdri_dir": str(self.config.hdri_cache_dir),
                                "render_engine": opts.dh_render_engine,
                                "width": width,
                                "height": height,
                                "fps": fps,
                                "samples": render_samples,
                                "stylized_vrm": True,
                            },
                            timeout=60.0,
                        )
                    manifest = {}
                    mf_p = ws / "audio_manifest.json"
                    if mf_p.is_file():
                        manifest = json.loads(mf_p.read_text(encoding="utf-8"))
                    tl_p = ws / "timeline.json"
                    if tl_p.is_file():
                        await rpc.call("dh_bake_timeline", {"armature_name": "", "body_mesh_name": "", "timeline_json_path": str(tl_p)})
                    f_end = int(manifest.get("total_frames") or fps * 5)
                    await rpc.call(
                        "render_animation",
                        {
                            "frame_start": 1,
                            "frame_end": max(fps, f_end),
                            "width": width,
                            "height": height,
                            "samples": render_samples,
                            "clean_frames": not can_resume_checkpoint,
                            "resume_existing_frames": can_resume_checkpoint,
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
                    min_duration_sec=1.0,
                )
                out_qc.write_text(qc.model_dump_json(indent=2), encoding="utf-8")

            if not qc.passed:
                raise RuntimeError(f"数字人成片质量门禁未通过: {'; '.join(qc.issues)}")

            source_bundle = _build_dh_source_bundle(ws, ws / "out" / "source_bundle.json")
            final_sb = json.loads(sb_path.read_text(encoding="utf-8")) if sb_path.is_file() else None
            summary = cli_res.last_message.strip() or (
                f"GNM + Blender 5.3 数字人成片交付完成（角色 `{avatar_id}` · {qc.width}×{qc.height} · {qc.duration_sec:.1f}s），已通过口型、构图与编码质量门禁。"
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
