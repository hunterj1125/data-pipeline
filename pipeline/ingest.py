"""Inbox scanning and duplicate-file protection.

A registry (logs/processed_registry.json) stores the SHA-256 fingerprint of
every file already processed. If the exact same file is dropped into the
inbox twice - a very common real-world accident - it is skipped instead of
double-processing the client's data.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path


def fingerprint(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()


class Registry:
    def __init__(self, registry_path: Path):
        self.path = registry_path
        self._seen: dict[str, str] = {}
        if registry_path.exists():
            self._seen = json.loads(registry_path.read_text(encoding="utf-8"))

    def already_processed(self, file_hash: str) -> bool:
        return file_hash in self._seen

    def mark_processed(self, file_hash: str, filename: str) -> None:
        self._seen[file_hash] = filename
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self._seen, indent=2), encoding="utf-8")


def inbox_files(inbox_dir: Path, pattern: str) -> list[Path]:
    return sorted(p for p in inbox_dir.glob(pattern) if p.is_file())
