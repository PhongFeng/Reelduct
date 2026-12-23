# Reelduct 架构决策记录（Architecture Decision Records, ADR）

本目录按照轻量 **MADR（Markdown Architectural Decision Records）** 规范记录 Reelduct 演进过程中的关键不可逆或高影响技术决策，帮助后续研发理解“为什么这么设计”而不仅是“现在长什么样”。

## ADR 目录

| 编号 | 决策主题 | 状态 | 日期 | 关键影响模块 |
| :--- | :--- | :--- | :--- | :--- |
| [ADR-001](ADR-001-control-plane-and-outbound-wss-agent.md) | 云端轻控制面 + 算力节点出站 WSS 反向长连接架构 | Accepted | 2026-12-22 | `server/hub.py`, `agent/daemon.py`, `core/protocol.py` |
| [ADR-002](ADR-002-two-stage-script-approval-workflow.md) | 两阶段解耦审批制片流与音频驱动自然时长 | Accepted | 2026-12-22 | `server/routes/studio.py`, `StudioWorkspace.tsx`, 全部 5 引擎 |
| [ADR-003](ADR-003-qwen3-tts-base-icl-voice-anchoring.md) | 本地 Qwen3-TTS Base-bf16 + 参考音频 ICL 声纹锚定 | Accepted | 2026-12-22 | `agent/tts_service.py`, `templates/programmatic-remotion/scripts/tts.mjs` |
| [ADR-004](ADR-004-headless-blender53-unix-socket-mcp.md) | Blender 5.3 无头常驻进程 + Unix Socket RPC + 标准 stdio MCP 解耦 | Accepted | 2026-12-23 | `blender_orchestration/*`, `digital_human/*` |
| [ADR-005](ADR-005-pluggable-downloaders-and-local-editing.md) | 可插拔下载器插件注册表（Ghost-Downloader-3 优先）与本地流式增强闭环 | Accepted | 2026-12-23 | `video_editing/*`, `server/storage.py`, `deploy/server/reelduct.nginx` |
| [ADR-006](ADR-006-gnm-v4-openxr-pca-reusable-avatars.md) | Google GNM v4 纯 NumPy 跨拓扑口型求解与资产/表演分离永久角色库 | Accepted | 2026-12-23 | `digital_human/*`, `agent/daemon.py`, `StudioWorkspace.tsx` |

## 状态定义与新增约定

- **Proposed**：提案评审中，尚未合入主干。
- **Accepted**：已评审通过并在生产落地验证。
- **Superseded by ADR-XXX**：被更新的架构决策取代（保留历史文档不删除，仅更新状态并附链接）。
- 新增重大决策时按顺序编号 `ADR-00N-kebab-case-title.md` 并同步登记至上表。
