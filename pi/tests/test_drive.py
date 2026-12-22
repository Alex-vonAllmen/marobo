#!/usr/bin/env python3
"""Checks for drive.py:  python3 pi/tests/test_drive.py

Needs aiohttp. The Uno, the controller and the eye are stand-ins. What the Uno itself does
at walls, edges and silence is checked in firmware/sim.
"""
import asyncio
import json
import os
import sys
import tempfile
import time
import types
import unittest

from aiohttp import web

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import abilities  # noqa: E402
import actions  # noqa: E402
import drive  # noqa: E402
import head  # noqa: E402
import programs  # noqa: E402
from bridge import Bridge  # noqa: E402


class DriveChecks(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.folder = tempfile.mkdtemp()
        self.sent, self.said = [], []
        self.faces = asyncio.Queue()
        app = web.Application()
        app.router.add_get('/faces', self.stream)
        self.runner = web.AppRunner(app)
        await self.runner.setup()
        site = web.TCPSite(self.runner, '127.0.0.1', 0)
        await site.start()
        eye = 'http://127.0.0.1:%d/faces' % site._server.sockets[0].getsockname()[1]
        self.bridge = b = Bridge(asyncio.get_running_loop())
        b.ready = True
        b.write_line = self.uno
        b.broadcast = lambda line: None
        self.actions = actions.Actions()
        self.head = b.head = head.Head(b, self.folder, eye, use_gamepad=False)
        self.pad = self.head.gamepad = types.SimpleNamespace(name=None, stick=(0.0, 0.0), stick2=(0.0, 0.0), last_event=0)

        async def speak(text):
            self.said.append(text)
        sound = types.SimpleNamespace(silence=lambda: None, speaker=False, has=lambda n: False, settings={'sounds': []})
        voice = types.SimpleNamespace(speak=speak, hush=lambda: None, press=None, release=None, facts=[])
        self.programs = programs.Programs(b, self.folder, eye, self.head, sound, voice)
        self.drive = b.drive = drive.Drive(b, self.folder, eye, self.head)
        abilities.add_abilities(self.actions, b, self.head, sound, voice, None, self.programs, self.drive)
        b.uno_line('HSTATUS PCA AWAKE 90 90 90 90 90')
        b.uno_line('BODY ROBOT')
        self.sent.clear()

    async def asyncTearDown(self):
        for task in asyncio.all_tasks() - {asyncio.current_task()}:
            task.cancel()
        await self.runner.cleanup()

    def uno(self, line):
        self.sent.append(line)
        if line.startswith(('ARML', 'ARMR')):
            self.bridge.loop.call_soon(self.bridge.uno_line, 'DONE %s 90' % line.split()[0])
        return True

    async def stream(self, request):
        out = web.StreamResponse()
        await out.prepare(request)
        while True:
            await out.write(b'data: ' + json.dumps(await self.faces.get()).encode() + b'\n\n')

    def push(self, x, y):
        self.pad.name, self.pad.stick, self.pad.last_event = 'pad', (x, y), time.monotonic()

    def drives(self):
        return [tuple(int(w) for w in s.split()[1:]) for s in self.sent if s.startswith('DRIVE')]

    def test_tracks(self):
        self.assertEqual(drive.tracks(1, 0), (255, 255))
        self.assertEqual(drive.tracks(-0.5, 0), (-128, -128))
        self.assertEqual(drive.tracks(0, 0.5), (128, -128))
        left, right = drive.tracks(1, 0.55)
        self.assertEqual(left, 255)                              # never more than all, and the curve stays
        self.assertTrue(0 < right < 100)

    async def test_the_stick(self):
        self.push(0.0, -1.0)
        await asyncio.sleep(0.35)
        self.assertGreaterEqual(len(self.drives()), 2)           # repeated, so that the Uno does not fall asleep
        self.assertEqual(self.drives()[0], (255, 255))
        self.push(0.0, 0.0)
        await asyncio.sleep(0.25)
        self.assertEqual(self.drives()[-1], (0, 0))
        n = len(self.sent)
        await asyncio.sleep(0.25)
        self.assertEqual(len(self.sent), n)                      # and then it is quiet

    async def test_a_controller_that_is_gone(self):
        self.push(0.0, -1.0)
        await asyncio.sleep(0.15)
        self.pad.last_event -= drive.STICK_SILENT + 1            # Bluetooth has not noticed it yet
        await asyncio.sleep(0.2)
        self.assertEqual(self.drives()[-1], (0, 0))
        self.push(0.0, -1.0)
        await asyncio.sleep(0.15)
        self.pad.name, self.pad.stick = None, (0.0, 0.0)         # now it has
        await asyncio.sleep(0.2)
        self.assertEqual(self.drives()[-1], (0, 0))

    async def test_the_pad_on_the_page(self):
        page = types.SimpleNamespace(send_str=None)
        await self.drive.command('#DRIVE 0 100', page)
        await asyncio.sleep(0.15)
        self.assertEqual(self.drives()[-1], (255, 255))
        await asyncio.sleep(0.6)                                 # the page says nothing more
        self.assertEqual(self.drives()[-1], (0, 0))
        await self.drive.command('#DRIVE 0 100', page)
        await asyncio.sleep(0.15)
        await self.drive.page_gone(page)
        await asyncio.sleep(0.15)
        self.assertEqual(self.drives()[-1], (0, 0))

    async def test_on_the_desk_nothing_drives(self):
        self.bridge.uno_line('OK BODY DESK')
        self.sent.clear()
        self.push(0.0, -1.0)
        await asyncio.sleep(0.25)
        self.assertEqual(self.drives(), [])
        self.assertFalse(self.head.right_stick)
        self.assertFalse([a for a in self.actions.list() if a['key'].startswith('fahre')])

    async def test_a_program_that_drives(self):
        steps = [{'do': 'drive', 'forward': True, 'dots': 1}, {'do': 'turn', 'right': True, 'dots': 1},
                 {'do': 'arm', 'up': True, 'side': 'left'}]
        self.programs.start(0, programs.clean_scripts([{'when': 'start', 'steps': steps}]))
        await asyncio.sleep(1.8)
        self.assertIsNone(self.programs.running)
        kinds = [('f' if l == r > 0 else 't' if l > 0 > r else '0') for l, r in self.drives()]
        self.assertEqual(''.join(dict.fromkeys(kinds)).replace('0', ''), 'ft')
        self.assertIn('STOP', self.sent)
        self.assertIn('ARML UP', self.sent)
        self.assertNotIn('ARMR UP', self.sent)

    async def test_a_wall_ends_the_step(self):
        going = asyncio.ensure_future(self.drive.straight(True, 3))
        await asyncio.sleep(0.2)
        self.bridge.uno_line('STOPPED WALL')
        self.assertEqual(await asyncio.wait_for(going, 0.5), 'WALL')
        self.assertEqual(self.drive.wish, (0, 0))

    async def test_whoever_takes_the_stick_wins(self):
        self.programs.start(0, programs.clean_scripts([{'when': 'start', 'steps': [
            {'do': 'repeat', 'times': None, 'steps': [{'do': 'drive', 'forward': False, 'dots': 3}]}]}]))
        await asyncio.sleep(0.25)
        self.assertLess(self.drives()[-1][0], 0)
        self.push(0.0, -1.0)
        await asyncio.sleep(0.25)
        self.assertIsNone(self.programs.running)
        self.assertEqual(self.drives()[-1], (255, 255))

    async def test_everything_that_stops(self):
        for stop in (self.actions.hold, self.actions.stop, lambda: self.head.button(['BTN_SOUTH']), self.programs.stop):
            self.programs.start(0, programs.clean_scripts([{'when': 'start', 'steps': [{'do': 'drive', 'dots': 3}]}]))
            await asyncio.sleep(0.25)
            self.sent.clear()
            stop()
            self.assertIn('STOP', self.sent)
            await asyncio.sleep(0.25)
            self.assertEqual([d for d in self.drives() if d != (0, 0)], [])

    async def test_come_to_me(self):
        see = lambda x, w: self.faces.put_nowait({'found': True, 'faces': [{'x': x - w / 2, 'y': 0.4, 'w': w, 'h': w}]})
        self.assertTrue(await self.actions.do('fahre:komm'))
        await asyncio.sleep(1.2)
        see(0.9, 0.08)                                           # far to the right in the mirror: his left
        await asyncio.sleep(0.25)
        left, right = self.drives()[-1]
        self.assertTrue(left < 0 < right, (left, right))
        see(0.5, 0.1)                                            # straight ahead
        await asyncio.sleep(0.25)
        self.assertTrue(self.drives()[-1][0] == self.drives()[-1][1] > 0)
        see(0.5, 0.25)                                           # near enough
        await asyncio.sleep(0.3)
        self.assertIsNone(self.drive.task)
        self.assertEqual((self.drives()[-1], self.said), ((0, 0), []))

    async def test_he_looks_around_and_gives_up(self):
        drive.COME_LOOK, before = 2.5, drive.COME_LOOK
        try:
            await self.actions.do('fahre:komm')
            for _ in range(70):
                await asyncio.sleep(0.1)
                if self.said:
                    break
        finally:
            drive.COME_LOOK = before
        self.assertTrue([d for d in self.drives() if d[0] > 0 > d[1]])      # he has turned
        self.assertEqual(self.said, ['Ich sehe dich nicht. Wo bist du?'])

    async def test_an_old_wall_does_not_count_as_her(self):
        self.drive.why = 'WALL'                                  # from a minute ago
        self.drive.come()
        await asyncio.sleep(1.2)
        self.faces.put_nowait({'found': True, 'faces': [{'x': 0.45, 'y': 0.4, 'w': 0.1, 'h': 0.1}]})
        await asyncio.sleep(0.25)
        self.assertIsNotNone(self.drive.task)
        self.assertGreater(self.drives()[-1][0], 0)

    async def test_the_battery(self):
        self.bridge.uno_line('BATTERY LOW 10150')
        await asyncio.sleep(0.05)
        self.assertIn('Hunger', self.said[0])
        self.assertEqual(self.drive.battery, 10150)


if __name__ == '__main__':
    unittest.main(warnings='ignore')
