#!/usr/bin/env python3
"""MaRobo's bridge on the Raspberry Pi.

Serves the website (block editor and head page included) and passes text lines
between the browser and the Arduino Uno on USB:

    browser  --WebSocket /ws-->  bridge  --serial 115200-->  Uno

One WebSocket message is one line. Lines from the Uno go to every open page.
Lines starting with "#BRIDGE" come from the bridge itself:

    #BRIDGE UNO-READY <device>   the port is open and the Uno has booted
    #BRIDGE UNO-MISSING          no Uno found, the bridge keeps looking

The bridge is also the place where MaRobo's other parts live. Each one is a module
with its own page lines (they start with "#" and do not go to the Uno), its own state
line for the pages and its own addresses under /api:

    head.py    her faces, following a face, the game controller      #HEAD {...}
    sound.py   her six sounds, playing and recording                 #SOUND {...}
    voice.py   listening and answering, with the brain at home       #VOICE {...}
    teach.py   her toys; the eye service does the learning           /api/toys
    programs.py  her block programs, kept and run here               #PROG {...}
    drive.py   driving, and coming to her                            #DRIVE {...}

What MaRobo can do is one list, actions.py. abilities.py fills it.

GET /bridge.json tells the page it is served by the bridge.
Every line in both directions is logged: journalctl -u marobo-bridge -f
(LOOK, DRIVE and DSTATUS lines, which come many times a second, only with --verbose.)

MIT licence, written from scratch for this project.
"""
import argparse
import asyncio
import glob
import json
import logging
import os
import re
import threading

import serial
from aiohttp import web, WSMsgType

from trouble import UnoTrouble

BAUD = 115200
BOOT_SECONDS = 2.5          # the Uno resets when the port opens
MAX_LINE = 46               # the Uno's line buffer holds 47 characters
log = logging.getLogger('marobo-bridge')


def find_uno(preferred=None):
    if preferred:
        return preferred if os.path.exists(preferred) else None
    for pattern in ('/dev/serial/by-id/*Arduino*', '/dev/serial/by-id/*', '/dev/ttyACM*', '/dev/ttyUSB*'):
        found = sorted(glob.glob(pattern))
        if found:
            return found[0]
    return None


class Bridge:
    def __init__(self, loop, device=None):
        self.loop = loop
        self.device_pref = device
        self.ser = None
        self.device = None
        self.ready = False
        self.clients = set()
        self.write_lock = threading.Lock()
        self.head = None            # head.Head, set in main()
        self.drive = None           # drive.Drive, set in main()
        self.parts = []             # head and the other modules
        self.waiting = []           # (pattern, future): who waits for which answer of the Uno
        self.tasks = set()

    # ---- helpers for the parts

    def background(self, coroutine):
        """Runs something on the side. Keeps hold of it, so that Python does not drop it."""
        task = self.loop.create_task(coroutine)
        self.tasks.add(task)
        task.add_done_callback(self.task_done)
        return task

    def task_done(self, task):
        self.tasks.discard(task)
        if not task.cancelled() and task.exception():
            log.error('something went wrong', exc_info=task.exception())

    async def json_of(self, request):
        """The body of a request as a dictionary."""
        try:
            data = await request.json()
        except ValueError as e:
            raise web.HTTPBadRequest(text=str(e))
        if not isinstance(data, dict):
            raise web.HTTPBadRequest(text='expected an object')
        return data

    async def ask(self, line, done, seconds=4.0):
        """Sends a line to the Uno and waits for the answer that matches `done`, like
        r'DONE POSE'. Returns that line. Raises UnoTrouble on ERR, silence or no Uno."""
        future = self.loop.create_future()
        entry = (re.compile(done), future)
        self.waiting.append(entry)
        try:
            if not self.write_line(line):
                raise UnoTrouble('Uno not ready')
            return await asyncio.wait_for(future, seconds)
        except asyncio.TimeoutError:
            raise UnoTrouble('no answer to ' + line)
        finally:
            if entry in self.waiting:
                self.waiting.remove(entry)

    def uno_line(self, line):
        """Every line from the Uno, in the main loop."""
        for entry in list(self.waiting):
            pattern, future = entry
            if future.done():
                continue
            if pattern.match(line):
                future.set_result(line)
            elif line.startswith(('ERR', 'READY')) or line == 'MODE KNOB':     # the knob has taken over
                future.set_exception(UnoTrouble(line))
        for part in (self.head, self.drive):
            if part:
                part.uno_line(line)

    def uno_ready(self):
        for part in (self.head, self.drive):
            if part:
                part.uno_ready()

    def uno_gone(self):
        for part in (self.head, self.drive):
            if part:
                part.uno_gone()

    # ---- to the browsers

    def broadcast(self, line):
        for ws in list(self.clients):
            if not ws.closed:
                asyncio.run_coroutine_threadsafe(ws.send_str(line), self.loop)

    def status_line(self):
        return '#BRIDGE UNO-READY %s' % self.device if self.ready else '#BRIDGE UNO-MISSING'

    # ---- serial side, in its own thread

    def serial_thread(self):
        announced_missing = False
        while True:
            dev = find_uno(self.device_pref)
            if not dev:
                if not announced_missing:
                    log.info('no Uno found, waiting')
                    self.broadcast('#BRIDGE UNO-MISSING')
                    announced_missing = True
                threading.Event().wait(2.0)
                continue
            try:
                ser = serial.Serial(dev, BAUD, timeout=0.5)
            except (serial.SerialException, OSError) as e:
                log.warning('cannot open %s: %s', dev, e)
                threading.Event().wait(2.0)
                continue
            announced_missing = False
            self.ser, self.device = ser, dev
            log.info('opened %s, waiting for the Uno to boot', dev)
            threading.Event().wait(BOOT_SECONDS)
            self.ready = True
            self.broadcast(self.status_line())
            self.loop.call_soon_threadsafe(self.uno_ready)
            buf = b''
            try:
                while True:
                    # read what is there, at least one byte: read(64) would wait for 64
                    # bytes or the 0.5 s timeout and hold every answer back
                    chunk = ser.read(ser.in_waiting or 1)
                    if not chunk:
                        continue
                    buf += chunk
                    while b'\n' in buf:
                        raw, buf = buf.split(b'\n', 1)
                        line = raw.decode('ascii', 'replace').strip()
                        if line:
                            log.log(logging.DEBUG if line.startswith('DSTATUS') else logging.INFO, '< %s', line)
                            self.broadcast(line)
                            self.loop.call_soon_threadsafe(self.uno_line, line)
            except (serial.SerialException, OSError) as e:
                log.warning('lost %s: %s', dev, e)
            finally:
                self.ready = False
                self.ser = None
                try:
                    ser.close()
                except Exception:
                    pass
                self.broadcast('#BRIDGE UNO-MISSING')
                self.loop.call_soon_threadsafe(self.uno_gone)
                announced_missing = True
                threading.Event().wait(1.0)

    def write_line(self, line):
        if not self.ready or self.ser is None:
            return False
        line = line.strip()
        if not line or len(line) > MAX_LINE or not line.isprintable():
            return False
        with self.write_lock:
            try:
                self.ser.write((line + '\n').encode('ascii', 'replace'))
            except (serial.SerialException, OSError) as e:
                log.warning('write failed: %s', e)
                return False
        log.log(logging.DEBUG if line.upper().startswith(('LOOK', 'DRIVE', 'DSTATUS')) else logging.INFO, '> %s', line)
        return True


@web.middleware
async def only_our_pages(request, handler):
    """Any website open in a browser at home could try to talk to marobo.local. Browsers say
    which site a request comes from: only pages that MaRobo served himself get through."""
    origin = request.headers.get('Origin')
    if origin and origin.split('://', 1)[-1] != request.host:
        log.warning('refused %s from %s', request.path, origin[:80])
        raise web.HTTPForbidden(text='only pages from MaRobo himself')
    return await handler(request)


async def handle_ws(request):
    bridge = request.app['bridge']
    ws = web.WebSocketResponse(heartbeat=20)
    await ws.prepare(request)
    bridge.clients.add(ws)
    log.info('page connected from %s (%d open)', request.remote, len(bridge.clients))
    await ws.send_str(bridge.status_line())
    for part in bridge.parts:
        await ws.send_str(part.state_line())
    try:
        async for msg in ws:
            if msg.type == WSMsgType.TEXT:
                line = msg.data.strip()
                if line.startswith('#'):
                    known = False
                    for part in bridge.parts if len(line) <= MAX_LINE else []:
                        known = await part.command(line, ws)
                        if known:
                            break
                    if not known:
                        await ws.send_str('ERR unknown command for the bridge')
                elif not bridge.write_line(line):
                    await ws.send_str('ERR not sent, Uno not ready')
                elif bridge.head:
                    bridge.head.page_line(line)
            elif msg.type == WSMsgType.ERROR:
                break
    finally:
        bridge.clients.discard(ws)
        for part in bridge.parts:
            if hasattr(part, 'page_gone'):
                await part.page_gone(ws)
        log.info('page disconnected (%d open)', len(bridge.clients))
    return ws


async def handle_info(request):
    bridge = request.app['bridge']
    return web.json_response({'bridge': True, 'uno': bridge.ready, 'device': bridge.device})


async def handle_index(request):
    raise web.HTTPFound('/blocks.html')


def main():
    ap = argparse.ArgumentParser(description="MaRobo's bridge: website plus serial to the Uno")
    ap.add_argument('--site', default=os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'site'))
    ap.add_argument('--port', type=int, default=8080)
    ap.add_argument('--device', default=None, help='serial device, default: first Arduino found')
    ap.add_argument('--data', default=os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'data'),
                    help='folder for what she made (faces, sounds), default: ../data')
    ap.add_argument('--eye', default='http://127.0.0.1:8000/faces',
                    help='where eye_stream.py tells about faces, for following')
    ap.add_argument('--no-gamepad', action='store_true', help='do not look for a game controller')
    ap.add_argument('--verbose', action='store_true', help='log LOOK, DRIVE and DSTATUS lines too')
    args = ap.parse_args()
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO, format='%(asctime)s %(message)s')
    for noisy in ('asyncio', 'aiohttp.access', 'aiohttp.server', 'aiohttp.client'):
        logging.getLogger(noisy).setLevel(logging.INFO)

    site = os.path.abspath(args.site)
    if not os.path.isfile(os.path.join(site, 'blocks.html')):
        raise SystemExit('site folder not found: %s' % site)

    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    bridge = Bridge(loop, args.device)
    data = os.path.abspath(args.data)
    os.makedirs(data, exist_ok=True)
    from abilities import add_abilities   # here, so that the event loop exists
    from actions import Actions
    from drive import Drive
    from head import Head
    from programs import Programs
    from sound import Sound
    from teach import Teach
    from voice import Voice
    actions = Actions()
    bridge.head = head = Head(bridge, data, args.eye, use_gamepad=not args.no_gamepad)
    sound = Sound(bridge, data)
    voice = Voice(bridge, data, sound, actions)
    teach = Teach(bridge, data, args.eye, sound, voice)
    programs = Programs(bridge, data, args.eye, head, sound, voice)
    bridge.drive = drive = Drive(bridge, data, args.eye, head)
    bridge.parts = [head, sound, voice, teach, programs, drive]
    add_abilities(actions, bridge, head, sound, voice, teach, programs, drive)
    threading.Thread(target=bridge.serial_thread, daemon=True).start()

    app = web.Application(client_max_size=1024 ** 2, middlewares=[only_our_pages])
    app['bridge'] = bridge
    for part in bridge.parts:
        app.router.add_routes(part.routes())
    app.router.add_get('/ws', handle_ws)
    app.router.add_get('/bridge.json', handle_info)
    app.router.add_get('/', handle_index)
    app.router.add_static('/', site, show_index=False)
    runner = web.AppRunner(app)
    loop.run_until_complete(runner.setup())
    loop.run_until_complete(web.TCPSite(runner, port=args.port).start())
    log.info('serving %s on port %d', site, args.port)
    try:
        loop.run_forever()
    finally:
        loop.run_until_complete(runner.cleanup())


if __name__ == '__main__':
    main()
