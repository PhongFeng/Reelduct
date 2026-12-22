"""Mac mini Reelduct Compute Node Agent Daemon."""
from __future__ import annotations

import asyncio
import json
import logging
import platform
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

from reelduct.agent.config import AgentConfig
from reelduct.agent.engines.base import VideoEngine
from reelduct.agent.engines.programmatic.engine import ProgrammaticVideoEngine
from reelduct.agent.evolution import EvolutionMemory
from reelduct.core.models import NodeCapabilities
from reelduct.core.protocol import (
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


class ReelductAgentDaemon:
    def __init__(self, config: AgentConfig, engines: dict[str, VideoEngine] | None = None) -> None:
        self.config = config
        self.memory = EvolutionMemory(config.memory_file)
        self.engines: dict[str, VideoEngine] = engines or {
            "programmatic_code": ProgrammaticVideoEngine(config, self.memory),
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

        tts_ok = False
        tts_model = ""
        voices: list[str] = []
        try:
            async with httpx.AsyncClient(timeout=3.0, trust_env=False) as client:
                resp = await client.get(f"{self.config.tts_url}/health")
                if resp.status_code == 200:
                    data = resp.json()
                    tts_ok = bool(data.get("ok"))
                    tts_model = str(data.get("model") or "")
                    voices = list(data.get("voices") or [])
        except Exception:
            pass

        remotion_ready = (self.config.remotion_base_dir / "node_modules" / "remotion").is_dir()
        ffmpeg_ok = bool(shutil.which("ffmpeg", path=env.get("PATH"))) and bool(
            shutil.which("ffprobe", path=env.get("PATH"))
        )

        return NodeCapabilities(
            hostname=socket.gethostname(),
            platform=f"{platform.system()} {platform.machine()}",
            chip=chip,
            memory_gb=mem_gb,
            paradigms=list(self.engines.keys()),
            codex_available=codex_ok,
            codex_version=codex_ver,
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

            await emit("uploading", "upload", "上传成片与资产", "正在将 MP4、封面、分镜与代码快照回传云端...", 0.96, None)
            artifact_id = await self._upload_artifacts(dispatch, result)

            done = RunCompletedMessage(
                run_id=run_id,
                project_id=project_id,
                codex_thread_id=result.codex_thread_id,
                assistant_summary=result.assistant_summary,
                qc=result.qc,
                artifact_id=artifact_id,
                duration_sec=result.qc.duration_sec,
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
                        elif mtype == "evolution.sync":
                            cmd = EvolutionSyncCommand.model_validate(data)
                            self.memory.sync_from_server(cmd.rules)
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
