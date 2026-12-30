import { get, post } from "./api.js";
import { busy, check, empty, field, h, page, plural, show, words } from "./dom.js";
import { PARTS, memoryCard } from "./memory-card.js";
import { peopleInput } from "./people-input.js";

const HINTS = {
  meaning: "How close the memory is to the question",
  recency: "How new it is",
  importance: "The value given when it was saved",
  strength: "Lowered over time by the decay job",
};

export default async function recall(box, ref) {
  const defaults = await get("/api/v1/recall/default-weights");
  const { input: who, list } = peopleInput(ref);
  const query = h("input", { type: "text", required: true, maxlength: 2000, value: "What is the client's phone number?" });
  const limit = h("input", { type: "number", min: 1, max: 50, value: 5, required: true });
  const outdated = h("input", { type: "checkbox", checked: true });
  const results = h("div", { "aria-live": "polite" });
  const run = h("button", { type: "submit" }, "Recall memories");

  const sliders = Object.fromEntries(PARTS.map((part) => [part, {
    input: h("input", { type: "range", min: 0, max: 100, step: 1, oninput: showShares }),
    share: h("output", {}),
  }]));
  const total = () => PARTS.reduce((sum, part) => sum + Number(sliders[part].input.value), 0);
  const weights = () => Object.fromEntries(PARTS.map((part) => [part, Number(sliders[part].input.value) / total()]));

  function showShares() {
    const sum = total();
    run.disabled = sum === 0;
    for (const part of PARTS) {
      sliders[part].share.textContent = sum ? `${Math.round((Number(sliders[part].input.value) / sum) * 100)}%` : "0%";
    }
  }
  function reset() {
    for (const part of PARTS) sliders[part].input.value = Math.round(defaults[part] * 100);
    showShares();
  }

  async function search() {
    const answer = await post("/api/v1/recall", {
      subject_ref: who.value, query: query.value, limit: Number(limit.value),
      include_superseded: outdated.checked, weights: weights(),
    });
    show(results,
      h("h2", {}, answer.results.length ? plural(answer.results.length, "memory", "memories") + ", best first" : "Results"),
      answer.results.length
        ? answer.results.map((memory, index) => memoryCard(memory, answer.weights, index + 1))
        : empty("This person has no memories that can be recalled."));
  }

  show(box, ...page("Recall debugger", "Ask a question about a person and see why each memory was chosen. Changing the weights here affects this test only."),
    h("form", { class: "panel", onsubmit: (event) => { event.preventDefault(); busy(run, results, search); } },
      h("div", { class: "columns" },
        h("div", {}, field("Person", who), list, field("Question", query), field("Most results to show", limit), check("Include outdated facts", outdated)),
        h("div", {},
          PARTS.map((part) => h("label", { class: "field" },
            h("span", { class: "spread" }, h("span", {}, h("span", { class: `swatch ${part}` }), words(part)), sliders[part].share),
            sliders[part].input, h("span", { class: "hint" }, HINTS[part]))),
          h("p", { class: "small muted" }, "The four weights are scaled so that they always add up to 100%."))),
      h("div", { class: "row" }, run, h("button", { type: "button", class: "plain", onclick: reset }, "Use the default weights"))),
    results);
  reset();
}
