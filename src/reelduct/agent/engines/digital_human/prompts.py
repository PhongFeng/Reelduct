"""Prompt builders for Paradigm 5: Digital Human & Avatar Driven Generation (GNM + Blender 5.3 + Codex CLI)."""
from __future__ import annotations

import json
from typing import Any

from reelduct.agent.engines.digital_human.mandarin_aligner import SUPPORTED_CAMERAS, SUPPORTED_GESTURES
from reelduct.core.protocol import RunDispatchMessage

SCENE_TEMPLATE_DESC: dict[str, str] = {
    "tech_studio": "2.5D 旗舰科技演播室（4K 胡桃木格栅与琥珀/青色灯带实景虚化摄影棚背景 + Poly Haven HDRI + 三点人像眼神光 + 可选悬浮玻璃演播屏 display_01）",
    "warm_office": "2.5D 温暖现代书房/工作室（4K 橡木书架、绿植与午后暖阳实景虚化摄影棚背景 + 暖调 Studio HDRI + f/2.4 电影人像景深）",
    "minimal_stage": "2.5D 极简高端发布会舞台（4K Apple Keynote 风格弧形浅灰白摄影棚背景 + 柔和顶棚光环 + 三点棚拍布光）",
    "custom": "AI 实时生成定制 4K 实景虚化摄影棚背景（按 dh_scene_prompt 描述生成无人物实景影棚）",
}

AVATAR_TYPE_DESC: dict[str, str] = {
    "vrm_virtual": "虚拟主播角色 (VRoid .vrm 标准骨骼与高精动漫表情口型)",
    "custom_upload": "用户自定义上传虚拟角色 (.vrm / .glb / .fbx)",
    "gnm_legacy": "Google GNM Body v4 参数化人体基底",
}


def build_digital_human_blueprint_prompt(
    dispatch: RunDispatchMessage,
    *,
    existing_avatars: list[dict[str, Any]],
    evolution_section: str = "",
    existing_storyboard: dict[str, Any] | None = None,
) -> str:
    opts = dispatch.options
    avatar_exists = any(a.get("id") == opts.avatar_id for a in existing_avatars)
    avatar_type_label = AVATAR_TYPE_DESC.get(opts.avatar_type, AVATAR_TYPE_DESC["vrm_virtual"])
    avatar_note = (
        f"复用已入库高精角色 `{opts.avatar_id}`（类型={avatar_type_label}，无需重做外貌）"
        if (avatar_exists and not opts.avatar_create_prompt.strip() and not opts.avatar_upload_id.strip())
        else f"将在 Stage 2 创建或导入新数字人 `{opts.avatar_id}`（类型={avatar_type_label}，性别={opts.avatar_gender}，服饰={opts.avatar_outfit}，定制描述={opts.avatar_create_prompt or '大方得体的现代科技主播'}）"
    )
    scene_desc = (
        opts.dh_scene_prompt.strip()
        if opts.dh_scene_template == "custom" and opts.dh_scene_prompt.strip()
        else SCENE_TEMPLATE_DESC.get(opts.dh_scene_template, SCENE_TEMPLATE_DESC["tech_studio"])
    )

    prior_block = ""
    if existing_storyboard:
        prior_block = (
            "\n## 当前已有数字人表演蓝图（请在保留核心意图基础上按新指令修订）\n"
            f"```json\n{json.dumps(existing_storyboard, ensure_ascii=False, indent=2)}\n```\n"
        )

    history_lines = []
    for m in dispatch.conversation_context[-6:]:
        role = "用户" if m.get("role") == "user" else "导演"
        history_lines.append(f"- {role}: {str(m.get('content') or '')[:260]}")
    history_block = ("\n## 最近对话上下文\n" + "\n".join(history_lines) + "\n") if history_lines else ""

    return f"""你是 Reelduct 的首席数字人表演与虚拟演播室导演。
请根据用户需求，规划一份**可直接审阅与逐句修改的数字人表演协议蓝图**，写入当前工作区的 `storyboard.json`。

⚠️ **重要限制**：本阶段为「Stage 1 表演蓝图策划与审批」，**禁止启动 Blender 渲染或合成语音**，仅需规划高质量的中文口播台词、表情、视线、关键词锚点手势、场景与大屏内容并写入 `storyboard.json`。

## 用户口播与表演需求
{dispatch.prompt}

## 当前数字人与场景配置
- 数字人角色：`{opts.avatar_id}` — {avatar_note}
- 声音音色：`{opts.voice}` ({opts.language}) · 风格：{opts.voice_instruct}
- 3D 场景：`{opts.dh_scene_template}` — {scene_desc}
- 景别构图：`{opts.dh_framing}` | 画幅：`{opts.aspect_ratio}` | 渲染：`{opts.dh_render_engine}` ({opts.dh_quality})

## 合法动作白名单 (`actions[].type`)
{", ".join(SUPPORTED_GESTURES)}

## 合法运镜白名单 (`camera`)
{", ".join(SUPPORTED_CAMERAS)}
{prior_block}{history_block}
{evolution_section}

## `storyboard.json` 输出规范（必须严格遵守）
请写入完整合法 JSON 至工作区根目录 `storyboard.json`，同时提供 `performance`（标准数字人协议）与与之同构的 `scenes`（供 Web 制片台编辑）：
```json
{{
  "title": "视频标题",
  "paradigm": "digital_human",
  "character": {{
    "id": "{opts.avatar_id}",
    "name": "星野樱（示例，可自定义中文艺名）",
    "gender": "{opts.avatar_gender}",
    "outfit": "{opts.avatar_outfit}",
    "style_summary": "简述发型、服装配色与整体气质"
  }},
  "voice": {{
    "id": "{opts.voice}",
    "language": "{opts.language}",
    "speed": {opts.dh_speech_speed},
    "instruct": "{opts.voice_instruct}"
  }},
  "scene": {{
    "template": "{opts.dh_scene_template}",
    "custom_prompt": "{opts.dh_scene_prompt}",
    "lighting": "soft_studio",
    "screen_title": "演播室大屏 display_01 的主标题（8~18字）",
    "screen_bullets": ["大屏核心要点 1", "大屏核心要点 2", "大屏核心要点 3"],
    "props": [{{"id": "display_01", "type": "large_screen"}}]
  }},
  "performance": [
    {{
      "id": "perf_01",
      "title": "开场微笑问候",
      "text": "大家好，欢迎来到今天的科技频道。",
      "narration": "大家好，欢迎来到今天的科技频道。",
      "expression": {{"smile": 0.65, "warm": 0.3}},
      "gaze": "camera",
      "actions": [{{"type": "wave_right_hand", "anchor": "大家好"}}],
      "camera": "medium_shot",
      "visual_plan": "半身演播室机位，微笑挥手问好"
    }}
  ],
  "scenes": [
    {{
      "id": "perf_01",
      "title": "开场微笑问候",
      "text": "大家好，欢迎来到今天的科技频道。",
      "narration": "大家好，欢迎来到今天的科技频道。",
      "expression": {{"smile": 0.65, "warm": 0.3}},
      "gaze": "camera",
      "actions": [{{"type": "wave_right_hand", "anchor": "大家好"}}],
      "camera": "medium_shot",
      "visual_plan": "半身演播室机位，微笑挥手问好"
    }}
  ]
}}
```
要求：
1. `performance` 与 `scenes` 保持完全一致的条目数组（通常 2~5 段自然中文口播，总字数适中自然；若用户直接给出了逐字稿，请原汁原味保留并合理分段！）。
2. 每段 `actions[].anchor` 必须是该段 `text` 中**真实出现的 2~6 字中文关键词**（如 `"大家好"`、`"人工智能"`），以便系统在 Stage 2 按音频毫秒时间戳精准触发手势！
3. `expression` 可使用键：`smile`、`warm`、`serious`、`curious`、`excited`、`brow_up`、`brow_down`（权重 `0.0~0.9`）。
4. 写完 `storyboard.json` 后，用简明中文总结角色设定、场景规划、台词段数与关键手势锚点，等待管理员审批。
"""


def build_digital_human_execution_prompt(
    dispatch: RunDispatchMessage,
    *,
    avatar_exists: bool,
    force_recreate_avatar: bool,
    width: int,
    height: int,
    fps: int,
    render_samples: int,
    evolution_section: str = "",
) -> str:
    opts = dispatch.options
    is_vrm = opts.avatar_type != "gnm_legacy"
    if opts.avatar_upload_id.strip():
        avatar_instruction = (
            f"用户已上传自定义 3D 虚拟人模型（`project.config.json[\"avatar_upload_local_path\"]`）。\n"
            f"  1) 先调用 `dh_import_avatar_asset(asset_path=<avatar_upload_local_path>, avatar_id='{opts.avatar_id}', avatar_type='custom_upload')` 导入并自动归一化朝向与骨骼；\n"
            f"  2) 调用 `dh_save_reusable_avatar(avatar_id='{opts.avatar_id}', name='{opts.avatar_id}', avatar_type='custom_upload', rig_profile=<返回的 rig_profile>)` 入库永久复用！"
        )
    elif avatar_exists and not force_recreate_avatar:
        avatar_instruction = (
            f"高精虚拟人资产 `{opts.avatar_id}` 已存在于本地资产库中！**禁止重新构建基础网格或套简易方块壳层**，"
            f"请在清空初始物体后直接调用 `dh_load_avatar(avatar_id='{opts.avatar_id}')` 秒级复用该角色，保持跨视频外貌 100% 一致！"
        )
    else:
        vrm_fallback = "AvatarSample_B.vrm" if opts.avatar_gender == "male" else "AvatarSample_A.vrm"
        avatar_instruction = (
            f"虚拟角色 `{opts.avatar_id}` 尚未入库。请调用 `dh_import_avatar_asset(asset_path='{vrm_fallback}', avatar_id='{opts.avatar_id}', avatar_type='vrm_virtual')` 导入 VRoid 高精模型，"
            f"并用 `dh_save_reusable_avatar(..., avatar_type='vrm_virtual', rig_profile='vrm')` 入库复用！"
        )

    return f"""你是 Reelduct 首席虚拟数字人制片导演 Agent。请先阅读 `skills/SKILL.md`，严格使用已挂载的 `reelduct_digital_human` MCP 制片工具链交付广播级虚拟数字人成片。

## 本次任务指令
{dispatch.prompt}

## 目标制作规格
- 分辨率与帧率：`{width}×{height} @ {fps} fps`（比例 `{opts.aspect_ratio}`）
- 渲染引擎：`{opts.dh_render_engine}` Metal GPU（samples={render_samples} · AgX）
- 角色类型：`{opts.avatar_type}` | 角色 ID：`{opts.avatar_id}` | 景别：`{opts.dh_framing}`
- 演播场景：`{opts.dh_scene_template}`（2.5D 虚拟制片 4K 虚化影棚 + Poly Haven Studio HDRI）
- 音色：`{opts.voice}` ({opts.language}) | 烧录中文字幕：`{opts.enable_subtitles}`

## 数字人资产策略（严格遵守）
{avatar_instruction}

{evolution_section}

## 必选执行闭环（严禁手写粗糙方块房间或塑料壳层！）
1. 调用 `dh_get_workspace_state()` 读取已审批 `storyboard.json` 与 `project.config.json`。
2. 准备虚拟人角色：按上述策略加载已有角色（`dh_load_avatar`）或导入新角色（`dh_import_avatar_asset`）并保存复用。记录角色的头部高度 `head_z`（约 `1.40~1.62m`）。
3. **必须调用 `dh_setup_virtual_studio(...)`** 一键搭建 2.5D 虚拟制片摄影棚：
   - 若本片带有右侧悬浮演播大屏 `display_01`，请先在加载角色时设置 `location_json="[-0.36, 0, 0]"`，并传入 `avatar_x=-0.36` 形成主播居左 1/3、大屏居右 2/3 的经典广播级双栏构图（无大屏时用 `avatar_x=0.0`）；
   - 传入 `template='{opts.dh_scene_template}'`、`custom_prompt='{opts.dh_scene_prompt}'`、`avatar_head_z=<head_z + 0.05>`、`render_engine='{opts.dh_render_engine}'`、`stylized_vrm={str(is_vrm)}`；
   - 该工具会自动加载 4K AI 实景虚化摄影棚弧形背景墙 + 匹配 Poly Haven 2K Studio HDRI + 3 点人像眼神柔光箱 + 52mm `f/8.0` 广播级全景深镜头（保证主播与悬浮演播大屏同时锐利清晰，背景 4K 墙自带自然 `f/2.0` 实景虚化）。**禁止再用 bpy 方块手工搭建粗糙房间墙面或柱子！**
4. 若 `storyboard.json["scene"]` 指定了 `screen_title` / `screen_bullets`，**必须调用 `dh_update_studio_screen(...)`** 在人物右侧挂上一块 1920×1080 锐利超薄悬浮玻璃大屏 `display_01`（默认位置 `[0.38, 0.52, 1.38]`、旋转 `-12°`、尺寸 `0.88×0.495m`，100% 完整入镜且紧贴焦平面清晰锐利，贴图自动打包绝不出现紫屏）。**严禁自行向 `display_01` 挂载未补帧的图片序列，避免尾帧缺图变紫！**
5. 调用 `dh_synthesize_and_align_performance()` 合成 Qwen3-TTS 配音、执行 `mlx-whisper + pypinyin` 中文音素/关键词强对齐并生成 `timeline.json`。
6. 调用 `dh_bake_performance_timeline()` 将 15 种中文口型、表情、自然眨眼、平滑视线、呼吸、20+ 关键词手势与运镜自动烘焙至虚拟人骨架（自动适配 VRoid VRM 0.0 & 1.0 / ARKit GLB / FBX）。**严禁再通过 `dh_exec_python` 逐帧叠加修改眼球骨骼 `J_Adj_*_FaceEye`，否则会导致眼球来回闪动！**
7. 调用 `dh_check_framing_and_occlusion()` 验证头部安全区入镜且零前景遮挡；如有告警立即微调相机或屏位。
8. **必须调用 `dh_render_lipsync_contact_sheet()`** 审视 6 宫格口型/闭唇/手势/影棚光影验收图（检查面部表情生动、双手自然张开、口型清晰）。
9. **必须调用 `dh_render_and_compose(burn_subtitles={str(opts.enable_subtitles)})`** 完成 Metal GPU 帧序列渲染、FFmpeg 音画与中文字幕封装及质量门禁校验，确认 `qc.passed == true` 后输出简洁中文交付总结。
"""


DANCE_STAGE_DESC: dict[str, str] = {
    "cyber_neon_stage": "霓虹赛博镜面舞台（暗黑镜面反射地板 + 青/玫红霓虹灯柱 + 顶部圆环桁架 + 节拍脉冲双色轮廓光 + Fog Glow 舞台辉光）",
    "golden_cabaret_stage": "暖金高定演艺舞台（拉丝金舞台底座 + 红丝绒背景柱 + 温暖柔光主灯 + 电影感金边轮廓光）",
    "kpop_white_cyc": "韩流打歌纯白无影棚（明亮光滑白色地面 + 粉紫氛围灯柱 + 均匀显白时尚打光）",
    "custom_3d": "定制 3D 歌舞舞台",
}


def build_dance_mv_blueprint_prompt(
    dispatch: RunDispatchMessage,
    *,
    available_motions: list[dict[str, Any]],
    evolution_section: str = "",
    existing_storyboard: dict[str, Any] | None = None,
) -> str:
    opts = dispatch.options
    stage_desc = DANCE_STAGE_DESC.get(opts.dance_stage_template, DANCE_STAGE_DESC["cyber_neon_stage"])
    chosen_motion = next((m for m in available_motions if m.get("id") == opts.dance_motion_id), None) or (
        available_motions[0] if available_motions else None
    )
    motion_text = (
        f"`{chosen_motion['id']}` — {chosen_motion['name']}（{chosen_motion.get('summary', '')}）"
        if chosen_motion
        else "（将在执行阶段选用资产库首位可用舞蹈动作）"
    )
    prior_block = (
        f"\n## 当前已有舞蹈 MV 蓝图\n```json\n{json.dumps(existing_storyboard, ensure_ascii=False, indent=2)}\n```\n"
        if existing_storyboard
        else ""
    )
    return f"""你是 Reelduct 的首席虚拟偶像 3D 舞蹈 MV 导演。
当前处于 **【Stage 1：3D 舞蹈 MV 演出蓝图策划（等待审批）】**，**禁止启动渲染**，只需将分段运镜、灯光氛围与表情节奏蓝图写入 `storyboard.json`！

## 导演创作需求
{dispatch.prompt}

## 本次舞蹈 MV 参数配置
- 虚拟偶像高模：`{opts.avatar_id}`
- 选定舞蹈动作资产：{motion_text}
- 3D 歌舞舞台：`{opts.dance_stage_template}` — {stage_desc}
- 运镜策略：`{opts.dance_camera_mode}` | 发裙物理烘焙：`{"开启" if opts.dance_enable_physics else "关闭"}`
- 画面规格：`{opts.aspect_ratio}` @ `{opts.fps}fps` · `{opts.dh_render_engine}` Metal GPU · 时长上限 `{opts.dance_max_duration_sec:.0f}s`
{prior_block}{evolution_section}

## 必须写入 `storyboard.json` 的严格 JSON 结构
```json
{{
  "title": "精炼吸引人的虚拟偶像舞蹈 MV 标题",
  "paradigm": "digital_human",
  "dh_mode": "dance",
  "character": {{"id": "{opts.avatar_id}", "name": "{opts.avatar_id}", "style_summary": "虚拟偶像舞台造型"}},
  "scene": {{"template": "{opts.dance_stage_template}", "lighting": "beat_reactive_stage"}},
  "motion": {{"id": "{chosen_motion['id'] if chosen_motion else opts.dance_motion_id}", "name": "{chosen_motion['name'] if chosen_motion else ''}"}},
  "scenes": [
    {{
      "id": "mv_01",
      "title": "开场亮相 · 全身全景",
      "narration": "开场节拍切入，低机位全景展示偶像身姿与舞台镜面反射，微笑看向镜头",
      "camera": "DCAM_FrontFull",
      "visual_plan": "双色霓虹轮廓光随鼓点脉动，头发与裙摆随首个律动甩起"
    }},
    {{
      "id": "mv_02",
      "title": "主歌律动 · 3/4 丝滑环绕",
      "narration": "镜头 45° 丝滑轨道环绕，突出全身舞步流畅度与灯光反射层次",
      "camera": "DCAM_Orbit",
      "visual_plan": "节奏感强的摆胯与手臂律动，背景光柱形成纵深虚化"
    }},
    {{
      "id": "mv_03",
      "title": "副歌高潮 · 魅力特写与定格",
      "narration": "切入上半身魅力特写，捕捉偶像眨眼微笑与发丝飘动，最后回拉全景收尾",
      "camera": "DCAM_CloseIdol",
      "visual_plan": "f/2.4 电影浅景深与 Fog Glow 辉光拉满舞台氛围"
    }}
  ],
  "performance": []
}}
```
请将 `performance` 与 `scenes` 保持一致写入 `storyboard.json`，完成后用简洁中文总结舞台灯光、舞步亮点与机位切换方案，等待管理员审批。
"""


def build_dance_mv_execution_prompt(
    dispatch: RunDispatchMessage,
    *,
    width: int,
    height: int,
    fps: int,
    render_samples: int,
    resolved_motion_id: str,
    evolution_section: str = "",
) -> str:
    opts = dispatch.options
    return f"""你是 Reelduct 首席虚拟偶像 3D 舞蹈 MV 制片导演 Agent。请使用已挂载的 `reelduct_digital_human` MCP 工具链交付一条丝滑炫酷的 3D 舞台跳舞 MV！

## 制作规格
- 分辨率与帧率：`{width}×{height} @ {fps} fps`（`{opts.aspect_ratio}`）
- 渲染引擎：`{opts.dh_render_engine}` Metal GPU（samples={render_samples} · AgX Punchy + 5.3 Fog Glow）
- 虚拟偶像角色：`{opts.avatar_id}`
- 舞蹈动作资产 ID：`{resolved_motion_id}` | 发裙物理烘焙：`{opts.dance_enable_physics}` | 时长上限：`{opts.dance_max_duration_sec:.0f}s`
- 3D 歌舞舞台：`{opts.dance_stage_template}` | 运镜模式：`{opts.dance_camera_mode}`

{evolution_section}

## 必选执行闭环（严格按序调用 MCP 工具，勿手写粗糙网格）
1. 调用 `dh_get_workspace_state()` 读取配置与已审批蓝图。
2. 加载高模角色：调用 `dh_load_avatar(avatar_id='{opts.avatar_id}')`（若是新上传自定义模型则用 `dh_import_avatar_asset`）。
3. 调用 `dh_apply_dance_motion_and_physics(motion_id='{resolved_motion_id}', max_duration_sec={opts.dance_max_duration_sec}, enable_physics={opts.dance_enable_physics})` 执行全身 22 骨 Rest-Pose 差分重定向、防穿地贴合、发裙惯性物理烘焙与舞台表情层！
4. 调用 `dh_setup_dance_stage(stage_template='{opts.dance_stage_template}', camera_mode='{opts.dance_camera_mode}', render_engine='{opts.dh_render_engine}')` 一键搭建真 3D 镜面/灯光舞台并按 BGM 节拍绑定多机位切换！
5. **必须调用 `dh_render_lipsync_contact_sheet()`** 审查 6 宫格全舞程关键帧拼图（确认角色居中、肢体舒展无扭曲穿模、脚底贴地无悬空、舞台光影饱满）。
6. 最后调用 `dh_render_and_compose(burn_subtitles=False)` 完成 Metal GPU 帧序列渲染与 FFmpeg 原声 BGM (-14 LUFS) 封装及 QC 质检！完成后用简洁中文汇报 MV 成片交付摘要。
"""
