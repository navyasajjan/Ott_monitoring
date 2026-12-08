// Fetch helpers for poc/backend/api (FastAPI).
/** Sent with every change: the server refuses changes without it, so another site cannot make them (D-84). */
export const WRITE_HEADERS = { "Content-Type": "application/json", "X-Monitor-Request": "1" };
export async function getJSON<T>(url: string): Promise<T> {
  const r = await fetch(url);
  if (!r.ok) throw new Error(`${url}: ${r.status}`);
  return r.json() as Promise<T>;
}

export async function postJSON<T>(url: string, body?: unknown): Promise<T> {
  const r = await fetch(url, {
    method: "POST",
    headers: WRITE_HEADERS,
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!r.ok) throw new Error(`${url}: ${r.status}`);
  return r.json() as Promise<T>;
}

/** POST/PUT that reports the API's own refusal reason ("monitor is paused: no new run"). */
export async function sendJSON<T>(method: "POST" | "PUT" | "DELETE", url: string, body?: unknown): Promise<T> {
  const r = await fetch(url, { method, headers: WRITE_HEADERS, body: body === undefined ? undefined : JSON.stringify(body) });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) {
    const d = (j as { detail?: unknown }).detail;
    throw new Error(typeof d === "string" ? d : Array.isArray(d) ? String(d[0]?.msg ?? "not valid").replace(/^Value error, /, "") : `refused (${r.status})`);
  }
  return j as T;
}
