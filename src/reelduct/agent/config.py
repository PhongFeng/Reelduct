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


def _discover_template_dir(agent_home: Path) -> Path:
    env_dir = os.environ.get("REELDUCT_TEMPLATE_DIR", "").strip()
    if env_dir:
        return Path(env_dir).expanduser().resolve()
    home_template = agent_home / "app" / "templates" / "programmatic-remotion"
    if home_template.is_dir():
        return home_template
    repo_template = Path(__file__).resolve().parents[3] / "templates" / "programmatic-remotion"
    return repo_template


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
            tts_url=str(ov.get("tts_url") or os.environ.get("REELDUCT_TTS_URL") or "http://127.0.0.1:8791").rstrip("/"),
            run_timeout_sec=int(ov.get("run_timeout_sec") or os.environ.get("REELDUCT_RUN_TIMEOUT_SEC") or 900),
            bind_interface=str(ov.get("bind_interface") or os.environ.get("REELDUCT_BIND_IFACE") or "").strip(),
            server_ip=str(ov.get("server_ip") or os.environ.get("REELDUCT_SERVER_IP") or "").strip(),
        )
