"""Protected Unified Asset Library API (`/api/studio/assets`)."""
from __future__ import annotations

import json
import re
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from reelduct.core.models import AssetCategory, AssetImageSource, ImageModel
from reelduct.server.db import new_id
from reelduct.server.media import build_media_response

router = APIRouter(prefix="/api/studio/assets", tags=["assets"])

CATEGORY_DEFAULT_PARADIGMS: dict[str, list[str]] = {
    "avatar": ["digital_human", "agent_orchestration"],
    "character_3d": ["agent_orchestration"],
    "studio_backdrop": ["digital_human", "agent_orchestration"],
    "scene_3d": ["agent_orchestration"],
    "prop": ["agent_orchestration", "digital_human"],
    "hdri": ["agent_orchestration", "digital_human"],
    "motion": ["digital_human", "agent_orchestration"],
}


def require_operator_dep(request: Request) -> str:
    return request.app.state.auth.require_operator(request)


def _slug_asset_id(prefix: str, raw_name: str = "") -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "_", (raw_name or "").strip()).strip("_-").lower()[:24]
    suffix = new_id(prefix).split("_", 1)[1][:8]
    if cleaned:
        return f"{prefix}_{cleaned}_{suffix}"[:48]
    return f"{prefix}_{suffix}"


class GenerateAssetRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    category: AssetCategory = "studio_backdrop"
    prompt: str = Field(min_length=4, max_length=4000)
    summary: str = Field(default="", max_length=600)
    tags: list[str] = Field(default_factory=list)
    image_source: AssetImageSource = "auto"
    image_model: ImageModel = "qwen-image-3.0-pro"
    cli_backend: str = "codex"
    model: str = ""
    aspect_ratio: str = "16:9"


class ExtractAssetRequest(BaseModel):
    project_id: str = Field(min_length=2, max_length=64)
    name: str = Field(min_length=1, max_length=120)
    category: AssetCategory = "character_3d"
    scope: str = Field(default="characters", max_length=40)  # characters | environment | all | objects
    object_names: list[str] = Field(default_factory=list)
    collection_name: str = Field(default="", max_length=120)
    summary: str = Field(default="", max_length=600)
    tags: list[str] = Field(default_factory=list)


class UpdateAssetRequest(BaseModel):
    name: str | None = Field(default=None, max_length=120)
    summary: str | None = Field(default=None, max_length=600)
    tags: list[str] | None = None
    default_voice: str | None = Field(default=None, max_length=40)


class ExtractMotionFromVideoRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    source_url: str = Field(default="", max_length=2000)
    source_upload_id: str = Field(default="", max_length=80)
    source_filename: str = Field(default="", max_length=240)
    downloader_plugin: str = Field(default="auto", max_length=40)
    start_sec: float = Field(default=0.0, ge=0.0, le=600.0)
    duration_sec: float = Field(default=12.0, ge=2.0, le=30.0)
    target_fps: int = Field(default=24, ge=15, le=60)
    mocap_backend: str = Field(default="mediapipe_3d", max_length=40)
    summary: str = Field(default="", max_length=600)
    tags: list[str] = Field(default_factory=list)


@router.get("")
async def list_assets(
    request: Request,
    category: str | None = Query(default=None),
    paradigm: str | None = Query(default=None),
    status: str | None = Query(default=None),
    q: str | None = Query(default=None),
    _: str = Depends(require_operator_dep),
) -> dict[str, Any]:
    db = request.app.state.db
    items = db.list_assets(category=category, paradigm=paradigm, status=status, q=q)
    return {"assets": items}


@router.get("/{asset_id}/thumb")
async def get_asset_thumb(
    asset_id: str,
    request: Request,
    _: str = Depends(require_operator_dep),
) -> Response:
    storage = request.app.state.storage
    cfg = request.app.state.config
    thumb_path = storage.resolve_asset_thumb(asset_id)
    if not thumb_path:
        raise HTTPException(status_code=404, detail="Asset thumbnail not found")
    return build_media_response(
        thumb_path,
        artifacts_root=storage.root,
        media_type="image/jpeg",
        filename=f"{asset_id}.jpg",
        cache_control="private, max-age=86400",
        download=False,
        accel_redirect_prefix=cfg.accel_redirect_prefix,
    )


@router.post("/sync")
async def trigger_asset_sync(
    request: Request,
    _: str = Depends(require_operator_dep),
) -> dict[str, Any]:
    hub = request.app.state.hub
    try:
        job_id, node_id = await hub.dispatch_asset_job(asset_id="__catalog__", action="sync_catalog")
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"dispatched": True, "job_id": job_id, "node_id": node_id}


@router.post("/upload")
async def upload_library_asset(
    request: Request,
    file: UploadFile = File(...),
    name: str = Form(default=""),
    category: str = Form(default="avatar"),
    summary: str = Form(default=""),
    tags_json: str = Form(default="[]"),
    default_voice: str = Form(default=""),
    gender: str = Form(default="female"),
    _: str = Depends(require_operator_dep),
) -> dict[str, Any]:
    if category not in CATEGORY_DEFAULT_PARADIGMS:
        raise HTTPException(status_code=400, detail=f"无效资产分类: {category}")
    storage = request.app.state.storage
    db = request.app.state.db
    hub = request.app.state.hub
    try:
        info = await storage.save_asset_upload(file)
    except ValueError as exc:
        msg = str(exc)
        status = 413 if "超过大小限制" in msg else 400
        raise HTTPException(status_code=status, detail=msg) from exc

    try:
        tags = json.loads(tags_json or "[]")
        if not isinstance(tags, list):
            tags = []
    except Exception:
        tags = []

    display_name = name.strip() or info["filename"].rsplit(".", 1)[0][:60]
    prefix_map = {
        "avatar": "avt",
        "character_3d": "chr",
        "studio_backdrop": "bg",
        "scene_3d": "scn",
        "prop": "prp",
        "hdri": "hdri",
        "motion": "mot",
    }
    asset_id = _slug_asset_id(prefix_map.get(category, "ast"), display_name)
    asset = db.upsert_asset(
        asset_id,
        name=display_name,
        category=category,
        source="upload",
        status="processing",
        summary=summary.strip() or f"上传自 {info['filename']}",
        tags=[str(t).strip() for t in tags if str(t).strip()][:12],
        compatible_paradigms=CATEGORY_DEFAULT_PARADIGMS[category],
        gender=gender if category in ("avatar", "character_3d") else "",
        default_voice=default_voice.strip() or ("Serena" if category == "avatar" else ""),
        file_format=info["ext"].lstrip("."),
        file_size_bytes=int(info["size_bytes"]),
        meta={"upload_id": info["upload_id"], "orig_filename": info["filename"], "job_title": "等待算力节点归一化并渲染封面图"},
    )
    try:
        job_id, node_id = await hub.dispatch_asset_job(
            asset_id=asset_id,
            action="ingest_upload",
            category=category,
            name=display_name,
            params={
                "upload_id": info["upload_id"],
                "filename": info["filename"],
                "summary": asset["summary"],
                "tags": asset["tags"],
                "default_voice": asset["default_voice"],
                "gender": asset["gender"],
            },
        )
        asset = db.update_asset(asset_id, meta={**asset["meta"], "job_id": job_id, "node_id": node_id}) or asset
    except RuntimeError as exc:
        db.update_asset(asset_id, status="failed", error=str(exc))
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"asset": asset, "job_id": job_id}


@router.post("/generate")
async def generate_library_asset(
    body: GenerateAssetRequest,
    request: Request,
    _: str = Depends(require_operator_dep),
) -> dict[str, Any]:
    db = request.app.state.db
    hub = request.app.state.hub
    if body.category not in ("studio_backdrop", "character_3d", "prop", "scene_3d"):
        raise HTTPException(
            status_code=400,
            detail="AI 制作资产支持：4K 虚拟影棚 (studio_backdrop)、3D 角色 (character_3d)、道具模型 (prop)、3D 场景 (scene_3d)",
        )
    if body.category == "studio_backdrop" and body.image_source == "token_plan":
        cloud_has_key = bool(db.get_video_api_public_status().get("configured"))
        node_has_key = any(
            bool((n.get("capabilities") or {}).get("direct_video_api_configured"))
            for n in db.list_nodes()
            if n.get("online")
        )
        if not cloud_has_key and not node_has_key:
            raise HTTPException(
                status_code=400,
                detail="选择了「百炼 Token Plan 生图」，但尚未配置直连 API Key。请点击右上角节点配置 Key，或改选「Codex 原生生图」/「自动」。",
            )

    prefix = {"studio_backdrop": "bg", "character_3d": "chr", "prop": "prp", "scene_3d": "scn"}[body.category]
    asset_id = _slug_asset_id(prefix, body.name)
    action = "generate_studio_backdrop" if body.category == "studio_backdrop" else "generate_3d_asset"
    asset = db.upsert_asset(
        asset_id,
        name=body.name.strip(),
        category=body.category,
        source="ai_generated",
        status="processing",
        summary=body.summary.strip() or body.prompt.strip()[:180],
        tags=body.tags[:12],
        compatible_paradigms=CATEGORY_DEFAULT_PARADIGMS[body.category],
        file_format="png" if body.category == "studio_backdrop" else "blend",
        meta={
            "prompt": body.prompt.strip(),
            "image_source": body.image_source,
            "image_model": body.image_model,
            "cli_backend": body.cli_backend,
            "job_title": "已派发至 Mac mini 开始 AI 制作资产",
        },
    )
    try:
        job_id, node_id = await hub.dispatch_asset_job(
            asset_id=asset_id,
            action=action,
            category=body.category,
            name=body.name.strip(),
            params={
                "prompt": body.prompt.strip(),
                "summary": asset["summary"],
                "tags": asset["tags"],
                "image_source": body.image_source,
                "image_model": body.image_model,
                "cli_backend": body.cli_backend,
                "model": body.model,
                "aspect_ratio": body.aspect_ratio,
            },
            include_video_creds=True,
        )
        asset = db.update_asset(asset_id, meta={**asset["meta"], "job_id": job_id, "node_id": node_id}) or asset
    except RuntimeError as exc:
        db.update_asset(asset_id, status="failed", error=str(exc))
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"asset": asset, "job_id": job_id}


@router.get("/project-objects/{project_id}")
async def inspect_project_scene_objects(
    project_id: str,
    request: Request,
    _: str = Depends(require_operator_dep),
) -> dict[str, Any]:
    db = request.app.state.db
    hub = request.app.state.hub
    project = db.get_project(project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    try:
        res = await hub.inspect_project_objects(project_id)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except TimeoutError as exc:
        raise HTTPException(status_code=504, detail=str(exc)) from exc
    if not res.get("ok"):
        raise HTTPException(status_code=400, detail=str(res.get("error") or "无法读取该项目 scene.blend"))
    return res


@router.post("/extract")
async def extract_asset_from_project(
    body: ExtractAssetRequest,
    request: Request,
    _: str = Depends(require_operator_dep),
) -> dict[str, Any]:
    db = request.app.state.db
    hub = request.app.state.hub
    project = db.get_project(body.project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    if body.scope == "objects" and not body.object_names:
        raise HTTPException(status_code=400, detail="按对象提取时请至少勾选 1 个 Blender 对象")

    prefix = {"character_3d": "chr", "scene_3d": "scn", "prop": "prp", "avatar": "avt"}.get(body.category, "ast")
    asset_id = _slug_asset_id(prefix, body.name)
    asset = db.upsert_asset(
        asset_id,
        name=body.name.strip(),
        category=body.category,
        source="extracted",
        status="processing",
        summary=body.summary.strip() or f"提取自项目「{project['title'][:30]}」",
        tags=body.tags[:12],
        compatible_paradigms=CATEGORY_DEFAULT_PARADIGMS[body.category],
        file_format="blend",
        source_project_id=project["id"],
        meta={
            "scope": body.scope,
            "object_names": body.object_names,
            "collection_name": body.collection_name,
            "job_title": "正在从 3D 工程 scene.blend 提取资产并渲染封面图",
        },
    )
    try:
        job_id, node_id = await hub.dispatch_asset_job(
            asset_id=asset_id,
            action="extract_from_project",
            category=body.category,
            name=body.name.strip(),
            params={
                "project_id": project["id"],
                "scope": body.scope,
                "object_names": body.object_names,
                "collection_name": body.collection_name,
                "summary": asset["summary"],
                "tags": asset["tags"],
            },
        )
        asset = db.update_asset(asset_id, meta={**asset["meta"], "job_id": job_id, "node_id": node_id}) or asset
    except RuntimeError as exc:
        db.update_asset(asset_id, status="failed", error=str(exc))
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"asset": asset, "job_id": job_id}


@router.post("/extract-motion")
async def extract_motion_from_video(
    body: ExtractMotionFromVideoRequest,
    request: Request,
    _: str = Depends(require_operator_dep),
) -> dict[str, Any]:
    db = request.app.state.db
    hub = request.app.state.hub
    storage = request.app.state.storage
    if not body.source_url.strip() and not body.source_upload_id.strip():
        raise HTTPException(status_code=400, detail="请提供舞蹈视频链接（URL）或先上传本地舞蹈视频")
    if body.source_upload_id.strip() and not storage.resolve_source_upload(body.source_upload_id.strip()):
        raise HTTPException(status_code=400, detail="上传的舞蹈视频文件不存在或已过期，请重新上传")

    asset_id = _slug_asset_id("mot", body.name)
    asset = db.upsert_asset(
        asset_id,
        name=body.name.strip(),
        category="motion",
        source="extracted",
        status="processing",
        summary=body.summary.strip() or f"从舞蹈视频提取的 3D 骨架动作 ({body.duration_sec:.0f}s @ {body.target_fps}fps)",
        tags=list(body.tags[:12] or ["舞蹈动捕", "视频提取"]),
        compatible_paradigms=CATEGORY_DEFAULT_PARADIGMS["motion"],
        file_format="bvh",
        meta={
            "source_url": body.source_url.strip(),
            "source_upload_id": body.source_upload_id.strip(),
            "start_sec": body.start_sec,
            "duration_sec": body.duration_sec,
            "target_fps": body.target_fps,
            "mocap_backend": body.mocap_backend,
            "job_title": "正在 Mac mini 下载/分析视频并提取 3D 舞蹈骨架与原声 BGM",
        },
    )
    try:
        dl_cfg = db.get_provider_setting("downloader_settings")
        job_id, node_id = await hub.dispatch_asset_job(
            asset_id=asset_id,
            action="extract_motion_from_video",
            category="motion",
            name=body.name.strip(),
            params={
                "source_url": body.source_url.strip(),
                "source_upload_id": body.source_upload_id.strip(),
                "source_filename": body.source_filename.strip(),
                "downloader_plugin": body.downloader_plugin.strip() or "auto",
                "downloader_cookie": str(dl_cfg.get("cookie") or ""),
                "downloader_ua": str(dl_cfg.get("user_agent") or ""),
                "start_sec": float(body.start_sec),
                "duration_sec": float(body.duration_sec),
                "target_fps": int(body.target_fps),
                "mocap_backend": body.mocap_backend.strip() or "mediapipe_3d",
                "summary": asset["summary"],
                "tags": asset["tags"],
            },
        )
        asset = db.update_asset(asset_id, meta={**asset["meta"], "job_id": job_id, "node_id": node_id}) or asset
    except RuntimeError as exc:
        db.update_asset(asset_id, status="failed", error=str(exc))
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"asset": asset, "job_id": job_id}


@router.patch("/{asset_id}")
async def update_library_asset(
    asset_id: str,
    body: UpdateAssetRequest,
    request: Request,
    _: str = Depends(require_operator_dep),
) -> dict[str, Any]:
    db = request.app.state.db
    if not db.get_asset(asset_id):
        raise HTTPException(status_code=404, detail="Asset not found")
    updates: dict[str, Any] = {}
    if body.name is not None and body.name.strip():
        updates["name"] = body.name.strip()
    if body.summary is not None:
        updates["summary"] = body.summary.strip()
    if body.tags is not None:
        updates["tags"] = [str(t).strip() for t in body.tags if str(t).strip()][:12]
    if body.default_voice is not None:
        updates["default_voice"] = body.default_voice.strip()
    updated = db.update_asset(asset_id, **updates)
    return {"asset": updated}


@router.delete("/{asset_id}")
async def delete_library_asset(
    asset_id: str,
    request: Request,
    _: str = Depends(require_operator_dep),
) -> dict[str, Any]:
    db = request.app.state.db
    storage = request.app.state.storage
    hub = request.app.state.hub
    asset = db.get_asset(asset_id)
    if not asset:
        raise HTTPException(status_code=404, detail="Asset not found")
    if asset.get("source") == "builtin":
        raise HTTPException(status_code=400, detail="内置预置资产不可删除，仅支持删除上传、提取或 AI 生成的自定义资产")
    db.delete_asset(asset_id)
    storage.delete_asset_thumb(asset_id)
    try:
        await hub.dispatch_asset_job(
            asset_id=asset_id,
            action="delete_asset",
            category=asset["category"],
            name=asset["name"],
        )
    except RuntimeError:
        pass
    hub.publish_studio("asset.deleted", {"asset_id": asset_id})
    return {"deleted": True, "asset_id": asset_id}
