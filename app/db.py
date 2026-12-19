"""PostgreSQL access: the source of truth for products."""
from contextlib import closing
import logging
import os

import psycopg2

log = logging.getLogger(__name__)


def _read_delay_seconds():
    """Artificial delay for every product read, from DB_DELAY_MS (default 0).

    Simulates a slow query so the benefit of the cache is visible.
    Invalid values fall back to 0 with a warning.
    """
    raw = os.getenv("DB_DELAY_MS", "0")
    try:
        delay_ms = int(raw)
        if delay_ms < 0:
            raise ValueError
    except ValueError:
        log.warning("Invalid DB_DELAY_MS=%r, using 0", raw)
        delay_ms = 0
    return delay_ms / 1000


DB_DELAY_SECONDS = _read_delay_seconds()


def get_connection():
    return psycopg2.connect(
        host=os.getenv("DB_HOST", "db"),
        database=os.getenv("POSTGRES_DB", "shop"),
        user=os.getenv("POSTGRES_USER", "admin"),
        password=os.getenv("POSTGRES_PASSWORD", "secret"),
        connect_timeout=3,
    )


def _row_to_product(row):
    return {
        "id": row[0],
        "name": row[1],
        "category": row[2],
        "price": float(row[3]),
        "stock": row[4],
    }


def fetch_product(product_id):
    """Return the product as a dict, or None if it does not exist.

    Raises psycopg2.Error if the database is unreachable.
    """
    with closing(get_connection()) as conn:
        with conn.cursor() as cur:
            if DB_DELAY_SECONDS:
                # pg_sleep runs inside PostgreSQL, so the delay really occupies
                # a database connection, like a slow query would.
                cur.execute("SELECT pg_sleep(%s)", (DB_DELAY_SECONDS,))
            cur.execute(
                "SELECT id, name, category, price, stock FROM products WHERE id = %s",
                (product_id,),
            )
            row = cur.fetchone()
    return _row_to_product(row) if row else None


def update_product(product_id, price=None, stock=None):
    """Update price and/or stock (None = keep the current value) and commit.

    Returns the updated product, or None if it does not exist.
    Raises psycopg2.Error if the database is unreachable.
    """
    with closing(get_connection()) as conn:
        with conn:  # commits on success, rolls back on error
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE products
                    SET price = COALESCE(%s, price), stock = COALESCE(%s, stock)
                    WHERE id = %s
                    RETURNING id, name, category, price, stock
                    """,
                    (price, stock, product_id),
                )
                row = cur.fetchone()
    return _row_to_product(row) if row else None


def ping():
    with closing(get_connection()) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT 1")
