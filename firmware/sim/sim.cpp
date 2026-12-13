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

static void tests() {
  memset(sim::eeprom, 0xFF, sizeof sim::eeprom);   // a new Uno: EEPROM all FF

  // ---- mission 2 still works: arm and knob
  powerOn();
  expect(sim::fromSketch == "READY MAROBO-UNO 0.2.0\r\n", "READY after reset", sim::fromSketch);
  expectSaid("PING", "PONG MAROBO-UNO 0.2.0");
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
                       "LIMIT EYER 70 90 110 | LIMIT EYEL 70 90 110 | OK LIMITS", 60);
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
                       "LIMIT EYER 70 90 110 | LIMIT EYEL 70 90 110 | OK LIMITS", 60);
  expectSaid("HSTATUS", "HSTATUS PCA ASLEEP 90 90 130 90 90");
  // a move from asleep jumps there and says DONE after the settle time
  expectSaid("HEAD 40", "OK HEAD 40");
  expect(near(degreesOf(0), 40, 0.6) && sim::pcaCounts[1] == -1, "only that servo wakes");
  expect(say("", 400) == "DONE HEAD 40", "DONE after the jump");
  sim::eeprom[5] ^= 0x01;                              // one flipped bit: checksum fails, defaults again
  powerOn();
  expectSaid("LIMITS", "LIMIT HEAD 70 90 110 | LIMIT NECKT 70 90 110 | LIMIT NECKB 70 90 110 | "
                       "LIMIT EYER 70 90 110 | LIMIT EYEL 70 90 110 | OK LIMITS", 60);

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
