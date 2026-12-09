import { api, token } from "../api.js";
import { h, field, toast, errorMessage } from "../ui.js";

const DEMO = [
  ["Administratorius", "admin@post.lt", "Admin12345!"],
  ["Operatorius", "operator@post.lt", "Demo12345"],
  ["Kurjeris", "courier@post.lt", "Demo12345"],
  ["Rūšiuotojas (Vilnius)", "sorter.vilnius@post.lt", "Demo12345"],
  ["Klientas Jonas", "jonas@test.lt", "Demo12345"],
  ["Klientė Ona", "ona@test.lt", "Demo12345"],
];

export function loginScreen({ onLoggedIn, brandMark }) {
  let mode = "login";
  const box = h("div", {});

  async function finish(email, password) {
    const r = await api("POST", "/auth/login", { body: { email, password }, auth: false });
    token.set(r.access_token);
    await onLoggedIn();
  }

  function draw() {
    const msg = h("div", { class: "notice bad", hidden: true, role: "alert" });
    const showErr = (e) => { msg.hidden = false; msg.textContent = errorMessage(e); };
    let form;
    if (mode === "login") {
      const email = h("input", { type: "email", autocomplete: "username", required: true, name: "email" });
      const pass = h("input", { type: "password", autocomplete: "current-password", required: true, name: "password" });
      form = h("form", { onsubmit: async (e) => {
        e.preventDefault(); msg.hidden = true;
        try { await finish(email.value.trim(), pass.value); } catch (err) { showErr(err); }
      } },
      h("h2", {}, "Prisijungimas"), msg,
      field("El. paštas", email), field("Slaptažodis", pass),
      h("div", { class: "row" }, h("button", { class: "btn", type: "submit" }, "Prisijungti"),
        h("button", { class: "btn secondary", type: "button", onclick: () => { mode = "register"; draw(); } }, "Registruotis")));
      box.replaceChildren(form, demo(email, pass), tracking());
    } else {
      const f = {
        first_name: h("input", { required: true, maxlength: 50, autocomplete: "given-name" }),
        last_name: h("input", { required: true, maxlength: 50, autocomplete: "family-name" }),
        birth_year: h("input", { type: "number", required: true, min: 1900, max: new Date().getFullYear(), value: 2000 }),
        phone: h("input", { required: true, placeholder: "+37060000000", autocomplete: "tel" }),
        email: h("input", { type: "email", required: true, autocomplete: "email" }),
        password: h("input", { type: "password", required: true, minlength: 8, maxlength: 64, autocomplete: "new-password" }),
      };
      form = h("form", { onsubmit: async (e) => {
        e.preventDefault(); msg.hidden = true;
        try {
          await api("POST", "/auth/register", { auth: false, body: {
            first_name: f.first_name.value.trim(), last_name: f.last_name.value.trim(),
            birth_year: Number(f.birth_year.value), email: f.email.value.trim(),
            phone: f.phone.value.trim(), password: f.password.value } });
          toast("Paskyra sukurta");
          await finish(f.email.value.trim(), f.password.value);
        } catch (err) { showErr(err); }
      } },
      h("h2", {}, "Nauja paskyra"), msg,
      h("div", { class: "form-grid" },
        field("Vardas", f.first_name), field("Pavardė", f.last_name),
        field("Gimimo metai", f.birth_year), field("Telefonas", f.phone)),
      field("El. paštas", f.email), field("Slaptažodis", f.password, "Bent 8 simboliai."),
      h("div", { class: "row" }, h("button", { class: "btn", type: "submit" }, "Sukurti paskyrą"),
        h("button", { class: "btn secondary", type: "button", onclick: () => { mode = "login"; draw(); } }, "Jau turiu paskyrą")));
      box.replaceChildren(form);
    }
  }

  function demo(email, pass) {
    return h("details", { class: "demo" },
      h("summary", {}, "Demonstracinės paskyros"),
      h("p", { class: "muted small", style: "margin-top:.5rem" }, "Egzistuoja, jei paleidote demo skriptus (python -m app.demo_step5 ir kt.). Paspauskite, kad užpildytumėte formą."),
      h("div", { class: "chips" }, DEMO.map(([label, em, pw]) => h("button", { type: "button", onclick: () => { email.value = em; pass.value = pw; pass.focus(); } }, label))));
  }

  function tracking() {
    const num = h("input", { placeholder: "PS0000000000", "aria-label": "Sekimo numeris" });
    return h("form", { class: "demo", onsubmit: (e) => { e.preventDefault(); if (num.value.trim()) location.hash = "#/track/" + encodeURIComponent(num.value.trim().toUpperCase()); } },
      h("strong", {}, "Sekti siuntą be prisijungimo"),
      h("div", { class: "row", style: "margin-top:.6rem" }, h("div", { class: "grow" }, num), h("button", { class: "btn secondary", type: "submit" }, "Sekti")));
  }

  draw();
  return h("div", { class: "login" },
    h("section", { class: "login-art" },
      h("div", { class: "brand" }, brandMark(), "Pašto sistema"),
      h("div", {},
        h("h1", {}, "Kur dabar jūsų siunta?"),
        h("div", { class: "login-route", "aria-hidden": "true" },
          h("i", {}), h("b", {}), h("i", { class: "sc" }), h("b", {}), h("i", { class: "sc here" }), h("b", { class: "todo" }), h("i", { class: "sc" }), h("b", { class: "todo" }), h("i", {})),
        h("div", { class: "login-labels", "aria-hidden": "true" }, h("span", {}, "Siuntėjas"), h("span", {}, "Rūšiavimo centras"), h("span", {}, "Gavėjas")),
        h("p", { style: "margin-top:1.4rem" }, "Siųskite, sekite ir atsiimkite siuntas, rezervuokite paštomatų langelius ir pateikite pretenzijas vienoje vietoje.")),
      h("span", { class: "muted small" }, "Kursinis projektas: MongoDB, Neo4j, Redis, Elasticsearch")),
    h("section", { class: "login-form" }, box));
}
