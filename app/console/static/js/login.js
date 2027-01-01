import { post } from "./api.js";
import { busy } from "./dom.js";

const form = document.getElementById("sign-in");
const username = document.getElementById("username");
const password = document.getElementById("password");
const problem = document.getElementById("problem");

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  await busy(form.querySelector("button"), problem, async () => {
    try {
      await post("/api/v1/admin/session", { username: username.value, password: password.value });
    } catch (error) {
      password.value = "";
      password.focus();
      throw error;
    }
    // This form appears at the address that was asked for, so loading it again opens that screen.
    if (location.pathname.endsWith("login.html")) location.replace("./");
    else location.reload();
  });
});
