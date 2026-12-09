import { api } from "../api.js";
import { h, field, pageHead, statusBadge, routeLine, fmtDate, empty, errorMessage } from "../ui.js";
import { facilityName } from "../labels.js";

// Public tracking: works without logging in. The server decides how much history you may see.
export async function render({ user, params }) {
  const num = h("input", { placeholder: "PS0000000000", value: params.tn || "", "aria-label": "Sekimo numeris", autocomplete: "off" });
  const form = h("form", { class: "row", style: "align-items:flex-end;margin-bottom:1.2rem", onsubmit: (e) => {
    e.preventDefault();
    if (num.value.trim()) location.hash = "#/track/" + encodeURIComponent(num.value.trim().toUpperCase());
  } }, h("div", { style: "min-width:260px" }, field("Sekimo numeris", num)), h("button", { class: "btn", type: "submit", style: "margin-bottom:.9rem" }, "Sekti"));
  const result = h("div", {});
  const root = h("div", { style: "max-width:760px" }, pageHead("Siuntos sekimas", "Įveskite numerį, kurį gavote siųsdami ar gaudami siuntą."), form, result);

  if (params.tn) {
    try {
      const t = await api("GET", `/tracking/${encodeURIComponent(params.tn)}`);
      const delivered = t.status === "delivered";
      const stops = [
        { name: t.origin, state: "done", meta: null },
        { name: t.destination, state: delivered ? "done" : "todo", meta: delivered ? null : `Numatomas pristatymas ${fmtDate(t.eta)}`, tag: delivered ? "Pristatyta" : null },
      ];
      result.append(h("div", { class: "stack" },
        h("div", { class: "card" },
          h("div", { class: "row between" }, h("div", { class: "trackno" }, t.tracking_number), statusBadge(t.status)),
          h("p", { style: "margin:.8rem 0 0" }, t.current_location ? ["Dabar: ", h("strong", {}, facilityName(t.current_location))] : "Siunta kelyje tarp objektų."),
          h("div", { style: "margin-top:1.2rem" }, routeLine(stops))),
        h("div", { class: "card" }, h("h2", {}, "Istorija"),
          t.history_visible && t.history
            ? h("ul", { class: "timeline" }, [...t.history].reverse().map((e) => h("li", {},
              h("time", {}, fmtDate(e.at)), h("div", {}, statusBadge(e.status), " ", e.facility_name ? facilityName(e.facility_name) : "", e.note ? h("div", { class: "muted small" }, e.note) : null))))
            : h("p", { class: "muted" }, user ? "Siuntėjas apribojo, kas mato išsamią istoriją." : "Siuntėjas apribojo išsamią istoriją. Prisijungę kaip siuntėjas ar gavėjas, galbūt ją matysite."))));
    } catch (e) {
      result.append(e.status === 404 ? empty("Tokios siuntos nerasta. Patikrinkite numerį.") : h("div", { class: "notice bad" }, errorMessage(e)));
    }
  }
  return root;
}
