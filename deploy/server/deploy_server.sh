#!/usr/bin/env bash
# Idempotent deployment script for Reelduct Control Plane on Ubuntu (agentrib server).
# Expects source tarball at /tmp/reelduct-src.tar.gz and built web dist tarball at /tmp/reelduct-web-dist.tar.gz.
set -euo pipefail

SRC_TAR="${1:-/tmp/reelduct-src.tar.gz}"
WEB_TAR="${2:-/tmp/reelduct-web-dist.tar.gz}"

id -u reelduct >/dev/null 2>&1 || sudo useradd --system --home /var/lib/reelduct --shell /usr/sbin/nologin reelduct

sudo mkdir -p /opt/reelduct/app /opt/reelduct/web/dist /var/lib/reelduct/artifacts /etc/reelduct
sudo rm -rf /opt/reelduct/app/* /opt/reelduct/web/dist/*
sudo tar -xzf "${SRC_TAR}" -C /opt/reelduct/app
sudo tar -xzf "${WEB_TAR}" -C /opt/reelduct/web/dist

if [ ! -x /opt/reelduct/venv/bin/python ]; then
  sudo python3 -m venv /opt/reelduct/venv
fi
sudo /opt/reelduct/venv/bin/pip install --upgrade pip wheel
sudo /opt/reelduct/venv/bin/pip install --no-cache-dir -e "/opt/reelduct/app[server]"

sudo chown -R reelduct:reelduct /var/lib/reelduct
sudo chmod 750 /var/lib/reelduct

sudo cp /opt/reelduct/app/deploy/server/reelduct.service /etc/systemd/system/reelduct.service
sudo cp /opt/reelduct/app/deploy/server/reelduct.nginx /etc/nginx/sites-available/reelduct
sudo ln -sf /etc/nginx/sites-available/reelduct /etc/nginx/sites-enabled/reelduct

sudo systemctl daemon-reload
sudo systemctl enable reelduct.service
sudo systemctl restart reelduct.service
sudo nginx -t
sudo systemctl reload nginx

sleep 2
sudo systemctl is-active reelduct.service
curl -fsS http://127.0.0.1:8787/api/health
echo ""
echo "Reelduct server deployed successfully."
