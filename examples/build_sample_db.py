"""Build a deterministic fictional PSX-style database for offline demos.

No values in this file are scraped or intended to represent actual securities.
"""
from __future__ import annotations

import argparse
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

    latest = _snapshot_rows(len(POLL_TIMES) - 1)
    bars = [
        {
            "trade_date": "2026-07-21",
            "security_type": "equity",
            "symbol": row["symbol"],
            "ldcp": row["ldcp"],
            "open": row["open"],
            "high": row["high"],
            "low": row["low"],
            "close": row["current"],
            "change": row["change"],
            "change_pct": row["change_pct"],
            "volume": row["volume"],
        }
        for row in latest
    ]
    upsert_bars(db_path, bars)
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
    print(f"wrote {len(INSTRUMENTS)} fictional symbols across {len(POLL_TIMES)} polls to {path}")


if __name__ == "__main__":
    main()
