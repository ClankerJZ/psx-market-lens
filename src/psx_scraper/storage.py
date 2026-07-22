"""SQLite persistence for the PSX scraper PoC."""
from __future__ import annotations

import sqlite3
from pathlib import Path


BAR_COLUMNS = ("trade_date", "security_type", "symbol", "ldcp", "open", "high", "low", "close", "change", "change_pct", "volume")
SNAPSHOT_COLUMNS = ("observed_at", "symbol", "sector", "listed_in", "ldcp", "open", "high", "low", "current", "change", "change_pct", "volume")


def init_db(path: str | Path) -> None:
    with sqlite3.connect(path) as conn:
        conn.executescript("""
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS daily_bars (
          trade_date TEXT NOT NULL,
          security_type TEXT NOT NULL,
          symbol TEXT NOT NULL,
          ldcp REAL, open REAL, high REAL, low REAL, close REAL,
          change REAL, change_pct REAL, volume INTEGER,
          PRIMARY KEY (trade_date, security_type, symbol)
        );
        CREATE TABLE IF NOT EXISTS market_snapshots (
          observed_at TEXT NOT NULL,
          symbol TEXT NOT NULL,
          sector TEXT, listed_in TEXT,
          ldcp REAL, open REAL, high REAL, low REAL, current REAL,
          change REAL, change_pct REAL, volume INTEGER,
          PRIMARY KEY (observed_at, symbol)
        );
        CREATE INDEX IF NOT EXISTS idx_snapshots_symbol_time
          ON market_snapshots(symbol, observed_at);
        """)


def upsert_bars(path: str | Path, rows: list[dict]) -> int:
    if not rows:
        return 0
    placeholders = ",".join("?" for _ in BAR_COLUMNS)
    updates = ",".join(f"{c}=excluded.{c}" for c in BAR_COLUMNS if c not in {"trade_date", "security_type", "symbol"})
    sql = f"INSERT INTO daily_bars ({','.join(BAR_COLUMNS)}) VALUES ({placeholders}) ON CONFLICT(trade_date,security_type,symbol) DO UPDATE SET {updates}"
    with sqlite3.connect(path) as conn:
        conn.executemany(sql, [[row.get(c) for c in BAR_COLUMNS] for row in rows])
    return len(rows)


def insert_snapshots(path: str | Path, rows: list[dict], observed_at: str) -> int:
    if not rows:
        return 0
    placeholders = ",".join("?" for _ in SNAPSHOT_COLUMNS)
    sql = f"INSERT OR REPLACE INTO market_snapshots ({','.join(SNAPSHOT_COLUMNS)}) VALUES ({placeholders})"
    prepared = [{**row, "observed_at": observed_at} for row in rows]
    with sqlite3.connect(path) as conn:
        conn.executemany(sql, [[row.get(c) for c in SNAPSHOT_COLUMNS] for row in prepared])
    return len(rows)
