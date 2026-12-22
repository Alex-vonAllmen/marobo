# Firmware

| Path | Board | Content |
|---|---|---|
| `WIRING-mission-2.md` | — | Wiring document for mission 2: parts, nets, schematic, wire list, breadboard layout, power, checks |
| `WIRING-mission-5.md` | — | Wiring document for mission 5: servo driver, five head servos, power, checks, bring-up |
| `marobo-uno/marobo-uno.ino` | Arduino Uno Rev3 | Mission 2: one arm servo, a knob, and the text commands the block editor sends. Mission 5: five head servos on the PCA9685 servo driver. Missions 9 to 12: two motors, two distance sensors, the battery, both arms |
| `sim/` | Laptop | The same sketch compiled for the laptop, with its checks. `sim/README.md` |

MIT, written from scratch. Since 22 December 2026 it is settled that no code from chillibasket's `walle-replica` sketch is used. The pin and channel order is his, so his wiring diagram still applies.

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
3. Once: Tools > Manage Libraries, search for `VL53L0X`, install the one by **Pololu**. Servo, Wire and EEPROM come with the IDE.
4. Upload (→ button).
5. Open the Serial Monitor. Set it to 115200 baud and "New Line". You should see `READY MAROBO-UNO 0.3.0`.

Version 0.3.0 starts as `BODY DESK` and then does what 0.2.0 did. It keeps the head limits that 0.2.0 has stored. It uses 67 percent of the Uno's program memory and 46 percent of its RAM.

With the Uno on the Pi, export the compiled sketch and flash it from there: `pi/README.md`, "Flash the Uno without unplugging it".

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

Open <http://localhost:8000/blocks.html> in Chrome, press connect and pick the Uno. After the first time the page reconnects by itself. Without a Uno the arm on screen moves instead. The program is kept in the browser. Space bar starts and stops. Opened from the Pi, the page can do more: `pi/README.md`, "Her block programs".

## Commands

Text lines at 115200 baud, in any case.

| Send | Reply | Effect |
|---|---|---|
| `PING` | `PONG MAROBO-UNO 0.3.0` | Connection check |
| `ARM 120` | `OK ARM 120`, later `DONE 120` | Move to 120°, clamped to the limits. Switches to command mode |
| `UP` / `DOWN` | as `ARM` | The poses for the picture blocks |
| `CENTER` | as `ARM 90` | |
| `KNOB` | `OK KNOB` | Knob mode |
| `CAL` | `OK CAL`, then `CAL <angle>` | Calibration, limits ignored. Adults only |
| `STATUS` | `STATUS <mode> <angle> <target> <min> <max>` | |
| other | `ERR …` | |

### Head (mission 5)

Servo names: `HEAD` (rotation), `NECKT` (neck top), `NECKB` (neck bottom), `EYER` (right eye), `EYEL` (left eye). Five numbers in a command are always in this order.

| Send | Reply | Effect |
|---|---|---|
| `WAKE` | `OK POSE 90 90 90 90 90`, later `DONE POSE` | All five servos to their rest position |
| `RELAX` | `OK RELAX` | Signal off. The servos hang limp and can be turned by hand |
| `POSE 100 80 95 70 110` | `OK POSE …` with the clamped values, later `DONE POSE` | All five to a pose, arriving together, slow at the start and the end. A sixth number is the time in ms (100 to 10000, default 600) |
| `HEAD 100`, `NECKT`, `NECKB`, `EYER`, `EYEL` | `OK HEAD 100`, later `DONE HEAD 100` | One servo |
| `LOOK 100 85` or `LOOK` with five numbers | none | New targets that the servos glide to. For many small moves in a row: following a face, a slider being dragged |
| `RAW HEAD 120` | `OK RAW HEAD 120`, later `DONE HEAD 120` | One servo to 0 to 180°, ignoring its limits, at 60° a second. Adults only |
| `LIMIT HEAD 40 90 140` | `OK LIMIT HEAD 40 90 140` | Stores lowest, rest and highest for one servo in the EEPROM |
| `LIMITS` | five `LIMIT` lines, then `OK LIMITS` | |
| `HSTATUS` | `HSTATUS PCA AWAKE 100 80 95 70 110` | `NOPCA`: no servo driver found. `ASLEEP`: no servo gets a signal |

How the head behaves:

- After every reset the head is asleep: no servo gets a signal. Nothing moves when the Uno gets power.
- The first move wakes the servos it needs. A servo that wakes jumps to its target at its own full speed, because nobody knows where it stood. When several wake, they do so 150 ms apart. So park the head near its rest pose before `RELAX`, or hold it at the first move.
- Every move except `RAW` is clamped to the servo's limits. Until `LIMIT` has stored real ones they are 70, 90, 110.
- A move is never faster than 200° a second on average. A pose that asks for more takes longer than the time given.
- Without a servo driver on A4 and A5 the sketch works as in mission 2, and head commands answer `ERR no servo driver (PCA9685) found`. A driver plugged in later is found at the next head command.
- The limits survive power off. A new sketch upload from the Arduino IDE keeps the EEPROM too.

## Head limits

Do this once after the head is on its stand, and again after a servo or a horn was taken off. Wiring: `WIRING-mission-5.md`.

The limits can be found in two places: on the page `head.html` under "For adults" (sliders, with the Uno on the Pi), or in the Serial Monitor with the commands below. Both do the same.

1. Before a horn goes on: `RAW <name> 90`. The servo stands in its middle. Fit the horn so that the part it moves is in the middle of its travel, then screw it.
2. `RAW <name> 85`, `80`, and so on in small steps towards one end. Stop when the part touches something or the servo starts to hum. Go back 3 to 5 degrees. That is one limit. `RAW` moves slowly on purpose.
3. The same towards the other end.
4. Choose the rest value: the pose the head should have when it does nothing.
5. `LIMIT <name> <lowest> <rest> <highest>`. Check with `LIMITS`.
6. When all five are stored: `WAKE`, then a few `POSE` lines with values at the limits. Nothing should touch or hum.

If the two eye servos sit mirrored, the eyes move in opposite directions for the same number. A face keeps one number per eye, so that does not matter for her. On `head.html`, "the other way round" turns one of her sliders if up and down feel wrong.

## Driving (missions 9 to 12)

Not run on real motors or sensors yet. Checked in the two simulators (`sim/`), the second one with the machine code for the real Uno and Pololu's library.

### What the Uno is built into

The motor shield uses the pins of the desk arm and the knob. So the Uno has to be told which of the two is there:

| Send | Means |
|---|---|
| `BODY DESK` | As delivered. Desk arm on D9, knob on A0, no motors |
| `BODY BENCH` | Motor shield, tracks in the air, **no sensors**. Forgotten at the next start. Never on the floor |
| `BODY ROBOT` | Motor shield, both distance sensors, both arms on the servo driver |

`DESK` and `ROBOT` are stored. Plug the shield on or off only without power, and send the new `BODY` before you connect the motors.

### Commands

| Send | Reply | Effect |
|---|---|---|
| `DRIVE 200 200` | none | Left and right track, -255 to 255. 255 is what `CAP` allows. Has to be repeated within 0.4 s, or he stops |
| `STOP` | `OK STOP` | Stands at once, brakes on |
| `FLOOR` | `OK FLOOR 62` | He stands on a flat floor: remember this distance. Without it he does not drive forward |
| `WALL 300` | `OK WALL 300` | Distance to a wall in mm at which he stops, 100 to 1000 |
| `CAP 130` | `OK CAP 130` | Top speed, 60 to 255. 130 is about half the battery voltage |
| `SAFE` | `SAFE 130 300 62` | These three |
| `DSTATUS` | `DSTATUS ROBOT 0 0 8190 62 11400 FREE` | Body, both speeds, distance in front, distance to the floor, battery in mV, why he stands. -1: sensor does not work. 8190: nothing in reach |
| `ARML UP`, `ARMR DOWN`, `ARML 120` | `OK ARML 150`, later `DONE ARML 150` | The two arms. Down is the rest value of `LIMIT ARML`, up is the limit further away from it |

### When he stops by himself

The Uno decides this, whatever the Pi asks for. He says `STOPPED` and the reason once, and `CLEAR` when it is gone.

| Reason | When | What still works |
|---|---|---|
| `WALL` | Something is nearer than `WALL` | Backwards, turning |
| `EDGE` | The floor is 40 mm further away than measured, or gone | Only straight backwards: when turning, a track could go over the edge |
| `SENSOR` | A distance sensor has been silent for 0.25 s | Backwards, turning |
| `FLOOR` | `FLOOR` was never measured | Backwards, turning |
| `BLOCKED` | A motor pulls more than 1.8 A for 0.3 s | Nothing until `STOP` or `DRIVE 0 0` |
| `SILENT` | No `DRIVE` line for 0.4 s while driving | Everything, with the next `DRIVE` |

If the sketch itself hangs, the Uno's watchdog restarts it after a second, and the motors stand.

**What it does not do:** nothing looks backwards, so he can back off a step. That is why backwards is slow. The front sensor sees a narrow cone: a chair leg beside it is not seen, and glass or black cloth may not be.

`BATTERY LOW` comes at 10.2 V, `BATTERY EMPTY` at 9.9 V, once a minute. The cutoff module ends everything at 9.6 V.

### Order of work

1. Mission 9, one track on the table: shield on, motor connected, track in the air. On `drive.html`, "For adults", choose the bench. Drive slowly. If the track runs backwards, swap its two wires at the shield.
2. Hold the track with a gloved hand or a block of wood: he has to stop with `BLOCKED`. If he does not, the motor is weaker than 1.8 A and the limit in the sketch (`CURRENT_MOST`) has to come down.
3. Mission 10, on a box, tracks in the air, both sensors connected: choose the robot. A hand in front has to give `WALL`, a hand taken away from under the floor sensor `EDGE`, a pulled sensor plug `SENSOR`.
4. On the floor: "Measure the floor". Then drive towards a wall, then towards a step with your hands ready. Measure how much he needs to stop. If it is more than the distance to the edge that the sensor sees, lower the top speed.
5. Switch the controller off while he drives. He has to stop at once. Then walk out of its reach: three seconds at most.
6. Set the time for a quarter turn.

## Unprompted lines

The Uno sends `READY MAROBO-UNO <version>` after every reset. The lines about driving and the battery are described above. Opening the port resets it, so a host waits for `READY` before it sends anything. In command mode, turning the knob by 20° or more, held for 0.4 s, gives control back to the knob (a short jump while the servo moves does not count), and the Uno sends `MODE KNOB`. A block program should wait for `DONE` before its next move.
