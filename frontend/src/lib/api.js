/* The bridge to the Techfiesta backend (Django, /api/*). Turned on by VITE_API=1; without it the site keeps
   working on its built-in data and the in-browser preview accounts, so a deploy with no backend never breaks.
   Sessions are cookies. Every write sends the CSRF token Django sets on GET /api/auth/me. */
export const API_ON = import.meta.env.VITE_API === "1";
const BASE = (import.meta.env.VITE_API_BASE || "") + "/api";

const csrf = () => document.cookie.split("; ").find((c) => c.startsWith("csrftoken="))?.slice(10) || "";

/* always resolves to { ok, status, data, error, field, errors } — never throws */
export async function api(path, { method = "GET", body, form } = {}) {
  const headers = { Accept: "application/json" };
  if (method !== "GET") {
    // no CSRF cookie yet (first visit, or it was cleared): GET /auth/me makes Django set one
    if (!csrf() && path !== "/auth/me") { try { await fetch(BASE + "/auth/me", { credentials: "include", headers: { Accept: "application/json" } }); } catch { /* the request below reports the outage */ } }
    headers["X-CSRFToken"] = csrf();
  }
  if (body !== undefined) headers["Content-Type"] = "application/json";
  let res;
  try {
    res = await fetch(BASE + path, { method, headers, credentials: "include", body: form || (body !== undefined ? JSON.stringify(body) : undefined) });
  } catch {
    return { ok: false, status: 0, error: "Can’t reach the server. Check your connection and try again.", errors: {} };
  }
  let data = {};
  let parsed = true;
  try { data = await res.json(); } catch { parsed = false; }
  if (res.ok && (!parsed || data === null || typeof data !== "object")) return { ok: false, status: res.status, error: "Unexpected response from the server.", errors: {} };
  if (!parsed) data = {};
  if (res.ok && data.ok !== false) return { ok: true, status: res.status, data };
  const errors = data.errors || {};
  const field = data.field || Object.keys(errors)[0] || null;
  const error = data.error || (field && errors[field]) || data.message || (res.status === 429 ? "Too many tries. Wait a minute and try again." : "Something went wrong. Please try again.");
  return { ok: false, status: res.status, data, error, field, errors, code: data.code };
}

/* tiny cached GET for public data shared across pages */
const cache = new Map();
export function getOnce(path) {
  if (!cache.has(path)) cache.set(path, api(path).then((r) => { if (!r.ok) cache.delete(path); return r; }));
  return cache.get(path);
}
