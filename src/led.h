//
// Created by tludwig on 12/12/25.
//

#pragma once
#include <Arduino.h>

#include "config.h"

class Led{
public:
  // Starts the LEDs, or starts them again on another pin or with another length.
  static void init(const HotkeyConfig& config);
  static void setLed(uint8_t buttonIndex, uint32_t color);
  static void setAllLed(uint32_t color);
};
