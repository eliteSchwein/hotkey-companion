#pragma once
#include <Arduino.h>

// The keypad's wiring and behaviour. The build flags are only the defaults: the companion sends what
// hotkey-companion.cfg says with SET_CONFIG each time it connects, so one firmware fits every keypad.
struct HotkeyConfig {
  static constexpr uint8_t MAX_BUTTONS = 29;  // every RP2040 GPIO but the one for the LEDs

  uint8_t pins[MAX_BUTTONS];
  uint8_t buttonCount;
  uint8_t ledPin;
  uint8_t ledsPerButton;
  uint8_t brightness;
  uint16_t longPressMs;

  static HotkeyConfig defaults();

  // Reads one KEY=value of SET_CONFIG; false when the key or the value is not valid.
  bool set(const char* token);
  // False when two buttons, or a button and the LEDs, share a pin.
  bool valid() const;
  bool operator==(const HotkeyConfig& other) const;
  void print() const;
};
