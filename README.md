# cache-aside-pattern-demo
Middleware Technology project demonstrating the Cache Aside Pattern using Docker, Redis and PostgreSQL.
# Cache Aside Pattern Demo

## Overview

This project demonstrates the Cache Aside Pattern using:

- Flask
- PostgreSQL
- Redis
- Docker
- Docker Compose

The application shows how caching can reduce database load and improve performance.

Instead of querying PostgreSQL for every request, frequently requested products are temporarily stored in Redis. Future requests can then be served directly from Redis, resulting in significantly faster response times.

---

# Architecture

```text
                Client
                   |
                   v
            Flask Application
                   |
           -----------------
           |               |
           v               v
        Redis         PostgreSQL
        Cache          Database
```

## Components

### Flask

Flask acts as the middleware layer and exposes REST endpoints to the user.

### PostgreSQL

PostgreSQL stores the persistent product information.

### Redis

Redis stores frequently accessed products in memory.

### Docker

Docker runs all services inside isolated containers.

### Docker Compose

Docker Compose starts all containers together and manages their communication.

---

# Cache Aside Pattern

The Cache Aside Pattern works as follows:

```text
1. User requests a product.

2. Flask checks Redis.

3. Is the product already cached?

   YES
     |
     v
   Return product from Redis.

   NO
     |
     v
   Retrieve product from PostgreSQL.
     |
     v
   Store product in Redis.
     |
     v
   Return product to user.
```

---

# Requirements

Before running the project, install:

- Docker Desktop
- Git

Verify installation:

```bash
docker --version
```

Example:

```bash
Docker version 29.x.x
```

Verify Docker Compose:

```bash
docker compose version
```

Example:

```bash
Docker Compose version v5.x.x
```

Verify Git:

```bash
git --version
```

---

# Clone The Repository

Open a terminal and run:

```bash
git clone https://github.com/YOUR_USERNAME/cache-aside-pattern-demo.git
```

Navigate into the project directory:

```bash
cd cache-aside-pattern-demo
```

---

# Project Structure

```text
cache-aside-pattern-demo
│
├── app
│   ├── app.py
│   ├── requirements.txt
│   │
│   ├── templates
│   │   └── index.html
│   │
│   └── static
│       ├── app.js
│       └── style.css
│
├── database
│   └── init.sql
│
├── Dockerfile
├── docker-compose.yml
├── README.md
└── .gitignore
```

---

# Building The Project

Build all Docker containers:

```bash
docker compose build
```

Docker will:

1. Download required images
2. Install application dependencies
3. Build the Flask container
4. Configure PostgreSQL
5. Configure Redis

---

# Starting The Project

Start all services:

```bash
docker compose up
```

Or run them in background mode:

```bash
docker compose up -d
```

Expected output:

```text
app-1
db-1
redis-1
```

All containers should be running successfully.

---

# Stopping The Project

To stop the application:

```bash
CTRL + C
```

Or:

```bash
docker compose down
```

---

# Opening The Application

Open your browser and navigate to:

```text
http://localhost:5000
```

The Cache Aside Dashboard will be displayed.

---

# Testing The Cache Aside Pattern

## First Request

Open:

```text
http://localhost:5000/product/1
```

Example response:

```json
{
  "source": "database",
  "response_time_ms": 120.52,
  "product": {
    "id": 1,
    "name": "Laptop",
    "category": "Electronics",
    "price": 1000.0,
    "stock": 15
  }
}
```

### What happens?

1. Flask receives the request.
2. Redis does not contain the product.
3. Cache Miss occurs.
4. PostgreSQL is queried.
5. Product is returned.
6. Product is stored inside Redis.

Flow:

```text
Client
  |
  v
Redis
  |
MISS
  |
  v
PostgreSQL
  |
Store In Redis
  |
Return Result
```

---

## Second Request

Refresh:

```text
http://localhost:5000/product/1
```

Example response:

```json
{
  "source": "redis",
  "response_time_ms": 3.42,
  "product": {
    "id": 1,
    "name": "Laptop",
    "category": "Electronics",
    "price": 1000.0,
    "stock": 15
  }
}
```

### What happens?

1. Flask receives the request.
2. Redis already contains the product.
3. Cache Hit occurs.
4. Product is immediately returned.
5. PostgreSQL is not accessed.

Flow:

```text
Client
  |
  v
Redis
  |
HIT
  |
  v
Return Result
```

---

# Statistics Endpoint

Open:

```text
http://localhost:5000/stats
```

Example:

```json
{
  "cache_hits": 5,
  "cache_misses": 2,
  "total_requests": 7,
  "hit_rate": 71.43
}
```

## Explanation

| Field | Description |
|---------|-------------|
| cache_hits | Number of successful cache lookups |
| cache_misses | Number of failed cache lookups |
| total_requests | Total requests processed |
| hit_rate | Cache effectiveness percentage |

---

# Health Endpoint

The dashboard checks whether the Redis cache and PostgreSQL database are available:

```text
http://localhost:5000/health
```

The endpoint returns an overall `healthy` or `degraded` status and the availability of each dependency.

---

# Event Log Endpoint

Open:

```text
http://localhost:5000/events
```

Example:

```json
[
  "CACHE MISS -> product:1",
  "STORED IN CACHE -> product:1",
  "CACHE HIT -> product:1"
]
```

The event log records cache activity and helps visualise the application behaviour.

---

# Cache Expiration

Products remain in Redis for:

```text
60 seconds
```

After 60 seconds Redis automatically removes the cached entry.

The next request triggers:

```text
CACHE MISS
```

and the product is loaded again from PostgreSQL.

---

# Rebuilding After Code Changes

Whenever code changes are made:

Stop containers:

```bash
docker compose down
```

Rebuild and restart:

```bash
docker compose up --build
```

---

# Team Development Workflow

Pull latest changes:

```bash
git pull
```

Add changes:

```bash
git add .
```

Create commit:

```bash
git commit -m "Description of changes"
```

Push changes:

```bash
git push
```

---

# Demonstration Scenario

The following demonstration can be used during the presentation.

### Step 1

Open:

```text
http://localhost:5000/product/1
```

Result:

```text
Source = Database
```

Explain:

The cache is empty and PostgreSQL must provide the data.

---

### Step 2

Refresh the same page.

Result:

```text
Source = Redis
```

Explain:

The product already exists in Redis and PostgreSQL is bypassed.

---

### Step 3

Open:

```text
http://localhost:5000/stats
```

Show cache hit statistics.

---

### Step 4

Open:

```text
http://localhost:5000/events
```

Show cache activity logs.

---

# Benefits Of The Cache Aside Pattern

- Reduced database load
- Faster response times
- Better scalability
- Improved user experience
- Common enterprise architecture pattern

---

# Technologies Used

- Flask
- PostgreSQL
- Redis
- Docker
- Docker Compose
- HTML
- CSS
- JavaScript
- GitHub

---

# Authors

Aleksandra Dimova | Patrick Ade | Noel Rieg

Middleware Technology Project

Cache Aside Pattern Demonstration