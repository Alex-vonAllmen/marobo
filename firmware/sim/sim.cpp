// The pretend Uno: runs marobo-uno.ino on the laptop.
//
//   ./marobo-uno-sim           talks like the Uno on its input and output, in real time.
//                              fake_uno.py puts it behind a serial port for the bridge.
//   ./marobo-uno-sim --test    runs the checks below on a clock that the test moves,
//                              so two seconds of servo movement take no time.
//
// MIT licence, written from scratch for this project.
#include <chrono>
#include <cmath>
#include <fcntl.h>
#include <unistd.h>

#include "Arduino.h"   // after the standard headers: it defines min and max the Arduino way

namespace sim {
unsigned long nowMs = 0;
int knobRaw = 512;
bool pcaConnected = true;
int pcaCounts[16];
int pcaPrescale = -1;
long pcaWrites = 0;
int armDegrees = -1;
bool armAttached = false;
int pinModes[20], pinLevels[20], pinPwm[20];
int currentRaw[2] = {0, 0};
bool shieldOn = false;
int batteryRaw = 0;
bool muxConnected = false;
int muxChannel = -1;
Eye eye[2] = {{true, false, 8190}, {true, false, 60}};
long dogMs = -1;
uint8_t eeprom[1024];
std::deque<char> toSketch;
std::string fromSketch;
double pulseUs(int channel) {
  if (pcaCounts[channel] < 0 || pcaPrescale < 0) return -1;
  return pcaCounts[channel] * (pcaPrescale + 1) / 25.0;   // counts * 4096 * (prescale + 1) / 25 MHz / 4096
}
}

SerialPort Serial;
EEPROMClass EEPROM;
TwoWire Wire;

uint8_t TwoWire::endTransmission() {
  if (address == 0x71 && sim::muxConnected) {
    if (length) sim::muxChannel = buffer[0] == 1 ? 0 : buffer[0] == 2 ? 1 : -1;
    return 0;
  }
  if (!sim::pcaConnected || address != 0x40) return 2;   // nobody answers
  if (length < 2) return 0;
  uint8_t reg = buffer[0];
  if (reg == 0xFE) sim::pcaPrescale = buffer[1];
  if (reg == 0xFA && length == 5) {
    for (int& c : sim::pcaCounts) c = (buffer[4] & 0x10) ? -1 : buffer[3] | (buffer[4] << 8);
  }
  if (reg >= 0x06 && reg < 0x06 + 64 && (reg - 0x06) % 4 == 0 && length == 5) {
    sim::pcaCounts[(reg - 0x06) / 4] = (buffer[4] & 0x10) ? -1 : buffer[3] | (buffer[4] << 8);
    sim::pcaWrites++;
  }
  return 0;
}

#include "../marobo-uno/marobo-uno.ino"

// ------------------------------------------------------------------ helpers

static void powerOn() {
  sim::fromSketch.clear();
  sim::toSketch.clear();
  for (int& c : sim::pcaCounts) c = -1;
  sim::pcaPrescale = -1;
  // a real Uno starts with these zeroed; the simulator has to do it by hand
  mode = MODE_KNOB; lineLen = 0; lineOverflow = false; announceDone = false;
  takeoverPending = false; lastKnobMs = lastStepMs = lastHeadMs = 0; pcaFound = false;
  body = DESK; why = FREE; cap = CAP_DEFAULT; wallMm = WALL_DEFAULT; floorMm = 0;
  for (int m = 0; m < 2; m++) { wish[m] = speedNow[m] = 0; overMs[m] = 0; eyeRuns[m] = eyeOk[m] = false; eyeMm[m] = -1; }
  lastTickMs = lastDriveMs = eyeTryMs = eyeAskMs = batteryMs = batterySaidMs = 0; batteryMv = 0; batterySaid = false;
  sim::armAttached = false; sim::muxChannel = -1;
  for (int i = 0; i < 20; i++) sim::pinModes[i] = INPUT, sim::pinLevels[i] = LOW, sim::pinPwm[i] = 0;
  setup();
}

static void run(unsigned long ms) {
  unsigned long end = sim::nowMs + ms;
  while (sim::nowMs < end) {
    loop();
    sim::nowMs++;
  }
}

// Sends one line, lets `ms` pass and returns what the sketch said, lines joined with " | ".
static std::string say(const char* text, unsigned long ms = 30) {
  sim::fromSketch.clear();
  for (const char* p = text; *p; p++) sim::toSketch.push_back(*p);
  sim::toSketch.push_back('\n');
  run(ms);
  std::string out;
  for (char c : sim::fromSketch) {
    if (c == '\r') continue;
    if (c == '\n') out += " | ";
    else out += c;
  }
  if (out.size() >= 3) out.resize(out.size() - 3);
  return out;
}

static int failures = 0, checks = 0;
static void expect(bool ok, const std::string& what, const std::string& got = "") {
  checks++;
  if (ok) return;
  failures++;
  printf("FAIL  %s%s%s\n", what.c_str(), got.empty() ? "" : "\n      got: ", got.c_str());
}
static void expectSaid(const char* text, const std::string& want, unsigned long ms = 30) {
  std::string got = say(text, ms);
  expect(got == want, std::string(text) + "  ->  " + want, got);
}
static double degreesOf(int channel) { return (sim::pulseUs(channel) - 544) * 180.0 / 1856.0; }
static bool near(double a, double b, double by) { return std::fabs(a - b) <= by; }

// -------------------------------------------------------------------- tests

// Repeats a DRIVE line ten times a second, as the Pi does. Returns what the sketch said.
static std::string drive(int left, int right, unsigned long ms) {
  std::string said;
  std::string cmd = "DRIVE " + std::to_string(left) + " " + std::to_string(right);
  for (unsigned long t = 0; t < ms; t += 100) {
    std::string one = say(cmd.c_str(), 100);
    if (!one.empty()) said += (said.empty() ? "" : " | ") + one;
  }
  return said;
}
static bool standing() { return sim::pinPwm[3] == 0 && sim::pinPwm[11] == 0 && sim::pinLevels[9] == HIGH && sim::pinLevels[8] == HIGH; }

static void drivingTests() {
  memset(sim::eeprom, 0xFF, sizeof sim::eeprom);
  sim::pcaConnected = true;
  sim::muxConnected = false;
  sim::shieldOn = false;
  sim::knobRaw = 512;
  sim::batteryRaw = 0;

  // ---- on the desk there are no motors, and nothing touches their pins
  powerOn();
  expectSaid("BODY", "BODY DESK");
  expectSaid("DRIVE 100 100", "ERR no motors here (BODY DESK)");
  expectSaid("STOP", "OK STOP");
  expect(sim::pinModes[3] == INPUT && sim::pinModes[12] == INPUT && sim::armAttached, "desk: shield pins untouched, arm on");
  expectSaid("ARML UP", "ERR the desk arm is ARM, UP and DOWN. For two arms: BODY ROBOT");
  expectSaid("BODY CAR", "ERR BODY is DESK, ROBOT or BENCH");

  // ---- bench: a track in the air, no sensors
  sim::shieldOn = true;
  expectSaid("BODY BENCH", "OK BODY BENCH");
  expect(!sim::armAttached && sim::pinModes[9] == OUTPUT && standing(), "bench: arm pin is a brake now, motors stand");
  expectSaid("UP", "ERR no desk arm here, use ARML and ARMR (BODY ROBOT)");
  expect(drive(255, 255, 200).empty(), "drives on the bench without sensors");
  int slow = sim::pinPwm[3];
  expect(slow > LEAST_PWM && slow < 90, "starts slowly", std::to_string(slow));
  drive(255, 255, 1500);
  expect(sim::pinPwm[3] == CAP_DEFAULT && sim::pinPwm[11] == CAP_DEFAULT && sim::pinLevels[12] == HIGH && sim::pinLevels[9] == LOW,
         "full wish is the cap, not more", std::to_string(sim::pinPwm[3]));
  expect(drive(-255, 255, 1500).empty() && sim::pinLevels[12] == LOW && sim::pinLevels[13] == HIGH, "turns on the spot");
  expectSaid("STOP", "OK STOP", 1);
  expect(standing(), "STOP stops at once, with the brakes on");

  // ---- the Pi goes silent
  drive(200, 200, 1000);
  expect(!standing(), "drives");
  expect(say("", 250).empty() && !standing(), "a short pause does not matter");
  expect(say("PING", 200) == "PONG MAROBO-UNO 0.3.0 | STOPPED SILENT", "other lines do not count as driving");
  expect(standing(), "stands when the Pi is silent");
  expect(drive(200, 200, 300) == "CLEAR", "drives again when the Pi is back");

  // ---- a blocked motor
  sim::currentRaw[1] = 700;
  expect(drive(200, 200, 200).empty(), "a moment of high current is normal");
  expect(drive(200, 200, 500) == "STOPPED BLOCKED" && standing(), "a blocked motor stops both");
  sim::currentRaw[1] = 100;
  expect(drive(200, 200, 500).empty() && standing(), "and stays off while she keeps pushing");
  expect(drive(0, 0, 100) == "CLEAR", "until she lets go");
  expect(drive(200, 200, 300).empty() && !standing(), "then he drives again");
  expectSaid("STOP", "OK STOP");

  // ---- bench is forgotten at the next start
  powerOn();
  expectSaid("BODY", "BODY DESK");

  // ---- robot: not one step forward without sensors and floor
  expectSaid("BODY ROBOT", "OK BODY ROBOT");
  expect(drive(200, 200, 300) == "STOPPED SENSOR" && standing(), "no sensors, no driving");
  expect(drive(-200, -200, 300) == "CLEAR" && !standing(), "backwards works without sensors");
  expect(drive(-255, -255, 1500).empty() && sim::pinPwm[3] < 90, "backwards is slow", std::to_string(sim::pinPwm[3]));
  expectSaid("FLOOR", "ERR he has to stand on the floor with a working floor sensor");
  expectSaid("STOP", "OK STOP");
  sim::muxConnected = true;
  sim::eye[0] = {true, false, 8190};
  sim::eye[1] = {true, false, 60};
  say("", 5000);                                      // found while he stands
  expectSaid("DSTATUS", "DSTATUS ROBOT 0 0 8190 60 0 FREE");
  expect(drive(200, 200, 300) == "STOPPED FLOOR" && standing(), "the floor was never measured");
  expectSaid("STOP", "OK STOP");
  expectSaid("FLOOR", "OK FLOOR 60");
  expectSaid("SAFE", "SAFE 130 300 60");
  expect(drive(200, 200, 1000) == "CLEAR" && !standing(), "now he drives");

  // ---- a wall
  sim::eye[0].mm = 310;
  expect(drive(200, 200, 300).empty() && !standing(), "310 mm is far enough");
  sim::eye[0].mm = 290;
  sim::fromSketch.clear();
  for (const char* c = "DRIVE 200 200\n"; *c; c++) sim::toSketch.push_back(*c);
  unsigned long t0 = sim::nowMs;
  while (!standing() && sim::nowMs - t0 < 500) run(1);
  expect(sim::nowMs - t0 <= 75, "a wall stops him within 75 ms", std::to_string(sim::nowMs - t0));
  expect(sim::fromSketch.find("STOPPED WALL") != std::string::npos, "and he says why", sim::fromSketch);
  expect(drive(200, 200, 500).empty() && standing(), "pushing on does not help, and he says it only once");
  sim::eye[0].mm = 330;
  expect(drive(200, 200, 300).empty() && standing(), "not free again at the same spot");
  expect(drive(-150, 150, 300) == "CLEAR" && !standing(), "turning away works");
  drive(0, 0, 500);
  sim::eye[0].mm = 200;
  expect(drive(100, 100, 200) == "STOPPED WALL", "wall again");
  expect(drive(-150, -150, 300) == "CLEAR" && !standing(), "backing away works");
  sim::eye[0].mm = 8190;
  drive(0, 0, 500);

  // ---- an edge
  drive(200, 200, 1000);
  sim::eye[1].mm = 95;
  expect(drive(200, 200, 300).empty(), "a carpet edge is not a step");
  sim::eye[1].mm = 260;
  expect(drive(200, 200, 300) == "STOPPED EDGE" && standing(), "an edge stops him");
  expect(drive(-200, 200, 300).empty() && standing(), "no turning at an edge: a track could go over it");
  expect(drive(-200, -200, 300) == "CLEAR" && !standing(), "only straight back");
  sim::eye[1].mm = 60;
  drive(0, 0, 500);
  sim::eye[1].mm = 8190;                              // so deep that nothing comes back
  expect(drive(200, 200, 300) == "STOPPED EDGE", "a deep edge as well");
  sim::eye[1].mm = 60;
  drive(-100, -100, 200);
  drive(0, 0, 500);

  // ---- still rolling when the wish has already changed
  drive(255, 255, 1500);
  sim::eye[0].mm = 150;
  expect(drive(0, 0, 100) == "STOPPED WALL" && standing(), "stops hard at a wall even while slowing down");
  sim::eye[0].mm = 8190;
  drive(-50, -50, 100);
  drive(0, 0, 300);

  // ---- a sensor that dies on the way
  drive(200, 200, 500);
  sim::eye[1].silent = true;
  std::string dead = drive(200, 200, 600);
  expect(dead == "STOPPED SENSOR" && standing(), "a silent sensor stops him", dead);
  expect(say("DSTATUS").find(" 8190 -1 ") != std::string::npos, "DSTATUS shows which one", say("DSTATUS"));
  sim::eye[1].silent = false;
  drive(0, 0, 100);
  say("", 5000);
  expect(drive(200, 200, 300) == "CLEAR", "it is found again while he stands");
  expectSaid("STOP", "OK STOP");
  sim::muxConnected = false;                          // the whole multiplexer comes off
  expect(drive(200, 200, 600) == "STOPPED SENSOR", "no multiplexer, no driving");
  expectSaid("STOP", "OK STOP");
  sim::muxConnected = true;

  // ---- settings survive a reset, limits of the head as well
  expectSaid("CAP 100", "OK CAP 100");
  expectSaid("CAP 300", "ERR CAP needs 60 to 255");
  expectSaid("WALL 450", "OK WALL 450");
  expectSaid("WALL 5", "ERR WALL needs 100 to 1000 mm");
  expectSaid("DRIVE 1", "ERR DRIVE needs 2 numbers, -255 to 255");
  powerOn();
  expect(standing() && !sim::armAttached, "after a reset the motors stand, and D9 stays a brake");
  expectSaid("SAFE", "SAFE 100 450 60");
  expectSaid("BODY", "BODY ROBOT");
  sim::knobRaw = 1000;
  expect(say("", 700).empty(), "there is no knob on the robot");

  // ---- two arms
  expectSaid("LIMIT ARML 20 30 150", "OK LIMIT ARML 20 30 150");
  expectSaid("LIMIT ARMR 40 160 170", "OK LIMIT ARMR 40 160 170");
  expectSaid("ARML UP", "OK ARML 150");
  expectSaid("ARMR UP", "OK ARMR 40");                // mirrored: up is the low end
  expect(say("", 500) == "DONE ARML 150 | DONE ARMR 40", "both arms up");
  expect(near(degreesOf(5), 150, 0.6) && near(degreesOf(6), 40, 0.6), "on channels 5 and 6");
  expectSaid("arml down", "OK ARML 30");
  expectSaid("POSE 90 90 90 90 90 100", "OK POSE 90 90 90 90 90");
  std::string both = say("", 1200);
  expect(both == "DONE ARML 30 | DONE POSE" || both == "DONE POSE | DONE ARML 30", "an arm and a face together", both);
  expectSaid("RELAX", "OK RELAX");
  expect(sim::pcaCounts[5] == -1 && sim::pcaCounts[6] == -1, "RELAX lets the arms go as well");

  // ---- limits that sketch 0.2.0 has stored
  memset(sim::eeprom, 0xFF, sizeof sim::eeprom);
  const uint8_t old[19] = {'M', 'H', 1, 40, 95, 140, 70, 90, 110, 60, 80, 100, 50, 90, 130, 55, 92, 131, 0};
  uint8_t sum = 0;
  for (int i = 0; i < 18; i++) { sim::eeprom[i] = old[i]; if (i > 2) sum += old[i]; }
  sim::eeprom[18] = ~sum;
  powerOn();
  expectSaid("LIMITS", "LIMIT HEAD 40 95 140 | LIMIT NECKT 70 90 110 | LIMIT NECKB 60 80 100 | LIMIT EYER 50 90 130 | "
                       "LIMIT EYEL 55 92 131 | LIMIT ARML 70 90 110 | LIMIT ARMR 70 90 110 | OK LIMITS", 60);
  expectSaid("LIMIT ARML 60 70 120", "OK LIMIT ARML 60 70 120");
  powerOn();
  expect(say("LIMITS", 60).find("LIMIT HEAD 40 95 140") == 0 && say("LIMITS", 60).find("LIMIT ARML 60 70 120") != std::string::npos,
         "old limits are kept when a new one is stored");

  // ---- the battery
  expectSaid("BODY ROBOT", "OK BODY ROBOT");
  sim::batteryRaw = 740;                              // 11.3 V
  expect(say("", 10000).find("BATTERY") == std::string::npos, "a good battery says nothing");
  sim::batteryRaw = 665;                              // 10.17 V
  std::string low = say("", 30000);
  expect(low.find("BATTERY LOW 10") != std::string::npos && low.find("BATTERY") == low.rfind("BATTERY"), "low is said once", low);
  sim::batteryRaw = 640;
  expect(say("", 60000).find("BATTERY EMPTY 9") != std::string::npos, "empty as well");
  sim::batteryRaw = 0;
  expect(sim::dogMs >= 0 && (long)sim::nowMs - sim::dogMs <= 1, "the watchdog is fed");
  sim::shieldOn = sim::muxConnected = false;
  sim::knobRaw = 512;
  memset(sim::eeprom, 0xFF, sizeof sim::eeprom);
  powerOn();
}

static void tests() {
  memset(sim::eeprom, 0xFF, sizeof sim::eeprom);   // a new Uno: EEPROM all FF

  // ---- mission 2 still works: arm and knob
  powerOn();
  expect(sim::fromSketch == "READY MAROBO-UNO 0.3.0\r\n", "READY after reset", sim::fromSketch);
  expectSaid("PING", "PONG MAROBO-UNO 0.3.0");
  expectSaid("up", "OK ARM 115");
  expect(say("", 400) == "DONE 115", "arm arrives at 115");
  expect(sim::armDegrees == 115, "arm servo at 115");
  expectSaid("ARM 300", "OK ARM 175");
  expectSaid("ARM x", "ERR ARM needs a number, e.g. ARM 90");
  expectSaid("NONSENSE", "ERR unknown command");
  std::string status = say("STATUS");
  expect(status.rfind("STATUS CMD 1", 0) == 0 && status.find(" 175 110 175") != std::string::npos,
         "STATUS on the way to 175", status);
  run(500);
  sim::knobRaw = 900;                              // she turns the knob and holds it
  expect(say("", 600) == "MODE KNOB", "knob takes over");

  // ---- head: asleep after reset, limits from an empty EEPROM
  expectSaid("HSTATUS", "HSTATUS PCA ASLEEP 90 90 90 90 90");
  expectSaid("LIMITS", "LIMIT HEAD 70 90 110 | LIMIT NECKT 70 90 110 | LIMIT NECKB 70 90 110 | "
                       "LIMIT EYER 70 90 110 | LIMIT EYEL 70 90 110 | LIMIT ARML 70 90 110 | LIMIT ARMR 70 90 110 | OK LIMITS", 60);
  expect(sim::pcaPrescale == 121, "driver set to 50 Hz");
  for (int c = 0; c < 5; c++) expect(sim::pcaCounts[c] == -1, "no signal while asleep");

  // ---- WAKE: one servo after the other, DONE at the end
  expectSaid("WAKE", "OK POSE 90 90 90 90 90");
  expect(sim::pcaCounts[0] > 0 && sim::pcaCounts[1] == -1, "first servo on, second still off");
  run(170);
  expect(sim::pcaCounts[1] > 0 && sim::pcaCounts[2] == -1, "second on 150 ms later");
  expect(say("", 900) == "DONE POSE", "DONE POSE after the last one settled");
  for (int c = 0; c < 5; c++) expect(near(degreesOf(c), 90, 0.6), "servo at 90 degrees");
  expect(near(sim::pulseUs(0), 1472, 5), "90 degrees is a 1.47 ms pulse", std::to_string(sim::pulseUs(0)));
  expectSaid("HSTATUS", "HSTATUS PCA AWAKE 90 90 90 90 90");

  // ---- POSE: clamped, smooth, all arrive together
  expectSaid("POSE 100 80 95 70 110 1000", "OK POSE 100 80 95 70 110");
  sim::fromSketch.clear();
  double last = degreesOf(0), fastest = 0, first = 0;
  for (int t = 30; t < 930; t += 100) {                 // 30 ms have passed already
    run(100);
    double now = degreesOf(0);
    expect(now >= last - 0.01, "head only moves towards the target");
    if (t == 30) first = (now - last) / 0.1;
    fastest = fmax(fastest, (now - last) / 0.1);
    last = now;
  }
  expect(sim::fromSketch.empty(), "no DONE before the time is up", sim::fromSketch);
  expect(first < 5 && fastest > 12 && fastest < 20, "eased: slow start, 1.5 times the average speed in the middle",
         std::to_string(first) + " " + std::to_string(fastest));
  expect(say("", 100) == "DONE POSE", "DONE POSE after 1000 ms");
  expect(near(degreesOf(0), 100, 0.6) && near(degreesOf(3), 70, 0.6) && near(degreesOf(4), 110, 0.6), "pose reached");
  expectSaid("POSE 0 0 0 180 180", "OK POSE 70 70 70 110 110");       // limits hold
  expect(say("", 700) == "DONE POSE", "clamped pose reached");
  expectSaid("POSE 90 90 90", "ERR POSE needs 5 numbers, and a time if you like");
  expectSaid("POSE 90 90 90 90 90 500 7", "ERR POSE needs 5 numbers, and a time if you like");
  // a far move in too short a time is slowed to 200 degrees a second
  expectSaid("LIMIT HEAD 10 90 170", "OK LIMIT HEAD 10 90 170");
  expectSaid("POSE 10 90 90 90 90 100", "OK POSE 10 90 90 90 90");
  expect(say("", 250).empty(), "not there after 280 ms");
  expect(say("", 100) == "DONE POSE", "60 degrees take 300 ms");

  // ---- one servo by name
  expectSaid("EYEL 100", "OK EYEL 100");
  expect(say("", 400) == "DONE EYEL 100", "DONE with the name");
  expectSaid("eyer 95", "OK EYER 95");
  expect(say("", 400) == "DONE EYER 95", "lower case works too");
  expectSaid("NECKT", "ERR needs a number, e.g. HEAD 90");
  expectSaid("HEADS 9", "ERR unknown command");

  // ---- LOOK: no replies, glides, respects limits
  expectSaid("LOOK 120 100", "", 20);
  run(20);
  double step1 = degreesOf(0);
  expect(step1 > 10 && step1 < 20, "LOOK starts moving at once, not in one jump", std::to_string(step1));
  run(1500);
  expect(near(degreesOf(0), 120, 0.6) && near(degreesOf(1), 100, 0.6), "LOOK target reached");
  expect(sim::fromSketch.empty(), "LOOK says nothing", sim::fromSketch);
  expectSaid("LOOK 200 200 200 200 200", "", 1500);
  expect(near(degreesOf(0), 170, 0.6) && near(degreesOf(1), 110, 0.6) && near(degreesOf(4), 110, 0.6), "LOOK clamped");
  expectSaid("LOOK 1", "ERR LOOK needs 2 or 5 numbers");
  long before = sim::pcaWrites;
  run(1000);
  expect(sim::pcaWrites == before, "no I2C traffic while nothing moves");

  // ---- RAW ignores the limits, slowly; LIMIT checks and survives a reset
  expectSaid("RAW NECKB 150", "OK RAW NECKB 150");
  expect(say("", 500).empty(), "RAW is slow: 60 degrees a second");
  expect(say("", 600) == "DONE NECKB 150", "RAW arrives");
  expect(near(degreesOf(2), 150, 0.6), "beyond the limit of 110");
  expectSaid("RAW NECKB 999", "OK RAW NECKB 180");
  run(600);
  expectSaid("RAW 2 90", "ERR RAW needs a name and a number, e.g. RAW HEAD 90");
  expectSaid("LIMIT NECKB 100 130 160", "OK LIMIT NECKB 100 130 160");
  expectSaid("LIMIT NECKB 100 90 160", "ERR LIMIT wants lowest <= rest <= highest, all 0 to 180");
  expectSaid("LIMIT NECKB 0 -5 10", "ERR LIMIT wants lowest <= rest <= highest, all 0 to 180");
  expectSaid("LIMIT NECKB 10 20 181", "ERR LIMIT wants lowest <= rest <= highest, all 0 to 180");
  expectSaid("LIMIT NECKB 10 20", "ERR LIMIT needs a name and 3 numbers, e.g. LIMIT HEAD 40 90 140");
  expectSaid("RELAX", "OK RELAX");
  for (int c = 0; c < 5; c++) expect(sim::pcaCounts[c] == -1, "no signal after RELAX");
  expectSaid("HSTATUS", "HSTATUS PCA ASLEEP 170 110 180 110 110");

  powerOn();                                           // reset: limits come back from the EEPROM
  expectSaid("LIMITS", "LIMIT HEAD 10 90 170 | LIMIT NECKT 70 90 110 | LIMIT NECKB 100 130 160 | "
                       "LIMIT EYER 70 90 110 | LIMIT EYEL 70 90 110 | LIMIT ARML 70 90 110 | LIMIT ARMR 70 90 110 | OK LIMITS", 60);
  expectSaid("HSTATUS", "HSTATUS PCA ASLEEP 90 90 130 90 90");
  // a move from asleep jumps there and says DONE after the settle time
  expectSaid("HEAD 40", "OK HEAD 40");
  expect(near(degreesOf(0), 40, 0.6) && sim::pcaCounts[1] == -1, "only that servo wakes");
  expect(say("", 400) == "DONE HEAD 40", "DONE after the jump");
  sim::eeprom[5] ^= 0x01;                              // one flipped bit: checksum fails, defaults again
  powerOn();
  expectSaid("LIMITS", "LIMIT HEAD 70 90 110 | LIMIT NECKT 70 90 110 | LIMIT NECKB 70 90 110 | "
                       "LIMIT EYER 70 90 110 | LIMIT EYEL 70 90 110 | LIMIT ARML 70 90 110 | LIMIT ARMR 70 90 110 | OK LIMITS", 60);

  // ---- no servo driver: the arm works as in mission 2, head commands say why not
  sim::pcaConnected = false;
  powerOn();
  expectSaid("HSTATUS", "HSTATUS NOPCA ASLEEP 90 90 90 90 90");
  expectSaid("WAKE", "ERR no servo driver (PCA9685) found");
  expectSaid("LOOK 90 90", "ERR no servo driver (PCA9685) found");
  expect(say("DOWN").rfind("OK ARM 165", 0) == 0, "the arm still works without the driver");
  sim::pcaConnected = true;                            // plugged in later, no reset needed
  expectSaid("WAKE", "OK POSE 90 90 90 90 90");
  expect(say("", 1200) == "DONE POSE", "found after plugging in");
  sim::pcaConnected = false;                           // pulled off while moving
  expectSaid("HEAD 100", "OK HEAD 100", 300);
  expectSaid("HEAD 95", "ERR no servo driver (PCA9685) found");

  drivingTests();

  // ---- a long line, and noise
  expectSaid("POSE 90 90 90 90 90 90 90 90 90 90 90 90 90 90 90 90 90", "ERR line too long");
}

// --------------------------------------------------------------------- main

int main(int argc, char** argv) {
  if (argc > 1 && std::string(argv[1]) == "--test") {
    tests();
    printf("%d checks, %d failed\n", checks, failures);
    return failures ? 1 : 0;
  }
  // Real time: stdin is the serial line to the sketch, stdout the line back.
  memset(sim::eeprom, 0xFF, sizeof sim::eeprom);
  for (int i = 1; i + 1 < argc; i += 2) {
    if (std::string(argv[i]) == "--knob") sim::knobRaw = atoi(argv[i + 1]);
    if (std::string(argv[i]) == "--driver") sim::pcaConnected = atoi(argv[i + 1]) != 0;
    if (std::string(argv[i]) == "--robot" && atoi(argv[i + 1])) {   // shield, sensors and a full battery
      sim::shieldOn = sim::muxConnected = true;
      sim::batteryRaw = 760;
      const uint8_t set[9] = {'M', 'D', ROBOT, CAP_DEFAULT, WALL_DEFAULT & 0xFF, WALL_DEFAULT >> 8, 60, 0, 0};
      uint8_t sum = 0;
      for (int k = 0; k < 8; k++) sim::eeprom[32 + k] = set[k], sum += set[k];
      sim::eeprom[40] = ~sum;
    }
    if (std::string(argv[i]) == "--wall") sim::eye[0].mm = atoi(argv[i + 1]);
  }
  fcntl(STDIN_FILENO, F_SETFL, fcntl(STDIN_FILENO, F_GETFL) | O_NONBLOCK);
  auto start = std::chrono::steady_clock::now();
  powerOn();
  for (;;) {
    char in[64];
    ssize_t n = read(STDIN_FILENO, in, sizeof in);
    if (n == 0) return 0;                              // the other side hung up
    for (ssize_t i = 0; i < n; i++) sim::toSketch.push_back(in[i]);
    sim::nowMs = std::chrono::duration_cast<std::chrono::milliseconds>(
        std::chrono::steady_clock::now() - start).count();
    loop();
    if (!sim::fromSketch.empty()) {
      if (write(STDOUT_FILENO, sim::fromSketch.data(), sim::fromSketch.size()) < 0) return 0;
      sim::fromSketch.clear();
    }
    usleep(1000);
  }
}
