"""Mac mini Reelduct Compute Node Agent Daemon."""
from __future__ import annotations

import asyncio
import json
import logging
import os
import platform
import re
import shutil
import socket
import ssl
import struct
import subprocess
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx
import websockets

from reelduct.agent.assets.asset_worker import AssetJobRunner
from reelduct.agent.config import AgentConfig
from reelduct.agent.engines.base import VideoEngine
from reelduct.agent.engines.blender_orchestration.cli_adapters import load_custom_orchestrator_clis
from reelduct.agent.engines.blender_orchestration.engine import BlenderOrchestrationEngine
from reelduct.agent.engines.digital_human.avatar_store import AvatarStore
from reelduct.agent.engines.digital_human.engine import DigitalHumanEngine
from reelduct.agent.engines.digital_human.gnm_loader import gnm_weights_status
from reelduct.agent.engines.native_multimodal.engine import NativeMultimodalEngine
from reelduct.agent.engines.programmatic.engine import ProgrammaticVideoEngine
from reelduct.agent.engines.video_editing.downloaders import DownloaderRegistry
from reelduct.agent.engines.video_editing.engine import VideoEditingEngine
from reelduct.agent.evolution import EvolutionMemory
from reelduct.core.models import CliBackendInfo, CliModelOption, NodeCapabilities
from reelduct.core.protocol import (
    AssetInspectProjectCommand,
    AssetJobDispatchCommand,
    EvolutionSyncCommand,
    NodeHeartbeatMessage,
    NodeHelloMessage,
    RunCancelCommand,
    RunCancelledMessage,
    RunCompletedMessage,
    RunDispatchMessage,
    RunEventMessage,
    RunFailedMessage,
    RunStartedMessage,
)

logger = logging.getLogger("reelduct.agent")


def _sysctl_str(key: str) -> str:
    sysctl_bin = "/usr/sbin/sysctl" if Path("/usr/sbin/sysctl").is_file() else "sysctl"
    try:
        out = subprocess.check_output([sysctl_bin, "-n", key], text=True, stderr=subprocess.DEVNULL, timeout=3)
        return out.strip()
    except Exception:
        return ""


def _probe_hardware() -> tuple[str, float]:
    chip = _sysctl_str("machdep.cpu.brand_string") or platform.processor() or platform.machine()
    mem_str = _sysctl_str("hw.memsize")
    mem_gb = round(int(mem_str) / (1024**3), 1) if mem_str.isdigit() else 0.0
    return chip, mem_gb


def _create_bound_tcp_socket(iface: str, host_ip: str, port: int, timeout: float = 15.0) -> socket.socket:
    """Create a TCP socket pinned to a specific macOS/Linux network interface (bypassing VPN hairpin loops)."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(timeout)
    if platform.system() == "Darwin":
        # macOS IP_BOUND_IF = 25
        idx = socket.if_nametoindex(iface)
        sock.setsockopt(socket.IPPROTO_IP, 25, struct.pack("I", idx))
    elif hasattr(socket, "SO_BINDTODEVICE"):
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, iface.encode("utf-8") + b"\x00")
    sock.connect((host_ip, port))
    sock.setblocking(False)
    return sock


def _read_codex_models() -> tuple[str, list[CliModelOption]]:
    default_model = ""
    cfg_path = Path.home() / ".codex" / "config.toml"
    if cfg_path.is_file():
        for line in cfg_path.read_text(encoding="utf-8", errors="ignore").splitlines():
            s = line.strip()
            if s.startswith("model ") or s.startswith("model="):
                parts = s.split("=", 1)
                if len(parts) == 2:
                    default_model = parts[1].strip().strip('"').strip("'")
                    break

    options: list[CliModelOption] = []
    seen: set[str] = set()
    cache_path = Path.home() / ".codex" / "models_cache.json"
    if cache_path.is_file():
        try:
            raw = json.loads(cache_path.read_text(encoding="utf-8"))
            items = raw.get("models", raw) if isinstance(raw, dict) else raw
            if isinstance(items, list):
                for item in items:
                    if not isinstance(item, dict):
                        continue
                    vis = str(item.get("visibility") or "list")
                    if vis != "list":
                        continue
                    slug = str(item.get("slug") or item.get("id") or "").strip()
                    label = str(item.get("display_name") or slug).strip()
                    if slug and slug not in seen:
                        seen.add(slug)
                        options.append(CliModelOption(id=slug, label=label))
        except Exception:
            pass
    if default_model and default_model not in seen:
        options.insert(0, CliModelOption(id=default_model, label=default_model))
    return default_model, options


class ReelductAgentDaemon:
    def __init__(self, config: AgentConfig, engines: dict[str, VideoEngine] | None = None) -> None:
        self.config = config
        self.memory = EvolutionMemory(config.memory_file)
        self.asset_runner = AssetJobRunner(config, self.memory)
        self._asset_tasks: set[asyncio.Task[None]] = set()
        supports_model_arg = os.environ.get("REELDUCT_QODER_VIDEOGEN_MODEL_ARG", "").strip() in ("1", "true", "yes")
        self.engines: dict[str, VideoEngine] = engines or {
            "programmatic_code": ProgrammaticVideoEngine(config, self.memory),
            "native_multimodal": NativeMultimodalEngine(
                config, self.memory, videogen_supports_model_arg=supports_model_arg
            ),
            "agent_orchestration": BlenderOrchestrationEngine(config, self.memory),
            "video_editing": VideoEditingEngine(config, self.memory),
            "digital_human": DigitalHumanEngine(config, self.memory),
        }
        self._busy_run_id: str | None = None
        self._cancel_events: dict[str, asyncio.Event] = {}
        self._active_task: asyncio.Task[None] | None = None
        self._ws: Any = None
        self._send_lock = asyncio.Lock()

    async def probe_capabilities(self) -> NodeCapabilities:
        env = self.config.build_env()
        chip, mem_gb = _probe_hardware()

        codex_ok = False
        codex_ver = ""
        codex_image_gen = False
        codex_default_model, codex_models = _read_codex_models()
        codex_auth = (Path.home() / ".codex" / "auth.json").is_file()
        if Path(self.config.codex_bin).is_file() or shutil.which(self.config.codex_bin, path=env.get("PATH")):
            try:
                proc = await asyncio.create_subprocess_exec(
                    self.config.codex_bin,
                    "--version",
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.STDOUT,
                    env=env,
                )
                out, _ = await asyncio.wait_for(proc.communicate(), timeout=5)
                if proc.returncode == 0:
                    codex_ok = True
                    codex_ver = out.decode("utf-8", errors="replace").strip().splitlines()[0][:60]
            except Exception:
                pass
        if codex_ok:
            try:
                p_feat = await asyncio.create_subprocess_exec(
                    self.config.codex_bin,
                    "features",
                    "list",
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.DEVNULL,
                    env=env,
                )
                f_out, _ = await asyncio.wait_for(p_feat.communicate(), timeout=5)
                if p_feat.returncode == 0:
                    for fline in f_out.decode("utf-8", errors="replace").splitlines():
                        parts = fline.split()
                        if len(parts) >= 3 and parts[0] == "image_generation" and parts[-1].lower() == "true":
                            codex_image_gen = True
                            break
            except Exception:
                pass

        agy_ok = False
        agy_auth = False
        agy_ver = ""
        agy_models: list[CliModelOption] = []
        agy_default_model = ""
        agy_resolved = self.config.agy_bin if Path(self.config.agy_bin).is_file() else shutil.which(self.config.agy_bin, path=env.get("PATH"))
        if agy_resolved:
            try:
                proc = await asyncio.create_subprocess_exec(
                    agy_resolved,
                    "--version",
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.STDOUT,
                    env=env,
                )
                out, _ = await asyncio.wait_for(proc.communicate(), timeout=5)
                if proc.returncode == 0:
                    agy_ok = True
                    agy_ver = out.decode("utf-8", errors="replace").strip().splitlines()[0][:60]
            except Exception:
                pass
        if agy_ok and agy_resolved:
            try:
                p_auth = await asyncio.create_subprocess_exec(
                    agy_resolved,
                    "login",
                    "--status",
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.STDOUT,
                    env=env,
                )
                await asyncio.wait_for(p_auth.communicate(), timeout=6)
                agy_auth = p_auth.returncode == 0
            except Exception:
                agy_auth = False
            if agy_auth:
                try:
                    p_mod = await asyncio.create_subprocess_exec(
                        agy_resolved,
                        "models",
                        stdout=asyncio.subprocess.PIPE,
                        stderr=asyncio.subprocess.DEVNULL,
                        env=env,
                    )
                    m_out, _ = await asyncio.wait_for(p_mod.communicate(), timeout=12)
                    if p_mod.returncode == 0:
                        for line in m_out.decode("utf-8", errors="replace").splitlines():
                            s = line.strip()
                            if not s or s.startswith(("Available", "Model", "Fetching", "Error", "Warning", "-", "─", "Usage")):
                                continue
                            cleaned = s.lstrip("*•- ").strip()
                            if not cleaned:
                                continue
                            parts = re.split(r"\t+|\s{2,}", cleaned, maxsplit=1)
                            mid = parts[0].strip()
                            mlabel = parts[1].strip() if len(parts) > 1 and parts[1].strip() else mid
                            if mid and len(mid) < 64 and not any(x.id == mid for x in agy_models):
                                agy_models.append(CliModelOption(id=mid, label=mlabel))
                                if not agy_default_model and ("*" in s or "(default)" in s.lower()):
                                    agy_default_model = mid
                        if not agy_default_model and agy_models:
                            agy_default_model = agy_models[0].id
                except Exception:
                    pass
            if not agy_models:
                agy_models = [
                    CliModelOption(id="Gemini 4 Neon", label="Gemini 4 Neon"),
                    CliModelOption(id="Gemini 4 Carbon", label="Gemini 4 Carbon"),
                    CliModelOption(id="Gemini 4 Hydrogen", label="Gemini 4 Hydrogen"),
                ]

        qoder_ok = False
        qoder_auth = False
        qoder_has_models = False
        qoder_ver = ""
        qoder_models: list[CliModelOption] = []
        qoder_default_model = "Qwen4-Max"
        qoder_resolved = (
            self.config.qoder_bin
            if Path(self.config.qoder_bin).is_file()
            else shutil.which(self.config.qoder_bin, path=env.get("PATH"))
        )
        if qoder_resolved:
            try:
                p_qv = await asyncio.create_subprocess_exec(
                    qoder_resolved,
                    "--version",
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.STDOUT,
                    env=env,
                )
                q_out, _ = await asyncio.wait_for(p_qv.communicate(), timeout=5)
                if p_qv.returncode == 0:
                    qoder_ok = True
                    qoder_ver = q_out.decode("utf-8", errors="replace").strip().splitlines()[0][:60]
            except Exception:
                pass
        if qoder_ok and qoder_resolved:
            try:
                p_qs = await asyncio.create_subprocess_exec(
                    qoder_resolved,
                    "status",
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.STDOUT,
                    env=env,
                )
                s_out, _ = await asyncio.wait_for(p_qs.communicate(), timeout=6)
                s_txt = s_out.decode("utf-8", errors="replace")
                qoder_auth = p_qs.returncode == 0 and ("Username:" in s_txt or "Login Method:" in s_txt)
            except Exception:
                qoder_auth = False
            if qoder_auth:
                try:
                    p_qm = await asyncio.create_subprocess_exec(
                        qoder_resolved,
                        "--list-models",
                        stdout=asyncio.subprocess.PIPE,
                        stderr=asyncio.subprocess.STDOUT,
                        env=env,
                    )
                    m_out, _ = await asyncio.wait_for(p_qm.communicate(), timeout=8)
                    m_txt = m_out.decode("utf-8", errors="replace")
                    if p_qm.returncode == 0 and "no models available" not in m_txt.lower():
                        for line in m_txt.splitlines():
                            s = line.strip()
                            if not s or s.upper() == "MODEL" or s.startswith(("-", "─", "Warning:", "Error:")):
                                continue
                            if len(s) < 64 and not any(x.id == s for x in qoder_models):
                                qoder_models.append(CliModelOption(id=s, label=s))
                        qoder_has_models = len(qoder_models) > 0
                except Exception:
                    pass
            if not qoder_models:
                qoder_models = [
                    CliModelOption(id="Qwen4-Max", label="Qwen4-Max"),
                    CliModelOption(id="Auto", label="Auto"),
                    CliModelOption(id="DeepSeek-V4-Pro", label="DeepSeek-V4-Pro"),
                    CliModelOption(id="MiniMax-M4", label="MiniMax-M4"),
                ]
            if not any(m.id == qoder_default_model for m in qoder_models):
                qoder_default_model = qoder_models[0].id

        qoder_ready = bool(qoder_ok and qoder_auth and qoder_has_models)
        qoder_videogen_ok = qoder_ready
        qoder_videogen_model_arg = os.environ.get("REELDUCT_QODER_VIDEOGEN_MODEL_ARG", "").strip() in ("1", "true", "yes")

        cli_backends = [
            CliBackendInfo(
                id="codex",
                label="Codex CLI",
                available=codex_ok,
                authenticated=codex_auth,
                version=codex_ver,
                default_model=codex_default_model,
                models=codex_models,
                hint="" if codex_ok else "Mac mini 未检测到 Codex CLI",
            ),
            CliBackendInfo(
                id="antigravity",
                label="Antigravity CLI (agy)",
                available=agy_ok,
                authenticated=agy_auth,
                version=agy_ver,
                default_model=agy_default_model,
                models=agy_models,
                hint=(
                    ""
                    if (agy_ok and agy_auth)
                    else ("已在 Mac mini 安装 agy，需在终端执行一次 `agy login` 完成账号授权即可切换使用" if agy_ok else "尚未安装 agy CLI")
                ),
            ),
            CliBackendInfo(
                id="qoder",
                label="Qoder CN CLI",
                available=qoder_ok,
                authenticated=qoder_ready,
                version=qoder_ver,
                default_model=qoder_default_model,
                models=qoder_models,
                hint=(
                    ""
                    if qoder_ready
                    else (
                        "Qoder 官网账号暂无可用对话模型额度（请改用 Antigravity 或 Codex CLI；百炼 sk-sp Key 仅用于原生多模态直连视频）"
                        if (qoder_ok and qoder_auth)
                        else ("已在 Mac mini 安装 qoderclicn，需执行 `qoderclicn login` 完成登录" if qoder_ok else "Mac mini 未检测到 qoderclicn")
                    )
                ),
            ),
        ]

        tts_ok = False
        tts_model = ""
        voices: list[str] = []
        try:
            async with httpx.AsyncClient(timeout=3.0, trust_env=False) as client:
                resp = await client.get(f"{self.config.tts_url}/health")
                if resp.status_code == 200:
                    data = resp.json()
                    tts_ok = bool(data.get("ok"))
                    raw_model = str(data.get("model") or "")
                    tts_mode = str(data.get("mode") or "")
                    anchor_list = list(data.get("anchors") or [])
                    if tts_mode == "base_icl" and raw_model:
                        tts_model = f"{raw_model} · ICL 声纹锚定 ({len(anchor_list)} 音色)"
                    else:
                        tts_model = raw_model
                    voices = list(data.get("voices") or [])
        except Exception:
            pass

        remotion_ready = (self.config.remotion_base_dir / "node_modules" / "remotion").is_dir()
        ffmpeg_ok = bool(shutil.which("ffmpeg", path=env.get("PATH"))) and bool(
            shutil.which("ffprobe", path=env.get("PATH"))
        )

        blender_ok = False
        blender_ver = ""
        blender_resolved = (
            self.config.blender_bin
            if self.config.blender_bin and Path(self.config.blender_bin).is_file()
            else shutil.which(self.config.blender_bin or "blender", path=env.get("PATH"))
        )
        if blender_resolved:
            try:
                p_bl = await asyncio.create_subprocess_exec(
                    blender_resolved,
                    "--version",
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.STDOUT,
                    env=env,
                )
                b_out, _ = await asyncio.wait_for(p_bl.communicate(), timeout=6)
                if p_bl.returncode == 0:
                    blender_ok = True
                    blender_ver = b_out.decode("utf-8", errors="replace").strip().splitlines()[0][:60]
            except Exception:
                pass
        blender_metal = bool(blender_ok and platform.system() == "Darwin" and platform.machine() == "arm64")

        try:
            import mcp  # noqa: F401

            mcp_ready = True
        except Exception:
            mcp_ready = False

        _, custom_cli_infos = load_custom_orchestrator_clis(self.config.agent_home, env)
        orchestrator_clis = [*cli_backends, *custom_cli_infos]

        dl_registry = DownloaderRegistry(ghd_bin=self.config.ghd_bin, agent_home=self.config.agent_home)
        downloader_plugins = await dl_registry.probe_all(env)
        ghd_info = next((p for p in downloader_plugins if p.id == "ghost_downloader"), None)
        import importlib.util

        whisper_ok = importlib.util.find_spec("mlx_whisper") is not None
        gnm_stat = gnm_weights_status(self.config.gnm_cache_dir)
        av_store = AvatarStore(self.config.avatars_dir, self.config.scenes_dir)
        avatars_list = av_store.list_avatars()
        ext_root = self.config.blender_user_dir / "extensions" / "user_default"
        vrm_ok = (ext_root / "vrm").is_dir()
        vs_backdrops = av_store.list_virtual_studio_backdrops()

        return NodeCapabilities(
            hostname=socket.gethostname(),
            platform=f"{platform.system()} {platform.machine()}",
            chip=chip,
            memory_gb=mem_gb,
            paradigms=list(self.engines.keys()),
            codex_available=codex_ok,
            codex_version=codex_ver,
            codex_default_model=codex_default_model,
            codex_image_gen_available=codex_image_gen,
            agy_available=agy_ok,
            agy_authenticated=agy_auth,
            agy_version=agy_ver,
            qoder_available=qoder_ok,
            qoder_authenticated=qoder_auth,
            qoder_version=qoder_ver,
            qoder_videogen_available=qoder_videogen_ok,
            qoder_videogen_supports_model_arg=qoder_videogen_model_arg,
            direct_video_api_configured=bool(self.config.video_api_key),
            cli_backends=cli_backends,
            orchestrator_clis=orchestrator_clis,
            blender_available=blender_ok,
            blender_version=blender_ver,
            blender_metal_ready=blender_metal,
            mcp_server_ready=mcp_ready,
            asset3d_provider_configured=bool(self.config.asset3d_api_key and self.config.asset3d_provider),
            ghost_downloader_available=bool(ghd_info and ghd_info.available),
            ghost_downloader_version=ghd_info.version if ghd_info else "",
            whisper_available=whisper_ok,
            video_edit_mcp_ready=bool(mcp_ready and ffmpeg_ok),
            downloader_plugins=downloader_plugins,
            gnm_ready=bool(gnm_stat.get("ready")),
            gnm_models=list(gnm_stat.get("models") or []),
            vrm_addon_ready=vrm_ok,
            virtual_studio_backdrops=vs_backdrops,
            digital_human_mcp_ready=bool(mcp_ready and blender_ok and (vrm_ok or gnm_stat.get("ready"))),
            avatars=avatars_list,
            tts_available=tts_ok,
            tts_model=tts_model,
            remotion_ready=remotion_ready,
            ffmpeg_available=ffmpeg_ok,
            voices=voices,
        )

    async def _send(self, msg_json: str) -> None:
        async with self._send_lock:
            if self._ws is not None:
                await self._ws.send(msg_json)

    async def _upload_artifacts(self, dispatch: RunDispatchMessage, res: Any) -> str:
        url = f"{self.config.server_url}/api/node/runs/{dispatch.run_id}/artifacts"
        headers = {"Authorization": f"Bearer {self.config.node_token}"}
        meta = {
            "duration_sec": res.qc.duration_sec,
            "width": res.qc.width,
            "height": res.qc.height,
        }
        files_to_open: list[tuple[str, Path, str]] = [
            ("video", res.video_path, "video/mp4"),
        ]
        if res.poster_path and res.poster_path.is_file():
            files_to_open.append(("poster", res.poster_path, "image/jpeg"))
        if res.qc_path and res.qc_path.is_file():
            files_to_open.append(("qc", res.qc_path, "application/json"))
        if res.storyboard_path and res.storyboard_path.is_file():
            files_to_open.append(("storyboard", res.storyboard_path, "application/json"))
        if res.source_bundle_path and res.source_bundle_path.is_file():
            files_to_open.append(("source_bundle", res.source_bundle_path, "application/json"))

        if self.config.bind_interface:
            parsed = urlparse(url)
            host = parsed.hostname or ""
            port = parsed.port or (443 if parsed.scheme == "https" else 80)
            curl_cmd = [
                "curl",
                "-fsS",
                "--noproxy",
                "*",
                "--interface",
                self.config.bind_interface,
                "-H",
                f"Authorization: Bearer {self.config.node_token}",
                "-F",
                f"metadata_json={json.dumps(meta)}",
            ]
            if self.config.server_ip and host:
                curl_cmd.extend(["--resolve", f"{host}:{port}:{self.config.server_ip}"])
            for field, path, mime in files_to_open:
                curl_cmd.extend(["-F", f"{field}=@{path};type={mime}"])
            curl_cmd.append(url)
            proc = await asyncio.create_subprocess_exec(
                *curl_cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=300.0)
            if proc.returncode != 0:
                raise RuntimeError(f"Artifact upload failed (curl exit {proc.returncode}): {stderr.decode('utf-8', errors='replace')[:400]}")
            body = json.loads(stdout.decode("utf-8"))
            return str(body["artifact_id"])

        handles = []
        try:
            multipart: dict[str, tuple[str, Any, str]] = {}
            for field, path, mime in files_to_open:
                fh = path.open("rb")
                handles.append(fh)
                multipart[field] = (path.name, fh, mime)

            async with httpx.AsyncClient(timeout=300.0) as client:
                resp = await client.post(
                    url,
                    headers=headers,
                    data={"metadata_json": json.dumps(meta)},
                    files=multipart,
                )
                resp.raise_for_status()
                body = resp.json()
                return str(body["artifact_id"])
        finally:
            for fh in handles:
                fh.close()

    async def _execute_dispatch(self, dispatch: RunDispatchMessage) -> None:
        run_id = dispatch.run_id
        project_id = dispatch.project_id
        self._busy_run_id = run_id
        cancel_event = asyncio.Event()
        self._cancel_events[run_id] = cancel_event

        async def emit(
            stage: str,
            kind: str,
            title: str,
            detail: str,
            progress: float | None = None,
            meta: dict[str, Any] | None = None,
        ) -> None:
            msg = RunEventMessage(
                run_id=run_id,
                project_id=project_id,
                stage=stage,  # type: ignore[arg-type]
                kind=kind,  # type: ignore[arg-type]
                title=title,
                detail=detail,
                progress=progress,
                meta=meta or {},
            )
            try:
                await self._send(msg.model_dump_json())
            except Exception as exc:
                logger.warning("Failed sending run event: %s", exc)

        try:
            await self._send(RunStartedMessage(run_id=run_id, project_id=project_id).model_dump_json())
            engine = self.engines.get(dispatch.paradigm)
            if not engine:
                raise RuntimeError(f"Unsupported paradigm on this compute node: {dispatch.paradigm}")

            result = await engine.execute(dispatch, emit, cancel_event)

            if result.mode == "script":
                done = RunCompletedMessage(
                    run_id=run_id,
                    project_id=project_id,
                    mode="script",
                    codex_thread_id=result.codex_thread_id,
                    agy_conversation_id=result.agy_conversation_id,
                    qoder_session_id=result.qoder_session_id,
                    cli_backend=result.cli_backend,
                    model_used=result.model_used,
                    assistant_summary=result.assistant_summary,
                    storyboard=result.storyboard,
                    learned_lesson=result.learned_lesson,
                )
                await self._send(done.model_dump_json())
                return

            await emit("uploading", "upload", "上传成片与资产", "正在将 MP4、封面、分镜与代码快照回传云端...", 0.96, None)
            artifact_id = await self._upload_artifacts(dispatch, result)

            done = RunCompletedMessage(
                run_id=run_id,
                project_id=project_id,
                mode="render",
                codex_thread_id=result.codex_thread_id,
                agy_conversation_id=result.agy_conversation_id,
                qoder_session_id=result.qoder_session_id,
                cli_backend=result.cli_backend,
                model_used=result.model_used,
                assistant_summary=result.assistant_summary,
                qc=result.qc,
                artifact_id=artifact_id,
                duration_sec=result.qc.duration_sec if result.qc else 0.0,
                storyboard=result.storyboard,
                learned_lesson=result.learned_lesson,
            )
            await self._send(done.model_dump_json())
        except asyncio.CancelledError:
            logger.info("Run %s cancelled", run_id)
            try:
                await self._send(RunCancelledMessage(run_id=run_id, project_id=project_id).model_dump_json())
            except Exception:
                pass
        except Exception as exc:
            logger.exception("Run %s failed", run_id)
            fail = RunFailedMessage(
                run_id=run_id,
                project_id=project_id,
                cli_backend=dispatch.options.cli_backend or "codex",
                model_used=dispatch.options.model or "",
                error=f"{type(exc).__name__}: {exc}",
            )
            try:
                await self._send(fail.model_dump_json())
            except Exception:
                pass
        finally:
            self._cancel_events.pop(run_id, None)
            if self._busy_run_id == run_id:
                self._busy_run_id = None

    async def _heartbeat_loop(self, stop_event: asyncio.Event) -> None:
        while not stop_event.is_set():
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=15.0)
                break
            except asyncio.TimeoutError:
                pass
            try:
                caps = await self.probe_capabilities()
                hb = NodeHeartbeatMessage(
                    node_id=self.config.node_id,
                    busy_run_id=self._busy_run_id,
                    capabilities=caps,
                )
                await self._send(hb.model_dump_json())
            except Exception as exc:
                logger.warning("Heartbeat send failed: %s", exc)
                break

    async def run_once_connection(self) -> None:
        headers = {"Authorization": f"Bearer {self.config.node_token}"}
        logger.info("Connecting to Reelduct control plane: %s", self.config.ws_url)
        ws_kwargs: dict[str, Any] = {
            "additional_headers": headers,
            "ping_interval": 20,
            "ping_timeout": 20,
            "max_size": 16 * 1024 * 1024,
        }
        bound_sock: socket.socket | None = None
        if self.config.bind_interface:
            parsed = urlparse(self.config.ws_url)
            host = parsed.hostname or ""
            is_tls = parsed.scheme == "wss"
            port = parsed.port or (443 if is_tls else 80)
            target_ip = self.config.server_ip or host
            bound_sock = await asyncio.to_thread(_create_bound_tcp_socket, self.config.bind_interface, target_ip, port)
            ws_kwargs["sock"] = bound_sock
            ws_kwargs["proxy"] = None
            if is_tls:
                ws_kwargs["ssl"] = ssl.create_default_context()
                ws_kwargs["server_hostname"] = host
        try:
            async with websockets.connect(self.config.ws_url, **ws_kwargs) as ws:
                self._ws = ws
                caps = await self.probe_capabilities()
                hello = NodeHelloMessage(
                    node_id=self.config.node_id,
                    name=self.config.node_name,
                    capabilities=caps,
                    busy_run_id=self._busy_run_id,
                )
                await self._send(hello.model_dump_json())
                logger.info("Registered compute node %s (%s)", self.config.node_id, caps.chip)

                stop_hb = asyncio.Event()
                hb_task = asyncio.create_task(self._heartbeat_loop(stop_hb))
                try:
                    async for raw in ws:
                        if not isinstance(raw, str):
                            continue
                        data = json.loads(raw)
                        mtype = data.get("type")
                        if mtype == "server.welcome":
                            self.memory.sync_from_server(data.get("evolution_rules") or [])
                            sync_t = asyncio.create_task(self.asset_runner.sync_catalog())
                            self._asset_tasks.add(sync_t)
                            sync_t.add_done_callback(self._asset_tasks.discard)
                        elif mtype == "evolution.sync":
                            cmd = EvolutionSyncCommand.model_validate(data)
                            self.memory.sync_from_server(cmd.rules)
                        elif mtype == "asset.job":
                            acmd = AssetJobDispatchCommand.model_validate(data)
                            at = asyncio.create_task(self.asset_runner.handle_job(acmd, self._send))
                            self._asset_tasks.add(at)
                            at.add_done_callback(self._asset_tasks.discard)
                        elif mtype == "asset.inspect_project":
                            icmd = AssetInspectProjectCommand.model_validate(data)
                            it = asyncio.create_task(self.asset_runner.handle_inspect_project(icmd, self._send))
                            self._asset_tasks.add(it)
                            it.add_done_callback(self._asset_tasks.discard)
                        elif mtype == "run.dispatch":
                            dispatch = RunDispatchMessage.model_validate(data)
                            self._active_task = asyncio.create_task(self._execute_dispatch(dispatch))
                        elif mtype == "run.cancel":
                            cancel_cmd = RunCancelCommand.model_validate(data)
                            ev = self._cancel_events.get(cancel_cmd.run_id)
                            if ev:
                                ev.set()
                finally:
                    stop_hb.set()
                    hb_task.cancel()
                    self._ws = None
        finally:
            if bound_sock is not None:
                try:
                    bound_sock.close()
                except Exception:
                    pass

    async def run_forever(self) -> None:
        backoff = 2.0
        while True:
            try:
                await self.run_once_connection()
                backoff = 2.0
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("WS connection lost (%s); reconnecting in %.1fs", exc, backoff)
                await asyncio.sleep(backoff)
                backoff = min(30.0, backoff * 1.6)
