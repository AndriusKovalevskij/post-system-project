import asyncio

from app.db import neo4j_db
from app.services import network

SORTING_CENTRES = [
    ("vln_sc", "Vilnius sorting centre", "Vilnius"),
    ("kns_sc", "Kaunas sorting centre", "Kaunas"),
    ("kla_sc", "Klaipėda sorting centre", "Klaipėda"),
    ("siau_sc", "Šiauliai sorting centre", "Šiauliai"),
]
TERMINALS = [
    ("vln_centras", "Vilnius Centras terminal", "Vilnius"),
    ("vln_lazdynai", "Vilnius Lazdynai terminal", "Vilnius"),
    ("kns_centras", "Kaunas Centras terminal", "Kaunas"),
    ("alytus", "Alytus terminal", "Alytus"),
    ("kla_centras", "Klaipėda Centras terminal", "Klaipėda"),
    ("palanga", "Palanga terminal", "Palanga"),
    ("siau_centras", "Šiauliai Centras terminal", "Šiauliai"),
    ("panevezys", "Panevėžys terminal", "Panevėžys"),
]
# (terminal, its sorting centre, km, minutes)
LOCAL_ROUTES = [
    ("vln_centras", "vln_sc", 12, 25), ("vln_lazdynai", "vln_sc", 9, 20),
    ("kns_centras", "kns_sc", 8, 20), ("alytus", "kns_sc", 100, 75),
    ("kla_centras", "kla_sc", 10, 20), ("palanga", "kla_sc", 30, 35),
    ("siau_centras", "siau_sc", 7, 15), ("panevezys", "siau_sc", 80, 60),
]
# (sorting centre, sorting centre, km, minutes)
TRUNK_ROUTES = [
    ("vln_sc", "kns_sc", 100, 70), ("kns_sc", "kla_sc", 210, 150),
    ("kns_sc", "siau_sc", 140, 100), ("siau_sc", "kla_sc", 170, 120),
    ("vln_sc", "siau_sc", 215, 170),
]


async def main():
    await neo4j_db.connect()
    if await network.list_facilities():
        print("Network already exists, nothing to do.")
    else:
        ids = {}
        for key, name, city in SORTING_CENTRES:
            f = await network.create_facility(name, city, f"{city} logistics park", "sorting_center", None)
            ids[key] = f["id"]
            print(f"Sorting centre {name}: {f['id']}")
        for key, name, city in TERMINALS:
            f = await network.create_facility(name, city, f"{city} central street 1", "terminal", None)
            ids[key] = f["id"]
            print(f"Terminal {name}: {f['id']}")
        for t, sc, km, mins in LOCAL_ROUTES:
            await network.create_route(ids[t], ids[sc], km, mins, "local")
        for a, b, km, mins in TRUNK_ROUTES:
            await network.create_route(ids[a], ids[b], km, mins, "trunk")
        print("Routes created.")
    await neo4j_db.close()


asyncio.run(main())