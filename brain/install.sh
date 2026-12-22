#!/usr/bin/env bash
# Sets up MaRobo's brain on the Mac mini: speech to text (whisper.cpp), a language model
# (Ollama) and brain.py, the one door the robot uses. Run it on the Mac mini, not with sudo:
#     ./brain/install.sh
#     ./brain/install.sh --model gemma4:e2b      choose the language model yourself
#     ./brain/install.sh --remove                stops and removes the two services
# Safe to run again. What it puts where:
#     ~/.marobo/token         the password the robot shows at the door, made here once
#     ~/.marobo/models/       the Whisper model, 574 MB
#     ~/.marobo/log/          times and lengths, never what was said
#     ~/Library/LaunchAgents/co.vonallmen.marobo.{whisper,brain}.plist   start at login
# Ollama itself is not touched: it stays reachable from this Mac only.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
HOME_DIR="$HOME/.marobo"
AGENTS="$HOME/Library/LaunchAgents"
WHISPER_MODEL="ggml-large-v3-turbo-q5_0.bin"
WHISPER_URL="https://huggingface.co/ggerganov/whisper.cpp/resolve/main/$WHISPER_MODEL"
WHISPER_SHA="394221709cd5ad1f40c46e6031ca61bce88931e6e088c188294c6d5a55ffa7e2"
WHISPER_PORT=8178
BRAIN_PORT=8090
MODEL=""

[ "$(uname)" = "Darwin" ] || { echo "This script is for the Mac mini." >&2; exit 1; }
[ "$(id -u)" -ne 0 ] || { echo "Please run it without sudo." >&2; exit 1; }

stop_agent() { launchctl bootout "gui/$(id -u)/$1" 2>/dev/null || true; }

while [ $# -gt 0 ]; do
  case "$1" in
    --model) MODEL="${2:?--model needs a name}"; shift 2 ;;
    --remove)
      for n in whisper brain; do
        stop_agent "co.vonallmen.marobo.$n"; rm -f "$AGENTS/co.vonallmen.marobo.$n.plist"
      done
      echo "Services removed. ~/.marobo (token, Whisper model, log) and the Ollama models are still there."
      exit 0 ;;
    *) echo "unknown option $1" >&2; exit 1 ;;
  esac
done

echo "1/5  Programs"
command -v brew >/dev/null || { echo "Homebrew is missing: https://brew.sh" >&2; exit 1; }
command -v whisper-server >/dev/null || brew install whisper-cpp
command -v ollama >/dev/null || [ -x /Applications/Ollama.app/Contents/Resources/ollama ] || {
  echo "Ollama is missing. Install it from https://ollama.com or with: brew install ollama && brew services start ollama" >&2; exit 1; }
OLLAMA="$(command -v ollama || echo /Applications/Ollama.app/Contents/Resources/ollama)"
WHISPER="$(command -v whisper-server)"
PYTHON="$(command -v python3)"
"$PYTHON" -c 'import sys; sys.exit(sys.version_info < (3, 8))' || { echo "python3 is too old" >&2; exit 1; }
curl -fsS -m 5 http://127.0.0.1:11434/api/tags >/dev/null || { echo "Ollama does not run. Start it, then run this again." >&2; exit 1; }

echo "2/5  Speech to text model"
mkdir -p "$HOME_DIR/models" "$HOME_DIR/log" "$AGENTS"
chmod 700 "$HOME_DIR"
have_model() { [ -f "$HOME_DIR/models/$WHISPER_MODEL" ] && echo "$WHISPER_SHA  $HOME_DIR/models/$WHISPER_MODEL" | shasum -a 256 -c - >/dev/null 2>&1; }
if ! have_model; then
  curl -fL --progress-bar -o "$HOME_DIR/models/$WHISPER_MODEL" "$WHISPER_URL"
  have_model || { echo "The Whisper model does not match its checksum. Not using it." >&2; rm -f "$HOME_DIR/models/$WHISPER_MODEL"; exit 1; }
fi

echo "3/5  Language model"
GB=$(( $(sysctl -n hw.memsize) / 1073741824 ))
if [ -z "$MODEL" ]; then
  # The Mac mini has other work too, so the choice leaves room.
  if [ "$GB" -ge 24 ]; then MODEL="gemma4:e4b"; else MODEL="gemma4:e2b"; fi
fi
echo "     This Mac has $GB GB of memory. Using $MODEL."
"$OLLAMA" pull "$MODEL"

echo "4/5  Token"
if [ ! -s "$HOME_DIR/token" ]; then
  (umask 077; "$PYTHON" -c 'import secrets; print(secrets.token_urlsafe(32))' > "$HOME_DIR/token")
fi
chmod 600 "$HOME_DIR/token"

echo "5/5  Services"
agent() {   # name, then the command line
  local name="$1"; shift
  local plist="$AGENTS/co.vonallmen.marobo.$name.plist"
  {
    echo '<?xml version="1.0" encoding="UTF-8"?>'
    echo '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">'
    echo '<plist version="1.0"><dict>'
    echo "<key>Label</key><string>co.vonallmen.marobo.$name</string>"
    echo '<key>ProgramArguments</key><array>'
    for a in "$@"; do printf '<string>%s</string>\n' "$(printf '%s' "$a" | sed 's/&/\&amp;/g; s/</\&lt;/g; s/>/\&gt;/g')"; done
    echo '</array>'
    echo '<key>RunAtLoad</key><true/><key>KeepAlive</key><true/><key>ThrottleInterval</key><integer>10</integer>'
    echo "<key>StandardOutPath</key><string>$HOME_DIR/log/$name.log</string>"
    echo "<key>StandardErrorPath</key><string>$HOME_DIR/log/$name.log</string>"
    echo '</dict></plist>'
  } > "$plist"
  plutil -lint -s "$plist"
  stop_agent "co.vonallmen.marobo.$name"
  for _ in 1 2 3 4 5; do launchctl bootstrap "gui/$(id -u)" "$plist" 2>/dev/null && return 0; sleep 1; done
  launchctl bootstrap "gui/$(id -u)" "$plist"
}
agent whisper "$WHISPER" --model "$HOME_DIR/models/$WHISPER_MODEL" --host 127.0.0.1 --port "$WHISPER_PORT" \
  --language de --no-timestamps --suppress-nst
agent brain "$PYTHON" -u "$HERE/brain.py" --port "$BRAIN_PORT" --whisper "http://127.0.0.1:$WHISPER_PORT" --model "$MODEL"

echo "Waiting for both to start"
for _ in $(seq 1 30); do
  HEALTH="$(curl -fsS -m 5 -H "Authorization: Bearer $(cat "$HOME_DIR/token")" "http://127.0.0.1:$BRAIN_PORT/health?wake" 2>/dev/null || true)"
  case "$HEALTH" in *'"ok": true'*) break ;; esac
  sleep 2
done
case "$HEALTH" in
  *'"ok": true'*) echo "Running: $HEALTH" ;;
  *) echo "Not ready: ${HEALTH:-no answer}. See $HOME_DIR/log/" >&2; exit 1 ;;
esac
NAME="$(scutil --get LocalHostName 2>/dev/null || hostname -s)"
cat <<TXT

If macOS asks whether python3 may accept incoming connections, say yes: that is the robot.

Now tell the Pi where the brain is. From this Mac, in one line:

  printf '{"url": "http://$NAME.local:$BRAIN_PORT", "token": "%s"}' "\$(cat ~/.marobo/token)" | ssh marobo 'umask 077; cat > ~/marobo/data/brain.json'

If this Mac has no SSH access to the Pi, copy the token by hand. Keep it out of the repository.
TXT
