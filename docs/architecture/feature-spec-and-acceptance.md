# 复杂功能需求、设计与验收工程规范（Spec & DoD Standard）

Reelduct 涉及云端控制面、跨网长连接、多模态大模型、3D 图形渲染引擎与音视频编解码，链路长且外部依赖复杂。本文档规定所有复杂功能（新视频范式、新 MCP 工具链、新外部模型通道、核心存储或鉴权改造）必须遵循的**需求 → 设计 → 实现 → 验收**四段式研发标准。

---

## 1. 研发交付闭环流程

```mermaid
flowchart LR
    A["1. 需求与边界定义\n(PRD / RFC)"] --> B["2. 架构与详细设计\n(Plan + Mermaid + ADR)"]
    B --> C{"方案评审通过?"}
    C -- "退回修订" --> A
    C -- "批准执行" --> D["3. 分阶段增量实现\n(Core -> Engine/MCP -> API -> UI)"]
    D --> E["4. 离线自动化测试\n(Mock CLI/TTS + 真实本地工具)"]
    E --> F["5. 生产部署与真机 E2E\n(视觉自检 + HTTP 206 + QC)"]
    F --> G["6. 归档文档与 Walkthrough\n(更新 README / 范式文档 / ADR)"]
```

---

## 2. 需求规范（Requirements / RFC Checklist）

任何复杂功能立项前必须明确以下 6 项要素：

| 维度 | 必须明确的内容 | 反例（禁止） |
| :--- | :--- | :--- |
| **目标场景与价值** | 明确解决哪类视频生产痛点、目标成片类型及与现有范式的差异 | “加一个很酷的 AI 视频功能” |
| **两阶段审批边界** | 明确 Stage 1 产出的结构化蓝图 Schema（哪些字段可人工编辑）与 Stage 2 锁定的不可变输入 | 跳过脚本直接消耗重算力或外部视频额度 |
| **资产与状态复用** | 明确多轮迭代或跨项目复用的资产边界（如 `scene.blend`、`character.blend`、缓存 WAV/源片） | 每次微调都从零重建全部资产 |
| **算力与成本模型** | 明确哪些环节跑在 Mac mini 本地（零 API 边际成本），哪些调用外部额度 | 未区分本地算力与付费云 API |
| **安全与隔离红线** | 密钥存储/脱敏策略、URL SSRF 校验、路径穿越防护、同机共存路径白名单 | 明文日志打印 Token 或覆盖同机其他 Nginx 配置 |
| **降级与兜底策略** | 当外部服务不可用或 Agent 提前退出时，确定性兜底链路与清晰用户报错 | 静默失败或返回无意义堆栈 |

---

## 3. 技术设计规范（Design Review Gate）

在编码前必须产出结构化设计方案（`implementation_plan_*.md`），并满足以下工程标准：

1. **协议与 Schema 先行**：
   - 在 `src/reelduct/core/models.py` / `protocol.py` / `paradigms.py` 先定义强类型 Pydantic 模型；
   - 数据库变更必须通过 `Database._migrate_columns()` 实现**增量无损列迁移**，禁止要求删库重建；
   - `web/src/api.ts` TypeScript 接口与后端 Pydantic 模型逐字段对齐。
2. **必须包含架构可视化建模**：
   - 跨组件或跨进程功能必须给出 Mermaid **容器/组件图** 与 **时序图**；
   - 新增领域实体或存储表必须更新 **类图** 与 **ER 图**；
   - 引入重大架构权衡（如进程模型、选型、协议）必须编写 **ADR**（`docs/adr/ADR-XXX-*.md`）。
3. **MCP 工具与确定性逻辑解耦**：
   - 涉及复杂数学、音视频编解码、时间轴对齐或安全边界的逻辑，必须封装为**纯 Python/NumPy 确定性工具**，通过标准 `stdio` MCP Server 暴露给 Agent CLI，严禁让大模型裸写易错的底层数值计算或手拼超长复杂命令；
   - Agent 侧所有视觉验收节点必须通过 MCP `ImageContent`（紧凑 JPEG）或 `-i` 拼图让多模态大模型真正“看见”中间画面并完成闭环修复。
4. **CLI 与扩展可插拔**：
   - 凡需调用本地编排 CLI 或下载工具的范式，必须通过统一适配器（`cli_adapters.py` / `DownloaderRegistry`）接入，支持默认 Codex / Antigravity / Qoder 及声明式 JSON 扩展。

---

## 4. 验收标准与质量门禁（Definition of Done, DoD）

复杂功能仅当同时满足 **A（离线自动化）、B（媒体与视觉质量）、C（安全与隔离）、D（生产真机 E2E）** 四道门禁后方可视为完成。

### A. 离线自动化测试门禁（零线上额度消耗）
- [ ] 全量执行 `pytest -v` **100% 通过**（零跳过核心断言、零消耗真实云端 LLM/视频 API 额度、不触碰生产 SQLite）。
- [ ] 核心协议序列化/反序列化、DB 增量迁移与 Studio API 鉴权闭环有完整 `TestClient` 覆盖。
- [ ] 新增 MCP Server 必须通过**真实 `stdio` `ClientSession` 握手测试**，验证所有注册工具名与返回格式（含 `ImageContent`）。
- [ ] 前端 `pnpm --dir web build`（`tsc && vite build`）零 TypeScript 与打包错误。

### B. 确定性媒体与视觉质量门禁 (`QCReport`)
- [ ] 最终成片必须通过 `inspect_video_qc()` 确定性校验：
  - 视频编码 `h264`，像素格式 `yuv420p`（确保 Safari / Chrome / iOS / 微信全端可播）；
  - 音频编码 `aac`，48 kHz（或有效音轨），人声响度归一至广播级 `-16 LUFS`（静音模式除外）；
  - 分辨率与目标画幅（`16:9` / `9:16` / `3:4`）一致，有效时长满足下限且音画时长差在允许阈值内；
  - 自动生成 `poster.jpg` 封面、`qc.json` 与脱敏 `source_bundle.json`。
- [ ] **人工/多模态视觉抽检**：拉取成片封面帧与多时间点验收拼图（如 6 宫格口型/动作图、Before/After 对比图），确认无黑屏、无中文字体乱码、无穿模或前景遮挡。

### C. 安全、隐私与部署隔离门禁
- [ ] `git status` 检查确认未提交 `.env`、`runtime.env`、Token、SQLite DB、生成视频、大模型 `.npz` 权重或虚拟环境。
- [ ] 外部密钥/Cookie 在 API 响应、SSE 日志与 `source_bundle.json` 中 100% 脱敏掩码。
- [ ] 推送至 `origin/main` 严禁 `--force`；云端与 Mac mini 部署仅触及 Reelduct 专属路径与服务，确认同机其他业务与 TLS 证书完好。

### D. 生产真机端到端验收门禁
- [ ] 线上 `/api/studio/nodes` 确认节点在线且新能力标志位全部上报为 `True`。
- [ ] 通过生产环境 `https://reelduct.agentrib.com/` 完整跑通 **Stage 1（蓝图生成） → 审批 → Stage 2（真实成片）**。
- [ ] 对成片 URL 发起带认证的 `GET` + `Range: bytes=0-65535` 请求，确认返回 `HTTP/1.1 206 Partial Content` 且 `Content-Type: video/mp4`。
- [ ] 涉及资产复用或双通道的功能（如数字人跨场景复用、URL 下载 + 本地上传双入口），必须**实测两条路径全部闭环**。

---

## 5. 复杂功能 RFC / 验收单模板

新建复杂功能时可复制以下模板作为设计评审与验收核对清单：

```markdown
# [RFC-XXX] 功能名称

## 1. 背景与目标（Why & Scope）
- 痛点与目标场景：
- 非目标（Out of Scope）：

## 2. 用户流程与交互规范
- Stage 1 蓝图输入/输出与可编辑字段：
- Stage 2 执行链路、进度阶段与失败兜底：

## 3. 架构与接口设计
- 架构/时序图（Mermaid）：
- 数据模型变更（DB 增量迁移列 / Pydantic / TS 类型）：
- 新增 MCP 工具 / API 端点清单：

## 4. 安全与成本评估
- 外部额度消耗点与本地计算边界：
- 密钥脱敏 / SSRF / 路径安全控制：

## 5. 验收测试计划（Acceptance Criteria）
- 离线单元测试（Mock 边界）：
- 宿主机硬件冒烟测试：
- 生产环境真机 E2E 场景与视觉检查点：
```
