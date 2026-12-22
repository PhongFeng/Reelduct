"""Artifact disk storage with path-traversal protection and low-memory streaming writes."""
from __future__ import annotations

import json
import re
import shutil
from pathlib import Path
from typing import Any

from fastapi import UploadFile

SAFE_SEGMENT_RE = re.compile(r"^[a-zA-Z0-9_-]{2,64}$")
ALLOWED_STUDIO_FILES = {"final.mp4", "poster.jpg", "qc.json", "storyboard.json", "source_bundle.json"}
ALLOWED_PUBLIC_FILES = {"final.mp4", "poster.jpg"}


class ArtifactStorage:
    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)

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
