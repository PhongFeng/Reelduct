"""Registry of Reelduct's 6 video production paradigms (active paradigm first)."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class ParadigmSpec(BaseModel):
    index: int
    code: str
    name: str
    name_en: str
    layer: str
    llm_role: str
    pixel_source: str
    strengths: str
    limitations: str
    best_for: str
    status: Literal["active", "planned"]
    stack: list[str] = Field(default_factory=list)
    summary: str = ""


PARADIGMS: list[ParadigmSpec] = [
    ParadigmSpec(
        index=1,
        code="programmatic_code",
        name="代码程序化视频",
        name_en="Programmatic Code Video",
        layer="渲染/表达层",
        llm_role="程序员",
        pixel_source="浏览器 / Python / 3D 引擎",
        strengths="帧级精确、文字图表零幻觉、易修改且便宜",
        limitations="做不了写实真人与自然复杂材质",
        best_for="科普动画、产品 Demo、数据/图文视频",
        status="active",
        stack=["Agent CLI", "Remotion", "React", "FFmpeg", "Qwen3-TTS"],
        summary="先由 AI 策划分镜与口语脚本，审批确认后以程序化动画、动态数据图表与语音驱动帧长精准成片，支持多轮自然语言局部迭代。",
    ),
    ParadigmSpec(
        index=2,
        code="native_multimodal",
        name="原生多模态生成",
        name_en="Native Multimodal Generation",
        layer="底层生成",
        llm_role="画笔（端到端）",
        pixel_source="DiT / 自回归潜空间解码",
        strengths="写实度与想象力上限高，音画同步",
        limitations="有抽卡随机性、精确排版弱、算力贵",
        best_for="广告短片、影视概念、创意素材",
        status="active",
        stack=["Qoder CN CLI", "Wan 3.0", "HappyWan", "FFmpeg"],
        summary="由 Qoder 通用大模型先策划影视分镜脚本，导演审阅锁定后通过 Qoder Agent（Token Plan）或百炼 API Key 直连驱动 Wan / HappyWan 端到端音画成片。",
    ),
    ParadigmSpec(
        index=3,
        code="world_model",
        name="世界模型",
        name_en="World Models",
        layer="底层生成",
        llm_role="物理仿真引擎",
        pixel_source="实时视频流 / 3D 空间表达",
        strengths="物理规律、空间持久性、实时可交互",
        limitations="算力开销大、长程保真仍在演进",
        best_for="游戏原型、具身智能训练、交互体验",
        status="planned",
        stack=["Interactive World Simulator", "3DGS / Neural Physics"],
        summary="具备物理一致性与空间持久性的实时交互仿真引擎，服务于三维空间叙事与交互原型。",
    ),
    ParadigmSpec(
        index=4,
        code="video_editing",
        name="视频编辑/增强",
        name_en="Video Editing & Enhancement",
        layer="底层生成",
        llm_role="后期特效师",
        pixel_source="V2V 条件重生成",
        strengths="可控性强、易融入现有实拍工作流",
        limitations="依赖高质量原素材、极端遮挡易穿帮",
        best_for="影视后期、重打光、去杂物、二创",
        status="planned",
        stack=["V2V Relighting", "Inpainting", "Super-Resolution"],
        summary="面向实拍素材的条件化重绘、重打光、去杂物与画质增强后期管线。",
    ),
    ParadigmSpec(
        index=5,
        code="agent_orchestration",
        name="MCP / Agent 编排",
        name_en="MCP / Agent Orchestration",
        layer="上层编排",
        llm_role="导演 + 调度中枢",
        pixel_source="混合调度上述工具 + 剪辑器",
        strengths="能稳定交付完整长视频、兼顾质量与成本",
        limitations="链路长，依赖工作流设计与工具稳定性",
        best_for="批量化内容生产、端到端自动成片",
        status="planned",
        stack=["Multi-Engine Router", "Timeline Composer", "MCP Tools"],
        summary="上层导演与调度中枢，自动编排多种生成引擎与非线性剪辑器交付完整长视频。",
    ),
    ParadigmSpec(
        index=6,
        code="digital_human",
        name="数字人/驱动生成",
        name_en="Digital Human & Avatar",
        layer="垂直专项",
        llm_role="表演驱动器",
        pixel_source="身份锁定 + 音画/姿态驱动",
        strengths="口型自然、人物高度一致、制作门槛低",
        limitations="场景与运镜相对受限",
        best_for="口播、带货、新闻播报、多语种译制",
        status="planned",
        stack=["Audio-Driven LipSync", "Identity-Locked Avatar", "Qwen3-TTS"],
        summary="人物身份高度一致的音画与姿态驱动引擎，服务于知识口播、产品讲解与多语种译制。",
    ),
]

PARADIGM_BY_CODE: dict[str, ParadigmSpec] = {p.code: p for p in PARADIGMS}


def get_paradigm(code: str) -> ParadigmSpec | None:
    return PARADIGM_BY_CODE.get(code)
