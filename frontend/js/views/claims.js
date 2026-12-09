import { api } from "../api.js";
import { h, field, select, table, pager, pageHead, claimBadge, trackLink, fmtDate, fmtMoney, toast, errorMessage, action, empty, badge } from "../ui.js";
import { CLAIM_TYPE, CLAIM_STATUS, ROLE } from "../labels.js";

const LIMIT = 15;
const isStaff = (u) => u.role !== "client";

export async function list({ user, go }) {
  const state = { status: "", type: "", skip: 0 };
  const box = h("div", {});
  async function load() {
    try {
      const rows = await api("GET", "/claims", { query: { status: state.status, type: state.type, skip: state.skip, limit: LIMIT } });
      box.replaceChildren(
        table([
          { label: "Pateikta", render: (c) => fmtDate(c.created_at), nowrap: true },
          { label: "Siunta", render: (c) => trackLink(c.tracking_number), nowrap: true },
          { label: "Tipas", render: (c) => CLAIM_TYPE[c.type] },
          ...(isStaff(user) ? [{ label: "Pareiškėjas", render: (c) => c.claimant_name }] : []),
          { label: "Būsena", render: (c) => claimBadge(c.status) },
          { label: "Kompensacija", render: (c) => c.compensation_eur != null ? fmtMoney(c.compensation_eur) : "–", right: true },
        ], rows, { onRow: (c) => go(`/claims/${c.id}`), emptyText: user.role === "client" ? "Pretenzijų neturite. Pretenziją galite pateikti siuntos puslapyje." : "Pretenzijų nėra." }),
        pager(state.skip, LIMIT, rows.length, (s) => { state.skip = s; load(); }));
    } catch (e) { box.replaceChildren(h("div", { class: "notice bad" }, errorMessage(e))); }
  }
  const sub = { client: "Jūsų pateiktos pretenzijos ir jų būsena.", courier: "Pretenzijos dėl siuntų, kurias tvarkėte.", operator: "Visos pretenzijos. Atidarykite, kad priimtumėte sprendimą.", admin: "Visos pretenzijos." }[user.role];
  const root = h("div", {}, pageHead("Pretenzijos", sub),
    h("div", { class: "filters" },
      field("Būsena", select([["", "Visos"], ...Object.entries(CLAIM_STATUS).map(([k, v]) => [k, v[0]])], "", { onchange: (e) => { state.status = e.target.value; state.skip = 0; load(); } })),
      field("Tipas", select([["", "Visi"], ...Object.entries(CLAIM_TYPE)], "", { onchange: (e) => { state.type = e.target.value; state.skip = 0; load(); } }))),
    box);
  await load();
  return root;
}

export async function detail({ user, params, go }) {
  const c = await api("GET", `/claims/${params.id}`);
  const open = c.status === "submitted" || c.status === "confirmed";
  const root = h("div", {});
  const refresh = async () => root.replaceWith(await detail({ user, params, go }));

  const info = h("dl", { class: "kv" },
    h("dt", {}, "Siunta"), h("dd", {}, trackLink(c.tracking_number)),
    h("dt", {}, "Tipas"), h("dd", {}, CLAIM_TYPE[c.type]),
    h("dt", {}, "Pareiškėjas"), h("dd", {}, c.claimant_name),
    h("dt", {}, "Pateikta"), h("dd", {}, fmtDate(c.created_at)),
    h("dt", {}, "Siunta tuo metu"), h("dd", {}, `${c.parcel.status}, numatytas pristatymas ${fmtDate(c.parcel.eta)}, kaina ${fmtMoney(c.parcel.price)}`),
    h("dt", {}, "Kompensacija"), h("dd", {}, c.compensation_eur != null ? fmtMoney(c.compensation_eur) : "–"));

  const left = h("div", { class: "stack" },
    h("div", { class: "card" }, h("h2", {}, "Aprašymas"), h("p", { style: "white-space:pre-wrap;margin:0" }, c.description)),
    h("div", { class: "card" }, h("h2", {}, "Kurjerio ir operatoriaus paaiškinimai"),
      c.notes.length ? h("ul", { class: "timeline" }, c.notes.map((n) => h("li", {}, h("time", {}, fmtDate(n.at)), h("div", {}, h("strong", {}, ROLE[n.by_role] || n.by_role), h("div", {}, n.text)))))
        : h("p", { class: "muted" }, "Paaiškinimų kol kas nėra.")),
    h("div", { class: "card" }, h("h2", {}, "Būsenų istorija"),
      h("ul", { class: "timeline" }, [...c.history].reverse().map((e) => h("li", {}, h("time", {}, fmtDate(e.at)), h("div", {}, claimBadge(e.status), " ", ROLE[e.by_role] || e.by_role, e.note ? h("div", { class: "muted small" }, e.note) : null))))));

  const right = [h("div", { class: "card" }, h("h2", {}, "Informacija"), info)];

  if (["courier", "operator", "admin"].includes(user.role) && open) {
    const text = h("textarea", { minlength: 3, maxlength: 500, placeholder: user.role === "courier" ? "Ką žinote apie šią siuntą?" : "Pastaba" });
    const btn = h("button", { class: "btn", type: "submit" }, "Pridėti paaiškinimą");
    right.push(h("div", { class: "card" }, h("h2", {}, "Pridėti paaiškinimą"),
      h("form", { onsubmit: action(btn, async () => { await api("POST", `/claims/${c.id}/notes`, { body: { text: text.value.trim() } }); toast("Paaiškinimas pridėtas"); await refresh(); }) }, field("Tekstas", text), btn)));
  }

  if (["operator", "admin"].includes(user.role)) {
    const next = { submitted: ["confirmed", "rejected"], confirmed: ["resolved"] }[c.status] || [];
    const card = h("div", { class: "card" }, h("h2", {}, "Sprendimas"));
    if (!next.length) card.append(h("p", { class: "muted" }, "Galutinė būsena, sprendimo keisti negalima."));
    else {
      const st = select(next.map((s) => [s, CLAIM_STATUS[s][0]]), next[0]);
      const note = h("textarea", { maxlength: 500, placeholder: "Pastaba. Atmetant privaloma nurodyti priežastį." });
      const comp = h("input", { type: "number", min: "0", max: c.parcel.price, step: "0.01", placeholder: `iki ${c.parcel.price} €` });
      const btn = h("button", { class: "btn", type: "submit" }, "Išsaugoti sprendimą");
      card.append(h("form", { onsubmit: action(btn, async () => {
        if (st.value === "rejected" && note.value.trim().length < 3) throw new Error("Atmetant nurodykite priežastį.");
        await api("PATCH", `/claims/${c.id}/status`, { body: { status: st.value, note: note.value.trim() || null, compensation_eur: comp.value === "" || st.value === "rejected" ? null : Number(comp.value) } });
        toast("Sprendimas išsaugotas"); await refresh();
      }) }, field("Nauja būsena", st), field("Pastaba", note), field("Kompensacija, €", comp, "Neviršija siuntos kainos."), btn));
    }
    right.push(card);
  }

  root.append(h("div", { class: "page-head" }, h("div", {}, h("h1", {}, "Pretenzija"), h("p", {}, CLAIM_TYPE[c.type])), h("div", { class: "row" }, claimBadge(c.status), h("a", { class: "btn secondary small", href: "#/claims" }, "← Visos pretenzijos"))),
    h("div", { class: "cols-2" }, left, h("div", { class: "stack" }, right)));
  return root;
}
