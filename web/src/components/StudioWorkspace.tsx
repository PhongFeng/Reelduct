import React, { useEffect, useMemo, useState } from "react";
import {
  Check,
  CheckCircle2,
  Code2,
  Download,
  Edit3,
  FileText,
  Film,
  Globe,
  Play,
  Plus,
  Save,
  Send,
  ShieldCheck,
  Trash2,
  X,
} from "lucide-react";
import {
  api,
  type AspectRatioSpec,
  type Artifact,
  type ComputeNode,
  type ProjectDetail,
  type ProjectSummary,
  type RunEvent,
  type RunOptionsPayload,
  type StoryboardDoc,
  type StoryboardScene,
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
    title: "AI 科普动画",
    prompt:
      "策划一条科技科普动画视频，用动态架构图与对比数据讲清楚「为什么代码程序化视频比纯端到端生成更适合做数据可视化、产品演示和知识讲解」，全中文自然口播与底部字幕。",
  },
  {
    title: "产品架构与价值演示",
    prompt:
      "策划一条产品发布演示视频，清晰呈现「创意输入 → 脚本审批 → 语音驱动帧长与代码动效精准成片」的工作流优势与核心价值指标，节奏干练有说服力。",
  },
  {
    title: "年度增长数据简报",
    prompt:
      "策划一条数据可视化简报视频，展示 Q1 至 Q4 月活增长趋势（12万 → 28万 → 54万 → 96万）与核心留存指标卡片，带数字滚动动画与清晰商业结论。",
  },
];

const PUBLIC_TAGS = ["产品演示", "科技科普", "数据简报", "品牌宣发", "教程拆解", "创意动画"];

const PROJECT_STATUS_META: Record<string, { label: string; dot: string; badge: string }> = {
  script_review: { label: "脚本待审批", dot: "dot-amber", badge: "badge-amber" },
  queued: { label: "排队中", dot: "dot-amber", badge: "badge-amber" },
  running: { label: "执行中", dot: "dot-amber", badge: "badge-amber" },
  ready: { label: "已成片", dot: "dot-green", badge: "badge-active" },
  failed: { label: "执行异常", dot: "dot-red", badge: "badge-red" },
  idle: { label: "待命", dot: "dot-muted", badge: "" },
};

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
  const [cliBackend, setCliBackend] = useState<"codex" | "antigravity">("codex");
  const [model, setModel] = useState("");
  const [reasoningEffort, setReasoningEffort] = useState<"low" | "medium" | "high">("medium");
  const [submitting, setSubmitting] = useState(false);
  const [approving, setApproving] = useState(false);
  const [savingScript, setSavingScript] = useState(false);
  const [error, setError] = useState("");
  const [inspectorTab, setInspectorTab] = useState<"storyboard" | "code" | "qc">("storyboard");
  const [selectedArtifactId, setSelectedArtifactId] = useState<string | null>(null);
  const [selectedCodeFile, setSelectedCodeFile] = useState<string>("");

  // In-page script editor state
  const [editingScript, setEditingScript] = useState(false);
  const [draftDoc, setDraftDoc] = useState<StoryboardDoc | null>(null);

  // Follow-up mode toggle when project already has video
  const [followupMode, setFollowupMode] = useState<"script" | "render">("script");

  // Publish modal state (clean external title / tag / summary)
  const [showPublishModal, setShowPublishModal] = useState(false);
  const [pubTitle, setPubTitle] = useState("");
  const [pubTag, setPubTag] = useState("产品演示");
  const [pubSummary, setPubSummary] = useState("");
  const [pubSaving, setPubSaving] = useState(false);

  // Mobile pane switcher
  const [mobilePane, setMobilePane] = useState<"projects" | "chat" | "preview">("chat");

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
      setDraftDoc(data.latest_storyboard ? JSON.parse(JSON.stringify(data.latest_storyboard)) : null);
      setEditingScript(false);
      setFollowupMode(data.artifacts.length > 0 ? "render" : "script");
      if (data.project.status === "script_review") {
        setInspectorTab("storyboard");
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
      setDraftDoc(null);
      setEditingScript(false);
    }
  }, [selectedId]);

  const latestRun = detail?.runs?.[0] ?? null;
  const isRunActive = Boolean(latestRun && (latestRun.status === "queued" || latestRun.status === "running"));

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

    return () => {
      es.close();
    };
  }, [latestRun?.id, isRunActive]);

  const selectedArtifact: Artifact | null = useMemo(() => {
    if (!detail?.artifacts?.length) return null;
    return detail.artifacts.find((a) => a.id === selectedArtifactId) || detail.artifacts[0];
  }, [detail, selectedArtifactId]);

  const selectedVoiceObj = voices.find((v) => v.id === voice);

  const buildOptions = (): RunOptionsPayload => ({
    aspect_ratio: aspectRatio,
    voice,
    language: selectedVoiceObj?.language || "Chinese",
    voice_instruct: voiceInstruct,
    cli_backend: cliBackend,
    model,
    reasoning_effort: reasoningEffort,
  });

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!prompt.trim() || submitting) return;
    setError("");
    setSubmitting(true);
    const options = buildOptions();
    try {
      if (!selectedId) {
        // Stage 1: always generate script first for director review
        const res = await api.createProject({
          prompt: prompt.trim(),
          paradigm: "programmatic_code",
          mode: "script",
          options,
        });
        setPrompt("");
        await onRefreshProjects();
        setSelectedId(res.project.id);
      } else {
        await api.sendFollowup(selectedId, {
          prompt: prompt.trim(),
          mode: followupMode,
          options,
        });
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

  const handleSaveScript = async () => {
    if (!detail || !draftDoc) return;
    setError("");
    setSavingScript(true);
    try {
      await api.saveScript(detail.project.id, draftDoc);
      setEditingScript(false);
      await loadDetail(detail.project.id);
      await onRefreshProjects();
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存脚本失败");
    } finally {
      setSavingScript(false);
    }
  };

  const handleApproveAndRender = async () => {
    if (!detail) return;
    const sbToApprove = draftDoc || detail.latest_storyboard;
    if (!sbToApprove || !sbToApprove.scenes?.length) {
      setError("请先生成或填写完整分镜脚本后再审批渲染");
      return;
    }
    setError("");
    setApproving(true);
    try {
      await api.approveScript(detail.project.id, {
        storyboard: sbToApprove,
        options: buildOptions(),
      });
      setEditingScript(false);
      await loadDetail(detail.project.id);
      await onRefreshProjects();
      setMobilePane("chat");
    } catch (err) {
      setError(err instanceof Error ? err.message : "审批派发失败");
    } finally {
      setApproving(false);
    }
  };

  const updateDraftScene = (idx: number, field: keyof StoryboardScene, value: string | number) => {
    setDraftDoc((prev) => {
      if (!prev) return prev;
      const scenes = prev.scenes.map((sc, i) => (i === idx ? { ...sc, [field]: value } : sc));
      return { ...prev, scenes };
    });
  };

  const addDraftScene = () => {
    setDraftDoc((prev) => {
      if (!prev) return prev;
      const nextIdx = prev.scenes.length + 1;
      const nextScene: StoryboardScene = {
        id: `scene_${String(nextIdx).padStart(2, "0")}`,
        title: `第 ${nextIdx} 幕`,
        narration: "",
        visual_plan: "",
        voice,
        language: selectedVoiceObj?.language || "Chinese",
        instruct: voiceInstruct,
        pauseAfterSec: 0.4,
      };
      return { ...prev, scenes: [...prev.scenes, nextScene] };
    });
  };

  const removeDraftScene = (idx: number) => {
    setDraftDoc((prev) => {
      if (!prev || prev.scenes.length <= 1) return prev;
      return { ...prev, scenes: prev.scenes.filter((_, i) => i !== idx) };
    });
  };

  const openPublishDialog = () => {
    if (!detail) return;
    setPubTitle(detail.project.title);
    setPubTag(detail.project.public_tag || "产品演示");
    setPubSummary(detail.project.public_summary || "");
    setShowPublishModal(true);
  };

  const handleSavePublish = async (publishState: boolean) => {
    if (!detail) return;
    setPubSaving(true);
    try {
      await api.updateProject(detail.project.id, {
        title: pubTitle.trim() || detail.project.title,
        public_tag: pubTag,
        public_summary: pubSummary.trim(),
        published: publishState,
      });
      setShowPublishModal(false);
      await loadDetail(detail.project.id);
      await onRefreshProjects();
    } finally {
      setPubSaving(false);
    }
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

  const statusMeta = detail
    ? PROJECT_STATUS_META[detail.project.status] || PROJECT_STATUS_META.idle
    : null;
  const activeStoryboard = draftDoc || detail?.latest_storyboard || null;
  const hasStoryboard = Boolean(activeStoryboard && Array.isArray(activeStoryboard.scenes) && activeStoryboard.scenes.length > 0);
  const totalNarrationChars = hasStoryboard
    ? activeStoryboard!.scenes.reduce((acc, s) => acc + String(s.narration || "").trim().length, 0)
    : 0;

  return (
    <div className="studio-wrapper">
      {/* Mobile-only pane switcher */}
      <div className="mobile-studio-tabs">
        <button
          className={`mobile-tab ${mobilePane === "projects" ? "active" : ""}`}
          onClick={() => setMobilePane("projects")}
        >
          项目 ({projects.length})
        </button>
        <button
          className={`mobile-tab ${mobilePane === "chat" ? "active" : ""}`}
          onClick={() => setMobilePane("chat")}
        >
          策划与对话
        </button>
        <button
          className={`mobile-tab ${mobilePane === "preview" ? "active" : ""}`}
          onClick={() => setMobilePane("preview")}
        >
          {detail?.project.status === "script_review" ? "脚本审批" : "脚本与成片"}
        </button>
      </div>

      <div className={`studio-layout mobile-pane-${mobilePane}`}>
        {/* Left Rail: Projects */}
        <aside className="pane pane-projects">
          <div className="pane-head">
            <strong style={{ fontSize: 13 }}>视频项目</strong>
            <button
              className="btn btn-primary"
              style={{ padding: "5px 9px", fontSize: 12 }}
              onClick={() => {
                setSelectedId(null);
                setDetail(null);
                setError("");
                setMobilePane("chat");
              }}
            >
              <Plus size={13} />
              新建
            </button>
          </div>
          <div className="pane-body">
            {projects.length === 0 ? (
              <div className="empty-state" style={{ padding: 20, fontSize: 12.5 }}>
                尚无视频项目，直接输入创意主题即可生成分镜脚本。
              </div>
            ) : (
              projects.map((p) => {
                const sm = PROJECT_STATUS_META[p.status] || PROJECT_STATUS_META.idle;
                return (
                  <div
                    key={p.id}
                    className={`project-item ${selectedId === p.id ? "selected" : ""}`}
                    onClick={() => {
                      setSelectedId(p.id);
                      setMobilePane("chat");
                    }}
                  >
                    <div className="project-item-row">
                      <div style={{ display: "flex", alignItems: "center", gap: 7, minWidth: 0 }}>
                        <span className={`dot ${sm.dot}`} />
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
                      <div style={{ display: "flex", gap: 4 }}>
                        {p.status === "script_review" && <span className="badge badge-amber">待审脚本</span>}
                        {p.published && <span className="badge badge-active">已公开</span>}
                      </div>
                    </div>
                  </div>
                );
              })
            )}
          </div>
        </aside>

        {/* Center Pane: Director Chat & Live Stream */}
        <section className="pane pane-chat">
          <div className="pane-head">
            <div style={{ display: "flex", alignItems: "center", gap: 8, minWidth: 0 }}>
              <strong style={{ fontSize: 13.5, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                {detail ? detail.project.title : "新建代码程序化视频"}
              </strong>
              {statusMeta && <span className={`badge ${statusMeta.badge}`}>{statusMeta.label}</span>}
            </div>
            {!hasOnlineNode && <span className="badge badge-amber">算力节点离线</span>}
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
                <div className="two-step-hint">
                  <span className="badge badge-accent">两阶段可控流程</span>
                  <span>
                    第一步先生成分镜与口语脚本（不限时长，按内容自然编排）→ 审阅满意后一键审批再合成语音并渲染成片。
                  </span>
                </div>
                <div style={{ fontSize: 12, color: "var(--muted)", marginTop: 16 }}>快速开始灵感：</div>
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
                        {item.prompt.slice(0, 76)}...
                      </span>
                    </button>
                  ))}
                </div>
              </div>
            ) : (
              <>
                {detail.project.status === "script_review" && hasStoryboard && !isRunActive && (
                  <div className="approval-callout">
                    <div>
                      <strong>分镜脚本已就绪，等待你的审批</strong>
                      <div style={{ fontSize: 12, color: "var(--muted)", marginTop: 2 }}>
                        共 {activeStoryboard!.scenes.length} 幕 · 约 {totalNarrationChars} 字旁白（成片时长将按真实语速自然生成）
                      </div>
                    </div>
                    <div style={{ display: "flex", gap: 6 }}>
                      <button
                        className="btn"
                        onClick={() => {
                          setInspectorTab("storyboard");
                          setMobilePane("preview");
                        }}
                      >
                        查看/编辑脚本
                      </button>
                      <button
                        className="btn btn-primary"
                        disabled={approving}
                        onClick={() => void handleApproveAndRender()}
                      >
                        <Check size={14} />
                        {approving ? "派发渲染中..." : "审批并生成视频"}
                      </button>
                    </div>
                  </div>
                )}

                <div className="chat-feed">
                  {detail.messages.map((m) => {
                    const matchedRun = m.run_id ? detail.runs.find((r) => r.id === m.run_id) : null;
                    return (
                      <div key={m.id} className={`chat-bubble ${m.role}`}>
                        <div className="chat-meta">
                          <strong>{m.role === "user" ? "导演指令" : "Reelduct Agent"}</strong>
                          {matchedRun && (
                            <>
                              <span className="badge">
                                {matchedRun.mode === "script" ? "脚本策划" : "成片渲染"}
                              </span>
                              <span className="badge badge-accent">
                                {matchedRun.cli_backend === "antigravity" ? "Antigravity" : "Codex"}
                                {matchedRun.model_used ? ` · ${matchedRun.model_used}` : ""}
                              </span>
                            </>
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
              placeholder="语音风格指令（可选），如：清晰自然、节奏明快且有重点强调的科技解说语气"
              value={voiceInstruct}
              onChange={(e) => setVoiceInstruct(e.target.value)}
            />
            <textarea
              className="textarea"
              placeholder={
                !detail
                  ? "描述你想制作的视频主题、核心观点与风格（无需填时长），第一步将先输出分镜脚本供你审批..."
                  : followupMode === "script"
                  ? "输入对当前分镜脚本的修改意见（如：增加一幕数据对比、把第 2 幕旁白写得更口语化）..."
                  : "输入对当前视频画面的迭代要求（如：调整主色调、优化图表动画），将基于现有工程重新渲染..."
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
              {detail ? (
                <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                  <button
                    type="button"
                    className={`filter-pill ${followupMode === "script" ? "active" : ""}`}
                    onClick={() => setFollowupMode("script")}
                  >
                    修改脚本
                  </button>
                  <button
                    type="button"
                    className={`filter-pill ${followupMode === "render" ? "active" : ""}`}
                    onClick={() => setFollowupMode("render")}
                    disabled={detail.artifacts.length === 0}
                    title={detail.artifacts.length === 0 ? "审批脚本生成初版视频后可直接微调画面" : ""}
                  >
                    直接迭代成片
                  </button>
                </div>
              ) : (
                <span style={{ fontSize: 11.5, color: "var(--muted)" }}>
                  Ctrl/Cmd + Enter 发送 · 先出脚本审批，满意后再渲染成片
                </span>
              )}
              <button
                type="submit"
                className="btn btn-primary"
                disabled={submitting || !prompt.trim() || isRunActive}
              >
                <Send size={13} />
                {submitting
                  ? "派发中..."
                  : !detail
                  ? "生成视频脚本"
                  : followupMode === "script"
                  ? "更新脚本"
                  : "迭代生成新版本"}
              </button>
            </div>
          </form>
        </section>

        {/* Right Pane: Script Approval & Screening Room */}
        <section className="pane pane-preview">
          <div className="pane-head">
            <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
              <strong style={{ fontSize: 13 }}>
                {selectedArtifact ? "成片影院与脚本审阅" : "分镜脚本审阅"}
              </strong>
              {detail && detail.artifacts.length > 0 && (
                <select
                  className="select"
                  value={selectedArtifact?.id || ""}
                  onChange={(e) => setSelectedArtifactId(e.target.value)}
                >
                  {detail.artifacts.map((a) => (
                    <option key={a.id} value={a.id}>
                      v{a.version} · {a.duration_sec.toFixed(1)}s ({a.width}×{a.height})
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
                  onClick={openPublishDialog}
                >
                  <Globe size={13} />
                  {detail.project.published ? "展厅设置" : "发布到展厅"}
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
            {selectedArtifact && (
              <div className="player-wrap">
                <video
                  key={selectedArtifact.video_url}
                  src={selectedArtifact.video_url}
                  poster={selectedArtifact.poster_url || undefined}
                  controls
                  playsInline
                />
              </div>
            )}

            {detail && (
              <div className="tabs">
                <button
                  className={`tab-btn ${inspectorTab === "storyboard" ? "active" : ""}`}
                  onClick={() => setInspectorTab("storyboard")}
                >
                  <FileText size={13} style={{ marginRight: 5, verticalAlign: -2 }} />
                  分镜脚本{hasStoryboard ? ` (${activeStoryboard!.scenes.length} 幕)` : ""}
                </button>
                <button
                  className={`tab-btn ${inspectorTab === "code" ? "active" : ""}`}
                  onClick={() => setInspectorTab("code")}
                >
                  <Code2 size={13} style={{ marginRight: 5, verticalAlign: -2 }} />
                  生成代码
                </button>
                <button
                  className={`tab-btn ${inspectorTab === "qc" ? "active" : ""}`}
                  onClick={() => setInspectorTab("qc")}
                >
                  <ShieldCheck size={13} style={{ marginRight: 5, verticalAlign: -2 }} />
                  质量报告
                </button>
              </div>
            )}

            {!detail ? (
              <div className="empty-state" style={{ marginTop: 24 }}>
                <Film size={28} style={{ color: "var(--accent)", marginBottom: 8 }} />
                <p style={{ margin: "0 0 8px", fontSize: 14, fontWeight: 600, color: "var(--text)" }}>
                  脚本审阅与成片预览区
                </p>
                <p style={{ margin: 0, fontSize: 12.5, lineHeight: 1.6 }}>
                  提交创意后，将先在此呈现可编辑的完整分镜与口语脚本；你确认审批后才会合成语音并渲染视频。
                </p>
              </div>
            ) : inspectorTab === "storyboard" ? (
              hasStoryboard ? (
                <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
                  <div className="script-toolbar">
                    <div style={{ fontSize: 12, color: "var(--muted)" }}>
                      共 <strong>{activeStoryboard!.scenes.length}</strong> 幕 · 约{" "}
                      <strong>{totalNarrationChars}</strong> 字旁白（自然语速决定成片时长）
                    </div>
                    <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                      {!editingScript ? (
                        <button
                          className="btn"
                          style={{ padding: "5px 10px", fontSize: 12 }}
                          disabled={isRunActive}
                          onClick={() => setEditingScript(true)}
                        >
                          <Edit3 size={13} />
                          编辑脚本
                        </button>
                      ) : (
                        <>
                          <button
                            className="btn"
                            style={{ padding: "5px 10px", fontSize: 12 }}
                            onClick={() => {
                              setDraftDoc(
                                detail.latest_storyboard
                                  ? JSON.parse(JSON.stringify(detail.latest_storyboard))
                                  : null
                              );
                              setEditingScript(false);
                            }}
                          >
                            取消
                          </button>
                          <button
                            className="btn btn-primary"
                            style={{ padding: "5px 10px", fontSize: 12 }}
                            disabled={savingScript}
                            onClick={() => void handleSaveScript()}
                          >
                            <Save size={13} />
                            {savingScript ? "保存中..." : "保存修改"}
                          </button>
                        </>
                      )}

                      <button
                        className="btn btn-primary"
                        style={{ padding: "5px 11px", fontSize: 12 }}
                        disabled={isRunActive || approving}
                        onClick={() => void handleApproveAndRender()}
                      >
                        <Play size={13} />
                        {approving
                          ? "派发中..."
                          : selectedArtifact
                          ? "按当前脚本重新生成视频"
                          : "审批脚本并生成视频"}
                      </button>
                    </div>
                  </div>

                  {activeStoryboard!.scenes.map((sc, idx) => (
                    <div key={`${sc.id || idx}-${idx}`} className="scene-card">
                      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, marginBottom: 8 }}>
                        <span className="badge badge-accent">第 {idx + 1} 幕</span>
                        <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                          {Boolean(sc.voice) && <span className="badge">{String(sc.voice)}</span>}
                          {editingScript && activeStoryboard!.scenes.length > 1 && (
                            <button
                              type="button"
                              className="btn btn-ghost"
                              style={{ padding: 3 }}
                              onClick={() => removeDraftScene(idx)}
                            >
                              <Trash2 size={13} />
                            </button>
                          )}
                        </div>
                      </div>

                      {editingScript ? (
                        <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                          <label className="form-label">
                            分镜标题
                            <input
                              className="input"
                              value={sc.title || ""}
                              onChange={(e) => updateDraftScene(idx, "title", e.target.value)}
                            />
                          </label>
                          <label className="form-label">
                            口语旁白（将由本地 Qwen3-TTS 朗读）
                            <textarea
                              className="textarea"
                              rows={3}
                              value={sc.narration || ""}
                              onChange={(e) => updateDraftScene(idx, "narration", e.target.value)}
                            />
                          </label>
                          <label className="form-label">
                            画面与动效构想
                            <textarea
                              className="textarea"
                              rows={2}
                              value={String(sc.visual_plan || "")}
                              onChange={(e) => updateDraftScene(idx, "visual_plan", e.target.value)}
                            />
                          </label>
                        </div>
                      ) : (
                        <>
                          <div style={{ fontWeight: 700, fontSize: 13.5, marginBottom: 6 }}>
                            {sc.title || sc.id}
                          </div>
                          <div style={{ fontSize: 13, color: "var(--text)", lineHeight: 1.65 }}>
                            {sc.narration}
                          </div>
                          {Boolean(sc.visual_plan) && (
                            <div className="scene-visual-note">
                              <strong>画面设计：</strong>
                              {String(sc.visual_plan)}
                            </div>
                          )}
                        </>
                      )}
                    </div>
                  ))}

                  {editingScript && (
                    <button type="button" className="btn" onClick={addDraftScene}>
                      <Plus size={14} />
                      新增一幕分镜
                    </button>
                  )}
                </div>
              ) : (
                <div className="empty-state" style={{ padding: 24 }}>
                  {isRunActive ? "AI 正在为你策划分镜脚本，请稍候..." : "尚无分镜脚本"}
                </div>
              )
            ) : inspectorTab === "code" ? (
              detail.latest_sources && Object.keys(detail.latest_sources).length > 0 ? (
                <div>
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
                  <pre className="code-block">{detail.latest_sources[selectedCodeFile] || ""}</pre>
                </div>
              ) : (
                <div className="empty-state" style={{ padding: 20 }}>
                  审批脚本并渲染视频后可在此检视生成的源码
                </div>
              )
            ) : detail.latest_qc ? (
              <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
                <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                  <CheckCircle2 size={16} color="var(--green)" />
                  <strong>
                    {(detail.latest_qc as { passed?: boolean }).passed
                      ? "全部确定性媒体质检已通过"
                      : "存在质量告警"}
                  </strong>
                </div>
                <pre className="code-block">{JSON.stringify(detail.latest_qc, null, 2)}</pre>
              </div>
            ) : (
              <div className="empty-state" style={{ padding: 20 }}>
                视频渲染完成后将自动生成媒体质量报告
              </div>
            )}
          </div>
        </section>
      </div>

      {/* Publish to Showcase Modal (custom external title, tag, summary) */}
      {showPublishModal && detail && (
        <div className="modal-backdrop" onClick={() => setShowPublishModal(false)}>
          <div className="modal-card" style={{ maxWidth: 480 }} onClick={(e) => e.stopPropagation()}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
              <strong style={{ fontSize: 15.5 }}>展厅公开展示设置</strong>
              <button className="btn btn-ghost" onClick={() => setShowPublishModal(false)}>
                <X size={16} />
              </button>
            </div>
            <label className="form-label">
              展厅作品标题
              <input className="input" value={pubTitle} onChange={(e) => setPubTitle(e.target.value)} />
            </label>
            <label className="form-label">
              场景分类标签
              <select className="select" value={pubTag} onChange={(e) => setPubTag(e.target.value)}>
                {PUBLIC_TAGS.map((t) => (
                  <option key={t} value={t}>
                    {t}
                  </option>
                ))}
              </select>
            </label>
            <label className="form-label">
              对外作品简介（展示在官网展厅卡片与播放页）
              <textarea
                className="textarea"
                rows={3}
                placeholder="用 1~2 句精炼语言介绍该作品的亮点与主题..."
                value={pubSummary}
                onChange={(e) => setPubSummary(e.target.value)}
              />
            </label>
            <div style={{ display: "flex", justifyContent: "space-between", gap: 8, marginTop: 4 }}>
              {detail.project.published ? (
                <button
                  className="btn btn-danger"
                  disabled={pubSaving}
                  onClick={() => void handleSavePublish(false)}
                >
                  取消公开
                </button>
              ) : (
                <span />
              )}
              <div style={{ display: "flex", gap: 8 }}>
                <button className="btn" onClick={() => setShowPublishModal(false)}>
                  关闭
                </button>
                <button
                  className="btn btn-primary"
                  disabled={pubSaving}
                  onClick={() => void handleSavePublish(true)}
                >
                  <Globe size={14} />
                  {pubSaving ? "保存中..." : detail.project.published ? "保存展厅信息" : "确认发布到展厅"}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
