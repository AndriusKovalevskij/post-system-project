from elasticsearch import AsyncElasticsearch
from app.config import settings

client: AsyncElasticsearch | None = None

# Step 7: new index names. The old `parcels` / `lockers` indexes (empty, no custom analyzer)
# are left alone; they can be deleted by hand.
PARCELS, LOCKERS, FACILITIES = "post_parcels", "post_lockers", "post_facilities"

# Lithuanian letters are folded to plain ASCII (ė -> e, Š -> s), so a user typing
# "siauliai" still finds "Šiauliai".
SETTINGS = {"analysis": {"analyzer": {"folded": {
    "type": "custom", "tokenizer": "standard", "filter": ["lowercase", "asciifolding"]}}}}
TEXT = {"type": "text", "analyzer": "folded"}

MAPPINGS = {
    PARCELS: {"properties": {
        "tracking_number": {"type": "keyword"},
        "sender_id": {"type": "keyword"},
        "recipient_phone": {"type": "keyword"},   # last 8 digits, same as Mongo phone_normalized
        "recipient_name": TEXT,
        "recipient_address": TEXT,
        "origin": TEXT,
        "destination": TEXT,
        "status": {"type": "keyword"},
        "size": {"type": "keyword"},
        "created_at": {"type": "date"},
    }},
    LOCKERS: {"properties": {
        "terminal_id": {"type": "keyword"},
        "terminal_name": TEXT,
        "city": {**TEXT, "fields": {"raw": {"type": "keyword"}}},
        "address": TEXT,
        "public": {"type": "boolean"},
        "created_at": {"type": "date"},
    }},
    FACILITIES: {"properties": {
        "name": TEXT,
        "city": {**TEXT, "fields": {"raw": {"type": "keyword"}}},
        "address": TEXT,
        "type": {"type": "keyword"},
        "status": {"type": "keyword"},
    }},
}


def get_es() -> AsyncElasticsearch:
    return client


async def create_indexes(drop: bool = False) -> None:
    """Create the search indexes that are missing (drop=True deletes and recreates them)."""
    for name, mappings in MAPPINGS.items():
        if drop:
            await client.indices.delete(index=name, ignore_unavailable=True)
        if not await client.indices.exists(index=name):
            await client.indices.create(index=name, settings=SETTINGS, mappings=mappings)


async def connect():
    global client
    client = AsyncElasticsearch(settings.elastic_url)
    await client.info()
    await create_indexes()


async def close():
    if client:
        await client.close()
