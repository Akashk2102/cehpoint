import { post } from "./api.js";
import { badge, busy, empty, field, h, page, plural, show, words } from "./dom.js";
import { memoryCard } from "./memory-card.js";

/* Sessions 1 to 3 of a customer whose facts change. */
const SUGGESTIONS = [
  "I prefer to speak in English. My phone number is +91 00000 11111.",
  "The price you quoted me is Rs 52,000.",
  "From now on, please speak to me in Hindi instead of English.",
  "My phone number has changed to +91 00000 22222.",
  "Which language do I prefer, and what is my phone number?",
];

export default async function agent(box, ref) {
  let session = 1;
  const visit = Date.now().toString(36);
  const who = h("input", { type: "text", required: true, maxlength: 160, value: ref || "demo-client" });
  const text = h("input", { type: "text", required: true, maxlength: 2000, autocomplete: "off", placeholder: "Write as the customer" });
  const send = h("button", { type: "submit" }, "Send");
  const problem = h("div");
  const log = h("div", { class: "chat", role: "log", "aria-label": "Conversation" }, h("p", { class: "divider" }, "Session 1"));
  const activity = h("div", {}, empty("Send a message to see what is saved and recalled."));

  const add = (kind, content) => {
    log.append(h("div", { class: kind }, content));
    log.scrollTop = log.scrollHeight;
  };

  async function exchange() {
    const message = text.value.trim();
    if (!message) return;
    show(problem);
    add("bubble customer", message);
    const answer = await post("/api/v1/agent/chat", { subject_ref: who.value, session_id: `${who.value}-${visit}-${session}`, message });
    text.value = "";
    add("bubble agent", answer.reply);
    show(activity,
      h("h2", {}, "Saved"),
      answer.saved.length
        ? answer.saved.map(({ content, fact_key: key, result }) => h("div", { class: "memory" },
          h("p", {}, content),
          badge(key ? words(key) : "Conversation", "info"),
          result.superseded_event_ids.length > 0 && badge(`Replaces ${plural(result.superseded_event_ids.length, "older fact")}`, "warn")))
        : h("p", { class: "muted" }, "Nothing. Questions are not saved as memories."),
      h("h2", {}, "Recalled"),
      answer.recalled.length
        ? answer.recalled.map((memory, index) => memoryCard(memory, answer.weights, index + 1))
        : h("p", { class: "muted" }, "Nothing is stored about this customer yet."),
      h("p", { class: "small muted" }, `Answer written by: ${answer.written_by === "rules" ? "built-in rules" : answer.written_by}`));
  }
  const submit = async () => {
    await busy(send, problem, exchange);
    text.focus();
  };

  show(box, ...page("Sample agent chat", "A small support agent that remembers through the Python SDK. It recognises common facts, such as a language, phone number, city or quote, with built-in rules. It answers in English."),
    h("div", { class: "columns" },
      h("section", { class: "panel" },
        field("Customer", who, "Memories are stored under this id and stay until they expire or are erased."),
        h("div", { class: "row middle" }, h("button", { type: "button", class: "plain", onclick: () => {
          session += 1;
          add("divider", `Session ${session}: the agent starts with an empty chat and relies on stored memories`);
        } }, "Start a new session")),
        log, problem,
        h("form", { class: "row", onsubmit: (event) => { event.preventDefault(); submit(); } }, h("div", { class: "grow" }, text), send),
        h("h3", {}, "Try these in order"),
        h("div", { class: "suggestions" }, SUGGESTIONS.map((suggestion) => h("button", { type: "button", class: "plain suggestion", onclick: () => {
          if (send.disabled) return;
          text.value = suggestion;
          submit();
        } }, suggestion)))),
      h("section", { class: "panel", "aria-live": "polite" }, activity)));
}
