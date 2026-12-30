import { get } from "./api.js";
import { h, show } from "./dom.js";

/* A text box that suggests known people. */
export function peopleInput(value = "", onchange) {
  const list = h("datalist", { id: "known-people" });
  const input = h("input", {
    type: "text", list: "known-people", value, required: true, maxlength: 200,
    autocomplete: "off", placeholder: "Client id, for example client-020", onchange,
  });
  // Suggestions are a convenience: the box works without them.
  get("/api/v1/subjects", { limit: 500 })
    .then(({ items }) =>
      show(list, items.map((p) => h("option", { value: p.subject_ref }, p.display_name ?? ""))))
    .catch(() => {});
  return { input, list };
}
