# ADR-009: 虚拟偶像 3D 歌舞舞台与本地视频转 3D 动捕管线（方案 A + C）

- **状态**: Accepted
- **日期**: 2026-12-24
- **关联模块**: `src/reelduct/agent/assets/video_to_bvh.py`, `src/reelduct/agent/engines/digital_human/dance_retargeter.py`, `src/reelduct/agent/engines/digital_human/dance_stage_builder.py`, `src/reelduct/server/routes/assets.py`, `web/src/components/AssetLibraryView.tsx`, `web/src/components/StudioWorkspace.tsx`

---

## 1. 背景与目标

在统一可视化资产库（ADR-008）上线后，创作者希望能够使用高精虚拟偶像高模（BOOTH `.vrm`、模之屋 `.pmx`、Daz3D/Fab `.fbx`/`.glb`）制作高质量 3D 跳舞 MV，并能直接从任意参考舞蹈视频自动提取 3D 动作复用到自己的角色上。

---

## 2. 关键架构决策

### 2.1 资产库扩展 `motion` 动作分类与 `.pmx` 高模支持
- `AssetCategory` 新增 `"motion"`，支持上传 `.bvh` / `.fbx` / `.vmd` 动捕文件，且自动渲染 **3 联舞姿封面图（`render_motion_thumb`）** 供 Web 端直观挑选。
- Mac mini Blender 5.3 安装官方 `MMD Tools v4.x` 扩展（与现有 `VRM Add-on v4.10.7` 共存），`avatar` 上传与导入放开 `.pmx` 超高模格式；并内置无头 `.vrm` 协议字段兼容补丁（对缺失 `otherLicenseUrl` 的 `"Other"` 授权 BOOTH 模型自动在临时副本补全字段后完整导入，保留 MToon 材质与 Spring Bone）。

### 2.2 可插拔 Apple Silicon 视频转 3D 动捕（规避 Python 3.12 / NumPy 2.x 依赖陷阱）
- 调研发现原生 `GVHMR` 强依赖 `chumpy`（与 NumPy 2.x 不兼容）和 CUDA 版 `pytorch3d`。
- 因此采用 **可插拔 Video-to-3D MoCap 架构**：
  - **默认引擎 (`mediapipe_3d`)**：基于官方 macOS ARM64 原生 Wheel 的 `mediapipe 1.5` Pose Landmarker Heavy（33 个米级 3D World Landmarks）+ 自研纯 NumPy/SciPy **解析式 22 骨正交基底 IK + 零相位 Savitzky-Golay/Butterworth 滤波 + 双脚触地锁步防滑算法**，输出标准 22 骨 `.bvh` 并自动剥离原视频 `bgm.mp3` 与 BPM 节拍表；
  - 预留独立隔离虚拟环境插件位（`gvhmr_mps`）以便后续按需扩展，确保主环境零污染。

### 2.3 通用解剖坐标系重定向（Universal Anatomical-Frame Retargeting）+ 无头发裙物理烘焙
- `rig_adapters.py` 扩展补全下肢 8 骨（大腿/小腿/脚掌/脚趾）及 VRM / Mixamo / Bandai Namco (`*_L`/`*_R`) / MMD 日文骨名 / Daz 映射。
- `dance_retargeter.py` 采用 **通用解剖正交基底（Anatomical-Frame）重定向**：
  - 对标准直立 T-Pose/A-Pose 源骨架（Mixamo/MediaPipe）在 Edit-Rest 构基，对 Maya/MotionBuilder 折叠 X 轴静息姿动捕（如 Bandai Namco Research BVH）自动切换至 Pose-Space 直立帧构基（利用肘/膝铰链法线消除扭转歧义），同时完全免疫 T-Pose 与 A-Pose 静息姿差异、零万向锁翻转；
  - 自动跳过光学动捕片头静态倒数打板（Leading-Idle Trim），并按实际舞段平均朝向自动对齐舞台正面机位（`-Y`）；
  - 按 Pose-Space 骨盆/脚底高度比缩放根位移并逐帧执行脚底防穿地校准（`min_foot_floor_delta_m = 0.0`）。
- 针对无头后台渲染无法运行视口实时弹簧物理的问题，自动发现 VRM Spring Bone 与命名次级骨骼（`hair`/`skirt`/`ribbon`/`bust` 等），运行带阻尼二阶角摆仿真并烘焙为 Blender 5.3 Slotted Action 关键帧（PMX 则调用 `mmd_tools` Bullet 刚体缓存烘焙）。

### 2.4 真 3D 节拍歌舞舞台与音乐级封装
- `dance_stage_builder.py` 内置 3 套真 3D 舞台（`cyber_neon_stage` 霓虹镜面、`golden_cabaret_stage` 暖金演艺、`kpop_white_cyc` 韩流纯白无影棚），使用 EEVEE Metal Raytracing + AgX Punchy + 5.3 Compositor `Fog Glow` 辉光，结合 SciPy BPM 节拍驱动多机位切镜与双色轮廓光脉冲。
- `compose_blender_video` 新增 `bgm_path` 音乐轨封装分支，自动对齐时长、尾部平滑淡出并执行 `-14 LUFS` 音乐级响度归一。

---

## 3. 验收门禁
- `tests/test_dance_pipeline.py` 覆盖云端 `motion` / BGM 路由鉴权、`video_to_bvh.py` 数学求解与防滑步、以及 Mac mini Blender 5.3.1 真机重定向 → 发裙物理烘焙 → 3 联封面图 → `cyber_neon_stage` 渲染 → FFmpeg BGM 封装 QC 闭环。
