"""Public read-only endpoints (6 paradigms + published showcase gallery)."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import Response

from reelduct import __version__
from reelduct.core.models import ASPECT_RATIOS, QWEN3_VOICES
from reelduct.core.paradigms import PARADIGMS
from reelduct.server.media import build_media_response

router = APIRouter(tags=["public"])


@router.get("/api/health")
async def health(request: Request) -> dict[str, object]:
    db = request.app.state.db
    nodes = db.list_nodes()
    online_nodes = sum(1 for n in nodes if n["online"])
    return {
        "ok": True,
        "service": "reelduct-control-plane",
        "version": __version__,
        "online_nodes": online_nodes,
    }


@router.get("/api/public/paradigms")
async def public_paradigms() -> dict[str, object]:
    return {
        "paradigms": [p.model_dump() for p in PARADIGMS],
        "voices": [v.model_dump() for v in QWEN3_VOICES],
        "aspect_ratios": [a.model_dump() for a in ASPECT_RATIOS.values()],
    }


@router.get("/api/public/showcase")
async def public_showcase(request: Request) -> dict[str, object]:
    db = request.app.state.db
    storage = request.app.state.storage
    published = db.list_published_projects(limit=40)
    items = []
    for proj in published:
        art = proj.get("latest_artifact")
        if not art:
            continue
        run = db.get_run(art["run_id"])
        sb = proj.get("draft_storyboard") or storage.read_json(proj["id"], art["run_id"], "storyboard.json")
        scenes_preview = []
        if isinstance(sb, dict) and isinstance(sb.get("scenes"), list):
            for sc in sb["scenes"][:12]:
                if isinstance(sc, dict):
                    scenes_preview.append(
                        {
                            "title": str(sc.get("title") or ""),
                            "narration": str(sc.get("narration") or ""),
                        }
                    )
        web_path = storage.resolve_file(proj["id"], art["run_id"], "web.mp4", public=True)
        poster_web_path = storage.resolve_file(proj["id"], art["run_id"], "poster_web.jpg", public=True)
        video_url = f"/api/public/media/{proj['id']}/{art['run_id']}/final.mp4"
        play_url = f"/api/public/media/{proj['id']}/{art['run_id']}/web.mp4" if web_path else video_url
        poster_url = (
            f"/api/public/media/{proj['id']}/{art['run_id']}/poster_web.jpg"
            if poster_web_path
            else (f"/api/public/media/{proj['id']}/{art['run_id']}/poster.jpg" if art.get("poster_relpath") else None)
        )
        items.append(
            {
                "id": proj["id"],
                "title": proj["title"],
                "paradigm": proj["paradigm"],
                "aspect_ratio": proj["aspect_ratio"],
                "voice": proj["voice"],
                "tag": proj.get("public_tag") or "产品演示",
                "cli_backend": (run.get("cli_backend") if run else "") or proj.get("cli_backend") or "codex",
                "model_used": (run.get("model_used") if run else "") or proj.get("model") or "",
                "video_model": proj.get("video_model") if proj["paradigm"] == "native_multimodal" else "",
                "summary": proj.get("public_summary") or (run.get("assistant_summary") if run else "") or "",
                "scenes": scenes_preview,
                "version": art["version"],
                "duration_sec": art["duration_sec"],
                "width": art["width"],
                "height": art["height"],
                "file_size_bytes": art.get("file_size_bytes") or 0,
                "web_file_size_bytes": web_path.stat().st_size if web_path else None,
                "has_web_stream": bool(web_path),
                "video_url": video_url,
                "play_url": play_url,
                "poster_url": poster_url,
                "updated_at": proj["updated_at"],
            }
        )
    nodes = db.list_nodes()
    return {
        "items": items,
        "paradigms": [p.model_dump() for p in PARADIGMS],
        "online_compute_count": sum(1 for n in nodes if n["online"]),
    }


@router.get("/api/public/media/{project_id}/{run_id}/{filename}")
async def public_media(
    project_id: str,
    run_id: str,
    filename: str,
    request: Request,
    download: bool = Query(default=False),
) -> Response:
    db = request.app.state.db
    storage = request.app.state.storage
    cfg = request.app.state.config
    proj = db.get_project(project_id)
    if not proj or not proj["published"]:
        raise HTTPException(status_code=404, detail="Not found")
    # Ensure the requested run belongs to this project and produced an artifact.
    artifacts = db.list_artifacts(project_id)
    if not any(a["run_id"] == run_id for a in artifacts):
        raise HTTPException(status_code=404, detail="Not found")
    path = storage.resolve_file(project_id, run_id, filename, public=True)
    if not path:
        raise HTTPException(status_code=404, detail="Not found")
    media_type = "video/mp4" if filename.endswith(".mp4") else "image/jpeg"
    return build_media_response(
        path,
        artifacts_root=storage.root,
        media_type=media_type,
        filename=filename,
        cache_control="public, max-age=31536000, immutable",
        download=download,
        accel_redirect_prefix=cfg.accel_redirect_prefix,
    )
