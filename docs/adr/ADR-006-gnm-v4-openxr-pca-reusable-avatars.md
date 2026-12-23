# ADR-006：Google GNM v4 纯 NumPy 跨拓扑口型求解与资产/表演分离永久角色库

- **状态**：Accepted
- **日期**：2026-12-23
- **涉及组件**：`src/reelduct/agent/engines/digital_human/gnm_loader.py`、`gnm_blender_kit.py`、`avatar_store.py`、`mandarin_aligner.py`、`mcp_server.py`

## 1. 背景与问题陈述

范式 5（数字人/驱动生成）基于开源 **Google GNM Body v4 (Apache 2.0)** + **Blender 5.3** + **Mac mini Codex CLI** 构建，设计中遇到三个决定成败的核心技术问题：
1. **运行时依赖冲突**：官方 GNM 示例代码依赖 TensorFlow/JAX，无法直接跑在 Blender 5.3 内嵌 Python 3.13 中；
2. **关键拓扑错位陷阱**：实测发现 `gnm_body.npz` 的头部皮肤顶点（17,821 个）与 `gnm_openxr_head.npz` 的皮肤顶点索引排列完全不同（直接按索引映射上唇 `IoU = 0.000`，相对误差高达 `0.72`），若直接拷贝位移会导致整张脸严重撕裂；
3. **角色一致性与效率问题**：若每次拍视频都重新从零构建数字人与服饰，不仅耗时，更会导致同一主播在不同视频里长相和穿搭漂移。

## 2. 备选方案对比

| 方案 | 优点 | 缺点 | 结论 |
| :--- | :--- | :--- | :--- |
| **A. 在 Blender 外跑 TensorFlow/JAX 导出每帧 Alembic 缓存** | 无需手写投影 | 依赖臃肿、Alembic 单条视频体积动辄数百 MB，且无法在 Blender 内灵活装扮和二次编辑骨骼 | 淘汰 |
| **B. 朴素按顶点索引或近邻插值把 `gnm_openxr_head` 套到 `gnm_body`** | 看似简单 | 实测 `upper_lip IoU = 0.0`，口唇内侧与牙齿拓扑错位导致严重畸变 | 淘汰 |
| **C. 纯 NumPy 三文件桥梁求解 `OpenXR(68) → PCA(383) → GNM Body` + 资产/表演分离永久角色库（本决策）** | 零重型框架依赖；跨拓扑数学精确（`gnm_head` 与 OpenXR `IoU = 1.000000`）；一次构建入库后跨场景零重建复用 | 需预先缓存 `gnm_body.npz` + `gnm_head.npz` + `gnm_openxr_head.npz` 三份官方权重（合计 ~158 MB） | **采纳** |

## 3. 决策详情

1. **纯 NumPy 三文件跨拓扑精确映射**：
   - 验证确认 `gnm_head.npz` 与 `gnm_openxr_head.npz` 在面部皮肤/唇/齿/舌/虹膜具备精确 `IoU = 1.000000`，且与 `gnm_body.npz` 共享**完全一致顺序的 383 维 `expression_names`**；
   - 通过纯 NumPy 求解正则最小二乘 $(T^\top T + 10^{-4}I)W = T^\top S$ 得到 `W_pca_oxr`（缓存为 `openxr_to_pca_v4.npy`），再投影至 `gnm_body.npz` 的 383 维 `expression_basis`，直接生成 15 个中文口型 + 8 个防口型冲突表情 + 2 个眨眼原生 Blender Shape Keys；
   - 统一使用右手系 `+90° X` 旋转 `(x, y, z) -> (x, -z, y)` 转换坐标系并将最低脚底顶点对齐至 `Z = 0`。
2. **资产构建与表演驱动彻底分离（`AvatarStore`）**：
   - 首次创建角色时，由 Codex CLI 基于 GNM 基底完成分层发型、眉毛及**躯干壳体蒙皮 + `SOLIDIFY` 零穿模骨骼服饰**装扮，调用 `dh_save_reusable_avatar` 持久化至 `~/Reelduct/avatars/<avatar_id>/character.blend`（含打包纹理）、`identity.npz`、`character.json` 与 `preview.jpg`；
   - 节点心跳实时广播 `capabilities.avatars` 供 Web 制片台直接选择复用；后续任何新场景任务调用 `dh_load_avatar` 跳过重建，确保跨场景 100% 人物一致性。
3. **音频优先中文强对齐与 6 宫格验收**：
   - 以本地 `Qwen3-TTS Base-bf16` 真实音频为基准，经 `mlx-whisper (word_timestamps=True)` + `pypinyin` 音节序列对齐回简体原稿，叠加 WAV RMS 静音闭口门控与 `-0.35s` 关键词手势预备起势，并通过 6 宫格诊断图（`Opening / Viseme_PP / Viseme_aa / Viseme_ou / Gesture_Peak / Closing`）由多模态导演视觉验收后再渲染。

## 4. 影响与验证

- **验证证据**：[`tests/test_digital_human.py`](../../tests/test_digital_human.py) 实测真实 GNM v4 `viseme_aa` 下唇位移及 Blender 5.3.1 跨场景复用全通过；生产双真机 E2E 验证了 `presenter_001`（林语）在 `tech_studio` 首次构建入库（`art_cbe03d99a94c`）与在 `warm_office` 零重建复用触发三指手势 `count_three`（`art_00cdcc9614c5`）。
