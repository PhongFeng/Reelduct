"""Offline & host-hardware automated tests for Paradigm 5: Digital Human & Avatar Driven Generation.

Zero online model quota consumed! Covers:
- Paradigm 5 active registration, options & NodeCapabilities round-trip
- Pure-NumPy Google GNM v4 coordinate conversion (+90deg X), synthetic OpenXR -> PCA -> 15 Mandarin Visemes
  + 8 Expressions projection, AND real Mac mini `gnm_body.npz`/`gnm_head.npz`/`gnm_openxr_head.npz` verification
- Mandarin aligner: `pypinyin` Simplified/Traditional alignment, `b/p/m` bilabial `viseme_PP` closure,
  WAV RMS silence gating, keyword anchor resolution with 0.35s anticipation lead-in, 6 audit frames
- Persistent `AvatarStore` + FastAPI Studio DB persistence for `digital_human` projects & script approval
- Real `stdio` MCP handshake against `reelduct digital-human-mcp` (all 13 tools + Mock Qwen3-TTS alignment)
- Stage 1 `DigitalHumanEngine` with Mock Codex CLI
- Real Blender 5.3.1 headless Metal smoke test on Mac mini: build GNM Body avatar, bake viseme + gesture
  timeline, check framing, save reusable `character.blend`, load in a fresh scene, render EEVEE preview frame
"""
from __future__ import annotations

import asyncio
import json
import math
import os
import shutil
import struct
import sys
import threading
import wave
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient

from reelduct.agent.config import AgentConfig
from reelduct.agent.engines.blender_orchestration.mcp_server import BlenderRpcClient
from reelduct.agent.engines.digital_human.avatar_store import AvatarStore, sanitize_asset_id
from reelduct.agent.engines.digital_human.engine import DigitalHumanEngine
from reelduct.agent.engines.digital_human.gnm_loader import (
    MANDARIN_VISEME_NAMES,
    SEMANTIC_EXPRESSION_NAMES,
    compute_mandarin_viseme_and_expression_deltas,
    evaluate_gnm_body_rest_pose,
    gnm_to_blender_coords,
    gnm_weights_status,
    sample_gnm_body_identity,
)
from reelduct.agent.engines.digital_human.mandarin_aligner import (
    SUPPORTED_CAMERAS,
    SUPPORTED_GESTURES,
    align_mandarin_speech,
    compile_unified_timeline,
    syllable_to_viseme_pair,
)
from reelduct.agent.evolution import EvolutionMemory
from reelduct.core.models import DigitalHumanAvatarInfo, GenerationOptions, NodeCapabilities
from reelduct.core.paradigms import PARADIGMS, get_paradigm
from reelduct.core.protocol import RunDispatchMessage
from reelduct.server.app import create_app
from reelduct.server.auth import hash_password
from reelduct.server.config import ServerConfig


def _write_segmented_wav(
    path: Path,
    segments: list[tuple[float, bool]],
    *,
    sr: int = 24000,
    freq_hz: float = 440.0,
) -> None:
    """Write a mono 16-bit WAV with alternating speech (sine tone) and pure silence spans."""
    path.parent.mkdir(parents=True, exist_ok=True)
    samples: list[int] = []
    phase = 0
    for dur_sec, voiced in segments:
        n = int(round(dur_sec * sr))
        if voiced:
            for _ in range(n):
                samples.append(int(14000 * math.sin(2.0 * math.pi * freq_hz * phase / sr)))
                phase += 1
        else:
            samples.extend([0] * n)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(struct.pack(f"<{len(samples)}h", *samples))


def _start_mock_tts_server(wav_template: Path) -> tuple[HTTPServer, str]:
    class _Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def do_GET(self) -> None:  # noqa: N802
            if self.path == "/health":
                payload = json.dumps({"ok": True, "model": "mock-qwen3-tts", "voices": ["Vivian"]}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
                return
            self.send_response(404)
            self.end_headers()

        def do_POST(self) -> None:  # noqa: N802
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length) if length > 0 else b"{}"
            req = json.loads(raw.decode("utf-8"))
            out_path = Path(str(req.get("output_path") or wav_template))
            out_path.parent.mkdir(parents=True, exist_ok=True)
            if out_path.resolve() != wav_template.resolve():
                shutil.copy2(wav_template, out_path)
            payload = json.dumps({"ok": True, "wav_path": str(out_path), "duration_sec": 2.4}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    srv = HTTPServer(("127.0.0.1", 0), _Handler)
    port = srv.server_address[1]
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    return srv, f"http://127.0.0.1:{port}"


def test_digital_human_paradigm_and_options_roundtrip() -> None:
    spec = get_paradigm("digital_human")
    assert spec is not None
    assert spec.status == "active"
    assert spec.index == 5
    assert all(p.status == "active" for p in PARADIGMS)

    opts = GenerationOptions(
        aspect_ratio="16:9",
        fps=24,
        avatar_type="mpfb_realistic",
        avatar_id="mpfb_linyu",
        avatar_gender="female",
        avatar_outfit="formal_suit",
        dh_scene_template="warm_office",
        dh_backdrop_mode="ai_virtual_studio",
        dh_framing="half_body",
        dh_render_engine="CYCLES",
        dh_quality="standard",
        dh_speech_speed=1.05,
    )
    caps = NodeCapabilities(
        gnm_ready=True,
        gnm_models=["gnm_body.npz", "gnm_head.npz", "gnm_openxr_head.npz"],
        mpfb_ready=True,
        vrm_addon_ready=True,
        virtual_studio_backdrops=["minimal_stage", "tech_studio", "warm_office"],
        digital_human_mcp_ready=True,
        avatars=[
            DigitalHumanAvatarInfo(id="mpfb_linyu", name="林语", gender="female", avatar_type="mpfb_realistic", rig_profile="mpfb2"),
            DigitalHumanAvatarInfo(id="vroid_sakura", name="星野樱", gender="female", avatar_type="vrm_virtual", rig_profile="vrm"),
        ],
    )
    assert caps.gnm_ready is True
    assert caps.mpfb_ready is True
    assert caps.vrm_addon_ready is True
    assert len(caps.avatars) == 2
    assert caps.avatars[0].avatar_type == "mpfb_realistic"
    assert caps.avatars[1].avatar_type == "vrm_virtual"

    dispatch = RunDispatchMessage(
        run_id="run_dh_01",
        project_id="prj_dh_01",
        project_title="数字人测试",
        paradigm="digital_human",
        mode="script",
        prompt="介绍人工智能",
        options=opts,
    )
    decoded = RunDispatchMessage.model_validate_json(dispatch.model_dump_json())
    assert decoded.paradigm == "digital_human"
    assert decoded.options.avatar_type == "mpfb_realistic"
    assert decoded.options.avatar_id == "mpfb_linyu"
    assert decoded.options.dh_scene_template == "warm_office"
    assert decoded.options.dh_render_engine == "CYCLES"


def test_gnm_loader_synthetic_and_real_v4(tmp_path: Path) -> None:
    # 1. Verify right-handed +90deg X coordinate conversion: GNM Y-up (+Z fwd) -> Blender Z-up (-Y fwd)
    pt = np.array([[1.0, 2.0, 3.0]], dtype=np.float32)
    converted = gnm_to_blender_coords(pt)
    assert np.allclose(converted, np.array([[1.0, -3.0, 2.0]], dtype=np.float32))

    # 2. Synthetic OpenXR -> PCA -> Body Viseme/Expression projection test
    n_verts = 8
    n_pca = 4
    oxr_names = ["jaw_drop", "lips_toward", "lip_pressor_l", "lip_pressor_r", "eyes_closed_l", "eyes_closed_r"]
    rng = np.random.default_rng(7)
    head_pca = rng.normal(0.0, 0.02, size=(n_pca, n_verts, 3)).astype(np.float32)
    # Build ground-truth OpenXR shapes as exact linear combinations of PCA basis
    true_w = np.array(
        [
            [0.8, 0.0, 0.1, 0.1, 0.0, 0.0],
            [0.0, 0.7, 0.3, 0.3, 0.0, 0.0],
            [0.0, 0.0, 0.0, 0.0, 0.9, 0.1],
            [0.1, 0.0, 0.0, 0.0, 0.1, 0.9],
        ],
        dtype=np.float32,
    )
    oxr_basis = np.tensordot(true_w.T, head_pca, axes=(1, 0)).astype(np.float32)

    body_data = {
        "template_vertex_positions": np.zeros((n_verts, 3), dtype=np.float32),
        "template_joint_positions": np.zeros((3, 3), dtype=np.float32),
        "vertex_identity_basis": np.zeros((2, n_verts, 3), dtype=np.float32),
        "joint_identity_basis": np.zeros((2, 3, 3), dtype=np.float32),
        "identity_names": np.array(["body_0", "face_0"]),
        "expression_basis": head_pca,
    }
    head_data = {
        "template_vertex_positions": np.zeros((n_verts, 3), dtype=np.float32),
        "expression_basis": head_pca,
        "vertex_group_names": np.array(["skin"]),
        "vertex_groups": np.ones((1, n_verts), dtype=np.float32),
    }
    oxr_data = {
        "expression_names": np.array(oxr_names),
        "expression_basis": oxr_basis,
    }

    ident = sample_gnm_body_identity(body_data, gender="female", seed=12)
    assert ident.shape == (2,)
    v_bl, j_bl = evaluate_gnm_body_rest_pose(body_data, ident)
    assert v_bl.shape == (n_verts, 3) and j_bl.shape == (3, 3)

    deltas = compute_mandarin_viseme_and_expression_deltas(body_data, head_data, oxr_data, cache_dir=tmp_path)
    for key in (*MANDARIN_VISEME_NAMES, *SEMANTIC_EXPRESSION_NAMES):
        assert key in deltas
        assert deltas[key].shape == (n_verts, 3)
    assert np.allclose(deltas["viseme_sil"], 0.0)
    assert float(np.linalg.norm(deltas["viseme_aa"])) > 0.0
    assert (tmp_path / "openxr_to_pca_v4.npy").is_file()

    # 3. If real Google GNM v4 weights exist on this host (Mac mini), verify real anatomical geometry & jaw drop!
    real_gnm_dir = Path(os.environ.get("REELDUCT_GNM_CACHE_DIR") or (Path.home() / "Reelduct" / "cache" / "gnm"))
    status = gnm_weights_status(real_gnm_dir)
    if status["ready"]:
        v4 = real_gnm_dir / "v4_0"
        with np.load(v4 / "gnm_body.npz", allow_pickle=True) as b_npz, np.load(
            v4 / "gnm_head.npz", allow_pickle=True
        ) as h_npz, np.load(v4 / "gnm_openxr_head.npz", allow_pickle=True) as o_npz:
            real_ident = sample_gnm_body_identity(b_npz, gender="female", seed=42)
            verts_bl, joints_bl = evaluate_gnm_body_rest_pose(b_npz, real_ident)
            assert verts_bl.shape == (37105, 3)
            assert joints_bl.shape[0] == 64
            # Feet planted cleanly on Z=0, realistic human height 1.50~1.95m
            assert abs(float(verts_bl[:, 2].min())) < 1e-4
            assert 1.50 <= float(verts_bl[:, 2].max()) <= 1.95

            real_deltas = compute_mandarin_viseme_and_expression_deltas(b_npz, h_npz, o_npz, cache_dir=v4)
            vg_names = [str(x) for x in b_npz["vertex_group_names"]]
            low_lip_mask = np.asarray(b_npz["vertex_groups"][vg_names.index("lower_lip")]) > 0.5
            # Open vowel `viseme_aa` must pull lower lip downward (negative Z in Blender space) by > 1 cm!
            dz_aa = float(real_deltas["viseme_aa"][low_lip_mask, 2].mean())
            assert dz_aa < -0.010, f"Expected viseme_aa lower_lip dz < -0.010m, got {dz_aa:.4f}m"


def test_mandarin_aligner_visemes_silence_and_keyword_anchors(tmp_path: Path) -> None:
    # Bilabial & vowel pinyin mapping
    assert syllable_to_viseme_pair("peng") == ("viseme_PP", "viseme_E")
    assert syllable_to_viseme_pair("ba") == ("viseme_PP", "viseme_aa")
    assert syllable_to_viseme_pair("wu") == ("viseme_ou", "viseme_ou")
    assert syllable_to_viseme_pair("zhong") == ("viseme_CH", "viseme_oh")
    assert len(SUPPORTED_GESTURES) == 20
    assert len(SUPPORTED_CAMERAS) == 5

    # Synthetic audio: 1.5s speech -> 0.7s pure silence -> 1.6s speech
    wav_path = tmp_path / "seg_01.wav"
    _write_segmented_wav(wav_path, [(1.5, True), (0.7, False), (1.6, True)], sr=24000)

    text = "朋友们大家好，欢迎来到人工智能演播室。"
    aln = align_mandarin_speech(wav_path, text, fps=24, start_offset_sec=0.0, use_whisper=False)
    assert aln["duration_sec"] == pytest.approx(3.8, abs=0.05)
    assert len(aln["tokens"]) == 17  # 17 Chinese characters excluding punctuation

    vframes = aln["viseme_frames"]
    # Pure silence window around 1.85s (frame ~44) MUST be strictly gated to `viseme_sil`
    mid_sil_frame = int(round(1.85 * 24))
    assert vframes[mid_sil_frame].get("viseme_sil") == 1.0
    # Bilabial `朋` (first char) must emit `viseme_PP` early in the track
    assert any(f.get("viseme_PP", 0.0) > 0.2 for f in vframes[:12])
    # Open vowel `大` must emit `viseme_aa`
    assert any(f.get("viseme_aa", 0.0) > 0.2 for f in vframes)

    perf = [
        {
            "id": "perf_01",
            "text": text,
            "expression": {"smile": 0.6},
            "gaze": "camera",
            "camera": "medium_shot",
            "actions": [
                {"type": "wave_right_hand", "anchor": "大家好"},
                {"type": "point_right_hand", "anchor": "人工智能", "target": "display_01"},
            ],
        }
    ]
    audio_tracks = [{"scene_id": "perf_01", "start_sec": 0.0, "duration_sec": aln["duration_sec"], "pause_after_sec": 0.35}]
    tl = compile_unified_timeline(perf, audio_tracks, [aln], fps=24, framing="half_body")
    assert len(tl["gestures"]) == 2
    g_ai = tl["gestures"][1]
    assert g_ai["type"] == "point_right_hand"
    assert g_ai["anchor"] == "人工智能"
    # 0.35s anticipation lead-in guarantees gesture starts before keyword peak frame!
    assert g_ai["start_frame"] < g_ai["peak_frame"] < g_ai["end_frame"]
    assert len(tl["audit_frames"]) == 6
    assert len(tl["audit_labels"]) == 6
    assert len(tl["blinks"]) >= 1


def test_avatar_store_and_studio_api_digital_human_flow(tmp_path: Path) -> None:
    assert sanitize_asset_id("../evil/path") == "evil_path"
    store = AvatarStore(tmp_path / "avatars", tmp_path / "scenes")
    av_dir = store.avatar_dir("presenter_001")
    av_dir.mkdir(parents=True, exist_ok=True)
    (av_dir / "character.blend").write_bytes(b"BLENDER-mock")
    store.save_avatar_metadata(
        "presenter_001",
        name="林语",
        gender="female",
        style_summary="现代科技主播",
        default_voice="Vivian",
        outfit="smart_casual",
    )
    assert store.has_avatar("presenter_001") is True
    listed = store.list_avatars()
    assert len(listed) == 1 and listed[0].id == "presenter_001" and listed[0].name == "林语"

    # Cloud FastAPI Studio DB persistence for digital_human
    cfg = ServerConfig(
        host="127.0.0.1",
        port=8790,
        data_dir=tmp_path / "server_data",
        web_dist_dir=tmp_path / "web_dist",
        public_host="reelduct.example.com",
        operator_user="admin",
        operator_pass_hash=hash_password("secret-pass"),
        session_secret="sess_secret_1234567890abcdef",
        session_ttl_sec=3600,
        node_token="tok_dh_test_1234567890abcdef",
    )
    app = create_app(cfg)
    with TestClient(app, base_url="https://reelduct.example.com") as client:
        r_login = client.post("/api/auth/login", json={"username": "admin", "password": "secret-pass"})
        assert r_login.status_code == 200

        # Test custom `.vrm` streaming avatar upload + node download resolution
        r_av_up = client.post(
            "/api/studio/uploads/avatar",
            files={"file": ("custom_vtuber.vrm", b"glTF-mock-vrm-bytes-1234", "application/octet-stream")},
        )
        assert r_av_up.status_code == 200, r_av_up.text
        up_data = r_av_up.json()
        assert up_data["upload_id"].startswith("avt_")
        assert up_data["filename"] == "custom_vtuber.vrm"
        r_node_dl = client.get(
            f"/api/node/uploads/{up_data['upload_id']}",
            headers={"Authorization": "Bearer tok_dh_test_1234567890abcdef"},
        )
        assert r_node_dl.status_code == 200 and r_node_dl.content == b"glTF-mock-vrm-bytes-1234"
        # Reject unsupported extension
        r_bad_up = client.post(
            "/api/studio/uploads/avatar",
            files={"file": ("evil.exe", b"MZ", "application/octet-stream")},
        )
        assert r_bad_up.status_code == 400

        r_create = client.post(
            "/api/studio/projects",
            json={
                "prompt": "数字人播报 AI 产品更新",
                "paradigm": "digital_human",
                "mode": "script",
                "options": {
                    "aspect_ratio": "16:9",
                    "fps": 24,
                    "voice": "Vivian",
                    "avatar_type": "vrm_virtual",
                    "avatar_id": "vroid_sakura",
                    "avatar_gender": "female",
                    "avatar_outfit": "smart_casual",
                    "dh_scene_template": "warm_office",
                    "dh_backdrop_mode": "ai_virtual_studio",
                    "dh_framing": "dynamic_multicam",
                    "dh_render_engine": "EEVEE",
                    "dh_quality": "preview",
                },
            },
        )
        assert r_create.status_code == 200, r_create.text
        proj = r_create.json()["project"]
        assert proj["paradigm"] == "digital_human"
        assert proj["avatar_type"] == "vrm_virtual"
        assert proj["avatar_id"] == "vroid_sakura"
        assert proj["dh_scene_template"] == "warm_office"
        assert proj["dh_backdrop_mode"] == "ai_virtual_studio"
        assert proj["dh_framing"] == "dynamic_multicam"
        assert proj["dh_render_engine"] == "EEVEE"

        # Save edited performance blueprint & approve
        sb = {
            "title": "AI 产品更新口播",
            "paradigm": "digital_human",
            "character": {"id": "presenter_001", "gender": "female", "outfit": "smart_casual"},
            "scene": {"template": "warm_office", "screen_title": "Reelduct 数字人"},
            "performance": [
                {
                    "id": "perf_01",
                    "title": "开场",
                    "text": "大家好，欢迎来到 Reelduct。",
                    "narration": "大家好，欢迎来到 Reelduct。",
                    "expression": {"smile": 0.6},
                    "gaze": "camera",
                    "actions": [{"type": "wave_right_hand", "anchor": "大家好"}],
                    "camera": "medium_shot",
                }
            ],
            "scenes": [
                {
                    "id": "perf_01",
                    "title": "开场",
                    "text": "大家好，欢迎来到 Reelduct。",
                    "narration": "大家好，欢迎来到 Reelduct。",
                    "expression": {"smile": 0.6},
                    "gaze": "camera",
                    "actions": [{"type": "wave_right_hand", "anchor": "大家好"}],
                    "camera": "medium_shot",
                }
            ],
        }
        r_save = client.put(f"/api/studio/projects/{proj['id']}/script", json={"storyboard": sb})
        assert r_save.status_code == 200

        # Cancel queued script run so approve can enqueue Stage 2
        run1_id = r_create.json()["run"]["id"]
        client.post(f"/api/studio/runs/{run1_id}/cancel")

        r_approve = client.post(f"/api/studio/projects/{proj['id']}/approve", json={"storyboard": sb})
        assert r_approve.status_code == 200, r_approve.text
        run2 = r_approve.json()["run"]
        assert run2["mode"] == "render"
        assert run2["options"]["avatar_id"] == "vroid_sakura"
        assert run2["options"]["avatar_type"] == "vrm_virtual"
        assert run2["options"]["dh_scene_template"] == "warm_office"


@pytest.mark.asyncio
async def test_digital_human_mcp_stdio_handshake_and_tools(tmp_path: Path) -> None:
    """Real stdio MCP handshake against `reelduct digital-human-mcp` verifying all 13 tools + Mock TTS alignment."""
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    ws = tmp_path / "ws"
    (ws / "audio").mkdir(parents=True)
    wav_fixture = tmp_path / "mock_speech.wav"
    _write_segmented_wav(wav_fixture, [(1.1, True), (0.3, False), (1.0, True)], sr=24000)
    srv, tts_url = _start_mock_tts_server(wav_fixture)

    (ws / "project.config.json").write_text(
        json.dumps({"fps": 24, "voice": "Vivian", "language": "Chinese", "dh_framing": "half_body"}),
        encoding="utf-8",
    )
    (ws / "storyboard.json").write_text(
        json.dumps(
            {
                "title": "MCP 数字人测试",
                "paradigm": "digital_human",
                "performance": [
                    {
                        "id": "perf_01",
                        "title": "开场",
                        "text": "大家好，欢迎体验人工智能数字人。",
                        "narration": "大家好，欢迎体验人工智能数字人。",
                        "expression": {"smile": 0.55},
                        "gaze": "camera",
                        "camera": "medium_shot",
                        "actions": [{"type": "wave_right_hand", "anchor": "大家好"}],
                    }
                ],
                "scenes": [
                    {
                        "id": "perf_01",
                        "title": "开场",
                        "text": "大家好，欢迎体验人工智能数字人。",
                        "narration": "大家好，欢迎体验人工智能数字人。",
                    }
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    env = dict(os.environ)
    env["REELDUCT_TTS_URL"] = tts_url
    env["REELDUCT_AVATARS_DIR"] = str(tmp_path / "avatars")
    env["REELDUCT_SCENES_DIR"] = str(tmp_path / "scenes")
    env["REELDUCT_DISABLE_WHISPER"] = "1"

    try:
        params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "reelduct.cli", "digital-human-mcp", "--workspace", str(ws)],
            env=env,
        )
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools_res = await session.list_tools()
                names = {t.name for t in tools_res.tools}
                expected_tools = {
                    "dh_get_workspace_state",
                    "dh_list_avatars",
                    "dh_create_mpfb_avatar",
                    "dh_import_avatar_asset",
                    "dh_setup_virtual_studio",
                    "dh_gnm_create_base_avatar",
                    "dh_save_reusable_avatar",
                    "dh_load_avatar",
                    "dh_exec_python",
                    "dh_update_studio_screen",
                    "dh_synthesize_and_align_performance",
                    "dh_bake_performance_timeline",
                    "dh_check_framing_and_occlusion",
                    "dh_render_preview",
                    "dh_render_lipsync_contact_sheet",
                    "dh_render_and_compose",
                }
                assert expected_tools.issubset(names), f"Missing MCP tools: {expected_tools - names}"

                st_res = await session.call_tool("dh_get_workspace_state", {})
                st = json.loads(st_res.content[0].text)  # type: ignore[union-attr]
                assert st["storyboard"]["title"] == "MCP 数字人测试"

                syn_res = await session.call_tool("dh_synthesize_and_align_performance", {})
                syn = json.loads(syn_res.content[0].text)  # type: ignore[union-attr]
                assert syn["total_frames"] >= 48
                assert len(syn["audit_frames"]) == 6
                assert (ws / "timeline.json").is_file()
                assert (ws / "audio_manifest.json").is_file()
    finally:
        srv.shutdown()
        srv.server_close()


@pytest.mark.asyncio
async def test_digital_human_engine_stage1_mock_codex(tmp_path: Path) -> None:
    fake_codex_py = tmp_path / "fake_codex_dh.py"
    fake_codex_py.write_text(
        """
import json, sys
from pathlib import Path

_ = sys.stdin.read()
sb = {
    "title": "测试数字人蓝图",
    "paradigm": "digital_human",
    "character": {"id": "presenter_001", "name": "林语", "gender": "female", "outfit": "smart_casual"},
    "scene": {"template": "tech_studio", "screen_title": "AI 制片系统"},
    "performance": [
        {
            "id": "perf_01",
            "title": "开场",
            "text": "大家好，欢迎来到今天的科技演播室。",
            "expression": {"smile": 0.6},
            "gaze": "camera",
            "actions": [{"type": "wave_right_hand", "anchor": "大家好"}],
            "camera": "medium_shot",
        }
    ],
}
(Path.cwd() / "storyboard.json").write_text(json.dumps(sb, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps({"type": "thread.started", "thread_id": "thr_dh_mock"}), flush=True)
print(json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": "已生成数字人表演蓝图"}}), flush=True)
""",
        encoding="utf-8",
    )
    fake_codex_sh = tmp_path / "fake_codex_dh.sh"
    fake_codex_sh.write_text(f"#!/bin/sh\nexec '{sys.executable}' '{fake_codex_py}' \"$@\"\n", encoding="utf-8")
    fake_codex_sh.chmod(0o755)

    cfg = AgentConfig.from_env({"agent_home": str(tmp_path / "agent_home"), "codex_bin": str(fake_codex_sh)})
    engine = DigitalHumanEngine(cfg, EvolutionMemory(cfg.memory_file))

    async def emit(stage: str, kind: str, title: str, detail: str, progress: float | None, meta: dict | None) -> None:
        return None

    d1 = RunDispatchMessage(
        run_id="run_dh_s1",
        project_id="prj_dh_s1",
        project_title="数字人测试",
        paradigm="digital_human",
        mode="script",
        prompt="播报一段科技新闻",
        options=GenerationOptions(avatar_id="presenter_001", dh_scene_template="tech_studio"),
    )
    res = await engine.execute(d1, emit, asyncio.Event())
    assert res.mode == "script"
    assert res.storyboard is not None
    assert len(res.storyboard["performance"]) == 1
    assert res.storyboard["scenes"][0]["narration"] == "大家好，欢迎来到今天的科技演播室。"


@pytest.mark.asyncio
async def test_blender53_real_gnm_avatar_build_bake_save_reuse_smoke(tmp_path: Path) -> None:
    """Real Blender 5.3.1 headless Metal smoke test on Mac mini (auto-skipped if Blender/GNM not present)."""
    agent_home = Path(os.environ.get("REELDUCT_AGENT_HOME") or (Path.home() / "Reelduct"))
    gnm_dir = Path(os.environ.get("REELDUCT_GNM_CACHE_DIR") or (agent_home / "cache" / "gnm"))
    cfg = AgentConfig.from_env({"agent_home": str(agent_home)})
    blender_bin = cfg.blender_bin
    if not (Path(blender_bin).is_file() or shutil.which(blender_bin)):
        pytest.skip("Blender 5.3 not installed on this host")
    if not gnm_weights_status(gnm_dir)["ready"]:
        pytest.skip("Google GNM v4 weights not cached on this host")

    engine = DigitalHumanEngine(cfg, EvolutionMemory(tmp_path / "evo.json"))
    ws = tmp_path / "dh_smoke_ws"
    for sub in ("snapshots", "previews", "frames", "blender_scripts", "out"):
        (ws / sub).mkdir(parents=True, exist_ok=True)
    sock = Path("/tmp") / f"rd_dh_smoke_{os.getpid()}.sock"
    proc = await engine._start_blender_worker(workspace=ws, socket_path=sock, env=cfg.build_env())
    try:
        rpc = BlenderRpcClient(sock)
        # 1. Build real GNM Body v4 avatar with 64 bones + 24 Shape Keys + 8 realistic materials
        built = await rpc.call(
            "dh_build_gnm_avatar",
            {
                "gnm_cache_dir": str(gnm_dir),
                "avatar_id": "smoke_presenter",
                "gender": "female",
                "seed": 42,
                "identity_npz_path": str(tmp_path / "avatars" / "smoke_presenter" / "identity.npz"),
            },
            timeout=120.0,
        )
        assert built["vertices"] == 37105
        assert built["joints"] == 64
        assert len(built["shape_keys"]) >= 23  # 14 non-silent visemes + 9 expressions/blinks (+ Basis)

        # 2. Save reusable character.blend
        av_blend = tmp_path / "avatars" / "smoke_presenter" / "character.blend"
        saved = await rpc.call(
            "dh_save_avatar",
            {
                "avatar_collection_name": built["collection"],
                "dest_blend_path": str(av_blend),
            },
            timeout=60.0,
        )
        assert av_blend.is_file() and saved["size_bytes"] > 100_000

        # 3. Create minimal timeline & bake visemes + wave gesture + camera
        tl_path = ws / "timeline.json"
        tl_data = {
            "fps": 24,
            "total_frames": 48,
            "framing": "half_body",
            "segments": [
                {
                    "id": "perf_01",
                    "start_frame": 1,
                    "end_frame": 48,
                    "expression": {"smile": 0.55},
                    "gaze": "camera",
                    "camera": "medium_shot",
                }
            ],
            "gestures": [
                {"type": "wave_right_hand", "start_frame": 4, "peak_frame": 16, "end_frame": 34}
            ],
            "cameras": [{"style": "medium_shot", "start_frame": 1, "end_frame": 48}],
            "blinks": [30],
            "visemes_by_frame": {
                "8": {"viseme_PP": 0.9},
                "16": {"viseme_aa": 0.85},
                "24": {"viseme_ou": 0.8},
            },
        }
        tl_path.write_text(json.dumps(tl_data), encoding="utf-8")

        baked = await rpc.call(
            "dh_bake_timeline",
            {
                "armature_name": built["armature_name"],
                "body_mesh_name": built["body_mesh_name"],
                "timeline_json_path": str(tl_path),
            },
            timeout=60.0,
        )
        assert baked["frame_end"] == 48
        assert baked["gestures_baked"] == 1

        # 4. Check framing & render an EEVEE preview frame (verify non-black)
        framing = await rpc.call(
            "dh_check_framing",
            {"armature_name": built["armature_name"], "frame": 16},
            timeout=30.0,
        )
        assert framing["ok"] is True, f"Framing issues: {framing.get('issues')}"

        await rpc.call(
            "exec_python",
            {
                "code": (
                    "import bpy\n"
                    "rk.setup_scene(width=512, height=288, fps=24, engine='EEVEE', samples=8)\n"
                    "rk.setup_studio_lighting(target=(0.0, 0.0, 1.45), preset='daylight')\n"
                ),
                "label": "smoke_light",
            },
            timeout=30.0,
        )
        prev = await rpc.call(
            "render_preview",
            {"frame": 16, "width": 512, "height": 288, "samples": 8, "tag": "gnm_smoke"},
            timeout=90.0,
        )
        from PIL import Image

        with Image.open(prev["path"]) as im:
            arr = np.asarray(im.convert("RGB"), dtype=np.float32)
            assert float(arr.mean()) > 8.0, "Rendered GNM EEVEE frame appears completely black"

        # 5. Reset scene and verify cross-scene reusable avatar load!
        await rpc.call("exec_python", {"code": "rk.clear_scene()", "label": "reset_for_reuse"}, timeout=30.0)
        reused = await rpc.call("dh_load_avatar", {"blend_path": str(av_blend)}, timeout=60.0)
        assert reused["armature_name"] == built["armature_name"]
        assert reused["body_mesh_name"] == built["body_mesh_name"]

        # 6. Digital Human v2.0 dual-track smoke test (MPFB2 realistic + VRoid .vrm + 2.5D Virtual Production Studio)
        ext_root = cfg.blender_user_dir / "extensions" / "user_default"
        if (ext_root / "mpfb").is_dir():
            await rpc.call("exec_python", {"code": "rk.clear_scene()", "label": "clear_for_mpfb"}, timeout=30.0)
            mpfb = await rpc.call(
                "dh_create_mpfb_avatar",
                {"avatar_id": "smoke_mpfb", "gender": "female", "outfit": "formal_suit", "ethnicity": "asian"},
                timeout=120.0,
            )
            assert mpfb["rig_profile"] == "mpfb2"
            assert mpfb["bones"] >= 150
            bg_p = cfg.scenes_dir / "warm_office" / "backdrop.png"
            st = await rpc.call(
                "dh_setup_virtual_studio",
                {
                    "template": "warm_office",
                    "backdrop_image_path": str(bg_p) if bg_p.is_file() else "",
                    "hdri_dir": str(cfg.hdri_cache_dir),
                    "avatar_head_z": mpfb["landmarks"]["head"][2] + 0.05,
                    "render_engine": "CYCLES",
                    "width": 512,
                    "height": 288,
                    "fps": 24,
                    "samples": 8,
                    "stylized_vrm": False,
                },
                timeout=60.0,
            )
            assert st["camera"] == "DH_Cam_Main"
            baked_m = await rpc.call(
                "dh_bake_timeline",
                {
                    "armature_name": mpfb["armature_name"],
                    "body_mesh_name": mpfb["body_mesh_name"],
                    "timeline_json_path": str(tl_path),
                },
                timeout=60.0,
            )
            assert baked_m["rig_profile"] == "mpfb2"
            assert baked_m["viseme_keys_baked"] >= 10

        vrm_sample = cfg.vrm_cache_dir / "AvatarSample_A.vrm"
        if (ext_root / "vrm").is_dir() and vrm_sample.is_file():
            await rpc.call("exec_python", {"code": "rk.clear_scene()", "label": "clear_for_vrm"}, timeout=30.0)
            vrm = await rpc.call(
                "dh_import_avatar",
                {"asset_path": str(vrm_sample), "avatar_id": "smoke_vrm", "avatar_type": "vrm_virtual"},
                timeout=90.0,
            )
            assert vrm["rig_profile"] == "vrm"
            assert vrm["bones_mapped"] >= 40
            baked_v = await rpc.call(
                "dh_bake_timeline",
                {
                    "armature_name": vrm["armature_name"],
                    "body_mesh_name": vrm["body_mesh_name"],
                    "timeline_json_path": str(tl_path),
                },
                timeout=60.0,
            )
            assert baked_v["rig_profile"] == "vrm"
            assert baked_v["viseme_keys_baked"] == 5
    finally:
        await engine._stop_blender_worker(proc, sock)
