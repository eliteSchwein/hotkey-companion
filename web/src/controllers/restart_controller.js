import { Controller } from "@hotwired/stimulus"
import { moonraker } from "../lib/api.js"

// Restarts the companion's service through Moonraker (it must be listed in moonraker.asvc): it only reads
// its config when it starts. After a save the button is highlighted until it is pressed.
export default class extends Controller {
  static targets = ["button", "label", "offline"]

  configure({ detail }) {
    this.service = detail.service
    this.checkService()
  }

  async checkService() {
    try {
      const { system_info: info } = await moonraker("/machine/system_info")
      const state = info?.service_state?.[this.service]?.active_state
      this.offlineTarget.hidden = !state || state === "active" || state === "activating"
    } catch {
      this.offlineTarget.hidden = true  // unknown is not the same as stopped
    }
  }

  suggest() {
    this.buttonTarget.classList.add("is-suggested")
  }

  async restart() {
    this.buttonTarget.disabled = true
    this.labelTarget.textContent = "Restarting…"
    try {
      await moonraker("/machine/services/restart", { service: this.service })
      this.buttonTarget.classList.remove("is-suggested")
      this.offlineTarget.hidden = true
      this.say("Hotkey Companion restarted.", "ok")
    } catch (error) {
      this.say(`Could not restart ${this.service}: ${error.message} Is it listed in moonraker.asvc?`, "error")
    } finally {
      this.buttonTarget.disabled = false
      this.labelTarget.textContent = "Restart"
    }
  }

  say(message, tone) {
    this.dispatch("toast", { detail: { message, tone } })
  }
}
