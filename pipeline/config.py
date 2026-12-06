"""Load and sanity-check the TOML configuration (stdlib tomllib, Python 3.11+)."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class ColumnRule:
    name: str
    type: str = "string"               # string | email | date | int | float
    required: bool = False
    unique: bool = False
    case: str = ""                     # lower | upper | title | ""
    min: float | None = None
    max: float | None = None
    allowed: list[str] = field(default_factory=list)


@dataclass
class EmailSettings:
    enabled: bool = False
    smtp_host: str = "localhost"
    smtp_port: int = 587
    use_tls: bool = True
    from_address: str = "pipeline@example.com"
    recipients: list[str] = field(default_factory=list)
    send_summary_on_success: bool = True
    alert_on_failure: bool = True


@dataclass
class Settings:
    root: Path
    inbox_dir: Path
    processed_dir: Path
    quarantine_dir: Path
    archive_dir: Path
    file_pattern: str
    dedupe_files: bool
    watch_interval_seconds: int
    columns: list[ColumnRule]
    email: EmailSettings

    @property
    def column_names(self) -> list[str]:
        return [c.name for c in self.columns]


def load_settings(config_path: Path) -> Settings:
    config_path = config_path.resolve()
    root = config_path.parent
    with config_path.open("rb") as fh:
        raw = tomllib.load(fh)

    p = raw.get("pipeline", {})

    def _dir(key: str, default: str) -> Path:
        path = root / p.get(key, default)
        path.mkdir(parents=True, exist_ok=True)
        return path

    columns = [
        ColumnRule(
            name=c["name"],
            type=c.get("type", "string"),
            required=c.get("required", False),
            unique=c.get("unique", False),
            case=c.get("case", ""),
            min=c.get("min"),
            max=c.get("max"),
            allowed=c.get("allowed", []),
        )
        for c in raw.get("schema", {}).get("columns", [])
    ]
    if not columns:
        raise ValueError("config.toml defines no [[schema.columns]] - nothing to validate against")

    e = raw.get("email", {})
    email = EmailSettings(
        enabled=e.get("enabled", False),
        smtp_host=e.get("smtp_host", "localhost"),
        smtp_port=e.get("smtp_port", 587),
        use_tls=e.get("use_tls", True),
        from_address=e.get("from_address", "pipeline@example.com"),
        recipients=e.get("recipients", []),
        send_summary_on_success=e.get("send_summary_on_success", True),
        alert_on_failure=e.get("alert_on_failure", True),
    )

    return Settings(
        root=root,
        inbox_dir=_dir("inbox_dir", "data/inbox"),
        processed_dir=_dir("processed_dir", "data/processed"),
        quarantine_dir=_dir("quarantine_dir", "data/quarantine"),
        archive_dir=_dir("archive_dir", "data/archive"),
        file_pattern=p.get("file_pattern", "*.csv"),
        dedupe_files=p.get("dedupe_files", True),
        watch_interval_seconds=p.get("watch_interval_seconds", 30),
        columns=columns,
        email=email,
    )
