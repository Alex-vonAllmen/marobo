#!/usr/bin/env python3
"""MaRobo's head (mission 5): her faces, following a face, the game controller.

Part of the bridge (bridge.py loads it). The Uno moves the servos and guards
their limits (firmware/README.md); this file decides where the head should go.

  Faces      Three poses she invents on the page head.html, each with a name,
             a picture and a speed. Kept in ~/marobo/data/head.json.
  Following  With following on, this file listens to the eye (eye_stream.py,
             /faces) and turns the head so that the biggest face stays in the
             middle of the picture. Only face positions arrive here, no picture.
  Controller Buttons play the faces and sounds, one is held for talking, the left stick
             turns the head (gamepad.py), or the right one when he can drive (drive.py). Other parts add what a button can do with
             add_button().

Pages talk to it in two ways:
  WebSocket /ws, lines that start with # (all other lines go to the Uno):
      #FACE 2            play face 2. The Uno answers OK POSE ..., DONE POSE
      #REST              all servos to their rest position
      #FOLLOW ON | OFF
    and it tells every page when something changed:
      #HEAD {"follow": false, "sees": false, "awake": true, "pose": [...], ...}
  HTTP:
      GET /api/head                 the same state, with faces and settings
      PUT /api/head/face/<1..3>     {"name", "icon", "speed", "pose": [5 numbers]}
      PUT /api/head/settings        {"follow": {"turn": 1 | -1, "nod": 1 | 0 | -1},
                                     "flip": {"EYER": true}}

MIT licence, written from scratch for this project.
"""
import asyncio
import json
import logging
import os
import time

from aiohttp import ClientError, ClientSession, ClientTimeout, web

from gamepad import Gamepad
from store import load_json, save_json

log = logging.getLogger('marobo-bridge')

SERVOS = ('HEAD', 'NECKT', 'NECKB', 'EYER', 'EYEL')
SPEEDS = {'slow': 1600, 'normal': 800, 'fast': 350}      # milliseconds for the move into a face
ICONS = ('happy', 'sad', 'curious', 'sleepy', 'angry', 'love', 'silly', 'star')
FACES = 3

# The camera sees 66 degrees from left to right and 41 from top to bottom.
VIEW_ACROSS, VIEW_DOWN = 66.0, 41.0
DEAD_ACROSS, DEAD_DOWN = 0.06, 0.08    # a face this close to the middle is "in the middle"
GAIN = 0.2                             # share of the error corrected per picture
LOST_AFTER = 3.0                       # seconds without a face before the head goes back
BACK_STEP = 0.8                        # degrees per picture on the way back to rest
STICK_ACROSS, STICK_DOWN = 4.0, 3.0    # degrees per tenth of a second at full stick

DEFAULTS = {
    'faces': [{'name': '', 'icon': icon, 'speed': 'normal', 'pose': None}
              for icon in ('sad', 'curious', 'happy')],
    'settings': {
        # 1 or -1: which way the head turns towards a face. nod 0: the head does not nod along.
        'follow': {'turn': 1, 'nod': 0},
        # servo name -> True: her slider for it works the other way round (page only)
        'flip': {},
        # Linux button name -> what it does. gamepad.py prints the names of a controller.
        # PAD_... is the cross on the left, TRIGGER_... the lower shoulder buttons.
        'buttons': {'BTN_WEST': 'face1', 'BTN_NORTH': 'face2', 'BTN_EAST': 'face3',
                    'BTN_SOUTH': 'rest', 'BTN_START': 'follow', 'BTN_SELECT': 'relax',
                    'PAD_UP': 'sound1', 'PAD_RIGHT': 'sound2', 'PAD_DOWN': 'sound3', 'PAD_LEFT': 'sound4',
                    'BTN_TL': 'talk', 'BTN_TR': 'program1', 'BTN_TL2': 'program2', 'TRIGGER_L': 'program2',
                    'BTN_TR2': 'program3', 'TRIGGER_R': 'program3'},
        'controller': '',   # part of the controller's name, if more than one is paired
    },
}
ACTIONS = ('face1', 'face2', 'face3', 'rest', 'follow', 'relax', 'talk', 'nothing',
           'sound1', 'sound2', 'sound3', 'sound4', 'sound5', 'sound6',
           'program1', 'program2', 'program3')


def clean_face(old, new):
    """A face as it may be stored: only known fields, only sane values."""
    face = dict(old)
    if isinstance(new.get('name'), str):
        face['name'] = new['name'].strip()[:24]
    if new.get('icon') in ICONS:
        face['icon'] = new['icon']
    if new.get('speed') in SPEEDS:
        face['speed'] = new['speed']
    if 'pose' in new:
        pose = new['pose']
        if pose is None:
            face['pose'] = None
        elif (isinstance(pose, list) and len(pose) == len(SERVOS)
              and all(isinstance(v, (int, float)) and 0 <= v <= 180 for v in pose)):
            face['pose'] = [int(round(v)) for v in pose]
        else:
            raise ValueError('pose must be 5 numbers from 0 to 180')
    return face


class Head:
    def __init__(self, bridge, data_dir, eye_url, use_gamepad=True):
        self.bridge = bridge
        self.loop = bridge.loop
        self.file = os.path.join(data_dir, 'head.json')
        self.eye_url = eye_url
        self.faces = [dict(f) for f in DEFAULTS['faces']]
        self.settings = json.loads(json.dumps(DEFAULTS['settings']))
        self.load()

        self.limits = {}                 # name -> (lowest, rest, highest), from the Uno
        self.pose = [90] * len(SERVOS)   # where the Uno was last sent
        self.awake = False
        self.driver = None               # servo driver found? None: not asked yet
        self.follow = False
        self.eye = None                  # eye reachable? None: not tried
        self.sees = False
        self.controller = None
        self.follow_task = None
        self.turn = self.nod = 90.0
        self.last_seen = 0.0
        self.last_look = None
        self.last_state = None
        self.asked_at = 0.0
        self.told_at = 0.0

        self.jobs = {}                   # what the other parts do on a button: name -> (down, up)
        self.on_rest = []                # what else ends when she presses the rest button
        self.held = set()                # jobs whose button is down
        self.right_stick = False         # True when the left stick is for driving
        self.gamepad = None
        if use_gamepad:
            self.gamepad = Gamepad(
                lambda names: self.loop.call_soon_threadsafe(self.button, names),
                lambda name: self.loop.call_soon_threadsafe(self.controller_changed, name),
                self.settings.get('controller') or None,
                on_release=lambda names: self.loop.call_soon_threadsafe(self.button_up, names))
            self.gamepad.start()
            self.loop.create_task(self.stick_loop())

    # ---- her faces and the settings, on disk

    def load(self):
        data = load_json(self.file, {}, log)
        if not isinstance(data, dict):
            return
        for i, stored in enumerate(data.get('faces', [])[:FACES]):
            try:
                self.faces[i] = clean_face(self.faces[i], stored)
            except (ValueError, AttributeError):
                pass
        stored = data.get('settings', {})
        if isinstance(stored, dict):
            self.apply_settings(stored)

    def save(self):
        save_json(self.file, {'faces': self.faces, 'settings': self.settings})

    def apply_settings(self, new):
        follow = new.get('follow', {})
        if isinstance(follow, dict):
            if follow.get('turn') in (1, -1):
                self.settings['follow']['turn'] = follow['turn']
            if follow.get('nod') in (1, 0, -1):
                self.settings['follow']['nod'] = follow['nod']
        flip = new.get('flip')
        if isinstance(flip, dict):
            self.settings['flip'] = {n: True for n in SERVOS if flip.get(n) is True}
        buttons = new.get('buttons')
        if isinstance(buttons, dict) and all(isinstance(k, str) and v in ACTIONS for k, v in buttons.items()):
            self.settings['buttons'].update(buttons)      # buttons that are not named keep their job
        if isinstance(new.get('controller'), str):
            self.settings['controller'] = new['controller'][:40]

    # ---- state for the pages

    def state(self, full=False):
        s = {'follow': self.follow, 'eye': self.eye, 'sees': self.sees, 'awake': self.awake,
             'driver': self.driver, 'pose': self.pose, 'controller': self.controller,
             'limits': {n: list(v) for n, v in self.limits.items()},
             'faces': self.faces}
        if full:
            s.update(settings=self.settings, servos=SERVOS, icons=ICONS, speeds=SPEEDS, uno=self.bridge.ready)
        return s

    def state_line(self):
        return '#HEAD ' + json.dumps(self.state(), separators=(',', ':'))

    def publish(self):
        line = self.state_line()
        if line != self.last_state:
            self.last_state = line
            self.bridge.broadcast(line)

    # ---- to the Uno

    def send(self, line):
        return self.bridge.write_line(line)

    def rest_of(self, i):
        return self.limits.get(SERVOS[i], (0, 90, 180))[1]

    def clamp(self, i, deg):
        lo, _, hi = self.limits.get(SERVOS[i], (0, 90, 180))
        return max(lo, min(hi, deg))

    def play(self, n):
        """Play face n (1 to 3). False if she has not saved it yet."""
        face = self.faces[n - 1]
        if not face['pose']:
            return False
        self.send('POSE %s %d' % (' '.join(str(v) for v in face['pose']), SPEEDS[face['speed']]))
        return True

    def rest(self):
        self.send('POSE %s %d' % (' '.join(str(self.rest_of(i)) for i in range(len(SERVOS))), SPEEDS['normal']))

    def relax(self):
        self.set_follow(False)
        self.send('RELAX')

    def look(self, turn, nod):
        """Head and neck top to a new place, quietly. Only sent when it changed."""
        target = (int(round(self.clamp(0, turn))), int(round(self.clamp(1, nod))))
        if target != self.last_look:
            self.last_look = target
            self.pose[0], self.pose[1] = target
            self.awake = True
            self.send('LOOK %d %d' % target)
            if time.monotonic() - self.told_at > 0.3:      # the pages show where the head is, three times a second
                self.told_at = time.monotonic()
                self.publish()

    # ---- from the Uno and from the pages

    def uno_ready(self):
        """The serial port is open and the Uno has started: ask for its limits and state."""
        self.awake = False
        self.driver = None
        if time.monotonic() - self.asked_at > 1.0:      # READY and the bridge both report a start
            self.asked_at = time.monotonic()
            self.send('LIMITS')
            self.send('HSTATUS')

    def uno_gone(self):
        self.set_follow(False)
        self.awake = False
        self.driver = None
        self.publish()

    def uno_line(self, line):
        """Every line the Uno says passes here."""
        words = line.split()
        if words[:1] == ['OK']:
            words = words[1:]
        if not words:
            return
        try:
            if words[0] == 'LIMIT' and len(words) == 5 and words[1] in SERVOS:
                self.limits[words[1]] = tuple(int(w) for w in words[2:5])
            elif words[0] == 'POSE' and len(words) == 6:
                self.pose = [int(w) for w in words[1:6]]
                self.turn, self.nod = float(self.pose[0]), float(self.pose[1])
                self.last_look = None
                self.awake, self.driver = True, True
            elif words[0] in SERVOS and len(words) == 2:
                self.set_servo(words[0], int(words[1]))
            elif words[0] == 'RAW' and len(words) == 3 and words[1] in SERVOS:
                self.set_servo(words[1], int(words[2]))
            elif words[0] == 'HSTATUS' and len(words) == 8:
                self.driver = words[1] == 'PCA'
                self.awake = words[2] == 'AWAKE'
                self.pose = [int(w) for w in words[3:8]]
                self.turn, self.nod = float(self.pose[0]), float(self.pose[1])
            elif words[0] == 'RELAX':
                self.awake = False
                self.set_follow(False)
            elif words[0] == 'READY':
                self.set_follow(False)
                self.uno_ready()
            elif line.startswith('ERR no servo driver'):
                self.driver = False
                self.awake = False
                self.set_follow(False)
            else:
                return
        except ValueError:
            return
        self.publish()

    def set_servo(self, name, deg):
        i = SERVOS.index(name)
        self.pose[i] = deg
        if i == 0:
            self.turn = float(deg)
        if i == 1:
            self.nod = float(deg)
        self.last_look = None
        self.awake, self.driver = True, True

    def page_line(self, line):
        """A line a page sends to the Uno. A page that moves the head by hand ends following."""
        words = line.upper().split()
        if words[:1] == ['LOOK'] and len(words) in (3, 6):
            try:
                values = [int(w) for w in words[1:]]
            except ValueError:
                return
            for i, v in enumerate(values):
                self.pose[i] = self.clamp(i, v)
            self.turn, self.nod = float(self.pose[0]), float(self.pose[1])
            self.last_look = None
            self.awake = True
            if self.follow:
                self.set_follow(False)

    async def command(self, line, ws):
        """A line from a page that starts with #. False if it is not for the head."""
        words = line.upper().split()
        if words[0] == '#FACE' and len(words) == 2 and words[1] in ('1', '2', '3'):
            if not self.bridge.ready:
                await ws.send_str('ERR not sent, Uno not ready')
            elif not self.play(int(words[1])):
                await ws.send_str('ERR face %s is empty' % words[1])
        elif words[0] == '#REST':
            self.rest()
        elif words[0] == '#FOLLOW' and words[1:] in (['ON'], ['OFF']):
            self.set_follow(words[1] == 'ON')
        else:
            return False
        return True

    # ---- the game controller

    def add_button(self, job, down, up=None):
        """Another part takes over what a button with this job does."""
        self.jobs[job] = (down, up)

    def controller_changed(self, name):
        self.controller = name
        if name is None:                     # switched off with a button held: let go of it
            for job in list(self.held):
                self.let_go(job)
        self.publish()

    def job_of(self, names):
        return next((self.settings['buttons'][n] for n in names if n in self.settings['buttons']), None)

    def button_up(self, names):
        self.let_go(self.job_of(names))

    def let_go(self, job):
        if job in self.held:
            self.held.discard(job)
            up = self.jobs.get(job, (None, None))[1]
            if up:
                up()

    def button(self, names):
        action = self.job_of(names)
        log.info('controller button %s: %s', '/'.join(names), action or 'nothing')
        if action in ('face1', 'face2', 'face3'):
            if not self.play(int(action[-1])):
                log.info('face %s is empty', action[-1])
        elif action == 'rest':
            for stop in self.on_rest:
                stop()
            self.rest()
        elif action in self.jobs:
            self.held.add(action)
            self.jobs[action][0]()
        elif action == 'follow':
            self.set_follow(not self.follow)
        elif action == 'relax':
            self.relax()

    async def stick_loop(self):
        """The left stick turns the head while it is not following. When he can drive, the right one does."""
        while True:
            await asyncio.sleep(0.1)
            x, y = self.gamepad.stick2 if self.right_stick else self.gamepad.stick
            if (x or y) and not self.follow and self.bridge.ready and self.awake:
                self.turn = self.clamp(0, self.turn + x * STICK_ACROSS * self.settings['follow']['turn'])
                self.nod = self.clamp(1, self.nod - y * STICK_DOWN * (self.settings['follow']['nod'] or 1))
                self.look(self.turn, self.nod)

    # ---- following a face

    def set_follow(self, on):
        if on == self.follow:
            return
        self.follow = on
        self.sees = False
        if on:
            if not self.awake:
                self.rest()               # wakes the servos
            self.last_seen = time.monotonic()
            self.last_look = None
            self.follow_task = self.loop.create_task(self.follow_loop())
        elif self.follow_task:
            self.follow_task.cancel()
            self.follow_task = None
        log.info('following %s', 'on' if on else 'off')
        self.publish()

    async def follow_loop(self):
        timeout = ClientTimeout(total=None, sock_connect=3, sock_read=15)
        while self.follow:
            try:
                async with ClientSession(timeout=timeout) as session:
                    async with session.get(self.eye_url) as answer:
                        async for raw in answer.content:
                            line = raw.decode('utf-8', 'replace').strip()
                            if line.startswith('data:'):
                                self.follow_step(json.loads(line[5:]))
            except asyncio.CancelledError:
                raise
            except (ClientError, asyncio.TimeoutError, OSError, ValueError) as e:
                log.warning('cannot hear the eye at %s: %s', self.eye_url, e)
            if self.eye is not False:
                self.eye, self.sees = False, False
                self.publish()
            await asyncio.sleep(2)

    def follow_step(self, event):
        """One picture's worth of following: nudge the head towards the biggest face."""
        now = time.monotonic()
        eye_ok = bool(event.get('detector'))
        sees = bool(event.get('found') and event.get('faces'))
        if (eye_ok, sees) != (self.eye, self.sees):
            self.eye, self.sees = eye_ok, sees
            self.publish()
        if not self.bridge.ready or not self.awake:
            return
        turn_way = self.settings['follow']['turn']
        nod_way = self.settings['follow']['nod']
        if sees:
            self.last_seen = now
            face = event['faces'][0]
            off_x = face['x'] + face['w'] / 2 - 0.5
            off_y = face['y'] + face['h'] / 2 - 0.5
            if abs(off_x) > DEAD_ACROSS:
                self.turn += turn_way * GAIN * off_x * VIEW_ACROSS
            if nod_way and abs(off_y) > DEAD_DOWN:
                self.nod += nod_way * GAIN * off_y * VIEW_DOWN
        elif now - self.last_seen > LOST_AFTER:
            for i, name in ((0, 'turn'), (1, 'nod')):       # nobody there: slowly back to rest
                value, home = getattr(self, name), self.rest_of(i)
                step = max(-BACK_STEP, min(BACK_STEP, home - value))
                setattr(self, name, value + step)
        self.turn, self.nod = self.clamp(0, self.turn), self.clamp(1, self.nod)
        self.look(self.turn, self.nod)

    # ---- HTTP

    def routes(self):
        return [web.get('/api/head', self.http_state),
                web.put('/api/head/face/{n}', self.http_face),
                web.put('/api/head/settings', self.http_settings)]

    async def http_state(self, request):
        return web.json_response(self.state(full=True), headers={'Cache-Control': 'no-store'})

    async def http_face(self, request):
        n = request.match_info['n']
        if n not in ('1', '2', '3'):
            raise web.HTTPNotFound()
        try:
            new = await request.json()
            if not isinstance(new, dict):
                raise ValueError('expected an object')
            self.faces[int(n) - 1] = clean_face(self.faces[int(n) - 1], new)
        except ValueError as e:
            raise web.HTTPBadRequest(text=str(e))
        self.save()
        log.info('face %s saved: %s', n, self.faces[int(n) - 1])
        self.publish()
        return web.json_response(self.faces[int(n) - 1])

    async def http_settings(self, request):
        try:
            new = await request.json()
            if not isinstance(new, dict):
                raise ValueError('expected an object')
        except ValueError as e:
            raise web.HTTPBadRequest(text=str(e))
        self.apply_settings(new)
        self.save()
        self.publish()
        return web.json_response(self.settings)
