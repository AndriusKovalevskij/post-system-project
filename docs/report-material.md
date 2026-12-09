# Report material: Pašto sistema

Everything needed for the course report in one place: architecture, data model per database, key
tables, design decisions with reasons, example queries, requirement coverage and known limits.
Diagrams use Mermaid (GitHub and VS Code preview render them).

## 1. Architecture

```mermaid
flowchart LR
  UI[Web interface<br/>HTML + JS] -->|REST + JWT| API[FastAPI]
  SW[Swagger /docs] --> API
  API --> M[(MongoDB<br/>operational data, events, reports)]
  API --> N[(Neo4j<br/>facility network, routes)]
  API --> R[(Redis<br/>caches, locks, limits, blacklist)]
  API --> E[(Elasticsearch<br/>search copies)]
  M -. write-through after changes .-> E
  N -. terminals .-> E
```

**Polyglot persistence.** Each database answers the question it is best at:

| Question | Database | Why not another one |
|---|---|---|
| What is the state of this parcel, user, claim? | MongoDB | Rich documents, atomic single-document updates, aggregation pipelines |
| What is the fastest route between two terminals, avoiding closed ones? | Neo4j | A path query over relationships; in a relational or document store this is a hand-written graph search |
| Have we answered this already? Who holds this lock? Is this token revoked? How many requests did this IP make? | Redis | In-memory, TTLs, atomic `SET NX`, `INCR` |
| Which parcel is "Petraitis" or "Šiauliai", even typed with mistakes? | Elasticsearch | Analyzers, fuzziness, relevance scoring |

**Source of truth:** MongoDB (and Neo4j for the network). Elasticsearch and Redis hold copies that can be
rebuilt (`python -m app.reindex`, or by waiting for a TTL).

## 2. Requirement coverage

| Requirement | Where it is implemented |
|---|---|
| FR1 registration, staff created by admin | `routers/auth.py`, `routers/users.py`; role checks in `deps.py` |
| FR2 create parcel, price, tracking number, route | `routers/parcels.py`, `services/parcels.py`, `services/pricing.py`; route from Neo4j |
| FR3 locker reservation, only once | `services/reservations.py`, `services/locks.py` (Redis lock + unique partial indexes in Mongo) |
| FR4 statuses, history, visibility, allowed transitions | `services/parcels.py` (`TRANSITIONS`, `change_status`), `GET /tracking/{tn}` |
| FR5 network, routes, fastest route, ETA, close terminal, delete locker, public/technical lockers | `services/network.py` (Cypher), `routers/network.py`, `routers/lockers.py`; courier flow in `services/logistics.py` |
| FR6 search | `services/search.py`, `routers/search.py` (Elasticsearch) |
| FR7 events and reports | `services/events.py` (log), `services/reports.py` (Mongo aggregations, Redis cache), `routers/reports.py` |
| FR8 claims | `services/claims.py`, `routers/claims.py` |
| Mongo: users, parcels, lockers, claims | collections in section 3 |
| Neo4j: terminals and routes | section 4 |
| Redis: tracking cache, report cache, locker locks, sessions/blacklist, rate limiting | section 5 |
| Elasticsearch: full-text search | section 6 |
| Heavy endpoints cached in Redis | `route:*`, `tracking:*`, `report:*` |
| Git | one commit per step, work on its own branch |
| Server + client with Swagger | FastAPI `/docs`, web interface at `/` |

## 3. MongoDB data model

Embedded vs referenced: data that is **always read together** and has **bounded size** is embedded
(parcel history, route snapshot, locker compartments, claim history and notes). Things that have
their own life are **referenced by id** (sender, terminals, lockers, parcels in claims).

| Collection | One document is | Embedded | Referenced |
|---|---|---|---|
| `users` | an account (client or staff) | – | `facility_id` (staff, Neo4j id) |
| `parcels` | a parcel | `recipient`, `route` snapshot, `history[]` | `sender_id`, terminal ids, `locker_id`, `dispatch_id` |
| `lockers` | a parcel locker | `compartments[]` | `terminal_id` (Neo4j id) |
| `reservations` | one compartment held for one parcel | – | `tracking_number`, `locker_id` |
| `dispatches` | a batch of parcels moving between two facilities | facility refs | `tracking_numbers[]` |
| `sorting_events` | one parcel scanned at a sorting centre (append-only) | – | `tracking_number`, `dispatch_id` |
| `claims` | a claim | `history[]`, `notes[]`, parcel snapshot | `tracking_number`, `user_id` |
| `events` | one logged action (append-only) | `data{}` with the facts reports group by | `user_id` |

### Example: a parcel

```json
{
  "tracking_number": "PS4827193650",
  "sender_id": "6756...a1",
  "recipient": {"name": "Ona Petraitė", "phone": "+37061234567",
                "phone_normalized": "61234567", "address": "Pušų g. 4, Klaipėda"},
  "size": "M", "weight_kg": 3.0, "price": 9.52, "currency": "EUR",
  "origin_terminal_id": "…", "destination_terminal_id": "…", "locker_id": null,
  "route": {"path": [{"id": "…", "name": "Vilnius Centras terminal", "city": "Vilnius", "type": "terminal"},
                     {"id": "…", "name": "Vilnius sorting centre", "city": "Vilnius", "type": "sorting_center"}],
            "total_km": 332.0, "total_minutes": 395},
  "eta": "2026-12-10T05:10:00Z", "status": "in_transit", "current_hop": 1,
  "visibility": "sender_recipient", "dispatch_id": null,
  "history": [
    {"status": "created", "at": "…", "facility_name": "Vilnius Centras terminal", "by": "…", "note": "Parcel registered"},
    {"status": "accepted", "at": "…", "facility_name": "Vilnius Centras terminal", "by": "…"}
  ],
  "created_at": "…", "updated_at": "…", "delivered_at": null
}
```

Why: the **route snapshot** is copied from Neo4j once at creation, so tracking and status changes never
touch Neo4j. `history` is appended atomically with `$push` in the same operation as the status change.

### Example: a claim

```json
{
  "tracking_number": "PS4827193650", "type": "damaged", "status": "submitted", "live": true,
  "user_id": "…", "claimant_name": "Jonas Demo",
  "description": "The box arrived crushed on one side.",
  "parcel": {"status": "delivered", "eta": "…", "price": 9.52, "currency": "EUR", "delivered_at": "…"},
  "compensation_eur": null,
  "history": [{"status": "submitted", "at": "…", "by_role": "client", "by": "…", "note": null}],
  "notes": [{"at": "…", "by_role": "courier", "by": "…", "text": "Parcel was intact when I took it over."}]
}
```

### Example: an event (as the reports use it)

```json
{"type": "tracking_viewed", "user_id": "…", "created_at": "…",
 "data": {"tracking_number": "PS4827193650", "history_visible": true,
          "viewer_age_group": "26-35", "viewer_profile": "mostly sends"}}
```

The age group and the sends/receives profile are stored **with the event**: reports then scan one
collection with a simple `$group`, and the values are as they were at that moment.

### Indexes

| Collection | Index | Purpose |
|---|---|---|
| `users` | `email` unique | one account per e-mail |
| `parcels` | `tracking_number` unique | lookup, no duplicate numbers |
| `parcels` | `sender_id`, `recipient.phone_normalized` | "my parcels" |
| `parcels` | `status + created_at`, `created_at`, `dispatch_id` (sparse) | lists, reports, batches |
| `reservations` | `(locker_id, compartment)` **unique, partial** `live: true` | one parcel per compartment at a time |
| `reservations` | `tracking_number` **unique, partial** `live: true` | one compartment per parcel |
| `claims` | `(tracking_number, type, user_id)` **unique, partial** `live: true` | one open claim per parcel, type and user |
| `events` | `(type, created_at)`, `created_at` | reports |
| `sorting_events` | `(facility_id, at)`, `tracking_number` | load per centre |

A **partial** unique index only covers live documents, so old cancelled or resolved ones never block a new one.

## 4. Neo4j graph model

```mermaid
graph LR
  T1((Vilnius Centras<br/>terminal)) --- S1[Vilnius sorting centre]
  T2((Vilnius Lazdynai<br/>terminal)) --- S1
  S1 === S2[Kaunas sorting centre]
  S2 === S3[Klaipėda sorting centre]
  S3 --- T3((Klaipėda Centras<br/>terminal))
```

- Node `(:Facility {id, name, city, address, type, status, processing_minutes})`; `type` is `terminal` or `sorting_center`, `status` is `open` or `closed`. Unique constraint on `id`.
- Relationship `[:ROUTE {distance_km, travel_minutes, kind}]`, `kind` is `local` (terminal to its centre) or `trunk` (centre to centre).
- **Hub and spoke:** terminals connect only to their sorting centre, so parcels never travel terminal to terminal.

Fastest route (`services/network.py`): total time is travel time plus the sorting time at every transit
centre; closed facilities are excluded; only sorting centres may be in the middle of a path.

```cypher
MATCH (a:Facility {id: $a}), (b:Facility {id: $b})
MATCH p = (a)-[:ROUTE*1..8]-(b)
WHERE all(n IN nodes(p) WHERE n.status = 'open')
  AND all(n IN nodes(p)[1..-1] WHERE n.type = 'sorting_center')
WITH p,
  reduce(m = 0, r IN relationships(p) | m + r.travel_minutes)
  + reduce(m = 0, n IN nodes(p)[1..-1] | m + n.processing_minutes) AS minutes,
  reduce(k = 0.0, r IN relationships(p) | k + r.distance_km) AS km
ORDER BY minutes ASC LIMIT 1
RETURN [n IN nodes(p) | n {.id, .name, .city, .type}] AS path, minutes, km
```

Graph screenshot for the report: open <http://localhost:7474> (user `neo4j`, the password from `.env`) and run
`MATCH (n)-[r]-(m) RETURN n, r, m`.

## 5. Redis keys

| Key | Value | TTL | Purpose | Invalidated |
|---|---|---|---|---|
| `route:{from}:{to}` | planned route (JSON) | 300 s | cache of the Neo4j path query | all deleted on any network change |
| `tracking:{tracking_number}` | tracking view (JSON) | 120 s | cache-aside for public tracking. Holds the full view; the **permission check runs on every request** | deleted on every status or visibility change |
| `report:{name}:{hash}` | report envelope (JSON) | 300 s | cache of aggregation results (hash of the parameters) | expires, or `refresh=true` |
| `lock:locker:{id}` | random token | 10 s | mutual exclusion while a compartment is chosen. Released with a Lua compare-and-delete so a late request cannot free someone else's lock | released after the critical section |
| `blacklist:{jti}` | `1` | until the token would expire | logout: a revoked token is refused | expires by itself |
| `ratelimit:{path}:{ip}` | counter | window (60 s) | login 5, registration 10, tracking 30, claims 20 per minute | expires by itself |

## 6. Elasticsearch

| Index | Contents | Notes |
|---|---|---|
| `post_parcels` | tracking number, recipient name/phone/address, origin, destination, status, size | clients are filtered to `sender_id` or `recipient_phone` of their own |
| `post_lockers` | city, address, terminal name, `public` | clients see `public: true` only |
| `post_facilities` | terminals and sorting centres (copied from Neo4j) | clients see terminals only |

The analyzer `folded` is `standard` tokenizer + `lowercase` + `asciifolding`, so `siauliai` finds `Šiauliai`
and `onaityte` finds `Onaitytė`. Queries use fuzziness for typos. **Permission filters are part of every query.**
Indexes are updated after every write (write-through, never raises: the main operation does not fail if
Elasticsearch is down) and filled at startup when empty (`backfill_if_empty`), `python -m app.reindex` rebuilds them.

## 7. Design decisions and reasons

| Decision | Reason |
|---|---|
| Parcel `history` and `route` embedded in the parcel | Bounded size, always read with the parcel, appended atomically with `$push` |
| Route copied into the parcel (snapshot) | Neo4j is queried once at creation; tracking never touches it. If a stop closes later, existing parcels are re-planned explicitly |
| Status changes through one function (`change_status`) | One place enforces the state machine, writes history, clears the cache, updates the search copy and logs the event |
| Optimistic concurrency (`find_one_and_update` filtered by the current status) | Two couriers changing one parcel at once: the second gets 409, no lock needed |
| Batches claim parcels atomically (`update_many` filtered by `dispatch_id: null`) | Two couriers can never load the same parcel into two batches |
| Locker reservation uses **two guards**: Redis lock and unique partial indexes | The lock keeps a crowd from hammering the database; the index is the guarantee even if the lock expires or fails |
| Reservation expiry is **lazy** (checked when the locker is touched) | No background job to run; the unique index lets a new reservation replace an expired one |
| Cache-aside with explicit invalidation for tracking and routes, TTL only for reports | Tracking must reflect status changes; a report may be a few minutes old (`refresh=true` forces it) |
| Permission check is never cached | The cache holds one full copy; each request is filtered for its viewer |
| Event log stores analysis dimensions with each event | Reports are one `$group` over one collection; the values are as they were at that moment |
| Elasticsearch is a copy, never the source | If it is lost, `python -m app.reindex` rebuilds it |
| Couriers cannot set logistics statuses by hand | Batches and sorting events stay consistent; operators/admins may correct by hand |
| UI served by the API | One origin, no CORS problems, no build tools |

## 8. Example queries

**Mongo, share of late parcels per destination terminal** (`services/reports.py`):

```js
db.parcels.aggregate([
  { $match: { delivered_at: { $ne: null } } },
  { $group: { _id: "$destination_terminal_id",
              delivered: { $sum: 1 },
              late: { $sum: { $cond: [{ $gt: ["$delivered_at", "$eta"] }, 1, 0] } } } }
])
```

**Mongo, what is waiting at a facility, grouped by next stop** (`services/logistics.py`, `waiting_at`):

```js
db.parcels.aggregate([
  { $match: { status: { $in: ["created", "accepted", "at_sorting_center"] }, dispatch_id: null } },
  { $addFields: {
      here: { $arrayElemAt: ["$route.path", "$current_hop"] },
      next: { $arrayElemAt: ["$route.path", { $add: ["$current_hop", 1] }] } } },
  { $match: { "here.id": "<facility id>" } },
  { $group: { _id: { id: "$next.id", name: "$next.name" }, count: { $sum: 1 },
              tracking_numbers: { $push: "$tracking_number" } } },
  { $sort: { count: -1 } }
])
```

**Mongo, tracking views per day by viewer age group:**

```js
db.events.aggregate([
  { $match: { type: "tracking_viewed" } },
  { $group: { _id: { day: { $dateToString: { format: "%Y-%m-%d", date: "$created_at" } },
                     group: "$data.viewer_age_group" }, views: { $sum: 1 } } },
  { $sort: { "_id.day": 1 } }
])
```

**Redis, look at the keys while the system runs** (`docker compose exec redis redis-cli`):

```text
KEYS route:*
GET tracking:PS4827193650
TTL report:busiest:*          (use KEYS report:* first, then TTL on one key)
KEYS lock:*
```

**Elasticsearch, parcel search for a client** (shape of the generated query):

```json
{"query": {"bool": {
  "filter": [{"bool": {"should": [{"term": {"sender_id": "<user id>"}},
                                  {"term": {"recipient_phone": "61234567"}}], "minimum_should_match": 1}}],
  "must": [{"multi_match": {"query": "petraitys", "fields": ["recipient_name^3", "recipient_address^2"], "fuzziness": "AUTO"}}]}}}
```

## 9. How it was checked

- Demo scripts `app/demo_step5.py` … `demo_step9.py` exercise each part end to end through the HTTP API and print expected results, including refusals (403, 404, 409, 422, 429).
- Concurrency is exercised directly: six requests for the last compartment at once (exactly one wins), two operators deciding one claim at once, five identical claims at once.

## 10. Known limits (honest list)

- A batch is received as a whole (no partial receipt).
- A parcel with no alternative route after a closure stays "held" at the sorting centre, with a sorting event without a next stop.
- Search copies refresh about one second after a write.
- Reservation expiry is lazy, not a background job.
- Reports use UTC day boundaries and a 5 minute cache.
- Access tokens last 60 minutes and there is no refresh token; the interface logs out when the token expires.
- Passwords have no complexity rules beyond length.
