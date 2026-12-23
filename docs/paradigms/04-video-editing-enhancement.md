# 范式 4：视频编辑/增强技术文档 (`video_editing`)

## 1. 范式定位与适用场景

- **范式标识**：`video_editing`（底层生成 / 后期处理 · 大模型角色：**后期剪辑师 + 视觉增强导演**）
- **像素/画面来源**：视频链接（可插拔 **Ghost-Downloader-3** 高速下载）或本地流式上传（≤500 MB） + 本地 `FFmpeg VideoToolbox` / `MLX-Whisper` / `Qwen3-TTS` 确定性增强管线
- **核心优势**：可控性极强、零抽卡保留原片主体、支持 Before/After 4 时间点视觉自检，天然适配实拍精修与社媒二创。
- **能力边界**：聚焦本地核心增强闭环（剪辑变速、横转竖构图、电影调色、降噪防抖、去水印、广播级人声增强、AI 重配音与字幕）；大幅跨镜头重绘需后续外挂 V2V 模型。

---

## 2. 双源摄入与本地后期增强架构

```mermaid
flowchart TB
    subgraph Ingest["源视频双入口摄入"]
        URL["通道 A：粘贴视频链接 URL\n(SSRF URL 安全校验)"] --> Registry["DownloaderRegistry 可插拔下载链\nGhost-Downloader-3 (默认) -> yt-dlp -> HTTP 直链 / 自定义 JSON 插件"]
        Upload["通道 B：本地视频上传 (≤500MB)\nNginx 流式透传 -> POST /api/studio/uploads/video"] --> Pull["Mac mini 鉴权拉取\nGET /api/node/uploads/{upload_id}"]
        Registry --> Src["workspaces/{project_id}/source/input.mp4"]
        Pull --> Src
    end

    subgraph S1["Stage 1：本地多模态体检与剪辑蓝图"]
        Src --> Analyze["analyzer.py 原片体检\nffprobe 技术参数 + 响度/静音检测 + 时间戳 overview_sheet.jpg"]
        Src --> Whisper["Apple Silicon 本地 mlx-whisper\n自动生成带时间戳逐字稿"]
        Analyze --> Codex1["Codex CLI (gpt-6.3-astra)\n-i overview_sheet.jpg 多模态看图策划蓝图"]
        Whisper --> Codex1
        Codex1 --> SB["storyboard.json\n(source_info / enhancement_plan / scenes 时间片段)"]
    end

    subgraph S2["Stage 2：12 工具本地后期 MCP 闭环与视觉对比"]
        SB -->|"导演审批锁定"| Codex2["Codex CLI 挂载 reelduct video-edit-mcp"]
        Codex2 --> Ops["editor_ops.py 确定性 FFmpeg 管线\n剪辑拼接 -> 画幅重构 -> 调色/降噪/防抖 -> 去水印 -> 音频增强/TTS -> ASS 字幕"]
        Ops --> Cmp["compare_before_after\n生成 4 时间点原片 vs 成片对比图 (ImageContent)"]
        Cmp --> Codex2
        Codex2 --> Final["finalize_and_qc() -> H.264 / yuv420p / -16 LUFS / poster.jpg"]
    end
```

---

## 3. 核心模块与可插拔下载器类图

```mermaid
classDiagram
    class VideoEditingEngine {
        +str paradigm_code = "video_editing"
        +execute(dispatch, emit, cancel_event) EngineResult
        -_acquire_source_video(dispatch, ws, env, emit) tuple
    }

    class MediaDownloaderAdapter {
        <<abstract>>
        +str plugin_id
        +str label
        +probe(env)* DownloaderPluginInfo
        +download(url, dest_dir, env, headers, emit)* DownloadResult
    }

    class DownloaderRegistry {
        +list~MediaDownloaderAdapter~ adapters
        +probe_all(env) list~DownloaderPluginInfo~
        +download(url, dest_dir, plugin_id, env, headers, emit) DownloadResult
    }

    class GhostDownloaderAdapter {
        +str plugin_id = "ghost_downloader"
        +probe(env)
        +download(...)
    }

    class YtDlpAdapter {
        +str plugin_id = "yt_dlp"
    }

    class DirectHttpAdapter {
        +str plugin_id = "direct_http"
    }

    class CustomCliDownloaderAdapter {
        +Path config_path
        +load_custom_plugins(agent_home) list
    }

    class SourceAnalyzer {
        <<module>>
        +probe_video_full(video_path) dict
        +extract_contact_sheet(video_path, out_path, count) Path
        +transcribe_audio_whisper(video_path, language) dict
    }

    class EditorOps {
        <<module>>
        +cut_and_splice(...)
        +reframe_video(...)
        +enhance_visuals(...)
        +mask_watermark(...)
        +process_audio(...)
        +burn_subtitles(...)
        +build_before_after_comparison(...)
        +finalize_and_qc(...)
    }

    VideoEditingEngine --> DownloaderRegistry
    VideoEditingEngine --> SourceAnalyzer
    VideoEditingEngine ..> EditorOps : 通过 reelduct video-edit-mcp 调用
    DownloaderRegistry o-- MediaDownloaderAdapter
    MediaDownloaderAdapter <|-- GhostDownloaderAdapter
    MediaDownloaderAdapter <|-- YtDlpAdapter
    MediaDownloaderAdapter <|-- DirectHttpAdapter
    MediaDownloaderAdapter <|-- CustomCliDownloaderAdapter
```

---

## 4. 本地后期 MCP 工具目录 (`reelduct video-edit-mcp` · 12 工具)

| 工具名 | 所属环节 | 核心能力 |
| :--- | :--- | :--- |
| `get_edit_workspace_state` | 状态查询 | 返回 `source_analysis.json`、已审批 `storyboard.json` 与当前工作版本视频路径 |
| `download_media_from_url` | 素材扩展 | 复用 `DownloaderRegistry` 按需下载外部 B-Roll 或辅助素材（带 SSRF 校验） |
| `extract_storyboard_sheet` | 视觉审阅 | 按指定帧数抽取带时间戳的关键帧拼图并返回 MCP `ImageContent` |
| `transcribe_source_audio` | 语音识别 | 本地 `mlx-whisper` 转写并输出分句时间戳 |
| `cut_and_splice_video` | 剪辑变速 | 按 `[start_sec, end_sec, speed]` 精确切片、可选去静音与无缝拼接 |
| `reframe_video_ratio` | 画幅重构 | `16:9` / `9:16` / `3:4` 重构（支持 `blur_bg` 柔焦背景填充、`smart_crop`、`letterbox`） |
| `enhance_video_visuals` | 调色增强 | 4 套预设（`natural_clean` / `warm_cinema` / `cool_tech` / `vivid_commercial`）+ `hqdn3d` 降噪 + `vidstab` 防抖 + `unsharp` 锐化 |
| `mask_or_blur_watermark` | 去水印 | 按归一化/像素坐标对角标水印执行 `delogo` 或区域高斯模糊修复 |
| `enhance_or_dub_audio` | 音频重制 | 原声高通降噪 + `-16 LUFS` 归一、保留原声、本地 `Qwen3-TTS` 替换全片配音或压低原声叠加解说 |
| `burn_subtitles` | 字幕烧录 | 生成 ASS 样式字幕（`clean_zh` / `viral_bold` / `bilingual`）并硬烧至底部安全区 |
| `compare_before_after` | 视觉自检 | 生成 4 时间点原片 vs 增强版并排对比拼图并回传 `ImageContent` 供 `gpt-6.3-astra` 验收 |
| `finalize_and_qc` | 终检封装 | 统一封装为 `h264/yuv420p/aac`、生成 `poster.jpg` 并通过 `inspect_video_qc()` 门禁 |

---

## 5. 关键工程与安全设计

1. **Ghost-Downloader-3 常驻静默集成（详见 [ADR-005](../adr/ADR-005-pluggable-downloaders-and-local-editing.md)）**：在 Mac mini 以 LaunchAgent `com.reelduct.ghd` 常驻运行 `Ghost-Downloader-3 --silence`，加载 14 个扩展包（B 站、yt-dlp、M3U8、HTTP、FFmpeg、GitHub 等），支持多线程分片下载并自动回退至 `yt-dlp` / HTTP 直链。
2. **500 MB 零内存峰值流式上传**：云端 Nginx 为 `/api/studio/uploads/` 单独设置 `client_max_body_size 500m; proxy_request_buffering off;`，FastAPI 以 `1 MB` 分块落盘至 `_uploads/`，算力节点通过 Bearer Token 拉取，不撑爆轻量 VPS 内存。
3. **SSRF 与 Cookie 隐私保护**：所有外部 URL 强制校验公网协议与 IP 合法性；可选站点 Cookie（如高码率登录态）仅加密保存在云端 `provider_settings`，派发时注入内存且永不明文回显。

---

## 6. 验收标准（DoD）

- **离线自动化用例**：[`tests/test_video_editing.py`](../../tests/test_video_editing.py)（6 项测试覆盖 SSRF 拦截、Mock `ghd` + 自定义插件热插拔、流式上传与节点拉取、真实 FFmpeg 全套后期处理 + Mock TTS 重配 + ASS + Before/After + QC、真实 `stdio` 12 工具 MCP 握手与 `ImageContent`、Mock Codex 两阶段引擎）。
- **生产真机门禁**：
  - 同时验证 **URL 下载（Ghost-Downloader-3）** 与 **本地文件流式上传** 双入口；
  - 产出 `Before/After` 对比图无画面裁切异常，人声响度稳定在 `-16 LUFS` 附近，HTTP `206 Partial Content` 可播。
