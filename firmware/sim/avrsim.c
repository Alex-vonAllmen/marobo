// Runs the sketch as it is compiled for the real Uno, in the AVR simulator simavr.
//
// sim.cpp checks the sketch's logic on the laptop's own processor, where an int has
// 32 bits. On the Uno it has 16. This program runs the Uno's machine code itself,
// with a model of the PCA9685 on the I2C pins, a voltage on A0 for the knob and the
// EEPROM, and sends it commands over the simulated serial port. For driving it also has a
// model of the TCA9548A multiplexer and of two VL53L0X, just good enough that Pololu's
// library starts them and reads distances, and it looks at the pins of the motor shield.
//
// Linux:  sudo apt install simavr libsimavr-dev libelf-dev
//         arduino-cli lib install VL53L0X
//         arduino-cli compile -b arduino:avr:uno firmware/marobo-uno --output-dir /tmp/uno
//         gcc -O1 firmware/sim/avrsim.c -o /tmp/avrsim -lsimavr -lelf -lm
//         /tmp/avrsim /tmp/uno/marobo-uno.ino.elf
// It prints "46 checks on the AVR binary, 0 failed", or the lines that failed.
// Not used on the robot. MIT licence, written from scratch for this project.
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <simavr/sim_avr.h>
#include <simavr/sim_elf.h>
#include <simavr/avr_uart.h>
#include <simavr/avr_twi.h>
#include <simavr/avr_adc.h>
#include <simavr/avr_eeprom.h>

static avr_t *avr;
static char out[8192]; static int outn = 0;
static avr_irq_t *uart_in, *twi_irqs;
static int pca_sel = 0, pca_reg = -1, pca_bytes = 0, pca_present = 1;
static unsigned char regs[256]; static int prescale = -1; static long pulses = 0;

static void uart_out(struct avr_irq_t *irq, uint32_t v, void *p) { if (outn < 8190) out[outn++] = v; out[outn] = 0; }

// Multiplexer and distance sensors
static int mux_present = 0, mux_channel = -1, tof_mm[2] = {8190, 60}, tof_dead[2] = {0, 0}, dev = 0, dev_reg = -1, dev_bytes = 0;
static unsigned char tof_read(int reg) {
  int mm = tof_mm[mux_channel];
  switch (reg) {
    case 0xC0: return 0xEE;                      // who it is
    case 0x83: return 0x01;                      // "done", for the loop that waits for the SPAD data
    case 0x13: return tof_dead[mux_channel] ? 0 : 0x07;    // a new distance is there
    case 0x1E: return mm >> 8;
    case 0x1F: return mm & 0xFF;
    case 0xF8: return 0x01;                      // oscillator, only its size matters
    default: return 0x00;
  }
}
static int answers(int a) {
  if (a == 0x40) return pca_present;
  if (a == 0x71) return mux_present;
  if (a == 0x29) return mux_present && mux_channel >= 0;
  return 0;
}
static void twi_hook(struct avr_irq_t *irq, uint32_t value, void *p) {
  avr_twi_msg_irq_t v; v.u.v = value;
  if (v.u.twi.msg & TWI_COND_STOP) { pca_sel = 0; dev = 0; }
  if (v.u.twi.msg & TWI_COND_START) {
    int a = v.u.twi.addr >> 1;
    pca_sel = 0; dev = 0;
    if (answers(a)) {
      if (a == 0x40) { pca_sel = v.u.twi.addr; pca_bytes = 0; }
      else { dev = a; dev_bytes = 0; }
      avr_raise_irq(twi_irqs + 1, avr_twi_irq_msg(TWI_COND_ACK, v.u.twi.addr, 1));
    }
  }
  if (dev && (v.u.twi.msg & TWI_COND_WRITE)) {
    avr_raise_irq(twi_irqs + 1, avr_twi_irq_msg(TWI_COND_ACK, v.u.twi.addr, 1));
    if (dev == 0x71) mux_channel = v.u.twi.data == 1 ? 0 : v.u.twi.data == 2 ? 1 : -1;
    else if (dev_bytes++ == 0) dev_reg = v.u.twi.data;
    else dev_reg++;
  }
  if (dev == 0x29 && (v.u.twi.msg & TWI_COND_READ))
    avr_raise_irq(twi_irqs + 1, avr_twi_irq_msg(TWI_COND_READ, v.u.twi.addr, tof_read(dev_reg++)));
  if (pca_sel && (v.u.twi.msg & TWI_COND_WRITE)) {
    avr_raise_irq(twi_irqs + 1, avr_twi_irq_msg(TWI_COND_ACK, pca_sel, 1));
    if (pca_bytes++ == 0) pca_reg = v.u.twi.data;
    else { regs[pca_reg & 0xFF] = v.u.twi.data; if (pca_reg == 0xFE) prescale = v.u.twi.data;
           if (pca_reg >= 0x06 && pca_reg < 0x46 && (pca_reg - 6) % 4 == 3) pulses++;
           if (pca_reg == 0xFD) for (int c = 0; c < 16; c++) { regs[8 + 4*c] = regs[0xFC]; regs[9 + 4*c] = regs[0xFD]; }
           pca_reg++; }
  }
}
static double deg(int ch) {   // -1: no signal
  int off = regs[8 + 4*ch] | (regs[9 + 4*ch] << 8);
  if (off & 0x1000) return -1;
  double us = off * (prescale + 1) / 25.0;
  return (us - 544) * 180.0 / 1856.0;
}
static void run_ms(double ms) {
  avr_cycle_count_t end = avr->cycle + (avr_cycle_count_t)(ms * 16000.0);
  while (avr->cycle < end) { int s = avr_run(avr); if (s == cpu_Done || s == cpu_Crashed) { printf("CPU stopped (%d)\n", s); exit(2); } }
}
static const char *say(const char *line, double ms) {
  outn = 0; out[0] = 0;
  for (const char *c = line; *c; c++) { avr_raise_irq(uart_in, *c); run_ms(1.0); }
  avr_raise_irq(uart_in, '\n');
  run_ms(ms);
  int j = 0;
  for (int i = 0; i < outn; i++) { if (out[i] == '\r') continue; out[j++] = out[i] == '\n' ? '|' : out[i]; }
  if (j && out[j-1] == '|') j--;
  out[j] = 0;
  return out;
}
static int fails = 0, checks = 0;
static void want(const char *line, const char *expect, double ms) {
  const char *got = say(line, ms); checks++;
  if (strcmp(got, expect)) { fails++; printf("FAIL %-28s want [%s]\n%34s got [%s]\n", line, expect, "", got); }
}
static void near(const char *what, double a, double b) { checks++; if (a < b - 0.7 || a > b + 0.7) { fails++; printf("FAIL %s: %.2f, want %.2f\n", what, a, b); } }
static void knob(int mv) { avr_raise_irq(avr_io_getirq(avr, AVR_IOCTL_ADC_GETIRQ, ADC_IRQ_ADC0), mv); }

static void adc(int pin, int mv) { avr_raise_irq(avr_io_getirq(avr, AVR_IOCTL_ADC_GETIRQ, ADC_IRQ_ADC0 + pin), mv); }
// The shield's pins. PWM D3 is OC2B and D11 is OC2A; without PWM the pin is low.
static int pwm(int m) { int on = avr->data[0xB0] & (m ? 0x80 : 0x20); return on ? avr->data[m ? 0xB3 : 0xB4] : 0; }
static int portb(int bit) { return (avr->data[0x25] >> bit) & 1; }
static int brakes(void) { return portb(1) && portb(0); }       // D9 and D8
static void check(int ok, const char *what) { checks++; if (!ok) { fails++; printf("FAIL %s (pwm %d %d, portb %02x)\n", what, pwm(0), pwm(1), avr->data[0x25]); } }
// DRIVE lines ten times a second. What the sketch said is in `out`, joined with |.
static char drove[2048];
static const char *drive(const char *line, int times) {
  drove[0] = 0;
  while (times--) { const char *o = say(line, 85); if (*o) { if (*drove) strcat(drove, "|"); strcat(drove, o); } }
  return drove;
}

static void boot(const char *elf, int keep_eeprom, unsigned char *ee) {
  elf_firmware_t f = {{0}};
  if (elf_read_firmware(elf, &f)) { fprintf(stderr, "cannot read %s\n", elf); exit(1); }
  avr = avr_make_mcu_by_name("atmega328p");
  avr_init(avr); avr->frequency = 16000000; avr->vcc = avr->avcc = avr->aref = 5000;
  avr_load_firmware(avr, &f);
  avr->frequency = 16000000;
  uint32_t fl = 0; avr_ioctl(avr, AVR_IOCTL_UART_GET_FLAGS('0'), &fl); fl &= ~AVR_UART_FLAG_STDIO; fl &= ~AVR_UART_FLAG_POLL_SLEEP; avr_ioctl(avr, AVR_IOCTL_UART_SET_FLAGS('0'), &fl);
  avr_irq_register_notify(avr_io_getirq(avr, AVR_IOCTL_UART_GETIRQ('0'), UART_IRQ_OUTPUT), uart_out, NULL);
  uart_in = avr_io_getirq(avr, AVR_IOCTL_UART_GETIRQ('0'), UART_IRQ_INPUT);
  static const char *names[2] = {"8>pca.in", "32<pca.out"};
  twi_irqs = avr_alloc_irq(&avr->irq_pool, 0, 2, names);
  avr_irq_register_notify(twi_irqs, twi_hook, NULL);
  avr_connect_irq(avr_io_getirq(avr, AVR_IOCTL_TWI_GETIRQ(0), TWI_IRQ_OUTPUT), twi_irqs);
  avr_connect_irq(twi_irqs + 1, avr_io_getirq(avr, AVR_IOCTL_TWI_GETIRQ(0), TWI_IRQ_INPUT));
  memset(regs, 0, sizeof regs); for (int c = 0; c < 16; c++) regs[9 + 4*c] = 0x10; prescale = -1;
  if (keep_eeprom) { avr_eeprom_desc_t d = {.ee = ee, .offset = 0, .size = 64}; avr_ioctl(avr, AVR_IOCTL_EEPROM_SET, &d); }
  knob(2500);
  outn = 0; out[0] = 0;
}
#include <simavr/avr_eeprom.h>
int main(int argc, char **argv) {
  unsigned char ee[64];
  boot(argv[1], 0, NULL);
  run_ms(300);
  checks++; if (strcmp(out, "READY MAROBO-UNO 0.3.0\r\n")) { fails++; printf("FAIL READY: [%s]\n", out); }
  want("PING", "PONG MAROBO-UNO 0.3.0", 30);
  want("UP", "OK ARM 115", 30);
  want("", "DONE 115", 400);
  want("HSTATUS", "HSTATUS PCA ASLEEP 90 90 90 90 90", 40);
  want("LIMITS", "LIMIT HEAD 70 90 110|LIMIT NECKT 70 90 110|LIMIT NECKB 70 90 110|LIMIT EYER 70 90 110|LIMIT EYEL 70 90 110|LIMIT ARML 70 90 110|LIMIT ARMR 70 90 110|OK LIMITS", 110);
  checks++; if (prescale != 121) { fails++; printf("FAIL prescale %d\n", prescale); }
  near("asleep ch0", deg(0), -1);
  want("WAKE", "OK POSE 90 90 90 90 90", 40);
  near("ch0 on", deg(0), 90); near("ch1 still off", deg(1), -1);
  want("", "DONE POSE", 1100);
  for (int c = 0; c < 5; c++) near("awake at 90", deg(c), 90);
  want("POSE 100 80 95 70 110 1000", "OK POSE 100 80 95 70 110", 40);
  run_ms(460); near("half way", deg(0), 95);
  want("", "DONE POSE", 600);
  near("pose head", deg(0), 100); near("pose neckt", deg(1), 80); near("pose eyer", deg(3), 70); near("pose eyel", deg(4), 110);
  want("POSE 0 0 0 180 180", "OK POSE 70 70 70 110 110", 40);
  want("", "DONE POSE", 800);
  want("LIMIT HEAD 10 90 170", "OK LIMIT HEAD 10 90 170", 60);
  want("LIMIT NECKB 0 -5 10", "ERR LIMIT wants lowest <= rest <= highest, all 0 to 180", 60);
  want("LOOK 170 100", "", 1500);
  near("look head", deg(0), 170); near("look neckt", deg(1), 100);
  want("RAW NECKB 150", "OK RAW NECKB 150", 40);
  want("", "DONE NECKB 150", 1500);
  near("raw", deg(2), 150);
  want("EYEL 75", "OK EYEL 75", 40);
  want("", "DONE EYEL 75", 500);
  long before = pulses; run_ms(500); checks++; if (pulses != before) { fails++; printf("FAIL idle I2C traffic\n"); }
  want("HSTATUS", "HSTATUS PCA AWAKE 170 100 150 110 75", 40);
  want("RELAX", "OK RELAX", 40);
  near("relaxed", deg(0), -1);
  want("NONSENSE", "ERR unknown command", 40);
  want("POSE 90 90 90 90 90 90 90 90 90 90 90 90 90 90 90 90 90 9", "ERR line too long", 40);
  // keep the EEPROM over a reset
  avr_eeprom_desc_t d = {.ee = ee, .offset = 0, .size = 64}; avr_ioctl(avr, AVR_IOCTL_EEPROM_GET, &d);
  boot(argv[1], 1, ee); run_ms(300);
  want("LIMITS", "LIMIT HEAD 10 90 170|LIMIT NECKT 70 90 110|LIMIT NECKB 70 90 110|LIMIT EYER 70 90 110|LIMIT EYEL 70 90 110|LIMIT ARML 70 90 110|LIMIT ARMR 70 90 110|OK LIMITS", 110);
  // no driver board
  pca_present = 0; boot(argv[1], 0, NULL); run_ms(300);
  want("HSTATUS", "HSTATUS NOPCA ASLEEP 90 90 90 90 90", 40);
  want("WAKE", "ERR no servo driver (PCA9685) found", 60);
  want("DOWN", "OK ARM 165", 30);
  // ---- driving, on a new Uno with the motor shield
  pca_present = 1; mux_present = 0; mux_channel = -1;
  boot(argv[1], 0, NULL); run_ms(300);
  want("DRIVE 100 100", "ERR no motors here (BODY DESK)", 30);
  want("BODY BENCH", "OK BODY BENCH", 30);
  adc(0, 300); adc(1, 300); adc(2, 0);
  check(brakes() && !pwm(0) && !pwm(1), "motors stand on the bench");
  check(!*drive("DRIVE 255 255", 15) && pwm(0) == 130 && pwm(1) == 130 && portb(4) && portb(5) && !portb(1), "full speed is the cap");
  check(!*drive("DRIVE -255 255", 20) && pwm(0) == 130 && !portb(4) && portb(5), "turn on the spot");
  want("", "STOPPED SILENT", 600);
  check(brakes() && !pwm(0) && !pwm(1), "silence stops the motors");
  adc(1, 3300);
  check(!strcmp(drive("DRIVE 200 200", 8), "CLEAR|STOPPED BLOCKED") && brakes(), "2 A for too long stops them");
  adc(1, 300); drive("DRIVE 0 0", 2);
  mux_present = 1;                                    // Pololu's library against the model
  want("BODY ROBOT", "OK BODY ROBOT", 60);
  run_ms(6000);
  want("DSTATUS", "DSTATUS ROBOT 0 0 8190 60 0 FREE", 40);
  want("FLOOR", "OK FLOOR 60", 80);
  check(!*drive("DRIVE 200 200", 10) && pwm(0) > 60, "drives with both sensors");
  tof_mm[0] = 250;
  check(!strcmp(drive("DRIVE 200 200", 3), "STOPPED WALL") && brakes() && !pwm(0), "a wall");
  check(!strcmp(drive("DRIVE -200 -200", 5), "CLEAR") && pwm(0) && !portb(4), "back from the wall");
  tof_mm[0] = 8190; tof_mm[1] = 8190;
  check(!strcmp(drive("DRIVE 200 200", 5), "STOPPED EDGE") && brakes(), "an edge");
  tof_mm[1] = 60; drive("DRIVE -50 -50", 2);
  drive("DRIVE 200 200", 6);
  tof_dead[1] = 1;
  check(!strcmp(drive("DRIVE 200 200", 6), "STOPPED SENSOR") && brakes(), "a dead sensor");
  tof_dead[1] = 0;
  adc(2, 3240);                                       // 10.13 V through the divider
  say("STOP", 9000); check(strstr(out, "BATTERY LOW 101") != NULL, "battery low"); if (!strstr(out, "BATTERY LOW 101")) printf("  said %s\n", out);
  want("ARML UP", "OK ARML 110", 40); want("", "DONE ARML 110", 700); near("left arm", deg(5), 110);
  avr_eeprom_desc_t d2 = {.ee = ee, .offset = 0, .size = 64}; avr_ioctl(avr, AVR_IOCTL_EEPROM_GET, &d2);
  boot(argv[1], 1, ee); run_ms(600);
  want("BODY", "BODY ROBOT", 40); want("SAFE", "SAFE 130 300 60", 40);
  check(brakes() && !pwm(0) && !pwm(1), "after a reset he stands");

  printf("%d checks on the AVR binary, %d failed\n", checks, fails);
  return fails != 0;
}
