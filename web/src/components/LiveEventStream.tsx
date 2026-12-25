import React, { useEffect, useRef } from "react";
import { Square } from "lucide-react";
import type { RunEvent, RunRecord } from "../api";

interface Props {
  run: RunRecord;
  events: RunEvent[];
  onCancel: (runId: string) => void;
}

const STAGE_LABEL: Record<string, string> = {
  queued: "排队中",
  preparing: "准备工作区",
  downloading: "下载源视频",
  analyzing: "原片体检与多模态分析",
  scripting: "脚本 / 蓝图策划",
  avatar: "数字人构建与装扮",
  aligning: "中文语音音素强对齐",
  baking: "表演时间轴烘焙与验收",
  editing: "本地视频编辑与增强",
  concept: "概念参考图定妆",
  modeling: "3D 场景与角色建模",
  rigging: "骨骼绑定",
  animation: "关键帧动画与自检",
  codex: "导演 Agent 执行中",
  tts: "Qwen3-TTS 语音合成",
  rendering: "渲染与成片封装",
  qc: "确定性质量门禁",
  uploading: "上传成片",
  done: "已完成",
  failed: "失败",
  cancelled: "已中止",
};

function formatBackendLabel(cliBackend?: string): string {
  if (cliBackend === "antigravity") return "Antigravity CLI";
  if (cliBackend === "qoder") return "Qoder CN CLI";
  if (cliBackend === "direct_api") return "API Key 直连";
  if (cliBackend && cliBackend !== "codex") return cliBackend;
  return "Codex CLI";
}

export const LiveEventStream: React.FC<Props> = React.memo(({ run, events, onCancel }) => {
  const listRef = useRef<HTMLDivElement | null>(null);
  const active = run.status === "queued" || run.status === "running";
  const pct = Math.max(2, Math.min(100, Math.round((run.progress || 0) * 100)));

  useEffect(() => {
    if (listRef.current) {
      listRef.current.scrollTop = listRef.current.scrollHeight;
    }
  }, [events.length]);

  return (
    <div className="stream-box">
      <div className="stream-head">
        <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
          <span
            className={`dot ${
              active
                ? "dot-amber"
                : run.status === "succeeded"
                ? "dot-green"
                : "dot-red"
            }`}
          />
          <strong>{STAGE_LABEL[run.stage] || run.stage}</strong>
          <span className="badge badge-accent">
            {formatBackendLabel(run.cli_backend)}
            {run.model_used ? ` · ${run.model_used}` : ""}
          </span>
          <span style={{ color: "var(--muted)", fontFamily: "var(--mono)" }}>{pct}%</span>
        </div>
        {active && (
          <button className="btn btn-danger" style={{ padding: "4px 9px" }} onClick={() => onCancel(run.id)}>
            <Square size={12} />
            中止任务
          </button>
        )}
      </div>

      <div className="progress-track">
        <div className="progress-fill" style={{ width: `${pct}%` }} />
      </div>

      <div className="stream-list" ref={listRef}>
        {events.length === 0 ? (
          <div style={{ color: "var(--muted)" }}>等待算力节点回报事件...</div>
        ) : (
          events.map((ev) => (
            <div className="stream-row" key={`${ev.run_id}-${ev.seq}`}>
              <span className={`stream-tag ${ev.kind === "error" ? "error" : ""}`}>
                {ev.kind}
              </span>
              <div className="stream-detail">
                {ev.title && <strong style={{ color: "var(--text)", marginRight: 6 }}>{ev.title}</strong>}
                {ev.detail}
              </div>
            </div>
          ))
        )}
      </div>
    </div>
  );
});
