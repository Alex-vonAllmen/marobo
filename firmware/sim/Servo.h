#include "Arduino.h"
struct Servo {
  void attach(int) {}
  void write(int degrees) { sim::armDegrees = degrees; }
};
