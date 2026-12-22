# A pretend Uno

`marobo-uno.ino` compiled for the laptop, with a pretend servo driver, knob and EEPROM around it. For checking the sketch and trying the pages without the board. Nothing in this folder runs on the robot.

Needs `g++`. On the Mac: `xcode-select --install`.

## Run the checks

From the repository folder:

```
g++ -std=c++17 -O1 -Wall -I firmware/sim -x c++ firmware/sim/sim.cpp -o firmware/sim/marobo-uno-sim
firmware/sim/marobo-uno-sim --test
```

It prints `185 checks, 0 failed`, or the lines that failed. The checks run on a clock that the test moves, so they take no time. They cover the arm and knob from mission 2 and the head commands from mission 5: waking the servos one after the other, smooth moves, limits, `LOOK`, `RAW`, limits kept over a reset, a missing servo driver. For driving they cover the ramp, walls, edges, dead sensors, a blocked motor, a silent Pi, the settings, both arms and the battery.

## Check the binary for the real Uno

`avrsim.c` goes one step further: it runs the machine code that `arduino-cli` builds for the Uno in the AVR simulator simavr, with a model of the servo driver, the multiplexer and both distance sensors on the I2C pins. Pololu's sensor library runs unchanged. That catches what the laptop build cannot, such as a calculation that overflows the Uno's 16-bit numbers. Linux only; the commands are at the top of the file. It prints `69 checks on the AVR binary, 0 failed`.

## Talk to it

```
firmware/sim/marobo-uno-sim
```

Type commands as in the Serial Monitor: `PING`, `WAKE`, `POSE 100 80 95 70 110`, `HSTATUS`.

## Use it with the bridge and the pages

```
python3 firmware/sim/fake_uno.py
```

Add `--robot 1` for a robot with motors, sensors and a full battery, and `--wall 400` for something 400 mm in front of him.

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
| `Servo.h`, `Wire.h`, `EEPROM.h`, `VL53L0X.h`, `avr/wdt.h` | Stand-ins for the libraries, so the sketch's `#include` lines work |
| `sim.cpp` | The checks, and the real-time loop |
| `fake_uno.py` | Puts the simulator behind a serial port |
| `avrsim.c` | The checks on the real Uno binary, in simavr |

Both check the sketch. Neither can check the wiring, the servo supply, how far he rolls before he stands, or what the servos do mechanically.

MIT licence, written from scratch for this project.
