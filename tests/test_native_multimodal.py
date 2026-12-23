"""Offline tests for Native Multimodal Generation (Qoder runner, DashScope Direct API, FFmpeg assembler, credentials security)."""
from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from reelduct.agent.engines.native_multimodal.assembler import assemble_native_video
from reelduct.agent.engines.native_multimodal.dashscope_video import (
    DashScopeVideoClient,
    mask_secret_text,
    resolve_dashscope_model,
    resolve_dashscope_size,
)
from reelduct.agent.engines.native_multimodal.qoder_runner import parse_qoder_json_line, run_qoder_exec
from reelduct.agent.engines.programmatic.qc import inspect_video_qc
from reelduct.server.app import create_app
from reelduct.server.auth import hash_password
from reelduct.server.config import ServerConfig


def test_dashscope_model_and_size_mapping():
    assert resolve_dashscope_model("happywan") == "happywan"
    assert resolve_dashscope_model("happywan_prime") == "happywan-prime"
    assert resolve_dashscope_model("wan") == "wan3.0-video"
    assert resolve_dashscope_model("wan_prime") == "wan3.0-video-prime"
    assert resolve_dashscope_model("wan", "wan2.6-t2v") == "wan2.6-t2v"

    assert resolve_dashscope_size("16:9", "720P") == "1280*720"
    assert resolve_dashscope_size("16:9", "1080P") == "1920*1080"
    assert resolve_dashscope_size("9:16", "720P") == "720*1280"
    assert resolve_dashscope_size("3:4", "1080P") == "1080*1440"
    assert "sk-sp-secret123456" not in mask_secret_text("Bearer sk-sp-secret123456 failed")


@pytest.mark.asyncio
async def test_mock_qoder_runner_streams_videogen_and_session_id(tmp_path: Path):
    assert parse_qoder_json_line("not-json") is None
    mock_script = tmp_path / "mock_qoder.py"
    mock_script.write_text(
        """
import json, sys
argv = sys.argv[1:]
assert "-o" in argv and "stream-json" in argv
events = [
    {"type": "system", "subtype": "init", "qodercli_version": "1.2.3", "model": "Qwen4-Max", "tools": ["Read", "Write", "VideoGen", "VideoGenRetrieve"], "session_id": "qod_sess_888"},
    {"type": "assistant", "session_id": "qod_sess_888", "message": {"role": "assistant", "content": [
        {"type": "thinking", "thinking": "Preparing VideoGen call for shot_01"},
        {"type": "tool_use", "name": "VideoGen", "input": {"name": "shot_01", "mode": "text_to_video", "prompt": "sunrise over ocean", "duration_seconds": 5}},
    ]}},
    {"type": "user", "session_id": "qod_sess_888", "message": {"role": "user", "content": [
        {"type": "tool_result", "content": "{\\"video_id\\": \\"vid_mock_999123\\", \\"status\\": \\"submitted\\"}"}
    ]}},
    {"type": "result", "subtype": "success", "is_error": False, "session_id": "qod_sess_888", "total_credits": 1.25, "result": "已完成镜头提交 video_id=vid_mock_999123"},
]
for e in events:
    print(json.dumps(e, ensure_ascii=False), flush=True)
""".strip(),
        encoding="utf-8",
    )
    if sys.platform == "win32":
        shim = tmp_path / "mock_qoder.cmd"
        shim.write_text(f'@echo off\n"{sys.executable}" "{mock_script}" %*\n', encoding="utf-8")
    else:
        shim = tmp_path / "mock_qoder.sh"
        shim.write_text(f'#!/usr/bin/env bash\nexec "{sys.executable}" "{mock_script}" "$@"\n', encoding="utf-8")
        shim.chmod(0o755)

    captured = []

    async def emit(stage, kind, title, detail, progress, meta):
        captured.append((stage, kind, title, detail))

    res = await run_qoder_exec(
        qoder_bin=str(shim),
        workspace=tmp_path,
        prompt="generate video",
        env={},
        emit=emit,
        cancel_event=asyncio.Event(),
        model="Qwen4-Max",
        timeout_sec=30,
        stage_label="rendering",
    )
    assert res.returncode == 0
    assert res.session_id == "qod_sess_888"
    assert res.total_credits == pytest.approx(1.25)
    assert "vid_mock_999123" in res.video_ids
    assert any(kind == "videogen" for _, kind, _, _ in captured)


def test_qoder_url_extractor_ignores_pricing_and_docs_urls():
    from reelduct.agent.engines.native_multimodal.qoder_runner import _extract_video_hints

    vids: list[str] = []
    urls: list[str] = []
    _extract_video_hints(
        'Error: HTTP 403: {"pricingUrl":"https://qoder.com.cn/pricing?client=qoder"}',
        vids,
        urls,
    )
    assert urls == []
    _extract_video_hints(
        'video_id=vid_abc12345 url=https://dashscope-result-bj.oss-cn-beijing.aliyuncs.com/out/clip.mp4?Expires=1',
        vids,
        urls,
    )
    assert vids == ["vid_abc12345"]
    assert len(urls) == 1 and urls[0].startswith("https://dashscope-result-bj.")


@pytest.mark.asyncio
async def test_mock_dashscope_direct_api_submit_poll_download(tmp_path: Path):
    poll_calls = {"n": 0}
    fake_mp4 = b"\x00\x00\x00\x20ftypisom" + (b"\x11" * 4096)

    def handler(req: httpx.Request) -> httpx.Response:
        if req.method == "POST" and req.url.path.endswith("/services/aigc/video-generation/video-synthesis"):
            assert req.headers.get("X-DashScope-Async") == "enable"
            assert req.headers.get("Authorization") == "Bearer sk-sp-test-secret-0001"
            body = json.loads(req.content.decode("utf-8"))
            assert body["model"] == "happywan"
            assert body["parameters"]["duration"] == 6
            assert body["parameters"]["audio"] is True
            return httpx.Response(200, json={"output": {"task_id": "tsk_happy_42"}})
        if req.method == "GET" and req.url.path.endswith("/tasks/tsk_happy_42"):
            poll_calls["n"] += 1
            if poll_calls["n"] == 1:
                return httpx.Response(200, json={"output": {"task_status": "RUNNING"}})
            return httpx.Response(
                200,
                json={"output": {"task_status": "SUCCEEDED", "video_url": "https://cdn.example.test/out/shot_01.mp4"}},
            )
        if req.method == "GET" and str(req.url) == "https://cdn.example.test/out/shot_01.mp4":
            return httpx.Response(200, content=fake_mp4)
        return httpx.Response(404, text="not found")

    client = DashScopeVideoClient(
        api_key="sk-sp-test-secret-0001",
        base_url="https://token-plan.cn-beijing.maas.aliyuncs.com/api/v1",
        transport=httpx.MockTransport(handler),
        poll_interval_sec=0.01,
        max_poll_sec=5.0,
    )
    events = []

    async def emit(stage, kind, title, detail, progress, meta):
        events.append((stage, kind, title))

    dest = tmp_path / "clips" / "shot_01.mp4"
    res = await client.generate_shot(
        shot_id="shot_01",
        prompt="cinematic morning sunlight over espresso",
        model="happywan",
        aspect_ratio="16:9",
        resolution="720P",
        duration_sec=6,
        audio=True,
        dest_path=dest,
        emit=emit,
    )
    assert res.task_id == "tsk_happy_42"
    assert dest.is_file() and dest.stat().st_size == len(fake_mp4)
    assert poll_calls["n"] == 2
    assert any(kind == "videogen" for _, kind, _ in events)


@pytest.mark.asyncio
async def test_ffmpeg_assembler_concats_two_shots_and_passes_qc(tmp_path: Path):
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("ffmpeg/ffprobe not available in test environment")

    clips_dir = tmp_path / "clips"
    clips_dir.mkdir()
    c1 = clips_dir / "shot_01.mp4"
    c2 = clips_dir / "shot_02.mp4"
    for idx, dst in enumerate((c1, c2), start=1):
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-f",
                "lavfi",
                "-i",
                f"testsrc=duration=1.2:size=640x360:rate=24",
                "-f",
                "lavfi",
                "-i",
                f"sine=frequency={330 * idx}:duration=1.2:sample_rate=48000",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-shortest",
                str(dst),
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    out_mp4 = tmp_path / "out" / "final.mp4"
    poster_jpg = tmp_path / "out" / "poster.jpg"
    report = await assemble_native_video(
        clips=[({"id": "shot_01"}, c1), ({"id": "shot_02"}, c2)],
        output_mp4=out_mp4,
        poster_jpg=poster_jpg,
        aspect_ratio="16:9",
        resolution="720P",
        audio_mode="native_audio",
        voice="Vivian",
        language="Chinese",
        tts_url="http://127.0.0.1:8791",
        work_dir=tmp_path,
        env=os.environ.copy(),
    )
    assert report["target_width"] == 1280 and report["target_height"] == 720
    assert out_mp4.is_file() and poster_jpg.is_file()
    qc = inspect_video_qc(
        out_mp4,
        expected_aspect_ratio="16:9",
        expected_width=1280,
        expected_height=720,
    )
    assert qc.passed is True, qc.issues
    assert qc.duration_sec >= 2.0
    assert qc.has_audio is True


def test_server_native_multimodal_and_direct_api_key_security(tmp_path: Path):
    cfg = ServerConfig(
        host="127.0.0.1",
        port=8787,
        data_dir=tmp_path / "data",
        web_dist_dir=tmp_path / "web_dist",
        public_host="",
        operator_user="admin",
        operator_pass_hash=hash_password("pass123456"),
        session_secret="sec_native_test_0001",
        session_ttl_sec=3600,
        node_token="node_tok_native_0001",
    )
    app = create_app(cfg)
    client = TestClient(app)

    # Login as operator
    r_login = client.post("/api/auth/login", json={"username": "admin", "password": "pass123456"})
    assert r_login.status_code == 200

    # Bootstrap lists native_multimodal active + models + unconfigured direct API
    boot = client.get("/api/studio/bootstrap").json()
    p_native = next(p for p in boot["paradigms"] if p["code"] == "native_multimodal")
    assert p_native["status"] == "active"
    assert len(boot["native_video_models"]) == 4
    assert boot["video_api_config"]["configured"] is False

    # Stage 1 script project creation succeeds without direct API key
    r_create = client.post(
        "/api/studio/projects",
        json={
            "prompt": "拍摄一段晨曦手冲咖啡极简短片",
            "paradigm": "native_multimodal",
            "mode": "script",
            "options": {
                "aspect_ratio": "16:9",
                "cli_backend": "qoder",
                "model": "Qwen4-Max",
                "video_provider": "direct_api",
                "video_model": "happywan",
            },
        },
    )
    assert r_create.status_code == 200
    pid = r_create.json()["project"]["id"]

    # Approving for render in direct_api mode fails fast when API key is missing
    app.state.db.update_run(r_create.json()["run"]["id"], status="succeeded", stage="done")
    r_fail = client.post(
        f"/api/studio/projects/{pid}/approve",
        json={
            "storyboard": {"scenes": [{"id": "shot_01", "title": "开场", "video_prompt": "coffee steam", "duration_sec": 5}]},
            "options": {"aspect_ratio": "16:9", "cli_backend": "qoder", "video_provider": "direct_api", "video_model": "happywan"},
        },
    )
    assert r_fail.status_code == 400
    assert "API Key" in r_fail.json()["detail"]

    # Save direct API key -> only masked key is ever returned
    r_put = client.put(
        "/api/studio/settings/video-api",
        json={
            "preset": "token_plan_cn",
            "base_url": "https://token-plan.cn-beijing.maas.aliyuncs.com/api/v1",
            "api_key": "sk-sp-topsecret99887766",
        },
    )
    assert r_put.status_code == 200
    vcfg = r_put.json()["video_api_config"]
    assert vcfg["configured"] is True
    assert "topsecret" not in vcfg["masked_key"]
    assert vcfg["masked_key"].endswith("7766")

    # Public endpoint leaks nothing about API credentials
    pub = client.get("/api/public/showcase").text
    assert "topsecret" not in pub and "sk-sp-" not in pub

    # Clear API key works cleanly
    r_clr = client.put(
        "/api/studio/settings/video-api",
        json={"preset": "token_plan_cn", "base_url": "", "clear_api_key": True},
    )
    assert r_clr.status_code == 200
    assert r_clr.json()["video_api_config"]["configured"] is False
