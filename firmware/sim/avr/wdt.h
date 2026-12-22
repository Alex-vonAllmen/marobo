// Stand-in for the watchdog: only remembers when it was fed.
#include "../Arduino.h"
#define WDTO_1S 6
inline void wdt_enable(int) { sim::dogMs = sim::nowMs; }
inline void wdt_disable() { sim::dogMs = -1; }
inline void wdt_reset() { if (sim::dogMs >= 0) sim::dogMs = sim::nowMs; }
