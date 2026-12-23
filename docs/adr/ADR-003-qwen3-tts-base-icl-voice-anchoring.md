# ADR-003：本地 Qwen3-TTS Base-bf16 + 参考音频 ICL 声纹锚定

- **状态**：Accepted
- **日期**：2026-12-22
- **涉及组件**：`src/reelduct/agent/tts_service.py`、`src/reelduct/cli.py`、`templates/programmatic-remotion/scripts/tts.mjs`

## 1. 背景与问题陈述

在多幕分镜视频的实机生产中，直接按分镜多次调用 `Qwen3-TTS-12Hz-1.7B-CustomVoice-8bit` 出现了明显的**跨分镜音色漂移问题**：同一视频的第 1 幕与第 3 幕听感仿佛“换了不同的人在读”，且伴随语速和音高波动。

根因分析：`CustomVoice` 模型缺乏外部声学参考条件，受文本情绪指令（`instruct`）与高温度自回归采样叠加影响，每次推理对隐空间说话人表征的采样存在明显方差。

## 2. 备选方案对比

| 方案 | 优点 | 缺点 | 结论 |
| :--- | :--- | :--- | :--- |
| **A. 继续用 `CustomVoice-8bit` 仅压低温度/固定种子** | 改动最小 | 实测长短句差异大时仍有可见音色漂移，治标不治本 | 淘汰（仅作无锚点兜底） |
| **B. 换用云端商业 TTS API** | 音色稳定 | 产生按字计费边际成本、依赖公网延迟，违背本地算力零成本目标 | 淘汰 |
| **C. 切换为本地 MLX `Qwen3-TTS-12Hz-1.7B-Base-bf16` + 固定参考音频 ICL 声纹锚定（本决策）** | 100% 本地 Apple Silicon 运行零费用；同角色跨分镜声纹高度锁死；支持多语种与内容哈希缓存 | 需一次性为 9 个内置音色生成规范参考锚点音频 | **采纳** |

## 3. 决策详情

1. **一次性离线锚点引导（`reelduct tts-anchors`）**：为全部内置音色（`Vivian`、`Serena`、`Uncle_Fu`、`Dylan`、`Eric`、`Ryan`、`Aiden`、`Ono_Anna`、`Sohee`）用中性演播室文本生成 6.5–9.0 秒参考 WAV，经 FFmpeg 规范化为 `24kHz mono -16 LUFS` 并持久化至 `~/Reelduct/cache/tts/anchors/{speaker}.{wav,json}`（含 SHA-256 指纹）。
2. **ICL 声纹锁定推理**：`com.reelduct.tts` 默认加载 `mlx-community/Qwen3-TTS-12Hz-1.7B-Base-bf16`，每次 `/v1/synthesize` 请求自动加载对应说话人的固定参考音频与参考文本执行 ICL 条件合成，并采用保守采样参数（`seed=42, temperature=0.6, top_p=0.85, top_k=30, repetition_penalty=1.5`）。
3. **波形后处理与缓存键绑定**：推理后自动修剪多余首尾静音（保留 40ms 前导 + 80ms 自然尾音）、施加 8ms 余弦防爆音淡入淡出与峰值保护；磁盘缓存键包含 `anchor.sha256`，确保锚点升级时自动失效旧缓存。

## 4. 影响与验证

- **正向收益**：范式 1（代码视频）、范式 2（可选 TTS 叠加）、范式 3（Blender 3D）、范式 4（视频重配音）与范式 5（数字人）全部复用同一高一致性本地声纹引擎。
- **验证证据**：[`tests/test_tts_anchoring_and_theme.py`](../../tests/test_tts_anchoring_and_theme.py) 全部通过；线上 `/health` 持续回报 `Base-bf16 · ICL 声纹锚定 (9 音色)`。
