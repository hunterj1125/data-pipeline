"""Audit trail + run logging.

Two records are kept for every run:
1. A human-readable run log (logs/pipeline.log, rotating) - what happened, when.
2. A machine-readable audit log (logs/audit.jsonl) - one JSON line per change
   made to the data, so any cleaned value can be traced back to the raw value,
   the row it came from, and the rule that changed it.
"""

from __future__ import annotations

import json
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
from datetime import datetime, timezone


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def setup_logging(log_dir: Path) -> logging.Logger:
    log_dir.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("pipeline")
    logger.setLevel(logging.INFO)
    if not logger.handlers:  # avoid duplicate handlers on re-import / tests
        fmt = logging.Formatter("%(asctime)s | %(levelname)-7s | %(message)s")
        file_handler = RotatingFileHandler(
            log_dir / "pipeline.log", maxBytes=1_000_000, backupCount=5, encoding="utf-8"
        )
        file_handler.setFormatter(fmt)
        console = logging.StreamHandler()
        console.setFormatter(fmt)
        logger.addHandler(file_handler)
        logger.addHandler(console)
    return logger


class AuditLog:
    """Append-only JSON-lines record of every change made to the data."""

    def __init__(self, log_dir: Path):
        self.path = log_dir / "audit.jsonl"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.entries_written = 0

    def record(self, *, file: str, row: int | str, column: str,
               before, after, rule: str) -> None:
        entry = {
            "ts": utc_now_iso(),
            "file": file,
            "row": row,
            "column": column,
            "before": None if before is None else str(before),
            "after": None if after is None else str(after),
            "rule": rule,
        }
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry) + "\n")
        self.entries_written += 1

    def record_event(self, *, file: str, event: str, detail: str) -> None:
        """Non cell-change events worth keeping: rows dropped, files rejected..."""
        self.record(file=file, row="-", column="-", before=event, after=detail, rule="event")
