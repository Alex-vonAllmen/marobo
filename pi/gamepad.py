#!/usr/bin/env python3
"""Reads the Bluetooth game controller on the Pi (mission 5).

The controller is paired with the Pi (see README.md) and shows up as a Linux
input device. This module finds it, and calls
    on_button(name)   once per press, with the Linux name of the button
    on_change(name)   when a controller connects (its name) or goes away (None)
The left stick is in `stick`: x and y from -1 to 1, 0 in the middle.
When the controller is switched off or out of reach, it keeps looking for it.

To see what your controller sends, stop the bridge and run this file:
    sudo systemctl stop marobo-bridge
    python3 ~/marobo/pi/gamepad.py
Press the buttons: it prints the name of each. Those names go into
"buttons" in ~/marobo/data/head.json if they differ from the defaults.

MIT licence, written from scratch for this project.
"""
import logging
import threading
import time

try:
    import evdev
    from evdev import ecodes
except ImportError:          # the bridge runs without a controller too
    evdev = None

log = logging.getLogger('marobo-bridge')
DEAD_ZONE = 0.25             # stick movement below this counts as "in the middle"


def button_names(code):
    """All Linux names of a button code: one code can have several, like BTN_A and BTN_SOUTH."""
    names = ecodes.BTN.get(code) or ecodes.KEY.get(code) or []
    return [names] if isinstance(names, str) else list(names)


def find_controller(prefer=None):
    """The first input device that has a stick and gamepad buttons, or None."""
    found = None
    for path in sorted(evdev.list_devices()):
        try:
            dev = evdev.InputDevice(path)
            caps = dev.capabilities()
        except OSError:
            continue
        keys = caps.get(ecodes.EV_KEY, [])
        axes = [a for a, _ in caps.get(ecodes.EV_ABS, [])]
        is_pad = ecodes.ABS_X in axes and ecodes.ABS_Y in axes and any(
            ecodes.BTN_GAMEPAD <= k <= ecodes.BTN_THUMBR for k in keys)
        if is_pad and prefer and prefer.lower() in dev.name.lower():
            if found:
                found.close()
            return dev
        if is_pad and found is None:
            found = dev
        else:
            dev.close()
    return found


class Gamepad(threading.Thread):
    def __init__(self, on_button, on_change=None, prefer=None):
        super().__init__(daemon=True)
        self.on_button = on_button
        self.on_change = on_change or (lambda name: None)
        self.prefer = prefer
        self.stick = (0.0, 0.0)
        self.name = None

    def run(self):
        if evdev is None:
            log.info('no game controller support: python3-evdev is not installed')
            return
        while True:
            try:
                dev = find_controller(self.prefer)
            except OSError as e:
                log.warning('cannot look for a game controller: %s', e)
                dev = None
            if dev is None:
                time.sleep(3)
                continue
            self.name = dev.name
            log.info('game controller: %s (%s)', dev.name, dev.path)
            self.on_change(dev.name)
            try:
                self.read(dev)
            except OSError:
                pass                      # switched off or out of reach
            finally:
                try:
                    dev.close()
                except Exception:
                    pass
            self.name = None
            self.stick = (0.0, 0.0)
            log.info('game controller gone')
            self.on_change(None)
            time.sleep(1)

    def read(self, dev):
        ranges = {a: (i.min, i.max) for a, i in dev.capabilities().get(ecodes.EV_ABS, [])
                  if a in (ecodes.ABS_X, ecodes.ABS_Y)}
        x = y = 0.0
        for event in dev.read_loop():
            if event.type == ecodes.EV_KEY and event.value == 1:
                names = button_names(event.code)
                if names:
                    self.on_button(names)
            elif event.type == ecodes.EV_ABS and event.code in ranges:
                lo, hi = ranges[event.code]
                v = (2.0 * (event.value - lo) / (hi - lo) - 1.0) if hi > lo else 0.0
                v = 0.0 if abs(v) < DEAD_ZONE else max(-1.0, min(1.0, v))
                if event.code == ecodes.ABS_X:
                    x = v
                else:
                    y = v
                self.stick = (x, y)


if __name__ == '__main__':
    logging.basicConfig(level=logging.INFO, format='%(message)s')
    if evdev is None:
        raise SystemExit('python3-evdev is not installed: sudo apt install python3-evdev')
    print('Looking for a game controller. Press its buttons, move the left stick. Ctrl+C ends.')
    pad = Gamepad(lambda names: print('button', ' = '.join(names)),
                  lambda name: print('controller:', name or 'none'))
    pad.start()
    last = None
    try:
        while True:
            time.sleep(0.2)
            if pad.stick != last and pad.name:
                last = pad.stick
                print('stick x %+.2f  y %+.2f' % last)
    except KeyboardInterrupt:
        pass
