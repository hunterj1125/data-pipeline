"""End-to-end and unit tests.

Run from the project root:  python -m pytest tests/ -q

The end-to-end test uses the real config.toml and the real messy sample
file, in a temporary directory, and checks the full lifecycle: cleaned
output, rejected rows with reasons, audit trail, archiving, and the
duplicate-file protection on a second run.
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

import pandas as pd
import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from pipeline.config import load_settings          # noqa: E402
from pipeline.orchestrator import run_once          # noqa: E402


@pytest.fixture()
def workspace(tmp_path: Path) -> Path:
    shutil.copy(PROJECT_ROOT / "config.toml", tmp_path / "config.toml")
    settings = load_settings(tmp_path / "config.toml")  # creates the data dirs
    shutil.copy(PROJECT_ROOT / "samples" / "customers_messy.csv",
                settings.inbox_dir / "customers_messy.csv")
    return tmp_path


def _only_file(folder: Path, pattern: str) -> Path:
    matches = list(folder.glob(pattern))
    assert len(matches) == 1, f"expected exactly one {pattern} in {folder}, got {matches}"
    return matches[0]


def test_end_to_end(workspace: Path):
    settings = load_settings(workspace / "config.toml")
    exit_code = run_once(settings)
    assert exit_code == 0

    # 13 raw rows -> 2 exact duplicates dropped, 5 rows rejected, 6 clean rows out
    cleaned = pd.read_csv(_only_file(settings.processed_dir, "*_clean_*.csv"), dtype=str)
    assert len(cleaned) == 6
    assert cleaned.loc[cleaned["customer_id"] == "1", "email"].iloc[0] == "john.smith@example.com"
    assert cleaned.loc[cleaned["customer_id"] == "1", "signup_date"].iloc[0] == "2026-03-04"
    assert cleaned.loc[cleaned["customer_id"] == "3", "state"].iloc[0] == "NY"

    rejected = pd.read_csv(_only_file(settings.quarantine_dir, "*_rejected_*.csv"), dtype=str)
    assert len(rejected) == 5
    reasons = " ".join(rejected["rejection_reasons"].astype(str))
    assert "invalid email format" in reasons
    assert "missing required value" in reasons
    assert "not in allowed list" in reasons
    assert "below minimum" in reasons

    # Original archived, inbox empty, audit trail written
    assert list(settings.archive_dir.glob("customers_messy_*.csv"))
    assert not list(settings.inbox_dir.glob("*.csv"))
    audit = (workspace / "logs" / "audit.jsonl").read_text(encoding="utf-8")
    assert "john.smith@example.com" in audit  # a change was traced, not silent


def test_duplicate_file_is_skipped(workspace: Path):
    settings = load_settings(workspace / "config.toml")
    assert run_once(settings) == 0
    # Drop the exact same file in again - it must not be processed twice.
    shutil.copy(PROJECT_ROOT / "samples" / "customers_messy.csv",
                settings.inbox_dir / "customers_messy.csv")
    assert run_once(settings) == 0
    assert len(list(settings.processed_dir.glob("*_clean_*.csv"))) == 1


def test_missing_required_column_quarantines_file(workspace: Path):
    settings = load_settings(workspace / "config.toml")
    bad = settings.inbox_dir / "bad.csv"
    bad.write_text("customer_id,full_name\n1,No Email Or Date\n", encoding="utf-8")
    assert run_once(settings) == 1  # failure exit code
    assert (settings.quarantine_dir / "bad.csv").exists()
