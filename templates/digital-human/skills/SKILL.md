---
name: reelduct-digital-human-director
description: >
  Reelduct 虚拟数字人（VRoid .vrm / 自定义 .glb/.fbx 虚拟角色）与 2.5D 虚拟制片摄影棚导演 SOP。
  指导算力节点上的 Codex CLI (gpt-6.3-astra) 通过 reelduct_digital_human MCP 完成虚拟角色复用/导入、
  4K AI 实景虚化摄影棚与 HDRI 照明搭建、中文语音音素强对齐、跨骨架表演烘焙、6 宫格口型验收与 Metal GPU 渲染交付。
---

# Reelduct 虚拟数字人制片导演工作流（VRoid VRM + Blender 5.3）

## 1. 铁律（严禁退回低精度白模/方块场景！）
- **高精虚拟主播资产**：
  - 使用 `dh_load_avatar("vroid_sakura" / "vroid_ren" / "vroid_seed")` 直接复用已缓存的 CC0 VRoid `.vrm` 虚拟主播，或调用 `dh_import_avatar_asset(...)` 导入用户上传的 `.vrm` / `.glb` / `.fbx` 模型，保留完整 MToon 材质与 57 组面部表情/口型绑点。
  - **严禁**再用 `bpy` 原语拼接塑料块头发、挤出壳层衣服，或手写低精度方块房间！
- **2.5D 虚拟制片影棚与锐利演播大屏**：
  - **必须调用 `dh_setup_virtual_studio(template, custom_prompt, avatar_head_z, render_engine, stylized_vrm=True)`** 一键挂载 4K AI 实景虚化弧形背景墙 + Poly Haven Studio HDRI 物理反射照明 + 3 点眼神柔光箱 + 52mm `f/8.0` 广播级清晰人像镜头（确保主播与大屏文字同时锐利，背景墙自带 `f/2.0` 光学虚化）。
  - 演播大屏必须使用 `dh_update_studio_screen(...)` 生成并打包 1920×1080 锐利 PNG 贴图，**严禁**挂载未补齐尾帧的图片序列（防止尾帧缺图变紫色）。
- **跨骨架统一音画表演**：
  - 必须先调用 `dh_synthesize_and_align_performance()` 生成 Qwen3-TTS 配音与 `timeline.json`，再调用 `dh_bake_performance_timeline()` 自动适配 VRM 0.0 & 1.0 / ARKit GLB / FBX 骨架，完成 15 种中文口型、表情、眨眼、平滑视线、呼吸与 20+ 关键词锚定手势烘焙。
  - **严禁**再通过 `dh_exec_python` 在已有关键帧上叠加旋转眼球骨骼 `J_Adj_*_FaceEye`（会导致眼球锯齿闪动）。

## 2. 标准制片步骤（严格按序）
1. `dh_get_workspace_state()`：读取已审批 `storyboard.json` 与 `project.config.json`。
2. **加载或导入虚拟角色**：
   - 已有角色直接 `dh_load_avatar(avatar_id)`；
   - 新建/上传虚拟角色调用 `dh_import_avatar_asset(...)` + `dh_save_reusable_avatar(..., avatar_type='vrm_virtual' | 'custom_upload', rig_profile='vrm')`。
3. **搭建 2.5D 虚拟影棚**：调用 `dh_setup_virtual_studio(..., stylized_vrm=True)`（推荐 `EEVEE` Metal 极速渲染，亦可选 `CYCLES` Metal 电影光影）。
4. **挂载悬浮演播大屏（可选）**：当蓝图包含 `screen_title` / `screen_bullets` 时，调用 `dh_update_studio_screen(...)` 挂载超薄铝框玻璃信息屏 `display_01` 于人物侧后方。
5. **音频与强对齐**：调用 `dh_synthesize_and_align_performance()`。
6. **四层表演烘焙**：调用 `dh_bake_performance_timeline()`。
7. **构图与遮挡检查**：调用 `dh_check_framing_and_occlusion()`。
8. **6 宫格视觉验收**：必须调用 `dh_render_lipsync_contact_sheet()` 审查人像光影、口型开合（闭唇 `b/p/m`、开口 `a`、圆唇 `u/o`）与手势自然度。
9. **最终渲染封装**：必须调用 `dh_render_and_compose()` 输出 `qc.passed == true` 的高清 MP4 成片！
