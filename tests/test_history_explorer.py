"""Tests for the primary stock-history explorer built from canonical daily_bars."""
from __future__ import annotations

import json
import shutil
import subprocess
from datetime import date, timedelta

import pytest

from psx_scraper.dashboard import _EXPLORER_JS, _history_json, generate_dashboard, load_dashboard_data
from psx_scraper.storage import init_db, insert_snapshots, upsert_bars

NODE = shutil.which("node")


def _bar(symbol, trade_date, **overrides):
    row = {
        "trade_date": trade_date, "security_type": "equity", "symbol": symbol,
        "ldcp": 10.0, "open": 10.1, "high": 11.0, "low": 9.5, "close": 10.5,
        "change": 0.5, "change_pct": 5.0, "volume": 1000,
    }
    row.update(overrides)
    return row


def _snapshot_row(symbol):
    return {
        "symbol": symbol, "sector": "Banking", "listed_in": "KSE100",
        "ldcp": 10.0, "open": 10.1, "high": 11.0, "low": 9.5,
        "current": 10.5, "change": 0.5, "change_pct": 5.0, "volume": 1000,
    }


def _db(tmp_path, bars=(), snapshots=()):
    db = tmp_path / "psx.db"
    init_db(db)
    if bars:
        upsert_bars(db, list(bars))
    if snapshots:
        insert_snapshots(db, list(snapshots), "2026-07-22T06:00:00Z")
    return db


def _render(db, tmp_path):
    out = tmp_path / "dashboard.html"
    generate_dashboard(db, out)
    return out.read_text(encoding="utf-8")


def _payload(html):
    marker = '<script id="history-data" type="application/json">'
    assert marker in html, "embedded history JSON block missing"
    return html.split(marker, 1)[1].split("</script>", 1)[0]


def test_load_dashboard_data_returns_full_history_chronologically(tmp_path):
    db = _db(tmp_path, bars=[
        _bar("AAA", "2026-07-21", close=12.0),
        _bar("AAA", "2026-07-17", close=11.0),
        _bar("AAA", "2026-07-20", close=11.5),
        _bar("BBB", "2026-07-21", close=50.0),
    ])
    data = load_dashboard_data(db)
    assert set(data["history"]) == {"AAA", "BBB"}
    dates = [bar["trade_date"] for bar in data["history"]["AAA"]]
    assert dates == ["2026-07-17", "2026-07-20", "2026-07-21"]
    for bar in data["history"]["AAA"]:
        for key in ("open", "high", "low", "close", "volume", "change", "change_pct"):
            assert key in bar


def test_load_dashboard_data_collapses_duplicate_security_types_per_date(tmp_path):
    db = _db(tmp_path, bars=[
        _bar("AAA", "2026-07-21", security_type="bond", close=1.0),
        _bar("AAA", "2026-07-21", security_type="equity", close=2.0),
    ])
    data = load_dashboard_data(db)
    assert len(data["history"]["AAA"]) == 1


def test_load_dashboard_data_reports_coverage_and_date_range(tmp_path):
    db = _db(tmp_path, bars=[
        _bar("AAA", "2026-07-17"), _bar("AAA", "2026-07-21"),
        _bar("BBB", "2026-07-20"),
    ])
    data = load_dashboard_data(db)
    coverage = {entry["symbol"]: entry for entry in data["history_symbols"]}
    assert coverage["AAA"]["first_date"] == "2026-07-17"
    assert coverage["AAA"]["last_date"] == "2026-07-21"
    assert coverage["AAA"]["bar_count"] == 2
    assert coverage["BBB"]["bar_count"] == 1
    assert data["history_first_date"] == "2026-07-17"
    assert data["history_last_date"] == "2026-07-21"


def test_snapshots_are_never_treated_as_history(tmp_path):
    db = _db(tmp_path, snapshots=[_snapshot_row("SNAP")])
    data = load_dashboard_data(db)
    assert data["history"] == {}
    assert data["history_symbols"] == []
    assert data["history_first_date"] is None


def test_explorer_comes_before_secondary_market_snapshot_section(tmp_path):
    db = _db(tmp_path, bars=[_bar("AAA", "2026-07-21")],
             snapshots=[_snapshot_row("AAA")])
    html = _render(db, tmp_path)
    explorer = html.index('id="history-explorer"')
    overview_title = html.index("Latest Market Snapshot")
    kpis = html.index('id="kpi-cards"')
    assert explorer < overview_title < kpis


def test_explorer_embeds_all_dates_chronologically_and_symbols_selectable(tmp_path):
    db = _db(tmp_path, bars=[
        _bar("AAA", "2026-07-21", close=12.0),
        _bar("AAA", "2026-07-17", close=11.0),
        _bar("AAA", "2026-07-20", close=11.5),
        _bar("BBB", "2026-07-21", close=50.0),
        _bar("BBB", "2026-07-20", close=49.0),
    ])
    html = _render(db, tmp_path)
    payload = json.loads(_payload(html))
    aaa_dates = [row[0] for row in payload["series"]["AAA"]]
    assert aaa_dates == ["2026-07-17", "2026-07-20", "2026-07-21"]
    bbb_dates = [row[0] for row in payload["series"]["BBB"]]
    assert bbb_dates == sorted(bbb_dates)
    for symbol in ("AAA", "BBB"):
        assert f'<option value="{symbol}"' in html


def test_explorer_has_chart_hooks_range_buttons_and_stats(tmp_path):
    db = _db(tmp_path, bars=[_bar("AAA", "2026-07-21")])
    html = _render(db, tmp_path)
    for hook in ('id="price-chart"', 'id="volume-chart"', 'id="explorer-symbol"',
                 'id="explorer-search"', 'id="explorer-heading"'):
        assert hook in html, f"missing explorer hook {hook}"
    for label in ("1M", "3M", "6M", "1Y", "ALL"):
        assert f'data-range="{label}"' in html, f"missing range button {label}"
    for stat in ("explorer-close", "explorer-change", "explorer-change-pct",
                 "explorer-open", "explorer-high", "explorer-low", "explorer-volume"):
        assert f'id="{stat}"' in html, f"missing stat hook {stat}"
    explorer = html.split('id="history-explorer"', 1)[1].split("</section>", 1)[0]
    assert "daily ohlcv" in explorer.lower()
    assert "2026-07-21" in explorer


def test_history_json_is_script_injection_safe(tmp_path):
    hostile = "</script><svg onload=alert(1)>"
    db = _db(tmp_path, bars=[_bar(hostile, "2026-07-21")])
    html = _render(db, tmp_path)
    payload = _payload(html)
    assert "</script" not in payload
    assert hostile in json.loads(payload)["series"]
    assert f'<option value="{hostile}"' not in html


def test_null_ohlcv_values_serialize_as_null_and_page_renders(tmp_path):
    db = _db(tmp_path, bars=[
        _bar("NULLY", "2026-07-21", ldcp=None, open=None, high=None, low=None,
             close=None, change=None, change_pct=None, volume=None),
        _bar("NULLY", "2026-07-20"),
    ])
    html = _render(db, tmp_path)
    payload = json.loads(_payload(html))
    assert payload["series"]["NULLY"][1][1:] == [None] * 7
    assert "NULLY" in html
    assert ">None<" not in html


def test_single_day_history_renders(tmp_path):
    db = _db(tmp_path, bars=[_bar("ONED", "2026-07-21")])
    html = _render(db, tmp_path)
    payload = json.loads(_payload(html))
    assert len(payload["series"]["ONED"]) == 1
    assert 'id="explorer-empty"' in html


def test_empty_daily_bars_shows_explorer_empty_state(tmp_path):
    db = _db(tmp_path, snapshots=[_snapshot_row("SNAP")])
    html = _render(db, tmp_path)
    assert 'id="history-explorer"' in html
    assert "no historical" in html.lower()
    payload = json.loads(_payload(html))
    assert payload["series"] == {}


def test_history_json_escapes_every_literal_angle_bracket(tmp_path):
    # The hostile symbol contains hyphens, so a matching snapshot row keeps it in
    # the current stock universe and the escaping path stays fully exercised.
    hostile = "<!--<script>"
    db = _db(tmp_path, bars=[_bar(hostile, "2026-07-21")],
             snapshots=[_snapshot_row(hostile)])
    html = _render(db, tmp_path)
    payload = _payload(html)
    assert "<" not in payload
    assert "\\u003c" in payload
    decoded = json.loads(payload)
    assert hostile in decoded["series"]
    assert decoded["symbols"][0]["symbol"] == hostile


def test_equity_bar_selected_when_other_types_share_symbol_and_date(tmp_path):
    db = _db(tmp_path, bars=[
        _bar("MIX", "2026-07-21", security_type="bond", close=1.0),
        _bar("MIX", "2026-07-21", security_type="equity", close=2.0),
        _bar("MIX", "2026-07-21", security_type="future", close=3.0),
    ])
    data = load_dashboard_data(db)
    bars = data["history"]["MIX"]
    assert len(bars) == 1
    assert bars[0]["close"] == 2.0


def test_debt_only_symbols_are_excluded_from_stock_history(tmp_path):
    db = _db(tmp_path, bars=[
        _bar("EQ", "2026-07-21", security_type="equity"),
        _bar("DEBTONLY", "2026-07-21", security_type="debt", close=99.0),
    ])
    data = load_dashboard_data(db)
    assert set(data["history"]) == {"EQ"}
    assert [entry["symbol"] for entry in data["history_symbols"]] == ["EQ"]
    html = _render(db, tmp_path)
    payload = json.loads(_payload(html))
    assert set(payload["series"]) == {"EQ"}
    assert '<option value="DEBTONLY"' not in html


def test_data_quality_coverage_tracks_equity_bars_only(tmp_path):
    db = _db(tmp_path,
             bars=[
                 _bar("EQ", "2026-07-20", security_type="equity"),
                 _bar("DEBTONLY", "2026-07-21", security_type="debt"),
             ],
             snapshots=[_snapshot_row("EQ")])
    data = load_dashboard_data(db)
    assert data["bars_date"] == "2026-07-20"
    assert data["bars_symbols"] == {"EQ"}


def test_non_finite_values_sanitize_to_null_in_payload(tmp_path):
    db = _db(tmp_path, bars=[
        _bar("INFY", "2026-07-20"),
        _bar("INFY", "2026-07-21", open=float("inf"), high=float("-inf"),
             change_pct=float("inf")),
    ])
    html = _render(db, tmp_path)
    payload = _payload(html)
    assert "Infinity" not in payload
    assert "NaN" not in payload
    decoded = json.loads(payload)
    finite_bar, inf_bar = decoded["series"]["INFY"]
    assert finite_bar == ["2026-07-20", 10.1, 11.0, 9.5, 10.5, 0.5, 5.0, 1000]
    _, open_, high, low, close, change, change_pct, volume = inf_bar
    assert (open_, high, change_pct) == (None, None, None)
    assert (low, close, change, volume) == (9.5, 10.5, 0.5, 1000)


def test_latest_snapshot_universe_filters_contract_labelled_equity(tmp_path):
    db = _db(tmp_path,
             bars=[_bar("HBL", "2026-07-21"), _bar("HBL-JUL", "2026-07-21"),
                   _bar("OGDC-AUG", "2026-07-21")],
             snapshots=[_snapshot_row("HBL")])
    data = load_dashboard_data(db)
    assert set(data["history"]) == {"HBL"}
    assert [entry["symbol"] for entry in data["history_symbols"]] == ["HBL"]
    html = _render(db, tmp_path)
    payload = json.loads(_payload(html))
    assert set(payload["series"]) == {"HBL"}
    assert '<option value="HBL">' in html
    assert '<option value="HBL-JUL"' not in html
    assert '<option value="OGDC-AUG"' not in html


def test_snapshot_universe_keeps_hyphenated_symbol_market_watch_exposes(tmp_path):
    # The current market-watch universe is authoritative: a symbol it lists is a
    # stock even if the name would trip the offline hyphen heuristic.
    db = _db(tmp_path,
             bars=[_bar("ODD-NAME", "2026-07-21"), _bar("GONE-JUL", "2026-07-21")],
             snapshots=[_snapshot_row("ODD-NAME")])
    data = load_dashboard_data(db)
    assert set(data["history"]) == {"ODD-NAME"}


def test_older_snapshots_do_not_leak_stale_symbols_into_history(tmp_path):
    db = _db(tmp_path, bars=[
        _bar("CURRENT", "2026-07-21"), _bar("DELISTED", "2026-07-21"),
    ])
    insert_snapshots(db, [_snapshot_row("DELISTED")], "2026-07-21T06:00:00Z")
    insert_snapshots(db, [_snapshot_row("CURRENT")], "2026-07-22T06:00:00Z")
    data = load_dashboard_data(db)
    assert set(data["history"]) == {"CURRENT"}
    assert [entry["symbol"] for entry in data["history_symbols"]] == ["CURRENT"]
    html = _render(db, tmp_path)
    assert '<option value="DELISTED"' not in html


def test_history_only_fallback_excludes_hyphenated_contract_symbols(tmp_path):
    db = _db(tmp_path, bars=[
        _bar("OGDC", "2026-07-21"), _bar("OGDC-AUG", "2026-07-21"),
        _bar("AGP-APRB", "2026-07-20"),
    ])
    data = load_dashboard_data(db)
    assert set(data["history"]) == {"OGDC"}
    assert data["history_first_date"] == "2026-07-21"
    assert data["history_last_date"] == "2026-07-21"
    html = _render(db, tmp_path)
    payload = json.loads(_payload(html))
    assert set(payload["series"]) == {"OGDC"}
    assert '<option value="OGDC-AUG"' not in html
    assert '<option value="AGP-APRB"' not in html


def test_universe_filtering_applies_to_coverage_and_reconciliation(tmp_path):
    db = _db(tmp_path,
             bars=[
                 _bar("STOCK", "2026-07-20"),
                 _bar("STOCK-JUL", "2026-07-21"),  # later date, but not a current stock
             ],
             snapshots=[_snapshot_row("STOCK")])
    data = load_dashboard_data(db)
    assert data["history_last_date"] == "2026-07-20"
    assert data["bars_date"] == "2026-07-20"
    assert data["bars_symbols"] == {"STOCK"}


def test_history_json_rejects_non_finite_values_as_backstop():
    data = {
        "history_symbols": [{"symbol": "X", "first_date": "2026-07-21",
                             "last_date": "2026-07-21", "bar_count": 1}],
        "history": {"X": [{"trade_date": "2026-07-21", "open": float("inf"),
                           "high": 1.0, "low": 1.0, "close": 1.0,
                           "change": 0.0, "change_pct": 0.0, "volume": 1}]},
    }
    with pytest.raises(ValueError):
        _history_json(data)


_DOM_STUB = """
'use strict';
function El(tag) {
  this.tagName = tag; this.children = []; this.attrs = {};
  this.textContent = ''; this.hidden = false; this.className = ''; this.style = {};
}
El.prototype.setAttribute = function (k, v) { this.attrs[k] = String(v); };
El.prototype.getAttribute = function (k) {
  return Object.prototype.hasOwnProperty.call(this.attrs, k) ? this.attrs[k] : null; };
El.prototype.appendChild = function (c) { this.children.push(c); return c; };
El.prototype.removeChild = function (c) {
  this.children.splice(this.children.indexOf(c), 1); return c; };
El.prototype.addEventListener = function () {};
Object.defineProperty(El.prototype, 'firstChild', {
  get: function () { return this.children[0] || null; } });
var registry = {};
var document = {
  getElementById: function (id) {
    if (!registry[id]) registry[id] = new El('div');
    return registry[id];
  },
  querySelectorAll: function () { return []; },
  createElementNS: function (ns, name) { return new El(name); },
  createElement: function (name) { return new El(name); },
  addEventListener: function () {}
};
var window = { addEventListener: function () {} };
document.getElementById('history-data').textContent = __PAYLOAD__;
"""

_VOLUME_REPORT = """
var volume = registry['volume-chart'];
var rects = volume.children.filter(function (c) { return c.tagName === 'rect'; });
var notes = volume.children.filter(function (c) {
  return c.tagName === 'text' && c.attrs['class'] === 'hx-chart-note'; });
console.log(JSON.stringify({
  bars: rects.map(function (r) { return Number(r.attrs.height); }),
  notes: notes.map(function (n) { return n.textContent; })
}));
"""


def _explorer_volume_render(tmp_path, name, volumes):
    workdir = tmp_path / name
    workdir.mkdir()
    bars = [_bar("VOLT", f"2026-07-{13 + i:02d}", volume=vol)
            for i, vol in enumerate(volumes)]
    db = _db(workdir, bars=bars)
    payload = _payload(_render(db, workdir))
    script = (_DOM_STUB.replace("__PAYLOAD__", json.dumps(payload))
              + _EXPLORER_JS + _VOLUME_REPORT)
    script_path = workdir / "explorer_probe.js"
    script_path.write_text(script, encoding="utf-8")
    result = subprocess.run([NODE, str(script_path)], capture_output=True,
                            text=True, check=True)
    return json.loads(result.stdout)


@pytest.mark.skipif(NODE is None, reason="node is required to exercise the explorer JS")
def test_all_zero_volume_renders_minimal_bars_not_no_data_note(tmp_path):
    rendered = _explorer_volume_render(tmp_path, "zero", [0, 0, 0])
    assert rendered["notes"] == []
    assert len(rendered["bars"]) == 3
    assert all(height >= 1 for height in rendered["bars"])


@pytest.mark.skipif(NODE is None, reason="node is required to exercise the explorer JS")
def test_all_null_volume_still_shows_no_data_note(tmp_path):
    rendered = _explorer_volume_render(tmp_path, "null", [None, None, None])
    assert rendered["notes"] == ["No volume data in this range"]
    assert rendered["bars"] == []


def test_scales_to_hundreds_of_symbols_and_a_year_of_rows(tmp_path):
    symbols = [f"SYM{i:03d}" for i in range(250)]
    dates, day = [], date(2025, 7, 21)
    while len(dates) < 250:
        if day.weekday() < 5:
            dates.append(day.isoformat())
        day += timedelta(days=1)
    bars = [_bar(symbol, trade_date, close=10.0 + i * 0.01)
            for symbol in symbols for i, trade_date in enumerate(dates)]
    db = _db(tmp_path, bars=bars)
    data = load_dashboard_data(db)
    assert len(data["history_symbols"]) == 250
    assert all(entry["bar_count"] == 250 for entry in data["history_symbols"])
    html = _render(db, tmp_path)
    payload = json.loads(_payload(html))
    assert len(payload["series"]) == 250
    assert len(payload["series"]["SYM000"]) == 250
    for probe in ("SYM000", "SYM124", "SYM249"):
        assert f'<option value="{probe}"' in html
