# 范式 2：原生多模态生成技术文档 (`native_multimodal`)

## 1. 范式定位与适用场景

- **范式标识**：`native_multimodal`（底层生成 · 大模型角色：**画笔 / 端到端生成器**）
- **像素/画面来源**：`Qoder CN CLI (Token Plan)` 或 `阿里云百炼 / DashScope Direct API` → `HappyWan` / `HappyWan Prime` / `Wan 3.0` / `Wan 3.0 Prime`
- **核心优势**：写实度、光影物理质感与镜头想象力上限高，支持模型原生音画同步直出。
- **能力边界**：擅长品牌广告短片、影视概念预告、自然微距与写实空镜素材；文字图表精确排版弱于范式 1，且受生成模型随机性影响。

---

## 2. 端到端双通道架构与时序流程

```mermaid
flowchart TB
    subgraph S1["Stage 1：影视分镜策划 (零视频额度消耗)"]
        User["导演输入创意与画幅/清晰度/模型偏好"] --> QoderLLM["Qoder CN CLI 通用大模型\n(Qwen4-Max / Auto / DeepSeek-V4-Pro / MiniMax-M4)"]
        QoderLLM --> SB["生成影视级 storyboard.json\n(shots: video_prompt / camera_motion / audio_cue / duration_sec / mode)"]
        SB --> Approve["导演在 Web 制片台逐镜审阅与微调"]
    end

    subgraph S2["Stage 2：双通道视频生成 + 镜头拼接封装"]
        Approve --> Router{"video_provider\n通道路由"}
        Router -- "qoder_agent (默认 · Token Plan)" --> QA["Qoder Agent + 内置 VideoGen 插件\n(templates/native-multimodal/plugin)"]
        QA --> Extract["智能提取真实视频下载 URL\n(过滤文档/定价链接 · 自动检索取回)"]

        Router -- "direct_api (百炼 API Key 直连)" --> DS["DashScopeVideoClient\n(token-plan / dashscope / custom endpoint)"]
        DS --> AsyncPoll["提交异步任务 -> 轮询状态 -> 下载 MP4"]

        Extract --> Clips["本地 clips/shot_XX.mp4 缓存\n(按镜头 prompt 哈希复用未改动镜头)"]
        AsyncPoll --> Clips
        Clips --> AudioOpt{"native_audio_mode"}
        AudioOpt -- "native_audio" --> Assemble["assembler.py\nFFmpeg 统一分辨率/帧率拼接与响度归一"]
        AudioOpt -- "tts_voiceover" --> TTS["本地 Qwen3-TTS 合成中文旁白叠加"] --> Assemble
        AudioOpt -- "silent" --> Assemble
        Assemble --> QC["inspect_video_qc() -> 上传成片与脱敏清单"]
    end
```

---

## 3. 核心模块、模型映射与凭证安全

### 3.1 模块类图

```mermaid
classDiagram
    class NativeMultimodalEngine {
        +str paradigm_code = "native_multimodal"
        +bool videogen_supports_model_arg
        +execute(dispatch, emit, cancel_event) EngineResult
        -_run_qoder_channel(...)
        -_run_direct_api_channel(...)
    }

    class QoderRunner {
        <<module>>
        +run_qoder_exec(qoder_bin, workspace, prompt, model, plugin_dir, session_id, ...)
        +extract_media_urls(text) list~str~
    }

    class DashScopeVideoClient {
        <<client>>
        +str api_key
        +str base_url
        +submit_video_task(model, prompt, size, duration, ...) str
        +poll_task(task_id) dict
        +download_video(url, dest_path) Path
    }

    class NativeAssembler {
        <<module>>
        +assemble_native_video(clips, out_video, out_poster, width, height, audio_mode, ...) QCReport
    }

    NativeMultimodalEngine --> QoderRunner : Stage 1 脚本 + 通道 A VideoGen
    NativeMultimodalEngine --> DashScopeVideoClient : 通道 B 直连异步生成
    NativeMultimodalEngine --> NativeAssembler : 多镜标准化拼接与封装
```

### 3.2 支持的视频模型映射表 (`NATIVE_VIDEO_MODELS`)

| 内部模型 ID | 展示名称 | Qoder Agent 标识 | 直连 API 模型 ID | 单镜时长上限 |
| :--- | :--- | :--- | :--- | :--- |
| `happywan` | HappyWan · 旗舰全能音画 | `video_happywan` | `happywan` | 45s |
| `happywan_prime` | HappyWan Prime · 精修电影版 | `video_happywan_prime` | `happywan-prime` | 45s |
| `wan` | Wan 3.0 · 通用均衡版 | `video_wan` | `wan3.0-video` | 30s |
| `wan_prime` | Wan 3.0 Prime · 高清增强版 | `video_wan_prime` | `wan3.0-video-prime` | 30s |

> 直连模式下还支持在算力节点抽屉中配置 `default_model_override`（例如覆盖为 `wan2.6-t2v` 或特定业务空间模型 ID）。

### 3.3 源码与插件清单

| 路径 | 职责 |
| :--- | :--- |
| [`src/reelduct/agent/engines/native_multimodal/engine.py`](../../src/reelduct/agent/engines/native_multimodal/engine.py) | 两阶段编排、双通道路由、镜头级缓存与异常检索恢复 |
| [`src/reelduct/agent/engines/native_multimodal/qoder_runner.py`](../../src/reelduct/agent/engines/native_multimodal/qoder_runner.py) | 驱动 `qoderclicn`、解析 `stream-json` 与媒体链接安全提取 |
| [`src/reelduct/agent/engines/native_multimodal/dashscope_video.py`](../../src/reelduct/agent/engines/native_multimodal/dashscope_video.py) | 阿里云百炼 / Token Plan 直连异步生视频客户端与 `mask_secret_text` 脱敏 |
| [`src/reelduct/agent/engines/native_multimodal/assembler.py`](../../src/reelduct/agent/engines/native_multimodal/assembler.py) | FFmpeg 多镜头画幅统一、音轨合成与确定性封装 |
| [`templates/native-multimodal/plugin/`](../../templates/native-multimodal/plugin/) | Qoder CN 专用技能插件（`.qoder-plugin/plugin.json` + `SKILL.md`） |

---

## 4. 关键工程与安全设计

1. **只写密文凭证管理**：直连 API Key 可通过 Web 算力抽屉保存至云端 `provider_settings` 表，或配置于 Mac mini 本地 `REELDUCT_VIDEO_API_KEY`；API 响应仅返回 `sk-sp-****...` 掩码，派发时通过加密 WSS `provider_credentials` 注入内存，且 `source_bundle.json` 生成前强制经过 `mask_secret_text()` 清洗。
2. **审批前零额度校验**：Stage 1 仅需 Qoder 通用大模型，即使尚未配置直连 API Key 仍可先策划与修改分镜；仅在 Stage 2 选择 `direct_api` 且云端/节点均无 Key 时由 `_check_direct_api_ready()` 友好阻断并引导配置。
3. **防误抓链接过滤**：`qoder_runner.py` 内的 URL 提取器显式过滤帮助文档、价格页及非视频链接，防止 Agent 回复中的参考链接被误下载。

---

## 5. 验收标准（DoD）

- **离线自动化用例**：[`tests/test_native_multimodal.py`](../../tests/test_native_multimodal.py)（6 项测试覆盖模型/尺寸映射、Mock Qoder 流式 VideoGen 与会话捕获、误抓链接过滤、Mock DashScope 异步提交/轮询/下载、双镜头 FFmpeg 拼接 QC、云端直连 API Key 密文掩码安全）。
- **生产真机门禁**：
  - 节点在线上报 `qoder_authenticated=True`、`qoder_videogen_available=True` 及（配置后）`direct_video_api_configured=True`；
  - 完整跑通 Stage 1 分镜 → 审批 → Stage 2 真实视频生成与拼接封装，HTTP `206 Partial Content` 可播且音画同步无截断。
