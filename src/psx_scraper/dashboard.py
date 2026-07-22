"""Offline, self-contained HTML dashboard rendered from the scraper's SQLite database.

Stdlib only: reads the snapshot/bar tables with sqlite3 and emits a single HTML
file with inline CSS, JS, and SVG so it can be opened without a server.
"""
from __future__ import annotations

import json
import math
import sqlite3
from datetime import datetime, timezone
from html import escape
from pathlib import Path

POSITIVE = "#0a7a4b"
NEGATIVE = "#b3261e"


def _fmt_num(value, digits: int = 2) -> str:
    return "—" if value is None else f"{value:,.{digits}f}"


def _fmt_int(value) -> str:
    return "—" if value is None else f"{int(value):,}"


def _fmt_signed(value) -> str:
    return "—" if value is None else f"{value:+,.2f}"


def _fmt_pct(value) -> str:
    return "—" if value is None else f"{value:+.2f}%"


def _sign_class(value) -> str:
    if value is None:
        return ""
    return "up" if value > 0 else "down" if value < 0 else "flat"


def _esc(value) -> str:
    return "—" if value in (None, "") else escape(str(value), quote=True)


def load_dashboard_data(db_path: str | Path) -> dict:
    """Query everything the dashboard needs; tolerate empty or table-less databases."""
    db_path = Path(db_path)
    if not db_path.is_file():
        raise FileNotFoundError(f"PSX database not found: {db_path}")
    data = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
        "polls": [],
        "rows": [],
        "latest_observed_at": None,
        "bars_date": None,
        "bars_symbols": set(),
        "history": {},
        "history_symbols": [],
        "history_first_date": None,
        "history_last_date": None,
    }
    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "market_snapshots" in tables:
            data["polls"] = [dict(row) for row in conn.execute("""
                SELECT observed_at,
                       COUNT(*) AS row_count,
                       SUM(CASE WHEN change > 0 THEN 1 ELSE 0 END) AS advancers,
                       SUM(CASE WHEN change < 0 THEN 1 ELSE 0 END) AS decliners,
                       SUM(CASE WHEN change = 0 THEN 1 ELSE 0 END) AS unchanged,
                       SUM(volume) AS total_volume
                FROM market_snapshots GROUP BY observed_at ORDER BY observed_at
            """)]
            if data["polls"]:
                data["latest_observed_at"] = data["polls"][-1]["observed_at"]
                data["rows"] = [dict(row) for row in conn.execute(
                    "SELECT * FROM market_snapshots WHERE observed_at = ? ORDER BY symbol",
                    (data["latest_observed_at"],))]
        # PSX labels monthly futures contracts (HBL-JUL, OGDC-AUG, …) as broad
        # equity, so `security_type = 'equity'` alone still admits futures. The
        # latest market-watch poll lists exactly the current stock universe, so
        # when snapshots exist that universe decides which daily-bar symbols are
        # stocks; without snapshots, fall back to dropping hyphenated contract
        # names so an offline/history-only database stays useful.
        universe = {row["symbol"] for row in data["rows"] if row["symbol"]} or None
        if "daily_bars" in tables:
            # The explorer is a stock-history view: only equities qualify, so debt,
            # futures, and other security types never masquerade as stock history.
            per_symbol: dict[str, dict[str, dict]] = {}
            for row in conn.execute("""
                SELECT trade_date, symbol, open, high, low, close, change, change_pct, volume
                FROM daily_bars WHERE security_type = 'equity'
                ORDER BY trade_date, symbol
            """):
                bar = dict(row)
                if universe is not None:
                    if bar["symbol"] not in universe:
                        continue
                elif "-" in bar["symbol"]:
                    continue
                for key in ("open", "high", "low", "close", "change", "change_pct", "volume"):
                    value = bar[key]
                    if isinstance(value, float) and not math.isfinite(value):
                        bar[key] = None
                per_symbol.setdefault(bar["symbol"], {})[bar["trade_date"]] = bar
            for symbol in sorted(per_symbol):
                bars = [per_symbol[symbol][d] for d in sorted(per_symbol[symbol])]
                data["history"][symbol] = bars
                data["history_symbols"].append({
                    "symbol": symbol,
                    "first_date": bars[0]["trade_date"],
                    "last_date": bars[-1]["trade_date"],
                    "bar_count": len(bars),
                })
            if data["history_symbols"]:
                data["history_first_date"] = min(s["first_date"] for s in data["history_symbols"])
                data["history_last_date"] = max(s["last_date"] for s in data["history_symbols"])
                data["bars_date"] = data["history_last_date"]
                data["bars_symbols"] = {
                    symbol for symbol, by_date in per_symbol.items()
                    if data["bars_date"] in by_date}
    return data


def _history_json(data: dict) -> str:
    """Serialize daily_bars history as embedded JSON safe in every HTML script-data
    parser state: each literal `<` becomes the equivalent \\u003c escape, and
    non-finite floats are rejected outright (loading already nulls them)."""
    payload = {
        "symbols": data["history_symbols"],
        "series": {
            symbol: [[bar["trade_date"], bar["open"], bar["high"], bar["low"],
                      bar["close"], bar["change"], bar["change_pct"], bar["volume"]]
                     for bar in bars]
            for symbol, bars in data["history"].items()
        },
    }
    return json.dumps(payload, separators=(",", ":"), allow_nan=False).replace("<", "\\u003c")


def _history_explorer(data: dict) -> str:
    symbols = data["history_symbols"]
    options = "".join(
        f'<option value="{escape(entry["symbol"], quote=True)}">{escape(entry["symbol"])}</option>'
        for entry in symbols)
    if symbols:
        coverage = (f'{_esc(data["history_first_date"])} → {_esc(data["history_last_date"])} · '
                    f'{len(symbols)} symbol(s)')
        empty_hidden = " hidden"
        first_symbol = _esc(symbols[0]["symbol"])
    else:
        coverage = "no historical dates collected yet"
        empty_hidden = ""
        first_symbol = "—"
    ranges = "".join(
        f'<button type="button" class="hx-range{" active" if label == "ALL" else ""}" '
        f'data-range="{label}" aria-pressed="{"true" if label == "ALL" else "false"}">{label}</button>'
        for label in ("1M", "3M", "6M", "1Y", "ALL"))
    stats = "".join(
        f'<div class="hx-stat"><div class="hx-label">{label}</div>'
        f'<div class="hx-value" id="{stat_id}">—</div></div>'
        for label, stat_id in [
            ("Close", "explorer-close"), ("Change", "explorer-change"),
            ("Change %", "explorer-change-pct"), ("Open", "explorer-open"),
            ("High", "explorer-high"), ("Low", "explorer-low"),
            ("Volume", "explorer-volume"),
        ])
    return f"""
<section id="history-explorer" aria-label="Stock history explorer">
  <div class="hx-head">
    <h2>Stock History Explorer</h2>
    <span class="hx-badge">Official daily OHLCV</span>
  </div>
  <p class="hx-meta">Source: official PSX daily OHLCV bars (<code>daily_bars</code>) ·
    {coverage} · dashboard generated {_esc(data["generated_at"])}</p>
  <div class="hx-controls">
    <input id="explorer-search" type="search" placeholder="Search symbol…"
           aria-label="Search symbols">
    <select id="explorer-symbol" aria-label="Select symbol">{options}</select>
    <div class="hx-ranges" role="group" aria-label="Date range">{ranges}</div>
  </div>
  <div class="hx-selected">
    <h3 id="explorer-heading">{first_symbol}</h3>
    <span class="hx-meta" id="explorer-range-label"></span>
  </div>
  <div class="hx-stats">{stats}</div>
  <p id="explorer-empty" class="hx-empty"{empty_hidden}>No historical daily bars in the
    database yet — run the <code>historical</code>, <code>backfill</code>, or
    <code>year</code> command to collect official history.</p>
  <div class="hx-charts">
    <svg id="price-chart" viewBox="0 0 960 340" role="img"
         aria-label="Closing price history chart">
      <title>Closing price history</title>
    </svg>
    <svg id="volume-chart" viewBox="0 0 960 120" role="img"
         aria-label="Daily traded volume chart">
      <title>Daily traded volume</title>
    </svg>
    <div id="explorer-tooltip" hidden></div>
  </div>
  <script id="history-data" type="application/json">{_history_json(data)}</script>
</section>"""


def _freshness_banner(data: dict) -> str:
    if data["latest_observed_at"] is None:
        detail = ("No snapshot data captured yet — run the <code>snapshot</code> or "
                  "<code>demo</code> command to populate this dashboard.")
    else:
        detail = (f"Latest poll: <strong>{_esc(data['latest_observed_at'])}</strong> · "
                  f"{len(data['polls'])} poll(s) captured · dashboard generated "
                  f"{_esc(data['generated_at'])}")
    return f"""
<div id="freshness-banner" role="status">
  <span class="banner-badge">Polled snapshot</span>
  <div>
    <strong>Polled snapshot data — not tick data.</strong>
    Figures reflect the market-watch page as of the most recent poll, not a live trade feed.
    <div class="banner-detail">{detail}</div>
  </div>
</div>"""


def _kpi_cards(data: dict) -> str:
    rows = data["rows"]
    latest = data["polls"][-1] if data["polls"] else {}
    volume = latest.get("total_volume")
    cards = [
        ("Symbols", _fmt_int(len(rows)) if rows else "0", "in latest poll", ""),
        ("Advancers", _fmt_int(latest.get("advancers")), "change &gt; 0", "up"),
        ("Decliners", _fmt_int(latest.get("decliners")), "change &lt; 0", "down"),
        ("Unchanged", _fmt_int(latest.get("unchanged")), "change = 0", ""),
        ("Total volume", _fmt_int(volume), "shares, latest poll", ""),
        ("Polls captured", _fmt_int(len(data["polls"])), "snapshots in database", ""),
    ]
    cells = "".join(
        f'<div class="kpi"><div class="kpi-label">{label}</div>'
        f'<div class="kpi-value {cls}">{value}</div>'
        f'<div class="kpi-sub">{sub}</div></div>'
        for label, value, sub, cls in cards)
    return f'<section id="kpi-cards" class="kpi-grid" aria-label="Key figures">{cells}</section>'


def _leaderboard(section_id: str, title: str, rows: list[dict], value_col: str) -> str:
    if not rows:
        body = '<p class="empty">No qualifying symbols in the latest poll.</p>'
    else:
        lines = []
        for row in rows:
            metric = (_fmt_int(row["volume"]) if value_col == "volume"
                      else _fmt_pct(row["change_pct"]))
            lines.append(
                f'<tr><td class="sym">{_esc(row["symbol"])}</td>'
                f'<td class="num">{_fmt_num(row["current"])}</td>'
                f'<td class="num {_sign_class(row["change_pct"])}">{metric}</td></tr>')
        metric_head = "Volume" if value_col == "volume" else "Change %"
        body = (f'<table><thead><tr><th>Symbol</th><th class="num">Current</th>'
                f'<th class="num">{metric_head}</th></tr></thead>'
                f'<tbody>{"".join(lines)}</tbody></table>')
    return f'<section id="{section_id}" class="board"><h2>{title}</h2>{body}</section>'


def _leaderboards(rows: list[dict]) -> str:
    gainers = sorted((r for r in rows if (r["change_pct"] or 0) > 0),
                     key=lambda r: r["change_pct"], reverse=True)[:5]
    losers = sorted((r for r in rows if (r["change_pct"] or 0) < 0),
                    key=lambda r: r["change_pct"])[:5]
    active = sorted((r for r in rows if r["volume"] is not None),
                    key=lambda r: r["volume"], reverse=True)[:5]
    return ('<div class="board-row">'
            + _leaderboard("gainers", "Top gainers", gainers, "change_pct")
            + _leaderboard("losers", "Top losers", losers, "change_pct")
            + _leaderboard("most-active", "Most active", active, "volume")
            + "</div>")


def _sector_summary(rows: list[dict]) -> str:
    sectors: dict[str, dict] = {}
    for row in rows:
        bucket = sectors.setdefault(row["sector"] or "Unclassified", {
            "count": 0, "advancers": 0, "decliners": 0, "volume": 0, "pct": [], "has_volume": False})
        bucket["count"] += 1
        if row["change"] is not None:
            bucket["advancers"] += row["change"] > 0
            bucket["decliners"] += row["change"] < 0
        if row["volume"] is not None:
            bucket["volume"] += row["volume"]
            bucket["has_volume"] = True
        if row["change_pct"] is not None:
            bucket["pct"].append(row["change_pct"])
    if not sectors:
        body = '<p class="empty">No sector data in the latest poll.</p>'
    else:
        lines = []
        for name in sorted(sectors):
            bucket = sectors[name]
            avg = sum(bucket["pct"]) / len(bucket["pct"]) if bucket["pct"] else None
            volume = bucket["volume"] if bucket["has_volume"] else None
            lines.append(
                f'<tr><td>{_esc(name)}</td><td class="num">{bucket["count"]}</td>'
                f'<td class="num up">{bucket["advancers"]}</td>'
                f'<td class="num down">{bucket["decliners"]}</td>'
                f'<td class="num {_sign_class(avg)}">{_fmt_pct(avg)}</td>'
                f'<td class="num">{_fmt_int(volume)}</td></tr>')
        body = ('<table><thead><tr><th>Sector</th><th class="num">Symbols</th>'
                '<th class="num">Adv</th><th class="num">Dec</th>'
                '<th class="num">Avg change %</th><th class="num">Volume</th></tr></thead>'
                f'<tbody>{"".join(lines)}</tbody></table>')
    return f'<section id="sector-summary"><h2>Sector summary</h2>{body}</section>'


def _range_svg(low, high, current) -> str:
    if low is None or high is None or current is None or high < low:
        return '<span class="muted">—</span>'
    span = high - low
    position = 0.5 if span == 0 else min(max((current - low) / span, 0.0), 1.0)
    x = 6 + position * 108
    label = f"Current {_fmt_num(current)} within day range {_fmt_num(low)}–{_fmt_num(high)}"
    return (f'<svg class="range-visual" width="120" height="14" viewBox="0 0 120 14" '
            f'role="img" aria-label="{escape(label, quote=True)}">'
            f'<title>{escape(label)}</title>'
            '<line x1="6" y1="7" x2="114" y2="7" class="range-track"/>'
            f'<circle cx="{x:.1f}" cy="7" r="3.5" class="range-dot"/></svg>')


def _market_table(rows: list[dict]) -> str:
    if not rows:
        return ('<section id="market-table"><h2>Full market</h2>'
                '<p class="empty">No snapshot rows to display.</p></section>')
    headers = [("Symbol", "text"), ("Sector", "text"), ("Listed in", "text"),
               ("LDCP", "num"), ("Open", "num"), ("High", "num"), ("Low", "num"),
               ("Current", "num"), ("Change", "num"), ("Change %", "num"),
               ("Volume", "num"), ("Day range", "")]
    head = "".join(
        f'<th data-type="{kind}" class="{"num" if kind == "num" else ""}" '
        f'tabindex="0" role="button" aria-sort="none" '
        f'title="Click or press Enter to sort">{name}</th>'
        if kind else f"<th>{name}</th>"
        for name, kind in headers)
    lines = []
    for row in rows:
        def num_cell(value, rendered, extra_class=""):
            sort = "" if value is None else f"{value}"
            return f'<td class="num {extra_class}" data-sort="{sort}">{rendered}</td>'

        lines.append(
            "<tr>"
            f'<td class="sym" data-sort="{_esc(row["symbol"])}">{_esc(row["symbol"])}</td>'
            f'<td data-sort="{_esc(row["sector"])}">{_esc(row["sector"])}</td>'
            f'<td data-sort="{_esc(row["listed_in"])}">{_esc(row["listed_in"])}</td>'
            + num_cell(row["ldcp"], _fmt_num(row["ldcp"]))
            + num_cell(row["open"], _fmt_num(row["open"]))
            + num_cell(row["high"], _fmt_num(row["high"]))
            + num_cell(row["low"], _fmt_num(row["low"]))
            + num_cell(row["current"], _fmt_num(row["current"]))
            + num_cell(row["change"], _fmt_signed(row["change"]), _sign_class(row["change"]))
            + num_cell(row["change_pct"], _fmt_pct(row["change_pct"]), _sign_class(row["change_pct"]))
            + num_cell(row["volume"], _fmt_int(row["volume"]))
            + f'<td class="range-cell">{_range_svg(row["low"], row["high"], row["current"])}</td>'
            "</tr>")
    return f"""
<section id="market-table">
  <div class="table-header">
    <h2>Full market <span class="muted">({len(rows)} symbols)</span></h2>
    <input id="market-search" type="search" placeholder="Filter by symbol or sector…"
           aria-label="Filter market table">
  </div>
  <div class="table-scroll">
    <table id="market-grid">
      <thead><tr>{head}</tr></thead>
      <tbody>{"".join(lines)}</tbody>
    </table>
  </div>
</section>"""


def _trend_section(polls: list[dict]) -> str:
    if len(polls) < 2:
        return ('<section id="trend"><h2>Poll-over-poll trend</h2>'
                '<p class="empty">Trend needs multiple polls; only a single poll '
                '(or none) has been captured so far.</p></section>')
    width, height, pad = 640, 170, 28
    max_value = max(1, max(max(p["advancers"] or 0, p["decliners"] or 0) for p in polls))
    step = (width - 2 * pad) / (len(polls) - 1)

    def series(key, color):
        points = " ".join(
            f"{pad + i * step:.1f},{height - pad - ((p[key] or 0) / max_value) * (height - 2 * pad):.1f}"
            for i, p in enumerate(polls))
        dots = "".join(
            f'<circle cx="{pad + i * step:.1f}" '
            f'cy="{height - pad - ((p[key] or 0) / max_value) * (height - 2 * pad):.1f}" '
            f'r="3" fill="{color}"/>'
            for i, p in enumerate(polls))
        return f'<polyline points="{points}" fill="none" stroke="{color}" stroke-width="2"/>{dots}'

    poll_rows = "".join(
        f'<tr><td>{_esc(p["observed_at"])}</td><td class="num">{_fmt_int(p["row_count"])}</td>'
        f'<td class="num up">{_fmt_int(p["advancers"])}</td>'
        f'<td class="num down">{_fmt_int(p["decliners"])}</td>'
        f'<td class="num">{_fmt_int(p["total_volume"])}</td></tr>'
        for p in polls)
    return f"""
<section id="trend">
  <h2>Poll-over-poll trend</h2>
  <svg id="trend-chart" viewBox="0 0 {width} {height}" role="img"
       aria-label="Advancers and decliners across {len(polls)} polls">
    <title>Advancers and decliners across {len(polls)} captured polls</title>
    <line x1="{pad}" y1="{height - pad}" x2="{width - pad}" y2="{height - pad}" class="axis"/>
    <line x1="{pad}" y1="{pad}" x2="{pad}" y2="{height - pad}" class="axis"/>
    <text x="{pad}" y="{pad - 10}" class="chart-caption">breadth per poll (max {max_value})</text>
    {series("advancers", POSITIVE)}
    {series("decliners", NEGATIVE)}
  </svg>
  <div class="legend">
    <span><span class="swatch" style="background:{POSITIVE}"></span>Advancers</span>
    <span><span class="swatch" style="background:{NEGATIVE}"></span>Decliners</span>
  </div>
  <table><thead><tr><th>Poll (UTC)</th><th class="num">Rows</th><th class="num">Adv</th>
    <th class="num">Dec</th><th class="num">Volume</th></tr></thead>
    <tbody>{poll_rows}</tbody></table>
</section>"""


def _data_quality(data: dict) -> str:
    rows = data["rows"]
    checks = [
        ("Rows in latest poll", _fmt_int(len(rows))),
        ("Distinct polls captured", _fmt_int(len(data["polls"]))),
        ("Rows missing symbol", _fmt_int(sum(1 for r in rows if not r["symbol"]))),
        ("Rows missing current price", _fmt_int(sum(1 for r in rows if r["current"] is None))),
        ("Rows missing volume", _fmt_int(sum(1 for r in rows if r["volume"] is None))),
        ("Rows missing sector", _fmt_int(sum(1 for r in rows if not r["sector"]))),
        ("High < low violations", _fmt_int(sum(
            1 for r in rows
            if r["high"] is not None and r["low"] is not None and r["high"] < r["low"]))),
        ("Current outside day range", _fmt_int(sum(
            1 for r in rows
            if None not in (r["current"], r["low"], r["high"])
            and not (r["low"] <= r["current"] <= r["high"])))),
    ]
    check_rows = "".join(
        f'<tr><td>{label}</td><td class="num">{value}</td></tr>' for label, value in checks)

    if data["bars_date"] is None:
        reconciliation = ('<p class="empty">No official daily bars in the database yet — '
                          'run the <code>historical</code> command to enable reconciliation.</p>')
    else:
        snapshot_symbols = {r["symbol"] for r in rows if r["symbol"]}
        bars_symbols = data["bars_symbols"]
        recon_rows = "".join(
            f'<tr><td>{label}</td><td class="num">{value}</td></tr>' for label, value in [
                ("Latest daily-bar trade date", _esc(data["bars_date"])),
                ("Symbols in daily bars", _fmt_int(len(bars_symbols))),
                ("Symbols in both sources", _fmt_int(len(snapshot_symbols & bars_symbols))),
                ("Snapshot-only symbols", _fmt_int(len(snapshot_symbols - bars_symbols))),
                ("Daily-bar-only symbols", _fmt_int(len(bars_symbols - snapshot_symbols))),
            ])
        reconciliation = f"<table><tbody>{recon_rows}</tbody></table>"
    return f"""
<section id="data-quality">
  <h2>Data quality &amp; reconciliation</h2>
  <div class="board-row">
    <div class="board"><h3>Snapshot checks</h3>
      <table><tbody>{check_rows}</tbody></table></div>
    <div class="board"><h3>Reconciliation vs. official daily bars</h3>
      {reconciliation}</div>
  </div>
</section>"""


_CSS = """
:root {
  --bg: #f4f6f8; --card: #ffffff; --ink: #1c2733; --muted: #5f6b7a;
  --line: #dde3ea; --accent: #1d4f91; --up: #0a7a4b; --down: #b3261e;
  --banner-bg: #fdf3d7; --banner-edge: #b98a00;
}
* { box-sizing: border-box; }
body {
  margin: 0; background: var(--bg); color: var(--ink);
  font: 15px/1.5 -apple-system, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
}
main { max-width: 1180px; margin: 0 auto; padding: 24px 20px 60px; }
header.page h1 { margin: 0 0 4px; font-size: 26px; letter-spacing: -0.02em; }
header.page p { margin: 0 0 18px; color: var(--muted); }
#freshness-banner {
  display: flex; gap: 14px; align-items: flex-start;
  background: var(--banner-bg); border: 1px solid var(--banner-edge);
  border-left: 6px solid var(--banner-edge); border-radius: 10px;
  padding: 14px 18px; margin-bottom: 22px;
}
.banner-badge {
  flex: none; margin-top: 2px; background: var(--banner-edge); color: #fff;
  font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.06em;
  padding: 3px 9px; border-radius: 999px;
}
.banner-detail { color: #6b5410; font-size: 13px; margin-top: 4px; }
section { background: var(--card); border: 1px solid var(--line); border-radius: 12px;
  padding: 18px 20px; margin-bottom: 22px; }
section h2 { margin: 0 0 12px; font-size: 17px; }
section h3 { margin: 0 0 10px; font-size: 14px; color: var(--muted);
  text-transform: uppercase; letter-spacing: 0.05em; }
.kpi-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(160px, 1fr));
  gap: 14px; background: none; border: none; padding: 0; }
.kpi { background: var(--card); border: 1px solid var(--line); border-radius: 12px;
  padding: 14px 16px; }
.kpi-label { font-size: 12px; color: var(--muted); text-transform: uppercase;
  letter-spacing: 0.05em; }
.kpi-value { font-size: 26px; font-weight: 650; font-variant-numeric: tabular-nums; }
.kpi-sub { font-size: 12px; color: var(--muted); }
.board-row { display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr));
  gap: 14px; }
.board-row > section, .board-row > .board { margin-bottom: 0; }
.board { background: var(--card); border: 1px solid var(--line); border-radius: 12px;
  padding: 16px 18px; }
table { width: 100%; border-collapse: collapse; font-variant-numeric: tabular-nums; }
th, td { padding: 7px 10px; border-bottom: 1px solid var(--line); text-align: left;
  font-size: 14px; white-space: nowrap; }
th { color: var(--muted); font-size: 12px; text-transform: uppercase;
  letter-spacing: 0.04em; position: sticky; top: 0; background: var(--card); }
th.num, td.num { text-align: right; }
th[data-type] { cursor: pointer; user-select: none; }
th.sorted-asc::after { content: " ▲"; font-size: 10px; }
th.sorted-desc::after { content: " ▼"; font-size: 10px; }
td.sym { font-weight: 650; }
.up { color: var(--up); }
.down { color: var(--down); }
.flat, .muted { color: var(--muted); }
.empty { color: var(--muted); font-style: italic; margin: 6px 0; }
.table-header { display: flex; justify-content: space-between; align-items: center;
  gap: 16px; flex-wrap: wrap; margin-bottom: 10px; }
.table-header h2 { margin: 0; }
#market-search { border: 1px solid var(--line); border-radius: 8px; padding: 8px 12px;
  font-size: 14px; min-width: 260px; }
#market-search:focus { outline: 2px solid var(--accent); outline-offset: 1px; }
.table-scroll { max-height: 560px; overflow: auto; border: 1px solid var(--line);
  border-radius: 8px; }
.range-track { stroke: var(--line); stroke-width: 3; stroke-linecap: round; }
.range-dot { fill: var(--accent); }
#trend-chart { width: 100%; height: auto; margin-bottom: 8px; }
#trend-chart .axis { stroke: var(--line); stroke-width: 1; }
.chart-caption { font-size: 11px; fill: var(--muted); }
.legend { display: flex; gap: 18px; font-size: 13px; color: var(--muted);
  margin-bottom: 12px; }
.swatch { display: inline-block; width: 10px; height: 10px; border-radius: 2px;
  margin-right: 6px; }
footer { color: var(--muted); font-size: 12px; text-align: center; }
code { background: rgba(0,0,0,0.06); padding: 1px 5px; border-radius: 4px; }
.overview-title { margin: 34px 0 14px; font-size: 20px; }
#history-explorer { background: #0c1424; border-color: #22314f; color: #e7edf7; }
#history-explorer h2, #history-explorer h3 { color: #f2f6fc; }
#history-explorer code { background: rgba(255,255,255,0.12); }
.hx-head { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
.hx-head h2 { margin: 0; font-size: 20px; letter-spacing: -0.01em; }
.hx-badge { background: #1d4f91; color: #dce9fb; font-size: 11px; font-weight: 700;
  text-transform: uppercase; letter-spacing: 0.06em; padding: 3px 10px; border-radius: 999px; }
.hx-meta { color: #8fa2c0; font-size: 13px; margin: 6px 0 14px; }
.hx-controls { display: flex; gap: 10px; flex-wrap: wrap; align-items: center;
  margin-bottom: 14px; }
#explorer-search, #explorer-symbol {
  background: #101b31; color: #e7edf7; border: 1px solid #2c3d5f; border-radius: 8px;
  padding: 8px 12px; font-size: 14px; min-width: 150px; max-width: 100%;
}
#explorer-search:focus, #explorer-symbol:focus { outline: 2px solid #4f8ef7;
  outline-offset: 1px; }
.hx-ranges { display: flex; gap: 6px; flex-wrap: wrap; margin-left: auto; }
.hx-range { background: #101b31; color: #b9c7de; border: 1px solid #2c3d5f;
  border-radius: 8px; padding: 6px 12px; font-size: 13px; font-weight: 600;
  cursor: pointer; }
.hx-range.active { background: #1d4f91; border-color: #4f8ef7; color: #fff; }
.hx-selected { display: flex; align-items: baseline; gap: 14px; flex-wrap: wrap; }
.hx-selected h3 { margin: 0; font-size: 24px; letter-spacing: 0.02em;
  text-transform: none; }
.hx-selected .hx-meta { margin: 0; }
.hx-stats { display: grid; grid-template-columns: repeat(auto-fit, minmax(110px, 1fr));
  gap: 10px; margin: 12px 0 16px; }
.hx-stat { background: #101b31; border: 1px solid #22314f; border-radius: 10px;
  padding: 10px 12px; min-width: 0; }
.hx-label { font-size: 11px; color: #8fa2c0; text-transform: uppercase;
  letter-spacing: 0.05em; }
.hx-value { font-size: 18px; font-weight: 650; font-variant-numeric: tabular-nums;
  color: #e7edf7; overflow: hidden; text-overflow: ellipsis; }
.hx-value.up { color: #34d399; }
.hx-value.down { color: #f87171; }
.hx-empty { color: #8fa2c0; font-style: italic; }
.hx-charts { position: relative; }
#price-chart, #volume-chart { width: 100%; height: auto; display: block; }
#volume-chart { margin-top: 2px; }
.hx-grid { stroke: rgba(255,255,255,0.08); stroke-width: 1; }
.hx-grid-v { stroke: rgba(255,255,255,0.05); }
.hx-tick { font-size: 11px; fill: #8fa2c0; }
.hx-chart-note { font-size: 14px; fill: #8fa2c0; font-style: italic; }
.hx-line { fill: none; stroke: #4f8ef7; stroke-width: 2; stroke-linejoin: round; }
.hx-area { fill: rgba(79,142,247,0.16); stroke: none; }
.hx-dot { fill: #4f8ef7; }
.hx-crosshair { stroke: rgba(255,255,255,0.35); stroke-width: 1; stroke-dasharray: 3 3; }
.hx-vol { fill: rgba(143,162,192,0.55); }
.hx-vol.up { fill: rgba(52,211,153,0.65); }
.hx-vol.down { fill: rgba(248,113,113,0.6); }
#explorer-tooltip {
  position: absolute; z-index: 5; background: #16223a; border: 1px solid #2c3d5f;
  border-radius: 8px; padding: 8px 10px; font-size: 12px; color: #e7edf7;
  pointer-events: none; min-width: 130px; box-shadow: 0 6px 18px rgba(0,0,0,0.4);
}
#explorer-tooltip strong { display: block; margin-bottom: 4px; color: #b9c7de; }
"""

_JS = """
document.addEventListener('DOMContentLoaded', function () {
  var table = document.getElementById('market-grid');
  if (!table) return;
  var tbody = table.tBodies[0];
  var search = document.getElementById('market-search');
  if (search) {
    search.addEventListener('input', function () {
      var query = search.value.trim().toLowerCase();
      Array.prototype.forEach.call(tbody.rows, function (row) {
        row.style.display =
          row.textContent.toLowerCase().indexOf(query) === -1 ? 'none' : '';
      });
    });
  }
  Array.prototype.forEach.call(table.tHead.rows[0].cells, function (th, index) {
    if (!th.dataset.type) return;
    th.addEventListener('click', function () {
      var ascending = th.dataset.dir !== 'asc';
      Array.prototype.forEach.call(table.tHead.rows[0].cells, function (cell) {
        delete cell.dataset.dir;
        cell.classList.remove('sorted-asc', 'sorted-desc');
        if (cell.hasAttribute('aria-sort')) cell.setAttribute('aria-sort', 'none');
      });
      th.dataset.dir = ascending ? 'asc' : 'desc';
      th.classList.add(ascending ? 'sorted-asc' : 'sorted-desc');
      th.setAttribute('aria-sort', ascending ? 'ascending' : 'descending');
      var numeric = th.dataset.type === 'num';
      var rows = Array.prototype.slice.call(tbody.rows);
      rows.sort(function (a, b) {
        var av = a.cells[index].getAttribute('data-sort') || '';
        var bv = b.cells[index].getAttribute('data-sort') || '';
        var result;
        if (numeric) {
          var an = av === '' ? -Infinity : parseFloat(av);
          var bn = bv === '' ? -Infinity : parseFloat(bv);
          result = an - bn;
        } else {
          result = av.localeCompare(bv);
        }
        return ascending ? result : -result;
      });
      rows.forEach(function (row) { tbody.appendChild(row); });
    });
    th.addEventListener('keydown', function (event) {
      if (event.key === 'Enter' || event.key === ' ') {
        event.preventDefault();
        th.click();
      }
    });
  });
});
"""


_EXPLORER_JS = """
(function () {
  var tag = document.getElementById('history-data');
  var priceSvg = document.getElementById('price-chart');
  var volumeSvg = document.getElementById('volume-chart');
  if (!tag || !priceSvg || !volumeSvg) return;
  var HISTORY;
  try { HISTORY = JSON.parse(tag.textContent || '{}'); } catch (error) { HISTORY = {}; }
  var series = HISTORY.series || {};
  var symbols = (HISTORY.symbols || []).map(function (s) { return s.symbol; });
  var select = document.getElementById('explorer-symbol');
  var search = document.getElementById('explorer-search');
  var heading = document.getElementById('explorer-heading');
  var rangeLabel = document.getElementById('explorer-range-label');
  var emptyBox = document.getElementById('explorer-empty');
  var tooltip = document.getElementById('explorer-tooltip');
  var buttons = Array.prototype.slice.call(document.querySelectorAll('.hx-range'));
  var stats = {
    close: document.getElementById('explorer-close'),
    change: document.getElementById('explorer-change'),
    changePct: document.getElementById('explorer-change-pct'),
    open: document.getElementById('explorer-open'),
    high: document.getElementById('explorer-high'),
    low: document.getElementById('explorer-low'),
    volume: document.getElementById('explorer-volume')
  };
  var SVG = 'http://www.w3.org/2000/svg';
  var RANGE_DAYS = { '1M': 31, '3M': 92, '6M': 183, '1Y': 366 };
  var PRICE = { w: 960, h: 340, top: 20, right: 18, bottom: 30, left: 66 };
  var VOL = { w: 960, h: 120, top: 10, right: 18, bottom: 26, left: 66 };
  var state = { symbol: symbols[0] || null, range: 'ALL' };
  var hover = null;

  function el(parent, name, attrs, text) {
    var node = document.createElementNS(SVG, name);
    for (var key in attrs) node.setAttribute(key, attrs[key]);
    if (text !== undefined) node.textContent = text;
    parent.appendChild(node);
    return node;
  }
  function fmt(value, digits) {
    if (value === null || value === undefined || isNaN(value)) return '\\u2014';
    return Number(value).toLocaleString('en-US', {
      minimumFractionDigits: digits, maximumFractionDigits: digits });
  }
  function fmtSigned(value, digits, suffix) {
    if (value === null || value === undefined || isNaN(value)) return '\\u2014';
    return (value >= 0 ? '+' : '\\u2212') + fmt(Math.abs(value), digits) + (suffix || '');
  }
  function fmtInt(value) {
    if (value === null || value === undefined || isNaN(value)) return '\\u2014';
    return Number(value).toLocaleString('en-US');
  }
  function abbr(value) {
    if (value >= 1e9) return (value / 1e9).toFixed(1) + 'B';
    if (value >= 1e6) return (value / 1e6).toFixed(1) + 'M';
    if (value >= 1e3) return (value / 1e3).toFixed(1) + 'K';
    return String(Math.round(value));
  }
  function signClass(value) {
    if (value === null || value === undefined || isNaN(value)) return '';
    return value > 0 ? 'up' : value < 0 ? 'down' : '';
  }
  function setStat(node, text, cls) {
    node.textContent = text;
    node.className = 'hx-value' + (cls ? ' ' + cls : '');
  }
  function visibleBars() {
    var bars = state.symbol ? (series[state.symbol] || []) : [];
    if (!bars.length || state.range === 'ALL') return bars;
    var cutoff = new Date(bars[bars.length - 1][0] + 'T00:00:00Z');
    cutoff.setUTCDate(cutoff.getUTCDate() - RANGE_DAYS[state.range]);
    var cutoffIso = cutoff.toISOString().slice(0, 10);
    return bars.filter(function (bar) { return bar[0] >= cutoffIso; });
  }
  function xAt(area, index, count) {
    var plot = area.w - area.left - area.right;
    return count <= 1 ? area.left + plot / 2 : area.left + index * plot / (count - 1);
  }
  function clearSvg(svg, title) {
    while (svg.firstChild) svg.removeChild(svg.firstChild);
    el(svg, 'title', {}, title);
    svg.setAttribute('aria-label', title);
  }

  function renderPrice(bars) {
    hover = null;
    clearSvg(priceSvg, 'Closing price history for ' + (state.symbol || 'no symbol'));
    var points = [];
    bars.forEach(function (bar, index) {
      if (bar[4] !== null && bar[4] !== undefined) points.push({ i: index, close: bar[4] });
    });
    if (!points.length) {
      el(priceSvg, 'text', { x: PRICE.w / 2, y: PRICE.h / 2, 'class': 'hx-chart-note',
        'text-anchor': 'middle' }, 'No closing prices in this range');
      return;
    }
    var min = Infinity, max = -Infinity;
    points.forEach(function (p) {
      min = Math.min(min, p.close); max = Math.max(max, p.close);
    });
    if (min === max) {
      var bump = Math.max(1, Math.abs(min) * 0.05);
      min -= bump; max += bump;
    }
    var pad = (max - min) * 0.06;
    min -= pad; max += pad;
    var baseY = PRICE.h - PRICE.bottom;
    var plotH = baseY - PRICE.top;
    function y(value) { return PRICE.top + (max - value) / (max - min) * plotH; }
    for (var t = 0; t < 5; t++) {
      var value = max - t * (max - min) / 4;
      var gy = y(value);
      el(priceSvg, 'line', { x1: PRICE.left, y1: gy, x2: PRICE.w - PRICE.right, y2: gy,
        'class': 'hx-grid' });
      el(priceSvg, 'text', { x: PRICE.left - 8, y: gy + 4, 'class': 'hx-tick',
        'text-anchor': 'end' }, fmt(value, 2));
    }
    var labelEvery = Math.max(1, Math.ceil(bars.length / 6));
    bars.forEach(function (bar, index) {
      if (index % labelEvery !== 0 && index !== bars.length - 1) return;
      var gx = xAt(PRICE, index, bars.length);
      el(priceSvg, 'line', { x1: gx, y1: PRICE.top, x2: gx, y2: baseY,
        'class': 'hx-grid hx-grid-v' });
      el(priceSvg, 'text', { x: gx, y: PRICE.h - 8, 'class': 'hx-tick',
        'text-anchor': index === bars.length - 1 ? 'end' : 'middle' }, bar[0]);
    });
    var line = '';
    points.forEach(function (p, j) {
      line += (j ? 'L' : 'M') + xAt(PRICE, p.i, bars.length).toFixed(1) + ',' +
              y(p.close).toFixed(1);
    });
    var first = points[0], last = points[points.length - 1];
    var area = line +
      'L' + xAt(PRICE, last.i, bars.length).toFixed(1) + ',' + baseY +
      'L' + xAt(PRICE, first.i, bars.length).toFixed(1) + ',' + baseY + 'Z';
    el(priceSvg, 'path', { d: area, 'class': 'hx-area' });
    el(priceSvg, 'path', { d: line, 'class': 'hx-line' });
    if (points.length === 1) {
      el(priceSvg, 'circle', { cx: xAt(PRICE, first.i, bars.length),
        cy: y(first.close), r: 4, 'class': 'hx-dot' });
    }
    hover = {
      bars: bars,
      y: y,
      line: el(priceSvg, 'line', { x1: 0, y1: PRICE.top, x2: 0, y2: baseY,
        'class': 'hx-crosshair', visibility: 'hidden' }),
      dot: el(priceSvg, 'circle', { r: 4, 'class': 'hx-dot', visibility: 'hidden' })
    };
    var overlay = el(priceSvg, 'rect', { x: PRICE.left, y: PRICE.top,
      width: PRICE.w - PRICE.left - PRICE.right, height: plotH, fill: 'transparent' });
    overlay.addEventListener('mousemove', onHover);
    overlay.addEventListener('mouseleave', hideHover);
  }

  function onHover(event) {
    if (!hover || !hover.bars.length) return;
    var rect = priceSvg.getBoundingClientRect();
    var mx = (event.clientX - rect.left) * PRICE.w / rect.width;
    var count = hover.bars.length;
    var plot = PRICE.w - PRICE.left - PRICE.right;
    var index = count <= 1 ? 0 : Math.round((mx - PRICE.left) / plot * (count - 1));
    index = Math.max(0, Math.min(count - 1, index));
    var bar = hover.bars[index];
    var gx = xAt(PRICE, index, count);
    hover.line.setAttribute('x1', gx);
    hover.line.setAttribute('x2', gx);
    hover.line.setAttribute('visibility', 'visible');
    if (bar[4] !== null && bar[4] !== undefined) {
      hover.dot.setAttribute('cx', gx);
      hover.dot.setAttribute('cy', hover.y(bar[4]));
      hover.dot.setAttribute('visibility', 'visible');
    } else {
      hover.dot.setAttribute('visibility', 'hidden');
    }
    tooltip.textContent = '';
    var head = document.createElement('strong');
    head.textContent = bar[0];
    tooltip.appendChild(head);
    [['Open', fmt(bar[1], 2)], ['High', fmt(bar[2], 2)], ['Low', fmt(bar[3], 2)],
     ['Close', fmt(bar[4], 2)], ['Volume', fmtInt(bar[7])]].forEach(function (pair) {
      var row = document.createElement('div');
      row.textContent = pair[0] + ': ' + pair[1];
      tooltip.appendChild(row);
    });
    tooltip.hidden = false;
    var wrap = tooltip.parentNode.getBoundingClientRect();
    var left = event.clientX - wrap.left + 14;
    if (left > wrap.width - 160) left -= 185;
    tooltip.style.left = Math.max(0, left) + 'px';
    tooltip.style.top = (event.clientY - wrap.top + 12) + 'px';
  }
  function hideHover() {
    if (hover) {
      hover.line.setAttribute('visibility', 'hidden');
      hover.dot.setAttribute('visibility', 'hidden');
    }
    tooltip.hidden = true;
  }

  function renderVolume(bars) {
    clearSvg(volumeSvg, 'Daily traded volume for ' + (state.symbol || 'no symbol'));
    var baseY = VOL.h - VOL.bottom;
    el(volumeSvg, 'line', { x1: VOL.left, y1: baseY, x2: VOL.w - VOL.right, y2: baseY,
      'class': 'hx-grid' });
    var hasVolume = false, vmax = 0;
    bars.forEach(function (bar) {
      if (bar[7] !== null && bar[7] !== undefined) {
        hasVolume = true;
        vmax = Math.max(vmax, bar[7]);
      }
    });
    if (!hasVolume) {
      el(volumeSvg, 'text', { x: VOL.w / 2, y: VOL.h / 2, 'class': 'hx-chart-note',
        'text-anchor': 'middle' }, 'No volume data in this range');
      return;
    }
    el(volumeSvg, 'text', { x: VOL.left - 8, y: VOL.top + 8, 'class': 'hx-tick',
      'text-anchor': 'end' }, abbr(vmax));
    var plotH = baseY - VOL.top;
    var plotW = VOL.w - VOL.left - VOL.right;
    var slot = bars.length > 1 ? plotW / (bars.length - 1) : plotW;
    var barW = Math.max(1, Math.min(14, slot * 0.7));
    var prevClose = null;
    bars.forEach(function (bar, index) {
      var cls = 'hx-vol';
      if (bar[4] !== null && prevClose !== null) {
        cls += bar[4] >= prevClose ? ' up' : ' down';
      }
      if (bar[4] !== null && bar[4] !== undefined) prevClose = bar[4];
      if (bar[7] === null || bar[7] === undefined) return;
      var height = vmax ? Math.max(1, bar[7] / vmax * plotH) : 1;
      var gx = xAt(VOL, index, bars.length);
      el(volumeSvg, 'rect', { x: (gx - barW / 2).toFixed(1),
        y: (baseY - height).toFixed(1), width: barW.toFixed(1),
        height: height.toFixed(1), 'class': cls });
    });
  }

  function renderStats(bars) {
    var last = bars.length ? bars[bars.length - 1] : null;
    var prev = bars.length > 1 ? bars[bars.length - 2] : null;
    var change = last ? last[5] : null;
    var pct = last ? last[6] : null;
    if (last && change === null && last[4] !== null && prev && prev[4] !== null) {
      change = last[4] - prev[4];
      pct = prev[4] ? change / prev[4] * 100 : null;
    }
    setStat(stats.close, last ? fmt(last[4], 2) : '\\u2014', signClass(change));
    setStat(stats.change, last ? fmtSigned(change, 2) : '\\u2014', signClass(change));
    setStat(stats.changePct, last ? fmtSigned(pct, 2, '%') : '\\u2014', signClass(pct));
    setStat(stats.open, last ? fmt(last[1], 2) : '\\u2014');
    setStat(stats.high, last ? fmt(last[2], 2) : '\\u2014');
    setStat(stats.low, last ? fmt(last[3], 2) : '\\u2014');
    setStat(stats.volume, last ? fmtInt(last[7]) : '\\u2014');
    if (bars.length) {
      rangeLabel.textContent = bars[0][0] + ' \\u2192 ' + bars[bars.length - 1][0] +
        ' \\u00b7 ' + bars.length + ' trading day(s) \\u00b7 latest official bar ' +
        bars[bars.length - 1][0];
    } else {
      rangeLabel.textContent = state.symbol ? 'No bars in the selected range' : '';
    }
  }

  function render() {
    hideHover();
    if (!symbols.length) {
      renderStats([]);
      renderPrice([]);
      renderVolume([]);
      return;
    }
    emptyBox.hidden = true;
    heading.textContent = state.symbol;
    var bars = visibleBars();
    renderStats(bars);
    renderPrice(bars);
    renderVolume(bars);
  }

  select.addEventListener('change', function () {
    state.symbol = select.value;
    render();
  });
  search.addEventListener('input', function () {
    var query = search.value.trim().toLowerCase();
    var match = null;
    Array.prototype.forEach.call(select.options, function (option) {
      var hit = option.value.toLowerCase().indexOf(query) !== -1;
      option.hidden = query !== '' && !hit;
      if (hit && match === null) match = option.value;
    });
    if (query && match !== null && match !== state.symbol) {
      select.value = match;
      state.symbol = match;
      render();
    }
  });
  buttons.forEach(function (button) {
    button.addEventListener('click', function () {
      buttons.forEach(function (other) {
        other.classList.remove('active');
        other.setAttribute('aria-pressed', 'false');
      });
      button.classList.add('active');
      button.setAttribute('aria-pressed', 'true');
      state.range = button.getAttribute('data-range');
      render();
    });
  });
  window.addEventListener('resize', hideHover);
  render();
})();
"""


def render_dashboard(data: dict) -> str:
    rows = data["rows"]
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>PSX Stock History Explorer</title>
<style>{_CSS}</style>
</head>
<body>
<main>
<header class="page">
  <h1>PSX Stock History Explorer</h1>
  <p>Official daily OHLCV history from the permissioned PSX Data Portal proof-of-concept
     database, with the latest polled market snapshot as secondary context.</p>
</header>
{_history_explorer(data)}
<div id="market-overview">
<h2 class="overview-title">Latest Market Snapshot <span class="muted">(secondary — polled, not history)</span></h2>
{_freshness_banner(data)}
{_kpi_cards(data)}
{_leaderboards(rows)}
{_sector_summary(rows)}
{_trend_section(data["polls"])}
{_market_table(rows)}
{_data_quality(data)}
</div>
<footer>Generated {_esc(data["generated_at"])} · self-contained file, no external assets.</footer>
</main>
<script>{_JS}
{_EXPLORER_JS}</script>
</body>
</html>
"""


def generate_dashboard(db_path: str | Path, out_path: str | Path) -> Path:
    """Render the dashboard without allowing output to alias the source database."""
    database = Path(db_path)
    out = Path(out_path)

    same_resolved_path = database.resolve() == out.resolve()
    same_existing_file = database.exists() and out.exists() and database.samefile(out)
    if same_resolved_path or same_existing_file:
        raise ValueError("dashboard output must not be the input database or a filesystem alias of it")

    out.write_text(render_dashboard(load_dashboard_data(database)), encoding="utf-8")
    return out
