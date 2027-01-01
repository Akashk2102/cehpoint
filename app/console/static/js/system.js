import { get } from "./api.js";
import { badge, busy, empty, h, notice, page, plural, show, table, when, words } from "./dom.js";

const RUNS = { completed: ["Completed", "good"], running: ["Running", "info"], failed: ["Failed", "bad"] };
const SCHEDULE = {
  on_time: ["On time", "good"],
  late: ["Late", "bad"],
  not_seen: ["No run yet", "warn"],
};

const facts = (...rows) => h("dl", { class: "facts" }, rows.flatMap(([name, value]) => [h("dt", {}, name), h("dd", {}, value)]));
const card = (title, state, ...content) => h("section", { class: "panel" }, h("div", { class: "spread" }, h("h2", {}, title), badge(...state)), content);
const time = (ms) => (ms === null ? "–" : ms < 1000 ? `${Math.max(1, Math.round(ms))} ms` : `${(ms / 1000).toFixed(1)} s`);

export default async function system(box) {
  const content = h("div");
  const refresh = h("button", { class: "plain", onclick: () => busy(refresh, content, load) }, "Check again");

  async function load() {
    const state = await get("/api/v1/system");
    const { database: db, embedding, scheduler, stored, api_keys: keys, rate_limits: limits } = state;
    const reachable = db.status === "ok";
    show(content,
      !reachable && notice("The database cannot be reached. Saving, recall and erasure do not work until it is back.", "bad"),
      reachable && !db.schema_up_to_date && notice(`The database tables are at version ${db.schema_version}, but this service needs ${db.expected_schema_version}. Run the database migration.`, "bad"),
      h("div", { class: "columns" },
        card("Database", reachable ? ["Working", "good"] : ["Not reachable", "bad"],
          facts(["pgvector", db.pgvector_version ?? "–"],
            ["Table version", `${db.schema_version ?? "unknown"} (needs ${db.expected_schema_version})`],
            ...(stored ? [["Stored", `${plural(stored.people, "person", "people")}, ${plural(stored.events, "event")}, ${plural(stored.summaries, "summary", "summaries")}`]] : []))),
        card("Embedding model", embedding.ready ? ["Ready", "good"] : ["Not answering", "bad"],
          facts(["Model", h("code", {}, embedding.model)], ["Size", `${embedding.dimensions} numbers per memory`], ["Runs on", "This computer’s processor"])),
        scheduler && card("Job scheduler", SCHEDULE[scheduler.state],
          facts(["Runs every", plural(scheduler.interval_hours, "hour")], ["Last automatic run", scheduler.last_run_at ? when(scheduler.last_run_at) : "None so far"]),
          scheduler.state !== "on_time" && h("p", { class: "small muted" }, "If this does not change, check that the scheduler is running. Jobs can also be run by hand.")),
        keys && card("Agent API keys", keys.active ? [`${keys.active} active`, "good"] : ["None active", "warn"],
          facts(["Expired", keys.expired], ["Revoked", keys.revoked],
            ["Limits", `${limits.writes_per_minute} saves and ${limits.recalls_per_minute} recalls a minute for each key`]),
          h("a", { href: "#/keys" }, "Manage keys"))),
      h("section", { class: "panel" }, h("h2", {}, "Recent job runs"),
        state.recent_jobs.length
          ? table([["Started"], ["Job"], ["Result"], ["Took", "number"], ["Started by"], ["What it did"]], state.recent_jobs.map((run) => h("tr", {},
            h("td", { class: "when" }, when(run.started_at)),
            h("td", {}, words(run.job_name)),
            h("td", {}, badge(...RUNS[run.status])),
            h("td", { class: "number" }, time(run.duration_ms)),
            h("td", {}, run.actor),
            h("td", { class: "small" }, run.error
              ? `${run.error}. The service log has the details.`
              : Object.entries(run.counts).map(([name, count]) => `${words(name)}: ${count.toLocaleString()}`).join(" · ") || "–"))))
          : empty(reachable ? "No job has run yet." : "Not available while the database cannot be reached.")),
      h("p", { class: "small muted" }, `Service version ${state.version}, checked ${when(state.checked_at)}.`));
  }

  show(box, h("div", { class: "spread" }, h("div", {}, ...page("System health", "Whether every part is working, and what the maintenance jobs did.")), refresh), content);
  await busy(refresh, content, load);
}
