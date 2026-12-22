import React, { useState } from "react";
import { Lock, Play, Sparkles, X } from "lucide-react";
import type { ParadigmSpec, ShowcaseItem } from "../api";

interface Props {
  paradigms: ParadigmSpec[];
  items: ShowcaseItem[];
  authenticated: boolean;
  onOpenLogin: () => void;
  onEnterStudio: () => void;
}

function cleanSummary(raw: string): string {
  return raw
    .replace(/\[([^\]]+)\]\([^)]+\)/g, "")
    .replace(/[*`#]+/g, "")
    .replace(/\s*·\s*$/g, "")
    .replace(/\n+/g, " ")
    .replace(/\s{2,}/g, " ")
    .trim();
}

export const ShowcaseGallery: React.FC<Props> = ({
  paradigms,
  items,
  authenticated,
  onOpenLogin,
  onEnterStudio,
}) => {
  const [activeVideo, setActiveVideo] = useState<ShowcaseItem | null>(null);

  return (
    <div className="main-scroll">
      <section className="hero-card">
        <div className="hero-eyebrow">
          <Sparkles size={13} />
          AI 原生 · 多模态 · 可自进化视频制片系统
        </div>
        <h1 className="hero-title">Reelduct — AI Video Production &amp; Evolution OS</h1>
        <p className="hero-desc">
          面向 6 大视频制作范式设计的统一制片操作系统。v1 率先交付「范式 4：代码程序化视频」闭环：通过云端控制台远程指挥部署在 Apple M5 Pro Mac mini 算力节点上的 Agent 与 Codex CLI，自动编写 Remotion + React 场景、调用本地 MLX Qwen3-TTS 语音驱动帧长并用 FFmpeg 封装输出。
        </p>
        <div style={{ marginTop: 18, display: "flex", gap: 10 }}>
          {authenticated ? (
            <button className="btn btn-primary" onClick={onEnterStudio}>
              进入制片工作台
            </button>
          ) : (
            <button className="btn btn-primary" onClick={onOpenLogin}>
              <Lock size={14} />
              登录控制 Mac mini Agent 制片
            </button>
          )}
        </div>
      </section>

      <h2 style={{ fontSize: 16, margin: "0 0 12px" }}>6 大视频制作范式架构</h2>
      <div className="paradigm-grid">
        {paradigms.map((p) => (
          <div
            key={p.code}
            className={`paradigm-card ${p.status === "active" ? "is-active" : ""}`}
          >
            <div className="paradigm-card-head">
              <strong style={{ fontSize: 14 }}>
                {p.index}. {p.name}
              </strong>
              <span className={`badge ${p.status === "active" ? "badge-active" : ""}`}>
                {p.status === "active" ? "v1 已激活" : "架构扩展槽"}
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
              <strong>最适合：</strong>
              {p.best_for}
            </div>
          </div>
        ))}
      </div>

      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          marginBottom: 14,
        }}
      >
        <h2 style={{ fontSize: 16, margin: 0 }}>公开成片展厅</h2>
        <span style={{ fontSize: 12, color: "var(--muted)" }}>
          仅展示管理员手动公开的高清作品（只读脱敏）
        </span>
      </div>

      {items.length === 0 ? (
        <div className="empty-state">
          <p style={{ margin: "0 0 8px", fontSize: 14 }}>暂无已公开的成片作品</p>
          <p style={{ margin: 0, fontSize: 12.5 }}>
            管理员登录后，在制片台生成视频并开启「公开展厅」开关即可展示在此。
          </p>
        </div>
      ) : (
        <div className="showcase-grid">
          {items.map((item) => (
            <article
              key={item.id}
              className="video-card"
              onClick={() => setActiveVideo(item)}
            >
              <div className="video-thumb">
                {item.poster_url ? (
                  <img src={item.poster_url} alt={item.title} loading="lazy" />
                ) : (
                  <video src={item.video_url} muted preload="metadata" />
                )}
                <span className="video-duration">{item.duration_sec.toFixed(1)}s</span>
              </div>
              <div className="video-card-body">
                <div className="video-card-title">{item.title}</div>
                <div className="video-card-meta">
                  <span className="badge badge-accent">代码程序化视频</span>
                  {item.model_used && (
                    <span className="badge">
                      {item.cli_backend === "antigravity" ? "Antigravity" : "Codex"} · {item.model_used}
                    </span>
                  )}
                  <span>{item.aspect_ratio}</span>
                  <span>{item.voice}</span>
                  <span>v{item.version}</span>
                </div>
                {item.summary && (
                  <p
                    style={{
                      margin: "8px 0 0",
                      fontSize: 12,
                      color: "var(--muted)",
                      lineHeight: 1.5,
                    }}
                  >
                    {cleanSummary(item.summary).slice(0, 120)}
                  </p>
                )}
              </div>
            </article>
          ))}
        </div>
      )}

      {activeVideo && (
        <div className="modal-backdrop" onClick={() => setActiveVideo(null)}>
          <div
            className="modal-card"
            style={{ maxWidth: 880 }}
            onClick={(e) => e.stopPropagation()}
          >
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
              <div>
                <div style={{ fontWeight: 700, fontSize: 16 }}>{activeVideo.title}</div>
                <div style={{ fontSize: 12, color: "var(--muted)", marginTop: 2 }}>
                  {activeVideo.width}x{activeVideo.height} · {activeVideo.duration_sec.toFixed(1)}s · 音色{" "}
                  {activeVideo.voice} · v{activeVideo.version}
                </div>
              </div>
              <button className="btn btn-ghost" onClick={() => setActiveVideo(null)}>
                <X size={16} />
              </button>
            </div>
            <video
              src={activeVideo.video_url}
              poster={activeVideo.poster_url || undefined}
              controls
              autoPlay
              playsInline
              style={{ width: "100%", maxHeight: "65vh", borderRadius: 10, background: "#000" }}
            />
            {activeVideo.summary && (
              <div style={{ fontSize: 13, color: "var(--muted)", lineHeight: 1.6 }}>
                <Play size={12} style={{ marginRight: 6 }} />
                {cleanSummary(activeVideo.summary)}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
};
