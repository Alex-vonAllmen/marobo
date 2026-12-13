#!/usr/bin/env python3
"""Checks for face_finder.py. Run on any computer:  python3 pi/tests/test_face_finder.py

The picture with a face comes from scikit-image (its "astronaut" sample, a NASA
photo in the public domain). Without scikit-image those checks are skipped.
"""
import os
import sys
import unittest

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from face_finder import FaceFinder, FaceTracker, to_bgr  # noqa: E402

try:
    from skimage import data
    FACE = cv2.cvtColor(data.astronaut(), cv2.COLOR_RGB2BGR)
except Exception:
    FACE = None


def scene(face_x):
    """A 1280 x 720 wall with the photo on it, its left edge at face_x."""
    wall = np.full((720, 1280, 3), 100, np.uint8)
    wall[104:616, face_x:face_x + 512] = FACE
    return wall


@unittest.skipIf(FACE is None, "scikit-image is not installed")
class Finder(unittest.TestCase):
    def test_yunet_finds_the_face_where_it_is(self):
        finder = FaceFinder("yunet")
        for face_x in (40, 384, 720):
            faces = finder.find(scene(face_x))
            self.assertEqual(len(faces), 1)
            f = faces[0]
            centre = (f["x"] + f["w"] / 2) * 1280
            self.assertAlmostEqual(centre, face_x + 228, delta=25)   # her face is left of the photo's middle
            self.assertEqual(len(f["points"]), 5)
            (rx, ry), (lx, ly) = f["points"][0], f["points"][1]
            self.assertLess(rx, lx)                                   # two eyes, side by side
            self.assertTrue(f["y"] < ry < f["y"] + f["h"])

    def test_haar_finds_it_too(self):
        faces = FaceFinder("haar").find(scene(384))
        self.assertEqual(len(faces), 1)
        self.assertIsNone(faces[0]["points"])

    def test_nothing_on_an_empty_wall(self):
        wall = np.full((720, 1280, 3), 100, np.uint8)
        self.assertEqual(FaceFinder("yunet").find(wall), [])
        self.assertEqual(FaceFinder("haar").find(wall), [])

    def test_covered_face_is_lost(self):
        covered = scene(384)
        covered[104:400, 384:896] = 30          # a hat pulled down over the eyes and nose
        self.assertEqual(FaceFinder("yunet").find(covered), [])

    def test_camera_formats(self):
        finder = FaceFinder("yunet")
        bgr = scene(384)
        rgba = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGBA)       # Picamera2 "XBGR8888"
        self.assertTrue(np.array_equal(to_bgr(rgba, "XBGR8888"), bgr))
        bgra = cv2.cvtColor(bgr, cv2.COLOR_BGR2BGRA)       # Picamera2 "XRGB8888"
        self.assertTrue(np.array_equal(to_bgr(bgra, "XRGB8888"), bgr))
        self.assertTrue(np.array_equal(to_bgr(bgr, "RGB888"), bgr))
        yuv = cv2.cvtColor(bgr, cv2.COLOR_BGR2YUV_I420)    # Picamera2 "YUV420"
        self.assertEqual(len(finder.find(to_bgr(yuv, "YUV420"))), 1)


class Tracker(unittest.TestCase):
    def test_one_flicker_changes_nothing(self):
        t = FaceTracker()
        face = [{"x": 0, "y": 0, "w": 0.1, "h": 0.1}]
        self.assertFalse(t.update(face, 0.0))       # one picture is not enough
        self.assertTrue(t.update(face, 0.1))
        self.assertTrue(t.update([], 0.2))          # missed once: still found
        self.assertTrue(t.update(face, 0.3))
        self.assertTrue(t.update([], 0.4))
        self.assertTrue(t.update([], 0.7))
        self.assertFalse(t.update([], 0.85))        # half a second without a face
        self.assertFalse(t.update(face, 0.9))
        self.assertFalse(t.update([], 1.0))         # a single false alarm
        self.assertEqual(t.changes, 2)


if __name__ == "__main__":
    unittest.main()
