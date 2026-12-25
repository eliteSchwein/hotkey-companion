import { Application } from "@hotwired/stimulus"
import RestartController from "./controllers/restart_controller.js"
import SettingsController from "./controllers/settings_controller.js"

const application = Application.start()
application.register("restart", RestartController)
application.register("settings", SettingsController)
