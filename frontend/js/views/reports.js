import { api } from "../api.js";
import { facilityName } from "../labels.js";
import { h, field, select, pageHead, kpi, hbars, columns, fmtNum, fmtMoney, pct, fmtDate, errorMessage, loading, badge, empty } from "../ui.js";

const EVENT = {
  user_registered: "Registracijos", user_login: "Prisijungimai", login_failed: "Nepavykę prisijungimai", staff_created: "Sukurti darbuotojai",
  parcel_created: "Sukurtos siuntos", status_changed: "Statusų pakeitimai", tracking_viewed: "Sekimo peržiūros", parcel_rerouted: "Perplanuotos siuntos",
  dispatch_created: "Sudaryti paketai", dispatch_received: "Priimti paketai", locker_reserved: "Langelių rezervacijos", reservation_cancelled: "Atšauktos rezervacijos",
  reservation_expired: "Pasibaigusios rezervacijos", locker_stored: "Siuntos įdėtos į langelį", locker_released: "Langeliai atlaisvinti",
  claim_created: "Pateiktos pretenzijos", claim_status_changed: "Pretenzijų sprendimai", claim_note_added: "Pretenzijų paaiškinimai",
};
const GROUP = {
  "mostly sends": "Dažniau siunčia", "mostly receives": "Dažniau gauna", "sends and receives equally": "Siunčia ir gauna po lygiai",
  "no parcels": "Siuntų neturi", anonymous: "Neprisijungę", staff: "Darbuotojai", unknown: "Nežinoma", "under 18": "Iki 18 m.",
};
const GENERIC = { "all delivered parcels": "Visos pristatytos siuntos", "all parcels": "Visos siuntos" };
const nice = (g) => GENERIC[g] || String(g).split(" -> ").map(facilityName).join(" → ");
const PERIOD = [["day", "Dienos"], ["week", "Savaitės"], ["month", "Mėnesiai"]];

export async function render() {
  const filters = { period: "day", date_from: "", date_to: "" };
  const cards = [];

  /** One report card. `extra` adds its own controls, `draw` turns the server answer into elements. */
  function card({ title, hint, path, params = () => ({}), draw, extra = [] }) {
    const body = h("div", {});
    const meta = h("span", { class: "muted small" });
    const el = h("section", { class: "card" }, h("div", { class: "card-head" }, h("h2", {}, title), meta), hint ? h("p", { class: "muted small", style: "margin-top:-.4rem" }, hint) : null,
      extra.length ? h("div", { class: "report-bar" }, extra) : null, body);
    const c = { el, async load(refresh = false) {
      body.replaceChildren(loading());
      try {
        const r = await api("GET", "/reports" + path, { query: { date_from: filters.date_from, date_to: filters.date_to, refresh: refresh ? "true" : undefined, ...params() } });
        meta.replaceChildren(r.cached ? badge([`iš Redis talpyklos, dar ${r.cache_ttl_seconds} s.`, "info"]) : badge(["paskaičiuota dabar", "go"]), " ", fmtDate(r.generated_at));
        body.replaceChildren(draw(r));
      } catch (e) { body.replaceChildren(h("div", { class: "notice bad" }, errorMessage(e))); }
    } };
    cards.push(c);
    return c;
  }
  const local = (labelText, options, initial, onchange) => field(labelText, select(options, initial, { onchange: (e) => onchange(e.target.value) }));
  const timeRows = (rows) => rows.map((r) => ({ label: r.period, value: r.count }));

  let gDelivery = "overall", gLate = "overall", vBy = "age_group";
  let cDelivery, cLate, cViews;

  card({ title: "Registruoti klientai", path: "/registrations", params: () => ({ period: filters.period }),
    draw: (r) => h("div", {}, h("div", { class: "kpis" }, kpi(r.summary.total, "iš viso per laikotarpį")), columns(timeRows(r.rows))) });
  card({ title: "Sukurtos siuntos", path: "/parcels-created", params: () => ({ period: filters.period }),
    draw: (r) => h("div", {}, h("div", { class: "kpis" }, kpi(r.summary.total, "siuntų"), kpi(fmtMoney(r.summary.price_sum), "bendra kaina")), columns(timeRows(r.rows))) });
  card({ title: "Siuntos vienam klientui", path: "/parcels-per-client",
    draw: (r) => h("div", {}, h("div", { class: "kpis" }, kpi(fmtNum(r.summary.avg_per_client, 2), "vidutiniškai vienam klientui"), kpi(fmtNum(r.summary.avg_per_sending_client, 2), "vienam siuntusiam klientui"),
      kpi(r.summary.clients, "klientų"), kpi(r.summary.clients_who_sent, "išsiuntė bent vieną")),
    h("h3", { style: "margin:.4rem 0 .6rem" }, "Kiek klientų išsiuntė po N siuntų"),
    hbars(r.rows.map((x) => ({ label: `${x.parcels_sent} siunt.`, value: x.clients })))) });
  cDelivery = card({ title: "Vidutinis pristatymo laikas", hint: "Nuo sukūrimo iki pristatymo, pristatytoms siuntoms.", path: "/delivery-time", params: () => ({ group_by: gDelivery }),
    extra: [local("Grupuoti pagal", [["overall", "Bendrai"], ["route", "Maršrutą"], ["size", "Siuntos dydį"]], gDelivery, (v) => { gDelivery = v; cDelivery.load(); })],
    draw: (r) => h("div", {}, h("div", { class: "kpis" }, kpi(r.summary.avg_hours == null ? "–" : `${fmtNum(r.summary.avg_hours, 1)} val.`, "vidutiniškai"), kpi(r.summary.delivered_parcels, "pristatytų siuntų")),
      hbars(r.rows.map((x) => ({ label: `${nice(x.group)} (${x.parcels})`, value: x.avg_hours })), { fmt: (v) => `${fmtNum(v, 1)} val.` })) });
  cLate = card({ title: "Pavėluotų siuntų dalis", hint: "Pavėluota = pristatyta po numatyto laiko. „Vėluoja dabar“ – dar nepristatytos ir jau praėjusios numatytą laiką.", path: "/late-parcels", params: () => ({ group_by: gLate }),
    extra: [local("Grupuoti pagal", [["overall", "Bendrai"], ["terminal", "Paskirties terminalą"]], gLate, (v) => { gLate = v; cLate.load(); })],
    draw: (r) => h("div", {}, h("div", { class: "kpis" }, kpi(pct(r.summary.late_share), "pristatytų pavėlavo"), kpi(`${r.summary.late} / ${r.summary.delivered}`, "pavėluotų / pristatytų"), kpi(r.summary.overdue_now, "vėluoja dabar")),
      hbars(r.rows.filter((x) => x.late_share != null).map((x) => ({ label: `${nice(x.group)} (${x.late}/${x.delivered})`, value: x.late_share * 100, cls: "bad" })), { fmt: (v) => `${fmtNum(v, 1)} %` })) });
  card({ title: "Apkrauniausi objektai", path: "/busiest", params: () => ({ top: 5 }),
    draw: (r) => {
      const part = (kind, key) => r.rows.filter((x) => x.kind === kind).map((x) => ({ label: x.name ? facilityName(x.name) : `${x.city}, ${x.address}`, value: x[key] }));
      const sec = (t, items) => h("div", {}, h("h3", { style: "margin-bottom:.6rem" }, t), items.length ? hbars(items) : h("p", { class: "muted" }, "Duomenų nėra."));
      return h("div", { class: "cols-3" }, sec("Terminalai (siuntos)", part("terminal", "parcels")), sec("Rūšiavimo centrai (išrūšiuota)", part("sorting_center", "parcels_sorted")), sec("Paštomatai (rezervacijos)", part("locker", "reservations")));
    } });
  cViews = card({ title: "Sekimo peržiūros", hint: "Kiek kartų per laikotarpį žiūrėta siuntų sekimą, pagal žiūrėtojo požymį.", path: "/tracking-views", params: () => ({ period: filters.period, by: vBy }),
    extra: [local("Požymis", [["age_group", "Amžiaus grupė"], ["profile", "Dažniau siunčia ar gauna"]], vBy, (v) => { vBy = v; cViews.load(); })],
    draw: (r) => {
      const perPeriod = {};
      r.rows.forEach((x) => { perPeriod[x.period] = (perPeriod[x.period] || 0) + x.views; });
      return h("div", {}, h("div", { class: "kpis" }, kpi(r.summary.total_views, "peržiūrų")),
        hbars(Object.entries(r.summary.by_group).map(([k, v]) => ({ label: GROUP[k] || k, value: v }))),
        h("h3", { style: "margin:1rem 0 0" }, "Peržiūros per laikotarpį"), columns(Object.entries(perPeriod).map(([k, v]) => ({ label: k, value: v }))));
    } });
  card({ title: "Visi užfiksuoti veiksmai", hint: "Kiekvienas vartotojų ir sistemos veiksmas įrašomas į Mongo kolekciją events.", path: "/activity", params: () => ({ period: filters.period }),
    draw: (r) => h("div", {}, h("div", { class: "kpis" }, kpi(r.summary.total_events, "įvykių")),
      hbars(Object.entries(r.summary.by_type).sort((a, b) => b[1] - a[1]).map(([k, v]) => ({ label: EVENT[k] || k, value: v })))) });

  const from = h("input", { type: "date", onchange: (e) => { filters.date_from = e.target.value; reloadAll(); } });
  const to = h("input", { type: "date", onchange: (e) => { filters.date_to = e.target.value; reloadAll(); } });
  const reloadAll = (refresh = false) => cards.forEach((c) => c.load(refresh));
  const bar = h("div", { class: "report-bar card", style: "padding:.8rem 1rem" },
    field("Laikotarpio žingsnis", select(PERIOD, "day", { onchange: (e) => { filters.period = e.target.value; reloadAll(); } })),
    field("Nuo", from), field("Iki", to),
    h("button", { class: "btn secondary", style: "margin-bottom:.9rem", onclick: () => reloadAll(true) }, "Perskaičiuoti (apeiti talpyklą)"));
  const root = h("div", {}, pageHead("Ataskaitos", "Skaičiuojamos Mongo agregacijomis, rezultatai 5 min. laikomi Redis."), bar, h("div", { class: "stack" }, cards.map((c) => c.el)));
  reloadAll();
  return root;
}
