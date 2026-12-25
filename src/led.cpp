//
// Created by tludwig on 12/12/25.
//

#include "led.h"

#include <Adafruit_NeoPixel.h>
#include <memory>

// Created at runtime, because its pin and length come from the config.
static std::unique_ptr<Adafruit_NeoPixel> strip;
static uint8_t ledsPerButton = 1;
static uint8_t brightness = 0;

// WS2812 LEDs shine too green and blue: the usual correction for them (255, 176, 240), with the brightness.
static uint32_t corrected(uint32_t color) {
  const auto scale = [](uint32_t value, uint32_t correction) -> uint8_t {
    return (uint8_t)((value & 0xFF) * correction * brightness / (255UL * 255UL));
  };
  return Adafruit_NeoPixel::Color(scale(color >> 16, 255), scale(color >> 8, 176), scale(color, 240));
}

void Led::init(const HotkeyConfig& config)
{
  if (strip) {
    setAllLed(0);
    delay(2);  // let the last LEDs get their data before the pin is released
    strip.reset();
  }
  ledsPerButton = config.ledsPerButton;
  brightness = config.brightness;
  strip.reset(new Adafruit_NeoPixel((uint16_t)config.buttonCount * ledsPerButton, config.ledPin, NEO_GRB + NEO_KHZ800));
  strip->begin();
}

void Led::setLed(uint8_t buttonIndex, uint32_t color)
{
  const uint16_t base = (uint16_t)buttonIndex * ledsPerButton;
  if (base >= strip->numPixels()) return;

  strip->fill(corrected(color), base, ledsPerButton);
  strip->show();
}

void Led::setAllLed(uint32_t color)
{
  strip->fill(corrected(color));
  strip->show();
}
