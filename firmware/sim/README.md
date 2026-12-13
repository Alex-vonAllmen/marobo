# A pretend Uno

`marobo-uno.ino` compiled for the laptop, with a pretend servo driver, knob and EEPROM around it. For checking the sketch and trying the pages without the board. Nothing in this folder runs on the robot.

Needs `g++`. On the Mac: `xcode-select --install`.

## Run the checks

From the repository folder:

```
g++ -std=c++17 -O1 -Wall -I firmware/sim -x c++ firmware/sim/sim.cpp -o firmware/sim/marobo-uno-sim
firmware/sim/marobo-uno-sim --test
```

It prints `98 checks, 0 failed`, or the lines that failed. The checks run on a clock that the test moves, so they take no time. They cover the arm and knob from mission 2 and the head commands from mission 5: waking the servos one after the other, smooth moves, limits, `LOOK`, `RAW`, limits kept over a reset, a missing servo driver.

## Talk to it

```
firmware/sim/marobo-uno-sim
```

Type commands as in the Serial Monitor: `PING`, `WAKE`, `POSE 100 80 95 70 110`, `HSTATUS`.

## Use it with the bridge and the pages

```
python3 firmware/sim/fake_uno.py
```

It prints a serial port, for example `/dev/ttys004`. In a second terminal:

```
pip install aiohttp pyserial
python3 pi/bridge.py --device /dev/ttys004
```

Then open <http://localhost:8080/head.html> or <http://localhost:8080/blocks.html>. The bridge log shows every line to and from the pretend Uno.

## What is pretend

| File | Content |
|---|---|
| `Arduino.h` | `millis`, `Serial`, `Wire`, `EEPROM`, `analogRead` and the few other Arduino functions the sketch uses. `Wire` has one PCA9685 on it that records the pulse of each channel |
| `Servo.h`, `Wire.h`, `EEPROM.h` | Stand-ins for the three libraries, so the sketch's `#include` lines work |
| `sim.cpp` | The checks, and the real-time loop |
| `fake_uno.py` | Puts the simulator behind a serial port |

The simulator checks the logic. It cannot check timing on the real chip, the wiring, or what the servos do mechanically. The sketch is also compiled for the real Uno with `arduino-cli compile -b arduino:avr:uno firmware/marobo-uno`.

MIT licence, written from scratch for this project.
