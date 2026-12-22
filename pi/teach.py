#!/usr/bin/env python3
"""The teach game on the bridge (mission 7). The learning itself is in toys.py and runs in
the eye service, next to the camera. This part does the rest:

  - passes /api/toys... from the page toys.html on to the eye
  - records how she says a toy's name, and plays that when he recognises it
  - answers "Was ist das?" when she asks him

A recorded name is kept in data/sounds/toy-t1.wav. If the brain on the Mac mini is there,
it writes the name down as well, so that the language model knows the toy.

Pages (WebSocket /ws):
    #NAME t1 ON | OFF    record the name while the button is held
    #TOY t1              say the name
HTTP:
    GET /api/toys        her toys; "voice" says which ones have a recorded name
    everything else under /api/toys goes to the eye as it is, see ToyDoor in eye_stream.py

MIT licence, written from scratch for this project.
"""
import asyncio
import base64
import logging
import os
import re

from aiohttp import ClientError, ClientSession, ClientTimeout, web

import sound
from store import save_bytes
from voice import BrainTrouble

log = logging.getLogger('marobo-bridge')
TOY = re.compile(r't[1-9]\d{0,3}$')
SURE = 0.65                      # from here on he says "Das ist", below it "Ich glaube, das ist"


class Teach:
    def __init__(self, bridge, data_dir, eye_url, sound_part, voice_part):
        self.bridge = bridge
        self.eye = eye_url.rsplit('/', 1)[0]          # http://127.0.0.1:8000
        self.sound = sound_part
        self.voice = voice_part
        self.folder = os.path.join(data_dir, 'sounds')
        self.naming = None                            # the toy whose name is being recorded
        self.toys = []                                # what the eye said last
        self.poll = bridge.loop.create_task(self.poll_loop())

    # ---- the eye

    async def call(self, method, path, body=None, seconds=15):
        async with ClientSession(timeout=ClientTimeout(total=seconds, sock_connect=3)) as session:
            async with session.request(method, self.eye + '/toys' + path, json=body,
                                       headers={'X-MaRobo': '1'}) as answer:
                if answer.status != 200:
                    raise ValueError('the eye says %d' % answer.status)
                return await answer.json()

    async def poll_loop(self):
        while True:
            await self.refresh()
            await asyncio.sleep(20)

    async def refresh(self):
        try:
            self.toys = (await self.call('GET', ''))['toys']
        except (ClientError, asyncio.TimeoutError, OSError, ValueError, KeyError):
            self.toys = []

    # ---- names

    def path(self, toy):
        return os.path.join(self.folder, 'toy-%s.wav' % toy)

    def facts(self):
        names = [t['name'] for t in self.toys if t['name'] and t['pictures']]
        return ['Diese Spielzeuge hat dir das Kind schon gezeigt: %s.' % ', '.join(names)] if names else []

    async def say_name(self, toy, name=''):
        try:
            with open(self.path(toy), 'rb') as f:
                data = f.read()
        except OSError:
            return await self.voice.speak(name)
        return await self.sound.play_wav(data)

    async def what_is_this(self):
        """She holds something in front of the eye and asks."""
        try:
            seen = await self.call('GET', '/look')
        except (ClientError, asyncio.TimeoutError, OSError, ValueError) as e:
            log.warning('cannot look: %s', e)
            await self.voice.speak('Ich kann gerade nichts sehen.')
            return
        toy = seen.get('toy')
        if toy:
            await self.voice.speak('Das ist:' if seen['sure'] >= SURE else 'Ich glaube, das ist:')
            if not await self.say_name(toy, seen.get('name', '')):
                await self.voice.speak('Das kenne ich, aber du hast mir noch nicht gesagt, wie es heisst.')
        elif seen.get('empty'):
            await self.voice.speak('Ich sehe kein Spielzeug. Halt es näher an mein Auge.')
        else:
            await self.voice.speak('Das kenne ich noch nicht. Zeigst du es mir?')

    # ---- from the pages

    async def command(self, line, ws):
        words = line.split()
        if words[0].upper() == '#TOY' and len(words) == 2 and TOY.match(words[1]):
            name = next((t['name'] for t in self.toys if t['id'] == words[1]), '')
            self.bridge.background(self.say_name(words[1], name))
            return True
        if words[0].upper() == '#NAME' and len(words) == 3 and TOY.match(words[1]):
            if words[2].upper() == 'ON':
                if await self.sound.record_start(sound.SOUND_RATE, 4, ws):
                    self.naming = (words[1], ws)
                else:
                    await ws.send_str('ERR no microphone' if not self.sound.mic else 'ERR already recording')
            elif self.naming == (words[1], ws):
                self.naming = None
                raw = await self.sound.record_stop()
                done = await self.bridge.loop.run_in_executor(None, sound.tidy, raw, sound.SOUND_RATE) if raw else b''
                if len(done) < 0.15 * sound.SOUND_RATE * 2:
                    await ws.send_str('ERR nothing to hear')
                    return True
                wav = sound.to_wav(done, sound.SOUND_RATE)
                save_bytes(self.path(words[1]), wav)
                await ws.send_str('#NAMED ' + words[1])
                self.bridge.background(self.sound.play_wav(wav))
                self.bridge.background(self.write_down(words[1], wav, ws))
            return True
        return False

    async def write_down(self, toy, wav, ws):
        """Asks the brain which word that was, unless somebody has typed a name already."""
        await self.refresh()
        if any(t['id'] == toy and t['name'] for t in self.toys):
            return
        try:
            heard = (await self.voice.call_brain('POST', '/hear', {'audio': base64.b64encode(wav).decode('ascii')}, 40)
                     ).get('gehoert', '')
        except BrainTrouble:
            return
        name = re.sub(r'^(das ist|ein|eine|einen|der|die|das|mein|meine)\s+', '',
                      re.sub(r'[^\w\s-]', '', heard).strip(), flags=re.IGNORECASE)
        if not name or len(name.split()) > 3:
            return
        try:
            await self.call('PUT', '/' + toy, {'name': name[:1].upper() + name[1:]})
        except (ClientError, asyncio.TimeoutError, OSError, ValueError):
            return
        await self.refresh()
        if not ws.closed:
            await ws.send_str('#NAMED ' + toy)

    async def page_gone(self, ws):
        if self.naming and self.naming[1] is ws:
            self.naming = None
            await self.sound.record_stop()

    def state_line(self):
        return '#TOYS {}'

    # ---- HTTP

    def routes(self):
        return [web.get('/api/toys', self.http_list), web.route('*', '/api/toys{rest:.*}', self.http_pass_on)]

    async def http_list(self, request):
        try:
            state = await self.call('GET', '')
        except (ClientError, asyncio.TimeoutError, OSError, ValueError) as e:
            raise web.HTTPServiceUnavailable(text='the eye does not answer: %s' % e)
        self.toys = state['toys']
        for toy in state['toys']:
            toy['voice'] = os.path.isfile(self.path(toy['id']))
        state['eye'] = int(self.eye.rsplit(':', 1)[1]) if self.eye.count(':') == 2 else 80
        return web.json_response(state, headers={'Cache-Control': 'no-store'})

    async def http_pass_on(self, request):
        rest = request.match_info['rest']
        if not re.fullmatch(r'(/[\w.]+)*', rest):
            raise web.HTTPNotFound()
        body = await request.read()
        timeout = ClientTimeout(total=None, sock_connect=3, sock_read=30)
        try:
            async with ClientSession(timeout=timeout) as session:
                async with session.request(request.method, self.eye + '/toys' + rest, data=body or None,
                                           headers={'X-MaRobo': '1'}) as answer:
                    if answer.content_type == 'text/event-stream':
                        out = web.StreamResponse(headers={'Content-Type': 'text/event-stream', 'Cache-Control': 'no-store'})
                        await out.prepare(request)
                        try:
                            async for chunk in answer.content.iter_any():
                                await out.write(chunk)
                        except (ClientError, ConnectionError, asyncio.TimeoutError):
                            pass                                       # the page or the eye is gone
                        return out
                    data = await answer.read()
                    if request.method == 'DELETE' and TOY.match(rest.lstrip('/')) and answer.status == 200:
                        try:
                            os.remove(self.path(rest.lstrip('/')))      # the name goes with the toy
                        except OSError:
                            pass
                    if request.method != 'GET':
                        self.bridge.background(self.refresh())
                    return web.Response(status=answer.status, body=data, content_type=answer.content_type,
                                        headers={'Cache-Control': answer.headers.get('Cache-Control', 'no-store')})
        except (ClientError, asyncio.TimeoutError, OSError) as e:
            raise web.HTTPServiceUnavailable(text='the eye does not answer: %s' % e)
