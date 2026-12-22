# Reelduct — AI Video Production & Evolution OS

AI 原生、多模态、可自进化的视频制片系统（**AI Video Production & Evolution OS**）。

在线控制台与公开作品展厅：[https://reelduct.agentrib.com/](https://reelduct.agentrib.com/)

## 6 大视频制作范式架构

| # | 范式分类 | 所属层级 | 大模型角色 | 像素/画面来源 | 核心优势 | 主要短板 | 最适合的场景 | 状态 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 原生多模态生成 | 底层生成 | 画笔（端到端） | DiT / 自回归潜空间解码 | 写实度与想象力上限高，音画同步 | 有抽卡随机性、精确排版弱、算力贵 | 广告短片、影视概念、创意素材 | 架构扩展槽 |
| 2 | 世界模型 | 底层生成 | 物理仿真引擎 | 实时视频流 / 3D 空间表达 | 物理规律、空间持久性、实时可交互 | 算力开销大、长程保真仍在演进 | 游戏原型、具身智能训练、交互体验 | 架构扩展槽 |
| 3 | 视频编辑/增强 | 底层生成 | 后期特效师 | V2V 条件重生成 | 可控性强、易融入现有实拍工作流 | 依赖高质量原素材、极端遮挡易穿帮 | 影视后期、重打光、去杂物、二创 | 架构扩展槽 |
| **4** | **代码程序化视频** | **渲染/表达层** | **程序员** | **Remotion + React + FFmpeg + 本地 Qwen3-TTS** | **帧级精确、文字图表零幻觉、易修改且便宜** | **做不了写实真人与自然复杂材质** | **科普动画、产品 Demo、数据/图文视频** | **v1 已上线** |
| 5 | MCP / Agent 编排 | 上层编排 | 导演 + 调度中枢 | 混合调度上述工具 + 剪辑器 | 能稳定交付完整长视频、兼顾质量与成本 | 链路长，依赖工作流设计与工具稳定性 | 批量化内容生产、端到端自动成片 | 架构扩展槽 |
| 6 | 数字人/驱动生成 | 垂直专项 | 表演驱动器 | 身份锁定 + 音画/姿态驱动 | 口型自然、人物高度一致、制作门槛低 | 场景与运镜相对受限 | 口播、带货、新闻播报、多语种译制 | 架构扩展槽 |

## v1 系统拓扑

- **云端控制面（`https://reelduct.agentrib.com/`）**：Python FastAPI + SQLite WAL + Fail-Closed 会话鉴权 + WebSocket 节点调度中枢 + SSE 实时事件流 + React/Vite 暗色制片控制台与公开作品展厅。
- **Mac mini 算力节点（Apple M5 Pro）**：
  - **本地 Qwen3-TTS MLX 服务**（`127.0.0.1:8791`，`mlx-community/Qwen3-TTS-12Hz-1.7B-CustomVoice-8bit`）
  - **Reelduct Agent 守护进程**：出站 WSS 连接云端，管理隔离 Remotion 工作区、驱动本机 **Codex CLI**（`codex exec --json` / `codex exec resume`）、执行音频驱动帧长同步、FFmpeg 响度归一与确定性 `ffprobe` 质量门禁，并沉淀自进化记忆规则。

## 本地开发与测试

```bash
pip install -e ".[dev]"
pytest -v tests/

# 启动本地控制面（无 PUBLIC_HOST 时自动开启本地开发免登录模式）
reelduct server --port 8787

# 启动本地算力节点 Agent
reelduct agent --server-url http://127.0.0.1:8787 --token dev-node-token
```
