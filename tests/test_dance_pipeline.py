"""Automated tests for Reelduct Virtual Idol 3D Dance MV Pipeline (Plan A + C).

Zero paid online model quota consumed!
- Offline unit & Cloud API tests cover `motion` assets, `.pmx`/`.bvh`/`.vmd` & audio upload allowlists,
  `/api/studio/assets/extract-motion` validation, `projects` dance options persistence, and
  `video_to_bvh.py` analytical 22-bone IK + foot grounding + BPM beat detection.
- Real Blender 5.3.1 headless smoke test runs on Mac mini to verify full-body 22-bone retargeting
  onto `vroid_ren`, secondary hair/skirt physics baking, `cyber_neon_stage` EEVEE rendering,
  3-panel motion triptych rendering, and FFmpeg BGM (-14 LUFS) video composition QC.
"""
from __future__ import annotations

import io
import json
import math
import os
import struct
import subprocess
import wave
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from reelduct.agent.assets.video_to_bvh import (
    MP_LEFT_ANKLE,
    MP_LEFT_EAR,
    MP_LEFT_ELBOW,
    MP_LEFT_FOOT_INDEX,
    MP_LEFT_HEEL,
    MP_LEFT_HIP,
    MP_LEFT_INDEX,
    MP_LEFT_KNEE,
    MP_LEFT_SHOULDER,
    MP_LEFT_WRIST,
    MP_NOSE,
    MP_RIGHT_ANKLE,
    MP_RIGHT_EAR,
    MP_RIGHT_ELBOW,
    MP_RIGHT_FOOT_INDEX,
    MP_RIGHT_HEEL,
    MP_RIGHT_HIP,
    MP_RIGHT_INDEX,
    MP_RIGHT_KNEE,
    MP_RIGHT_SHOULDER,
    MP_RIGHT_WRIST,
    detect_audio_beats,
    solve_humanoid_bvh_from_world_joints,
    write_bvh,
)
from reelduct.agent.config import AgentConfig
from reelduct.agent.engines.blender_orchestration.mcp_server import BlenderRpcClient
from reelduct.agent.engines.blender_orchestration.video_composer import compose_blender_video
from reelduct.agent.engines.digital_human.engine import DigitalHumanEngine
from reelduct.agent.evolution import EvolutionMemory
from reelduct.server.app import create_app
from reelduct.server.auth import hash_password
from reelduct.server.config import ServerConfig


def _write_beat_wav(dest: Path, duration_sec: float = 4.0, bpm: float = 120.0, sr: int = 22050) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    n = int(duration_sec * sr)
    t = np.arange(n, dtype=np.float64) / sr
    beat_period = 60.0 / bpm
    phase = np.mod(t, beat_period)
    kick = np.sin(2.0 * math.pi * (55.0 + 70.0 * np.exp(-phase * 28.0)) * phase) * np.exp(-phase * 14.0)
    synth = 0.25 * np.sin(2.0 * math.pi * 220.0 * t) * (0.5 + 0.5 * np.sin(2.0 * math.pi * 2.0 * t))
    sig = np.clip((kick * 0.65 + synth) * 28000.0, -32767, 32767).astype(np.int16)
    with wave.open(str(dest), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(sig.tobytes())
    return dest


def _build_synthetic_dance_world_pts(n_frames: int = 48, fps: int = 24) -> np.ndarray:
    """Create a realistic Y-up 33-landmark dancing human trajectory with hip sway, knee bounce, & arm waves."""
    pts = np.zeros((n_frames, 33, 3), dtype=np.float64)
    for f in range(n_frames):
        t = f / float(fps)
        w = 2.0 * math.pi * 2.0 * t  # 120 BPM
        hip_x = 0.08 * math.sin(w * 0.5)
        bounce = -0.07 * abs(math.sin(w))
        hip_y = 0.94 + bounce

        pts[f, MP_LEFT_HIP] = [hip_x + 0.10, hip_y, 0.0]
        pts[f, MP_RIGHT_HIP] = [hip_x - 0.10, hip_y, 0.0]
        pts[f, MP_LEFT_SHOULDER] = [hip_x * 0.7 + 0.17, hip_y + 0.44, 0.02 * math.sin(w)]
        pts[f, MP_RIGHT_SHOULDER] = [hip_x * 0.7 - 0.17, hip_y + 0.44, -0.02 * math.sin(w)]
        pts[f, MP_LEFT_EAR] = [hip_x * 0.6 + 0.08, hip_y + 0.64, 0.0]
        pts[f, MP_RIGHT_EAR] = [hip_x * 0.6 - 0.08, hip_y + 0.64, 0.0]
        pts[f, MP_NOSE] = [hip_x * 0.6, hip_y + 0.63, 0.12]

        # Expressive wave arms
        l_arm_ang = 0.55 + 0.45 * math.sin(w)
        r_arm_ang = 0.55 - 0.45 * math.sin(w)
        pts[f, MP_LEFT_ELBOW] = pts[f, MP_LEFT_SHOULDER] + np.array([0.24 * math.cos(l_arm_ang), 0.24 * math.sin(l_arm_ang), 0.08])
        pts[f, MP_LEFT_WRIST] = pts[f, MP_LEFT_ELBOW] + np.array([0.16, 0.18 * math.cos(w), 0.14])
        pts[f, MP_LEFT_INDEX] = pts[f, MP_LEFT_WRIST] + np.array([0.07, 0.05, 0.03])

        pts[f, MP_RIGHT_ELBOW] = pts[f, MP_RIGHT_SHOULDER] + np.array([-0.24 * math.cos(r_arm_ang), 0.24 * math.sin(r_arm_ang), 0.08])
        pts[f, MP_RIGHT_WRIST] = pts[f, MP_RIGHT_ELBOW] + np.array([-0.16, -0.18 * math.cos(w), 0.14])
        pts[f, MP_RIGHT_INDEX] = pts[f, MP_RIGHT_WRIST] + np.array([-0.07, 0.05, 0.03])

        # Stepping knees & ankles
        l_lift = max(0.0, 0.14 * math.sin(w))
        r_lift = max(0.0, -0.14 * math.sin(w))
        pts[f, MP_LEFT_KNEE] = [hip_x + 0.12, 0.50 + l_lift * 0.7, 0.12 + l_lift * 0.6]
        pts[f, MP_LEFT_ANKLE] = [hip_x + 0.11, 0.08 + l_lift, 0.02]
        pts[f, MP_LEFT_HEEL] = [hip_x + 0.11, 0.02 + l_lift, -0.04]
        pts[f, MP_LEFT_FOOT_INDEX] = [hip_x + 0.11, 0.01 + l_lift, 0.14]

        pts[f, MP_RIGHT_KNEE] = [hip_x - 0.12, 0.50 + r_lift * 0.7, 0.12 + r_lift * 0.6]
        pts[f, MP_RIGHT_ANKLE] = [hip_x - 0.11, 0.08 + r_lift, 0.02]
        pts[f, MP_RIGHT_HEEL] = [hip_x - 0.11, 0.02 + r_lift, -0.04]
        pts[f, MP_RIGHT_FOOT_INDEX] = [hip_x - 0.11, 0.01 + r_lift, 0.14]
    return pts


def test_motion_asset_api_pmx_allowlist_and_extract_motion_validation(tmp_path: Path) -> None:
    cfg = ServerConfig.from_env(
        {
            "host": "127.0.0.1",
            "port": 8798,
            "data_dir": str(tmp_path / "data"),
            "web_dist_dir": str(tmp_path / "web_dist"),
            "public_host": "",
            "operator_user": "admin",
            "operator_pass_hash": hash_password("dance-pass-123"),
            "session_secret": "test-dance-secret-0123456789abcdef",
            "node_token": "test-dance-node-token",
        }
    )
    client = TestClient(create_app(cfg))
    assert client.post("/api/studio/assets/extract-motion", json={"name": "test"}).status_code == 401
    assert client.post("/api/studio/uploads/audio").status_code == 401

    login = client.post("/api/auth/login", json={"username": "admin", "password": "dance-pass-123"})
    assert login.status_code == 200

    # Audio BGM upload succeeds for .wav and rejects .exe
    wav_p = _write_beat_wav(tmp_path / "beat.wav", duration_sec=2.0)
    up_bgm = client.post(
        "/api/studio/uploads/audio",
        files={"file": ("pop_120bpm.wav", wav_p.read_bytes(), "audio/wav")},
    )
    assert up_bgm.status_code == 200
    bgm_id = up_bgm.json()["upload_id"]
    assert bgm_id.startswith("bgm_")

    bad_bgm = client.post(
        "/api/studio/uploads/audio",
        files={"file": ("bad.exe", b"MZ", "application/octet-stream")},
    )
    assert bad_bgm.status_code == 400

    # extract-motion rejects missing source_url & source_upload_id
    bad_em = client.post("/api/studio/assets/extract-motion", json={"name": "舞步测试"})
    assert bad_em.status_code == 400

    # Project dance options persist cleanly in SQLite
    proj = client.post(
        "/api/studio/projects",
        json={
            "prompt": "林岚在霓虹赛博镜面舞台热舞",
            "paradigm": "digital_human",
            "mode": "script",
            "options": {
                "aspect_ratio": "9:16",
                "fps": 24,
                "avatar_id": "vroid_ren",
                "dh_mode": "dance",
                "dance_motion_id": "mot_pop_groove",
                "dance_stage_template": "cyber_neon_stage",
                "dance_camera_mode": "beat_auto",
                "dance_enable_physics": True,
                "dance_bgm_upload_id": bgm_id,
                "dance_bgm_filename": "pop_120bpm.wav",
                "dance_max_duration_sec": 12.0,
            },
        },
    )
    assert proj.status_code == 200
    p = proj.json()["project"]
    assert p["dh_mode"] == "dance"
    assert p["dance_motion_id"] == "mot_pop_groove"
    assert p["dance_stage_template"] == "cyber_neon_stage"
    assert p["dance_enable_physics"] is True
    assert p["dance_bgm_upload_id"] == bgm_id


def test_video_to_bvh_analytical_ik_foot_grounding_and_bvh_write(tmp_path: Path) -> None:
    world_pts = _build_synthetic_dance_world_pts(n_frames=48, fps=24)
    vis = np.ones((48, 33), dtype=np.float64)
    # Inject a simulated occluded landmark gap to verify interpolation
    vis[10:13, MP_LEFT_WRIST] = 0.05
    world_pts[10:13, MP_LEFT_WRIST] = np.nan

    frames_data, stats = solve_humanoid_bvh_from_world_joints(world_pts, fps=24, vis=vis, smooth=True)
    assert stats["frames"] == 48
    assert stats["joints"] == 22
    assert len(frames_data) == 48
    assert len(frames_data[0]) == 3 + 22 * 3
    assert all(math.isfinite(v) for row in frames_data for v in row)

    bvh_path = write_bvh(tmp_path / "dance_test.bvh", frames_data, fps=24)
    txt = bvh_path.read_text(encoding="utf-8")
    assert "ROOT Hips" in txt and "JOINT LeftUpLeg" in txt and "Frames: 48" in txt

    beat_wav = _write_beat_wav(tmp_path / "beat_120.wav", duration_sec=4.0, bpm=120.0)
    beat_info = detect_audio_beats(beat_wav, duration_sec=4.0)
    assert beat_info["has_audio"] is True
    assert 90.0 <= beat_info["bpm"] <= 150.0
    assert len(beat_info["beats_sec"]) >= 4


@pytest.mark.asyncio
async def test_blender53_dance_retarget_physics_stage_and_compose_smoke(tmp_path: Path) -> None:
    """Real Blender 5.3.1 end-to-end Dance MV test: BVH retarget + physics + cyber_neon_stage + EEVEE + BGM QC."""
    cfg = AgentConfig.from_env({"agent_home": str(Path.home() / "Reelduct")})
    if not Path(cfg.blender_bin).is_file():
        pytest.skip("Blender 5.3 not installed on this test host")
    ren_blend = cfg.avatars_dir / "vroid_ren" / "character.blend"
    if not ren_blend.is_file():
        pytest.skip("vroid_ren avatar not present on test host")

    # 1. Generate synthetic 2-second 48-frame dance BVH & beat BGM WAV
    world_pts = _build_synthetic_dance_world_pts(n_frames=48, fps=24)
    frames_data, _ = solve_humanoid_bvh_from_world_joints(world_pts, fps=24, smooth=True)
    bvh_path = write_bvh(tmp_path / "test_dance.bvh", frames_data, fps=24)
    bgm_wav = _write_beat_wav(tmp_path / "bgm.wav", duration_sec=3.0, bpm=120.0)

    # 2. Verify 3-panel motion triptych op works cleanly via asset_blender_ops.py
    ops_script = Path(__file__).resolve().parents[1] / "src" / "reelduct" / "agent" / "assets" / "asset_blender_ops.py"
    env = cfg.build_env()
    triptych_dir = tmp_path / "triptych"
    p_json = tmp_path / "mot_thumb_p.json"
    r_json = tmp_path / "mot_thumb_r.json"
    p_json.write_text(
        json.dumps({"motion_path": str(bvh_path), "avatar_blend": str(ren_blend), "out_dir": str(triptych_dir)}),
        encoding="utf-8",
    )
    proc_t = subprocess.run(
        [
            cfg.blender_bin,
            "-b",
            "--gpu-backend",
            "metal",
            "-noaudio",
            "--python",
            str(ops_script),
            "--",
            "--op",
            "render_motion_thumb",
            "--params-json",
            str(p_json),
            "--result-json",
            str(r_json),
        ],
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert proc_t.returncode == 0, proc_t.stderr[-800:]
    t_res = json.loads(r_json.read_text(encoding="utf-8"))
    assert t_res["ok"] is True
    assert len(t_res["result"]["tiles"]) == 3
    for tile in t_res["result"]["tiles"]:
        assert Path(tile["path"]).is_file() and Path(tile["path"]).stat().st_size > 2000

    # 3. Full Dance MV retarget + physics + cyber_neon_stage + EEVEE render + BGM FFmpeg compose!
    ws = tmp_path / "dance_ws"
    ws.mkdir()
    sock = Path("/tmp") / f"rd_dance_test_{os.getpid()}.sock"
    engine = DigitalHumanEngine(cfg, EvolutionMemory(tmp_path / "evo.json"))
    proc = await engine._start_blender_worker(workspace=ws, socket_path=sock, env=env)
    try:
        rpc = BlenderRpcClient(sock)
        await rpc.call("dh_load_avatar", {"blend_path": str(ren_blend)})
        ret = await rpc.call(
            "dh_apply_dance_motion",
            {
                "motion_path": str(bvh_path),
                "fps": 24,
                "max_duration_sec": 2.0,
                "enable_physics": True,
                "beats_sec": [0.5, 1.0, 1.5],
            },
            timeout=120.0,
        )
        assert ret["bones_retargeted"] >= 18
        assert ret["lower_leg_motion_rad"] > 0.2
        assert ret["min_foot_floor_delta_m"] >= -0.02
        assert ret["physics_bones_baked"] > 0
        assert ret.get("max_wrist_deg", 0.0) <= 46.0
        assert ret.get("finger_bones_baked", 0) >= 20

        st = await rpc.call(
            "dh_setup_dance_stage",
            {
                "stage_template": "cyber_neon_stage",
                "camera_mode": "beat_auto",
                "hdri_dir": str(cfg.hdri_cache_dir),
                "render_engine": "EEVEE",
                "width": 480,
                "height": 270,
                "fps": 24,
                "samples": 8,
                "aspect_ratio": "16:9",
                "beats_sec": [0.5, 1.0, 1.5],
            },
            timeout=60.0,
        )
        assert st["marker_count"] >= 1

        # Render 36 frames (1.5s) fast at 480x270 EEVEE and compose with BGM WAV -> verify QC passes!
        await rpc.call(
            "render_animation",
            {"frame_start": 1, "frame_end": 36, "width": 480, "height": 270, "samples": 8, "clean_frames": True},
            timeout=180.0,
        )
        out_mp4 = ws / "out" / "final.mp4"
        out_poster = ws / "out" / "poster.jpg"
        qc = compose_blender_video(
            frames_dir=ws / "frames",
            audio_tracks=[],
            out_video=out_mp4,
            out_poster=out_poster,
            fps=24,
            width=480,
            height=270,
            aspect_ratio="16:9",
            burn_subtitles=False,
            bgm_path=bgm_wav,
            env=env,
        )
        assert qc.passed, f"Dance MV QC failed: {qc.issues}"
        assert qc.has_audio and out_poster.is_file()
        with Image.open(out_poster) as im:
            extrema = im.convert("RGB").getextrema()
            assert any(hi > 40 for _, hi in extrema), "Dance stage render should not be dark/blank"
    finally:
        await engine._stop_blender_worker(proc, sock)


def test_dance_storyboard_normalization_keeps_silent_dance_scenes() -> None:
    from reelduct.agent.engines.digital_human.engine import _normalize_dh_storyboard
    from reelduct.core.models import GenerationOptions
    from reelduct.core.protocol import RunDispatchMessage

    dispatch = RunDispatchMessage(
        run_id="run_test_dance",
        project_id="prj_test_dance",
        project_title="霓虹热舞 MV",
        paradigm="digital_human",
        mode="script",
        prompt="赛博霓虹舞台热舞",
        options=GenerationOptions(
            dh_mode="dance",
            avatar_id="vroid_ren",
            dance_motion_id="mot_bn_idol_flow",
            dance_stage_template="cyber_neon_stage",
            cli_backend="codex",
        ),
    )
    raw_sb = {
        "title": "霓虹热舞 MV",
        "scenes": [
            {"id": "mv_01", "title": "开场全景", "visual_plan": "双色霓虹脉冲开场", "camera": "DCAM_FrontFull"},
            {"id": "mv_02", "title": "副歌特写", "visual_plan": "近景眨眼微笑", "camera": "DCAM_CloseIdol"},
        ],
    }
    norm = _normalize_dh_storyboard(raw_sb, dispatch)
    assert norm["dh_mode"] == "dance"
    assert norm["scene"]["template"] == "cyber_neon_stage"
    assert len(norm["scenes"]) == 2
    assert norm["scenes"][0]["narration"] == "双色霓虹脉冲开场"
    assert len(norm["performance"]) == 2


def test_project_patch_agent_switch_and_clean_cross_agent_approve(tmp_path: Path) -> None:
    cfg = ServerConfig.from_env(
        {
            "host": "127.0.0.1",
            "port": 8799,
            "data_dir": str(tmp_path / "data"),
            "web_dist_dir": str(tmp_path / "web_dist"),
            "public_host": "",
            "operator_user": "admin",
            "operator_pass_hash": hash_password("secret-pass"),
            "session_secret": "test-secret-key-0123456789abcdef",
            "node_token": "tok-1",
        }
    )
    app = create_app(cfg)
    with TestClient(app) as client:
        r = client.post("/api/auth/login", json={"username": "admin", "password": "secret-pass"})
        assert r.status_code == 200

        # Create a dance project initially with codex
        c = client.post(
            "/api/studio/projects",
            json={
                "prompt": "测试多 Agent 切换与脚本迭代",
                "paradigm": "digital_human",
                "mode": "script",
                "options": {
                    "cli_backend": "codex",
                    "dh_mode": "dance",
                    "avatar_id": "vroid_ren",
                    "dance_motion_id": "mot_bn_idol_flow",
                },
            },
        )
        assert c.status_code == 200
        pid = c.json()["project"]["id"]
        run_id = c.json()["run"]["id"]
        # Mark initial run failed and simulate existing codex_thread_id
        app.state.db.update_run(run_id, status="failed", stage="failed", error="quota")
        app.state.db.update_project(pid, status="failed", codex_thread_id="thr_old_codex")

        # Switch project agent directly via PATCH to antigravity
        p = client.patch(
            f"/api/studio/projects/{pid}",
            json={"cli_backend": "antigravity", "model": "Gemini 4 Neon"},
        )
        assert p.status_code == 200
        assert p.json()["project"]["cli_backend"] == "antigravity"
        assert p.json()["project"]["model"] == "Gemini 4 Neon"

        # Save edited script and approve render with antigravity -> must NOT carry old codex_thread_id!
        sb = {
            "title": "修改后的舞蹈蓝图",
            "dh_mode": "dance",
            "scenes": [{"id": "mv_01", "title": "开场", "narration": "微笑起舞", "camera": "DCAM_FrontFull"}],
            "performance": [{"id": "mv_01", "title": "开场", "text": "微笑起舞", "narration": "微笑起舞"}],
        }
        s = client.put(f"/api/studio/projects/{pid}/script", json={"storyboard": sb})
        assert s.status_code == 200

        a = client.post(
            f"/api/studio/projects/{pid}/approve",
            json={
                "storyboard": sb,
                "options": {
                    "cli_backend": "antigravity",
                    "model": "",
                    "dh_mode": "dance",
                    "avatar_id": "vroid_ren",
                    "dance_motion_id": "mot_bn_idol_flow",
                },
            },
        )
        assert a.status_code == 200
        new_run = a.json()["run"]
        assert new_run["cli_backend"] == "antigravity"
        assert new_run["codex_thread_id"] is None
        assert new_run["is_followup"] is False
        assert "舞蹈 MV" in new_run["prompt"]
