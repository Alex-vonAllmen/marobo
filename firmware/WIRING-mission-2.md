# Wiring: mission 2, arm on the bench

Drawings: [wiring on the desk](../site/files/marobo-wiring-mission-2.pdf) (PDF, 4 sheets) and the [arm assembly drawing](../site/files/marobo-arm-assembly-drawing.pdf) (PDF, 5 sheets).

| | |
|---|---|
| Scope | Arduino Uno, one arm servo, one knob, on the desk stand. Not the robot |
| Firmware | `firmware/marobo-uno/marobo-uno.ino`, version 0.1.6 |
| Revision | C, 10 December 2026: robot renamed MaRobo, sketch 0.1.6 (name only). B, 9 December 2026: sketch 0.1.5, arm calibrated on the stand, Mac or Pi as host |
| Status | Wired and tested on the desk stand, 9 December 2026 |

## 1. Parts

| Ref | Part | Note |
|---|---|---|
| U1 | Arduino Uno Rev3 | Motor shield removed (see section 9) |
| M1 | Servo, Waveshare MG90S | 3-wire lead with female connector: brown, red, orange |
| R1 | Potentiometer 10 kΩ linear, 0.5 W, with 6 mm knob | Pins 1 and 3 are the outer legs, pin 2 is the wiper (middle) |
| BB1 | Breadboard, half size | Two rails on each long side |
| J1 | USB cable to the Mac (USB-C to USB-B) or to the Pi (USB-A to USB-B) | USB-B at the Uno |
| W1 to W8 | Dupont jumpers, male to male, 30 cm | |
| PS1 | 5 V 3 A adapter | Only for option B (section 7) |

## 2. Nets

| Net | Connects | Function |
|---|---|---|
| +5V | U1 5V, BB1 + rail, R1 pin 1, M1 red | Supply for knob and servo |
| GND | U1 GND, BB1 − rail, R1 pin 3, M1 brown | Common ground |
| KNOB | R1 pin 2 → U1 A0 | Analog 0 to 5 V, read as 0 to 1023 |
| ARM | U1 D9 → M1 orange | Servo pulse, 50 Hz, 0.5 to 2.4 ms |
| USB | U1 USB-B ↔ Mac or Pi | Serial 115200 baud, and 5 V supply in option A |

## 3. Uno pins used

| Pin | Direction | Net | Set in firmware as |
|---|---|---|---|
| 5V | out | +5V | |
| GND | | GND | |
| A0 | in, analog | KNOB | `KNOB_PIN` |
| D9 | out, PWM | ARM | `SERVO_PIN` |
| D0, D1 | | not connected | Used by USB serial and upload. Keep free |

All other pins are unconnected.

## 4. Schematic

```
                 U1 Arduino Uno
              +-----------------+
Mac/Pi ===USB=| USB-B           |
              |              5V |------+--------------+------------ +5V rail
              |             GND |---+--|--------------|--+--------- GND rail
              |              A0 |---|--|---------+    |  |
              |              D9 |---|--|----+    |    |  |
              +-----------------+   |  |    |    |    |  |
                                    |  |    |    |    |  |
                     R1 10 kΩ       |  |    |    |    |  |
                pin 1 o-------------|--+    |    |    |  |
                pin 2 o (wiper) ----|-------|----+    |  |
                pin 3 o-------------+       |         |  |
                                            |         |  |
                     M1 servo               |         |  |
                orange o--------------------+         |  |
                   red o----------------------------- +  |
                 brown o---------------------------------+
```

## 5. Wire list

| Wire | From | To | Colour (suggested) |
|---|---|---|---|
| W1 | U1 5V | BB1 + rail | red |
| W2 | U1 GND | BB1 − rail | black |
| W3 | BB1 + rail | R1 pin 1 row | red |
| W4 | BB1 − rail | R1 pin 3 row | black |
| W5 | R1 pin 2 row | U1 A0 | blue |
| W6 | BB1 + rail | a21 (M1 red) | red |
| W7 | BB1 − rail | a20 (M1 brown) | black |
| W8 | a22 (M1 orange) | U1 D9 | orange or yellow |

The servo plug sits on a 3-pin header in e20 to e22. Without a header, push W6 to W8 straight into the servo plug.

## 6. Breadboard layout

Use the rails on one side only: + (red stripe) and − (blue stripe).

| Item | Holes | Note |
|---|---|---|
| R1 pin 1 | e10 | Legs across three rows, never in one row |
| R1 pin 2 | e12 | If the leg spacing does not match two rows, use any three separate rows |
| R1 pin 3 | e14 | |
| W3 | a10 → + rail | |
| W5 | a12 → U1 A0 | |
| W4 | a14 → − rail | |
| Servo header | e20, e21, e22 | Plug on: brown e20, red e21, orange e22 |
| W7 | a20 → − rail | |
| W6 | a21 → + rail | |
| W8 | a22 → U1 D9 | |
| W1, W2 | U1 5V → + rail col. 2, U1 GND → − rail col. 1 | Rails on one side only |

Each numbered row connects holes a to e. Holes f to j are a separate group. Rows do not connect to each other.

If R1 has flat solder tabs instead of pins, it does not hold in the breadboard. Solder three short wires to it, or use crocodile clips until then.

## 7. Power

| Load | Current at 5 V | Source |
|---|---|---|
| Uno | about 50 mA | |
| R1 | 0.5 mA | 5 V / 10 kΩ |
| M1 idle, holding | about 10 mA | typical, not measured |
| M1 moving the printed arm | about 150 to 300 mA | estimate |
| M1 stalled | about 700 mA, briefly | typical for MG90S, not measured |

Option A, default: everything runs from the USB of the Mac or the Pi. The Uno's USB input has a 500 mA resettable fuse. A moving arm stays below it. A stall at the end stops can go above it.

Option B, if the Uno resets while the arm moves (`READY` appears again, or the block page loses the port):

1. Disconnect W1. The Uno's 5V no longer feeds the rail.
2. Connect PS1 + to the + rail and PS1 − to the − rail.
3. Keep W2. Uno GND and PS1 GND must stay connected, or the servo signal has no reference.
4. Never connect PS1 + and Uno 5V at the same time.

The firmware limits (`ARM_MIN`, `ARM_MAX`) keep the arm away from the end stops. That is the main protection against stall current.

## 8. Checks before power on

1. Motor shield off the Uno.
2. USB unplugged while wiring.
3. + rail to − rail: no continuity (meter, or by eye: no wire bridges them).
4. M1 brown on −, red on +. A reversed servo lead can damage the servo.
5. R1 middle leg (wiper) to A0, outer legs to the rails. If the wiper goes to a rail instead, turning the knob to one end shorts 5 V to GND.
6. Nothing on D0 or D1.

## 9. Bring-up

1. Plug in USB. Serial Monitor at 115200, "New Line". Reset the Uno: `READY MAROBO-UNO 0.1.6`.
2. `PING` → `PONG MAROBO-UNO 0.1.6`.
3. Turn R1: the arm follows between 110° and 175°. If the direction is reversed, swap W3 and W4.
4. `UP` → `OK ARM 115`, then `DONE 115`.
5. Close the Serial Monitor before the block editor connects. With the Uno on the Pi, the bridge holds the port; see `pi/README.md`.

## 10. Calibration on the stand (9 December 2026)

| Value | Setting |
|---|---|
| Horn | Fitted pointing down at 165° (rest pose), so the arm has room in both directions and stays off the servo's end stop |
| Direction | A higher angle lowers the arm, a lower angle lifts it |
| `ARM_MIN` | 110, the top |
| `ARM_MAX` | 175, the lowest, just above the desk |
| `ARM_UP` / `ARM_DOWN` | 115 / 165 |
| Knob takeover | A turn of 20° or more, held for 0.4 s. The servo's start pulls the 5 V rail down and makes the knob reading jump; a shorter jump is ignored |

How to calibrate again: `firmware/README.md`, section Calibration.

## 11. Later changes

- The Arduino Motor Shield Rev3 uses D3, D8, D9, D11, D12, D13, A0 and A1. D9 and A0 clash with this wiring. When the shield returns for the drive motors, the arm servo moves to the PCA9685 (I2C on A4 and A5), and the knob is no longer needed.
- On the robot the servos get their supply from the second 12 V to 5 V buck converter, not from the Uno.
