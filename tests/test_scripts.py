"""Operational scripts remain runnable without hardcoded machine paths."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SCRIPTS = REPO / "scripts"


def test_backfill_help_has_no_hardcoded_table_id():
    result = subprocess.run(
        [sys.executable, str(SCRIPTS / "backfill_month.py"), "--help"],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    assert "--table-id" in result.stdout


def test_local_export_check_runs_on_temp_db(db, settings, tmp_path):
    out = tmp_path / "exports"
    result = subprocess.run(
        [
            sys.executable,
            str(SCRIPTS / "local_export.py"),
            "--db",
            str(settings.db_path),
            "--out",
            str(out),
            "--check",
        ],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    assert (out / "health.json").exists()
    assert "飞书上限" in result.stdout


def test_scripts_have_no_absolute_developer_paths():
    for path in SCRIPTS.glob("*.py"):
        text = path.read_text(encoding="utf-8")
        assert "/opt/data" not in text, path
        assert "/Users/" not in text, path
