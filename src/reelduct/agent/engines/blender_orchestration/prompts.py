"""Prompts for Blender 5.3 3D MCP / Agent Orchestration (Stage 1 Blueprint & Stage 2 Execution)."""
from __future__ import annotations

import json
from typing import Any

from reelduct.core.models import ASPECT_RATIOS, GenerationOptions
from reelduct.core.protocol import RunDispatchMessage

STYLE_GUIDES: dict[str, str] = {
    "stylized_3d": "皮克斯/柔和风格化 3D 动画：圆润倒角造型、温暖明亮高定棚拍或微缩生态光影、富有表现力的角色眼睛/表情与生动肢体语言。",
    "mecha_scifi": "科幻机甲与精密工业 3D：多部件机械装甲、液压关节与发光能源核心、冷暖电影对比布光、硬表面 PBR 金属与涂装质感。",
    "product_arch": "工业产品与建筑微缩展示：极简高定布景、精准比例与质感材质（磨砂金属/玻璃/木纹）、丝滑轨道环绕与特写分解运镜。",
    "lowpoly_explainer": "风格化低多边形 3D 科普动画：明快色彩分区、清晰的 3D 空间演示沙盘与角色引导、直观生动的可视化空间叙事。",
}


def _format_referenced_assets_block(referenced_assets: list[dict[str, Any]] | None, *, execution: bool) -> str:
    if not referenced_assets:
        return ""
    lines = []
    for a in referenced_assets:
        lines.append(
            f"- `{a.get('id')}`（{a.get('name')} · 分类 `{a.get('category')}` · 格式 `.{a.get('file_format')}`）"
            + (f"：{a.get('summary')}" if a.get("summary") else "")
        )
    if execution:
        return (
            "\n## 导演指定的资产库复用资产（⚠️ 必须优先加载复用，严禁推倒重做！）\n"
            + "\n".join(lines)
            + "\n- 在构建场景/角色时，请**直接调用 `blender_load_library_asset(asset_id=\"<id>\", location_json=..., rotation_z_deg=..., scale=...)`** 将以上资产载入 Blender 场景（载入后再围绕它们做机位构图、补光与动画表演），不要从零用原始几何体重建已提供的角色、场景、道具或 HDRI！\n"
        )
    return (
        "\n## 导演指定的资产库复用资产\n"
        + "\n".join(lines)
        + "\n- 本次 3D 蓝图与分镜请直接围绕以上已有可复用资产进行调度、灯光与运镜设计（无需在角色/场景拆解中从零重复造轮子）。\n"
    )


def build_blender_blueprint_prompt(
    dispatch: RunDispatchMessage,
    *,
    evolution_section: str,
    existing_storyboard: dict[str, Any] | None = None,
    referenced_assets: list[dict[str, Any]] | None = None,
) -> str:
    opts: GenerationOptions = dispatch.options
    spec = ASPECT_RATIOS.get(opts.aspect_ratio, ASPECT_RATIOS["16:9"])
    style_desc = STYLE_GUIDES.get(opts.blender_style, STYLE_GUIDES["stylized_3d"])

    existing_block = ""
    if existing_storyboard and isinstance(existing_storyboard.get("scenes"), list):
        existing_block = (
            "\n## 当前已有的 3D 蓝图草稿（请在此基础上按导演的新要求修订）\n"
            f"```json\n{json.dumps(existing_storyboard, ensure_ascii=False, indent=2)[:4000]}\n```\n"
        )

    history_block = ""
    if dispatch.conversation_context:
        lines = [f"- {m.get('role', 'user')}: {str(m.get('content', ''))[:300]}" for m in dispatch.conversation_context[-6:]]
        history_block = "\n## 最近对话背景\n" + "\n".join(lines) + "\n"
    ref_assets_block = _format_referenced_assets_block(referenced_assets, execution=False)

    return f"""你是 Reelduct 的 **3D 总导演与技术美术总监**。
当前处于 **【阶段 1：3D 制片蓝图与分镜策划（等待导演审批）】**——**本阶段严禁调用渲染、生图或编写 `.blend` 文件**，只需将完整、可审阅的 3D 制片蓝图写入当前工作区的 `storyboard.json`！

## 导演创作需求
{dispatch.prompt}
{ref_assets_block}{history_block}{existing_block}
## 3D 制片规格
- 目标画幅：{spec.ratio}（{spec.label}）
- 3D 视觉风格（{opts.blender_style}）：{style_desc}
- 渲染引擎：Blender 5.3.1 ({opts.blender_render_engine}, 画质档位 {opts.blender_quality})
- 配音播音员：{opts.voice}（{opts.language}，本地 Qwen3-TTS Base-bf16 统一声纹锚定）
- 不硬性限定总时长，通常策划 **2~4 个高质感 3D 分镜幕**（每幕 1~2 句精炼自然口语旁白，整片约 10~28 秒，确保 Apple M5 Pro Metal GPU 能高效高质量精渲交付！）

{evolution_section}

## 必须写入 `storyboard.json` 的严格 JSON 结构
请直接创建/覆盖当前工作区的 `storyboard.json`（UTF-8 纯 JSON，不要带注释）：
```json
{{
  "title": "精炼吸引人的 3D 短片中文标题",
  "subtitle": "一句话故事/主题副标题",
  "paradigm": "agent_orchestration",
  "blender_style": "{opts.blender_style}",
  "world_bible": {{
    "visual_style": "详细的 3D 美术风格、材质与色彩体系描述",
    "lighting_mood": "三点布光与环境氛围（如明亮暖阳棚拍 / 科幻青橙对比）",
    "hdri_keywords": "2~3 个英文 Poly Haven HDRI 搜索关键词（如 studio warm indoor）",
    "environment_plan": "主 3D 场景的地面、建筑/微缩布景、前景与背景纵深设计"
  }},
  "concept_assets": [
    {{
      "id": "char_hero",
      "role": "character_turnaround",
      "title": "主角概念三视图",
      "prompt": "详细的英文/中文概念图提示词：front and three-quarter turnaround sheet of ..., neutral clean studio backdrop, stylized 3D character design..."
    }},
    {{
      "id": "env_main",
      "role": "environment_concept",
      "title": "主场景气氛概念图",
      "prompt": "详细的主场景构图、光影、材质与色彩概念图提示词..."
    }}
  ],
  "characters": [
    {{
      "name": "主角名称（中英文）",
      "parts_breakdown": "头部/躯干/四肢/关节/发光 visor 或配饰等模块化部件拆解",
      "rig_type": "articulated_joints（刚性关节绑定，零穿模）或 rigify_humanoid",
      "materials": "核心 PBR 材质配色（如陶瓷白+钴蓝+哑光钛灰+青色发光眼）"
    }}
  ],
  "scenes": [
    {{
      "id": "scene_01",
      "title": "第 1 幕标题",
      "narration": "自然流畅、富有感染力的中文口语旁白（25~45 字，将由本地 Qwen3-TTS 朗读并驱动帧长与口型/呼吸灯）",
      "camera_motion": "具体摄像机机位与运镜轨迹（如 40mm 广角低机位缓推并环绕 25°）",
      "character_action": "角色骨骼动作表演描述（如抬头挥手、身体微微前倾、核心随语音脉动）",
      "visual_plan": "该幕 3D 场景变化、灯光重点与视觉构图亮点",
      "voice": "{opts.voice}",
      "language": "{opts.language}",
      "pauseAfterSec": 0.35
    }}
  ]
}}
```

完成后请在最终回复中用简洁中文向导演总结本版 3D 世界观、角色骨骼方案与分镜看点，提醒导演审阅审批后启动 Blender 5.3 自动建模、绑骨与渲染。
"""


def build_blender_execution_prompt(
    dispatch: RunDispatchMessage,
    *,
    evolution_section: str,
    resolved_concept_source: str,
    is_iterate_existing_blend: bool,
    width: int,
    height: int,
    fps: int,
    render_samples: int,
    referenced_assets: list[dict[str, Any]] | None = None,
) -> str:
    opts: GenerationOptions = dispatch.options
    style_desc = STYLE_GUIDES.get(opts.blender_style, STYLE_GUIDES["stylized_3d"])

    if resolved_concept_source == "codex_native":
        concept_instruction = (
            "**概念参考图通道：Codex CLI 原生 `image_generation`**。\n"
            "- 请直接调用你内置的 `image_generation` 工具，按 `storyboard.json` 中的 `concept_assets` 生成 1~2 张高质量概念参考图（主角三视图 + 主场景气氛图）；\n"
            "- 生成后请把图片复制或保存到当前工作区 `concepts/<asset_id>.png`（例如 `concepts/char_hero.png`）归档，并在 3D 建模时严格对照这些参考图的造型、配色与构图！"
        )
    elif resolved_concept_source == "token_plan":
        concept_instruction = (
            f"**概念参考图通道：MCP 工具 `generate_concept_image`（{opts.image_model}）**。\n"
            "- 请调用 MCP 工具 `generate_concept_image(asset_id=..., prompt=..., aspect_ratio=...)` 生成 `concept_assets` 概念参考图；\n"
            "- 该工具会自动落盘 `concepts/<asset_id>.png` 并将图片直接返回给你进行视觉参考！"
        )
    else:
        concept_instruction = (
            "**概念参考图通道：跳过（直接按已审批 3D 蓝图进入建模与视觉预览自检）**。"
        )

    iterate_note = ""
    if is_iterate_existing_blend:
        iterate_note = f"""
## ⚠️ 本次为「增量局部迭代模式」
当前 Blender Worker 已经自动加载了上一版本的 `scene.blend`（含已有建模、骨骼与动画）！
- 请先调用 `blender_inspect_scene()` 查看已有物体、材质与动作；
- **严格基于导演的新迭代指令做精准增量修改**（保留未要求改动的好资产，不要无故 `rk.clear_scene()` 推倒重来！）；
- 修改完成后务必通过 `blender_render_preview` / `blender_render_contact_sheet` 视觉复核，再调用 `blender_render_and_compose` 输出新版本成片！

### 导演本轮修改指令
{dispatch.prompt}
"""

    return f"""你是 Reelduct 的 **Blender 5.3 3D 总导演与首席技术美术**。
已为你启动常驻无头 **Blender 5.3.1 (Apple M5 Pro Metal GPU)** 并挂载 **`reelduct_blender` MCP 工具集**！

请先阅读当前工作区的 `skills/SKILL.md`（总导演路由 SOP）与 `skills/references/blender53_api.md`，并按需查阅其余 4 份专家手册（`concept_match_and_qa.md`、`modeling_hard_surface_and_gn.md`、`materials_lighting_cinematography.md`、`modeling_rigging_animation.md`），严格执行 **5 阶段闭环、三层级建模（轮廓→面板折线→实例化细节）与视觉自检 QA 门禁**！

## 制片技术参数
- 渲染分辨率：**{width}×{height}**，帧率：**{fps} fps**
- 渲染引擎：**{opts.blender_render_engine}**（采样 `{render_samples}` spp，Apple M5 Pro Metal GPU + OIDN 降噪）
- 3D 风格（{opts.blender_style}）：{style_desc}
- 字幕烧录：{"开启（画面底部预留 14% 安全区！）" if opts.enable_subtitles else "关闭"}
- {concept_instruction}
{_format_referenced_assets_block(referenced_assets, execution=True)}{iterate_note}
{evolution_section}

## 必须完成的交付检查清单
1. 调用 `get_production_blueprint()` 读取已锁定的 `storyboard.json`。
2. 逐幕调用 `synthesize_narration(...)` 用本地 `Qwen3-TTS Base-bf16` 生成语音，拿到每幕精确 `start_frame..end_frame` 与 `envelope_path`（如果是纯画面迭代且未改旁白，可复用已有 `audio_manifest.json`）。
3. 按上述概念图通道完成概念参考图定妆（迭代模式已有概念图可跳过）。
4. 通过 `polyhaven_search` / `polyhaven_download`（可选）与 `blender_exec_python(...)` 构建精致 3D 场景与多部件角色，存盘 `v02_modeled`，并**必须调用 `blender_render_preview(...)` 看图自检**，发现穿模、浮空、背光或比例问题必须先修再继续！
5. 通过 `blender_exec_python(...)` 构建清晰骨骼 `Armature`（存盘 `v03_rigged`）与分幕关键帧动画 + 音频包络口型/发光驱动 + 多机位运镜（存盘 `v04_animated`），并**必须调用 `blender_render_contact_sheet()` 检查 6 宫格关键帧动作图**！
6. 最后调用 `blender_render_and_compose(frame_start=1, frame_end=<total_frames>, burn_subtitles={"True" if opts.enable_subtitles else "False"})` 完成 Metal GPU 全片渲染、FFmpeg 音画封装与 QC 门禁！

请立即开始按步骤推进，并在最终回复中用清晰中文汇报成片制作成果。
"""
