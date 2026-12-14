// Runs the sketch as it is compiled for the real Uno, in the AVR simulator simavr.
//
// sim.cpp checks the sketch's logic on the laptop's own processor, where an int has
// 32 bits. On the Uno it has 16. This program runs the Uno's machine code itself,
// with a model of the PCA9685 on the I2C pins, a voltage on A0 for the knob and the
// EEPROM, and sends it commands over the simulated serial port.
//
// Linux:  sudo apt install simavr libsimavr-dev libelf-dev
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

static void twi_hook(struct avr_irq_t *irq, uint32_t value, void *p) {
  avr_twi_msg_irq_t v; v.u.v = value;
  if (v.u.twi.msg & TWI_COND_STOP) { pca_sel = 0; }
  if (v.u.twi.msg & TWI_COND_START) {
    pca_sel = 0;
    if (pca_present && (v.u.twi.addr >> 1) == 0x40) {
      pca_sel = v.u.twi.addr; pca_bytes = 0;
      avr_raise_irq(twi_irqs + 1, avr_twi_irq_msg(TWI_COND_ACK, pca_sel, 1));
    }
  }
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
  checks++; if (strcmp(out, "READY MAROBO-UNO 0.2.0\r\n")) { fails++; printf("FAIL READY: [%s]\n", out); }
  want("PING", "PONG MAROBO-UNO 0.2.0", 30);
  want("UP", "OK ARM 115", 30);
  want("", "DONE 115", 400);
  want("HSTATUS", "HSTATUS PCA ASLEEP 90 90 90 90 90", 40);
  want("LIMITS", "LIMIT HEAD 70 90 110|LIMIT NECKT 70 90 110|LIMIT NECKB 70 90 110|LIMIT EYER 70 90 110|LIMIT EYEL 70 90 110|OK LIMITS", 80);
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
  want("LIMITS", "LIMIT HEAD 10 90 170|LIMIT NECKT 70 90 110|LIMIT NECKB 70 90 110|LIMIT EYER 70 90 110|LIMIT EYEL 70 90 110|OK LIMITS", 80);
  // no driver board
  pca_present = 0; boot(argv[1], 0, NULL); run_ms(300);
  want("HSTATUS", "HSTATUS NOPCA ASLEEP 90 90 90 90 90", 40);
  want("WAKE", "ERR no servo driver (PCA9685) found", 60);
  want("DOWN", "OK ARM 165", 30);
  printf("%d checks on the AVR binary, %d failed\n", checks, fails);
  return fails != 0;
}
