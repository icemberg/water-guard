// All requests to the server. Each failure becomes one clear sentence.

export class RequestProblem extends Error {}

async function request(path, options = {}, limitMs = 60_000) {
  let response;
  try {
    response = await fetch(path, { ...options, signal: AbortSignal.timeout(limitMs) });
  } catch (error) {
    throw new RequestProblem(error.name === "TimeoutError"
      ? "The check took too long and has no result."
      : "The server does not answer. Check your connection.");
  }
  let body = null;
  try {
    body = await response.json();
  } catch { /* the next lines report it */ }
  if (!response.ok || body === null) {
    throw new RequestProblem(body?.error ?? "The server gave an answer that this page cannot read.");
  }
  return body;
}

export const getAreas = () => request("/api/areas");

export const getArea = (id) => request(`/api/areas/${encodeURIComponent(id)}`);

export const getConnections = (id, pipe) => request(`/api/areas/${encodeURIComponent(id)}/pipes/${pipe}/connections`);

export const getSetup = () => request("/api/setup");

export const ask = (question, conversation) => request("/api/ask", {
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify({ question, conversation }),
}, 180_000);

export function getEvidence(pipes, limitM) {
  const query = new URLSearchParams({ limit_m: String(limitM) });
  pipes.forEach((pipe) => query.append("pipe", pipe));
  return request(`/api/evidence?${query}`, {}, 180_000);
}
