"""Hit/miss counters and the event log, stored in Redis.

They live in Redis (not in process memory) so that all app replicas share
the same numbers and they survive an app restart.
"""
import logging
import socket

import redis

from cache import client

log = logging.getLogger(__name__)

# The container hostname (Docker sets it to the short container ID).
# Lets you see which replica answered a request.
INSTANCE = socket.gethostname()

HITS_KEY = "stats:hits"
MISSES_KEY = "stats:misses"
EVENTS_KEY = "events"
MAX_EVENTS = 50


def record_result(hit):
    """Count a hit or miss. Never raises: stats must not break a request."""
    try:
        client.incr(HITS_KEY if hit else MISSES_KEY)
    except redis.RedisError:
        log.warning("Could not record cache %s (Redis unavailable)", "hit" if hit else "miss")


def record_event(message):
    """Append an event to the capped list. Never raises."""
    try:
        pipe = client.pipeline()
        pipe.lpush(EVENTS_KEY, f"{message} (instance {INSTANCE})")
        pipe.ltrim(EVENTS_KEY, 0, MAX_EVENTS - 1)  # keep only the newest MAX_EVENTS
        pipe.execute()
    except redis.RedisError:
        log.warning("Could not record event %r (Redis unavailable)", message)


def get_stats():
    """Raises redis.RedisError if Redis is unreachable."""
    hits, misses = client.mget(HITS_KEY, MISSES_KEY)
    hits, misses = int(hits or 0), int(misses or 0)
    total = hits + misses
    return {
        "cache_hits": hits,
        "cache_misses": misses,
        "total_requests": total,
        "hit_rate": round(hits / total * 100, 2) if total else 0,
    }


def get_events(limit=20):
    """Newest `limit` events in oldest-to-newest order. Raises redis.RedisError."""
    newest_first = client.lrange(EVENTS_KEY, 0, limit - 1)
    return list(reversed(newest_first))
