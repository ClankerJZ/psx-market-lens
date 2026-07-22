import sqlite3

from psx_scraper.storage import init_db, upsert_bars, insert_snapshots


def test_historical_upsert_is_idempotent(tmp_path):
    db = tmp_path / "psx.db"
    init_db(db)
    row = {
        "trade_date": "2026-07-21", "security_type": "equity", "symbol": "ABC",
        "ldcp": 10.5, "open": 10.6, "high": 11.0, "low": 10.2,
        "close": 10.9, "change": 0.4, "change_pct": 3.81, "volume": 123456,
    }
    upsert_bars(db, [row])
    upsert_bars(db, [{**row, "close": 11.1}])
    with sqlite3.connect(db) as conn:
        result = conn.execute("select count(*), close from daily_bars").fetchone()
    assert result == (1, 11.1)


def test_market_snapshots_preserve_observation_time(tmp_path):
    db = tmp_path / "psx.db"
    init_db(db)
    row = {
        "symbol": "ABC", "sector": "0801", "listed_in": "ALLSHR",
        "ldcp": 10.5, "open": 10.6, "high": 11.0, "low": 10.2,
        "current": 10.9, "change": 0.4, "change_pct": 3.81, "volume": 123456,
    }
    insert_snapshots(db, [row], "2026-07-22T06:00:00Z")
    insert_snapshots(db, [row], "2026-07-22T06:01:00Z")
    with sqlite3.connect(db) as conn:
        result = conn.execute("select count(*), min(observed_at), max(observed_at) from market_snapshots").fetchone()
    assert result == (2, "2026-07-22T06:00:00Z", "2026-07-22T06:01:00Z")
