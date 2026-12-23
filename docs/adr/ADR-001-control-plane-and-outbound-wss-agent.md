# ADR-001：云端轻控制面 + 算力节点出站 WSS 反向长连接架构

- **状态**：Accepted
- **日期**：2026-12-22
- **涉及组件**：`src/reelduct/server/hub.py`、`src/reelduct/server/routes/node.py`、`src/reelduct/agent/daemon.py`、`src/reelduct/core/protocol.py`

## 1. 背景与问题陈述

Reelduct 的核心算力节点为部署在内网/家庭宽带环境中的 Apple M5 Pro Mac mini（运行 Codex CLI、MLX Qwen3-TTS、Remotion、Blender 5.3 Metal GPU 等重算力工具），而用户需要随时随地通过公网浏览器（`https://reelduct.agentrib.com/`）控制该节点并公开分享高清成片。

核心矛盾在于：
1. 云端 VPS 具备稳定公网 IP 与 TLS 证书，但不具备 Apple Silicon 统一内存 GPU，且与宿主机其他线上业务共存；
2. Mac mini 算力充沛，但位于 NAT 后方，缺乏公网固定 IP，且不能因端口映射引入内网安全风险；
3. 浏览器需要毫秒级实时观察远程 Agent 的执行进度，且刷新页面不能丢失日志。

## 2. 备选方案对比

| 方案 | 优点 | 缺点 | 结论 |
| :--- | :--- | :--- | :--- |
| **A. 云端直接反向代理到内网 Mac mini（frp / Tailscale Funnel）** | 架构简单，单进程 | 暴露 Mac mini 本地服务风险大；Mac mini 休眠或断网时整站不可用，展厅页与历史项目无法访问 | 淘汰 |
| **B. 全部重算力迁移至云端 GPU 服务器** | 无跨网通信 | 云端 GPU 租赁成本极高，无法利用自有 M5 Pro 与本地已授权 CLI 环境 | 淘汰 |
| **C. 云端轻量控制面（FastAPI + SQLite WAL）+ 算力节点出站 WSS 反向长连接（本决策）** | Mac mini 零公网入站端口；节点离线时公开展厅与历史项目仍 100% 在线；天然支持未来横向接入多台算力节点 | 需要设计双向协议、断线重连与成片流式回传 | **采纳** |

## 3. 决策详情

1. **控制面职责**：运行在轻量云 VPS，托管 React SPA、SQLite WAL 状态机、Fail-Closed 会话鉴权、公开展厅与成片 HTTP Range 206 静态流服务。
2. **算力节点出站 WSS**：`ReelductAgentDaemon` 携带 `Authorization: Bearer <REELDUCT_NODE_TOKEN>` 主动向 `/api/node/ws` 建立加密 WSS 长连接，启动时上报 `NodeHelloMessage`（硬件、已激活范式、CLI/模型、Blender/GNM/TTS/下载器能力），此后每 15 秒发送 `NodeHeartbeatMessage`；断线自动指数退避重连，并支持 `REELDUCT_BIND_IFACE` 绑定出口网卡规避本地 VPN 回环。
3. **浏览器实时观测（SSE + 序号重放）**：节点回传的 `RunEventMessage` 持久化写入 `run_events(run_id, seq)` 并通过 `NodeHub` 实时扇出至浏览器 `EventSource(/api/studio/runs/{run_id}/stream?after_seq=N)`，支持刷新无损重放。
4. **成片流式回传**：渲染完成后 Agent 通过 `POST /api/node/runs/{run_id}/artifacts` 以 Multipart 形式回传 `final.mp4`、`poster.jpg`、`qc.json`、`storyboard.json` 与 `source_bundle.json`。

## 4. 影响与验证

- **正向收益**：公网零暴露 Mac mini 内网；云端单机内存占用极低，同机共存业务零干扰；节点重启或网络抖动后数秒自动恢复在线状态。
- **代价与约束**：需严格控制单次任务执行超时与节点断线清理逻辑（`NodeHub.unregister_node()` 自动将运行中任务标为 `failed` 防前端永久卡死）。
- **验证证据**：[`tests/test_server_studio_and_hub.py`](../../tests/test_server_studio_and_hub.py) 全链路覆盖 WSS 注册、派发、SSE 推送、成片上传与多轮追改；生产节点 `mac-mini-m5pro` 持续稳定在线。
