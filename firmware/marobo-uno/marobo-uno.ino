// MaRobo - Arduino Uno sketch
//   mission 2 ("An arm that waves"):    one servo (the arm) on D9, a knob on A0
//   mission 5 ("A head with feelings"): five head servos on a PCA9685 servo
//                                       driver, I2C on A4 (SDA) and A5 (SCL)
// The head part is optional: without the servo driver the sketch behaves like
// the mission 2 sketch.
//
// Arm modes
//   KNOB  default after power-up. The arm follows the knob.
//   CMD   the arm follows text commands from the host (MaRobo's block editor,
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
// Head. Servo names, in the order used everywhere (the order of the stock
// chillibasket sketch): HEAD (rotation), NECKT (neck top), NECKB (neck
// bottom), EYER (right eye), EYEL (left eye). Driver channels 0 to 4.
// After a reset the head servos get no signal and hang limp ("asleep"). The
// first move wakes them: each servo jumps to its target, one after the other.
// Every move is clamped to that servo's limits (lowest, rest, highest), which
// are kept in the EEPROM and set with LIMIT. Until then they are 70 90 110.
//   WAKE                      -> OK POSE ..., DONE POSE   (all to rest)
//   RELAX                     -> OK RELAX   (no signal, servos limp)
//   POSE h nt nb er el [ms]   -> OK POSE h nt nb er el  (clamped)
//                                DONE POSE              (all have arrived)
//                                ms: time for the move, default 600
//   HEAD <deg>, NECKT, NECKB, EYER, EYEL
//                             -> OK HEAD <deg>, DONE HEAD <deg>
//   LOOK h nt [nb er el]      -> no reply. For streams of small moves: the
//                                head following a face, a slider being dragged
//   RAW <name> <deg>          -> OK RAW <name> <deg>, DONE <name> <deg>
//                                Adults only: ignores the limits. For finding them
//   LIMIT <name> lo rest hi   -> OK LIMIT <name> lo rest hi  (saved)
//   LIMITS                    -> five LIMIT lines, then OK LIMITS
//   HSTATUS                   -> HSTATUS <PCA|NOPCA> <AWAKE|ASLEEP> h nt nb er el
//
// Note: opening the serial port resets the Uno. A host must wait for READY.
//
// MIT licence, written from scratch for this project.

#include <EEPROM.h>
#include <Servo.h>
#include <Wire.h>

// ---------------------------------------------------------------- settings

const char VERSION[] = "0.2.0";  // 0.2.0: head servos on the PCA9685 (mission 5)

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

// Head: PCA9685 servo driver at its default address, 50 pulses a second.
const uint8_t PCA_ADDRESS = 0x40;
const uint8_t PCA_PRESCALE = 121;          // 25 MHz / (4096 * 50 Hz) - 1
const unsigned long PCA_PERIOD_US = 19988; // what that prescale really gives
// Pulse width for 0 and 180 degrees, the same as the Servo library uses.
const int PULSE_MIN_US = 544;
const int PULSE_MAX_US = 2400;

const uint8_t HEAD_SERVOS = 5;
enum { H_HEAD, H_NECKT, H_NECKB, H_EYER, H_EYEL };   // = driver channel
const char N0[] PROGMEM = "HEAD";
const char N1[] PROGMEM = "NECKT";
const char N2[] PROGMEM = "NECKB";
const char N3[] PROGMEM = "EYER";
const char N4[] PROGMEM = "EYEL";
const char* const HEAD_NAMES[HEAD_SERVOS] PROGMEM = { N0, N1, N2, N3, N4 };

// Limits until LIMIT has stored real ones: a small range around the middle.
const uint8_t LIMIT_LO = 70, LIMIT_REST = 90, LIMIT_HI = 110;

const unsigned long HEAD_TICK_MS = 20;     // one servo pulse
const unsigned int POSE_MS = 600;          // default time for a move
const int MAX_SPEED = 200;                 // degrees per second, averaged over a move
const int RAW_SPEED = 60;                  // RAW moves slowly: the limits are off
const int CHASE_STEP = 24;                 // LOOK: at most 2.4 degrees per pulse
const unsigned int WAKE_GAP_MS = 150;      // servos switch on one after the other
const unsigned int WAKE_SETTLE_MS = 350;   // time for the jump to the first position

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

char line[48];
uint8_t lineLen = 0;
bool lineOverflow = false;

// Head. Positions are in tenths of a degree, so slow moves stay smooth.
struct Limits { uint8_t lo, rest, hi; };
enum HeadMove { H_IDLE, H_TWEEN, H_CHASE };

bool pcaFound = false;
Limits limits[HEAD_SERVOS];
bool hLive[HEAD_SERVOS];           // gets a signal
uint8_t hMove[HEAD_SERVOS];
int hPos[HEAD_SERVOS];             // where it is
int hFrom[HEAD_SERVOS];            // tween: start
int hTo[HEAD_SERVOS];              // tween or chase: target
unsigned long hStart[HEAD_SERVOS]; // tween: when it began
unsigned int hTime[HEAD_SERVOS];   // tween: how long it takes
unsigned int hWakeAt[HEAD_SERVOS]; // tween from asleep: signal on after this many ms
bool hAnnounce[HEAD_SERVOS];       // say DONE <name> <deg> on arrival
bool poseAnnounce = false;         // say DONE POSE when all have arrived
unsigned long lastHeadMs = 0;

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

// -------------------------------------------------------------------- head

void printHeadName(uint8_t i) {
  Serial.print((const __FlashStringHelper*)pgm_read_ptr(&HEAD_NAMES[i]));
}

// Which head servo is named at the start of s? -1 if none. `rest` then points
// behind the name.
int8_t headIndex(const char* s, const char*& rest) {
  for (uint8_t i = 0; i < HEAD_SERVOS; i++) {
    const char* name = (const char*)pgm_read_ptr(&HEAD_NAMES[i]);
    size_t n = strlen_P(name);
    if (strncmp_P(s, name, n) == 0 && (s[n] == ' ' || s[n] == '\0')) {
      rest = s + n;
      return i;
    }
  }
  return -1;
}

// Reads the next whole number at p and moves p behind it. False if there is none.
bool nextInt(const char*& p, int& out) {
  while (*p == ' ') p++;
  bool neg = false;
  if (*p == '-') { neg = true; p++; }
  if (*p < '0' || *p > '9') return false;
  long v = 0;
  while (*p >= '0' && *p <= '9') {
    v = v * 10 + (*p - '0');
    if (v > 10000) return false;
    p++;
  }
  if (*p != ' ' && *p != '\0') return false;
  out = neg ? -v : v;
  return true;
}

bool atEnd(const char* p) {
  while (*p == ' ') p++;
  return *p == '\0';
}

// ---- the servo driver (PCA9685), four small I2C writes

bool pcaWrite(uint8_t reg, const uint8_t* data, uint8_t n) {
  Wire.beginTransmission(PCA_ADDRESS);
  Wire.write(reg);
  Wire.write(data, n);
  return Wire.endTransmission() == 0;
}

bool pcaWrite1(uint8_t reg, uint8_t value) {
  return pcaWrite(reg, &value, 1);
}

// "No signal" for one channel (reg 0x06 + 4 * channel) or for all (reg 0xFA).
bool pcaOff(uint8_t reg) {
  const uint8_t off[4] = { 0, 0, 0, 0x10 };
  return pcaWrite(reg, off, 4);
}

bool pcaBegin() {
  if (!pcaWrite1(0x00, 0x10)) return false;  // MODE1: sleep, so the prescaler can be set
  pcaWrite1(0xFE, PCA_PRESCALE);
  pcaWrite1(0x00, 0x20);                     // MODE1: run, registers count up by themselves
  delay(1);                                  // the oscillator needs half a millisecond
  return pcaOff(0xFA);
}

// Servo pulse for a position in tenths of a degree.
void pcaPulse(uint8_t channel, int tenths) {
  long us = PULSE_MIN_US + (long)tenths * (PULSE_MAX_US - PULSE_MIN_US) / 1800;
  unsigned int counts = (us * 4096L + PCA_PERIOD_US / 2) / PCA_PERIOD_US;
  const uint8_t d[4] = { 0, 0, (uint8_t)(counts & 0xFF), (uint8_t)(counts >> 8) };
  if (!pcaWrite(0x06 + 4 * channel, d, 4)) pcaFound = false;  // unplugged: look for it again later
}

void headAsleep() {
  for (uint8_t i = 0; i < HEAD_SERVOS; i++) {
    hLive[i] = false;
    hMove[i] = H_IDLE;
    hAnnounce[i] = false;
  }
  poseAnnounce = false;
}

// True if the servo driver answers. Looks for it again if it was missing.
bool headReady() {
  if (!pcaFound) {
    pcaFound = pcaBegin();
    if (pcaFound) headAsleep();
  }
  if (!pcaFound) Serial.println(F("ERR no servo driver (PCA9685) found"));
  return pcaFound;
}

// ---- limits in the EEPROM: 'M' 'H' 1, five times lo rest hi, checksum

bool limitsOk(uint8_t lo, uint8_t rest, uint8_t hi) {
  return lo <= rest && rest <= hi && hi <= 180;
}

void loadLimits() {
  bool ok = EEPROM.read(0) == 'M' && EEPROM.read(1) == 'H' && EEPROM.read(2) == 1;
  uint8_t sum = 0;
  for (uint8_t i = 0; i < HEAD_SERVOS; i++) {
    limits[i].lo = EEPROM.read(3 + 3 * i);
    limits[i].rest = EEPROM.read(4 + 3 * i);
    limits[i].hi = EEPROM.read(5 + 3 * i);
    sum += limits[i].lo + limits[i].rest + limits[i].hi;
    if (!limitsOk(limits[i].lo, limits[i].rest, limits[i].hi)) ok = false;
  }
  if (EEPROM.read(3 + 3 * HEAD_SERVOS) != (uint8_t)~sum) ok = false;
  if (ok) return;
  for (uint8_t i = 0; i < HEAD_SERVOS; i++) {
    limits[i].lo = LIMIT_LO;
    limits[i].rest = LIMIT_REST;
    limits[i].hi = LIMIT_HI;
  }
}

void saveLimits() {
  EEPROM.update(0, 'M');
  EEPROM.update(1, 'H');
  EEPROM.update(2, 1);
  uint8_t sum = 0;
  for (uint8_t i = 0; i < HEAD_SERVOS; i++) {
    EEPROM.update(3 + 3 * i, limits[i].lo);
    EEPROM.update(4 + 3 * i, limits[i].rest);
    EEPROM.update(5 + 3 * i, limits[i].hi);
    sum += limits[i].lo + limits[i].rest + limits[i].hi;
  }
  EEPROM.update(3 + 3 * HEAD_SERVOS, (uint8_t)~sum);
}

void printLimit(uint8_t i) {
  Serial.print(F("LIMIT "));
  printHeadName(i);
  Serial.print(' ');
  Serial.print(limits[i].lo);
  Serial.print(' ');
  Serial.print(limits[i].rest);
  Serial.print(' ');
  Serial.println(limits[i].hi);
}

// ---- moves

int clampHead(uint8_t i, int deg) {
  if (deg < limits[i].lo) return limits[i].lo;
  if (deg > limits[i].hi) return limits[i].hi;
  return deg;
}

// The time a move from where servo i is to `tenths` needs at `speed` degrees a second.
unsigned int moveTime(uint8_t i, int tenths, int speed) {
  return (unsigned int)((long)abs(tenths - hPos[i]) * 100 / speed);
}

// Starts a smooth move of servo i to `tenths` that takes `ms`. A servo that is
// asleep cannot glide, because nobody knows where it stands: it gets its signal
// `wakeAt` ms from now and jumps there.
void headTween(uint8_t i, int tenths, unsigned int ms, unsigned int wakeAt) {
  hTo[i] = tenths;
  hStart[i] = millis();
  if (hLive[i]) {
    hFrom[i] = hPos[i];
    hTime[i] = ms;
  } else {
    hFrom[i] = tenths;
    hPos[i] = tenths;
    hWakeAt[i] = wakeAt;
    hTime[i] = max(ms, wakeAt + WAKE_SETTLE_MS);
  }
  hMove[i] = H_TWEEN;
}

// All five servos to a pose, arriving together.
void commandPose(const int* deg, unsigned int ms) {
  int to[HEAD_SERVOS];
  uint8_t asleep = 0;
  for (uint8_t i = 0; i < HEAD_SERVOS; i++) {
    to[i] = clampHead(i, deg[i]) * 10;
    if (hLive[i]) ms = max(ms, moveTime(i, to[i], MAX_SPEED));
    else asleep++;
  }
  if (asleep) ms = max(ms, (asleep - 1) * WAKE_GAP_MS + WAKE_SETTLE_MS);
  asleep = 0;
  Serial.print(F("OK POSE"));
  for (uint8_t i = 0; i < HEAD_SERVOS; i++) {
    unsigned int wakeAt = hLive[i] ? 0 : WAKE_GAP_MS * asleep++;
    headTween(i, to[i], ms, wakeAt);
    hAnnounce[i] = false;
    Serial.print(' ');
    Serial.print(to[i] / 10);
  }
  Serial.println();
  poseAnnounce = true;
}

// One servo. `speed` in degrees a second; limits off for RAW.
void commandHeadServo(uint8_t i, int deg, bool raw) {
  int to = (raw ? constrain(deg, 0, 180) : clampHead(i, deg)) * 10;
  unsigned int ms = raw ? moveTime(i, to, RAW_SPEED) : max(moveTime(i, to, MAX_SPEED), POSE_MS / 2);
  headTween(i, to, ms, 0);
  hAnnounce[i] = true;
  Serial.print(raw ? F("OK RAW ") : F("OK "));
  printHeadName(i);
  Serial.print(' ');
  Serial.println(to / 10);
}

// LOOK: new targets that the servos chase, without replies.
void commandLook(const int* deg, uint8_t count) {
  uint8_t asleep = 0;
  for (uint8_t i = 0; i < count; i++) {
    int to = clampHead(i, deg[i]) * 10;
    if (hLive[i]) {
      hTo[i] = to;
      hMove[i] = H_CHASE;
    } else {
      headTween(i, to, 0, WAKE_GAP_MS * asleep++);
    }
    hAnnounce[i] = false;
  }
}

// Head commands. False if cmd is not one of them.
bool handleHead(const char* cmd) {
  const char* p;
  int v[HEAD_SERVOS + 1];

  if (strcmp(cmd, "WAKE") == 0) {
    if (!headReady()) return true;
    for (uint8_t i = 0; i < HEAD_SERVOS; i++) v[i] = limits[i].rest;
    commandPose(v, POSE_MS);
  } else if (strcmp(cmd, "RELAX") == 0) {
    if (!headReady()) return true;
    pcaOff(0xFA);
    headAsleep();
    Serial.println(F("OK RELAX"));
  } else if (strncmp(cmd, "POSE ", 5) == 0 || strncmp(cmd, "LOOK ", 5) == 0) {
    bool look = cmd[0] == 'L';
    p = cmd + 4;
    uint8_t n = 0;
    while (n <= HEAD_SERVOS && nextInt(p, v[n])) n++;
    bool ok = atEnd(p) && (look ? (n == 2 || n == HEAD_SERVOS) : (n == HEAD_SERVOS || n == HEAD_SERVOS + 1));
    if (!ok) {
      Serial.println(look ? F("ERR LOOK needs 2 or 5 numbers") : F("ERR POSE needs 5 numbers, and a time if you like"));
    } else if (headReady()) {
      if (look) commandLook(v, n);
      else commandPose(v, n > HEAD_SERVOS ? constrain(v[HEAD_SERVOS], 100, 10000) : POSE_MS);
    }
  } else if (strcmp(cmd, "LIMITS") == 0) {
    for (uint8_t i = 0; i < HEAD_SERVOS; i++) printLimit(i);
    Serial.println(F("OK LIMITS"));
  } else if (strcmp(cmd, "HSTATUS") == 0) {
    bool awake = false;
    for (uint8_t i = 0; i < HEAD_SERVOS; i++) awake = awake || hLive[i];
    Serial.print(pcaFound ? F("HSTATUS PCA ") : F("HSTATUS NOPCA "));
    Serial.print(awake ? F("AWAKE") : F("ASLEEP"));
    for (uint8_t i = 0; i < HEAD_SERVOS; i++) {
      Serial.print(' ');
      Serial.print((hPos[i] + 5) / 10);
    }
    Serial.println();
  } else if (strncmp(cmd, "RAW ", 4) == 0 || strncmp(cmd, "LIMIT ", 6) == 0) {
    bool raw = cmd[0] == 'R';
    const char* q = cmd + (raw ? 4 : 6);
    while (*q == ' ') q++;
    int8_t i = headIndex(q, p);
    uint8_t n = 0;
    while (i >= 0 && n < 4 && nextInt(p, v[n])) n++;
    if (i < 0 || !atEnd(p) || n != (raw ? 1 : 3)) {
      Serial.println(raw ? F("ERR RAW needs a name and a number, e.g. RAW HEAD 90")
                         : F("ERR LIMIT needs a name and 3 numbers, e.g. LIMIT HEAD 40 90 140"));
    } else if (raw) {
      if (headReady()) commandHeadServo(i, v[0], true);
    } else if (v[0] < 0 || v[0] > v[1] || v[1] > v[2] || v[2] > 180) {
      Serial.println(F("ERR LIMIT wants lowest <= rest <= highest, all 0 to 180"));
    } else {
      limits[i].lo = v[0];
      limits[i].rest = v[1];
      limits[i].hi = v[2];
      saveLimits();
      Serial.print(F("OK "));
      printLimit(i);
    }
  } else {
    int8_t i = headIndex(cmd, p);
    if (i < 0) return false;
    if (!nextInt(p, v[0]) || !atEnd(p)) {
      Serial.println(F("ERR needs a number, e.g. HEAD 90"));
    } else if (headReady()) {
      commandHeadServo(i, v[0], false);
    }
  }
  return true;
}

// Moves the head servos a step, 50 times a second.
void updateHead() {
  unsigned long now = millis();
  if (now - lastHeadMs < HEAD_TICK_MS) return;
  lastHeadMs = now;
  if (!pcaFound) return;

  bool moving = false;
  for (uint8_t i = 0; i < HEAD_SERVOS; i++) {
    if (hMove[i] == H_IDLE) continue;
    int pos = hPos[i];
    bool arrived = false;

    if (hMove[i] == H_TWEEN) {
      unsigned long t = now - hStart[i];
      if (!hLive[i] && t >= hWakeAt[i]) {
        hLive[i] = true;
        pcaPulse(i, pos);
      }
      if (t >= hTime[i]) {
        pos = hTo[i];
        arrived = true;
      } else if (hFrom[i] != hTo[i]) {
        unsigned long u = t * 1024UL / hTime[i];
        unsigned long ease = (u * u * (3072UL - 2 * u)) >> 20;  // slow, fast, slow: 0..1024
        pos = hFrom[i] + (long)(hTo[i] - hFrom[i]) * (long)ease / 1024;
      }
    } else {  // H_CHASE: a third of the way each pulse, so it slows down as it gets there
      int d = hTo[i] - pos;
      int step = d / 3;
      if (step == 0) step = (d > 0) - (d < 0);
      pos += constrain(step, -CHASE_STEP, CHASE_STEP);
      arrived = pos == hTo[i];
    }

    if (pos != hPos[i]) {
      hPos[i] = pos;
      if (hLive[i]) pcaPulse(i, pos);
    }
    if (!arrived) {
      moving = true;
      continue;
    }
    hMove[i] = H_IDLE;
    if (hAnnounce[i]) {
      hAnnounce[i] = false;
      Serial.print(F("DONE "));
      printHeadName(i);
      Serial.print(' ');
      Serial.println(pos / 10);
    }
  }
  if (poseAnnounce && !moving) {
    poseAnnounce = false;
    Serial.println(F("DONE POSE"));
  }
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
  } else if (!handleHead(cmd)) {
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

  // Head: limits from the EEPROM, servo driver on I2C. The head stays asleep
  // (no signal) until the first head command.
  loadLimits();
  for (uint8_t i = 0; i < HEAD_SERVOS; i++) hPos[i] = limits[i].rest * 10;
  headAsleep();
  Wire.begin();
#if defined(WIRE_HAS_TIMEOUT)
  Wire.setWireTimeout(3000, true);  // a loose wire must not hang the sketch
#endif
  pcaFound = pcaBegin();

  Serial.print(F("READY MAROBO-UNO "));
  Serial.println(VERSION);
}

void loop() {
  readSerial();
  updateKnob();
  updateServo();
  updateHead();
}
