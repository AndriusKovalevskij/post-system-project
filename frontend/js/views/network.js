import { api } from "../api.js";
import { h, field, select, table, pageHead, empty, loading, badge, toast, errorMessage, openDialog, confirmDialog, action } from "../ui.js";
import { facilityName } from "../labels.js";

export async function render({ user }) {
  let tab = "facilities";
  const box = h("div", {});
  const tabs = h("div", { class: "tabs", role: "tablist" });
  const names = [["facilities", "Terminalai ir centrai"], ["routes", "Maršrutai"], ["lockers", "Paštomatai"]];
  const drawTabs = () => tabs.replaceChildren(...names.map(([k, l]) => h("button", { role: "tab", "aria-selected": String(tab === k), onclick: () => { tab = k; drawTabs(); load(); } }, l)));

  async function load() {
    box.replaceChildren(loading());
    try { box.replaceChildren(await { facilities, routes, lockers }[tab]()); }
    catch (e) { box.replaceChildren(h("div", { class: "notice bad" }, errorMessage(e))); }
  }

  // ---------- facilities
  async function facilities() {
    const rows = await api("GET", "/facilities");
    return h("div", { class: "stack" },
      h("div", { class: "row between" }, h("p", { class: "muted", style: "margin:0" }, "Uždarius objektą, nauji maršrutai jo nebenaudos, o kelyje esančios siuntos bus perplanuotos."),
        h("button", { class: "btn", onclick: () => newFacility() }, "Naujas objektas")),
      table([
        { label: "Pavadinimas", render: (f) => facilityName(f.name) }, { label: "Miestas", render: (f) => f.city }, { label: "Adresas", render: (f) => f.address },
        { label: "Tipas", render: (f) => f.type === "sorting_center" ? "Rūšiavimo centras" : "Terminalas" },
        { label: "Rūšiavimas", render: (f) => `${f.processing_minutes} min.` },
        { label: "Būsena", render: (f) => badge([f.status === "open" ? "Veikia" : "Uždarytas", f.status === "open" ? "go" : "bad"]) },
        { label: "", right: true, render: (f) => {
          const open = f.status === "open";
          const b = h("button", { class: `btn small ${open ? "danger" : "secondary"}` }, open ? "Uždaryti" : "Atidaryti");
          b.addEventListener("click", action(b, async () => {
            if (open && !(await confirmDialog(`Uždaryti „${facilityName(f.name)}“?`, "Uždaryti"))) return;
            await api("PATCH", `/facilities/${f.id}/${open ? "close" : "open"}`); toast(open ? "Objektas uždarytas" : "Objektas atidarytas"); await load();
          }));
          return b;
        } },
      ], rows));
  }
  function newFacility() {
    const f = { name: h("input", { maxlength: 80 }), city: h("input", { maxlength: 60 }), address: h("input", { maxlength: 120 }),
      type: select([["terminal", "Terminalas"], ["sorting_center", "Rūšiavimo centras"]], "terminal"), mins: h("input", { type: "number", min: 0, max: 600, placeholder: "numatytoji" }) };
    openDialog({ title: "Naujas objektas", body: h("div", {}, field("Pavadinimas", f.name), field("Miestas", f.city), field("Adresas", f.address), field("Tipas", f.type), field("Rūšiavimo laikas, min.", f.mins)),
      actions: [{ label: "Atšaukti", kind: "secondary" }, { label: "Sukurti", run: async () => {
        await api("POST", "/facilities", { body: { name: f.name.value.trim(), city: f.city.value.trim(), address: f.address.value.trim(), type: f.type.value, processing_minutes: f.mins.value === "" ? null : Number(f.mins.value) } });
        toast("Objektas sukurtas"); await load(); } }] });
  }

  // ---------- routes
  async function routes() {
    const g = await api("GET", "/network/graph");
    const name = Object.fromEntries(g.nodes.map((n) => [n.id, facilityName(n.name)]));
    return h("div", { class: "stack" },
      h("div", { class: "row between" }, h("p", { class: "muted", style: "margin:0" }, "Tinklas veikia „ratu ir stipinais“: terminalai jungiasi tik su savo rūšiavimo centru."),
        h("button", { class: "btn", onclick: () => newRoute(g.nodes) }, "Naujas maršrutas")),
      table([
        { label: "Iš", render: (e) => name[e.from_id] }, { label: "Į", render: (e) => name[e.to_id] },
        { label: "Atstumas", render: (e) => `${e.distance_km} km`, nowrap: true }, { label: "Kelionė", render: (e) => `${e.travel_minutes} min.`, nowrap: true },
        { label: "Rūšis", render: (e) => e.kind === "trunk" ? "Magistralė" : "Vietinis" },
        { label: "", right: true, render: (e) => {
          const b = h("button", { class: "btn danger small" }, "Šalinti");
          b.addEventListener("click", action(b, async () => {
            if (!(await confirmDialog(`Pašalinti maršrutą ${name[e.from_id]} – ${name[e.to_id]}?`, "Šalinti"))) return;
            await api("DELETE", "/routes", { query: { from_id: e.from_id, to_id: e.to_id } }); toast("Maršrutas pašalintas"); await load();
          }));
          return b;
        } },
      ], g.edges));
  }
  function newRoute(nodes) {
    const opts = nodes.map((n) => [n.id, `${facilityName(n.name)} (${n.city})`]);
    const f = { a: select(opts, opts[0][0]), b: select(opts, opts[1]?.[0] || opts[0][0]), km: h("input", { type: "number", min: 1, step: "0.1" }), min: h("input", { type: "number", min: 1 }) };
    openDialog({ title: "Naujas maršrutas", body: h("div", {}, field("Iš", f.a), field("Į", f.b), field("Atstumas, km", f.km), field("Kelionės laikas, min.", f.min)),
      actions: [{ label: "Atšaukti", kind: "secondary" }, { label: "Sukurti", run: async () => {
        await api("POST", "/routes", { body: { from_id: f.a.value, to_id: f.b.value, distance_km: Number(f.km.value), travel_minutes: Number(f.min.value) } });
        toast("Maršrutas sukurtas"); await load(); } }] });
  }

  // ---------- lockers
  async function lockers() {
    const [rows, facs] = await Promise.all([api("GET", "/lockers"), api("GET", "/facilities")]);
    const term = Object.fromEntries(facs.map((f) => [f.id, facilityName(f.name)]));
    const count = (l, s) => l.compartments.filter((c) => c.size === s).length;
    return h("div", { class: "stack" },
      h("div", { class: "row between" }, h("p", { class: "muted", style: "margin:0" }, "Paštomatą su aktyviomis rezervacijomis ištrinti negalima."),
        h("button", { class: "btn", onclick: () => newLocker(facs.filter((f) => f.type === "terminal")) }, "Naujas paštomatas")),
      table([
        { label: "Miestas", render: (l) => l.city }, { label: "Adresas", render: (l) => l.address }, { label: "Terminalas", render: (l) => term[l.terminal_id] || l.terminal_id },
        { label: "Tipas", render: (l) => badge([l.public ? "Viešas" : "Techninis", l.public ? "go" : ""]) },
        { label: "Langeliai S / M / L", render: (l) => `${count(l, "S")} / ${count(l, "M")} / ${count(l, "L")}`, nowrap: true },
        { label: "", right: true, render: (l) => {
          const del = h("button", { class: "btn danger small" }, "Šalinti");
          del.addEventListener("click", action(del, async () => {
            if (!(await confirmDialog(`Ištrinti paštomatą ${l.city}, ${l.address}?`, "Ištrinti"))) return;
            await api("DELETE", `/lockers/${l.id}`); toast("Paštomatas ištrintas"); await load();
          }));
          return h("div", { class: "row", style: "justify-content:flex-end" }, h("button", { class: "btn secondary small", onclick: () => availability(l) }, "Laisvumas"), del);
        } },
      ], rows, { emptyText: "Paštomatų dar nėra." }));
  }
  async function availability(l) {
    const a = await api("GET", `/lockers/${l.id}/availability`);
    openDialog({ title: `${l.city}, ${l.address}`, body: h("div", {},
      h("p", {}, `Laisvi langeliai: S ${a.free.S || 0}, M ${a.free.M || 0}, L ${a.free.L || 0}`),
      h("div", { class: "avail" }, a.compartments.map((c) => h("div", { class: `cell ${c.state}`, title: c.tracking_number || "" }, `${c.number} ${c.size}`, h("div", { class: "muted" }, { free: "laisvas", reserved: "rezerv.", occupied: "užimtas" }[c.state])))) ),
      actions: [{ label: "Uždaryti" }] });
  }
  function newLocker(terminals) {
    const f = { t: select(terminals.map((t) => [t.id, `${facilityName(t.name)} (${t.city})`]), terminals[0]?.id), city: h("input", { maxlength: 60 }), address: h("input", { maxlength: 120 }),
      pub: h("input", { type: "checkbox", checked: true }), S: h("input", { type: "number", min: 0, value: 10 }), M: h("input", { type: "number", min: 0, value: 5 }), L: h("input", { type: "number", min: 0, value: 2 }) };
    openDialog({ title: "Naujas paštomatas", body: h("div", {}, field("Terminalas", f.t), field("Miestas", f.city), field("Adresas", f.address),
      h("label", { class: "checkline", style: "margin-bottom:.9rem" }, f.pub, "Viešas (matomas klientams)"),
      h("div", { class: "form-grid" }, field("S langelių", f.S), field("M langelių", f.M), field("L langelių", f.L))),
    actions: [{ label: "Atšaukti", kind: "secondary" }, { label: "Sukurti", run: async () => {
      await api("POST", "/lockers", { body: { terminal_id: f.t.value, city: f.city.value.trim(), address: f.address.value.trim(), public: f.pub.checked, compartments: { S: Number(f.S.value), M: Number(f.M.value), L: Number(f.L.value) } } });
      toast("Paštomatas sukurtas"); await load(); } }] });
  }

  drawTabs();
  const root = h("div", {}, pageHead("Tinklas", "Terminalai, rūšiavimo centrai, maršrutai ir paštomatai."), tabs, box);
  await load();
  return root;
}
