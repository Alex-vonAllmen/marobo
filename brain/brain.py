#!/usr/bin/env python3
"""MaRobo's brain: understands German speech and answers. Runs on the Mac mini at home.

    MaRobo (the Pi)  --sound, home network-->  brain.py on the Mac mini
                                                  |-- whisper-server   speech to text
                                                  '-- Ollama           language model
                     <--what to say, what to do--

Both helpers listen on the Mac mini only (127.0.0.1). brain.py is the one door from
the home network, and it opens only with the token from ~/.marobo/token.

Nothing leaves the house. Nothing is kept: sound, text and answers exist in memory
only, and the log shows times and lengths, never what was said (except with --verbose).

What the model may do is decided on the Pi. With every question the Pi sends a list of
things MaRobo can do right now ("schau:links", "gesicht:froh"). The model can only pick
from that list, because Ollama is given the list as a grammar. It cannot invent a move,
a speed or a duration.

    POST /talk   {"audio": base64 WAV | "text": "...", "kann": [{"key", "hilfe"}],
                  "wissen": ["..."], "verlauf": [{"kind": "...", "marobo": "..."}]}
             ->  {"gehoert": "...", "antwort": "...", "aktionen": ["..."], "ms": {...}}
    POST /hear   {"audio": base64 WAV}  ->  {"gehoert": "..."}
    GET  /health ->  {"ok": true, "whisper": true, "ollama": true, "model": "..."}
    All with the header  Authorization: Bearer <token>

Who he is stands in charakter.md. It is read again for every question, so a change there
works at once. The rules below (REGELN) are fixed on purpose.

Only the Python that comes with the Mac is needed. MIT licence, written from scratch for
this project.
"""
import argparse
import base64
import binascii
import hmac
import json
import logging
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
log = logging.getLogger("marobo-brain")

MAX_BODY = 3_000_000        # about 60 seconds of speech at 16 kHz
MAX_ANSWER = 220            # characters; longer answers are cut at the end of a sentence
MAX_ACTIONS = 3
HEAR_SECONDS, THINK_SECONDS = 30, 60      # patience with the two helpers

REGELN = """Du sprichst mit einem Kind im Kindergartenalter. Es kann noch nicht lesen.
Regeln, die immer gelten:
- Antworte auf Deutsch, mit einem oder zwei kurzen, einfachen Sätzen. Keine Listen, keine Sonderzeichen, keine Emojis.
- Schreibe nie Handlungen in Sternchen oder Klammern. Was du tust, gehört in "aktionen".
- Wähle in "aktionen" nur, was das Kind möchte oder was gut zu deiner Antwort passt. Oft ist die Liste leer.
- Behaupte nie, dass du etwas getan hast oder kannst, das nicht in deiner Liste steht.
- Wenn du etwas nicht weisst oder nicht verstanden hast, sag das und frag nach.
- Du bist ein Roboter und kein Mensch. Wenn das Kind danach fragt, sag das ehrlich.
- Frag nie nach Namen, Adresse oder Geheimnissen. Wenn das Kind von einem Geheimnis erzählt, sag, dass es Mama und Papa immer alles erzählen darf.
- Tut dem Kind etwas weh, hat es Angst, oder geht es um Feuer, Strom oder Medizin: tröste es kurz und sag: Hol bitte Mama oder Papa.
- Nichts Gruseliges, nichts Brutales, keine Schimpfwörter.
- Das Gesagte kommt von einer Spracherkennung und kann Fehler oder Schweizerdeutsch enthalten. Rate freundlich, was gemeint ist."""

# "Stopp!" has to work even when the model is slow, wrong or not running.
STOP = re.compile(r"\b(stop+|halt|anhalten|aufhören|hör auf|hör uf|höre auf)\b", re.IGNORECASE)

# What Whisper writes when there was no speech: leftovers from the subtitles it learned from.
GHOSTS = re.compile(r"(untertitel|amara\.org|vielen dank für's zuschauen|vielen dank fürs zuschauen|"
                    r"copyright|swr|zdf|^\W*$|^\s*\(.*\)\s*$|^\s*\[.*\]\s*$|^\s*\*.*\*\s*$)", re.IGNORECASE)


class Trouble(Exception):
    """Something the Pi should tell the family about, in one word."""


def post(url, data, content_type, timeout):
    req = urllib.request.Request(url, data=data, headers={"Content-Type": content_type})
    with urllib.request.urlopen(req, timeout=timeout) as answer:
        return json.loads(answer.read().decode("utf-8"))


def clean_answer(text):
    """Only words that can be spoken, and not too many of them."""
    text = re.sub(r"\*[^*]{0,80}\*|\([^)]{0,80}\)|\[[^\]]{0,80}\]", " ", str(text))
    text = re.sub(r"[^\w\s.,!?;:'’\-–äöüÄÖÜß]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"\s+([.,!?;:])", r"\1", text)
    if text and text[-1].isalnum():
        text += "."                          # Piper lets the voice fall at a full stop
    if len(text) <= MAX_ANSWER:
        return text
    cut = max(text.rfind(c, 0, MAX_ANSWER) for c in ".!?")
    return text[:cut + 1] if cut > 40 else text[:MAX_ANSWER].rsplit(" ", 1)[0] + "."


class Brain:
    def __init__(self, whisper, ollama, model, character, hint=""):
        self.whisper = whisper.rstrip("/")
        self.ollama = ollama.rstrip("/")
        self.model = model
        self.character = character
        self.hint = hint                       # words Whisper should expect, like MaRobo
        self.model_lock = threading.Lock()     # one question at a time

    # ---- speech to text

    def hear(self, wav):
        if wav[:4] != b"RIFF":
            raise ValueError("audio must be a WAV file")
        edge = "marobo-%d" % time.time_ns()
        fields = {"response_format": "json", "language": "de", "temperature": "0.0", "prompt": self.hint}
        body = b"".join(b'--%s\r\nContent-Disposition: form-data; name="%s"\r\n\r\n%s\r\n'
                        % (edge.encode(), k.encode(), v.encode("utf-8")) for k, v in fields.items() if v)
        body += (b'--%s\r\nContent-Disposition: form-data; name="file"; filename="a.wav"\r\n'
                 b"Content-Type: audio/wav\r\n\r\n" % edge.encode()) + wav + b"\r\n--%s--\r\n" % edge.encode()
        try:
            answer = post(self.whisper + "/inference", body, "multipart/form-data; boundary=" + edge, HEAR_SECONDS)
        except (urllib.error.URLError, OSError, ValueError) as e:
            log.warning("whisper-server: %s", e)
            raise Trouble("whisper")
        text = re.sub(r"\s+", " ", str(answer.get("text", ""))).strip()
        return "" if GHOSTS.search(text) else text

    # ---- the language model

    def character_text(self):
        try:
            with open(self.character, encoding="utf-8") as f:
                return f.read().strip()
        except OSError as e:
            log.warning("cannot read %s: %s", self.character, e)
            return "Du bist MaRobo, ein kleiner, freundlicher Roboter."

    def messages(self, text, can, facts, history):
        listing = "\n".join("- %s: %s" % (c["key"], c["hilfe"]) for c in can) or "- (im Moment nichts)"
        system = "%s\n\n%s\n\nDas kannst du im Moment tun (Eintrag: Bedeutung):\n%s" % (
            self.character_text(), REGELN, listing)
        if facts:
            system += "\n\nDas weisst du:\n" + "\n".join("- " + f for f in facts)
        out = [{"role": "system", "content": system}]
        for turn in history:
            out.append({"role": "user", "content": turn["kind"]})
            out.append({"role": "assistant",
                        "content": json.dumps({"aktionen": turn.get("aktionen", []), "antwort": turn["marobo"]},
                                              ensure_ascii=False)})
        out.append({"role": "user", "content": text})
        return out

    def think(self, text, can, facts, history):
        keys = [c["key"] for c in can]
        actions = {"type": "array", "maxItems": MAX_ACTIONS if keys else 0,
                   "items": {"type": "string", "enum": keys} if keys else {"type": "string"}}
        body = {
            "model": self.model, "stream": False, "think": False, "keep_alive": "2h",
            "messages": self.messages(text, can, facts, history),
            "format": {"type": "object", "properties": {"aktionen": actions, "antwort": {"type": "string"}},
                       "required": ["aktionen", "antwort"]},
            "options": {"temperature": 0.4, "num_predict": 200, "num_ctx": 4096},
        }
        try:
            with self.model_lock:
                answer = post(self.ollama + "/api/chat", json.dumps(body).encode("utf-8"), "application/json", THINK_SECONDS)
            said = json.loads(answer["message"]["content"])
        except (urllib.error.URLError, OSError) as e:
            log.warning("Ollama: %s", e)
            raise Trouble("ollama")
        except (ValueError, KeyError, TypeError) as e:
            log.warning("the model's answer was cut off or not readable: %s", e)
            raise Trouble("modell")
        picked = []
        for key in said.get("aktionen") or []:
            if key in keys and key not in picked:     # the grammar guarantees it; checked all the same
                picked.append(key)
        return clean_answer(said.get("antwort", "")), picked[:MAX_ACTIONS]

    # ---- one question from the Pi

    def talk(self, ask):
        ms = {}
        text = ask.get("text")
        if text is None:
            start = time.monotonic()
            text = self.hear(decode_audio(ask))
            ms["hoeren"] = round((time.monotonic() - start) * 1000)
        text = str(text).strip()[:500]
        if not text:
            return {"gehoert": "", "antwort": "", "aktionen": [], "ms": ms}
        can = [{"key": str(c["key"])[:60], "hilfe": str(c.get("hilfe", ""))[:120]} for c in ask.get("kann", [])][:80]
        if STOP.search(text) and len(text.split()) <= 5:
            stop = ["stopp"] if any(c["key"] == "stopp" for c in can) else []
            return {"gehoert": text, "antwort": "", "aktionen": stop, "ms": ms}
        facts = [str(f)[:200] for f in ask.get("wissen", [])][:20]
        history = [t for t in ask.get("verlauf", []) if isinstance(t, dict) and "kind" in t and "marobo" in t][-6:]
        start = time.monotonic()
        answer, actions = self.think(text, can, facts, history)
        ms["denken"] = round((time.monotonic() - start) * 1000)
        return {"gehoert": text, "antwort": answer, "aktionen": actions, "ms": ms}

    # ---- is everything there?

    def health(self, wake=False):
        state = {"ok": False, "whisper": False, "ollama": False, "model": self.model}
        try:
            urllib.request.urlopen(self.whisper + "/", timeout=3).close()
            state["whisper"] = True
        except urllib.error.HTTPError:
            state["whisper"] = True              # it answers, that is enough
        except (urllib.error.URLError, OSError):
            pass
        try:
            with urllib.request.urlopen(self.ollama + "/api/tags", timeout=3) as answer:
                names = [m.get("name", "") for m in json.loads(answer.read().decode("utf-8")).get("models", [])]
            state["ollama"] = self.model in names or self.model + ":latest" in names
            if not state["ollama"]:
                state["fehlt"] = "ollama pull " + self.model
        except (urllib.error.URLError, OSError, ValueError):
            pass
        state["ok"] = state["whisper"] and state["ollama"]
        if wake and state["ollama"]:
            threading.Thread(target=self.wake, daemon=True).start()
        return state

    def wake(self):
        """Loads the model into memory, so the first answer is not the slow one."""
        try:
            post(self.ollama + "/api/generate", json.dumps({"model": self.model, "keep_alive": "2h"}).encode(),
                 "application/json", 120)
        except (urllib.error.URLError, OSError, ValueError) as e:
            log.warning("cannot load %s: %s", self.model, e)


def decode_audio(ask):
    try:
        return base64.b64decode(ask["audio"], validate=True)
    except (KeyError, TypeError, binascii.Error):
        raise ValueError("no sound in the request")


class Door(BaseHTTPRequestHandler):
    brain = None
    token = ""
    verbose = False
    protocol_version = "HTTP/1.1"
    timeout = 30

    def reply(self, status, data):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def allowed(self):
        sent = self.headers.get("Authorization", "")
        if hmac.compare_digest(sent.encode("utf-8"), ("Bearer " + self.token).encode("utf-8")):
            return True
        self.close_connection = True
        self.reply(401, {"fehler": "token"})
        return False

    def do_GET(self):
        if not self.allowed():
            return
        path = self.path.split("?", 1)[0]
        if path == "/health":
            self.reply(200, self.brain.health(wake="wake" in self.path))
        else:
            self.reply(404, {"fehler": "adresse"})

    def do_POST(self):
        if not self.allowed():
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            size = 0
        if not 0 < size <= MAX_BODY:
            self.close_connection = True
            self.reply(413, {"fehler": "groesse"})
            return
        raw = self.rfile.read(size)
        try:
            ask = json.loads(raw.decode("utf-8"))
            if not isinstance(ask, dict):
                raise ValueError("expected an object")
            if self.path == "/talk":
                answer = self.brain.talk(ask)
            elif self.path == "/hear":
                answer = {"gehoert": self.brain.hear(decode_audio(ask))}
            else:
                self.reply(404, {"fehler": "adresse"})
                return
        except Trouble as e:
            self.reply(503, {"fehler": str(e)})
            return
        except (ValueError, KeyError, TypeError, AttributeError) as e:
            self.reply(400, {"fehler": "anfrage", "warum": str(e)[:200]})
            return
        if self.verbose:
            log.info("heard: %r  answer: %r  actions: %s", answer.get("gehoert"), answer.get("antwort"),
                     answer.get("aktionen"))
        log.info("%s  heard %d characters, said %d, %d actions, %s", self.path, len(answer.get("gehoert", "")),
                 len(answer.get("antwort", "")), len(answer.get("aktionen", [])), answer.get("ms", {}))
        self.reply(200, answer)

    def log_message(self, fmt, *args):
        pass


def read_token(path):
    try:
        with open(path, encoding="ascii") as f:
            token = f.read().strip()
    except OSError as e:
        raise SystemExit("cannot read the token: %s. Run brain/install.sh first." % e)
    if len(token) < 20:
        raise SystemExit("the token in %s is too short" % path)
    return token


def main():
    ap = argparse.ArgumentParser(description="MaRobo's brain: speech to text and a language model, at home")
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=8090)
    ap.add_argument("--whisper", default="http://127.0.0.1:8178")
    ap.add_argument("--ollama", default="http://127.0.0.1:11434")
    ap.add_argument("--model", default="gemma4:e4b", help="any model that Ollama has")
    ap.add_argument("--character", default=os.path.join(HERE, "charakter.md"))
    ap.add_argument("--token-file", default=os.path.expanduser("~/.marobo/token"))
    ap.add_argument("--hint", default="Ein Kind spricht mit seinem Roboter MaRobo.",
                    help="tells Whisper what to expect, so it writes MaRobo and not Marokko")
    ap.add_argument("--verbose", action="store_true", help="log what was said. Only for finding a mistake")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", stream=sys.stdout)

    Door.token = read_token(args.token_file)
    Door.verbose = args.verbose
    Door.brain = Brain(args.whisper, args.ollama, args.model, args.character, args.hint)
    server = ThreadingHTTPServer((args.host, args.port), Door)
    server.daemon_threads = True
    log.info("MaRobo's brain listens on port %d, model %s", args.port, args.model)
    log.info("health: %s", Door.brain.health())
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
