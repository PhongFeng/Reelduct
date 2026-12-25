"""Subprocess wrapper for Google Antigravity CLI (`agy -p --output-format stream-json`)."""
from __future__ import annotations

import asyncio
import json
import os
import re
import signal
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from reelduct.agent.engines.base import EmitFn

RENDER_PCT_RE = re.compile(r"(\d{1,3})\s*%")


@dataclass
class AgyResult:
    returncode: int
    conversation_id: str | None = None
    last_message: str = ""
    stderr_tail: str = ""


def _terminate_pg(proc: asyncio.subprocess.Process) -> None:
    if proc.returncode is not None:
        return
    try:
        if os.name == "posix":
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
        else:
            proc.terminate()
    except Exception:
        pass


def _kill_pg(proc: asyncio.subprocess.Process) -> None:
    if proc.returncode is not None:
        return
    try:
        if os.name == "posix":
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        else:
            proc.kill()
    except Exception:
        pass


def parse_agy_json_line(line: str) -> dict[str, Any] | None:
    line = line.strip()
    if not line or not line.startswith("{"):
        return None
    try:
        obj = json.loads(line)
        return obj if isinstance(obj, dict) else None
    except json.JSONDecodeError:
        return None


def _summarize_agy_event(ev: dict[str, Any]) -> tuple[str | None, str, str, str]:
    etype = str(ev.get("event") or "")
    if etype == "init":
        cid = str(ev.get("conversation_id") or "")
        return "codex", "codex", "Antigravity CLI 会话已启动", f"conversation={cid}"

    if etype == "step_update":
        su = ev.get("step_update") if isinstance(ev.get("step_update"), dict) else {}
        stype = str(su.get("step_type") or "")
        state = str(su.get("state") or "")
        delta = str(su.get("text_delta") or su.get("text") or "").strip()
        tool_name = str(su.get("tool_name") or su.get("name") or "")
        cmd = str(su.get("command") or "")

        if stype == "agent_response" and state == "DONE" and delta:
            return "codex", "codex", "Antigravity 回复", delta[:600]
        if stype in ("thinking", "reasoning") and state == "DONE" and delta:
            return "codex", "codex", "Antigravity 思考", delta[:400]
        if tool_name or cmd or "command" in stype or "tool" in stype:
            summary_body = cmd or delta or tool_name or stype
            stage = "codex"
            kind = "command"
            if "tts.mjs" in summary_body or "/v1/synthesize" in summary_body:
                stage, kind = "tts", "tts"
            elif "build_video.mjs" in summary_body or "remotion" in summary_body or "ffmpeg" in summary_body:
                stage, kind = "rendering", "render"
            return stage, kind, f"工具 {tool_name or stype} ({state or 'run'})", summary_body[:360]

    if etype == "result":
        res = ev.get("result") if isinstance(ev.get("result"), dict) else {}
        status = str(res.get("status") or "")
        if status and status != "SUCCESS":
            err = str(res.get("error") or status)
            return "codex", "error", "Antigravity 执行异常", err[:500]
        usage = res.get("usage") if isinstance(res.get("usage"), dict) else {}
        tok = usage.get("total_tokens")
        return "codex", "codex", "Antigravity 回合完成", (f"status={status} · tokens={tok}" if tok else f"status={status}")

    return None, "log", "", ""


async def run_agy_exec(
    *,
    agy_bin: str,
    workspace: Path,
    prompt: str,
    env: dict[str, str],
    emit: EmitFn,
    cancel_event: asyncio.Event,
    conversation_id: str | None = None,
    model: str = "",
    reasoning_effort: str = "",
    timeout_sec: int = 900,
) -> AgyResult:
    """Invoke Google Antigravity CLI (`agy`) in headless stream-json mode."""
    clean_model = model.strip().split("\t", 1)[0].strip()
    clean_effort = reasoning_effort.strip().lower()
    cmd = [
        agy_bin,
        "-p",
        prompt,
        "--output-format",
        "stream-json",
        "--mode",
        "auto",
        "--no-server",
        "--dangerously-skip-permissions",
        "--disable-slash-commands",
    ]
    if conversation_id:
        cmd.extend(["--conversation", conversation_id])
    if clean_model:
        cmd.extend(["--model", clean_model])
    if clean_effort in ("none", "low", "medium", "high", "xhigh", "max"):
        cmd.extend(["--effort", clean_effort])

    model_label = clean_model or "default"
    effort_label = f" · effort={clean_effort}" if clean_effort else ""
    await emit(
        "codex",
        "status",
        f"启动 Antigravity CLI ({model_label}{effort_label})",
        f"工作区: {workspace.name}" + (f" (conversation {conversation_id[:12]})" if conversation_id else ""),
        0.15,
        {"cli_backend": "antigravity", "model": model_label},
    )

    proc = await asyncio.create_subprocess_exec(
        *cmd,
        cwd=str(workspace),
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env=env,
        start_new_session=(os.name == "posix"),
    )
    assert proc.stdout is not None
    assert proc.stderr is not None

    result = AgyResult(returncode=-1, conversation_id=conversation_id)
    stderr_lines: list[str] = []
    progress_val = 0.18

    async def _read_stdout() -> None:
        nonlocal progress_val
        while True:
            raw = await proc.stdout.readline()  # type: ignore[union-attr]
            if not raw:
                break
            text = raw.decode("utf-8", errors="replace").strip()
            if not text:
                continue
            ev = parse_agy_json_line(text)
            if ev is None:
                await emit("codex", "log", "", text[:400], None, None)
                continue

            etype = str(ev.get("event") or "")
            if ev.get("conversation_id"):
                result.conversation_id = str(ev["conversation_id"])
            if etype == "result" and isinstance(ev.get("result"), dict):
                res_obj = ev["result"]
                if res_obj.get("conversation_id"):
                    result.conversation_id = str(res_obj["conversation_id"])
                if res_obj.get("response"):
                    result.last_message = str(res_obj["response"]).strip()
            elif etype == "step_update" and isinstance(ev.get("step_update"), dict):
                su = ev["step_update"]
                if su.get("conversation_id"):
                    result.conversation_id = str(su["conversation_id"])
                if su.get("step_type") == "agent_response" and su.get("state") == "DONE" and su.get("text_delta"):
                    result.last_message = str(su["text_delta"]).strip()

            stage, kind, title, detail = _summarize_agy_event(ev)
            if stage:
                if stage == "tts":
                    progress_val = max(progress_val, 0.45)
                elif stage == "rendering":
                    progress_val = max(progress_val, 0.68)
                    m = RENDER_PCT_RE.search(detail)
                    if m:
                        pct = min(100, int(m.group(1)))
                        progress_val = max(progress_val, 0.65 + 0.22 * (pct / 100.0))
                else:
                    progress_val = min(0.62, progress_val + 0.03)
                await emit(stage, kind, title, detail, round(progress_val, 3), None)

    async def _read_stderr() -> None:
        while True:
            raw = await proc.stderr.readline()  # type: ignore[union-attr]
            if not raw:
                break
            line = raw.decode("utf-8", errors="replace").rstrip()
            if line:
                stderr_lines.append(line)
                if len(stderr_lines) > 80:
                    stderr_lines.pop(0)

    async def _watch_cancel() -> None:
        await cancel_event.wait()
        _terminate_pg(proc)
        await asyncio.sleep(2.0)
        _kill_pg(proc)

    stdout_task = asyncio.create_task(_read_stdout())
    stderr_task = asyncio.create_task(_read_stderr())
    cancel_task = asyncio.create_task(_watch_cancel())

    try:
        await asyncio.wait_for(proc.wait(), timeout=timeout_sec)
    except asyncio.TimeoutError:
        _terminate_pg(proc)
        await asyncio.sleep(2.0)
        _kill_pg(proc)
        await proc.wait()
        raise TimeoutError(f"Antigravity CLI timed out after {timeout_sec}s")
    finally:
        cancel_task.cancel()
        await asyncio.gather(stdout_task, stderr_task, return_exceptions=True)

    result.returncode = proc.returncode if proc.returncode is not None else -1
    result.stderr_tail = "\n".join(stderr_lines[-25:])
    if cancel_event.is_set():
        raise asyncio.CancelledError("Cancelled during Antigravity CLI execution")
    return result
