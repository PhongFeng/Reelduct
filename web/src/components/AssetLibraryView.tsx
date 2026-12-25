import React, { useEffect, useMemo, useState } from "react";
import {
  Boxes,
  Check,
  ExternalLink,
  KeyRound,
  Link2,
  Loader2,
  Music,
  RefreshCw,
  Save,
  Search,
  Sparkles,
  Trash2,
  Upload,
  Video,
  X,
} from "lucide-react";
import {
  api,
  type AssetCategory,
  type AssetImageSource,
  type AssetItem,
  type ComputeNode,
  type VideoApiConfig,
  type VoicePreset,
} from "../api";
import {
  ASSET_CATEGORY_META,
  assetThumbSrc,
  formatBytes,
  renderCategoryIcon,
} from "./AssetPickerModal";

interface Props {
  isActive?: boolean;
  assets: AssetItem[];
  nodes: ComputeNode[];
  voices: VoicePreset[];
  videoApiConfig?: VideoApiConfig;
  initialLaunch?: { action?: "upload" | "generate" | "extract_motion"; category?: AssetCategory } | null;
  onConsumeLaunch?: () => void;
  onRefreshAssets: () => Promise<void>;
  onUseAssetInStudio: (asset: AssetItem) => void;
  onOpenNodeDrawer: () => void;
}

const ALL_CATEGORIES: AssetCategory[] = [
  "avatar",
  "motion",
  "studio_backdrop",
  "character_3d",
  "scene_3d",
  "prop",
  "hdri",
];

const SOURCE_LABELS: Record<string, string> = {
  builtin: "预置",
  upload: "上传",
  extracted: "工程提取",
  ai_generated: "AI 制作",
};

const PARADIGM_SHORT: Record<string, string> = {
  digital_human: "数字人",
  agent_orchestration: "Blender 3D",
};

const ACCEPT_BY_CATEGORY: Record<AssetCategory, string> = {
  avatar: ".vrm,.pmx,.glb,.gltf,.fbx,.blend",
  motion: ".bvh,.fbx,.vmd",
  character_3d: ".blend,.glb,.gltf,.fbx,.vrm",
  scene_3d: ".blend,.glb,.gltf,.fbx",
  prop: ".blend,.glb,.gltf,.fbx",
  studio_backdrop: ".png,.jpg,.jpeg,.webp",
  hdri: ".exr,.hdr",
};

export const AssetLibraryView: React.FC<Props> = React.memo(({
  isActive = true,
  assets,
  nodes,
  voices,
  videoApiConfig,
  initialLaunch,
  onConsumeLaunch,
  onRefreshAssets,
  onUseAssetInStudio,
  onOpenNodeDrawer,
}) => {
  const [catFilter, setCatFilter] = useState<AssetCategory | "all">("all");
  const [query, setQuery] = useState("");
  const [syncing, setSyncing] = useState(false);
  const [bannerError, setBannerError] = useState("");
  const [bannerNotice, setBannerNotice] = useState("");

  // Detail lightbox modal
  const [activeAsset, setActiveAsset] = useState<AssetItem | null>(null);
  const [editName, setEditName] = useState("");
  const [editSummary, setEditSummary] = useState("");
  const [editVoice, setEditVoice] = useState("");
  const [savingEdit, setSavingEdit] = useState(false);
  const [deleting, setDeleting] = useState(false);

  // Upload modal
  const [showUpload, setShowUpload] = useState(false);
  const [upCat, setUpCat] = useState<AssetCategory>("avatar");
  const [upName, setUpName] = useState("");
  const [upSummary, setUpSummary] = useState("");
  const [upTags, setUpTags] = useState("");
  const [upVoice, setUpVoice] = useState("Serena");
  const [upGender, setUpGender] = useState("female");
  const [upFile, setUpFile] = useState<File | null>(null);
  const [uploading, setUploading] = useState(false);

  // AI Generate modal
  const [showGenerate, setShowGenerate] = useState(false);
  const [genCat, setGenCat] = useState<AssetCategory>("studio_backdrop");
  const [genName, setGenName] = useState("");
  const [genPrompt, setGenPrompt] = useState("");
  const [genSummary, setGenSummary] = useState("");
  const [genImageSource, setGenImageSource] = useState<AssetImageSource>("auto");
  const [genImageModel, setGenImageModel] = useState<"qwen-image-3.0-pro" | "wan2.7-image-pro">("qwen-image-3.0-pro");
  const [genCliBackend, setGenCliBackend] = useState("codex");
  const [generating, setGenerating] = useState(false);

  // Extract 3D Dance Motion from Reference Video modal (Plan C)
  const [showExtractMotion, setShowExtractMotion] = useState(false);
  const [emSourceMode, setEmSourceMode] = useState<"url" | "upload">("url");
  const [emName, setEmName] = useState("");
  const [emUrl, setEmUrl] = useState("");
  const [emUploadId, setEmUploadId] = useState("");
  const [emUploadFilename, setEmUploadFilename] = useState("");
  const [emUploading, setEmUploading] = useState(false);
  const [emStartSec, setEmStartSec] = useState(0);
  const [emDurationSec, setEmDurationSec] = useState(12);
  const [emFps, setEmFps] = useState(24);
  const [emSummary, setEmSummary] = useState("");
  const [emSubmitting, setEmSubmitting] = useState(false);

  const hasOnlineNode = nodes.some((n) => n.online);
  const directApiConfigured = Boolean(
    videoApiConfig?.configured || nodes.some((n) => n.online && n.capabilities?.direct_video_api_configured)
  );
  const hasProcessing = assets.some((a) => a.status === "processing");

  useEffect(() => {
    if (!initialLaunch) return;
    if (initialLaunch.category) {
      if (initialLaunch.action === "upload") setUpCat(initialLaunch.category);
      if (
        initialLaunch.action === "generate" &&
        ["studio_backdrop", "character_3d", "prop", "scene_3d"].includes(initialLaunch.category)
      ) {
        setGenCat(initialLaunch.category);
      }
    }
    if (initialLaunch.action === "upload") setShowUpload(true);
    if (initialLaunch.action === "generate") setShowGenerate(true);
    if (initialLaunch.action === "extract_motion") setShowExtractMotion(true);
    onConsumeLaunch?.();
  }, [initialLaunch, onConsumeLaunch]);

  // Auto-poll while any asset job is running on Mac mini (only while view is active)
  useEffect(() => {
    if (!isActive || (!hasProcessing && !syncing)) return;
    const timer = window.setInterval(() => {
      if (!document.hidden) void onRefreshAssets();
    }, 3500);
    return () => window.clearInterval(timer);
  }, [isActive, hasProcessing, syncing, onRefreshAssets]);

  // Keep detail modal synced with latest asset record
  useEffect(() => {
    if (!activeAsset) return;
    const fresh = assets.find((a) => a.id === activeAsset.id);
    if (fresh && fresh.updated_at !== activeAsset.updated_at) {
      setActiveAsset(fresh);
    }
  }, [assets, activeAsset]);

  const counts = useMemo(() => {
    const map: Record<string, number> = { all: assets.length };
    for (const c of ALL_CATEGORIES) map[c] = 0;
    for (const a of assets) map[a.category] = (map[a.category] || 0) + 1;
    return map;
  }, [assets]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return assets.filter((a) => {
      if (catFilter !== "all" && a.category !== catFilter) return false;
      if (q) {
        const hay = `${a.id} ${a.name} ${a.summary} ${(a.tags || []).join(" ")}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [assets, catFilter, query]);

  const openDetail = (asset: AssetItem) => {
    setActiveAsset(asset);
    setEditName(asset.name);
    setEditSummary(asset.summary || "");
    setEditVoice(asset.default_voice || "Serena");
  };

  const handleSync = async () => {
    setBannerError("");
    setBannerNotice("");
    setSyncing(true);
    try {
      await api.syncAssets();
      setBannerNotice("已向 Mac mini 派发全量资产扫描与缩略图渲染任务，完成后将自动刷新列表。");
      window.setTimeout(() => {
        void onRefreshAssets();
      }, 3000);
      window.setTimeout(() => {
        void onRefreshAssets();
        setSyncing(false);
      }, 10000);
    } catch (err) {
      setSyncing(false);
      setBannerError(err instanceof Error ? err.message : "同步节点资产失败");
    }
  };

  const handleUploadSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!upFile || uploading) return;
    setBannerError("");
    setUploading(true);
    try {
      const tags = upTags
        .split(/[,，\s]+/)
        .map((s) => s.trim())
        .filter(Boolean);
      await api.uploadAsset({
        file: upFile,
        name: upName.trim() || upFile.name.replace(/\.[^.]+$/, ""),
        category: upCat,
        summary: upSummary.trim(),
        tags,
        default_voice: upCat === "avatar" ? upVoice : "",
        gender: upCat === "avatar" ? upGender : "",
      });
      setShowUpload(false);
      setUpFile(null);
      setUpName("");
      setUpSummary("");
      setUpTags("");
      setBannerNotice("资产已上传，Mac mini 正在执行格式归一化与封面图渲染...");
      await onRefreshAssets();
    } catch (err) {
      setBannerError(err instanceof Error ? err.message : "上传资产失败");
    } finally {
      setUploading(false);
    }
  };

  const handleGenerateSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!genName.trim() || !genPrompt.trim() || generating) return;
    setBannerError("");
    setGenerating(true);
    try {
      await api.generateAsset({
        name: genName.trim(),
        category: genCat,
        prompt: genPrompt.trim(),
        summary: genSummary.trim(),
        image_source: genCat === "studio_backdrop" ? genImageSource : "auto",
        image_model: genImageModel,
        cli_backend: genCliBackend,
      });
      setShowGenerate(false);
      setGenName("");
      setGenPrompt("");
      setGenSummary("");
      setBannerNotice("AI 制作任务已派发至 Mac mini，制作完成并渲染缩略图后将自动呈现。");
      await onRefreshAssets();
    } catch (err) {
      setBannerError(err instanceof Error ? err.message : "派发 AI 资产制作任务失败");
    } finally {
      setGenerating(false);
    }
  };

  const handleUploadMotionRefVideo = async (file: File) => {
    setBannerError("");
    setEmUploading(true);
    try {
      const res = await api.uploadSourceVideo(file);
      setEmUploadId(res.upload_id);
      setEmUploadFilename(res.filename);
      if (!emName.trim()) {
        setEmName(res.filename.replace(/\.[^.]+$/, "").slice(0, 32));
      }
    } catch (err) {
      setBannerError(err instanceof Error ? err.message : "上传参考舞蹈视频失败");
    } finally {
      setEmUploading(false);
    }
  };

  const handleExtractMotionSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!emName.trim() || emSubmitting) return;
    if (emSourceMode === "url" && !emUrl.trim()) {
      setBannerError("请粘贴参考舞蹈视频链接，或切换至「上传本地视频」");
      return;
    }
    if (emSourceMode === "upload" && !emUploadId.trim()) {
      setBannerError("请先选择并上传参考舞蹈视频");
      return;
    }
    setBannerError("");
    setEmSubmitting(true);
    try {
      await api.extractMotionFromVideo({
        name: emName.trim(),
        source_url: emSourceMode === "url" ? emUrl.trim() : "",
        source_upload_id: emSourceMode === "upload" ? emUploadId.trim() : "",
        source_filename: emSourceMode === "upload" ? emUploadFilename : "",
        start_sec: emStartSec,
        duration_sec: emDurationSec,
        target_fps: emFps,
        summary: emSummary.trim(),
      });
      setShowExtractMotion(false);
      setEmName("");
      setEmUrl("");
      setEmUploadId("");
      setEmUploadFilename("");
      setEmSummary("");
      setCatFilter("motion");
      setBannerNotice("已派发至 Mac mini 提取 3D 舞蹈骨架（含原声 BGM 剥离与 3 联舞姿封面图），请稍候自动刷新。");
      await onRefreshAssets();
    } catch (err) {
      setBannerError(err instanceof Error ? err.message : "派发视频提舞步任务失败");
    } finally {
      setEmSubmitting(false);
    }
  };

  const handleSaveDetail = async () => {
    if (!activeAsset || savingEdit) return;
    setSavingEdit(true);
    try {
      const res = await api.updateAsset(activeAsset.id, {
        name: editName.trim() || activeAsset.name,
        summary: editSummary.trim(),
        default_voice: activeAsset.category === "avatar" ? editVoice : undefined,
      });
      setActiveAsset(res.asset);
      await onRefreshAssets();
    } catch (err) {
      setBannerError(err instanceof Error ? err.message : "更新资产信息失败");
    } finally {
      setSavingEdit(false);
    }
  };

  const handleDeleteAsset = async () => {
    if (!activeAsset || deleting) return;
    if (!window.confirm(`确定永久删除资产「${activeAsset.name}」吗？Mac mini 上的对应资产目录也会同步清理。`)) {
      return;
    }
    setDeleting(true);
    try {
      await api.deleteAsset(activeAsset.id);
      setActiveAsset(null);
      await onRefreshAssets();
    } catch (err) {
      setBannerError(err instanceof Error ? err.message : "删除资产失败");
    } finally {
      setDeleting(false);
    }
  };

  return (
    <main className="container asset-library-page">
      <div className="asset-lib-header">
        <div>
          <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
            <Boxes size={22} color="var(--accent)" />
            <h1 style={{ margin: 0, fontSize: 22, fontWeight: 700 }}>统一资产库</h1>
            <span className="badge badge-accent">{assets.length} 项</span>
            {hasProcessing && (
              <span className="badge badge-amber" style={{ display: "inline-flex", alignItems: "center", gap: 5 }}>
                <Loader2 size={12} className="spin" />
                算力节点处理中...
              </span>
            )}
          </div>
          <p style={{ margin: "6px 0 0", fontSize: 13, color: "var(--muted)" }}>
            集中可视化管理虚拟主播、4K 演播影棚、3D 角色/场景/道具与 HDRI 环境光，支持跨数字人与 Blender 3D 编排一键复用。
          </p>
        </div>

        <div className="asset-lib-actions">
          <button
            type="button"
            className="btn"
            disabled={!hasOnlineNode || syncing}
            onClick={() => void handleSync()}
            title="扫描 Mac mini 本地资产目录并补齐缩略图"
          >
            <RefreshCw size={14} className={syncing ? "spin" : ""} />
            {syncing ? "同步中..." : "同步节点资产"}
          </button>
          <button
            type="button"
            className="btn"
            disabled={!hasOnlineNode}
            onClick={() => setShowExtractMotion(true)}
            title="粘贴舞蹈视频链接或上传本地视频，在 Mac mini 离线提取 3D 骨架舞步与原声 BGM"
          >
            <Music size={14} />
            从视频提取舞步
          </button>
          <button
            type="button"
            className="btn"
            disabled={!hasOnlineNode}
            onClick={() => setShowUpload(true)}
          >
            <Upload size={14} />
            上传资产
          </button>
          <button
            type="button"
            className="btn btn-primary"
            disabled={!hasOnlineNode}
            onClick={() => setShowGenerate(true)}
          >
            <Sparkles size={14} />
            AI 制作新资产
          </button>
        </div>
      </div>

      {!hasOnlineNode && (
        <div className="warn-banner" style={{ marginBottom: 14 }}>
          当前算力节点离线：仍可浏览已同步的云端资产目录与封面图；上传、AI 制作或同步新资产需待 Mac mini 上线。
        </div>
      )}
      {bannerError && (
        <div className="error-banner" style={{ marginBottom: 14 }}>
          {bannerError}
        </div>
      )}
      {bannerNotice && (
        <div className="asset-notice-banner" style={{ marginBottom: 14 }}>
          <span>{bannerNotice}</span>
          <button type="button" className="btn btn-ghost" style={{ padding: 2 }} onClick={() => setBannerNotice("")}>
            <X size={14} />
          </button>
        </div>
      )}

      <div className="asset-lib-filterbar">
        <div className="asset-filter-pills">
          <button
            type="button"
            className={`filter-pill ${catFilter === "all" ? "active" : ""}`}
            onClick={() => setCatFilter("all")}
          >
            全部 ({counts.all || 0})
          </button>
          {ALL_CATEGORIES.map((cat) => (
            <button
              key={cat}
              type="button"
              className={`filter-pill ${catFilter === cat ? "active" : ""}`}
              onClick={() => setCatFilter(cat)}
            >
              {ASSET_CATEGORY_META[cat].label} ({counts[cat] || 0})
            </button>
          ))}
        </div>

        <div className="asset-search-wrap">
          <Search size={14} color="var(--muted)" />
          <input
            className="asset-search-input"
            placeholder="搜索名称、简介、标签或 ID..."
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
        </div>
      </div>

      {filtered.length === 0 ? (
        <div className="empty-state" style={{ marginTop: 18 }}>
          <Boxes size={30} color="var(--accent)" style={{ marginBottom: 8 }} />
          <div style={{ fontWeight: 600, fontSize: 14.5, color: "var(--text)", marginBottom: 6 }}>
            {assets.length === 0 ? "尚未同步节点资产" : "当前筛选条件下暂无资产"}
          </div>
          <div style={{ fontSize: 12.5, marginBottom: 14 }}>
            {assets.length === 0
              ? "点击右上角「同步节点资产」即可自动扫描 Mac mini 上的预置虚拟主播、4K 影棚与 HDRI，并生成高清封面图。"
              : "尝试切换分类筛选，或直接上传 / AI 制作新资产。"}
          </div>
          {assets.length === 0 && hasOnlineNode && (
            <button type="button" className="btn btn-primary" onClick={() => void handleSync()}>
              <RefreshCw size={14} />
              立即同步 Mac mini 资产
            </button>
          )}
        </div>
      ) : (
        <div className="asset-grid">
          {filtered.map((asset) => {
            const thumb = assetThumbSrc(asset);
            const catMeta = ASSET_CATEGORY_META[asset.category];
            const jobTitle = typeof asset.meta?.job_title === "string" ? asset.meta.job_title : "";
            return (
              <article
                key={asset.id}
                className="asset-card"
                onClick={() => openDetail(asset)}
              >
                <div className={`asset-thumb-box ${catMeta.aspect}`}>
                  {thumb ? (
                    <img src={thumb} alt={asset.name} loading="lazy" decoding="async" />
                  ) : (
                    <div className="asset-thumb-fallback">
                      {asset.status === "processing" ? (
                        <Loader2 size={26} className="spin" color="var(--accent)" />
                      ) : (
                        renderCategoryIcon(asset.category, 28)
                      )}
                      {asset.status === "processing" && jobTitle && (
                        <span style={{ fontSize: 11, color: "var(--muted)", marginTop: 6, padding: "0 10px", textAlign: "center" }}>
                          {jobTitle}
                        </span>
                      )}
                    </div>
                  )}
                  <span className="asset-cat-pill">{catMeta.shortLabel}</span>
                  <span className={`asset-source-pill src-${asset.source}`}>
                    {SOURCE_LABELS[asset.source] || asset.source}
                  </span>
                  {asset.status === "processing" && (
                    <span className="asset-status-pill processing">制作中</span>
                  )}
                  {asset.status === "failed" && (
                    <span className="asset-status-pill failed">失败</span>
                  )}
                </div>

                <div className="asset-card-body">
                  <div className="asset-card-title" title={asset.name}>
                    {asset.name}
                  </div>
                  <div className="asset-card-desc" title={asset.summary || asset.error}>
                    {asset.status === "failed" && asset.error ? asset.error : asset.summary || asset.id}
                  </div>
                  <div className="asset-card-footer">
                    <div className="asset-card-paradigms">
                      {(asset.compatible_paradigms || []).map((p) => (
                        <span key={p} className="badge" style={{ fontSize: 10.5, padding: "1px 6px" }}>
                          {PARADIGM_SHORT[p] || p}
                        </span>
                      ))}
                    </div>
                    <span style={{ fontSize: 11, color: "var(--muted)" }}>
                      .{asset.file_format || "blend"}
                      {asset.file_size_bytes > 0 ? ` · ${formatBytes(asset.file_size_bytes)}` : ""}
                    </span>
                  </div>
                </div>
              </article>
            );
          })}
        </div>
      )}

      {/* Asset Detail Lightbox Modal */}
      {activeAsset && (
        <div className="modal-backdrop" onClick={() => setActiveAsset(null)}>
          <div className="modal-card modal-settings modal-wide" onClick={(e) => e.stopPropagation()}>
            <div className="modal-settings-head">
              <div style={{ display: "flex", alignItems: "center", gap: 8, minWidth: 0 }}>
                <strong style={{ fontSize: 15, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                  {activeAsset.name}
                </strong>
                <span className="badge badge-accent">{ASSET_CATEGORY_META[activeAsset.category].label}</span>
                <span className="badge">{SOURCE_LABELS[activeAsset.source] || activeAsset.source}</span>
              </div>
              <button type="button" className="btn btn-ghost" onClick={() => setActiveAsset(null)}>
                <X size={16} />
              </button>
            </div>

            <div className="modal-settings-body asset-detail-grid">
              <div className="asset-detail-preview">
                {assetThumbSrc(activeAsset) ? (
                  <img src={assetThumbSrc(activeAsset)!} alt={activeAsset.name} />
                ) : (
                  <div className="asset-thumb-fallback" style={{ height: 280 }}>
                    {activeAsset.status === "processing" ? (
                      <Loader2 size={32} className="spin" color="var(--accent)" />
                    ) : (
                      renderCategoryIcon(activeAsset.category, 36)
                    )}
                    <span style={{ fontSize: 12, color: "var(--muted)", marginTop: 8 }}>
                      {activeAsset.status === "processing" ? "正在渲染高清封面图..." : "暂无预览图，可点击「同步节点资产」补齐"}
                    </span>
                  </div>
                )}
              </div>

              <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
                <label className="form-label">
                  资产名称
                  <input className="input" value={editName} onChange={(e) => setEditName(e.target.value)} />
                </label>
                <label className="form-label">
                  资产描述
                  <textarea
                    className="textarea"
                    rows={3}
                    value={editSummary}
                    onChange={(e) => setEditSummary(e.target.value)}
                  />
                </label>
                {activeAsset.category === "avatar" && (
                  <label className="form-label">
                    默认推荐音色
                    <select className="select" value={editVoice} onChange={(e) => setEditVoice(e.target.value)}>
                      {voices.map((v) => (
                        <option key={v.id} value={v.id}>
                          {v.label}
                        </option>
                      ))}
                    </select>
                  </label>
                )}

                <div className="asset-detail-kv">
                  <div>
                    <span>资产 ID</span>
                    <code>{activeAsset.id}</code>
                  </div>
                  <div>
                    <span>文件格式 / 大小</span>
                    <span>
                      .{activeAsset.file_format || "blend"}
                      {activeAsset.file_size_bytes > 0 ? ` · ${formatBytes(activeAsset.file_size_bytes)}` : ""}
                    </span>
                  </div>
                  {activeAsset.rig_profile && (
                    <div>
                      <span>骨骼规范</span>
                      <span>{activeAsset.rig_profile}</span>
                    </div>
                  )}
                  {activeAsset.source_project_id && (
                    <div>
                      <span>来源工程</span>
                      <code>{activeAsset.source_project_id}</code>
                    </div>
                  )}
                  {activeAsset.error && (
                    <div style={{ color: "var(--red)" }}>
                      <span>异常详情</span>
                      <span>{activeAsset.error}</span>
                    </div>
                  )}
                </div>

                <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginTop: 4 }}>
                  <button
                    type="button"
                    className="btn"
                    disabled={savingEdit}
                    onClick={() => void handleSaveDetail()}
                  >
                    <Save size={13} />
                    {savingEdit ? "保存中..." : "保存信息"}
                  </button>
                  {activeAsset.status === "ready" && (
                    <button
                      type="button"
                      className="btn btn-primary"
                      onClick={() => {
                        const target = activeAsset;
                        setActiveAsset(null);
                        onUseAssetInStudio(target);
                      }}
                    >
                      <ExternalLink size={13} />
                      立即用此资产创作视频
                    </button>
                  )}
                </div>
              </div>
            </div>

            <div className="modal-settings-foot">
              {activeAsset.source !== "builtin" ? (
                <button
                  type="button"
                  className="btn btn-danger"
                  disabled={deleting}
                  onClick={() => void handleDeleteAsset()}
                >
                  <Trash2 size={13} />
                  {deleting ? "删除中..." : "永久删除此资产"}
                </button>
              ) : (
                <span style={{ fontSize: 12, color: "var(--muted)" }}>系统内置资产受保护，支持在任意项目中直接复用</span>
              )}
              <button type="button" className="btn" onClick={() => setActiveAsset(null)}>
                关闭
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Upload Asset Modal */}
      {showUpload && (
        <div className="modal-backdrop" onClick={() => setShowUpload(false)}>
          <form
            className="modal-card modal-settings"
            onClick={(e) => e.stopPropagation()}
            onSubmit={handleUploadSubmit}
          >
            <div className="modal-settings-head">
              <strong style={{ fontSize: 15 }}>上传本地资产入库</strong>
              <button type="button" className="btn btn-ghost" onClick={() => setShowUpload(false)}>
                <X size={16} />
              </button>
            </div>
            <div className="modal-settings-body">
              <div className="settings-grid">
                <label className="form-label">
                  资产分类
                  <select
                    className="select"
                    value={upCat}
                    onChange={(e) => {
                      setUpCat(e.target.value as AssetCategory);
                      setUpFile(null);
                    }}
                  >
                    {ALL_CATEGORIES.map((c) => (
                      <option key={c} value={c}>
                        {ASSET_CATEGORY_META[c].label}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="form-label">
                  资产名称
                  <input
                    className="input"
                    placeholder="如：赛博虚拟主播 Nova / 落地窗影棚"
                    value={upName}
                    onChange={(e) => setUpName(e.target.value)}
                  />
                </label>
                {upCat === "avatar" && (
                  <>
                    <label className="form-label">
                      默认推荐音色
                      <select className="select" value={upVoice} onChange={(e) => setUpVoice(e.target.value)}>
                        {voices.map((v) => (
                          <option key={v.id} value={v.id}>
                            {v.label}
                          </option>
                        ))}
                      </select>
                    </label>
                    <label className="form-label">
                      性别设定
                      <select className="select" value={upGender} onChange={(e) => setUpGender(e.target.value)}>
                        <option value="female">女性</option>
                        <option value="male">男性</option>
                        <option value="neutral">中性</option>
                      </select>
                    </label>
                  </>
                )}
                <label className="form-label settings-full">
                  选择本地文件（支持 {ACCEPT_BY_CATEGORY[upCat]}，≤200MB）
                  <input
                    type="file"
                    className="input"
                    accept={ACCEPT_BY_CATEGORY[upCat]}
                    onChange={(e) => {
                      const f = e.target.files?.[0] || null;
                      setUpFile(f);
                      if (f && !upName.trim()) {
                        setUpName(f.name.replace(/\.[^.]+$/, ""));
                      }
                    }}
                  />
                </label>
                <label className="form-label settings-full">
                  简介说明（可选）
                  <input
                    className="input"
                    placeholder="便于在制片台搜索与挑选的简短特征描述"
                    value={upSummary}
                    onChange={(e) => setUpSummary(e.target.value)}
                  />
                </label>
                <label className="form-label settings-full">
                  标签（可选，逗号分隔）
                  <input
                    className="input"
                    placeholder="如：二次元, 科技风, 女主播"
                    value={upTags}
                    onChange={(e) => setUpTags(e.target.value)}
                  />
                </label>
              </div>
              <div style={{ marginTop: 12, fontSize: 12, color: "var(--muted)", lineHeight: 1.5 }}>
                上传后，Mac mini 将自动归一化模型朝向/地面高度（或 HDRI LookDev 球体），在后台用 Blender 5.3 渲染高清预览缩略图并入库。
              </div>
            </div>
            <div className="modal-settings-foot">
              <button type="button" className="btn" onClick={() => setShowUpload(false)}>
                取消
              </button>
              <button type="submit" className="btn btn-primary" disabled={!upFile || uploading}>
                <Upload size={14} />
                {uploading ? "上传并派发中..." : "上传并入库"}
              </button>
            </div>
          </form>
        </div>
      )}

      {/* AI Generate New Asset Modal */}
      {showGenerate && (
        <div className="modal-backdrop" onClick={() => setShowGenerate(false)}>
          <form
            className="modal-card modal-settings"
            onClick={(e) => e.stopPropagation()}
            onSubmit={handleGenerateSubmit}
          >
            <div className="modal-settings-head">
              <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                <Sparkles size={16} color="var(--accent)" />
                <strong style={{ fontSize: 15 }}>AI 制作新资产</strong>
              </div>
              <button type="button" className="btn btn-ghost" onClick={() => setShowGenerate(false)}>
                <X size={16} />
              </button>
            </div>
            <div className="modal-settings-body">
              <div className="settings-grid">
                <label className="form-label">
                  制作资产类型
                  <select
                    className="select"
                    value={genCat}
                    onChange={(e) => setGenCat(e.target.value as AssetCategory)}
                  >
                    <option value="studio_backdrop">4K 实景虚化演播影棚</option>
                    <option value="character_3d">Blender 3D 角色模型 (.blend)</option>
                    <option value="prop">Blender 3D 道具模型 (.blend)</option>
                    <option value="scene_3d">Blender 3D 完整场景 (.blend)</option>
                  </select>
                </label>
                <label className="form-label">
                  资产名称
                  <input
                    className="input"
                    required
                    placeholder={
                      genCat === "studio_backdrop"
                        ? "如：高空夜景落地窗演播厅"
                        : "如：白蓝桌面科普机器人小导"
                    }
                    value={genName}
                    onChange={(e) => setGenName(e.target.value)}
                  />
                </label>

                {genCat === "studio_backdrop" ? (
                  <>
                    <label className="form-label">
                      生图通道（自主决策）
                      <select
                        className="select"
                        value={genImageSource}
                        onChange={(e) => setGenImageSource(e.target.value as AssetImageSource)}
                      >
                        <option value="auto">自动（已配 Key 优先 Token Plan，否则 Codex 原生）</option>
                        <option value="token_plan">
                          百炼 Token Plan 生图{directApiConfigured ? " · 已配置" : " · 未配 Key"}
                        </option>
                        <option value="codex_native">Codex CLI 原生生图（不耗百炼额度）</option>
                      </select>
                    </label>
                    <label className="form-label">
                      百炼生图模型
                      <select
                        className="select"
                        disabled={genImageSource === "codex_native"}
                        value={genImageModel}
                        onChange={(e) =>
                          setGenImageModel(e.target.value as "qwen-image-3.0-pro" | "wan2.7-image-pro")
                        }
                      >
                        <option value="qwen-image-3.0-pro">Qwen-Image 3.0 Pro (推荐)</option>
                        <option value="wan2.7-image-pro">Wan 2.7 Image Pro</option>
                      </select>
                    </label>
                    {genImageSource === "token_plan" && !directApiConfigured && (
                      <div
                        className="warn-banner settings-full"
                        style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}
                      >
                        <span>尚未配置百炼 API Key，可先去配置或改选「Codex CLI 原生生图」。</span>
                        <button
                          type="button"
                          className="btn"
                          style={{ padding: "4px 10px", fontSize: 11.5 }}
                          onClick={onOpenNodeDrawer}
                        >
                          <KeyRound size={12} />
                          配置 Key
                        </button>
                      </div>
                    )}
                  </>
                ) : (
                  <label className="form-label settings-full">
                    3D 制作导演 CLI（挂载 Blender 5.3 MCP + 5 份技术美术专家手册）
                    <select
                      className="select"
                      value={genCliBackend}
                      onChange={(e) => setGenCliBackend(e.target.value)}
                    >
                      <option value="codex">Codex CLI (gpt-6.3-astra 推荐)</option>
                      <option value="antigravity">Antigravity CLI (agy)</option>
                      <option value="qoder">Qoder CN CLI</option>
                    </select>
                  </label>
                )}

                <label className="form-label settings-full">
                  创意与美术描述（越具体，细节越出彩）
                  <textarea
                    className="textarea"
                    rows={4}
                    required
                    placeholder={
                      genCat === "studio_backdrop"
                        ? "描述影棚建筑材质、色调、灯光与景深氛围（系统会自动限定无人空镜 + 50mm f/2.0 光学虚化），例如：高空落地窗上海夜景演播厅，深胡桃木格栅配柔和琥珀氛围灯..."
                        : "描述 3D 资产的造型比例、部件结构、PBR 材质配色与风格（例如：圆润白蓝配色桌面科普机器人，陶瓷白机身配钴蓝倒角装甲、青色发光眼屏与可动机械臂）..."
                    }
                    value={genPrompt}
                    onChange={(e) => setGenPrompt(e.target.value)}
                  />
                </label>
                <label className="form-label settings-full">
                  资产卡片简介（可选）
                  <input
                    className="input"
                    placeholder="留空将自动截取上方描述"
                    value={genSummary}
                    onChange={(e) => setGenSummary(e.target.value)}
                  />
                </label>
              </div>
            </div>
            <div className="modal-settings-foot">
              <button type="button" className="btn" onClick={() => setShowGenerate(false)}>
                取消
              </button>
              <button
                type="submit"
                className="btn btn-primary"
                disabled={
                  generating ||
                  !genName.trim() ||
                  !genPrompt.trim() ||
                  (genCat === "studio_backdrop" && genImageSource === "token_plan" && !directApiConfigured)
                }
              >
                <Check size={14} />
                {generating ? "派发制作中..." : "开始 AI 制作并入库"}
              </button>
            </div>
          </form>
        </div>
      )}

      {/* Video-to-3D Dance Motion Extractor Modal (Plan C) */}
      {showExtractMotion && (
        <div className="modal-backdrop" onClick={() => setShowExtractMotion(false)}>
          <form
            className="modal-card modal-settings"
            onClick={(e) => e.stopPropagation()}
            onSubmit={handleExtractMotionSubmit}
          >
            <div className="modal-settings-head">
              <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                <Video size={16} color="var(--accent)" />
                <strong style={{ fontSize: 15 }}>从舞蹈视频提取 3D 舞步 (本地 AI 动捕)</strong>
              </div>
              <button type="button" className="btn btn-ghost" onClick={() => setShowExtractMotion(false)}>
                <X size={16} />
              </button>
            </div>
            <div className="modal-settings-body">
              <div className="settings-grid">
                <div className="form-label settings-full">
                  视频来源
                  <div style={{ display: "flex", gap: 6 }}>
                    <button
                      type="button"
                      className={`filter-pill ${emSourceMode === "url" ? "active" : ""}`}
                      onClick={() => setEmSourceMode("url")}
                    >
                      <Link2 size={12} style={{ marginRight: 4, verticalAlign: -1 }} />
                      粘贴视频链接 (Ghost-Downloader-3)
                    </button>
                    <button
                      type="button"
                      className={`filter-pill ${emSourceMode === "upload" ? "active" : ""}`}
                      onClick={() => setEmSourceMode("upload")}
                    >
                      <Upload size={12} style={{ marginRight: 4, verticalAlign: -1 }} />
                      上传本地舞蹈视频
                    </button>
                  </div>
                </div>

                {emSourceMode === "url" ? (
                  <label className="form-label settings-full">
                    参考舞蹈视频链接（B站 / 抖音 / YouTube / 直链 MP4，请选用全身清晰可见的舞蹈画面）
                    <input
                      className="input"
                      placeholder="https://..."
                      value={emUrl}
                      onChange={(e) => setEmUrl(e.target.value)}
                    />
                  </label>
                ) : (
                  <div className="form-label settings-full">
                    本地参考舞蹈视频 (MP4 / MOV / MKV / WebM)
                    <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                      <label className="btn" style={{ padding: "7px 12px", fontSize: 12.5, cursor: "pointer" }}>
                        <Upload size={13} />
                        {emUploading ? "上传中..." : emUploadId ? "重新选择视频" : "选择本地舞蹈视频"}
                        <input
                          type="file"
                          accept=".mp4,.mov,.mkv,.webm,.m4v"
                          style={{ display: "none" }}
                          disabled={emUploading}
                          onChange={(e) => {
                            const f = e.target.files?.[0];
                            if (f) void handleUploadMotionRefVideo(f);
                            e.target.value = "";
                          }}
                        />
                      </label>
                      {emUploadId && <span className="badge badge-active">{emUploadFilename}</span>}
                    </div>
                  </div>
                )}

                <label className="form-label settings-full">
                  舞步资产名称
                  <input
                    className="input"
                    required
                    placeholder="如：K-Pop 副歌热门卡点舞 / 爵士魅力扭胯"
                    value={emName}
                    onChange={(e) => setEmName(e.target.value)}
                  />
                </label>

                <label className="form-label">
                  起始截取时间 (秒)
                  <input
                    className="input"
                    type="number"
                    min={0}
                    max={600}
                    step={0.5}
                    value={emStartSec}
                    onChange={(e) => setEmStartSec(Math.max(0, Number(e.target.value) || 0))}
                  />
                </label>
                <label className="form-label">
                  截取舞步时长 (2–30 秒)
                  <input
                    className="input"
                    type="number"
                    min={2}
                    max={30}
                    step={1}
                    value={emDurationSec}
                    onChange={(e) => setEmDurationSec(Math.max(2, Math.min(30, Number(e.target.value) || 12)))}
                  />
                </label>
                <label className="form-label">
                  目标采样帧率
                  <select className="select" value={emFps} onChange={(e) => setEmFps(Number(e.target.value))}>
                    <option value={24}>24 fps (推荐 · 渲染极快)</option>
                    <option value={30}>30 fps (高帧丝滑)</option>
                  </select>
                </label>
                <label className="form-label">
                  简介说明（可选）
                  <input
                    className="input"
                    placeholder="如：含原声 BGM，适合霓虹赛博舞台"
                    value={emSummary}
                    onChange={(e) => setEmSummary(e.target.value)}
                  />
                </label>
              </div>
              <div style={{ marginTop: 10, fontSize: 12, color: "var(--muted)", lineHeight: 1.5 }}>
                Mac mini 将离线运行 MediaPipe Pose 3D Heavy + 解析式 22 骨防滑步 IK 求解器，自动导出 <code>motion.bvh</code>、剥离原视频 BGM 音频并渲染 3 联舞姿封面图，完成后即可驱动任意 3D 虚拟偶像！
              </div>
            </div>
            <div className="modal-settings-foot">
              <button type="button" className="btn" onClick={() => setShowExtractMotion(false)}>
                取消
              </button>
              <button
                type="submit"
                className="btn btn-primary"
                disabled={
                  emSubmitting ||
                  emUploading ||
                  !emName.trim() ||
                  (emSourceMode === "url" ? !emUrl.trim() : !emUploadId)
                }
              >
                <Music size={14} />
                {emSubmitting ? "派发提取中..." : "开始提取 3D 舞步并入库"}
              </button>
            </div>
          </form>
        </div>
      )}
    </main>
  );
});
