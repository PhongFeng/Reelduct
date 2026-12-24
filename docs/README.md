# Reelduct 研发文档中心

本目录沉淀 Reelduct（**AI Video Production & Evolution OS**）的完整研发技术文档，面向架构评审、跨模块协作、新范式扩展与生产验收。

## 文档地图

### 1. 系统架构与核心模型 (`docs/architecture/`)
| 文档 | 核心内容 | 包含图表 |
| :--- | :--- | :--- |
| [system-architecture.md](architecture/system-architecture.md) | 系统边界、C4 Level 1/2/3 架构设计、云端↔算力节点双向协议、安全模型与双机部署拓扑 | Mermaid C4 上下文/容器/组件图、WSS/SSE 时序图 |
| [domain-and-data-model.md](architecture/domain-and-data-model.md) | 领域对象与引擎继承体系、SQLite WAL 9 表结构（含统一资产库）、项目与任务状态机、API 接口汇总 | Mermaid 类图 (`classDiagram`)、ER 图 (`erDiagram`)、状态机 (`stateDiagram-v2`) |
| [feature-spec-and-acceptance.md](architecture/feature-spec-and-acceptance.md) | 复杂功能从需求（PRD/RFC）→ 技术设计 → 离线/真机验收（DoD）的统一研发规范与模板 | Mermaid 研发交付流程图 + 验收门禁矩阵 |

### 2. 五大视频制作范式独立技术文档 (`docs/paradigms/`)
| 编号 | 范式文档 | 对应引擎目录 | 核心技术栈 |
| :--- | :--- | :--- | :--- |
| 01 | [代码程序化视频](paradigms/01-programmatic-code.md) | `src/reelduct/agent/engines/programmatic/` | Codex / Antigravity CLI, Remotion, React, Qwen3-TTS ICL, FFmpeg |
| 02 | [原生多模态生成](paradigms/02-native-multimodal.md) | `src/reelduct/agent/engines/native_multimodal/` | Qoder CN CLI, Wan 3.0 / HappyWan, 百炼 Token Plan / 直连 API, FFmpeg |
| [03](paradigms/03-agent-orchestration-blender.md) | [MCP / Agent 编排（Blender 3D）](paradigms/03-agent-orchestration-blender.md) | `src/reelduct/agent/engines/blender_orchestration/` | Blender 5.3 Metal 无头 Worker, 15 工具 MCP（含资产库复用）, Codex 概念图, Poly Haven, Qwen3-TTS |
| 04 | [视频编辑/增强](paradigms/04-video-editing-enhancement.md) | `src/reelduct/agent/engines/video_editing/` | 可插拔 Ghost-Downloader-3, 500MB 流式上传, MLX-Whisper, 12 工具后期 MCP |
| 05 | [数字人/驱动生成（VRoid VRM 虚拟人）](paradigms/05-digital-human-gnm.md) | `src/reelduct/agent/engines/digital_human/` | VRoid .vrm, 自定义 .glb/.fbx, 4K AI 虚拟摄影棚 + HDRI, 跨骨架表演层, 15 工具 MCP |

### 3. 架构决策记录 (`docs/adr/`)
| 编号 | 决策主题 | 状态 |
| :--- | :--- | :--- |
| [ADR-001](adr/ADR-001-control-plane-and-outbound-wss-agent.md) | 云端轻控制面 + 算力节点出站 WSS 反向长连接架构 | Accepted |
| [ADR-002](adr/ADR-002-two-stage-script-approval-workflow.md) | 两阶段解耦审批制片流与音频驱动自然时长 | Accepted |
| [ADR-003](adr/ADR-003-qwen3-tts-base-icl-voice-anchoring.md) | 本地 Qwen3-TTS Base-bf16 + 参考音频 ICL 声纹锚定 | Accepted |
| [ADR-004](adr/ADR-004-headless-blender53-unix-socket-mcp.md) | Blender 5.3 无头常驻进程 + Unix Socket RPC + 标准 stdio MCP 解耦 | Accepted |
| [ADR-005](adr/ADR-005-pluggable-downloaders-and-local-editing.md) | 可插拔下载器插件注册表（Ghost-Downloader-3 优先）与本地增强闭环 | Accepted |
| [ADR-006](adr/ADR-006-gnm-v4-openxr-pca-reusable-avatars.md) | Google GNM v4 纯 NumPy 跨拓扑口型求解与资产/表演分离架构 | Accepted |
| [ADR-007](adr/ADR-007-mpfb2-vrm-25d-virtual-studio.md) | 数字人 2.0 虚拟主播架构（VRoid .vrm + 2.5D 虚拟制片影棚）与写实轨道退场决策 | Accepted |
| [ADR-008](adr/ADR-008-unified-asset-library.md) | 统一可视化资产库与跨范式 3D / 影棚复用架构 | Accepted |
| [ADR-009](adr/ADR-009-virtual-idol-dance-mv-pipeline.md) | 虚拟偶像 3D 歌舞舞台与本地视频转 3D 动捕管线（方案 A + C） | Accepted |

---

## 文档维护约定

1. **代码即事实源**：文档中的文件路径、类名、MCP 工具名、API 路由与数据库字段必须与代码仓库严格一致；每次合入新范式或变更表结构时同步更新对应文档与 ER 图。
2. **重大架构变更必写 ADR**：凡涉及跨组件协议、外部运行时选型、安全边界或不可逆存储格式的设计，必须新增 `docs/adr/ADR-XXX-*.md`。
3. **复杂需求先规范后开发**：新复杂功能启动前，按 [feature-spec-and-acceptance.md](architecture/feature-spec-and-acceptance.md) 明确需求边界、技术方案与可量化验收指标（含离线 Mock 用例与真机 E2E 门禁）。
