from neo4j import AsyncGraphDatabase, AsyncDriver
from app.config import settings

driver: AsyncDriver | None = None


def get_driver() -> AsyncDriver:
    return driver


async def connect():
    global driver
    driver = AsyncGraphDatabase.driver(
        settings.neo4j_uri, auth=(settings.neo4j_user, settings.neo4j_password)
    )
    await driver.verify_connectivity()
    async with driver.session() as session:
        await session.run(
            "CREATE CONSTRAINT facility_id IF NOT EXISTS "
            "FOR (f:Facility) REQUIRE f.id IS UNIQUE"
        )


async def close():
    if driver:
        await driver.close()