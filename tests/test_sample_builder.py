from __future__ import annotations

import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "examples" / "build_sample_db.py"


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
