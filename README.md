# Reelduct — AI Video Production & Evolution OS

AI 原生、多模态、可自进化的视频制片操作系统（**AI Video Production & Evolution OS**）。

在线控制台与公开作品展厅：[https://reelduct.agentrib.com/](https://reelduct.agentrib.com/)

---

## 1. 核心理念与系统概览

Reelduct 面向**真实交付、可复现、可迭代**的工程级视频生产而构建，核心架构遵循三大原则：

1. **五范式统一调度**：通过统一的插件化 `VideoEngine` 抽象与云端控制面，在同一工作台按内容属性路由至最合适的渲染或生成引擎（代码程序化、原生多模态、Blender 3D MCP 编排、本地后期编辑增强、Google GNM 3D 数字人）。
2. **脚本先行、两阶段审批**：所有范式统一解耦为「**Stage 1：策划分镜/蓝图（不消耗渲染或生成额度）** → **人工审阅/页内逐句编辑** → **Stage 2：锁定蓝图执行合成、视觉自检与确定性 QC 门禁**」，由内容与真实语速自然决定成片时长。
3. **控制面与算力节点分离**：云端控制面（轻量 VPS）负责 Web UI、Fail-Closed 鉴权、任务编排、SSE 实时日志与成片托管；Apple Silicon Mac mini 算力节点通过**出站 WSS 长连接**主动接入云端，本地执行 Agent CLI、MLX 语音/转写、Blender 5.3 Metal GPU、Remotion 与 FFmpeg 渲染，彻底免除家庭/内网公网端口暴露。

### 五大视频制作范式矩阵（全线激活）

| 范式分类 | 范式标识 (`code`) | 所属层级 | 大模型角色 | 像素 / 画面来源 | 核心优势 | 最适合的场景 | 独立技术文档 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **代码程序化视频** | `programmatic_code` | 渲染/表达层 | 程序员 | Remotion + React + FFmpeg + 本地 Qwen3-TTS | 帧级精确、文字图表零幻觉、易修改且成本极低 | 科普动画、产品 Demo、数据简报 | [01-programmatic-code.md](docs/paradigms/01-programmatic-code.md) |
| **原生多模态生成** | `native_multimodal` | 底层生成 | 画笔（端到端） | Qoder CN CLI / 百炼直连 API → Wan 3.0 / HappyWan | 写实度与想象力上限高，支持原生音画同步 | 广告短片、影视概念、写实创意素材 | [02-native-multimodal.md](docs/paradigms/02-native-multimodal.md) |
| **MCP / Agent 编排** | `agent_orchestration` | 上层编排 | 3D 总导演 + 调度中枢 | Blender 5.3 无头引擎 + 概念参考图 + Poly Haven + 音频驱动 | 角色与空间跨镜一致、全流程可控、支持增量精修 | 3D 角色短片、机甲/产品演示、风格化动画 | [03-agent-orchestration-blender.md](docs/paradigms/03-agent-orchestration-blender.md) |
| **视频编辑/增强** | `video_editing` | 底层生成 | 后期剪辑师 + 增强导演 | 视频 URL（Ghost-Downloader-3）/ 本地上传 + 本地 FFmpeg / Whisper / TTS | 零抽卡保留原片主体、支持 Before/After 视觉自检 | 高光精剪、电影调色降噪、横转竖二创、字幕配音 | [04-video-editing-enhancement.md](docs/paradigms/04-video-editing-enhancement.md) |
| **数字人/驱动生成** | `digital_human` | 垂直专项 | 装扮师 + 场景美术 + 表演导演 | Google GNM Body v4 + Blender 5.3 + 中文音素强对齐 | 人物身份跨场景永久复用、15 种中文口型与 20+ 关键词手势精准同步 | 知识口播、科技主持、产品讲解、品牌宣讲 | [05-digital-human-gnm.md](docs/paradigms/05-digital-human-gnm.md) |

---

## 2. 系统总体架构（C4 容器视图概览）

```mermaid
flowchart TB
    User["导演 / 管理员 & 公开访客\n(Web 浏览器 / 移动端)"]

    subgraph Cloud["云端控制面 (VPS · Nginx + FastAPI · https://reelduct.agentrib.com)"]
        Nginx["Nginx 反向代理 & TLS\n(HTTP Range 206 / 500MB 流式上传 / WSS & SSE)"]
        WebSPA["React 19 + Vite + TypeScript SPA\n(制片工作台 + 公开作品展厅)"]
        API["FastAPI Control Plane\n(Auth Fail-Closed / Studio API / Public API / Node Gateway)"]
        Hub["NodeHub 调度中枢\n(WSS 节点注册 / 队列派发 / SSE 扇出 / 记忆同步)"]
        DB[("SQLite WAL 数据库\n(8 张核心业务表)")]
        Storage[("云端资产存储\n(final.mp4 / poster.jpg / qc / _uploads)")]
    end

    subgraph MacMini["Mac mini 算力节点 (Apple M5 Pro · macOS arm64)"]
        Agent["ReelductAgentDaemon\n(出站 WSS 心跳 / 能力探测 / 5 大引擎路由)"]
        TTS["本地 MLX Qwen3-TTS 服务\n(127.0.0.1:8791 · Base-bf16 ICL 声纹锚定)"]
        CLI["Agent CLI 矩阵\n(Codex 6.3-Astra / Antigravity agy / Qoder CN / 自定义 CLI)"]
        MCP["本地标准 stdio MCP 工具层\n(blender-mcp / video-edit-mcp / digital-human-mcp)"]
        Runtime["本地渲染与感知运行时\n(Blender 5.3 Metal / Remotion / FFmpeg / MLX-Whisper / Ghost-Downloader-3)"]
        Assets[("本地持久化资产库\n(avatars/ 永久数字人 · cache/gnm/v4_0 · workspaces/ · evolution.json)")]
    end

    ExtAPI["外部模型与资产服务\n(阿里云百炼 Token Plan / Poly Haven / 视频源站)"]

    User -->|"HTTPS / SSE"| Nginx
    Nginx --> WebSPA
    Nginx --> API
    API --> Hub
    API --> DB
    API --> Storage
    Hub --> DB

    Agent -->|"出站 WSS (Bearer Token)\n& HTTPS 成片上传 / 原片拉取"| Nginx
    Agent --> CLI
    Agent --> TTS
    Agent --> Runtime
    CLI -->|"stdio JSON-RPC + ImageContent"| MCP
    MCP -->|"Unix Socket RPC / FFmpeg / HTTP"| Runtime
    MCP --> TTS
    Runtime --> Assets
    CLI -.->|"可选直连生图/生视频"| ExtAPI
    Runtime -.->|"HDRI / 源视频下载"| ExtAPI
```

> 完整的 C4 Level 1/2/3 架构图、双向协议时序图、核心类图与 SQLite ER 图请查阅 [`docs/architecture/`](docs/architecture/system-architecture.md)。

---

## 3. 技术栈总览

| 层次 | 关键技术组件 | 说明 |
| :--- | :--- | :--- |
| **前端控制台** | React 19, TypeScript, Vite 6, Lucide Icons, EventSource (SSE) | 浅色高对比生产级 UI、移动端自适应、范式侧边栏严格隔离、页内分镜/蓝图编辑 |
| **云端控制面** | Python 3.11+, FastAPI, Uvicorn, Pydantic v2, SQLite (WAL), scrypt + HMAC-SHA256 | Fail-Closed 会话鉴权、IP/全局滑动窗口限流、路径穿越防护、500MB 流式上传 |
| **节点调度通信** | WebSockets (`websockets`), SSE (`StreamingResponse`), HTTP Multipart / Range 206 | 算力节点主动出站 WSS、15s 能力心跳、凭证按需内存注入（永不落盘或明文回显） |
| **AI 导演编排** | Codex CLI (`gpt-6.3-astra`), Antigravity CLI (`agy`), Qoder CN CLI, MCP (`mcp` stdio) | 统一 `cli_adapters` 与多模态视觉自检（`ImageContent` / `-i` 拼图），支持自定义 CLI 扩展 |
| **本地语音与对齐** | MLX Qwen3-TTS (`1.7B-Base-bf16` ICL 声纹锚定), `mlx-whisper`, `pypinyin` | 同角色跨幕声纹稳定、标点呼吸停顿、普通话毫秒级字/音素对齐与 RMS 静音门控 |
| **渲染与后期引擎** | Remotion + React, Blender 5.3.1 (Metal GPU Cycles/EEVEE), Google GNM Body v4, FFmpeg, Ghost-Downloader-3 (`ghd`) | 确定性 `ffprobe` QC 门禁（编码、像素格式 `yuv420p`、`-16 LUFS` 响度、时长与画幅） |
| **自动化验证** | `pytest`, `pytest-asyncio`, FastAPI `TestClient`, Mock CLI/TTS/Downloader + 真实 stdio MCP / FFmpeg / Blender 冒烟 | 44 项自动化测试覆盖全链路，离线用例零消耗线上模型额度 |

---

## 4. 仓库目录结构说明

```text
Reelduct/
├── AGENTS.md                                  # 仓库工程规范、Git 推送策略、测试与生产路径隔离红线
├── README.md                                  # 项目总览、架构图、目录说明与文档导航（本文件）
├── pyproject.toml                             # Python 包元数据、可选依赖分组 (server/agent/tts/dev) 与 `reelduct` CLI 入口
├── .env.example                               # 环境变量参考样例（严禁提交真实 .env / 密钥 / 数据库）
├── docs/                                      # 完整研发文档体系
│   ├── README.md                              # 研发文档总索引
│   ├── architecture/                          # 系统架构、领域模型、数据库 ER 与工程研发规范
│   │   ├── system-architecture.md             # C4 (L1/L2/L3) 架构图、WSS/SSE 协议时序与安全部署边界
│   │   ├── domain-and-data-model.md           # 核心类图 (classDiagram)、SQLite 8 表 ER 图 (erDiagram) 与状态机
│   │   └── feature-spec-and-acceptance.md     # 复杂功能需求 (PRD/RFC)、技术设计与验收 (DoD) 规范
│   ├── paradigms/                             # 5 种视频制作范式独立深度技术文档
│   │   ├── 01-programmatic-code.md            # 范式 1：代码程序化视频 (Remotion + Qwen3-TTS ICL)
│   │   ├── 02-native-multimodal.md            # 范式 2：原生多模态生成 (Qoder CN + Wan/HappyWan 双通道)
│   │   ├── 03-agent-orchestration-blender.md  # 范式 3：MCP / Agent 编排 (Blender 5.3 3D 全流程)
│   │   ├── 04-video-editing-enhancement.md    # 范式 4：视频编辑/增强 (Ghost-Downloader-3 + 本地后期 MCP)
│   │   └── 05-digital-human-gnm.md            # 范式 5：数字人/驱动生成 (Google GNM v4 + 跨场景永久复用)
│   └── adr/                                   # ADR 架构决策记录 (Architecture Decision Records)
│       ├── README.md                          # ADR 索引与 MADR 写作规范
│       ├── ADR-001-control-plane-and-outbound-wss-agent.md
│       ├── ADR-002-two-stage-script-approval-workflow.md
│       ├── ADR-003-qwen3-tts-base-icl-voice-anchoring.md
│       ├── ADR-004-headless-blender53-unix-socket-mcp.md
│       ├── ADR-005-pluggable-downloaders-and-local-editing.md
│       └── ADR-006-gnm-v4-openxr-pca-reusable-avatars.md
├── src/reelduct/                              # Python 核心源码包
│   ├── cli.py                                 # 统一命令行入口 (`server`/`agent`/`tts`/`tts-anchors`/`*-mcp`/`auth-hash`)
│   ├── core/                                  # 云端与算力节点共享领域模型与通信协议
│   │   ├── paradigms.py                       # 5 大视频制作范式元数据注册表 (`PARADIGMS`)
│   │   ├── models.py                          # Pydantic 领域对象 (`GenerationOptions`/`NodeCapabilities`/`QCReport` 等)
│   │   └── protocol.py                        # WSS 双向协议帧 (`NodeHello`/`RunDispatch`/`RunEvent`/`RunCompleted` 等)
│   ├── server/                                # 云端控制面 (FastAPI + SQLite WAL)
│   │   ├── app.py                             # FastAPI 应用工厂、生命周期与 SPA 静态托管
│   │   ├── config.py                          # 控制面配置加载与安全校验
│   │   ├── auth.py                            # scrypt 密码哈希、HMAC Session Cookie、限流与 Node Bearer 鉴权
│   │   ├── db.py                              # SQLite WAL 持久化、增量无损列迁移与 8 张业务表 DAO
│   │   ├── hub.py                             # WebSocket 节点调度中枢、任务派发、凭证按需注入与 SSE 广播
│   │   ├── storage.py                         # 路径安全校验、成片资产落盘与 500MB 流式上传管理
│   │   └── routes/                            # HTTP & WebSocket 路由层
│   │       ├── public.py                      # 公开只读接口 (`/api/health`, `/api/public/showcase`, `/api/public/media`)
│   │       ├── auth.py                        # 管理员登录/登出/会话查询 (`/api/auth/*`)
│   │       ├── studio.py                      # 制片控制台受保护接口 (项目/审批/追改/SSE/上传/配置/进化规则)
│   │       └── node.py                        # 算力节点网关 (`/api/node/ws`, 成片上传与原片拉取)
│   └── agent/                                 # Mac mini 算力节点守护进程与 5 大引擎实现
│       ├── config.py                          # 算力节点路径/二进制自动探测 (`codex`/`agy`/`qoder`/`blender`/`ghd`)
│       ├── daemon.py                          # `ReelductAgentDaemon`：WSS 保活、能力探测、任务执行与资产回传
│       ├── evolution.py                       # `EvolutionMemory`：自进化制片偏好规则同步与 Prompt 注入
│       ├── tts_service.py                     # 本地 MLX `Qwen3-TTS Base-bf16` ICL 声纹锚定 HTTP 服务
│       └── engines/                           # 插件化视频生产引擎目录
│           ├── base.py                        # `VideoEngine` 抽象基类与 `EngineResult` 契约
│           ├── programmatic/                  # 【范式 1】代码程序化视频引擎 (`engine`/`codex_runner`/`agy_runner`/`prompts`/`qc`)
│           ├── native_multimodal/             # 【范式 2】原生多模态引擎 (`engine`/`qoder_runner`/`dashscope_video`/`assembler`/`prompts`)
│           ├── blender_orchestration/         # 【范式 3】Blender 5.3 3D 编排 (`engine`/`blender_worker`/`reelduct_bpy_kit`/`mcp_server`/`cli_adapters`/`concept_image_client`/`polyhaven_client`/`asset3d_client`/`video_composer`)
│           ├── video_editing/                 # 【范式 4】视频编辑/增强 (`engine`/`downloaders`/`analyzer`/`editor_ops`/`mcp_server`/`prompts`)
│           └── digital_human/                 # 【范式 5】GNM 数字人引擎 (`engine`/`gnm_loader`/`gnm_blender_kit`/`avatar_store`/`mandarin_aligner`/`mcp_server`/`prompts`)
├── templates/                                 # 注入各工作区的模板工程与 Agent Skills SOP
│   ├── programmatic-remotion/                 # Remotion + React 模板 (`Video.tsx`/`Primitives.tsx`/`scripts/tts.mjs`/`build_video.mjs`)
│   ├── native-multimodal/plugin/              # Qoder CN 原生视频技能插件 (`plugin.json` + `SKILL.md`)
│   ├── blender-orchestration/skills/          # Blender 5.3 多角色 3D 制片 `SKILL.md` 与 API 参考
│   ├── video-editing/skills/                  # 本地后期增强与调色 `SKILL.md` 与 FFmpeg 指南
│   └── digital-human/skills/                  # GNM 数字人装扮、防穿模服饰与表演驱动 `SKILL.md`
├── web/                                       # 前端控制台与公开展厅 (React 19 + Vite + TypeScript)
│   ├── index.html & public/mark.svg           # 页面入口与 Reelduct 品牌矢量图标
│   └── src/
│       ├── api.ts                             # 强类型 API 客户端与全量 TypeScript 协议定义
│       ├── App.tsx                            # 顶层路由状态、范式切换与登录/展厅视图管理
│       ├── styles.css                         # 浅色高对比设计系统与响应式布局样式
│       └── components/
│           ├── ParadigmBar.tsx                # 顶部导航、5 范式状态胶囊与节点入口
│           ├── ShowcaseGallery.tsx            # 公开展厅页（Hero 精选成片、画幅筛选、理念、三步流程与分享弹窗）
│           ├── StudioWorkspace.tsx            # 核心三栏制片台（按范式隔离项目栏、对话与动态工具栏、脚本编辑与影院）
│           ├── LiveEventStream.tsx            # SSE 实时制片阶段进度条与日志流
│           ├── NodeStatusDrawer.tsx           # 算力节点体检、直连 API Key/下载器 Cookie 密文配置与自进化记忆库
│           └── LoginModal.tsx                 # 管理员登录弹窗
├── deploy/                                    # 云端与 Mac mini 专属部署脚本（严格隔离同机共存服务）
│   ├── server/                                # `deploy_server.sh`, `reelduct.service`, `reelduct.nginx`, `cleanup_legacy.sh`
│   └── mac/                                   # `setup_mac.sh`, `com.reelduct.agent.plist.tmpl`, `com.reelduct.tts.plist.tmpl`, `cleanup_legacy.sh`
└── tests/                                     # 9 个测试模块共 44 项自动化测试（离线 Mock + 真实 MCP/FFmpeg/Blender 冒烟）
```

---

## 5. 本地开发、测试与部署

### 安装与运行离线自动化测试

```bash
# 安装可编辑包及开发依赖
pip install -e ".[server,agent,dev]"

# 运行全量自动化测试（离线 Mock 不消耗线上模型额度；若宿主机已安装 Blender 5.3 + GNM v4 会自动执行真机冒烟）
pytest -v tests/
```

### 启动本地开发控制面与前端

```bash
# 1. 构建前端静态资源（或使用 pnpm --dir web dev 联调）
pnpm --dir web install
pnpm --dir web build

# 2. 启动本地控制面（未设置 REELDUCT_PUBLIC_HOST 时自动启用本地开发免登录模式）
reelduct server --host 127.0.0.1 --port 8787 --web-dist web/dist

# 3. 启动本地算力节点 Agent
reelduct agent --server-url http://127.0.0.1:8787 --token dev-node-token

# 4. （Apple Silicon Mac mini）启动本地 MLX Qwen3-TTS ICL 服务
reelduct tts --host 127.0.0.1 --port 8791 --preload
```

### 生成生产鉴权凭证

```bash
reelduct auth-hash --user admin
```

---

## 6. 研发文档快速导航

- **文档总索引**：[`docs/README.md`](docs/README.md)
- **系统架构与 C4 图**：[`docs/architecture/system-architecture.md`](docs/architecture/system-architecture.md)
- **领域类图、SQLite ER 图与状态机**：[`docs/architecture/domain-and-data-model.md`](docs/architecture/domain-and-data-model.md)
- **复杂功能需求、设计与验收规范**：[`docs/architecture/feature-spec-and-acceptance.md`](docs/architecture/feature-spec-and-acceptance.md)
- **ADR 架构决策记录（ADR-001 ~ ADR-006）**：[`docs/adr/README.md`](docs/adr/README.md)
- **五大视频制作范式独立技术文档**：
  1. [代码程序化视频](docs/paradigms/01-programmatic-code.md)
  2. [原生多模态生成](docs/paradigms/02-native-multimodal.md)
  3. [MCP / Agent 编排（Blender 5.3）](docs/paradigms/03-agent-orchestration-blender.md)
  4. [视频编辑/增强](docs/paradigms/04-video-editing-enhancement.md)
  5. [数字人/驱动生成（Google GNM v4）](docs/paradigms/05-digital-human-gnm.md)
