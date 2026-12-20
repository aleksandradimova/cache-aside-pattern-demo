"""Redis access for cached products (the "cache" in cache-aside)."""
import json
import os

import redis
from redis.backoff import NoBackoff
from redis.retry import Retry

CACHE_TTL_SECONDS = 60

# Fail fast: if Redis is down, the request should fall back to PostgreSQL quickly
# instead of hanging (graceful degradation). Short timeouts, and no automatic retries:
# redis-py 8 retries 3 times with backoff by default, which made every Redis call take
# about 4.5 s while Redis was stopped.
client = redis.Redis(
    host=os.getenv("REDIS_HOST", "redis"),
    port=int(os.getenv("REDIS_PORT", "6379")),
    decode_responses=True,
    socket_connect_timeout=1,
    socket_timeout=1,
    retry=Retry(NoBackoff(), 0),
)


def product_key(product_id):
    return f"product:{product_id}"


def get_product(product_id):
    """Return the cached product dict, or None on a miss.

    Raises redis.RedisError if Redis is unreachable and
    ValueError (json.JSONDecodeError) if the cached value is corrupt.
    """
    cached = client.get(product_key(product_id))
    return json.loads(cached) if cached else None


def set_product(product):
    client.setex(product_key(product["id"]), CACHE_TTL_SECONDS, json.dumps(product))


def ttl_seconds(product_id):
    """Remaining lifetime of the cached product in seconds, or None if unknown.

    Only for display in the dashboard, so a Redis error here must not fail the request.
    """
    try:
        ttl = client.ttl(product_key(product_id))
    except redis.RedisError:
        return None
    # -2 = key gone (expired in the meantime), -1 = no expiry set: both "unknown" here.
    return ttl if ttl >= 0 else None


def delete_product(product_id):
    client.delete(product_key(product_id))


def ping():
    client.ping()
