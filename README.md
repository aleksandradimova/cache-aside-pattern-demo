# Cache Aside Pattern Demo

A Dockerized Flask application that demonstrates the **cache-aside pattern** with Redis and PostgreSQL. Use the dashboard to look up sample products and see whether each response came from the cache or the database.

## Architecture

```mermaid
flowchart LR
    user(["Browser<br/>dashboard UI"])

    subgraph compose["Docker Compose (default bridge network)"]
        direction LR
        app["<b>app</b><br/>Flask + Python 3.12<br/>built from ./Dockerfile<br/>:5000"]
        redis[("<b>redis</b><br/>redis:7<br/>cache, TTL 60 s<br/>:6379")]
        db[("<b>db</b><br/>postgres:16<br/>source of truth<br/>:5432")]
        init[/"database/init.sql<br/>(bind mount)"/]
    end

    user -- "HTTP: /, /product/&lt;id&gt;,<br/>/stats, /events, /health" --> app
    app -- "1. GET product:&lt;id&gt;<br/>3. SETEX product:&lt;id&gt; 60<br/>(RESP over TCP, 1 s timeout)" --> redis
    app -- "2. on miss: SELECT ... WHERE id = %s<br/>(PostgreSQL wire protocol, psycopg2)" --> db
    init -. "runs on first start" .-> db
```

- **app** is the only custom container. It serves the dashboard and the REST API, and it implements the cache-aside logic: it reads from Redis first, falls back to PostgreSQL on a miss, and writes the result back to Redis.
- **redis** is a shared, in-memory cache. If it fails, nothing is lost and the app keeps answering from PostgreSQL.
- **db** stores the product data. On its first start it runs `database/init.sql` to create the sample data.
- The containers reach each other by service name (`redis`, `db`) through Docker Compose's internal DNS.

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
2. The first lookup for that product should show **PostgreSQL** as its source. The activity panel records a cache miss followed by storing the product in Redis.
3. Run the same query again. It should show **Redis cache** as its source; PostgreSQL is not queried on a cache hit.
4. Try IDs `2` and `3` to see the same flow for the other sample products.

The dashboard refreshes its metrics and activity automatically. The cache hit rate and counters are in memory and reset when the Flask container restarts.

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
  "response_time_ms": 8.42,
  "product": {
    "id": 1,
    "name": "Laptop",
    "category": "Electronics",
    "price": 1000.0,
    "stock": 15
  }
}
```

Repeating the request within 60 seconds should return `"source": "redis"` with the same product. The browser dashboard shows the product, its source, backend response time, and total round-trip time.

A product ID that is not in the sample data, such as `/product/99`, returns HTTP `404`:

```json
{
  "error": "Product not found."
}
```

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

The exact values depend on the requests made since the Flask process started. A product lookup that misses the cache counts as a miss, including a lookup for an unknown product.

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
  }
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
  "CACHE MISS -> product:1",
  "STORED IN CACHE -> product:1",
  "CACHE HIT -> product:1"
]
```

Events are returned in oldest-to-newest order and the endpoint returns up to the latest 20. The dashboard displays the newest events first.

## Stop and restart

If `docker compose up --build` is running in the foreground, press **Ctrl+C** in that terminal. You can also stop and remove the containers and network from another terminal:

```bash
docker compose down
```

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

Change the host-side port in `docker-compose.yml` from `"5000:5000"` to `"5001:5000"`, then restart the stack. Open **[http://localhost:5001](http://localhost:5001)** instead. The second port in the mapping must remain `5000`.

### A query returns "Product not found"

Use one of the sample IDs: `1`, `2`, or `3`. The API returns HTTP `404` for IDs not present in the database.

## Project structure

```text
cache-aside-pattern-demo
├── app
│   ├── app.py
│   ├── requirements.txt
│   ├── static
│   │   ├── app.js
│   │   └── style.css
│   └── templates
│       └── index.html
├── database
│   └── init.sql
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
- **Cache miss:** Flask reads the product from PostgreSQL, stores it in Redis for 60 seconds, and returns it.
- The dashboard displays which source served the product and refreshes the cache metrics and event list.

That is the cache-aside pattern: the application checks and populates the cache, while PostgreSQL remains the persistent source of product data.

## Authors

Aleksandra Dimova | Patrick Ade | Noel Rieg

Middleware Technology Project