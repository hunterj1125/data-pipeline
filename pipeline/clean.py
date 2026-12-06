"""Cleaning / standardisation.

Every transformation writes to the audit log: file, row, column, before, after,
and the rule that fired. Nothing about the data changes silently - that audit
trail is the difference between a script and a service a business can trust.

Order of operations:
1. Normalise column names (trim, lower, spaces -> underscores)
2. Trim whitespace in every text cell
3. Apply per-column case rules
4. Parse dates from common formats into ISO YYYY-MM-DD
5. Coerce numeric columns (bad values become blank -> validation rejects them)
6. Drop exact duplicate rows
7. Drop duplicates on `unique` columns (first occurrence wins)
"""

from __future__ import annotations

import pandas as pd

from .audit import AuditLog
from .config import ColumnRule

DATE_FORMATS = ("%Y-%m-%d", "%m/%d/%Y", "%d/%m/%Y", "%m-%d-%Y", "%Y/%m/%d", "%b %d, %Y", "%B %d, %Y")


def _norm_col(name: str) -> str:
    return "_".join(str(name).strip().lower().split())


def clean(df: pd.DataFrame, rules: list[ColumnRule], audit: AuditLog,
          source_file: str) -> pd.DataFrame:
    df = df.copy()
    rule_by_name = {r.name: r for r in rules}

    # 1. Column names
    renamed = {}
    for col in df.columns:
        new = _norm_col(col)
        if new != col:
            renamed[col] = new
            audit.record(file=source_file, row="-", column=str(col),
                         before=col, after=new, rule="normalise column name")
    df = df.rename(columns=renamed)

    # Keep a stable 1-based row number matching the raw file for audit/issues.
    df.index = range(1, len(df) + 1)

    for rule in rules:
        if rule.name not in df.columns:
            continue
        col = rule.name
        series = df[col]

        # 2. Trim (text-like columns arrive as strings)
        if rule.type in ("string", "email"):
            for idx, value in series.items():
                if isinstance(value, str) and value != value.strip():
                    audit.record(file=source_file, row=int(idx), column=col,
                                 before=value, after=value.strip(), rule="trim whitespace")
                    df.at[idx, col] = value.strip()
            series = df[col]

        # 3. Case rules
        if rule.case in ("lower", "upper", "title"):
            fn = {"lower": str.lower, "upper": str.upper, "title": str.title}[rule.case]
            for idx, value in series.items():
                if isinstance(value, str) and value and fn(value) != value:
                    audit.record(file=source_file, row=int(idx), column=col,
                                 before=value, after=fn(value), rule=f"case -> {rule.case}")
                    df.at[idx, col] = fn(value)
            series = df[col]

        # 4. Dates -> ISO
        if rule.type == "date":
            for idx, value in series.items():
                if value is None or (isinstance(value, float) and pd.isna(value)) or str(value).strip() == "":
                    continue
                parsed = pd.to_datetime(value, format="mixed", errors="coerce") \
                    if not isinstance(value, pd.Timestamp) else value
                if pd.isna(parsed):
                    audit.record(file=source_file, row=int(idx), column=col,
                                 before=value, after="", rule="unparseable date -> blank")
                    df.at[idx, col] = ""
                else:
                    iso = parsed.strftime("%Y-%m-%d")
                    if iso != str(value):
                        audit.record(file=source_file, row=int(idx), column=col,
                                     before=value, after=iso, rule="date -> ISO format")
                    df.at[idx, col] = iso
            series = df[col]

        # 5. Numerics -> typed (bad values to blank, validation decides their fate)
        if rule.type in ("int", "float"):
            numeric = pd.to_numeric(series, errors="coerce")
            for idx, (raw, num) in enumerate(zip(series, numeric), start=1):
                if pd.isna(num) and str(raw).strip() not in ("", "nan", "None"):
                    audit.record(file=source_file, row=int(idx), column=col,
                                 before=raw, after="", rule="non-numeric value -> blank")
            df[col] = numeric.astype("Int64") if rule.type == "int" else numeric

    # 6. Exact duplicate rows
    before_count = len(df)
    dup_mask = df.duplicated(keep="first")
    for idx in df.index[dup_mask]:
        audit.record_event(file=source_file, event="row dropped",
                           detail=f"row {int(idx)}: exact duplicate of an earlier row")
    df = df[~dup_mask]
    if len(df) < before_count:
        audit.record_event(file=source_file, event="duplicates removed",
                           detail=f"{before_count - len(df)} exact duplicate row(s)")

    # 7. Duplicates on unique columns
    for rule in rules:
        if rule.unique and rule.name in df.columns:
            dup_mask = df.duplicated(subset=[rule.name], keep="first")
            for idx in df.index[dup_mask]:
                audit.record_event(
                    file=source_file, event="row dropped",
                    detail=f"row {int(idx)}: duplicate {rule.name}={df.at[idx, rule.name]}")
            df = df[~dup_mask]

    return df
