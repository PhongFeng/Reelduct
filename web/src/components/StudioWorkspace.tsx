import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Boxes,
  Check,
  CheckCircle2,
  Code2,
  Download,
  Edit3,
  FileText,
  Film,
  Globe,
  KeyRound,
  Link2,
  Loader2,
  Music,
  PackagePlus,
  Play,
  Plus,
  RotateCcw,
  Save,
  Search,
  Send,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  Trash2,
  Upload,
  X,
} from "lucide-react";
import {
  api,
  type AspectRatioSpec,
  type Artifact,
  type AssetCategory,
  type AssetItem,
  type ComputeNode,
  type NativeVideoModelSpec,
  type ProjectDetail,
  type ProjectObjectsInspectResult,
  type ProjectSummary,
  type RunEvent,
  type RunOptionsPayload,
  type StoryboardDoc,
  type StoryboardScene,
  type VideoApiConfig,
  type VoicePreset,
} from "../api";
import {
  AssetPickerModal,
  assetThumbSrc,
  renderCategoryIcon,
} from "./AssetPickerModal";
import { LiveEventStream } from "./LiveEventStream";

interface Props {
  isActive?: boolean;
  selectedParadigm: string;
  onSelectParadigm: (code: string) => void;
  projects: ProjectSummary[];
  voices: VoicePreset[];
  aspectRatios: AspectRatioSpec[];
  nativeVideoModels: NativeVideoModelSpec[];
  videoApiConfig?: VideoApiConfig;
  nodes: ComputeNode[];
  assets: AssetItem[];
  pendingAssetToUse?: AssetItem | null;
  onConsumePendingAsset?: () => void;
  onOpenAssetLibrary: (launch?: { action?: "upload" | "generate" | "extract_motion"; category?: AssetCategory }) => void;
  onRefreshAssets: () => Promise<void>;
  onOpenNodeDrawer: () => void;
  onRefreshProjects: () => Promise<void>;
}

function formatSizeMb(bytes?: number | null): string {
  if (!bytes || bytes <= 0) return "";
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

const PROGRAMMATIC_STARTERS = [
  {
    title: "AI 科普动画",
    prompt:
      "策划一条科技科普动画视频，用动态架构图与对比数据讲清楚「为什么代码程序化视频比纯端到端生成更适合做数据可视化、产品演示和知识讲解」，全中文自然口播与底部字幕。",
  },
  {
    title: "产品架构与价值演示",
    prompt:
      "策划一条产品发布演示视频，清晰呈现「创意输入 → 脚本审批 → 语音驱动帧长与代码动效精准成片」的工作流优势与核心价值指标，节奏干练有说服力。",
  },
  {
    title: "年度增长数据简报",
    prompt:
      "策划一条数据可视化简报视频，展示 Q1 至 Q4 月活增长趋势（12万 → 28万 → 54万 → 96万）与核心留存指标卡片，带数字滚动动画与清晰商业结论。",
  },
];

const NATIVE_STARTERS = [
  {
    title: "极简美学产品广告",
    prompt:
      "策划一条 10 秒电影级产品广告短片：清晨柔和阳光洒在极简磨砂玻璃桌面上，一杯手冲精品咖啡升起细腻蒸汽，特写慢动作水珠沿琥珀色玻璃杯滑落，镜头缓缓环绕推进，温暖高定胶片质感，带清脆环境音与倒咖啡声。",
  },
  {
    title: "未来城市概念预告",
    prompt:
      "策划一条 2 镜头科幻影视概念短片：第一镜航拍薄雾中的未来生态摩天城市与空中悬浮轻轨穿行在金色晨光间；第二镜切入近景，玻璃幕墙反射云海流光，宏大电影配乐与轻柔风声氛围。",
  },
  {
    title: "微距自然治愈短片",
    prompt:
      "策划一条 8 秒一镜到底微距自然短片：雨后森林苔藓上晶莹露珠在微风中轻轻晃动，柔和丁达尔光穿透树叶洒下，浅景深电影摄影机缓慢推近，伴随清脆水滴与林间鸟鸣原生音效。",
  },
];

const ORCHESTRATION_STARTERS = [
  {
    title: "3D 可爱机器人科普短片",
    prompt:
      "制作一条 3D 风格化动画短片：主角是一个圆润白蓝配色的桌面小机器人「小导」（带青色发光眼屏、灵活机械臂与悬浮天线），站在温暖明亮的木质创客工作台上，向观众挥手介绍 AI 如何从概念图一步步完成 3D 建模、骨骼绑定和实时渲染，全中文自然口播与电影感缓推运镜。",
  },
  {
    title: "科幻机甲亮相演示",
    prompt:
      "制作一条科幻 3D 机甲展示短片：一台多部件钛灰与亮橙配色的双足探索机甲立于科幻实验室圆形升降台上，从暗调逆光缓缓点亮胸口能源核心，镜头低机位环绕推进，机甲抬起右臂致意并展示液压关节细节，搭配沉稳中文旁白解说。",
  },
  {
    title: "极简工业设计微缩片",
    prompt:
      "制作一条高端工业设计 3D 演示短片：在柔光建筑微缩展台上，一款透明磨砂与拉丝金属结合的未来桌面智能音箱随声波缓缓悬浮展开音腔结构，镜头从特写缓慢拉远至全景环绕，呈现细腻 PBR 材质光影与中文产品解说。",
  },
];

const VIDEO_EDITING_STARTERS = [
  {
    title: "全面画质与音画精修",
    prompt:
      "对源视频做专业后期增强：去除低频噪声并将人声归一至广播级 -16 LUFS，采用暖调电影感调色与适度清晰度锐化，提炼精炼中文字幕烧录至底部安全区，输出流畅高清成片。",
  },
  {
    title: "横屏转竖屏 9:16 社媒二创",
    prompt:
      "将这条视频重构为适合短视频平台的 9:16 竖屏（保留主体并使用高质感模糊背景填充避免裁切关键内容），提炼高能精华片段，叠加醒目爆款中文字幕并增强色彩对比度。",
  },
  {
    title: "高能精剪 + AI 声纹重配解说",
    prompt:
      "自动剪除原片冗余静音停顿，精选核心画面片段，按画面节奏改写精炼中文口播脚本并用本地 Qwen3-TTS 音色重新配音（同时保留轻微原声氛围），烧录清爽中文字幕。",
  },
];

const DIGITAL_HUMAN_STARTERS = [
  {
    title: "星野樱 · 科技演播室产品发布",
    prompt:
      "在现代科技胡桃木格栅演播室里，由虚拟主播星野樱开场微笑挥手问好，介绍 Reelduct 虚拟数字人制片工作流与本地 Qwen3-TTS 音色一致化能力，提到「三大亮点」时配合计数手势与指向悬浮玻璃大屏 display_01，最后微笑致谢。",
  },
  {
    title: "晴川莲 · 温暖书房深度分享",
    prompt:
      "在温暖书架办公室 4K 虚化影棚中，由虚拟主播晴川莲自然开场问好，分享「为什么 4K 虚拟制片摄影棚搭配本地算力能让创作者高效产出高质量口播内容」，讲到核心观点时配合开放式双手讲解手势，全程精准中文口型与电影感浅景深。",
  },
  {
    title: "极简发布会 · 旗舰双机位宣讲",
    prompt:
      "在极简 Apple Keynote 风格影棚舞台前采用双机位中景与近景切换，虚拟主播干练介绍新一代本地算力 AI 视频制片工作站：零云端排队、声纹高度一致、支持上传自定义 .vrm 模型跨影棚长期复用。",
  },
];

const DIGITAL_HUMAN_DANCE_STARTERS = [
  {
    title: "林岚 · 霓虹赛博舞台热舞 MV",
    prompt:
      "在霓虹赛博镜面舞台上，由双马尾潮酷虚拟偶像林岚跟随电子舞曲节拍表演充满活力的节奏热舞，启用发丝与短裙物理惯性烘焙、BPM 节拍多机位自动切换与双色轮廓光脉冲，呈现惊艳的 3D 偶像打歌 MV 质感。",
  },
  {
    title: "暖金演艺厅 · 魅力爵士律动",
    prompt:
      "在暖金高定演艺舞台上，虚拟偶像随慵懒动感的爵士节拍起舞，采用丝滑 3/4 环绕运镜与 f/2.4 浅景深表情特写，凸显人物精致造型、发丝顺滑甩动与暖金光影氛围。",
  },
  {
    title: "韩流纯白棚 · 9:16 竖屏直拍",
    prompt:
      "在韩流打歌纯白无影棚里，以竖屏 9:16 偶像直拍视角完整呈现虚拟偶像全身热舞与精准卡点律动，明亮均匀的时尚打光充分展现服装质感与灵动眼神微笑。",
  },
];

const DANCE_STAGE_LABELS: Record<string, string> = {
  cyber_neon_stage: "霓虹赛博镜面舞台",
  golden_cabaret_stage: "暖金高定演艺舞台",
  kpop_white_cyc: "韩流打歌纯白棚",
  custom_3d: "定制 3D 舞台",
};

const DANCE_CAM_LABELS: Record<string, string> = {
  beat_auto: "BPM 节拍多机位",
  orbit_full: "3/4 丝滑环绕",
  front_idol: "正面偶像直拍",
  vmd_camera: "VMD 原镜头",
};

const PUBLIC_TAGS = ["虚拟偶像MV", "数字人口播", "视频增强", "3D 动画", "产品演示", "科技科普", "数据简报", "广告短片", "影视概念", "品牌宣发", "创意动画"];

const PROJECT_STATUS_META: Record<string, { label: string; dot: string; badge: string }> = {
  script_review: { label: "脚本待审批", dot: "dot-amber", badge: "badge-amber" },
  queued: { label: "排队中", dot: "dot-amber", badge: "badge-amber" },
  running: { label: "执行中", dot: "dot-amber", badge: "badge-amber" },
  ready: { label: "已成片", dot: "dot-green", badge: "badge-active" },
  failed: { label: "执行异常", dot: "dot-red", badge: "badge-red" },
  idle: { label: "待命", dot: "dot-muted", badge: "" },
};

const DEFAULT_NATIVE_MODELS: NativeVideoModelSpec[] = [
  {
    id: "happywan",
    label: "HappyWan · 旗舰全能音画",
    family: "happywan",
    qoder_model_id: "video_happywan",
    dashscope_model_id: "happywan",
    max_duration_sec: 45,
    description: "原生音画同步与多镜头叙事表现优异",
  },
  {
    id: "happywan_prime",
    label: "HappyWan Prime · 精修电影版",
    family: "happywan",
    qoder_model_id: "video_happywan_prime",
    dashscope_model_id: "happywan-prime",
    max_duration_sec: 45,
    description: "更高画质保真与复杂镜头一致性",
  },
  {
    id: "wan",
    label: "Wan 3.0 · 通用均衡版",
    family: "wan",
    qoder_model_id: "video_wan",
    dashscope_model_id: "wan3.0-video",
    max_duration_sec: 30,
    description: "通义万相 3.0 主力文生/图生视频模型",
  },
  {
    id: "wan_prime",
    label: "Wan 3.0 Prime · 高清增强版",
    family: "wan",
    qoder_model_id: "video_wan_prime",
    dashscope_model_id: "wan3.0-video-prime",
    max_duration_sec: 30,
    description: "通义万相 3.0 高精版本",
  },
];

function formatBackendBadge(cliBackend?: string): string {
  if (cliBackend === "antigravity") return "Antigravity";
  if (cliBackend === "qoder") return "Qoder CN";
  if (cliBackend === "direct_api") return "API 直连";
  if (cliBackend && cliBackend !== "codex") return cliBackend;
  return "Codex";
}

function formatParadigmShort(paradigm: string): string {
  if (paradigm === "native_multimodal") return "原生多模态";
  if (paradigm === "agent_orchestration") return "Blender 3D";
  if (paradigm === "video_editing") return "视频编辑";
  if (paradigm === "digital_human") return "数字人";
  return "代码视频";
}

function truncateTitle20(raw: string): string {
  const clean = (raw || "").replace(/\s+/g, " ").trim();
  const chars = Array.from(clean);
  if (chars.length <= 20) return clean;
  return `${chars.slice(0, 20).join("")}…`;
}

const SCENE_LABELS: Record<string, string> = {
  tech_studio: "科技演播室",
  warm_office: "温暖书房",
  minimal_stage: "极简发布会",
  custom: "AI 定制影棚",
};

const FRAMING_LABELS: Record<string, string> = {
  half_body: "半身中景",
  close_up: "口型特写",
  dynamic_multicam: "双机位",
};

const BLENDER_STYLE_LABELS: Record<string, string> = {
  stylized_3d: "风格化 3D",
  mecha_scifi: "科幻机甲",
  product_arch: "产品微缩",
  lowpoly_explainer: "低多边形",
};

const QUALITY_LABELS: Record<string, string> = {
  preview: "快速预览",
  standard: "标准画质",
  cinema: "1080p 精渲",
};

const EDIT_GOAL_LABELS: Record<string, string> = {
  auto_enhance: "全面精修",
  social_reframe: "横转竖二创",
  highlight_cut: "高能精剪",
  dub_and_subtitle: "重配解说",
  clean_watermark: "去水印修复",
};

const COLOR_GRADE_LABELS: Record<string, string> = {
  natural_clean: "清透自然",
  warm_cinema: "暖调电影",
  cool_tech: "冷调科技",
  vivid_commercial: "鲜明商业",
  none: "原片色彩",
};

const EDIT_AUDIO_LABELS: Record<string, string> = {
  enhance_original: "原声增强",
  keep_original: "保留原声",
  voiceover_duck: "压原声+配音",
  dub_replace: "替换配音",
};

const SUBTITLE_STYLE_LABELS: Record<string, string> = {
  clean_zh: "清爽字幕",
  viral_bold: "爆款大字",
  bilingual: "中英双语",
  none: "无字幕",
};

const NATIVE_AUDIO_LABELS: Record<string, string> = {
  native_audio: "原生音画",
  tts_voiceover: "叠加配音",
  silent: "无声画面",
};

export const StudioWorkspace: React.FC<Props> = React.memo(({
  isActive = true,
  selectedParadigm,
  onSelectParadigm: _onSelectParadigm,
  projects,
  voices,
  aspectRatios,
  nativeVideoModels,
  videoApiConfig,
  nodes,
  assets,
  pendingAssetToUse,
  onConsumePendingAsset,
  onOpenAssetLibrary,
  onRefreshAssets,
  onOpenNodeDrawer,
  onRefreshProjects,
}) => {
  const filteredProjects = useMemo(
    () => projects.filter((p) => p.paradigm === selectedParadigm),
    [projects, selectedParadigm]
  );

  const [selectedId, setSelectedId] = useState<string | null>(() => {
    const first = projects.find((p) => p.paradigm === selectedParadigm);
    return first?.id ?? null;
  });
  const [detail, setDetail] = useState<ProjectDetail | null>(null);
  const [loadingSources, setLoadingSources] = useState(false);
  const [videoQuality, setVideoQuality] = useState<"web" | "original">("web");
  const [qualitySwitching, setQualitySwitching] = useState(false);

  const detailCacheRef = useRef<Map<string, { detail: ProjectDetail; updatedAt: string }>>(new Map());
  const lastSelectedByParadigmRef = useRef<Record<string, string | null>>({});
  const prevParadigmRef = useRef<string>(selectedParadigm);
  const intentionalNewRef = useRef<boolean>(false);
  const loadSeqRef = useRef(0);
  const abortRef = useRef<AbortController | null>(null);
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const pendingResumeRef = useRef<{ time: number; shouldPlay: boolean } | null>(null);
  const [liveEvents, setLiveEvents] = useState<RunEvent[]>([]);
  const [prompt, setPrompt] = useState("");
  const [aspectRatio, setAspectRatio] = useState<"16:9" | "9:16" | "3:4">("16:9");
  const [voice, setVoice] = useState("Vivian");
  const [voiceInstruct, setVoiceInstruct] = useState("清晰自然、节奏明快且有重点强调的科技解说语气");

  // Programmatic & Orchestration CLI state (remembers preferred Agent across new projects)
  const [cliBackend, setCliBackend] = useState<string>(() => {
    try {
      const saved = window.localStorage.getItem("reelduct_preferred_cli") || "";
      if (saved && saved !== "qoder") return saved;
    } catch {
      // ignore storage errors
    }
    return "codex";
  });
  const [model, setModel] = useState("");
  const [reasoningEffort, setReasoningEffort] = useState<"low" | "medium" | "high">("medium");
  const [switchingAgent, setSwitchingAgent] = useState(false);

  // Native Multimodal state
  const [qoderModel, setQoderModel] = useState("Qwen4-Max");
  const [videoProvider, setVideoProvider] = useState<"qoder_agent" | "direct_api">(() =>
    videoApiConfig?.configured ? "direct_api" : "qoder_agent"
  );
  const [videoModel, setVideoModel] = useState<"happywan" | "happywan_prime" | "wan" | "wan_prime">("happywan");
  const [videoResolution, setVideoResolution] = useState<"720P" | "1080P">("720P");
  const [nativeAudioMode, setNativeAudioMode] = useState<"native_audio" | "tts_voiceover" | "silent">("native_audio");

  // Blender 5.3 3D Orchestration state
  const [blenderStyle, setBlenderStyle] = useState<"stylized_3d" | "mecha_scifi" | "product_arch" | "lowpoly_explainer">("stylized_3d");
  const [conceptImageSource, setConceptImageSource] = useState<"auto" | "codex_native" | "token_plan" | "skip">("auto");
  const [imageModel, setImageModel] = useState<"qwen-image-3.0-pro" | "wan2.7-image-pro">("qwen-image-3.0-pro");
  const [blenderRenderEngine, setBlenderRenderEngine] = useState<"CYCLES" | "EEVEE">("CYCLES");
  const [blenderQuality, setBlenderQuality] = useState<"preview" | "standard" | "cinema">("standard");
  const [blenderFps, setBlenderFps] = useState<number>(24);
  const [enableSubtitles, setEnableSubtitles] = useState<boolean>(true);
  const [referenceAssetIds, setReferenceAssetIds] = useState<string[]>([]);

  // Video Editing & Enhancement state (URL via yt-dlp / Direct HTTP OR local upload)
  const [sourceMode, setSourceMode] = useState<"url" | "upload">("url");
  const [sourceUrl, setSourceUrl] = useState("");
  const [sourceUploadId, setSourceUploadId] = useState("");
  const [sourceFilename, setSourceFilename] = useState("");
  const [sourceUploadSizeMb, setSourceUploadSizeMb] = useState<number>(0);
  const [uploadingVideo, setUploadingVideo] = useState(false);
  const [downloaderPlugin, setDownloaderPlugin] = useState<string>("auto");
  const [editGoalPreset, setEditGoalPreset] = useState<
    "auto_enhance" | "social_reframe" | "highlight_cut" | "dub_and_subtitle" | "clean_watermark"
  >("auto_enhance");
  const [colorGradePreset, setColorGradePreset] = useState<
    "natural_clean" | "warm_cinema" | "cool_tech" | "vivid_commercial" | "none"
  >("natural_clean");
  const [enableDenoise, setEnableDenoise] = useState<boolean>(false);
  const [enableStabilize, setEnableStabilize] = useState<boolean>(false);
  const [autoRemoveSilence, setAutoRemoveSilence] = useState<boolean>(false);
  const [editAudioMode, setEditAudioMode] = useState<
    "enhance_original" | "keep_original" | "dub_replace" | "voiceover_duck"
  >("enhance_original");
  const [subtitleStyle, setSubtitleStyle] = useState<"clean_zh" | "viral_bold" | "bilingual" | "none">("clean_zh");

  // Virtual Digital Human (VRoid .vrm + Custom .vrm/.glb/.fbx + 2.5D 4K Virtual Production Studio) state
  const [avatarType, setAvatarType] = useState<"vrm_virtual" | "custom_upload" | "gnm_legacy">("vrm_virtual");
  const [avatarId, setAvatarId] = useState("vroid_sakura");
  const [avatarUploadId, setAvatarUploadId] = useState("");
  const [avatarUploadFilename, setAvatarUploadFilename] = useState("");
  const [uploadingAvatar, setUploadingAvatar] = useState(false);
  const [avatarGender, setAvatarGender] = useState<"female" | "male" | "neutral">("female");
  const [avatarOutfit, setAvatarOutfit] = useState("smart_casual");
  const [dhSceneTemplate, setDhSceneTemplate] = useState<string>("tech_studio");
  const [dhScenePrompt, setDhScenePrompt] = useState("");
  const [dhFraming, setDhFraming] = useState<"half_body" | "close_up" | "dynamic_multicam">("half_body");
  const [dhRenderEngine, setDhRenderEngine] = useState<"CYCLES" | "EEVEE">("EEVEE");
  const [dhQuality, setDhQuality] = useState<"preview" | "standard" | "cinema">("standard");
  const [dhFps, setDhFps] = useState<number>(24);
  const [dhSpeechSpeed, setDhSpeechSpeed] = useState<number>(1.0);
  const [dhMode, setDhMode] = useState<"speech" | "dance">("speech");
  const [danceMotionId, setDanceMotionId] = useState<string>("");
  const [danceStageTemplate, setDanceStageTemplate] = useState<
    "cyber_neon_stage" | "golden_cabaret_stage" | "kpop_white_cyc" | "custom_3d"
  >("cyber_neon_stage");
  const [danceCameraMode, setDanceCameraMode] = useState<"beat_auto" | "orbit_full" | "front_idol" | "vmd_camera">(
    "beat_auto"
  );
  const [danceEnablePhysics, setDanceEnablePhysics] = useState<boolean>(true);
  const [danceBgmUploadId, setDanceBgmUploadId] = useState<string>("");
  const [danceBgmFilename, setDanceBgmFilename] = useState<string>("");
  const [uploadingBgm, setUploadingBgm] = useState<boolean>(false);
  const [danceMaxDurationSec, setDanceMaxDurationSec] = useState<number>(12);

  // Parameter Settings Modal & Visual Asset Picker state
  const [showSettingsModal, setShowSettingsModal] = useState(false);
  const [pickerTarget, setPickerTarget] = useState<null | "dh_avatar" | "dh_studio" | "dh_motion" | "orch_refs">(null);

  // Extract 3D Asset from Project Modal state
  const [showExtractModal, setShowExtractModal] = useState(false);
  const [inspectLoading, setInspectLoading] = useState(false);
  const [inspectResult, setInspectResult] = useState<ProjectObjectsInspectResult | null>(null);
  const [inspectError, setInspectError] = useState("");
  const [extractName, setExtractName] = useState("");
  const [extractCategory, setExtractCategory] = useState<"character_3d" | "scene_3d" | "prop">("character_3d");
  const [extractScope, setExtractScope] = useState<"characters" | "environment" | "all" | "objects">("characters");
  const [extractSelectedObjects, setExtractSelectedObjects] = useState<string[]>([]);
  const [extractObjFilter, setExtractObjFilter] = useState("");
  const [extractSummary, setExtractSummary] = useState("");
  const [extractSubmitting, setExtractSubmitting] = useState(false);
  const [extractSuccessMsg, setExtractSuccessMsg] = useState("");

  useEffect(() => {
    if (!showSettingsModal) return;
    const onKey = (ev: KeyboardEvent) => {
      if (ev.key === "Escape") setShowSettingsModal(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [showSettingsModal]);

  const [submitting, setSubmitting] = useState(false);
  const [approving, setApproving] = useState(false);
  const [savingScript, setSavingScript] = useState(false);
  const [error, setError] = useState("");
  const [inspectorTab, setInspectorTab] = useState<"storyboard" | "code" | "qc">("storyboard");
  const [selectedArtifactId, setSelectedArtifactId] = useState<string | null>(null);
  const [selectedCodeFile, setSelectedCodeFile] = useState<string>("");

  // In-page script editor state
  const [editingScript, setEditingScript] = useState(false);
  const [draftDoc, setDraftDoc] = useState<StoryboardDoc | null>(null);

  // Follow-up mode toggle when project already has video
  const [followupMode, setFollowupMode] = useState<"script" | "render">("script");

  // Publish modal state (clean external title / tag / summary)
  const [showPublishModal, setShowPublishModal] = useState(false);
  const [pubTitle, setPubTitle] = useState("");
  const [pubTag, setPubTag] = useState("产品演示");
  const [pubSummary, setPubSummary] = useState("");
  const [pubSaving, setPubSaving] = useState(false);

  // Mobile pane switcher
  const [mobilePane, setMobilePane] = useState<"projects" | "chat" | "preview">("chat");

  const activeParadigm = detail?.project?.paradigm || selectedParadigm || "programmatic_code";
  const isNative = activeParadigm === "native_multimodal";
  const isOrchestration = activeParadigm === "agent_orchestration";
  const isEditing = activeParadigm === "video_editing";
  const isDigitalHuman = activeParadigm === "digital_human";
  const isProgrammatic = activeParadigm === "programmatic_code";
  const isDanceMode = isDigitalHuman && dhMode === "dance";
  const videoModelsList = nativeVideoModels.length > 0 ? nativeVideoModels : DEFAULT_NATIVE_MODELS;

  const onlineNode = nodes.find((n) => n.online) || nodes[0] || null;
  const hasOnlineNode = nodes.some((n) => n.online);
  const cliBackends = onlineNode?.capabilities?.cli_backends || [];
  const orchestratorClis =
    onlineNode?.capabilities?.orchestrator_clis && onlineNode.capabilities.orchestrator_clis.length > 0
      ? onlineNode.capabilities.orchestrator_clis
      : cliBackends;
  const activeCliPool = isOrchestration || isEditing || isDigitalHuman ? orchestratorClis : cliBackends;
  const downloaderPlugins = onlineNode?.capabilities?.downloader_plugins || [];
  const nodeAvatars = onlineNode?.capabilities?.avatars || [];
  const activeBackendInfo = activeCliPool.find((b) => b.id === cliBackend) || null;
  const qoderBackendInfo = cliBackends.find((b) => b.id === "qoder") || null;
  const availableModels = activeBackendInfo?.models || [];
  const qoderAvailableModels = qoderBackendInfo?.models || [
    { id: "Qwen4-Max", label: "Qwen4-Max" },
    { id: "Auto", label: "Auto" },
    { id: "DeepSeek-V4-Pro", label: "DeepSeek-V4-Pro" },
    { id: "MiniMax-M4", label: "MiniMax-M4" },
  ];
  const resolvedDefaultModel =
    activeBackendInfo?.default_model ||
    (cliBackend === "codex" ? onlineNode?.capabilities?.codex_default_model || "gpt-6.3-astra" : "");

  const directApiConfigured = Boolean(
    videoApiConfig?.configured || nodes.some((n) => n.online && n.capabilities?.direct_video_api_configured)
  );

  // Consume one-click "Use this asset in Studio" handoff from Asset Library
  useEffect(() => {
    if (!pendingAssetToUse) return;
    intentionalNewRef.current = true;
    abortRef.current?.abort();
    loadSeqRef.current += 1;
    setSelectedId(null);
    setDetail(null);
    setLiveEvents([]);
    setDraftDoc(null);
    setEditingScript(false);
    setError("");
    if (pendingAssetToUse.category === "avatar") {
      setAvatarType("vrm_virtual");
      setAvatarId(pendingAssetToUse.id);
      if (pendingAssetToUse.default_voice) setVoice(pendingAssetToUse.default_voice);
    } else if (pendingAssetToUse.category === "studio_backdrop") {
      setDhMode("speech");
      setDhSceneTemplate(pendingAssetToUse.id);
    } else if (pendingAssetToUse.category === "motion") {
      setDhMode("dance");
      setDanceMotionId(pendingAssetToUse.id);
      if (cliBackend === "qoder") {
        setCliBackend("codex");
        setModel("");
      }
      if (avatarId === "vroid_sakura" && assets.some((a) => a.id === "vroid_ren")) {
        setAvatarId("vroid_ren");
      }
    } else {
      setReferenceAssetIds([pendingAssetToUse.id]);
    }
    setMobilePane("chat");
    onConsumePendingAsset?.();
  }, [pendingAssetToUse, onConsumePendingAsset]);

  // Pause studio player whenever view becomes hidden (switching to Assets or Showcase)
  useEffect(() => {
    if (!isActive && videoRef.current && !videoRef.current.paused) {
      videoRef.current.pause();
    }
  }, [isActive]);

  const applyProjectDetail = useCallback((data: ProjectDetail) => {
    setDetail(data);
    setLiveEvents(data.latest_events || []);
    setAspectRatio(data.project.aspect_ratio);
    setVoice(data.project.voice);
    if (data.project.voice_instruct) setVoiceInstruct(data.project.voice_instruct);
    if (data.project.paradigm === "native_multimodal") {
      setQoderModel(data.project.model || "Qwen4-Max");
      if (data.project.video_provider) setVideoProvider(data.project.video_provider);
      if (data.project.video_model) setVideoModel(data.project.video_model);
      if (data.project.video_resolution) setVideoResolution(data.project.video_resolution);
      if (data.project.native_audio_mode) setNativeAudioMode(data.project.native_audio_mode);
    } else if (data.project.paradigm === "agent_orchestration") {
      setCliBackend(data.project.cli_backend || "codex");
      setModel(data.project.model || "");
      if (data.project.reasoning_effort) setReasoningEffort(data.project.reasoning_effort);
      if (data.project.blender_style) setBlenderStyle(data.project.blender_style);
      if (data.project.concept_image_source) setConceptImageSource(data.project.concept_image_source);
      if (data.project.image_model) setImageModel(data.project.image_model);
      if (data.project.blender_render_engine) setBlenderRenderEngine(data.project.blender_render_engine);
      if (data.project.blender_quality) setBlenderQuality(data.project.blender_quality);
      if (typeof data.project.enable_subtitles === "boolean") setEnableSubtitles(data.project.enable_subtitles);
      if (data.project.fps) setBlenderFps(data.project.fps);
      setReferenceAssetIds(
        Array.isArray(data.project.reference_asset_ids) ? data.project.reference_asset_ids : []
      );
    } else if (data.project.paradigm === "video_editing") {
      setCliBackend(data.project.cli_backend || "codex");
      setModel(data.project.model || "");
      if (data.project.reasoning_effort) setReasoningEffort(data.project.reasoning_effort);
      setSourceUrl(data.project.source_url || "");
      setSourceUploadId(data.project.source_upload_id || "");
      setSourceFilename(data.project.source_filename || "");
      setSourceMode(data.project.source_upload_id ? "upload" : "url");
      setDownloaderPlugin(data.project.downloader_plugin || "auto");
      if (data.project.edit_goal_preset) setEditGoalPreset(data.project.edit_goal_preset);
      if (data.project.color_grade_preset) setColorGradePreset(data.project.color_grade_preset);
      setEnableDenoise(Boolean(data.project.enable_denoise));
      setEnableStabilize(Boolean(data.project.enable_stabilize));
      setAutoRemoveSilence(Boolean(data.project.auto_remove_silence));
      if (data.project.edit_audio_mode) setEditAudioMode(data.project.edit_audio_mode);
      if (data.project.subtitle_style) setSubtitleStyle(data.project.subtitle_style);
    } else if (data.project.paradigm === "digital_human") {
      setCliBackend(data.project.cli_backend || "codex");
      setModel(data.project.model || "");
      if (data.project.reasoning_effort) setReasoningEffort(data.project.reasoning_effort);
      const safeType = data.project.avatar_type === "custom_upload" ? "custom_upload" : "vrm_virtual";
      setAvatarType(safeType);
      setAvatarId(
        data.project.avatar_id && !data.project.avatar_id.startsWith("mpfb_")
          ? data.project.avatar_id
          : "vroid_sakura"
      );
      setAvatarUploadId(data.project.avatar_upload_id || "");
      setAvatarUploadFilename(data.project.avatar_upload_filename || "");
      if (data.project.avatar_gender) setAvatarGender(data.project.avatar_gender);
      setAvatarOutfit(data.project.avatar_outfit || "smart_casual");
      if (data.project.dh_scene_template) setDhSceneTemplate(data.project.dh_scene_template);
      setDhScenePrompt(data.project.dh_scene_prompt || "");
      if (data.project.dh_framing) setDhFraming(data.project.dh_framing);
      if (data.project.dh_render_engine) setDhRenderEngine(data.project.dh_render_engine);
      if (data.project.dh_quality) setDhQuality(data.project.dh_quality);
      if (typeof data.project.enable_subtitles === "boolean") setEnableSubtitles(data.project.enable_subtitles);
      if (data.project.fps) setDhFps(data.project.fps);
      if (data.project.dh_speech_speed) setDhSpeechSpeed(data.project.dh_speech_speed);
      setDhMode(data.project.dh_mode === "dance" ? "dance" : "speech");
      setDanceMotionId(data.project.dance_motion_id || "");
      if (data.project.dance_stage_template) setDanceStageTemplate(data.project.dance_stage_template);
      if (data.project.dance_camera_mode) setDanceCameraMode(data.project.dance_camera_mode);
      setDanceEnablePhysics(data.project.dance_enable_physics !== false);
      setDanceBgmUploadId(data.project.dance_bgm_upload_id || "");
      setDanceBgmFilename(data.project.dance_bgm_filename || "");
      if (data.project.dance_max_duration_sec) setDanceMaxDurationSec(data.project.dance_max_duration_sec);
    } else {
      if (data.project.cli_backend === "codex" || data.project.cli_backend === "antigravity") {
        setCliBackend(data.project.cli_backend);
      }
      setModel(data.project.model || "");
      if (data.project.reasoning_effort) setReasoningEffort(data.project.reasoning_effort);
    }
    setSelectedArtifactId((prev) =>
      data.artifacts.some((a) => a.id === prev) ? prev : data.artifacts[0]?.id ?? null
    );
    if (data.latest_sources) {
      const files = Object.keys(data.latest_sources);
      setSelectedCodeFile((prev) => (files.includes(prev) ? prev : files[0] || ""));
    }
    setDraftDoc(data.latest_storyboard ? JSON.parse(JSON.stringify(data.latest_storyboard)) : null);
    setEditingScript(false);
    setFollowupMode(
      data.artifacts.length > 0 &&
        (data.project.paradigm === "programmatic_code" ||
          data.project.paradigm === "agent_orchestration" ||
          data.project.paradigm === "video_editing" ||
          data.project.paradigm === "digital_human")
        ? "render"
        : "script"
    );
    if (data.project.status === "script_review") {
      setInspectorTab("storyboard");
    }
  }, []);

  // Keep left-rail selection isolated per paradigm without overriding intentional "New Project" mode
  useEffect(() => {
    if (
      selectedParadigm !== "programmatic_code" &&
      selectedParadigm !== "native_multimodal" &&
      selectedParadigm !== "agent_orchestration" &&
      selectedParadigm !== "video_editing" &&
      selectedParadigm !== "digital_human"
    ) {
      return;
    }

    const paradigmChanged = prevParadigmRef.current !== selectedParadigm;
    if (paradigmChanged) {
      prevParadigmRef.current = selectedParadigm;
      if (videoRef.current && !videoRef.current.paused) {
        videoRef.current.pause();
      }
      if (intentionalNewRef.current) {
        intentionalNewRef.current = false;
        lastSelectedByParadigmRef.current[selectedParadigm] = null;
        return;
      }
      const hasRemembered = Object.prototype.hasOwnProperty.call(
        lastSelectedByParadigmRef.current,
        selectedParadigm
      );
      const remembered = lastSelectedByParadigmRef.current[selectedParadigm];
      const nextId = hasRemembered
        ? remembered && filteredProjects.some((p) => p.id === remembered)
          ? remembered
          : remembered === null
          ? null
          : filteredProjects[0]?.id ?? null
        : filteredProjects[0]?.id ?? null;

      setSelectedId(nextId);
      setError("");
      if (!nextId) {
        abortRef.current?.abort();
        loadSeqRef.current += 1;
        setDetail(null);
        setLiveEvents([]);
        setDraftDoc(null);
        setEditingScript(false);
      } else {
        const cached = detailCacheRef.current.get(nextId);
        if (cached) {
          applyProjectDetail(cached.detail);
        } else {
          setDetail(null);
          setLiveEvents([]);
          setDraftDoc(null);
          setEditingScript(false);
        }
      }
      return;
    }

    // Same paradigm: if user is intentionally creating a new project (selectedId === null), never override it.
    if (selectedId === null) {
      return;
    }
    // If the currently selected project no longer exists in this paradigm (e.g. deleted), fall back cleanly.
    const stillExists = filteredProjects.some((p) => p.id === selectedId);
    if (!stillExists) {
      const nextId = filteredProjects[0]?.id ?? null;
      lastSelectedByParadigmRef.current[selectedParadigm] = nextId;
      setSelectedId(nextId);
      if (!nextId) {
        abortRef.current?.abort();
        loadSeqRef.current += 1;
        setDetail(null);
        setLiveEvents([]);
        setDraftDoc(null);
        setEditingScript(false);
      }
    }
  }, [selectedParadigm, filteredProjects, applyProjectDetail]);

  const loadDetail = useCallback(
    async (pid: string, opts?: { force?: boolean }) => {
      const cachedProj = projects.find((p) => p.id === pid);
      const cachedEntry = detailCacheRef.current.get(pid);
      const isFreshCache =
        !opts?.force &&
        cachedEntry &&
        cachedProj &&
        cachedEntry.updatedAt === cachedProj.updated_at &&
        cachedEntry.detail.project.status !== "queued" &&
        cachedEntry.detail.project.status !== "running";

      if (cachedEntry) {
        applyProjectDetail(cachedEntry.detail);
      }
      if (isFreshCache) {
        return;
      }

      abortRef.current?.abort();
      const controller = new AbortController();
      abortRef.current = controller;
      const seq = ++loadSeqRef.current;

      try {
        const data = await api.getProject(pid, {
          includeSources: false,
          eventsLimit: 120,
          signal: controller.signal,
        });
        if (seq !== loadSeqRef.current) return;
        const prevSources =
          cachedEntry && cachedEntry.detail.artifacts[0]?.id === data.artifacts[0]?.id
            ? cachedEntry.detail.latest_sources
            : null;
        const merged: ProjectDetail = {
          ...data,
          latest_sources: data.latest_sources ?? prevSources,
        };
        detailCacheRef.current.set(pid, { detail: merged, updatedAt: merged.project.updated_at });
        applyProjectDetail(merged);
        if (cachedProj && cachedProj.status !== merged.project.status) {
          void onRefreshProjects();
        }
      } catch (err) {
        if ((err as { name?: string })?.name === "AbortError") return;
        if (seq !== loadSeqRef.current) return;
        setError(err instanceof Error ? err.message : "加载项目失败");
      }
    },
    [projects, applyProjectDetail, onRefreshProjects]
  );

  useEffect(() => {
    if (selectedId) {
      lastSelectedByParadigmRef.current[selectedParadigm] = selectedId;
      void loadDetail(selectedId);
    } else {
      abortRef.current?.abort();
      setDetail(null);
      setLiveEvents([]);
      setDraftDoc(null);
      setEditingScript(false);
    }
  }, [selectedId]);

  const latestRun = detail?.runs?.[0] ?? null;
  const isRunActive = Boolean(latestRun && (latestRun.status === "queued" || latestRun.status === "running"));

  useEffect(() => {
    if (!latestRun || !isRunActive) return;
    const runId = latestRun.id;
    const es = new EventSource(`/api/studio/runs/${runId}/stream?after_seq=0`);

    es.addEventListener("log", (evt) => {
      try {
        const parsed = JSON.parse((evt as MessageEvent).data) as RunEvent;
        setLiveEvents((prev) => {
          if (prev.some((x) => x.seq === parsed.seq)) return prev;
          return [...prev, parsed];
        });
        setDetail((prev) => {
          if (!prev) return prev;
          const nextRuns = prev.runs.map((r) =>
            r.id === runId
              ? {
                  ...r,
                  stage: parsed.stage || r.stage,
                  progress: parsed.progress !== null ? parsed.progress : r.progress,
                  status: r.status === "queued" ? "running" : r.status,
                }
              : r
          );
          return { ...prev, runs: nextRuns };
        });
      } catch {
        // ignore parse errors
      }
    });

    es.addEventListener("done", () => {
      es.close();
      if (selectedId) {
        void loadDetail(selectedId, { force: true });
      }
      void onRefreshProjects();
    });

    return () => {
      es.close();
    };
  }, [latestRun?.id, isRunActive]);

  const selectedArtifact: Artifact | null = useMemo(() => {
    if (!detail?.artifacts?.length) return null;
    return detail.artifacts.find((a) => a.id === selectedArtifactId) || detail.artifacts[0];
  }, [detail, selectedArtifactId]);

  useEffect(() => {
    setVideoQuality("web");
    setQualitySwitching(false);
    pendingResumeRef.current = null;
  }, [selectedArtifact?.id]);

  // Lazy-load source_bundle.json only when the user opens the Code/Manifest inspector tab
  useEffect(() => {
    if (inspectorTab !== "code" || !detail || detail.latest_sources || !selectedArtifact?.source_url) {
      return;
    }
    const controller = new AbortController();
    const targetProjectId = detail.project.id;
    const sourceUrl = selectedArtifact.source_url;
    setLoadingSources(true);
    void api
      .fetchJsonUrl<Record<string, string>>(sourceUrl, controller.signal)
      .then((sources) => {
        if (controller.signal.aborted) return;
        const files = Object.keys(sources || {});
        setSelectedCodeFile((prev) => (files.includes(prev) ? prev : files[0] || ""));
        setDetail((prev) => {
          if (!prev || prev.project.id !== targetProjectId) return prev;
          const next = { ...prev, latest_sources: sources };
          detailCacheRef.current.set(targetProjectId, {
            detail: next,
            updatedAt: next.project.updated_at,
          });
          return next;
        });
      })
      .catch(() => {
        // ignore transient or aborted lazy source fetch
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoadingSources(false);
      });
    return () => {
      controller.abort();
      setLoadingSources(false);
    };
  }, [inspectorTab, detail?.project.id, detail?.latest_sources, selectedArtifact?.source_url]);

  const activePlayerSrc = selectedArtifact
    ? videoQuality === "original" || !selectedArtifact.has_web_stream
      ? selectedArtifact.video_url
      : selectedArtifact.play_url || selectedArtifact.video_url
    : "";

  const handleToggleQuality = (next: "web" | "original") => {
    if (next === videoQuality) return;
    const v = videoRef.current;
    if (v) {
      pendingResumeRef.current = { time: v.currentTime || 0, shouldPlay: !v.paused };
    }
    setQualitySwitching(true);
    setVideoQuality(next);
  };

  const selectedVoiceObj = voices.find((v) => v.id === voice);

  const buildOptions = (): RunOptionsPayload => {
    if (isNative) {
      return {
        aspect_ratio: aspectRatio,
        voice,
        language: selectedVoiceObj?.language || "Chinese",
        voice_instruct: "",
        cli_backend: "qoder",
        model: qoderModel || "Qwen4-Max",
        reasoning_effort: "medium",
        video_provider: videoProvider,
        video_model: videoModel,
        video_resolution: videoResolution,
        native_audio_mode: nativeAudioMode,
        direct_api_model_override: videoApiConfig?.default_model_override || "",
      };
    }
    if (isOrchestration) {
      return {
        aspect_ratio: aspectRatio,
        fps: blenderFps,
        voice,
        language: selectedVoiceObj?.language || "Chinese",
        voice_instruct: voiceInstruct,
        cli_backend: cliBackend || "codex",
        model,
        reasoning_effort: reasoningEffort,
        blender_style: blenderStyle,
        concept_image_source: conceptImageSource,
        image_model: imageModel,
        blender_render_engine: blenderRenderEngine,
        blender_quality: blenderQuality,
        enable_subtitles: enableSubtitles,
        reference_asset_ids: referenceAssetIds,
      };
    }
    if (isEditing) {
      return {
        aspect_ratio: aspectRatio,
        voice,
        language: selectedVoiceObj?.language || "Chinese",
        voice_instruct: voiceInstruct,
        cli_backend: cliBackend || "codex",
        model,
        reasoning_effort: reasoningEffort,
        source_url: sourceMode === "url" ? sourceUrl.trim() : "",
        source_upload_id: sourceMode === "upload" ? sourceUploadId.trim() : "",
        source_filename: sourceMode === "upload" ? sourceFilename.trim() : "",
        downloader_plugin: downloaderPlugin || "auto",
        edit_goal_preset: editGoalPreset,
        color_grade_preset: colorGradePreset,
        enable_denoise: enableDenoise,
        enable_stabilize: enableStabilize,
        auto_remove_silence: autoRemoveSilence,
        edit_audio_mode: editAudioMode,
        subtitle_style: subtitleStyle,
      };
    }
    if (isDigitalHuman) {
      return {
        aspect_ratio: aspectRatio,
        fps: dhFps,
        voice,
        language: selectedVoiceObj?.language || "Chinese",
        voice_instruct: voiceInstruct,
        cli_backend: cliBackend || "codex",
        model,
        reasoning_effort: reasoningEffort,
        enable_subtitles: enableSubtitles,
        avatar_type: avatarType,
        avatar_id: avatarId.trim() || "vroid_sakura",
        avatar_upload_id: avatarType === "custom_upload" ? avatarUploadId.trim() : "",
        avatar_upload_filename: avatarType === "custom_upload" ? avatarUploadFilename.trim() : "",
        avatar_create_prompt: "",
        avatar_gender: avatarGender,
        avatar_outfit: avatarOutfit,
        dh_scene_template: dhSceneTemplate,
        dh_backdrop_mode: "ai_virtual_studio",
        dh_scene_prompt: dhSceneTemplate === "custom" ? dhScenePrompt.trim() : "",
        dh_framing: dhFraming,
        dh_render_engine: dhRenderEngine,
        dh_quality: dhQuality,
        dh_speech_speed: dhSpeechSpeed,
        dh_mode: dhMode,
        dance_motion_id: danceMotionId || assets.find((a) => a.category === "motion" && a.status === "ready")?.id || "",
        dance_stage_template: danceStageTemplate,
        dance_camera_mode: danceCameraMode,
        dance_enable_physics: danceEnablePhysics,
        dance_bgm_upload_id: danceBgmUploadId,
        dance_bgm_filename: danceBgmFilename,
        dance_max_duration_sec: danceMaxDurationSec,
      };
    }
    return {
      aspect_ratio: aspectRatio,
      voice,
      language: selectedVoiceObj?.language || "Chinese",
      voice_instruct: voiceInstruct,
      cli_backend: cliBackend === "antigravity" ? "antigravity" : "codex",
      model,
      reasoning_effort: reasoningEffort,
    };
  };

  const handleUploadSourceVideo = async (file: File) => {
    setError("");
    setUploadingVideo(true);
    try {
      const res = await api.uploadSourceVideo(file);
      setSourceUploadId(res.upload_id);
      setSourceFilename(res.filename);
      setSourceUploadSizeMb(Number((res.size_bytes / (1024 * 1024)).toFixed(2)));
      setSourceMode("upload");
    } catch (err) {
      setError(err instanceof Error ? err.message : "上传视频失败");
    } finally {
      setUploadingVideo(false);
    }
  };

  const handleUploadAvatarAsset = async (file: File) => {
    setError("");
    setUploadingAvatar(true);
    try {
      const res = await api.uploadAvatarAsset(file);
      setAvatarUploadId(res.upload_id);
      setAvatarUploadFilename(res.filename);
      setAvatarType("custom_upload");
      const baseId = res.filename.replace(/\.[^.]+$/, "").replace(/[^a-zA-Z0-9_-]+/g, "_").slice(0, 28) || "custom_avatar";
      setAvatarId(`custom_${baseId}`);
      if (file.name.toLowerCase().endsWith(".vrm")) {
        setDhRenderEngine("EEVEE");
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "上传数字人模型失败");
    } finally {
      setUploadingAvatar(false);
    }
  };

  const handleUploadBgmAudio = async (file: File) => {
    setError("");
    setUploadingBgm(true);
    try {
      const res = await api.uploadBgmAudio(file);
      setDanceBgmUploadId(res.upload_id);
      setDanceBgmFilename(res.filename);
    } catch (err) {
      setError(err instanceof Error ? err.message : "上传背景音乐失败");
    } finally {
      setUploadingBgm(false);
    }
  };

  const handleSwitchAgent = async (nextBackend: string, nextModel = "") => {
    const cleanBackend = nextBackend.trim() || "codex";
    setCliBackend(cleanBackend);
    setModel(nextModel);
    if (!isNative && cleanBackend !== "qoder") {
      try {
        window.localStorage.setItem("reelduct_preferred_cli", cleanBackend);
      } catch {
        // ignore
      }
    }
    if (selectedId && detail && detail.project.id === selectedId && !isNative) {
      setSwitchingAgent(true);
      try {
        const res = await api.updateProject(selectedId, {
          cli_backend: cleanBackend,
          model: nextModel,
        });
        setDetail((prev) => {
          if (!prev || prev.project.id !== selectedId) return prev;
          const updated = { ...prev, project: res.project };
          detailCacheRef.current.set(selectedId, { detail: updated, updatedAt: res.project.updated_at });
          return updated;
        });
      } catch {
        // local state still applied for next submit/approve
      } finally {
        setSwitchingAgent(false);
      }
    }
  };

  const handleResumeRun = async (overrideBackend?: string) => {
    if (!detail || !latestRun || isRunActive || submitting || approving) return;
    setError("");
    const targetBackend = overrideBackend || cliBackend;
    const targetModel = overrideBackend && overrideBackend !== cliBackend ? "" : model;
    if (overrideBackend && overrideBackend !== cliBackend) {
      await handleSwitchAgent(overrideBackend, "");
    }
    setApproving(true);
    try {
      await api.resumeRun(detail.project.id, latestRun.id, {
        cli_backend: isNative ? undefined : targetBackend,
        model: isNative ? undefined : targetModel,
        reasoning_effort: isNative ? undefined : reasoningEffort,
        resume_checkpoint: true,
      });
      await loadDetail(detail.project.id, { force: true });
      await onRefreshProjects();
    } catch (err) {
      setError(err instanceof Error ? err.message : "恢复任务失败");
    } finally {
      setApproving(false);
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!prompt.trim() || submitting) return;
    if (isEditing && !selectedId) {
      if (sourceMode === "url" && !sourceUrl.trim()) {
        setError("请先粘贴要下载与编辑的视频链接（URL），或切换至「本地上传」选择视频文件");
        return;
      }
      if (sourceMode === "upload" && !sourceUploadId.trim()) {
        setError("请先选择并上传一个本地视频文件（支持 MP4 / MOV / MKV / WebM，≤500MB）");
        return;
      }
    }
    if (isDigitalHuman && !selectedId && avatarType === "custom_upload" && !avatarUploadId.trim()) {
      setError("当前选择了「上传自定义模型」，请先点击「参数设置」上传 .vrm / .glb / .fbx 模型文件，或切换为预置 VRoid 虚拟主播");
      return;
    }
    setError("");
    setSubmitting(true);
    const options = buildOptions();
    try {
      if (!selectedId) {
        const res = await api.createProject({
          prompt: prompt.trim(),
          paradigm: activeParadigm,
          mode: "script",
          options,
        });
        setPrompt("");
        await onRefreshProjects();
        setSelectedId(res.project.id);
      } else {
        await api.sendFollowup(selectedId, {
          prompt: prompt.trim(),
          mode: followupMode,
          options,
        });
        setPrompt("");
        await loadDetail(selectedId, { force: true });
        await onRefreshProjects();
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "提交任务失败");
    } finally {
      setSubmitting(false);
    }
  };

  const handleSaveScript = async () => {
    if (!detail || !draftDoc) return;
    setError("");
    setSavingScript(true);
    try {
      const saved = await api.saveScript(detail.project.id, draftDoc);
      const nextSb = saved.latest_storyboard || draftDoc;
      setDraftDoc(JSON.parse(JSON.stringify(nextSb)));
      setDetail((prev) => {
        if (!prev || prev.project.id !== detail.project.id) return prev;
        const updated = { ...prev, project: saved.project || prev.project, latest_storyboard: nextSb };
        detailCacheRef.current.set(detail.project.id, {
          detail: updated,
          updatedAt: (saved.project || prev.project).updated_at,
        });
        return updated;
      });
      setEditingScript(false);
      await onRefreshProjects();
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存脚本失败");
    } finally {
      setSavingScript(false);
    }
  };

  const handleApproveAndRender = async () => {
    if (!detail) return;
    const sbToApprove = draftDoc || detail.latest_storyboard;
    if (!sbToApprove || !sbToApprove.scenes?.length) {
      setError("请先生成或填写完整分镜脚本后再审批渲染");
      return;
    }
    if (isNative && videoProvider === "direct_api" && !directApiConfigured) {
      setError("当前选择了「API Key 直连」，但尚未配置直连 API Key。请点击右上角算力节点图标配置，或切换为「Qoder Agent (Token Plan)」。");
      return;
    }
    if (isOrchestration && conceptImageSource === "token_plan" && !directApiConfigured) {
      setError("当前选择了「百炼 Token Plan 概念生图」，但尚未配置 API Key。请配置 Key 或切换为「自动（Codex 原生生图优先）」。");
      return;
    }
    setError("");
    setApproving(true);
    try {
      await api.approveScript(detail.project.id, {
        storyboard: sbToApprove,
        options: buildOptions(),
      });
      setEditingScript(false);
      await loadDetail(detail.project.id, { force: true });
      await onRefreshProjects();
      setMobilePane("chat");
    } catch (err) {
      setError(err instanceof Error ? err.message : "审批派发失败");
    } finally {
      setApproving(false);
    }
  };

  const updateDraftScene = (idx: number, field: keyof StoryboardScene, value: string | number) => {
    setDraftDoc((prev) => {
      if (!prev) return prev;
      const scenes = prev.scenes.map((sc, i) => {
        if (i !== idx) return sc;
        const next: StoryboardScene = { ...sc, [field]: value };
        if (isDigitalHuman && field === "narration") {
          next.text = String(value);
        }
        return next;
      });
      return isDigitalHuman ? { ...prev, scenes, performance: scenes } : { ...prev, scenes };
    });
  };

  const addDraftScene = () => {
    setDraftDoc((prev) => {
      if (!prev) return prev;
      const nextIdx = prev.scenes.length + 1;
      const nextScene: StoryboardScene = isNative
        ? {
            id: `shot_${String(nextIdx).padStart(2, "0")}`,
            title: `镜头 ${nextIdx}`,
            duration_sec: 5,
            mode: "text_to_video",
            camera_motion: "平稳推进",
            video_prompt: "",
            audio_cue: "",
            narration: "",
            visual_plan: "",
          }
        : isEditing
        ? {
            id: `seg_${String(nextIdx).padStart(2, "0")}`,
            title: `精选片段 ${nextIdx}`,
            start_sec: 0,
            end_sec: 5,
            speed: 1.0,
            narration: "",
            visual_plan: "",
          }
        : isDigitalHuman
        ? {
            id: `perf_${String(nextIdx).padStart(2, "0")}`,
            title: `段落 ${nextIdx}`,
            text: "",
            narration: "",
            expression: { smile: 0.45 },
            gaze: "camera",
            actions: [],
            camera: "medium_shot",
            visual_plan: `景别 ${dhFraming} · 视线 camera`,
          }
        : {
            id: `scene_${String(nextIdx).padStart(2, "0")}`,
            title: `第 ${nextIdx} 幕`,
            narration: "",
            visual_plan: "",
            voice,
            language: selectedVoiceObj?.language || "Chinese",
            instruct: voiceInstruct,
            pauseAfterSec: 0.4,
          };
      const nextScenes = [...prev.scenes, nextScene];
      return isDigitalHuman ? { ...prev, scenes: nextScenes, performance: nextScenes } : { ...prev, scenes: nextScenes };
    });
  };

  const removeDraftScene = (idx: number) => {
    setDraftDoc((prev) => {
      if (!prev || prev.scenes.length <= 1) return prev;
      const nextScenes = prev.scenes.filter((_, i) => i !== idx);
      return isDigitalHuman ? { ...prev, scenes: nextScenes, performance: nextScenes } : { ...prev, scenes: nextScenes };
    });
  };

  const openPublishDialog = () => {
    if (!detail) return;
    setPubTitle(detail.project.title);
    setPubTag(detail.project.public_tag || (isNative ? "广告短片" : isDigitalHuman ? "数字人口播" : "产品演示"));
    setPubSummary(detail.project.public_summary || "");
    setShowPublishModal(true);
  };

  const handleSavePublish = async (publishState: boolean) => {
    if (!detail) return;
    setPubSaving(true);
    try {
      await api.updateProject(detail.project.id, {
        title: pubTitle.trim() || detail.project.title,
        public_tag: pubTag,
        public_summary: pubSummary.trim(),
        published: publishState,
      });
      setShowPublishModal(false);
      await loadDetail(detail.project.id, { force: true });
      await onRefreshProjects();
    } finally {
      setPubSaving(false);
    }
  };

  const handleDeleteProject = async (pid: string) => {
    if (!window.confirm("确定删除此项目及全部成片版本吗？")) return;
    await api.deleteProject(pid);
    detailCacheRef.current.delete(pid);
    if (selectedId === pid) setSelectedId(null);
    await onRefreshProjects();
  };

  const handleCancelRun = async (runId: string) => {
    await api.cancelRun(runId);
    if (selectedId) await loadDetail(selectedId, { force: true });
    await onRefreshProjects();
  };

  const openExtractModal = async () => {
    if (!detail) return;
    setShowExtractModal(true);
    setInspectLoading(true);
    setInspectResult(null);
    setInspectError("");
    setExtractSuccessMsg("");
    setExtractSelectedObjects([]);
    setExtractObjFilter("");
    setExtractScope("characters");
    setExtractCategory("character_3d");
    setExtractName(`${detail.project.title.slice(0, 18)} · 3D 角色`);
    setExtractSummary(`提取自 3D 项目「${detail.project.title.slice(0, 28)}」`);
    try {
      const res = await api.inspectProjectObjects(detail.project.id);
      setInspectResult(res);
    } catch (err) {
      setInspectError(err instanceof Error ? err.message : "读取 scene.blend 对象树失败");
    } finally {
      setInspectLoading(false);
    }
  };

  const toggleExtractObject = (objName: string) => {
    setExtractScope("objects");
    setExtractSelectedObjects((prev) =>
      prev.includes(objName) ? prev.filter((x) => x !== objName) : [...prev, objName]
    );
  };

  const handleExtractSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!detail || !extractName.trim() || extractSubmitting) return;
    if (extractScope === "objects" && extractSelectedObjects.length === 0) {
      setInspectError("请至少勾选 1 个 Blender 对象，或切换为快速提取范围。");
      return;
    }
    setInspectError("");
    setExtractSubmitting(true);
    try {
      await api.extractAsset({
        project_id: detail.project.id,
        name: extractName.trim(),
        category: extractCategory,
        scope: extractScope,
        object_names: extractScope === "objects" ? extractSelectedObjects : [],
        summary: extractSummary.trim(),
      });
      setExtractSuccessMsg("已派发至 Mac mini 提取并渲染封面缩略图，可前往「资产库」实时查看！");
      void onRefreshAssets();
    } catch (err) {
      setInspectError(err instanceof Error ? err.message : "提取资产失败");
    } finally {
      setExtractSubmitting(false);
    }
  };

  const statusMeta = detail
    ? PROJECT_STATUS_META[detail.project.status] || PROJECT_STATUS_META.idle
    : null;
  const activeStoryboard = draftDoc || detail?.latest_storyboard || null;
  const hasStoryboard = Boolean(activeStoryboard && Array.isArray(activeStoryboard.scenes) && activeStoryboard.scenes.length > 0);
  const totalNarrationChars = hasStoryboard
    ? activeStoryboard!.scenes.reduce((acc, s) => acc + String(s.narration || "").trim().length, 0)
    : 0;
  const totalPlannedSec = hasStoryboard
    ? activeStoryboard!.scenes.reduce((acc, s) => acc + Number(s.duration_sec || 5), 0)
    : 0;

  const starters = isNative
    ? NATIVE_STARTERS
    : isOrchestration
    ? ORCHESTRATION_STARTERS
    : isEditing
    ? VIDEO_EDITING_STARTERS
    : isDigitalHuman
    ? dhMode === "dance"
      ? DIGITAL_HUMAN_DANCE_STARTERS
      : DIGITAL_HUMAN_STARTERS
    : PROGRAMMATIC_STARTERS;

  return (
    <div className="studio-wrapper">
      {/* Mobile-only pane switcher */}
      <div className="mobile-studio-tabs">
        <button
          className={`mobile-tab ${mobilePane === "projects" ? "active" : ""}`}
          onClick={() => setMobilePane("projects")}
        >
          项目 ({filteredProjects.length})
        </button>
        <button
          className={`mobile-tab ${mobilePane === "chat" ? "active" : ""}`}
          onClick={() => setMobilePane("chat")}
        >
          策划与对话
        </button>
        <button
          className={`mobile-tab ${mobilePane === "preview" ? "active" : ""}`}
          onClick={() => setMobilePane("preview")}
        >
          {detail?.project.status === "script_review" ? "脚本审批" : "脚本与成片"}
        </button>
      </div>

      <div className={`studio-layout mobile-pane-${mobilePane}`}>
        {/* Left Rail: Projects */}
        <aside className="pane pane-projects">
          <div className="pane-head">
            <strong style={{ fontSize: 13 }}>视频项目</strong>
            <button
              className="btn btn-primary"
              style={{ padding: "5px 9px", fontSize: 12 }}
              onClick={() => {
                if (videoRef.current && !videoRef.current.paused) {
                  videoRef.current.pause();
                }
                abortRef.current?.abort();
                loadSeqRef.current += 1;
                lastSelectedByParadigmRef.current[selectedParadigm] = null;
                setSelectedId(null);
                setDetail(null);
                setLiveEvents([]);
                setDraftDoc(null);
                setEditingScript(false);
                setError("");
                if (!isNative) {
                  let pref = cliBackend;
                  try {
                    const saved = window.localStorage.getItem("reelduct_preferred_cli");
                    if (saved) pref = saved;
                  } catch {
                    // ignore
                  }
                  const healthyFallback = activeCliPool.find((b) => b.available && b.authenticated)?.id || "codex";
                  const chosen = pref && pref !== "qoder" ? pref : healthyFallback;
                  setCliBackend(chosen);
                  setModel("");
                }
                setMobilePane("chat");
              }}
            >
              <Plus size={13} />
              新建
            </button>
          </div>
          <div className="pane-body">
            {filteredProjects.length === 0 ? (
              <div className="empty-state" style={{ padding: 20, fontSize: 12.5 }}>
                当前范式尚无视频项目，点击「新建」或在右侧输入创意即可开始。
              </div>
            ) : (
              filteredProjects.map((p) => {
                const sm = PROJECT_STATUS_META[p.status] || PROJECT_STATUS_META.idle;
                const isProjNative = p.paradigm === "native_multimodal";
                return (
                  <div
                    key={p.id}
                    className={`project-item ${selectedId === p.id ? "selected" : ""}`}
                    onClick={() => {
                      setSelectedId(p.id);
                      setMobilePane("chat");
                    }}
                  >
                    <div className="project-item-row">
                      <div style={{ display: "flex", alignItems: "center", gap: 7, minWidth: 0 }}>
                        <span className={`dot ${sm.dot}`} />
                        <span className="project-item-title">{p.title}</span>
                      </div>
                      <button
                        className="btn btn-ghost"
                        style={{ padding: 3 }}
                        title="删除项目"
                        onClick={(e) => {
                          e.stopPropagation();
                          void handleDeleteProject(p.id);
                        }}
                      >
                        <Trash2 size={12} />
                      </button>
                    </div>
                    <div className="project-item-row" style={{ fontSize: 11, color: "var(--muted)" }}>
                      <span>
                        {p.paradigm === "digital_human" && p.dh_mode === "dance"
                          ? "舞蹈 MV"
                          : formatParadigmShort(p.paradigm)}{" "}
                        · {p.aspect_ratio} ·{" "}
                        {isProjNative
                          ? p.video_model || "happywan"
                          : p.paradigm === "agent_orchestration"
                          ? p.blender_render_engine || "CYCLES"
                          : p.paradigm === "video_editing"
                          ? p.color_grade_preset || "natural_clean"
                          : p.paradigm === "digital_human"
                          ? p.dh_mode === "dance"
                            ? `${p.avatar_id || "vroid_ren"} · ${DANCE_STAGE_LABELS[p.dance_stage_template || "cyber_neon_stage"] || "霓虹舞台"}`
                            : `${p.avatar_id || "vroid_sakura"} · ${SCENE_LABELS[p.dh_scene_template || "tech_studio"] || p.dh_scene_template || "科技演播室"}`
                          : p.voice}
                      </span>
                      <span className={`badge ${sm.badge}`} style={{ padding: "1px 6px", fontSize: 10.5 }}>
                        {sm.label}
                      </span>
                    </div>
                  </div>
                );
              })
            )}
          </div>
        </aside>

        {/* Center Pane: Director Chat & Controls */}
        <section className="pane pane-chat">
          {(() => {
            const fullHeaderTitle = detail
              ? detail.project.title
              : isNative
              ? "新建原生多模态视频"
              : isOrchestration
              ? "新建 Blender 3D 编排视频"
              : isEditing
              ? "新建视频编辑与增强任务"
              : isDigitalHuman
              ? "新建虚拟数字人视频"
              : "新建代码程序化视频";
            return (
              <div className="pane-head">
                <div className="pane-head-title-row">
                  <strong className="pane-title-single" title={fullHeaderTitle}>
                    {truncateTitle20(fullHeaderTitle)}
                  </strong>
                  {statusMeta && (
                    <span className={`badge pane-head-badge ${statusMeta.badge}`}>{statusMeta.label}</span>
                  )}
                </div>
                <span className={`badge pane-head-badge ${hasOnlineNode ? "badge-active" : "badge-red"}`}>
                  {hasOnlineNode ? "算力在线" : "节点离线"}
                </span>
              </div>
            );
          })()}

          {/* Compact Single-Row Parameter Summary Bar -> opens Settings Modal */}
          {(() => {
            const selectedAvatarAsset = assets.find((a) => a.id === avatarId);
            const selectedStudioAsset = assets.find((a) => a.id === dhSceneTemplate);
            const virtualAvatarName =
              avatarType === "custom_upload"
                ? avatarUploadFilename || "自定义模型"
                : selectedAvatarAsset?.name ||
                  nodeAvatars.find((a) => a.id === avatarId)?.name ||
                  (avatarId === "vroid_ren" ? "晴川莲" : avatarId === "vroid_seed" ? "小芽" : "星野樱");
            const studioDisplayName =
              selectedStudioAsset?.name || SCENE_LABELS[dhSceneTemplate] || dhSceneTemplate;
            const activeModelShort = model || resolvedDefaultModel || "默认模型";
            const summaryChips: Array<{ k: string; v: string }> = isNative
              ? [
                  { k: "模型", v: videoModel },
                  { k: "通道", v: videoProvider === "direct_api" ? "API直连" : "Qoder" },
                  { k: "画质", v: videoResolution },
                  { k: "比例", v: aspectRatio },
                  { k: "音频", v: NATIVE_AUDIO_LABELS[nativeAudioMode] || nativeAudioMode },
                ]
              : isOrchestration
              ? [
                  { k: "风格", v: BLENDER_STYLE_LABELS[blenderStyle] || blenderStyle },
                  { k: "引擎", v: blenderRenderEngine },
                  { k: "画质", v: QUALITY_LABELS[blenderQuality] || blenderQuality },
                  { k: "比例", v: aspectRatio },
                  ...(referenceAssetIds.length > 0
                    ? [{ k: "复用资产", v: `${referenceAssetIds.length} 项` }]
                    : []),
                  { k: "音色", v: voice },
                ]
              : isEditing
              ? [
                  { k: "目标", v: EDIT_GOAL_LABELS[editGoalPreset] || editGoalPreset },
                  { k: "调色", v: COLOR_GRADE_LABELS[colorGradePreset] || colorGradePreset },
                  { k: "比例", v: aspectRatio },
                  { k: "音频", v: EDIT_AUDIO_LABELS[editAudioMode] || editAudioMode },
                  { k: "字幕", v: SUBTITLE_STYLE_LABELS[subtitleStyle] || subtitleStyle },
                ]
              : isDigitalHuman
              ? dhMode === "dance"
                ? [
                    { k: "模式", v: "舞蹈 MV" },
                    { k: "导演", v: formatBackendBadge(cliBackend) },
                    { k: "偶像", v: virtualAvatarName },
                    {
                      k: "舞步",
                      v:
                        assets.find((a) => a.id === danceMotionId)?.name ||
                        assets.find((a) => a.category === "motion" && a.status === "ready")?.name ||
                        "自动选舞步",
                    },
                    { k: "舞台", v: DANCE_STAGE_LABELS[danceStageTemplate] || danceStageTemplate },
                    { k: "运镜", v: DANCE_CAM_LABELS[danceCameraMode] || danceCameraMode },
                    { k: "比例", v: aspectRatio },
                  ]
                : [
                    { k: "虚拟人", v: virtualAvatarName },
                    { k: "影棚", v: studioDisplayName },
                    { k: "引擎", v: dhRenderEngine },
                    { k: "景别", v: FRAMING_LABELS[dhFraming] || dhFraming },
                    { k: "比例", v: aspectRatio },
                    { k: "音色", v: voice },
                  ]
              : [
                  { k: "CLI", v: formatBackendBadge(cliBackend) },
                  { k: "模型", v: activeModelShort },
                  { k: "比例", v: aspectRatio },
                  { k: "音色", v: voice },
                ];

            return (
              <div className="params-summary-bar">
                <div className="params-chips">
                  {summaryChips.map((chip) => (
                    <button
                      key={chip.k}
                      type="button"
                      className="param-chip"
                      onClick={() => setShowSettingsModal(true)}
                      title="点击修改生成参数"
                    >
                      <span className="param-chip-key">{chip.k}</span>
                      <span>{chip.v}</span>
                    </button>
                  ))}
                </div>
                <button
                  type="button"
                  className="params-open-btn"
                  onClick={() => setShowSettingsModal(true)}
                >
                  <SlidersHorizontal size={13} />
                  参数设置
                </button>
              </div>
            );
          })()}

          <div className="pane-body">
            {!isNative && activeBackendInfo && activeBackendInfo.hint && (
              <div className="warn-banner" style={{ marginBottom: 10 }}>
                {activeBackendInfo.hint}
              </div>
            )}
            {isNative && qoderBackendInfo && qoderBackendInfo.hint && (
              <div className="warn-banner" style={{ marginBottom: 10 }}>
                {qoderBackendInfo.hint}
              </div>
            )}
            {isNative && videoProvider === "direct_api" && !directApiConfigured && (
              <div
                className="warn-banner"
                style={{
                  marginBottom: 10,
                  display: "flex",
                  justifyContent: "space-between",
                  alignItems: "center",
                  gap: 10,
                }}
              >
                <span>
                  当前选择了「API Key 直连」，但尚未配置阿里云百炼 / Token Plan API Key（脚本仍可先由 Qoder 通用大模型生成）。
                </span>
                <button
                  type="button"
                  className="btn"
                  style={{ padding: "4px 10px", fontSize: 11.5, flexShrink: 0 }}
                  onClick={onOpenNodeDrawer}
                >
                  <KeyRound size={12} />
                  去配置 Key
                </button>
              </div>
            )}
            {isNative &&
              videoProvider === "qoder_agent" &&
              onlineNode?.capabilities?.qoder_available &&
              !onlineNode.capabilities.qoder_videogen_supports_model_arg && (
                <div
                  style={{
                    marginBottom: 10,
                    padding: "7px 10px",
                    borderRadius: 8,
                    background: "var(--surface-2)",
                    border: "1px solid var(--border)",
                    fontSize: 11.5,
                    color: "var(--muted)",
                  }}
                >
                  提示：当前节点 Qoder CLI ({onlineNode.capabilities.qoder_version || "1.2.3"}) 的内置 VideoGen 工具由 Qoder 服务端自动路由；如需精确指定 <code>happywan</code> / <code>wan3.0-video</code> 模型 ID，可随时配置直连 API Key 切换。
                </div>
              )}
            {error && (
              <div className="error-banner" style={{ marginBottom: 12 }}>
                {error}
              </div>
            )}

            {!detail ? (
              <div>
                <div className="two-step-hint">
                  <span className="badge badge-accent">
                    {isNative
                      ? "原生多模态两阶段流程"
                      : isOrchestration
                      ? "Blender 5.3 · 5 阶段 3D MCP 制片"
                      : isEditing
                      ? "yt-dlp + 本地后期增强闭环"
                      : isDigitalHuman
                      ? "VRoid 虚拟主播 · 4K 虚拟制片影棚"
                      : "两阶段可控流程"}
                  </span>
                  <span>
                    {isNative
                      ? "第一步由 Qoder CN 通用大模型策划影视分镜与运镜提示词（不消耗视频额度）→ 审批锁定后再由 Qoder Agent 或直连 API 驱动 Wan / HappyWan 成片。"
                      : isOrchestration
                      ? "第一步由总导演 CLI 策划 3D 世界观、概念图、角色骨骼与分镜运镜 → 审批锁定后通过 Blender 5.3 MCP 自动完成配音定帧、概念生图、3D 建模与视觉自检、骨骼动画与 6 宫格审查、Metal GPU 渲染成片。"
                      : isEditing
                      ? "第一步在下方粘贴视频链接（自动识别直链或由 yt-dlp 多线程分片下载）或上传本地视频 → 算力节点自动执行原片体检、抽帧拼图与 mlx-whisper 语音识别，由 Codex (gpt-6.3-astra) 输出可审阅剪辑蓝图 → 审批后调用本地后期 MCP 执行精剪、画幅重构、调色、字幕、Before/After 视觉自检与高清封装。"
                      : isDigitalHuman
                      ? "内置高精 VRoid .vrm 虚拟主播（支持在「参数设置」中上传自有 .vrm / .glb / .fbx 模型），搭配 4K AI 实景虚化摄影棚与 Poly Haven Studio HDRI、f/2.4 光学景深及精准中文音素口型手势同步。"
                      : "第一步先生成分镜与口语脚本（不限时长，按内容自然编排）→ 审阅满意后一键审批再合成语音并渲染成片。"}
                  </span>
                </div>
                <div style={{ fontSize: 12, color: "var(--muted)", marginTop: 16 }}>快速开始灵感：</div>
                <div className="preset-grid">
                  {starters.map((item) => (
                    <button
                      key={item.title}
                      type="button"
                      className="preset-card"
                      onClick={() => setPrompt(item.prompt)}
                    >
                      <strong style={{ fontSize: 13 }}>{item.title}</strong>
                      <span style={{ fontSize: 12, color: "var(--muted)", lineHeight: 1.45 }}>
                        {item.prompt.slice(0, 76)}...
                      </span>
                    </button>
                  ))}
                </div>
              </div>
            ) : (
              <>
                {detail.project.status === "script_review" && hasStoryboard && !isRunActive && (
                  <div className="approval-callout">
                    <div>
                      <strong>
                        {isOrchestration
                          ? "3D 制片蓝图已就绪，等待你的审批"
                          : isEditing
                          ? "视频编辑与增强方案已就绪，等待你的审批"
                          : isDigitalHuman
                          ? "数字人表演蓝图已就绪，等待你的审批"
                          : "分镜脚本已就绪，等待你的审批"}
                      </strong>
                      <div style={{ fontSize: 12, color: "var(--muted)", marginTop: 2 }}>
                        {isNative
                          ? `共 ${activeStoryboard!.scenes.length} 个镜头 · 预计约 ${totalPlannedSec} 秒 · 通道 ${
                              videoProvider === "direct_api" ? "API 直连" : "Qoder Agent"
                            } (${videoModel})`
                          : isOrchestration
                          ? `共 ${activeStoryboard!.scenes.length} 幕 · ${
                              activeStoryboard!.characters?.length || 0
                            } 个 3D 角色规划 · ${blenderRenderEngine} (${blenderQuality}) · 约 ${totalNarrationChars} 字旁白`
                          : isEditing
                          ? `共 ${activeStoryboard!.scenes.length} 个剪辑片段 · 目标画幅 ${aspectRatio} · 调色 ${colorGradePreset} · 字幕 ${subtitleStyle}`
                          : isDigitalHuman
                          ? dhMode === "dance"
                            ? `共 ${activeStoryboard!.scenes.length} 段舞美运镜 · 偶像 ${avatarId} · 舞台 ${
                                DANCE_STAGE_LABELS[danceStageTemplate] || danceStageTemplate
                              } · ${dhRenderEngine}`
                            : `共 ${activeStoryboard!.scenes.length} 段台词 · 虚拟人 ${avatarId} · 场景 ${
                                SCENE_LABELS[dhSceneTemplate] || dhSceneTemplate
                              } · ${dhRenderEngine} · 约 ${totalNarrationChars} 字口播`
                          : `共 ${activeStoryboard!.scenes.length} 幕 · 约 ${totalNarrationChars} 字旁白（成片时长将按真实语速自然生成）`}
                      </div>
                    </div>
                    <div style={{ display: "flex", gap: 6 }}>
                      <button
                        className="btn"
                        onClick={() => {
                          setInspectorTab("storyboard");
                          setMobilePane("preview");
                        }}
                      >
                        查看/编辑脚本
                      </button>
                      <button
                        className="btn btn-primary"
                        disabled={approving}
                        onClick={() => void handleApproveAndRender()}
                      >
                        <Check size={14} />
                        {approving ? "派发渲染中..." : "审批并生成视频"}
                      </button>
                    </div>
                  </div>
                )}

                <div className="chat-feed">
                  {detail.messages.map((m) => {
                    const matchedRun = m.run_id ? detail.runs.find((r) => r.id === m.run_id) : null;
                    return (
                      <div key={m.id} className={`chat-bubble ${m.role}`}>
                        <div className="chat-meta">
                          <strong>{m.role === "user" ? "导演指令" : "Reelduct Agent"}</strong>
                          {matchedRun && (
                            <>
                              <span className="badge">
                                {matchedRun.mode === "script" ? "脚本策划" : "成片渲染"}
                              </span>
                              <span className="badge badge-accent">
                                {formatBackendBadge(matchedRun.cli_backend)}
                                {matchedRun.model_used ? ` · ${matchedRun.model_used}` : ""}
                              </span>
                            </>
                          )}
                          <span>{m.created_at.replace("T", " ").replace("Z", "")}</span>
                        </div>
                        {m.content}
                      </div>
                    );
                  })}
                </div>
                {latestRun && (
                  <LiveEventStream run={latestRun} events={liveEvents} onCancel={handleCancelRun} />
                )}
                {latestRun && (latestRun.status === "failed" || latestRun.status === "cancelled") && !isRunActive && (() => {
                  const errText = String(latestRun.error || "");
                  const isDisconnectErr =
                    errText.includes("断开") || errText.includes("断线") || errText.includes("重启");
                  const alternatives = !isNative
                    ? activeCliPool.filter(
                        (b) =>
                          b.id !== cliBackend &&
                          b.available &&
                          b.authenticated &&
                          (!isProgrammatic || b.id === "codex" || b.id === "antigravity")
                      )
                    : [];
                  const fallbackAlts = !isNative
                    ? alternatives.length > 0
                      ? alternatives
                      : [
                          { id: "antigravity", label: "Antigravity CLI (agy)" },
                          { id: "codex", label: "Codex CLI" },
                        ].filter((b) => b.id !== cliBackend)
                    : [];
                  return (
                    <div
                      style={{
                        marginTop: 10,
                        padding: "10px 12px",
                        borderRadius: 10,
                        border: "1px solid var(--accent-border)",
                        background: "var(--accent-dim)",
                        display: "flex",
                        alignItems: "center",
                        justifyContent: "space-between",
                        gap: 8,
                        flexWrap: "wrap",
                        fontSize: 12,
                      }}
                    >
                      <span style={{ color: "var(--text)", fontWeight: 500 }}>
                        {isDisconnectErr
                          ? "算力节点断线或重启导致任务中断，可一键尝试从断点恢复继续执行："
                          : latestRun.status === "cancelled"
                          ? "任务已中止，可一键恢复重新执行："
                          : `当前任务（${formatBackendBadge(latestRun.cli_backend)}）执行失败，可一键恢复重试或切换其他 Agent：`}
                      </span>
                      <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                        <button
                          type="button"
                          className="btn btn-primary"
                          style={{ padding: "5px 11px", fontSize: 12 }}
                          disabled={!hasOnlineNode || submitting || approving || switchingAgent}
                          title={!hasOnlineNode ? "等待算力节点恢复在线后可一键恢复" : "保留已有场景与渲染帧断点继续执行"}
                          onClick={() => void handleResumeRun()}
                        >
                          <RotateCcw size={13} />
                          {!hasOnlineNode
                            ? "等待算力节点上线..."
                            : approving
                            ? "恢复派发中..."
                            : isNative
                            ? "尝试恢复任务"
                            : `尝试恢复任务（${formatBackendBadge(cliBackend)}）`}
                        </button>
                        {fallbackAlts.map((alt) => (
                          <button
                            key={alt.id}
                            type="button"
                            className="btn"
                            style={{ padding: "5px 10px", fontSize: 11.5 }}
                            disabled={!hasOnlineNode || submitting || approving || switchingAgent}
                            onClick={() => void handleResumeRun(alt.id)}
                          >
                            改用 {alt.label} 恢复
                          </button>
                        ))}
                      </div>
                    </div>
                  );
                })()}
              </>
            )}
          </div>

          <form className="composer" onSubmit={handleSubmit}>
            {!isNative && (() => {
              const selectableClis = isProgrammatic
                ? (cliBackends.length > 0
                    ? cliBackends.filter((b) => b.id === "codex" || b.id === "antigravity")
                    : [
                        { id: "codex", label: "Codex CLI", available: true, authenticated: true, hint: "", models: [] },
                        { id: "antigravity", label: "Antigravity CLI (agy)", available: true, authenticated: true, hint: "", models: [] },
                      ])
                : activeCliPool.length > 0
                ? activeCliPool
                : [
                    { id: "codex", label: "Codex CLI", available: true, authenticated: true, hint: "", models: [] },
                    { id: "antigravity", label: "Antigravity CLI (agy)", available: true, authenticated: true, hint: "", models: [] },
                    { id: "qoder", label: "Qoder CN CLI", available: true, authenticated: false, hint: "", models: [] },
                  ];
              const curCliObj = selectableClis.find((b) => b.id === cliBackend);
              const curCliWarn = curCliObj && (!curCliObj.available || !curCliObj.authenticated);
              return (
                <div
                  style={{
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "space-between",
                    gap: 8,
                    flexWrap: "wrap",
                    paddingBottom: 6,
                    borderBottom: "1px solid var(--border)",
                  }}
                >
                  <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                    <span style={{ fontSize: 11.5, color: "var(--muted)", fontWeight: 600 }}>执行 Agent</span>
                    <select
                      className="select"
                      style={{ fontSize: 12, padding: "3px 8px", minWidth: 150 }}
                      value={cliBackend}
                      disabled={isRunActive || switchingAgent}
                      onChange={(e) => void handleSwitchAgent(e.target.value, "")}
                    >
                      {selectableClis.map((b) => (
                        <option key={b.id} value={b.id}>
                          {b.label}
                          {!b.available ? " [离线]" : !b.authenticated ? " [无额度/需登录]" : ""}
                        </option>
                      ))}
                    </select>
                    <select
                      className="select"
                      style={{ fontSize: 12, padding: "3px 8px", maxWidth: 190 }}
                      value={model}
                      disabled={isRunActive || switchingAgent}
                      onChange={(e) => void handleSwitchAgent(cliBackend, e.target.value)}
                    >
                      <option value="">默认{resolvedDefaultModel ? ` (${resolvedDefaultModel})` : ""}</option>
                      {availableModels.map((m) => (
                        <option key={m.id} value={m.id}>
                          {m.label}
                        </option>
                      ))}
                    </select>
                  </div>
                  {curCliWarn && curCliObj?.hint && (
                    <span style={{ fontSize: 11, color: "#b45309", maxWidth: 420 }}>
                      ⚠ {curCliObj.hint}
                    </span>
                  )}
                </div>
              );
            })()}
            {isEditing && !detail && (
              <div
                style={{
                  padding: "10px 12px",
                  borderRadius: 10,
                  border: "1px solid var(--border)",
                  background: "var(--surface-2)",
                  display: "flex",
                  flexDirection: "column",
                  gap: 8,
                }}
              >
                <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8, flexWrap: "wrap" }}>
                  <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                    <button
                      type="button"
                      className={`filter-pill ${sourceMode === "url" ? "active" : ""}`}
                      onClick={() => setSourceMode("url")}
                    >
                      <Link2 size={12} style={{ marginRight: 4, verticalAlign: -1 }} />
                      视频链接下载
                    </button>
                    <button
                      type="button"
                      className={`filter-pill ${sourceMode === "upload" ? "active" : ""}`}
                      onClick={() => setSourceMode("upload")}
                    >
                      <Upload size={12} style={{ marginRight: 4, verticalAlign: -1 }} />
                      本地视频上传
                    </button>
                  </div>
                  {sourceMode === "url" && (
                    <label className="field-inline" style={{ fontSize: 11.5 }}>
                      下载插件
                      <select
                        className="select"
                        style={{ fontSize: 11.5 }}
                        value={downloaderPlugin === "ghost_downloader" ? "auto" : downloaderPlugin}
                        onChange={(e) => setDownloaderPlugin(e.target.value)}
                      >
                        <option value="auto">自动（直链优先 HTTP，视频站走 yt-dlp）</option>
                        {downloaderPlugins.length > 0 ? (
                          downloaderPlugins.map((dp) => (
                            <option key={dp.id} value={dp.id} disabled={!dp.available}>
                              {dp.label}
                              {!dp.available ? " [离线]" : ""}
                            </option>
                          ))
                        ) : (
                          <>
                            <option value="yt_dlp">yt-dlp（全站视频 · 多线程分片）</option>
                            <option value="direct_http">HTTP 直链流式下载</option>
                          </>
                        )}
                      </select>
                    </label>
                  )}
                </div>

                {sourceMode === "url" ? (
                  <input
                    className="input"
                    style={{ fontSize: 12.5 }}
                    placeholder="粘贴视频链接（支持 B 站 / YouTube / 抖音 / M3U8 或直链 MP4 / MOV）"
                    value={sourceUrl}
                    onChange={(e) => setSourceUrl(e.target.value)}
                  />
                ) : (
                  <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
                    <label
                      className="btn"
                      style={{ cursor: uploadingVideo ? "wait" : "pointer", padding: "6px 12px", fontSize: 12 }}
                    >
                      <Upload size={13} />
                      {uploadingVideo ? "流式上传中..." : sourceUploadId ? "重新选择视频" : "选择本地视频文件 (≤500MB)"}
                      <input
                        type="file"
                        accept="video/mp4,video/quicktime,video/x-matroska,video/webm,.mp4,.mov,.mkv,.webm,.m4v,.avi"
                        style={{ display: "none" }}
                        disabled={uploadingVideo}
                        onChange={(e) => {
                          const f = e.target.files?.[0];
                          if (f) void handleUploadSourceVideo(f);
                          e.target.value = "";
                        }}
                      />
                    </label>
                    {sourceUploadId ? (
                      <div style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 12 }}>
                        <span className="badge badge-active">已上传就绪</span>
                        <span style={{ color: "var(--text)", fontWeight: 500 }}>{sourceFilename || sourceUploadId}</span>
                        {sourceUploadSizeMb > 0 && (
                          <span style={{ color: "var(--muted)" }}>({sourceUploadSizeMb} MB)</span>
                        )}
                        <button
                          type="button"
                          className="btn btn-ghost"
                          style={{ padding: 2 }}
                          onClick={() => {
                            setSourceUploadId("");
                            setSourceFilename("");
                            setSourceUploadSizeMb(0);
                          }}
                        >
                          <X size={13} />
                        </button>
                      </div>
                    ) : (
                      <span style={{ fontSize: 11.5, color: "var(--muted)" }}>
                        支持 MP4 / MOV / MKV / WebM，上传后由 Mac mini 直接拉取并分析增强
                      </span>
                    )}
                  </div>
                )}
              </div>
            )}
            {isDigitalHuman && !detail && avatarType === "custom_upload" && !avatarUploadId && (
              <div
                style={{
                  padding: "8px 12px",
                  borderRadius: 10,
                  border: "1px dashed var(--accent-border)",
                  background: "var(--accent-dim)",
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  gap: 8,
                  fontSize: 12,
                }}
              >
                <span style={{ color: "var(--accent)", fontWeight: 500 }}>
                  已选择自定义虚拟人模型，请先上传 .vrm / .glb / .fbx 文件
                </span>
                <button
                  type="button"
                  className="btn btn-primary"
                  style={{ padding: "4px 10px", fontSize: 11.5 }}
                  onClick={() => setShowSettingsModal(true)}
                >
                  <Upload size={12} />
                  去上传模型
                </button>
              </div>
            )}
            <textarea
              className="textarea"
              placeholder={
                !detail
                  ? isNative
                    ? "描述你想生成的写实短片、广告镜头、运镜氛围与声音细节，第一步将由 Qoder 通用大模型输出可审阅的影视分镜脚本..."
                    : isOrchestration
                    ? "描述你想制作的 3D 动画主题、角色形象、场景氛围与动作故事，第一步将输出 3D 世界观、概念图计划、角色骨骼与分镜蓝图供你审批..."
                    : isEditing
                    ? "描述你想对源视频执行的编辑与增强要求（如：剪掉静音停顿、暖调电影感调色、转 9:16 竖屏、去右上角水印、加中文字幕或重配解说）..."
                    : isDigitalHuman
                    ? "输入数字人要播报的主题、口播文案要点、表情情绪与手势提示（如：开场挥手问好、讲到「核心亮点」时指向大屏并强调），第一步将先输出表演蓝图供你审批..."
                    : "描述你想制作的视频主题、核心观点与风格（无需填时长），第一步将先输出分镜脚本供你审批..."
                  : followupMode === "script"
                  ? isNative
                    ? "输入对当前影视分镜的修改意见（如：改成一镜到底 8 秒、增强黄金时刻光影、加一段环境风声）..."
                    : isOrchestration
                    ? "输入对当前 3D 蓝图的修改意见（如：把主角配色改成白橙、增加第 3 幕特写运镜）..."
                    : isEditing
                    ? "输入对当前剪辑与增强蓝图的修改意见（如：只保留前 12 秒、把字幕改为醒目大字、切换冷调科技滤镜）..."
                    : isDigitalHuman
                    ? "输入对当前数字人表演蓝图的修改意见（如：把第 2 段文案写得更口语化、在「AI 制片」关键词加上指向大屏手势）..."
                    : "输入对当前分镜脚本的修改意见（如：增加一幕数据对比、把第 2 幕旁白写得更口语化）..."
                  : isOrchestration
                  ? "输入对当前 Blender 3D 场景/角色/灯光/运镜的增量修改意见，将直接加载现有 scene.blend 局部精修并重渲..."
                  : isEditing
                  ? "输入对当前成片的进一步后期微调指令（如：再提高一点亮度、把字幕字号调大、改为 9:16 竖屏），将直接复用本地源视频重编成片..."
                  : isDigitalHuman
                  ? "输入对当前数字人画面/灯光/手势/机位的增量微调意见，将直接加载现有角色与场景重烘重渲..."
                  : "输入对当前视频画面的迭代要求，将基于现有工程重新生成..."
              }
              value={prompt}
              onChange={(e) => setPrompt(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) {
                  e.preventDefault();
                  void handleSubmit(e);
                }
              }}
            />
            <div className="composer-actions">
              {detail ? (
                <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                  <button
                    type="button"
                    className={`filter-pill ${followupMode === "script" ? "active" : ""}`}
                    onClick={() => setFollowupMode("script")}
                  >
                    修改脚本
                  </button>
                  <button
                    type="button"
                    className={`filter-pill ${followupMode === "render" ? "active" : ""}`}
                    onClick={() => setFollowupMode("render")}
                    disabled={detail.artifacts.length === 0}
                    title={detail.artifacts.length === 0 ? "审批脚本生成初版视频后可直接迭代" : ""}
                  >
                    直接重新生成
                  </button>
                </div>
              ) : (
                <span style={{ fontSize: 11.5, color: "var(--muted)" }}>
                  Ctrl/Cmd + Enter 发送 · 先出脚本审批，满意后再生成视频
                </span>
              )}
              <button
                type="submit"
                className="btn btn-primary"
                disabled={submitting || uploadingVideo || uploadingAvatar || !prompt.trim() || isRunActive}
              >
                <Send size={13} />
                {submitting
                  ? "派发中..."
                  : !detail
                  ? isEditing
                    ? "下载分析并生成方案"
                    : isDigitalHuman
                    ? "生成数字人表演蓝图"
                    : "生成视频脚本"
                  : followupMode === "script"
                  ? isEditing
                    ? "更新增强方案"
                    : isDigitalHuman
                    ? "更新表演蓝图"
                    : "更新脚本"
                  : "生成新版本"}
              </button>
            </div>
          </form>
        </section>

        {/* Right Pane: Script Approval & Screening Room */}
        <section className="pane pane-preview">
          <div className="pane-head">
            <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
              <strong style={{ fontSize: 13 }}>
                {selectedArtifact ? "成片影院与脚本审阅" : "分镜脚本审阅"}
              </strong>
              {detail && detail.artifacts.length > 0 && (
                <select
                  className="select"
                  value={selectedArtifact?.id || ""}
                  onChange={(e) => setSelectedArtifactId(e.target.value)}
                >
                  {detail.artifacts.map((a) => (
                    <option key={a.id} value={a.id}>
                      v{a.version} · {a.duration_sec.toFixed(1)}s ({a.width}×{a.height})
                    </option>
                  ))}
                </select>
              )}
            </div>
            {detail && selectedArtifact && (
              <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                {isOrchestration && (
                  <button
                    className="btn"
                    style={{ padding: "5px 10px", fontSize: 12 }}
                    disabled={!hasOnlineNode}
                    title="从本项目 scene.blend 提取 3D 角色、道具或场景到统一资产库"
                    onClick={() => void openExtractModal()}
                  >
                    <PackagePlus size={13} />
                    提取 3D 资产
                  </button>
                )}
                <button
                  className={`btn ${detail.project.published ? "btn-primary" : ""}`}
                  style={{ padding: "5px 10px", fontSize: 12 }}
                  onClick={openPublishDialog}
                >
                  <Globe size={13} />
                  {detail.project.published ? "展厅设置" : "发布到展厅"}
                </button>
                <a
                  className="btn"
                  style={{ padding: "5px 10px", fontSize: 12, textDecoration: "none" }}
                  href={`${selectedArtifact.video_url}?download=1`}
                  download={`${detail.project.id}-v${selectedArtifact.version}.mp4`}
                >
                  <Download size={13} />
                  MP4
                </a>
              </div>
            )}
          </div>

          <div className="pane-body">
            {selectedArtifact && (
              <div className="player-wrap">
                <video
                  ref={videoRef}
                  key={activePlayerSrc}
                  src={activePlayerSrc}
                  poster={selectedArtifact.poster_url || undefined}
                  preload={qualitySwitching ? "auto" : "metadata"}
                  controls
                  playsInline
                  onLoadedMetadata={() => {
                    const pending = pendingResumeRef.current;
                    const v = videoRef.current;
                    if (pending && v) {
                      pendingResumeRef.current = null;
                      setQualitySwitching(false);
                      if (pending.time > 0 && pending.time < (v.duration || Infinity)) {
                        v.currentTime = pending.time;
                      }
                      if (pending.shouldPlay) {
                        void v.play().catch(() => {});
                      }
                    }
                  }}
                />
                {selectedArtifact.has_web_stream && (
                  <div className="player-quality-bar">
                    <span>
                      {selectedArtifact.width}×{selectedArtifact.height} · 点击播放即时缓冲
                    </span>
                    <div className="quality-toggle">
                      <button
                        type="button"
                        className={`quality-pill ${videoQuality === "web" ? "active" : ""}`}
                        onClick={() => handleToggleQuality("web")}
                      >
                        流畅 720p
                        {selectedArtifact.web_file_size_bytes
                          ? ` (${formatSizeMb(selectedArtifact.web_file_size_bytes)})`
                          : ""}
                      </button>
                      <button
                        type="button"
                        className={`quality-pill ${videoQuality === "original" ? "active" : ""}`}
                        onClick={() => handleToggleQuality("original")}
                      >
                        原画
                        {selectedArtifact.file_size_bytes
                          ? ` (${formatSizeMb(selectedArtifact.file_size_bytes)})`
                          : ""}
                      </button>
                    </div>
                  </div>
                )}
              </div>
            )}

            {detail && (
              <div className="tabs">
                <button
                  className={`tab-btn ${inspectorTab === "storyboard" ? "active" : ""}`}
                  onClick={() => setInspectorTab("storyboard")}
                >
                  <FileText size={13} style={{ marginRight: 5, verticalAlign: -2 }} />
                  {isEditing ? "剪辑增强方案" : isDigitalHuman ? "数字人表演蓝图" : "分镜脚本"}
                  {hasStoryboard
                    ? ` (${activeStoryboard!.scenes.length} ${isNative ? "镜" : isEditing || isDigitalHuman ? "段" : "幕"})`
                    : ""}
                </button>
                <button
                  className={`tab-btn ${inspectorTab === "code" ? "active" : ""}`}
                  onClick={() => setInspectorTab("code")}
                >
                  {isNative ? (
                    <Sparkles size={13} style={{ marginRight: 5, verticalAlign: -2 }} />
                  ) : (
                    <Code2 size={13} style={{ marginRight: 5, verticalAlign: -2 }} />
                  )}
                  {isNative
                    ? "生成清单"
                    : isOrchestration
                    ? "Blender 脚本"
                    : isEditing
                    ? "剪辑与体检日志"
                    : isDigitalHuman
                    ? "对齐与 Blender 脚本"
                    : "生成代码"}
                </button>
                <button
                  className={`tab-btn ${inspectorTab === "qc" ? "active" : ""}`}
                  onClick={() => setInspectorTab("qc")}
                >
                  <ShieldCheck size={13} style={{ marginRight: 5, verticalAlign: -2 }} />
                  质量报告
                </button>
              </div>
            )}

            {!detail ? (
              <div className="empty-state" style={{ marginTop: 24 }}>
                <Film size={28} style={{ color: "var(--accent)", marginBottom: 8 }} />
                <p style={{ margin: "0 0 8px", fontSize: 14, fontWeight: 600, color: "var(--text)" }}>
                  脚本审阅与成片预览区
                </p>
                <p style={{ margin: 0, fontSize: 12.5, lineHeight: 1.6 }}>
                  {isNative
                    ? "提交创意后，Qoder 通用大模型将先输出可逐镜编辑的影视分镜与提示词；确认审批后再启动原生多模态视频生成。"
                    : "提交创意后，将先在此呈现可编辑的完整分镜与口语脚本；你确认审批后才会合成语音并渲染视频。"}
                </p>
              </div>
            ) : inspectorTab === "storyboard" ? (
              hasStoryboard ? (
                <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
                  <div className="script-toolbar">
                    <div style={{ fontSize: 12, color: "var(--muted)" }}>
                      {isNative ? (
                        <>
                          共 <strong>{activeStoryboard!.scenes.length}</strong> 个镜头 · 预计{" "}
                          <strong>{totalPlannedSec}s</strong>
                          {activeStoryboard?.visual_style ? ` · ${activeStoryboard.visual_style.slice(0, 26)}` : ""}
                        </>
                      ) : (
                        <>
                          共 <strong>{activeStoryboard!.scenes.length}</strong> 幕 · 约{" "}
                          <strong>{totalNarrationChars}</strong> 字旁白（自然语速决定成片时长）
                        </>
                      )}
                    </div>
                    <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                      {!editingScript ? (
                        <button
                          className="btn"
                          style={{ padding: "5px 10px", fontSize: 12 }}
                          disabled={isRunActive}
                          onClick={() => setEditingScript(true)}
                        >
                          <Edit3 size={13} />
                          编辑脚本
                        </button>
                      ) : (
                        <>
                          <button
                            className="btn"
                            style={{ padding: "5px 10px", fontSize: 12 }}
                            onClick={() => {
                              setDraftDoc(
                                detail.latest_storyboard
                                  ? JSON.parse(JSON.stringify(detail.latest_storyboard))
                                  : null
                              );
                              setEditingScript(false);
                            }}
                          >
                            取消
                          </button>
                          <button
                            className="btn btn-primary"
                            style={{ padding: "5px 10px", fontSize: 12 }}
                            disabled={savingScript}
                            onClick={() => void handleSaveScript()}
                          >
                            <Save size={13} />
                            {savingScript ? "保存中..." : "保存修改"}
                          </button>
                        </>
                      )}

                      <button
                        className="btn btn-primary"
                        style={{ padding: "5px 11px", fontSize: 12 }}
                        disabled={isRunActive || approving}
                        onClick={() => void handleApproveAndRender()}
                      >
                        <Play size={13} />
                        {approving
                          ? "派发中..."
                          : selectedArtifact
                          ? isEditing
                            ? "按当前方案重新增强视频"
                            : "按当前脚本重新生成视频"
                          : isOrchestration
                          ? "审批 3D 蓝图并启动 Blender 制片"
                          : isEditing
                          ? "审批方案并执行视频增强"
                          : isDigitalHuman
                          ? "审批蓝图并生成数字人视频"
                          : "审批脚本并生成视频"}
                      </button>
                    </div>
                  </div>

                  {isDigitalHuman && (activeStoryboard?.character || activeStoryboard?.scene) && (
                    <div className="scene-card" style={{ background: "var(--surface-2)" }}>
                      <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap", marginBottom: 6 }}>
                        <span className="badge badge-accent">GNM 数字人与演播室配置</span>
                        {activeStoryboard.character?.id && (
                          <span className="badge">角色 {activeStoryboard.character.id}</span>
                        )}
                        {activeStoryboard.character?.gender && (
                          <span className="badge">{activeStoryboard.character.gender}</span>
                        )}
                        {activeStoryboard.character?.outfit && (
                          <span className="badge">穿搭 {activeStoryboard.character.outfit}</span>
                        )}
                        {activeStoryboard.scene?.template && (
                          <span className="badge">场景 {activeStoryboard.scene.template}</span>
                        )}
                      </div>
                      {activeStoryboard.character?.style_summary && (
                        <div className="scene-visual-note">
                          <strong>角色造型：</strong>
                          {activeStoryboard.character.style_summary}
                        </div>
                      )}
                      {editingScript && !isDanceMode ? (
                        <div style={{ display: "flex", flexDirection: "column", gap: 6, marginTop: 6 }}>
                          <label className="form-label" style={{ fontSize: 11.5 }}>
                            演播大屏标题 (screen_title)
                            <input
                              className="input"
                              style={{ fontSize: 12 }}
                              value={draftDoc?.scene?.screen_title || ""}
                              placeholder="留空则不挂载大屏，填写后自动生成 1920×1080 锐利演播屏"
                              onChange={(e) =>
                                setDraftDoc((prev) =>
                                  prev
                                    ? {
                                        ...prev,
                                        scene: { ...(prev.scene || {}), screen_title: e.target.value },
                                      }
                                    : prev
                                )
                              }
                            />
                          </label>
                          <label className="form-label" style={{ fontSize: 11.5 }}>
                            演播大屏要点（每行一条，最多 4 条）
                            <textarea
                              className="textarea"
                              style={{ minHeight: 58, fontSize: 12 }}
                              value={(draftDoc?.scene?.screen_bullets || []).join("\n")}
                              onChange={(e) => {
                                const lines = e.target.value
                                  .split("\n")
                                  .map((x) => x.trim())
                                  .filter(Boolean)
                                  .slice(0, 4);
                                setDraftDoc((prev) =>
                                  prev
                                    ? {
                                        ...prev,
                                        scene: { ...(prev.scene || {}), screen_bullets: lines },
                                      }
                                    : prev
                                );
                              }}
                            />
                          </label>
                        </div>
                      ) : (
                        activeStoryboard.scene?.screen_title && (
                          <div className="scene-visual-note">
                            <strong>演播大屏：</strong>
                            {activeStoryboard.scene.screen_title}
                            {activeStoryboard.scene.screen_bullets && activeStoryboard.scene.screen_bullets.length > 0
                              ? `（${activeStoryboard.scene.screen_bullets.join(" / ")}）`
                              : ""}
                          </div>
                        )
                      )}
                    </div>
                  )}

                  {isEditing && activeStoryboard?.source_info && (
                    <div className="scene-card" style={{ background: "var(--surface-2)" }}>
                      <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap", marginBottom: 6 }}>
                        <span className="badge badge-accent">原片技术体检</span>
                        {activeStoryboard.source_info.plugin_id && (
                          <span className="badge">来源: {activeStoryboard.source_info.plugin_id}</span>
                        )}
                        {activeStoryboard.source_info.width && (
                          <span className="badge">
                            {activeStoryboard.source_info.width}×{activeStoryboard.source_info.height} ·{" "}
                            {activeStoryboard.source_info.fps || 30}fps
                          </span>
                        )}
                        {activeStoryboard.source_info.duration_sec !== undefined && (
                          <span className="badge">{activeStoryboard.source_info.duration_sec.toFixed(1)}s</span>
                        )}
                        {activeStoryboard.source_info.loudness_lufs !== null &&
                          activeStoryboard.source_info.loudness_lufs !== undefined && (
                            <span className="badge">{activeStoryboard.source_info.loudness_lufs} LUFS</span>
                          )}
                      </div>
                      {activeStoryboard.source_info.filename && (
                        <div className="scene-visual-note">
                          <strong>源文件：</strong>
                          {activeStoryboard.source_info.filename}
                          {activeStoryboard.source_info.file_size_mb ? ` (${activeStoryboard.source_info.file_size_mb} MB)` : ""}
                        </div>
                      )}
                      {activeStoryboard.source_info.diagnostics && activeStoryboard.source_info.diagnostics.length > 0 && (
                        <div className="scene-visual-note">
                          <strong>诊断建议：</strong>
                          {activeStoryboard.source_info.diagnostics.join("；")}
                        </div>
                      )}
                    </div>
                  )}

                  {isEditing && activeStoryboard?.enhancement_plan && (
                    <div className="scene-card" style={{ background: "var(--surface-2)" }}>
                      <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap", marginBottom: 6 }}>
                        <span className="badge badge-accent">本地增强方案</span>
                        {activeStoryboard.enhancement_plan.target_aspect_ratio && (
                          <span className="badge">画幅 {activeStoryboard.enhancement_plan.target_aspect_ratio}</span>
                        )}
                        {activeStoryboard.enhancement_plan.color_grade_preset && (
                          <span className="badge">调色 {activeStoryboard.enhancement_plan.color_grade_preset}</span>
                        )}
                        {activeStoryboard.enhancement_plan.audio_mode && (
                          <span className="badge">音频 {activeStoryboard.enhancement_plan.audio_mode}</span>
                        )}
                        {activeStoryboard.enhancement_plan.subtitle_style && (
                          <span className="badge">字幕 {activeStoryboard.enhancement_plan.subtitle_style}</span>
                        )}
                      </div>
                      {activeStoryboard.enhancement_plan.notes && (
                        <div className="scene-visual-note">{activeStoryboard.enhancement_plan.notes}</div>
                      )}
                    </div>
                  )}

                  {isOrchestration && activeStoryboard?.world_bible && (
                    <div
                      className="scene-card"
                      style={{ background: "var(--surface-2)", borderColor: "var(--border)" }}
                    >
                      <div style={{ display: "flex", alignItems: "center", gap: 6, marginBottom: 6 }}>
                        <span className="badge badge-accent">3D 世界观与布光</span>
                        {activeStoryboard.world_bible.hdri_keywords && (
                          <span className="badge">HDRI: {activeStoryboard.world_bible.hdri_keywords}</span>
                        )}
                      </div>
                      {activeStoryboard.world_bible.visual_style && (
                        <div className="scene-visual-note">
                          <strong>美术风格：</strong>
                          {activeStoryboard.world_bible.visual_style}
                        </div>
                      )}
                      {activeStoryboard.world_bible.lighting_mood && (
                        <div className="scene-visual-note">
                          <strong>布光氛围：</strong>
                          {activeStoryboard.world_bible.lighting_mood}
                        </div>
                      )}
                      {activeStoryboard.world_bible.environment_plan && (
                        <div className="scene-visual-note">
                          <strong>场景搭建：</strong>
                          {activeStoryboard.world_bible.environment_plan}
                        </div>
                      )}
                    </div>
                  )}

                  {isOrchestration && activeStoryboard?.characters && activeStoryboard.characters.length > 0 && (
                    <div className="scene-card" style={{ background: "var(--surface-2)" }}>
                      <div style={{ marginBottom: 6 }}>
                        <span className="badge badge-accent">
                          3D 角色与骨骼规划 ({activeStoryboard.characters.length})
                        </span>
                      </div>
                      <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                        {activeStoryboard.characters.map((ch, ci) => (
                          <div key={`${ch.name}-${ci}`} style={{ fontSize: 12.5, lineHeight: 1.55 }}>
                            <strong>{ch.name}</strong>
                            {ch.rig_type && (
                              <span className="badge" style={{ marginLeft: 6, fontSize: 10.5 }}>
                                {ch.rig_type}
                              </span>
                            )}
                            {ch.parts_breakdown && (
                              <div style={{ color: "var(--muted)" }}>部件：{ch.parts_breakdown}</div>
                            )}
                            {ch.materials && <div style={{ color: "var(--muted)" }}>材质：{ch.materials}</div>}
                          </div>
                        ))}
                      </div>
                    </div>
                  )}

                  {isOrchestration && activeStoryboard?.concept_assets && activeStoryboard.concept_assets.length > 0 && (
                    <div className="scene-card" style={{ background: "var(--surface-2)" }}>
                      <div style={{ marginBottom: 6 }}>
                        <span className="badge badge-accent">
                          概念参考图计划 ({activeStoryboard.concept_assets.length})
                        </span>
                      </div>
                      <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                        {activeStoryboard.concept_assets.map((ca, ai) => (
                          <div key={`${ca.id}-${ai}`} style={{ fontSize: 12, lineHeight: 1.5 }}>
                            <strong>{ca.title || ca.id}</strong>
                            <div style={{ color: "var(--muted)" }}>{ca.prompt}</div>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}

                  {activeStoryboard!.scenes.map((sc, idx) => (
                    <div key={`${sc.id || idx}-${idx}`} className="scene-card">
                      <div
                        style={{
                          display: "flex",
                          justifyContent: "space-between",
                          alignItems: "center",
                          gap: 8,
                          marginBottom: 8,
                        }}
                      >
                        <span className="badge badge-accent">
                          {isNative
                            ? `镜头 ${idx + 1}`
                            : isEditing
                            ? `片段 ${idx + 1}`
                            : isDigitalHuman
                            ? `台词段 ${idx + 1}`
                            : `第 ${idx + 1} 幕`}
                        </span>
                        <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                          {isNative ? (
                            <>
                              <span className="badge">{sc.duration_sec || 5}s</span>
                              <span className="badge">{sc.mode || "text_to_video"}</span>
                            </>
                          ) : isEditing ? (
                            <>
                              <span className="badge">
                                {Number(sc.start_sec ?? 0).toFixed(1)}s – {Number(sc.end_sec ?? 0).toFixed(1)}s
                              </span>
                              {Number(sc.speed || 1) !== 1 && (
                                <span className="badge">{Number(sc.speed).toFixed(2)}x</span>
                              )}
                            </>
                          ) : isDigitalHuman ? (
                            <>
                              {sc.camera && <span className="badge">{String(sc.camera)}</span>}
                              {sc.gaze && <span className="badge">视线 {String(sc.gaze)}</span>}
                            </>
                          ) : (
                            Boolean(sc.voice) && <span className="badge">{String(sc.voice)}</span>
                          )}
                          {editingScript && activeStoryboard!.scenes.length > 1 && (
                            <button
                              type="button"
                              className="btn btn-ghost"
                              style={{ padding: 3 }}
                              onClick={() => removeDraftScene(idx)}
                            >
                              <Trash2 size={13} />
                            </button>
                          )}
                        </div>
                      </div>

                      {editingScript ? (
                        isNative ? (
                          <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                            <div style={{ display: "grid", gridTemplateColumns: "1fr 90px 150px", gap: 8 }}>
                              <label className="form-label">
                                镜头标题
                                <input
                                  className="input"
                                  value={sc.title || ""}
                                  onChange={(e) => updateDraftScene(idx, "title", e.target.value)}
                                />
                              </label>
                              <label className="form-label">
                                时长 (秒)
                                <input
                                  className="input"
                                  type="number"
                                  min={2}
                                  max={45}
                                  value={Number(sc.duration_sec || 5)}
                                  onChange={(e) =>
                                    updateDraftScene(
                                      idx,
                                      "duration_sec",
                                      Math.max(2, Math.min(45, Number(e.target.value) || 5))
                                    )
                                  }
                                />
                              </label>
                              <label className="form-label">
                                生成模式
                                <select
                                  className="select"
                                  value={sc.mode || "text_to_video"}
                                  onChange={(e) => updateDraftScene(idx, "mode", e.target.value)}
                                >
                                  <option value="text_to_video">文生视频</option>
                                  <option value="first_frame_to_video">首帧生视频</option>
                                  <option value="reference_to_video">参考图生视频</option>
                                </select>
                              </label>
                            </div>
                            <label className="form-label">
                              视频生成提示词（主体动作、运镜、光影、质感）
                              <textarea
                                className="textarea"
                                rows={3}
                                value={String(sc.video_prompt || "")}
                                onChange={(e) => updateDraftScene(idx, "video_prompt", e.target.value)}
                              />
                            </label>
                            <label className="form-label">
                              原生音效 / 氛围提示
                              <input
                                className="input"
                                value={String(sc.audio_cue || "")}
                                onChange={(e) => updateDraftScene(idx, "audio_cue", e.target.value)}
                              />
                            </label>
                            <label className="form-label">
                              台词 / 旁白（可选，开启本地 TTS 叠加时朗读）
                              <textarea
                                className="textarea"
                                rows={2}
                                value={sc.narration || ""}
                                onChange={(e) => updateDraftScene(idx, "narration", e.target.value)}
                              />
                            </label>
                          </div>
                        ) : isEditing ? (
                          <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                            <div style={{ display: "grid", gridTemplateColumns: "1fr 88px 88px 80px", gap: 8 }}>
                              <label className="form-label">
                                片段标题
                                <input
                                  className="input"
                                  value={sc.title || ""}
                                  onChange={(e) => updateDraftScene(idx, "title", e.target.value)}
                                />
                              </label>
                              <label className="form-label">
                                起始(秒)
                                <input
                                  className="input"
                                  type="number"
                                  step={0.1}
                                  min={0}
                                  value={Number(sc.start_sec ?? 0)}
                                  onChange={(e) => updateDraftScene(idx, "start_sec", Math.max(0, Number(e.target.value) || 0))}
                                />
                              </label>
                              <label className="form-label">
                                结束(秒)
                                <input
                                  className="input"
                                  type="number"
                                  step={0.1}
                                  min={0.1}
                                  value={Number(sc.end_sec ?? 5)}
                                  onChange={(e) => updateDraftScene(idx, "end_sec", Math.max(0.1, Number(e.target.value) || 0.1))}
                                />
                              </label>
                              <label className="form-label">
                                倍速
                                <input
                                  className="input"
                                  type="number"
                                  step={0.05}
                                  min={0.5}
                                  max={2.5}
                                  value={Number(sc.speed ?? 1.0)}
                                  onChange={(e) => updateDraftScene(idx, "speed", Math.max(0.5, Math.min(2.5, Number(e.target.value) || 1.0)))}
                                />
                              </label>
                            </div>
                            <label className="form-label">
                              字幕文案 / 重配解说词
                              <textarea
                                className="textarea"
                                rows={2}
                                value={sc.narration || ""}
                                onChange={(e) => updateDraftScene(idx, "narration", e.target.value)}
                              />
                            </label>
                            <label className="form-label">
                              画面处理说明
                              <input
                                className="input"
                                value={String(sc.visual_plan || "")}
                                onChange={(e) => updateDraftScene(idx, "visual_plan", e.target.value)}
                              />
                            </label>
                          </div>
                        ) : (
                          <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                            <label className="form-label">
                              分镜标题
                              <input
                                className="input"
                                value={sc.title || ""}
                                onChange={(e) => updateDraftScene(idx, "title", e.target.value)}
                              />
                            </label>
                            <label className="form-label">
                              口语旁白（将由本地 Qwen3-TTS 朗读）
                              <textarea
                                className="textarea"
                                rows={3}
                                value={sc.narration || ""}
                                onChange={(e) => updateDraftScene(idx, "narration", e.target.value)}
                              />
                            </label>
                            <label className="form-label">
                              画面与动效构想
                              <textarea
                                className="textarea"
                                rows={2}
                                value={String(sc.visual_plan || "")}
                                onChange={(e) => updateDraftScene(idx, "visual_plan", e.target.value)}
                              />
                            </label>
                            {isOrchestration && (
                              <>
                                <label className="form-label">
                                  角色骨骼动作表演
                                  <input
                                    className="input"
                                    value={String(sc.character_action || "")}
                                    onChange={(e) => updateDraftScene(idx, "character_action", e.target.value)}
                                  />
                                </label>
                                <label className="form-label">
                                  3D 摄像机机位与运镜
                                  <input
                                    className="input"
                                    value={String(sc.camera_motion || "")}
                                    onChange={(e) => updateDraftScene(idx, "camera_motion", e.target.value)}
                                  />
                                </label>
                              </>
                            )}
                            {isDigitalHuman && (
                              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8 }}>
                                <label className="form-label">
                                  机位运镜
                                  <select
                                    className="select"
                                    value={String(sc.camera || "medium_shot")}
                                    onChange={(e) => updateDraftScene(idx, "camera", e.target.value)}
                                  >
                                    <option value="medium_shot">medium_shot (主播中景)</option>
                                    <option value="close_up">close_up (口型特写)</option>
                                    <option value="slow_push_in">slow_push_in (缓慢推进)</option>
                                    <option value="gentle_pan">gentle_pan (平缓横摇)</option>
                                    <option value="side_angle_cut">side_angle_cut (侧机位切换)</option>
                                  </select>
                                </label>
                                <label className="form-label">
                                  视线方向
                                  <select
                                    className="select"
                                    value={String(sc.gaze || "camera")}
                                    onChange={(e) => updateDraftScene(idx, "gaze", e.target.value)}
                                  >
                                    <option value="camera">camera (直视镜头)</option>
                                    <option value="screen">screen (看向大屏)</option>
                                    <option value="left">left (偏向左侧)</option>
                                    <option value="right">right (偏向右侧)</option>
                                  </select>
                                </label>
                              </div>
                            )}
                          </div>
                        )
                      ) : isNative ? (
                        <>
                          <div style={{ fontWeight: 700, fontSize: 13.5, marginBottom: 6 }}>
                            {sc.title || sc.id}
                          </div>
                          {Boolean(sc.video_prompt) && (
                            <div style={{ fontSize: 12.8, color: "var(--text)", lineHeight: 1.65 }}>
                              {String(sc.video_prompt)}
                            </div>
                          )}
                          {Boolean(sc.camera_motion) && (
                            <div className="scene-visual-note">
                              <strong>运镜：</strong>
                              {String(sc.camera_motion)}
                            </div>
                          )}
                          {Boolean(sc.audio_cue) && (
                            <div className="scene-visual-note">
                              <strong>音效与声景：</strong>
                              {String(sc.audio_cue)}
                            </div>
                          )}
                          {Boolean(sc.narration) && (
                            <div className="scene-visual-note">
                              <strong>旁白/台词：</strong>
                              {sc.narration}
                            </div>
                          )}
                        </>
                      ) : (
                        <>
                          <div style={{ fontWeight: 700, fontSize: 13.5, marginBottom: 6 }}>
                            {sc.title || sc.id}
                          </div>
                          <div style={{ fontSize: 13, color: "var(--text)", lineHeight: 1.65 }}>
                            {sc.narration}
                          </div>
                          {isDigitalHuman && sc.expression && Object.keys(sc.expression).length > 0 && (
                            <div className="scene-visual-note">
                              <strong>面部表情：</strong>
                              {Object.entries(sc.expression)
                                .map(([k, v]) => `${k} ${Number(v).toFixed(2)}`)
                                .join(" · ")}
                            </div>
                          )}
                          {isDigitalHuman && Array.isArray(sc.actions) && sc.actions.length > 0 && (
                            <div style={{ display: "flex", gap: 6, flexWrap: "wrap", marginTop: 6 }}>
                              {sc.actions.map((act, ai) => (
                                <span key={`${act.type}-${ai}`} className="badge badge-accent" style={{ fontSize: 11 }}>
                                  手势 {act.type}
                                  {act.anchor || act.anchor_text ? ` @「${act.anchor || act.anchor_text}」` : ""}
                                  {act.target ? ` → ${act.target}` : ""}
                                </span>
                              ))}
                            </div>
                          )}
                          {Boolean(sc.character_action) && (
                            <div className="scene-visual-note">
                              <strong>角色骨骼动作：</strong>
                              {String(sc.character_action)}
                            </div>
                          )}
                          {Boolean(sc.camera_motion) && (
                            <div className="scene-visual-note">
                              <strong>3D 摄像机运镜：</strong>
                              {String(sc.camera_motion)}
                            </div>
                          )}
                          {Boolean(sc.visual_plan) && (
                            <div className="scene-visual-note">
                              <strong>画面设计：</strong>
                              {String(sc.visual_plan)}
                            </div>
                          )}
                        </>
                      )}
                    </div>
                  ))}

                  {editingScript && (
                    <button type="button" className="btn" onClick={addDraftScene}>
                      <Plus size={14} />
                      {isNative ? "新增一个镜头" : "新增一幕分镜"}
                    </button>
                  )}
                </div>
              ) : (
                <div className="empty-state" style={{ padding: 24 }}>
                  {isRunActive ? "AI 正在为你策划分镜脚本，请稍候..." : "尚无分镜脚本"}
                </div>
              )
            ) : inspectorTab === "code" ? (
              loadingSources ? (
                <div className="empty-state" style={{ padding: 20 }}>
                  <Loader2 size={18} className="spin" style={{ marginBottom: 6 }} />
                  <div>正在按需加载工程源码...</div>
                </div>
              ) : detail.latest_sources && Object.keys(detail.latest_sources).length > 0 ? (
                <div>
                  <div style={{ marginBottom: 8 }}>
                    <select
                      className="select"
                      style={{ width: "100%" }}
                      value={selectedCodeFile}
                      onChange={(e) => setSelectedCodeFile(e.target.value)}
                    >
                      {Object.keys(detail.latest_sources).map((fname) => (
                        <option key={fname} value={fname}>
                          {fname}
                        </option>
                      ))}
                    </select>
                  </div>
                  <pre className="code-block">{detail.latest_sources[selectedCodeFile] || ""}</pre>
                </div>
              ) : (
                <div className="empty-state" style={{ padding: 20 }}>
                  {isNative ? "成片生成完成后可在此检视分镜配置与生成清单" : "审批脚本并渲染视频后可在此检视生成的源码"}
                </div>
              )
            ) : detail.latest_qc ? (
              <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
                <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                  <CheckCircle2 size={16} color="var(--green)" />
                  <strong>
                    {(detail.latest_qc as { passed?: boolean }).passed
                      ? "全部确定性媒体质检已通过"
                      : "存在质量告警"}
                  </strong>
                </div>
                <pre className="code-block">{JSON.stringify(detail.latest_qc, null, 2)}</pre>
              </div>
            ) : (
              <div className="empty-state" style={{ padding: 20 }}>
                视频渲染完成后将自动生成媒体质量报告
              </div>
            )}
          </div>
        </section>
      </div>

      {/* Parameter Settings Modal — replaces bulky inline toolbar across all 5 paradigms */}
      {showSettingsModal && (
        <div className="modal-backdrop" onClick={() => setShowSettingsModal(false)}>
          <div className="modal-card modal-settings" onClick={(e) => e.stopPropagation()}>
            <div className="modal-settings-head">
              <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                <SlidersHorizontal size={16} color="var(--accent)" />
                <strong style={{ fontSize: 15 }}>
                  {formatParadigmShort(activeParadigm)} · 参数设置
                </strong>
              </div>
              <button type="button" className="btn btn-ghost" onClick={() => setShowSettingsModal(false)}>
                <X size={16} />
              </button>
            </div>

            <div className="modal-settings-body">
              {isNative ? (
                <div className="settings-grid">
                  <label className="form-label">
                    脚本模型 (Qoder)
                    <select className="select" value={qoderModel} onChange={(e) => setQoderModel(e.target.value)}>
                      {qoderAvailableModels.map((m) => (
                        <option key={m.id} value={m.id}>
                          {m.label}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="form-label">
                    生成通道
                    <select
                      className="select"
                      value={videoProvider}
                      onChange={(e) => setVideoProvider(e.target.value as "qoder_agent" | "direct_api")}
                    >
                      <option value="qoder_agent">Qoder Agent (Token Plan)</option>
                      <option value="direct_api">
                        API Key 直连{directApiConfigured ? " · 已配置" : " · 未配 Key"}
                      </option>
                    </select>
                  </label>
                  <label className="form-label">
                    视频模型
                    <select
                      className="select"
                      value={videoModel}
                      onChange={(e) =>
                        setVideoModel(e.target.value as "happywan" | "happywan_prime" | "wan" | "wan_prime")
                      }
                    >
                      {videoModelsList.map((vm) => (
                        <option key={vm.id} value={vm.id}>
                          {vm.label}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="form-label">
                    清晰度
                    <select
                      className="select"
                      value={videoResolution}
                      onChange={(e) => setVideoResolution(e.target.value as "720P" | "1080P")}
                    >
                      <option value="720P">720P (推荐)</option>
                      <option value="1080P">1080P 高清</option>
                    </select>
                  </label>
                  <label className="form-label">
                    画幅比例
                    <select
                      className="select"
                      value={aspectRatio}
                      onChange={(e) => setAspectRatio(e.target.value as "16:9" | "9:16" | "3:4")}
                    >
                      {aspectRatios.map((a) => (
                        <option key={a.ratio} value={a.ratio}>
                          {a.label}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="form-label">
                    音频模式
                    <select
                      className="select"
                      value={nativeAudioMode}
                      onChange={(e) =>
                        setNativeAudioMode(e.target.value as "native_audio" | "tts_voiceover" | "silent")
                      }
                    >
                      <option value="native_audio">原生音画同步</option>
                      <option value="tts_voiceover">叠加本地 Qwen3-TTS 配音</option>
                      <option value="silent">无声画面</option>
                    </select>
                  </label>
                  {nativeAudioMode === "tts_voiceover" && (
                    <label className="form-label settings-full">
                      配语音色
                      <select className="select" value={voice} onChange={(e) => setVoice(e.target.value)}>
                        {voices.map((v) => (
                          <option key={v.id} value={v.id}>
                            {v.label}
                          </option>
                        ))}
                      </select>
                    </label>
                  )}
                </div>
              ) : isOrchestration ? (
                <div className="settings-grid">
                  <label className="form-label">
                    导演 CLI
                    <select
                      className="select"
                      value={cliBackend}
                      onChange={(e) => {
                        void handleSwitchAgent(e.target.value, "");
                      }}
                    >
                      {(orchestratorClis.length > 0
                        ? orchestratorClis
                        : [
                            { id: "codex", label: "Codex CLI" },
                            { id: "antigravity", label: "Antigravity CLI (agy)" },
                            { id: "qoder", label: "Qoder CN CLI" },
                          ]
                      ).map((b) => (
                        <option key={b.id} value={b.id}>
                          {b.label}
                        </option>
                      ))}
                    </select>
                    {cliBackend === "qoder" && (
                      <span style={{ fontSize: 11, color: "#b45309", fontWeight: 400, marginTop: 4 }}>
                        提示：Qoder CN CLI 走 Qoder 官网账号登录额度，不读取百炼 Token Plan 直连 Key；数字人/舞蹈导演建议选 Codex CLI。
                      </span>
                    )}
                  </label>
                  <label className="form-label">
                    导演模型
                    <select className="select" value={model} onChange={(e) => setModel(e.target.value)}>
                      <option value="">
                        默认{resolvedDefaultModel ? ` (${resolvedDefaultModel})` : ""}
                      </option>
                      {availableModels.map((m) => (
                        <option key={m.id} value={m.id}>
                          {m.label} ({m.id})
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="form-label">
                    3D 视觉风格
                    <select
                      className="select"
                      value={blenderStyle}
                      onChange={(e) =>
                        setBlenderStyle(
                          e.target.value as "stylized_3d" | "mecha_scifi" | "product_arch" | "lowpoly_explainer"
                        )
                      }
                    >
                      <option value="stylized_3d">风格化 3D 动画</option>
                      <option value="mecha_scifi">科幻机甲 / 工业</option>
                      <option value="product_arch">产品展示 / 微缩建筑</option>
                      <option value="lowpoly_explainer">低多边形 3D 科普</option>
                    </select>
                  </label>
                  <label className="form-label">
                    概念参考图通道
                    <select
                      className="select"
                      value={conceptImageSource}
                      onChange={(e) =>
                        setConceptImageSource(e.target.value as "auto" | "codex_native" | "token_plan" | "skip")
                      }
                    >
                      <option value="auto">自动（Codex 原生生图优先）</option>
                      <option value="codex_native">Codex 原生生图</option>
                      <option value="token_plan">百炼 Token Plan ({imageModel})</option>
                      <option value="skip">跳过（直接 3D 建模）</option>
                    </select>
                  </label>
                  {conceptImageSource === "token_plan" && (
                    <label className="form-label settings-full">
                      概念生图模型
                      <select
                        className="select"
                        value={imageModel}
                        onChange={(e) => setImageModel(e.target.value as "qwen-image-3.0-pro" | "wan2.7-image-pro")}
                      >
                        <option value="qwen-image-3.0-pro">Qwen-Image 3.0 Pro</option>
                        <option value="wan2.7-image-pro">Wan 2.7 Image Pro</option>
                      </select>
                    </label>
                  )}
                  <label className="form-label">
                    渲染引擎
                    <select
                      className="select"
                      value={blenderRenderEngine}
                      onChange={(e) => setBlenderRenderEngine(e.target.value as "CYCLES" | "EEVEE")}
                    >
                      <option value="CYCLES">Cycles Metal GPU (电影光影)</option>
                      <option value="EEVEE">EEVEE Metal (实时极速)</option>
                    </select>
                  </label>
                  <label className="form-label">
                    渲染画质
                    <select
                      className="select"
                      value={blenderQuality}
                      onChange={(e) => setBlenderQuality(e.target.value as "preview" | "standard" | "cinema")}
                    >
                      <option value="preview">快速预览 (720p · 20spp)</option>
                      <option value="standard">标准成片 (720p · 36spp)</option>
                      <option value="cinema">电影精渲 (1080p · 72spp)</option>
                    </select>
                  </label>
                  <label className="form-label">
                    画幅比例
                    <select
                      className="select"
                      value={aspectRatio}
                      onChange={(e) => setAspectRatio(e.target.value as "16:9" | "9:16" | "3:4")}
                    >
                      {aspectRatios.map((a) => (
                        <option key={a.ratio} value={a.ratio}>
                          {a.label}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="form-label">
                    帧率
                    <select
                      className="select"
                      value={blenderFps}
                      onChange={(e) => setBlenderFps(Number(e.target.value))}
                    >
                      <option value={24}>24 fps (电影感)</option>
                      <option value={30}>30 fps (流畅)</option>
                    </select>
                  </label>
                  <div className="form-label settings-full">
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                      <span>复用资产库 3D / 影棚 / HDRI 资产（导演将直接加载，免从零建模）</span>
                      <button
                        type="button"
                        className="btn"
                        style={{ padding: "4px 10px", fontSize: 12 }}
                        onClick={() => setPickerTarget("orch_refs")}
                      >
                        <Boxes size={13} />
                        从资产库挑选 ({referenceAssetIds.length})
                      </button>
                    </div>
                    {referenceAssetIds.length > 0 ? (
                      <div className="ref-asset-chips">
                        {referenceAssetIds.map((rid) => {
                          const found = assets.find((a) => a.id === rid);
                          const thumb = found ? assetThumbSrc(found) : null;
                          return (
                            <span key={rid} className="ref-asset-chip">
                              {thumb && <img src={thumb} alt={found?.name || rid} />}
                              <span>{found?.name || rid}</span>
                              <button
                                type="button"
                                onClick={() =>
                                  setReferenceAssetIds((prev) => prev.filter((x) => x !== rid))
                                }
                                title="移除引用"
                              >
                                <X size={11} />
                              </button>
                            </span>
                          );
                        })}
                      </div>
                    ) : (
                      <div style={{ fontSize: 11.5, color: "var(--muted)" }}>
                        未指定复用资产，Blender 导演将按分镜蓝图从零程序化建模。
                      </div>
                    )}
                  </div>
                  <label className="form-label settings-full">
                    旁白音色
                    <select className="select" value={voice} onChange={(e) => setVoice(e.target.value)}>
                      {voices.map((v) => (
                        <option key={v.id} value={v.id}>
                          {v.label}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="form-label settings-full">
                    语音风格指令（可选）
                    <input
                      className="input"
                      placeholder="例如：清晰自然、节奏明快且有重点强调的科技解说语气"
                      value={voiceInstruct}
                      onChange={(e) => setVoiceInstruct(e.target.value)}
                    />
                  </label>
                  <div className="settings-toggles">
                    <label className="field-inline" style={{ cursor: "pointer" }}>
                      <input
                        type="checkbox"
                        checked={enableSubtitles}
                        onChange={(e) => setEnableSubtitles(e.target.checked)}
                      />
                      烧录中文字幕
                    </label>
                  </div>
                </div>
              ) : isEditing ? (
                <div className="settings-grid">
                  <label className="form-label">
                    导演 CLI
                    <select
                      className="select"
                      value={cliBackend}
                      onChange={(e) => {
                        void handleSwitchAgent(e.target.value, "");
                      }}
                    >
                      {(orchestratorClis.length > 0
                        ? orchestratorClis
                        : [
                            { id: "codex", label: "Codex CLI" },
                            { id: "antigravity", label: "Antigravity CLI (agy)" },
                            { id: "qoder", label: "Qoder CN CLI" },
                          ]
                      ).map((b) => (
                        <option key={b.id} value={b.id}>
                          {b.label}
                        </option>
                      ))}
                    </select>
                    {cliBackend === "qoder" && (
                      <span style={{ fontSize: 11, color: "#b45309", fontWeight: 400, marginTop: 4 }}>
                        提示：Qoder CN CLI 走 Qoder 官网账号登录额度，不读取百炼 Token Plan 直连 Key；数字人/舞蹈导演建议选 Codex CLI。
                      </span>
                    )}
                  </label>
                  <label className="form-label">
                    导演模型
                    <select className="select" value={model} onChange={(e) => setModel(e.target.value)}>
                      <option value="">
                        默认{resolvedDefaultModel ? ` (${resolvedDefaultModel})` : ""}
                      </option>
                      {availableModels.map((m) => (
                        <option key={m.id} value={m.id}>
                          {m.label} ({m.id})
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="form-label">
                    增强预设
                    <select
                      className="select"
                      value={editGoalPreset}
                      onChange={(e) =>
                        setEditGoalPreset(
                          e.target.value as
                            | "auto_enhance"
                            | "social_reframe"
                            | "highlight_cut"
                            | "dub_and_subtitle"
                            | "clean_watermark"
                        )
                      }
                    >
                      <option value="auto_enhance">全面画质与音画精修</option>
                      <option value="social_reframe">横屏转竖屏社媒二创</option>
                      <option value="highlight_cut">高能精剪去冗余</option>
                      <option value="dub_and_subtitle">AI 重配解说 + 字幕</option>
                      <option value="clean_watermark">去水印与洁净修复</option>
                    </select>
                  </label>
                  <label className="form-label">
                    视频下载器
                    <select
                      className="select"
                      value={downloaderPlugin === "ghost_downloader" ? "auto" : downloaderPlugin}
                      onChange={(e) => setDownloaderPlugin(e.target.value)}
                    >
                      <option value="auto">自动（直链优先 HTTP，视频站走 yt-dlp）</option>
                      {downloaderPlugins.length > 0 ? (
                        downloaderPlugins.map((dp) => (
                          <option key={dp.id} value={dp.id} disabled={!dp.available}>
                            {dp.label}
                            {!dp.available ? " [离线]" : ""}
                          </option>
                        ))
                      ) : (
                        <>
                          <option value="yt_dlp">yt-dlp（全站视频 · 多线程分片）</option>
                          <option value="direct_http">HTTP 直链流式下载</option>
                        </>
                      )}
                    </select>
                  </label>
                  <label className="form-label">
                    输出比例
                    <select
                      className="select"
                      value={aspectRatio}
                      onChange={(e) => setAspectRatio(e.target.value as "16:9" | "9:16" | "3:4")}
                    >
                      {aspectRatios.map((a) => (
                        <option key={a.ratio} value={a.ratio}>
                          {a.label}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="form-label">
                    调色风格
                    <select
                      className="select"
                      value={colorGradePreset}
                      onChange={(e) =>
                        setColorGradePreset(
                          e.target.value as "natural_clean" | "warm_cinema" | "cool_tech" | "vivid_commercial" | "none"
                        )
                      }
                    >
                      <option value="natural_clean">清透自然增强</option>
                      <option value="warm_cinema">暖调电影质感</option>
                      <option value="cool_tech">冷调科技高反差</option>
                      <option value="vivid_commercial">鲜明商业广告</option>
                      <option value="none">保持原片色彩</option>
                    </select>
                  </label>
                  <label className="form-label">
                    音频处理
                    <select
                      className="select"
                      value={editAudioMode}
                      onChange={(e) =>
                        setEditAudioMode(
                          e.target.value as "enhance_original" | "keep_original" | "dub_replace" | "voiceover_duck"
                        )
                      }
                    >
                      <option value="enhance_original">原声人声增强 (-16 LUFS)</option>
                      <option value="keep_original">保留原声不做处理</option>
                      <option value="voiceover_duck">压低原声 + Qwen3-TTS 解说</option>
                      <option value="dub_replace">Qwen3-TTS 替换全片配音</option>
                    </select>
                  </label>
                  <label className="form-label">
                    字幕样式
                    <select
                      className="select"
                      value={subtitleStyle}
                      onChange={(e) =>
                        setSubtitleStyle(e.target.value as "clean_zh" | "viral_bold" | "bilingual" | "none")
                      }
                    >
                      <option value="clean_zh">清爽中文安全区</option>
                      <option value="viral_bold">短视频醒目大字</option>
                      <option value="bilingual">中英双语字幕</option>
                      <option value="none">不烧录字幕</option>
                    </select>
                  </label>
                  {(editAudioMode === "dub_replace" || editAudioMode === "voiceover_duck") && (
                    <label className="form-label">
                      解说音色
                      <select className="select" value={voice} onChange={(e) => setVoice(e.target.value)}>
                        {voices.map((v) => (
                          <option key={v.id} value={v.id}>
                            {v.label}
                          </option>
                        ))}
                      </select>
                    </label>
                  )}
                  {(editAudioMode === "dub_replace" || editAudioMode === "voiceover_duck") && (
                    <label className="form-label settings-full">
                      语音风格指令（可选）
                      <input
                        className="input"
                        placeholder="例如：清晰自然、节奏明快的科技解说语气"
                        value={voiceInstruct}
                        onChange={(e) => setVoiceInstruct(e.target.value)}
                      />
                    </label>
                  )}
                  <div className="settings-toggles">
                    <label className="field-inline" style={{ cursor: "pointer" }}>
                      <input
                        type="checkbox"
                        checked={enableDenoise}
                        onChange={(e) => setEnableDenoise(e.target.checked)}
                      />
                      画面降噪
                    </label>
                    <label className="field-inline" style={{ cursor: "pointer" }}>
                      <input
                        type="checkbox"
                        checked={enableStabilize}
                        onChange={(e) => setEnableStabilize(e.target.checked)}
                      />
                      画面防抖
                    </label>
                    <label className="field-inline" style={{ cursor: "pointer" }}>
                      <input
                        type="checkbox"
                        checked={autoRemoveSilence}
                        onChange={(e) => setAutoRemoveSilence(e.target.checked)}
                      />
                      自动去静音
                    </label>
                  </div>
                </div>
              ) : isDigitalHuman ? (
                <div className="settings-grid">
                  <div className="form-label settings-full">
                    数字人演出模式
                    <div style={{ display: "flex", gap: 8 }}>
                      <button
                        type="button"
                        className={`filter-pill ${dhMode === "speech" ? "active" : ""}`}
                        onClick={() => setDhMode("speech")}
                      >
                        口播讲解 (Speech · 精准中文口型 + 4K 影棚)
                      </button>
                      <button
                        type="button"
                        className={`filter-pill ${dhMode === "dance" ? "active" : ""}`}
                        onClick={() => setDhMode("dance")}
                      >
                        <Music size={12} style={{ marginRight: 4, verticalAlign: -1 }} />
                        舞蹈 MV (Dance · 全身 22 骨动捕 + 发裙物理 + 3D 节拍舞台)
                      </button>
                    </div>
                  </div>
                  <label className="form-label">
                    导演 CLI
                    <select
                      className="select"
                      value={cliBackend}
                      onChange={(e) => {
                        void handleSwitchAgent(e.target.value, "");
                      }}
                    >
                      {(orchestratorClis.length > 0
                        ? orchestratorClis
                        : [
                            { id: "codex", label: "Codex CLI" },
                            { id: "antigravity", label: "Antigravity CLI (agy)" },
                            { id: "qoder", label: "Qoder CN CLI" },
                          ]
                      ).map((b) => (
                        <option key={b.id} value={b.id}>
                          {b.label}
                        </option>
                      ))}
                    </select>
                    {cliBackend === "qoder" && (
                      <span style={{ fontSize: 11, color: "#b45309", fontWeight: 400, marginTop: 4 }}>
                        提示：Qoder CN CLI 走 Qoder 官网账号登录额度，不读取百炼 Token Plan 直连 Key；数字人/舞蹈导演建议选 Codex CLI。
                      </span>
                    )}
                  </label>
                  <label className="form-label">
                    导演模型
                    <select className="select" value={model} onChange={(e) => setModel(e.target.value)}>
                      <option value="">
                        默认{resolvedDefaultModel ? ` (${resolvedDefaultModel})` : ""}
                      </option>
                      {availableModels.map((m) => (
                        <option key={m.id} value={m.id}>
                          {m.label} ({m.id})
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="form-label">
                    虚拟人来源
                    <select
                      className="select"
                      value={avatarType === "custom_upload" ? "custom_upload" : "vrm_virtual"}
                      onChange={(e) => {
                        const nextType = e.target.value as "vrm_virtual" | "custom_upload";
                        setAvatarType(nextType);
                        if (nextType === "vrm_virtual") {
                          const firstVrm = nodeAvatars.find((a) => a.avatar_type === "vrm_virtual" || a.id.startsWith("vroid_"));
                          setAvatarId(firstVrm ? firstVrm.id : "vroid_sakura");
                          if (firstVrm?.default_voice) setVoice(firstVrm.default_voice);
                        }
                      }}
                    >
                      <option value="vrm_virtual">预置虚拟主播 (VRoid .vrm)</option>
                      <option value="custom_upload">上传自定义 .vrm / .glb / .fbx</option>
                    </select>
                  </label>
                  {avatarType === "custom_upload" ? (
                    <div className="form-label">
                      自定义模型文件
                      <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                        <label className="btn" style={{ padding: "7px 12px", fontSize: 12.5, cursor: "pointer" }}>
                          <Upload size={13} />
                          {uploadingAvatar ? "上传中..." : avatarUploadId ? "重新上传模型" : "选择 .vrm / .glb / .fbx"}
                          <input
                            type="file"
                            accept=".vrm,.glb,.gltf,.fbx"
                            style={{ display: "none" }}
                            disabled={uploadingAvatar}
                            onChange={(e) => {
                              const f = e.target.files?.[0];
                              if (f) void handleUploadAvatarAsset(f);
                              e.target.value = "";
                            }}
                          />
                        </label>
                        {avatarUploadId && (
                          <span className="badge badge-active" style={{ maxWidth: 180, overflow: "hidden", textOverflow: "ellipsis" }}>
                            {avatarUploadFilename || avatarId}
                          </span>
                        )}
                      </div>
                    </div>
                  ) : (
                    (() => {
                      const curAvatar = assets.find((a) => a.id === avatarId);
                      const curThumb = curAvatar ? assetThumbSrc(curAvatar) : null;
                      const curName =
                        curAvatar?.name ||
                        nodeAvatars.find((a) => a.id === avatarId)?.name ||
                        avatarId;
                      return (
                        <div className="form-label settings-full">
                          虚拟主播角色（可视化资产卡片）
                          <div className="asset-visual-picker-card">
                            <div className="asset-visual-picker-thumb square">
                              {curThumb ? (
                                <img src={curThumb} alt={curName} />
                              ) : (
                                renderCategoryIcon("avatar", 22)
                              )}
                            </div>
                            <div className="asset-visual-picker-info">
                              <strong>{curName}</strong>
                              <span>{curAvatar?.summary || `资产 ID: ${avatarId}`}</span>
                            </div>
                            <button
                              type="button"
                              className="btn"
                              style={{ padding: "6px 11px", fontSize: 12, flexShrink: 0 }}
                              onClick={() => setPickerTarget("dh_avatar")}
                            >
                              <Boxes size={13} />
                              可视化挑选
                            </button>
                          </div>
                        </div>
                      );
                    })()
                  )}
                  {dhMode === "dance" ? (
                    <>
                      {(() => {
                        const readyMotions = assets.filter((a) => a.category === "motion" && a.status === "ready");
                        const activeMotion =
                          readyMotions.find((m) => m.id === danceMotionId) || readyMotions[0] || null;
                        const motThumb = activeMotion ? assetThumbSrc(activeMotion) : null;
                        return (
                          <div className="form-label settings-full">
                            舞蹈动作资产（支持 Mixamo FBX/BVH、MMD VMD 或从参考舞蹈视频提取）
                            <div className="asset-visual-picker-card">
                              <div className="asset-visual-picker-thumb wide">
                                {motThumb ? (
                                  <img src={motThumb} alt={activeMotion?.name || "舞步"} />
                                ) : (
                                  renderCategoryIcon("motion", 22)
                                )}
                              </div>
                              <div className="asset-visual-picker-info">
                                <strong>{activeMotion ? activeMotion.name : "尚未选择舞步"}</strong>
                                <span>
                                  {activeMotion
                                    ? activeMotion.summary || `ID: ${activeMotion.id}`
                                    : "点击右侧从资产库挑选，或直接从舞蹈视频提取新舞步"}
                                </span>
                              </div>
                              <button
                                type="button"
                                className="btn"
                                style={{ padding: "6px 11px", fontSize: 12, flexShrink: 0 }}
                                onClick={() => setPickerTarget("dh_motion")}
                              >
                                <Music size={13} />
                                挑选舞步
                              </button>
                            </div>
                          </div>
                        );
                      })()}
                      <label className="form-label">
                        3D 歌舞舞台
                        <select
                          className="select"
                          value={danceStageTemplate}
                          onChange={(e) =>
                            setDanceStageTemplate(
                              e.target.value as
                                | "cyber_neon_stage"
                                | "golden_cabaret_stage"
                                | "kpop_white_cyc"
                                | "custom_3d"
                            )
                          }
                        >
                          <option value="cyber_neon_stage">霓虹赛博镜面舞台 (暗黑倒影 + 双色霓虹)</option>
                          <option value="golden_cabaret_stage">暖金高定演艺舞台 (金丝绒 + 暖调追光)</option>
                          <option value="kpop_white_cyc">韩流打歌纯白棚 (显白高定无影墙)</option>
                        </select>
                      </label>
                      <label className="form-label">
                        MV 运镜策略
                        <select
                          className="select"
                          value={danceCameraMode}
                          onChange={(e) =>
                            setDanceCameraMode(
                              e.target.value as "beat_auto" | "orbit_full" | "front_idol" | "vmd_camera"
                            )
                          }
                        >
                          <option value="beat_auto">BPM 节拍自动多机位切镜 (推荐)</option>
                          <option value="orbit_full">3/4 丝滑全景环绕</option>
                          <option value="front_idol">正面偶像全身直拍</option>
                          <option value="vmd_camera">MMD VMD 原镜头</option>
                        </select>
                      </label>
                      <label className="form-label">
                        MV 片段时长上限
                        <select
                          className="select"
                          value={danceMaxDurationSec}
                          onChange={(e) => setDanceMaxDurationSec(Number(e.target.value))}
                        >
                          <option value={8}>8 秒 (快速验证)</option>
                          <option value={12}>12 秒 (推荐高潮段)</option>
                          <option value={15}>15 秒 (短视频标准)</option>
                          <option value={20}>20 秒 (完整副歌)</option>
                          <option value={30}>30 秒 (长版 MV)</option>
                        </select>
                      </label>
                      <div className="form-label">
                        背景音乐 BGM（留空自动使用舞步伴生原曲）
                        <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                          <label className="btn" style={{ padding: "6px 11px", fontSize: 12, cursor: "pointer" }}>
                            <Upload size={12} />
                            {uploadingBgm ? "上传中..." : danceBgmUploadId ? "更换 BGM" : "上传 MP3/WAV"}
                            <input
                              type="file"
                              accept=".mp3,.wav,.m4a,.flac,.ogg"
                              style={{ display: "none" }}
                              disabled={uploadingBgm}
                              onChange={(e) => {
                                const f = e.target.files?.[0];
                                if (f) void handleUploadBgmAudio(f);
                                e.target.value = "";
                              }}
                            />
                          </label>
                          {danceBgmUploadId && (
                            <span className="badge badge-active">
                              {danceBgmFilename || "自定义 BGM"}
                              <button
                                type="button"
                                style={{ border: "none", background: "transparent", cursor: "pointer", marginLeft: 4 }}
                                onClick={() => {
                                  setDanceBgmUploadId("");
                                  setDanceBgmFilename("");
                                }}
                              >
                                ×
                              </button>
                            </span>
                          )}
                        </div>
                      </div>
                    </>
                  ) : (
                    <>
                      {(() => {
                        const curStudio = assets.find((a) => a.id === dhSceneTemplate);
                        const curStudioThumb = curStudio ? assetThumbSrc(curStudio) : null;
                        const curStudioName =
                          curStudio?.name || SCENE_LABELS[dhSceneTemplate] || dhSceneTemplate;
                        return (
                          <div className="form-label settings-full">
                            演播影棚（4K 实景虚化摄影棚）
                            <div className="asset-visual-picker-card">
                              <div className="asset-visual-picker-thumb wide">
                                {curStudioThumb ? (
                                  <img src={curStudioThumb} alt={curStudioName} />
                                ) : (
                                  renderCategoryIcon("studio_backdrop", 22)
                                )}
                              </div>
                              <div className="asset-visual-picker-info">
                                <strong>{curStudioName}</strong>
                                <span>
                                  {dhSceneTemplate === "custom"
                                    ? "运行时按下方描述即时生成 4K 虚化影棚"
                                    : curStudio?.summary || "4K 实景虚化虚拟制片摄影棚"}
                                </span>
                              </div>
                              <button
                                type="button"
                                className="btn"
                                style={{ padding: "6px 11px", fontSize: 12, flexShrink: 0 }}
                                onClick={() => setPickerTarget("dh_studio")}
                              >
                                <Boxes size={13} />
                                挑选影棚
                              </button>
                            </div>
                          </div>
                        );
                      })()}
                      <label className="form-label">
                        景别运镜
                        <select
                          className="select"
                          value={dhFraming}
                          onChange={(e) =>
                            setDhFraming(e.target.value as "half_body" | "close_up" | "dynamic_multicam")
                          }
                        >
                          <option value="half_body">半身主播中景</option>
                          <option value="close_up">人物口型特写</option>
                          <option value="dynamic_multicam">双机位动态切换</option>
                        </select>
                      </label>
                      {dhSceneTemplate === "custom" && (
                        <label className="form-label settings-full">
                          自定义 4K 演播影棚描述
                          <input
                            className="input"
                            placeholder="如：高空落地窗城市夜景演播厅、胡桃木书架与绿植、柔和暖调光影"
                            value={dhScenePrompt}
                            onChange={(e) => setDhScenePrompt(e.target.value)}
                          />
                        </label>
                      )}
                    </>
                  )}
                  <label className="form-label">
                    渲染引擎
                    <select
                      className="select"
                      value={dhRenderEngine}
                      onChange={(e) => setDhRenderEngine(e.target.value as "CYCLES" | "EEVEE")}
                    >
                      <option value="EEVEE">EEVEE Metal (实时极速推荐)</option>
                      <option value="CYCLES">Cycles Metal GPU (电影光影)</option>
                    </select>
                  </label>
                  <label className="form-label">
                    画质档位
                    <select
                      className="select"
                      value={dhQuality}
                      onChange={(e) => setDhQuality(e.target.value as "preview" | "standard" | "cinema")}
                    >
                      <option value="preview">快速预览 (720p)</option>
                      <option value="standard">标准成片 (720p 精渲)</option>
                      <option value="cinema">1080p 精渲</option>
                    </select>
                  </label>
                  <label className="form-label">
                    画幅比例
                    <select
                      className="select"
                      value={aspectRatio}
                      onChange={(e) => setAspectRatio(e.target.value as "16:9" | "9:16" | "3:4")}
                    >
                      {aspectRatios.map((a) => (
                        <option key={a.ratio} value={a.ratio}>
                          {a.label}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="form-label">
                    帧率
                    <select
                      className="select"
                      value={dhFps}
                      onChange={(e) => setDhFps(Number(e.target.value))}
                    >
                      <option value={24}>24 fps (推荐)</option>
                      <option value={30}>30 fps (流畅)</option>
                    </select>
                  </label>
                  <label className="form-label settings-full">
                    口播音色
                    <select className="select" value={voice} onChange={(e) => setVoice(e.target.value)}>
                      {voices.map((v) => (
                        <option key={v.id} value={v.id}>
                          {v.label}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="form-label settings-full">
                    语音风格指令（可选）
                    <input
                      className="input"
                      placeholder="例如：温暖亲和、节奏自然且富有感染力的主播口播语气"
                      value={voiceInstruct}
                      onChange={(e) => setVoiceInstruct(e.target.value)}
                    />
                  </label>
                  <div className="settings-toggles">
                    {dhMode === "dance" ? (
                      <label className="field-inline" style={{ cursor: "pointer" }}>
                        <input
                          type="checkbox"
                          checked={danceEnablePhysics}
                          onChange={(e) => setDanceEnablePhysics(e.target.checked)}
                        />
                        开启发丝与裙摆物理惯性烘焙
                      </label>
                    ) : (
                      <label className="field-inline" style={{ cursor: "pointer" }}>
                        <input
                          type="checkbox"
                          checked={enableSubtitles}
                          onChange={(e) => setEnableSubtitles(e.target.checked)}
                        />
                        烧录中文字幕
                      </label>
                    )}
                  </div>
                </div>
              ) : (
                <div className="settings-grid">
                  <label className="form-label">
                    代码引擎 CLI
                    <select
                      className="select"
                      value={cliBackend === "antigravity" ? "antigravity" : "codex"}
                      onChange={(e) => {
                        setCliBackend(e.target.value);
                        setModel("");
                      }}
                    >
                      <option value="codex">Codex CLI</option>
                      <option value="antigravity">Antigravity CLI (agy)</option>
                    </select>
                  </label>
                  <label className="form-label">
                    模型
                    <select className="select" value={model} onChange={(e) => setModel(e.target.value)}>
                      <option value="">
                        默认{resolvedDefaultModel ? ` (${resolvedDefaultModel})` : ""}
                      </option>
                      {availableModels.map((m) => (
                        <option key={m.id} value={m.id}>
                          {m.label} ({m.id})
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="form-label">
                    推理强度
                    <select
                      className="select"
                      value={reasoningEffort}
                      onChange={(e) => setReasoningEffort(e.target.value as "low" | "medium" | "high")}
                    >
                      <option value="low">Low</option>
                      <option value="medium">Medium</option>
                      <option value="high">High</option>
                    </select>
                  </label>
                  <label className="form-label">
                    画幅比例
                    <select
                      className="select"
                      value={aspectRatio}
                      onChange={(e) => setAspectRatio(e.target.value as "16:9" | "9:16" | "3:4")}
                    >
                      {aspectRatios.map((a) => (
                        <option key={a.ratio} value={a.ratio}>
                          {a.label}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="form-label settings-full">
                    旁白音色
                    <select className="select" value={voice} onChange={(e) => setVoice(e.target.value)}>
                      {voices.map((v) => (
                        <option key={v.id} value={v.id}>
                          {v.label}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="form-label settings-full">
                    语音风格指令（可选）
                    <input
                      className="input"
                      placeholder="例如：清晰自然、节奏明快且有重点强调的科技解说语气"
                      value={voiceInstruct}
                      onChange={(e) => setVoiceInstruct(e.target.value)}
                    />
                  </label>
                </div>
              )}
            </div>

            <div className="modal-settings-foot">
              <span style={{ fontSize: 12, color: "var(--muted)" }}>
                参数实时生效，将应用于当前新建或下次生成任务
              </span>
              <button
                type="button"
                className="btn btn-primary"
                onClick={() => setShowSettingsModal(false)}
              >
                <Check size={14} />
                完成设置
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Publish to Showcase Modal */}
      {showPublishModal && detail && (
        <div className="modal-backdrop" onClick={() => setShowPublishModal(false)}>
          <div className="modal-card" style={{ maxWidth: 480 }} onClick={(e) => e.stopPropagation()}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
              <strong style={{ fontSize: 15.5 }}>展厅公开展示设置</strong>
              <button className="btn btn-ghost" onClick={() => setShowPublishModal(false)}>
                <X size={16} />
              </button>
            </div>
            <label className="form-label">
              展厅作品标题
              <input className="input" value={pubTitle} onChange={(e) => setPubTitle(e.target.value)} />
            </label>
            <label className="form-label">
              场景分类标签
              <select className="select" value={pubTag} onChange={(e) => setPubTag(e.target.value)}>
                {PUBLIC_TAGS.map((t) => (
                  <option key={t} value={t}>
                    {t}
                  </option>
                ))}
              </select>
            </label>
            <label className="form-label">
              对外作品简介（展示在官网展厅卡片与播放页）
              <textarea
                className="textarea"
                rows={3}
                placeholder="用 1~2 句精炼语言介绍该作品的亮点与主题..."
                value={pubSummary}
                onChange={(e) => setPubSummary(e.target.value)}
              />
            </label>
            <div style={{ display: "flex", justifyContent: "space-between", gap: 8, marginTop: 4 }}>
              {detail.project.published ? (
                <button
                  className="btn btn-danger"
                  disabled={pubSaving}
                  onClick={() => void handleSavePublish(false)}
                >
                  取消公开
                </button>
              ) : (
                <span />
              )}
              <div style={{ display: "flex", gap: 8 }}>
                <button className="btn" onClick={() => setShowPublishModal(false)}>
                  关闭
                </button>
                <button
                  className="btn btn-primary"
                  disabled={pubSaving}
                  onClick={() => void handleSavePublish(true)}
                >
                  <Globe size={14} />
                  {pubSaving ? "保存中..." : detail.project.published ? "保存展厅信息" : "确认发布到展厅"}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Visual Asset Picker Modal (Avatars / 4K Studios / Multi-Asset 3D References) */}
      {pickerTarget === "dh_avatar" && (
        <AssetPickerModal
          title="可视化挑选虚拟主播"
          subtitle="所有 VRoid 预置与自定义上传角色均支持跨影棚永久复用"
          assets={assets}
          allowedCategories={["avatar"]}
          mode="single"
          selectedIds={[avatarId]}
          onConfirm={(ids) => {
            const chosen = ids[0];
            if (!chosen) return;
            setAvatarType("vrm_virtual");
            setAvatarId(chosen);
            const found = assets.find((a) => a.id === chosen);
            if (found?.default_voice) setVoice(found.default_voice);
            if (found?.gender === "male" || found?.gender === "female" || found?.gender === "neutral") {
              setAvatarGender(found.gender);
            }
          }}
          onOpenAssetLibrary={(launch) => {
            setShowSettingsModal(false);
            onOpenAssetLibrary(launch);
          }}
          onClose={() => setPickerTarget(null)}
        />
      )}

      {pickerTarget === "dh_studio" && (
        <AssetPickerModal
          title="挑选 4K 实景虚化演播影棚"
          subtitle="可直接选用预置/AI 制作/上传的 4K 影棚，或选择运行时临时 AI 定制"
          assets={assets}
          allowedCategories={["studio_backdrop"]}
          mode="single"
          selectedIds={[dhSceneTemplate]}
          allowCustomOption={{
            id: "custom",
            name: "AI 临时定制 4K 摄影棚",
            summary: "不入库，按提示词在本次制片时即时生成",
          }}
          onConfirm={(ids) => {
            if (ids[0]) setDhSceneTemplate(ids[0]);
          }}
          onOpenAssetLibrary={(launch) => {
            setShowSettingsModal(false);
            onOpenAssetLibrary(launch);
          }}
          onClose={() => setPickerTarget(null)}
        />
      )}

      {pickerTarget === "dh_motion" && (
        <AssetPickerModal
          title="可视化挑选 3D 舞蹈动作资产"
          subtitle="所有动捕舞步（Mixamo FBX/BVH、MMD VMD、视频提取）均可驱动任意 3D 虚拟偶像"
          assets={assets}
          allowedCategories={["motion"]}
          mode="single"
          selectedIds={[danceMotionId]}
          onConfirm={(ids) => {
            if (ids[0]) setDanceMotionId(ids[0]);
          }}
          onOpenAssetLibrary={(launch) => {
            setShowSettingsModal(false);
            onOpenAssetLibrary(launch);
          }}
          onClose={() => setPickerTarget(null)}
        />
      )}

      {pickerTarget === "orch_refs" && (
        <AssetPickerModal
          title="从资产库挑选 3D 复用资产"
          subtitle="勾选角色、虚拟主播、场景、道具、4K 影棚或 HDRI；Blender 导演将直接调用 blender_load_library_asset 载入复用"
          assets={assets}
          allowedCategories={["character_3d", "avatar", "scene_3d", "prop", "studio_backdrop", "hdri"]}
          mode="multi"
          selectedIds={referenceAssetIds}
          onConfirm={(ids) => setReferenceAssetIds(ids)}
          onOpenAssetLibrary={(launch) => {
            setShowSettingsModal(false);
            onOpenAssetLibrary(launch);
          }}
          onClose={() => setPickerTarget(null)}
        />
      )}

      {/* Extract 3D Asset from Blender Project Modal (Supports Scopes + Individual Object Checkboxes) */}
      {showExtractModal && detail && (
        <div className="modal-backdrop" onClick={() => setShowExtractModal(false)}>
          <form
            className="modal-card modal-settings modal-wide"
            onClick={(e) => e.stopPropagation()}
            onSubmit={handleExtractSubmit}
          >
            <div className="modal-settings-head">
              <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                <PackagePlus size={16} color="var(--accent)" />
                <strong style={{ fontSize: 15 }}>从 3D 工程提取资产入库</strong>
                <span className="badge">{detail.project.id}</span>
              </div>
              <button type="button" className="btn btn-ghost" onClick={() => setShowExtractModal(false)}>
                <X size={16} />
              </button>
            </div>

            <div className="modal-settings-body">
              {inspectError && (
                <div className="error-banner" style={{ marginBottom: 12 }}>
                  {inspectError}
                </div>
              )}
              {extractSuccessMsg && (
                <div className="asset-notice-banner" style={{ marginBottom: 12 }}>
                  <span>{extractSuccessMsg}</span>
                  <button
                    type="button"
                    className="btn btn-primary"
                    style={{ padding: "4px 10px", fontSize: 12 }}
                    onClick={() => {
                      setShowExtractModal(false);
                      onOpenAssetLibrary();
                    }}
                  >
                    前往资产库查看
                  </button>
                </div>
              )}

              <div className="settings-grid">
                <label className="form-label">
                  入库资产名称
                  <input
                    className="input"
                    required
                    value={extractName}
                    onChange={(e) => setExtractName(e.target.value)}
                  />
                </label>
                <label className="form-label">
                  资产分类
                  <select
                    className="select"
                    value={extractCategory}
                    onChange={(e) =>
                      setExtractCategory(e.target.value as "character_3d" | "scene_3d" | "prop")
                    }
                  >
                    <option value="character_3d">3D 角色 (character_3d)</option>
                    <option value="prop">道具模型 (prop)</option>
                    <option value="scene_3d">3D 场景 (scene_3d)</option>
                  </select>
                </label>
                <label className="form-label settings-full">
                  资产简介（可选）
                  <input
                    className="input"
                    value={extractSummary}
                    onChange={(e) => setExtractSummary(e.target.value)}
                  />
                </label>

                <div className="form-label settings-full">
                  提取范围（支持一键快捷范围，或按单个对象名精确勾选）
                  <div className="asset-filter-pills" style={{ marginTop: 4 }}>
                    <button
                      type="button"
                      className={`filter-pill ${extractScope === "characters" ? "active" : ""}`}
                      onClick={() => {
                        setExtractScope("characters");
                        setExtractCategory("character_3d");
                      }}
                    >
                      角色与骨骼 (characters)
                    </button>
                    <button
                      type="button"
                      className={`filter-pill ${extractScope === "environment" ? "active" : ""}`}
                      onClick={() => {
                        setExtractScope("environment");
                        setExtractCategory("scene_3d");
                      }}
                    >
                      场景环境 (environment)
                    </button>
                    <button
                      type="button"
                      className={`filter-pill ${extractScope === "all" ? "active" : ""}`}
                      onClick={() => {
                        setExtractScope("all");
                        setExtractCategory("scene_3d");
                      }}
                    >
                      完整场景 (all)
                    </button>
                    <button
                      type="button"
                      className={`filter-pill ${extractScope === "objects" ? "active" : ""}`}
                      onClick={() => setExtractScope("objects")}
                    >
                      按对象名勾选 ({extractSelectedObjects.length})
                    </button>
                  </div>
                </div>

                <div className="form-label settings-full">
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
                    <span>
                      工程对象树（<code>scene.blend</code>
                      {inspectResult
                        ? ` · 共 ${inspectResult.objects.length} 个对象 · ${inspectResult.armatures.length} 个骨骼`
                        : ""}
                      ）
                    </span>
                    {inspectResult && inspectResult.objects.length > 0 && (
                      <div style={{ display: "flex", gap: 6 }}>
                        <button
                          type="button"
                          className="btn btn-ghost"
                          style={{ padding: "2px 6px", fontSize: 11.5 }}
                          onClick={() => {
                            setExtractScope("objects");
                            const q = extractObjFilter.trim().toLowerCase();
                            const visible = inspectResult.objects
                              .filter((o) => !q || o.name.toLowerCase().includes(q))
                              .map((o) => o.name);
                            setExtractSelectedObjects(visible);
                          }}
                        >
                          全选可见
                        </button>
                        <button
                          type="button"
                          className="btn btn-ghost"
                          style={{ padding: "2px 6px", fontSize: 11.5 }}
                          onClick={() => setExtractSelectedObjects([])}
                        >
                          清空
                        </button>
                      </div>
                    )}
                  </div>

                  {inspectLoading ? (
                    <div className="object-checklist-empty">
                      <Loader2 size={18} className="spin" color="var(--accent)" />
                      <span>正在读取 Mac mini 工程 scene.blend 中的对象与骨骼列表...</span>
                    </div>
                  ) : inspectResult && inspectResult.objects.length > 0 ? (
                    <>
                      <div className="asset-search-wrap" style={{ marginTop: 4 }}>
                        <Search size={13} color="var(--muted)" />
                        <input
                          className="asset-search-input"
                          placeholder="按对象名或集合名过滤（点击任意对象即进入精确勾选模式，自动连带父子骨骼链）..."
                          value={extractObjFilter}
                          onChange={(e) => setExtractObjFilter(e.target.value)}
                        />
                      </div>
                      <div className="object-checklist">
                        {inspectResult.objects
                          .filter((o) => {
                            const q = extractObjFilter.trim().toLowerCase();
                            if (!q) return true;
                            return (
                              o.name.toLowerCase().includes(q) ||
                              (o.collections || []).some((c) => c.toLowerCase().includes(q))
                            );
                          })
                          .map((obj) => {
                            const checked = extractSelectedObjects.includes(obj.name);
                            return (
                              <label
                                key={obj.name}
                                className={`object-check-row ${checked ? "checked" : ""}`}
                              >
                                <input
                                  type="checkbox"
                                  checked={checked}
                                  onChange={() => toggleExtractObject(obj.name)}
                                />
                                <span className={`badge ${obj.type === "ARMATURE" ? "badge-accent" : ""}`} style={{ fontSize: 10, padding: "1px 5px" }}>
                                  {obj.type}
                                </span>
                                <span className="object-check-name">{obj.name}</span>
                                {obj.collections && obj.collections.length > 0 && (
                                  <span className="object-check-meta">{obj.collections[0]}</span>
                                )}
                                {obj.dims && obj.dims.length === 3 && (
                                  <span className="object-check-meta">
                                    {obj.dims.map((d) => d.toFixed(2)).join("×")}m
                                  </span>
                                )}
                              </label>
                            );
                          })}
                      </div>
                    </>
                  ) : (
                    <div className="object-checklist-empty">
                      未读取到对象明细（仍可使用上方「角色与骨骼 / 场景环境 / 完整场景」快捷范围提取）。
                    </div>
                  )}
                </div>
              </div>
            </div>

            <div className="modal-settings-foot">
              <span style={{ fontSize: 12, color: "var(--muted)" }}>
                提取时会自动打包贴图、归零落地，并用 Blender 5.3 自动渲染资产封面图。
              </span>
              <div style={{ display: "flex", gap: 8 }}>
                <button type="button" className="btn" onClick={() => setShowExtractModal(false)}>
                  关闭
                </button>
                <button
                  type="submit"
                  className="btn btn-primary"
                  disabled={
                    extractSubmitting ||
                    !extractName.trim() ||
                    (extractScope === "objects" && extractSelectedObjects.length === 0)
                  }
                >
                  <PackagePlus size={14} />
                  {extractSubmitting ? "派发提取中..." : "提取并入库"}
                </button>
              </div>
            </div>
          </form>
        </div>
      )}
    </div>
  );
});
