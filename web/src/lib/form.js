import { h, icon } from "./dom.js"

let count = 0

// A labelled control. `input` is what the label belongs to, when `control` wraps it.
export function field(key, label, help, control, input = control) {
  const id = `field-${++count}`
  input.id = id
  input.setAttribute("aria-describedby", `${id}-help ${id}-error`)
  return h("div.field", { dataset: { field: key } },
    h("label.field__label", { for: id }, label), control,
    help ? h("p.field__help", { id: `${id}-help` }, help) : null,
    h("p.field__error", { id: `${id}-error`, role: "alert", hidden: true }))
}

export function textField(item, key, label, help, attributes = {}, suggestions = []) {
  const list = suggestions.length ? `list-${++count}` : null
  const input = h("input.input", { type: "text", value: item[key], spellcheck: "false", autocomplete: "off", list,
    ...attributes, oninput: () => { item[key] = input.value } })
  const control = list ? h("div", {}, input, h("datalist", { id: list }, suggestions.map((value) => h("option", { value })))) : input
  return field(key, label, help, control, input)
}

export function selectField(item, key, label, help, options, changed = () => {}) {
  // A value the page does not know (written by hand) stays visible instead of turning into the first option.
  const known = options.some((option) => option.value === item[key])
  const all = known ? options : [{ value: item[key], label: item[key] || "Choose…" }, ...options]
  const select = h("select.input", { onchange: () => {
    item[key] = select.value
    changed()
  } }, all.map((option) => h("option", { value: option.value, selected: option.value === item[key] }, option.label)))
  return field(key, label, help, select)
}

// A color as a picker and as text; `fallback` is what the companion uses while it is empty.
export function colorField(item, key, label, help, fallback = "") {
  const shown = () => `#${/^[0-9a-f]{6}$/i.test(item[key]) ? item[key] : fallback || "000000"}`
  const picker = h("input.color__picker", { type: "color", value: shown(), "aria-label": `${label}: pick`, oninput: () => {
    item[key] = picker.value.slice(1).toUpperCase()
    text.value = item[key]
  } })
  const text = h("input.input.mono", { type: "text", value: item[key], placeholder: fallback, maxlength: 7, spellcheck: "false",
    autocomplete: "off", oninput: () => {
      item[key] = text.value.trim().replace(/^#/, "")
      picker.value = shown().toLowerCase()
    } })
  return field(key, label, help, h("div.color", {}, picker, text), text)
}

// Marks the field the server refused; false when it is not in this form.
export function showError(form, key, message) {
  for (const element of form.querySelectorAll(".field")) {
    const wrong = element.dataset.field === key
    element.classList.toggle("is-invalid", wrong)
    const slot = element.querySelector(".field__error")
    slot.textContent = wrong ? message : ""
    slot.hidden = !wrong
    if (wrong) {
      for (let fold = element.closest("details"); fold; fold = fold.parentElement.closest("details")) fold.open = true
      element.querySelector(".input")?.focus()
    }
  }
  return Boolean(form.querySelector(".field.is-invalid"))
}

// A dialog with a form. `save` and `remove` answer null when it worked, or {error, field}.
export function openDialog({ title, body, save, remove }) {
  const problem = h("p.dialog__error", { role: "alert", hidden: true })
  const run = async (action) => {
    const buttons = [...dialog.querySelectorAll(".dialog__foot button")]
    for (const button of buttons) button.disabled = true
    const refused = await action()
    for (const button of buttons) button.disabled = false
    if (!refused) return dialog.close()
    const marked = showError(form, refused.field, refused.error)
    problem.textContent = marked ? "" : refused.error
    problem.hidden = marked
  }
  const form = h("form.dialog__form", { novalidate: true, onsubmit: (event) => {
    event.preventDefault()
    run(save)
  } },
  h("header.dialog__head", {}, h("h2", { id: "dialog-title" }, title),
    h("button.icon-button", { type: "button", "aria-label": "Close", onclick: () => dialog.close() }, icon("close"))),
  h("div.dialog__body", {}, body), problem,
  h("footer.dialog__foot", {},
    remove ? h("button.button.button--danger", { type: "button", onclick: () => run(remove) }, icon("trash"), "Delete") : null,
    h("button.button.button--text", { type: "button", onclick: () => dialog.close() }, "Cancel"),
    h("button.button.button--filled", { type: "submit" }, "Save")))
  const dialog = h("dialog.dialog", { "aria-labelledby": "dialog-title", onclose: () => dialog.remove() }, form)
  document.body.append(dialog)
  dialog.showModal()
}
