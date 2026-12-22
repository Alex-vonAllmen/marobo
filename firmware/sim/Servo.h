#include "Arduino.h"
struct Servo {
  void attach(int) { sim::armAttached = true; }
  void detach() { sim::armAttached = false; }
  bool attached() { return sim::armAttached; }
  void write(int degrees) { sim::armDegrees = degrees; }
};
