#!/usr/bin/env python3
"""MaRobo's bridge on the Raspberry Pi.

Serves the website (block editor included) and passes text lines between the
browser and the Arduino Uno on USB:

    browser  --WebSocket /ws-->  bridge  --serial 115200-->  Uno

One WebSocket message is one line. Lines from the Uno go to every open page.
Lines starting with "#BRIDGE" come from the bridge itself:

    #BRIDGE UNO-READY <device>   the port is open and the Uno has booted
    #BRIDGE UNO-MISSING          no Uno found, the bridge keeps looking

GET /bridge.json tells the page it is served by the bridge.
Every line in both directions is logged: journalctl -u marobo-bridge -f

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
                announced_missing = True
                threading.Event().wait(1.0)

    def write_line(self, line):
        if not self.ready or self.ser is None:
            return False
        line = line.strip()
        if not line or len(line) > 30 or not line.isprintable():
            return False
        with self.write_lock:
            try:
                self.ser.write((line + '\n').encode('ascii', 'replace'))
            except (serial.SerialException, OSError) as e:
                log.warning('write failed: %s', e)
                return False
        log.info('> %s', line)
        return True


async def handle_ws(request):
    bridge = request.app['bridge']
    ws = web.WebSocketResponse(heartbeat=20)
    await ws.prepare(request)
    bridge.clients.add(ws)
    log.info('page connected from %s (%d open)', request.remote, len(bridge.clients))
    await ws.send_str(bridge.status_line())
    try:
        async for msg in ws:
            if msg.type == WSMsgType.TEXT:
                if not bridge.write_line(msg.data):
                    await ws.send_str('ERR not sent, Uno not ready')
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
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(message)s')

    site = os.path.abspath(args.site)
    if not os.path.isfile(os.path.join(site, 'blocks.html')):
        raise SystemExit('site folder not found: %s' % site)

    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    bridge = Bridge(loop, args.device)
    threading.Thread(target=bridge.serial_thread, daemon=True).start()

    app = web.Application()
    app['bridge'] = bridge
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
