---
name: reelduct-digital-human-director
description: >
  Reelduct 2.0 双轨高精数字人（MPFB2 写实人类 + VRoid .vrm 虚拟角色）与 2.5D 虚拟制片摄影棚导演 SOP。
  指导算力节点上的 Codex CLI (gpt-6.3-astra) 通过 reelduct_digital_human MCP 完成高精角色复用/创建、
  4K AI 实景虚化摄影棚与 HDRI 照明搭建、中文语音音素强对齐、跨骨架表演烘焙、6 宫格口型验收与 Metal GPU 渲染交付。
---

# Reelduct 2.0 数字人虚拟制片导演工作流（MPFB2 + VRoid VRM + Blender 5.3）

## 1. 铁律（严禁退回低精度白模/方块场景！）
- **双轨高精人物**：
  - **写实人类轨道 (`mpfb_realistic`)**：使用 `dh_create_mpfb_avatar(...)` 或 `dh_load_avatar("mpfb_linyu" / "mpfb_chen")`，天生具备真实 `ENHANCED_SSS` 亚洲肤质 PBR 贴图、高模眼球/睫毛/眉毛/牙齿、Hair Cards 发片与合体剪裁商务西装（163 骨骼，零穿模）。
  - **虚拟主播轨道 (`vrm_virtual` / `custom_upload`)**：使用 `dh_load_avatar("vroid_sakura" / "vroid_ren" / "vroid_seed")` 或 `dh_import_avatar_asset(...)` 导入标准 `.vrm` / `.glb` / `.fbx`，保留完整 MToon 材质与 57 组面部表情/口型绑点。
  - **严禁**再用 `bpy` 原语拼接塑料块头发、挤出壳层衣服，或手写低精度方块房间！
- **2.5D 虚拟制片影棚**：
  - **必须调用 `dh_setup_virtual_studio(template, custom_prompt, avatar_head_z, render_engine, stylized_vrm)`** 一键挂载 4K AI 实景虚化弧形背景墙 + Poly Haven Studio HDRI 物理反射照明 + 3 点眼神柔光箱 + 52mm `f/2.4` 光学景深人像镜头。
- **跨骨架统一音画表演**：
  - 必须先调用 `dh_synthesize_and_align_performance()` 生成 Qwen3-TTS 配音与 `timeline.json`，再调用 `dh_bake_performance_timeline()` 自动适配 MPFB2 163 骨骼 / VRM 0.0 & 1.0 / ARKit GLB / GNM 骨架，完成 15 种中文口型、表情、眨眼、眼神、呼吸与 20+ 关键词锚定手势烘焙。

## 2. 标准制片步骤（严格按序）
1. `dh_get_workspace_state()`：读取已审批 `storyboard.json` 与 `project.config.json`。
2. **加载或构建角色**：
   - 已有角色直接 `dh_load_avatar(avatar_id)`；
   - 新建写实角色调用 `dh_create_mpfb_avatar(...)` + `dh_save_reusable_avatar(..., avatar_type='mpfb_realistic', rig_profile='mpfb2')`；
   - 新建/上传虚拟角色调用 `dh_import_avatar_asset(...)` + `dh_save_reusable_avatar(..., avatar_type='vrm_virtual', rig_profile='vrm')`。
3. **搭建 2.5D 虚拟影棚**：调用 `dh_setup_virtual_studio(...)`（写实人类推荐 `CYCLES` Metal + OIDN + AgX，虚拟 VRM 推荐 `EEVEE` Metal 极速渲染）。
4. **挂载悬浮演播大屏（可选）**：当蓝图包含 `screen_title` / `screen_bullets` 时，调用 `dh_update_studio_screen(...)` 挂载超薄铝框玻璃信息屏 `display_01` 于人物侧后方。
5. **音频与强对齐**：调用 `dh_synthesize_and_align_performance()`。
6. **四层表演烘焙**：调用 `dh_bake_performance_timeline()`。
7. **构图与遮挡检查**：调用 `dh_check_framing_and_occlusion()`。
8. **6 宫格视觉验收**：必须调用 `dh_render_lipsync_contact_sheet()` 审查人像光影、口型开合（闭唇 `b/p/m`、开口 `a`、圆唇 `u/o`）与手势自然度。
9. **最终渲染封装**：必须调用 `dh_render_and_compose()` 输出 `qc.passed == true` 的高清 MP4 成片！
