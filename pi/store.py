#!/usr/bin/env python3
"""Keeping her things on the card so that they survive a pulled battery.

MaRobo loses power without warning. A file that is being written at that moment is lost.
So a new version goes into a second file first, is pushed out to the card, and only then
takes the old one's place. Either the old or the new version is there, never half of one.

MIT licence, written from scratch for this project.
"""
import json
import os


def save_bytes(path, data):
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    tmp = path + '.new'
    with open(tmp, 'wb') as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    try:                                   # the folder entry has to reach the card too
        fd = os.open(folder, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    except OSError:
        pass


def save_json(path, data):
    save_bytes(path, (json.dumps(data, indent=1, ensure_ascii=False) + '\n').encode('utf-8'))


def load_json(path, default, log=None):
    """The file's content, or `default` if it is missing or broken."""
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    except FileNotFoundError:
        return default
    except (OSError, ValueError) as e:
        if log:
            log.warning('cannot read %s (%s), starting fresh', path, e)
        return default
