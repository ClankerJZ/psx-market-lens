import sqlite3

import pytest

from psx_scraper.storage import init_db, insert_snapshots, upsert_bars


def _snapshot_row(symbol, **overrides):
    row = {
        "symbol": symbol, "sector": "Banking", "listed_in": "KSE100",
        "ldcp": 10.0, "open": 10.1, "high": 11.0, "low": 9.5,
        "current": 10.5, "change": 0.5, "change_pct": 5.0, "volume": 1000,
    }
    row.update(overrides)
    return row


def _seeded_db(tmp_path):
    db = tmp_path / "psx.db"
    init_db(db)
    rows = [
        _snapshot_row("GAINER", change_pct=9.9, change=1.0, volume=500),
        _snapshot_row("LOSER", change_pct=-7.5, change=-0.8, volume=700, sector="Cement"),
        _snapshot_row("ACTIVE", change_pct=0.5, change=0.05, volume=999999, sector="Energy"),
        _snapshot_row("FLAT", change_pct=0.0, change=0.0, volume=100),
    ]
    insert_snapshots(db, rows, "2026-07-22T06:00:00Z")
    return db


def _generate(db, tmp_path):
    from psx_scraper.dashboard import generate_dashboard

    out = tmp_path / "dashboard.html"
    generate_dashboard(db, out)
    return out.read_text(encoding="utf-8")


def test_generates_self_contained_html_file(tmp_path):
    html = _generate(_seeded_db(tmp_path), tmp_path)
    assert html.lstrip().lower().startswith("<!doctype html")
    assert "<style>" in html and "<script>" in html and "<svg" in html
    for external in ("<script src", "<link rel=\"stylesheet\"", "https://cdn", "@import url", "url(http"):
        assert external not in html


def test_freshness_banner_states_polled_snapshot_not_tick_data(tmp_path):
    html = _generate(_seeded_db(tmp_path), tmp_path)
    assert 'id="freshness-banner"' in html
    lowered = html.lower()
    assert "polled snapshot" in lowered
    assert "not tick data" in lowered
    assert "2026-07-22T06:00:00Z" in html


def test_sections_present_with_expected_content(tmp_path):
    html = _generate(_seeded_db(tmp_path), tmp_path)
    for section in ("kpi-cards", "gainers", "losers", "most-active", "sector-summary",
                    "market-table", "data-quality"):
        assert f'id="{section}"' in html, f"missing section {section}"
    gainers = html.split('id="gainers"', 1)[1].split("</section>", 1)[0]
    losers = html.split('id="losers"', 1)[1].split("</section>", 1)[0]
    active = html.split('id="most-active"', 1)[1].split("</section>", 1)[0]
    assert "GAINER" in gainers
    assert "LOSER" in losers
    assert "ACTIVE" in active and "999,999" in active
    sectors = html.split('id="sector-summary"', 1)[1].split("</section>", 1)[0]
    for sector in ("Banking", "Cement", "Energy"):
        assert sector in sectors


def test_market_table_is_searchable_sortable_with_range_visual(tmp_path):
    html = _generate(_seeded_db(tmp_path), tmp_path)
    assert 'id="market-search"' in html
    assert "data-sort" in html
    table = html.split('id="market-table"', 1)[1]
    assert 'class="range-visual"' in table


def test_sort_headers_and_svg_charts_are_accessible(tmp_path):
    html = _generate(_seeded_db(tmp_path), tmp_path)
    assert 'tabindex="0"' in html
    assert 'aria-sort="none"' in html
    assert "keydown" in html
    for svg in html.split("<svg")[1:]:
        assert "<title>" in svg.split("</svg>", 1)[0]


def test_trend_omitted_for_single_poll(tmp_path):
    html = _generate(_seeded_db(tmp_path), tmp_path)
    assert 'id="trend-chart"' not in html
    assert "single poll" in html.lower()


def test_trend_rendered_for_multiple_polls(tmp_path):
    db = _seeded_db(tmp_path)
    insert_snapshots(db, [_snapshot_row("GAINER", current=10.7, volume=800)],
                     "2026-07-22T06:05:00Z")
    html = _generate(db, tmp_path)
    assert 'id="trend-chart"' in html
    assert "2026-07-22T06:05:00Z" in html


def test_database_strings_are_html_escaped(tmp_path):
    db = tmp_path / "psx.db"
    init_db(db)
    hostile = _snapshot_row("<script>alert(1)</script>",
                            sector='"><img src=x onerror=alert(2)>')
    insert_snapshots(db, [hostile], "2026-07-22T06:00:00Z")
    html = _generate(db, tmp_path)
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html
    assert "<img src=x onerror" not in html


def test_empty_database_renders_gracefully(tmp_path):
    db = tmp_path / "psx.db"
    init_db(db)
    html = _generate(db, tmp_path)
    assert 'id="freshness-banner"' in html
    assert "no snapshot data" in html.lower()


def test_missing_tables_render_gracefully(tmp_path):
    db = tmp_path / "bare.db"
    sqlite3.connect(db).close()
    html = _generate(db, tmp_path)
    assert "no snapshot data" in html.lower()


def test_missing_database_fails_without_creating_file(tmp_path):
    from psx_scraper.dashboard import load_dashboard_data

    missing = tmp_path / "missing.db"
    with pytest.raises(FileNotFoundError):
        load_dashboard_data(missing)
    assert not missing.exists()


def test_null_values_render_gracefully(tmp_path):
    db = tmp_path / "psx.db"
    init_db(db)
    row = _snapshot_row("NULLY", sector=None, listed_in=None, ldcp=None, open=None,
                        high=None, low=None, current=None, change=None,
                        change_pct=None, volume=None)
    insert_snapshots(db, [row], "2026-07-22T06:00:00Z")
    html = _generate(db, tmp_path)
    assert "NULLY" in html
    assert ">None<" not in html


def test_reconciliation_against_daily_bars(tmp_path):
    db = _seeded_db(tmp_path)
    upsert_bars(db, [{
        "trade_date": "2026-07-22", "security_type": "equity", "symbol": "GAINER",
        "ldcp": 10.0, "open": 10.1, "high": 11.0, "low": 9.5,
        "close": 10.9, "change": 0.9, "change_pct": 9.0, "volume": 500,
    }])
    html = _generate(db, tmp_path)
    quality = html.split('id="data-quality"', 1)[1].split("</section>", 1)[0]
    assert "2026-07-22" in quality


def test_cli_dashboard_command_writes_file(tmp_path):
    from psx_scraper.cli import main

    db = _seeded_db(tmp_path)
    out = tmp_path / "out.html"
    main(["--db", str(db), "dashboard", "--out", str(out)])
    assert out.exists()
    assert "polled snapshot" in out.read_text(encoding="utf-8").lower()


def test_cli_demo_command_snapshots_then_renders(tmp_path, monkeypatch):
    import psx_scraper.cli as cli

    class FakeClient:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return None

        def market_watch(self):
            return ("<table><thead><tr><th data-name='symbol'>SYMBOL</th>"
                    "<th data-name='close'>CURRENT</th></tr></thead>"
                    "<tbody><tr><td data-value='DEMO'>DEMO</td>"
                    "<td data-value='12.3'>12.3</td></tr></tbody></table>")

    monkeypatch.setattr(cli, "PSXClient", FakeClient)
    db = tmp_path / "demo.db"
    out = tmp_path / "demo.html"
    cli.main(["--db", str(db), "demo", "--out", str(out)])
    with sqlite3.connect(db) as conn:
        assert conn.execute("select symbol from market_snapshots").fetchone() == ("DEMO",)
    assert "DEMO" in out.read_text(encoding="utf-8")


def test_cli_help_mentions_dashboard_and_demo():
    from psx_scraper.cli import build_parser

    help_text = build_parser().format_help()
    assert "dashboard" in help_text
    assert "demo" in help_text


@pytest.mark.parametrize("command", ["dashboard", "demo"])
def test_cli_subcommand_help_documents_out(command, capsys):
    from psx_scraper.cli import main

    with pytest.raises(SystemExit) as excinfo:
        main([command, "--help"])
    assert excinfo.value.code == 0
    assert "--out" in capsys.readouterr().out


def test_dashboard_refuses_to_overwrite_input_database(tmp_path):
    from psx_scraper.dashboard import generate_dashboard

    db = _seeded_db(tmp_path)
    original = db.read_bytes()

    with pytest.raises(ValueError, match="database"):
        generate_dashboard(db, db)

    assert db.read_bytes() == original


@pytest.mark.parametrize("alias_kind", ["symlink", "hardlink"])
def test_dashboard_refuses_filesystem_alias_of_input_database(tmp_path, alias_kind):
    from psx_scraper.dashboard import generate_dashboard

    db = _seeded_db(tmp_path)
    original = db.read_bytes()
    alias = tmp_path / "dashboard.html"
    if alias_kind == "symlink":
        alias.symlink_to(db)
    else:
        alias.hardlink_to(db)

    with pytest.raises(ValueError, match="database"):
        generate_dashboard(db, alias)

    assert db.read_bytes() == original
