#!/usr/bin/env python3
"""MaRobo's eye: live camera picture in the browser (mission 3).

Run on the Pi:  python3 ~/eye_stream.py
Open on the Mac: http://marobo.local:8000

Local network only. Nothing is recorded or saved; frames exist only in memory.
MIT licence, see LICENSE in the repository.
"""
import io
import logging
from http import server
from socketserver import ThreadingMixIn
from threading import Condition

from libcamera import Transform, controls
from picamera2 import Picamera2
from picamera2.encoders import JpegEncoder
from picamera2.outputs import FileOutput

PORT = 8000
SIZE = (1280, 720)
MIRROR = True  # show her a mirror image, like looking into a mirror

PAGE = b"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>MaRobo's eye</title>
<style>
html,body{margin:0;height:100%;background:#1a1a1a}
img{display:block;width:100%;height:100%;object-fit:contain}
</style></head>
<body><img src="/stream.mjpg" alt="MaRobo's eye"></body></html>
"""


class Frames(io.BufferedIOBase):
    def __init__(self):
        self.frame = None
        self.condition = Condition()

    def write(self, buf):
        with self.condition:
            self.frame = buf
            self.condition.notify_all()


class Handler(server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path in ("/", "/index.html"):
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(PAGE)))
            self.end_headers()
            self.wfile.write(PAGE)
        elif self.path == "/stream.mjpg":
            self.send_response(200)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=FRAME")
            self.end_headers()
            try:
                while True:
                    with frames.condition:
                        frames.condition.wait()
                        frame = frames.frame
                    self.wfile.write(b"--FRAME\r\n")
                    self.send_header("Content-Type", "image/jpeg")
                    self.send_header("Content-Length", str(len(frame)))
                    self.end_headers()
                    self.wfile.write(frame)
                    self.wfile.write(b"\r\n")
            except (BrokenPipeError, ConnectionResetError):
                pass  # browser tab closed
        else:
            self.send_error(404)

    def log_message(self, fmt, *args):
        logging.info("%s %s", self.client_address[0], fmt % args)


class Server(ThreadingMixIn, server.HTTPServer):
    allow_reuse_address = True
    daemon_threads = True


logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
frames = Frames()

cam = Picamera2()
cam.configure(cam.create_video_configuration(
    main={"size": SIZE},
    sensor={"output_size": (2304, 1296)},  # full field of view
    transform=Transform(hflip=MIRROR),
))
cam.set_controls({"AfMode": controls.AfModeEnum.Continuous})
cam.start_recording(JpegEncoder(q=80), FileOutput(frames))

try:
    logging.info("MaRobo's eye is open: http://marobo.local:%d", PORT)
    Server(("", PORT), Handler).serve_forever()
except KeyboardInterrupt:
    pass
finally:
    cam.stop_recording()
    logging.info("MaRobo's eye is closed")
