from collections import deque
from contextlib import closing
import json
import os
import threading
import time

import psycopg2
import redis
from flask import Flask, jsonify, render_template

app = Flask(__name__)

cache_hits = 0
cache_misses = 0
event_log = deque(maxlen=50)
stats_lock = threading.Lock()


def get_db_connection():
    return psycopg2.connect(
        host=os.getenv("DB_HOST", "db"),
        database=os.getenv("POSTGRES_DB", "shop"),
        user=os.getenv("POSTGRES_USER", "admin"),
        password=os.getenv("POSTGRES_PASSWORD", "secret"),
        connect_timeout=3,
    )


cache = redis.Redis(
    host=os.getenv("REDIS_HOST", "redis"),
    port=int(os.getenv("REDIS_PORT", "6379")),
    decode_responses=True,
    socket_connect_timeout=1,
    socket_timeout=1,
)


def record_event(message):
    with stats_lock:
        event_log.append(message)


def record_cache_result(hit):
    global cache_hits, cache_misses

    with stats_lock:
        if hit:
            cache_hits += 1
        else:
            cache_misses += 1


@app.route("/")
def home():
    return render_template("index.html")


@app.route("/health")
def health():
    services = {"redis": "available", "database": "available"}

    try:
        cache.ping()
    except redis.RedisError:
        app.logger.warning("Redis health check failed", exc_info=True)
        services["redis"] = "unavailable"

    try:
        with closing(get_db_connection()) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1")
    except psycopg2.Error:
        app.logger.warning("Database health check failed", exc_info=True)
        services["database"] = "unavailable"

    healthy = all(status == "available" for status in services.values())
    return jsonify({"status": "healthy" if healthy else "degraded", "services": services}), (
        200 if healthy else 503
    )


@app.route("/product/<int:product_id>")
def get_product(product_id):
    start_time = time.perf_counter()
    cache_key = f"product:{product_id}"
    cache_available = True

    try:
        cached_product = cache.get(cache_key)
        if cached_product:
            product = json.loads(cached_product)
            record_cache_result(hit=True)
            record_event(f"CACHE HIT -> {cache_key}")
            return jsonify(
                {
                    "source": "redis",
                    "response_time_ms": round((time.perf_counter() - start_time) * 1000, 2),
                    "product": product,
                }
            )
    except redis.RedisError:
        cache_available = False
        app.logger.warning("Redis read failed for %s", cache_key, exc_info=True)
        record_event(f"CACHE UNAVAILABLE -> {cache_key}")
    except (TypeError, json.JSONDecodeError):
        app.logger.warning("Invalid cached product for %s", cache_key, exc_info=True)
        try:
            cache.delete(cache_key)
        except redis.RedisError:
            cache_available = False
            app.logger.warning("Could not remove invalid cache entry %s", cache_key, exc_info=True)
        record_event(f"INVALID CACHE ENTRY -> {cache_key}")

    record_cache_result(hit=False)
    if cache_available:
        record_event(f"CACHE MISS -> {cache_key}")

    try:
        with closing(get_db_connection()) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, name, category, price, stock
                    FROM products
                    WHERE id = %s
                    """,
                    (product_id,),
                )
                row = cur.fetchone()
    except psycopg2.Error:
        app.logger.exception("Database query failed for product %s", product_id)
        return jsonify({"error": "The product database is currently unavailable."}), 503

    if row is None:
        return jsonify({"error": "Product not found."}), 404

    product = {
        "id": row[0],
        "name": row[1],
        "category": row[2],
        "price": float(row[3]),
        "stock": row[4],
    }

    if cache_available:
        try:
            cache.setex(cache_key, 60, json.dumps(product))
            record_event(f"STORED IN CACHE -> {cache_key}")
        except redis.RedisError:
            app.logger.warning("Redis write failed for %s", cache_key, exc_info=True)
            record_event(f"CACHE WRITE FAILED -> {cache_key}")

    return jsonify(
        {
            "source": "database",
            "response_time_ms": round((time.perf_counter() - start_time) * 1000, 2),
            "product": product,
        }
    )


@app.route("/stats")
def stats():
    with stats_lock:
        total_requests = cache_hits + cache_misses
        hit_rate = round(cache_hits / total_requests * 100, 2) if total_requests else 0
        return jsonify(
            {
                "cache_hits": cache_hits,
                "cache_misses": cache_misses,
                "total_requests": total_requests,
                "hit_rate": hit_rate,
            }
        )


@app.route("/events")
def events():
    with stats_lock:
        return jsonify(list(event_log)[-20:])


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)
