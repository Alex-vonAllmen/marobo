#!/usr/bin/env python3
"""MaRobo's voice: turns German text into sound with Piper, on the Pi.

Piper lives in its own Python environment (~/marobo/voice-env, made by install-voice.sh),
so this runs as a second program that voice.py starts and talks to. It loads the voice
once, about a second, and then answers quickly.

    in:   one line of JSON per text    {"id": 1, "text": "Hallo!"}
    out:  one line of JSON             {"id": 1, "bytes": 51244}   then that many bytes of WAV
          or                           {"id": 1, "error": "..."}

--pitch 1.18 makes the voice higher, like a small robot: it is computed slower and played
faster, so the speed stays the same. 1.0 is the voice as recorded.

MIT licence, written from scratch for this project. Piper is GPL-3.0 and is installed on
the Pi, not copied into this repository. The voice "thorsten" is CC0.
"""
import argparse
import io
import json
import sys
import wave

try:
    from piper_tts import PiperVoice, SynthesisConfig
except ImportError:                       # Piper before 1.9
    from piper import PiperVoice, SynthesisConfig


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('voice', help='the .onnx file; its .onnx.json lies next to it')
    ap.add_argument('--pitch', type=float, default=1.18)
    ap.add_argument('--slow', type=float, default=1.08, help='1.0 is normal speed, higher is slower')
    args = ap.parse_args()
    pitch = min(1.6, max(0.7, args.pitch))
    voice = PiperVoice.load(args.voice)
    config = SynthesisConfig(length_scale=pitch * args.slow)
    out = sys.stdout.buffer
    out.write(b'{"ready": true}\n')
    out.flush()
    for line in sys.stdin:
        ask = {}
        try:
            ask = json.loads(line)
            sound, rate = bytearray(), 22050
            for chunk in voice.synthesize(ask['text'], config):
                sound.extend(chunk.audio_int16_bytes)
                rate = chunk.sample_rate
            wav = io.BytesIO()
            with wave.open(wav, 'wb') as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(int(rate * pitch))
                w.writeframes(bytes(sound))
            data = wav.getvalue()
            out.write(json.dumps({'id': ask.get('id'), 'bytes': len(data)}).encode() + b'\n' + data)
        except Exception as e:
            out.write(json.dumps({'id': ask.get('id') if isinstance(ask, dict) else None,
                                  'error': str(e)[:200]}).encode() + b'\n')
        out.flush()


if __name__ == '__main__':
    main()
