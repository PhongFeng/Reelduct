import React from "react";
import { AbsoluteFill, interpolate, spring, useCurrentFrame, useVideoConfig } from "remotion";

export const FONT_SANS =
  "'PingFang SC', 'Hiragino Sans GB', 'Noto Sans CJK SC', -apple-system, BlinkMacSystemFont, sans-serif";
export const FONT_MONO = "'SF Mono', 'JetBrains Mono', Menlo, Monaco, Consolas, monospace";

export const StudioCanvas: React.FC<{
  bg?: string;
  accent?: string;
  secondary?: string;
  children: React.ReactNode;
}> = ({ bg = "#070b14", accent = "#38bdf8", secondary = "#10b981", children }) => {
  const frame = useCurrentFrame();
  const drift = Math.sin(frame * 0.02) * 35;

  return (
    <AbsoluteFill
      style={{
        backgroundColor: bg,
        color: "#f8fafc",
        fontFamily: FONT_SANS,
        overflow: "hidden",
      }}
    >
      {/* Subtle animated radial ambient lights */}
      <div
        style={{
          position: "absolute",
          width: 780,
          height: 780,
          borderRadius: "50%",
          background: `radial-gradient(circle, ${accent}28 0%, transparent 70%)`,
          top: -220 + drift,
          right: -180,
          filter: "blur(30px)",
        }}
      />
      <div
        style={{
          position: "absolute",
          width: 680,
          height: 680,
          borderRadius: "50%",
          background: `radial-gradient(circle, ${secondary}22 0%, transparent 70%)`,
          bottom: -240 - drift,
          left: -160,
          filter: "blur(30px)",
        }}
      />
      {/* Subtle architectural dot grid */}
      <div
        style={{
          position: "absolute",
          inset: 0,
          backgroundImage:
            "radial-gradient(rgba(255,255,255,0.06) 1px, transparent 1px)",
          backgroundSize: "36px 36px",
          opacity: 0.55,
        }}
      />
      <AbsoluteFill style={{ padding: "56px 72px 132px" }}>{children}</AbsoluteFill>
    </AbsoluteFill>
  );
};

export const SceneHeader: React.FC<{
  kicker?: string;
  title: string;
  accent?: string;
  sceneIndex?: number;
  totalScenes?: number;
}> = ({ kicker, title, accent = "#38bdf8", sceneIndex, totalScenes }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const enter = spring({ frame, fps, config: { damping: 18, stiffness: 160 } });
  const y = interpolate(enter, [0, 1], [24, 0]);
  const opacity = interpolate(enter, [0, 1], [0, 1]);

  return (
    <div style={{ opacity, transform: `translateY(${y}px)`, marginBottom: 32 }}>
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: 12 }}>
        <div
          style={{
            display: "inline-flex",
            alignItems: "center",
            gap: 10,
            padding: "6px 16px",
            borderRadius: 999,
            background: `${accent}1f`,
            border: `1px solid ${accent}55`,
            color: accent,
            fontSize: 22,
            fontWeight: 600,
          }}
        >
          <span>{kicker || "REELDUCT OS"}</span>
        </div>
        {sceneIndex !== undefined && totalScenes !== undefined && (
          <div style={{ fontFamily: FONT_MONO, fontSize: 22, color: "#94a3b8" }}>
            {String(sceneIndex + 1).padStart(2, "0")} / {String(totalScenes).padStart(2, "0")}
          </div>
        )}
      </div>
      <div style={{ fontSize: 56, fontWeight: 800, lineHeight: 1.18, letterSpacing: "-0.02em" }}>
        {title}
      </div>
    </div>
  );
};

export const SubtitleBar: React.FC<{
  text: string;
  accent?: string;
  progress: number;
}> = ({ text, accent = "#38bdf8", progress }) => {
  if (!text.trim()) return null;
  return (
    <div
      style={{
        position: "absolute",
        left: 64,
        right: 64,
        bottom: 34,
        display: "flex",
        flexDirection: "column",
        alignItems: "center",
        gap: 10,
      }}
    >
      <div
        style={{
          maxWidth: "92%",
          padding: "14px 28px",
          borderRadius: 16,
          background: "rgba(6, 10, 18, 0.84)",
          border: "1px solid rgba(255,255,255,0.14)",
          boxShadow: "0 12px 32px rgba(0,0,0,0.45)",
          fontSize: 30,
          lineHeight: 1.45,
          textAlign: "center",
          fontWeight: 500,
          color: "#f8fafc",
        }}
      >
        {text}
      </div>
      <div
        style={{
          width: "100%",
          height: 4,
          borderRadius: 999,
          background: "rgba(255,255,255,0.1)",
          overflow: "hidden",
        }}
      >
        <div
          style={{
            width: `${Math.max(2, Math.min(100, progress * 100))}%`,
            height: "100%",
            background: `linear-gradient(90deg, ${accent}, #10b981)`,
          }}
        />
      </div>
    </div>
  );
};

export const MetricGrid: React.FC<{
  items: Array<{ label: string; value: string; delta?: string }>;
  accent?: string;
}> = ({ items, accent = "#38bdf8" }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  return (
    <div style={{ display: "grid", gridTemplateColumns: `repeat(${Math.min(items.length, 3)}, 1fr)`, gap: 24 }}>
      {items.map((item, idx) => {
        const s = spring({ frame: Math.max(0, frame - idx * 6), fps, config: { damping: 16 } });
        return (
          <div
            key={item.label}
            style={{
              opacity: s,
              transform: `translateY(${interpolate(s, [0, 1], [28, 0])}px)`,
              background: "rgba(17, 24, 39, 0.82)",
              border: "1px solid rgba(255,255,255,0.12)",
              borderRadius: 20,
              padding: "28px 30px",
              display: "flex",
              flexDirection: "column",
              gap: 10,
            }}
          >
            <div style={{ fontSize: 22, color: "#94a3b8" }}>{item.label}</div>
            <div style={{ fontSize: 52, fontWeight: 800, color: accent, fontFamily: FONT_MONO }}>
              {item.value}
            </div>
            {item.delta && (
              <div style={{ fontSize: 20, color: "#34d399", fontWeight: 600 }}>{item.delta}</div>
            )}
          </div>
        );
      })}
    </div>
  );
};

export const ProgressBarChart: React.FC<{
  bars: Array<{ label: string; value: number; unit?: string; highlight?: boolean }>;
  accent?: string;
  secondary?: string;
}> = ({ bars, accent = "#38bdf8", secondary = "#10b981" }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const maxVal = Math.max(...bars.map((b) => b.value), 1);

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 20 }}>
      {bars.map((bar, idx) => {
        const grow = spring({ frame: Math.max(0, frame - idx * 7), fps, config: { damping: 18 } });
        const pct = (bar.value / maxVal) * 100 * grow;
        return (
          <div key={bar.label} style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            <div style={{ display: "flex", justifyContent: "space-between", fontSize: 24, fontWeight: 600 }}>
              <span>{bar.label}</span>
              <span style={{ fontFamily: FONT_MONO, color: bar.highlight ? secondary : accent }}>
                {Math.round(bar.value * grow)}
                {bar.unit || ""}
              </span>
            </div>
            <div
              style={{
                height: 22,
                borderRadius: 999,
                background: "rgba(255,255,255,0.08)",
                overflow: "hidden",
              }}
            >
              <div
                style={{
                  width: `${Math.max(2, pct)}%`,
                  height: "100%",
                  borderRadius: 999,
                  background: bar.highlight
                    ? `linear-gradient(90deg, ${accent}, ${secondary})`
                    : accent,
                }}
              />
            </div>
          </div>
        );
      })}
    </div>
  );
};

export const FlowDiagram: React.FC<{
  steps: string[];
  accent?: string;
}> = ({ steps, accent = "#38bdf8" }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  return (
    <div style={{ display: "flex", alignItems: "center", gap: 16, flexWrap: "wrap" }}>
      {steps.map((step, idx) => {
        const enter = spring({ frame: Math.max(0, frame - idx * 8), fps, config: { damping: 16 } });
        return (
          <React.Fragment key={step}>
            <div
              style={{
                opacity: enter,
                transform: `scale(${interpolate(enter, [0, 1], [0.9, 1])})`,
                padding: "22px 28px",
                borderRadius: 16,
                background: "rgba(17, 24, 39, 0.88)",
                border: `1.5px solid ${accent}66`,
                fontSize: 26,
                fontWeight: 700,
              }}
            >
              <span style={{ color: accent, fontFamily: FONT_MONO, marginRight: 10 }}>
                0{idx + 1}
              </span>
              {step}
            </div>
            {idx < steps.length - 1 && (
              <div style={{ fontSize: 30, color: accent, opacity: enter }}>→</div>
            )}
          </React.Fragment>
        );
      })}
    </div>
  );
};

export const CodeWindow: React.FC<{ title?: string; content: string }> = ({
  title = "Video.tsx",
  content,
}) => {
  const frame = useCurrentFrame();
  const visibleChars = Math.min(content.length, Math.floor(frame * 4.5) + 24);
  return (
    <div
      style={{
        background: "#050811",
        border: "1px solid rgba(255,255,255,0.14)",
        borderRadius: 16,
        overflow: "hidden",
      }}
    >
      <div
        style={{
          padding: "12px 18px",
          background: "rgba(255,255,255,0.04)",
          borderBottom: "1px solid rgba(255,255,255,0.08)",
          fontFamily: FONT_MONO,
          fontSize: 18,
          color: "#94a3b8",
        }}
      >
        {title}
      </div>
      <pre
        style={{
          margin: 0,
          padding: "20px 24px",
          fontFamily: FONT_MONO,
          fontSize: 22,
          lineHeight: 1.55,
          color: "#bae6fd",
          whiteSpace: "pre-wrap",
        }}
      >
        {content.slice(0, visibleChars)}
      </pre>
    </div>
  );
};
