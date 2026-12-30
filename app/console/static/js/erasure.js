import { findPerson, get, post } from "./api.js";
import { badge, busy, empty, field, h, notice, page, plural, show, table, when, words } from "./dom.js";
import { peopleInput } from "./people-input.js";

const REASONS = {
  subject_request: "The person asked for it",
  consent_withdrawn: "Consent was withdrawn",
  purpose_completed: "The data is no longer needed",
  test_data: "It was test data",
};

export default async function erasure(box, ref) {
  const { input: who, list } = peopleInput(ref, () => busy(preview, plan, look));
  const by = h("input", { type: "text", required: true, maxlength: 200, value: "Privacy desk" });
  const reason = h("select", {}, Object.entries(REASONS).map(([value, label]) => h("option", { value }, label)));
  const preview = h("button", { type: "submit" }, "Check what would be deleted");
  const plan = h("div");
  const outcome = h("div", { class: "print-area" });
  const history = h("div");
  const filter = h("input", { type: "text", maxlength: 200, placeholder: "Client id" });
  const find = h("button", { type: "submit", class: "plain" }, "Check");

  async function look() {
    const wanted = who.value.trim();
    if (!wanted) return show(plan);
    const person = await findPerson(wanted);
    if (!person) return show(plan, notice(`Nothing is stored about ${wanted}.`));
    const problem = h("div");
    const typed = h("input", { type: "text", autocomplete: "off", oninput: () => { go.disabled = typed.value !== wanted; } });
    const go = h("button", { type: "button", class: "danger", disabled: true, onclick: () => busy(go, problem, erase) }, "Erase permanently");

    async function erase() {
      const done = await post("/api/v1/erasure", { subject_ref: wanted, requested_by: by.value, reason: reason.value });
      who.value = "";
      show(plan);
      show(outcome, certificate(done));
      outcome.scrollIntoView({ behavior: "smooth" });
      outcome.append(await proveEmpty(wanted));
      await load();
    }

    show(plan,
      notice(`This permanently deletes ${plural(person.active_events + person.superseded_events, "event")}, ${plural(person.summaries, "summary", "summaries")} and all their embeddings${person.display_name ? ` for ${person.display_name}` : ""}. It cannot be undone.`, "warn"),
      field(`Type ${wanted} to confirm`, typed), go, problem);
  }

  async function load() {
    const { total, items } = await get("/api/v1/erasure", { subject_ref: filter.value.trim(), limit: 50 });
    show(history, items.length
      ? [
        table([["Requested"], ["Result"], ["Reason"], ["Handled by"], ["Deleted"], ["Certificate"]], items.map((item) => h("tr", {},
          h("td", { class: "when" }, when(item.requested_at)),
          h("td", {}, item.status === "completed" ? badge("Completed", "good") : badge("Failed, nothing deleted", "bad")),
          h("td", {}, REASONS[item.reason] ?? "–"),
          h("td", {}, item.requested_by),
          h("td", {}, item.certificate ? `${plural(item.certificate.events_deleted, "event")}, ${plural(item.certificate.summaries_deleted, "summary", "summaries")}` : "–"),
          h("td", {}, item.certificate && h("button", { class: "plain", onclick: (event) => busy(event.target, outcome, async () => {
            show(outcome, certificate(await get(`/api/v1/erasure/${item.id}`)));
            outcome.scrollIntoView({ behavior: "smooth" });
          }) }, "View"))))),
        total > items.length && h("p", { class: "muted" }, `Showing the latest ${items.length} of ${total}.`),
      ]
      : empty(filter.value.trim() ? "No erasure was recorded for this client id." : "No erasures yet."));
  }

  show(box, ...page("Erasure and certificates", "Deletes a person completely: every event, embedding, summary and source link, in one step. If any part fails, nothing is deleted."),
    outcome,
    h("div", { class: "columns" },
      h("form", { class: "panel", onsubmit: (event) => { event.preventDefault(); busy(preview, plan, look); } },
        h("h2", {}, "Erase a person"),
        field("Person", who), list,
        field("Handled by", by, "Kept permanently. Enter a team or role, not the person being erased."),
        field("Reason", reason), preview, plan),
      h("section", { class: "panel" },
        h("h2", {}, "What erasure does not reach"),
        h("ul", {},
          h("li", {}, "Backups or exports you made of the database."),
          h("li", {}, "Copies in other systems, such as your chat tool or CRM."),
          h("li", {}, "Mentions of this person in someone else’s memories."),
          h("li", {}, "The audit log. It keeps random ids, categories and times, but no memory text or client id.")))),
    h("section", { class: "panel" },
      h("h2", {}, "Past erasures"),
      h("p", { class: "muted" }, "Certificates do not say who was erased. If you know the client id, you can check whether that person was."),
      h("form", { class: "row", onsubmit: (event) => { event.preventDefault(); busy(find, history, load); } }, h("div", {}, filter), find),
      history));
  await Promise.all([busy(find, history, load), ref ? busy(preview, plan, look) : null]);
}

async function proveEmpty(ref) {
  try {
    const { results } = await post("/api/v1/recall", { subject_ref: ref, query: "What do you know about this person?", limit: 50 });
    return results.length
      ? notice(`Recall still returns ${plural(results.length, "memory", "memories")} for ${ref}. Something saved new data after the erasure.`, "bad")
      : notice(`Checked: recall returns no memories for ${ref}.`, "good");
  } catch (error) {
    if (error.status !== 404) throw error;
    return notice(`Checked: recall finds nothing for ${ref}. The service answered: “${error.message}”`, "good");
  }
}

function certificate(erasure) {
  const c = erasure.certificate;
  const row = (name, value) => [h("dt", {}, name), h("dd", {}, value)];
  return h("section", { class: "panel certificate" },
    h("div", { class: "spread" }, h("h2", {}, "Deletion Certificate"),
      c.hash_matches ? badge("Matches its hash", "good") : badge("Does not match its hash: it was changed", "bad")),
    h("p", {}, "The memory service permanently deleted everything it held about one person."),
    h("dl", { class: "facts" },
      row("Issued", h("code", {}, c.issued_at)),
      row("Events deleted", c.events_deleted),
      row("Embeddings deleted", c.embeddings_deleted),
      row("Summaries deleted", c.summaries_deleted),
      row("Reason", REASONS[erasure.reason] ?? "–"),
      row("Handled by", erasure.requested_by),
      row("Certificate", h("code", {}, c.id)),
      row("Request", h("code", {}, erasure.id)),
      row("Person’s fingerprint", h("code", {}, c.subject_fingerprint)),
      row("SHA-256 of this certificate", h("code", {}, c.content_hash))),
    h("p", { class: "small muted" }, "The fingerprint is a keyed hash. It can confirm a client id you already know, but does not reveal one."),
    h("div", { class: "row no-print" },
      h("button", { onclick: () => download(c) }, "Download JSON"),
      h("button", { class: "plain", onclick: () => print() }, "Print or save as PDF")));
}

function download(certificate) {
  const url = URL.createObjectURL(new Blob([`${JSON.stringify(certificate, null, 2)}\n`], { type: "application/json" }));
  h("a", { href: url, download: `deletion-certificate-${certificate.id}.json` }).click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
