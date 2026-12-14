#!/usr/bin/env python3
"""MaRobo's eye: live camera picture in the browser, and the faces in it.

Runs on the Pi as the service marobo-eye (see install-eye.sh), or by hand:
    python3 ~/marobo/pi/eye_stream.py [--port 8000] [--no-mirror] [--rotate 180]
                                      [--detector auto|yunet|haar|off]
Open in any browser on the home network: http://marobo.local:8000

  /             mission 3: the picture with zoom, down to single squares
  /find         mission 4: hide and seek. A box follows her face, and she
                keeps a tally of the tricks that make him lose her
  /stream.mjpg  the picture itself, as a mirror image
  /faces        where the faces are, as a stream of events (see below)

Both pages have no text, so she can use them without reading. The pages are
in eye_pages/.

Face detection (face_finder.py, OpenCV) runs on the Pi and only while someone
listens on /faces: the hide-and-seek page, or the head when it follows her
(mission 5). Each event is one line of JSON:
    data: {"n": 41, "found": true, "detector": "yunet", "ms": 18, "fps": 11.8,
           "faces": [{"x": .41, "y": .22, "w": .17, "h": .30, "score": .93,
                      "points": [[x, y] * 5]}, ...]}
Positions are fractions of the picture as it is shown (mirrored), biggest face
first. "found" is the calm version: on after two pictures with a face, off
after half a second without one.

Local network only. Nothing is recorded or saved: frames and face positions
exist only in memory. Only one program can use the camera. Stop the service
before running this by hand: sudo systemctl stop marobo-eye
MIT licence, see LICENSE in the repository.
"""
import argparse
import io
import json
import logging
import os
import threading
import time
from http import server
from socketserver import ThreadingMixIn

from libcamera import Transform, controls
from picamera2 import Picamera2
from picamera2.encoders import JpegEncoder
from picamera2.outputs import FileOutput

SIZE = (1280, 720)
MAX_ZOOM = 16        # at 16x one camera pixel is about 15 to 20 screen pixels wide
FACES_PER_SECOND = 12
PAGES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "eye_pages")


def load_page(name):
    with open(os.path.join(PAGES, name), encoding="utf-8") as f:
        page = f.read()
    return (page.replace("__W__", str(SIZE[0])).replace("__H__", str(SIZE[1]))
            .replace("__MAX__", str(MAX_ZOOM)).encode())


class Frames(io.BufferedIOBase):
    """The newest JPEG from the camera, for the picture stream."""

    def __init__(self):
        self.frame = None
        self.condition = threading.Condition()

    def write(self, buf):
        with self.condition:
            self.frame = buf
            self.condition.notify_all()


class FaceWatch(threading.Thread):
    """Looks for faces in the camera picture while somebody listens on /faces."""

    def __init__(self, cam, finder, tracker, picture_format):
        super().__init__(daemon=True)
        self.cam = cam
        self.finder = finder
        self.tracker = tracker
        self.picture_format = picture_format
        self.condition = threading.Condition()
        self.event = {"n": 0, "found": False, "faces": [],
                      "detector": finder.kind if finder else None}
        self.listeners = 0

    def listen(self, change):
        with self.condition:
            self.listeners += change
            self.condition.notify_all()

    def wait_for_event(self, after, timeout):
        """The newest event once its number is above `after`, or None after `timeout` seconds."""
        with self.condition:
            if self.event["n"] <= after:
                self.condition.wait(timeout)
            return self.event if self.event["n"] > after else None

    def run(self):
        from face_finder import to_bgr
        gap = 1.0 / FACES_PER_SECOND
        last, fps = 0.0, 0.0
        while True:
            with self.condition:
                while self.listeners <= 0:
                    self.condition.wait()
            pause = last + gap - time.monotonic() - 0.035   # then the next picture is the one
            if pause > 0:
                time.sleep(pause)
            try:
                frame = self.cam.capture_array("main")   # waits for the next picture
                now = time.monotonic()
                start = time.perf_counter()
                faces = self.finder.find(to_bgr(frame, self.picture_format))
                ms = (time.perf_counter() - start) * 1000
            except Exception:
                logging.exception("face detection failed, trying again in 2 s")
                time.sleep(2)
                continue
            if last:
                fps = 0.8 * fps + 0.2 / (now - last) if fps else 1 / (now - last)
            last = now
            found = self.tracker.update(faces, now)
            with self.condition:
                self.event = {"n": self.event["n"] + 1, "found": found, "faces": faces,
                              "detector": self.finder.kind, "ms": round(ms), "fps": round(fps, 1)}
                self.condition.notify_all()


class Handler(server.BaseHTTPRequestHandler):
    frames = None
    watch = None
    pages = {}

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path in self.pages:
            page = self.pages[path]
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(page)))
            self.end_headers()
            self.wfile.write(page)
        elif path == "/stream.mjpg":
            self.stream_picture()
        elif path == "/faces":
            self.stream_faces()
        else:
            self.send_error(404)

    def stream_picture(self):
        self.send_response(200)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=FRAME")
        self.end_headers()
        frames = self.frames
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

    def stream_faces(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        watch = self.watch
        try:
            if watch.finder is None:
                # No detector: say so once, then only keep the line open.
                self.wfile.write(b"data: " + json.dumps(watch.event).encode() + b"\n\n")
                self.wfile.flush()
                while True:
                    time.sleep(10)
                    self.wfile.write(b": still here\n\n")
                    self.wfile.flush()
            watch.listen(+1)
            try:
                seen = watch.event["n"]
                while True:
                    event = watch.wait_for_event(seen, timeout=10)
                    if event is None:
                        self.wfile.write(b": still here\n\n")
                    else:
                        seen = event["n"]
                        self.wfile.write(b"data: " + json.dumps(event, separators=(",", ":")).encode() + b"\n\n")
                    self.wfile.flush()
            finally:
                watch.listen(-1)
        except (BrokenPipeError, ConnectionResetError):
            pass  # listener gone

    def log_message(self, fmt, *args):
        logging.info("%s %s", self.client_address[0], fmt % args)


class Server(ThreadingMixIn, server.HTTPServer):
    allow_reuse_address = True
    daemon_threads = True


def make_finder(kind):
    """The face finder, or None when it cannot run. The eye itself works without it."""
    if kind == "off":
        logging.info("Face detection is switched off (--detector off)")
        return None, None
    try:
        from face_finder import FaceFinder, FaceTracker
        finder = FaceFinder(kind)
    except ImportError as e:
        logging.warning("No face detection: %s. Run install-eye.sh again, it installs python3-opencv.", e)
        return None, None
    except Exception as e:
        logging.warning("No face detection: %s", e)
        return None, None
    logging.info("Face detection: %s", finder.kind)
    if finder.why_not_yunet:
        logging.warning("YuNet did not load, using the older detector instead: %s", finder.why_not_yunet)
    return finder, FaceTracker()


def main():
    parser = argparse.ArgumentParser(description="MaRobo's eye: live camera picture in the browser")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--no-mirror", action="store_true",
                        help="show the picture the way the camera sees it, not as a mirror image")
    parser.add_argument("--rotate", type=int, choices=(0, 180), default=0,
                        help="180 if the camera sits upside down in the eye")
    parser.add_argument("--detector", choices=("auto", "yunet", "haar", "off"), default="auto",
                        help="face detector for /find: yunet (default when its model file is there), "
                             "haar (older, easier to fool) or off")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    frames = Frames()

    mirror = not args.no_mirror  # a mirror image, like looking into a mirror
    upside_down = args.rotate == 180
    cam = Picamera2()
    cam.configure(cam.create_video_configuration(
        main={"size": SIZE},
        sensor={"output_size": (2304, 1296)},  # full field of view
        transform=Transform(hflip=mirror != upside_down, vflip=upside_down),
    ))
    cam.set_controls({"AfMode": controls.AfModeEnum.Continuous})
    picture_format = cam.camera_configuration()["main"]["format"]
    cam.start_recording(JpegEncoder(q=80), FileOutput(frames))

    finder, tracker = make_finder(args.detector)
    watch = FaceWatch(cam, finder, tracker, picture_format)
    if finder is not None:
        watch.start()

    Handler.frames = frames
    Handler.watch = watch
    zoom, find = load_page("zoom.html"), load_page("find.html")
    Handler.pages = {"/": zoom, "/index.html": zoom, "/find": find, "/find.html": find}

    try:
        logging.info("MaRobo's eye is open: http://marobo.local:%d", args.port)
        Server(("", args.port), Handler).serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        cam.stop_recording()
        logging.info("MaRobo's eye is closed")


if __name__ == "__main__":
    main()
