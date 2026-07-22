# PSX Market Lens

A permissioned PSX Data Portal proof of concept that **collects official daily OHLCV history and market snapshots into SQLite, and generates an offline stock-history explorer you can open or share as one HTML file**.

The primary experience is the **Stock History Explorer**: a dark, market-style view with symbol search, an interactive closing-price line/area chart, aligned volume bars, and 1M/3M/6M/1Y/ALL range controls — all rendered from canonical `daily_bars` rows. A secondary **Latest Market Snapshot** section follows with breadth, leaderboards, and the full market table.

> **Data semantics:** the history chart is built from **official daily OHLCV bars** collected per trading date. Market-watch data is captured through polling; it is a timestamped snapshot — not an exchange tick feed, not history, and not a claim of real-time execution data. Snapshots are never silently treated as historical bars.

## What the demo shows

- **Stock History Explorer (primary):** per-symbol closing-price line/area chart with volume bars, crosshair/tooltip details, gridlines and date axes, range filtering in the browser, and visible coverage/freshness/source information
- Symbol search and selection across the current market-watch stock universe with records in `daily_bars` (or a contract-filtered history-only fallback)
- Latest Close, daily Change and Change %, Open, High, Low, and Volume for the selected symbol
- Secondary snapshot section: market breadth, top gainers/losers/most-active, sector summary, searchable and sortable full-market table, poll-over-poll breadth
- Snapshot-versus-daily-bar symbol-coverage comparison and quality checks
- A visible freshness/provenance banner on the snapshot section

The dashboard is self-contained: **no web server, CDN, JavaScript framework, external font, or chart library is needed to view it.**

## Fastest live demo

```bash
git clone https://github.com/ClankerJZ/psx-market-lens.git
cd psx-market-lens
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
.venv/bin/psx-scraper --db psx.db year --out dashboard.html
open dashboard.html                 # macOS
```

On Linux, use `xdg-open dashboard.html`; on Windows, double-click the file.

The `year` command backfills approximately the previous 365 calendar days of official daily OHLCV (weekdays only), then fetches **one current market-watch snapshot** so the dashboard knows today's stock universe, and finally renders the dashboard. **That is roughly 260 permissioned historical requests, one per trading date, paced by `--pause` (default 1.0 s), plus a single market-watch request** — the lone trailing request is not paced, since pacing exists to space out the repeated historical loop. Only run it within your written PSX authorization. For a quicker look without history, `demo` performs one approved market-watch poll and renders the (snapshot-only) dashboard.

## Reliable offline presentation

The repository includes a deterministic **synthetic** dataset builder so the interface — including the full year-long history chart — can be demonstrated without network access or redistributing PSX data. It creates about one year (261 weekday dates) of fictional daily bars per symbol plus a few snapshot polls:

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

# Backfill ~the previous 365 days (weekdays only, ~260 requests), take one
# market-watch snapshot for the current stock universe, then build the dashboard
psx-scraper --db psx.db year --pause 1.0 --out dashboard.html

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

Each row is keyed by `(trade_date, security_type, symbol)`. Re-collecting the same date updates the canonical record rather than creating duplicates. These official daily OHLCV rows are the sole source for the Stock History Explorer chart.

### Stock-universe filtering in the explorer

PSX's historical pages label monthly futures contracts (for example `HBL-JUL`, `OGDC-AUG`, `AGP-APRB`) as broad *equity*, so `security_type` alone cannot separate stocks from futures. The dashboard therefore decides which daily-bar symbols count as stocks like this:

- **With snapshots (preferred):** if `market_snapshots` has rows, the symbols in the **latest** `observed_at` poll form the current stock universe — the same set of current stock symbols the official market-watch page exposes (including suspended listings it still shows). Only daily-bar symbols in that universe appear in the explorer, its dropdown, the coverage dates, and the daily-bar reconciliation. Older polls never leak stale or delisted symbols in.
- **History-only fallback:** if the database has no snapshot rows at all, the explorer stays useful offline but excludes obvious contract symbols containing a hyphen; non-hyphenated equity symbols are kept.

The `year` command captures a fresh market-watch snapshot after its historical backfill precisely so the preferred universe path applies to its dashboard.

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
- Chronological history loading, coverage reporting, and injection-safe JSON embedding
- Current-market-watch stock-universe filtering (latest poll wins) and the history-only hyphen-contract fallback
- Explorer-before-snapshot page ordering, chart/range-control hooks, and empty/one-day/null/hostile/large-history states
- Empty, null, hostile-string, and multi-poll dashboard states
- Self-contained output and data provenance language
- Search/sort markup, accessible chart titles, and keyboard sorting
- CLI dashboard, demo, and deterministic `year` backfill workflows
- Deterministic year-long fictional sample history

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
