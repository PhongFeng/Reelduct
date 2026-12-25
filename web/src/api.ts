export interface ParadigmSpec {
  index: number;
  code: string;
  name: string;
  name_en: string;
  layer: string;
  llm_role: string;
  pixel_source: string;
  strengths: string;
  limitations: string;
  best_for: string;
  status: "active" | "planned";
  stack: string[];
  summary: string;
}

export interface VoicePreset {
  id: string;
  label: string;
  language: string;
  gender: string;
  description: string;
}

export interface AspectRatioSpec {
  ratio: "16:9" | "9:16" | "3:4";
  width: number;
  height: number;
  label: string;
}

export interface NativeVideoModelSpec {
  id: "happywan" | "happywan_prime" | "wan" | "wan_prime";
  label: string;
  family: "happywan" | "wan";
  qoder_model_id: string;
  dashscope_model_id: string;
  max_duration_sec: number;
  description: string;
}

export interface DirectApiPreset {
  id: string;
  label: string;
  base_url: string;
  description: string;
}

export interface VideoApiConfig {
  configured: boolean;
  masked_key: string;
  preset: string;
  base_url: string;
  default_model_override: string;
}

export interface DownloaderPluginInfo {
  id: string;
  label: string;
  available: boolean;
  version: string;
  supported_hint: string;
  hint: string;
}

export interface DownloaderConfig {
  cookie_configured: boolean;
  masked_cookie: string;
  user_agent: string;
}

export interface SourceVideoUploadResult {
  upload_id: string;
  filename: string;
  stored_name: string;
  size_bytes: number;
}

export interface CliModelOption {
  id: string;
  label: string;
}

export interface CliBackendInfo {
  id: string;
  label: string;
  available: boolean;
  authenticated: boolean;
  version: string;
  default_model: string;
  models: CliModelOption[];
  hint: string;
}

export interface DigitalHumanAvatarInfo {
  id: string;
  name: string;
  gender: "female" | "male" | "neutral";
  avatar_type?: "vrm_virtual" | "custom_upload" | "gnm_legacy";
  rig_profile?: string;
  style_summary: string;
  default_voice: string;
  outfit: string;
  gnm_backed: boolean;
  has_preview: boolean;
  created_at: string;
}

export type AssetCategory =
  | "avatar"
  | "character_3d"
  | "studio_backdrop"
  | "scene_3d"
  | "prop"
  | "hdri"
  | "motion";

export type AssetSource = "builtin" | "upload" | "extracted" | "ai_generated";
export type AssetStatus = "ready" | "processing" | "failed";
export type AssetImageSource = "auto" | "token_plan" | "codex_native";

export interface AssetItem {
  id: string;
  name: string;
  category: AssetCategory;
  source: AssetSource;
  status: AssetStatus;
  summary: string;
  tags: string[];
  compatible_paradigms: string[];
  rig_profile: string;
  gender: string;
  default_voice: string;
  file_format: string;
  file_size_bytes: number;
  has_thumb: boolean;
  thumb_url: string | null;
  source_project_id: string;
  node_id: string;
  meta: Record<string, unknown>;
  error: string;
  created_at: string;
  updated_at: string;
}

export interface ProjectSceneObject {
  name: string;
  type: string;
  collections: string[];
  parent: string | null;
  dims: number[];
  vertices?: number;
}

export interface ProjectObjectsInspectResult {
  ok: boolean;
  project_id: string;
  collections: string[];
  armatures: string[];
  objects: ProjectSceneObject[];
  error?: string;
}

export interface NodeCapabilities {
  hostname: string;
  platform: string;
  chip: string;
  memory_gb: number;
  paradigms: string[];
  codex_available: boolean;
  codex_version: string;
  codex_default_model?: string;
  codex_image_gen_available?: boolean;
  agy_available?: boolean;
  agy_authenticated?: boolean;
  agy_version?: string;
  qoder_available?: boolean;
  qoder_authenticated?: boolean;
  qoder_version?: string;
  qoder_videogen_available?: boolean;
  qoder_videogen_supports_model_arg?: boolean;
  direct_video_api_configured?: boolean;
  cli_backends?: CliBackendInfo[];
  orchestrator_clis?: CliBackendInfo[];
  blender_available?: boolean;
  blender_version?: string;
  blender_metal_ready?: boolean;
  mcp_server_ready?: boolean;
  asset3d_provider_configured?: boolean;
  yt_dlp_available?: boolean;
  yt_dlp_version?: string;
  whisper_available?: boolean;
  video_edit_mcp_ready?: boolean;
  downloader_plugins?: DownloaderPluginInfo[];
  gnm_ready?: boolean;
  gnm_models?: string[];
  vrm_addon_ready?: boolean;
  virtual_studio_backdrops?: string[];
  digital_human_mcp_ready?: boolean;
  avatars?: DigitalHumanAvatarInfo[];
  tts_available: boolean;
  tts_model: string;
  remotion_ready: boolean;
  ffmpeg_available: boolean;
  voices: string[];
}

export interface ComputeNode {
  node_id: string;
  name: string;
  online: boolean;
  busy_run_id: string | null;
  last_seen: string;
  capabilities: NodeCapabilities;
}

export interface Artifact {
  id: string;
  project_id: string;
  run_id: string;
  version: number;
  duration_sec: number;
  width: number;
  height: number;
  file_size_bytes: number;
  web_file_size_bytes?: number | null;
  has_web_stream?: boolean;
  created_at: string;
  video_url: string;
  play_url?: string;
  poster_url: string | null;
  qc_url: string | null;
  storyboard_url: string | null;
  source_url: string | null;
}

export interface StoryboardPerformanceAction {
  type: string;
  anchor?: string;
  anchor_text?: string;
  target?: string;
  time_offset?: number;
  hand?: string;
  intensity?: number;
  duration?: number;
}

export interface StoryboardDHCharacter {
  id?: string;
  name?: string;
  gender?: "female" | "male" | "neutral";
  outfit?: string;
  hair?: string;
  style_summary?: string;
}

export interface StoryboardDHScene {
  template?: string;
  custom_prompt?: string;
  lighting?: string;
  screen_title?: string;
  screen_subtitle?: string;
  screen_bullets?: string[];
  screen_accent?: string;
}

export interface StoryboardScene {
  id: string;
  title: string;
  narration: string;
  text?: string;
  visual_plan?: string;
  video_prompt?: string;
  camera_motion?: string;
  character_action?: string;
  audio_cue?: string;
  duration_sec?: number;
  start_sec?: number;
  end_sec?: number;
  speed?: number;
  subtitle_translation?: string;
  mode?: "text_to_video" | "first_frame_to_video" | "reference_to_video";
  voice?: string;
  language?: string;
  instruct?: string;
  pauseAfterSec?: number;
  expression?: Record<string, number>;
  gaze?: string;
  actions?: StoryboardPerformanceAction[];
  camera?: string;
  [key: string]: unknown;
}

export interface StoryboardWorldBible {
  visual_style?: string;
  lighting_mood?: string;
  hdri_keywords?: string;
  environment_plan?: string;
}

export interface StoryboardConceptAsset {
  id: string;
  role?: string;
  title?: string;
  prompt: string;
}

export interface StoryboardCharacterSpec {
  name: string;
  parts_breakdown?: string;
  rig_type?: string;
  materials?: string;
}

export interface StoryboardSourceInfo {
  filename?: string;
  plugin_id?: string;
  file_size_mb?: number;
  width?: number;
  height?: number;
  aspect_ratio?: string;
  fps?: number;
  duration_sec?: number;
  video_codec?: string;
  has_audio?: boolean;
  loudness_lufs?: number | null;
  diagnostics?: string[];
}

export interface StoryboardEnhancementPlan {
  target_aspect_ratio?: string;
  reframe_mode?: string;
  color_grade_preset?: string;
  denoise?: boolean;
  stabilize?: boolean;
  sharpen?: number;
  remove_silence?: boolean;
  audio_mode?: string;
  subtitle_style?: string;
  notes?: string;
}

export interface StoryboardDoc {
  title?: string;
  subtitle?: string;
  theme_summary?: string;
  paradigm?: string;
  blender_style?: string;
  visual_style?: string;
  audio_strategy?: string;
  use_anchor_image?: boolean;
  anchor_image_prompt?: string;
  world_bible?: StoryboardWorldBible;
  concept_assets?: StoryboardConceptAsset[];
  characters?: StoryboardCharacterSpec[];
  source_info?: StoryboardSourceInfo;
  enhancement_plan?: StoryboardEnhancementPlan;
  character?: StoryboardDHCharacter;
  scene?: StoryboardDHScene;
  performance?: StoryboardScene[];
  theme?: Record<string, string>;
  scenes: StoryboardScene[];
  [key: string]: unknown;
}

export interface ProjectSummary {
  id: string;
  title: string;
  paradigm: string;
  aspect_ratio: "16:9" | "9:16" | "3:4";
  voice: string;
  language: string;
  voice_instruct: string;
  cli_backend?: string;
  model?: string;
  reasoning_effort?: "low" | "medium" | "high";
  video_provider?: "qoder_agent" | "direct_api";
  video_model?: "happywan" | "happywan_prime" | "wan" | "wan_prime";
  video_resolution?: "720P" | "1080P";
  native_audio_mode?: "native_audio" | "tts_voiceover" | "silent";
  blender_style?: "stylized_3d" | "mecha_scifi" | "product_arch" | "lowpoly_explainer";
  concept_image_source?: "auto" | "codex_native" | "token_plan" | "skip";
  image_model?: "qwen-image-3.0-pro" | "wan2.7-image-pro";
  blender_render_engine?: "CYCLES" | "EEVEE";
  blender_quality?: "preview" | "standard" | "cinema";
  enable_subtitles?: boolean;
  fps?: number;
  source_url?: string;
  source_upload_id?: string;
  source_filename?: string;
  downloader_plugin?: string;
  edit_goal_preset?: "auto_enhance" | "social_reframe" | "highlight_cut" | "dub_and_subtitle" | "clean_watermark";
  color_grade_preset?: "natural_clean" | "warm_cinema" | "cool_tech" | "vivid_commercial" | "none";
  enable_denoise?: boolean;
  enable_stabilize?: boolean;
  auto_remove_silence?: boolean;
  edit_audio_mode?: "enhance_original" | "keep_original" | "dub_replace" | "voiceover_duck";
  subtitle_style?: "clean_zh" | "viral_bold" | "bilingual" | "none";
  avatar_type?: "vrm_virtual" | "custom_upload" | "gnm_legacy";
  avatar_id?: string;
  avatar_upload_id?: string;
  avatar_upload_filename?: string;
  avatar_create_prompt?: string;
  avatar_gender?: "female" | "male" | "neutral";
  avatar_outfit?: string;
  dh_scene_template?: string;
  dh_backdrop_mode?: "ai_virtual_studio" | "full_3d";
  dh_scene_prompt?: string;
  dh_framing?: "half_body" | "close_up" | "dynamic_multicam";
  dh_render_engine?: "CYCLES" | "EEVEE";
  dh_quality?: "preview" | "standard" | "cinema";
  dh_speech_speed?: number;
  dh_mode?: "speech" | "dance";
  dance_motion_id?: string;
  dance_stage_template?: "cyber_neon_stage" | "golden_cabaret_stage" | "kpop_white_cyc" | "custom_3d";
  dance_camera_mode?: "beat_auto" | "orbit_full" | "front_idol" | "vmd_camera";
  dance_enable_physics?: boolean;
  dance_bgm_upload_id?: string;
  dance_bgm_filename?: string;
  dance_bgm_url?: string;
  dance_max_duration_sec?: number;
  reference_asset_ids?: string[];
  codex_thread_id: string | null;
  agy_conversation_id?: string | null;
  qoder_session_id?: string | null;
  draft_storyboard?: StoryboardDoc | null;
  script_approved?: boolean;
  public_summary?: string;
  public_tag?: string;
  published: boolean;
  status: string;
  latest_run_id: string | null;
  latest_artifact_id: string | null;
  latest_artifact?: Artifact | null;
  created_at: string;
  updated_at: string;
}

export interface ChatMessage {
  id: string;
  project_id: string;
  role: "user" | "assistant" | "system";
  content: string;
  run_id: string | null;
  created_at: string;
}

export interface RunRecord {
  id: string;
  project_id: string;
  paradigm: string;
  mode?: "script" | "render";
  prompt: string;
  is_followup: boolean;
  options: Record<string, unknown>;
  cli_backend?: string;
  model_used?: string;
  node_id: string | null;
  status: "queued" | "running" | "succeeded" | "failed" | "cancelled";
  stage: string;
  progress: number;
  codex_thread_id: string | null;
  assistant_summary: string;
  error: string;
  qc: Record<string, unknown>;
  artifact_id: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}

export interface RunEvent {
  run_id: string;
  seq: number;
  stage: string;
  kind: string;
  title: string;
  detail: string;
  progress: number | null;
  meta: Record<string, unknown>;
  created_at: string;
}

export interface EvolutionRule {
  id: string;
  category: "visual" | "pacing" | "engineering" | "audio";
  title: string;
  instruction: string;
  source: "operator" | "auto_fix" | "system";
  enabled: boolean;
  created_at: string;
}

export interface ShowcaseItem {
  id: string;
  title: string;
  paradigm: string;
  aspect_ratio: string;
  voice: string;
  tag?: string;
  cli_backend?: string;
  model_used?: string;
  video_model?: string;
  summary: string;
  scenes?: Array<{ title: string; narration: string }>;
  version: number;
  duration_sec: number;
  width: number;
  height: number;
  file_size_bytes?: number;
  web_file_size_bytes?: number | null;
  has_web_stream?: boolean;
  video_url: string;
  play_url?: string;
  poster_url: string | null;
  updated_at: string;
}

export interface AuthState {
  authenticated: boolean;
  auth_required: boolean;
  login_configured: boolean;
  user: string | null;
}

export interface ProjectDetail {
  project: ProjectSummary;
  messages: ChatMessage[];
  runs: RunRecord[];
  artifacts: Artifact[];
  latest_events: RunEvent[];
  total_events_count?: number;
  latest_storyboard: StoryboardDoc | null;
  latest_sources: Record<string, string> | null;
  latest_qc: Record<string, unknown> | null;
}

export interface StudioBootstrap {
  paradigms: ParadigmSpec[];
  voices: VoicePreset[];
  aspect_ratios: AspectRatioSpec[];
  native_video_models: NativeVideoModelSpec[];
  direct_api_presets: DirectApiPreset[];
  video_api_config: VideoApiConfig;
  downloader_config?: DownloaderConfig;
  nodes: ComputeNode[];
  projects: ProjectSummary[];
  evolution_rules: EvolutionRule[];
  assets?: AssetItem[];
}

export interface RunOptionsPayload {
  aspect_ratio: "16:9" | "9:16" | "3:4";
  fps?: number;
  voice: string;
  language: string;
  voice_instruct: string;
  cli_backend: string;
  model: string;
  reasoning_effort: "low" | "medium" | "high";
  video_provider?: "qoder_agent" | "direct_api";
  video_model?: "happywan" | "happywan_prime" | "wan" | "wan_prime";
  video_resolution?: "720P" | "1080P";
  native_audio_mode?: "native_audio" | "tts_voiceover" | "silent";
  direct_api_model_override?: string;
  blender_style?: "stylized_3d" | "mecha_scifi" | "product_arch" | "lowpoly_explainer";
  concept_image_source?: "auto" | "codex_native" | "token_plan" | "skip";
  image_model?: "qwen-image-3.0-pro" | "wan2.7-image-pro";
  blender_render_engine?: "CYCLES" | "EEVEE";
  blender_quality?: "preview" | "standard" | "cinema";
  enable_subtitles?: boolean;
  source_url?: string;
  source_upload_id?: string;
  source_filename?: string;
  downloader_plugin?: string;
  edit_goal_preset?: "auto_enhance" | "social_reframe" | "highlight_cut" | "dub_and_subtitle" | "clean_watermark";
  color_grade_preset?: "natural_clean" | "warm_cinema" | "cool_tech" | "vivid_commercial" | "none";
  enable_denoise?: boolean;
  enable_stabilize?: boolean;
  auto_remove_silence?: boolean;
  edit_audio_mode?: "enhance_original" | "keep_original" | "dub_replace" | "voiceover_duck";
  subtitle_style?: "clean_zh" | "viral_bold" | "bilingual" | "none";
  avatar_type?: "vrm_virtual" | "custom_upload" | "gnm_legacy";
  avatar_id?: string;
  avatar_upload_id?: string;
  avatar_upload_filename?: string;
  avatar_create_prompt?: string;
  avatar_gender?: "female" | "male" | "neutral";
  avatar_outfit?: string;
  dh_scene_template?: string;
  dh_backdrop_mode?: "ai_virtual_studio" | "full_3d";
  dh_scene_prompt?: string;
  dh_framing?: "half_body" | "close_up" | "dynamic_multicam";
  dh_render_engine?: "CYCLES" | "EEVEE";
  dh_quality?: "preview" | "standard" | "cinema";
  dh_speech_speed?: number;
  dh_mode?: "speech" | "dance";
  dance_motion_id?: string;
  dance_stage_template?: "cyber_neon_stage" | "golden_cabaret_stage" | "kpop_white_cyc" | "custom_3d";
  dance_camera_mode?: "beat_auto" | "orbit_full" | "front_idol" | "vmd_camera";
  dance_enable_physics?: boolean;
  dance_bgm_upload_id?: string;
  dance_bgm_filename?: string;
  dance_bgm_url?: string;
  dance_max_duration_sec?: number;
  reference_asset_ids?: string[];
}

async function apiFetch<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    credentials: "same-origin",
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers || {}),
    },
    ...init,
  });
  if (!res.ok) {
    let msg = `HTTP ${res.status}`;
    try {
      const body = await res.json();
      if (body?.detail) msg = String(body.detail);
    } catch {
      // ignore non-json error body
    }
    throw new Error(msg);
  }
  return (await res.json()) as T;
}

export const api = {
  authMe: () => apiFetch<AuthState>("/api/auth/me"),
  login: (username: string, password: string) =>
    apiFetch<{ authenticated: boolean; user: string }>("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({ username, password }),
    }),
  logout: () => apiFetch<{ authenticated: boolean }>("/api/auth/logout", { method: "POST" }),
  publicShowcase: () =>
    apiFetch<{ items: ShowcaseItem[]; paradigms: ParadigmSpec[]; online_compute_count: number }>("/api/public/showcase"),
  studioBootstrap: () => apiFetch<StudioBootstrap>("/api/studio/bootstrap"),
  getVideoApiSettings: () => apiFetch<{ video_api_config: VideoApiConfig }>("/api/studio/settings/video-api"),
  updateVideoApiSettings: (payload: {
    preset: string;
    base_url: string;
    api_key?: string;
    clear_api_key?: boolean;
    default_model_override?: string;
  }) =>
    apiFetch<{ video_api_config: VideoApiConfig }>("/api/studio/settings/video-api", {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
  getDownloaderSettings: () =>
    apiFetch<{ downloader_config: DownloaderConfig }>("/api/studio/settings/downloader"),
  updateDownloaderSettings: (payload: { cookie?: string; clear_cookie?: boolean; user_agent?: string }) =>
    apiFetch<{ downloader_config: DownloaderConfig }>("/api/studio/settings/downloader", {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
  uploadSourceVideo: async (file: File): Promise<SourceVideoUploadResult> => {
    const form = new FormData();
    form.append("file", file);
    const res = await fetch("/api/studio/uploads/video", {
      method: "POST",
      credentials: "same-origin",
      body: form,
    });
    if (!res.ok) {
      let msg = `HTTP ${res.status}`;
      try {
        const body = await res.json();
        if (body?.detail) msg = String(body.detail);
      } catch {
        // ignore
      }
      throw new Error(msg);
    }
    return (await res.json()) as SourceVideoUploadResult;
  },
  uploadAvatarAsset: async (file: File): Promise<SourceVideoUploadResult> => {
    const form = new FormData();
    form.append("file", file);
    const res = await fetch("/api/studio/uploads/avatar", {
      method: "POST",
      credentials: "same-origin",
      body: form,
    });
    if (!res.ok) {
      let msg = `HTTP ${res.status}`;
      try {
        const body = await res.json();
        if (body?.detail) msg = String(body.detail);
      } catch {
        // ignore
      }
      throw new Error(msg);
    }
    return (await res.json()) as SourceVideoUploadResult;
  },
  uploadBgmAudio: async (file: File): Promise<SourceVideoUploadResult> => {
    const form = new FormData();
    form.append("file", file);
    const res = await fetch("/api/studio/uploads/audio", {
      method: "POST",
      credentials: "same-origin",
      body: form,
    });
    if (!res.ok) {
      let msg = `HTTP ${res.status}`;
      try {
        const body = await res.json();
        if (body?.detail) msg = String(body.detail);
      } catch {
        // ignore
      }
      throw new Error(msg);
    }
    return (await res.json()) as SourceVideoUploadResult;
  },
  listNodes: () => apiFetch<{ nodes: ComputeNode[] }>("/api/studio/nodes"),
  listProjects: () => apiFetch<{ projects: ProjectSummary[] }>("/api/studio/projects"),
  getProject: (
    id: string,
    opts?: { includeSources?: boolean; eventsLimit?: number; signal?: AbortSignal }
  ) => {
    const sp = new URLSearchParams();
    if (opts?.includeSources !== undefined) {
      sp.set("include_sources", opts.includeSources ? "true" : "false");
    }
    if (opts?.eventsLimit !== undefined) {
      sp.set("events_limit", String(opts.eventsLimit));
    }
    const qs = sp.toString();
    return apiFetch<ProjectDetail>(`/api/studio/projects/${id}${qs ? `?${qs}` : ""}`, {
      signal: opts?.signal,
    });
  },
  fetchJsonUrl: <T,>(url: string, signal?: AbortSignal) => apiFetch<T>(url, { signal }),
  createProject: (payload: {
    title?: string;
    prompt: string;
    paradigm: string;
    mode?: "script" | "render";
    options: RunOptionsPayload;
  }) =>
    apiFetch<{ project: ProjectSummary; run: RunRecord; message: ChatMessage }>("/api/studio/projects", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  sendFollowup: (
    projectId: string,
    payload: {
      prompt: string;
      mode?: "script" | "render";
      options?: RunOptionsPayload;
    }
  ) =>
    apiFetch<{ project: ProjectSummary; run: RunRecord; message: ChatMessage }>(
      `/api/studio/projects/${projectId}/messages`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    ),
  saveScript: (projectId: string, storyboard: StoryboardDoc) =>
    apiFetch<{ project: ProjectSummary; latest_storyboard: StoryboardDoc }>(
      `/api/studio/projects/${projectId}/script`,
      {
        method: "PUT",
        body: JSON.stringify({ storyboard }),
      }
    ),
  approveScript: (
    projectId: string,
    payload: { storyboard?: StoryboardDoc; note?: string; options?: RunOptionsPayload }
  ) =>
    apiFetch<{ project: ProjectSummary; run: RunRecord; message: ChatMessage }>(
      `/api/studio/projects/${projectId}/approve`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    ),
  resumeRun: (
    projectId: string,
    runId: string,
    payload: {
      cli_backend?: string;
      model?: string;
      reasoning_effort?: string;
      resume_checkpoint?: boolean;
    } = {}
  ) =>
    apiFetch<{ project: ProjectSummary; run: RunRecord; message: ChatMessage; dispatched: boolean }>(
      `/api/studio/projects/${projectId}/runs/${runId}/resume`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    ),
  updateProject: (
    projectId: string,
    payload: {
      title?: string;
      published?: boolean;
      public_summary?: string;
      public_tag?: string;
      cli_backend?: string;
      model?: string;
      reasoning_effort?: string;
    }
  ) =>
    apiFetch<{ project: ProjectSummary }>(`/api/studio/projects/${projectId}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
  deleteProject: (projectId: string) =>
    apiFetch<{ deleted: boolean }>(`/api/studio/projects/${projectId}`, { method: "DELETE" }),
  cancelRun: (runId: string) =>
    apiFetch<{ run: RunRecord }>(`/api/studio/runs/${runId}/cancel`, { method: "POST" }),
  createEvolutionRule: (payload: { title: string; instruction: string; category: string }) =>
    apiFetch<{ rule: EvolutionRule }>("/api/studio/evolution", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  toggleEvolutionRule: (ruleId: string, enabled: boolean) =>
    apiFetch<{ rule: EvolutionRule }>(`/api/studio/evolution/${ruleId}`, {
      method: "PATCH",
      body: JSON.stringify({ enabled }),
    }),
  deleteEvolutionRule: (ruleId: string) =>
    apiFetch<{ deleted: boolean }>(`/api/studio/evolution/${ruleId}`, { method: "DELETE" }),
  listAssets: (params?: { category?: string; paradigm?: string; status?: string; q?: string }) => {
    const sp = new URLSearchParams();
    if (params?.category) sp.set("category", params.category);
    if (params?.paradigm) sp.set("paradigm", params.paradigm);
    if (params?.status) sp.set("status", params.status);
    if (params?.q) sp.set("q", params.q);
    const qs = sp.toString();
    return apiFetch<{ assets: AssetItem[] }>(`/api/studio/assets${qs ? `?${qs}` : ""}`);
  },
  syncAssets: () =>
    apiFetch<{ dispatched: boolean; job_id: string; node_id: string }>("/api/studio/assets/sync", {
      method: "POST",
    }),
  uploadAsset: async (payload: {
    file: File;
    name?: string;
    category: AssetCategory;
    summary?: string;
    tags?: string[];
    default_voice?: string;
    gender?: string;
  }): Promise<{ asset: AssetItem; job_id: string }> => {
    const form = new FormData();
    form.append("file", payload.file);
    form.append("name", payload.name || "");
    form.append("category", payload.category);
    form.append("summary", payload.summary || "");
    form.append("tags_json", JSON.stringify(payload.tags || []));
    form.append("default_voice", payload.default_voice || "");
    form.append("gender", payload.gender || "female");
    const res = await fetch("/api/studio/assets/upload", {
      method: "POST",
      credentials: "same-origin",
      body: form,
    });
    if (!res.ok) {
      let msg = `HTTP ${res.status}`;
      try {
        const body = await res.json();
        if (body?.detail) msg = String(body.detail);
      } catch {
        // ignore
      }
      throw new Error(msg);
    }
    return (await res.json()) as { asset: AssetItem; job_id: string };
  },
  generateAsset: (payload: {
    name: string;
    category: AssetCategory;
    prompt: string;
    summary?: string;
    tags?: string[];
    image_source?: AssetImageSource;
    image_model?: "qwen-image-3.0-pro" | "wan2.7-image-pro";
    cli_backend?: string;
    model?: string;
    aspect_ratio?: string;
  }) =>
    apiFetch<{ asset: AssetItem; job_id: string }>("/api/studio/assets/generate", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  inspectProjectObjects: (projectId: string) =>
    apiFetch<ProjectObjectsInspectResult>(`/api/studio/assets/project-objects/${projectId}`),
  extractAsset: (payload: {
    project_id: string;
    name: string;
    category: AssetCategory;
    scope: string;
    object_names?: string[];
    collection_name?: string;
    summary?: string;
    tags?: string[];
  }) =>
    apiFetch<{ asset: AssetItem; job_id: string }>("/api/studio/assets/extract", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  extractMotionFromVideo: (payload: {
    name: string;
    source_url?: string;
    source_upload_id?: string;
    source_filename?: string;
    downloader_plugin?: string;
    start_sec?: number;
    duration_sec?: number;
    target_fps?: number;
    mocap_backend?: string;
    summary?: string;
    tags?: string[];
  }) =>
    apiFetch<{ asset: AssetItem; job_id: string }>("/api/studio/assets/extract-motion", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  updateAsset: (
    assetId: string,
    payload: { name?: string; summary?: string; tags?: string[]; default_voice?: string }
  ) =>
    apiFetch<{ asset: AssetItem }>(`/api/studio/assets/${assetId}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
  deleteAsset: (assetId: string) =>
    apiFetch<{ deleted: boolean; asset_id: string }>(`/api/studio/assets/${assetId}`, {
      method: "DELETE",
    }),
};
