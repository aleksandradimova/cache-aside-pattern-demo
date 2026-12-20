# Cache Aside Pattern Demo

A Dockerized Flask application that demonstrates the **cache-aside pattern** with Redis and PostgreSQL, running as two replicas behind a Traefik load balancer. Use the dashboard to look up and update sample products and see whether each response came from the cache or the database, and which replica answered.

**Quick start:** `docker compose up --build`, then open **[http://localhost:8000](http://localhost:8000)**. The step-by-step demo is in [Demo: step by step](#demo-step-by-step).

## What this demonstrates and why we chose it

**The problem.** Reading from the database on every request costs time and puts load on the database, even when the same data is read again and again. In this demo every database read is made artificially slow (about 500 ms, `DB_DELAY_MS`) to stand in for an expensive query or a busy database.

**The idea: cache-aside.** The application checks Redis first. On a miss it reads PostgreSQL and stores the result in Redis with a time to live (TTL) of 60 s. PostgreSQL stays the source of truth; the cache only holds copies. In the demo you can observe:

- **Lower latency and fewer database reads:** a miss takes about 500 ms, a hit about 1 ms, and the hit rate in `/stats` goes up.
- **A shared cache across replicas:** two app replicas run behind Traefik. A product cached by one replica is a hit for the other one, and the hit/miss statistics are shared too, because they live in Redis instead of process memory.
- **Invalidation on write:** `PUT /product/<id>` updates PostgreSQL first and then deletes the cached copy, so the next read loads the new value. With invalidation switched off you can see **stale data** until the TTL expires.
- **Graceful degradation:** if Redis fails, the app keeps answering from PostgreSQL (slower, no caching) and recovers by itself when Redis is back. If one replica fails, Traefik sends requests to the other one. If PostgreSQL fails, products that are still cached keep being served until their TTL runs out.

**Why we chose this topic.** TODO(team): two or three sentences in your own words on why the group picked caching / cache-aside (to be written or confirmed by Aleksandra, Patrick and Noel).

## Architecture

```mermaid
flowchart LR
    user(["Browser / curl<br/>dashboard UI"])

    subgraph compose["Docker Compose (default bridge network)"]
        direction LR
        proxy["<b>proxy</b><br/>traefik:v3.6.25<br/>load balancer, round robin<br/>:80 → host 8000<br/>dashboard :8080"]
        subgraph replicas["app × 2 (deploy.replicas: 2)"]
            app1["<b>app</b> replica 1<br/>Flask + Python 3.12<br/>:5000 (internal)"]
            app2["<b>app</b> replica 2<br/>Flask + Python 3.12<br/>:5000 (internal)"]
        end
        redis[("<b>redis</b><br/>redis:7.4.12<br/>shared cache, TTL 60 s<br/>stats + events<br/>:6379 (internal)")]
        db[("<b>db</b><br/>postgres:16.16<br/>source of truth<br/>:5432 (internal)")]
        init[/"database/init.sql<br/>(bind mount)"/]
        vol[("pgdata<br/>named volume")]
        sock[/"Docker socket<br/>(read-only)"/]
    end

    user -- "HTTP :8000<br/>GET /, GET + PUT /product/&lt;id&gt;,<br/>/stats, /events, /health" --> proxy
    proxy -- "HTTP :5000" --> app1
    proxy -- "HTTP :5000" --> app2
    app1 & app2 -- "RESP over TCP :6379<br/>GET / SETEX / DEL product:&lt;id&gt;<br/>INCR stats, LPUSH events" --> redis
    app1 & app2 -- "PostgreSQL wire protocol :5432<br/>SELECT on miss, UPDATE on write" --> db
    sock -. "discovers app containers<br/>(labels)" .-> proxy
    init -. "runs on first start<br/>(empty volume only)" .-> db
    db --- vol
```

- **proxy** (Traefik) is the only entry point. It finds the app containers through the Docker API (labels `traefik.enable=true`) and spreads requests over both replicas (round robin). It only routes to containers that are healthy. If a replica dies, Traefik may still pick it for a moment; a 1 s connect timeout and a retry middleware (`app-retry`, up to 3 attempts) send the request to the other replica instead.
- **app** is the only custom container, and it runs as **2 replicas**. Each replica answers with its `instance` (container hostname), so you can see which one served a request. It serves the dashboard and the REST API, and it implements the cache-aside logic: it reads from Redis first, falls back to PostgreSQL on a miss, and writes the result back to Redis. The hit/miss counters and the event log are also kept in Redis, so both replicas see the same numbers. A product cached by replica 1 is a hit for replica 2. The container health check calls `GET /live` (process is up), not `/health`, so a Redis outage does not take the replicas out of rotation.
- **redis** is a shared, in-memory cache. If it fails, nothing is lost and the app keeps answering from PostgreSQL. The app uses 1 s timeouts and no automatic retries for Redis, so a Redis outage costs only a few milliseconds per request.
- **db** stores the product data. On its first start it runs `database/init.sql` to create the sample data.
- The containers reach each other by service name (`redis`, `db`) through Docker Compose's internal DNS. Only the proxy is published on the host (`8000`, plus the optional Traefik dashboard on `8080`). The app replicas, PostgreSQL and Redis are reachable only inside the Compose network.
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

Build the Flask image and start Traefik, two Flask replicas, PostgreSQL, and Redis:

```bash
docker compose up --build
```

The first run can take a little while as Docker downloads images and installs the Python dependencies. Leave this terminal open while using the app. In another terminal, you can check that the containers are running:

```bash
docker compose ps
```

You should see `proxy`, two `app` containers (`app-1`, `app-2`), `db` and `redis` with a running/up status; `app`, `db` and `redis` should become `healthy`. The dashboard checks both dependencies; its status may briefly show as degraded while PostgreSQL and Redis start.

Open the dashboard:

**[http://localhost:8000](http://localhost:8000)**

The dashboard is served by Flask through the Traefik proxy. Do not open `app/templates/index.html` directly in a browser; its template and API requests need the Flask server.

To run the services in the background instead:

```bash
docker compose up --build -d
docker compose ps
```

To follow the Flask logs in background mode:

```bash
docker compose logs -f app
```

## Ports

| Host port | Service | Needed? | Purpose |
|---:|---|---|---|
| `8000` | proxy (Traefik) | **required** | Dashboard and API (forwarded to the two app replicas) |
| `8080` | proxy (Traefik) | optional | Traefik dashboard (routers, services, healthy replicas) at [http://localhost:8080](http://localhost:8080) |

Nothing else needs to be open. The app replicas (5000), PostgreSQL (5432) and Redis (6379) are only reachable inside the Compose network; use `docker compose exec` to inspect them (see [Inspect the database and cache](#inspect-the-database-and-cache)). The host port `8000` can be changed with `APP_PORT`.

## Try the dashboard

The database is initialized with these sample products:

| ID | Name | Category | Price | Stock |
|---:|---|---|---:|---:|
| 1 | Laptop | Electronics | €1,000.00 | 15 |
| 2 | Phone | Electronics | €600.00 | 25 |
| 3 | Monitor | Electronics | €300.00 | 10 |

Changes made with `PUT /product/<id>` or the update form are stored in the `pgdata` volume and survive restarts. `docker compose down -v` resets the data to these values.

1. In the dashboard's **Query a product** panel, enter `1` and select **Run query**.
2. The first lookup for that product should show **PostgreSQL** as its source and a response time of about **500 ms**. The activity panel records a cache miss followed by storing the product in Redis.
3. Run the same query again. It should show **Redis cache** as its source and a response time of about **1 ms**; PostgreSQL is not queried on a cache hit.
4. Try IDs `2` and `3` to see the same flow for the other sample products.
5. Use **Update a product** to change a price. The next query for that product reads PostgreSQL again and shows the new price.

The dashboard refreshes its metrics and activity automatically. The hit/miss counters and the event log are stored in Redis (`stats:hits`, `stats:misses`, `events`), so they survive an app restart and are shared by both app replicas. If Redis is down, the dashboard shows "Statistics unavailable" while product lookups keep working.

Below the source, the result shows the **instance** that answered and how long the entry stays cached ("cached for 60 s" after a miss, "expires in N s" on a hit). Run the same query a few times: the instance alternates between the two replicas, and both serve the product from Redis, because the cache is shared.

If product `1` is already cached, its first lookup will come from Redis instead. To force a fresh demonstration, delete the cached entry:

```bash
docker compose exec redis redis-cli DEL product:1
```

(Restarting Redis does not clear the cache: Redis saves a snapshot to disk when it shuts down and loads it again on start.)

Cached product entries expire after **60 seconds**.

## Demo: step by step

Each step has a command and the result you should see. The commands use [`jq`](https://jqlang.org/) to shorten the JSON; without `jq`, drop the `| jq …` part and read the full response. Instance IDs and times differ on your machine. Run everything from the project root, and keep the dashboard ([http://localhost:8000](http://localhost:8000)) open next to the terminal to watch the metrics and the activity list.

**Start from a clean state** and wait until `app`, `db` and `redis` show `(healthy)`:

```bash
docker compose down -v
docker compose up --build -d
docker compose ps
```

### 1. Cache miss vs. cache hit

```bash
curl -s localhost:8000/product/1 | jq -c '{source, instance, response_time_ms}'
curl -s localhost:8000/product/1 | jq -c '{source, instance, response_time_ms}'
curl -s localhost:8000/stats
```

Expected: the first lookup is a miss from PostgreSQL (about 500 ms), the second a hit from Redis (about 1 ms):

```text
{"source":"database","instance":"7f682d9b9c3b","response_time_ms":517.07}
{"source":"redis","instance":"232c661b471d","response_time_ms":1.93}
{"cache_hits":1,"cache_misses":1,"hit_rate":50.0,"total_requests":2}
```

### 2. Shared cache across replicas

```bash
for i in 1 2 3 4; do curl -s localhost:8000/product/1 | jq -c '{source, instance}'; done
```

Expected: `instance` alternates between the two replicas (Traefik round robin), and **both** answer from Redis. The entry stored by one replica is a hit for the other:

```text
{"source":"redis","instance":"232c661b471d"}
{"source":"redis","instance":"7f682d9b9c3b"}
{"source":"redis","instance":"232c661b471d"}
{"source":"redis","instance":"7f682d9b9c3b"}
```

The dashboard's **Total requests** and **Hit rate** count the requests of both replicas.

The header shows the service status (e.g. "Degraded: Redis unavailable") and the current **Invalidate on write** mode: `ON` normally, `OFF (stale reads possible)` when the app was started with `INVALIDATE_ON_WRITE=false`. The mode is read-only in the dashboard; it is set through the environment. The footer links to the Traefik dashboard (port `8080`).

The dashboard only *shows* failures. To cause them (stop Redis, PostgreSQL or a replica), use the `docker compose` commands in the demo below. The app deliberately has no access to the Docker API.

### 3. Expiry (TTL)

```bash
docker compose exec redis redis-cli TTL product:1
```

Expected: the number of seconds the entry has left (at most `60`). The dashboard shows the same value on a hit ("expires in N s"), and the API returns it as `ttl_seconds`. When the TTL has run out, `TTL` returns `-2` (key does not exist), and the next lookup is a miss again:

```bash
curl -s localhost:8000/product/1 | jq -c '{source, response_time_ms}'
```

```text
{"source":"database","response_time_ms":512.13}
```

To skip the wait, delete the entry instead: `docker compose exec redis redis-cli DEL product:1`.

### 4. Invalidation on write

```bash
curl -s localhost:8000/product/1 | jq -c '{source, price: .product.price}'
curl -s -X PUT -H 'Content-Type: application/json' -d '{"price": 899}' localhost:8000/product/1 \
  | jq -c '{cache_invalidated, price: .product.price}'
curl -s localhost:8000/product/1 | jq -c '{source, price: .product.price}'
curl -s localhost:8000/product/1 | jq -c '{source, price: .product.price}'
```

Expected: the write updates PostgreSQL and deletes the cache entry. The next lookup is a miss with the **new** price, the one after that a hit with the new price:

```text
{"source":"redis","price":1000.0}
{"cache_invalidated":true,"price":899.0}
{"source":"database","price":899.0}
{"source":"redis","price":899.0}
```

You can do the same with the **Update a product** form in the dashboard; the activity list shows `CACHE INVALIDATED`.

### 5. Stale data without invalidation

Restart the app replicas with invalidation switched off, then wait until they are `(healthy)` again (`docker compose ps`). The dashboard header then shows **Invalidate on write: OFF**:

```bash
INVALIDATE_ON_WRITE=false docker compose up -d
```

```bash
curl -s localhost:8000/product/2 | jq -c '{source, price: .product.price}'
curl -s localhost:8000/product/2 | jq -c '{source, price: .product.price}'
curl -s -X PUT -H 'Content-Type: application/json' -d '{"price": 499}' localhost:8000/product/2 \
  | jq -c '{cache_invalidated, warning, price: .product.price}'
curl -s localhost:8000/product/2 | jq -c '{source, price: .product.price}'
```

Expected: PostgreSQL now has `499`, but the cache still serves the **old** price `600` until the TTL runs out (check with `docker compose exec redis redis-cli TTL product:2`). After that, the next lookup is a miss that returns `499`:

```text
{"source":"database","price":600.0}
{"source":"redis","price":600.0}
{"cache_invalidated":false,"warning":"INVALIDATE_ON_WRITE is off: the cache may serve the old value for up to 60 s.","price":499.0}
{"source":"redis","price":600.0}
```

Switch invalidation back on (the default) before you continue:

```bash
docker compose up -d
```

### 6. Redis failure and recovery

Delete product 3 from the cache first (so the recovery below starts with a miss), then stop Redis:

```bash
docker compose exec redis redis-cli DEL product:3 > /dev/null
docker compose stop redis
curl -s localhost:8000/product/3 | jq -c '{source, instance, response_time_ms}'
curl -s localhost:8000/product/3 | jq -c '{source, instance, response_time_ms}'
curl -s localhost:8000/health | jq -c '{status, services}'
curl -s -o /dev/null -w 'HTTP %{http_code}\n' localhost:8000/health
```

Expected: lookups still work, but every one is a slow `database` read on both replicas; `/health` returns `503`. The dashboard shows "Degraded: Redis unavailable" and "Statistics unavailable". The replicas stay `(healthy)` in `docker compose ps`, because their health check (`/live`) does not depend on Redis:

```text
{"source":"database","instance":"3230ba148f45","response_time_ms":521.17}
{"source":"database","instance":"c448e08ac646","response_time_ms":527.84}
{"status":"degraded","services":{"database":"available","redis":"unavailable"}}
HTTP 503
```

The instance IDs and times differ on your machine. (`/health` also returns `instance` and `config`; `jq` shows only the relevant fields.)

Start Redis again. Caching resumes **without restarting the app**: the next lookup stores the product, the one after it is a hit, and `/health` is `200` again:

```bash
docker compose start redis
curl -s localhost:8000/product/3 | jq -c '{source, instance}'
curl -s localhost:8000/product/3 | jq -c '{source, instance}'
curl -s localhost:8000/health | jq -c '{status, services}'
curl -s -o /dev/null -w 'HTTP %{http_code}\n' localhost:8000/health
```

```text
{"source":"database","instance":"c448e08ac646"}
{"source":"redis","instance":"3230ba148f45"}
{"status":"healthy","services":{"database":"available","redis":"available"}}
HTTP 200
```

### 7. Replica failure

Stop one of the two app containers:

```bash
docker stop $(docker compose ps -q app | head -n 1)
docker compose ps app
for i in 1 2 3 4; do curl -s localhost:8000/product/3 | jq -c '{source, instance}'; done
```

Expected: only one replica is listed as running, and all requests are answered by it (same `instance` every time). Traefik removes the stopped container from rotation. If a request happens to hit the replica in the moment it dies, Traefik retries it on the other replica (it then takes about 1 s). Bring the replica back with:

```bash
docker compose up -d
```

### 8. Database failure

Make sure product 1 is cached and product 2 is not, then stop PostgreSQL:

```bash
curl -s localhost:8000/product/1 > /dev/null
docker compose exec redis redis-cli DEL product:2 > /dev/null
docker compose stop db
curl -s localhost:8000/product/1 | jq -c '{source, response_time_ms}'
curl -s -w ' HTTP %{http_code}\n' localhost:8000/product/2
curl -s localhost:8000/health | jq -c '{status, services}'
```

Expected: the cached product is still served from Redis (until its TTL runs out), the uncached one fails with `503`, and `/health` reports the database as unavailable:

```text
{"source":"redis","response_time_ms":0.45}
{"error":"The product database is currently unavailable."}
 HTTP 503
{"status":"degraded","services":{"database":"unavailable","redis":"available"}}
```

Start PostgreSQL again; lookups work again without restarting the app:

```bash
docker compose start db
```

## API examples

These endpoints are also available directly at `http://localhost:8000` (through Traefik; each request can be answered by either replica).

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
  "ttl_seconds": 60,
  "product": {
    "id": 1,
    "name": "Laptop",
    "category": "Electronics",
    "price": 1000.0,
    "stock": 15
  }
}
```

`instance` is the hostname of the app container that answered (Docker uses the short container ID). `ttl_seconds` is how long the entry stays in the cache: `60` right after a miss stored it, the remaining seconds on a hit, and `null` if Redis is unavailable. `response_time_ms` is the time spent in the backend. A miss takes about 500 ms, because every database read waits `DB_DELAY_MS` (simulated slow query, `SELECT pg_sleep(0.5)` in PostgreSQL). Repeating the request within 60 seconds should return `"source": "redis"` with the same product in about 1 ms:

```bash
curl -s localhost:8000/product/1 | jq .response_time_ms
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
  -d '{"price": 899.99}' localhost:8000/product/1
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

### Liveness (used by the container health check)

```text
GET /live
```

Always returns HTTP `200` with `{"status": "alive", "instance": "..."}` as long as the Flask process is running. Docker uses it for the `app` health check, and Traefik only routes to healthy containers. It deliberately does not check Redis or PostgreSQL (see `/health`).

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
  "instance": "0af5f6dc68f5",
  "config": {
    "invalidate_on_write": true,
    "cache_ttl_seconds": 60,
    "db_delay_ms": 500
  }
}
```

If Redis or PostgreSQL is unavailable, the endpoint returns HTTP `503` and reports the unavailable dependency. `config` is a read-only view of the experiment settings (changed only through environment variables); the dashboard uses it for the "Invalidate on write" indicator. `/health` is for the dashboard and for people; it is **not** used as the container health check, because then a Redis outage would mark all replicas unhealthy and Traefik would stop sending them traffic. The dashboard also displays this state. Product lookups can still read from PostgreSQL when Redis is unavailable, but caching will not be available until Redis recovers.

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

## Prebuilt image (container registry)

> **TODO(team):** the image has not been pushed yet. Replace `placeholder.invalid/dockerhub-user/cache-aside-demo` in `docker-compose.yml` and in the commands below with the real name (e.g. `<dockerhub-user>/cache-aside-demo`) after the first push. Until then, Compose cannot pull the placeholder and simply builds the image locally.

The `app` service has both `image:` and `build:`. This lets the stack run on a machine that cannot build the image:

```bash
docker compose pull app      # download the pushed image
docker compose up            # start without building
```

`docker compose up --build` still builds locally and tags the result with the same name.

The image is built for both `amd64` (most cloud VMs, Codespaces) and `arm64` (Apple Silicon). To publish a new version (after `docker login`):

```bash
docker buildx build --platform linux/amd64,linux/arm64 \
  -t placeholder.invalid/dockerhub-user/cache-aside-demo:1.0.0 --push .
```

Use a new version tag (`1.0.1`, `1.0.2`, …) whenever the app code changes, update the tag in `docker-compose.yml`, and push again. Never use `latest`.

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
| `APP_PORT` | `8000` | proxy | Host port of the proxy, i.e. of the dashboard and API |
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

### Port 8000 is already in use

Start the stack on another host port instead:

```bash
APP_PORT=8001 docker compose up --build
```

Then open **[http://localhost:8001](http://localhost:8001)**. You can also put `APP_PORT=8001` into a `.env` file (see "Configuration"). If port `8080` is taken, remove the optional `"8080:8080"` line from the `proxy` service; only the Traefik dashboard needs it.

### `404 page not found` or `Bad Gateway` right after starting

Traefik only routes to app containers that are `healthy`. Wait a few seconds until `docker compose ps` shows both `app` containers as `healthy`, then reload.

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
- Traefik (reverse proxy and load balancer)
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