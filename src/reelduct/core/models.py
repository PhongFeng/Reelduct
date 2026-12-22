"""Core domain types shared by the cloud control plane and compute node agents."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


AspectRatio = Literal["16:9", "9:16", "3:4"]
CliBackend = Literal["codex", "antigravity"]
ReasoningEffort = Literal["low", "medium", "high"]
RunMode = Literal["script", "render"]
RunStatus = Literal["queued", "running", "succeeded", "failed", "cancelled"]
RunStage = Literal[
    "queued",
    "preparing",
    "scripting",
    "codex",
    "tts",
    "rendering",
    "qc",
    "uploading",
    "done",
    "failed",
    "cancelled",
]


class AspectRatioSpec(BaseModel):
    ratio: AspectRatio
    width: int
    height: int
    label: str


ASPECT_RATIOS: dict[AspectRatio, AspectRatioSpec] = {
    "16:9": AspectRatioSpec(ratio="16:9", width=1920, height=1080, label="横屏 16:9 (1080p)"),
    "9:16": AspectRatioSpec(ratio="9:16", width=1080, height=1920, label="竖屏 9:16 (短视频)"),
    "3:4": AspectRatioSpec(ratio="3:4", width=1080, height=1440, label="图文 3:4 (信息流)"),
}


class VoicePreset(BaseModel):
    id: str
    label: str
    language: str
    gender: str
    description: str


QWEN3_VOICES: list[VoicePreset] = [
    VoicePreset(id="Vivian", label="Vivian · 明亮清脆女声", language="Chinese", gender="female", description="清晰干练，适合科技产品 Demo 与快节奏科普"),
    VoicePreset(id="Serena", label="Serena · 温暖柔和女声", language="Chinese", gender="female", description="自然亲和，适合品牌叙事与知识讲解"),
    VoicePreset(id="Uncle_Fu", label="Uncle_Fu · 沉稳醇厚男声", language="Chinese", gender="male", description="稳重有说服力，适合深度解析与行业报告"),
    VoicePreset(id="Dylan", label="Dylan · 北京腔自然男声", language="Chinese", gender="male", description="接地气、口语感强，适合故事化科普"),
    VoicePreset(id="Eric", label="Eric · 四川特色男声", language="Chinese", gender="male", description="轻松有趣，适合差异化创意口播"),
    VoicePreset(id="Ryan", label="Ryan · 动感英文男声", language="English", gender="male", description="节奏感强，适合英文产品发布与国际演示"),
    VoicePreset(id="Aiden", label="Aiden · 清朗英文男声", language="English", gender="male", description="清晰现代，适合技术教程与文档演示"),
    VoicePreset(id="Ono_Anna", label="Ono_Anna · 日语女声", language="Japanese", gender="female", description="自然流畅日语解说"),
    VoicePreset(id="Sohee", label="Sohee · 韩语女声", language="Korean", gender="female", description="清晰温暖韩语解说"),
]


class CliModelOption(BaseModel):
    id: str
    label: str


class CliBackendInfo(BaseModel):
    id: CliBackend
    label: str
    available: bool = False
    authenticated: bool = False
    version: str = ""
    default_model: str = ""
    models: list[CliModelOption] = Field(default_factory=list)
    hint: str = ""


class GenerationOptions(BaseModel):
    aspect_ratio: AspectRatio = "16:9"
    fps: int = 30
    voice: str = "Vivian"
    language: str = "Chinese"
    voice_instruct: str = "清晰自然、节奏明快且有重点强调的科技解说语气"
    target_duration_sec: int | None = None
    style_hint: str = ""
    cli_backend: CliBackend = "codex"
    model: str = ""
    reasoning_effort: ReasoningEffort = "medium"


class NodeCapabilities(BaseModel):
    hostname: str = ""
    platform: str = ""
    chip: str = ""
    memory_gb: float = 0.0
    paradigms: list[str] = Field(default_factory=lambda: ["programmatic_code"])
    codex_available: bool = False
    codex_version: str = ""
    codex_default_model: str = ""
    agy_available: bool = False
    agy_authenticated: bool = False
    agy_version: str = ""
    cli_backends: list[CliBackendInfo] = Field(default_factory=list)
    tts_available: bool = False
    tts_model: str = ""
    remotion_ready: bool = False
    ffmpeg_available: bool = False
    voices: list[str] = Field(default_factory=list)


class ComputeNodeInfo(BaseModel):
    node_id: str
    name: str
    online: bool = False
    busy_run_id: str | None = None
    last_seen: str | None = None
    capabilities: NodeCapabilities = Field(default_factory=NodeCapabilities)


class EvolutionRule(BaseModel):
    id: str
    category: Literal["visual", "pacing", "engineering", "audio"] = "visual"
    title: str
    instruction: str
    source: Literal["operator", "auto_fix", "system"] = "operator"
    enabled: bool = True
    created_at: str


class QCReport(BaseModel):
    passed: bool
    duration_sec: float = 0.0
    width: int = 0
    height: int = 0
    fps: float = 0.0
    video_codec: str = ""
    pixel_format: str = ""
    audio_codec: str = ""
    audio_sample_rate: int = 0
    file_size_bytes: int = 0
    has_audio: bool = False
    issues: list[str] = Field(default_factory=list)
    extra: dict[str, Any] = Field(default_factory=dict)
