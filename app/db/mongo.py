from pymongo import AsyncMongoClient, ASCENDING
from app.config import settings

client = AsyncMongoClient(settings.mongo_url, tz_aware=True)

def get_db():
    return client[settings.mongo_db]


async def connect():
    global client
    client = AsyncMongoClient(settings.mongo_url, tz_aware=True)
    await client.admin.command("ping")
    db = get_db()
    # Indexes
    await db.users.create_index("email", unique=True)
    await db.parcels.create_index("tracking_number", unique=True)
    await db.parcels.create_index("sender_id")
    await db.lockers.create_index([("city", ASCENDING), ("address", ASCENDING)])
    await db.claims.create_index("user_id")
    await db.events.create_index([("type", ASCENDING), ("created_at", ASCENDING)])
    await db.lockers.create_index("terminal_id")
    await db.parcels.create_index("recipient.phone_normalized")
    await db.parcels.create_index("destination_terminal_id")
    await db.parcels.create_index([("status", ASCENDING), ("created_at", -1)])
    # Step 5: logistics
    await db.parcels.create_index("dispatch_id", sparse=True)
    await db.dispatches.create_index([("status", ASCENDING), ("created_at", -1)])
    await db.dispatches.create_index("from_facility.id")
    await db.dispatches.create_index("to_facility.id")
    await db.sorting_events.create_index([("facility_id", ASCENDING), ("at", -1)])
    await db.sorting_events.create_index("tracking_number")
    # Step 6: reservations. UNIQUE only among live reservations (partial indexes), so old
    # released/cancelled/expired ones never block a compartment or a parcel.
    live = {"live": True}
    await db.reservations.create_index([("locker_id", ASCENDING), ("compartment", ASCENDING)],
                                       unique=True, partialFilterExpression=live)
    await db.reservations.create_index("tracking_number", unique=True,
                                       partialFilterExpression=live)
    await db.reservations.create_index([("tracking_number", ASCENDING), ("created_at", -1)])
    # Step 8: claims. One LIVE (submitted/confirmed) claim per parcel, type and user.
    await db.claims.create_index([("tracking_number", ASCENDING), ("type", ASCENDING),
                                  ("user_id", ASCENDING)],
                                 unique=True, partialFilterExpression=live)
    await db.claims.create_index([("status", ASCENDING), ("created_at", -1)])
    await db.claims.create_index("tracking_number")

    # Step 9: reports scan these by time
    await db.users.create_index("created_at")
    await db.parcels.create_index("created_at")
    await db.events.create_index("created_at")
    await db.sorting_events.create_index("facility_id")
    await db.reservations.create_index("locker_id")

async def close():
    if client:
        await client.close()