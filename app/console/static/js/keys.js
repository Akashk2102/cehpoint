import { get, post } from "./api.js";
import { badge, busy, empty, field, h, notice, page, show, table, when } from "./dom.js";

const STATES = { active: ["Active", "good"], expired: ["Expired", "warn"], revoked: ["Revoked", "bad"] };

export default async function keys(box) {
  const name = h("input", { type: "text", required: true, maxlength: 60, pattern: "[A-Za-z0-9][A-Za-z0-9 ._\\-]*", placeholder: "For example billing-bot", title: "Letters, digits, spaces, dots, dashes and underscores" });
  const days = h("input", { type: "number", min: 1, max: 3650, placeholder: "Never" });
  const create = h("button", { type: "submit" }, "Create key");
  const created = h("div", { "aria-live": "polite" });
  const pasted = h("input", { type: "password", required: true, maxlength: 200, autocomplete: "off", placeholder: "amk_…" });
  const test = h("button", { type: "submit" }, "Test key");
  const verdict = h("div", { "aria-live": "polite" });
  const list = h("div");

  async function load() {
    const all = await get("/api/v1/admin/api-keys");
    show(list, all.length
      ? table([["Agent"], ["Key starts with"], ["State"], ["Change"], ["Last used"], ["Expires"], ["Created"]], all.map(row))
      : empty("No keys yet."));
  }

  function row(key) {
    const action = h("td", { class: "when" });
    const problem = h("div");
    const ask = h("button", { class: "plain", onclick: () => show(action, sure, " ", cancel, problem) }, "Revoke");
    const sure = h("button", { class: "danger", onclick: () => busy(sure, problem, async () => {
      await post(`/api/v1/admin/api-keys/${key.id}/revoke`);
      await load();
    }) }, "Revoke for good");
    const cancel = h("button", { class: "plain", onclick: () => show(action, ask) }, "Keep");
    show(action, key.state === "revoked" ? "–" : ask);
    return h("tr", {},
      h("td", {}, key.agent_name),
      h("td", { class: "when" }, h("code", {}, key.key_prefix)),
      h("td", {}, badge(...STATES[key.state])),
      action,
      h("td", { class: "when" }, key.last_used_at ? when(key.last_used_at) : "Never"),
      h("td", { class: "when" }, key.expires_at ? when(key.expires_at) : "Never"),
      h("td", { class: "when" }, when(key.created_at)));
  }

  async function make() {
    const key = await post("/api/v1/admin/api-keys", { agent_name: name.value, ...(days.value && { expires_in_days: Number(days.value) }) });
    name.value = "";
    days.value = "";
    const secret = h("code", { class: "secret" }, key.api_key);
    const copied = h("span", { class: "muted small", role: "status" });
    show(created,
      notice(`Key for ${key.agent_name}. Copy it now: it is shown only this once.`, "warn"),
      h("p", {}, secret),
      h("div", { class: "row middle" },
        h("button", { type: "button", onclick: async () => {
          try {
            await navigator.clipboard.writeText(key.api_key);
            copied.textContent = "Copied.";
          } catch {
            getSelection().selectAllChildren(secret);
            copied.textContent = "The browser did not allow copying. The key is selected, so press Ctrl+C or Cmd+C.";
          }
        } }, "Copy key"),
        h("button", { type: "button", class: "plain", onclick: () => show(created) }, "I have saved it"), copied));
    await load();
  }

  async function check() {
    const result = await post("/api/v1/admin/api-keys/test", { api_key: pasted.value.trim() });
    pasted.value = "";
    show(verdict, notice(result.message, result.works ? "good" : "bad"));
  }

  show(box, ...page("Agent API keys", "Each agent needs its own key to save, recall or erase memories. Its name then appears in the audit log beside everything it did."),
    h("div", { class: "columns" },
      h("form", { class: "panel", onsubmit: (event) => { event.preventDefault(); busy(create, created, make); } },
        h("h2", {}, "Create a key"),
        field("Agent name", name, "Use the name of the agent, not of a person."),
        field("Expires after (days)", days, "Leave empty for a key that does not expire."),
        create, created),
      h("form", { class: "panel", onsubmit: (event) => { event.preventDefault(); busy(test, verdict, check); } },
        h("h2", {}, "Test a key"),
        field("API key", pasted, "Checks whether the key works. It is not stored."),
        test, verdict)),
    h("section", { class: "panel" }, h("h2", {}, "All keys"),
      h("p", { class: "muted" }, "Revoking works at once and cannot be undone. A key can do everything an agent needs, including erasing people and changing retention rules, so share it with care."),
      list));
  await load();
}
