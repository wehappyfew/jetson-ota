#!/usr/bin/env bash
# Install the OTA agent as a systemd service on the Jetson. Idempotent.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
COSIGN="${OTA_COSIGN:-$HOME/airgap/airgap-k8s-bundle/artifacts/cosign}"
mkdir -p "$ROOT/inbox" "$HOME/.local/state/jetson-ota"
sudo tee /etc/systemd/system/jetson-ota-agent.service >/dev/null <<EOF
[Unit]
Description=jetson-ota update agent
After=docker.service network.target
Wants=docker.service

[Service]
User=$USER
WorkingDirectory=$ROOT
Environment=OTA_ROOT=$ROOT
Environment=OTA_COSIGN=$COSIGN
Environment=OTA_COSIGN_PUB=$ROOT/policies/cosign.pub
ExecStart=/usr/bin/python3 $ROOT/agent/ota_agent.py
Restart=always
RestartSec=3
MemoryMax=256M

[Install]
WantedBy=multi-user.target
EOF
sudo systemctl daemon-reload
sudo systemctl enable --now jetson-ota-agent.service
sleep 2
curl -sf http://127.0.0.1:18080/status && echo
echo "agent installed; drop bundles into $ROOT/inbox"
