# 范式 5：数字人/驱动生成技术文档 (`digital_human` v2.0)

## 1. 范式定位与适用场景

- **范式标识**：`digital_human`（垂直专项 · 大模型角色：**数字人制片美术 + 虚拟影棚灯光 + 表演导演**）
- **像素/画面来源**：**双轨高精角色**（`MPFB2 v2.0.18 + MakeHuman CC0 写实 3D 精模` + `VRoid .vrm / 自定义 .glb/.fbx 虚拟主播` + 向下兼容 `Google GNM Body v4`）+ **2.5D 虚拟制片摄影棚**（4K AI 实景虚化弧形背景墙 + Poly Haven Studio HDRI + 52mm `f/2.4` 光学景深 + `Cycles Metal GPU / EEVEE Metal`）+ `本地 Qwen3-TTS Base-bf16` + `MLX-Whisper & pypinyin 中文音素强对齐`
- **核心优势**：写实人类与虚拟主播双轨广播级画质（真实 SSS 亚洲肤质、多层次发片、零穿模合体西装、57 组 VRM 动漫表情）、4K 实景光学虚化摄影棚与物理眼神光、人物资产跨影棚永久复用、15 种普通话口型与 20+ 关键词手势（提前 `0.35s` 起势）跨骨架统一驱动，详见 [ADR-007](../adr/ADR-007-mpfb2-vrm-25d-virtual-studio.md)。
- **能力边界**：适合知识口播、科技节目主持、虚拟主播发布、产品讲解与多语种译制；超写实单根发丝动力学与大幅布料实时物理仿真不在轻量化本地渲染预算内。

---

## 2. 「资产与表演分离」核心架构与双路径时序图

本范式最核心的架构决策是将**一次性角色建库/装扮**与**单次视频语音驱动表演**彻底解耦（详见 [ADR-006](../adr/ADR-006-gnm-v4-openxr-pca-reusable-avatars.md)）。

```mermaid
flowchart TB
    subgraph S1["Stage 1：数字人表演协议蓝图策划"]
        In["导演选择：已有可复用角色 OR 新建定制角色 + 场景模板/景别/口播要求"] --> Dir1["Codex CLI 策划表演蓝图"]
        Dir1 --> SB["storyboard.json\n(character / scene + LED 大屏文案 / performance[]: text, expression, gaze, actions[].anchor, camera)"]
        SB --> Approve["Web 制片台逐段审阅与修改 -> POST /approve"]
    end

    subgraph S2["Stage 2：资产复用/创建 + 中文音素强对齐 + 6 宫格口型自检 + Metal 渲染"]
        Approve --> Check{"~/Reelduct/avatars/{avatar_id}/\ncharacter.blend 已存在?"}
        Check -- "否 · 首次创建" --> GNM["dh_gnm_create_base_avatar\n纯 NumPy 读取 GNM v4 3 文件\nOpenXR(68)->PCA(383) 求解 -> 37k 网格 + 64 骨骼 + 24 形态键"]
        GNM --> Groom["Codex CLI 装扮角色\n分层发型 / 眉毛 / 零穿模骨骼绑定服饰 -> dh_save_reusable_avatar 永久入库"]
        Check -- "是 · 跨场景复用" --> Load["dh_load_avatar\n直接加载永久 character.blend (零重建)"]

        Groom --> Studio["搭建演播场景 (tech_studio / warm_office / minimal_stage / custom)\n+ dh_update_studio_screen 渲染 1280×720 中文大屏 display_01"]
        Load --> Studio

        Studio --> Audio["dh_synthesize_and_align_performance\nQwen3-TTS Base-bf16 -> mlx-whisper word_timestamps -> pypinyin 简繁对齐 + RMS 静音门控"]
        Audio --> Timeline["生成 timeline.json\n(15 中文口型曲线 + 防冲突表情 + 眨眼 + 关键词手势 -0.35s 预备 + 5 运镜 + 6 诊断帧)"]
        Timeline --> Bake["dh_bake_performance_timeline\n64 骨骼世界增量求解 + Shape Keys 烘焙"]
        Bake --> QA["dh_check_framing_and_occlusion +\ndh_render_lipsync_contact_sheet (6 宫格 ImageContent 视觉验收)"]
        QA --> Render["dh_render_and_compose\nEEVEE/Cycles Metal 渲染 -> FFmpeg + ASS 字幕 + QC"]
    end
```

### 跨场景永久复用时序对比

```mermaid
sequenceDiagram
    actor Director as 导演
    participant Engine as DigitalHumanEngine
    participant Store as AvatarStore (~/Reelduct/avatars)
    participant Blender as Blender 5.3 Worker (dhk)

    Note over Director,Blender: 任务 1：首次创建 presenter_001 + tech_studio
    Director->>Engine: 审批蓝图 (avatar_id=presenter_001, scene=tech_studio)
    Engine->>Store: has_avatar("presenter_001") -> False
    Engine->>Blender: dh_gnm_create_base_avatar -> 装扮发型/服饰 -> dh_save_avatar
    Blender-->>Store: 写入 character.blend (19MB) + identity.npz + character.json + preview.jpg
    Note over Store: 节点心跳立即向 Web UI 广播 avatars=[presenter_001:林语]

    Note over Director,Blender: 任务 2：复用 presenter_001 切换至 warm_office
    Director->>Engine: 审批新蓝图 (avatar_id=presenter_001, scene=warm_office)
    Engine->>Store: has_avatar("presenter_001") -> True
    Engine->>Blender: dh_load_avatar("presenter_001") (跳过 GNM 构建与装扮)
    Engine->>Blender: 搭建温暖书房 + 对齐新台词 + 烘焙 count_three 手势 + 渲染成片
```

---

## 3. 核心算法与模块架构

### 3.1 Google GNM v4 纯 NumPy 跨拓扑口型求解 (`gnm_loader.py`)

经过实机拓扑验证，`gnm_body.npz` 的头部皮肤顶点索引与 `gnm_openxr_head.npz` 并非同一排列（朴素按索引匹配上唇 `IoU = 0.000`），而 `gnm_head.npz` 与 `gnm_openxr_head.npz` 在唇、齿、舌、虹膜上具备**精确 `IoU = 1.000000`**，且与 `gnm_body.npz` 共享**完全一致顺序的 383 维 `expression_names`**。因此采用三文件桥梁求解：

1. 利用 `gnm_head.npz` 的 383 维 PCA 表达基底 $T$ 与 `gnm_openxr_head.npz` 的 68 维语义表达基底 $S$，求解正则最小二乘：
   $$(T^\top T + 10^{-4} I)\,W = T^\top S$$
   得到精确转换矩阵 $W \in \mathbb{R}^{383 \times 68}$（缓存至 `~/Reelduct/cache/gnm/v4_0/openxr_to_pca_v4.npy`）。
2. 将 15 种中文口型（`viseme_sil`, `viseme_PP`, `viseme_FF`, `viseme_TH`, `viseme_DD`, `viseme_kk`, `viseme_CH`, `viseme_SS`, `viseme_nn`, `viseme_RR`, `viseme_aa`, `viseme_E`, `viseme_ih`, `viseme_oh`, `viseme_ou`）、8 种防口型冲突表情与左右眨眼配方映射到 68 维 OpenXR 向量，经 $W$ 投影至 `gnm_body.npz` 的 383 维 `expression_basis`，再经右手系 `+90° X` 旋转 `(x, y, z) -> (x, -z, y)` 转为 Blender Z-up 形态键（实测 `viseme_aa` 使下唇自然下移超 `1~2 cm`，`viseme_PP` 清晰闭合双唇）。

### 3.2 模块类图

```mermaid
classDiagram
    class DigitalHumanEngine {
        +str paradigm_code = "digital_human"
        +execute(dispatch, emit, cancel_event) EngineResult
        -_start_blender_worker(workspace, socket_path, load_blend)
    }

    class AvatarBuilders {
        <<module>>
        +build_mpfb_realistic_avatar(...) dict
        +import_vrm_or_glb_avatar(...) dict
        +create_modern_studio_monitor(...) dict
    }

    class RigAdapters {
        <<module>>
        +detect_rig_profile(arm_obj, body_obj) dict
        +compute_calibrated_presenter_base_pose(...) dict
        +bake_universal_digital_human_timeline(...) dict
        +check_universal_framing(...) dict
    }

    class StudioBuilder {
        <<module>>
        +build_virtual_production_studio(...) dict
        +configure_digital_human_render(...) dict
    }

    class GnmLoader {
        <<module>>
        +gnm_weights_status(gnm_cache_dir) dict
        +ensure_gnm_v4_weights(gnm_cache_dir) dict
        +sample_gnm_body_identity(body_data, gender, seed) ndarray
        +evaluate_gnm_body_rest_pose(body_data, identity) tuple
        +compute_openxr_to_pca_matrix(head_data, openxr_data) tuple
        +compute_mandarin_viseme_and_expression_deltas(...) dict
    }

    class AvatarStore {
        +Path avatars_dir
        +Path scenes_dir
        +has_avatar(avatar_id) bool
        +get_avatar(avatar_id) dict
        +list_avatars() list~DigitalHumanAvatarInfo~
        +save_avatar_metadata(...) dict
    }

    class MandarinAligner {
        <<module>>
        +tuple SUPPORTED_GESTURES
        +tuple SUPPORTED_CAMERAS
        +syllable_to_viseme_pair(pinyin) tuple
        +align_mandarin_speech(wav_path, ground_truth_text, fps) dict
        +compile_unified_timeline(performance, audio_tracks, alignments, fps) dict
    }

    class GnmBlenderKit {
        <<blender-module>>
        +build_gnm_avatar_in_blender(...) dict
        +save_avatar_blend(avatar_collection_name, dest_blend_path) dict
        +load_avatar_blend(blend_path, location, rotation_z_deg) dict
        +create_studio_led_screen(image_path, ...) dict
        +bake_digital_human_timeline(armature_name, body_mesh_name, timeline_json_path) dict
        +check_framing_and_occlusion(armature_name, frame) dict
    }

    DigitalHumanEngine --> AvatarStore
    DigitalHumanEngine --> GnmLoader
    DigitalHumanEngine ..> MandarinAligner : 通过 digital-human-mcp 调用
    DigitalHumanEngine ..> GnmBlenderKit : 通过 Blender Worker RPC 调用
    GnmBlenderKit --> GnmLoader
```

---

## 4. Digital Human MCP 工具目录 (`reelduct digital-human-mcp` · 13 工具)

| 工具名 | 所属环节 | 核心能力 |
| :--- | :--- | :--- |
| `dh_get_workspace_state` | 初始化 | 读取 `storyboard.json`、`project.config.json` 与已有音频/时间轴状态 |
| `dh_list_avatars` | 资产查询 | 列出 `~/Reelduct/avatars/` 中已沉淀的可复用角色清单 |
| `dh_gnm_create_base_avatar` | 角色构建 | 在 Blender 中基于 Google GNM v4 生成 37,105 顶点 + 64 骨骼 + 24 形态键 + 8 套材质基础角色 |
| `dh_save_reusable_avatar` | 资产入库 | 打包角色 Collection 为自包含 `character.blend`、`character.json` 与 `preview.jpg` |
| `dh_load_avatar` | 跨场景复用 | 直接加载既有 `character.blend` 至新场景（零重建） |
| `dh_exec_python` | 美术与场景 | 执行模块化 Blender Python（预注入 `bpy`, `rk`, `dhk`）完成发型、防穿模骨骼服饰、演播室搭建与布光 |
| `dh_update_studio_screen` | 演播大屏 | 用 Pillow + PingFang SC 渲染 1280×720 高清中文图文并贴图至发光大屏 `display_01` |
| `dh_synthesize_and_align_performance` | 语音与对齐 | 批量调用本地 Qwen3-TTS + `mlx-whisper` + `pypinyin` 强对齐，生成 `audio_manifest.json` 与 `timeline.json` |
| `dh_bake_performance_timeline` | 表演烘焙 | 烘焙 15 口型、防冲突表情、眨眼、视线、20 种关键词锚点手势与 5 种摄影机运镜 |
| `dh_check_framing_and_occlusion` | 几何体检 | 投影校验头部/胸口安全构图并从相机向面部射线检测（Raycast）排查前景遮挡 |
| `dh_render_preview` | 单帧自检 | 渲染当前帧预览图并返回 MCP `ImageContent` |
| `dh_render_lipsync_contact_sheet` | 6 宫格验收 | 自动截取 `Opening / Viseme_PP / Viseme_aa / Viseme_ou / Gesture_Peak / Closing` 6 帧带标签拼图返回 `ImageContent` |
| `dh_render_and_compose` | 终检交付 | Metal GPU（默认 EEVEE 极速 / 可选 Cycles）逐帧渲染 + FFmpeg 音频/ASS 字幕封装 + QC 门禁 |

---

## 5. 防穿模服饰与中文对齐关键细节

1. **零穿模骨骼绑定服饰规范**（详见 [`templates/digital-human/skills/references/gnm_avatar_and_performance.md`](../../templates/digital-human/skills/references/gnm_avatar_and_performance.md)）：
   - 严禁使用刚体球/圆柱硬套肩部与上臂（抬手挥舞必穿模）；
   - 必须从 `GNM_Body` 躯干/上臂原网格复制壳体并继承全部 64 根骨骼的 LBS 蒙皮权重，再叠加 `SOLIDIFY` 厚度修饰器与 `use_deform_preserve_volume=True`，确保挥手、指屏、双掌打开等大幅动作零穿模。
2. **简繁鲁棒对齐与静音闭口门控**：
   - 针对 Whisper 偶发输出繁体汉字导致关键词锚点失配的问题，`mandarin_aligner.py` 通过 `pypinyin` 音节序列将识别时间戳对齐回简体中文原稿，确保关键词手势（如 `"三大"` → `count_three`）与 ASS 字幕 100% 简体准确无错字；
   - 依据 WAV 逐帧 RMS 能量严格门控静音停顿段为 `viseme_sil`（嘴唇自然闭合），消除静音空张嘴问题。

---

## 6. 验收标准（DoD）

- **离线与真机冒烟用例**：[`tests/test_digital_human.py`](../../tests/test_digital_human.py)（7 项测试覆盖范式/选项协议、纯 NumPy 合成与真实 GNM v4 权重校验、`pypinyin` 口型/静音门控/手势 `-0.35s` 预备与 6 诊断帧、`AvatarStore` 与云端 API 持久化、真实 `stdio` 13 工具 MCP 握手、Stage 1 Mock Codex、以及 Mac mini 真实 Blender 5.3.1 构建→烘焙→构图检测→EEVEE 渲染→清空并跨场景复用全链路冒烟）。
- **生产双真机 E2E 门禁**：
  1. **首次构建**：生成 `presenter_001` 入库并交付 `tech_studio` 成片，节点心跳实时上报该角色；
  2. **跨场景零重建复用**：新项目直接调用 `dh_load_avatar` 切换至 `warm_office`，零次重新构建 GNM 角色，验证 6 宫格口型差异、关键词手势对齐、ASS 字幕与 HTTP `206 Partial Content` 播放。
