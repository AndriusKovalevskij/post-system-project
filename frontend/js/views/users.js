import { api } from "../api.js";
import { h, field, select, table, pageHead, toast, openDialog, fmtDay } from "../ui.js";
import { ROLE, facilityName } from "../labels.js";

export async function render() {
  const facilities = await api("GET", "/facilities");
  const fname = Object.fromEntries(facilities.map((f) => [f.id, facilityName(f.name)]));
  const box = h("div", {});
  let roleFilter = "";
  async function load() {
    const rows = await api("GET", "/users", { query: { role: roleFilter } });
    box.replaceChildren(table([
      { label: "Vardas", render: (u) => `${u.first_name} ${u.last_name}` }, { label: "El. paštas", render: (u) => u.email },
      { label: "Telefonas", render: (u) => u.phone }, { label: "Rolė", render: (u) => ROLE[u.role] },
      { label: "Objektas", render: (u) => u.facility_id ? (fname[u.facility_id] || u.facility_id) : "–" },
      { label: "Sukurta", render: (u) => fmtDay(u.created_at), nowrap: true },
    ], rows, { emptyText: "Vartotojų nėra." }));
  }
  function newStaff() {
    const f = { first: h("input", { maxlength: 50 }), last: h("input", { maxlength: 50 }), year: h("input", { type: "number", value: 1990, min: 1900 }),
      email: h("input", { type: "email" }), phone: h("input", { placeholder: "+37060000000" }), pass: h("input", { type: "password", minlength: 8, autocomplete: "new-password" }),
      role: select([["courier", "Kurjeris"], ["operator", "Operatorius"], ["sorter", "Rūšiuotojas"]], "courier"),
      fac: select([["", "Be objekto"], ...facilities.map((x) => [x.id, `${facilityName(x.name)} (${x.city})`])], "") };
    openDialog({ title: "Naujas darbuotojas", body: h("div", {},
      h("div", { class: "form-grid" }, field("Vardas", f.first), field("Pavardė", f.last), field("Gimimo metai", f.year), field("Telefonas", f.phone)),
      field("El. paštas", f.email), field("Slaptažodis", f.pass), field("Rolė", f.role), field("Objektas", f.fac, "Rūšiuotojui privalomas rūšiavimo centras.")),
    actions: [{ label: "Atšaukti", kind: "secondary" }, { label: "Sukurti", run: async () => {
      await api("POST", "/users", { body: { first_name: f.first.value.trim(), last_name: f.last.value.trim(), birth_year: Number(f.year.value), email: f.email.value.trim(), phone: f.phone.value.trim(), password: f.pass.value, role: f.role.value, facility_id: f.fac.value || null } });
      toast("Darbuotojas sukurtas"); await load(); } }] });
  }
  const filter = select([["", "Visos rolės"], ...Object.entries(ROLE)], "", { onchange: (e) => { roleFilter = e.target.value; load(); } });
  const root = h("div", {}, pageHead("Darbuotojai ir vartotojai", "Kurjerius, operatorius ir rūšiuotojus kuria administratorius.", h("button", { class: "btn", onclick: newStaff }, "Naujas darbuotojas")),
    h("div", { class: "filters" }, field("Rolė", filter)), box);
  await load();
  return root;
}
