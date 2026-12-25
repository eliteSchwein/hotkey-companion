#include "config.h"

#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <strings.h>

#include "usbserial.h"

#ifndef HOTKEY_BUTTON_PINS_MAP
  #error "Define HOTKEY_BUTTON_PINS_MAP in platformio.ini, e.g. -DHOTKEY_BUTTON_PINS_MAP=2,3,4,..."
#endif

#ifndef LED_PIN
  #define LED_PIN 29
#endif

#ifndef LEDS_PER_BUTTON
  #define LEDS_PER_BUTTON 2
#endif

#ifndef BRIGHTNESS
  #define BRIGHTNESS 64
#endif

#ifndef LONG_PRESS_MS
  #define LONG_PRESS_MS 600
#endif

static constexpr uint8_t DEFAULT_PINS[] = { HOTKEY_BUTTON_PINS_MAP };
static_assert(sizeof(DEFAULT_PINS) <= HotkeyConfig::MAX_BUTTONS, "Too many pins in HOTKEY_BUTTON_PINS_MAP");

// Reads a decimal number and moves `text` behind it.
static bool readNumber(const char*& text, long low, long high, long* out) {
  if (*text < '0' || *text > '9') return false;
  char* end = nullptr;
  const long value = strtol(text, &end, 10);
  if (value < low || value > high) return false;
  text = end;
  *out = value;
  return true;
}

static bool readOnly(const char* text, long low, long high, long* out) {
  return readNumber(text, low, high, out) && *text == '\0';
}

static const char* valueOf(const char* token, const char* key) {
  const size_t length = strlen(key);
  return strncasecmp(token, key, length) == 0 && token[length] == '=' ? token + length + 1 : nullptr;
}

HotkeyConfig HotkeyConfig::defaults() {
  HotkeyConfig config{};
  config.buttonCount = sizeof(DEFAULT_PINS);
  memcpy(config.pins, DEFAULT_PINS, sizeof(DEFAULT_PINS));
  config.ledPin = LED_PIN;
  config.ledsPerButton = LEDS_PER_BUTTON;
  config.brightness = BRIGHTNESS;
  config.longPressMs = LONG_PRESS_MS;
  return config;
}

bool HotkeyConfig::set(const char* token) {
  constexpr long lastPin = NUM_DIGITAL_PINS - 1;
  long number = 0;

  if (const char* value = valueOf(token, "PINS")) {
    buttonCount = 0;
    while (true) {
      if (buttonCount >= MAX_BUTTONS || !readNumber(value, 0, lastPin, &number)) return false;
      pins[buttonCount++] = (uint8_t)number;
      if (*value == '\0') return true;
      if (*value++ != ',') return false;
    }
  }
  if (const char* value = valueOf(token, "LED_PIN")) {
    if (!readOnly(value, 0, lastPin, &number)) return false;
    ledPin = (uint8_t)number;
    return true;
  }
  if (const char* value = valueOf(token, "LEDS_PER_BUTTON")) {
    if (!readOnly(value, 1, 16, &number)) return false;
    ledsPerButton = (uint8_t)number;
    return true;
  }
  if (const char* value = valueOf(token, "BRIGHTNESS")) {
    if (!readOnly(value, 0, 255, &number)) return false;
    brightness = (uint8_t)number;
    return true;
  }
  if (const char* value = valueOf(token, "LONG_PRESS_MS")) {
    if (!readOnly(value, 200, 10000, &number)) return false;
    longPressMs = (uint16_t)number;
    return true;
  }
  return false;
}

bool HotkeyConfig::valid() const {
  for (uint8_t i = 0; i < buttonCount; i++) {
    if (pins[i] == ledPin) return false;
    for (uint8_t j = 0; j < i; j++) {
      if (pins[i] == pins[j]) return false;
    }
  }
  return buttonCount > 0;
}

bool HotkeyConfig::operator==(const HotkeyConfig& other) const {
  return buttonCount == other.buttonCount && memcmp(pins, other.pins, buttonCount) == 0 &&
         ledPin == other.ledPin && ledsPerButton == other.ledsPerButton &&
         brightness == other.brightness && longPressMs == other.longPressMs;
}

void HotkeyConfig::print() const {
  char list[MAX_BUTTONS * 3 + 1] = "";
  size_t used = 0;
  for (uint8_t i = 0; i < buttonCount; i++) {
    used += snprintf(list + used, sizeof(list) - used, i ? ",%u" : "%u", (unsigned)pins[i]);
  }
  UsbSerial::println("=== CONFIG ===");
  UsbSerial::printf("PINS=%s\n", list);
  UsbSerial::printf("LED_PIN=%u\n", (unsigned)ledPin);
  UsbSerial::printf("LEDS_PER_BUTTON=%u\n", (unsigned)ledsPerButton);
  UsbSerial::printf("BRIGHTNESS=%u\n", (unsigned)brightness);
  UsbSerial::printf("LONG_PRESS_MS=%u\n", (unsigned)longPressMs);
}
