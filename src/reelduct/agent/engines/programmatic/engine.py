"""Programmatic Code Video Engine (Paradigm #4): workspace -> Codex CLI -> QC -> self-heal -> output."""
from __future__ import annotations

import asyncio
import json
import os
import shutil
from pathlib import Path

from reelduct.agent.config import AgentConfig
from reelduct.agent.engines.base import EmitFn, EngineResult, VideoEngine
from reelduct.agent.engines.programmatic.agy_runner import run_agy_exec
from reelduct.agent.engines.programmatic.codex_runner import run_codex_exec
from reelduct.agent.engines.programmatic.prompts import build_codex_prompt, build_repair_prompt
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
            # Symlink pre-warmed node_modules for sub-second workspace creation.
            base_nm = self.config.remotion_base_dir / "node_modules"
            ws_nm = ws / "node_modules"
            if base_nm.is_dir() and not ws_nm.exists():
                os.symlink(base_nm, ws_nm)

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
            "targetDurationSec": dispatch.options.target_duration_sec,
        }
        (ws / "project.config.json").write_text(
            json.dumps(proj_cfg, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return ws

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
                if any(tok in line for tok in ("[tts]", "[build]", "Rendered", "Error", "error")):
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
        await emit("preparing", "status", "初始化隔离 Remotion 工程", f"项目 {dispatch.project_id}", 0.08, None)
        ws = self._prepare_workspace(dispatch)

        # Clean stale final output before new build so we never falsely accept an older version.
        out_dir = ws / "out"
        final_mp4 = out_dir / "final.mp4"
        poster_jpg = out_dir / "poster.jpg"
        qc_file = out_dir / "qc.json"
        final_mp4.unlink(missing_ok=True)

        evolution_block = self.memory.render_prompt_section(dispatch.evolution_rules)
        prompt = build_codex_prompt(dispatch, evolution_block)

        cli_backend = dispatch.options.cli_backend or "codex"
        requested_model = (dispatch.options.model or "").strip()
        reasoning_effort = (dispatch.options.reasoning_effort or "medium").strip()

        codex_thread_id = dispatch.codex_thread_id if dispatch.is_followup else None
        agy_conv_id = dispatch.agy_conversation_id if dispatch.is_followup else None
        last_message = ""
        stderr_tail = ""
        resolved_model = requested_model

        if cli_backend == "antigravity":
            resolved_model = requested_model or "agy-default"
            agy_res = await run_agy_exec(
                agy_bin=self.config.agy_bin,
                workspace=ws,
                prompt=prompt,
                env=env,
                emit=emit,
                cancel_event=cancel_event,
                conversation_id=agy_conv_id,
                model=requested_model,
                reasoning_effort=reasoning_effort,
                timeout_sec=self.config.run_timeout_sec,
            )
            agy_conv_id = agy_res.conversation_id or agy_conv_id
            last_message = agy_res.last_message
            stderr_tail = agy_res.stderr_tail
        else:
            resolved_model = requested_model or _read_codex_default_model() or "codex-default"
            codex_res = await run_codex_exec(
                codex_bin=self.config.codex_bin,
                workspace=ws,
                prompt=prompt,
                env=env,
                emit=emit,
                cancel_event=cancel_event,
                thread_id=codex_thread_id,
                model=requested_model,
                reasoning_effort=reasoning_effort,
                timeout_sec=self.config.run_timeout_sec,
            )
            codex_thread_id = codex_res.thread_id or codex_thread_id
            last_message = codex_res.last_message
            stderr_tail = codex_res.stderr_tail

        learned_lesson: dict[str, str] | None = None
        await emit("qc", "qc", "运行确定性质量门禁", "校验视频/音频流、分辨率、时长与编码规范", 0.88, None)

        qc = inspect_video_qc(final_mp4, expected_aspect_ratio=dispatch.options.aspect_ratio, env=env)
        if not qc.passed:
            # Step 1: If final.mp4 wasn't rendered yet, try running build_video.mjs once.
            rc, build_log = await self._run_build_fallback(ws, env, emit, cancel_event)
            qc = inspect_video_qc(final_mp4, expected_aspect_ratio=dispatch.options.aspect_ratio, env=env)

            # Step 2: If still failing, trigger one self-healing CLI resume turn!
            if not qc.passed:
                err_ctx = (
                    f"QC Issues: {'; '.join(qc.issues)}\n"
                    f"Build exit={rc}\n{build_log}\n"
                    f"CLI stderr:\n{stderr_tail}"
                )
                await emit("codex", "status", "触发 Agent 自愈修复", f"自动携带错误轨迹重试 ({cli_backend})：{'; '.join(qc.issues[:3])}", 0.72, None)
                if cli_backend == "antigravity":
                    repair_agy = await run_agy_exec(
                        agy_bin=self.config.agy_bin,
                        workspace=ws,
                        prompt=build_repair_prompt(err_ctx),
                        env=env,
                        emit=emit,
                        cancel_event=cancel_event,
                        conversation_id=agy_conv_id,
                        model=requested_model,
                        reasoning_effort=reasoning_effort,
                        timeout_sec=min(480, self.config.run_timeout_sec),
                    )
                    agy_conv_id = repair_agy.conversation_id or agy_conv_id
                    if repair_agy.last_message:
                        last_message = repair_agy.last_message
                else:
                    repair_res = await run_codex_exec(
                        codex_bin=self.config.codex_bin,
                        workspace=ws,
                        prompt=build_repair_prompt(err_ctx),
                        env=env,
                        emit=emit,
                        cancel_event=cancel_event,
                        thread_id=codex_thread_id,
                        model=requested_model,
                        reasoning_effort=reasoning_effort,
                        timeout_sec=min(480, self.config.run_timeout_sec),
                    )
                    codex_thread_id = repair_res.thread_id or codex_thread_id
                    if repair_res.last_message:
                        last_message = repair_res.last_message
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
        await emit(
            "qc",
            "qc",
            "质量门禁通过",
            f"{qc.width}x{qc.height} · {qc.duration_sec:.1f}s · {qc.video_codec}/{qc.audio_codec} · {qc.file_size_bytes / (1024*1024):.2f} MB",
            0.93,
            qc.model_dump(),
        )

        summary = last_message.strip() or (
            f"已完成代码程序化视频生成（{qc.width}x{qc.height}，时长 {qc.duration_sec:.1f}s，模型 {cli_backend}:{resolved_model}）。"
        )
        return EngineResult(
            video_path=final_mp4,
            poster_path=poster_jpg if poster_jpg.is_file() else None,
            qc_path=qc_file,
            storyboard_path=storyboard_path if storyboard_path.is_file() else None,
            source_bundle_path=source_bundle,
            qc=qc,
            assistant_summary=summary,
            codex_thread_id=codex_thread_id,
            agy_conversation_id=agy_conv_id,
            cli_backend=cli_backend,
            model_used=resolved_model,
            learned_lesson=learned_lesson,
        )
