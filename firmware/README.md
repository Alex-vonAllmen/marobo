# Firmware

| Path | Board | Content |
|---|---|---|
| `WIRING-mission-2.md` | — | Wiring document for mission 2: parts, nets, schematic, wire list, breadboard layout, power, checks |
| `marobo-uno/marobo-uno.ino` | Arduino Uno Rev3 | Mission 2: one arm servo, a knob, and the text commands the block editor sends |

MIT, written from scratch. When code from chillibasket's `walle-replica` sketch is added later, that code stays GPL-3.0.

## Mission 2 wiring

Take the Arduino Motor Shield off for mission 2. It blocked the upload on our board, and it uses D9 (brake A) and A0 (current sense A), the same pins as the arm and the knob. It comes back with the drive motors, when the arm moves to the PCA9685.

The servo runs directly from the Uno's D9 for now. The PCA9685 servo board joins later, and the commands stay the same.

| From | To |
|---|---|
| Uno 5V | breadboard + rail |
| Uno GND | breadboard − rail |
| Servo brown | − rail |
| Servo red | + rail |
| Servo orange (signal) | D9 |
| Knob, outer leg 1 | + rail |
| Knob, outer leg 2 | − rail |
| Knob, middle leg | A0 |
| Uno USB-B | Mac |

If the knob turns the wrong way, swap its two outer legs.

Power: one MG90S moving the light printed arm usually runs from the Uno's USB supply. If the Uno resets while the arm moves (you see `READY` again, or Chrome loses the port), feed the servo's + rail from the 5 V 3 A adapter. Connect the adapter's ground to the Uno's GND, and remove the wire from Uno 5V to that rail.

## Flash it

1. Open `marobo-uno/marobo-uno.ino` in Arduino IDE 2. The folder name and file name have to match, so keep them as they are.
2. Plug in the Uno. Pick the board "Arduino Uno" and the port `/dev/cu.usbmodem…`.
3. Upload (→ button). The Servo library comes with the IDE.
4. Open the Serial Monitor. Set it to 115200 baud and "New Line". You should see `READY MAROBO-UNO 0.1.0`.

## Calibration

The arm drawing mounts the horn at the servo's rest end (0 or 180 degrees), with the arm hanging down. The stand only allows lifting from there. The sketch's start values (45 to 135) do not fit that yet, so calibrate in this order.

1. Servo unit off the stand, horn loosely on. Turn the knob fully to one end, open the Serial Monitor, send `CAL`. Turn the knob until the monitor shows `CAL 0`, then to about `CAL 20`. If the horn tip moves towards the front leg of the bracket (the one with the vertical hole), 0 is the rest end. Otherwise 180 is.
2. Turn back to the rest end. If the servo buzzes there, back off 3 to 5 degrees. Fit the horn pointing straight down and screw it.
3. Before mounting, set provisional limits and upload: rest end 0 gives `ARM_MIN 3`, `ARM_MAX 60`; rest end 180 gives `ARM_MIN 120`, `ARM_MAX 177`. Every reset puts the Uno into knob mode, and these limits keep the arm safe while it is not calibrated.
4. Mount the arm on the stand. Turn the knob to the rest end, send `CAL`, then lift slowly. Note the angle where the arm is highest without touching anything.
5. Put the values in and upload again. Rest end 0: `ARM_MIN` = rest + 3, `ARM_MAX` = top − 5, `ARM_DOWN` = `ARM_MIN` + 5, `ARM_UP` = `ARM_MAX` − 5. Rest end 180: mirror it.
6. Copy `ARM_UP` and `ARM_DOWN` into `SIM` in `site/assets/blocks/blocks.js`. Rest end 180: set `SCREEN_ARM_DIRECTION` to −1.

## Block editor

`site/blocks.html`. Web Serial needs HTTPS or localhost, so serve it:

```
cd site && python3 -m http.server 8000
```

Open <http://localhost:8000/blocks.html> in Chrome, press connect and pick the Uno. After the first time the page reconnects by itself. Without a Uno the arm on screen moves instead. The program is kept in the browser. Space bar starts and stops.

## Commands

Text lines at 115200 baud, in any case.

| Send | Reply | Effect |
|---|---|---|
| `PING` | `PONG MAROBO-UNO 0.1.0` | Connection check |
| `ARM 120` | `OK ARM 120`, later `DONE 120` | Move to 120°, clamped to the limits. Switches to command mode |
| `UP` / `DOWN` | as `ARM` | The poses for the picture blocks |
| `CENTER` | as `ARM 90` | |
| `KNOB` | `OK KNOB` | Knob mode |
| `CAL` | `OK CAL`, then `CAL <angle>` | Calibration, limits ignored. Adults only |
| `STATUS` | `STATUS <mode> <angle> <target> <min> <max>` | |
| other | `ERR …` | |

The Uno sends `READY MAROBO-UNO <version>` after every reset. Opening the port resets it, so a host waits for `READY` before it sends anything. In command mode, turning the knob by 20° or more, held for 0.4 s, gives control back to the knob (a short jump while the servo moves does not count), and the Uno sends `MODE KNOB`. A block program should wait for `DONE` before its next move.
