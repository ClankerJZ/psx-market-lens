"""Command-line interface for the permissioned PSX scraper PoC."""
from __future__ import annotations

import argparse
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from .client import PSXClient
from .dashboard import generate_dashboard
from .service import collect_historical, collect_snapshot


def _dates(start: date, end: date):
    current = start
    while current <= end:
        if current.weekday() < 5:
            yield current
        current += timedelta(days=1)


def _year_range(today: date | None = None) -> tuple[date, date]:
    """Deterministic ~365-day window ending today; `today` is injectable for tests."""
    end = today if today is not None else date.today()
    return end - timedelta(days=365), end


def build_parser():
    parser = argparse.ArgumentParser(description="Permissioned PSX Data Portal scraper PoC")
    parser.add_argument("--db", default="psx.db", help="SQLite database path")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("snapshot", help="Collect one current market-watch snapshot")
    one = sub.add_parser("historical", help="Collect official daily OHLCV for one date")
    one.add_argument("date", help="YYYY-MM-DD")
    backfill = sub.add_parser("backfill", help="Collect weekday history over a date range")
    backfill.add_argument("start", help="YYYY-MM-DD")
    backfill.add_argument("end", help="YYYY-MM-DD")
    backfill.add_argument("--pause", type=float, default=1.0, help="Seconds between requests; set to permission terms")
    dashboard = sub.add_parser(
        "dashboard",
        help="Generate an offline HTML dashboard from data already in the database",
        description="Render a self-contained HTML dashboard (inline CSS/JS/SVG, no network "
                    "access needed to view) from the snapshots and daily bars in --db.",
    )
    dashboard.add_argument("--out", default="dashboard.html",
                           help="Output HTML file path (default: %(default)s)")
    demo = sub.add_parser(
        "demo",
        help="Collect one snapshot, then generate the dashboard from it",
        description="End-to-end demo: poll one market-watch snapshot into --db using the "
                    "standard client, then render the offline HTML dashboard.",
    )
    demo.add_argument("--out", default="dashboard.html",
                      help="Output HTML file path (default: %(default)s)")
    year = sub.add_parser(
        "year",
        help="Backfill ~the previous 365 days of weekday history, then build the dashboard",
        description="Collect official daily OHLCV for approximately the previous 365 "
                    "calendar days through today (weekdays only) using the conservative "
                    "paced request loop, then fetch one current market-watch snapshot "
                    "so the dashboard knows today's stock universe, then render the "
                    "offline dashboard. This issues one permissioned request per weekday "
                    "(~260 requests, paced by --pause) plus a single unpaced "
                    "market-watch request.",
    )
    year.add_argument("--pause", type=float, default=1.0,
                      help="Seconds between requests; set to permission terms (default: %(default)s)")
    year.add_argument("--out", default="dashboard.html",
                      help="Output HTML file path (default: %(default)s)")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    db = Path(args.db)
    if args.command == "dashboard":
        out = generate_dashboard(db, Path(args.out))
        print(f"wrote dashboard for {db} to {out}")
        return
    with PSXClient() as client:
        if args.command == "snapshot":
            observed = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
            count = collect_snapshot(client, db, observed)
            print(f"stored {count} market rows at {observed} in {db}")
        elif args.command == "demo":
            observed = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
            count = collect_snapshot(client, db, observed)
            out = generate_dashboard(db, Path(args.out))
            print(f"stored {count} market rows at {observed} in {db}; wrote dashboard to {out}")
        elif args.command == "year":
            start, end = _year_range()
            total = 0
            for index, day in enumerate(_dates(start, end)):
                if index:
                    time.sleep(max(args.pause, 0))
                count = collect_historical(client, db, day.isoformat())
                total += count
                print(f"{day}: {count} rows")
            # One market-watch request so the dashboard can filter daily bars to
            # the current stock universe; a single request needs no --pause pacing.
            observed = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
            universe_count = collect_snapshot(client, db, observed)
            out = generate_dashboard(db, Path(args.out))
            print(f"upserted {total} historical rows and stored {universe_count} "
                  f"current stock-universe snapshot rows at {observed} in {db}; "
                  f"wrote dashboard to {out}")
        elif args.command == "historical":
            date.fromisoformat(args.date)
            count = collect_historical(client, db, args.date)
            print(f"upserted {count} daily bars for {args.date} in {db}")
        else:
            start, end = date.fromisoformat(args.start), date.fromisoformat(args.end)
            if end < start:
                raise SystemExit("end must be on or after start")
            total = 0
            for index, day in enumerate(_dates(start, end)):
                if index:
                    time.sleep(max(args.pause, 0))
                count = collect_historical(client, db, day.isoformat())
                total += count
                print(f"{day}: {count} rows")
            print(f"upserted {total} rows into {db}")


if __name__ == "__main__":
    main()
