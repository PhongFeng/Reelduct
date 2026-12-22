#!/usr/bin/env bash
# Setup self-contained Reelduct Compute Node on Apple Silicon Mac mini:
# 1. Independent Python 3.12 venv with reelduct[agent,tts] (mlx-audio Qwen3-TTS)
# 2. Standalone arm64 ffmpeg + ffprobe in ~/Reelduct/bin
# 3. Pre-warmed Remotion v4 + Chrome Headless Shell in ~/Reelduct/runtime/remotion-base
# 4. LaunchAgents com.reelduct.tts and com.reelduct.agent
set -euo pipefail

REELDUCT_HOME="${REELDUCT_HOME:-$HOME/Reelduct}"
SERVER_URL="${REELDUCT_SERVER_URL:-https://reelduct.agentrib.com}"
NODE_ID="${REELDUCT_NODE_ID:-mac-mini-m5pro}"
NODE_NAME="${REELDUCT_NODE_NAME:-Mac mini M5 Pro}"
TTS_MODEL="${REELDUCT_TTS_MODEL:-mlx-community/Qwen3-TTS-12Hz-1.7B-Base-bf16}"
PROXY_URL="${REELDUCT_PROXY_URL:-http://127.0.0.1:1082}"
BIND_IFACE="${REELDUCT_BIND_IFACE:-}"
SERVER_IP="${REELDUCT_SERVER_IP:-}"

export PATH="$HOME/node/bin:$REELDUCT_HOME/bin:$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"
export HTTP_PROXY="$PROXY_URL"
export HTTPS_PROXY="$PROXY_URL"
export NO_PROXY="127.0.0.1,localhost,::1"

mkdir -p "$REELDUCT_HOME"/{app,bin,logs,cache/tts,workspaces,memory,runtime/remotion-base}

PYTHON_BIN="$HOME/.local/share/uv/python/cpython-3.12-macos-aarch64-none/bin/python3.12"
if [ ! -x "$PYTHON_BIN" ]; then
  PYTHON_BIN="$(which python3.12 || which python3)"
fi

if [ ! -x "$REELDUCT_HOME/venv/bin/python" ]; then
  "$PYTHON_BIN" -m venv "$REELDUCT_HOME/venv"
fi

"$REELDUCT_HOME/venv/bin/pip" install --upgrade pip wheel
"$REELDUCT_HOME/venv/bin/pip" install -e "$REELDUCT_HOME/app[dev,agent,tts]"

# Install standalone static arm64 ffmpeg + ffprobe if missing
if [ ! -x "$REELDUCT_HOME/bin/ffmpeg" ] || [ ! -x "$REELDUCT_HOME/bin/ffprobe" ]; then
  echo "Installing standalone arm64 ffmpeg & ffprobe into $REELDUCT_HOME/bin ..."
  TMPFF="$(mktemp -d)"
  curl -fsSL "https://ffmpeg.martin-riedl.de/redirect/latest/macos/arm64/release/ffmpeg.zip" -o "$TMPFF/ffmpeg.zip"
  curl -fsSL "https://ffmpeg.martin-riedl.de/redirect/latest/macos/arm64/release/ffprobe.zip" -o "$TMPFF/ffprobe.zip"
  unzip -qo "$TMPFF/ffmpeg.zip" -d "$TMPFF/ff"
  unzip -qo "$TMPFF/ffprobe.zip" -d "$TMPFF/fp"
  cp "$TMPFF/ff/ffmpeg" "$REELDUCT_HOME/bin/ffmpeg"
  cp "$TMPFF/fp/ffprobe" "$REELDUCT_HOME/bin/ffprobe"
  chmod +x "$REELDUCT_HOME/bin/ffmpeg" "$REELDUCT_HOME/bin/ffprobe"
  xattr -dr com.apple.quarantine "$REELDUCT_HOME/bin/ffmpeg" "$REELDUCT_HOME/bin/ffprobe" 2>/dev/null || true
  rm -rf "$TMPFF"
fi

"$REELDUCT_HOME/bin/ffmpeg" -version | head -n 1

# Pre-warm Remotion base node_modules + Chrome Headless Shell
cp "$REELDUCT_HOME/app/templates/programmatic-remotion/package.json" "$REELDUCT_HOME/runtime/remotion-base/package.json"
(
  cd "$REELDUCT_HOME/runtime/remotion-base"
  pnpm install --config.dangerouslyAllowAllBuilds=true
  ./node_modules/.bin/remotion browser ensure
)

# Pre-warm canonical reference voice anchors for Base-bf16 ICL mode
"$REELDUCT_HOME/venv/bin/reelduct" tts-anchors --anchors-dir "$REELDUCT_HOME/cache/tts/anchors"

# Install LaunchAgents if node.token is provisioned
if [ -f "$REELDUCT_HOME/node.token" ]; then
  chmod 600 "$REELDUCT_HOME/node.token"
  UID_NUM="$(id -u)"
  mkdir -p "$HOME/Library/LaunchAgents"

  for svc in tts agent; do
    tmpl="$REELDUCT_HOME/app/deploy/mac/com.reelduct.${svc}.plist.tmpl"
    dest="$HOME/Library/LaunchAgents/com.reelduct.${svc}.plist"
    sed \
      -e "s|__REELDUCT_HOME__|$REELDUCT_HOME|g" \
      -e "s|__HOME__|$HOME|g" \
      -e "s|__SERVER_URL__|$SERVER_URL|g" \
      -e "s|__NODE_ID__|$NODE_ID|g" \
      -e "s|__NODE_NAME__|$NODE_NAME|g" \
      -e "s|__TTS_MODEL__|$TTS_MODEL|g" \
      -e "s|__PROXY_URL__|$PROXY_URL|g" \
      -e "s|__BIND_IFACE__|$BIND_IFACE|g" \
      -e "s|__SERVER_IP__|$SERVER_IP|g" \
      "$tmpl" > "$dest"
    launchctl bootout "gui/${UID_NUM}/com.reelduct.${svc}" 2>/dev/null || true
    launchctl bootstrap "gui/${UID_NUM}" "$dest"
    launchctl kickstart -k "gui/${UID_NUM}/com.reelduct.${svc}"
  done
  echo "LaunchAgents com.reelduct.tts & com.reelduct.agent installed and started."
else
  echo "Note: $REELDUCT_HOME/node.token not found yet; skipping LaunchAgent registration."
fi
