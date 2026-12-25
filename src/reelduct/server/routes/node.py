"""Compute node WebSocket gateway and streaming artifact upload endpoints."""
from __future__ import annotations

import json
import logging

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse

from reelduct.core.protocol import NodeHelloMessage
from reelduct.server.media import schedule_web_renditions

logger = logging.getLogger("reelduct.node_route")
router = APIRouter(prefix="/api/node", tags=["node"])


@router.websocket("/ws")
async def node_websocket(websocket: WebSocket) -> None:
    auth = websocket.app.state.auth
    hub = websocket.app.state.hub
    auth_header = websocket.headers.get("authorization")
    if not auth.verify_node_bearer(auth_header):
        await websocket.close(code=4401, reason="Unauthorized node token")
        return

    await websocket.accept()
    node_id: str | None = None
    try:
        first_raw = await websocket.receive_text()
        hello = NodeHelloMessage.model_validate_json(first_raw)
        node_id = hello.node_id
        await hub.register_node(websocket, hello)
        while True:
            raw = await websocket.receive_text()
            await hub.handle_node_message(node_id, raw)
    except WebSocketDisconnect:
        logger.info("Compute node %s disconnected", node_id)
    except Exception as exc:
        logger.warning("Compute node %s websocket error: %s", node_id, exc)
    finally:
        if node_id:
            await hub.unregister_node(node_id, websocket)


@router.post("/runs/{run_id}/artifacts")
async def upload_run_artifacts(
    run_id: str,
    request: Request,
    video: UploadFile = File(...),
    poster: UploadFile | None = File(default=None),
    qc: UploadFile | None = File(default=None),
    storyboard: UploadFile | None = File(default=None),
    source_bundle: UploadFile | None = File(default=None),
    metadata_json: str = Form(default="{}"),
) -> dict[str, object]:
    auth = request.app.state.auth
    if not auth.verify_node_bearer(request.headers.get("authorization")):
        raise HTTPException(status_code=401, detail="Invalid node bearer token")

    db = request.app.state.db
    storage = request.app.state.storage
    run = db.get_run(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")

    project_id = run["project_id"]
    run_dir = storage.run_dir(project_id, run_id)

    video_dest = run_dir / "final.mp4"
    video_size = await storage.save_upload(video_dest, video)
    video_rel = f"{project_id}/{run_id}/final.mp4"

    poster_rel = ""
    if poster is not None:
        await storage.save_upload(run_dir / "poster.jpg", poster)
        poster_rel = f"{project_id}/{run_id}/poster.jpg"

    qc_rel = ""
    if qc is not None:
        await storage.save_upload(run_dir / "qc.json", qc)
        qc_rel = f"{project_id}/{run_id}/qc.json"

    storyboard_rel = ""
    if storyboard is not None:
        await storage.save_upload(run_dir / "storyboard.json", storyboard)
        storyboard_rel = f"{project_id}/{run_id}/storyboard.json"

    source_rel = ""
    if source_bundle is not None:
        await storage.save_upload(run_dir / "source_bundle.json", source_bundle)
        source_rel = f"{project_id}/{run_id}/source_bundle.json"

    try:
        meta = json.loads(metadata_json or "{}")
    except json.JSONDecodeError:
        meta = {}

    artifact = db.create_artifact(
        project_id=project_id,
        run_id=run_id,
        video_relpath=video_rel,
        poster_relpath=poster_rel,
        qc_relpath=qc_rel,
        storyboard_relpath=storyboard_rel,
        source_relpath=source_rel,
        duration_sec=float(meta.get("duration_sec", 0.0)),
        width=int(meta.get("width", 0)),
        height=int(meta.get("height", 0)),
        file_size_bytes=video_size,
    )
    schedule_web_renditions(run_dir)
    return {"artifact_id": artifact["id"], "version": artifact["version"], "size_bytes": video_size}


@router.get("/uploads/{upload_id}")
async def download_source_upload(upload_id: str, request: Request) -> FileResponse:
    auth = request.app.state.auth
    if not auth.verify_node_bearer(request.headers.get("authorization")):
        raise HTTPException(status_code=401, detail="Invalid node bearer token")
    storage = request.app.state.storage
    path = storage.resolve_source_upload(upload_id)
    if not path:
        raise HTTPException(status_code=404, detail="Uploaded file not found")
    return FileResponse(path, media_type="application/octet-stream", filename=path.name)


@router.post("/assets/{asset_id}/sync")
async def sync_node_asset(
    asset_id: str,
    request: Request,
    metadata_json: str = Form(default="{}"),
    thumb: UploadFile | None = File(default=None),
) -> dict[str, object]:
    """Receive lightweight asset metadata + thumbnail synced from Mac mini compute node."""
    auth = request.app.state.auth
    if not auth.verify_node_bearer(request.headers.get("authorization")):
        raise HTTPException(status_code=401, detail="Invalid node bearer token")

    db = request.app.state.db
    storage = request.app.state.storage
    hub = request.app.state.hub
    try:
        meta = json.loads(metadata_json or "{}")
        if not isinstance(meta, dict):
            meta = {}
    except json.JSONDecodeError:
        meta = {}

    thumb_rel: str | None = None
    if thumb is not None:
        try:
            thumb_rel = await storage.save_asset_thumb(asset_id, thumb)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    existing = db.get_asset(asset_id)
    name = str(meta.get("name") or (existing["name"] if existing else asset_id))
    category = str(meta.get("category") or (existing["category"] if existing else "prop"))
    source = str(meta.get("source") or (existing["source"] if existing else "builtin"))
    status = str(meta.get("status") or "ready")
    asset = db.upsert_asset(
        asset_id,
        name=name,
        category=category,
        source=source,
        status=status,
        summary=str(meta.get("summary") or ""),
        tags=meta.get("tags") if isinstance(meta.get("tags"), list) else None,
        compatible_paradigms=meta.get("compatible_paradigms")
        if isinstance(meta.get("compatible_paradigms"), list)
        else None,
        rig_profile=str(meta.get("rig_profile") or ""),
        gender=str(meta.get("gender") or ""),
        default_voice=str(meta.get("default_voice") or ""),
        file_format=str(meta.get("file_format") or ""),
        file_size_bytes=int(meta.get("file_size_bytes") or 0),
        source_project_id=str(meta.get("source_project_id") or ""),
        node_id=str(meta.get("node_id") or ""),
        thumb_relpath=thumb_rel,
        meta=meta.get("meta") if isinstance(meta.get("meta"), dict) else None,
        error=str(meta.get("error") or ""),
    )
    hub.publish_studio("asset.updated", asset)
    return {"asset": asset}
