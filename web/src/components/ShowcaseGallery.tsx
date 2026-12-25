import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowRight,
  Check,
  CheckCircle2,
  Code2,
  FileText,
  Layers,
  Play,
  RefreshCw,
  Share2,
  Sparkles,
  X,
} from "lucide-react";
import type { ParadigmSpec, ShowcaseItem } from "../api";

interface Props {
  isActive?: boolean;
  paradigms: ParadigmSpec[];
  items: ShowcaseItem[];
  authenticated: boolean;
  onEnterStudio: () => void;
  onSelectParadigm: (code: string) => void;
}

function formatSizeMb(bytes?: number | null): string {
  if (!bytes || bytes <= 0) return "";
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function cleanSummary(raw: string): string {
  return raw
    .replace(/\[([^\]]+)\]\([^)]+\)/g, "")
    .replace(/[*`#]+/g, "")
    .replace(/构建退出码为\s*0[。.,，]?/g, "")
    .replace(/质检通过[。.,，]?/g, "")
    .replace(/\s*·\s*$/g, "")
    .replace(/\n+/g, " ")
    .replace(/\s{2,}/g, " ")
    .trim();
}

const CORE_VALUES = [
  {
    icon: Code2,
    title: "帧级精确 · 零幻觉表达",
    desc: "文字、数据图表、产品界面与结构示意图由代码精确渲染，告别端到端生成常见的错字、畸变与不可控抽卡。",
  },
  {
    icon: FileText,
    title: "脚本先行 · 创作者掌舵",
    desc: "先规划分镜与口语脚本，经导演审阅、修改并锁定后再合成配音与画面，把每一步叙事决策留在人手中。",
  },
  {
    icon: RefreshCw,
    title: "对话迭代 · 资产可复用",
    desc: "像修改代码一样用自然语言精准微调色彩、图表与镜头，未改动的语音与分镜结构自动复用，大幅压缩返工成本。",
  },
  {
    icon: Layers,
    title: "多范式融合 · 持续自进化",
    desc: "面向五大视频生产范式统一演进，并持续沉淀视觉规范、节奏偏好与工程经验，让每一条新作都更懂你的审美。",
  },
];

const WORKFLOW_STEPS = [
  {
    step: "01",
    title: "提出创作意图",
    desc: "输入主题、核心观点或业务数据，无需预设僵硬时长，由内容密度自然决定叙事篇幅。",
  },
  {
    step: "02",
    title: "审阅与打磨脚本",
    desc: "AI 极速输出结构化分镜与口语旁白，支持对话追改与页内逐字编辑，确认满意再一键审批。",
  },
  {
    step: "03",
    title: "精准成片与持续迭代",
    desc: "依据已审批脚本合成自然语音并驱动精准帧长，输出高清可播成片，并支持随时局部再微调。",
  },
];

export const ShowcaseGallery: React.FC<Props> = React.memo(({
  isActive = true,
  paradigms,
  items,
  authenticated,
  onEnterStudio,
  onSelectParadigm,
}) => {
  const [activeVideo, setActiveVideo] = useState<ShowcaseItem | null>(null);
  const [videoQuality, setVideoQuality] = useState<"web" | "original">("web");
  const modalVideoRef = useRef<HTMLVideoElement | null>(null);
  const pendingResumeRef = useRef<{ time: number; shouldPlay: boolean } | null>(null);
  const [ratioFilter, setRatioFilter] = useState<string>("all");
  const [showScriptInModal, setShowScriptInModal] = useState(false);
  const [copiedId, setCopiedId] = useState<string | null>(null);

  useEffect(() => {
    if (!isActive && modalVideoRef.current && !modalVideoRef.current.paused) {
      modalVideoRef.current.pause();
    }
  }, [isActive]);

  const openVideoModal = (item: ShowcaseItem) => {
    setShowScriptInModal(false);
    setVideoQuality("web");
    pendingResumeRef.current = null;
    setActiveVideo(item);
  };

  const handleToggleQuality = (next: "web" | "original") => {
    if (next === videoQuality) return;
    const v = modalVideoRef.current;
    if (v) {
      pendingResumeRef.current = { time: v.currentTime || 0, shouldPlay: !v.paused };
    }
    setVideoQuality(next);
  };

  const activeModalSrc = activeVideo
    ? videoQuality === "original" || !activeVideo.has_web_stream
      ? activeVideo.video_url
      : activeVideo.play_url || activeVideo.video_url
    : "";

  // Deep-link support: /?video=<project_id> opens the showcase video directly
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const vid = params.get("video");
    if (vid && items.length > 0) {
      const found = items.find((i) => i.id === vid);
      if (found) setActiveVideo(found);
    }
  }, [items]);

  const featured = items[0] || null;

  const filteredItems = useMemo(() => {
    if (ratioFilter === "all") return items;
    return items.filter((i) => i.aspect_ratio === ratioFilter);
  }, [items, ratioFilter]);

  const handleCopyShare = async (item: ShowcaseItem) => {
    const shareUrl = `${window.location.origin}/?video=${encodeURIComponent(item.id)}`;
    try {
      await navigator.clipboard.writeText(shareUrl);
      setCopiedId(item.id);
      window.setTimeout(() => setCopiedId(null), 2000);
    } catch {
      window.prompt("复制作品分享链接：", shareUrl);
    }
  };

  return (
    <div className="main-scroll">
      <div className="container">
        {/* 1. Editorial Split Hero — Output First */}
        <section className="hero-split">
          <div className="hero-left">
            <div className="hero-eyebrow">
              <Sparkles size={13} />
              AI 原生 · 多模态 · 可自进化视频制片系统
            </div>
            <h1 className="hero-title">
              用代码与多模态智能，
              <br />
              <span className="hero-gradient-text">重新定义视频生产</span>
            </h1>
            <p className="hero-desc">
              Reelduct 是面向真实交付打造的新一代视频制片操作系统。现已全线激活「代码程序化视频」「原生多模态生成」「MCP / Agent 编排 (Blender 5.3)」「视频编辑/增强」与「数字人/驱动生成 (Google GNM v4 + Blender 5.3)」五大引擎，让脚本先审后拍、资产长期复用、成片持续进化。
            </p>
            <div className="hero-actions">
              <a href="#showcase" className="btn btn-primary btn-lg">
                <Play size={15} />
                浏览精选成片
              </a>
              <a href="#values" className="btn btn-lg">
                了解产品理念
                <ArrowRight size={15} />
              </a>
              {authenticated && (
                <button className="btn btn-lg" onClick={onEnterStudio}>
                  进入制片台
                </button>
              )}
            </div>
          </div>

          <div className="hero-right">
            {featured ? (
              <div
                className="featured-reel"
                role="button"
                tabIndex={0}
                onClick={() => openVideoModal(featured)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    openVideoModal(featured);
                  }
                }}
              >
                <div className="featured-media">
                  {featured.poster_url ? (
                    <img src={featured.poster_url} alt={featured.title} decoding="async" />
                  ) : (
                    <video src={featured.play_url || featured.video_url} muted preload="none" />
                  )}
                  <div className="play-overlay">
                    <span className="play-circle">
                      <Play size={22} fill="currentColor" />
                    </span>
                  </div>
                  <span className="featured-badge">精选成片</span>
                  <span className="video-duration">{featured.duration_sec.toFixed(1)}s</span>
                </div>
                <div className="featured-foot">
                  <div>
                    <div className="featured-title">{featured.title}</div>
                    <div className="featured-meta">
                      <span>{featured.tag || "产品演示"}</span>
                      <span>·</span>
                      <span>
                        {featured.width}×{featured.height}
                      </span>
                      <span>·</span>
                      <span>{featured.aspect_ratio}</span>
                    </div>
                  </div>
                  <span className="badge badge-accent">点击播放</span>
                </div>
              </div>
            ) : (
              <div className="featured-placeholder">
                <img src="/mark.svg" alt="Reelduct" width={48} height={48} />
                <strong>Reelduct Studio</strong>
                <span>帧级精确 · 脚本先行 · 持续进化</span>
              </div>
            )}
          </div>
        </section>

        {/* 2. Featured Showcase Gallery */}
        <section id="showcase" className="section-block">
          <div className="section-head">
            <div>
              <h2 className="section-title">精选成片展厅</h2>
              <p className="section-sub">每一条成片均由 Reelduct 端到端自动制作、语音同步与高清封装</p>
            </div>
            <div className="filter-pills">
              {[
                { key: "all", label: "全部作品" },
                { key: "16:9", label: "横屏 16:9" },
                { key: "9:16", label: "竖屏 9:16" },
                { key: "3:4", label: "图文 3:4" },
              ].map((f) => (
                <button
                  key={f.key}
                  className={`filter-pill ${ratioFilter === f.key ? "active" : ""}`}
                  onClick={() => setRatioFilter(f.key)}
                >
                  {f.label}
                </button>
              ))}
            </div>
          </div>

          {filteredItems.length === 0 ? (
            <div className="empty-state">
              <p style={{ margin: "0 0 6px", fontSize: 14.5, fontWeight: 600, color: "var(--text)" }}>
                该画幅下暂无公开作品
              </p>
              <p style={{ margin: 0, fontSize: 13 }}>精选作品持续更新中，欢迎切换画幅查看全部成片。</p>
            </div>
          ) : (
            <div className="showcase-grid">
              {filteredItems.map((item) => (
                <article
                  key={item.id}
                  className="video-card"
                  onClick={() => openVideoModal(item)}
                >
                  <div className="video-thumb">
                    {item.poster_url ? (
                      <img src={item.poster_url} alt={item.title} loading="lazy" decoding="async" />
                    ) : (
                      <video src={item.play_url || item.video_url} muted preload="none" />
                    )}
                    <div className="play-overlay">
                      <span className="play-circle play-circle-sm">
                        <Play size={18} fill="currentColor" />
                      </span>
                    </div>
                    <span className="video-duration">{item.duration_sec.toFixed(1)}s</span>
                  </div>
                  <div className="video-card-body">
                    <div className="video-card-title">{item.title}</div>
                    <div className="video-card-meta">
                      <span className="badge badge-accent">{item.tag || "代码程序化视频"}</span>
                      <span>{item.aspect_ratio}</span>
                      <span>
                        {item.width}×{item.height}
                      </span>
                    </div>
                    {item.summary && (
                      <p className="video-card-summary">{cleanSummary(item.summary).slice(0, 110)}</p>
                    )}
                  </div>
                </article>
              ))}
            </div>
          )}
        </section>

        {/* 3. Core Values */}
        <section id="values" className="section-block">
          <div className="section-head">
            <div>
              <h2 className="section-title">为什么是 Reelduct</h2>
              <p className="section-sub">我们追求的不是不可控的随机抽卡，而是可交付、可复现、可持续进化的视频生产力</p>
            </div>
          </div>
          <div className="values-grid">
            {CORE_VALUES.map((v) => {
              const Icon = v.icon;
              return (
                <div key={v.title} className="value-card">
                  <div className="value-icon">
                    <Icon size={20} />
                  </div>
                  <h3 className="value-title">{v.title}</h3>
                  <p className="value-desc">{v.desc}</p>
                </div>
              );
            })}
          </div>
        </section>

        {/* 4. 3-Step Workflow */}
        <section className="section-block">
          <div className="workflow-strip">
            <div className="workflow-head">
              <h2 className="section-title" style={{ margin: 0 }}>
                透明可控的三步制片流程
              </h2>
              <p className="section-sub" style={{ margin: "6px 0 0" }}>
                脚本与画面解耦审批，让每一次渲染都建立在满意的叙事基础之上
              </p>
            </div>
            <div className="workflow-grid">
              {WORKFLOW_STEPS.map((s) => (
                <div key={s.step} className="workflow-item">
                  <span className="workflow-num">{s.step}</span>
                  <strong>{s.title}</strong>
                  <p>{s.desc}</p>
                </div>
              ))}
            </div>
          </div>
        </section>

        {/* 5. Five Video Production Paradigms (no numbers, active paradigms first) */}
        <section id="paradigms" className="section-block">
          <div className="section-head">
            <div>
              <h2 className="section-title">五大视频制作范式架构</h2>
              <p className="section-sub">
                五大视频生产范式全线激活：涵盖代码程序化、原生多模态、Blender 3D Agent 编排、本地视频后期增强与 GNM 3D 可复用数字人
              </p>
            </div>
          </div>
          <div className="paradigm-grid">
            {paradigms.map((p) => (
              <div
                key={p.code}
                className={`paradigm-card ${p.status === "active" ? "is-active" : ""}`}
                onClick={() => onSelectParadigm(p.code)}
                role="button"
                tabIndex={0}
                onKeyDown={(e) => {
                  if (e.key === "Enter") onSelectParadigm(p.code);
                }}
              >
                <div className="paradigm-card-head">
                  <strong style={{ fontSize: 15 }}>{p.name}</strong>
                  <span className={`badge ${p.status === "active" ? "badge-active" : ""}`}>
                    {p.status === "active" ? "已上线" : "演进中"}
                  </span>
                </div>
                <div className="kv-line">
                  <strong>层级 / 角色：</strong>
                  {p.layer} · {p.llm_role}
                </div>
                <div className="kv-line">
                  <strong>画面来源：</strong>
                  {p.pixel_source}
                </div>
                <div className="kv-line">
                  <strong>核心优势：</strong>
                  {p.strengths}
                </div>
                <div className="kv-line">
                  <strong>适用场景：</strong>
                  {p.best_for}
                </div>
              </div>
            ))}
          </div>
        </section>

        {/* Footer */}
        <footer className="site-footer">
          <div className="brand">
            <img src="/mark.svg" alt="Reelduct" className="brand-mark-img" style={{ width: 22, height: 22 }} />
            <span className="brand-title" style={{ fontSize: 14 }}>
              Reelduct
            </span>
            <span className="brand-sub">AI Video Production &amp; Evolution OS</span>
          </div>
          <div className="footer-right">
            <span>帧级精确 · 脚本先行 · 持续进化</span>
          </div>
        </footer>
      </div>

      {/* Responsive Video Player Modal */}
      {activeVideo && (
        <div className="modal-backdrop" onClick={() => setActiveVideo(null)}>
          <div className="modal-card modal-video" onClick={(e) => e.stopPropagation()}>
            <div className="modal-video-head">
              <div>
                <div style={{ fontWeight: 700, fontSize: 16 }}>{activeVideo.title}</div>
                <div style={{ fontSize: 12, color: "var(--muted)", marginTop: 3 }}>
                  {activeVideo.tag || "代码程序化视频"} · {activeVideo.width}×{activeVideo.height} ·{" "}
                  {activeVideo.duration_sec.toFixed(1)}s
                </div>
              </div>
              <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                <button
                  className="btn"
                  style={{ padding: "5px 10px", fontSize: 12 }}
                  onClick={() => void handleCopyShare(activeVideo)}
                >
                  {copiedId === activeVideo.id ? <Check size={13} /> : <Share2 size={13} />}
                  {copiedId === activeVideo.id ? "已复制链接" : "分享"}
                </button>
                <button className="btn btn-ghost" onClick={() => setActiveVideo(null)}>
                  <X size={16} />
                </button>
              </div>
            </div>

            <video
              ref={modalVideoRef}
              key={activeModalSrc}
              src={activeModalSrc}
              poster={activeVideo.poster_url || undefined}
              controls
              autoPlay
              preload="auto"
              playsInline
              onLoadedMetadata={() => {
                const pending = pendingResumeRef.current;
                const v = modalVideoRef.current;
                if (pending && v) {
                  pendingResumeRef.current = null;
                  if (pending.time > 0 && pending.time < (v.duration || Infinity)) {
                    v.currentTime = pending.time;
                  }
                  if (pending.shouldPlay) {
                    void v.play().catch(() => {});
                  }
                }
              }}
              style={{ width: "100%", maxHeight: "62vh", borderRadius: 10, background: "#000" }}
            />

            {activeVideo.has_web_stream && (
              <div className="player-quality-bar">
                <span style={{ fontSize: 12, color: "var(--muted)" }}>播放画质：</span>
                <div className="quality-toggle">
                  <button
                    type="button"
                    className={`quality-pill ${videoQuality === "web" ? "active" : ""}`}
                    onClick={() => handleToggleQuality("web")}
                  >
                    流畅 720p{activeVideo.web_file_size_bytes ? ` (${formatSizeMb(activeVideo.web_file_size_bytes)})` : ""}
                  </button>
                  <button
                    type="button"
                    className={`quality-pill ${videoQuality === "original" ? "active" : ""}`}
                    onClick={() => handleToggleQuality("original")}
                  >
                    原画{activeVideo.file_size_bytes ? ` (${formatSizeMb(activeVideo.file_size_bytes)})` : ""}
                  </button>
                </div>
              </div>
            )}

            {activeVideo.summary && (
              <div style={{ fontSize: 13.5, color: "var(--text)", lineHeight: 1.6 }}>
                {cleanSummary(activeVideo.summary)}
              </div>
            )}

            {activeVideo.scenes && activeVideo.scenes.length > 0 && (
              <div>
                <button
                  className="btn"
                  style={{ fontSize: 12, padding: "5px 10px" }}
                  onClick={() => setShowScriptInModal((v) => !v)}
                >
                  <FileText size={13} />
                  {showScriptInModal ? "收起分镜脚本" : `查看分镜脚本 (${activeVideo.scenes.length} 幕)`}
                </button>
                {showScriptInModal && (
                  <div className="modal-script-list">
                    {activeVideo.scenes.map((sc, i) => (
                      <div key={i} className="modal-script-item">
                        <div style={{ display: "flex", alignItems: "center", gap: 6, marginBottom: 4 }}>
                          <CheckCircle2 size={13} color="var(--green)" />
                          <strong style={{ fontSize: 12.5 }}>
                            第 {i + 1} 幕 · {sc.title}
                          </strong>
                        </div>
                        <div style={{ fontSize: 12.5, color: "var(--muted)", lineHeight: 1.55 }}>
                          {sc.narration}
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
});
