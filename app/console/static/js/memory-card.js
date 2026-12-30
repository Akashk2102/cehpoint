import { badge, h, when, words } from "./dom.js";

export const PARTS = ["meaning", "recency", "importance", "strength"];

export const REASONS = {
  fact_key: "same fact key",
  similar_text: "guessed from the wording",
};

const percent = (value) => `${(value * 100).toFixed(0)}%`;

/* One recalled memory. The bar and the table show how its score was put together. */
export function memoryCard(memory, weights, position) {
  const { scores } = memory;
  const added = PARTS.map((part) => ({ part, value: scores[part], weight: weights[part], adds: scores[part] * weights[part] }));
  const segments = added.map(({ part, adds }) => {
    const segment = h("span", { class: part, title: `${words(part)} adds ${adds.toFixed(3)}` });
    segment.style.width = percent(adds);
    return segment;
  });
  const sources = memory.source_event_ids;

  return h("article", { class: "panel" },
    h("div", { class: "spread" },
      h("div", {},
        h("h3", {}, `${position}. ${memory.content}`),
        h("p", { class: "muted small" },
          `${words(memory.category)} · ${when(memory.occurred_at)}${memory.session_id ? ` · ${memory.session_id}` : ""}`),
        h("p", {},
          memory.memory_type === "summary" ? badge(`Summary of ${sources.length} events`, "info") : null,
          memory.superseded
            ? badge(`Outdated: replaced by a newer fact (${REASONS[memory.superseded_reason]})`, "warn")
            : memory.memory_type === "event" ? badge("Current", "good") : null)),
      h("div", {}, h("div", { class: "score" }, scores.combined_score.toFixed(3)), h("div", { class: "muted small" }, "combined score"))),
    h("div", { class: "bar", role: "img", "aria-label": `Combined score ${scores.combined_score.toFixed(3)} of 1. The table below lists its parts.` }, segments),
    h("table", { class: "breakdown" },
      h("thead", {}, h("tr", {}, h("th", {}, "Part"), h("th", { class: "number" }, "Score"), h("th", { class: "number" }, "Weight"), h("th", { class: "number" }, "Adds"))),
      h("tbody", {}, added.map(({ part, value, weight, adds }) =>
        h("tr", {},
          h("td", {}, h("span", { class: `swatch ${part}` }), words(part)),
          h("td", { class: "number" }, value.toFixed(3)),
          h("td", { class: "number" }, `× ${weight.toFixed(2)}`),
          h("td", { class: "number" }, adds.toFixed(3)))))),
    memory.matched_through_event_id
      ? h("p", { class: "muted small" }, "An older version of this fact matched the question better, so its meaning score is used.")
      : null,
    h("details", { class: "small" }, h("summary", {}, "Source events"), h("ul", {}, sources.map((id) => h("li", {}, h("code", {}, id))))));
}
