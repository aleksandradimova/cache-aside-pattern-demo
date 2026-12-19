# Cache Aside Pattern Demo

A Dockerized Flask application that demonstrates the **cache-aside pattern** with Redis and PostgreSQL. Use the dashboard to look up sample products and see whether each response came from the cache or the database.

## Architecture

```mermaid
flowchart LR
    user(["Browser<br/>dashboard UI"])

    subgraph compose["Docker Compose (default bridge network)"]
        direction LR
        app["<b>app</b><br/>Flask + Python 3.12<br/>built from ./Dockerfile<br/>:5000"]
        redis[("<b>redis</b><br/>redis:7.4.12<br/>cache, TTL 60 s<br/>:6379 (internal only)")]
        db[("<b>db</b><br/>postgres:16.16<br/>source of truth<br/>:5432 (internal only)")]
        init[/"database/init.sql<br/>(bind mount)"/]
        vol[("pgdata<br/>named volume")]
    end

    user -- "HTTP: /, GET + PUT /product/&lt;id&gt;,<br/>/stats, /events, /health" --> app
    app -- "1. GET product:&lt;id&gt;<br/>3. SETEX product:&lt;id&gt; 60<br/>(RESP over TCP, 1 s timeout)" --> redis
    app -- "2. on miss: SELECT ... WHERE id = %s<br/>(PostgreSQL wire protocol, psycopg2)" --> db
    init -. "runs on first start<br/>(empty volume only)" .-> db
    db --- vol
```

- **app** is the only custom container. It serves the dashboard and the REST API, and it implements the cache-aside logic: it reads from Redis first, falls back to PostgreSQL on a miss, and writes the result back to Redis. The hit/miss counters and the event log are also kept in Redis, so every app instance sees the same numbers.
- **redis** is a shared, in-memory cache. If it fails, nothing is lost and the app keeps answering from PostgreSQL. The app uses 1 s timeouts and no automatic retries for Redis, so a Redis outage costs only a few milliseconds per request.
- **db** stores the product data. On its first start it runs `database/init.sql` to create the sample data.
- The containers reach each other by service name (`redis`, `db`) through Docker Compose's internal DNS. Only the app port is published on the host; PostgreSQL and Redis are reachable only inside the Compose network.
- PostgreSQL stores its data in the named volume `pgdata`, so data survives `docker compose down`. `docker compose down -v` deletes the volume.
- `app` waits until `db` is **healthy** (`pg_isready`). It only waits for `redis` to be **started**, because the app works without Redis (just without caching).

## What you need

- Docker Desktop, installed and running
- Git, if you need to clone the repository

Check that Docker Compose is available:

```bash
docker --version
docker compose version
```

## Get the project

If you have not already opened the project:

```bash
git clone https://github.com/aleksandradimova/cache-aside-pattern-demo.git
cd cache-aside-pattern-demo
```

Run the following commands from the project root (the directory containing `docker-compose.yml`).

## Start the application

Build the Flask image and start Flask, PostgreSQL, and Redis:

```bash
docker compose up --build
```

The first run can take a little while as Docker downloads images and installs the Python dependencies. Leave this terminal open while using the app. In another terminal, you can check that the containers are running:

```bash
docker compose ps
```

You should see the `app`, `db`, and `redis` services with a running/up status. The dashboard checks both dependencies; its status may briefly show as degraded while PostgreSQL and Redis start.

Open the dashboard:

**[http://localhost:5000](http://localhost:5000)**

The dashboard is served by Flask. Do not open `app/templates/index.html` directly in a browser; its template and API requests need the Flask server.

To run the services in the background instead:

```bash
docker compose up --build -d
docker compose ps
```

To follow the Flask logs in background mode:

```bash
docker compose logs -f app
```

## Try the dashboard

The database is initialized with these sample products:

| ID | Name | Category | Price | Stock |
|---:|---|---|---:|---:|
| 1 | Laptop | Electronics | €1,000.00 | 15 |
| 2 | Phone | Electronics | €600.00 | 25 |
| 3 | Monitor | Electronics | €300.00 | 10 |

1. In the dashboard's **Query a product** panel, enter `1` and select **Run query**.
2. The first lookup for that product should show **PostgreSQL** as its source and a response time of about **500 ms**. The activity panel records a cache miss followed by storing the product in Redis.
3. Run the same query again. It should show **Redis cache** as its source and a response time of about **1 ms**; PostgreSQL is not queried on a cache hit.
4. Try IDs `2` and `3` to see the same flow for the other sample products.

The dashboard refreshes its metrics and activity automatically. The hit/miss counters and the event log are stored in Redis (`stats:hits`, `stats:misses`, `events`), so they survive an app restart and would be shared by several app instances. If Redis is down, the dashboard shows "Statistics unavailable" while product lookups keep working.

If product `1` is already cached, its first lookup will come from Redis instead. To force a fresh demonstration, restart Redis and wait for the service status to recover:

```bash
docker compose restart redis
```

Cached product entries expire after **60 seconds**.

## API examples

These endpoints are also available directly at `http://localhost:5000`.

### Look up a product

Request:

```text
GET /product/1
```

Example response on a cache miss (the response time varies):

```json
{
  "source": "database",
  "instance": "0af5f6dc68f5",
  "response_time_ms": 521.13,
  "product": {
    "id": 1,
    "name": "Laptop",
    "category": "Electronics",
    "price": 1000.0,
    "stock": 15
  }
}
```

`instance` is the hostname of the app container that answered (Docker uses the short container ID). `response_time_ms` is the time spent in the backend. A miss takes about 500 ms, because every database read waits `DB_DELAY_MS` (simulated slow query, `SELECT pg_sleep(0.5)` in PostgreSQL). Repeating the request within 60 seconds should return `"source": "redis"` with the same product in about 1 ms:

```bash
curl -s localhost:5000/product/1 | jq .response_time_ms
``` The browser dashboard shows the product, its source, backend response time, and total round-trip time.

A product ID that is not in the sample data, such as `/product/99`, returns HTTP `404`:

```json
{
  "error": "Product not found."
}
```

### Update a product (write + cache invalidation)

Request (change `price` and/or `stock`):

```bash
curl -s -X PUT -H 'Content-Type: application/json' \
  -d '{"price": 899.99}' localhost:5000/product/1
```

Response:

```json
{
  "cache_invalidated": true,
  "instance": "87ae4839af63",
  "product": { "id": 1, "name": "Laptop", "category": "Electronics", "price": 899.99, "stock": 15 }
}
```

The app first updates PostgreSQL (and commits), then deletes `product:1` from Redis. The next `GET /product/1` is a miss and loads the new price from the database.

- `price` must be a number between 0 and 1,000,000,000, `stock` an integer ≥ 0. Unknown fields or invalid values return HTTP `400`; an unknown product returns `404`; an unreachable database returns `503`.
- If Redis is down, the write still succeeds. The response then contains `"cache_invalidated": false` and a `warning`. A stale entry can live at most until its TTL (60 s) runs out.
- With `INVALIDATE_ON_WRITE=false`, the delete is skipped on purpose. The response contains a `warning`, and lookups keep returning the **old** cached value until the TTL expires. This is the stale-data experiment:

  ```bash
  INVALIDATE_ON_WRITE=false docker compose up -d
  ```

The dashboard has an **Update a product** form that sends this request.

#### Why "update the database, then delete the key"?

- **Database first, then delete.** If the app deleted the key first and then updated the database, a concurrent read could run in between: it misses, reads the **old** row from the database, and puts it back into the cache. The cache would then serve the old value until the TTL expires, even though the write is done. Deleting *after* the commit makes this window much smaller (it can still happen in rare timing cases, which is one reason the TTL is kept as a safety net).
- **Delete instead of overwrite.** Deleting is simpler: the normal read path loads and caches the fresh value on the next request. Writing the new value into the cache from the write path could let two concurrent writers finish in a different order in Redis than in PostgreSQL, and the cache would keep the wrong value.

### View cache statistics

Request:

```text
GET /stats
```

Example after looking up product `1` twice:

```json
{
  "cache_hits": 1,
  "cache_misses": 1,
  "total_requests": 2,
  "hit_rate": 50.0
}
```

The counters are kept in Redis, so they survive an app restart. They reset when the Redis container is recreated (for example after `docker compose down`). A product lookup that misses the cache counts as a miss, including a lookup for an unknown product.

If Redis is unavailable, `/stats` and `/events` return HTTP `503`:

```json
{
  "error": "Statistics unavailable: Redis is not reachable."
}
```

### Check service health

Request:

```text
GET /health
```

When both dependencies are reachable, the endpoint returns HTTP `200`:

```json
{
  "status": "healthy",
  "services": {
    "redis": "available",
    "database": "available"
  },
  "instance": "0af5f6dc68f5"
}
```

If Redis or PostgreSQL is unavailable, the endpoint returns HTTP `503` and reports the unavailable dependency. The dashboard also displays this state. Product lookups can still read from PostgreSQL when Redis is unavailable, but caching will not be available until Redis recovers.

### View cache events

Request:

```text
GET /events
```

Example after a miss followed by a hit:

```json
[
  "CACHE MISS -> product:1 (instance 0af5f6dc68f5)",
  "STORED IN CACHE -> product:1 (instance 0af5f6dc68f5)",
  "CACHE HIT -> product:1 (instance 0af5f6dc68f5)"
]
```

Other event types: `CACHE INVALIDATED`, `INVALIDATION SKIPPED` (with `INVALIDATE_ON_WRITE=false`), `INVALIDATION FAILED`, `CACHE UNAVAILABLE`, `CACHE WRITE FAILED` and `INVALID CACHE ENTRY`.

Events are stored in a capped Redis list (`LPUSH` + `LTRIM`, newest 50 kept). They are returned in oldest-to-newest order and the endpoint returns up to the latest 20. Events that happen while Redis is down cannot be recorded; they only appear in the app logs (`docker compose logs app`). The dashboard displays the newest events first.

## Configuration

All settings come from environment variables (twelve-factor app, factor III). Every variable has a working default in `docker-compose.yml`, so **no `.env` file is needed**. To override values, copy the example file and edit it:

```bash
cp .env.example .env
```

| Variable | Default | Used by | Purpose |
|---|---|---|---|
| `POSTGRES_DB` | `shop` | db, app | Database name |
| `POSTGRES_USER` | `admin` | db, app | Database user |
| `POSTGRES_PASSWORD` | `secret` | db, app | Database password (demo only) |
| `APP_PORT` | `5000` | app | Host port of the dashboard and API |
| `INVALIDATE_ON_WRITE` | `true` | app | Delete the cached product after a write. Set to `false` to see stale data until the TTL expires (experiment). |
| `DB_DELAY_MS` | `500` (code default `0`) | app | Artificial delay in ms for every product read from PostgreSQL. Makes a cache miss visibly slower than a hit. Invalid values fall back to `0` with a warning in the log. |

`DB_HOST=db` and `REDIS_HOST=redis` are set directly in `docker-compose.yml`, because they are the Compose service names. `.env` is listed in `.gitignore` and must never be committed. If you change the database credentials after the first start, run `docker compose down -v`, because PostgreSQL only applies them to an empty volume.

## Inspect the database and cache

PostgreSQL (5432) and Redis (6379) are not published on the host. Use `docker compose exec` instead:

```bash
docker compose exec db psql -U admin -d shop -c "SELECT * FROM products;"
docker compose exec redis redis-cli KEYS 'product:*'
docker compose exec redis redis-cli TTL product:1
```

## Stop and restart

If `docker compose up --build` is running in the foreground, press **Ctrl+C** in that terminal. You can also stop and remove the containers and network from another terminal:

```bash
docker compose down
```

The product data is kept in the `pgdata` volume. To also delete the data and start from `init.sql` again, use `docker compose down -v`.

Start again later with:

```bash
docker compose up --build
```

## Troubleshooting

### Docker is not running

Start Docker Desktop, wait until it is ready, and retry `docker compose up --build`.

### The dashboard says a service is unavailable

PostgreSQL and Redis may still be starting. Check their status and logs:

```bash
docker compose ps
docker compose logs db redis
```

Wait a moment and refresh the dashboard.

### Port 5000 is already in use

On macOS, the AirPlay Receiver often uses port 5000. Start the stack on another host port instead:

```bash
APP_PORT=5001 docker compose up --build
```

Then open **[http://localhost:5001](http://localhost:5001)**. You can also put `APP_PORT=5001` into a `.env` file (see below).

### I changed `init.sql` but the data did not change

`init.sql` only runs when the `pgdata` volume is empty. Delete the volume and start again:

```bash
docker compose down -v
docker compose up --build
```

### A query returns "Product not found"

Use one of the sample IDs: `1`, `2`, or `3`. The API returns HTTP `404` for IDs not present in the database.

## Project structure

```text
cache-aside-pattern-demo
├── app
│   ├── app.py            # Flask routes (cache-aside read path)
│   ├── cache.py          # Redis access for cached products
│   ├── db.py             # PostgreSQL access
│   ├── stats.py          # hit/miss counters and event log in Redis
│   ├── requirements.txt
│   ├── static
│   │   ├── app.js
│   │   └── style.css
│   └── templates
│       └── index.html
├── database
│   └── init.sql
├── .env.example
├── Dockerfile
├── docker-compose.yml
└── README.md
```

## Technologies

- Flask and Python
- PostgreSQL
- Redis
- HTML, CSS, and JavaScript
- Docker and Docker Compose


## What happens when you run a query?

The browser loads the dashboard from Flask and sends product requests to the Flask API. For each product request, Flask checks Redis using a key such as `product:1`.

- **Cache hit:** Redis has the product, so Flask returns it without querying PostgreSQL.
- **Cache miss:** Flask reads the product from PostgreSQL (about 500 ms because of the simulated `DB_DELAY_MS`), stores it in Redis for 60 seconds, and returns it.
- The dashboard displays which source served the product and refreshes the cache metrics and event list.

- **Write:** `PUT /product/<id>` updates PostgreSQL first, then deletes `product:<id>` from Redis, so the next read loads the new value.

That is the cache-aside pattern: the application checks and populates the cache, while PostgreSQL remains the persistent source of product data.

## Authors

Aleksandra Dimova | Patrick Ade | Noel Rieg

Middleware Technology Project