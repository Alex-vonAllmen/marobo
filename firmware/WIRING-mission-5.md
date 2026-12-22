# Wiring: mission 5, head on the desk stand

Drawing: [wiring on the desk for mission 5](../site/files/marobo-wiring-mission-5.pdf) (PDF, 4 sheets). Wire numbers, holes and channels here are the same as on the drawing.

| | |
|---|---|
| Scope | Arduino Uno, PCA9685 servo driver, five head servos, on the desk stand. The arm and knob from mission 2 stay as they are. Not the robot |
| Firmware | `firmware/marobo-uno/marobo-uno.ino`, version 0.2.0 or newer |
| Revision | A, 14 December 2026 |
| Status | Written from the data sheets before the head exists. Not wired and not tested. Check the pin names against the print on your board |

## 1. Parts

| Ref | Part | Note |
|---|---|---|
| U1 | Arduino Uno Rev3 | Motor shield still off |
| U2 | PCA9685 servo driver board, 16 channels | Pin header on the short side: GND, OE, SCL, SDA, VCC, V+. Screw terminal for the servo supply. Each channel is a 3-pin column: GND, V+, PWM |
| M2 to M6 | Five servos, Waveshare MG90S | Head rotation, neck top, neck bottom, right eye, left eye |
| PS1 | 5 V 3 A USB supply with the barrel adapter and the barrel socket with screw terminals | Feeds the servos |
| W10 to W13 | Jumper wires with a pin at one end and a socket at the other | Uno side to U2. The socket goes on the header of U2 |
| W14, W15 | Two wires, 0.5 mm² or thicker | PS1 socket to the U2 screw terminal |

## 2. Nets

| Net | Connects | Function |
|---|---|---|
| +5V | U1 5V through W1 and the + rail, U2 VCC | Supply for the driver chip only, a few milliamps |
| GND | U1 GND through W2 and the − rail, U2 GND, PS1 − | Common ground. U2 joins its GND pin and its screw terminal − on the board |
| SDA | U1 SDA (A4) → U2 SDA | I2C data |
| SCL | U1 SCL (A5) → U2 SCL | I2C clock |
| V+ | PS1 + → U2 screw terminal + | Servo supply, 5 V, up to 3 A |

U2 OE stays unconnected. The board pulls it low, which enables the outputs.

## 3. Uno pins used

| Pin | Net | Since |
|---|---|---|
| 5V, GND | +5V, GND | mission 2 |
| A0 | KNOB | mission 2 |
| D9 | ARM | mission 2 |
| SDA, next to AREF (same signal as A4) | SDA | mission 5 |
| SCL, at the end of the top header (same signal as A5) | SCL | mission 5 |
| D0, D1 | USB serial. Keep free | |

The drawing uses the SDA and SCL pins at the end of the top header, because the wires then cross nothing from mission 2. A4 and A5 on the bottom header carry the same two signals and work as well.

## 4. Wire list

| Wire | From | To | Colour (suggested) |
|---|---|---|---|
| W10 | + rail, column 28 | U2 VCC | red |
| W11 | − rail, column 29 | U2 GND | black |
| W12 | U1 SDA (or A4) | U2 SDA | blue |
| W13 | U1 SCL (or A5) | U2 SCL | yellow |
| W14 | PS1 socket + | U2 screw terminal V+ | red, thick |
| W15 | PS1 socket − | U2 screw terminal GND | black, thick |

Do not connect U2 V+ to the Uno's 5V. Five servos draw more than the Uno's USB fuse allows.

The Uno's only 5V pin already holds W1, so VCC comes from the + rail. If the arm runs on option B of mission 2 (PS1 on the rails, W1 out), leave that as it is and put W14 and W15 into the same two screws of the PS1 socket as the rail wires. U2 VCC then gets its 5 V from PS1 through the + rail, which is fine.

## 5. Servo channels

The order is the order of the servo list in chillibasket's sketch, so his wiring diagram still applies. The sketch uses channels 0 to 4. The two arms will take 5 and 6 later.

| Channel | Name in the commands | Servo |
|---|---|---|
| 0 | `HEAD` | Head rotation |
| 1 | `NECKT` | Neck top |
| 2 | `NECKB` | Neck bottom |
| 3 | `EYER` | Right eye, seen from MaRobo |
| 4 | `EYEL` | Left eye, seen from MaRobo |

Servo plug on the 3-pin column: brown to GND (the outer row), red to V+, orange to PWM. The rows are printed on the board. A plug turned round does not damage the servo at once, because red stays in the middle, but it does not move.

## 6. Power

| Load | Current at 5 V | Source |
|---|---|---|
| U2 logic | about 10 mA | Uno 5V |
| One MG90S holding | about 10 mA | typical, not measured |
| One MG90S moving | about 150 to 300 mA | estimate |
| One MG90S stalled | about 700 mA | typical for MG90S, not measured |
| Five moving at once | about 0.8 to 1.5 A | estimate, inside PS1's 3 A |
| Five stalled at once | about 3.5 A | above PS1. The limits are there to prevent it |

The sketch switches the servos on one after the other, 150 ms apart, so they do not all jump at the same moment.

The known risk of this mission: in the first version of the original design the neck servos were too weak for the head. If a neck servo hums, gets warm or sinks under the head's weight, that is the sign. `RELAX` takes the signal away at once.

## 7. Checks before power on

1. USB and PS1 unplugged while wiring.
2. PS1 polarity at the screw terminal: + to V+, − to GND. The terminal has no protection against a swap.
3. U2 VCC goes to 5V, not to V+. U2 V+ goes to PS1 only.
4. A4 to SDA, A5 to SCL. Swapped, the Uno finds no driver and says so.
5. No servo horn screwed on yet (see calibration).

## 8. Bring-up

With the Uno on the Pi, sketch 0.2.0 or newer flashed:

1. Plug in USB only. Open <http://marobo.local:8080/head.html>. The line at the bottom must not say "finds no servo driver". If it does, check W10 to W13.
2. Plug in PS1. Nothing moves: the servos get no signal yet.
3. One servo plugged into channel 0, no horn. Under "For adults", move the HEAD slider a little: the servo jumps there. Then to 60 and to 120: it turns slowly both ways and holds.
4. Press the moon: the servo can be turned by hand again.
5. Repeat for channels 1 to 4 with their sliders.
6. The arm still waves from the block editor.

The same with the Uno on the Mac, in the Serial Monitor at 115200, "New Line": `HSTATUS` answers `HSTATUS PCA ASLEEP 90 90 90 90 90` (`NOPCA`: the Uno does not see U2). Then `RAW HEAD 90`, `RAW HEAD 60`, `RAW HEAD 120`, `RELAX`, and the same with `NECKT`, `NECKB`, `EYER`, `EYEL`.

Then calibrate: `firmware/README.md`, section "Head limits".

## 9. Later changes

- With the drive motors the motor shield returns and takes D9 and A0. The arm servos then move to channels 5 and 6, and the knob goes.
- On the robot the servos get their supply from the second 12 V to 5 V buck converter instead of PS1.
