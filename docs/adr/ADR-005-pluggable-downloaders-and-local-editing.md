# ADR-005：可插拔下载器插件注册表（Ghost-Downloader-3 优先）与本地流式增强闭环

- **状态**：Accepted
- **日期**：2026-12-23
- **涉及组件**：`src/reelduct/agent/engines/video_editing/downloaders.py`、`editor_ops.py`、`mcp_server.py`、`src/reelduct/server/storage.py`、`deploy/server/reelduct.nginx`

## 1. 背景与问题陈述

范式 4（视频编辑/增强）要求用户既可以粘贴网络视频链接由 Mac mini 自动下载，也可以直接上传本地视频文件，然后由 `gpt-6.3-astra` 结合本地工具完成精剪、画幅重构、调色、字幕与配音增强。

关键工程挑战：
1. 下载工具生态变化快，用户明确指定默认采用开源多线程下载器 **Ghost-Downloader-3**，同时需要支持**可插拔**地回退或扩展 `yt-dlp`、HTTP 直链及自定义下载 CLI；
2. 接受用户 URL 必须防范 SSRF 攻击，且部分高清站点需要可选 Cookie 请求头而不能泄露明文；
3. 本地大视频上传（最高 500 MB）必须避免在轻量云 VPS 内存中整体缓冲导致 OOM。

## 2. 备选方案对比

| 方案 | 优点 | 缺点 | 结论 |
| :--- | :--- | :--- | :--- |
| **A. 硬编码单一 `yt-dlp` 或 `curl` 调用** | 实现简单 | 无法接入 Ghost-Downloader-3 多线程分片与扩展能力，且扩展性差 | 淘汰 |
| **B. 依赖外部云端 V2V 商业 API 做全量重绘** | 特效上限高 | 易改变原片主体、费用昂贵、不符合“优先本地核心增强闭环”诉求 | 淘汰（留作后续可选插件） |
| **C. `DownloaderRegistry` 可插拔架构（Ghost-Downloader-3 常驻优先）+ 500MB 流式上传 + 本地 12 工具 FFmpeg/Whisper/TTS MCP（本决策）** | 既支持默认高速下载与自动回退，又支持声明式 JSON 热插拔；100% 本地后期可控零抽卡 | 需在 Mac mini 维护 `com.reelduct.ghd` 静默守护并在云端 Nginx 精确开放单路由上传体积 | **采纳** |

## 3. 决策详情

1. **可插拔下载适配器（`MediaDownloaderAdapter` + `DownloaderRegistry`）**：
   - 内置优先级链：`GhostDownloaderAdapter`（调用常驻静默服务 `com.reelduct.ghd --silence` 与 `ghd` CLI）→ `YtDlpAdapter` → `DirectHttpAdapter`；
   - 支持用户在 `~/Reelduct/downloaders.json` 中声明式注册任意第三方下载插件；
   - 节点心跳上报 `downloader_plugins` 可用性，前端可自动优选或手动指定；同时向 MCP 暴露 `download_media_from_url` 供后期导演按需拉取辅助素材。
2. **纵深安全边界**：`validate_download_url()` 强制协议白名单（`http`/`https`）并校验解析后的 IP 不属于环回/私网/链路本地段；可选 Cookie 仅写云端 `provider_settings` 密文落库并脱敏显示。
3. **零内存峰值流式上传通道**：Nginx 仅针对 `location ^~ /api/studio/uploads/` 配置 `client_max_body_size 500m; proxy_request_buffering off;`（严格不影响同机其他站点），FastAPI 按 `1 MB` 分块写盘，Mac mini 通过 `GET /api/node/uploads/{upload_id}` 鉴权拉取。
4. **视觉闭环自检**：Stage 1 将原片关键帧拼图直接以 `-i overview_sheet.jpg` 传入 `gpt-6.3-astra`；Stage 2 通过 `compare_before_after` 回传 4 时间点原片/成片并排对比图完成多模态验收。

## 4. 影响与验证

- **验证证据**：[`tests/test_video_editing.py`](../../tests/test_video_editing.py) 全部通过；生产真机同时验证了 Ghost-Downloader-3 URL 下载全链路（《慢慢开花》 `960×540 → 1080×1920` 暖调竖屏配音成片 `art_1ac19426eebc`）与 500MB 流式上传/节点逐字节拉取通路。
