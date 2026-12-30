import { get, patch, post } from "./api.js";
import { busy, check, field, h, notice, page, show, when, words } from "./dom.js";

const JOBS = [
  ["expiry", "Expiry", "Permanently deletes memories past their limit, with any summary made from them."],
  ["decay", "Decay", "Weakens memories older than 7 days. Importance 0.8 or more is protected."],
  ["consolidation", "Consolidation", "Merges related memories older than 14 days into summaries. The originals are kept."],
];

export default async function policies(box) {
  const cards = h("div", { class: "columns" });
  show(box, ...page("Retention and jobs", "How long each kind of memory is kept, and the three jobs that tidy up. The scheduler also runs them by itself."),
    h("h2", {}, "Jobs"), h("div", { class: "columns" }, JOBS.map(jobCard)),
    h("h2", {}, "Retention rules"),
    h("p", { class: "muted" }, "A new limit also applies to stored memories. If you shorten it, the next expiry job deletes whatever is now too old."),
    cards);
  show(cards, (await get("/api/v1/policies")).map(policyCard));
}

function jobCard([job, title, text]) {
  const output = h("div", { "aria-live": "polite" });
  const run = h("button", { onclick: () => busy(run, output, async () => {
    const report = await post(`/api/v1/jobs/${job}`);
    show(output, notice(`Finished in ${Math.max(1, Math.round(report.duration_ms)).toLocaleString()} milliseconds.`, "good"),
      h("dl", { class: "facts" }, Object.entries(report.counts).flatMap(([name, count]) => [h("dt", {}, words(name)), h("dd", {}, count.toLocaleString())])));
  }) }, `Run ${title.toLowerCase()} now`);
  return h("section", { class: "panel" }, h("h3", {}, title), h("p", { class: "muted" }, text), run, output);
}

function policyCard(policy) {
  const number = (value, step, min) => h("input", { type: "number", value, step, min, max: 36500, required: true });
  const tick = (value) => h("input", { type: "checkbox", checked: value });
  const inputs = {
    ttl_days: number(policy.ttl_days, 1, 1),
    half_life_days: number(policy.half_life_days, "any", 0.01),
    auto_delete: tick(policy.auto_delete),
    auto_consolidate: tick(policy.auto_consolidate),
    replace_outdated: tick(policy.replace_outdated),
  };
  const output = h("div", { "aria-live": "polite" });
  const updated = h("p", { class: "small muted" }, `Last changed ${when(policy.updated_at)}`);
  const save = h("button", { type: "submit" }, "Save changes");

  async function store() {
    const values = Object.fromEntries(Object.entries(inputs).map(([name, input]) => [name, input.type === "checkbox" ? input.checked : Number(input.value)]));
    const changes = Object.fromEntries(Object.entries(values).filter(([name, value]) => value !== policy[name]));
    if (!Object.keys(changes).length) return show(output, notice("Nothing was changed."));
    policy = await patch(`/api/v1/policies/${encodeURIComponent(policy.category)}`, changes);
    updated.textContent = `Last changed ${when(policy.updated_at)}`;
    show(output, notice("Saved.", "good"));
  }

  return h("form", { class: "panel", onsubmit: (event) => { event.preventDefault(); busy(save, output, store); } },
    h("h3", {}, words(policy.category)), h("p", { class: "muted small" }, policy.description),
    field("Keep for (days)", inputs.ttl_days),
    field("Half-life (days)", inputs.half_life_days, "Recency halves once per half-life"),
    check("Delete when the limit is reached", inputs.auto_delete),
    check("Merge old memories into summaries", inputs.auto_consolidate),
    check("Let newer facts replace older ones", inputs.replace_outdated),
    updated, save, output);
}
