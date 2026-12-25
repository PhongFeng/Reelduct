"""Web-optimized media delivery, HTTP caching, X-Accel-Redirect, and streaming rendition builder."""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

from fastapi.responses import FileResponse, Response

logger = logging.getLogger("reelduct.media")

# Thresholds above which a web-friendly streaming rendition (web.mp4) is generated
WEB_MAX_LONG_EDGE = 1280
WEB_MAX_PORTRAIT_WIDTH = 720
WEB_BITRATE_THRESHOLD_BPS = 1_250_000  # >1.25 Mbps benefits clearly from a ~900 kbps web stream
WEB_POSTER_MAX_WIDTH = 960
WEB_POSTER_THRESHOLD_BYTES = 65 * 1024  # >65 KB poster -> generate ~25-45 KB poster_web.jpg

_SAFE_FILENAME_RE = re.compile(r"[^a-zA-Z0-9._-]+")
_inflight_runs: set[str] = set()
_transcode_sem: asyncio.Semaphore | None = None


def _get_transcode_sem() -> asyncio.Semaphore:
    global _transcode_sem
    if _transcode_sem is None:
        _transcode_sem = asyncio.Semaphore(1)
    return _transcode_sem


def make_world_readable(path: Path, *, is_dir: bool = False) -> None:
    """Allow Nginx (www-data) to zero-copy sendfile() artifacts while keeping DB files 0600."""
    if os.name == "nt":
        return
    try:
        os.chmod(path, 0o755 if is_dir else 0o644)
    except OSError:
        pass


def sanitize_disposition_filename(filename: str) -> str:
    cleaned = _SAFE_FILENAME_RE.sub("_", filename.strip())
    return cleaned or "media"


def build_media_response(
    path: Path,
    *,
    artifacts_root: Path,
    media_type: str,
    filename: str,
    cache_control: str,
    download: bool = False,
    accel_redirect_prefix: str = "",
) -> Response:
    """Return either an Nginx X-Accel-Redirect zero-copy handoff or a Starlette FileResponse."""
    safe_name = sanitize_disposition_filename(filename)
    disposition = f'attachment; filename="{safe_name}"' if download else f'inline; filename="{safe_name}"'
    headers: dict[str, str] = {
        "Cache-Control": cache_control,
        "Content-Disposition": disposition,
    }
    prefix = (accel_redirect_prefix or "").strip().rstrip("/")
    if prefix:
        try:
            rel = path.resolve().relative_to(artifacts_root.resolve()).as_posix()
            headers["X-Accel-Redirect"] = f"{prefix}/{rel}"
            return Response(content=b"", status_code=200, media_type=media_type, headers=headers)
        except ValueError:
            # Fallback safely if file is outside artifacts_root
            pass

    return FileResponse(path, media_type=media_type, headers=headers)


def _probe_video(path: Path) -> dict[str, Any] | None:
    ffprobe = shutil.which("ffprobe")
    if not ffprobe or not path.is_file():
        return None
    try:
        proc = subprocess.run(
            [
                ffprobe,
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_entries",
                "stream=codec_name,width,height:format=duration,bit_rate",
                "-of",
                "json",
                str(path),
            ],
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        if proc.returncode != 0:
            return None
        parsed = json.loads(proc.stdout or "{}")
        streams = parsed.get("streams") or []
        if not streams:
            return None
        st = streams[0]
        fmt = parsed.get("format") or {}
        width = int(st.get("width") or 0)
        height = int(st.get("height") or 0)
        duration = float(fmt.get("duration") or 0.0)
        file_size = path.stat().st_size
        bitrate = int(fmt.get("bit_rate") or 0)
        if bitrate <= 0 and duration > 0.1:
            bitrate = int(file_size * 8 / duration)
        return {
            "codec": str(st.get("codec_name") or "").lower(),
            "width": width,
            "height": height,
            "duration": duration,
            "bitrate": bitrate,
            "file_size": file_size,
        }
    except Exception:
        return None


def compute_web_target_size(width: int, height: int) -> tuple[int, int]:
    """Compute even target dimensions capped at 720p-equivalent for smooth web streaming."""
    if width <= 0 or height <= 0:
        return 1280, 720
    if width >= height:
        if width > WEB_MAX_LONG_EDGE:
            tw = WEB_MAX_LONG_EDGE
            th = max(2, int(round(height * WEB_MAX_LONG_EDGE / width)) // 2 * 2)
            return tw, th
    else:
        if width > WEB_MAX_PORTRAIT_WIDTH:
            tw = WEB_MAX_PORTRAIT_WIDTH
            th = max(2, int(round(height * WEB_MAX_PORTRAIT_WIDTH / width)) // 2 * 2)
            return tw, th
    return max(2, width // 2 * 2), max(2, height // 2 * 2)


def ensure_web_renditions_sync(run_dir: Path, *, force: bool = False) -> dict[str, Any]:
    """Generate lightweight web.mp4 (~850-950 kbps, 2s GOP, faststart) and poster_web.jpg."""
    result: dict[str, Any] = {
        "run_dir": str(run_dir),
        "web_video": "skipped",
        "web_poster": "skipped",
    }
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return result

    final_mp4 = run_dir / "final.mp4"
    web_mp4 = run_dir / "web.mp4"
    if final_mp4.is_file() and (force or not web_mp4.is_file()):
        info = _probe_video(final_mp4)
        if info and info["width"] > 0 and info["height"] > 0:
            needs_web = (
                max(info["width"], info["height"]) > WEB_MAX_LONG_EDGE
                or info["bitrate"] > WEB_BITRATE_THRESHOLD_BPS
                or info["codec"] != "h264"
            )
            if needs_web:
                tw, th = compute_web_target_size(info["width"], info["height"])
                tmp_web = run_dir / "web.mp4.part"
                try:
                    cmd = [
                        ffmpeg,
                        "-y",
                        "-hide_banner",
                        "-loglevel",
                        "error",
                        "-i",
                        str(final_mp4),
                        "-vf",
                        f"scale={tw}:{th}:flags=lanczos,format=yuv420p",
                        "-c:v",
                        "libx264",
                        "-preset",
                        "veryfast",
                        "-profile:v",
                        "main",
                        "-level",
                        "4.0",
                        "-crf",
                        "25",
                        "-maxrate",
                        "950k",
                        "-bufsize",
                        "1900k",
                        "-g",
                        "48",
                        "-keyint_min",
                        "24",
                        "-sc_threshold",
                        "0",
                        "-c:a",
                        "aac",
                        "-b:a",
                        "96k",
                        "-ar",
                        "44100",
                        "-ac",
                        "2",
                        "-movflags",
                        "+faststart",
                        "-f",
                        "mp4",
                        str(tmp_web),
                    ]
                    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300, check=False)
                    if proc.returncode == 0 and tmp_web.is_file() and tmp_web.stat().st_size > 1024:
                        orig_size = final_mp4.stat().st_size
                        new_size = tmp_web.stat().st_size
                        if new_size < int(orig_size * 0.88):
                            tmp_web.replace(web_mp4)
                            make_world_readable(web_mp4)
                            result["web_video"] = f"created ({orig_size // 1024}KB -> {new_size // 1024}KB, {tw}x{th})"
                        else:
                            tmp_web.unlink(missing_ok=True)
                            result["web_video"] = "original_already_compact"
                    else:
                        logger.warning("web.mp4 transcode failed for %s: %s", final_mp4, (proc.stderr or "")[:300])
                except Exception as exc:
                    logger.warning("web.mp4 transcode error for %s: %s", final_mp4, exc)
                finally:
                    if tmp_web.exists():
                        tmp_web.unlink(missing_ok=True)
            else:
                result["web_video"] = "original_already_web_ready"

    poster_jpg = run_dir / "poster.jpg"
    poster_web = run_dir / "poster_web.jpg"
    if poster_jpg.is_file() and (force or not poster_web.is_file()):
        try:
            orig_sz = poster_jpg.stat().st_size
            if orig_sz > WEB_POSTER_THRESHOLD_BYTES:
                tmp_poster = run_dir / "poster_web.jpg.part"
                try:
                    proc = subprocess.run(
                        [
                            ffmpeg,
                            "-y",
                            "-hide_banner",
                            "-loglevel",
                            "error",
                            "-i",
                            str(poster_jpg),
                            "-vf",
                            f"scale='min({WEB_POSTER_MAX_WIDTH},iw)':-2:flags=lanczos",
                            "-q:v",
                            "6",
                            "-f",
                            "mjpeg",
                            str(tmp_poster),
                        ],
                        capture_output=True,
                        text=True,
                        timeout=30,
                        check=False,
                    )
                    if proc.returncode == 0 and tmp_poster.is_file() and tmp_poster.stat().st_size > 512:
                        new_sz = tmp_poster.stat().st_size
                        if new_sz < int(orig_sz * 0.85):
                            tmp_poster.replace(poster_web)
                            make_world_readable(poster_web)
                            result["web_poster"] = f"created ({orig_sz // 1024}KB -> {new_sz // 1024}KB)"
                        else:
                            tmp_poster.unlink(missing_ok=True)
                            result["web_poster"] = "original_already_compact"
                finally:
                    if tmp_poster.exists():
                        tmp_poster.unlink(missing_ok=True)
        except Exception as exc:
            logger.warning("poster_web.jpg optimize error for %s: %s", poster_jpg, exc)

    return result


def schedule_web_renditions(run_dir: Path) -> None:
    """Queue asynchronous background web rendition generation without blocking API responses."""
    key = str(run_dir.resolve())
    if key in _inflight_runs:
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return

    _inflight_runs.add(key)

    async def _worker() -> None:
        try:
            async with _get_transcode_sem():
                res = await asyncio.to_thread(ensure_web_renditions_sync, run_dir)
                logger.info("Web rendition result for %s: %s", run_dir.name, res)
        finally:
            _inflight_runs.discard(key)

    loop.create_task(_worker())


def optimize_all_artifacts(artifacts_root: Path, *, force: bool = False) -> list[dict[str, Any]]:
    """Backfill web.mp4 and poster_web.jpg across all existing project/run directories."""
    results: list[dict[str, Any]] = []
    root = artifacts_root.resolve()
    if not root.is_dir():
        return results
    make_world_readable(root, is_dir=True)
    for final_mp4 in sorted(root.glob("prj_*/run_*/final.mp4")):
        run_dir = final_mp4.parent
        make_world_readable(run_dir.parent, is_dir=True)
        make_world_readable(run_dir, is_dir=True)
        for child in run_dir.iterdir():
            if child.is_file():
                make_world_readable(child)
        results.append(ensure_web_renditions_sync(run_dir, force=force))
    assets_dir = root / "_assets"
    if assets_dir.is_dir():
        make_world_readable(assets_dir, is_dir=True)
        for thumb in assets_dir.glob("*/thumb.jpg"):
            make_world_readable(thumb.parent, is_dir=True)
            make_world_readable(thumb)
    return results
