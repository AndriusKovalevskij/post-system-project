"""
Step 8 demo (claims). Run it while uvicorn is running:   python -m app.demo_step8

A client files claims about a parcel, a courier adds an explanation, an operator confirms,
rejects and resolves them, and the client follows the status of their claims.

A parcel is "late" only after its ETA, which is hours or days away. To avoid waiting, the script
moves the ETA of ONE demo parcel into the past directly in MongoDB (the only step that does not
go through the API).
"""
import sys
from datetime import datetime, timedelta, timezone

from pymongo import MongoClient

from app.config import settings
from app.demo_step5 import PASSWORD, call, login, ok, step


def expect(label, result, want):
    status, data = result
    mark = "OK " if status == want else "?? "
    detail = data.get("detail") if isinstance(data, dict) else data
    print(f"  {mark}{label} -> HTTP {status}" + (f": {detail}" if status >= 400 else ""))
    if status != want:
        sys.exit(f"Expected HTTP {want}, got {status}. Stopping.")
    return data


def table(title, claims):
    print(f"  {title}" + ("  (nothing)" if not claims else ""))
    for c in claims:
        comp = f"  compensation {c['compensation_eur']} EUR" if c["compensation_eur"] is not None else ""
        print(f"    {c['tracking_number'][-4:]}  {c['type']:<8} {c['status']:<10}{comp}"
              f"   notes: {len(c['notes'])}")


def main():
    status, health = call("GET", "/health")
    if status != 200 or any(v != "ok" for v in health.values()):
        sys.exit(f"Health check failed: {health}")

    step("Accounts (409 = already exists, that is fine)")
    admin = login(settings.admin_email, settings.admin_password)
    fac = {f["name"]: f["id"] for f in ok("facilities", call("GET", "/facilities", admin))}
    for email, first, phone in (("jonas@test.lt", "Jonas", "+37060000001"),
                                ("ona@test.lt", "Ona", "+37061234567"),
                                ("tomas@test.lt", "Tomas", "+37060000009")):
        call("POST", "/auth/register", body={
            "first_name": first, "last_name": "Demo", "birth_year": 1995, "email": email,
            "phone": phone, "password": PASSWORD})
    for email, role in (("courier@post.lt", "courier"), ("operator@post.lt", "operator")):
        call("POST", "/users", admin, {
            "first_name": role.title(), "last_name": "Demo", "birth_year": 1990, "email": email,
            "phone": "+37060000002", "password": PASSWORD, "role": role, "facility_id": None})
    jonas = login("jonas@test.lt", PASSWORD)
    ona = login("ona@test.lt", PASSWORD)
    tomas = login("tomas@test.lt", PASSWORD)
    courier = login("courier@post.lt", PASSWORD)
    operator = login("operator@post.lt", PASSWORD)

    step("Jonas sends a parcel to Ona (Vilnius Centras -> Klaipėda Centras)")
    parcel = ok("create parcel", call("POST", "/parcels", jonas, {
        "recipient": {"name": "Ona Demo", "phone": "+37061234567", "address": "Demo street 1"},
        "size": "M", "weight_kg": 3, "origin_terminal_id": fac["Vilnius Centras terminal"],
        "destination_terminal_id": fac["Klaipėda Centras terminal"], "visibility": "anyone"}))
    tn = parcel["tracking_number"]
    path = parcel["route"]["path"]
    print(f"  {tn}, price {parcel['price']} EUR, ETA {parcel['eta']}")

    def claim_body(kind, text):
        return {"tracking_number": tn, "type": kind, "description": text}

    step("Rules: a claim has to make sense for the parcel")
    expect("claim before the parcel was handed over",
           call("POST", "/claims", jonas, claim_body("damaged", "The box looks crushed on one side.")), 409)

    step("The courier takes the parcel to the sorting centre (so this courier 'handled' it)")
    ok("pickup", call("POST", "/dispatches", courier, {
        "from_facility_id": path[0]["id"], "to_facility_id": path[1]["id"],
        "tracking_numbers": [tn]}))
    print(f"  {tn} -> in transit")
    expect("late claim, but the ETA has not passed",
           call("POST", "/claims", jonas, claim_body("late", "The parcel is later than promised.")), 409)
    expect("lost claim, but the ETA has not passed",
           call("POST", "/claims", jonas, claim_body("lost", "I think the parcel was lost.")), 409)

    step("Who may file: only the sender or the recipient")
    expect("Tomas (not involved)",
           call("POST", "/claims", tomas, claim_body("damaged", "The box looks crushed on one side.")), 404)
    expect("operator cannot file claims",
           call("POST", "/claims", operator, claim_body("damaged", "The box looks crushed on one side.")), 403)

    step("Jonas and Ona each file a 'damaged' claim")
    damaged = expect("Jonas: damaged", call("POST", "/claims", jonas, claim_body(
        "damaged", "The box arrived crushed on one side, the content may be broken.")), 201)
    expect("Jonas again, same parcel and type (one open claim only)",
           call("POST", "/claims", jonas, claim_body("damaged", "Filing the same thing again.")), 409)
    expect("Ona: damaged (her own claim)", call("POST", "/claims", ona, claim_body(
        "damaged", "I saw the same crushed box when it was in the sorting centre.")), 201)

    step("Time passes: we move the ETA 3 hours into the past (directly in MongoDB)")
    mongo = MongoClient(settings.mongo_url)
    mongo[settings.mongo_db].parcels.update_one(
        {"tracking_number": tn}, {"$set": {"eta": datetime.now(timezone.utc) - timedelta(hours=3)}})
    mongo.close()
    late = expect("Jonas: late", call("POST", "/claims", jonas, claim_body(
        "late", "The parcel should have arrived three hours ago.")), 201)
    lost = expect("Jonas: lost", call("POST", "/claims", jonas, claim_body(
        "lost", "Still no sign of the parcel, the tracking has not moved.")), 201)

    step("Visibility")
    table("Jonas sees his own claims:", ok("list", call("GET", "/claims", jonas)))
    table("Ona sees only hers:", ok("list", call("GET", "/claims", ona)))
    table("Tomas sees:", ok("list", call("GET", "/claims", tomas)) or [])
    table("The courier sees claims about parcels they handled:", ok("list", call("GET", "/claims", courier)))
    expect("Tomas opens Jonas's claim", call("GET", f"/claims/{damaged['id']}", tomas), 404)

    step("The courier explains what happened (clients and operators can read it)")
    expect("courier adds a note", call("POST", f"/claims/{damaged['id']}/notes", courier, {
        "text": "The parcel was intact and dry when I took it over at Vilnius Centras."}), 201)
    expect("client cannot add notes", call("POST", f"/claims/{damaged['id']}/notes", jonas, {
        "text": "Let me add my own explanation."}), 403)
    mine = ok("claim", call("GET", f"/claims/{damaged['id']}", jonas))
    n = mine["notes"][0]
    print(f"  Jonas reads the note from the {n['by_role']}: \"{n['text']}\"  (staff id hidden: {n['by']})")

    step("The operator decides")
    expect("courier cannot decide", call("PATCH", f"/claims/{damaged['id']}/status", courier,
                                        {"status": "confirmed"}), 403)
    expect("reject without a reason",
           call("PATCH", f"/claims/{late['id']}/status", operator, {"status": "rejected"}), 422)
    expect("compensation higher than the parcel price",
           call("PATCH", f"/claims/{damaged['id']}/status", operator,
                {"status": "confirmed", "compensation_eur": 1000}), 422)
    expect("submitted -> resolved (skips confirmation)",
           call("PATCH", f"/claims/{damaged['id']}/status", operator, {"status": "resolved"}), 409)
    expect("damaged: confirmed with half of the price", call(
        "PATCH", f"/claims/{damaged['id']}/status", operator,
        {"status": "confirmed", "note": "Photo checked.",
         "compensation_eur": round(parcel["price"] / 2, 2)}), 200)
    expect("late: rejected with a reason", call(
        "PATCH", f"/claims/{late['id']}/status", operator,
        {"status": "rejected", "note": "The scan history shows the delay was announced."}), 200)
    expect("lost: confirmed", call("PATCH", f"/claims/{lost['id']}/status", operator,
                                  {"status": "confirmed"}), 200)
    expect("lost: resolved with the full price", call(
        "PATCH", f"/claims/{lost['id']}/status", operator,
        {"status": "resolved", "note": "Refunded.", "compensation_eur": parcel["price"]}), 200)
    expect("a resolved claim is final", call(
        "PATCH", f"/claims/{lost['id']}/status", operator, {"status": "confirmed"}), 409)

    step("Jonas follows his claims")
    table("Jonas sees:", ok("list", call("GET", "/claims", jonas)))
    rej = ok("claim", call("GET", f"/claims/{late['id']}", jonas))
    last = rej["history"][-1]
    print(f"  Why was 'late' rejected? \"{last['note']}\"  (by {last['by_role']})")
    s, data = call("GET", "/claims?status=submitted", operator)
    print(f"  Operator: claims still waiting for a decision: {len(data)}")

    print("\nDone. In Swagger (/docs), group 'claims', try the same calls with the tokens you know.")


if __name__ == "__main__":
    main()
