from pymongo import AsyncMongoClient, ASCENDING
from app.config import settings

client: AsyncMongoClient | None = None


def get_db():
    return client[settings.mongo_db]


async def connect():
    global client
    client = AsyncMongoClient(settings.mongo_url)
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

async def close():
    if client:
        await client.close()