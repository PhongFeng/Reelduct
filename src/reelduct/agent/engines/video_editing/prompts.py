"""Prompt builders for Paradigm 4: Video Editing & Enhancement (Stage 1 Blueprint & Stage 2 MCP Execution)."""
from __future__ import annotations

import json
from typing import Any

from reelduct.core.protocol import RunDispatchMessage


def build_video_edit_blueprint_prompt(
    dispatch: RunDispatchMessage,
    *,
    source_analysis: dict[str, Any],
    transcript: dict[str, Any],
    contact_sheet_relpath: str,
    evolution_section: str = "",
    existing_storyboard: dict[str, Any] | None = None,
) -> str:
    opts = dispatch.options
    prior_block = ""
    if existing_storyboard:
        prior_block = (
            "\n## 当前已有剪辑蓝图（请在保留用户意图的基础上按新指令修订）\n"
            f"```json\n{json.dumps(existing_storyboard, ensure_ascii=False, indent=2)}\n```\n"
        )

    history_lines = []
    for m in dispatch.conversation_context[-6:]:
        role = "用户" if m.get("role") == "user" else "导演"
        history_lines.append(f"- {role}: {str(m.get('content') or '')[:300]}")
    history_block = ("\n## 最近对话上下文\n" + "\n".join(history_lines) + "\n") if history_lines else ""

    transcript_preview = {
        "available": transcript.get("available", False),
        "language": transcript.get("language", ""),
        "text": str(transcript.get("text") or "")[:1800],
        "segments": (transcript.get("segments") or [])[:40],
    }

    return f"""你是 Reelduct 的首席视频后期剪辑与增强导演。
请结合附带的源视频关键帧拼图（`{contact_sheet_relpath}`，已随图像输入传给你）、原片体检数据和本地语音转写结果，为用户制定一份**可直接审阅并修改的视频编辑与增强蓝图**，写入工作区根目录的 `storyboard.json`。

⚠️ **重要限制**：本阶段为「Stage 1 剪辑蓝图策划与审批」，**禁止运行 FFmpeg 渲染视频、禁止修改源视频文件**，仅需分析素材并写出高质量的 `storyboard.json` 与一段简明中文总结。

## 用户编辑与增强需求
{dispatch.prompt}

## 当前任务参数
- 目标画幅比例: `{opts.aspect_ratio}`（原片比例: `{source_analysis.get('aspect_ratio')}`）
- 增强预设目标: `{opts.edit_goal_preset}`
- 调色风格预设: `{opts.color_grade_preset}`
- 画面降噪: `{opts.enable_denoise}` | 画面防抖: `{opts.enable_stabilize}` | 自动剪除静音停顿: `{opts.auto_remove_silence}`
- 音频处理模式: `{opts.edit_audio_mode}`（如配音则使用音色 `{opts.voice}` / 语言 `{opts.language}`）
- 字幕风格: `{opts.subtitle_style}`

## 原片技术体检报告 (`source_analysis.json`)
```json
{json.dumps(source_analysis, ensure_ascii=False, indent=2)}
```

## 原片本地语音转写 (`transcript.json`)
```json
{json.dumps(transcript_preview, ensure_ascii=False, indent=2)}
```
{prior_block}{history_block}
{evolution_section}

## `storyboard.json` 输出规范（必须严格遵守）
请直接将完整合法的 JSON 写入当前工作区文件 `storyboard.json`，结构如下：
```json
{{
  "title": "成片标题（简明清晰）",
  "paradigm": "video_editing",
  "theme_summary": "一句话概括本次编辑与增强方案（剪辑节奏、画质调色、音轨字幕）",
  "enhancement_plan": {{
    "target_aspect_ratio": "{opts.aspect_ratio}",
    "reframe_mode": "blur_bg 或 smart_crop 或 letterbox 或 keep",
    "color_grade_preset": "{opts.color_grade_preset}",
    "denoise": {str(opts.enable_denoise).lower()},
    "stabilize": {str(opts.enable_stabilize).lower()},
    "sharpen": 0.35,
    "remove_silence": {str(opts.auto_remove_silence).lower()},
    "audio_mode": "{opts.edit_audio_mode}",
    "subtitle_style": "{opts.subtitle_style}",
    "watermark_regions": [],
    "transition_sec": 0.0,
    "notes": "针对本条原片体检问题（画质、曝光、响度、角标、节奏等）的具体增强说明"
  }},
  "scenes": [
    {{
      "id": "seg_01",
      "title": "片段主题（如：开场高能钩子 / 核心演示）",
      "start_sec": 0.0,
      "end_sec": 5.0,
      "speed": 1.0,
      "narration": "该片段对应的字幕文案或重配解说词（如保持原声则整理精炼字幕）",
      "visual_plan": "该片段的画面处理说明（如：暖调电影感 + 轻微锐化 + 居中模糊竖屏重构）",
      "subtitle_translation": ""
    }}
  ]
}}
```
要求：
1. `scenes[]` 至少包含 1 个片段；`start_sec` 与 `end_sec` 必须落在 `[0, {source_analysis.get('duration_sec', 10.0)}]` 合法范围内，且 `end_sec > start_sec`。
2. 如果用户希望保留完整内容仅做画质/调色/字幕/画幅增强，请按自然内容段落或切镜点划分 2~5 个连续片段覆盖原片；如果用户要求高能精剪或开启了自动去静音，请跳过冗余静音片段并标出精剪时间范围。
3. 如果从关键帧拼图中观察到角标水印且用户要求去除，请在 `enhancement_plan.watermark_regions` 中给出归一化坐标 `{{"x": 0.84, "y": 0.02, "w": 0.14, "h": 0.08, "mode": "delogo"}}`。
4. 写完 `storyboard.json` 后，用简练中文回复 3~5 条核心剪辑与增强要点，等待管理员审批。
"""


def build_video_edit_execution_prompt(
    dispatch: RunDispatchMessage,
    *,
    evolution_section: str = "",
    is_iterate: bool = False,
) -> str:
    opts = dispatch.options
    iterate_note = (
        "当前为**基于上一版剪辑的迭代修订**：请先调用 `get_edit_workspace_state` 查看 `source_video` 与 `ops` 历史，再结合用户最新修改意见重新构建目标剪辑链。"
        if is_iterate
        else "当前为**已审批剪辑蓝图的首次全量后期执行**：请严格按照 `storyboard.json` 中的片段与增强方案调用 `reelduct_video_edit` MCP 工具完成制作。"
    )

    return f"""你是 Reelduct 的首席视频后期与增强导演。请阅读工作区中的 `skills/SKILL.md` 和 `skills/references/ffmpeg_and_grading_guide.md`，并使用已挂载的 `reelduct_video_edit` MCP 工具链交付高清成片。

## 本次任务指令
{dispatch.prompt}

## 执行模式说明
{iterate_note}

## 核心目标参数
- 目标画幅: `{opts.aspect_ratio}`
- 调色预设: `{opts.color_grade_preset}` | 降噪: `{opts.enable_denoise}` | 防抖: `{opts.enable_stabilize}`
- 音频模式: `{opts.edit_audio_mode}` | 配音音色: `{opts.voice}` ({opts.language})
- 字幕风格: `{opts.subtitle_style}`

{evolution_section}

## 必选执行步骤（务必完整闭环）
1. 调用 `get_edit_workspace_state` 读取 `storyboard.json`、`source_analysis.json` 与 `source_video` 路径。
2. 如蓝图需要裁剪片段、去静音或变速，调用 `cut_and_splice_video`；若原片整段保留且不变速，可直接进入下一步。
3. 如目标画幅与原片比例不同（或需要统一为目标标准高清尺寸），调用 `reframe_video_ratio`。
4. 如蓝图包含水印区域，调用 `mask_or_blur_watermark`。
5. 调用 `enhance_video_visuals` 应用调色、降噪、防抖与适度锐化。
6. 调用 `enhance_or_dub_audio` 执行广播级 `-16 LUFS` 音轨增强或本地 Qwen3-TTS 声纹锁定配音。
7. 如 `subtitle_style != "none"` 且有有效字幕文案，按**当前成片实际时间线**调用 `burn_subtitles`。
8. **必须调用 `compare_before_after`** 审视增强前后的对比画面，确认构图、色彩、清晰度与字幕布局无明显瑕疵（如有问题，重新调用对应工具修正）。
9. **必须调用 `finalize_and_qc`** 生成 `out/final.mp4`、`out/poster.jpg` 和 `out/qc.json`，确认 `qc.passed == true` 后给出简洁的中文交付总结（说明做了哪些剪辑增强与质检指标）。
"""
