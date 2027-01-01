import { findPerson, get } from "./api.js";
import { badge, busy, empty, field, h, notice, page, show, table, when, words } from "./dom.js";
import { peopleInput } from "./people-input.js";

const ACTIONS = {
  "event.created": "Memory saved",
  "memory.recalled": "Memories recalled",
  "event.superseded": "Fact replaced",
  "event.expired": "Expired memory deleted",
  "summary.created": "Summary created",
  "summary.deleted": "Summary deleted",
  "policy.updated": "Retention rule changed",
  "job.expiry": "Expiry job run",
  "job.decay": "Decay job run",
  "job.consolidation": "Consolidation job run",
  "api_key.created": "API key created",
  "api_key.revoked": "API key revoked",
  "data.seeded": "Sample data loaded",
  "data.reset": "Sample data reset",
  "subject.erased": "Person erased",
  "subject.erasure_failed": "Erasure failed",
};
const TRIGGERS = { manual: "Manual", automatic: "Automatic", erasure: "Erasure" };
const KINDS = { manual: "info", automatic: "", erasure: "bad" };

const options = (all, names) => [h("option", { value: "" }, all), ...Object.entries(names).map(([value, label]) => h("option", { value }, label))];
const plain = (value) => (value !== null && typeof value === "object"
  ? Object.entries(value).map(([name, inner]) => `${words(name).toLowerCase()} ${plain(inner)}`).join(", ")
  : String(value));

export default async function audit(box, ref) {
  const trigger = h("select", { onchange: start }, options("Any", TRIGGERS));
  const action = h("select", { onchange: start }, options("Any", ACTIONS));
  const { input: who, list } = peopleInput(ref, start);
  who.required = false;
  who.placeholder = "Everyone";
  const apply = h("button", { type: "submit" }, "Show");
  const results = h("div");
  let entries = [];
  let next = null;
  let latest = 0;

  async function load() {
    const request = ++latest;
    let subjectId = null;
    if (who.value.trim()) {
      const person = await findPerson(who.value.trim());
      if (!person) return show(results, notice("Nothing is stored about this person, so their entries cannot be looked up."));
      subjectId = person.id;
    }
    const answer = await get("/api/v1/audit-logs", { trigger_type: trigger.value, action: action.value, subject_id: subjectId, before_id: next, limit: 50 });
    // The filters were changed while this was loading.
    if (request !== latest) return;
    entries.push(...answer.items);
    next = answer.next_before_id;
    const more = h("button", { class: "plain", onclick: () => busy(more, results, load) }, "Load older entries");
    show(results, entries.length
      ? table([["When"], ["What happened"], ["Trigger"], ["Done by"], ["Details"]], entries.map((entry) => h("tr", {},
        h("td", { class: "when" }, when(entry.created_at)),
        h("td", {}, ACTIONS[entry.action] ?? entry.action),
        h("td", {}, badge(TRIGGERS[entry.trigger_type], KINDS[entry.trigger_type])),
        h("td", {}, entry.actor),
        h("td", { class: "text small" }, Object.entries(entry.details).filter(([, value]) => value !== null).map(([name, value]) => h("div", {}, `${words(name)}: `, h("code", {}, plain(value))))))))
      : empty("No entries match these filters."),
    next !== null && more);
  }
  function start() {
    entries = [];
    next = null;
    return busy(apply, results, load);
  }

  show(box, ...page("Audit log", "Every save, recall, replacement, deletion, rule change, key change and erasure, with who did it, newest first. The database refuses changes to these entries, and they never contain memory text or questions."),
    h("section", { class: "panel" },
      h("form", { class: "columns", onsubmit: (event) => { event.preventDefault(); start(); } },
        field("Trigger", trigger), field("What happened", action), field("Person", who), list),
      h("div", { class: "row" }, apply)),
    h("section", { class: "panel" }, results));
  apply.addEventListener("click", start);
  await start();
}
