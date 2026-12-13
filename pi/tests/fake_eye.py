#!/usr/bin/env python3
"""Runs eye_stream.py without a Pi or a camera, for trying the pages on a laptop.

    pip install opencv-python
    python3 pi/tests/fake_eye.py photo-with-a-face.jpg [--port 8000] [eye_stream options]
    open http://localhost:8000/find

The "camera" shows the photo drifting left and right on a grey wall for 18
seconds, then an empty wall for 12 seconds, so the face gets lost and found again.
Nothing here is used on the robot.
"""
import os
import sys
import threading
import time
import types

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

if len(sys.argv) < 2 or sys.argv[1].startswith("-"):
    raise SystemExit(__doc__)
PHOTO = cv2.imread(sys.argv.pop(1))
if PHOTO is None:
    raise SystemExit("cannot read the photo")
FPS = 15


class FakeCamera:
    def __init__(self):
        self.size = (1280, 720)
        self.flip = False
        self.frame = None
        self.fresh = threading.Condition()
        self.running = False

    def create_video_configuration(self, main=None, sensor=None, transform=None, **_):
        return {"main": dict(main or {}, format="XBGR8888"), "transform": transform}

    def configure(self, config):
        self.size = config["main"]["size"]
        self.flip = bool(getattr(config["transform"], "hflip", False))

    def camera_configuration(self):
        return {"main": {"size": self.size, "format": "XBGR8888"}}

    def set_controls(self, _controls):
        pass

    def scene(self, t):
        w, h = self.size
        wall = np.full((h, w, 3), (96, 104, 100), np.uint8)
        side = int(h * 0.62)
        photo = cv2.resize(PHOTO, (int(side * PHOTO.shape[1] / PHOTO.shape[0]), side))
        pw = photo.shape[1]
        x = int((w - pw) / 2 + (w - pw) / 2 * 0.8 * np.sin(t / 3.0))
        y = (h - side) // 2
        if t % 30 < 18:
            wall[y:y + side, x:x + pw] = photo
        return cv2.flip(wall, 1) if self.flip else wall

    def start_recording(self, _encoder, output):
        self.running = True

        def loop():
            t0 = time.monotonic()
            while self.running:
                bgr = self.scene(time.monotonic() - t0)
                ok, jpeg = cv2.imencode(".jpg", bgr, [cv2.IMWRITE_JPEG_QUALITY, 80])
                output.target.write(jpeg.tobytes())
                with self.fresh:
                    self.frame = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGBA)   # what XBGR8888 looks like
                    self.fresh.notify_all()
                time.sleep(1 / FPS)

        threading.Thread(target=loop, daemon=True).start()

    def capture_array(self, _name="main"):
        with self.fresh:
            self.fresh.wait(2)
            return self.frame.copy()

    def stop_recording(self):
        self.running = False


def module(name, **members):
    m = types.ModuleType(name)
    m.__dict__.update(members)
    sys.modules[name] = m
    return m


class Transform:
    def __init__(self, hflip=False, vflip=False):
        self.hflip, self.vflip = hflip, vflip


class FileOutput:
    def __init__(self, target):
        self.target = target


AfMode = types.SimpleNamespace(Continuous=2)
module("libcamera", Transform=Transform, controls=types.SimpleNamespace(AfModeEnum=AfMode))
module("picamera2", Picamera2=FakeCamera)
module("picamera2.encoders", JpegEncoder=lambda q=80: None)
module("picamera2.outputs", FileOutput=FileOutput)

import eye_stream  # noqa: E402  (after the fake camera modules are in place)

eye_stream.main()
