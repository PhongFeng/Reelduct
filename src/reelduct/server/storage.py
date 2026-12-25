"""Artifact disk storage with path-traversal protection and low-memory streaming writes."""
from __future__ import annotations

import json
import re
import shutil
import uuid
from pathlib import Path
from typing import Any

from fastapi import UploadFile

from reelduct.server.media import make_world_readable

SAFE_SEGMENT_RE = re.compile(r"^[a-zA-Z0-9_-]{2,64}$")
ALLOWED_STUDIO_FILES = {"final.mp4", "web.mp4", "poster.jpg", "poster_web.jpg", "qc.json", "storyboard.json", "source_bundle.json"}
ALLOWED_PUBLIC_FILES = {"final.mp4", "web.mp4", "poster.jpg", "poster_web.jpg"}
ALLOWED_SOURCE_VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".webm", ".m4v", ".avi", ".flv", ".ts"}
ALLOWED_AUDIO_UPLOAD_EXTS = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg"}
ALLOWED_AVATAR_UPLOAD_EXTS = {".vrm", ".glb", ".gltf", ".fbx", ".pmx"}
ALLOWED_ASSET_UPLOAD_EXTS = {
    ".vrm",
    ".pmx",
    ".glb",
    ".gltf",
    ".fbx",
    ".bvh",
    ".vmd",
    ".blend",
    ".png",
    ".jpg",
    ".jpeg",
    ".webp",
    ".exr",
    ".hdr",
    ".mp3",
    ".wav",
    ".m4a",
}
MAX_SOURCE_UPLOAD_BYTES = 500 * 1024 * 1024
MAX_AUDIO_UPLOAD_BYTES = 50 * 1024 * 1024
MAX_AVATAR_UPLOAD_BYTES = 150 * 1024 * 1024
MAX_ASSET_UPLOAD_BYTES = 200 * 1024 * 1024


class ArtifactStorage:
    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        make_world_readable(self.root, is_dir=True)

    def _validate_segment(self, value: str) -> str:
        if not SAFE_SEGMENT_RE.match(value):
            raise ValueError(f"Invalid path segment: {value!r}")
        return value

    def run_dir(self, project_id: str, run_id: str) -> Path:
        pid = self._validate_segment(project_id)
        rid = self._validate_segment(run_id)
        target = (self.root / pid / rid).resolve()
        if self.root not in target.parents:
            raise ValueError("Path escapes artifact root")
        target.mkdir(parents=True, exist_ok=True)
        make_world_readable(target.parent, is_dir=True)
        make_world_readable(target, is_dir=True)
        return target

    def resolve_file(self, project_id: str, run_id: str, filename: str, *, public: bool = False) -> Path | None:
        allowed = ALLOWED_PUBLIC_FILES if public else ALLOWED_STUDIO_FILES
        if filename not in allowed:
            return None
        try:
            pid = self._validate_segment(project_id)
            rid = self._validate_segment(run_id)
        except ValueError:
            return None
        path = (self.root / pid / rid / filename).resolve()
        if self.root not in path.parents or not path.is_file():
            return None
        return path

    async def save_upload(self, dest: Path, upload: UploadFile, chunk_size: int = 1024 * 1024) -> int:
        total = 0
        tmp = dest.with_suffix(dest.suffix + ".part")
        try:
            with tmp.open("wb") as out:
                while True:
                    chunk = await upload.read(chunk_size)
                    if not chunk:
                        break
                    out.write(chunk)
                    total += len(chunk)
            tmp.replace(dest)
            make_world_readable(dest)
            return total
        finally:
            if tmp.exists():
                tmp.unlink(missing_ok=True)

    def read_json(self, project_id: str, run_id: str, filename: str) -> dict[str, Any] | list[Any] | None:
        path = self.resolve_file(project_id, run_id, filename, public=False)
        if not path:
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return None

    def delete_project_artifacts(self, project_id: str) -> None:
        try:
            pid = self._validate_segment(project_id)
        except ValueError:
            return
        target = (self.root / pid).resolve()
        if target.parent == self.root and target.exists():
            shutil.rmtree(target, ignore_errors=True)

    @property
    def uploads_dir(self) -> Path:
        d = (self.root / "_uploads").resolve()
        d.mkdir(parents=True, exist_ok=True)
        return d

    async def save_source_upload(
        self,
        upload: UploadFile,
        *,
        max_bytes: int = MAX_SOURCE_UPLOAD_BYTES,
        chunk_size: int = 1024 * 1024,
    ) -> dict[str, Any]:
        orig_name = Path((upload.filename or "source.mp4").replace("\\", "/")).name or "source.mp4"
        ext = Path(orig_name).suffix.lower()
        if ext not in ALLOWED_SOURCE_VIDEO_EXTS:
            ext = ".mp4"
        upload_id = f"upl_{uuid.uuid4().hex[:14]}"
        dest = (self.uploads_dir / f"{upload_id}{ext}").resolve()
        if self.uploads_dir not in dest.parents:
            raise ValueError("Invalid upload destination")
        tmp = dest.with_suffix(dest.suffix + ".part")
        total = 0
        try:
            with tmp.open("wb") as out:
                while True:
                    chunk = await upload.read(chunk_size)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > max_bytes:
                        raise ValueError(f"上传视频超过大小限制 ({max_bytes // (1024 * 1024)} MB)")
                    out.write(chunk)
            if total == 0:
                raise ValueError("上传的视频文件为空")
            tmp.replace(dest)
            return {
                "upload_id": upload_id,
                "filename": orig_name,
                "stored_name": dest.name,
                "size_bytes": total,
            }
        finally:
            if tmp.exists():
                tmp.unlink(missing_ok=True)

    async def save_avatar_upload(
        self,
        upload: UploadFile,
        *,
        max_bytes: int = MAX_AVATAR_UPLOAD_BYTES,
        chunk_size: int = 1024 * 1024,
    ) -> dict[str, Any]:
        orig_name = Path((upload.filename or "avatar.vrm").replace("\\", "/")).name or "avatar.vrm"
        ext = Path(orig_name).suffix.lower()
        if ext not in ALLOWED_AVATAR_UPLOAD_EXTS:
            raise ValueError(f"不支持的数字人模型格式 ({ext})，请上传 .vrm / .glb / .gltf / .fbx 文件")
        upload_id = f"avt_{uuid.uuid4().hex[:14]}"
        dest = (self.uploads_dir / f"{upload_id}{ext}").resolve()
        if self.uploads_dir not in dest.parents:
            raise ValueError("Invalid upload destination")
        tmp = dest.with_suffix(dest.suffix + ".part")
        total = 0
        try:
            with tmp.open("wb") as out:
                while True:
                    chunk = await upload.read(chunk_size)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > max_bytes:
                        raise ValueError(f"数字人模型超过大小限制 ({max_bytes // (1024 * 1024)} MB)")
                    out.write(chunk)
            if total == 0:
                raise ValueError("上传的数字人模型文件为空")
            tmp.replace(dest)
            return {
                "upload_id": upload_id,
                "filename": orig_name,
                "stored_name": dest.name,
                "size_bytes": total,
            }
        finally:
            if tmp.exists():
                tmp.unlink(missing_ok=True)

    async def save_audio_upload(
        self,
        upload: UploadFile,
        *,
        max_bytes: int = MAX_AUDIO_UPLOAD_BYTES,
        chunk_size: int = 1024 * 1024,
    ) -> dict[str, Any]:
        orig_name = Path((upload.filename or "bgm.mp3").replace("\\", "/")).name or "bgm.mp3"
        ext = Path(orig_name).suffix.lower()
        if ext not in ALLOWED_AUDIO_UPLOAD_EXTS:
            raise ValueError(f"不支持的音频格式 ({ext})，请上传 .mp3 / .wav / .m4a / .flac / .ogg")
        upload_id = f"bgm_{uuid.uuid4().hex[:14]}"
        dest = (self.uploads_dir / f"{upload_id}{ext}").resolve()
        if self.uploads_dir not in dest.parents:
            raise ValueError("Invalid upload destination")
        tmp = dest.with_suffix(dest.suffix + ".part")
        total = 0
        try:
            with tmp.open("wb") as out:
                while True:
                    chunk = await upload.read(chunk_size)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > max_bytes:
                        raise ValueError(f"上传音频超过大小限制 ({max_bytes // (1024 * 1024)} MB)")
                    out.write(chunk)
            if total == 0:
                raise ValueError("上传的音频文件为空")
            tmp.replace(dest)
            return {
                "upload_id": upload_id,
                "filename": orig_name,
                "stored_name": dest.name,
                "size_bytes": total,
            }
        finally:
            if tmp.exists():
                tmp.unlink(missing_ok=True)

    def resolve_source_upload(self, upload_id: str) -> Path | None:
        try:
            uid = self._validate_segment(upload_id)
        except ValueError:
            return None
        for ext in (*ALLOWED_SOURCE_VIDEO_EXTS, *ALLOWED_AUDIO_UPLOAD_EXTS, *ALLOWED_ASSET_UPLOAD_EXTS):
            cand = (self.uploads_dir / f"{uid}{ext}").resolve()
            if self.uploads_dir in cand.parents and cand.is_file():
                return cand
        return None

    async def save_asset_upload(
        self,
        upload: UploadFile,
        *,
        max_bytes: int = MAX_ASSET_UPLOAD_BYTES,
        chunk_size: int = 1024 * 1024,
    ) -> dict[str, Any]:
        orig_name = Path((upload.filename or "asset.glb").replace("\\", "/")).name or "asset.glb"
        ext = Path(orig_name).suffix.lower()
        if ext not in ALLOWED_ASSET_UPLOAD_EXTS:
            raise ValueError(
                f"不支持的资产文件格式 ({ext})，支持 .vrm / .pmx / .glb / .gltf / .fbx / .bvh / .vmd / .blend / .png / .jpg / .webp / .exr / .hdr"
            )
        upload_id = f"ast_{uuid.uuid4().hex[:14]}"
        dest = (self.uploads_dir / f"{upload_id}{ext}").resolve()
        if self.uploads_dir not in dest.parents:
            raise ValueError("Invalid upload destination")
        tmp = dest.with_suffix(dest.suffix + ".part")
        total = 0
        try:
            with tmp.open("wb") as out:
                while True:
                    chunk = await upload.read(chunk_size)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > max_bytes:
                        raise ValueError(f"上传资产超过大小限制 ({max_bytes // (1024 * 1024)} MB)")
                    out.write(chunk)
            if total == 0:
                raise ValueError("上传的资产文件为空")
            tmp.replace(dest)
            return {
                "upload_id": upload_id,
                "filename": orig_name,
                "stored_name": dest.name,
                "ext": ext,
                "size_bytes": total,
            }
        finally:
            if tmp.exists():
                tmp.unlink(missing_ok=True)

    @property
    def asset_thumbs_dir(self) -> Path:
        d = (self.root / "_assets").resolve()
        d.mkdir(parents=True, exist_ok=True)
        make_world_readable(d, is_dir=True)
        return d

    async def save_asset_thumb(self, asset_id: str, upload: UploadFile) -> str:
        aid = self._validate_segment(asset_id)
        adir = (self.asset_thumbs_dir / aid).resolve()
        if self.asset_thumbs_dir not in adir.parents:
            raise ValueError("Invalid asset thumbnail directory")
        adir.mkdir(parents=True, exist_ok=True)
        make_world_readable(adir, is_dir=True)
        dest = adir / "thumb.jpg"
        await self.save_upload(dest, upload)
        return f"_assets/{aid}/thumb.jpg"

    def resolve_asset_thumb(self, asset_id: str) -> Path | None:
        try:
            aid = self._validate_segment(asset_id)
        except ValueError:
            return None
        cand = (self.asset_thumbs_dir / aid / "thumb.jpg").resolve()
        if self.asset_thumbs_dir in cand.parents and cand.is_file():
            return cand
        return None

    def delete_asset_thumb(self, asset_id: str) -> None:
        try:
            aid = self._validate_segment(asset_id)
        except ValueError:
            return
        adir = (self.asset_thumbs_dir / aid).resolve()
        if adir.parent == self.asset_thumbs_dir and adir.exists():
            shutil.rmtree(adir, ignore_errors=True)
