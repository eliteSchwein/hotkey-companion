#include <Arduino.h>
#include <cstring>
#include <strings.h>

#include "bootloader.h"
#include "config.h"
#include "led.h"
#include "usbserial.h"

// The companion reads the version from this line, and scripts/build-firmware.sh from the built file.
#ifndef FIRMWARE_VERSION
  #error "Define FIRMWARE_VERSION in platformio.ini, e.g. -DFIRMWARE_VERSION=0.1.0"
#endif
#define STR_HELPER(x) #x
#define STR(x) STR_HELPER(x)
static const char BANNER[] = "Hotkey Companion Firmware V" STR(FIRMWARE_VERSION);

static constexpr uint32_t DEBOUNCE_MS = 20;
static constexpr uint32_t YELLOW = 0xFFFF00;

struct Button {
  bool pressed;
  bool lastRaw;
  bool longSent;
  uint32_t lastChange;
  uint32_t pressedAt;
};

extern UsbSerial usbSerial;
static Bootloader bootloader;
static HotkeyConfig config = HotkeyConfig::defaults();
static Button buttons[HotkeyConfig::MAX_BUTTONS]{};

static void applyConfig()
{
  memset(buttons, 0, sizeof(buttons));
  Led::init(config);  // first: it lets go of the old LED pin, which may be a button now
  for (uint8_t i = 0; i < config.buttonCount; i++) pinMode(config.pins[i], INPUT_PULLUP);
}

static bool parseKeyVal(const char* tok, const char* key, const char** valOut) {
  size_t klen = strlen(key);
  if (strncasecmp(tok, key, klen) != 0) return false;
  if (tok[klen] != '=') return false;
  *valOut = tok + klen + 1;
  return true;
}

static bool parseU8Dec(const char* s, uint8_t* out) {
  if (!s || !*s) return false;
  char* end = nullptr;
  long v = strtol(s, &end, 10);
  if (!end || *end != '\0') return false;
  if (v < 0 || v > 255) return false;
  *out = (uint8_t)v;
  return true;
}

static bool parseColor24(const char* s, uint32_t* out) {
  if (!s || !*s) return false;
  if (s[0] == '0' && (s[1] == 'x' || s[1] == 'X')) s += 2;

  char* end = nullptr;
  unsigned long v = strtoul(s, &end, 16);
  if (!end || *end != '\0') return false;
  *out = (uint32_t)v & 0x00FFFFFFu;
  return true;
}


enum class CmdResult : uint8_t { Unknown, Ok, Err };

// SET_CONFIG [PINS=2,3,4] [LED_PIN=29] [LEDS_PER_BUTTON=2] [BRIGHTNESS=64] [LONG_PRESS_MS=600]
// What is left out goes back to its default. Nothing changes when a part is wrong.
static CmdResult setConfig()
{
  HotkeyConfig next = HotkeyConfig::defaults();
  for (char* tok = strtok(nullptr, " \t"); tok; tok = strtok(nullptr, " \t")) {
    if (!next.set(tok)) return CmdResult::Err;
  }
  if (!next.valid()) return CmdResult::Err;
  if (next == config) return CmdResult::Ok;

  for (uint8_t i = 0; i < config.buttonCount; i++) pinMode(config.pins[i], INPUT);
  config = next;
  applyConfig();
  Led::setAllLed(0);
  return CmdResult::Ok;
}

static CmdResult handleCommand(char *line)
{
  char *cmd = strtok(line, " \t");
  if (!cmd) return CmdResult::Err;

  if (strcasecmp(cmd, "BOOT_BOOTLOADER") == 0) {
    if (strtok(nullptr, " \t") != nullptr) return CmdResult::Err;
    UsbSerial::println("Rebooting to bootloader...");
    delay(50);
    bootloader.loadBootloader();
    return CmdResult::Ok; // (won't return on RP2040, but fine)
  }

  if (strcasecmp(cmd, "VERSION") == 0) {
    if (strtok(nullptr, " \t") != nullptr) return CmdResult::Err;
    UsbSerial::println(BANNER);
    return CmdResult::Ok;
  }

  if (strcasecmp(cmd, "CONFIG") == 0) {
    if (strtok(nullptr, " \t") != nullptr) return CmdResult::Err;
    config.print();
    return CmdResult::Ok;
  }

  if (strcasecmp(cmd, "SET_CONFIG") == 0) return setConfig();

  if (strcasecmp(cmd, "SET_SINGLE") == 0) {
    const char* bVal = nullptr;
    const char* cVal = nullptr;

    for (char* tok = strtok(nullptr, " \t"); tok; tok = strtok(nullptr, " \t")) {
      const char* v = nullptr;
      if (parseKeyVal(tok, "B", &v)) { bVal = v; continue; }
      if (parseKeyVal(tok, "C", &v)) { cVal = v; continue; }
      return CmdResult::Err; // unknown token
    }

    uint8_t id;
    uint32_t color;
    if (!bVal || !cVal) return CmdResult::Err;
    if (!parseU8Dec(bVal, &id)) return CmdResult::Err;
    if (!parseColor24(cVal, &color)) return CmdResult::Err;

    Led::setLed(id, color);      // button index -> lights LEDS_PER_BUTTON block
    return CmdResult::Ok;
  }

  // --- SET_ALL C=<hex> ---
  if (strcasecmp(cmd, "SET_ALL") == 0) {
    const char* cVal = nullptr;

    for (char* tok = strtok(nullptr, " \t"); tok; tok = strtok(nullptr, " \t")) {
      const char* v = nullptr;
      if (parseKeyVal(tok, "C", &v)) { cVal = v; continue; }
      return CmdResult::Err;
    }

    uint32_t color;
    if (!cVal) return CmdResult::Err;
    if (!parseColor24(cVal, &color)) return CmdResult::Err;

    Led::setAllLed(color);
    return CmdResult::Ok;
  }

  return CmdResult::Unknown;
}

static void onConnect()
{
  UsbSerial::println(BANNER);
  Led::setAllLed(0);
}

// "pressed N" at once, "long N" when it is still held after longPressMs, "released N" at the end.
static void checkButton(uint8_t index, uint32_t now)
{
  Button& button = buttons[index];
  const bool raw = digitalRead(config.pins[index]) == LOW;

  if (raw != button.lastRaw) {
    button.lastRaw = raw;
    button.lastChange = now;
  }

  if ((now - button.lastChange) >= DEBOUNCE_MS && raw != button.pressed) {
    button.pressed = raw;
    if (raw) {
      button.pressedAt = now;
      button.longSent = false;
    }
    UsbSerial::printf(raw ? "pressed %u\n" : "released %u\n", (unsigned)index);
  }

  if (button.pressed && !button.longSent && (now - button.pressedAt) >= config.longPressMs) {
    button.longSent = true;
    UsbSerial::printf("long %u\n", (unsigned)index);
  }
}

void setup() {
  bootloader.init();
  applyConfig();
  Led::setAllLed(YELLOW);

  usbSerial.onConnect(onConnect);
  usbSerial.begin();
}

void loop() {
  delay(10);
  bootloader.check();
  usbSerial.tick();

  char line[UsbSerial::LINE_BUF_SIZE];
  if (usbSerial.readLine(line, sizeof(line))) {
    CmdResult r = handleCommand(line);
    if (r == CmdResult::Ok) UsbSerial::println("OK");
    else if (r == CmdResult::Err) UsbSerial::println("ERR");
    else UsbSerial::println("UNKNOWN");
  }

  const uint32_t now = millis();
  for (uint8_t i = 0; i < config.buttonCount; i++) checkButton(i, now);
}
