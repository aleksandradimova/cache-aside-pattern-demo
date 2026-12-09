from flask import Flask, jsonify
import psycopg2
import redis
import json
import time

app = Flask(__name__)

cache_hits = 0
cache_misses = 0

event_log = []

# ----------------------------
# PostgreSQL Connection
# ----------------------------

def get_db_connection():

    return psycopg2.connect(
        host="db",
        database="shop",
        user="admin",
        password="secret"
    )

# ----------------------------
# Redis Connection
# ----------------------------

cache = redis.Redis(
    host="redis",
    port=6379,
    decode_responses=True
)

# ----------------------------
# Home
# ----------------------------

@app.route("/")
def home():

    return {
        "message": "Cache Aside Pattern API Running"
    }

# ----------------------------
# Product Endpoint
# ----------------------------

@app.route("/product/<int:product_id>")
def get_product(product_id):

    global cache_hits
    global cache_misses

    start_time = time.perf_counter()

    cache_key = f"product:{product_id}"

    cached_product = cache.get(cache_key)

    if cached_product:

        cache_hits += 1

        event_log.append(
            f"CACHE HIT -> {cache_key}"
        )

        response_time = (
            time.perf_counter() - start_time
        ) * 1000

        return jsonify({

            "source": "redis",

            "response_time_ms":
                round(response_time, 2),

            "product":
                json.loads(cached_product)
        })

    cache_misses += 1

    event_log.append(
        f"CACHE MISS -> {cache_key}"
    )

    conn = get_db_connection()

    cur = conn.cursor()

    cur.execute(
        """
        SELECT
            id,
            name,
            category,
            price,
            stock
        FROM products
        WHERE id = %s
        """,
        (product_id,)
    )

    row = cur.fetchone()

    cur.close()
    conn.close()

    if row is None:

        return jsonify({
            "error":
            "Product not found"
        }), 404

    product = {

        "id": row[0],
        "name": row[1],
        "category": row[2],
        "price": float(row[3]),
        "stock": row[4]
    }

    cache.setex(
        cache_key,
        60,
        json.dumps(product)
    )

    event_log.append(
        f"STORED IN CACHE -> {cache_key}"
    )

    response_time = (
        time.perf_counter() - start_time
    ) * 1000

    return jsonify({

        "source": "database",

        "response_time_ms":
            round(response_time, 2),

        "product":
            product
    })

# ----------------------------
# Statistics Endpoint
# ----------------------------

@app.route("/stats")
def stats():

    total_requests = (
        cache_hits +
        cache_misses
    )

    if total_requests > 0:

        hit_rate = round(
            cache_hits /
            total_requests *
            100,
            2
        )

    else:

        hit_rate = 0

    return jsonify({

        "cache_hits":
            cache_hits,

        "cache_misses":
            cache_misses,

        "total_requests":
            total_requests,

        "hit_rate":
            hit_rate
    })

# ----------------------------
# Event Log Endpoint
# ----------------------------

@app.route("/events")
def events():

    return jsonify(
        event_log[-20:]
    )

# ----------------------------
# Start Flask
# ----------------------------

if __name__ == "__main__":

    app.run(
        host="0.0.0.0",
        port=5000
    )