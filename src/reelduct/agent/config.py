"""Configuration for Reelduct Compute Node Agent."""
from __future__ import annotations

import os
import shutil
import socket
import sys
from dataclasses import dataclass
from pathlib import Path

DEFAULT_MAC_CODEX_BIN = "/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex"


def _discover_codex_bin() -> str:
    env_bin = os.environ.get("REELDUCT_CODEX_BIN", "").strip()
    if env_bin:
        return env_bin
    if Path(DEFAULT_MAC_CODEX_BIN).is_file():
        return DEFAULT_MAC_CODEX_BIN
    found = shutil.which("codex")
    return found or DEFAULT_MAC_CODEX_BIN


def _discover_agy_bin() -> str:
    env_bin = os.environ.get("REELDUCT_AGY_BIN", "").strip()
    if env_bin:
        return env_bin
    for cand in (
        Path.home() / ".local" / "bin" / "agy",
        Path.home() / ".antigravity" / "bin" / "agy",
        Path.home() / ".gemini" / "antigravity-cli" / "bin" / "agy",
        Path("/usr/local/bin/agy"),
        Path("/opt/homebrew/bin/agy"),
    ):
        if cand.is_file():
            return str(cand)
    return shutil.which("agy") or "agy"


def _discover_qoder_bin() -> str:
    env_bin = os.environ.get("REELDUCT_QODER_BIN", "").strip()
    if env_bin:
        return env_bin
    for cand in (
        Path.home() / ".local" / "bin" / "qoderclicn",
        Path.home() / ".local" / "bin" / "qodercli",
        Path("/usr/local/bin/qoderclicn"),
        Path("/opt/homebrew/bin/qoderclicn"),
    ):
        if cand.is_file():
            return str(cand)
    return shutil.which("qoderclicn") or shutil.which("qodercli") or "qoderclicn"


def _discover_template_dir(agent_home: Path) -> Path:
    env_dir = os.environ.get("REELDUCT_TEMPLATE_DIR", "").strip()
    if env_dir:
        return Path(env_dir).expanduser().resolve()
    home_template = agent_home / "app" / "templates" / "programmatic-remotion"
    if home_template.is_dir():
        return home_template
    repo_template = Path(__file__).resolve().parents[3] / "templates" / "programmatic-remotion"
    return repo_template


def _discover_native_skill_plugin_dir(agent_home: Path) -> Path:
    env_dir = os.environ.get("REELDUCT_NATIVE_SKILL_DIR", "").strip()
    if env_dir:
        return Path(env_dir).expanduser().resolve()
    home_plugin = agent_home / "app" / "templates" / "native-multimodal" / "plugin"
    if home_plugin.is_dir():
        return home_plugin
    return Path(__file__).resolve().parents[3] / "templates" / "native-multimodal" / "plugin"


def _discover_blender_bin(agent_home: Path) -> str:
    env_bin = os.environ.get("REELDUCT_BLENDER_BIN", "").strip()
    if env_bin:
        return env_bin
    for cand in (
        agent_home / "runtime" / "Blender.app" / "Contents" / "MacOS" / "Blender",
        Path("/Applications/Blender.app/Contents/MacOS/Blender"),
        Path("/opt/homebrew/bin/blender"),
        Path("/usr/local/bin/blender"),
    ):
        if cand.is_file():
            return str(cand)
    return shutil.which("blender") or str(agent_home / "runtime" / "Blender.app" / "Contents" / "MacOS" / "Blender")


def _discover_blender_skills_dir(agent_home: Path) -> Path:
    env_dir = os.environ.get("REELDUCT_BLENDER_SKILLS_DIR", "").strip()
    if env_dir:
        return Path(env_dir).expanduser().resolve()
    home_skills = agent_home / "app" / "templates" / "blender-orchestration" / "skills"
    if home_skills.is_dir():
        return home_skills
    return Path(__file__).resolve().parents[3] / "templates" / "blender-orchestration" / "skills"


def _discover_ghd_bin(agent_home: Path) -> str:
    env_bin = os.environ.get("REELDUCT_GHD_BIN", "").strip()
    if env_bin:
        return env_bin
    for cand in (
        agent_home / "bin" / "ghd",
        Path("/opt/homebrew/bin/ghd"),
        Path("/usr/local/bin/ghd"),
    ):
        if cand.is_file():
            return str(cand)
    return shutil.which("ghd") or str(agent_home / "bin" / "ghd")


def _discover_video_editing_skills_dir(agent_home: Path) -> Path:
    env_dir = os.environ.get("REELDUCT_VIDEO_EDITING_SKILLS_DIR", "").strip()
    if env_dir:
        return Path(env_dir).expanduser().resolve()
    home_skills = agent_home / "app" / "templates" / "video-editing" / "skills"
    if home_skills.is_dir():
        return home_skills
    return Path(__file__).resolve().parents[3] / "templates" / "video-editing" / "skills"


def _discover_digital_human_skills_dir(agent_home: Path) -> Path:
    env_dir = os.environ.get("REELDUCT_DIGITAL_HUMAN_SKILLS_DIR", "").strip()
    if env_dir:
        return Path(env_dir).expanduser().resolve()
    home_skills = agent_home / "app" / "templates" / "digital-human" / "skills"
    if home_skills.is_dir():
        return home_skills
    return Path(__file__).resolve().parents[3] / "templates" / "digital-human" / "skills"


def _load_local_env_kv(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    if not path.is_file():
        return out
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        k, v = s.split("=", 1)
        out[k.strip()] = v.strip().strip('"').strip("'")
    return out


@dataclass(frozen=True)
class AgentConfig:
    server_url: str
    node_token: str
    node_id: str
    node_name: str
    agent_home: Path
    template_dir: Path
    remotion_base_dir: Path
    codex_bin: str
    agy_bin: str
    tts_url: str
    run_timeout_sec: int
    qoder_bin: str = "qoderclicn"
    native_skill_plugin_dir: Path = Path("templates/native-multimodal/plugin")
    blender_bin: str = ""
    blender_skills_dir: Path = Path("templates/blender-orchestration/skills")
    ghd_bin: str = ""
    video_editing_skills_dir: Path = Path("templates/video-editing/skills")
    digital_human_skills_dir: Path = Path("templates/digital-human/skills")
    video_api_key: str = ""
    video_api_base_url: str = ""
    asset3d_provider: str = ""
    asset3d_api_key: str = ""
    bind_interface: str = ""
    server_ip: str = ""

    @property
    def ws_url(self) -> str:
        base = self.server_url.rstrip("/")
        if base.startswith("https://"):
            return "wss://" + base[len("https://") :] + "/api/node/ws"
        if base.startswith("http://"):
            return "ws://" + base[len("http://") :] + "/api/node/ws"
        return base + "/api/node/ws"

    @property
    def workspaces_dir(self) -> Path:
        return self.agent_home / "workspaces"

    @property
    def memory_file(self) -> Path:
        return self.agent_home / "memory" / "evolution.json"

    @property
    def gnm_cache_dir(self) -> Path:
        env_dir = os.environ.get("REELDUCT_GNM_CACHE_DIR", "").strip()
        if env_dir:
            return Path(env_dir).expanduser().resolve()
        return self.agent_home / "cache" / "gnm"

    @property
    def avatars_dir(self) -> Path:
        env_dir = os.environ.get("REELDUCT_AVATARS_DIR", "").strip()
        if env_dir:
            return Path(env_dir).expanduser().resolve()
        return self.agent_home / "avatars"

    @property
    def scenes_dir(self) -> Path:
        env_dir = os.environ.get("REELDUCT_SCENES_DIR", "").strip()
        if env_dir:
            return Path(env_dir).expanduser().resolve()
        return self.agent_home / "scenes"

    @property
    def assets_dir(self) -> Path:
        env_dir = os.environ.get("REELDUCT_ASSETS_DIR", "").strip()
        if env_dir:
            return Path(env_dir).expanduser().resolve()
        return self.agent_home / "assets"

    @property
    def blender_user_dir(self) -> Path:
        env_dir = os.environ.get("REELDUCT_BLENDER_USER_DIR", "").strip()
        if env_dir:
            return Path(env_dir).expanduser().resolve()
        return self.agent_home / "runtime" / "blender_user"

    @property
    def hdri_cache_dir(self) -> Path:
        return self.agent_home / "cache" / "hdri"

    @property
    def vrm_cache_dir(self) -> Path:
        return self.agent_home / "cache" / "vrm"

    @property
    def extra_bin_dirs(self) -> list[str]:
        candidates = [
            str(Path.home() / "node" / "bin"),
            str(Path.home() / ".local" / "bin"),
            str(Path.home() / ".antigravity" / "bin"),
            str(self.agent_home / "bin"),
            str(self.agent_home / "venv" / "bin"),
            str(Path(sys.executable).resolve().parent),
            "/opt/homebrew/bin",
            "/usr/local/bin",
        ]
        return [d for d in candidates if Path(d).is_dir()]

    def build_env(self) -> dict[str, str]:
        env = os.environ.copy()
        prefix = os.pathsep.join(self.extra_bin_dirs)
        if prefix:
            env["PATH"] = prefix + os.pathsep + env.get("PATH", "")
        env["REELDUCT_TTS_URL"] = self.tts_url
        env["BLENDER_USER_RESOURCES"] = str(self.blender_user_dir)
        env["NO_PROXY"] = "127.0.0.1,localhost,::1"
        env["no_proxy"] = "127.0.0.1,localhost,::1"
        return env

    @classmethod
    def from_env(cls, overrides: dict[str, object] | None = None) -> "AgentConfig":
        ov = overrides or {}
        agent_home = Path(
            str(ov.get("agent_home") or os.environ.get("REELDUCT_AGENT_HOME") or "~/Reelduct")
        ).expanduser().resolve()
        token = str(ov.get("node_token") or os.environ.get("REELDUCT_NODE_TOKEN") or "").strip()
        token_file = os.environ.get("REELDUCT_NODE_TOKEN_FILE", "").strip()
        if not token and token_file and Path(token_file).expanduser().is_file():
            token = Path(token_file).expanduser().read_text(encoding="utf-8").strip()
        default_token_path = agent_home / "node.token"
        if not token and default_token_path.is_file():
            token = default_token_path.read_text(encoding="utf-8").strip()

        local_video_env = _load_local_env_kv(agent_home / "video_api.env")
        video_api_key = str(
            ov.get("video_api_key")
            or os.environ.get("REELDUCT_VIDEO_API_KEY")
            or os.environ.get("TOKEN_PLAN_API_KEY")
            or os.environ.get("DASHSCOPE_API_KEY")
            or local_video_env.get("REELDUCT_VIDEO_API_KEY")
            or ""
        ).strip()
        video_api_base_url = str(
            ov.get("video_api_base_url")
            or os.environ.get("REELDUCT_VIDEO_API_BASE_URL")
            or local_video_env.get("REELDUCT_VIDEO_API_BASE_URL")
            or ""
        ).strip()

        remotion_base = Path(
            str(ov.get("remotion_base_dir") or os.environ.get("REELDUCT_REMOTION_BASE") or (agent_home / "runtime" / "remotion-base"))
        ).expanduser().resolve()

        return cls(
            server_url=str(ov.get("server_url") or os.environ.get("REELDUCT_SERVER_URL") or "https://reelduct.agentrib.com").rstrip("/"),
            node_token=token,
            node_id=str(ov.get("node_id") or os.environ.get("REELDUCT_NODE_ID") or socket.gethostname()).strip(),
            node_name=str(ov.get("node_name") or os.environ.get("REELDUCT_NODE_NAME") or "Mac mini M5 Pro").strip(),
            agent_home=agent_home,
            template_dir=_discover_template_dir(agent_home),
            remotion_base_dir=remotion_base,
            codex_bin=str(ov.get("codex_bin") or _discover_codex_bin()),
            agy_bin=str(ov.get("agy_bin") or _discover_agy_bin()),
            qoder_bin=str(ov.get("qoder_bin") or _discover_qoder_bin()),
            native_skill_plugin_dir=_discover_native_skill_plugin_dir(agent_home),
            blender_bin=str(ov.get("blender_bin") or _discover_blender_bin(agent_home)),
            blender_skills_dir=_discover_blender_skills_dir(agent_home),
            ghd_bin=str(ov.get("ghd_bin") or _discover_ghd_bin(agent_home)),
            video_editing_skills_dir=_discover_video_editing_skills_dir(agent_home),
            digital_human_skills_dir=_discover_digital_human_skills_dir(agent_home),
            tts_url=str(ov.get("tts_url") or os.environ.get("REELDUCT_TTS_URL") or "http://127.0.0.1:8791").rstrip("/"),
            run_timeout_sec=int(ov.get("run_timeout_sec") or os.environ.get("REELDUCT_RUN_TIMEOUT_SEC") or 900),
            video_api_key=video_api_key,
            video_api_base_url=video_api_base_url,
            asset3d_provider=str(ov.get("asset3d_provider") or os.environ.get("REELDUCT_ASSET3D_PROVIDER") or "").strip(),
            asset3d_api_key=str(ov.get("asset3d_api_key") or os.environ.get("REELDUCT_ASSET3D_API_KEY") or "").strip(),
            bind_interface=str(ov.get("bind_interface") or os.environ.get("REELDUCT_BIND_IFACE") or "").strip(),
            server_ip=str(ov.get("server_ip") or os.environ.get("REELDUCT_SERVER_IP") or "").strip(),
        )
