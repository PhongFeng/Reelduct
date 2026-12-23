"""Registry of Reelduct's 5 video production paradigms (active paradigms first)."""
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
        code="agent_orchestration",
        name="MCP / Agent 编排",
        name_en="MCP / Agent Orchestration (Blender 3D)",
        layer="上层编排",
        llm_role="3D 总导演 + 调度中枢",
        pixel_source="Blender 5.3 3D 引擎 + 概念参考图 + 音频驱动",
        strengths="全流程可控、空间与角色跨镜一致、可反复局部精修",
        limitations="链路较长，需要概念定妆与多轮视觉自检把控品质",
        best_for="3D 角色动画短片、机甲/产品演示、风格化叙事与科普大片",
        status="active",
        stack=["Blender 5.3", "Blender MCP", "Agent Skills", "Codex / Antigravity CLI", "Poly Haven", "Qwen3-TTS", "FFmpeg"],
        summary="由总导演 Agent CLI（Codex / Antigravity 及可扩展 MCP CLI）通过标准 Blender MCP 与多角色 3D Skill，全自动编排「剧本蓝图 → 概念参考图 → 3D 建模 → 骨骼绑定与动画 → 视觉自检精修 → Metal GPU 渲染与 Qwen3-TTS 音画成片」。",
    ),
    ParadigmSpec(
        index=4,
        code="video_editing",
        name="视频编辑/增强",
        name_en="Video Editing & Enhancement",
        layer="底层生成",
        llm_role="后期剪辑师 + 视觉增强导演",
        pixel_source="源视频链接 / 本地素材 + 智能剪辑与增强管线",
        strengths="可控性强、易融入实拍与二创工作流、零抽卡保留原片主体",
        limitations="受限于原素材基础画质，极端遮挡与大幅重绘需外挂 V2V 模型",
        best_for="高光精剪、电影调色降噪防抖、横转竖二创、自动字幕与多语种配音",
        status="active",
        stack=["Ghost-Downloader-3", "Codex CLI (6.3-Astra)", "Video Edit MCP", "FFmpeg VideoToolbox", "MLX-Whisper", "Qwen3-TTS"],
        summary="粘贴视频链接（可插拔 Ghost-Downloader-3 高速下载）或上传本地视频，本地视听分析后由 Codex CLI（gpt-6.3-astra）制定可审批剪辑增强蓝图，自动完成精准剪辑、调色防抖降噪、横转竖构图、去水印、字幕与配音二创，并经 Before/After 视觉自检交付。",
    ),
    ParadigmSpec(
        index=5,
        code="digital_human",
        name="数字人/驱动生成",
        name_en="Digital Human & Avatar (GNM + Blender 5.3)",
        layer="垂直专项",
        llm_role="数字人装扮师 + 场景美术 + 表演导演",
        pixel_source="Google GNM Body 3D 数字人 + Blender 5.3 + 语音强对齐驱动",
        strengths="人物身份跨场景高度一致、普通话口型/表情/关键词手势精准同步、角色一次制作持续复用",
        limitations="高度写实毛发与大幅衣褶物理交互受限于实时几何与绑定",
        best_for="知识口播、科技频道主持、产品讲解、品牌宣讲与多语种译制",
        status="active",
        stack=["Google GNM Body", "Blender 5.3", "Codex CLI (6.3-Astra)", "Digital Human MCP", "MLX-Whisper", "Qwen3-TTS", "FFmpeg"],
        summary="基于 Google GNM Body v4 与 Blender 5.3，由算力节点 Codex CLI 构建可跨场景复用的 3D 数字人角色与演播室/定制场景；以本地 Qwen3-TTS 实际语音为统一时间轴，经 mlx-whisper + pypinyin 对齐精准驱动 15 种中文口型、8 种表情、自然眨眼视线、20+ 关键词锚点手势与多机位运镜成片。",
    ),
]

PARADIGM_BY_CODE: dict[str, ParadigmSpec] = {p.code: p for p in PARADIGMS}


def get_paradigm(code: str) -> ParadigmSpec | None:
    return PARADIGM_BY_CODE.get(code)
