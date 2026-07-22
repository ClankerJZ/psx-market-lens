"""Tests for the `year` CLI command that backfills ~365 days then builds the dashboard."""
from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

import psx_scraper.cli as cli


class FakeClient:
    def __enter__(self):
        return self

    def __exit__(self, *_):
        return None


def test_year_range_is_deterministic_with_injected_today():
    assert cli._year_range(date(2026, 7, 22)) == (date(2025, 7, 22), date(2026, 7, 22))


def test_year_range_defaults_to_today():
    start, end = cli._year_range()
    assert end == date.today()
    assert (end - start).days == 365


def _run_year(tmp_path, monkeypatch, argv_tail):
    calls, sleeps = [], []
    monkeypatch.setattr(cli, "PSXClient", FakeClient)
    monkeypatch.setattr(cli, "_year_range",
                        lambda today=None: (date(2026, 1, 5), date(2026, 1, 16)))
    monkeypatch.setattr(cli, "collect_historical",
                        lambda client, db, d: calls.append(("collect", d)) or 1)
    monkeypatch.setattr(cli, "collect_snapshot",
                        lambda client, db, observed: calls.append(("snapshot", observed)) or 491)
    monkeypatch.setattr(cli.time, "sleep", lambda s: sleeps.append(s))
    monkeypatch.setattr(cli, "generate_dashboard",
                        lambda db, out: calls.append(("dashboard", Path(out))) or Path(out))
    cli.main(["--db", str(tmp_path / "psx.db"), "year"] + argv_tail)
    return calls, sleeps


def test_year_backfills_weekdays_in_order_then_builds_dashboard(tmp_path, monkeypatch):
    out = tmp_path / "year.html"
    calls, sleeps = _run_year(tmp_path, monkeypatch, ["--out", str(out)])
    collected = [d for kind, d in calls if kind == "collect"]
    assert collected == [f"2026-01-{day:02d}" for day in (5, 6, 7, 8, 9, 12, 13, 14, 15, 16)]
    assert calls[-1] == ("dashboard", out)
    assert sleeps == [1.0] * 9  # between requests only; none after the final request


def test_year_honors_custom_pause(tmp_path, monkeypatch):
    _, sleeps = _run_year(tmp_path, monkeypatch, ["--pause", "0.25"])
    assert sleeps == [0.25] * 9


def test_year_snapshots_current_universe_after_history_before_dashboard(tmp_path, monkeypatch, capsys):
    out = tmp_path / "year.html"
    calls, sleeps = _run_year(tmp_path, monkeypatch, ["--out", str(out)])
    kinds = [kind for kind, _ in calls]
    assert kinds.count("snapshot") == 1
    assert kinds.index("snapshot") > max(i for i, k in enumerate(kinds) if k == "collect")
    assert calls[-1] == ("dashboard", out)
    # The single universe request is not paced: sleeps only between historical requests.
    assert sleeps == [1.0] * 9
    summary = capsys.readouterr().out
    assert "10" in summary  # historical rows
    assert "491" in summary  # current stock-universe snapshot rows


def test_year_help_documents_out_and_pause(capsys):
    with pytest.raises(SystemExit) as excinfo:
        cli.main(["year", "--help"])
    assert excinfo.value.code == 0
    help_text = capsys.readouterr().out
    assert "--out" in help_text
    assert "--pause" in help_text
    assert "market-watch" in help_text  # documents the trailing universe snapshot


def test_top_level_help_mentions_year():
    assert "year" in cli.build_parser().format_help()
