# ADR-007：数字人 2.0 双轨高精角色（MPFB2 + VRoid .vrm）与 2.5D 虚拟制片摄影棚架构

- **状态**：Accepted
- **日期**：2026-12-23
- **关联文档**：[05-digital-human-gnm.md](../paradigms/05-digital-human-gnm.md) · [ADR-006](ADR-006-gnm-v4-openxr-pca-reusable-avatars.md)

## 1. 背景与问题

数字人 v1.5（基于纯 Google GNM Body v4 裸网格 + Codex 代码挤出壳层服装/头发 + `bpy` 原语立方体搭建房间）虽然验证了中文口型对齐与资产复用的完整工程闭环，但实测成片暴露出两大结构性画质瓶颈：

1. **角色塑料感**：GNM v4 官方权重仅包含无纹理几何网格，靠 `bpy` 代码临时拼出的壳层衣服和块状头发在近景特写下难以达到广播级观感。
2. **场景粗糙感**：由 `bpy` 代码手写的基础长方体墙面、书架与平面灯在镜头中缺乏真实建筑细节、光学景深与物理环境反射。

同时，业务同时需要**写实 3D 人类主播**（科技讲解、企业发布、知识口播）与**高精虚拟角色**（二次元/品牌 IP/自定义 `.vrm` 虚拟主播）两条清晰轨道。

## 2. 架构决策

采用 **双轨高精角色资产 + 跨骨架统一表演驱动 + 2.5D 虚拟制片摄影棚**（Digital Human v2.0）：

1. **隔离式 Blender 5.3 官方扩展运行环境（`BLENDER_USER_RESOURCES`）**：
   - 将 Blender 用户扩展隔离至 `~/Reelduct/runtime/blender_user`，安装官方扩展 **MPFB2 (`v2.0.18`)** + MakeHuman CC0 System Assets & Suits 资产包，以及 **VRM Add-on (`v4.10.7`)**，不污染宿主机个人 Blender 配置。
   - `DigitalHumanEngine` 启动无头 Worker 时去掉 `--factory-startup`，改由 `--clean-scene` 清理默认场景物体，且 `rk.clear_scene()` 严禁调用 `read_factory_settings`，避免清空 VRM/MPFB2 扩展首选项。
2. **双轨高精角色构建与导入 (`avatar_builders.py`)**：
   - **写实 3D 人类 (`mpfb_realistic`)**：通过 MPFB2 `HumanService` 程序化构建成人体型，自动匹配真实亚洲/欧美/非裔 `ENHANCED_SSS` 摄影级皮肤 PBR 贴图（使用词边界正则严格区分 `male`/`female` 与 `asian`/`caucasian`），装备高模眼球、睫毛、眉毛、牙齿、舌头、发片（Hair Cards）与剪裁合体的 MakeHuman CC0 商务西装（带自动权重插值与底模隐藏 Mask，零穿模），绑定 163 骨骼 `default` 全身+面部骨架。
   - **虚拟主播 (`vrm_virtual` / `custom_upload`)**：通过 VRM Add-on 原生导入 `.vrm` 0.0 / 1.0（预置 CC0 `vroid_sakura`、`vroid_ren`、`vroid_seed`），并开放 Web UI `POST /api/studio/uploads/avatar`（≤150 MB 流式上传 `.vrm` / `.glb` / `.gltf` / `.fbx`），自动归一化朝向（`-Y` 朝向摄像机）、地面接地（`Z=0`）与缩放比例。
3. **跨骨架统一表演层 (`rig_adapters.py`)**：
   - 自动探测骨架类型（`vrm` / `mpfb2` / `arkit_glb` / `gnm`），实时测量静息态上臂向量以统一校准 T-Pose（VRoid）与 A-Pose（MPFB2/GNM）的自然下垂站姿；
   - 上臂采用 `Rx @ Rz @ Ry` 顺序合成、肘关节采用解剖学真实屈伸轴 `u_rest × (0, -1, 0)`，确保 20 组关键词锚定手势在任意骨架上双手自然张开、零交错穿模；
   - 15 种中文口型自动映射至 VRM 5 元音表情绑点（`viseme_PP` 精确闭唇归零）、MPFB2 21 根面部骨骼（下颌/唇周/口角/眼睑）、ARKit 52 形态键或 GNM 24 形态键。
4. **2.5D 虚拟制片摄影棚 (`studio_builder.py`)**：
   - 用 4K AI 实景虚化空影棚背景图（永久缓存 `tech_studio`、`warm_office`、`minimal_stage`，并支持 `custom` 模板运行时调用 `ConceptImageClient` 实时生成）贴合微弧形 LED 环幕（Light Path 相机光线隔离，避免背光冲淡肤色）；
   - 叠加匹配色温的 Poly Haven 2K Studio HDRI 物理反射照明、三点眼神光柔光箱、52mm `f/2.4` 光学浅景深镜头（对焦点锁定至人物眼部 `Studio_Focus_Eyes`）以及可选超薄拉丝铝悬浮玻璃大屏 `display_01`；
   - 写实人类默认 `Cycles Metal GPU + OpenImageDenoise + AgX`（M5 Pro 单帧实测 2.3~3.7s），虚拟 VRM 默认 `EEVEE Metal`（单帧实测 ~1.1s）。

## 3. 后果与权衡

- **收益**：人物材质、服装剪裁、背景建筑细节与电影浅景深实现跨世代质感跃升；同时支持写实与虚拟双轨及用户自有 `.vrm`/`.glb` 资产导入；100% 向下兼容既有 GNM v4 资产。
- **约束**：MPFB2 首次部署需缓存 ~320 MB MakeHuman CC0 资产包至 `~/Reelduct/runtime/blender_user`；渲染长段写实 Cycles 1080p 视频时耗时高于 EEVEE（720p 24fps 10s 约需 10–14 分钟，M5 Pro Metal 28 samples + OIDN 实测约 3s/帧）。
