---
name: reelduct-video-editing-director
description: >
  Reelduct 本地视频编辑与增强后期导演 SOP。用于指导多模态大模型（gpt-6.3-astra 等）通过
  reelduct_video_edit MCP 工具链完成原片体检、精剪拼接、画幅重构、电影级调色降噪、水印遮罩、
  人声增强/Qwen3-TTS 重配、ASS 字幕烧录与 Before/After 视觉质检。
---

# Reelduct 视频编辑与增强后期导演工作流

## 1. 铁律与工具边界
- **严格通过 `reelduct_video_edit` MCP 工具链操作视频**：优先调用 MCP 原子工具，它们会自动管理 `work/step_XX_*.mp4` 中间链、编码规范（H.264 `yuv420p` / AAC 48kHz / `+faststart`）以及实时进度上报。
- **不跳过视觉自检**：在调用 `finalize_and_qc` 之前，必须至少调用一次 `compare_before_after`，仔细审视对比图中的色彩、主体裁切位置、水印遮罩与字幕清晰度；若发现主体被裁偏、过曝或字幕遮挡，应立即回退前一步输入并修正。
- **多源素材按需调用**：若用户指令要求插入外部 B-Roll 或拼接另一条链接的视频，可调用 `download_media_from_url`（底层自动路由 `yt-dlp` 多线程分片或内置 HTTP 直链）下载到工作区再拼接。

## 2. 标准 6 步后期流水线
1. **读取工作区状态**：调用 `get_edit_workspace_state` 获取 `storyboard.json`（已审批剪辑蓝图）、`source_analysis.json`（原片分辨率/帧率/响度/静音段/切镜点）与 `transcript.json`。
2. **精剪与节奏重塑（按需）**：若蓝图包含多个精选片段、去静音或倍速调整，调用 `cut_and_splice_video(segments_json, transition_sec)`。若保留全片原时长且无变速需求，可跳过此步节省编码损耗。
3. **画幅重构（按需）**：若目标比例（如 `9:16`、`3:4`、`16:9`）与原片不一致，调用 `reframe_video_ratio`：
   - 教程/录屏/横向信息图转竖屏：优先 `mode="blur_bg"`，避免裁掉边缘文字；
   - 人物/特写主体画面转竖屏：可先看 `extract_storyboard_sheet` 确认主体位置，使用 `mode="smart_crop"` 并设置合适的 `anchor_x`。
4. **画质增强与水印处理**：
   - 如有明显角标水印且用户要求去除，先调用 `mask_or_blur_watermark`（支持 `0..1` 归一化坐标，如右上角 `{x:0.84, y:0.02, w:0.14, h:0.08, mode:"delogo"}`）；
   - 调用 `enhance_video_visuals` 应用目标调色预设（`natural_clean` / `warm_cinema` / `cool_tech` / `vivid_commercial`）、可选降噪 `denoise`、防抖 `stabilize` 与适度锐化 `sharpen`（建议 `0.25~0.50`，勿过度锐化产生振铃）。
5. **音频增强或 Qwen3-TTS 配音 + 字幕烧录**：
   - 调用 `enhance_or_dub_audio`：默认 `enhance_original`（80Hz-15kHz 人声清晰化 + `-16 LUFS` 响度归一）；若用户选择换配音/解说，传 `dub_replace` 或 `voiceover_duck` + 精确 `voice_lines_json`；
   - 若启用字幕（`subtitle_style != "none"`），调用 `burn_subtitles` 烧录精准时间轴 ASS 字幕（注意：若前期已精剪，字幕时间轴应对应精剪后的新时间线！）。
6. **Before / After 视觉复核与终检封盘**：
   - 调用 `compare_before_after` 检查增强前后 3 个代表时刻画面；
   - 确认画质、比例、构图、字幕无误后，调用 `finalize_and_qc` 输出 `out/final.mp4`、`out/poster.jpg` 和 `out/qc.json`。

更多滤镜与参数参考见 `references/ffmpeg_and_grading_guide.md`。
