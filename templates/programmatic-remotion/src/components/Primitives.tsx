import React from "react";
import { AbsoluteFill, interpolate, spring, useCurrentFrame, useVideoConfig } from "remotion";
import type { StoryboardTheme } from "../types";

export const FONT_SANS =
  "'PingFang SC', 'Hiragino Sans GB', 'Noto Sans CJK SC', -apple-system, BlinkMacSystemFont, sans-serif";
export const FONT_MONO = "'SF Mono', 'JetBrains Mono', Menlo, Monaco, Consolas, monospace";

export interface ResolvedTheme {
  bg: string;
  surface: string;
  accent: string;
  secondary: string;
  text: string;
  muted: string;
  border: string;
  dotColor: string;
  barTrack: string;
  subtitleBg: string;
  subtitleBorder: string;
  subtitleText: string;
  cardShadow: string;
  isLight: boolean;
}

export function isLightHex(hex?: string): boolean {
  if (!hex || typeof hex !== "string") return true;
  const cleaned = hex.trim().replace(/^#/, "");
  let r = 248;
  let g = 250;
  let b = 252;
  if (cleaned.length === 3) {
    r = parseInt(cleaned[0] + cleaned[0], 16);
    g = parseInt(cleaned[1] + cleaned[1], 16);
    b = parseInt(cleaned[2] + cleaned[2], 16);
  } else if (cleaned.length >= 6) {
    r = parseInt(cleaned.slice(0, 2), 16);
    g = parseInt(cleaned.slice(2, 4), 16);
    b = parseInt(cleaned.slice(4, 6), 16);
  } else {
    return true;
  }
  if (!Number.isFinite(r) || !Number.isFinite(g) || !Number.isFinite(b)) return true;
  const luminance = (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255;
  return luminance > 0.55;
}

export function resolveTheme(theme?: StoryboardTheme): ResolvedTheme {
  const bg = theme?.bg || "#f8fafc";
  const isLight = isLightHex(bg);
  const accent = theme?.accent || (isLight ? "#5348eb" : "#38bdf8");
  const secondary = theme?.secondary || (isLight ? "#0ea5e9" : "#10b981");

  if (isLight) {
    return {
      bg,
      surface: theme?.surface || "rgba(255, 255, 255, 0.92)",
      accent,
      secondary,
      text: theme?.text || "#0f172a",
      muted: theme?.muted || "#475569",
      border: "rgba(15, 23, 42, 0.10)",
      dotColor: "rgba(15, 23, 42, 0.065)",
      barTrack: "rgba(15, 23, 42, 0.08)",
      subtitleBg: "rgba(255, 255, 255, 0.94)",
      subtitleBorder: "rgba(15, 23, 42, 0.12)",
      subtitleText: "#0f172a",
      cardShadow: "0 14px 36px rgba(15, 23, 42, 0.08)",
      isLight: true,
    };
  }

  return {
    bg,
    surface: theme?.surface || "rgba(17, 24, 39, 0.84)",
    accent,
    secondary,
    text: theme?.text || "#f8fafc",
    muted: theme?.muted || "#94a3b8",
    border: "rgba(255, 255, 255, 0.12)",
    dotColor: "rgba(255, 255, 255, 0.06)",
    barTrack: "rgba(255, 255, 255, 0.08)",
    subtitleBg: "rgba(6, 10, 18, 0.84)",
    subtitleBorder: "rgba(255, 255, 255, 0.14)",
    subtitleText: "#f8fafc",
    cardShadow: "0 12px 32px rgba(0, 0, 0, 0.45)",
    isLight: false,
  };
}

export const StudioCanvas: React.FC<{
  bg?: string;
  accent?: string;
  secondary?: string;
  theme?: StoryboardTheme;
  children: React.ReactNode;
}> = ({ bg, accent, secondary, theme, children }) => {
  const frame = useCurrentFrame();
  const drift = Math.sin(frame * 0.02) * 35;
  const resolved = resolveTheme({
    ...theme,
    bg: bg || theme?.bg,
    accent: accent || theme?.accent,
    secondary: secondary || theme?.secondary,
  });

  return (
    <AbsoluteFill
      style={{
        backgroundColor: resolved.bg,
        color: resolved.text,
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
          background: `radial-gradient(circle, ${resolved.accent}${resolved.isLight ? "1a" : "28"} 0%, transparent 70%)`,
          top: -220 + drift,
          right: -180,
          filter: "blur(36px)",
        }}
      />
      <div
        style={{
          position: "absolute",
          width: 680,
          height: 680,
          borderRadius: "50%",
          background: `radial-gradient(circle, ${resolved.secondary}${resolved.isLight ? "16" : "22"} 0%, transparent 70%)`,
          bottom: -240 - drift,
          left: -160,
          filter: "blur(36px)",
        }}
      />
      {/* Subtle architectural dot grid */}
      <div
        style={{
          position: "absolute",
          inset: 0,
          backgroundImage: `radial-gradient(${resolved.dotColor} 1px, transparent 1px)`,
          backgroundSize: "36px 36px",
          opacity: resolved.isLight ? 0.8 : 0.55,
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
  theme?: StoryboardTheme;
  sceneIndex?: number;
  totalScenes?: number;
}> = ({ kicker, title, accent, theme, sceneIndex, totalScenes }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const enter = spring({ frame, fps, config: { damping: 18, stiffness: 160 } });
  const y = interpolate(enter, [0, 1], [24, 0]);
  const opacity = interpolate(enter, [0, 1], [0, 1]);
  const resolved = resolveTheme({ ...theme, accent: accent || theme?.accent });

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
            background: `${resolved.accent}${resolved.isLight ? "14" : "1f"}`,
            border: `1px solid ${resolved.accent}${resolved.isLight ? "3d" : "55"}`,
            color: resolved.accent,
            fontSize: 22,
            fontWeight: 600,
          }}
        >
          <span>{kicker || "REELDUCT"}</span>
        </div>
        {sceneIndex !== undefined && totalScenes !== undefined && (
          <div style={{ fontFamily: FONT_MONO, fontSize: 22, color: resolved.muted }}>
            {String(sceneIndex + 1).padStart(2, "0")} / {String(totalScenes).padStart(2, "0")}
          </div>
        )}
      </div>
      <div
        style={{
          fontSize: 56,
          fontWeight: 800,
          lineHeight: 1.18,
          letterSpacing: "-0.02em",
          color: resolved.text,
        }}
      >
        {title}
      </div>
    </div>
  );
};

export const SubtitleBar: React.FC<{
  text: string;
  accent?: string;
  theme?: StoryboardTheme;
  progress: number;
}> = ({ text, accent, theme, progress }) => {
  if (!text.trim()) return null;
  const resolved = resolveTheme({ ...theme, accent: accent || theme?.accent });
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
          background: resolved.subtitleBg,
          border: `1px solid ${resolved.subtitleBorder}`,
          boxShadow: resolved.cardShadow,
          fontSize: 30,
          lineHeight: 1.45,
          textAlign: "center",
          fontWeight: 500,
          color: resolved.subtitleText,
        }}
      >
        {text}
      </div>
      <div
        style={{
          width: "100%",
          height: 4,
          borderRadius: 999,
          background: resolved.barTrack,
          overflow: "hidden",
        }}
      >
        <div
          style={{
            width: `${Math.max(2, Math.min(100, progress * 100))}%`,
            height: "100%",
            background: `linear-gradient(90deg, ${resolved.accent}, ${resolved.secondary})`,
          }}
        />
      </div>
    </div>
  );
};

export const MetricGrid: React.FC<{
  items: Array<{ label: string; value: string; delta?: string }>;
  accent?: string;
  theme?: StoryboardTheme;
}> = ({ items, accent, theme }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const resolved = resolveTheme({ ...theme, accent: accent || theme?.accent });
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
              background: resolved.surface,
              border: `1px solid ${resolved.border}`,
              boxShadow: resolved.isLight ? resolved.cardShadow : "none",
              borderRadius: 20,
              padding: "28px 30px",
              display: "flex",
              flexDirection: "column",
              gap: 10,
            }}
          >
            <div style={{ fontSize: 22, color: resolved.muted }}>{item.label}</div>
            <div style={{ fontSize: 52, fontWeight: 800, color: resolved.accent, fontFamily: FONT_MONO }}>
              {item.value}
            </div>
            {item.delta && (
              <div style={{ fontSize: 20, color: resolved.isLight ? "#059669" : "#34d399", fontWeight: 600 }}>
                {item.delta}
              </div>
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
  theme?: StoryboardTheme;
}> = ({ bars, accent, secondary, theme }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const maxVal = Math.max(...bars.map((b) => b.value), 1);
  const resolved = resolveTheme({
    ...theme,
    accent: accent || theme?.accent,
    secondary: secondary || theme?.secondary,
  });

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 20 }}>
      {bars.map((bar, idx) => {
        const grow = spring({ frame: Math.max(0, frame - idx * 7), fps, config: { damping: 18 } });
        const pct = (bar.value / maxVal) * 100 * grow;
        return (
          <div key={bar.label} style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            <div
              style={{
                display: "flex",
                justifyContent: "space-between",
                fontSize: 24,
                fontWeight: 600,
                color: resolved.text,
              }}
            >
              <span>{bar.label}</span>
              <span style={{ fontFamily: FONT_MONO, color: bar.highlight ? resolved.secondary : resolved.accent }}>
                {Math.round(bar.value * grow)}
                {bar.unit || ""}
              </span>
            </div>
            <div
              style={{
                height: 22,
                borderRadius: 999,
                background: resolved.barTrack,
                overflow: "hidden",
              }}
            >
              <div
                style={{
                  width: `${Math.max(2, pct)}%`,
                  height: "100%",
                  borderRadius: 999,
                  background: bar.highlight
                    ? `linear-gradient(90deg, ${resolved.accent}, ${resolved.secondary})`
                    : resolved.accent,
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
  theme?: StoryboardTheme;
}> = ({ steps, accent, theme }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const resolved = resolveTheme({ ...theme, accent: accent || theme?.accent });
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
                background: resolved.surface,
                border: `1.5px solid ${resolved.accent}${resolved.isLight ? "44" : "66"}`,
                boxShadow: resolved.isLight ? resolved.cardShadow : "none",
                color: resolved.text,
                fontSize: 26,
                fontWeight: 700,
              }}
            >
              <span style={{ color: resolved.accent, fontFamily: FONT_MONO, marginRight: 10 }}>
                0{idx + 1}
              </span>
              {step}
            </div>
            {idx < steps.length - 1 && (
              <div style={{ fontSize: 30, color: resolved.accent, opacity: enter }}>→</div>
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
        background: "#0f172a",
        border: "1px solid rgba(15, 23, 42, 0.22)",
        boxShadow: "0 18px 40px rgba(15, 23, 42, 0.16)",
        borderRadius: 16,
        overflow: "hidden",
      }}
    >
      <div
        style={{
          padding: "12px 18px",
          background: "rgba(255,255,255,0.05)",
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
