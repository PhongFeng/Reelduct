# ADR-007：数字人 2.0 虚拟角色架构（VRoid .vrm + 2.5D 虚拟制片摄影棚）与写实人类轨道退场

- **状态**：Accepted（2026-12-24 修订：聚焦纯虚拟角色，彻底移除低质感写实人类轨道）
- **日期**：2026-12-23（2026-12-24 更新）
- **关联文档**：[05-digital-human-gnm.md](../paradigms/05-digital-human-gnm.md) · [ADR-006](ADR-006-gnm-v4-openxr-pca-reusable-avatars.md)

## 1. 背景与问题

数字人 v1.5（基于纯裸网格 + 代码挤出壳层服装/头发 + `bpy` 原语立方体搭建房间）存在明显塑料感与粗糙场景感；随后尝试引入开源写实 3D 人类扩展进行双轨验证后，实测发现传统开源写实人类资产在近景表情与材质上仍存在明显恐怖谷与廉价感，而 **VRoid `.vrm` 虚拟角色 + 4K AI 实景虚化摄影棚 + Poly Haven HDRI** 表现自然生动、渲染极速且品质远超预期。

因此明确产品与架构收敛方向：**彻底清理移除写实 3D 人类轨道与相关资产，数字人范式专注高精 3D 虚拟角色**（预置 VRoid `.vrm` + 自定义 `.vrm` / `.glb` / `.fbx` 上传）。

## 2. 架构决策

采用 **纯虚拟高精角色资产 + 跨骨架统一表演驱动 + 2.5D 虚拟制片摄影棚**：

1. **隔离式 Blender 5.3 官方扩展运行环境（`BLENDER_USER_RESOURCES`）**：
   - 将 Blender 用户扩展隔离至 `~/Reelduct/runtime/blender_user`，仅保留官方 **VRM Add-on (`v4.10.7`)**，不污染宿主机个人 Blender 配置。
   - `DigitalHumanEngine` 启动无头 Worker 时使用 `--clean-scene` 清理默认物体，且 `rk.clear_scene()` 不调用 `read_factory_settings`，避免清空 VRM 扩展首选项。
2. **虚拟主播资产库与自定义上传 (`avatar_builders.py`)**：
   - 预置 3 位 CC0 VRoid `.vrm` 虚拟主播：`vroid_sakura`（星野樱）、`vroid_ren`（晴川莲）、`vroid_seed`（小芽）。
   - 开放 Web UI `POST /api/studio/uploads/avatar`（≤150 MB 流式上传 `.vrm` / `.glb` / `.gltf` / `.fbx`），自动归一化朝向（`-Y` 朝向摄像机）、地面接地（`Z=0`）与缩放比例并永久入库复用。
3. **跨骨架统一表演层 (`rig_adapters.py`)**：
   - 自动探测骨架类型（`vrm` / `arkit_glb` / `gnm`），实时测量静息态上臂向量校准 T-Pose 自然下垂站姿；
   - 上臂采用 `Rx @ Rz @ Ry` 顺序合成、肘关节采用解剖学屈伸轴 `u_rest × (0, -1, 0)`，确保 20 组关键词锚定手势双手自然张开、零穿模；
   - 15 种中文口型映射至 VRM 5 元音表情绑点（`viseme_PP` 精确闭唇归零）或 ARKit 52 形态键，同时兼容历史数据库记录的安全回落转换。
4. **2.5D 虚拟制片摄影棚 (`studio_builder.py`)**：
   - 用 4K AI 实景虚化空影棚背景图（`tech_studio`、`warm_office`、`minimal_stage`，并支持 `custom` 模板运行时调用 `ConceptImageClient` 实时生成）贴合微弧形 LED 环幕（Light Path 相机光线隔离）；
   - 叠加匹配色温的 Poly Haven 2K Studio HDRI 物理反射照明、三点眼神光柔光箱、52mm `f/2.4` 光学浅景深镜头（对焦点锁定至人物眼部）以及可选超薄拉丝铝悬浮玻璃大屏 `display_01`；
   - 默认采用 `EEVEE Metal` 极速渲染（M5 Pro 单帧实测 ~1.1s），同时可选 `Cycles Metal GPU` 电影光影。

## 3. 后果与权衡

- **收益**：彻底消除开源写实 3D 人脸恐怖谷观感，聚焦表现力最强、渲染速度极快的虚拟人制片闭环；减少 Mac mini 磁盘占用与扩展维护复杂度。
- **兼容性**：云端数据库 `_row_to_project` 与 Pydantic `GenerationOptions` 均对历史遗留的写实轨道字段自动安全回落为 `vrm_virtual` / `vroid_sakura`，保证历史项目列表与详情页零报错。
