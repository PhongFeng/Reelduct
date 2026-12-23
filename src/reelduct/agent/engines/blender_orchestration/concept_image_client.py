"""Token Plan / DashScope multimodal concept image client (qwen-image-3.0-pro / wan2.7-image-pro)."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from reelduct.agent.engines.native_multimodal.dashscope_video import (
    DEFAULT_DIRECT_API_BASE_URL,
    mask_secret_text,
)


def resolve_concept_image_size(aspect_ratio: str) -> str:
    if aspect_ratio == "9:16":
        return "768*1344"
    if aspect_ratio == "3:4":
        return "960*1280"
    return "1328*1328" if aspect_ratio == "1:1" else "1344*768"


@dataclass
class ConceptImageResult:
    asset_id: str
    model: str
    local_path: Path
    remote_url: str
    width: int = 0
    height: int = 0


def _extract_image_url(body: dict[str, Any]) -> str:
    output = body.get("output") if isinstance(body, dict) else {}
    if not isinstance(output, dict):
        return ""
    # DashScope multimodal-generation format: output.choices[0].message.content[*].image
    choices = output.get("choices") or []
    if isinstance(choices, list):
        for ch in choices:
            if not isinstance(ch, dict):
                continue
            msg = ch.get("message") or {}
            content = msg.get("content") or []
            if isinstance(content, list):
                for item in content:
                    if isinstance(item, dict):
                        u = str(item.get("image") or item.get("url") or "").strip()
                        if u.startswith(("http://", "https://")):
                            return u
    # Fallback results[] format
    results = output.get("results") or []
    if isinstance(results, list):
        for item in results:
            if isinstance(item, dict):
                u = str(item.get("url") or item.get("image") or "").strip()
                if u.startswith(("http://", "https://")):
                    return u
    direct = str(output.get("image_url") or output.get("url") or "").strip()
    return direct if direct.startswith(("http://", "https://")) else ""


class ConceptImageClient:
    """Generates character turnarounds & scene concept art via Token Plan / DashScope API."""

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str = DEFAULT_DIRECT_API_BASE_URL,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.api_key = api_key.strip()
        if not self.api_key:
            raise ValueError("未配置概念图生图 API Key（Token Plan / DashScope）")
        self.base_url = (base_url.strip() or DEFAULT_DIRECT_API_BASE_URL).rstrip("/")
        self._transport = transport

    def _client(self, timeout: float = 90.0) -> httpx.AsyncClient:
        kwargs: dict[str, Any] = {"timeout": timeout}
        if self._transport is not None:
            kwargs["transport"] = self._transport
        return httpx.AsyncClient(**kwargs)

    async def generate_image(
        self,
        *,
        asset_id: str,
        prompt: str,
        dest_path: Path,
        model: str = "qwen-image-3.0-pro",
        aspect_ratio: str = "16:9",
        reference_image_url: str = "",
    ) -> ConceptImageResult:
        size = resolve_concept_image_size(aspect_ratio)
        user_content: list[dict[str, Any]] = []
        if reference_image_url.strip():
            user_content.append({"image": reference_image_url.strip()})
        user_content.append({"text": prompt.strip()})

        payload: dict[str, Any] = {
            "model": model.strip() or "qwen-image-3.0-pro",
            "input": {
                "messages": [
                    {
                        "role": "user",
                        "content": user_content,
                    }
                ]
            },
            "parameters": {
                "size": size,
                "prompt_extend": True,
                "watermark": False,
            },
        }
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        endpoint = f"{self.base_url}/services/aigc/multimodal-generation/generation"

        async with self._client(timeout=120.0) as client:
            try:
                resp = await client.post(endpoint, headers=headers, json=payload)
                resp.raise_for_status()
            except httpx.HTTPError as exc:
                detail = mask_secret_text(f"{exc} | {getattr(getattr(exc, 'response', None), 'text', '')[:300]}")
                raise RuntimeError(f"概念参考图生成失败 ({asset_id}): {detail}") from exc

            body = resp.json()
            img_url = _extract_image_url(body)

            # Handle async task response if the provider returns task_id instead of sync URL
            if not img_url and isinstance(body.get("output"), dict) and body["output"].get("task_id"):
                task_id = str(body["output"]["task_id"])
                poll_url = f"{self.base_url}/tasks/{task_id}"
                for _ in range(40):
                    await asyncio.sleep(3.0)
                    p_resp = await client.get(poll_url, headers={"Authorization": f"Bearer {self.api_key}"})
                    p_resp.raise_for_status()
                    p_body = p_resp.json()
                    img_url = _extract_image_url(p_body)
                    if img_url:
                        break
                    status = str((p_body.get("output") or {}).get("task_status") or "").upper()
                    if status in ("FAILED", "CANCELED", "ERROR"):
                        raise RuntimeError(f"概念图异步任务失败 ({task_id}): {mask_secret_text(str(p_body)[:260])}")

            if not img_url:
                raise RuntimeError(f"生图接口未返回图像 URL ({asset_id}): {mask_secret_text(str(body)[:260])}")

            dest_path.parent.mkdir(parents=True, exist_ok=True)
            dl_resp = await client.get(img_url, follow_redirects=True, timeout=90.0)
            dl_resp.raise_for_status()
            if len(dl_resp.content) < 256:
                raise RuntimeError(f"下载的概念图文件过小 ({asset_id})")
            dest_path.write_bytes(dl_resp.content)

            width, height = 0, 0
            try:
                from PIL import Image

                with Image.open(dest_path) as im:
                    width, height = im.size
            except Exception:
                pass

            return ConceptImageResult(
                asset_id=asset_id,
                model=payload["model"],
                local_path=dest_path,
                remote_url=img_url,
                width=width,
                height=height,
            )
