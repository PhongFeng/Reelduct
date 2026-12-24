"""Automated tests for Reelduct Unified Asset Library (Cloud API, Store, MCP, and Blender 5.3 ops).

Zero paid online model quota consumed!
- Offline unit & API tests run on any OS (Windows / macOS / Linux).
- Real Blender 5.3.1 headless asset inspection, object-level extraction, thumbnail rendering,
  and cross-project `load_library_asset` smoke test runs automatically on Mac mini.
"""
from __future__ import annotations

import asyncio
import io
import json
import os
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from reelduct.agent.assets.asset_store import UnifiedAssetStore
from reelduct.agent.config import AgentConfig
from reelduct.agent.engines.blender_orchestration.engine import BlenderOrchestrationEngine
from reelduct.agent.engines.blender_orchestration.mcp_server import (
    BlenderRpcClient,
    create_blender_mcp_server,
)
from reelduct.agent.evolution import EvolutionMemory
from reelduct.server.app import create_app
from reelduct.server.auth import hash_password
from reelduct.server.config import ServerConfig


def _make_jpeg_bytes(color: tuple[int, int, int] = (83, 72, 235), size: tuple[int, int] = (256, 256)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="JPEG", quality=88)
    return buf.getvalue()


def _create_test_client(tmp_path: Path) -> tuple[TestClient, str]:
    cfg = ServerConfig.from_env(
        {
            "host": "127.0.0.1",
            "port": 8799,
            "data_dir": str(tmp_path / "data"),
            "web_dist_dir": str(tmp_path / "web_dist"),
            "public_host": "",
            "operator_user": "admin",
            "operator_pass_hash": hash_password("test-pass-123"),
            "session_secret": "test-session-secret-0123456789abcdef",
            "node_token": "test-node-bearer-token",
        }
    )
    assert cfg.auth_required is True
    app = create_app(cfg)
    client = TestClient(app)
    return client, cfg.node_token


def test_unified_asset_store_scans_all_four_roots(tmp_path: Path) -> None:
    store = UnifiedAssetStore(
        assets_dir=tmp_path / "assets",
        avatars_dir=tmp_path / "avatars",
        scenes_dir=tmp_path / "scenes",
        hdri_dir=tmp_path / "hdri",
    )
    # 1. Avatar
    av_dir = tmp_path / "avatars" / "vroid_sakura"
    av_dir.mkdir(parents=True)
    (av_dir / "character.blend").write_bytes(b"BLENDER-fake")
    (av_dir / "character.json").write_text(
        json.dumps({"id": "vroid_sakura", "name": "星野樱", "avatar_type": "vrm_virtual", "default_voice": "Serena"}),
        encoding="utf-8",
    )
    # Removed MPFB2 avatar should be skipped
    bad_av = tmp_path / "avatars" / "mpfb_legacy"
    bad_av.mkdir(parents=True)
    (bad_av / "character.blend").write_bytes(b"BLENDER-fake")
    (bad_av / "character.json").write_text(json.dumps({"avatar_type": "mpfb_realistic"}), encoding="utf-8")

    # 2. 4K studio backdrop
    st_dir = tmp_path / "scenes" / "tech_studio"
    st_dir.mkdir(parents=True)
    (st_dir / "backdrop.png").write_bytes(_make_jpeg_bytes())

    # 3. HDRI
    (tmp_path / "hdri" / "tech_studio.exr").write_bytes(b"EXR-fake")

    # 4. General 3D extracted prop
    prop_dir = tmp_path / "assets" / "prop" / "prp_bot_01"
    prop_dir.mkdir(parents=True)
    (prop_dir / "asset.blend").write_bytes(b"BLENDER-prop")
    (prop_dir / "meta.json").write_text(
        json.dumps({"name": "科普机器人小导", "source": "extracted", "tags": ["机器人", "科普"]}),
        encoding="utf-8",
    )

    items = store.scan_all_assets(node_id="mac-mini-test")
    ids = {it["id"] for it in items}
    assert ids == {"vroid_sakura", "tech_studio", "hdri_tech_studio", "prp_bot_01"}
    assert "mpfb_legacy" not in ids

    resolved = store.resolve_asset("prp_bot_01")
    assert resolved is not None
    assert resolved["category"] == "prop"
    assert resolved["name"] == "科普机器人小导"

    # Builtin assets cannot be deleted; custom assets can
    assert store.delete_asset("vroid_sakura") is False
    assert store.delete_asset("prp_bot_01") is True
    assert store.resolve_asset("prp_bot_01") is None


def test_cloud_asset_api_fail_closed_sync_crud_and_validations(tmp_path: Path) -> None:
    client, node_token = _create_test_client(tmp_path)

    # 1. Fail-closed auth on studio asset routes
    assert client.get("/api/studio/assets").status_code == 401
    assert client.get("/api/studio/assets/vroid_sakura/thumb").status_code == 401
    assert client.post("/api/node/assets/vroid_sakura/sync", data={"metadata_json": "{}"}).status_code == 401

    # 2. Node Bearer sync uploads metadata + thumbnail JPEG
    thumb_bytes = _make_jpeg_bytes((40, 120, 220))
    sync_resp = client.post(
        "/api/node/assets/vroid_sakura/sync",
        headers={"Authorization": f"Bearer {node_token}"},
        data={
            "metadata_json": json.dumps(
                {
                    "name": "星野樱",
                    "category": "avatar",
                    "source": "builtin",
                    "status": "ready",
                    "summary": "预置二次元虚拟主播",
                    "tags": ["虚拟主播", "VRM"],
                    "compatible_paradigms": ["digital_human", "agent_orchestration"],
                    "default_voice": "Serena",
                    "file_format": "blend",
                    "file_size_bytes": 24_000_000,
                }
            )
        },
        files={"thumb": ("preview.jpg", thumb_bytes, "image/jpeg")},
    )
    assert sync_resp.status_code == 200
    assert sync_resp.json()["asset"]["has_thumb"] is True

    # Sync a second custom extracted asset
    sync_prop = client.post(
        "/api/node/assets/chr_robot_01/sync",
        headers={"Authorization": f"Bearer {node_token}"},
        data={
            "metadata_json": json.dumps(
                {
                    "name": "桌面机器人小导",
                    "category": "character_3d",
                    "source": "extracted",
                    "status": "ready",
                    "summary": "从 3D 项目提取的主角",
                    "compatible_paradigms": ["agent_orchestration"],
                    "file_format": "blend",
                    "file_size_bytes": 1_200_000,
                }
            )
        },
        files={"thumb": ("preview.jpg", _make_jpeg_bytes((220, 90, 60)), "image/jpeg")},
    )
    assert sync_prop.status_code == 200

    # 3. Login as operator
    login = client.post("/api/auth/login", json={"username": "admin", "password": "test-pass-123"})
    assert login.status_code == 200

    # Bootstrap includes assets
    boot = client.get("/api/studio/bootstrap")
    assert boot.status_code == 200
    assert len(boot.json()["assets"]) == 2

    # List & filter assets
    only_avatars = client.get("/api/studio/assets", params={"category": "avatar"}).json()["assets"]
    assert [a["id"] for a in only_avatars] == ["vroid_sakura"]

    # Fetch thumbnail JPEG
    t_resp = client.get("/api/studio/assets/vroid_sakura/thumb")
    assert t_resp.status_code == 200
    assert t_resp.headers["content-type"].startswith("image/jpeg")
    assert t_resp.content[:2] == b"\xff\xd8"

    # Update asset metadata
    patch = client.patch(
        "/api/studio/assets/chr_robot_01",
        json={"name": "科普机器人小导 v2", "summary": "带发光眼屏与可动机械臂"},
    )
    assert patch.status_code == 200
    assert patch.json()["asset"]["name"] == "科普机器人小导 v2"

    # Builtin asset cannot be deleted (400), custom asset can be deleted (200)
    assert client.delete("/api/studio/assets/vroid_sakura").status_code == 400
    assert client.delete("/api/studio/assets/chr_robot_01").status_code == 200
    assert client.get("/api/studio/assets/chr_robot_01/thumb").status_code == 404

    # Generate validation: token_plan without configured key -> 400
    gen_bad = client.post(
        "/api/studio/assets/generate",
        json={
            "name": "夜景影棚",
            "category": "studio_backdrop",
            "prompt": "高空落地窗上海夜景演播厅，深胡桃木格栅",
            "image_source": "token_plan",
            "image_model": "qwen-image-3.0-pro",
        },
    )
    assert gen_bad.status_code == 400

    # Project reference_asset_ids persistence + extract scope="objects" empty guard
    proj_resp = client.post(
        "/api/studio/projects",
        json={
            "prompt": "使用小导制作一条 3D 科普视频",
            "paradigm": "agent_orchestration",
            "mode": "script",
            "options": {
                "aspect_ratio": "16:9",
                "voice": "Vivian",
                "language": "Chinese",
                "reference_asset_ids": ["vroid_sakura"],
            },
        },
    )
    assert proj_resp.status_code == 200
    pid = proj_resp.json()["project"]["id"]
    assert proj_resp.json()["project"]["reference_asset_ids"] == ["vroid_sakura"]

    ext_empty = client.post(
        "/api/studio/assets/extract",
        json={
            "project_id": pid,
            "name": "测试对象",
            "category": "prop",
            "scope": "objects",
            "object_names": [],
        },
    )
    assert ext_empty.status_code == 400


@pytest.mark.asyncio
async def test_blender_mcp_exposes_asset_library_tools(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    agent_home = tmp_path / "agent_home"
    (agent_home / "scenes" / "warm_office").mkdir(parents=True)
    (agent_home / "scenes" / "warm_office" / "backdrop.png").write_bytes(_make_jpeg_bytes())
    (agent_home / "assets" / "prop" / "prp_lamp").mkdir(parents=True)
    (agent_home / "assets" / "prop" / "prp_lamp" / "asset.blend").write_bytes(b"BLENDER")
    (agent_home / "assets" / "prop" / "prp_lamp" / "meta.json").write_text(
        json.dumps({"name": "复古黄铜台灯", "source": "extracted", "summary": "带暖光灯罩的 3D 台灯"}),
        encoding="utf-8",
    )

    monkeypatch.setenv("REELDUCT_AGENT_HOME", str(agent_home))
    monkeypatch.setenv("REELDUCT_ASSETS_DIR", str(agent_home / "assets"))
    monkeypatch.setenv("REELDUCT_AVATARS_DIR", str(agent_home / "avatars"))
    monkeypatch.setenv("REELDUCT_SCENES_DIR", str(agent_home / "scenes"))
    monkeypatch.setenv("REELDUCT_HDRI_CACHE_DIR", str(agent_home / "cache" / "hdri"))

    ws = tmp_path / "ws"
    ws.mkdir()
    mcp_srv = create_blender_mcp_server(workspace=ws)
    tools = await mcp_srv.list_tools()
    tool_names = {t.name for t in tools}
    assert "blender_list_library_assets" in tool_names
    assert "blender_load_library_asset" in tool_names

    raw = await mcp_srv.call_tool("blender_list_library_assets", {"category": "prop"})
    blocks = raw[0] if isinstance(raw, tuple) else getattr(raw, "content", raw)
    listed = json.loads(blocks[0].text)  # type: ignore[union-attr]
    assert len(listed) == 1
    assert listed[0]["id"] == "prp_lamp"
    assert listed[0]["name"] == "复古黄铜台灯"


@pytest.mark.asyncio
async def test_blender53_asset_inspect_extract_thumb_and_load_if_installed(tmp_path: Path) -> None:
    """Real Blender 5.3.1 end-to-end smoke test: inspect -> object-level extract -> render thumb -> load_library_asset."""
    cfg = AgentConfig.from_env({"agent_home": str(Path.home() / "Reelduct")})
    if not Path(cfg.blender_bin).is_file():
        pytest.skip("Blender 5.3 not installed on this test host")

    env = cfg.build_env()
    ops_script = Path(__file__).resolve().parents[1] / "src" / "reelduct" / "agent" / "assets" / "asset_blender_ops.py"
    engine = BlenderOrchestrationEngine(cfg, EvolutionMemory(tmp_path / "evo.json"))

    # 1. Create a sample multi-object scene.blend using BlenderWorker
    ws_src = tmp_path / "ws_src"
    ws_src.mkdir()
    sock1 = Path("/tmp") / f"rd_ast_src_{os.getpid()}.sock"
    proc1 = await engine._start_blender_worker(workspace=ws_src, socket_path=sock1, env=env)
    try:
        rpc1 = BlenderRpcClient(sock1)
        code = """
import bpy
rk.clear_scene()
bpy.ops.mesh.primitive_cube_add(size=1.2, location=(0, 0, 0.6))
table = bpy.context.active_object
table.name = 'SM_Env_Table'
rk.link_to_collection(table, 'COL_Environment')

bpy.ops.mesh.primitive_uv_sphere_add(radius=0.35, location=(1.5, 0, 0.8))
lamp = bpy.context.active_object
lamp.name = 'SM_Prop_Lamp'
rk.assign_material(lamp, rk.make_pbr_material('MAT_Lamp_Gold', base_color=(0.9, 0.72, 0.25), metallic=0.85, roughness=0.25))
rk.link_to_collection(lamp, 'COL_Props')
"""
        await rpc1.call("exec_python", {"code": code, "label": "build_sample", "snapshot_name": "sample"})
    finally:
        await engine._stop_blender_worker(proc1, sock1)

    src_blend = ws_src / "scene.blend"
    assert src_blend.is_file()

    # 2. Inspect objects via asset_blender_ops.py
    inspect_params = tmp_path / "inspect_params.json"
    inspect_params.write_text(json.dumps({"blend_path": str(src_blend)}), encoding="utf-8")
    inspect_out = tmp_path / "inspect.json"
    p_ins = subprocess.run(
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
            "inspect_project",
            "--params-json",
            str(inspect_params),
            "--result-json",
            str(inspect_out),
        ],
        env=env,
        capture_output=True,
        text=True,
        timeout=90,
    )
    assert p_ins.returncode == 0, p_ins.stderr[-800:]
    ins_wrap = json.loads(inspect_out.read_text(encoding="utf-8"))
    assert ins_wrap["ok"] is True
    ins_data = ins_wrap["result"]
    obj_names = {o["name"] for o in ins_data["objects"]}
    assert {"SM_Env_Table", "SM_Prop_Lamp"}.issubset(obj_names)

    # 3. Extract ONLY `SM_Prop_Lamp` via scope="objects" + render thumbnail!
    extracted_blend = tmp_path / "extracted_lamp.blend"
    extracted_thumb = tmp_path / "extracted_lamp.jpg"
    ext_params = tmp_path / "extract_params.json"
    ext_params.write_text(
        json.dumps(
            {
                "blend_path": str(src_blend),
                "dest_blend": str(extracted_blend),
                "out_jpg": str(extracted_thumb),
                "asset_id": "prp_lamp_test",
                "category": "prop",
                "scope": "objects",
                "object_names": ["SM_Prop_Lamp"],
            }
        ),
        encoding="utf-8",
    )
    ext_json = tmp_path / "extract_res.json"
    p_ext = subprocess.run(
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
            "extract_project",
            "--params-json",
            str(ext_params),
            "--result-json",
            str(ext_json),
        ],
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert p_ext.returncode == 0, p_ext.stderr[-800:]
    ext_wrap = json.loads(ext_json.read_text(encoding="utf-8"))
    assert ext_wrap["ok"] is True, ext_wrap
    ext_data = ext_wrap["result"]
    assert "SM_Prop_Lamp" in ext_data["extracted_objects"]
    assert "SM_Env_Table" not in ext_data["extracted_objects"]
    assert extracted_blend.is_file() and extracted_thumb.is_file()
    with Image.open(extracted_thumb) as im:
        extrema = im.convert("RGB").getextrema()
        assert any(hi > 25 for _, hi in extrema), "Extracted asset thumbnail should not be pure black"

    # 4. Load extracted asset into a fresh Blender scene via `load_library_asset` RPC!
    ws_dst = tmp_path / "ws_dst"
    ws_dst.mkdir()
    sock2 = Path("/tmp") / f"rd_ast_dst_{os.getpid()}.sock"
    proc2 = await engine._start_blender_worker(workspace=ws_dst, socket_path=sock2, env=env)
    try:
        rpc2 = BlenderRpcClient(sock2)
        await rpc2.call(
            "exec_python",
            {
                "code": "rk.clear_scene()\nrk.setup_scene(width=320, height=180, fps=24, engine='EEVEE', samples=8)\nrk.setup_studio_lighting(target=(0,0,0.4), preset='daylight')\nrk.setup_camera_rig('CAM_Check', location=(1.8,-2.2,1.1), target=(0,0,0.35), lens_mm=45)",
                "label": "fresh_scene",
            },
        )
        load_res = await rpc2.call(
            "load_library_asset",
            {
                "asset_id": "prp_lamp_test",
                "category": "prop",
                "path": str(extracted_blend),
                "location": [0.0, 0.0, 0.0],
                "rotation_z_deg": 30.0,
                "scale": 1.2,
            },
        )
        assert "SM_Prop_Lamp" in load_res["loaded_objects"]
        prev = await rpc2.call("render_preview", {"frame": 1, "width": 320, "height": 180, "samples": 8, "tag": "loaded_prop"})
        assert Path(prev["path"]).is_file() and Path(prev["path"]).stat().st_size > 1000
    finally:
        await engine._stop_blender_worker(proc2, sock2)
