// Tiny helpers: element builder, formatting, toast, dialog, charts. Text always goes in as text
// (never innerHTML), so data from the server cannot inject markup.
import { STATUS, CLAIM_STATUS, facilityName } from "./labels.js";

export function h(tag, attrs, ...children) {
  const el = document.createElement(tag);
  let value;
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") el.className = v;
    else if (k === "value") value = v;
    else if (k.startsWith("on") && typeof v === "function") el.addEventListener(k.slice(2), v);
    else if (["checked", "disabled", "selected", "required", "open", "multiple"].includes(k)) el[k] = !!v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  const add = (c) => {
    if (c === null || c === undefined || c === false) return;
    if (Array.isArray(c)) c.forEach(add);
    else el.append(c instanceof Node ? c : document.createTextNode(String(c)));
  };
  children.forEach(add);
  if (value !== undefined) el.value = value;
  return el;
}

export const fmtDate = (iso) => iso ? new Date(iso).toLocaleString("lt-LT", { dateStyle: "medium", timeStyle: "short" }) : "–";
export const fmtDay = (iso) => iso ? new Date(iso).toLocaleDateString("lt-LT", { dateStyle: "medium" }) : "–";
export const fmtMoney = (n) => n == null ? "–" : `${Number(n).toFixed(2)} €`;
export const fmtNum = (n, d = 1) => n == null ? "–" : Number(n).toLocaleString("lt-LT", { maximumFractionDigits: d });
export const pct = (x) => x == null ? "–" : `${(x * 100).toFixed(1)} %`;

export function badge([text, kind]) { return h("span", { class: `badge ${kind || ""}` }, text); }
export const statusBadge = (s) => badge(STATUS[s] || [s, ""]);
export const claimBadge = (s) => badge(CLAIM_STATUS[s] || [s, ""]);
export const trackLink = (tn) => h("a", { href: `#/parcels/${tn}`, class: "code" }, tn);
export function routeText(route) {
  const p = route?.path || [];
  return p.length ? `${p[0].city} → ${p[p.length - 1].city}` : "–";
}

export function toast(message, kind = "") {
  const t = h("div", { class: `toast ${kind}`, role: kind === "bad" ? "alert" : "status" }, message);
  document.getElementById("toasts").append(t);
  setTimeout(() => t.remove(), kind === "bad" ? 7000 : 3500);
}

export function errorMessage(e) { return e && e.message ? e.message : String(e); }

/** Wrap an async action for a button: disables it, shows errors as toasts. */
export function action(btn, fn, { done } = {}) {
  return async (ev) => {
    ev?.preventDefault?.();
    btn = ev?.currentTarget || btn;
    btn.disabled = true;
    try { const r = await fn(); if (done) toast(done); return r; }
    catch (e) { toast(errorMessage(e), "bad"); }
    finally { btn.disabled = false; }
  };
}

export function openDialog({ title, body, actions = [], onClose }) {
  const dlg = h("dialog", {});
  const close = () => { dlg.close(); dlg.remove(); onClose?.(); };
  const foot = h("div", { class: "dlg-foot" }, actions.map((a) => {
    const b = h("button", { class: `btn ${a.kind || ""}`, type: "button" }, a.label);
    b.addEventListener("click", async () => {
      b.disabled = true;
      try { const keep = await a.run?.(close); if (!keep && a.close !== false) close(); }
      catch (e) { toast(errorMessage(e), "bad"); }
      finally { b.disabled = false; }
    });
    return b;
  }));
  dlg.append(
    h("div", { class: "dlg-head" }, h("h2", {}, title), h("button", { class: "x", type: "button", "aria-label": "Uždaryti", onclick: close }, "×")),
    h("div", { class: "dlg-body" }, body),
    actions.length ? foot : null,
  );
  dlg.addEventListener("cancel", (e) => { e.preventDefault(); close(); });
  document.body.append(dlg);
  dlg.showModal();
  return close;
}

export function confirmDialog(message, label = "Taip") {
  return new Promise((resolve) => {
    let answered = false;
    openDialog({
      title: "Patvirtinkite", body: h("p", {}, message),
      actions: [
        { label: "Atšaukti", kind: "secondary", run: () => { answered = true; resolve(false); } },
        { label, kind: "danger", run: () => { answered = true; resolve(true); } },
      ],
      onClose: () => { if (!answered) resolve(false); },
    });
  });
}

export function field(label, input, hint) {
  const id = "f" + Math.random().toString(36).slice(2, 8);
  input.id = id;
  return h("div", { class: "field" }, h("label", { for: id }, label), input, hint ? h("div", { class: "hint" }, hint) : null);
}
export function select(options, value, attrs = {}) {
  return h("select", { ...attrs, value }, options.map(([v, l]) => h("option", { value: v }, l)));
}

export const empty = (text, ...actions) => h("div", { class: "empty" }, h("p", {}, text), ...actions);
export const loading = (text = "Kraunama…") => h("div", { class: "loading" }, text);

export function pageHead(title, subtitle, ...actions) {
  return h("div", { class: "page-head" },
    h("div", {}, h("h1", {}, title), subtitle ? h("p", {}, subtitle) : null),
    h("div", { class: "row" }, ...actions));
}

export function table(columns, rows, { onRow, emptyText } = {}) {
  if (!rows.length) return empty(emptyText || "Nėra duomenų.");
  return h("div", { class: "table-wrap" }, h("table", {},
    h("thead", {}, h("tr", {}, columns.map((c) => h("th", { class: c.right ? "right" : "" }, c.label)))),
    h("tbody", {}, rows.map((r) => h("tr", { class: onRow ? "link" : "", onclick: onRow ? (e) => { if (!e.target.closest("a,button")) onRow(r); } : null },
      columns.map((c) => h("td", { class: c.right ? "right" : c.nowrap ? "nowrap" : "" }, c.render(r))))))));
}

export function pager(skip, limit, count, go) {
  if (skip === 0 && count < limit) return null;
  return h("div", { class: "pager" },
    h("button", { class: "btn secondary small", disabled: skip === 0, onclick: () => go(Math.max(0, skip - limit)) }, "← Atgal"),
    h("span", { class: "muted small" }, `${skip + 1}–${skip + count}`),
    h("button", { class: "btn secondary small", disabled: count < limit, onclick: () => go(skip + limit) }, "Toliau →"));
}

// ---------- the route line ----------
/** stops: [{name, city, type, state: "done"|"here"|"todo", meta, tag}] */
export function routeLine(stops) {
  return h("ol", { class: "route" }, stops.map((s) => h("li", { class: `${s.state} ${s.type === "sorting_center" ? "sc" : ""}` },
    h("span", { class: "stop" }),
    h("div", { class: "name" }, facilityName(s.name), s.tag ? h("span", { class: "here-tag" }, s.tag) : null),
    s.meta ? h("div", { class: "meta" }, s.meta) : null)));
}

// ---------- charts (plain divs, no library) ----------
export function hbars(items, { fmt = (v) => fmtNum(v, 0), cls = "" } = {}) {
  if (!items.length) return empty("Kol kas nėra duomenų.");
  const max = Math.max(...items.map((i) => i.value), 0) || 1;
  return h("div", { class: "hbars" }, items.map((i) => h("div", { class: "hbar" },
    h("span", { class: "lab", title: i.label }, i.label),
    h("div", { class: "track" }, h("div", { class: `fill ${i.cls || cls}`, style: `width:${Math.max((i.value / max) * 100, 0)}%` })),
    h("span", { class: "val" }, fmt(i.value)))));
}
export function columns(items) {
  if (!items.length) return empty("Kol kas nėra duomenų.");
  const max = Math.max(...items.map((i) => i.value), 0) || 1;
  return h("div", { class: "cols-chart" }, items.map((i) => h("div", { class: "col" },
    h("span", { class: "n" }, i.value),
    h("div", { class: "bar", style: `height:${(i.value / max) * 100}%` }),
    h("span", { class: "x-lab" }, i.label))));
}
export const kpi = (value, label) => h("div", { class: "kpi" }, h("b", {}, value), h("span", {}, label));
