"""
Step 9 demo (events and reports). Run it while uvicorn is running:   python -m app.demo_step9

It creates some activity (parcels, deliveries, tracking views, a locker reservation), then asks
every report and shows how the Redis cache behaves.

Parcels are only "late" after their ETA, which is far away. To avoid waiting, the script moves the
ETA of two demo parcels into the past directly in MongoDB (the only step outside the API).
"""
import sys
import time
from datetime import datetime, timedelta, timezone

from pymongo import MongoClient

from app.config import settings
from app.demo_step5 import PASSWORD, call, login, ok, step


def show(title, report, limit=8, fmt=None):
    flag = "from Redis cache" if report["cached"] else "computed now"
    print(f"\n  {title}   [{flag}]")
    print(f"    summary: {report['summary']}")
    for row in report["rows"][:limit]:
        print("    " + (fmt(row) if fmt else str(row)))
    if len(report["rows"]) > limit:
        print(f"    ... {len(report['rows']) - limit} more row(s)")


def main():
    status, health = call("GET", "/health")
    if status != 200 or any(v != "ok" for v in health.values()):
        sys.exit(f"Health check failed: {health}")

    step("Accounts (409 = already exists, that is fine)")
    admin = login(settings.admin_email, settings.admin_password)
    fac = {f["name"]: f["id"] for f in ok("facilities", call("GET", "/facilities", admin))}
    for email, first, phone, year in (("jonas@test.lt", "Jonas", "+37060000001", 1995),
                                      ("ona@test.lt", "Ona", "+37061234567", 2004),
                                      ("tomas@test.lt", "Tomas", "+37060000009", 1962)):
        call("POST", "/auth/register", body={
            "first_name": first, "last_name": "Demo", "birth_year": year, "email": email,
            "phone": phone, "password": PASSWORD})
    call("POST", "/users", admin, {
        "first_name": "Operator", "last_name": "Demo", "birth_year": 1990,
        "email": "operator@post.lt", "phone": "+37060000002", "password": PASSWORD,
        "role": "operator", "facility_id": None})
    jonas = login("jonas@test.lt", PASSWORD)
    ona = login("ona@test.lt", PASSWORD)
    tomas = login("tomas@test.lt", PASSWORD)
    operator = login("operator@post.lt", PASSWORD)

    step("Creating activity: 3 parcels Vilnius -> Klaipėda, two of them delivered")
    origin, dest = fac["Vilnius Centras terminal"], fac["Klaipėda Centras terminal"]

    def new_parcel(token, size, kg):
        return ok("parcel", call("POST", "/parcels", token, {
            "recipient": {"name": "Ona Demo", "phone": "+37061234567", "address": "Demo street 1"},
            "size": size, "weight_kg": kg, "origin_terminal_id": origin,
            "destination_terminal_id": dest, "visibility": "anyone"}))

    parcels = [new_parcel(jonas, "S", 1), new_parcel(jonas, "M", 4), new_parcel(tomas, "S", 1)]
    tns = [p["tracking_number"] for p in parcels]

    def patch(tn, new_status, facility=None):
        ok(f"{tn} {new_status}", call("PATCH", f"/parcels/{tn}/status", operator,
                                      {"status": new_status, "facility_id": facility}))

    def deliver(parcel, stop_before_delivery=False):
        tn, path = parcel["tracking_number"], parcel["route"]["path"]
        patch(tn, "accepted", path[0]["id"])
        patch(tn, "in_transit", path[0]["id"])
        for node in path[1:-1]:
            patch(tn, "at_sorting_center", node["id"])
            patch(tn, "in_transit", node["id"])
        if stop_before_delivery:
            return
        patch(tn, "arrived_at_terminal", path[-1]["id"])
        patch(tn, "out_for_delivery")
        patch(tn, "delivered")

    deliver(parcels[0])
    deliver(parcels[1])
    deliver(parcels[2], stop_before_delivery=True)  # still on the road
    print(f"  delivered {tns[0]} and {tns[1]}; {tns[2]} is still in transit")

    step("A locker reservation (for the 'busiest lockers' report)")
    locker = ok("locker", call("POST", "/lockers", operator, {
        "terminal_id": dest, "city": "Klaipėda", "address": f"Report demo {int(time.time())}",
        "public": True, "compartments": {"S": 1}}))
    extra = new_parcel(jonas, "S", 1)
    ok("reserve", call("POST", f"/parcels/{extra['tracking_number']}/reservation", jonas,
                       {"locker_id": locker["id"]}))
    print(f"  compartment reserved in {locker['address']}")

    step("Tracking views by different people (anonymous, Jonas, Ona, Tomas, operator)")
    for who, token in (("anonymous", None), ("Jonas", jonas), ("Jonas", jonas), ("Ona", ona),
                       ("Tomas", tomas), ("operator", operator)):
        ok("track", call("GET", f"/tracking/{tns[2]}", token))
        print(f"  {who} looked at {tns[2]}")

    step("Time passes: ETA of the delivered parcel 2 and the road parcel moves 3 hours back")
    mongo = MongoClient(settings.mongo_url)
    for tn in (tns[1], tns[2]):
        mongo[settings.mongo_db].parcels.update_one(
            {"tracking_number": tn},
            {"$set": {"eta": datetime.now(timezone.utc) - timedelta(hours=3)}})
    mongo.close()
    print(f"  {tns[1]} is now 'delivered late', {tns[2]} is 'overdue'")

    # ---------------------------------------------------------------- reports
    def get(path):
        return ok(path, call("GET", "/reports" + path, operator))

    step("Who may read reports: clients get 403, operators and admins 200")
    s, _ = call("GET", "/reports/registrations", jonas)
    print(f"  Jonas (client) -> HTTP {s}")
    s, _ = call("GET", "/reports/registrations", operator)
    print(f"  operator       -> HTTP {s}")

    step("Reports (period = day / week / month, date_from and date_to are optional)")
    show("Registered clients per day", get("/registrations?period=day&refresh=true"),
         fmt=lambda r: f"{r['period']}  {r['count']}")
    show("Registered clients per month", get("/registrations?period=month&refresh=true"),
         fmt=lambda r: f"{r['period']}  {r['count']}")
    show("Parcels created per day", get("/parcels-created?period=day&refresh=true"),
         fmt=lambda r: f"{r['period']}  {r['count']} parcel(s), {r['price_sum']} EUR")
    show("Parcels per client", get("/parcels-per-client?refresh=true"),
         fmt=lambda r: f"{r['clients']} client(s) sent {r['parcels_sent']} parcel(s)")
    show("Delivery time, overall", get("/delivery-time?refresh=true"),
         fmt=lambda r: f"{r['group']}: avg {r['avg_hours']} h (min {r['min_hours']}, max {r['max_hours']}), {r['parcels']} parcels")
    show("Delivery time by size", get("/delivery-time?group_by=size&refresh=true"),
         fmt=lambda r: f"size {r['group']}: avg {r['avg_hours']} h, {r['parcels']} parcels")
    show("Delivery time by route", get("/delivery-time?group_by=route&refresh=true"),
         fmt=lambda r: f"{r['group']}: avg {r['avg_hours']} h, {r['parcels']} parcels")
    show("Late parcels, overall", get("/late-parcels?refresh=true"),
         fmt=lambda r: f"delivered {r['delivered']}, late {r['late']}, share {r['late_share']}, overdue now {r['overdue_now']}")
    show("Late parcels by destination terminal", get("/late-parcels?group_by=terminal&refresh=true"),
         fmt=lambda r: f"{r['group']}: delivered {r['delivered']}, late {r['late']}, share {r['late_share']}, overdue now {r['overdue_now']}")
    show("Busiest terminals, sorting centres and lockers", get("/busiest?top=3&refresh=true"),
         limit=12, fmt=lambda r: (
             f"terminal       {r['name']}: {r['parcels']} (sent {r['sent']}, received {r['received']})"
             if r["kind"] == "terminal" else
             f"sorting centre {r['name']}: {r['parcels_sorted']} parcels sorted"
             if r["kind"] == "sorting_center" else
             f"locker         {r['city']} {r['address']}: {r['reservations']} reservation(s)"))
    show("Tracking views per day by viewer age group",
         get("/tracking-views?by=age_group&refresh=true"),
         fmt=lambda r: f"{r['period']}  {r['group']:<10} {r['views']}")
    show("Tracking views per day: does the viewer mostly send or receive?",
         get("/tracking-views?by=profile&refresh=true"),
         fmt=lambda r: f"{r['period']}  {r['group']:<28} {r['views']}")
    show("Everything that was logged", get("/activity?period=month&refresh=true"), limit=30,
         fmt=lambda r: f"{r['period']}  {r['type']:<24} {r['count']}")

    step("Redis cache: the same report again is served from memory")
    t0 = time.perf_counter()
    a = get("/busiest?top=3&refresh=true")
    t1 = time.perf_counter()
    b = get("/busiest?top=3")
    t2 = time.perf_counter()
    print(f"  refresh=true: cached={a['cached']}  ({(t1 - t0) * 1000:.0f} ms)")
    print(f"  second call : cached={b['cached']}  ({(t2 - t1) * 1000:.0f} ms), "
          f"same generated_at: {a['generated_at'] == b['generated_at']}, "
          f"cache lives another {b['cache_ttl_seconds']} s")
    new_parcel(jonas, "S", 1)
    c = get("/parcels-created?period=day&refresh=true")
    new_parcel(jonas, "S", 1)
    d = get("/parcels-created?period=day")
    e = get("/parcels-created?period=day&refresh=true")
    print(f"  a new parcel appears only after the cache expires or with refresh=true: "
          f"cached copy total {d['summary']['total']} (cached={d['cached']}), "
          f"refreshed total {e['summary']['total']}")

    print("\nDone. In Swagger (/docs), group 'reports', log in as operator or admin and try the filters.")


if __name__ == "__main__":
    main()
