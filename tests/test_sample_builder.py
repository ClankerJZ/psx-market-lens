from __future__ import annotations

import sqlite3
import subprocess
import sys
from datetime import date
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "examples" / "build_sample_db.py"


def _builder():
    examples = str(ROOT / "examples")
    if examples not in sys.path:
        sys.path.insert(0, examples)
    import build_sample_db
    return build_sample_db


def test_sample_builder_refuses_to_overwrite_existing_database(tmp_path):
    db = tmp_path / "important.db"
    db.write_bytes(b"do-not-delete")

    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--db", str(db)],
        cwd=ROOT,
        text=True,
        capture_output=True,
    )

    assert result.returncode != 0
    assert db.read_bytes() == b"do-not-delete"


def test_sample_builder_force_explicitly_replaces_existing_database(tmp_path):
    db = tmp_path / "sample.db"
    db.write_bytes(b"replace-me")

    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--db", str(db), "--force"],
        cwd=ROOT,
        text=True,
        capture_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert db.read_bytes().startswith(b"SQLite format 3")


def test_sample_history_covers_a_year_of_weekdays_per_symbol(tmp_path):
    builder = _builder()
    db = builder.build_sample_database(tmp_path / "sample.db")
    with sqlite3.connect(db) as conn:
        per_symbol = conn.execute(
            "SELECT symbol, COUNT(DISTINCT trade_date) FROM daily_bars GROUP BY symbol"
        ).fetchall()
        dates = [row[0] for row in conn.execute(
            "SELECT DISTINCT trade_date FROM daily_bars ORDER BY trade_date")]
    assert len(per_symbol) == len(builder.INSTRUMENTS)
    assert all(count >= 250 for _, count in per_symbol), per_symbol
    assert all(date.fromisoformat(d).weekday() < 5 for d in dates)


def test_sample_history_is_deterministic(tmp_path):
    builder = _builder()

    def rows(path):
        builder.build_sample_database(path)
        with sqlite3.connect(path) as conn:
            return conn.execute(
                "SELECT * FROM daily_bars ORDER BY trade_date, symbol, security_type"
            ).fetchall()

    assert rows(tmp_path / "a.db") == rows(tmp_path / "b.db")
