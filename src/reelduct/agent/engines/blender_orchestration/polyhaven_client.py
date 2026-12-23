"""CC0 Poly Haven asset search & local disk cache client (HDRIs, PBR textures, 3D models)."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import httpx

POLYHAVEN_API_BASE = "https://api.polyhaven.com"
USER_AGENT = "Reelduct-Studio/0.1 (Blender5.3-MCP)"


class PolyHavenClient:
    """Fetches free CC0 HDRIs, PBR textures, and GLTF models from Poly Haven with disk caching."""

    def __init__(
        self,
        cache_dir: Path,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.cache_dir = cache_dir
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._transport = transport

    def _client(self, timeout: float = 45.0) -> httpx.AsyncClient:
        kwargs: dict[str, Any] = {
            "timeout": timeout,
            "headers": {"User-Agent": USER_AGENT},
            "follow_redirects": True,
        }
        if self._transport is not None:
            kwargs["transport"] = self._transport
        return httpx.AsyncClient(**kwargs)

    async def search_assets(
        self,
        query: str,
        asset_type: str = "hdris",
        limit: int = 8,
    ) -> list[dict[str, Any]]:
        """Search Poly Haven catalog by keyword across asset name, tags, and categories."""
        atype = asset_type if asset_type in ("hdris", "textures", "models") else "hdris"
        catalog_cache = self.cache_dir / f"catalog_{atype}.json"
        catalog: dict[str, Any] | None = None
        if catalog_cache.is_file():
            try:
                catalog = json.loads(catalog_cache.read_text(encoding="utf-8"))
            except Exception:
                catalog = None

        if not isinstance(catalog, dict) or not catalog:
            async with self._client(timeout=30.0) as client:
                resp = await client.get(f"{POLYHAVEN_API_BASE}/assets", params={"t": atype})
                resp.raise_for_status()
                catalog = resp.json()
            if isinstance(catalog, dict):
                try:
                    catalog_cache.write_text(json.dumps(catalog, ensure_ascii=False), encoding="utf-8")
                except Exception:
                    pass

        if not isinstance(catalog, dict):
            return []

        tokens = [t for t in re.split(r"[\s,/_-]+", (query or "").lower().strip()) if t]
        scored: list[tuple[int, int, str, dict[str, Any]]] = []
        for asset_id, meta in catalog.items():
            if not isinstance(meta, dict):
                continue
            name = str(meta.get("name") or asset_id)
            tags = [str(t).lower() for t in (meta.get("tags") or [])]
            cats = [str(c).lower() for c in (meta.get("categories") or [])]
            haystack = " ".join([asset_id.lower(), name.lower(), *tags, *cats])
            if not tokens:
                score = 1
            else:
                score = sum(3 if t in tags or t in cats else (2 if t in asset_id.lower() else (1 if t in haystack else 0)) for t in tokens)
                if score == 0:
                    continue
            dl_count = int(meta.get("download_count") or 0)
            scored.append((score, dl_count, asset_id, meta))

        scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
        results: list[dict[str, Any]] = []
        for _, dl_count, asset_id, meta in scored[: max(1, min(limit, 20))]:
            results.append(
                {
                    "id": asset_id,
                    "name": str(meta.get("name") or asset_id),
                    "type": atype,
                    "categories": list(meta.get("categories") or [])[:5],
                    "tags": list(meta.get("tags") or [])[:8],
                    "downloads": dl_count,
                }
            )
        return results

    async def download_asset(
        self,
        asset_id: str,
        asset_type: str = "hdris",
        resolution: str = "1k",
    ) -> dict[str, Any]:
        """Download and cache a Poly Haven HDRI (.exr/.hdr), PBR texture set, or GLTF model."""
        safe_id = re.sub(r"[^a-zA-Z0-9_-]", "", asset_id.strip())
        if not safe_id:
            raise ValueError("Invalid Poly Haven asset_id")
        atype = asset_type if asset_type in ("hdris", "textures", "models") else "hdris"
        res = resolution if resolution in ("1k", "2k", "4k") else "1k"
        asset_dir = self.cache_dir / atype / f"{safe_id}_{res}"
        meta_path = asset_dir / "_meta.json"
        if meta_path.is_file():
            try:
                cached = json.loads(meta_path.read_text(encoding="utf-8"))
                main_file = cached.get("primary_path")
                if main_file and Path(main_file).is_file():
                    return cached
            except Exception:
                pass

        async with self._client(timeout=60.0) as client:
            f_resp = await client.get(f"{POLYHAVEN_API_BASE}/files/{safe_id}")
            f_resp.raise_for_status()
            files_data = f_resp.json()
            if not isinstance(files_data, dict):
                raise RuntimeError(f"Unexpected Poly Haven /files response for {safe_id}")

            asset_dir.mkdir(parents=True, exist_ok=True)
            downloaded: dict[str, str] = {}
            primary_path = ""

            if atype == "hdris":
                hdri_sec = files_data.get("hdri") or {}
                res_obj = hdri_sec.get(res) or hdri_sec.get("1k") or hdri_sec.get("2k") or {}
                fmt_obj = res_obj.get("exr") or res_obj.get("hdr") or {}
                url = str(fmt_obj.get("url") or "").strip()
                if not url:
                    raise RuntimeError(f"No HDRI download URL found for {safe_id} ({res})")
                ext = ".exr" if "exr" in res_obj else ".hdr"
                dest = asset_dir / f"{safe_id}_{res}{ext}"
                await self._download_file(client, url, dest)
                downloaded["hdri"] = str(dest)
                primary_path = str(dest)

            elif atype == "textures":
                map_keys = ("Diffuse", "diff", "nor_gl", "Rough", "rough", "arm", "Metal", "metal")
                for key in map_keys:
                    sec = files_data.get(key)
                    if not isinstance(sec, dict):
                        continue
                    res_obj = sec.get(res) or sec.get("1k") or sec.get("2k") or {}
                    fmt_obj = res_obj.get("jpg") or res_obj.get("png") or {}
                    url = str(fmt_obj.get("url") or "").strip()
                    if not url:
                        continue
                    fname = Path(url.split("?")[0]).name or f"{key}.jpg"
                    dest = asset_dir / fname
                    await self._download_file(client, url, dest)
                    norm_key = key.lower()
                    if norm_key in ("diffuse", "diff"):
                        downloaded["base_color"] = str(dest)
                        if not primary_path:
                            primary_path = str(dest)
                    elif norm_key == "nor_gl":
                        downloaded["normal"] = str(dest)
                    elif norm_key in ("rough",):
                        downloaded["roughness"] = str(dest)
                    elif norm_key == "arm":
                        downloaded["arm"] = str(dest)
                    elif norm_key in ("metal",):
                        downloaded["metallic"] = str(dest)
                if not downloaded:
                    raise RuntimeError(f"No PBR texture maps found for {safe_id}")
                if not primary_path:
                    primary_path = next(iter(downloaded.values()))

            elif atype == "models":
                gltf_sec = files_data.get("gltf") or {}
                res_obj = gltf_sec.get(res) or gltf_sec.get("1k") or gltf_sec.get("2k") or {}
                fmt_obj = res_obj.get("gltf") or {}
                url = str(fmt_obj.get("url") or "").strip()
                if not url:
                    raise RuntimeError(f"No GLTF model URL found for {safe_id}")
                main_name = Path(url.split("?")[0]).name or f"{safe_id}.gltf"
                main_dest = asset_dir / main_name
                await self._download_file(client, url, main_dest)
                downloaded["gltf"] = str(main_dest)
                primary_path = str(main_dest)
                includes = fmt_obj.get("include") or {}
                if isinstance(includes, dict):
                    for rel_path, inc_info in includes.items():
                        inc_url = str((inc_info or {}).get("url") or "").strip()
                        if not inc_url:
                            continue
                        safe_rel = Path(rel_path.lstrip("/"))
                        inc_dest = (asset_dir / safe_rel).resolve()
                        if asset_dir.resolve() not in inc_dest.parents and inc_dest != asset_dir.resolve():
                            continue
                        inc_dest.parent.mkdir(parents=True, exist_ok=True)
                        await self._download_file(client, inc_url, inc_dest)

            result = {
                "id": safe_id,
                "type": atype,
                "resolution": res,
                "directory": str(asset_dir),
                "primary_path": primary_path,
                "files": downloaded,
            }
            meta_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
            return result

    @staticmethod
    async def _download_file(client: httpx.AsyncClient, url: str, dest: Path) -> None:
        if dest.is_file() and dest.stat().st_size > 128:
            return
        tmp = dest.with_suffix(dest.suffix + ".tmp")
        async with client.stream("GET", url, timeout=90.0) as resp:
            resp.raise_for_status()
            with tmp.open("wb") as fh:
                async for chunk in resp.aiter_bytes(65536):
                    fh.write(chunk)
        tmp.replace(dest)
