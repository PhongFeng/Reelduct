"""Subprocess wrapper for Codex CLI (`codex exec --json` and `codex exec resume`)."""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import signal
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from reelduct.agent.engines.base import EmitFn

logger = logging.getLogger("reelduct.codex")

RENDER_PCT_RE = re.compile(r"(\d{1,3})\s*%")


@dataclass
class CodexResult:
    returncode: int
    thread_id: str | None = None
    last_message: str = ""
    stderr_tail: str = ""
    commands_run: list[str] = field(default_factory=list)
    files_changed: list[str] = field(default_factory=list)


def _terminate_process_group(proc: asyncio.subprocess.Process) -> None:
    if proc.returncode is not None:
        return
    try:
        if os.name == "posix":
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
        else:
            proc.terminate()
    except Exception:
        pass


def _kill_process_group(proc: asyncio.subprocess.Process) -> None:
    if proc.returncode is not None:
        return
    try:
        if os.name == "posix":
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        else:
            proc.kill()
    except Exception:
        pass


def parse_codex_json_line(line: str) -> dict[str, Any] | None:
    line = line.strip()
    if not line or not line.startswith("{"):
        return None
    try:
        obj = json.loads(line)
        return obj if isinstance(obj, dict) else None
    except json.JSONDecodeError:
        return None


def _extract_item_summary(event: dict[str, Any]) -> tuple[str | None, str, str, str]:
    """Return (stage_hint, kind, title, detail) for a Codex JSONL event."""
    etype = str(event.get("type") or "")
    if etype == "thread.started":
        tid = event.get("thread_id", "")
        return "codex", "codex", "Codex 会话已启动", f"thread={tid}"

    item = event.get("item") if isinstance(event.get("item"), dict) else {}
    itype = str(item.get("type") or "")

    if etype in ("item.started", "item.updated", "item.completed"):
        if itype == "reasoning":
            text = str(item.get("text") or "").strip()
            if text:
                return "codex", "codex", "Codex 思考", text[:400]
        elif itype == "agent_message":
            text = str(item.get("text") or "").strip()
            if text and etype == "item.completed":
                return "codex", "codex", "Codex 回复", text[:600]
        elif itype == "command_execution":
            cmd = str(item.get("command") or "").strip()
            out = str(item.get("aggregated_output") or "").strip()
            status = str(item.get("status") or "")
            stage = "codex"
            kind = "command"
            if "tts.mjs" in cmd or "/v1/synthesize" in cmd:
                stage, kind = "tts", "tts"
            elif "build_video.mjs" in cmd or "remotion" in cmd or "ffmpeg" in cmd:
                stage, kind = "rendering", "render"
            if etype == "item.started":
                return stage, kind, "执行命令", cmd[:300]
            if etype == "item.completed":
                code = item.get("exit_code")
                tail = out[-500:] if out else ""
                return stage, kind, f"命令完成 (exit={code}, {status})", f"$ {cmd[:180]}\n{tail}".strip()
        elif itype == "file_change":
            changes = item.get("changes") or []
            if isinstance(changes, list) and changes:
                paths = [str(c.get("path", "")) for c in changes if isinstance(c, dict)]
                return "codex", "codex", "修改代码文件", ", ".join(paths[:8])

    if etype == "turn.failed" or etype == "error":
        err = str(event.get("message") or event.get("error") or event)
        return "codex", "error", "Codex 报错", err[:500]

    return None, "log", "", ""


async def run_codex_exec(
    *,
    codex_bin: str,
    workspace: Path,
    prompt: str,
    env: dict[str, str],
    emit: EmitFn,
    cancel_event: asyncio.Event,
    thread_id: str | None = None,
    model: str = "",
    reasoning_effort: str = "",
    timeout_sec: int = 900,
) -> CodexResult:
    """Invoke Codex CLI non-interactively and stream JSONL progress events."""
    model_flags: list[str] = []
    if model.strip():
        model_flags.extend(["-m", model.strip()])
    if reasoning_effort.strip():
        model_flags.extend(["-c", f"model_reasoning_effort={reasoning_effort.strip()}"])

    if thread_id:
        cmd = [
            codex_bin,
            "exec",
            "resume",
            "--json",
            "--skip-git-repo-check",
            "--dangerously-bypass-approvals-and-sandbox",
            *model_flags,
            thread_id,
            "-",
        ]
    else:
        cmd = [
            codex_bin,
            "exec",
            "-C",
            str(workspace),
            "--json",
            "--skip-git-repo-check",
            "--dangerously-bypass-approvals-and-sandbox",
            *model_flags,
            "-",
        ]

    model_label = model.strip() or "default"
    effort_label = f" · effort={reasoning_effort.strip()}" if reasoning_effort.strip() else ""
    await emit(
        "codex",
        "status",
        f"启动 Codex CLI ({model_label}{effort_label})",
        f"工作区: {workspace.name}" + (f" (resume {thread_id[:12]})" if thread_id else ""),
        0.15,
        {"cli_backend": "codex", "model": model_label},
    )

    proc = await asyncio.create_subprocess_exec(
        *cmd,
        cwd=str(workspace),
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env=env,
        start_new_session=(os.name == "posix"),
    )

    assert proc.stdin is not None
    assert proc.stdout is not None
    assert proc.stderr is not None

    proc.stdin.write(prompt.encode("utf-8"))
    await proc.stdin.drain()
    proc.stdin.close()

    result = CodexResult(returncode=-1, thread_id=thread_id)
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
            ev = parse_codex_json_line(text)
            if ev is None:
                await emit("codex", "log", "", text[:400], None, None)
                continue

            etype = str(ev.get("type") or "")
            if etype == "thread.started" and ev.get("thread_id"):
                result.thread_id = str(ev["thread_id"])

            item = ev.get("item") if isinstance(ev.get("item"), dict) else {}
            itype = str(item.get("type") or "")
            if etype == "item.completed":
                if itype == "agent_message" and item.get("text"):
                    result.last_message = str(item["text"]).strip()
                elif itype == "command_execution" and item.get("command"):
                    result.commands_run.append(str(item["command"]))
                elif itype == "file_change":
                    for ch in item.get("changes") or []:
                        if isinstance(ch, dict) and ch.get("path"):
                            result.files_changed.append(str(ch["path"]))

            stage, kind, title, detail = _extract_item_summary(ev)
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
        _terminate_process_group(proc)
        await asyncio.sleep(2.0)
        _kill_process_group(proc)

    stdout_task = asyncio.create_task(_read_stdout())
    stderr_task = asyncio.create_task(_read_stderr())
    cancel_task = asyncio.create_task(_watch_cancel())

    try:
        await asyncio.wait_for(proc.wait(), timeout=timeout_sec)
    except asyncio.TimeoutError:
        _terminate_process_group(proc)
        await asyncio.sleep(2.0)
        _kill_process_group(proc)
        await proc.wait()
        raise TimeoutError(f"Codex CLI timed out after {timeout_sec}s")
    finally:
        cancel_task.cancel()
        await asyncio.gather(stdout_task, stderr_task, return_exceptions=True)

    result.returncode = proc.returncode if proc.returncode is not None else -1
    result.stderr_tail = "\n".join(stderr_lines[-25:])
    if cancel_event.is_set():
        raise asyncio.CancelledError("Cancelled during Codex execution")
    return result
