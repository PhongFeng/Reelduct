"""Offline automated tests for Paradigm 3: MCP / Agent Orchestration (Blender 5.3 3D pipeline).

Zero online model quota consumed! Uses Mock HTTP transports, local FFmpeg, real stdio MCP
protocol handshake, and (when Blender 5.3 is installed on the host, e.g. Mac mini) real
Blender 5.3.1 headless Metal GPU smoke verification.
"""
from __future__ import annotations

import asyncio
import json
import math
import os
import struct
import wave
from pathlib import Path

import httpx
import pytest
from PIL import Image

from reelduct.agent.config import AgentConfig
from reelduct.agent.engines.blender_orchestration.cli_adapters import (
    McpServerSpec,
    build_codex_mcp_flags,
    load_custom_orchestrator_clis,
    write_mcp_json_config,
)
from reelduct.agent.engines.blender_orchestration.concept_image_client import (
    ConceptImageClient,
    resolve_concept_image_size,
)
from reelduct.agent.engines.blender_orchestration.engine import BlenderOrchestrationEngine
from reelduct.agent.engines.blender_orchestration.mcp_server import BlenderRpcClient
from reelduct.agent.engines.blender_orchestration.polyhaven_client import PolyHavenClient
from reelduct.agent.engines.blender_orchestration.video_composer import (
    compose_blender_video,
    compute_wav_duration_and_envelope,
)
from reelduct.core.paradigms import PARADIGMS, get_paradigm


def _write_test_wav(path: Path, duration_sec: float = 2.0, freq_hz: float = 440.0, sr: int = 24000) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    n = int(duration_sec * sr)
    samples = [int(14000 * math.sin(2.0 * math.pi * freq_hz * i / sr)) for i in range(n)]
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(struct.pack(f"<{n}h", *samples))


def test_agent_orchestration_paradigm_active() -> None:
    spec = get_paradigm("agent_orchestration")
    assert spec is not None
    assert spec.status == "active"
    assert spec.index == 3
    active_codes = [p.code for p in PARADIGMS if p.status == "active"]
    assert active_codes == [
        "programmatic_code",
        "native_multimodal",
        "agent_orchestration",
        "video_editing",
        "digital_human",
    ]


def test_cli_adapters_mcp_config_generation(tmp_path: Path) -> None:
    spec = McpServerSpec(
        name="reelduct_blender",
        command="/usr/bin/python3",
        args=["-m", "reelduct.cli", "blender-mcp", "--workspace", str(tmp_path)],
    )
    codex_flags = build_codex_mcp_flags(spec)
    joined = " ".join(codex_flags)
    assert "mcp_optional_startup_grace_ms=0" in joined
    assert "mcp_servers.reelduct_blender.required=true" in joined
    assert "mcp_lazy_stdio_startup" in joined

    json_cfg = write_mcp_json_config(tmp_path / "mcp.json", spec)
    parsed = json.loads(json_cfg.read_text(encoding="utf-8"))
    assert parsed["mcpServers"]["reelduct_blender"]["command"] == "/usr/bin/python3"

    # Antigravity workspace-isolated native plugin MCP staging
    from reelduct.agent.engines.blender_orchestration.cli_adapters import write_agy_mcp_plugin

    agy_spec = McpServerSpec(
        name="reelduct_digital_human",
        command="/usr/bin/python3",
        args=["-m", "reelduct.cli", "digital-human-mcp", "--workspace", str(tmp_path)],
        env={"REELDUCT_TTS_URL": "http://127.0.0.1:8791"},
    )
    agy_cfg = write_agy_mcp_plugin(tmp_path, agy_spec)
    assert agy_cfg is not None and agy_cfg.is_file()
    assert (tmp_path / ".agents" / "plugins" / "reelduct_mcp" / "plugin.json").is_file()
    agy_parsed = json.loads(agy_cfg.read_text(encoding="utf-8"))
    assert agy_parsed["mcpServers"]["reelduct_digital_human"]["env"]["REELDUCT_TTS_URL"] == "http://127.0.0.1:8791"
    # Passing None cleans up workspace MCP plugin cleanly
    assert write_agy_mcp_plugin(tmp_path, None) is None
    assert not (tmp_path / ".agents" / "plugins" / "reelduct_mcp").exists()

    # Custom CLI declarative registration
    (tmp_path / "orchestrator_clis.json").write_text(
        json.dumps(
            [
                {
                    "id": "custom_dir",
                    "label": "Custom Director CLI",
                    "binary": "/bin/sh",
                    "args": ["-c", "echo ok"],
                    "models": [{"id": "m1", "label": "Model 1"}],
                }
            ]
        ),
        encoding="utf-8",
    )
    specs, infos = load_custom_orchestrator_clis(tmp_path, dict(os.environ))
    assert len(specs) == 1
    assert infos[0].id == "custom_dir"
    assert infos[0].label == "Custom Director CLI"


@pytest.mark.asyncio
async def test_polyhaven_client_search_and_download_mock(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/assets":
            return httpx.Response(
                200,
                json={
                    "studio_small_09": {
                        "name": "Studio Small 09",
                        "tags": ["studio", "warm", "indoor"],
                        "categories": ["studio"],
                        "download_count": 50000,
                    },
                    "forest_night": {
                        "name": "Forest Night",
                        "tags": ["dark", "outdoor"],
                        "categories": ["outdoor"],
                        "download_count": 1000,
                    },
                },
            )
        if request.url.path == "/files/studio_small_09":
            return httpx.Response(
                200,
                json={
                    "hdri": {
                        "1k": {
                            "exr": {"url": "https://dl.polyhaven.org/file/studio_small_09_1k.exr"}
                        }
                    }
                },
            )
        if request.url.path.endswith(".exr"):
            return httpx.Response(200, content=b"EXR_MOCK_HDRI_DATA" * 40)
        return httpx.Response(404)

    client = PolyHavenClient(tmp_path / "ph_cache", transport=httpx.MockTransport(handler))
    hits = await client.search_assets("studio warm", asset_type="hdris")
    assert hits and hits[0]["id"] == "studio_small_09"

    dl = await client.download_asset("studio_small_09", asset_type="hdris", resolution="1k")
    assert Path(dl["primary_path"]).is_file()
    assert dl["files"]["hdri"] == dl["primary_path"]


@pytest.mark.asyncio
async def test_concept_image_client_mock(tmp_path: Path) -> None:
    png_path = tmp_path / "sample.png"
    im = Image.new("RGB", (128, 72))
    im.putdata([((x * 7 + y * 3) % 255, (x * 5) % 255, (y * 11) % 255) for y in range(72) for x in range(128)])
    im.save(png_path)
    png_bytes = png_path.read_bytes()

    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/services/aigc/multimodal-generation/generation"):
            captured["auth"] = request.headers.get("authorization")
            captured["body"] = json.loads(request.content.decode("utf-8"))
            return httpx.Response(
                200,
                json={
                    "output": {
                        "choices": [
                            {
                                "message": {
                                    "content": [{"image": "https://oss.example.com/concepts/hero.png"}]
                                }
                            }
                        ]
                    }
                },
            )
        if request.url.host == "oss.example.com":
            return httpx.Response(200, content=png_bytes)
        return httpx.Response(404)

    assert resolve_concept_image_size("16:9") == "1344*768"
    client = ConceptImageClient(
        api_key="sk-sp-test-secret-key-9999",
        base_url="https://token-plan.example.com/api/v1",
        transport=httpx.MockTransport(handler),
    )
    res = await client.generate_image(
        asset_id="char_hero",
        prompt="Stylized 3D white-blue desk robot turnaround sheet",
        dest_path=tmp_path / "out" / "char_hero.png",
        model="qwen-image-3.0-pro",
        aspect_ratio="16:9",
    )
    assert res.local_path.is_file()
    assert res.width == 128 and res.height == 72
    assert captured["auth"] == "Bearer sk-sp-test-secret-key-9999"


@pytest.mark.asyncio
async def test_blender_mcp_stdio_handshake_and_tools(tmp_path: Path) -> None:
    """Real stdio MCP client handshake against `reelduct blender-mcp` subprocess."""
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    import sys

    (tmp_path / "storyboard.json").write_text(
        json.dumps({"title": "测试 3D 片", "scenes": [{"id": "scene_01", "title": "开场", "narration": "你好"}]}),
        encoding="utf-8",
    )
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "reelduct.cli", "blender-mcp", "--workspace", str(tmp_path)],
        env=dict(os.environ),
    )
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools_res = await session.list_tools()
            tool_names = {t.name for t in tools_res.tools}
            for expected in (
                "get_production_blueprint",
                "synthesize_narration",
                "generate_concept_image",
                "polyhaven_search",
                "polyhaven_download",
                "blender_exec_python",
                "blender_inspect_scene",
                "blender_snapshot",
                "blender_import_asset",
                "blender_render_preview",
                "blender_render_contact_sheet",
                "blender_render_and_compose",
            ):
                assert expected in tool_names

            bp_res = await session.call_tool("get_production_blueprint", {})
            text = bp_res.content[0].text  # type: ignore[union-attr]
            bp = json.loads(text)
            assert bp["storyboard"]["title"] == "测试 3D 片"


@pytest.mark.asyncio
async def test_mcp_synthesize_narration_handles_json_tts_response(tmp_path: Path) -> None:
    """Ensure MCP synthesize_narration handles Qwen3-TTS JSON {wav_path} responses cleanly."""
    from http.server import BaseHTTPRequestHandler, HTTPServer
    import threading
    from reelduct.agent.engines.blender_orchestration.mcp_server import create_blender_mcp_server

    cached_wav = tmp_path / "tts_cache.wav"
    _write_test_wav(cached_wav, duration_sec=1.5)

    class _Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            out_path = Path(body["output_path"])
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_bytes(cached_wav.read_bytes())
            resp = json.dumps({"ok": True, "wav_path": str(out_path), "duration_sec": 1.5}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(resp)))
            self.end_headers()
            self.wfile.write(resp)

        def log_message(self, format: str, *args: object) -> None:
            return

    srv = HTTPServer(("127.0.0.1", 0), _Handler)
    port = srv.server_address[1]
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    try:
        ws = tmp_path / "ws"
        ws.mkdir()
        (ws / "project.config.json").write_text(json.dumps({"fps": 24, "voice": "Vivian", "language": "Chinese"}), encoding="utf-8")
        mcp_srv = create_blender_mcp_server(workspace=ws, tts_url=f"http://127.0.0.1:{port}")
        raw_res = await mcp_srv.call_tool("synthesize_narration", {"scene_id": "scene_01", "text": "你好世界"})
        blocks = raw_res[0] if isinstance(raw_res, tuple) else getattr(raw_res, "content", raw_res)
        parsed = json.loads(blocks[0].text)  # type: ignore[union-attr]
        assert 1.4 <= parsed["duration_sec"] <= 1.6
        assert parsed["start_frame"] == 1 and parsed["end_frame"] >= 36
        assert Path(parsed["wav_path"]).read_bytes()[:4] == b"RIFF"
        assert Path(parsed["envelope_path"]).is_file()
    finally:
        srv.shutdown()
        srv.server_close()


@pytest.mark.asyncio
async def test_codex_orchestrator_handles_large_image_content_jsonl(tmp_path: Path) -> None:
    """Regression test: >64KB MCP ImageContent JSONL line must never stall stdout draining."""
    import sys
    from reelduct.agent.engines.blender_orchestration.cli_adapters import _run_codex_orchestrator

    fake_codex = tmp_path / "fake_codex.py"
    fake_codex.write_text(
        "import json, sys\n"
        "sys.stdin.read()\n"
        "print(json.dumps({'type':'thread.started','thread_id':'thr_big'}), flush=True)\n"
        "big_img = 'A' * 300000\n"
        "print(json.dumps({'type':'item.completed','item':{'type':'mcp_tool_call','tool':'blender_render_preview','server':'reelduct_blender','status':'completed','result':{'content':[{'type':'image','data':big_img}]}}}), flush=True)\n"
        "print(json.dumps({'type':'item.completed','item':{'type':'agent_message','text':'3D成片完成'}}), flush=True)\n",
        encoding="utf-8",
    )
    wrapper = tmp_path / "fake_codex.sh"
    wrapper.write_text(f"#!/bin/sh\nexec '{sys.executable}' '{fake_codex}' \"$@\"\n", encoding="utf-8")
    wrapper.chmod(0o755)

    events: list[tuple[str, str]] = []

    async def emit(stage: str, kind: str, title: str, detail: str, progress: float | None, meta: dict | None) -> None:
        events.append((stage, title))

    res = await _run_codex_orchestrator(
        codex_bin=str(wrapper),
        workspace=tmp_path,
        prompt="test",
        env=dict(os.environ),
        emit=emit,
        cancel_event=asyncio.Event(),
        mcp_spec=None,
        model="gpt-6.3-astra",
        reasoning_effort="low",
        thread_id=None,
        timeout_sec=30,
    )
    assert res.returncode == 0
    assert res.codex_thread_id == "thr_big"
    assert res.last_message == "3D成片完成"
    assert any("blender_render_preview" in t for _, t in events)


def test_video_composer_ffmpeg_sequence_and_qc(tmp_path: Path) -> None:
    frames_dir = tmp_path / "frames"
    frames_dir.mkdir(parents=True)
    # 48 frames @ 24fps = 2.0s crisp animation
    for i in range(1, 49):
        im = Image.new("RGB", (640, 360), (20 + i * 2, 70 + i, 180))
        im.save(frames_dir / f"frame_{i:04d}.png")

    wav_path = tmp_path / "audio" / "scene_01.wav"
    _write_test_wav(wav_path, duration_sec=2.0)
    dur, env_vals = compute_wav_duration_and_envelope(wav_path, fps=24)
    assert 1.9 <= dur <= 2.1
    assert len(env_vals) >= 40 and max(env_vals) > 0.5

    out_mp4 = tmp_path / "out" / "final.mp4"
    out_jpg = tmp_path / "out" / "poster.jpg"
    qc = compose_blender_video(
        frames_dir=frames_dir,
        audio_tracks=[
            {
                "scene_id": "scene_01",
                "text": "欢迎来到 Reelduct 三维动画制片系统。",
                "wav_path": str(wav_path),
                "start_sec": 0.0,
                "duration_sec": dur,
            }
        ],
        out_video=out_mp4,
        out_poster=out_jpg,
        fps=24,
        width=1280,
        height=720,
        aspect_ratio="16:9",
        burn_subtitles=True,
    )
    assert qc.passed, f"QC failed: {qc.issues}"
    assert qc.width == 1280 and qc.height == 720
    assert qc.video_codec == "h264" and qc.pixel_format == "yuv420p"
    assert qc.has_audio and out_jpg.is_file()


def test_blender_skill_library_and_workspace_bootstrap(tmp_path: Path) -> None:
    """Verify the upgraded Blender 5.3 Director-Router Skill + 5 specialist references copy cleanly."""
    from reelduct.agent.evolution import EvolutionMemory

    cfg = AgentConfig.from_env({"agent_home": str(tmp_path / "agent_home")})
    engine = BlenderOrchestrationEngine(cfg, EvolutionMemory(tmp_path / "evo.json"))
    ws = engine._prepare_workspace("prj_skill_check")

    expected_refs = {
        "blender53_api.md",
        "concept_match_and_qa.md",
        "modeling_hard_surface_and_gn.md",
        "materials_lighting_cinematography.md",
        "modeling_rigging_animation.md",
    }
    assert (ws / "skills" / "SKILL.md").is_file()
    copied_refs = {p.name for p in (ws / "skills" / "references").glob("*.md")}
    assert expected_refs.issubset(copied_refs), f"Missing skill references: {expected_refs - copied_refs}"
    agents_txt = (ws / "AGENTS.md").read_text(encoding="utf-8")
    for ref in expected_refs:
        assert ref in agents_txt


@pytest.mark.asyncio
async def test_blender53_headless_worker_smoke_if_installed(tmp_path: Path) -> None:
    """Runs real Blender 5.3.1 Headless Worker (Metal GPU + Hard-Surface Stack + Weathered PBR + GN + 5.3 Compositor)."""
    cfg = AgentConfig.from_env({"agent_home": str(Path.home() / "Reelduct")})
    if not Path(cfg.blender_bin).is_file():
        pytest.skip("Blender 5.3 not installed on this test host")

    from reelduct.agent.evolution import EvolutionMemory

    engine = BlenderOrchestrationEngine(cfg, EvolutionMemory(tmp_path / "evo.json"))
    sock_path = Path("/tmp") / f"rd_b_test_{os.getpid()}.sock"
    proc = await engine._start_blender_worker(
        workspace=tmp_path,
        socket_path=sock_path,
        env=cfg.build_env(),
    )
    try:
        rpc = BlenderRpcClient(sock_path)
        pong = await rpc.call("ping")
        assert "5." in pong["blender_version"]

        # Test Blender 5.3 kit: scene setup, hard-surface stack, weathered PBR & toon shaders,
        # Geometry Nodes cable + scatter, bounded volumetrics, 5.3 Compositor beauty stack, rig & Slotted Actions
        code = """
import bpy
rk.clear_scene()
rk.setup_scene(width=640, height=360, fps=24, engine='CYCLES', samples=12, use_metal=True)
rk.setup_studio_lighting(target=(0, 0, 0.8), preset='daylight')
rk.setup_volumetric_atmosphere(bounds_center=(0, 0, 1.5), bounds_size=(10, 10, 6), density=0.006)
comp_info = rk.setup_compositor_beauty_stack(glare_type='Fog Glow', glare_strength=0.18, glare_threshold=1.3)
assert comp_info['node_group'] == 'Reelduct_Beauty_Comp'

# Ground plane + Geometry Nodes surface scatter
bpy.ops.mesh.primitive_plane_add(size=6.0, location=(0, 0, 0))
ground = bpy.context.active_object
ground.name = 'SM_Env_Floor'
bpy.ops.mesh.primitive_ico_sphere_add(radius=0.06, subdivisions=1, location=(5.0, 5.0, -2.0))
pebble = bpy.context.active_object
pebble.name = 'SM_Greeble_Pebble'
rk.scatter_instances_gn(ground, pebble, name='GN_Scatter_Pebbles', density=0.5, min_distance=0.45, seed=7)

# Hard-surface hero body with live boolean + bevel + weighted normal + weathered PBR
bpy.ops.mesh.primitive_cube_add(size=0.8, location=(0, 0, 0.5))
body = bpy.context.active_object
body.name = 'SM_Hero_Body'
bpy.ops.mesh.primitive_cube_add(size=0.25, location=(0.0, -0.35, 0.55))
cutter = bpy.context.active_object
cutter.name = 'SM_Cutter_Vent'
hs_res = rk.apply_hard_surface_stack(body, boolean_cutters=[cutter], bevel_width=0.025, bevel_segments=2, weighted_normal=True)
assert 'WeightedNormal' in hs_res['modifiers']
mat_armor = rk.make_weathered_pbr_material('MAT_Hero_Armor', base_color=(0.24, 0.44, 0.78), metallic=0.75, roughness=0.36)
rk.assign_material(body, mat_armor)

# Stylized rim-lit accent sphere + parametric Geometry Nodes cable
bpy.ops.mesh.primitive_uv_sphere_add(radius=0.22, location=(0.75, 0.0, 0.4))
pod = bpy.context.active_object
pod.name = 'SM_Prop_Pod'
rk.assign_material(pod, rk.make_stylized_toon_material('MAT_Pod_Toon', base_color=(0.9, 0.45, 0.22)))
cable = rk.create_cable_or_pipe('SM_Cable_01', [(0.35, 0.0, 0.5), (0.55, -0.1, 0.25), (0.72, 0.0, 0.35)], radius=0.02, mat=mat_armor)
assert cable.name == 'SM_Cable_01'

rig = rk.create_articulated_rig('ARM_Hero', [
    {'name': 'Root', 'head': [0, 0, 0], 'tail': [0, 0, 0.4], 'parent': None},
    {'name': 'Torso', 'head': [0, 0, 0.4], 'tail': [0, 0, 1.0], 'parent': 'Root', 'connected': True},
])
rk.parent_object_to_bone(body, rig, 'Torso')
rk.keyframe_pose_bone(rig, 'Torso', frame=1, rotation_deg=(0, 0, -15))
rk.keyframe_pose_bone(rig, 'Torso', frame=12, rotation_deg=(0, 0, 15))
rk.set_interpolation_smooth(rig, 'BEZIER')

cam, _ = rk.setup_camera_rig('CAM_Main', location=(2.6, -3.4, 1.6), target=(0, 0, 0.6), lens_mm=42)
bpy.context.scene.frame_start = 1
bpy.context.scene.frame_end = 12
"""
        exec_res = await rpc.call("exec_python", {"code": code, "label": "smoke_rig_v2", "snapshot_name": "v01_smoke"})
        assert Path(exec_res["snapshot_path"]).is_file()

        scene_info = await rpc.call("inspect_scene")
        assert "ARM_Hero" in scene_info["armatures"]
        assert "CAM_Main" in scene_info["cameras"]

        prev_res = await rpc.call("render_preview", {"frame": 1, "width": 320, "height": 180, "samples": 8, "tag": "smoke"})
        prev_p = Path(prev_res["path"])
        assert prev_p.is_file() and prev_p.stat().st_size > 1000
    finally:
        await engine._stop_blender_worker(proc, sock_path)
