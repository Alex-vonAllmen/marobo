#!/usr/bin/env bash
# Flashes a compiled sketch onto the Uno plugged into the Pi.
# The bridge holds the serial port, so it is stopped for the upload and started again.
#
# Usage on the Pi:  ./flash.sh ~/marobo/marobo-uno.ino.hex
# The .hex comes from the Arduino IDE on the Mac: Sketch > Export Compiled Binary.
set -euo pipefail

HEX="${1:-}"
if [ -z "$HEX" ] || [ ! -f "$HEX" ]; then
  echo "Usage: $0 file.hex" >&2
  exit 1
fi

if ! command -v avrdude >/dev/null; then
  echo "Installing avrdude"
  sudo apt-get install -y -qq avrdude
fi

DEV="$(ls /dev/serial/by-id/*Arduino* 2>/dev/null | head -1 || true)"
[ -z "$DEV" ] && DEV="$(ls /dev/ttyACM* /dev/ttyUSB* 2>/dev/null | head -1 || true)"
if [ -z "$DEV" ]; then
  echo "No Uno found on USB." >&2
  exit 1
fi

echo "Stopping the bridge"
sudo systemctl stop marobo-bridge
trap 'echo "Starting the bridge"; sudo systemctl start marobo-bridge' EXIT

echo "Flashing $HEX to $DEV"
avrdude -p atmega328p -c arduino -P "$DEV" -b 115200 -D -U "flash:w:$HEX:i"
echo "Done."
