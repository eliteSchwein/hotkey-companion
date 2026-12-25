// Moonraker's answer without its {"result": ...}, or an Error the page can show.
export async function moonraker(url, body) {
  const response = await fetch(url, {
    method: body ? "POST" : "GET", cache: "no-store",
    headers: { Accept: "application/json", ...(body ? { "Content-Type": "application/json" } : {}) },
    body: body ? JSON.stringify(body) : undefined,
  })
  if (response.status === 401 || response.status === 403) {
    throw new Error("Moonraker asks for a login. Open this page from a trusted client.")
  }
  const json = await response.json().catch(() => ({}))
  if (!response.ok) throw new Error(json.error?.message || `Moonraker answered ${response.status}.`)
  return json.result ?? json
}

// What the printer has, as suggestions for the button dialog. Klipper may be off: then there are none.
export async function printerNames() {
  const [klipper, serial] = await Promise.all([
    moonraker("/printer/objects/list").catch(() => ({})),
    moonraker("/machine/peripherals/serial").catch(() => ({})),
  ])
  const objects = klipper.objects || []
  const named = (...kinds) => objects.filter((object) => kinds.includes(object.split(" ")[0]) && object.includes(" "))
    .map((object) => object.slice(object.indexOf(" ") + 1))
  return {
    led_output: named("output_pin"),
    led_fan: named("fan_generic", "heater_fan", "controller_fan"),
    // The companion looks heaters up by their whole object name.
    led_heater: objects.filter((object) => /^(extruder\d*|heater_bed|heater_generic .+)$/.test(object)),
    macros: named("gcode_macro").filter((macro) => !macro.startsWith("_")).map((macro) => macro.toUpperCase()).sort(),
    serial: (serial.serial_devices || []).map((device) => device.path_by_id || device.device_path).filter(Boolean),
  }
}
