#!/usr/bin/env python3
"""Puts the pretend Uno (sim.cpp) behind a serial port, for the bridge on a laptop.

    python3 firmware/sim/fake_uno.py            builds the simulator if needed, prints the port
    python3 pi/bridge.py --device <that port>   in a second terminal
    open http://localhost:8080/head.html

Options: --knob 0..1023 (where the knob stands), --driver 0 (no servo driver connected),
--robot 1 (motor shield, both distance sensors and a full battery), --wall <mm> (in front of him).
Needs g++ (on the Mac: xcode-select --install). Linux and macOS. Not used on the robot.
"""
import os
import pty
import select
import subprocess
import sys
import tty

HERE = os.path.dirname(os.path.abspath(__file__))
SIM = os.path.join(HERE, "marobo-uno-sim")
SOURCES = [os.path.join(HERE, "sim.cpp"), os.path.join(HERE, "Arduino.h"),
           os.path.join(HERE, "..", "marobo-uno", "marobo-uno.ino")]

if not os.path.exists(SIM) or any(os.path.getmtime(s) > os.path.getmtime(SIM) for s in SOURCES):
    print("building the simulator", file=sys.stderr)
    subprocess.run(["g++", "-std=c++17", "-O1", "-I", HERE, "-x", "c++", SOURCES[0], "-o", SIM], check=True)

master, slave = pty.openpty()
tty.setraw(slave)
sim = subprocess.Popen([SIM] + sys.argv[1:], stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0)
print(os.ttyname(slave), flush=True)
print("The pretend Uno is on that port. Ctrl+C stops it.", file=sys.stderr)
try:
    while sim.poll() is None:
        ready, _, _ = select.select([master, sim.stdout], [], [], 0.5)
        if master in ready:
            sim.stdin.write(os.read(master, 256))
        if sim.stdout in ready:
            data = os.read(sim.stdout.fileno(), 256)
            if not data:
                break
            os.write(master, data)
except KeyboardInterrupt:
    pass
finally:
    sim.kill()
