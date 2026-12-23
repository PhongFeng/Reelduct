"""Pluggable media downloader adapters (Ghost-Downloader-3, yt-dlp, Direct HTTP, Custom JSON plugins)
plus authenticated source-upload pull from Reelduct control plane.
"""
from __future__ import annotations

import asyncio
import ipaddress
import json
import os
import re
import shutil
import socket
import sys
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

import httpx

from reelduct.agent.config import AgentConfig
from reelduct.agent.engines.base import EmitFn
from reelduct.core.models import DownloaderPluginInfo

VIDEO_EXTENSIONS = {".mp4", ".mov", ".mkv", ".webm", ".m4v", ".avi", ".flv", ".ts", ".mpeg", ".mpg"}
TEMP_EXTENSIONS = {".part", ".ghd", ".tmp", ".crdownload", ".ytdl", ".aria2"}
SAFE_FILENAME_RE = re.compile(r"[^a-zA-Z0-9._\u4e00-\u9fff-]+")


@dataclass
class DownloadResult:
    local_path: Path
    plugin_id: str
    source_url: str
    filename: str
    file_size_bytes: int
    title: str = ""
    extra: dict[str, Any] = field(default_factory=dict)


def _is_forbidden_ip(ip_str: str) -> bool:
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return True
    return bool(
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def validate_download_url(url: str, *, allow_private: bool = False) -> str:
    """Validate source media URL and guard against SSRF / local file reads."""
    cleaned = (url or "").strip()
    if not cleaned:
        raise ValueError("视频链接不能为空")
    parsed = urlparse(cleaned)
    scheme = (parsed.scheme or "").lower()
    if scheme not in ("http", "https"):
        raise ValueError(f"不支持的链接协议 '{scheme}'，仅允许 http:// 或 https://")
    host = (parsed.hostname or "").strip().lower()
    if not host:
        raise ValueError("视频链接缺少有效主机名")

    env_allow = os.environ.get("REELDUCT_ALLOW_PRIVATE_DOWNLOAD_URLS", "").strip().lower() in ("1", "true", "yes")
    if allow_private or env_allow:
        return cleaned

    if host in ("localhost", "localhost.localdomain", "metadata.google.internal") or host.endswith(
        (".local", ".internal", ".localhost")
    ):
        raise ValueError(f"出于安全隔离策略，禁止下载内网或本机地址: {host}")

    # Direct IP literal check
    try:
        ipaddress.ip_address(host)
        if _is_forbidden_ip(host):
            raise ValueError(f"出于安全隔离策略，禁止下载私有/环回网段地址: {host}")
        return cleaned
    except ValueError as exc:
        if "禁止下载" in str(exc):
            raise

    # Best-effort DNS resolution SSRF check (do not fail if offline/proxy handles DNS)
    try:
        infos = socket.getaddrinfo(host, parsed.port or (443 if scheme == "https" else 80), type=socket.SOCK_STREAM)
        for info in infos:
            sockaddr = info[4]
            if sockaddr and _is_forbidden_ip(str(sockaddr[0])):
                raise ValueError(f"目标域名 {host} 解析到受限内网地址，已拒绝下载")
    except socket.gaierror:
        pass
    return cleaned


def _sanitize_filename(name: str, default: str = "source.mp4") -> str:
    raw = unquote(name or "").strip().replace("\\", "/").split("/")[-1]
    cleaned = SAFE_FILENAME_RE.sub("_", raw).strip("._")
    if not cleaned:
        return default
    if len(cleaned) > 120:
        stem, dot, ext = cleaned.rpartition(".")
        if dot and len(ext) <= 8:
            cleaned = f"{stem[:100]}.{ext}"
        else:
            cleaned = cleaned[:120]
    return cleaned


def _pick_downloaded_media_file(dest_dir: Path, preferred_name: str = "", before_files: set[Path] | None = None) -> Path | None:
    if preferred_name:
        cand = dest_dir / preferred_name
        if cand.is_file() and cand.stat().st_size > 0 and cand.suffix.lower() not in TEMP_EXTENSIONS:
            return cand

    all_files = [
        p
        for p in dest_dir.rglob("*")
        if p.is_file() and p.stat().st_size > 0 and p.suffix.lower() not in TEMP_EXTENSIONS
    ]
    if before_files:
        new_files = [p for p in all_files if p.resolve() not in before_files]
        if new_files:
            all_files = new_files
    if not all_files:
        return None

    # Prefer known video extensions, then largest file
    video_files = [p for p in all_files if p.suffix.lower() in VIDEO_EXTENSIONS]
    pool = video_files if video_files else all_files
    pool.sort(key=lambda p: (p.stat().st_size, p.stat().st_mtime), reverse=True)
    return pool[0]


def _parse_json_stdout(raw: bytes) -> dict[str, Any]:
    text = raw.decode("utf-8", errors="replace").strip()
    if not text:
        return {}
    for line in reversed(text.splitlines()):
        s = line.strip()
        if s.startswith("{") and s.endswith("}"):
            try:
                obj = json.loads(s)
                if isinstance(obj, dict):
                    return obj
            except json.JSONDecodeError:
                continue
    try:
        obj = json.loads(text)
        return obj if isinstance(obj, dict) else {}
    except json.JSONDecodeError:
        return {}


class MediaDownloaderAdapter(ABC):
    """Pluggable media downloader interface used by Reelduct Agent & Video Edit MCP."""

    plugin_id: str = "base"
    label: str = "Base Downloader"
    description: str = ""
    supported_hint: str = ""
    priority: int = 50

    @abstractmethod
    async def probe_capability(self, env: dict[str, str]) -> DownloaderPluginInfo:
        raise NotImplementedError

    def can_handle(self, url: str) -> bool:
        parsed = urlparse(url)
        return parsed.scheme.lower() in ("http", "https")

    @abstractmethod
    async def download(
        self,
        url: str,
        dest_dir: Path,
        *,
        env: dict[str, str],
        headers: dict[str, str] | None = None,
        filename_hint: str = "",
        emit: EmitFn | None = None,
        cancel_event: asyncio.Event | None = None,
        timeout_sec: int = 600,
    ) -> DownloadResult:
        raise NotImplementedError


class GhostDownloaderAdapter(MediaDownloaderAdapter):
    """Primary pluggable adapter wrapping Ghost-Downloader-3 (`ghd` JSON CLI + `--silence` service)."""

    plugin_id = "ghost_downloader"
    label = "Ghost-Downloader-3 (默认 · 多线程/全站)"
    description = "开源多线程 AI 分块下载器，内置 Bilibili / yt-dlp / M3U8 / HTTP / GitHub 等 14 个扩展包"
    supported_hint = "HTTP/HTTPS 直链、B站、YouTube、M3U8、GitHub 等"
    priority = 10

    def __init__(self, ghd_bin: str = "ghd") -> None:
        self.ghd_bin = ghd_bin

    def _resolve_bin(self, env: dict[str, str]) -> str | None:
        if self.ghd_bin and Path(self.ghd_bin).is_file():
            return self.ghd_bin
        return shutil.which(self.ghd_bin or "ghd", path=env.get("PATH"))

    async def probe_capability(self, env: dict[str, str]) -> DownloaderPluginInfo:
        resolved = self._resolve_bin(env)
        if not resolved:
            return DownloaderPluginInfo(
                id=self.plugin_id,
                label=self.label,
                available=False,
                supported_hint=self.supported_hint,
                hint="Mac mini 未检测到 ghd (Ghost-Downloader-3 CLI)",
            )
        try:
            proc = await asyncio.create_subprocess_exec(
                resolved,
                "--version",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                env=env,
            )
            out, _ = await asyncio.wait_for(proc.communicate(), timeout=6)
            ver = out.decode("utf-8", errors="replace").strip().splitlines()[0][:64] if out else ""
            ok = proc.returncode == 0
            return DownloaderPluginInfo(
                id=self.plugin_id,
                label=self.label,
                available=ok,
                version=ver,
                supported_hint=self.supported_hint,
                hint="" if ok else f"ghd 探测异常 (exit={proc.returncode})",
            )
        except Exception as exc:
            return DownloaderPluginInfo(
                id=self.plugin_id,
                label=self.label,
                available=False,
                supported_hint=self.supported_hint,
                hint=f"ghd 不可用: {exc}",
            )

    async def _run_ghd(self, resolved: str, args: list[str], env: dict[str, str], timeout: float = 30.0) -> tuple[int, dict[str, Any], str]:
        proc = await asyncio.create_subprocess_exec(
            resolved,
            *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=env,
        )
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        parsed = _parse_json_stdout(stdout)
        err_text = stderr.decode("utf-8", errors="replace").strip()
        if not err_text and isinstance(parsed.get("error"), dict):
            err_text = str(parsed["error"].get("message") or parsed["error"])
        elif not err_text and parsed.get("error"):
            err_text = str(parsed["error"])
        return proc.returncode or 0, parsed, err_text

    async def download(
        self,
        url: str,
        dest_dir: Path,
        *,
        env: dict[str, str],
        headers: dict[str, str] | None = None,
        filename_hint: str = "",
        emit: EmitFn | None = None,
        cancel_event: asyncio.Event | None = None,
        timeout_sec: int = 600,
    ) -> DownloadResult:
        resolved = self._resolve_bin(env)
        if not resolved:
            raise RuntimeError("Ghost-Downloader-3 (`ghd`) 未安装或不可执行")

        dest_dir.mkdir(parents=True, exist_ok=True)
        before_files = {p.resolve() for p in dest_dir.rglob("*") if p.is_file()}
        header_flags: list[str] = []
        for k, v in (headers or {}).items():
            if k.strip() and v.strip():
                header_flags.extend(["-H", f"{k.strip()}: {v.strip()}"])

        probed_name = ""
        probed_size = 0
        try:
            rc_p, probe_data, _ = await self._run_ghd(resolved, ["probe", url, *header_flags], env, timeout=25.0)
            if rc_p == 0 and isinstance(probe_data.get("result"), dict):
                probed_name = str(probe_data["result"].get("name") or "").strip()
                probed_size = int(probe_data["result"].get("fileSize") or 0)
        except Exception:
            pass

        if emit:
            size_hint = f" · 约 {probed_size / (1024 * 1024):.1f} MB" if probed_size > 0 else ""
            await emit(
                "downloading",
                "download",
                "Ghost-Downloader-3 开始下载视频",
                f"{probed_name or url[:80]}{size_hint}",
                0.08,
                {"plugin": self.plugin_id},
            )

        add_args = ["add", url, "-o", str(dest_dir), "--conflict", "overwrite", *header_flags]
        if filename_hint.strip():
            add_args.extend(["--name", _sanitize_filename(filename_hint)])

        rc_add, add_data, add_err = await self._run_ghd(resolved, add_args, env, timeout=45.0)
        if rc_add != 0:
            raise RuntimeError(f"Ghost-Downloader-3 添加下载任务失败: {add_err or add_data}")

        raw_res = add_data.get("result")
        task_obj: dict[str, Any] = {}
        if isinstance(raw_res, list) and raw_res and isinstance(raw_res[0], dict):
            task_obj = raw_res[0]
        elif isinstance(raw_res, dict):
            task_obj = raw_res
        task_id = str(task_obj.get("taskId") or task_obj.get("id") or "").strip()
        task_name = str(task_obj.get("name") or probed_name or "").strip()
        if not task_id:
            raise RuntimeError(f"Ghost-Downloader-3 未返回有效 taskId: {add_data}")

        deadline = time.monotonic() + float(timeout_sec)
        last_pct_emitted = -10
        final_task: dict[str, Any] = task_obj
        try:
            while time.monotonic() < deadline:
                if cancel_event and cancel_event.is_set():
                    raise asyncio.CancelledError("视频下载已取消")

                rc_t, t_data, t_err = await self._run_ghd(resolved, ["task", task_id], env, timeout=20.0)
                if rc_t != 0:
                    raise RuntimeError(f"Ghost-Downloader-3 查询任务状态失败: {t_err or t_data}")

                t_info = t_data.get("result") if isinstance(t_data.get("result"), dict) else {}
                final_task = t_info or final_task
                status = str(t_info.get("status") or "").lower()
                progress_pct = float(t_info.get("progress") or 0.0)
                task_name = str(t_info.get("name") or task_name or "")
                file_size = int(t_info.get("fileSize") or probed_size or 0)

                if emit and int(progress_pct) - last_pct_emitted >= 10 and status not in ("completed", "finished", "done"):
                    last_pct_emitted = int(progress_pct)
                    frac = 0.08 + 0.16 * max(0.0, min(1.0, progress_pct / 100.0))
                    size_txt = f" ({file_size / (1024 * 1024):.1f} MB)" if file_size > 0 else ""
                    await emit(
                        "downloading",
                        "download",
                        f"Ghost-Downloader-3 下载中 {int(round(progress_pct))}%",
                        f"{task_name or url[:70]}{size_txt}",
                        round(frac, 3),
                        {"plugin": self.plugin_id, "task_id": task_id},
                    )

                if status in ("completed", "finished", "done", "success"):
                    break
                if status in ("failed", "error", "cancelled", "canceled"):
                    err_msg = str(t_info.get("error") or f"任务状态异常: {status}")
                    raise RuntimeError(f"Ghost-Downloader-3 下载失败: {err_msg}")

                await asyncio.sleep(1.0)
            else:
                raise TimeoutError(f"Ghost-Downloader-3 下载超时 ({timeout_sec}s)")
        finally:
            try:
                await self._run_ghd(resolved, ["remove", task_id], env, timeout=10.0)
            except Exception:
                pass

        # Locate the actual downloaded file on disk
        preferred = ""
        files_list = final_task.get("files") if isinstance(final_task.get("files"), list) else []
        if files_list:
            first_f = files_list[0]
            if isinstance(first_f, str):
                preferred = Path(first_f).name
            elif isinstance(first_f, dict) and first_f.get("path"):
                preferred = Path(str(first_f["path"])).name
        if not preferred and task_name:
            preferred = task_name

        local_file = _pick_downloaded_media_file(dest_dir, preferred_name=preferred, before_files=before_files)
        if not local_file or not local_file.is_file():
            raise RuntimeError(f"Ghost-Downloader-3 报告完成，但在 {dest_dir} 中未找到有效媒体文件")

        size_bytes = local_file.stat().st_size
        if emit:
            await emit(
                "downloading",
                "download",
                "Ghost-Downloader-3 下载完成",
                f"{local_file.name} · {size_bytes / (1024 * 1024):.2f} MB",
                0.24,
                {"plugin": self.plugin_id, "size_bytes": size_bytes},
            )
        return DownloadResult(
            local_path=local_file,
            plugin_id=self.plugin_id,
            source_url=url,
            filename=local_file.name,
            file_size_bytes=size_bytes,
            title=local_file.stem,
            extra={"task_id": task_id},
        )


class YtDlpDownloaderAdapter(MediaDownloaderAdapter):
    """Built-in yt-dlp fallback/optional plugin for complex video platforms."""

    plugin_id = "yt_dlp"
    label = "yt-dlp (视频站点兼容)"
    description = "覆盖 YouTube / B站 / X / Vimeo / HLS 等 1000+ 站点，自动合并最佳 MP4 音画流"
    supported_hint = "YouTube / Bilibili / Vimeo / HLS 等视频页面"
    priority = 20

    def _resolve_cmd(self, env: dict[str, str]) -> list[str] | None:
        found = shutil.which("yt-dlp", path=env.get("PATH"))
        if found:
            return [found]
        try:
            import yt_dlp  # noqa: F401

            return [sys.executable, "-m", "yt_dlp"]
        except Exception:
            return None

    async def probe_capability(self, env: dict[str, str]) -> DownloaderPluginInfo:
        cmd = self._resolve_cmd(env)
        if not cmd:
            return DownloaderPluginInfo(
                id=self.plugin_id,
                label=self.label,
                available=False,
                supported_hint=self.supported_hint,
                hint="未安装 yt-dlp",
            )
        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                "--version",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                env=env,
            )
            out, _ = await asyncio.wait_for(proc.communicate(), timeout=6)
            ver = out.decode("utf-8", errors="replace").strip().splitlines()[0][:40] if out else ""
            return DownloaderPluginInfo(
                id=self.plugin_id,
                label=self.label,
                available=proc.returncode == 0,
                version=ver,
                supported_hint=self.supported_hint,
            )
        except Exception as exc:
            return DownloaderPluginInfo(
                id=self.plugin_id,
                label=self.label,
                available=False,
                supported_hint=self.supported_hint,
                hint=str(exc),
            )

    async def download(
        self,
        url: str,
        dest_dir: Path,
        *,
        env: dict[str, str],
        headers: dict[str, str] | None = None,
        filename_hint: str = "",
        emit: EmitFn | None = None,
        cancel_event: asyncio.Event | None = None,
        timeout_sec: int = 600,
    ) -> DownloadResult:
        cmd_base = self._resolve_cmd(env)
        if not cmd_base:
            raise RuntimeError("yt-dlp 未安装")

        dest_dir.mkdir(parents=True, exist_ok=True)
        before_files = {p.resolve() for p in dest_dir.rglob("*") if p.is_file()}
        out_tmpl = (
            str(dest_dir / _sanitize_filename(filename_hint))
            if filename_hint.strip()
            else str(dest_dir / "%(title).60B_%(id)s.%(ext)s")
        )
        cmd = [
            *cmd_base,
            "--no-playlist",
            "--newline",
            "-f",
            "bv*[ext=mp4]+ba[ext=m4a]/b[ext=mp4]/bv*+ba/b",
            "--merge-output-format",
            "mp4",
            "-o",
            out_tmpl,
        ]
        for k, v in (headers or {}).items():
            if k.strip() and v.strip():
                cmd.extend(["--add-header", f"{k.strip()}: {v.strip()}"])
        cmd.append(url)

        if emit:
            await emit("downloading", "download", "yt-dlp 开始解析并下载视频", url[:90], 0.08, {"plugin": self.plugin_id})

        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            env=env,
        )
        assert proc.stdout
        tail_lines: list[str] = []
        last_pct = -10
        pct_re = re.compile(r"\[download\]\s+(\d+(?:\.\d+)?)%")

        async def _read_out() -> None:
            nonlocal last_pct
            while True:
                raw = await proc.stdout.readline()  # type: ignore[union-attr]
                if not raw:
                    break
                line = raw.decode("utf-8", errors="replace").strip()
                if not line:
                    continue
                tail_lines.append(line)
                if len(tail_lines) > 40:
                    tail_lines.pop(0)
                m = pct_re.search(line)
                if m and emit:
                    pct = float(m.group(1))
                    if int(pct) - last_pct >= 12:
                        last_pct = int(pct)
                        frac = 0.08 + 0.16 * max(0.0, min(1.0, pct / 100.0))
                        await emit("downloading", "download", f"yt-dlp 下载中 {int(round(pct))}%", line[:120], round(frac, 3), {"plugin": self.plugin_id})

        async def _watch_cancel() -> None:
            if not cancel_event:
                return
            await cancel_event.wait()
            if proc.returncode is None:
                proc.terminate()

        t_out = asyncio.create_task(_read_out())
        t_can = asyncio.create_task(_watch_cancel())
        try:
            await asyncio.wait_for(proc.wait(), timeout=timeout_sec)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
            raise TimeoutError(f"yt-dlp 下载超时 ({timeout_sec}s)")
        finally:
            t_can.cancel()
            await asyncio.gather(t_out, return_exceptions=True)

        if cancel_event and cancel_event.is_set():
            raise asyncio.CancelledError("yt-dlp 下载已取消")
        if proc.returncode != 0:
            raise RuntimeError(f"yt-dlp 下载失败 (exit={proc.returncode}): {' | '.join(tail_lines[-5:])}")

        local_file = _pick_downloaded_media_file(dest_dir, before_files=before_files)
        if not local_file:
            raise RuntimeError("yt-dlp 执行完成但未找到下载的视频文件")
        size_bytes = local_file.stat().st_size
        if emit:
            await emit("downloading", "download", "yt-dlp 下载完成", f"{local_file.name} · {size_bytes / (1024 * 1024):.2f} MB", 0.24, {"plugin": self.plugin_id})
        return DownloadResult(
            local_path=local_file,
            plugin_id=self.plugin_id,
            source_url=url,
            filename=local_file.name,
            file_size_bytes=size_bytes,
            title=local_file.stem,
        )


class DirectHttpDownloaderAdapter(MediaDownloaderAdapter):
    """Lightweight streaming HTTP/HTTPS downloader for direct MP4/MOV/WebM URLs."""

    plugin_id = "direct_http"
    label = "HTTP 直链流式下载"
    description = "轻量零外部依赖，适合直链 MP4 / MOV / OSS / S3 签名链接"
    supported_hint = "直链 .mp4 / .mov / .webm / 对象存储签名 URL"
    priority = 30

    async def probe_capability(self, env: dict[str, str]) -> DownloaderPluginInfo:
        return DownloaderPluginInfo(
            id=self.plugin_id,
            label=self.label,
            available=True,
            version="builtin-httpx",
            supported_hint=self.supported_hint,
        )

    async def download(
        self,
        url: str,
        dest_dir: Path,
        *,
        env: dict[str, str],
        headers: dict[str, str] | None = None,
        filename_hint: str = "",
        emit: EmitFn | None = None,
        cancel_event: asyncio.Event | None = None,
        timeout_sec: int = 600,
    ) -> DownloadResult:
        dest_dir.mkdir(parents=True, exist_ok=True)
        parsed = urlparse(url)
        guessed = filename_hint.strip() or Path(unquote(parsed.path)).name or "source.mp4"
        if "." not in guessed:
            guessed += ".mp4"
        safe_name = _sanitize_filename(guessed, default="source.mp4")

        if emit:
            await emit("downloading", "download", "HTTP 直链开始流式下载", f"{safe_name}", 0.08, {"plugin": self.plugin_id})

        req_headers = {"User-Agent": "Reelduct/1.4 (+https://reelduct.agentrib.com)"}
        for k, v in (headers or {}).items():
            if k.strip() and v.strip():
                req_headers[k.strip()] = v.strip()

        dest_path = dest_dir / safe_name
        tmp_path = dest_path.with_suffix(dest_path.suffix + ".part")
        total_written = 0
        try:
            async with httpx.AsyncClient(follow_redirects=True, timeout=httpx.Timeout(timeout_sec, connect=20.0)) as client:
                async with client.stream("GET", url, headers=req_headers) as resp:
                    resp.raise_for_status()
                    ctype = (resp.headers.get("content-type") or "").lower()
                    if "text/html" in ctype:
                        raise RuntimeError("该链接返回的是 HTML 网页而非直接视频流，请使用 Ghost-Downloader-3 或 yt-dlp 插件")
                    cd = resp.headers.get("content-disposition") or ""
                    m_cd = re.search(r'filename="?([^";]+)"?', cd)
                    if m_cd and not filename_hint.strip():
                        safe_name = _sanitize_filename(m_cd.group(1), default=safe_name)
                        dest_path = dest_dir / safe_name
                        tmp_path = dest_path.with_suffix(dest_path.suffix + ".part")
                    total_len = int(resp.headers.get("content-length") or 0)
                    last_pct = -15
                    with tmp_path.open("wb") as fh:
                        async for chunk in resp.aiter_bytes(chunk_size=1024 * 512):
                            if cancel_event and cancel_event.is_set():
                                raise asyncio.CancelledError("HTTP 下载已取消")
                            fh.write(chunk)
                            total_written += len(chunk)
                            if total_len > 0 and emit:
                                pct = int(round(total_written * 100 / total_len))
                                if pct - last_pct >= 15:
                                    last_pct = pct
                                    frac = 0.08 + 0.16 * min(1.0, total_written / float(total_len))
                                    await emit(
                                        "downloading",
                                        "download",
                                        f"HTTP 直链下载中 {pct}%",
                                        f"{safe_name} ({total_written / (1024 * 1024):.1f}/{total_len / (1024 * 1024):.1f} MB)",
                                        round(frac, 3),
                                        {"plugin": self.plugin_id},
                                    )
            if total_written == 0:
                raise RuntimeError("下载得到空文件 (0 bytes)")
            tmp_path.replace(dest_path)
        finally:
            if tmp_path.exists():
                tmp_path.unlink(missing_ok=True)

        if emit:
            await emit("downloading", "download", "HTTP 直链下载完成", f"{dest_path.name} · {total_written / (1024 * 1024):.2f} MB", 0.24, {"plugin": self.plugin_id})
        return DownloadResult(
            local_path=dest_path,
            plugin_id=self.plugin_id,
            source_url=url,
            filename=dest_path.name,
            file_size_bytes=total_written,
            title=dest_path.stem,
        )


class CustomDownloaderAdapter(MediaDownloaderAdapter):
    """Declarative custom downloader CLI loaded from `~/Reelduct/downloaders.json`."""

    priority = 40

    def __init__(self, spec: dict[str, Any]) -> None:
        self.spec = spec
        self.plugin_id = str(spec["id"]).strip()
        self.label = str(spec.get("label") or self.plugin_id)
        self.description = str(spec.get("description") or "自定义下载器插件")
        self.supported_hint = str(spec.get("supported_hint") or "自定义 CLI 下载插件")
        self.binary = str(spec["binary"]).strip()
        self.args_template: list[str] = [str(a) for a in (spec.get("args") or ["{url}"])]
        self.version_args: list[str] = [str(a) for a in (spec.get("version_args") or ["--version"])]

    def _resolve_bin(self, env: dict[str, str]) -> str | None:
        if Path(self.binary).is_file():
            return self.binary
        return shutil.which(self.binary, path=env.get("PATH"))

    async def probe_capability(self, env: dict[str, str]) -> DownloaderPluginInfo:
        resolved = self._resolve_bin(env)
        if not resolved:
            return DownloaderPluginInfo(
                id=self.plugin_id,
                label=self.label,
                available=False,
                supported_hint=self.supported_hint,
                hint=f"未找到可执行文件: {self.binary}",
            )
        ver = "custom"
        try:
            proc = await asyncio.create_subprocess_exec(
                resolved,
                *self.version_args,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                env=env,
            )
            out, _ = await asyncio.wait_for(proc.communicate(), timeout=5)
            if proc.returncode == 0 and out:
                ver = out.decode("utf-8", errors="replace").strip().splitlines()[0][:48]
        except Exception:
            pass
        return DownloaderPluginInfo(
            id=self.plugin_id,
            label=self.label,
            available=True,
            version=ver,
            supported_hint=self.supported_hint,
        )

    async def download(
        self,
        url: str,
        dest_dir: Path,
        *,
        env: dict[str, str],
        headers: dict[str, str] | None = None,
        filename_hint: str = "",
        emit: EmitFn | None = None,
        cancel_event: asyncio.Event | None = None,
        timeout_sec: int = 600,
    ) -> DownloadResult:
        resolved = self._resolve_bin(env)
        if not resolved:
            raise RuntimeError(f"自定义下载器 {self.plugin_id} 可执行文件不存在: {self.binary}")
        dest_dir.mkdir(parents=True, exist_ok=True)
        before_files = {p.resolve() for p in dest_dir.rglob("*") if p.is_file()}
        fname = _sanitize_filename(filename_hint or "source.mp4")
        dest_path = dest_dir / fname
        cmd = [
            resolved,
            *[
                a.replace("{url}", url)
                .replace("{dest_dir}", str(dest_dir))
                .replace("{filename}", fname)
                .replace("{dest_path}", str(dest_path))
                for a in self.args_template
            ],
        ]
        if emit:
            await emit("downloading", "download", f"自定义下载器 {self.label} 启动", url[:90], 0.10, {"plugin": self.plugin_id})
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            cwd=str(dest_dir),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            env=env,
        )
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout_sec)
        if proc.returncode != 0:
            raise RuntimeError(f"自定义下载器 {self.plugin_id} 失败 (exit={proc.returncode}): {out.decode('utf-8', errors='replace')[-300:]}")
        local_file = _pick_downloaded_media_file(dest_dir, preferred_name=fname, before_files=before_files)
        if not local_file:
            raise RuntimeError(f"自定义下载器 {self.plugin_id} 执行完成但未产出视频文件")
        return DownloadResult(
            local_path=local_file,
            plugin_id=self.plugin_id,
            source_url=url,
            filename=local_file.name,
            file_size_bytes=local_file.stat().st_size,
            title=local_file.stem,
        )


def load_custom_downloaders(agent_home: Path) -> list[CustomDownloaderAdapter]:
    """Load optional declarative downloader plugins from `~/Reelduct/downloaders.json`."""
    cfg_path = agent_home / "downloaders.json"
    if not cfg_path.is_file():
        return []
    try:
        raw = json.loads(cfg_path.read_text(encoding="utf-8"))
    except Exception:
        return []
    entries = raw if isinstance(raw, list) else (raw.get("downloaders") if isinstance(raw, dict) else [])
    if not isinstance(entries, list):
        return []
    adapters: list[CustomDownloaderAdapter] = []
    reserved = {"auto", "ghost_downloader", "yt_dlp", "direct_http"}
    for item in entries:
        if not isinstance(item, dict):
            continue
        pid = str(item.get("id") or "").strip()
        binary = str(item.get("binary") or "").strip()
        if not pid or not binary or pid in reserved:
            continue
        adapters.append(CustomDownloaderAdapter(item))
    return adapters


class DownloaderRegistry:
    """Pluggable registry managing Ghost-Downloader-3, yt-dlp, Direct HTTP, and custom CLI downloaders."""

    def __init__(
        self,
        *,
        ghd_bin: str = "ghd",
        agent_home: Path | None = None,
        extra_adapters: list[MediaDownloaderAdapter] | None = None,
    ) -> None:
        self._adapters: dict[str, MediaDownloaderAdapter] = {}
        self.register(GhostDownloaderAdapter(ghd_bin=ghd_bin))
        self.register(YtDlpDownloaderAdapter())
        self.register(DirectHttpDownloaderAdapter())
        if agent_home:
            for custom in load_custom_downloaders(agent_home):
                self.register(custom)
        for adapter in extra_adapters or []:
            self.register(adapter)

    def register(self, adapter: MediaDownloaderAdapter) -> None:
        self._adapters[adapter.plugin_id] = adapter

    def unregister(self, plugin_id: str) -> None:
        self._adapters.pop(plugin_id, None)

    def get(self, plugin_id: str) -> MediaDownloaderAdapter | None:
        return self._adapters.get(plugin_id)

    def ordered_adapters(self) -> list[MediaDownloaderAdapter]:
        return sorted(self._adapters.values(), key=lambda a: (a.priority, a.plugin_id))

    async def probe_all(self, env: dict[str, str]) -> list[DownloaderPluginInfo]:
        results: list[DownloaderPluginInfo] = []
        for adapter in self.ordered_adapters():
            results.append(await adapter.probe_capability(env))
        return results

    async def download(
        self,
        url: str,
        dest_dir: Path,
        *,
        plugin_id: str = "auto",
        env: dict[str, str],
        headers: dict[str, str] | None = None,
        filename_hint: str = "",
        emit: EmitFn | None = None,
        cancel_event: asyncio.Event | None = None,
        timeout_sec: int = 600,
        allow_private: bool = False,
    ) -> DownloadResult:
        safe_url = validate_download_url(url, allow_private=allow_private)
        req = (plugin_id or "auto").strip() or "auto"

        if req != "auto":
            adapter = self.get(req)
            if not adapter:
                raise RuntimeError(f"未注册的下载器插件: {req}")
            cap = await adapter.probe_capability(env)
            if not cap.available:
                raise RuntimeError(f"所选下载器插件「{adapter.label}」当前不可用: {cap.hint}")
            return await adapter.download(
                safe_url,
                dest_dir,
                env=env,
                headers=headers,
                filename_hint=filename_hint,
                emit=emit,
                cancel_event=cancel_event,
                timeout_sec=timeout_sec,
            )

        # Auto mode: prioritize Ghost-Downloader-3 -> yt-dlp -> Direct HTTP -> custom
        errors: list[str] = []
        for adapter in self.ordered_adapters():
            if not adapter.can_handle(safe_url):
                continue
            cap = await adapter.probe_capability(env)
            if not cap.available:
                continue
            try:
                return await adapter.download(
                    safe_url,
                    dest_dir,
                    env=env,
                    headers=headers,
                    filename_hint=filename_hint,
                    emit=emit,
                    cancel_event=cancel_event,
                    timeout_sec=timeout_sec,
                )
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                errors.append(f"{adapter.plugin_id}: {exc}")
                if emit:
                    await emit(
                        "downloading",
                        "download",
                        f"{adapter.label} 尝试失败，切换备选下载插件",
                        str(exc)[:260],
                        0.12,
                        {"plugin": adapter.plugin_id},
                    )
        raise RuntimeError(f"所有可用下载器插件均未能获取视频: {'; '.join(errors) or '无可用下载器'}")


async def pull_uploaded_video(
    *,
    config: AgentConfig,
    upload_id: str,
    dest_dir: Path,
    filename_hint: str = "",
    emit: EmitFn | None = None,
    cancel_event: asyncio.Event | None = None,
    timeout_sec: int = 600,
) -> DownloadResult:
    """Pull a user-uploaded source video from the Reelduct control plane using node bearer auth."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    safe_name = _sanitize_filename(filename_hint or f"{upload_id}.mp4", default=f"{upload_id}.mp4")
    dest_path = dest_dir / safe_name
    url = f"{config.server_url}/api/node/uploads/{upload_id}"

    if emit:
        await emit(
            "downloading",
            "download",
            "拉取云端暂存的本地上传视频",
            f"upload_id={upload_id} · {safe_name}",
            0.10,
            {"source": "local_upload", "upload_id": upload_id},
        )

    if config.bind_interface:
        parsed = urlparse(url)
        host = parsed.hostname or ""
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        curl_cmd = [
            "curl",
            "-fsSL",
            "--noproxy",
            "*",
            "--interface",
            config.bind_interface,
            "-H",
            f"Authorization: Bearer {config.node_token}",
            "-o",
            str(dest_path),
        ]
        if config.server_ip and host:
            curl_cmd.extend(["--resolve", f"{host}:{port}:{config.server_ip}"])
        curl_cmd.append(url)
        proc = await asyncio.create_subprocess_exec(
            *curl_cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        _, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout_sec)
        if proc.returncode != 0:
            raise RuntimeError(
                f"从云端拉取上传视频失败 (curl exit={proc.returncode}): {stderr.decode('utf-8', errors='replace')[:300]}"
            )
    else:
        tmp_path = dest_path.with_suffix(dest_path.suffix + ".part")
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(timeout_sec, connect=20.0)) as client:
                async with client.stream(
                    "GET",
                    url,
                    headers={"Authorization": f"Bearer {config.node_token}"},
                ) as resp:
                    resp.raise_for_status()
                    with tmp_path.open("wb") as fh:
                        async for chunk in resp.aiter_bytes(chunk_size=1024 * 512):
                            if cancel_event and cancel_event.is_set():
                                raise asyncio.CancelledError("拉取上传视频已取消")
                            fh.write(chunk)
            tmp_path.replace(dest_path)
        finally:
            if tmp_path.exists():
                tmp_path.unlink(missing_ok=True)

    if not dest_path.is_file() or dest_path.stat().st_size == 0:
        raise RuntimeError(f"拉取的上传视频为空或不存在: {upload_id}")

    size_bytes = dest_path.stat().st_size
    if emit:
        await emit(
            "downloading",
            "download",
            "上传素材拉取完成",
            f"{dest_path.name} · {size_bytes / (1024 * 1024):.2f} MB",
            0.24,
            {"source": "local_upload", "size_bytes": size_bytes},
        )
    return DownloadResult(
        local_path=dest_path,
        plugin_id="local_upload",
        source_url=f"upload://{upload_id}",
        filename=dest_path.name,
        file_size_bytes=size_bytes,
        title=dest_path.stem,
        extra={"upload_id": upload_id},
    )
