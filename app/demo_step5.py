"""
Step 5 demo. Run it while uvicorn is running:   python -m app.demo_step5

It creates the demo accounts (if missing), makes 4 parcels and moves them through the whole
network with dispatches, including a closed sorting centre that forces a re-plan.
"""
import json
import sys
import time
import urllib.error
import urllib.request

from app.config import settings

BASE = "http://localhost:8000"
PASSWORD = "Demo12345"

# Windows consoles may not be UTF-8; never crash on letters like ė or Š
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(errors="replace")


def call(method, path, token=None, body=None):
    """One HTTP call. Returns (status_code, json). Waits and retries on 429 (rate limit)."""
    while True:
        req = urllib.request.Request(
            BASE + path, method=method,
            data=json.dumps(body).encode() if body is not None else None,
            headers={"Content-Type": "application/json",
                     **({"Authorization": f"Bearer {token}"} if token else {})})
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.loads(r.read() or "null")
        except urllib.error.HTTPError as e:
            if e.code == 429:
                wait = int(e.headers.get("Retry-After", "10")) + 1
                print(f"   (rate limit, waiting {wait}s)")
                time.sleep(wait)
                continue
            raw = e.read()
            try:
                return e.code, json.loads(raw)
            except ValueError:
                return e.code, raw.decode()
        except urllib.error.URLError:
            sys.exit(f"Cannot reach {BASE}. Is uvicorn running?")


def ok(title, result, expect=(200, 201)):
    status, data = result
    if status not in expect:
        print(f"FAILED  {title}: HTTP {status}\n{json.dumps(data, indent=2)}")
        sys.exit(1)
    return data


def login(email, password):
    return ok(f"login {email}", call("POST", "/auth/login", body={"email": email,
                                                                "password": password}))["access_token"]


def step(text):
    print(f"\n=== {text}")


def show_waiting(token, fac, label):
    w = ok("waiting", call("GET", f"/facilities/{fac[label]}/waiting", token))
    print(f"  Waiting at {label}: {w['total']} parcel(s)")
    for g in w["groups"]:
        flag = "" if g["next_stop_open"] else "  [CLOSED - will be re-planned]"
        print(f"    -> {g['next_stop']['name']}: {g['count']}  {g['tracking_numbers']}{flag}")


def dispatch(token, fac, frm, to, tns, expect=(201,)):
    status, data = call("POST", "/dispatches", token, {
        "from_facility_id": fac[frm], "to_facility_id": fac[to], "tracking_numbers": tns})
    if status in expect:
        if status == 201:
            extra = f", re-planned: {data['rerouted']}" if data["rerouted"] else ""
            print(f"  Dispatch {data['id'][-6:]} {frm} -> {to}: {len(tns)} parcel(s){extra}")
    return status, data


def receive(token, dispatch_id, where):
    r = ok("receive", call("POST", f"/dispatches/{dispatch_id}/receive", token))
    for p in r["parcels"]:
        nxt = f", next stop: {p['next_stop']['name']}" if p.get("next_stop") else ""
        note = f"  ({p['note']})" if p.get("note") else ""
        print(f"  Received at {where}: {p['tracking_number']} -> {p['status']}{nxt}{note}")


def main():
    status, health = call("GET", "/health")
    if status != 200 or any(v != "ok" for v in health.values()):
        sys.exit(f"Health check failed: {health}")

    step("Admin logs in, reads the network")
    admin = login(settings.admin_email, settings.admin_password)
    fac = {f["name"].replace(" sorting centre", " SC").replace(" terminal", ""): f["id"]
           for f in ok("facilities", call("GET", "/facilities", admin))}
    # keys: 'Vilnius SC', 'Kaunas SC', 'Vilnius Centras', 'Klaipeda Centras', ...
    print(f"  {len(fac)} facilities loaded")

    step("Create demo accounts (409 = already exists, that is fine)")
    for email, first, phone in (("jonas@test.lt", "Jonas", "+37060000001"),
                                ("ona@test.lt", "Ona", "+37061234567")):
        s, _ = call("POST", "/auth/register", body={
            "first_name": first, "last_name": "Demo", "birth_year": 1995, "email": email,
            "phone": phone, "password": PASSWORD})
        print(f"  {email}: {'created' if s == 201 else 'exists'}")
    staff = [("courier@post.lt", "courier", None), ("operator@post.lt", "operator", None),
             ("sorter.vilnius@post.lt", "sorter", "Vilnius SC"),
             ("sorter.kaunas@post.lt", "sorter", "Kaunas SC"),
             ("sorter.siauliai@post.lt", "sorter", "Šiauliai SC"),
             ("sorter.klaipeda@post.lt", "sorter", "Klaipėda SC")]
    for email, role, centre in staff:
        s, _ = call("POST", "/users", admin, {
            "first_name": role.title(), "last_name": "Demo", "birth_year": 1990, "email": email,
            "phone": "+37060000002", "password": PASSWORD, "role": role,
            "facility_id": fac[centre] if centre else None})
        print(f"  {email}: {'created' if s == 201 else 'exists'}")

    step("Logging in (the login limit is 5 per minute, the script waits if needed)")
    jonas = login("jonas@test.lt", PASSWORD)
    courier = login("courier@post.lt", PASSWORD)
    operator = login("operator@post.lt", PASSWORD)
    s_vno = login("sorter.vilnius@post.lt", PASSWORD)
    s_kns = login("sorter.kaunas@post.lt", PASSWORD)
    s_siau = login("sorter.siauliai@post.lt", PASSWORD)
    s_kla = login("sorter.klaipeda@post.lt", PASSWORD)

    step("Jonas creates 4 parcels for Ona")
    def new_parcel(origin, dest, size, kg):
        p = ok("create parcel", call("POST", "/parcels", jonas, {
            "recipient": {"name": "Ona Demo", "phone": "+37061234567", "address": "Demo street 1"},
            "size": size, "weight_kg": kg, "origin_terminal_id": fac[origin],
            "destination_terminal_id": fac[dest], "visibility": "anyone"}))
        route = " > ".join(n["name"].replace(" sorting centre", " SC").replace(" terminal", "")
                           for n in p["route"]["path"])
        print(f"  {p['tracking_number']}  {route}")
        return p["tracking_number"]
    p1 = new_parcel("Vilnius Centras", "Klaipėda Centras", "M", 3)
    p2 = new_parcel("Vilnius Lazdynai", "Klaipėda Centras", "S", 1)
    p3 = new_parcel("Vilnius Centras", "Kaunas Centras", "S", 1)
    p4 = new_parcel("Vilnius Centras", "Šiauliai Centras", "S", 1)

    step("Courier looks at what waits at Vilnius Centras and collects it")
    show_waiting(courier, fac, "Vilnius Centras")
    d_a = dispatch(courier, fac, "Vilnius Centras", "Vilnius SC", [p1, p3, p4])[1]
    d_b = dispatch(courier, fac, "Vilnius Lazdynai", "Vilnius SC", [p2])[1]

    step("A courier cannot set a batch status by hand any more")
    s, _ = call("PATCH", f"/parcels/{p1}/status", courier, {"status": "at_sorting_center"})
    print(f"  PATCH status by courier -> HTTP {s} (expected 409)")

    step("Vilnius sorter receives both batches (every parcel is scanned)")
    receive(s_vno, d_a["id"], "Vilnius SC")
    receive(s_vno, d_b["id"], "Vilnius SC")
    show_waiting(s_vno, fac, "Vilnius SC")

    step("The operator closes Kaunas SC. Parcels bound for it must be re-planned")
    ok("close", call("PATCH", f"/facilities/{fac['Kaunas SC']}/close", operator))
    show_waiting(s_vno, fac, "Vilnius SC")
    s, d = dispatch(s_vno, fac, "Vilnius SC", "Kaunas SC", [p3], expect=(409,))
    print(f"  Dispatch to the closed Kaunas SC -> HTTP {s}: {d['detail']}")
    s_p, d_c = dispatch(s_vno, fac, "Vilnius SC", "Šiauliai SC", [p1, p2, p4])
    if s_p != 201:
        print(json.dumps(d_c, indent=2))
        sys.exit(1)

    step("Kaunas SC opens again, the last parcel (for Kaunas Centras) can go")
    ok("open", call("PATCH", f"/facilities/{fac['Kaunas SC']}/open", operator))
    d_d = dispatch(s_vno, fac, "Vilnius SC", "Kaunas SC", [p3])[1]

    step("Sorters in Šiauliai and Kaunas receive")
    receive(s_siau, d_c["id"], "Šiauliai SC")
    receive(s_kns, d_d["id"], "Kaunas SC")
    show_waiting(s_siau, fac, "Šiauliai SC")

    step("Last legs")
    d_e = dispatch(s_siau, fac, "Šiauliai SC", "Šiauliai Centras", [p4])[1]
    d_f = dispatch(s_siau, fac, "Šiauliai SC", "Klaipėda SC", [p1, p2])[1]
    d_g = dispatch(s_kns, fac, "Kaunas SC", "Kaunas Centras", [p3])[1]
    receive(s_kla, d_f["id"], "Klaipėda SC")
    d_h = dispatch(s_kla, fac, "Klaipėda SC", "Klaipėda Centras", [p1, p2])[1]
    for d, where in ((d_e, "Šiauliai Centras"), (d_g, "Kaunas Centras"), (d_h, "Klaipėda Centras")):
        receive(courier, d["id"], where)

    step("Result: tracking history of the first parcel (public endpoint)")
    t = ok("tracking", call("GET", f"/tracking/{p1}"))
    print(f"  {p1}: {t['status']}, ETA {t['eta']}")
    for h in t["history"]:
        print(f"    {h['at'][:19]}  {h['status']:<20} {h.get('facility_name') or '-':<28} "
              f"{h.get('note') or ''}")

    step("Sorting events of Vilnius SC (raw data for the Step 9 load reports)")
    for e in ok("sorting events", call("GET", f"/sorting-events?facility_id={fac['Vilnius SC']}",
                                      operator)):
        nxt = e["next_stop"]["name"] if e["next_stop"] else "-"
        print(f"  {e['tracking_number']} scanned, next stop: {nxt}, re-planned: {e['rerouted']}")

    print("\nDone. Open http://localhost:8000/docs to explore, or log in as admin and call "
          "GET /dispatches.")


if __name__ == "__main__":
    main()
