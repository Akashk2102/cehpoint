/* Small helpers for building pages. Text is always added as text, never as HTML, because
   memories can contain anything a customer wrote. */

export function h(tag, props = {}, ...children) {
  const element = document.createElement(tag);
  for (const [name, value] of Object.entries(props)) {
    if (value === undefined || value === null || value === false) continue;
    if (name.startsWith("on")) element.addEventListener(name.slice(2), value);
    else if (name === "class") element.className = value;
    else if (name === "value") element.value = value;
    else if (name === "checked") element.checked = value;
    else element.setAttribute(name, value === true ? "" : value);
  }
  element.append(...children.flat().filter((child) => child !== null && child !== undefined && child !== false));
  return element;
}

export const show = (element, ...children) => element.replaceChildren(...children.flat().filter(Boolean));

export const notice = (text, kind = "") =>
  h("p", { class: `notice ${kind}`, role: kind === "bad" ? "alert" : "status" }, text);

export const empty = (text) => h("p", { class: "empty" }, text);

export const badge = (text, kind = "") => h("span", { class: `badge ${kind}` }, text);

export const page = (title, lead) => [h("h1", {}, title), h("p", { class: "lead" }, lead)];

export const when = (iso) =>
  iso ? new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }) : "–";

export const plural = (count, one, many = `${one}s`) => `${count.toLocaleString()} ${count === 1 ? one : many}`;

export const words = (name) => {
  const text = name.replaceAll("_", " ");
  return text[0].toUpperCase() + text.slice(1);
};

export const field = (label, input, hint) =>
  h("label", { class: "field" }, label, input, hint && h("span", { class: "hint" }, hint));

export const check = (label, input) => h("label", { class: "check" }, input, label);

/* columns: [heading, "number" | ""] */
export function table(columns, rows) {
  return h("div", { class: "scroll" },
    h("table", {},
      h("thead", {}, h("tr", {}, columns.map(([name, kind]) => h("th", { class: kind, scope: "col" }, name)))),
      h("tbody", {}, rows)));
}

/* Runs a task while its button is disabled, so it cannot be started twice. Problems are shown. */
export async function busy(button, output, task) {
  button.disabled = true;
  try {
    await task();
  } catch (error) {
    show(output, notice(error.message, "bad"));
  } finally {
    button.disabled = false;
  }
}
