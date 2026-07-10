import sqlite3
from pathlib import Path
from contextlib import contextmanager

DB_PATH = Path(__file__).parent / "gdebenzin.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS stations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    external_id TEXT UNIQUE,
    brand TEXT NOT NULL,
    name TEXT NOT NULL,
    address TEXT,
    lat REAL NOT NULL,
    lon REAL NOT NULL,
    fuel_types TEXT NOT NULL DEFAULT '[]',
    station_ref TEXT
);

CREATE TABLE IF NOT EXISTS prices (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    station_id INTEGER NOT NULL REFERENCES stations(id) ON DELETE CASCADE,
    fuel_type TEXT NOT NULL,
    price REAL NOT NULL,
    reported_at TEXT NOT NULL DEFAULT (datetime('now')),
    client_id TEXT
);

CREATE INDEX IF NOT EXISTS idx_prices_station_fuel ON prices(station_id, fuel_type, reported_at DESC);
"""


def get_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def db_session():
    conn = get_connection()
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db():
    with db_session() as conn:
        conn.executescript(SCHEMA)
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(stations)")}
        if "station_ref" not in columns:
            conn.execute("ALTER TABLE stations ADD COLUMN station_ref TEXT")

        price_columns = {row["name"] for row in conn.execute("PRAGMA table_info(prices)")}
        if "client_id" not in price_columns:
            conn.execute("ALTER TABLE prices ADD COLUMN client_id TEXT")


if __name__ == "__main__":
    init_db()
    print(f"База инициализирована: {DB_PATH}")
