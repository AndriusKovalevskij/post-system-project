// All server calls go through here. The token is added automatically and a 401 logs you out.
const KEY = "post_token";
let onUnauthorized = () => {};
export const setUnauthorizedHandler = (fn) => { onUnauthorized = fn; };

export const token = {
  get() { try { return localStorage.getItem(KEY); } catch { return null; } },
  set(v) { try { localStorage.setItem(KEY, v); } catch { /* private mode */ } },
  clear() { try { localStorage.removeItem(KEY); } catch { /* ignore */ } },
  expiresAt() {  // JWT "exp" in ms, or null
    const t = this.get();
    try { return JSON.parse(atob(t.split(".")[1].replace(/-/g, "+").replace(/_/g, "/"))).exp * 1000; }
    catch { return null; }
  },
};

export class ApiError extends Error {
  constructor(status, message, detail) { super(message); this.status = status; this.detail = detail; }
}

function explain(status, data) {
  const d = data && data.detail !== undefined ? data.detail : data;
  if (typeof d === "string") return d;
  if (Array.isArray(d)) {  // FastAPI validation errors
    return d.map((e) => `${(e.loc || []).filter((x) => x !== "body").join(".")}: ${e.msg}`).join("; ");
  }
  if (d && typeof d === "object") {  // e.g. dispatch problems
    const extra = Array.isArray(d.problems)
      ? " " + d.problems.map((p) => (typeof p === "string" ? p : JSON.stringify(p))).join("; ") : "";
    return (d.message || JSON.stringify(d)) + extra;
  }
  return `Klaida ${status}`;
}

/** api("GET", "/parcels", {query: {status: "created"}}) -> parsed JSON (or null for 204). */
export async function api(method, path, { body, query, auth = true } = {}) {
  let url = path;
  if (query) {
    const qs = new URLSearchParams();
    for (const [k, v] of Object.entries(query)) if (v !== undefined && v !== null && v !== "") qs.set(k, v);
    const s = qs.toString();
    if (s) url += (path.includes("?") ? "&" : "?") + s;
  }
  const headers = {};
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const t = token.get();
  if (auth && t) headers.Authorization = `Bearer ${t}`;
  let res;
  try {
    res = await fetch(url, { method, headers, body: body !== undefined ? JSON.stringify(body) : undefined });
  } catch {
    throw new ApiError(0, "Nepavyko pasiekti serverio. Ar veikia uvicorn?");
  }
  if (res.status === 204) return null;
  let data = null;
  try { data = await res.json(); } catch { /* not json */ }
  if (res.ok) return data;
  if (res.status === 401 && auth && t) { onUnauthorized(); }
  if (res.status === 429) {
    const wait = res.headers.get("Retry-After");
    throw new ApiError(429, `Per daug užklausų${wait ? `, bandykite po ${wait} s.` : "."}`, data);
  }
  throw new ApiError(res.status, explain(res.status, data), data);
}
