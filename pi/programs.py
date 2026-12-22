#!/usr/bin/env python3
"""Her block programs, kept and run on the Pi.

Until mission 5 a program lived in the browser and stopped when the tablet went to sleep.
Now the block editor sends it here. The Pi keeps six of them and runs them itself. They
start from the page, with a button on the controller, or when she asks him ("Mach deinen
Tanz!"), and they go on when the page is closed.

A program has one or more scripts, each under a hat:
    {"when": "start", "steps": [...]}                  runs when the program starts
    {"when": "sees", "what": "face", "steps": [...]}   runs each time he begins to see that
With a "sees" script the program stays awake after the start script and waits. One script
runs at a time. What he sees while busy is not saved up.

Steps:
    arm up side | face n | sound n | say text | look where | gesture yes | follow on
    wait ms | wait_for what | repeat times steps | if what steps else
    drive forward dots | turn right dots                  (from drive.py, 1 to 3 dots)
"what" is "face" for any face or the number of one of her toys ("t3"). "id" is the block
on the page, so that it can light up while it runs.

data/programs/1.json to 6.json     {"name", "icon", "blocks" (for the editor), "scripts"}

Pages (WebSocket /ws):
    #RUN 2             run program 2 as it is kept
    #HALT              stop the running program
HTTP:
    GET    /api/programs           which places are taken, also sent to all pages as "#PROG {...}"
    GET    /api/programs/<1..6>    one program with its blocks
    PUT    /api/programs/<1..6>    keep it, or only a new name or picture
    DELETE /api/programs/<1..6>
    POST   /api/programs/run       {"scripts": [...], "n": 2} run what is on the page now

MIT licence, written from scratch for this project.
"""
import asyncio
import json
import logging
import os
import re
import time

from aiohttp import ClientError, ClientSession, ClientTimeout, web

from head import SPEEDS
from store import load_json, save_json
from trouble import UnoTrouble

log = logging.getLogger('marobo-bridge')

SLOTS = 6
ICONS = ('dance', 'wave', 'moon', 'party', 'ghost', 'rocket', 'flower', 'music')
LONGEST = 600                # seconds; after that a program ends by itself
MOST_STEPS, DEEPEST = 200, 8
WHERE = {'left': (1, 0), 'right': (-1, 0), 'up': (0, -1), 'down': (0, 1), 'middle': (0, 0)}
SEEN = re.compile(r'(face|t[1-9]\d{0,3})$')


class Broken(ValueError):
    """Not a program."""


# ------------------------------------------------------------- only sane programs get in

def number(step, key, lo, hi):
    v = step.get(key)
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi:
        raise Broken('%s must be %s to %s' % (key, lo, hi))
    return int(v)


def seen(value):
    if not isinstance(value, str) or not SEEN.match(value):
        raise Broken('he cannot see %r' % (value,))
    return value


def clean_steps(steps, count, depth=0):
    if not isinstance(steps, list) or depth > DEEPEST:
        raise Broken('steps must be a list, not nested too deep')
    out = []
    for step in steps:
        count[0] += 1
        if count[0] > MOST_STEPS or not isinstance(step, dict):
            raise Broken('too many steps')
        do = step.get('do')
        if do not in STEPS:
            raise Broken('unknown step %r' % (do,))
        clean = {'do': do, 'id': str(step.get('id', ''))[:40]}
        clean.update(STEPS[do](step))
        for key in ('steps', 'else'):
            if do in ('repeat', 'if') and (key == 'steps' or do == 'if'):
                clean[key] = clean_steps(step.get(key, []), count, depth + 1)
        out.append(clean)
    return out


# What each step needs besides its name. Other parts can add steps with add_step().
STEPS = {
    'arm': lambda s: {'up': s.get('up') is True, 'side': s['side'] if s.get('side') in ('left', 'right') else 'both'},
    'face': lambda s: {'n': number(s, 'n', 1, 3)},
    'sound': lambda s: {'n': number(s, 'n', 1, 6)},
    'say': lambda s: {'text': ' '.join(str(s.get('text', '')).split())[:120]},
    'look': lambda s: {'where': s['where'] if s.get('where') in WHERE else 'middle'},
    'gesture': lambda s: {'yes': s.get('yes') is True},
    'follow': lambda s: {'on': s.get('on') is True},
    'wait': lambda s: {'ms': number(s, 'ms', 0, 10000)},
    'wait_for': lambda s: {'what': seen(s.get('what'))},
    'repeat': lambda s: {'times': None if s.get('times') is None else number(s, 'times', 1, 100)},
    'if': lambda s: {'what': seen(s.get('what'))},
}


def clean_scripts(scripts):
    if not isinstance(scripts, list) or len(scripts) > 10:
        raise Broken('scripts must be a list')
    count, out = [0], []
    for script in scripts:
        if not isinstance(script, dict) or script.get('when') not in ('start', 'sees'):
            raise Broken('a script needs a hat')
        clean = {'when': script['when'], 'id': str(script.get('id', ''))[:40],
                 'steps': clean_steps(script.get('steps', []), count)}
        if script['when'] == 'sees':
            clean['what'] = seen(script.get('what'))
        out.append(clean)
    return out


def looks_for(scripts):
    """Everything a program wants to see: {"face", "t3"}."""
    found = set()

    def walk(steps):
        for step in steps:
            if 'what' in step:
                found.add(step['what'])
            walk(step.get('steps', []))
            walk(step.get('else', []))
    for script in scripts:
        if 'what' in script:
            found.add(script['what'])
        walk(script['steps'])
    return found


# ------------------------------------------------------------------------- his eyes

class Sight:
    """What he sees right now, for as long as a program needs to know."""

    def __init__(self, bridge, eye):
        self.bridge = bridge
        self.eye = eye                    # http://127.0.0.1:8000
        self.now = set()                  # {"face", "t3"}
        self.news = asyncio.Event()
        self.tasks = []
        self.quiet = []                   # streams that have not said anything yet

    def open(self, wanted):
        self.close()
        if 'face' in wanted:
            self.tasks.append(self.bridge.background(self.listen('/faces', self.face)))
        if wanted - {'face'}:
            self.tasks.append(self.bridge.background(self.listen('/toys/guesses', self.toy)))

    def close(self):
        for task in self.tasks:
            task.cancel()
        self.tasks, self.quiet = [], []
        self.now = set()

    async def first_look(self):
        """Waits until he has looked at all, so that "if he sees" does not ask closed eyes."""
        for said in self.quiet:
            try:
                await asyncio.wait_for(said.wait(), 3)
            except asyncio.TimeoutError:
                pass
        self.quiet = []

    async def listen(self, path, take):
        said = asyncio.Event()
        self.quiet.append(said)
        while True:
            try:
                async with ClientSession(timeout=ClientTimeout(total=None, sock_connect=3, sock_read=15)) as session:
                    async with session.get(self.eye + path) as answer:
                        async for raw in answer.content:
                            if raw.startswith(b'data:'):
                                self.update(take(json.loads(raw[5:])))
                                said.set()
            except (ClientError, asyncio.TimeoutError, OSError, ValueError) as e:
                log.warning('cannot hear the eye: %s', e or type(e).__name__)
            await asyncio.sleep(2)

    def face(self, event):
        return (self.now - {'face'}) | ({'face'} if event.get('found') else set())

    def toy(self, event):
        return (self.now & {'face'}) | ({event['toy']} if event.get('toy') else set())

    def update(self, now):
        if now != self.now:
            self.now = now
            self.news.set()

    async def change(self):
        self.news.clear()
        await self.news.wait()


# ------------------------------------------------------------------------ the module

class Programs:
    def __init__(self, bridge, data_dir, eye_url, head, sound, voice):
        self.bridge = bridge
        self.head = head
        self.sound = sound
        self.voice = voice
        self.moves = self.arm = None              # abilities.py puts them here
        self.folder = os.path.join(data_dir, 'programs')
        self.sight = Sight(bridge, eye_url.rsplit('/', 1)[0])
        self.extra = {}                           # steps that other parts have added
        self.places = [self.read(n) for n in range(1, SLOTS + 1)]
        self.task = None
        self.running = None                       # number of the program, 0: only on the page
        self.block = ''
        self.why = ''
        self.last_state = None

    # ---- her programs on the card

    def path(self, n):
        return os.path.join(self.folder, '%d.json' % n)

    def read(self, n):
        """One place as it is kept. A broken file counts as empty."""
        stored = load_json(self.path(n), {}, log)
        place = {'name': '', 'icon': ICONS[n - 1], 'blocks': None, 'scripts': []}
        try:
            self.change(place, stored)
        except Broken as e:
            log.warning('program %d is broken: %s', n, e)
        return place

    def change(self, place, new):
        if not isinstance(new, dict):
            raise Broken('expected an object')
        scripts = clean_scripts(new['scripts']) if 'scripts' in new else None
        if isinstance(new.get('name'), str):
            place['name'] = ' '.join(new['name'].split())[:24]
        if new.get('icon') in ICONS:
            place['icon'] = new['icon']
        if 'blocks' in new and (new['blocks'] is None or isinstance(new['blocks'], dict)):
            place['blocks'] = new['blocks']
        if scripts is not None:
            place['scripts'] = scripts

    def there(self, n):
        return any(s['steps'] for s in self.places[n - 1]['scripts'])

    # ---- state for the pages

    def state(self):
        return {'running': self.running, 'block': self.block, 'why': self.why,
                'places': [{'name': p['name'], 'icon': p['icon'], 'there': self.there(i + 1)}
                           for i, p in enumerate(self.places)]}

    def state_line(self):
        return '#PROG ' + json.dumps(self.state(), separators=(',', ':'), ensure_ascii=False)

    def publish(self):
        line = self.state_line()
        if line != self.last_state:
            self.last_state = line
            self.bridge.broadcast(line)

    # ---- start and stop

    def start(self, n=0, scripts=None):
        """Runs program n, or the scripts from the page. False if there is nothing to run."""
        if scripts is None:
            scripts = self.places[n - 1]['scripts']
        if not any(s['steps'] for s in scripts):
            return False
        self.stop()
        log.info('program %s starts', n or 'from the page')
        self.running, self.block, self.why = n, '', ''
        self.task = self.bridge.background(self.run(scripts))
        self.publish()
        return True

    def stop(self, why=''):
        task, self.task = self.task, None
        if task and not task.done():
            task.cancel()
        if self.running is not None:
            log.info('program ends%s', ': ' + why if why else '')
            self.running, self.block, self.why = None, '', why
            self.sight.close()
            for name in self.extra:
                stop = self.extra[name][1]
                if stop:
                    stop()
            self.publish()

    async def run(self, scripts):
        me = asyncio.current_task()
        why = ''
        try:
            async with asyncio.timeout(LONGEST):
                self.sight.open(looks_for(scripts))
                await asyncio.sleep(0)                 # let the eyes start
                for script in scripts:
                    if script['when'] == 'start':
                        await self.steps(script['steps'])
                events = [s for s in scripts if s['when'] == 'sees']
                before = set()
                while events:
                    fresh, before = self.sight.now - before, set(self.sight.now)
                    script = next((s for s in events if s['what'] in fresh), None)
                    if script:
                        await self.steps(script['steps'])
                        self.light('')
                        before = set(self.sight.now)   # what came while he was busy is not saved up
                        continue
                    await self.sight.change()
        except UnoTrouble as e:
            why = 'Uno: %s' % e
        except TimeoutError:
            why = 'ten minutes are over'
        finally:
            if self.task is me:
                self.task = None
                self.stop(why)

    def light(self, block):
        self.block = block
        self.publish()

    async def steps(self, steps):
        for step in steps:
            self.light(step['id'])
            await self.step(step)

    async def step(self, s):
        do = s['do']
        if do == 'arm':
            await self.arm.move(s['up'], s['side'])
        elif do == 'face':
            await self.show_face(s['n'])
        elif do == 'sound':
            await self.sound.play(s['n'])
        elif do == 'say':
            await self.voice.speak(s['text'])
        elif do == 'look':
            await self.with_head(lambda: self.moves.look(*WHERE[s['where']]))
        elif do == 'gesture':
            await self.with_head(self.moves.nod_yes if s['yes'] else self.moves.shake_no)
        elif do == 'follow':
            await self.with_head(None)
            self.head.set_follow(s['on'])
        elif do == 'wait':
            await asyncio.sleep(s['ms'] / 1000)
        elif do == 'wait_for':
            while s['what'] not in self.sight.now:
                await self.sight.change()
        elif do == 'if':
            await self.sight.first_look()
            await self.steps(s['steps'] if s['what'] in self.sight.now else s['else'])
        elif do == 'repeat':
            left = s['times']
            while left is None or left > 0:
                start = time.monotonic()
                await self.steps(s['steps'])
                self.light(s['id'])
                await asyncio.sleep(max(0.01, 0.03 - (time.monotonic() - start)))   # an empty loop must not spin
                left = None if left is None else left - 1
        elif do in self.extra:
            await self.extra[do][0](s)

    async def with_head(self, move):
        if not self.moves.ready():
            raise UnoTrouble('the head is not connected')
        if move:
            await move()

    async def show_face(self, n):
        face = self.head.faces[n - 1]
        if not face['pose']:
            raise UnoTrouble('face %d is empty' % n)
        await self.bridge.ask('POSE %s %d' % (' '.join(str(v) for v in face['pose']), SPEEDS[face['speed']]),
                              r'DONE POSE', 6)

    def add_step(self, name, check, run, stop=None):
        """Another part brings a step of its own: how to check it, how to do it, how to end it."""
        STEPS[name] = check
        self.extra[name] = (run, stop)

    # ---- from the pages

    async def command(self, line, ws):
        words = line.upper().split()
        if words[0] == '#RUN' and len(words) == 2 and words[1].isdigit() and 1 <= int(words[1]) <= SLOTS:
            if not self.start(int(words[1])):
                await ws.send_str('ERR program %s is empty' % words[1])
            return True
        if words == ['#HALT']:
            self.stop()
            return True
        return False

    # ---- HTTP

    def routes(self):
        return [web.get('/api/programs', self.http_state),
                web.post('/api/programs/run', self.http_run),
                web.get('/api/programs/{n:[1-6]}', self.http_get),
                web.put('/api/programs/{n:[1-6]}', self.http_put),
                web.delete('/api/programs/{n:[1-6]}', self.http_delete)]

    async def http_state(self, request):
        return web.json_response(dict(self.state(), icons=ICONS), headers={'Cache-Control': 'no-store'})

    async def http_get(self, request):
        return web.json_response(self.places[int(request.match_info['n']) - 1], headers={'Cache-Control': 'no-store'})

    async def http_put(self, request):
        n = int(request.match_info['n'])
        place = dict(self.places[n - 1])
        try:
            self.change(place, await self.bridge.json_of(request))
        except Broken as e:
            raise web.HTTPBadRequest(text=str(e))
        self.places[n - 1] = place
        save_json(self.path(n), place)
        self.publish()
        return web.json_response(self.state())

    async def http_delete(self, request):
        n = int(request.match_info['n'])
        try:
            os.remove(self.path(n))
        except FileNotFoundError:
            pass
        self.places[n - 1] = self.read(n)
        self.publish()
        return web.json_response(self.state())

    async def http_run(self, request):
        ask = await self.bridge.json_of(request)
        try:
            scripts = clean_scripts(ask.get('scripts'))
        except Broken as e:
            raise web.HTTPBadRequest(text=str(e))
        n = ask.get('n')
        started = self.start(n if isinstance(n, int) and 1 <= n <= SLOTS else 0, scripts)
        return web.json_response({'started': started})
