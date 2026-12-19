import logging
import time

import psycopg2
import redis
from flask import Flask, jsonify, render_template

# Configure logging before importing our modules: db.py already logs at import time
# (e.g. an invalid DB_DELAY_MS).
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

import cache  # noqa: E402
import db  # noqa: E402
import stats  # noqa: E402

app = Flask(__name__)


def elapsed_ms(start_time):
    return round((time.perf_counter() - start_time) * 1000, 2)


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
        db.ping()
    except psycopg2.Error:
        app.logger.warning("Database health check failed", exc_info=True)
        services["database"] = "unavailable"

    healthy = all(status == "available" for status in services.values())
    body = {"status": "healthy" if healthy else "degraded", "services": services, "instance": stats.INSTANCE}
    return jsonify(body), (200 if healthy else 503)


@app.route("/product/<int:product_id>")
def get_product(product_id):
    start_time = time.perf_counter()
    cache_key = cache.product_key(product_id)
    cache_available = True

    # 1. Look in the cache first.
    try:
        product = cache.get_product(product_id)
        if product is not None:
            stats.record_result(hit=True)
            stats.record_event(f"CACHE HIT -> {cache_key}")
            return jsonify(
                {
                    "source": "redis",
                    "instance": stats.INSTANCE,
                    "response_time_ms": elapsed_ms(start_time),
                    "product": product,
                }
            )
    except redis.RedisError:
        cache_available = False
        app.logger.warning("Redis read failed for %s", cache_key, exc_info=True)
        stats.record_event(f"CACHE UNAVAILABLE -> {cache_key}")
    except ValueError:  # corrupt JSON in the cache
        app.logger.warning("Invalid cached product for %s", cache_key, exc_info=True)
        try:
            cache.delete_product(product_id)
        except redis.RedisError:
            cache_available = False
            app.logger.warning("Could not remove invalid cache entry %s", cache_key, exc_info=True)
        stats.record_event(f"INVALID CACHE ENTRY -> {cache_key}")

    # 2. Miss: read from the source of truth.
    stats.record_result(hit=False)
    if cache_available:
        stats.record_event(f"CACHE MISS -> {cache_key}")

    try:
        product = db.fetch_product(product_id)
    except psycopg2.Error:
        app.logger.exception("Database query failed for product %s", product_id)
        return jsonify({"error": "The product database is currently unavailable."}), 503

    if product is None:
        # Not cached on purpose: errors and 404s never go into the cache.
        return jsonify({"error": "Product not found."}), 404

    # 3. Store the result in the cache for the next request.
    if cache_available:
        try:
            cache.set_product(product)
            stats.record_event(f"STORED IN CACHE -> {cache_key}")
        except redis.RedisError:
            app.logger.warning("Redis write failed for %s", cache_key, exc_info=True)
            stats.record_event(f"CACHE WRITE FAILED -> {cache_key}")

    return jsonify(
        {
            "source": "database",
            "instance": stats.INSTANCE,
            "response_time_ms": elapsed_ms(start_time),
            "product": product,
        }
    )


STATS_UNAVAILABLE = {"error": "Statistics unavailable: Redis is not reachable."}


@app.route("/stats")
def get_stats():
    try:
        return jsonify(stats.get_stats())
    except redis.RedisError:
        app.logger.warning("Could not read stats from Redis", exc_info=True)
        return jsonify(STATS_UNAVAILABLE), 503


@app.route("/events")
def get_events():
    try:
        return jsonify(stats.get_events())
    except redis.RedisError:
        app.logger.warning("Could not read events from Redis", exc_info=True)
        return jsonify(STATS_UNAVAILABLE), 503


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)
