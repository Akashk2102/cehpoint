export class ApiError extends Error {
  constructor(message, status) {
    super(message);
    this.status = status;
  }
}

/* These still say what is wrong when they answer 503. */
const STATUS_PAGES = ["/health", "/api/v1/system"];

function readable(detail) {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((problem) => `${problem.loc.filter((part) => part !== "body").join(" ")}: ${problem.msg}`)
      .join(". ");
  }
  return "The service could not complete this request. Its log has the details.";
}

async function send(method, path, body) {
  let response;
  try {
    response = await fetch(path, {
      method,
      headers: body ? { "Content-Type": "application/json" } : {},
      body: body ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw new ApiError("The service did not answer. Check that it is running.", 0);
  }
  const answer = await response.json().catch(() => null);
  if (response.status === 401 && path !== "/api/v1/admin/session") {
    // The session has ended. Loading the page again shows the sign-in form.
    location.reload();
  }
  if (!response.ok && !(STATUS_PAGES.includes(path) && answer && response.status === 503)) {
    throw new ApiError(readable(answer?.detail), response.status);
  }
  return answer;
}

export const get = (path, params = {}) => {
  const given = Object.entries(params).filter(([, value]) => value !== "" && value !== null && value !== undefined);
  const query = new URLSearchParams(given).toString();
  return send("GET", query ? `${path}?${query}` : path);
};
export const post = (path, body) => send("POST", path, body);
export const remove = (path) => send("DELETE", path);
export const patch = (path, body) => send("PATCH", path, body);

/* The person with exactly this id, or null. */
export async function findPerson(ref) {
  for (let offset = 0; ; offset += 500) {
    const { items, total } = await get("/api/v1/subjects", { search: ref, limit: 500, offset });
    const person = items.find((item) => item.subject_ref === ref);
    if (person || offset + 500 >= total) return person ?? null;
  }
}
