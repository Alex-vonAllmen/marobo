#!/usr/bin/env python3
"""What MaRobo can do, by name. One list for everybody who may ask him: the language
model (voice.py) and later her block programs.

Each action has a fixed name like "schau:links". There is no number to get wrong: how far
he turns and how long it takes is decided here. The names and their meaning are German,
because the language model gets this list to choose from.

    actions.add(key, meaning, function)      one action that is always there
    actions.add_many(function)               actions that change: her faces, her sounds.
                                             The function returns [(key, meaning, function)]
    actions.list()                           what he can do right now
    await actions.do(key)                    do it. False if there is no such action now
    actions.hold()                           sounds, moves and programs end, he stands still
    actions.stop()                           the same, and he stops following her as well

MIT licence, written from scratch for this project.
"""
import asyncio
import inspect
import logging

log = logging.getLogger('marobo-bridge')


class Actions:
    def __init__(self):
        self.fixed = []
        self.changing = []
        self.on_hold = []          # called by hold() and stop(), in this order
        self.on_stop = []          # called by stop() after that

    def add(self, key, meaning, function):
        self.fixed.append((key, meaning, function))

    def add_many(self, function):
        self.changing.append(function)

    def all(self):
        found = []
        for entry in [e for more in self.changing for e in more()] + self.fixed:
            if entry[0] not in [f[0] for f in found]:
                found.append(entry)
        return found

    def list(self):
        return [{'key': key, 'hilfe': meaning} for key, meaning, _ in self.all()]

    async def do(self, key):
        for name, _, function in self.all():
            if name == key:
                log.info('action %s', key)
                try:
                    result = function()
                    if inspect.isawaitable(result):
                        await result
                except asyncio.CancelledError:
                    raise
                except Exception:
                    log.exception('action %s failed', key)
                    return False
                return True
        log.info('action %s: not possible now', key)
        return False

    def hold(self):
        self.call(self.on_hold)

    def stop(self):
        self.call(self.on_hold + self.on_stop)

    def call(self, functions):
        for function in functions:
            try:
                function()
            except Exception:
                log.exception('stopping went wrong, going on with the rest')
