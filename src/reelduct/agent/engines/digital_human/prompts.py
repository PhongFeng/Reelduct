"""Prompt builders for Paradigm 5: Digital Human & Avatar Driven Generation (GNM + Blender 5.3 + Codex CLI)."""
from __future__ import annotations

import json
from typing import Any

from reelduct.agent.engines.digital_human.mandarin_aligner import SUPPORTED_CAMERAS, SUPPORTED_GESTURES
from reelduct.core.protocol import RunDispatchMessage

SCENE_TEMPLATE_DESC: dict[str, str] = {
    "tech_studio": "科技感现代演播室（深浅对比柔和空间、带一块可展示中文重点图文大屏 display_01、渐变灯带与柔和景深背景）",
    "warm_office": "温暖明亮的现代书房/工作室（木质书架、绿植、暖调台灯与柔光落地窗、可配展示白板/显示器 display_01）",
    "minimal_stage": "极简高端品牌发布会舞台（柔和弧形浅色/渐变背景墙、精致地台、主视觉大屏 display_01 与三点电影人像布光）",
    "custom": "用户自由定制 3D 场景（按 dh_scene_prompt 描述现场搭建）",
}


def build_digital_human_blueprint_prompt(
    dispatch: RunDispatchMessage,
    *,
    existing_avatars: list[dict[str, Any]],
    evolution_section: str = "",
    existing_storyboard: dict[str, Any] | None = None,
) -> str:
    opts = dispatch.options
    avatar_exists = any(a.get("id") == opts.avatar_id for a in existing_avatars)
    avatar_note = (
        f"复用已入库角色 `{opts.avatar_id}`（无需重做外貌）"
        if (avatar_exists and not opts.avatar_create_prompt.strip())
        else f"将在 Stage 2 基于 Google GNM Body 首次打造并入库新数字人 `{opts.avatar_id}`（性别={opts.avatar_gender}，服饰={opts.avatar_outfit}，定制描述={opts.avatar_create_prompt or '大方得体的现代科技节目主理人'}）"
    )
    scene_desc = (
        opts.dh_scene_prompt.strip()
        if opts.dh_scene_template == "custom" and opts.dh_scene_prompt.strip()
        else SCENE_TEMPLATE_DESC.get(opts.dh_scene_template, SCENE_TEMPLATE_DESC["tech_studio"])
    )

    prior_block = ""
    if existing_storyboard:
        prior_block = (
            "\n## 当前已有数字人表演蓝图（请在保留核心意图基础上按新指令修订）\n"
            f"```json\n{json.dumps(existing_storyboard, ensure_ascii=False, indent=2)}\n```\n"
        )

    history_lines = []
    for m in dispatch.conversation_context[-6:]:
        role = "用户" if m.get("role") == "user" else "导演"
        history_lines.append(f"- {role}: {str(m.get('content') or '')[:260]}")
    history_block = ("\n## 最近对话上下文\n" + "\n".join(history_lines) + "\n") if history_lines else ""

    return f"""你是 Reelduct 的首席数字人表演与虚拟演播室导演。
请根据用户需求，规划一份**可直接审阅与逐句修改的数字人表演协议蓝图**，写入当前工作区的 `storyboard.json`。

⚠️ **重要限制**：本阶段为「Stage 1 表演蓝图策划与审批」，**禁止启动 Blender 渲染或合成语音**，仅需规划高质量的中文口播台词、表情、视线、关键词锚点手势、场景与大屏内容并写入 `storyboard.json`。

## 用户口播与表演需求
{dispatch.prompt}

## 当前数字人与场景配置
- 数字人角色：`{opts.avatar_id}` — {avatar_note}
- 声音音色：`{opts.voice}` ({opts.language}) · 风格：{opts.voice_instruct}
- 3D 场景：`{opts.dh_scene_template}` — {scene_desc}
- 景别构图：`{opts.dh_framing}` | 画幅：`{opts.aspect_ratio}` | 渲染：`{opts.dh_render_engine}` ({opts.dh_quality})

## 合法动作白名单 (`actions[].type`)
{", ".join(SUPPORTED_GESTURES)}

## 合法运镜白名单 (`camera`)
{", ".join(SUPPORTED_CAMERAS)}
{prior_block}{history_block}
{evolution_section}

## `storyboard.json` 输出规范（必须严格遵守）
请写入完整合法 JSON 至工作区根目录 `storyboard.json`，同时提供 `performance`（标准数字人协议）与与之同构的 `scenes`（供 Web 制片台编辑）：
```json
{{
  "title": "视频标题",
  "paradigm": "digital_human",
  "character": {{
    "id": "{opts.avatar_id}",
    "name": "林语（示例，可自定义中文艺名）",
    "gender": "{opts.avatar_gender}",
    "outfit": "{opts.avatar_outfit}",
    "style_summary": "简述发型、服装配色与整体气质"
  }},
  "voice": {{
    "id": "{opts.voice}",
    "language": "{opts.language}",
    "speed": {opts.dh_speech_speed},
    "instruct": "{opts.voice_instruct}"
  }},
  "scene": {{
    "template": "{opts.dh_scene_template}",
    "custom_prompt": "{opts.dh_scene_prompt}",
    "lighting": "soft_studio",
    "screen_title": "演播室大屏 display_01 的主标题（8~18字）",
    "screen_bullets": ["大屏核心要点 1", "大屏核心要点 2", "大屏核心要点 3"],
    "props": [{{"id": "display_01", "type": "large_screen"}}]
  }},
  "performance": [
    {{
      "id": "perf_01",
      "title": "开场微笑问候",
      "text": "大家好，欢迎来到今天的科技频道。",
      "narration": "大家好，欢迎来到今天的科技频道。",
      "expression": {{"smile": 0.65, "warm": 0.3}},
      "gaze": "camera",
      "actions": [{{"type": "wave_right_hand", "anchor": "大家好"}}],
      "camera": "medium_shot",
      "visual_plan": "半身演播室机位，微笑挥手问好"
    }}
  ],
  "scenes": [
    {{
      "id": "perf_01",
      "title": "开场微笑问候",
      "text": "大家好，欢迎来到今天的科技频道。",
      "narration": "大家好，欢迎来到今天的科技频道。",
      "expression": {{"smile": 0.65, "warm": 0.3}},
      "gaze": "camera",
      "actions": [{{"type": "wave_right_hand", "anchor": "大家好"}}],
      "camera": "medium_shot",
      "visual_plan": "半身演播室机位，微笑挥手问好"
    }}
  ]
}}
```
要求：
1. `performance` 与 `scenes` 保持完全一致的条目数组（通常 2~5 段自然中文口播，总字数适中自然；若用户直接给出了逐字稿，请原汁原味保留并合理分段！）。
2. 每段 `actions[].anchor` 必须是该段 `text` 中**真实出现的 2~6 字中文关键词**（如 `"大家好"`、`"人工智能"`），以便系统在 Stage 2 按音频毫秒时间戳精准触发手势！
3. `expression` 可使用键：`smile`、`warm`、`serious`、`curious`、`excited`、`brow_up`、`brow_down`（权重 `0.0~0.9`）。
4. 写完 `storyboard.json` 后，用简明中文总结角色设定、场景规划、台词段数与关键手势锚点，等待管理员审批。
"""


def build_digital_human_execution_prompt(
    dispatch: RunDispatchMessage,
    *,
    avatar_exists: bool,
    force_recreate_avatar: bool,
    width: int,
    height: int,
    fps: int,
    render_samples: int,
    evolution_section: str = "",
) -> str:
    opts = dispatch.options
    if avatar_exists and not force_recreate_avatar:
        avatar_instruction = (
            f"数字人资产 `{opts.avatar_id}` 已存在于本地资产库中！**禁止重新构建基础网格**，"
            f"请在初始化场景后直接调用 `dh_load_avatar(avatar_id='{opts.avatar_id}')` 秒级复用该人物，保持跨视频人物外观 100% 一致！"
        )
    else:
        avatar_instruction = (
            f"数字人资产 `{opts.avatar_id}` 尚未入库（或用户要求新建定制角色）。请严格按 `skills/SKILL.md` 执行：\n"
            f"  1) `rk.clear_scene()` + `rk.setup_scene(width={width}, height={height}, fps={fps}, engine='{opts.dh_render_engine}', samples={render_samples})`\n"
            f"  2) 调用 `dh_gnm_create_base_avatar(avatar_id='{opts.avatar_id}', gender='{opts.avatar_gender}', seed=42)` 生成 37,105 顶点 Google GNM Body 基底、64 关节骨架与 24 个口型/表情形态键；\n"
            f"  3) 调用 `dh_exec_python` 为其打造精致发型/眉睫（绑定到 `head` 骨骼）与零穿模绑骨职业服饰（推荐按 `references/gnm_avatar_and_performance.md` 复制躯干壳层法 + `SOLIDIFY` 外扩，并全部放进 `Avatar_{opts.avatar_id}` 集合！定制要求：{opts.avatar_create_prompt or opts.avatar_outfit}）；\n"
            f"  4) 架设柔和人像灯与临时正面相机，调用 `dh_render_preview(tag='avatar_check')` 视觉检查五官、眼神、头发与服饰无穿模后，调用 `dh_save_reusable_avatar(...)` 永久保存至 `~/Reelduct/avatars/{opts.avatar_id}/character.blend`！"
        )

    return f"""你是 Reelduct 的首席数字人美术与导演 Agent。请先阅读工作区中的 `skills/SKILL.md` 与 `skills/references/gnm_avatar_and_performance.md`，并使用已挂载的 `reelduct_digital_human` MCP 工具链交付高清数字人成片。

## 本次任务指令
{dispatch.prompt}

## 目标制作规格
- 分辨率与帧率：`{width}×{height} @ {fps} fps`（比例 `{opts.aspect_ratio}`）
- 渲染引擎：`{opts.dh_render_engine}` Metal GPU（samples={render_samples}）
- 角色 ID：`{opts.avatar_id}` | 景别：`{opts.dh_framing}` | 场景模板：`{opts.dh_scene_template}`
- 音色：`{opts.voice}` ({opts.language}) | 烧录中文字幕：`{opts.enable_subtitles}`

## 数字人资产策略
{avatar_instruction}

{evolution_section}

## 必选执行闭环（严格按序完成）
1. 调用 `dh_get_workspace_state()` 读取已审批 `storyboard.json` 与配置。
2. 如需新建数字人，完成上述 GNM 基底生成 → 装扮（发型/眉睫/零穿模绑骨服装）→ `dh_render_preview` 视觉检查 → `dh_save_reusable_avatar` 持久化入库。
3. 搭建最终 3D 拍摄场景：
   - 先重置或清理临时相机后调用 `rk.setup_scene(width={width}, height={height}, fps={fps}, engine='{opts.dh_render_engine}', samples={render_samples})`；
   - 若刚新建角色且仍在场景中可直接保留，否则调用 `dh_load_avatar('{opts.avatar_id}')` 将角色置于 `(0, 0, 0)`；
   - 通过 `dh_exec_python` 搭建 `storyboard.json["scene"]` 指定的演播室/书房/舞台或自定义 3D 环境与柔和 3 点人像布光（Key/Fill/Rim，注意背景干净高质感、人物面部光照均匀柔和无死黑阴影）；
   - 调用 `dh_update_studio_screen(...)` 为演播室大屏 `display_01` 渲染清晰中文标题与要点贴图（放于人物右后侧 `(1.05, 0.85, 1.48)` 不遮挡人物且适合指屏互动）。
4. 调用 `dh_synthesize_and_align_performance()` 批量合成 Qwen3-TTS 配音、执行 `mlx-whisper + pypinyin` 中文强对齐并生成 `timeline.json`。
5. 调用 `dh_bake_performance_timeline()` 自动将 15 口型、表情、眨眼、眼神、呼吸、20+ 关键词手势与运镜烘焙至角色和摄像机。
6. 调用 `dh_check_framing_and_occlusion()` 验证头部入镜且无前景遮挡；如有告警请立即修正相机或道具位置。
7. **必须调用 `dh_render_lipsync_contact_sheet()`** 审视 6 宫格口型/闭唇/手势验收图（如有过暗、穿模或切头，立即修复并复检）。
8. **必须调用 `dh_render_and_compose(burn_subtitles={str(opts.enable_subtitles)})`** 完成 Metal GPU 渲染、FFmpeg 封装与质量门禁校验，确认 `qc.passed == true` 后输出简洁中文交付总结。
"""
