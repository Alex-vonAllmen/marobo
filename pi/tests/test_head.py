#!/usr/bin/env python3
"""Checks for head.py and gamepad.py. Run on any computer:  python3 pi/tests/test_head.py

Needs aiohttp (pip install aiohttp). No Uno, no camera and no controller: the
bridge is a stand-in that records what would be sent to the Uno. The checks
for reading a real controller are skipped without python-evdev.
"""
import asyncio
import os
import sys
import tempfile
import time
import types
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import gamepad  # noqa: E402
import head  # noqa: E402

LIMITS = ('LIMIT HEAD 40 95 140', 'LIMIT NECKT 70 90 110', 'LIMIT NECKB 70 90 110',
          'LIMIT EYER 60 80 110', 'LIMIT EYEL 70 100 120', 'OK LIMITS')


class FakeBridge:
    ready = True

    def __init__(self, loop):
        self.loop = loop
        self.sent = []
        self.said = []

    def write_line(self, line):
        self.sent.append(line)
        return True

    def broadcast(self, line):
        self.said.append(line)


def face_at(x, y=0.5):
    """What the eye reports for one face with its middle at x, y."""
    return {'detector': 'yunet', 'found': True, 'faces': [{'x': x - 0.05, 'y': y - 0.1, 'w': 0.1, 'h': 0.2}]}


NOBODY = {'detector': 'yunet', 'found': False, 'faces': []}


class HeadChecks(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.folder = tempfile.mkdtemp()
        self.bridge = FakeBridge(asyncio.get_running_loop())
        self.head = head.Head(self.bridge, self.folder, 'http://127.0.0.1:9/faces', use_gamepad=False)
        self.head.uno_ready()
        for line in LIMITS + ('HSTATUS PCA ASLEEP 95 90 90 80 100',):
            self.head.uno_line(line)
        self.bridge.sent.clear()

    async def test_asks_the_uno_for_its_limits(self):
        self.assertEqual(self.head.limits['EYEL'], (70, 100, 120))
        self.assertTrue(self.head.driver)
        self.assertFalse(self.head.awake)

    async def test_buttons_play_faces(self):
        h, sent = self.head, self.bridge.sent
        h.button(['BTN_WEST', 'BTN_Y'])                       # face 1 is still empty
        self.assertEqual(sent, [])
        h.faces[0].update(pose=[100, 80, 95, 70, 110], speed='slow')
        h.button(['BTN_WEST', 'BTN_Y'])
        h.button(['BTN_A', 'BTN_GAMEPAD', 'BTN_SOUTH'])       # rest: every servo to its rest value
        h.button(['BTN_TL'])                                  # a button without a job
        h.button(['BTN_SELECT'])
        self.assertEqual(sent, ['POSE 100 80 95 70 110 1600', 'POSE 95 90 90 80 100 800', 'RELAX'])

    async def test_following_turns_towards_the_face(self):
        h, sent = self.head, self.bridge.sent
        h.uno_line('OK POSE 95 90 90 80 100')
        h.follow = True
        h.follow_step(face_at(0.8))
        h.follow_step(face_at(0.8))
        h.follow_step(face_at(0.52))                          # close enough to the middle: no move
        h.follow_step(face_at(0.2))
        self.assertEqual(sent, ['LOOK 99 90', 'LOOK 103 90', 'LOOK 99 90'])

    async def test_following_the_other_way_and_nodding(self):
        h, sent = self.head, self.bridge.sent
        h.uno_line('OK POSE 95 90 90 80 100')
        h.follow = True
        h.apply_settings({'follow': {'turn': -1, 'nod': 1}})
        h.follow_step(face_at(0.8, 0.3))
        self.assertEqual(sent, ['LOOK 91 88'])

    async def test_following_stops_at_the_limits_and_comes_back(self):
        h, sent = self.head, self.bridge.sent
        h.uno_line('OK POSE 95 90 90 80 100')
        h.follow = True
        for _ in range(40):
            h.follow_step(face_at(0.95))
        self.assertEqual(sent[-1], 'LOOK 140 90')              # HEAD's highest
        h.last_seen = time.monotonic() - 10                   # nobody for ten seconds
        for _ in range(80):
            h.follow_step(NOBODY)
        self.assertEqual(sent[-1], 'LOOK 95 90')               # back at rest
        self.assertTrue(all(1 <= abs(int(a.split()[1]) - int(b.split()[1])) <= 6
                            for a, b in zip(sent, sent[1:])))  # in small steps, never a jump

    async def test_a_move_by_hand_ends_following(self):
        h = self.head
        h.uno_line('OK POSE 95 90 90 80 100')
        h.set_follow(True)
        self.assertTrue(h.follow)
        h.page_line('LOOK 300 90 90 90 90')
        self.assertFalse(h.follow)
        self.assertEqual(h.pose[0], 140)                       # what the Uno will clamp it to
        self.assertIn('"follow":false', self.bridge.said[-1])

    async def test_uno_restart_puts_the_head_to_sleep(self):
        h = self.head
        h.uno_line('OK POSE 95 90 90 80 100')
        h.set_follow(True)
        h.asked_at = 0
        h.uno_line('READY MAROBO-UNO 0.2.0')
        self.assertFalse(h.follow)
        self.assertFalse(h.awake)
        self.assertEqual(self.bridge.sent[-2:], ['LIMITS', 'HSTATUS'])

    async def test_faces_are_kept_on_disk(self):
        h = self.head
        h.faces[1] = head.clean_face(h.faces[1], {'name': '  froh  ', 'icon': 'star', 'speed': 'fast',
                                                  'pose': [100, 80.4, 95, 70, 110], 'extra': 'x'})
        h.apply_settings({'follow': {'turn': -1, 'nod': 7}, 'flip': {'EYER': True, 'NOPE': True},
                          'buttons': {'BTN_A': 'explode'}})
        h.save()
        again = head.Head(self.bridge, self.folder, '', use_gamepad=False)
        self.assertEqual(again.faces[1], {'name': 'froh', 'icon': 'star', 'speed': 'fast', 'pose': [100, 80, 95, 70, 110]})
        self.assertEqual(again.settings['follow'], {'turn': -1, 'nod': 0})      # 7 is not a direction
        self.assertEqual(again.settings['flip'], {'EYER': True})
        self.assertEqual(again.settings['buttons']['BTN_START'], 'follow')      # "explode" was refused
        for bad in ([1, 2, 3], [0, 0, 0, 0, 181], 'up', [1, 2, 3, 4, None]):
            with self.assertRaises(ValueError):
                head.clean_face(h.faces[0], {'pose': bad})

    async def test_a_broken_file_does_not_stop_the_bridge(self):
        with open(os.path.join(self.folder, 'head.json'), 'w') as f:
            f.write('{"faces": [{"pose": "sideways"}, 7], "settings": [')
        again = head.Head(self.bridge, self.folder, '', use_gamepad=False)
        self.assertIsNone(again.faces[0]['pose'])


@unittest.skipIf(gamepad.evdev is None, 'python-evdev is not installed')
class GamepadChecks(unittest.TestCase):
    def test_reads_buttons_and_the_left_stick(self):
        from evdev import ecodes
        seen = []
        pad = gamepad.Gamepad(lambda names: seen.append(names))
        event = lambda kind, code, value: types.SimpleNamespace(type=kind, code=code, value=value)
        span = lambda lo, hi: types.SimpleNamespace(min=lo, max=hi)

        class Pad:
            def capabilities(self):
                return {ecodes.EV_ABS: [(ecodes.ABS_X, span(0, 255)), (ecodes.ABS_Y, span(-32768, 32767)),
                                        (ecodes.ABS_RX, span(0, 255))]}

            def read_loop(self):
                yield event(ecodes.EV_KEY, 308, 1)             # pressed
                yield event(ecodes.EV_KEY, 308, 0)             # released: no second call
                yield event(ecodes.EV_ABS, ecodes.ABS_X, 255)
                seen.append(pad.stick)
                yield event(ecodes.EV_ABS, ecodes.ABS_Y, -32768)
                seen.append(pad.stick)
                yield event(ecodes.EV_ABS, ecodes.ABS_X, 140)  # nearly in the middle
                yield event(ecodes.EV_ABS, ecodes.ABS_RX, 255) # the right stick is not used
                seen.append(pad.stick)

        pad.read(Pad())
        self.assertEqual(seen, [['BTN_WEST', 'BTN_Y'], (1.0, 0.0), (1.0, -1.0), (0.0, -1.0)])


if __name__ == '__main__':
    unittest.main()
