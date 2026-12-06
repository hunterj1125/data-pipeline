"""Pipeline orchestration: the per-file lifecycle and the run modes.

Per file:
  fingerprint -> duplicate? skip
              -> load (errors = quarantine + alert)
              -> structure check (fatal = quarantine + alert)
              -> clean (fully audited)
              -> row validation (bad rows rejected with reasons, rest proceeds)
              -> write cleaned file (+ rejected-rows file if any)
              -> archive the original
              -> summary report (+ summary email)

Exit codes from a run: 0 = everything fine, 1 = at least one file failed,
2 = nothing to do (inbox empty). Schedulers (Task Scheduler / cron) can act
on these codes, and --watch mode loops the inbox scan for hands-off running.
"""

from __future__ import annotations

import logging
import shutil
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import pandas as pd

from . import clean as cleaner
from . import notify, validate
from .audit import AuditLog, setup_logging, utc_now_iso
from .config import Settings
from .ingest import Registry, fingerprint, inbox_files

log = logging.getLogger("pipeline")


@dataclass
class FileResult:
    file: str
    status: str                       # processed | skipped_duplicate | failed
    rows_in: int = 0
    rows_out: int = 0
    rows_rejected: int = 0
    changes: int = 0
    outputs: list[str] = field(default_factory=list)
    error: str = ""


def _stamp() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def process_file(path: Path, settings: Settings, audit: AuditLog,
                 registry: Registry) -> FileResult:
    result = FileResult(file=path.name, status="processed")
    file_hash = fingerprint(path)

    if settings.dedupe_files and registry.already_processed(file_hash):
        log.info("SKIP | %s | identical file already processed (sha256 match)", path.name)
        # Clear it out of the inbox so it is not re-scanned forever.
        dup_path = settings.archive_dir / f"{path.stem}_DUPLICATE_{_stamp()}{path.suffix}"
        shutil.move(str(path), str(dup_path))
        result.status = "skipped_duplicate"
        return result

    changes_before = audit.entries_written
    try:
        try:
            raw = pd.read_csv(path, dtype=str, keep_default_na=False)
        except Exception as exc:
            raise RuntimeError(f"could not parse CSV: {exc}") from exc
        result.rows_in = len(raw)

        fatal = validate.check_structure(raw, settings.columns)
        if fatal:
            raise RuntimeError("fatal structure errors: " + "; ".join(fatal))

        cleaned = cleaner.clean(raw, settings.columns, audit, path.name)

        issues = validate.check_rows(cleaned, settings.columns)
        bad_rows = validate.ValidationResult(row_issues=issues).rejected_rows()
        good = cleaned[~cleaned.index.isin(bad_rows)].copy()
        rejected = cleaned[cleaned.index.isin(bad_rows)].copy()
        result.rows_out = len(good)
        result.rows_rejected = len(rejected)

        stamp = _stamp()
        clean_path = settings.processed_dir / f"{path.stem}_clean_{stamp}.csv"
        # Columns not described in the schema pass through unchanged.
        good.to_csv(clean_path, index=False)
        result.outputs.append(clean_path.name)

        if len(rejected):
            reasons = {}
            for issue in issues:
                reasons.setdefault(issue.row, []).append(f"{issue.column}: {issue.reason}")
            rejected = rejected.copy()
            rejected["rejection_reasons"] = [
                "; ".join(reasons.get(int(idx), [])) for idx in rejected.index
            ]
            rejected_path = settings.quarantine_dir / f"{path.stem}_rejected_{stamp}.csv"
            rejected.to_csv(rejected_path, index=False)
            result.outputs.append(rejected_path.name)
            for row_no, rs in reasons.items():
                audit.record_event(file=path.name, event="row rejected",
                                   detail=f"row {row_no}: {'; '.join(rs)}")

        archive_path = settings.archive_dir / f"{path.stem}_{stamp}{path.suffix}"
        shutil.move(str(path), str(archive_path))
        registry.mark_processed(file_hash, path.name)
        result.changes = audit.entries_written - changes_before
        log.info("DONE | %s | in=%d out=%d rejected=%d changes=%d -> %s",
                 path.name, result.rows_in, result.rows_out,
                 result.rows_rejected, result.changes, ", ".join(result.outputs))
        return result

    except Exception as exc:
        result.status = "failed"
        result.error = str(exc)
        result.changes = audit.entries_written - changes_before
        quarantine_path = settings.quarantine_dir / path.name
        try:
            if path.exists():
                shutil.move(str(path), str(quarantine_path))
        except Exception:
            pass
        audit.record_event(file=path.name, event="file quarantined", detail=str(exc))
        log.error("FAILED | %s | %s (moved to quarantine)", path.name, exc)
        return result


def summarise(results: list[FileResult]) -> str:
    lines = [f"Data pipeline run - {utc_now_iso()}", "=" * 60]
    for r in results:
        lines.append(f"{r.file}: {r.status}")
        if r.status == "processed":
            lines.append(f"  rows in: {r.rows_in} | rows out: {r.rows_out} | "
                         f"rejected: {r.rows_rejected} | changes logged: {r.changes}")
            for out in r.outputs:
                lines.append(f"  output: {out}")
        elif r.status == "failed":
            lines.append(f"  error: {r.error}")
    totals = {
        "processed": sum(1 for r in results if r.status == "processed"),
        "failed": sum(1 for r in results if r.status == "failed"),
        "skipped": sum(1 for r in results if r.status == "skipped_duplicate"),
    }
    lines.append("=" * 60)
    lines.append(f"Files processed: {totals['processed']} | failed: {totals['failed']} "
                 f"| skipped duplicates: {totals['skipped']}")
    return "\n".join(lines)


def run_once(settings: Settings) -> int:
    setup_logging(settings.root / "logs")
    audit = AuditLog(settings.root / "logs")
    registry = Registry(settings.root / "logs" / "processed_registry.json")

    files = inbox_files(settings.inbox_dir, settings.file_pattern)
    if not files:
        log.info("Inbox empty - nothing to do")
        return 2

    results = [process_file(f, settings, audit, registry) for f in files]
    summary = summarise(results)
    print("\n" + summary)

    failures = [r for r in results if r.status == "failed"]
    if failures:
        for r in failures:
            notify.send_failure_alert(settings.email, r.file, r.error,
                                      log_file=settings.root / "logs" / "pipeline.log")
        return 1
    notify.send_run_summary(settings.email, summary)
    return 0


def run_watch(settings: Settings) -> None:
    setup_logging(settings.root / "logs")
    log.info("Watch mode started - scanning inbox every %ds (Ctrl+C to stop)",
             settings.watch_interval_seconds)
    try:
        while True:
            run_once(settings)
            time.sleep(settings.watch_interval_seconds)
    except KeyboardInterrupt:
        log.info("Watch mode stopped")
