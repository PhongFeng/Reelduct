"""Prompt builders for Native Multimodal Generation (Qoder general LLM scripting -> Wan/HappyWan render)."""
from __future__ import annotations

from reelduct.core.models import ASPECT_RATIOS, NATIVE_VIDEO_MODEL_BY_ID
from reelduct.core.protocol import RunDispatchMessage


def resolve_qoder_videogen_size(aspect_ratio: str, resolution: str) -> str:
    tier = (resolution or "720P").upper()
    if aspect_ratio == "9:16":
        return "1080x1920" if tier == "1080P" else "720x1280"
    if aspect_ratio == "16:9":
        return "1920x1080" if tier == "1080P" else "1280x720"
    # 3:4 is not an exact WxH enum in Qoder VideoGen 1.2.x; pass resolution tier and crop cleanly in FFmpeg
    return "1080P" if tier == "1080P" else "720P"


def build_native_script_prompt(dispatch: RunDispatchMessage, evolution_section: str) -> str:
    opts = dispatch.options
    spec = ASPECT_RATIOS[opts.aspect_ratio]
    vm = NATIVE_VIDEO_MODEL_BY_ID.get(opts.video_model)
    model_label = vm.label if vm else opts.video_model
    max_clip_sec = 30 if opts.video_provider == "qoder_agent" else (vm.max_duration_sec if vm else 30)

    action_desc = (
        "请根据导演的最新修改意见，调整当前工作区里的 `storyboard.json` 影视分镜脚本。"
        if dispatch.is_followup
        else "请根据导演的创作需求，在当前工作区策划并编写高质感原生多模态视频分镜脚本 `storyboard.json`。"
    )

    audio_desc = {
        "native_audio": "原生音画同步（请在每个镜头的 `video_prompt` 与 `audio_cue` 中清晰描写环境音、音效、背景氛围或人物对白）",
        "tts_voiceover": "后期叠加本地 Qwen3-TTS 声纹旁白（请在每个镜头的 `narration` 中写精炼自然的中文口播解说，画面留出呼吸空间）",
        "silent": "纯视觉无声画面（聚焦画面美学、光影与运镜节奏）",
    }.get(opts.native_audio_mode, "原生音画同步")

    return f"""你是 Reelduct 制片系统的首席视觉导演（原生多模态视频生成 · 阶段 1：影视分镜脚本策划）。
{action_desc}

## 导演需求 / 修改意见
{dispatch.prompt}

## 目标成片规格
- 画幅分辨率：{spec.width}x{spec.height}（{opts.aspect_ratio}，清晰度档位 {opts.video_resolution}）
- 目标视频模型：{model_label}（通道：`{opts.video_provider}`，单镜时长上限 {max_clip_sec} 秒）
- 音频策略：{audio_desc}

## 分镜策划核心原则
1. **单镜直出 vs 多镜叙事**：若创意适合一镜到底的电影感长镜头（如产品特写展示、氛围概念短片），可策划 **1 个 6~15 秒精品镜头**（画面最连贯、最省算力）；若叙事需要多场景切换，请策划 **2~4 个镜头**（每镜 5~10 秒），后期由本地 FFmpeg 无缝剪辑拼接。
2. **高质量 `video_prompt` 写法（专攻 Wan / HappyWan）**：
   - 必须具体描写：**主体外观与材质细节 + 明确动作演变 + 摄影机运镜（推/拉/摇/移/环绕/微距跟拍）+ 光影色调与构图 + 质感风格**；
   - 不要写“制作一段关于……的视频”等元指令，直接写摄影机里看到的真实动态画面；
   - 若为 `native_audio`，在 `video_prompt` 末尾自然融入声音与氛围描述。
3. **跨镜头视觉一致性**：若包含多个镜头且需要同一主角/同一产品外观保持一致，可将顶层 `use_anchor_image` 设为 `true` 并填写 `anchor_image_prompt`，由渲染阶段先用 `ImageGen` 生成定妆图，再在对应镜头使用 `first_frame_to_video` 或 `reference_to_video`；简单纯文生视频镜头保持 `mode: "text_to_video"` 即可。

## 必须写入当前工作区 `storyboard.json` 的标准结构
```json
{{
  "title": "作品主标题（简洁有吸引力）",
  "subtitle": "题材或风格副标题",
  "paradigm": "native_multimodal",
  "visual_style": "整体影调、摄影机质感与美学风格说明",
  "audio_strategy": "{opts.native_audio_mode}",
  "use_anchor_image": false,
  "anchor_image_prompt": "",
  "scenes": [
    {{
      "id": "shot_01",
      "title": "镜头 1 标题",
      "duration_sec": 6,
      "mode": "text_to_video",
      "camera_motion": "缓慢推进 + 轻微环绕",
      "video_prompt": "面向 Wan/HappyWan 的详细动态视觉与运镜提示词",
      "audio_cue": "柔和环境音与细微质感音效描述",
      "narration": "画面对应的简短台词/旁白/意境文案（用于审阅与可选 TTS 配音）",
      "visual_plan": "该镜头的构图、景别、光影与剪辑衔接意图"
    }}
  ]
}}
```

{evolution_section}

## 本阶段严格边界（务必遵守）
1. **本阶段仅生成并写入 `storyboard.json` 等待导演审批！**
2. **严禁在本阶段调用 `VideoGen`、`VideoGenRetrieve` 或 `ImageGen`！**（不要在审批前消耗任何视频/图像生成额度）。
3. 写完 `storyboard.json` 后，请确保 JSON 合法、包含非空 `scenes` 数组，且每个镜头均含 `id`、`title`、`duration_sec`（整数 2~{max_clip_sec}）、`mode`、`video_prompt` 与 `visual_plan`。
4. 最后用简洁中文向导演汇报：共规划了几个镜头、总预计时长、核心视觉风格与每镜亮点（不要输出本地绝对路径）。
"""


def build_native_qoder_render_prompt(
    dispatch: RunDispatchMessage,
    *,
    qoder_video_model: str,
    target_size: str,
    supports_model_arg: bool,
    evolution_section: str,
) -> str:
    opts = dispatch.options
    model_hint = (
        f"- 你的 `VideoGen` 工具支持 `model` 参数，调用时请传入 `model: \"{qoder_video_model}\"`。"
        if supports_model_arg
        else f"- 当前 Qoder CLI 的 `VideoGen` 工具由服务端自动路由模型（工具声明无 `model` 参数），调用 `VideoGen` 时**切勿传入未声明的 `model` 字段**，只需精准传入 `name`、`mode`、`prompt`、`size`、`duration_seconds`（以及可选 `media`）。"
    )

    return f"""你是 Reelduct 制片系统的原生多模态执行制片人（阶段 2：按已审批分镜调用 Qoder 内置 VideoGen 生成原始镜头）。
导演已经审批并锁定了当前工作区的 `storyboard.json`！请遵循 `reelduct-native-video` Skill 规范，为已审批脚本中的每一个镜头生成视频并下载到 `clips/<shot_id>.mp4`。

## 导演附加说明
{dispatch.prompt}

## 执行参数（已写入 project.config.json）
- 目标视频尺寸（`VideoGen.size`）：`{target_size}`（最终由本地 FFmpeg 统一封装至 `{opts.aspect_ratio}` / `{opts.video_resolution}`）
- 期望模型系列：`{opts.video_model}`（对应标识 `{qoder_video_model}`）
{model_hint}
- 音频策略：`{opts.native_audio_mode}`

{evolution_section}

## 严格执行步骤
1. 读取当前目录的 `storyboard.json` 与 `project.config.json`，创建 `clips/` 和 `assets/` 目录。
2. 若 `storyboard.json` 中 `use_anchor_image` 为 `true` 且 `anchor_image_prompt` 非空，先调用 `ImageGen` 生成一张高保真参考图并复制到 `assets/anchor.png`，在需要一致性的镜头中通过 `media.first_frame` 或 `media.references` 引用其绝对路径。
3. 依次为 `scenes` 中尚未下载成功的每个镜头调用 `VideoGen`：
   - `name`: 镜头 `id`（如 `shot_01`）
   - `mode`: `text_to_video`（无 `media`）或 `first_frame_to_video` / `reference_to_video`（附 `media`）
   - `prompt`: 忠实使用已审批镜头的 `video_prompt`（若为 `native_audio` 且 `audio_cue` 非空可自然附加音效提示）
   - `size`: `"{target_size}"`
   - `duration_seconds`: 取整并限制在 `2~30` 秒
4. 每提交一个镜头，立刻将返回的 `video_id`（以及若已完成的签名 URL / 本地路径）写入 `generation_manifest.json`。
5. 若生成完成并拿到了本地文件路径或签名 URL，立刻使用 `cp` 或 `curl -fsSL "<url>" -o "clips/<shot_id>.mp4"` 保存并检查文件大于 10KB，同时在 `generation_manifest.json` 中标记该镜头 `status: "downloaded"`、`local_path: "clips/<shot_id>.mp4"`。
6. 若某个镜头尚在后台生成中（仅有 `video_id` 尚无 URL），**不要盲目循环死等**：确保 `video_id` 已准确记录在 `generation_manifest.json` 中并正常结束本轮即可（外层调度器会按规范间隔自动续接并调用 `VideoGenRetrieve` 回收下载）。
7. 最后用 2~3 句简洁中文汇报已提交/已下载的镜头概况。
"""


def build_videogen_retrieve_prompt(pending_shots: list[dict[str, str]]) -> str:
    lines = "\n".join(
        f"- shot_id=`{s['shot_id']}`, video_id=`{s['video_id']}`, 目标保存路径=`clips/{s['shot_id']}.mp4`"
        for s in pending_shots
    )
    return f"""以下已提交的 `VideoGen` 后台镜头尚未下载到本地，请立即逐个调用 `VideoGenRetrieve(video_id=...)` 检查任务状态：

{lines}

要求：
1. 若某镜头已完成并返回了结果 URL 或本地路径，立即用 `curl -fsSL "<url>" -o "clips/<shot_id>.mp4"`（或复制本地文件）落盘，校验文件大于 10KB，并更新 `generation_manifest.json` 中对应条目的 `status: "downloaded"`、`video_url` 与 `local_path`。
2. 若任务仍在生成中，保持 `status: "running"` 并更新 `generation_manifest.json`；若明确失败，标记 `status: "failed"` 并记录 `error`。
3. 完成后简洁回复各镜头最新状态即可。
"""
