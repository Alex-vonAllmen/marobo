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
  /toys...      mission 7: her toys, their pictures, what he recognises
                (class ToyDoor below; the page is toys.html on the bridge)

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

Local network only. Frames and face positions exist only in memory. The one
thing that is saved are the pictures she takes in the teach game: the square in
the middle, while she holds the camera button (toys.py). Only one program can use the camera. Stop the service
before running this by hand: sudo systemctl stop marobo-eye
MIT licence, see LICENSE in the repository.
"""
import argparse
import io
import json
import logging
import os
import re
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


class ToyDoor:
    """The addresses under /toys. The bridge passes them on to the page toys.html.

        GET    /toys                        her toys and the numbers of their pictures
        POST   /toys                        a new toy                     -> {"id": "t3"}
        PUT    /toys/t3                     {"name": "Hase"}
        DELETE /toys/t3                     forget the toy and its pictures
        POST   /toys/t3/pictures            take a picture now            -> {"picture": 4}
        DELETE /toys/t3/pictures/4          forget one picture
        GET    /toys/t3/4.jpg               the picture
        GET    /toys/look                   what is this?                 -> {"toy", "name", "sure", ...}
        GET    /toys/guesses                the same as a stream of events
    Everything that changes something needs the header X-MaRobo, which a website from
    elsewhere cannot send.
    """

    def __init__(self, toys, watch, take_picture):
        self.toys = toys
        self.watch = watch
        self.take_picture = take_picture

    def handle(self, method, path, body):
        """Returns (status, content type, bytes), or "guesses" for the stream."""
        parts = path.strip("/").split("/")[1:]
        toys = self.toys
        try:
            if method == "GET":
                if not parts:
                    return self.json(toys.state())
                if parts == ["look"]:
                    return self.json(self.watch.look())
                if parts == ["guesses"]:
                    return "guesses"
                if len(parts) == 2 and re.fullmatch(r"\d{1,3}\.jpg", parts[1]):
                    with open(toys.path(parts[0], parts[1][:-4]), "rb") as f:
                        return 200, "image/jpeg", f.read()
            elif method == "POST":
                if not parts:
                    return self.json({"id": toys.add_toy()})
                if len(parts) == 2 and parts[1] == "pictures":
                    return self.json({"picture": toys.add_picture(parts[0], self.take_picture())})
            elif method == "PUT" and len(parts) == 1:
                toys.rename(parts[0], json.loads(body or b"{}").get("name", ""))
                return self.json(toys.state())
            elif method == "DELETE":
                if len(parts) == 1:
                    toys.forget_toy(parts[0])
                    return self.json(toys.state())
                if len(parts) == 3 and parts[1] == "pictures" and parts[2].isdigit():
                    toys.forget_picture(parts[0], int(parts[2]))
                    return self.json(toys.state())
        except (KeyError, FileNotFoundError):
            pass
        except (ValueError, AttributeError) as e:
            return self.json({"error": str(e)}, 409)
        return self.json({"error": "not found"}, 404)

    @staticmethod
    def json(data, status=200):
        return status, "application/json", json.dumps(data).encode()


class Handler(server.BaseHTTPRequestHandler):
    frames = None
    watch = None
    toy_door = None
    pages = {}

    def do_POST(self):
        self.toy_request()

    do_PUT = do_DELETE = do_POST

    def toy_request(self):
        path = self.path.split("?", 1)[0]
        length = self.headers.get("Content-Length", "0")
        body = self.rfile.read(int(length)) if length.isdigit() and int(length) <= 10000 else b""
        if not re.match(r"/toys(/|$)", path) or self.toy_door is None:
            self.send_error(404 if self.toy_door else 503)
            return
        if self.command != "GET" and not self.headers.get("X-MaRobo"):
            self.send_error(403)
            return
        answer = self.toy_door.handle(self.command, path, body)
        if answer == "guesses":
            self.stream_events(self.toy_door.watch)
            return
        status, kind, data = answer
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store" if kind != "image/jpeg" else "private, max-age=3600")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/toys" or path.startswith("/toys/"):
            self.toy_request()
            return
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
        watch = self.watch
        if watch.finder is not None:
            self.stream_events(watch, watch.event["n"])
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            # No detector: say so once, then only keep the line open.
            self.wfile.write(b"data: " + json.dumps(watch.event).encode() + b"\n\n")
            self.wfile.flush()
            while True:
                time.sleep(10)
                self.wfile.write(b": still here\n\n")
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass  # listener gone

    def stream_events(self, watch, seen=0):
        """What a watcher finds, as a stream. The watcher works only while somebody listens."""
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            watch.listen(+1)
            try:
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


def make_toy_door(data_dir, take_picture):
    """The teach game, or None when it cannot run. The eye itself works without it."""
    try:
        from toys import Numbers, Toys, ToyWatch
        toys = Toys(data_dir, Numbers())
    except Exception as e:
        logging.warning("No teach game: %s", e)
        return None
    watch = ToyWatch(toys, take_picture)
    watch.start()
    logging.info("Teach game: %d toys", len(toys.toys))
    return ToyDoor(toys, watch, take_picture)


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
    parser.add_argument("--data", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data"),
                        help="folder for the pictures of her toys, default: ../data")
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

    def take_picture():
        from face_finder import to_bgr
        return to_bgr(cam.capture_array("main"), picture_format)

    Handler.frames = frames
    Handler.watch = watch
    Handler.toy_door = make_toy_door(os.path.abspath(args.data), take_picture)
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
