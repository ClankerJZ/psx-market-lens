"""Offline, self-contained HTML dashboard rendered from the scraper's SQLite database.

Stdlib only: reads the snapshot/bar tables with sqlite3 and emits a single HTML
file with inline CSS, JS, and SVG so it can be opened without a server.
"""
from __future__ import annotations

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
        if "daily_bars" in tables:
            bars_date = conn.execute("SELECT MAX(trade_date) FROM daily_bars").fetchone()[0]
            if bars_date is not None:
                data["bars_date"] = bars_date
                data["bars_symbols"] = {row[0] for row in conn.execute(
                    "SELECT DISTINCT symbol FROM daily_bars WHERE trade_date = ?", (bars_date,))}
    return data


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


def render_dashboard(data: dict) -> str:
    rows = data["rows"]
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>PSX Market Dashboard</title>
<style>{_CSS}</style>
</head>
<body>
<main>
<header class="page">
  <h1>PSX Market Dashboard</h1>
  <p>Offline view of the permissioned PSX Data Portal proof-of-concept database.</p>
</header>
{_freshness_banner(data)}
{_kpi_cards(data)}
{_leaderboards(rows)}
{_sector_summary(rows)}
{_trend_section(data["polls"])}
{_market_table(rows)}
{_data_quality(data)}
<footer>Generated {_esc(data["generated_at"])} · self-contained file, no external assets.</footer>
</main>
<script>{_JS}</script>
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
