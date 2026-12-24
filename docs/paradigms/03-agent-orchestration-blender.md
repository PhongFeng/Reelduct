# 范式 3：MCP / Agent 编排（Blender 5.3 3D）技术文档 (`agent_orchestration`)

## 1. 范式定位与适用场景

- **范式标识**：`agent_orchestration`（上层编排 · 大模型角色：**3D 总导演 + 调度中枢**）
- **像素/画面来源**：`Blender 5.3.1 (Apple Metal GPU Cycles / EEVEE)` + `概念参考图` + `Poly Haven HDRI/PBR` + `本地 Qwen3-TTS` + `FFmpeg`
- **核心优势**：全流程程序化三维可控，角色外貌、材质与空间结构跨镜头 100% 一致，支持基于 `scene.blend` 的多轮增量精修与多机位切换。
- **能力边界**：擅长 3D 角色动画短片、科幻机甲演示、工业产品微缩展示、风格化 3D 科普大片；单次制作链路较长，依赖概念定妆与多轮视觉自检把控美术品质。

---

## 2. 五阶段 3D 制片闭环与进程拓扑

```mermaid
flowchart TB
    subgraph S1["Stage 1：3D 世界观与制片蓝图策划"]
        In["导演输入主题、3D 风格、概念图通道、渲染引擎与画质"] --> Dir1["总导演 CLI\n(Codex / Antigravity / Qoder / 自定义 CLI)"]
        Dir1 --> BP["输出 storyboard.json\n(world_bible / concept_assets / characters / scenes)"]
        BP --> Approve["导演审阅与编辑蓝图 -> POST /approve"]
    end

    subgraph S2["Stage 2：Blender 5.3 MCP 5 阶段自动化制片"]
        Approve --> Spawn["BlenderOrchestrationEngine\n启动 Blender 5.3.1 无头 Metal Worker\n(Unix Domain Socket: /tmp/rd_bl_*.sock)"]
        Spawn --> Dir2["总导演 CLI 挂载 stdio MCP\n(reelduct blender-mcp · 13 个工具)"]
        Dir2 --> P1["① 语音定帧\nsynthesize_narration (Qwen3-TTS -> 音频帧预算 & 包络)"]
        P1 --> P2["② 概念参考图定妆\ngenerate_concept_image (Codex 原生 / 百炼 Token Plan)"]
        P2 --> P3["③ 3D 场景与多部件建模\npolyhaven_* + blender_exec_python + blender_render_preview 视觉自检"]
        P3 --> P4["④ 骨骼绑定、动画与 6 宫格审查\nrk.create_articulated_rig + blender_render_contact_sheet (ImageContent)"]
        P4 --> P5["⑤ Metal GPU 动画渲染与封装\nblender_render_and_compose (Cycles/EEVEE -> FFmpeg + ASS + QC)"]
        P5 --> Out["上传 final.mp4 / poster.jpg / qc.json / blender_scripts 源码包"]
    end
```

---

## 3. 核心组件与类结构

```mermaid
classDiagram
    class BlenderOrchestrationEngine {
        +str paradigm_code = "agent_orchestration"
        +execute(dispatch, emit, cancel_event) EngineResult
        -_prepare_workspace(project_id) Path
        -_start_blender_worker(workspace, socket_path, load_blend) Process
        -_stop_blender_worker(proc, socket_path)
    }

    class CliAdapters {
        <<module>>
        +McpServerSpec
        +run_orchestrator_cli(config, cli_backend, workspace, prompt, mcp_spec, ...)
        +build_codex_mcp_flags(spec) list~str~
        +load_custom_orchestrator_clis(agent_home, env)
    }

    class BlenderMcpServer {
        <<mcp-server>>
        +create_blender_mcp_server(workspace, socket_path) MCPServer
        +BlenderRpcClient
    }

    class BlenderHeadlessWorker {
        <<blender-worker>>
        +handle_request(req) dict
        +_exec_python(params)
        +_render_preview(params)
        +_render_contact_sheet(params)
        +_render_animation(params)
    }

    class ReelductBpyKit {
        <<module>>
        +setup_scene(width, height, fps, engine, samples)
        +setup_world_hdri(hdri_path, strength)
        +setup_studio_lighting(target, preset)
        +setup_volumetric_atmosphere(...)
        +setup_compositor_beauty_stack(...)
        +make_pbr_material(...)
        +make_weathered_pbr_material(...)
        +make_stylized_toon_material(...)
        +apply_hard_surface_stack(...)
        +create_cable_or_pipe(...)
        +scatter_instances_gn(...)
        +create_articulated_rig(...)
        +get_action_fcurves(action)
        +setup_camera_rig(...)
        +bind_camera_marker(cam, frame)
    }

    class ExternalClients {
        +ConceptImageClient concept_client
        +PolyHavenClient polyhaven_client
        +Asset3DClient asset3d_client
        +compose_blender_video(...) QCReport
    }

    BlenderOrchestrationEngine --> CliAdapters : 统一调度多款 Agent CLI
    BlenderOrchestrationEngine --> BlenderHeadlessWorker : 托管子进程生命周期
    CliAdapters ..> BlenderMcpServer : stdio JSON-RPC (32MiB Buffer)
    BlenderMcpServer --> BlenderHeadlessWorker : Unix Socket RPC
    BlenderMcpServer --> ExternalClients : 概念图 / HDRI / 音频 / 成片封装
    BlenderHeadlessWorker --> ReelductBpyKit : 预注入命名空间 rk
```

---

## 4. Blender 5.3 MCP 工具目录 (`reelduct blender-mcp`)

| 工具名 | 所属阶段 | 功能说明 |
| :--- | :--- | :--- |
| `get_production_blueprint` | 初始化 | 读取已审批的 `storyboard.json` 与 `project.config.json` |
| `synthesize_narration` | ① 语音定帧 | 调用本地 Qwen3-TTS 批量合成每幕配音并计算精确帧区间与能量包络 |
| `generate_concept_image` | ② 概念定妆 | 按配置走 Codex 原生生图或百炼 Token Plan（`qwen-image-3.0-pro` / `wan2.7-image-pro`）并回传 `ImageContent` |
| `polyhaven_search` / `polyhaven_download` | ③ 场景资产 | 检索并下载 CC0 开源 HDRI 贴图与 PBR 材质 |
| `blender_exec_python` | ③/④ 建模动画 | 在常驻 Blender 5.3 中执行模块化 Python（预注入 `bpy`, `rk`, `WORKSPACE`）并可选保存 `.blend` 快照 |
| `blender_inspect_scene` | ③/④ 场景体检 | 返回全场景对象、顶点/面数、骨架、摄像机、Timeline Markers 与 F-Curve 数量 |
| `blender_snapshot` | ③/④ 版本管理 | 保存或回滚 `snapshots/*.blend` 检查点与 `scene.blend` |
| `blender_import_asset` | ③ 外部导入 | 导入 `.glb` / `.gltf` / `.fbx` / `.obj` 资产至指定 Collection |
| `blender_render_preview` | ③ 视觉自检 | 渲染单帧紧凑 JPEG 并作为 MCP `ImageContent` 直返多模态导演审查 |
| `blender_render_contact_sheet` | ④ 6 宫格审查 | 抽取多关键帧渲染 6 宫格审片图（`ImageContent`），核查穿模、构图与动作连贯性 |
| `blender_render_and_compose` | ⑤ 最终渲染 | 执行 Metal GPU 逐帧渲染（实时写入 `render_progress.json` 驱动前端进度条），并调用 FFmpeg 合成配音、ASS 字幕与 QC 门禁 |
| `generate_3d_glb_from_image` | 可选扩展 | 当配置了 `REELDUCT_ASSET3D_API_KEY` 时自动注册，支持图生 3D GLB 导入 |

---

## 5. 关键工程突破、Blender 5.3 适配与融合专家 Skill 库

1. **常驻无头 Worker + Unix Socket RPC（详见 [ADR-004](../adr/ADR-004-headless-blender53-unix-socket-mcp.md)）**：避免每次调用都重启 Blender 重新加载场景，单任务内毫秒级增量修改并持久保留 `scene.blend` 供追改复用。
2. **Blender 5.3 深度兼容层**：针对 Blender 5.3 移除 `action.fcurves`、`mesh.use_auto_smooth`、`scene.node_tree` 以及合成器属性全面转入节点 Socket 等破坏性变更，在 `reelduct_bpy_kit.py` 中统一封装 `get_action_fcurves()`、`apply_hard_surface_stack()`（`EXACT` 布尔 + `BEVEL` + `WEIGHTED_NORMAL`）、`make_weathered_pbr_material()`（AO 缝隙污渍 + 边缘磨损 + 单体面板明暗差异）、`create_cable_or_pipe()` / `scatter_instances_gn()`（几何节点）与 `setup_compositor_beauty_stack()`（`scene.compositing_node_group` + AgX Fog Glow）。
3. **总导演路由式 Blender 5.3 Skill 库（`templates/blender-orchestration/skills/`）**：吸收并重构社区优秀 3D 制片方法论（含 `arjun988/blender-skills` 的核心技术美术体系），收敛为 1 份总导演路由 `SKILL.md` + 5 份高密度专家参考手册：
   - `references/blender53_api.md`（Blender 5.3 API 避坑与 `rk` 全量速查）
   - `references/concept_match_and_qa.md`（概念图→3D 三层级收敛、6 维视觉比对与 `SHIP/NO-SHIP` QA 门禁）
   - `references/modeling_hard_surface_and_gn.md`（无损硬表面修改器栈、实例化 Greeble、三层纵深布景与几何节点）
   - `references/materials_lighting_cinematography.md`（真实 PBR 数值表、70-20-10 配色、程序化旧化/卡通描边、开尔文灯光、有限体积雾、镜头语言与 5.3 合成器）
   - `references/modeling_rigging_animation.md`（约束优先机械绑骨、零穿模关节、4 姿态走路循环与音频包络口型/呼吸灯驱动）
4. **大体积 `ImageContent` 流式防截断**：`cli_adapters.py` 将 `asyncio.create_subprocess_exec` 的管道缓冲提升至 `32 MiB` 并实现 `_safe_readline`，同时 MCP 侧将预览图压为 `max_dim=960, JPEG quality=86`，彻底消除 `LimitOverrunError`。
5. **声明式扩展导演 CLI**：支持在 `~/Reelduct/orchestrator_clis.json` 中热插拔任意兼容 MCP 的第三方 Agent CLI。

---

## 6. 验收标准（DoD）

- **离线与真机冒烟用例**：[`tests/test_blender_orchestration.py`](../../tests/test_blender_orchestration.py)（10 项测试覆盖范式激活、Codex MCP flags 与自定义 CLI 注册、Poly Haven Mock、概念图 Mock、真实 `stdio` `blender-mcp` 握手、TTS JSON 响应处理、超大 `ImageContent` JSONL 读取、FFmpeg 序列封装 QC、5 份 Skill 工作区同步检查、以及真实 Blender 5.3.1 Metal 无头 Worker 全套 `rk` 新工具链渲染冒烟）。
- **生产交付门禁**：720p/1080p（Preview 20spp / Standard 36spp / Cinema 72spp）Cycles 或 EEVEE Metal 成片通过 `inspect_video_qc()`，画面无黑帧与严重穿模，支持基于 `scene.blend` 增量追改。
