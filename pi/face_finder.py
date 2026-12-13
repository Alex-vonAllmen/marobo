#!/usr/bin/env python3
"""Finds faces in a camera picture (mission 4, "The eye finds you").

Used by eye_stream.py. Has no camera code of its own, so it also runs on a
laptop with a photo:
    python3 face_finder.py photo.jpg            prints what it found
    python3 face_finder.py photo.jpg out.jpg    and saves the photo with boxes

Two detectors, both from OpenCV, both run on the Pi itself:
  yunet  a small neural network (pi/models/face_detection_yunet_2023mar.onnx).
         Finds a face and five points on it: two eyes, the nose tip, the two
         mouth corners. That is "the pattern" the mission talks about.
  haar   the classic detector from 2001, no points. Easier to fool: a tilted
         or turned head is enough. Used when the YuNet model file is missing,
         or on request (--detector haar) for comparing the two.

Positions are fractions of the picture, 0 to 1, left to right and top to
bottom, so the page can draw them at any size.

MIT licence, written from scratch for this project. The YuNet model is by
Shiqi Yu and others, MIT licence, see models/LICENSE-yunet.txt.
"""
import glob
import os
import time

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
YUNET_MODEL = os.path.join(HERE, "models", "face_detection_yunet_2023mar.onnx")
HAAR_FILE = "haarcascade_frontalface_default.xml"
DETECT_WIDTH = 640         # the picture is shrunk to this width before searching


def to_bgr(frame, fmt="XBGR8888"):
    """Camera array to a 3-channel BGR picture, whatever format Picamera2 delivers.

    Picamera2 names formats by how the bytes sit in a 32-bit word, so "XBGR8888"
    and "BGR888" arrive as R, G, B in the array and "XRGB8888"/"RGB888" as B, G, R.
    """
    if frame.ndim == 2:
        if fmt.startswith("YUV420") or fmt in ("YU12", "YV12"):
            frame = frame[: frame.shape[0] * 2 // 3]   # the Y plane: a grey picture
        return cv2.cvtColor(frame, cv2.COLOR_GRAY2BGR)
    rgb_order = fmt in ("XBGR8888", "BGR888")
    if frame.shape[2] == 4:
        return cv2.cvtColor(frame, cv2.COLOR_RGBA2BGR if rgb_order else cv2.COLOR_BGRA2BGR)
    return cv2.cvtColor(frame, cv2.COLOR_RGB2BGR) if rgb_order else frame


def find_haar_file():
    places = [getattr(getattr(cv2, "data", None), "haarcascades", "") or "",
              "/usr/share/opencv4/haarcascades", "/usr/share/opencv/haarcascades"]
    for place in places:
        path = os.path.join(place, HAAR_FILE)
        if os.path.isfile(path):
            return path
    found = glob.glob("/usr/share/**/" + HAAR_FILE, recursive=True)
    return found[0] if found else None


class FaceFinder:
    """find(picture) returns a list of faces, biggest first."""

    def __init__(self, detector="auto", model=YUNET_MODEL, min_score=0.6):
        self.kind = None
        self.min_score = min_score
        self._yunet = None
        self._haar = None
        self.why_not_yunet = None
        if detector in ("auto", "yunet"):
            try:
                if not os.path.isfile(model):
                    raise RuntimeError("YuNet model not found: %s" % model)
                self._yunet = cv2.FaceDetectorYN.create(model, "", (DETECT_WIDTH, 360), min_score, 0.3, 20)
                self._yunet.detect(np.zeros((360, DETECT_WIDTH, 3), np.uint8))   # fails here if OpenCV is too old
                self.kind = "yunet"
            except (AttributeError, RuntimeError, cv2.error) as e:
                self._yunet = None
                if detector == "yunet":
                    raise RuntimeError("YuNet does not run here: %s" % e)
                self.why_not_yunet = str(e).strip().splitlines()[-1]
        if self.kind is None:
            path = find_haar_file()
            if not path or not hasattr(cv2, "CascadeClassifier"):
                raise RuntimeError("no face detector: neither the YuNet model nor %s was found "
                                   "(apt install opencv-data)" % HAAR_FILE)
            self._haar = cv2.CascadeClassifier(path)
            if self._haar.empty():
                raise RuntimeError("could not load %s" % path)
            self.kind = "haar"

    def find(self, bgr):
        w = DETECT_WIDTH
        h = max(16, round(w * bgr.shape[0] / bgr.shape[1]))
        small = cv2.resize(bgr, (w, h), interpolation=cv2.INTER_AREA)
        faces = self._find_yunet(small, w, h) if self._yunet is not None else self._find_haar(small, w, h)
        faces.sort(key=lambda f: f["w"] * f["h"], reverse=True)
        return faces

    def _find_yunet(self, small, w, h):
        self._yunet.setInputSize((w, h))
        _, found = self._yunet.detect(small)
        faces = []
        if found is None:
            return faces
        for row in found:
            x, y, bw, bh = (float(v) for v in row[:4])
            x0, y0 = max(0.0, x), max(0.0, y)
            x1, y1 = min(float(w), x + bw), min(float(h), y + bh)
            if x1 - x0 < 8 or y1 - y0 < 8:
                continue
            points = [[round(float(row[4 + 2 * i]) / w, 4), round(float(row[5 + 2 * i]) / h, 4)]
                      for i in range(5)]
            faces.append({"x": round(x0 / w, 4), "y": round(y0 / h, 4),
                          "w": round((x1 - x0) / w, 4), "h": round((y1 - y0) / h, 4),
                          "score": round(float(row[14]), 3), "points": points})
        return faces

    def _find_haar(self, small, w, h):
        grey = cv2.equalizeHist(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY))
        found = self._haar.detectMultiScale(grey, scaleFactor=1.15, minNeighbors=6, minSize=(30, 30))
        return [{"x": round(x / w, 4), "y": round(y / h, 4), "w": round(bw / w, 4), "h": round(bh / h, 4),
                 "score": 1.0, "points": None} for (x, y, bw, bh) in found]


class FaceTracker:
    """Turns single detections into a calm answer to "does he see a face?".

    A detector flickers: it misses a face for one picture, or sees one in a
    curtain for one picture. So a face counts as found after FOUND_AFTER
    pictures in a row, and as lost only after LOST_AFTER seconds without one.
    """
    FOUND_AFTER = 2
    LOST_AFTER = 0.5

    def __init__(self):
        self.found = False
        self.streak = 0
        self.last_seen = 0.0
        self.changes = 0     # how often found switched, for the page to notice

    def update(self, faces, now=None):
        now = time.monotonic() if now is None else now
        if faces:
            self.streak += 1
            self.last_seen = now
            if not self.found and self.streak >= self.FOUND_AFTER:
                self.found = True
                self.changes += 1
        else:
            self.streak = 0
            if self.found and now - self.last_seen >= self.LOST_AFTER:
                self.found = False
                self.changes += 1
        return self.found


def _main():
    import argparse
    ap = argparse.ArgumentParser(description="Find faces in a photo")
    ap.add_argument("photo")
    ap.add_argument("out", nargs="?", help="save the photo with boxes and points drawn in")
    ap.add_argument("--detector", choices=("auto", "yunet", "haar"), default="auto")
    args = ap.parse_args()
    picture = cv2.imread(args.photo)
    if picture is None:
        raise SystemExit("cannot read %s" % args.photo)
    finder = FaceFinder(args.detector)
    start = time.perf_counter()
    faces = finder.find(picture)
    ms = (time.perf_counter() - start) * 1000
    print("%s: %d face(s) in %.0f ms" % (finder.kind, len(faces), ms))
    ph, pw = picture.shape[:2]
    for f in faces:
        print("  box x=%.2f y=%.2f w=%.2f h=%.2f score=%.2f" % (f["x"], f["y"], f["w"], f["h"], f["score"]))
        if args.out:
            p0 = (int(f["x"] * pw), int(f["y"] * ph))
            p1 = (int((f["x"] + f["w"]) * pw), int((f["y"] + f["h"]) * ph))
            cv2.rectangle(picture, p0, p1, (124, 84, 245), max(2, pw // 300))
            for px, py in f["points"] or []:
                cv2.circle(picture, (int(px * pw), int(py * ph)), max(3, pw // 200), (0, 198, 254), -1)
    if args.out:
        cv2.imwrite(args.out, picture)
        print("saved", args.out)


if __name__ == "__main__":
    _main()
