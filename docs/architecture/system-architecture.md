# Reelduct 系统架构设计文档（C4 模型与通信拓扑）

本文档采用 **C4 模型（Context → Container → Component）** 与 **端到端交互时序图** 描述 Reelduct 控制面与算力节点的分层架构、安全边界与生产部署拓扑。

---

## 1. C4 Level 1：系统上下文图（System Context）

描述 Reelduct 与外部用户、本地算力硬件以及第三方云端服务之间的高层边界。

```mermaid
flowchart TB
    Operator["导演 / 管理员\n(Person)\n通过 Web 制片台策划脚本、审批渲染、管理节点与发布作品"]
    Visitor["公开访客\n(Person)\n免登录浏览精选成片展厅、播放高清视频与查看分享链接"]

    subgraph Boundary["Reelduct AI Video Production & Evolution OS"]
        Reelduct["Reelduct 平台\n(Software System)\n云端控制面 + Apple Silicon 算力节点，覆盖 5 大视频制作范式"]
    end

    ModelCloud["外部大模型与视频生成云服务\n(External System)\nOpenAI Codex / Antigravity / Qoder Token Plan / 阿里云百炼 DashScope"]
    AssetCloud["外部媒体与开源资产源\n(External System)\nPoly Haven HDRI & PBR / Hugging Face GNM v4 / 公开视频源站"]

    Operator -->|"HTTPS (Cookie Session + SSE 实时日志)"| Reelduct
    Visitor -->|"HTTPS 只读访问 (HTTP 206 Range 播放)"| Reelduct
    Reelduct -->|"CLI 调度 / 可选直连 REST API"| ModelCloud
    Reelduct -->|"HTTPS 下载 (SSRF 校验 + 权重 SHA-256 校验)"| AssetCloud
```

---

## 2. C4 Level 2：容器架构图（Container Diagram）

将 Reelduct 拆解为云端 VPS 控制面与 Mac mini 算力节点两大物理运行域及内部容器。

```mermaid
flowchart TB
    Browser["Web 浏览器 / 移动端\n(React 19 SPA)"]

    subgraph VPS["云端服务器 (Ubuntu VPS · /opt/reelduct · reelduct.service)"]
        Nginx["Nginx TLS 反向代理\n(reelduct.agentrib.com · /api/studio/uploads 500MB 流式透传)"]
        FastAPI["FastAPI Control Plane\n(Uvicorn ASGI · 127.0.0.1:8788)"]
        SQLite[("SQLite WAL Database\n(/var/lib/reelduct/reelduct.db)")]
        ArtDisk[("云端媒体与上传磁盘\n(/var/lib/reelduct/artifacts & _uploads)")]
    end

    subgraph Mac["Mac mini 算力节点 (Apple M5 Pro · ~/Reelduct · LaunchAgents)"]
        AgentDaemon["ReelductAgentDaemon\n(com.reelduct.agent · 出站 WSS + 引擎编排)"]
        TTSDaemon["本地 MLX Qwen3-TTS 服务\n(com.reelduct.tts · 127.0.0.1:8791 · Base-bf16 ICL)"]
        GhdDaemon["Ghost-Downloader-3 静默服务\n(com.reelduct.ghd --silence · 多线程/全站下载)"]
        CLIs["Director Agent CLIs\n(codex / agy / qoderclicn / 自定义 CLI)"]
        McpServers["按任务按需拉起的 stdio MCP Servers\n(blender-mcp / video-edit-mcp / digital-human-mcp)"]
        BlenderWorker["Blender 5.3.1 无头常驻 Worker\n(Metal GPU · Unix Domain Socket RPC)"]
        MediaTools["本地媒体渲染工具链\n(Remotion Node / FFmpeg VideoToolbox / MLX-Whisper)"]
        LocalStore[("节点本地目录\n(workspaces/ · avatars/ · scenes/ · cache/gnm/ · memory/evolution.json)")]
    end

    Browser -->|"HTTPS / EventSource SSE"| Nginx
    Nginx -->|"HTTP/1.1 + WS Upgrade"| FastAPI
    FastAPI --> SQLite
    FastAPI --> ArtDisk

    AgentDaemon -->|"出站 WSS /api/node/ws (Bearer Token)\n& HTTPS 上传成片 / 拉取上传原片"| Nginx
    AgentDaemon --> CLIs
    AgentDaemon --> TTSDaemon
    AgentDaemon --> GhdDaemon
    AgentDaemon --> BlenderWorker
    AgentDaemon --> MediaTools
    AgentDaemon --> LocalStore

    CLIs -->|"stdio JSON-RPC"| McpServers
    McpServers -->|"Unix Socket (/tmp/rd_*.sock)"| BlenderWorker
    McpServers --> TTSDaemon
    McpServers --> GhdDaemon
    McpServers --> MediaTools
    McpServers --> LocalStore
```

---

## 3. C4 Level 3：核心组件图（Component Diagram）

### 3.1 云端控制面组件 (`src/reelduct/server/`)

```mermaid
flowchart LR
    subgraph Routes["HTTP / WS 路由层 (routes/)"]
        RPub["public.py\n/api/health · /api/public/*"]
        RAuth["auth.py\n/api/auth/login · logout · me"]
        RStudio["studio.py\n/api/studio/projects · approve · stream · uploads · settings"]
        RNode["node.py\n/api/node/ws · /runs/{id}/artifacts · /uploads/{id}"]
    end

    subgraph CoreSrv["核心服务层"]
        AuthSvc["AuthService & LoginRateLimiter\n(scrypt + HMAC Cookie + Node Bearer)"]
        NodeHub["NodeHub\n(节点连接池 / 范式匹配调度 / SSE 扇出 / 凭证注入)"]
        DB["Database\n(SQLite WAL + RLock + 无损迁移)"]
        Storage["ArtifactStorage\n(路径穿越拦截 / 1MB 分块流式落盘)"]
    end

    RPub --> DB
    RPub --> Storage
    RAuth --> AuthSvc
    RStudio --> AuthSvc
    RStudio --> NodeHub
    RStudio --> DB
    RStudio --> Storage
    RNode --> AuthSvc
    RNode --> NodeHub
    RNode --> DB
    RNode --> Storage
    NodeHub --> DB
```

### 3.2 Mac mini 算力节点组件 (`src/reelduct/agent/`)

```mermaid
flowchart TB
    Daemon["ReelductAgentDaemon (daemon.py)\nWSS 重连退避 · 15s 能力心跳 · 单机串行任务调度 · 成片回传"]
    Cfg["AgentConfig (config.py)\n环境变量与二进制探测 · 绑定网卡防 VPN 回环"]
    Evo["EvolutionMemory (evolution.py)\n自进化规则持久化与 Prompt 注入"]

    subgraph Engines["插件化 VideoEngine 路由表 (agent/engines/)"]
        E1["ProgrammaticVideoEngine\n(programmatic_code)"]
        E2["NativeMultimodalEngine\n(native_multimodal)"]
        E3["BlenderOrchestrationEngine\n(agent_orchestration)"]
        E4["VideoEditingEngine\n(video_editing)"]
        E5["DigitalHumanEngine\n(digital_human)"]
    end

    Daemon --> Cfg
    Daemon --> Evo
    Daemon --> E1
    Daemon --> E2
    Daemon --> E3
    Daemon --> E4
    Daemon --> E5
```

---

## 4. 端到端两阶段任务执行时序图

展示从导演提交创意到审批渲染、实时日志流推送、视觉自检、确定性 QC 与成片入库播放的完整生命周期。

```mermaid
sequenceDiagram
    autonumber
    actor Operator as 导演 (Web UI)
    participant StudioAPI as FastAPI Studio API
    participant Hub as NodeHub (WSS/SSE)
    participant Agent as Mac mini Agent
    participant Engine as 对应范式 VideoEngine
    participant CLI_MCP as Director CLI + MCP + 本地运行时

    Note over Operator,CLI_MCP: Stage 1：脚本 / 表演 / 剪辑蓝图策划（不消耗重渲染/生视频额度）
    Operator->>StudioAPI: POST /api/studio/projects (mode="script", options)
    StudioAPI->>Hub: 入库 Project/Run(queued) -> try_dispatch()
    Hub-->>Agent: WSS run.dispatch (mode="script", evolution_rules)
    Operator->>StudioAPI: GET /api/studio/runs/{run_id}/stream (SSE)
    Agent-->>Hub: WSS run.started
    Agent->>Engine: execute(dispatch, emit, cancel_event)
    Engine->>CLI_MCP: 策划分镜/体检源片 -> 写入 storyboard.json
    CLI_MCP-->>Engine: 流式 JSONL 事件
    Engine-->>Hub: WSS run.event -> SSE 实时推送至浏览器
    Agent-->>Hub: WSS run.completed (mode="script", storyboard)
    Hub-->>Operator: SSE done (项目进入 script_review 待审批态)

    Note over Operator,CLI_MCP: 人工审阅阶段：支持页内逐幕编辑 (PUT /script) 或对话追改 (POST /messages)
    Operator->>StudioAPI: POST /api/studio/projects/{id}/approve (已确认 storyboard)
    StudioAPI->>Hub: 锁定脚本，创建 Run(mode="render") 并按需注入密文凭证
    Hub-->>Agent: WSS run.dispatch (mode="render", approved_storyboard, provider_credentials)

    Note over Operator,CLI_MCP: Stage 2：确定性资产合成、视觉自检、渲染封装与 QC 门禁
    Agent->>Engine: execute(dispatch, emit, cancel_event)
    Engine->>CLI_MCP: 启动本地 MCP/Worker -> TTS/对齐/建模/剪辑 -> 拼图视觉自检 -> Metal/FFmpeg 渲染
    Engine->>Engine: inspect_video_qc() 确定性媒体门禁校验 (h264/yuv420p/aac/画幅/时长)
    Agent->>StudioAPI: POST /api/node/runs/{run_id}/artifacts (Multipart 流式回传 MP4/Poster/QC/源码)
    Agent-->>Hub: WSS run.completed (mode="render", artifact_id, qc)
    Hub-->>Operator: SSE done (项目进入 ready，支持 HTTP 206 在线播放与一键发布展厅)
```

---

## 5. 安全边界与生产隔离设计

1. **Fail-Closed 鉴权模型**：
   - 当配置 `REELDUCT_PUBLIC_HOST`（如 `reelduct.agentrib.com`）时，`/api/studio/*` 全量强制校验 `HttpOnly + Secure + SameSite=Lax` 的 HMAC-SHA256 签名 Cookie；`/api/docs` 自动关闭；公开端仅暴露 `/api/public/showcase` 与已显式发布（`published=1`）作品的 `final.mp4` / `poster.jpg`。
   - 登录接口受 `LoginRateLimiter` 保护（单 IP 5 分钟最多 10 次失败、全局最多 40 次），密码采用加盐 `scrypt (N=16384, r=8, p=1)` 与常量时间比对。
2. **算力节点零入站端口 & 凭证最小暴露**：
   - Mac mini 仅主动发起出站 WSS（`Authorization: Bearer <REELDUCT_NODE_TOKEN>`），不监听公网端口；支持 `REELDUCT_BIND_IFACE` 绑定物理出口网卡绕过 VPN 回环。
   - 阿里云百炼 API Key 与下载器 Cookie 仅存于云端 `provider_settings` 表，API 查询仅返回脱敏掩码（`sk-sp-****...`），仅在任务派发瞬间通过加密 WSS `provider_credentials` 字段按需注入内存，严禁写入工作区 JSON 或回传日志。
3. **路径穿越与 SSRF 防护**：
   - `ArtifactStorage` 与 `AvatarStore` 均使用严格白名单正则校验段名并检查 `resolve()` 后的父目录归属。
   - `validate_download_url()` 强制仅允许 `http/https` 且解析 DNS 拦截环回、私网与云元数据地址（如 `169.254.169.254`、`127.0.0.1`、`10.0.0.0/8`、`192.168.0.0/16`）。
4. **同机共存严格隔离**：
   - 云端仅操作 `/opt/reelduct`、`/var/lib/reelduct`、`/etc/systemd/system/reelduct.service` 与 Reelduct 专属 Nginx vhost；Mac mini 仅操作 `~/Reelduct/` 与 `com.reelduct.*` LaunchAgents，严格保留宿主机其他业务及 TLS 证书。
