// A pretend Arduino Uno for the laptop: just enough of the Arduino functions
// to compile marobo-uno.ino with a normal C++ compiler and run it without a
// board. See README.md in this folder. Not used on the robot.
#pragma once
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <deque>
#include <string>

#define PROGMEM
#define F(text) (reinterpret_cast<const __FlashStringHelper*>(text))
#define pgm_read_ptr(address) (*(const void* const*)(address))
#define strlen_P strlen
#define strncmp_P strncmp
#define A0 14
#define WIRE_HAS_TIMEOUT 1
#define constrain(x, lo, hi) ((x) < (lo) ? (lo) : ((x) > (hi) ? (hi) : (x)))
#define max(a, b) ((a) > (b) ? (a) : (b))
#define min(a, b) ((a) < (b) ? (a) : (b))

class __FlashStringHelper;

// ---- the world outside the sketch, set by the test or the simulator
namespace sim {
extern unsigned long nowMs;          // what millis() returns
extern int knobRaw;                  // what analogRead(A0) returns, 0..1023
extern bool pcaConnected;            // is a servo driver on the I2C bus?
extern int pcaCounts[16];            // pulse per channel in driver counts, -1 = no signal
extern int pcaPrescale;
extern long pcaWrites;               // how many pulses were written
extern int armDegrees;               // last Servo.write on D9
extern uint8_t eeprom[1024];
extern std::deque<char> toSketch;    // bytes waiting in the serial port
extern std::string fromSketch;       // what the sketch printed
double pulseUs(int channel);         // pulse width of a channel in microseconds
}

inline unsigned long millis() { return sim::nowMs; }
inline void delay(unsigned long ms) { sim::nowMs += ms; }
inline int analogRead(int) { return sim::knobRaw; }
inline long map(long x, long inLo, long inHi, long outLo, long outHi) {
  return (x - inLo) * (outHi - outLo) / (inHi - inLo) + outLo;
}

struct SerialPort {
  void begin(long) {}
  int available() { return (int)sim::toSketch.size(); }
  int read() {
    if (sim::toSketch.empty()) return -1;
    char c = sim::toSketch.front();
    sim::toSketch.pop_front();
    return (unsigned char)c;
  }
  void print(const __FlashStringHelper* s) { sim::fromSketch += reinterpret_cast<const char*>(s); }
  void print(const char* s) { sim::fromSketch += s; }
  void print(char c) { sim::fromSketch += c; }
  void print(int v) { sim::fromSketch += std::to_string(v); }
  void print(unsigned int v) { sim::fromSketch += std::to_string(v); }
  void print(long v) { sim::fromSketch += std::to_string(v); }
  void print(unsigned char v) { sim::fromSketch += std::to_string((int)v); }
  template <typename T> void println(T v) { print(v); println(); }
  void println() { sim::fromSketch += "\r\n"; }
};
extern SerialPort Serial;

struct EEPROMClass {
  uint8_t read(int at) { return sim::eeprom[at]; }
  void update(int at, uint8_t v) { sim::eeprom[at] = v; }
};
extern EEPROMClass EEPROM;

// The I2C bus with one PCA9685 on it, as far as the sketch uses it.
struct TwoWire {
  uint8_t address = 0, buffer[40];
  int length = 0;
  void begin() {}
  void setWireTimeout(unsigned long, bool) {}
  void beginTransmission(uint8_t a) { address = a; length = 0; }
  void write(uint8_t b) { if (length < 40) buffer[length++] = b; }
  void write(const uint8_t* d, uint8_t n) { for (uint8_t i = 0; i < n; i++) write(d[i]); }
  uint8_t endTransmission();
};
extern TwoWire Wire;
