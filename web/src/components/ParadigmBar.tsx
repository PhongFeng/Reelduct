import React from "react";
import { Cpu, Film, Lock, LogOut, Sparkles } from "lucide-react";
import type { AuthState, ComputeNode, ParadigmSpec } from "../api";

interface Props {
  paradigms: ParadigmSpec[];
  selectedParadigm: string;
  onSelectParadigm: (code: string) => void;
  auth: AuthState;
  viewMode: "studio" | "showcase";
  onChangeView: (mode: "studio" | "showcase") => void;
  nodes: ComputeNode[];
  onlineCountFallback: number;
  onOpenLogin: () => void;
  onLogout: () => void;
  onOpenNodeDrawer: () => void;
}

export const ParadigmBar: React.FC<Props> = ({
  paradigms,
  selectedParadigm,
  onSelectParadigm,
  auth,
  viewMode,
  onChangeView,
  nodes,
  onlineCountFallback,
  onOpenLogin,
  onLogout,
  onOpenNodeDrawer,
}) => {
  const primaryNode = nodes.find((n) => n.online) || nodes[0];
  const onlineCount = auth.authenticated
    ? nodes.filter((n) => n.online).length
    : onlineCountFallback;

  return (
    <header className="topbar">
      <div className="brand">
        <img src="/mark.svg" alt="Reelduct" className="brand-mark-img" />
        <div>
          <span className="brand-title">REELDUCT</span>
          <span className="brand-sub">AI Video Production OS</span>
        </div>
      </div>

      <nav className="paradigm-strip" aria-label="6 大视频制作范式">
        {paradigms.map((p) => {
          const isEngineActive = p.status === "active";
          const isSelected = selectedParadigm === p.code;
          return (
            <button
              key={p.code}
              className={`paradigm-pill ${isEngineActive ? "active-engine" : ""} ${
                isSelected ? "selected" : ""
              }`}
              onClick={() => onSelectParadigm(p.code)}
              title={`${p.index}. ${p.name} — ${p.llm_role} (${p.layer})`}
            >
              <span className={`dot ${isEngineActive ? "dot-green" : "dot-muted"}`} />
              <span>
                {p.index}. {p.name}
              </span>
            </button>
          );
        })}
      </nav>

      <div className="topbar-right">
        {auth.authenticated ? (
          <>
            <button
              className="node-chip"
              onClick={onOpenNodeDrawer}
              title="查看算力节点与自进化记忆"
            >
              <span className={`dot ${onlineCount > 0 ? "dot-green" : "dot-red"}`} />
              <Cpu size={14} />
              <span>
                {primaryNode
                  ? `${primaryNode.name} · ${primaryNode.online ? "在线" : "离线"}`
                  : `算力节点 (${onlineCount})`}
              </span>
            </button>

            <button
              className={`btn ${viewMode === "studio" ? "btn-primary" : ""}`}
              onClick={() => onChangeView("studio")}
            >
              <Sparkles size={14} />
              制片台
            </button>
            <button
              className={`btn ${viewMode === "showcase" ? "btn-primary" : ""}`}
              onClick={() => onChangeView("showcase")}
            >
              <Film size={14} />
              展厅
            </button>
            {auth.auth_required && (
              <button className="btn btn-ghost" onClick={onLogout} title="退出管理员登录">
                <LogOut size={14} />
              </button>
            )}
          </>
        ) : (
          <>
            <div className="node-chip">
              <span className={`dot ${onlineCount > 0 ? "dot-green" : "dot-muted"}`} />
              <span>算力节点在线: {onlineCount}</span>
            </div>
            <button className="btn btn-primary" onClick={onOpenLogin}>
              <Lock size={14} />
              管理员登录
            </button>
          </>
        )}
      </div>
    </header>
  );
};
