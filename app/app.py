import logging
import os
import time

import psycopg2
import redis
from flask import Flask, jsonify, render_template, request

# Configure logging before importing our modules: db.py already logs at import time
# (e.g. an invalid DB_DELAY_MS).
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

import cache  # noqa: E402
import db  # noqa: E402
import stats  # noqa: E402

app = Flask(__name__)


def _read_bool_env(name, default):
    raw = os.getenv(name)
    if raw is None:
        return default
    value = raw.strip().lower()
    if value in ("1", "true", "yes", "on"):
        return True
    if value in ("0", "false", "no", "off"):
        return False
    app.logger.warning("Invalid %s=%r, using %s", name, raw, default)
    return default


# Experiment switch: with false, writes do NOT delete the cached value, so stale
# data is served until the TTL (cache.CACHE_TTL_SECONDS) expires.
INVALIDATE_ON_WRITE = _read_bool_env("INVALIDATE_ON_WRITE", True)
app.logger.info("INVALIDATE_ON_WRITE=%s", INVALIDATE_ON_WRITE)


def elapsed_ms(start_time):
    return round((time.perf_counter() - start_time) * 1000, 2)


@app.route("/")
def home():
    return render_template("index.html")


@app.route("/live")
def live():
    """Liveness only: the process is up and can answer HTTP.

    Used by the container health check. It does NOT check Redis or PostgreSQL:
    if Redis is down, /health returns 503, and using that as the health check would
    make Docker mark every replica unhealthy and Traefik would stop routing to all of them.
    """
    return jsonify({"status": "alive", "instance": stats.INSTANCE})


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
    body = {
        "status": "healthy" if healthy else "degraded",
        "services": services,
        "instance": stats.INSTANCE,
        # Read-only view of the experiment settings, so the dashboard can show which mode
        # is active. They are changed through environment variables, not through the API.
        "config": {
            "invalidate_on_write": INVALIDATE_ON_WRITE,
            "cache_ttl_seconds": cache.CACHE_TTL_SECONDS,
            "db_delay_ms": round(db.DB_DELAY_SECONDS * 1000),
        },
    }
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
                    # Seconds until this entry expires and the next lookup is a miss again.
                    "ttl_seconds": cache.ttl_seconds(product_id),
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
    ttl_seconds = None
    if cache_available:
        try:
            cache.set_product(product)
            ttl_seconds = cache.CACHE_TTL_SECONDS
            stats.record_event(f"STORED IN CACHE -> {cache_key}")
        except redis.RedisError:
            app.logger.warning("Redis write failed for %s", cache_key, exc_info=True)
            stats.record_event(f"CACHE WRITE FAILED -> {cache_key}")

    return jsonify(
        {
            "source": "database",
            "instance": stats.INSTANCE,
            "response_time_ms": elapsed_ms(start_time),
            # Freshly cached for the full TTL, or None if it could not be cached.
            "ttl_seconds": ttl_seconds,
            "product": product,
        }
    )


MAX_PRICE = 1_000_000_000
MAX_STOCK = 2_147_483_647  # products.stock is a PostgreSQL INT


def _validate_update(body):
    """Return (price, stock, error). price/stock are None if not given."""
    if not isinstance(body, dict):
        return None, None, "Request body must be a JSON object."
    unknown = set(body) - {"price", "stock"}
    if unknown:
        return None, None, f"Unknown field(s): {', '.join(sorted(unknown))}."
    price, stock = body.get("price"), body.get("stock")
    if price is None and stock is None:
        return None, None, "Provide at least one of 'price' or 'stock'."
    # bool is a subclass of int in Python, so exclude it explicitly. The range check also
    # rejects NaN and Infinity, which Python's JSON parser accepts (NaN compares False).
    if price is not None and (
        isinstance(price, bool) or not isinstance(price, (int, float)) or not 0 <= price <= MAX_PRICE
    ):
        return None, None, f"'price' must be a number between 0 and {MAX_PRICE}."
    if stock is not None and (
        isinstance(stock, bool) or not isinstance(stock, int) or not 0 <= stock <= MAX_STOCK
    ):
        return None, None, f"'stock' must be an integer between 0 and {MAX_STOCK}."
    return price, stock, None


@app.route("/product/<int:product_id>", methods=["PUT"])
def update_product(product_id):
    cache_key = cache.product_key(product_id)
    price, stock, error = _validate_update(request.get_json(silent=True))
    if error:
        return jsonify({"error": error}), 400

    # 1. Write to the source of truth first (committed before we touch the cache).
    try:
        product = db.update_product(product_id, price=price, stock=stock)
    except psycopg2.Error:
        app.logger.exception("Database update failed for product %s", product_id)
        return jsonify({"error": "The product database is currently unavailable."}), 503

    if product is None:
        return jsonify({"error": "Product not found."}), 404

    body = {"product": product, "instance": stats.INSTANCE, "cache_invalidated": False}

    # 2. Then delete the cached copy, so the next read is a miss and loads the new value.
    if not INVALIDATE_ON_WRITE:
        body["warning"] = (
            f"INVALIDATE_ON_WRITE is off: the cache may serve the old value "
            f"for up to {cache.CACHE_TTL_SECONDS} s."
        )
        stats.record_event(f"INVALIDATION SKIPPED -> {cache_key}")
        return jsonify(body)

    try:
        cache.delete_product(product_id)
        body["cache_invalidated"] = True
        stats.record_event(f"CACHE INVALIDATED -> {cache_key}")
    except redis.RedisError:
        # The write itself succeeded. The TTL limits how long a stale entry can live.
        app.logger.warning("Could not invalidate %s (Redis unavailable)", cache_key, exc_info=True)
        body["warning"] = (
            f"Saved, but the cache could not be invalidated (Redis unavailable). "
            f"A cached old value may be served for up to {cache.CACHE_TTL_SECONDS} s."
        )
        stats.record_event(f"INVALIDATION FAILED -> {cache_key}")

    return jsonify(body)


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
