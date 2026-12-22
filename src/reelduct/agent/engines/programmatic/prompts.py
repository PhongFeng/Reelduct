"""Prompt builders for driving Codex CLI in Programmatic Code Video workspaces."""
from __future__ import annotations

from reelduct.core.models import ASPECT_RATIOS
from reelduct.core.protocol import RunDispatchMessage


def build_codex_prompt(dispatch: RunDispatchMessage, evolution_section: str) -> str:
    opts = dispatch.options
    spec = ASPECT_RATIOS[opts.aspect_ratio]

    if dispatch.is_followup and dispatch.codex_thread_id:
        return f"""你是 Reelduct 制片系统的首席代码视频工程师（Remotion + React + FFmpeg + 本地 Qwen3-TTS）。
用户对当前已存在的视频工程提出了新一轮迭代修改要求，请在当前工作区直接修改并重新渲染成片。

## 本轮用户修改指令
{dispatch.prompt}

## 当前生效参数（已同步写入 project.config.json）
- 目标分辨率：{spec.width}x{spec.height}（{opts.aspect_ratio}，{opts.fps} fps）
- 语音音色：`{opts.voice}`（语言 `{opts.language}`）
- 语音风格指令：`{opts.voice_instruct}`
- 参考时长：约 {opts.target_duration_sec} 秒

{evolution_section}

## 必须执行的验证步骤
1. 若修改了旁白文案、音色或分镜结构，先更新 `storyboard.json` 并运行 `node scripts/tts.mjs`（未改动的句子会自动命中本地缓存，秒级完成）。
2. 更新 `src/Video.tsx`（及自定义场景组件），确保视觉动效、字幕与 `public/manifest.json` 帧长完全对齐。
3. 运行 `node scripts/build_video.mjs` 完成 TypeScript 检查、Remotion 渲染、FFmpeg 响度归一（`-16 LUFS` + `faststart`）和封面提取，确认 `out/final.mp4` 和 `out/poster.jpg` 均生成且退出码为 0。
4. 最后用简洁中文总结本次修改要点与成片时长。
"""

    return f"""你是 Reelduct 制片系统的首席导演兼代码视频工程师（范式 4：代码程序化视频 · Remotion + React + FFmpeg + 本地 Qwen3-TTS）。
请在当前工作区完成一条高质感、广播级信息可视化代码视频的完整制作与渲染。

## 用户制片需求
{dispatch.prompt}

## 目标规格（已写入 project.config.json）
- 分辨率与帧率：{spec.width}x{spec.height}（{opts.aspect_ratio}），{opts.fps} fps
- 目标总时长：约 {opts.target_duration_sec} 秒（允许根据真实配音自然浮动 ±25%）
- 本地 Qwen3-TTS 音色：`{opts.voice}`（语言 `{opts.language}`）
- 默认语音情绪指令：`{opts.voice_instruct}`

## 当前工作区工具链与文件约定
- `project.config.json`：当前视频宽高、帧率、默认音色与情绪参数。
- `storyboard.json`：分镜与旁白清单，结构如下：
  ```json
  {{
    "title": "视频主标题",
    "subtitle": "副标题或来源标签",
    "theme": {{ "accent": "#38bdf8", "secondary": "#10b981", "bg": "#070b14" }},
    "scenes": [
      {{
        "id": "scene_01",
        "title": "幕标题",
        "narration": "这一幕的口语旁白（中文清晰自然，每幕约 25-45 字）",
        "voice": "{opts.voice}",
        "language": "{opts.language}",
        "instruct": "{opts.voice_instruct}",
        "pauseAfterSec": 0.4,
        "visual": {{}}
      }}
    ]
  }}
  ```
- `node scripts/tts.mjs`：读取 `storyboard.json`，调用本机 `REELDUCT_TTS_URL`（本地 MLX Qwen3-TTS）为每幕合成配音到 `public/audio/<id>.wav`，用 `ffprobe` 测量精确时长，并自动写出 `public/manifest.json`（含 `totalDurationInFrames` 和每幕精确 `startFrame` / `durationInFrames` / `audioSrc`）。
- `src/components/Primitives.tsx`：已预置暗色制片风通用视觉积木（`StudioCanvas`, `SceneHeader`, `SubtitleBar`, `MetricGrid`, `ProgressBarChart`, `FlowDiagram`, `CodeWindow`），你可以直接复用并按主题编写专属 React/SVG 动效组件！
- `src/Root.tsx`：已自动读取 `public/manifest.json` 决定总帧数和分辨率，通常无需修改。
- `src/Video.tsx`：核心视频组件。请针对本条主题深度定制每一幕的动态图形、数据动画、架构连线、高亮卡片与底部字幕，避免平淡文字堆砌；每幕内使用 Remotion `<Audio src={{staticFile(scene.audioSrc)}} />` 播放该幕配音（注意音频文件位于 `public/audio/...`，`staticFile` 传入相对 `public/` 的路径如 `"audio/scene_01.wav"`）。
- `node scripts/build_video.mjs`：依次运行 `npx tsc --noEmit` -> `npx remotion render ReelductVideo out/raw.mp4` -> `ffmpeg` 响度归一与 `faststart` 封装为 `out/final.mp4` -> 抽取 `out/poster.jpg` 与 `out/qc.json`。

{evolution_section}

## 严格执行流程（必须全部跑通才可结束）
1. 设计 3~5 幕结构清晰、节奏紧凑的分镜与高质量中文旁白，写入 `storyboard.json`。
2. 运行 `node scripts/tts.mjs`，确认所有音频合成成功并生成 `public/manifest.json`。
3. 编写/定制 `src/Video.tsx`（可新建 `src/scenes/*.tsx`），确保：
   - 严禁依赖外网图片或外网 Google Fonts（全部用本地 SVG、React CSS 与系统字体 `'PingFang SC', 'Hiragino Sans GB', sans-serif`）；
   - 所有动效均基于 `useCurrentFrame()` + `spring()` / `interpolate()`，禁止 CSS `transition`/`@keyframes` 造成渲染闪烁；
   - 适配 `{opts.aspect_ratio}` 布局，文字不重叠、不裁切。
4. 运行 `node scripts/build_video.mjs` 直到退出码为 0，确认 `out/final.mp4` 与 `out/poster.jpg` 生成无误；若报错请自行修复代码并重跑。
5. 完成后用简洁中文汇报：总幕数、成片时长、视觉亮点与主要文件改动。
"""


def build_repair_prompt(error_detail: str) -> str:
    return f"""上一轮执行后，自动化质量门禁（`build_video.mjs` / `ffprobe`）检测到以下问题，请立即修复并重新运行 `node scripts/build_video.mjs` 直到生成合规的 `out/final.mp4` 和 `out/poster.jpg`：

```
{error_detail[:2500]}
```

修复完成后请简短说明根因与修复方式。
"""
