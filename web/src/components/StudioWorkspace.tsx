import React, { useEffect, useMemo, useState } from "react";
import {
  CheckCircle2,
  Code2,
  Download,
  FileText,
  Globe,
  Plus,
  Send,
  ShieldCheck,
  Trash2,
} from "lucide-react";
import {
  api,
  type AspectRatioSpec,
  type Artifact,
  type ComputeNode,
  type ProjectDetail,
  type ProjectSummary,
  type RunEvent,
  type VoicePreset,
} from "../api";
import { LiveEventStream } from "./LiveEventStream";

interface Props {
  projects: ProjectSummary[];
  voices: VoicePreset[];
  aspectRatios: AspectRatioSpec[];
  nodes: ComputeNode[];
  onRefreshProjects: () => Promise<void>;
}

const STARTER_PROMPTS = [
  {
    title: "AI 算力范式科普",
    prompt:
      "制作一条 20 秒的科技科普动画短视频，用动态架构图和对比柱状图清晰解释「为什么代码程序化视频（Remotion + React + 本地 TTS）比纯端到端视频生成更适合做数据与产品演示」，全中文配音与中文字幕，深色科技风格。",
  },
  {
    title: "Reelduct OS 产品发布 Demo",
    prompt:
      "制作一条 20 秒的 Reelduct 产品发布 Demo：展示「浏览器下发指令 → 云端控制面 → Mac mini M5 Pro Agent 驱动 Codex CLI → 本地 Qwen3-TTS 与 Remotion 渲染输出成片」的实时数据流动态示意图，节奏干练有力。",
  },
  {
    title: "季度增长数据简报",
    prompt:
      "制作一条 18 秒的数据可视化简报视频，展示 Q1 到 Q4 月活增长曲线（12万 → 28万 → 54万 → 96万）与转化率提升指标卡片，带数字滚动动画与重点高亮结论。",
  },
];

export const StudioWorkspace: React.FC<Props> = ({
  projects,
  voices,
  aspectRatios,
  nodes,
  onRefreshProjects,
}) => {
  const [selectedId, setSelectedId] = useState<string | null>(projects[0]?.id ?? null);
  const [detail, setDetail] = useState<ProjectDetail | null>(null);
  const [liveEvents, setLiveEvents] = useState<RunEvent[]>([]);
  const [prompt, setPrompt] = useState("");
  const [aspectRatio, setAspectRatio] = useState<"16:9" | "9:16" | "3:4">("16:9");
  const [voice, setVoice] = useState("Vivian");
  const [voiceInstruct, setVoiceInstruct] = useState("清晰自然、节奏明快且有重点强调的科技解说语气");
  const [targetDuration, setTargetDuration] = useState(20);
  const [cliBackend, setCliBackend] = useState<"codex" | "antigravity">("codex");
  const [model, setModel] = useState("");
  const [reasoningEffort, setReasoningEffort] = useState<"low" | "medium" | "high">("medium");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  const [inspectorTab, setInspectorTab] = useState<"storyboard" | "code" | "qc">("storyboard");
  const [selectedArtifactId, setSelectedArtifactId] = useState<string | null>(null);
  const [selectedCodeFile, setSelectedCodeFile] = useState<string>("");

  const onlineNode = nodes.find((n) => n.online) || nodes[0] || null;
  const hasOnlineNode = nodes.some((n) => n.online);
  const cliBackends = onlineNode?.capabilities?.cli_backends || [];
  const activeBackendInfo = cliBackends.find((b) => b.id === cliBackend) || null;
  const availableModels = activeBackendInfo?.models || [];
  const resolvedDefaultModel =
    activeBackendInfo?.default_model ||
    (cliBackend === "codex" ? onlineNode?.capabilities?.codex_default_model || "gpt-6.3-astra" : "");

  const loadDetail = async (pid: string) => {
    try {
      const data = await api.getProject(pid);
      setDetail(data);
      setLiveEvents(data.latest_events || []);
      setAspectRatio(data.project.aspect_ratio);
      setVoice(data.project.voice);
      if (data.project.voice_instruct) setVoiceInstruct(data.project.voice_instruct);
      if (data.project.cli_backend) setCliBackend(data.project.cli_backend);
      setModel(data.project.model || "");
      if (data.project.reasoning_effort) setReasoningEffort(data.project.reasoning_effort);
      setSelectedArtifactId((prev) =>
        data.artifacts.some((a) => a.id === prev) ? prev : data.artifacts[0]?.id ?? null
      );
      if (data.latest_sources) {
        const files = Object.keys(data.latest_sources);
        setSelectedCodeFile((prev) => (files.includes(prev) ? prev : files[0] || ""));
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "加载项目失败");
    }
  };

  useEffect(() => {
    if (selectedId) {
      void loadDetail(selectedId);
    } else {
      setDetail(null);
      setLiveEvents([]);
    }
  }, [selectedId]);

  const latestRun = detail?.runs?.[0] ?? null;
  const isRunActive = latestRun && (latestRun.status === "queued" || latestRun.status === "running");

  // Subscribe to SSE live events for active run
  useEffect(() => {
    if (!latestRun || !isRunActive) return;
    const runId = latestRun.id;
    const es = new EventSource(`/api/studio/runs/${runId}/stream?after_seq=0`);

    es.addEventListener("log", (evt) => {
      try {
        const parsed = JSON.parse((evt as MessageEvent).data) as RunEvent;
        setLiveEvents((prev) => {
          if (prev.some((x) => x.seq === parsed.seq)) return prev;
          return [...prev, parsed];
        });
        setDetail((prev) => {
          if (!prev) return prev;
          const nextRuns = prev.runs.map((r) =>
            r.id === runId
              ? {
                  ...r,
                  stage: parsed.stage || r.stage,
                  progress: parsed.progress !== null ? parsed.progress : r.progress,
                  status: r.status === "queued" ? "running" : r.status,
                }
              : r
          );
          return { ...prev, runs: nextRuns };
        });
      } catch {
        // ignore parse errors
      }
    });

    es.addEventListener("done", () => {
      es.close();
      if (selectedId) {
        void loadDetail(selectedId);
      }
      void onRefreshProjects();
    });

    es.onerror = () => {
      // Browser auto-reconnects SSE; refresh state lazily if needed.
    };

    return () => {
      es.close();
    };
  }, [latestRun?.id, isRunActive]);

  const selectedArtifact: Artifact | null = useMemo(() => {
    if (!detail?.artifacts?.length) return null;
    return detail.artifacts.find((a) => a.id === selectedArtifactId) || detail.artifacts[0];
  }, [detail, selectedArtifactId]);

  const selectedVoiceObj = voices.find((v) => v.id === voice);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!prompt.trim() || submitting) return;
    setError("");
    setSubmitting(true);
    const options = {
      aspect_ratio: aspectRatio,
      voice,
      language: selectedVoiceObj?.language || "Chinese",
      voice_instruct: voiceInstruct,
      target_duration_sec: targetDuration,
      cli_backend: cliBackend,
      model,
      reasoning_effort: reasoningEffort,
    };
    try {
      if (!selectedId) {
        const res = await api.createProject({
          prompt: prompt.trim(),
          paradigm: "programmatic_code",
          options,
        });
        setPrompt("");
        await onRefreshProjects();
        setSelectedId(res.project.id);
      } else {
        await api.sendFollowup(selectedId, { prompt: prompt.trim(), options });
        setPrompt("");
        await loadDetail(selectedId);
        await onRefreshProjects();
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "提交任务失败");
    } finally {
      setSubmitting(false);
    }
  };

  const handleTogglePublish = async () => {
    if (!detail) return;
    const next = !detail.project.published;
    await api.updateProject(detail.project.id, { published: next });
    await loadDetail(detail.project.id);
    await onRefreshProjects();
  };

  const handleDeleteProject = async (pid: string) => {
    if (!window.confirm("确定删除此项目及全部成片版本吗？")) return;
    await api.deleteProject(pid);
    if (selectedId === pid) setSelectedId(null);
    await onRefreshProjects();
  };

  const handleCancelRun = async (runId: string) => {
    await api.cancelRun(runId);
    if (selectedId) await loadDetail(selectedId);
    await onRefreshProjects();
  };

  return (
    <div className="studio-layout">
      {/* Left Rail: Projects */}
      <aside className="pane">
        <div className="pane-head">
          <strong style={{ fontSize: 13 }}>视频项目</strong>
          <button
            className="btn btn-primary"
            style={{ padding: "5px 9px", fontSize: 12 }}
            onClick={() => {
              setSelectedId(null);
              setDetail(null);
              setError("");
            }}
          >
            <Plus size={13} />
            新建
          </button>
        </div>
        <div className="pane-body">
          {projects.length === 0 ? (
            <div className="empty-state" style={{ padding: 20, fontSize: 12.5 }}>
              尚无视频项目，在中间直接输入创意指令即可启动 Mac mini Codex CLI 制片。
            </div>
          ) : (
            projects.map((p) => {
              const dotCls =
                p.status === "ready"
                  ? "dot-green"
                  : p.status === "running" || p.status === "queued"
                  ? "dot-amber"
                  : p.status === "failed"
                  ? "dot-red"
                  : "dot-muted";
              return (
                <div
                  key={p.id}
                  className={`project-item ${selectedId === p.id ? "selected" : ""}`}
                  onClick={() => setSelectedId(p.id)}
                >
                  <div className="project-item-row">
                    <div style={{ display: "flex", alignItems: "center", gap: 7, minWidth: 0 }}>
                      <span className={`dot ${dotCls}`} />
                      <span className="project-item-title">{p.title}</span>
                    </div>
                    <button
                      className="btn btn-ghost"
                      style={{ padding: 3 }}
                      title="删除项目"
                      onClick={(e) => {
                        e.stopPropagation();
                        void handleDeleteProject(p.id);
                      }}
                    >
                      <Trash2 size={12} />
                    </button>
                  </div>
                  <div className="project-item-row" style={{ fontSize: 11, color: "var(--muted)" }}>
                    <span>
                      {p.aspect_ratio} · {p.voice}
                      {p.latest_artifact ? ` · v${p.latest_artifact.version}` : ""}
                    </span>
                    {p.published && <span className="badge badge-active">已公开</span>}
                  </div>
                </div>
              );
            })
          )}
        </div>
      </aside>

      {/* Center Pane: Director Chat & Live Stream */}
      <section className="pane">
        <div className="pane-head">
          <div>
            <strong style={{ fontSize: 13.5 }}>
              {detail ? detail.project.title : "新建代码程序化视频项目"}
            </strong>
            <div style={{ fontSize: 11.5, color: "var(--muted)" }}>
              范式 4 · Codex CLI + Remotion + React + FFmpeg + 本地 Qwen3-TTS
            </div>
          </div>
          {!hasOnlineNode && <span className="badge badge-amber">Mac mini 算力节点离线（任务将排队）</span>}
        </div>

        <div className="options-bar">
          <label className="field-inline">
            CLI 引擎
            <select
              className="select"
              value={cliBackend}
              onChange={(e) => {
                const next = e.target.value as "codex" | "antigravity";
                setCliBackend(next);
                setModel("");
              }}
            >
              <option value="codex">Codex CLI</option>
              <option value="antigravity">Antigravity CLI (agy)</option>
            </select>
          </label>
          <label className="field-inline">
            模型
            <select className="select" value={model} onChange={(e) => setModel(e.target.value)}>
              <option value="">
                默认{resolvedDefaultModel ? ` (${resolvedDefaultModel})` : ""}
              </option>
              {availableModels.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.label} ({m.id})
                </option>
              ))}
            </select>
          </label>
          <label className="field-inline">
            推理
            <select
              className="select"
              value={reasoningEffort}
              onChange={(e) => setReasoningEffort(e.target.value as "low" | "medium" | "high")}
            >
              <option value="low">Low</option>
              <option value="medium">Medium</option>
              <option value="high">High</option>
            </select>
          </label>
          <label className="field-inline">
            比例
            <select
              className="select"
              value={aspectRatio}
              onChange={(e) => setAspectRatio(e.target.value as "16:9" | "9:16" | "3:4")}
            >
              {aspectRatios.map((a) => (
                <option key={a.ratio} value={a.ratio}>
                  {a.label}
                </option>
              ))}
            </select>
          </label>
          <label className="field-inline">
            音色
            <select className="select" value={voice} onChange={(e) => setVoice(e.target.value)}>
              {voices.map((v) => (
                <option key={v.id} value={v.id}>
                  {v.label}
                </option>
              ))}
            </select>
          </label>
          <label className="field-inline">
            时长
            <select
              className="select"
              value={targetDuration}
              onChange={(e) => setTargetDuration(Number(e.target.value))}
            >
              <option value={15}>~15 秒</option>
              <option value={20}>~20 秒</option>
              <option value={30}>~30 秒</option>
              <option value={45}>~45 秒</option>
              <option value={60}>~60 秒</option>
            </select>
          </label>
        </div>

        <div className="pane-body">
          {activeBackendInfo && activeBackendInfo.hint && (
            <div className="warn-banner" style={{ marginBottom: 10 }}>
              {activeBackendInfo.hint}
            </div>
          )}
          {error && (
            <div className="error-banner" style={{ marginBottom: 12 }}>
              {error}
            </div>
          )}

          {!detail ? (
            <div>
              <p style={{ margin: "0 0 10px", fontSize: 13.5, color: "var(--muted)", lineHeight: 1.65 }}>
                直接用自然语言描述你想制作的视频主题、核心信息、视觉风格与节奏。Mac mini 上的 Agent 会自动驱动 Codex CLI 编导分镜、调用本地 Qwen3-TTS 合成配音、编写 Remotion React 动效组件并渲染输出成片。
              </p>
              <div style={{ fontSize: 12, color: "var(--muted)", marginTop: 16 }}>一键填充灵感模板：</div>
              <div className="preset-grid">
                {STARTER_PROMPTS.map((item) => (
                  <button
                    key={item.title}
                    type="button"
                    className="preset-card"
                    onClick={() => setPrompt(item.prompt)}
                  >
                    <strong style={{ fontSize: 13 }}>{item.title}</strong>
                    <span style={{ fontSize: 12, color: "var(--muted)", lineHeight: 1.45 }}>
                      {item.prompt.slice(0, 72)}...
                    </span>
                  </button>
                ))}
              </div>
            </div>
          ) : (
            <>
              <div className="chat-feed">
                {detail.messages.map((m) => {
                  const matchedRun = m.run_id ? detail.runs.find((r) => r.id === m.run_id) : null;
                  return (
                    <div key={m.id} className={`chat-bubble ${m.role}`}>
                      <div className="chat-meta">
                        <strong>{m.role === "user" ? "制片指令" : "Reelduct Agent"}</strong>
                        {matchedRun && (
                          <span className="badge badge-accent">
                            {matchedRun.cli_backend === "antigravity" ? "Antigravity" : "Codex"}
                            {matchedRun.model_used ? ` · ${matchedRun.model_used}` : ""}
                          </span>
                        )}
                        <span>{m.created_at.replace("T", " ").replace("Z", "")}</span>
                      </div>
                      {m.content}
                    </div>
                  );
                })}
              </div>
              {latestRun && (
                <LiveEventStream run={latestRun} events={liveEvents} onCancel={handleCancelRun} />
              )}
            </>
          )}
        </div>

        <form className="composer" onSubmit={handleSubmit}>
          <input
            className="input"
            style={{ fontSize: 12 }}
            placeholder="Qwen3-TTS 语气指令（可选），如：热情清晰、节奏明快的科技解说语气"
            value={voiceInstruct}
            onChange={(e) => setVoiceInstruct(e.target.value)}
          />
          <textarea
            className="textarea"
            placeholder={
              detail
                ? "继续发指令迭代当前视频（自动复用 Codex 上下文与未改动配音），例如：把第 2 幕改成折线对比图，字号放大..."
                : "描述你想生成的代码程序化视频内容、风格和要点..."
            }
            value={prompt}
            onChange={(e) => setPrompt(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) {
                e.preventDefault();
                void handleSubmit(e);
              }
            }}
          />
          <div className="composer-actions">
            <span style={{ fontSize: 11.5, color: "var(--muted)" }}>
              Ctrl/Cmd + Enter 发送 · {detail?.project.codex_thread_id ? "支持多轮 Codex Resume 追改" : "首次创建将初始化独立 Remotion 工程"}
            </span>
            <button
              type="submit"
              className="btn btn-primary"
              disabled={submitting || !prompt.trim() || Boolean(isRunActive)}
            >
              <Send size={13} />
              {submitting ? "派发中..." : detail ? "迭代生成新版本" : "开始生成视频"}
            </button>
          </div>
        </form>
      </section>

      {/* Right Pane: Screening Room & Inspector */}
      <section className="pane">
        <div className="pane-head">
          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <strong style={{ fontSize: 13 }}>成片影院与资产检视</strong>
            {detail && detail.artifacts.length > 0 && (
              <select
                className="select"
                value={selectedArtifact?.id || ""}
                onChange={(e) => setSelectedArtifactId(e.target.value)}
              >
                {detail.artifacts.map((a) => (
                  <option key={a.id} value={a.id}>
                    v{a.version} · {a.duration_sec.toFixed(1)}s ({a.width}x{a.height})
                  </option>
                ))}
              </select>
            )}
          </div>
          {detail && selectedArtifact && (
            <div style={{ display: "flex", gap: 6 }}>
              <button
                className={`btn ${detail.project.published ? "btn-primary" : ""}`}
                style={{ padding: "5px 10px", fontSize: 12 }}
                onClick={handleTogglePublish}
              >
                <Globe size={13} />
                {detail.project.published ? "已公开展厅" : "发布到展厅"}
              </button>
              <a
                className="btn"
                style={{ padding: "5px 10px", fontSize: 12, textDecoration: "none" }}
                href={selectedArtifact.video_url}
                download={`${detail.project.id}-v${selectedArtifact.version}.mp4`}
              >
                <Download size={13} />
                MP4
              </a>
            </div>
          )}
        </div>

        <div className="pane-body">
          {selectedArtifact ? (
            <>
              <div className="player-wrap">
                <video
                  key={selectedArtifact.video_url}
                  src={selectedArtifact.video_url}
                  poster={selectedArtifact.poster_url || undefined}
                  controls
                  playsInline
                />
              </div>

              <div className="tabs">
                <button
                  className={`tab-btn ${inspectorTab === "storyboard" ? "active" : ""}`}
                  onClick={() => setInspectorTab("storyboard")}
                >
                  <FileText size={13} style={{ marginRight: 5, verticalAlign: -2 }} />
                  分镜与旁白
                </button>
                <button
                  className={`tab-btn ${inspectorTab === "code" ? "active" : ""}`}
                  onClick={() => setInspectorTab("code")}
                >
                  <Code2 size={13} style={{ marginRight: 5, verticalAlign: -2 }} />
                  Codex 生成代码
                </button>
                <button
                  className={`tab-btn ${inspectorTab === "qc" ? "active" : ""}`}
                  onClick={() => setInspectorTab("qc")}
                >
                  <ShieldCheck size={13} style={{ marginRight: 5, verticalAlign: -2 }} />
                  质量门禁
                </button>
              </div>

              {inspectorTab === "storyboard" && (
                <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
                  {Array.isArray((detail?.latest_storyboard as { scenes?: unknown[] } | null)?.scenes) ? (
                    ((detail?.latest_storyboard as { scenes: Array<Record<string, unknown>> }).scenes).map(
                      (sc, idx) => (
                        <div
                          key={String(sc.id || idx)}
                          style={{
                            padding: 12,
                            borderRadius: 10,
                            border: "1px solid var(--border)",
                            background: "var(--surface-2)",
                          }}
                        >
                          <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 6 }}>
                            <strong style={{ fontSize: 13 }}>
                              第 {idx + 1} 幕 · {String(sc.title || sc.id || "")}
                            </strong>
                            {Boolean(sc.voice) && <span className="badge">{String(sc.voice)}</span>}
                          </div>
                          <div style={{ fontSize: 12.5, color: "var(--text)", lineHeight: 1.6 }}>
                            {String(sc.narration || "")}
                          </div>
                        </div>
                      )
                    )
                  ) : (
                    <pre className="code-block">
                      {JSON.stringify(detail?.latest_storyboard || { note: "暂无分镜文件" }, null, 2)}
                    </pre>
                  )}
                </div>
              )}

              {inspectorTab === "code" && (
                <div>
                  {detail?.latest_sources && Object.keys(detail.latest_sources).length > 0 ? (
                    <>
                      <div style={{ marginBottom: 8 }}>
                        <select
                          className="select"
                          style={{ width: "100%" }}
                          value={selectedCodeFile}
                          onChange={(e) => setSelectedCodeFile(e.target.value)}
                        >
                          {Object.keys(detail.latest_sources).map((fname) => (
                            <option key={fname} value={fname}>
                              {fname}
                            </option>
                          ))}
                        </select>
                      </div>
                      <pre className="code-block">
                        {detail.latest_sources[selectedCodeFile] || ""}
                      </pre>
                    </>
                  ) : (
                    <div className="empty-state" style={{ padding: 20 }}>
                      本次产物未包含源码快照
                    </div>
                  )}
                </div>
              )}

              {inspectorTab === "qc" && (
                <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
                  {detail?.latest_qc ? (
                    <>
                      <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                        <CheckCircle2 size={16} color="var(--green)" />
                        <strong>
                          {(detail.latest_qc as { passed?: boolean }).passed
                            ? "全部确定性媒体门禁已通过"
                            : "存在质量告警"}
                        </strong>
                      </div>
                      <pre className="code-block">
                        {JSON.stringify(detail.latest_qc, null, 2)}
                      </pre>
                    </>
                  ) : (
                    <div className="empty-state" style={{ padding: 20 }}>
                      暂无质检报告
                    </div>
                  )}
                </div>
              )}
            </>
          ) : (
            <div className="empty-state" style={{ marginTop: 24 }}>
              <p style={{ margin: "0 0 8px", fontSize: 14 }}>成片预览区</p>
              <p style={{ margin: 0, fontSize: 12.5, lineHeight: 1.6 }}>
                发起生成后，Mac mini 将运行 Codex CLI、本地 Qwen3-TTS 与 Remotion 渲染；成片通过 FFmpeg 质检后将自动推送至此并可在线播放。
              </p>
            </div>
          )}
        </div>
      </section>
    </div>
  );
};
