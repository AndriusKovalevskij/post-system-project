"""
Step 7 demo (search). Run it while uvicorn is running:   python -m app.demo_step7

It creates three parcels with Lithuanian names and addresses, then searches them the way a
person would: with typos, without Lithuanian letters, by phone number, as different users.
"""
import sys
import time

from app.config import settings
from app.demo_step5 import PASSWORD, call, login, ok, step


def main():
    status, health = call("GET", "/health")
    if status != 200 or any(v != "ok" for v in health.values()):
        sys.exit(f"Health check failed: {health}")

    step("Admin logs in, makes sure the demo accounts exist")
    admin = login(settings.admin_email, settings.admin_password)
    fac = {f["name"]: f["id"] for f in ok("facilities", call("GET", "/facilities", admin))}
    for email, first, phone in (("jonas@test.lt", "Jonas", "+37060000001"),
                                ("ona@test.lt", "Ona", "+37061234567"),
                                ("tomas@test.lt", "Tomas", "+37069999999")):
        call("POST", "/auth/register", body={
            "first_name": first, "last_name": "Demo", "birth_year": 1995, "email": email,
            "phone": phone, "password": PASSWORD})
    call("POST", "/users", admin, {
        "first_name": "Operator", "last_name": "Demo", "birth_year": 1990,
        "email": "operator@post.lt", "phone": "+37060000002", "password": PASSWORD,
        "role": "operator", "facility_id": None})
    jonas = login("jonas@test.lt", PASSWORD)
    ona = login("ona@test.lt", PASSWORD)
    tomas = login("tomas@test.lt", PASSWORD)
    operator = login("operator@post.lt", PASSWORD)

    step("Jonas creates 3 parcels")
    def new_parcel(name, phone, address, dest):
        p = ok("create parcel", call("POST", "/parcels", jonas, {
            "recipient": {"name": name, "phone": phone, "address": address}, "size": "S",
            "weight_kg": 1, "origin_terminal_id": fac["Vilnius Centras terminal"],
            "destination_terminal_id": fac[dest], "visibility": "anyone"}))
        print(f"  {p['tracking_number']}  {name}, {address}")
        return p["tracking_number"]
    a = new_parcel("Petras Petraitis", "+37062223344", "Gedimino pr. 5, Vilnius", "Kaunas Centras terminal")
    b = new_parcel("Ona Onaitytė", "+37061234567", "Laisvės al. 10, Kaunas", "Klaipėda Centras terminal")
    c = new_parcel("Rūta Šimkutė", "+37065556677", "Taikos pr. 3, Klaipėda", "Šiauliai Centras terminal")

    step("Operator adds two lockers in Klaipėda (one public, one technical)")
    for address, public in (("Žvejų g. 7", True), ("Žvejų g. 9", False)):
        ok("locker", call("POST", "/lockers", operator, {
            "terminal_id": fac["Klaipėda Centras terminal"], "city": "Klaipėda",
            "address": address, "public": public, "compartments": {"S": 2}}))
        print(f"  {address}  ({'public' if public else 'technical'})")

    print("\n  Elasticsearch makes new data searchable about a second after it is written...")
    time.sleep(2)

    def parcels(token, who, **params):
        qs = "&".join(f"{k}={v}" for k, v in params.items())
        r = ok("search", call("GET", f"/search/parcels?{qs}", token))
        names = ", ".join(f"{h['recipient_name']} ({h['tracking_number'][-4:]})" for h in r["hits"]) or "nothing"
        print(f"  {who:<9} {qs or '(empty search)':<28} -> {r['total']}: {names}")

    step("Searching parcels")
    parcels(jonas, "Jonas", q=a[:8])
    parcels(jonas, "Jonas", q="petraitys")
    parcels(jonas, "Jonas", q="onaityte")
    parcels(jonas, "Jonas", q="gedimino")
    parcels(jonas, "Jonas", q="62223344")
    parcels(jonas, "Jonas", q="klaipeda")

    step("Who may see what")
    parcels(tomas, "Tomas", q="petraitis")
    parcels(ona, "Ona")
    parcels(operator, "Operator", q="petraitis")

    step("A status change shows up in search")
    origin = ok("parcel", call("GET", f"/parcels/{a}", jonas))["route"]["path"][0]["id"]
    ok("accept", call("PATCH", f"/parcels/{a}/status", operator,
                      {"status": "accepted", "facility_id": origin}))
    time.sleep(2)
    parcels(jonas, "Jonas", status="accepted")
    parcels(jonas, "Jonas", status="created")

    step("Lockers and terminals")
    def lockers(token, who, **params):
        qs = "&".join(f"{k}={v}" for k, v in params.items())
        r = ok("search", call("GET", f"/search/lockers?{qs}", token))
        print(f"  {who:<9} lockers {qs:<22} -> {', '.join(h['address'] + ('' if h['public'] else ' [technical]') for h in r['hits'])}")
    lockers(jonas, "Jonas", q="zveju")
    lockers(operator, "Operator", q="zveju")
    def terminals(token, who, **params):
        qs = "&".join(f"{k}={v}" for k, v in params.items())
        r = ok("search", call("GET", f"/search/terminals?{qs}", token))
        print(f"  {who:<9} terminals {qs:<28} -> {', '.join(h['name'] for h in r['hits'])}")
    terminals(jonas, "Jonas", q="siauliai")
    terminals(operator, "Operator", q="siauliai")

    print("\nDone. Open http://localhost:8000/docs and look at the 'search' group.")


if __name__ == "__main__":
    main()
