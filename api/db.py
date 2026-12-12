"""SQLite connection + schema. Only the API talks to the database."""
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
DB_PATH = Path(os.environ.get("BEAN_DB", PROJECT_DIR / "shop.db"))
DOCS_DIR = PROJECT_DIR / "docs"

SCHEMA = """
CREATE TABLE IF NOT EXISTS products (
    id               INTEGER PRIMARY KEY,
    name             TEXT NOT NULL UNIQUE,
    origin           TEXT NOT NULL,
    roast            TEXT NOT NULL CHECK (roast IN ('light', 'medium', 'dark')),
    price_eur        REAL NOT NULL CHECK (price_eur > 0),
    stock_kg         REAL NOT NULL CHECK (stock_kg >= 0),
    reorder_level_kg REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS customers (
    id        INTEGER PRIMARY KEY,
    name      TEXT NOT NULL,
    email     TEXT NOT NULL UNIQUE COLLATE NOCASE,
    city      TEXT NOT NULL,
    joined_at TEXT NOT NULL,
    notes     TEXT
);
CREATE TABLE IF NOT EXISTS orders (
    id            INTEGER PRIMARY KEY,
    customer_id   INTEGER NOT NULL REFERENCES customers(id),
    status        TEXT NOT NULL CHECK (status IN ('new', 'paid', 'shipped', 'cancelled')),
    created_at    TEXT NOT NULL,
    cancel_reason TEXT
);
CREATE TABLE IF NOT EXISTS order_lines (
    order_id   INTEGER NOT NULL REFERENCES orders(id),
    product_id INTEGER NOT NULL REFERENCES products(id),
    qty_kg     REAL NOT NULL CHECK (qty_kg > 0),
    unit_price REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS users (
    id       INTEGER PRIMARY KEY,
    name     TEXT NOT NULL UNIQUE,
    role     TEXT NOT NULL CHECK (role IN ('viewer', 'staff', 'owner')),
    key_hash TEXT NOT NULL UNIQUE          -- only a hash is stored, never the key itself
);
CREATE TABLE IF NOT EXISTS audit_log (
    id     INTEGER PRIMARY KEY,
    ts     TEXT NOT NULL,
    actor  TEXT NOT NULL,                  -- which user (API key) made the change
    tool   TEXT NOT NULL,
    args   TEXT NOT NULL,
    result TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS idempotency (
    key        TEXT NOT NULL,
    user_id    INTEGER NOT NULL REFERENCES users(id),
    response   TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (key, user_id)
);
CREATE INDEX IF NOT EXISTS idx_orders_customer ON orders(customer_id);
CREATE INDEX IF NOT EXISTS idx_orders_created ON orders(created_at);
CREATE INDEX IF NOT EXISTS idx_lines_order ON order_lines(order_id);
"""


@contextmanager
def connect():
    """Open a connection, commit on success, roll back on error."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_schema() -> None:
    with connect() as conn:
        conn.executescript(SCHEMA)
