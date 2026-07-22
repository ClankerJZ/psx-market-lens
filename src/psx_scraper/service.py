"""Collection orchestration."""
from __future__ import annotations

from pathlib import Path

from .parsers import parse_historical_html, parse_market_watch_html
from .storage import init_db, insert_snapshots, upsert_bars


def collect_historical(client, db_path: str | Path, trade_date: str) -> int:
    init_db(db_path)
    rows = parse_historical_html(client.historical(trade_date), trade_date)
    return upsert_bars(db_path, rows)


def collect_snapshot(client, db_path: str | Path, observed_at: str) -> int:
    init_db(db_path)
    rows = parse_market_watch_html(client.market_watch())
    return insert_snapshots(db_path, rows, observed_at)
