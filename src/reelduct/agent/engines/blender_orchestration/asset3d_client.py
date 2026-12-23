"""Optional pluggable Image-to-3D + Auto-Rigging client (Tripo3D / Meshy API)."""
from __future__ import annotations

import asyncio
import base64
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from reelduct.agent.engines.native_multimodal.dashscope_video import mask_secret_text


@dataclass
class Generated3DAsset:
    asset_id: str
    provider: str
    glb_path: Path
    rigged: bool = False
    task_id: str = ""


class ExternalAsset3DClient:
    """Optional Image-to-3D + Auto-Rigging client supporting Meshy or Tripo3D API keys.

    When unconfigured, Reelduct seamlessly uses Codex/Agent procedural Blender modeling + Poly Haven CC0.
    """

    def __init__(
        self,
        *,
        provider: str = "",
        api_key: str = "",
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.provider = provider.strip().lower()
        self.api_key = api_key.strip()
        self._transport = transport

    @property
    def configured(self) -> bool:
        return bool(self.api_key and self.provider in ("meshy", "tripo3d"))

    def _client(self, timeout: float = 60.0) -> httpx.AsyncClient:
        kwargs: dict[str, Any] = {"timeout": timeout}
        if self._transport is not None:
            kwargs["transport"] = self._transport
        return httpx.AsyncClient(**kwargs)

    async def image_to_glb(
        self,
        *,
        asset_id: str,
        image_path: Path,
        dest_glb: Path,
        auto_rig: bool = True,
    ) -> Generated3DAsset:
        if not self.configured:
            raise RuntimeError("未配置外部 3D 生成 API（Tripo3D / Meshy），请使用 Blender 程序化建模与 Poly Haven 资产。")
        if not image_path.is_file():
            raise FileNotFoundError(f"Concept image not found: {image_path}")
        if self.provider == "meshy":
            return await self._meshy_image_to_glb(asset_id, image_path, dest_glb, auto_rig=auto_rig)
        return await self._tripo_image_to_glb(asset_id, image_path, dest_glb, auto_rig=auto_rig)

    async def _meshy_image_to_glb(
        self, asset_id: str, image_path: Path, dest_glb: Path, *, auto_rig: bool
    ) -> Generated3DAsset:
        b64 = base64.b64encode(image_path.read_bytes()).decode("ascii")
        data_uri = f"data:image/png;base64,{b64}"
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        async with self._client() as client:
            resp = await client.post(
                "https://api.meshy.ai/openapi/v1/image-to-3d",
                headers=headers,
                json={"image_url": data_uri, "enable_pbr": True, "should_texture": True},
            )
            resp.raise_for_status()
            task_id = str(resp.json().get("result") or "")
            if not task_id:
                raise RuntimeError("Meshy image-to-3d did not return task id")
            glb_url = await self._poll_meshy(client, headers, f"https://api.meshy.ai/openapi/v1/image-to-3d/{task_id}")
            rigged = False
            if auto_rig:
                rig_resp = await client.post(
                    "https://api.meshy.ai/openapi/v1/rigging",
                    headers=headers,
                    json={"input_task_id": task_id},
                )
                if rig_resp.status_code < 400 and rig_resp.json().get("result"):
                    rig_id = str(rig_resp.json()["result"])
                    rig_url = await self._poll_meshy(client, headers, f"https://api.meshy.ai/openapi/v1/rigging/{rig_id}")
                    if rig_url:
                        glb_url = rig_url
                        rigged = True
            await self._download(client, glb_url, dest_glb)
            return Generated3DAsset(asset_id=asset_id, provider="meshy", glb_path=dest_glb, rigged=rigged, task_id=task_id)

    async def _poll_meshy(self, client: httpx.AsyncClient, headers: dict[str, str], url: str) -> str:
        for _ in range(90):
            await asyncio.sleep(4.0)
            r = await client.get(url, headers=headers)
            r.raise_for_status()
            data = r.json()
            status = str(data.get("status") or "").upper()
            if status == "SUCCEEDED":
                urls = data.get("model_urls") or data.get("result") or {}
                if isinstance(urls, dict):
                    return str(urls.get("glb") or urls.get("rigged_character_glb_url") or "")
                return ""
            if status in ("FAILED", "EXPIRED", "CANCELED"):
                raise RuntimeError(f"Meshy task failed: {mask_secret_text(str(data)[:240])}")
        raise TimeoutError("Meshy 3D generation timed out")

    async def _tripo_image_to_glb(
        self, asset_id: str, image_path: Path, dest_glb: Path, *, auto_rig: bool
    ) -> Generated3DAsset:
        headers = {"Authorization": f"Bearer {self.api_key}"}
        async with self._client() as client:
            with image_path.open("rb") as fh:
                up = await client.post(
                    "https://api.tripo3d.ai/v2/openapi/upload",
                    headers=headers,
                    files={"file": (image_path.name, fh, "image/png")},
                )
            up.raise_for_status()
            img_token = str((up.json().get("data") or {}).get("image_token") or "")
            if not img_token:
                raise RuntimeError("Tripo3D upload returned no image_token")
            sub = await client.post(
                "https://api.tripo3d.ai/v2/openapi/task",
                headers={**headers, "Content-Type": "application/json"},
                json={"type": "image_to_model", "file": {"type": "png", "file_token": img_token}},
            )
            sub.raise_for_status()
            task_id = str((sub.json().get("data") or {}).get("task_id") or "")
            glb_url = await self._poll_tripo(client, headers, task_id)
            rigged = False
            if auto_rig and task_id:
                rig_sub = await client.post(
                    "https://api.tripo3d.ai/v2/openapi/task",
                    headers={**headers, "Content-Type": "application/json"},
                    json={"type": "animate_rig", "original_model_task_id": task_id, "out_format": "glb"},
                )
                if rig_sub.status_code < 400:
                    rig_id = str((rig_sub.json().get("data") or {}).get("task_id") or "")
                    if rig_id:
                        rig_url = await self._poll_tripo(client, headers, rig_id)
                        if rig_url:
                            glb_url = rig_url
                            rigged = True
            await self._download(client, glb_url, dest_glb)
            return Generated3DAsset(asset_id=asset_id, provider="tripo3d", glb_path=dest_glb, rigged=rigged, task_id=task_id)

    async def _poll_tripo(self, client: httpx.AsyncClient, headers: dict[str, str], task_id: str) -> str:
        for _ in range(90):
            await asyncio.sleep(4.0)
            r = await client.get(f"https://api.tripo3d.ai/v2/openapi/task/{task_id}", headers=headers)
            r.raise_for_status()
            data = (r.json().get("data") or {})
            status = str(data.get("status") or "").lower()
            if status == "success":
                out = data.get("output") or {}
                return str(out.get("pbr_model") or out.get("model") or out.get("base_model") or "")
            if status in ("failed", "cancelled", "unknown"):
                raise RuntimeError(f"Tripo3D task failed: {mask_secret_text(str(data)[:240])}")
        raise TimeoutError("Tripo3D generation timed out")

    @staticmethod
    async def _download(client: httpx.AsyncClient, url: str, dest: Path) -> None:
        if not url:
            raise RuntimeError("3D provider returned empty GLB URL")
        dest.parent.mkdir(parents=True, exist_ok=True)
        resp = await client.get(url, follow_redirects=True, timeout=120.0)
        resp.raise_for_status()
        dest.write_bytes(resp.content)
