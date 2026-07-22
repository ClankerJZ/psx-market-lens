# PSX Market Lens

A permissioned PSX Data Portal proof of concept that **collects market snapshots and historical OHLCV, stores them in SQLite, and generates a polished offline dashboard you can open or share as one HTML file**.

> **Data semantics:** market-watch data is captured through polling. It is a timestamped snapshot—not an exchange tick feed and not a claim of real-time execution data.

## What the demo shows

- Market breadth: symbols, advancers, decliners, unchanged, volume
- Top gainers, losers, and most-active symbols
- Sector-level breadth and volume
- Searchable and sortable full-market table
- Intraday range position for every symbol
- Poll-over-poll breadth when multiple snapshots exist
- Snapshot-versus-daily-bar symbol-coverage comparison and quality checks
- A visible freshness/provenance banner on every generated dashboard

The dashboard is self-contained: **no web server, CDN, JavaScript framework, external font, or chart library is needed to view it.**

## Fastest live demo

```bash
git clone https://github.com/ClankerJZ/psx-market-lens.git
cd psx-market-lens
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
.venv/bin/psx-scraper --db psx.db demo --out dashboard.html
open dashboard.html                 # macOS
```

On Linux, use `xdg-open dashboard.html`; on Windows, double-click the file.

The `demo` command performs one approved market-watch poll, stores it, and produces the dashboard. Run it again later with the same database to add another poll and enable poll-over-poll visuals.

## Reliable offline presentation

The repository includes a deterministic **synthetic** dataset builder so the interface can be demonstrated without network access or redistributing PSX data:

```bash
.venv/bin/python examples/build_sample_db.py --db sample.db
.venv/bin/psx-scraper --db sample.db dashboard --out sample-dashboard.html
open sample-dashboard.html
```

Or use:

```bash
make sample-demo
```

All symbols and prices produced by `build_sample_db.py` are fictional.

## Confirmed collection interfaces

| Purpose | Request | Stored as |
|---|---|---|
| Instrument metadata | `GET https://dps.psx.com.pk/symbols` | Available to collection adapters |
| Current market-watch snapshot | `GET https://dps.psx.com.pk/market-watch` | Timestamped `market_snapshots` rows |
| Historical daily OHLCV | `POST https://dps.psx.com.pk/historical` with `date=YYYY-MM-DD` | Idempotent `daily_bars` rows |

Only use the collector within your written PSX authorization, including its endpoint, frequency, retention, attribution, redistribution, and commercialization terms.

## Commands

```bash
# One current market-watch snapshot
psx-scraper --db psx.db snapshot

# One historical trading date
psx-scraper --db psx.db historical 2026-07-21

# Weekday backfill with a conservative pause
psx-scraper --db psx.db backfill 2026-07-01 2026-07-21 --pause 1.0

# Build the dashboard from existing data
psx-scraper --db psx.db dashboard --out dashboard.html

# Snapshot + dashboard in one command
psx-scraper --db psx.db demo --out dashboard.html
```

Use `psx-scraper --help` or `psx-scraper <command> --help` for details.

## Architecture

```text
PSX Data Portal
      │
      ▼
client.py        Explicit HTTP routes, timeout, User-Agent
      │
      ▼
parsers.py       HTML → canonical dictionaries
      │
      ▼
service.py       Collection orchestration
      │
      ▼
storage.py       SQLite snapshots + idempotent daily bars
      │
      ▼
dashboard.py     Read database → self-contained HTML/CSS/JS/SVG
      │
      ▼
dashboard.html   Portable presentation artifact
```

The scraper, parser, storage, orchestration, and presentation layers are separate. A licensed feed can therefore replace the web adapter later without rewriting the dashboard.

## Database semantics

### `market_snapshots`

Each row is keyed by `(observed_at, symbol)`. Repeated collection preserves separate observations instead of overwriting the previous market state.

### `daily_bars`

Each row is keyed by `(trade_date, security_type, symbol)`. Re-collecting the same date updates the canonical record rather than creating duplicates.

## Development

```bash
make setup
make test
make sample-demo
```

Equivalent commands:

```bash
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
.venv/bin/pytest -q
```

The suite covers:

- Historical and market-watch parsing
- HTTP method and route contracts
- Idempotent historical persistence
- Independent snapshot persistence
- Collection orchestration
- Empty, null, hostile-string, and multi-poll dashboard states
- Self-contained output and data provenance language
- Search/sort markup, accessible chart titles, and keyboard sorting
- CLI dashboard and end-to-end demo workflows

## Safety and release boundaries

- The repository contains **no credentials**.
- Real scraped databases and generated dashboards are ignored by Git.
- The committed sample builder creates fictional data only.
- Request cadence is intentionally operator-controlled.
- The collector uses explicit timeouts and a descriptive User-Agent.
- This PoC does not bypass authentication, CAPTCHA, robots controls, or access controls.
- Public display or resale of collected market data is governed by PSX permission/licensing, not by this repository's code license.

## License

The software is released under the [MIT License](LICENSE). That license covers the code only; it does not grant rights to PSX data, branding, or third-party content.
