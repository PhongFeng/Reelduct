"""Wire protocol messages exchanged over WebSocket between Cloud Server and Mac mini Agent."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from reelduct.core.models import GenerationOptions, NodeCapabilities, QCReport, RunMode, RunStage


class NodeHelloMessage(BaseModel):
    type: Literal["node.hello"] = "node.hello"
    node_id: str
    name: str
    capabilities: NodeCapabilities
    busy_run_id: str | None = None


class NodeHeartbeatMessage(BaseModel):
    type: Literal["node.heartbeat"] = "node.heartbeat"
    node_id: str
    busy_run_id: str | None = None
    capabilities: NodeCapabilities | None = None


class RunStartedMessage(BaseModel):
    type: Literal["run.started"] = "run.started"
    run_id: str
    project_id: str


class RunEventMessage(BaseModel):
    type: Literal["run.event"] = "run.event"
    run_id: str
    project_id: str
    stage: RunStage
    kind: Literal[
        "status",
        "codex",
        "command",
        "tts",
        "videogen",
        "concept",
        "mcp",
        "blender",
        "download",
        "edit",
        "avatar",
        "align",
        "render",
        "qc",
        "upload",
        "log",
        "error",
    ] = "log"
    title: str = ""
    detail: str = ""
    progress: float | None = Field(default=None, ge=0.0, le=1.0)
    meta: dict[str, Any] = Field(default_factory=dict)


class RunCompletedMessage(BaseModel):
    type: Literal["run.completed"] = "run.completed"
    run_id: str
    project_id: str
    mode: RunMode = "render"
    codex_thread_id: str | None = None
    agy_conversation_id: str | None = None
    qoder_session_id: str | None = None
    cli_backend: str = "codex"
    model_used: str = ""
    assistant_summary: str = ""
    qc: QCReport | None = None
    artifact_id: str | None = None
    duration_sec: float = 0.0
    storyboard: dict[str, Any] | None = None
    learned_lesson: dict[str, str] | None = None


class RunFailedMessage(BaseModel):
    type: Literal["run.failed"] = "run.failed"
    run_id: str
    project_id: str
    codex_thread_id: str | None = None
    agy_conversation_id: str | None = None
    qoder_session_id: str | None = None
    cli_backend: str = "codex"
    model_used: str = ""
    error: str
    stage: RunStage = "failed"


class RunCancelledMessage(BaseModel):
    type: Literal["run.cancelled"] = "run.cancelled"
    run_id: str
    project_id: str
    reason: str = "Cancelled by operator"


class ServerWelcomeMessage(BaseModel):
    type: Literal["server.welcome"] = "server.welcome"
    server_version: str
    evolution_rules: list[dict[str, Any]] = Field(default_factory=list)


class RunDispatchMessage(BaseModel):
    type: Literal["run.dispatch"] = "run.dispatch"
    run_id: str
    project_id: str
    project_title: str
    paradigm: str = "programmatic_code"
    mode: RunMode = "render"
    prompt: str
    is_followup: bool = False
    resume_checkpoint: bool = False
    codex_thread_id: str | None = None
    agy_conversation_id: str | None = None
    qoder_session_id: str | None = None
    approved_storyboard: dict[str, Any] | None = None
    options: GenerationOptions = Field(default_factory=GenerationOptions)
    provider_credentials: dict[str, str] = Field(default_factory=dict)
    evolution_rules: list[dict[str, Any]] = Field(default_factory=list)
    conversation_context: list[dict[str, str]] = Field(default_factory=list)


class RunCancelCommand(BaseModel):
    type: Literal["run.cancel"] = "run.cancel"
    run_id: str
    reason: str = "Cancelled by operator"


class EvolutionSyncCommand(BaseModel):
    type: Literal["evolution.sync"] = "evolution.sync"
    rules: list[dict[str, Any]] = Field(default_factory=list)


class AssetJobDispatchCommand(BaseModel):
    type: Literal["asset.job"] = "asset.job"
    job_id: str
    asset_id: str
    action: Literal[
        "sync_catalog",
        "ingest_upload",
        "extract_from_project",
        "generate_studio_backdrop",
        "generate_3d_asset",
        "delete_asset",
    ]
    category: str = ""
    name: str = ""
    params: dict[str, Any] = Field(default_factory=dict)
    provider_credentials: dict[str, str] = Field(default_factory=dict)


class AssetJobEventMessage(BaseModel):
    type: Literal["asset.job.event"] = "asset.job.event"
    job_id: str
    asset_id: str
    stage: str = "processing"
    title: str = ""
    detail: str = ""
    progress: float | None = Field(default=None, ge=0.0, le=1.0)


class AssetJobResultMessage(BaseModel):
    type: Literal["asset.job.result"] = "asset.job.result"
    job_id: str
    asset_id: str
    ok: bool = True
    status: Literal["ready", "failed", "deleted"] = "ready"
    error: str = ""
    asset_meta: dict[str, Any] = Field(default_factory=dict)


class AssetInspectProjectCommand(BaseModel):
    type: Literal["asset.inspect_project"] = "asset.inspect_project"
    request_id: str
    project_id: str


class AssetInspectProjectResultMessage(BaseModel):
    type: Literal["asset.inspect_result"] = "asset.inspect_result"
    request_id: str
    project_id: str
    ok: bool = True
    error: str = ""
    collections: list[str] = Field(default_factory=list)
    objects: list[dict[str, Any]] = Field(default_factory=list)
    armatures: list[str] = Field(default_factory=list)
