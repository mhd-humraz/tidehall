"use strict";
const $ = (selector) => document.querySelector(selector);
if ($("#token")) {
  $("#token").value = location.hash.slice(1);
  history.replaceState(null, "", location.pathname);
}
$("#back")?.addEventListener("click", () => history.back());
$("#menu")?.addEventListener("click", () =>
  $("#menu").setAttribute("aria-expanded", $("#nav").classList.toggle("open")),
);
$("#copy")?.addEventListener("click", async () => {
  try {
    await navigator.clipboard.writeText($("#url").value);
    $("#copy").textContent = "Copied ✓";
  } catch {
    $("#url").select();
    $("#copy").textContent = "Select and copy";
  }
});
document.addEventListener("submit", (event) => {
  if (event.target.id==="layout" || event.target.hasAttribute("data-download")) return;
  if (event.target.action.endsWith("/retrieve")) return;
  const form = event.target;
  if (form.dataset.confirm && !confirm(form.dataset.confirm))
    return event.preventDefault();
  if (event.submitter) {
    event.submitter.disabled = true;
    event.submitter.textContent = "Working…";
  }
});
window.addEventListener("pageshow", (event) => {
  if (event.persisted) location.reload();
});
function ink(hex) {
  const [r, g, b] = hex
    .slice(1)
    .match(/../g)
    .map((x) => parseInt(x, 16) / 255)
    .map((x) => (x <= 0.04045 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4));
  return 0.2126 * r + 0.7152 * g + 0.0722 * b > 0.179 ? "black" : "white";
}
function paint() {
  for (const [selector, key] of [
    [".hero", "primary_color"],
    [".cover", "primary_color"],
    ["#price", "accent"],
  ]) {
    const node = $(selector);
    if ($("#branding"))
      node.style.backgroundColor = $("#branding").elements[key].value;
    const hex =
      "#" +
      node.style.backgroundColor
        .match(/\d+/g)
        .map((x) => Number(x).toString(16).padStart(2, "0"))
        .join("");
    node.style.color = ink(hex);
  }
}
if ($(".hero")) paint();
$("#branding")?.addEventListener("input", (event) => {
  paint();
  const el = event.target;
  if (el.files?.length) {
    const img = $("#" + el.name);
    img.src = URL.createObjectURL(el.files[0]);
    img.hidden = false;
  }
});
function node(tag, text, props = {}) {
  const el = document.createElement(tag);
  el.textContent = text;
  return Object.assign(el, props);
}
const builder = $("#builder");
const fields = builder
  ? JSON.parse(builder.elements.fields.value)
  : JSON.parse($("#preview")?.dataset.schema || "[]");
function preview() {
  const root = $("#preview");
  root.replaceChildren();
  if (builder) builder.elements.fields.value = JSON.stringify(fields);
  for (const f of [
    { label: "Name", required: true },
    { label: "Email", type: "email", required: true },
    ...fields,
  ]) {
    const label = node(
      f.type === "checkbox" ? "fieldset" : "label",
      f.label + (f.required ? " *" : ""),
    );
    if (f.type === "checkbox") {
      for (const choice of f.options) {
        const option = node("label", choice);
        option.prepend(
          node("input", "", { type: "checkbox", disabled: !builder }),
        );
        label.append(option);
      }
    } else {
      const control = node(
        f.type === "long"
          ? "textarea"
          : f.type === "dropdown"
            ? "select"
            : "input",
        "",
        { className: "form-control", disabled: !builder, required: f.required },
      );
      if (control.tagName === "INPUT") control.type = f.type || "text";
      if (f.type === "dropdown")
        for (const choice of ["Choose…", ...f.options])
          control.append(node("option", choice));
      label.append(control);
    }
    root.append(label);
  }
}
function draw() {
  const root = $("#fields");
  root.replaceChildren();
  fields.forEach((f, i) => {
    const group = node("section", "");
    function add(label, control) {
      const wrap = node("label", label);
      wrap.append(control);
      group.append(wrap);
    }
    const title = node("input", "", {
      className: "form-control",
      value: f.label,
      required: true,
      maxLength: 100,
    });
    title.oninput = () => {
      f.label = title.value;
      preview();
    };
    add("Field " + (i + 1), title);
    const select = node("select", "", { className: "form-select" });
    for (const [value, text] of Object.entries({
      short: "Short text",
      long: "Long text",
      number: "Number",
      dropdown: "Dropdown",
      checkbox: "Checkboxes",
    }))
      select.append(node("option", text, { value }));
    select.value = f.type;
    select.onchange = () => {
      f.type = select.value;
      f.options = [];
      draw();
    };
    add("Type", select);
    if (["dropdown", "checkbox"].includes(f.type)) {
      const choices = node("textarea", "", {
        className: "form-control",
        value: f.options.join("\n"),
        required: true,
      });
      choices.oninput = () => {
        f.options = choices.value.trim().split("\n");
        preview();
      };
      add("Choices · one per line", choices);
    }
    const check = node("input", "", { type: "checkbox", checked: f.required });
    check.onchange = () => {
      f.required = check.checked;
      preview();
    };
    add("Required ", check);
    for (const [text, offset] of [
      ["↑ Up", -1],
      ["↓ Down", 1],
      ["Remove", 0],
    ]) {
      const btn = node("button", text, {
        type: "button",
        className: "secondary",
        disabled: i + offset < 0 || i + offset >= fields.length,
      });
      btn.onclick = () => {
        fields.splice(i, 1);
        if (offset) fields.splice(i + offset, 0, f);
        draw();
      };
      group.append(btn);
    }
    root.append(group);
  });
  preview();
}
if (builder) {
  $("#add").onclick = () => {
    fields.push({ label: "", type: "short", options: [], required: false });
    draw();
    $("#fields").lastChild.querySelector("input").focus();
  };
  draw();
} else if ($("#preview")) preview();
if ($("#access")) {
  $("#access").value = location.hash.slice(1);
  history.replaceState(null, "", location.pathname);
}
