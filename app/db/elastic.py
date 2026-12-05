from elasticsearch import AsyncElasticsearch
from app.config import settings

client: AsyncElasticsearch | None = None


def get_es() -> AsyncElasticsearch:
    return client


async def connect():
    global client
    client = AsyncElasticsearch(settings.elastic_url)
    await client.info()
    # Create indexes if missing
    if not await client.indices.exists(index="parcels"):
        await client.indices.create(
            index="parcels",
            mappings={
                "properties": {
                    "tracking_number": {"type": "keyword"},
                    "recipient_name": {"type": "text"},
                    "recipient_address": {"type": "text"},
                    "status": {"type": "keyword"},
                }
            },
        )
    if not await client.indices.exists(index="lockers"):
        await client.indices.create(
            index="lockers",
            mappings={
                "properties": {
                    "city": {"type": "text", "fields": {"raw": {"type": "keyword"}}},
                    "address": {"type": "text"},
                    "public": {"type": "boolean"},
                }
            },
        )


async def close():
    if client:
        await client.close()