import { h, icon } from "./dom.js"
import { colorField, field, selectField, textField } from "./form.js"

// The keypad dialog: which board it is, where it is, its colors, and how it is wired. Empty wiring fields keep the
// board's default.
export function keypadFields(item, page, names) {
  const number = (key, label, help, fallback) => textField(item, key, label, `${help} Empty: ${fallback}.`,
    { type: "number", placeholder: fallback })
  const wiring = h("div.stack")
  const drawWiring = () => {
    const board = page.boards.find((known) => known.value === item.board)
    wiring.replaceChildren(
      pinMap(item, board, page.last_pin),
      h("div.fields", {},
        number("led_pin", "LED GPIO", "The data pin of the LEDs.", board.led_pin),
        number("leds_per_button", "LEDs per button", "From 1 to 16.", board.leds_per_button)))
  }
  drawWiring()
  return [
    h("div.fields", {},
      textField(item, "name", "Name", null, { maxlength: 40 }),
      selectField(item, "board", "Board", null, page.boards, () => {
        item.button_pins = item.led_pin = item.leds_per_button = ""  // the other board's wiring does not fit
        drawWiring()
      }),
      h("div.field--wide", {}, textField(item, "serial", "Serial port",
        "A /dev/serial/by-id path stays the same when other devices are plugged in.",
        { placeholder: "/dev/serial/by-id/usb-…" }, names.serial)),
      colorField(item, "color_all", "Color", "For every button without its own."),
      colorField(item, "color_busy", "Pressed color", "Shown briefly after a press."),
      number("brightness", "Brightness", "From 0 to 255.", page.mcu_defaults.brightness),
      number("long_press_ms", "Long press after", "In milliseconds.", page.mcu_defaults.long_press_ms)),
    h("h3", {}, "Wiring"),
    h("p.field__help", {}, "Set by the board; only change it for your own wiring. Needs firmware 0.1.0 or newer."),
    wiring,
  ]
}

// Which GPIO each button is on, in the order of the button numbers.
function pinMap(item, board, lastPin) {
  const defaults = board.button_pins
  const pins = (item.button_pins || defaults).split(",").map((pin) => pin.trim())
  const numbers = Array.from({ length: lastPin + 1 }, (_, pin) => String(pin))
  const list = h("div.pins")
  const store = () => {
    const text = pins.join(", ")
    item.button_pins = text === defaults ? "" : text
  }
  const draw = () => {
    list.replaceChildren(...pins.map((pin, index) => {
      const select = h("select.input", { "aria-label": `GPIO of button ${index}`, onchange: () => {
        pins[index] = select.value
        store()
      } }, numbers.map((option) => h("option", { value: option, selected: option === pin }, option)))
      return h("label.pin", {}, h("span.pin__button", {}, String(index)), select)
    }))
    remove.disabled = pins.length < 2
    add.disabled = pins.length >= lastPin
  }
  const change = (edit) => () => {
    edit()
    store()
    draw()
  }
  const add = h("button.button.button--text", { type: "button", onclick: change(() => {
    pins.push(numbers.find((pin) => !pins.includes(pin) && pin !== (item.led_pin || board.led_pin)) || "0")
  }) }, icon("plus"), "Add button")
  const remove = h("button.button.button--text", { type: "button", onclick: change(() => pins.pop()) }, icon("trash"), "Remove last")
  const reset = h("button.button.button--text", { type: "button", onclick: change(() => {
    pins.splice(0, pins.length, ...defaults.split(", "))
  }) }, "Reset")
  draw()
  const control = h("div.stack.input-group", { role: "group" }, list, h("div.row", {}, add, remove, reset))
  return field("button_pins", "Button GPIOs", "The small number is the button, the list its GPIO.", control)
}
