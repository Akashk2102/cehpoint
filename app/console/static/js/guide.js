import { get } from "./api.js";
import { h, page, show, table, words } from "./dom.js";
import { PARTS } from "./memory-card.js";

const MEANINGS = {
  meaning: "How close the memory is to the question, compared by the embedding model.",
  recency: "1 when the memory is new. It halves once per half-life of its category.",
  importance: "The value from 0 to 1 that was given when the memory was saved.",
  strength: "1 at first. The decay job lowers it for old, unimportant memories.",
};
const list = (...items) => h("ul", {}, items.map((item) => h("li", {}, item)));
const section = (title, ...content) => h("section", { class: "panel prose" }, h("h2", {}, title), content);
const yes = (value) => (value ? "Yes" : "No");

/* The weights and limits shown here are read from the service, so they are always the real ones. */
export default async function guide(box) {
  const [weights, policies] = await Promise.all([get("/api/v1/recall/default-weights"), get("/api/v1/policies")]);

  show(box, ...page("How memory works, and what is guaranteed", "What the service does with each memory, what it promises, and what it does not."),
    section("How a recall is scored",
      h("p", {}, "Each memory gets four scores between 0 and 1. Each score is multiplied by its weight, and the results are added up. The best total comes first."),
      table([["Part"], ["Weight now", "number"], ["What it means"]], PARTS.map((part) => h("tr", {},
        h("td", { class: "when" }, h("span", { class: `swatch ${part}` }), words(part)),
        h("td", { class: "number" }, weights[part].toFixed(2)),
        h("td", {}, MEANINGS[part])))),
      h("p", {}, "Every result shows its own scores, so you can always see why it was chosen. Try it in the ", h("a", { href: "#/recall" }, "recall debugger"), ".")),
    section("When a fact changes",
      h("p", {}, "The newer fact replaces the older one. The old one is kept, marked as replaced, and always listed below the new one."),
      list(
        ["With a ", h("code", {}, "fact_key"), ", such as ", h("code", {}, "preferred_language"), ", replacement is certain: the newest fact with that key is the current one."],
        "Without a key, the service guesses from the wording. It can miss a change, or link two facts that are different.")),
    section("How memories fade and are tidied up",
      list(
        "Decay weakens memories older than 7 days. Those with importance 0.8 or more keep their full strength. Nothing is deleted.",
        "Consolidation merges related memories older than 14 days into one summary. The originals are kept and linked to it.",
        "Expiry permanently deletes memories past their limit, with every summary made from them."),
      table([["Category"], ["Kept for", "number"], ["Half-life", "number"], ["Deleted at the limit"], ["Merged into summaries"], ["Newer facts replace older"]], policies.map((policy) => h("tr", {},
        h("td", { class: "when" }, words(policy.category)),
        h("td", { class: "number when" }, `${policy.ttl_days.toLocaleString()} days`),
        h("td", { class: "number when" }, `${policy.half_life_days.toLocaleString()} days`),
        h("td", {}, yes(policy.auto_delete)), h("td", {}, yes(policy.auto_consolidate)), h("td", {}, yes(policy.replace_outdated))))),
      h("p", {}, "You can change these rules under ", h("a", { href: "#/policies" }, "Retention and jobs"), ".")),
    section("What erasure guarantees",
      list(
        "Every event, embedding, summary and source link of the person is deleted from this database, and so is their own record.",
        "It happens completely or not at all. If any step fails, nothing is deleted and the failed attempt is recorded.",
        "Before it finishes, the service checks that nothing about the person is left in those tables.",
        "Nobody else’s memories are touched.",
        "You get a Deletion Certificate with the exact counts and a SHA-256 hash that shows if it was changed by accident. It does not say who was erased.")),
    section("What is not guaranteed",
      h("h3", {}, "Erasure"),
      list(
        "It does not reach backups or exports of the database, or copies in other systems.",
        "It does not find mentions of the person in somebody else’s memories.",
        "The freed disk space is used again later. It is not securely wiped.",
        "Somebody who edits a certificate can also recalculate its hash. To rule out forgery, compare it with the copy kept here.",
        "If an agent saves something under the same client id later, a new record starts."),
      h("h3", {}, "Recall"),
      list(
        "The right memory is not always found or listed first. In our test with 160 questions it was first for 76%, and among the first five for 96%.",
        "Languages other than English are matched poorly. Only about the first 200 words of a long memory affect matching.",
        "Decay can push down an old fact that is still true. Give lasting facts an importance of 0.8 or more."),
      h("h3", {}, "Access"),
      list(
        "Any working agent key can read, change and erase every person’s memories. Keys do not separate one agent’s people from another’s.",
        "Signing out removes the session from this browser. A copy of the cookie made earlier would work until it expires.",
        "Rate limits are counted in the running service and start again when it restarts.",
        "The connection is not encrypted by the service itself, so it accepts connections from this computer only. Put it behind HTTPS before using it over a network.",
        "This service helps with erasure requests. It does not by itself make you compliant with the DPDP Act or any other law.")));
}
