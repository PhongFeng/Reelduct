"""Programmatic Code Video Engine: two-stage workflow (script approval -> Remotion/TTS/FFmpeg render)."""
from __future__ import annotations

import asyncio
import json
import os
import shutil
from pathlib import Path
from typing import Any

from reelduct.agent.config import AgentConfig
from reelduct.agent.engines.base import EmitFn, EngineResult, VideoEngine
from reelduct.agent.engines.programmatic.agy_runner import run_agy_exec
from reelduct.agent.engines.programmatic.codex_runner import run_codex_exec
from reelduct.agent.engines.programmatic.prompts import (
    build_render_prompt,
    build_repair_prompt,
    build_script_prompt,
)
from reelduct.agent.engines.programmatic.qc import build_source_bundle, inspect_video_qc
from reelduct.agent.evolution import EvolutionMemory
from reelduct.core.models import ASPECT_RATIOS
from reelduct.core.protocol import RunDispatchMessage


def _read_codex_default_model() -> str:
    cfg = Path.home() / ".codex" / "config.toml"
    if not cfg.is_file():
        return ""
    for line in cfg.read_text(encoding="utf-8", errors="ignore").splitlines():
        s = line.strip()
        if s.startswith("model ") or s.startswith("model="):
            parts = s.split("=", 1)
            if len(parts) == 2:
                return parts[1].strip().strip('"').strip("'")
    return ""


def _validate_storyboard(path: Path) -> tuple[dict[str, Any] | None, str]:
    if not path.is_file():
        return None, "storyboard.json 不存在"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        return None, f"storyboard.json 解析失败: {exc}"
    if not isinstance(data, dict):
        return None, "storyboard.json 根节点必须为 JSON 对象"
    scenes = data.get("scenes")
    if not isinstance(scenes, list) or len(scenes) == 0:
        return None, "storyboard.json 必须包含至少 1 个分镜场景 (scenes)"
    for idx, sc in enumerate(scenes):
        if not isinstance(sc, dict):
            return None, f"第 {idx + 1} 幕格式错误"
        if not str(sc.get("title") or "").strip():
            return None, f"第 {idx + 1} 幕缺少 title"
        if not str(sc.get("narration") or "").strip():
            return None, f"第 {idx + 1} 幕缺少 narration 旁白"
    return data, ""


class ProgrammaticVideoEngine(VideoEngine):
    paradigm_code = "programmatic_code"

    def __init__(self, config: AgentConfig, memory: EvolutionMemory) -> None:
        self.config = config
        self.memory = memory

    def _prepare_workspace(self, dispatch: RunDispatchMessage) -> Path:
        ws = self.config.workspaces_dir / dispatch.project_id
        ws.parent.mkdir(parents=True, exist_ok=True)
        if not ws.exists():
            if not self.config.template_dir.is_dir():
                raise RuntimeError(f"Remotion template directory missing: {self.config.template_dir}")
            shutil.copytree(
                self.config.template_dir,
                ws,
                ignore=shutil.ignore_patterns("node_modules", "out", ".git"),
            )
            base_nm = self.config.remotion_base_dir / "node_modules"
            ws_nm = ws / "node_modules"
            if base_nm.is_dir() and not ws_nm.exists():
                os.symlink(base_nm, ws_nm)
        else:
            # Keep workspace engine infrastructure scripts synced with latest template improvements
            tpl_scripts = self.config.template_dir / "scripts"
            ws_scripts = ws / "scripts"
            ws_scripts.mkdir(parents=True, exist_ok=True)
            for script_name in ("tts.mjs", "build_video.mjs"):
                src_s = tpl_scripts / script_name
                if src_s.is_file():
                    shutil.copy2(src_s, ws_scripts / script_name)

        spec = ASPECT_RATIOS[dispatch.options.aspect_ratio]
        proj_cfg = {
            "projectId": dispatch.project_id,
            "runId": dispatch.run_id,
            "title": dispatch.project_title,
            "aspectRatio": dispatch.options.aspect_ratio,
            "width": spec.width,
            "height": spec.height,
            "fps": dispatch.options.fps,
            "voice": dispatch.options.voice,
            "language": dispatch.options.language,
            "voiceInstruct": dispatch.options.voice_instruct,
        }
        (ws / "project.config.json").write_text(
            json.dumps(proj_cfg, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        # In stage 2 render mode, lock the director-approved storyboard onto disk.
        if dispatch.mode == "render" and dispatch.approved_storyboard is not None:
            (ws / "storyboard.json").write_text(
                json.dumps(dispatch.approved_storyboard, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        return ws

    async def _invoke_cli(
        self,
        *,
        cli_backend: str,
        workspace: Path,
        prompt: str,
        env: dict[str, str],
        emit: EmitFn,
        cancel_event: asyncio.Event,
        codex_thread_id: str | None,
        agy_conv_id: str | None,
        requested_model: str,
        reasoning_effort: str,
        timeout_sec: int,
    ) -> tuple[str | None, str | None, str, str]:
        if cli_backend == "antigravity":
            agy_res = await run_agy_exec(
                agy_bin=self.config.agy_bin,
                workspace=workspace,
                prompt=prompt,
                env=env,
                emit=emit,
                cancel_event=cancel_event,
                conversation_id=agy_conv_id,
                model=requested_model,
                reasoning_effort=reasoning_effort,
                timeout_sec=timeout_sec,
            )
            return codex_thread_id, agy_res.conversation_id or agy_conv_id, agy_res.last_message, agy_res.stderr_tail

        codex_res = await run_codex_exec(
            codex_bin=self.config.codex_bin,
            workspace=workspace,
            prompt=prompt,
            env=env,
            emit=emit,
            cancel_event=cancel_event,
            thread_id=codex_thread_id,
            model=requested_model,
            reasoning_effort=reasoning_effort,
            timeout_sec=timeout_sec,
        )
        return codex_res.thread_id or codex_thread_id, agy_conv_id, codex_res.last_message, codex_res.stderr_tail

    async def _run_build_fallback(
        self,
        ws: Path,
        env: dict[str, str],
        emit: EmitFn,
        cancel_event: asyncio.Event,
    ) -> tuple[int, str]:
        await emit("rendering", "render", "执行构建校验脚本", "node scripts/build_video.mjs", 0.78, None)
        proc = await asyncio.create_subprocess_exec(
            "node",
            "scripts/build_video.mjs",
            cwd=str(ws),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            env=env,
        )
        lines: list[str] = []
        last_render_emit = 0.0
        assert proc.stdout is not None
        while True:
            if cancel_event.is_set():
                proc.terminate()
                raise asyncio.CancelledError("Cancelled during fallback build")
            raw = await proc.stdout.readline()
            if not raw:
                break
            line = raw.decode("utf-8", errors="replace").rstrip()
            if line:
                lines.append(line)
                if len(lines) > 120:
                    lines.pop(0)
                if "Rendered " in line:
                    now = asyncio.get_running_loop().time()
                    if now - last_render_emit >= 3.0:
                        last_render_emit = now
                        await emit("rendering", "render", "渲染进度", line[:240], None, None)
                elif any(tok in line for tok in ("[tts]", "[build]", "Error", "error")):
                    await emit("rendering", "render", "构建输出", line[:300], None, None)
        rc = await proc.wait()
        return rc, "\n".join(lines[-40:])

    async def execute(
        self,
        dispatch: RunDispatchMessage,
        emit: EmitFn,
        cancel_event: asyncio.Event,
    ) -> EngineResult:
        env = self.config.build_env()
        mode = dispatch.mode or "render"
        stage_init = "准备工作区并策划分镜脚本" if mode == "script" else "准备工作区并锁定已审批脚本"
        await emit("preparing", "status", stage_init, f"项目 {dispatch.project_id}", 0.08, None)
        ws = self._prepare_workspace(dispatch)

        evolution_block = self.memory.render_prompt_section(dispatch.evolution_rules)
        cli_backend = dispatch.options.cli_backend or "codex"
        requested_model = (dispatch.options.model or "").strip()
        reasoning_effort = (dispatch.options.reasoning_effort or "medium").strip()
        resolved_model = (
            requested_model
            or ("agy-default" if cli_backend == "antigravity" else (_read_codex_default_model() or "codex-default"))
        )

        codex_thread_id = dispatch.codex_thread_id if dispatch.is_followup else None
        agy_conv_id = dispatch.agy_conversation_id if dispatch.is_followup else None

        # ============================================================== STAGE 1: SCRIPT
        if mode == "script":
            prompt = build_script_prompt(dispatch, evolution_block)
            await emit("scripting", "status", "正在生成视频分镜脚本", f"模型: {cli_backend} / {resolved_model}", 0.2, None)
            codex_thread_id, agy_conv_id, last_message, stderr_tail = await self._invoke_cli(
                cli_backend=cli_backend,
                workspace=ws,
                prompt=prompt,
                env=env,
                emit=emit,
                cancel_event=cancel_event,
                codex_thread_id=codex_thread_id,
                agy_conv_id=agy_conv_id,
                requested_model=requested_model,
                reasoning_effort=reasoning_effort,
                timeout_sec=min(360, self.config.run_timeout_sec),
            )
            sb_path = ws / "storyboard.json"
            sb_data, err = _validate_storyboard(sb_path)
            if sb_data is None:
                await emit("scripting", "status", "脚本校验自动修正", err, 0.7, None)
                codex_thread_id, agy_conv_id, repair_msg, _ = await self._invoke_cli(
                    cli_backend=cli_backend,
                    workspace=ws,
                    prompt=build_repair_prompt(f"{err}\n{stderr_tail}", mode="script"),
                    env=env,
                    emit=emit,
                    cancel_event=cancel_event,
                    codex_thread_id=codex_thread_id,
                    agy_conv_id=agy_conv_id,
                    requested_model=requested_model,
                    reasoning_effort=reasoning_effort,
                    timeout_sec=240,
                )
                if repair_msg:
                    last_message = repair_msg
                sb_data, err = _validate_storyboard(sb_path)
            if sb_data is None:
                raise RuntimeError(f"分镜脚本生成校验失败：{err}")

            scene_count = len(sb_data.get("scenes") or [])
            summary = last_message.strip() or (
                f"已完成分镜脚本策划（共 {scene_count} 幕）。请在右侧审阅或直接微调每一幕文案，满意后点击「审批脚本并生成视频」。"
            )
            return EngineResult(
                mode="script",
                storyboard_path=sb_path,
                storyboard=sb_data,
                assistant_summary=summary,
                codex_thread_id=codex_thread_id,
                agy_conversation_id=agy_conv_id,
                cli_backend=cli_backend,
                model_used=resolved_model,
            )

        # ============================================================== STAGE 2: RENDER
        out_dir = ws / "out"
        final_mp4 = out_dir / "final.mp4"
        poster_jpg = out_dir / "poster.jpg"
        qc_file = out_dir / "qc.json"
        final_mp4.unlink(missing_ok=True)

        prompt = build_render_prompt(dispatch, evolution_block)
        codex_thread_id, agy_conv_id, last_message, stderr_tail = await self._invoke_cli(
            cli_backend=cli_backend,
            workspace=ws,
            prompt=prompt,
            env=env,
            emit=emit,
            cancel_event=cancel_event,
            codex_thread_id=codex_thread_id,
            agy_conv_id=agy_conv_id,
            requested_model=requested_model,
            reasoning_effort=reasoning_effort,
            timeout_sec=self.config.run_timeout_sec,
        )

        learned_lesson: dict[str, str] | None = None
        await emit("qc", "qc", "运行确定性质量门禁", "校验视频/音频流、分辨率、时长与编码规范", 0.88, None)

        qc = inspect_video_qc(final_mp4, expected_aspect_ratio=dispatch.options.aspect_ratio, env=env)
        if not qc.passed:
            rc, build_log = await self._run_build_fallback(ws, env, emit, cancel_event)
            qc = inspect_video_qc(final_mp4, expected_aspect_ratio=dispatch.options.aspect_ratio, env=env)

            if not qc.passed:
                err_ctx = (
                    f"QC Issues: {'; '.join(qc.issues)}\n"
                    f"Build exit={rc}\n{build_log}\n"
                    f"CLI stderr:\n{stderr_tail}"
                )
                await emit("codex", "status", "触发 Agent 自愈修复", f"自动携带错误轨迹重试 ({cli_backend})：{'; '.join(qc.issues[:3])}", 0.72, None)
                codex_thread_id, agy_conv_id, repair_msg, _ = await self._invoke_cli(
                    cli_backend=cli_backend,
                    workspace=ws,
                    prompt=build_repair_prompt(err_ctx, mode="render"),
                    env=env,
                    emit=emit,
                    cancel_event=cancel_event,
                    codex_thread_id=codex_thread_id,
                    agy_conv_id=agy_conv_id,
                    requested_model=requested_model,
                    reasoning_effort=reasoning_effort,
                    timeout_sec=min(480, self.config.run_timeout_sec),
                )
                if repair_msg:
                    last_message = repair_msg
                qc = inspect_video_qc(final_mp4, expected_aspect_ratio=dispatch.options.aspect_ratio, env=env)
                if qc.passed:
                    learned_lesson = {
                        "category": "engineering",
                        "title": "自动修复渲染异常经验",
                        "instruction": f"避免触发以下编译/渲染问题：{'; '.join(qc.issues) or build_log[-180:]}",
                    }

        if not qc.passed:
            raise RuntimeError(f"成片未通过确定性质量门禁：{'; '.join(qc.issues)}")

        out_dir.mkdir(parents=True, exist_ok=True)
        qc_file.write_text(qc.model_dump_json(indent=2), encoding="utf-8")
        source_bundle = build_source_bundle(ws, out_dir / "source_bundle.json")

        storyboard_path = ws / "storyboard.json"
        sb_final, _ = _validate_storyboard(storyboard_path)
        await emit(
            "qc",
            "qc",
            "质量门禁通过",
            f"{qc.width}x{qc.height} · {qc.duration_sec:.1f}s · {qc.video_codec}/{qc.audio_codec} · {qc.file_size_bytes / (1024*1024):.2f} MB",
            0.93,
            qc.model_dump(),
        )

        summary = last_message.strip() or (
            f"已完成视频制作（{qc.width}x{qc.height}，自然成片时长 {qc.duration_sec:.1f}s）。"
        )
        return EngineResult(
            mode="render",
            video_path=final_mp4,
            poster_path=poster_jpg if poster_jpg.is_file() else None,
            qc_path=qc_file,
            storyboard_path=storyboard_path if storyboard_path.is_file() else None,
            source_bundle_path=source_bundle,
            qc=qc,
            storyboard=sb_final,
            assistant_summary=summary,
            codex_thread_id=codex_thread_id,
            agy_conversation_id=agy_conv_id,
            cli_backend=cli_backend,
            model_used=resolved_model,
            learned_lesson=learned_lesson,
        )
