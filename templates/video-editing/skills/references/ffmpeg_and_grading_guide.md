# FFmpeg 调色、画幅与字幕参数速查

## 调色预设 (`color_preset`)
- `natural_clean`: 轻度提亮 + 对比度 1.05 + 饱和度 1.08，适合科普/教程/科技口播。
- `warm_cinema`: 暖橙高光 + 冷青阴影 + 电影对比度 1.09，适合人物故事、Vlog、宣传片。
- `cool_tech`: 冷蓝科技调 + 干净微提亮，适合产品 Demo、架构演示、硬件评测。
- `vivid_commercial`: 高对比 1.12 + 饱和度 1.24，适合电商带货、美食、短剧/高能预告。
- `none`: 不做预设调色（仅执行锐化/降噪/防抖）。

## 精剪时间轴原则 (`cut_and_splice_video`)
- 保留片段 `segments_json` 格式：`[{"start_sec": 0.0, "end_sec": 4.5, "speed": 1.0}, {"start_sec": 6.2, "end_sec": 12.0, "speed": 1.1}]`
- 若需转场，仅当每个片段时长均 `> transition_sec * 2.5` 时传 `transition_sec`（建议 `0.25~0.4` 秒），否则设 `0.0` 硬切。
- 精剪后视频总时长会变化，后续 `burn_subtitles` 与 `enhance_or_dub_audio` 必须按精剪后的新时间戳对齐。

## 字幕风格 (`burn_subtitles`)
- `clean_zh`: 底部安全区白字 + 柔和深色半透明底条，专业克制；
- `viral_bold`: 亮黄加粗高反差粗描边，适合抖音/小红书/Shorts 竖屏引流；
- `bilingual`: 中英双语双行排版（传入 `text` 和 `translation` 字段）。
- 每条字幕控制在 14~22 个中文字以内，避免长句覆盖画面主体。
