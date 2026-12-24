"""Unified local asset repository on Mac mini (`avatars/`, `scenes/`, `cache/hdri/`, and `assets/`).

Keeps legacy `~/Reelduct/avatars/` and `~/Reelduct/scenes/` 100% compatible while providing a single
catalog & lookup interface for avatars, 4K virtual studios, 3D characters, 3D scenes, props, and HDRIs.
"""
from __future__ import annotations

import json
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SAFE_ID_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_-]{1,60}$")

BUILTIN_AVATAR_IDS = {"vroid_sakura", "vroid_ren", "vroid_seed"}
BUILTIN_STUDIO_META: dict[str, dict[str, Any]] = {
    "tech_studio": {
        "name": "旗舰科技演播室",
        "summary": "4K 胡桃木格栅与青/琥珀灯带实景虚化摄影棚，适配科技发布与 AI 频道播报",
        "tags": ["科技", "演播室", "4K 虚化"],
    },
    "warm_office": {
        "name": "温暖书房影棚",
        "summary": "4K 橡木书架、绿植与午后暖阳实景虚化工作室，适配知识科普与深度对话",
        "tags": ["书房", "暖调", "4K 虚化"],
    },
    "minimal_stage": {
        "name": "极简发布会舞台",
        "summary": "4K Apple Keynote 风格浅灰白弧形摄影棚，适配产品发布与高端宣讲",
        "tags": ["极简", "发布会", "4K 虚化"],
    },
}
BUILTIN_HDRI_META: dict[str, dict[str, Any]] = {
    "tech_studio": {
        "name": "科技演播室棚拍 HDRI",
        "summary": "Poly Haven 2K 专业棚拍中性冷暖平衡 HDRI，适合金属/科技主体反射照明",
        "tags": ["棚拍", "HDRI", "科技"],
    },
    "warm_office": {
        "name": "温暖室内柔光 HDRI",
        "summary": "Poly Haven 2K 暖调室内自然柔光 HDRI，适合人像与木质温暖场景",
        "tags": ["暖光", "HDRI", "室内"],
    },
    "minimal_stage": {
        "name": "极简摄影棚漫射 HDRI",
        "summary": "Poly Haven 2K 明亮均匀摄影棚大柔光 HDRI，适合极简产品与发布会",
        "tags": ["明亮", "HDRI", "产品"],
    },
}

CATEGORY_DEFAULT_PARADIGMS: dict[str, list[str]] = {
    "avatar": ["digital_human", "agent_orchestration"],
    "character_3d": ["agent_orchestration"],
    "studio_backdrop": ["digital_human", "agent_orchestration"],
    "scene_3d": ["agent_orchestration"],
    "prop": ["agent_orchestration", "digital_human"],
    "hdri": ["agent_orchestration", "digital_human"],
    "motion": ["digital_human", "agent_orchestration"],
}


def sanitize_asset_id(raw: str, default: str = "asset_01") -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "_", (raw or "").strip()).strip("_-")
    if not cleaned or not SAFE_ID_RE.match(cleaned):
        return default
    return cleaned[:60]


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


class UnifiedAssetStore:
    """Single source of truth for all reusable heavy assets living on the Mac mini compute node."""

    def __init__(
        self,
        *,
        assets_dir: Path,
        avatars_dir: Path,
        scenes_dir: Path,
        hdri_dir: Path,
    ) -> None:
        self.assets_dir = assets_dir.resolve()
        self.avatars_dir = avatars_dir.resolve()
        self.scenes_dir = scenes_dir.resolve()
        self.hdri_dir = hdri_dir.resolve()
        for d in (self.assets_dir, self.avatars_dir, self.scenes_dir, self.hdri_dir):
            d.mkdir(parents=True, exist_ok=True)

    def asset_dir(self, category: str, asset_id: str) -> Path:
        aid = sanitize_asset_id(asset_id)
        if category == "avatar":
            target = (self.avatars_dir / aid).resolve()
            if target.parent != self.avatars_dir:
                raise ValueError(f"Invalid avatar id: {asset_id!r}")
            return target
        if category == "studio_backdrop":
            target = (self.scenes_dir / aid).resolve()
            if target.parent != self.scenes_dir:
                raise ValueError(f"Invalid studio id: {asset_id!r}")
            return target
        cat_clean = sanitize_asset_id(category, default="prop")
        cat_root = (self.assets_dir / cat_clean).resolve()
        cat_root.mkdir(parents=True, exist_ok=True)
        target = (cat_root / aid).resolve()
        if target.parent != cat_root:
            raise ValueError(f"Invalid asset id: {asset_id!r}")
        return target

    def _read_json(self, path: Path) -> dict[str, Any]:
        if not path.is_file():
            return {}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def scan_all_assets(self, node_id: str = "") -> list[dict[str, Any]]:
        """Scan all 4 local roots (avatars/, scenes/, cache/hdri/, assets/<cat>/) and return unified records."""
        records: list[dict[str, Any]] = []
        seen_ids: set[str] = set()

        # 1. Virtual Avatars (`~/Reelduct/avatars/<id>/`)
        if self.avatars_dir.is_dir():
            for child in sorted(self.avatars_dir.iterdir()):
                if not child.is_dir():
                    continue
                blend_p = child / "character.blend"
                meta_p = child / "character.json"
                if not blend_p.is_file():
                    continue
                meta = self._read_json(meta_p)
                if str(meta.get("avatar_type") or "") == "mpfb_realistic":
                    continue
                aid = child.name
                seen_ids.add(aid)
                preview_p = child / "preview.jpg"
                source = str(meta.get("source") or ("builtin" if aid in BUILTIN_AVATAR_IDS else "upload"))
                records.append(
                    {
                        "id": aid,
                        "name": str(meta.get("name") or aid),
                        "category": "avatar",
                        "source": source,
                        "status": "ready",
                        "summary": str(meta.get("style_summary") or meta.get("summary") or "高精虚拟主播角色，支持跨影棚永久复用"),
                        "tags": list(meta.get("tags") or ["虚拟主播", "VRM"]),
                        "compatible_paradigms": list(meta.get("compatible_paradigms") or CATEGORY_DEFAULT_PARADIGMS["avatar"]),
                        "rig_profile": str(meta.get("rig_profile") or "vrm"),
                        "gender": str(meta.get("gender") or "female"),
                        "default_voice": str(meta.get("default_voice") or "Serena"),
                        "file_format": "blend",
                        "file_size_bytes": blend_p.stat().st_size,
                        "source_project_id": str(meta.get("source_project_id") or ""),
                        "node_id": node_id,
                        "primary_path": str(blend_p),
                        "preview_path": str(preview_p) if preview_p.is_file() else "",
                        "meta": {k: v for k, v in meta.items() if k not in ("id", "name", "summary", "tags")},
                    }
                )

        # 2. 4K Virtual Studio Backdrops (`~/Reelduct/scenes/<id>/backdrop.*`)
        if self.scenes_dir.is_dir():
            for child in sorted(self.scenes_dir.iterdir()):
                if not child.is_dir():
                    continue
                bg_p = next((child / fn for fn in ("backdrop.png", "backdrop.jpg", "backdrop.webp") if (child / fn).is_file()), None)
                if not bg_p:
                    continue
                sid = child.name
                if sid in seen_ids:
                    continue
                seen_ids.add(sid)
                meta = self._read_json(child / "meta.json")
                builtin_info = BUILTIN_STUDIO_META.get(sid)
                preview_p = child / "preview.jpg"
                source = str(meta.get("source") or ("builtin" if builtin_info else "ai_generated"))
                records.append(
                    {
                        "id": sid,
                        "name": str(meta.get("name") or (builtin_info["name"] if builtin_info else sid)),
                        "category": "studio_backdrop",
                        "source": source,
                        "status": "ready",
                        "summary": str(meta.get("summary") or (builtin_info["summary"] if builtin_info else "4K 实景虚化虚拟制片演播影棚")),
                        "tags": list(meta.get("tags") or (builtin_info["tags"] if builtin_info else ["4K 影棚"])),
                        "compatible_paradigms": list(meta.get("compatible_paradigms") or CATEGORY_DEFAULT_PARADIGMS["studio_backdrop"]),
                        "rig_profile": "",
                        "gender": "",
                        "default_voice": "",
                        "file_format": bg_p.suffix.lstrip(".").lower(),
                        "file_size_bytes": bg_p.stat().st_size,
                        "source_project_id": str(meta.get("source_project_id") or ""),
                        "node_id": node_id,
                        "primary_path": str(bg_p),
                        "preview_path": str(preview_p) if preview_p.is_file() else "",
                        "meta": meta.get("meta") if isinstance(meta.get("meta"), dict) else {},
                    }
                )

        # 3. Cached HDRIs (`~/Reelduct/cache/hdri/*.exr|*.hdr`)
        if self.hdri_dir.is_dir():
            for p in sorted(self.hdri_dir.iterdir()):
                if not p.is_file() or p.suffix.lower() not in (".exr", ".hdr"):
                    continue
                stem = p.stem
                hid = f"hdri_{stem}" if not stem.startswith("hdri_") else stem
                if hid in seen_ids:
                    continue
                seen_ids.add(hid)
                builtin_info = BUILTIN_HDRI_META.get(stem)
                preview_p = self.hdri_dir / f"{stem}_preview.jpg"
                records.append(
                    {
                        "id": hid,
                        "name": builtin_info["name"] if builtin_info else f"HDRI · {stem}",
                        "category": "hdri",
                        "source": "builtin" if builtin_info else "upload",
                        "status": "ready",
                        "summary": builtin_info["summary"] if builtin_info else f"HDRI 环境光贴图 ({p.name})",
                        "tags": list(builtin_info["tags"] if builtin_info else ["HDRI", "环境光"]),
                        "compatible_paradigms": CATEGORY_DEFAULT_PARADIGMS["hdri"],
                        "rig_profile": "",
                        "gender": "",
                        "default_voice": "",
                        "file_format": p.suffix.lstrip(".").lower(),
                        "file_size_bytes": p.stat().st_size,
                        "source_project_id": "",
                        "node_id": node_id,
                        "primary_path": str(p),
                        "preview_path": str(preview_p) if preview_p.is_file() else "",
                        "meta": {"hdri_stem": stem},
                    }
                )

        # 4. General Reusable 3D Assets (`~/Reelduct/assets/<category>/<id>/`)
        if self.assets_dir.is_dir():
            for cat_dir in sorted(self.assets_dir.iterdir()):
                if not cat_dir.is_dir():
                    continue
                category = cat_dir.name
                if category not in CATEGORY_DEFAULT_PARADIGMS:
                    continue
                for child in sorted(cat_dir.iterdir()):
                    if not child.is_dir():
                        continue
                    aid = child.name
                    if aid in seen_ids:
                        continue
                    meta = self._read_json(child / "meta.json")
                    primary_p = next(
                        (
                            child / fn
                            for fn in (
                                "asset.blend",
                                "character.blend",
                                "model.glb",
                                "motion.bvh",
                                "motion.fbx",
                                "motion.vmd",
                                "env.exr",
                                "env.hdr",
                                "backdrop.png",
                            )
                            if (child / fn).is_file()
                        ),
                        None,
                    )
                    if not primary_p:
                        continue
                    seen_ids.add(aid)
                    preview_p = child / "preview.jpg"
                    bgm_p = next((child / fn for fn in ("bgm.mp3", "bgm.wav", "bgm.m4a") if (child / fn).is_file()), None)
                    extra_meta = dict(meta.get("meta") if isinstance(meta.get("meta"), dict) else {})
                    if category == "motion":
                        for mk in ("bpm", "duration_sec", "frames", "fps", "beats_sec", "mocap_backend"):
                            if mk in meta and mk not in extra_meta:
                                extra_meta[mk] = meta[mk]
                        extra_meta["has_bgm"] = bool(bgm_p)
                        if bgm_p:
                            extra_meta["bgm_path"] = str(bgm_p)
                    records.append(
                        {
                            "id": aid,
                            "name": str(meta.get("name") or aid),
                            "category": category,
                            "source": str(meta.get("source") or "upload"),
                            "status": str(meta.get("status") or "ready"),
                            "summary": str(meta.get("summary") or ""),
                            "tags": list(meta.get("tags") or []),
                            "compatible_paradigms": list(
                                meta.get("compatible_paradigms") or CATEGORY_DEFAULT_PARADIGMS.get(category, ["agent_orchestration"])
                            ),
                            "rig_profile": str(meta.get("rig_profile") or ""),
                            "gender": str(meta.get("gender") or ""),
                            "default_voice": str(meta.get("default_voice") or ""),
                            "file_format": primary_p.suffix.lstrip(".").lower(),
                            "file_size_bytes": primary_p.stat().st_size,
                            "source_project_id": str(meta.get("source_project_id") or ""),
                            "node_id": node_id,
                            "primary_path": str(primary_p),
                            "preview_path": str(preview_p) if preview_p.is_file() else "",
                            "meta": extra_meta,
                        }
                    )

        return records

    def resolve_asset(self, asset_id: str) -> dict[str, Any] | None:
        aid = sanitize_asset_id(asset_id, default="")
        if not aid:
            return None
        for rec in self.scan_all_assets():
            if rec["id"] == aid:
                return rec
        return None

    def save_asset_meta(self, category: str, asset_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        d = self.asset_dir(category, asset_id)
        d.mkdir(parents=True, exist_ok=True)
        now = _utc_now()
        if category == "avatar":
            meta_file = d / "character.json"
            existing = self._read_json(meta_file)
            merged = {
                "id": d.name,
                "name": str(payload.get("name") or existing.get("name") or d.name),
                "gender": str(payload.get("gender") or existing.get("gender") or "female"),
                "avatar_type": str(payload.get("avatar_type") or existing.get("avatar_type") or "custom_upload"),
                "rig_profile": str(payload.get("rig_profile") or existing.get("rig_profile") or "vrm"),
                "style_summary": str(payload.get("summary") or existing.get("style_summary") or ""),
                "default_voice": str(payload.get("default_voice") or existing.get("default_voice") or "Serena"),
                "outfit": str(payload.get("outfit") or existing.get("outfit") or "smart_casual"),
                "source": str(payload.get("source") or existing.get("source") or "upload"),
                "tags": list(payload.get("tags") or existing.get("tags") or ["虚拟主播"]),
                "gnm_backed": False,
                "created_at": existing.get("created_at") or now,
                "updated_at": now,
            }
            meta_file.write_text(json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8")
            return merged

        meta_file = d / "meta.json"
        existing = self._read_json(meta_file)
        merged = {
            **existing,
            **payload,
            "id": d.name,
            "category": category,
            "created_at": existing.get("created_at") or now,
            "updated_at": now,
        }
        meta_file.write_text(json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8")
        return merged

    def delete_asset(self, asset_id: str, category: str = "") -> bool:
        aid = sanitize_asset_id(asset_id, default="")
        if not aid or aid in BUILTIN_AVATAR_IDS or aid in BUILTIN_STUDIO_META:
            return False
        rec = self.resolve_asset(aid)
        if not rec:
            return False
        if rec.get("source") == "builtin":
            return False
        primary = Path(str(rec["primary_path"]))
        if primary.parent == self.hdri_dir:
            primary.unlink(missing_ok=True)
            (self.hdri_dir / f"{primary.stem}_preview.jpg").unlink(missing_ok=True)
            return True
        if primary.parent.is_dir() and primary.parent.name == aid:
            shutil.rmtree(primary.parent, ignore_errors=True)
            return True
        return False
