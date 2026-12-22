import React, { useState } from "react";
import { Brain, Cpu, Plus, Trash2, X } from "lucide-react";
import { api, type ComputeNode, type EvolutionRule } from "../api";

interface Props {
  nodes: ComputeNode[];
  rules: EvolutionRule[];
  onClose: () => void;
  onRulesChanged: () => void;
}

export const NodeStatusDrawer: React.FC<Props> = ({
  nodes,
  rules,
  onClose,
  onRulesChanged,
}) => {
  const [title, setTitle] = useState("");
  const [instruction, setInstruction] = useState("");
  const [category, setCategory] = useState<"visual" | "pacing" | "engineering" | "audio">("visual");
  const [saving, setSaving] = useState(false);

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

  return (
    <div className="drawer-backdrop" onClick={onClose}>
      <aside className="drawer-panel" onClick={(e) => e.stopPropagation()}>
        <div className="pane-head">
          <div style={{ display: "flex", alignItems: "center", gap: 8, fontWeight: 700 }}>
            <Cpu size={16} color="var(--accent)" />
            算力节点与自进化记忆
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
                        Codex CLI：{c.codex_available ? `就绪 (${c.codex_version || "ok"})` : "未就绪"}
                        {c.codex_default_model ? ` · 默认模型 ${c.codex_default_model}` : ""}
                      </div>
                      <div>
                        Antigravity CLI (agy)：
                        {c.agy_available
                          ? c.agy_authenticated
                            ? `已登录就绪 (${c.agy_version || "ok"})`
                            : `已安装 (${c.agy_version || "ok"}) · 待执行 agy login 授权`
                          : "未安装"}
                      </div>
                      <div>本地 Qwen3-TTS：{c.tts_available ? `就绪 (${c.tts_model || "MLX"})` : "未就绪"}</div>
                      <div>Remotion / FFmpeg：{c.remotion_ready ? "模板预热完成" : "未预热"} / {c.ffmpeg_available ? "FFmpeg 就绪" : "缺失"}</div>
                      {Array.isArray(c.cli_backends) && c.cli_backends.length > 0 && (
                        <div style={{ marginTop: 4, display: "flex", flexWrap: "wrap", gap: 5 }}>
                          {c.cli_backends.flatMap((b) =>
                            b.available
                              ? b.models.slice(0, 6).map((m) => (
                                  <span key={`${b.id}-${m.id}`} className="badge">
                                    {b.id}: {m.id}
                                  </span>
                                ))
                              : []
                          )}
                        </div>
                      )}
                    </div>
                  </div>
                );
              })
            )}
          </section>

          <section>
            <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 10 }}>
              <Brain size={15} color="var(--green)" />
              <h3 style={{ margin: 0, fontSize: 13.5 }}>自进化制片记忆库（自动注入 Codex Prompt）</h3>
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
                  placeholder="规则名称，如：暗夜霓虹数据风"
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
                placeholder="具体规则说明，将在后续所有 Codex 视频编导中自动生效..."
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
