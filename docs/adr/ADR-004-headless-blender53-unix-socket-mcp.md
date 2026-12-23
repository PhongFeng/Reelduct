# ADR-004：Blender 5.3 无头常驻进程 + Unix Socket RPC + 标准 stdio MCP 解耦

- **状态**：Accepted
- **日期**：2026-12-23
- **涉及组件**：`src/reelduct/agent/engines/blender_orchestration/blender_worker.py`、`reelduct_bpy_kit.py`、`mcp_server.py`、`cli_adapters.py`、`src/reelduct/agent/engines/digital_human/mcp_server.py`

## 1. 背景与问题陈述

范式 3（3D 动画编排）与范式 5（Google GNM 数字人）都要求 AI 导演（Codex CLI / Antigravity CLI / Qoder CLI）在单次任务中执行数十步精细的 Blender 3D 操作（建模、装扮、布光、烘焙、多角度视觉自检、渲染）。

若采用传统的“每次调用重启一次 `blender -b -P script.py`”或“依赖社区 GUI 插件开启 TCP Socket”，会面临四大工程难题：
1. 每次重开 Blender + 重载大 `.blend` 与 Metal 着色器耗时数秒至数十秒，且状态易碎；
2. 社区 GUI Blender MCP 插件依赖打开桌面窗口，无法在无头后台 LaunchAgent 中稳定运行；
3. Blender 5.3 嵌入式 Python（3.13）与 Reelduct 虚拟环境（Python 3.12 + `mcp` SDK + `httpx` + `mlx-whisper`）隔离，不能直接混装依赖；
4. 多模态导演需要通过标准 MCP `ImageContent` 实时“看见”预览图与 6 宫格审片图。

## 2. 备选方案对比

| 方案 | 优点 | 缺点 | 结论 |
| :--- | :--- | :--- | :--- |
| **A. 每次命令冷启动 `blender -b --python`** | 无常驻进程管理 | 重复加载开销极大；容易出现中间状态漂移与锁文件冲突 | 淘汰 |
| **B. 依赖第三方桌面版 Blender GUI + 社区 MCP Add-on** | 现成可用 | 依赖 macOS 桌面会话与 GUI 聚焦，不适合无人值守后台服务，且缺少 Reelduct 专用视觉自检与语音对齐工具 | 淘汰 |
| **C. 双进程解耦：无头 Metal `blender_worker.py`（Unix Socket RPC）+ 标准 `stdio` MCP Server（本决策）** | 彻底无头后台运行；状态常驻毫秒级响应；Python 3.12（MCP/TTS/Whisper）与 Blender Python 3.13（`bpy`/`numpy`）干净隔离；一套底座同时支撑范式 3 与范式 5 | 需妥善管理子进程生命周期与孤儿进程清理 | **采纳** |

## 3. 决策详情

1. **无头 Metal 常驻 Worker (`blender_worker.py`)**：由引擎在任务开始时启动 `Blender -b --gpu-backend metal -noaudio --factory-startup --python blender_worker.py -- --socket /tmp/rd_*.sock`，在 Blender 内部预导入 `reelduct_bpy_kit as rk` 与 `gnm_blender_kit as dhk`，通过行分隔 JSON Unix Domain Socket 响应 RPC。
2. **轻量标准 `stdio` MCP Server**：`reelduct blender-mcp` 与 `reelduct digital-human-mcp` 运行在 `~/Reelduct/venv` 中，向任意兼容 MCP 的 Agent CLI 暴露标准化工具，并将预览图压缩为紧凑 JPEG（`max_dim=960, quality=86`）以原生 `ImageContent` 返回；同时 `cli_adapters.py` 将 stdout 管道读取上限调至 `32 MiB` 防大响应截断。
3. **严格进程组清理与快照恢复**：Worker 以 `start_new_session=True` 启动，`finally` 块先优雅 `shutdown` RPC，超时后按进程组 `SIGTERM → SIGKILL` 并删除 `.sock` 文件，彻底杜绝僵尸 Blender 进程；每步支持保存 `snapshots/*.blend` 与 `scene.blend` 实现断点迭代。

## 4. 影响与验证

- **正向收益**：一套无头 3D 运行时底座同时支撑范式 3（3D 动画）与范式 5（GNM 数字人），并验证在 Blender 5.3.1 Apple Metal GPU 上 Cycles / EEVEE 均稳定高效。
- **验证证据**：[`tests/test_blender_orchestration.py`](../../tests/test_blender_orchestration.py) 与 [`tests/test_digital_human.py`](../../tests/test_digital_human.py) 均通过真实 `stdio` MCP 握手与真实 Blender 5.3.1 无头冒烟测试。
