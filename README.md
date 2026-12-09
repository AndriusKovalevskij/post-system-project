# Pašto sistema (Post System)

A parcel delivery system built for the NoSQL databases course. Registered users send and receive
parcels, follow them through a network of terminals and sorting centres, reserve parcel-locker
compartments (paštomatai) and file claims. Couriers, sorters and operators move the parcels, and
the system collects events and builds reports.

**Four databases, each used for what it is best at** (details: [docs/report-material.md](docs/report-material.md)):

| Database | Used for |
|---|---|
| **MongoDB** | Operational data: users, parcels (with embedded history and route snapshot), lockers, reservations, dispatches, sorting events, claims, the event log. Aggregation pipelines build the reports. |
| **Neo4j** | The facility network as a graph (terminals and sorting centres, `ROUTE` relationships). The fastest route is a path query. |
| **Redis** | Route cache, tracking cache, report cache, locker locks, login/registration/tracking rate limits, token blacklist (logout). |
| **Elasticsearch** | Full-text search over parcels, lockers and terminals (typo tolerant, ignores Lithuanian diacritics). |

Server: **FastAPI** (Swagger at `/docs`). Web interface: plain HTML, CSS and JavaScript served by the
same server at `/` (no build step, no npm).

## Roles

| Role | What they do |
|---|---|
| Client (`client`) | Registers, creates parcels, tracks them, reserves locker compartments, files claims |
| Courier (`courier`) | Takes parcels between terminals and sorting centres in batches, delivers to recipients, explains claims |
| Sorter (`sorter`) | Works at one sorting centre: receives batches, scans parcels, sends them on |
| Operator (`operator`) | Manages the network and lockers, decides claims, reads reports |
| Admin (`admin`) | Everything an operator does, plus creates staff accounts |

## Requirements

- Python 3.12 or newer
- Docker Desktop (runs the four databases)
- Git

## Setup (Windows, Git Bash or PowerShell)

```bash
# 1. Python environment
python -m venv .venv
source .venv/Scripts/activate        # PowerShell: .venv\Scripts\Activate.ps1
pip install -r requirements.txt

# 2. Settings
cp .env.example .env                 # then open .env and change JWT_SECRET

# 3. Databases (first start of Elasticsearch takes about a minute)
docker compose up -d

# 4. The facility network (once)
python -m app.seed_network

# 5. The server
uvicorn app.main:app --reload
```

Open <http://localhost:8000/> for the web interface and <http://localhost:8000/docs> for the API.

The first administrator is created at startup from `ADMIN_EMAIL` / `ADMIN_PASSWORD` in `.env`.

## Demo data

Each script creates accounts and data for one part of the system and prints what it does. Run them
in a second terminal while the server is running:

```bash
python -m app.demo_step5     # logistics: batches, sorting centres, re-planning. Creates the demo accounts
python -m app.demo_step6     # locker reservations, including six requests for the last compartment at once
python -m app.demo_step7     # search
python -m app.demo_step8     # claims
python -m app.demo_step9     # events and reports
```

Demo accounts (password `Demo12345`, the administrator uses the one from `.env`):

| E-mail | Role |
|---|---|
| `admin@post.lt` (password from `.env`) | admin |
| `operator@post.lt` | operator |
| `courier@post.lt` | courier |
| `sorter.vilnius@post.lt`, `sorter.kaunas@post.lt`, `sorter.siauliai@post.lt`, `sorter.klaipeda@post.lt` | sorter |
| `jonas@test.lt`, `ona@test.lt` (phone +37061234567), `tomas@test.lt` | client |

The login page lists them too: click a name to fill the form.

## Web interface

Log in once. The token is stored by the page and added to every request, and the page logs you out
when it expires. Each role sees its own menu:

| Role | Screens |
|---|---|
| Client | My parcels, new parcel, tracking, search, claims. On a parcel: route line, history, privacy, locker reservation, pick-up, claim |
| Courier | Parcels, batches (dispatches), claims (explanations), tracking, search |
| Sorter | My sorting centre (waiting parcels, batches to receive, sorting events), tracking, search |
| Operator | Parcels (status changes), batches, network (facilities, routes, lockers), claims (decisions), reports, tracking, search |
| Admin | Operator screens plus staff accounts |

Tracking by number works without logging in: `http://localhost:8000/ui/#/track`.

## Main flow of a parcel

```text
client creates parcel (route planned in Neo4j, price calculated)
  -> courier takes it terminal -> sorting centre (batch)
  -> sorter receives, scans, assigns the next stop, groups parcels by next stop
  -> courier moves the batch to the next centre or the destination terminal (re-planned if a stop is closed)
  -> last mile: handed to the recipient, or put in a reserved locker compartment and picked up
```

Statuses: created, accepted, in transit, at sorting centre, arrived at terminal, out for delivery,
in locker, delivered, returned. Only the allowed transitions work (a parcel cannot jump from
"created" to "delivered").

## API overview

Everything is documented interactively at `/docs`. Groups:

| Group | Examples |
|---|---|
| auth, users | `POST /auth/register`, `POST /auth/login`, `POST /auth/logout`, `GET /auth/me`, `POST /users` (admin creates staff) |
| network | `GET /facilities`, `PATCH /facilities/{id}/close`, `POST /routes`, `GET /routes/fastest`, `GET /network/graph` |
| lockers | `POST /lockers`, `GET /lockers`, `DELETE /lockers/{id}` |
| parcels | `POST /parcels`, `GET /parcels`, `PATCH /parcels/{tn}/status`, `PATCH /parcels/{tn}/visibility`, `GET /tracking/{tn}` |
| logistics | `POST /dispatches`, `POST /dispatches/{id}/receive`, `GET /facilities/{id}/waiting`, `GET /sorting-events` |
| reservations | `POST /parcels/{tn}/reservation`, `DELETE ...`, `POST /parcels/{tn}/pickup`, `GET /lockers/{id}/availability` |
| search | `GET /search`, `/search/parcels`, `/search/lockers`, `/search/terminals` |
| claims | `POST /claims`, `GET /claims`, `POST /claims/{id}/notes`, `PATCH /claims/{id}/status` |
| reports | `GET /reports/registrations`, `parcels-created`, `parcels-per-client`, `delivery-time`, `late-parcels`, `busiest`, `tracking-views`, `activity` |

## Project layout

```text
app/
  main.py              app, startup, routers, serves the web interface
  config.py            settings from .env
  security.py deps.py  passwords, JWT, role checks, rate limit
  db/                  connections and indexes (mongo, neo4j, redis, elastic)
  models/              Pydantic schemas
  services/            business logic (parcels, logistics, reservations, claims, search, reports, ...)
  routers/             HTTP endpoints
  demo_step5..9.py     demo scripts
  seed_network.py      the demo facility network
  reindex.py           rebuild the Elasticsearch indexes from MongoDB / Neo4j
frontend/              the web interface (index.html, css/, js/)
docs/report-material.md  data model, key tables, design decisions for the course report
docker-compose.yml     the four databases
```

## Useful commands

```bash
python -m app.reindex            # rebuild search indexes if search looks incomplete
docker compose down              # stop the databases (data stays in volumes)
docker compose down -v           # stop and DELETE all data
```

## Troubleshooting

| Symptom | Fix |
|---|---|
| `uvicorn` says the connection failed | Docker Desktop must be running, then `docker compose up -d` |
| Neo4j `AuthError` | `NEO4J_PASSWORD` in `.env` must match `NEO4J_AUTH` in `docker-compose.yml`. Neo4j reads it only on first start (delete the `neo4j_data` volume to reset) |
| Search returns 503 | Elasticsearch is still starting (about a minute) or stopped |
| `429 Too many requests` | Rate limits (login 5 per minute). Wait a minute |
| Page is blank or old | Hard refresh with Ctrl+F5 |
