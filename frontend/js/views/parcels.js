import { api, ApiError } from "../api.js";
import { h, field, select, table, pager, pageHead, empty, loading, statusBadge, claimBadge, badge, trackLink, routeText, routeLine,
  fmtDate, fmtMoney, toast, errorMessage, openDialog, confirmDialog, action } from "../ui.js";
import { STATUS, VISIBILITY, SIZE, MAX_KG, TRANSITIONS, LOGISTICS, CLAIM_TYPE, RESERVATION, facilityName } from "../labels.js";

const phoneKey = (p) => String(p || "").replace(/\D/g, "").slice(-8);
const LIMIT = 15;

// ---------------------------------------------------------------- list
export async function list({ user, go }) {
  const isClient = user.role === "client";
  const state = { box: "all", status: "", skip: 0 };
  const box = h("div", {});

  async function load() {
    box.replaceChildren(loading());
    try {
      const rows = await api("GET", "/parcels", { query: { box: isClient ? state.box : undefined, status: state.status, skip: state.skip, limit: LIMIT } });
      box.replaceChildren(
        rows.length === 0 && state.skip === 0 && !state.status && state.box === "all" && isClient
          ? empty("Dar neturite siuntų.", h("a", { class: "btn", href: "#/parcels/new" }, "Sukurti siuntą"))
          : table([
            { label: "Numeris", render: (p) => trackLink(p.tracking_number), nowrap: true },
            { label: "Maršrutas", render: (p) => routeText(p.route) },
            { label: "Gavėjas", render: (p) => p.recipient.name },
            { label: "Statusas", render: (p) => statusBadge(p.status) },
            { label: "Numatomas pristatymas", render: (p) => fmtDate(p.eta), nowrap: true },
            { label: "Kaina", render: (p) => fmtMoney(p.price), right: true },
          ], rows, { onRow: (p) => go(`/parcels/${p.tracking_number}`), emptyText: "Pagal šiuos filtrus siuntų nerasta." }),
        pager(state.skip, LIMIT, rows.length, (s) => { state.skip = s; load(); }));
    } catch (e) { box.replaceChildren(h("div", { class: "notice bad" }, errorMessage(e))); }
  }

  const statusSel = select([["", "Visi statusai"], ...Object.entries(STATUS).map(([k, v]) => [k, v[0]])], "", {
    onchange: (e) => { state.status = e.target.value; state.skip = 0; load(); } });
  const boxSel = isClient ? select([["all", "Visos"], ["sent", "Išsiųstos"], ["received", "Gaunamos"]], "all", {
    onchange: (e) => { state.box = e.target.value; state.skip = 0; load(); } }) : null;
  const root = h("div", {},
    pageHead(isClient ? "Mano siuntos" : "Siuntos", isClient ? "Jūsų išsiųstos ir jums skirtos siuntos." : "Visos sistemos siuntos.",
      isClient ? h("a", { class: "btn", href: "#/parcels/new" }, "Nauja siunta") : null),
    h("div", { class: "filters" }, boxSel ? field("Rodyti", boxSel) : null, field("Statusas", statusSel)),
    box);
  load();
  return root;
}

// ---------------------------------------------------------------- create
export async function create({ go }) {
  const [facilities, lockers] = await Promise.all([api("GET", "/facilities"), api("GET", "/lockers")]);
  const terminals = facilities.filter((f) => f.type === "terminal" && f.status === "open");
  const opts = terminals.map((t) => [t.id, `${facilityName(t.name)} (${t.city})`]);
  if (terminals.length < 2) return empty("Nepakanka veikiančių terminalų siuntai sukurti.");

  const f = {
    name: h("input", { required: true, minlength: 2, maxlength: 100, autocomplete: "off" }),
    phone: h("input", { required: true, placeholder: "+37060000000", pattern: "\\+?[0-9 ]{6,20}", title: "6–20 skaitmenų, galima pradėti +" }),
    address: h("input", { required: true, minlength: 2, maxlength: 200 }),
    size: select(Object.entries(SIZE), "S"),
    weight: h("input", { type: "number", step: "0.1", min: "0.1", max: "2", required: true, value: "1" }),
    origin: select(opts, opts[0][0]),
    dest: select(opts, opts[1][0]),
    locker: h("select", {}),
    vis: select(Object.entries(VISIBILITY), "sender_recipient"),
  };
  const hint = h("div", { class: "hint" });
  const drawLockers = () => {
    const ok = lockers.filter((l) => l.terminal_id === f.dest.value && l.compartments.some((c) => c.size === f.size.value));
    f.locker.replaceChildren(h("option", { value: "" }, "Be paštomato (atsiimsiu terminale)"),
      ...ok.map((l) => h("option", { value: l.id }, `${l.city}, ${l.address}`)));
  };
  const drawSize = () => { f.weight.max = MAX_KG[f.size.value]; hint.textContent = `Didžiausias svoris: ${MAX_KG[f.size.value]} kg`; drawLockers(); };
  f.size.addEventListener("change", drawSize); f.dest.addEventListener("change", drawLockers);
  drawSize();

  const submit = h("button", { class: "btn", type: "submit" }, "Sukurti siuntą");
  const form = h("form", { class: "card", onsubmit: action(submit, async () => {
    if (f.origin.value === f.dest.value) throw new Error("Išsiuntimo ir paskirties terminalai turi skirtis.");
    const p = await api("POST", "/parcels", { body: {
      recipient: { name: f.name.value.trim(), phone: f.phone.value.trim(), address: f.address.value.trim() },
      size: f.size.value, weight_kg: Number(f.weight.value),
      origin_terminal_id: f.origin.value, destination_terminal_id: f.dest.value,
      locker_id: f.locker.value || null, visibility: f.vis.value } });
    toast(`Siunta ${p.tracking_number} sukurta. Kaina ${fmtMoney(p.price)}`);
    go(`/parcels/${p.tracking_number}`);
  }) },
  h("h2", {}, "Gavėjas"),
  h("div", { class: "form-grid" }, field("Vardas ir pavardė", f.name), field("Telefonas", f.phone), field("Adresas", f.address)),
  h("h2", { style: "margin:.6rem 0 .8rem" }, "Siunta"),
  h("div", { class: "form-grid" }, field("Dydis", f.size), field("Svoris, kg", f.weight, null), field("Iš terminalo", f.origin), field("Į terminalą", f.dest)),
  hint,
  h("div", { class: "form-grid", style: "margin-top:.6rem" }, field("Paštomatas (nebūtina)", f.locker, "Rodomi viešieji paštomatai paskirties terminale."), field("Kas mato išsamią istoriją", f.vis)),
  h("div", { class: "row" }, submit, h("a", { class: "btn secondary", href: "#/parcels" }, "Atšaukti")));
  return h("div", { style: "max-width:760px" }, pageHead("Nauja siunta", "Kainą ir maršrutą sistema apskaičiuos pati."), form);
}

// ---------------------------------------------------------------- detail
function stopsFor(p) {
  const path = p.route.path, last = path.length - 1, hop = p.current_hop;
  const onRoad = p.status === "in_transit";
  const finished = p.status === "delivered" || p.status === "out_for_delivery";
  const arrivalAt = (id) => { const e = [...p.history].reverse().find((x) => x.facility_id === id); return e ? fmtDate(e.at) : null; };
  return path.map((n, i) => {
    let state = "todo", tag = null;
    if (finished) { state = "done"; if (i === last) tag = STATUS[p.status][0]; }
    else if (i < hop) state = "done";
    else if (i === hop) { if (onRoad) { state = "done"; } else { state = "here"; tag = STATUS[p.status][0]; } }
    else if (i === hop + 1 && onRoad) { tag = "Kelyje čia"; }
    const kind = n.type === "sorting_center" ? "Rūšiavimo centras" : "Terminalas";
    const when = arrivalAt(n.id);
    const eta = i === last && !finished ? `Numatomas pristatymas ${fmtDate(p.eta)}` : null;
    return { ...n, state, tag, meta: [`${n.city} · ${kind}`, when && state !== "todo" ? when : null, eta].filter(Boolean).join(" · ") };
  });
}

export async function detail({ user, params, go }) {
  const tn = params.tn.toUpperCase();
  const p = await api("GET", `/parcels/${tn}`);
  const isClient = user.role === "client";
  const isSender = p.sender_id === user._id || p.sender_id === user.id;
  const isRecipient = isClient && phoneKey(user.phone) === phoneKey(p.recipient.phone);
  const canReserve = (isClient && isSender) || ["operator", "admin"].includes(user.role);
  const root = h("div", {});
  const detail_refresh = async () => { const n = await detail({ user, params, go }); root.replaceWith(n); };

  let reservation = null;
  // a reservation always sets the parcel's locker_id, so without one there is nothing to ask for
  if (p.locker_id) { try { reservation = await api("GET", `/parcels/${tn}/reservation`); } catch (e) { if (!(e instanceof ApiError) || e.status !== 404) { /* ignore */ } } }
  let claims = [];
  if (user.role !== "sorter") { try { claims = await api("GET", "/claims", { query: { tracking_number: tn, limit: 20 } }); } catch { /* ignore */ } }

  // ----- left column
  const history = p.history.length
    ? h("ul", { class: "timeline" }, [...p.history].reverse().map((e) => h("li", {},
      h("time", {}, fmtDate(e.at)),
      h("div", {}, statusBadge(e.status), " ", e.facility_name ? facilityName(e.facility_name) : "", e.note ? h("div", { class: "muted small" }, e.note) : null))))
    : h("p", { class: "muted" }, "Išsamios istorijos nematote: siuntėjas ją apribojo.");

  const left = h("div", { class: "stack" },
    h("div", { class: "card" }, h("h2", {}, "Maršrutas"), routeLine(stopsFor(p)),
      h("p", { class: "muted small", style: "margin:1rem 0 0" }, `${p.route.total_km} km · apie ${Math.round(p.route.total_minutes / 60 * 10) / 10} val.`)),
    h("div", { class: "card" }, h("h2", {}, "Istorija"), history));

  // ----- right column
  const info = h("dl", { class: "kv" },
    h("dt", {}, "Gavėjas"), h("dd", {}, p.recipient.name),
    h("dt", {}, "Telefonas"), h("dd", {}, p.recipient.phone),
    h("dt", {}, "Adresas"), h("dd", {}, p.recipient.address),
    h("dt", {}, "Dydis, svoris"), h("dd", {}, `${p.size}, ${p.weight_kg} kg`),
    h("dt", {}, "Kaina"), h("dd", {}, fmtMoney(p.price)),
    h("dt", {}, "Numatomas pristatymas"), h("dd", {}, fmtDate(p.eta)),
    p.delivered_at ? [h("dt", {}, "Pristatyta"), h("dd", {}, fmtDate(p.delivered_at))] : null,
    h("dt", {}, "Sukurta"), h("dd", {}, fmtDate(p.created_at)));

  const side = [h("div", { class: "card" }, h("h2", {}, "Informacija"), info)];

  // visibility (sender only)
  if (isClient && isSender) {
    const vis = select(Object.entries(VISIBILITY), p.visibility, { onchange: async (e) => {
      try { await api("PATCH", `/parcels/${tn}/visibility`, { body: { visibility: e.target.value } }); toast("Matomumas pakeistas"); }
      catch (err) { toast(errorMessage(err), "bad"); e.target.value = p.visibility; } } });
    side.push(h("div", { class: "card" }, h("h2", {}, "Sekimo privatumas"), field("Kas mato išsamią istoriją", vis)));
  }

  // locker
  const lockerBox = h("div", { class: "card" }, h("h2", {}, "Paštomatas"));
  if (reservation && ["active", "occupied"].includes(reservation.status)) {
    lockerBox.append(h("p", {}, `${reservation.locker.city}, ${reservation.locker.address}`),
      h("p", {}, "Langelis Nr. ", h("strong", {}, reservation.compartment), " ", badge([RESERVATION[reservation.status], reservation.status === "occupied" ? "go" : "warn"])),
      h("p", { class: "muted small" }, `Rezervacija galioja iki ${fmtDate(reservation.expires_at)}`));
    if (canReserve && reservation.status === "active") {
      lockerBox.append(h("button", { class: "btn danger small", onclick: async (e) => {
        if (!(await confirmDialog("Atšaukti langelio rezervaciją?", "Atšaukti rezervaciją"))) return;
        try { await api("DELETE", `/parcels/${tn}/reservation`); toast("Rezervacija atšaukta"); await detail_refresh(); } catch (err) { toast(errorMessage(err), "bad"); } } }, "Atšaukti rezervaciją"));
    }
    if (isRecipient && p.status === "in_locker") {
      lockerBox.append(h("button", { class: "btn go", style: "margin-top:.6rem", onclick: async () => {
        try { await api("POST", `/parcels/${tn}/pickup`); toast("Siunta atsiimta"); await detail_refresh(); } catch (err) { toast(errorMessage(err), "bad"); } } }, "Atsiimti iš paštomato"));
    }
  } else if (p.locker_id || canReserve) {
    lockerBox.append(h("p", { class: "muted" }, reservation ? `Paskutinė rezervacija: ${RESERVATION[reservation.status] || reservation.status}.` : "Langelis dar nerezervuotas."));
    if (canReserve && !["delivered", "returned", "in_locker"].includes(p.status)) {
      lockerBox.append(h("button", { class: "btn small", onclick: () => reserveDialog(p, user, detail_refresh) }, "Rezervuoti langelį"));
    }
  } else lockerBox.append(h("p", { class: "muted" }, "Pristatymas į terminalą, paštomatas nepasirinktas."));
  side.push(lockerBox);

  // staff: change status
  if (["courier", "operator", "admin"].includes(user.role)) side.push(statusCard(p, user, detail_refresh));

  // claims
  const claimBox = h("div", { class: "card" }, h("div", { class: "card-head" }, h("h2", {}, "Pretenzijos"),
    isClient ? h("button", { class: "btn secondary small", onclick: () => claimDialog(p, go) }, "Pateikti pretenziją") : null));
  claimBox.append(claims.length
    ? h("div", { class: "stack" }, claims.map((c) => h("div", { class: "row between" }, h("a", { href: `#/claims/${c.id}` }, CLAIM_TYPE[c.type]), claimBadge(c.status))))
    : h("p", { class: "muted" }, "Pretenzijų nėra."));
  if (user.role !== "sorter") side.push(claimBox);

  root.append(
    h("div", { class: "page-head" },
      h("div", {}, h("div", { class: "trackno" }, p.tracking_number), h("p", {}, routeText(p.route))),
      h("div", { class: "row" }, statusBadge(p.status), h("a", { class: "btn secondary small", href: "#/parcels" }, "← Visos siuntos"))),
    h("div", { class: "cols-2" }, left, h("div", { class: "stack" }, side)));
  return root;
}

function statusCard(p, user, refresh) {
  const isCourier = user.role === "courier";
  const next = (TRANSITIONS[p.status] || []).filter((s) => !(isCourier && LOGISTICS.includes(s)));
  const card = h("div", { class: "card" }, h("h2", {}, "Keisti statusą"));
  if (!next.length) {
    card.append(h("p", { class: "muted" }, TRANSITIONS[p.status].length ? "Šiuos statusus keičia paketų ekranas (Paketai)." : "Galutinis statusas, daugiau keisti negalima."));
    if (isCourier && TRANSITIONS[p.status].length) card.append(h("a", { class: "btn secondary small", href: "#/logistics" }, "Eiti į paketus"));
    return card;
  }
  const st = select(next.map((s) => [s, STATUS[s][0]]), next[0]);
  const fac = select([["", "Be objekto"], ...p.route.path.map((n) => [n.id, facilityName(n.name)])], "");
  const note = h("input", { maxlength: 300, placeholder: "Pastaba (nebūtina)" });
  const btn = h("button", { class: "btn", type: "submit" }, "Pakeisti");
  card.append(h("form", { onsubmit: action(btn, async () => {
    await api("PATCH", `/parcels/${p.tracking_number}/status`, { body: { status: st.value, facility_id: fac.value || null, note: note.value.trim() || null } });
    toast("Statusas pakeistas"); await refresh();
  }) }, field("Naujas statusas", st), field("Objektas", fac, "Būtinas rūšiavimo centrui ir paskirties terminalui."), field("Pastaba", note), btn));
  if (isCourier) card.append(h("p", { class: "muted small", style: "margin-top:.8rem" }, "Priėmimą, išvežimą ir rūšiavimą kurjeris atlieka per Paketus."));
  return card;
}

async function reserveDialog(p, user, refresh) {
  const lockers = await api("GET", "/lockers");
  const ok = lockers.filter((l) => l.terminal_id === p.destination_terminal_id && l.compartments.some((c) => c.size === p.size));
  if (!ok.length) return toast("Paskirties terminale nėra tinkamo paštomato.", "bad");
  const sel = select(ok.map((l) => [l.id, `${l.city}, ${l.address}${l.public ? "" : " (techninis)"}`]), p.locker_id && ok.some((l) => l.id === p.locker_id) ? p.locker_id : ok[0].id);
  openDialog({ title: "Rezervuoti langelį", body: h("div", {}, field("Paštomatas", sel, `Bus rezervuotas pirmas laisvas ${p.size} dydžio langelis.`)),
    actions: [{ label: "Atšaukti", kind: "secondary" }, { label: "Rezervuoti", run: async () => {
      const r = await api("POST", `/parcels/${p.tracking_number}/reservation`, { body: { locker_id: sel.value } });
      toast(`Rezervuotas langelis Nr. ${r.compartment}`); await refresh(); } }] });
}

function claimDialog(p, go) {
  const type = select(Object.entries(CLAIM_TYPE), "damaged");
  const desc = h("textarea", { minlength: 10, maxlength: 1000, placeholder: "Aprašykite, kas nutiko (bent 10 simbolių)" });
  openDialog({ title: "Nauja pretenzija", body: h("div", {},
    h("p", { class: "muted small" }, `Siunta ${p.tracking_number}. „Pavėluota“ galima po numatomo pristatymo laiko, „dingusi“ po jo, kol siunta nepristatyta.`),
    field("Pretenzijos tipas", type), field("Aprašymas", desc)),
  actions: [{ label: "Atšaukti", kind: "secondary" }, { label: "Pateikti", run: async () => {
    if (desc.value.trim().length < 10) throw new Error("Aprašymas per trumpas (bent 10 simbolių).");
    const c = await api("POST", "/claims", { body: { tracking_number: p.tracking_number, type: type.value, description: desc.value.trim() } });
    toast("Pretenzija pateikta"); go(`/claims/${c.id}`); } }] });
}
