import { Controller } from "@hotwired/stimulus"
import { moonraker, printerNames } from "../lib/api.js"
import { NEW_BUTTON, buttonDialog } from "../lib/button_dialog.js"
import { h, icon } from "../lib/dom.js"
import { flashDialog } from "../lib/flash_dialog.js"
import { openDialog, showError, textField } from "../lib/form.js"
import { keypadFields } from "../lib/keypad_fields.js"

export default class extends Controller {
  static targets = ["cards", "problem", "file", "toast"]
  static values = { url: String, firmwareUrl: String }

  names = { led_output: [], led_fan: [], led_heater: [], macros: [], serial: [] }

  async connect() {
    printerNames().then((names) => { this.names = names })
    try {
      const page = await moonraker(this.urlValue)
      if (page.error) throw new Error(page.error)
      this.render(page)
      this.dispatch("loaded", { detail: { service: page.service } })
    } catch (error) {
      this.cardsTarget.replaceChildren()
      this.problemTarget.textContent = error.message
      this.problemTarget.hidden = false
    }
  }

  disconnect() {
    clearTimeout(this.toastTimer)
  }

  // Sends one change; null when it is saved, or {error, field}.
  async send(change, message) {
    try {
      const answer = await moonraker(this.urlValue, change)
      if (answer.error) return answer
      this.render(answer)
      this.dispatch("saved")
      this.showToast({ detail: { message: `${message} Restart to use it.`, tone: "ok" } })
      return null
    } catch (error) {
      return { error: error.message, field: "config" }
    }
  }

  render(page) {
    this.page = page
    this.fileTarget.textContent = `Saved in ${page.config_file}`
    this.cardsTarget.replaceChildren(
      ...page.mcus.map((mcu) => this.keypad(mcu)),
      h("section.card", {},
        this.head("plus", page.mcus.length ? "Another keypad" : "Add your keypad",
          "An RP2040 board, connected over USB. A new board needs the firmware first."),
        h("div.row", {},
          h("button.button.button--outlined", { type: "button", onclick: () => this.editKeypad() }, icon("plus"), "Add keypad"),
          h("button.button.button--text", { type: "button", onclick: () => this.flash() }, icon("chip"), "Flash a new board"))),
      this.moonrakerCard(page.moonraker))
  }

  head(symbol, title, text, action = null) {
    return h("header.card__head", {}, h("span.card__icon", {}, icon(symbol)),
      h("div.card__heading", {}, h("h2", {}, title), h("p.card__text", {}, text)), action)
  }

  // -- keypads and their buttons -------------------------------------------------------------------------

  keypad(mcu) {
    const buttons = this.page.buttons.filter((button) => button.mcu === mcu.name)
    const board = this.page.boards.find((known) => known.value === mcu.board)
    const pins = (mcu.button_pins || board.button_pins).split(",")
    const keys = Math.max(pins.length, ...buttons.map((button) => Number(button.button_id) + 1))
    const tile = (number) => {
      const here = buttons.filter((button) => Number(button.button_id) === number)
      return here.length ? here.map((button) => this.key(mcu, number, button)) : this.key(mcu, number)
    }
    // As the keys lie on the board, when that is known and the buttons are still its own.
    const rows = mcu.button_pins ? [] : board.layout
    const placed = rows.flat()
    const rest = Array.from({ length: keys }, (_, number) => number).filter((number) => !placed.includes(number))
    return h("section.card", {},
      this.head("button", mcu.name, mcu.serial, h("button.icon-button", { type: "button", title: "Keypad settings",
        "aria-label": `Settings of ${mcu.name}`, onclick: () => this.editKeypad(mcu) }, icon("edit"))),
      rows.map((row) => h("div.key-row", {}, row.map(tile))),
      rest.length ? h("div.keys", {}, rest.map(tile)) : null,
      this.firmwareLine(mcu))
  }

  // The keypad's firmware and, when the one that comes with the companion differs, the update.
  firmwareLine(mcu) {
    const { bundled, devices } = this.page.firmware
    const installed = devices[mcu.name]
    const current = installed && installed === bundled
    return h("div.row.firmware", {},
      h("span.card__text", {}, installed ? `Firmware ${installed}` : "Firmware unknown: the keypad has not answered",
        current || !bundled ? null : ` · ${bundled} is available`),
      bundled ? h(current ? "button.button.button--text" : "button.button.button--tonal",
        { type: "button", onclick: () => this.flash(mcu) }, icon("chip"), current ? "Flash again" : "Update firmware") : null)
  }

  flash(mcu = null) {
    flashDialog({
      mcu, url: this.firmwareUrlValue, version: this.page.firmware.bundled,
      finished: async (result) => {
        if (mcu) return this.refresh()
        this.names = await printerNames()
        if (result.serial) this.editKeypad(null, result.serial)
      },
    })
  }

  // The companion needs a moment after its start to say which firmware it found.
  async refresh() {
    for (let attempt = 0; attempt < 10; attempt++) {
      const page = await moonraker(this.urlValue).catch(() => null)
      if (page && !page.error) this.render(page)
      if (page && Object.keys(page.firmware.devices).length) return
      await new Promise((resolve) => setTimeout(resolve, 1500))
    }
  }

  key(mcu, number, button = null) {
    const color = button && (button.led_state === "static" ? button.led_color : button.led_active_color) || mcu.color_all
    const does = button ? button.gcode.split("\n")[0] || JSON.parse(button.websocket_message || "{}").method || "No action" : "Free"
    return h(button ? "button.key" : "button.key.key--free", { type: "button", style: `--led: #${color}`,
      "aria-label": button ? `Button ${number}: ${button.name}` : `Button ${number}: add`,
      onclick: () => this.editButton(button || { ...NEW_BUTTON, mcu: mcu.name, button_id: String(number) }) },
    h("span.key__number", {}, String(number)),
    h("strong.key__name", {}, button ? button.name : icon("plus")),
    h("span.key__does", {}, does))
  }

  editButton(button) {
    const original = button.name || null
    buttonDialog({
      button, page: this.page, names: this.names,
      save: (item) => this.send({ kind: "button", item, original }, `Saved ${item.name}.`),
      remove: original ? () => this.send({ kind: "button", delete: original }, `Deleted ${original}.`) : null,
    })
  }

  editKeypad(mcu = null, serial = "") {
    const item = { name: this.page.mcus.length ? "" : "primary", serial, board: this.page.boards[0].value, button_pins: "", led_pin: "", leds_per_button: "",
      brightness: "", long_press_ms: "", color_all: "FF8800", color_busy: "FFE600", ...mcu }
    openDialog({
      title: mcu ? `Keypad ${mcu.name}` : "New keypad",
      body: keypadFields(item, this.page, this.names),
      save: () => this.send({ kind: "mcu", item, original: mcu?.name }, `Saved ${item.name}.`),
      remove: mcu ? () => this.send({ kind: "mcu", delete: mcu.name }, `Deleted ${mcu.name}.`) : null,
    })
  }

  // -- Moonraker -------------------------------------------------------------------------------------------

  moonrakerCard(values) {
    const item = { ...values }
    const form = h("form", { novalidate: true, onsubmit: async (event) => {
      event.preventDefault()
      const refused = await this.send({ kind: "moonraker", item }, "Saved the address.")
      if (refused && !showError(form, refused.field, refused.error)) {
        this.showToast({ detail: { message: refused.error, tone: "error" } })
      }
    } },
    h("div.fields", {},
      textField(item, "host", "Host", null, { placeholder: "127.0.0.1" }),
      textField(item, "port", "Port", null, { type: "number", min: 1, max: 65535 })),
    h("button.button.button--tonal", { type: "submit" }, "Save"))
    return h("section.card", {},
      this.head("server", "Moonraker", "How the companion reaches the printer. Usually 127.0.0.1 and 7125."), form)
  }

  showToast({ detail: { message, tone } }) {
    this.toastTarget.replaceChildren(icon(tone === "error" ? "alert" : "check"), h("span", {}, message))
    this.toastTarget.dataset.tone = tone
    this.toastTarget.hidden = false
    clearTimeout(this.toastTimer)
    this.toastTimer = setTimeout(() => { this.toastTarget.hidden = true }, tone === "error" ? 7000 : 3500)
  }
}
