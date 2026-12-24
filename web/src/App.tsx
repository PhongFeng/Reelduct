import React, { useCallback, useEffect, useState } from "react";
import { X } from "lucide-react";
import {
  api,
  type AssetCategory,
  type AssetItem,
  type AuthState,
  type ParadigmSpec,
  type ShowcaseItem,
  type StudioBootstrap,
} from "./api";
import { AssetLibraryView } from "./components/AssetLibraryView";
import { LoginModal } from "./components/LoginModal";
import { NodeStatusDrawer } from "./components/NodeStatusDrawer";
import { ParadigmBar } from "./components/ParadigmBar";
import { ShowcaseGallery } from "./components/ShowcaseGallery";
import { StudioWorkspace } from "./components/StudioWorkspace";

export default function App() {
  const [auth, setAuth] = useState<AuthState>({
    authenticated: false,
    auth_required: true,
    login_configured: false,
    user: null,
  });
  const [paradigms, setParadigms] = useState<ParadigmSpec[]>([]);
  const [showcaseItems, setShowcaseItems] = useState<ShowcaseItem[]>([]);
  const [bootstrap, setBootstrap] = useState<StudioBootstrap | null>(null);
  const [viewMode, setViewMode] = useState<"studio" | "assets" | "showcase">("showcase");
  const [selectedParadigm, setSelectedParadigm] = useState<string>("programmatic_code");
  const [inspectParadigm, setInspectParadigm] = useState<ParadigmSpec | null>(null);
  const [showLogin, setShowLogin] = useState(false);
  const [showNodeDrawer, setShowNodeDrawer] = useState(false);
  const [pendingAssetToUse, setPendingAssetToUse] = useState<AssetItem | null>(null);
  const [assetLibraryLaunch, setAssetLibraryLaunch] = useState<{
    action?: "upload" | "generate" | "extract_motion";
    category?: AssetCategory;
  } | null>(null);
  const [ready, setReady] = useState(false);

  const loadPublic = async () => {
    const pub = await api.publicShowcase();
    setParadigms(pub.paradigms);
    setShowcaseItems(pub.items);
  };

  const loadStudio = async () => {
    const data = await api.studioBootstrap();
    setBootstrap(data);
    setParadigms(data.paradigms);
  };

  const refreshAssets = useCallback(async () => {
    try {
      const res = await api.listAssets();
      setBootstrap((prev) => (prev ? { ...prev, assets: res.assets } : prev));
    } catch {
      // ignore transient errors
    }
  }, []);

  const handleUseAssetInStudio = useCallback((asset: AssetItem) => {
    const targetParadigm =
      asset.category === "avatar" || asset.category === "studio_backdrop" || asset.category === "motion"
        ? "digital_human"
        : "agent_orchestration";
    setSelectedParadigm(targetParadigm);
    setPendingAssetToUse(asset);
    setViewMode("studio");
  }, []);

  const handleOpenAssetLibrary = useCallback(
    (launch?: { action?: "upload" | "generate" | "extract_motion"; category?: AssetCategory }) => {
      if (launch) setAssetLibraryLaunch(launch);
      setViewMode("assets");
    },
    []
  );

  const refreshAll = async () => {
    const me = await api.authMe();
    setAuth(me);
    await loadPublic();
    if (me.authenticated) {
      await loadStudio();
      setViewMode("studio");
    } else {
      setBootstrap(null);
      setViewMode("showcase");
    }
    setReady(true);
  };

  useEffect(() => {
    void refreshAll();
  }, []);

  useEffect(() => {
    if (!auth.authenticated) return;
    const timer = window.setInterval(async () => {
      try {
        const res = await api.listNodes();
        setBootstrap((prev) => (prev ? { ...prev, nodes: res.nodes } : prev));
      } catch {
        // ignore transient poll errors
      }
    }, 12000);
    return () => window.clearInterval(timer);
  }, [auth.authenticated]);

  const handleSelectParadigm = (code: string) => {
    const spec = paradigms.find((p) => p.code === code);
    if (spec && spec.status !== "active") {
      setInspectParadigm(spec);
    } else {
      setSelectedParadigm(code);
      setInspectParadigm(null);
      if (auth.authenticated) {
        setViewMode("studio");
      }
    }
  };

  if (!ready) {
    return (
      <div className="app-shell" style={{ display: "grid", placeItems: "center", color: "var(--muted)" }}>
        正在加载 Reelduct...
      </div>
    );
  }

  return (
    <div className="app-shell">
      <ParadigmBar
        paradigms={paradigms}
        selectedParadigm={selectedParadigm}
        onSelectParadigm={handleSelectParadigm}
        auth={auth}
        viewMode={viewMode}
        onChangeView={setViewMode}
        nodes={bootstrap?.nodes || []}
        onOpenLogin={() => setShowLogin(true)}
        onLogout={async () => {
          await api.logout();
          await refreshAll();
        }}
        onOpenNodeDrawer={() => setShowNodeDrawer(true)}
      />

      {auth.authenticated && viewMode === "studio" && bootstrap ? (
        <StudioWorkspace
          selectedParadigm={selectedParadigm}
          onSelectParadigm={handleSelectParadigm}
          projects={bootstrap.projects}
          voices={bootstrap.voices}
          aspectRatios={bootstrap.aspect_ratios}
          nativeVideoModels={bootstrap.native_video_models || []}
          videoApiConfig={bootstrap.video_api_config}
          nodes={bootstrap.nodes}
          assets={bootstrap.assets || []}
          pendingAssetToUse={pendingAssetToUse}
          onConsumePendingAsset={() => setPendingAssetToUse(null)}
          onOpenAssetLibrary={handleOpenAssetLibrary}
          onRefreshAssets={refreshAssets}
          onOpenNodeDrawer={() => setShowNodeDrawer(true)}
          onRefreshProjects={async () => {
            await loadStudio();
            await loadPublic();
          }}
        />
      ) : auth.authenticated && viewMode === "assets" && bootstrap ? (
        <AssetLibraryView
          assets={bootstrap.assets || []}
          nodes={bootstrap.nodes}
          voices={bootstrap.voices}
          videoApiConfig={bootstrap.video_api_config}
          initialLaunch={assetLibraryLaunch}
          onConsumeLaunch={() => setAssetLibraryLaunch(null)}
          onRefreshAssets={refreshAssets}
          onUseAssetInStudio={handleUseAssetInStudio}
          onOpenNodeDrawer={() => setShowNodeDrawer(true)}
        />
      ) : (
        <ShowcaseGallery
          paradigms={paradigms}
          items={showcaseItems}
          authenticated={auth.authenticated}
          onEnterStudio={() => setViewMode("studio")}
          onSelectParadigm={handleSelectParadigm}
        />
      )}

      {showLogin && (
        <LoginModal
          onClose={() => setShowLogin(false)}
          onSuccess={async () => {
            setShowLogin(false);
            await refreshAll();
          }}
        />
      )}

      {showNodeDrawer && bootstrap && (
        <NodeStatusDrawer
          nodes={bootstrap.nodes}
          rules={bootstrap.evolution_rules}
          directApiPresets={bootstrap.direct_api_presets || []}
          videoApiConfig={bootstrap.video_api_config}
          downloaderConfig={bootstrap.downloader_config}
          onClose={() => setShowNodeDrawer(false)}
          onRulesChanged={() => void loadStudio()}
          onVideoApiChanged={() => void loadStudio()}
        />
      )}

      {inspectParadigm && (
        <div className="modal-backdrop" onClick={() => setInspectParadigm(null)}>
          <div className="modal-card" style={{ maxWidth: 520 }} onClick={(e) => e.stopPropagation()}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
              <div>
                <div style={{ fontWeight: 700, fontSize: 16 }}>{inspectParadigm.name}</div>
                <div style={{ fontSize: 12, color: "var(--muted)" }}>{inspectParadigm.name_en}</div>
              </div>
              <button className="btn btn-ghost" onClick={() => setInspectParadigm(null)}>
                <X size={16} />
              </button>
            </div>
            <span className="badge badge-amber" style={{ alignSelf: "flex-start" }}>
              演进规划中 · 五大视频制作范式现已全线激活
            </span>
            <p style={{ margin: 0, fontSize: 13.5, lineHeight: 1.65 }}>{inspectParadigm.summary}</p>
            <div className="kv-line">
              <strong>所属层级：</strong>
              {inspectParadigm.layer}
            </div>
            <div className="kv-line">
              <strong>大模型角色：</strong>
              {inspectParadigm.llm_role}
            </div>
            <div className="kv-line">
              <strong>像素/画面来源：</strong>
              {inspectParadigm.pixel_source}
            </div>
            <div className="kv-line">
              <strong>核心优势：</strong>
              {inspectParadigm.strengths}
            </div>
            <div className="kv-line">
              <strong>主要短板：</strong>
              {inspectParadigm.limitations}
            </div>
            <div className="kv-line">
              <strong>适用场景：</strong>
              {inspectParadigm.best_for}
            </div>
            <div style={{ display: "flex", justifyContent: "flex-end" }}>
              <button
                className="btn btn-primary"
                onClick={() => {
                  setInspectParadigm(null);
                  setSelectedParadigm("programmatic_code");
                }}
              >
                切回「代码程序化视频」
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
