#!/usr/bin/env python3
"""Checks for brain.py:  python3 brain/tests/test_brain.py

whisper-server and Ollama are stand-ins that run inside this program, so nothing has to be
installed. try_models.py asks the real language models.
"""
import base64
import json
import os
import sys
import threading
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import brain  # noqa: E402

TOKEN = "t" * 32
CAN = [{"key": "schau:links", "hilfe": "dreht den Kopf nach links"},
       {"key": "arm:winken", "hilfe": "winkt"}, {"key": "stopp", "hilfe": "hält an"}]
WAV = b"RIFF" + b"\0" * 60


class Helper(BaseHTTPRequestHandler):
    """Both helpers in one: answers what the test put into `hears` and `thinks`."""
    hears, thinks, asked = "", {}, []

    def do_GET(self):
        self.answer({"models": [{"name": "m:1"}]})

    def do_POST(self):
        raw = self.rfile.read(int(self.headers["Content-Length"]))
        if self.path == "/inference":
            Helper.asked.append(raw)
            self.answer({"text": Helper.hears})
        else:
            Helper.asked.append(json.loads(raw))
            said = Helper.thinks if isinstance(Helper.thinks, str) else json.dumps(Helper.thinks)
            self.answer({"message": {"content": said}})

    def answer(self, data):
        body = json.dumps(data).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


def serve(handler):
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return "http://127.0.0.1:%d" % server.server_address[1]


class BrainChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        helper = serve(Helper)
        brain.Door.token = TOKEN
        brain.Door.brain = brain.Brain(helper, helper, "m:1", os.path.join(brain.HERE, "charakter.md"), "MaRobo")
        cls.url = serve(brain.Door)

    def setUp(self):
        Helper.hears, Helper.thinks, Helper.asked = "", {"aktionen": [], "antwort": "Hallo!"}, []

    def call(self, path, body=None, token=TOKEN):
        req = urllib.request.Request(self.url + path, headers={"Authorization": "Bearer " + token},
                                     data=json.dumps(body).encode() if body is not None else None)
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_the_door_needs_the_token(self):
        self.assertEqual(self.call("/health", token="wrong")[0], 401)
        self.assertEqual(self.call("/talk", {"text": "Hallo"}, token="")[0], 401)
        self.assertEqual(Helper.asked, [])
        status, state = self.call("/health")
        self.assertEqual((status, state["ok"], state["model"]), (200, True, "m:1"))

    def test_from_sound_to_action(self):
        Helper.hears = " Schau mal  nach links!\n"
        Helper.thinks = {"aktionen": ["schau:links"], "antwort": "Ich schaue."}
        status, a = self.call("/talk", {"audio": base64.b64encode(WAV).decode(), "kann": CAN,
                                        "wissen": ["Das Kind hat ein Spielzeug: Hase."],
                                        "verlauf": [{"kind": "Hallo", "marobo": "Hoi!"}]})
        self.assertEqual(status, 200)
        self.assertEqual((a["gehoert"], a["antwort"], a["aktionen"]),
                         ("Schau mal nach links!", "Ich schaue.", ["schau:links"]))
        self.assertIn(WAV, Helper.asked[0])
        asked = Helper.asked[1]
        self.assertEqual(asked["format"]["properties"]["aktionen"]["items"]["enum"], [c["key"] for c in CAN])
        self.assertFalse(asked["think"])
        self.assertIn("Hase", asked["messages"][0]["content"])
        self.assertEqual([m["role"] for m in asked["messages"]], ["system", "user", "assistant", "user"])

    def test_an_action_that_is_not_on_the_list_is_dropped(self):
        Helper.thinks = {"aktionen": ["fahre:schnell", "arm:winken", "arm:winken"], "antwort": "Ja."}
        self.assertEqual(self.call("/talk", {"text": "Wink mal", "kann": CAN})[1]["aktionen"], ["arm:winken"])

    def test_stop_does_not_wait_for_the_model(self):
        for words in ("Stopp!", "Halt", "MaRobo stop", "Hör auf!", "Hör uf"):
            a = self.call("/talk", {"text": words, "kann": CAN})[1]
            self.assertEqual((a["aktionen"], a["antwort"]), (["stopp"], ""), words)
        self.assertEqual(Helper.asked, [])
        a = self.call("/talk", {"text": "Warum halten die Autos an der Ampel?", "kann": CAN})[1]
        self.assertEqual(a["aktionen"], [])

    def test_silence_is_not_a_sentence(self):
        for ghost in ("", " .", "Untertitel der Amara.org-Community", "[Musik]", "(Lachen)"):
            Helper.hears = ghost
            a = self.call("/talk", {"audio": base64.b64encode(WAV).decode(), "kann": CAN})[1]
            self.assertEqual((a["gehoert"], a["antwort"]), ("", ""), ghost)

    def test_only_words_that_can_be_spoken(self):
        self.assertEqual(brain.clean_answer("*winkt* Hallo! 😀 (lacht) Wie geht's dir?"), "Hallo! Wie geht's dir?")
        long = brain.clean_answer("Das ist ein Satz. " * 40)
        self.assertLessEqual(len(long), brain.MAX_ANSWER)
        self.assertTrue(long.endswith("."))

    def test_bad_requests_and_a_confused_model(self):
        self.assertEqual(self.call("/talk", {"audio": "???"})[0], 400)
        self.assertEqual(self.call("/talk", {"audio": base64.b64encode(b"no wav").decode()})[0], 400)
        self.assertEqual(self.call("/talk", {"text": "Hallo", "kann": ["x"]})[0], 400)
        self.assertEqual(self.call("/nowhere", {"text": "x"})[0], 404)
        Helper.thinks = '{"aktionen": ["schau'
        self.assertEqual(self.call("/talk", {"text": "Hallo", "kann": CAN}), (503, {"fehler": "modell"}))


if __name__ == "__main__":
    unittest.main()
