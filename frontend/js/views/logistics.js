import { api } from "../api.js";
import { h, field, select, table, pageHead, empty, loading, badge, trackLink, fmtDate, toast, errorMessage, openDialog, action, statusBadge } from "../ui.js";
import { DISPATCH_KIND, DISPATCH_STATUS, ROLE, facilityName } from "../labels.js";

export async function render({ user }) {
  const facilities = await api("GET", "/facilities");
  const byId = Object.fromEntries(facilities.map((f) => [f.id, f]));
  const fixed = user.role === "sorter" ? user.facility_id : null;
  let current = fixed || (user.facility_id && byId[user.facility_id] ? user.facility_id : (facilities.find((f) => f.type === "terminal") || facilities[0])?.id);
  if (!current) return empty("Tinkle dar nėra objektų.");
  if (!fixed && !(user.facility_id && byId[user.facility_id])) {
    // open on the facility where something is actually waiting
    const totals = await Promise.all(facilities.map((f) => api("GET", `/facilities/${f.id}/waiting`).then((w) => [f.id, w.total]).catch(() => [f.id, 0])));
    const best = totals.sort((a, b) => b[1] - a[1])[0];
    if (best && best[1] > 0) current = best[0];
  }
  const canSeeSorting = ["sorter", "operator", "admin"].includes(user.role);
  const box = h("div", { class: "stack" });
  const title = h("h1", {}, "");

  async function load() {
    const f = byId[current];
    title.textContent = fixed ? `Mano centras: ${facilityName(f.name)}` : "Paketai";
    box.replaceChildren(loading());
    try {
      const [waiting, dispatches, events] = await Promise.all([
        api("GET", `/facilities/${current}/waiting`),
        api("GET", "/dispatches", { query: { facility_id: fixed ? undefined : current, limit: 30 } }),
        canSeeSorting ? api("GET", "/sorting-events", { query: { facility_id: fixed ? undefined : current, limit: 15 } }) : Promise.resolve(null),
      ]);
      box.replaceChildren(waitingCard(waiting), dispatchCard(dispatches), events ? eventsCard(events) : null);
    } catch (e) { box.replaceChildren(h("div", { class: "notice bad" }, errorMessage(e))); }
  }

  function waitingCard(w) {
    const card = h("div", { class: "card" }, h("div", { class: "card-head" }, h("h2", {}, `Laukia čia (${w.total})`)));
    if (!w.groups.length) { card.append(h("p", { class: "muted" }, "Šiame objekte šiuo metu nėra siuntų, kurias reikėtų išvežti.")); return card; }
    card.append(h("p", { class: "muted small" }, "Siuntos sugrupuotos pagal kitą sustojimą. Vienas mygtukas sudaro vieną paketą."),
      h("div", { class: "stack" }, w.groups.map((g) => {
        const btn = h("button", { class: "btn go small" }, `Išsiųsti į ${facilityName(g.next_stop.name)}`);
        btn.addEventListener("click", action(btn, async () => {
          const d = await api("POST", "/dispatches", { body: { from_facility_id: current, to_facility_id: g.next_stop.id, tracking_numbers: g.tracking_numbers } });
          toast(`Paketas sudarytas: ${d.tracking_numbers.length} siunt.${d.rerouted.length ? ` Perplanuota: ${d.rerouted.length}` : ""}`);
          await load();
        }));
        return h("div", { class: "row between", style: "border-top:1px solid var(--line-2);padding-top:.8rem" },
          h("div", {}, h("strong", {}, `→ ${facilityName(g.next_stop.name)}`), " ", g.next_stop_open ? null : badge(["Uždarytas, maršrutas bus perplanuotas", "bad"]),
            h("div", { class: "chips", style: "margin-top:.4rem" }, g.tracking_numbers.map((t) => h("span", { class: "chip" }, trackLink(t))))),
          h("div", { class: "row" }, h("span", { class: "muted" }, `${g.count} siunt.`), btn));
      })));
    return card;
  }

  function receiveDialog(r) {
    openDialog({ title: "Paketas priimtas", body: table([
      { label: "Siunta", render: (p) => trackLink(p.tracking_number) },
      { label: "Statusas", render: (p) => statusBadge(p.status) },
      { label: "Kitas sustojimas", render: (p) => [p.next_stop ? facilityName(p.next_stop.name) : "–", p.rerouted ? " (perplanuota)" : "", p.note ? h("div", { class: "muted small" }, p.note) : null] },
    ], r.parcels), actions: [{ label: "Gerai" }] });
  }

  function dispatchCard(rows) {
    return h("div", { class: "card" }, h("h2", {}, "Paketai, einantys per šį objektą"),
      table([
        { label: "Sudarytas", render: (d) => fmtDate(d.created_at), nowrap: true },
        { label: "Kryptis", render: (d) => `${facilityName(d.from_facility.name)} → ${facilityName(d.to_facility.name)}` },
        { label: "Tipas", render: (d) => DISPATCH_KIND[d.kind] },
        { label: "Siuntos", render: (d) => h("div", { class: "chips" }, d.tracking_numbers.map((t) => h("span", { class: "chip" }, trackLink(t)))) },
        { label: "Būsena", render: (d) => badge(DISPATCH_STATUS[d.status]) },
        { label: "", right: true, render: (d) => {
          if (d.status !== "in_transit" || d.to_facility.id !== current) return null;
          const b = h("button", { class: "btn small" }, "Priimti");
          b.addEventListener("click", action(b, async () => { receiveDialog(await api("POST", `/dispatches/${d.id}/receive`)); await load(); }));
          return b;
        } },
      ], rows, { emptyText: "Paketų nėra." }));
  }

  function eventsCard(rows) {
    return h("div", { class: "card" }, h("h2", {}, "Paskutiniai rūšiavimai"),
      table([
        { label: "Laikas", render: (e) => fmtDate(e.at), nowrap: true },
        { label: "Siunta", render: (e) => trackLink(e.tracking_number) },
        { label: "Kitas sustojimas", render: (e) => e.next_stop ? facilityName(e.next_stop.name) : badge(["Maršruto nėra, siunta laikoma", "bad"]) },
        { label: "", render: (e) => e.rerouted ? badge(["perplanuota", "warn"]) : null },
      ], rows, { emptyText: "Rūšiavimo įvykių dar nėra." }));
  }

  const picker = fixed ? null : select(facilities.map((f) => [f.id, `${facilityName(f.name)} (${f.city})`]), current, { onchange: (e) => { current = e.target.value; load(); } });
  const root = h("div", {}, h("div", { class: "page-head" }, h("div", {}, title,
    h("p", {}, fixed ? "Čia atvyksta ir iš čia išvyksta jūsų centro siuntos." : "Pasirinkite objektą, kuriame esate. Matysite jame laukiančias siuntas ir paketus.")),
    picker ? h("div", { style: "min-width:260px" }, field("Objektas", picker)) : null), box);
  await load();
  return root;
}
