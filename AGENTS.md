# Reelduct — 工程与协作规范

- 本仓库为 Reelduct 全新架构（AI 原生、多模态、可自进化的视频制片系统），与旧版完全隔离。
- 默认提交并推送至 `origin/main`（`PhongFeng/Reelduct`），禁止强制推送。
- 严禁提交 `.env`、`runtime.env`、设备令牌、SQLite 数据库、生成视频或虚拟环境。
- 所有离线自动化测试使用 Mock Codex CLI / Mock Qwen3-TTS，不消耗线上模型额度，也不接触生产库。
- 涉及云端服务器或 Mac mini 部署时，仅操作 Reelduct 专属路径与服务，严格保留同机共存的其他业务与 TLS 证书。
