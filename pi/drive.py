#!/usr/bin/env python3
"""MaRobo drives (missions 9 to 13). The Uno moves the motors and decides about walls, edges
and silence (firmware/README.md). This file decides where to go.

Who drives, strongest first:
    the left stick of the controller, or the pad on drive.html
    a block program, or "Komm zu mir!"
A touch of the stick ends the others. The rest button (B), the talk button and every
"Stopp" stop him.

While he drives, this file repeats the DRIVE line ten times a second. When it stops
talking, for whatever reason, the Uno stops the motors after 0.4 seconds. On this side:
    - a controller that disconnects stops him at once
    - a controller that is silent for STICK_SILENT seconds stops him too. Bluetooth can take
      up to 20 seconds to notice that a controller is gone, and until then the stick seems
      to stand where it was. The price: a stick held perfectly still at its end counts as
      silent as well. Moving it a little drives on
    - a page that does not repeat its wish for half a second stops him

data/drive.json      {"quarter": 0.9}   seconds for a quarter turn on the spot, for blocks

Pages (WebSocket /ws):
    #DRIVE <x> <y>     the pad: -100 to 100, x to the right, y forward. Repeat it
    #DRIVE             let go
    #COME              drive to the nearest face
HTTP:
    GET /api/drive           state, also sent to all pages as "#DRIVE {...}"
    PUT /api/drive/settings  {"quarter": 0.9}

MIT licence, written from scratch for this project.
"""
import asyncio
import json
import logging
import os
import time

from aiohttp import ClientError, ClientSession, ClientTimeout, web

from store import load_json, save_json
from trouble import UnoTrouble

log = logging.getLogger('marobo-bridge')

EVERY = 0.1                       # seconds between two DRIVE lines
PAGE_SILENT = 0.5
STICK_SILENT = 3.0
TURN_SHARE = 0.55                 # how much of the speed goes into turning
STEP_SPEED, STEP_TURN = 0.7, 0.6  # blocks and voice: share of what the Uno allows
STEP_SECONDS = {1: 0.8, 2: 1.6, 3: 3.0}
QUARTERS = {1: 0.5, 2: 1.0, 3: 2.0}      # dots on the turn block: an eighth, a quarter, half a turn

# "Komm zu mir!"
COME_LOOK = 12.0                  # seconds to search for a face
COME_DRIVE = 15.0                 # seconds to get there
COME_NEAR = 0.20                  # a face this wide, as a share of the picture, is near enough
COME_SPEED, COME_TURN = 0.55, 0.45


def tracks(forward, right):
    """Speed for the left and the right track, -255 to 255, from two shares -1 to 1."""
    left, other = forward + right, forward - right
    most = max(1.0, abs(left), abs(other))
    return int(round(255 * left / most)), int(round(255 * other / most))


class Drive:
    def __init__(self, bridge, data_dir, eye_url, head):
        self.bridge = bridge
        self.head = head
        self.eye_url = eye_url
        self.file = os.path.join(data_dir, 'drive.json')
        self.settings = {'quarter': 0.9}
        self.apply(load_json(self.file, {}, log))
        self.body = None              # DESK, BENCH or ROBOT, from the Uno
        self.why = 'FREE'
        self.wall = self.floor = -1
        self.battery = 0
        self.safe = None              # [cap, wall mm, floor mm]
        self.wish = (0, 0)            # what a program or a voice wants
        self.pad = (0.0, 0.0)
        self.pad_at = 0.0
        self.pad_owner = None
        self.moving = False
        self.task = None              # coming to her
        self.lost = None              # what he does when he does not find her
        self.on_touch = []            # what ends when somebody takes the stick
        self.on_battery = []          # called with 'LOW' or 'EMPTY'
        self.news = asyncio.Event()   # set when `why` changes
        self.last_state = None
        self.asked = 0.0
        self.loop_task = bridge.loop.create_task(self.drive_loop())

    # ---- settings and state

    def apply(self, new):
        q = new.get('quarter') if isinstance(new, dict) else None
        if isinstance(q, (int, float)) and not isinstance(q, bool) and 0.2 <= q <= 5:
            self.settings['quarter'] = round(float(q), 2)

    def can(self):
        return self.bridge.ready and self.body in ('BENCH', 'ROBOT')

    def state(self):
        return {'body': self.body, 'why': self.why, 'wall': self.wall, 'floor': self.floor, 'battery': self.battery,
                'safe': self.safe, 'moving': self.moving, 'quarter': self.settings['quarter'],
                'controller': bool(self.head.controller)}

    def state_line(self):
        return '#DRIVE ' + json.dumps(self.state(), separators=(',', ':'))

    def publish(self):
        line = self.state_line()
        if line != self.last_state:
            self.last_state = line
            self.bridge.broadcast(line)

    # ---- from the Uno

    def uno_ready(self):
        self.stop()
        for line in ('BODY', 'SAFE', 'DSTATUS'):
            self.bridge.write_line(line)

    def uno_gone(self):
        self.body = None
        self.stop()
        self.publish()

    def uno_line(self, line):
        words = line.split()
        if words[:1] == ['OK']:
            words = words[1:]
        try:
            if words[:1] == ['BODY'] and len(words) == 2:
                self.body = words[1]
                self.head.right_stick = self.body != 'DESK'     # the left stick drives now
                self.set_why('FREE')
            elif words[:1] == ['READY']:
                self.uno_ready()
            elif words[:1] == ['STOPPED'] and len(words) == 2:
                self.set_why(words[1])
            elif words == ['CLEAR']:
                self.set_why('FREE')
            elif words[:1] == ['DSTATUS'] and len(words) == 8:
                self.body = words[1]
                self.wall, self.floor, self.battery = (int(w) for w in words[4:7])
                self.set_why(words[7])
            elif words[:1] == ['SAFE'] and len(words) == 4:
                self.safe = [int(w) for w in words[1:]]
            elif words[:1] in (['CAP'], ['WALL'], ['FLOOR']) and len(words) == 2:
                self.bridge.write_line('SAFE')
            elif words[:1] == ['BATTERY'] and len(words) == 3:
                self.battery = int(words[2])
                for tell in self.on_battery:
                    tell(words[1])
            else:
                return
        except ValueError:
            return
        self.publish()

    def set_why(self, why):
        if why != self.why:
            self.why = why
            self.news.set()

    # ---- the one loop that talks to the motors

    def by_hand(self):
        """What the stick or the pad wants: (forward, right), or None."""
        now = time.monotonic()
        pad = self.head.gamepad
        if pad and pad.name and pad.stick != (0.0, 0.0) and now - pad.last_event < STICK_SILENT:
            return -pad.stick[1], pad.stick[0] * TURN_SHARE
        if self.pad != (0.0, 0.0) and now - self.pad_at < PAGE_SILENT:
            return self.pad[1], self.pad[0] * TURN_SHARE
        return None

    async def drive_loop(self):
        while True:
            await asyncio.sleep(EVERY)
            try:
                self.tick()
            except Exception:                 # nothing may end this loop
                log.exception('driving')

    def tick(self):
        if not self.can():
            self.moving = False
            return
        hand = self.by_hand()
        if hand:
            if self.task or self.wish != (0, 0) or not self.moving:
                self.wish = (0, 0)
                self.end_task()
                for end in self.on_touch:
                    end()
            left, right = tracks(*hand)
        else:
            left, right = self.wish
        if left or right:
            self.bridge.write_line('DRIVE %d %d' % (left, right))
            started, self.moving = not self.moving, True
            if started:
                self.publish()
        elif self.moving:
            self.moving = False
            self.bridge.write_line('DRIVE 0 0')              # rolls out softly
            self.publish()
        if self.bridge.clients and time.monotonic() - self.asked > 1.0:
            self.asked = time.monotonic()
            self.bridge.write_line('DSTATUS')

    def end_task(self):
        task, self.task = self.task, None
        if task and not task.done():
            task.cancel()

    def stop(self):
        """Stands at once, and whoever wanted to drive has to ask again."""
        self.end_task()
        self.wish = (0, 0)
        self.pad = (0.0, 0.0)
        if self.moving and self.bridge.ready:
            self.bridge.write_line('STOP')
        self.moving = False
        self.publish()

    # ---- for programs and the voice

    async def go(self, forward, right, seconds):
        """Drives for a while. Ends early when the Uno says that it is not possible.
        Returns the reason, or 'FREE'."""
        if not self.can():
            raise UnoTrouble('no motors')
        self.wish = tracks(forward, right)
        end = time.monotonic() + seconds
        try:
            self.news.clear()
            while time.monotonic() < end:
                try:
                    await asyncio.wait_for(self.news.wait(), end - time.monotonic())
                except asyncio.TimeoutError:
                    break
                self.news.clear()
                if self.why != 'FREE':
                    return self.why
            return 'FREE'
        finally:
            self.wish = (0, 0)

    async def straight(self, forward, dots):
        return await self.go(STEP_SPEED if forward else -STEP_SPEED, 0, STEP_SECONDS[dots])

    async def turn(self, right, dots):
        return await self.go(0, STEP_TURN if right else -STEP_TURN, self.settings['quarter'] * QUARTERS[dots])

    async def spin(self):
        return await self.go(0, STEP_TURN, self.settings['quarter'] * 4)

    # ---- "Komm zu mir!"

    def come(self, lost=None):
        """Starts to drive to the nearest face. `lost` is called if he does not find one."""
        self.end_task()
        self.task = self.bridge.background(self.come_task(lost))

    async def come_task(self, lost):
        me = asyncio.current_task()
        try:
            if not await self.come_to_her() and lost:
                await lost()
        finally:
            self.wish = (0, 0)
            if self.task is me:
                self.task = None

    async def come_to_her(self):
        """Turns until he sees a face, then drives to it. True when he is there.

        The head stays at rest, so that the middle of the picture is straight ahead."""
        self.head.set_follow(False)
        if self.head.driver:
            self.head.rest()
        faces = asyncio.Queue(1)

        def newest(event):
            if faces.full():
                faces.get_nowait()
            faces.put_nowait(event)
        listener = self.bridge.background(self.listen(newest))
        try:
            await asyncio.sleep(1.0)
            until = time.monotonic() + COME_LOOK
            arrive = None
            turn_next = time.monotonic() + 0.8           # look first, then turn a bit, look again
            seen_at = 0.0
            pushing = None                               # since when he has wanted to go forward
            while time.monotonic() < until:
                try:
                    event = await asyncio.wait_for(faces.get(), 1.0)
                except asyncio.TimeoutError:
                    event = {}
                now = time.monotonic()
                if sum(self.wish) <= 0:
                    pushing = None
                elif pushing is None:
                    pushing = now
                # `why` can be left over from before, so it counts only after he has tried for a moment
                why = self.why if pushing and now - pushing > 0.5 else 'FREE'
                if why == 'WALL':
                    return True                           # the wall in front of him is probably her
                if why != 'FREE':
                    return False
                if event.get('found') and event.get('faces'):
                    if arrive is None:
                        arrive = until = now + COME_DRIVE
                    seen_at = now
                    face = event['faces'][0]
                    if face['w'] >= COME_NEAR:
                        return True
                    # the picture is a mirror image: right in the picture is his left
                    off = face['x'] + face['w'] / 2 - 0.5
                    right = max(-COME_TURN, min(COME_TURN, -off * 1.4))
                    self.wish = tracks(COME_SPEED if abs(off) < 0.22 else 0, right if abs(off) > 0.05 else 0)
                elif now - seen_at > 0.7:
                    self.wish = (0, 0)
                    if now > turn_next:
                        await self.go(0, COME_TURN, self.settings['quarter'] * 0.4)
                        turn_next = time.monotonic() + 0.9
            return False
        finally:
            listener.cancel()
            self.wish = (0, 0)

    async def listen(self, take):
        while True:
            try:
                async with ClientSession(timeout=ClientTimeout(total=None, sock_connect=3, sock_read=15)) as session:
                    async with session.get(self.eye_url) as answer:
                        async for raw in answer.content:
                            if raw.startswith(b'data:'):
                                take(json.loads(raw[5:]))
            except (ClientError, asyncio.TimeoutError, OSError, ValueError) as e:
                log.warning('cannot hear the eye: %s', e or type(e).__name__)
            await asyncio.sleep(1)

    # ---- from the pages

    async def command(self, line, ws):
        words = line.upper().split()
        if words == ['#COME']:
            if self.can():
                self.come(self.lost)
            else:
                await ws.send_str('ERR no motors')
            return True
        if words[0] != '#DRIVE':
            return False
        if len(words) == 1:
            self.pad = (0.0, 0.0)
            return True
        try:
            x, y = (max(-100, min(100, int(w))) / 100 for w in words[1:])
        except ValueError:
            await ws.send_str('ERR #DRIVE needs 2 numbers')
            return True
        if not self.can():
            await ws.send_str('ERR no motors')
            return True
        self.pad, self.pad_at, self.pad_owner = (x, y), time.monotonic(), ws
        return True

    async def page_gone(self, ws):
        if self.pad_owner is ws:
            self.pad, self.pad_owner = (0.0, 0.0), None

    def routes(self):
        return [web.get('/api/drive', self.http_state), web.put('/api/drive/settings', self.http_settings)]

    async def http_state(self, request):
        return web.json_response(self.state(), headers={'Cache-Control': 'no-store'})

    async def http_settings(self, request):
        self.apply(await self.bridge.json_of(request))
        save_json(self.file, self.settings)
        self.publish()
        return web.json_response(self.state())
