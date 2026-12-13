# Wiring: mission 5, head on the desk stand

| | |
|---|---|
| Scope | Arduino Uno, PCA9685 servo driver, five head servos, on the desk stand. The arm and knob from mission 2 stay as they are. Not the robot |
| Firmware | `firmware/marobo-uno/marobo-uno.ino`, version 0.2.0 |
| Revision | A, 13 December 2026 |
| Status | Written from the data sheets before the head exists. Not wired and not tested. Check the pin names against the print on your board |

## 1. Parts

| Ref | Part | Note |
|---|---|---|
| U1 | Arduino Uno Rev3 | Motor shield still off |
| U2 | PCA9685 servo driver board, 16 channels | Pin header on the short side: GND, OE, SCL, SDA, VCC, V+. Screw terminal for the servo supply. Each channel is a 3-pin column: GND, V+, PWM |
| M2 to M6 | Five servos, Waveshare MG90S | Head rotation, neck top, neck bottom, right eye, left eye |
| PS1 | 5 V 3 A USB supply with the barrel adapter and the barrel socket with screw terminals | Feeds the servos |
| W10 to W13 | Dupont jumpers, male to female | Uno to U2 |
| W14, W15 | Two wires, 0.5 mm² or thicker | PS1 socket to the U2 screw terminal |

## 2. Nets

| Net | Connects | Function |
|---|---|---|
| +5V | U1 5V, U2 VCC | Supply for the driver chip only, a few milliamps |
| GND | U1 GND, U2 GND, PS1 − | Common ground. U2 joins its GND pin and its screw terminal − on the board |
| SDA | U1 A4 → U2 SDA | I2C data |
| SCL | U1 A5 → U2 SCL | I2C clock |
| V+ | PS1 + → U2 screw terminal + | Servo supply, 5 V, up to 3 A |

U2 OE stays unconnected. The board pulls it low, which enables the outputs.

## 3. Uno pins used

| Pin | Net | Since |
|---|---|---|
| 5V, GND | +5V, GND | mission 2 |
| A0 | KNOB | mission 2 |
| D9 | ARM | mission 2 |
| A4 | SDA | mission 5 |
| A5 | SCL | mission 5 |
| D0, D1 | USB serial. Keep free | |

On the Uno Rev3 the two pins next to AREF are the same SDA and SCL. Use either pair.

## 4. Wire list

| Wire | From | To | Colour (suggested) |
|---|---|---|---|
| W10 | U1 5V (or the + rail of the breadboard) | U2 VCC | red |
| W11 | U1 GND (or the − rail) | U2 GND | black |
| W12 | U1 A4 | U2 SDA | blue |
| W13 | U1 A5 | U2 SCL | yellow |
| W14 | PS1 socket + | U2 screw terminal V+ | red, thick |
| W15 | PS1 socket − | U2 screw terminal GND | black, thick |

Do not connect U2 V+ to the Uno's 5V. Five servos draw more than the Uno's USB fuse allows.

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

1. Plug in USB only. Serial Monitor at 115200, "New Line": `READY MAROBO-UNO 0.2.0`.
2. `HSTATUS` → `HSTATUS PCA ASLEEP 90 90 90 90 90`. `NOPCA` means the Uno does not see U2: check W10 to W13.
3. Plug in PS1. Nothing moves: the servos get no signal yet.
4. One servo plugged into channel 0, no horn: `RAW HEAD 90`. It turns to its middle and holds. `RAW HEAD 60`, `RAW HEAD 120`: it turns slowly both ways.
5. `RELAX`: the servo can be turned by hand again.
6. Repeat for channels 1 to 4 with `NECKT`, `NECKB`, `EYER`, `EYEL`.

Then calibrate: `firmware/README.md`, section "Head limits".

## 9. Later changes

- With the drive motors the motor shield returns and takes D9 and A0. The arm servos then move to channels 5 and 6, and the knob goes.
- On the robot the servos get their supply from the second 12 V to 5 V buck converter instead of PS1.
