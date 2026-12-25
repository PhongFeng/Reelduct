"""Compute Node WebSocket Hub & browser SSE event fan-out."""
from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass
from typing import Any

from fastapi import WebSocket

from reelduct import __version__
from reelduct.core.protocol import (
    AssetInspectProjectCommand,
    AssetInspectProjectResultMessage,
    AssetJobDispatchCommand,
    AssetJobEventMessage,
    AssetJobResultMessage,
    EvolutionSyncCommand,
    NodeHeartbeatMessage,
    NodeHelloMessage,
    RunCancelCommand,
    RunCancelledMessage,
    RunCompletedMessage,
    RunDispatchMessage,
    RunEventMessage,
    RunFailedMessage,
    RunStartedMessage,
    ServerWelcomeMessage,
)
from reelduct.server.db import Database, new_id, utc_now

logger = logging.getLogger("reelduct.hub")


@dataclass
class ConnectedNode:
    node_id: str
    name: str
    websocket: WebSocket
    paradigms: list[str]
    busy_run_id: str | None = None


class NodeHub:
    def __init__(self, db: Database, *, disconnect_grace_sec: float = 25.0) -> None:
        self.db = db
        self.disconnect_grace_sec = max(0.0, float(disconnect_grace_sec))
        self._nodes: dict[str, ConnectedNode] = {}
        self._run_subscribers: dict[str, set[asyncio.Queue[dict[str, Any]]]] = {}
        self._studio_subscribers: set[asyncio.Queue[dict[str, Any]]] = set()
        self._inspect_futures: dict[str, asyncio.Future[dict[str, Any]]] = {}
        self._disconnect_timers: dict[str, asyncio.Task[None]] = {}
        self._lock = asyncio.Lock()

    async def shutdown(self) -> None:
        timers = list(self._disconnect_timers.values())
        self._disconnect_timers.clear()
        for t in timers:
            t.cancel()
        if timers:
            await asyncio.gather(*timers, return_exceptions=True)

    def _fail_interrupted_run(self, run: dict[str, Any], *, title: str, err: str) -> None:
        self.db.update_run(run["id"], status="failed", stage="failed", error=err, finished_at=utc_now())
        self.db.update_project(run["project_id"], status="failed")
        ev = self.db.append_run_event(run["id"], stage="failed", kind="error", title=title, detail=err)
        self._publish_run(run["id"], {"event": "log", "data": ev})
        self._publish_run(run["id"], {"event": "done", "data": {"status": "failed", "error": err}})
        self.publish_studio("project.updated", {"project_id": run["project_id"], "status": "failed", "run_id": run["id"]})

    # ------------------------------------------------------ Browser SSE pubsub
    def subscribe_run(self, run_id: str) -> asyncio.Queue[dict[str, Any]]:
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=256)
        self._run_subscribers.setdefault(run_id, set()).add(q)
        return q

    def unsubscribe_run(self, run_id: str, q: asyncio.Queue[dict[str, Any]]) -> None:
        subs = self._run_subscribers.get(run_id)
        if subs:
            subs.discard(q)
            if not subs:
                self._run_subscribers.pop(run_id, None)

    def subscribe_studio(self) -> asyncio.Queue[dict[str, Any]]:
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=128)
        self._studio_subscribers.add(q)
        return q

    def unsubscribe_studio(self, q: asyncio.Queue[dict[str, Any]]) -> None:
        self._studio_subscribers.discard(q)

    def _publish_run(self, run_id: str, payload: dict[str, Any]) -> None:
        for q in list(self._run_subscribers.get(run_id, ())):
            try:
                q.put_nowait(payload)
            except asyncio.QueueFull:
                pass

    def publish_studio(self, event_type: str, data: dict[str, Any]) -> None:
        payload = {"type": event_type, "data": data}
        for q in list(self._studio_subscribers):
            try:
                q.put_nowait(payload)
            except asyncio.QueueFull:
                pass

    # ------------------------------------------------------- Node WS lifecycle
    async def register_node(self, ws: WebSocket, hello: NodeHelloMessage) -> ConnectedNode:
        async with self._lock:
            pending_timer = self._disconnect_timers.pop(hello.node_id, None)
            if pending_timer is not None:
                pending_timer.cancel()
            old = self._nodes.get(hello.node_id)
            if old and old.websocket is not ws:
                try:
                    await old.websocket.close(code=4000, reason="Replaced by newer connection")
                except Exception:
                    pass
            conn = ConnectedNode(
                node_id=hello.node_id,
                name=hello.name,
                websocket=ws,
                paradigms=list(hello.capabilities.paradigms or ["programmatic_code"]),
                busy_run_id=hello.busy_run_id,
            )
            self._nodes[hello.node_id] = conn
            node_row = self.db.upsert_node(
                node_id=hello.node_id,
                name=hello.name,
                online=True,
                capabilities=hello.capabilities.model_dump(),
                busy_run_id=hello.busy_run_id,
            )

        # Reconcile runs previously marked running on this node:
        # - If the daemon still owns `busy_run_id == run.id`, resume seamlessly without failing.
        # - If the daemon restarted (`busy_run_id` is None or different), fail the interrupted run cleanly.
        for run in self.db.list_running_runs_for_node(hello.node_id):
            if hello.busy_run_id and hello.busy_run_id == run["id"]:
                ev = self.db.append_run_event(
                    run["id"],
                    stage=run.get("stage") or "preparing",
                    kind="status",
                    title="算力节点已重连 · 任务无缝续传",
                    detail=f"节点 {hello.node_id} 在宽限期内恢复连接，正在继续同步执行进度。",
                )
                self._publish_run(run["id"], {"event": "log", "data": ev})
            else:
                err = (
                    f"算力节点 {hello.node_id} 已重启，原任务在阶段「{run.get('stage') or '执行中'}」中断；"
                    "可点击「尝试恢复任务」从已保留断点续跑或重试。"
                )
                self._fail_interrupted_run(run, title="算力节点重启导致中断", err=err)

        welcome = ServerWelcomeMessage(
            server_version=__version__,
            evolution_rules=self.db.list_evolution_rules(enabled_only=True),
        )
        await ws.send_text(welcome.model_dump_json())
        self.publish_studio("node.updated", node_row)
        await self.try_dispatch()
        return conn

    async def _disconnect_grace_expire(self, node_id: str) -> None:
        try:
            await asyncio.sleep(self.disconnect_grace_sec)
        except asyncio.CancelledError:
            return
        async with self._lock:
            self._disconnect_timers.pop(node_id, None)
            if node_id in self._nodes:
                return
        for run in self.db.list_running_runs_for_node(node_id):
            err = (
                f"算力节点 {node_id} 在任务执行中断开连接并超过 {int(round(self.disconnect_grace_sec))}s 未恢复；"
                "节点恢复在线后可点击「尝试恢复任务」从断点续跑或重试。"
            )
            self._fail_interrupted_run(run, title="算力节点断线超时", err=err)

    async def unregister_node(self, node_id: str, ws: WebSocket) -> None:
        async with self._lock:
            current = self._nodes.get(node_id)
            if current is None or current.websocket is not ws:
                return
            self._nodes.pop(node_id, None)
            old_timer = self._disconnect_timers.pop(node_id, None)
            if old_timer is not None:
                old_timer.cancel()
        self.db.set_node_offline(node_id)

        running_runs = self.db.list_running_runs_for_node(node_id)
        if running_runs:
            if self.disconnect_grace_sec > 0.0:
                grace_s = int(round(self.disconnect_grace_sec))
                for run in running_runs:
                    ev = self.db.append_run_event(
                        run["id"],
                        stage=run.get("stage") or "preparing",
                        kind="warning",
                        title="算力节点暂时失联 · 等待重连恢复",
                        detail=f"节点 {node_id} 断开连接，若 {grace_s}s 内自动重连将无缝续传，超时后可一键恢复任务。",
                    )
                    self._publish_run(run["id"], {"event": "log", "data": ev})
                self._disconnect_timers[node_id] = asyncio.create_task(self._disconnect_grace_expire(node_id))
            else:
                for run in running_runs:
                    err = f"算力节点 {node_id} 在任务执行中断开连接，可点击「尝试恢复任务」重新发起执行。"
                    self._fail_interrupted_run(run, title="算力节点断线", err=err)

        node_row = self.db.get_node(node_id)
        if node_row:
            self.publish_studio("node.updated", node_row)

    async def handle_node_message(self, node_id: str, raw_text: str) -> None:
        try:
            data = json.loads(raw_text)
        except json.JSONDecodeError:
            logger.warning("Ignoring malformed JSON from node %s", node_id)
            return
        msg_type = data.get("type")
        if msg_type == "node.heartbeat":
            msg = NodeHeartbeatMessage.model_validate(data)
            conn = self._nodes.get(node_id)
            if conn:
                conn.busy_run_id = msg.busy_run_id
                if msg.capabilities:
                    conn.paradigms = list(msg.capabilities.paradigms or ["programmatic_code"])
            node_row = self.db.upsert_node(
                node_id=node_id,
                name=conn.name if conn else node_id,
                online=True,
                capabilities=msg.capabilities.model_dump() if msg.capabilities else None,
                busy_run_id=msg.busy_run_id,
            )
            self.publish_studio("node.updated", node_row)
            if msg.busy_run_id is None:
                await self.try_dispatch()
            return

        if msg_type == "run.started":
            msg = RunStartedMessage.model_validate(data)
            self.db.update_run(
                msg.run_id,
                node_id=node_id,
                status="running",
                stage="preparing",
                started_at=utc_now(),
            )
            self.db.update_project(msg.project_id, status="running")
            ev = self.db.append_run_event(
                msg.run_id,
                stage="preparing",
                kind="status",
                title="算力节点已接单",
                detail=f"节点 {node_id} 开始执行任务",
                progress=0.05,
            )
            self._publish_run(msg.run_id, {"event": "log", "data": ev})
            self.publish_studio("project.updated", {"project_id": msg.project_id, "status": "running", "run_id": msg.run_id})
            return

        if msg_type == "run.event":
            msg = RunEventMessage.model_validate(data)
            ev = self.db.append_run_event(
                msg.run_id,
                stage=msg.stage,
                kind=msg.kind,
                title=msg.title,
                detail=msg.detail,
                progress=msg.progress,
                meta=msg.meta,
            )
            self._publish_run(msg.run_id, {"event": "log", "data": ev})
            return

        if msg_type == "run.completed":
            msg = RunCompletedMessage.model_validate(data)
            conn = self._nodes.get(node_id)
            if conn and conn.busy_run_id == msg.run_id:
                conn.busy_run_id = None

            is_script = msg.mode == "script"
            self.db.update_run(
                msg.run_id,
                status="succeeded",
                stage="done",
                progress=1.0,
                cli_backend=msg.cli_backend or "codex",
                model_used=msg.model_used or "",
                codex_thread_id=msg.codex_thread_id,
                assistant_summary=msg.assistant_summary,
                qc=msg.qc.model_dump() if msg.qc else {},
                artifact_id=msg.artifact_id,
                finished_at=utc_now(),
            )
            proj_updates: dict[str, Any] = {
                "status": "script_review" if is_script else "ready",
                "latest_run_id": msg.run_id,
                "cli_backend": msg.cli_backend or "codex",
            }
            if msg.artifact_id:
                proj_updates["latest_artifact_id"] = msg.artifact_id
            if msg.model_used:
                proj_updates["model"] = msg.model_used
            if msg.codex_thread_id:
                proj_updates["codex_thread_id"] = msg.codex_thread_id
            if msg.agy_conversation_id:
                proj_updates["agy_conversation_id"] = msg.agy_conversation_id
            if msg.qoder_session_id:
                proj_updates["qoder_session_id"] = msg.qoder_session_id
            if msg.storyboard is not None:
                proj_updates["draft_storyboard"] = msg.storyboard
            if is_script:
                proj_updates["script_approved"] = False
            else:
                proj_updates["script_approved"] = True
            self.db.update_project(msg.project_id, **proj_updates)

            if is_script:
                scene_cnt = len((msg.storyboard or {}).get("scenes") or [])
                summary_text = msg.assistant_summary.strip() or (
                    f"分镜脚本已生成（共 {scene_cnt} 幕）。请在右侧审阅或直接编辑每一幕文案与画面构想，也可以继续发指令微调；确认满意后点击「审批脚本并生成视频」。"
                )
                done_title = "分镜脚本就绪 · 待审批"
            else:
                summary_text = msg.assistant_summary.strip() or f"视频生成完成（时长 {msg.duration_sec:.1f}s），已通过质量检查并可在线预览。"
                done_title = "成片交付完成"

            self.db.add_message(msg.project_id, role="assistant", content=summary_text, run_id=msg.run_id)
            if msg.learned_lesson and msg.learned_lesson.get("title") and msg.learned_lesson.get("instruction"):
                self.db.create_evolution_rule(
                    title=msg.learned_lesson["title"],
                    instruction=msg.learned_lesson["instruction"],
                    category=msg.learned_lesson.get("category", "engineering"),
                    source="auto_fix",
                )
            ev = self.db.append_run_event(
                msg.run_id,
                stage="done",
                kind="status",
                title=done_title,
                detail=summary_text,
                progress=1.0,
                meta={"mode": msg.mode, "artifact_id": msg.artifact_id, "duration_sec": msg.duration_sec},
            )
            self._publish_run(msg.run_id, {"event": "log", "data": ev})
            self._publish_run(
                msg.run_id,
                {
                    "event": "done",
                    "data": {
                        "status": "succeeded",
                        "mode": msg.mode,
                        "artifact_id": msg.artifact_id,
                        "summary": summary_text,
                    },
                },
            )
            self.publish_studio(
                "project.updated",
                {"project_id": msg.project_id, "status": "script_review" if is_script else "ready", "run_id": msg.run_id},
            )
            await self.try_dispatch()
            return

        if msg_type == "run.failed":
            msg = RunFailedMessage.model_validate(data)
            conn = self._nodes.get(node_id)
            if conn and conn.busy_run_id == msg.run_id:
                conn.busy_run_id = None
            existing_run = self.db.get_run(msg.run_id)
            preserved_backend = (
                msg.cli_backend
                if msg.cli_backend and msg.cli_backend != "codex"
                else ((existing_run or {}).get("cli_backend") or msg.cli_backend or "codex")
            )
            preserved_model = msg.model_used or ((existing_run or {}).get("model_used") or "")
            self.db.update_run(
                msg.run_id,
                status="failed",
                stage="failed",
                cli_backend=preserved_backend,
                model_used=preserved_model,
                codex_thread_id=msg.codex_thread_id,
                error=msg.error,
                finished_at=utc_now(),
            )
            proj_updates = {"status": "failed"}
            if msg.codex_thread_id:
                proj_updates["codex_thread_id"] = msg.codex_thread_id
            if msg.agy_conversation_id:
                proj_updates["agy_conversation_id"] = msg.agy_conversation_id
            if msg.qoder_session_id:
                proj_updates["qoder_session_id"] = msg.qoder_session_id
            self.db.update_project(msg.project_id, **proj_updates)
            self.db.add_message(msg.project_id, role="assistant", content=f"本次生成失败：{msg.error}", run_id=msg.run_id)
            ev = self.db.append_run_event(msg.run_id, stage="failed", kind="error", title="任务执行失败", detail=msg.error)
            self._publish_run(msg.run_id, {"event": "log", "data": ev})
            self._publish_run(msg.run_id, {"event": "done", "data": {"status": "failed", "error": msg.error}})
            self.publish_studio("project.updated", {"project_id": msg.project_id, "status": "failed", "run_id": msg.run_id})
            await self.try_dispatch()
            return

        if msg_type == "run.cancelled":
            msg = RunCancelledMessage.model_validate(data)
            conn = self._nodes.get(node_id)
            if conn and conn.busy_run_id == msg.run_id:
                conn.busy_run_id = None
            self.db.update_run(
                msg.run_id,
                status="cancelled",
                stage="cancelled",
                error=msg.reason,
                finished_at=utc_now(),
            )
            self.db.update_project(msg.project_id, status="idle")
            self.db.add_message(msg.project_id, role="assistant", content=f"任务已取消：{msg.reason}", run_id=msg.run_id)
            ev = self.db.append_run_event(msg.run_id, stage="cancelled", kind="status", title="任务已中止", detail=msg.reason)
            self._publish_run(msg.run_id, {"event": "log", "data": ev})
            self._publish_run(msg.run_id, {"event": "done", "data": {"status": "cancelled", "error": msg.reason}})
            self.publish_studio("project.updated", {"project_id": msg.project_id, "status": "idle", "run_id": msg.run_id})
            await self.try_dispatch()
            return

        if msg_type == "asset.job.event":
            msg = AssetJobEventMessage.model_validate(data)
            existing = self.db.get_asset(msg.asset_id)
            if existing:
                meta = dict(existing.get("meta") or {})
                meta["job_stage"] = msg.stage
                meta["job_title"] = msg.title
                meta["job_detail"] = msg.detail
                if msg.progress is not None:
                    meta["job_progress"] = msg.progress
                self.db.update_asset(msg.asset_id, meta=meta)
            self.publish_studio("asset.progress", msg.model_dump())
            return

        if msg_type == "asset.job.result":
            msg = AssetJobResultMessage.model_validate(data)
            if msg.status == "deleted":
                self.db.delete_asset(msg.asset_id)
                self.publish_studio("asset.deleted", {"asset_id": msg.asset_id})
                return
            existing = self.db.get_asset(msg.asset_id)
            if existing:
                am = dict(msg.asset_meta or {})
                merged_meta = {**(existing.get("meta") or {}), **(am.get("meta") if isinstance(am.get("meta"), dict) else {})}
                merged_meta["job_progress"] = 1.0 if msg.ok else merged_meta.get("job_progress", 0.0)
                updates: dict[str, Any] = {
                    "status": "ready" if msg.ok else "failed",
                    "error": "" if msg.ok else (msg.error or "资产处理失败"),
                    "meta": merged_meta,
                }
                for key in ("rig_profile", "file_format", "file_size_bytes", "summary", "gender", "default_voice"):
                    if am.get(key):
                        updates[key] = am[key]
                updated = self.db.update_asset(msg.asset_id, **updates)
                self.publish_studio("asset.updated", updated or {"id": msg.asset_id, "status": updates["status"]})
            return

        if msg_type == "asset.inspect_result":
            msg = AssetInspectProjectResultMessage.model_validate(data)
            fut = self._inspect_futures.pop(msg.request_id, None)
            if fut and not fut.done():
                fut.set_result(msg.model_dump())
            return

    # ------------------------------------------------------------ Dispatching
    async def try_dispatch(self) -> bool:
        async with self._lock:
            idle_nodes = [n for n in self._nodes.values() if n.busy_run_id is None]
            if not idle_nodes:
                return False
            for node in idle_nodes:
                run = self.db.get_next_queued_run(paradigms=node.paradigms)
                if not run:
                    continue
                project = self.db.get_project(run["project_id"])
                if not project:
                    self.db.update_run(run["id"], status="failed", error="Project missing", finished_at=utc_now())
                    continue
                history = [
                    {"role": m["role"], "content": m["content"]}
                    for m in self.db.list_messages(project["id"])[-8:]
                ]
                run_opts = run["options"] or {}
                provider_creds: dict[str, str] = {}
                if run["paradigm"] in ("native_multimodal", "agent_orchestration", "digital_human"):
                    vcfg = self.db.get_provider_setting("direct_video_api")
                    if str(vcfg.get("api_key") or "").strip():
                        provider_creds["api_key"] = str(vcfg["api_key"]).strip()
                    if str(vcfg.get("base_url") or "").strip():
                        provider_creds["base_url"] = str(vcfg["base_url"]).strip()
                if run["paradigm"] == "video_editing":
                    dcfg = self.db.get_provider_setting("downloader_settings")
                    headers: dict[str, str] = {}
                    if str(dcfg.get("cookie") or "").strip():
                        headers["Cookie"] = str(dcfg["cookie"]).strip()
                    if str(dcfg.get("user_agent") or "").strip():
                        headers["User-Agent"] = str(dcfg["user_agent"]).strip()
                    if headers:
                        provider_creds["downloader_headers_json"] = json.dumps(headers, ensure_ascii=False)

                cmd = RunDispatchMessage(
                    run_id=run["id"],
                    project_id=project["id"],
                    project_title=project["title"],
                    paradigm=run["paradigm"],
                    mode=run.get("mode") or "render",
                    prompt=run["prompt"],
                    is_followup=run["is_followup"],
                    resume_checkpoint=bool(run_opts.get("resume_checkpoint")),
                    codex_thread_id=run["codex_thread_id"] or project["codex_thread_id"],
                    agy_conversation_id=project.get("agy_conversation_id"),
                    qoder_session_id=project.get("qoder_session_id"),
                    approved_storyboard=project.get("draft_storyboard") if (run.get("mode") == "render") else None,
                    options=run_opts,
                    provider_credentials=provider_creds,
                    evolution_rules=self.db.list_evolution_rules(enabled_only=True),
                    conversation_context=history,
                )
                node.busy_run_id = run["id"]
                self.db.update_run(run["id"], node_id=node.node_id, status="running", stage="preparing", started_at=utc_now())
                self.db.update_project(project["id"], status="running")
                try:
                    await node.websocket.send_text(cmd.model_dump_json())
                except Exception as exc:
                    node.busy_run_id = None
                    self.db.update_run(run["id"], node_id=None, status="queued", stage="queued", started_at=None)
                    self.db.update_project(project["id"], status="queued")
                    logger.warning("Failed dispatching run %s to node %s: %s", run["id"], node.node_id, exc)
                    continue
                return True
        return False

    async def cancel_run(self, run_id: str, reason: str = "操作员手动中止") -> dict[str, Any] | None:
        run = self.db.get_run(run_id)
        if not run:
            return None
        if run["status"] == "queued":
            self.db.update_run(run_id, status="cancelled", stage="cancelled", error=reason, finished_at=utc_now())
            self.db.update_project(run["project_id"], status="idle")
            ev = self.db.append_run_event(run_id, stage="cancelled", kind="status", title="已取消排队任务", detail=reason)
            self._publish_run(run_id, {"event": "log", "data": ev})
            self._publish_run(run_id, {"event": "done", "data": {"status": "cancelled", "error": reason}})
            return self.db.get_run(run_id)
        if run["status"] == "running" and run["node_id"]:
            conn = self._nodes.get(run["node_id"])
            if conn:
                cmd = RunCancelCommand(run_id=run_id, reason=reason)
                try:
                    await conn.websocket.send_text(cmd.model_dump_json())
                except Exception:
                    pass
                ev = self.db.append_run_event(run_id, stage=run["stage"], kind="status", title="正在请求算力节点中止", detail=reason)
                self._publish_run(run_id, {"event": "log", "data": ev})
            else:
                self.db.update_run(run_id, status="cancelled", stage="cancelled", error=reason, finished_at=utc_now())
                self.db.update_project(run["project_id"], status="idle")
        return self.db.get_run(run_id)

    async def broadcast_evolution_rules(self) -> None:
        rules = self.db.list_evolution_rules(enabled_only=True)
        cmd = EvolutionSyncCommand(rules=rules)
        raw = cmd.model_dump_json()
        for conn in list(self._nodes.values()):
            try:
                await conn.websocket.send_text(raw)
            except Exception:
                pass

    def _pick_online_node(self) -> ConnectedNode | None:
        if not self._nodes:
            return None
        for n in self._nodes.values():
            if n.busy_run_id is None:
                return n
        return next(iter(self._nodes.values()), None)

    async def dispatch_asset_job(
        self,
        *,
        asset_id: str,
        action: str,
        category: str = "",
        name: str = "",
        params: dict[str, Any] | None = None,
        include_video_creds: bool = False,
    ) -> tuple[str, str]:
        """Dispatch an asset library job over WSS to an online compute node. Returns (job_id, node_id)."""
        conn = self._pick_online_node()
        if conn is None:
            raise RuntimeError("暂无在线算力节点，请确认 Mac mini Reelduct Agent 已上线后再试")
        creds: dict[str, str] = {}
        if include_video_creds:
            vcfg = self.db.get_provider_setting("direct_video_api")
            if str(vcfg.get("api_key") or "").strip():
                creds["api_key"] = str(vcfg["api_key"]).strip()
            if str(vcfg.get("base_url") or "").strip():
                creds["base_url"] = str(vcfg["base_url"]).strip()
        job_id = new_id("ajob")
        cmd = AssetJobDispatchCommand(
            job_id=job_id,
            asset_id=asset_id,
            action=action,  # type: ignore[arg-type]
            category=category,
            name=name,
            params=params or {},
            provider_credentials=creds,
        )
        await conn.websocket.send_text(cmd.model_dump_json())
        return job_id, conn.node_id

    async def inspect_project_objects(self, project_id: str, timeout_sec: float = 25.0) -> dict[str, Any]:
        """Request Mac mini to inspect collections, armatures, and individual objects inside `scene.blend`."""
        conn = self._pick_online_node()
        if conn is None:
            raise RuntimeError("暂无在线算力节点，无法读取 Blender 工程对象列表")
        req_id = new_id("insp")
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[dict[str, Any]] = loop.create_future()
        self._inspect_futures[req_id] = fut
        cmd = AssetInspectProjectCommand(request_id=req_id, project_id=project_id)
        try:
            await conn.websocket.send_text(cmd.model_dump_json())
            return await asyncio.wait_for(fut, timeout=timeout_sec)
        except asyncio.TimeoutError as exc:
            self._inspect_futures.pop(req_id, None)
            raise TimeoutError("读取 Mac mini 3D 工程对象列表超时，请稍后重试") from exc
        except Exception:
            self._inspect_futures.pop(req_id, None)
            raise
