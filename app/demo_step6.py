"""
Step 6 demo (locker reservations). Run it while uvicorn is running:   python -m app.demo_step6

It creates a small locker, makes parcels, reserves compartments (including 6 requests at the
same moment for the last compartment), cancels, and finally takes one parcel all the way into
the compartment and out again.
"""
import concurrent.futures as cf
import sys
import time

from app.config import settings
from app.demo_step5 import PASSWORD, call, login, ok, step

SHORT = {" sorting centre": " SC", " terminal": ""}


def main():
    status, health = call("GET", "/health")
    if status != 200 or any(v != "ok" for v in health.values()):
        sys.exit(f"Health check failed: {health}")

    step("Admin logs in, makes sure the demo accounts exist")
    admin = login(settings.admin_email, settings.admin_password)
    fac = {f["name"]: f["id"] for f in ok("facilities", call("GET", "/facilities", admin))}
    for email, first, phone in (("jonas@test.lt", "Jonas", "+37060000001"),
                                ("ona@test.lt", "Ona", "+37061234567")):
        call("POST", "/auth/register", body={
            "first_name": first, "last_name": "Demo", "birth_year": 1995, "email": email,
            "phone": phone, "password": PASSWORD})
    call("POST", "/users", admin, {
        "first_name": "Operator", "last_name": "Demo", "birth_year": 1990,
        "email": "operator@post.lt", "phone": "+37060000002", "password": PASSWORD,
        "role": "operator", "facility_id": None})
    jonas = login("jonas@test.lt", PASSWORD)
    ona = login("ona@test.lt", PASSWORD)
    operator = login("operator@post.lt", PASSWORD)

    step("Operator creates a small locker at Klaipėda Centras: 2 S, 1 M, 1 L")
    dest = fac["Klaipėda Centras terminal"]
    locker = ok("create locker", call("POST", "/lockers", operator, {
        "terminal_id": dest, "city": "Klaipėda", "address": f"Demo locker {int(time.time())}",
        "public": True, "compartments": {"S": 2, "M": 1, "L": 1}}))
    lid = locker["id"]
    print(f"  locker {lid[-6:]}: {locker['address']}")

    def show(token, title="  Compartments now"):
        a = ok("availability", call("GET", f"/lockers/{lid}/availability", token))
        cells = "  ".join(f"{c['number']}{c['size']}:{c['state']}"
                          + (f"({c['tracking_number'][-4:]})" if c["tracking_number"] else "")
                          for c in a["compartments"])
        print(f"{title}: {cells}   free={a['free']}")

    step("Jonas creates 5 parcels for Ona, all addressed to this locker")
    def new_parcel(size, kg):
        p = ok("create parcel", call("POST", "/parcels", jonas, {
            "recipient": {"name": "Ona Demo", "phone": "+37061234567", "address": "Demo street 1"},
            "size": size, "weight_kg": kg, "origin_terminal_id": fac["Vilnius Centras terminal"],
            "destination_terminal_id": dest, "locker_id": lid, "visibility": "anyone"}))
        return p["tracking_number"]
    p1, p2, p3 = new_parcel("S", 1), new_parcel("S", 1), new_parcel("S", 1)
    p4, p5 = new_parcel("M", 3), new_parcel("M", 3)
    print(f"  S: {p1} {p2} {p3}    M: {p4} {p5}")

    def reserve(token, tn, body=None):
        return call("POST", f"/parcels/{tn}/reservation", token, body)

    step("Reserving: one compartment per parcel, one parcel per compartment")
    s, r = reserve(jonas, p1)
    print(f"  {p1[-4:]} auto            -> {s}, compartment {r['compartment']}")
    s, r = reserve(jonas, p2, {"compartment": 1})
    print(f"  {p2[-4:]} asks for no. 1  -> {s}: {r['detail']}")
    s, r = reserve(jonas, p2)
    print(f"  {p2[-4:]} auto            -> {s}, compartment {r['compartment']}")
    s, r = reserve(jonas, p3)
    print(f"  {p3[-4:]} auto (S is full) -> {s}: {r['detail']}")
    s, r = reserve(jonas, p1)
    print(f"  {p1[-4:]} again            -> {s}: {r['detail']}")
    show(jonas)

    step("Six requests at the same moment for the single M compartment")
    with cf.ThreadPoolExecutor(6) as ex:
        results = list(ex.map(lambda t: reserve(jonas, t), [p4, p4, p4, p5, p5, p5]))
    won = [r for s, r in results if s == 201]
    print(f"  {len(won)} accepted, {len(results) - len(won)} refused "
          f"(expected exactly 1 accepted)")
    show(jonas)

    step("Jonas cancels the reservation of the first parcel; the freed compartment is reusable")
    s, r = call("DELETE", f"/parcels/{p1}/reservation", jonas)
    print(f"  cancel {p1[-4:]} -> {s}, status {r['status']}")
    s, r = reserve(jonas, p3)
    print(f"  {p3[-4:]} auto -> {s}, compartment {r['compartment']}")
    show(jonas)

    step("The operator cannot delete a locker that has reservations")
    s, r = call("DELETE", f"/lockers/{lid}", operator)
    print(f"  DELETE /lockers/... -> {s}: {r['detail']}")

    step(f"Parcel {p2[-4:]} travels to Klaipėda Centras (the operator scans it along the route)")
    route = ok("parcel", call("GET", f"/parcels/{p2}", jonas))["route"]["path"]
    def patch(new_status, facility=None):
        body = {"status": new_status, "facility_id": facility}
        ok(f"patch {new_status}", call("PATCH", f"/parcels/{p2}/status", operator, body))
        print(f"  {new_status}")
    patch("accepted", route[0]["id"])
    patch("in_transit", route[0]["id"])
    for node in route[1:-1]:
        patch("at_sorting_center", node["id"])
        patch("in_transit", node["id"])
    patch("arrived_at_terminal", route[-1]["id"])

    step("The operator puts it into the reserved compartment")
    patch("in_locker")
    show(operator, "  Operator view (sees tracking numbers)")

    step("Ona (the recipient) looks up her compartment and picks the parcel up")
    s, r = call("GET", f"/parcels/{p2}/reservation", ona)
    print(f"  compartment {r['compartment']} at {r['locker']['address']}, status {r['status']}")
    s, r = call("POST", f"/parcels/{p2}/pickup", ona)
    print(f"  pickup -> {s}, parcel status {r['status']}")
    show(jonas)
    s, r = call("GET", f"/parcels/{p2}/reservation", ona)
    print(f"  reservation is now: {r['status']}")

    print("\nDone. Open http://localhost:8000/docs and look at the 'lockers' group.")


if __name__ == "__main__":
    main()
