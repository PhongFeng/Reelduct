"""Unified CLI entry point for Reelduct Server, Mac mini Agent, Local TTS, and Auth tools."""
from __future__ import annotations

import argparse
import getpass
import logging
import sys

from reelduct.server.auth import generate_token, hash_password


def _setup_logging(verbose: bool = False) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )


def _cmd_server(args: argparse.Namespace) -> int:
    import uvicorn

    from reelduct.server.app import create_app
    from reelduct.server.config import ServerConfig

    overrides: dict[str, object] = {}
    if args.host:
        overrides["host"] = args.host
    if args.port:
        overrides["port"] = args.port
    if args.data_dir:
        overrides["data_dir"] = args.data_dir
    if args.web_dist:
        overrides["web_dist_dir"] = args.web_dist
    cfg = ServerConfig.from_env(overrides)
    app = create_app(cfg)
    uvicorn.run(app, host=cfg.host, port=cfg.port, log_level="info")
    return 0


def _cmd_agent(args: argparse.Namespace) -> int:
    import asyncio

    from reelduct.agent.config import AgentConfig
    from reelduct.agent.daemon import ReelductAgentDaemon

    overrides: dict[str, object] = {}
    if args.server_url:
        overrides["server_url"] = args.server_url
    if args.token:
        overrides["node_token"] = args.token
    if args.home:
        overrides["agent_home"] = args.home
    if args.node_id:
        overrides["node_id"] = args.node_id
    cfg = AgentConfig.from_env(overrides)
    daemon = ReelductAgentDaemon(cfg)
    asyncio.run(daemon.run_forever())
    return 0


def _cmd_tts(args: argparse.Namespace) -> int:
    import uvicorn

    from reelduct.agent.tts_service import create_tts_app

    app = create_tts_app(
        model_id=args.model,
        cache_dir=args.cache_dir,
        anchors_dir=args.anchors_dir,
        preload=args.preload,
    )
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")
    return 0


def _cmd_tts_anchors(args: argparse.Namespace) -> int:
    import json
    from pathlib import Path

    from reelduct.agent.tts_service import bootstrap_voice_anchors

    speakers = [s.strip() for s in args.speakers.split(",") if s.strip()] if args.speakers else None
    results = bootstrap_voice_anchors(
        anchors_dir=Path(args.anchors_dir),
        source_model_id=args.source_model,
        speakers=speakers,
        force=args.force,
        seed=args.seed,
    )
    print(json.dumps(results, ensure_ascii=False, indent=2))
    return 0


def _cmd_blender_mcp(args: argparse.Namespace) -> int:
    from pathlib import Path

    from reelduct.agent.engines.blender_orchestration.mcp_server import run_blender_mcp_stdio

    return run_blender_mcp_stdio(
        workspace=Path(args.workspace),
        socket_path=Path(args.socket) if args.socket else None,
    )


def _cmd_video_edit_mcp(args: argparse.Namespace) -> int:
    from pathlib import Path

    from reelduct.agent.engines.video_editing.mcp_server import run_video_edit_mcp_stdio

    return run_video_edit_mcp_stdio(workspace=Path(args.workspace))


def _cmd_digital_human_mcp(args: argparse.Namespace) -> int:
    from pathlib import Path

    from reelduct.agent.engines.digital_human.mcp_server import run_digital_human_mcp_stdio

    return run_digital_human_mcp_stdio(
        workspace=Path(args.workspace),
        socket_path=Path(args.socket) if args.socket else None,
    )


def _cmd_optimize_media(args: argparse.Namespace) -> int:
    import json

    from reelduct.server.config import ServerConfig
    from reelduct.server.media import optimize_all_artifacts

    overrides: dict[str, object] = {}
    if args.data_dir:
        overrides["data_dir"] = args.data_dir
    cfg = ServerConfig.from_env(overrides)
    results = optimize_all_artifacts(cfg.artifacts_dir, force=args.force)
    print(json.dumps({"count": len(results), "results": results}, ensure_ascii=False, indent=2))
    return 0


def _cmd_auth_hash(args: argparse.Namespace) -> int:
    password = args.password or getpass.getpass(f"Password for {args.user}: ")
    if not password:
        print("Error: password cannot be empty", file=sys.stderr)
        return 1
    pw_hash = hash_password(password)
    session_secret = generate_token(32)
    node_token = generate_token(32)
    print(f"REELDUCT_OPERATOR_USER={args.user}")
    print(f"REELDUCT_OPERATOR_PASS_HASH={pw_hash}")
    print(f"REELDUCT_SESSION_SECRET={session_secret}")
    print(f"REELDUCT_NODE_TOKEN={node_token}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="reelduct", description="Reelduct — AI Video Production & Evolution OS")
    parser.add_argument("-v", "--verbose", action="store_true", help="Enable debug logging")
    sub = parser.add_subparsers(dest="command", required=True)

    p_srv = sub.add_parser("server", help="Run Reelduct cloud control plane")
    p_srv.add_argument("--host", default=None)
    p_srv.add_argument("--port", type=int, default=None)
    p_srv.add_argument("--data-dir", default=None)
    p_srv.add_argument("--web-dist", default=None)
    p_srv.set_defaults(func=_cmd_server)

    p_agt = sub.add_parser("agent", help="Run Reelduct compute node agent (Mac mini)")
    p_agt.add_argument("--server-url", default=None)
    p_agt.add_argument("--token", default=None)
    p_agt.add_argument("--home", default=None)
    p_agt.add_argument("--node-id", default=None)
    p_agt.set_defaults(func=_cmd_agent)

    p_tts = sub.add_parser("tts", help="Run local MLX Qwen3-TTS HTTP daemon (Base-bf16 ICL voice anchoring)")
    p_tts.add_argument("--host", default="127.0.0.1")
    p_tts.add_argument("--port", type=int, default=8791)
    p_tts.add_argument("--model", default="mlx-community/Qwen3-TTS-12Hz-1.7B-Base-bf16")
    p_tts.add_argument("--cache-dir", default="~/Reelduct/cache/tts")
    p_tts.add_argument("--anchors-dir", default=None, help="Directory of canonical voice anchor WAV/JSON files")
    p_tts.add_argument("--preload", action="store_true", help="Load MLX weights eagerly on boot")
    p_tts.set_defaults(func=_cmd_tts)

    p_anc = sub.add_parser("tts-anchors", help="Bootstrap canonical reference-audio voice anchors for Base ICL TTS")
    p_anc.add_argument("--anchors-dir", default="~/Reelduct/cache/tts/anchors")
    p_anc.add_argument("--source-model", default="mlx-community/Qwen3-TTS-12Hz-1.7B-CustomVoice-8bit")
    p_anc.add_argument("--speakers", default="", help="Optional comma-separated speaker IDs (default: all built-in voices)")
    p_anc.add_argument("--seed", type=int, default=42)
    p_anc.add_argument("--force", action="store_true", help="Regenerate anchors even if already present")
    p_anc.set_defaults(func=_cmd_tts_anchors)

    p_bmcp = sub.add_parser("blender-mcp", help="Run Reelduct Blender 5.3 stdio MCP server for Agent CLIs")
    p_bmcp.add_argument("--workspace", required=True, help="Project workspace directory")
    p_bmcp.add_argument("--socket", default=None, help="Path to Blender headless worker Unix domain socket")
    p_bmcp.set_defaults(func=_cmd_blender_mcp)

    p_vmcp = sub.add_parser("video-edit-mcp", help="Run Reelduct Video Editing & Enhancement stdio MCP server")
    p_vmcp.add_argument("--workspace", required=True, help="Project workspace directory")
    p_vmcp.set_defaults(func=_cmd_video_edit_mcp)

    p_dhmcp = sub.add_parser("digital-human-mcp", help="Run Reelduct GNM + Blender 5.3 Digital Human stdio MCP server")
    p_dhmcp.add_argument("--workspace", required=True, help="Project workspace directory")
    p_dhmcp.add_argument("--socket", default=None, help="Path to Blender headless worker Unix domain socket")
    p_dhmcp.set_defaults(func=_cmd_digital_human_mcp)

    p_opt = sub.add_parser("optimize-media", help="Generate web.mp4 streaming renditions and poster_web.jpg for existing artifacts")
    p_opt.add_argument("--data-dir", default=None)
    p_opt.add_argument("--force", action="store_true", help="Regenerate web renditions even if already present")
    p_opt.set_defaults(func=_cmd_optimize_media)

    p_auth = sub.add_parser("auth-hash", help="Generate scrypt password hash, session secret, and node token")
    p_auth.add_argument("--user", default="admin")
    p_auth.add_argument("--password", default=None, help="Optional password (otherwise prompts securely)")
    p_auth.set_defaults(func=_cmd_auth_hash)

    args = parser.parse_args(argv)
    _setup_logging(args.verbose)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
