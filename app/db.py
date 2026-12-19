"""PostgreSQL access: the source of truth for products."""
from contextlib import closing
import os

import psycopg2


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
            cur.execute(
                "SELECT id, name, category, price, stock FROM products WHERE id = %s",
                (product_id,),
            )
            row = cur.fetchone()
    return _row_to_product(row) if row else None


def ping():
    with closing(get_connection()) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT 1")
