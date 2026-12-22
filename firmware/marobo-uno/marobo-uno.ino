// MaRobo - Arduino Uno sketch
//   mission 2 ("An arm that waves"):    one servo (the arm) on D9, a knob on A0
//   mission 5 ("A head with feelings"): five head servos on a PCA9685 servo
//                                       driver, I2C on A4 (SDA) and A5 (SCL)
//   missions 9 to 12 (driving):         two motors on the Arduino Motor Shield, two
//                                       distance sensors VL53L0X behind a TCA9548A
//                                       multiplexer, the battery on A2, and both arms
//                                       on the servo driver, channels 5 and 6
// Each part is optional. Without the servo driver the sketch behaves like the mission 2
// sketch. The motors are off limits until somebody says that they are there:
//
// Body: what the Uno is built into. The motor shield uses the same pins as the desk arm
// and the knob (D9 and A0), so it can only be one of these:
//   BODY DESK     as delivered. Arm on D9, knob on A0, no motors
//   BODY ROBOT    motor shield, both sensors, both arms on the servo driver. He drives
//                 forward only when both sensors work and see no wall and no edge
//   BODY BENCH    the same without sensors, for a track that turns in the air. Not stored:
//                 after a reset it is DESK or ROBOT again. NEVER put him on the floor in BENCH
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
// Arms on the servo driver (BODY ROBOT and BENCH). Names ARML and ARMR, his left and right.
//   ARML <deg>, ARML UP, ARML DOWN -> OK ARML <deg>, DONE ARML <deg>
//   Down is the rest value of its LIMIT, up is the limit that is further away from it.
//   RAW and LIMIT take these two names as well. UP, DOWN and ARM move the desk arm only.
//
// Driving (BODY ROBOT and BENCH)
//   DRIVE <left> <right>      -> no reply. -255 to 255, where 255 is as fast as CAP allows.
//                                Has to be repeated: 0.4 s without a DRIVE line and he stops
//   STOP                      -> OK STOP    (at once, no ramp)
//   DSTATUS                   -> DSTATUS <body> <left> <right> <wall mm> <floor mm> <battery mV> <why>
//                                -1 mm: that sensor does not work. why: FREE or a reason as below
//   FLOOR                     -> OK FLOOR <mm>   He stands on a flat floor: remember this distance
//   WALL <mm>                 -> OK WALL <mm>    Stop this far from a wall (100 to 1000)
//   CAP <60..255>             -> OK CAP <n>      Top speed, 255 is the full battery voltage
//   SAFE                      -> SAFE <cap> <wall mm> <floor mm>    (floor 0: not measured yet)
// He stops by himself and says why, once:
//   STOPPED WALL     something in front. Backwards and turning still work
//   STOPPED EDGE     no floor ahead. Only straight backwards still works
//   STOPPED SENSOR   a distance sensor is silent. Forward does not work
//   STOPPED FLOOR    FLOOR was never measured. Forward does not work
//   STOPPED BLOCKED  a motor pulls too much current. Everything waits for STOP or DRIVE 0 0
//   STOPPED SILENT   the Pi said nothing for 0.4 s while he was driving
//   CLEAR            the reason is gone
// Nothing looks backwards. He can back off a step: that is why backwards is slow.
//   BATTERY LOW <mV>, BATTERY EMPTY <mV>   once a minute
//
// Library needed: "VL53L0X" by Pololu (Arduino IDE: Tools > Manage Libraries).
//
// Note: opening the serial port resets the Uno. A host must wait for READY.
//
// MIT licence, written from scratch for this project.

#include <EEPROM.h>
#include <Servo.h>
#include <VL53L0X.h>
#include <Wire.h>
#include <avr/wdt.h>

// ---------------------------------------------------------------- settings

const char VERSION[] = "0.3.0";  // 0.3.0: motors, sensors, battery, two arms (missions 9 to 12)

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

const uint8_t HEAD_SERVOS = 5;                        // the ones in POSE, LOOK and WAKE
const uint8_t SERVOS = 7;                             // and the two arms
enum { H_HEAD, H_NECKT, H_NECKB, H_EYER, H_EYEL, H_ARML, H_ARMR };   // = driver channel
const char N0[] PROGMEM = "HEAD";
const char N1[] PROGMEM = "NECKT";
const char N2[] PROGMEM = "NECKB";
const char N3[] PROGMEM = "EYER";
const char N4[] PROGMEM = "EYEL";
const char N5[] PROGMEM = "ARML";
const char N6[] PROGMEM = "ARMR";
const char* const HEAD_NAMES[SERVOS] PROGMEM = { N0, N1, N2, N3, N4, N5, N6 };

// Limits until LIMIT has stored real ones: a small range around the middle.
const uint8_t LIMIT_LO = 70, LIMIT_REST = 90, LIMIT_HI = 110;

const unsigned long HEAD_TICK_MS = 20;     // one servo pulse
const unsigned int POSE_MS = 600;          // default time for a move
const int MAX_SPEED = 200;                 // degrees per second, averaged over a move
const int RAW_SPEED = 60;                  // RAW moves slowly: the limits are off
const int CHASE_STEP = 24;                 // LOOK: at most 2.4 degrees per pulse
const unsigned int WAKE_GAP_MS = 150;      // servos switch on one after the other
const unsigned int WAKE_SETTLE_MS = 350;   // time for the jump to the first position

// Driving. The pins are those of the Arduino Motor Shield Rev3; [0] is the left track.
const uint8_t PIN_DIR[2] = { 12, 13 };
const uint8_t PIN_PWM[2] = { 3, 11 };
const uint8_t PIN_BRAKE[2] = { 9, 8 };
const uint8_t PIN_CURRENT[2] = { A0, A1 };   // 1.65 V per ampere
const uint8_t PIN_BATTERY = A2;              // through 100 k and 47 k

const unsigned long DRIVE_TICK_MS = 20;
const unsigned long SILENT_MS = 400;         // longest pause between two DRIVE lines
const int RAMP_UP = 5;                       // per tick, of 255: about a second to full speed
const int RAMP_DOWN = 20;
const int LEAST_PWM = 45;                    // below this the motors only hum
const int CAP_DEFAULT = 130;                 // about half speed: she drives
const int BACK_MOST = 130;                   // of 255: nobody looks backwards
const int CURRENT_MOST = 608;                // 1.8 A. The shield allows 2 A for each motor
const unsigned long CURRENT_MS = 300;        // a motor that starts pulls more for a moment

const uint8_t MUX_ADDRESS = 0x71;            // A0 of the multiplexer is tied to 5 V
enum { S_WALL, S_FLOOR };                    // = multiplexer channel
const int WALL_DEFAULT = 300;                // millimetres
const int WALL_BACK = 50;                    // free again when it is this much further away
const int EDGE_MM = 40;                      // the floor is this much too far away: an edge
const unsigned long SENSOR_STALE_MS = 250;   // no new distance for this long: it does not work
const unsigned long SENSOR_RETRY_MS = 2000;
const unsigned long EYE_EVERY_MS = 5;        // ask one of the two sensors this often

const unsigned long BATTERY_EVERY_MS = 500;
const int BATTERY_LOW_MV = 10200;            // three cells at 3.4 V. The cutoff comes at 9.6 V
const int BATTERY_EMPTY_MV = 9900;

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
Limits limits[SERVOS];
bool hLive[SERVOS];           // gets a signal
uint8_t hMove[SERVOS];
int hPos[SERVOS];             // where it is
int hFrom[SERVOS];            // tween: start
int hTo[SERVOS];              // tween or chase: target
unsigned long hStart[SERVOS]; // tween: when it began
unsigned int hTime[SERVOS];   // tween: how long it takes
unsigned int hWakeAt[SERVOS]; // tween from asleep: signal on after this many ms
bool hAnnounce[SERVOS];       // say DONE <name> <deg> on arrival
bool poseAnnounce = false;         // say DONE POSE when all have arrived
unsigned long lastHeadMs = 0;

// Driving
enum Body { DESK, ROBOT, BENCH };
enum Why { FREE, WALL, EDGE, SENSOR, FLOOR, BLOCKED, SILENT };
uint8_t body = DESK;
uint8_t why = FREE;                 // what keeps him from doing what DRIVE asks for
int wish[2] = { 0, 0 };             // what DRIVE asked for, -255 to 255
int speedNow[2] = { 0, 0 };         // where the ramp is
unsigned long lastDriveMs = 0;      // when the last DRIVE line came
unsigned long lastTickMs = 0;
unsigned long overMs[2] = { 0, 0 }; // since when a motor pulls too much, 0: it does not
int cap = CAP_DEFAULT;
int wallMm = WALL_DEFAULT;
int floorMm = 0;                    // 0: never measured

VL53L0X eyes[2];
bool eyeRuns[2] = { false, false }; // it has been started
bool eyeOk[2] = { false, false };   // and distances are coming in
int eyeMm[2] = { -1, -1 };
unsigned long eyeMs[2] = { 0, 0 };  // when the last distance came
unsigned long eyeTryMs = 0;
unsigned long eyeAskMs = 0;
uint8_t eyeTurn = 0;

long batteryMv = 0;                 // slow average, 0: not measured yet
unsigned long batteryMs = 0;
unsigned long batterySaidMs = 0;
bool batterySaid = false;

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
  for (uint8_t i = 0; i < SERVOS; i++) {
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
  for (uint8_t i = 0; i < SERVOS; i++) {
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

// ---- limits in the EEPROM: 'M' 'H' 2, seven times lo rest hi, checksum.
// Sketch 0.2.0 wrote 'M' 'H' 1 and five servos. Those limits are taken over.

bool limitsOk(uint8_t lo, uint8_t rest, uint8_t hi) {
  return lo <= rest && rest <= hi && hi <= 180;
}

void loadLimits() {
  uint8_t kind = EEPROM.read(2);
  uint8_t stored = kind == 2 ? SERVOS : HEAD_SERVOS;
  bool ok = EEPROM.read(0) == 'M' && EEPROM.read(1) == 'H' && (kind == 1 || kind == 2);
  uint8_t sum = 0;
  for (uint8_t i = 0; i < SERVOS; i++) {
    limits[i].lo = LIMIT_LO;
    limits[i].rest = LIMIT_REST;
    limits[i].hi = LIMIT_HI;
  }
  if (!ok) return;
  Limits read[SERVOS];
  for (uint8_t i = 0; i < stored; i++) {
    read[i].lo = EEPROM.read(3 + 3 * i);
    read[i].rest = EEPROM.read(4 + 3 * i);
    read[i].hi = EEPROM.read(5 + 3 * i);
    sum += read[i].lo + read[i].rest + read[i].hi;
    if (!limitsOk(read[i].lo, read[i].rest, read[i].hi)) return;
  }
  if (EEPROM.read(3 + 3 * stored) != (uint8_t)~sum) return;
  for (uint8_t i = 0; i < stored; i++) limits[i] = read[i];
}

void saveLimits() {
  EEPROM.update(0, 'M');
  EEPROM.update(1, 'H');
  EEPROM.update(2, 2);
  uint8_t sum = 0;
  for (uint8_t i = 0; i < SERVOS; i++) {
    EEPROM.update(3 + 3 * i, limits[i].lo);
    EEPROM.update(4 + 3 * i, limits[i].rest);
    EEPROM.update(5 + 3 * i, limits[i].hi);
    sum += limits[i].lo + limits[i].rest + limits[i].hi;
  }
  EEPROM.update(3 + 3 * SERVOS, (uint8_t)~sum);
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
    for (uint8_t i = 0; i < SERVOS; i++) printLimit(i);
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
    if (i >= HEAD_SERVOS && body == DESK) {
      Serial.println(F("ERR the desk arm is ARM, UP and DOWN. For two arms: BODY ROBOT"));
      return true;
    }
    if (i >= HEAD_SERVOS && (strcmp_P(p, PSTR(" UP")) == 0 || strcmp_P(p, PSTR(" DOWN")) == 0)) {
      const Limits& l = limits[i];
      v[0] = p[1] == 'D' ? l.rest : l.hi - l.rest >= l.rest - l.lo ? l.hi : l.lo;
      if (headReady()) commandHeadServo(i, v[0], false);
      return true;
    }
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
  for (uint8_t i = 0; i < SERVOS; i++) {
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
      if (i < HEAD_SERVOS) moving = true;   // DONE POSE does not wait for an arm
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

// ----------------------------------------------------------------- driving

const __FlashStringHelper* whyName(uint8_t w) {
  switch (w) {
    case WALL:    return F("WALL");
    case EDGE:    return F("EDGE");
    case SENSOR:  return F("SENSOR");
    case FLOOR:   return F("FLOOR");
    case BLOCKED: return F("BLOCKED");
    case SILENT:  return F("SILENT");
    default:      return F("FREE");
  }
}

const __FlashStringHelper* bodyName() {
  return body == DESK ? F("DESK") : body == ROBOT ? F("ROBOT") : F("BENCH");
}

// ---- settings in the EEPROM from address 32: 'M' 'D' body cap wall floor checksum

void loadDrive() {
  uint8_t b[9], sum = 0;      // wall and floor take two bytes each, low one first
  for (uint8_t i = 0; i < 9; i++) b[i] = EEPROM.read(32 + i);
  for (uint8_t i = 0; i < 8; i++) sum += b[i];
  if (b[0] != 'M' || b[1] != 'D' || b[8] != (uint8_t)~sum) return;
  if (b[2] != ROBOT && b[2] != DESK) return;
  body = b[2];
  cap = b[3];
  wallMm = b[4] | b[5] << 8;
  floorMm = b[6] | b[7] << 8;
}

void saveDrive() {
  uint8_t b[9] = { 'M', 'D', (uint8_t)(body == ROBOT ? ROBOT : DESK), (uint8_t)cap,
                   (uint8_t)(wallMm & 0xFF), (uint8_t)(wallMm >> 8), (uint8_t)(floorMm & 0xFF), (uint8_t)(floorMm >> 8), 0 };
  uint8_t sum = 0;
  for (uint8_t i = 0; i < 8; i++) sum += b[i];
  b[8] = ~sum;
  for (uint8_t i = 0; i < 9; i++) EEPROM.update(32 + i, b[i]);
}

// ---- the two motors

// One motor, -255 to 255 of what CAP allows. 0 brakes.
void motor(uint8_t m, int v) {
  int pwm = v == 0 ? 0 : LEAST_PWM + (long)abs(v) * (cap - LEAST_PWM) / 255;
  digitalWrite(PIN_DIR[m], v >= 0 ? HIGH : LOW);
  digitalWrite(PIN_BRAKE[m], v == 0 ? HIGH : LOW);
  analogWrite(PIN_PWM[m], pwm);
}

void halt() {
  for (uint8_t m = 0; m < 2; m++) {
    speedNow[m] = 0;
    motor(m, 0);
  }
}

// Which pins belong to whom. The shield and the desk arm share D9.
void useBody() {
  if (body == DESK) {
    if (!arm.attached()) {
      for (uint8_t m = 0; m < 2; m++) {
        analogWrite(PIN_PWM[m], 0);
        pinMode(PIN_PWM[m], INPUT);
        pinMode(PIN_DIR[m], INPUT);
        pinMode(PIN_BRAKE[m], INPUT);
      }
      arm.write(angle);
      arm.attach(SERVO_PIN);
      enterKnobMode();
    }
    return;
  }
  if (arm.attached()) arm.detach();
  for (uint8_t m = 0; m < 2; m++) {
    digitalWrite(PIN_PWM[m], LOW);
    pinMode(PIN_PWM[m], OUTPUT);
    pinMode(PIN_DIR[m], OUTPUT);
    pinMode(PIN_BRAKE[m], OUTPUT);
    wish[m] = 0;
    overMs[m] = 0;
  }
  why = FREE;
  halt();
}

// ---- the two distance sensors

bool muxTo(uint8_t channel) {
  Wire.beginTransmission(MUX_ADDRESS);
  Wire.write((uint8_t)(1 << channel));
  return Wire.endTransmission() == 0;
}

void startEye(uint8_t e) {
  eyeRuns[e] = eyeOk[e] = false;
  eyeMm[e] = -1;
  if (!muxTo(e)) return;
  eyes[e].setTimeout(60);
  if (!eyes[e].init()) return;
  eyes[e].setMeasurementTimingBudget(33000);
  eyes[e].startContinuous(40);        // 25 distances a second
  eyeRuns[e] = true;                  // eyeOk comes with the first distance
  eyeMs[e] = millis();
}

// Takes one look at one sensor, if it has something new. Never waits for it.
void updateEyes() {
  unsigned long now = millis();
  if (body == DESK || now - eyeAskMs < EYE_EVERY_MS) return;
  eyeAskMs = now;
  eyeTurn ^= 1;
  uint8_t e = eyeTurn;
  if (eyeRuns[e]) {
    if (muxTo(e) && (eyes[e].readReg(VL53L0X::RESULT_INTERRUPT_STATUS) & 0x07) && eyes[e].last_status == 0) {
      int mm = eyes[e].readRangeContinuousMillimeters();
      if (eyes[e].last_status == 0 && !eyes[e].timeoutOccurred()) {
        eyeMm[e] = mm;                // 8190: nothing in reach
        eyeMs[e] = now;
        eyeOk[e] = true;
      }
    }
    if (now - eyeMs[e] > SENSOR_STALE_MS) {
      eyeRuns[e] = eyeOk[e] = false;
      eyeMm[e] = -1;
    }
  } else if (speedNow[0] == 0 && speedNow[1] == 0 && now - eyeTryMs > SENSOR_RETRY_MS) {
    eyeTryMs = now;                   // starting a sensor takes a moment: only while he stands
    wdt_reset();
    startEye(e);
  }
}

// ---- may he?

// The reason why he must not move like this, or FREE.
uint8_t forbids(int l, int r) {
  if (body != ROBOT || (l == 0 && r == 0)) return FREE;
  bool forward = l + r > 0;
  bool straightBack = l <= 0 && r <= 0;
  if (floorMm > 0 && eyeOk[S_FLOOR] && eyeMm[S_FLOOR] > floorMm + EDGE_MM && !straightBack) return EDGE;
  if (!forward) return FREE;
  if (!eyeOk[S_WALL] || !eyeOk[S_FLOOR]) return SENSOR;
  if (floorMm == 0) return FLOOR;
  if (eyeMm[S_WALL] < wallMm + (why == WALL ? WALL_BACK : 0)) return WALL;
  return FREE;
}

void setWhy(uint8_t w) {
  if (w == why) return;
  why = w;
  if (w == FREE) {
    Serial.println(F("CLEAR"));
  } else {
    Serial.print(F("STOPPED "));
    Serial.println(whyName(w));
  }
}

void updateDrive() {
  unsigned long now = millis();
  if (body == DESK || now - lastTickMs < DRIVE_TICK_MS) return;
  lastTickMs = now;

  bool wants = wish[0] != 0 || wish[1] != 0;
  bool moves = speedNow[0] != 0 || speedNow[1] != 0;

  if (wants && now - lastDriveMs > SILENT_MS) {      // the Pi is gone
    wish[0] = wish[1] = 0;
    halt();
    setWhy(SILENT);
    return;
  }

  if (moves) {                                       // a motor that cannot turn
    for (uint8_t m = 0; m < 2; m++) {
      if (analogRead(PIN_CURRENT[m]) < CURRENT_MOST) overMs[m] = 0;
      else if (overMs[m] == 0) overMs[m] = now | 1;
      else if (now - overMs[m] > CURRENT_MS) {
        halt();
        setWhy(BLOCKED);
        overMs[0] = overMs[1] = 0;
        return;
      }
    }
  }
  if (why == BLOCKED) {                              // stays until somebody lets go
    if (!wants) setWhy(FREE);
    return;
  }

  uint8_t w = forbids(wish[0], wish[1]);
  if (w == FREE && moves) w = forbids(speedNow[0], speedNow[1]);   // still rolling out
  if (w != FREE) {
    halt();
    setWhy(w);
    return;
  }
  if (why != FREE && wants) setWhy(FREE);

  for (uint8_t m = 0; m < 2; m++) {
    int d = wish[m] - speedNow[m];
    if (d == 0) continue;
    bool slowing = speedNow[m] != 0 && (d > 0) != (speedNow[m] > 0);   // towards zero
    int step = slowing ? RAMP_DOWN : RAMP_UP;
    int next = speedNow[m] + constrain(d, -step, step);
    if ((speedNow[m] > 0 && next < 0) || (speedNow[m] < 0 && next > 0)) next = 0;
    speedNow[m] = next;
    motor(m, next);
  }
}

// ---- the battery

void updateBattery() {
  unsigned long now = millis();
  if (body == DESK || now - batteryMs < BATTERY_EVERY_MS) return;
  batteryMs = now;
  long mv = analogRead(PIN_BATTERY) * 5000L / 1023 * 147 / 47;
  if (batteryMv == 0) batteryMv = mv;
  else batteryMv += (mv - batteryMv) / 8;            // a motor that starts pulls it down for a moment
  if (batteryMv > BATTERY_LOW_MV || batteryMv < 5000) return;   // below 5 V: nothing is connected to A2
  if (batterySaid && now - batterySaidMs < 60000UL) return;
  batterySaid = true;
  batterySaidMs = now;
  Serial.print(batteryMv <= BATTERY_EMPTY_MV ? F("BATTERY EMPTY ") : F("BATTERY LOW "));
  Serial.println(batteryMv);
}

// Driving commands. False if cmd is not one of them.
bool handleDrive(const char* cmd) {
  const char* p;
  int v[2];

  if (strncmp(cmd, "DRIVE ", 6) == 0) {
    p = cmd + 6;
    if (body == DESK) {
      Serial.println(F("ERR no motors here (BODY DESK)"));
    } else if (!nextInt(p, v[0]) || !nextInt(p, v[1]) || !atEnd(p)) {
      Serial.println(F("ERR DRIVE needs 2 numbers, -255 to 255"));
    } else {
      lastDriveMs = millis();
      for (uint8_t m = 0; m < 2; m++) wish[m] = constrain(v[m], -255, 255);
      if (wish[0] + wish[1] < 0) {                   // backwards is slow
        for (uint8_t m = 0; m < 2; m++) wish[m] = constrain(wish[m], -BACK_MOST, BACK_MOST);
      }
    }
  } else if (strcmp(cmd, "STOP") == 0) {
    if (body != DESK) {
      wish[0] = wish[1] = 0;
      halt();
    }
    Serial.println(F("OK STOP"));
  } else if (strcmp(cmd, "DSTATUS") == 0) {
    Serial.print(F("DSTATUS "));
    Serial.print(bodyName());
    for (uint8_t m = 0; m < 2; m++) { Serial.print(' '); Serial.print(speedNow[m]); }
    for (uint8_t e = 0; e < 2; e++) { Serial.print(' '); Serial.print(eyeMm[e]); }
    Serial.print(' ');
    Serial.print(batteryMv);
    Serial.print(' ');
    Serial.println(whyName(why));
  } else if (strcmp(cmd, "FLOOR") == 0) {
    int mm = eyeOk[S_FLOOR] ? eyeMm[S_FLOOR] : -1;
    if (mm < 10 || mm > 400 || speedNow[0] != 0 || speedNow[1] != 0) {
      Serial.println(F("ERR he has to stand on the floor with a working floor sensor"));
    } else {
      floorMm = mm;
      saveDrive();
      Serial.print(F("OK FLOOR "));
      Serial.println(mm);
    }
  } else if (strncmp(cmd, "WALL ", 5) == 0 || strncmp(cmd, "CAP ", 4) == 0) {
    bool wall = cmd[0] == 'W';
    p = cmd + (wall ? 5 : 4);
    if (!nextInt(p, v[0]) || !atEnd(p) || (wall ? v[0] < 100 || v[0] > 1000 : v[0] < 60 || v[0] > 255)) {
      Serial.println(wall ? F("ERR WALL needs 100 to 1000 mm") : F("ERR CAP needs 60 to 255"));
    } else {
      if (wall) wallMm = v[0]; else cap = v[0];
      saveDrive();
      Serial.print(wall ? F("OK WALL ") : F("OK CAP "));
      Serial.println(v[0]);
    }
  } else if (strcmp(cmd, "SAFE") == 0) {
    Serial.print(F("SAFE "));
    Serial.print(cap);
    Serial.print(' ');
    Serial.print(wallMm);
    Serial.print(' ');
    Serial.println(floorMm);
  } else if (strncmp(cmd, "BODY", 4) == 0 && (cmd[4] == ' ' || cmd[4] == '\0')) {
    const char* what = cmd + 4;
    while (*what == ' ') what++;
    if (*what) {
      int8_t next = strcmp_P(what, PSTR("DESK")) == 0 ? DESK : strcmp_P(what, PSTR("ROBOT")) == 0 ? ROBOT
                  : strcmp_P(what, PSTR("BENCH")) == 0 ? BENCH : -1;
      if (next < 0) {
        Serial.println(F("ERR BODY is DESK, ROBOT or BENCH"));
        return true;
      }
      if (next != body) {
        if (body != DESK) halt();
        body = next;
        useBody();
        if (next != BENCH) saveDrive();
      }
      Serial.print(F("OK "));
    }
    Serial.print(F("BODY "));
    Serial.println(bodyName());
  } else {
    return false;
  }
  return true;
}

// ---------------------------------------------------------------- commands

// The arm on the desk stand and its knob. They are gone when the motor shield is there.
bool isDeskCommand(const char* cmd) {
  return (strncmp(cmd, "ARM", 3) == 0 && (cmd[3] == ' ' || cmd[3] == '\0')) || strcmp(cmd, "UP") == 0
      || strcmp(cmd, "DOWN") == 0 || strcmp(cmd, "CENTER") == 0 || strcmp(cmd, "KNOB") == 0
      || strcmp(cmd, "CAL") == 0;
}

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
  } else if (body != DESK && isDeskCommand(cmd)) {
    Serial.println(F("ERR no desk arm here, use ARML and ARMR (BODY ROBOT)"));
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
  } else if (!handleDrive(cmd) && !handleHead(cmd)) {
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
  if (body != DESK) return;   // A0 measures a motor now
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
  if (body != DESK) return;   // D9 is a brake now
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
  wdt_disable();
  Serial.begin(115200);
  loadDrive();
  loadLimits();

  // Start where the knob is, so the arm does not jump on power-up.
  int start = body == DESK ? map(readKnobDegrees(), 0, 180, ARM_MIN, ARM_MAX) : ARM_DOWN;
  angle = start;
  target = start;
  lastKnobTarget = start;
  arm.write(angle);  // set the position before the first pulse goes out
  useBody();         // the desk arm gets its pin, or the motors theirs, standing still

  // Head: limits from the EEPROM, servo driver on I2C. The head stays asleep
  // (no signal) until the first head command.
  for (uint8_t i = 0; i < SERVOS; i++) hPos[i] = limits[i].rest * 10;
  headAsleep();
  Wire.begin();
#if defined(WIRE_HAS_TIMEOUT)
  Wire.setWireTimeout(3000, true);  // a loose wire must not hang the sketch
#endif
  pcaFound = pcaBegin();
  if (body != DESK) {
    startEye(S_WALL);
    startEye(S_FLOOR);
  }

  Serial.print(F("READY MAROBO-UNO "));
  Serial.println(VERSION);
  wdt_enable(WDTO_1S);  // if the sketch ever hangs, the Uno restarts, and the motors stand still
}

void loop() {
  wdt_reset();
  readSerial();
  updateKnob();
  updateServo();
  updateHead();
  updateEyes();
  updateDrive();
  updateBattery();
}
