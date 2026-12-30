import { get } from "./api.js";
import { notice, show } from "./dom.js";
import agent from "./agent.js";
import audit from "./audit.js";
import erasure from "./erasure.js";
import people from "./people.js";
import policies from "./policies.js";
import recall from "./recall.js";

const SCREENS = { people, recall, erasure, policies, audit, agent };
const screen = document.getElementById("screen");

/* Addresses look like #/recall/client-020. The part after # is never sent to the server. */
async function open() {
  const [, name, ...rest] = location.hash.split("/");
  const current = name in SCREENS ? name : "people";
  for (const link of document.querySelectorAll("nav a")) {
    if (link.getAttribute("href") === `#/${current}`) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  // Each visit draws into its own box, so a slow answer for the last page cannot appear in this one.
  const box = document.createElement("div");
  box.className = "print-area";
  show(screen, box);
  try {
    await SCREENS[current](box, rest.map(decodeURIComponent).join("/"));
  } catch (error) {
    box.append(notice(error.message, "bad"));
  }
}

async function checkHealth() {
  const label = document.getElementById("health");
  try {
    const health = await get("/health");
    label.textContent = health.status === "ok" ? "● Service and database are working" : "▲ The database is not reachable";
  } catch (error) {
    label.textContent = `▲ ${error.message}`;
  }
}

addEventListener("hashchange", () => {
  open();
  screen.focus();
  scrollTo(0, 0);
});
open();
checkHealth();
setInterval(checkHealth, 30_000);
