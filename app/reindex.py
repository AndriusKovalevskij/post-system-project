"""
Rebuild the Elasticsearch search indexes from MongoDB and Neo4j.

    python -m app.reindex

Use it when search results look wrong or incomplete (for example after wiping Elasticsearch).
The API server does not need to be running, but Docker must be.
"""
import asyncio

from app.db import elastic, mongo, neo4j_db
from app.services import search


async def main():
    await mongo.connect()
    await neo4j_db.connect()
    await elastic.connect()
    counts = await search.reindex_all()
    print("Indexed:", counts)
    await elastic.close()
    await neo4j_db.close()
    await mongo.close()


if __name__ == "__main__":
    asyncio.run(main())
