import { h } from "./dom.js"
import { colorField, field, openDialog, selectField, textField } from "./form.js"

const AXES = [{ value: "x", label: "X" }, { value: "y", label: "Y" }, { value: "z", label: "Z" }, { value: "all", label: "All" }]
const THRESHOLD_HELP = {
  output: "Active above this value, from 0 to 1. Empty: 0.5.",
  fan: "Active above this speed, from 0 to 1. Empty: 0.5.",
  heater: "Active above this heating power, from 0 to 1, not a temperature. Empty: 0.5.",
}

export const NEW_BUTTON = { name: "", mcu: "", button_id: "", led_state: "static", led_axis: "x", gcode: "", websocket_message: "",
  long_press_gcode: "", long_press_websocket_message: "" }

// What a press does: G-code, and rarely a Moonraker request. `prefix` is "long_press_" for a long one.
function actionFields(item, prefix, names) {
  const [gcodeKey, messageKey] = [`${prefix}gcode`, `${prefix}websocket_message`]
  const gcode = h("textarea.input.mono", { rows: 3, spellcheck: "false", placeholder: "G28",
    oninput: () => { item[gcodeKey] = gcode.value } }, item[gcodeKey])
  const macros = names.macros.length ? h("select.input", { "aria-label": "Add a macro", onchange: () => {
    gcode.value = item[gcodeKey] = [item[gcodeKey].trim(), macros.value].filter(Boolean).join("\n")
    macros.value = ""
  } }, h("option", { value: "" }, "Add a macro…"), names.macros.map((macro) => h("option", { value: macro }, macro))) : null
  const message = h("textarea.input.mono", { rows: 2, spellcheck: "false", placeholder: '{"method": "printer.emergency_stop"}',
    oninput: () => { item[messageKey] = message.value } }, item[messageKey])
  return h("div.stack", {},
    field(gcodeKey, "G-code", "One command per line.", h("div.stack", {}, gcode, macros), gcode),
    h("details.fold", { open: Boolean(item[messageKey]) }, h("summary", {}, "Moonraker request"),
      field(messageKey, "Request", "JSON with a method and maybe params. Sent before the G-code.", message)))
}

// Adds or changes a button: what it does, and what its LED shows.
export function buttonDialog({ button, page, names, save, remove }) {
  const item = { ...NEW_BUTTON, ...button }
  const base = () => page.mcus.find((mcu) => mcu.name === item.mcu) || {}

  const led = h("div.fields")
  const renderLed = () => {
    const mcu = base()
    const fields = page.led_states.find((state) => state.value === item.led_state)?.fields || []
    const controls = {
      led_color: () => colorField(item, "led_color", "Color", "Empty: the keypad's color.", mcu.color_all),
      led_axis: () => selectField(item, "led_axis", "Axis", null, AXES),
      led_output: () => textField(item, "led_output", "Output pin", "Its name in Klipper, without output_pin.", {}, names.led_output),
      led_fan: () => textField(item, "led_fan", "Fan", "Its name in Klipper, without fan_generic.", {}, names.led_fan),
      led_heater: () => textField(item, "led_heater", "Heater", "Like extruder or heater_generic chamber.", {}, names.led_heater),
      led_threshold: () => textField(item, "led_threshold", "Threshold", THRESHOLD_HELP[item.led_state],
        { inputmode: "decimal", placeholder: "0.5" }),
      led_active_color: () => colorField(item, "led_active_color", "Active color", "Empty: the keypad's color.", mcu.color_all),
      led_inactive_color: () => colorField(item, "led_inactive_color", "Inactive color", "Empty: the keypad's color.", mcu.color_all),
    }
    led.replaceChildren(
      selectField(item, "led_state", "Shows", null, page.led_states, renderLed),
      ...fields.map((key) => controls[key]()),
      colorField(item, "led_busy_color", "Pressed color", "Shown briefly after a press. Empty: the keypad's.", mcu.color_busy))
  }
  renderLed()

  openDialog({
    title: button.name ? `Button ${button.name}` : "New button",
    body: [
      h("div.fields", {},
        textField(item, "name", "Name", null, { maxlength: 40, placeholder: "home_all" }),
        selectField(item, "mcu", "Keypad", null, page.mcus.map((mcu) => ({ value: mcu.name, label: mcu.name })), renderLed),
        textField(item, "button_id", "Number", "The first button is 0.", { type: "number", min: 0, max: 255 })),
      h("h3", {}, "Action"),
      actionFields(item, "", names),
      h("details.fold", { open: Boolean(item.long_press_gcode || item.long_press_websocket_message) },
        h("summary", {}, "Long press"),
        h("p.field__help", {}, "Runs while the button is still held. The action above then waits until the button is released. ",
          "Needs firmware 0.1.0 or newer on the keypad."),
        actionFields(item, "long_press_", names)),
      h("h3", {}, "LED"),
      led,
    ],
    save: () => save(item),
    remove,
  })
}
