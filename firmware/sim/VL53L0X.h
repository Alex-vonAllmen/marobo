// Stand-in for Pololu's library: a distance sensor that measures what the test tells it.
#include "Arduino.h"
struct VL53L0X {
  enum { RESULT_INTERRUPT_STATUS = 0x13 };
  uint8_t last_status = 0;
  unsigned long lastMs = 0;
  int me = 0;
  sim::Eye* here() {
    if (!sim::muxConnected || sim::muxChannel < 0) return nullptr;
    sim::Eye* e = &sim::eye[sim::muxChannel];
    return e->connected ? e : nullptr;
  }
  void setTimeout(int) {}
  bool init() { last_status = here() ? 0 : 2; return here() != nullptr; }
  void setMeasurementTimingBudget(long) {}
  void startContinuous(int) { lastMs = sim::nowMs; }
  uint8_t readReg(uint8_t) {
    last_status = here() ? 0 : 2;
    return here() && !here()->silent && sim::nowMs - lastMs >= 40 ? 0x07 : 0;
  }
  int readRangeContinuousMillimeters() { lastMs = sim::nowMs; return here()->mm; }
  bool timeoutOccurred() { return false; }
};
