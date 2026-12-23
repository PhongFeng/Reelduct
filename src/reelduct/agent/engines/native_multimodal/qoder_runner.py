"""Streaming NDJSON runner for Qoder CN CLI (`qoderclicn -p ... -o stream-json`)."""
from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from reelduct.agent.engines.base import EmitFn

_VIDEO_ID_RE = re.compile(r"(?:video_id[\"']?\s*[:=]\s*[\"']?)([a-zA-Z0-9_-]{8,})")
_URL_RE = re.compile(r"https?://[^\s\"'<>)\]]+")


@dataclass
class QoderRunResult:
    session_id: str | None = None
    last_message: str = ""
    returncode: int = 0
    stderr_tail: str = ""
    total_credits: float = 0.0
    tools_available: list[str] = field(default_factory=list)
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    tool_errors: list[str] = field(default_factory=list)
    video_ids: list[str] = field(default_factory=list)
    video_urls: list[str] = field(default_factory=list)
    is_error: bool = False
    error_code: str = ""
    error_message: str = ""


def parse_qoder_json_line(line: str) -> dict[str, Any] | None:
    s = line.strip()
    if not s or not s.startswith("{"):
        return None
    try:
        obj = json.loads(s)
        return obj if isinstance(obj, dict) else None
    except json.JSONDecodeError:
        return None


def _extract_video_hints(blob: str, video_ids: list[str], video_urls: list[str]) -> None:
    for m in _VIDEO_ID_RE.finditer(blob):
        vid = m.group(1)
        if vid not in video_ids:
            video_ids.append(vid)
    for m in _URL_RE.finditer(blob):
        url = m.group(0).rstrip(".,;:\"')")
        low = url.lower()
        if any(bad in low for bad in ("pricing", "docs.", "help.", "login", "billing", "console.")):
            continue
        if any(tok in low for tok in (".mp4", ".mov", ".webm", "oss-", "dashscope-result", "/video/", "video_url")):
            if url not in video_urls:
                video_urls.append(url)


async def run_qoder_exec(
    *,
    qoder_bin: str,
    workspace: Path,
    prompt: str,
    env: dict[str, str],
    emit: EmitFn,
    cancel_event: asyncio.Event,
    session_id: str | None = None,
    model: str = "",
    plugin_dir: Path | None = None,
    allowed_tools: list[str] | None = None,
    disallowed_tools: list[str] | None = None,
    timeout_sec: int = 1200,
    stage_label: str = "scripting",
) -> QoderRunResult:
    """Invoke `qoderclicn` non-interactively with streaming NDJSON telemetry."""
    cmd: list[str] = [
        qoder_bin,
        "-p",
        prompt,
        "-o",
        "stream-json",
        "--permission-mode",
        "bypass_permissions",
        "-w",
        str(workspace),
    ]
    if model.strip():
        cmd.extend(["-m", model.strip()])
    if session_id:
        cmd.extend(["--resume", session_id])
    if plugin_dir and plugin_dir.is_dir():
        cmd.extend(["--plugin-dir", str(plugin_dir)])
    if allowed_tools:
        for t in allowed_tools:
            cmd.extend(["--allowed-tools", t])
    if disallowed_tools:
        for t in disallowed_tools:
            cmd.extend(["--disallowed-tools", t])

    model_label = model.strip() or "Auto"
    await emit(
        stage_label,
        "status",
        f"启动 Qoder CN CLI ({model_label})",
        f"{'续接会话 ' + session_id[:12] if session_id else '创建新会话'} · 工作目录 {workspace.name}",
        0.15 if stage_label == "scripting" else 0.20,
        {"cli_backend": "qoder", "model": model_label},
    )

    proc = await asyncio.create_subprocess_exec(
        *cmd,
        cwd=str(workspace),
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env=env,
    )

    result = QoderRunResult(session_id=session_id)
    stderr_lines: list[str] = []

    async def _drain_stderr() -> None:
        assert proc.stderr is not None
        while True:
            raw = await proc.stderr.readline()
            if not raw:
                break
            txt = raw.decode("utf-8", errors="replace").rstrip()
            if txt:
                stderr_lines.append(txt)
                if len(stderr_lines) > 60:
                    stderr_lines.pop(0)

    async def _watch_cancel() -> None:
        await cancel_event.wait()
        if proc.returncode is None:
            try:
                proc.terminate()
                await asyncio.sleep(2.0)
                if proc.returncode is None:
                    proc.kill()
            except ProcessLookupError:
                pass

    stderr_task = asyncio.create_task(_drain_stderr())
    cancel_task = asyncio.create_task(_watch_cancel())

    step_count = 0
    assert proc.stdout is not None
    try:
        while True:
            try:
                raw_line = await asyncio.wait_for(proc.stdout.readline(), timeout=timeout_sec)
            except asyncio.TimeoutError as exc:
                try:
                    proc.kill()
                except ProcessLookupError:
                    pass
                raise TimeoutError(f"Qoder CN CLI timed out after {timeout_sec}s") from exc

            if not raw_line:
                break
            text_line = raw_line.decode("utf-8", errors="replace").strip()
            ev = parse_qoder_json_line(text_line)
            if not ev:
                continue

            if ev.get("session_id"):
                result.session_id = str(ev["session_id"])

            etype = str(ev.get("type") or "")
            subtype = str(ev.get("subtype") or "")

            if etype == "system" and subtype == "init":
                tools = ev.get("tools") or []
                if isinstance(tools, list):
                    result.tools_available = [str(t) for t in tools]
                ver = str(ev.get("qodercli_version") or "")
                await emit(
                    stage_label,
                    "status",
                    "Qoder 会话就绪",
                    f"CLI {ver} · 模型 {ev.get('model') or model_label}",
                    None,
                    {"session_id": result.session_id, "tools_count": len(result.tools_available)},
                )
                continue

            if etype == "assistant":
                msg = ev.get("message") or {}
                blocks = msg.get("content") if isinstance(msg, dict) else []
                if isinstance(blocks, list):
                    for blk in blocks:
                        if not isinstance(blk, dict):
                            continue
                        btype = str(blk.get("type") or "")
                        if btype == "thinking":
                            thought = str(blk.get("thinking") or "").strip()
                            if thought:
                                await emit(stage_label, "codex", "Qoder 编导思考", thought[:320], None, None)
                        elif btype == "tool_use":
                            step_count += 1
                            tname = str(blk.get("name") or "tool")
                            tinput = blk.get("input") if isinstance(blk.get("input"), dict) else {}
                            result.tool_calls.append({"name": tname, "input": tinput})
                            prog = min(0.84, 0.22 + step_count * 0.05)
                            if tname == "VideoGen":
                                shot_name = str(tinput.get("name") or "shot")
                                vmode = str(tinput.get("mode") or "text_to_video")
                                dur = tinput.get("duration_seconds")
                                vmodel = tinput.get("model") or ""
                                detail = f"{shot_name} · {vmode}"
                                if vmodel:
                                    detail += f" · {vmodel}"
                                if dur:
                                    detail += f" · {dur}s"
                                await emit("rendering", "videogen", "提交原生视频生成 (VideoGen)", detail, prog, {"tool": tname})
                            elif tname == "VideoGenRetrieve":
                                vid = str(tinput.get("video_id") or "")
                                if vid and vid not in result.video_ids:
                                    result.video_ids.append(vid)
                                await emit("rendering", "videogen", "查询视频生成结果", f"video_id: {vid}", prog, {"tool": tname})
                            elif tname == "ImageGen":
                                await emit("rendering", "videogen", "生成一致性参考图 (ImageGen)", str(tinput.get("name") or tinput.get("prompt", ""))[:180], prog, {"tool": tname})
                            elif tname == "Bash":
                                cmd_preview = str(tinput.get("command") or "")[:200]
                                await emit(stage_label, "command", "执行工作区命令", cmd_preview, prog, {"tool": tname})
                            else:
                                await emit(stage_label, "codex", f"调用工具 {tname}", json.dumps(tinput, ensure_ascii=False)[:180], prog, {"tool": tname})
                        elif btype == "text":
                            txt = str(blk.get("text") or "").strip()
                            if txt:
                                result.last_message = txt
                                _extract_video_hints(txt, result.video_ids, result.video_urls)
                continue

            if etype == "user":
                # Tool results are emitted as user messages containing tool_result blocks
                msg = ev.get("message") or {}
                blocks = msg.get("content") if isinstance(msg, dict) else []
                if isinstance(blocks, list):
                    for blk in blocks:
                        if not isinstance(blk, dict):
                            continue
                        if blk.get("type") == "tool_result":
                            raw_content = blk.get("content")
                            blob = raw_content if isinstance(raw_content, str) else json.dumps(raw_content, ensure_ascii=False)
                            is_err_blk = bool(blk.get("is_error")) or blob.lstrip().startswith("Error:") or "HTTP 403" in blob
                            if is_err_blk:
                                result.tool_errors.append(blob[:500])
                                await emit("rendering", "error", "工具调用返回错误", blob[:280], None, None)
                            else:
                                _extract_video_hints(blob, result.video_ids, result.video_urls)
                                if any(k in blob.lower() for k in ("video_id", "http", "mp4", "completed", "succeeded")):
                                    await emit("rendering", "videogen", "收到工具返回", blob[:240], None, None)
                continue

            if etype == "result":
                res_text = str(ev.get("result") or "").strip()
                if res_text:
                    result.last_message = res_text
                    _extract_video_hints(res_text, result.video_ids, result.video_urls)
                result.is_error = bool(ev.get("is_error"))
                result.error_code = str(ev.get("error_code") or "")
                errs = ev.get("errors")
                err_detail = ""
                if isinstance(errs, list) and errs:
                    err_detail = "; ".join(str(x) for x in errs)
                elif ev.get("error_message"):
                    err_detail = str(ev.get("error_message"))
                if err_detail:
                    result.error_message = err_detail[:500]
                try:
                    result.total_credits = float(ev.get("total_credits") or 0.0)
                except (TypeError, ValueError):
                    pass
                await emit(
                    stage_label,
                    "error" if result.is_error else "status",
                    "Qoder 执行阶段完成" if not result.is_error else "Qoder 返回异常",
                    (
                        err_detail[:240]
                        if (result.is_error and err_detail)
                        else (f"credits={result.total_credits:.3f}" if result.total_credits else (res_text[:200] or "done"))
                    ),
                    None,
                    {"credits": result.total_credits, "is_error": result.is_error, "error_code": result.error_code},
                )
    finally:
        cancel_task.cancel()
        await stderr_task
        rc = await proc.wait()
        result.returncode = rc
        result.stderr_tail = "\n".join(stderr_lines[-20:])

    if cancel_event.is_set():
        raise asyncio.CancelledError("Run cancelled during Qoder CN CLI execution")
    return result
