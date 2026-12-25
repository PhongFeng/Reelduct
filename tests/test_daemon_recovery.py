"""Comprehensive offline tests for ReelductAgentDaemon & NodeHub scheduling, disconnect tolerance, and recovery."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from reelduct.agent.config import AgentConfig
from reelduct.agent.daemon import ReelductAgentDaemon
from reelduct.agent.engines.base import EmitFn, EngineResult, VideoEngine
from reelduct.core.models import NodeCapabilities
from reelduct.core.protocol import NodeHelloMessage, RunDispatchMessage
from reelduct.server.app import create_app
from reelduct.server.auth import hash_password
from reelduct.server.config import ServerConfig
from reelduct.server.db import Database
from reelduct.server.hub import NodeHub


class _FakeDaemonWebSocket:
    """In-memory bidirectional WebSocket connecting a ReelductAgentDaemon to a NodeHub."""

    def __init__(self, hub: NodeHub, node_id: str) -> None:
        self.hub = hub
        self.node_id = node_id
        self._to_daemon: asyncio.Queue[str | None] = asyncio.Queue()
        self.closed = False
        self.sent_from_daemon: list[dict[str, Any]] = []
        self._registered = False

    # Server -> Daemon side (used by NodeHub)
    async def send_text(self, text: str) -> None:
        if self.closed:
            raise ConnectionError("WebSocket closed")
        await self._to_daemon.put(text)

    async def close(self, code: int = 1000, reason: str = "") -> None:
        if not self.closed:
            self.closed = True
            await self._to_daemon.put(None)

    # Daemon -> Server side (used by ReelductAgentDaemon)
    async def send(self, text: str) -> None:
        if self.closed:
            raise ConnectionError("WebSocket closed")
        data = json.loads(text)
        self.sent_from_daemon.append(data)
        if not self._registered and data.get("type") == "node.hello":
            self._registered = True
            hello = NodeHelloMessage.model_validate(data)
            await self.hub.register_node(self, hello)  # type: ignore[arg-type]
        else:
            await self.hub.handle_node_message(self.node_id, text)

    def __aiter__(self) -> "_FakeDaemonWebSocket":
        return self

    async def __anext__(self) -> str:
        item = await self._to_daemon.get()
        if item is None:
            raise StopAsyncIteration
        return item


class _ControlledEngine(VideoEngine):
    """Deterministic fake engine with synchronization gates for testing scheduling, cancel, and disconnect."""

    def __init__(self, paradigm_code: str = "digital_human") -> None:
        self.paradigm_code = paradigm_code
        self.started_dispatches: list[RunDispatchMessage] = []
        self.started_events: dict[str, asyncio.Event] = {}
        self.release_events: dict[str, asyncio.Event] = {}
        self.cancelled_run_ids: list[str] = []

    def get_started_event(self, run_id: str) -> asyncio.Event:
        return self.started_events.setdefault(run_id, asyncio.Event())

    def get_release_event(self, run_id: str) -> asyncio.Event:
        return self.release_events.setdefault(run_id, asyncio.Event())

    async def execute(
        self,
        dispatch: RunDispatchMessage,
        emit: EmitFn,
        cancel_event: asyncio.Event,
    ) -> EngineResult:
        self.started_dispatches.append(dispatch)
        self.get_started_event(dispatch.run_id).set()
        await emit("scripting", "status", "模拟引擎开始", f"run={dispatch.run_id}", 0.25, None)

        rel = self.get_release_event(dispatch.run_id)
        wait_rel = asyncio.create_task(rel.wait())
        wait_can = asyncio.create_task(cancel_event.wait())
        done, pending = await asyncio.wait({wait_rel, wait_can}, return_when=asyncio.FIRST_COMPLETED)
        for p in pending:
            p.cancel()
        if cancel_event.is_set():
            self.cancelled_run_ids.append(dispatch.run_id)
            raise asyncio.CancelledError("Engine cancelled by operator")

        await emit("scripting", "status", "模拟引擎收尾", f"resume={dispatch.resume_checkpoint}", 0.90, None)
        return EngineResult(
            mode="script",
            storyboard={"title": dispatch.project_title, "scenes": [{"id": "s1", "title": "幕 1", "narration": "完成"}]},
            assistant_summary=f"完成 {dispatch.run_id}",
            cli_backend=dispatch.options.cli_backend or "antigravity",
            model_used=dispatch.options.model or "gemini-4-neon-high",
        )


def _make_daemon(tmp_path: Path, engine: VideoEngine, node_id: str = "mac-mini-test") -> ReelductAgentDaemon:
    cfg = AgentConfig.from_env(
        {
            "server_url": "http://127.0.0.1:8787",
            "node_token": "test-token",
            "node_id": node_id,
            "node_name": "Mac mini Test",
            "agent_home": str(tmp_path / f"agent_home_{node_id}"),
        }
    )
    daemon = ReelductAgentDaemon(cfg, engines={engine.paradigm_code: engine})

    async def _fast_probe() -> NodeCapabilities:
        return NodeCapabilities(
            hostname="test-mac",
            platform="Darwin arm64",
            chip="Apple M5 Pro",
            memory_gb=64.0,
            paradigms=[engine.paradigm_code],
            agy_available=True,
            agy_authenticated=True,
        )

    daemon.probe_capabilities = _fast_probe  # type: ignore[method-assign]
    return daemon


async def _wait_until(predicate: Any, timeout: float = 4.0) -> None:
    deadline = asyncio.get_running_loop().time() + timeout
    while not predicate():
        if asyncio.get_running_loop().time() >= deadline:
            raise AssertionError("Timed out waiting for condition")
        await asyncio.sleep(0.02)


@pytest.mark.asyncio
async def test_daemon_scheduling_queue_drain_and_busy_guard(tmp_path: Path) -> None:
    """Verify queued runs execute serially, duplicate dispatch is ignored, concurrent dispatch is rejected, and queue drains."""
    db = Database(tmp_path / "sched.db")
    hub = NodeHub(db=db, disconnect_grace_sec=0.3)
    engine = _ControlledEngine("digital_human")
    daemon = _make_daemon(tmp_path, engine)

    p1 = db.create_project(title="项目 1", paradigm="digital_human", cli_backend="antigravity")
    p2 = db.create_project(title="项目 2", paradigm="digital_human", cli_backend="antigravity")
    r1 = db.create_run(project_id=p1["id"], prompt="任务 1", options={"cli_backend": "antigravity"}, paradigm="digital_human", mode="script")
    r2 = db.create_run(project_id=p2["id"], prompt="任务 2", options={"cli_backend": "antigravity"}, paradigm="digital_human", mode="script")

    ws = _FakeDaemonWebSocket(hub, daemon.config.node_id)
    session_task = asyncio.create_task(daemon.run_session(ws, sync_assets=False, enable_heartbeat=False))
    try:
        await asyncio.wait_for(engine.get_started_event(r1["id"]).wait(), timeout=3.0)
        assert db.get_run(r1["id"])["status"] == "running"  # type: ignore[index]
        assert db.get_run(r2["id"])["status"] == "queued"  # type: ignore[index]

        # Duplicate dispatch of r1 must be ignored without spawning a second execution
        dup_cmd = RunDispatchMessage(
            run_id=r1["id"],
            project_id=p1["id"],
            project_title=p1["title"],
            paradigm="digital_human",
            mode="script",
            prompt="任务 1",
        )
        await daemon.handle_server_message(dup_cmd.model_dump_json(), sync_assets=False)
        await asyncio.sleep(0.05)
        assert len(engine.started_dispatches) == 1

        # Concurrent dispatch of an unrelated run while busy must fail cleanly without disturbing r1
        r3 = db.create_run(project_id=p1["id"], prompt="抢占测试", options={"cli_backend": "antigravity"}, paradigm="digital_human", mode="script")
        busy_cmd = RunDispatchMessage(
            run_id=r3["id"],
            project_id=p1["id"],
            project_title=p1["title"],
            paradigm="digital_human",
            mode="script",
            prompt="抢占测试",
        )
        await daemon.handle_server_message(busy_cmd.model_dump_json(), sync_assets=False)
        await _wait_until(lambda: db.get_run(r3["id"])["status"] == "failed")  # type: ignore[index]
        assert "正在执行任务" in db.get_run(r3["id"])["error"]  # type: ignore[index]

        # Complete r1 -> r2 must automatically dispatch and finish
        engine.get_release_event(r1["id"]).set()
        await asyncio.wait_for(engine.get_started_event(r2["id"]).wait(), timeout=3.0)
        await _wait_until(lambda: db.get_run(r1["id"])["status"] == "succeeded")  # type: ignore[index]

        engine.get_release_event(r2["id"]).set()
        await _wait_until(lambda: db.get_run(r2["id"])["status"] == "succeeded")  # type: ignore[index]
        assert [d.run_id for d in engine.started_dispatches] == [r1["id"], r2["id"]]
    finally:
        await ws.close()
        await session_task
        await hub.shutdown()
        db.close()


@pytest.mark.asyncio
async def test_daemon_cancel_propagation_and_next_run_dispatch(tmp_path: Path) -> None:
    """Cancelling an active run cancels the engine, reports run.cancelled, and frees the node for queued work."""
    db = Database(tmp_path / "cancel.db")
    hub = NodeHub(db=db, disconnect_grace_sec=0.3)
    engine = _ControlledEngine("digital_human")
    daemon = _make_daemon(tmp_path, engine)

    p1 = db.create_project(title="取消项目", paradigm="digital_human", cli_backend="antigravity")
    p2 = db.create_project(title="后续项目", paradigm="digital_human", cli_backend="antigravity")
    r1 = db.create_run(project_id=p1["id"], prompt="将被中止", options={"cli_backend": "antigravity"}, paradigm="digital_human", mode="script")
    r2 = db.create_run(project_id=p2["id"], prompt="自动接替", options={"cli_backend": "antigravity"}, paradigm="digital_human", mode="script")

    ws = _FakeDaemonWebSocket(hub, daemon.config.node_id)
    session_task = asyncio.create_task(daemon.run_session(ws, sync_assets=False, enable_heartbeat=False))
    try:
        await asyncio.wait_for(engine.get_started_event(r1["id"]).wait(), timeout=3.0)
        await hub.cancel_run(r1["id"], reason="测试主动中止")
        await _wait_until(lambda: db.get_run(r1["id"])["status"] == "cancelled")  # type: ignore[index]
        assert r1["id"] in engine.cancelled_run_ids

        # Node is immediately free and picks up r2
        await asyncio.wait_for(engine.get_started_event(r2["id"]).wait(), timeout=3.0)
        engine.get_release_event(r2["id"]).set()
        await _wait_until(lambda: db.get_run(r2["id"])["status"] == "succeeded")  # type: ignore[index]
    finally:
        await ws.close()
        await session_task
        await hub.shutdown()
        db.close()


@pytest.mark.asyncio
async def test_transient_ws_disconnect_grace_reconnect_and_outbox_flush(tmp_path: Path) -> None:
    """A brief WS drop while executing buffers events & run.completed and completes seamlessly on reconnect."""
    db = Database(tmp_path / "grace.db")
    hub = NodeHub(db=db, disconnect_grace_sec=1.5)
    engine = _ControlledEngine("digital_human")
    daemon = _make_daemon(tmp_path, engine)

    p1 = db.create_project(title="断线续传项目", paradigm="digital_human", cli_backend="antigravity")
    r1 = db.create_run(project_id=p1["id"], prompt="容忍闪断", options={"cli_backend": "antigravity"}, paradigm="digital_human", mode="script")

    ws1 = _FakeDaemonWebSocket(hub, daemon.config.node_id)
    session1 = asyncio.create_task(daemon.run_session(ws1, sync_assets=False, enable_heartbeat=False))
    try:
        await asyncio.wait_for(engine.get_started_event(r1["id"]).wait(), timeout=3.0)

        # Drop WS1 mid-execution
        await ws1.close()
        await session1
        await hub.unregister_node(daemon.config.node_id, ws1)  # type: ignore[arg-type]

        # Run MUST remain running during grace window and log a disconnect warning
        assert db.get_run(r1["id"])["status"] == "running"  # type: ignore[index]
        evs = db.list_run_events(r1["id"])
        assert any("暂时失联" in e["title"] for e in evs)

        # Engine completes while offline -> messages must buffer in daemon._pending_messages
        engine.get_release_event(r1["id"]).set()
        await _wait_until(lambda: daemon._active_task is not None and daemon._active_task.done())
        assert len(daemon._pending_messages) >= 2
        assert daemon._hello_busy_run_id() == r1["id"]

        # Reconnect within grace window via WS2 -> flushes buffered events + run.completed seamlessly!
        ws2 = _FakeDaemonWebSocket(hub, daemon.config.node_id)
        session2 = asyncio.create_task(daemon.run_session(ws2, sync_assets=False, enable_heartbeat=False))
        try:
            await _wait_until(lambda: db.get_run(r1["id"])["status"] == "succeeded")  # type: ignore[index]
            assert len(daemon._pending_messages) == 0
            evs_after = db.list_run_events(r1["id"])
            assert any("无缝续传" in e["title"] for e in evs_after)
            assert any(e["stage"] == "done" for e in evs_after)
        finally:
            await ws2.close()
            await session2
    finally:
        await hub.shutdown()
        db.close()


@pytest.mark.asyncio
async def test_disconnect_grace_timeout_and_outbox_overflow_preserves_terminal(tmp_path: Path) -> None:
    """Exceeding grace timeout marks the run failed with recoverable hint, and outbox overflow never drops terminal frames."""
    db = Database(tmp_path / "timeout.db")
    hub = NodeHub(db=db, disconnect_grace_sec=0.12)
    engine = _ControlledEngine("digital_human")
    daemon = _make_daemon(tmp_path, engine)

    # 1. Verify outbox overflow drops oldest run.event and preserves terminal run.completed
    daemon._max_pending_messages = 5
    for i in range(8):
        await daemon._send(json.dumps({"type": "run.event", "run_id": "r_buf", "seq": i}))
    await daemon._send(json.dumps({"type": "run.completed", "run_id": "r_buf"}))
    assert len(daemon._pending_messages) == 5
    assert any('"run.completed"' in m for m in daemon._pending_messages)
    daemon._pending_messages.clear()

    # 2. Verify grace timeout fails an unrecovered run cleanly
    p1 = db.create_project(title="超时项目", paradigm="digital_human", cli_backend="antigravity")
    r1 = db.create_run(project_id=p1["id"], prompt="模拟长期断线", options={"cli_backend": "antigravity"}, paradigm="digital_human", mode="script")

    ws1 = _FakeDaemonWebSocket(hub, daemon.config.node_id)
    session1 = asyncio.create_task(daemon.run_session(ws1, sync_assets=False, enable_heartbeat=False))
    try:
        await asyncio.wait_for(engine.get_started_event(r1["id"]).wait(), timeout=3.0)
        await ws1.close()
        await session1
        await hub.unregister_node(daemon.config.node_id, ws1)  # type: ignore[arg-type]

        await _wait_until(lambda: db.get_run(r1["id"])["status"] == "failed", timeout=2.0)  # type: ignore[index]
        failed_run = db.get_run(r1["id"])
        assert failed_run is not None
        assert "尝试恢复任务" in failed_run["error"]
    finally:
        await daemon.shutdown()
        await hub.shutdown()
        db.close()


@pytest.mark.asyncio
async def test_daemon_hard_restart_detection_and_resume_api_recovery(tmp_path: Path) -> None:
    """Hard daemon restart (busy_run_id=None on reconnect) fails interrupted run and POST /resume recovers it with same or switched Agent."""
    cfg = ServerConfig.from_env(
        {
            "data_dir": str(tmp_path / "srv_data"),
            "web_dist_dir": str(tmp_path / "empty_web"),
            "operator_user": "admin",
            "operator_pass_hash": hash_password("secret123"),
            "node_token": "test-token",
            "session_secret": "test-session-secret-0123456789abcdef",
        }
    )
    app = create_app(cfg)
    db: Database = app.state.db
    hub: NodeHub = app.state.hub
    hub.disconnect_grace_sec = 5.0

    # Prepare an existing Digital Human project with an approved storyboard & running render run
    proj = db.create_project(
        title="跳舞中断恢复测试",
        paradigm="digital_human",
        cli_backend="antigravity",
        model="gemini-4-neon-high",
        dh_mode="dance",
        dance_motion_id="mot_bn_idol_flow",
    )
    sb = {"title": "舞美蓝图", "scenes": [{"id": "s1", "title": "开场", "narration": "节拍起舞"}]}
    db.update_project(proj["id"], draft_storyboard=sb, script_approved=True)
    r_interrupted = db.create_run(
        project_id=proj["id"],
        prompt="已审批 3D 舞蹈 MV 蓝图",
        options={"cli_backend": "antigravity", "model": "gemini-4-neon-high", "dh_mode": "dance"},
        paradigm="digital_human",
        mode="render",
    )

    # First daemon starts running r_interrupted, then gets hard-restarted
    eng1 = _ControlledEngine("digital_human")
    daemon1 = _make_daemon(tmp_path, eng1)
    ws1 = _FakeDaemonWebSocket(hub, daemon1.config.node_id)
    sess1 = asyncio.create_task(daemon1.run_session(ws1, sync_assets=False, enable_heartbeat=False))
    await asyncio.wait_for(eng1.get_started_event(r_interrupted["id"]).wait(), timeout=3.0)

    # Simulate hard restart (`launchctl kickstart`): close ws1, shut down daemon1, spawn fresh daemon2
    await ws1.close()
    await sess1
    await hub.unregister_node(daemon1.config.node_id, ws1)  # type: ignore[arg-type]
    await daemon1.shutdown()

    eng2 = _ControlledEngine("digital_human")
    daemon2 = _make_daemon(tmp_path, eng2)
    ws2 = _FakeDaemonWebSocket(hub, daemon2.config.node_id)
    sess2 = asyncio.create_task(daemon2.run_session(ws2, sync_assets=False, enable_heartbeat=False))
    try:
        # Fresh daemon2 connects with busy_run_id=None -> Hub immediately marks r_interrupted failed (restarted)
        await _wait_until(lambda: db.get_run(r_interrupted["id"])["status"] == "failed")  # type: ignore[index]
        interrupted_row = db.get_run(r_interrupted["id"])
        assert interrupted_row is not None
        assert "已重启" in interrupted_row["error"]
        assert "尝试恢复任务" in interrupted_row["error"]

        # Operator clicks 「尝试恢复任务」 -> POST /api/studio/projects/{pid}/runs/{rid}/resume
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
        ) as client:
            login = await client.post("/api/auth/login", json={"username": "admin", "password": "secret123"})
            assert login.status_code == 200
            resp = await client.post(
                f"/api/studio/projects/{proj['id']}/runs/{r_interrupted['id']}/resume",
                json={"cli_backend": "antigravity", "model": "gemini-4-neon-high", "resume_checkpoint": True},
            )
            assert resp.status_code == 200, resp.text
            data = resp.json()
            assert data["dispatched"] is True
            resumed_run = data["run"]
            assert resumed_run["id"] != r_interrupted["id"]
            assert resumed_run["mode"] == "render"
            assert resumed_run["cli_backend"] == "antigravity"
            assert resumed_run["options"]["resume_checkpoint"] is True
            assert resumed_run["options"]["model"] == "gemini-4-neon-high"

            # Daemon2 actually receives the resumed dispatch with resume_checkpoint=True!
            await asyncio.wait_for(eng2.get_started_event(resumed_run["id"]).wait(), timeout=3.0)
            assert eng2.started_dispatches[-1].resume_checkpoint is True

            # Verify cannot resume again while a run is already queued/running
            dup_resp = await client.post(
                f"/api/studio/projects/{proj['id']}/runs/{r_interrupted['id']}/resume",
                json={"cli_backend": "codex"},
            )
            assert dup_resp.status_code == 409

            # Release resumed_run so daemon2 finishes cleanly
            eng2.get_release_event(resumed_run["id"]).set()
            await _wait_until(lambda: db.get_run(resumed_run["id"])["status"] == "succeeded")  # type: ignore[index]

            # Also verify switching Agent via /resume on a failed run
            r_fail = db.create_run(
                project_id=proj["id"],
                prompt="模拟失败后换 Agent",
                options={"cli_backend": "antigravity", "model": "gemini-4-neon-high"},
                paradigm="digital_human",
                mode="script",
            )
            db.update_run(r_fail["id"], status="failed", stage="failed", error="模拟切换")
            switch_resp = await client.post(
                f"/api/studio/projects/{proj['id']}/runs/{r_fail['id']}/resume",
                json={"cli_backend": "codex", "model": "", "resume_checkpoint": True},
            )
            assert switch_resp.status_code == 200, switch_resp.text
            switched_run = switch_resp.json()["run"]
            assert switched_run["cli_backend"] == "codex"
            assert switched_run["options"]["resume_checkpoint"] is False  # script mode doesn't set render checkpoint
            assert db.get_project(proj["id"])["cli_backend"] == "codex"  # type: ignore[index]
            await asyncio.wait_for(eng2.get_started_event(switched_run["id"]).wait(), timeout=3.0)
            eng2.get_release_event(switched_run["id"]).set()
            await _wait_until(lambda: db.get_run(switched_run["id"])["status"] == "succeeded")  # type: ignore[index]
    finally:
        await ws2.close()
        await sess2
        await daemon2.shutdown()
        await hub.shutdown()
        db.close()
