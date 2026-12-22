#!/usr/bin/env python3
"""Checks for sound.py, voice.py, actions.py and abilities.py:  python3 pi/tests/test_voice.py

Needs aiohttp. No microphone, no speaker, no Uno and no Mac mini: aplay and arecord are two
small programs that this file writes into a folder of its own, and the brain and Piper are
stand-ins.
"""
import array
import asyncio
import io
import json
import math
import os
import stat
import sys
import tempfile
import unittest
import wave

from aiohttp import web

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import abilities  # noqa: E402
import actions  # noqa: E402
import head  # noqa: E402
import sound  # noqa: E402
import voice  # noqa: E402
from bridge import Bridge  # noqa: E402

APLAY_LIST = """**** List of PLAYBACK Hardware Devices ****
card 0: vc4hdmi0 [vc4-hdmi-0], device 0: MAI PCM i2s-hifi-0 [MAI PCM i2s-hifi-0]
card 2: MAX98357A [MAX98357A], device 0: bcm2835-i2s-HiFi HiFi-0 [bcm2835-i2s-HiFi HiFi-0]
"""
ARECORD_LIST = """**** List of CAPTURE Hardware Devices ****
card 1: Device [USB PnP Sound Device], device 0: USB Audio [USB Audio]
"""


def tone(seconds, rate, level=8000):
    return array.array('h', [int(level * math.sin(i * 0.2)) for i in range(int(seconds * rate))]).tobytes()


def hiss(seconds, rate):
    return array.array('h', [(i * 7919) % 41 - 20 for i in range(int(seconds * rate))]).tobytes()


class DoorChecks(unittest.IsolatedAsyncioTestCase):
    async def test_only_our_own_pages_get_in(self):
        from aiohttp.test_utils import TestClient, TestServer
        from bridge import only_our_pages
        app = web.Application(middlewares=[only_our_pages])

        async def hello(request):
            return web.Response(text='hello')
        app.router.add_get('/ws', hello)
        async with TestClient(TestServer(app)) as client:
            own = 'http://%s:%d' % (client.host, client.port)
            for origin, status in ((None, 200), (own, 200), ('https://example.com', 403), ('null', 403)):
                answer = await client.get('/ws', headers={'Origin': origin} if origin else {})
                self.assertEqual(answer.status, status, origin)


class SoundNumbers(unittest.TestCase):
    def test_finds_the_amplifier_and_the_microphone(self):
        self.assertEqual(sound.pick_speaker(APLAY_LIST), 'plughw:CARD=MAX98357A,DEV=0')
        self.assertEqual(sound.pick_mic(ARECORD_LIST), 'plughw:CARD=Device,DEV=0')
        self.assertIsNone(sound.pick_speaker(APLAY_LIST.splitlines()[1]))       # HDMI is not a speaker here
        self.assertIsNone(sound.pick_mic(''))

    def test_voice_or_silence(self):
        r = sound.SPEECH_RATE
        self.assertTrue(sound.has_voice(hiss(0.5, r) + tone(0.6, r) + hiss(0.5, r), r))
        self.assertFalse(sound.has_voice(hiss(2, r), r))
        self.assertFalse(sound.has_voice(b'', r))

    def test_tidy_cuts_the_silence_and_makes_it_loud(self):
        r = 44100
        done = sound.tidy(hiss(1, r) + tone(0.5, r, 3000) + hiss(1, r), r)
        self.assertTrue(0.45 < len(done) / 2 / r < 0.75, len(done) / 2 / r)
        self.assertGreater(max(sound.samples_of(done)), 28000)
        self.assertEqual(sound.tidy(hiss(1, r), r), b'')

    def test_scaled_never_wraps_around(self):
        loud = array.array('h', [30000, -30000]).tobytes()
        self.assertEqual(list(sound.samples_of(sound.scaled(loud, 2))), [32767, -32768])


class FakeMouth:
    """In place of Piper: "speaks" by remembering the text."""

    def __init__(self):
        self.said = []

    def installed(self):
        return True

    async def wav(self, text, keep=False):
        self.said.append(text)
        return sound.to_wav(tone(0.05, 22050), 22050)


class Page:
    def __init__(self):
        self.got = []

    async def send_str(self, text):
        self.got.append(text)


class VoiceChecks(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.folder = tempfile.mkdtemp()
        self.bin = os.path.join(self.folder, 'bin')
        os.makedirs(self.bin)
        self.mic_file = os.path.join(self.folder, 'mic.raw')
        self.played = os.path.join(self.folder, 'played.raw')
        self.program('aplay', 'if "-l" in sys.argv:\n    print(%r)\nelse:\n'
                              '    open(%r, "ab").write(sys.stdin.buffer.read())' % (APLAY_LIST, self.played))
        self.program('arecord', 'import time\nif "-l" in sys.argv:\n    print(%r)\nelse:\n'
                                '    sys.stdout.buffer.write(open(%r, "rb").read()); sys.stdout.flush(); time.sleep(20)'
                     % (ARECORD_LIST, self.mic_file))
        self.path = os.environ['PATH']
        os.environ['PATH'] = self.bin + os.pathsep + self.path
        self.write_mic(b'')

        self.asked, self.brain_says, self.brain_status = [], {}, 200
        app = web.Application(client_max_size=10 ** 7)
        app.router.add_get('/health', self.health)
        app.router.add_post('/talk', self.talk)
        self.runner = web.AppRunner(app)
        await self.runner.setup()
        site = web.TCPSite(self.runner, '127.0.0.1', 0)
        await site.start()
        url = 'http://127.0.0.1:%d' % site._server.sockets[0].getsockname()[1]
        with open(os.path.join(self.folder, 'brain.json'), 'w') as f:
            json.dump({'url': url, 'token': 'secret'}, f)

        loop = asyncio.get_running_loop()
        self.bridge = Bridge(loop)
        self.bridge.ready = True
        self.sent = []
        self.bridge.write_line = self.uno
        self.actions = actions.Actions()
        self.head = head.Head(self.bridge, self.folder, 'http://127.0.0.1:9/faces', use_gamepad=False)
        self.bridge.head = self.head
        for line in ('LIMIT HEAD 40 90 140', 'LIMIT NECKT 70 90 110', 'HSTATUS PCA AWAKE 90 90 90 90 90'):
            self.bridge.uno_line(line)
        self.sound = sound.Sound(self.bridge, self.folder)
        self.voice = voice.Voice(self.bridge, self.folder, self.sound, self.actions)
        self.mouth = self.voice.mouth = FakeMouth()
        abilities.add_abilities(self.actions, self.bridge, self.head, self.sound, self.voice)
        await self.until(lambda: self.voice.brain_ok and self.sound.mic and self.sound.speaker)

    async def asyncTearDown(self):
        os.environ['PATH'] = self.path
        for task in asyncio.all_tasks() - {asyncio.current_task()}:
            task.cancel()
        await self.runner.cleanup()

    def program(self, name, code):
        path = os.path.join(self.bin, name)
        with open(path, 'w') as f:
            f.write('#!%s\nimport sys\n%s\n' % (sys.executable, code))
        os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)

    def write_mic(self, raw):
        with open(self.mic_file, 'wb') as f:
            f.write(raw)

    def uno(self, line):
        """A quick Uno: every move arrives at once."""
        self.sent.append(line)
        if line in ('UP', 'DOWN'):
            self.bridge.loop.call_soon(self.bridge.uno_line, 'DONE 115')
        return True

    async def health(self, request):
        return web.json_response({'ok': True, 'whisper': True, 'ollama': True})

    async def talk(self, request):
        self.assertEqual(request.headers['Authorization'], 'Bearer secret')
        self.asked.append(await request.json())
        if isinstance(self.brain_says, asyncio.Event):
            await self.brain_says.wait()
            return web.json_response({})
        return web.json_response(self.brain_says, status=self.brain_status)

    async def until(self, true, seconds=5):
        for _ in range(int(seconds * 100)):
            if true():
                return
            await asyncio.sleep(0.01)
        self.fail('waited too long')

    # ---- talking

    async def test_hold_speak_let_go(self):
        r = sound.SPEECH_RATE
        self.write_mic(hiss(0.3, r) + tone(0.6, r) + hiss(0.3, r))
        self.brain_says = {'gehoert': 'Wink mal', 'antwort': 'Gern!', 'aktionen': ['arm:winken']}
        self.head.set_follow(True)
        self.head.button(['BTN_TL'])
        await self.until(lambda: self.voice.phase == 'listening' and self.sound.taken)
        await asyncio.sleep(0.2)
        self.head.button_up(['BTN_TL'])
        await self.until(lambda: self.sent.count('DOWN') == 2 and self.voice.phase == 'idle')
        self.assertIn('Gern!', self.mouth.said)
        self.assertEqual([s for s in self.sent if s in ('UP', 'DOWN')], ['UP', 'DOWN', 'UP', 'DOWN'])
        ask = self.asked[0]
        import base64
        with wave.open(io.BytesIO(base64.b64decode(ask['audio']))) as w:
            self.assertEqual((w.getframerate(), w.getnchannels()), (r, 1))
            self.assertGreater(w.getnframes(), r)
        self.assertIn('schau:links', [k['key'] for k in ask['kann']])
        self.assertTrue(self.head.follow)                       # he keeps looking at her while they talk
        self.assertEqual(self.voice.memory[-1]['kind'], 'Wink mal')

    async def test_nothing_said(self):
        self.write_mic(hiss(1.0, sound.SPEECH_RATE))
        self.voice.press()
        await self.until(lambda: self.sound.taken)
        await asyncio.sleep(0.1)
        self.voice.release()
        await self.until(lambda: voice.TEXT['nothing'] in self.mouth.said)
        self.assertEqual(self.asked, [])

    async def test_the_mute_switch(self):
        self.sound.mic = None
        self.voice.press()
        await self.until(lambda: voice.TEXT['mic'] in self.mouth.said)
        self.voice.release()
        await self.until(lambda: self.voice.phase == 'idle')

    async def test_pressing_again_interrupts_him(self):
        self.brain_says = asyncio.Event()                       # a brain that never answers
        turn = self.voice.begin({'text': 'Erzähl mir etwas'})
        await self.until(lambda: self.asked)
        self.voice.press()
        await self.until(lambda: self.voice.phase == 'listening')
        await asyncio.sleep(0.05)
        self.assertTrue(turn.cancelled())
        self.assertEqual(self.voice.phase, 'listening')         # the old turn did not switch it back
        self.brain_says.set()

    async def test_stop_ends_everything(self):
        self.brain_says = {'gehoert': 'Stopp', 'antwort': '', 'aktionen': ['stopp']}
        self.head.set_follow(True)
        await self.voice.begin({'text': 'Stopp'})
        self.assertFalse(self.head.follow)
        self.assertEqual(self.voice.phase, 'idle')

    async def test_no_brain(self):
        self.brain_says, self.brain_status = {'fehler': 'ollama'}, 503
        got = await self.voice.begin({'text': 'Hallo'})
        self.assertEqual(got, {'fehler': 'ollama'})
        self.assertIn(voice.TEXT['brain'], self.mouth.said)
        self.voice.brain_ok = False
        self.voice.press()
        await self.until(lambda: self.mouth.said.count(voice.TEXT['brain']) == 2)
        self.assertIsNone(self.sound.recorder)                  # the microphone stays shut

    async def test_a_page_that_closes_ends_the_recording(self):
        page = Page()
        self.assertTrue(await self.voice.command('#TALK ON', page))
        await self.until(lambda: self.voice.phase == 'listening' and self.sound.recorder)
        await self.voice.page_gone(page)
        self.assertEqual((self.voice.phase, self.sound.recorder), ('idle', None))

    # ---- her sounds

    async def test_she_records_a_sound(self):
        page, r = Page(), sound.SOUND_RATE
        self.write_mic(hiss(0.4, r) + tone(0.5, r, 4000) + hiss(0.4, r))
        self.assertTrue(await self.sound.command('#REC 2 ON', page))
        self.assertEqual(self.sound.recording, 2)
        await self.until(lambda: self.sound.taken and len(self.sound.taken) > 1.2 * r * 2)
        await self.sound.command('#REC 2 OFF', page)
        self.assertTrue(self.sound.has(2))
        await self.until(lambda: os.path.exists(self.played) and os.path.getsize(self.played) > 30000)
        self.assertIn('geraeusch:Hupe', [a['key'] for a in self.actions.list()])
        self.sound.apply_slot(2, {'name': 'Furz: laut'})
        self.assertIn('geraeusch:Furz laut', [a['key'] for a in self.actions.list()])
        before = os.path.getsize(self.sound.path(2))
        self.write_mic(b'')
        await self.sound.command('#REC 2 ON', page)
        await self.sound.command('#REC 2 OFF', page)
        self.assertEqual(os.path.getsize(self.sound.path(2)), before)      # a slip does not wipe it
        self.assertIn('ERR nothing to hear', page.got)

    async def test_the_cross_plays_sounds(self):
        with open(os.path.join(self.folder, 'x'), 'w'):
            pass
        from store import save_bytes
        save_bytes(self.sound.path(1), sound.to_wav(tone(0.1, 44100), 44100))
        self.head.button(['PAD_UP'])
        await self.until(lambda: os.path.exists(self.played))

    # ---- what he can do

    async def test_looking_left_is_the_way_he_follows(self):
        self.assertTrue(await self.actions.do('schau:links'))
        self.assertEqual(self.sent[-1], 'LOOK 128 90')          # rest 90, highest 140, three quarters
        self.head.settings['follow']['turn'] = -1
        await self.actions.do('schau:links')
        self.assertEqual(self.sent[-1], 'LOOK 52 90')
        self.assertFalse(await self.actions.do('fahre:schnell'))

    async def test_nodding_ends_where_it_began(self):
        self.head.turn, self.head.nod = 100.0, 95.0
        await self.actions.do('kopf:nicken')
        self.assertEqual(self.sent[-1], 'LOOK 100 95')
        self.assertTrue(all(70 <= int(s.split()[2]) <= 110 for s in self.sent if s.startswith('LOOK')))

    async def test_without_a_head_he_does_not_offer_it(self):
        self.head.driver = False
        keys = [a['key'] for a in self.actions.list()]
        self.assertFalse([k for k in keys if k.startswith(('schau', 'kopf', 'gesicht'))])
        self.assertIn('arm:winken', keys)
        self.bridge.ready = False
        self.assertEqual([a['key'] for a in self.actions.list()], ['stopp'])

    async def test_uno_errors_reach_whoever_waits(self):
        from trouble import UnoTrouble
        self.bridge.write_line = lambda line: True
        waiting = asyncio.ensure_future(self.bridge.ask('UP', r'DONE \d'))
        await asyncio.sleep(0)
        self.bridge.uno_line('OK ARM 115')
        self.bridge.uno_line('ERR something')
        with self.assertRaises(UnoTrouble):
            await waiting
        with self.assertRaises(UnoTrouble):
            await self.bridge.ask('UP', r'DONE \d', seconds=0.05)


if __name__ == '__main__':
    unittest.main(warnings='ignore')
