"""Schema validation.

Two levels, deliberately separated:
- Structure errors are FATAL: a required column is missing entirely, so the
  file cannot be trusted at all. The whole file is quarantined.
- Row errors are per-row: missing required values, unparseable dates/numbers,
  values outside allowed lists or numeric bounds. Those rows are rejected
  (with reasons) while the rest of the file still processes.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

import pandas as pd

from .config import ColumnRule

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


@dataclass
class RowIssue:
    row: int          # 1-based data row number (as seen in the raw file)
    column: str
    reason: str


@dataclass
class ValidationResult:
    fatal_errors: list[str] = field(default_factory=list)
    row_issues: list[RowIssue] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.fatal_errors

    def rejected_rows(self) -> set[int]:
        return {i.row for i in self.row_issues}


def _norm_col(name: str) -> str:
    return "_".join(str(name).strip().lower().split())


def check_structure(df: pd.DataFrame, rules: list[ColumnRule]) -> list[str]:
    """Fatal-level checks, run on the raw file (column names normalised
    the same way the cleaner will normalise them, so 'Customer ID' in a
    raw file correctly matches the 'customer_id' rule)."""
    present = {_norm_col(c) for c in df.columns}
    errors = []
    for rule in rules:
        if rule.required and rule.name not in present:
            errors.append(f"required column missing from file: '{rule.name}'")
    return errors


def _is_blank(value) -> bool:
    if value is None:
        return True
    try:
        if pd.isna(value):  # covers float NaN and pandas NA (nullable dtypes)
            return True
    except (TypeError, ValueError):
        pass
    return str(value).strip() in ("", "<NA>")


def check_rows(df: pd.DataFrame, rules: list[ColumnRule]) -> list[RowIssue]:
    """Row-level checks, run AFTER cleaning/conversion on typed values.
    Expects the cleaned frame, whose index IS the 1-based raw row number
    (the cleaner sets it that way, and drops preserve it)."""
    issues: list[RowIssue] = []
    for rule in rules:
        if rule.name not in df.columns:
            continue
        series = df[rule.name]
        for idx, value in series.items():
            row_no = int(idx)
            if _is_blank(value):
                if rule.required:
                    issues.append(RowIssue(row_no, rule.name, "missing required value"))
                continue
            if rule.type == "email" and not EMAIL_RE.match(str(value)):
                issues.append(RowIssue(row_no, rule.name, f"invalid email format: '{value}'"))
            if rule.type in ("int", "float"):
                try:
                    num = float(value)
                except (TypeError, ValueError):
                    issues.append(RowIssue(row_no, rule.name, f"not a number: '{value}'"))
                    continue
                if rule.min is not None and num < rule.min:
                    issues.append(RowIssue(row_no, rule.name, f"below minimum {rule.min}: {num}"))
                if rule.max is not None and num > rule.max:
                    issues.append(RowIssue(row_no, rule.name, f"above maximum {rule.max}: {num}"))
            if rule.allowed and str(value) not in rule.allowed:
                issues.append(
                    RowIssue(row_no, rule.name,
                             f"value '{value}' not in allowed list {rule.allowed}")
                )
    return issues
