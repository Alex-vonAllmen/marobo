#!/usr/bin/env bash
# Installs MaRobo's eye (missions 3, 4 and 7) on the Raspberry Pi as a service that starts at boot:
# the camera picture with zoom, face detection for hide and seek, and the teach game (mission 7).
# Run on the Pi, from this folder:  ./install-eye.sh
# Options are passed on to eye_stream.py, for example:  ./install-eye.sh --rotate 180
# Run it again after an update. It is safe to run as often as you like.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
PORT=8000
USER_NAME="$(id -un)"
EXTRA_ARGS="$*"

echo "1/4  Packages: python3-picamera2, python3-opencv, opencv-data"
echo "     The first time, OpenCV is a few hundred megabytes and takes some minutes."
sudo apt-get update -qq
sudo apt-get install -y -qq --no-install-recommends python3-picamera2 python3-opencv opencv-data

echo "2/4  Camera check"
sudo systemctl stop marobo-eye 2>/dev/null || true
# rpicam-hello prints the camera list on stderr, and grep -q in a pipe would
# trip pipefail, so capture the whole output first and search it afterwards.
if command -v rpicam-hello >/dev/null; then
  CAMERAS="$(rpicam-hello --list-cameras 2>&1 || true)"
  if ! grep -q imx708 <<<"$CAMERAS"; then
    echo "No Camera Module 3 found. rpicam-hello said:" >&2
    echo "$CAMERAS" >&2
    echo "Check the cable at both ends (contacts towards the board) and reboot." >&2
    exit 1
  fi
fi

echo "3/4  Service marobo-eye"
sudo tee /etc/systemd/system/marobo-eye.service >/dev/null <<EOF
[Unit]
Description=MaRobo's eye: camera picture and face detection and the teach game on port $PORT
After=network-online.target
Wants=network-online.target

[Service]
User=$USER_NAME
SupplementaryGroups=video
WorkingDirectory=$HERE
ExecStart=/usr/bin/python3 $HERE/eye_stream.py --port $PORT $EXTRA_ARGS
Restart=on-failure
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF
sudo systemctl daemon-reload
sudo systemctl enable --now marobo-eye
sudo systemctl restart marobo-eye

echo "4/4  Check"
sleep 4
if systemctl is-active --quiet marobo-eye; then
  echo "Running."
  echo "  The eye with zoom:  http://$(hostname).local:$PORT"
  echo "  Hide and seek:      http://$(hostname).local:$PORT/find"
  # The service logs which face detector it loaded, or why it has none.
  journalctl -u marobo-eye -n 20 --no-pager -o cat | grep -iE "face detection|teach game" | tail -2 | sed 's/^/  /' || true
  echo "Log: journalctl -u marobo-eye -f"
else
  echo "The service did not start. Last log lines:" >&2
  journalctl -u marobo-eye -n 30 --no-pager >&2
  exit 1
fi
