import { api, token, setUnauthorizedHandler } from "./api.js";
import { h, toast, errorMessage, loading, empty } from "./ui.js";
import { ROLE } from "./labels.js";
import { loginScreen } from "./views/login.js";
import * as parcels from "./views/parcels.js";
import * as track from "./views/track.js";
import * as search from "./views/search.js";
import * as claims from "./views/claims.js";
import * as logistics from "./views/logistics.js";
import * as network from "./views/network.js";
import * as reports from "./views/reports.js";
import * as users from "./views/users.js";

const app = document.getElementById("app");
let user = null;
let sessionTimer = null;

// path pattern -> view. `roles` limits who may open it (the server checks again anyway).
const ROUTES = [
  { path: "/parcels", view: parcels.list },
  { path: "/parcels/new", view: parcels.create, roles: ["client"] },
  { path: "/parcels/:tn", view: parcels.detail },
  { path: "/track", view: track.render },
  { path: "/track/:tn", view: track.render },
  { path: "/search", view: search.render },
  { path: "/claims", view: claims.list, roles: ["client", "courier", "operator", "admin"] },
  { path: "/claims/:id", view: claims.detail, roles: ["client", "courier", "operator", "admin"] },
  { path: "/logistics", view: logistics.render, roles: ["courier", "sorter", "operator", "admin"] },
  { path: "/network", view: network.render, roles: ["operator", "admin"] },
  { path: "/reports", view: reports.render, roles: ["operator", "admin"] },
  { path: "/users", view: users.render, roles: ["admin"] },
];

const NAV = {
  client: [["/parcels", "Mano siuntos"], ["/parcels/new", "Nauja siunta"], ["/claims", "Pretenzijos"], ["/track", "Sekimas"], ["/search", "Paieška"]],
  courier: [["/parcels", "Siuntos"], ["/logistics", "Paketai"], ["/claims", "Pretenzijos"], ["/track", "Sekimas"], ["/search", "Paieška"]],
  sorter: [["/logistics", "Mano centras"], ["/track", "Sekimas"], ["/search", "Paieška"]],
  operator: [["/parcels", "Siuntos"], ["/logistics", "Paketai"], ["/network", "Tinklas"], ["/claims", "Pretenzijos"], ["/reports", "Ataskaitos"], ["/track", "Sekimas"], ["/search", "Paieška"]],
  admin: [["/parcels", "Siuntos"], ["/logistics", "Paketai"], ["/network", "Tinklas"], ["/claims", "Pretenzijos"], ["/reports", "Ataskaitos"], ["/users", "Darbuotojai"], ["/track", "Sekimas"], ["/search", "Paieška"]],
};
const HOME = { client: "/parcels", courier: "/parcels", operator: "/parcels", admin: "/parcels", sorter: "/logistics" };

const currentPath = () => (location.hash.replace(/^#/, "") || "/").split("?")[0];
const currentQuery = () => Object.fromEntries(new URLSearchParams((location.hash.split("?")[1] || "")));
export const go = (path) => { location.hash = "#" + path; };

function match(pattern, path) {
  const a = pattern.split("/"), b = path.split("/");
  if (a.length !== b.length) return null;
  const params = {};
  for (let i = 0; i < a.length; i++) {
    if (a[i].startsWith(":")) params[a[i].slice(1)] = decodeURIComponent(b[i]);
    else if (a[i] !== b[i]) return null;
  }
  return params;
}
function resolve(path) {
  // static paths ("/parcels/new") win over ":tn" because they are listed first
  for (const r of ROUTES) { const params = match(r.path, path); if (params) return { route: r, params }; }
  return null;
}

// ---------- shell ----------
function brandMark() {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 32 32"); svg.setAttribute("width", "30"); svg.setAttribute("height", "30");
  svg.innerHTML = '<path d="M5 22h22" stroke="#1F7A5A" stroke-width="3.2"/><circle cx="9" cy="22" r="3.4" fill="#fff"/><circle cx="23" cy="22" r="3.4" fill="#F0A81B"/><path d="M9 22 16 11l7 11" fill="none" stroke="#fff" stroke-width="1.6" stroke-dasharray="2 2.6"/>';
  return svg;
}

function sessionText() {
  const exp = token.expiresAt();
  if (!exp) return "";
  const min = Math.max(0, Math.round((exp - Date.now()) / 60000));
  return `Sesija baigsis po ${min} min.`;
}

function renderShell() {
  const sessionEl = h("span", { class: "muted small" }, sessionText());
  clearInterval(sessionTimer);
  sessionTimer = setInterval(() => { sessionEl.textContent = sessionText(); }, 30000);
  const exp = token.expiresAt();
  if (exp) setTimeout(() => { if (token.get() && token.expiresAt() === exp) expired(); }, Math.max(exp - Date.now(), 0) + 500);

  const nav = h("nav", { class: "nav", "aria-label": "Pagrindinis" },
    NAV[user.role].map(([path, label]) => h("a", { href: "#" + path, "data-path": path }, label)));
  const main = h("main", { class: "main", id: "main", tabindex: "-1" });
  app.replaceChildren(h("div", { class: "shell" },
    h("aside", { class: "side" },
      h("div", { class: "brand" }, brandMark(), "Pašto sistema"),
      nav,
      h("div", { class: "who" },
        h("div", {}, h("strong", {}, `${user.first_name} ${user.last_name}`), h("span", {}, ROLE[user.role]), h("br"), sessionEl),
        h("button", { class: "btn secondary small", onclick: logout }, "Atsijungti"))),
    main));
  return main;
}

function markNav() {
  const path = currentPath();
  let best = null;
  document.querySelectorAll(".nav a").forEach((a) => {
    const p = a.dataset.path;
    if ((path === p || path.startsWith(p + "/")) && (!best || p.length > best.dataset.path.length)) best = a;
    a.removeAttribute("aria-current");
  });
  best?.setAttribute("aria-current", "page");
}

let navToken = 0;
async function route() {
  const path = currentPath();
  if (!user) return showPublic(path);
  const main = document.getElementById("main");
  if (!main) return;
  if (path === "/" || path === "") return go(HOME[user.role]);
  const hit = resolve(path);
  const my = ++navToken;
  markNav();
  if (!hit) return main.replaceChildren(empty("Tokio puslapio nėra."));
  if (hit.route.roles && !hit.route.roles.includes(user.role)) {
    return main.replaceChildren(empty("Šis puslapis jūsų rolei neprieinamas."));
  }
  main.replaceChildren(loading());
  try {
    const node = await hit.route.view({ user, params: hit.params, query: currentQuery(), go });
    if (my !== navToken) return;  // user clicked something else meanwhile
    main.replaceChildren(node);
    main.focus({ preventScroll: true });
    window.scrollTo(0, 0);
  } catch (e) {
    if (my !== navToken) return;
    main.replaceChildren(h("div", { class: "notice bad" }, errorMessage(e), " ",
      h("button", { class: "btn secondary small", onclick: route }, "Bandyti dar kartą")));
  }
}

// ---------- logged out ----------
async function showPublic(path) {
  clearInterval(sessionTimer);
  if (path.startsWith("/track")) {  // anyone with a tracking number may look it up
    const hit = resolve(path);
    const main = h("main", { class: "main", style: "margin:0 auto" }, loading());
    app.replaceChildren(
      h("div", { class: "public-top" }, h("div", { class: "brand" }, brandMark(), "Pašto sistema"), h("a", { href: "#/login" }, "Prisijungti")),
      main);
    try { main.replaceChildren(await track.render({ user: null, params: hit.params, query: {}, go })); }
    catch (e) { main.replaceChildren(h("div", { class: "notice bad" }, errorMessage(e))); }
    return;
  }
  app.replaceChildren(loginScreen({ onLoggedIn: boot, brandMark }));
}

function expired() {
  token.clear(); user = null;
  toast("Sesija baigėsi. Prisijunkite iš naujo.", "bad");
  showPublic("/login");
}
setUnauthorizedHandler(() => { if (user) expired(); });

async function logout() {
  try { await api("POST", "/auth/logout"); } catch { /* token may already be dead */ }
  token.clear(); user = null;
  location.hash = "#/login";
  showPublic("/login");
}

export async function boot() {
  if (!token.get()) { user = null; return showPublic(currentPath()); }
  try { user = await api("GET", "/auth/me"); }
  catch { token.clear(); user = null; return showPublic(currentPath()); }
  renderShell();
  if (["/login", "/", ""].includes(currentPath())) location.hash = "#" + HOME[user.role];
  route();
}

window.addEventListener("hashchange", () => { if (user) route(); else showPublic(currentPath()); });
boot();
