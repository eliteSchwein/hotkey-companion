import { moonraker } from "./api.js"
import { h, icon } from "./dom.js"

// Flashes a keypad, or without `mcu` a new board in its bootloader, and shows how far it is.
export function flashDialog({ mcu, url, version, finished }) {
  const steps = mcu
    ? h("p", {}, `This writes firmware ${version} to ${mcu.name}. The buttons do nothing for about 20 seconds.`)
    : h("ol.steps", {},
      h("li", {}, "Unplug the board, hold its BOOTSEL button, and plug it in again."),
      h("li", {}, "Make sure no other board is waiting in its bootloader."),
      h("li", {}, `Press Flash: this replaces what is on the board with firmware ${version}.`))
  const progress = h("progress.progress", { max: 100, value: 0, "aria-label": "Progress", hidden: true })
  const status = h("p.card__text", { role: "status" })
  const problem = h("p.dialog__error", { role: "alert", hidden: true })
  let running = false

  const follow = async () => {
    let failures = 0
    for (;;) {
      await new Promise((resolve) => setTimeout(resolve, 500))
      let job
      try {
        job = await moonraker(url)
        failures = 0
      } catch (error) {
        if (++failures > 5) throw error  // a short hiccup does not stop the flash itself
        continue
      }
      if (job.state === "error") throw new Error(job.error)
      if (job.state === "done") return job
      if (job.state !== "running") throw new Error("Moonraker restarted meanwhile. Check the keypad and flash it again if needed.")
      progress.value = job.percent || 0
      status.textContent = `${job.step}…`
    }
  }

  const run = async () => {
    running = true
    start.disabled = cancel.disabled = true
    problem.hidden = true
    progress.hidden = false
    try {
      await moonraker(url, mcu ? { mcu: mcu.name } : {})
      const result = await follow()
      running = false
      progress.value = 100
      const moved = mcu && result.serial !== mcu.serial && result.serial?.startsWith("/dev/serial/by-id/")
        && mcu.serial.startsWith("/dev/serial/by-id/")
      status.textContent = moved ? `Done. The keypad is now at ${result.serial}: change its serial port.` : "Done."
      start.hidden = true
      cancel.disabled = false
      cancel.textContent = "Close"
      finished(result)
      if (!mcu) dialog.close()
    } catch (error) {
      running = false
      progress.hidden = true
      status.textContent = ""
      problem.textContent = error.message
      problem.hidden = false
      start.disabled = cancel.disabled = false
    }
  }

  const start = h("button.button.button--filled", { type: "button", onclick: run }, icon("chip"), "Flash")
  const cancel = h("button.button.button--text", { type: "button", onclick: () => dialog.close() }, "Cancel")
  const dialog = h("dialog.dialog", { "aria-labelledby": "flash-title", onclose: () => dialog.remove(),
    oncancel: (event) => { if (running) event.preventDefault() } },
  h("div.dialog__form", {},
    h("header.dialog__head", {}, h("h2", { id: "flash-title" }, mcu ? `Firmware of ${mcu.name}` : "Flash a new board")),
    h("div.dialog__body", {}, steps, progress, status), problem,
    h("footer.dialog__foot", {}, cancel, start)))
  document.body.append(dialog)
  dialog.showModal()
}
