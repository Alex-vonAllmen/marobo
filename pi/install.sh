#!/usr/bin/env bash
# Installs MaRobo's bridge on the Raspberry Pi as a service that starts at boot.
# Run on the Pi, from this folder:  ./install.sh
# Expects the website next to this folder: ../site
# Run it again after an update that needs new packages. It is safe to run as often as you like.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
SITE="$(cd "$HERE/../site" 2>/dev/null && pwd || true)"
PORT="${PORT:-8080}"
USER_NAME="$(id -un)"

if [ -z "$SITE" ] || [ ! -f "$SITE/blocks.html" ]; then
  echo "Website not found next to this folder (expected $HERE/../site/blocks.html)." >&2
  exit 1
fi

echo "1/4  Packages: python3-aiohttp, python3-serial, python3-evdev, alsa-utils"
sudo apt-get update -qq
sudo apt-get install -y -qq python3-aiohttp python3-serial python3-evdev alsa-utils

echo "2/4  Access for $USER_NAME: serial port (dialout), game controller (input), sound (audio)"
sudo usermod -aG dialout,input,audio "$USER_NAME"
mkdir -p "$HERE/../data"   # her faces and sounds are kept here, outside pi/ and site/, so updates leave them alone
chmod 700 "$HERE/../data"

echo "3/4  Service marobo-bridge"
sudo tee /etc/systemd/system/marobo-bridge.service >/dev/null <<EOF
[Unit]
Description=MaRobo bridge: his pages, his parts and the serial link to the Uno
After=network-online.target
Wants=network-online.target

[Service]
User=$USER_NAME
SupplementaryGroups=dialout input audio
WorkingDirectory=$HERE
ExecStart=/usr/bin/python3 $HERE/bridge.py --site $SITE --port $PORT
Restart=on-failure
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF
sudo systemctl daemon-reload
sudo systemctl enable --now marobo-bridge
sudo systemctl restart marobo-bridge

echo "4/4  Check"
sleep 3
if systemctl is-active --quiet marobo-bridge; then
  echo "Running."
  echo "  Block editor:  http://$(hostname).local:$PORT/blocks.html"
  echo "  Head:          http://$(hostname).local:$PORT/head.html"
  echo "  Voice:         http://$(hostname).local:$PORT/voice.html"
  echo "Log: journalctl -u marobo-bridge -f"
else
  echo "The service did not start. Last log lines:" >&2
  journalctl -u marobo-bridge -n 30 --no-pager >&2
  exit 1
fi
