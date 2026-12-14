#!/usr/bin/env python3
"""MaRobo's bridge on the Raspberry Pi.

Serves the website (block editor and head page included) and passes text lines
between the browser and the Arduino Uno on USB:

    browser  --WebSocket /ws-->  bridge  --serial 115200-->  Uno

One WebSocket message is one line. Lines from the Uno go to every open page.
Lines starting with "#BRIDGE" come from the bridge itself:

    #BRIDGE UNO-READY <device>   the port is open and the Uno has booted
    #BRIDGE UNO-MISSING          no Uno found, the bridge keeps looking

Since mission 5 the bridge also looks after the head (head.py): her faces,
following a face, the game controller. Lines from a page that start with "#"
are for that part and do not go to the Uno, and "#HEAD {...}" lines tell the
pages about it.

GET /bridge.json tells the page it is served by the bridge.
Every line in both directions is logged: journalctl -u marobo-bridge -f
(LOOK lines, which come many times a second, only with --verbose.)

MIT licence, written from scratch for this project.
"""
import argparse
import asyncio
import glob
import json
import logging
import os
import threading

import serial
from aiohttp import web, WSMsgType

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
            if self.head:
                self.loop.call_soon_threadsafe(self.head.uno_ready)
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
                            log.info('< %s', line)
                            self.broadcast(line)
                            if self.head:
                                self.loop.call_soon_threadsafe(self.head.uno_line, line)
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
                if self.head:
                    self.loop.call_soon_threadsafe(self.head.uno_gone)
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
        log.log(logging.DEBUG if line.upper().startswith('LOOK') else logging.INFO, '> %s', line)
        return True


async def handle_ws(request):
    bridge = request.app['bridge']
    ws = web.WebSocketResponse(heartbeat=20)
    await ws.prepare(request)
    bridge.clients.add(ws)
    log.info('page connected from %s (%d open)', request.remote, len(bridge.clients))
    await ws.send_str(bridge.status_line())
    if bridge.head:
        await ws.send_str('#HEAD ' + json.dumps(bridge.head.state(), separators=(',', ':')))
    try:
        async for msg in ws:
            if msg.type == WSMsgType.TEXT:
                line = msg.data.strip()
                if line.startswith('#'):
                    if bridge.head and len(line) <= MAX_LINE:
                        await bridge.head.command(line, ws)
                    else:
                        await ws.send_str('ERR unknown command for the bridge')
                elif not bridge.write_line(line):
                    await ws.send_str('ERR not sent, Uno not ready')
                elif bridge.head:
                    bridge.head.page_line(line)
            elif msg.type == WSMsgType.ERROR:
                break
    finally:
        bridge.clients.discard(ws)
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
                    help='folder for what she made (her faces), default: ../data')
    ap.add_argument('--eye', default='http://127.0.0.1:8000/faces',
                    help='where eye_stream.py tells about faces, for following')
    ap.add_argument('--no-gamepad', action='store_true', help='do not look for a game controller')
    ap.add_argument('--verbose', action='store_true', help='log LOOK lines too')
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
    from head import Head   # here, so that the event loop exists
    bridge.head = Head(bridge, os.path.abspath(args.data), args.eye, use_gamepad=not args.no_gamepad)
    threading.Thread(target=bridge.serial_thread, daemon=True).start()

    app = web.Application()
    app['bridge'] = bridge
    app.router.add_routes(bridge.head.routes())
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
