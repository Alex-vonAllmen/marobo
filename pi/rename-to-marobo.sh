#!/usr/bin/env bash
# One-time move on the Pi from the old name Oscar to MaRobo (10 Dec 2026).
# Run on the Pi:  bash ~/rename-to-marobo.sh
# Stops and removes the old service, moves ~/oscar to ~/marobo, sets the host name to marobo
# (so the Pi answers as marobo.local) and reboots. Safe to run again.
set -euo pipefail

echo "1/4  Old service oscar-bridge"
if systemctl list-unit-files oscar-bridge.service >/dev/null 2>&1; then
  sudo systemctl disable --now oscar-bridge || true
  sudo rm -f /etc/systemd/system/oscar-bridge.service
  sudo systemctl daemon-reload
fi

echo "2/4  Folder ~/oscar -> ~/marobo"
if [ -d "$HOME/oscar" ] && [ ! -e "$HOME/marobo" ]; then
  mv "$HOME/oscar" "$HOME/marobo"
fi
rm -f "$HOME/marobo/oscar-uno.ino.hex"

echo "3/4  Host name marobo"
sudo hostnamectl set-hostname marobo
sudo sed -i -E 's/(\s)oscar(\s|$)/\1marobo\2/' /etc/hosts

echo "4/4  Reboot. Afterwards the Pi is marobo.local."
sudo reboot
