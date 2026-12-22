#!/usr/bin/env python3
"""Checks for programs.py:  python3 pi/tests/test_programs.py

Needs aiohttp. The Uno, the eye, the speaker and Piper are stand-ins.
"""
import asyncio
import json
import os
import sys
import tempfile
import types
import unittest

from aiohttp import web

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import abilities  # noqa: E402
import actions  # noqa: E402
import head  # noqa: E402
import programs  # noqa: E402
from bridge import Bridge  # noqa: E402

START = lambda *steps: [{'when': 'start', 'steps': list(steps)}]
UP, DOWN = {'do': 'arm', 'up': True, 'id': 'u'}, {'do': 'arm', 'up': False, 'id': 'd'}


class ProgramChecks(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.folder = tempfile.mkdtemp()
        self.did, self.said = [], []
        self.streams = {'/faces': asyncio.Queue(), '/toys/guesses': asyncio.Queue()}
        app = web.Application()
        for path in self.streams:
            app.router.add_get(path, self.stream)
        self.runner = web.AppRunner(app)
        await self.runner.setup()
        site = web.TCPSite(self.runner, '127.0.0.1', 0)
        await site.start()
        self.eye = 'http://127.0.0.1:%d/faces' % site._server.sockets[0].getsockname()[1]

        self.bridge = Bridge(asyncio.get_running_loop())
        self.bridge.ready = True
        self.bridge.write_line = self.uno
        self.bridge.broadcast = self.said.append
        self.actions = actions.Actions()
        self.head = self.bridge.head = head.Head(self.bridge, self.folder, self.eye, use_gamepad=False)
        self.bridge.uno_line('HSTATUS PCA AWAKE 90 90 90 90 90')

        async def play(n):
            self.did.append('sound %d' % n)

        async def speak(text):
            self.did.append('say ' + text)
        self.sound = types.SimpleNamespace(play=play, silence=lambda: None, speaker=True, has=lambda n: False,
                                           settings={'sounds': []})
        self.voice = types.SimpleNamespace(speak=speak, hush=lambda: None, press=None, release=None, facts=[])
        self.programs = self.new_programs()

    async def asyncTearDown(self):
        for task in asyncio.all_tasks() - {asyncio.current_task()}:
            task.cancel()
        await self.runner.cleanup()

    def new_programs(self):
        p = programs.Programs(self.bridge, self.folder, self.eye, self.head, self.sound, self.voice)
        abilities.add_abilities(self.actions, self.bridge, self.head, self.sound, self.voice, None, p)
        return p

    def uno(self, line):
        self.did.append(line)
        reply = {'UP': 'DONE 115', 'DOWN': 'DONE 165', 'POSE': 'DONE POSE'}.get(line.split()[0])
        if reply:
            self.bridge.loop.call_soon(self.bridge.uno_line, reply)
        return True

    async def stream(self, request):
        out = web.StreamResponse()
        await out.prepare(request)
        while True:
            await out.write(b'data: ' + json.dumps(await self.streams[request.path].get()).encode() + b'\n\n')

    async def run_to_end(self, scripts, seconds=5):
        self.assertTrue(self.programs.start(0, programs.clean_scripts(scripts)))
        await self.until(lambda: self.programs.running is None, seconds)

    async def until(self, true, seconds=5):
        for _ in range(int(seconds * 100)):
            if true():
                return
            await asyncio.sleep(0.01)
        self.fail('waited too long, did %s' % self.did)

    async def test_a_wave(self):
        await self.run_to_end(START({'do': 'repeat', 'times': 3, 'steps': [UP, DOWN]}))
        self.assertEqual(self.did, ['UP', 'DOWN'] * 3)
        lights = [json.loads(s[6:])['block'] for s in self.said if s.startswith('#PROG')]
        self.assertIn('u', lights)
        self.assertEqual(lights[-1], '')

    async def test_all_kinds_of_steps(self):
        self.head.faces[1]['pose'] = [100, 80, 90, 70, 110]
        await self.run_to_end(START({'do': 'face', 'n': 2}, {'do': 'sound', 'n': 3}, {'do': 'say', 'text': ' Hallo  du '},
                                    {'do': 'look', 'where': 'left'}, {'do': 'wait', 'ms': 10}, {'do': 'follow', 'on': True}))
        self.assertEqual(self.did[:3], ['POSE 100 80 90 70 110 800', 'sound 3', 'say Hallo du'])
        self.assertTrue(self.did[3].startswith('LOOK '))
        self.assertTrue(self.head.follow)

    async def test_an_empty_face_says_why(self):
        await self.run_to_end(START({'do': 'face', 'n': 1}, UP))
        self.assertEqual((self.did, self.programs.why), ([], 'Uno: face 1 is empty'))

    async def test_stop_from_everywhere(self):
        forever = START({'do': 'repeat', 'times': None, 'steps': [UP, DOWN]})
        for stop in (self.programs.stop, self.actions.hold, self.actions.stop,
                     lambda: self.head.button(['BTN_SOUTH']), lambda: self.programs.start(0, programs.clean_scripts(START(UP)))):
            self.programs.start(0, programs.clean_scripts(forever))
            await self.until(lambda: self.did.count('UP') > 2)
            stop()
            await self.until(lambda: self.programs.running is None)
            self.did.clear()
            await asyncio.sleep(0.05)
            self.assertNotIn('UP', self.did)

    async def test_when_he_sees(self):
        scripts = START({'do': 'say', 'text': 'los'}) + [
            {'when': 'sees', 'what': 'face', 'steps': [UP]}, {'when': 'sees', 'what': 't2', 'steps': [DOWN]}]
        self.programs.start(0, programs.clean_scripts(scripts))
        face, toy = self.streams['/faces'], self.streams['/toys/guesses']
        for found in (False, True, True, True):                     # she stays: once is enough
            face.put_nowait({'found': found})
        await self.until(lambda: self.did == ['say los', 'UP'])
        toy.put_nowait({'toy': 't1'})
        toy.put_nowait({'toy': 't2'})
        await self.until(lambda: self.did[-1] == 'DOWN')
        for found in (False, True):                                 # she goes and comes back
            face.put_nowait({'found': found})
            await asyncio.sleep(0.05)
        await self.until(lambda: self.did == ['say los', 'UP', 'DOWN', 'UP'])
        self.assertIsNotNone(self.programs.running)
        self.programs.stop()
        self.assertEqual(self.programs.sight.tasks, [])

    async def test_if_and_wait_for(self):
        self.streams['/faces'].put_nowait({'found': True})
        await self.run_to_end(START({'do': 'if', 'what': 'face', 'steps': [UP], 'else': [DOWN]}))
        self.assertEqual(self.did, ['UP'])
        self.did.clear()
        self.programs.start(0, programs.clean_scripts(START({'do': 'wait_for', 'what': 't1'}, UP)))
        await asyncio.sleep(0.1)
        self.assertEqual(self.did, [])
        self.streams['/toys/guesses'].put_nowait({'toy': 't1'})
        await self.until(lambda: self.did == ['UP'])

    async def test_kept_and_started_by_button_and_by_name(self):
        p = self.programs
        p.change(p.places[0], {'name': 'Hallo sagen', 'blocks': {'x': 1}, 'scripts': START(UP), 'icon': 'nope'})
        from store import save_json
        save_json(p.path(1), p.places[0])
        again = self.new_programs()
        self.assertEqual((again.places[0]['name'], again.places[0]['icon'], again.there(1), again.there(2)),
                         ('Hallo sagen', 'dance', True, False))
        self.assertIn('programm:Hallo sagen', [a['key'] for a in self.actions.list()])
        self.head.button(['BTN_TR', 'BTN_R'])
        await self.until(lambda: 'UP' in self.did)
        self.head.button(['BTN_TL2'])                                # nothing kept there
        self.did.clear()
        self.assertTrue(await self.actions.do('programm:Hallo sagen'))
        await self.until(lambda: 'UP' in self.did)

    async def test_nonsense_stays_out(self):
        nest = [UP]
        for _ in range(10):
            nest = [{'do': 'repeat', 'times': 2, 'steps': nest}]
        for bad in ('x', [{'when': 'never', 'steps': []}], [1], START({'do': 'explode'}), START({'do': 'face', 'n': 9}),
                    START({'do': 'wait', 'ms': 10 ** 9}), START({'do': 'wait', 'ms': True}), START({'do': 'if', 'what': '../x'}),
                    START(*[UP] * 201), START(*nest), [{'when': 'sees', 'steps': [UP]}], START({'do': 'repeat', 'times': 0})):
            with self.assertRaises(programs.Broken):
                programs.clean_scripts(bad)
        os.makedirs(self.programs.folder, exist_ok=True)
        with open(self.programs.path(3), 'w') as f:
            f.write('{"scripts": [{"when": "start", "steps": [{"do": "explode"}]}]}')
        self.assertFalse(any(self.new_programs().there(n) for n in range(1, 7)))

    async def test_the_uno_restarts_in_the_middle(self):
        self.bridge.write_line = lambda line: True                   # an Uno that does not answer
        self.programs.start(0, programs.clean_scripts(START(UP, DOWN)))
        await asyncio.sleep(0.05)
        self.bridge.uno_line('READY MAROBO-UNO 0.2.0')
        await self.until(lambda: self.programs.running is None)
        self.assertIn('READY', self.programs.why)


if __name__ == '__main__':
    unittest.main(warnings='ignore')
