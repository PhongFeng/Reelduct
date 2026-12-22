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

export interface CliModelOption {
  id: string;
  label: string;
}

export interface CliBackendInfo {
  id: "codex" | "antigravity";
  label: string;
  available: boolean;
  authenticated: boolean;
  version: string;
  default_model: string;
  models: CliModelOption[];
  hint: string;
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
  agy_available?: boolean;
  agy_authenticated?: boolean;
  agy_version?: string;
  cli_backends?: CliBackendInfo[];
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
  created_at: string;
  video_url: string;
  poster_url: string | null;
  qc_url: string | null;
  storyboard_url: string | null;
  source_url: string | null;
}

export interface StoryboardScene {
  id: string;
  title: string;
  narration: string;
  visual_plan?: string;
  voice?: string;
  language?: string;
  instruct?: string;
  pauseAfterSec?: number;
  [key: string]: unknown;
}

export interface StoryboardDoc {
  title?: string;
  subtitle?: string;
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
  cli_backend?: "codex" | "antigravity";
  model?: string;
  reasoning_effort?: "low" | "medium" | "high";
  codex_thread_id: string | null;
  agy_conversation_id?: string | null;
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
  summary: string;
  scenes?: Array<{ title: string; narration: string }>;
  version: number;
  duration_sec: number;
  width: number;
  height: number;
  video_url: string;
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
  latest_storyboard: StoryboardDoc | null;
  latest_sources: Record<string, string> | null;
  latest_qc: Record<string, unknown> | null;
}

export interface StudioBootstrap {
  paradigms: ParadigmSpec[];
  voices: VoicePreset[];
  aspect_ratios: AspectRatioSpec[];
  nodes: ComputeNode[];
  projects: ProjectSummary[];
  evolution_rules: EvolutionRule[];
}

export interface RunOptionsPayload {
  aspect_ratio: "16:9" | "9:16" | "3:4";
  voice: string;
  language: string;
  voice_instruct: string;
  cli_backend: "codex" | "antigravity";
  model: string;
  reasoning_effort: "low" | "medium" | "high";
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
  listNodes: () => apiFetch<{ nodes: ComputeNode[] }>("/api/studio/nodes"),
  listProjects: () => apiFetch<{ projects: ProjectSummary[] }>("/api/studio/projects"),
  getProject: (id: string) => apiFetch<ProjectDetail>(`/api/studio/projects/${id}`),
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
  updateProject: (
    projectId: string,
    payload: { title?: string; published?: boolean; public_summary?: string; public_tag?: string }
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
};
