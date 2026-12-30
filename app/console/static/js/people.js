import { get } from "./api.js";
import { badge, busy, empty, h, page, plural, show, table, when, words } from "./dom.js";
import { REASONS } from "./memory-card.js";

const PAGE = 50;
const EVENTS = 500;

export default (box, id) => (id ? person(box, id) : list(box));

async function list(box) {
  const results = h("div");
  const search = h("input", { type: "search", placeholder: "Client id or name", maxlength: 200, "aria-label": "Search people" });
  const button = h("button", { type: "submit" }, "Search");
  let offset = 0;

  async function load() {
    const { total, items } = await get("/api/v1/subjects", { search: search.value.trim(), limit: PAGE, offset });
    if (!items.length) {
      show(results, empty(search.value.trim()
        ? "Nobody matches this search."
        : "Nobody is stored yet. Load the sample data as the README describes, or start a sample agent chat."));
      return;
    }
    show(results,
      table([["Client"], ["Name"], ["Current facts", "number"], ["Replaced", "number"], ["Summaries", "number"], ["Latest"]],
        items.map((p) => h("tr", {},
          h("td", {}, h("a", { href: `#/people/${p.id}` }, p.subject_ref)),
          h("td", {}, p.display_name ?? "–"),
          h("td", { class: "number" }, p.active_events),
          h("td", { class: "number" }, p.superseded_events),
          h("td", { class: "number" }, p.summaries),
          h("td", { class: "when" }, when(p.last_event_at))))),
      h("div", { class: "row middle" },
        h("span", { class: "muted" }, `${offset + 1} to ${offset + items.length} of ${total}`),
        offset > 0 && h("button", { class: "plain", onclick: () => move(-PAGE) }, "Previous"),
        offset + items.length < total && h("button", { class: "plain", onclick: () => move(PAGE) }, "Next")));
  }
  const move = (step) => { offset += step; return busy(button, results, load); };

  show(box, ...page("People and memories", "Everyone the service remembers. Open a person to see every stored fact, what has been replaced, and which events each summary was made from."),
    h("section", { class: "panel" },
      h("form", { class: "row", onsubmit: (event) => { event.preventDefault(); offset = 0; busy(button, results, load); } }, h("div", {}, search), button),
      results));
  await busy(button, results, load);
}

async function person(box, id) {
  const path = `/api/v1/subjects/${encodeURIComponent(id)}/memories`;
  const first = await get(path, { limit: EVENTS });
  const { subject, summaries } = first;
  const events = [...first.events];
  let status = "all";

  const eventsBox = h("div");
  const summariesBox = h("div");
  const filters = [["all", "All"], ["current", "Current"], ["replaced", "Replaced"]].map(([value, label]) =>
    h("button", { class: "plain", "aria-pressed": String(value === status), "data-status": value, onclick: () => { status = value; draw(); } }, label));

  function eventRow(event, byId) {
    const newer = byId.get(event.superseded_by_event_id);
    return h("tr", { class: event.superseded ? "outdated" : "" },
      h("td", { class: "when" }, when(event.occurred_at)),
      h("td", { class: "text" },
        h("span", { class: "content" }, event.content),
        event.superseded && h("div", { class: "small muted" },
          `Replaced${newer ? ` by “${newer.content}”` : ""} (${REASONS[event.superseded_reason]})`),
        event.fact_key && h("div", { class: "small muted" }, "Fact key: ", h("code", {}, event.fact_key))),
      h("td", {}, words(event.category)),
      h("td", {},
        event.superseded ? badge("Replaced", "warn") : badge("Current", "good"),
        event.expired && badge("Expired, waiting for deletion", "bad"),
        event.summary_ids.length > 0 && badge("In a summary", "info")),
      h("td", { class: "number" }, event.importance.toFixed(2)),
      h("td", { class: "number" }, event.strength.toFixed(2)),
      h("td", { class: "when" }, when(event.expires_at)));
  }

  function draw() {
    const byId = new Map(events.map((event) => [event.id, event]));
    for (const button of filters) button.setAttribute("aria-pressed", String(button.dataset.status === status));
    const shown = events.filter((event) => status === "all" || event.superseded === (status === "replaced"));
    const more = h("button", { class: "plain", onclick: () => busy(more, eventsBox, async () => {
      events.push(...(await get(path, { limit: EVENTS, offset: events.length })).events);
      draw();
    }) }, "Load more events");
    show(eventsBox,
      shown.length
        ? table([["When"], ["Memory"], ["Category"], ["Status"], ["Importance", "number"], ["Strength", "number"], ["Kept until"]], shown.map((event) => eventRow(event, byId)))
        : empty("No events with this status."),
      events.length < first.total_events && more);
    show(summariesBox, summaries.length
      ? summaries.map((summary) => h("div", { class: "memory" },
        h("p", {}, summary.summary_text),
        h("p", { class: "small muted" }, `${words(summary.category)} · latest source ${when(summary.occurred_at)} · strength ${summary.strength.toFixed(2)} · ${summary.summarizer === "extractive" ? "uses the original sentences" : `written by ${summary.summarizer}`}`),
        h("details", { class: "small" }, h("summary", {}, `Made from ${plural(summary.source_event_ids.length, "event")}`),
          h("ul", {}, summary.source_event_ids.map((source) => h("li", {}, byId.get(source)?.content ?? "Event not loaded yet", " ", h("code", {}, source)))))))
      : empty("No summaries. The consolidation job makes them from related small talk that is at least 14 days old."));
  }

  const ref = encodeURIComponent(subject.subject_ref);
  show(box,
    h("p", {}, h("a", { href: "#/people" }, "← All people")),
    h("div", { class: "spread" },
      h("div", {}, ...page(subject.display_name ? `${subject.display_name} (${subject.subject_ref})` : subject.subject_ref,
        `${plural(subject.active_events, "current fact")}, ${subject.superseded_events} replaced, ${plural(subject.summaries, "summary", "summaries")}.`)),
      h("div", { class: "row" },
        h("a", { href: `#/recall/${ref}` }, "Test recall"),
        h("a", { href: `#/audit/${encodeURIComponent(subject.subject_ref)}` }, "Audit entries"),
        h("a", { href: `#/erasure/${ref}` }, "Erase this person"))),
    h("section", { class: "panel" }, h("div", { class: "spread" }, h("h2", {}, "Events"), h("div", { class: "row" }, filters)), eventsBox),
    h("section", { class: "panel" }, h("h2", {}, "Summaries"), summariesBox));
  draw();
}
