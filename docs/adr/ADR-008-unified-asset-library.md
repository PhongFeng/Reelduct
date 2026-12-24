# ADR-008: 统一可视化资产库与跨范式 3D / 影棚复用架构

- **状态**: Accepted
- **日期**: 2026-12-24
- **关联模块**: `src/reelduct/agent/assets/`, `src/reelduct/server/routes/assets.py`, `src/reelduct/agent/engines/blender_orchestration/`, `src/reelduct/agent/engines/digital_human/`, `web/src/components/AssetLibraryView.tsx`, `web/src/components/AssetPickerModal.tsx`

---

## 1. 背景与问题

随着范式 3（MCP / Agent 编排 · Blender 3D）与范式 5（数字人 / 驱动生成 · VRoid VRM + 4K 虚拟影棚）全部上线并投入生产，创作者在实际使用中遇到三大瓶颈：

1. **数字人角色与 4K 影棚盲选**：Web 端只能看到文本下拉菜单（如 `vroid_sakura`、`tech_studio`），看不到角色形象与摄影棚实景画面。
2. **Blender 3D 工程资产一次性消耗**：每次 3D 编排生成的 `scene.blend`（含角色、骨骼、道具与布景）停留在项目私有工作区，无法沉淀复用；新建项目只能从零重复建模。
3. **缺少统一入口管理上传与 AI 自制资产**：用户需要统一查看、上传、重命名、删除资产，并能通过现有 AI 生图与 Blender 5.3 MCP 流程生产独立可复用资产。

---

## 2. 核心架构决策

### 2.1 存储分层：重资产留驻算力节点，轻目录与缩略图落云端

- **Mac mini 算力节点（零冗余存储与渲染）**：统一由 `UnifiedAssetStore` 纳管 4 类本地路径，**完全兼容已有目录零迁移**：
  - `~/Reelduct/avatars/<id>/`（`character.blend`, `character.json`, `preview.jpg`）
  - `~/Reelduct/scenes/<id>/`（`backdrop.{png,jpg,webp}`, `meta.json`, `preview.jpg`）
  - `~/Reelduct/cache/hdri/`（`<stem>.{exr,hdr}`, `<stem>_preview.jpg`）
  - `~/Reelduct/assets/<category>/<id>/`（`asset.blend`, `meta.json`, `preview.jpg`）
- **云端控制面（秒级可视浏览）**：SQLite 新增 `assets` 表（及 `projects.reference_asset_ids_json` 增量列）；云端磁盘仅保存经 Fail-Closed 鉴权保护的轻量缩略图 `_assets/<asset_id>/thumb.jpg`（约 50–150 KB），不向 VPS 搬运几十 MB 的 `.blend`/`.vrm`/`.exr`。

### 2.2 资产入库四大来源与用户可控选项

1. **节点自动扫描同步 (`sync_catalog`)**：Agent 每次握手 `server.welcome` 时自动扫描 4 个本地根目录，对缺失缩略图的资产调用 Blender 5.3 无头脚本 `asset_blender_ops.py` 自动补渲高清封面图（VRoid 角色自动降下 T-Pose 双臂拍半身定妆照、HDRI 渲染 Chrome+Matte LookDev 材质球），通过 Bearer 认证端点 `POST /api/node/assets/{id}/sync` 推送云端。
2. **本地资产上传 (`ingest_upload`)**：支持 `.vrm/.glb/.gltf/.fbx/.blend/.png/.jpg/.webp/.exr/.hdr`（≤200MB 流式上传），算力节点自动拉取、归一化落地/朝向并渲染缩略图。
3. **3D 工程精准提取 (`inspect_project` + `extract_from_project`)**：通过同步 WSS RPC `asset.inspect_project` / `asset.inspect_result` 读取已有项目的 `scene.blend` 对象树，同时支持快捷范围（`characters` / `environment` / `all`）与 **按单个对象名精确勾选 (`scope="objects"`, `object_names`)**，自动补全父子骨骼链、打包外部贴图、归零落地并渲染封面图。
4. **AI 独立制作新资产 (`generate_studio_backdrop` / `generate_3d_asset`)**：
   - 制作 4K 演播影棚时，**由用户显式决策生图通道**（`auto` / `token_plan` + 模型选择 / `codex_native`）；
   - 制作独立 3D 角色/道具/场景时，复用现有 Codex + Blender 5.3 MCP + 5 份技术美术专家手册闭环构建并存盘 `asset.blend`。

### 2.3 跨范式复用链路

- **Blender 3D 编排**：`blender-mcp` 新增 `blender_list_library_assets` 与 `blender_load_library_asset`（支持 `.blend` / `.vrm` / `.glb` / `.fbx` / `studio_backdrop` / `hdri`），`BlenderOrchestrationEngine` 去掉 `--factory-startup` 改用 `--clean-scene` 以保留 VRM 扩展，并将用户在 Web 端勾选的 `reference_asset_ids` 注入蓝图与执行 Prompt 强制优先加载复用。
- **数字人驱动生成**：`DigitalHumanEngine` 与 `digital-human-mcp` 通过 `UnifiedAssetStore` 解析任意自定义/上传/AI 生成的 `avatar` 与 `studio_backdrop` ID，实现 Web 可视卡片挑选 → 虚拟制片影棚直接挂接。

---

## 3. 后果与验收门禁

- **正面收益**：数字人主播与 4K 影棚彻底告别盲选；3D 工程资产可按对象级粒度沉淀并在后续项目中一键复调；云端 VPS 磁盘与带宽占用极低。
- **安全边界**：`/api/studio/assets` 与 `/api/studio/assets/{id}/thumb` 全部强制 Fail-Closed 管理员鉴权；`/api/node/assets/{id}/sync` 强制节点 Bearer 令牌校验；预置 `source="builtin"` 资产受删除保护。
- **自动化验证**：[`tests/test_asset_library.py`](../../tests/test_asset_library.py) 覆盖云端鉴权/同步/CRUD、MCP 工具暴露，以及 Mac mini 真机 Blender 5.3.1 对象检测 → 单对象提取 → 缩略图渲染 → `load_library_asset` 跨场景载入闭环。
