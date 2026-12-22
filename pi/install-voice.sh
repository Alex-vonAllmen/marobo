#!/usr/bin/env bash
# Gives MaRobo his mouth: switches on the I2S amplifier, installs Piper and a German voice.
# Run on the Pi, from this folder, after install.sh:  ./install-voice.sh
# Safe to run again. Piper goes into its own folder, ~/marobo/voice-env, about 300 MB.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
ENV_DIR="$HERE/../voice-env"
CONFIG=/boot/firmware/config.txt
OVERLAY="dtoverlay=max98357a,no-sdmode"     # no-sdmode: the SD pin of our amplifier is not wired to the Pi
BASE="https://huggingface.co/rhasspy/piper-voices/resolve/main/de/de_DE/thorsten/medium/de_DE-thorsten-medium.onnx"
SHA_VOICE="fd270eb3d1ebf91d763f8a0f949b1b1bebdfefaea18c3aaf8577dd34536e064f"
SHA_JSON="e5bb7410dcbbcc0be6f4544f6bc66612b315ab5cb3099ec44bb46d860bc7cca9"
REBOOT=0

echo "1/4  Amplifier on the I2S pins"
if ! grep -qE '^dtoverlay=max98357a' "$CONFIG"; then
  printf '\n# MaRobo: MAX98357A amplifier, BCLK GPIO 18, LRC GPIO 19, DIN GPIO 21\n%s\n' "$OVERLAY" | sudo tee -a "$CONFIG" >/dev/null
  REBOOT=1
fi

echo "2/4  Piper"
sudo apt-get install -y -qq python3-venv alsa-utils
[ -x "$ENV_DIR/bin/python3" ] || python3 -m venv "$ENV_DIR"
"$ENV_DIR/bin/pip" install --quiet --upgrade "piper-tts>=1.5,<2"

echo "3/4  The voice: thorsten, German, CC0"
fetch() {   # address, file, checksum
  if ! echo "$3  $2" | sha256sum -c --quiet - 2>/dev/null; then
    curl -fL --progress-bar -o "$2.new" "$1"
    echo "$3  $2.new" | sha256sum -c --quiet - || { rm -f "$2.new"; echo "Wrong checksum for $1. Not using it." >&2; exit 1; }
    mv "$2.new" "$2"
  fi
}
fetch "$BASE" "$ENV_DIR/voice.onnx" "$SHA_VOICE"
fetch "$BASE.json" "$ENV_DIR/voice.onnx.json" "$SHA_JSON"

echo "4/4  Check"
SIZE="$(echo '{"id": 1, "text": "Hallo, ich bin MaRobo."}' | "$ENV_DIR/bin/python3" "$HERE/say_worker.py" "$ENV_DIR/voice.onnx" 2>/dev/null | wc -c)"
[ "$SIZE" -gt 10000 ] || { echo "Piper made no sound. Try: $ENV_DIR/bin/python3 $HERE/say_worker.py $ENV_DIR/voice.onnx" >&2; exit 1; }
python3 "$HERE/sound.py" | head -2
if [ "$REBOOT" = 1 ]; then
  echo "Voice installed. The amplifier needs one restart:  sudo reboot"
else
  sudo systemctl restart marobo-bridge
  echo "Voice installed. Try it: http://$(hostname).local:8080/voice.html"
fi
