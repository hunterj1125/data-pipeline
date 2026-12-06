#!/usr/bin/env python3
"""Entry point.

Usage:
    python run.py                 # process everything in the inbox once
    python run.py --watch         # keep watching the inbox (hands-off mode)
    python run.py --config other.toml

Exit codes: 0 = all files fine, 1 = at least one file failed, 2 = inbox empty.
Designed to be called by Windows Task Scheduler / cron for a client, or run
by hand during development.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from pipeline.config import load_settings
from pipeline.orchestrator import run_once, run_watch


def main() -> int:
    parser = argparse.ArgumentParser(description="Automated CSV data pipeline")
    parser.add_argument("--config", default="config.toml", help="path to config.toml")
    parser.add_argument("--watch", action="store_true",
                        help="keep scanning the inbox on the configured interval")
    args = parser.parse_args()

    config_path = Path(args.config)
    if not config_path.is_absolute():
        config_path = Path(__file__).parent / config_path
    settings = load_settings(config_path)

    if args.watch:
        run_watch(settings)
        return 0
    return run_once(settings)


if __name__ == "__main__":
    sys.exit(main())
