import React, { useEffect, useState } from "react";
import { Brain, Cpu, Download, KeyRound, Plus, Trash2, X } from "lucide-react";
import {
  api,
  type ComputeNode,
  type DirectApiPreset,
  type DownloaderConfig,
  type EvolutionRule,
  type VideoApiConfig,
} from "../api";

interface Props {
  nodes: ComputeNode[];
  rules: EvolutionRule[];
  directApiPresets: DirectApiPreset[];
  videoApiConfig?: VideoApiConfig;
  downloaderConfig?: DownloaderConfig;
  onClose: () => void;
  onRulesChanged: () => void;
  onVideoApiChanged: () => void;
}

export const NodeStatusDrawer: React.FC<Props> = ({
  nodes,
  rules,
  directApiPresets,
  videoApiConfig,
  downloaderConfig,
  onClose,
  onRulesChanged,
  onVideoApiChanged,
}) => {
  const [title, setTitle] = useState("");
  const [instruction, setInstruction] = useState("");
  const [category, setCategory] = useState<"visual" | "pacing" | "engineering" | "audio">("visual");
  const [saving, setSaving] = useState(false);

  // Direct Video API credentials state (write-only key input; server returns masked string only)
  const [apiPreset, setApiPreset] = useState(videoApiConfig?.preset || "token_plan_cn");
  const [apiBaseUrl, setApiBaseUrl] = useState(
    videoApiConfig?.base_url || "https://token-plan.cn-beijing.maas.aliyuncs.com/api/v1"
  );
  const [apiKeyInput, setApiKeyInput] = useState("");
  const [modelOverride, setModelOverride] = useState(videoApiConfig?.default_model_override || "");
  const [apiSaving, setApiSaving] = useState(false);
  const [apiFeedback, setApiFeedback] = useState("");

  // Optional Downloader Cookie / User-Agent settings (write-only cookie)
  const [dlCookieInput, setDlCookieInput] = useState("");
  const [dlUserAgent, setDlUserAgent] = useState(downloaderConfig?.user_agent || "");
  const [dlSaving, setDlSaving] = useState(false);
  const [dlFeedback, setDlFeedback] = useState("");

  useEffect(() => {
    if (videoApiConfig) {
      setApiPreset(videoApiConfig.preset || "token_plan_cn");
      setApiBaseUrl(videoApiConfig.base_url || "https://token-plan.cn-beijing.maas.aliyuncs.com/api/v1");
      setModelOverride(videoApiConfig.default_model_override || "");
    }
  }, [videoApiConfig]);

  useEffect(() => {
    if (downloaderConfig) {
      setDlUserAgent(downloaderConfig.user_agent || "");
    }
  }, [downloaderConfig]);

  const handleSaveDownloaderSettings = async (e: React.FormEvent) => {
    e.preventDefault();
    setDlSaving(true);
    setDlFeedback("");
    try {
      await api.updateDownloaderSettings({
        cookie: dlCookieInput.trim() || undefined,
        user_agent: dlUserAgent.trim(),
      });
      setDlCookieInput("");
      setDlFeedback("下载器请求头配置已安全保存");
      onVideoApiChanged();
    } catch (err) {
      setDlFeedback(err instanceof Error ? err.message : "保存失败");
    } finally {
      setDlSaving(false);
    }
  };

  const handleClearDownloaderCookie = async () => {
    setDlSaving(true);
    setDlFeedback("");
    try {
      await api.updateDownloaderSettings({ clear_cookie: true, user_agent: dlUserAgent.trim() });
      setDlCookieInput("");
      setDlFeedback("已清除保存的 Cookie");
      onVideoApiChanged();
    } finally {
      setDlSaving(false);
    }
  };

  const handlePresetChange = (nextPreset: string) => {
    setApiPreset(nextPreset);
    const found = directApiPresets.find((p) => p.id === nextPreset);
    if (found && found.base_url) {
      setApiBaseUrl(found.base_url);
    }
  };

  const handleSaveVideoApi = async (e: React.FormEvent) => {
    e.preventDefault();
    setApiSaving(true);
    setApiFeedback("");
    try {
      await api.updateVideoApiSettings({
        preset: apiPreset,
        base_url: apiBaseUrl.trim(),
        api_key: apiKeyInput.trim() || undefined,
        default_model_override: modelOverride.trim(),
      });
      setApiKeyInput("");
      setApiFeedback("直连视频 API 配置已安全保存");
      onVideoApiChanged();
    } catch (err) {
      setApiFeedback(err instanceof Error ? err.message : "保存失败");
    } finally {
      setApiSaving(false);
    }
  };

  const handleClearVideoApiKey = async () => {
    setApiSaving(true);
    setApiFeedback("");
    try {
      await api.updateVideoApiSettings({
        preset: apiPreset,
        base_url: apiBaseUrl.trim(),
        clear_api_key: true,
        default_model_override: modelOverride.trim(),
      });
      setApiKeyInput("");
      setApiFeedback("已清除云端保存的直连 API Key");
      onVideoApiChanged();
    } finally {
      setApiSaving(false);
    }
  };

  const handleAddRule = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!title.trim() || !instruction.trim()) return;
    setSaving(true);
    try {
      await api.createEvolutionRule({ title, instruction, category });
      setTitle("");
      setInstruction("");
      onRulesChanged();
    } finally {
      setSaving(false);
    }
  };

  const nodeDirectKeyReady = nodes.some((n) => n.online && n.capabilities?.direct_video_api_configured);

  return (
    <div className="drawer-backdrop" onClick={onClose}>
      <aside className="drawer-panel" onClick={(e) => e.stopPropagation()}>
        <div className="pane-head">
          <div style={{ display: "flex", alignItems: "center", gap: 8, fontWeight: 700 }}>
            <Cpu size={16} color="var(--accent)" />
            算力节点、直连凭证与自进化记忆
          </div>
          <button className="btn btn-ghost" onClick={onClose}>
            <X size={16} />
          </button>
        </div>

        <div className="pane-body" style={{ display: "flex", flexDirection: "column", gap: 18 }}>
          <section>
            <h3 style={{ margin: "0 0 10px", fontSize: 13.5 }}>已接入算力节点</h3>
            {nodes.length === 0 ? (
              <div className="empty-state" style={{ padding: 18 }}>
                暂无算力节点上线，请在 Mac mini 启动 Reelduct Agent。
              </div>
            ) : (
              nodes.map((node) => {
                const c = node.capabilities || {};
                const qoderBackend = (c.cli_backends || []).find((b) => b.id === "qoder");
                return (
                  <div
                    key={node.node_id}
                    style={{
                      padding: 14,
                      borderRadius: 12,
                      border: "1px solid var(--border)",
                      background: "var(--surface-2)",
                      marginBottom: 10,
                    }}
                  >
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                      <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                        <span className={`dot ${node.online ? "dot-green" : "dot-red"}`} />
                        <strong>{node.name}</strong>
                      </div>
                      <span className={`badge ${node.online ? "badge-active" : "badge-red"}`}>
                        {node.online ? (node.busy_run_id ? "渲染执行中" : "空闲待命") : "离线"}
                      </span>
                    </div>
                    <div style={{ marginTop: 10, display: "grid", gap: 6, fontSize: 12, color: "var(--muted)" }}>
                      <div>硬件：{c.chip || "Unknown"} · {c.memory_gb ? `${c.memory_gb} GB` : "-"} · {c.hostname}</div>
                      <div>
                        激活范式：{(c.paradigms || []).join(" / ") || "programmatic_code"}
                      </div>
                      <div>
                        Qoder CN CLI：
                        {c.qoder_available
                          ? c.qoder_authenticated
                            ? `已登录就绪 (${c.qoder_version || "ok"}) · ${qoderBackend?.models?.length || 0} 通用模型 · VideoGen ${
                                c.qoder_videogen_available ? "可用" : "未就绪"
                              }`
                            : `已安装 (${c.qoder_version || "ok"}) · 待执行 qoderclicn login`
                          : "未安装"}
                      </div>
                      <div>
                        Codex CLI：{c.codex_available ? `就绪 (${c.codex_version || "ok"})` : "未就绪"}
                        {c.codex_default_model ? ` · 默认模型 ${c.codex_default_model}` : ""}
                        {c.codex_image_gen_available ? " · 原生生图可用" : ""}
                      </div>
                      <div>
                        Antigravity CLI (agy)：
                        {c.agy_available
                          ? c.agy_authenticated
                            ? `已登录就绪 (${c.agy_version || "ok"})`
                            : `已安装 (${c.agy_version || "ok"}) · 待执行 agy login 授权`
                          : "未安装"}
                      </div>
                      <div>
                        Blender 3D / MCP：
                        {c.blender_available
                          ? `${c.blender_version || "Blender 就绪"}${c.blender_metal_ready ? " · Metal GPU" : ""}`
                          : "未安装"}
                        {" / "}
                        {c.mcp_server_ready ? "Blender MCP 就绪" : "MCP 未就绪"}
                      </div>
                      <div>
                        视频下载与后期：
                        {c.ghost_downloader_available
                          ? `Ghost-Downloader-3 就绪 (${c.ghost_downloader_version || "ghd"})`
                          : "Ghost-Downloader-3 未就绪"}
                        {" · "}
                        {c.whisper_available ? "mlx-whisper 就绪" : "whisper 未安装"}
                        {" · "}
                        {c.video_edit_mcp_ready ? "Video Edit MCP 就绪" : "编辑 MCP 未就绪"}
                      </div>
                      {c.downloader_plugins && c.downloader_plugins.length > 0 && (
                        <div>
                          下载插件：
                          {c.downloader_plugins
                            .map((dp) => `${dp.id}(${dp.available ? "可用" : "离线"})`)
                            .join(" / ")}
                        </div>
                      )}
                      <div>
                        数字人 2.0（双轨高精）：
                        {c.mpfb_ready ? "MPFB2 写实精模就绪" : "MPFB2 未装"}
                        {" · "}
                        {c.vrm_addon_ready ? "VRM 4.10 就绪" : "VRM 未装"}
                        {" · "}
                        4K 虚拟影棚 ({(c.virtual_studio_backdrops || []).length} 套)
                        {" · "}
                        {c.digital_human_mcp_ready ? "MCP 就绪" : "MCP 未就绪"}
                      </div>
                      {c.avatars && c.avatars.length > 0 && (
                        <div>
                          数字人资产库 ({c.avatars.length})：
                          {c.avatars
                            .map(
                              (av) =>
                                `${av.avatar_type === "vrm_virtual" ? "[虚拟]" : av.avatar_type === "mpfb_realistic" ? "[写实]" : "[自定义]"}${av.name}(${av.id})`
                            )
                            .join(" / ")}
                        </div>
                      )}
                      <div>本地 Qwen3-TTS：{c.tts_available ? `就绪 (${c.tts_model || "MLX"})` : "未就绪"}</div>
                      <div>Remotion / FFmpeg：{c.remotion_ready ? "模板预热完成" : "未预热"} / {c.ffmpeg_available ? "FFmpeg 就绪" : "缺失"}</div>
                    </div>
                  </div>
                );
              })
            )}
          </section>

          <section>
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: 10 }}>
              <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                <KeyRound size={15} color="var(--accent)" />
                <h3 style={{ margin: 0, fontSize: 13.5 }}>原生视频直连 API 凭证（可选）</h3>
              </div>
              <span className={`badge ${videoApiConfig?.configured || nodeDirectKeyReady ? "badge-active" : ""}`}>
                {videoApiConfig?.configured
                  ? `云端已配置 ${videoApiConfig.masked_key}`
                  : nodeDirectKeyReady
                  ? "节点环境变量已配置"
                  : "未配置（默认走 Qoder Agent）"}
              </span>
            </div>

            <form
              onSubmit={handleSaveVideoApi}
              style={{
                padding: 12,
                borderRadius: 10,
                border: "1px solid var(--border)",
                background: "var(--surface-2)",
                display: "flex",
                flexDirection: "column",
                gap: 8,
              }}
            >
              <div style={{ fontSize: 11.5, color: "var(--muted)", lineHeight: 1.5 }}>
                仅在使用「API Key 直连」生成 Wan / HappyWan 视频时需要。密钥仅安全落库且永不明文回显，也可在 Mac mini 写入{" "}
                <code>REELDUCT_VIDEO_API_KEY</code>。
              </div>
              <label className="form-label" style={{ fontSize: 12 }}>
                端点预设
                <select className="select" value={apiPreset} onChange={(e) => handlePresetChange(e.target.value)}>
                  {(directApiPresets.length > 0
                    ? directApiPresets
                    : [
                        { id: "token_plan_cn", label: "阿里云百炼 Token Plan（北京）", base_url: "https://token-plan.cn-beijing.maas.aliyuncs.com/api/v1", description: "" },
                        { id: "dashscope_cn", label: "阿里云百炼标准 API（北京）", base_url: "https://dashscope.aliyuncs.com/api/v1", description: "" },
                        { id: "custom", label: "自定义兼容端点", base_url: "", description: "" },
                      ]
                  ).map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.label}
                    </option>
                  ))}
                </select>
              </label>
              <label className="form-label" style={{ fontSize: 12 }}>
                API Base URL
                <input
                  className="input"
                  placeholder="https://token-plan.cn-beijing.maas.aliyuncs.com/api/v1"
                  value={apiBaseUrl}
                  onChange={(e) => setApiBaseUrl(e.target.value)}
                />
              </label>
              <label className="form-label" style={{ fontSize: 12 }}>
                API Key（留空则保留现有密钥）
                <input
                  className="input"
                  type="password"
                  autoComplete="new-password"
                  placeholder={videoApiConfig?.configured ? `当前已保存 ${videoApiConfig.masked_key}，输入新 Key 可覆盖` : "输入 sk-sp-... 或 DashScope API Key"}
                  value={apiKeyInput}
                  onChange={(e) => setApiKeyInput(e.target.value)}
                />
              </label>
              <label className="form-label" style={{ fontSize: 12 }}>
                自定义直连模型 ID 覆盖（可选，如 wan2.6-t2v）
                <input
                  className="input"
                  placeholder="留空则按工作台所选模型自动映射 happywan / wan3.0-video"
                  value={modelOverride}
                  onChange={(e) => setModelOverride(e.target.value)}
                />
              </label>
              {apiFeedback && (
                <div style={{ fontSize: 11.5, color: "var(--accent)", fontWeight: 500 }}>{apiFeedback}</div>
              )}
              <div style={{ display: "flex", gap: 8 }}>
                <button type="submit" className="btn btn-primary" disabled={apiSaving} style={{ flex: 1 }}>
                  {apiSaving ? "保存中..." : "保存直连 API 配置"}
                </button>
                {videoApiConfig?.configured && (
                  <button
                    type="button"
                    className="btn btn-danger"
                    disabled={apiSaving}
                    onClick={() => void handleClearVideoApiKey()}
                  >
                    清除 Key
                  </button>
                )}
              </div>
            </form>
          </section>

          <section>
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: 10 }}>
              <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                <Download size={15} color="var(--accent)" />
                <h3 style={{ margin: 0, fontSize: 13.5 }}>下载器 Cookie / 请求头（可选）</h3>
              </div>
              <span className={`badge ${downloaderConfig?.cookie_configured ? "badge-active" : ""}`}>
                {downloaderConfig?.cookie_configured
                  ? `已配置 ${downloaderConfig.masked_cookie}`
                  : "未配置（公开链接无需填写）"}
              </span>
            </div>
            <form
              onSubmit={handleSaveDownloaderSettings}
              style={{
                padding: 12,
                borderRadius: 10,
                border: "1px solid var(--border)",
                background: "var(--surface-2)",
                display: "flex",
                flexDirection: "column",
                gap: 8,
              }}
            >
              <div style={{ fontSize: 11.5, color: "var(--muted)", lineHeight: 1.5 }}>
                仅当通过 Ghost-Downloader-3 / yt-dlp 下载需要登录态的高清视频（如 B 站大会员画质）时选填；仅在任务派发时以密文头注入，永不明文回显。
              </div>
              <label className="form-label" style={{ fontSize: 12 }}>
                Cookie（留空则保留现有值）
                <input
                  className="input"
                  type="password"
                  autoComplete="new-password"
                  placeholder={
                    downloaderConfig?.cookie_configured
                      ? `已保存 ${downloaderConfig.masked_cookie}，输入新值可覆盖`
                      : "可选：粘贴 SESSDATA=... 等 Cookie 字符串"
                  }
                  value={dlCookieInput}
                  onChange={(e) => setDlCookieInput(e.target.value)}
                />
              </label>
              <label className="form-label" style={{ fontSize: 12 }}>
                自定义 User-Agent（可选）
                <input
                  className="input"
                  placeholder="留空则使用默认请求头"
                  value={dlUserAgent}
                  onChange={(e) => setDlUserAgent(e.target.value)}
                />
              </label>
              {dlFeedback && (
                <div style={{ fontSize: 11.5, color: "var(--accent)", fontWeight: 500 }}>{dlFeedback}</div>
              )}
              <div style={{ display: "flex", gap: 8 }}>
                <button type="submit" className="btn btn-primary" disabled={dlSaving} style={{ flex: 1 }}>
                  {dlSaving ? "保存中..." : "保存下载器请求头"}
                </button>
                {downloaderConfig?.cookie_configured && (
                  <button
                    type="button"
                    className="btn btn-danger"
                    disabled={dlSaving}
                    onClick={() => void handleClearDownloaderCookie()}
                  >
                    清除 Cookie
                  </button>
                )}
              </div>
            </form>
          </section>

          <section>
            <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 10 }}>
              <Brain size={15} color="var(--green)" />
              <h3 style={{ margin: 0, fontSize: 13.5 }}>自进化制片记忆库（自动注入编导 Prompt）</h3>
            </div>

            <div style={{ display: "flex", flexDirection: "column", gap: 8, marginBottom: 14 }}>
              {rules.map((r) => (
                <div
                  key={r.id}
                  style={{
                    padding: 11,
                    borderRadius: 10,
                    border: "1px solid var(--border)",
                    background: "var(--surface-2)",
                    opacity: r.enabled ? 1 : 0.55,
                  }}
                >
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
                    <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                      <span className="badge badge-accent">{r.category}</span>
                      <strong style={{ fontSize: 12.5 }}>{r.title}</strong>
                    </div>
                    <div style={{ display: "flex", gap: 4 }}>
                      <button
                        className="btn"
                        style={{ padding: "3px 8px", fontSize: 11 }}
                        onClick={async () => {
                          await api.toggleEvolutionRule(r.id, !r.enabled);
                          onRulesChanged();
                        }}
                      >
                        {r.enabled ? "已启用" : "已停用"}
                      </button>
                      <button
                        className="btn btn-ghost"
                        style={{ padding: 4 }}
                        onClick={async () => {
                          await api.deleteEvolutionRule(r.id);
                          onRulesChanged();
                        }}
                      >
                        <Trash2 size={13} />
                      </button>
                    </div>
                  </div>
                  <p style={{ margin: "6px 0 0", fontSize: 12, color: "var(--muted)", lineHeight: 1.5 }}>
                    {r.instruction}
                  </p>
                </div>
              ))}
            </div>

            <form
              onSubmit={handleAddRule}
              style={{
                padding: 12,
                borderRadius: 10,
                border: "1px solid var(--border)",
                background: "var(--surface-2)",
                display: "flex",
                flexDirection: "column",
                gap: 8,
              }}
            >
              <div style={{ fontSize: 12.5, fontWeight: 600 }}>新增制片进化偏好</div>
              <div style={{ display: "flex", gap: 8 }}>
                <input
                  className="input"
                  style={{ flex: 1 }}
                  placeholder="规则名称，如：清新明亮演播室风"
                  value={title}
                  onChange={(e) => setTitle(e.target.value)}
                />
                <select
                  className="select"
                  value={category}
                  onChange={(e) => setCategory(e.target.value as typeof category)}
                >
                  <option value="visual">视觉</option>
                  <option value="pacing">节奏</option>
                  <option value="audio">配音</option>
                  <option value="engineering">工程</option>
                </select>
              </div>
              <textarea
                className="textarea"
                rows={2}
                placeholder="具体规则说明，将在后续所有视频编导中自动生效..."
                value={instruction}
                onChange={(e) => setInstruction(e.target.value)}
              />
              <button type="submit" className="btn btn-primary" disabled={saving}>
                <Plus size={14} />
                添加并同步到 Mac mini
              </button>
            </form>
          </section>
        </div>
      </aside>
    </div>
  );
};
