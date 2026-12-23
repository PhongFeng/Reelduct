"""Persistent reusable Digital Human Avatar & Scene library (`~/Reelduct/avatars/` & `~/Reelduct/scenes/`)."""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from reelduct.core.models import DigitalHumanAvatarInfo

SAFE_ASSET_ID_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_-]{1,48}$")


def sanitize_asset_id(raw: str, default: str = "presenter_001") -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "_", (raw or "").strip()).strip("_-")
    if not cleaned or not SAFE_ASSET_ID_RE.match(cleaned):
        return default
    return cleaned[:48]


class AvatarStore:
    """Manages reusable `character.blend`, `identity.npz`, `character.json`, and `preview.jpg` assets."""

    def __init__(self, avatars_dir: Path, scenes_dir: Path | None = None) -> None:
        self.avatars_dir = avatars_dir.resolve()
        self.avatars_dir.mkdir(parents=True, exist_ok=True)
        self.scenes_dir = (scenes_dir or (self.avatars_dir.parent / "scenes")).resolve()
        self.scenes_dir.mkdir(parents=True, exist_ok=True)

    def avatar_dir(self, avatar_id: str) -> Path:
        aid = sanitize_asset_id(avatar_id)
        target = (self.avatars_dir / aid).resolve()
        if target.parent != self.avatars_dir:
            raise ValueError(f"Invalid avatar_id: {avatar_id!r}")
        return target

    def scene_dir(self, scene_id: str) -> Path:
        sid = sanitize_asset_id(scene_id, default="tech_studio")
        target = (self.scenes_dir / sid).resolve()
        if target.parent != self.scenes_dir:
            raise ValueError(f"Invalid scene_id: {scene_id!r}")
        return target

    def has_avatar(self, avatar_id: str) -> bool:
        d = self.avatar_dir(avatar_id)
        return (d / "character.blend").is_file() and (d / "character.json").is_file()

    def get_avatar(self, avatar_id: str) -> dict[str, Any] | None:
        d = self.avatar_dir(avatar_id)
        meta_p = d / "character.json"
        blend_p = d / "character.blend"
        if not meta_p.is_file() or not blend_p.is_file():
            return None
        try:
            meta = json.loads(meta_p.read_text(encoding="utf-8"))
        except Exception:
            return None
        meta["id"] = d.name
        meta["blend_path"] = str(blend_p)
        meta["identity_path"] = str(d / "identity.npz") if (d / "identity.npz").is_file() else ""
        meta["preview_path"] = str(d / "preview.jpg") if (d / "preview.jpg").is_file() else ""
        meta["has_preview"] = (d / "preview.jpg").is_file()
        return meta

    def list_avatars(self) -> list[DigitalHumanAvatarInfo]:
        out: list[DigitalHumanAvatarInfo] = []
        if not self.avatars_dir.is_dir():
            return out
        for child in sorted(self.avatars_dir.iterdir()):
            if not child.is_dir():
                continue
            meta = self.get_avatar(child.name)
            if not meta:
                continue
            gender = str(meta.get("gender") or "female")
            if gender not in ("female", "male", "neutral"):
                gender = "female"
            avatar_type = str(meta.get("avatar_type") or ("gnm_legacy" if meta.get("gnm_backed") else "mpfb_realistic"))
            if avatar_type not in ("mpfb_realistic", "vrm_virtual", "custom_upload", "gnm_legacy"):
                avatar_type = "mpfb_realistic"
            rig_profile = str(meta.get("rig_profile") or ("gnm" if avatar_type == "gnm_legacy" else ("vrm" if avatar_type == "vrm_virtual" else "mpfb2")))
            out.append(
                DigitalHumanAvatarInfo(
                    id=child.name,
                    name=str(meta.get("name") or child.name),
                    gender=gender,  # type: ignore[arg-type]
                    avatar_type=avatar_type,  # type: ignore[arg-type]
                    rig_profile=rig_profile,
                    style_summary=str(meta.get("style_summary") or ""),
                    default_voice=str(meta.get("default_voice") or "Vivian"),
                    outfit=str(meta.get("outfit") or "smart_casual"),
                    gnm_backed=bool(meta.get("gnm_backed", avatar_type == "gnm_legacy")),
                    has_preview=bool(meta.get("has_preview", False)),
                    created_at=str(meta.get("created_at") or ""),
                )
            )
        return out

    def save_avatar_metadata(
        self,
        avatar_id: str,
        *,
        name: str,
        gender: str = "female",
        avatar_type: str = "mpfb_realistic",
        rig_profile: str = "mpfb2",
        style_summary: str = "",
        default_voice: str = "Vivian",
        outfit: str = "smart_casual",
        armature_name: str = "MPFB_Rig",
        body_mesh_name: str = "MPFB_Body",
        gnm_backed: bool = False,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        d = self.avatar_dir(avatar_id)
        d.mkdir(parents=True, exist_ok=True)
        now = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
        payload: dict[str, Any] = {
            "id": d.name,
            "name": name.strip() or d.name,
            "gender": gender if gender in ("female", "male", "neutral") else "female",
            "avatar_type": avatar_type if avatar_type in ("mpfb_realistic", "vrm_virtual", "custom_upload", "gnm_legacy") else "mpfb_realistic",
            "rig_profile": rig_profile or "mpfb2",
            "style_summary": style_summary.strip(),
            "default_voice": default_voice.strip() or "Vivian",
            "outfit": outfit.strip() or "smart_casual",
            "armature_name": armature_name,
            "body_mesh_name": body_mesh_name,
            "gnm_backed": gnm_backed,
            "created_at": now,
            **(extra or {}),
        }
        (d / "character.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return payload

    def get_scene_backdrop(self, template: str) -> Path | None:
        sid = sanitize_asset_id(template, default="tech_studio")
        for fname in ("backdrop.png", "backdrop.jpg", "backdrop.webp"):
            p = self.scene_dir(sid) / fname
            if p.is_file() and p.stat().st_size > 10_000:
                return p
        return None

    def list_virtual_studio_backdrops(self) -> list[str]:
        out: list[str] = []
        if not self.scenes_dir.is_dir():
            return out
        for child in sorted(self.scenes_dir.iterdir()):
            if child.is_dir() and any((child / fn).is_file() for fn in ("backdrop.png", "backdrop.jpg", "backdrop.webp")):
                out.append(child.name)
        return out

    def has_scene(self, scene_id: str) -> bool:
        d = self.scene_dir(scene_id)
        return (d / "scene.blend").is_file()

    def get_scene_blend(self, scene_id: str) -> Path | None:
        p = self.scene_dir(scene_id) / "scene.blend"
        return p if p.is_file() else None
