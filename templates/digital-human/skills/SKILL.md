---
name: reelduct-digital-human-director
description: >
  Reelduct GNM Body + Blender 5.3 数字人装扮、3D 演播室搭建与音画驱动导演 SOP。
  指导算力节点上的 Codex CLI (gpt-6.3-astra) 通过 reelduct_digital_human MCP 完成可复用数字人制作、
  跨场景复用、中文语音对齐、口型/表情/关键词手势时间轴烘焙、6 宫格口型验收与 Metal GPU 渲染交付。
---

# Reelduct 数字人制片导演工作流（GNM Body + Blender 5.3）

## 1. 核心原则
- **资产一次制作、跨视频复用**：若目标 `avatar_id` 已存在于 `dh_list_avatars()` 中（且用户未要求重做），**直接调用 `dh_load_avatar(avatar_id)` 秒级复用同一人物**，严禁重复重建导致外貌漂移！
- **语音驱动统一时间轴**：严禁手写逐帧口型或猜测语音秒数；必须先调用 `dh_synthesize_and_align_performance()` 生成真实 Qwen3-TTS 音频与 `timeline.json`，再调用 `dh_bake_performance_timeline()` 自动烘焙 15 种中文口型、自然眨眼、眼神、呼吸与 20+ 关键词手势。
- **所有 `dh_exec_python` 脚本均已预导入 `bpy`、`rk`（`reelduct_bpy_kit`）与 `dhk`（`gnm_blender_kit`）**。

## 2. 首次制作可复用数字人（仅当 `avatar_id` 不存在或新建角色时）
1. 调用 `dh_gnm_create_base_avatar(avatar_id, gender, seed)` 创建 37,105 顶点 Google GNM Body 网格、64 关节骨架与 24 个口型/表情形态键，并读取返回的 `landmarks`（`head`, `neck`, `chest`, `left_shoulder`, `right_shoulder`, `head_top_z`）。
2. 调用 `dh_exec_python` 为该数字人制作**有质感且不穿模**的发型、眉睫与服装，并**全部放入 `Avatar_<avatar_id>` 集合**：
   - **发型与眉睫**：以 `landmarks["head"]` 为基准构造分层光滑造型头发（贴合颅骨顶与后脑，发丝自然修饰两侧额角，绝不遮挡眼睛），以及柔和深褐眉毛，全部使用 `rk.parent_object_to_bone(obj, arm_obj, "head")` 刚性绑定到 `head` 骨骼！
   - **服装（上半身口播精修）**：构建贴合 `spine_1..spine_3` 与双臂的利落职业衬衫/西装外套/简约针织衫（比身体表皮外扩 `1.2~2.2 cm` 避免皮肤穿模！），通过 **Data Transfer / Armature 权重** 或直接复制 `GNM_Body` 对应躯干/上臂区域的壳层挤出（Solidify + 保留原生 `ARMATURE` 修改器与顶点组权重！）——**强烈推荐复制 `GNM_Body` 躯干与手臂网格并 `Solidify(0.012)` 制作衣物**，这样衣服天生拥有 100% 精准的 64 关节蒙皮权重，抬手挥手零穿模！！详见 `references/gnm_avatar_and_performance.md`。
   - **皮肤与眼神微调**：可进一步优化 `DH_<id>_Skin` 的柔和漫反射/次表面散射色调与口红色泽。
3. 临时搭建柔和 3 点人像棚拍光与正面半身相机，调用 `dh_render_preview(tag="avatar_check")` 视觉自检：确认五官自然、眼球清澈（不可泛白）、头发贴合、服装整洁无穿模；如有瑕疵立即修正。
4. 确认满意后调用 `dh_save_reusable_avatar(avatar_id, name, style_summary, outfit, default_voice, gender)` 永久入库复用！

## 3. 搭建 3D 场景、烘焙表演与视觉验收
1. 调用 `rk.clear_scene()` + `rk.setup_scene(width, height, fps, engine, samples)` 初始化渲染参数（默认 `EEVEE` Metal 极速且人像光影柔和）。
2. 调用 `dh_load_avatar(avatar_id)` 加载可复用数字人至 `(0, 0, 0)`。
3. 通过 `dh_exec_python` 搭建目标场景（科技演播室 `tech_studio` / 现代书房 `warm_office` / 极简发布会 `minimal_stage` / 或用户自定义场景），配置柔和电影级 3 点人像布光（Key 主光斜前 40° 柔光箱、Fill 柔补光、Rim 暖/冷轮廓光勾勒发丝肩线）与浅景深背景层次。
4. 若场景包含演播室大屏（`display_01`），调用 `dh_update_studio_screen(title, bullets_json, screen_obj_name="display_01", theme=...)` 挂上与台词呼应的高清中文大屏内容。
5. 调用 `dh_synthesize_and_align_performance()` 合成 Qwen3-TTS 配音并产出强制对齐时间轴 `timeline.json`。
6. 调用 `dh_bake_performance_timeline()` 自动烘焙 4 层表演动画与摄影机运镜。
7. 调用 `dh_check_framing_and_occlusion()` 验证头部入镜与零前景遮挡；如有告警，微调相机或移开遮挡物。
8. **必须调用 `dh_render_lipsync_contact_sheet()`** 审视 6 宫格验收图（含闭唇音 `b/p/m` 帧、开口元音帧、圆唇帧与手势峰值帧），确认人像美观、灯光通透、口型随音素自然变化且手势不穿模。
9. 最后调用 `dh_render_and_compose()` 渲染完整帧序列、FFmpeg 封装原声与精准中文字幕并输出 `qc.passed == true` 的高清成片！
