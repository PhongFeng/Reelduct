import React from "react";
import { Boxes, Cpu, Film, LogOut, Sparkles } from "lucide-react";
import type { AuthState, ComputeNode, ParadigmSpec } from "../api";

interface Props {
  paradigms: ParadigmSpec[];
  selectedParadigm: string;
  onSelectParadigm: (code: string) => void;
  auth: AuthState;
  viewMode: "studio" | "assets" | "showcase";
  onChangeView: (mode: "studio" | "assets" | "showcase") => void;
  nodes: ComputeNode[];
  onOpenLogin: () => void;
  onLogout: () => void;
  onOpenNodeDrawer: () => void;
}

export const ParadigmBar: React.FC<Props> = React.memo(({
  paradigms,
  selectedParadigm,
  onSelectParadigm,
  auth,
  viewMode,
  onChangeView,
  nodes,
  onOpenLogin,
  onLogout,
  onOpenNodeDrawer,
}) => {
  const primaryNode = nodes.find((n) => n.online) || nodes[0];
  const onlineCount = nodes.filter((n) => n.online).length;

  return (
    <header className="topbar">
      <div className="topbar-row">
        <a
          className="brand"
          href="/"
          onClick={(e) => {
            e.preventDefault();
            onSelectParadigm("programmatic_code");
            if (auth.authenticated) onChangeView("showcase");
          }}
        >
          <img src="/mark.svg" alt="Reelduct" className="brand-mark-img" />
          <div className="brand-copy">
            <span className="brand-title">Reelduct</span>
            <span className="brand-sub">AI Video Production OS</span>
          </div>
        </a>

        {auth.authenticated && (
          <nav className="paradigm-strip paradigm-strip-desktop" aria-label="视频制作范式">
            {paradigms.map((p) => {
              const isSelected = selectedParadigm === p.code;
              return (
                <button
                  key={p.code}
                  type="button"
                  aria-current={isSelected ? "page" : undefined}
                  className={`paradigm-pill ${isSelected ? "selected" : ""}`}
                  onClick={() => onSelectParadigm(p.code)}
                  title={`${p.name} — ${p.llm_role} (${p.layer})`}
                >
                  <span>{p.name}</span>
                </button>
              );
            })}
          </nav>
        )}

        <div className="topbar-right">
          {auth.authenticated ? (
            <>
              <button
                className="node-chip hide-xs"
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
                className={`btn ${viewMode === "assets" ? "btn-primary" : ""}`}
                onClick={() => onChangeView("assets")}
              >
                <Boxes size={14} />
                资产库
              </button>
              <button
                className={`btn ${viewMode === "showcase" ? "btn-primary" : ""}`}
                onClick={() => onChangeView("showcase")}
              >
                <Film size={14} />
                展厅
              </button>
              {auth.auth_required && (
                <button className="btn btn-ghost" onClick={onLogout} title="退出登录">
                  <LogOut size={14} />
                </button>
              )}
            </>
          ) : (
            <button className="btn btn-primary" onClick={onOpenLogin}>
              登录
            </button>
          )}
        </div>
      </div>

      {/* Mobile horizontal scrollable paradigm strip (authenticated only) */}
      {auth.authenticated && (
        <nav className="paradigm-strip paradigm-strip-mobile" aria-label="视频制作范式">
          {paradigms.map((p) => {
            const isSelected = selectedParadigm === p.code;
            return (
              <button
                key={p.code}
                type="button"
                aria-current={isSelected ? "page" : undefined}
                className={`paradigm-pill ${isSelected ? "selected" : ""}`}
                onClick={() => onSelectParadigm(p.code)}
              >
                <span>{p.name}</span>
              </button>
            );
          })}
        </nav>
      )}
    </header>
  );
});
