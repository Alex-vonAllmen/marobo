#!/usr/bin/env python3
"""MaRobo listens and answers, in German.

She holds the talk button (on the controller or on the page voice.html) and speaks. When
she lets go, the sound goes over the home network to the brain on the Mac mini
(brain/brain.py). Back comes what to say and what to do. He says it with Piper on the Pi
(say_worker.py) and does it through the list in actions.py.

    idle -> listening -> thinking -> speaking -> idle

The microphone is open only while the button is held, 12 seconds at most. The sound is
never written to the card, and the log shows lengths and times, not what was said.

data/brain.json      {"url": "http://jarvis.local:8090", "token": "..."}  where the brain is
data/voice.json      {"pitch": 1.18, "slow": 1.08}                        how he sounds

Pages (WebSocket /ws):
    #TALK ON | OFF       the talk button
HTTP:
    GET  /api/voice        state, also sent to all pages as "#VOICE {...}"
    POST /api/voice/ask    {"text": "..."}  the same without a microphone, for trying it out
    POST /api/voice/say    {"text": "..."}  he only says it

MIT licence, written from scratch for this project.
"""
import asyncio
import base64
import json
import logging
import os
import time

from aiohttp import ClientError, ClientSession, ClientTimeout, web

import sound
from store import load_json

log = logging.getLogger('marobo-bridge')

FORGET_AFTER = 300          # seconds of silence after which he forgets what was said
HMM_AFTER = 1.5             # seconds of thinking after which he says "Hmm"
TEXT = {
    'mic': 'Ich höre nichts. Ist mein Mikrofon an?',
    'nothing': 'Ich habe nichts gehört. Halt den Knopf fest, wenn du sprichst.',
    'unclear': 'Das habe ich nicht verstanden. Sag es bitte noch einmal.',
    'brain': 'Mein Gehirn ist gerade nicht da. Frag bitte Papa.',
    'model': 'Oh, ich habe mich verdacht. Sag es bitte noch einmal.',
    'hmm': 'Hmm.',
}


class Mouthpiece:
    """The running say_worker.py."""

    def __init__(self, python, worker, voice_file, options):
        self.command = [python, worker, voice_file] + options
        self.process = None
        self.lock = asyncio.Lock()
        self.count = 0
        self.cache = {}

    def installed(self):
        return os.path.isfile(self.command[0]) and os.path.isfile(self.command[2])

    async def start(self):
        self.process = await asyncio.create_subprocess_exec(
            *self.command, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL)
        line = await asyncio.wait_for(self.process.stdout.readline(), 30)
        if b'ready' not in line:
            raise OSError('Piper did not start')

    async def wav(self, text, keep=False):
        """The text as a WAV file, or None."""
        if text in self.cache:
            return self.cache[text]
        if not self.installed():
            return None
        async with self.lock:
            try:
                if self.process is None or self.process.returncode is not None:
                    await self.start()
                self.count += 1
                self.process.stdin.write(json.dumps({'id': self.count, 'text': text}).encode() + b'\n')
                await self.process.stdin.drain()
                head = json.loads(await asyncio.wait_for(self.process.stdout.readline(), 20))
                if 'error' in head:
                    log.warning('Piper: %s', head['error'])
                    return None
                data = await asyncio.wait_for(self.process.stdout.readexactly(head['bytes']), 20)
            except (OSError, ValueError, asyncio.TimeoutError, asyncio.IncompleteReadError) as e:
                log.warning('no voice: %s', e or type(e).__name__)
                self.stop()
                return None
            except asyncio.CancelledError:
                self.stop()                    # half an answer may be in the pipe: start afresh next time
                raise
        if keep:
            self.cache[text] = data
        return data

    def stop(self):
        if self.process and self.process.returncode is None:
            try:
                self.process.kill()
            except ProcessLookupError:
                pass
        self.process = None


class Voice:
    def __init__(self, bridge, data_dir, sound_part, actions, env_dir=None):
        self.bridge = bridge
        self.loop = bridge.loop
        self.sound = sound_part
        self.actions = actions
        self.brain_file = os.path.join(data_dir, 'brain.json')
        here = os.path.dirname(os.path.abspath(__file__))
        env_dir = env_dir or os.path.join(here, '..', 'voice-env')
        how = load_json(os.path.join(data_dir, 'voice.json'), {}, log)
        options = []
        for name in ('pitch', 'slow'):
            if isinstance(how, dict) and isinstance(how.get(name), (int, float)):
                options += ['--' + name, str(how[name])]
        self.mouth = Mouthpiece(os.path.join(env_dir, 'bin', 'python3'), os.path.join(here, 'say_worker.py'),
                                os.path.join(env_dir, 'voice.onnx'), options)
        self.phase = 'idle'
        self.brain_ok = None               # None: not asked yet, False: does not answer
        self.brain_note = ''
        self.facts = []                    # functions that return sentences the model should know
        self.memory = []                   # the last few turns, in memory only
        self.last_turn = 0.0
        self.turn = None                   # the running task from the end of listening to the end of speaking
        self.owner = None
        self.last_state = None
        self.health_task = self.loop.create_task(self.health_loop())

    # ---- state for the pages

    def state(self):
        return {'phase': self.phase, 'brain': self.brain_ok, 'note': self.brain_note,
                'voice': self.mouth.installed()}

    def state_line(self):
        return '#VOICE ' + json.dumps(self.state(), separators=(',', ':'), ensure_ascii=False)

    def publish(self):
        line = self.state_line()
        if line != self.last_state:
            self.last_state = line
            self.bridge.broadcast(line)

    def set_phase(self, phase):
        self.phase = phase
        self.publish()

    # ---- the brain on the Mac mini

    def brain(self):
        where = load_json(self.brain_file, {}, log)
        if isinstance(where, dict) and str(where.get('url', '')).startswith('http') and where.get('token'):
            return where['url'].rstrip('/'), {'Authorization': 'Bearer ' + str(where['token']).strip()}
        return None, None

    async def call_brain(self, method, path, body=None, seconds=60):
        """The answer as a dictionary. Raises BrainTrouble with one word."""
        url, headers = self.brain()
        if not url:
            raise BrainTrouble('setup')
        try:
            async with ClientSession(timeout=ClientTimeout(total=seconds, sock_connect=3)) as session:
                async with session.request(method, url + path, json=body, headers=headers) as answer:
                    data = await answer.json(content_type=None)
                    if answer.status == 200 and isinstance(data, dict):
                        return data
                    word = data.get('fehler') if isinstance(data, dict) else None
                    raise BrainTrouble(str(word or answer.status))
        except (ClientError, asyncio.TimeoutError, OSError, ValueError) as e:
            log.warning('brain: %s', str(e) or type(e).__name__)
            raise BrainTrouble('weg')

    async def health_loop(self):
        while True:
            try:
                state = await self.call_brain('GET', '/health', seconds=8)
                self.brain_ok, self.brain_note = bool(state.get('ok')), ''
                if not state.get('whisper'):
                    self.brain_note = 'whisper-server does not run on the Mac mini'
                elif not state.get('ollama'):
                    self.brain_note = 'the model is missing: ' + str(state.get('fehlt', 'Ollama does not run'))[:80]
            except BrainTrouble as e:
                self.brain_ok = False
                self.brain_note = {'setup': 'data/brain.json is missing', 'token': 'the token is wrong',
                                   'weg': 'the Mac mini does not answer'}.get(str(e), str(e))
            self.publish()
            await asyncio.sleep(30 if self.brain_ok else 10)

    # ---- the talk button

    def press(self, owner='controller'):
        self.bridge.background(self.start_listening(owner))

    def release(self, owner='controller'):
        self.bridge.background(self.end_listening(owner))

    async def start_listening(self, owner):
        if self.phase == 'listening':
            return
        self.hush()                                  # she interrupts him
        self.actions.hold()                          # and he stands still to listen
        self.owner = owner
        if not self.brain_ok:
            await self.answer_with('brain')
            return
        self.set_phase('listening')
        # the model may have been unloaded; wake it while she speaks
        self.bridge.background(self.quietly(self.call_brain('GET', '/health?wake', seconds=8)))
        if not await self.sound.record_start(sound.SPEECH_RATE, sound.SPEECH_SECONDS, self):
            await self.answer_with('mic')

    async def quietly(self, coroutine):
        try:
            await coroutine
        except BrainTrouble:
            pass

    async def end_listening(self, owner):
        if self.phase != 'listening' or self.owner != owner:
            return
        raw = await self.sound.record_stop()
        if len(raw) < sound.SHORTEST * sound.SPEECH_RATE * 2 or not sound.has_voice(raw, sound.SPEECH_RATE):
            log.info('talk: nothing to hear in %.1f s', len(raw) / 2 / sound.SPEECH_RATE)
            await self.answer_with('nothing')
            return
        wav = sound.to_wav(raw, sound.SPEECH_RATE)
        self.begin({'audio': base64.b64encode(wav).decode('ascii')})

    async def answer_with(self, word):
        me = self.turn = asyncio.current_task()
        self.set_phase('speaking')
        try:
            await self.speak(TEXT[word])
        finally:
            if self.turn is me:                      # not when she has pressed again meanwhile
                self.turn = None
                self.set_phase('idle')

    # ---- one turn

    def begin(self, ask):
        self.hush()
        self.turn = self.bridge.background(self.take_turn(ask))
        return self.turn

    async def take_turn(self, ask):
        """From her words to the end of his answer. Returns what the brain said."""
        me = asyncio.current_task()
        self.set_phase('thinking')
        hmm = self.bridge.background(self.hmm())
        try:
            if time.monotonic() - self.last_turn > FORGET_AFTER:
                self.memory.clear()
            ask.update(kann=self.actions.list(), wissen=[f for more in self.facts for f in more()],
                       verlauf=self.memory[-6:])
            start = time.monotonic()
            try:
                got = await self.call_brain('POST', '/talk', ask)
            except BrainTrouble as e:
                hmm.cancel()
                self.set_phase('speaking')
                await self.speak(TEXT['model' if str(e) == 'modell' else 'brain'])
                return {'fehler': str(e)}
            log.info('talk: answered after %.1f s %s', time.monotonic() - start, got.get('ms', ''))
            hmm.cancel()
            heard, answer = str(got.get('gehoert', '')), str(got.get('antwort', ''))
            doing = [str(a) for a in got.get('aktionen', [])][:3]
            if 'stopp' in doing:
                self.actions.stop()
                return got
            if not heard:
                self.set_phase('speaking')
                await self.speak(TEXT['unclear'])
                return got
            self.memory.append({'kind': heard, 'marobo': answer, 'aktionen': doing})
            del self.memory[:-6]
            self.last_turn = time.monotonic()
            self.set_phase('speaking')
            if any(a.split(':')[0] in SPEAKS_ITSELF for a in doing):
                answer = ''              # he has to look first, then he says what it is
            # he says it and does it at the same time; sounds wait until he has finished talking
            noisy = [a for a in doing if a.split(':')[0] in LOUD]
            silent = [a for a in doing if a not in noisy]
            await asyncio.gather(self.speak(answer), self.do_all(silent))
            await self.do_all(noisy)
            return got
        finally:
            hmm.cancel()
            if self.turn is me:
                self.turn = None
                self.set_phase('idle')

    async def do_all(self, keys):
        for key in keys:
            await self.actions.do(key)

    async def hmm(self):
        wav = await self.mouth.wav(TEXT['hmm'], keep=True)
        await asyncio.sleep(HMM_AFTER)
        if wav and self.phase == 'thinking':
            await self.sound.play_wav(wav)

    async def speak(self, text):
        """Says a German text and waits until it is said."""
        if not text:
            return False
        wav = await self.mouth.wav(text, keep=text in TEXT.values())
        return bool(wav) and await self.sound.play_wav(wav)

    def hush(self):
        """Ends thinking and speaking at once."""
        turn, self.turn = self.turn, None
        if turn and not turn.done() and turn is not asyncio.current_task():
            turn.cancel()
        self.sound.silence()
        if self.phase != 'listening':
            self.set_phase('idle')

    # ---- from the pages

    async def command(self, line, ws):
        words = line.upper().split()
        if words[0] == '#TALK' and words[1:] in (['ON'], ['OFF']):
            if words[1] == 'ON':
                self.press(ws)
            else:
                self.release(ws)
            return True
        return False

    async def page_gone(self, ws):
        if self.phase == 'listening' and self.owner is ws:
            await self.sound.record_stop()
            self.set_phase('idle')

    # ---- HTTP

    def routes(self):
        return [web.get('/api/voice', self.http_state),
                web.post('/api/voice/ask', self.http_ask),
                web.post('/api/voice/say', self.http_say)]

    async def http_state(self, request):
        return web.json_response(dict(self.state(), kann=self.actions.list()), headers={'Cache-Control': 'no-store'})

    async def text_of(self, request):
        text = (await self.bridge.json_of(request)).get('text')
        if not isinstance(text, str) or not text.strip():
            raise web.HTTPBadRequest(text='text is missing')
        return text.strip()[:300]

    async def http_ask(self, request):
        turn = self.begin({'text': await self.text_of(request)})
        try:
            return web.json_response(await asyncio.shield(turn))
        except asyncio.CancelledError:
            if turn.cancelled():
                return web.json_response({'fehler': 'unterbrochen'})
            raise

    async def http_say(self, request):
        text = await self.text_of(request)
        self.hush()
        return web.json_response({'said': await self.speak(text)})


LOUD = ('geraeusch', 'programm', 'spielzeug')
SPEAKS_ITSELF = ('spielzeug',)


class BrainTrouble(Exception):
    pass
