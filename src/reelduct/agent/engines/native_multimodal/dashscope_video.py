"""Direct Alibaba Cloud DashScope / Token Plan async video synthesis HTTP client."""
from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from reelduct.agent.engines.base import EmitFn
from reelduct.core.models import ASPECT_RATIOS, NATIVE_VIDEO_MODEL_BY_ID

DEFAULT_DIRECT_API_BASE_URL = "https://token-plan.cn-beijing.maas.aliyuncs.com/api/v1"
_SECRET_RE = re.compile(r"(sk-[a-zA-Z0-9_-]{4,}|Bearer\s+[a-zA-Z0-9._-]+)", re.IGNORECASE)


def mask_secret_text(text: str) -> str:
    return _SECRET_RE.sub("[REDACTED_KEY]", text or "")


def mask_api_key(api_key: str) -> str:
    k = (api_key or "").strip()
    if not k:
        return ""
    if len(k) <= 8:
        return "****"
    return f"{k[:6]}****{k[-4:]}"


def resolve_dashscope_size(aspect_ratio: str, resolution: str) -> str:
    tier = (resolution or "720P").upper()
    if aspect_ratio == "9:16":
        return "1080*1920" if tier == "1080P" else "720*1280"
    if aspect_ratio == "3:4":
        return "1080*1440" if tier == "1080P" else "720*960"
    # Default 16:9
    return "1920*1080" if tier == "1080P" else "1280*720"


def resolve_dashscope_model(video_model: str, override: str = "") -> str:
    if override.strip():
        return override.strip()
    spec = NATIVE_VIDEO_MODEL_BY_ID.get(video_model)
    return spec.dashscope_model_id if spec else "happywan"


@dataclass
class DirectVideoShotResult:
    shot_id: str
    task_id: str
    model: str
    video_url: str
    local_path: Path
    status: str = "SUCCEEDED"


class DashScopeVideoClient:
    """Async client for DashScope / Token Plan video-synthesis submit -> poll -> download."""

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str = DEFAULT_DIRECT_API_BASE_URL,
        transport: httpx.AsyncBaseTransport | None = None,
        poll_interval_sec: float = 6.0,
        max_poll_sec: float = 900.0,
    ) -> None:
        self.api_key = api_key.strip()
        if not self.api_key:
            raise ValueError("未配置直连视频 API Key，请在算力节点配置中填入 API Key 或切换为 Qoder Agent 模式。")
        self.base_url = (base_url.strip() or DEFAULT_DIRECT_API_BASE_URL).rstrip("/")
        self._transport = transport
        self.poll_interval_sec = poll_interval_sec
        self.max_poll_sec = max_poll_sec

    def _headers(self, *, async_enable: bool = False) -> dict[str, str]:
        h = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        if async_enable:
            h["X-DashScope-Async"] = "enable"
        return h

    def _client(self, timeout: float = 60.0) -> httpx.AsyncClient:
        kwargs: dict[str, Any] = {"timeout": timeout}
        if self._transport is not None:
            kwargs["transport"] = self._transport
        return httpx.AsyncClient(**kwargs)

    async def generate_shot(
        self,
        *,
        shot_id: str,
        prompt: str,
        model: str,
        aspect_ratio: str,
        resolution: str,
        duration_sec: int,
        audio: bool,
        dest_path: Path,
        img_url: str | None = None,
        emit: EmitFn | None = None,
        cancel_event: asyncio.Event | None = None,
    ) -> DirectVideoShotResult:
        """Submit an async video synthesis job, poll until completion, and download MP4."""
        size_str = resolve_dashscope_size(aspect_ratio, resolution)
        clamped_dur = max(2, min(45, int(duration_sec or 5)))
        spec_ratio = ASPECT_RATIOS.get(aspect_ratio)  # type: ignore[arg-type]

        input_obj: dict[str, Any] = {"prompt": prompt.strip()}
        if img_url:
            input_obj["img_url"] = img_url

        payload: dict[str, Any] = {
            "model": model,
            "input": input_obj,
            "parameters": {
                "resolution": (resolution or "720P").upper(),
                "size": size_str,
                "duration": clamped_dur,
                "audio": bool(audio),
                "prompt_extend": True,
            },
        }

        submit_url = f"{self.base_url}/services/aigc/video-generation/video-synthesis"
        if emit:
            await emit(
                "rendering",
                "videogen",
                f"直连提交镜头 {shot_id} ({model})",
                f"{size_str} · {clamped_dur}s · {'原生音频' if audio else '无声'} · {spec_ratio.ratio if spec_ratio else aspect_ratio}",
                None,
                {"provider": "direct_api", "model": model, "shot_id": shot_id},
            )

        async with self._client(timeout=60.0) as client:
            try:
                resp = await client.post(submit_url, headers=self._headers(async_enable=True), json=payload)
                resp.raise_for_status()
            except httpx.HTTPError as exc:
                detail = mask_secret_text(f"{exc} | {getattr(getattr(exc, 'response', None), 'text', '')[:300]}")
                raise RuntimeError(f"直连视频 API 提交失败 ({shot_id}): {detail}") from exc

            body = resp.json()
            output = body.get("output") if isinstance(body, dict) else {}
            task_id = str((output or {}).get("task_id") or body.get("task_id") or "").strip()
            if not task_id:
                raise RuntimeError(f"直连视频 API 未返回 task_id: {mask_secret_text(str(body)[:300])}")

            if emit:
                await emit(
                    "rendering",
                    "videogen",
                    f"镜头 {shot_id} 异步任务已排队",
                    f"task_id={task_id}",
                    None,
                    {"task_id": task_id, "shot_id": shot_id},
                )

            # Poll task status
            poll_url = f"{self.base_url}/tasks/{task_id}"
            elapsed = 0.0
            interval = self.poll_interval_sec
            video_url = ""
            poll_count = 0

            while elapsed < self.max_poll_sec:
                if cancel_event and cancel_event.is_set():
                    raise asyncio.CancelledError("Cancelled while polling direct video API")
                await asyncio.sleep(interval)
                elapsed += interval
                poll_count += 1
                interval = min(15.0, interval * 1.25)

                try:
                    p_resp = await client.get(poll_url, headers=self._headers(async_enable=False))
                    p_resp.raise_for_status()
                except httpx.HTTPError as exc:
                    detail = mask_secret_text(str(exc))
                    if emit:
                        await emit("rendering", "log", f"轮询重试 ({shot_id})", detail[:200], None, None)
                    continue

                p_body = p_resp.json()
                p_out = p_body.get("output") if isinstance(p_body, dict) else {}
                task_status = str((p_out or {}).get("task_status") or p_body.get("status") or "").upper()

                if task_status in ("SUCCEEDED", "COMPLETED", "SUCCESS"):
                    video_url = str(
                        (p_out or {}).get("video_url")
                        or (p_out or {}).get("url")
                        or ((p_out or {}).get("results") or [{}])[0].get("url", "")
                    ).strip()
                    if not video_url:
                        raise RuntimeError(f"任务 {task_id} 已完成但未返回 video_url: {p_body}")
                    break

                if task_status in ("FAILED", "CANCELED", "CANCELLED", "ERROR"):
                    err_msg = str((p_out or {}).get("message") or (p_out or {}).get("code") or p_body)
                    raise RuntimeError(f"直连视频生成失败 ({shot_id}, task={task_id}): {mask_secret_text(err_msg)[:300]}")

                if emit and (poll_count == 1 or poll_count % 2 == 0):
                    await emit(
                        "rendering",
                        "videogen",
                        f"镜头 {shot_id} 生成中 ({task_status or 'RUNNING'})",
                        f"task_id={task_id} · 已等待 {int(elapsed)}s",
                        None,
                        {"task_id": task_id, "status": task_status},
                    )

            if not video_url:
                raise TimeoutError(f"直连视频任务 {task_id} ({shot_id}) 在 {int(self.max_poll_sec)}s 内未完成")

            if emit:
                await emit("rendering", "videogen", f"下载镜头 {shot_id} 成片", f"task_id={task_id}", None, None)

            dest_path.parent.mkdir(parents=True, exist_ok=True)
            tmp_path = dest_path.with_suffix(".tmp.mp4")
            try:
                async with client.stream("GET", video_url, follow_redirects=True, timeout=180.0) as dl:
                    dl.raise_for_status()
                    with tmp_path.open("wb") as fh:
                        async for chunk in dl.aiter_bytes(65536):
                            if cancel_event and cancel_event.is_set():
                                raise asyncio.CancelledError("Cancelled during video download")
                            fh.write(chunk)
            except httpx.HTTPError as exc:
                tmp_path.unlink(missing_ok=True)
                raise RuntimeError(f"下载直连生成视频失败 ({shot_id}): {mask_secret_text(str(exc))}") from exc

            if not tmp_path.is_file() or tmp_path.stat().st_size < 1024:
                tmp_path.unlink(missing_ok=True)
                raise RuntimeError(f"下载的视频文件过小或为空 ({shot_id})")
            tmp_path.replace(dest_path)

            return DirectVideoShotResult(
                shot_id=shot_id,
                task_id=task_id,
                model=model,
                video_url=video_url,
                local_path=dest_path,
            )
