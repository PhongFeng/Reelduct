"""Prompt builders for two-stage Programmatic Code Video workflow (script approval -> render)."""
from __future__ import annotations

from reelduct.core.models import ASPECT_RATIOS
from reelduct.core.protocol import RunDispatchMessage


def build_script_prompt(dispatch: RunDispatchMessage, evolution_section: str) -> str:
    opts = dispatch.options
    spec = ASPECT_RATIOS[opts.aspect_ratio]
    action_desc = (
        "请根据用户的最新修改意见，调整当前工作区里的 `storyboard.json` 分镜脚本。"
        if dispatch.is_followup
        else "请根据用户的制片需求，在当前工作区策划并编写高质量的视频分镜脚本 `storyboard.json`。"
    )

    return f"""你是 Reelduct 制片系统的首席编导（代码程序化视频 · 阶段 1：脚本与分镜策划）。
{action_desc}

## 用户需求 / 修改意见
{dispatch.prompt}

## 当前画幅与配音设定
- 画幅分辨率：{spec.width}x{spec.height}（{opts.aspect_ratio}，{opts.fps} fps）
- 默认配音音色：`{opts.voice}`（语言 `{opts.language}`）
- 默认语音情绪：`{opts.voice_instruct}`
- **时长策略**：不人为限制或凑时长！请完全根据主题的信息密度和叙事节奏自然安排幕数（通常 3~6 幕），让每一句口语旁白清晰精炼、有信息量，最终成片时长将在审批后的渲染阶段由真实配音自然决定。
- **视觉主题与配色策略**：**不要默认做暗黑科技背景**！请根据视频题材和用户要求选择最契合的视觉色调：
  - 科普讲解、产品演示、商业简报、品牌故事等场景，**默认优先使用明亮干净的浅色演播室/杂志编辑风**（如清爽浅灰白 `#f8fafc`、暖纸米白 `#faf7f2`、柔和浅青 `#f2f7f9` 等，配白色卡片 `#ffffff`、深墨高对比字 `#0f172a` 与鲜明主题色）；
  - 仅当用户明确指定「暗黑/夜间/赛博/电影感」或题材本身偏天文夜景/极客终端时，才选用深色背景（如 `#0b1120` 配 `#f8fafc` 浅字）。
  - 务必保证 `surface`、`text`、`muted` 与 `bg` 明暗匹配，保持高对比易读性。

## 必须写入 `storyboard.json` 的标准结构
```json
{{
  "title": "视频主标题（简洁有吸引力）",
  "subtitle": "副标题或专题标签",
  "theme": {{
    "bg": "#f8fafc",
    "surface": "#ffffff",
    "accent": "#5348eb",
    "secondary": "#0ea5e9",
    "text": "#0f172a",
    "muted": "#475569"
  }},
  "scenes": [
    {{
      "id": "scene_01",
      "title": "第 1 幕标题",
      "narration": "自然流畅的中文口语旁白（避免书面僵硬腔）",
      "visual_plan": "这一幕的画面布局、核心动态图形（架构图/数据曲线/指标卡片/代码演示等）和转场设想",
      "voice": "{opts.voice}",
      "language": "{opts.language}",
      "instruct": "{opts.voice_instruct}",
      "pauseAfterSec": 0.4,
      "bullets": [],
      "metrics": [],
      "bars": [],
      "steps": []
    }}
  ]
}}
```

{evolution_section}

## 本阶段严格边界（务必遵守）
1. **本阶段仅输出和校验 `storyboard.json`，等待导演审批！**
2. **严禁**在本阶段运行 `node scripts/tts.mjs`、`node scripts/build_video.mjs` 或修改 `src/Video.tsx`（避免在审批前浪费语音与视频渲染时间）。
3. 写完 `storyboard.json` 后，请用 `node -e "JSON.parse(require('fs').readFileSync('storyboard.json','utf8'))"` 校验 JSON 合法，确保 `scenes` 为非空数组且每幕均含 `title`、`narration` 和 `visual_plan`。
4. 最后用简洁中文向导演汇报：共规划了几幕、核心叙事结构与每幕亮点（不要输出本地文件路径链接）。
"""


def build_render_prompt(dispatch: RunDispatchMessage, evolution_section: str) -> str:
    opts = dispatch.options
    spec = ASPECT_RATIOS[opts.aspect_ratio]

    if dispatch.approved_storyboard is not None:
        return f"""你是 Reelduct 制片系统的首席代码视频工程师（阶段 2：按已审批脚本制作成片）。
导演已经审批并锁定了当前工作区的 `storyboard.json`！请严格忠实执行已审批的分镜脚本，合成语音、编写高质感 Remotion React 视觉场景并渲染封装最终视频。

## 导演附加说明
{dispatch.prompt}

## 目标规格（已同步至 project.config.json）
- 分辨率与帧率：{spec.width}x{spec.height}（{opts.aspect_ratio}），{opts.fps} fps
- 默认音色：`{opts.voice}`（语言 `{opts.language}`），语气：`{opts.voice_instruct}`
- **自然时长**：严格由已审批 `storyboard.json` 的真实 Qwen3-TTS 语音时长 + 幕间自然停顿决定，严禁擅自增删台词或硬凑固定秒数。

## 工作区工具链与文件约定
- `storyboard.json`：**已由导演审批锁定**，请勿篡改已批准的 `title` 与 `narration` 文案。
- `node scripts/tts.mjs`：读取 `storyboard.json`，调用本地 Qwen3-TTS 为每幕合成配音至 `public/audio/<id>.wav`，用 `ffprobe` 测量精确时长并输出 `public/manifest.json`。
- `src/components/Primitives.tsx`：预置明暗自适应基础动效积木（`StudioCanvas`, `SceneHeader`, `SubtitleBar`, `MetricGrid`, `ProgressBarChart`, `FlowDiagram`, `CodeWindow`, `resolveTheme`），自动根据 `storyboard.json` 中的 `theme.bg` 适配浅色/深色表面与文字对比度。请严格遵循 `storyboard.json` 指定的 `theme` 配色体系，**切勿无视浅色 `theme` 硬编码暗黑背景**。
- `src/Root.tsx`：自动读取 `public/manifest.json` 确定分辨率、帧率与总帧数。
- `src/Video.tsx`：核心视频组件。每幕内使用 Remotion `<Audio src={{staticFile(scene.audioSrc)}} />` 播放该幕配音，确保动效全部由 `useCurrentFrame()` + `spring()` / `interpolate()` 驱动（禁用 CSS `transition`/`@keyframes`），严禁依赖外网图片或外网字体（使用 `'PingFang SC', 'Hiragino Sans GB', sans-serif`）。
- `node scripts/build_video.mjs`：依次运行 `tsc --noEmit` -> `remotion render` -> `ffmpeg` 响度归一与 `faststart` 封装为 `out/final.mp4` -> 抽取 `out/poster.jpg`。

{evolution_section}

## 严格执行步骤
1. 阅读已锁定的 `storyboard.json`，先运行 `node scripts/tts.mjs` 生成真实配音与精确帧长 `public/manifest.json`。
2. 依据每幕的 `visual_plan`、数据结构与 `manifest.json` 帧数，精心编写 `src/Video.tsx`（可拆分 `src/scenes/*.tsx`），确保适配 `{opts.aspect_ratio}` 且画面精致、文字不重叠不裁切。
3. 运行 `node scripts/build_video.mjs` 直到退出码为 0，确认 `out/final.mp4` 与 `out/poster.jpg` 均生成无误。
4. 最后用 2~3 句简洁中文总结视觉呈现亮点与自然成片时长（不要输出本地文件路径链接或构建退出码等工程调试词）。
"""

    # Direct post-render visual/script iteration on an already rendered project
    return f"""你是 Reelduct 制片系统的首席代码视频工程师。
用户对当前已存在的视频工程提出了新一轮迭代修改要求，请在当前工作区直接修改并重新渲染成片。

## 本轮用户修改指令
{dispatch.prompt}

## 当前生效参数（已同步写入 project.config.json）
- 目标分辨率：{spec.width}x{spec.height}（{opts.aspect_ratio}，{opts.fps} fps）
- 语音音色：`{opts.voice}`（语言 `{opts.language}`），语气：`{opts.voice_instruct}`
- **自然时长**：完全依据脚本与真实配音时长自然确定，不强行凑秒数。

{evolution_section}

## 必须执行的验证步骤
1. 若修改了旁白文案、音色或分镜结构，先更新 `storyboard.json` 并运行 `node scripts/tts.mjs`（未改动的句子自动命中本地语音缓存）。
2. 更新 `src/Video.tsx`（及自定义场景组件），确保视觉动效、字幕与 `public/manifest.json` 帧长完全对齐。
3. 运行 `node scripts/build_video.mjs` 完成 TypeScript 检查、Remotion 渲染、FFmpeg 后处理与封面提取，确认 `out/final.mp4` 和 `out/poster.jpg` 均生成且退出码为 0。
4. 最后用 2~3 句简洁中文总结本次视觉与内容更新要点（不要输出本地文件路径链接或构建退出码等内部调试信息）。
"""


def build_repair_prompt(error_detail: str, *, mode: str = "render") -> str:
    if mode == "script":
        return f"""上一轮未能成功生成合法的 `storyboard.json`，检测到以下问题，请立即修复并写入完整有效的 `storyboard.json`（无需渲染视频）：

```
{error_detail[:2000]}
```
"""
    return f"""上一轮执行后，自动化质量门禁（`build_video.mjs` / `ffprobe`）检测到以下问题，请立即修复并重新运行 `node scripts/build_video.mjs` 直到生成合规的 `out/final.mp4` 和 `out/poster.jpg`：

```
{error_detail[:2500]}
```

修复完成后请简短说明更新要点。
"""
