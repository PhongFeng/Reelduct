"""Protected Studio control plane API (projects, multi-turn chat, SSE logs, artifacts, nodes, evolution)."""
from __future__ import annotations

import asyncio
import json
from typing import Any, AsyncIterator

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field

from reelduct.core.models import (
    ASPECT_RATIOS,
    DIRECT_API_PRESETS,
    NATIVE_VIDEO_MODELS,
    GenerationOptions,
    QWEN3_VOICES,
    RunMode,
)
from reelduct.core.paradigms import PARADIGMS, get_paradigm
from reelduct.server.media import build_media_response

router = APIRouter(prefix="/api/studio", tags=["studio"])


def require_operator_dep(request: Request) -> str:
    return request.app.state.auth.require_operator(request)


class CreateProjectRequest(BaseModel):
    title: str = Field(default="", max_length=120)
    prompt: str = Field(min_length=2, max_length=8000)
    paradigm: str = "programmatic_code"
    mode: RunMode = "script"
    options: GenerationOptions = Field(default_factory=GenerationOptions)


class FollowupMessageRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=8000)
    mode: RunMode | None = None
    options: GenerationOptions | None = None


class SaveScriptRequest(BaseModel):
    storyboard: dict[str, Any]


class ApproveScriptRequest(BaseModel):
    storyboard: dict[str, Any] | None = None
    note: str = Field(default="", max_length=2000)
    options: GenerationOptions | None = None


class UpdateProjectRequest(BaseModel):
    title: str | None = Field(default=None, max_length=120)
    published: bool | None = None
    public_summary: str | None = Field(default=None, max_length=600)
    public_tag: str | None = Field(default=None, max_length=40)
    cli_backend: str | None = Field(default=None, max_length=40)
    model: str | None = Field(default=None, max_length=80)
    reasoning_effort: str | None = Field(default=None, max_length=20)


class CreateEvolutionRuleRequest(BaseModel):
    title: str = Field(min_length=2, max_length=120)
    instruction: str = Field(min_length=4, max_length=1000)
    category: str = "visual"


class UpdateEvolutionRuleRequest(BaseModel):
    title: str | None = Field(default=None, max_length=120)
    instruction: str | None = Field(default=None, max_length=1000)
    category: str | None = None
    enabled: bool | None = None


class UpdateVideoApiSettingsRequest(BaseModel):
    preset: str = Field(default="token_plan_cn", max_length=40)
    base_url: str = Field(default="", max_length=300)
    api_key: str | None = Field(default=None, max_length=300)
    clear_api_key: bool = False
    default_model_override: str = Field(default="", max_length=100)


class UpdateDownloaderSettingsRequest(BaseModel):
    cookie: str | None = Field(default=None, max_length=4000)
    clear_cookie: bool = False
    user_agent: str = Field(default="", max_length=400)


class ResumeRunRequest(BaseModel):
    cli_backend: str | None = Field(default=None, max_length=60)
    model: str | None = Field(default=None, max_length=120)
    reasoning_effort: str | None = Field(default=None, max_length=20)
    resume_checkpoint: bool = True


def _check_direct_api_ready(db: Any, paradigm: str, opts: GenerationOptions, mode: str) -> None:
    if mode != "render":
        return
    needs_key = (paradigm == "native_multimodal" and opts.video_provider == "direct_api") or (
        paradigm == "agent_orchestration" and opts.concept_image_source == "token_plan"
    )
    if not needs_key:
        return
    cloud_has_key = bool(db.get_video_api_public_status().get("configured"))
    node_has_key = any(
        bool((n.get("capabilities") or {}).get("direct_video_api_configured"))
        for n in db.list_nodes()
        if n.get("online")
    )
    if not cloud_has_key and not node_has_key:
        if paradigm == "agent_orchestration":
            raise HTTPException(
                status_code=400,
                detail="当前选择了「百炼 Token Plan 生图」，但尚未配置直连 API Key。请点击右上角算力节点图标配置，或切换为「自动（Codex 原生生图优先）」。",
            )
        raise HTTPException(
            status_code=400,
            detail="尚未配置「API Key 直连」凭证。请点击右上角算力节点图标填入阿里云百炼 / Token Plan API Key，或切换为「Qoder Agent (Token Plan)」通道。",
        )


def _derive_title(title: str, prompt: str) -> str:
    if title.strip():
        return title.strip()[:80]
    first_line = prompt.strip().splitlines()[0].strip()
    return first_line[:48] + ("…" if len(first_line) > 48 else "")


def _enrich_artifact(project_id: str, art: dict[str, Any], storage: Any | None = None) -> dict[str, Any]:
    web_path = storage.resolve_file(project_id, art["run_id"], "web.mp4", public=False) if storage else None
    poster_web_path = storage.resolve_file(project_id, art["run_id"], "poster_web.jpg", public=False) if storage else None
    video_url = f"/api/studio/media/{project_id}/{art['run_id']}/final.mp4"
    play_url = f"/api/studio/media/{project_id}/{art['run_id']}/web.mp4" if web_path else video_url
    poster_url = (
        f"/api/studio/media/{project_id}/{art['run_id']}/poster_web.jpg"
        if poster_web_path
        else (f"/api/studio/media/{project_id}/{art['run_id']}/poster.jpg" if art.get("poster_relpath") else None)
    )
    return {
        **art,
        "video_url": video_url,
        "play_url": play_url,
        "has_web_stream": bool(web_path),
        "web_file_size_bytes": web_path.stat().st_size if web_path else None,
        "poster_url": poster_url,
        "qc_url": f"/api/studio/media/{project_id}/{art['run_id']}/qc.json" if art.get("qc_relpath") else None,
        "storyboard_url": f"/api/studio/media/{project_id}/{art['run_id']}/storyboard.json" if art.get("storyboard_relpath") else None,
        "source_url": f"/api/studio/media/{project_id}/{art['run_id']}/source_bundle.json" if art.get("source_relpath") else None,
    }


@router.get("/bootstrap")
async def studio_bootstrap(request: Request, _: str = Depends(require_operator_dep)) -> dict[str, Any]:
    db = request.app.state.db
    storage = request.app.state.storage
    projects = db.list_projects(limit=100)
    for p in projects:
        if p.get("latest_artifact"):
            p["latest_artifact"] = _enrich_artifact(p["id"], p["latest_artifact"], storage)
    return {
        "paradigms": [p.model_dump() for p in PARADIGMS],
        "voices": [v.model_dump() for v in QWEN3_VOICES],
        "aspect_ratios": [a.model_dump() for a in ASPECT_RATIOS.values()],
        "native_video_models": [m.model_dump() for m in NATIVE_VIDEO_MODELS],
        "direct_api_presets": [p.model_dump() for p in DIRECT_API_PRESETS],
        "video_api_config": db.get_video_api_public_status(),
        "downloader_config": db.get_downloader_public_status(),
        "nodes": db.list_nodes(),
        "projects": projects,
        "assets": db.list_assets(),
        "evolution_rules": db.list_evolution_rules(),
    }


@router.get("/settings/video-api")
async def get_video_api_settings(request: Request, _: str = Depends(require_operator_dep)) -> dict[str, Any]:
    return {"video_api_config": request.app.state.db.get_video_api_public_status()}


@router.put("/settings/video-api")
async def update_video_api_settings(
    body: UpdateVideoApiSettingsRequest,
    request: Request,
    _: str = Depends(require_operator_dep),
) -> dict[str, Any]:
    db = request.app.state.db
    existing = db.get_provider_setting("direct_video_api")
    preset_map = {p.id: p.base_url for p in DIRECT_API_PRESETS}
    resolved_base = body.base_url.strip() or preset_map.get(body.preset, "") or str(existing.get("base_url") or "")
    new_cfg: dict[str, Any] = {
        "preset": body.preset.strip() or "token_plan_cn",
        "base_url": resolved_base,
        "default_model_override": body.default_model_override.strip(),
        "api_key": str(existing.get("api_key") or ""),
    }
    if body.clear_api_key:
        new_cfg["api_key"] = ""
    elif body.api_key is not None and body.api_key.strip():
        new_cfg["api_key"] = body.api_key.strip()
    db.set_provider_setting("direct_video_api", new_cfg)
    return {"video_api_config": db.get_video_api_public_status()}


@router.get("/settings/downloader")
async def get_downloader_settings(request: Request, _: str = Depends(require_operator_dep)) -> dict[str, Any]:
    return {"downloader_config": request.app.state.db.get_downloader_public_status()}


@router.put("/settings/downloader")
async def update_downloader_settings(
    body: UpdateDownloaderSettingsRequest,
    request: Request,
    _: str = Depends(require_operator_dep),
) -> dict[str, Any]:
    db = request.app.state.db
    existing = db.get_provider_setting("downloader_settings")
    new_cfg: dict[str, Any] = {
        "cookie": str(existing.get("cookie") or ""),
        "user_agent": body.user_agent.strip(),
    }
    if body.clear_cookie:
        new_cfg["cookie"] = ""
    elif body.cookie is not None and body.cookie.strip():
        new_cfg["cookie"] = body.cookie.strip()
    db.set_provider_setting("downloader_settings", new_cfg)
    return {"downloader_config": db.get_downloader_public_status()}


@router.post("/uploads/video")
async def upload_source_video(
    request: Request,
    file: UploadFile = File(...),
    _: str = Depends(require_operator_dep),
) -> dict[str, Any]:
    storage = request.app.state.storage
    try:
        info = await storage.save_source_upload(file)
    except ValueError as exc:
        msg = str(exc)
        status = 413 if "超过大小限制" in msg else 400
        raise HTTPException(status_code=status, detail=msg) from exc
    return info


@router.post("/uploads/avatar")
async def upload_custom_avatar(
    request: Request,
    file: UploadFile = File(...),
    _: str = Depends(require_operator_dep),
) -> dict[str, Any]:
    storage = request.app.state.storage
    try:
        info = await storage.save_avatar_upload(file)
    except ValueError as exc:
        msg = str(exc)
        status = 413 if "超过大小限制" in msg else 400
        raise HTTPException(status_code=status, detail=msg) from exc
    return info


@router.post("/uploads/audio")
async def upload_bgm_audio(
    request: Request,
    file: UploadFile = File(...),
    _: str = Depends(require_operator_dep),
) -> dict[str, Any]:
    storage = request.app.state.storage
    try:
        info = await storage.save_audio_upload(file)
    except ValueError as exc:
        msg = str(exc)
        status = 413 if "超过大小限制" in msg else 400
        raise HTTPException(status_code=status, detail=msg) from exc
    return info


@router.get("/nodes")
async def list_nodes(request: Request, _: str = Depends(require_operator_dep)) -> dict[str, Any]:
    return {"nodes": request.app.state.db.list_nodes()}


@router.get("/projects")
async def list_projects(request: Request, _: str = Depends(require_operator_dep)) -> dict[str, Any]:
    storage = request.app.state.storage
    projects = request.app.state.db.list_projects(limit=100)
    for p in projects:
        if p.get("latest_artifact"):
            p["latest_artifact"] = _enrich_artifact(p["id"], p["latest_artifact"], storage)
    return {"projects": projects}


@router.post("/projects")
async def create_project(
    body: CreateProjectRequest,
    request: Request,
    _: str = Depends(require_operator_dep),
) -> dict[str, Any]:
    spec = get_paradigm(body.paradigm)
    if not spec:
        raise HTTPException(status_code=400, detail=f"Unknown paradigm: {body.paradigm}")
    if spec.status != "active":
        raise HTTPException(status_code=400, detail=f"范式「{spec.name}」目前处于演进规划阶段，暂未激活")
    db = request.app.state.db
    hub = request.app.state.hub
    opts = body.options
    if body.paradigm == "native_multimodal":
        opts = opts.model_copy(update={"cli_backend": "qoder"})
    if body.paradigm == "video_editing":
        if not opts.source_url.strip() and not opts.source_upload_id.strip():
            raise HTTPException(status_code=400, detail="请提供源视频链接（URL）或先上传本地视频文件")
        if opts.source_upload_id.strip():
            if not request.app.state.storage.resolve_source_upload(opts.source_upload_id.strip()):
                raise HTTPException(status_code=400, detail="上传的源视频文件不存在或已过期，请重新上传")
    _check_direct_api_ready(db, body.paradigm, opts, body.mode)
    title = _derive_title(body.title, body.prompt)
    project = db.create_project(
        title=title,
        paradigm=body.paradigm,
        aspect_ratio=opts.aspect_ratio,
        voice=opts.voice,
        language=opts.language,
        voice_instruct=opts.voice_instruct,
        cli_backend=opts.cli_backend,
        model=opts.model,
        reasoning_effort=opts.reasoning_effort,
        video_provider=opts.video_provider,
        video_model=opts.video_model,
        video_resolution=opts.video_resolution,
        native_audio_mode=opts.native_audio_mode,
        blender_style=opts.blender_style,
        concept_image_source=opts.concept_image_source,
        image_model=opts.image_model,
        blender_render_engine=opts.blender_render_engine,
        blender_quality=opts.blender_quality,
        enable_subtitles=opts.enable_subtitles,
        reference_asset_ids=opts.reference_asset_ids,
        fps=opts.fps,
        source_url=opts.source_url,
        source_upload_id=opts.source_upload_id,
        source_filename=opts.source_filename,
        downloader_plugin=opts.downloader_plugin,
        edit_goal_preset=opts.edit_goal_preset,
        color_grade_preset=opts.color_grade_preset,
        enable_denoise=opts.enable_denoise,
        enable_stabilize=opts.enable_stabilize,
        auto_remove_silence=opts.auto_remove_silence,
        edit_audio_mode=opts.edit_audio_mode,
        subtitle_style=opts.subtitle_style,
        avatar_type=opts.avatar_type,
        avatar_id=opts.avatar_id,
        avatar_upload_id=opts.avatar_upload_id,
        avatar_upload_filename=opts.avatar_upload_filename,
        avatar_create_prompt=opts.avatar_create_prompt,
        avatar_gender=opts.avatar_gender,
        avatar_outfit=opts.avatar_outfit,
        dh_scene_template=opts.dh_scene_template,
        dh_backdrop_mode=opts.dh_backdrop_mode,
        dh_scene_prompt=opts.dh_scene_prompt,
        dh_framing=opts.dh_framing,
        dh_render_engine=opts.dh_render_engine,
        dh_quality=opts.dh_quality,
        dh_speech_speed=opts.dh_speech_speed,
        dh_mode=opts.dh_mode,
        dance_motion_id=opts.dance_motion_id,
        dance_stage_template=opts.dance_stage_template,
        dance_camera_mode=opts.dance_camera_mode,
        dance_enable_physics=opts.dance_enable_physics,
        dance_bgm_upload_id=opts.dance_bgm_upload_id,
        dance_bgm_filename=opts.dance_bgm_filename,
        dance_bgm_url=opts.dance_bgm_url,
        dance_max_duration_sec=opts.dance_max_duration_sec,
    )
    run = db.create_run(
        project_id=project["id"],
        prompt=body.prompt.strip(),
        options=opts.model_dump(),
        paradigm=body.paradigm,
        mode=body.mode,
        is_followup=False,
    )
    msg = db.add_message(project["id"], role="user", content=body.prompt.strip(), run_id=run["id"])
    ev_title = "脚本策划任务已入队" if body.mode == "script" else "视频渲染任务已入队"
    db.append_run_event(run["id"], stage="queued", kind="status", title=ev_title, detail="等待算力节点接单执行", progress=0.02)
    await hub.try_dispatch()
    project = db.get_project(project["id"])
    run = db.get_run(run["id"])
    hub.publish_studio("project.created", {"project_id": project["id"], "run_id": run["id"]})
    return {"project": project, "run": run, "message": msg}


@router.get("/projects/{project_id}")
async def get_project(
    project_id: str,
    request: Request,
    include_sources: bool = Query(default=True),
    events_limit: int = Query(default=500, ge=10, le=1000),
    _: str = Depends(require_operator_dep),
) -> dict[str, Any]:
    db = request.app.state.db
    storage = request.app.state.storage
    project = db.get_project(project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    messages = db.list_messages(project_id)
    runs = db.list_runs(project_id)
    artifacts = [_enrich_artifact(project_id, a, storage) for a in db.list_artifacts(project_id)]
    latest_storyboard = project.get("draft_storyboard")
    latest_sources = None
    latest_qc = None
    if artifacts:
        top = artifacts[0]
        if latest_storyboard is None:
            latest_storyboard = storage.read_json(project_id, top["run_id"], "storyboard.json")
        if include_sources:
            latest_sources = storage.read_json(project_id, top["run_id"], "source_bundle.json")
        latest_qc = storage.read_json(project_id, top["run_id"], "qc.json")
    if runs:
        latest_events, total_events_count = db.list_recent_run_events(runs[0]["id"], limit=events_limit)
    else:
        latest_events, total_events_count = [], 0
    return {
        "project": project,
        "messages": messages,
        "runs": runs,
        "artifacts": artifacts,
        "latest_events": latest_events,
        "total_events_count": total_events_count,
        "latest_storyboard": latest_storyboard,
        "latest_sources": latest_sources,
        "latest_qc": latest_qc,
    }


@router.patch("/projects/{project_id}")
async def update_project(
    project_id: str,
    body: UpdateProjectRequest,
    request: Request,
    _: str = Depends(require_operator_dep),
) -> dict[str, Any]:
    db = request.app.state.db
    if not db.get_project(project_id):
        raise HTTPException(status_code=404, detail="Project not found")
    updates: dict[str, Any] = {}
    if body.title is not None and body.title.strip():
        updates["title"] = body.title.strip()
    if body.published is not None:
        updates["published"] = body.published
    if body.public_summary is not None:
        updates["public_summary"] = body.public_summary.strip()
    if body.public_tag is not None and body.public_tag.strip():
        updates["public_tag"] = body.public_tag.strip()
    if body.cli_backend is not None and body.cli_backend.strip():
        updates["cli_backend"] = body.cli_backend.strip()
    if body.model is not None:
        updates["model"] = body.model.strip()
    if body.reasoning_effort is not None and body.reasoning_effort.strip() in ("low", "medium", "high"):
        updates["reasoning_effort"] = body.reasoning_effort.strip()
    project = db.update_project(project_id, **updates)
    return {"project": project}


@router.put("/projects/{project_id}/script")
async def save_project_script(
    project_id: str,
    body: SaveScriptRequest,
    request: Request,
    _: str = Depends(require_operator_dep),
) -> dict[str, Any]:
    db = request.app.state.db
    project = db.get_project(project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    scenes = body.storyboard.get("scenes") if isinstance(body.storyboard, dict) else None
    if not isinstance(scenes, list) or len(scenes) == 0:
        raise HTTPException(status_code=400, detail="脚本至少需要包含 1 个分镜场景")
    updated = db.update_project(
        project_id,
        draft_storyboard=body.storyboard,
        script_approved=False,
        status="script_review" if project["status"] != "running" else project["status"],
    )
    return {"project": updated, "latest_storyboard": body.storyboard}


@router.post("/projects/{project_id}/approve")
async def approve_script_and_render(
    project_id: str,
    body: ApproveScriptRequest,
    request: Request,
    _: str = Depends(require_operator_dep),
) -> dict[str, Any]:
    db = request.app.state.db
    hub = request.app.state.hub
    project = db.get_project(project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    for r in db.list_runs(project_id):
        if r["status"] in ("queued", "running"):
            raise HTTPException(status_code=409, detail="当前项目已有任务在执行中，请等待完成或先中止")
    storyboard = body.storyboard or project.get("draft_storyboard")
    if not isinstance(storyboard, dict) or not storyboard.get("scenes"):
        raise HTTPException(status_code=400, detail="请先生成或填写完整的分镜脚本后再审批渲染")

    opts = body.options or GenerationOptions(
        aspect_ratio=project["aspect_ratio"],
        fps=project.get("fps") or (24 if project["paradigm"] in ("agent_orchestration", "digital_human") else 30),
        voice=project["voice"],
        language=project["language"],
        voice_instruct=project["voice_instruct"] or "清晰自然、节奏明快且有重点强调的科技解说语气",
        cli_backend=project.get("cli_backend") or ("qoder" if project["paradigm"] == "native_multimodal" else "codex"),
        model=project.get("model") or "",
        reasoning_effort=project.get("reasoning_effort") or "medium",
        video_provider=project.get("video_provider") or "qoder_agent",
        video_model=project.get("video_model") or "happywan",
        video_resolution=project.get("video_resolution") or "720P",
        native_audio_mode=project.get("native_audio_mode") or "native_audio",
        blender_style=project.get("blender_style") or "stylized_3d",
        concept_image_source=project.get("concept_image_source") or "auto",
        image_model=project.get("image_model") or "qwen-image-3.0-pro",
        blender_render_engine=project.get("blender_render_engine") or "CYCLES",
        blender_quality=project.get("blender_quality") or "standard",
        enable_subtitles=project.get("enable_subtitles", True),
        reference_asset_ids=project.get("reference_asset_ids") or [],
        source_url=project.get("source_url") or "",
        source_upload_id=project.get("source_upload_id") or "",
        source_filename=project.get("source_filename") or "",
        downloader_plugin=project.get("downloader_plugin") or "auto",
        edit_goal_preset=project.get("edit_goal_preset") or "auto_enhance",
        color_grade_preset=project.get("color_grade_preset") or "natural_clean",
        enable_denoise=project.get("enable_denoise", False),
        enable_stabilize=project.get("enable_stabilize", False),
        auto_remove_silence=project.get("auto_remove_silence", False),
        edit_audio_mode=project.get("edit_audio_mode") or "enhance_original",
        subtitle_style=project.get("subtitle_style") or "clean_zh",
        avatar_type=project.get("avatar_type") or "vrm_virtual",
        avatar_id=project.get("avatar_id") or "vroid_sakura",
        avatar_upload_id=project.get("avatar_upload_id") or "",
        avatar_upload_filename=project.get("avatar_upload_filename") or "",
        avatar_create_prompt=project.get("avatar_create_prompt") or "",
        avatar_gender=project.get("avatar_gender") or "female",
        avatar_outfit=project.get("avatar_outfit") or "smart_casual",
        dh_scene_template=project.get("dh_scene_template") or "tech_studio",
        dh_backdrop_mode=project.get("dh_backdrop_mode") or "ai_virtual_studio",
        dh_scene_prompt=project.get("dh_scene_prompt") or "",
        dh_framing=project.get("dh_framing") or "half_body",
        dh_render_engine=project.get("dh_render_engine") or "EEVEE",
        dh_quality=project.get("dh_quality") or "standard",
        dh_speech_speed=project.get("dh_speech_speed") or 1.0,
        dh_mode=project.get("dh_mode") or "speech",
        dance_motion_id=project.get("dance_motion_id") or "",
        dance_stage_template=project.get("dance_stage_template") or "cyber_neon_stage",
        dance_camera_mode=project.get("dance_camera_mode") or "beat_auto",
        dance_enable_physics=project.get("dance_enable_physics", True),
        dance_bgm_upload_id=project.get("dance_bgm_upload_id") or "",
        dance_bgm_filename=project.get("dance_bgm_filename") or "",
        dance_bgm_url=project.get("dance_bgm_url") or "",
        dance_max_duration_sec=project.get("dance_max_duration_sec") or 15.0,
    )
    if project["paradigm"] == "video_editing":
        if not opts.source_url and project.get("source_url"):
            opts = opts.model_copy(update={"source_url": project["source_url"]})
        if not opts.source_upload_id and project.get("source_upload_id"):
            opts = opts.model_copy(
                update={
                    "source_upload_id": project["source_upload_id"],
                    "source_filename": project.get("source_filename") or "",
                }
            )
    if project["paradigm"] == "native_multimodal":
        opts = opts.model_copy(update={"cli_backend": "qoder"})
        if opts.video_provider == "direct_api" and not opts.direct_api_model_override:
            override = str(db.get_video_api_public_status().get("default_model_override") or "").strip()
            if override:
                opts = opts.model_copy(update={"direct_api_model_override": override})
    _check_direct_api_ready(db, project["paradigm"], opts, "render")
    db.update_project(
        project_id,
        draft_storyboard=storyboard,
        script_approved=True,
        aspect_ratio=opts.aspect_ratio,
        voice=opts.voice,
        language=opts.language,
        voice_instruct=opts.voice_instruct,
        cli_backend=opts.cli_backend,
        model=opts.model,
        reasoning_effort=opts.reasoning_effort,
        video_provider=opts.video_provider,
        video_model=opts.video_model,
        video_resolution=opts.video_resolution,
        native_audio_mode=opts.native_audio_mode,
        blender_style=opts.blender_style,
        concept_image_source=opts.concept_image_source,
        image_model=opts.image_model,
        blender_render_engine=opts.blender_render_engine,
        blender_quality=opts.blender_quality,
        enable_subtitles=opts.enable_subtitles,
        reference_asset_ids=opts.reference_asset_ids,
        fps=opts.fps,
        source_url=opts.source_url,
        source_upload_id=opts.source_upload_id,
        source_filename=opts.source_filename,
        downloader_plugin=opts.downloader_plugin,
        edit_goal_preset=opts.edit_goal_preset,
        color_grade_preset=opts.color_grade_preset,
        enable_denoise=opts.enable_denoise,
        enable_stabilize=opts.enable_stabilize,
        auto_remove_silence=opts.auto_remove_silence,
        edit_audio_mode=opts.edit_audio_mode,
        subtitle_style=opts.subtitle_style,
        avatar_type=opts.avatar_type,
        avatar_id=opts.avatar_id,
        avatar_upload_id=opts.avatar_upload_id,
        avatar_upload_filename=opts.avatar_upload_filename,
        avatar_create_prompt=opts.avatar_create_prompt,
        avatar_gender=opts.avatar_gender,
        avatar_outfit=opts.avatar_outfit,
        dh_scene_template=opts.dh_scene_template,
        dh_backdrop_mode=opts.dh_backdrop_mode,
        dh_scene_prompt=opts.dh_scene_prompt,
        dh_framing=opts.dh_framing,
        dh_render_engine=opts.dh_render_engine,
        dh_quality=opts.dh_quality,
        dh_speech_speed=opts.dh_speech_speed,
        dh_mode=opts.dh_mode,
        dance_motion_id=opts.dance_motion_id,
        dance_stage_template=opts.dance_stage_template,
        dance_camera_mode=opts.dance_camera_mode,
        dance_enable_physics=opts.dance_enable_physics,
        dance_bgm_upload_id=opts.dance_bgm_upload_id,
        dance_bgm_filename=opts.dance_bgm_filename,
        dance_bgm_url=opts.dance_bgm_url,
        dance_max_duration_sec=opts.dance_max_duration_sec,
    )
    prompt_text = body.note.strip() or (
        "已审批多模态分镜脚本，请按已锁定分镜调用视频生成模型渲染并封装高清成片。"
        if project["paradigm"] == "native_multimodal"
        else (
            "已审批 3D 制片蓝图，请按已锁定蓝图执行概念定妆、Blender 5.3 建模与骨骼动画、视觉自检并渲染封装高清成片。"
            if project["paradigm"] == "agent_orchestration"
            else (
                "已审批视频编辑与增强方案，请按已锁定方案调用本地后期 MCP 工具完成精剪、调色、字幕、Before/After 视觉自检并封装高清成片。"
                if project["paradigm"] == "video_editing"
                else (
                    (
                        "已审批 3D 舞蹈 MV 蓝图，请按已锁定舞美与运镜方案加载虚拟偶像、执行全身 22 骨舞蹈重定向与发裙物理烘焙、搭建 3D 舞台并渲染封装高清 MV。"
                        if opts.dh_mode == "dance"
                        else "已审批数字人表演蓝图，请按已锁定台词、表情与关键词手势在 Blender 5.3 虚拟制片摄影棚中复用角色、完成中文语音音素强对齐、口型视觉自检并渲染封装高清成片。"
                    )
                    if project["paradigm"] == "digital_human"
                    else "已审批分镜脚本，请严格按照已确认脚本合成配音并渲染输出高清视频。"
                )
            )
        )
    )
    active_has_session = (
        (opts.cli_backend == "codex" and bool(project.get("codex_thread_id")))
        or (opts.cli_backend == "antigravity" and bool(project.get("agy_conversation_id")))
        or (opts.cli_backend == "qoder" and bool(project.get("qoder_session_id")))
    )
    run = db.create_run(
        project_id=project_id,
        prompt=prompt_text,
        options=opts.model_dump(),
        paradigm=project["paradigm"],
        mode="render",
        is_followup=active_has_session,
        codex_thread_id=project.get("codex_thread_id") if opts.cli_backend == "codex" else None,
    )
    msg = db.add_message(project_id, role="user", content=f"✓ {prompt_text}", run_id=run["id"])
    db.append_run_event(run["id"], stage="queued", kind="status", title="脚本已审批 · 渲染任务入队", detail="等待算力节点按已审批脚本合成配音与成片", progress=0.02)
    await hub.try_dispatch()
    return {"project": db.get_project(project_id), "run": db.get_run(run["id"]), "message": msg}


@router.post("/projects/{project_id}/runs/{run_id}/resume")
async def resume_failed_run(
    project_id: str,
    run_id: str,
    body: ResumeRunRequest,
    request: Request,
    _: str = Depends(require_operator_dep),
) -> dict[str, Any]:
    """One-click resume/retry of an interrupted, failed, or cancelled run (same Agent or switched Agent)."""
    db = request.app.state.db
    hub = request.app.state.hub
    project = db.get_project(project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    orig_run = db.get_run(run_id)
    if not orig_run or orig_run["project_id"] != project_id:
        raise HTTPException(status_code=404, detail="Run not found")
    if orig_run["status"] not in ("failed", "cancelled"):
        raise HTTPException(status_code=400, detail="仅失败或已中止的任务支持恢复重试")
    for r in db.list_runs(project_id):
        if r["status"] in ("queued", "running"):
            raise HTTPException(status_code=409, detail="当前项目已有任务在执行中，请等待完成或先中止")

    base_opts = dict(orig_run.get("options") or {})
    if body.cli_backend is not None and body.cli_backend.strip():
        base_opts["cli_backend"] = body.cli_backend.strip()
    elif project.get("cli_backend"):
        base_opts["cli_backend"] = project["cli_backend"]
    if body.model is not None:
        base_opts["model"] = body.model.strip()
    elif project.get("model") and base_opts.get("cli_backend") == project.get("cli_backend"):
        base_opts["model"] = project["model"]
    if body.reasoning_effort is not None and body.reasoning_effort.strip() in ("low", "medium", "high"):
        base_opts["reasoning_effort"] = body.reasoning_effort.strip()
    run_mode = orig_run.get("mode") or "render"
    base_opts["resume_checkpoint"] = bool(body.resume_checkpoint and run_mode == "render")

    opts = GenerationOptions.model_validate(base_opts)
    if project["paradigm"] == "native_multimodal":
        opts = opts.model_copy(update={"cli_backend": "qoder"})
    _check_direct_api_ready(db, project["paradigm"], opts, run_mode)

    db.update_project(
        project_id,
        cli_backend=opts.cli_backend,
        model=opts.model,
        reasoning_effort=opts.reasoning_effort,
        status="queued",
    )
    use_codex_thread = project.get("codex_thread_id") if opts.cli_backend == "codex" else None
    new_run = db.create_run(
        project_id=project_id,
        prompt=orig_run["prompt"] or project["title"],
        options=opts.model_dump(),
        paradigm=project["paradigm"],
        mode=run_mode,
        is_followup=bool(orig_run.get("is_followup")) and (
            (opts.cli_backend == "codex" and bool(project.get("codex_thread_id")))
            or (opts.cli_backend == "antigravity" and bool(project.get("agy_conversation_id")))
            or (opts.cli_backend == "qoder" and bool(project.get("qoder_session_id")))
        ),
        codex_thread_id=use_codex_thread,
    )
    resume_note = (
        f"↻ 尝试恢复中断任务（{opts.cli_backend}"
        + (f" · {opts.model}" if opts.model else "")
        + (" · 断点续渲" if opts.resume_checkpoint else "")
        + "）"
    )
    msg = db.add_message(project_id, role="user", content=resume_note, run_id=new_run["id"])
    db.append_run_event(
        new_run["id"],
        stage="queued",
        kind="status",
        title="任务恢复入队",
        detail=f"从任务 {run_id} 恢复执行（Agent={opts.cli_backend}" + (" · 启用断点续渲" if opts.resume_checkpoint else "") + "）",
        progress=0.02,
        meta={"resumed_from": run_id, "resume_checkpoint": opts.resume_checkpoint},
    )
    dispatched = await hub.try_dispatch()
    return {
        "project": db.get_project(project_id),
        "run": db.get_run(new_run["id"]),
        "message": msg,
        "dispatched": dispatched,
    }


@router.delete("/projects/{project_id}")
async def delete_project(
    project_id: str,
    request: Request,
    _: str = Depends(require_operator_dep),
) -> dict[str, Any]:
    db = request.app.state.db
    storage = request.app.state.storage
    project = db.get_project(project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    for run in db.list_runs(project_id):
        if run["status"] in ("queued", "running"):
            await request.app.state.hub.cancel_run(run["id"], reason="项目已删除")
    db.delete_project(project_id)
    storage.delete_project_artifacts(project_id)
    return {"deleted": True, "project_id": project_id}


@router.post("/projects/{project_id}/messages")
async def send_followup(
    project_id: str,
    body: FollowupMessageRequest,
    request: Request,
    _: str = Depends(require_operator_dep),
) -> dict[str, Any]:
    db = request.app.state.db
    hub = request.app.state.hub
    project = db.get_project(project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    for r in db.list_runs(project_id):
        if r["status"] in ("queued", "running"):
            raise HTTPException(status_code=409, detail="当前项目已有任务在执行中，请等待完成或先中止当前任务")
    opts = body.options or GenerationOptions(
        aspect_ratio=project["aspect_ratio"],
        fps=project.get("fps") or (24 if project["paradigm"] in ("agent_orchestration", "digital_human") else 30),
        voice=project["voice"],
        language=project["language"],
        voice_instruct=project["voice_instruct"] or "清晰自然、节奏明快且有重点强调的科技解说语气",
        cli_backend=project.get("cli_backend") or ("qoder" if project["paradigm"] == "native_multimodal" else "codex"),
        model=project.get("model") or "",
        reasoning_effort=project.get("reasoning_effort") or "medium",
        video_provider=project.get("video_provider") or "qoder_agent",
        video_model=project.get("video_model") or "happywan",
        video_resolution=project.get("video_resolution") or "720P",
        native_audio_mode=project.get("native_audio_mode") or "native_audio",
        blender_style=project.get("blender_style") or "stylized_3d",
        concept_image_source=project.get("concept_image_source") or "auto",
        image_model=project.get("image_model") or "qwen-image-3.0-pro",
        blender_render_engine=project.get("blender_render_engine") or "CYCLES",
        blender_quality=project.get("blender_quality") or "standard",
        enable_subtitles=project.get("enable_subtitles", True),
        reference_asset_ids=project.get("reference_asset_ids") or [],
        source_url=project.get("source_url") or "",
        source_upload_id=project.get("source_upload_id") or "",
        source_filename=project.get("source_filename") or "",
        downloader_plugin=project.get("downloader_plugin") or "auto",
        edit_goal_preset=project.get("edit_goal_preset") or "auto_enhance",
        color_grade_preset=project.get("color_grade_preset") or "natural_clean",
        enable_denoise=project.get("enable_denoise", False),
        enable_stabilize=project.get("enable_stabilize", False),
        auto_remove_silence=project.get("auto_remove_silence", False),
        edit_audio_mode=project.get("edit_audio_mode") or "enhance_original",
        subtitle_style=project.get("subtitle_style") or "clean_zh",
        avatar_type=project.get("avatar_type") or "vrm_virtual",
        avatar_id=project.get("avatar_id") or "vroid_sakura",
        avatar_upload_id=project.get("avatar_upload_id") or "",
        avatar_upload_filename=project.get("avatar_upload_filename") or "",
        avatar_create_prompt=project.get("avatar_create_prompt") or "",
        avatar_gender=project.get("avatar_gender") or "female",
        avatar_outfit=project.get("avatar_outfit") or "smart_casual",
        dh_scene_template=project.get("dh_scene_template") or "tech_studio",
        dh_backdrop_mode=project.get("dh_backdrop_mode") or "ai_virtual_studio",
        dh_scene_prompt=project.get("dh_scene_prompt") or "",
        dh_framing=project.get("dh_framing") or "half_body",
        dh_render_engine=project.get("dh_render_engine") or "EEVEE",
        dh_quality=project.get("dh_quality") or "standard",
        dh_speech_speed=project.get("dh_speech_speed") or 1.0,
        dh_mode=project.get("dh_mode") or "speech",
        dance_motion_id=project.get("dance_motion_id") or "",
        dance_stage_template=project.get("dance_stage_template") or "cyber_neon_stage",
        dance_camera_mode=project.get("dance_camera_mode") or "beat_auto",
        dance_enable_physics=project.get("dance_enable_physics", True),
        dance_bgm_upload_id=project.get("dance_bgm_upload_id") or "",
        dance_bgm_filename=project.get("dance_bgm_filename") or "",
        dance_bgm_url=project.get("dance_bgm_url") or "",
        dance_max_duration_sec=project.get("dance_max_duration_sec") or 15.0,
    )
    if project["paradigm"] == "video_editing":
        if not opts.source_url and project.get("source_url"):
            opts = opts.model_copy(update={"source_url": project["source_url"]})
        if not opts.source_upload_id and project.get("source_upload_id"):
            opts = opts.model_copy(
                update={
                    "source_upload_id": project["source_upload_id"],
                    "source_filename": project.get("source_filename") or "",
                }
            )
    if project["paradigm"] == "native_multimodal":
        opts = opts.model_copy(update={"cli_backend": "qoder"})
    has_artifacts = len(db.list_artifacts(project_id)) > 0
    resolved_mode: RunMode = body.mode or ("render" if has_artifacts else "script")
    _check_direct_api_ready(db, project["paradigm"], opts, resolved_mode)
    db.update_project(
        project_id,
        aspect_ratio=opts.aspect_ratio,
        voice=opts.voice,
        language=opts.language,
        voice_instruct=opts.voice_instruct,
        cli_backend=opts.cli_backend,
        model=opts.model,
        reasoning_effort=opts.reasoning_effort,
        video_provider=opts.video_provider,
        video_model=opts.video_model,
        video_resolution=opts.video_resolution,
        native_audio_mode=opts.native_audio_mode,
        blender_style=opts.blender_style,
        concept_image_source=opts.concept_image_source,
        image_model=opts.image_model,
        blender_render_engine=opts.blender_render_engine,
        blender_quality=opts.blender_quality,
        enable_subtitles=opts.enable_subtitles,
        reference_asset_ids=opts.reference_asset_ids,
        fps=opts.fps,
        source_url=opts.source_url,
        source_upload_id=opts.source_upload_id,
        source_filename=opts.source_filename,
        downloader_plugin=opts.downloader_plugin,
        edit_goal_preset=opts.edit_goal_preset,
        color_grade_preset=opts.color_grade_preset,
        enable_denoise=opts.enable_denoise,
        enable_stabilize=opts.enable_stabilize,
        auto_remove_silence=opts.auto_remove_silence,
        edit_audio_mode=opts.edit_audio_mode,
        subtitle_style=opts.subtitle_style,
        avatar_type=opts.avatar_type,
        avatar_id=opts.avatar_id,
        avatar_upload_id=opts.avatar_upload_id,
        avatar_upload_filename=opts.avatar_upload_filename,
        avatar_create_prompt=opts.avatar_create_prompt,
        avatar_gender=opts.avatar_gender,
        avatar_outfit=opts.avatar_outfit,
        dh_scene_template=opts.dh_scene_template,
        dh_backdrop_mode=opts.dh_backdrop_mode,
        dh_scene_prompt=opts.dh_scene_prompt,
        dh_framing=opts.dh_framing,
        dh_render_engine=opts.dh_render_engine,
        dh_quality=opts.dh_quality,
        dh_speech_speed=opts.dh_speech_speed,
        dh_mode=opts.dh_mode,
        dance_motion_id=opts.dance_motion_id,
        dance_stage_template=opts.dance_stage_template,
        dance_camera_mode=opts.dance_camera_mode,
        dance_enable_physics=opts.dance_enable_physics,
        dance_bgm_upload_id=opts.dance_bgm_upload_id,
        dance_bgm_filename=opts.dance_bgm_filename,
        dance_bgm_url=opts.dance_bgm_url,
        dance_max_duration_sec=opts.dance_max_duration_sec,
    )
    run = db.create_run(
        project_id=project_id,
        prompt=body.prompt.strip(),
        options=opts.model_dump(),
        paradigm=project["paradigm"],
        mode=resolved_mode,
        is_followup=True,
        codex_thread_id=project["codex_thread_id"],
    )
    msg = db.add_message(project_id, role="user", content=body.prompt.strip(), run_id=run["id"])
    ev_title = "脚本修改任务已入队" if resolved_mode == "script" else "迭代修改任务已入队"
    db.append_run_event(run["id"], stage="queued", kind="status", title=ev_title, detail="等待算力节点接单执行", progress=0.02)
    await hub.try_dispatch()
    return {"project": db.get_project(project_id), "run": db.get_run(run["id"]), "message": msg}


@router.post("/runs/{run_id}/cancel")
async def cancel_run(
    run_id: str,
    request: Request,
    _: str = Depends(require_operator_dep),
) -> dict[str, Any]:
    run = await request.app.state.hub.cancel_run(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")
    return {"run": run}


@router.get("/runs/{run_id}/events")
async def get_run_events(
    run_id: str,
    request: Request,
    after_seq: int = Query(default=0, ge=0),
    _: str = Depends(require_operator_dep),
) -> dict[str, Any]:
    db = request.app.state.db
    run = db.get_run(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")
    return {"run": run, "events": db.list_run_events(run_id, after_seq=after_seq)}


@router.get("/runs/{run_id}/stream")
async def stream_run_events(
    run_id: str,
    request: Request,
    after_seq: int = Query(default=0, ge=0),
    _: str = Depends(require_operator_dep),
) -> StreamingResponse:
    db = request.app.state.db
    hub = request.app.state.hub
    run = db.get_run(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")

    async def event_generator() -> AsyncIterator[str]:
        q = hub.subscribe_run(run_id)
        last_seq = after_seq
        try:
            # Replay missed events first.
            history = db.list_run_events(run_id, after_seq=last_seq)
            for ev in history:
                last_seq = max(last_seq, int(ev["seq"]))
                yield f"id: {ev['seq']}\nevent: log\ndata: {json.dumps(ev, ensure_ascii=False)}\n\n"

            latest_run = db.get_run(run_id)
            if latest_run and latest_run["status"] in ("succeeded", "failed", "cancelled"):
                done_payload = {
                    "status": latest_run["status"],
                    "artifact_id": latest_run["artifact_id"],
                    "error": latest_run["error"],
                    "summary": latest_run["assistant_summary"],
                }
                yield f"event: done\ndata: {json.dumps(done_payload, ensure_ascii=False)}\n\n"
                return

            while True:
                if await request.is_disconnected():
                    break
                try:
                    item = await asyncio.wait_for(q.get(), timeout=15.0)
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
                    continue
                ev_type = item.get("event", "log")
                ev_data = item.get("data", {})
                if ev_type == "log":
                    seq = int(ev_data.get("seq", 0))
                    if seq <= last_seq:
                        continue
                    last_seq = seq
                    yield f"id: {seq}\nevent: log\ndata: {json.dumps(ev_data, ensure_ascii=False)}\n\n"
                elif ev_type == "done":
                    yield f"event: done\ndata: {json.dumps(ev_data, ensure_ascii=False)}\n\n"
                    break
        finally:
            hub.unsubscribe_run(run_id, q)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


@router.get("/media/{project_id}/{run_id}/{filename}")
async def studio_media(
    project_id: str,
    run_id: str,
    filename: str,
    request: Request,
    download: bool = Query(default=False),
    _: str = Depends(require_operator_dep),
) -> Response:
    storage = request.app.state.storage
    cfg = request.app.state.config
    path = storage.resolve_file(project_id, run_id, filename, public=False)
    if not path:
        raise HTTPException(status_code=404, detail="Artifact file not found")
    if filename.endswith(".mp4"):
        media_type = "video/mp4"
    elif filename.endswith(".jpg"):
        media_type = "image/jpeg"
    else:
        media_type = "application/json"
    return build_media_response(
        path,
        artifacts_root=storage.root,
        media_type=media_type,
        filename=filename,
        cache_control="private, max-age=31536000, immutable",
        download=download,
        accel_redirect_prefix=cfg.accel_redirect_prefix,
    )


@router.get("/evolution")
async def list_evolution(request: Request, _: str = Depends(require_operator_dep)) -> dict[str, Any]:
    return {"rules": request.app.state.db.list_evolution_rules()}


@router.post("/evolution")
async def create_evolution(
    body: CreateEvolutionRuleRequest,
    request: Request,
    _: str = Depends(require_operator_dep),
) -> dict[str, Any]:
    rule = request.app.state.db.create_evolution_rule(
        title=body.title,
        instruction=body.instruction,
        category=body.category,
        source="operator",
    )
    await request.app.state.hub.broadcast_evolution_rules()
    return {"rule": rule}


@router.patch("/evolution/{rule_id}")
async def update_evolution(
    rule_id: str,
    body: UpdateEvolutionRuleRequest,
    request: Request,
    _: str = Depends(require_operator_dep),
) -> dict[str, Any]:
    updates = body.model_dump(exclude_none=True)
    rule = request.app.state.db.update_evolution_rule(rule_id, **updates)
    if not rule:
        raise HTTPException(status_code=404, detail="Rule not found")
    await request.app.state.hub.broadcast_evolution_rules()
    return {"rule": rule}


@router.delete("/evolution/{rule_id}")
async def delete_evolution(
    rule_id: str,
    request: Request,
    _: str = Depends(require_operator_dep),
) -> dict[str, Any]:
    ok = request.app.state.db.delete_evolution_rule(rule_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Rule not found")
    await request.app.state.hub.broadcast_evolution_rules()
    return {"deleted": True}
