"""Pluggable Director Agent CLI adapters with isolated per-run MCP server injection.

Supports:
- Codex CLI (default, `gpt-6.3-astra`, native `image_generation` + `view_image`, per-run `-c mcp_servers...`)
- Antigravity CLI (`agy`, workspace-isolated `--settings`)
- Qoder CN CLI (`qoderclicn`, workspace-isolated `--mcp-config`)
- Declarative custom MCP Agent CLIs via `~/Reelduct/orchestrator_clis.json` (e.g. Claude Code, OpenCode)
"""
from __future__ import annotations

import asyncio
import json
import os
import shutil
import signal
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from reelduct.agent.config import AgentConfig
from reelduct.agent.engines.base import EmitFn
from reelduct.agent.engines.programmatic.agy_runner import parse_agy_json_line
from reelduct.agent.engines.programmatic.codex_runner import parse_codex_json_line
from reelduct.core.models import CliBackendInfo, CliModelOption


@dataclass
class McpServerSpec:
    name: str
    command: str
    args: list[str]
    env: dict[str, str] = field(default_factory=dict)


@dataclass
class OrchestratorCliResult:
    returncode: int
    cli_backend: str
    model_used: str = ""
    codex_thread_id: str | None = None
    agy_conversation_id: str | None = None
    qoder_session_id: str | None = None
    last_message: str = ""
    stderr_tail: str = ""


def _toml_str(val: str) -> str:
    return json.dumps(val, ensure_ascii=False)


def _toml_str_list(vals: list[str]) -> str:
    return "[" + ", ".join(_toml_str(v) for v in vals) + "]"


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


def load_custom_orchestrator_clis(agent_home: Path, env: dict[str, str]) -> tuple[list[dict[str, Any]], list[CliBackendInfo]]:
    """Load optional custom MCP Agent CLIs from `~/Reelduct/orchestrator_clis.json`."""
    cfg_path = agent_home / "orchestrator_clis.json"
    if not cfg_path.is_file():
        return [], []
    try:
        raw = json.loads(cfg_path.read_text(encoding="utf-8"))
    except Exception:
        return [], []
    entries = raw if isinstance(raw, list) else (raw.get("clis") if isinstance(raw, dict) else [])
    if not isinstance(entries, list):
        return [], []

    specs: list[dict[str, Any]] = []
    infos: list[CliBackendInfo] = []
    for item in entries:
        if not isinstance(item, dict):
            continue
        cid = str(item.get("id") or "").strip()
        binary = str(item.get("binary") or "").strip()
        if not cid or not binary or cid in ("codex", "antigravity", "qoder"):
            continue
        resolved = binary if Path(binary).is_file() else shutil.which(binary, path=env.get("PATH"))
        available = bool(resolved)
        models_raw = item.get("models") or []
        models = [
            CliModelOption(
                id=str(m.get("id") if isinstance(m, dict) else m),
                label=str((m.get("label") or m.get("id")) if isinstance(m, dict) else m),
            )
            for m in models_raw
            if (isinstance(m, dict) and m.get("id")) or isinstance(m, str)
        ]
        default_model = str(item.get("default_model") or (models[0].id if models else ""))
        specs.append({**item, "_resolved_bin": resolved or binary})
        infos.append(
            CliBackendInfo(
                id=cid,
                label=str(item.get("label") or cid),
                available=available,
                authenticated=available,
                version=str(item.get("version") or "custom"),
                default_model=default_model,
                models=models,
                hint="" if available else f"未找到自定义 CLI 可执行文件: {binary}",
            )
        )
    return specs, infos


def build_codex_mcp_flags(mcp_spec: McpServerSpec | None) -> list[str]:
    """Generate per-invocation Codex CLI `-c` overrides without mutating `~/.codex/config.toml`."""
    if not mcp_spec:
        return []
    prefix = f"mcp_servers.{mcp_spec.name}"
    flags = [
        "--disable",
        "mcp_lazy_stdio_startup",
        "-c",
        "mcp_optional_startup_grace_ms=0",
        "-c",
        f"{prefix}.command={_toml_str(mcp_spec.command)}",
        "-c",
        f"{prefix}.args={_toml_str_list(mcp_spec.args)}",
        "-c",
        f"{prefix}.required=true",
        "-c",
        f"{prefix}.startup_timeout_sec=30",
        "-c",
        f"{prefix}.tool_timeout_sec=1800",
    ]
    return flags


def write_agy_mcp_plugin(workspace: Path, mcp_spec: McpServerSpec | None) -> Path | None:
    """Stage or remove a workspace-scoped native Antigravity plugin exposing `mcp_spec` via `.agents/plugins/reelduct_mcp/`."""
    plugin_dir = workspace / ".agents" / "plugins" / "reelduct_mcp"
    if not mcp_spec:
        if plugin_dir.exists():
            shutil.rmtree(plugin_dir, ignore_errors=True)
        return None
    plugin_dir.mkdir(parents=True, exist_ok=True)
    (plugin_dir / "plugin.json").write_text(
        json.dumps({"name": "reelduct_mcp"}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    server_entry: dict[str, Any] = {
        "command": mcp_spec.command,
        "args": list(mcp_spec.args),
    }
    if mcp_spec.env:
        server_entry["env"] = dict(mcp_spec.env)
    cfg_path = plugin_dir / "mcp_config.json"
    cfg_path.write_text(
        json.dumps({"mcpServers": {mcp_spec.name: server_entry}}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return cfg_path


def write_mcp_json_config(dest_path: Path, mcp_spec: McpServerSpec) -> Path:
    """Write standard `{\"mcpServers\": {...}}` JSON for Qoder / custom CLIs."""
    server_entry: dict[str, Any] = {
        "command": mcp_spec.command,
        "args": list(mcp_spec.args),
    }
    if mcp_spec.env:
        server_entry["env"] = dict(mcp_spec.env)
    payload = {"mcpServers": {mcp_spec.name: server_entry}}
    dest_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return dest_path


def default_mcp_server_spec(workspace: Path, socket_path: Path | None) -> McpServerSpec:
    args = ["-m", "reelduct.cli", "blender-mcp", "--workspace", str(workspace)]
    if socket_path is not None:
        args.extend(["--socket", str(socket_path)])
    return McpServerSpec(
        name="reelduct_blender",
        command=sys.executable,
        args=args,
    )


async def _safe_readline(stream: asyncio.StreamReader) -> bytes:
    """Read one newline-delimited line safely without dying on oversized MCP ImageContent JSONL."""
    try:
        return await stream.readline()
    except ValueError:
        # Drain chunks until newline or EOF so the child process stdout pipe never stalls
        chunks: list[bytes] = []
        while True:
            chunk = await stream.read(65536)
            if not chunk:
                break
            if b"\n" in chunk:
                head, _ = chunk.split(b"\n", 1)
                chunks.append(head)
                break
            chunks.append(chunk)
        return b"".join(chunks) + b"\n"


def _summarize_codex_orchestration_event(ev: dict[str, Any]) -> tuple[str | None, str, str, str]:
    etype = str(ev.get("type") or "")
    if etype == "thread.started":
        return "codex", "codex", "Codex 导演会话已启动", f"thread={ev.get('thread_id', '')}"

    item = ev.get("item") if isinstance(ev.get("item"), dict) else {}
    itype = str(item.get("type") or "")

    if etype in ("item.started", "item.updated", "item.completed"):
        if itype == "reasoning":
            text = str(item.get("text") or "").strip()
            if text:
                return "codex", "codex", "导演思考", text[:420]
        elif itype == "agent_message":
            text = str(item.get("text") or "").strip()
            if text and etype == "item.completed":
                return "codex", "codex", "导演阶段汇报", text[:650]
        elif itype == "mcp_tool_call":
            tool = str(item.get("tool") or item.get("name") or "mcp_tool")
            server = str(item.get("server") or "reelduct_mcp")
            status = str(item.get("status") or "")
            stage = "editing" if "video_edit" in server else ("avatar" if "digital_human" in server else "modeling")
            if "narration" in tool or "dub" in tool or "synthesize_and_align" in tool:
                stage = "tts"
            elif "download" in tool:
                stage = "downloading"
            elif "transcribe" in tool or "storyboard_sheet" in tool or "workspace_state" in tool:
                stage = "analyzing"
            elif "bake_performance" in tool or "lipsync_contact_sheet" in tool:
                stage = "baking"
            elif "avatar" in tool:
                stage = "avatar"
            elif "compare_before_after" in tool or "finalize" in tool:
                stage = "qc"
            elif "concept" in tool:
                stage = "concept"
            elif "contact_sheet" in tool or "rig" in tool:
                stage = "animation"
            elif "render_and_compose" in tool:
                stage = "rendering"
            elif "preview" in tool or "polyhaven" in tool:
                stage = "modeling"
            if etype == "item.started":
                return stage, "mcp", f"MCP 调用 · {tool}", f"server={server}"
            if etype == "item.completed":
                err = item.get("error")
                if err:
                    return stage, "error", f"MCP 异常 · {tool}", str(err)[:360]
                return stage, "mcp", f"MCP 完成 · {tool} ({status or 'ok'})", f"server={server}"
        elif itype in ("image_generation", "image_generation_call") or "image" in itype:
            if etype == "item.started":
                return "concept", "concept", "Codex 原生概念生图", "正在调用 Codex 内置 image_generation 生成 3D 概念参考图..."
            if etype == "item.completed":
                return "concept", "concept", "Codex 概念图已生成", str(item.get("revised_prompt") or item.get("result") or "概念图就绪")[:320]
        elif itype == "command_execution":
            cmd = str(item.get("command") or "").strip()
            out = str(item.get("aggregated_output") or "").strip()
            if etype == "item.started":
                return "codex", "command", "执行本地命令", cmd[:280]
            if etype == "item.completed":
                code = item.get("exit_code")
                return "codex", "command", f"命令完成 (exit={code})", f"$ {cmd[:140]}\n{out[-320:]}".strip()
        elif itype == "file_change":
            changes = item.get("changes") or []
            if isinstance(changes, list) and changes:
                paths = [str(c.get("path", "")) for c in changes if isinstance(c, dict)]
                return "codex", "codex", "写入工作区文件", ", ".join(paths[:8])

    if etype in ("turn.failed", "error"):
        err = str(event_err := (ev.get("message") or ev.get("error") or ev))
        return "codex", "error", "Codex 执行报错", err[:500]
    return None, "log", "", ""


async def run_orchestrator_cli(
    *,
    config: AgentConfig,
    cli_backend: str,
    workspace: Path,
    prompt: str,
    env: dict[str, str],
    emit: EmitFn,
    cancel_event: asyncio.Event,
    mcp_spec: McpServerSpec | None = None,
    model: str = "",
    reasoning_effort: str = "",
    codex_thread_id: str | None = None,
    agy_conversation_id: str | None = None,
    qoder_session_id: str | None = None,
    timeout_sec: int = 1800,
    images: list[Path] | None = None,
    role_label: str = "3D 总导演",
) -> OrchestratorCliResult:
    """Invoke the selected Director Agent CLI with isolated MCP server injection."""
    backend = (cli_backend or "codex").strip() or "codex"
    run_env = dict(env)
    if mcp_spec and mcp_spec.env:
        run_env.update(mcp_spec.env)

    if backend == "codex":
        return await _run_codex_orchestrator(
            codex_bin=config.codex_bin,
            workspace=workspace,
            prompt=prompt,
            env=run_env,
            emit=emit,
            cancel_event=cancel_event,
            mcp_spec=mcp_spec,
            model=model,
            reasoning_effort=reasoning_effort,
            thread_id=codex_thread_id,
            timeout_sec=timeout_sec,
            images=images,
            role_label=role_label,
        )
    if backend == "antigravity":
        return await _run_agy_orchestrator(
            agy_bin=config.agy_bin,
            workspace=workspace,
            prompt=prompt,
            env=run_env,
            emit=emit,
            cancel_event=cancel_event,
            mcp_spec=mcp_spec,
            model=model,
            reasoning_effort=reasoning_effort,
            conversation_id=agy_conversation_id,
            timeout_sec=timeout_sec,
            role_label=role_label,
        )
    if backend == "qoder":
        return await _run_qoder_orchestrator(
            qoder_bin=config.qoder_bin,
            workspace=workspace,
            prompt=prompt,
            env=run_env,
            emit=emit,
            cancel_event=cancel_event,
            mcp_spec=mcp_spec,
            model=model,
            session_id=qoder_session_id,
            timeout_sec=timeout_sec,
            role_label=role_label,
        )

    # Custom registered CLI from ~/Reelduct/orchestrator_clis.json
    custom_specs, _ = load_custom_orchestrator_clis(config.agent_home, run_env)
    matched = next((s for s in custom_specs if str(s.get("id")) == backend), None)
    if not matched:
        raise RuntimeError(f"未识别的导演 CLI 后端: {backend}")
    return await _run_custom_orchestrator(
        spec=matched,
        workspace=workspace,
        prompt=prompt,
        env=run_env,
        emit=emit,
        cancel_event=cancel_event,
        mcp_spec=mcp_spec,
        model=model,
        timeout_sec=timeout_sec,
    )


async def _run_codex_orchestrator(
    *,
    codex_bin: str,
    workspace: Path,
    prompt: str,
    env: dict[str, str],
    emit: EmitFn,
    cancel_event: asyncio.Event,
    mcp_spec: McpServerSpec | None,
    model: str,
    reasoning_effort: str,
    thread_id: str | None,
    timeout_sec: int,
    images: list[Path] | None = None,
    role_label: str = "3D 总导演",
) -> OrchestratorCliResult:
    flags: list[str] = []
    if model.strip():
        flags.extend(["-m", model.strip()])
    if reasoning_effort.strip():
        flags.extend(["--effort", reasoning_effort.strip()])
    for img in images or []:
        if Path(img).is_file():
            flags.extend(["-i", str(Path(img).resolve())])
    flags.extend(build_codex_mcp_flags(mcp_spec))

    if thread_id:
        cmd = [
            codex_bin,
            "exec",
            "resume",
            "--json",
            "--skip-git-repo-check",
            "--dangerously-bypass-approvals-and-sandbox",
            *flags,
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
            "--trust",
            *flags,
            "-",
        ]

    model_label = model.strip() or "default"
    mcp_note = f" · 已挂载 {mcp_spec.name} MCP" if mcp_spec else " · 蓝图策划模式"
    await emit(
        "codex",
        "status",
        f"启动 Codex {role_label} ({model_label})",
        f"工作区: {workspace.name}{mcp_note}",
        0.10,
        {"cli_backend": "codex", "model": model_label},
    )

    proc = await asyncio.create_subprocess_exec(
        *cmd,
        cwd=str(workspace),
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env=env,
        limit=32 * 1024 * 1024,
        start_new_session=(os.name == "posix"),
    )
    assert proc.stdin and proc.stdout and proc.stderr
    proc.stdin.write(prompt.encode("utf-8"))
    await proc.stdin.drain()
    proc.stdin.close()

    res = OrchestratorCliResult(returncode=-1, cli_backend="codex", model_used=model.strip(), codex_thread_id=thread_id)
    stderr_lines: list[str] = []
    codex_errors: list[str] = []

    async def _read_stdout() -> None:
        while True:
            raw = await _safe_readline(proc.stdout)  # type: ignore[arg-type]
            if not raw:
                break
            line = raw.decode("utf-8", errors="replace").strip()
            if not line:
                continue
            ev = parse_codex_json_line(line)
            if ev is None:
                continue
            if ev.get("type") == "thread.started" and ev.get("thread_id"):
                res.codex_thread_id = str(ev["thread_id"])
            if ev.get("type") in ("turn.failed", "error"):
                err_txt = str(ev.get("message") or ev.get("error") or "")
                if err_txt and "reconnecting" not in err_txt.lower():
                    codex_errors.append(err_txt)
            item = ev.get("item") if isinstance(ev.get("item"), dict) else {}
            if ev.get("type") == "item.completed" and item.get("type") == "agent_message" and item.get("text"):
                res.last_message = str(item["text"]).strip()
            stage, kind, title, detail = _summarize_codex_orchestration_event(ev)
            if stage:
                await emit(stage, kind, title, detail, None, None)

    async def _read_stderr() -> None:
        while True:
            raw = await proc.stderr.readline()  # type: ignore[union-attr]
            if not raw:
                break
            line = raw.decode("utf-8", errors="replace").rstrip()
            if line:
                stderr_lines.append(line)
                if len(stderr_lines) > 100:
                    stderr_lines.pop(0)

    async def _watch_cancel() -> None:
        await cancel_event.wait()
        _terminate_pg(proc)
        await asyncio.sleep(2.0)
        _kill_pg(proc)

    t_out = asyncio.create_task(_read_stdout())
    t_err = asyncio.create_task(_read_stderr())
    t_can = asyncio.create_task(_watch_cancel())
    try:
        await asyncio.wait_for(proc.wait(), timeout=timeout_sec)
    except asyncio.TimeoutError:
        _terminate_pg(proc)
        await asyncio.sleep(2.0)
        _kill_pg(proc)
        await proc.wait()
        raise TimeoutError(f"Codex 3D 导演超时 ({timeout_sec}s)")
    finally:
        t_can.cancel()
        await asyncio.gather(t_out, t_err, return_exceptions=True)

    res.returncode = proc.returncode if proc.returncode is not None else -1
    raw_err = " | ".join(dict.fromkeys(codex_errors)) or "\n".join(stderr_lines[-30:])
    low_err = raw_err.lower()
    if res.returncode != 0 and any(tok in low_err for tok in ("usage_limit", "quota", "rate_limit", "429", "limit reached", "credit")):
        res.stderr_tail = f"Codex 额度不足或触发限流（可在界面一键切换 Antigravity CLI 重试）：{raw_err}"
    else:
        res.stderr_tail = raw_err
    if cancel_event.is_set():
        raise asyncio.CancelledError("Cancelled during Codex 3D orchestration")
    return res


async def _run_agy_orchestrator(
    *,
    agy_bin: str,
    workspace: Path,
    prompt: str,
    env: dict[str, str],
    emit: EmitFn,
    cancel_event: asyncio.Event,
    mcp_spec: McpServerSpec | None,
    model: str,
    reasoning_effort: str,
    conversation_id: str | None,
    timeout_sec: int,
    role_label: str = "3D 导演",
) -> OrchestratorCliResult:
    # Stage workspace-isolated native Antigravity plugin (`.agents/plugins/reelduct_mcp/`) instead of invalid `--settings mcpServers`
    write_agy_mcp_plugin(workspace, mcp_spec)
    clean_model = model.strip().split("\t", 1)[0].strip()
    clean_effort = reasoning_effort.strip().lower()
    model_embeds_effort = any(clean_model.lower().endswith(sfx) for sfx in ("-none", "-low", "-medium", "-high", "-xhigh", "-max"))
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
    if clean_effort in ("none", "low", "medium", "high", "xhigh", "max") and not model_embeds_effort:
        cmd.extend(["--effort", clean_effort])

    await emit(
        "codex",
        "status",
        f"启动 Antigravity {role_label} ({clean_model or 'default'})",
        f"工作区: {workspace.name}" + (f" · 已挂载 {mcp_spec.name} MCP" if mcp_spec else " · 蓝图策划模式"),
        0.10,
        {"cli_backend": "antigravity", "model": clean_model or "default"},
    )

    proc = await asyncio.create_subprocess_exec(
        *cmd,
        cwd=str(workspace),
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env=env,
        limit=32 * 1024 * 1024,
        start_new_session=(os.name == "posix"),
    )
    assert proc.stdout and proc.stderr
    res = OrchestratorCliResult(
        returncode=-1,
        cli_backend="antigravity",
        model_used=model.strip(),
        agy_conversation_id=conversation_id,
    )
    stderr_lines: list[str] = []
    agy_errors: list[str] = []
    raw_stdout_lines: list[str] = []
    stream_is_error = False

    async def _read_stdout() -> None:
        nonlocal stream_is_error
        while True:
            raw = await _safe_readline(proc.stdout)  # type: ignore[arg-type]
            if not raw:
                break
            line = raw.decode("utf-8", errors="replace").strip()
            ev = parse_agy_json_line(line)
            if not ev:
                if line:
                    raw_stdout_lines.append(line)
                    if len(raw_stdout_lines) > 40:
                        raw_stdout_lines.pop(0)
                continue
            if ev.get("conversation_id"):
                res.agy_conversation_id = str(ev["conversation_id"])
            etype = str(ev.get("event") or "")
            if etype == "result" and isinstance(ev.get("result"), dict):
                r_obj = ev["result"]
                if r_obj.get("conversation_id"):
                    res.agy_conversation_id = str(r_obj["conversation_id"])
                if str(r_obj.get("status") or "").upper() == "ERROR" or r_obj.get("error"):
                    stream_is_error = True
                    if r_obj.get("error"):
                        agy_errors.append(str(r_obj["error"]))
                if r_obj.get("response"):
                    res.last_message = str(r_obj["response"]).strip()
            elif etype == "step_update" and isinstance(ev.get("step_update"), dict):
                su = ev["step_update"]
                stype = str(su.get("step_type") or "")
                state = str(su.get("state") or "")
                delta = str(su.get("text_delta") or su.get("text") or "").strip()
                tname = str(su.get("tool_name") or su.get("name") or "")
                if stype == "agent_response" and state == "DONE" and delta:
                    res.last_message = delta
                    await emit("codex", "codex", "Antigravity 导演汇报", delta[:500], None, None)
                elif tname:
                    is_mcp = any(k in tname for k in ("blender", "dh_", "ve_", "reelduct"))
                    await emit("modeling", "mcp" if is_mcp else "command", f"工具 {tname} ({state})", delta[:280], None, None)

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

    t_out = asyncio.create_task(_read_stdout())
    t_err = asyncio.create_task(_read_stderr())
    t_can = asyncio.create_task(_watch_cancel())
    try:
        await asyncio.wait_for(proc.wait(), timeout=timeout_sec)
    except asyncio.TimeoutError:
        _terminate_pg(proc)
        await asyncio.sleep(2.0)
        _kill_pg(proc)
        await proc.wait()
        raise TimeoutError(f"Antigravity 3D 导演超时 ({timeout_sec}s)")
    finally:
        t_can.cancel()
        await asyncio.gather(t_out, t_err, return_exceptions=True)

    res.returncode = proc.returncode if proc.returncode is not None else -1
    if stream_is_error and res.returncode == 0:
        res.returncode = 1
    if agy_errors:
        res.stderr_tail = " | ".join(dict.fromkeys(agy_errors))
    elif stderr_lines:
        res.stderr_tail = "\n".join(stderr_lines[-25:])
    elif raw_stdout_lines and res.returncode != 0:
        res.stderr_tail = "\n".join(raw_stdout_lines[-20:])
    else:
        res.stderr_tail = ""
    if cancel_event.is_set():
        raise asyncio.CancelledError("Cancelled during Antigravity 3D orchestration")
    return res


async def _run_qoder_orchestrator(
    *,
    qoder_bin: str,
    workspace: Path,
    prompt: str,
    env: dict[str, str],
    emit: EmitFn,
    cancel_event: asyncio.Event,
    mcp_spec: McpServerSpec | None,
    model: str,
    session_id: str | None,
    timeout_sec: int,
    role_label: str = "3D 导演",
) -> OrchestratorCliResult:
    cmd = [
        qoder_bin,
        "-p",
        prompt,
        "-w",
        str(workspace),
        "-o",
        "stream-json",
        "--permission-mode",
        "bypass_permissions",
    ]
    if mcp_spec:
        cfg_file = write_mcp_json_config(workspace / ".qoder_mcp.json", mcp_spec)
        cmd.extend(["--mcp-config", str(cfg_file)])
    if model.strip():
        cmd.extend(["--model", model.strip()])
    if session_id:
        cmd.extend(["-r", session_id])

    await emit(
        "codex",
        "status",
        f"启动 Qoder CN {role_label} ({model.strip() or 'Qwen4-Max'})",
        f"工作区: {workspace.name}" + (f" · 已挂载 {mcp_spec.name} MCP" if mcp_spec else " · 蓝图策划模式"),
        0.10,
        {"cli_backend": "qoder", "model": model.strip() or "Qwen4-Max"},
    )

    proc = await asyncio.create_subprocess_exec(
        *cmd,
        cwd=str(workspace),
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env=env,
        limit=32 * 1024 * 1024,
        start_new_session=(os.name == "posix"),
    )
    assert proc.stdout and proc.stderr
    res = OrchestratorCliResult(
        returncode=-1,
        cli_backend="qoder",
        model_used=model.strip(),
        qoder_session_id=session_id,
    )
    stderr_lines: list[str] = []
    json_errors: list[str] = []
    stream_is_error = False

    async def _read_stdout() -> None:
        nonlocal stream_is_error
        while True:
            raw = await _safe_readline(proc.stdout)  # type: ignore[arg-type]
            if not raw:
                break
            text = raw.decode("utf-8", errors="replace").strip()
            if not text.startswith("{"):
                continue
            try:
                ev = json.loads(text)
            except json.JSONDecodeError:
                continue
            if ev.get("session_id"):
                res.qoder_session_id = str(ev["session_id"])
            if ev.get("type") == "result":
                if ev.get("is_error"):
                    stream_is_error = True
                    code = str(ev.get("error_code") or "").strip()
                    errs = ev.get("errors")
                    if isinstance(errs, list) and errs:
                        for e in errs:
                            json_errors.append(str(e))
                    elif ev.get("error_message"):
                        json_errors.append(str(ev["error_message"]))
                    if code:
                        json_errors.append(f"error_code={code}")
                elif ev.get("result"):
                    res.last_message = str(ev["result"]).strip()
            elif ev.get("type") == "assistant" and isinstance(ev.get("message"), dict):
                is_synth = str(ev["message"].get("model") or "") == "<synthetic>"
                for blk in ev["message"].get("content") or []:
                    if isinstance(blk, dict) and blk.get("type") == "text" and blk.get("text"):
                        txt = str(blk["text"]).strip()
                        if is_synth and ("failed" in txt.lower() or "403" in txt or "error" in txt.lower()):
                            json_errors.append(txt)
                        else:
                            res.last_message = txt
                    elif isinstance(blk, dict) and blk.get("type") == "tool_use":
                        await emit("modeling", "mcp", f"Qoder 调用 {blk.get('name', 'tool')}", "", None, None)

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

    t_out = asyncio.create_task(_read_stdout())
    t_err = asyncio.create_task(_read_stderr())
    t_can = asyncio.create_task(_watch_cancel())
    try:
        await asyncio.wait_for(proc.wait(), timeout=timeout_sec)
    except asyncio.TimeoutError:
        _terminate_pg(proc)
        await asyncio.sleep(2.0)
        _kill_pg(proc)
        await proc.wait()
        raise TimeoutError(f"Qoder 3D 导演超时 ({timeout_sec}s)")
    finally:
        t_can.cancel()
        await asyncio.gather(t_out, t_err, return_exceptions=True)

    res.returncode = proc.returncode if proc.returncode is not None else -1
    if stream_is_error and res.returncode == 0:
        res.returncode = 1
    if json_errors:
        joined = " | ".join(dict.fromkeys(json_errors))
        if "403" in joined or "pricingUrl" in joined:
            res.stderr_tail = (
                f"Qoder CN 推理接口返回 403（当前账号无可用模型额度或需升级订阅，建议在「参数设置」将导演 CLI 切回 Codex CLI）：{joined}"
            )
        else:
            res.stderr_tail = joined
    else:
        res.stderr_tail = "\n".join(stderr_lines[-25:])
    if cancel_event.is_set():
        raise asyncio.CancelledError("Cancelled during Qoder 3D orchestration")
    return res


async def _run_custom_orchestrator(
    *,
    spec: dict[str, Any],
    workspace: Path,
    prompt: str,
    env: dict[str, str],
    emit: EmitFn,
    cancel_event: asyncio.Event,
    mcp_spec: McpServerSpec | None,
    model: str,
    timeout_sec: int,
) -> OrchestratorCliResult:
    cid = str(spec["id"])
    binary = str(spec.get("_resolved_bin") or spec["binary"])
    mcp_path_str = ""
    if mcp_spec:
        mcp_path_str = str(write_mcp_json_config(workspace / f".{cid}_mcp.json", mcp_spec))
    raw_args = spec.get("args") or ["-p", "{prompt}"]
    cmd = [binary]
    use_stdin = bool(spec.get("prompt_via_stdin", False))
    for arg in raw_args:
        s = (
            str(arg)
            .replace("{prompt}", prompt)
            .replace("{workspace}", str(workspace))
            .replace("{model}", model.strip() or str(spec.get("default_model") or ""))
            .replace("{mcp_config}", mcp_path_str)
        )
        if not mcp_spec and ("{mcp_config}" in str(arg) or str(arg) == "--mcp-config"):
            continue
        cmd.append(s)

    await emit(
        "codex",
        "status",
        f"启动自定义导演 CLI ({spec.get('label') or cid})",
        f"工作区: {workspace.name}",
        0.10,
        {"cli_backend": cid, "model": model.strip()},
    )
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        cwd=str(workspace),
        stdin=asyncio.subprocess.PIPE if use_stdin else asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env=env,
        limit=32 * 1024 * 1024,
        start_new_session=(os.name == "posix"),
    )
    if use_stdin and proc.stdin:
        proc.stdin.write(prompt.encode("utf-8"))
        await proc.stdin.drain()
        proc.stdin.close()
    assert proc.stdout and proc.stderr
    stdout_lines: list[str] = []
    stderr_lines: list[str] = []

    async def _read_out() -> None:
        while True:
            raw = await _safe_readline(proc.stdout)  # type: ignore[arg-type]
            if not raw:
                break
            line = raw.decode("utf-8", errors="replace").strip()
            if line:
                stdout_lines.append(line)
                if len(stdout_lines) > 200:
                    stdout_lines.pop(0)
                await emit("codex", "log", "", line[:320], None, None)

    async def _read_err() -> None:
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

    t_out = asyncio.create_task(_read_out())
    t_err = asyncio.create_task(_read_err())
    t_can = asyncio.create_task(_watch_cancel())
    try:
        await asyncio.wait_for(proc.wait(), timeout=timeout_sec)
    except asyncio.TimeoutError:
        _terminate_pg(proc)
        await asyncio.sleep(2.0)
        _kill_pg(proc)
        await proc.wait()
        raise TimeoutError(f"Custom CLI {cid} timed out after {timeout_sec}s")
    finally:
        t_can.cancel()
        await asyncio.gather(t_out, t_err, return_exceptions=True)

    if cancel_event.is_set():
        raise asyncio.CancelledError(f"Cancelled during custom CLI {cid}")
    return OrchestratorCliResult(
        returncode=proc.returncode if proc.returncode is not None else -1,
        cli_backend=cid,
        model_used=model.strip(),
        last_message="\n".join(stdout_lines[-8:]),
        stderr_tail="\n".join(stderr_lines[-25:]),
    )
