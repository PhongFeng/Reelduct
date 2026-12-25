"""SQLite WAL persistence layer for Reelduct control plane."""
from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from threading import RLock
from typing import Any


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


SCHEMA_SQL = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;
PRAGMA busy_timeout=5000;

CREATE TABLE IF NOT EXISTS nodes (
    node_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    online INTEGER NOT NULL DEFAULT 0,
    busy_run_id TEXT,
    capabilities_json TEXT NOT NULL DEFAULT '{}',
    last_seen TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS projects (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    paradigm TEXT NOT NULL DEFAULT 'programmatic_code',
    aspect_ratio TEXT NOT NULL DEFAULT '16:9',
    voice TEXT NOT NULL DEFAULT 'Vivian',
    language TEXT NOT NULL DEFAULT 'Chinese',
    voice_instruct TEXT NOT NULL DEFAULT '',
    codex_thread_id TEXT,
    published INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'idle',
    latest_run_id TEXT,
    latest_artifact_id TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS messages (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    run_id TEXT,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_messages_project ON messages(project_id, created_at);

CREATE TABLE IF NOT EXISTS runs (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    paradigm TEXT NOT NULL DEFAULT 'programmatic_code',
    prompt TEXT NOT NULL,
    is_followup INTEGER NOT NULL DEFAULT 0,
    options_json TEXT NOT NULL DEFAULT '{}',
    node_id TEXT,
    status TEXT NOT NULL DEFAULT 'queued',
    stage TEXT NOT NULL DEFAULT 'queued',
    progress REAL DEFAULT 0.0,
    codex_thread_id TEXT,
    assistant_summary TEXT DEFAULT '',
    error TEXT DEFAULT '',
    qc_json TEXT DEFAULT '{}',
    artifact_id TEXT,
    created_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_runs_project ON runs(project_id, created_at);
CREATE INDEX IF NOT EXISTS idx_runs_status ON runs(status, created_at);

CREATE TABLE IF NOT EXISTS run_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    seq INTEGER NOT NULL,
    stage TEXT NOT NULL,
    kind TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    detail TEXT NOT NULL DEFAULT '',
    progress REAL,
    meta_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_run_events_run_seq ON run_events(run_id, seq);

CREATE TABLE IF NOT EXISTS artifacts (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    run_id TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    version INTEGER NOT NULL DEFAULT 1,
    video_relpath TEXT NOT NULL,
    poster_relpath TEXT NOT NULL DEFAULT '',
    qc_relpath TEXT NOT NULL DEFAULT '',
    storyboard_relpath TEXT NOT NULL DEFAULT '',
    source_relpath TEXT NOT NULL DEFAULT '',
    duration_sec REAL NOT NULL DEFAULT 0.0,
    width INTEGER NOT NULL DEFAULT 0,
    height INTEGER NOT NULL DEFAULT 0,
    file_size_bytes INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_artifacts_project ON artifacts(project_id, version DESC);

CREATE TABLE IF NOT EXISTS evolution_rules (
    id TEXT PRIMARY KEY,
    category TEXT NOT NULL DEFAULT 'visual',
    title TEXT NOT NULL,
    instruction TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'system',
    enabled INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS provider_settings (
    key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL DEFAULT '{}',
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS assets (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    category TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'builtin',
    status TEXT NOT NULL DEFAULT 'ready',
    summary TEXT NOT NULL DEFAULT '',
    tags_json TEXT NOT NULL DEFAULT '[]',
    compatible_paradigms_json TEXT NOT NULL DEFAULT '[]',
    rig_profile TEXT NOT NULL DEFAULT '',
    gender TEXT NOT NULL DEFAULT '',
    default_voice TEXT NOT NULL DEFAULT '',
    file_format TEXT NOT NULL DEFAULT '',
    file_size_bytes INTEGER NOT NULL DEFAULT 0,
    source_project_id TEXT NOT NULL DEFAULT '',
    node_id TEXT NOT NULL DEFAULT '',
    thumb_relpath TEXT NOT NULL DEFAULT '',
    meta_json TEXT NOT NULL DEFAULT '{}',
    error TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_assets_category ON assets(category, updated_at DESC);
"""

DEFAULT_EVOLUTION_RULES = [
    (
        "evo_audio_sync",
        "audio",
        "音频驱动精确帧长",
        "始终先运行 scripts/tts.mjs 通过本地 Qwen3-TTS 生成每幕音频与 public/manifest.json，再让 Remotion 根据 manifest.json 的真实帧数编排每个 Series.Sequence，确保配音与画面零错位、不截断。",
        "system",
    ),
    (
        "evo_visual_clarity",
        "visual",
        "高对比制片级中文排版",
        "使用 macOS 原生中文字体栈（'PingFang SC', 'Hiragino Sans GB', 'Noto Sans CJK SC', sans-serif），保持清晰留白、大字号核心关键词、底部半透明安全区字幕条与克制的 spring 动效，避免文字重叠或溢出画面。",
        "system",
    ),
    (
        "evo_motion_density",
        "pacing",
        "高信息密度动态图形",
        "每幕至少包含 1 个随帧演进的数据可视化/架构图/代码高亮/指标卡片元素，避免静态 PPT 朗读感；幕间预留 0.35s 呼吸停顿。",
        "system",
    ),
]


class Database:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = RLock()
        self._conn = sqlite3.connect(str(db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.executescript(SCHEMA_SQL)
            self._migrate_columns()
            count = self._conn.execute("SELECT COUNT(*) FROM evolution_rules").fetchone()[0]
            if count == 0:
                now = utc_now()
                for rid, cat, title, instr, src in DEFAULT_EVOLUTION_RULES:
                    self._conn.execute(
                        "INSERT INTO evolution_rules (id, category, title, instruction, source, enabled, created_at) VALUES (?, ?, ?, ?, ?, 1, ?)",
                        (rid, cat, title, instr, src, now),
                    )
            self._conn.commit()

    def _migrate_columns(self) -> None:
        """Additive non-destructive schema upgrades for existing SQLite databases."""
        migrations = [
            ("projects", "cli_backend", "TEXT NOT NULL DEFAULT 'codex'"),
            ("projects", "model", "TEXT NOT NULL DEFAULT ''"),
            ("projects", "reasoning_effort", "TEXT NOT NULL DEFAULT 'medium'"),
            ("projects", "agy_conversation_id", "TEXT"),
            ("projects", "qoder_session_id", "TEXT"),
            ("projects", "video_provider", "TEXT NOT NULL DEFAULT 'qoder_agent'"),
            ("projects", "video_model", "TEXT NOT NULL DEFAULT 'happywan'"),
            ("projects", "video_resolution", "TEXT NOT NULL DEFAULT '720P'"),
            ("projects", "native_audio_mode", "TEXT NOT NULL DEFAULT 'native_audio'"),
            ("projects", "blender_style", "TEXT NOT NULL DEFAULT 'stylized_3d'"),
            ("projects", "concept_image_source", "TEXT NOT NULL DEFAULT 'auto'"),
            ("projects", "image_model", "TEXT NOT NULL DEFAULT 'qwen-image-3.0-pro'"),
            ("projects", "blender_render_engine", "TEXT NOT NULL DEFAULT 'CYCLES'"),
            ("projects", "blender_quality", "TEXT NOT NULL DEFAULT 'standard'"),
            ("projects", "enable_subtitles", "INTEGER NOT NULL DEFAULT 1"),
            ("projects", "reference_asset_ids_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("projects", "fps", "INTEGER NOT NULL DEFAULT 30"),
            ("projects", "source_url", "TEXT NOT NULL DEFAULT ''"),
            ("projects", "source_upload_id", "TEXT NOT NULL DEFAULT ''"),
            ("projects", "source_filename", "TEXT NOT NULL DEFAULT ''"),
            ("projects", "downloader_plugin", "TEXT NOT NULL DEFAULT 'auto'"),
            ("projects", "edit_goal_preset", "TEXT NOT NULL DEFAULT 'auto_enhance'"),
            ("projects", "color_grade_preset", "TEXT NOT NULL DEFAULT 'natural_clean'"),
            ("projects", "enable_denoise", "INTEGER NOT NULL DEFAULT 0"),
            ("projects", "enable_stabilize", "INTEGER NOT NULL DEFAULT 0"),
            ("projects", "auto_remove_silence", "INTEGER NOT NULL DEFAULT 0"),
            ("projects", "edit_audio_mode", "TEXT NOT NULL DEFAULT 'enhance_original'"),
            ("projects", "subtitle_style", "TEXT NOT NULL DEFAULT 'clean_zh'"),
            ("projects", "avatar_type", "TEXT NOT NULL DEFAULT 'vrm_virtual'"),
            ("projects", "avatar_id", "TEXT NOT NULL DEFAULT 'vroid_sakura'"),
            ("projects", "avatar_upload_id", "TEXT NOT NULL DEFAULT ''"),
            ("projects", "avatar_upload_filename", "TEXT NOT NULL DEFAULT ''"),
            ("projects", "avatar_create_prompt", "TEXT NOT NULL DEFAULT ''"),
            ("projects", "avatar_gender", "TEXT NOT NULL DEFAULT 'female'"),
            ("projects", "avatar_outfit", "TEXT NOT NULL DEFAULT 'smart_casual'"),
            ("projects", "dh_scene_template", "TEXT NOT NULL DEFAULT 'tech_studio'"),
            ("projects", "dh_backdrop_mode", "TEXT NOT NULL DEFAULT 'ai_virtual_studio'"),
            ("projects", "dh_scene_prompt", "TEXT NOT NULL DEFAULT ''"),
            ("projects", "dh_framing", "TEXT NOT NULL DEFAULT 'half_body'"),
            ("projects", "dh_render_engine", "TEXT NOT NULL DEFAULT 'EEVEE'"),
            ("projects", "dh_quality", "TEXT NOT NULL DEFAULT 'standard'"),
            ("projects", "dh_speech_speed", "REAL NOT NULL DEFAULT 1.0"),
            ("projects", "dh_mode", "TEXT NOT NULL DEFAULT 'speech'"),
            ("projects", "dance_motion_id", "TEXT NOT NULL DEFAULT ''"),
            ("projects", "dance_stage_template", "TEXT NOT NULL DEFAULT 'cyber_neon_stage'"),
            ("projects", "dance_camera_mode", "TEXT NOT NULL DEFAULT 'beat_auto'"),
            ("projects", "dance_enable_physics", "INTEGER NOT NULL DEFAULT 1"),
            ("projects", "dance_bgm_upload_id", "TEXT NOT NULL DEFAULT ''"),
            ("projects", "dance_bgm_filename", "TEXT NOT NULL DEFAULT ''"),
            ("projects", "dance_bgm_url", "TEXT NOT NULL DEFAULT ''"),
            ("projects", "dance_max_duration_sec", "REAL NOT NULL DEFAULT 15.0"),
            ("projects", "draft_storyboard_json", "TEXT NOT NULL DEFAULT ''"),
            ("projects", "script_approved", "INTEGER NOT NULL DEFAULT 0"),
            ("projects", "public_summary", "TEXT NOT NULL DEFAULT ''"),
            ("projects", "public_tag", "TEXT NOT NULL DEFAULT '产品演示'"),
            ("runs", "cli_backend", "TEXT NOT NULL DEFAULT 'codex'"),
            ("runs", "model_used", "TEXT NOT NULL DEFAULT ''"),
            ("runs", "mode", "TEXT NOT NULL DEFAULT 'render'"),
        ]
        for table, col, col_def in migrations:
            cols = {r["name"] for r in self._conn.execute(f"PRAGMA table_info({table})").fetchall()}
            if col not in cols:
                self._conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {col_def}")

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # ------------------------------------------------------------------ Nodes
    def upsert_node(
        self,
        node_id: str,
        name: str,
        online: bool,
        capabilities: dict[str, Any] | None = None,
        busy_run_id: str | None = None,
    ) -> dict[str, Any]:
        now = utc_now()
        with self._lock:
            existing = self._conn.execute("SELECT * FROM nodes WHERE node_id = ?", (node_id,)).fetchone()
            caps_json = json.dumps(capabilities, ensure_ascii=False) if capabilities is not None else (
                existing["capabilities_json"] if existing else "{}"
            )
            self._conn.execute(
                """
                INSERT INTO nodes (node_id, name, online, busy_run_id, capabilities_json, last_seen)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(node_id) DO UPDATE SET
                    name = excluded.name,
                    online = excluded.online,
                    busy_run_id = excluded.busy_run_id,
                    capabilities_json = excluded.capabilities_json,
                    last_seen = excluded.last_seen
                """,
                (node_id, name, 1 if online else 0, busy_run_id, caps_json, now),
            )
            self._conn.commit()
            return self.get_node(node_id)  # type: ignore[return-value]

    def set_node_offline(self, node_id: str) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE nodes SET online = 0, busy_run_id = NULL, last_seen = ? WHERE node_id = ?",
                (utc_now(), node_id),
            )
            self._conn.commit()

    def mark_all_nodes_offline(self) -> None:
        with self._lock:
            self._conn.execute("UPDATE nodes SET online = 0, busy_run_id = NULL")
            self._conn.commit()

    def get_node(self, node_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM nodes WHERE node_id = ?", (node_id,)).fetchone()
            return self._row_to_node(row) if row else None

    def list_nodes(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute("SELECT * FROM nodes ORDER BY online DESC, last_seen DESC").fetchall()
            return [self._row_to_node(r) for r in rows]

    @staticmethod
    def _row_to_node(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "node_id": row["node_id"],
            "name": row["name"],
            "online": bool(row["online"]),
            "busy_run_id": row["busy_run_id"],
            "capabilities": json.loads(row["capabilities_json"] or "{}"),
            "last_seen": row["last_seen"],
        }

    # --------------------------------------------------------------- Projects
    def create_project(
        self,
        title: str,
        paradigm: str = "programmatic_code",
        aspect_ratio: str = "16:9",
        voice: str = "Vivian",
        language: str = "Chinese",
        voice_instruct: str = "",
        cli_backend: str = "codex",
        model: str = "",
        reasoning_effort: str = "medium",
        video_provider: str = "qoder_agent",
        video_model: str = "happywan",
        video_resolution: str = "720P",
        native_audio_mode: str = "native_audio",
        blender_style: str = "stylized_3d",
        concept_image_source: str = "auto",
        image_model: str = "qwen-image-3.0-pro",
        blender_render_engine: str = "CYCLES",
        blender_quality: str = "standard",
        enable_subtitles: bool = True,
        reference_asset_ids: list[str] | None = None,
        fps: int = 30,
        source_url: str = "",
        source_upload_id: str = "",
        source_filename: str = "",
        downloader_plugin: str = "auto",
        edit_goal_preset: str = "auto_enhance",
        color_grade_preset: str = "natural_clean",
        enable_denoise: bool = False,
        enable_stabilize: bool = False,
        auto_remove_silence: bool = False,
        edit_audio_mode: str = "enhance_original",
        subtitle_style: str = "clean_zh",
        avatar_type: str = "vrm_virtual",
        avatar_id: str = "vroid_sakura",
        avatar_upload_id: str = "",
        avatar_upload_filename: str = "",
        avatar_create_prompt: str = "",
        avatar_gender: str = "female",
        avatar_outfit: str = "smart_casual",
        dh_scene_template: str = "tech_studio",
        dh_backdrop_mode: str = "ai_virtual_studio",
        dh_scene_prompt: str = "",
        dh_framing: str = "half_body",
        dh_render_engine: str = "EEVEE",
        dh_quality: str = "standard",
        dh_speech_speed: float = 1.0,
        dh_mode: str = "speech",
        dance_motion_id: str = "",
        dance_stage_template: str = "cyber_neon_stage",
        dance_camera_mode: str = "beat_auto",
        dance_enable_physics: bool = True,
        dance_bgm_upload_id: str = "",
        dance_bgm_filename: str = "",
        dance_bgm_url: str = "",
        dance_max_duration_sec: float = 15.0,
    ) -> dict[str, Any]:
        pid = new_id("prj")
        now = utc_now()
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO projects
                (id, title, paradigm, aspect_ratio, voice, language, voice_instruct,
                 cli_backend, model, reasoning_effort,
                 video_provider, video_model, video_resolution, native_audio_mode,
                 blender_style, concept_image_source, image_model, blender_render_engine, blender_quality, enable_subtitles, reference_asset_ids_json, fps,
                 source_url, source_upload_id, source_filename, downloader_plugin,
                 edit_goal_preset, color_grade_preset, enable_denoise, enable_stabilize, auto_remove_silence, edit_audio_mode, subtitle_style,
                 avatar_type, avatar_id, avatar_upload_id, avatar_upload_filename, avatar_create_prompt, avatar_gender, avatar_outfit,
                 dh_scene_template, dh_backdrop_mode, dh_scene_prompt, dh_framing, dh_render_engine, dh_quality, dh_speech_speed,
                 dh_mode, dance_motion_id, dance_stage_template, dance_camera_mode, dance_enable_physics,
                 dance_bgm_upload_id, dance_bgm_filename, dance_bgm_url, dance_max_duration_sec,
                 status, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'queued', ?, ?)
                """,
                (
                    pid,
                    title.strip()[:120] or "未命名视频项目",
                    paradigm,
                    aspect_ratio,
                    voice,
                    language,
                    voice_instruct,
                    cli_backend,
                    model,
                    reasoning_effort,
                    video_provider,
                    video_model,
                    video_resolution,
                    native_audio_mode,
                    blender_style,
                    concept_image_source,
                    image_model,
                    blender_render_engine,
                    blender_quality,
                    1 if enable_subtitles else 0,
                    json.dumps(list(reference_asset_ids or []), ensure_ascii=False),
                    int(fps or 30),
                    source_url,
                    source_upload_id,
                    source_filename,
                    downloader_plugin,
                    edit_goal_preset,
                    color_grade_preset,
                    1 if enable_denoise else 0,
                    1 if enable_stabilize else 0,
                    1 if auto_remove_silence else 0,
                    edit_audio_mode,
                    subtitle_style,
                    avatar_type,
                    avatar_id,
                    avatar_upload_id,
                    avatar_upload_filename,
                    avatar_create_prompt,
                    avatar_gender,
                    avatar_outfit,
                    dh_scene_template,
                    dh_backdrop_mode,
                    dh_scene_prompt,
                    dh_framing,
                    dh_render_engine,
                    dh_quality,
                    float(dh_speech_speed or 1.0),
                    dh_mode or "speech",
                    dance_motion_id or "",
                    dance_stage_template or "cyber_neon_stage",
                    dance_camera_mode or "beat_auto",
                    1 if dance_enable_physics else 0,
                    dance_bgm_upload_id or "",
                    dance_bgm_filename or "",
                    dance_bgm_url or "",
                    float(dance_max_duration_sec or 15.0),
                    now,
                    now,
                ),
            )
            self._conn.commit()
            return self.get_project(pid)  # type: ignore[return-value]

    def get_project(self, project_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
            return self._row_to_project(row) if row else None

    def list_projects(self, limit: int = 100) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM projects ORDER BY updated_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
            result = []
            for r in rows:
                item = self._row_to_project(r)
                if item["latest_artifact_id"]:
                    item["latest_artifact"] = self.get_artifact(item["latest_artifact_id"])
                else:
                    item["latest_artifact"] = None
                result.append(item)
            return result

    def list_published_projects(self, limit: int = 60) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT * FROM projects
                WHERE published = 1 AND latest_artifact_id IS NOT NULL
                ORDER BY updated_at DESC LIMIT ?
                """,
                (limit,),
            ).fetchall()
            items = []
            for r in rows:
                proj = self._row_to_project(r)
                art = self.get_artifact(proj["latest_artifact_id"])
                if not art:
                    continue
                proj["latest_artifact"] = art
                items.append(proj)
            return items

    def update_project(self, project_id: str, **fields: Any) -> dict[str, Any] | None:
        allowed = {
            "title",
            "aspect_ratio",
            "voice",
            "language",
            "voice_instruct",
            "cli_backend",
            "model",
            "reasoning_effort",
            "codex_thread_id",
            "agy_conversation_id",
            "qoder_session_id",
            "video_provider",
            "video_model",
            "video_resolution",
            "native_audio_mode",
            "blender_style",
            "concept_image_source",
            "image_model",
            "blender_render_engine",
            "blender_quality",
            "enable_subtitles",
            "reference_asset_ids_json",
            "fps",
            "source_url",
            "source_upload_id",
            "source_filename",
            "downloader_plugin",
            "edit_goal_preset",
            "color_grade_preset",
            "enable_denoise",
            "enable_stabilize",
            "auto_remove_silence",
            "edit_audio_mode",
            "subtitle_style",
            "avatar_type",
            "avatar_id",
            "avatar_upload_id",
            "avatar_upload_filename",
            "avatar_create_prompt",
            "avatar_gender",
            "avatar_outfit",
            "dh_scene_template",
            "dh_backdrop_mode",
            "dh_scene_prompt",
            "dh_framing",
            "dh_render_engine",
            "dh_quality",
            "dh_speech_speed",
            "dh_mode",
            "dance_motion_id",
            "dance_stage_template",
            "dance_camera_mode",
            "dance_enable_physics",
            "dance_bgm_upload_id",
            "dance_bgm_filename",
            "dance_bgm_url",
            "dance_max_duration_sec",
            "draft_storyboard_json",
            "script_approved",
            "public_summary",
            "public_tag",
            "published",
            "status",
            "latest_run_id",
            "latest_artifact_id",
        }
        updates: dict[str, Any] = {}
        for k, v in fields.items():
            if k == "draft_storyboard":
                updates["draft_storyboard_json"] = json.dumps(v, ensure_ascii=False) if v is not None else ""
            elif k == "reference_asset_ids":
                updates["reference_asset_ids_json"] = json.dumps(list(v or []), ensure_ascii=False)
            elif k in allowed:
                updates[k] = v
        if not updates:
            return self.get_project(project_id)
        if "published" in updates:
            updates["published"] = 1 if updates["published"] else 0
        if "script_approved" in updates:
            updates["script_approved"] = 1 if updates["script_approved"] else 0
        if "enable_subtitles" in updates:
            updates["enable_subtitles"] = 1 if updates["enable_subtitles"] else 0
        for bcol in ("enable_denoise", "enable_stabilize", "auto_remove_silence", "dance_enable_physics"):
            if bcol in updates:
                updates[bcol] = 1 if updates[bcol] else 0
        updates["updated_at"] = utc_now()
        set_clause = ", ".join(f"{k} = ?" for k in updates)
        values = list(updates.values()) + [project_id]
        with self._lock:
            self._conn.execute(f"UPDATE projects SET {set_clause} WHERE id = ?", values)
            self._conn.commit()
            return self.get_project(project_id)

    def delete_project(self, project_id: str) -> bool:
        with self._lock:
            cur = self._conn.execute("DELETE FROM projects WHERE id = ?", (project_id,))
            self._conn.commit()
            return cur.rowcount > 0

    @staticmethod
    def _row_to_project(row: sqlite3.Row) -> dict[str, Any]:
        keys = set(row.keys())
        draft_raw = row["draft_storyboard_json"] if "draft_storyboard_json" in keys else ""
        draft_obj = None
        if draft_raw:
            try:
                draft_obj = json.loads(draft_raw)
            except Exception:
                draft_obj = None
        return {
            "id": row["id"],
            "title": row["title"],
            "paradigm": row["paradigm"],
            "aspect_ratio": row["aspect_ratio"],
            "voice": row["voice"],
            "language": row["language"],
            "voice_instruct": row["voice_instruct"],
            "cli_backend": row["cli_backend"] if "cli_backend" in keys else "codex",
            "model": row["model"] if "model" in keys else "",
            "reasoning_effort": row["reasoning_effort"] if "reasoning_effort" in keys else "medium",
            "codex_thread_id": row["codex_thread_id"],
            "agy_conversation_id": row["agy_conversation_id"] if "agy_conversation_id" in keys else None,
            "qoder_session_id": row["qoder_session_id"] if "qoder_session_id" in keys else None,
            "video_provider": (row["video_provider"] if "video_provider" in keys else "") or "qoder_agent",
            "video_model": (row["video_model"] if "video_model" in keys else "") or "happywan",
            "video_resolution": (row["video_resolution"] if "video_resolution" in keys else "") or "720P",
            "native_audio_mode": (row["native_audio_mode"] if "native_audio_mode" in keys else "") or "native_audio",
            "blender_style": (row["blender_style"] if "blender_style" in keys else "") or "stylized_3d",
            "concept_image_source": (row["concept_image_source"] if "concept_image_source" in keys else "") or "auto",
            "image_model": (row["image_model"] if "image_model" in keys else "") or "qwen-image-3.0-pro",
            "blender_render_engine": (row["blender_render_engine"] if "blender_render_engine" in keys else "") or "CYCLES",
            "blender_quality": (row["blender_quality"] if "blender_quality" in keys else "") or "standard",
            "enable_subtitles": bool(row["enable_subtitles"]) if "enable_subtitles" in keys else True,
            "reference_asset_ids": json.loads(row["reference_asset_ids_json"] or "[]")
            if "reference_asset_ids_json" in keys
            else [],
            "fps": int(row["fps"]) if ("fps" in keys and row["fps"]) else (24 if row["paradigm"] in ("agent_orchestration", "digital_human") else 30),
            "source_url": (row["source_url"] if "source_url" in keys else "") or "",
            "source_upload_id": (row["source_upload_id"] if "source_upload_id" in keys else "") or "",
            "source_filename": (row["source_filename"] if "source_filename" in keys else "") or "",
            "downloader_plugin": (row["downloader_plugin"] if "downloader_plugin" in keys else "") or "auto",
            "edit_goal_preset": (row["edit_goal_preset"] if "edit_goal_preset" in keys else "") or "auto_enhance",
            "color_grade_preset": (row["color_grade_preset"] if "color_grade_preset" in keys else "") or "natural_clean",
            "enable_denoise": bool(row["enable_denoise"]) if "enable_denoise" in keys else False,
            "enable_stabilize": bool(row["enable_stabilize"]) if "enable_stabilize" in keys else False,
            "auto_remove_silence": bool(row["auto_remove_silence"]) if "auto_remove_silence" in keys else False,
            "edit_audio_mode": (row["edit_audio_mode"] if "edit_audio_mode" in keys else "") or "enhance_original",
            "subtitle_style": (row["subtitle_style"] if "subtitle_style" in keys else "") or "clean_zh",
            "avatar_type": (
                row["avatar_type"]
                if ("avatar_type" in keys and row["avatar_type"] in ("vrm_virtual", "custom_upload", "gnm_legacy"))
                else "vrm_virtual"
            ),
            "avatar_id": (
                "vroid_sakura"
                if ("avatar_id" not in keys or not row["avatar_id"] or str(row["avatar_id"]).startswith("mpfb_"))
                else row["avatar_id"]
            ),
            "avatar_upload_id": (row["avatar_upload_id"] if "avatar_upload_id" in keys else "") or "",
            "avatar_upload_filename": (row["avatar_upload_filename"] if "avatar_upload_filename" in keys else "") or "",
            "avatar_create_prompt": (row["avatar_create_prompt"] if "avatar_create_prompt" in keys else "") or "",
            "avatar_gender": (row["avatar_gender"] if "avatar_gender" in keys else "") or "female",
            "avatar_outfit": (row["avatar_outfit"] if "avatar_outfit" in keys else "") or "smart_casual",
            "dh_scene_template": (row["dh_scene_template"] if "dh_scene_template" in keys else "") or "tech_studio",
            "dh_backdrop_mode": (row["dh_backdrop_mode"] if "dh_backdrop_mode" in keys else "") or "ai_virtual_studio",
            "dh_scene_prompt": (row["dh_scene_prompt"] if "dh_scene_prompt" in keys else "") or "",
            "dh_framing": (row["dh_framing"] if "dh_framing" in keys else "") or "half_body",
            "dh_render_engine": (row["dh_render_engine"] if "dh_render_engine" in keys else "") or "EEVEE",
            "dh_quality": (row["dh_quality"] if "dh_quality" in keys else "") or "standard",
            "dh_speech_speed": float(row["dh_speech_speed"]) if ("dh_speech_speed" in keys and row["dh_speech_speed"]) else 1.0,
            "dh_mode": (row["dh_mode"] if "dh_mode" in keys else "") or "speech",
            "dance_motion_id": (row["dance_motion_id"] if "dance_motion_id" in keys else "") or "",
            "dance_stage_template": (row["dance_stage_template"] if "dance_stage_template" in keys else "") or "cyber_neon_stage",
            "dance_camera_mode": (row["dance_camera_mode"] if "dance_camera_mode" in keys else "") or "beat_auto",
            "dance_enable_physics": bool(row["dance_enable_physics"]) if "dance_enable_physics" in keys else True,
            "dance_bgm_upload_id": (row["dance_bgm_upload_id"] if "dance_bgm_upload_id" in keys else "") or "",
            "dance_bgm_filename": (row["dance_bgm_filename"] if "dance_bgm_filename" in keys else "") or "",
            "dance_bgm_url": (row["dance_bgm_url"] if "dance_bgm_url" in keys else "") or "",
            "dance_max_duration_sec": float(row["dance_max_duration_sec"])
            if ("dance_max_duration_sec" in keys and row["dance_max_duration_sec"])
            else 15.0,
            "draft_storyboard": draft_obj,
            "script_approved": bool(row["script_approved"]) if "script_approved" in keys else False,
            "public_summary": row["public_summary"] if "public_summary" in keys else "",
            "public_tag": (row["public_tag"] if "public_tag" in keys else "") or "产品演示",
            "published": bool(row["published"]),
            "status": row["status"],
            "latest_run_id": row["latest_run_id"],
            "latest_artifact_id": row["latest_artifact_id"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    # --------------------------------------------------------------- Messages
    def add_message(self, project_id: str, role: str, content: str, run_id: str | None = None) -> dict[str, Any]:
        mid = new_id("msg")
        now = utc_now()
        with self._lock:
            self._conn.execute(
                "INSERT INTO messages (id, project_id, role, content, run_id, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (mid, project_id, role, content, run_id, now),
            )
            self._conn.execute("UPDATE projects SET updated_at = ? WHERE id = ?", (now, project_id))
            self._conn.commit()
            return {
                "id": mid,
                "project_id": project_id,
                "role": role,
                "content": content,
                "run_id": run_id,
                "created_at": now,
            }

    def list_messages(self, project_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM messages WHERE project_id = ? ORDER BY created_at ASC, rowid ASC",
                (project_id,),
            ).fetchall()
            return [dict(r) for r in rows]

    # ------------------------------------------------------------------- Runs
    def create_run(
        self,
        project_id: str,
        prompt: str,
        options: dict[str, Any],
        paradigm: str = "programmatic_code",
        mode: str = "render",
        is_followup: bool = False,
        codex_thread_id: str | None = None,
    ) -> dict[str, Any]:
        rid = new_id("run")
        now = utc_now()
        cli_backend = str(options.get("cli_backend") or "codex")
        model_used = str(options.get("model") or "")
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO runs
                (id, project_id, paradigm, mode, prompt, is_followup, options_json, cli_backend, model_used,
                 status, stage, progress, codex_thread_id, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'queued', 'queued', 0.0, ?, ?)
                """,
                (
                    rid,
                    project_id,
                    paradigm,
                    mode,
                    prompt,
                    1 if is_followup else 0,
                    json.dumps(options, ensure_ascii=False),
                    cli_backend,
                    model_used,
                    codex_thread_id,
                    now,
                ),
            )
            self._conn.execute(
                "UPDATE projects SET status = 'queued', latest_run_id = ?, updated_at = ? WHERE id = ?",
                (rid, now, project_id),
            )
            self._conn.commit()
            return self.get_run(rid)  # type: ignore[return-value]

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
            return self._row_to_run(row) if row else None

    def list_runs(self, project_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM runs WHERE project_id = ? ORDER BY created_at DESC",
                (project_id,),
            ).fetchall()
            return [self._row_to_run(r) for r in rows]

    def get_next_queued_run(self, paradigms: list[str] | None = None) -> dict[str, Any] | None:
        with self._lock:
            if paradigms:
                placeholders = ",".join("?" for _ in paradigms)
                row = self._conn.execute(
                    f"SELECT * FROM runs WHERE status = 'queued' AND paradigm IN ({placeholders}) ORDER BY created_at ASC LIMIT 1",
                    paradigms,
                ).fetchone()
            else:
                row = self._conn.execute(
                    "SELECT * FROM runs WHERE status = 'queued' ORDER BY created_at ASC LIMIT 1"
                ).fetchone()
            return self._row_to_run(row) if row else None

    def list_running_runs_for_node(self, node_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM runs WHERE node_id = ? AND status = 'running'",
                (node_id,),
            ).fetchall()
            return [self._row_to_run(r) for r in rows]

    def update_run(self, run_id: str, **fields: Any) -> dict[str, Any] | None:
        allowed = {
            "node_id",
            "status",
            "stage",
            "progress",
            "cli_backend",
            "model_used",
            "codex_thread_id",
            "assistant_summary",
            "error",
            "qc_json",
            "artifact_id",
            "started_at",
            "finished_at",
        }
        updates: dict[str, Any] = {}
        for k, v in fields.items():
            if k == "qc" and isinstance(v, dict):
                updates["qc_json"] = json.dumps(v, ensure_ascii=False)
            elif k in allowed:
                updates[k] = v
        if not updates:
            return self.get_run(run_id)
        set_clause = ", ".join(f"{k} = ?" for k in updates)
        values = list(updates.values()) + [run_id]
        with self._lock:
            self._conn.execute(f"UPDATE runs SET {set_clause} WHERE id = ?", values)
            self._conn.commit()
            return self.get_run(run_id)

    @staticmethod
    def _row_to_run(row: sqlite3.Row) -> dict[str, Any]:
        keys = set(row.keys())
        opts = json.loads(row["options_json"] or "{}")
        return {
            "id": row["id"],
            "project_id": row["project_id"],
            "paradigm": row["paradigm"],
            "mode": (row["mode"] if "mode" in keys else "") or "render",
            "prompt": row["prompt"],
            "is_followup": bool(row["is_followup"]),
            "options": opts,
            "cli_backend": (row["cli_backend"] if "cli_backend" in keys else "") or opts.get("cli_backend") or "codex",
            "model_used": (row["model_used"] if "model_used" in keys else "") or opts.get("model") or "",
            "node_id": row["node_id"],
            "status": row["status"],
            "stage": row["stage"],
            "progress": row["progress"] if row["progress"] is not None else 0.0,
            "codex_thread_id": row["codex_thread_id"],
            "assistant_summary": row["assistant_summary"] or "",
            "error": row["error"] or "",
            "qc": json.loads(row["qc_json"] or "{}"),
            "artifact_id": row["artifact_id"],
            "created_at": row["created_at"],
            "started_at": row["started_at"],
            "finished_at": row["finished_at"],
        }

    # ------------------------------------------------------------- Run Events
    def append_run_event(
        self,
        run_id: str,
        stage: str,
        kind: str,
        title: str = "",
        detail: str = "",
        progress: float | None = None,
        meta: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        now = utc_now()
        with self._lock:
            row = self._conn.execute(
                "SELECT COALESCE(MAX(seq), 0) AS max_seq FROM run_events WHERE run_id = ?",
                (run_id,),
            ).fetchone()
            seq = int(row["max_seq"]) + 1
            meta_json = json.dumps(meta or {}, ensure_ascii=False)
            self._conn.execute(
                """
                INSERT INTO run_events (run_id, seq, stage, kind, title, detail, progress, meta_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (run_id, seq, stage, kind, title, detail, progress, meta_json, now),
            )
            if progress is not None:
                self._conn.execute(
                    "UPDATE runs SET stage = ?, progress = ? WHERE id = ?",
                    (stage, progress, run_id),
                )
            else:
                self._conn.execute("UPDATE runs SET stage = ? WHERE id = ?", (stage, run_id))
            self._conn.commit()
            return {
                "run_id": run_id,
                "seq": seq,
                "stage": stage,
                "kind": kind,
                "title": title,
                "detail": detail,
                "progress": progress,
                "meta": meta or {},
                "created_at": now,
            }

    def list_run_events(self, run_id: str, after_seq: int = 0, limit: int = 500) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM run_events WHERE run_id = ? AND seq > ? ORDER BY seq ASC LIMIT ?",
                (run_id, after_seq, limit),
            ).fetchall()
            return [
                {
                    "run_id": r["run_id"],
                    "seq": r["seq"],
                    "stage": r["stage"],
                    "kind": r["kind"],
                    "title": r["title"],
                    "detail": r["detail"],
                    "progress": r["progress"],
                    "meta": json.loads(r["meta_json"] or "{}"),
                    "created_at": r["created_at"],
                }
                for r in rows
            ]

    def list_recent_run_events(self, run_id: str, limit: int = 120) -> tuple[list[dict[str, Any]], int]:
        with self._lock:
            total = int(
                self._conn.execute(
                    "SELECT COUNT(*) FROM run_events WHERE run_id = ?",
                    (run_id,),
                ).fetchone()[0]
            )
            rows = self._conn.execute(
                "SELECT * FROM run_events WHERE run_id = ? ORDER BY seq DESC LIMIT ?",
                (run_id, limit),
            ).fetchall()
            events = [
                {
                    "run_id": r["run_id"],
                    "seq": r["seq"],
                    "stage": r["stage"],
                    "kind": r["kind"],
                    "title": r["title"],
                    "detail": r["detail"],
                    "progress": r["progress"],
                    "meta": json.loads(r["meta_json"] or "{}"),
                    "created_at": r["created_at"],
                }
                for r in reversed(rows)
            ]
            return events, total

    # -------------------------------------------------------------- Artifacts
    def create_artifact(
        self,
        project_id: str,
        run_id: str,
        video_relpath: str,
        poster_relpath: str = "",
        qc_relpath: str = "",
        storyboard_relpath: str = "",
        source_relpath: str = "",
        duration_sec: float = 0.0,
        width: int = 0,
        height: int = 0,
        file_size_bytes: int = 0,
    ) -> dict[str, Any]:
        aid = new_id("art")
        now = utc_now()
        with self._lock:
            row = self._conn.execute(
                "SELECT COALESCE(MAX(version), 0) AS max_ver FROM artifacts WHERE project_id = ?",
                (project_id,),
            ).fetchone()
            version = int(row["max_ver"]) + 1
            self._conn.execute(
                """
                INSERT INTO artifacts
                (id, project_id, run_id, version, video_relpath, poster_relpath, qc_relpath,
                 storyboard_relpath, source_relpath, duration_sec, width, height, file_size_bytes, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    aid,
                    project_id,
                    run_id,
                    version,
                    video_relpath,
                    poster_relpath,
                    qc_relpath,
                    storyboard_relpath,
                    source_relpath,
                    duration_sec,
                    width,
                    height,
                    file_size_bytes,
                    now,
                ),
            )
            self._conn.commit()
            return self.get_artifact(aid)  # type: ignore[return-value]

    def get_artifact(self, artifact_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM artifacts WHERE id = ?", (artifact_id,)).fetchone()
            return dict(row) if row else None

    def list_artifacts(self, project_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM artifacts WHERE project_id = ? ORDER BY version DESC",
                (project_id,),
            ).fetchall()
            return [dict(r) for r in rows]

    # -------------------------------------------------------- Evolution Rules
    def list_evolution_rules(self, enabled_only: bool = False) -> list[dict[str, Any]]:
        with self._lock:
            if enabled_only:
                rows = self._conn.execute(
                    "SELECT * FROM evolution_rules WHERE enabled = 1 ORDER BY created_at ASC"
                ).fetchall()
            else:
                rows = self._conn.execute("SELECT * FROM evolution_rules ORDER BY created_at DESC").fetchall()
            return [
                {
                    "id": r["id"],
                    "category": r["category"],
                    "title": r["title"],
                    "instruction": r["instruction"],
                    "source": r["source"],
                    "enabled": bool(r["enabled"]),
                    "created_at": r["created_at"],
                }
                for r in rows
            ]

    def create_evolution_rule(
        self,
        title: str,
        instruction: str,
        category: str = "visual",
        source: str = "operator",
    ) -> dict[str, Any]:
        rid = new_id("evo")
        now = utc_now()
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO evolution_rules (id, category, title, instruction, source, enabled, created_at)
                VALUES (?, ?, ?, ?, ?, 1, ?)
                """,
                (rid, category, title.strip()[:120], instruction.strip()[:1000], source, now),
            )
            self._conn.commit()
            return {
                "id": rid,
                "category": category,
                "title": title.strip()[:120],
                "instruction": instruction.strip()[:1000],
                "source": source,
                "enabled": True,
                "created_at": now,
            }

    def update_evolution_rule(self, rule_id: str, **fields: Any) -> dict[str, Any] | None:
        allowed = {"title", "instruction", "category", "enabled"}
        updates = {k: v for k, v in fields.items() if k in allowed}
        if "enabled" in updates:
            updates["enabled"] = 1 if updates["enabled"] else 0
        if not updates:
            return None
        set_clause = ", ".join(f"{k} = ?" for k in updates)
        values = list(updates.values()) + [rule_id]
        with self._lock:
            self._conn.execute(f"UPDATE evolution_rules SET {set_clause} WHERE id = ?", values)
            self._conn.commit()
            row = self._conn.execute("SELECT * FROM evolution_rules WHERE id = ?", (rule_id,)).fetchone()
            if not row:
                return None
            return {
                "id": row["id"],
                "category": row["category"],
                "title": row["title"],
                "instruction": row["instruction"],
                "source": row["source"],
                "enabled": bool(row["enabled"]),
                "created_at": row["created_at"],
            }

    def delete_evolution_rule(self, rule_id: str) -> bool:
        with self._lock:
            cur = self._conn.execute("DELETE FROM evolution_rules WHERE id = ?", (rule_id,))
            self._conn.commit()
            return cur.rowcount > 0

    # ------------------------------------------------------ Provider Settings
    def get_provider_setting(self, key: str) -> dict[str, Any]:
        with self._lock:
            row = self._conn.execute("SELECT value_json FROM provider_settings WHERE key = ?", (key,)).fetchone()
            if not row:
                return {}
            try:
                data = json.loads(row["value_json"] or "{}")
                return data if isinstance(data, dict) else {}
            except Exception:
                return {}

    def set_provider_setting(self, key: str, value: dict[str, Any]) -> dict[str, Any]:
        now = utc_now()
        raw = json.dumps(value, ensure_ascii=False)
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO provider_settings (key, value_json, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json, updated_at = excluded.updated_at
                """,
                (key, raw, now),
            )
            self._conn.commit()
        return value

    def get_video_api_public_status(self) -> dict[str, Any]:
        cfg = self.get_provider_setting("direct_video_api")
        api_key = str(cfg.get("api_key") or "").strip()
        masked = ""
        if api_key:
            masked = "****" if len(api_key) <= 8 else f"{api_key[:6]}****{api_key[-4:]}"
        return {
            "configured": bool(api_key),
            "masked_key": masked,
            "preset": str(cfg.get("preset") or "token_plan_cn"),
            "base_url": str(cfg.get("base_url") or "https://token-plan.cn-beijing.maas.aliyuncs.com/api/v1"),
            "default_model_override": str(cfg.get("default_model_override") or ""),
        }

    def get_downloader_public_status(self) -> dict[str, Any]:
        cfg = self.get_provider_setting("downloader_settings")
        cookie = str(cfg.get("cookie") or "").strip()
        masked = ""
        if cookie:
            masked = "****" if len(cookie) <= 10 else f"{cookie[:6]}****{cookie[-4:]}"
        return {
            "cookie_configured": bool(cookie),
            "masked_cookie": masked,
            "user_agent": str(cfg.get("user_agent") or ""),
        }

    # --------------------------------------------------------- Unified Assets
    @staticmethod
    def _row_to_asset(row: sqlite3.Row) -> dict[str, Any]:
        thumb_rel = row["thumb_relpath"] or ""
        updated = row["updated_at"] or ""
        return {
            "id": row["id"],
            "name": row["name"],
            "category": row["category"],
            "source": row["source"],
            "status": row["status"],
            "summary": row["summary"] or "",
            "tags": json.loads(row["tags_json"] or "[]"),
            "compatible_paradigms": json.loads(row["compatible_paradigms_json"] or "[]"),
            "rig_profile": row["rig_profile"] or "",
            "gender": row["gender"] or "",
            "default_voice": row["default_voice"] or "",
            "file_format": row["file_format"] or "",
            "file_size_bytes": int(row["file_size_bytes"] or 0),
            "source_project_id": row["source_project_id"] or "",
            "node_id": row["node_id"] or "",
            "has_thumb": bool(thumb_rel),
            "thumb_url": f"/api/studio/assets/{row['id']}/thumb?v={updated}" if thumb_rel else None,
            "meta": json.loads(row["meta_json"] or "{}"),
            "error": row["error"] or "",
            "created_at": row["created_at"],
            "updated_at": updated,
        }

    def upsert_asset(
        self,
        asset_id: str,
        *,
        name: str,
        category: str,
        source: str = "builtin",
        status: str = "ready",
        summary: str = "",
        tags: list[str] | None = None,
        compatible_paradigms: list[str] | None = None,
        rig_profile: str = "",
        gender: str = "",
        default_voice: str = "",
        file_format: str = "",
        file_size_bytes: int = 0,
        source_project_id: str = "",
        node_id: str = "",
        thumb_relpath: str | None = None,
        meta: dict[str, Any] | None = None,
        error: str = "",
    ) -> dict[str, Any]:
        now = utc_now()
        with self._lock:
            existing = self._conn.execute("SELECT * FROM assets WHERE id = ?", (asset_id,)).fetchone()
            resolved_thumb = thumb_relpath if thumb_relpath is not None else (existing["thumb_relpath"] if existing else "")
            resolved_created = existing["created_at"] if existing else now
            resolved_tags = tags if tags is not None else (json.loads(existing["tags_json"] or "[]") if existing else [])
            resolved_paradigms = (
                compatible_paradigms
                if compatible_paradigms is not None
                else (json.loads(existing["compatible_paradigms_json"] or "[]") if existing else [])
            )
            resolved_meta = meta if meta is not None else (json.loads(existing["meta_json"] or "{}") if existing else {})
            self._conn.execute(
                """
                INSERT INTO assets
                (id, name, category, source, status, summary, tags_json, compatible_paradigms_json,
                 rig_profile, gender, default_voice, file_format, file_size_bytes, source_project_id,
                 node_id, thumb_relpath, meta_json, error, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    name = excluded.name,
                    category = excluded.category,
                    source = excluded.source,
                    status = excluded.status,
                    summary = CASE WHEN excluded.summary != '' THEN excluded.summary ELSE assets.summary END,
                    tags_json = excluded.tags_json,
                    compatible_paradigms_json = excluded.compatible_paradigms_json,
                    rig_profile = CASE WHEN excluded.rig_profile != '' THEN excluded.rig_profile ELSE assets.rig_profile END,
                    gender = CASE WHEN excluded.gender != '' THEN excluded.gender ELSE assets.gender END,
                    default_voice = CASE WHEN excluded.default_voice != '' THEN excluded.default_voice ELSE assets.default_voice END,
                    file_format = CASE WHEN excluded.file_format != '' THEN excluded.file_format ELSE assets.file_format END,
                    file_size_bytes = CASE WHEN excluded.file_size_bytes > 0 THEN excluded.file_size_bytes ELSE assets.file_size_bytes END,
                    source_project_id = CASE WHEN excluded.source_project_id != '' THEN excluded.source_project_id ELSE assets.source_project_id END,
                    node_id = CASE WHEN excluded.node_id != '' THEN excluded.node_id ELSE assets.node_id END,
                    thumb_relpath = CASE WHEN excluded.thumb_relpath != '' THEN excluded.thumb_relpath ELSE assets.thumb_relpath END,
                    meta_json = excluded.meta_json,
                    error = excluded.error,
                    updated_at = excluded.updated_at
                """,
                (
                    asset_id,
                    (name or asset_id).strip()[:120],
                    category,
                    source,
                    status,
                    summary.strip()[:800],
                    json.dumps(resolved_tags, ensure_ascii=False),
                    json.dumps(resolved_paradigms, ensure_ascii=False),
                    rig_profile,
                    gender,
                    default_voice,
                    file_format,
                    int(file_size_bytes or 0),
                    source_project_id,
                    node_id,
                    resolved_thumb,
                    json.dumps(resolved_meta, ensure_ascii=False),
                    error[:1000],
                    resolved_created,
                    now,
                ),
            )
            self._conn.commit()
            return self.get_asset(asset_id)  # type: ignore[return-value]

    def get_asset(self, asset_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM assets WHERE id = ?", (asset_id,)).fetchone()
            return self._row_to_asset(row) if row else None

    def list_assets(
        self,
        *,
        category: str | None = None,
        paradigm: str | None = None,
        status: str | None = None,
        q: str | None = None,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        with self._lock:
            clauses: list[str] = []
            params: list[Any] = []
            if category and category != "all":
                clauses.append("category = ?")
                params.append(category)
            if status:
                clauses.append("status = ?")
                params.append(status)
            where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
            rows = self._conn.execute(
                f"SELECT * FROM assets{where} ORDER BY CASE source WHEN 'builtin' THEN 0 ELSE 1 END ASC, updated_at DESC LIMIT ?",
                [*params, limit],
            ).fetchall()
            items = [self._row_to_asset(r) for r in rows]
            if paradigm:
                items = [a for a in items if not a["compatible_paradigms"] or paradigm in a["compatible_paradigms"]]
            if q and q.strip():
                needle = q.strip().lower()
                items = [
                    a
                    for a in items
                    if needle in a["id"].lower()
                    or needle in a["name"].lower()
                    or needle in a["summary"].lower()
                    or any(needle in str(t).lower() for t in a["tags"])
                ]
            return items

    def update_asset(self, asset_id: str, **fields: Any) -> dict[str, Any] | None:
        allowed = {
            "name",
            "category",
            "status",
            "summary",
            "tags_json",
            "compatible_paradigms_json",
            "rig_profile",
            "gender",
            "default_voice",
            "file_format",
            "file_size_bytes",
            "thumb_relpath",
            "meta_json",
            "error",
        }
        updates: dict[str, Any] = {}
        for k, v in fields.items():
            if k == "tags":
                updates["tags_json"] = json.dumps(list(v or []), ensure_ascii=False)
            elif k == "compatible_paradigms":
                updates["compatible_paradigms_json"] = json.dumps(list(v or []), ensure_ascii=False)
            elif k == "meta":
                updates["meta_json"] = json.dumps(dict(v or {}), ensure_ascii=False)
            elif k in allowed:
                updates[k] = v
        if not updates:
            return self.get_asset(asset_id)
        updates["updated_at"] = utc_now()
        set_clause = ", ".join(f"{k} = ?" for k in updates)
        values = list(updates.values()) + [asset_id]
        with self._lock:
            self._conn.execute(f"UPDATE assets SET {set_clause} WHERE id = ?", values)
            self._conn.commit()
            return self.get_asset(asset_id)

    def delete_asset(self, asset_id: str) -> bool:
        with self._lock:
            cur = self._conn.execute("DELETE FROM assets WHERE id = ?", (asset_id,))
            self._conn.commit()
            return cur.rowcount > 0
