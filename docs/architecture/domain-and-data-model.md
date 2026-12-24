# Reelduct 领域类图、数据模型（ER 图）与状态机

本文档完整描述 Reelduct 的核心代码类结构、SQLite WAL 数据库实体关系（ER 图）以及项目与执行任务（Project / Run）的状态机契约。

---

## 1. 核心领域与引擎架构类图（Mermaid `classDiagram`）

覆盖云端控制面核心服务、双向协议对象、算力节点守护进程及五大 `VideoEngine` 插件实现。

```mermaid
classDiagram
    direction TB

    class Database {
        +Path db_path
        +upsert_node(node_id, name, online, capabilities)
        +create_project(title, paradigm, ...)
        +update_project(project_id, **fields)
        +create_run(project_id, prompt, options, paradigm, mode)
        +append_run_event(run_id, stage, kind, title, detail, progress)
        +create_artifact(project_id, run_id, ...)
        +list_evolution_rules(enabled_only)
        +get_provider_setting(key)
    }

    class ArtifactStorage {
        +Path root
        +run_dir(project_id, run_id) Path
        +resolve_file(project_id, run_id, filename, public) Path
        +save_upload(dest, upload, chunk_size) int
        +save_source_upload(upload, max_bytes) dict
        +resolve_source_upload(upload_id) Path
    }

    class AuthService {
        +ServerConfig config
        +LoginRateLimiter rate_limiter
        +require_operator(request) str
        +verify_node_bearer(auth_header) bool
        +create_session_token(user) str
    }

    class NodeHub {
        -dict~str, ConnectedNode~ _nodes
        -dict~str, QueueSet~ _run_subscribers
        +register_node(ws, hello) ConnectedNode
        +unregister_node(node_id, ws)
        +handle_node_message(node_id, raw_text)
        +try_dispatch() bool
        +cancel_run(run_id, reason)
        +broadcast_evolution_rules()
    }

    class ReelductAgentDaemon {
        +AgentConfig config
        +EvolutionMemory memory
        +dict~str, VideoEngine~ engines
        +probe_capabilities() NodeCapabilities
        +run_once_connection()
        +run_forever()
        -_execute_dispatch(dispatch)
        -_upload_artifacts(dispatch, result) str
    }

    class EvolutionMemory {
        +Path file_path
        +sync_from_server(rules)
        +render_prompt_section() str
    }

    class VideoEngine {
        <<abstract>>
        +str paradigm_code
        +execute(dispatch, emit, cancel_event)* EngineResult
    }

    class EngineResult {
        +RunMode mode
        +Path video_path
        +Path poster_path
        +Path qc_path
        +Path storyboard_path
        +Path source_bundle_path
        +QCReport qc
        +dict storyboard
        +str cli_backend
        +str model_used
        +str assistant_summary
    }

    class ProgrammaticVideoEngine {
        +str paradigm_code = "programmatic_code"
        +execute(dispatch, emit, cancel_event) EngineResult
    }

    class NativeMultimodalEngine {
        +str paradigm_code = "native_multimodal"
        +bool videogen_supports_model_arg
        +execute(dispatch, emit, cancel_event) EngineResult
    }

    class BlenderOrchestrationEngine {
        +str paradigm_code = "agent_orchestration"
        +execute(dispatch, emit, cancel_event) EngineResult
        -_start_blender_worker(workspace, socket_path)
    }

    class VideoEditingEngine {
        +str paradigm_code = "video_editing"
        +execute(dispatch, emit, cancel_event) EngineResult
    }

    class DigitalHumanEngine {
        +str paradigm_code = "digital_human"
        +execute(dispatch, emit, cancel_event) EngineResult
        -_start_blender_worker(workspace, socket_path)
    }

    class DownloaderRegistry {
        +list~MediaDownloaderAdapter~ adapters
        +probe_all(env) list~DownloaderPluginInfo~
        +download(url, dest_dir, plugin_id, env) DownloadResult
    }

    class AvatarStore {
        +Path avatars_dir
        +Path scenes_dir
        +has_avatar(avatar_id) bool
        +get_avatar(avatar_id) dict
        +list_avatars() list~DigitalHumanAvatarInfo~
        +save_avatar_metadata(avatar_id, ...) dict
    }

    class BlenderRpcClient {
        +Path socket_path
        +call(method, params, timeout) dict
        +call_sync(method, params, timeout) dict
    }

    NodeHub --> Database : 读写任务与节点状态
    ReelductAgentDaemon ..> NodeHub : 出站 WSS 协议通信
    ReelductAgentDaemon *-- EvolutionMemory
    ReelductAgentDaemon o-- VideoEngine : 按 paradigm_code 路由
    VideoEngine <|-- ProgrammaticVideoEngine
    VideoEngine <|-- NativeMultimodalEngine
    VideoEngine <|-- BlenderOrchestrationEngine
    VideoEngine <|-- VideoEditingEngine
    VideoEngine <|-- DigitalHumanEngine
    VideoEngine ..> EngineResult : returns
    BlenderOrchestrationEngine ..> BlenderRpcClient : Unix Socket RPC
    DigitalHumanEngine ..> BlenderRpcClient : Unix Socket RPC
    DigitalHumanEngine ..> AvatarStore : 永久角色库读写
    VideoEditingEngine ..> DownloaderRegistry : 可插拔媒体下载
```

---

## 2. 数据库实体关系图（SQLite WAL · Mermaid `erDiagram`）

云端控制面使用单库 SQLite WAL（`PRAGMA journal_mode=WAL; PRAGMA foreign_keys=ON;`），由 [`src/reelduct/server/db.py`](../../src/reelduct/server/db.py) 维护 9 张核心表（含统一资产库 `assets`）及无损增量列迁移。

```mermaid
erDiagram
    NODES {
        text node_id PK "算力节点唯一标识 (e.g. mac-mini-m5pro)"
        text name "节点展示名称"
        integer online "0=离线 1=在线"
        text busy_run_id "当前正在执行的 run_id (可空)"
        text capabilities_json "NodeCapabilities JSON (CLI/Blender/GNM/Avatars/TTS/GHD)"
        text last_seen "最近心跳 UTC ISO8601"
    }

    PROJECTS {
        text id PK "prj_xxxxxxxxxxxx"
        text title "项目标题"
        text paradigm "5 大范式 code"
        text aspect_ratio "16:9 / 9:16 / 3:4"
        integer fps "24 或 30"
        text voice "Qwen3-TTS 音色 ID"
        text language "Chinese / English / Japanese / Korean"
        text cli_backend "codex / antigravity / qoder / 自定义 CLI"
        text model "选用大模型 ID"
        text codex_thread_id "Codex 多轮续话 thread_id"
        text agy_conversation_id "Antigravity 会话 ID"
        text qoder_session_id "Qoder 会话 ID"
        text video_provider "范式2: qoder_agent / direct_api"
        text video_model "范式2: happywan / wan 等"
        text blender_style "范式3: stylized_3d / mecha_scifi 等"
        text blender_render_engine "范式3: CYCLES / EEVEE"
        text source_url "范式4: 源视频 URL"
        text source_upload_id "范式4: 本地上传 upload_id"
        text edit_goal_preset "范式4: 剪辑增强预设"
        text avatar_id "范式5: 角色资产 ID (如 presenter_001)"
        text dh_scene_template "范式5: tech_studio / warm_office / minimal_stage / custom 或资产库 ID"
        text dh_framing "范式5: half_body / close_up / dynamic_multicam"
        text reference_asset_ids_json "范式3/5 指定的资产库复用 ID 列表 JSON"
        text draft_storyboard_json "待审批/已锁定分镜蓝图 JSON"
        integer script_approved "0=待审批 1=已锁定"
        integer published "0=私有 1=公开至展厅"
        text status "idle / queued / running / script_review / ready / failed"
        text latest_run_id "最近一次执行 ID"
        text latest_artifact_id "最新版本成片 ID"
        text created_at "创建时间"
        text updated_at "更新时间"
    }

    MESSAGES {
        text id PK "msg_xxxxxxxxxxxx"
        text project_id FK "所属项目 (ON DELETE CASCADE)"
        text role "user / assistant / system"
        text content "对话内容与阶段交付摘要"
        text run_id "关联执行 ID (可空)"
        text created_at "创建时间"
    }

    RUNS {
        text id PK "run_xxxxxxxxxxxx"
        text project_id FK "所属项目 (ON DELETE CASCADE)"
        text paradigm "本次执行范式 code"
        text mode "script (阶段1策划) / render (阶段2渲染)"
        text prompt "本次指令文本"
        integer is_followup "0=首次 1=追改/迭代"
        text options_json "GenerationOptions 快照 JSON"
        text cli_backend "实际执行 CLI"
        text model_used "实际调用模型"
        text node_id "接单算力节点 node_id"
        text status "queued / running / succeeded / failed / cancelled"
        text stage "queued / preparing / downloading / analyzing / scripting / avatar / aligning / baking / concept / modeling / rigging / animation / editing / codex / tts / rendering / qc / uploading / done"
        real progress "0.0 ~ 1.0 执行进度"
        text qc_json "QCReport 确定性媒体质检 JSON"
        text artifact_id "产出成片 ID (可空)"
        text error "异常摘要"
        text created_at "入队时间"
        text started_at "接单开始时间"
        text finished_at "结束时间"
    }

    RUN_EVENTS {
        integer id PK "自增主键"
        text run_id FK "所属执行 (ON DELETE CASCADE)"
        integer seq "单次 Run 内递增序号 (用于 SSE 断线重放 after_seq)"
        text stage "阶段标识"
        text kind "status / codex / command / tts / videogen / concept / mcp / blender / download / edit / avatar / align / render / qc / upload / log / error"
        text title "事件标题"
        text detail "事件详情"
        real progress "当前进度"
        text meta_json "扩展元数据 JSON"
        text created_at "事件时间"
    }

    ARTIFACTS {
        text id PK "art_xxxxxxxxxxxx"
        text project_id FK "所属项目 (ON DELETE CASCADE)"
        text run_id FK "产出本次成片的 Run (ON DELETE CASCADE)"
        integer version "项目内递增版本号 (v1, v2, ...)"
        text video_relpath "final.mp4 相对路径"
        text poster_relpath "poster.jpg 相对路径"
        text qc_relpath "qc.json 相对路径"
        text storyboard_relpath "storyboard.json 相对路径"
        text source_relpath "source_bundle.json 相对路径"
        real duration_sec "实际媒体时长 (秒)"
        integer width "视频宽度 (px)"
        integer height "视频高度 (px)"
        integer file_size_bytes "MP4 字节数"
        text created_at "入库时间"
    }

    EVOLUTION_RULES {
        text id PK "evo_xxxxxxxx"
        text category "visual / pacing / engineering / audio"
        text title "规则标题"
        text instruction "自动注入编导 Prompt 的偏好/防错经验"
        text source "system / operator / auto_fix"
        integer enabled "0=停用 1=启用"
        text created_at "创建时间"
    }

    PROVIDER_SETTINGS {
        text key PK "direct_video_api / downloader_settings"
        text value_json "加密态/只写配置 JSON (API 查询严格脱敏)"
        text updated_at "更新时间"
    }

    ASSETS {
        text id PK "统一资产 ID (e.g. vroid_sakura / tech_studio / chr_xxx)"
        text name "资产展示名称"
        text category "avatar / character_3d / studio_backdrop / scene_3d / prop / hdri"
        text source "builtin / upload / extracted / ai_generated"
        text status "ready / processing / failed"
        text summary "简介描述"
        text tags_json "标签列表 JSON"
        text compatible_paradigms_json "兼容范式列表 JSON"
        text rig_profile "骨骼规范 (vrm / articulated_joints 等)"
        text gender "性别设定 (可空)"
        text default_voice "推荐配语音色 (可空)"
        text file_format "blend / png / exr 等"
        integer file_size_bytes "算力节点主资产字节数"
        text thumb_relpath "云端缩略图相对路径 _assets/<id>/thumb.jpg"
        text source_project_id "若由工程提取则记录来源 project_id"
        text node_id "所在算力节点 node_id"
        text meta_json "扩展元数据 JSON"
        text error "制作/同步异常详情"
        text created_at "创建时间"
        text updated_at "更新时间"
    }

    PROJECTS ||--o{ MESSAGES : "包含多轮对话"
    PROJECTS ||--o{ RUNS : "触发多次执行"
    PROJECTS ||--o{ ARTIFACTS : "沉淀多版本成片"
    PROJECTS ||--o{ ASSETS : "可提取 3D 资产入库"
    RUNS ||--o{ RUN_EVENTS : "产生有序事件流"
    RUNS ||--o| ARTIFACTS : "render 模式产出成片"
    NODES ||--o{ RUNS : "接单执行"
```

---

## 3. 项目与任务生命周期状态机（Mermaid `stateDiagram-v2`）

```mermaid
stateDiagram-v2
    [*] --> Queued_S1 : POST /api/studio/projects (mode="script")
    Queued_S1 --> Running_S1 : NodeHub 派发至空闲算力节点
    Running_S1 --> ScriptReview : run.completed (mode="script", 写入 draft_storyboard)
    Running_S1 --> Failed : 异常 / 节点断线
    Running_S1 --> Cancelled : POST /runs/{id}/cancel

    ScriptReview --> ScriptReview : PUT /script 页内手动编辑蓝图
    ScriptReview --> Queued_S1 : POST /messages (mode="script" 对话追改蓝图)
    ScriptReview --> Queued_S2 : POST /approve 锁定蓝图并派发渲染

    Queued_S2 --> Running_S2 : NodeHub 派发 (mode="render", approved_storyboard)
    Running_S2 --> Ready : QC 门禁通过 + 成片上传 + run.completed
    Running_S2 --> Failed : 渲染或 QC 门禁失败
    Running_S2 --> Cancelled : 操作员中止任务

    Ready --> Queued_S1 : 修改脚本并重开策划
    Ready --> Queued_S2 : POST /messages (mode="render" 基于现存工程增量迭代)
    Failed --> Queued_S1 : 重试脚本策划
    Failed --> Queued_S2 : 修正参数后重新审批渲染
```

---

## 4. 关键协议与持久化约定

1. **SSE 断线无损重放**：`run_events` 维护单 Run 内严格递增 `seq`，前端 `EventSource` 订阅 `/api/studio/runs/{run_id}/stream?after_seq=N` 时，服务端先回放 `seq > N` 的历史事件，再实时订阅内存队列，页面刷新不丢日志。
2. **多范式参数向下兼容**：`projects` 表对新范式参数全部采用 `Database._migrate_columns()` 增量 `ALTER TABLE ADD COLUMN` 迁移，不破坏旧版线上 SQLite 数据。
3. **跨范式数据隔离**：前端 `StudioWorkspace.tsx` 严格按 `project.paradigm === selectedParadigm` 隔离左侧项目列表与工具栏状态，杜绝不同范式项目混排或参数串写。
