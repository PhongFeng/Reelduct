#!/usr/bin/env bash
# Strictly isolated cleanup of legacy Reelduct artifacts on Mac mini compute node.
# Preserves Tradvisor, Smitharness, CutPilot, Ollama, Codex, and ~/node.
set -euo pipefail

UID_NUM="$(id -u)"
launchctl bootout "gui/${UID_NUM}/com.reelduct.worker" 2>/dev/null || true
launchctl bootout "gui/${UID_NUM}/com.reelduct.console" 2>/dev/null || true
rm -f ~/Library/LaunchAgents/com.reelduct.worker.plist ~/Library/LaunchAgents/com.reelduct.console.plist
pkill -f 'reelduct\.remote_worker|mac_console\.py' 2>/dev/null || true
rm -rf ~/.reelduct-worker ~/.reelduct-plan ~/.local/bin/reelduct-qoder

echo "Mac mini legacy Reelduct cleanup complete."
