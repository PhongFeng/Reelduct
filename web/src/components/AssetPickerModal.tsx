import React, { useEffect, useMemo, useState } from "react";
import {
  Box,
  Boxes,
  Check,
  Image as ImageIcon,
  Layers,
  Loader2,
  Music,
  Plus,
  Search,
  Sparkles,
  Sun,
  UserRound,
  X,
} from "lucide-react";
import type { AssetCategory, AssetItem } from "../api";

export const ASSET_CATEGORY_META: Record<
  AssetCategory,
  { label: string; shortLabel: string; aspect: "square" | "wide" }
> = {
  avatar: { label: "虚拟主播", shortLabel: "虚拟主播", aspect: "square" },
  motion: { label: "舞蹈动作", shortLabel: "舞步", aspect: "wide" },
  studio_backdrop: { label: "4K 演播影棚", shortLabel: "4K 影棚", aspect: "wide" },
  character_3d: { label: "3D 角色", shortLabel: "3D 角色", aspect: "square" },
  scene_3d: { label: "3D 场景", shortLabel: "3D 场景", aspect: "wide" },
  prop: { label: "道具模型", shortLabel: "道具", aspect: "square" },
  hdri: { label: "HDRI 环境光", shortLabel: "HDRI", aspect: "wide" },
};

export function renderCategoryIcon(cat: AssetCategory, size = 22) {
  switch (cat) {
    case "avatar":
      return <UserRound size={size} />;
    case "motion":
      return <Music size={size} />;
    case "studio_backdrop":
      return <ImageIcon size={size} />;
    case "scene_3d":
      return <Layers size={size} />;
    case "hdri":
      return <Sun size={size} />;
    case "character_3d":
      return <Boxes size={size} />;
    default:
      return <Box size={size} />;
  }
}

export function formatBytes(bytes: number): string {
  if (!bytes || bytes <= 0) return "";
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function assetThumbSrc(asset: AssetItem): string | null {
  if (!asset.has_thumb || !asset.thumb_url) return null;
  const ver = asset.updated_at ? `?v=${encodeURIComponent(asset.updated_at)}` : "";
  return `${asset.thumb_url}${ver}`;
}

interface Props {
  title: string;
  subtitle?: string;
  assets: AssetItem[];
  allowedCategories?: AssetCategory[];
  mode: "single" | "multi";
  selectedIds: string[];
  allowCustomOption?: { id: string; name: string; summary: string };
  onConfirm: (ids: string[]) => void;
  onOpenAssetLibrary?: (launch?: { action?: "upload" | "generate" | "extract_motion"; category?: AssetCategory }) => void;
  onClose: () => void;
}

export const AssetPickerModal: React.FC<Props> = ({
  title,
  subtitle,
  assets,
  allowedCategories,
  mode,
  selectedIds,
  allowCustomOption,
  onConfirm,
  onOpenAssetLibrary,
  onClose,
}) => {
  const categories = useMemo<AssetCategory[]>(
    () =>
      allowedCategories && allowedCategories.length > 0
        ? allowedCategories
        : ["avatar", "motion", "studio_backdrop", "character_3d", "scene_3d", "prop", "hdri"],
    [allowedCategories]
  );

  const [catFilter, setCatFilter] = useState<AssetCategory | "all">(
    categories.length === 1 ? categories[0] : "all"
  );
  const [query, setQuery] = useState("");
  const [picked, setPicked] = useState<string[]>(selectedIds);

  useEffect(() => {
    const onKey = (ev: KeyboardEvent) => {
      if (ev.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return assets.filter((a) => {
      if (!categories.includes(a.category)) return false;
      if (catFilter !== "all" && a.category !== catFilter) return false;
      if (q) {
        const hay = `${a.id} ${a.name} ${a.summary} ${(a.tags || []).join(" ")}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [assets, categories, catFilter, query]);

  const toggleId = (id: string) => {
    if (mode === "single") {
      setPicked([id]);
    } else {
      setPicked((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
    }
  };

  const singlePickAndConfirm = (id: string) => {
    if (mode === "single") {
      onConfirm([id]);
      onClose();
    } else {
      toggleId(id);
    }
  };

  const defaultLaunchCat: AssetCategory = categories[0] || "studio_backdrop";

  return (
    <div className="modal-backdrop" style={{ zIndex: 75 }} onClick={onClose}>
      <div className="modal-card modal-settings modal-wide" onClick={(e) => e.stopPropagation()}>
        <div className="modal-settings-head">
          <div>
            <strong style={{ fontSize: 15 }}>{title}</strong>
            {subtitle && (
              <div style={{ fontSize: 12, color: "var(--muted)", marginTop: 2 }}>{subtitle}</div>
            )}
          </div>
          <button type="button" className="btn btn-ghost" onClick={onClose}>
            <X size={16} />
          </button>
        </div>

        <div className="asset-picker-toolbar">
          {categories.length > 1 && (
            <div className="asset-filter-pills">
              <button
                type="button"
                className={`filter-pill ${catFilter === "all" ? "active" : ""}`}
                onClick={() => setCatFilter("all")}
              >
                全部 ({assets.filter((a) => categories.includes(a.category)).length})
              </button>
              {categories.map((cat) => (
                <button
                  key={cat}
                  type="button"
                  className={`filter-pill ${catFilter === cat ? "active" : ""}`}
                  onClick={() => setCatFilter(cat)}
                >
                  {ASSET_CATEGORY_META[cat].label}
                </button>
              ))}
            </div>
          )}
          <div className="asset-search-wrap">
            <Search size={14} color="var(--muted)" />
            <input
              className="asset-search-input"
              placeholder="搜索资产名称、标签或 ID..."
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
          </div>
        </div>

        <div className="modal-settings-body" style={{ paddingTop: 12 }}>
          <div className="asset-picker-grid">
            {allowCustomOption && !query.trim() && (
              <button
                type="button"
                className={`asset-card asset-card-pickable ${
                  picked.includes(allowCustomOption.id) ? "selected" : ""
                }`}
                onClick={() => singlePickAndConfirm(allowCustomOption.id)}
              >
                <div className="asset-thumb-box wide asset-thumb-custom">
                  <Sparkles size={26} color="var(--accent)" />
                  <span style={{ fontSize: 12, fontWeight: 600, color: "var(--accent)" }}>
                    运行时 AI 临时定制
                  </span>
                </div>
                <div className="asset-card-body">
                  <div className="asset-card-title">{allowCustomOption.name}</div>
                  <div className="asset-card-desc">{allowCustomOption.summary}</div>
                </div>
                {picked.includes(allowCustomOption.id) && (
                  <span className="asset-picked-check">
                    <Check size={13} />
                  </span>
                )}
              </button>
            )}

            {filtered.map((asset) => {
              const isSelected = picked.includes(asset.id);
              const thumb = assetThumbSrc(asset);
              const catMeta = ASSET_CATEGORY_META[asset.category];
              const isDisabled = asset.status !== "ready";
              return (
                <button
                  key={asset.id}
                  type="button"
                  disabled={isDisabled}
                  className={`asset-card asset-card-pickable ${isSelected ? "selected" : ""}`}
                  onClick={() => toggleId(asset.id)}
                  onDoubleClick={() => singlePickAndConfirm(asset.id)}
                >
                  <div className={`asset-thumb-box ${catMeta.aspect}`}>
                    {thumb ? (
                      <img src={thumb} alt={asset.name} loading="lazy" />
                    ) : (
                      <div className="asset-thumb-fallback">
                        {asset.status === "processing" ? (
                          <Loader2 size={22} className="spin" />
                        ) : (
                          renderCategoryIcon(asset.category, 24)
                        )}
                      </div>
                    )}
                    <span className="asset-cat-pill">{catMeta.shortLabel}</span>
                    {asset.status === "processing" && (
                      <span className="asset-status-pill processing">制作中...</span>
                    )}
                    {asset.status === "failed" && (
                      <span className="asset-status-pill failed">异常</span>
                    )}
                  </div>
                  <div className="asset-card-body">
                    <div className="asset-card-title" title={asset.name}>
                      {asset.name}
                    </div>
                    <div className="asset-card-desc" title={asset.summary}>
                      {asset.summary || asset.id}
                    </div>
                    <div className="asset-card-meta">
                      <span>.{asset.file_format || "blend"}</span>
                      {asset.file_size_bytes > 0 && <span>{formatBytes(asset.file_size_bytes)}</span>}
                    </div>
                  </div>
                  {isSelected && (
                    <span className="asset-picked-check">
                      <Check size={13} />
                    </span>
                  )}
                </button>
              );
            })}
          </div>

          {filtered.length === 0 && !allowCustomOption && (
            <div className="empty-state" style={{ padding: 28 }}>
              未找到匹配的可复用资产，可点击左下角前往资产库上传或 AI 制作新资产。
            </div>
          )}
        </div>

        <div className="modal-settings-foot">
          <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
            {onOpenAssetLibrary && (
              <button
                type="button"
                className="btn"
                style={{ fontSize: 12 }}
                onClick={() => {
                  onClose();
                  onOpenAssetLibrary({
                    action:
                      defaultLaunchCat === "motion"
                        ? "extract_motion"
                        : defaultLaunchCat === "studio_backdrop"
                        ? "generate"
                        : "upload",
                    category: defaultLaunchCat,
                  });
                }}
              >
                <Plus size={13} />
                {defaultLaunchCat === "motion" ? "从视频提取 / 上传新舞步" : "去资产库上传 / AI 制作"}
              </button>
            )}
            {mode === "multi" && (
              <span style={{ fontSize: 12, color: "var(--muted)" }}>
                已选 {picked.length} 项
              </span>
            )}
          </div>
          <div style={{ display: "flex", gap: 8 }}>
            <button type="button" className="btn" onClick={onClose}>
              取消
            </button>
            <button
              type="button"
              className="btn btn-primary"
              disabled={mode === "single" && picked.length === 0}
              onClick={() => {
                onConfirm(picked);
                onClose();
              }}
            >
              <Check size={14} />
              {mode === "multi" ? `确认引用 (${picked.length})` : "确认选择"}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};
