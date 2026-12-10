// MaRobo - Arduino Uno sketch, mission 2 ("An arm that waves")
//
// One servo (the arm) on D9, one potentiometer (the knob) on A0.
//
// Modes
//   KNOB  default after power-up. The arm follows the knob.
//   CMD   the arm follows text commands from the Mac (MaRobo's block editor,
//         or the Arduino IDE Serial Monitor). The first ARM command switches
//         to CMD. Turning the knob clearly takes control back (KNOB again).
//   CAL   calibration for adults. The knob drives the full 0..180 degrees,
//         ignoring the limits, and the angle is printed so you can read the
//         real up and down limits of the arm on the stand.
//
// Serial: 115200 baud, one command per line, newline-terminated, any case.
//   PING          -> PONG MAROBO-UNO <version>
//   ARM <deg>     -> OK ARM <deg>   (clamped to ARM_MIN..ARM_MAX)
//                    DONE <deg>     (when the arm has arrived)
//   UP / DOWN     -> same as ARM ARM_UP / ARM ARM_DOWN
//   CENTER        -> same as ARM 90 (clamped)
//   KNOB          -> OK KNOB
//   CAL           -> OK CAL, then "CAL <deg>" lines while the knob moves
//   STATUS        -> STATUS <mode> <angle> <target> <min> <max>
//   anything else -> ERR <reason>
// Unprompted lines: READY MAROBO-UNO <version> after reset,
//                   MODE KNOB when the knob takes over.
//
// Note: opening the serial port resets the Uno. A host must wait for READY.
//
// MIT licence, written from scratch for this project.

#include <Servo.h>

// ---------------------------------------------------------------- settings

const char VERSION[] = "0.1.6";  // 0.1.6: renamed from OSCAR-UNO to MAROBO-UNO, no other change

const uint8_t SERVO_PIN = 9;
const uint8_t KNOB_PIN = A0;

// Arm limits in degrees. Higher angles lower the arm (found on the stand,
// 9 Dec 2026). Horn fitted pointing down at 165, so the rest pose has room
// both ways and stays off the servo's end stop. Provisional values: find the
// desk contact and the top with CAL, then ARM_MAX = desk - 3, ARM_MIN = top + 5.
const int ARM_MIN = 110;
const int ARM_MAX = 175;

// Positions used by the UP and DOWN picture blocks. Swap them if your servo
// is mounted the other way round.
const int ARM_UP = 115;
const int ARM_DOWN = 165;

// Speed: one degree per SLEW_MS milliseconds. 4 ms is about 250 deg/s,
// quick enough for a wave, gentle on the gears and on the USB supply.
const unsigned long SLEW_MS = 4;

// Knob filtering
const int KNOB_DEADBAND = 2;         // degrees of change ignored (jitter)
const int KNOB_TAKEOVER = 20;        // degrees of turning that ends CMD mode
// The turn must hold this long. A moving servo pulls the 5 V rail down for a
// moment and makes the knob reading jump; that must not end a block program.
const unsigned long KNOB_TAKEOVER_MS = 400;
const unsigned long KNOB_EVERY_MS = 20;

// ------------------------------------------------------------------- state

enum Mode { MODE_KNOB, MODE_CMD, MODE_CAL };

Servo arm;
Mode mode = MODE_KNOB;

int angle = 90;          // where the servo is now
int target = 90;         // where it is going
bool announceDone = false;

int knobAtCmdStart = 0;  // knob position (0..180) when CMD mode began
bool takeoverPending = false;
unsigned long takeoverSinceMs = 0;
int lastKnobTarget = -1;
unsigned long lastKnobMs = 0;
unsigned long lastStepMs = 0;

char line[32];
uint8_t lineLen = 0;
bool lineOverflow = false;

// ----------------------------------------------------------------- helpers

int clampArm(int deg) {
  if (deg < ARM_MIN) return ARM_MIN;
  if (deg > ARM_MAX) return ARM_MAX;
  return deg;
}

// Knob as 0..180, averaged over 8 readings to calm the noise.
int readKnobDegrees() {
  long sum = 0;
  for (uint8_t i = 0; i < 8; i++) sum += analogRead(KNOB_PIN);
  int raw = sum / 8;
  return map(raw, 0, 1023, 0, 180);
}

const char* modeName() {
  switch (mode) {
    case MODE_CMD: return "CMD";
    case MODE_CAL: return "CAL";
    default:       return "KNOB";
  }
}

void setTarget(int deg) {
  target = deg;
  announceDone = (mode == MODE_CMD);
}

void enterCmdMode() {
  if (mode != MODE_CMD) knobAtCmdStart = readKnobDegrees();
  mode = MODE_CMD;
  takeoverPending = false;
}

void enterKnobMode() {
  mode = MODE_KNOB;
  announceDone = false;
  lastKnobTarget = -1;  // pick up the knob position on the next read
}

void commandArm(int deg) {
  enterCmdMode();
  int c = clampArm(deg);
  setTarget(c);
  Serial.print(F("OK ARM "));
  Serial.println(c);
  if (c == angle) {  // already there
    announceDone = false;
    Serial.print(F("DONE "));
    Serial.println(c);
  }
}

// Parses a whole decimal number, optional leading minus. False if not a number.
bool parseInt(const char* s, int& out) {
  while (*s == ' ') s++;
  bool neg = false;
  if (*s == '-') { neg = true; s++; }
  if (*s < '0' || *s > '9') return false;
  long v = 0;
  while (*s >= '0' && *s <= '9') {
    v = v * 10 + (*s - '0');
    if (v > 10000) return false;
    s++;
  }
  while (*s == ' ') s++;
  if (*s != '\0') return false;
  out = neg ? -v : v;
  return true;
}

// ---------------------------------------------------------------- commands

void handleLine(char* cmd) {
  // upper-case in place, trim leading spaces
  for (char* p = cmd; *p; p++) {
    if (*p >= 'a' && *p <= 'z') *p -= 32;
  }
  while (*cmd == ' ') cmd++;
  if (*cmd == '\0') return;

  if (strcmp(cmd, "PING") == 0) {
    Serial.print(F("PONG MAROBO-UNO "));
    Serial.println(VERSION);
  } else if (strncmp(cmd, "ARM", 3) == 0 && (cmd[3] == ' ' || cmd[3] == '\0')) {
    int deg;
    if (!parseInt(cmd + 3, deg)) {
      Serial.println(F("ERR ARM needs a number, e.g. ARM 90"));
    } else {
      commandArm(deg);
    }
  } else if (strcmp(cmd, "UP") == 0) {
    commandArm(ARM_UP);
  } else if (strcmp(cmd, "DOWN") == 0) {
    commandArm(ARM_DOWN);
  } else if (strcmp(cmd, "CENTER") == 0) {
    commandArm(90);
  } else if (strcmp(cmd, "KNOB") == 0) {
    enterKnobMode();
    Serial.println(F("OK KNOB"));
  } else if (strcmp(cmd, "CAL") == 0) {
    mode = MODE_CAL;
    announceDone = false;
    lastKnobTarget = -1;
    Serial.println(F("OK CAL"));
  } else if (strcmp(cmd, "STATUS") == 0) {
    Serial.print(F("STATUS "));
    Serial.print(modeName());
    Serial.print(' ');
    Serial.print(angle);
    Serial.print(' ');
    Serial.print(target);
    Serial.print(' ');
    Serial.print(ARM_MIN);
    Serial.print(' ');
    Serial.println(ARM_MAX);
  } else {
    Serial.println(F("ERR unknown command"));
  }
}

void readSerial() {
  while (Serial.available() > 0) {
    char c = Serial.read();
    if (c == '\r') continue;
    // Bytes outside printable ASCII are noise from the reset when a host opens the port.
    if (c != '\n' && (c < 32 || c > 126)) continue;
    if (c == '\n') {
      line[lineLen] = '\0';
      if (lineOverflow) {
        Serial.println(F("ERR line too long"));
      } else {
        handleLine(line);
      }
      lineLen = 0;
      lineOverflow = false;
    } else if (lineLen < sizeof(line) - 1) {
      line[lineLen++] = c;
    } else {
      lineOverflow = true;
    }
  }
}

// -------------------------------------------------------------------- knob

void updateKnob() {
  unsigned long now = millis();
  if (now - lastKnobMs < KNOB_EVERY_MS) return;
  lastKnobMs = now;

  int k = readKnobDegrees();

  if (mode == MODE_CMD) {
    if (abs(k - knobAtCmdStart) < KNOB_TAKEOVER) {
      takeoverPending = false;   // a short jump: ignore it
      return;
    }
    if (!takeoverPending) {
      takeoverPending = true;
      takeoverSinceMs = now;
      return;
    }
    if (now - takeoverSinceMs < KNOB_TAKEOVER_MS) return;
    takeoverPending = false;
    enterKnobMode();
    Serial.println(F("MODE KNOB"));
  }

  int t = (mode == MODE_CAL) ? k : map(k, 0, 180, ARM_MIN, ARM_MAX);
  if (lastKnobTarget < 0 || abs(t - lastKnobTarget) >= KNOB_DEADBAND) {
    lastKnobTarget = t;
    setTarget(t);
    if (mode == MODE_CAL) {
      Serial.print(F("CAL "));
      Serial.println(t);
    }
  }
}

// ------------------------------------------------------------------ motion

void updateServo() {
  unsigned long now = millis();
  if (now - lastStepMs < SLEW_MS) return;
  lastStepMs = now;

  if (angle < target) angle++;
  else if (angle > target) angle--;
  else {
    if (announceDone) {
      announceDone = false;
      Serial.print(F("DONE "));
      Serial.println(angle);
    }
    return;
  }
  arm.write(angle);
}

// -------------------------------------------------------------------- main

void setup() {
  Serial.begin(115200);

  // Start where the knob is, so the arm does not jump on power-up.
  int start = map(readKnobDegrees(), 0, 180, ARM_MIN, ARM_MAX);
  angle = start;
  target = start;
  lastKnobTarget = start;
  arm.write(angle);  // set the position before the first pulse goes out
  arm.attach(SERVO_PIN);

  Serial.print(F("READY MAROBO-UNO "));
  Serial.println(VERSION);
}

void loop() {
  readSerial();
  updateKnob();
  updateServo();
}
