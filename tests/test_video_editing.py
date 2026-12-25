"""Offline automated tests for Paradigm 4: Video Editing & Enhancement.

Zero online model quota consumed! Covers:
- Paradigm registration & SSRF URL guard
- Streamlined DownloaderRegistry (Mock yt-dlp multi-fragment CLI, Direct HTTP auto-routing, legacy fallback, custom JSON plugin)
- Streaming local video upload (`POST /api/studio/uploads/video`) + node pull (`GET /api/node/uploads/{id}`)
- Downloader Cookie/Header settings masking & project source validation
- Real FFmpeg analyzer, contact sheet, cut/splice, 9:16 blur_bg reframe, color grading, watermark mask,
  audio enhancement & Mock Qwen3-TTS dubbing, ASS subtitles, Before/After comparison, and QC
- Real stdio MCP handshake against `reelduct video-edit-mcp` subprocess (all 12 tools + ImageContent)
- End-to-end Stage 1 & Stage 2 `VideoEditingEngine` with Mock Codex CLI
"""
from __future__ import annotations

import asyncio
import json
import math
import os
import struct
import subprocess
import sys
import threading
import wave
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from reelduct.agent.config import AgentConfig
from reelduct.agent.engines.video_editing import editor_ops
from reelduct.agent.engines.video_editing.analyzer import extract_contact_sheet, probe_video_full
from reelduct.agent.engines.video_editing.downloaders import (
    DownloaderRegistry,
    validate_download_url,
)
from reelduct.agent.engines.video_editing.engine import VideoEditingEngine
from reelduct.agent.evolution import EvolutionMemory
from reelduct.core.models import GenerationOptions
from reelduct.core.paradigms import get_paradigm
from reelduct.core.protocol import RunDispatchMessage
from reelduct.server.app import create_app
from reelduct.server.auth import hash_password
from reelduct.server.config import ServerConfig


def _generate_test_mp4(dest: Path, duration_sec: float = 4.0, width: int = 1280, height: int = 720) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"testsrc2=size={width}x{height}:rate=24:duration={duration_sec}",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency=440:sample_rate=48000:duration={duration_sec}",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            "-shortest",
            str(dest),
        ],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert proc.returncode == 0, f"Failed generating test mp4: {proc.stderr}"
    return dest


def _write_test_wav(path: Path, duration_sec: float = 1.2, freq_hz: float = 520.0, sr: int = 24000) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    n = int(duration_sec * sr)
    samples = [int(14000 * math.sin(2.0 * math.pi * freq_hz * i / sr)) for i in range(n)]
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(struct.pack(f"<{n}h", *samples))


def _make_mock_ytdlp_script(tmp_path: Path, payload_file: Path, args_record: Path | None = None) -> Path:
    py_script = tmp_path / "mock_ytdlp.py"
    py_script.write_text(
        f"""
import json, shutil, sys
from pathlib import Path

args = sys.argv[1:]
if not args or args[0] == "--version":
    print("2026.12.12-mock")
    sys.exit(0)
if {str(args_record) if args_record else None!r}:
    Path({str(args_record) if args_record else ''!r}).write_text(json.dumps(args), encoding="utf-8")
out_tmpl = args[args.index("-o") + 1]
out_path = Path(out_tmpl)
dest_dir = out_path.parent
dest_dir.mkdir(parents=True, exist_ok=True)
fname = "sample_clip.mp4" if "%" in out_path.name else out_path.name
print("[download]  50.0% of 1.00MiB at 10.00MiB/s ETA 00:00", flush=True)
shutil.copy2({str(payload_file)!r}, dest_dir / fname)
print("[download] 100.0% of 1.00MiB in 00:00", flush=True)
sys.exit(0)
""",
        encoding="utf-8",
    )
    wrapper = tmp_path / "yt-dlp"
    wrapper.write_text(f"#!/bin/sh\nexec '{sys.executable}' '{py_script}' \"$@\"\n", encoding="utf-8")
    wrapper.chmod(0o755)
    return wrapper


def test_video_editing_paradigm_and_ssrf_guard() -> None:
    spec = get_paradigm("video_editing")
    assert spec is not None
    assert spec.status == "active"
    assert spec.index == 4

    assert validate_download_url("https://example.com/demo.mp4") == "https://example.com/demo.mp4"
    for bad in (
        "file:///etc/passwd",
        "ftp://example.com/a.mp4",
        "http://127.0.0.1:8080/a.mp4",
        "http://localhost/video.mp4",
        "http://169.254.169.254/latest/meta-data/",
        "http://192.168.1.5/internal.mp4",
    ):
        with pytest.raises(ValueError):
            validate_download_url(bad)


@pytest.mark.asyncio
async def test_streamlined_downloader_registry_and_mock_ytdlp(tmp_path: Path) -> None:
    src_sample = _generate_test_mp4(tmp_path / "fixture.mp4", duration_sec=2.0, width=640, height=360)
    args_rec = tmp_path / "ytdlp_args.json"
    mock_ytdlp = _make_mock_ytdlp_script(tmp_path, src_sample, args_record=args_rec)

    # Also register a declarative custom downloader plugin in downloaders.json
    custom_py = tmp_path / "custom_dl.py"
    custom_py.write_text(
        f"import shutil, sys; shutil.copy2({str(src_sample)!r}, sys.argv[1])\n",
        encoding="utf-8",
    )
    custom_sh = tmp_path / "custom_dl.sh"
    custom_sh.write_text(f"#!/bin/sh\nif [ \"$1\" = \"--version\" ]; then echo custom-1.0; exit 0; fi\nexec '{sys.executable}' '{custom_py}' \"$@\"\n", encoding="utf-8")
    custom_sh.chmod(0o755)

    (tmp_path / "downloaders.json").write_text(
        json.dumps(
            [
                {
                    "id": "custom_fast",
                    "label": "Custom Fast DL",
                    "binary": str(custom_sh),
                    "args": ["{dest_path}"],
                    "supported_hint": "Custom CLI",
                }
            ]
        ),
        encoding="utf-8",
    )

    registry = DownloaderRegistry(yt_dlp_bin=str(mock_ytdlp), agent_home=tmp_path)
    probed = await registry.probe_all(dict(os.environ))
    by_id = {p.id: p for p in probed}
    assert "ghost_downloader" not in by_id
    assert by_id["yt_dlp"].available is True
    assert "2026.12.12-mock" in by_id["yt_dlp"].version
    assert by_id["direct_http"].available is True
    assert by_id["custom_fast"].available is True

    events: list[str] = []

    async def emit(stage: str, kind: str, title: str, detail: str, progress: float | None, meta: dict | None) -> None:
        events.append(title)

    # Auto mode for video webpage URL must choose yt-dlp with multi-fragment flags
    dl_res = await registry.download(
        "https://www.bilibili.com/video/BV1testdemo",
        tmp_path / "dl_ytdlp",
        plugin_id="auto",
        env=dict(os.environ),
        emit=emit,
    )
    assert dl_res.plugin_id == "yt_dlp"
    assert dl_res.local_path.is_file() and dl_res.file_size_bytes == src_sample.stat().st_size
    assert any("yt-dlp" in t for t in events)
    recorded = json.loads(args_rec.read_text(encoding="utf-8"))
    assert "--concurrent-fragments" in recorded

    # Legacy ghost_downloader value degrades gracefully to auto
    dl_legacy = await registry.download(
        "https://www.bilibili.com/video/BV1legacy",
        tmp_path / "dl_legacy",
        plugin_id="ghost_downloader",
        env=dict(os.environ),
    )
    assert dl_legacy.plugin_id == "yt_dlp"

    # Explicit custom plugin works cleanly
    dl_custom = await registry.download(
        "https://example.com/watch/demo2.mp4",
        tmp_path / "dl_custom",
        plugin_id="custom_fast",
        env=dict(os.environ),
    )
    assert dl_custom.plugin_id == "custom_fast"
    assert dl_custom.local_path.is_file()


def test_streaming_video_upload_and_downloader_settings_api(tmp_path: Path) -> None:
    cfg = ServerConfig(
        host="127.0.0.1",
        port=8787,
        data_dir=tmp_path / "server_data",
        web_dist_dir=tmp_path / "empty_web",
        public_host="reelduct.example.com",
        operator_user="admin",
        operator_pass_hash=hash_password("secret123"),
        session_secret="test_session_secret_0123456789abcdef",
        session_ttl_sec=3600,
        node_token="test_node_token_0123456789abcdef",
    )
    app = create_app(cfg)
    sample_mp4 = _generate_test_mp4(tmp_path / "local_clip.mp4", duration_sec=2.0, width=640, height=360)

    with TestClient(app, base_url="https://reelduct.example.com") as client:
        r_login = client.post("/api/auth/login", json={"username": "admin", "password": "secret123"})
        assert r_login.status_code == 200

        # Upload video via streaming endpoint
        with sample_mp4.open("rb") as fh:
            r_up = client.post("/api/studio/uploads/video", files={"file": ("demo_clip.mp4", fh, "video/mp4")})
        assert r_up.status_code == 200
        up_data = r_up.json()
        upload_id = up_data["upload_id"]
        assert upload_id.startswith("upl_")
        assert up_data["size_bytes"] == sample_mp4.stat().st_size

        # Node pulls uploaded video with bearer token; unauthorized is rejected
        r_noauth = client.get(f"/api/node/uploads/{upload_id}")
        assert r_noauth.status_code == 401
        r_pull = client.get(
            f"/api/node/uploads/{upload_id}",
            headers={"Authorization": f"Bearer {cfg.node_token}"},
        )
        assert r_pull.status_code == 200
        assert r_pull.content == sample_mp4.read_bytes()

        # Downloader Cookie settings never leak raw cookie
        r_set = client.put(
            "/api/studio/settings/downloader",
            json={"cookie": "SESSDATA=super_secret_cookie_value_9999", "user_agent": "CustomUA/1.0"},
        )
        assert r_set.status_code == 200
        dcfg = r_set.json()["downloader_config"]
        assert dcfg["cookie_configured"] is True
        assert "super_secret_cookie_value" not in dcfg["masked_cookie"]
        assert dcfg["user_agent"] == "CustomUA/1.0"

        # Creating a video_editing project without URL or upload_id returns 400
        r_bad = client.post(
            "/api/studio/projects",
            json={"prompt": "帮我增强视频", "paradigm": "video_editing", "mode": "script", "options": {}},
        )
        assert r_bad.status_code == 400

        # Creating with valid source_upload_id succeeds and persists fields
        r_ok = client.post(
            "/api/studio/projects",
            json={
                "prompt": "帮我把上传的视频转为 9:16 并暖调调色",
                "paradigm": "video_editing",
                "mode": "script",
                "options": {
                    "source_upload_id": upload_id,
                    "source_filename": "demo_clip.mp4",
                    "aspect_ratio": "9:16",
                    "color_grade_preset": "warm_cinema",
                    "enable_denoise": True,
                },
            },
        )
        assert r_ok.status_code == 200
        prj = r_ok.json()["project"]
        assert prj["paradigm"] == "video_editing"
        assert prj["source_upload_id"] == upload_id
        assert prj["color_grade_preset"] == "warm_cinema"
        assert prj["enable_denoise"] is True


@pytest.mark.asyncio
async def test_ffmpeg_analyzer_and_full_local_editing_pipeline(tmp_path: Path) -> None:
    src = _generate_test_mp4(tmp_path / "source.mp4", duration_sec=4.0, width=1280, height=720)

    # 1. Probe & Contact Sheet
    info = probe_video_full(src)
    assert info["width"] == 1280 and info["height"] == 720
    assert info["has_audio"] is True
    assert 3.8 <= info["duration_sec"] <= 4.2

    sheet = extract_contact_sheet(src, tmp_path / "sheet.jpg", count=6, cols=3)
    assert Path(sheet["path"]).is_file() and sheet["count"] == 6

    # 2. Cut & splice (2 segments + speed ramp)
    step1 = tmp_path / "step1_cut.mp4"
    cut_res = editor_ops.cut_and_splice_video(
        src,
        step1,
        [{"start_sec": 0.2, "end_sec": 1.6, "speed": 1.0}, {"start_sec": 2.0, "end_sec": 3.8, "speed": 1.2}],
        transition_sec=0.2,
    )
    assert step1.is_file() and cut_res["segments_count"] == 2

    # 3. Reframe 16:9 -> 9:16 blur_bg
    step2 = tmp_path / "step2_reframe.mp4"
    ref_res = editor_ops.reframe_video_ratio(step1, step2, aspect_ratio="9:16", mode="blur_bg")
    assert ref_res["width"] == 1080 and ref_res["height"] == 1920

    # 4. Watermark mask (normalized coords, delogo + blur)
    step3 = tmp_path / "step3_mask.mp4"
    wm_res = editor_ops.mask_or_blur_watermark(
        step2,
        step3,
        [
            {"x": 0.80, "y": 0.03, "w": 0.16, "h": 0.06, "mode": "delogo"},
            {"x": 0.04, "y": 0.90, "w": 0.20, "h": 0.06, "mode": "blur"},
        ],
    )
    assert step3.is_file() and wm_res["regions_applied"] == 2

    # 5. Visual enhancement (warm_cinema + denoise + sharpen)
    step4 = tmp_path / "step4_enhance.mp4"
    enh_res = editor_ops.enhance_video_visuals(step3, step4, color_preset="warm_cinema", denoise=True, sharpen=0.35)
    assert step4.is_file() and enh_res["color_preset"] == "warm_cinema"

    # 6. Audio dubbing via Mock local Qwen3-TTS JSON wav_path server
    wav_fixture = tmp_path / "tts_fixture.wav"
    _write_test_wav(wav_fixture, duration_sec=1.2)

    class _MockTts(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            out_p = Path(body["output_path"])
            out_p.parent.mkdir(parents=True, exist_ok=True)
            out_p.write_bytes(wav_fixture.read_bytes())
            payload = json.dumps({"ok": True, "wav_path": str(out_p)}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, format: str, *args: object) -> None:
            return

    srv = HTTPServer(("127.0.0.1", 0), _MockTts)
    port = srv.server_address[1]
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    try:
        step5 = tmp_path / "step5_audio.mp4"
        aud_res = await editor_ops.enhance_or_dub_audio(
            step4,
            step5,
            mode="voiceover_duck",
            voice_lines=[{"start_sec": 0.2, "text": "欢迎观看视频增强实测"}],
            tts_url=f"http://127.0.0.1:{port}",
            work_dir=tmp_path / "work_audio",
        )
        assert step5.is_file() and aud_res["tts_lines"] == 1
    finally:
        srv.shutdown()
        srv.server_close()

    # 7. Burn ASS subtitles
    step6 = tmp_path / "step6_sub.mp4"
    sub_res = editor_ops.burn_subtitles(
        step5,
        step6,
        [{"start_sec": 0.1, "end_sec": 2.0, "text": "Reelduct 本地视频编辑与增强"}],
        style="clean_zh",
    )
    assert step6.is_file() and sub_res["subtitles_burned"] == 1

    # 8. Before/After comparison & finalize QC
    cmp_res = editor_ops.build_before_after_comparison(src, step6, tmp_path / "before_after.jpg")
    assert Path(cmp_res["path"]).is_file()

    out_video = tmp_path / "out" / "final.mp4"
    out_poster = tmp_path / "out" / "poster.jpg"
    qc = editor_ops.finalize_and_qc(step6, out_video, out_poster, expected_aspect_ratio="9:16")
    assert qc.passed, f"QC failed: {qc.issues}"
    assert qc.width == 1080 and qc.height == 1920
    assert qc.video_codec == "h264" and qc.pixel_format == "yuv420p" and qc.has_audio
    assert out_poster.is_file()


@pytest.mark.asyncio
async def test_video_edit_mcp_stdio_handshake_and_tools(tmp_path: Path) -> None:
    """Real stdio MCP handshake against `reelduct video-edit-mcp` subprocess."""
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    src_dir = tmp_path / "source"
    src_dir.mkdir(parents=True)
    _generate_test_mp4(src_dir / "input.mp4", duration_sec=2.0, width=640, height=360)
    (tmp_path / "storyboard.json").write_text(
        json.dumps({"title": "测试增强片", "scenes": [{"id": "seg_01", "start_sec": 0.0, "end_sec": 2.0, "title": "全片"}]}),
        encoding="utf-8",
    )

    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "reelduct.cli", "video-edit-mcp", "--workspace", str(tmp_path)],
        env=dict(os.environ),
    )
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools_res = await session.list_tools()
            names = {t.name for t in tools_res.tools}
            for expected in (
                "get_edit_workspace_state",
                "download_media_from_url",
                "extract_storyboard_sheet",
                "transcribe_source_audio",
                "cut_and_splice_video",
                "reframe_video_ratio",
                "enhance_video_visuals",
                "mask_or_blur_watermark",
                "enhance_or_dub_audio",
                "burn_subtitles",
                "compare_before_after",
                "finalize_and_qc",
            ):
                assert expected in names

            st_res = await session.call_tool("get_edit_workspace_state", {})
            st = json.loads(st_res.content[0].text)  # type: ignore[union-attr]
            assert st["storyboard"]["title"] == "测试增强片"

            sheet_res = await session.call_tool("extract_storyboard_sheet", {"count": 4})
            assert len(sheet_res.content) == 2
            img_block = sheet_res.content[1]
            mime = getattr(img_block, "mimeType", None) or getattr(img_block, "mime_type", None) or ""
            assert mime == "image/jpeg", f"Unexpected MCP content[1]: {img_block!r}"


@pytest.mark.asyncio
async def test_video_editing_engine_stage1_and_stage2_mock_codex(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Full offline two-stage VideoEditingEngine flow using Mock yt-dlp and Mock Codex CLI."""
    monkeypatch.setenv("REELDUCT_DISABLE_WHISPER", "1")
    src_fixture = _generate_test_mp4(tmp_path / "remote_src.mp4", duration_sec=3.0, width=1280, height=720)
    mock_ytdlp = _make_mock_ytdlp_script(tmp_path, src_fixture)
    monkeypatch.setenv("REELDUCT_YTDLP_BIN", str(mock_ytdlp))

    # Mock Codex CLI: writes storyboard.json in Stage 1 and records whether `-i` contact sheet was passed
    seen_args_file = tmp_path / "codex_args.json"
    fake_codex_py = tmp_path / "fake_codex.py"
    fake_codex_py.write_text(
        f"""
import json, sys
from pathlib import Path

args = sys.argv[1:]
Path({str(seen_args_file)!r}).write_text(json.dumps(args), encoding="utf-8")
prompt = sys.stdin.read()
cwd = Path.cwd()
if "Stage 1" in prompt:
    sb = {{
        "title": "测试视频增强方案",
        "paradigm": "video_editing",
        "theme_summary": "暖调电影感 + 精剪前 2.4 秒",
        "enhancement_plan": {{
            "target_aspect_ratio": "16:9",
            "reframe_mode": "keep",
            "color_grade_preset": "warm_cinema",
            "denoise": False,
            "stabilize": False,
            "sharpen": 0.3,
            "audio_mode": "enhance_original",
            "subtitle_style": "clean_zh",
            "watermark_regions": [],
            "transition_sec": 0.0,
            "notes": "暖调增强与响度归一"
        }},
        "scenes": [
            {{"id": "seg_01", "title": "主体片段", "start_sec": 0.0, "end_sec": 2.4, "speed": 1.0, "narration": "Reelduct 视频增强测试", "visual_plan": "暖调电影感"}}
        ]
    }}
    (cwd / "storyboard.json").write_text(json.dumps(sb, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps({{"type": "thread.started", "thread_id": "thr_edit_mock"}}), flush=True)
print(json.dumps({{"type": "item.completed", "item": {{"type": "agent_message", "text": "已完成编排"}}}}), flush=True)
""",
        encoding="utf-8",
    )
    fake_codex_sh = tmp_path / "fake_codex.sh"
    fake_codex_sh.write_text(f"#!/bin/sh\nexec '{sys.executable}' '{fake_codex_py}' \"$@\"\n", encoding="utf-8")
    fake_codex_sh.chmod(0o755)

    cfg = AgentConfig.from_env(
        {
            "agent_home": str(tmp_path / "agent_home"),
            "codex_bin": str(fake_codex_sh),
        }
    )
    engine = VideoEditingEngine(cfg, EvolutionMemory(cfg.memory_file))
    emitted: list[tuple[str, str]] = []

    async def emit(stage: str, kind: str, title: str, detail: str, progress: float | None, meta: dict | None) -> None:
        emitted.append((stage, title))

    opts = GenerationOptions(
        source_url="https://www.bilibili.com/video/BV1demo123",
        downloader_plugin="auto",
        aspect_ratio="16:9",
        color_grade_preset="warm_cinema",
        edit_audio_mode="enhance_original",
        subtitle_style="clean_zh",
    )
    # Stage 1: Download + Analyze + Contact Sheet + Blueprint
    d1 = RunDispatchMessage(
        run_id="run_ve_1",
        project_id="prj_ve_test",
        project_title="增强测试",
        paradigm="video_editing",
        mode="script",
        prompt="帮我剪辑前 2.4 秒并应用暖调电影感与字幕",
        options=opts,
    )
    r1 = await engine.execute(d1, emit, asyncio.Event())
    assert r1.mode == "script"
    assert r1.storyboard is not None
    assert r1.storyboard["source_info"]["width"] == 1280
    assert r1.storyboard["source_info"]["plugin_id"] == "yt_dlp"
    codex_args = json.loads(seen_args_file.read_text(encoding="utf-8"))
    assert "-i" in codex_args  # overview_sheet.jpg passed directly to multimodal Codex CLI!

    # Stage 2: Execute & Deterministic Fallback Finalize + QC
    d2 = RunDispatchMessage(
        run_id="run_ve_2",
        project_id="prj_ve_test",
        project_title="增强测试",
        paradigm="video_editing",
        mode="render",
        prompt="审批方案并执行增强",
        approved_storyboard=r1.storyboard,
        options=opts,
    )
    r2 = await engine.execute(d2, emit, asyncio.Event())
    assert r2.mode == "render"
    assert r2.qc is not None and r2.qc.passed
    assert r2.video_path and r2.video_path.is_file()
    assert r2.poster_path and r2.poster_path.is_file()
    assert r2.source_bundle_path and r2.source_bundle_path.is_file()
    bundle = json.loads(r2.source_bundle_path.read_text(encoding="utf-8"))
    assert "source_analysis.json" in bundle and "storyboard.json" in bundle
