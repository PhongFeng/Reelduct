"""Core domain types shared by the cloud control plane and compute node agents."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator


AspectRatio = Literal["16:9", "9:16", "3:4"]
CliBackend = str
ReasoningEffort = Literal["low", "medium", "high"]
VideoProvider = Literal["qoder_agent", "direct_api"]
NativeVideoModel = Literal["happywan", "happywan_prime", "wan", "wan_prime"]
VideoResolutionTier = Literal["720P", "1080P"]
NativeAudioMode = Literal["native_audio", "tts_voiceover", "silent"]
BlenderStyle = Literal["stylized_3d", "mecha_scifi", "product_arch", "lowpoly_explainer"]
ConceptImageSource = Literal["auto", "codex_native", "token_plan", "skip"]
ImageModel = Literal["qwen-image-3.0-pro", "wan2.7-image-pro"]
BlenderRenderEngine = Literal["CYCLES", "EEVEE"]
BlenderQuality = Literal["preview", "standard", "cinema"]
EditGoalPreset = Literal["auto_enhance", "social_reframe", "highlight_cut", "dub_and_subtitle", "clean_watermark"]
ColorGradePreset = Literal["none", "natural_clean", "warm_cinema", "cool_tech", "vivid_commercial"]
EditAudioMode = Literal["enhance_original", "keep_original", "dub_replace", "voiceover_duck"]
SubtitleStyle = Literal["none", "clean_zh", "viral_bold", "bilingual"]
DigitalHumanSceneTemplate = str
DigitalHumanFraming = Literal["half_body", "close_up", "dynamic_multicam"]
DigitalHumanGender = Literal["female", "male", "neutral"]
AvatarType = Literal["vrm_virtual", "custom_upload", "gnm_legacy"]
DigitalHumanBackdropMode = Literal["ai_virtual_studio", "full_3d"]
DigitalHumanMode = Literal["speech", "dance"]
DanceStageTemplate = Literal["cyber_neon_stage", "golden_cabaret_stage", "kpop_white_cyc", "custom_3d"]
DanceCameraMode = Literal["beat_auto", "orbit_full", "front_idol", "vmd_camera"]
AssetCategory = Literal["avatar", "character_3d", "studio_backdrop", "scene_3d", "prop", "hdri", "motion"]
AssetSource = Literal["builtin", "upload", "extracted", "ai_generated"]
AssetStatus = Literal["processing", "ready", "failed"]
AssetImageSource = Literal["auto", "token_plan", "codex_native"]
RunMode = Literal["script", "render"]
RunStatus = Literal["queued", "running", "succeeded", "failed", "cancelled"]
RunStage = Literal[
    "queued",
    "preparing",
    "downloading",
    "analyzing",
    "scripting",
    "avatar",
    "aligning",
    "baking",
    "concept",
    "modeling",
    "rigging",
    "animation",
    "editing",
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


class NativeVideoModelSpec(BaseModel):
    id: NativeVideoModel
    label: str
    family: Literal["happywan", "wan"]
    qoder_model_id: str
    dashscope_model_id: str
    max_duration_sec: int
    description: str


NATIVE_VIDEO_MODELS: list[NativeVideoModelSpec] = [
    NativeVideoModelSpec(
        id="happywan",
        label="HappyWan · 旗舰全能音画",
        family="happywan",
        qoder_model_id="video_happywan",
        dashscope_model_id="happywan",
        max_duration_sec=45,
        description="原生音画同步与多镜头叙事表现优异，支持长镜头直出",
    ),
    NativeVideoModelSpec(
        id="happywan_prime",
        label="HappyWan Prime · 精修电影版",
        family="happywan",
        qoder_model_id="video_happywan_prime",
        dashscope_model_id="happywan-prime",
        max_duration_sec=45,
        description="更高画质保真与复杂镜头一致性，适合高质感广告与品牌短片",
    ),
    NativeVideoModelSpec(
        id="wan",
        label="Wan 3.0 · 通用均衡版",
        family="wan",
        qoder_model_id="video_wan",
        dashscope_model_id="wan3.0-video",
        max_duration_sec=30,
        description="通义万相 3.0 主力文生/图生视频模型，均衡高效",
    ),
    NativeVideoModelSpec(
        id="wan_prime",
        label="Wan 3.0 Prime · 高清增强版",
        family="wan",
        qoder_model_id="video_wan_prime",
        dashscope_model_id="wan3.0-video-prime",
        max_duration_sec=30,
        description="通义万相 3.0 高精版本，光影与细节表现更扎实",
    ),
]

NATIVE_VIDEO_MODEL_BY_ID: dict[str, NativeVideoModelSpec] = {m.id: m for m in NATIVE_VIDEO_MODELS}


class DirectApiPreset(BaseModel):
    id: str
    label: str
    base_url: str
    description: str


DIRECT_API_PRESETS: list[DirectApiPreset] = [
    DirectApiPreset(
        id="token_plan_cn",
        label="阿里云百炼 Token Plan（北京）",
        base_url="https://token-plan.cn-beijing.maas.aliyuncs.com/api/v1",
        description="使用 Token Plan 专属 sk-sp- API Key，消耗套餐 Credits",
    ),
    DirectApiPreset(
        id="dashscope_cn",
        label="阿里云百炼标准 API（北京）",
        base_url="https://dashscope.aliyuncs.com/api/v1",
        description="使用阿里云百炼按量付费 DashScope API Key",
    ),
    DirectApiPreset(
        id="custom",
        label="自定义兼容端点",
        base_url="",
        description="填写自定义业务空间或兼容 DashScope 异步视频合成接口的 Base URL",
    ),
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


class DownloaderPluginInfo(BaseModel):
    id: str
    label: str
    available: bool = False
    version: str = ""
    supported_hint: str = ""
    protocols: list[str] = Field(default_factory=list)
    hint: str = ""


class DigitalHumanAvatarInfo(BaseModel):
    id: str
    name: str
    gender: DigitalHumanGender = "female"
    avatar_type: AvatarType = "vrm_virtual"
    rig_profile: str = "vrm"
    style_summary: str = ""
    default_voice: str = "Serena"
    outfit: str = "smart_casual"
    gnm_backed: bool = False
    has_preview: bool = False
    created_at: str = ""

    @field_validator("avatar_type", mode="before")
    @classmethod
    def _coerce_legacy_avatar_type(cls, v: Any) -> str:
        s = str(v or "").strip()
        if s in ("vrm_virtual", "custom_upload", "gnm_legacy"):
            return s
        return "vrm_virtual"


class AssetItem(BaseModel):
    id: str
    name: str
    category: AssetCategory
    source: AssetSource = "builtin"
    status: AssetStatus = "ready"
    summary: str = ""
    tags: list[str] = Field(default_factory=list)
    compatible_paradigms: list[str] = Field(default_factory=list)
    rig_profile: str = ""
    gender: str = ""
    default_voice: str = ""
    file_format: str = ""
    file_size_bytes: int = 0
    source_project_id: str = ""
    node_id: str = ""
    has_thumb: bool = False
    thumb_url: str | None = None
    meta: dict[str, Any] = Field(default_factory=dict)
    error: str = ""
    created_at: str = ""
    updated_at: str = ""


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
    # Native multimodal generation options
    video_provider: VideoProvider = "qoder_agent"
    video_model: NativeVideoModel = "happywan"
    video_resolution: VideoResolutionTier = "720P"
    native_audio_mode: NativeAudioMode = "native_audio"
    direct_api_model_override: str = ""
    # Blender 3D MCP / Agent orchestration options
    blender_style: BlenderStyle = "stylized_3d"
    concept_image_source: ConceptImageSource = "auto"
    image_model: ImageModel = "qwen-image-3.0-pro"
    blender_render_engine: BlenderRenderEngine = "CYCLES"
    blender_quality: BlenderQuality = "standard"
    enable_subtitles: bool = True
    reference_asset_ids: list[str] = Field(default_factory=list)
    # Video editing & enhancement options
    source_url: str = ""
    source_upload_id: str = ""
    source_filename: str = ""
    downloader_plugin: str = "auto"
    edit_goal_preset: EditGoalPreset = "auto_enhance"
    color_grade_preset: ColorGradePreset = "natural_clean"
    enable_denoise: bool = False
    enable_stabilize: bool = False
    auto_remove_silence: bool = False
    edit_audio_mode: EditAudioMode = "enhance_original"
    subtitle_style: SubtitleStyle = "clean_zh"
    # Digital human & virtual avatar driven generation options
    avatar_type: AvatarType = "vrm_virtual"
    avatar_id: str = "vroid_sakura"
    avatar_upload_id: str = ""
    avatar_upload_filename: str = ""
    avatar_create_prompt: str = ""
    avatar_gender: DigitalHumanGender = "female"
    avatar_outfit: str = "smart_casual"
    dh_scene_template: DigitalHumanSceneTemplate = "tech_studio"
    dh_backdrop_mode: DigitalHumanBackdropMode = "ai_virtual_studio"
    dh_scene_prompt: str = ""
    dh_framing: DigitalHumanFraming = "half_body"
    dh_render_engine: BlenderRenderEngine = "EEVEE"
    dh_quality: BlenderQuality = "standard"
    dh_speech_speed: float = 1.0
    # Digital human Dance MV options (Plan A + C)
    dh_mode: DigitalHumanMode = "speech"
    dance_motion_id: str = ""
    dance_stage_template: DanceStageTemplate = "cyber_neon_stage"
    dance_camera_mode: DanceCameraMode = "beat_auto"
    dance_enable_physics: bool = True
    dance_bgm_upload_id: str = ""
    dance_bgm_filename: str = ""
    dance_bgm_url: str = ""
    dance_max_duration_sec: float = 15.0
    # Recovery / checkpoint continuation flag
    resume_checkpoint: bool = False

    @field_validator("avatar_type", mode="before")
    @classmethod
    def _coerce_legacy_opts_avatar_type(cls, v: Any) -> str:
        s = str(v or "").strip()
        if s in ("vrm_virtual", "custom_upload", "gnm_legacy"):
            return s
        return "vrm_virtual"


class NodeCapabilities(BaseModel):
    hostname: str = ""
    platform: str = ""
    chip: str = ""
    memory_gb: float = 0.0
    paradigms: list[str] = Field(default_factory=lambda: ["programmatic_code"])
    codex_available: bool = False
    codex_version: str = ""
    codex_default_model: str = ""
    codex_image_gen_available: bool = False
    agy_available: bool = False
    agy_authenticated: bool = False
    agy_version: str = ""
    qoder_available: bool = False
    qoder_authenticated: bool = False
    qoder_version: str = ""
    qoder_videogen_available: bool = False
    qoder_videogen_supports_model_arg: bool = False
    direct_video_api_configured: bool = False
    cli_backends: list[CliBackendInfo] = Field(default_factory=list)
    orchestrator_clis: list[CliBackendInfo] = Field(default_factory=list)
    blender_available: bool = False
    blender_version: str = ""
    blender_metal_ready: bool = False
    mcp_server_ready: bool = False
    asset3d_provider_configured: bool = False
    yt_dlp_available: bool = False
    yt_dlp_version: str = ""
    whisper_available: bool = False
    video_edit_mcp_ready: bool = False
    downloader_plugins: list[DownloaderPluginInfo] = Field(default_factory=list)
    gnm_ready: bool = False
    gnm_models: list[str] = Field(default_factory=list)
    vrm_addon_ready: bool = False
    virtual_studio_backdrops: list[str] = Field(default_factory=list)
    digital_human_mcp_ready: bool = False
    avatars: list[DigitalHumanAvatarInfo] = Field(default_factory=list)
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
