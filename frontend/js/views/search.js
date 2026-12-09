import { api } from "../api.js";
import { h, field, pageHead, table, empty, statusBadge, trackLink, errorMessage, badge, loading } from "../ui.js";
import { facilityName } from "../labels.js";

export async function render({ user }) {
  const q = h("input", { type: "search", placeholder: "Numeris, gavėjas, adresas, miestas…", "aria-label": "Paieška", autocomplete: "off", minlength: 2 });
  const out = h("div", { class: "stack" });
  let timer, seq = 0;

  async function run() {
    const text = q.value.trim();
    if (text.length < 2) { out.replaceChildren(h("p", { class: "muted" }, "Įveskite bent 2 simbolius. Paieška toleruoja klaidas ir lietuviškų raidžių nebuvimą (pvz., „siauliai“ randa „Šiauliai“).")); return; }
    const my = ++seq;
    out.replaceChildren(loading("Ieškoma…"));
    try {
      const r = await api("GET", "/search", { query: { q: text } });
      if (my !== seq) return;
      out.replaceChildren(
        h("section", {}, h("h2", { style: "margin-bottom:.6rem" }, `Siuntos (${r.parcels.total})`),
          table([
            { label: "Numeris", render: (p) => trackLink(p.tracking_number), nowrap: true },
            { label: "Gavėjas", render: (p) => [p.recipient_name, h("div", { class: "muted small" }, p.recipient_address)] },
            { label: "Maršrutas", render: (p) => `${facilityName(p.origin)} → ${facilityName(p.destination)}` },
            { label: "Statusas", render: (p) => statusBadge(p.status) },
          ], r.parcels.hits, { emptyText: user.role === "client" ? "Tarp jūsų siuntų nieko nerasta." : "Siuntų nerasta." })),
        h("section", {}, h("h2", { style: "margin-bottom:.6rem" }, `Paštomatai (${r.lockers.total})`),
          table([
            { label: "Miestas", render: (l) => l.city }, { label: "Adresas", render: (l) => l.address },
            { label: "Terminalas", render: (l) => l.terminal_name ? facilityName(l.terminal_name) : "–" },
            ...(user.role === "client" ? [] : [{ label: "Tipas", render: (l) => badge([l.public ? "Viešas" : "Techninis", l.public ? "go" : ""]) }]),
          ], r.lockers.hits, { emptyText: "Paštomatų nerasta." })),
        h("section", {}, h("h2", { style: "margin-bottom:.6rem" }, `Terminalai (${r.terminals.total})`),
          table([
            { label: "Pavadinimas", render: (f) => facilityName(f.name) }, { label: "Miestas", render: (f) => f.city },
            { label: "Adresas", render: (f) => f.address },
            { label: "Būsena", render: (f) => badge([f.status === "open" ? "Veikia" : "Uždarytas", f.status === "open" ? "go" : "bad"]) },
          ], r.terminals.hits, { emptyText: "Terminalų nerasta." })));
    } catch (e) {
      if (my !== seq) return;
      out.replaceChildren(h("div", { class: "notice bad" }, e.status === 503 ? "Paieškos paslauga (Elasticsearch) šiuo metu neveikia." : errorMessage(e)));
    }
  }
  q.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(run, 300); });
  const root = h("div", {}, pageHead("Paieška", "Siuntos, paštomatai ir terminalai vienoje vietoje."),
    h("form", { style: "max-width:560px;margin-bottom:1.2rem", onsubmit: (e) => { e.preventDefault(); clearTimeout(timer); run(); } }, field("Ko ieškote?", q)), out);
  run();
  return root;
}
