#!/usr/bin/env python3
"""Checks for toys.py and the toy addresses of eye_stream.py:  python3 pi/tests/test_toys.py

Needs OpenCV (pip install opencv-python). No camera: pictures are drawn here. Most checks use
a stand-in for the network, one uses the real model file.
"""
import json
import os
import sys
import tempfile
import types
import unittest

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
for name, members in {'libcamera': ('Transform', 'controls'), 'picamera2': ('Picamera2',),
                      'picamera2.encoders': ('JpegEncoder',), 'picamera2.outputs': ('FileOutput',)}.items():
    sys.modules[name] = types.ModuleType(name)
    for member in members:
        setattr(sys.modules[name], member, None)
import eye_stream  # noqa: E402
import toys  # noqa: E402


class Colours:
    """In place of the network: a picture's numbers are its average colour."""

    def of(self, bgr):
        v = bgr.reshape(-1, 3).mean(0).astype(np.float32) + 1
        return v / np.linalg.norm(v)


def scene(colour, wall=(90, 90, 90)):
    frame = np.full((720, 1280, 3), wall, np.uint8)
    cv2.rectangle(frame, (440, 160), (840, 560), colour, -1)
    return frame


RED, BLUE, GREEN = (30, 30, 220), (220, 40, 30), (40, 200, 40)


class ToyChecks(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.toys = self.start()

    def start(self):
        t = toys.Toys(self.folder, Colours(), np.float32([0.577, 0.577, 0.577]))
        t.learn_again()
        return t

    def teach(self, colour, n=4):
        toy = self.toys.add_toy()
        for i in range(n):
            self.toys.add_picture(toy, scene([min(255, c + i) for c in colour]))
        return toy

    def test_teach_and_recognise(self):
        self.assertEqual(self.toys.answer([self.toys.guess(scene(RED))])['toy'], None)      # knows nothing yet
        red, blue = self.teach(RED), self.teach(BLUE)
        self.toys.rename(red, '  Feuerwehr   Auto ')
        a = self.toys.answer([self.toys.guess(scene(RED)) for _ in range(6)])
        self.assertEqual((a['toy'], a['name']), (red, 'Feuerwehr Auto'))
        self.assertGreater(a['sure'], 0.8)
        self.assertEqual(self.toys.answer([self.toys.guess(scene(BLUE))])['toy'], blue)

    def test_the_empty_place_is_not_a_toy(self):
        self.teach(RED)
        for _ in range(3):
            self.toys.add_picture('t0', scene(GREEN))
        a = self.toys.answer([self.toys.guess(scene(GREEN))])
        self.assertEqual((a['toy'], a['empty'], a['sure']), (None, True, 0))

    def test_everything_is_there_after_a_restart(self):
        red = self.teach(RED)
        self.teach(BLUE)
        self.toys.rename(red, 'Auto')
        before = self.toys.state()['toys']
        self.toys = self.start()
        self.assertEqual(self.toys.state()['toys'], before)
        self.assertEqual(self.toys.answer([self.toys.guess(scene(RED))])['name'], 'Auto')

    def test_forgetting(self):
        red, blue = self.teach(RED), self.teach(BLUE)
        self.toys.forget_picture(red, 2)
        self.assertEqual(self.toys.state()['toys'][1]['pictures'], [1, 3, 4])
        self.assertFalse(os.path.exists(self.toys.path(red, 2)))
        self.assertEqual(self.toys.add_picture(red, scene(RED)), 5)       # numbers are not used twice
        self.toys.forget_toy(blue)
        self.assertNotIn(blue, self.toys.ids())
        self.toys = self.start()
        self.assertEqual(self.toys.add_toy(), 't3')                       # nor are toys

    def test_there_is_an_end(self):
        for _ in range(toys.MAX_TOYS):
            toy = self.toys.add_toy()
        with self.assertRaises(ValueError):
            self.toys.add_toy()
        self.toys.known[toy] = {n: None for n in range(1, toys.MAX_PICTURES + 1)}
        with self.assertRaises(ValueError):
            self.toys.add_picture(toy, scene(RED))

    def test_the_addresses(self):
        door = eye_stream.ToyDoor(self.toys, types.SimpleNamespace(look=lambda: {'toy': None}), lambda: scene(RED))
        ask = lambda method, path, body=b'': door.handle(method, path, body)
        self.assertEqual(json.loads(ask('POST', '/toys')[2]), {'id': 't1'})
        self.assertEqual(json.loads(ask('POST', '/toys/t1/pictures')[2]), {'picture': 1})
        self.assertEqual(ask('GET', '/toys/t1/1.jpg')[:2], (200, 'image/jpeg'))
        self.assertEqual(cv2.imdecode(np.frombuffer(ask('GET', '/toys/t1/1.jpg')[2], np.uint8), 1).shape, (320, 320, 3))
        self.assertEqual(json.loads(ask('PUT', '/toys/t1', b'{"name": "Hase"}')[2])['toys'][1]['name'], 'Hase')
        for method, path in (('GET', '/toys/t9/1.jpg'), ('GET', '/toys/../head.json'), ('GET', '/toys/t1/99.jpg'),
                             ('DELETE', '/toys/t9'), ('POST', '/toys/t9/pictures'), ('PUT', '/toys/t9'),
                             ('DELETE', '/toys/t1/pictures/9'), ('PATCH', '/toys')):
            self.assertEqual(ask(method, path)[0], 404, path)
        self.assertEqual(ask('PUT', '/toys/t1', b'[1]')[0], 409)
        self.assertEqual(ask('DELETE', '/toys/t1/pictures/1')[0], 200)
        self.assertEqual(ask('DELETE', '/toys/t1')[0], 200)
        self.assertEqual(ask('GET', '/toys/look')[0], 200)

    def test_the_real_network(self):
        numbers = toys.Numbers()
        a, b = numbers.of(scene(RED)), numbers.of(scene(BLUE, (200, 180, 20)))
        self.assertEqual(a.shape, (1280,))
        self.assertAlmostEqual(float(np.linalg.norm(a)), 1, places=4)
        self.assertGreater(float(a @ numbers.of(scene((35, 35, 215)))), float(a @ b))
        self.assertEqual(np.load(toys.AVERAGE).shape, (1280,))


if __name__ == '__main__':
    unittest.main()
