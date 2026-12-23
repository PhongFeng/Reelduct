"""Tests for Studio API, Compute Node WebSocket Hub dispatch, artifact upload, and multi-turn followup."""
import json
from pathlib import Path

from fastapi.testclient import TestClient

from reelduct.core.models import NodeCapabilities, QCReport
from reelduct.core.protocol import (
    NodeHelloMessage,
    RunCompletedMessage,
    RunEventMessage,
    RunStartedMessage,
)
from reelduct.server.app import create_app
from reelduct.server.config import ServerConfig


def _build_local_app(tmp_path: Path):
    cfg = ServerConfig.from_env(
        {
            "data_dir": str(tmp_path / "data"),
            "web_dist_dir": str(tmp_path / "web_empty"),
            "public_host": "",
            "operator_pass_hash": "",
            "node_token": "mac-node-token",
        }
    )
    return create_app(cfg)


def test_full_node_ws_dispatch_upload_and_followup(tmp_path: Path):
    app = _build_local_app(tmp_path)
    with TestClient(app) as client:
        # Unauthorized node WS rejected
        try:
            with client.websocket_connect("/api/node/ws", headers={"Authorization": "Bearer wrong"}) as ws:
                ws.receive_text()
            assert False, "Expected unauthorized websocket close"
        except Exception:
            pass

        # Connect legitimate compute node
        with client.websocket_connect("/api/node/ws", headers={"Authorization": "Bearer mac-node-token"}) as ws:
            hello = NodeHelloMessage(
                node_id="mac-mini-test",
                name="Mac mini M5 Pro",
                capabilities=NodeCapabilities(chip="Apple M5 Pro", memory_gb=24.0, codex_available=True, tts_available=True),
            )
            ws.send_text(hello.model_dump_json())
            welcome = json.loads(ws.receive_text())
            assert welcome["type"] == "server.welcome"
            assert len(welcome["evolution_rules"]) >= 3

            # Verify node shows online
            nodes = client.get("/api/studio/nodes").json()["nodes"]
            assert len(nodes) == 1 and nodes[0]["online"] is True

            # Reject inactive paradigm cleanly
            bad_p = client.post("/api/studio/projects", json={"prompt": "test", "paradigm": "video_editing"})
            assert bad_p.status_code == 400

            # Create project -> defaults to stage 1 script mode and dispatches immediately
            created = client.post(
                "/api/studio/projects",
                json={
                    "prompt": "制作一条介绍 Reelduct 架构的科普视频",
                    "paradigm": "programmatic_code",
                    "options": {"aspect_ratio": "16:9", "voice": "Vivian"},
                },
            )
            assert created.status_code == 200
            proj_id = created.json()["project"]["id"]
            script_run_id = created.json()["run"]["id"]

            dispatch_script = json.loads(ws.receive_text())
            assert dispatch_script["type"] == "run.dispatch"
            assert dispatch_script["run_id"] == script_run_id
            assert dispatch_script["mode"] == "script"
            assert dispatch_script["is_followup"] is False

            # Node finishes stage 1 script -> project enters script_review without requiring MP4
            ws.send_text(RunStartedMessage(run_id=script_run_id, project_id=proj_id).model_dump_json())
            draft_sb = {
                "title": "Reelduct 架构演示",
                "scenes": [
                    {"id": "scene_01", "title": "开场", "narration": "你好，这是代码视频脚本", "visual_plan": "流程图"}
                ],
            }
            ws.send_text(
                RunCompletedMessage(
                    run_id=script_run_id,
                    project_id=proj_id,
                    mode="script",
                    codex_thread_id="thr_codex_001",
                    cli_backend="codex",
                    model_used="gpt-6.3-astra",
                    assistant_summary="已生成 1 幕脚本，请审批",
                    storyboard=draft_sb,
                ).model_dump_json()
            )
            d_script = client.get(f"/api/studio/projects/{proj_id}").json()
            assert d_script["project"]["status"] == "script_review"
            assert d_script["project"]["script_approved"] is False
            assert d_script["latest_storyboard"]["scenes"][0]["narration"] == "你好，这是代码视频脚本"

            # Operator edits script in-page
            edited_sb = {
                "title": "Reelduct 架构演示",
                "scenes": [
                    {"id": "scene_01", "title": "开场", "narration": "你好，这是审批后的旁白", "visual_plan": "流程图"}
                ],
            }
            save_res = client.put(f"/api/studio/projects/{proj_id}/script", json={"storyboard": edited_sb})
            assert save_res.status_code == 200

            # Operator approves script -> dispatches stage 2 render with approved_storyboard
            appr = client.post(f"/api/studio/projects/{proj_id}/approve", json={"storyboard": edited_sb})
            assert appr.status_code == 200
            run_id = appr.json()["run"]["id"]

            dispatch_msg = json.loads(ws.receive_text())
            assert dispatch_msg["type"] == "run.dispatch"
            assert dispatch_msg["run_id"] == run_id
            assert dispatch_msg["mode"] == "render"
            assert dispatch_msg["approved_storyboard"]["scenes"][0]["narration"] == "你好，这是审批后的旁白"

            # Node emits started + events
            ws.send_text(RunStartedMessage(run_id=run_id, project_id=proj_id).model_dump_json())
            ws.send_text(
                RunEventMessage(
                    run_id=run_id,
                    project_id=proj_id,
                    stage="codex",
                    kind="codex",
                    title="Writing Video.tsx",
                    detail="Building scenes",
                    progress=0.45,
                ).model_dump_json()
            )

            # Node uploads artifacts over HTTP multipart
            up = client.post(
                f"/api/node/runs/{run_id}/artifacts",
                headers={"Authorization": "Bearer mac-node-token"},
                data={"metadata_json": json.dumps({"duration_sec": 16.4, "width": 1920, "height": 1080})},
                files={
                    "video": ("final.mp4", b"\x00\x00\x00\x18ftypmp42" + b"0" * 20000, "video/mp4"),
                    "poster": ("poster.jpg", b"\xff\xd8\xff\xe0jpgbytes", "image/jpeg"),
                    "qc": ("qc.json", json.dumps({"passed": True, "duration_sec": 16.4}).encode(), "application/json"),
                    "storyboard": ("storyboard.json", json.dumps(edited_sb).encode(), "application/json"),
                    "source_bundle": ("source_bundle.json", json.dumps({"src/Video.tsx": "export const X = 1;"}).encode(), "application/json"),
                },
            )
            assert up.status_code == 200
            art_id = up.json()["artifact_id"]

            # Node emits run.completed with codex_thread_id
            ws.send_text(
                RunCompletedMessage(
                    run_id=run_id,
                    project_id=proj_id,
                    mode="render",
                    codex_thread_id="thr_codex_001",
                    cli_backend="codex",
                    model_used="gpt-6.3-astra",
                    assistant_summary="已生成 v1 成片",
                    qc=QCReport(passed=True, duration_sec=16.4, width=1920, height=1080, has_audio=True),
                    artifact_id=art_id,
                    duration_sec=16.4,
                ).model_dump_json()
            )

            # Verify detail includes artifact, messages, storyboard, source bundle, and codex_thread_id
            detail = client.get(f"/api/studio/projects/{proj_id}").json()
            assert detail["project"]["status"] == "ready"
            assert detail["project"]["script_approved"] is True
            assert detail["project"]["codex_thread_id"] == "thr_codex_001"
            assert len(detail["artifacts"]) == 1
            assert detail["latest_sources"]["src/Video.tsx"] == "export const X = 1;"
            assert client.get(detail["artifacts"][0]["video_url"]).status_code == 200

            # Follow-up message after render defaults to render mode with codex_thread_id
            fu = client.post(f"/api/studio/projects/{proj_id}/messages", json={"prompt": "把标题字号放大并换成绿色主题"})
            assert fu.status_code == 200
            dispatch2 = json.loads(ws.receive_text())
            assert dispatch2["type"] == "run.dispatch"
            assert dispatch2["mode"] == "render"
            assert dispatch2["is_followup"] is True
            assert dispatch2["codex_thread_id"] == "thr_codex_001"

            # Cancel running task sends run.cancel to node
            cancel_resp = client.post(f"/api/studio/runs/{dispatch2['run_id']}/cancel")
            assert cancel_resp.status_code == 200
            cancel_cmd = json.loads(ws.receive_text())
            assert cancel_cmd["type"] == "run.cancel"
            assert cancel_cmd["run_id"] == dispatch2["run_id"]
