#!/usr/bin/env bash
# Strictly isolated cleanup of legacy Reelduct artifacts on agentrib server.
# Preserves TLS certificates (/etc/letsencrypt), ACME webroot (/var/www/reelduct-acme),
# and all other co-hosted sites.
set -euo pipefail

sudo systemctl stop reelduct.service 2>/dev/null || true
sudo systemctl disable reelduct.service 2>/dev/null || true
sudo rm -f /etc/systemd/system/reelduct.service
sudo systemctl daemon-reload

sudo rm -rf /opt/reelduct /var/lib/reelduct /etc/reelduct /var/www/reelduct
sudo rm -f /etc/nginx/sites-available/reelduct.bak-*

echo "Legacy Reelduct cleanup complete."
