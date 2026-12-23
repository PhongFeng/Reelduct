# 范式 1：代码程序化视频技术文档 (`programmatic_code`)

## 1. 范式定位与适用场景

- **范式标识**：`programmatic_code`（渲染/表达层 · 大模型角色：**程序员**）
- **像素/画面来源**：`Remotion + React + TypeScript + FFmpeg + 本地 MLX Qwen3-TTS Base-bf16 (ICL)`
- **核心优势**：帧级时间精确、中英文排版与数据图表零幻觉、局部自然语言迭代极快且本地渲染边际成本近乎为零。
- **能力边界**：擅长科技科普动画、产品架构/功能 Demo、数据可视化简报、信息流图文视频；不适合写实真人与自然复杂光学材质（此类场景由范式 2 / 3 / 5 承接）。

---

## 2. 端到端技术架构与两阶段流程

```mermaid
flowchart TB
    subgraph S1["Stage 1：分镜与口语脚本策划 (mode=script)"]
        P1["导演输入主题与目标\n(无需手填固定时长)"] --> CLI1["Codex CLI / Antigravity CLI (agy)\n读取 EvolutionMemory 自进化规则"]
        CLI1 --> SB1["输出结构化 storyboard.json\n(多幕 title / narration / visual_plan / theme)"]
        SB1 --> Review["Web 制片台人工审阅\n(支持页内逐幕编辑或对话追改)"]
    end

    subgraph S2["Stage 2：音频驱动帧长 + Remotion 渲染 (mode=render)"]
        Review -->|"POST /approve 锁定脚本"| WS["准备工作区 workspaces/{project_id}\n(符号链接共享预热 remotion-base/node_modules)"]
        WS --> CLI2["Agent CLI 编写 React 动效组件\n(src/Video.tsx + Primitives.tsx)"]
        CLI2 --> TTS["scripts/tts.mjs -> 本地 Qwen3-TTS\n(Base-bf16 ICL 声纹锚定 · 127.0.0.1:8791)"]
        TTS --> Manifest["生成每幕 WAV + public/manifest.json\n(精确帧长 = ceil((音频秒数 + 停顿) * fps))"]
        Manifest --> Remotion["scripts/build_video.mjs\nRemotion Headless Chromium 渲染 MP4"]
        Remotion --> FFmpeg["FFmpeg 响度归一 (-16 LUFS) + 封面抽帧"]
        FFmpeg --> QC{"inspect_video_qc()\n确定性媒体门禁"}
        QC -- "失败" --> Repair["自动触发 build_repair_prompt()\n(CLI 读错误日志自愈修复并重编)"]
        Repair --> Remotion
        QC -- "通过" --> Out["回传 final.mp4 / poster.jpg / qc.json / source_bundle.json"]
    end
```

---

## 3. 核心模块与类结构

```mermaid
classDiagram
    class ProgrammaticVideoEngine {
        +str paradigm_code = "programmatic_code"
        +AgentConfig config
        +EvolutionMemory memory
        +execute(dispatch, emit, cancel_event) EngineResult
        -_prepare_workspace(dispatch) Path
        -_invoke_cli(cli_backend, prompt, workspace, ...) CliResult
    }

    class CodexRunner {
        <<module>>
        +run_codex_exec(codex_bin, workspace, prompt, model, reasoning_effort, thread_id, ...)
        +parse_codex_json_line(line) tuple
    }

    class AgyRunner {
        <<module>>
        +run_agy_exec(agy_bin, workspace, prompt, model, conversation_id, ...)
    }

    class Qwen3TTSEngine {
        <<service>>
        +str model_id = "Qwen3-TTS-12Hz-1.7B-Base-bf16"
        +dict~str, VoiceAnchor~ anchors
        +synthesize(SynthesizeRequest) wav_path
        +bootstrap_voice_anchors()
    }

    class VideoQC {
        <<module>>
        +inspect_video_qc(video_path, expected_aspect_ratio, ...) QCReport
        +build_source_bundle(workspace, dest_path) Path
    }

    ProgrammaticVideoEngine --> CodexRunner : 默认编导 CLI
    ProgrammaticVideoEngine --> AgyRunner : 可选 Antigravity CLI
    ProgrammaticVideoEngine --> VideoQC : 成片校验与源码打包
    ProgrammaticVideoEngine ..> Qwen3TTSEngine : 通过 scripts/tts.mjs HTTP 调用
```

### 源码与模板文件清单

| 路径 | 职责 |
| :--- | :--- |
| [`src/reelduct/agent/engines/programmatic/engine.py`](../../src/reelduct/agent/engines/programmatic/engine.py) | 两阶段调度、隔离工作区准备、自动修复重试闭环 |
| [`src/reelduct/agent/engines/programmatic/codex_runner.py`](../../src/reelduct/agent/engines/programmatic/codex_runner.py) | 驱动 `codex exec --json` / `codex exec resume` 并解析流式事件与 `thread_id` |
| [`src/reelduct/agent/engines/programmatic/agy_runner.py`](../../src/reelduct/agent/engines/programmatic/agy_runner.py) | 驱动 Antigravity CLI (`agy`) 并维护 `conversation_id` |
| [`src/reelduct/agent/engines/programmatic/prompts.py`](../../src/reelduct/agent/engines/programmatic/prompts.py) | Stage 1 脚本策划、Stage 2 Remotion 编码（默认明亮编辑室浅色主题）与自愈修复 Prompt |
| [`src/reelduct/agent/engines/programmatic/qc.py`](../../src/reelduct/agent/engines/programmatic/qc.py) | `ffprobe` 确定性媒体质量门禁与脱敏源码包构建 |
| [`src/reelduct/agent/tts_service.py`](../../src/reelduct/agent/tts_service.py) | Mac mini 本地 MLX `Qwen3-TTS Base-bf16` ICL 声纹锚定 HTTP 守护服务 |
| [`templates/programmatic-remotion/`](../../templates/programmatic-remotion/) | Remotion 模板（`Video.tsx`、`Primitives.tsx`、`scripts/tts.mjs`、`scripts/build_video.mjs`） |

---

## 4. 关键工程设计细节

1. **音频驱动精确帧长（Audio-First Frame Budget）**：
   - `scripts/tts.mjs` 按每幕 `(text, speaker, language, anchor_sha256)` 计算内容哈希缓存，未修改的分镜直接复用本地 WAV；
   - 通过 `ffprobe` 读取真实音频时长，按 `durationInFrames = Math.ceil((audioSec + pauseAfterSec) * fps)` 写入 `public/manifest.json`，Remotion 的 `<Series.Sequence>` 严格读取该帧数，实现配音与画面零错位、零截断。
2. **跨幕声纹一致性（ICL Voice Anchoring）**：
   - 相比 `CustomVoice` 逐幕随机采样导致“换人朗读”，本地服务采用 `Qwen3-TTS-12Hz-1.7B-Base-bf16` + 规范化参考锚点音频（`~/Reelduct/cache/tts/anchors/*.wav`）执行 ICL 条件生成，并配合固定随机种子与波形边沿静音修剪/防爆音淡入淡出（详见 [ADR-003](../adr/ADR-003-qwen3-tts-base-icl-voice-anchoring.md)）。
3. **自适应视觉主题与中文字体栈**：
   - 提示词默认采用高对比、通透留白的**现代编辑室浅色主题**（仅在用户明确要求“赛博/暗黑”时切暗色），强制使用 macOS 原生中文字体栈 `'PingFang SC', 'Hiragino Sans GB', 'Noto Sans CJK SC', sans-serif` 并保留底部字幕安全区。
4. **多轮对话局部迭代**：
   - 复用工作区与 `codex_thread_id` / `agy_conversation_id`，追改指令仅重改受影响组件与改动过的分镜配音，大幅缩短迭代耗时。

---

## 5. 需求边界与验收标准（DoD）

- **离线自动化用例**：
  - [`tests/test_agent_codex_and_qc.py`](../../tests/test_agent_codex_and_qc.py)：Codex/Agy JSONL 事件流解析、会话 ID 捕获、`source_bundle` 打包、缺失视频 QC 拦截。
  - [`tests/test_tts_anchoring_and_theme.py`](../../tests/test_tts_anchoring_and_theme.py)：Base-bf16 ICL 锚点缓存、HTTP 接口校验、默认浅色主题提示词回归检查。
- **质量与交付门禁**：
  - `16:9 (1920×1080)` / `9:16 (1080×1920)` / `3:4 (1080×1440)` 像素精确对齐；
  - `h264 + yuv420p + aac`，响度归一至 `-16 LUFS`；
  - 线上 HTTP `206 Partial Content` 可拖拽播放，且右侧代码检视面板完整展示 `storyboard.json` 与 `src/Video.tsx`。
