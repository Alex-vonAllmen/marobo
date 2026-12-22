#!/usr/bin/env python3
"""MaRobo's mouth and ear on the Pi: plays sounds, records, keeps her six sounds.

Uses the programs aplay and arecord that come with Raspberry Pi OS (alsa-utils).
Mouth: MAX98357A amplifier on the I2S pins. Ear: USB microphone. Both are found by
themselves; data/sound.json can name others ("speaker", "mic").

Her sounds are the files 1.wav to 6.wav in data/sounds. They are recorded through the
robot's own microphone, because a browser gives a page the computer's microphone only
over HTTPS. Nothing else that the microphone hears is ever written to the card.

Pages (WebSocket /ws):
    #SOUND 2            play sound 2
    #REC 2 ON | OFF     record sound 2 while the button is held
HTTP:
    GET    /api/sound                 state, also sent to all pages as "#SOUND {...}"
    PUT    /api/sound/settings        {"volume": 0 to 1}
    PUT    /api/sound/<1..6>          {"name": "...", "icon": "..."}
    DELETE /api/sound/<1..6>

MIT licence, written from scratch for this project.
"""
import array
import asyncio
import io
import json
import logging
import os
import re
import sys
import wave

from aiohttp import web

from store import load_json, save_bytes, save_json

log = logging.getLogger('marobo-bridge')

SLOTS = 6
ICONS = ('laugh', 'horn', 'bell', 'song', 'animal', 'star', 'heart', 'bolt')
SOUND_RATE, SPEECH_RATE = 44100, 16000
SOUND_SECONDS, SPEECH_SECONDS = 8, 12       # a recording ends by itself after this long
SHORTEST = 0.3                              # seconds; anything shorter was a slip of the finger
DEFAULTS = {'volume': 0.6, 'speaker': '', 'mic': '',
            'sounds': [{'name': '', 'icon': icon} for icon in ICONS[:SLOTS]]}


# ---------------------------------------------------------------- sound as numbers

def samples_of(raw):
    a = array.array('h')
    a.frombytes(raw[:len(raw) // 2 * 2])
    if sys.byteorder == 'big':
        a.byteswap()
    return a


def to_wav(raw, rate):
    out = io.BytesIO()
    with wave.open(out, 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(raw)
    return out.getvalue()


def scaled(raw, factor):
    """16-bit samples, louder or quieter, never beyond what 16 bits can hold."""
    if abs(factor - 1) < 0.01:
        return raw
    a = samples_of(raw)
    for i, v in enumerate(a):
        v = int(v * factor)
        a[i] = 32767 if v > 32767 else -32768 if v < -32768 else v
    return a.tobytes()


def loudness(samples):
    """Average level of some samples, 0 to 32767."""
    return (sum(v * v for v in samples[::4]) / max(1, len(samples[::4]))) ** 0.5


def windows(samples, rate):
    step = rate // 50                       # 20 ms
    return step, [loudness(samples[i:i + step]) for i in range(0, max(1, len(samples) - step + 1), step)]


def has_voice(raw, rate):
    """Is there anything louder than the room in it? Keeps silence away from the speech model,
    which likes to invent sentences for it."""
    _, levels = windows(samples_of(raw), rate)
    if len(levels) < 10:
        return False
    room = sorted(levels)[len(levels) // 10]
    loud = sum(1 for v in levels if v > max(150, room * 2.5))
    return loud >= 5                        # 100 ms in total


def tidy(raw, rate):
    """Her recording without the silence at both ends and as loud as it can be."""
    a = samples_of(raw)
    step, levels = windows(a, rate)
    peak = max(levels, default=0)
    if peak < 100:
        return b''
    loud = [i for i, v in enumerate(levels) if v > max(80, peak * 0.06)]
    first, last = max(0, loud[0] - 2) * step, min(len(a), (loud[-1] + 6) * step)
    a = a[first:last]
    top = max((abs(v) for v in a), default=1) or 1
    return scaled(a.tobytes(), min(12.0, 29000 / top))


# ------------------------------------------------------------------ finding devices

def cards(listing):
    """[(card id, long name, device number)] from what `aplay -l` or `arecord -l` print."""
    return [(m.group(1), m.group(2) + ' ' + m.group(4), m.group(3)) for m in re.finditer(
        r'^card \d+: (\S+) \[(.*?)\], device (\d+): (.*)$', listing, re.MULTILINE)]


def pick_speaker(listing):
    found = [c for c in cards(listing) if 'hdmi' not in (c[0] + c[1]).lower()]
    amp = [c for c in found if re.search(r'max98357|hifiberry|i2s|dac', (c[0] + c[1]).lower())]
    best = (amp or found or [None])[0]
    return 'plughw:CARD=%s,DEV=%s' % (best[0], best[2]) if best else None


def pick_mic(listing):
    found = cards(listing)
    usb = [c for c in found if 'usb' in (c[0] + c[1]).lower()]
    best = (usb or found or [None])[0]
    return 'plughw:CARD=%s,DEV=%s' % (best[0], best[2]) if best else None


async def output_of(*command):
    try:
        p = await asyncio.create_subprocess_exec(*command, stdout=asyncio.subprocess.PIPE,
                                                 stderr=asyncio.subprocess.DEVNULL, env={**os.environ, 'LC_ALL': 'C'})
        out, _ = await asyncio.wait_for(p.communicate(), 5)
        return out.decode('utf-8', 'replace')
    except (OSError, asyncio.TimeoutError):
        return ''


# ---------------------------------------------------------------------- the module

class Sound:
    def __init__(self, bridge, data_dir):
        self.bridge = bridge
        self.loop = bridge.loop
        self.file = os.path.join(data_dir, 'sound.json')
        self.folder = os.path.join(data_dir, 'sounds')
        self.settings = json.loads(json.dumps(DEFAULTS))
        self.apply(load_json(self.file, {}, log))
        self.speaker = self.mic = None
        self.player = None              # the running aplay
        self.recorder = None            # the running arecord
        self.taken = None               # its bytes so far
        self.rec_task = None
        self.rec_owner = None           # who holds the button: a page or 'controller'
        self.recording = 0              # which of her sounds is being recorded, 0: none
        self.last_state = None
        self.device_task = self.loop.create_task(self.device_loop())

    # ---- settings

    def apply(self, new):
        if not isinstance(new, dict):
            return
        volume = new.get('volume')
        if isinstance(volume, (int, float)) and not isinstance(volume, bool) and 0 <= volume <= 1:
            self.settings['volume'] = round(float(volume), 2)
        for key in ('speaker', 'mic'):
            if isinstance(new.get(key), str):
                self.settings[key] = new[key][:80]
        if isinstance(new.get('sounds'), list):
            for i, s in enumerate(new['sounds'][:SLOTS]):
                self.apply_slot(i + 1, s)

    def apply_slot(self, n, new):
        if not isinstance(new, dict):
            return
        slot = self.settings['sounds'][n - 1]
        if isinstance(new.get('name'), str):
            slot['name'] = new['name'].strip()[:24]
        if new.get('icon') in ICONS:
            slot['icon'] = new['icon']

    def save(self):
        save_json(self.file, self.settings)

    # ---- which devices are there

    async def device_loop(self):
        while True:
            speaker = self.settings['speaker'] or pick_speaker(await output_of('aplay', '-l'))
            mic = self.settings['mic'] or pick_mic(await output_of('arecord', '-l'))
            if (speaker, mic) != (self.speaker, self.mic):
                log.info('speaker: %s, microphone: %s', speaker or 'none', mic or 'none (or switched off)')
                self.speaker, self.mic = speaker, mic
                self.publish()
            await asyncio.sleep(3)

    # ---- state for the pages

    def path(self, n):
        return os.path.join(self.folder, '%d.wav' % n)

    def has(self, n):
        return 1 <= n <= SLOTS and os.path.isfile(self.path(n))

    def state(self):
        return {'speaker': bool(self.speaker), 'mic': bool(self.mic), 'volume': self.settings['volume'],
                'recording': self.recording,
                'sounds': [dict(s, there=self.has(i + 1)) for i, s in enumerate(self.settings['sounds'])]}

    def state_line(self):
        return '#SOUND ' + json.dumps(self.state(), separators=(',', ':'))

    def publish(self):
        line = self.state_line()
        if line != self.last_state:
            self.last_state = line
            self.bridge.broadcast(line)

    # ---- the mouth

    def silence(self):
        if self.player and self.player.returncode is None:
            try:
                self.player.kill()
            except ProcessLookupError:
                pass
        self.player = None

    async def play_wav(self, data, quiet=1.0):
        """Plays one WAV file from memory and waits for its end. A new sound ends the old one."""
        self.silence()
        if not self.speaker:
            return False
        try:
            with wave.open(io.BytesIO(data)) as w:
                rate, channels, width = w.getframerate(), w.getnchannels(), w.getsampwidth()
                raw = w.readframes(w.getnframes())
        except (wave.Error, EOFError) as e:
            log.warning('not a sound file: %s', e)
            return False
        if width != 2:
            log.warning('only 16-bit sounds can be played')
            return False
        raw = await self.loop.run_in_executor(None, scaled, raw, self.settings['volume'] * quiet)
        try:
            player = await asyncio.create_subprocess_exec(
                'aplay', '-q', '-D', self.speaker, '-t', 'raw', '-f', 'S16_LE', '-r', str(rate), '-c', str(channels),
                stdin=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        except OSError as e:
            log.warning('cannot play: %s', e)
            return False
        self.silence()                         # another sound may have started meanwhile
        self.player = player
        try:
            _, err = await player.communicate(raw)
        except asyncio.CancelledError:
            if player.returncode is None:
                player.kill()
            raise
        except (BrokenPipeError, ConnectionResetError):
            return False
        if player.returncode not in (0, -9):
            log.warning('aplay: %s', err.decode('utf-8', 'replace').strip()[:200])
        return player.returncode == 0

    async def play(self, n):
        """One of her sounds. False if there is none in that place."""
        if not self.has(n):
            return False
        with open(self.path(n), 'rb') as f:
            data = f.read()
        return await self.play_wav(data)

    # ---- the ear

    async def record_start(self, rate, seconds, owner):
        """Starts to listen. False if there is no microphone or somebody else is recording."""
        if not self.mic or self.recorder:
            return False
        self.silence()                         # he does not listen to himself
        try:
            self.recorder = await asyncio.create_subprocess_exec(
                'arecord', '-q', '-D', self.mic, '-t', 'raw', '-f', 'S16_LE', '-r', str(rate), '-c', '1',
                '-d', str(seconds), stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        except OSError as e:
            log.warning('cannot record: %s', e)
            self.recorder = None
            return False
        self.taken = bytearray()
        self.rec_owner = owner
        self.rec_task = self.loop.create_task(self.collect(self.recorder, self.taken))
        return True

    async def collect(self, recorder, taken):
        while True:
            chunk = await recorder.stdout.read(4096)
            if not chunk:
                return
            taken.extend(chunk)

    async def record_stop(self):
        """Ends the recording and returns its raw samples. b'' if there was none."""
        recorder, taken, task = self.recorder, self.taken, self.rec_task
        self.recorder = self.taken = self.rec_task = self.rec_owner = None
        if not recorder:
            return b''
        if recorder.returncode is None:
            try:
                recorder.terminate()
            except ProcessLookupError:
                pass
        try:
            await asyncio.wait_for(task, 2)
            await asyncio.wait_for(recorder.wait(), 2)
        except asyncio.TimeoutError:
            recorder.kill()
        if not taken:
            err = (await recorder.stderr.read()).decode('utf-8', 'replace').strip()
            if err:
                log.warning('arecord: %s', err[:200])
        return bytes(taken)

    async def keep_recording(self, n):
        """She let go of the red button: keep what she recorded as sound n."""
        raw = await self.record_stop()
        self.recording = 0
        done = b''
        if len(raw) >= SHORTEST * SOUND_RATE * 2:
            done = await self.loop.run_in_executor(None, tidy, raw, SOUND_RATE)
        if len(done) >= SHORTEST * SOUND_RATE * 2 * 0.3:
            save_bytes(self.path(n), to_wav(done, SOUND_RATE))
            log.info('sound %d recorded, %.1f s', n, len(done) / 2 / SOUND_RATE)
            self.publish()
            return True
        log.info('sound %d: nothing to hear, the old one stays', n)
        self.publish()
        return False

    # ---- from the pages

    async def command(self, line, ws):
        words = line.upper().split()
        if words[0] == '#SOUND' and len(words) == 2 and words[1].isdigit():
            if not self.has(int(words[1])):
                await ws.send_str('ERR sound %s is empty' % words[1])
            else:
                self.bridge.background(self.play(int(words[1])))
            return True
        if words[0] == '#REC' and len(words) == 3 and words[1].isdigit() and 1 <= int(words[1]) <= SLOTS:
            n = int(words[1])
            if words[2] == 'ON':
                if await self.record_start(SOUND_RATE, SOUND_SECONDS, ws):
                    self.recording = n
                    self.publish()
                else:
                    await ws.send_str('ERR no microphone' if not self.mic else 'ERR already recording')
            elif words[2] == 'OFF' and self.recording == n:
                if await self.keep_recording(n):
                    self.bridge.background(self.play(n))
                else:
                    await ws.send_str('ERR nothing to hear')
            return True
        return False

    async def page_gone(self, ws):
        """The page that held the button is closed: throw the recording away."""
        if self.recorder and self.rec_owner is ws:
            await self.record_stop()
            self.recording = 0
            self.publish()

    # ---- HTTP

    def routes(self):
        return [web.get('/api/sound', self.http_state),
                web.put('/api/sound/settings', self.http_settings),
                web.put('/api/sound/{n:[1-6]}', self.http_slot),
                web.delete('/api/sound/{n:[1-6]}', self.http_delete)]

    async def http_state(self, request):
        return web.json_response(dict(self.state(), icons=ICONS), headers={'Cache-Control': 'no-store'})

    async def http_settings(self, request):
        self.apply(await self.bridge.json_of(request))
        self.save()
        self.publish()
        return web.json_response(self.state())

    async def http_slot(self, request):
        self.apply_slot(int(request.match_info['n']), await self.bridge.json_of(request))
        self.save()
        self.publish()
        return web.json_response(self.state())

    async def http_delete(self, request):
        n = int(request.match_info['n'])
        if self.has(n):
            os.remove(self.path(n))
            log.info('sound %d deleted', n)
        self.publish()
        return web.json_response(self.state())


if __name__ == '__main__':
    # A quick look at what the Pi has:  python3 ~/marobo/pi/sound.py
    async def show():
        speaker, mic = await output_of('aplay', '-l'), await output_of('arecord', '-l')
        print('speaker:   ', pick_speaker(speaker) or 'none found', '\nmicrophone:', pick_mic(mic) or 'none found')
        print(speaker or 'aplay lists nothing', mic or 'arecord lists nothing', sep='\n')
    asyncio.run(show())
