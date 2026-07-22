"""Build a deterministic fictional PSX-style database for offline demos.

No values in this file are scraped or intended to represent actual securities.
"""
from __future__ import annotations

import argparse
import random
from datetime import date, timedelta
from pathlib import Path

from psx_scraper.storage import init_db, insert_snapshots, upsert_bars


INSTRUMENTS = [
    ("ALFA", "Commercial Banks", 42.50, 2_400_000),
    ("BRIX", "Cement", 81.20, 1_150_000),
    ("CIRR", "Technology", 126.40, 3_600_000),
    ("DARA", "Oil & Gas", 54.80, 4_800_000),
    ("ELIO", "Power", 31.10, 2_050_000),
    ("FARO", "Fertilizer", 178.20, 940_000),
    ("GLEN", "Pharmaceuticals", 92.70, 610_000),
    ("HUMA", "Textile", 24.90, 5_500_000),
    ("IRIS", "Automobile", 215.60, 480_000),
    ("JUNO", "Food", 68.30, 1_820_000),
    ("KITE", "Engineering", 37.40, 2_760_000),
    ("LUMA", "Technology", 144.10, 4_250_000),
    ("MERA", "Commercial Banks", 58.90, 3_100_000),
    ("NEXA", "Power", 19.80, 7_200_000),
    ("ORCA", "Oil & Gas", 73.50, 1_330_000),
    ("PINE", "Food", 46.20, 870_000),
    ("QUAD", "Cement", 105.80, 760_000),
    ("RAYA", "Pharmaceuticals", 132.60, 520_000),
]

POLL_TIMES = [
    "2026-07-22T05:30:00Z",
    "2026-07-22T06:00:00Z",
    "2026-07-22T06:30:00Z",
]

HISTORY_END = date(2026, 7, 21)
HISTORY_WEEKDAYS = 261  # ≈ one calendar year of weekday trading history


def _history_dates(end: date = HISTORY_END, count: int = HISTORY_WEEKDAYS) -> list[date]:
    days: list[date] = []
    current = end
    while len(days) < count:
        if current.weekday() < 5:
            days.append(current)
        current -= timedelta(days=1)
    return list(reversed(days))


def _history_bars() -> list[dict]:
    """Deterministic fictional daily bars: a seeded, mean-reverting walk per symbol."""
    dates = _history_dates()
    bars: list[dict] = []
    for symbol, _sector, base, base_volume in INSTRUMENTS:
        rng = random.Random(f"fictional-{symbol}")
        close = round(base * (0.82 + 0.08 * rng.random()), 2)
        for day in dates:
            ldcp = close
            drift = (base - close) * 0.01
            open_price = round(close * (1 + rng.uniform(-0.008, 0.008)), 2)
            close = round(max(1.0, close + drift + close * rng.uniform(-0.02, 0.02)), 2)
            high = round(max(open_price, close) * (1 + rng.uniform(0.0, 0.012)), 2)
            low = round(min(open_price, close) * (1 - rng.uniform(0.0, 0.012)), 2)
            change = round(close - ldcp, 2)
            bars.append({
                "trade_date": day.isoformat(),
                "security_type": "equity",
                "symbol": symbol,
                "ldcp": ldcp,
                "open": open_price,
                "high": high,
                "low": low,
                "close": close,
                "change": change,
                "change_pct": round(change / ldcp * 100, 2),
                "volume": int(base_volume * (0.55 + 0.9 * rng.random())),
            })
    return bars


def _snapshot_rows(poll_index: int) -> list[dict]:
    rows = []
    for index, (symbol, sector, base, base_volume) in enumerate(INSTRUMENTS):
        direction = 1 if index % 3 != 0 else -1
        movement = direction * (0.0025 * (index % 5 + 1) + 0.0015 * poll_index)
        current = round(base * (1 + movement), 2)
        open_price = round(base * (1 - direction * 0.0015), 2)
        high = round(max(base, open_price, current) * 1.006, 2)
        low = round(min(base, open_price, current) * 0.994, 2)
        change = round(current - base, 2)
        rows.append(
            {
                "symbol": symbol,
                "sector": sector,
                "listed_in": "DEMO-100",
                "ldcp": base,
                "open": open_price,
                "high": high,
                "low": low,
                "current": current,
                "change": change,
                "change_pct": round(change / base * 100, 2),
                "volume": base_volume + poll_index * (85_000 + index * 7_500),
            }
        )
    return rows


def build_sample_database(db_path: Path, *, overwrite: bool = False) -> Path:
    if db_path.exists() and not overwrite:
        raise FileExistsError(f"refusing to overwrite existing database: {db_path}")
    if db_path.exists():
        db_path.unlink()
    init_db(db_path)
    for poll_index, observed_at in enumerate(POLL_TIMES):
        insert_snapshots(db_path, _snapshot_rows(poll_index), observed_at)

    upsert_bars(db_path, _history_bars())
    return db_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Create fictional data for the PSX Market Lens demo")
    parser.add_argument("--db", default="sample.db", help="Output SQLite database")
    parser.add_argument("--force", action="store_true", help="Explicitly replace an existing output database")
    args = parser.parse_args()
    db_path = Path(args.db)
    if db_path.exists() and not args.force:
        parser.error(f"refusing to overwrite {db_path}; choose another path or pass --force")
    path = build_sample_database(db_path, overwrite=args.force)
    print(f"wrote {len(INSTRUMENTS)} fictional symbols across {len(POLL_TIMES)} polls "
          f"and {HISTORY_WEEKDAYS} weekday history bars each to {path}")


if __name__ == "__main__":
    main()
